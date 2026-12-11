"""Source stage fog on the stage emission shader (ANALYSIS2 2026-12-11 A2 and 5.1, FOG_RULE)."""

import os
from pathlib import Path
import struct
import unittest

import numpy as np
from UnityPy.helpers import CompressionHelper
import UnityPy

from stage_scene_hierarchy import source_fog_plan, stage_fog_section
from stage_shader_emission import (
    FOG_PROPERTY, FOG_RULE, FOG_UNTRACED, _ADD_EMISSION, _MAIN_EXIT, _rewrite_blob, source_emission_rgba,
    stage_fog_source, stage_light_source,
)
from test_stage_material_blend import FOG_HEADER_FLAGS, ST011_HEADER_FLAGS, mad_state
from test_stage_source_point_lights import (
    AMBIENT, DIRECTIONAL, FRAGMENT, REFLECTION, _NAMES, _STOCK, _member, _programs, written,
)


# st004's LGT fogData (near 150, far 600, intensity 0.3).
ST004_FOG = {"nearColor": [200, 215, 255, 255], "farColor": [200, 255, 255, 255], "near": 150., "far": 600.,
             "intensity": .30000001192092896}
GATE = f"    if ({FOG_PROPERTY} > 0.5) {{".encode("ascii")
DECLARATION = b"uniform \tfloat " + FOG_PROPERTY.encode("ascii") + b";\n"
INHERITS = (2, 0xf4, 0xe2, [128, 3, 127, 6])  # w3 without 0x01: the MAD header decides the fog flag
CLEARS = (2, 0xf5, 0xe2, [128, 3, 127, 6])    # w3 & 1 with w4 & 1 = 0: fog off whatever the header


def _f32(value):
    return np.float32(value)


def source_fog(lit, distance, fog):
    """The ll3model pixel program's fog in f32 (key 0x10 0x81c..0x8b0): t = sat((d - near) * rcp(far - near)),
    f = intensity * t, out = lit + (near + (far - near) f - lit) f."""
    t = min(max((_f32(distance) - _f32(fog["near"])) * (_f32(1) / (_f32(fog["far"]) - _f32(fog["near"]))), 0), 1)
    f = _f32(fog["intensity"]) * _f32(t)
    near = [_f32(c / 255) for c in fog["nearColor"][:3]]
    far = [_f32(c / 255) for c in fog["farColor"][:3]]
    return [_f32(value) + ((n + (g - n) * f) - _f32(value)) * f for value, n, g in zip(lit, near, far)]


def glsl_fog(lit, distance, source):
    """Evaluate the emitted fog lines (two statements on stageFog and SV_Target0.xyz) in f32."""
    lines = source.decode("ascii").strip().splitlines()
    ramp, mix = (line.strip() for line in lines if "stageFog" in line)
    numbers = [float(token) for token in ramp.translate(str.maketrans("(),;", "    ")).split() if token[0].isdigit()]
    near, far, near_again, low, high, intensity = numbers
    assert near == near_again and (low, high) == (0., 1.)
    f = _f32(min(max((_f32(distance) - _f32(near)) / (_f32(far) - _f32(near)), 0), 1)) * _f32(intensity)
    vectors = [[_f32(float(value)) for value in chunk.split(",")]
               for chunk in mix.split("vec3(")[1:] for chunk in [chunk.split(")")[0]]]
    near_rgb, far_rgb = vectors[0], vectors[1]
    return [_f32(value) + ((n + (g - n) * f) - _f32(value)) * f for value, n, g in zip(lit, near_rgb, far_rgb)]


