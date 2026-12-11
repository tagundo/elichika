"""Install the source stage's skinned multi-joint draws on a written stage rig (A1).

``replace_hierarchy`` writes rigid draws only and keeps its single-static-renderer template check. This separate
pass runs on its output: each ``stage["skinnedDraws"]`` row (``sifac_native_stage.build_hierarchy(...,
skinned_draws=True)``) becomes a SkinnedMeshRenderer on its identity carrier node. The mesh uses the stock stage
template layout with float32 UVs (``_write_geometry``, ``UV_FLOAT32_RULE``) with the laser rig's separate bone stream
(``add_skin_stream``), the authored BML inverse binds and the row's joint weights. The renderer uses the stock member SkinnedMeshRenderer ABI
(``renderer_type`` / ``install_renderer``), the palette material of the source draw, the stock stage renderer's
sorting, probe, motion-vector and shadow fields, and the lightmap binding of the imported rigid draws.

A row gives each vertex one to four weighted joints (the Unity 2018.4 skin limit; ModTools fits the source to it):
weights finite and >= 0, summing to 1 within 1e-6, unused slots as joint 0 with weight 0. One full-weight joint
per vertex (st011 flag) is the rigid case; st014, st015 and st105 flags blend two joints, the st003 seagull up to
four. Each vertex's influences are written strongest first (ties: lower joint index), so a lower renderer
quality would keep the strongest bones; the blend is a sum, so the skinned position does not change, and a rigid
row is written byte for byte as before. The receipt counts, per bone, the vertices it weights (``verticesPerBone``)
and the largest number of weighted joints of one vertex (``maxInfluences``). A draw that ModTools fitted to four
weights (``stage["skinWeightReductions"]``, a port reduction and not a source rule) carries that record in its
receipt row as ``skinWeightReduction``, so the installed stage keeps the disclosure.
"""

import math

import numpy as np
import UnityPy

from member_prop_skin import _MATRIX_KEYS, install_renderer, renderer_type, verify_renderer
from stage_scene_fixture import require, scene_identity
from stage_scene_hierarchy import RIG_ROOT, _pointer
from stage_scene_mesh import _append_object, _write_geometry
from stage_lightmap import renderer_binding
from stage_shader_emission import _current_tree
from stage_timeline_laser import add_skin_stream


MAX_SKINNED_DRAWS = 16
MAX_BONES = 116  # as many as a stock SIFAS member SkinnedMeshRenderer binds (nico-zd skin template)
MAX_INFLUENCES = 4  # the Unity 2018.4 skin: four bone weights per vertex (install_renderer: m_Quality 4)
WEIGHT_SUM_TOLERANCE = 1e-6
SKIN_TEMPLATE_CLASS = 137
_ROW = {"node", "submesh", "bones", "bindPoses", "joints", "weights"}
_WEIGHTS = ("A skinned stage draw needs one to four weighted joints per vertex, weights summing to 1 and unused "
            "slots as joint 0 with weight 0.")
_STOCK_FIELDS = ("m_SortingLayerID", "m_SortingLayer", "m_SortingOrder", "m_RenderingLayerMask", "m_LightProbeUsage",
                 "m_ReflectionProbeUsage", "m_MotionVectors", "m_CastShadows", "m_ReceiveShadows")
_IDENTITY = {"translation": [0., 0., 0.], "rotation": [0., 0., 0., 1.], "scale": [1., 1., 1.]}


def _node_paths(nodes):
    paths = []
    for node in nodes:
        parent = node["parent"]
        paths.append(node["name"] if parent is None else paths[parent] + "/" + node["name"])
    return paths


def _rig_objects(env):
    """{path below the rig root: (Transform object, GameObject object)} of the one authored stage rig."""
    rigs = [obj for obj in env.objects if obj.type.name == "GameObject" and obj.read_typetree()["m_Name"] == RIG_ROOT]
    require(len(rigs) == 1, "The stage needs one authored rig root.")
    file = rigs[0].assets_file
    roots = [file.objects[ref["component"]["m_PathID"]] for ref in rigs[0].read_typetree()["m_Component"]]
    roots = [obj for obj in roots if obj.type.name == "Transform"]
    require(len(roots) == 1, "The authored rig root has no single Transform.")
    found = {}

    def visit(transform, prefix):
        for pointer in transform.read_typetree()["m_Children"]:
            require(pointer["m_FileID"] == 0, "A stage rig joint has an external target.")
            child = file.objects[pointer["m_PathID"]]
            game = file.objects[child.read_typetree()["m_GameObject"]["m_PathID"]]
            path = prefix + game.read_typetree()["m_Name"]
            require(path not in found, "The stage rig has an ambiguous joint path.")
            found[path] = child, game
            visit(child, path + "/")

    visit(roots[0], "")
    return file, roots[0], found


