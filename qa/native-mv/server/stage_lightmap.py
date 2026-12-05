"""Author a neutral dLDR lightmap for native imported AS/Stage renderers."""

from struct import pack

from UnityPy.enums import TextureFormat

from stage_scene_mesh import _append_object, require


_LABEL = "ElichikaNeutralStageLightmap"
_PIXEL = pack("<4e", .5, .5, .5, 1.)
_IDENTITY_ST = {"x": 1., "y": 1., "z": 0., "w": 0.}


def _settings(scene):
    objects = [obj for obj in scene.objects.values() if obj.type.name == "LightmapSettings"]
    require(len(objects) == 1, "Use a stage scene with one original LightmapSettings object.")
    settings = objects[0]
    tree = settings.read_typetree()
    require(tree.get("m_LightmapsMode") == 0 and isinstance(tree.get("m_Lightmaps"), list),
            "The stage scene must use non-directional lightmaps.")
    return settings, tree


def _texture(pointers):
    if pointers.m_DirLightmap.m_PathID or pointers.m_ShadowMask.m_PathID or not pointers.m_Lightmap.m_PathID:
        return None
    texture = pointers.m_Lightmap.deref()
    if texture is None or texture.type.name != "Texture2D":
        return None
    return texture


def add_neutral_dldr(scene):
    """Append an exactly neutral linear RGBAHalf texture to an existing dLDR table."""
    settings, tree = _settings(scene)
    maps = tree["m_Lightmaps"]
    slot = len(maps)
    require(0 < slot < 65534, "The stage lightmap table has no available index.")
    for index, pointers in enumerate(settings.read().m_Lightmaps):
        texture = _texture(pointers)
        if texture is None:
            continue
        data = texture.read_typetree()
        if (data.get("m_LightmapFormat") == 1 and data.get("m_TextureFormat") == int(TextureFormat.RGB24)
                and data.get("m_TextureDimension") == 2 and data.get("m_ImageCount") == 1
                and data.get("m_ColorSpace") == 1):
            break
    else:
        raise ValueError("The stage scene has no verified stock dLDR Texture2D template.")

    file = texture.assets_file
    identity = max(file.objects) + 1
    require(identity < 2**63, "The stage lightmap texture has no available path ID.")
    data.update(m_Name=_LABEL, m_Width=1, m_Height=1, m_CompleteImageSize=len(_PIXEL),
                m_TextureFormat=int(TextureFormat.RGBAHalf), m_MipCount=1, m_StreamingMipmaps=False)
    sampling = data["m_TextureSettings"]
    sampling.update(m_FilterMode=0, m_Aniso=1, m_MipBias=0., m_WrapU=1, m_WrapV=1, m_WrapW=1)
    data["image data"] = _PIXEL
    data["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
    _append_object(texture, identity, data)

    source = maps[index]
    added = {**source, "m_Lightmap": {**source["m_Lightmap"], "m_PathID": identity}}
    tree["m_Lightmaps"] = [*maps, added]
    settings.save_typetree(tree)
    return slot


def renderer_binding(index):
    return {"m_LightmapIndex": index, "m_LightmapTilingOffset": _IDENTITY_ST.copy()}


def verify_neutral_dldr(scene, slot, renderers):
    """Verify the written native pointers, texture format, and encoded unit gain."""
    settings, tree = _settings(scene)
    require(slot == len(tree["m_Lightmaps"]) - 1, "The imported stage lightmap slot did not round-trip.")
    texture = _texture(settings.read().m_Lightmaps[slot])
    require(texture is not None, "The imported stage lightmap texture pointer is missing.")
    data = texture.read()
    require(data.m_Name == _LABEL and data.m_Width == data.m_Height == data.m_MipCount == data.m_ImageCount == 1
            and data.m_TextureFormat == int(TextureFormat.RGBAHalf) and data.m_LightmapFormat == 1
            and data.m_ColorSpace == 1 and data.m_TextureSettings.m_FilterMode == 0
            and data.get_image_data() == _PIXEL,
            "The imported stage lightmap does not retain exact neutral half-float samples.")
    binding = renderer_binding(slot)
    for identity in renderers:
        renderer = scene.objects[identity].read_typetree()
        require(all(renderer[key] == value for key, value in binding.items()),
                "An imported stage renderer did not retain its neutral lightmap binding.")
