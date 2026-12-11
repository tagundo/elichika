"""Check a device capture of stored SIFAC stage takes (the G6 device check) against the Python Timeline model.

The capture is the JSON-lines file that ``standalone/registered_replay.py`` writes from the QA observer
(``registered_observer.js`` ``registeredstoredtakes``): per frame Time.frameCount, PlayableDirector.time, the raw
float32 local TRS of chosen stored joints, main-layer probes and the stage layer mixer's input weights; once per
graph the child override tracks' TimelineClips as read back at runtime. Criteria (stored takes design, section 9):

- readback: every child track's clips equal ``timeline_plan`` (start, duration, clipIn, timeScale, Hold modes and
  the ``CalculateExtrapolationTimes`` times; an infinite time reads back as null) (U4, U6);
- weights: the stage layer mixer has every input at weight 1 (main layer and each child), and the stage output and
  its Timeline input at 1, on every frame the director plays (time > 0); the capture starts at the Play tap, so
  frames of the MV load before that may have no graph yet (U2);
- joints: at the director time of the frame (or of the frame before, when the capture runs ahead of the animation
  update; the better alignment is reported) each stored property equals the stored model on the Timeline clock
  (``timeline_clocks`` then ``stored_values``): translation and scale within |E'| (s ulp32(t) + ulp32(tau)) + 8 ulp32
  (s: the clip's timeScale, 2 for the engine rows of ``stage_stored_takes.ENGINE_STORED_RULE``),
  rotations within 1e-3 degrees with a norm of 1 +- 1e-6 (U3, U4, U8); within 1/60 s of a clip start one frame
  per boundary may differ (a one-frame blend at a clip boundary, U5), and is reported apart;
- main layer (U1): a probe of a main-clip binding equals that binding as the device plays it. With ``--timeline``
  (the built stage Timeline bundle) the model is the main clip itself (``ElichikaStageTransforms``: document curves,
  the generated laser rig curves and activations, shaft activations), decoded from its streamed data and
  evaluated as Unity does at float32(t): transform probes within the slope term + 8 ulp32 (rotations within 1e-3
  degrees), activeSelf probes exactly (a toggle within 1/60 s of the frame is reported apart). Without it only
  the document curves are known. A probe without a model (a material probe: the observer reads the shared
  material, which animated renderer properties do not change; a path with no main-clip binding; a stored
  property) is listed as unchecked with its value changes and never counts as a pass; U1 needs at least one
  checked probe;
- frame time (U7), against a reference capture of the same stage with the same probe spec and no stored take
  tracks (the unrolled build of the same composer, or the same pack without child tracks): deltaTime p95 and p99
  over the playing frames no worse than the reference + 1 ms, and the longest realtime gap between consecutive
  frames, during the load (Play tap to the first playing frame, which includes the Timeline graph build) and during
  playback, no worse than the reference's + 1/30 s. The load and graph build times are reported.

Each criterion is true, false, or None when the capture holds no evidence for it (U1 without a checked probe, U7
without a comparable reference); ``passed`` needs every criterion true. The exit status is 0 when passed, 1 when a
criterion failed and 2 when none failed but some were not evaluated.
"""

import argparse
import json
from pathlib import Path
import sys

from zlib import crc32

import numpy as np

from stage_scene_fixture import require
from stage_stored_takes import AXES, ATTRIBUTES, stored_values, timeline_clocks, timeline_plan
from stage_timeline_transforms import scalar_segments


F32 = np.float32
ROTATION_DEGREES = 1e-3
NORM = 1e-6
FRAME = 1 / 60
FRAME_TIME_SLACK = .001  # U7: deltaTime p95 / p99 against the reference
STALL_SLACK = 1 / 30  # U7: longest realtime frame gap against the reference
IS_ACTIVE = crc32(b"m_IsActive")


def ulp32(values):
    stamps = np.abs(np.asarray(values, dtype=np.float64)).astype(F32)
    return (np.nextafter(stamps, F32(np.inf)) - stamps).astype(np.float64)


def degrees(a, b):
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    a = a / np.linalg.norm(a, axis=1, keepdims=True)
    b = b / np.linalg.norm(b, axis=1, keepdims=True)
    b = np.where((a * b).sum(1, keepdims=True) < 0, -b, b)
    return np.degrees(4 * np.arcsin(np.minimum(1., np.linalg.norm(a - b, axis=1) / 2)))


