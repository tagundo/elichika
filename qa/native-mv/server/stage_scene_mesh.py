"""Replace static material-slot geometry in one existing Unity scene mesh."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

from stage_scene_fixture import read_stock_stage, require, scene_identity
import mv_studio_native_assets as native


MAX_VERTICES = 200_000
MAX_TRIANGLES = 300_000
CHANNELS = ("positions", "normals", "tangents", "colors", "uv0", "uv1", "uv2")
DEFAULTS = {"normals": (0, 1, 0, 0), "tangents": (1, 0, 0, 1), "colors": (1, 1, 1, 1),
            "uv0": (0, 0), "uv1": (0, 0), "uv2": (0, 0)}
FORMATS = {0: np.dtype("<f4"), 1: np.dtype("<f2"), 2: np.dtype("u1")}


def _bounds(positions):
    low, high = positions.min(axis=0), positions.max(axis=0)
    return {"m_Center": dict(zip("xyz", map(float, (low + high) / 2))),
            "m_Extent": dict(zip("xyz", map(float, (high - low) / 2)))}


def _submeshes(geometry, slots):
    source = geometry.get("submeshes") if isinstance(geometry, dict) else None
    require(isinstance(source, list) and len(source) == len(slots),
            "Provide one geometry entry per existing material slot.")
    vertices = triangles = 0
    output = []
    for part in source:
        require(isinstance(part, dict) and not part.keys() - {*CHANNELS, "triangles"},
                "A geometry entry has unsupported attributes.")
        names = part.keys() - {"triangles"}
        require("positions" in names and isinstance(part.get("triangles"), list),
                "Each material slot needs positions and indexed triangles.")
        attributes = {name: np.asarray(part[name], dtype=np.float64) for name in names}
        positions = attributes["positions"]
        indices = np.asarray(part["triangles"])
        require(positions.ndim == 2 and positions.shape[1] == 3 and len(positions) > 0
                and indices.ndim == 2 and indices.shape[1] == 3 and len(indices) > 0
                and indices.dtype.kind in "iu" and indices.min() >= 0 and indices.max() < len(positions),
                "The stage contains an invalid vertex array or index.")
        sizes = {"positions": (3,), "normals": (3, 4), "tangents": (4,), "colors": (4,),
                 "uv0": (2,), "uv1": (2,), "uv2": (2,)}
        require(all(value.ndim == 2 and value.shape[0] == len(positions) and value.shape[1] in sizes[name]
                    and np.isfinite(value).all() and np.abs(value).max() <= 10_000
                    for name, value in attributes.items()), "The stage contains an invalid vertex attribute.")
        if "colors" in attributes:
            require(attributes["colors"].min() >= 0 and attributes["colors"].max() <= 1,
                    "Vertex colors must be between zero and one.")
        vertices += len(positions)
        triangles += len(indices)
        require(vertices <= MAX_VERTICES and triangles <= MAX_TRIANGLES, "The stage mesh exceeds the supported size.")
        output.append((attributes, indices))
    return output, vertices, triangles


def _write_geometry(obj, geometry):
    tree = obj.read_typetree()
    slots = tree["m_SubMeshes"]
    require(slots and all(slot["topology"] == 0 for slot in slots) and not tree["m_BindPose"]
            and not tree["m_Shapes"]["vertices"] and not tree["m_MeshCompression"]
            and not tree["m_StreamData"]["size"] and not tree["m_BakedConvexCollisionMesh"]
            and not tree["m_BakedTriangleCollisionMesh"],
            "The scene template mesh must be static, uncompressed, and without baked collision.")
    parts, vertices, triangles = _submeshes(geometry, slots)
    mesh = obj.read()
    channels = mesh.m_VertexData.m_Channels
    streams = MeshHandler(mesh).get_streams(channels, vertices)
    buffer_size = (max(stream.offset + stream.stride * vertices for stream in streams) + 15) & ~15
    data = bytearray(buffer_size)
    fmt = int(vertices > 65_535 or tree["m_IndexFormat"] == 1)
    entries = []
    vertex_offset = index_offset = 0
    for slot, (attributes, indices) in zip(slots, parts):
        positions = attributes["positions"]
        count = len(positions)
        for channel_idx, channel in enumerate(channels):
            dimension = channel.dimension & 15
            if not dimension:
                continue
            require(channel_idx < len(CHANNELS) and channel.format in FORMATS, "Unsupported scene vertex format.")
            name, dtype = CHANNELS[channel_idx], FORMATS[channel.format]
            value = attributes.get(name)
            if value is None:
                value = np.broadcast_to(DEFAULTS[name], (count, len(DEFAULTS[name])))
            if name == "normals" and value.shape[1] == 3 and dimension == 4:
                value = np.pad(value, ((0, 0), (0, 1)))
            require(value.shape[1] >= dimension, "A vertex channel needs more components.")
            stream = streams[channel.stream]
            dest = np.ndarray((count, dimension), dtype=dtype, buffer=data,
                              offset=stream.offset + stream.stride * vertex_offset + channel.offset,
                              strides=(stream.stride, dtype.itemsize))
            dest[:] = np.rint(value[:, :dimension] * 255) if channel.format == 2 else value[:, :dimension]
        index_bytes = (indices.astype(np.int64) + vertex_offset).astype("<u4" if fmt else "<u2").tobytes()
        slot.update(firstByte=index_offset, indexCount=indices.size, baseVertex=0,
                    firstVertex=vertex_offset, vertexCount=count, localAABB=_bounds(positions))
        entries.append(index_bytes)
        vertex_offset += count
        index_offset += len(index_bytes)
    tree["m_VertexData"].update(m_VertexCount=vertices, m_DataSize=bytes(data))
    tree.update(m_IndexFormat=fmt, m_IndexBuffer=b"".join(entries),
                m_LocalAABB=_bounds(np.concatenate([part["positions"] for part, _ in parts])))
    obj.save_typetree(tree)
    return vertices, triangles


def replace_mesh(raw, geometry):
    expected = scene_identity(raw)
    env = UnityPy.load(raw)
    meshes = [obj for obj in env.objects if obj.type.name == "Mesh"]
    filters = [obj for obj in env.objects if obj.type.name == "MeshFilter"]
    renderers = [obj for obj in env.objects if obj.type.name == "MeshRenderer"]
    require(len(meshes) == len(filters) == len(renderers) == 1
            and not any(obj.type.name == "SkinnedMeshRenderer" for obj in env.objects),
            "Use a scene template with one static MeshFilter and MeshRenderer.")
    obj = meshes[0]
    target = filters[0].read().m_Mesh.deref()
    renderer = renderers[0].read_typetree()
    require(target.path_id == obj.path_id and target.assets_file is obj.assets_file
            and filters[0].read_typetree()["m_GameObject"] == renderer["m_GameObject"]
            and not renderer["m_StaticBatchInfo"]["subMeshCount"]
            and len(renderer["m_Materials"]) == len(obj.read().m_SubMeshes),
            "The scene template mesh and its renderer material slots do not agree.")
    vertices, triangles = _write_geometry(obj, geometry)
    modified = env.file.save(packer="lz4")
    require(scene_identity(modified) == expected, "The written bundle changed the original scene identity.")
    written = next(obj for obj in UnityPy.load(modified).objects if obj.type.name == "Mesh")
    handler = MeshHandler(written.read())
    handler.process()
    require(len(handler.m_Vertices) == vertices and len(handler.m_IndexBuffer) == triangles * 3,
            "The written mesh counts do not round-trip.")
    return modified, {"vertices": vertices, "triangles": triangles}


def synthetic_geometry():
    parts = []
    for offset in (-3, 0, 3):
        parts.append({"positions": [[offset - 1, 0, 0], [offset + 1, 0, 0],
                                     [offset, 3, 0], [offset, 0, 2]],
                      "triangles": [[0, 1, 2], [1, 0, 3], [2, 1, 3], [0, 2, 3]],
                      "uv0": [[0, 0], [1, 0], [0.5, 1], [0.5, 0.5]]})
    return {"submeshes": parts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-pack", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--geometry", type=Path, help="Geometry JSON with one ordered triangle mesh per material slot.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = read_stock_stage(args.stock_pack, args.catalog)
    geometry = synthetic_geometry() if args.geometry is None else json.loads(native._read(args.geometry, ".json", 32 << 20))
    modified, result = replace_mesh(raw, geometry)
    with args.output.open("xb") as output:
        output.write(modified)
    print(json.dumps({**result, "sha256": hashlib.sha256(modified).hexdigest()}))


if __name__ == "__main__":
    main()
