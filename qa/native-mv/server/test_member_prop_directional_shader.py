"""Check native MainProp programs and the opt-in shell splice points."""

from math import floor
import struct
from types import SimpleNamespace
import unittest

from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.streams import EndianBinaryReader

from member_prop_directional_shader import PropFurSource, _FEATURE_SETS, _rewrite_blob, _rewrite_source
from member_prop_fur import pack_fur_cell_ramp
from member_prop_relighting import _fur_shader, set_fur_culling
from test_stage_shader_emission import _blob_member


_LIGHTS = (((0.0, 1.0, 0.0), (0.5, 0.25, 0.25)),)
_FUR = PropFurSource(0.02, (0.0, -0.2, -0.2), 10.0, (0.0, 1.0))
_TINT = (b"    u_xlat16_2.xyz = u_xlat16_3.xyz * _TintColor.xyz + (-u_xlat16_3.xyz);\n"
         b"    u_xlat16_3.xyz = _TintColor.www * u_xlat16_2.xyz + u_xlat16_3.xyz;\n")
_RIM = b"    SV_Target0.xyz = u_xlat16_3.xyz * _RimglightIntensity;\n"
_VERTEX = (b"#ifdef VERTEX\n"
           b"uniform vec4 hlslcc_mtx4x4unity_WorldToObject[4];\n"
           b"in highp vec3 in_NORMAL0;\n"
           b"in highp vec2 in_TEXCOORD0;\n"
           b"void main()\n{\n"
           b"    u_xlat0 = u_xlat0 + hlslcc_mtx4x4unity_ObjectToWorld[3];\n"
           b"    gl_Position = u_xlat0;\n"
           b"    vs_TEXCOORD0.xy = in_TEXCOORD0.xy;\n"
           b"    vs_COLOR0 = in_COLOR0;\n}\n#endif\n")
_FRAGMENT = (b"#ifdef FRAGMENT\n"
             b"in mediump vec4 vs_COLOR0;\n"
             b"uniform mediump sampler2D _RimlightTex;\n"
             b"void main()\n{\n"
             b"    u_xlat16_3 = texture(_MainTex, vs_TEXCOORD0.xy, vs_TEXCOORD0.w);\n"
             b"    u_xlat16_3.xyz *= _AmbientColor.www;\n" + _TINT + _RIM + b"    return;\n}\n#endif\n")


def _packed_programs(programs):
    offset = 4 + 8 * len(programs)
    entries = []
    for program in programs:
        entries.append(struct.pack("<II", offset, len(program)))
        offset += len(program)
    return struct.pack("<I", len(programs)) + b"".join(entries + programs)