def _stock_draw(scene, rig_transforms):
    """The original stage MeshRenderer and MeshFilter that every rigid draw was copied from (outside the rig)."""
    rig_games = {game.path_id for _, game in rig_transforms.values()}
    renderers = [obj for obj in scene.objects.values() if obj.type.name == "MeshRenderer"
                 and obj.read_typetree()["m_GameObject"]["m_PathID"] not in rig_games]
    filters = [obj for obj in scene.objects.values() if obj.type.name == "MeshFilter"
               and obj.read_typetree()["m_GameObject"]["m_PathID"] not in rig_games]
    require(len(renderers) == len(filters) == 1
            and renderers[0].read_typetree()["m_GameObject"] == filters[0].read_typetree()["m_GameObject"],
            "The written stage needs its one original static renderer outside the rig.")
    return renderers[0], filters[0]


def _material_link(scene, mesh_file, rig_transforms, name):
    """The FileID/PathID link of the palette material ``name`` as the rigid stage renderers reference it."""
    links = {(ref["m_FileID"], ref["m_PathID"])
             for _, game in rig_transforms.values()
             for part in game.read_typetree()["m_Component"]
             for obj in (scene.objects[part["component"]["m_PathID"]],) if obj.type.name == "MeshRenderer"
             for ref in obj.read_typetree()["m_Materials"]}
    files = {file_id for file_id, path_id in links if mesh_file.objects.get(path_id) is not None
             and mesh_file.objects[path_id].type.name == "Material"}
    require(len(files) == 1, "The rigid stage renderers do not share one material file link.")
    matches = [obj for obj in mesh_file.objects.values() if obj.type.name == "Material"
               and obj.read_typetree()["m_Name"] == name]
    require(len(matches) == 1, f"The stage palette material '{name}' is missing or ambiguous.")
    return {"m_FileID": files.pop(), "m_PathID": matches[0].path_id}


def _skin(row, nodes, paths):
    require(isinstance(row, dict) and set(row) == _ROW, "A skinned stage draw has unsupported fields.")
    node, bones, binds = row["node"], row["bones"], row["bindPoses"]
    require(type(node) is int and 0 <= node < len(nodes) and not nodes[node].get("submeshes")
            and nodes[node]["parent"] is None
            and all(np.allclose(nodes[node].get(key, value), value, atol=1e-12, rtol=0)
                    for key, value in _IDENTITY.items()),
            "A skinned stage draw needs its own identity root carrier node.")
    require(isinstance(bones, list) and 0 < len(bones) <= MAX_BONES
            and all(type(bone) is int and 0 <= bone < len(nodes) and bone != node for bone in bones)
            and len(set(bones)) == len(bones), "A skinned stage draw has invalid bone bindings.")
    require(isinstance(binds, list) and len(binds) == len(bones)
            and all(isinstance(bind, dict) and bind.keys() == set(_MATRIX_KEYS)
                    and all(type(value) in (int, float) and math.isfinite(value) and abs(value) <= 10_000
                            for value in bind.values())
                    and all(abs(bind[key] - expected) <= 1e-6 for key, expected in zip(_MATRIX_KEYS[-4:], (0, 0, 0, 1)))
                    for bind in binds), "A skinned stage draw needs one finite affine bind matrix per bone.")
    submesh = row["submesh"]
    require(isinstance(submesh, dict) and type(submesh.get("material")) is int,
            "A skinned stage draw needs a material.")
    joints, weights = np.asarray(row["joints"]), np.asarray(row["weights"])
    count = len(submesh.get("positions") or ())
    require(count and joints.shape == weights.shape == (count, MAX_INFLUENCES) and joints.dtype.kind in "iu"
            and weights.dtype.kind in "iuf" and (joints >= 0).all() and (joints < len(bones)).all()
            and np.isfinite(weights).all() and (weights >= 0).all()
            and (np.abs(weights.sum(axis=1) - 1) <= WEIGHT_SUM_TOLERANCE).all(), _WEIGHTS)
    joints, weights = joints.astype(np.uint32), weights.astype(np.float32) + np.float32(0)  # + 0: no -0.0 lane
    require(not joints[weights == 0].any() and (weights > 0).any(axis=1).all(), _WEIGHTS)
    # Strongest influence first (ties: lower joint), so a lower renderer quality keeps the strongest bones. The
    # blend is a sum, so the order does not change the skinned position. Unused slots stay last as (0, 0).
    order = np.lexsort((joints, -weights), axis=1)
    joints, weights = np.take_along_axis(joints, order, axis=1), np.take_along_axis(weights, order, axis=1)
    bind_rows = [{key: float(bind[key]) for key in _MATRIX_KEYS} for bind in binds]
    return paths[node], [paths[bone] for bone in bones], submesh, bind_rows, joints, weights


