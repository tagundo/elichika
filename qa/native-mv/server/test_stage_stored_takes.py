"""Stored SIFAC stage takes (``compile_takes(take_storage="stored")``) play what the unrolled takes play.

Every check compares three evaluations at song times: U, the unrolled curves as Unity evaluates their stream
(``scalar_segments`` coefficients in float32 at float32(t)); S, the stored take (``stage_stored_takes`` lane clock in
double, then float32 keys at float32(tau)); and E, the same stored keys in float64 at the double lane clock. The
Timeline model (``timeline_plan`` rows through ``timeline_clocks``) must give S's clock and S's values.
"""

import math
import os
from pathlib import Path
import random
import shutil
from struct import pack, unpack
import unittest
from unittest.mock import patch

import numpy as np

import stage_scene_takes
import stage_stored_takes as stored_takes
from stage_scene_takes import compile_takes, read_take_sources
from stage_stored_takes import lane_clocks, normalize32, stored_values, take_clip_curves, timeline_clocks, timeline_plan
from stage_timeline_transforms import scalar_segments, stream_motion
import test_stage_scene_takes as base
from test_stage_scene_takes import NODES, RAY, SWING, WAVE, clip_end, event, finish_cycle, stage_of, swing, take
from webtools.core import sifac_stage_spotlight_motion as rotations
from webtools.core.model_animation import _evaluate, _streamed


F32 = np.float32
AXES = stored_takes.AXES
PRECISION = {"localPosition": 1e-6, "localRotation": 1e-7, "localScale": 1e-6}  # compile_takes' AXIS_PRECISION
ROTATION_NOISE = 2e-5  # degrees: float32 rounding of a normalized quaternion (A13: <= 1.2e-5)
DELTA_REP = 4.1e-3  # degrees: the unrolled route's normalized window samples inside one cut key interval (Claim 1)


def f32(value):
    return unpack("<f", pack("<f", value))[0]


def ulp32(values):
    """The float32 spacing above |value| (array)."""
    stamps = np.abs(np.asarray(values, dtype=np.float64)).astype(F32)
    return (np.nextafter(stamps, F32(np.inf)) - stamps).astype(np.float64)


def unity_curve(keys, stamps):
    """Unity's streamed evaluation of one ``stream_motion`` curve: the ``scalar_segments`` coefficients in float32,
    ((a*s + b)*s + c)*s + d in float32 with s = float32(stamp - key time), the first value before the first key."""
    segments = list(scalar_segments(keys))
    times = np.array([f32(time) for time, _ in segments], dtype=F32)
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


def unity_property(curves, path, prop, rest, stamps):
    """Unity's value of one transform property: each axis from its curve or the rest value (float32 rows)."""
    out = np.empty((len(stamps), len(AXES[prop])), dtype=F32)
    for index, axis in enumerate(AXES[prop]):
        keys = curves.get((path, f"{prop}.{axis}"))
        out[:, index] = F32(rest[index]) if keys is None else unity_curve(keys, stamps)
    return normalize32(out) if prop == "localRotation" else out


def exact_values(group, clips, taus):
    """E: the stored keys in float64 at the double lane clock (linear, ends held; rotations normalized)."""
    result = []
    for index, target in enumerate(group["targets"]):
        values = np.tile(np.array(target["rest"], dtype=np.float64), (len(taus), 1))
        for clip_index, clip in enumerate(group["clips"]):
            mask = clips == clip_index
            data = clip["channels"][index]
            if not mask.any():
                continue
            if "value" in data:
                values[mask] = data["value"]
                continue
            times, keys = np.array(data["times"]), np.array(data["values"])
            values[mask] = np.stack([np.interp(taus[mask], times, keys[:, axis]) for axis in range(keys.shape[1])], 1)
        if target["property"] == "localRotation":
            values /= np.linalg.norm(values, axis=1, keepdims=True)
        result.append(values)
    return result


def degrees(a, b):
    """Rotation angle between quaternion rows (chord form, sign-insensitive)."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    a = a / np.linalg.norm(a, axis=1, keepdims=True)
    b = b / np.linalg.norm(b, axis=1, keepdims=True)
    b = np.where((a * b).sum(1, keepdims=True) < 0, -b, b)
    return np.degrees(4 * np.arcsin(np.minimum(1., np.linalg.norm(a - b, axis=1) / 2)))


def segment_rates(target, data):
    """Per source key interval: the largest axis slope (units/s) or the rotation speed (degrees/s)."""
    if "value" in data:
        return None
    times, values = np.array(data["times"]), np.array(data["values"])
    if len(times) < 2:
        return np.zeros(1)
    spans = np.diff(times)
    if target["property"] == "localRotation":
        return degrees(values[:-1], values[1:]) / spans
    return (np.abs(np.diff(values, axis=0)) / spans[:, None]).max(1)


def local_rates(group, index, clips, taus):
    """The source rate around each sample's take time (its key interval and both neighbours)."""
    target = group["targets"][index]
    rates = np.zeros(len(taus))
    for clip_index, clip in enumerate(group["clips"]):
        mask = clips == clip_index
        data = clip["channels"][index]
        per = segment_rates(target, data)
        if not mask.any() or per is None:
            continue
        times = np.array(data["times"])
        at = np.clip(np.searchsorted(times, taus[mask], side="right") - 1, 0, len(per) - 1)
        rates[mask] = np.maximum.reduce([per[np.clip(at + step, 0, len(per) - 1)] for step in (-1, 0, 1)])
    return rates


def boundaries(group, duration):
    stamps = {0., duration}
    for segment in group["segments"]:
        stamps.update((segment["start"], segment["stop"]))
        for first, last, _ in segment["windows"]:
            stamps.update((first, last))
    return np.array(sorted(stamp for stamp in stamps if 0 <= stamp <= duration))


