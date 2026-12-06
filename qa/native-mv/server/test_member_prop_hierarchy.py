"""Test mesh-free rejection and optionally round-trip an authored hand prop."""

import os
from copy import deepcopy
from pathlib import Path
import unittest

import numpy as np
from PIL import Image
import UnityPy

from member_prop_hierarchy import _children, _component, _prefab, graft
from member_prop_skin import validate_skins
from sifac_member_light_source import SCHEMA
from sifac_member_prop_lighting import apply_prop_lighting


_TEMPLATE = os.environ.get("ELICHIKA_TEST_PROP_TEMPLATE")
_MEMBER = os.environ.get("ELICHIKA_TEST_MEMBER_MODEL_TEMPLATE")
_PARTS = ("Reference", "Move", "Hips_Position", "Hips", "Spine", "Spine1", "Spine2", "LeftShoulder",
          "LeftArm", "LeftForeArm", "LeftHand")
_SOCKET = "/".join(_PARTS)
_DESTINATION = ["/".join(_PARTS[:index]) for index in range(1, len(_PARTS) + 1)]
_GRIP = {"translation": [.04, .02, -.1], "rotation": [0., 0., 0., 1.], "scale": [1., 1., 1.]}
_FIXTURE = {"materials": [{"name": "Authored Marker", "texture": 0, "color": [.5, .75, 1., 1.]}],
            "nodes": [{"name": "Marker", "parent": None, "submeshes": [{
                "material": 0, "positions": [[0., 0., 0.], [.12, 0., 0.], [0., .05, 0.]],
                "triangles": [[0, 2, 1]], "uv0": [[0, 0], [1, 0], [0, 1]]}]}]}


def _skin_fixture():
    fixture = deepcopy(_FIXTURE)
    fixture["nodes"].extend([{"name": "Handle", "parent": None},
                             {"name": "Indicator", "parent": 1, "translation": [.12, 0, 0]}])
    part = fixture["nodes"][0]["submeshes"][0]
    part.update(normals=[[0, 0, 1]] * 3, tangents=[[1, 0, 0, -1]] * 3,
                colors=[[.1, .2, .3, .4], [1, 1, 1, 1], [0, 0, 0, 0]], uv1=[[1, 0], [1, 1], [0, 0]],
                uv2=[[0, 0], [.75, 0], [1, 0]])
    unity = np.eye(4)
    inverse = unity.copy()
    inverse[0, 3] = -.12
    fixture["skins"] = [{
        "node": 0, "bones": [1, 2],
        "bindPoses": [{f"e{r}{c}": float(matrix[r, c]) for r in range(4) for c in range(4)}
                      for matrix in (unity, inverse)],
        "joints": [[0, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]],
        "weights": [[1, 0, 0, 0], [.75, .25, 0, 0], [.3, .7, 0, 0]],
    }]
    return fixture


def exercise_prefab(template):
    image = Image.new("RGBA", (8, 8), (20, 150, 215, 255))
    output, report = graft(template, _FIXTURE, [image], member=1, socket=_SOCKET,
                           target_paths=_DESTINATION, grip=_GRIP)
    original = UnityPy.load(template)
    changed = UnityPy.load(output)
    bundle, info, asset, _, model = _prefab(changed, 1)
    _, old_info, old_asset, _, _ = _prefab(original, 1)
    assert info["m_Dependencies"] == old_info["m_Dependencies"] and asset == old_asset
    assert len(info["m_PreloadTable"]) > len(old_info["m_PreloadTable"])
    assert all(pointer["m_PathID"] in bundle.assets_file.objects for pointer in info["m_PreloadTable"] if not pointer["m_FileID"])
    for name in _PARTS:
        model = _children(model)[name]
    branch = _children(model)["ElichikaHandProp"]
    for axis, expected in zip("xyz", _GRIP["translation"]):
        assert abs(branch.read_typetree()["m_LocalPosition"][axis] - expected) < 1e-7
    holder = _children(branch)["Marker"].read().m_GameObject.deref()
    assert holder.read().m_IsActive
    renderer = _component(holder, "MeshRenderer")
    mesh = _component(holder, "MeshFilter").read().m_Mesh.read()
    assert mesh.m_VertexData.m_VertexCount == 3 and renderer.read_typetree()["m_Enabled"]
    material = renderer.read().m_Materials[0].deref().read_typetree()
    assert material["m_Name"] == "Authored Marker" and "_UV2ANGLE_ON" not in material["m_ShaderKeywords"]
    assert dict(material["m_SavedProperties"]["m_Floats"])["_RimglightIntensity"] == 0.
    texture = dict(material["m_SavedProperties"]["m_TexEnvs"])["_MainTex"]["m_Texture"]
    assert bundle.assets_file.objects[texture["m_PathID"]].read().image.getpixel((2, 2)) == (20, 150, 215, 255)
    return report


