"""Check the native prop lane layout without a commercial asset fixture."""

from copy import deepcopy
import unittest
from zlib import crc32

import numpy as np

from member_prop_motion import append_prop_rotations, dense_endpoint_values


PROP_ROOT = "Reference/Move/Wrist/Prop"


def native_clip():
    position = {"path": crc32(b"Reference/Move/Wrist"), "attribute": 1, "typeID": 4,
                "script": {"m_FileID": 0, "m_PathID": 0}, "customType": 0, "isPPtrCurve": 0}
    dense = {"m_FrameCount": 3, "m_CurveCount": 3, "m_SampleRate": 60, "m_BeginTime": 0,
             "m_SampleArray": [0., 0., 0., 1., 0., 0., 2., 0., 0.]}
    clip = {"m_DenseClip": dense, "m_StreamedClip": {"data": [], "curveCount": 0}, "m_ConstantClip": {"data": []}}
    bindings = {"genericBindings": [position], "pptrCurveMapping": []}
    muscle = {"m_StartTime": 0, "m_StopTime": 2 / 60, "m_Clip": {"data": clip},
              "m_ValueArrayDelta": [{"m_Start": 0., "m_Stop": stop} for stop in (2., 0., 0.)],
              "m_ValueArrayReferencePose": [], "m_IndexArray": [-1] * 200}
    body = {"m_MuscleClip": muscle, "m_ClipBindingConstant": bindings, "m_MuscleClipSize": 8192,
            "m_Events": [], "m_SampleRate": 60, "m_Legacy": False, "m_Compressed": False}
    return body, dense, muscle


class MemberPropMotionTests(unittest.TestCase):
    def test_preserves_member_lanes_and_writes_local_prop_motion_in_binding_order(self):
        tree, dense, muscle = native_clip()
        turn = np.sqrt(0.5)
        first = [[0., 0., 0., 1.], [0., -turn, 0., -turn], [0., 1., 0., 0.]]
        second = [[0., 0., 0., 1.], [turn, 0., 0., turn], [1., 0., 0., 0.]]
        expected_member = np.asarray(dense["m_SampleArray"], dtype=np.float32).reshape(3, 3)
        result = append_prop_rotations(tree, PROP_ROOT, {"Joint": first, "Joint/Tip": second}, sample_rate=60)
        self.assertEqual(result, {"frames": 3, "sampleRate": 60, "rotationBindings": 2})
        self.assertEqual(dense["m_CurveCount"], 11)
        self.assertEqual(tree["m_MuscleClipSize"], 8192 + 8 * (3 * 4 + 8))
        self.assertEqual(muscle["m_StopTime"], 2 / 60)
        self.assertEqual(muscle["m_IndexArray"], [-1] * 200)
        self.assertEqual(len(muscle["m_ValueArrayDelta"]), 11)
        rows = np.asarray(dense["m_SampleArray"]).reshape(3, 11)
        np.testing.assert_array_equal(rows[:, :3], expected_member)
        np.testing.assert_allclose(rows[:, 3:7], [[0., 0., 0., 1.], [0., turn, 0., turn], [0., 1., 0., 0.]])
        np.testing.assert_allclose(rows[:, 7:11], second)
        self.assertEqual(muscle["m_ValueArrayDelta"], dense_endpoint_values(rows))
        self.assertEqual(muscle["m_ValueArrayDelta"][6], {"m_Start": 1., "m_Stop": 0.})
        added = tree["m_ClipBindingConstant"]["genericBindings"][1:]
        self.assertEqual([(b["typeID"], b["attribute"], b["path"]) for b in added],
                         [(4, 2, crc32(f"{PROP_ROOT}/{joint}".encode())) for joint in ("Joint", "Joint/Tip")])

    def test_rejects_invalid_second_track_without_partial_mutation(self):
        tree, _, _ = native_clip()
        snapshot = deepcopy(tree)
        units = [[0., 0., 0., 1.]] * 3
        with self.assertRaisesRegex(ValueError, "finite unit quaternion"):
            append_prop_rotations(tree, PROP_ROOT, {"Joint": units, "Joint/Tip": [[0., 0., 0., 0.]] * 3}, sample_rate=60)
        self.assertEqual(tree, snapshot)
        with self.assertRaisesRegex(ValueError, "invalid relative joint path"):
            append_prop_rotations(tree, PROP_ROOT, {"../Joint": units}, sample_rate=60)
        self.assertEqual(tree, snapshot)

    def test_rejects_collision_with_an_existing_transform_path(self):
        tree, _, _ = native_clip()
        with self.assertRaisesRegex(ValueError, "collides"):
            append_prop_rotations(tree, "Reference/Move", {"Wrist": [[0., 0., 0., 1.]] * 3}, sample_rate=60)


if __name__ == "__main__":
    unittest.main()
