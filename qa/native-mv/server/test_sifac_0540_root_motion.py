"""Check the registered 0540 stage travel and facing through source and Unity samples."""

from types import SimpleNamespace
import unittest

import numpy as np

from sifac_0540_root_motion import HIPS_PATH, ROOT_PATH, apply_source_stage_alignment, source_pelvis_positions


def _node(index, name, parent, matrix):
    return SimpleNamespace(index=index, name=name, parent_index=parent, local_matrix=SimpleNamespace(m=matrix.T))


def _pose(position=(0., 0., 0.)):
    return {"t": dict(zip("xyz", position)), "q": {"x": 0., "y": 0., "z": 0., "w": 1.},
            "s": dict.fromkeys("xyz", 1.)}


def _native_clip():
    paths = [(1, ""), (2, "Reference"), (3, "Reference/Move"), (4, ROOT_PATH), (5, HIPS_PATH),
             (6, HIPS_PATH + "/Spine")]
    poses = [_pose(), _pose(), _pose(), _pose((.125, 1., .25)), _pose(), _pose()]
    avatar = {"m_TOS": paths, "m_Avatar": {"m_AvatarSkeleton": {"data": {"m_ID": [p[0] for p in paths]}},
                                           "m_AvatarSkeletonPose": {"data": {"m_X": poses}}}}
    samples = [.125, 1., .25, 0., 0., 0., 1., 0., 0., 0., 1.,
               -.875, 1.125, 2.25, 1., 0., 0., 0., 1., 0., 0., 0.,
               -2.875, 1.25, 1.25, 0., 1., 0., 0., 0., 0., 1., 0.]
    dense = {"m_SampleArray": samples, "m_FrameCount": 3, "m_CurveCount": 11,
             "m_SampleRate": 60, "m_BeginTime": 0}
    packed = {"m_DenseClip": dense, "m_StreamedClip": {"curveCount": 0}, "m_ConstantClip": {"data": []}}
    bindings = [{"path": 4, "typeID": 4, "attribute": 1}, {"path": 5, "typeID": 4, "attribute": 2},
                {"path": 6, "typeID": 4, "attribute": 2}]
    tree = {"m_MuscleClip": {"m_Clip": {"data": packed}},
            "m_ClipBindingConstant": {"genericBindings": bindings}}
    return tree, avatar, samples


class RegisteredPelvisMotionTests(unittest.TestCase):
    def test_samples_source_world_and_preserves_earlier_authored_origin(self):
        matrix = np.eye(4)
        matrix[:3, :3] = [[0., 0., 1.], [0., 1., 0.], [-1., 0., 0.]]
        matrix[:3, 3] = [1., 0., 2.]
        model = SimpleNamespace(bones=[_node(0, "Root", -1, matrix), _node(1, "Hips", 0, np.eye(4))])
        move = SimpleNamespace(bone_name="Hips", rotation=[], scale=[], translation=[
            (0, (0., 1., 4.)), (1, (1., 2., 5.)), (2, (2., 3., 6.)), (3, (4., 4., 3.)),
        ])
        clip = SimpleNamespace(end_frame=3, tracks=[move])
        poses = source_pelvis_positions(model, clip, 1, 3)
        np.testing.assert_array_equal(poses, [[6., 2., 1.], [7., 3., 0.], [4., 4., -2.]])

        body, avatar, samples = _native_clip()
        previous = np.asarray(samples).reshape(3, 11).copy()
        result = apply_source_stage_alignment(body, avatar, poses)
        self.assertEqual(result["samples"], 3)
        self.assertEqual(result["sourceBasis"], [1, 1, -1])
        actual = np.asarray(samples).reshape(3, 11)
        np.testing.assert_array_equal(actual[:, [0, 2]], [[.125, .25], [1.125, 1.25], [-1.875, 3.25]])
        self.assertEqual(result["facingBinding"], HIPS_PATH)
        self.assertEqual(result["yawDegrees"], 180)
        np.testing.assert_array_equal(actual[:, 3:7], [[0., 1., 0., 0.], [0., 0., -1., 0.], [0., 0., 0., -1.]])
        np.testing.assert_array_equal(actual[:, [1, 7, 8, 9, 10]], previous[:, [1, 7, 8, 9, 10]])
        np.testing.assert_array_equal(actual[0, :3], previous[0, :3])

    def test_rejects_a_nonneutral_or_animated_pelvis_parent(self):
        poses = np.zeros((3, 3))
        clip, avatar, _ = _native_clip()
        avatar["m_Avatar"]["m_AvatarSkeletonPose"]["data"]["m_X"][2]["s"]["z"] = -1.
        with self.assertRaisesRegex(ValueError, "stage-relative parent chain"):
            apply_source_stage_alignment(clip, avatar, poses)
        clip, avatar, _ = _native_clip()
        clip["m_ClipBindingConstant"]["genericBindings"][1]["path"] = 3
        with self.assertRaisesRegex(ValueError, "parent basis"):
            apply_source_stage_alignment(clip, avatar, poses)
        clip, avatar, _ = _native_clip()
        clip["m_ClipBindingConstant"]["genericBindings"][1]["path"] = 4
        with self.assertRaisesRegex(ValueError, "unrotated root position"):
            apply_source_stage_alignment(clip, avatar, poses)


if __name__ == "__main__":
    unittest.main()
