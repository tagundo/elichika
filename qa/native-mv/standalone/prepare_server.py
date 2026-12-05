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

DRAFT_PACKAGE_SHA = "461d7e8be84de9abddd529492059c1156251c6ef7935fe2859b99a862f4ec67a"
NATIVE_STAGE_FILE = "static/mvstudio_e2901966cf6de34c_84cc5cd1da1b"
NATIVE_STAGE_SHA = "e2901966cf6de34cc4c501e8058e47f00368123e4209c90a8043946aa9a1b6b8"


def match_native_picker_layout(destination, installed):
    """Populate the three stage slots serialized in the stock standalone deck scene."""
    catalog = destination / "assets/db/gl/masterdata.db"
    live, asset, picker = (installed[key] for key in ("liveId", "assetId", "pickerStageId"))
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        statement = ("SELECT live_stage_master_id,position,live_3d_asset_master_id FROM m_live_mv "
                     "WHERE live_id=? ORDER BY position")
        stock = db.execute(statement, (12035,)).fetchall()
        if [(stage, position) for stage, position, _ in stock] != [(1000702, 1), (1000801, 2), (picker, 3)]:
            raise ValueError("The standalone catalog does not have the expected three stock stage slots.")
        intended = [(picker, 1, asset), (stock[0][0], 2, asset), (stock[1][0], 3, asset)]
        current = db.execute(statement, (live,)).fetchall()
        if current == intended:
            return
        if current != [(picker, 1, asset)]:
            raise ValueError("The standalone package must have the exact previous single stage registration.")
        db.executemany("INSERT INTO m_live_mv (live_id,live_stage_master_id,position,live_3d_asset_master_id) "
                       "VALUES (?,?,?,?)", [(live, *slot) for slot in intended[1:]])
        if db.execute(statement, (live,)).fetchall() != intended:
            raise ValueError("The standalone stage slots no longer resolve to the same registered MV asset.")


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
            "verifyStandalonePickerSlots": True,
            "nativeStageTimeline": {"target": "/EntryPoint/Live/Stages/MainStage/bg0006_01_mdl/ElichikaStageRig",
                                    "shaftActivationBindings": 9,
                                    "crackerClock": {"rowScale": 8192, "rowRate": 60, "trajectoryRows": 1100, "cues": [
                                        {"startSeconds": 48.0, "firstRow": 0, "rowCount": 550},
                                        {"startSeconds": 79.2, "firstRow": 550, "rowCount": 550},
                                    ]}}}


def install_draft_package(package, destination, *, playback=False):
    from mv_song_pack import install_package

    installed = install_package(destination, package, target="standalone", expected_sha256=DRAFT_PACKAGE_SHA)
    if (installed["target"], installed["region"], installed["liveId"], installed["assetId"], installed["pickerStageId"]) != (
            "standalone", "gl", 93000, 9300001, 1000601):
        raise ValueError("The owned package does not register the expected standalone deck.")
    if playback:
        match_native_picker_layout(destination, installed)
        receipt = playback_registration(package, installed)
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
