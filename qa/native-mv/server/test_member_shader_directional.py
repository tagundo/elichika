"""Guard the opt-in signed light contribution and native tint operation."""

import unittest

from member_shader_directional import _TINT, _balanced_limits, _diffuse_source, _names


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


if __name__ == "__main__":
    unittest.main()
