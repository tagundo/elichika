"""Source materials take their decoded SIFAC render state only when asked (adapter A6 v2)."""

from contextlib import ExitStack
import ctypes as ct
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import random
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image
import UnityPy
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

import sifac_0540_stage
from sifac_0540_stage import prepare_stage
from stage_material_blend import (BUILTIN, BUILTIN_CUTOUT, CULL_NOTE, EMISSION_CUTOUT, SCHEMA, alpha_test_level,
                                  bind_source_render_states, plan_source_render_states, source_queue, unity_blend_state)
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


# The MAD header flag block (mask, value) of st011 MAD be06346c (PlanTests.test_source_fog_rows reads it from
# st011.pac). Mask bit 0x40 is clear, so the model fog default stays off (0x1a) and every row decodes as before
# ModTools 130f3f5.
ST011_HEADER_FLAGS = (0x2d, 0x3d)
# st004, st005, st018, st102, st103, st104, st107 and st112: mask and value carry 0x40, so the F & 4 default is on
# (st007's block (0x44, 0x54) carries it too).
FOG_HEADER_FLAGS = (0x6d, 0x7d)


def mad_state(w2, w3, w4, w7, programs=2, group=0, header=ST011_HEADER_FLAGS):
    """A read_material_render_states row (MAD words as stored, with the model-wide MAD header flag block)."""
    return {"index": 0, "flags": w2, "renderBits": w3, "renderValues": w4, "descriptor": list(w7),
            "priority": w7[0], "blendPreset": w7[1], "programs": programs, "group": group,
            "headerFlagMask": header[0], "headerFlagValue": header[1]}


# st011 MAD be06346c words as stored (D1 decisions/mat_state.json): w2, w3, w4, w7, shader count, group byte.
ST011_ROWS = {
    'akanuno_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'candle_mt': (0x2, 0xf1, 0xe6, [128, 0, 127, 6], 2, 0),
    'candleflare_mt': (0x3, 0xf5, 0xe2, [128, 2, 127, 6], 0, 2),
    'dairiseki_mt': (0x20, 0xe1, 0xf6, [136, 1, 127, 6], 2, 0),
    'door_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'flag_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'godray01_mt': (0x3, 0xf5, 0xe2, [128, 2, 127, 6], 0, 2),
    'gold_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'hashira_mt': (0x20, 0xe1, 0xf6, [135, 1, 127, 6], 2, 0),
    'kabe_mt': (0x20, 0xe1, 0xf6, [136, 1, 127, 6], 2, 0),
    'kabedark_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'kabelight_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'kaidan_mark_mt': (0x1, 0xe9, 0xfe, [128, 1, 127, 6], 2, 0),
    'kaidan_mt': (0x20, 0xe1, 0xf6, [132, 1, 127, 6], 2, 0),
    'saku_A_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'saku_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'sakudark_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'shadow_mt': (0x1, 0xf9, 0xee, [128, 1, 127, 6], 0, 0),
    'sky_mt': (0x0, 0xf1, 0xe6, [128, 1, 127, 6], 2, 0),
    'sofaset': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'stendgrass_ray_mt': (0x3, 0xf5, 0xe2, [128, 2, 127, 6], 0, 2),
    'stndgrass_mt': (0x1, 0xe9, 0xfe, [128, 1, 127, 6], 2, 0),
    'syanderia_mt': (0x0, 0xe1, 0xf6, [128, 1, 127, 6], 2, 0),
    'yuka_center_ao': (0x20, 0xa1, 0xb6, [132, 1, 127, 6], 2, 0),
    'yuka_line_mt': (0x0, 0xa1, 0xb6, [128, 1, 127, 6], 2, 0),
    'yuka_mark_mt': (0x1, 0xa9, 0xbe, [128, 1, 127, 6], 2, 0),
    'yuka_side_aka': (0x20, 0xa1, 0xb6, [134, 1, 127, 6], 2, 0),
}
ST011 = {name: mad_state(*row) for name, row in ST011_ROWS.items()}
# DECISIONS 1.3 / section 5 (mat_state.json): (preset, ZTest on, ZWrite on, alpha test, unlit, queue);
# list-2 materials are queue 3000.
ST011_EXPECTED = {
    'akanuno_mt': (1, True, True, 0, False, 2000),
    'candle_mt': (0, True, True, 0, True, 2000),
    'candleflare_mt': (2, True, False, 0, True, 3000),
    'dairiseki_mt': (1, True, True, 0, False, 2008),
    'door_mt': (1, True, True, 0, False, 2000),
    'flag_mt': (1, True, True, 0, False, 2000),
    'godray01_mt': (2, True, False, 0, True, 3000),
    'gold_mt': (1, True, True, 0, False, 2000),
    'hashira_mt': (1, True, True, 0, False, 2007),
    'kabe_mt': (1, True, True, 0, False, 2008),
    'kabedark_mt': (1, True, True, 0, False, 2000),
    'kabelight_mt': (1, True, True, 0, False, 2000),
    'kaidan_mark_mt': (1, True, True, 1, False, 2000),
    'kaidan_mt': (1, True, True, 0, False, 2004),
    'saku_A_mt': (1, True, True, 0, False, 2000),
    'saku_mt': (1, True, True, 0, False, 2000),
    'sakudark_mt': (1, True, True, 0, False, 2000),
    'shadow_mt': (1, True, True, 1, True, 2000),
    'sky_mt': (1, True, True, 0, True, 2000),
    'sofaset': (1, True, True, 0, False, 2000),
    'stendgrass_ray_mt': (2, True, False, 0, True, 3000),
    'stndgrass_mt': (1, True, True, 1, False, 2000),
    'syanderia_mt': (1, True, True, 0, False, 2000),
    'yuka_center_ao': (1, True, True, 0, False, 2004),
    'yuka_line_mt': (1, True, True, 0, False, 2000),
    'yuka_mark_mt': (1, True, True, 1, False, 2000),
    'yuka_side_aka': (1, True, True, 0, False, 2006),
}
PROGRAM_LESS = {"candleflare_mt", "godray01_mt", "shadow_mt", "stendgrass_ray_mt"}


def png(alpha=255, size=(4, 4)):
    stream = BytesIO()
    Image.new("RGBA", size, (200, 100, 50, alpha)).save(stream, format="PNG")
    return stream.getvalue()


def stage_of(states, *, alpha=255, emission=None):
    """A source stage dict with one textured material row per MAD row; programmed rows use an ll3model program."""
    names = sorted(states)
    emission = {name for name in names if states[name]["programs"]} if emission is None else emission
    sources = {name: {"vEmissionRgba": [0., .25, .5, 1.], "vModifierRgba": [1., 1., 1., 1.],
                      "gEmissionByShader": [{"shader": "ll3model-1", "rgba": [0., 0., 0., 0.]}] if name in emission else []}
               for name in names}
    draw = {"material": 0, "positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]],
            "uv0": [[0, 0], [1, 0], [0, 1]]}
    return {"hierarchy": {"nodes": [{"name": "Root", "parent": None, "submeshes": [draw]}],
                          "materials": [{"name": name, "texture": 0, "color": [1., 1., 1., 1.]}
                                                     for name in names]},
            "textures": [png(alpha)], "sourceMaterialEmission": sources}


def summary(row):
    return (row["blendPreset"], row["depthTest"], row["depthWrite"], int(row["alphaTest"]["enabled"]), not row["lit"],
            row["queue"])


