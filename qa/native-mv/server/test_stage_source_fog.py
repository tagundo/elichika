"""Source stage fog on the stage emission shader (ANALYSIS2 2026-12-11 5.1, FOG_RULE)."""

import os
from pathlib import Path
import struct
import unittest

import numpy as np
from UnityPy.helpers import CompressionHelper
import UnityPy
from webtools.core.sifac_stage_emission import decode_mad_render_state

from stage_scene_hierarchy import PROGRAM_LESS_FOGGED, PROGRAM_LESS_UNFOGGED, source_fog_plan, stage_fog_section
from stage_shader_emission import (
    FOG_RULE, _ADD_EMISSION, _MAIN_EXIT, _rewrite_blob, program_fog, source_emission_rgba, stage_fog_source,
    stage_light_source,
)
from test_stage_material_blend import FOG_HEADER_FLAGS, ST011_HEADER_FLAGS, mad_state
from test_stage_source_point_lights import (
    AMBIENT, DIRECTIONAL, FRAGMENT, REFLECTION, _NAMES, _STOCK, _member, _programs, written,
)


# st004's LGT fogData (near 150, far 600, intensity 0.3).
ST004_FOG = {"nearColor": [200, 215, 255, 255], "farColor": [200, 255, 255, 255], "near": 150., "far": 600.,
             "intensity": .30000001192092896}
# The material float of the earlier F & 4 gate: no program or material may declare it.
OLD_GATE = b"_SourceFog"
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

    def test_refusals(self):
        self.assertNotIn(OLD_GATE, stage_fog_source(ST004_FOG))
        with self.assertRaises(TypeError):  # no per-material gate: the source fog has no per-draw input
            stage_fog_source(ST004_FOG, gate=True)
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
        (lit_plain, other_plain), (lit_fog, other_fog) = _programs(plain), _programs(fogged)
        self.assertEqual(other_fog.m_ProgramCode, other_plain.m_ProgramCode)  # no camera distance: unchanged
        self.assertEqual(lit_fog.m_ProgramCode, lit_plain.m_ProgramCode.replace(
            _ADD_EMISSION + _MAIN_EXIT, _ADD_EMISSION + stage_fog_source(ST004_FOG) + _MAIN_EXIT))
        self.assertNotIn(OLD_GATE, lit_fog.m_ProgramCode)


