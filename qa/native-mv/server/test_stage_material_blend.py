"""Program-less source materials take their decoded blend preset only when asked (adapter A6)."""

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
from stage_material_blend import PRESETS, QUEUE, SHADER, bind_program_less_blend, plan_program_less_blend
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


def state(preset, programs=0, priority=128):
    return {"programs": programs, "blendPreset": preset, "priority": priority, "flags": 3, "renderBits": 0xf5,
            "descriptor": [priority, preset, 127, 6], "index": 0}


ST011 = {"akanuno_mt": state(1, 2), "candle_mt": state(0, 2), "candleflare_mt": state(2), "godray01_mt": state(2),
         "shadow_mt": state(1), "stendgrass_ray_mt": state(2), "kaidan_mt": state(1, 2, 132)}


class PlanTests(unittest.TestCase):
    def test_binds_only_program_less_decoded_presets(self):
        bound, unresolved = plan_program_less_blend(ST011, list(ST011))
        self.assertEqual(sorted(bound), ["candleflare_mt", "godray01_mt", "stendgrass_ray_mt"])
        self.assertEqual(bound["godray01_mt"], {"blendPreset": 2, "_SrcBlend": 5., "_DstBlend": 1., "_ZWrite": 0.,
                                                "queue": QUEUE})
        self.assertEqual(unresolved, {"shadow_mt": {"blendPreset": 1, "status": "missing", "gap": "C2",
                                                    "reason": "undecoded source blend preset; the binding is unchanged"}})

    def test_preset_table_and_other_stages(self):
        self.assertEqual(PRESETS, {0: (5., 10.), 2: (5., 1.)})
        bound, unresolved = plan_program_less_blend({"water2_mt": state(0), "water_mt": state(2)}, ["water2_mt", "water_mt"])
        self.assertEqual({name: (row["_SrcBlend"], row["_DstBlend"]) for name, row in bound.items()},
                         {"water2_mt": (5., 10.), "water_mt": (5., 1.)})
        # st001/st004 mon_dotmask (3), st019 trees (1), st017 colorbardot (4): unchanged ledger rows.
        for preset in (1, 3, 4):
            bound, unresolved = plan_program_less_blend({"mon_dotmask_mt": state(preset)}, ["mon_dotmask_mt"])
            self.assertEqual((bound, unresolved["mon_dotmask_mt"]["status"]), ({}, "missing"))
        bound, unresolved = plan_program_less_blend({"godray01_mt": state(2)}, [])
        self.assertEqual((bound, unresolved["godray01_mt"]["status"]), ({}, "absent"))
        # st013: every material has a program.
        self.assertEqual(plan_program_less_blend({"mon_001_mt": state(0, 2), "tree_A_mt": state(0, 2)},
                                                 ["mon_001_mt", "tree_A_mt"]), ({}, {}))

    def test_nothing_to_bind_returns_the_input_object(self):
        raw = b"not loaded"
        result, receipt = bind_program_less_blend(raw, {"mon_dotmask_mt": state(3)}, {}, ["mon_dotmask_mt"], None)
        self.assertIs(result, raw)
        self.assertEqual((receipt["bound"], list(receipt["unresolved"])), ({}, ["mon_dotmask_mt"]))