def read_capture(path):
    """(rows sorted by frame with duplicates dropped, loads, joint spec, probe spec)."""
    rows, loads, joints, probes = {}, [], [], []
    with open(path, encoding="utf-8") as stream:
        for line in stream:
            drained = json.loads(line)
            for row in drained.get("rows", ()):
                if isinstance(row[0], int):
                    rows.setdefault(row[0], row)
            loads += drained.get("loads", ())
            joints = drained.get("joints") or joints
            probes = drained.get("probes") or probes
    return [rows[frame] for frame in sorted(rows)], loads, joints, probes


def unity_curve(keys, stamps):
    segments = list(scalar_segments(keys))
    times = np.array([time for time, _ in segments], dtype=F32)
    coefficients = np.array([row for _, row in segments], dtype=np.float64).astype(F32)
    stamps = np.asarray(stamps, dtype=np.float64).astype(F32)
    index = np.searchsorted(times, stamps, side="right") - 1
    before = index < 0
    index = np.maximum(index, 0)
    s = np.maximum((stamps - times[index]).astype(F32), F32(0))
    a, b, c, d = coefficients[index].T
    value = (((a * s + b) * s + c) * s + d).astype(F32)
    value[before] = coefficients[0, 3]
    return value


def local_rates(group, index, clips, taus):
    """The largest axis slope (units/s) of the stored key interval around each take time and its neighbours."""
    rates = np.zeros(len(taus))
    for clip_index, clip in enumerate(group["clips"]):
        mask = clips == clip_index
        data = clip["channels"][index]
        if not mask.any() or "value" in data or len(data["times"]) < 2:
            continue
        times, values = np.array(data["times"]), np.array(data["values"])
        per = (np.abs(np.diff(values, axis=0)) / np.diff(times)[:, None]).max(1)
        at = np.clip(np.searchsorted(times, taus[mask], side="right") - 1, 0, len(per) - 1)
        rates[mask] = np.maximum.reduce([per[np.clip(at + step, 0, len(per) - 1)] for step in (-1, 0, 1)])
    return rates


def check_readback(document, loads):
    groups = {group["name"]: group for group in document["storedTakes"]["groups"]}
    tracks = [track for load in loads for track in (load.get("tracks") or {}).get("tracks", ())]
    report = {"tracks": len(tracks), "mismatches": [], "groupsSeen": sorted({track["name"] for track in tracks})}
    for track in tracks:
        group = groups.get(track["name"])
        if group is None:
            report["mismatches"].append({"track": track["name"], "field": "name"})
            continue
        rows = timeline_plan(group, document["duration"])
        if track["clipCount"] != len(rows) or track["parentChildren"] != len(groups):
            report["mismatches"].append({"track": track["name"], "field": "count", "clips": track["clipCount"],
                                         "expected": len(rows), "parentChildren": track["parentChildren"]})
            continue
        takes = [clip["take"] for clip in group["clips"]]
        for index, (clip, row) in enumerate(zip(track["clips"], rows)):
            expected = {"start": row["start"], "duration": row["duration"], "clipIn": row["clipIn"],
                        "timeScale": row["timeScale"], "preExtrapolationMode": row["preExtrapolationMode"],
                        "postExtrapolationMode": row["postExtrapolationMode"],
                        "preExtrapolationTime": row["preExtrapolationTime"],
                        "postExtrapolationTime": row["postExtrapolationTime"],
                        "name": "rest" if row["clip"] is None else takes[row["clip"]]}
            for field, value in expected.items():
                actual = clip.get(field)
                same = (actual is None and value == float("inf")) or actual == value
                if not same:
                    report["mismatches"].append({"track": track["name"], "clip": index, "field": field,
                                                 "actual": actual, "expected": value})
    report["passed"] = bool(tracks) and not report["mismatches"] and set(report["groupsSeen"]) == set(groups)
    return report


def playing(row):
    return isinstance(row[1], (int, float)) and row[1] > 0


