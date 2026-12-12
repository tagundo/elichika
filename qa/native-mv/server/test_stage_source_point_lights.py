"""Source point lights on the stage emission shader (ANALYSIS2 2026-12-11 A3; r21 E8-E10, POINT_LIGHT_RULE)."""

import os
from pathlib import Path
import struct
import unittest

from PIL import Image
import UnityPy
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_scene_hierarchy import point_light_routes, withheld_point_light_materials
from stage_shader_emission import (
    POINT_LIGHT_RULE, POINT_LIGHTS_PROPERTY, _rewrite_blob, prepass_point_lights, stage_light_source,
    stage_point_lights,
)
from test_stage_material_blend import ST011, mad_state
from webtools.core.sifac_stage_lighting import effective_color


# effectiveColor: what the ModTools reader adds (ANALYSIS2 A8), here with colour2 = colour.
AMBIENT = {"light": {"groupMask": 1, "kind": "ambient", "color": [40, 40, 40, 255], "effectiveColor": [40, 40, 40, 255]}}
DIRECTIONAL = {"light": {"groupMask": 1, "kind": "directional", "direction": [0., -0.71, -0.71],
                         "color": [80, 80, 80, 255], "effectiveColor": [80, 80, 80, 255]}}


def point(attenuation, near=5., far=10., group=1):
    return {"light": {"groupMask": group, "kind": "point", "position": [1., 2., 3.], "color": [80, 80, 80, 255],
                      "effectiveColor": [80, 80, 80, 255], "rangeMin": near, "rangeMax": far,
                      "attenuation": attenuation}}


GATE = f"    if ({POINT_LIGHTS_PROPERTY} > 0.5) {{".encode("ascii")
DECLARATION = b"uniform \tfloat " + POINT_LIGHTS_PROPERTY.encode("ascii") + b";\n"
REFLECTION = ["_THIRD_TEX_MODE_EMISSIVE", "_CUBEMAP_MODE_FRAGMENT", "_CUBEMAP_BLEND_OP_ADD",
              "_CUBEMAP_REFLECTIVITY_VERTEX_ALPHA"]
FRAGMENT = (b"#ifdef FRAGMENT\n"
            b"uniform \tvec3 _WorldSpaceCameraPos;\n"
            b"uniform \tmediump vec4 _EmissiveColor;\n"
            b"uniform \tfloat _EmissiveIntensity;\n"
            b"uniform mediump samplerCube _Cube;\n"
            b"in highp vec3 vs_TEXCOORD2;\n"
            b"in mediump vec3 vs_TEXCOORD3;\n"
            b"out mediump vec4 SV_Target0;\n"
            b"void main() {\n    SV_Target0 = vec4(1.0);\n    return;\n}\n#endif")


def _member(keywords, code):
    def array(data):
        return struct.pack("<I", len(data)) + data + bytes((-len(data)) % 4)

    return (struct.pack("<6I", 201802150, 4, 0, 0, 0, 0) + struct.pack("<I", len(keywords))
            + b"".join(array(keyword.encode("ascii")) for keyword in keywords) + array(code) + b"tail")


def _programs(blob):
    count, = struct.unpack_from("<I", blob)
    for index in range(count):
        offset, length = struct.unpack_from("<II", blob, 4 + 8 * index)
        yield ShaderSubProgram(EndianBinaryReader(blob[offset:offset + length], endian="<"))