class FogPlanTests(unittest.TestCase):
    def emission(self, program="ll3model-00000000", key="gEmissionByShader"):
        return {"vEmissionRgba": [0., 0., 0., 1.], "vModifierRgba": [1., 1., 1., 1.],
                key: [{"shader": program, "rgba": [0., 0., 0., 1.]}]}

    def test_program_fog(self):
        """FOG_RULE: the pixel programs that read vFogParam into the colour in every variant fog their draw; the
        nofog family never does; anything else is not classified (the plan refuses it)."""
        for program in ("ll3model-00000000", "ll3model-10103100", "fur_simple-10000", "ll3monitor", "sea-1011",
                        "water-00", "water-11"):
            self.assertIs(program_fog(program), True, program)
        self.assertIs(program_fog("ll3model_nofog-000"), False)
        for program in ("ll3model-000", "ll3model_nofog-00", "fur_simple-0", "sea", "water", "spotlight",
                        "projectionmap", "ll3monitor@fragment", "ll3model-0000000", ""):
            self.assertIsNone(program_fog(program), program)

    def test_every_program_draw_fogs_whatever_its_flag(self):
        """An ll3model (or other vFogParam) draw is fogged whether its F & 4 is set (INHERITS under a fog header) or
        clear (CLEARS, or any row under st011's header); a program-less row fogs only with F & 4; ll3model_nofog
        never fogs."""
        for header in (FOG_HEADER_FLAGS, ST011_HEADER_FLAGS):
            with self.subTest(header=hex(header[0])):
                states = {"wall_mt": mad_state(*INHERITS, header=header),
                          "glass_mt": mad_state(*CLEARS, header=header),
                          "flat_mt": mad_state(*INHERITS, programs=0, header=header),
                          "plain_mt": mad_state(*CLEARS, programs=0, header=header),
                          "river_mt": mad_state(*CLEARS, header=header),
                          "fur_mt": mad_state(*INHERITS, header=header),
                          "window_mt": mad_state(*INHERITS, header=header),
                          "unused_mt": mad_state(*INHERITS, header=header)}
                sources = {"wall_mt": self.emission(), "glass_mt": self.emission("ll3model-00003000"),
                           "river_mt": self.emission("water-00"),
                           "fur_mt": self.emission("fur_simple-10000", "madSpecularByShader"),
                           "window_mt": self.emission("ll3model_nofog-000")}
                drawn = ["wall_mt", "glass_mt", "flat_mt", "plain_mt", "river_mt", "fur_mt", "window_mt"]
                plan = source_fog_plan(ST004_FOG, states, {"wall_mt", "glass_mt"}, drawn, sources)
                self.assertIs(plan["section"], ST004_FOG)
                self.assertEqual(plan["materials"], {"wall_mt", "glass_mt"})
                flat = {"flat_mt": PROGRAM_LESS_FOGGED} if header == FOG_HEADER_FLAGS else {}
                self.assertEqual(plan["unrealized"], {
                    **flat, "river_mt": "its program fogs (water-00) and is not on the stage emission shader",
                    "fur_mt": "its program fogs (fur_simple-10000) and is not on the stage emission shader"})
                self.assertEqual(plan["unfogged"], {
                    **({} if flat else {"flat_mt": PROGRAM_LESS_UNFOGGED}), "plain_mt": PROGRAM_LESS_UNFOGGED,
                    "window_mt": "its program never fogs (ll3model_nofog-000)"})
                self.assertEqual(plan["portMaterials"], {})
        self.assertEqual(PROGRAM_LESS_FOGGED, "program-less with F & 4 set: the builtin fsh program fogs it (key bit "
                                              "2, fsh key 0x5); the port's builtin path draws no fog")
        self.assertNotIn("has no fog", PROGRAM_LESS_FOGGED)

    def test_refusals(self):
        states = {name: mad_state(*CLEARS, header=ST011_HEADER_FLAGS) for name in ("wall_mt", "odd_mt", "mixed_mt")}
        states["flat_mt"] = mad_state(*CLEARS, programs=0)
        nofog = self.emission("ll3model_nofog-000", "gEnvironmentByShader")["gEnvironmentByShader"]
        sources = {"wall_mt": self.emission(), "odd_mt": self.emission("spotlight"),
                   "mixed_mt": {**self.emission(), "gEnvironmentByShader": nofog}, "flat_mt": self.emission()}
        self.assertIsNone(source_fog_plan(None, states, {"wall_mt"}, ["wall_mt"]))
        with self.assertRaisesRegex(ValueError, "no MAD render state"):
            source_fog_plan(ST004_FOG, states, {"wall_mt"}, ["missing_mt"])
        for drawn, message in ((["wall_mt", "odd_mt"], "odd_mt is not known: its pixel programs \\(spotlight\\)"),
                               (["wall_mt", "mixed_mt"], "mixed_mt is not known"),
                               (["wall_mt", "flat_mt"], "program-less MAD row of flat_mt has program uniforms"),
                               (["wall_mt"], None)):
            with self.subTest(drawn=drawn):
                if message is None:
                    self.assertEqual(source_fog_plan(ST004_FOG, states, {"wall_mt"}, drawn, sources)["materials"],
                                     {"wall_mt"})
                    continue
                with self.assertRaisesRegex(ValueError, message):
                    source_fog_plan(ST004_FOG, states, {"wall_mt"}, drawn, sources)
        # A material without any program row, or an emission material that would not be fogged, refuses.
        with self.assertRaisesRegex(ValueError, "wall_mt is not known: its pixel programs \\(none\\)"):
            source_fog_plan(ST004_FOG, states, set(), ["wall_mt"], {})
        with self.assertRaisesRegex(ValueError, "emission materials odd_mt are not drawn fogged"):
            source_fog_plan(ST004_FOG, states, {"wall_mt", "odd_mt"}, ["wall_mt"], sources)

    def test_the_port_materials_have_no_mad_row(self):
        """The laser beam, spotlight shaft and cracker carrier the port appends to the hierarchy are not MAD draws:
        they are left unfogged and listed (whether the source fogs those draws is not traced); any other drawn
        material without a MAD row still refuses."""
        from stage_cracker_scene import CRACKER_MATERIAL
        from stage_laser_scene import MATERIAL as LASER
        from stage_shaft_scene import MATERIAL as SHAFT

        states = {"wall_mt": mad_state(*INHERITS, header=FOG_HEADER_FLAGS)}
        plan = source_fog_plan(ST004_FOG, states, {"wall_mt"}, ["wall_mt", LASER, SHAFT, CRACKER_MATERIAL],
                               {"wall_mt": self.emission()})
        self.assertEqual(plan["materials"], {"wall_mt"})
        self.assertEqual((plan["unrealized"], plan["unfogged"]), ({}, {}))
        self.assertEqual(sorted(plan["portMaterials"]), sorted([LASER, SHAFT, CRACKER_MATERIAL]))
        self.assertEqual(plan["portMaterials"][LASER],
                         "the port's laser beam has no MAD row; whether the source fogs that draw is not traced")
        with self.assertRaisesRegex(ValueError, "no MAD render state"):
            source_fog_plan(ST004_FOG, states, {"wall_mt"}, ["wall_mt", LASER, "missing_mt"],
                            {"wall_mt": self.emission()})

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
        cls.plain, cls.plain_receipt = stock_fog_stage(None)
        cls.fogged, cls.receipt = stock_fog_stage(plan({"lit_mt", "blend_mt"}, {"plain_mt": PROGRAM_LESS_FOGGED}))

    def test_every_bound_material_is_fogged_without_a_gate(self):
        materials, shader = written(self.fogged)
        self.assertNotIn(OLD_GATE.decode(), shader["props"])
        self.assertFalse(any(OLD_GATE.decode() in floats for floats in materials.values()))
        fogged = [code for code in shader["codes"] if b"stageFog" in code]
        self.assertTrue(fogged)
        self.assertTrue(all(code.count(stage_fog_source(ST004_FOG)) == 1 for code in fogged))
        self.assertTrue(all(b"stageEye" in code and OLD_GATE not in code for code in fogged))
        self.assertEqual(self.receipt["sourceFog"], {
            "rule": FOG_RULE, **ST004_FOG, "materials": ["blend_mt", "lit_mt"],
            "unrealized": {"plain_mt": PROGRAM_LESS_FOGGED}, "unfogged": {}})

    def test_no_fog_keeps_the_previous_binding(self):
        materials, shader = written(self.plain)
        self.assertFalse(any(b"stageFog" in code for code in shader["codes"]))
        self.assertNotIn("sourceFog", self.plain_receipt)

    def test_the_fog_covers_every_bound_material_and_needs_the_lights(self):
        with self.assertRaisesRegex(ValueError, "needs the source lights"):
            stock_fog_stage(plan({"lit_mt", "blend_mt"}), lights=None)
        for materials in ({"lit_mt"}, set(), {"lit_mt", "blend_mt", "plain_mt"}):
            with self.subTest(materials=sorted(materials)), self.assertRaisesRegex(ValueError, "every stage emission"):
                stock_fog_stage(plan(materials))

    def test_cutout_and_two_sided_copies_keep_the_fog(self):
        from stage_material_blend import emission_cutout_tree, emission_two_sided_tree

        env = UnityPy.load(self.fogged)
        source, = [obj for obj in env.objects if obj.type.name == "Shader"
                   and obj.peek_name() == "Elichika/StageEmission"]
        for build in (emission_cutout_tree, emission_two_sided_tree):
            tree, _ = build(source)
            blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
            self.assertTrue(any(stage_fog_source(ST004_FOG) in program.m_ProgramCode for program in _programs(blob)))