def cadence(model, duration, seed=1):
    """Display times of the engine clock models (sim.py ``deltas``): integer microsecond frame deltas."""
    count = int(duration * 60) + 2
    if model == "const":
        deltas = [16667] * count
    elif model == "cycle":
        deltas = [(16667, 16667, 16666)[index % 3] for index in range(count)]
    else:
        generator, deltas, total = random.Random(seed), [], 0.
        for index in range(count):
            target = (index + 1) * 1e6 / 60 + generator.uniform(-300, 300)
            deltas.append(int(round(target - total)))
            total += deltas[-1]
    times = np.cumsum(deltas) / 1e6
    return times[times <= duration]


def sample_times(groups, duration):
    """Every lane frame k/60, the three engine cadences, and every lane and window boundary with its float32
    neighbours (Unity's clip clock is float32)."""
    times = [np.arange(int(duration * 60) + 1) / 60,
             *(cadence(model, duration) for model in ("const", "cycle", "jitter"))]
    for group in groups:
        stamps = boundaries(group, duration)
        rounded = stamps.astype(F32)
        times += [stamps, np.nextafter(rounded, F32(-np.inf)).astype(np.float64),
                  np.nextafter(rounded, F32(np.inf)).astype(np.float64)]
    times = np.unique(np.concatenate(times))
    return times[(times >= 0) & (times <= duration)]


def cut_mask(group, index, clips, taus, times):
    """Rotation samples whose take time lies in the source key interval that their own window cuts (a window start or
    end take time strictly between two keys): the unrolled route inserts a normalized sample there (Claim 1)."""
    mask = np.zeros(len(times), dtype=bool)
    for segment in group["segments"]:
        data = group["clips"][segment["clip"]]["channels"][index]
        if "value" in data:
            continue
        key_times = np.array(data["times"])
        for first, last, clip_in in segment["windows"]:
            inside = (times >= first) & (times < last) & (clips == segment["clip"])
            for edge in (clip_in, clip_in + (last - first)):
                at = np.searchsorted(key_times, edge, side="right") - 1
                if 0 <= at < len(key_times) - 1 and key_times[at] != edge:
                    mask |= inside & (taus > key_times[at]) & (taus < key_times[at + 1])
    return mask


def seams_of(group, times):
    """(mask, boundary): samples whose float32 time is within one float32 step of a lane or window boundary (Claim 2
    instants: the double clocks and Unity's float32 key times may put them on either side), and that boundary."""
    stamps = boundaries(group, 1e9)
    edges = stamps.astype(F32).astype(np.float64)
    rounded = times.astype(F32).astype(np.float64)
    at = np.clip(np.searchsorted(edges, rounded), 1, len(edges) - 1)
    nearer = np.where(np.abs(rounded - edges[at - 1]) <= np.abs(rounded - edges[at]), at - 1, at)
    return np.abs(rounded - edges[nearer]) <= ulp32(edges[nearer]), stamps[nearer]


def timeline_stored(group, rows, times):
    """S on the Timeline model's clock: (clip, local time, stored values)."""
    row_index, local = timeline_clocks(rows, times)
    clips = np.array([-1 if row["clip"] is None else row["clip"] for row in rows])[row_index]
    return row_index, clips, local, stored_values(group, clips, local)


