"""Admit a compatible Unity scene bundle into a disposable GL Android MV fixture."""

import argparse
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
from tempfile import TemporaryDirectory

from original_before_mod_fixture import (
    LIVE, PICKER_STAGE, ROOT, STOCK, TARGET_ASSET, copied_catalogs, digest, identity, observe, readonly, require,
)
from prepare_edited_timeline_fixture import crypt_timeline
from stage_scene_motion import encode_motion

import mv_studio_manage as manage
import mv_studio_native_assets as native
from live_install_core import encrypt_bytes


STAGE_ID = 1900000000
SCHEMA = "elichika.native-stage-scene-fixture/1"


def scene_identity(raw):
    import UnityPy

    require(raw.startswith(b"UnityFS\0"), "The stage is not a plaintext UnityFS bundle.")
    environment = UnityPy.load(raw)
    objects = [obj for obj in environment.objects if obj.type.name == "AssetBundle"]
    require(len(objects) == 1, "The stage must contain one AssetBundle.")
    obj = objects[0]
    bundle = obj.read()
    require(bundle.m_IsStreamedSceneAssetBundle and int(obj.assets_file.target_platform) == 13,
            "The stage must be an Android streamed Unity scene bundle.")
    scenes = sorted({path for path, _ in bundle.m_Container
                     if PurePosixPath(path).suffix.casefold() == ".unity"})
    require(len(scenes) == 1, "The stage bundle must contain one .unity scene path.")
    scene = PurePosixPath(scenes[0]).stem
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,24}", scene), "The stage has an unsupported scene name.")
    files = {name.casefold(): file for name, file in environment.cabs.items()}
    externals = {(entry.name.casefold(), bytes(entry.guid).hex(), entry.type)
                 for file in files.values() for entry in getattr(file, "externals", ())
                 if entry.name.casefold() not in files}
    version = ".".join(obj.assets_file.unity_version.split(".")[:2])
    return scene, bundle.m_Name, version, set(bundle.m_Dependencies or ()), externals


def read_stock_stage(archive, catalog):
    golden = json.loads((ROOT / "qa/native-mv/inputs/fixtures/1203503-golden-session.json").read_text())
    pack, section = next((pack, section) for pack in golden["packs"] for section in pack["sections"]
                         if section["assetTable"] == "stage" and section["roles"] == [{"role": "stage"}])
    data = native._read(archive, archive.suffix.lower(), pack["bytes"])
    require(len(data) == pack["bytes"] and hashlib.sha256(data).hexdigest() == pack["sha256"],
            "The supplied donor pack does not match the pinned stock stage.")
    with closing(readonly(catalog)) as db:
        row = db.execute("SELECT pack_name,head,size,key1,key2 FROM stage WHERE asset_path=?",
                         (section["assetKey"],)).fetchone()
    require(row and row[:3] == (section["logicalPack"], section["offset"], section["bytes"]),
            "The stock stage section does not match the installed catalog.")
    _, head, size, key1, key2 = row
    raw = crypt_timeline(data[head:head + size], key1, key2)
    require(hashlib.sha256(raw).hexdigest() == section["sha256"], "The stock stage section checksum differs.")
    return raw


