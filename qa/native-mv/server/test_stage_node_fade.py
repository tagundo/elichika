"""The SIFAC near-camera node fade as _NodeAlpha material curves, only when asked (adapter A11, gap C14)."""

from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import random
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from zlib import crc32

import numpy as np
from PIL import Image
import UnityPy

import sifac_0540_stage
import stage_node_fade
from sifac_0540_stage import prepare_stage
from stage_material_blend import (BUILTIN, BUILTIN_CUTOUT, NODE_ALPHA, bind_source_render_states, builtin_fragment,
                                  builtin_shader_tree, node_alpha_refusal, plan_source_render_states)
from stage_node_fade import alpha_keys, node_alpha_binding, node_alpha_curves, total_keys
from stage_timeline_transforms import scalar_segments
from test_stage_material_blend import (_LIGHTS, _STOCK, ST011, cpu_builtin, gles_context, mad_state, programs,
                                       stage_of)
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission, sifac_stage_material_motion
from webtools.core import sifac_stage_node_fade, sifac_stage_program, sifac_stage_source

F32 = np.float32


def unity_value(segments, stamp):
    """The streamed-clip value at ``stamp`` in float32: the last segment starting at or before it."""
    start, (a, b, c, d) = [row for row in segments if F32(row[0]) <= F32(stamp)][-1]
    dt = F32(F32(stamp) - F32(start))
    a, b, c, d = map(F32, (a, b, c, d))
    return F32(F32(F32(F32(F32(a * dt) + b) * dt) + c) * dt + d)


def sequence(seed, frames=900):
    """A node alpha byte sequence of the source rule for random inside/outside runs."""
    generator, inside, distances = random.Random(seed), False, []
    while len(distances) < frames:
        inside = not inside
        distances += [0. if inside else 99.] * generator.choice((1, 2, 3, 5, 8, 15, 16, 17, 40, 120))
    return sifac_stage_node_fade.simulate(5., distances[:frames])


class RefusalTests(unittest.TestCase):
    def test_only_the_blended_builtin_card_takes_the_node_alpha(self):
        plan = plan_source_render_states(ST011, stage_of(ST011))["materials"]
        self.assertEqual(sorted(name for name, row in plan.items() if node_alpha_refusal(row) is None),
                         ["candleflare_mt", "godray01_mt", "stendgrass_ray_mt"])
        self.assertIn("realization builtinUnlitCutout", node_alpha_refusal(plan["shadow_mt"]))
        row = plan["godray01_mt"]
        for change, message in (({"depthWrite": True}, "depth-writing"),
                                ({"blend": {**row["blend"], "colour": ["add", "one", "one"]}}, "does not keep"),
                                ({"blend": {**row["blend"], "alpha": ["add", "one", "zero"]}}, "does not keep"),
                                ({"blend": {**row["blend"], "colour": ["max", "srcAlpha", "one"]}}, "does not keep"),
                                ({"blend": {"enabled": False}}, "blending is off")):
            self.assertIn(message, node_alpha_refusal({**row, **change}))

    def test_binder_refuses_a_material_that_cannot_take_it(self):
        plan = plan_source_render_states(ST011, stage_of(ST011))
        for name in ("shadow_mt", "akanuno_mt", "missing_mt"):
            with self.subTest(name), self.assertRaisesRegex(ValueError, f"'{name}' cannot be realized"):
                bind_source_render_states(b"stage", plan, {}, None, node_alpha=frozenset({name}))


