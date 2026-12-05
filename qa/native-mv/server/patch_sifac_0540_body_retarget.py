"""Rebuild the 0540 body from the original BMARC rigs and the verified R7 pack."""

import argparse
import json
import os
from pathlib import Path
import sys

from live_install_core import encrypt_bytes
from mv_song_pack import _archive, _copy_verified, _read_package
from patch_sifac_0540_stage_alignment import _source
from prepare_sifac_0540_body_audio import NICO_MODEL, NOESIS_REVISION, REPO, SOURCE_DIGESTS, check, run
from sifac_native_body_retarget import retarget_body


PACK_SHA256 = "a9495308aa6f559c119226feaf7bb7a3193c81ab238cead369a40fc0936fac4a"
BODY_SHA256 = "bf569f7c3f6b137fd32d92c3c2f7594232b6641009f2c20e42d761f705caa155"


def read_member_payloads(path, digests):
    with _archive(path, expected_sha256=PACK_SHA256) as archive:
        package = _read_package(archive)
        check((package.live_id, package.asset_id) == (93000, 9300001)
              and set(package.profiles) == {"editor", "standalone"}, "The source is not the verified 0540 pack.")
        payloads = []
        for digest in digests:
            entries = [[item for item in profile.files.values() if item.sha256 == digest]
                       for profile in package.profiles.values()]
            check(all(len(items) == 1 for items in entries) and entries[0] == entries[1],
                  "The editor and standalone profiles must use the same verified member payloads.")
            encoded = bytearray()
            _copy_verified(archive, "payload/" + digest, entries[0][0], encoded.extend)
            payloads.append(encrypt_bytes(encoded))
        return payloads


def read_body(path):
    body, = read_member_payloads(path, (BODY_SHA256,))
    return body


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("package", "motion", "rest", "stock-model", "noesis-tools", "modtools", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    sys.path[:0] = [str(REPO), str(args.modtools.resolve(strict=True)), str(args.noesis_tools.resolve(strict=True))]
    check(run("Noesis source revision check", ["git", "-C", args.noesis_tools, "rev-parse", "HEAD"], 20)
          == NOESIS_REVISION, "Use the verified Noesis 0540 decoder revision.")
    from sifac_bmarc import parse_bmarc

    source_rest = parse_bmarc(_source(args.rest, SOURCE_DIGESTS["rest"], "source bind rig"), "mod_09_nico").model
    source_clip, = parse_bmarc(_source(args.motion, SOURCE_DIGESTS["motion"], "source dance"),
                               "mot_09_nico_0540_MTH").animations
    check(source_rest is not None and source_clip.name == "mot_09_nico_0540_MTH", "The original 0540 rig differs.")
    output, evidence = retarget_body(read_body(args.package), _source(args.stock_model, NICO_MODEL[2], "stock Nico Avatar"),
                                     source_rest, source_clip)
    with args.output.open("xb") as stream:
        stream.write(output)
    print(json.dumps(evidence))


if __name__ == "__main__":
    main()
