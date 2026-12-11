import unittest
from unittest.mock import patch

from sifac_member_lighting import SCHEMA, _REC709, performer_tint
from sifac_song_lighting import SifacSongLighting
from webtools.core.sifac_stage_lighting import effective_color


def _colors(rgba, color2):
    """Both authored colours and the effective bytes the ModTools reader adds (ANALYSIS2 A8)."""
    color2 = rgba if color2 is None else color2
    return {"color": rgba, "color2": color2, "effectiveColor": effective_color(rgba, color2)}


def _ambient(rgba, color2=None):
    return {"kind": "ambient", "groupMask": 2, **_colors(rgba, color2)}


def _directional(rgba, group=2, color2=None):
    return {"kind": "directional", "groupMask": group, "direction": (0., 1., 0.), **_colors(rgba, color2)}


def _profile(*records):
    return {"schema": SCHEMA, "directionBasis": "sifac-native-y-up", "records": records,
            "stageSha256": "a" * 64, "lightSha256": "b" * 64}


def _luma(tint):
    return sum(tint[channel] * weight for channel, weight in zip("rgb", _REC709))


class PerformerLightingTest(unittest.TestCase):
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
        # A light that adds nothing is a black one: the alpha byte is never uploaded (EFFECTIVE_COLOR_RULE).
        ambient = _ambient((100, 120, 140, 200))
        for records in ((ambient,), (ambient, _directional((255, 255, 255, 255), group=1)),
                        (ambient, _directional((0, 0, 0, 255)))):
            stage = _profile(*records)
            self.assertEqual(performer_tint(stage, directional_as_ambient=True), performer_tint(stage))
        for stage in (None, _profile(), _profile(_directional((0, 0, 0, 255)))):
            self.assertIsNone(performer_tint(stage, directional_as_ambient=True))
        directional = _profile(_directional((170, 150, 150, 255)))
        self.assertIsNone(performer_tint(directional))
        self.assertEqual(performer_tint(directional, directional_as_ambient=True), dict.fromkeys("rgba", 1.))

    def test_effective_colour_without_alpha(self):
        """ANALYSIS2 A8: a light holds its effective bytes / 255; with colour2 255 the f32 rule lowers authored 60 to
        59 (as st005 #0), and the alpha byte scales nothing (alpha 200 ambient, alpha 0 directional)."""
        self.assertEqual(_ambient((60, 60, 60, 255), color2=(255, 255, 255, 255))["effectiveColor"][:3], [59] * 3)
        self.assertEqual(tuple(performer_tint(_profile(_ambient((60, 60, 60, 255), color2=(255, 255, 255, 255))))
                               .values()), (59 / 255, 59 / 255, 59 / 255, 1.))
        self.assertEqual(tuple(performer_tint(_profile(_ambient((100, 120, 140, 200)))).values()),
                         (100 / 255, 120 / 255, 140 / 255, 1.))
        lit = _profile(_ambient((100, 120, 140, 200)), _directional((255, 255, 255, 0)))
        self.assertNotEqual(performer_tint(lit, directional_as_ambient=True), performer_tint(lit))
        self.assertEqual(performer_tint(_profile(_directional((255, 255, 255, 0))), directional_as_ambient=True),
                         dict.fromkeys("rgba", 1.))
        stale = {"kind": "ambient", "color": (60, 60, 60, 255), "groupMask": 2}
        with self.assertRaisesRegex(ValueError, "no valid effective colour"):
            performer_tint(_profile(stale))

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
            self.assertTrue(SifacSongLighting(None, None).directional)


if __name__ == "__main__":
    unittest.main()
