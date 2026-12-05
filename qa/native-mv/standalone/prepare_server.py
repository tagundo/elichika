"""Overlay one private registration onto an initialized standalone QA server."""

import argparse
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

from registered_replay import target_from_fixture

DRAFT_PACKAGE_SHA = "1d7fdb8bfa2fab89e87fecb968de02f220e7d7a2f31ba39072a172cdd0cb01f5"


def install_draft_package(package, destination, *, playback=False):
    from mv_song_pack import install_package

    installed = install_package(destination, package, target="standalone", expected_sha256=DRAFT_PACKAGE_SHA)
    if (installed["target"], installed["region"], installed["liveId"], installed["assetId"], installed["pickerStageId"]) != (
            "standalone", "gl", 93000, 9300001, 1000601):
        raise ValueError("The owned package does not register the expected standalone deck.")
    if playback:
        with ZipFile(package) as archive:
            receipt = archive.read("receipts/standalone-catalog.json")
        with (destination / "registration.json").open("xb") as output:
            output.write(receipt)
        if target_from_fixture(destination)["live"] != installed["liveId"]:
            raise ValueError("The installed standalone package does not match its native playback receipt.")
    return installed["liveId"]


def install(fixture, destination):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "local-app"))
    from replay_registered_mv_qa import planned_files, read_json

    target = target_from_fixture(fixture)
    registration = read_json(fixture / "registration.json")
    files, _, _ = planned_files(fixture, registration, registration["sourceCatalogSha256"])
    # The standalone client receives ordinary catalogs, charts and packs.
    for relative in files:
        if not relative.startswith(("assets/", "static/")):
            continue
        output = destination / relative
        if output.resolve() != output:
            raise ValueError("The standalone server destination contains a symbolic link.")
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(fixture / relative, output)
    return target["live"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", type=Path)
    source.add_argument("--draft-package", type=Path)
    parser.add_argument("--playback", action="store_true")
    parser.add_argument("--destination", required=True, type=Path)
    args = parser.parse_args()
    destination = args.destination.resolve(strict=True)
    if args.draft_package:
        print(install_draft_package(args.draft_package.resolve(strict=True), destination, playback=args.playback))
    else:
        if args.playback:
            parser.error("--playback requires --draft-package")
        print(install(args.fixture.resolve(strict=True), destination))


if __name__ == "__main__":
    main()
