"""Coplanar opaque source layers are ordered by their MAD priority only when asked (adapter A7)."""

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
from stage_material_order import (BASE_QUEUE, _depth_state, bind_coplanar_layer_order, material_planes,
                                  plan_coplanar_layer_order)
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


def state(priority=128, flags=0, preset=1, programs=2):
    return {"programs": programs, "blendPreset": preset, "priority": priority, "flags": flags, "renderBits": 0xa1,
            "descriptor": [priority, preset, 127, 6], "index": 0}


# The two float64 node-local heights the st011 floors come out at; both store float32 bits 0x39bb5000.
HIGH, LOW = 0.00035727024078369135, 0.0003572702407836914


def quad(x, z, height=HIGH, size=1.):
    return [[x, height, z], [x + size, height, z], [x, height, z + size], [x + size, height, z + size]]


def draw(material, positions):
    return {"material": material, "positions": positions, "triangles": [[0, 1, 2], [1, 3, 2]]}


def hierarchy(nodes, names):
    return {"nodes": nodes, "materials": [{"name": name, "texture": None, "color": [1., 1., 1., 1.]} for name in names]}


# st011 mainhole (MAD w2/w7 as stored): the floors tile one plane; the names are listed out of priority order.
ST011_NAMES = ["dairiseki_mt", "yuka_side_aka", "yuka_line_mt", "yuka_center_ao", "shadow_mt", "kabe_mt", "sofaset"]
ST011_STATES = {"yuka_center_ao": state(132, 0x20), "yuka_line_mt": state(128, 0), "yuka_side_aka": state(134, 0x20),
                "dairiseki_mt": state(136, 0x20), "shadow_mt": state(128, 1, programs=0), "kabe_mt": state(136, 0x20),
                "sofaset": state(128, 0)}


def st011_hierarchy():
    walls = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]]
    parts = [draw(0, quad(0, 0)), draw(1, quad(1, 0, LOW)), draw(2, quad(2, 0)), draw(3, quad(3, 0, LOW)),
             draw(4, quad(0, 0, 0.0005)), draw(5, walls), draw(6, [[0, 0, 0], [1, 1, 0], [0, 0, 1], [2, 0, 1]])]
    return hierarchy([{"name": "Root", "parent": None, "submeshes": []},
                      {"name": "mainhole", "parent": 0, "submeshes": parts}], ST011_NAMES)


