"""The offline G6 checker against a simulated device capture of stored takes.

The simulated client plays each child track as Unity would (``timeline_clocks``, then the take clip curves through
the streamed float32 model, rotations normalized) and the capture is written in the observer's JSON-lines layout.
"""

import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import unittest.mock

import numpy as np

from check_stored_take_capture import check, main, unity_curve
from stage_stored_takes import AXES, FIELDS, normalize32, take_clip_curves, timeline_clocks, timeline_plan
import test_stage_scene_takes as base
from test_stage_scene_takes import NODES, RAY, SWING, clip_end, event
import test_stage_stored_takes as stored_tests


DURATION = 8.
LANES = [{"id": "swing", "events": [event("swing", .5, 2.2, order=1, mode=1),
                                    event("swing", 3.2, .034, order=2, mode=1, clip_in=2.2),
                                    event("swing", 4., 2., order=3, mode=1, clip_in=2.234)]},
         {"id": "ray", "events": [clip_end(event("ray", 1., 3.5, order=4), 4.5),
                                  clip_end(event("ray", 5., 2., order=5), 5.6)]}]
WEIGHTS = {"output": 1, "track": 1, "layerCount": 3, "layers": [1, 1, 1]}
MAIN = {"path": "root", "property": "localPosition.x", "keys": [[0., 0., .5, .5], [8., 4., .5, .5]]}
PROBES = [{"name": "root", "path": "root", "kind": "localPosition"}]


def device_values(group, times):
    """The simulated client: per target (n, 3 or 4) float32 values on the Timeline clock."""
    rows = timeline_plan(group, DURATION)
    index, local = timeline_clocks(rows, times)
    out = []
    for target_index, target in enumerate(group["targets"]):
        prop = target["property"]
        values = np.tile(np.array(target["rest"], dtype=np.float32), (len(times), 1))
        for clip_index in range(len(group["clips"])):
            mask = np.array([k >= 0 and rows[k]["clip"] == clip_index for k in index])
            if not mask.any():
                continue
            curves = {curve["property"]: curve["keys"] for curve in take_clip_curves(group, clip_index)
                      if curve["path"] == target["path"]}
            for axis_index, axis in enumerate(AXES[prop]):
                keys = curves.get(f"{prop}.{axis}")
                if keys is not None:
                    values[mask, axis_index] = unity_curve(keys, local[mask])
        out.append(normalize32(values) if prop == "localRotation" else values)
    return out


def capture_lines(document, times, frames, joints, probes=PROBES, probe_values=None, loading=0, tracks=True,
                  delta=1 / 60):
    """One drain line per 24 frames with the load readback first. ``loading`` rows of the MV load (no director yet)
    come first; by default the probe follows the main curve ``MAIN``."""
    transforms = base.transforms_of(NODES)
    poses = {joint["path"]: np.tile(np.concatenate([np.array(list(transforms[joint["path"]][FIELDS[prop]].values()),
                                                              dtype=np.float32)
                                                     for prop in ("localPosition", "localRotation", "localScale")]),
                                     (len(times), 1)) for joint in joints}
    for group in document["storedTakes"]["groups"]:
        for target, values in zip(group["targets"], device_values(group, times)):
            offset = {"localPosition": 0, "localRotation": 3, "localScale": 7}[target["property"]]
            poses[target["path"]][:, offset:offset + values.shape[1]] = values
    tracks_of = []
    for group in document["storedTakes"]["groups"]:
        rows = timeline_plan(group, DURATION)
        takes = [clip["take"] for clip in group["clips"]]
        tracks_of.append({"name": group["name"], "parent": "Stage", "parentChildren": len(document["storedTakes"]["groups"]),
                       "clipCount": len(rows), "clips": [{
                           "start": row["start"], "duration": row["duration"], "clipIn": row["clipIn"],
                           "timeScale": row["timeScale"], "preExtrapolationMode": 1, "postExtrapolationMode": 1,
                           "preExtrapolationTime": row["preExtrapolationTime"],
                           "postExtrapolationTime": None if row["postExtrapolationTime"] == float("inf")
                           else row["postExtrapolationTime"],
                           "name": "rest" if row["clip"] is None else takes[row["clip"]]} for row in rows]})
    if probe_values is None:
        main = unity_curve(MAIN["keys"], times)
        probe_values = lambda index: [[float(main[index]), 0., 0.]]  # noqa: E731
    first = int(frames[0]) - loading
    rows = [[first + index, None, None, delta, (first + index) * delta, None, None, None] for index in range(loading)]
    rows += [[int(frame), float(time), None, delta, int(frame) * delta,
              [[float(value) for value in poses[joint["path"]][index]] for joint in joints], probe_values(index),
              {**WEIGHTS, "layers": list(WEIGHTS["layers"])}]
             for index, (frame, time) in enumerate(zip(frames, times))]
    load = {"frame": int(frames[0]), "graph": {"handle": {"pointer": "0x10", "version": 1}}}
    if tracks:
        load["tracks"] = {"tracks": tracks_of}
    lines = []
    for start in range(0, len(rows), 24):
        lines.append({"rows": rows[start:start + 24], "joints": joints, "probes": probes,
                      "loads": [load] if start == 0 else []})
    return lines


class CheckStoredTakeCaptureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        curves, _, stored = stored_tests.CompileStoredTest().compile([SWING, RAY], LANES, DURATION, l0_lane_ends=True)
        cls.document = {"duration": DURATION, "curves": [*curves, MAIN], "storedTakes": stored}
        cls.joints = [{"name": "bone", "path": "root/bone"}, {"name": "ray", "path": "root/ray"}]
        cls.frames = np.arange(120, 120 + int(DURATION * 60) - 1)
        cls.times = (cls.frames - 120) / 60

    def lines(self, **options):
        return capture_lines(self.document, self.times, self.frames, self.joints, **options)

    def run_check(self, lines, reference=None, document=None, timeline=None):
        with TemporaryDirectory() as directory:
            path, other = Path(directory) / "capture.jsonl", Path(directory) / "reference.jsonl"
            path.write_text("".join(json.dumps(line) + "\n" for line in lines))
            if reference is not None:
                other.write_text("".join(json.dumps(line) + "\n" for line in reference))
            return check(document or self.document, path, other if reference is not None else None, timeline)

    def reference(self, **options):
        """The unrolled reference of the same stage: same probe spec, no stored take tracks."""
        return self.lines(tracks=False, **options)

    def test_a_faithful_client_passes_on_its_own_frame_time(self):
        self.assertEqual(len(self.document["storedTakes"]["groups"]), 2)
        report = self.run_check(self.lines(loading=90), self.reference(loading=90))
        self.assertTrue(report["passed"], report["criteria"])
        self.assertEqual(report["notEvaluated"], [])
        self.assertEqual(report["joints"]["alignment"], "same")
        self.assertGreater(report["joints"]["same"]["compared"], 900)
        self.assertGreater(report["joints"]["same"]["boundaryFrames"], 0)
        self.assertEqual(report["readback"]["tracks"], 2)
        self.assertEqual(report["weights"]["weighted"], len(self.frames))
        self.assertEqual(report["mainLayer"]["checked"], 1)
        self.assertEqual((report["frameTime"]["loadingFrames"], report["frameTime"]["graphFrame"]), (91, 120))

    def test_a_capture_one_frame_behind_the_animation_passes_on_the_previous_time(self):
        lagged = np.concatenate([[0.], self.times[:-1]])
        main = unity_curve(MAIN["keys"], lagged)
        lines = capture_lines(self.document, lagged, self.frames, self.joints,
                              probe_values=lambda index: [[float(main[index]), 0., 0.]])
        for line in lines:
            for row, time in zip(line["rows"], self.times[[np.flatnonzero(self.frames == row[0])[0]
                                                           for row in line["rows"]]]):
                row[1] = float(time)
        report = self.run_check(lines)
        self.assertEqual(report["joints"]["alignment"], "previous")
        self.assertTrue(report["joints"]["passed"], report["joints"])
        self.assertTrue(report["mainLayer"]["passed"], report["mainLayer"])

    def test_main_layer_probes_need_a_model_and_never_pass_unchecked(self):
        probes = [*PROBES, {"name": "laser", "path": "laser", "kind": "activeSelf"},
                  {"name": "bone", "path": "root/bone", "kind": "localRotation"},
                  {"name": "lamp", "path": "lamp", "kind": "materialColor", "property": "_TintColor"}]
        main = unity_curve(MAIN["keys"], self.times)
        lines = self.lines(probes=probes, probe_values=lambda index: [[float(main[index]), 0., 0.], index >= 120,
                                                                       [0., 0., 0., 1.], [1., 1., 1., 1.]])
        report = self.run_check(lines)
        position, laser, bone, lamp = report["mainLayer"]["probes"]
        self.assertEqual((position["checked"], position["compared"], position["violations"], position["passed"]),
                         (True, len(self.frames), 0, True))
        for entry in (laser, bone, lamp):
            self.assertEqual((entry["checked"], entry["passed"]), (False, None))
        self.assertRegex(laser["reason"], "--timeline")
        self.assertRegex(bone["reason"], "stored property")
        self.assertRegex(lamp["reason"], "shared material")
        self.assertEqual([change["value"] for change in laser["changes"]], [False, True])
        self.assertEqual(laser["changes"][1]["frame"], 240)
        self.assertTrue(report["criteria"]["U1 main layer"])
        lines[2]["rows"][0][6][0][0] += 1e-3
        self.assertEqual(self.run_check(lines)["mainLayer"]["probes"][0]["violations"], 1)
        # A capture whose probes all lack a model (the st003 / st015 main curves are empty) proves nothing about U1.
        unmodelled = self.lines(probes=probes[1:], probe_values=lambda index: [True, [0., 0., 0., 1.], [1.] * 4])
        report = self.run_check(unmodelled, self.reference(probes=probes[1:],
                                                           probe_values=lambda index: [True, [0., 0., 0., 1.],
                                                                                       [1.] * 4]))
        self.assertEqual((report["mainLayer"]["checked"], report["criteria"]["U1 main layer"]), (0, None))
        self.assertEqual((report["notEvaluated"], report["passed"]), (["U1 main layer"], False))

    @unittest.skipUnless(os.environ.get("ELICHIKA_TEST_TIMELINE_DONOR"),
                         "Set ELICHIKA_TEST_TIMELINE_DONOR (the verified stage Timeline donor).")
    def test_the_built_main_clip_models_generated_rig_curves_and_activations(self):
        """With --timeline the main-layer model is the written main clip: here a generated beam row curve and its
        GameObject activation, which the motion document does not hold (as the laser rig of st003)."""
        from stage_stored_takes import rest_curves
        from stage_timeline_transforms import f32, stream_motion, write_timeline

        transforms = {**base.transforms_of(NODES), "root/beam": {}, "root/beam/Row": base.transforms_of(NODES)["root"]}
        beam = [{"path": "root/beam/Row", "property": "localPosition.x",
                 "keys": [[0., 0., 0, 0, True], [f32(2.5), .75, 0, 0, True], [f32(6.), -.5, 0, 0, True]]}]
        gate = [(0., 0), (f32(2.5), 1), (f32(6.), 0)]
        motion = stream_motion(self.document, transforms, generated_curves=(beam, rest_curves(
            self.document["storedTakes"]["groups"], transforms)), activation={"root/beam": gate})
        raw, _ = write_timeline(Path(os.environ["ELICHIKA_TEST_TIMELINE_DONOR"]).read_bytes(), motion, "/Target/Rig")
        probes = [*PROBES, {"name": "row", "path": "root/beam/Row", "kind": "localPosition"},
                  {"name": "beam", "path": "root/beam", "kind": "activeSelf"}]
        row = unity_curve(beam[0]["keys"], self.times)
        main = unity_curve(MAIN["keys"], self.times)
        active = (self.times.astype(np.float32) >= np.float32(2.5)) & (self.times.astype(np.float32) < np.float32(6.))

        def values(index):
            return [[float(main[index]), 0., 0.], [float(row[index]), 0., 0.], bool(active[index])]

        with TemporaryDirectory() as directory:
            timeline = Path(directory) / "timeline.unity3d"
            timeline.write_bytes(raw)
            lines = self.lines(probes=probes, probe_values=values)
            report = self.run_check(lines, timeline=timeline)
            entries = report["mainLayer"]["probes"]
            self.assertEqual([(entry["checked"], entry["violations"]) for entry in entries],
                             [(True, 0), (True, 0), (True, 0)])
            self.assertEqual(entries[2]["boundaryMismatches"], 0)
            self.assertEqual(entries[0]["compared"], len(self.frames))
            lines[11]["rows"][4][6][2] = not lines[11]["rows"][4][6][2]  # frame 388, 4.47 s: no toggle near it
            lines[5]["rows"][7][6][1][0] += 1e-3
            report = self.run_check(lines, timeline=timeline)
            self.assertEqual([entry["violations"] for entry in report["mainLayer"]["probes"]], [0, 1, 1])
            self.assertFalse(report["criteria"]["U1 main layer"])

    def test_weights_are_judged_on_the_playing_frames(self):
        clean = self.lines(loading=30)
        self.assertTrue(self.run_check(clean)["weights"]["passed"])  # load rows without a director or graph
        weights = copy.deepcopy(clean)
        weights[5]["rows"][5][7]["layers"][2] = 0.75
        report = self.run_check(weights)
        self.assertEqual((report["weights"]["passed"], report["weights"]["notOneCount"], report["passed"]),
                         (False, 1, False))
        late = copy.deepcopy(clean)
        late[1]["rows"][6][7] = late[1]["rows"][7][7] = None  # frames 120 (t = 0) and 121 (t = 1/60)
        report = self.run_check(late)["weights"]
        self.assertEqual((report["passed"], report["unweightedPlaying"]), (False, [121]))  # weight 1 from play (U2)

    def test_a_one_frame_blend_at_a_clip_boundary_is_accepted(self):
        clean = self.lines()
        at = int(np.flatnonzero(self.times == 4.)[0])  # the third swing activation starts at 4 s
        line, index = divmod(at, 24)
        blended = copy.deepcopy(clean)
        blended[line]["rows"][index][5][0][4] += 1e-2  # root/bone localRotation.y at the boundary frame
        report = self.run_check(blended)["joints"]
        self.assertEqual((report["same"]["boundaryBadFrames"], report["same"]["failedFrames"], report["passed"]),
                         (1, 0, True))
        line, index = divmod(at + 1, 24)
        blended[line]["rows"][index][5][0][4] += 1e-2  # a second frame at the same boundary
        report = self.run_check(blended)["joints"]
        self.assertEqual((report["same"]["boundaryExcessFrames"], report["passed"]), (1, False))

    def test_frame_time_needs_a_like_for_like_reference(self):
        lines = self.lines(loading=60)
        self.assertEqual(self.run_check(lines)["criteria"]["U7 frame time"], None)
        other_spec = self.reference(loading=60, probes=[{**PROBES[0], "name": "other"}])
        report = self.run_check(lines, other_spec)
        self.assertEqual((report["criteria"]["U7 frame time"], report["frameTimeNotComparable"]),
                         (None, "the reference capture used another probe spec"))
        stored_reference = self.lines(loading=60)
        self.assertEqual(self.run_check(lines, stored_reference)["frameTimeNotComparable"],
                         "the reference capture has stored take tracks")
        self.assertTrue(self.run_check(lines, self.reference(loading=60))["criteria"]["U7 frame time"])
        stalled = copy.deepcopy(lines)
        for line in stalled:  # a 0.2 s load stall at frame 100 (before play): later realtimes shift
            for row in line["rows"]:
                if row[0] >= 100:
                    row[4] += .2
        report = self.run_check(stalled, self.reference(loading=60))
        self.assertAlmostEqual(report["frameTime"]["maxGapLoading"], .2 + 1 / 60)
        self.assertAlmostEqual(report["frameTime"]["loadSeconds"] - report["referenceFrameTime"]["loadSeconds"], .2)
        self.assertFalse(report["criteria"]["U7 frame time"])
        slow = self.lines(loading=60, delta=1 / 50)
        self.assertFalse(self.run_check(slow, self.reference(loading=60))["criteria"]["U7 frame time"])

    def test_each_criterion_fails_on_its_own_defect(self):
        clean = self.lines()
        readback = copy.deepcopy(clean)
        readback[0]["loads"][0]["tracks"]["tracks"][0]["clips"][2]["clipIn"] += 1e-6
        report = self.run_check(readback)
        self.assertEqual([row["field"] for row in report["readback"]["mismatches"]], ["clipIn"])
        self.assertFalse(report["passed"])
        moved = copy.deepcopy(clean)
        moved[10]["rows"][3][5][1][2] += 1e-3  # root/ray localPosition.z
        report = self.run_check(moved)
        self.assertEqual(report["joints"]["same"]["violations"], 1)
        self.assertFalse(report["passed"])
        turned = copy.deepcopy(clean)
        quaternion = np.array(turned[10]["rows"][3][5][0][3:7])
        turned[10]["rows"][3][5][0][3:7] = list(quaternion * 1.00001)  # off the unit norm
        self.assertFalse(self.run_check(turned)["joints"]["passed"])

    def test_the_exit_status_separates_failed_from_not_evaluated(self):
        with TemporaryDirectory() as directory:
            motion, capture = Path(directory) / "motion.json", Path(directory) / "capture.jsonl"
            motion.write_text(json.dumps(self.document))
            capture.write_text("".join(json.dumps(line) + "\n" for line in self.lines()))
            with open(os.devnull, "w") as sink, unittest.mock.patch("sys.stdout", sink):
                self.assertEqual(main(["--motion", str(motion), "--capture", str(capture)]), 2)  # no reference
                bad = self.lines()
                bad[10]["rows"][3][5][1][2] += 1e-3
                capture.write_text("".join(json.dumps(line) + "\n" for line in bad))
                self.assertEqual(main(["--motion", str(motion), "--capture", str(capture)]), 1)


if __name__ == "__main__":
    unittest.main()