class FogSourceTests(unittest.TestCase):
    def test_formula_matches_the_source_program(self):
        source = stage_fog_source(ST004_FOG)
        self.assertEqual(source.count(b"\n"), 2)
        self.assertIn(b"length(stageEye)", source)
        self.assertIn(b"SV_Target0.xyz +=", source)
        self.assertNotIn(b"SV_Target0.w", source)  # alpha is not fogged
        for distance in (0., 150., 151.25, 375., 599.5, 600., 2000.):
            for lit in ((0., 0., 0.), (1., .5, .25), (.8, .9, 1.)):
                expected = source_fog(lit, distance, ST004_FOG)
                actual = glsl_fog(lit, distance, source)
                for a, b in zip(actual, expected):
                    self.assertAlmostEqual(float(a), float(b), delta=2e-7, msg=(distance, lit))
        # Before near nothing changes; beyond far the colour is lit + (far colour - lit) * intensity.
        self.assertEqual([float(v) for v in glsl_fog((.5, .5, .5), 100., source)], [.5, .5, .5])

    def test_gate_and_refusals(self):
        plain, gated = stage_fog_source(ST004_FOG), stage_fog_source(ST004_FOG, gate=True)
        lines = gated.split(b"\n")
        self.assertEqual(lines[0], GATE)
        self.assertEqual(b"\n".join(line[4:] for line in lines[1:-2]) + b"\n", plain)
        self.assertEqual(lines[-2], b"    }")
        for bad in ({"near": 600.}, {"far": 150.}, {"intensity": 0.}, {"intensity": 1.5}, {"near": float("nan")},
                    {"nearColor": [1, 2, 3]}, {"farColor": [0, 0, 256, 0]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                stage_fog_source({**ST004_FOG, **bad})

    def test_lit_variants_take_the_fog_after_the_emission(self):
        lit, emissive = _member(REFLECTION, FRAGMENT), _member(["_THIRD_TEX_MODE_EMISSIVE"], FRAGMENT)
        blob = struct.pack("<5I", 2, 20, len(lit), 20 + len(lit), len(emissive)) + lit + emissive
        lighting = stage_light_source([AMBIENT, DIRECTIONAL])
        plain, _ = _rewrite_blob(blob, lighting)
        fogged, _ = _rewrite_blob(blob, lighting, False, stage_fog_source(ST004_FOG))
        gated, _ = _rewrite_blob(blob, lighting, False, stage_fog_source(ST004_FOG, gate=True), True)
        (lit_plain, other_plain), (lit_fog, other_fog), (lit_gated, other_gated) = (
            _programs(plain), _programs(fogged), _programs(gated))
        self.assertEqual(other_fog.m_ProgramCode, other_plain.m_ProgramCode)  # no camera distance: unchanged
        self.assertEqual(other_gated.m_ProgramCode, other_plain.m_ProgramCode)
        self.assertEqual(lit_fog.m_ProgramCode, lit_plain.m_ProgramCode.replace(
            _ADD_EMISSION + _MAIN_EXIT, _ADD_EMISSION + stage_fog_source(ST004_FOG) + _MAIN_EXIT))
        self.assertNotIn(DECLARATION, lit_fog.m_ProgramCode)
        self.assertEqual(lit_gated.m_ProgramCode.count(DECLARATION), 1)
        self.assertIn(b"uniform \tfloat _EmissiveIntensity;\n" + DECLARATION, lit_gated.m_ProgramCode)
        self.assertIn(GATE, lit_gated.m_ProgramCode)
        declared = _member(REFLECTION, FRAGMENT.replace(b"_EmissiveIntensity;\n", b"_EmissiveIntensity;\n" + DECLARATION))
        with self.assertRaisesRegex(ValueError, "source fog material float"):
            _rewrite_blob(struct.pack("<3I", 1, 12, len(declared)) + declared, lighting, False,
                          stage_fog_source(ST004_FOG, gate=True), True)


class FogPlanTests(unittest.TestCase):
    def emission(self, program="ll3model-00000000"):
        return {"vEmissionRgba": [0., 0., 0., 1.], "vModifierRgba": [1., 1., 1., 1.],
                "gEmissionByShader": [{"shader": program, "rgba": [0., 0., 0., 1.]}]}

    def test_the_fog_flag_selects_the_materials(self):
        """A2: a row without its own fog bit takes the MAD header default (0x6d/0x7d: on, 0x2d/0x3d: off); a row
        with w3 & 1 decides itself (stage rows only clear it)."""
        states = {"wall_mt": mad_state(*INHERITS, header=FOG_HEADER_FLAGS),
                  "glass_mt": mad_state(*CLEARS, header=FOG_HEADER_FLAGS),
                  "flat_mt": mad_state(*INHERITS, programs=0, header=FOG_HEADER_FLAGS),
                  "river_mt": mad_state(*INHERITS, header=FOG_HEADER_FLAGS),
                  "unused_mt": mad_state(*INHERITS, header=FOG_HEADER_FLAGS)}
        sources = {"wall_mt": self.emission(), "glass_mt": self.emission(), "river_mt": self.emission("water-00")}
        plan = source_fog_plan(ST004_FOG, states, {"wall_mt", "glass_mt"},
                               ["wall_mt", "glass_mt", "flat_mt", "river_mt"], sources)
        self.assertIs(plan["section"], ST004_FOG)
        self.assertEqual(plan["materials"], {"wall_mt"})
        self.assertEqual(plan["unrealized"], {"flat_mt": "program-less: the builtin unlit program has no fog",
                                              "river_mt": "its program is not on the stage emission shader (water-00)"})
        self.assertEqual(plan["portMaterials"], {})
        st011 ={name: mad_state(*INHERITS, header=ST011_HEADER_FLAGS) for name in ("wall_mt", "glass_mt")}
        self.assertIsNone(source_fog_plan(ST004_FOG, st011, set(st011), list(st011)))
        self.assertIsNone(source_fog_plan(None, states, {"wall_mt"}, ["wall_mt"]))
        with self.assertRaisesRegex(ValueError, "no MAD render state"):
            source_fog_plan(ST004_FOG, states, {"wall_mt"}, ["missing_mt"])

    def test_the_port_materials_have_no_mad_row(self):
        """The laser beam, spotlight shaft and cracker carrier the port appends to the hierarchy are not MAD draws:
        they are left unfogged and listed (whether the source fogs those draws is not traced); any other drawn
        material without a MAD row still refuses."""
        from stage_cracker_scene import CRACKER_MATERIAL
        from stage_laser_scene import MATERIAL as LASER
        from stage_shaft_scene import MATERIAL as SHAFT

        states = {"wall_mt": mad_state(*INHERITS, header=FOG_HEADER_FLAGS)}
        plan = source_fog_plan(ST004_FOG, states, {"wall_mt"}, ["wall_mt", LASER, SHAFT, CRACKER_MATERIAL])
        self.assertEqual(plan["materials"], {"wall_mt"})
        self.assertEqual(plan["unrealized"], {})
        self.assertEqual(sorted(plan["portMaterials"]), sorted([LASER, SHAFT, CRACKER_MATERIAL]))
        self.assertEqual(plan["portMaterials"][LASER],
                         "the port's laser beam has no MAD row; whether the source fogs that draw is not traced")
        with self.assertRaisesRegex(ValueError, "no MAD render state"):
            source_fog_plan(ST004_FOG, states, {"wall_mt"}, ["wall_mt", LASER, "missing_mt"])

    def test_stage_fog_section(self):
        def stage(section):
            return {"sourceLighting": {"light": {"sections": {} if section is None else {"fogData": section}}}}

        self.assertIs(stage_fog_section(stage(ST004_FOG)), ST004_FOG)
        self.assertIsNone(stage_fog_section(stage({**ST004_FOG, "intensity": 0.})))
        self.assertIsNone(stage_fog_section(stage({"words": [0] * 4})))  # a section without the 5 fog words
        self.assertIsNone(stage_fog_section(stage(None)))
        self.assertIsNone(stage_fog_section({"sourceLighting": {}}))


def stock_fog_stage(fog, lights=(AMBIENT, DIRECTIONAL)):
    from stage_scene_hierarchy import replace_hierarchy

    folder = Path(_STOCK)
    shader, = [obj for obj in UnityPy.load((folder / "stage-shader.unity3d").read_bytes()).objects
               if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/Stage"]
    quad = {"positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]], "uv0": [[0, 0], [1, 0], [0, 1]]}
    document = {"nodes": [{"name": "Root", "parent": None,
                           "submeshes": [{**quad, "material": i} for i in range(len(_NAMES))]}],
                "materials": [{"name": name, "texture": 0, "color": [1., 1., 1., 1.]} for name in _NAMES]}
    from PIL import Image

    image = Image.new("RGBA", (4, 4), (200, 100, 50, 255))
    return replace_hierarchy((folder / "stage.unity3d").read_bytes(), document, [image], emission_shader=shader,
                             emission_colors={"lit_mt": (0., 0., 0., 1.), "blend_mt": (0., 0., 0., 1.)},
                             lights=None if lights is None else list(lights), specular={}, fog=fog)


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK to a folder with the Android stage.unity3d and "
                             "stage-shader.unity3d templates.")
class StockFogBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        def plan(materials, unrealized=None):
            return {"section": ST004_FOG, "materials": frozenset(materials), "unrealized": unrealized or {}}

        cls.plain, cls.plain_receipt = stock_fog_stage(None)
        cls.all, cls.all_receipt = stock_fog_stage(plan({"lit_mt", "blend_mt"}, {"plain_mt": "program-less"}))
        cls.gated, cls.receipt = stock_fog_stage(plan({"lit_mt"}))

    def test_every_bound_material_fogged_needs_no_gate(self):
        materials, shader = written(self.all)
        self.assertNotIn(FOG_PROPERTY, shader["props"])
        self.assertFalse(any(FOG_PROPERTY in floats for floats in materials.values()))
        fogged = [code for code in shader["codes"] if b"stageFog" in code]
        self.assertTrue(fogged)
        self.assertTrue(all(code.count(stage_fog_source(ST004_FOG)) == 1 for code in fogged))
        self.assertTrue(all(b"stageEye" in code for code in fogged))
        self.assertEqual(self.all_receipt["sourceFog"], {
            "rule": FOG_RULE, **ST004_FOG, "materials": ["blend_mt", "lit_mt"], "unrealized": {"plain_mt": "program-less"},
            "unfoggedEmissionMaterials": 0, "untraced": FOG_UNTRACED})

    def test_some_bound_materials_fogged_gate_the_fog(self):
        materials, shader = written(self.gated)
        self.assertEqual(materials["lit_mt"][FOG_PROPERTY], 1.)
        self.assertEqual(materials["blend_mt"][FOG_PROPERTY], 0.)
        self.assertNotIn(FOG_PROPERTY, materials["plain_mt"])  # not on the emission shader
        prop = shader["props"][FOG_PROPERTY]
        self.assertEqual((prop["m_Type"], prop["m_DefValue[0]"]), (2, 0.))
        fogged = [code for code in shader["codes"] if b"stageFog" in code]
        self.assertTrue(fogged and all(code.count(DECLARATION) == 1 and GATE in code for code in fogged))
        self.assertEqual((self.receipt["sourceFog"]["materials"], self.receipt["sourceFog"]["property"],
                          self.receipt["sourceFog"]["unfoggedEmissionMaterials"]), (["lit_mt"], FOG_PROPERTY, 1))

    def test_no_fog_keeps_the_previous_binding(self):
        materials, shader = written(self.plain)
        self.assertFalse(any(b"stageFog" in code for code in shader["codes"]))
        self.assertNotIn("sourceFog", self.plain_receipt)
        self.assertEqual(stock_fog_stage({"section": ST004_FOG, "materials": frozenset(), "unrealized": {}})[0],
                         self.plain)

    def test_fog_needs_the_source_lights_and_bound_materials(self):
        with self.assertRaisesRegex(ValueError, "needs the source lights"):
            stock_fog_stage({"section": ST004_FOG, "materials": frozenset({"lit_mt"}), "unrealized": {}}, lights=None)
        with self.assertRaisesRegex(ValueError, "Only a material bound"):
            stock_fog_stage({"section": ST004_FOG, "materials": frozenset({"plain_mt"}), "unrealized": {}})

    def test_cutout_and_two_sided_copies_keep_the_gate(self):
        from stage_material_blend import emission_cutout_tree, emission_two_sided_tree

        env = UnityPy.load(self.gated)
        source, = [obj for obj in env.objects if obj.type.name == "Shader"
                   and obj.peek_name() == "Elichika/StageEmission"]
        for build in (emission_cutout_tree, emission_two_sided_tree):
            tree, _ = build(source)
            blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
            self.assertTrue(any(GATE in program.m_ProgramCode for program in _programs(blob)))
            self.assertIn(FOG_PROPERTY, [prop["m_Name"] for prop in tree["m_ParsedForm"]["m_PropInfo"]["m_Props"]])


_SH_CUSTOM = os.environ.get("SIFAC_TEST_SH_CUSTOM_PAC")


@unittest.skipUnless(_SH_CUSTOM, "Set SIFAC_TEST_SH_CUSTOM_PAC (the PS4 shader/ps4/sh_custom.pac).")
class FogFlagProgramTests(unittest.TestCase):
    def test_key_bit_2_changes_no_ll3model_program(self):
        """FOG_UNTRACED: the fog flag F & 4 sets variant key bit 2, but no ll3model pixel variant has bit 2 and every
        ll3model vertex variant with bit 2 is byte-identical to the one without (512 pairs, 16 vertex programs), so the
        flag cannot switch the fog inside a program."""
        import re
        from webtools.core import sifac_shader_archive

        data = Path(_SH_CUSTOM).read_bytes()
        groups = sifac_shader_archive._groups(data)
        pairs = pixel = 0
        for name, found in groups.items():
            if not name.startswith("ll3model-"):
                continue
            (_, _, start, blob), = found
            variants = {}
            for tag, _, _, _, offset, size in sifac_shader_archive._entries(blob, start):
                if tag == "SHP":
                    variants[struct.unpack_from("<I", data, offset)[0]] = data[offset + 8:offset + size]
            if re.fullmatch(r"ll3model-\d{8}", name):
                pixel += 1
                self.assertFalse(any(key & 4 for key in variants), name)
                continue
            self.assertRegex(name, r"ll3model-\d{3}\Z")
            for key, program in variants.items():
                if not key & 4:
                    self.assertEqual(variants[key | 4], program, (name, hex(key)))
                    pairs += 1
        self.assertEqual((pixel, pairs), (768, 512))


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")


@unittest.skipUnless(_PACS and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_STAGE_PAC_DIR (the SIFAC PS4 stage/ folder) and SIFAC_TOOLS_DIR.")
class SourceStageFogTests(unittest.TestCase):
    def test_fog_plans_of_the_source_stages(self):
        """st004: all 53 fog rows are drawn emission materials (fog 150..600, intensity 0.3); st018: 15 of its 18
        fog rows are, river_bottom (water-00) and the two program-less water rows are not; st011 fogs no row."""
        from webtools.core import sifac_stage_source

        expected = {"st004": (53, {}), "st011": None,
                    "st018": (15, {"river_bottom": "its program is not on the stage emission shader (water-00)",
                                   "water2_mt": "program-less: the builtin unlit program has no fog",
                                   "water_mt": "program-less: the builtin unlit program has no fog"})}
        for name, want in expected.items():
            with self.subTest(stage=name):
                pac = Path(_PACS) / f"{name}.pac"
                stage = sifac_stage_source.load_native(pac, skinned_draws=True)
                states = sifac_stage_source.read_material_render_states(pac)
                drawn = [row["name"] for row in stage["hierarchy"]["materials"]]
                emission = {material for material in drawn
                            if source_emission_rgba(material, stage["sourceMaterialEmission"].get(material))}
                section = stage_fog_section(stage)
                self.assertIsNotNone(section)
                plan = source_fog_plan(section, states, emission, drawn, stage["sourceMaterialEmission"])
                if want is None:
                    self.assertIsNone(plan)
                    continue
                self.assertEqual((len(plan["materials"]), plan["unrealized"]), want)
                if name == "st004":
                    self.assertEqual({key: section[key] for key in ST004_FOG}, ST004_FOG)


if __name__ == "__main__":
    unittest.main()