class PlanTests(unittest.TestCase):
    def test_st011_floors_take_ascending_priority_queues(self):
        plan = plan_coplanar_layer_order(ST011_STATES, st011_hierarchy())
        self.assertEqual(plan["queues"], {"yuka_line_mt": 2000, "yuka_center_ao": 2001, "yuka_side_aka": 2002,
                                          "dairiseki_mt": 2003})
        group, = plan["groups"]
        self.assertEqual(group["plane"], {"node": "mainhole", "axis": "y", "value": LOW})
        self.assertEqual(list(group["materials"]), ["yuka_line_mt", "yuka_center_ao", "yuka_side_aka", "dairiseki_mt"])
        self.assertEqual(group["materials"]["yuka_center_ao"], {"priority": 132, "w2": 0x20, "rank": 1, "queue": 2001})
        self.assertEqual(plan["unorderedGroups"], [])
        self.assertIn("no depth offset", plan["rule"])

    def test_float32_is_the_plane_identity(self):
        # The heights differ in float64 but not in the stored float32 position channel.
        self.assertNotEqual(HIGH, LOW)
        planes = material_planes(st011_hierarchy())
        self.assertEqual({planes[0], planes[1], planes[2], planes[3]}, {(1, 1, LOW)})
        # One float32 step off the plane is a different plane.
        import numpy as np
        step = float(np.nextafter(np.float32(LOW), np.float32(1)))
        tree = hierarchy([{"name": "N", "parent": None, "submeshes": [draw(0, quad(0, 0)), draw(1, quad(1, 0, step))]}],
                         ["a", "b"])
        self.assertEqual(plan_coplanar_layer_order({"a": state(128), "b": state(132)}, tree)["queues"], {})

    def test_only_opaque_class_materials_are_grouped(self):
        names = ["floor", "decal", "candle", "card", "flagged_decal", "unknown_bit"]
        states = {"floor": state(128, 0), "decal": state(140, 1), "candle": state(140, 2), "card": state(140, 3),
                  "flagged_decal": state(140, 0x21), "unknown_bit": state(140, 0x40)}
        tree = hierarchy([{"name": "N", "parent": None,
                           "submeshes": [draw(i, quad(i, 0)) for i in range(len(names))]}], names)
        plan = plan_coplanar_layer_order(states, tree)
        self.assertEqual((plan["queues"], plan["groups"], plan["unorderedGroups"]), ({}, [], []))
        states["opaque2"] = state(132, 0x20)
        tree["materials"].append({"name": "opaque2", "texture": None, "color": [1., 1., 1., 1.]})
        tree["nodes"][0]["submeshes"].append(draw(len(names), quad(9, 0)))
        self.assertEqual(plan_coplanar_layer_order(states, tree)["queues"], {"floor": 2000, "opaque2": 2001})

    def test_materials_off_one_plane_or_on_other_nodes_are_not_grouped(self):
        names = ["a", "b", "c", "d", "e", "f"]
        tilted = [[0, 0, 0], [1, 0.5, 0], [0, 0, 1]]
        nodes = [{"name": "N", "parent": None, "submeshes": [
                     draw(0, quad(0, 0)),                       # a: the plane
                     draw(1, quad(1, 0)), draw(1, quad(1, 1, 0.25)),  # b: two heights -> no single plane
                     draw(2, tilted),                           # c: tilted
                     draw(3, [[0, HIGH, 0], [1, HIGH, 0], [2, HIGH, 0]]),  # d: degenerate (y and z constant)
                 ]},
                 {"name": "M", "parent": 0, "submeshes": [draw(4, quad(0, 0))]},  # e: same value, other node
                 {"name": "N2", "parent": 0, "submeshes": []}]
        nodes[0]["submeshes"].append(draw(5, quad(5, 0)))     # f: on N's plane, no MAD row
        tree = hierarchy(nodes, names)
        states = {name: state(128 + 2 * i) for i, name in enumerate(names[:5])}
        self.assertEqual(sorted(material_planes(tree)), [0, 4, 5])
        plan = plan_coplanar_layer_order(states, tree)
        self.assertEqual((plan["queues"], plan["groups"], plan["unorderedGroups"]), ({}, [], []))

    def test_equal_priorities_share_a_queue(self):
        names = ["a", "b", "c", "d"]
        tree = hierarchy([{"name": "N", "parent": None, "submeshes": [draw(i, quad(i, 0)) for i in range(4)]}], names)
        plan = plan_coplanar_layer_order({"a": state(136), "b": state(132), "c": state(132), "d": state(128)}, tree)
        self.assertEqual(plan["queues"], {"d": 2000, "b": 2001, "c": 2001, "a": 2002})

    def test_one_priority_leaves_the_group_unchanged(self):
        # st001 Glow_Floor_B: three opaque floors on one plane, all at the default priority 128.
        names = ["Glow_Floor_C_mt", "Glow_Floor_D_mt", "Glow_Floor_E_mt"]
        tree = hierarchy([{"name": "Glow_Floor_B", "parent": None,
                           "submeshes": [draw(i, quad(i, 0, 0.00045490299817174673)) for i in range(3)]}], names)
        plan = plan_coplanar_layer_order({name: state(128) for name in names}, tree)
        self.assertEqual((plan["queues"], plan["groups"]), ({}, []))
        group, = plan["unorderedGroups"]
        self.assertEqual(group["plane"]["node"], "Glow_Floor_B")
        self.assertEqual({row["rank"] for row in group["materials"].values()}, {0})
        self.assertFalse(any("queue" in row for row in group["materials"].values()))

    def test_signed_zero_is_one_plane_and_single_materials_are_not_groups(self):
        tree = hierarchy([{"name": "N", "parent": None, "submeshes": [
            draw(0, quad(0, 0, 0.)), draw(1, quad(1, 0, -0.)), draw(2, quad(0, 0, 3.))]}], ["a", "b", "c"])
        plan = plan_coplanar_layer_order({"a": state(130), "b": state(128), "c": state(140)}, tree)
        self.assertEqual(plan["queues"], {"b": 2000, "a": 2001})

    def test_nothing_to_order_returns_the_input_object(self):
        raw = b"not loaded"
        plan = plan_coplanar_layer_order({}, hierarchy([], []))
        result, receipt = bind_coplanar_layer_order(raw, plan)
        self.assertIs(result, raw)
        self.assertEqual(receipt, {"rule": plan["rule"], "groups": [], "unorderedGroups": []})


def _shader_object(states, name="Elichika/StageEmission"):
    shader = MagicMock()
    shader.type.name = "Shader"
    shader.read_typetree.return_value = {"m_ParsedForm": {"m_Name": name, "m_SubShaders": [
        {"m_Passes": [{"m_State": value} for value in states]}]}}
    material = MagicMock()
    material.assets_file.objects = {7: shader}
    return material


def _depth(z_test=4., factor=0., units=0., name="<noninit>"):
    return {"zTest": {"val": z_test, "name": name}, "offsetFactor": {"val": factor, "name": "<noninit>"},
            "offsetUnits": {"val": units, "name": "<noninit>"}}