def check_weights(rows):
    """U2 on every frame the director plays; load frames before it (no director or graph yet) are not judged."""
    weighted = [row for row in rows if row[7]]
    bad = [row[0] for row in weighted if row[7]["output"] != 1 or row[7]["track"] != 1
           or any(weight != 1 for weight in row[7]["layers"])]
    played = [row for row in rows if playing(row)]
    missing = [row[0] for row in played if not row[7]]
    return {"rows": len(rows), "playingRows": len(played), "weighted": len(weighted), "notOne": bad[:32],
            "notOneCount": len(bad), "unweightedPlaying": missing[:32], "unweightedPlayingCount": len(missing),
            "layerCounts": sorted({row[7]["layerCount"] for row in weighted}),
            "firstWeightedFrame": weighted[0][0] if weighted else None,
            "firstPlayingFrame": played[0][0] if played else None, "firstFrame": rows[0][0] if rows else None,
            "passed": bool(played) and not bad and not missing}


def stored_expectation(document, times):
    """Per group (clips, taus, values per target, clip time scales) of the Timeline model at director times."""
    out = []
    for group in document["storedTakes"]["groups"]:
        rows = timeline_plan(group, document["duration"])
        index, local = timeline_clocks(rows, times)
        clips = np.array([-1 if k < 0 or rows[k]["clip"] is None else rows[k]["clip"] for k in index], dtype=np.int64)
        scales = np.array([1. if k < 0 else rows[k]["timeScale"] for k in index])
        out.append((group, rows, clips, local, stored_values(group, clips, local), scales))
    return out


def joint_errors(document, rows, joints, times, valid):
    """Worst errors of every stored property of the probed joints at the given director times."""
    expectation = stored_expectation(document, times)
    result = {"translationScale": 0., "rotation": 0., "norm": 0., "violations": 0, "boundaryViolations": 0,
              "boundaryFrames": 0, "badFrames": 0, "boundaryBadFrames": 0, "boundaryExcessFrames": 0,
              "compared": 0, "first": []}
    starts = sorted({row["start"] for _, plan, _, _, _, _ in expectation for row in plan})
    near = np.zeros(len(times), dtype=bool)
    for start in starts:
        near |= np.abs(times - start) <= FRAME
    result["boundaryFrames"] = int((near & valid).sum())
    bad_frames = np.zeros(len(times), dtype=bool)
    for column, joint in enumerate(joints):
        actual = np.array([row[5][column] if row[5] and row[5][column] else [np.nan] * 10 for row in rows], dtype=float)
        present = valid & ~np.isnan(actual).any(1)
        for group, _, clips, taus, values, scales in expectation:
            for index, target in enumerate(group["targets"]):
                if target["path"] != joint["path"]:
                    continue
                prop = target["property"]
                offset = {"localPosition": 0, "localRotation": 3, "localScale": 7}[prop]
                width = len(AXES[prop])
                got, want = actual[:, offset:offset + width], np.asarray(values[index], dtype=np.float64)
                if prop == "localRotation":
                    diff = np.where(present, degrees(np.where(present[:, None], got, 1.), want), 0.)
                    norm = np.where(present, np.abs(np.linalg.norm(np.where(present[:, None], got, 1.), axis=1) - 1), 0.)
                    bad = present & ((diff > ROTATION_DEGREES) | (norm > NORM))
                    result["rotation"] = max(result["rotation"], float(diff.max(initial=0.)))
                    result["norm"] = max(result["norm"], float(norm.max(initial=0.)))
                else:
                    rate = local_rates(group, index, clips, taus)
                    # a director time step of ulp32(t) moves the take clock by timeScale * ulp32(t) (engine rows: 2)
                    bound = (rate * (scales * ulp32(times) + ulp32(taus)))[:, None] + 8 * ulp32(want)
                    diff = np.where(present[:, None], np.abs(got - want), 0.)
                    bad = present & (diff > bound).any(1)
                    result["translationScale"] = max(result["translationScale"], float(diff.max(initial=0.)))
                result["compared"] += int(present.sum())
                result["violations"] += int(bad.sum())
                result["boundaryViolations"] += int((bad & near).sum())
                bad_frames |= bad
                for at in np.flatnonzero(bad)[:4]:
                    if len(result["first"]) < 16:
                        result["first"].append({"frame": rows[at][0], "time": float(times[at]), "path": target["path"],
                                                "property": prop, "clip": int(clips[at]), "tau": float(taus[at])})
    # U5: one frame per clip boundary may differ (a one-frame blend); any other differing frame is a failure
    excess = 0
    for start in starts:
        excess += max(0, int((bad_frames & (np.abs(times - start) <= FRAME)).sum()) - 1)
    result.update(badFrames=int(bad_frames.sum()), boundaryBadFrames=int((bad_frames & near).sum()),
                  boundaryExcessFrames=excess)
    result["failedFrames"] = int((bad_frames & ~near).sum()) + excess
    return result


