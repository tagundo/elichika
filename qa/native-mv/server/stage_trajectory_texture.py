"""Store authored stage trajectory samples as a native Unity data texture."""

import numpy as np
from UnityPy.enums import TextureFormat

from stage_scene_mesh import _append_object, require
from stage_shader_emission import _current_tree


MAX_EDGE = 16_384
MAX_TEXELS = 4_194_304
_RGBA_FLOAT = int(TextureFormat.RGBAFloat)


def _payload(samples):
    require(isinstance(samples, np.ndarray) and samples.dtype.kind == "f" and samples.dtype.itemsize == 4
            and samples.ndim == 3 and samples.shape[2] == 4,
            "Provide float32 RGBA trajectory samples with shape (height, width, 4).")
    height, width, _ = samples.shape
    require(0 < width <= MAX_EDGE and 0 < height <= MAX_EDGE and width * height <= MAX_TEXELS,
            "The trajectory texture exceeds the supported dimensions.")
    require(np.isfinite(samples).all(), "Trajectory samples must be finite.")
    return width, height, samples.astype("<f4", copy=False).tobytes(order="C")


def append_trajectory_texture(template, samples, *, name):
    """Append an RGBAFloat Texture2D in the stock template's serialized file.

    Supply rows in Unity texel order. The first four floats are the RGBA
    channels of texel (0, 0). The returned object can be bound by its PathID.
    """
    width, height, pixels = _payload(samples)
    require(isinstance(name, str) and 0 < len(name) <= 128 and name.isprintable(),
            "Choose a valid trajectory texture name.")
    require(template.type.name == "Texture2D" and template.assets_file.header.endian == "<",
            "Choose a little-endian stock Unity Texture2D template.")
    data = _current_tree(template)
    require(data.get("m_TextureDimension") == 2 and data.get("m_ImageCount") == 1
            and "image data" in data and isinstance(data.get("m_TextureSettings"), dict),
            "The template does not have the stock single-image Texture2D layout.")
    identity = max(template.assets_file.objects, default=0) + 1
    require(identity < 2**63, "The serialized file has no available Texture2D path ID.")

    data.update(m_Name=name, m_Width=width, m_Height=height, m_CompleteImageSize=len(pixels),
                m_TextureFormat=_RGBA_FLOAT, m_ForcedFallbackFormat=_RGBA_FLOAT, m_DownscaleFallback=False,
                m_MipCount=1, m_IsReadable=False, m_StreamingMipmaps=False, m_StreamingMipmapsPriority=0,
                m_LightmapFormat=0, m_ColorSpace=0)
    data["m_TextureSettings"].update(m_FilterMode=0, m_Aniso=1, m_MipBias=0.,
                                     m_WrapU=1, m_WrapV=1, m_WrapW=1)
    data["image data"] = pixels
    data["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
    return _append_object(template, identity, data)
