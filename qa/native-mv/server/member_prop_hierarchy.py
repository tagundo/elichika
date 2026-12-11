"""Graft a hand accessory into a native member prop prefab in memory."""

import math
import re

import UnityPy
from UnityPy.helpers import TypeTreeHelper
from UnityPy.streams import EndianBinaryReader

import member_prop_skin
from stage_scene_hierarchy import _component_paths, _joints, _palette, _pointer, _transform
from stage_scene_mesh import MAX_TRIANGLES, MAX_VERTICES, _append_object, _local_materials, _write_geometry, require


_ROOT = "ElichikaHandProp"
_NODE = re.compile(r"[A-Za-z0-9_.-]{1,64}\Z")
# A hand accessory keeps the texture limits stages had before 2026-12-11 (2048 edge, 64 MiB decoded RGBA32) and the
# 64 material slots stages had before D02 (2026-12-11): the stage limits were raised for the largest SIFAC stages
# only, and no member prop source needs more.
MAX_PROP_TEXTURE_EDGE = 2048
MAX_PROP_TEXTURE_BYTES = 64 << 20
MAX_PROP_MATERIALS = 64


def _object(file, reference, kind):
    require(reference["m_FileID"] == 0, "The member prop template has an external hierarchy pointer.")
    obj = file.objects.get(reference["m_PathID"])
    require(obj is not None and obj.type.name == kind, "The member prop template pointer has an unexpected type.")
    return obj


def _single(items, error):
    require(len(items) == 1, error)
    return items[0]


def _tree(obj):
    if obj.data is None:
        return obj.read_typetree()
    # UnityPy's public reader uses the original backing buffer until the file
    # is reloaded. Follow the staged bytes when a newly written object is edited.
    reader = EndianBinaryReader(obj.data, endian=obj.reader.endian)
    return TypeTreeHelper.read_typetree(obj._get_typetree_node(), reader, assetsfile=obj.assets_file,
                                        byte_size=len(obj.data), as_dict=True)


def _component(game, kind):
    file = game.assets_file
    references = [row["component"] for row in _tree(game)["m_Component"]]
    matches = [pointer for pointer in references if pointer["m_FileID"] == 0
               and pointer["m_PathID"] in file.objects and file.objects[pointer["m_PathID"]].type.name == kind]
    return _object(file, _single(matches, f"A member prop GameObject needs one {kind}."), kind)


def _children(transform):
    file = transform.assets_file
    children = {}
    for pointer in _tree(transform)["m_Children"]:
        child = _object(file, pointer, "Transform")
        tree = _tree(child)
        require(tree["m_Father"] == _pointer(transform.path_id), "A member prop child has a different parent.")
        game = _object(file, tree["m_GameObject"], "GameObject")
        name = _tree(game)["m_Name"]
        require(name not in children, "The member prop template has duplicate sibling names.")
        children[name] = child
    return children


def _prefab(env, member):
    bundles = [obj for obj in env.objects if obj.type.name == "AssetBundle"]
    bundle = _single(bundles, "Choose a unique native member prop prefab asset bundle.")
    tree = _tree(bundle)
    require(not tree.get("m_IsStreamedSceneAssetBundle"), "Choose a member prop prefab asset bundle.")
    asset, info = _single(tree["m_Container"], "The member prop template must expose one prefab.")
    require(info["preloadIndex"] == 0 and info["preloadSize"] == len(tree["m_PreloadTable"]),
            "The member prop template preload range is unsupported.")
    game = _object(bundle.assets_file, info["asset"], "GameObject")
    name = _tree(game)["m_Name"]
    require(name.startswith("ske_") and asset.endswith("/" + name + ".prefab"),
            "The asset bundle does not expose an original ske_ member prop prefab.")
    root = _component(game, "Transform")
    require(_tree(root)["m_Father"] == _pointer(0), "The member prop prefab root is not standalone.")
    slot = _children(root).get(f"Member{member}")
    model = _children(slot).get("Model") if slot is not None else None
    require(model is not None, "The member prop prefab does not provide the selected member's Model.")
    return bundle, tree, asset, info, model


def _append_child(game, transform, prefix, name, ids, *, local):
    game_id, transform_id = next(ids), next(ids)
    require(name not in _children(prefix), "The member prop subtree already contains this node.")
    _append_object(game, game_id, {**_tree(game), "m_Name": name, "m_IsActive": True,
                                  "m_Component": [{"component": _pointer(transform_id)}]})
    child = _append_object(transform, transform_id, _transform(transform, local, game_id, prefix.path_id, ()))
    tree = _tree(prefix)
    tree["m_Children"].append(_pointer(transform_id))
    prefix.save_typetree(tree)
    return child, game_id