def check_joints(document, rows, joints):
    """Both alignments: the frame's own director time and the previous frame's."""
    times = np.array([row[1] if isinstance(row[1], (int, float)) else np.nan for row in rows], dtype=float)
    frames = np.array([row[0] for row in rows])
    same = joint_errors(document, rows, joints, np.nan_to_num(times), ~np.isnan(times))
    previous_times = np.concatenate([[np.nan], times[:-1]])
    consecutive = np.concatenate([[False], np.diff(frames) == 1])
    valid = consecutive & ~np.isnan(previous_times) & ~np.isnan(times)
    previous = joint_errors(document, rows, joints, np.nan_to_num(previous_times), valid)
    best = "same" if (same["failedFrames"], same["violations"], -same["compared"]) <= \
        (previous["failedFrames"], previous["violations"], -previous["compared"]) else "previous"
    chosen = same if best == "same" else previous
    return {"alignment": best, "same": same, "previous": previous,
            "passed": chosen["compared"] > 0 and chosen["failedFrames"] == 0}


def main_clip_model(raw):
    """The main stage clip of a built Timeline bundle as the device plays it: {(path crc32, typeID, attribute):
    [streamed curve per component]} (``webtools.core.model_animation._streamed``: per curve the (stamp, cubic
    coefficients) rows of ``stream_motion``)."""
    import UnityPy

    from stage_timeline_transforms import TIMELINE_CAB, TRACK
    from webtools.core.model_animation import _streamed

    file, = UnityPy.load(raw).assets
    require(file.name.casefold() == TIMELINE_CAB.casefold(), "Choose the built stage Timeline bundle.")
    item = file.objects[TRACK].read_typetree()["m_Clips"][0]
    playable = file.objects[item["m_Asset"]["m_PathID"]].read_typetree()
    clip = file.objects[playable["m_Clip"]["m_PathID"]].read_typetree()
    require(clip["m_Name"] == "ElichikaStageTransforms", "The stage track does not hold the Elichika main clip.")
    curves = _streamed(clip["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"], None)
    model, index = {}, 0
    for binding in clip["m_ClipBindingConstant"]["genericBindings"]:
        count = (4 if binding["attribute"] == 2 else 3) if binding["typeID"] == 4 else 1
        model[(binding["path"], binding["typeID"], binding["attribute"])] = curves[index:index + count]
        index += count
    require(index == len(curves), "The main clip bindings do not cover its streamed curves.")
    return model


def stream_values(curve, stamps):
    """Unity's streamed curve at float32 stamps: the cubic of the last row at or before the stamp, in float32."""
    _, keys = curve
    times = np.array([stamp for stamp, _ in keys], dtype=F32)
    coefficients = np.array([row for _, row in keys], dtype=np.float64).astype(F32)
    stamps = np.asarray(stamps, dtype=np.float64).astype(F32)
    index = np.maximum(np.searchsorted(times, stamps, side="right") - 1, 0)
    seed = np.abs(times[index].astype(np.float64)) > 1e20  # the negative sentinel row seeds the first value
    s = np.where(seed, F32(0), np.maximum((stamps - np.where(seed, F32(0), times[index])).astype(F32), F32(0)))
    a, b, c, d = coefficients[index].T
    return (((a * s + b) * s + c) * s + d).astype(F32)


def probe_model(document, probe, main):
    """(model kind, curves or None, reason) of one probe: the main clip binding (``main_clip_model``), or without a
    built Timeline only the document curves."""
    stored = {(target["path"], target["property"]) for group in document["storedTakes"]["groups"]
              for target in group["targets"]}
    kind, path = probe["kind"], probe["path"]
    if kind in AXES:
        if (path, kind) in stored:
            return None, None, "stored property (a joint criterion, not the main layer)"
        if main is not None:
            curves = main.get((crc32(path.encode("utf-8")), 4, ATTRIBUTES[kind]))
            return ("stream", curves, None) if curves else (None, None, "no main clip binding")
        curves = {curve["property"]: curve["keys"] for curve in document["curves"] if curve["path"] == path}
        keys = [curves.get(f"{kind}.{axis}") for axis in AXES[kind]]
        if not any(keys):
            return None, None, "no document curve (give --timeline for the generated curves)"
        return "keys", keys, None
    if kind == "activeSelf":
        if main is None:
            return None, None, "activation is generated at install (give --timeline)"
        curves = main.get((crc32(path.encode("utf-8")), 1, IS_ACTIVE))
        return ("stream", curves, None) if curves else (None, None, "no main clip activation binding")
    return None, None, "the observer reads the shared material; animated renderer properties do not change it"


