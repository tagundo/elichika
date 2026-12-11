"""Source materials take the MATE texcoord transform and wrap only when asked (adapter A10b, gap C19)."""

from hashlib import sha256
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

import UnityPy
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_material_blend import _rewrite_programs, bind_source_render_states
from stage_material_uv import (ANIMATED_RULE, CONSUMER_RULE, SCHEMA, bind_source_uv_transforms,
                               plan_source_uv_transforms, shader_consumer)
from stage_shader_emission import _replace_program_code
import test_stage_material_blend as blend_tests
from test_stage_material_blend import _NAMES, _STOCK, ST011, stage_of, stock_stage
from webtools.core import sifac_stage_source, sifac_stage_uv


IDENTITY = {"uvOffset": [0.0, 0.0], "uvScale": [1.0, 1.0], "wrap": [0, 0]}
LINE = b"vs_TEXCOORD0.xy = in_TEXCOORD0.xy * _MainTex_ST.xy + _MainTex_ST.zw;"


def mate_uv(rows):
    """A read_mate_uv result: {name: (offset, scale, wrap)} rows, identity for a missing field."""
    return {"rule": sifac_stage_uv.RULE, "wrapRule": sifac_stage_uv.WRAP_RULE,
            "materials": {name: {"payload": 0, **IDENTITY, **row} for name, row in rows.items()}}


def offset_curve(material, axis="x"):
    return {"material": material, "property": f"_MainTex.offset.{axis}", "keys": [[0., 0.]]}


class PlanTests(unittest.TestCase):
    def test_rows(self):
        stage = stage_of({"a": ST011["yuka_side_aka"], "b": ST011["kabe_mt"]})
        plan = plan_source_uv_transforms(mate_uv({"a": {"uvOffset": [-0.0, 0.0], "uvScale": [3.0, 3.0]},
                                                  "b": {"uvOffset": [0.25, 0.1], "wrap": [1, 4]}}), stage)
        self.assertEqual((plan["schema"], plan["slot"], plan["consumerRule"], plan["animatedRule"]),
                         (SCHEMA, "_MainTex", CONSUMER_RULE, ANIMATED_RULE))
        self.assertEqual((plan["rule"], plan["wrapRule"]), (sifac_stage_uv.RULE, sifac_stage_uv.WRAP_RULE))
        a, b = plan["materials"]["a"], plan["materials"]["b"]
        self.assertEqual((a["mScale"], a["mOffset"], a["wrap"], a["wrapMode"], a["identity"]),
                         ([3.0, 3.0], [0.0, 0.0], ["Repeat", "Repeat"], [0, 0], False))
        self.assertEqual((b["mScale"], b["mOffset"][0], b["wrap"], b["wrapMode"], b["identity"]),
                         ([1.0, 1.0], 0.25, ["Clamp", "Mirror"], [1, 2], False))
        self.assertAlmostEqual(b["mOffset"][1], -0.1, places=7)
        self.assertEqual((a["uvOffset"], a["uvScale"], a["wrapIndex"]), ([-0.0, 0.0], [3.0, 3.0], [0, 0]))

    def test_identity_rows(self):
        stage = stage_of({"a": ST011["kabe_mt"]})
        row = plan_source_uv_transforms(mate_uv({"a": {"uvOffset": [-0.0, -0.0]}}), stage)["materials"]["a"]
        self.assertEqual((row["mScale"], row["mOffset"], row["identity"]), ([1.0, 1.0], [0.0, 0.0], True))

    def test_animated_offsets_need_unit_scale(self):
        stage = stage_of({"ray": ST011["godray01_mt"], "a": ST011["yuka_side_aka"]})
        rows = {"ray": {"uvOffset": [0.5, 0.0]}, "a": {"uvScale": [3.0, 3.0]}}
        plan = plan_source_uv_transforms(mate_uv(rows), stage, [offset_curve("ray"), offset_curve("ray", "y")])
        self.assertEqual(plan["materials"]["ray"]["animatedOffset"], ["_MainTex.offset.x", "_MainTex.offset.y"])
        self.assertEqual(plan["materials"]["ray"]["mOffset"], [0.5, 0.0])
        self.assertNotIn("animatedOffset", plan["materials"]["a"])
        with self.assertRaisesRegex(ValueError, "animated texcoord offset of 'a'.*not implemented"):
            plan_source_uv_transforms(mate_uv(rows), stage, [offset_curve("a")])
        # colour curves do not count
        plan = plan_source_uv_transforms(mate_uv(rows), stage, [{"material": "a", "property": "_TintColor.a"}])
        self.assertNotIn("animatedOffset", plan["materials"]["a"])

    def test_refusals(self):
        stage = stage_of({"a": ST011["kabe_mt"], "b": ST011["akanuno_mt"]})
        with self.assertRaisesRegex(ValueError, r"\['b'\] have no source MATE"):
            plan_source_uv_transforms(mate_uv({"a": {}}), stage)
        for row in ({"wrap": [3, 0]}, {"wrap": [0, 5]}, {"wrap": [6, 6]}, {"wrap": [7, 0]}):
            with self.assertRaisesRegex(ValueError, "no decoded Unity equivalent"):
                plan_source_uv_transforms(mate_uv({"a": row, "b": {}}), stage)
        with self.assertRaisesRegex(ValueError, "finite"):
            plan_source_uv_transforms(mate_uv({"a": {"uvScale": [float("nan"), 1.0]}, "b": {}}), stage)
        known = {**stage, "sourceMaterialEmission": {**stage["sourceMaterialEmission"],
                                                     "a": {"uvOffset": [0.0, 0.0], "uvScale": [2.0, 2.0]}}}
        with self.assertRaisesRegex(ValueError, "disagrees with the emission reader"):
            plan_source_uv_transforms(mate_uv({"a": {}, "b": {}}), known)
        same = {**stage, "sourceMaterialEmission": {**stage["sourceMaterialEmission"],
                                                    "a": {"uvOffset": [0.0, 0.0], "uvScale": [1.0, 1.0]}}}
        self.assertTrue(plan_source_uv_transforms(mate_uv({"a": {}, "b": {}}), same)["materials"]["a"]["identity"])


