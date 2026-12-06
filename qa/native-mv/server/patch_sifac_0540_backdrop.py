"""Replace the native 0540 stage display art and retire its dot-mask overlay."""

import argparse
import gc
from hashlib import sha256
import json
import os
from pathlib import Path
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import UnityPy


STAGES = {
    "editor": "39cf0ee3dbd0c5c586ae25f527e35a1f6039ebce81d251d019906eb3f43c57d2",
    "standalone": "60bd4cd09c596a0eddaff99a529347bcbd343583d071e19f5f25b559cdd37bbd",
}
TEXTURE, DISPLAY_MATERIAL, DISPLAY_RENDERER, DOT_MASK_RENDERER = 29, 30, 243, 247
SIZE = (960, 540)


def create_backdrop():
    """Create original violet starfield artwork for the world-space LED wall."""
    width, height = SIZE
    y, x = np.ogrid[:height, :width]
    x = (x / (width - 1) - .5) * 2
    y = (y / (height - 1) - .5) * 2
    central = np.exp(-((x * .9) ** 2 + ((y + .25) * 1.1) ** 2) * 1.6)
    swoop = y - (.14 + .36 * x - .17 * np.sin(x * np.pi))
    haze = np.exp(-10 * swoop ** 2) * np.exp(-(x + .28) ** 2 * .95)
    light = np.exp(-150 * swoop ** 2) * np.exp(-(x + .40) ** 2 * 2.4)
    accent = np.exp(-((x - .62) ** 2 * 4 + (y + .42) ** 2 * 3))
    rgba = np.empty((height, width, 4), dtype=np.uint8)
    for channel, (base, center, cloud, ribbon, flare) in enumerate((
        (7, 20, 30, 21, 28), (4, 10, 10, 8, 7), (17, 33, 36, 28, 30),
    )):
        rgba[..., channel] = np.rint(base + central * center + haze * cloud + light * ribbon + accent * flare)
    rgba[..., 3] = 255
    art = Image.fromarray(rgba, "RGBA")
    stars = Image.new("RGBA", SIZE)
    draw = ImageDraw.Draw(stars)
    rng = random.Random(540)
    for _ in range(275):
        px, py = rng.randrange(width), rng.randrange(height)
        strength = rng.randrange(18, 115)
        draw.point((px, py), fill=(195, 162, 229, strength))
    for px, py, radius in ((160, 121, 11), (256, 323, 7), (328, 154, 8), (610, 134, 10),
                           (735, 263, 13), (825, 162, 9), (893, 346, 7), (82, 255, 7)):
        corners = [(px, py - radius), (px + 2, py - 2), (px + radius, py), (px + 2, py + 2),
                   (px, py + radius), (px - 2, py + 2), (px - radius, py), (px - 2, py - 2)]
        draw.polygon(corners, fill=(251, 194, 245, 180))
    art.alpha_composite(stars.filter(ImageFilter.GaussianBlur(5)))
    art.alpha_composite(stars)
    return art


def _objects(bundle):
    shared, = (asset for asset in bundle.assets if asset.name == "BuildPlayer-bg0006_01_s1.sharedAssets")
    scene, = (asset for asset in bundle.assets if asset.name == "BuildPlayer-bg0006_01_s1")
    return shared.objects, scene.objects


def _unchanged(bundle):
    edited = {("BuildPlayer-bg0006_01_s1.sharedAssets", TEXTURE), ("BuildPlayer-bg0006_01_s1", DOT_MASK_RENDERER)}
    return {(asset.name, obj.path_id): sha256(obj.get_raw_data()).digest()
            for asset in bundle.assets for obj in asset.objects.values() if (asset.name, obj.path_id) not in edited}


def patch_backdrop(raw, profile):
    if sha256(raw).hexdigest() != STAGES[profile]:
        raise ValueError("Select the verified 0540 retarget stage for this profile.")
    bundle = UnityPy.load(raw)
    original = _unchanged(bundle)
    shared, scene = _objects(bundle)
    original_material = shared[DISPLAY_MATERIAL].read_typetree(check_read=True)
    textures = dict(original_material["m_SavedProperties"]["m_TexEnvs"])
    renderer = scene[DISPLAY_RENDERER].read_typetree(check_read=True)
    if (original_material["m_Name"] != "monitor_001"
            or textures["_MainTex"]["m_Texture"] != {"m_FileID": 0, "m_PathID": TEXTURE}
            or renderer["m_Materials"] != [{"m_FileID": 1, "m_PathID": DISPLAY_MATERIAL}]):
        raise ValueError("The source display no longer selects the verified stage screen texture.")

    art = create_backdrop()
    texture = shared[TEXTURE].read()
    if texture.image.size != SIZE:
        raise ValueError("The source display dimensions differ from the original stage layout.")
    texture.set_image(art, target_format=4, mipmap_count=1)
    texture.save()

    overlay = scene[DOT_MASK_RENDERER]
    properties = overlay.read_typetree(check_read=True)
    if scene[properties["m_GameObject"]["m_PathID"]].read_typetree()["m_Name"] != "mon_dotmask":
        raise ValueError("The stage display overlay is missing.")
    properties["m_Enabled"] = False
    overlay.save_typetree(properties)

    packed = bundle.file.save(packer="lz4")
    del texture, overlay, scene, shared, bundle
    gc.collect()
    decoded = UnityPy.load(packed)
    revised_shared, revised_scene = _objects(decoded)
    image = revised_shared[TEXTURE].read().image
    if (image.size != SIZE or image.tobytes() != art.tobytes()
            or revised_scene[DOT_MASK_RENDERER].read_typetree()["m_Enabled"] or _unchanged(decoded) != original):
        raise ValueError("Reopening the backdrop changed the display art or another stage object.")
    return packed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--profile", required=True, choices=STAGES)
    args = parser.parse_args()
    os.umask(0o077)
    packed = patch_backdrop(args.input.read_bytes(), args.profile)
    with args.output.open("xb") as stream:
        stream.write(packed)
    print(json.dumps({"profile": args.profile, "stageSha256": sha256(packed).hexdigest(),
                      "display": "monitor_001_mesh", "size": SIZE, "dotMaskVisible": False}))


if __name__ == "__main__":
    main()
