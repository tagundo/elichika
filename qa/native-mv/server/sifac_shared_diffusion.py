"""Move an authored diffusion carrier's materials into loaded stage resources."""

from hashlib import sha256
from pathlib import PurePosixPath

import UnityPy
from UnityPy.files.SerializedFile import SerializedFile
from UnityPy.streams import EndianBinaryReader

from stage_scene_fixture import parsed_scene_identity, require
from stage_scene_hierarchy import RIG_ROOT, _pointer
from stage_shader_emission import _append


MARKER = "ElichikaSifacDiffusion"
PASSES = ("Downsample", "FilterX", "FilterY", "Composite")
SHADER_PREFIX = "Hidden/Elichika/SifacDiffusion/"
_KEYWORD = "_VERTEX_COLOR_ON"
_MAX_STAGE_BYTES = 128 << 20


def _named(scope, klass, name):
    matches = [obj for obj in scope if obj.type.name == klass and obj.peek_name() == name]
    require(len(matches) == 1, f"Expected one native {klass} named {name}.")
    return matches[0]


def _local(file, ref, klass):
    obj = file.objects.get(ref["m_PathID"]) if ref["m_FileID"] == 0 else None
    require(obj is not None and obj.type.name == klass, f"Expected one local {klass} reference.")
    return obj


def _carrier(env, marker_name=MARKER):
    marker = _named(env.objects, "GameObject", marker_name)
    file = marker.assets_file
    game = marker.read_typetree(check_read=True)
    require(game["m_IsActive"] and len(game["m_Component"]) == 2,
            "The camera pass carrier must remain an active object without geometry.")
    components = [row["component"] for row in game["m_Component"]]
    node = _local(file, components[0], "Transform").read_typetree(check_read=True)
    renderer = _local(file, components[1], "MeshRenderer")
    renderer_tree = renderer.read_typetree(check_read=True)
    parent = _local(file, node["m_Father"], "Transform").read_typetree(check_read=True)
    root = _local(file, parent["m_GameObject"], "GameObject")
    require(root.peek_name() == RIG_ROOT and components[0] in parent["m_Children"]
            and node["m_GameObject"] == _pointer(marker.path_id)
            and not renderer_tree["m_Enabled"] and renderer_tree["m_GameObject"] == _pointer(marker.path_id)
            and len(renderer_tree["m_Materials"]) == len(PASSES),
            "The camera pass carrier lost its original rig or drawless configuration.")
    return marker, renderer, renderer_tree


def _same_type(left, right):
    fields = ("m_Level", "m_Type", "m_Name", "m_ByteSize", "m_Version", "m_MetaFlag")
    a, b = left.serialized_type, right.serialized_type
    require(left.type == right.type and tuple(left.version[:2]) == tuple(right.version[:2]) == (2018, 4)
            and int(left.assets_file.target_platform) == int(right.assets_file.target_platform) == 13
            and left.assets_file.header.version == right.assets_file.header.version == 17
            and left.assets_file.header.endian == right.assets_file.header.endian == "<"
            and a.class_id == b.class_id and a.old_type_hash == b.old_type_hash
            and a.script_type_index == b.script_type_index and a.is_stripped_type == b.is_stripped_type
            and a.node is not None and b.node is not None,
            "The camera pass object has a different serialized resource type.")
    left_schema = [tuple(getattr(row, f) for f in fields) for row in a.node.traverse()]
    right_schema = [tuple(getattr(row, f) for f in fields) for row in b.node.traverse()]
    require(left_schema == right_schema, "The camera pass and trusted resource type trees differ.")


def _resource_target(env, scene, shader_source, material_source=None, *, exclude_renderer=None):
    resources = {name.casefold(): file for name, file in env.file.files.items()
                 if isinstance(file, SerializedFile) and file is not scene
                 and name.casefold().endswith(".sharedassets")}
    external = {i: resources.get(PurePosixPath(ext.name).name.casefold())
                for i, ext in enumerate(scene.externals, 1)}
    bound = {}
    for obj in scene.objects.values():
        if obj.type.name != "MeshRenderer" or obj.path_id == exclude_renderer:
            continue
        renderer = obj.read()
        for ref in renderer.m_Materials:
            resource = external.get(ref.m_FileID)
            material = resource.objects.get(ref.m_PathID) if resource is not None else None
            if material is not None and material.type.name == "Material":
                bound.setdefault(ref.m_FileID, {})[material.path_id] = material
    require(len(bound) == 1, "The stage needs one existing sharedAssets CAB bound by its renderers.")
    index, materials = next(iter(bound.items()))
    resource = external[index]
    for material in sorted(materials.values(), key=lambda item: item.path_id):
        tree = material.read_typetree(check_read=True)
        shader_ref = tree["m_Shader"]
        shader = resource.objects.get(shader_ref["m_PathID"]) if shader_ref["m_FileID"] == 0 else None
        if shader is None or shader.type.name != "Shader":
            continue
        try:
            _same_type(shader_source, shader)
            if material_source is not None:
                _same_type(material_source, material)
        except ValueError:
            continue
        return resource, index, material, shader
    raise ValueError("No already bound stage material uses a compatible local Android Shader type.")