class ProgramUvTests(unittest.TestCase):
    """r21 M10-M12 (sifac_stage_uv.UV_PROGRAM_RULE): the MATE offset and scale count only where the material's MAD
    vertex program reads them."""

    PROGRAMS = {"fur": "fur_simple-0", "monitor": "ll3monitor", "water": "water", "model": "ll3model-000",
                "builtin": None}

    def stage(self, programs):
        stage = stage_of({name: ST011["kabe_mt"] for name in programs})
        for name, program in programs.items():
            stage["sourceMaterialEmission"][name]["madPrograms"] = (
                [] if program is None else [{"kind": "vertex", "shader": program},
                                            {"kind": "fragment", "shader": "x-0"}])
        return stage

    def test_the_vertex_program_decides_which_mate_components_apply(self):
        rows = {name: {"uvOffset": [0.25, 0.5], "uvScale": [8.0, 8.0]} for name in self.PROGRAMS}
        plan = plan_source_uv_transforms(mate_uv(rows), self.stage(self.PROGRAMS))
        self.assertEqual(plan["programRule"], sifac_stage_uv.UV_PROGRAM_RULE)
        got = {name: (row["mScale"], row["mOffset"], row["programUv"]["ignored"], row["programUv"]["decoded"])
               for name, row in plan["materials"].items()}
        full = sifac_stage_uv.main_tex_st([0.25, 0.5], [8.0, 8.0])
        offset = sifac_stage_uv.main_tex_st([0.25, 0.5], [1.0, 1.0])
        self.assertEqual(got, {"fur": ([1.0, 1.0], [0.0, 0.0], ["offset", "scale"], True),
                               "monitor": (offset["scale"], offset["offset"], ["scale"], True),
                               "water": (offset["scale"], offset["offset"], ["scale"], True),
                               "model": (full["scale"], full["offset"], [], True),
                               "builtin": (full["scale"], full["offset"], [], False)})
        # st008 s08_BGyuka_mt (fur_simple-0) keeps its UVs: its MATE scale 8 is never read.
        self.assertTrue(plan["materials"]["fur"]["identity"])
        self.assertEqual(plan["materials"]["fur"]["uvScale"], [8.0, 8.0])

    def test_a_record_program_uv_wins_and_no_program_keeps_the_previous_plan(self):
        rows = {"a": {"uvOffset": [0.25, 0.5], "uvScale": [8.0, 8.0],
                      "programUv": sifac_stage_uv.program_uv([0.25, 0.5], [8.0, 8.0], "fur_simple-0")},
                "b": {"uvScale": [3.0, 3.0]}}
        stage = self.stage({"a": "ll3model-000", "b": "ll3model-000"})
        del stage["sourceMaterialEmission"]["b"]["madPrograms"]
        plan = plan_source_uv_transforms(mate_uv(rows), stage)
        self.assertTrue(plan["materials"]["a"]["identity"])
        self.assertEqual(plan["materials"]["a"]["programUv"]["vertexProgram"], "fur_simple-0")
        self.assertEqual((plan["materials"]["b"]["mScale"], "programUv" in plan["materials"]["b"]),
                         ([3.0, 3.0], False))
        with self.assertRaisesRegex(ValueError, "is not decoded"):
            plan_source_uv_transforms(mate_uv(rows), self.stage({"a": "ll3model-000", "b": "custom-9"}))


