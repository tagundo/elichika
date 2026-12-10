"""Prepare the disposable stock-engine replay input for GL Android live 12035."""
from argparse import ArgumentParser
from copy import deepcopy
from hashlib import file_digest, sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

NEW_PACK = "mvqa23"
TIMELINE_KEY = "$lv"
PACK_PATH = f"pkg{NEW_PACK[0]}/{NEW_PACK}"
STOCK_PACK_SHA256 = "1bea6c502d53805978da9a8823a2b38dab55e8d3a2748c38d96e087eb13a26b4"
STOCK_TIMELINE_SHA256 = "097f00cedc71dd6d0bec3fd7c25dee9d8df8ec2b840a0a216bc3d89d649ac917"
CAMERA_TRACK = "CameraMotion/Camera1"


def track(document, name):
    selected = [item for item in document["tracks"] if item["label"] == name]
    assert len(selected) == 1
    return selected[0]


def crypt_timeline(data, key1, key2):
    from llas_asset_extractor import FIXED_KEY0
    from sifas_asset_crypto import decrypt_section_scalar

    output = bytearray(data)
    decrypt_section_scalar(output, FIXED_KEY0, key1, key2)
    return bytes(output)


def read_stock_pack_timeline(pack, catalog):
    source = catalog.resolve(strict=True).as_uri() + "?mode=ro"
    with sqlite3.connect(source, uri=True) as stock:
        name, head, size, key1, key2 = stock.execute(
            "SELECT pack_name, head, size, key1, key2 FROM live_timeline WHERE asset_path=?", (TIMELINE_KEY,)
        ).fetchone()
    assert (name, head, size) == ("delkx5", 1100269, 300856)
    assert sha256(pack).hexdigest() == STOCK_PACK_SHA256
    raw = crypt_timeline(pack[head:head + size], key1, key2)
    assert sha256(raw).hexdigest() == STOCK_TIMELINE_SHA256
    return raw


def load_stock_bundle(args):
    if args.stock_timeline:
        raw = args.stock_timeline.read_bytes()
        assert sha256(raw).hexdigest() == STOCK_TIMELINE_SHA256
        return raw
    with ZipFile(args.stock_cache) as stock:
        return read_stock_pack_timeline(stock.read("pkgd/delkx5"), args.catalog)


def add_camera_edit(raw, original, export_timeline):
    revised = deepcopy(original)
    camera = track(revised, CAMERA_TRACK)
    source = camera["events"][0]
    assert source["label"] == "0_442" and source["start"] == 0.0
    clone = deepcopy(source)
    clone["id"] = camera["id"] + ":u1"
    clone["sourceEvent"] = source["id"]
    clone["label"] = "Timeline QA"
    clone["start"] = 1.25
    camera["events"].append(clone)
    for keyframe in source["values"]["keyframes"]:
        keyframe["fov"] += 2.0
    return export_timeline(raw, "stock", revised["tracks"])


def make_bundle(stock_bytes, existing_camera_bytes):
    from webtools.core.mv_studio_timeline import export_timeline, parse_timeline

    original = parse_timeline(stock_bytes, "stock")
    camera_bytes = existing_camera_bytes if existing_camera_bytes else add_camera_edit(stock_bytes, original, export_timeline)
    camera_edit = parse_timeline(camera_bytes, "camera-edit")
    camera = CAMERA_TRACK
    floor = "StageEffect/Expert/Control/Floor"
    assert len(track(original, camera)["events"]) == 36
    assert len(track(camera_edit, camera)["events"]) == 37
    assert track(camera_edit, camera)["binding"] == track(original, camera)["binding"]
    before_fov = track(original, camera)["events"][0]["values"]["keyframes"][0]["fov"]
    after_fov = track(camera_edit, camera)["events"][0]["values"]["keyframes"][0]["fov"]
    assert abs(after_fov - before_fov - 2.0) < 1e-6

    revised = deepcopy(camera_edit)
    floor_track = track(revised, floor)
    previous = floor_track["events"][0]
    assert previous["label"] == "fx_flo_so2035_01"
    assert previous["values"]["playableClass"] == "CustomControlClip"
    assert all(e["start"] + e["duration"] <= 8.5 or e["start"] >= 10.0 for e in floor_track["events"])
    clone = deepcopy(previous)
    clone["id"] = floor_track["id"] + ":u1"
    clone["sourceEvent"] = previous["id"]
    clone["label"] = "Floor QA"
    clone["start"] = 8.5
    clone["duration"] = 1.5
    clone["editableValues"] = [field for field in clone["editableValues"] if field not in ("offset", "weight")]
    floor_track["events"].append(clone)

    edited = export_timeline(camera_bytes, "camera-edit", revised["tracks"])
    parsed = parse_timeline(edited, "edited-replay")
    new_camera = track(parsed, camera)
    assert len(new_camera["events"]) == 37
    assert new_camera["binding"] == track(original, camera)["binding"]
    assert new_camera["events"][0]["values"]["keyframes"][0]["fov"] == after_fov
    assert [e["start"] for e in new_camera["events"] if e["label"] == "Timeline QA"] == [1.25]
    new_floor = track(parsed, floor)
    assert len(new_floor["events"]) == len(track(original, floor)["events"]) + 1
    added = next(e for e in new_floor["events"] if e["label"] == "Floor QA")
    assert (added["start"], added["duration"]) == (8.5, 1.5)
    assert added["values"]["asset"] == previous["values"]["asset"]
    assert parsed["duration"] == original["duration"]
    return edited, {"originalClipCount": 36, "editedClipCount": 37, "beforeFirstFov": before_fov,
                    "afterFirstFov": after_fov, "cameraAddedStart": 1.25,
                    "originalFloorClipCount": len(track(original, floor)["events"]),
                    "editedFloorClipCount": len(new_floor["events"]),
                    "floorAddedStart": 8.5, "floorAddedEnd": 10.0,
                    "duration": parsed["duration"]}, sha256(camera_bytes).hexdigest()


