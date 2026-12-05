"""Overlay one private registration onto an initialized standalone QA server."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from zipfile import ZipFile

from registered_replay import target_from_fixture

DRAFT_PACKAGE_SHA = "5cfbf0b818fe860fefa80421298f6ce7d90e10c874fb0220208f5c6947c5d41a"
NATIVE_STAGE_FILE = "static/mvstudio_e2901966cf6de34c_84cc5cd1da1b"
NATIVE_STAGE_SHA = "e2901966cf6de34cc4c501e8058e47f00368123e4209c90a8043946aa9a1b6b8"
QA_NORMAL_DIFFICULTIES = ((93000101, 10), (93000201, 20))


def verify_native_picker_layout(destination, installed):
    """Verify that the installed standalone profile supplies all three native stage slots."""
    catalog = destination / "assets/db/gl/masterdata.db"
    live, asset, picker = (installed[key] for key in ("liveId", "assetId", "pickerStageId"))
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
        statement = ("SELECT live_stage_master_id,position,live_3d_asset_master_id FROM m_live_mv "
                     "WHERE live_id=? ORDER BY position")
        intended = [(picker, 1, asset), (1000702, 2, asset), (1000801, 3, asset)]
        if db.execute(statement, (live,)).fetchall() != intended:
            raise ValueError("The package must install three native picker slots for the same 0540 asset.")


def add_chartless_normal_difficulties(destination, installed):
    """Supply the native song picker metadata in the disposable QA server."""
    live, asset = (installed[key] for key in ("liveId", "assetId"))
    if (live, asset) != (93000, 9300001):
        raise ValueError("The QA difficulty metadata requires the exact 0540 live and asset.")
    if any((destination / f"assets/stages/{difficulty_id}.json").exists()
           for difficulty_id, _ in QA_NORMAL_DIFFICULTIES):
        raise ValueError("The QA difficulty aliases must have no rhythm chart.")
    catalog = destination / "assets/db/gl/masterdata.db"
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        read = "SELECT * FROM m_live_difficulty WHERE live_id=? OR live_difficulty_id IN (?,?,?)"
        rows = {row["live_difficulty_id"]: dict(row) for row in db.execute(read, (live, 93000301, 93000101, 93000201))}
        template = rows.get(93000301)
        if (template is None or (template["live_id"], template["live_3d_asset_master_id"],
                                 template["live_difficulty_type"], template["difficulty_const_master_id"])
                != (live, asset, 30, 93000301)):
            raise ValueError("The QA difficulty metadata needs the existing 0540 Advanced row and constant.")
        aliases = {difficulty_id: dict(template, live_difficulty_id=difficulty_id, live_difficulty_type=kind,
                                       skip_master_id=None, autoplay_requirement_id=None, is_count_target=0)
                   for difficulty_id, kind in QA_NORMAL_DIFFICULTIES}
        if rows not in ({93000301: template}, {93000301: template, **aliases}):
            raise ValueError("The installed 0540 difficulty metadata does not match the QA layout.")
        if len(rows) == 1:
            columns = ",".join('"' + column.replace('"', '""') + '"' for column in template)
            values = ",".join("?" for _ in template)
            db.executemany(f"INSERT INTO m_live_difficulty ({columns}) VALUES ({values})",
                           (tuple(row[column] for column in template) for row in aliases.values()))
    return [difficulty_id for difficulty_id, _ in QA_NORMAL_DIFFICULTIES]


def playback_registration(package, installed):
    with ZipFile(package) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    stage = manifest["targets"]["standalone"]["files"][NATIVE_STAGE_FILE]
    if stage["sha256"] != NATIVE_STAGE_SHA:
        raise ValueError("The standalone package does not carry the verified native stage payload.")
    # The corrected body, timeline, and prop share the already verified stage payload.
    return {"liveId": installed["liveId"], "assetId": installed["assetId"], "pickerStageId": installed["pickerStageId"],
            "memberId": manifest["nicoMemberId"], "suitId": manifest["nicoCostumeId"],
            "durationSeconds": manifest["durationSeconds"], "musicId": 90540, "timelineKey": "2bbd7694",
            "scene": "bg0006_01_s1", "stageModelKey": "mvstage_60bd4cd09c596a0e", "verifyCorrectedProp": True,
            "observeAnimatedRibbon": True,
            "verifyStandalonePickerSlots": True,
            "nativeStageTimeline": {"target": "/EntryPoint/Live/Stages/MainStage/bg0006_01_mdl/ElichikaStageRig",
                                    "shaftActivationBindings": 9,
                                    "crackerClock": {"rowScale": 8192, "rowRate": 60, "trajectoryRows": 1100, "cues": [
                                        {"startSeconds": 48.0, "firstRow": 0, "rowCount": 550},
                                        {"startSeconds": 79.2, "firstRow": 550, "rowCount": 550},
                                    ]}}}


def native_catalog_expectation(destination, receipt):
    gl = destination / "assets/db/gl"
    with closing(sqlite3.connect((gl / "masterdata.db").as_uri() + "?mode=ro", uri=True)) as master:
        prop, = master.execute("SELECT live_prop_skeleton_asset_path FROM m_live_3d_asset WHERE id=?",
                               (receipt["assetId"],)).fetchone()
    tables = {"timeline": ("live_timeline", receipt["timelineKey"]), "stage": ("stage", receipt["stageModelKey"]),
              "prop": ("live_prop_skeleton", prop)}
    packages = {"live": "live:9300001", "stage": "live:1900000001", "music": "music:93000"}
    with closing(sqlite3.connect((gl / "asset_a_en.db").as_uri() + "?mode=ro", uri=True)) as catalog:
        rows = {role: {"key": key, "pack": catalog.execute(f"SELECT pack_name FROM {table} WHERE asset_path=?",
                                                         (key,)).fetchone()[0]} for role, (table, key) in tables.items()}
        versions = {role: catalog.execute("SELECT version FROM m_asset_package WHERE package_key=?", (key,)).fetchone()[0]
                    for role, key in packages.items()}
    return {"rows": rows, "versions": versions}


def install_draft_package(package, destination, *, playback=False):
    from mv_song_pack import install_package

    installed = install_package(destination, package, target="standalone", expected_sha256=DRAFT_PACKAGE_SHA)
    if (installed["target"], installed["region"], installed["liveId"], installed["assetId"], installed["pickerStageId"]) != (
            "standalone", "gl", 93000, 9300001, 1000601):
        raise ValueError("The owned package does not register the expected standalone deck.")
    if playback:
        verify_native_picker_layout(destination, installed)
        receipt = playback_registration(package, installed)
        receipt["chartlessNormalDifficultyIds"] = add_chartless_normal_difficulties(destination, installed)
        receipt["nativeCatalogProbe"] = native_catalog_expectation(destination, receipt)
        with (destination / "registration.json").open("x", encoding="utf-8") as output:
            json.dump(receipt, output)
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
