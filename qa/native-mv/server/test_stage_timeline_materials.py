"""Check material slot subdivision and the stock scalar AnimationClip layout."""

import os
from hashlib import sha256
from pathlib import Path
import unittest
from zlib import crc32

from PIL import Image
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

from stage_scene_hierarchy import replace_hierarchy
from stage_timeline_materials import MATERIAL_TARGETS_SCHEMA, material_binding, material_target_geometry
from stage_timeline_materials import split_material_renderers
from stage_timeline_transforms import stream_motion, transform_tree
from webtools.core.model_animation import _evaluate, _streamed


def stage_draws(raw):
    env = UnityPy.load(raw)
    rig, _, paths, _ = transform_tree(env)
    result = {}
    for path, transform in paths.items():
        node = rig.assets_file.objects[transform["m_GameObject"]["m_PathID"]].read()
        parts = {component.component.type.name: component.component.read() for component in node.m_Component}
        if "MeshFilter" not in parts:
            continue
        mesh = parts["MeshFilter"].m_Mesh.read()
        materials = [ref.read().m_Name for ref in parts["MeshRenderer"].m_Materials]
        reader = MeshHandler(mesh)
        reader.process()
        draws = []
        for i, (submesh, triangles) in enumerate(zip(mesh.m_SubMeshes, reader.get_triangles())):
            start, count = submesh.firstVertex, submesh.vertexCount
            channels = [getattr(reader, key, None) for key in
                        ("m_Vertices", "m_Normals", "m_Tangents", "m_Colors", "m_UV0", "m_UV1", "m_UV2")]
            draws.append((materials[i], [item[start:start + count] for item in channels if item is not None],
                          [tuple(index - start for index in face) for face in triangles]))
        result[path] = draws
    return result, paths


def stage_document():
    def part(material, x):
        return {"material": material, "positions": [[x, 0, 0], [x + .5, 0, 0], [x, .5, 0]],
                "triangles": [[0, 2, 1]], "uv0": [[0, .25], [.5, .75], [1, 1]]}

    return {"nodes": [
        {"name": "Moving", "parent": None, "translation": [1, 2, 3], "scale": [2, 3, 4],
         "submeshes": [part(0, 1), part(1, 2), part(0, 3)]},
        {"name": "Sibling", "parent": 0, "rotation": [0, 1, 0, 0], "submeshes": [part(1, 4)]},
    ], "materials": [{"name": "Unkeyed", "texture": 0}, {"name": "Animated", "texture": 0}]}


class NativeStageMaterialTimelineTest(unittest.TestCase):
    def test_only_affected_slots_move_and_shared_material_gets_all_targets(self):
        original = stage_document()
        split, targets = split_material_renderers(original, ["Animated"])
        self.assertEqual(targets, {"Animated": ["Moving/ElichikaMaterialSlot_01", "Moving/Sibling"]})
        self.assertEqual(split["nodes"][0]["translation"], [1, 2, 3])
        self.assertEqual(split["nodes"][0]["submeshes"], [])
        self.assertEqual(split["nodes"][1], original["nodes"][1])
        self.assertEqual([child["submeshes"][0] for child in split["nodes"][2:]],
                         original["nodes"][0]["submeshes"])
        with self.assertRaisesRegex(ValueError, "unique palette"):
            split_material_renderers(original, ["Missing"])

    @unittest.skipUnless(os.getenv("ELICHIKA_TEST_NEUTRAL_LIGHTMAP_STAGE"), "Android stage fixture unavailable")
    def test_serialized_draws_keep_vertex_channels_indexes_materials_and_parent_transform(self):
        raw = Path(os.environ["ELICHIKA_TEST_NEUTRAL_LIGHTMAP_STAGE"]).read_bytes()
        original = stage_document()
        split, targets = split_material_renderers(original, ["Animated"])
        images = [Image.new("RGBA", (1, 1), (40, 100, 170, 255))]
        old, old_receipt = replace_hierarchy(raw, original, images, neutral_lightmap=True)
        new, new_receipt = replace_hierarchy(raw, split, images, neutral_lightmap=True)
        before, old_paths = stage_draws(old)
        after, new_paths = stage_draws(new)
        self.assertEqual({k: new_receipt[k] for k in ("draws", "vertices", "triangles")},
                         {k: old_receipt[k] for k in ("draws", "vertices", "triangles")})
        self.assertEqual(after["Moving/Sibling"], before["Moving/Sibling"])
        channels = ("m_LocalPosition", "m_LocalRotation", "m_LocalScale")
        for channel in channels:
            self.assertEqual(new_paths["Moving"][channel], old_paths["Moving"][channel])
        for i, draw in enumerate(before["Moving"]):
            name = f"Moving/ElichikaMaterialSlot_{i:02d}"
            self.assertEqual(after[name], [draw])
            self.assertEqual([list(new_paths[name][key].values()) for key in channels],
                             [[0., 0., 0.], [0., 0., 0., 1.], [1., 1., 1.]])
        env = UnityPy.load(new)
        rig, _, paths, _ = transform_tree(env)
        geometry = {key: new_receipt[key] for key in ("draws", "vertices", "triangles")}
        descriptor = {"schema": MATERIAL_TARGETS_SCHEMA, "stageSha256": sha256(new).hexdigest(),
                      "geometry": geometry, "targets": targets}
        self.assertEqual(material_target_geometry(new, rig.assets_file, paths, descriptor), (targets, geometry))
        with self.assertRaisesRegex(ValueError, "different stage"):
            material_target_geometry(old, rig.assets_file, paths, descriptor)
        with self.assertRaisesRegex(ValueError, "source inventory"):
            material_target_geometry(new, rig.assets_file, paths, {**descriptor, "geometry": {"draws": 1}})

    def test_packed_scalar_tracks_include_uv_offset_axis_and_hold(self):
        path = "Moving/ElichikaMaterialSlot_01"
        tint = material_binding(path, "_TintColor", 0)
        uv = material_binding(path, "_MainTex_ST", 3)
        self.assertEqual(tint, {"path": crc32(path.encode()), "attribute": 16840390,
                                "script": {"m_FileID": 0, "m_PathID": 0},
                                "typeID": 23, "customType": 22, "isPPtrCurve": 0})
        self.assertEqual(uv["attribute"] >> 28, 3)
        _, bindings, endpoints, words = stream_motion(
            {"duration": 4, "curves": []}, {},
            [(tint, [[0, 0, 0, 0, True], [2, 1, 0, 0, True]]), (uv, [[0, -.25, 0, 0, True]])])
        self.assertEqual(bindings, [tint, uv])
        decoded = _streamed({"curveCount": len(endpoints), "data": words}, None)
        self.assertEqual([_evaluate(decoded[0], t) for t in [0, 1.99, 2, 3]], [0., 0., 1., 1.])
        self.assertEqual(_evaluate(decoded[1], 3), -.25)


if __name__ == "__main__":
    unittest.main()