def configure_catalog(original_catalog, output_path, replacement_bytes):
    source = original_catalog.resolve(strict=True).as_uri() + "?mode=ro"
    with sqlite3.connect(source, uri=True) as stock, sqlite3.connect(output_path) as db:
        stock.backup(db)
        existing = db.execute(
            "SELECT pack_name, head, size FROM live_timeline WHERE asset_path=?", (TIMELINE_KEY,)
        ).fetchone()
        assert existing == ("delkx5", 1100269, 300856)
        dependencies = db.execute(
            "SELECT dependency FROM live_timeline_dependency WHERE asset_path=? ORDER BY dependency", (TIMELINE_KEY,)
        ).fetchall()
        recorded = db.execute(
            "SELECT package_key, metapack_name, metapack_offset, category FROM m_asset_package_mapping WHERE pack_name=?",
            (existing[0],),
        ).fetchall()
        assert recorded == [("live:1203503", None, 0, 0)]
        db.execute("INSERT INTO m_asset_pack (pack_name, auto_delete) VALUES (?, 0)", (NEW_PACK,))
        db.execute(
            "INSERT INTO m_asset_package_mapping (package_key, pack_name, file_size, metapack_name, metapack_offset, category)"
            " VALUES (?, ?, ?, NULL, 0, ?)",
            (recorded[0][0], NEW_PACK, replacement_bytes, recorded[0][3]),
        )
        updated = db.execute(
            "UPDATE live_timeline SET pack_name=?, head=0, size=?, key1=0, key2=0 WHERE asset_path=?",
            (NEW_PACK, replacement_bytes, TIMELINE_KEY),
        )
        assert updated.rowcount == 1
        assert db.execute(
            "SELECT dependency FROM live_timeline_dependency WHERE asset_path=? ORDER BY dependency", (TIMELINE_KEY,)
        ).fetchall() == dependencies
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
    return output_path


def fingerprint(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def make_replay(args, work):
    stock_bytes = load_stock_bundle(args)
    camera = args.camera_timeline.read_bytes() if args.camera_timeline else None
    bundle, facts, camera_hash = make_bundle(stock_bytes, camera)
    encrypted = crypt_timeline(bundle, 0, 0)
    assert encrypted != bundle and crypt_timeline(encrypted, 0, 0) == bundle
    bundle_path = work / NEW_PACK
    bundle_path.write_bytes(encrypted)
    catalog = configure_catalog(args.catalog, work / "asset_a_en.db", len(encrypted))
    output = work / "mv-lab-edited-cache.zip"
    with ZipFile(args.stock_cache) as stock, ZipFile(output, "x") as edited:
        assert len(stock.namelist()) == 25 and PACK_PATH not in stock.namelist()
        for name in stock.namelist():
            edited.writestr(ZipInfo(name), stock.read(name))
        edited.writestr(ZipInfo(PACK_PATH), encrypted)
    with ZipFile(output) as edited:
        assert len(edited.namelist()) == 26 and edited.read(PACK_PATH) == encrypted
    receipt = {"region": "gl", "platform": "android", "language": "en",
               "liveMasterId": 12035, "assetId": 1203503, "timelineKey": TIMELINE_KEY,
               "newPack": NEW_PACK, "deviceCacheRelativePath": "files/files/" + PACK_PATH,
               "newPackBytes": len(encrypted), "newPackSha256": sha256(encrypted).hexdigest(),
               "editedTimelineSha256": sha256(bundle).hexdigest(), "stockTimelineSha256": sha256(stock_bytes).hexdigest(),
               "cameraTimelineSha256": camera_hash,
               "stockCatalogSha256": fingerprint(args.catalog), "stockCacheSha256": fingerprint(args.stock_cache),
               "catalogSha256": fingerprint(catalog), "editedCacheSha256": fingerprint(output),
               "expectedNativeTimeline": facts,
               "runtimeReplayVerified": False}
    (work / "edited-replay-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--stock-timeline", type=Path,
                        help="Use the pinned decrypted timeline instead of reading the verified stock cache ZIP.")
    parser.add_argument("--camera-timeline", type=Path,
                        help="Reuse the original camera-only QA edit instead of generating it from stock.")
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("--stock-cache", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("Use a fresh private output directory.")
    with TemporaryDirectory(prefix=".native-mv-edited-", dir=args.output.parent) as stage:
        work = Path(stage) / "replay"
        work.mkdir(mode=0o700)
        receipt = make_replay(args, work)
        work.rename(args.output)
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