class PrepareStageUvTests(unittest.TestCase):
    """prepare_stage reads the MATE transform and binds only with uv_transform="mate" (stand-ins elsewhere)."""

    @staticmethod
    def stand_in(data, **kwargs):
        plan = kwargs["plan"]
        return data + b"+uv", {**{key: plan[key] for key in ("schema", "rule", "wrapRule", "consumerRule",
                                                              "animatedRule", "slot", "materials")},
                               "changedMaterials": [], "changedTextures": []}

    def run_prepare(self, binder=None, **options):
        helper = blend_tests.PrepareStageOptionTests("test_default_never_reads_render_states_or_binds")
        with patch.object(sifac_stage_source, "read_model_members",
                          return_value={"bml": b"BML", "mad": b"", "model": "m", "sha256": "0" * 64}) as members, \
                patch.object(sifac_stage_uv, "read_mate_uv",
                             return_value=mate_uv({"godray01_mt": {"uvScale": [2.0, 3.0]}})) as reader, \
                patch("stage_material_uv.bind_source_uv_transforms",
                      MagicMock(side_effect=binder or self.stand_in)) as bind:
            result = helper.run_prepare(**options)
        return result, members, reader, bind

    def test_default_never_reads_or_binds(self):
        ((data, _, receipt), _, _), members, reader, bind = self.run_prepare()
        self.assertEqual(data, b"editor")
        self.assertNotIn("sourceUvTransforms", receipt)
        for mock in (members, reader, bind):
            mock.assert_not_called()
        ((data, _, receipt), _, _), members, reader, bind = self.run_prepare(source_render_states=True)
        self.assertEqual(data, b"editor+blend")
        for mock in (members, reader, bind):
            mock.assert_not_called()

    def test_mate_binds_after_the_render_states(self):
        ((data, _, receipt), _, _), members, reader, bind = self.run_prepare(source_render_states=True,
                                                                             uv_transform="mate")
        self.assertEqual(data, b"editor+blend+uv")
        reader.assert_called_once_with(b"BML")
        self.assertEqual(members.call_args.kwargs, {"expected_sha256": "0" * 64})
        row = receipt["sourceUvTransforms"]["materials"]["godray01_mt"]
        self.assertEqual((row["mScale"], row["identity"]), ([2.0, 3.0], False))
        self.assertIs(bind.call_args.kwargs["plan"]["materials"]["godray01_mt"], row)
        ((data, _, _), _, _), _, _, _ = self.run_prepare(uv_transform="mate")
        self.assertEqual(data, b"editor+uv")

    def test_standalone_gets_the_same_plan(self):
        ((data, _, receipt), _, written), _, _, bind = self.run_prepare(standalone=True, uv_transform="mate")
        self.assertEqual((data, written), (b"editor+uv", b"editor+uv"))
        first, second = (call.kwargs["plan"] for call in bind.call_args_list)
        self.assertIs(first, second)

    def test_diverging_standalone_is_rejected(self):
        results = iter([["a"], ["b"]])

        def diverging(data, **kwargs):
            data, receipt = self.stand_in(data, **kwargs)
            return data, {**receipt, "changedMaterials": next(results)}
        with self.assertRaisesRegex(ValueError, "source texcoord transforms diverged"):
            self.run_prepare(standalone=True, binder=diverging, uv_transform="mate")

    def test_unknown_rule_is_refused(self):
        with self.assertRaisesRegex(ValueError, "texcoord transform rule"):
            self.run_prepare(uv_transform="scale")


