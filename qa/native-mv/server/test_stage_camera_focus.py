"""Source autofocus, native surface shader controls and donor isolation."""

import itertools
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sifac_port_donor import foreign_tracks
from stage_camera_focus import controls, safe_ranges, schedule
from stage_surface_response import resolve


class Focus(unittest.TestCase):
    def test_range_sanitization(self):
        self.assertEqual(safe_ranges([-2, -1, 1, 2, 20, 1], True), [0, 0, 0, 2, 20, 1])
        self.assertEqual(safe_ranges([1, 3, 0.5, 2, 5, 0.5], True), [1, 2, 0.5, 2, 5, 0.5])
        self.assertEqual(safe_ranges([1, 3, 1, 4, 5, 1], False), [1, 3, 0, 4, 5, 0])
        with self.assertRaises(ValueError):
            safe_ranges([0, 0, 0, 1, 2, math.inf], False)

    def test_fit_stays_within_bounds_and_steps_across_the_lens_cut(self):
        rows = [
            [1, 2, 0.1, 5 + math.sin(k / 23), 70 if k < 81 else 42, 0.4 + 0.2 * math.sin(k / 21)] for k in range(240)
        ]
        curves = controls(rows, {81})
        self.assertEqual(len(curves), 6)
        for i, c in enumerate(curves):
            self.assertTrue(c["path"].endswith("/Near" if i < 3 else "/Far"))
            keys = c["keys"]
            self.assertLess(len(keys), len(rows))
            self.assertEqual(keys[-1][0], 239 / 60)
            for a, b in itertools.pairwise(keys):
                left, right = round(a[0] * 60), round(b[0] * 60)
                if right == 81:
                    self.assertTrue(a[4])
                    self.assertEqual(left, 80)
                for frame in range(left, right):
                    v = a[1] + a[3] * (frame / 60 - a[0])
                    self.assertAlmostEqual(v, rows[frame][i], delta=0.002 if i % 3 == 2 else 0.005)

    def test_absent_rig_keeps_fixed_ranges(self):
        with TemporaryDirectory() as temp:
            self.assertIsNone(schedule(Path(temp) / "a.bscam", Path(temp) / "a.btlb", 0, 1, {}))


class Surface(unittest.TestCase):
    def test_keep_forward_directional_and_dont_replace_real_specular(self):
        surface = {"ambientOnly": ["sky", "forward"], "masks": {"grass": "mask"}}
        routes = {"sky": "unlit", "forward": "forward"}
        gloss = {"grass": ((0, 0, 0, 1), None)}
        result = resolve(surface, routes, gloss, routes)
        self.assertEqual(result["ambientOnly"], ["sky"])
        self.assertEqual(gloss["grass"][1], "mask")
        with self.assertRaises(ValueError):
            resolve(surface, routes, gloss, routes)
        with self.assertRaises(ValueError):
            resolve(surface, routes, {"grass": ((0.1, 0, 0, 1), None)}, routes)


class Isolation(unittest.TestCase):
    def test_extra_camera_and_ambient_orphan_are_stripped_but_stage_takes_survive(self):
        slot = "/StageEffect/Expert/Control/S"
        names = {
            0: "LiveRimlightTrack",
            1: "AnimationTrack",
            2: "LiveMemberAmbientTrack",
            3: "AnimationTrack",
            4: "LiveBaseLightTrack",
            5: "LiveMemberAmbientTrack",
        }
        paths = {
            0: "/MemberEffect/Expert/MemberRimLight/1",
            1: slot + "/ElichikaTake/flag",
            2: "/MemberEffect/Expert/MemberAmbient/1",
            3: "/CameraMotion/Camera2",
            4: "/GlobalEffect/Expert/BaseLight/Base Light",
            5: "/MemberEffect/Expert/MemberAmbient/12",
        }
        self.assertEqual(
            foreign_tracks(names, names, {0: False, 1: True, 2: True, 3: False, 4: True}, paths, slot), {0, 3, 4, 5}
        )