def _stock_draw_of(env):
    scene, _, rig = _rig_objects(env)
    stock_renderer, stock_filter = _stock_draw(scene, rig)
    return scene, rig, stock_renderer.read_typetree(), stock_filter


def add_skinned_draws(raw, stage, skin_template, *, neutral_lightmap=None):
    """Return UnityFS with every ``stage["skinnedDraws"]`` row installed as a SkinnedMeshRenderer, and a receipt.

    ``stage`` is the ``load_native(..., skinned_draws=True)`` stage whose hierarchy (or a superset of its paths)
    ``raw`` was written from. ``skin_template`` is the bytes of an Android bundle with a stock
    SkinnedMeshRenderer. ``neutral_lightmap`` is the dLDR slot of the imported rigid draws (the
    ``replace_hierarchy`` receipt), or None for no lightmap. Rigid draws, the scene identity and every other
    object stay unchanged.

    The geometry is written first and the bundle reloaded, so the bone stream is added to a serialized readable
    mesh exactly as for the laser rig.
    """
    rows = stage.get("skinnedDraws")
    require(isinstance(rows, list) and 0 < len(rows) <= MAX_SKINNED_DRAWS, "Choose a stage with skinned draws.")
    nodes, materials = stage["hierarchy"]["nodes"], stage["hierarchy"]["materials"]
    paths = _node_paths(nodes)
    skins = [_skin(row, nodes, paths) for row in rows]
    require(len({carrier for carrier, *_ in skins}) == len(skins), "Two skinned stage draws share one carrier.")
    reductions = stage.get("skinWeightReductions", [])
    require(isinstance(reductions, list)
            and all(isinstance(record, dict) and isinstance(record.get("carrier"), str) for record in reductions)
            and len({record.get("carrier") for record in reductions}) == len(reductions)
            and {record.get("carrier") for record in reductions} <= {carrier for carrier, *_ in skins},
            "A skinned stage draw has an ambiguous port weight reduction.")
    reductions = {record["carrier"]: {key: value for key, value in record.items() if key != "carrier"}
                  for record in reductions}
    template = next((obj for obj in UnityPy.load(skin_template).objects if obj.class_id == SKIN_TEMPLATE_CLASS), None)
    require(template is not None and int(template.assets_file.target_platform) == 13,
            "Choose an Android skin template.")
    expected_scene = scene_identity(raw)
    binding = renderer_binding(neutral_lightmap) if neutral_lightmap is not None else {"m_LightmapIndex": 65535}

    env = UnityPy.load(raw)
    scene, rig, stock, stock_filter = _stock_draw_of(env)
    mesh_pointer = stock_filter.read_typetree()["m_Mesh"]
    stock_mesh = stock_filter.read().m_Mesh.deref()
    mesh_file = stock_mesh.assets_file
    staged = []
    for carrier, bone_paths, submesh, binds, joints, weights in skins:
        require(carrier in rig and all(path in rig for path in bone_paths),
                "A skinned stage draw's carrier or bones are not in the written rig.")
        transform, game = rig[carrier]
        game_tree = game.read_typetree()
        require(len(game_tree["m_Component"]) == 1
                and game_tree["m_Component"][0]["component"] == _pointer(transform.path_id)
                and not transform.read_typetree()["m_Children"] and game_tree["m_IsActive"],
                "A skinned stage draw carrier must be an active, childless Transform-only node.")
        require(0 <= submesh["material"] < len(materials), "A skinned stage draw has an invalid material slot.")
        name = materials[submesh["material"]]["name"]
        material = _material_link(scene, mesh_file, rig, name)
        mesh_id = max(mesh_file.objects) + 1
        geometry = {key: value for key, value in submesh.items() if key != "material"}
        counts = _write_geometry(_append_object(stock_mesh, mesh_id), {"submeshes": [geometry]}, 1,
                                 name=game_tree["m_Name"], readable=True, uv_float32=True)
        staged.append((mesh_id, material, name, counts))
    geometry_only = env.file.save(packer="lz4")

    env = UnityPy.load(geometry_only)
    scene, rig, _, _ = _stock_draw_of(env)
    mesh_file = next(file for file in env.assets if file.name == mesh_file.name)
    type_id = renderer_type(template, scene)
    installed, receipt = [], []
    for (carrier, bone_paths, _, binds, joints, weights), (mesh_id, material, name, counts) in zip(skins, staged):
        transform, game = rig[carrier]
        mesh = mesh_file.objects[mesh_id]
        original, indices = add_skin_stream(mesh, joints, len(binds), weights)
        tree = _current_tree(mesh)
        tree["m_BindPose"] = binds
        mesh.save_typetree(tree)
        bone_ids = [rig[path][0].path_id for path in bone_paths]
        renderer_id = max(scene.objects) + 1
        install_renderer(template, scene, type_id, renderer_id, game.path_id, mesh_id, transform.path_id, bone_ids,
                         [material], tree["m_LocalAABB"])
        renderer = scene.objects[renderer_id]
        draw = _current_tree(renderer)
        for field in _STOCK_FIELDS:
            require(field in stock and field in draw, "The stock stage and skin renderer layouts differ.")
            draw[field] = stock[field]
        draw.update(binding)
        draw["m_Mesh"] = {"m_FileID": mesh_pointer["m_FileID"], "m_PathID": mesh_id}
        renderer.save_typetree(draw)
        game_tree = game.read_typetree()
        game_tree["m_Component"].append({"component": _pointer(renderer_id)})
        game.save_typetree(game_tree)
        installed.append((renderer_id, game.path_id, mesh_id, transform.path_id, bone_ids, binds, joints, weights,
                          original, indices, material))
        weighted = np.zeros((len(joints), len(bone_paths)), dtype=bool)
        weighted[np.nonzero(weights > 0)[0], joints[weights > 0]] = True
        reduction = reductions.get(carrier)
        require(reduction is None or reduction.get("material") == name,
                "A port weight reduction names another material than its skinned stage draw.")
        receipt.append({"path": carrier, "material": name, "vertices": counts[0], "triangles": counts[1],
                        "bones": bone_paths, "lightmapIndex": binding["m_LightmapIndex"],
                        "verticesPerBone": weighted.sum(axis=0).tolist(),
                        "maxInfluences": int((weights > 0).sum(axis=1).max()),
                        **({} if reduction is None else {"skinWeightReduction": reduction})})

    written = env.file.save(packer="lz4")
    require(scene_identity(written) == expected_scene, "The skinned draws changed the original stage scene identity.")
    reopened = UnityPy.load(written)
    scene = next(file for file in reopened.assets if file.name == scene.name)
    for row in installed:
        renderer_id, game_id, mesh_id, root_id, bone_ids, binds, joints, weights, original, indices, material = row
        renderer = scene.objects[renderer_id]
        verify_renderer(renderer, game_id, mesh_id, root_id, bone_ids, (bone_ids, binds, joints, weights))
        draw = renderer.read_typetree()
        native_mesh = renderer.read().m_Mesh.deref().read_typetree()
        require(native_mesh["m_VertexData"]["m_DataSize"][:len(original)] == original
                and native_mesh["m_IndexBuffer"] == indices and draw["m_Materials"] == [material]
                and draw["m_Mesh"]["m_FileID"] == mesh_pointer["m_FileID"]
                and all(draw[field] == value for field, value in binding.items())
                and all(draw[field] == stock[field] for field in _STOCK_FIELDS)
                and renderer.read().m_GameObject.read().m_IsActive and draw["m_Enabled"],
                "The written skinned stage draw did not round-trip its geometry or renderer binding.")
    return written, {"skinnedDraws": receipt}