class MemberPropDirectionalShaderTests(unittest.TestCase):
    def test_fur_binds_properties_to_a_single_transparent_native_pass(self):
        properties = {"m_Props": [{"m_Name": "_MainTex"}, {"m_Name": "_RimlightTex"}]}
        wrapper = SimpleNamespace(data=None, read_typetree=lambda: {"m_ParsedForm": {"m_PropInfo": properties}})
        blend = {name: {"val": 0.} for name in ("srcBlend", "destBlend", "srcBlendAlpha", "destBlendAlpha")}
        state = {"m_Name": "MAIN", "zTest": {"val": 4.}, "zWrite": {"val": 1.}, "rtSeparateBlend": False,
                 "stencilWriteMask": {"val": 255.}, "rtBlend0": blend}
        subshader = {"m_Passes": [{"m_State": state}], "m_Tags": {"tags": []}}
        main = {"m_ParsedForm": {"m_SubShaders": [subshader], "m_PropInfo": {"m_Props": []}}}

        _fur_shader(main, wrapper, "Elichika/MemberProp/ExampleFur")

        self.assertEqual(main["m_ParsedForm"]["m_Name"], "Elichika/MemberProp/ExampleFur")
        self.assertEqual(main["m_ParsedForm"]["m_PropInfo"], properties)
        self.assertEqual(subshader["m_Tags"]["tags"], [("QUEUE", "Transparent"), ("RenderType", "Transparent")])
        self.assertFalse(state["rtSeparateBlend"])
        self.assertEqual(state["zWrite"]["val"], 0.)
        self.assertEqual(state["stencilWriteMask"]["val"], 0.)
        self.assertEqual(tuple(item["val"] for item in blend.values()), (5., 10., 1., 10.))

    def test_fur_culling_changes_only_the_authored_material_property(self):
        values = [("_CullMode", 2.), ("_RimglightIntensity", 0.)]
        material = {"m_SavedProperties": {"m_Floats": values}, "m_CustomRenderQueue": 3000}
        self.assertEqual(set_fur_culling(material, 0), 2.)
        self.assertEqual(values, [("_CullMode", 0.), ("_RimglightIntensity", 0.)])
        self.assertEqual(material["m_CustomRenderQueue"], 3000)
        with self.assertRaisesRegex(ValueError, "authored face culling"):
            set_fur_culling(material, 3)

    def test_stock_tint_and_rim_keep_original_order(self):
        source = _rewrite_source(_VERTEX + _FRAGMENT, _LIGHTS, None)
        self.assertIn(b"transpose(mat3(hlslcc_mtx4x4unity_WorldToObject", source)
        self.assertIn(b"(elichikaDiffuse - elichikaMean) * elichikaScale", source)
        self.assertIn(_TINT + b"    u_xlat16_3.xyz += elichikaAdded;\n" + _RIM, source)
        self.assertNotIn(b"elichikaShell", source)

    def test_source_surface_uses_cel_light_and_subsurface_before_existing_effects(self):
        source = _rewrite_source(_VERTEX + _FRAGMENT, _LIGHTS, _FUR, (194 / 255, 233 / 255, 241 / 255))
        self.assertIn(b"elichikaPropLight = _TintColor.rgb;", source)
        self.assertIn(b"textureLod(_RimlightTex, vec2(elichikaCelX0, 0.5 * elichikaTexel.y), 0.0).g", source)
        self.assertIn(b"u_xlat16_3.xyz *= elichikaPropLight * (1.0 + vec3(", source)
        self.assertIn(_RIM + b"    SV_Target0.a = elichikaFurAlpha;", source)
        self.assertNotIn(_TINT, source)
        self.assertNotIn(b"elichikaMean", source)

    def test_cel_ramp_keeps_all_active_fur_noise_channels_and_lower_mips(self):
        pixels = bytes(range(21))
        expected = bytes((0, 43, 2, 3, 4, 201, 6, 7, *range(8, len(pixels))))
        self.assertEqual(pack_fur_cell_ramp(pixels, 2, bytes((43, 201))), expected)

    def test_fur_decodes_existing_uv_before_sampling_without_using_vertex_alpha(self):
        for row in (b"u_xlat0", b"u_xlat1"):
            with self.subTest(world_position=row):
                vertex = _VERTEX.replace(b"u_xlat0", row)
                result = _rewrite_source(vertex + _FRAGMENT, _LIGHTS, _FUR)
                self.assertIn(b"floor((in_TEXCOORD0.x + 4.000000000e+00) / 8.000000000e+00)", result)
                self.assertLess(result.index(b"elichikaShell = elichikaLayer / 4.000000000e+01;"),
                                result.index(b"ObjectToWorld[3];"))
                self.assertLess(result.index(row + b".xyz += elichikaFurNormal"), result.index(b"gl_Position"))
                self.assertIn(b"vs_TEXCOORD0.xy = elichikaUV;", result)
                self.assertIn(b"out highp float elichikaShell;", result)
                self.assertIn(b"in highp float elichikaShell;", result)
                self.assertIn(b"vs_COLOR0 = in_COLOR0;", result)
                self.assertNotIn(b"COLOR0.a", result)
                self.assertIn(b"texture(_RimlightTex, vs_TEXCOORD0.xy * 1.000000000e+01)", result)
                self.assertIn(b"if (elichikaFurNoise.r < mix(0.000000000e+00, 1.000000000e+00", result)
                self.assertIn(b"clamp(elichikaFurNoise.a * u_xlat16_3.a - elichikaShell", result)
                self.assertIn(_RIM + b"    SV_Target0.a = elichikaFurAlpha;", result)

    def test_every_shell_band_recovers_float_uv_at_stock_range(self):
        strand_uvs = (0.044444289058446884, 0.41733691096305847, -0.125, 0.875)
        for original in strand_uvs:
            for layer in range(_FUR.shell_count):
                packed, = struct.unpack("<f", struct.pack("<f", original + _FUR.uv_stride * layer))
                recovered = floor((packed + _FUR.uv_stride * 0.5) / _FUR.uv_stride)
                self.assertEqual(recovered, layer)
                self.assertAlmostEqual(packed - _FUR.uv_stride * recovered, original, delta=1.6e-5)

    def test_keeps_every_keyword_pair_and_empty_program(self):
        keys = sorted(sorted(features) for features in _FEATURE_SETS)
        programs = [_blob_member(keywords, source) for source in (_VERTEX + _FRAGMENT, b"") for keywords in keys]
        updated = _rewrite_blob(_packed_programs(programs), _LIGHTS, None)
        for index, (offset, length) in enumerate(struct.iter_unpack("<II", updated[4:132])):
            program = updated[offset:offset + length]
            parsed = ShaderSubProgram(EndianBinaryReader(program, endian="<"))
            self.assertEqual(parsed.m_Keywords, keys[index % 8])
            self.assertTrue(program.endswith(b"tail"))
            if index < 8:
                self.assertIn(b"elichikaDiffuse", parsed.m_ProgramCode)
            else:
                self.assertEqual(program, programs[index])
        programs[-1] = programs[-2]
        with self.assertRaisesRegex(ValueError, "unknown native GLES feature variant"):
            _rewrite_blob(_packed_programs(programs), _LIGHTS, None)

    def test_rejects_unknown_fur_inputs_and_missing_world_transform(self):
        with self.assertRaisesRegex(ValueError, "shell controls"):
            PropFurSource(0.02, (0.0, float("nan"), 0.2), 10.0, (0.0, 1.0))
        with self.assertRaisesRegex(ValueError, "shell controls"):
            PropFurSource(0.02, (0.0, -0.2, -0.2), 10.0, (0.0, 1.0), uv_stride=3.0)
        with self.assertRaisesRegex(ValueError, "native world position"):
            _rewrite_source(_VERTEX.replace(b"ObjectToWorld", b"OtherMatrix") + _FRAGMENT, _LIGHTS, _FUR)