def model_values(model, curves, stamps):
    """(values (n, axes) float64, slopes (n, axes)) of a probe model at float32 stamps; an axis without a curve is nan."""
    columns, slopes = [], []
    for curve in curves:
        if curve is None:
            columns.append(np.full(len(stamps), np.nan))
            slopes.append(np.zeros(len(stamps)))
            continue
        if model == "keys":
            evaluate = lambda at, keys=curve: unity_curve(keys, at).astype(np.float64)  # noqa: E731
        else:
            evaluate = lambda at, row=curve: stream_values(row, at).astype(np.float64)  # noqa: E731
        columns.append(evaluate(stamps))
        slopes.append(np.abs(evaluate(stamps + 1e-3) - evaluate(np.maximum(stamps - 1e-3, 0))) / 2e-3)
    return np.stack(columns, 1), np.stack(slopes, 1)


def toggles(curve):
    """The stamps where a streamed activation curve changes value."""
    _, keys = curve
    values = [row[3] for _, row in keys]
    return np.array([stamp for (stamp, _), before, after in zip(keys[1:], values, values[1:]) if after != before])


def check_probes(document, rows, probes, alignment, main=None):
    """U1: every probe with a main-layer model against it (``probe_model``); the others listed as unchecked."""
    times = np.array([row[1] if isinstance(row[1], (int, float)) else np.nan for row in rows], dtype=float)
    if alignment == "previous":
        times = np.concatenate([[np.nan], times[:-1]])
    report = []
    for column, probe in enumerate(probes):
        values = [row[6][column] if row[6] else None for row in rows]
        entry = {"name": probe["name"], "path": probe["path"], "kind": probe["kind"]}
        model, curves, reason = probe_model(document, probe, main)
        mask = ~np.isnan(times) & np.array([value is not None for value in values], dtype=bool)
        if model is None or not mask.any():
            entry.update(checked=False, passed=None, reason=reason or "no captured value")
        elif probe["kind"] == "activeSelf":
            stamps = times[mask]
            want = model_values(model, curves, stamps)[0][:, 0] >= .5
            got = np.array([bool(value) for value, keep in zip(values, mask) if keep])
            edges = toggles(curves[0])
            near = np.array([bool(len(edges)) and np.abs(edges - stamp).min() <= FRAME for stamp in stamps])
            wrong = got != want
            entry.update(checked=True, compared=int(mask.sum()), violations=int((wrong & ~near).sum()),
                         boundaryMismatches=int((wrong & near).sum()), passed=not (wrong & ~near).any())
        else:
            stamps = times[mask]
            want, slope = model_values(model, curves, stamps)
            got = np.array([value for value, keep in zip(values, mask) if keep], dtype=float)
            if probe["kind"] == "localRotation":
                diff = degrees(got, want)
                violations = int((diff > ROTATION_DEGREES).sum())
            else:
                axes = ~np.isnan(want[0])
                diff = np.abs(got[:, axes] - want[:, axes])
                violations = int((diff > slope[:, axes] * ulp32(stamps)[:, None] + 8 * ulp32(want[:, axes])).sum())
            entry.update(checked=True, compared=int(mask.sum()), worst=float(diff.max()), violations=violations,
                         passed=violations == 0)
        changes, previous = [], object()
        for row, value in zip(rows, values):
            if value != previous and len(changes) < 64:
                changes.append({"frame": row[0], "time": row[1], "value": value})
            previous = value
        entry["changes"] = changes
        report.append(entry)
    checked = [entry for entry in report if entry["checked"]]
    return {"probes": report, "checked": len(checked),
            "passed": all(entry["passed"] for entry in checked) if checked else None}


