"""Source materials take the source per-draw cull only when asked (adapter A12a, gap C16)."""

from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

import UnityPy

from stage_material_blend import (CULL_BACK, CULL_MESH_NOTE, CULL_NOTE, CULL_OFF, EMISSION, EMISSION_CUTOUT,
                                  EMISSION_TWO_SIDED, RULE, bind_source_render_states, emission_two_sided_tree,
                                  plan_source_render_states)
from test_stage_material_blend import (_STATES, _STOCK, ST011, PrepareStageOptionTests, mad_state, stage_of,
                                       stock_stage)
from webtools.core import sifac_stage_cull, sifac_stage_source


def _bml(materials, meshes, draws):
    """A minimal BML: names in a leading chunk, MATE / MESH (+0x5e) / DRAW (u32 node, mesh, material) chunks."""
    text, refs = bytearray(), {}
    for name in materials:
        refs[name] = 40 + len(text)
        text.extend(name.encode() + b"\0")
    chunks = [(b"MATE", struct.pack("<Q", refs[name]) + bytes(0x30)) for name in materials]
    chunks += [(b"MESH", bytes(0x5e) + bytes((value,)) + bytes(1)) for value in meshes]
    chunks += [(b"DRAW", struct.pack("<3I", *draw)) for draw in draws]
    data = bytearray(b"BML\0\x10\0\0\0" + bytes(20)) + struct.pack("<4sII", b"TEXT", len(text), 4 << 16) + text
    data += bytes(-len(data) % 4)
    for tag, payload in chunks:
        data += struct.pack("<4sII", tag, len(payload), 4 << 16) + payload
    return bytes(data)


def draw_cull(culls):
    """A read_draw_cull result: {name: "back" | "none"} with one draw each."""
    return {"rule": sifac_stage_cull.RULE, "meshes": len(culls), "draws": [],
            "materials": {name: {"cull": cull, "mesh5e": 0 if cull == "back" else 1, "draws": 1}
                          for name, cull in culls.items()}}


class PlanCullTests(unittest.TestCase):
    def test_default_plan_is_unchanged(self):
        plan = plan_source_render_states(ST011, stage_of(ST011))
        self.assertEqual(plan, plan_source_render_states(ST011, stage_of(ST011), cull_rule="generic"))
        self.assertEqual((plan["rule"], plan["cull"]), (RULE, CULL_NOTE))
        self.assertNotIn("cullRule", plan)
        self.assertFalse(any("cull" in row or "cullSource" in row for row in plan["materials"].values()))

    def test_two_meshes_give_back_and_none(self):
        states = {"m0": ST011["akanuno_mt"], "m1": ST011["godray01_mt"]}
        plan = plan_source_render_states(states, stage_of(states), cull_rule="mesh_5e",
                                         draw_cull=draw_cull({"m0": "back", "m1": "none"}))
        self.assertEqual({name: row["cull"] for name, row in plan["materials"].items()}, {"m0": "back", "m1": "none"})
        self.assertEqual(plan["materials"]["m1"]["cullSource"], {"mesh5e": 1, "draws": 1})
        self.assertEqual((plan["cull"], plan["cullRule"]), (CULL_MESH_NOTE, "mesh_5e"))
        self.assertIn("cull = BML MESH +0x5e per draw", plan["rule"])
        generic = plan_source_render_states(states, stage_of(states))
        for name, row in plan["materials"].items():
            self.assertEqual({k: v for k, v in row.items() if k not in ("cull", "cullSource")},
                             generic["materials"][name])

    def test_real_draw_cull_reader_feeds_the_plan(self):
        states = {"m0": ST011["akanuno_mt"], "m1": ST011["godray01_mt"]}
        out = sifac_stage_cull.read_draw_cull(_bml(["m0", "m1"], [0, 1], [(0, 0, 0), (0, 1, 1)]))
        plan = plan_source_render_states(states, stage_of(states), cull_rule="mesh_5e", draw_cull=out)
        self.assertEqual({name: row["cull"] for name, row in plan["materials"].items()}, {"m0": "back", "m1": "none"})

    def test_refusals(self):
        states = {"lit": ST011["akanuno_mt"], "mark": ST011["yuka_mark_mt"], "ray": ST011["godray01_mt"]}
        stage = stage_of(states)
        with self.assertRaisesRegex(ValueError, "cull rule"):
            plan_source_render_states(states, stage, cull_rule="mesh_5e")
        with self.assertRaisesRegex(ValueError, "cull rule"):
            plan_source_render_states(states, stage, draw_cull=draw_cull({}))
        with self.assertRaisesRegex(ValueError, "cull rule"):
            plan_source_render_states(states, stage, cull_rule="front", draw_cull=draw_cull({}))
        with self.assertRaisesRegex(ValueError, "'ray' has no source draw cull"):
            plan_source_render_states(states, stage, cull_rule="mesh_5e",
                                      draw_cull=draw_cull({"lit": "back", "mark": "back"}))
        # a programmed cutout that the source does not cull is refused (not needed for st011)
        with self.assertRaisesRegex(ValueError, "'mark' without culling, which its realization emissionCutout"):
            plan_source_render_states(states, stage, cull_rule="mesh_5e",
                                      draw_cull=draw_cull({"lit": "back", "mark": "none", "ray": "back"}))
        # a programmed material off the stage emission shader cannot take the two-sided copy
        with self.assertRaisesRegex(ValueError, "'lit' without culling"):
            plan_source_render_states(states, stage_of(states, emission=set()), cull_rule="mesh_5e",
                                      draw_cull=draw_cull({"lit": "none", "mark": "back", "ray": "back"}))
        # an unresolved row keeps its binding, so it cannot express the source cull
        lit_fog = {"fog": mad_state(0, 0xf5, 0xe3, [128, 2, 127, 6], 0)}
        plan = plan_source_render_states(lit_fog, stage_of(lit_fog))
        self.assertEqual(plan["materials"]["fog"]["realization"], "unresolved")
        with self.assertRaisesRegex(ValueError, "realization unresolved"):
            plan_source_render_states(lit_fog, stage_of(lit_fog), cull_rule="mesh_5e", draw_cull=draw_cull({"fog": "none"}))

    def test_absent_rows_need_no_cull(self):
        states = {"lit": ST011["akanuno_mt"], "gone": ST011["kabe_mt"]}
        stage = stage_of({"lit": ST011["akanuno_mt"]})
        plan = plan_source_render_states(states, stage, cull_rule="mesh_5e", draw_cull=draw_cull({"lit": "none"}))
        self.assertEqual(plan["materials"]["gone"]["realization"], "absent")
        self.assertNotIn("cull", plan["materials"]["gone"])


