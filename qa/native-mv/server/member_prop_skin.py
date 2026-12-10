"""Serialize hand prop skins using the compatible native Unity renderer ABI."""

from copy import copy
import math

import numpy as np
from UnityPy.classes import ChannelInfo
from UnityPy.files.ObjectReader import ObjectReader
from UnityPy.helpers.MeshHelper import MeshHandler
from UnityPy.helpers.Tpk import get_typetree_node

from stage_scene_hierarchy import _pointer
from stage_scene_mesh import CHANNELS, _bounds, _submeshes, require


_SKIN_CLASS = 137
_MATRIX_KEYS = tuple(f"e{row}{column}" for row in range(4) for column in range(4))
_DIMENSIONS = (3, 3, 4, 4, 2, 2, 2)


def normalize_bind_poses(rows):
    """Keep rigid affine binds within the stock member validator's float tolerance."""
    def dot(left, right):
        return math.fsum(a * b for a, b in zip(left, right))

    def unit(values):
        length = math.sqrt(dot(values, values))
        return [component / length for component in values]

    result = []
    for bind in rows:
        axes = [[bind[f"e{row}{column}"] for row in range(3)] for column in range(3)]
        # Leave comfortably valid source binds byte-for-byte intact. Unity tests
        # the float32 magnitude of each of the first three matrix columns.
        if all(abs(math.sqrt(dot(axis, axis)) - 1) <= 5e-7 for axis in axes):
            result.append(bind)
            continue
        require(all(abs(dot(left, right) - (i == j)) <= 2e-5
                    for i, left in enumerate(axes) for j, right in enumerate(axes)),
                "Member prop skin binds must be rigid. Bake scale or shear before exporting the prop.")
        first = unit(axes[0])
        parallel = dot(first, axes[1])
        second = unit([value - parallel * base for value, base in zip(axes[1], first)])
        third = [first[1] * second[2] - first[2] * second[1],
                 first[2] * second[0] - first[0] * second[2],
                 first[0] * second[1] - first[1] * second[0]]
        if dot(third, axes[2]) < 0:
            third = [-value for value in third]
        packed = np.asarray((first, second, third), dtype="<f4")
        require(np.max(np.abs(np.linalg.norm(packed, axis=1) - 1)) <= 5e-7,
                "The member prop's normalized bind did not survive float32 precision.")
        result.append({**bind, **{f"e{row}{column}": float(packed[column, row])
                                 for row in range(3) for column in range(3)}})
    return result


def validate_skins(document, nodes):
    spec = document.get("skins", [])
    require(isinstance(spec, list) and len(spec) <= len(nodes), "The member prop skin list is invalid.")
    skins = {}
    for row in spec:
        require(isinstance(row, dict) and set(row) == {"node", "bones", "bindPoses", "joints", "weights"},
                "A member prop skin has unsupported fields.")
        node, bones, binds = row["node"], row["bones"], row["bindPoses"]
        require(type(node) is int and 0 <= node < len(nodes) and node not in skins
                and len(nodes[node].get("submeshes", [])) == 1,
                "Each member prop skin must identify one distinct mesh draw.")
        require(isinstance(bones, list) and 0 < len(bones) <= len(nodes)
                and all(type(bone) is int and 0 <= bone < len(nodes) for bone in bones)
                and len(set(bones)) == len(bones), "A member prop skin has invalid bone bindings.")
        require(isinstance(binds, list) and len(binds) == len(bones), "Each member prop bone needs a bind matrix.")
        for bind in binds:
            require(isinstance(bind, dict) and bind.keys() == set(_MATRIX_KEYS)
                    and all(type(value) in (int, float) and math.isfinite(value) and abs(value) <= 10_000
                            for value in bind.values())
                    and all(abs(bind[key] - expected) <= 1e-6 for key, expected in zip(_MATRIX_KEYS[-4:], (0, 0, 0, 1))),
                    "A member prop skin bind matrix is not a finite affine transform.")
        joints, weights = np.asarray(row["joints"]), np.asarray(row["weights"])
        positions = nodes[node]["submeshes"][0].get("positions")
        require(isinstance(positions, list) and len(positions) and joints.shape == weights.shape == (len(positions), 4)
                and joints.dtype.kind in "iu" and weights.dtype.kind in "iuf"
                and (joints >= 0).all() and (joints < len(bones)).all()
                and np.isfinite(weights).all() and (weights >= 0).all()
                and np.allclose(weights.sum(axis=1), 1, atol=1e-6, rtol=0),
                "A member prop skin needs four valid weight lanes for each vertex.")
        skins[node] = (bones, normalize_bind_poses(binds), joints, weights)
    return skins


