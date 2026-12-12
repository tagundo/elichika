"""Native stage performance regression cases without game files."""

import unittest
from unittest.mock import patch

import sifac_stage_diffusion as camera
import stage_material_fit as fit
import stage_performance_fx as fx


class StageFx(unittest.TestCase):
    def test_adjacent_gates_have_unique_unity_times(self):
        keys = fx._curve("a", "localScale.x", [(1, 1, True), (1 + 1e-9, 0, True), (0, 0, True)], 2)["keys"]
        self.assertEqual([k[1] for k in keys], [0, 0])
        with self.assertRaises(ValueError):
            fx._curve("a", "localScale.x", [(0, float("nan"), False)], 1)

    def test_laser_phase_speed_and_stop(self):
        event = {"start": 1, "duration": 0.75, "values": {"clipIn": 0.5, "gimmickSpeed": 2}}
        gates, angles = fx._beam_keys([event], 3, 1, 30)
        self.assertEqual(gates, [(0, 0, True), (1, 0, True), (1.25, 1, True), (1.5, 0, True), (1.75, 0, True)])
        self.assertEqual(angles[-1][0], 1.75)
        event["values"]["gimmickSpeed"] = 0
        gates, angles = fx._beam_keys([event], 3, 1, 30)
        self.assertEqual([v for _, v, _ in gates], [0, 0, 0])
        self.assertEqual(angles[0][1], angles[1][1])
        event["values"]["gimmickSpeed"] = -1
        with self.assertRaises(ValueError):
            fx._beam_keys([event], 3, 1, 30)

    def test_particle_seed_and_inactive_tail(self):
        a, b = fx._draw(1), fx._draw(1)
        for draw in (a, b):
            fx._particles(draw, "fall", 42)
        self.assertEqual(a, b)
        self.assertTrue(a["triangles"])
        curves = fx._particle_curves("x", [{"start": 3, "duration": 6}], 8, "fall", 0)
        for c in curves[:3]:
            self.assertEqual(c["keys"][-1][:2], [8, 0])

    def test_monitor_material_priority(self):
        stage = {"hierarchy": {"materials": [{"name": "monitor_004"}]}}
        tracks = [
            {
                "events": [
                    {
                        "stageSourceCue": {"kind": 6, "name": "monitor_side", "attachment": "monitor_004"},
                        "values": {"fadeOutFrames": 8, "sourceCueOrder": [4, 1]},
                        "start": 0,
                        "duration": 3,
                    }
                ]
            }
        ]
        curves, orders = fx.monitor_tints(stage, tracks, [], 5)
        self.assertEqual(len(curves), 3)
        self.assertEqual(orders, [[4, 1]])
        self.assertEqual(fx.monitor_tints(stage, tracks, curves, 5), ([], []))

    def test_material_reduction_preserves_step_and_uv(self):
        keys = [[float(i), float(i), 1.0, 1.0, False] for i in range(12)]
        keys[5][4] = True
        fitted = fit.fit(keys, 0.001)
        self.assertEqual([k[0] for k in fitted], [0, 5, 6, 11])
        self.assertTrue(fitted[1][4])
        curves = [{"property": "_MainTex.offset.x", "keys": keys}, {"property": "_EmissiveColor.b", "keys": keys}]
        output, meta = fit.compress(curves, 16)
        self.assertEqual(meta["materialKeys"], 16)
        self.assertIs(output[0], curves[0])
        self.assertIsNone(fit.compress(curves, 15))

    def test_fit_keeps_left_side_of_a_step(self):
        keys = [[0, 0, 0, 0, True], [1, 0.4, 0, 0, True], [2, 0.5, 0, 0, True], [3, 1, 0, 0, False]]
        result = fit.fit(keys, 0.15)
        self.assertEqual(result, keys)

    def test_scene_identity_comes_from_the_score(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as folder:
            default = Path(folder, "scene_1370_000_default.btlb")
            default.write_bytes(b"own scene")
            with patch("webtools.core.sifac_stage_flare.parse_flare_events", return_value=[]) as parser, \
                    patch("webtools.core.sifac_stage_flare.listener_events", return_value=[]):
                camera.scene_flares(Path(folder, "scene_stage_1360_00.btlb"), "st101",
                                    score="score_1370_00_daydream_ch1.scd")
                parser.assert_called_once_with(b"own scene")

    def test_depth_ranges_and_export(self):
        data = {"nearStart": 0, "nearEnd": 0, "nearRate": 0, "farStart": 15, "farEnd": 60, "farRate": 1}
        with patch.object(camera, "parse_stage_light_data", return_value={"sections": {"dofData": data}}):
            params = camera.depth_ranges(b"")
            self.assertEqual(params["far"], [15, 60, 1, 0])
            data["farRate"] = 0
            self.assertIsNone(camera.depth_ranges(b""))
        for fragment, props in zip(camera.depth_fragments(), camera.depth_properties(params), strict=True):
            for name in props:
                self.assertIn(name.encode(), fragment)
        self.assertIn(b"_CameraDepthTexture", camera.depth_fragments()[3])
        self.assertIn(b"_SifacDofDepth", camera.depth_fragments()[3])


class PerformanceReceipts(unittest.TestCase):
    def test_only_activated_records_override_library_gaps(self):
        from sifac_port_unit_rows import _performance_rows

        rows = [
            {"record": "stage:st101/" + key, "kind": "stage." + key.split("/")[0], "state": "deferred"}
            for key in ("lsb/0", "lsb/1", "gmk/30:fireFlower01", "lgt/dofData", "bma/a.bmarc")
        ]
        cues = {
            "performanceFx": {"orders": [[1, 7]]},
            "events": [
                {"sourceCueOrder": [1, 7], "cue.kind": 2, "cue.name": "laser", "cue.id": 1, "laserIndex": 0,
                 "subAnimationTake": "a"},
                {"sourceCueOrder": [2, 8], "cue.kind": 4, "cue.name": "fireFlower01", "cue.id": 2},
            ],
        }
        result = list(_performance_rows(rows, cues, {"depth": {"near": [0]}}))
        self.assertEqual([r["state"] for r in result],
                         ["approximated", "deferred", "deferred", "approximated", "approximated"])
