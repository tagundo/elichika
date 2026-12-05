import unittest

import numpy as np

from member_prop_skin import normalize_bind_poses
from patch_sifac_0540_prop_bind_poses import bad_columns


def as_bind(array):
    return {f"e{i}{j}": float(array[i, j]) for i in range(4) for j in range(4)}


class NativeMemberBindPosesTest(unittest.TestCase):
    def test_four_float_columns_accept_after_normalizing(self):
        values = np.eye(4, dtype="<f4")
        values[:3, 3] = [.0125, -.3, .0625]
        rows = []
        for axes in ((0,), (2,), (0, 1)):
            copy = values.copy()
            for axis in axes:
                copy[axis, axis] += 1.7e-6
            rows.append(as_bind(copy))
        self.assertEqual(bad_columns(rows), 4)

        normalized = normalize_bind_poses(rows)

        self.assertEqual(bad_columns(normalized), 0)
        self.assertEqual(normalized, [as_bind(values)] * 3)
        self.assertEqual(normalize_bind_poses(normalized), normalized)

    def test_retains_valid_reflection_and_rejects_authored_scale(self):
        values = np.eye(4, dtype="<f4")
        values[0, 0] = -1
        self.assertEqual(normalize_bind_poses([as_bind(values)]), [as_bind(values)])
        values[0, 0] = -1.2
        with self.assertRaises(ValueError):
            normalize_bind_poses([as_bind(values)])


if __name__ == "__main__":
    unittest.main()
