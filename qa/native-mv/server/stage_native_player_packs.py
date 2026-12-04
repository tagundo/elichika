"""Stage verified original GL song packs beneath a private device-cache root."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from zipfile import ZipFile, ZipInfo

from prove_local_mv_session import SESSION_SHA, assets_for_session, check, file_hash
from start_native_mv_fixture import (COMMON_CUTIN_BYTES, LOADING_CARD_BYTES, SONG_EXTRA_BYTES, common_cutin_packs,
                                     loading_card_packs, song_package_extras)


def plan_packs(session, inventory, catalog, include_common_cutin=False, include_loading_card=False):
    extra = song_package_extras(session, inventory, catalog)
    expected_count, expected_bytes = 21, 39_891_201
    if include_common_cutin:
        cutins = common_cutin_packs(session, inventory, catalog)
        extra.extend(cutins)
        expected_count += len(cutins)
        expected_bytes += COMMON_CUTIN_BYTES
    if include_loading_card:
        loading = loading_card_packs(session, inventory, catalog)
        extra.extend(loading)
        expected_count += len(loading)
        expected_bytes += LOADING_CARD_BYTES
    packs = {pack["name"]: pack for pack in session["packs"] + extra}
    check(len(packs) == expected_count and sum(pack["bytes"] for pack in packs.values()) == expected_bytes,
          "The complete cache must match the 1203503 fixture")
    profiles = {pack["name"]: pack for pack in inventory["objects"]}
    with sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True) as database:
        for name, pack in packs.items():
            check(re.fullmatch(r"[a-z0-9]{6}", name) and pack["name"] == name, "Invalid physical pack ID")
            check((profiles[name]["size"], profiles[name]["sha256"]) == (pack["bytes"], pack["sha256"]),
                  "Stock pack identity differs from the pinned inventory")
            check(database.execute("SELECT 1 FROM m_asset_pack WHERE pack_name=?", (name,)).fetchone() == (1,),
                  "Catalog does not register the logical pack")
            addresses = set(database.execute("SELECT metapack_name,metapack_offset,file_size "
                                             "FROM m_asset_package_mapping WHERE pack_name=?", (name,)))
            check(addresses == {(None, 0, pack["bytes"])}, "Fixture expects the original whole logical pack")
            for section in pack.get("sections", ()):
                check(section["logicalPack"] == name and 0 <= section["offset"] < pack["bytes"]
                      and 0 < section["bytes"] <= pack["bytes"] - section["offset"],
                      "Stock asset section lies outside the verified logical pack")
    return packs, extra


def stage(args):
    os.umask(0o077)
    check(file_hash(args.session) == SESSION_SHA, "Session manifest does not match the known native fixture")
    session = json.loads(args.session.read_text())
    check(file_hash(args.inventory) == session["catalog"]["archiveCatalogSha256"], "Archive inventory is unpinned")
    inventory = json.loads(args.inventory.read_text())
    packs, extra = plan_packs(session, inventory, args.catalog, args.include_common_cutin, args.include_loading_card)
    check(not args.output.exists() and not args.output.is_symlink(), "Use a fresh private output path")

    with tempfile.TemporaryDirectory(prefix=".elichika-native-cache-", dir=args.output.parent) as temp:
        spool = Path(temp)
        cache = spool / "packed-files"
        cache.mkdir(mode=0o700)
        fetchable = ()
        if args.fetch_missing:
            fetchable = packs.values()
        elif args.fetch_extra:
            fetchable = extra
        missing = [row for row in fetchable if not (args.physical_root / row["name"]).exists()]
        if missing:
            budget = sum(pack["bytes"] for pack in fetchable)
            assets_for_session({"packs": missing}, inventory, spool, byte_limit=budget)
        records = []
        for name, pack in sorted(packs.items()):
            source = args.physical_root / name
            if not source.exists():
                source = spool / name
            check(source.is_file() and not source.is_symlink() and source.stat().st_size == pack["bytes"],
                  f"Original pack is missing or has an invalid size: {name}")
            # Original GetPackFilePath uses Substring(0, 1) for its package directory.
            relative = Path("pkg" + name[0]) / name
            target = cache / relative
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, target)
            check(file_hash(target) == pack["sha256"], f"Stock pack hash mismatch: {name}")
            records.append({"path": relative.as_posix(), "wholePack": True, "bytes": pack["bytes"],
                            "sha256": pack["sha256"]})
        check(not args.output.exists() and not args.output.is_symlink(), "Output path changed during verification")
        cache.rename(args.output)

    return {"schema": "elichika.original-gl-player-packs/1", "live": 12035, "asset": 1203503,
            "root": "original Jackpot PathResolver's verified device persistent path",
            "externalRootLookup": "UnityBridge.getExternalPersistentDirectoryPath => Activity.getExternalFilesDir(null)",
            "catalogSha256": session["catalog"]["assetCatalogSha256"], "ledgerWritten": False,
            "files": records, "stockBytes": sum(item["bytes"] for item in records)}


def archive(cache, destination, records):
    check(not destination.exists() and not destination.is_symlink(), "Use a fresh private ZIP path")
    with ZipFile(destination, "x") as output:
        for item in records:
            entry = ZipInfo(item["path"], date_time=(2026, 12, 4, 0, 0, 0))
            entry.external_attr = 0o100600 << 16
            entry.create_system = 3
            output.writestr(entry, (cache / item["path"]).read_bytes())
    with ZipFile(destination) as output:
        check(output.namelist() == [item["path"] for item in records], "Private ZIP contains unexpected entries")
        for item in records:
            with output.open(item["path"]) as source:
                check(hashlib.file_digest(source, "sha256").hexdigest() == item["sha256"],
                      "Private ZIP pack digest differs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("session", "inventory", "catalog", "physical-root", "output", "receipt"):
        parser.add_argument("--" + name, required=True, type=lambda path: Path(path).absolute())
    fetch = parser.add_mutually_exclusive_group()
    fetch.add_argument("--fetch-extra", action="store_true", help="retrieve missing additions to the base fixture")
    fetch.add_argument("--fetch-missing", action="store_true", help="retrieve any missing packs in the selected pinned closure")
    parser.add_argument("--include-common-cutin", action="store_true", help="add the pinned original common and trio cutin packs")
    parser.add_argument("--include-loading-card", action="store_true", help="add the exact stock jacket and transition backdrop packs")
    parser.add_argument("--zip", type=lambda path: Path(path).absolute(), help="also stage a private QA importer ZIP")
    args = parser.parse_args()
    check(args.receipt.parent != args.output and not args.receipt.exists() and not args.receipt.is_symlink(),
          "Use a new verification receipt outside the packed-files tree")
    if args.zip:
        check(args.zip.parent != args.output and args.zip != args.receipt
              and not args.zip.exists() and not args.zip.is_symlink(), "Use a new ZIP outside the packed-files tree")
    result = stage(args)
    if args.zip:
        archive(args.output, args.zip, result["files"])
    with args.receipt.open("x", encoding="utf-8") as receipt:
        json.dump(result, receipt, indent=2)
        receipt.write("\n")
    print(f"Verified {len(result['files'])} original logical packs ({result['stockBytes']} bytes).")


if __name__ == "__main__":
    main()