def plan(materials, unrealized=None):
    return {"section": ST004_FOG, "materials": frozenset(materials), "unrealized": unrealized or {}, "unfogged": {}}


_SH_CUSTOM = os.environ.get("SIFAC_TEST_SH_CUSTOM_PAC")


def _archive_variants(data):
    """{(program name, SHG index): {variant key: SHP bytes}} of sh_custom.pac (ModTools sifac_shader_archive)."""
    from webtools.core import sifac_shader_archive

    found = {}
    for name, groups in sifac_shader_archive._groups(data).items():
        for index, (_, _, start, blob) in enumerate(groups):
            variants = found.setdefault((name, index), {})
            for tag, _, _, _, offset, size in sifac_shader_archive._entries(blob, start):
                if tag == "SHP":
                    variants[struct.unpack_from("<I", data, offset)[0]] = data[offset + 8:offset + size]
    return found


@unittest.skipUnless(_SH_CUSTOM, "Set SIFAC_TEST_SH_CUSTOM_PAC (the PS4 shader/ps4/sh_custom.pac).")
class FogFlagProgramTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.variants = _archive_variants(Path(_SH_CUSTOM).read_bytes())

    def test_key_bit_2_changes_no_ll3model_program(self):
        """FOG_RULE: the fog flag F & 4 sets variant key bit 2, but no ll3model pixel variant has bit 2 and every
        ll3model vertex variant with bit 2 is byte-identical to the one without (512 pairs, 16 vertex programs), so the
        flag cannot switch the fog inside a program."""
        import re

        pairs = pixel = 0
        for (name, _), variants in self.variants.items():
            if not name.startswith("ll3model-"):
                continue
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

    def test_key_bit_2_changes_no_other_program(self):
        """The other programs whose vertex mask keeps bit 2 (fur_simple 0xec, ll3monitor 0xc) have byte-identical
        bit-2 pairs too (fur_simple-0 / -1: 8 each, the ll3monitor vertex program: 2); no other program has a bit-2
        variant, so F & 4 selects no sh_custom.pac program."""
        pairs = {}
        for (name, index), variants in self.variants.items():
            if name.startswith("ll3model-"):
                continue
            for key, program in variants.items():
                if key & 4:
                    self.assertEqual(variants.get(key & ~4), program, (name, hex(key)))
                    pairs[name] = pairs.get(name, 0) + 1
        self.assertEqual(pairs, {"fur_simple-0": 8, "fur_simple-1": 8, "ll3monitor": 2})


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_STAGES = ["st%03d" % number for number in (*range(1, 10), *range(11, 20), *range(101, 113))]