class ProgramTests(unittest.TestCase):
    INPUTS = [b"in mediump vec2 vs_TEXCOORD0;", b"in mediump vec4 vs_COLOR0;"]

    def test_default_fragment_is_unchanged_and_the_option_multiplies_the_alpha(self):
        default = builtin_fragment(b"#version 300 es", self.INPUTS, vertex_color=True, alpha_test=False)
        self.assertEqual(default, builtin_fragment(b"#version 300 es", self.INPUTS, vertex_color=True, alpha_test=False,
                                                   node_alpha=False))
        self.assertNotIn(b"_NodeAlpha", default)
        faded = builtin_fragment(b"#version 300 es", self.INPUTS, vertex_color=True, alpha_test=False, node_alpha=True)
        self.assertIn(b"uniform \thighp float _NodeAlpha;", faded)
        self.assertIn(b"clamp(sifacTexel.w * sifacColor.w * _NodeAlpha, 0.0, 1.0);", faded)
        self.assertEqual(faded.replace(b"uniform \thighp float _NodeAlpha;\n", b"").replace(b" * _NodeAlpha", b""),
                         default)

    def test_cutout_program_cannot_take_it(self):
        with self.assertRaisesRegex(ValueError, "only to the blended builtin"):
            builtin_shader_tree(MagicMock(), alpha_test=True, node_alpha=True)


class CurveTests(unittest.TestCase):
    def test_binding_is_the_renderer_float_lane(self):
        binding = node_alpha_binding("bml_axisNode/stage/Godray_01")
        self.assertEqual(binding, {"path": crc32(b"bml_axisNode/stage/Godray_01"),
                                   "attribute": (crc32(b"_NodeAlpha") & 0x0FFFFFFF) | 0x80000000,
                                   "script": {"m_FileID": 0, "m_PathID": 0}, "typeID": 23, "customType": 22,
                                   "isPPtrCurve": 0})

    def test_linear_keys_reproduce_every_frame_through_the_float32_clip(self):
        for seed in range(6):
            alpha = sequence(seed)
            keys = alpha_keys(sifac_stage_node_fade.linear_keys(alpha))
            segments = list(scalar_segments(keys))
            got = [int(round(float(unity_value(segments, n / 60)) * 255)) for n in range(len(alpha))]
            self.assertEqual(got, alpha, seed)
            errors = [abs(float(unity_value(segments, n / 60)) - alpha[n] / 255) for n in range(len(alpha))]
            self.assertLess(max(errors), 1e-5)

    def test_key_layout(self):
        keys = alpha_keys([[0, 255], [228, 255], [243, 15], [244, 0], [300, 0]])
        self.assertEqual([key[:2] for key in keys], [[0, 1.], [3.8, 1.], [243 / 60, 15 / 255], [244 / 60, 0.],
                                                    [5., 0.]])
        self.assertEqual((keys[0][2], keys[-1][3]), (0., 0.))
        self.assertEqual(keys[1][3], keys[2][2])
        self.assertAlmostEqual(keys[1][3], -240 / 255 / (15 / 60), places=4)

    def test_total_keys(self):
        document = {"curves": [{"keys": [1, 2]}], "materialCurves": [{"keys": [1]}], "nodeAlphaCurves": [{"keys": [1] * 3}]}
        self.assertEqual(total_keys(document), {"transformKeys": 2, "materialKeys": 1, "nodeAlphaKeys": 3, "total": 6,
                                                "maxKeys": 100_000})
        self.assertEqual(total_keys({"curves": [], "materialCurves": []})["total"], 0)


def _fade(node="Ray", chain=("Ray", "Mesh", "Root"), material="ray_mt", frames=601, alpha=None):
    alpha = alpha if alpha is not None else sequence(3, frames)
    return {"node": node, "chain": list(chain), "material": material, "near": 5., "drawEntry": 1,
            "row": {"index": 0, "flags": 4, "renderBits": 0, "renderValues": 1, "far": 0., "near": 5.},
            "centre": [1., 2., 3.], "localCentre": [0., 1., 0.], "alpha": alpha,
            "linearKeys": sifac_stage_node_fade.linear_keys(alpha), "framesBelow255": 0, "framesZero": 0,
            "framesInside": 0, "minimumDistance": 1., "minimumDistanceFrame": 0, "minimumMargin": .1,
            "minimumDistanceMargin": .2, "centreTolerance": 1e-5, "prerollMinimumDistance": 9.}