def _install_scene(root, gl, original, raw, scene_name):
    master = gl / "masterdata.db"
    catalog = gl / "asset_a_en.db"
    with native.pack_publication(root) as publish, closing(manage._connect(master, "rw")) as db:
        db.execute("ATTACH DATABASE ? AS android", (catalog.as_uri() + "?mode=rw",))
        with db:
            db.execute("BEGIN IMMEDIATE")
            donor = db.execute("SELECT * FROM m_live_stage WHERE id=?", (PICKER_STAGE,)).fetchone()
            model = db.execute("SELECT * FROM android.stage WHERE asset_path=?",
                               (donor["stage_model_asset_path"],)).fetchone()
            require(model is not None and db.execute("SELECT 1 FROM m_live_stage WHERE id=?", (STAGE_ID,)).fetchone() is None,
                    "The disposable stage slot is unavailable.")
            key = "mvstage_" + hashlib.sha256(raw).hexdigest()[:16]
            pack, size = publish(encrypt_bytes(raw))
            manage._insert(db, "android.stage", model, asset_path=key, pack_name=pack,
                           head=0, size=size, key1=0, key2=0)
            db.execute("INSERT INTO android.stage_dependency (asset_path,dependency) "
                       "SELECT ?,dependency FROM android.stage_dependency WHERE asset_path=?", (key, model["asset_path"]))
            deps = [row[0] for row in db.execute(
                "SELECT dependency FROM android.stage_dependency WHERE asset_path=? ORDER BY dependency", (key,))]
            require(deps, "The donor stage has no registered dependencies.")
            manage._insert(db, "m_live_stage", donor, id=STAGE_ID, scene_name=scene_name, stage_model_asset_path=key)
            db.execute("UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=?", (STAGE_ID, TARGET_ASSET))
            live_package, stage_package = f"live:{TARGET_ASSET}", f"live:{PICKER_STAGE}"
            category = manage._category(db, "android", live_package, model["pack_name"], 0)
            extras = [(pack, size, category)]
            manage._rebuild_package(db, "android", stage_package, f"live:{STAGE_ID}", set(), extras)
            replaced = ({model["pack_name"]} if manage._stock_pack_exclusive(
                db, "android", model["pack_name"], "stage", "asset_path", model["asset_path"]) else set())
            manage._rebuild_package(db, "android", live_package, live_package, replaced, extras)
            manage._sync_pack_rows(db, "gl", {pack}, schemas=("android",))
    staged = observe(gl, TARGET_ASSET)
    require(staged["pickerStages"] == original["pickerStages"]
            and staged["stage"]["live_stage_master_id"] == STAGE_ID
            and staged["stageScene"] == scene_name
            and staged["timelineSection"] == original["timelineSection"],
            "The stage fixture changed the original target selection or timeline.")
    return {
        "stageId": STAGE_ID, "scene": scene_name, "modelKey": key, "dependencyKeys": deps,
        "timelineKeyHex": staged["timelineKeyHex"],
        "managedPack": {"name": pack, "bytes": size, "sha256": digest(root / "static" / pack)},
    }


def _add_beam_fixture(nodes, motion):
    endpoint = [-math.sqrt(2), math.sqrt(2), 2 * math.sqrt(3)]
    positions, uv, colors, triangles = [], [], [], []
    for axis in (1, 0):
        base = len(positions)
        for fraction in (0, 0.5, 1):
            for u, side in ((0.5, 0), (0, 1), (1, -1)):
                point = [fraction * value for value in endpoint]
                point[axis] += side * (0.3 - 0.2 * fraction)
                positions.append(point)
                colors.append([0.25 + 0.5 * fraction, 0.5, 0.75, 1 - 0.75 * fraction])
                uv.append([u, fraction])
        triangles.extend([[base, base + 1, base + 3], [base + 3, base + 4, base + 6]])
    nodes.append({"name": "BeamMesh", "parent": 0, "readable": True, "submeshes": [{
        "positions": positions, "colors": colors, "uv0": uv, "triangles": triangles, "material": 1,
    }]})
    motion["laserMotion"] = {"fps": 60,
        "presets": {0: {"rayCount": 1, "visibleInterval": 2, "tilt": 30, "length": 4, "midpoint": 0.5,
                       "nearWidth": 0.3, "farWidth": 0.1, "rotation": 45, "spread": 0}},
        "emitters": [{"path": "Pivot/BeamMesh", "preset": 0, "spans": [{"start": 0, "end": 2, "phase": 0}]}]}