def _non_null_pointers(value):
    if isinstance(value, dict):
        if {"m_FileID", "m_PathID"} <= value.keys() and (value["m_FileID"] or value["m_PathID"]):
            yield value
        for child in value.values():
            yield from _non_null_pointers(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _non_null_pointers(child)


def _shader_pass(obj, name, prefix=SHADER_PREFIX):
    shader = obj.read_typetree(check_read=True)
    parsed = shader["m_ParsedForm"]
    subshader, = parsed["m_SubShaders"]
    render_pass, = subshader["m_Passes"]
    require(parsed["m_Name"] == prefix + name and shader["platforms"] == [9]
            and render_pass["m_State"]["m_Name"] == name and not list(_non_null_pointers(shader)),
            "An original camera shader pass lost the expected self-contained Android ABI.")
    return shader


def _material_tree(obj, name, marker_name=MARKER):
    material = obj.read_typetree(check_read=True)
    shader_ref = material["m_Shader"]
    require(material["m_Name"] == marker_name + "_" + name and material["m_ShaderKeywords"] == _KEYWORD
            and list(_non_null_pointers(material)) == [shader_ref],
            "The source camera material is not a self-contained shader and authored controls.")
    return material


def _relocation_ids(entries, occupied):
    used = set(occupied)
    # Preserve input PathIDs when the target file has no collision.
    next_id = max((0, *used, *entries)) + 1
    keys = {}
    for path_id in entries:
        if path_id in used:
            require(next_id < 2**63, "The destination resource CAB has no free PathID.")
            keys[path_id] = next_id
            next_id += 1
        else:
            keys[path_id] = path_id
        used.add(keys[path_id])
    return keys


def _snapshot(env):
    records = {}
    opaque = {}
    external_tables = {}
    for name, entry in env.file.files.items():
        if isinstance(entry, SerializedFile):
            external_tables[name] = (entry.flags, [(ext.name, bytes(ext.guid), ext.type) for ext in entry.externals])
            for obj in entry.objects.values():
                records[(name, obj.path_id)] = (obj.class_id, obj.type_id, sha256(obj.get_raw_data()).digest())
        elif isinstance(entry, EndianBinaryReader):
            data = entry.view if hasattr(entry, "view") else entry.bytes
            opaque[name] = (entry.flags, sha256(data).digest())
        else:
            raise ValueError("The stage bundle contains an unknown native file type.")
    return records, opaque, external_tables


def apply_shared_diffusion_carrier(stage_raw):
    """Relocate shader/material pairs only, using the existing stage CAB route."""
    require(isinstance(stage_raw, bytes) and 0 < len(stage_raw) <= _MAX_STAGE_BYTES,
            "Supply a bounded native stage bundle.")
    env = UnityPy.load(stage_raw)
    identity = parsed_scene_identity(env)
    marker, renderer, renderer_tree = _carrier(env)
    scene = renderer.assets_file
    before, opaque, externals = _snapshot(env)
    scene_name = scene.name
    renderer_id = renderer.path_id
    marker_id = marker.path_id
    source, old_ids = [], []
    for name, material_ref in zip(PASSES, renderer_tree["m_Materials"], strict=True):
        material = _local(scene, material_ref, "Material")
        material_data = _material_tree(material, name)
        shader = _local(scene, material_data["m_Shader"], "Shader")
        _shader_pass(shader, name)
        source.append((name, material, material_data, shader))
        old_ids.extend((shader.path_id, material.path_id))
    require(len(set(old_ids)) == 2 * len(PASSES), "Each camera pass needs independent source objects.")
    _, first_material, _, first_shader = source[0]
    destination, external, material_template, shader_template = _resource_target(
        env, scene, first_shader, first_material, exclude_renderer=renderer_id)
    target_name = destination.name
    for _, material, _, shader in source:
        _same_type(material, material_template)
        _same_type(shader, shader_template)
    # The marker is the only scene renderer allowed to reference its four local materials.
    material_ids = {obj.path_id for _, obj, _, _ in source}
    for obj in scene.objects.values():
        if obj.type.name == "MeshRenderer" and obj.path_id != renderer_id:
            require(not any(ref.m_FileID == 0 and ref.m_PathID in material_ids
                            for ref in obj.read().m_Materials),
                    "Another native renderer references a relocated camera material.")

    paths = _relocation_ids(old_ids, destination.objects)
    passes, expected_materials = [], []
    for name, material, material_data, shader in source:
        shader_id, material_id = paths[shader.path_id], paths[material.path_id]
        shader_bytes = shader.get_raw_data()
        _append(destination, shader_template, shader_id, _shader_pass(shader, name), shader_template.type_id)
        # Reuse the trusted target type. Preserve the compiled Shader payload verbatim.
        destination.objects[shader_id].set_raw_data(shader_bytes)
        material_data["m_Shader"] = _pointer(shader_id)
        _append(destination, material_template, material_id, material_data, material_template.type_id)
        expected_materials.append(material_data)
        passes.append({"pass": name, "oldShaderPathId": shader.path_id, "oldMaterialPathId": material.path_id,
                       "shaderPathId": shader_id, "materialPathId": material_id,
                       "shaderSha256": sha256(shader_bytes).hexdigest()})
    renderer_refs = [{"m_FileID": external, "m_PathID": row["materialPathId"]} for row in passes]
    renderer_tree["m_Materials"] = renderer_refs
    renderer.save_typetree(renderer_tree)
    for path_id in old_ids:
        del scene.objects[path_id]
    result = env.file.save(packer="lz4")
    del source, renderer, marker, shader_template, material_template, shader, material, scene, destination, env

    reopened = UnityPy.load(result)
    re_marker, re_renderer, re_tree = _carrier(reopened)
    resource_seed = reopened.file.files[target_name]
    first = passes[0]
    resource, index, _, _ = _resource_target(
        reopened, re_renderer.assets_file, resource_seed.objects[first["shaderPathId"]],
        resource_seed.objects[first["materialPathId"]], exclude_renderer=renderer_id)
    require(parsed_scene_identity(reopened) == identity and re_marker.path_id == marker_id
            and re_renderer.path_id == renderer_id and re_renderer.assets_file.name == scene_name
            and resource.name == target_name and index == external and re_tree == renderer_tree,
            "The relocated camera carrier lost its scene rig or existing sharedAssets link.")
    for row, expected_material, pointer in zip(passes, expected_materials, re_renderer.read().m_Materials, strict=True):
        name = row["pass"]
        saved = resource.objects[row["materialPathId"]]
        material = _material_tree(saved, name)
        shader = _local(resource, material["m_Shader"], "Shader")
        require(pointer.deref() is saved and material == expected_material and shader.path_id == row["shaderPathId"]
                and sha256(shader.get_raw_data()).hexdigest() == row["shaderSha256"],
                "A new camera pass lost its original material settings or compiled Shader bytes.")
        old = before[(scene_name, row["oldMaterialPathId"])]
        if row["oldShaderPathId"] == row["shaderPathId"]:
            require(sha256(saved.get_raw_data()).digest() == old[2],
                    "A moved camera material changed despite retaining its local Shader pointer.")
        _shader_pass(shader, name)

    after, after_opaque, after_externals = _snapshot(reopened)
    removed = {(scene_name, pid) for pid in old_ids}
    added = {(target_name, pid) for pid in paths.values()}
    renderer_key = (scene_name, renderer_id)
    require(before.keys() - after.keys() == removed and after.keys() - before.keys() == added
            and {key for key in before.keys() & after.keys() if before[key] != after[key]} == {renderer_key}
            and opaque == after_opaque and externals == after_externals,
            "The camera carrier relocation changed unrelated stage objects or resource references.")
    return result, {"sourceSceneCAB": scene_name, "destinationSharedAssetsCAB": target_name,
                    "sceneExternalFileId": external, "markerPathId": marker_id, "rendererPathId": renderer_id,
                    "passes": passes, "unchangedSerializedObjects": len(before) - len(removed) - 1,
                    "unchangedOpaqueFiles": len(opaque), "unchangedExternalTables": len(externals),
                    "inputStageSha256": sha256(stage_raw).hexdigest(), "outputStageSha256": sha256(result).hexdigest(),
                    "nativePlaybackVerified": False}
