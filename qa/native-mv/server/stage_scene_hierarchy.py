"""Author a rigid stage hierarchy in a compatible Unity 2018 Android scene."""

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path

from PIL import Image
import UnityPy

from stage_scene_fixture import read_stock_stage, require, scene_identity
from stage_scene_mesh import (
    MAX_MATERIALS, MAX_TRIANGLES, MAX_VERTICES, _append_object, _load_pngs, _local_materials, _write_geometry,
)
import mv_studio_native_assets as native


RIG_ROOT = "ElichikaStageRig"
MAX_JOINTS = 512
MAX_DRAWS = 256


def _pointer(path, file=0):
    return {"m_FileID": file, "m_PathID": path}


def _vector(node, field, default):
    value = node.get(field, list(default))
    require(isinstance(value, list) and len(value) == len(default)
            and all(type(item) in (int, float) and math.isfinite(item) and abs(item) <= 10_000 for item in value),
            f"Stage joint has an invalid {field}.")
    return value


def _joints(document, count):
    nodes = document.get("nodes") if isinstance(document, dict) else None
    require(isinstance(nodes, list) and 0 < len(nodes) <= MAX_JOINTS, "The stage needs a bounded list of joints.")
    known, paths, draws = set(), [], 0
    for index, node in enumerate(nodes):
        require(isinstance(node, dict) and not node.keys() - {"name", "parent", "translation", "rotation", "scale", "submeshes", "readable"},
                "A stage joint has unsupported attributes.")
        name, parent = node.get("name"), node.get("parent")
        require(isinstance(name, str) and 0 < len(name) <= 64 and name.isprintable()
                and "/" not in name and "\\" not in name and name not in {".", ".."}, "A stage joint name is invalid.")
        require(parent is None or type(parent) is int and 0 <= parent < index, "Each stage joint needs an earlier parent.")
        require((parent, name) not in known, "Stage siblings must have unique names.")
        known.add((parent, name))
        paths.append(name if parent is None else paths[parent] + "/" + name)
        require(len(paths[-1].encode("utf-8")) <= 512, "A stage joint path is too long.")
        parts = node.get("submeshes", [])
        require(isinstance(parts, list) and len(parts) <= MAX_MATERIALS
                and all(isinstance(part, dict) and type(part.get("material")) is int and 0 <= part["material"] < count
                        for part in parts), "Each rigid draw needs a valid stage material slot.")
        readable = node.get("readable", False)
        require(type(readable) is bool and (not readable or name == "BeamMesh" and len(parts) == 1),
                "Only a dedicated single-draw BeamMesh can request readable geometry.")
        draws += len(parts)
    require(0 < draws <= MAX_DRAWS, "The stage must have a bounded number of rigid draws.")
    return nodes, paths


def _palette(document, textures):
    materials = document.get("materials") if isinstance(document, dict) else None
    if materials is None:
        return textures, None, None
    require(isinstance(materials, list) and 0 < len(materials) <= MAX_MATERIALS,
            "The hierarchy material palette has an unsupported size.")
    white = Image.new("RGBA", (1, 1), (255, 255, 255, 255))
    images, names, tints = [], [], []
    for material in materials:
        require(isinstance(material, dict) and not material.keys() - {"name", "texture", "color"},
                "A stage material has unsupported attributes.")
        name, index = material.get("name"), material.get("texture")
        require(isinstance(name, str) and 0 < len(name) <= 128 and name.isprintable(), "Invalid stage material name.")
        require(index is None or type(index) is int and 0 <= index < len(textures), "Invalid stage texture index.")
        tint = _vector(material, "color", (1, 1, 1, 1))
        require(all(0 <= lane <= 1 for lane in tint), "Stage material tint must be between zero and one.")
        names.append(name)
        images.append(white if index is None else textures[index])
        tints.append(tint)
    return images, names, tints


def _transform(template, node, game, parent, children):
    tree = template.read_typetree()
    rotation = _vector(node, "rotation", (0, 0, 0, 1))
    require(abs(sum(value * value for value in rotation) - 1) <= 0.001, "Stage joint rotation must be a unit quaternion.")
    scale = _vector(node, "scale", (1, 1, 1))
    require(all(abs(value) > 0.00001 for value in scale), "Stage joint scale cannot be singular.")
    tree.update(m_GameObject=_pointer(game), m_Father=_pointer(parent),
                m_Children=[_pointer(child) for child in children],
                m_LocalPosition=dict(zip("xyz", _vector(node, "translation", (0, 0, 0)))),
                m_LocalRotation=dict(zip("xyzw", rotation)), m_LocalScale=dict(zip("xyz", scale)))
    return tree


def _component_paths(env, root_id, expected):
    root = next(obj for obj in env.objects if obj.type.name == "GameObject" and obj.path_id == root_id)
    objects = root.assets_file.objects
    transform = next(objects[ref.component.m_PathID] for ref in root.read().m_Component
                     if objects[ref.component.m_PathID].type.name == "Transform")
    found = {}

    def visit(node, prefix):
        for ref in node.read().m_Children:
            child = ref.deref()
            child_ref = child.read()
            game = child_ref.m_GameObject.read()
            path = prefix + game.m_Name
            parts = {item.component.deref().type.name: item.component.deref() for item in game.m_Component}
            require(child_ref.m_Father.m_PathID == node.path_id, "A serialized stage child cannot resolve its parent.")
            found[path] = 0
            if "MeshFilter" in parts:
                mesh = parts["MeshFilter"].read().m_Mesh.read()
                materials = parts["MeshRenderer"].read().m_Materials
                require(len(mesh.m_SubMeshes) == len(materials) and all(item.read() is not None for item in materials),
                        "A serialized rigid draw has incomplete mesh or material bindings.")
                found[path] = len(materials)
            visit(child, path + "/")

    visit(transform, "")
    require(found == expected, "The written rigid stage hierarchy did not round-trip.")