def prop_lighting_tint(source_tint, ambient_tint):
    """Compose the accessory's color with the owning performer's ambient RGB."""
    for tint in (source_tint, ambient_tint):
        require(isinstance(tint, (list, tuple)) and len(tint) == 4
                and all(type(value) in (float, int) and math.isfinite(value) and 0 <= value <= 1 for value in tint),
                "A member prop lighting tint needs four normalized channels.")
    return [source_tint[index] * ambient_tint[index] for index in range(3)] + [source_tint[3]]


def set_prop_material_lighting(tree, tint=None):
    properties = tree["m_SavedProperties"]
    floats = dict(properties["m_Floats"])
    # Native MainProp evaluates rim even without the donor's _RIMLIGHT keyword.
    floats["_RimglightIntensity"] = 0.
    properties["m_Floats"] = list(floats.items())
    if tint is not None:
        colors = dict(properties["m_Colors"])
        colors["_TintColor"] = dict(zip("rgba", tint))
        properties["m_Colors"] = list(colors.items())


def _material_palette(renderer, file, images, names, tints):
    material_links = _local_materials(renderer, file, images, names=names, tints=tints,
                                      max_edge=MAX_PROP_TEXTURE_EDGE, max_bytes=MAX_PROP_TEXTURE_BYTES)
    for reference in material_links:
        material = _object(file, reference, "Material")
        tree = _tree(material)
        # Keep the original native shader dependency without the donor fan's
        # animated UV2 rotation or its rim texture feature on the new geometry.
        tree["m_ShaderKeywords"] = " ".join(word for word in tree["m_ShaderKeywords"].split()
                                             if word not in {"_UV2ANGLE_ON", "_RIMLIGHT_ON"})
        floats = dict(tree["m_SavedProperties"]["m_Floats"])
        for setting in ("_UV2ANGLE", "_RIMLIGHT"):
            if setting in floats:
                floats[setting] = 0.
        tree["m_SavedProperties"]["m_Floats"] = list(floats.items())
        set_prop_material_lighting(tree)
        material.save_typetree(tree)
    return material_links


def _placeholder(game, transform, model):
    file, current = game.assets_file, transform
    controls, visited = None, set()
    while current.path_id != model.path_id:
        require(current.path_id not in visited and len(visited) < 128,
                "The stock prop renderer has a circular hierarchy.")
        visited.add(current.path_id)
        tree = _tree(current)
        owner = _object(file, tree["m_GameObject"], "GameObject")
        if re.fullmatch(r"chp[0-9]+", _tree(owner)["m_Name"]):
            controls = owner
        require(tree["m_Father"]["m_PathID"] != 0, "The stock prop renderer is outside the selected member's Model.")
        current = _object(file, tree["m_Father"], "Transform")
    return controls


