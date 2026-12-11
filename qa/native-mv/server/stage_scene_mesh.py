"""Replace static material-slot geometry in one existing Unity scene mesh."""

import argparse
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image
import UnityPy
from UnityPy.classes import ChannelInfo
from UnityPy.enums import TextureFormat
from UnityPy.export.Texture2DConverter import image_to_texture2d
from UnityPy.files.ObjectReader import ObjectReader
from UnityPy.helpers.MeshHelper import MeshHandler

from stage_scene_fixture import read_stock_stage, require, scene_identity
import mv_studio_native_assets as native


MAX_VERTICES = 200_000
MAX_TRIANGLES = 300_000
# Stage textures keep their exact source pixels (RGBA32, one mip, never resampled) and every source material keeps its
# slot, so the limits follow the largest SIFAC stages (maintainer decisions 2026-12-11 and D02 size (a)): st106 has
# 8192x512 and 4480x704 textures and st016 a 4680x256 one, st102 and st104 have 65 materials, st003 has a 4096x2048
# texture and the st014 textures decode to 109.7 MiB. Phone memory use is checked in device QA, and so is the phone's
# GLES GL_MAX_TEXTURE_SIZE for a stage with an edge above DEVICE_CHECKED_TEXTURE_EDGE (the limit before D02): the
# stage receipt then names that device check (``texture_edge_device_check``). Member props keep their own limits
# (member_prop_hierarchy.MAX_PROP_MATERIALS / MAX_PROP_TEXTURE_EDGE / MAX_PROP_TEXTURE_BYTES).
MAX_MATERIALS = 65
MAX_TEXTURE_EDGE = 8192
MAX_TEXTURE_BYTES = 128 << 20
DEVICE_CHECKED_TEXTURE_EDGE = 4096
TEXTURE_EDGE_DEVICE_CHECK = ("D02 size (a): a stage texture edge above 4096 (exact source pixels, no resampling) needs "
                             "the phone's GLES GL_MAX_TEXTURE_SIZE to be at least maxEdge; check it in the device QA "
                             "of every song that uses this stage")
CHANNELS = ("positions", "normals", "tangents", "colors", "uv0", "uv1", "uv2")
DEFAULTS = {"normals": (0, 1, 0, 0), "tangents": (1, 0, 0, 1), "colors": (1, 1, 1, 1),
            "uv0": (0, 0), "uv1": (0, 0), "uv2": (0, 0)}
FORMATS = {0: np.dtype("<f4"), 1: np.dtype("<f2"), 2: np.dtype("u1")}
UV_CHANNELS = ("uv0", "uv1", "uv2")
# r21 G13 (vertex outliers): the source UVs are real data at any magnitude (st005 Trus_mesh uv0 up to 5.77e12, st002
# wall uv1 up to 67038.9) and must stay float32 end to end: float16 turns them into infinity or loses precision, and
# they are not clamped or edited. A stage mesh stores every active UV channel as float32 (the stock template keeps
# uv0 and uv2 as float16) and accepts any finite float32 UV value; the other attributes keep the 10000 bound.
UV_FLOAT32_RULE = ("r21 G13: stage UVs are source data at any magnitude (st005 Trus_mesh uv0 to 5.77e12, st002 uv1 "
                   "to 67038.9), kept float32 end to end (no float16 channel, no clamp); other attributes |v| <= 10000")
MAX_ATTRIBUTE = 10_000


def _bounds(positions):
    low, high = positions.min(axis=0), positions.max(axis=0)
    return {"m_Center": dict(zip("xyz", map(float, (low + high) / 2))),
            "m_Extent": dict(zip("xyz", map(float, (high - low) / 2)))}


def _attribute_ok(name, value, uv_float32):
    if uv_float32 and name in UV_CHANNELS:
        with np.errstate(over="ignore"):
            return bool(np.isfinite(value.astype(np.float32)).all())
    return bool(np.isfinite(value).all() and np.abs(value).max() <= MAX_ATTRIBUTE)