def replace_hierarchy(raw, document, textures):
    """Return UnityFS with joint-local rigid geometry and a stable stage scene identity."""
    images, names, tints = _palette(document, textures)
    nodes, paths = _joints(document, len(images))
    expected_scene = scene_identity(raw)
    env = UnityPy.load(raw)
    objects = env.objects
    renderers = [obj for obj in objects if obj.type.name == "MeshRenderer"]
    filters = [obj for obj in objects if obj.type.name == "MeshFilter"]
    require(len(renderers) == len(filters) == 1 and not any(obj.type.name == "SkinnedMeshRenderer" for obj in objects),
            "Use a scene template with one static renderer and filter.")
    renderer, filter_ = renderers[0], filters[0]
    scene = renderer.assets_file
    filter_tree = filter_.read_typetree()
    renderer_tree = renderer.read_typetree()
    require(filter_.assets_file is scene and filter_tree["m_GameObject"] == renderer_tree["m_GameObject"]
            and not renderer_tree["m_StaticBatchInfo"]["subMeshCount"], "The stage template renderer cannot be replaced.")
    game = scene.objects[filter_tree["m_GameObject"]["m_PathID"]]
    ground = game.read_typetree()
    mesh = filter_.read().m_Mesh.deref()
    roots = [obj for obj in scene.objects.values() if obj.type.name == "Transform"
             and not obj.read().m_Father.m_PathID]
    require(len(roots) == 1 and not any(obj.type.name == "GameObject" and obj.read().m_Name == RIG_ROOT
                                        for obj in scene.objects.values()), "The stage template root is ambiguous.")
    original_root = roots[0]
    materials = _local_materials(renderer, mesh.assets_file, images, names=names, tints=tints)
    mesh_file_id = filter_tree["m_Mesh"]["m_FileID"]
    mesh_id = max(mesh.assets_file.objects) + 1
    root_id = max(scene.objects) + 1
    root_transform_id = root_id + 1
    game_ids = [root_id + 2 + 4 * index for index in range(len(nodes))]
    children = defaultdict(list)
    for index, node in enumerate(nodes):
        parent = node.get("parent")
        children[root_transform_id if parent is None else game_ids[parent] + 1].append(game_ids[index] + 1)

    parent_tree = original_root.read_typetree()
    parent_tree["m_Children"].append(_pointer(root_transform_id))
    original_root.save_typetree(parent_tree)
    _append_object(game, root_id, {**ground, "m_Name": RIG_ROOT, "m_Component": [{"component": _pointer(root_transform_id)}]})
    _append_object(original_root, root_transform_id, _transform(original_root, {}, root_id, original_root.path_id,
                                                                children[root_transform_id]))
    game.save_typetree({**ground, "m_IsActive": False})

    vertices = triangles = draws = 0
    expected = {}
    for node, path, game_id in zip(nodes, paths, game_ids):
        transform_id, filter_id, renderer_id = range(game_id + 1, game_id + 4)
        parent = node.get("parent")
        parent_id = root_transform_id if parent is None else game_ids[parent] + 1
        _append_object(original_root, transform_id, _transform(original_root, node, game_id, parent_id, children[transform_id]))
        components = [transform_id]
        parts = node.get("submeshes", [])
        expected[path] = len(parts)
        if parts:
            indexes = [part["material"] for part in parts]
            geometry = {"submeshes": [{key: value for key, value in part.items() if key != "material"} for part in parts]}
            new_mesh = _append_object(mesh, mesh_id)
            counts = _write_geometry(new_mesh, geometry, len(parts), name=node["name"], readable=node.get("readable", False))
            vertices += counts[0]
            triangles += counts[1]
            draws += len(parts)
            require(vertices <= MAX_VERTICES and triangles <= MAX_TRIANGLES, "The rigid stage exceeds the supported geometry size.")
            _append_object(filter_, filter_id, {**filter_tree, "m_GameObject": _pointer(game_id),
                                                "m_Mesh": _pointer(mesh_id, mesh_file_id)})
            _append_object(renderer, renderer_id, {**renderer_tree, "m_GameObject": _pointer(game_id),
                                                   "m_Materials": [materials[index] for index in indexes],
                                                   "m_LightmapIndex": 65535})
            mesh_id += 1
            components += [filter_id, renderer_id]
        _append_object(game, game_id, {**ground, "m_Name": node["name"],
                                      "m_Component": [{"component": _pointer(path)} for path in components]})

    written = env.file.save(packer="lz4")
    require(scene_identity(written) == expected_scene, "The written rig changed the original stage scene identity.")
    _component_paths(UnityPy.load(written), root_id, expected)
    return written, {"root": RIG_ROOT, "joints": len(nodes), "draws": draws, "vertices": vertices, "triangles": triangles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("stock-pack", "catalog", "hierarchy", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--texture", type=Path, action="append", default=[])
    args = parser.parse_args()
    require(len(args.texture) <= MAX_MATERIALS, "Unsupported number of stage material textures.")
    raw = read_stock_stage(args.stock_pack, args.catalog)
    document = json.loads(native._read(args.hierarchy, ".json", 32 << 20))
    written, result = replace_hierarchy(raw, document, _load_pngs(args.texture))
    with args.output.open("xb") as output:
        output.write(written)
    print(json.dumps({**result, "sha256": hashlib.sha256(written).hexdigest()}))


if __name__ == "__main__":
    main()