def _type_signature(tree):
    return tuple((row.m_Level, row.m_Type, row.m_Name, row.m_ByteSize, row.m_Version, row.m_MetaFlag)
                 for row in tree.traverse())


def renderer_type(template, file):
    require(template is not None and template.class_id == _SKIN_CLASS,
            "A stock member SkinnedMeshRenderer ABI is required for skinned props.")
    source = template.assets_file
    require(source.header.version == file.header.version == 17 and source.reader.endian == file.reader.endian == "<"
            and source._enable_type_tree and file._enable_type_tree
            and source.version[:2] == file.version[:2] == (2018, 4),
            "Skinned member props require compatible Unity 2018.4 native type layouts.")
    donor = template.serialized_type
    require(donor.node is not None and isinstance(donor.old_type_hash, bytes) and len(donor.old_type_hash) == 16
            and not donor.is_stripped_type and donor.script_type_index == -1,
            "The stock SkinnedMeshRenderer does not carry a complete native TypeTree.")
    signature = _type_signature(donor.node)
    require(signature == _type_signature(get_typetree_node(_SKIN_CLASS, file.version)),
            "The stock SkinnedMeshRenderer has a different layout from the prefab target.")
    for index, entry in enumerate(file.types):
        if entry.class_id != _SKIN_CLASS:
            continue
        require(entry.old_type_hash == donor.old_type_hash and entry.node is not None
                and _type_signature(entry.node) == signature,
                "The native prop prefab already contains an incompatible skin renderer.")
        return index
    file.types.append(copy(donor))
    return len(file.types) - 1


def _channel(offset=0, dimension=0, *, stream=0, format_number=0):
    return {"stream": stream, "offset": offset, "format": format_number, "dimension": dimension}


def write_mesh(obj, geometry, skin, name):
    tree = obj.read_typetree()
    slots = tree["m_SubMeshes"]
    require(slots and all(slot["topology"] == 0 for slot in slots)
            and not tree["m_BindPose"] and not tree["m_Shapes"]["vertices"] and not tree["m_MeshCompression"]
            and not tree["m_StreamData"]["size"] and not tree["m_BakedConvexCollisionMesh"]
            and not tree["m_BakedTriangleCollisionMesh"],
            "The native prop mesh template needs uncompressed triangle geometry without baked collision.")
    parts, vertices, triangles = _submeshes(geometry, slots[:1])
    attributes, indices = parts[0]
    positions = attributes["positions"]
    bounds = _bounds(positions)
    channels, fields = [], []
    offset = 0
    for key, dimension in zip(CHANNELS, _DIMENSIONS):
        value = attributes.get(key)
        if key == "uv0" and value is None:
            value = np.zeros((vertices, dimension))
        if value is None:
            channels.append(_channel())
            continue
        fields.append(value[:, :dimension])
        channels.append(_channel(offset, dimension))
        offset += dimension * 4
    channels.extend(_channel() for _ in range(12 - len(channels)))
    channels.extend((_channel(0, 4, stream=1), _channel(16, 4, stream=1, format_number=11)))
    streams = MeshHandler(obj.read()).get_streams([ChannelInfo(**channel) for channel in channels], vertices)
    require(len(streams) == 2 and streams[0].stride == offset and streams[1].stride == 32,
            "The native prop mesh skin layout could not be resolved.")
    _, binds, joints, weights = skin
    data = bytearray(streams[1].offset + vertices * 32)
    geometry_data = np.column_stack(fields).astype("<f4")
    data[:geometry_data.nbytes] = geometry_data.tobytes()
    skin_data = np.frombuffer(data, dtype=[("weights", "<f4", 4), ("joints", "<u4", 4)],
                              offset=streams[1].offset, count=vertices)
    skin_data["weights"], skin_data["joints"] = weights, joints
    fmt = int(vertices > 65_535)
    slot = {**slots[0], "firstByte": 0, "indexCount": indices.size, "baseVertex": 0, "firstVertex": 0,
            "vertexCount": vertices, "localAABB": bounds}
    tree["m_VertexData"].update(m_VertexCount=vertices, m_Channels=channels, m_DataSize=bytes(data))
    tree.update(m_Name=name, m_SubMeshes=[slot], m_IndexFormat=fmt, m_LocalAABB=bounds, m_BindPose=binds,
                m_IndexBuffer=indices.astype("<u4" if fmt else "<u2").tobytes(),
                m_BoneNameHashes=[], m_RootBoneNameHash=0)
    obj.save_typetree(tree)
    return vertices, triangles, bounds