def _submeshes(geometry, slots, uv_float32=False):
    """``uv_float32`` (default off = the previous bound): UV channels take any finite float32 value (``UV_FLOAT32_RULE``)."""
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
                    and _attribute_ok(name, value, uv_float32)
                    for name, value in attributes.items()), "The stage contains an invalid vertex attribute.")
        if "colors" in attributes:
            require(attributes["colors"].min() >= 0 and attributes["colors"].max() <= 1,
                    "Vertex colors must be between zero and one.")
        vertices += len(positions)
        triangles += len(indices)
        require(vertices <= MAX_VERTICES and triangles <= MAX_TRIANGLES, "The stage mesh exceeds the supported size.")
        output.append((attributes, indices))
    return output, vertices, triangles


_COMPONENT_BYTES = {0: 4, 1: 2, 2: 1}


def float32_uv_channels(rows):
    """The template vertex channel rows with every active UV channel stored as float32 (``UV_FLOAT32_RULE``) and
    stream 0 repacked in channel order; the other channels keep their format. The template must keep every active
    channel in stream 0, packed in channel order (the stock stage template: uv0 and uv2 float16, uv1 float32)."""
    out, source_offset, offset = [], 0, 0
    for index, row in enumerate(rows):
        dimension = row["dimension"] & 15
        if not dimension:
            out.append(dict(row))
            continue
        require(index < len(CHANNELS) and row["stream"] == 0 and row["offset"] == source_offset
                and row["format"] in _COMPONENT_BYTES,
                "The scene template vertex layout is not one stream packed in channel order.")
        source_offset += dimension * _COMPONENT_BYTES[row["format"]]
        fmt = 0 if CHANNELS[index] in UV_CHANNELS else row["format"]
        out.append({**row, "offset": offset, "format": fmt})
        offset += dimension * _COMPONENT_BYTES[fmt]
    return out


def _write_geometry(obj, geometry, material_count=None, *, name=None, readable=False, local_bounds=None,
                    uv_float32=False):
    """``uv_float32`` (default off = the template vertex layout): store every UV channel as float32 and accept any
    finite float32 UV value (``UV_FLOAT32_RULE``); stage geometry passes it, member props keep the template layout."""
    tree = obj.read_typetree()
    slots = tree["m_SubMeshes"]
    require(slots and all(slot["topology"] == 0 for slot in slots) and not tree["m_BindPose"]
            and not tree["m_Shapes"]["vertices"] and not tree["m_MeshCompression"]
            and not tree["m_StreamData"]["size"] and not tree["m_BakedConvexCollisionMesh"]
            and not tree["m_BakedTriangleCollisionMesh"],
            "The scene template mesh must be static, uncompressed, and without baked collision.")
    if material_count is not None:
        slots = [deepcopy(slots[0]) for _ in range(material_count)]
    parts, vertices, triangles = _submeshes(geometry, slots, uv_float32)
    mesh = obj.read()
    channels = mesh.m_VertexData.m_Channels
    if uv_float32:
        tree["m_VertexData"]["m_Channels"] = float32_uv_channels(tree["m_VertexData"]["m_Channels"])
        channels = [ChannelInfo(**row) for row in tree["m_VertexData"]["m_Channels"]]
    active = {name for name, channel in zip(CHANNELS, channels) if channel.dimension & 15}
    require(all(attributes.keys() <= active for attributes, _ in parts),
            "The scene template does not store every supplied vertex attribute.")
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
            attribute, dtype = CHANNELS[channel_idx], FORMATS[channel.format]
            value = attributes.get(attribute)
            if value is None:
                value = np.broadcast_to(DEFAULTS[attribute], (count, len(DEFAULTS[attribute])))
            if attribute == "normals" and value.shape[1] == 3 and dimension == 4:
                value = np.pad(value, ((0, 0), (0, 1)))
            require(value.shape[1] >= dimension, "A vertex channel needs more components.")
            stream = streams[channel.stream]
            dest = np.ndarray((count, dimension), dtype=dtype, buffer=data,
                              offset=stream.offset + stream.stride * vertex_offset + channel.offset,
                              strides=(stream.stride, dtype.itemsize))
            dest[:] = np.rint(value[:, :dimension] * 255) if channel.format == 2 else value[:, :dimension]
        index_bytes = (indices.astype(np.int64) + vertex_offset).astype("<u4" if fmt else "<u2").tobytes()
        slot.update(firstByte=index_offset, indexCount=indices.size, baseVertex=0,
                    firstVertex=vertex_offset, vertexCount=count, localAABB=local_bounds or _bounds(positions))
        entries.append(index_bytes)
        vertex_offset += count
        index_offset += len(index_bytes)
    tree["m_VertexData"].update(m_VertexCount=vertices, m_DataSize=bytes(data))
    tree.update(m_SubMeshes=slots, m_IndexFormat=fmt, m_IndexBuffer=b"".join(entries),
                m_LocalAABB=local_bounds or _bounds(np.concatenate([part["positions"] for part, _ in parts])))
    if name is not None:
        tree["m_Name"] = name
    if readable:
        tree.update(m_IsReadable=True, m_KeepVertices=True, m_KeepIndices=True)
    obj.save_typetree(tree)
    return vertices, triangles


