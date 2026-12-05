"""Rebuild one complete 0540 installation pack from verified local inputs."""

import argparse
import json
import os
from pathlib import Path
import sys
from time import perf_counter

import numpy as np


sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from mv_song_pack import _archive
from patch_sifac_0540_body_retarget import BODY_SHA256, PACK_SHA256, read_member_payloads
from patch_sifac_0540_grip_ribbon import PROFILE, recalibrate
from patch_sifac_0540_stage_alignment import _source
from prepare_sifac_0540_body_audio import (
    NICO_AVATAR, NICO_CAB, NOESIS_REVISION, SOURCE_DIGESTS, check, digest, run, verified_asset,
)
from revise_sifac_0540_pack import build
from sifac_native_body_retarget import retarget_body


MODTOOLS_REVISION = "3f34487eddf79c6dbc3026d88e80a58c09e4e4e5"
PROP_SHA256 = "99c0a534cd46f5f5f39a4d16f28d48512db485b7a6f26247dbe1b28abdeab5bd"
VERIFIED_REBUILD_SHA256 = "8e7b7d1a56d8d893c70bec66b0a20ef62f4112647448db959fa5da532e761d21"
RETIRED = (
    "ccd92b84339f47632ae1b339c6f019e1fb565019cc912e1a470303999812e486",
    "2a1eb579d8be30444d180d417920d88fd3d0dd3accb0b7d8d5098a03b6624ed4",
)
GRIP_METERS = (0.0040396, 0.0003631, -0.0000182)


def rebuild(args):
    start = perf_counter()
    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    stock = _source(args.stock_model, profile["stockMemberSha256"], "stock Nico Avatar")
    rest = _source(args.rest, SOURCE_DIGESTS["rest"], "source bind rig")
    motion = _source(args.motion, SOURCE_DIGESTS["motion"], "source dance")
    accessory = _source(args.prop_source, profile["sourceSha256"], "source megaphone")
    dynamics = _source(args.dynamics, profile["dynamicsSha256"], "source ribbon dynamics")
    result = {"output": str(args.output), "sourcePackageSha256": PACK_SHA256}
    if args.output.exists():
        with _archive(args.package, expected_sha256=PACK_SHA256):
            pass
        check(digest(args.output) == VERIFIED_REBUILD_SHA256, "Choose a new output. This file is not the verified rebuild.")
        return {**result, "sha256": VERIFIED_REBUILD_SHA256, "matchesVerifiedPackage": True,
                "reused": True, "seconds": perf_counter() - start}

    from sifac_bmarc import parse_bmarc

    source_model = parse_bmarc(rest, "mod_09_nico").model
    source_clip, = parse_bmarc(motion, "mot_09_nico_0540_MTH").animations
    source_prop = parse_bmarc(accessory, args.prop_source.stem).model
    check(source_model is not None and source_prop is not None, "Expected the source performer and prop skeletons.")
    original_body, original_prop = read_member_payloads(args.package, (BODY_SHA256, PROP_SHA256))
    inputs_at = perf_counter()
    neutral_body, body_receipt = retarget_body(original_body, stock, source_model, source_clip)
    retarget_at = perf_counter()
    avatar = verified_asset(stock, NICO_CAB).objects[NICO_AVATAR].read_typetree(check_read=True)
    body, prop, ribbon_receipt = recalibrate(neutral_body, original_prop, avatar, source_model, source_clip,
                                             source_prop, dynamics, profile, np.asarray(GRIP_METERS, dtype=np.float32))
    ribbon_at = perf_counter()
    build(args.package, args.output, {}, body, prop, retired_predecessors=RETIRED)
    sha = digest(args.output)
    end = perf_counter()
    return {**result, "sha256": sha, "matchesVerifiedPackage": sha == VERIFIED_REBUILD_SHA256,
            "reused": False, "seconds": end - start, "stageSeconds": {
                "inputs": inputs_at - start, "retarget": retarget_at - inputs_at,
                "ribbon": ribbon_at - retarget_at, "package": end - ribbon_at,
            }, "body": body_receipt, "ribbon": ribbon_receipt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "stock-model", "rest", "motion", "prop-source", "dynamics", "noesis-tools", "modtools", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    check(not args.output.is_symlink() and args.output.parent.is_dir(), "Choose an output in an existing directory.")
    for name, path, expected in (("Noesis", args.noesis_tools, NOESIS_REVISION),
                                 ("ModTools", args.modtools, MODTOOLS_REVISION)):
        revision = run(f"{name} source revision check", ["git", "-C", path, "rev-parse", "HEAD"], 20)
        check(revision == expected, f"Use the verified {name} revision {expected}.")
    sys.path[:0] = [str(args.modtools.resolve(strict=True)), str(args.noesis_tools.resolve(strict=True))]
    print(json.dumps(rebuild(args), allow_nan=False))


if __name__ == "__main__":
    main()