class DepthStateTests(unittest.TestCase):
    def test_local_shader_must_be_lequal_without_offset(self):
        tree = {"m_Shader": {"m_FileID": 0, "m_PathID": 7}}
        self.assertEqual(_depth_state(_shader_object([_depth(), _depth()]), tree), "Elichika/StageEmission")
        for bad in (_depth(z_test=2.), _depth(units=-1.), _depth(factor=-1.), _depth(name="_ZTest")):
            with self.assertRaisesRegex(ValueError, "ZTest LEqual without depth offset"):
                _depth_state(_shader_object([_depth(), bad]), tree)

    def test_external_shader_is_not_read(self):
        material = _shader_object([_depth(z_test=2.)])
        self.assertIsNone(_depth_state(material, {"m_Shader": {"m_FileID": 1, "m_PathID": 7}}))
        material.assets_file.objects[7].read_typetree.assert_not_called()


class PrepareStageOptionTests(unittest.TestCase):
    """prepare_stage plans from the source and binds both stages only with the option (stand-ins elsewhere)."""

    @staticmethod
    def stand_in_binder(data, plan):
        return data + b"+order", {**{key: plan[key] for key in ("rule", "groups", "unorderedGroups")},
                                  "depthState": {name: "local" for name in plan["queues"]}, "unchangedObjects": len(data)}

    def run_prepare(self, standalone=False, binder=None, **options):
        calls = {}
        stage = {"sha256": "0" * 64, "hierarchy": st011_hierarchy(), "textures": [], "sourceCues": [],
                 "motionTakes": [], "materialTakes": [], "sourceMaterialEmission": {}}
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
            stub(sifac_stage_source, "read_material_render_states", ST011_STATES)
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
            stub(sifac_0540_stage, "replace_sifac_stage", (b"stage", {"draws": 7, "vertices": 27, "triangles": 13}))
            calls["binder"] = stack.enter_context(patch("stage_material_order.bind_coplanar_layer_order", MagicMock(
                side_effect=binder or self.stand_in_binder)))
            blender = stack.enter_context(patch("stage_material_blend.bind_source_render_states", MagicMock(
                side_effect=lambda data, **kwargs: (data + b"+blend", {"schema": "s", "rule": "r", "cull": "c",
                                                                     "materials": {}}))))
            calls["blender"] = blender
            calls["planner"] = stack.enter_context(patch("stage_material_blend.plan_source_render_states", MagicMock(
                return_value={"materials": {}})))
            output = root / "standalone" if standalone else None
            result = prepare_stage(root, root / "stock.unity3d", root / "s", root / "c", root / "l", stage_pac=root / "x.pac",
                                   stage_timeline_path=root / "stage.btlb", score_path=root / "score", duration=9.,
                                   standalone_output=output, **options)
            written = (output / "stage.unity3d").read_bytes() if standalone else None
        return result, calls, written

    def test_default_never_reads_render_states_or_orders(self):
        (data, _, receipt), calls, _ = self.run_prepare()
        self.assertEqual(data, b"stage")
        self.assertNotIn("coplanarLayerOrder", receipt)
        calls["read_material_render_states"].assert_not_called()
        calls["binder"].assert_not_called()

    def test_option_orders_the_editor_stage_from_the_source_plan(self):
        (data, _, receipt), calls, _ = self.run_prepare(coplanar_layer_order=True)
        self.assertEqual(data, b"stage+order")
        calls["read_material_render_states"].assert_called_once()
        plan = calls["binder"].call_args.kwargs["plan"]
        self.assertEqual(plan["queues"], {"yuka_line_mt": 2000, "yuka_center_ao": 2001, "yuka_side_aka": 2002,
                                          "dairiseki_mt": 2003})
        self.assertEqual(receipt["coplanarLayerOrder"]["groups"], plan["groups"])

    def test_option_orders_the_standalone_stage_with_the_same_plan(self):
        (data, _, receipt), calls, written = self.run_prepare(standalone=True, coplanar_layer_order=True)
        self.assertEqual((data, written), (b"stage+order", b"stage+order"))
        self.assertEqual(calls["binder"].call_count, 2)
        first, second = (call.kwargs["plan"] for call in calls["binder"].call_args_list)
        self.assertIs(first, second)
        self.assertEqual(receipt["coplanarLayerOrder"]["groups"], first["groups"])

    def test_diverging_standalone_order_is_rejected(self):
        results = iter([["editor group"], ["standalone group"]])

        def diverging(data, plan):
            data, receipt = self.stand_in_binder(data, plan)
            return data, {**receipt, "groups": next(results)}
        with self.assertRaisesRegex(ValueError, "coplanar layer orders diverged"):
            self.run_prepare(standalone=True, binder=diverging, coplanar_layer_order=True)

    def test_both_options_read_the_render_states_once_and_blend_before_ordering(self):
        (data, _, receipt), calls, _ = self.run_prepare(source_render_states=True, coplanar_layer_order=True)
        self.assertEqual(data, b"stage+blend+order")
        calls["read_material_render_states"].assert_called_once()
        self.assertEqual(calls["planner"].call_args.args[0], ST011_STATES)
        self.assertIs(calls["blender"].call_args.kwargs["plan"], calls["planner"].return_value)
        self.assertIn("sourceRenderStates", receipt)
        self.assertIn("coplanarLayerOrder", receipt)