def install_renderer(template, file, type_id, path_id, game_id, mesh_id, root_id, bones, materials, bounds):
    renderer = ObjectReader(assets_file=file, reader=template.reader, path_id=path_id, type_id=type_id,
                            serialized_type=file.types[type_id], class_id=_SKIN_CLASS, type=template.type,
                            byte_start=template.byte_start, byte_size=template.byte_size,
                            is_destroyed=template.is_destroyed, is_stripped=template.is_stripped)
    tree = template.read_typetree()
    tree.update(m_GameObject=_pointer(game_id), m_Mesh=_pointer(mesh_id), m_RootBone=_pointer(root_id),
                m_Materials=materials, m_Bones=[_pointer(bone) for bone in bones],
                m_BlendShapeWeights=[], m_Enabled=True, m_Quality=4, m_UpdateWhenOffscreen=True,
                m_SkinnedMotionVectors=False, m_AABB=bounds, m_DirtyAABB=False,
                m_CastShadows=0, m_ReceiveShadows=0, m_LightmapIndex=65535, m_LightmapIndexDynamic=65535,
                m_StaticBatchInfo={"firstSubMesh": 0, "subMeshCount": 0}, m_StaticBatchRoot=_pointer(0),
                m_ProbeAnchor=_pointer(0), m_LightProbeVolumeOverride=_pointer(0))
    renderer.save_typetree(tree)
    file.objects[path_id] = renderer


def verify_renderer(renderer, game_id, mesh_id, root_id, bones, skin):
    native = renderer.read()
    require(native.m_GameObject.m_PathID == game_id and native.m_Mesh.m_PathID == mesh_id
            and any(row.component.m_PathID == renderer.path_id for row in native.m_GameObject.read().m_Component)
            and native.m_RootBone.m_PathID == root_id and [bone.m_PathID for bone in native.m_Bones] == bones
            and all(bone.deref().type.name == "Transform" for bone in native.m_Bones)
            and len(native.m_Materials) == 1 and native.m_Materials[0].deref().type.name == "Material",
            "The written member prop skin did not resolve its native object bindings.")
    native_mesh = native.m_Mesh.deref()
    mesh = native_mesh.read()
    handler = MeshHandler(mesh)
    handler.process()
    _, binds, joints, weights = skin
    require(np.array_equal(handler.m_BoneIndices, joints) and np.allclose(handler.m_BoneWeights, weights, atol=1e-6, rtol=0)
            and _binds_equal(native_mesh.read_typetree()["m_BindPose"], binds),
            "The written member prop did not preserve its bone weights and inverse binds.")


def _binds_equal(actual, expected):
    def flatten(rows):
        return np.asarray([[row[key] for key in _MATRIX_KEYS] for row in rows])
    return len(actual) == len(expected) and np.allclose(flatten(actual), flatten(expected), atol=1e-6, rtol=1e-6)
