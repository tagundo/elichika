import unittest

import numpy as np

from stage_cracker_clock import CLOCK_NODE
from stage_cracker_scene import CRACKER_MATERIAL, SLOTS, add_cracker_geometry
from stage_scene_hierarchy import _joints


class CrackerCarrierTest(unittest.TestCase):
    def setUp(self):
        self.stage = {"hierarchy": {"nodes": [{"name": "Stage", "parent": None}],
                                   "materials": [{"name": "Floor", "texture": None}]}, "textures": []}
        self.table = np.zeros((3, SLOTS * 2, 4), dtype=np.float32)
        self.table[1, 2] = (2., -1., 3., .75)
        self.table[1, 3] = (1., 0., 6., 1.)
        self.atlas = bytes(256 * 256 * 4)
        self.tints = np.ones((SLOTS, 4), dtype=np.float32)
        self.tints[1, 1] = 245 / 255

    def test_mounts_one_direct_carrier_and_keeps_native_texture_rows(self):
        scene, payload = add_cracker_geometry(self.stage, self.table, self.atlas, self.tints)
        nodes, paths = _joints(scene["hierarchy"], 2)
        self.assertEqual(paths, ["Stage", CLOCK_NODE])
        self.assertEqual(scene["hierarchy"]["materials"][1]["name"], CRACKER_MATERIAL)
        self.assertEqual(scene["hierarchy"]["materials"][1]["texture"], 0)
        geometry, = nodes[1]["submeshes"]
        self.assertEqual((len(geometry["positions"]), len(geometry["triangles"])), (320, 160))
        self.assertEqual(geometry["positions"][4], [-1., -1., 1.])
        self.assertEqual(geometry["uv0"][7], [1., 1.])
        self.assertAlmostEqual(geometry["colors"][4][1], 245 / 255)
        self.assertEqual(payload["bounds"]["m_Center"], dict.fromkeys("xyz", 0.))
        self.assertGreater(payload["bounds"]["m_Extent"]["z"], 3.)
        self.assertIs(payload["trajectories"], self.table)
        self.assertEqual(len(self.stage["hierarchy"]["nodes"]), 1)

    def test_rejects_invalid_gate_and_atlas(self):
        self.table[0, 0, 3] = .2
        with self.assertRaisesRegex(ValueError, "activity"):
            add_cracker_geometry(self.stage, self.table, self.atlas, self.tints)
        with self.assertRaisesRegex(ValueError, "pixels"):
            add_cracker_geometry(self.stage, self.table, b"", self.tints)


if __name__ == "__main__":
    unittest.main()