@unittest.skipUnless(_SH_CUSTOM and _PACS and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_SH_CUSTOM_PAC, SIFAC_TEST_STAGE_PAC_DIR (the SIFAC PS4 stage/ folder) and "
                     "SIFAC_TOOLS_DIR.")
class StageProgramFogTests(unittest.TestCase):
    def test_every_stage_pixel_program_is_classified(self):
        """Every pixel program a material of the 30 stage MADs binds is classified by program_fog, and agrees with
        the ModTools shader table: vFogParam reaches the colour of every variant (fog feature) exactly when
        program_fog is True, and no pixel mask keeps key bit 2."""
        from webtools.core import sifac_shader_table, sifac_stage_source

        names = set()
        for stage in _STAGES:
            members = sifac_stage_source.read_model_members(Path(_PACS) / f"{stage}.pac")
            names |= sifac_shader_table.stage_inputs(sifac_shader_table.read_mad(members["mad"]))["programs"]
        table = sifac_shader_table.build_table(Path(_SH_CUSTOM).read_bytes(), programs=sorted(names))
        pixel = {}
        for key, program in table["programs"].items():
            if program["stage"] != "fragment":
                continue
            name = key.split("@")[0]
            fog = [("fog" in variant["features"]) for variant in program["variants"]]
            self.assertTrue(fog, key)
            self.assertFalse(int(program["sarcMask"], 16) & 4, key)
            self.assertEqual(set(fog), {program_fog(name)}, key)
            pixel[name] = fog[0]
        self.assertEqual(len(pixel), 34)
        self.assertEqual({name for name, fog in pixel.items() if not fog}, {"ll3model_nofog-000"})
        self.assertEqual({name.split("-")[0] for name in pixel}, {"ll3model", "ll3model_nofog", "fur_simple",
                                                                    "ll3monitor", "sea", "water"})


