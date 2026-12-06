"""Transfer source performer ambience to a previously imported native hand prop."""

import math

import UnityPy

from member_prop_hierarchy import (
    _ROOT, _children, _object, _prefab, _tree, prop_lighting_tint, set_prop_material_lighting,
)
from sifac_member_lighting import performer_tint
from stage_scene_mesh import require


_WRAPPER_CAB = "cab-2e396210aff4c20f7175085dc1e3e4e6"
_WRAPPER_PATH = -8442881240486637179


def _mounted_materials(root):
    games = set()
    nodes = [root]
    while nodes:
        node = nodes.pop()
        game_id = _tree(node)["m_GameObject"]["m_PathID"]
        require(game_id not in games, "The imported member prop hierarchy has repeated nodes.")
        games.add(game_id)
        nodes.extend(_children(node).values())

    file = root.assets_file
    chosen, elsewhere = {}, set()
    for obj in file.objects.values():
        if obj.type.name not in {"MeshRenderer", "SkinnedMeshRenderer"}:
            continue
        tree = _tree(obj)
        if tree["m_GameObject"]["m_PathID"] in games:
            for pointer in tree["m_Materials"]:
                material = _object(file, pointer, "Material")
                chosen[material.path_id] = material
        else:
            elsewhere.update(pointer["m_PathID"] for pointer in tree["m_Materials"] if pointer["m_FileID"] == 0)

    require(chosen and not chosen.keys() & elsewhere,
            "Choose an imported hand prop with dedicated local render materials.")
    return chosen.values()


def _lighting_edit(material, ambient, source_tints):
    tree = _tree(material)
    name = tree["m_Name"]
    external = tree["m_Shader"]["m_FileID"]
    externals = material.assets_file.externals
    require(tree["m_Shader"]["m_PathID"] == _WRAPPER_PATH and 0 < external <= len(externals)
            and externals[external - 1].name.casefold() == _WRAPPER_CAB,
            "An imported hand prop material does not use the verified stock Android shader.")
    source = source_tints[name]
    tint = prop_lighting_tint(source, ambient)
    properties = tree["m_SavedProperties"]
    saved_tint = dict(properties["m_Colors"]).get("_TintColor")
    previous_rim = dict(properties["m_Floats"]).get("_RimglightIntensity")
    require(saved_tint is not None and previous_rim is not None,
            "An imported hand prop lacks the stock native lighting properties.")
    previous_tint = [saved_tint[channel] for channel in "rgba"]

    def same_color(expected):
        return all(math.isclose(current, value, abs_tol=1e-6, rel_tol=0)
                   for current, value in zip(previous_tint, expected))

    require(same_color(source) or same_color(tint),
            "An imported hand prop has a different material tint than the verified source.")
    changed = previous_rim != 0 or not same_color(tint)
    if changed:
        set_prop_material_lighting(tree, tint)
    return changed, tree, {"name": name, "pathId": material.path_id, "previousTint": previous_tint,
                           "tint": tint, "previousRim": previous_rim, "rim": 0.}


def apply_prop_lighting(raw: bytes, profile: dict, *, member: int, socket: str,
                        source_tints: dict) -> tuple[bytes, dict]:
    """Relight only the mount's materials from their explicit source colors."""
    require(raw.startswith(b"UnityFS\0"), "Choose an unencrypted native Android hand prop bundle.")
    ambient_values = performer_tint(profile)
    require(ambient_values is not None, "Choose the SIFAC stage's original performer ambient light.")
    ambient = [ambient_values[channel] for channel in "rgba"]
    environment = UnityPy.load(raw)
    bundle, _, _, _, root = _prefab(environment, member)
    require(int(bundle.assets_file.target_platform) == 13, "Choose a native Android hand prop bundle.")
    for part in socket.split("/"):
        root = _children(root).get(part)
        require(root is not None, "The native hand prop does not contain the selected socket.")
    mount = _children(root).get(_ROOT)
    require(mount is not None, "The selected socket does not have an imported hand prop.")
    materials = sorted(_mounted_materials(mount), key=lambda material: _tree(material)["m_Name"])
    names = [_tree(material)["m_Name"] for material in materials]
    require(len(set(names)) == len(names) and set(names) == source_tints.keys(),
            "Supply the original tints for exactly the mounted prop's materials.")

    edits = [(material, *_lighting_edit(material, ambient, source_tints)) for material in materials]
    receipt = {"ambientTint": ambient, "materials": [entry for _, _, _, entry in edits]}
    if not any(changed for _, changed, _, _ in edits):
        return raw, receipt
    for material, changed, tree, _ in edits:
        if changed:
            material.save_typetree(tree)
    return environment.file.save(packer="lz4"), receipt