def compare(unrolled, document, duration, times=None):
    """Assert U, S, E and the Timeline model agree at every sample; return the measured maxima per category.

    Outside seam instants: U = S within Claim 4 (|E'| (2 ulp32(t) + ulp32(tau) + ulp32(L)) + 8 ulp32(|v|) plus the held
    axis precision; rotations within the clock term + float32 noise, or DELTA_REP inside a cut key interval), E = S
    within float32, the Timeline clock = the lane clock within one ulp32(L) and the Timeline clip values = S on the
    Timeline clock. At a seam instant U must equal S on one side of the boundary (lane clock, Timeline clock, or the
    boundary itself and the double just before it) within the same bound plus |E'| 2 ulp32(t)."""
    curves = {(curve["path"], curve["property"]): curve["keys"] for curve in unrolled}
    times = sample_times(document["groups"], duration) if times is None else times
    stamps = times.astype(F32)
    report = {"samples": len(times), "seamSamples": 0, "cutSamples": 0, "vector": 0., "rotation": 0.,
              "seamVector": 0., "seamRotation": 0., "cutRotation": 0., "exactVector": 0., "exactRotation": 0.,
              "timelineClockUlps": 0., "timelineSeamWraps": 0, "timelineVector": 0., "timelineRotation": 0.}
    failures = []
    for group in document["groups"]:
        clips, taus = lane_clocks(group, times)
        s_values = stored_values(group, clips, taus)
        e_values = exact_values(group, clips, taus)
        length = max(clip["length"] for clip in group["clips"])
        # U's window-boundary keys can sit one float32 step early (the hold key at previous_f32(f) when the next
        # window starts with another pose), which shortens the adjacent key interval by ulp32(t): one more ulp32(t).
        clock = 2 * ulp32(times) + ulp32(taus) + ulp32(length)
        seams, edges = seams_of(group, times)
        rows = timeline_plan(group, duration)
        row_index, tl_clips, local, tl_values = timeline_stored(group, rows, times)
        if (row_index < 0).any():
            failures.append((group["name"], "timeline gap", float(times[row_index < 0][0])))
            continue
        alternatives = [timeline_stored(group, rows, at)[3] for at in (edges[seams], np.nextafter(edges[seams], -1.))]
        same = (tl_clips == clips) & ((clips < 0) | (np.abs(local.astype(F32).astype(np.float64)
                                                             - taus.astype(F32).astype(np.float64)) <= ulp32(length)))
        if (~same & ~seams).any():
            at = int(np.flatnonzero(~same & ~seams)[0])
            failures.append((group["name"], "timeline clock", float(times[at]), int(clips[at]), float(taus[at]),
                             int(tl_clips[at]), float(local[at])))
        played = (clips >= 0) & ~seams
        if played.any():
            drift = np.abs(local[played].astype(F32).astype(np.float64) - taus[played].astype(F32).astype(np.float64))
            report["timelineClockUlps"] = max(report["timelineClockUlps"], float((drift / ulp32(length)).max()))
        report["timelineSeamWraps"] += int((~same & seams).sum())
        report["seamSamples"] += int(seams.sum())
        clip_curves = [take_clip_curves(group, index) for index in range(len(group["clips"]))]
        for index, target in enumerate(group["targets"]):
            path, prop, rest = target["path"], target["property"], target["rest"]
            u = unity_property(curves, path, prop, rest, stamps).astype(np.float64)
            s, e, s_tl = s_values[index].astype(np.float64), e_values[index], tl_values[index].astype(np.float64)
            sides = [s, s_tl]
            for alternative in alternatives:
                side = s.copy()
                side[seams] = alternative[index]
                sides.append(side)
            rate = local_rates(group, index, clips, taus)
            peak = max([0.] + [float(np.max(segment_rates(target, clip["channels"][index])))
                               for clip in group["clips"] if "value" not in clip["channels"][index]])
            timeline = np.tile(np.array(rest, dtype=F32), (len(times), 1))
            for clip_index, curves_of in enumerate(clip_curves):
                mask = tl_clips == clip_index
                if mask.any():
                    own = {(curve["path"], curve["property"]): curve["keys"] for curve in curves_of}
                    timeline[mask] = unity_property(own, path, prop, rest, local[mask].astype(F32))
            if prop == "localRotation":
                timeline = normalize32(timeline)
                timeline = timeline.astype(np.float64)
                diff = np.min([degrees(side, u) for side in sides], 0)
                diff = np.where(seams, diff, degrees(s, u))
                exact, tl = degrees(s, e), degrees(s_tl, timeline)
                cuts = cut_mask(group, index, clips, taus, times) & ~seams
                limit = rate * clock + ROTATION_NOISE + np.where(cuts, DELTA_REP, 0.)
                limit += np.where(seams, peak * 2 * ulp32(times), 0.)
                exact_limit = rate * ulp32(taus) + ROTATION_NOISE
                tl_limit = rate * 2 * ulp32(length) + ROTATION_NOISE
                key, seam_key, exact_key, tl_key = "rotation", "seamRotation", "exactRotation", "timelineRotation"
                report["cutSamples"] += int(cuts.sum())
                if cuts.any():
                    report["cutRotation"] = max(report["cutRotation"], float(diff[cuts].max()))
                plain = ~seams & ~cuts
            else:
                timeline = timeline.astype(np.float64)
                scale = 8 * ulp32(np.abs(np.concatenate([s, u, e])).max())
                diff = np.min([np.abs(side - u).max(1) for side in sides], 0)
                diff = np.where(seams, diff, np.abs(s - u).max(1))
                exact, tl = np.abs(s - e).max(1), np.abs(s_tl - timeline).max(1)
                limit = rate * clock + scale + PRECISION[prop] + np.where(seams, peak * 2 * ulp32(times), 0.)
                exact_limit = rate * ulp32(taus) + scale
                tl_limit = rate * 2 * ulp32(length) + scale
                key, seam_key, exact_key, tl_key = "vector", "seamVector", "exactVector", "timelineVector"
                plain = ~seams
            if plain.any():
                report[key] = max(report[key], float(diff[plain].max()))
            if seams.any():
                report[seam_key] = max(report[seam_key], float(diff[seams].max()))
            report[exact_key] = max(report[exact_key], float(exact.max()))
            report[tl_key] = max(report[tl_key], float(tl.max()))
            for name, values, bound in (("U", diff, limit), ("E", exact, exact_limit), ("Timeline", tl, tl_limit)):
                bad = values > bound
                if bad.any():
                    at = int(np.argmax(values - bound))
                    failures.append((group["name"], path, prop, name, float(times[at]), float(values[at]),
                                     float(bound[at]), int(clips[at]), float(taus[at]), bool(seams[at])))
    if failures:
        raise AssertionError(f"{len(failures)} stored/unrolled mismatches, first {failures[:5]}")
    return report


def split(curves, document):
    """(main curves, stored-property curves) of an unrolled compile, by the stored document's properties."""
    stored = {(target["path"], target["property"]) for group in document["groups"] for target in group["targets"]}
    main = [curve for curve in curves if (curve["path"], curve["property"].split(".")[0]) not in stored]
    return main, [curve for curve in curves if (curve["path"], curve["property"].split(".")[0]) in stored]


def emitted_axes(document):
    return {(target["path"], f"{target['property']}.{axis}") for group in document["groups"]
            for target in group["targets"] for axis in target["emitted"]}