def _objects(raw):
    return {(obj.assets_file.name, obj.path_id): sha256(obj.get_raw_data()).digest() for obj in UnityPy.load(raw).objects}


def _state(raw):
    """{material: (shader name, _MainTex scale, offset, texture name, wrap)} for materials with a local _MainTex."""
    out = {}
    for obj in UnityPy.load(raw).objects:
        if obj.type.name != "Material":
            continue
        tree = obj.read_typetree()
        ref = tree["m_Shader"]
        shader = None if ref["m_FileID"] else obj.assets_file.objects[ref["m_PathID"]].peek_name()
        main = dict(tree["m_SavedProperties"]["m_TexEnvs"]).get("_MainTex")
        if main is None or main["m_Texture"]["m_FileID"] or main["m_Texture"]["m_PathID"] not in obj.assets_file.objects:
            continue
        texture = obj.assets_file.objects[main["m_Texture"]["m_PathID"]].read_typetree()
        settings = texture["m_TextureSettings"]
        out[tree["m_Name"]] = (shader, [main["m_Scale"]["x"], main["m_Scale"]["y"]],
                               [main["m_Offset"]["x"], main["m_Offset"]["y"]], texture["m_Name"],
                               [settings["m_WrapU"], settings["m_WrapV"]])
    return out


class _Shader:
    """A stand-in Shader object around a rewritten tree (for consumer refusals)."""

    def __init__(self, tree, name):
        self.tree, self.name = tree, name

    def read_typetree(self, check_read=True):
        return self.tree

    def peek_name(self):
        return self.name


def _rewritten(shader, old, new):
    tree = shader.read_typetree(check_read=True)
    blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])

    def rewrite(raw):
        reader = EndianBinaryReader(raw, endian="<")
        variant = ShaderSubProgram(reader)
        code = variant.m_ProgramCode
        if not code or old not in code:
            return raw
        return _replace_program_code(raw, reader, variant, code.replace(old, new))
    updated, _ = _rewrite_programs(blob, rewrite)
    packed = CompressionHelper.compress_lz4(updated)
    tree = {**tree, "compressedBlob": list(packed), "compressedLengths": [len(packed)],
            "decompressedLengths": [len(updated)]}
    return _Shader(tree, shader.peek_name())


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK to a folder with the Android stage.unity3d, "
                             "stage-shader.unity3d and laser-shader.unity3d templates.")
