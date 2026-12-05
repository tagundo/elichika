#!/usr/bin/env python3
"""Prepare a disposable legacy-format control with only the released prop corrected."""

import argparse
import json
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZipFile

from patch_sifac_0540_prop_bind_poses import PROP_SHA256, make_prop
from revise_sifac_0540_pack import _entry, _json, build
from mv_song_pack import describe


EXPECTED_PROP = "f0d840fde16229d37ae2f74705a85f4424d7a89d1ecdef3a4a80ca406d362278"


def compose_for_clean_install(base, output):
    # The .7 APK already supports a fresh install. Revision upgrade metadata
    # is deliberately omitted in this disposable prop-only comparison.
    with ZipFile(base) as source, ZipFile(output, "x") as destination:
        manifest = json.loads(source.read("manifest.json"))
        for profile in manifest["targets"].values():
            profile.pop("replaces")
        for member in source.namelist():
            if member == "manifest.json" or member.endswith(".previous.json"):
                continue
            with source.open(member) as origin, destination.open(_entry(member), "w") as target:
                copyfileobj(origin, target)
        destination.writestr(_entry("manifest.json"), _json(manifest))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(mode=0o700)
    plain, _, receipt = make_prop(args.archive)
    revision = args.work / "temporary-revision.sifasmv"
    fixed = args.work / "SIFAC-0540.sifasmv"
    build(args.archive, revision, {}, None, plain)
    compose_for_clean_install(revision, fixed)
    revision.unlink()
    describe(fixed)
    with ZipFile(args.archive) as original, ZipFile(fixed) as fixed_zip:
        old = json.loads(original.read("manifest.json"))
        candidate = json.loads(fixed_zip.read("manifest.json"))
        for target in old["targets"]:
            old_hashes = {row["sha256"] for row in old["targets"][target]["files"].values()}
            new_hashes = {row["sha256"] for row in candidate["targets"][target]["files"].values()}
            if old_hashes - new_hashes != {PROP_SHA256} or new_hashes - old_hashes != {EXPECTED_PROP}:
                raise ValueError("The controlled comparison changed more than the native prop.")
        prop = original.read("receipts/editor-prop.json")
        (args.work / "prop-receipt.json").write_bytes(prop)
    print(json.dumps({"propOnly": True, "encryptedPropSha256": EXPECTED_PROP, **receipt}, sort_keys=True))


if __name__ == "__main__":
    main()