class CompileStoredTest(unittest.TestCase):

    def compile(self, takes, lanes, duration=8., storage="stored", base_curves=(), **options):
        stage = stage_of(NODES, takes, options.pop("material_takes", ()))
        return compile_takes(stage, lanes, duration, sources={row[0].name: row[1] for row in takes},
                             base=lambda *_: list(base_curves), take_storage=storage, **options)

    def check(self, takes, lanes, duration=8., **options):
        """Compile both storages and assert the stored one plays the unrolled one (returns stored, receipts)."""
        unrolled, unrolled_receipt = self.compile(takes, lanes, duration, storage="unrolled", **options)
        curves, receipt, document = self.compile(takes, lanes, duration, **options)
        self.assertEqual(document["schema"], stored_takes.SCHEMA)
        main, moved = split(unrolled, document)
        self.assertEqual(curves, main)  # constant / HOLD_RULE curves stay in the main clip
        self.assertEqual({(curve["path"], curve["property"]) for curve in moved}, emitted_axes(document))
        self.assertEqual(receipt["overrides"], unrolled_receipt["overrides"])
        self.assertEqual(receipt["activations"], unrolled_receipt["activations"])
        report = compare(unrolled, document, duration)
        return document, receipt, report

    def test_unity_curve_model_matches_the_streamed_decoder(self):
        lanes = [{"id": "ray", "events": [event("ray", 1., 1.5, order=1), event("ray", 3., 1., order=2)]}]
        curves, _ = self.compile([RAY], lanes, storage="unrolled")
        transforms = base.transforms_of(NODES)
        _, bindings, endpoints, words = stream_motion({"duration": 8., "curves": curves}, transforms)
        decoded = _streamed({"curveCount": len(endpoints), "data": words}, None)
        stamps = np.arange(0, 8.0001, 1 / 240)
        z = unity_curve(curves[0]["keys"], stamps)
        column = decoded[2]  # root/ray localPosition: x, y (rest fill), z
        for stamp, value in zip(stamps, z):
            self.assertLessEqual(abs(_evaluate(column, f32(stamp)) - float(value)), 4 * ulp32([value])[0])

    def test_repeat_lanes_carry_phase_and_hold_34_ms_windows(self):
        lanes = [{"id": "swing", "events": [event("swing", .5, 2.2, order=1, mode=1),
                                            event("swing", 3.2, .034, order=2, mode=1, clip_in=2.2),
                                            event("swing", 4., 2., order=3, mode=1, clip_in=2.234)]}]
        document, receipt, report = self.check([SWING], lanes)
        group, = document["groups"]
        self.assertEqual([(row["start"], row["phase"], row["repeat"], row["restoreAtEnd"])
                          for row in group["segments"]],
                         [(.5, 0., True, False), (3.2, 2.2, True, False), (4., 2.234, True, False)])
        self.assertEqual(group["segments"][1]["windows"], [[3.2, 3.2 + .034, 2.2 - 1.5]])
        self.assertAlmostEqual(group["segments"][1]["endTau"], 2.234 - 1.5, places=12)
        clip, = group["clips"]
        self.assertEqual((clip["take"], clip["length"]), ("swing", 1.5))
        source = SWING[1]["channels"]["bone", "rotation"]
        self.assertEqual(len(clip["channels"][0]["times"]), len(source))  # every key once, none per window
        self.assertEqual(group["targets"][0]["varying"], "yw")
        rows = timeline_plan(group, 8.)
        self.assertEqual([row["clip"] for row in rows], [None, 0, 0, 0, 0, 0])
        self.assertEqual([row["clipIn"] for row in rows[1:3]], [0., 0.])
        self.assertTrue(all(row["postExtrapolationMode"] == row["preExtrapolationMode"] == 1 for row in rows))
        self.assertEqual(rows[0]["preExtrapolationTime"], 0.)
        self.assertGreater(rows[3]["postExtrapolationTime"], .7)  # the 34 ms window holds until 4 s
        self.assertEqual(rows[-1]["postExtrapolationTime"], math.inf)
        self.assertEqual(receipt["storedBudget"]["K3"]["storedRecords"], len(source))
        self.assertGreater(report["samples"], 1700)  # 4 x 480 frames (shared instants once) and the boundaries

    def test_loop_mode_0_clip_end_lanes_cut_restore_and_hold(self):
        lanes = [{"id": "ray", "events": [clip_end(event("ray", 1., 3.5, order=1), 4.5),
                                          clip_end(event("ray", 5., 2., order=2), 5.6)]}]
        document, receipt, _ = self.check([RAY], lanes, l0_lane_ends=True)
        group, = document["groups"]
        # A one-shot window that outlasts its 2 s take ends at the take end: endTau is min(clipIn + window, L).
        self.assertEqual([(row["start"], row["stop"], row["repeat"], row["endTau"], row["restoreAtEnd"])
                          for row in group["segments"]], [(1., 4.5, False, 2., True), (5., 7., False, 2., True)])
        rows = timeline_plan(group, 8.)
        self.assertEqual([(row["clip"], row["start"], row["clipIn"]) for row in rows],
                         [(None, 0., 0.), (0, 1., 0.), (None, 4.5, 0.), (0, 5., 0.), (None, 7., 0.)])
        clips, taus = lane_clocks(group, np.array([3.5, 4.49, 4.5, 6.99, 7.5]))
        self.assertEqual(clips.tolist(), [0, 0, -1, 0, -1])
        self.assertEqual(taus.tolist(), [2., 2., 0., 6.99 - 5., 0.])  # the take holds its end (2 s) in its window
        target, = group["targets"]
        self.assertEqual((target["path"], target["property"], target["emitted"]), ("root/ray", "localPosition", "z"))

    def test_a_one_shot_lane_resuming_past_its_take_end_holds_the_end_pose(self):
        """A loop-mode 0 lane (one-shot, 2 s take) overridden by a higher-order repeat take until or after its take
        end resumes at phase >= L. The engine's one-shot clock (0x466190) stays at L there, as the lane clock (min L)
        and the unrolled route do; the Timeline plan holds E(L) with a zero-length row (clipIn L, Hold)."""
        pulse = take("pulse", {("ray", "translation"): [(0, (0., 0., 182.224)), (15, (0., 0., 170.)),
                                                        (30, (0., 0., 182.224))]}, end=30.)
        for override, resume in ((2.0, 2.0), (2.0 + 1 / 3, 2.0 + 1 / 3), (1.25, None)):
            with self.subTest(override=override):
                lanes = [{"id": "ray", "events": [clip_end(event("ray", 10., 3.5, order=1), 13.5)]},
                         {"id": "pulse", "events": [event("pulse", 10.5, override, order=2, mode=1)]}]
                document, _, report = self.check([RAY, pulse], lanes, duration=16., l0_lane_ends=True)
                group, = document["groups"]
                ray = [row for row in group["segments"] if row["take"] == "ray"]
                self.assertEqual([row["start"] for row in ray], [10., 10.5 + override])
                rows = timeline_plan(group, 16.)
                last = ray[-1]
                self.assertEqual(last["endTau"], 2.)
                holds = [row for row in rows if row["duration"] == 0.]
                if resume is None:  # resumes inside the take (phase 1.75 < L): a normal row up to the take end
                    self.assertEqual(holds, [])
                    continue
                self.assertGreaterEqual(last["phase"], 2.)
                hold, = holds
                self.assertEqual((hold["clip"], hold["start"], hold["clipIn"], hold["timeScale"]),
                                 (group["takes"].index("ray"), 10.5 + override, 2., 1.))
                self.assertEqual(hold["postExtrapolationTime"], 13.5 - hold["start"])  # then the restore at 13.5
                index, local = timeline_clocks(rows, np.array([hold["start"], hold["start"] + .4, 13.4999]))
                self.assertEqual([rows[k]["clip"] for k in index], [hold["clip"]] * 3)
                self.assertEqual(local.tolist(), [2., 2., 2.])
                clips, taus = lane_clocks(group, np.array([hold["start"], 13.4999]))
                self.assertEqual(taus.tolist(), [2., 2.])
                self.assertGreater(report["samples"], 1000)
                if shutil.which("c++"):  # the MVSTG06 encoder and the editor evaluator take the same lane table
                    from stage_scene_motion import encode_motion
                    from test_stage_scene_motion import assert_native_matches_python

                    curves, _, _ = self.compile([RAY, pulse], lanes, 16., l0_lane_ends=True)
                    packet = encode_motion({"duration": 16., "curves": curves, "storedTakes": document}, 101, "Stage",
                                           "Rig")
                    self.assertGreater(assert_native_matches_python(self, packet, document,
                                                                    sample_times(document["groups"], 16.)), 1000)

    def test_loop_mode_2_finished_cycle_ends_on_the_cycle_end_pose(self):
        ramp = take("ramp", {("bone", "translation"): [(0, (0., 0., 0.)), (20, (0., 1., 0.))]}, end=20.)
        start, phase = 3.75 + 225 / 60, 9 / 60
        stop = start + (40 - 9) / 60
        row = finish_cycle(event("ramp", start, stop - start, order=1, mode=2, clip_in=phase), start + .2, stop)
        document, _, _ = self.check([ramp], [{"id": "ramp", "events": [row]}], duration=12.)
        segment, = document["groups"][0]["segments"]
        self.assertTrue(segment["finished"])
        self.assertAlmostEqual(segment["endTau"], 1 / 3, places=12)  # the f20 pose, not the f0 pose of a next cycle
        clips, taus = lane_clocks(document["groups"][0], np.array([stop + .5, 11.]))
        self.assertEqual(clips.tolist(), [0, 0])
        values = stored_values(document["groups"][0], clips, taus)[0]
        self.assertEqual(values[:, 1].tolist(), [1., 1.])

    def test_an_exact_multiple_end_holds_the_take_end(self):
        lanes = [{"id": "swing", "events": [event("swing", .5, 3., order=1, mode=1)]}]
        document, _, _ = self.check([SWING], lanes)
        segment, = document["groups"][0]["segments"]
        self.assertEqual(segment["windows"], [[.5, 2., 0.], [2., 3.5, 0.]])
        self.assertEqual(segment["endTau"], 1.5)

    def test_the_frame_zero_lead_extension_is_the_same_clock(self):
        lanes = [{"id": "swing", "events": [event("swing", 0, 2.0, order=1, mode=1, frame=0, source_duration=180),
                                            event("swing", 3.5, 1., order=2, mode=1, clip_in=2.0, frame=180)]}]
        document, receipt, _ = self.check([SWING], lanes)
        self.assertEqual([(row["start"], row["stop"], row["phase"]) for row in document["groups"][0]["segments"]],
                         [(0, 3.5, 0.), (3.5, 4.5, 3.5)])
        self.assertEqual(receipt["activations"][0]["leadExtension"], 1.5)

    def test_contested_channels_alternate_between_two_take_clips(self):
        lanes = [{"id": "swing", "events": [event("swing", .5, 3., order=1, mode=1),
                                            event("swing", 4.5, 3., order=3, mode=1, clip_in=3.)]},
                 {"id": "wave", "events": [event("wave", 2., 3., order=2, mode=2),
                                           event("wave", 6., 1.5, order=4, mode=1, clip_in=3.)]}]
        document, receipt, _ = self.check([SWING, WAVE], lanes)
        group, = document["groups"]
        self.assertEqual(group["takes"], ["swing", "wave"])
        self.assertEqual(group["name"], "ElichikaTake/swing+wave#0")
        self.assertEqual([(row["take"], row["start"], row["stop"]) for row in group["segments"]],
                         [("swing", .5, 2.), ("wave", 2., 4.5), ("swing", 4.5, 6.), ("wave", 6., 7.5)])
        self.assertEqual([row["take"] for row in receipt["overrides"]], ["swing", "swing", "wave"])
        self.assertEqual(len(group["clips"]), 2)

    def test_a_stored_property_may_not_share_a_main_curve_property(self):
        lanes = [{"id": "swing", "events": [event("swing", .5, 3., order=1, mode=1)]}]
        conflict = [{"path": "root/bone", "property": "localRotation.x", "keys": [[0., 0., 0., 0., True]]}]
        unrolled, _ = self.compile([SWING], lanes, storage="unrolled", base_curves=conflict)
        self.assertEqual(unrolled[0], conflict[0])  # the unrolled clip binds only .y and .w beside it
        with self.assertRaisesRegex(ValueError, r"root/bone localRotation, which the main stage curves .*D8"):
            self.compile([SWING], lanes, base_curves=conflict)

    def test_groups_split_into_max_keys_chunks_that_share_the_lanes(self):
        nodes = [*NODES, base.node("bone2", 0), base.node("bone3", 0)]
        trio = take("trio", {("bone", "rotation"): swing(6., 90), ("bone2", "rotation"): swing(9., 90),
                             ("bone3", "translation"): [(frame, (0., frame / 90, 0.)) for frame in range(0, 91, 3)]},
                    end=90.)
        lanes = [{"id": "trio", "events": [event("trio", .5, 4., order=1, mode=1)]}]
        stage = stage_of(nodes, [trio])

        def run(storage):
            return compile_takes(stage, lanes, 8., sources={"trio": trio[1]}, base=lambda *_: [], take_storage=storage)

        _, whole_receipt, whole = run("stored")
        self.assertEqual(len(whole["groups"]), 1)
        with patch.object(stored_takes, "MAX_KEYS", 130):  # 94 | 94 + 33 per-axis keys
            _, receipt, chunked = run("stored")
        self.assertEqual([group["chunk"] for group in chunked["groups"]], [0, 1])
        self.assertEqual({group["chunks"] for group in chunked["groups"]}, {2})
        self.assertEqual(chunked["groups"][0]["segments"], chunked["groups"][1]["segments"])
        self.assertEqual([target for group in chunked["groups"] for target in group["targets"]],
                         whole["groups"][0]["targets"])
        self.assertEqual([data for group in chunked["groups"] for data in group["clips"][0]["channels"]],
                         whole["groups"][0]["clips"][0]["channels"])  # every key exactly once across chunks
        self.assertTrue(all(keys <= 130 for row in receipt["storedGroups"] for keys in row["axisKeys"]))
        self.assertEqual(receipt["storedBudget"]["K3"], whole_receipt["storedBudget"]["K3"])
        unrolled, _ = run("unrolled")
        compare(unrolled, chunked, 8.)
        with patch.object(stored_takes, "MAX_KEYS", 60):
            with self.assertRaisesRegex(ValueError, "over MAX_KEYS 60. Keys are never decimated"):
                run("stored")

    def test_without_a_varying_take_the_output_is_unchanged(self):
        still = take("still", {("bone", "translation"): [(0, (0., 1., 0.)), (60, (0., 1., 0.))]}, end=60.)
        lanes = [{"id": "still", "events": [event("still", 1., 2., order=1, mode=1)]}]
        unrolled = self.compile([still], lanes, storage="unrolled")
        curves, receipt, document = self.compile([still], lanes)
        self.assertIsNone(document)
        self.assertEqual((curves, receipt), unrolled)
        case = base.PrepareStageTakesTest("test_option_compiles_the_time_varying_takes_and_records_them")
        (_, motion, receipt), _ = case.run_prepare(time_varying_takes=True)
        (_, stored_motion, stored_receipt), _ = case.run_prepare(time_varying_takes=True, take_storage="stored")
        self.assertNotIn("storedTakes", motion)
        self.assertEqual(stored_motion["curves"], [])
        self.assertEqual([group["name"] for group in stored_motion["storedTakes"]["groups"]], ["ElichikaTake/ray#0"])
        self.assertEqual(stored_receipt["timeVaryingTakes"]["storedBudget"]["K3"],
                         {"curveKeys": 0, "materialKeys": 0, "storedRecords": 4, "total": 4, "maxKeys": 100_000,
                          "fits": True})
        with self.assertRaisesRegex(ValueError, "only to time-varying takes"):
            case.run_prepare(take_storage="stored")
        with self.assertRaisesRegex(ValueError, "supported stage take storage"):
            self.compile([still], lanes, storage="looped")


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_ST011 = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")
_SONG = os.environ.get("SIFAC_TEST_0540_SONG_DIR")
_TOOLS = os.environ.get("SIFAC_TOOLS_DIR")

