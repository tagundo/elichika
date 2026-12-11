"""Check a device capture of stored SIFAC stage takes (the G6 device check) against the Python Timeline model.

The capture is the JSON-lines file that ``standalone/registered_replay.py`` writes from the QA observer
(``registered_observer.js`` ``registeredstoredtakes``): per frame Time.frameCount, PlayableDirector.time, the raw
float32 local TRS of chosen stored joints, main-layer probes and the stage layer mixer's input weights; once per
graph the child override tracks' TimelineClips as read back at runtime. Criteria (stored takes design, section 9):

- readback: every child track's clips equal ``timeline_plan`` (start, duration, clipIn, timeScale, Hold modes and
  the ``CalculateExtrapolationTimes`` times; an infinite time reads back as null) (U4, U6);
- weights: the stage layer mixer has every input at weight 1 (main layer and each child) from the first captured
  frame, and the stage output and its Timeline input at 1 (U2);
- joints: at the director time of the frame (or of the frame before, when the capture runs ahead of the animation
  update; the better alignment is reported) each stored property equals the stored model on the Timeline clock
  (``timeline_clocks`` then ``stored_values``): translation and scale within |E'| (ulp32(t) + ulp32(tau)) + 8 ulp32,
  rotations within 1e-3 degrees with a norm of 1 +- 1e-6 (U3, U4, U8); frames next to a clip boundary are
  reported apart (U5);
- probes: a transform probe on a main-clip curve equals the Unity curve at float32(t) within its slope term + 8
  ulp32 (U1); other probes are listed as value changes for comparison with a reference run;
- frame time: deltaTime p95 and p99 no worse than a reference capture (U7), when one is given.
"""

import argparse
import json
from pathlib import Path
import sys

import numpy as np

from stage_stored_takes import AXES, stored_values, timeline_clocks, timeline_plan
from stage_timeline_transforms import scalar_segments


F32 = np.float32
ROTATION_DEGREES = 1e-3
NORM = 1e-6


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


def check_weights(rows):
    weighted = [row for row in rows if row[7]]
    bad = [row[0] for row in weighted if row[7]["output"] != 1 or row[7]["track"] != 1
           or any(weight != 1 for weight in row[7]["layers"])]
    first = rows[0][0] if rows else None
    return {"rows": len(rows), "weighted": len(weighted), "notOne": bad[:32], "notOneCount": len(bad),
            "layerCounts": sorted({row[7]["layerCount"] for row in weighted}),
            "firstWeightedFrame": weighted[0][0] if weighted else None, "firstFrame": first,
            "passed": bool(weighted) and not bad and weighted[0][0] == first}


def stored_expectation(document, times):
    """Per group (clips, taus, values per target) of the Timeline model at director times."""
    out = []
    for group in document["storedTakes"]["groups"]:
        rows = timeline_plan(group, document["duration"])
        index, local = timeline_clocks(rows, times)
        clips = np.array([-1 if k < 0 or rows[k]["clip"] is None else rows[k]["clip"] for k in index], dtype=np.int64)
        out.append((group, rows, clips, local, stored_values(group, clips, local)))
    return out


def joint_errors(document, rows, joints, times, valid):
    """Worst errors of every stored property of the probed joints at the given director times."""
    expectation = stored_expectation(document, times)
    result = {"translationScale": 0., "rotation": 0., "norm": 0., "violations": 0, "boundaryViolations": 0,
              "boundaryFrames": 0, "compared": 0, "first": []}
    starts = sorted({row["start"] for _, plan, _, _, _ in expectation for row in plan})
    near = np.zeros(len(times), dtype=bool)
    for start in starts:
        near |= np.abs(times - start) <= 1 / 60
    result["boundaryFrames"] = int((near & valid).sum())
    for column, joint in enumerate(joints):
        actual = np.array([row[5][column] if row[5] and row[5][column] else [np.nan] * 10 for row in rows], dtype=float)
        present = valid & ~np.isnan(actual).any(1)
        for group, _, clips, taus, values in expectation:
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
                    bound = (rate * (ulp32(times) + ulp32(taus)))[:, None] + 8 * ulp32(want)
                    diff = np.where(present[:, None], np.abs(got - want), 0.)
                    bad = present & (diff > bound).any(1)
                    result["translationScale"] = max(result["translationScale"], float(diff.max(initial=0.)))
                result["compared"] += int(present.sum())
                result["violations"] += int(bad.sum())
                result["boundaryViolations"] += int((bad & near).sum())
                for at in np.flatnonzero(bad)[:4]:
                    if len(result["first"]) < 16:
                        result["first"].append({"frame": rows[at][0], "time": float(times[at]), "path": target["path"],
                                                "property": prop, "clip": int(clips[at]), "tau": float(taus[at])})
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
    best = "same" if (same["violations"], -same["compared"]) <= (previous["violations"], -previous["compared"]) \
        else "previous"
    chosen = same if best == "same" else previous
    return {"alignment": best, "same": same, "previous": previous,
            "passed": chosen["compared"] > 0 and chosen["violations"] == 0}


