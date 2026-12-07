import unittest
from unittest.mock import patch

from sifac_member_lighting import SCHEMA, _REC709, performer_tint, prepare_performer_lighting
from sifac_song_lighting import SifacSongLighting


def _ambient(rgba):
    return {"kind": "ambient", "color": rgba, "groupMask": 2}


def _directional(rgba, group=2):
    return {"kind": "directional", "color": rgba, "groupMask": group, "direction": (0., 1., 0.)}


def _profile(*records):
    return {"schema": SCHEMA, "directionBasis": "sifac-native-y-up", "records": records,
            "stageSha256": "a" * 64, "lightSha256": "b" * 64}


def _luma(tint):
    return sum(tint[channel] * weight for channel, weight in zip("rgb", _REC709))


class PerformerLightingTest(unittest.TestCase):
    def test_prepare_binds_source_ambient_to_the_detached_timeline(self):
        profile = _profile(_ambient((180, 180, 180, 255)))
        cleanup = {"detachedTracks": 3, "detachedClips": 105, "tracks": []}
        with (patch("sifac_member_lighting.detach_borrowed_performer_lighting", return_value=(b"detached", cleanup))
              as detach,
              patch("sifac_member_lighting.apply_performer_lighting", return_value=(b"lit", {"applied": True}))
              as ambient):
            output, receipt = prepare_performer_lighting(b"donor", profile, 115.4, member_slots=(1,),
                                                         directional_as_ambient=True)
        detach.assert_called_once_with(b"donor")
        ambient.assert_called_once_with(b"detached", profile, 115.4, member_slots=(1,), directional_as_ambient=True,
                                        ambient_in_shader=False)
        self.assertEqual(output, b"lit")
        self.assertEqual(receipt, {"applied": True, "detachedDonorLighting": cleanup})

    def test_pedestrian_trial_changes_rgb_at_the_source_ambient_luma(self):
        stage = _profile(_ambient((210, 200, 200, 255)), _directional((170, 150, 150, 255)))
        original = performer_tint(stage)
        trial = performer_tint(stage, directional_as_ambient=True)
        self.assertEqual(tuple(original.values()), (210 / 255, 200 / 255, 200 / 255, 1.))
        for actual, expected in zip(trial.values(), (0.8315476509064377, 0.7821487805555603, 0.7821487805555603, 1.)):
            self.assertAlmostEqual(actual, expected)
        self.assertAlmostEqual(_luma(trial), _luma(original), places=14)

    def test_gamut_limit_never_increases_source_luma(self):
        stage = _profile(_ambient((255, 255, 255, 255)), _directional((255, 0, 0, 255)))
        trial = performer_tint(stage, directional_as_ambient=True)
        self.assertEqual(trial["r"], 1.)
        self.assertLess(_luma(trial), _luma(performer_tint(stage)))
        black = _profile(_ambient((0, 0, 0, 255)), _directional((255, 255, 255, 255)))
        self.assertEqual(tuple(performer_tint(black, directional_as_ambient=True).values()), (0., 0., 0., 1.))

    def test_preserves_ambient_only_and_no_light_and_uses_neutral_for_direction_only(self):
        ambient = _ambient((100, 120, 140, 200))
        for records in ((ambient,), (ambient, _directional((255, 255, 255, 255), group=1)),
                        (ambient, _directional((255, 255, 255, 0)))):
            stage = _profile(*records)
            self.assertEqual(performer_tint(stage, directional_as_ambient=True), performer_tint(stage))
        for stage in (None, _profile(), _profile(_directional((255, 255, 255, 0)))):
            self.assertIsNone(performer_tint(stage, directional_as_ambient=True))
        directional = _profile(_directional((170, 150, 150, 255)))
        self.assertIsNone(performer_tint(directional))
        self.assertEqual(performer_tint(directional, directional_as_ambient=True), dict.fromkeys("rgba", 1.))

    def test_generic_trial_writes_only_the_stock_timeline(self):
        stage = _profile(_ambient((210, 200, 200, 255)), _directional((170, 150, 150, 255)))
        row = {"position": 1, "member_master_id": 9, "suit_master_id": 400092002}
        tables = {"m_live_member_mapping": {"columns": list(row), "rows": [[None, list(row.values())]]}}
        delta = {"catalogs": {"masterdata.db": tables}}
        with (patch("sifac_song_lighting.read_member_light_profile", return_value=stage),
              patch("sifac_song_lighting._apply_ambient", return_value={"timeline": b"payload"}) as ambient,
              patch.object(SifacSongLighting, "_prepare_costumes") as costumes):
            trial = SifacSongLighting(None, None, directional_as_ambient=True)
            self.assertEqual(trial.apply(None, delta, 93000), {"timeline": b"payload"})
            self.assertTrue(ambient.call_args.kwargs["directional_as_ambient"])
            costumes.assert_not_called()
            self.assertEqual(trial.report()["ambientTint"], performer_tint(stage, directional_as_ambient=True))
            self.assertEqual(trial.report()["directionalCostumes"], 0)
            default = SifacSongLighting(None, None)
            self.assertTrue(default.stock_color)
            self.assertFalse(SifacSongLighting(None, None, balanced_directional=True).stock_color)


if __name__ == "__main__":
    unittest.main()
