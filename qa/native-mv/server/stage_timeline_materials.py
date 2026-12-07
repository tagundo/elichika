"""Prepare one-slot stage renderers and scalar Unity material bindings."""

from collections import Counter, defaultdict
from hashlib import sha256
from zlib import crc32

from stage_scene_fixture import require
from stage_scene_hierarchy import _joints
from stage_scene_motion import MATERIAL_PROPERTIES, _encode_curves, _number
from stage_spotlight_surface import CLOCK_PROPERTY, MATERIAL_PROPERTY
from stage_timeline_transforms import pptr


MATERIAL_TARGETS_SCHEMA = "elichika.native-stage-material-targets/1"
GEOMETRY_COUNTS = ("draws", "vertices", "triangles")


def split_material_renderers(document, animated_names):
    """Keep joint paths and place each affected multi-slot draw on an identity child."""
    materials = document.get("materials", [])
    animated = set(animated_names)
    indexes = {i: value["name"] for i, value in enumerate(materials) if value["name"] in animated}
    require(len(indexes) == len(animated), "Stage material animation needs unique palette names.")
    nodes, paths = _joints(document, len(materials))
    result = list(nodes)
    targets = defaultdict(list)
    for i, (node, path) in enumerate(zip(nodes, paths)):
        parts = node.get("submeshes", [])
        if not any(part["material"] in indexes for part in parts):
            continue
        if len(parts) == 1:
            targets[indexes[parts[0]["material"]]].append(path)
            continue
        result[i] = {**node, "submeshes": []}
        for slot, part in enumerate(parts):
            name = f"ElichikaMaterialSlot_{slot:02d}"
            result.append({"name": name, "parent": i, "submeshes": [part]})
            material = indexes.get(part["material"])
            if material is not None:
                targets[material].append(f"{path}/{name}")
    require(targets.keys() == animated, "An animated material has no stage draw.")
    split = {**document, "nodes": result}
    _joints(split, len(materials))
    return split, dict(targets)


def material_binding(path, property_name, lane):
    """Use the built Android MeshRenderer vector lane encoding."""
    attribute = (crc32(property_name.encode("ascii")) & 0x0FFFFFFF) | (lane << 28)
    return {"path": crc32(path.encode("utf-8")), "attribute": attribute,
            "script": pptr(), "typeID": 23, "customType": 22, "isPPtrCurve": 0}


def _material_at(scene, transform):
    owner = transform["m_GameObject"]
    require(owner["m_FileID"] == 0, "The stage renderer owner is external.")
    node = scene.objects[owner["m_PathID"]].read()
    components = {part.component.type.name: part.component.read() for part in node.m_Component}
    draw = components.get("MeshRenderer")
    mesh = components.get("MeshFilter")
    require(draw is not None and mesh is not None and len(mesh.m_Mesh.read().m_SubMeshes) == 1
            and len(draw.m_Materials) == 1, "A stage material channel needs a one-slot MeshRenderer.")
    return draw.m_Materials[0].deref()


def material_target_geometry(stage, scene, transforms, descriptor):
    require(isinstance(descriptor, dict) and descriptor.get("schema") == MATERIAL_TARGETS_SCHEMA
            and descriptor.get("stageSha256") == sha256(stage).hexdigest(),
            "The standalone material targets belong to a different stage.")
    targets = descriptor.get("targets")
    require(isinstance(targets, dict) and targets and all(
        isinstance(paths, list) and paths and all(isinstance(path, str) and path for path in paths)
        for paths in targets.values()), "Invalid standalone material renderer paths.")
    claimed = [path for paths in targets.values() for path in paths]
    require(len(set(claimed)) == len(claimed) <= 256, "Standalone material renderer paths must be unique.")
    counts = dict.fromkeys(GEOMETRY_COUNTS, 0)
    for transform in transforms.values():
        owner = transform["m_GameObject"]
        require(owner["m_FileID"] == 0, "The stage renderer owner is external.")
        node = scene.objects[owner["m_PathID"]].read()
        parts = {part.component.type.name: part.component for part in node.m_Component}
        if "MeshFilter" not in parts:
            continue
        require("MeshRenderer" in parts, "The stage mesh lacks its renderer.")
        mesh = parts["MeshFilter"].read().m_Mesh.read()
        draws = mesh.m_SubMeshes
        count = sum(draw.indexCount for draw in draws)
        require(len(draws) == len(parts["MeshRenderer"].read().m_Materials)
                and all(draw.topology == 0 and draw.indexCount % 3 == 0 for draw in draws),
                "The standalone stage has an invalid draw binding.")
        counts["draws"] += len(draws)
        counts["vertices"] += mesh.m_VertexData.m_VertexCount
        counts["triangles"] += count // 3
    require(counts == descriptor.get("geometry"), "The standalone stage geometry differs from the source inventory.")
    return targets, counts


def _baseline(material, property_name):
    value = material.read()
    shader = value.m_Shader.read().m_ParsedForm
    properties = {prop.m_Name: prop.m_Type for prop in shader.m_PropInfo.m_Props}
    saved = material.read_typetree(check_read=True)["m_SavedProperties"]
    if property_name == "_MainTex_ST":
        require(properties.get("_MainTex") == 4, "The stage shader does not declare a main texture.")
        texture = dict(saved["m_TexEnvs"]).get("_MainTex")
        require(texture is not None, "The stage material has no saved main texture transform.")
        return tuple(texture[kind][axis] for kind in ("m_Scale", "m_Offset") for axis in "xy")
    kind = 1 if property_name == CLOCK_PROPERTY else 0
    require(properties.get(property_name) == kind, "The stage shader does not declare the animated material vector.")
    color = dict(saved["m_Colors"]).get(property_name)
    require(color is not None, "The stage material has no saved animated color.")
    return tuple(color[axis] for axis in "rgba")


def material_channels(scene, transforms, targets, document):
    """Map authored color/offset lanes to each split renderer, keeping unkeyed lanes."""
    duration = _number(document["duration"], .000001, 900)
    curves = document["materialCurves"]
    _encode_curves(bytearray(), curves, "material", (*MATERIAL_PROPERTIES, MATERIAL_PROPERTY), duration, 0)
    grouped = defaultdict(lambda: defaultdict(dict))
    for curve in curves:
        prop, axis = curve["property"].rsplit(".", 1)
        shader_prop, lane = ("_MainTex_ST", "xy".index(axis) + 2) if prop == "_MainTex.offset" else (
            prop, "rgba".index(axis))
        grouped[curve["material"]][shader_prop][lane] = curve["keys"]
    require(grouped.keys() == targets.keys(), "The animated material paths do not match the source curves.")
    rows, attributes = [], set()
    path_hashes = Counter(crc32(path.encode("utf-8")) for path in transforms)
    for name, properties in sorted(grouped.items()):
        for path in sorted(targets[name]):
            require(path in transforms, "The stage material renderer path does not exist.")
            require(path_hashes[crc32(path.encode("utf-8"))] == 1,
                    "The material renderer shares a Unity path hash.")
            material = _material_at(scene, transforms[path])
            require(material.peek_name() == name, "The stage renderer has the wrong material.")
            for prop, keyed in sorted(properties.items()):
                for lane, value in enumerate(_baseline(material, prop)):
                    binding = material_binding(path, prop, lane)
                    index = binding["path"], binding["attribute"]
                    require(index not in attributes, "Two stage material channels share a Unity binding.")
                    attributes.add(index)
                    default = [[0, _number(value, -10000, 10000), 0, 0, True]]
                    rows.append((binding, keyed.get(lane, default)))
    return rows