class PlanTests(unittest.TestCase):
    def test_st011_state_equals_the_decisions_table(self):
        plan = plan_source_render_states(ST011, stage_of(ST011))
        self.assertEqual({name: summary(row) for name, row in plan["materials"].items()}, ST011_EXPECTED)
        self.assertEqual((plan["schema"], plan["cull"]), (SCHEMA, CULL_NOTE))
        self.assertTrue(all(row["alphaTest"]["compare"] == 6 and row["alphaTest"]["reference"] == 127
                            and row["alphaToMask"] == row["alphaTest"]["enabled"] and not row["fog"]
                            for row in plan["materials"].values()))

    def test_st011_realizations(self):
        plan = plan_source_render_states(ST011, stage_of(ST011))
        kinds = {}
        for name, row in plan["materials"].items():
            kinds.setdefault(row["realization"], []).append(name)
        self.assertEqual(kinds.pop("builtinUnlit"), ["candleflare_mt", "godray01_mt", "stendgrass_ray_mt"])
        self.assertEqual(kinds.pop("builtinUnlitCutout"), ["shadow_mt"])
        self.assertEqual(kinds.pop("emissionCutout"), ["kaidan_mark_mt", "stndgrass_mt", "yuka_mark_mt"])
        self.assertEqual(len(kinds.pop("emission")), 20)
        self.assertEqual(kinds, {})
        rows = plan["materials"]
        self.assertEqual(rows["godray01_mt"]["blend"], {"enabled": True, "colour": ["add", "srcAlpha", "one"],
                                                        "alpha": ["add", "oneMinusDstAlpha", "one"]})
        self.assertEqual(unity_blend_state(rows["godray01_mt"]["blend"]),
                         {"_SrcBlend": 5., "_DstBlend": 1., "_SrcBlendAlpha": 8., "_DstBlendAlpha": 1., "_BlendOp": 0.,
                          "_BlendOpAlpha": 0.})
        self.assertFalse(rows["shadow_mt"]["blend"]["enabled"])
        self.assertTrue(rows["shadow_mt"]["alphaToMask"])
        self.assertEqual([note[:20] for note in rows["sky_mt"]["notes"]], ["unlit render flag (F"])
        self.assertEqual(len(rows["candle_mt"]["notes"]), 2)
        self.assertIn("realized (equivalent)", rows["candle_mt"]["notes"][1])
        self.assertEqual(rows["candle_mt"]["alphaFacts"], {"textureAlphaMin": 255, "modifierAlpha": 1., "animatedAlpha": False})
        self.assertTrue(all(not row["reasons"] for row in rows.values()))

    def test_queue_table_of_section_5(self):
        self.assertEqual({name: source_queue(state) for name, state in ST011.items() if source_queue(state) != 2000},
                         {"candleflare_mt": 3000, "godray01_mt": 3000, "stendgrass_ray_mt": 3000, "yuka_center_ao": 2004,
                          "kaidan_mt": 2004, "yuka_side_aka": 2006, "hashira_mt": 2007, "dairiseki_mt": 2008,
                          "kabe_mt": 2008})
        # The priority byte only counts with w2 & 0x20; list 3 is not decoded.
        self.assertEqual(source_queue(mad_state(0, 0xe1, 0xf6, [140, 1, 127, 6])), 2000)
        self.assertEqual(source_queue(mad_state(0x20, 0xe1, 0xf6, [120, 1, 127, 6])), 1992)
        self.assertIsNone(source_queue(mad_state(1, 0xf5, 0xe2, [128, 2, 127, 6], 0, 3)))

    @unittest.skipUnless(os.environ.get("ELICHIKA_TEST_ST011_MAT_STATE"),
                         "Set ELICHIKA_TEST_ST011_MAT_STATE to the D1 decisions/mat_state.json.")
    def test_st011_plan_equals_mat_state_json(self):
        rows = json.loads(Path(os.environ["ELICHIKA_TEST_ST011_MAT_STATE"]).read_text())
        states = {row["name"]: mad_state(int(row["w2"], 16), int(row["w3"], 16), int(row["w4"], 16), row["w7"],
                                         row["shader_count"], row["list"] if row["list"] in (2, 3) else 0) for row in rows}
        pacs = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
        if pacs:  # The words as the real reader returns them from st011.pac.
            read = sifac_stage_source.read_material_render_states(Path(pacs) / "st011.pac")
            keys = ("flags", "renderBits", "renderValues", "descriptor", "programs", "headerFlagMask", "headerFlagValue")
            self.assertEqual({name: {key: state[key] for key in keys} for name, state in read.items()},
                             {name: {key: state[key] for key in keys} for name, state in states.items()})
            states = read
        plan = plan_source_render_states(states, stage_of(states))["materials"]
        self.assertEqual({row["name"]: (row["preset"], row["ztest"], row["zwrite"], row["atest"], not row["lit"],
                                        3000 if row["list"] == 2 else row["queue_formula"]) for row in rows},
                         {name: summary(row) for name, row in plan.items()})
        self.assertEqual({row["name"] for row in rows if row["program_less"]}, PROGRAM_LESS)
        self.assertEqual({row["name"]: (row["atest_cmp"], row["atest_ref"], row["list"]) for row in rows},
                         {name: (row["alphaTest"]["compare"], row["alphaTest"]["reference"], row["list"])
                          for name, row in plan.items()})

    def test_generic_rows(self):
        states = {"revsub_mt": mad_state(2, 0xf5, 0xe2, [128, 3, 127, 6], 0),
                  "lit_ray_mt": mad_state(2, 0xf5, 0xf2, [128, 2, 127, 6], 0),
                  "fog_ray_mt": mad_state(2, 0xf5, 0xe3, [128, 2, 127, 6], 0),
                  "list3_mt": mad_state(3, 0xf5, 0xe2, [128, 2, 127, 6], 0, 3),
                  "table_mt": mad_state(2, 0xf5, 0xe2, [128, 14, 127, 6], 0),
                  "bits_mt": mad_state(0x402, 0xf5, 0xe2, [128, 2, 127, 6], 0),
                  "less_mt": mad_state(0x4, 0xf9, 0xee, [128, 1, 200, 4], 0),
                  "external_mt": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6]),
                  "external_cut_mt": mad_state(1, 0xe9, 0xfe, [128, 1, 127, 6]),
                  "glass_mt": mad_state(2, 0xe1, 0xf6, [128, 0, 127, 6]),
                  "add_mt": mad_state(2, 0xe1, 0xf6, [128, 7, 127, 6]),
                  "nowrite_mt": mad_state(0, 0xe5, 0xf2, [128, 1, 127, 6]),
                  "gone_mt": mad_state(2, 0xf5, 0xe2, [128, 2, 127, 6], 0)}
        stage = stage_of({name: state for name, state in states.items() if name != "gone_mt"}, alpha=254,
                         emission={"glass_mt", "add_mt", "nowrite_mt"})
        rows = plan_source_render_states(states, stage)["materials"]
        self.assertEqual({name: row["realization"] for name, row in rows.items()},
                         {"revsub_mt": "builtinUnlit", "lit_ray_mt": "unresolved", "fog_ray_mt": "unresolved",
                          "list3_mt": "unresolved", "table_mt": "unresolved", "bits_mt": "unresolved",
                          "less_mt": "builtinUnlitCutout", "external_mt": "emission", "external_cut_mt": "unresolved",
                          "glass_mt": "unresolved", "add_mt": "unresolved", "nowrite_mt": "unresolved",
                          "gone_mt": "absent"})
        self.assertEqual(unity_blend_state(rows["revsub_mt"]["blend"])["_BlendOp"], 2.)
        self.assertEqual(rows["less_mt"]["alphaTest"], {"enabled": True, "compare": 4, "reference": 200})
        self.assertEqual(rows["glass_mt"]["alphaFacts"]["textureAlphaMin"], 254)
        self.assertEqual(rows["external_mt"]["notes"], ["not on the stage emission shader; its binding is unchanged"])
        for name in ("lit_ray_mt", "fog_ray_mt", "list3_mt", "table_mt", "bits_mt", "external_cut_mt", "glass_mt",
                     "add_mt", "nowrite_mt"):
            self.assertTrue(rows[name]["reasons"], name)
        # Animated alpha (code 6) also keeps a preset-0 programmed material unresolved.
        stage = stage_of({"glass_mt": states["glass_mt"]}, emission={"glass_mt"})
        self.assertEqual(plan_source_render_states({"glass_mt": states["glass_mt"]}, stage)["materials"]["glass_mt"]
                         ["realization"], "emission")
        animated = [{"material": "glass_mt", "property": "_TintColor.a", "keys": []}]
        self.assertEqual(plan_source_render_states({"glass_mt": states["glass_mt"]}, stage, animated)["materials"]
                         ["glass_mt"]["realization"], "unresolved")

    def test_mad_header_fog_default(self):
        """ModTools 130f3f5 (ANALYSIS2 A2): a row without its own fog bit (w3 & 1) keeps the model default, which the
        MAD header flag block sets (mask & 0x40 -> fog = value & 0x40). The builtin unlit program does not emulate fog,
        so a program-less row that is fogged that way is unresolved; a row that clears fog itself is not."""
        inherits = (2, 0xf4, 0xe2, [128, 3, 127, 6], 0)   # w3 without 0x01: the header decides
        clears = (2, 0xf5, 0xe2, [128, 3, 127, 6], 0)     # w3 & 1, w4 & 1 = 0: fog off whatever the header
        for header, expected in ((ST011_HEADER_FLAGS, "builtinUnlit"), (FOG_HEADER_FLAGS, "unresolved")):
            states = {"inherits_mt": mad_state(*inherits, header=header), "clears_mt": mad_state(*clears, header=header)}
            rows = plan_source_render_states(states, stage_of(states))["materials"]
            self.assertEqual((rows["inherits_mt"]["fog"], rows["inherits_mt"]["realization"]),
                             (header == FOG_HEADER_FLAGS, expected), hex(header[0]))
            self.assertEqual((rows["clears_mt"]["fog"], rows["clears_mt"]["realization"]), (False, "builtinUnlit"))
            if expected == "unresolved":
                self.assertEqual(rows["inherits_mt"]["reasons"], ["fog (F & 4) is not emulated by the builtin program"])
        # A state without the header block has no known fog default and is refused by the decoder.
        bare = {key: value for key, value in mad_state(*inherits).items() if not key.startswith("header")}
        with self.assertRaisesRegex(ValueError, "header flag block"):
            plan_source_render_states({"bare_mt": bare}, stage_of({"bare_mt": bare}))

    @unittest.skipUnless(os.environ.get("SIFAC_TEST_STAGE_PAC_DIR"), "Set SIFAC_TEST_STAGE_PAC_DIR and SIFAC_TOOLS_DIR.")
    def test_source_fog_rows(self):
        """The 169 rows on 9 stages that the MAD header fogs by default (ANALYSIS2 1.2 / A2), and st011's header."""
        expected = {"st004": 53, "st005": 11, "st007": 23, "st011": 0, "st018": 18, "st102": 4, "st103": 3,
                    "st104": 4, "st107": 35, "st112": 18}
        found, headers = {}, {}
        for stage in expected:
            states = sifac_stage_source.read_material_render_states(Path(os.environ["SIFAC_TEST_STAGE_PAC_DIR"])
                                                                    / f"{stage}.pac")
            found[stage] = sum(sifac_stage_emission.decode_mad_render_state(state)["fog"] for state in states.values())
            headers[stage] = {(state["headerFlagMask"], state["headerFlagValue"]) for state in states.values()}
        self.assertEqual(found, expected)
        self.assertEqual(sum(found.values()), 169)
        self.assertEqual(headers["st011"], {ST011_HEADER_FLAGS})
        self.assertEqual(headers["st004"], {FOG_HEADER_FLAGS})

    def test_program_less_alpha_test_coverage(self):
        # The tested level of a texel byte b is b itself (floor(b / 255 * 255.5) in float32).
        self.assertEqual([alpha_test_level(b) for b in range(256)], list(range(256)))

        def plan_row(state, alpha, name="cut_mt", **stage):
            return plan_source_render_states({name: state}, stage_of({name: state}, alpha=alpha, **stage))["materials"][name]

        # shadow_mt's words (w2 1: default compare 6 '>' / ref 127): a texture alpha of at most 127 keeps nothing for
        # any colour; the exact source clip is still what the material realizes.
        for alpha, discards in ((98, True), (127, True), (128, False), (255, False)):
            row = plan_row(ST011["shadow_mt"], alpha, "shadow_mt")
            self.assertEqual((row["realization"], row["alphaTest"], row["reasons"]),
                             ("builtinUnlitCutout", {"enabled": True, "compare": 6, "reference": 127}, []))
            self.assertEqual(row["alphaTestCoverage"], {"textureAlphaMax": alpha, "levelBound": alpha,
                                                        "discardsEveryFragment": discards}, alpha)
            self.assertEqual([note[:27] for note in row["notes"]], ["discarded as in source: the"] if discards else [])
        self.assertIn("> 127 with C.a <= 1, so the tested level is at most 98 (texture alpha max 98/255)",
                      plan_row(ST011["shadow_mt"], 98)["notes"][0])
        # Generic compare codes (w2 & 0x0c: compare / reference from w7 bytes 3 / 2): no level 0..bound may pass.
        cases = [(7, 98, 98, False), (7, 99, 98, True), (0, 127, 255, True), (1, 255, 0, False), (4, 0, 255, True),
                 (4, 1, 0, False), (2, 99, 98, True), (2, 98, 98, False), (3, 0, 0, True), (3, 0, 1, False),
                 (5, 0, 255, False), (6, 0, 0, True), (6, 0, 1, False)]
        for compare, reference, alpha, discards in cases:
            row = plan_row(mad_state(0x4, 0xf9, 0xee, [128, 1, reference, compare], 0), alpha)
            self.assertEqual((row["realization"], row["alphaTestCoverage"]["discardsEveryFragment"], len(row["notes"])),
                             ("builtinUnlitCutout", discards, int(discards)), (compare, reference, alpha))
        self.assertIsNone(plan_row(mad_state(0x4, 0xf9, 0xee, [128, 1, 127, 9], 0), 98)["alphaTestCoverage"])
        # Only program-less alpha-tested rows get a claim: the programmed cutout (yuka_mark_mt's words) and the cards
        # (no alpha test) have none, whatever their texture alpha.
        self.assertNotIn("alphaTestCoverage", plan_row(ST011["yuka_mark_mt"], 98))
        self.assertNotIn("alphaTestCoverage", plan_row(ST011["godray01_mt"], 0))

    def test_unity_state_of_every_preset(self):
        expected = {0: (5, 10, 8, 1, 0, 0), 1: (1, 0, 1, 0, 0, 0), 2: (5, 1, 8, 1, 0, 0), 3: (5, 1, 8, 1, 2, 0),
                    4: (2, 0, 8, 1, 0, 0), 5: (1, 5, 8, 1, 0, 0), 6: (1, 5, 8, 1, 2, 0), 7: (1, 1, 8, 1, 0, 0),
                    8: (1, 1, 8, 1, 2, 0), 9: (5, 10, 8, 1, 0, 0), 10: (1, 1, 1, 1, 0, 0), 11: (4, 1, 8, 1, 0, 0),
                    12: (1, 10, 8, 1, 0, 0), 13: (1, 0, 8, 1, 0, 0)}
        for preset, values in expected.items():
            blend = sifac_stage_emission.decode_mad_render_state(mad_state(2, 0, 0, [128, preset, 127, 6]))["blend"]
            self.assertEqual(tuple(unity_blend_state(blend).values()), tuple(map(float, values)), preset)

    def test_nothing_to_bind_returns_the_input_object(self):
        raw = b"not loaded"
        plan = plan_source_render_states({"mon_001_mt": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6])},
                                         stage_of({"mon_001_mt": mad_state(0, 0xe1, 0xf6, [128, 1, 127, 6])}))
        result, receipt = bind_source_render_states(raw, plan, {}, None)
        self.assertIs(result, raw)
        self.assertEqual(receipt, {key: plan[key] for key in ("schema", "rule", "cull", "materials")})