class PrepareStageOptionTests(unittest.TestCase):
    """prepare_stage reads render states and binds only with the option (stand-ins for decoders and writer)."""

    def run_prepare(self, **options):
        calls = {}
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": [], "materials": [{"name": "godray01_mt"}]},
                 "textures": [], "sourceCues": [], "motionTakes": [], "materialTakes": [],
                 "sourceMaterialEmission": {"godray01_mt": {"vEmissionRgba": [0., 0., 0., 1.]}}}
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
            stub(sifac_stage_source, "read_material_render_states", {"godray01_mt": state(2)})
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
            stub(sifac_0540_stage, "replace_sifac_stage", (b"editor", {"draws": 1, "vertices": 3, "triangles": 1}))
            binder = stack.enter_context(patch("stage_material_blend.bind_program_less_blend", MagicMock(
                side_effect=lambda data, **kwargs: (data + b"+blend", {"shader": SHADER, "bound": {"godray01_mt": {}},
                                                                     "unresolved": {}, "cull": "c", "shaderPathId": len(data)}))))
            calls["binder"] = binder
            result = prepare_stage(root, root / "stock.unity3d", root / "s", root / "c", root / "l", stage_pac=root / "x.pac",
                                   stage_timeline_path=root / "stage.btlb", score_path=root / "score", duration=9.,
                                   **options)
        return result, calls

    def test_default_never_reads_render_states_or_binds(self):
        (data, _, receipt), calls = self.run_prepare()
        self.assertEqual(data, b"editor")
        self.assertNotIn("programLessBlend", receipt)
        calls["read_material_render_states"].assert_not_called()
        calls["binder"].assert_not_called()

    def test_option_binds_the_editor_stage_with_the_source_render_states(self):
        (data, _, receipt), calls = self.run_prepare(program_less_blend=True)
        self.assertEqual(data, b"editor+blend")
        self.assertEqual(receipt["programLessBlend"]["bound"], {"godray01_mt": {}})
        calls["read_material_render_states"].assert_called_once()
        kwargs = calls["binder"].call_args.kwargs
        self.assertEqual((kwargs["render_states"], kwargs["material_names"], kwargs["stage_shader"],
                          kwargs["source_lighting"]), ({"godray01_mt": state(2)}, ["godray01_mt"], "template", True))


_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
_LIGHTS = [{"light": {"groupMask": 1, "kind": "ambient", "color": [150, 160, 160, 255]}},
           {"light": {"groupMask": 1, "kind": "directional", "direction": [0., -0.64, 0.77], "color": [255, 255, 255, 255]}}]


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK to a folder with the Android stage.unity3d and "
                             "stage-shader.unity3d templates.")
class StockStageBindingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from stage_scene_hierarchy import replace_hierarchy

        folder = Path(_STOCK)
        cls.shader, = [obj for obj in UnityPy.load((folder / "stage-shader.unity3d").read_bytes()).objects
                       if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/Stage"]
        quad = {"positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]], "uv0": [[0, 0], [1, 0], [0, 1]]}
        names = ["lit_mt", "ray_mt", "glass_mt", "shadow_mt"]
        document = {"nodes": [{"name": "Root", "parent": None, "submeshes": [{**quad, "material": i} for i in range(4)]}],
                    "materials": [{"name": name, "texture": 0, "color": [1., 1., 1., 1.]} for name in names]}
        image = Image.new("RGBA", (4, 4), (200, 100, 50, 128))
        cls.raw, _ = replace_hierarchy((folder / "stage.unity3d").read_bytes(), document, [image],
                                       emission_shader=cls.shader, emission_colors={"lit_mt": (0., 0., 0., 1.)},
                                       lights=_LIGHTS, specular={})
        cls.states = {"lit_mt": state(1, 2), "ray_mt": state(2), "glass_mt": state(0), "shadow_mt": state(1)}
        cls.sources = {name: {"vEmissionRgba": [0., .25, .5, 1.]} for name in names}
        cls.written, cls.receipt = bind_program_less_blend(cls.raw, cls.states, cls.sources, names, cls.shader)

    def materials(self, raw):
        result = {}
        for obj in UnityPy.load(raw).objects:
            if obj.type.name == "Material":
                tree = obj.read_typetree()
                shader = obj.assets_file.objects.get(tree["m_Shader"]["m_PathID"]) if not tree["m_Shader"]["m_FileID"] else None
                result[tree["m_Name"]] = (tree, None if shader is None else shader.read_typetree())
        return result

    def test_decoded_presets_bind_the_additive_copy(self):
        materials = self.materials(self.written)
        for name, destination in (("ray_mt", 1.), ("glass_mt", 10.)):
            tree, shader = materials[name]
            floats = dict(tree["m_SavedProperties"]["m_Floats"])
            self.assertEqual(shader["m_ParsedForm"]["m_Name"], SHADER)
            self.assertEqual((floats["_SrcBlend"], floats["_DstBlend"], floats["_ZWrite"]), (5., destination, 0.))
            self.assertEqual(tree["m_CustomRenderQueue"], QUEUE)
            self.assertEqual(dict(tree["stringTagMap"])["RenderType"], "Transparent")
            colors = dict(tree["m_SavedProperties"]["m_Colors"])
            self.assertEqual(colors["_EmissiveColor"], dict(zip("rgba", (0., .25, .5, 1.))))
            self.assertIn("_THIRD_TEX_MODE_EMISSIVE", tree["m_ShaderKeywords"].split())
            # The same property set and the same keywords as a StageEmission material.
            self.assertEqual(tree["m_ShaderKeywords"], materials["lit_mt"][0]["m_ShaderKeywords"])
            self.assertEqual([key for key, _ in tree["m_SavedProperties"]["m_Colors"]],
                             [key for key, _ in materials["lit_mt"][0]["m_SavedProperties"]["m_Colors"]])

    def test_additive_copy_keeps_the_emission_programs_and_sets_the_source_state(self):
        materials = self.materials(self.written)
        emission = materials["lit_mt"][1]
        additive = materials["ray_mt"][1]
        self.assertEqual(emission["m_ParsedForm"]["m_Name"], "Elichika/StageEmission")
        self.assertEqual(additive["compressedBlob"], emission["compressedBlob"])
        forward = additive["m_ParsedForm"]["m_SubShaders"][0]["m_Passes"][0]["m_State"]
        blend = forward["rtBlend0"]
        self.assertEqual((blend["srcBlend"]["name"], blend["destBlend"]["name"], forward["zWrite"]["name"]),
                         ("_SrcBlend", "_DstBlend", "_ZWrite"))
        self.assertEqual((blend["srcBlendAlpha"]["val"], blend["destBlendAlpha"]["val"]), (8., 1.))
        self.assertEqual(forward["culling"], emission["m_ParsedForm"]["m_SubShaders"][0]["m_Passes"][0]["m_State"]["culling"])
        tags = dict(additive["m_ParsedForm"]["m_SubShaders"][0]["m_Tags"]["tags"])
        self.assertEqual((tags["QUEUE"], tags["RenderType"]), ("Transparent", "Transparent"))
        props = {prop["m_Name"]: prop["m_DefValue[0]"] for prop in additive["m_ParsedForm"]["m_PropInfo"]["m_Props"]}
        self.assertEqual((props["_SrcBlend"], props["_DstBlend"], props["_ZWrite"]), (5., 1., 0.))
        self.assertEqual(self.receipt["unresolved"], {"shadow_mt": {"blendPreset": 1, "status": "missing", "gap": "C2",
                                                                    "reason": "undecoded source blend preset; the binding is unchanged"}})

    def test_other_materials_and_objects_are_unchanged(self):
        before, after = self.materials(self.raw), self.materials(self.written)
        for name in ("lit_mt", "shadow_mt"):
            self.assertEqual(before[name][0], after[name][0])
        self.assertNotEqual(after["shadow_mt"][0]["m_Shader"]["m_FileID"], 0)
        old = {(obj.assets_file.name, obj.path_id): sha256(obj.get_raw_data()).digest() for obj in UnityPy.load(self.raw).objects}
        new = {(obj.assets_file.name, obj.path_id): sha256(obj.get_raw_data()).digest() for obj in UnityPy.load(self.written).objects}
        changed = {key for key in old if old[key] != new.get(key)}
        self.assertEqual(len(changed), 2)
        self.assertEqual(len(new.keys() - old.keys()), 1)

    def test_animated_material_baselines_resolve_on_the_local_copy(self):
        from stage_timeline_materials import _baseline

        material = next(obj for obj in UnityPy.load(self.written).objects
                        if obj.type.name == "Material" and obj.peek_name() == "ray_mt")
        self.assertEqual(_baseline(material, "_EmissiveColor"), (0., .25, .5, 1.))
        self.assertEqual(_baseline(material, "_TintColor"), (1., 1., 1., 1.))
        self.assertEqual(len(_baseline(material, "_MainTex_ST")), 4)

    def test_without_decoded_presets_the_bytes_are_identical(self):
        written, receipt = bind_program_less_blend(self.raw, {"shadow_mt": state(1), "ray_mt": state(3)},
                                                   self.sources, list(self.sources), self.shader)
        self.assertIs(written, self.raw)
        self.assertEqual(receipt["bound"], {})


if __name__ == "__main__":
    unittest.main()