def stage_fixture(source, output, stock_pack, bundle=None, *, synthetic_mesh=False, synthetic_rig=False,
                  synthetic_material=False, synthetic_laser=False, motion=None):
    source, output = source.resolve(strict=True), output.resolve()
    require(not output.exists() and not output.is_relative_to(source),
            "Use a new disposable output directory outside the installed source.")
    gl = source / "assets/db/gl"
    original = observe(gl, TARGET_ASSET)
    require(identity(original) == STOCK and original["pickerStages"] == [PICKER_STAGE],
            "The source does not contain the pinned stock MV selection.")
    stock = read_stock_stage(stock_pack, gl / "asset_a_en.db")
    require(sum((bundle is not None, synthetic_mesh, synthetic_rig, synthetic_material, synthetic_laser)) <= 1,
            "Choose one provided or synthetic stage.")
    require(motion is None or bundle is not None, "A custom stage motion needs a provided rig scene.")
    mesh = rig = None
    if synthetic_mesh:
        from stage_scene_mesh import replace_mesh, synthetic_geometry, synthetic_textures

        textures = synthetic_textures()
        raw, mesh = replace_mesh(stock, synthetic_geometry(len(textures)), textures=textures)
    elif synthetic_rig or synthetic_material or synthetic_laser:
        from stage_scene_hierarchy import replace_hierarchy
        from stage_scene_mesh import synthetic_geometry, synthetic_textures

        parts = synthetic_geometry()["submeshes"]
        document = {"nodes": [
            {"name": "Pivot", "translation": [0, 1, 0]},
            {"name": "Arm", "parent": 0, "submeshes": [{**parts[0], "material": 0}]},
            {"name": "Tip", "parent": 1, "translation": [0, 0.5, 0], "submeshes": [{**parts[1], "material": 1}]},
            {"name": "Pedestal", "submeshes": [{**parts[2], "material": 2}]},
        ]}
        if synthetic_material:
            document["nodes"][2]["submeshes"].append({**parts[2], "material": 2})
        motion = {"duration": 2, "curves": [{"path": "Pivot/Arm", "property": "localPosition.x",
                                             "keys": [[0, 0, 2, 2], [0.5, 1, 2, 0, True],
                                                      [1, 3, 0, 0], [2, 3, 0, 0]]}]}
        if synthetic_material:
            motion["materialCurves"] = [
                {"material": "StageMaterial2", "property": "_EmissiveColor.r", "keys": motion["curves"][0]["keys"]},
                {"material": "StageMaterial2", "property": "_TintColor.b",
                 "keys": [[0, 0.25, 0, 0, True], [1, 0.75, 0, 0]]},
                {"material": "StageMaterial2", "property": "_MainTex.offset.x",
                 "keys": [[0, 0.125, 0, 0, True], [1, 0.5, 0, 0]]},
            ]
        if synthetic_laser:
            _add_beam_fixture(document["nodes"], motion)
        raw, rig = replace_hierarchy(stock, document, synthetic_textures()[:3])
    else:
        raw = stock if bundle is None else native._read(bundle, bundle.suffix.lower(), 32 * 1024 * 1024)
    base_name, internal, version, dependencies, externals = scene_identity(stock)
    candidate_name, other, candidate_version, candidate_deps, candidate_externals = scene_identity(raw)
    require(base_name == original["stageScene"] and other == internal and candidate_version == version
            and candidate_deps <= dependencies and candidate_externals <= externals,
            "The stage bundle identity or external references differ from the supported donor.")
    files = copied_catalogs(gl)
    source_hashes = {path.name: digest(path) for path in files}
    motion_receipt = {}
    with TemporaryDirectory(prefix=".stage-scene-fixture-", dir=output.parent) as work:
        temp = Path(work)
        fixture = temp / "fixture"
        staged_gl = fixture / "assets/db/gl"
        staged_gl.mkdir(parents=True, mode=0o700)
        for path in files:
            shutil.copyfile(path, staged_gl / path.name)
        require({path.name: digest(staged_gl / path.name) for path in files} == source_hashes,
                "The source catalogs changed while copying the disposable fixture.")
        staged = _install_scene(fixture, staged_gl, original, raw, candidate_name)
        if motion is not None:
            data = encode_motion(motion, TARGET_ASSET, candidate_name, staged["modelKey"])
            path = fixture / "native-stage-motion" / f"{TARGET_ASSET}.bin"
            path.parent.mkdir(mode=0o700)
            with path.open("xb") as out:
                out.write(data)
            motion_receipt = {"stageMotion": {"assetId": TARGET_ASSET, "bytes": len(data), "sha256": digest(path)}}
        canon = {path.name: digest(staged_gl / path.name) for path in files}
        require({path.name: digest(path) for path in files} == source_hashes,
                "An installed catalog changed during stage fixture preparation.")
        fixture.rename(output)
    return {
        "schema": SCHEMA, "input": "synthetic-laser" if synthetic_laser else "synthetic-material" if synthetic_material
        else "synthetic-rig" if synthetic_rig
        else "synthetic-mesh" if synthetic_mesh
        else "stock" if bundle is None else "provided",
        "selection": {"region": "gl", "liveId": LIVE, "assetId": TARGET_ASSET, "pickerStageId": PICKER_STAGE},
        **({"mesh": mesh} if mesh is not None else {}),
        **({"rig": rig} if rig is not None else {}),
        **motion_receipt,
        **staged, "bundleSha256": hashlib.sha256(raw).hexdigest(),
        "canonicalCatalogSha256": canon, "sourceCatalogSha256": source_hashes,
        "changedCatalogs": sorted(name for name, value in canon.items() if value != source_hashes[name]),
    }


