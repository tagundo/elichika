"""Check the native 0540 compositor's shoulder retarget geometry."""

import unittest

import numpy as np

from sifac_native_body_retarget import STAGE, _target_world, _unit
from webtools.core import sifac_actor_motion as actor


def _transforms(points, placement):
    result = {}
    for name, point in points.items():
        matrix = np.eye(4)
        matrix[:3, :3] = placement
        matrix[:3, 3] = placement @ point
        result[name] = matrix
    return result


class NativeShoulderTests(unittest.TestCase):
    def test_uses_target_bind_elevation_and_stage_facing_with_authored_motion(self):
        source = {
            "Hips": (0, 1., 0), "Spine": (0, 1.15, 0), "Spine1": (0, 1.3, 0),
            "Neck": (0, 1.5, 0), "Head": (0, 1.6, 0), "Head_End": (0, 1.75, 0),
        }
        target = source.copy()
        for side, sign in (("Left", 1), ("Right", -1)):
            source.update({side + name: (sign * x, y, z) for name, x, y, z in (
                ("UpLeg", .1, 1., 0), ("Leg", .1, .6, .01), ("Foot", .1, .15, 0),
                ("ToeBase", .1, .07, .08), ("ToeBase_End", .1, .06, .13),
                ("Shoulder", .05, 1.42, 0), ("Arm", .15, 1.47, 0),
                ("ForeArm", .28, 1.29, .02), ("Hand", .38, 1.2, .12),
                ("HandIndex1", .45, 1.23, .14), ("HandMiddle1", .46, 1.21, .14),
                ("HandPinky1", .45, 1.19, .14),
            )})
            target.update({name: point for name, point in source.items() if name.startswith(side)})
            target[side + "Arm"] = (sign * .15, 1.4, 0)

        source_rest = _transforms(source, STAGE)
        for matrix in source_rest.values():
            matrix[:3, :3] = np.eye(3)
        target_rest = _transforms(target, np.diag([-1., 1., -1.]))
        posed = {name: np.stack((matrix, matrix)) for name, matrix in source_rest.items()}
        motion = actor._basis((0, 0, np.sin(.15), np.cos(.15)))
        for side in ("Left", "Right"):
            posed[side + "Shoulder"][1, :3, :3] = STAGE @ motion @ STAGE

        result = _target_world(source_rest, posed, target_rest, actor)
        for side in ("Left", "Right"):
            shoulder, arm, forearm = (side + name for name in ("Shoulder", "Arm", "ForeArm"))
            shoulder_local = np.subtract(target[arm], target[shoulder])
            np.testing.assert_allclose(result[shoulder][0] @ shoulder_local, shoulder_local, atol=1e-8)
            np.testing.assert_allclose(result[shoulder][1] @ shoulder_local, motion @ shoulder_local, atol=1e-8)
            arm_local = _unit(np.subtract(target[forearm], target[arm]))
            authored_arm = _unit(np.subtract(source[forearm], source[arm]))
            np.testing.assert_allclose(result[arm] @ arm_local, np.stack((authored_arm, authored_arm)), atol=1e-8)


if __name__ == "__main__":
    unittest.main()
