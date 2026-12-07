"""Check that both original stage clocks address the same trajectory rows."""

from copy import deepcopy
import json
import os
from pathlib import Path
from struct import calcsize, unpack_from
from types import SimpleNamespace
import unittest

import numpy as np
import UnityPy

from stage_cracker_clock import CLOCK_NODE, MAX_ROWS, ROW_SCALE, cracker_clock_curve
from stage_cracker_clock import registered_cracker_clock_receipt, validate_cracker_basis
from stage_scene_motion import encode_motion
from stage_timeline_laser import next_stamp
from stage_timeline_transforms import stream_motion, transform_tree
from webtools.core.model_animation import _evaluate, _streamed


def transform(parent):
    return {"m_LocalPosition": {"x": 0., "y": 0., "z": 0.}, "m_LocalScale": {"x": 1., "y": 1., "z": 1.},
            "m_LocalRotation": {"x": 0., "y": 0., "z": 0., "w": 1.}, "m_Children": [],
            "m_Father": {"m_FileID": 0, "m_PathID": parent}}


class CrackerClockTest(unittest.TestCase):
    def setUp(self):
        self.root = transform(0)
        self.rig = transform(1)
        self.rig["m_Children"] = [{"m_FileID": 0, "m_PathID": 3}]
        self.paths = {"": self.rig, CLOCK_NODE: transform(2), "Anchor": transform(2)}
        self.scene = SimpleNamespace(objects={
            1: SimpleNamespace(read_typetree=lambda **_: self.root),
            2: SimpleNamespace(read_typetree=lambda **_: self.rig),
        })
        self.anchors = ["Anchor"]
        self.start = 1.0367
        self.count = 95
        self.windows = [{"start": self.start, "end": self.start + self.count / 60,
                         "firstRow": 0, "rowCount": self.count}]

    def clock(self, *, curves=(), rows=95):
        return cracker_clock_curve(self.scene, self.paths, curves, self.anchors, self.windows, 8., table_rows=rows)

    def test_exact_float_boundaries_and_both_original_encoders(self):
        curve = self.clock()
        sidecar = encode_motion({"duration": 8., "curves": [curve]}, 9300001, "AuthoredStage", "AuthoredMesh")
        fmt = "<8sIfIHH"
        magic, _, _, count, scene_length, model_length = unpack_from(fmt, sidecar)
        self.assertEqual((magic, count), (b"MVSTG01\0", 1))
        path_length, prop, key_count = unpack_from("<HBI", sidecar, calcsize(fmt) + scene_length + model_length)
        self.assertEqual((path_length, prop, key_count), (len(CLOCK_NODE), 7, len(curve["keys"])))
        _, bindings, endpoints, words = stream_motion({"duration": 8., "curves": []}, self.paths,
                                                       generated_curves=([curve],))
        self.assertEqual((bindings[0]["typeID"], bindings[0]["attribute"], len(endpoints)), (4, 3, 3))
        channel = _streamed({"curveCount": len(endpoints), "data": words}, None)[0]
        previous = 1.
        for stamp, value, *_ in curve["keys"][1:]:
            before = float(np.nextafter(np.float32(stamp), np.float32(-np.inf)))
            self.assertEqual(_evaluate(channel, before), previous)
            self.assertEqual(_evaluate(channel, stamp), value)
            previous = value
        self.assertEqual(curve["keys"][1][0], next_stamp(self.start))
        self.assertEqual(curve["keys"][-1][1], 1.)

    def test_rejects_scaled_parent_moving_anchor_and_nested_clock(self):
        old = deepcopy(self.root)
        self.root["m_LocalScale"]["x"] = 1.1
        with self.assertRaisesRegex(ValueError, "identity stage scene"):
            self.clock()
        self.root = old
        with self.assertRaisesRegex(ValueError, "ancestor already"):
            self.clock(curves=({"path": "Anchor"},))
        self.paths[CLOCK_NODE]["m_Father"]["m_PathID"] = 1
        with self.assertRaisesRegex(ValueError, "directly on the stage rig"):
            self.clock()

    def test_texture_row_bounds_and_adjacent_cues(self):
        self.windows = [{"start": 0., "end": .05, "firstRow": 0, "rowCount": 3},
                        {"start": .05, "end": .1, "firstRow": MAX_ROWS - 3, "rowCount": 3}]
        curve = self.clock(rows=MAX_ROWS)
        row_at_tick = [round((value - 1) * ROW_SCALE) - 1 for _, value, *_ in curve["keys"]]
        self.assertEqual(row_at_tick, [0, 1, 2, MAX_ROWS - 3, MAX_ROWS - 2, MAX_ROWS - 1, -1])
        with self.assertRaisesRegex(ValueError, "bounded fixed-tick"):
            self.clock(rows=MAX_ROWS + 1)
        self.windows[-1]["rowCount"] = 2
        with self.assertRaisesRegex(ValueError, "cover their exact"):
            self.clock(rows=MAX_ROWS)

    def test_standalone_receipt_requires_both_exact_source_cues_and_contiguous_rows(self):
        windows = [{"start": start, "end": start + count / 60, "firstRow": first, "rowCount": count}
                   for start, first, count in ((48., 0, 320), (79.2, 320, 412))]
        curve = cracker_clock_curve(self.scene, self.paths, (), self.anchors, windows, 110.7, table_rows=732)
        document = {"duration": 110.7, "curves": [curve]}
        receipt = registered_cracker_clock_receipt(document)
        self.assertEqual(receipt["trajectoryRows"], 732)
        self.assertEqual(receipt["cues"][1], {"startSeconds": 79.2, "firstRow": 320, "rowCount": 412})
        curve["keys"][2][1] += 1 / ROW_SCALE
        with self.assertRaisesRegex(ValueError, "exact row"):
            registered_cracker_clock_receipt(document)

    def test_standalone_receipt_uses_authored_song_cue_times(self):
        starts = (3.664 + 4177 / 60, 3.664 + 5056 / 60)
        windows = [{"start": start, "end": start + 3 / 60, "firstRow": index * 3, "rowCount": 3}
                   for index, start in enumerate(starts)]
        duration = 5_090_015 / 44_100
        curve = cracker_clock_curve(self.scene, self.paths, (), self.anchors, windows, duration, table_rows=6)
        document = {"duration": duration, "curves": [curve]}
        report = registered_cracker_clock_receipt(document, cue_starts=starts)
        self.assertEqual([row["startSeconds"] for row in report["cues"]], list(starts))
        with self.assertRaisesRegex(ValueError, "exact row"):
            registered_cracker_clock_receipt(document, cue_starts=(starts[0], starts[1] + 1 / 60))

    @unittest.skipUnless(os.getenv("ELICHIKA_TEST_CRACKER_STAGE"), "Original 0540 stage fixture unavailable")
    def test_supplied_0540_stage_and_fireflower_anchors_are_static(self):
        source = Path(os.environ["ELICHIKA_TEST_CRACKER_STAGE"])
        animation = json.loads((source / "motion.json").read_bytes())
        rig, _, transforms, _ = transform_tree(UnityPy.load((source / "stage.unity3d").read_bytes()))
        prefix = "bml_axisNode/LiveStage_root/ef_locate_set/locate_ef_Fireflower"
        validate_cracker_basis(rig.assets_file, transforms, animation["curves"], [prefix + "013", prefix + "014"])


if __name__ == "__main__":
    unittest.main()