class StockStageUvTests(unittest.TestCase):
    """The stock-template stage of the A6 tests: six materials on one 4x4 texture; lit_mt / mark_mt on StageEmission
    (and its cutout copy after binding), the other four on the builtin unlit programs after binding."""

    @classmethod
    def setUpClass(cls):
        cls.unbound, cls.blend_plan, cls.sources, cls.template = stock_stage()
        cls.raw, _ = bind_source_render_states(cls.unbound, cls.blend_plan, cls.sources, cls.template)
        cls.stage = stage_of({name: ST011["kabe_mt"] for name in _NAMES})

    def plan(self, rows):
        return plan_source_uv_transforms(mate_uv({name: rows.get(name, {}) for name in _NAMES}), self.stage)

    def test_identity_plan_returns_the_input_bytes(self):
        written, receipt = bind_source_uv_transforms(self.raw, self.plan({}))
        self.assertIs(written, self.raw)
        self.assertEqual((receipt["changedMaterials"], receipt["changedTextures"], receipt["consumers"]), ([], [], {}))
        self.assertEqual(set(receipt["bindings"]), set(_NAMES))
        self.assertFalse(any(row["changed"] for row in receipt["bindings"].values()))

    def test_scale_on_a_stage_emission_material(self):
        plan = self.plan({"lit_mt": {"uvOffset": [-0.0, 0.0], "uvScale": [3.0, 3.0]}})
        written, receipt = bind_source_uv_transforms(self.raw, plan)
        before, after = _state(self.raw), _state(written)
        self.assertEqual(after["lit_mt"][1:3], ([3.0, 3.0], [0.0, 0.0]))
        self.assertEqual({name: row for name, row in after.items() if name != "lit_mt"},
                         {name: row for name, row in before.items() if name != "lit_mt"})
        self.assertEqual(after["lit_mt"][0], before["lit_mt"][0])
        old, new = _objects(self.raw), _objects(written)
        names = {(obj.assets_file.name, obj.path_id): obj.peek_name() for obj in UnityPy.load(written).objects}
        self.assertEqual(old.keys(), new.keys())
        self.assertEqual([names[key] for key in old if old[key] != new[key]], ["lit_mt"])
        self.assertEqual((receipt["changedMaterials"], receipt["changedTextures"]), (["lit_mt"], []))
        consumer, = receipt["consumers"].values()
        self.assertEqual(list(receipt["consumers"]), ["Elichika/StageEmission"])
        self.assertGreater(consumer["sampling"], 0)
        self.assertEqual(consumer["varyings"], ["vs_TEXCOORD0", "vs_TEXCOORD1"])
        self.assertEqual(receipt["bindings"]["lit_mt"], {"texture": "StageTexture0", "shader": "Elichika/StageEmission",
                                                         "changed": True})
        self.assertEqual(receipt["unchangedObjects"], len(old) - 1)
        # idempotent: a second pass changes nothing
        again, second = bind_source_uv_transforms(written, plan)
        self.assertIs(again, written)
        self.assertEqual(second["changedMaterials"], [])

    def test_offset_on_builtin_and_cutout_materials(self):
        plan = self.plan({"ray_mt": {"uvOffset": [0.25, 0.5], "uvScale": [2.0, 1.0]},
                          "mark_mt": {"uvScale": [1.0, 4.0]}})
        written, receipt = bind_source_uv_transforms(self.raw, plan)
        after = _state(written)
        self.assertEqual(after["ray_mt"][1:3], ([2.0, 1.0], [0.5, -0.5]))
        self.assertEqual(after["mark_mt"][1:3], ([1.0, 4.0], [0.0, 0.0]))
        self.assertEqual(sorted(receipt["consumers"]), ["Elichika/SIFACBuiltinUnlit", "Elichika/StageEmissionCutout"])

    def test_wrap(self):
        everyone = {name: {"wrap": [1, 4]} for name in _NAMES}
        written, receipt = bind_source_uv_transforms(self.raw, self.plan(everyone))
        after = _state(written)
        self.assertEqual({tuple(after[name][4]) for name in _NAMES}, {(1, 2)})
        self.assertEqual({tuple(row[4]) for name, row in after.items() if name not in _NAMES}, {(0, 0)})
        self.assertEqual((receipt["changedMaterials"], receipt["changedTextures"]), ([], ["StageTexture0"]))
        old, new = _objects(self.raw), _objects(written)
        self.assertEqual(sum(old[key] != new[key] for key in old), 1)
        with self.assertRaisesRegex(ValueError, "share the texture 'StageTexture0' but need different wraps"):
            bind_source_uv_transforms(self.raw, self.plan({"lit_mt": {"wrap": [1, 1]}}))

    def test_external_and_unbound_shaders_are_refused(self):
        # before the render-state binding the program-less materials use the template's external shader
        with self.assertRaisesRegex(ValueError, "'ray_mt' with a texcoord transform is not on a local stage shader"):
            bind_source_uv_transforms(self.unbound, self.plan({"ray_mt": {"uvScale": [3.0, 3.0]}}))
        with self.assertRaisesRegex(ValueError, "no imported stage material"):
            bind_source_uv_transforms(self.raw, {**self.plan({}), "materials": {
                **self.plan({})["materials"], "ghost_mt": self.plan({})["materials"]["lit_mt"]}})

    def test_consumer_check(self):
        env = UnityPy.load(self.raw)
        shader, = [obj for obj in env.objects if obj.type.name == "Shader" and obj.peek_name() == "Elichika/StageEmission"]
        out = shader_consumer(shader)
        self.assertEqual(out["shader"], "Elichika/StageEmission")
        self.assertGreater(out["programs"], out["sampling"] - 1)
        with self.assertRaisesRegex(ValueError, "without the _MainTex_ST texcoord transform"):
            shader_consumer(_rewritten(shader, LINE, b"vs_TEXCOORD0.xy = in_TEXCOORD0.xy;"))
        with self.assertRaisesRegex(ValueError, "without the _MainTex_ST texcoord transform"):
            shader_consumer(_rewritten(shader, LINE, LINE + b"\n    vs_TEXCOORD0.x = 0.0;"))
        with self.assertRaisesRegex(ValueError, "other than as a texture"):
            shader_consumer(_rewritten(shader, b"texture(_MainTex, vs_TEXCOORD0.xy",
                                       b"textureLod(_MainTex, vs_TEXCOORD0.xy, 0.0"))


