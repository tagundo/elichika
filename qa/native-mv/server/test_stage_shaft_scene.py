"""Host checks for registered shaft vertex packing and source score gates."""

from copy import deepcopy
from math import radians, tan
import unittest

from stage_scene_motion import SHAFT_ALPHA_PROPERTY
from stage_shaft_scene import MATERIAL, _params, add_shaft_meshes, shaft_alpha_curves


class StageShaftSceneTests(unittest.TestCase):
    def setUp(self):
        self.stage = {
            "hierarchy": {
                "nodes": [{"name": "Rig", "parent": None},
                          {"name": "Left", "parent": 0}, {"name": "Right", "parent": 0}],
                "materials": [{"name": "Fixture", "texture": None, "color": [1., 1., 1., 1.]}],
            },
            "textures": [],
        }
        self.cue = {"start": 12., "end": 24., "targets": ["Rig/Left", "Rig/Right"],
                    "shaft": {"axis": [0., 0., -1.], "length": 10., "halfWidth": 1.25,
                              "innerHalfAngle": 0., "outerHalfAngle": radians(7.5),
                              "angularExponent": 1., "depthFadeDistance": 1.,
                              "radialCoefficients": [1., -1., 11.]},
                    "baseLightRgba": [1., 1., 1., 1.], "baseLightIntensity": 1.}

    def test_mounts_four_white_verts_to_each_original_anchor(self):
        original = deepcopy(self.stage)
        stage, schedule = add_shaft_meshes(self.stage, [self.cue, {**self.cue, "start": 24., "end": 36.}])
        self.assertEqual(self.stage, original)
        self.assertEqual(stage["hierarchy"]["nodes"][:3], original["hierarchy"]["nodes"])
        self.assertEqual([node["parent"] for node in stage["hierarchy"]["nodes"][3:]], [1, 2])
        for node in stage["hierarchy"]["nodes"][3:]:
            draw, = node["submeshes"]
            self.assertEqual(draw["positions"], [[-1.25, 1.25, 0.], [1.25, -1.25, 0.],
                                                 [-1.25, 1.25, -10.], [1.25, -1.25, -10.]])
            self.assertEqual(draw["triangles"], [[0, 2, 1], [1, 2, 3]])
            self.assertEqual(draw["colors"], [[1., 1., 1., 1.]] * 4)
            self.assertEqual(draw["material"], 1)
        self.assertEqual([row["path"] for row in schedule["emitters"]], ["Rig/Left/ShaftMesh", "Rig/Right/ShaftMesh"])
        self.assertEqual(schedule["emitters"][0]["localBounds"],
                         {"center": [0., 0., -5.], "extents": [1.25, 1.25, 6.25]})
        gate, = schedule["materialGates"]
        self.assertEqual(gate["material"], MATERIAL)
        self.assertEqual(gate["settings"]["alphaIntervals"], [[12., 36.]])
        self.assertEqual(stage["hierarchy"]["materials"][1]["color"], [1., 1., 1., 0.])

    def test_separate_score_gates_receive_separate_materials(self):
        later = {**self.cue, "start": 30., "end": 36., "targets": ["Rig/Left"]}
        _, schedule = add_shaft_meshes(self.stage, [self.cue, later])
        self.assertEqual([gate["settings"]["alphaIntervals"] for gate in schedule["materialGates"]],
                         [[[12., 24.], [30., 36.]], [[12., 24.]]])

    def test_separates_radial_shape_and_source_alpha_from_score_gate(self):
        cue = {**self.cue, "baseLightRgba": [1., .5, .25, .4],
               "shaft": {**self.cue["shaft"], "radialCoefficients": [2., -.5, 8.], "lightRadius": .25}}
        _, schedule = add_shaft_meshes(self.stage, [cue])
        gate, = schedule["materialGates"]
        floats, vectors = _params(gate)
        self.assertEqual(floats[SHAFT_ALPHA_PROPERTY], 0.)
        self.assertEqual(vectors["_ShaftLightColor"], dict(zip("rgba", cue["baseLightRgba"])))
        self.assertEqual(vectors["_ShaftRadialFalloff"], {"r": 2., "g": -.5, "b": 8., "a": .25})
        self.assertAlmostEqual(vectors["_ShaftConeCos"]["b"], .25 / tan(radians(3.75)))

    def test_rejects_missing_anchor_and_shaft_profile_changes(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            add_shaft_meshes(self.stage, [{**self.cue, "targets": ["Rig/Missing"]}])
        changed = {**self.cue, "shaft": {**self.cue["shaft"], "halfWidth": 2.}}
        with self.assertRaisesRegex(ValueError, "changing render settings"):
            add_shaft_meshes(self.stage, [self.cue, changed])

    def test_score_gate_steps_alpha_and_holds_through_score_end(self):
        later = {**self.cue, "start": 48., "end": 72.}
        _, schedule = add_shaft_meshes(self.stage, [self.cue, later])
        self.assertEqual(shaft_alpha_curves(schedule["materialGates"], 72.), [
            {"material": MATERIAL, "property": SHAFT_ALPHA_PROPERTY,
             "keys": [[0., 0., 0., 0., True], [12., 1., 0., 0., True], [24., 0., 0., 0., True],
                      [48., 1., 0., 0., True]]},
        ])
