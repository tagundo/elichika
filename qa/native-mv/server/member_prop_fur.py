"""Bind original shell-fur inputs to an existing Android hand prop draw."""

from hashlib import sha256
import math
import struct

import numpy as np
from UnityPy.enums import TextureFormat
from UnityPy.helpers.MeshHelper import MeshHandler

from member_prop_hierarchy import _object, _single, _tree
from stage_scene_hierarchy import _pointer
from stage_scene_mesh import _append_object, require


def _noise_pixels(raw, expected_sha256):
    from webtools.core.sifac_stage_source import decoder_modules

    require(40 <= len(raw) <= 6 * 1024 * 1024 and raw[:4] == b"btx\0"
            and raw[16] == 13 and raw[23] == 0 and sha256(raw).hexdigest() == expected_sha256,
            "Choose the pinned original 2D BC7 fur noise texture.")
    width, height = struct.unpack_from("<HH", raw, 8)
    offset, = struct.unpack_from("<I", raw, 24)
    levels = raw[18] + 1
    require(0 < width <= 2048 and 0 < height <= 2048 and 40 <= offset < len(raw)
            and levels <= max(width, height).bit_length(), "The original fur noise mip layout is invalid.")
    _, _, decoder, _ = decoder_modules()
    mips = bytearray()
    for level in range(levels):
        w, h = max(1, width >> level), max(1, height >> level)
        size = ((w + 3) // 4) * ((h + 3) // 4) * 16
        require(offset + size <= len(raw), "The original fur noise mip is truncated.")
        rgba = decoder._decode_2d(raw[offset:offset + size], w, h, raw[16])
        require(len(rgba) == w * h * 4, "The decoded fur noise has an invalid mip size.")
        # The source decoder produces top-down pixels, like our diffuse input.
        mips.extend(np.frombuffer(rgba, dtype="u1").reshape(h, w * 4)[::-1].tobytes())
        offset += size
    require(offset == len(raw), "The original fur noise has data outside its authored mip levels.")
    return width, height, levels, bytes(mips)


def pack_fur_cell_ramp(pixels, width, ramp):
    """Store the cel lookup in the unused green lane of the first noise row."""
    require(type(ramp) is bytes and len(ramp) == width and len(pixels) >= width * 4,
            "The source fur cel lookup must match the noise texture width.")
    packed = bytearray(pixels)
    packed[1:width * 4:4] = ramp
    return bytes(packed)


def _shell_vertex_data(mesh, mesh_tree, shell_layers, uv_stride):
    vertex_data = mesh_tree["m_VertexData"]
    size = vertex_data["m_VertexCount"]
    channels = vertex_data["m_Channels"]
    require(0 < size <= 200_000 and len(channels) == 14 and channels[3]["dimension"] == 4
            and channels[4]["dimension"] == channels[6]["dimension"] == 2
            and channels[3]["format"] == channels[4]["format"] == channels[6]["format"] == 0,
            "The original fur draw needs Float32 color and UV0/UV2 vertex channels.")
    native_mesh = mesh.read()
    streams = MeshHandler(native_mesh).get_streams(native_mesh.m_VertexData.m_Channels, size)
    data = bytearray(vertex_data["m_DataSize"])

    def field(channel, component):
        stream = streams[channel["stream"]]
        index = stream.offset + channel["offset"] + component * 4
        require(channel["offset"] + channel["dimension"] * 4 <= stream.stride
                and index + (size - 1) * stream.stride + 4 <= len(data),
                "The original fur vertex stream is truncated.")
        return np.ndarray((size,), dtype="<f4", buffer=data, offset=index, strides=(stream.stride,))

    alpha = field(channels[3], 3)
    u = field(channels[4], 0)
    shell = field(channels[6], 0)
    require(np.all(alpha == 1) and np.all(np.isfinite(shell)) and np.all((shell >= 0) & (shell <= 1)),
            "The authored fur shell coordinates or color alpha cannot be transferred losslessly.")
    scaled = shell.astype(np.float64) * (shell_layers - 1)
    rounded = np.rint(scaled)
    counts = np.bincount(rounded.astype(np.int32), minlength=shell_layers)
    require(np.all(np.abs(scaled - rounded) < 1e-5) and np.all(counts == counts[0]) and counts[0] > 0,
            "The mesh does not have the complete authored fur shell set.")
    digest = sha256(shell.tobytes()).hexdigest()
    stride = np.float32(uv_stride)
    half_stride = np.float32(uv_stride * 0.5)
    require(np.all(np.isfinite(u)) and np.all(np.abs(u) < half_stride),
            "The original fur U coordinates exceed the native shell packing range.")
    packed = (u.astype(np.float64) + rounded * stride).astype(np.float32)
    decoded = np.floor((packed + half_stride) / stride)
    reconstructed = packed - decoded * stride
    max_error = float(np.max(np.abs(reconstructed - u)))
    require(np.all(decoded == rounded) and max_error <= uv_stride * shell_layers * np.finfo(np.float32).eps,
            "The fur shell and U coordinates cannot be recovered from the native vertex stream.")
    u[:] = packed
    return bytes(data), digest, int(counts[0]), max_error


def _expand_bounds(bounds, shell_length):
    for axis in "xyz":
        extent = bounds["m_Extent"][axis]
        require(math.isfinite(extent) and extent >= 0, "The fur draw has invalid local bounds.")
        bounds["m_Extent"][axis] = extent + shell_length


def prepare_fur_material(bundle, material, noise_btx, *, noise_sha256, shell_layers, shell_length, uv_stride):
    """Wire the fur noise, stable shell lane and culling bounds before shader binding.

    The original fur uses the source BTX as repeat-sampled data. The native
    shader reads noise through `_RimlightTex` and recovers the shell index and
    source U from the primary UV stream that the native renderer retains.
    Geometry, vertex color, V, and the original UV2 are preserved.
    """
    require(type(shell_layers) is int and 2 <= shell_layers <= 128
            and type(shell_length) in (int, float) and math.isfinite(shell_length) and 0 < shell_length <= 0.1,
            "Choose the original fur shell count and displacement length.")
    require(type(uv_stride) in (int, float) and math.isfinite(uv_stride) and 1 <= uv_stride <= 16,
            "Choose the native shader's fur U packing stride.")
    file = material.assets_file
    require(bundle.assets_file is file and material.type.name == "Material" and int(file.target_platform) == 13
            and file.header.endian == "<", "Choose one Android hand prop material in its native prefab.")
    material_tree = _tree(material)
    reference = _pointer(material.path_id)
    attached = []
    for obj in file.objects.values():
        if obj.type.name in {"MeshRenderer", "SkinnedMeshRenderer"} and reference in _tree(obj)["m_Materials"]:
            attached.append(obj)
    renderer = _single(attached, "The fur material must belong to exactly one accessory draw.")
    renderer_tree = _tree(renderer)
    require(renderer.type.name == "SkinnedMeshRenderer" and renderer_tree["m_Enabled"]
            and renderer_tree["m_Materials"] == [reference] and len(renderer_tree["m_Bones"]) == 1,
            "Choose the original one-bone skinned fur draw.")
    mesh = _object(file, renderer_tree["m_Mesh"], "Mesh")
    mesh_tree = _tree(mesh)
    require(len(mesh_tree["m_SubMeshes"]) == 1 and mesh_tree["m_SubMeshes"][0]["topology"] == 0,
            "The fur accessory needs one indexed triangle shell draw.")
    data, shell_digest, count, max_uv_error = _shell_vertex_data(mesh, mesh_tree, shell_layers, uv_stride)
    for bounds in (mesh_tree["m_LocalAABB"], mesh_tree["m_SubMeshes"][0]["localAABB"], renderer_tree["m_AABB"]):
        _expand_bounds(bounds, shell_length)

    properties = material_tree["m_SavedProperties"]
    textures = dict(properties["m_TexEnvs"])
    require("_MainTex" in textures and "_RimlightTex" in textures and dict(properties["m_Floats"]).get("_RimglightIntensity") == 0,
            "The fur draw needs a local diffuse and a disabled native rim sampler.")
    template = _object(file, textures["_MainTex"]["m_Texture"], "Texture2D")
    texture = _tree(template)
    width, height, levels, pixels = _noise_pixels(noise_btx, noise_sha256)
    texture_id = max(file.objects) + 1
    require(texture_id < 2**63 and texture["m_TextureDimension"] == 2 and texture["m_ImageCount"] == 1,
            "The fur prefab needs an available local Texture2D slot.")
    rgba = int(TextureFormat.RGBA32)
    texture.update(m_Name="ElichikaFurNoise", m_Width=width, m_Height=height, m_MipCount=levels,
                   m_TextureFormat=rgba, m_ForcedFallbackFormat=rgba, m_CompleteImageSize=len(pixels),
                   m_IsReadable=False, m_DownscaleFallback=False, m_StreamingMipmaps=False,
                   m_StreamingMipmapsPriority=0, m_LightmapFormat=0, m_ColorSpace=0)
    texture["m_TextureSettings"].update(m_FilterMode=2, m_Aniso=1, m_MipBias=0., m_WrapU=0, m_WrapV=0, m_WrapW=0)
    texture["image data"] = pixels
    texture["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}

    container = _tree(bundle)
    entries = container["m_Container"]
    preload = container["m_PreloadTable"]
    require(len(entries) == 1 and entries[0][1]["preloadIndex"] == 0 and entries[0][1]["preloadSize"] == len(preload),
            "The fur prefab must have one complete Unity preload range.")
    preload.append(_pointer(texture_id))
    entries[0][1]["preloadSize"] += 1

    _append_object(template, texture_id, texture)
    textures["_RimlightTex"].update(m_Texture=_pointer(texture_id), m_Scale={"x": 1., "y": 1.}, m_Offset={"x": 0., "y": 0.})
    material.save_typetree(material_tree)
    mesh_tree["m_VertexData"]["m_DataSize"] = data
    mesh.save_typetree(mesh_tree)
    renderer.save_typetree(renderer_tree)
    bundle.save_typetree(container)
    return {"meshPathId": mesh.path_id, "rendererPathId": renderer.path_id, "noiseTexturePathId": texture_id,
            "shellLayers": shell_layers, "verticesPerLayer": count, "shellCoordinateSha256": shell_digest,
            "shellUvPacking": {"attribute": "TEXCOORD0.x", "stride": uv_stride, "maxUError": max_uv_error},
            "maximumDisplacement": shell_length, "sourceNoiseSha256": noise_sha256,
            "decodedNoiseSha256": sha256(pixels).hexdigest(), "noiseMipCount": levels}
