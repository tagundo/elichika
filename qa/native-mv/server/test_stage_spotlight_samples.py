"""Check spotlight clock rows against source stage transform and cue fields."""

from math import radians, sqrt
import unittest

import numpy as np

from stage_shaft_scene import add_shaft_meshes
from stage_spotlight_samples import sample_spotlight_rows, spotlight_clock_times, spotlight_diffuse
from stage_spotlight_surface import MAX_ATLAS_EDGE, prepare_spotlight_surface
from stage_timeline_laser import next_stamp


class StageSpotlightSampleTest(unittest.TestCase):
    def test_samples_authored_parent_pose_and_exact_half_open_window(self):
        hierarchy = {"nodes": [
            {"name": "Rig", "parent": None, "translation": [2., 0., 0.],
             "rotation": [sqrt(.5), 0., 0., sqrt(.5)]},
            {"name": "Spot", "parent": 0, "translation": [0., 0., 3.]},
        ], "materials": []}
        shaft = {"axis": [0., 0., -1.], "length": 10., "halfWidth": 1.25,
                 "innerHalfAngle": 0., "outerHalfAngle": radians(7.5),
                 "radialCoefficients": [1., -1., 11.]}
        _, inputs = add_shaft_meshes({"hierarchy": hierarchy}, [
            {"start": .023, "end": 1.031, "targets": ["Rig/Spot"], "shaft": shaft,
             "baseLightRgba": [1., .5, .25, 1.], "baseLightIntensity": 1.},
        ])
        curves = [{"path": "Rig", "property": "localPosition.x",
                   "keys": [[0., 2., 2., 2.], [2., 6., 2., 2.]]}]
        on, off = next_stamp(.023), next_stamp(1.031)
        times = [0., on, .5, off, 2.]
        profiles, rows = sample_spotlight_rows(hierarchy["nodes"], curves, inputs, times, 2.)
        self.assertEqual(rows.shape, (5, 2, 4))
        self.assertEqual(rows.dtype, np.float32)
        np.testing.assert_allclose(rows[:, 0, 3], [0., 1., 1., 0., 0.])
        np.testing.assert_allclose(rows[2, 0, :3], [3., -3., 0.], atol=1e-6)
        np.testing.assert_allclose(rows[2, 1], [0., 1., 0., 0.], atol=1e-6)
        np.testing.assert_allclose(spotlight_diffuse(profiles[0], rows[2], [[3., 0., 0.], [3., -4., 0.]],
                                                    [[0., -1., 0.], [0., 1., 0.]]),
                                   [[1., .5, .25], [0., 0., 0.]], atol=1e-6)
        clock = spotlight_clock_times(inputs, 2., rate=60)
        self.assertIn(np.float32(on), clock)
        self.assertIn(np.float32(off), clock)

    def test_packs_long_authored_clock_below_the_gles3_texture_limit(self):
        hierarchy = {"nodes": [{"name": "Spot", "parent": None}], "materials": []}
        shaft = {"axis": [0., 0., -1.], "length": 10., "halfWidth": 1.25,
                 "innerHalfAngle": 0., "outerHalfAngle": radians(7.5),
                 "radialCoefficients": [1., -1., 11.]}
        start, stop = 73.2806666667, 87.9306666667
        _, inputs = add_shaft_meshes({"hierarchy": hierarchy}, [
            {"start": start, "end": stop, "targets": ["Spot"], "shaft": shaft,
             "baseLightRgba": [1., .5, .25, 1.], "baseLightIntensity": 1.},
        ])
        surface = prepare_spotlight_surface(hierarchy["nodes"], [], inputs, 115.42)
        atlas = surface["samples"]
        self.assertLessEqual(max(atlas.shape[:2]), MAX_ATLAS_EDGE)
        self.assertEqual(surface["rowsPerScanline"], 4)
        self.assertEqual(surface["firstActive"], next_stamp(start))
        rows = atlas.reshape(-1, 3, 4)[:surface["rowCount"]]
        np.testing.assert_equal(rows[0, 1], [1., .5, .25, 1.])
        np.testing.assert_equal(rows[1, 1, 0], 11.)
        clocks = rows[2:, 0, 0]
        self.assertGreater(len(clocks), MAX_ATLAS_EDGE)
        self.assertTrue(np.all(np.diff(clocks) > 0))
        np.testing.assert_equal(rows[2:, 1, 3], (clocks >= next_stamp(start)) & (clocks < next_stamp(stop)))


if __name__ == "__main__":
    unittest.main()