_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_ORDER_STOCK")
_LIGHTS = [{"light": {"groupMask": 1, "kind": "ambient", "color": [150, 160, 160, 255]}},
           {"light": {"groupMask": 1, "kind": "directional", "direction": [0., -0.64, 0.77], "color": [255, 255, 255, 255]}}]


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_ORDER_STOCK to a folder with the Android stage.unity3d and "
                             "stage-shader.unity3d templates.")
class StockStageOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from stage_scene_hierarchy import replace_hierarchy

        folder = Path(_STOCK)
        cls.shader, = [obj for obj in UnityPy.load((folder / "stage-shader.unity3d").read_bytes()).objects
                       if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/Stage"]
        cls.document = st011_hierarchy()
        for node in cls.document["nodes"]:
            for part in node["submeshes"]:
                part["uv0"] = [[0., 0.]] * len(part["positions"])
                part["triangles"] = [[0, 1, 2]] + ([[1, 3, 2]] if len(part["positions"]) > 3 else [])
        cls.document["materials"] = [{**row, "texture": 0} for row in cls.document["materials"]]
        image = Image.new("RGBA", (4, 4), (200, 100, 50, 255))
        emission = {name: (0., 0., 0., 1.) for name in ST011_NAMES if name != "kabe_mt"}
        cls.raw, _ = replace_hierarchy((folder / "stage.unity3d").read_bytes(), cls.document, [image],
                                       emission_shader=cls.shader, emission_colors=emission, lights=_LIGHTS, specular={})
        cls.plan = plan_coplanar_layer_order(ST011_STATES, cls.document)
        cls.written, cls.receipt = bind_coplanar_layer_order(cls.raw, cls.plan)

    @staticmethod
    def objects(raw):
        return {(obj.assets_file.name, obj.path_id): (obj.type.name, obj.peek_name(), sha256(obj.get_raw_data()).digest())
                for obj in UnityPy.load(raw).objects}

    @staticmethod
    def materials(raw):
        return {obj.peek_name(): obj.read_typetree() for obj in UnityPy.load(raw).objects if obj.type.name == "Material"}

    def test_floor_queues_follow_ascending_priority(self):
        materials = self.materials(self.written)
        self.assertEqual({name: materials[name]["m_CustomRenderQueue"] for name in self.plan["queues"]},
                         {"yuka_line_mt": 2000, "yuka_center_ao": 2001, "yuka_side_aka": 2002, "dairiseki_mt": 2003})
        before = self.materials(self.raw)
        self.assertEqual({before[name]["m_CustomRenderQueue"] for name in self.plan["queues"]}, {-1})
        for name in self.plan["queues"]:
            self.assertEqual({**before[name], "m_CustomRenderQueue": BASE_QUEUE + self.plan["groups"][0]["materials"][name]["rank"]},
                             materials[name])

    def test_only_the_ordered_materials_change(self):
        old, new = self.objects(self.raw), self.objects(self.written)
        self.assertEqual(old.keys(), new.keys())
        changed = sorted(new[key][1] for key in old if old[key] != new[key])
        self.assertEqual(changed, sorted(self.plan["queues"]))
        self.assertTrue(all(old[key] == new[key] for key in old if old[key][0] in ("Mesh", "Shader", "Transform")))
        self.assertEqual(self.receipt["unchangedObjects"], len(old) - 4)

    def test_depth_state_is_read_from_the_local_stage_shader(self):
        self.assertEqual(self.receipt["depthState"],
                         {name: "Elichika/StageEmission: ZTest LEqual, no offset" for name in sorted(self.plan["queues"])})

    def test_transparent_or_moved_materials_are_refused(self):
        env = UnityPy.load(self.raw)
        material = next(obj for obj in env.objects if obj.type.name == "Material" and obj.peek_name() == "dairiseki_mt")
        tree = material.read_typetree()
        tree["m_CustomRenderQueue"] = 3000
        material.save_typetree(tree)
        moved = env.file.save(packer="lz4")
        with self.assertRaisesRegex(ValueError, "dairiseki_mt is not drawn as an opaque material"):
            bind_coplanar_layer_order(moved, self.plan)

    def test_missing_material_is_refused(self):
        plan = {**self.plan, "queues": {**self.plan["queues"], "absent_mt": 2004}}
        with self.assertRaisesRegex(ValueError, "no imported stage material"):
            bind_coplanar_layer_order(self.raw, plan)


if __name__ == "__main__":
    unittest.main()