@unittest.skipUnless(_PACS and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_STAGE_PAC_DIR (the SIFAC PS4 stage/ folder) and SIFAC_TOOLS_DIR.")
class SourceStageFogTests(unittest.TestCase):
    def test_fog_plans_of_the_source_stages(self):
        """Every stage emission material is fogged whatever its MAD fog flag (st004 hoko_sky_mt and the shadows, st011's
        23); the other drawn materials are listed as the source draws them: the ll3monitor, fur and water programs fog,
        ll3model_nofog does not, a program-less row fogs only with F & 4."""
        from webtools.core import sifac_stage_source

        program = "its program fogs ({}) and is not on the stage emission shader"
        expected = {
            "st004": (56, {"monitor_001": program.format("ll3monitor")}, {"mon_dotmask_mt": PROGRAM_LESS_UNFOGGED}),
            "st007": (30, {"monitor_001": program.format("ll3monitor"),
                           "s07_shibafu_mt": program.format("fur_simple-10000")},
                      {"mon_dotmask_mt": PROGRAM_LESS_UNFOGGED}),
            "st011": (23, {}, dict.fromkeys(("candleflare_mt", "godray01_mt", "shadow_mt", "stendgrass_ray_mt"),
                                            PROGRAM_LESS_UNFOGGED)),
            "st018": (58, {"river_bottom": program.format("water-00"), "water2_mt": PROGRAM_LESS_FOGGED,
                           "water_mt": PROGRAM_LESS_FOGGED}, {}),
            "st112": (25, {"monitor": program.format("ll3monitor")},
                      {"build_window": "its program never fogs (ll3model_nofog-000)",
                       **dict.fromkeys(("sky_grad_mt", "sky_mt", "yamagiwa_col_mt"), PROGRAM_LESS_UNFOGGED)}),
        }
        for name, (count, unrealized, unfogged) in expected.items():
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
                self.assertEqual((len(plan["materials"]), plan["materials"]), (count, emission))
                self.assertEqual((plan["unrealized"], plan["unfogged"], plan["portMaterials"]),
                                 (unrealized, unfogged, {}))
                self.assertEqual(len(drawn), count + len(unrealized) + len(unfogged))
                if name == "st004":
                    self.assertEqual({key: section[key] for key in ST004_FOG}, ST004_FOG)
                    self.assertTrue({"hoko_sky_mt", "shadow_left_mt", "shadow_right_mt"} <= plan["materials"])
                    flags = {material: decode_mad_render_state(states[material])["fog"] for material in drawn}
                    self.assertEqual(sorted(m for m in plan["materials"] if not flags[m]),
                                     ["hoko_sky_mt", "shadow_left_mt", "shadow_right_mt"])
                if name == "st011":
                    self.assertEqual((section["near"], section["far"], round(section["intensity"], 6)), (80., 120., .8))
                    self.assertFalse(any(decode_mad_render_state(states[m])["fog"] for m in drawn))


if __name__ == "__main__":
    unittest.main()
