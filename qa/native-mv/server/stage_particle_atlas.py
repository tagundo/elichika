"""Bind the decoded source particle atlas with explicit texture sampling."""

from UnityPy.enums import TextureFormat

from stage_scene_mesh import _append_object, require
from stage_shader_emission import _current_tree


def bind_particle_atlas(material, *, filter_mode, wrap_u, wrap_v, color_space):
    """Clone a material's local base RGBA32 atlas with its verified sampling.

    Supply Unity filter, wrap and texture color-space enum values. The input
    pixels are already in native row order from the stage texture writer.
    """
    require(type(filter_mode) is int and filter_mode in (0, 1)
            and all(type(mode) is int and mode in (0, 1, 2, 3) for mode in (wrap_u, wrap_v))
            and type(color_space) is int and color_space in (0, 1),
            "Choose explicit base-level particle atlas sampling.")
    require(material.type.name == "Material", "Choose a native particle Material.")
    tree = _current_tree(material)
    textures = tree["m_SavedProperties"]["m_TexEnvs"]
    slots = [value for name, value in textures if name == "_MainTex"]
    require(len(slots) == 1, "The particle material needs one original _MainTex slot.")
    slot, = slots
    reference = slot["m_Texture"]
    file = material.assets_file
    donor = file.objects.get(reference["m_PathID"])
    require(reference["m_FileID"] == 0 and donor is not None and donor.type.name == "Texture2D",
            "The particle material needs a local Texture2D atlas.")
    data = _current_tree(donor)
    width, height = data["m_Width"], data["m_Height"]
    require(data["m_TextureFormat"] == int(TextureFormat.RGBA32)
            and data["m_ImageCount"] == data["m_MipCount"] == 1 and data["m_TextureDimension"] == 2
            and width > 0 and height > 0 and data["m_StreamData"]["size"] == 0
            and len(data["image data"]) == data["m_CompleteImageSize"] == width * height * 4,
            "The particle atlas must contain one complete inline RGBA32 mip.")

    identity = max(file.objects, default=0) + 1
    require(identity < 2**63, "The serialized file has no available atlas path ID.")
    data.update(m_ColorSpace=color_space, m_StreamingMipmaps=False, m_StreamingMipmapsPriority=0,
                m_DownscaleFallback=False)
    data["m_TextureSettings"].update(m_FilterMode=filter_mode, m_Aniso=1, m_MipBias=0.,
                                     m_WrapU=wrap_u, m_WrapV=wrap_v)
    atlas = _append_object(donor, identity, data)
    slot["m_Texture"] = {"m_FileID": 0, "m_PathID": identity}
    material.save_typetree(tree)
    return atlas