QUAD = {"positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]], "uv0": [[0, 0], [1, 0], [0, 1]]}
HIERARCHY = {"nodes": [{"name": "Root", "parent": None}, {"name": "Mesh", "parent": 0, "submeshes": [{**QUAD, "material": 0}]},
                       {"name": "Ray", "parent": 1, "submeshes": [{**QUAD, "material": 1}]},
                       {"name": "Pair", "parent": 1, "submeshes": [{**QUAD, "material": 1}, {**QUAD, "material": 0}]}],
             "materials": [{"name": "floor_mt"}, {"name": "ray_mt"}]}


class NodeCurveTests(unittest.TestCase):
    def test_one_curve_per_node_on_its_joint_path(self):
        compiled = {"frames": 601, "nodes": [_fade()]}
        curves, rows = node_alpha_curves(compiled, HIERARCHY, 10.)
        self.assertEqual([(curve["path"], curve["property"]) for curve in curves], [("Root/Mesh/Ray", NODE_ALPHA)])
        self.assertEqual(curves[0]["keys"], alpha_keys(compiled["nodes"][0]["linearKeys"]))
        self.assertEqual((rows[0]["path"], rows[0]["keys"], rows[0]["material"]),
                         ("Root/Mesh/Ray", len(curves[0]["keys"]), "ray_mt"))
        # The receipt names the draw's sphere centre (ANALYSIS2 A1), not a world origin.
        self.assertEqual((rows[0]["centre"], rows[0]["localCentre"], rows[0]["centreTolerance"],
                          rows[0]["minimumDistanceMargin"]), ([1., 2., 3.], [0., 1., 0.], 1e-5, .2))
        self.assertNotIn("origin", rows[0])

    def test_refusals(self):
        cases = {"no unique stage joint": [_fade(chain=("Ray", "Other", "Root"))],
                 "not one draw": [_fade(node="Pair", chain=("Pair", "Mesh", "Root"))],
                 "not one draw of its source": [_fade(material="floor_mt")],
                 "exceed the soundtrack": [_fade(frames=700)]}
        for message, nodes in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                node_alpha_curves({"frames": len(nodes[0]["alpha"]), "nodes": nodes}, HIERARCHY, 10.)
        for path in ("Root/Mesh/Ray", "Root/Mesh", "Root"):
            with self.subTest(path), self.assertRaisesRegex(ValueError, "is animated"):
                node_alpha_curves({"frames": 601, "nodes": [_fade()]}, HIERARCHY, 10.,
                                  [{"path": path, "property": "localPosition.x", "keys": []}])
        node_alpha_curves({"frames": 601, "nodes": [_fade()]}, HIERARCHY, 10.,
                          [{"path": "Root/Mesh/Pair", "property": "localPosition.x", "keys": []}])


class PrepareStageOptionTests(unittest.TestCase):
    """prepare_stage simulates and bakes the near fade only with the option (stand-ins for decoders and writer)."""

    @staticmethod
    def stand_in(data, **kwargs):
        plan = kwargs["plan"]
        return data + b"+blend", {key: plan[key] for key in ("schema", "rule", "cull", "materials")}

    def run_prepare(self, standalone=False, **options):
        calls = {}
        states = {"godray01_mt": ST011["godray01_mt"]}
        stage = {"sha256": "0" * 64, **stage_of(states), "sourceCues": [], "motionTakes": [], "materialTakes": []}
        frames = sifac_stage_node_fade.song_frames(9.)
        compiled = {"rule": "rule", "rate": 16, "initialAlpha": 255, "cameraStartFrame": 7, "frames": frames,
                    "cameraKeys": 900, "inert": [],
                    "nodes": [_fade(node="Root", chain=("Root",), material="godray01_mt", frames=frames)]}
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "common/laserbeam1.btx", "stage.btlb", "stock.unity3d", "cam"):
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
            stub(sifac_stage_source, "read_material_render_states", states)
            stub(sifac_stage_source, "read_model_members", {"model": "m.bmarc", "bml": b"bml", "mad": b"mad",
                                                            "sha256": "0" * 64})
            stub(sifac_stage_source, "read_motion_members", {"motion.pac/take.bmarc": b"ANHD"})
            stub(sifac_stage_node_fade, "compile_near_fades", compiled)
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
            stub(sifac_0540_stage, "check_stage_brightness", 0)  # the stand-in timeline bytes are no BTLB
            stub(sifac_0540_stage, "replace_sifac_stage", (b"editor", {"draws": 1, "vertices": 3, "triangles": 1}))
            calls["binder"] = stack.enter_context(patch("stage_material_blend.bind_source_render_states", MagicMock(
                side_effect=self.stand_in)))
            output = root / "standalone" if standalone else None
            options = {key: ({"camera": root / "cam", "cameraStartFrame": 7} if key == "node_near_fade" and value
                             else value) for key, value in options.items()}
            result = prepare_stage(root, root / "stock.unity3d", root / "s", root / "c", root / "l", stage_pac=root / "x.pac",
                                   stage_timeline_path=root / "stage.btlb", score_path=root / "score", duration=9.,
                                   standalone_output=output, **options)
        return result, calls, compiled

    def test_default_never_simulates(self):
        (_, motion, receipt), calls, _ = self.run_prepare(source_render_states=True)
        self.assertNotIn("nodeAlphaCurves", motion)
        self.assertNotIn("nodeNearFades", receipt)
        calls["read_model_members"].assert_not_called()
        calls["read_motion_members"].assert_not_called()
        calls["compile_near_fades"].assert_not_called()
        self.assertNotIn("node_alpha", calls["binder"].call_args.kwargs)

    def test_option_needs_the_source_render_states(self):
        with self.assertRaisesRegex(ValueError, "needs the source render states"):
            self.run_prepare(node_near_fade=True)

    def test_option_bakes_one_curve_per_node_and_binds_its_material(self):
        (data, motion, receipt), calls, compiled = self.run_prepare(source_render_states=True, node_near_fade=True,
                                                                    standalone=True)
        self.assertEqual(data, b"editor+blend")
        self.assertEqual(calls["compile_near_fades"].call_args.args, (b"bml", b"mad", b"cam"))
        self.assertEqual(calls["compile_near_fades"].call_args.kwargs,
                         {"motions": {"motion.pac/take.bmarc": b"ANHD"}, "camera_start_frame": 7, "frames": 541})
        calls["read_motion_members"].assert_called_once()
        self.assertEqual((calls["read_motion_members"].call_args.args[0].name,
                          calls["read_motion_members"].call_args.kwargs), ("x.pac", {"expected_sha256": "0" * 64}))
        self.assertEqual([call.kwargs["node_alpha"] for call in calls["binder"].call_args_list],
                         [frozenset({"godray01_mt"})] * 2)
        curve, = motion["nodeAlphaCurves"]
        self.assertEqual((curve["path"], curve["property"]), ("Root", NODE_ALPHA))
        self.assertEqual(curve["keys"], alpha_keys(compiled["nodes"][0]["linearKeys"]))
        fades = receipt["nodeNearFades"]
        self.assertEqual((fades["schema"], fades["cameraStartFrame"], fades["frames"], fades["model"]),
                         ("sifac-node-near-fade/1", 7, 541, "m.bmarc"))
        self.assertEqual(fades["motionSha256"], {"motion.pac/take.bmarc": sha256(b"ANHD").hexdigest()})
        self.assertEqual(fades["nodes"][0]["centre"], [1., 2., 3.])
        self.assertEqual(fades["keyBudget"], {"transformKeys": 0, "materialKeys": 0, "nodeAlphaKeys": len(curve["keys"]),
                                              "total": len(curve["keys"]), "maxKeys": 100_000})
        self.assertEqual(len(fades["notModelled"]), 3)

    def test_key_budget_stops_without_decimating(self):
        with patch.object(stage_node_fade, "MAX_KEYS", 3), self.assertRaisesRegex(ValueError, "not below 3"):
            self.run_prepare(source_render_states=True, node_near_fade=True)

    def test_receipt_carries_the_preroll_decision(self):
        (_, _, receipt), _, _ = self.run_prepare(source_render_states=True, node_near_fade=True)
        self.assertNotIn("preroll", receipt["nodeNearFades"])
        decision = {"rule": stage_node_fade.PREROLL_RULE, "refused": "r", "nodes": [{"node": "Root"}]}
        plain = stage_node_fade.compile_near_fades
        with patch.object(stage_node_fade, "compile_near_fades",
                          side_effect=lambda *args, **kwargs: {**plain(*args, **kwargs), "preroll": decision}):
            (_, _, receipt), _, _ = self.run_prepare(source_render_states=True, node_near_fade=True)
        self.assertEqual(receipt["nodeNearFades"]["preroll"], decision)


