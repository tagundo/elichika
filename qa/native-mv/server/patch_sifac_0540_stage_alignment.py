"""Rebuild the stage-aligned Nico body clip from the verified original .7 package.

This reproduces the historical Android clip (ALIGNED_BODY_SHA256) byte for byte. That clip keeps
its travel on Hips_Position, which the costume's Move node scaling multiplies, so packs built
from it fail the node-scaling gate. New clips come from prepare_sifac_0540_body_audio.py, which
writes the travel on Reference/Move.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from prepare_sifac_0540_body_audio import (
    BODY_CAB, BODY_CLIP, NICO_AVATAR, NICO_CAB, NICO_MODEL, NOESIS_REVISION, REPO, SAMPLE_RATE,
    SOURCE_DIGESTS, SOURCE_FRAME, check, run, verified_asset,
)
from sifac_0540_root_motion import apply_source_stage_alignment, source_pelvis_positions


LIVE_ID, ASSET_ID = 93000, 9300001
FRAMES = 6644
PACKAGE_SHA256 = "1d7fdb8bfa2fab89e87fecb968de02f220e7d7a2f31ba39072a172cdd0cb01f5"
ENCRYPTED_SHA256 = "b0a36088624f89e63ec6cb5b07e922b1e0a3c5962a597144ca987a1857ec43a4"
OLD_BODY_SHA256 = "2f1afa734c96e886ff3fafad73bdc943ddd192bf0b20fb235726f7aec5658c57"
ALIGNED_BODY_SHA256 = "6499e20d7568af49dc57a8e5bce30a48c38717734ddbf2647a3f2b40886e1a29"
_MAX_SOURCE_BYTES = 16 << 20


def _source(path, expected, label):
    with path.open("rb") as source:
        raw = source.read(_MAX_SOURCE_BYTES + 1)
    check(0 < len(raw) <= _MAX_SOURCE_BYTES and sha256(raw).hexdigest() == expected,
          f"The verified {label} input differs.")
    return raw


def _body_from_package(path):
    from live_install_core import encrypt_bytes
    from mv_song_pack import PACK_PATH, _archive, _copy_verified, _read_package

    with _archive(path, expected_sha256=PACKAGE_SHA256) as archive:
        package = _read_package(archive)
        check((package.live_id, package.asset_id) == (LIVE_ID, ASSET_ID) and "editor" in package.profiles,
              "The .7 package does not contain the verified 0540 editor body.")
        profile = package.profiles["editor"]
        bodies = [item for name, item in profile.files.items() if PACK_PATH.fullmatch(name)
                  and item.sha256 == ENCRYPTED_SHA256]
        check(len(bodies) == 1, "The .7 package does not identify the original 0540 body.")
        encoded = bytearray()
        _copy_verified(archive, f"payload/{ENCRYPTED_SHA256}", bodies[0], encoded.extend)
    body = encrypt_bytes(encoded)
    check(sha256(body).hexdigest() == OLD_BODY_SHA256, "The original .7 body did not decode to the verified bytes.")
    return body


def patch_body(body, model, rest, motion):
    from sifac_bmarc import parse_bmarc

    asset = verified_asset(body, BODY_CAB)
    clip = asset.objects[BODY_CLIP]
    tree = clip.read_typetree(check_read=True)
    source_model = parse_bmarc(rest, "mod_09_nico").model
    source_clip, = parse_bmarc(motion, "mot_09_nico_0540_MTH").animations
    check(source_model is not None and source_clip.name == "mot_09_nico_0540_MTH" and source_clip.fps == SAMPLE_RATE,
          "The verified 0540 source lacks the expected rest rig or dance.")
    avatar = verified_asset(model, NICO_CAB).objects[NICO_AVATAR].read_typetree(check_read=True)
    pelvis = source_pelvis_positions(source_model, source_clip, SOURCE_FRAME, FRAMES)
    alignment = apply_source_stage_alignment(tree, avatar, pelvis, legacy_hips_position_travel=True)
    clip.save_typetree(tree)
    output = asset.parent.save(packer="lz4")
    check(sha256(output).hexdigest() == ALIGNED_BODY_SHA256,
          "The stage-aligned 0540 body does not match the verified Android output.")
    return output, alignment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "motion", "rest", "stock-model", "noesis-tools", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    args = parser.parse_args()
    os.umask(0o077)
    sys.path[:0] = [str(REPO), str(args.modtools.resolve(strict=True)), str(args.noesis_tools.resolve(strict=True))]
    check(run("Noesis source revision check", ["git", "-C", args.noesis_tools, "rev-parse", "HEAD"], 20)
          == NOESIS_REVISION, "Use the verified Noesis 0540 conversion revision.")
    body = _body_from_package(args.package)
    model = _source(args.stock_model, NICO_MODEL[2], "stock Nico Android model")
    rest = _source(args.rest, SOURCE_DIGESTS["rest"], "0540 rest rig")
    motion = _source(args.motion, SOURCE_DIGESTS["motion"], "0540 dance")
    output, alignment = patch_body(body, model, rest, motion)
    with args.output.open("xb") as destination:
        destination.write(output)
    print(json.dumps({"bodySha256": ALIGNED_BODY_SHA256, "bodyBytes": len(output), "sourceStageAlignment": alignment}))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TimeoutError) as error:
        sys.exit(str(error))