_ST011_INPUTS = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")


@unittest.skipUnless(_ST011_INPUTS, "Set ELICHIKA_TEST_ST011_INPUTS to a folder with st011.pac (and SIFAC_TOOLS_DIR).")
class St011AlphaTestCoverageTest(unittest.TestCase):
    """Real source (R18 D1b): shadow_mt keeps its exact clip, which discards every fragment, as the source does."""

    def test_shadow_is_discarded_as_in_source(self):
        from collections import Counter

        pac = Path(_ST011_INPUTS) / "st011.pac"
        owner = sifac_native_stage._owner

        def heaviest(mesh, joints):  # A1 is a separate adapter; textures and material rows do not depend on the owner
            try:
                return owner(mesh, joints)
            except ValueError:
                totals = Counter()
                for influences in mesh.skin:
                    for joint, weight in influences:
                        totals[joint] += weight
                return max(totals, key=totals.get)

        with patch.object(sifac_native_stage, "_owner", heaviest):
            stage = sifac_stage_source.load_native(pac)
        states = sifac_stage_source.read_material_render_states(pac, expected_sha256=stage["sha256"])
        rows = plan_source_render_states(states, stage)["materials"]
        shadow = rows["shadow_mt"]
        self.assertEqual((shadow["realization"], shadow["alphaTest"], shadow["queue"], shadow["reasons"]),
                         ("builtinUnlitCutout", {"enabled": True, "compare": 6, "reference": 127}, 2000, []))
        # shadowmask: BC7 alpha at most 98/255 (D1b), so no level 0..98 passes '> 127'.
        self.assertEqual(shadow["alphaTestCoverage"], {"textureAlphaMax": 98, "levelBound": 98,
                                                       "discardsEveryFragment": True})
        self.assertEqual([note[:27] for note in shadow["notes"]], ["discarded as in source: the"])
        # It is the only program-less cutout; the other cutouts are programmed and carry no claim.
        self.assertEqual({name for name, row in rows.items() if "alphaTestCoverage" in row}, {"shadow_mt"})
        self.assertEqual(sorted(name for name, row in rows.items() if row["alphaTest"]["enabled"]),
                         ["kaidan_mark_mt", "shadow_mt", "stndgrass_mt", "yuka_mark_mt"])
        self.assertFalse(any(note.startswith("discarded") for name, row in rows.items() if name != "shadow_mt"
                             for note in row["notes"]))