def _append_object(template, path_id, tree=None):
    file = template.assets_file
    obj = ObjectReader(
        assets_file=file, reader=template.reader, path_id=path_id, type_id=template.type_id,
        serialized_type=template.serialized_type, class_id=template.class_id, type=template.type,
        byte_start=template.byte_start, byte_size=template.byte_size,
        is_destroyed=template.is_destroyed, is_stripped=template.is_stripped,
    )
    if tree is not None:
        obj.save_typetree(tree)
    file.objects[path_id] = obj
    return obj


def texture_edge_device_check(sizes):
    """The receipt entry of the GLES texture-size device check (``TEXTURE_EDGE_DEVICE_CHECK``) for a stage whose
    textures (``sizes``: (width, height) pairs) have an edge above ``DEVICE_CHECKED_TEXTURE_EDGE``, else None."""
    edge = max((max(size) for size in sizes), default=0)
    if edge <= DEVICE_CHECKED_TEXTURE_EDGE:
        return None
    return {"check": "GL_MAX_TEXTURE_SIZE", "maxEdge": edge, "rule": TEXTURE_EDGE_DEVICE_CHECK}


def _check_dimensions(image, max_edge=None):
    max_edge = MAX_TEXTURE_EDGE if max_edge is None else max_edge
    require(0 < image.width <= max_edge and 0 < image.height <= max_edge,
            "A stage texture exceeds the supported dimensions.")


