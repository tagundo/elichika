"""Every list-1 source material takes its MAD priority render queue only when asked (adapter A7 v2)."""

from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image
import UnityPy

import sifac_0540_stage
from sifac_0540_stage import prepare_stage
from stage_material_order import RULE, bind_source_draw_order, depth_state, plan_source_draw_order
from test_stage_material_blend import ST011, mad_state, stage_of
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


# DECISIONS section 5: the exact queue table (every other list-1 material is 2000; the cards are list 2).
SECTION_5 = {"yuka_center_ao": 2004, "kaidan_mt": 2004, "yuka_side_aka": 2006, "hashira_mt": 2007,
             "dairiseki_mt": 2008, "kabe_mt": 2008}
CARDS = {"candleflare_mt": 2, "godray01_mt": 2, "stendgrass_ray_mt": 2}


class PlanTests(unittest.TestCase):
    def test_st011_queue_table(self):
        plan = plan_source_draw_order(ST011, list(ST011))
        queues = {name: row["queue"] for name, row in plan["materials"].items()}
        self.assertEqual({name: queue for name, queue in queues.items() if queue != 2000}, SECTION_5)
        self.assertEqual(len(queues), 24)
        for name in ("yuka_line_mt", "shadow_mt", "yuka_mark_mt", "kaidan_mark_mt", "stndgrass_mt", "sky_mt", "candle_mt"):
            self.assertEqual(queues[name], 2000, name)
        self.assertEqual(plan["otherLists"], CARDS)
        self.assertEqual((plan["rule"], plan["absent"]), (RULE, []))
        self.assertEqual(plan["materials"]["yuka_side_aka"], {"priority": 134, "w2": 0x20, "queue": 2006})
        # The crest and the shadow (2000) draw before yuka_side_aka (2006), as in the source sort key. (The section 5
        # check itself, as amended by R18 D1b: the crest is visible; shadow_mt is discarded as in source by its alpha
        # test, see test_stage_material_blend.St011AlphaTestCoverageTest.)
        self.assertLess(queues["yuka_mark_mt"], queues["yuka_side_aka"])
        self.assertLess(queues["shadow_mt"], queues["yuka_side_aka"])

    def test_priority_needs_w2_bit_0x20_and_lists_2_3_are_left_alone(self):
        states = {"plain_mt": mad_state(0, 0xe1, 0xf6, [140, 1, 127, 6]),
                  "low_mt": mad_state(0x20, 0xe1, 0xf6, [120, 1, 127, 6]),
                  "list3_mt": mad_state(1, 0xf5, 0xe2, [150, 2, 127, 6], 0, 3),
                  "gone_mt": mad_state(0x20, 0xe1, 0xf6, [130, 1, 127, 6])}
        plan = plan_source_draw_order(states, ["plain_mt", "low_mt", "list3_mt", "other_mt"])
        self.assertEqual({name: row["queue"] for name, row in plan["materials"].items()}, {"plain_mt": 2000, "low_mt": 1992})
        self.assertEqual((plan["otherLists"], plan["absent"]), ({"list3_mt": 3}, ["gone_mt"]))

    def test_nothing_to_order_returns_the_input_object(self):
        raw = b"not loaded"
        plan = plan_source_draw_order({"godray01_mt": ST011["godray01_mt"]}, ["godray01_mt"])
        result, receipt = bind_source_draw_order(raw, plan)
        self.assertIs(result, raw)
        self.assertEqual(receipt, {"rule": RULE, "materials": {}, "otherLists": {"godray01_mt": 2}, "absent": []})


def _shader_object(states, props=()):
    shader = MagicMock()
    shader.type.name = "Shader"
    shader.data = None
    shader.read_typetree.return_value = {"m_ParsedForm": {"m_Name": "Elichika/StageEmission", "m_SubShaders": [
        {"m_Passes": [{"m_State": value} for value in states]}],
        "m_PropInfo": {"m_Props": [{"m_Name": name, "m_DefValue[0]": value} for name, value in props]}}}
    material = MagicMock()
    material.assets_file.objects = {7: shader}
    return material