def graft(raw, document, textures, *, member, socket, target_paths, grip, skin_template=None, ambient_tint=None):
    """Return an ephemeral UnityFS prefab with a proven member socket and explicit TRS.

    Supply the stage hierarchy geometry and optional four-lane skin tables.
    ``skin_template`` is a compatible stock SkinnedMeshRenderer reader for the
    component ABI. ``target_paths`` contains the original model's verified bone
    paths relative to the member Animator. Supply the calibrated grip and exact
    destination socket.
    """
    require(type(member) is int and 1 <= member <= 12, "Choose a valid member prop slot.")
    names = socket.split("/") if isinstance(socket, str) else []
    require(0 < len(names) <= 32 and all(_NODE.fullmatch(name) and name not in {".", ".."} for name in names),
            "Choose an exact member-relative socket path.")
    paths = ["/".join(names[:length]) for length in range(1, len(names) + 1)]
    require(set(paths) <= set(target_paths), "The target Avatar does not contain the requested socket hierarchy.")
    require(isinstance(grip, dict) and set(grip) == {"translation", "rotation", "scale"},
            "An explicit member prop grip transform is required.")

    images, material_names, tints = _palette(document, textures)
    if ambient_tint is not None:
        tints = [prop_lighting_tint(tint, ambient_tint) for tint in tints]
    nodes, nested_paths = _joints(document, len(images))
    require(len(images) <= MAX_PROP_MATERIALS
            and all(len(node.get("submeshes", ())) <= MAX_PROP_MATERIALS for node in nodes),
            "The member prop has an unsupported number of material slots.")
    skins = member_prop_skin.validate_skins(document, nodes)
    env = UnityPy.load(raw)
    bundle, bundle_tree, asset, info, model = _prefab(env, member)
    file = bundle.assets_file
    skin_type = member_prop_skin.renderer_type(skin_template, file) if skins else None
    original = set(file.objects)
    renderer = _single([obj for obj in file.objects.values() if obj.type.name == "MeshRenderer"],
                       "Choose a native prefab template with one rigid prop renderer.")
    renderer_tree = _tree(renderer)
    donor_game = _object(file, renderer_tree["m_GameObject"], "GameObject")
    donor_transform = _component(donor_game, "Transform")
    controls = _placeholder(donor_game, donor_transform, model)
    filter_ = _component(donor_game, "MeshFilter")
    filter_tree = _tree(filter_)
    mesh = _object(file, filter_tree["m_Mesh"], "Mesh")
    require(not renderer_tree["m_StaticBatchInfo"]["subMeshCount"], "The native prop template renderer is batched.")
    materials = _material_palette(renderer, file, images, material_names, tints)
    next_id = max(file.objects) + 1
    require(next_id + 2 * len(names) + 2 + 5 * len(nodes) < 2**63, "The member prop prefab has no path IDs available.")
    ids = iter(range(next_id, next_id + 2 * len(names) + 2 + 5 * len(nodes)))
    parent = model
    for name in names:
        child = _children(parent).get(name)
        if child is None:
            child, _ = _append_child(donor_game, donor_transform, parent, name, ids, local={})
        parent = child
    graft_root, graft_game = _append_child(donor_game, donor_transform, parent, _ROOT, ids, local=grip)
    donor_game.save_typetree({**_tree(donor_game), "m_IsActive": False})
    if controls is not None:
        controls.save_typetree({**_tree(controls), "m_IsActive": False})

    transforms, games = [], []
    for node in nodes:
        joint_parent = graft_root if node["parent"] is None else transforms[node["parent"]]
        transform, game_id = _append_child(donor_game, donor_transform, joint_parent, node["name"], ids, local=node)
        transforms.append(transform)
        games.append(game_id)

    expected, written_skins = {}, {}
    vertices = triangles = 0
    for index, (node, path, game_id) in enumerate(zip(nodes, nested_paths, games)):
        parts = node.get("submeshes", [])
        skin = skins.get(index)
        expected[path] = 0 if skin is not None else len(parts)
        if not parts:
            continue
        mesh_id, renderer_id = next(ids), next(ids)
        new_mesh = _append_object(mesh, mesh_id)
        geometry = {"submeshes": [{key: value for key, value in part.items() if key != "material"} for part in parts]}
        links = [materials[part["material"]] for part in parts]
        if skin is None:
            filter_id = next(ids)
            vertex_count, triangle_count = _write_geometry(new_mesh, geometry, len(parts), name=node["name"])
            _append_object(filter_, filter_id, {**filter_tree, "m_GameObject": _pointer(game_id), "m_Mesh": _pointer(mesh_id)})
            _append_object(renderer, renderer_id, {**renderer_tree, "m_Enabled": True, "m_GameObject": _pointer(game_id),
                                                   "m_Materials": links})
            components = (filter_id, renderer_id)
        else:
            vertex_count, triangle_count, bounds = member_prop_skin.write_mesh(new_mesh, geometry, skin, node["name"])
            bones = [transforms[bone].path_id for bone in skin[0]]
            member_prop_skin.install_renderer(skin_template, file, skin_type, renderer_id, game_id, mesh_id,
                                              graft_root.path_id, bones, links, bounds)
            written_skins[renderer_id] = (game_id, mesh_id, graft_root.path_id, bones, skin)
            components = (renderer_id,)
        vertices += vertex_count
        triangles += triangle_count
        require(vertices <= MAX_VERTICES and triangles <= MAX_TRIANGLES, "The member prop exceeds the supported geometry size.")
        obj = file.objects[game_id]
        game = _tree(obj)
        game["m_Component"].extend({"component": _pointer(identity)} for identity in components)
        obj.save_typetree(game)

    added = sorted(set(file.objects) - original)
    bundle_tree["m_PreloadTable"].extend(_pointer(identity) for identity in added)
    bundle_tree["m_Container"] = [(asset, {**info, "preloadSize": len(bundle_tree["m_PreloadTable"])})]
    bundle.save_typetree(bundle_tree)
    rendered = env.file.save(packer="lz4")
    reopened = UnityPy.load(rendered)
    _component_paths(reopened, graft_game, expected)
    saved, _, entry, _, subtree = _prefab(reopened, member)
    for renderer_id, binding in written_skins.items():
        member_prop_skin.verify_renderer(saved.assets_file.objects[renderer_id], *binding)
    require(entry == asset, "The graft changed the original member prop prefab identity.")
    for name in names:
        subtree = _children(subtree)[name]
    mounted = _tree(_children(subtree)[_ROOT])
    require(mounted["m_GameObject"] == _pointer(graft_game), "The written prop did not resolve at the requested socket.")
    return rendered, {"prefab": asset, "member": member, "bone": socket, "root": _ROOT,
                      "draws": sum(expected.values()) + len(skins), "skinnedDraws": len(skins),
                      "vertices": vertices, "triangles": triangles}
