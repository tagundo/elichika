"""Overlay one private registration onto an initialized standalone QA server."""

import argparse
from pathlib import Path
import shutil
import sys

from registered_replay import target_from_fixture

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "local-app"))
from replay_registered_mv_qa import planned_files, read_json


def install(fixture, destination):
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
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    args = parser.parse_args()
    print(install(args.fixture.resolve(strict=True), args.destination.resolve(strict=True)))


if __name__ == "__main__":
    main()