def brightness_timeline(events, mark=1):
    """A stage BTLB of one kind 7 track of op 60 events (frame, value), u32 payload as in the songs; mark 0 leaves
    every event unreferenced (never played)."""
    commands = b"".join(struct.pack("<IIHHIi", frame, 6, 60, 4, 0, value) for frame, value in events)
    references = b"".join(struct.pack("<2I", mark, index * 20) for index in range(len(events)))
    return (struct.pack("<4s5I", b"BTL\0", 1, len(events), len(events), 0, 0) +
            struct.pack("<4I", 7, 1, len(events), 0) + references + commands)


class PrepareStageOptionTests(unittest.TestCase):
    """prepare_stage reads render states and binds only with the option (stand-ins for decoders and writer)."""

    @staticmethod
    def stand_in(data, **kwargs):
        plan = kwargs["plan"]
        return data + b"+blend", {**{key: plan[key] for key in ("schema", "rule", "cull", "materials")},
                                  "shaders": {"s": {"pathId": len(data), "programs": 1}}}

    def run_prepare(self, standalone=False, binder=None, states=None, timeline=None, **options):
        calls = {}
        states = {"godray01_mt": ST011["godray01_mt"]} if states is None else states
        stage = {"sha256": "0" * 64, **stage_of(states), "sourceCues": [], "motionTakes": [], "materialTakes": []}
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "common/laserbeam1.btx", "stage.btlb", "stock.unity3d"):
                (root / name).write_bytes(name.encode())
            if timeline is not None:  # a real BTLB: the op 60 gate runs on it
                (root / "stage.btlb").write_bytes(timeline)

            def stub(owner, name, value=None, **kwargs):
                mock = stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))
                calls[name] = mock
                return mock

            stub(sifac_stage_source, "load_native", stage)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"})
            stub(sifac_stage_source, "read_motion_entries", [])  # CLIP_LOOKUP_DEFAULT_RULE
            stub(sifac_stage_source, "read_material_render_states", states)
            stub(sifac_stage_program, "score_clock", (0., []))
            stub(sifac_stage_program, "compile_cues", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", {})
            stub(sifac_native_stage, "build_motion_curves", [])
            stub(sifac_stage_material_motion, "compile_native_material_curves", [])
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": []})
            stub(sifac_native_laser, "decode_texture", {"sourceSha256": "b" * 64})
            stub(sifac_0540_stage, "add_laser_meshes", side_effect=lambda stage, lasers, texture: (stage, lasers))
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: f"{path.name}:{name}")
            stub(sifac_0540_stage, "describe_effects", {})
            if timeline is None:  # the stand-in timeline bytes are no BTLB
                stub(sifac_0540_stage, "check_stage_brightness", 0)
            stub(sifac_0540_stage, "replace_sifac_stage", (b"editor", {"draws": 1, "vertices": 3, "triangles": 1}))
            calls["binder"] = stack.enter_context(patch("stage_material_blend.bind_source_render_states", MagicMock(
                side_effect=binder or self.stand_in)))
            output = root / "standalone" if standalone else None
            result = prepare_stage(root, root / "stock.unity3d", root / "s", root / "c", root / "l", stage_pac=root / "x.pac",
                                   stage_timeline_path=root / "stage.btlb", score_path=root / "score", duration=9.,
                                   standalone_output=output, **options)
            written = (output / "stage.unity3d").read_bytes() if standalone else None
        return result, calls, written

    def test_stage_brightness_gate(self):
        """ANALYSIS2 2.1 / A7: the port draws the stage at brightness 1, so every played op 60 must hold value 100;
        value 100 at a later frame (a fade from the initial 1.0 to 1, as scene_stage 0410 / 0440 at frame 3) passes,
        any other value refuses the song before anything is drawn. An unplayed event is not gated."""
        (_, _, receipt), calls, _ = self.run_prepare(timeline=brightness_timeline([(0, 100), (3, 100)]))
        self.assertEqual(receipt["stageBrightnessEvents"], 2)
        self.assertEqual(self.run_prepare(timeline=brightness_timeline([(30, 1)], mark=0))[0][2]
                         ["stageBrightnessEvents"], 0)
        for events, text in (([(0, 99)], "to 99 at frame 0"), ([(0, 100), (120, 1)], "to 1 at frame 120")):
            with self.subTest(events=events), self.assertRaisesRegex(ValueError, text):
                self.run_prepare(timeline=brightness_timeline(events))

    def test_default_never_reads_render_states_or_binds(self):
        (data, _, receipt), calls, _ = self.run_prepare()
        self.assertEqual(data, b"editor")
        self.assertNotIn("sourceRenderStates", receipt)
        calls["read_material_render_states"].assert_not_called()
        calls["binder"].assert_not_called()

    def test_option_binds_the_editor_stage_with_the_source_plan(self):
        (data, _, receipt), calls, _ = self.run_prepare(source_render_states=True)
        self.assertEqual(data, b"editor+blend")
        calls["read_material_render_states"].assert_called_once()
        kwargs = calls["binder"].call_args.kwargs
        self.assertEqual(kwargs["plan"]["materials"]["godray01_mt"]["realization"], "builtinUnlit")
        self.assertEqual(kwargs["transparent_template"], "l:AS/General/Transparent")
        self.assertEqual(receipt["sourceRenderStates"]["materials"], kwargs["plan"]["materials"])

    def test_the_transparent_template_is_loaded_only_for_builtin_rows(self):
        states = {"kaidan_mark_mt": ST011["kaidan_mark_mt"]}
        (_, _, receipt), calls, _ = self.run_prepare(states=states, source_render_states=True,
                                                     skip_empty_laser_rig=True)
        self.assertIsNone(calls["binder"].call_args.kwargs["transparent_template"])
        self.assertNotIn(("l", "Shader", "AS/General/Transparent"),
                         [(call.args[0].name, *call.args[1:]) for call in calls["_template"].call_args_list])
        (_, _, receipt), calls, _ = self.run_prepare(source_render_states=True, skip_empty_laser_rig=True)
        self.assertEqual(calls["binder"].call_args.kwargs["transparent_template"], "l:AS/General/Transparent")

    def test_option_binds_the_standalone_stage_with_the_same_plan(self):
        (data, _, receipt), calls, written = self.run_prepare(standalone=True, source_render_states=True)
        self.assertEqual((data, written), (b"editor+blend", b"editor+blend"))
        first, second = (call.kwargs["plan"] for call in calls["binder"].call_args_list)
        self.assertIs(first, second)

    def test_diverging_standalone_binding_is_rejected(self):
        results = iter(["editor", "standalone"])

        def diverging(data, **kwargs):
            data, receipt = self.stand_in(data, **kwargs)
            return data, {**receipt, "cull": next(results)}
        with self.assertRaisesRegex(ValueError, "source render states diverged"):
            self.run_prepare(standalone=True, binder=diverging, source_render_states=True)