def frame_times(rows, loads=()):
    """deltaTime percentiles over the playing frames, and realtime gaps between consecutive frames during the load
    (the capture starts at the Play tap) and during playback; the first playing frame, the frame whose search first
    found a built graph and their realtimes."""
    played = [row for row in rows if playing(row)]
    deltas = np.array([row[3] for row in played if isinstance(row[3], (int, float))], dtype=float)
    if not len(deltas):
        return None
    start = rows.index(played[0])
    gaps = {"loading": [], "playing": []}
    for index, (before, after) in enumerate(zip(rows, rows[1:])):
        if after[0] == before[0] + 1 and all(isinstance(row[4], (int, float)) for row in (before, after)):
            gaps["loading" if index + 1 <= start else "playing"].append(after[4] - before[4])
    built = [load for load in loads if (load.get("graph") or {}).get("handle")]
    realtime = {row[0]: row[4] for row in rows}
    first = rows[0][4] if isinstance(rows[0][4], (int, float)) else None
    return {"frames": len(deltas), "p50": float(np.percentile(deltas, 50)), "p95": float(np.percentile(deltas, 95)),
            "p99": float(np.percentile(deltas, 99)), "max": float(deltas.max()),
            "over33ms": int((deltas > 1 / 30 + 1e-4).sum()),
            "maxGapLoading": max(gaps["loading"], default=None), "maxGapPlaying": max(gaps["playing"], default=None),
            "loadingFrames": start, "firstPlayingFrame": played[0][0],
            "loadSeconds": (played[0][4] - first) if first is not None and isinstance(played[0][4], (int, float))
            else None,
            "graphFrame": built[0]["frame"] if built else None,
            "graphSeconds": (realtime.get(built[0]["frame"]) - first) if built and first is not None
            and isinstance(realtime.get(built[0]["frame"]), (int, float)) else None}


def comparable(spec, reference):
    """A U7 reference is like for like: the same probe spec (so the same observer cost on the same rig paths) and no
    stored take tracks of its own."""
    _, loads, joints, probes = reference
    if (joints, probes) != spec:
        return "the reference capture used another probe spec"
    if any((load.get("tracks") or {}).get("tracks") for load in loads):
        return "the reference capture has stored take tracks"
    return None


def check(document, capture, reference=None, timeline=None):
    rows, loads, joints, probes = read_capture(capture)
    main = main_clip_model(Path(timeline).read_bytes()) if timeline is not None else None
    report = {"rows": len(rows), "frames": [rows[0][0], rows[-1][0]] if rows else None,
              "readback": check_readback(document, loads), "weights": check_weights(rows),
              "joints": check_joints(document, rows, joints)}
    report["mainLayer"] = check_probes(document, rows, probes, report["joints"]["alignment"], main)
    report["frameTime"] = frame_times(rows, loads)
    frame_passed = None
    if reference is not None:
        other = read_capture(reference)
        base = report["referenceFrameTime"] = frame_times(other[0], other[1])
        reason = comparable((joints, probes), other)
        if reason is None and (base is None or report["frameTime"] is None):
            reason = "a capture has no playing frames"
        if reason is not None:
            report["frameTimeNotComparable"] = reason
        else:
            current = report["frameTime"]
            frame_passed = all(current[key] <= base[key] + FRAME_TIME_SLACK for key in ("p95", "p99")) and all(
                current[key] is None or current[key] <= (base[key] if base[key] is not None else FRAME) + STALL_SLACK
                for key in ("maxGapLoading", "maxGapPlaying"))
    report["criteria"] = {"U4/U6 readback": report["readback"]["passed"], "U2 weights": report["weights"]["passed"],
                          "U3/U4/U5/U8 joints": report["joints"]["passed"], "U1 main layer": report["mainLayer"]["passed"],
                          "U7 frame time": frame_passed}
    report["notEvaluated"] = [name for name, value in report["criteria"].items() if value is None]
    report["passed"] = all(value is True for value in report["criteria"].values())
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--motion", type=Path, required=True,
                        help="The standalone stage motion JSON with storedTakes (prepare_stage --take-storage stored).")
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--reference", type=Path,
                        help="A capture of the same stage with the same probe spec and no stored take tracks (U7).")
    parser.add_argument("--timeline", type=Path,
                        help="The built stage Timeline bundle of the captured pack (the U1 main-layer model).")
    args = parser.parse_args(argv)
    document = json.loads(args.motion.read_text(encoding="utf-8"))
    report = check(document, args.capture, args.reference, args.timeline)
    json.dump(report, sys.stdout, indent=2, default=float)
    sys.stdout.write("\n")
    if report["passed"]:
        return 0
    return 1 if any(value is False for value in report["criteria"].values()) else 2


if __name__ == "__main__":
    sys.exit(main())
