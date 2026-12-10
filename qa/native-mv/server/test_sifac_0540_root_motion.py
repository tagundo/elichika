"""Check the registered 0540 stage travel and facing through source and Unity samples."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zlib import crc32

import numpy as np

import nodescale_safe
from nodescale_safe import REST_X, REST_Z, clip_violations, load_data_targets, world_root
from sifac_0540_root_motion import (
    HIPS_PATH, MOVE_PATH, ROOT_PATH, apply_source_stage_alignment, source_pelvis_positions,
)


PATHS = ("", "Reference", MOVE_PATH, ROOT_PATH, HIPS_PATH, HIPS_PATH + "/Spine")
IDENTITY = {"t": dict.fromkeys("xyz", 0.), "q": {"x": 0., "y": 0., "z": 0., "w": 1.}, "s": dict.fromkeys("xyz", 1.)}
REST = (REST_X, 0.896229, REST_Z)


def _node(index, name, parent, matrix):
    return SimpleNamespace(index=index, name=name, parent_index=parent, local_matrix=SimpleNamespace(m=matrix.T))


def _pose(position=(0., 0., 0.)):
    return {"t": dict(zip("xyz", position)), "q": {"x": 0., "y": 0., "z": 0., "w": 1.},
            "s": dict.fromkeys("xyz", 1.)}


def _hash(path):
    return crc32(path.encode())


def _binding(path, attribute):
    return {"path": _hash(path), "typeID": 4, "attribute": attribute, "script": {"m_FileID": 0, "m_PathID": 0},
            "customType": 0, "isPPtrCurve": 0}


def _native_clip(rest=REST):
    """A dense clip as the pinned converter writes it (per-curve min/max in m_ValueArrayDelta)."""
    paths = [(_hash(path), path) for path in PATHS]
    poses = [_pose(), _pose(), _pose(), _pose(rest), _pose(), _pose()]
    avatar = {"m_TOS": paths, "m_Avatar": {"m_AvatarSkeleton": {"data": {"m_ID": [p[0] for p in paths]}},
                                           "m_AvatarSkeletonPose": {"data": {"m_X": poses}}}}
    x, y, z = rest
    rows = np.asarray([[x, y, z, 0., 0., 0., 1., 0., 0., 0., 1.],
                       [-.875, 1.125, 2.25, 1., 0., 0., 0., 1., 0., 0., 0.],
                       [-2.875, 1.25, 1.25, 0., 1., 0., 0., 0., 0., 1., 0.]], dtype=np.float32)
    samples = rows.ravel().tolist()
    dense = {"m_SampleArray": samples, "m_FrameCount": 3, "m_CurveCount": 11,
             "m_SampleRate": 60., "m_BeginTime": 0.}
    packed = {"m_DenseClip": dense, "m_StreamedClip": {"data": [], "curveCount": 0}, "m_ConstantClip": {"data": []}}
    zero = dict.fromkeys("xyz", 0.)
    muscle = {"m_Clip": {"data": packed}, "m_StartTime": 0., "m_StopTime": 2 / 60,
              "m_ValueArrayDelta": [{"m_Start": float(column.min()), "m_Stop": float(column.max())}
                                    for column in rows.T],
              "m_ValueArrayReferencePose": [], "m_AverageSpeed": dict(zero), "m_AverageAngularSpeed": 0.,
              **{key: deepcopy(IDENTITY) for key in ("m_StartX", "m_StopX", "m_LeftFootStartX", "m_RightFootStartX")}}
    tree = {"m_Name": "nico_body", "m_Legacy": False, "m_Compressed": False, "m_HasGenericRootTransform": False,
            "m_HasMotionFloatCurves": False, "m_Bounds": {"m_Center": dict(zero), "m_Extent": dict(zero)},
            "m_MuscleClipSize": 4096, "m_MuscleClip": muscle,
            "m_ClipBindingConstant": {"genericBindings": [_binding(ROOT_PATH, 1), _binding(HIPS_PATH, 2),
                                                          _binding(HIPS_PATH + "/Spine", 2)],
                                      "pptrCurveMapping": []}}
    return tree, avatar, samples


def _grid(tree):
    dense = tree["m_MuscleClip"]["m_Clip"]["data"]["m_DenseClip"]
    return np.asarray(dense["m_SampleArray"], dtype=np.float32).reshape(dense["m_FrameCount"], dense["m_CurveCount"])


def _source_poses():
    matrix = np.eye(4)
    matrix[:3, :3] = [[0., 0., 1.], [0., 1., 0.], [-1., 0., 0.]]
    matrix[:3, 3] = [1., 0., 2.]
    model = SimpleNamespace(bones=[_node(0, "Root", -1, matrix), _node(1, "Hips", 0, np.eye(4))])
    move = SimpleNamespace(bone_name="Hips", rotation=[], scale=[], translation=[
        (0, (0., 1., 4.)), (1, (1., 2., 5.)), (2, (2., 3., 6.)), (3, (4., 4., 3.)),
    ])
    return source_pelvis_positions(model, SimpleNamespace(end_frame=3, tracks=[move]), 1, 3)


class RegisteredPelvisMotionTests(unittest.TestCase):
    def test_samples_source_world_and_preserves_earlier_authored_origin(self):
        poses = _source_poses()
        np.testing.assert_array_equal(poses, [[6., 2., 1.], [7., 3., 0.], [4., 4., -2.]])

        body, avatar, samples = _native_clip()
        previous = np.asarray(samples, dtype=np.float32).reshape(3, 11).copy()
        size = body["m_MuscleClipSize"]
        result = apply_source_stage_alignment(body, avatar, poses)
        self.assertEqual(result["samples"], 3)
        self.assertEqual(result["sourceBasis"], [1, 1, -1])
        self.assertEqual(result["facingBinding"], HIPS_PATH)
        self.assertEqual(result["yawDegrees"], 180)
        self.assertEqual((result["travelBinding"], result["curves"]), (MOVE_PATH, 14))
        self.assertEqual(result["nodeScalingGate"], "pass (source root motion)")
        # Move is inserted before Hips_Position: [Move xyz | Hips_Position xyz | Hips xyzw | Spine xyzw].
        self.assertEqual([(item["path"], item["attribute"]) for item in body["m_ClipBindingConstant"]["genericBindings"]],
                         [(crc32(MOVE_PATH.encode()), 1), (crc32(ROOT_PATH.encode()), 1),
                          (crc32(HIPS_PATH.encode()), 2), (crc32((HIPS_PATH + "/Spine").encode()), 2)])
        actual = _grid(body)
        # The source travel is undivided on Move; Hips_Position X/Z stay at the rig rest, its Y is untouched.
        np.testing.assert_allclose(actual[:, [0, 2]], [[0., 0.], [1., 1.], [-2., 3.]], rtol=0, atol=1e-6)
        np.testing.assert_array_equal(actual[:, 1], [0., 0., 0.])
        np.testing.assert_array_equal(actual[:, 3].view(np.uint32), np.full(3, np.float32(REST_X)).view(np.uint32))
        np.testing.assert_array_equal(actual[:, 5], np.full(3, np.float32(REST_Z)))
        np.testing.assert_array_equal(actual[:, 4], previous[:, 1])
        np.testing.assert_allclose(world_root(body)[:, [0, 2]], [[REST_X, REST_Z], [1., 1. + REST_Z], [-2., 3. + REST_Z]],
                                   rtol=0, atol=1e-6)
        np.testing.assert_array_equal(actual[:, 6:10], [[0., 1., 0., 0.], [0., 0., -1., 0.], [0., 0., 0., -1.]])
        np.testing.assert_array_equal(actual[:, 10:], previous[:, 7:])
        muscle = body["m_MuscleClip"]
        self.assertEqual(muscle["m_ValueArrayDelta"],
                         [{"m_Start": float(a), "m_Stop": float(b)} for a, b in zip(actual[0], actual[-1])])
        self.assertEqual(body["m_MuscleClipSize"], size + 3 * (3 * 4 + 8))
        self.assertEqual(clip_violations(body, "test", load_data_targets(None), source_travel=world_root(body),
                                         require_proof=True), [])

    def test_legacy_form_reproduces_hips_position_travel_that_the_gate_rejects(self):
        body, avatar, samples = _native_clip()
        result = apply_source_stage_alignment(body, avatar, _source_poses(), legacy_hips_position_travel=True)
        self.assertNotIn("travelBinding", result)
        actual = np.asarray(samples, dtype=np.float32).reshape(3, 11)
        np.testing.assert_array_equal(actual[:, 0], [REST_X, 1., -2.])
        np.testing.assert_array_equal(actual[:, 2], np.float32(np.float32(REST_Z) + np.asarray([0., 1., 3.])))
        self.assertEqual(len(body["m_ClipBindingConstant"]["genericBindings"]), 3)
        rules = {item["rule"] for item in clip_violations(body, "legacy", load_data_targets(None))}
        self.assertEqual(rules, {"R2"})

    def test_gate_catches_a_travel_divided_on_move(self):
        transform = nodescale_safe.travel_on_move

        def divided(tree, rest):
            receipt = transform(tree, rest)
            dense = tree["m_MuscleClip"]["m_Clip"]["data"]["m_DenseClip"]
            grid = _grid(tree)
            grid[:, [0, 2]] /= np.float32(1.015)
            dense["m_SampleArray"] = grid.ravel().tolist()
            tree["m_MuscleClip"]["m_ValueArrayDelta"] = nodescale_safe.endpoint_values(grid)
            return receipt

        body, avatar, _ = _native_clip()
        with patch("nodescale_safe.travel_on_move", divided):
            with self.assertRaisesRegex(ValueError, "breaks costume node scaling.*R5a"):
                apply_source_stage_alignment(body, avatar, _source_poses())

    def test_refuses_a_rest_that_is_not_a_stock_pelvis_layout(self):
        body, avatar, _ = _native_clip(rest=(REST_X, 0.896229, .25))
        with self.assertRaisesRegex(ValueError, "breaks costume node scaling.*R2"):
            apply_source_stage_alignment(body, avatar, _source_poses())
        body, avatar, _ = _native_clip()
        body["m_HasGenericRootTransform"] = True
        with self.assertRaisesRegex(ValueError, "cannot carry its travel on Reference/Move"):
            apply_source_stage_alignment(body, avatar, _source_poses())

    def test_rejects_a_nonneutral_or_animated_pelvis_parent(self):
        poses = np.zeros((3, 3))
        clip, avatar, _ = _native_clip()
        avatar["m_Avatar"]["m_AvatarSkeletonPose"]["data"]["m_X"][2]["s"]["z"] = -1.
        with self.assertRaisesRegex(ValueError, "stage-relative parent chain"):
            apply_source_stage_alignment(clip, avatar, poses)
        clip, avatar, _ = _native_clip()
        clip["m_ClipBindingConstant"]["genericBindings"][1]["path"] = crc32(MOVE_PATH.encode())
        with self.assertRaisesRegex(ValueError, "parent basis"):
            apply_source_stage_alignment(clip, avatar, poses)
        clip, avatar, _ = _native_clip()
        clip["m_ClipBindingConstant"]["genericBindings"][1]["path"] = crc32(ROOT_PATH.encode())
        with self.assertRaisesRegex(ValueError, "unrotated root position"):
            apply_source_stage_alignment(clip, avatar, poses)


if __name__ == "__main__":
    unittest.main()