def _depth(z_test=4., factor=0., units=0., z_write=1., test_name="<noninit>", write_name="<noninit>"):
    return {"zTest": {"val": z_test, "name": test_name}, "zWrite": {"val": z_write, "name": write_name},
            "offsetFactor": {"val": factor, "name": "<noninit>"}, "offsetUnits": {"val": units, "name": "<noninit>"}}


def _tree(floats=(), file_id=0):
    return {"m_Shader": {"m_FileID": file_id, "m_PathID": 7}, "m_SavedProperties": {"m_Floats": list(floats)}}


class DepthStateTests(unittest.TestCase):
    def test_local_shader_must_be_lequal_without_offset(self):
        state = depth_state(_shader_object([_depth(write_name="_ZWrite"), _depth()]), _tree([("_ZWrite", 1.)]))
        self.assertEqual(state, {"shader": "Elichika/StageEmission", "zTest": "LEqual", "zWrite": [1.], "offset": 0})
        for bad in (_depth(z_test=2.), _depth(units=-1.), _depth(factor=-1.)):
            with self.assertRaisesRegex(ValueError, "ZTest LEqual without depth offset"):
                depth_state(_shader_object([_depth(), bad]), _tree())

    def test_property_driven_state_reads_the_material_float_or_the_default(self):
        material = _shader_object([_depth(test_name="_ZTest", write_name="_ZWrite")], props=[("_ZTest", 4.), ("_ZWrite", 1.)])
        self.assertEqual(depth_state(material, _tree([("_ZWrite", 0.)]))["zWrite"], [0.])
        self.assertEqual(depth_state(material, _tree())["zWrite"], [1.])
        with self.assertRaisesRegex(ValueError, "ZTest LEqual"):
            depth_state(material, _tree([("_ZTest", 8.)]))

    def test_external_shader_is_not_read(self):
        material = _shader_object([_depth(z_test=2.)])
        self.assertIsNone(depth_state(material, _tree(file_id=1)))
        material.assets_file.objects[7].read_typetree.assert_not_called()