def _local_materials(renderer, shared_file, textures, *, names=None, tints=None, max_edge=None, max_bytes=None):
    """``max_edge`` / ``max_bytes`` default to the stage limits; member props pass their own."""
    max_bytes = MAX_TEXTURE_BYTES if max_bytes is None else max_bytes
    require(0 < len(textures) <= MAX_MATERIALS, "The stage has an unsupported number of material slots.")
    for reference in renderer.read().m_Materials:
        material = reference.deref()
        if material.assets_file is not shared_file:
            continue
        tree = material.read_typetree()
        main = dict(tree["m_SavedProperties"]["m_TexEnvs"]).get("_MainTex", {})
        tex_ref = main.get("m_Texture", {})
        template = shared_file.objects.get(tex_ref.get("m_PathID"))
        if tex_ref.get("m_FileID") == 0 and template is not None and template.type.name == "Texture2D":
            break
    else:
        raise ValueError("Use a stage template with a local diffuse texture and material.")

    next_id = max(shared_file.objects) + 1
    links = []
    texture_ids = {}
    total = 0
    for index, image in enumerate(textures):
        _check_dimensions(image, max_edge)
        width, height = image.size
        data, fmt = image_to_texture2d(image, TextureFormat.RGBA32)
        key = (width, height, hashlib.sha256(data).digest())
        if key not in texture_ids:
            total += len(data)
            require(total <= max_bytes, "Decoded stage textures exceed the supported size.")
            tex = template.read_typetree()
            tex.update(m_Name=f"StageTexture{index}", m_Width=width, m_Height=height, m_MipCount=1,
                       m_TextureFormat=int(fmt), m_CompleteImageSize=len(data), m_StreamingMipmaps=False)
            tex["image data"] = data
            tex["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
            _append_object(template, next_id, tex)
            texture_ids[key] = next_id
            next_id += 1

        tree["m_Name"] = f"StageMaterial{index}" if names is None else names[index]
        if tints is not None:
            colors = dict(tree["m_SavedProperties"]["m_Colors"])
            colors["_TintColor"] = dict(zip("rgba", tints[index]))
            tree["m_SavedProperties"]["m_Colors"] = list(colors.items())
        main["m_Texture"] = {"m_FileID": 0, "m_PathID": texture_ids[key]}
        _append_object(material, next_id, tree)
        links.append({"m_FileID": reference.m_FileID, "m_PathID": next_id})
        next_id += 1

    return links


def replace_mesh(raw, geometry, *, textures=None):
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
    count = len(textures) if textures is not None else None
    if textures is not None:
        renderer["m_Materials"] = _local_materials(renderers[0], obj.assets_file, textures)
        renderers[0].save_typetree(renderer)
    vertices, triangles = _write_geometry(obj, geometry, count, uv_float32=True)
    modified = env.file.save(packer="lz4")
    require(scene_identity(modified) == expected, "The written bundle changed the original scene identity.")
    written_objects = UnityPy.load(modified).objects
    written = next(obj for obj in written_objects if obj.type.name == "Mesh")
    handler = MeshHandler(written.read())
    handler.process()
    require(len(handler.m_Vertices) == vertices and len(handler.m_IndexBuffer) == triangles * 3,
            "The written mesh counts do not round-trip.")
    result = {"vertices": vertices, "triangles": triangles}
    if textures is not None:
        written = next(obj for obj in written_objects if obj.type.name == "MeshRenderer").read()
        dimensions = []
        for link in written.m_Materials:
            main = dict(link.read().m_SavedProperties.m_TexEnvs)["_MainTex"].m_Texture.read()
            dimensions.append([main.m_Width, main.m_Height])
        require(dimensions == [[image.width, image.height] for image in textures],
                "The written material textures do not round-trip.")
        result.update(materialSlots=count, textureWidths=[width for width, _ in dimensions])
    return modified, result


def synthetic_geometry(count=3):
    parts = []
    for index in range(count):
        offset = 3 * (index - (count - 1) / 2)
        parts.append({"positions": [[offset - 1, 0, 0], [offset + 1, 0, 0],
                                     [offset, 3, 0], [offset, 0, 2]],
                      "triangles": [[0, 1, 2], [1, 0, 3], [2, 1, 3], [0, 2, 3]],
                      "uv0": [[0, 0], [1, 0], [0.5, 1], [0.5, 0.5]],
                      "uv1": [[0, 0], [1, 0], [0.5, 1], [0.5, 0.5]]})
    return {"submeshes": parts}


def synthetic_textures():
    return [Image.new("RGBA", (16 + i, 16), (i * 27, 255 - i * 25, 112, 255)) for i in range(8)]


def _load_pngs(paths):
    images = {}
    total = 0
    for path in dict.fromkeys(paths):
        with Image.open(BytesIO(native._read(path, ".png", 20 << 20)), formats=("PNG",)) as image:
            _check_dimensions(image)
            total += image.width * image.height * 4
            require(total <= MAX_TEXTURE_BYTES, "Decoded stage textures exceed the supported size.")
            images[path] = image.convert("RGBA")
    return [images[path] for path in paths]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock-pack", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--geometry", type=Path, help="Geometry JSON with one ordered triangle mesh per material slot.")
    parser.add_argument("--texture", type=Path, action="append", help="Diffuse PNG for each geometry slot in order.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = read_stock_stage(args.stock_pack, args.catalog)
    if args.texture is not None and args.geometry is None:
        parser.error("--texture requires --geometry")
    require(args.texture is None or len(args.texture) <= MAX_MATERIALS, "Too many diffuse textures.")
    textures = None if args.texture is None else _load_pngs(args.texture)
    geometry = synthetic_geometry() if args.geometry is None else json.loads(native._read(args.geometry, ".json", 32 << 20))
    modified, result = replace_mesh(raw, geometry, textures=textures)
    with args.output.open("xb") as output:
        output.write(modified)
    print(json.dumps({**result, "sha256": hashlib.sha256(modified).hexdigest()}))


if __name__ == "__main__":
    main()
