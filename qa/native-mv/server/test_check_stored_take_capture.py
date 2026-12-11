"""The offline G6 checker against a simulated device capture of stored takes.

The simulated client plays each child track as Unity would (``timeline_clocks``, then the take clip curves through
the streamed float32 model, rotations normalized) and the capture is written in the observer's JSON-lines layout.
"""

import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from check_stored_take_capture import check, unity_curve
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


def capture_lines(document, times, frames, joints):
    """One drain line per 24 frames with the load readback first."""
    transforms = base.transforms_of(NODES)
    poses = {joint["path"]: np.tile(np.concatenate([np.array(list(transforms[joint["path"]][FIELDS[prop]].values()),
                                                              dtype=np.float32)
                                                     for prop in ("localPosition", "localRotation", "localScale")]),
                                     (len(times), 1)) for joint in joints}
    for group in document["storedTakes"]["groups"]:
        for target, values in zip(group["targets"], device_values(group, times)):
            offset = {"localPosition": 0, "localRotation": 3, "localScale": 7}[target["property"]]
            poses[target["path"]][:, offset:offset + values.shape[1]] = values
    tracks = []
    for group in document["storedTakes"]["groups"]:
        rows = timeline_plan(group, DURATION)
        takes = [clip["take"] for clip in group["clips"]]
        tracks.append({"name": group["name"], "parent": "Stage", "parentChildren": len(document["storedTakes"]["groups"]),
                       "clipCount": len(rows), "clips": [{
                           "start": row["start"], "duration": row["duration"], "clipIn": row["clipIn"],
                           "timeScale": row["timeScale"], "preExtrapolationMode": 1, "postExtrapolationMode": 1,
                           "preExtrapolationTime": row["preExtrapolationTime"],
                           "postExtrapolationTime": None if row["postExtrapolationTime"] == float("inf")
                           else row["postExtrapolationTime"],
                           "name": "rest" if row["clip"] is None else takes[row["clip"]]} for row in rows]})
    rows = [[int(frame), float(time), None, 1 / 60, None,
             [[float(value) for value in poses[joint["path"]][index]] for joint in joints], [],
             {**WEIGHTS, "layers": list(WEIGHTS["layers"])}]
            for index, (frame, time) in enumerate(zip(frames, times))]
    lines = []
    for start in range(0, len(rows), 24):
        lines.append({"rows": rows[start:start + 24], "joints": joints, "probes": [],
                      "loads": [{"frame": int(frames[0]), "tracks": {"tracks": tracks}}] if start == 0 else []})
    return lines


class CheckStoredTakeCaptureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        curves, _, stored = stored_tests.CompileStoredTest().compile([SWING, RAY], LANES, DURATION, l0_lane_ends=True)
        cls.document = {"duration": DURATION, "curves": curves, "storedTakes": stored}
        cls.joints = [{"name": "bone", "path": "root/bone"}, {"name": "ray", "path": "root/ray"}]
        cls.frames = np.arange(120, 120 + int(DURATION * 60) - 1)
        cls.times = (cls.frames - 120) / 60

    def run_check(self, lines):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "capture.jsonl"
            path.write_text("".join(json.dumps(line) + "\n" for line in lines))
            return check(self.document, path)

    def test_a_faithful_client_passes_on_its_own_frame_time(self):
        self.assertEqual(len(self.document["storedTakes"]["groups"]), 2)
        report = self.run_check(capture_lines(self.document, self.times, self.frames, self.joints))
        self.assertTrue(report["passed"], report)
        self.assertEqual(report["joints"]["alignment"], "same")
        self.assertGreater(report["joints"]["same"]["compared"], 900)
        self.assertGreater(report["joints"]["same"]["boundaryFrames"], 0)
        self.assertEqual(report["readback"]["tracks"], 2)
        self.assertEqual(report["weights"]["weighted"], len(self.frames))

    def test_a_capture_one_frame_behind_the_animation_passes_on_the_previous_time(self):
        lagged = np.concatenate([[0.], self.times[:-1]])
        lines = capture_lines(self.document, lagged, self.frames, self.joints)
        for line in lines:
            for row, time in zip(line["rows"], self.times[[np.flatnonzero(self.frames == row[0])[0]
                                                           for row in line["rows"]]]):
                row[1] = float(time)
        report = self.run_check(lines)
        self.assertEqual(report["joints"]["alignment"], "previous")
        self.assertTrue(report["joints"]["passed"], report["joints"])

    def test_main_layer_probes_follow_their_main_curve(self):
        curve = {"path": "root", "property": "localPosition.x", "keys": [[0., 0., .5, .5], [8., 4., .5, .5]]}
        document = {**self.document, "curves": [curve]}
        lines = capture_lines(self.document, self.times, self.frames, self.joints)
        values = unity_curve(curve["keys"], self.times)
        for line in lines:
            line["probes"] = [{"name": "root", "path": "root", "kind": "localPosition"},
                              {"name": "laser", "path": "laser", "kind": "activeSelf"}]
            for row in line["rows"]:
                at = int(np.flatnonzero(self.frames == row[0])[0])
                row[6] = [[float(values[at]), 0., 0.], at >= 120]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "capture.jsonl"
            path.write_text("".join(json.dumps(line) + "\n" for line in lines))
            report = check(document, path)
            position, laser = report["probes"]
            self.assertEqual((position["compared"], position["violations"], position["passed"]),
                             (len(self.frames), 0, True))
            self.assertEqual([change["value"] for change in laser["changes"]], [False, True])
            self.assertEqual(laser["changes"][1]["frame"], 240)
            lines[2]["rows"][0][6][0][0] += 1e-3
            path.write_text("".join(json.dumps(line) + "\n" for line in lines))
            self.assertEqual(check(document, path)["probes"][0]["violations"], 1)

    def test_each_criterion_fails_on_its_own_defect(self):
        clean = capture_lines(self.document, self.times, self.frames, self.joints)
        weights = copy.deepcopy(clean)
        weights[3]["rows"][5][7]["layers"][2] = 0.75
        report = self.run_check(weights)
        self.assertEqual((report["weights"]["passed"], report["weights"]["notOneCount"], report["passed"]),
                         (False, 1, False))
        late = copy.deepcopy(clean)
        late[0]["rows"][0][7] = None
        self.assertFalse(self.run_check(late)["weights"]["passed"])  # weight 1 from the first frame (U2)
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


if __name__ == "__main__":
    unittest.main()
