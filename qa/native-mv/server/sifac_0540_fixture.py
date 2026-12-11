"""Register a local 0540 Android MV in a new disposable GL server data root."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import UnityPy

from original_before_mod_fixture import PICKER_STAGE, copied_catalogs, digest, require
from patch_sifac_0540_post import remove_donor_overlay_track, remove_donor_post_tracks, remove_donor_stage_tracks
from stage_scene_fixture import scene_identity
from stage_scene_motion import MAX_BYTES as MOTION_BYTES, encode_motion, refuse_stored_takes

import database_maintenance
from live_install_core import _pick_3d_suit
import mv_studio_manage as manage
import mv_studio_native_assets as native
from webtools.core import mv_native_cache, mv_studio_game
from webtools.core import mv_studio_sifac_camera, sifac_stage_source
from webtools.core import sifac_native_lips, sifac_stage_program
from webtools.core.mv_studio_timeline import export_timeline, parse_timeline


BASE_LIVE = 12035
BASE_ASSET = 1203503
NICO_LIVE = 10076
NICO_MEMBER = 9
BODY_KEY = "UGp"
BODY_OBJECT = 6826311605069373343
BODY_CAB = "CAB-a1600f34dce5a67c3abab6068c0996fe"
STAGE_ID = 1900000001


def _source_camera(raw, bscam, *, source_start_frame=749, duration=5_313_601 / 48_000, expected_shots=50):
    _, bmarc, _, _ = sifac_stage_source.decoder_modules()
    parsed = parse_timeline(raw, "0540")
    source = mv_studio_sifac_camera.build_track(
        bscam, parse_bscam=bmarc.parse_bscam, track_id="source-camera", name="SIFAC BSCAM",
        timeline_start=0, source_axes="right-handed-y-up-reflect-z", source_forward="negative-z",
        meters_per_unit=1., source_fov="vertical-degrees", source_start_frame=source_start_frame,
        playback_duration=duration)
    camera = mv_studio_sifac_camera.bind_native_track(bscam, parsed["tracks"], source)
    require(expected_shots is None or len(camera["events"]) == expected_shots,
            "The source camera does not have the expected shot count.")
    tracks = [camera if track["id"] == camera["id"] else track for track in parsed["tracks"]]
    return export_timeline(raw, "0540", tracks)


def _face_source(args, lead, duration):
    from webtools.core import sifac_native_eye_binding, sifac_native_face

    native_archive, *_ = sifac_stage_source.decoder_modules()
    common = sifac_stage_source._arc(native._read(args.common_face_pac, ".pac", sifac_stage_source.MAX_SOURCE_BYTES),
                                     native_archive)
    if "character_common.pac" in common:
        common = sifac_stage_source._arc(common["character_common.pac"], native_archive)
    character = sifac_stage_source._arc(native._read(args.character_face_pac, ".pac", sifac_stage_source.MAX_SOURCE_BYTES),
                                        native_archive)
    motions = sifac_stage_source._arc(character["motion.pac"], native_archive)
    blink = motions["mot_09_nico_facial_100_blink.bmarc"]
    require(blink[:8] == b"BMAR104\0", "The ordinary Nico blink is not a supported motion archive.")
    animation, = sifac_stage_source._arc(blink[8:], native_archive).values()
    timeline = sifac_native_face.read_performer_timeline(native._read(args.character_timeline, ".btlb", 2 * 1024 * 1024),
                                                       performer_id=NICO_MEMBER)
    presets = sifac_native_face.read_presets(common["facial_preset_datas.bin"])
    morph = sifac_native_face.read_morph_animation(animation)
    blinks, eyelid_coverage = sifac_native_eye_binding.blink_cues(timeline, presets, morph, audio_lead=lead, duration=duration)
    gaze, gaze_coverage = sifac_native_eye_binding.gaze_cues(timeline, audio_lead=lead, duration=duration)
    require(eyelid_coverage["boundBlinkCommands"] == 6 and gaze_coverage["boundCommands"] == 19,
            "The selected character files do not reproduce the verified 0540 blink and gaze counts.")
    return blinks, gaze, {"eyelids": eyelid_coverage, "gaze": gaze_coverage}


def _ready_timeline(raw, duration, lips=None, *, face=None):
    parsed = parse_timeline(raw, "0540")
    bound = None
    if lips is not None:
        raw, bound = sifac_native_lips.export_native_track(raw, "0540", parsed, lips, member_slot=1)
    if face is not None:
        from webtools.core import sifac_native_eye_binding

        blinks, gaze, _ = face
        raw = sifac_native_eye_binding.patch_timeline(raw, "0540", blinks=blinks, gaze=gaze, member_slot=1)
    environment = UnityPy.load(raw)
    objects = {obj.path_id: obj for obj in environment.objects}
    body = None
    for track in parsed["tracks"]:
        name = track["label"]
        if track["kind"] == "group" or name == "CameraMotion/Camera1" or bound and bound["id"] == track["id"]:
            continue
        if (face is not None and track["kind"] in ("eyes", "gaze")
                and track.get("binding") == "/EntryPoint/Live/Members/Member1"):
            continue
        obj = objects[int(track["id"].rsplit(":", 1)[1])]
        tree = obj.read_typetree(check_read=True)
        if name in ("MemberMotion/Member1", "MemberScale/Member1"):
            clip, = tree["m_Clips"]
            require(clip["m_Start"] == clip["m_ClipIn"] == 0 and clip["m_TimeScale"] == 1,
                    "The donor member clip has an incompatible source span.")
            clip["m_Duration"] = duration
            if name == "MemberMotion/Member1":
                playable = objects[clip["m_Asset"]["m_PathID"]].read_typetree(check_read=True)
                body = playable["m_Clip"]
        elif name.startswith(("CameraMotion/", "StageEffect/", "MemberEffect/", "PropEffect/", "Member1/")):
            require("m_Muted" in tree, f"The donor track {name} cannot be muted.")
            tree["m_Muted"] = True
        else:
            raise ValueError(f"Unexpected donor track {name}.")
        obj.save_typetree(tree)
    require(body == {"m_FileID": 2, "m_PathID": BODY_OBJECT}, "The timeline does not bind the selected Android body clip.")
    remove_donor_post_tracks(objects)
    remove_donor_stage_tracks(objects)
    remove_donor_overlay_track(objects)
    return environment.file.save(packer="lz4")


def _source_lip_cues(lyrics_path, *, performer_id, audio_lead, duration, plan_path=None):
    lyrics_raw = lyrics_path.read_bytes()
    plan_raw = native._read(plan_path, ".json", 8 << 20) if plan_path is not None else None
    plan = json.loads(plan_raw) if plan_raw is not None else None
    lane_options = {"lyrics_lane": plan["lyricsLane"]} if isinstance(plan, dict) and "lyricsLane" in plan else {}
    cues = sifac_native_lips.lyrics(lyrics_raw, performer_id=performer_id, audio_lead=audio_lead,
                                   duration=duration, **lane_options)
    if plan_raw is None:
        return cues, None
    cues = sifac_native_lips.apply_calibrated_plan(cues, plan, lyrics_raw=lyrics_raw,
                                                  performer_id=performer_id, audio_lead=audio_lead,
                                                  duration=duration, **lane_options)
    receipt = {"planSha256": hashlib.sha256(plan_raw).hexdigest(),
               "profileSha256": plan["calibration"]["sha256"],
               "referenceSongs": plan["calibration"]["songs"],
               "adjustedCues": sum(cue["weight"] != 1.0 for cue in cues),
               "easedCues": sum("easeIn" in cue or "easeOut" in cue for cue in cues)}
    if plan["schema"] == "sifac-lip-plan/3":
        receipt["repeatJoins"] = sum("easeInStart" in cue for cue in cues)
    return cues, receipt


def _ready_body(raw, duration):
    asset, = UnityPy.load(native.timeline_bytes(raw)).assets
    require(int(asset.target_platform) == 13 and asset.name.casefold() == BODY_CAB.casefold(),
            "The body is not the selected Android donor bundle.")
    clip = asset.objects[BODY_OBJECT]
    require(clip.type.name == "AnimationClip", "The donor body animation does not retain its native object ID.")
    muscle = clip.read_typetree(check_read=True)["m_MuscleClip"]
    dense = muscle["m_Clip"]["data"]["m_DenseClip"]
    require(dense["m_SampleRate"] == 60 and dense["m_CurveCount"] > 0
            and muscle["m_StartTime"] == 0 and muscle["m_StopTime"] >= duration,
            "The body animation does not cover the registered soundtrack at the source rate.")
    return raw


def _add_motion_and_stage(root, live_id, body, stage, stage_stock):
    part = scene_identity(stage)
    baseline = scene_identity(stage_stock)
    require(part[:3] == baseline[:3] and part[3] <= baseline[3] and part[4] <= baseline[4],
            "The imported stage does not preserve the native Scene identity and dependencies.")
    with native.pack_publication(root) as publish, manage._write_master(root, "gl", catalogs=True) as db:
        song = manage._load_song(db, live_id)
        asset_id = song["asset_id"]
        asset = db.execute("SELECT timeline FROM m_live_3d_asset WHERE id=?", (asset_id,)).fetchone()
        original = db.execute("SELECT * FROM m_live_stage WHERE id=?", (PICKER_STAGE,)).fetchone()
        require(original["scene_name"] == part[0], "The selected base is a different native stage.")
        body_key = native.unique_key(db, manage._asset_schemas("gl"))
        stage_key = "mvstage_" + hashlib.sha256(stage).hexdigest()[:16]
        body_pack = publish(native.encrypt_bytes(body))
        stage_pack = publish(native.encrypt_bytes(stage))
        manage._insert(db, "m_live_stage", original, id=STAGE_ID, stage_model_asset_path=stage_key)
        db.execute("UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=?", (STAGE_ID, asset_id))
        nico = db.execute(
            "SELECT * FROM m_live_member_mapping WHERE mapping_id=? AND member_master_id=? AND is_center=1",
            (NICO_LIVE, NICO_MEMBER),
        ).fetchone()
        require(nico is not None, "The original 0540 Nico solo mapping is missing.")
        suit = _pick_3d_suit(db.cursor(), NICO_MEMBER)
        require(suit is not None, "No native 3D Nico costume is installed.")
        manage._insert(db, "m_live_member_mapping", nico, mapping_id=live_id, suit_master_id=suit)
        profile = db.execute(
            "SELECT member_group,member_unit,original_deck_name,copyright,source,jacket_asset_path,background_asset_path "
            "FROM m_live WHERE live_id=? AND live_member_mapping_id=?", (NICO_LIVE, NICO_LIVE),
        ).fetchone()
        require(profile is not None, "The original SIFAS song profile for Nico is missing.")
        db.execute(
            "UPDATE m_live SET live_member_mapping_id=?,member_group=?,member_unit=?,original_deck_name=?,"
            "copyright=?,source=?,jacket_asset_path=?,background_asset_path=? WHERE live_id=?",
            (live_id, *profile, live_id),
        )
        live_package = f"live:{asset_id}"
        stock_stage_package = f"live:{PICKER_STAGE}"
        for schema in manage._asset_schemas("gl"):
            row = db.execute(f"SELECT * FROM {schema}.stage WHERE asset_path=?",
                             (original["stage_model_asset_path"],)).fetchone()
            android = manage._platform(schema) == "android"
            changed = dict(pack_name=stage_pack[0], size=stage_pack[1], head=0, key1=0, key2=0) if android else {}
            manage._insert(db, f"{schema}.stage", row, asset_path=stage_key, **changed)
            db.execute(f"INSERT INTO {schema}.stage_dependency (asset_path,dependency) "
                       f"SELECT ?,dependency FROM {schema}.stage_dependency WHERE asset_path=?",
                       (stage_key, row["asset_path"]))
            if android:
                stock_body = db.execute(f"SELECT * FROM {schema}.live_timeline WHERE asset_path=?",
                                        (BODY_KEY,)).fetchone()
                require(stock_body["pack_name"] == "3j6x7y", "The installed Android body donor differs.")
                manage._insert(db, f"{schema}.live_timeline", stock_body, asset_path=body_key,
                               pack_name=body_pack[0], size=body_pack[1], head=0, key1=0, key2=0)
                update = db.execute(f"UPDATE {schema}.live_timeline_dependency SET dependency=? "
                                    "WHERE asset_path=? AND dependency=?", (body_key, asset["timeline"], BODY_KEY))
                require(update.rowcount == 1, "The copied song did not retain its one donor body reference.")
                body_category = manage._category(db, schema, live_package, stock_body["pack_name"])
                require(body_category is not None, "The native body donor is missing from the copied live package.")
                stage_category = manage._category(db, schema, stock_stage_package, row["pack_name"], 0)
                extras = [(*body_pack, body_category), (*stage_pack, stage_category)]
                manage._rebuild_package(db, schema, live_package, live_package,
                                        {stock_body["pack_name"], row["pack_name"]}, extras)
                manage._rebuild_package(db, schema, stock_stage_package, f"live:{STAGE_ID}",
                                        {row["pack_name"]}, [(*stage_pack, stage_category)])
                manage._sync_pack_rows(db, "gl", {stage_pack[0], body_pack[0]}, schemas=(schema,))
            else:
                manage._rebuild_package(db, schema, stock_stage_package, f"live:{STAGE_ID}", set(), [])
        return {"assetId": asset_id, "pickerStageId": PICKER_STAGE, "sceneStageId": STAGE_ID, "scene": part[0],
                "memberId": NICO_MEMBER, "suitId": suit, "timelineKey": asset["timeline"],
                "bodyPack": body_pack[0], "stagePack": stage_pack[0], "stageModelKey": stage_key}


def _verify_preflight(root, gl, live_id, receipt):
    selected = mv_studio_game.resolve(root, region="gl", platform="android", live_id=live_id,
                                      asset_id=receipt["assetId"], picker_stage_id=PICKER_STAGE,
                                      deck={"deckType": 1}, catalog_path=gl)
    performers = [(row["memberId"], row["costumeId"]) for row in selected["performers"]]
    require(performers == [(NICO_MEMBER, receipt["suitId"])] and not selected["missing"],
            "The native Original deck does not resolve the registered Nico costume.")
    plan = mv_native_cache._catalogue_packs(root, live_id, receipt["assetId"], PICKER_STAGE,
                                           gl / "masterdata.db", gl / "asset_a_en.db", deck_type=1)
    require({receipt["bodyPack"], receipt["stagePack"], selected["timeline"]["pack_name"],
             selected["audio"]["acb"]["pack_name"], selected["audio"]["awb"]["pack_name"]} <= plan.keys(),
            "Native startup must request the registered timeline, body, stage, and soundtrack.")
    return {"deckType": 1, "packCount": len(plan), "nativeDifficultyId": manage._difficulty_id(live_id)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "output", "timeline", "stock-timeline", "body", "stage", "stock-stage", "audio"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--lyrics", type=Path)
    parser.add_argument("--score", type=Path)
    parser.add_argument("--lip-plan", type=Path, help="Calibrated cue weights exported by the Noesis lip tool.")
    parser.add_argument("--stage-motion", type=Path)
    parser.add_argument("--standalone-transform-animator", type=Path,
                        help="Bind the stage transforms through native Timeline instead of the editor bridge.")
    parser.add_argument("--standalone-material-targets", type=Path,
                        help="Bind material curves using the separately split standalone stage.")
    parser.add_argument("--standalone-laser-skin-template", type=Path,
                        help="Also bind the source laser skins using the stock Android member model.")
    parser.add_argument("--bscam", type=Path)
    parser.add_argument("--character-timeline", type=Path)
    parser.add_argument("--common-face-pac", type=Path)
    parser.add_argument("--character-face-pac", type=Path)
    args = parser.parse_args()
    source, output = args.source.resolve(strict=True), args.output.resolve()
    require(not output.exists() and not output.is_relative_to(source), "Choose a fresh output outside source data.")
    require(args.standalone_material_targets is None or args.standalone_transform_animator is not None,
            "Standalone material targets need the standalone stage Animator.")
    require(args.standalone_laser_skin_template is None or args.standalone_material_targets is not None,
            "Standalone lasers need the separately prepared material stage.")
    duration = 110.7
    require((args.lyrics is None) == (args.score is None), "Choose both the SIFAC lyrics and its original song score.")
    require(args.lip_plan is None or args.lyrics is not None, "A calibrated lip plan needs its original lyrics and score.")
    face_sources = (args.character_timeline, args.common_face_pac, args.character_face_pac)
    with_face = any(face_sources)
    require(not with_face or all(face_sources) and args.score is not None,
            "Choose the facial timeline, common and Nico archives, and the original song score together.")
    lips = None
    lip_calibration = None
    face = None
    if args.lyrics is not None:
        audio_lead, _ = sifac_stage_program.score_clock(args.score)
        lips, lip_calibration = _source_lip_cues(args.lyrics, performer_id=NICO_MEMBER, audio_lead=audio_lead,
                                                duration=duration, plan_path=args.lip_plan)
        if with_face:
            face = _face_source(args, audio_lead, duration)
    timeline = args.timeline.read_bytes()
    if args.bscam is not None:
        timeline = _source_camera(timeline, args.bscam.read_bytes())
    timeline = _ready_timeline(timeline, duration, lips, face=face)
    body = _ready_body(args.body.read_bytes(), duration)
    stage = args.stage.read_bytes()
    stage_document = (json.loads(native._read(args.stage_motion, ".json", MOTION_BYTES * 8))
                      if args.stage_motion is not None else None)
    standalone_transforms = None
    if args.standalone_transform_animator is None:
        refuse_stored_takes(stage_document)  # The document would become an MVSTG06 editor packet below.
    else:
        from stage_timeline_transforms import install

        require(stage_document is not None, "Standalone transforms need the typed source stage motion document.")
        material_targets = (json.loads(native._read(args.standalone_material_targets, ".json", 256 << 10))
                            if args.standalone_material_targets is not None else None)
        laser_skin_template = (args.standalone_laser_skin_template.read_bytes()
                               if args.standalone_laser_skin_template is not None else None)
        stage, timeline, standalone_transforms = install(
            stage, timeline, args.standalone_transform_animator.read_bytes(), stage_document,
            material_targets=material_targets, laser_skin_template=laser_skin_template)
    source_catalogs = copied_catalogs(source / "assets/db/gl")
    original_hashes = {path.name: digest(path) for path in source_catalogs}
    with TemporaryDirectory(prefix="sifac-0540-register-", dir=output.parent) as temporary:
        root = Path(temporary) / "fixture"
        root.mkdir(mode=0o700)
        gl = root / "assets/db/gl"
        gl.mkdir(parents=True)
        for path in source_catalogs:
            shutil.copyfile(path, gl / path.name)
        require({path.name: digest(gl / path.name) for path in source_catalogs} == original_hashes,
                "The source catalogs changed while copying them.")
        stages = root / "assets/stages"
        stages.mkdir()
        shutil.copyfile(source / "assets/stages/12035301.json", stages / "12035301.json")

        def sound(sheet):
            return tuple((args.audio / (sheet + suffix)).read_bytes() for suffix in (".acb", ".awb"))

        with database_maintenance.guard(root):
            registered = manage.register_mv_song(
                root, region="gl", live_id=None, template_live_id=BASE_LIVE, template_asset_id=BASE_ASSET,
                title="Mahotsukai Hajimemashita! (SIFAC 0540)", timelines={"android": timeline},
                originals={"android": args.stock_timeline.read_bytes()},
                audio={"music": sound("music_90540"), "preview": sound("music_90540_SABI")},
            )
            live_id = registered["liveId"]
            receipt = _add_motion_and_stage(root, live_id, body, stage,
                                            args.stock_stage.read_bytes())
        require({path.name: digest(path) for path in source_catalogs} == original_hashes,
                "An installed source catalog changed during fixture preparation.")
        if standalone_transforms is not None:
            receipt["nativeStageTimeline"] = standalone_transforms
        elif stage_document is not None:
            packet = encode_motion(stage_document, receipt["assetId"], receipt["scene"], receipt["stageModelKey"])
            directory = root / "native-stage-motion"
            directory.mkdir(mode=0o700)
            target = directory / f"{receipt['assetId']}.bin"
            target.write_bytes(packet)
            receipt["stageMotion"] = {"file": target.relative_to(root).as_posix(), "sha256": digest(target),
                                      "transforms": len(stage_document["curves"]),
                                      "materials": len(stage_document.get("materialCurves", ()))}
        receipt.update(liveId=live_id, durationSeconds=duration, musicId=90540, sourcePhonemes=len(lips or ()),
                       packs={path.name: digest(path) for path in (root / "static").iterdir()},
                       sourceCatalogSha256=original_hashes,
                       preflight=_verify_preflight(root, gl, live_id, receipt))
        if face is not None:
            receipt["sourceEyes"] = face[2]
        if lip_calibration is not None:
            receipt["lipCalibration"] = lip_calibration
        (root / "registration.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        root.rename(output)
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