class PrepareStageCullTests(unittest.TestCase):
    """prepare_stage reads the BML cull only with cull_rule="mesh_5e" (stand-ins for the decoders and writer)."""

    def run_prepare(self, **options):
        helper = PrepareStageOptionTests("test_default_never_reads_render_states_or_binds")
        with patch.object(sifac_stage_source, "read_model_members",
                          return_value={"bml": b"BML", "mad": b"", "model": "m", "sha256": "0" * 64}) as members, \
                patch.object(sifac_stage_cull, "read_draw_cull",
                             return_value=draw_cull({"godray01_mt": "none"})) as reader:
            result = helper.run_prepare(**options)
        return result, members, reader

    def test_default_never_reads_the_cull(self):
        ((_, _, receipt), calls, _), members, reader = self.run_prepare(source_render_states=True)
        members.assert_not_called()
        reader.assert_not_called()
        self.assertNotIn("cullRule", calls["binder"].call_args.kwargs["plan"])

    def test_mesh_rule_plans_the_source_cull(self):
        ((_, _, receipt), calls, _), members, reader = self.run_prepare(source_render_states=True, cull_rule="mesh_5e")
        reader.assert_called_once_with(b"BML")
        plan = calls["binder"].call_args.kwargs["plan"]
        self.assertEqual((plan["cullRule"], plan["materials"]["godray01_mt"]["cull"]), ("mesh_5e", "none"))
        self.assertEqual(receipt["sourceRenderStates"]["materials"]["godray01_mt"]["cull"], "none")

    def test_mesh_rule_needs_the_render_states(self):
        with self.assertRaisesRegex(ValueError, "source cull rule needs the source render states"):
            self.run_prepare(cull_rule="mesh_5e")
        with self.assertRaisesRegex(ValueError, "source cull rule"):
            self.run_prepare(source_render_states=True, cull_rule="none")


def _objects(raw):
    return {(obj.assets_file.name, obj.path_id): sha256(obj.get_raw_data()).digest() for obj in UnityPy.load(raw).objects}


def _materials(raw):
    result = {}
    for obj in UnityPy.load(raw).objects:
        if obj.type.name == "Material":
            tree = obj.read_typetree()
            ref = tree["m_Shader"]
            shader = None if ref["m_FileID"] else obj.assets_file.objects[ref["m_PathID"]].read_typetree()
            result[tree["m_Name"]] = (tree, shader)
    return result


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK to a folder with the Android stage.unity3d, "
                             "stage-shader.unity3d and laser-shader.unity3d templates.")