class PointLightSourceTests(unittest.TestCase):
    def test_zero_exponent_point_light_is_skipped_instead_of_refused(self):
        plain = stage_light_source([AMBIENT, DIRECTIONAL])
        self.assertEqual(stage_light_source([AMBIENT, DIRECTIONAL, point(0., 5., 40.)]), plain)
        self.assertEqual(prepass_point_lights([AMBIENT, DIRECTIONAL, point(0., 5., 40.)]), [])
        self.assertEqual(len(stage_point_lights([AMBIENT, DIRECTIONAL, point(0., 5., 40.)])), 1)
        one = stage_light_source([AMBIENT, DIRECTIONAL, point(1.)])
        self.assertEqual(stage_light_source([AMBIENT, DIRECTIONAL, point(0.), point(1.)]), one)
        self.assertEqual(one.count(b"float fade"), 1)

    def test_other_point_lights_keep_the_previous_source(self):
        source = stage_light_source([AMBIENT, DIRECTIONAL, point(2., 7., 15.)])
        self.assertIn(b"float distancePower = pow(clamp(dist / 1.500000000e+01, 0.0, 1.0), 2.000000000e+00);", source)
        self.assertNotIn(POINT_LIGHTS_PROPERTY.encode("ascii"), source)
        for bad in (point(-1.), point(65.), point(1., 10., 5.)):
            with self.assertRaisesRegex(ValueError, "distance attenuation"):
                stage_light_source([AMBIENT, DIRECTIONAL, bad])
        self.assertEqual(stage_point_lights([AMBIENT, point(1., group=2)]), [])

    def test_a_prepass_draw_takes_every_active_point_light_with_no_count_cap(self):
        """r21 E9 (prepass gather 0x457e00): no count cap and no per-draw selection; st009 has 5 point lights. A light
        in any non-zero group with rangeMax > 0 and a != 0 counts; the others add nothing."""
        lights = [point(float(power), 1. + power, 20. + power) for power in range(1, 6)]
        records = [AMBIENT, DIRECTIONAL, point(0.), *lights, point(1., 0., 0.), point(1., group=0)]
        self.assertEqual(prepass_point_lights(records), [row["light"] for row in lights])
        source = stage_light_source(records)
        self.assertEqual(source.count(b"float fade"), 5)
        self.assertEqual(source, stage_light_source([AMBIENT, DIRECTIONAL, *lights]))
        for power in range(1, 6):
            self.assertIn(f"pow(clamp(dist / {20. + power:.9e}, 0.0, 1.0), {float(power):.9e});".encode(), source)
        other_group = point(1., group=2)
        self.assertEqual(prepass_point_lights([AMBIENT, other_group]), [other_group["light"]])
        self.assertIn("no count cap", POINT_LIGHT_RULE)

    def test_lights_hold_the_effective_colour_without_alpha(self):
        """ANALYSIS2 A8: each light holds effectiveColor / 255, which the f32 rule makes 1 lower than the authored
        byte for some colour2 (authored 60 with colour2 255 holds 59, as st005 #0), and the alpha byte scales
        nothing. A record without the effective colour (an older reader) is refused."""
        dimmed = {"light": {**AMBIENT["light"], "color": [60, 60, 60, 255], "color2": [255, 255, 255, 255],
                            "effectiveColor": effective_color([60, 60, 60, 255], [255, 255, 255, 255])}}
        self.assertEqual(dimmed["light"]["effectiveColor"][:3], [59, 59, 59])
        source = stage_light_source([dimmed, DIRECTIONAL])
        self.assertIn(f"    vec3 stageDiffuseLight = vec3({59 / 255:.9e}, {59 / 255:.9e}, {59 / 255:.9e});".encode(),
                      source)
        half_alpha = {"light": {**DIRECTIONAL["light"], "color": [80, 80, 80, 128], "effectiveColor": [80, 80, 80, 128]}}
        self.assertEqual(stage_light_source([AMBIENT, half_alpha]), stage_light_source([AMBIENT, DIRECTIONAL]))
        self.assertIn(f"vec3 C = vec3({80 / 255:.9e}, {80 / 255:.9e}, {80 / 255:.9e});".encode(), source)
        stale = {"light": {key: value for key, value in AMBIENT["light"].items() if key != "effectiveColor"}}
        with self.assertRaisesRegex(ValueError, "no valid effective colour"):
            stage_light_source([stale, DIRECTIONAL])

    def test_gate_puts_only_the_point_terms_under_the_material_float(self):
        records = [AMBIENT, DIRECTIONAL, point(1.), point(0.)]
        plain, gated = stage_light_source(records), stage_light_source(records, point_gate=True)
        lines = gated.split(b"\n")
        start = lines.index(GATE)
        stop = next(index for index, line in enumerate(lines) if line.startswith(b"    vec3 stageSpecular = ")) - 1
        self.assertEqual((gated.count(GATE), lines[stop]), (1, b"    }"))
        self.assertEqual(lines[:start] + [line[4:] for line in lines[start + 1:stop]] + lines[stop + 1:],
                         plain.split(b"\n"))
        self.assertTrue(all(start < index < stop for index, line in enumerate(lines) if b"float fade" in line))
        # Without a point light that adds light there is nothing to gate.
        self.assertEqual(stage_light_source([AMBIENT, DIRECTIONAL, point(0.)], point_gate=True),
                         stage_light_source([AMBIENT, DIRECTIONAL]))

    def test_gated_program_declares_the_float_in_lit_variants_only(self):
        lit, emissive = _member(REFLECTION, FRAGMENT), _member(["_THIRD_TEX_MODE_EMISSIVE"], FRAGMENT)
        blob = struct.pack("<5I", 2, 20, len(lit), 20 + len(lit), len(emissive)) + lit + emissive
        lighting = stage_light_source([AMBIENT, DIRECTIONAL, point(1.)], point_gate=True)
        gated, count = _rewrite_blob(blob, lighting, True)
        plain, _ = _rewrite_blob(blob, stage_light_source([AMBIENT, DIRECTIONAL, point(1.)]))
        self.assertEqual(count, 2)
        (lit_gated, other_gated), (lit_plain, other_plain) = _programs(gated), _programs(plain)
        self.assertEqual(other_gated.m_ProgramCode, other_plain.m_ProgramCode)
        self.assertEqual(lit_gated.m_ProgramCode.count(DECLARATION), 1)
        self.assertIn(b"uniform \tfloat _EmissiveIntensity;\n" + DECLARATION, lit_gated.m_ProgramCode)
        self.assertEqual(lit_gated.m_ProgramCode.replace(DECLARATION, b""),
                         lit_plain.m_ProgramCode.replace(stage_light_source([AMBIENT, DIRECTIONAL, point(1.)]),
                                                         lighting))
        declared = _member(REFLECTION, FRAGMENT.replace(b"_EmissiveIntensity;\n", b"_EmissiveIntensity;\n" + DECLARATION))
        with self.assertRaisesRegex(ValueError, "point-light material float"):
            _rewrite_blob(struct.pack("<3I", 1, 12, len(declared)) + declared, lighting, True)