class PrepareStageOptionTests(unittest.TestCase):
    """prepare_stage plans from the source and binds both stages only with the option (stand-ins elsewhere)."""

    @staticmethod
    def stand_in_binder(data, plan):
        return data + b"+order", {**{key: plan[key] for key in ("rule", "materials", "otherLists", "absent")},
                                  "depthState": {name: "local" for name in plan["materials"]}, "unchangedObjects": 1}

    def run_prepare(self, standalone=False, binder=None, **options):
        calls = {}
        stage = {"sha256": "0" * 64, **stage_of(ST011), "sourceCues": [], "motionTakes": [], "materialTakes": []}
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "common/laserbeam1.btx", "stage.btlb", "stock.unity3d"):
                (root / name).write_bytes(name.encode())

            def stub(owner, name, value=None, **kwargs):
                mock = stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))
                calls[name] = mock
                return mock

            stub(sifac_stage_source, "load_native", stage)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"})
            stub(sifac_stage_source, "read_motion_entries", [])  # CLIP_LOOKUP_DEFAULT_RULE
            stub(sifac_stage_source, "read_material_render_states", ST011)
            stub(sifac_stage_program, "score_clock", (0., []))
            stub(sifac_stage_program, "compile_cues", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", {})
            stub(sifac_native_stage, "build_motion_curves", [])
            stub(sifac_stage_material_motion, "compile_native_material_curves", [])
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": []})
            stub(sifac_native_laser, "decode_texture", {"sourceSha256": "b" * 64})
            stub(sifac_0540_stage, "add_laser_meshes", side_effect=lambda stage, lasers, texture: (stage, lasers))
            stub(sifac_0540_stage, "_template", "template")
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)  # the stand-in timeline bytes are no BTLB
            stub(sifac_0540_stage, "replace_sifac_stage", (b"stage", {"draws": 1, "vertices": 3, "triangles": 1}))
            calls["binder"] = stack.enter_context(patch("stage_material_order.bind_source_draw_order", MagicMock(
                side_effect=binder or self.stand_in_binder)))
            calls["blender"] = stack.enter_context(patch("stage_material_blend.bind_source_render_states", MagicMock(
                side_effect=lambda data, **kwargs: (data + b"+blend", {key: kwargs["plan"][key] for key in
                                                                     ("schema", "rule", "cull", "materials")}))))
            output = root / "standalone" if standalone else None
            result = prepare_stage(root, root / "stock.unity3d", root / "s", root / "c", root / "l", stage_pac=root / "x.pac",
                                   stage_timeline_path=root / "stage.btlb", score_path=root / "score", duration=9.,
                                   standalone_output=output, **options)
            written = (output / "stage.unity3d").read_bytes() if standalone else None
        return result, calls, written

    def test_default_never_reads_render_states_or_orders(self):
        (data, _, receipt), calls, _ = self.run_prepare()
        self.assertEqual(data, b"stage")
        self.assertNotIn("sourceDrawOrder", receipt)
        calls["read_material_render_states"].assert_not_called()
        calls["binder"].assert_not_called()
        calls["blender"].assert_not_called()

    def test_option_orders_the_editor_stage_from_the_source_plan(self):
        (data, _, receipt), calls, _ = self.run_prepare(source_draw_order=True)
        self.assertEqual(data, b"stage+order")
        calls["read_material_render_states"].assert_called_once()
        calls["blender"].assert_not_called()
        plan = calls["binder"].call_args.kwargs["plan"]
        self.assertEqual({name: row["queue"] for name, row in plan["materials"].items() if row["queue"] != 2000}, SECTION_5)
        self.assertEqual(receipt["sourceDrawOrder"]["materials"], plan["materials"])

    def test_option_orders_the_standalone_stage_with_the_same_plan(self):
        (data, _, receipt), calls, written = self.run_prepare(standalone=True, source_draw_order=True)
        self.assertEqual((data, written), (b"stage+order", b"stage+order"))
        first, second = (call.kwargs["plan"] for call in calls["binder"].call_args_list)
        self.assertIs(first, second)

    def test_diverging_standalone_order_is_rejected(self):
        results = iter([{"a": "local"}, {"a": "external"}])

        def diverging(data, plan):
            data, receipt = self.stand_in_binder(data, plan)
            return data, {**receipt, "depthState": next(results)}
        with self.assertRaisesRegex(ValueError, "source draw orders diverged"):
            self.run_prepare(standalone=True, binder=diverging, source_draw_order=True)

    def test_both_options_read_the_render_states_once_and_bind_before_ordering(self):
        (data, _, receipt), calls, _ = self.run_prepare(source_render_states=True, source_draw_order=True)
        self.assertEqual(data, b"stage+blend+order")
        calls["read_material_render_states"].assert_called_once()
        self.assertIn("sourceRenderStates", receipt)
        self.assertIn("sourceDrawOrder", receipt)


_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_ORDER_STOCK")
# effectiveColor: what the ModTools reader adds (ANALYSIS2 A8), here with colour2 = colour.
_LIGHTS = [{"light": {"groupMask": 1, "kind": "ambient", "color": [150, 160, 160, 255],
                      "effectiveColor": [150, 160, 160, 255]}},
           {"light": {"groupMask": 1, "kind": "directional", "direction": [0., -0.64, 0.77], "color": [255, 255, 255, 255],
                      "effectiveColor": [255, 255, 255, 255]}}]
_NAMES = ["dairiseki_mt", "yuka_side_aka", "yuka_line_mt", "yuka_center_ao", "shadow_mt", "godray01_mt", "kabe_mt"]


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_ORDER_STOCK to a folder with the Android stage.unity3d and "
                             "stage-shader.unity3d templates.")
class StockStageOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from stage_scene_hierarchy import replace_hierarchy

        folder = Path(_STOCK)
        cls.shader, = [obj for obj in UnityPy.load((folder / "stage-shader.unity3d").read_bytes()).objects
                       if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/Stage"]
        quad = {"positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]], "uv0": [[0, 0], [1, 0], [0, 1]]}
        document = {"nodes": [{"name": "Root", "parent": None,
                               "submeshes": [{**quad, "material": i} for i in range(len(_NAMES))]}],
                    "materials": [{"name": name, "texture": 0, "color": [1., 1., 1., 1.]} for name in _NAMES]}
        image = Image.new("RGBA", (4, 4), (200, 100, 50, 255))
        # shadow_mt, godray01_mt and kabe_mt stay on the external stage shader.
        emission = {name: (0., 0., 0., 1.) for name in _NAMES[:4]}
        cls.raw, _ = replace_hierarchy((folder / "stage.unity3d").read_bytes(), document, [image],
                                       emission_shader=cls.shader, emission_colors=emission, lights=_LIGHTS, specular={})
        cls.plan = plan_source_draw_order({name: ST011[name] for name in _NAMES}, _NAMES)
        cls.written, cls.receipt = bind_source_draw_order(cls.raw, cls.plan)

    @staticmethod
    def objects(raw):
        return {(obj.assets_file.name, obj.path_id): (obj.type.name, obj.peek_name(), sha256(obj.get_raw_data()).digest())
                for obj in UnityPy.load(raw).objects}

    @staticmethod
    def materials(raw):
        return {obj.peek_name(): obj.read_typetree() for obj in UnityPy.load(raw).objects if obj.type.name == "Material"}

    def test_list_1_queues_follow_section_5(self):
        materials, before = self.materials(self.written), self.materials(self.raw)
        self.assertEqual({name: materials[name]["m_CustomRenderQueue"] for name in _NAMES},
                         {"dairiseki_mt": 2008, "yuka_side_aka": 2006, "yuka_line_mt": 2000, "yuka_center_ao": 2004,
                          "shadow_mt": 2000, "godray01_mt": -1, "kabe_mt": 2008})
        self.assertEqual({before[name]["m_CustomRenderQueue"] for name in _NAMES}, {-1})
        for name in self.plan["materials"]:
            self.assertEqual({**before[name], "m_CustomRenderQueue": self.plan["materials"][name]["queue"]}, materials[name])

    def test_only_the_list_1_materials_change(self):
        old, new = self.objects(self.raw), self.objects(self.written)
        self.assertEqual(old.keys(), new.keys())
        changed = sorted(new[key][1] for key in old if old[key] != new[key])
        self.assertEqual(changed, sorted(self.plan["materials"]))
        self.assertTrue(all(old[key] == new[key] for key in old if old[key][0] in ("Mesh", "Shader", "Transform")))
        self.assertEqual(self.receipt["unchangedObjects"], len(old) - 6)

    def test_depth_state_is_read_from_local_shaders_only(self):
        local = {"shader": "Elichika/StageEmission", "zTest": "LEqual", "zWrite": [1.], "offset": 0}
        self.assertEqual(self.receipt["depthState"], {**{name: local for name in _NAMES[:4]},
                                                      "shadow_mt": "external shader (not read)",
                                                      "kabe_mt": "external shader (not read)"})

    def test_another_queue_is_refused(self):
        env = UnityPy.load(self.raw)
        material = next(obj for obj in env.objects if obj.type.name == "Material" and obj.peek_name() == "dairiseki_mt")
        tree = material.read_typetree()
        tree["m_CustomRenderQueue"] = 3000
        material.save_typetree(tree)
        with self.assertRaisesRegex(ValueError, "dairiseki_mt already has another render queue"):
            bind_source_draw_order(env.file.save(packer="lz4"), self.plan)

    def test_a_planned_queue_is_accepted_again(self):
        written, receipt = bind_source_draw_order(self.written, self.plan)
        self.assertEqual(self.materials(written), self.materials(self.written))

    def test_missing_material_is_refused(self):
        plan = {**self.plan, "materials": {**self.plan["materials"], "absent_mt": {"priority": 128, "w2": 0, "queue": 2000}}}
        with self.assertRaisesRegex(ValueError, "no imported stage material"):
            bind_source_draw_order(self.raw, plan)


if __name__ == "__main__":
    unittest.main()