class StockStageCullTests(unittest.TestCase):
    CULLS = {"lit_mt": "none", "mark_mt": "back", "ray_mt": "none", "shadow_mt": "none", "dot_mt": "back",
             "plain_mt": "back"}

    @classmethod
    def setUpClass(cls):
        cls.raw, cls.plan, cls.sources, cls.template = stock_stage()
        stage = stage_of(_STATES, emission={"lit_mt", "mark_mt"})
        cls.cull_plan = plan_source_render_states(_STATES, stage, cull_rule="mesh_5e", draw_cull=draw_cull(cls.CULLS))
        cls.generic, cls.generic_receipt = bind_source_render_states(cls.raw, cls.plan, cls.sources, cls.template)
        cls.written, cls.receipt = bind_source_render_states(cls.raw, cls.cull_plan, cls.sources, cls.template)

    def test_bindings(self):
        materials = _materials(self.written)
        names = {name: shader["m_ParsedForm"]["m_Name"] for name, (_, shader) in materials.items() if shader}
        self.assertEqual(names["lit_mt"], EMISSION_TWO_SIDED)
        self.assertEqual(names["mark_mt"], EMISSION_CUTOUT)
        for name in ("ray_mt", "shadow_mt", "dot_mt", "plain_mt"):
            floats = dict(materials[name][0]["m_SavedProperties"]["m_Floats"])
            self.assertEqual(floats["_Cull"], CULL_OFF if self.CULLS[name] == "none" else CULL_BACK, name)
        self.assertEqual(self.receipt["cullRule"], "mesh_5e")
        self.assertEqual(self.receipt["shaders"][EMISSION_TWO_SIDED]["programs"], 0)
        self.assertEqual({name: row["cull"] for name, row in self.receipt["materials"].items()}, self.CULLS)

    def test_two_sided_copy_differs_only_in_name_and_pass_culling(self):
        materials = _materials(self.written)
        copy = json.loads(json.dumps(materials["lit_mt"][1], default=list))
        original, = [obj for obj in UnityPy.load(self.written).objects
                     if obj.type.name == "Shader" and obj.peek_name() == EMISSION]
        original = json.loads(json.dumps(original.read_typetree(), default=list))
        passes = [item for group in copy["m_ParsedForm"]["m_SubShaders"] for item in group["m_Passes"]]
        self.assertTrue(passes)
        self.assertTrue(all(item["m_State"]["culling"] == {"val": 0.0, "name": "<noninit>"} for item in passes))
        for item in passes:
            item["m_State"]["culling"] = {"val": 2.0, "name": "<noninit>"}
        copy["m_Name"] = copy["m_ParsedForm"]["m_Name"] = EMISSION
        self.assertEqual(copy, original)

    def test_only_the_culled_materials_and_one_shader_differ_from_the_generic_binding(self):
        generic, written = _objects(self.generic), _objects(self.written)
        changed = sorted(key for key in generic if generic[key] != written.get(key))
        added = sorted(written.keys() - generic.keys())
        names = {(obj.assets_file.name, obj.path_id): obj.peek_name() for obj in UnityPy.load(self.written).objects}
        self.assertEqual(sorted(names[key] for key in changed), ["lit_mt", "ray_mt", "shadow_mt"])
        self.assertEqual([names[key] for key in added], [EMISSION_TWO_SIDED])
        self.assertEqual(self.receipt["shaders"].keys() - self.generic_receipt["shaders"].keys(), {EMISSION_TWO_SIDED})
        for label, row in self.generic_receipt["shaders"].items():
            self.assertEqual(self.receipt["shaders"][label], row)

    def test_generic_binding_is_unchanged_by_an_explicit_generic_plan(self):
        stage = stage_of(_STATES, emission={"lit_mt", "mark_mt"})
        plan = plan_source_render_states(_STATES, stage, cull_rule="generic")
        self.assertEqual(plan, self.plan)
        written, receipt = bind_source_render_states(self.raw, plan, self.sources, self.template)
        self.assertEqual((written, receipt), (self.generic, self.generic_receipt))

    def test_two_sided_tree_refuses_other_shaders(self):
        cutout, = [obj for obj in UnityPy.load(self.written).objects
                   if obj.type.name == "Shader" and obj.peek_name() == EMISSION_CUTOUT]
        with self.assertRaisesRegex(ValueError, "local StageEmission"):
            emission_two_sided_tree(cutout)


_ST011_INPUTS = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")


@unittest.skipUnless(_ST011_INPUTS, "Set ELICHIKA_TEST_ST011_INPUTS to a folder with st011.pac (and SIFAC_TOOLS_DIR).")
class St011CullPlanTest(unittest.TestCase):
    """R18 D1c uv C16: syanderia_mt and candle_mt move to the two-sided copy, candleflare_mt takes _Cull 0, the other
    24 materials keep Back."""

    def test_plan(self):
        members = sifac_stage_source.read_model_members(Path(_ST011_INPUTS) / "st011.pac")
        out = sifac_stage_cull.read_draw_cull(members["bml"])
        self.assertEqual(sum(row["cull"] == "none" for row in out["draws"]), 39)
        self.assertEqual(sum(row["cull"] == "back" for row in out["draws"]), 47)
        plan = plan_source_render_states(ST011, stage_of(ST011), cull_rule="mesh_5e", draw_cull=out)
        rows = plan["materials"]
        none = {name: (row["realization"], row["cullSource"]["draws"]) for name, row in rows.items()
                if row["cull"] == "none"}
        self.assertEqual(none, {"candle_mt": ("emission", 7), "candleflare_mt": ("builtinUnlit", 25),
                                "syanderia_mt": ("emission", 7)})
        self.assertEqual(sum(row["cull"] == "back" for row in rows.values()), 24)
        self.assertEqual(sorted(row["cullSource"]["mesh5e"] for row in rows.values() if row["cull"] == "none"), [1, 1, 1])


if __name__ == "__main__":
    unittest.main()