def _fragment(program):
    return {"madPrograms": [{"kind": "vertex", "shader": "ll3model-00000000"}, {"kind": "fragment", "shader": program}]}


class PointLightRouteTests(unittest.TestCase):
    """The point-light route of a stage material from its MAD pixel program and render state (ModTools
    point_light_route; r21 E8-E10)."""

    STATES = {"opaque": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6]),
              "blended": mad_state(2, 0xe1, 0xf6, [128, 0, 127, 6]),
              "blended_unlit": mad_state(2, 0xf1, 0xe6, [128, 0, 127, 6]),
              "preset_one": mad_state(2, 0xe1, 0xf6, [128, 1, 127, 6]),
              "unflagged_preset": mad_state(0, 0xe1, 0xf6, [128, 4, 127, 6]),
              "default_lit": mad_state(2, 0, 0, [128, 3, 127, 6]),
              "water": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6]),
              "sea": mad_state(2, 0xe1, 0xf6, [128, 0, 127, 6]),
              "monitor": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6]),
              "nofog_unlit": mad_state(0, 0xf1, 0xe6, [128, 1, 127, 6]),
              "nofog_lit": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6]),
              "builtin_unlit": mad_state(0, 0xf1, 0xe6, [128, 1, 127, 6], programs=0),
              "builtin_lit": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6], programs=0)}
    SOURCES = {**{name: _fragment("ll3model-00000000") for name in STATES},
               "water": _fragment("water-01"), "sea": _fragment("sea-1011"), "monitor": _fragment("ll3monitor"),
               "nofog_unlit": _fragment("ll3model_nofog-00000000"), "nofog_lit": _fragment("ll3model_nofog-00000000"),
               "builtin_unlit": {"madPrograms": []}, "builtin_lit": {"madPrograms": []}}

    def test_program_blend_preset_and_lighting_flag_select_the_route(self):
        self.assertEqual(point_light_routes(self.STATES, self.SOURCES, self.STATES), {
            "opaque": "prepass", "blended": "forward", "blended_unlit": "unlit", "preset_one": "prepass",
            "unflagged_preset": "prepass", "default_lit": "forward", "water": "forward", "sea": "prepass",
            "monitor": "unlit", "nofog_unlit": "unlit", "nofog_lit": None, "builtin_unlit": "unlit",
            "builtin_lit": None})
        # A source read without madPrograms falls back to the one gEmissionByShader program.
        self.assertEqual(point_light_routes(self.STATES, {"blended": {"gEmissionByShader": [
            {"shader": "ll3model-00000000"}]}}, {"blended"}), {"blended": "forward"})
        with self.assertRaisesRegex(ValueError, "no MAD render state"):
            point_light_routes(self.STATES, self.SOURCES, {"missing"})

    def test_forward_and_unlit_materials_are_withheld_and_an_undecoded_route_is_refused(self):
        decoded = set(self.STATES) - {"nofog_lit", "builtin_lit"}
        self.assertEqual(withheld_point_light_materials(self.STATES, self.SOURCES, decoded), {
            "blended": "forward", "blended_unlit": "unlit", "default_lit": "forward", "water": "forward",
            "monitor": "unlit", "nofog_unlit": "unlit", "builtin_unlit": "unlit"})
        self.assertEqual(withheld_point_light_materials(self.STATES, self.SOURCES, {"opaque", "sea"}), {})
        with self.assertRaisesRegex(ValueError, "point-light path of builtin_lit, nofog_lit is not decoded"):
            withheld_point_light_materials(self.STATES, self.SOURCES, self.STATES)

    def test_st011_withholds_its_two_unlit_emission_materials(self):
        """candle_mt (blend preset 0) and sky_mt have the lighting flag off: unlit ll3model draws read vAmbientColor only
        (POINT_LIGHT_RULE), so they take no point light. The other blended rows are program-less."""
        sources = {name: _fragment("ll3model-00000000") for name in ST011}
        withheld = withheld_point_light_materials(ST011, sources, {name for name in ST011 if ST011[name]["programs"]})
        self.assertEqual(withheld, {"candle_mt": "unlit", "sky_mt": "unlit"})