# (stage, song): unrolled keys (the old MAX_KEYS refusal), K1 main transform keys, K2 largest chunk per-axis keys,
# K3 stored source records, K4 stored take stream bytes (takes + only referenced rests),
# {group: (targets, per-clip per-axis keys, per-clip source records, Timeline clips)}
SONGS = {
    ("st003", "0510"): {
        "unrolledKeys": 703663, "K1": 0, "K2": 99035, "K3": 72947, "K4": 5194308,
        "groups": {
            "ElichikaTake/003_beachday_seaguil_01#0": (68, [98116], [28148], 5),
            "ElichikaTake/003_beachday_seaguil_01#1": (62, [99035], [28055], 5),
            "ElichikaTake/003_beachday_seaguil_01#2": (40, [59455], [16744], 5),
        }},
    ("st003", "0540"): {
        "unrolledKeys": 514695, "K1": 0, "K2": 99035, "K3": 72947, "K4": 5194308,
        "groups": {
            "ElichikaTake/003_beachday_seaguil_01#0": (68, [98116], [28148], 3),
            "ElichikaTake/003_beachday_seaguil_01#1": (62, [99035], [28055], 3),
            "ElichikaTake/003_beachday_seaguil_01#2": (40, [59455], [16744], 3),
        }},
    ("st011", "0510"): {
        "unrolledKeys": 84140, "K1": 0, "K2": 15071, "K3": 12551, "K4": 661476,
        "groups": {
            "ElichikaTake/flagmove_min+flagmove_max#0": (9, [15071, 12141], [5619, 4529], 8),
            "ElichikaTake/chandelier_move#0": (5, [4808], [2399], 3),
            "ElichikaTake/grass_ray#0": (1, [6], [4], 5),
        }},
    ("st014", "0510"): {
        "unrolledKeys": 71638, "K1": 6, "K2": 2580, "K3": 2718, "K4": 132932,
        "groups": {
            "ElichikaTake/bg_sway#0": (2, [1198], [479], 16),
            "ElichikaTake/flag#0": (22, [2580], [1276], 13),
            "ElichikaTake/hundle_rotate#0": (2, [725], [361], 12),
            "ElichikaTake/sail_front_sway#0": (2, [365], [361], 12),
            "ElichikaTake/sail_rear_sway#0": (3, [843], [241], 28),
        }},
    ("st014", "0540"): {
        "unrolledKeys": 80134, "K1": 6, "K2": 2580, "K3": 2718, "K4": 132932,
        "groups": {
            "ElichikaTake/bg_sway#0": (2, [1198], [479], 11),
            "ElichikaTake/flag#0": (22, [2580], [1276], 23),
            "ElichikaTake/hundle_rotate#0": (2, [725], [361], 8),
            "ElichikaTake/sail_front_sway#0": (2, [365], [361], 8),
            "ElichikaTake/sail_rear_sway#0": (3, [843], [241], 18),
        }},
    ("st015", "0510"): {
        "unrolledKeys": 350933, "K1": 0, "K2": 11861, "K3": 14530, "K4": 471856,
        "groups": {
            "ElichikaTake/015_balloon#0": (50, [11861], [5881], 28),
            "ElichikaTake/015_flag#0": (3, [732], [363], 28),
            "ElichikaTake/015_merryroll#0": (13, [8837], [8006], 7),
            "ElichikaTake/015_kanransya#0": (1, [1120], [280], 14),
        }},
    ("st015", "0540"): {
        "unrolledKeys": 209144, "K1": 0, "K2": 11861, "K3": 14530, "K4": 471856,
        "groups": {
            "ElichikaTake/015_balloon#0": (50, [11861], [5881], 18),
            "ElichikaTake/015_flag#0": (3, [732], [363], 18),
            "ElichikaTake/015_merryroll#0": (13, [8837], [8006], 6),
            "ElichikaTake/015_kanransya#0": (1, [1120], [280], 10),
        }},
}


