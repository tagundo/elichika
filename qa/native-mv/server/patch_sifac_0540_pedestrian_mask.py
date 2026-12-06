"""Restore transparency on the original PS4 Pedestrian Mall screen mask."""

import gc
from hashlib import sha256

import UnityPy

from stage_scene_fixture import require


_STAGE_SHADER = -6509019661097744245
_SHADER_CAB = "cab-fc0511ca63f2d94bbfe211260d08ddd1"
_LOGO_PIXELS = "4b802b502107271a3a3db5d13712cd262f6fc490f82019bcbab98db79dfab774"
_MASK_PIXELS = "a3d97521ed742472a1fa22345edc85d83e5d9610a1e3656a1245d3a6f0c7b064"
_OPAQUE = {"_SrcBlend": 1., "_DstBlend": 0., "_ZWrite": 1.}
_TRANSPARENT = {"_SrcBlend": 5., "_DstBlend": 10., "_ZWrite": 0.}
_TRANSPARENT_QUEUE = 3000


def _material(bundle, object_name, material_name, dimensions, pixels):
    draws = []
    for obj in bundle.objects:
        if obj.type.name == "MeshRenderer":
            draw = obj.read()
            if draw.m_GameObject.deref().peek_name() == object_name:
                draws.append(draw)
    require(len(draws) == 1 and len(draws[0].m_Materials) == 1, f"Expected one original {object_name} draw.")
    draw, = draws
    require(draw.m_Enabled and not draw.m_CastShadows, f"The original {object_name} is not an active non-shadow draw.")
    material = draw.m_Materials[0].deref()
    tree = material.read_typetree(check_read=True)
    shader = tree["m_Shader"]
    externals = material.assets_file.externals
    require(tree["m_Name"] == material_name and shader["m_PathID"] == _STAGE_SHADER
            and 0 < shader["m_FileID"] <= len(externals)
            and externals[shader["m_FileID"] - 1].path.rsplit("/", 1)[-1].casefold() == _SHADER_CAB,
            f"The original screen material {material_name} does not use the native AS/Stage pass.")
    pointer = dict(tree["m_SavedProperties"]["m_TexEnvs"])["_MainTex"]["m_Texture"]
    texture = material.assets_file.objects.get(pointer["m_PathID"])
    require(pointer["m_FileID"] == 0 and texture is not None and texture.type.name == "Texture2D",
            f"The original screen material {material_name} does not have a local texture.")
    image = texture.read_typetree(check_read=True)
    require((image["m_Width"], image["m_Height"]) == dimensions and image["m_TextureFormat"] == 4
            and sha256(image["image data"]).hexdigest() == pixels,
            f"The original {material_name} pixels differ from the PS4 stage texture.")
    return material, tree


def _fingerprint(bundle, excluded):
    objects = {(asset.name, obj.path_id): sha256(obj.get_raw_data()).digest()
               for asset in bundle.assets for obj in asset.objects.values()
               if (asset.name, obj.path_id) != excluded}
    streams = {name: sha256(stream.bytes).digest() for name, stream in bundle.file.files.items()
               if not hasattr(stream, "objects")}
    return objects, streams


def patch_pedestrian_mask(raw):
    """Return the stage UnityFS and a receipt, changing only the mask's Material."""
    bundle = UnityPy.load(raw)
    _material(bundle, "monitor_001_mesh", "monitor_001", (960, 540), _LOGO_PIXELS)
    mask, tree = _material(bundle, "mon_dotmask", "mon_dotmask_mt", (128, 128), _MASK_PIXELS)
    key = (mask.assets_file.name, mask.path_id)
    floats = dict(tree["m_SavedProperties"]["m_Floats"])
    require(all(floats.get(field) == value for field, value in _OPAQUE.items())
            and "_ALPHA_TRANSPARENCY_MAIN_TEX_ALPHA" in tree["m_ShaderKeywords"].split()
            and tree["m_CustomRenderQueue"] == -1,
            "Expected the original unblended Pedestrian Mall screen mask.")
    original = _fingerprint(bundle, key)
    tree["m_SavedProperties"]["m_Floats"] = list({**floats, **_TRANSPARENT}.items())
    tree["m_CustomRenderQueue"] = _TRANSPARENT_QUEUE
    tree["stringTagMap"] = list({**dict(tree["stringTagMap"]), "RenderType": "Transparent"}.items())
    mask.save_typetree(tree)
    packed = bundle.file.save(packer="lz4")
    del bundle, mask
    gc.collect()

    reopened = UnityPy.load(packed)
    _material(reopened, "monitor_001_mesh", "monitor_001", (960, 540), _LOGO_PIXELS)
    mask, written = _material(reopened, "mon_dotmask", "mon_dotmask_mt", (128, 128), _MASK_PIXELS)
    require((mask.assets_file.name, mask.path_id) == key and written == tree and _fingerprint(reopened, key) == original,
            "The screen mask did not round-trip or another stage object or stream changed.")
    return packed, {"material": "mon_dotmask_mt", "stageSha256": sha256(packed).hexdigest(),
                    "logoPixelSha256": _LOGO_PIXELS, "maskPixelSha256": _MASK_PIXELS,
                    "renderQueue": _TRANSPARENT_QUEUE, "blend": _TRANSPARENT,
                    "otherStageObjectsUnchanged": len(original[0])}