_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
_NAMES = ["lit_mt", "blend_mt", "plain_mt"]


def stock_stage(lights, no_point_lights=frozenset(), surface=None):
    from stage_scene_hierarchy import replace_hierarchy

    folder = Path(_STOCK)
    shader, = [obj for obj in UnityPy.load((folder / "stage-shader.unity3d").read_bytes()).objects
               if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/Stage"]
    quad = {"positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]], "uv0": [[0, 0], [1, 0], [0, 1]]}
    document = {"nodes": [{"name": "Root", "parent": None,
                           "submeshes": [{**quad, "material": i} for i in range(len(_NAMES))]}],
                "materials": [{"name": name, "texture": 0, "color": [1., 1., 1., 1.]} for name in _NAMES]}
    image = Image.new("RGBA", (4, 4), (200, 100, 50, 255))
    return replace_hierarchy((folder / "stage.unity3d").read_bytes(), document, [image], emission_shader=shader,
                             emission_colors={"lit_mt": (0., 0., 0., 1.), "blend_mt": (0., 0., 0., 1.)},
                             lights=lights, specular={}, no_point_lights=no_point_lights, surface=surface)


def written(raw):
    materials, shaders = {}, {}
    for obj in UnityPy.load(raw).objects:
        if obj.type.name == "Material":
            tree = obj.read_typetree()
            materials[tree["m_Name"]] = dict(tree["m_SavedProperties"]["m_Floats"])
        elif obj.type.name == "Shader" and obj.peek_name() == "Elichika/StageEmission":
            tree = obj.read_typetree()
            blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
            shaders = {"props": {prop["m_Name"]: prop for prop in tree["m_ParsedForm"]["m_PropInfo"]["m_Props"]},
                       "codes": [program.m_ProgramCode for program in _programs(blob)]}
    return materials, shaders


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK to a folder with the Android stage.unity3d and "
                             "stage-shader.unity3d templates.")
class StockPointLightBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lights = [AMBIENT, DIRECTIONAL, point(1.), point(0.)]
        cls.plain, cls.plain_receipt = stock_stage([AMBIENT, DIRECTIONAL, point(1.)])
        cls.gated, cls.receipt = stock_stage(lights, {"blend_mt": "forward"})

    def test_source_directional_rim_and_mask_binding(self):
        from stage_surface_response import DIRECTIONAL as DIRECTION, RIM, MASK

        surface = {"ambientOnly": ["blend_mt"], "rim": {"lit_mt": 0.2}, "masks": {}}
        raw, _ = stock_stage([AMBIENT, DIRECTIONAL, point(1.)], {"blend_mt": "unlit"}, surface)
        mats, shader = written(raw)
        self.assertEqual(mats["blend_mt"][DIRECTION], 0.)
        self.assertEqual(mats["lit_mt"][DIRECTION], 1.)
        self.assertAlmostEqual(mats["lit_mt"][RIM], 0.2)
        self.assertEqual(mats["lit_mt"][MASK], 0.)
        self.assertTrue(any(b"float emissionMask" in c and b"float rim" in c for c in shader["codes"]))

    def test_withheld_material_saves_zero_and_the_others_one(self):
        materials, shader = written(self.gated)
        self.assertEqual(materials["blend_mt"][POINT_LIGHTS_PROPERTY], 0.)
        self.assertEqual(materials["lit_mt"][POINT_LIGHTS_PROPERTY], 1.)
        self.assertNotIn(POINT_LIGHTS_PROPERTY, materials["plain_mt"])  # not on the emission shader
        prop = shader["props"][POINT_LIGHTS_PROPERTY]
        self.assertEqual((prop["m_Type"], prop["m_DefValue[0]"]), (2, 1.))
        gated = [code for code in shader["codes"] if GATE in code]
        self.assertTrue(gated)
        self.assertTrue(all(code.count(DECLARATION) == 1 and code.count(b"float fade") == 1 for code in gated))
        self.assertTrue(all(GATE in code for code in shader["codes"] if b"float fade" in code))
        self.assertEqual(self.receipt["sourcePointLights"]["withheldMaterials"], ["blend_mt"])
        self.assertEqual(self.receipt["sourcePointLights"]["withheldRoutes"], {"blend_mt": "forward"})
        self.assertEqual((self.receipt["sourcePointLights"]["prepass"],
                          self.receipt["sourcePointLights"]["skipped"]), (1, 1))
        # A set of names (no routes) binds the same bytes.
        self.assertEqual(stock_stage([AMBIENT, DIRECTIONAL, point(1.), point(0.)], {"blend_mt"})[0], self.gated)

    def test_no_withheld_material_keeps_the_previous_binding(self):
        materials, shader = written(self.plain)
        self.assertNotIn(POINT_LIGHTS_PROPERTY, shader["props"])
        self.assertFalse(any(POINT_LIGHTS_PROPERTY in floats for floats in materials.values()))
        self.assertFalse(any(POINT_LIGHTS_PROPERTY.encode("ascii") in code for code in shader["codes"]))
        self.assertNotIn("sourcePointLights", self.plain_receipt)
        # The same lights with a zero-exponent point light give the same bytes and say so in the receipt.
        same, receipt = stock_stage([AMBIENT, DIRECTIONAL, point(1.), point(0.)])
        self.assertEqual(same, self.plain)
        self.assertEqual(receipt["sourcePointLights"]["withheldMaterials"], [])

    def test_more_than_two_point_lights_are_drawn_and_named_in_the_receipt(self):
        lights = [AMBIENT, DIRECTIONAL, *(point(float(power)) for power in range(1, 6))]
        raw, receipt = stock_stage(lights, {"blend_mt": "unlit"})
        materials, shader = written(raw)
        self.assertEqual((materials["blend_mt"][POINT_LIGHTS_PROPERTY], materials["lit_mt"][POINT_LIGHTS_PROPERTY]),
                         (0., 1.))
        self.assertTrue(any(code.count(b"float fade") == 5 for code in shader["codes"]))
        self.assertEqual({key: receipt["sourcePointLights"][key] for key in ("prepass", "skipped", "withheldRoutes")},
                         {"prepass": 5, "skipped": 0, "withheldRoutes": {"blend_mt": "unlit"}})
        _, ungated = stock_stage(lights)
        self.assertEqual((ungated["sourcePointLights"]["prepass"], ungated["sourcePointLights"]["withheldMaterials"]),
                         (5, []))

    def test_withholding_without_a_prepass_point_light_changes_nothing(self):
        lights = [AMBIENT, DIRECTIONAL, point(0.)]
        self.assertEqual(stock_stage(lights, {"blend_mt"})[0], stock_stage([AMBIENT, DIRECTIONAL])[0])
        with self.assertRaisesRegex(ValueError, "Only a material bound"):
            stock_stage(lights, {"plain_mt"})

    def test_cutout_and_two_sided_copies_keep_the_gate(self):
        from stage_material_blend import emission_cutout_tree, emission_two_sided_tree

        env = UnityPy.load(self.gated)
        source, = [obj for obj in env.objects if obj.type.name == "Shader"
                   and obj.peek_name() == "Elichika/StageEmission"]
        for build in (emission_cutout_tree, emission_two_sided_tree):
            tree, _ = build(source)
            blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
            self.assertTrue(any(GATE in program.m_ProgramCode for program in _programs(blob)))
            self.assertIn(POINT_LIGHTS_PROPERTY, [prop["m_Name"] for prop in tree["m_ParsedForm"]["m_PropInfo"]["m_Props"]])


_SH_CUSTOM = os.environ.get("SIFAC_TEST_SH_CUSTOM_PAC")
_SLOT_STRIDE = 0x50
_SPOT_GATES = (0x44, 0x44 + _SLOT_STRIDE)  # vPointLights slot +0x44 > 0 enters the slot's spot block


def _cpu_point_slot(cone):
    """One vPointLights slot as the CPU packs a stage point light (ANALYSIS2 5.1): +0x0c = light+0x20 = 0 and
    +0x40 = (light+0x9c, light+0xa0, 0, 0) = (0, 1.0472, 0, 0), the light constructor default; ``cone`` replaces
    +0x40 (the control). The other words are finite and do not matter."""
    return [3., 4., 5., 0., 1., 1., 1., 1., 5., 10., 1., 0., 0., 0., 1., 0., *cone]


def _spot_factors(shp, cone):
    """Run the spot block of each point slot of one PS4 ll3model fragment variant (float32, DX10_CLAMP: a clamped
    NaN is 0) and return {slot gate offset: the block's clamped result}. Registers set outside the block read 1.0."""
    import math
    import re
    import numpy as np
    from webtools.core import sifac_shader_gcn as gcn, sifac_shader_orb as orb

    f32 = np.float32
    meta, code = orb.orb(shp), orb.shdr(shp)["code_start"]
    base = {row["name"]: row["offset"] for row in meta["constants"]}["vPointLights"]
    words = _cpu_point_slot(cone) * 2
    program = gcn.decode(shp, code)
    loaded, out = {}, {}

    def registers(text):
        found = re.fullmatch(r"([sv])\[(\d+):(\d+)\]", text)
        return [f"{found[1]}{k}" for k in range(int(found[2]), int(found[3]) + 1)] if found else [text]

    def load(row):
        for k, name in enumerate(registers(row.dst)):
            loaded[name] = int(row.srcs[1], 16) * 4 + 4 * k

    for index, row in enumerate(program):
        if row.op and row.op.startswith("s_buffer_load"):
            load(row)
            continue
        if row.op != "v_cmp_gt_f32" or row.srcs[0] not in loaded or row.srcs[1].strip() != "0":
            continue
        gate = loaded[row.srcs[0]] - base
        branch = next(other for other in program[index:] if other.op == "s_cbranch_vccz")
        target = int(branch.text.split()[-1], 16)
        state, result = {}, None

        def value(text):
            text = text.strip()
            negative, text = text.startswith("-"), text.lstrip("-")
            absolute, text = text.startswith("|"), text.strip("|")
            if text in state:
                number = state[text]
            elif text in loaded:
                offset = loaded[text] - base
                number = f32(words[offset // 4]) if 0 <= offset < 2 * _SLOT_STRIDE else f32(1.)
            elif re.fullmatch(r"[sv]\d+", text):
                number = f32(1.)
            else:
                literal = orb.lit(text)
                number = f32(int(literal)) if re.fullmatch(r"-?\d+", literal) else f32(float(literal))
            number = abs(number) if absolute else number
            return f32(-number) if negative else f32(number)

        for other in program:
            if not branch.off < other.off < target or not other.op:
                continue
            if other.op.startswith("s_buffer_load"):
                load(other)
                continue
            if other.op.startswith("s_"):
                continue
            a = [value(text) for text in other.srcs]
            with np.errstate(all="ignore"):
                op = other.op
                if op == "v_mov_b32":
                    r = a[0]
                elif op == "v_add_f32":
                    r = a[0] + a[1]
                elif op == "v_sub_f32":
                    r = a[0] - a[1]
                elif op == "v_subrev_f32":
                    r = a[1] - a[0]
                elif op == "v_mul_f32":
                    r = a[0] * a[1]
                elif op in ("v_mad_f32", "v_madmk_f32", "v_madak_f32"):
                    r = a[0] * a[1] + a[2]
                elif op == "v_mac_f32":
                    r = a[0] * a[1] + value(other.dst)
                elif op == "v_rcp_f32":
                    r = f32(1) / a[0] if a[0] != 0 else f32(math.copysign(np.inf, a[0]))
                elif op == "v_rsq_f32":
                    r = f32(1) / np.sqrt(a[0]) if a[0] != 0 else f32(np.inf)
                elif op in ("v_sin_f32", "v_cos_f32"):
                    turn = getattr(math, op[2:5])
                    r = f32(turn(2 * math.pi * float(a[0]))) if np.isfinite(a[0]) else f32(np.nan)
                elif op == "v_fract_f32":
                    r = a[0] - np.floor(a[0])
                else:
                    raise AssertionError(f"Unexpected instruction in a spot block: {other.text}")
            r = f32(r)
            if other.mods.get("clamp"):
                r = f32(0) if np.isnan(r) else f32(min(max(r, 0), 1))
            state[other.dst.split(",")[0].strip()] = r
            result = (float(r), bool(other.mods.get("clamp")))
        out[gate] = result
    return out


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")


def _stage_fragment_programs(folder):
    """The ll3model fragment programs (8-digit names) that the MAD shader rows of the 30 stage PACs name."""
    from struct import unpack_from
    from webtools.core import sifac_stage_source
    from webtools.core.sifac_stage_emission import _name

    used = set()
    for pac in sorted(Path(folder).glob("st*.pac")):
        mad = sifac_stage_source.read_model_members(pac)["mad"]
        count, = unpack_from("<H", mad, 42)
        offset, = unpack_from("<I", mad, 52)
        used |= {_name(mad, unpack_from("<I", mad, offset + 0x30 * index + 4)[0]) for index in range(count)}
    return sorted(name for name in used if name.startswith("ll3model-") and len(name) == len("ll3model-00000000"))


@unittest.skipUnless(_SH_CUSTOM and _PACS, "Set SIFAC_TEST_SH_CUSTOM_PAC (the PS4 shader/ps4/sh_custom.pac) and "
                                          "SIFAC_TEST_STAGE_PAC_DIR (the SIFAC PS4 stage/ folder).")
class ForwardVariantSpotBlockTests(unittest.TestCase):
    """ANALYSIS2 A3 test: every ll3model forward point-light variant that a stage uses has the same spot block as
    ll3model-00000000 key 0x10 (the verified case), so a blended lit material's point lights are 0 in the source
    (POINT_LIGHT_RULE): the CPU-packed cone (0, 1.0472) gives 0 x inf = NaN, clamped to 0."""

    def test_every_stage_ll3model_forward_variant_zeroes_the_cpu_packed_point_light(self):
        from webtools.core import sifac_shader_archive

        data = Path(_SH_CUSTOM).read_bytes()
        groups = sifac_shader_archive._groups(data)
        programs = _stage_fragment_programs(_PACS)
        self.assertEqual(len(programs), 26)
        checked = 0
        for name in programs:
            (_, _, start, blob), = groups[name]
            for tag, _, _, _, child, size in sifac_shader_archive._entries(blob, start):
                shp = data[child:child + size]
                key, = struct.unpack_from("<I", shp)
                if tag != "SHP" or not key & 0x10 or key & 0x200 and not key & 0x800000:
                    continue  # unlit, or the opaque lit prepass variant (bit 9 without bit 23)
                with self.subTest(program=name, key=hex(key)):
                    self.assertEqual(_spot_factors(shp, (0., 1.0472, 0., 0.)),
                                     {gate: (0., True) for gate in _SPOT_GATES})
                    control = _spot_factors(shp, (0., 1.0472, .5, .5))
                    self.assertTrue(all(value > 0 for value, _ in control.values()), control)
                checked += 1
        # per program: keys 0x10, 0x18, 0x110 and 0x118, each also with 0x800000 and with 0x800200 added
        self.assertEqual(checked, 26 * 12)


@unittest.skipUnless(_PACS, "Set SIFAC_TEST_STAGE_PAC_DIR to the SIFAC PS4 stage/ folder (and SIFAC_TOOLS_DIR).")
class SourceStageTests(unittest.TestCase):
    """Real stages: which emission materials withhold the point lights (r21 E8-E10 routes, 2026-12-11 survey of the 30
    stages with ModTools point_light_route: every emission material has a decoded route)."""

    EXPECTED = {
        "st005": (0, 1, {"Glowwall_mt": "forward", "Glowwall_off_mt": "unlit", "mountain_mt": "unlit",
                         "sky_mt": "unlit"}),
        "st009": (5, 5, {"musemark_mt": "forward", "neon_love_mt": "unlit", "st09_star_mt": "unlit"}),
        "st011": (2, 2, {"candle_mt": "unlit", "sky_mt": "unlit"}),
        "st109": (1, 1, {"grass_mt": "forward", "grass2_mt": "forward", "outside_mt": "unlit",
                         "roofcloth_mt": "unlit"}),
        "st112": (2, 2, {"promap_saka_ami_mt": "forward", "whiteline_mt": "forward", "mountain_mt": "unlit",
                         "tree_off_mt": "unlit", "umekomipole_mt": "unlit", "umekomispot_mt": "unlit"})}

    def test_point_lights_and_withheld_emission_materials(self):
        from stage_material_blend import emission_material_names
        from webtools.core import sifac_stage_source

        for name, (prepass, total, withheld) in self.EXPECTED.items():
            with self.subTest(stage=name):
                pac = Path(_PACS) / f"{name}.pac"
                stage = sifac_stage_source.load_native(pac, skinned_draws=True)
                lights = stage["sourceLighting"]["light"]["records"]
                self.assertEqual((len(prepass_point_lights(lights)), len(stage_point_lights(lights))), (prepass, total))
                sources = stage["sourceMaterialEmission"]
                emission = emission_material_names(sources)
                states = sifac_stage_source.read_material_render_states(pac)
                self.assertEqual(withheld_point_light_materials(states, sources, emission), withheld)


@unittest.skipUnless(_PACS and _STOCK, "Set SIFAC_TEST_STAGE_PAC_DIR and ELICHIKA_TEST_STAGE_BLEND_STOCK.")
class SourceStageBuildTests(unittest.TestCase):
    def test_st109_grass_receives_no_point_light(self):
        from sifac_0540_stage import _template
        from stage_scene_hierarchy import replace_sifac_stage
        from webtools.core import sifac_stage_source

        stock, pac = Path(_STOCK), Path(_PACS) / "st109.pac"
        options = {"source_lighting": True, "cube_template": _template(stock / "stage-cube.unity3d", "Cubemap"),
                   "emission_shader": _template(stock / "stage-shader.unity3d", "Shader", "AS/Stage")}
        stage = sifac_stage_source.load_native(pac)
        with self.assertRaisesRegex(ValueError, "need the MAD render states"):
            replace_sifac_stage((stock / "stage.unity3d").read_bytes(), stage, **options)
        raw, receipt = replace_sifac_stage((stock / "stage.unity3d").read_bytes(), stage, **options,
                                           render_states=sifac_stage_source.read_material_render_states(pac))
        materials, shader = written(raw)
        withheld = {name for name, floats in materials.items() if floats.get(POINT_LIGHTS_PROPERTY) == 0.}
        lit = {name for name, floats in materials.items() if floats.get(POINT_LIGHTS_PROPERTY) == 1.}
        self.assertEqual(withheld, {"grass_mt", "grass2_mt", "outside_mt", "roofcloth_mt"})
        self.assertEqual(len(lit) + len(withheld), receipt["emissionMaterials"])
        self.assertEqual(receipt["sourcePointLights"]["withheldMaterials"],
                         ["grass2_mt", "grass_mt", "outside_mt", "roofcloth_mt"])
        self.assertEqual(receipt["sourcePointLights"]["withheldRoutes"],
                         {"grass2_mt": "forward", "grass_mt": "forward", "outside_mt": "unlit",
                          "roofcloth_mt": "unlit"})
        self.assertTrue(any(GATE in code for code in shader["codes"]))


if __name__ == "__main__":
    unittest.main()
