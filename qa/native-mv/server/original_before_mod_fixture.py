#!/usr/bin/env python3
"""Build and verify a disposable managed override for Android MV comparison QA."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import database_maintenance
import mv_studio_manage as manage
import mv_studio_stock as stock


LIVE = 12035
TARGET_ASSET = 1203503
SOURCE_ASSET = 1203502
PICKER_STAGE = 1000601
STOCK = ("$lv", 1000601, "bg0006_01_s1", "delkx5")
OVERRIDE_SOURCE = ("t+]", 1000801, "bg0008_01_s1", "571i8y")
MANIFEST = "masterdata_a_en"
ENGLISH_DICTIONARIES = ("android", "dummy", "inline_image", "ios", "k", "m", "petag", "s", "v")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def readonly(path):
    return sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)


def observe(gl, asset):
    master, catalog = gl / "masterdata.db", gl / "asset_a_en.db"
    with closing(readonly(master)) as db:
        stage_columns = ",".join(f"a.{name}" for name in stock.STAGE_FIELDS)
        row = db.execute(f"SELECT a.timeline,{stage_columns},s.scene_name FROM m_live_3d_asset a JOIN m_live_stage s "
                         "ON s.id=a.live_stage_master_id WHERE a.id=?", (asset,)).fetchone()
        require(row is not None, "The required real MV variant is missing")
        stage = dict(zip(stock.STAGE_FIELDS, row[1:-1]))
        key, scene = row[0], row[-1]
        picker = db.execute("SELECT live_stage_master_id FROM m_live_mv "
                            "WHERE live_id=? AND live_3d_asset_master_id=?", (LIVE, asset)).fetchall()
    with closing(readonly(catalog)) as db:
        timeline = db.execute("SELECT pack_name,head,size,key1,key2 FROM live_timeline WHERE asset_path=?",
                              (key,)).fetchone()
        package_key = f"live:{asset}"
        header = db.execute("SELECT version,pack_num FROM m_asset_package WHERE package_key=?",
                            (package_key,)).fetchone()
        packages = db.execute("SELECT pack_name,file_size,metapack_name,metapack_offset,category FROM "
                              "m_asset_package_mapping WHERE package_key=? ORDER BY pack_name", (package_key,)).fetchall()
    require(timeline and header and header[1] == len(packages), "The catalogued timeline or package is incomplete")
    return {"assetId": asset, "timelineKey": key, "timelineKeyHex": key.encode("ascii").hex(),
            "timelineSection": dict(zip(("pack", "head", "size", "key1", "key2"), timeline)),
            "pickerStages": [item[0] for item in picker], "stage": stage, "stageScene": scene,
            "packageVersion": header[0], "packageRows": [list(item) for item in packages]}


def identity(observed):
    return (observed["timelineKey"], observed["stage"]["live_stage_master_id"], observed["stageScene"],
            observed["timelineSection"]["pack"])


def copied_catalogs(gl):
    return sorted({*manage._paths(gl, "gl", True).values(), gl / MANIFEST,
                   *(gl / f"dictionary_en_{group}.db" for group in ENGLISH_DICTIONARIES)})


def stage_fixture(source, output):
    source = source.resolve(strict=True)
    output = output.resolve()
    require(not output.is_relative_to(source), "Use a new disposable fixture root outside the source")
    gl = source / "assets/db/gl"
    original = observe(gl, TARGET_ASSET)
    donor = observe(gl, SOURCE_ASSET)
    require(identity(original) == STOCK and original["pickerStages"] == [PICKER_STAGE] and
            identity(donor) == OVERRIDE_SOURCE, "The inspected real stock fixture selections differ")
    source_hashes = {path.name: digest(path) for path in copied_catalogs(gl)}
    output.mkdir(mode=0o700)
    disposable = output / "assets/db/gl"
    disposable.mkdir(parents=True)
    for name, expected in source_hashes.items():
        shutil.copyfile(gl / name, disposable / name)
        require(digest(disposable / name) == expected, "A source catalog changed during the copy")
    with database_maintenance.guard(output):
        applied = stock.apply_mv_timeline(output, region="gl", asset_id=TARGET_ASSET, timelines=None,
                                          source_asset_id=SOURCE_ASSET, stage=donor["stage"],
                                          expected_key=original["timelineKey"], backup=False, log=None)
    current = observe(disposable, TARGET_ASSET)
    override = applied["timeline"]
    require(applied["changed"] and applied["stageChanged"] and override["override"] and override["revision"] > 0 and
            override["stockKey"] == original["timelineKey"] and current["timelineKey"] != original["timelineKey"] and
            current["pickerStages"] == [PICKER_STAGE] and current["stage"] == donor["stage"] and
            current["timelineSection"] == donor["timelineSection"], "The managed fixture did not change both resources")
    require({name: digest(gl / name) for name in source_hashes} == source_hashes,
            "An installed input catalog changed while making the disposable fixture")
    edited_hashes = {name: digest(disposable / name) for name in source_hashes}
    return {"selection": {"region": "gl", "liveId": LIVE, "assetId": TARGET_ASSET, "pickerStageId": PICKER_STAGE},
            "stock": original, "ordinary": current, "managedRevision": override["revision"],
            "sourceCatalogSha256": source_hashes, "canonicalCatalogSha256": edited_hashes,
            "changedCatalogs": sorted(name for name, actual in edited_hashes.items() if actual != source_hashes[name])}


def stage_apk(apk, expected_sha, output):
    require(digest(apk) == expected_sha, "The disposable Android base APK does not match its recorded SHA-256")
    with TemporaryDirectory(prefix="mv-compare-installed-catalogs-") as root, ZipFile(apk) as archive:
        source = Path(root)
        gl = source / "assets/db/gl"
        gl.mkdir(parents=True)
        names = archive.namelist()
        for path in copied_catalogs(gl):
            bundled = "assets/payload/assets/db/gl/" + path.name
            require(names.count(bundled) == 1, f"The Android APK has no unique installed GL input {path.name}")
            with archive.open(bundled) as packed, path.open("xb") as copied:
                shutil.copyfileobj(packed, copied)
        return {"sourceApkSha256": expected_sha, **stage_fixture(source, output)}


def verify_snapshot(receipt, canonical_gl, snapshot_gl):
    require(observe(canonical_gl, TARGET_ASSET) == receipt["ordinary"], "The ordinary managed override changed")
    require({name: digest(canonical_gl / name) for name in receipt["canonicalCatalogSha256"]} ==
            receipt["canonicalCatalogSha256"], "One or more ordinary installed catalogs changed bytes")
    require(observe(snapshot_gl, TARGET_ASSET) == receipt["stock"],
            "The private snapshot did not restore the exact timeline section, stock stage and package")
    return {"ordinaryCatalogsUnchanged": True, "privateSnapshotMatchesStock": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("stage", help="Make a new disposable override from read-only installed catalogs")
    source = create.add_mutually_exclusive_group(required=True)
    source.add_argument("--source", type=Path, help="Installed source directory copied read-only")
    source.add_argument("--source-apk", type=Path, help="Exact signed APK containing the installed catalog payload")
    create.add_argument("--apk-sha256", help="Recorded source APK SHA-256")
    create.add_argument("--output", required=True, type=Path)
    verify = commands.add_parser("verify", help="Compare ordinary plus private catalogs against the fixture receipt")
    verify.add_argument("--receipt", required=True, type=Path)
    verify.add_argument("--canonical-gl", required=True, type=Path)
    verify.add_argument("--snapshot-gl", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "stage":
        if args.source_apk:
            if not args.apk_sha256:
                parser.error("--source-apk requires --apk-sha256")
            result = stage_apk(args.source_apk, args.apk_sha256, args.output)
        else:
            result = stage_fixture(args.source, args.output)
    else:
        result = verify_snapshot(json.loads(args.receipt.read_text(encoding="utf-8")), args.canonical_gl, args.snapshot_gl)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