class PrerollRuleTests(unittest.TestCase):
    """stage_node_fade.compile_near_fades: the ModTools simulation, with PREROLL_RULE where ModTools refuses."""

    START, FRAMES = 40, 120
    ROW = {"node": "Ray", "nodeIndex": 3, "drawEntry": 1, "material": "ray_mt", "near": 5., "centre": [0., 0., 0.],
           "localCentre": [0., 0., 0.], "chain": ["Ray", "Root"], "poseTracks": [], "sincosUlpShift": 0.,
           "poseDeviation": 0.}

    def compile(self, xs, frames=FRAMES, start=START):
        """Run the wrapper on a stand-in camera: camera frame f sits at (xs[f], 0, 0), the node centre at 0."""
        keys = [(frame, 0, float(x), 0., 0.) for frame, x in enumerate(xs)]
        found = {"nodes": [dict(self.ROW)], "unresolved": [], "inert": []}
        with patch.object(sifac_stage_node_fade, "near_fade_nodes", return_value=found), \
                patch.object(sifac_stage_node_fade, "read_bscm_positions", return_value=keys):
            return stage_node_fade.compile_near_fades(b"bml", b"mad", b"cam", motions={}, camera_start_frame=start,
                                                      frames=frames)

    @staticmethod
    def song_alpha(xs, start=START, frames=FRAMES, initial=255):
        distances = [x * x for x in xs[start:start + frames]]
        return sifac_stage_node_fade.simulate(5., distances, initial=initial)

    def test_without_a_preroll_frame_inside_it_is_the_modtools_document(self):
        xs = [50.] * self.START + [1.] * 30 + [50.] * (self.FRAMES - 30)
        compiled = self.compile(xs)
        self.assertNotIn("preroll", compiled)
        self.assertEqual(compiled["nodes"][0]["alpha"], self.song_alpha(xs))
        self.assertEqual((compiled["cameraStartFrame"], compiled["frames"]), (self.START, self.FRAMES))

    def test_inside_through_the_preroll_starts_at_the_simulated_alpha(self):
        # 0340 Godray_18..20 shape: the camera is inside from camera frame 0 until 20 frames into the song.
        xs = [1.] * (self.START + 20) + [50.] * (self.FRAMES - 20)
        compiled = self.compile(xs)
        node, = compiled["nodes"]
        whole = sifac_stage_node_fade.simulate(5., [x * x for x in xs])
        self.assertEqual(node["alpha"], whole[self.START:])
        self.assertEqual(node["alpha"][:21], [0] * 20 + [16])
        self.assertEqual(node["linearKeys"], sifac_stage_node_fade.linear_keys(node["alpha"]))
        self.assertEqual((compiled["cameraStartFrame"], compiled["frames"]), (self.START, self.FRAMES))
        self.assertEqual((node["framesInside"], node["framesZero"], node["minimumDistanceFrame"]), (20, 20, 0))
        self.assertEqual((node["minimumDistance"], node["prerollMinimumDistance"]), (1., 1.))
        preroll = compiled["preroll"]
        self.assertEqual(preroll["rule"], stage_node_fade.PREROLL_RULE)
        self.assertTrue(preroll["refused"].startswith("The MV camera is inside the near distance of 'Ray'"))
        other = self.song_alpha(xs)
        differ = [frame for frame in range(self.FRAMES) if node["alpha"][frame] != other[frame]]
        self.assertEqual(differ, list(range(15)))
        self.assertEqual(preroll["nodes"], [{
            "node": "Ray", "near": 5., "prerollFrames": self.START, "prerollFramesInside": self.START,
            "songFrame0Inside": True, "alphaAtSongFrame0": 0, "alphaAtSongFrame0WithoutPreroll": 239,
            "differingSongFrames": 15, "firstDifferingSongFrame": 0, "lastDifferingSongFrame": 14}])

    def test_leaving_just_before_the_song_fades_back_in(self):
        # 0340 Godray_24 shape: inside until 5 frames before song frame 0.
        xs = [1.] * (self.START - 5) + [50.] * (self.FRAMES + 5)
        compiled = self.compile(xs)
        node, = compiled["nodes"]
        self.assertEqual(node["alpha"][:11], [96, 112, 128, 144, 160, 176, 192, 208, 224, 240, 255])
        row, = compiled["preroll"]["nodes"]
        self.assertEqual((row["songFrame0Inside"], row["alphaAtSongFrame0"], row["alphaAtSongFrame0WithoutPreroll"],
                          row["differingSongFrames"], row["lastDifferingSongFrame"]), (False, 96, 255, 10, 9))

    def test_an_early_preroll_visit_is_recorded_and_changes_nothing(self):
        xs = [1.] * 10 + [50.] * (self.START - 10 + self.FRAMES)
        compiled = self.compile(xs)
        self.assertEqual(compiled["nodes"][0]["alpha"], self.song_alpha(xs))
        row, = compiled["preroll"]["nodes"]
        self.assertEqual((row["prerollFramesInside"], row["alphaAtSongFrame0"], row["differingSongFrames"],
                          row["firstDifferingSongFrame"]), (10, 255, 0, None))

    def test_a_preroll_decision_inside_the_centre_tolerance_is_still_refused(self):
        xs = [1.] * 10 + [5.] + [50.] * (self.START - 11 + self.FRAMES)
        with self.assertRaisesRegex(ValueError, "at song frame 10; the decision is closer than the centre tolerance"
                                                r".* \(near-fade pre-roll rule: .* song frame 0 is camera frame 40\)"):
            self.compile(xs)

    def test_other_refusals_are_not_answered(self):
        xs = [1.] * self.START + [50.] * (self.FRAMES - 1)  # the camera ends one frame before the song does
        with self.assertRaisesRegex(ValueError, "ends before the last song frame"):
            self.compile(xs)


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK (see test_stage_material_blend).")
class StockNodeAlphaTests(unittest.TestCase):
    """The node alpha program, its property and the install channels on a stock-template stage."""

    NAMES = ["lit_mt", "ray_mt", "glow_mt", "shadow_mt", "plain_mt"]
    STATES = {"lit_mt": ST011["akanuno_mt"], "ray_mt": ST011["godray01_mt"], "glow_mt": ST011["candleflare_mt"],
              "shadow_mt": ST011["shadow_mt"], "plain_mt": mad_state(0, 0xf1, 0xe6, [128, 1, 127, 6], 0)}

    @classmethod
    def setUpClass(cls):
        from stage_scene_hierarchy import replace_hierarchy

        folder = Path(_STOCK)
        shader, = [obj for obj in UnityPy.load((folder / "stage-shader.unity3d").read_bytes()).objects
                   if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/Stage"]
        cls.template, = [obj for obj in UnityPy.load((folder / "laser-shader.unity3d").read_bytes()).objects
                         if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
        nodes = [{"name": "Root", "parent": None}] + [{"name": name.removesuffix("_mt").title(), "parent": 0,
                                                       "submeshes": [{**QUAD, "material": index}]}
                                                      for index, name in enumerate(cls.NAMES)]
        cls.document = {"nodes": nodes, "materials": [{"name": name, "texture": 0, "color": [1., 1., 1., 1.]}
                                                      for name in cls.NAMES]}
        image = Image.new("RGBA", (4, 4), (200, 100, 50, 255))
        cls.raw, _ = replace_hierarchy((folder / "stage.unity3d").read_bytes(), cls.document, [image],
                                       emission_shader=shader, emission_colors={"lit_mt": (0., 0., 0., 1.)},
                                       lights=_LIGHTS, specular={})
        stage = stage_of(cls.STATES, emission={"lit_mt"})
        cls.plan, cls.sources = plan_source_render_states(cls.STATES, stage), stage["sourceMaterialEmission"]
        cls.default, cls.default_receipt = bind_source_render_states(cls.raw, cls.plan, cls.sources, cls.template)
        cls.written, cls.receipt = bind_source_render_states(cls.raw, cls.plan, cls.sources, cls.template,
                                                             node_alpha=frozenset({"ray_mt"}))

    @staticmethod
    def shaders(raw):
        return {obj.peek_name(): obj.read_typetree() for obj in UnityPy.load(raw).objects if obj.type.name == "Shader"}

    @staticmethod
    def floats(raw):
        return {obj.peek_name(): dict(obj.read_typetree()["m_SavedProperties"]["m_Floats"])
                for obj in UnityPy.load(raw).objects if obj.type.name == "Material"}

    def test_default_binding_is_unchanged_by_the_new_keyword(self):
        again, receipt = bind_source_render_states(self.raw, self.plan, self.sources, self.template, node_alpha=frozenset())
        self.assertEqual(again, self.default)
        self.assertEqual(receipt, self.default_receipt)
        self.assertNotIn("nodeAlpha", receipt)
        self.assertNotIn(NODE_ALPHA, {prop["m_Name"] for prop in
                                      self.shaders(self.default)[BUILTIN]["m_ParsedForm"]["m_PropInfo"]["m_Props"]})

    def test_option_declares_the_float_and_saves_one_on_every_builtin_material(self):
        shaders = self.shaders(self.written)
        props = {prop["m_Name"]: prop for prop in shaders[BUILTIN]["m_ParsedForm"]["m_PropInfo"]["m_Props"]}
        self.assertEqual((props[NODE_ALPHA]["m_Type"], props[NODE_ALPHA]["m_DefValue[0]"]), (2, 1.))
        self.assertNotIn(NODE_ALPHA, {prop["m_Name"] for prop in
                                      shaders[BUILTIN_CUTOUT]["m_ParsedForm"]["m_PropInfo"]["m_Props"]})
        floats = self.floats(self.written)
        self.assertEqual({name for name, values in floats.items() if NODE_ALPHA in values},
                         {"ray_mt", "glow_mt", "plain_mt"})
        self.assertTrue(all(values[NODE_ALPHA] == 1. for values in floats.values() if NODE_ALPHA in values))
        self.assertEqual(self.receipt["nodeAlpha"]["materials"], ["ray_mt"])
        self.assertEqual(self.receipt["nodeAlpha"]["savedDefault"], ["glow_mt", "plain_mt", "ray_mt"])
        self.assertEqual({key: self.receipt[key] for key in ("schema", "rule", "cull", "materials")},
                         {key: self.default_receipt[key] for key in ("schema", "rule", "cull", "materials")})
        faded = [program.m_ProgramCode for program in programs(shaders[BUILTIN]) if program.m_ProgramCode]
        self.assertTrue(faded and all(b"sifacColor.w * _NodeAlpha, 0.0, 1.0)" in code for code in faded))

    def test_plain_or_cutout_materials_are_refused(self):
        for name in ("plain_mt", "shadow_mt", "lit_mt"):
            with self.subTest(name), self.assertRaisesRegex(ValueError, "cannot be realized"):
                bind_source_render_states(self.raw, self.plan, self.sources, self.template,
                                          node_alpha=frozenset({name}))

    def test_install_channels_follow_the_material_channels(self):
        from stage_node_fade import node_alpha_channels
        from stage_timeline_materials import material_binding
        from stage_timeline_transforms import transform_tree

        env = UnityPy.load(self.written)
        rig, _, transforms, _ = transform_tree(env)
        paths = {path.rsplit("/", 1)[-1]: path for path in transforms if path}
        keys = alpha_keys([[0, 255], [16, 15], [17, 0], [60, 0]])
        document = {"duration": 2., "nodeAlphaCurves": [{"path": paths["Ray"], "property": NODE_ALPHA, "keys": keys}]}
        taken = [(material_binding(paths["Ray"], "_TintColor", lane), [[0, 1, 0, 0, True]]) for lane in range(4)]
        (binding, got), = node_alpha_channels(rig.assets_file, transforms, document, taken)
        self.assertEqual((binding, got), (node_alpha_binding(paths["Ray"]), keys))
        glow = {**document, "nodeAlphaCurves": [{"path": paths["Glow"], "property": NODE_ALPHA, "keys": keys}]}
        self.assertEqual(len(node_alpha_channels(rig.assets_file, transforms, glow)), 1)
        for path, message in ((paths["Shadow"], "does not declare the float"), (paths["Lit"], "does not declare"),
                              ("Missing", "does not exist")):
            with self.subTest(path), self.assertRaisesRegex(ValueError, message):
                node_alpha_channels(rig.assets_file, transforms,
                                    {**document, "nodeAlphaCurves": [{**document["nodeAlphaCurves"][0], "path": path}]})
        bad = [[0, 1.5, 0, 0]]
        with self.assertRaisesRegex(ValueError, "outside 0..1"):
            node_alpha_channels(rig.assets_file, transforms,
                                {**document, "nodeAlphaCurves": [{"path": paths["Ray"], "property": NODE_ALPHA,
                                                                  "keys": bad}]})
        with self.assertRaisesRegex(ValueError, "share a Unity binding"):
            node_alpha_channels(rig.assets_file, transforms, document, [(node_alpha_binding(paths["Ray"]), keys)])
        default_rig, _, default_transforms, _ = transform_tree(UnityPy.load(self.default))
        with self.assertRaisesRegex(ValueError, "does not declare the float"):
            node_alpha_channels(default_rig.assets_file, default_transforms, document)

    def test_install_default_refuses_a_document_with_node_alpha_curves(self):
        from stage_timeline_transforms import install

        with self.assertRaisesRegex(ValueError, "install them with node_alpha=True"):
            install(self.written, b"", b"", {"duration": 1., "curves": [], "materialCurves": [],
                                             "nodeAlphaCurves": []})

    def test_gles_probe_scales_only_the_alpha(self):
        gles = gles_context()
        default_code, = [program.m_ProgramCode for program in programs(self.shaders(self.default)[BUILTIN])
                         if program.m_Keywords == ["_VERTEX_COLOR_ON"] and program.m_ProgramCode]
        code, = [program.m_ProgramCode for program in programs(self.shaders(self.written)[BUILTIN])
                 if program.m_Keywords == ["_VERTEX_COLOR_ON"] and program.m_ProgramCode]
        generator = random.Random(1411)
        texels = np.array([[generator.randrange(256) for _ in range(3)] + [index] for index in range(256)],
                          dtype=np.uint8).reshape(16, 16, 4)
        base, faded = gles.link(default_code), gles.link(code)
        vertex_color, tint, emission = (.5, .75, 1., .8), (1., .6, .3, .9), (.02, .04, .06, 1.)
        uniforms = {"_TintColor": tint, "_EmissiveColor": emission}
        reference = gles.render(base, texels, vertex_color, uniforms)
        self.assertTrue(np.array_equal(gles.render(faded, texels, vertex_color, {**uniforms, NODE_ALPHA: (1.,)}),
                                       reference))
        for alpha in (0, 15, 191, 240):
            value = float(F32(alpha / 255))
            gpu = gles.render(faded, texels, vertex_color, {**uniforms, NODE_ALPHA: (value,)})
            cpu = cpu_builtin(texels, vertex_color, tint, emission)
            cpu[..., 3] = np.clip(F32(texels[..., 3].astype(F32) / F32(255)) * F32(F32(vertex_color[3]) * F32(tint[3]))
                                  * F32(value), F32(0), F32(1))
            self.assertTrue(np.array_equal(gpu[..., :3], reference[..., :3]), alpha)
            self.assertLessEqual(float(np.abs(gpu - cpu).max()), 2e-6, alpha)
            if alpha == 0:
                self.assertTrue((gpu[..., 3] == 0).all())


if __name__ == "__main__":
    unittest.main()
