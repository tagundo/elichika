"""Source point lights on the stage emission shader (ANALYSIS2 2026-12-11 A3, POINT_LIGHT_RULE)."""

import os
from pathlib import Path
import struct
import unittest

from PIL import Image
import UnityPy
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_scene_hierarchy import blended_lit_materials
from stage_shader_emission import (
    POINT_LIGHTS_PROPERTY, _rewrite_blob, forward_point_lights, stage_light_source, stage_point_lights,
)
from test_stage_material_blend import ST011, mad_state


AMBIENT = {"light": {"groupMask": 1, "kind": "ambient", "color": [40, 40, 40, 255]}}
DIRECTIONAL = {"light": {"groupMask": 1, "kind": "directional", "direction": [0., -0.71, -0.71],
                         "color": [80, 80, 80, 255]}}


def point(attenuation, near=5., far=10., group=1):
    return {"light": {"groupMask": group, "kind": "point", "position": [1., 2., 3.], "color": [80, 80, 80, 255],
                      "rangeMin": near, "rangeMax": far, "attenuation": attenuation}}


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
        self.assertEqual(forward_point_lights([AMBIENT, DIRECTIONAL, point(0., 5., 40.)]), [])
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
        with self.assertRaisesRegex(ValueError, "compatible stage light group"):  # a = 0 still takes a slot
            stage_light_source([AMBIENT, DIRECTIONAL, point(0.), point(1.), point(1.)])
        self.assertEqual(stage_point_lights([AMBIENT, point(1., group=2)]), [])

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


class BlendedLitMaterialTests(unittest.TestCase):
    def test_blend_preset_and_lighting_flag_select_the_materials(self):
        states = {"opaque": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6]),
                  "blended": mad_state(2, 0xe1, 0xf6, [128, 0, 127, 6]),
                  "blended_unlit": mad_state(2, 0xf1, 0xe6, [128, 0, 127, 6]),
                  "preset_one": mad_state(2, 0xe1, 0xf6, [128, 1, 127, 6]),
                  "unflagged_preset": mad_state(0, 0xe1, 0xf6, [128, 4, 127, 6]),
                  "default_lit": mad_state(2, 0, 0, [128, 3, 127, 6])}
        self.assertEqual(blended_lit_materials(states, states), {"blended", "default_lit"})
        self.assertEqual(blended_lit_materials(states, {"opaque"}), frozenset())
        with self.assertRaisesRegex(ValueError, "no MAD render state"):
            blended_lit_materials(states, {"missing"})

    def test_st011_has_no_blended_lit_material(self):
        # candle_mt blends (preset 0) but is unlit; the other blended rows are program-less.
        self.assertEqual(blended_lit_materials(ST011, ST011), frozenset())


_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
_NAMES = ["lit_mt", "blend_mt", "plain_mt"]


def stock_stage(lights, no_point_lights=frozenset()):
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
                             lights=lights, specular={}, no_point_lights=no_point_lights)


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
        cls.gated, cls.receipt = stock_stage(lights, {"blend_mt"})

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
        self.assertEqual((self.receipt["sourcePointLights"]["forward"],
                          self.receipt["sourcePointLights"]["zeroExponent"]), (1, 1))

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

    def test_withholding_without_a_forward_point_light_changes_nothing(self):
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


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")


@unittest.skipUnless(_PACS, "Set SIFAC_TEST_STAGE_PAC_DIR to the SIFAC PS4 stage/ folder (and SIFAC_TOOLS_DIR).")
class SourceStageTests(unittest.TestCase):
    """Real stages: which emission materials withhold the point lights (ANALYSIS2 survey, 2026-12-11)."""

    EXPECTED = {"st005": (0, 1, {"Glowwall_mt"}), "st011": (2, 2, set()),
                "st109": (1, 1, {"grass_mt", "grass2_mt"}), "st112": (2, 2, {"promap_saka_ami_mt", "whiteline_mt"})}

    def test_point_lights_and_blended_lit_emission_materials(self):
        from stage_material_blend import emission_material_names
        from webtools.core import sifac_stage_source

        for name, (forward, total, blended) in self.EXPECTED.items():
            with self.subTest(stage=name):
                pac = Path(_PACS) / f"{name}.pac"
                stage = sifac_stage_source.load_native(pac, skinned_draws=True)
                lights = stage["sourceLighting"]["light"]["records"]
                self.assertEqual((len(forward_point_lights(lights)), len(stage_point_lights(lights))), (forward, total))
                emission = emission_material_names(stage["sourceMaterialEmission"])
                states = sifac_stage_source.read_material_render_states(pac)
                self.assertEqual(blended_lit_materials(states, emission), blended)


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
        self.assertEqual(withheld, {"grass_mt", "grass2_mt"})
        self.assertEqual(len(lit) + len(withheld), receipt["emissionMaterials"])
        self.assertEqual(receipt["sourcePointLights"]["withheldMaterials"], ["grass2_mt", "grass_mt"])
        self.assertTrue(any(GATE in code for code in shader["codes"]))


if __name__ == "__main__":
    unittest.main()