@unittest.skipUnless(_PACS and _ST011 and _SONG and _TOOLS,
                     "Set SIFAC_TEST_STAGE_PAC_DIR (the SIFAC stage PACs), ELICHIKA_TEST_ST011_INPUTS (the 0510 "
                     "btlb/scd), SIFAC_TEST_0540_SONG_DIR (SIFAC live/0540) and SIFAC_TOOLS_DIR.")
class StoredVsUnrolledSongTest(unittest.TestCase):
    """The frame-by-frame proof over full songs: the stored (looped) takes against the unrolled ones."""

    maxDiff = None
    _stages = {}

    def run_song(self, name, song_id):
        from test_stage_take_engine_rules import _songs, _take_lanes
        from webtools.core import sifac_stage_source

        if name not in self._stages:
            pac = Path(_PACS) / f"{name}.pac"
            stage = sifac_stage_source.load_native(pac, skinned_draws=True)
            self._stages[name] = stage, read_take_sources(pac, expected_sha256=stage["sha256"]), pac
        stage, sources, pac = self._stages[name]
        song = _songs()[song_id]
        lanes = _take_lanes(stage, song, pac)
        stage = {**stage, "sourceSpotlightRotations": {}}
        with patch.object(stage_scene_takes, "MAX_KEYS", 10 ** 8):  # the unrolled reference only
            unrolled, unrolled_receipt = compile_takes(stage, lanes, song["duration"], sources=sources,
                                                       l0_lane_ends=True)
        curves, receipt, document = compile_takes(stage, lanes, song["duration"], sources=sources, l0_lane_ends=True,
                                                  take_storage="stored")
        main, moved = split(unrolled, document)
        self.assertEqual(curves, main)
        self.assertEqual({(curve["path"], curve["property"]) for curve in moved}, emitted_axes(document))
        self.assertEqual(receipt["activations"], unrolled_receipt["activations"])
        self.assertEqual(sorted(map(repr, receipt["overrides"])), sorted(map(repr, unrolled_receipt["overrides"])))
        self.conserves_keys(stage, sources, document)
        report = compare(unrolled, document, song["duration"])
        report["nativeValues"] = self.native_matches(song["duration"], curves, document)
        budget = receipt["storedBudget"]
        groups = {row["name"]: (row["targets"], row["axisKeys"], row["sourceRecords"], row["timelineClips"])
                  for row in receipt["storedGroups"]}
        return {"unrolledKeys": unrolled_receipt["transformKeys"], "K1": budget["K1"]["mainTransformKeys"],
                "K2": budget["K2"]["largestChunkAxisKeys"], "K3": budget["K3"]["storedRecords"],
                "K4": self.timeline_bytes(stage, song["duration"], curves, document), "groups": groups}, report

    def native_matches(self, duration, curves, document):
        """The MVSTG06 editor packet of the song through the host build of the editor decoder and evaluator: its lane
        clock and float32 values are bitwise the Python model (S) at every compared sample."""
        import shutil

        from stage_scene_motion import encode_motion
        from test_stage_scene_motion import assert_native_matches_python

        if not shutil.which("c++"):
            return None
        packet = encode_motion({"duration": duration, "curves": curves, "storedTakes": document}, 101, "Stage", "Rig")
        return assert_native_matches_python(self, packet, document, sample_times(document["groups"], duration))

    def timeline_bytes(self, stage, duration, curves, document):
        """K4: the stored take streams (take and rest clips) of every child track; with the Timeline donor also the
        written bundle round trip (main clip without the stage's material and laser channels)."""
        from stage_timeline_takes import add_take_tracks, prepare_take_tracks, stream_bytes
        from stage_timeline_transforms import stream_motion, write_timeline

        rigs = base.transforms_of(stage["hierarchy"]["nodes"])
        motion = {"duration": duration, "curves": curves, "storedTakes": document}
        rest, tracks = prepare_take_tracks(motion, rigs, (curves,))
        # These stages use every motion. Only rest poses without a rest window may be omitted.
        total = 0
        for track in tracks:
            used = {row["clip"] for row in track["rows"]}
            self.assertEqual(used - {None}, set(range(len(track["clips"]))))
            total += sum(stream_bytes(clip["motion"]) for clip in track["clips"])
            if None in used:
                total += stream_bytes(track["rest"]["motion"])
        donor = os.environ.get("ELICHIKA_TEST_TIMELINE_DONOR")
        if donor:
            main = stream_motion(motion, rigs, generated_curves=(rest,))
            raw, _ = write_timeline(Path(donor).read_bytes(), main, "/Target/Rig")
            _, receipt = add_take_tracks(raw, tracks, main)
            self.assertEqual(receipt["K4"]["totalStreamBytes"] - receipt["K4"]["mainStreamBytes"], total)
            self.assertEqual([row["timelineClips"] for row in receipt["tracks"]],
                             [len(track["rows"]) for track in tracks])
        return total

    def conserves_keys(self, stage, sources, document):
        """Each varying source key appears exactly once across groups and chunks, bit for bit."""
        names = {}
        paths = base.paths_of(stage["hierarchy"]["nodes"])
        joints = {}
        for path, row in zip(paths, stage["hierarchy"]["nodes"]):
            names[path] = row["name"]
            joints[row["name"]] = row
        seen = set()
        for group in document["groups"]:
            for index, target in enumerate(group["targets"]):
                joint, prop = names[target["path"]], stored_takes.SOURCE_PROPERTIES[target["property"]]
                for clip in group["clips"]:
                    key = target["path"], target["property"], clip["take"]
                    self.assertNotIn(key, seen)
                    seen.add(key)
                    data = clip["channels"][index]
                    source = sources[clip["take"]]
                    channel = source["channels"].get((joint, prop))
                    if "value" in data or channel is None:
                        continue
                    basis = stage_scene_takes._BASIS[prop]
                    times, values = (rotations._key_values(channel, basis, source["fps"], joints[joint][prop])
                                     if prop == "rotation" else
                                     stage_scene_takes._vector_key_values(channel, basis, source["fps"]))
                    self.assertEqual(data["times"], times)
                    for axis in target["varying"]:
                        column = "xyzw".index(axis)
                        self.assertEqual([row[column] for row in data["values"]], [row[column] for row in values])

    def check(self, name, song_id, expected):
        pins, report = self.run_song(name, song_id)
        if os.environ.get("ELICHIKA_TEST_VERBOSE"):
            print(f"\n{name} {song_id} {report}\nPINS {pins!r}")
        self.assertEqual(pins, expected)
        self.assertLessEqual(report["cutRotation"], DELTA_REP)
        self.assertLessEqual(report["timelineClockUlps"], 1.)

    def test_st003_0510(self):
        self.check("st003", "0510", SONGS.get(("st003", "0510")))

    def test_st003_0540(self):
        self.check("st003", "0540", SONGS.get(("st003", "0540")))

    def test_st015_0510(self):
        self.check("st015", "0510", SONGS.get(("st015", "0510")))

    def test_st015_0540(self):
        self.check("st015", "0540", SONGS.get(("st015", "0540")))

    def test_st014_0510_control(self):
        self.check("st014", "0510", SONGS.get(("st014", "0510")))

    def test_st014_0540_control(self):
        self.check("st014", "0540", SONGS.get(("st014", "0540")))

    def test_st011_0510_control(self):
        self.check("st011", "0510", SONGS.get(("st011", "0510")))