def verify_playback(receipt, device, screenshot=None):
    sys.path.insert(0, str(ROOT / "qa/native-mv/local-app"))
    from editor_before_mod_qa import APP, CONTENT, EXTERNAL_CACHE, installed_catalog_hashes, verify_installed_managed_pack
    from editor_transport_qa import wait_for

    require(receipt.get("schema") == SCHEMA, "The stage fixture receipt is unrecognized.")
    pid = device.pid()
    require(pid and device.platform()["abi"] == "arm64-v8a", "The ARM64 Android editor is not running.")
    worker = device.renderer_pid(pid)
    require(worker and all(device.original_engine(pid).values()), "The original Unity worker has no verified frame.")
    device.require_same_apk_uid(pid, worker)
    expected = receipt["canonicalCatalogSha256"]
    require(installed_catalog_hashes(device, expected) == expected, "The installed app does not serve the staged catalogs.")
    pack = receipt["managedPack"]
    verify_installed_managed_pack(device, pack, require_cached=True)
    if receipt["input"] in {"stock", "synthetic-mesh", "synthetic-rig", "synthetic-material", "synthetic-laser"}:
        require(device.run("shell", "id", "-u").strip() == "0", "Stock repack proof needs the disposable device.")
        for args in (("run-as", APP, "test", "!", "-e", "files/files/pkgd/d09zd7"),
                     ("test", "!", "-e", f"{EXTERNAL_CACHE}/pkgd/d09zd7")):
            device.run("shell", *args)
    log = device.native_mv_log(worker)
    witness = set(CONTENT.findall(log))
    require(witness == {(str(TARGET_ASSET), receipt["timelineKeyHex"], receipt["scene"])},
            "The original Unity player did not confirm the loaded scene and advancing playback.")
    geometry = {}
    if "mesh" in receipt:
        vertices = receipt["mesh"]["vertices"]
        witnessed = {int(number) for number in re.findall(r"\bstageMeshVertices=(\d+)\b", log)}
        require(witnessed == {vertices}, "Unity did not bind the expected replacement geometry to the stage MeshFilter.")
        geometry = {"loadedStageMeshVertices": vertices}
        if "textureWidths" in receipt["mesh"]:
            widths = receipt["mesh"]["textureWidths"]
            bound = {tuple(map(int, list_.split(",")))
                     for list_ in re.findall(r"\bstageMaterialTextureWidths=(\d+(?:,\d+)*)\b", log)}
            require(bound == {tuple(widths)}, "Unity did not bind the expected stage renderer material textures.")
            geometry.update(loadedStageMaterialSlots=len(widths), loadedStageMaterialTextureWidths=widths)
    if "rig" in receipt:
        pattern = re.compile(r"\bOriginal stage rig motion sample time=([\d.]+) x=(-?[\d.]+) vertices=(\d+)\b")
        matched = wait_for("three original Unity stage rig clip samples", lambda: pattern.findall(device.native_mv_log(worker)),
                           12, lambda rows: len(set(rows)) >= 3)
        samples = sorted({(float(t), float(x), int(vertices)) for t, x, vertices in matched})
        require(len(samples) == 3 and all(lower <= t < upper and abs(x - expected(t)) < 0.025 and vertices == 4
                    for (t, x, vertices), (lower, upper, expected) in zip(samples, (
                        (0.25, 0.5, lambda t: 2 * t), (0.65, 1, lambda _: 1), (1.15, 2, lambda _: 3)))),
                "Unity did not sample the stage joint and bound mesh in the expected motion and hold spans.")
        geometry.update(loadedStageRigClipSamples=[{"time": t, "x": x, "vertices": n} for t, x, n in samples])
    if receipt["input"] == "synthetic-material":
        pattern = re.compile(r"\bstageMaterial time=([\d.]+) emissiveR=([\d.]+) tintB=([\d.]+) offsetX=([\d.]+) "
                             r"adjacent=(\d) alias=(\d) restored=(\d)\b")
        matched = wait_for("three original Unity stage material samples", lambda: pattern.findall(device.native_mv_log(worker)),
                           12, lambda rows: len(set(rows)) >= 3)
        materials = sorted({tuple(map(float, row)) for row in matched})
        require(len(materials) == 3 and all(adjacent == alias == 1 and abs(red - expected[0]) < 0.025
                    and abs(blue - expected[1]) < 0.001 and abs(offset - expected[2]) < 0.001
                    and restored == expected[3] for (_, red, blue, offset, adjacent, alias, restored), expected in zip(materials,
                        ((samples[0][1], 0.25, 0.125, 0), (1, 0.25, 0.125, 0), (3, 0.75, 0.5, 1)))),
                "Unity did not animate and restore the expected shared material independently of the adjacent slot.")
        geometry.update(loadedStageMaterialSamples=[{"time": t, "emissiveR": r, "tintB": b, "offsetX": x}
                                                     for t, r, b, x, *_ in materials], stageMaterialRestored=True)
    if receipt["input"] == "synthetic-laser":
        pattern = re.compile(r"\bstageBeam tick0X=(-?[\d.]+) tick0Y=(-?[\d.]+) tick1X=(-?[\d.]+) tick1Y=(-?[\d.]+) "
                             r"live=(\d) stop=(\d) fixed=(\d) restored=(\d)\b")
        matched = wait_for("original Unity beam mesh proof", lambda: pattern.findall(device.native_mv_log(worker)), 12)
        require(len(set(matched)) == 1, "Unity did not report one beam fixture result.")
        x0, y0, x1, y1, live, stop, fixed, restored = map(float, matched[0])
        require(abs(x0 + math.sqrt(2)) < 0.001 and abs(y0 - math.sqrt(2)) < 0.001 and abs(x1 + 2) < 0.001
                and abs(y1) < 0.001 and live == stop == fixed == restored == 1,
                "Unity did not update only the expected source-style beam center vertices and restore the probe.")
        geometry.update(loadedStageBeamTicks=[[x0, y0], [x1, y1]], stageBeamLiveClockVerified=True,
                        stageBeamFixedChannelsVerified=True, stageBeamRestoreVerified=True)
    if "stageMotion" in receipt:
        motion = receipt["stageMotion"]
        path = f"files/native-stage-motion/{motion['assetId']}.bin"
        require(motion["assetId"] == TARGET_ASSET and device.run("shell", "run-as", APP, "sha256sum", path).split() ==
                [motion["sha256"], path], "The loaded stage motion did not match the installed sidecar.")
        require("Original stage motion bound" in log, "The original Unity player did not bind the installed stage motion.")
        geometry.update(stageMotionSha256=motion["sha256"])
    if screenshot is not None:
        require(device.capture_preview(screenshot, pid), "Android did not capture the staged original scene.")
    device.require_same_apk_uid(pid, worker)
    return {"loadedScene": receipt["scene"], "stagePackSha256": pack["sha256"], "nativePlaybackVerified": True,
            **geometry}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("stage")
    for name in ("source", "stock-pack", "output"):
        stage.add_argument("--" + name, type=Path, required=True)
    source = stage.add_mutually_exclusive_group()
    source.add_argument("--bundle", type=Path, help="Compatible Android scene bundle; omit to exercise the pinned stock scene.")
    source.add_argument("--synthetic-mesh", action="store_true", help="Replace the pinned stage mesh with authored QA geometry.")
    source.add_argument("--synthetic-rig", action="store_true", help="Add a disposable stage rig and authored draw hierarchy.")
    stage.add_argument("--motion", type=Path, help="Authored stage motion JSON for a provided rig scene.")
    verify = commands.add_parser("verify")
    verify.add_argument("--receipt", type=Path, required=True)
    verify.add_argument("--serial", required=True)
    verify.add_argument("--adb", default="adb")
    verify.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    if args.command == "stage":
        motion = None if args.motion is None else json.loads(native._read(args.motion, ".json", 32 << 20))
        result = stage_fixture(args.source, args.output, args.stock_pack, args.bundle,
                               synthetic_mesh=args.synthetic_mesh, synthetic_rig=args.synthetic_rig, motion=motion)
    else:
        sys.path.insert(0, str(ROOT / "qa/native-mv/local-app"))
        from editor_transport_qa import Device

        device = Device(args.adb, args.serial, isolated_editor=True)
        result = verify_playback(json.loads(args.receipt.read_text()), device, args.screenshot)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