_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
# effectiveColor: what the ModTools reader adds (ANALYSIS2 A8), here with colour2 = colour.
_LIGHTS = [{"light": {"groupMask": 1, "kind": "ambient", "color": [150, 160, 160, 255],
                      "effectiveColor": [150, 160, 160, 255]}},
           {"light": {"groupMask": 1, "kind": "directional", "direction": [0., -0.64, 0.77], "color": [255, 255, 255, 255],
                      "effectiveColor": [255, 255, 255, 255]}}]
_NAMES = ["lit_mt", "mark_mt", "ray_mt", "shadow_mt", "dot_mt", "plain_mt"]
_STATES = {"lit_mt": ST011["akanuno_mt"], "mark_mt": ST011["yuka_mark_mt"], "ray_mt": ST011["godray01_mt"],
           "shadow_mt": ST011["shadow_mt"], "dot_mt": mad_state(2, 0xf5, 0xe2, [128, 3, 127, 6], 0),
           "plain_mt": mad_state(0, 0xf1, 0xe6, [128, 1, 127, 6], 0)}


def stock_stage():
    """A stage with two StageEmission materials (one alpha-tested) and four program-less materials."""
    from stage_scene_hierarchy import replace_hierarchy

    folder = Path(_STOCK)
    shader, = [obj for obj in UnityPy.load((folder / "stage-shader.unity3d").read_bytes()).objects
               if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/Stage"]
    template, = [obj for obj in UnityPy.load((folder / "laser-shader.unity3d").read_bytes()).objects
                 if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
    quad = {"positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]], "uv0": [[0, 0], [1, 0], [0, 1]]}
    document = {"nodes": [{"name": "Root", "parent": None,
                           "submeshes": [{**quad, "material": i} for i in range(len(_NAMES))]}],
                "materials": [{"name": name, "texture": 0, "color": [1., 1., 1., 1.]} for name in _NAMES]}
    image = Image.new("RGBA", (4, 4), (200, 100, 50, 255))
    raw, _ = replace_hierarchy((folder / "stage.unity3d").read_bytes(), document, [image], emission_shader=shader,
                               emission_colors={"lit_mt": (0., 0., 0., 1.), "mark_mt": (0., 0., 0., 1.)},
                               lights=_LIGHTS, specular={})
    stage = stage_of(_STATES, emission={"lit_mt", "mark_mt"})
    return raw, plan_source_render_states(_STATES, stage), stage["sourceMaterialEmission"], template


def programs(tree):
    blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
    count, = struct.unpack_from("<I", blob)
    for index in range(count):
        offset, length = struct.unpack_from("<II", blob, 4 + 8 * index)
        yield ShaderSubProgram(EndianBinaryReader(blob[offset:offset + length], endian="<"))


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK to a folder with the Android stage.unity3d, "
                             "stage-shader.unity3d and laser-shader.unity3d templates.")
class StockStageBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw, cls.plan, cls.sources, cls.template = stock_stage()
        cls.written, cls.receipt = bind_source_render_states(cls.raw, cls.plan, cls.sources, cls.template)

    @staticmethod
    def materials(raw):
        result = {}
        for obj in UnityPy.load(raw).objects:
            if obj.type.name == "Material":
                tree = obj.read_typetree()
                ref = tree["m_Shader"]
                shader = None if ref["m_FileID"] else obj.assets_file.objects[ref["m_PathID"]].read_typetree()
                result[tree["m_Name"]] = (tree, shader)
        return result

    def test_plan(self):
        self.assertEqual({name: row["realization"] for name, row in self.plan["materials"].items()},
                         {"lit_mt": "emission", "mark_mt": "emissionCutout", "ray_mt": "builtinUnlit",
                          "shadow_mt": "builtinUnlitCutout", "dot_mt": "builtinUnlit", "plain_mt": "builtinUnlit"})

    def test_program_less_materials_bind_the_builtin_program_with_their_state(self):
        materials = self.materials(self.written)
        expected = {"ray_mt": (BUILTIN, 3000, "Transparent", (5, 1, 8, 1, 0, 0, 4, 0, 2)),
                    "dot_mt": (BUILTIN, 2000, "Transparent", (5, 1, 8, 1, 2, 0, 4, 0, 2)),
                    "plain_mt": (BUILTIN, 2000, "Opaque", (1, 0, 1, 0, 0, 0, 4, 1, 2)),
                    "shadow_mt": (BUILTIN_CUTOUT, 2000, "TransparentCutout", (1, 0, 1, 0, 0, 0, 4, 1, 2))}
        for name, (shader, queue, render_type, state) in expected.items():
            tree, parsed = materials[name]
            floats = dict(tree["m_SavedProperties"]["m_Floats"])
            self.assertEqual(parsed["m_ParsedForm"]["m_Name"], shader)
            self.assertEqual((tree["m_CustomRenderQueue"], dict(tree["stringTagMap"])["RenderType"],
                              tree["m_ShaderKeywords"]), (queue, render_type, "_VERTEX_COLOR_ON"))
            self.assertEqual(tuple(floats[key] for key in ("_SrcBlend", "_DstBlend", "_SrcBlendAlpha", "_DstBlendAlpha",
                                                           "_BlendOp", "_BlendOpAlpha", "_ZTest", "_ZWrite", "_Cull")),
                             tuple(map(float, state)))
            colors = dict(tree["m_SavedProperties"]["m_Colors"])
            self.assertEqual(colors["_EmissiveColor"], dict(zip("rgba", (0., .25, .5, 1.))))
            self.assertEqual(colors["_TintColor"], dict(zip("rgba", (1., 1., 1., 1.))))
        floats = dict(materials["shadow_mt"][0]["m_SavedProperties"]["m_Floats"])
        self.assertEqual((floats["_AlphaTestCompare"], floats["_AlphaTestReference"]), (6., 127.))

    def test_builtin_shader_state_is_property_driven(self):
        materials = self.materials(self.written)
        for name, mask, queue_tag in (("ray_mt", 0., "Transparent"), ("shadow_mt", 1., "Geometry")):
            parsed = materials[name][1]["m_ParsedForm"]
            self.assertEqual(parsed["m_FallbackName"], "")
            self.assertEqual(materials[name][1]["m_Dependencies"], [])
            state, = [item["m_State"] for group in parsed["m_SubShaders"] for item in group["m_Passes"]]
            names = [state["rtBlend0"][field]["name"] for field in ("srcBlend", "destBlend", "srcBlendAlpha",
                                                                   "destBlendAlpha", "blendOp", "blendOpAlpha")]
            self.assertEqual(names, ["_SrcBlend", "_DstBlend", "_SrcBlendAlpha", "_DstBlendAlpha", "_BlendOp", "_BlendOpAlpha"])
            self.assertEqual((state["zTest"]["name"], state["zWrite"]["name"], state["culling"]["name"]),
                             ("_ZTest", "_ZWrite", "_Cull"))
            self.assertEqual(state["alphaToMask"], {"val": mask, "name": "<noninit>"})
            self.assertEqual(dict(parsed["m_SubShaders"][0]["m_Tags"]["tags"])["QUEUE"], queue_tag)
            props = {prop["m_Name"]: prop["m_Type"] for prop in parsed["m_PropInfo"]["m_Props"]}
            self.assertEqual({key: props[key] for key in ("_MainTex", "_TintColor", "_EmissiveColor", "_Cull")},
                             {"_MainTex": 4, "_TintColor": 0, "_EmissiveColor": 0, "_Cull": 2})
            self.assertEqual("_AlphaTestCompare" in props, bool(mask))

    def test_alpha_tested_programmed_material_binds_the_cutout_copy(self):
        materials = self.materials(self.written)
        before = self.materials(self.raw)
        tree, shader = materials["mark_mt"]
        self.assertEqual(shader["m_ParsedForm"]["m_Name"], EMISSION_CUTOUT)
        self.assertEqual(tree["m_ShaderKeywords"], before["mark_mt"][0]["m_ShaderKeywords"] + " _ALPHATEST_ON")
        self.assertEqual((tree["m_CustomRenderQueue"], dict(tree["stringTagMap"])["RenderType"]), (2000, "TransparentCutout"))
        floats = dict(tree["m_SavedProperties"]["m_Floats"])
        self.assertEqual((floats["_AlphaTestCompare"], floats["_AlphaTestReference"]), (6., 127.))
        emission = materials["lit_mt"][1]
        self.assertEqual(emission["m_ParsedForm"]["m_Name"], "Elichika/StageEmission")
        passes = [item["m_State"] for group in shader["m_ParsedForm"]["m_SubShaders"] for item in group["m_Passes"]]
        self.assertEqual([state["alphaToMask"]["val"] for state in passes], [1., 0.])
        rewritten = [program for program in programs(shader) if b"sifacAlphaTest(" in program.m_ProgramCode]
        self.assertEqual(len(rewritten), self.receipt["shaders"][EMISSION_CUTOUT]["programs"])
        self.assertTrue(all("_ALPHATEST_ON" in program.m_Keywords and b"_Cutoff" not in program.m_ProgramCode
                            for program in rewritten))
        self.assertEqual(sum(b"_Cutoff" in program.m_ProgramCode for program in programs(emission)), len(rewritten))

    def test_other_materials_and_objects_are_unchanged(self):
        before, after = self.materials(self.raw), self.materials(self.written)
        self.assertEqual(before["lit_mt"][0], after["lit_mt"][0])
        old = {(obj.assets_file.name, obj.path_id): sha256(obj.get_raw_data()).digest() for obj in UnityPy.load(self.raw).objects}
        new = {(obj.assets_file.name, obj.path_id): sha256(obj.get_raw_data()).digest() for obj in UnityPy.load(self.written).objects}
        self.assertEqual(len({key for key in old if old[key] != new.get(key)}), 5)
        self.assertEqual(len(new.keys() - old.keys()), 3)
        self.assertEqual(self.receipt["unchangedObjects"], len(old) - 5)

    def test_animated_material_baselines_resolve_on_the_builtin_program(self):
        from stage_timeline_materials import _baseline

        material = next(obj for obj in UnityPy.load(self.written).objects
                        if obj.type.name == "Material" and obj.peek_name() == "ray_mt")
        self.assertEqual(_baseline(material, "_EmissiveColor"), (0., .25, .5, 1.))
        self.assertEqual(_baseline(material, "_TintColor"), (1., 1., 1., 1.))
        self.assertEqual(len(_baseline(material, "_MainTex_ST")), 4)

    def test_a_material_off_the_emission_shader_is_refused(self):
        plan = json.loads(json.dumps(self.plan))
        plan["materials"]["dot_mt"]["realization"] = "emissionCutout"
        with self.assertRaisesRegex(ValueError, "not on the stage emission shader"):
            bind_source_render_states(self.raw, plan, self.sources, self.template)


class Gles:
    """A surfaceless Mesa GLES 3 context that compiles the shipped GLSL and reads float render targets."""

    def __init__(self):
        for key, value in (("EGL_PLATFORM", "surfaceless"), ("LP_NUM_THREADS", "1"), ("MESA_SHADER_CACHE_DISABLE", "true")):
            os.environ.setdefault(key, value)
        self.lib = ct.CDLL("libEGL.so.1")
        display = self.egl("eglGetDisplay", ct.c_void_p, ct.c_void_p)(None)
        if not display or not self.egl("eglInitialize", ct.c_uint, ct.c_void_p, ct.c_void_p, ct.c_void_p)(display, None, None):
            raise OSError("no EGL display")
        self.egl("eglBindAPI", ct.c_uint, ct.c_uint)(0x30A0)
        config, count = ct.c_void_p(), ct.c_int()
        attributes = (ct.c_int * 11)(0x3033, 1, 0x3040, 0x40, 0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3038)
        if not self.egl("eglChooseConfig", ct.c_uint, ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_int, ct.c_void_p)(
                display, attributes, ct.byref(config), 1, ct.byref(count)) or count.value != 1:
            raise OSError("no GLES 3 EGL config")
        surface = self.egl("eglCreatePbufferSurface", ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p)(
            display, config, (ct.c_int * 5)(0x3057, 16, 0x3056, 16, 0x3038))
        context = self.egl("eglCreateContext", ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p, ct.c_void_p)(
            display, config, None, (ct.c_int * 3)(0x3098, 3, 0x3038))
        if not surface or not context or not self.egl("eglMakeCurrent", ct.c_uint, ct.c_void_p, ct.c_void_p, ct.c_void_p,
                                                      ct.c_void_p)(display, surface, surface, context):
            raise OSError("no GLES 3 context")

    def egl(self, name, result, *args):
        function = getattr(self.lib, name)
        function.restype, function.argtypes = result, args
        return function

    def gl(self, name, result, *args):
        address = self.egl("eglGetProcAddress", ct.c_void_p, ct.c_char_p)(name.encode())
        assert address, name
        return ct.CFUNCTYPE(result, *args)(address)

    def _check(self, kind, handle, status):
        ok = ct.c_int()
        self.gl(f"glGet{kind}iv", None, ct.c_uint, ct.c_uint, ct.c_void_p)(handle, status, ct.byref(ok))
        if not ok.value:
            log = ct.create_string_buffer(8192)
            self.gl(f"glGet{kind}InfoLog", None, ct.c_uint, ct.c_int, ct.c_void_p, ct.c_void_p)(handle, len(log), None, log)
            raise AssertionError(log.value.decode())

    def link(self, code):
        """Compile both stages of a Unity GLES program ('#ifdef VERTEX ... #ifdef FRAGMENT ...') and link them."""
        vertex, found, fragment = code.partition(b"#ifdef FRAGMENT\n")
        assert found
        vertex = vertex.removeprefix(b"#ifdef VERTEX\n").rstrip().removesuffix(b"#endif")
        fragment = fragment.rstrip().removesuffix(b"#endif")
        program = self.gl("glCreateProgram", ct.c_uint)()
        for kind, source in ((0x8B31, vertex), (0x8B30, fragment)):
            shader = self.gl("glCreateShader", ct.c_uint, ct.c_uint)(kind)
            text = ct.c_char_p(source)
            self.gl("glShaderSource", None, ct.c_uint, ct.c_int, ct.c_void_p, ct.c_void_p)(shader, 1, ct.byref(text), None)
            self.gl("glCompileShader", None, ct.c_uint)(shader)
            self._check("Shader", shader, 0x8B81)
            self.gl("glAttachShader", None, ct.c_uint, ct.c_uint)(program, shader)
            self.gl("glDeleteShader", None, ct.c_uint)(shader)
        self.gl("glLinkProgram", None, ct.c_uint)(program)
        self._check("Program", program, 0x8B82)
        return program

    def render(self, program, texels, vertex_color, uniforms):
        """Draw a full-viewport quad (identity matrices, point-sampled texture at its own size) into RGBA32F; clear = -1.

        The viewport is the texture size (any size, power of two or not), so every pixel samples one texel centre.
        """
        gl = self.gl
        height, width = texels.shape[:2]
        gl("glUseProgram", None, ct.c_uint)(program)
        location = gl("glGetUniformLocation", ct.c_int, ct.c_uint, ct.c_char_p)
        identity = (ct.c_float * 16)(*np.eye(4, dtype=np.float32).ravel())
        for name in (b"hlslcc_mtx4x4unity_ObjectToWorld", b"hlslcc_mtx4x4unity_MatrixVP"):
            gl("glUniform4fv", None, ct.c_int, ct.c_int, ct.c_void_p)(location(program, name), 4, identity)
        gl("glUniform4f", None, ct.c_int, *[ct.c_float] * 4)(location(program, b"_MainTex_ST"), 1., 1., 0., 0.)
        for name, value in uniforms.items():
            if len(value) == 4:
                gl("glUniform4f", None, ct.c_int, *[ct.c_float] * 4)(location(program, name.encode()), *value)
            else:
                gl("glUniform1f", None, ct.c_int, ct.c_float)(location(program, name.encode()), *value)
        textures = (ct.c_uint * 2)()
        gl("glGenTextures", None, ct.c_int, ct.c_void_p)(2, textures)
        gl("glActiveTexture", None, ct.c_uint)(0x84C0)
        gl("glBindTexture", None, ct.c_uint, ct.c_uint)(0x0DE1, textures[0])
        for parameter, value in ((0x2800, 0x2600), (0x2801, 0x2600), (0x2802, 0x812F), (0x2803, 0x812F)):
            gl("glTexParameteri", None, ct.c_uint, ct.c_uint, ct.c_int)(0x0DE1, parameter, value)
        data = np.ascontiguousarray(texels, dtype=np.uint8)
        gl("glTexImage2D", None, ct.c_uint, ct.c_int, ct.c_int, ct.c_int, ct.c_int, ct.c_int, ct.c_uint, ct.c_uint,
           ct.c_void_p)(0x0DE1, 0, 0x8058, width, height, 0, 0x1908, 0x1401, data.ctypes.data)
        gl("glUniform1i", None, ct.c_int, ct.c_int)(location(program, b"_MainTex"), 0)
        gl("glBindTexture", None, ct.c_uint, ct.c_uint)(0x0DE1, textures[1])
        gl("glTexImage2D", None, ct.c_uint, ct.c_int, ct.c_int, ct.c_int, ct.c_int, ct.c_int, ct.c_uint, ct.c_uint,
           ct.c_void_p)(0x0DE1, 0, 0x8814, width, height, 0, 0x1908, 0x1406, None)
        framebuffer = ct.c_uint()
        gl("glGenFramebuffers", None, ct.c_int, ct.c_void_p)(1, ct.byref(framebuffer))
        gl("glBindFramebuffer", None, ct.c_uint, ct.c_uint)(0x8D40, framebuffer)
        gl("glFramebufferTexture2D", None, ct.c_uint, ct.c_uint, ct.c_uint, ct.c_uint, ct.c_int)(
            0x8D40, 0x8CE0, 0x0DE1, textures[1], 0)
        assert gl("glCheckFramebufferStatus", ct.c_uint, ct.c_uint)(0x8D40) == 0x8CD5
        gl("glActiveTexture", None, ct.c_uint)(0x84C0)
        gl("glBindTexture", None, ct.c_uint, ct.c_uint)(0x0DE1, textures[0])
        vertices = np.array([[x, y, 0., 1., (x + 1) / 2, (y + 1) / 2, *vertex_color] for x, y in
                             ((-1., -1.), (1., -1.), (-1., 1.), (1., 1.))], dtype=np.float32)
        buffer = ct.c_uint()
        gl("glGenBuffers", None, ct.c_int, ct.c_void_p)(1, ct.byref(buffer))
        gl("glBindBuffer", None, ct.c_uint, ct.c_uint)(0x8892, buffer)
        gl("glBufferData", None, ct.c_uint, ct.c_ssize_t, ct.c_void_p, ct.c_uint)(0x8892, vertices.nbytes,
                                                                                  vertices.ctypes.data, 0x88E4)
        attribute = gl("glGetAttribLocation", ct.c_int, ct.c_uint, ct.c_char_p)
        for name, components, offset in ((b"in_POSITION0", 4, 0), (b"in_TEXCOORD0", 2, 16), (b"in_COLOR0", 4, 24)):
            index = attribute(program, name)
            assert index >= 0, name
            gl("glEnableVertexAttribArray", None, ct.c_uint)(index)
            gl("glVertexAttribPointer", None, ct.c_uint, ct.c_int, ct.c_uint, ct.c_ubyte, ct.c_int, ct.c_void_p)(
                index, components, 0x1406, 0, 40, offset)
        gl("glViewport", None, ct.c_int, ct.c_int, ct.c_int, ct.c_int)(0, 0, width, height)
        gl("glDisable", None, ct.c_uint)(0x0BE2)
        gl("glClearColor", None, *[ct.c_float] * 4)(-1., -1., -1., -1.)
        gl("glClear", None, ct.c_uint)(0x4000)
        gl("glDrawArrays", None, ct.c_uint, ct.c_int, ct.c_int)(0x0005, 0, 4)
        result = np.zeros((height, width, 4), dtype=np.float32)
        gl("glReadPixels", None, ct.c_int, ct.c_int, ct.c_int, ct.c_int, ct.c_uint, ct.c_uint, ct.c_void_p)(
            0, 0, width, height, 0x1908, 0x1406, result.ctypes.data)
        assert gl("glGetError", ct.c_uint)() == 0
        gl("glBindFramebuffer", None, ct.c_uint, ct.c_uint)(0x8D40, 0)
        gl("glDeleteFramebuffers", None, ct.c_int, ct.c_void_p)(1, ct.byref(framebuffer))
        gl("glDeleteTextures", None, ct.c_int, ct.c_void_p)(2, textures)
        gl("glDeleteBuffers", None, ct.c_int, ct.c_void_p)(1, ct.byref(buffer))
        return result


def gles_context():
    try:
        return Gles()
    except (OSError, AttributeError, AssertionError) as error:
        raise unittest.SkipTest(f"No GLES 3 context: {error}") from None


def cpu_builtin(texels, vertex_color, tint, emission, compare=None, reference=None):
    """DECISIONS 1.2 per texel in float32, in the program's operation order; None where the alpha test discards."""
    f = np.float32
    t = texels.astype(f) / f(255)
    c = np.asarray(vertex_color, dtype=f) * np.asarray(tint, dtype=f)
    e = np.asarray(emission, dtype=f)
    alpha = np.clip(t[..., 3] * c[3], f(0), f(1))
    rgb = (np.clip(t[..., :3] * c[:3], f(0), f(1)) + e[:3]) * e[3]
    out = np.concatenate([rgb, alpha[..., None]], axis=-1)
    if compare is not None:
        level = np.floor(alpha * f(255.5))
        keep = {0: np.zeros_like(level, dtype=bool), 1: np.ones_like(level, dtype=bool), 2: level == reference,
                3: level != reference, 4: level < reference, 5: level <= reference, 6: level > reference,
                7: level >= reference}[compare]
        out[~keep] = -1.
    return out


_VC_CASES = [((1., 1., 1., 1.), (1., 1., 1., 1.), (0., 0., 0., 1.)),
             ((1., 1., 1., 1.), (1., 1., 1., 1.), (5 / 255, 5 / 255, 5 / 255, 1.)),
             ((.5, .75, 1., .8), (1., .6, .3, .9), (.02, .04, .06, 1.)),
             ((.9, .8, .7, .6), (2.5, 1.5, 1., 1.7), (.1, .2, .3, .5))]


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK (see StockStageBindingTests).")
class GlesProbeTests(unittest.TestCase):
    """The shipped builtin GLSL equals a per-texel CPU evaluation of DECISIONS 1.2 / 1.3 on a probe quad."""

    @classmethod
    def setUpClass(cls):
        cls.gles = gles_context()
        raw, plan, sources, template = stock_stage()
        written, cls.receipt = bind_source_render_states(raw, plan, sources, template)
        cls.shaders = {obj.peek_name(): obj.read_typetree() for obj in UnityPy.load(written).objects
                       if obj.type.name == "Shader" and obj.peek_name() in (BUILTIN, BUILTIN_CUTOUT, EMISSION_CUTOUT,
                                                                             "Elichika/StageEmission")}
        generator = random.Random(1801)
        texels = np.array([[generator.choice((0, 255, generator.randrange(256))) for _ in range(3)] + [index]
                           for index in range(256)], dtype=np.uint8)
        cls.texels = texels.reshape(16, 16, 4)

    def probe_code(self, name):
        code, = [program.m_ProgramCode for program in programs(self.shaders[name])
                 if program.m_Keywords == ["_VERTEX_COLOR_ON"] and program.m_ProgramCode]
        return code

    def test_builtin_equation_matches_the_cpu_per_texel(self):
        program = self.gles.link(self.probe_code(BUILTIN))
        for vertex_color, tint, emission in _VC_CASES:
            gpu = self.gles.render(program, self.texels, vertex_color, {"_TintColor": tint, "_EmissiveColor": emission})
            cpu = cpu_builtin(self.texels, vertex_color, tint, emission)
            self.assertLessEqual(float(np.abs(gpu - cpu).max()), 2e-6, (vertex_color, tint, emission))

    def test_builtin_equation_on_a_non_square_npot_texture(self):
        texels = self.texels.reshape(-1, 4)[:240].reshape(10, 24, 4)
        program = self.gles.link(self.probe_code(BUILTIN))
        vertex_color, tint, emission = _VC_CASES[2]
        gpu = self.gles.render(program, texels, vertex_color, {"_TintColor": tint, "_EmissiveColor": emission})
        self.assertEqual(gpu.shape, (10, 24, 4))
        self.assertLessEqual(float(np.abs(gpu - cpu_builtin(texels, vertex_color, tint, emission)).max()), 2e-6)

    def test_builtin_alpha_test_matches_the_cpu_per_texel(self):
        program = self.gles.link(self.probe_code(BUILTIN_CUTOUT))
        for compare in range(8):
            for reference in (127, 0, 254):
                for vertex_color, tint, emission in _VC_CASES[::2]:
                    uniforms = {"_TintColor": tint, "_EmissiveColor": emission, "_AlphaTestCompare": (float(compare),),
                                "_AlphaTestReference": (float(reference),)}
                    gpu = self.gles.render(program, self.texels, vertex_color, uniforms)
                    cpu = cpu_builtin(self.texels, vertex_color, tint, emission, compare, reference)
                    self.assertTrue(np.array_equal(gpu[..., 3] == -1., cpu[..., 3] == -1.), (compare, reference, tint))
                    self.assertLessEqual(float(np.abs(gpu - cpu).max()), 2e-6, (compare, reference, tint))
        # Source default (compare 6, ref 127) with white colour: keep exactly the texels with alpha >= 128.
        uniforms = {"_TintColor": (1., 1., 1., 1.), "_EmissiveColor": (0., 0., 0., 1.), "_AlphaTestCompare": (6.,),
                    "_AlphaTestReference": (127.,)}
        gpu = self.gles.render(program, self.texels, (1., 1., 1., 1.), uniforms)
        self.assertEqual(np.flatnonzero(gpu[..., 3].ravel() != -1.).tolist(), list(range(128, 256)))

    def test_every_rewritten_program_compiles_and_links(self):
        counts = {}
        for name in (BUILTIN, BUILTIN_CUTOUT, EMISSION_CUTOUT):
            linked = 0
            for program in programs(self.shaders[name]):
                code = program.m_ProgramCode
                if code and (name != EMISSION_CUTOUT or b"sifacAlphaTest(" in code):
                    self.gles.gl("glDeleteProgram", None, ct.c_uint)(self.gles.link(code))
                    linked += 1
            counts[name] = linked
        self.assertEqual(counts, {name: row["programs"] for name, row in self.receipt["shaders"].items()})


if __name__ == "__main__":
    unittest.main()