_ST011_INPUTS = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")


@unittest.skipUnless(_ST011_INPUTS, "Set ELICHIKA_TEST_ST011_INPUTS to a folder with st011.pac (and SIFAC_TOOLS_DIR).")
class St011UvPlanTest(unittest.TestCase):
    """R18 D1c c19: only yuka_side_aka takes a transform, _MainTex (3, 3) / (0, 0); every wrap is Repeat; godray01_mt's
    animated offset (code 4) has scale 1."""

    def test_plan(self):
        pac = Path(_ST011_INPUTS) / "st011.pac"
        members = sifac_stage_source.read_model_members(pac)
        out = sifac_stage_uv.read_mate_uv(members["bml"])
        names = sorted(out["materials"])
        stage = {"hierarchy": {"materials": [{"name": name} for name in names]}, "sourceMaterialEmission": {}}
        plan = plan_source_uv_transforms(out, stage, [offset_curve("godray01_mt")])
        rows = plan["materials"]
        self.assertEqual(len(rows), 27)
        self.assertEqual([name for name, row in rows.items() if not row["identity"]], ["yuka_side_aka"])
        self.assertEqual((rows["yuka_side_aka"]["mScale"], rows["yuka_side_aka"]["mOffset"]), ([3.0, 3.0], [0.0, 0.0]))
        self.assertEqual({tuple(row["wrap"]) for row in rows.values()}, {("Repeat", "Repeat")})
        self.assertEqual(rows["godray01_mt"]["animatedOffset"], ["_MainTex.offset.x"])


if __name__ == "__main__":
    unittest.main()