def check_probes(document, rows, probes, alignment):
    curves = {(curve["path"], curve["property"]): curve["keys"] for curve in document["curves"]}
    times = np.array([row[1] if isinstance(row[1], (int, float)) else np.nan for row in rows], dtype=float)
    if alignment == "previous":
        times = np.concatenate([[np.nan], times[:-1]])
    report = []
    for column, probe in enumerate(probes):
        values = [row[6][column] if row[6] else None for row in rows]
        entry = {"name": probe["name"], "kind": probe["kind"]}
        if probe["kind"] in AXES:
            worst, compared, violations = 0., 0, 0
            for axis_index, axis in enumerate(AXES[probe["kind"]]):
                keys = curves.get((probe["path"], f"{probe['kind']}.{axis}"))
                if keys is None:
                    continue
                mask = ~np.isnan(times) & np.array([value is not None for value in values])
                if not mask.any():
                    continue
                got = np.array([value[axis_index] for value, keep in zip(values, mask) if keep])
                stamps = times[mask]
                want = unity_curve(keys, stamps).astype(np.float64)
                slope = np.abs(unity_curve(keys, stamps + 1e-3).astype(np.float64)
                               - unity_curve(keys, np.maximum(stamps - 1e-3, 0)).astype(np.float64)) / 2e-3
                diff = np.abs(got - want)
                worst = max(worst, float(diff.max()))
                compared += int(mask.sum())
                violations += int((diff > slope * ulp32(stamps) + 8 * ulp32(want)).sum())
            entry.update(curve=compared > 0, compared=compared, worst=worst, violations=violations,
                         passed=violations == 0)
        changes, previous = [], object()
        for row, value in zip(rows, values):
            if value != previous and len(changes) < 64:
                changes.append({"frame": row[0], "time": row[1], "value": value})
            previous = value
        entry["changes"] = changes
        report.append(entry)
    return report


def frame_times(rows):
    deltas = np.array([row[3] for row in rows if isinstance(row[3], (int, float))], dtype=float)
    if not len(deltas):
        return None
    return {"frames": len(deltas), "p50": float(np.percentile(deltas, 50)), "p95": float(np.percentile(deltas, 95)),
            "p99": float(np.percentile(deltas, 99)), "max": float(deltas.max()),
            "over33ms": int((deltas > 1 / 30 + 1e-4).sum())}


def check(document, capture, reference=None):
    rows, loads, joints, probes = read_capture(capture)
    report = {"rows": len(rows), "frames": [rows[0][0], rows[-1][0]] if rows else None,
              "readback": check_readback(document, loads), "weights": check_weights(rows),
              "joints": check_joints(document, rows, joints)}
    report["probes"] = check_probes(document, rows, probes, report["joints"]["alignment"])
    report["frameTime"] = frame_times(rows)
    if reference is not None:
        base = frame_times(read_capture(reference)[0])
        report["referenceFrameTime"] = base
        report["frameTimePassed"] = bool(base and report["frameTime"]) and all(
            report["frameTime"][key] <= base[key] + 0.001 for key in ("p95", "p99"))
    report["passed"] = (report["readback"]["passed"] and report["weights"]["passed"] and report["joints"]["passed"]
                        and all(entry.get("passed", True) for entry in report["probes"])
                        and report.get("frameTimePassed", True))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--motion", type=Path, required=True,
                        help="The standalone stage motion JSON with storedTakes (prepare_stage --take-storage stored).")
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--reference", type=Path, help="A capture of the unrolled reference build (frame time).")
    args = parser.parse_args(argv)
    document = json.loads(args.motion.read_text(encoding="utf-8"))
    report = check(document, args.capture, args.reference)
    json.dump(report, sys.stdout, indent=2, default=float)
    sys.stdout.write("\n")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
