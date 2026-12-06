"""Apply the original SIFAC cel and subsurface response to the 0540 megaphone."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import sys

from build_sifac_0540_native_ambient import REPO, RevisionSource
from build_sifac_0540_prop_relighting import LIGHT_SHA256, _write_prop_revision
from build_sifac_0540_shared_lighting import STOCK_MODEL_PACK
from prepare_sifac_0540_body_audio import check
from sifasmv_member_costume import _shader


SOURCE = RevisionSource(
    "ff0f65704248dd7e3cc8bdf69ba109be4982631fd4b8807e3549c8421bb51ecb",
    {
        "editor": ("bc755a796dd1ed0119bfbd6b2b08a2b96b6b5e172b900d3eb8a24bade7911178", 18, 12),
        "standalone": ("265bdc46506d4529ae34d7efea73d23bad311ddba1912f3d644633087e811fc1", 16, 12),
    },
    STOCK_MODEL_PACK, (0, 0), False,
)
PACKS = {"editor": "mvstudio_e8f34c4cbd01dfa5_ea787ce931bb",
         "standalone": "mvstudio_e8f34c4cbd01dfa5_a86dc7d196ea"}
CELL_SHA256 = "27f2827b38c7c2299b39b256ab8be4121e61c09bb2be9afa69e2bbae3a8d7e9e"
CELL_ROW_SHA256 = "147727a8b6bb9f08ac26e11bba8e33f9c2830504cdea0cf82df383c99cefe4cb"
SHADOW_TEXTURES = (
    ("nicomic_mt", "88c00eb48e19f4f08925f908d1c910ac324ec0015fb56ec1ea3e403342961bef", (191, 125, 139)),
    ("nicomic_fur_mt", "a01efd3e3819e8f1abb70459cf70642c11977fb0dfbd025537f905afb16709a9", (194, 233, 241)),
)


def build(archive, output, light, cell_btx, solid_btx, fur_btx, wrapper, main):
    from member_prop_directional_shader import PropFurSource
    from member_prop_relighting import PROP_MAIN, PROP_WRAPPER, apply_source_prop_shading
    from webtools.core.sifac_stage_source import decoder_modules

    check(light["lightSha256"] == LIGHT_SHA256, "Choose the verified original Pedestrian Mall lights.")
    check(sha256(cell_btx).hexdigest() == CELL_SHA256, "Choose the original SIFAC cel lookup texture.")
    _, _, decoder, _ = decoder_modules()
    offset, = struct.unpack_from("<I", cell_btx, 24)
    ramp = decoder._decode_2d(cell_btx[offset:], 256, 256, cell_btx[16])[:256 * 4:4]
    check(sha256(ramp).hexdigest() == CELL_ROW_SHA256, "The source cel input row differs.")
    materials = []
    for (name, digest, rgb), raw in zip(SHADOW_TEXTURES, (solid_btx, fur_btx), strict=True):
        check(sha256(raw).hexdigest() == digest, "Choose the original shadow response for each prop material.")
        offset, = struct.unpack_from("<I", raw, 24)
        pixels = decoder._decode_2d(raw[offset:offset + 256], 16, 16, raw[16])
        check(all(max(abs(x - y) for x, y in zip(pixel, (*rgb, 255), strict=True)) <= 1
                  for pixel in struct.iter_unpack("4B", pixels)), "The source prop shadow texture is not constant.")
        materials.append((name, tuple(value / 255 for value in rgb)))

    templates = (_shader(wrapper, PROP_WRAPPER), _shader(main, PROP_MAIN))
    shell = PropFurSource(length=0.02, gravity=(0., -0.2, -0.2), tiling=10., threshold=(0., 1.))

    def update(raw, _asset):
        return apply_source_prop_shading(raw, light, *templates, materials, shell, ramp)

    return _write_prop_revision(archive, output, SOURCE, PACKS,
                                "e8f34c4cbd01dfa59362e196c2320b21a7bea2ad74a4e2980376c168e6227f65",
                                "1715f32d60506f28ddedb19f45e5053b9e6c31b2c56550677450ccd08c38da82", update)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("archive", "output", "stage-pac", "cell-btx", "solid-btx", "fur-btx", "prop-wrapper", "prop-main", "noesis-tools"):
        parser.add_argument("--" + argument, type=Path, required=True)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve(strict=True))

    from build_sifac_0540_pedestrian import STAGE_SHA256
    from sifac_member_light_source import read_member_light_profile

    light = read_member_light_profile(args.stage_pac, expected_sha256=STAGE_SHA256)
    print(json.dumps(build(args.archive, args.output, light, args.cell_btx.read_bytes(), args.solid_btx.read_bytes(),
                           args.fur_btx.read_bytes(), args.prop_wrapper, args.prop_main), ensure_ascii=False))


if __name__ == "__main__":
    main()