class NativeMemberPropTests(unittest.TestCase):
    def test_requires_a_socket_that_is_in_the_original_avatar(self):
        with self.assertRaisesRegex(ValueError, "Avatar"):
            graft(b"", _FIXTURE, [], member=1, socket=_SOCKET, target_paths=_DESTINATION[:-1], grip=_GRIP)

    def test_requires_the_caller_to_supply_an_explicit_grip(self):
        with self.assertRaisesRegex(ValueError, "grip"):
            graft(b"", _FIXTURE, [], member=1, socket=_SOCKET, target_paths=_DESTINATION, grip={})

    def test_requires_normalized_weights_and_local_bones(self):
        fixture = _skin_fixture()
        fixture["skins"][0]["weights"][0][0] = .5
        with self.assertRaisesRegex(ValueError, "weight lanes"):
            validate_skins(fixture, fixture["nodes"])
        fixture = _skin_fixture()
        fixture["skins"][0]["bones"] = [1, 3]
        with self.assertRaisesRegex(ValueError, "bone bindings"):
            validate_skins(fixture, fixture["nodes"])

    @unittest.skipUnless(_TEMPLATE, "Set ELICHIKA_TEST_PROP_TEMPLATE to a decrypted original member prop prefab.")
    def test_synthetic_prop_round_trips_in_stock_member_prefab(self):
        result = exercise_prefab(Path(_TEMPLATE).read_bytes())
        self.assertEqual((result["bone"], result["draws"], result["vertices"]), (_SOCKET, 1, 3))

    @unittest.skipUnless(_TEMPLATE, "Set ELICHIKA_TEST_PROP_TEMPLATE to a decrypted original member prop prefab.")
    def test_import_and_retrofit_compose_the_same_source_tint(self):
        template = Path(_TEMPLATE).read_bytes()
        image = Image.new("RGBA", (4, 4), (20, 150, 215, 255))
        options = dict(member=1, socket=_SOCKET, target_paths=_DESTINATION, grip=_GRIP)
        raw, _ = graft(template, _FIXTURE, [image], **options)
        ambient = [128, 64, 192, 255]
        profile = {"schema": SCHEMA, "records": [{"kind": "ambient", "color": ambient}]}
        source = {"Authored Marker": (.5, .75, 1., 1.)}
        patched, receipt = apply_prop_lighting(raw, profile, member=1, socket=_SOCKET, source_tints=source)
        fresh, _ = graft(template, _FIXTURE, [image], **options, ambient_tint=[value / 255 for value in ambient])
        self.assertEqual(patched, fresh)
        material, = receipt["materials"]
        np.testing.assert_allclose(material["tint"], [64 / 255, 48 / 255, 192 / 255, 1.])
        self.assertEqual(material["rim"], 0.)
        again, _ = apply_prop_lighting(patched, profile, member=1, socket=_SOCKET, source_tints=source)
        self.assertIs(again, patched)

    @unittest.skipUnless(_TEMPLATE and _MEMBER, "Stock prop and member model ABI templates are required.")
    def test_synthetic_skin_round_trips_with_native_joint_and_vertex_attributes(self):
        from UnityPy.helpers.MeshHelper import MeshHandler

        template = Path(_TEMPLATE).read_bytes()
        member = UnityPy.load(Path(_MEMBER).read_bytes())
        renderer = next(obj for obj in member.objects if obj.type.name == "SkinnedMeshRenderer")
        fixture = _skin_fixture()
        image = Image.new("RGBA", (4, 4), (24, 151, 213, 255))
        output, report = graft(template, fixture, [image], member=1, socket=_SOCKET, target_paths=_DESTINATION,
                               grip=_GRIP, skin_template=renderer)
        self.assertEqual((report["draws"], report["skinnedDraws"], report["vertices"]), (1, 1, 3))
        _, _, _, _, model = _prefab(UnityPy.load(output), 1)
        for name in _PARTS:
            model = _children(model)[name]
        holder = _children(model)["ElichikaHandProp"]
        draw = _children(holder)["Marker"].read().m_GameObject.deref()
        skin = _component(draw, "SkinnedMeshRenderer").read()
        self.assertEqual([bone.read().m_GameObject.read().m_Name for bone in skin.m_Bones], ["Handle", "Indicator"])
        self.assertEqual(skin.m_RootBone.m_PathID, holder.path_id)
        self.assertAlmostEqual(skin.m_Mesh.deref().read_typetree()["m_BindPose"][1]["e03"], -.12)
        mesh = MeshHandler(skin.m_Mesh.read())
        mesh.process()
        part = fixture["nodes"][0]["submeshes"][0]
        np.testing.assert_allclose(mesh.m_Vertices, part["positions"])
        np.testing.assert_allclose(mesh.m_Normals, part["normals"])
        np.testing.assert_allclose(mesh.m_Tangents, part["tangents"])
        np.testing.assert_allclose(mesh.m_Colors, part["colors"])
        np.testing.assert_allclose(mesh.m_UV0, part["uv0"])
        np.testing.assert_allclose(mesh.m_UV1, part["uv1"])
        np.testing.assert_allclose(mesh.m_UV2, part["uv2"])
        np.testing.assert_allclose(mesh.m_BoneWeights, fixture["skins"][0]["weights"])
