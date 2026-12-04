#!/usr/bin/env python3
"""Compare the pinned sample's plans or prepare a separate Guard probe APK."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from compose import NATIVE_PREFIX, SIGNATURE, check, copy_entry, file_sha, unique_safe_files, use_mv_loading_guard


SAMPLE_APK_SHA = "fe016ada2b2a8094ffd94add68272f216ed48101014e824d79e9dfb2483624f2"
CATALOG_SHA = {
    "masterdata.db": "650832f6ad058420796aaa332290e2c4ce2a9c753cab25b02066f6a3b9e25f0f",
    "asset_a_en.db": "626da754427c115a379d5666d12a454993501c218d3a674f3ae5b2b765a08630",
}
SELECTION = (12035, 1203503, 1000601)
REMOVED = {"if153x": 3735727, "s2wvq8": 4258358}


def compare_plan(apk, modtools):
    check(file_sha(apk) == SAMPLE_APK_SHA, "Expected the inspected signed sample APK")
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    sys.path.insert(0, str(modtools.resolve(strict=True)))
    from webtools.core import mv_native_cache

    with TemporaryDirectory(prefix="mv-guard-catalogs-") as directory, ZipFile(apk) as archive:
        root = Path(directory)
        catalogs = root / "assets/db/gl"
        catalogs.mkdir(parents=True)
        for name, expected in CATALOG_SHA.items():
            with archive.open(f"assets/payload/assets/db/gl/{name}") as source, (catalogs / name).open("xb") as output:
                shutil.copyfileobj(source, output)
            check(file_sha(catalogs / name) == expected, f"The signed GL catalog differs: {name}")
        args = (root, *SELECTION, catalogs / "masterdata.db", catalogs / "asset_a_en.db")
        loading_sections = mv_native_cache._loading_sections

        def keep_jacket(master, catalog, live_id):
            jacket, _ = loading_sections(master, catalog, live_id)
            return (jacket,)

        stock = mv_native_cache._catalogue_packs(*args)
        with patch.object(mv_native_cache, "_loading_sections", side_effect=keep_jacket):
            backdrop_only = mv_native_cache._catalogue_packs(*args)
        with patch.object(mv_native_cache, "_loading_sections", return_value=()):
            guard = mv_native_cache._catalogue_packs(*args)

    stock_sizes = {name: item["size"] for name, item in stock.items()}
    guard_sizes = {name: item["size"] for name, item in guard.items()}
    backdrop_only_sizes = {name: item["size"] for name, item in backdrop_only.items()}
    removed = {name: stock_sizes[name] for name in stock.keys() - guard.keys()}
    check(removed == REMOVED and guard == {name: item for name, item in stock.items() if name not in REMOVED},
          "Removing only the loading-card descriptors changed another pack or probe")
    check(backdrop_only == {name: item for name, item in stock.items() if name != "s2wvq8"},
          "Removing only the loading backdrop changed another pack or probe")
    check((len(stock), sum(stock_sizes.values())) == (40, 121064072) and
          (len(guard), sum(guard_sizes.values())) == (38, 113069987), "The pinned plan totals differ")
    return {"sampleApkSha256": SAMPLE_APK_SHA, "catalogSha256": CATALOG_SHA,
            "selection": dict(zip(("liveId", "assetId", "pickerStageId"), SELECTION)),
            "stockPacks": stock_sizes, "stockBytes": sum(stock_sizes.values()),
            "omittingBackdropPacks": backdrop_only_sizes, "omittingBackdropBytes": sum(backdrop_only_sizes.values()),
            "omittingBothLoadingDescriptorsPacks": guard_sizes, "omittingBothLoadingDescriptorsBytes": sum(guard_sizes.values()),
            "loadingDescriptorOnlyPacksInPlan": removed}


def repack(apk, expected_apk_sha, output):
    check(file_sha(apk) == expected_apk_sha, "Previous direct-boot APK does not match its expected SHA-256")
    check(not output.exists(), "Guard probe output already exists")
    lib = NATIVE_PREFIX + "libil2cpp.so"
    started = False
    try:
        with ZipFile(apk) as source:
            files = unique_safe_files(source)
            check(lib in files, "Previous APK does not carry the original ARM64 library")
            changed = use_mv_loading_guard(source.read(lib))
            with ZipFile(output, "x", allowZip64=False) as target:
                started = True
                for name, member in files.items():
                    if not member.is_dir() and not SIGNATURE.fullmatch(name):
                        copy_entry(source, target, member, changed if name == lib else None)
    except BaseException:
        if started:
            output.unlink()
        raise
    return {"sourceApkSha256": expected_apk_sha, "unsignedApkSha256": file_sha(output),
            "guardIl2cppSha256": hashlib.sha256(changed).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="Compare plans from the exact signed GL sample")
    plan.add_argument("--apk", required=True, type=Path)
    plan.add_argument("--modtools", required=True, type=Path)
    reuse = commands.add_parser("repack", help="Derive an unsigned full-cache Guard build from an earlier direct APK")
    reuse.add_argument("--apk", required=True, type=Path)
    reuse.add_argument("--apk-sha256", required=True)
    reuse.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = (compare_plan(args.apk, args.modtools) if args.command == "plan" else
              repack(args.apk, args.apk_sha256, args.output))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
