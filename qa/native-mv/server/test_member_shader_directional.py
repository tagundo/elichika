"""Guard the opt-in signed light contribution and native tint operation."""

import unittest

from member_shader_directional import _TINT, _balanced_limits, _diffuse_source, _names, directional_lights
from sifac_member_light_source import SCHEMA


class BalancedDirectionalTest(unittest.TestCase):
    def test_mean_and_headroom_bound_sum_native_light_energy(self):
        lights = (((0.0, 1.0, 0.0), (0.5, 0.0, 0.25)),
                  ((0.0, -1.0, 0.0), (1.0, 0.0, 0.25)))
        self.assertEqual(_balanced_limits(lights), ((0.375, 0.0, 0.125), (1.125, 0.0, 0.375)))

    def test_balanced_variant_keeps_native_tint_and_ignores_unlit_channels(self):
        tint = (b"    u_xlat16_2.xyz = u_xlat16_3.xyz * _TintColor.xyz + (-u_xlat16_3.xyz);\n"
                b"    u_xlat16_3.xyz = _TintColor.www * u_xlat16_2.xyz + u_xlat16_3.xyz;\n")
        lights = (((0.0, 1.0, 0.0), (0.5, 0.0, 0.25)),)
        location = _TINT.fullmatch(tint)
        source = _diffuse_source(location, lights, True, balanced=True)
        self.assertIn(b"_TintColor.a * (_TintColor.rgb - vec3(1.0))", source)
        self.assertIn(b"greaterThan(elichikaMean, vec3(0.0))", source)
        self.assertIn(b"(elichikaDiffuse - elichikaMean) * elichikaScale", source)
        self.assertTrue(source.endswith(tint + b"    u_xlat16_3.xyz += elichikaAdded;\n"))
        self.assertNotIn(b"min(elichikaDiffuse, elichikaHeadroom)", source)
        self.assertIn(b"min(elichikaDiffuse, elichikaHeadroom)", _diffuse_source(location, lights, True))

    def test_balanced_identity_keeps_legacy_shader_out_of_its_cache(self):
        wrapper, main = _names("stage_93121_slot_3")
        balanced_wrapper, balanced_main = _names("stage_93121_slot_3", balanced=True)
        self.assertEqual(balanced_wrapper, wrapper + "_balanced")
        self.assertEqual(balanced_main, main.removesuffix("/Main") + "_balanced/Main")


class StockColorDirectionalTest(unittest.TestCase):
    def test_stock_color_uses_a_distinct_balanced_identity(self):
        identity = "stage_9300001_0ee810d2111877bc"
        wrapper, main = _names(identity, balanced=True, stock_color=True)
        self.assertEqual(wrapper, "Elichika/Member/" + identity + "_tone_balanced")
        self.assertEqual(main, "Hidden/" + wrapper + "/Main")
        self.assertNotEqual((wrapper, main), _names(identity, balanced=True))
        with self.assertRaisesRegex(ValueError, "balanced performer shader identity"):
            _names(identity, stock_color=True)
        largest, _ = _names("stage_2147483647_0ee810d2111877bc", balanced=True, stock_color=True)
        self.assertEqual(len(largest), 63)
        with self.assertRaisesRegex(ValueError, "63-character limit"):
            _names("stage_2147483647_0ee810d2111877bc1", balanced=True, stock_color=True)

    def test_stock_color_applies_source_lights_then_stock_tint(self):
        original = (b"    u_xlat16_2.xyz = u_xlat16_3.xyz * _TintColor.xyz + (-u_xlat16_3.xyz);\n"
                    b"    u_xlat16_3.xyz = _TintColor.www * u_xlat16_2.xyz + u_xlat16_3.xyz;\n")
        location = _TINT.fullmatch(original)
        lights = (((0.0, 1.0, 0.0), (0.5, 0.0, 0.25)),
                  ((1.0, 0.0, 0.0), (0.2, 0.0, 0.5)))
        source = _diffuse_source(location, lights, True, balanced=True, stock_ambient=(0.625, 0.5, 0.375))
        self.assertIn(b"elichikaLightEnergy = vec3(7.000000000e-01, 0.000000000e+00, 7.500000000e-01)", source)
        self.assertIn(b"elichikaAmbient = vec3(6.250000000e-01, 5.000000000e-01, 3.750000000e-01)", source)
        self.assertIn(b"elichikaLocalEnergy = elichikaAmbient + elichikaDiffuse;", source)
        self.assertIn(b"elichikaPeakEnergy = elichikaAmbient + elichikaLightEnergy;", source)
        self.assertIn(b"elichikaWhiteReference = max(1.0", source)
        self.assertIn(b"clamp(vec3(1.0) - elichikaLocalEnergy / elichikaWhiteReference, 0.0, 1.0)", source)
        self.assertIn(b"smoothstep(0.35, 0.9, elichikaStockPeak)", source)
        self.assertIn(b"0.2 * (1.0 - 0.65 * elichikaHighlight)", source)
        self.assertIn(b"elichikaStockRgb = u_xlat16_3.xyz;", source)
        self.assertTrue(source.endswith(b"    u_xlat16_3.xyz = elichikaShadedRgb;\n" + original))
        self.assertNotIn(b"_TintColor", source[:-len(original)])
        legacy = _diffuse_source(location, lights, True, balanced=True)
        self.assertNotIn(b"elichikaStockRgb", legacy)


class SourceDirectionalLightTest(unittest.TestCase):
    def test_effective_colour_without_alpha(self):
        """ANALYSIS2 A8: a performer directional holds effectiveColor / 255 (here 1 lower than the authored byte, as
        the f32 rule gives for some colour2); the alpha byte scales nothing; an all-black light is skipped."""
        def light(color, effective):
            return {"kind": "directional", "groupMask": 2, "direction": (0., 1., 0.), "color": color,
                    "effectiveColor": effective}

        profile = {"schema": SCHEMA, "directionBasis": "sifac-native-y-up",
                   "records": [light([60, 120, 255, 128], [59, 120, 255, 128]), light([0, 0, 0, 255], [0, 0, 0, 255]),
                               {**light([255, 255, 255, 255], [255, 255, 255, 255]), "groupMask": 1}]}
        self.assertEqual(directional_lights(profile), (((-0., -1., 0.), (59 / 255, 120 / 255, 1.)),))
        del profile["records"][0]["effectiveColor"]
        with self.assertRaisesRegex(ValueError, "no valid effective colour"):
            directional_lights(profile)


if __name__ == "__main__":
    unittest.main()