_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
_SKIN = os.environ.get("ELICHIKA_TEST_STAGE_SKIN_TEMPLATE")
_LASER = os.environ.get("SIFAC_TEST_LASER_TEXTURE")


@unittest.skipUnless(_PACS and _ST011 and _SONG and _STOCK and _SKIN and _LASER and _TOOLS,
                     "Set SIFAC_TEST_STAGE_PAC_DIR, ELICHIKA_TEST_ST011_INPUTS (the 0510 btlb/scd and "
                     "character_params.bin), SIFAC_TEST_0540_SONG_DIR, SIFAC_TEST_LASER_TEXTURE, "
                     "ELICHIKA_TEST_STAGE_BLEND_STOCK, ELICHIKA_TEST_STAGE_SKIN_TEMPLATE and SIFAC_TOOLS_DIR.")
class PrepareStoredStageTest(unittest.TestCase):
    """prepare_stage with the full option set and take_storage="stored" under the unchanged MAX_KEYS / MAX_BYTES."""

    def prepare(self, name, song_id):
        import sifac_0540_stage
        import stage_scene_motion
        from test_stage_take_engine_rules import _songs
        from tempfile import TemporaryDirectory

        self.assertEqual((stage_scene_motion.MAX_KEYS, stage_scene_motion.MAX_BYTES), (100_000, 5 << 20))
        stock, inputs = Path(_STOCK), Path(_ST011)
        compiled = []
        original = sifac_0540_stage._transform_curves

        def spy(*args):
            compiled.append(original(*args))
            return compiled[-1]

        with TemporaryDirectory() as folder, patch.object(sifac_0540_stage, "_transform_curves", spy):
            root = Path(folder)
            (root / "common").mkdir()
            (root / "common/character_params.bin").write_bytes((inputs / "character_params.bin").read_bytes())
            (root / "common/laserbeam1.btx").write_bytes(Path(_LASER).read_bytes())
            try:
                _, motion, receipt = sifac_0540_stage.prepare_stage(
                    root, stock / "stage.unity3d", stock / "stage-shader.unity3d", stock / "stage-cube.unity3d",
                    stock / "laser-shader.unity3d", standalone_output=root / "standalone",
                    stage_pac=Path(_PACS) / f"{name}.pac", **_songs()[song_id], controller_palette=(6, 6),
                    skip_empty_laser_rig=True, source_render_states=True, source_draw_order=True,
                    byte_quantized_ramps=True, time_varying_takes=True, l0_lane_ends=True, loop2="finish_cycle_hold",
                    material_lane_ends=True, skinned_draws=True, skin_template=Path(_SKIN), take_storage="stored")
            except ValueError as error:
                return compiled, error
        return compiled, (motion, receipt)

    def check(self, name, song_id, groups, records):
        compiled, (motion, receipt) = self.prepare(name, song_id)
        self.assertEqual(len(compiled), 1)
        self.assertEqual(len(motion["storedTakes"]["groups"]), groups)
        self.assertEqual(motion["curves"], [])
        budget = receipt["timeVaryingTakes"]["storedBudget"]
        self.assertEqual(budget["K1"], {"mainTransformKeys": 0})
        self.assertLessEqual(budget["K2"]["largestChunkAxisKeys"], 100_000)
        self.assertEqual(budget["K3"], {"curveKeys": 0, "materialKeys": sum(len(curve["keys"]) for curve in
                                                                             motion["materialCurves"]),
                                        "storedRecords": records, "total": budget["K3"]["total"],
                                        "maxKeys": 100_000, "fits": True})
        return receipt

    def test_st003_0510(self):
        self.check("st003", "0510", 3, 72_947)

    def test_st003_0540(self):
        self.check("st003", "0540", 3, 72_947)

    def test_st015_0540(self):
        self.check("st015", "0540", 4, 14_530)

    def test_st015_0510(self):
        # Decision D29 M3: the PS4 laser loader (eboot 0x22c2e0) binds a gimmick attachment by joint name prefix, one
        # emitter per matching joint. ModTools f7da3be binds st015 record 3 'locate_ef_laser_' to its four prefix
        # joints locate_ef_laser_001-004, so st015 x 0510, which the exact-name rule refused at the laser step after
        # the take step, now builds; the take step itself is unchanged (4 groups, 14530 stored records).
        receipt = self.check("st015", "0510", 4, 14_530)
        self.assertEqual(receipt["laserEmitters"], 4)


if __name__ == "__main__":
    unittest.main()
