"""Group (more than one slot) SIFAC base port onto a SIFAS stock 3D Timeline with the same member count (PLAN P7, G2).

prepare_group_timeline() is the N-slot form of prepare_sifac_solo_timeline (sifac_0540_fixture._source_camera,
_source_lip_cues, _ready_timeline), with no per-template constant: every donor track is found by its class and path.
  - camera: the source BSCAM (start = s_music_datas +0x104) replaces the one CameraMotion track bound to MainCamera
    (mv_studio_sifac_camera.bind_native_track); a LiveCameraOffsetTrack on the same MainCamera is muted (the BSCAM is an
    absolute camera; noesis sifac_port_timeline._camera does the same);
  - lips: slot k gets the source lyric lane of its SIFAC chara (sifac_native_lips.lyrics, score lead from the SCD,
    uncalibrated cue weights 1.0 like the solo route without --lip-plan) on its MemberLipSyncTrack;
  - body: MemberMotion/MemberK keeps its one clip (start 0, clip-in 0, time scale 1), now as long as the soundtrack;
    its playable must already point at template body k's clip (P2 clipPathId and CAB): the retargeted body replaces
    that bundle at registration, so the Timeline itself is not re-pointed;
  - the stage slot: the one AnimationTrack under /StageEffect/Expert/Control/ that binds an Animator by path and holds
    one local AnimationClip (stage_clip_slot); compose installs the song's stage clip there (write_timeline), so its
    clip start is normalised to 0 here (12085 starts 1 frame late) and it stays muted until the install unmutes it; a
    template without exactly one such slot is refused first with NoStageSlotError;
  - every other leaf track is a donor effect of another song and is muted; the direct children of every Post group are
    also disconnected, because LiveQualityOperator unmutes them at High and Max (patch_sifac_0540_post.py:71);
  - LiveMemberScalingTrack: detached afterwards (noesis sifac_port_timeline._detach_member_scale, node-scaling rule).
Nothing is taken from footage; the receipt lists every muted and disconnected donor track.
"""

from hashlib import sha256
import math
import re

import UnityPy

SCHEMA = "sifac-port-group-timeline/1"
STAGE_CONTROL = "/StageEffect/Expert/Control/"
MEMBER_MOTION = re.compile(r"/MemberMotion/Member([1-9][0-9]*)")
MEMBER_SCALE = re.compile(r"/MemberScale/Member([1-9][0-9]*)")
MEMBER_BINDING = re.compile(r"/EntryPoint/Live/Members/Member([1-9][0-9]*)")
MAIN_CAMERA = "/Cameras/MainCamera"
# Pack-time performer lighting (build_mv_song_pack --shared-directional -> sifac_member_lighting) rebinds these.
PACK_TIME = {"LiveMemberAmbientTrack"}


class GroupTimelineError(ValueError):
    pass


class NoStageSlotError(GroupTimelineError):
    """The template has no single stage animation slot under STAGE_CONTROL, so compose has no place for the song's
    stage clip: such a template cannot carry a group port (refused before any edit)."""


def check(condition, message):
    if not condition:
        raise GroupTimelineError(message)


def _graph(raw):
    import nodescale_safe

    env = UnityPy.load(raw)
    objects = {}
    for asset in env.assets:
        objects.update(asset.objects)
    names, trees = nodescale_safe._class_names(objects)
    tracks, reachable = nodescale_safe._tracks(names, trees)

    def path(pid):
        parts, parent = [trees[pid]["m_Name"]], trees[pid]["m_Parent"]["m_PathID"]
        while parent in tracks:
            parts.insert(0, tracks[parent]["m_Name"])
            parent = tracks[parent]["m_Parent"]["m_PathID"]
        return "/" + "/".join(parts)

    return env, objects, names, trees, tracks, reachable, {pid: path(pid) for pid in tracks}


def _binding_rows(names, trees):
    infos = [pid for pid, kind in names.items() if kind == "TimelineAssetBindingInfo"]
    check(len(infos) == 1, f"The Timeline has {len(infos)} TimelineAssetBindingInfo objects, not one.")
    return infos[0], trees[infos[0]]["bindingInfos"]


def stage_clip_slot(raw):
    """(asset file name, track path id, binding-info path id, track path) of the Timeline's stage animation slot."""
    env, objects, names, trees, tracks, reachable, paths = _graph(raw)
    asset, = env.assets
    if "TimelineAssetBindingInfo" not in names.values():  # nothing can bind a stage Animator: no slot
        raise NoStageSlotError("The Timeline has no TimelineAssetBindingInfo, so no stage animation slot under "
                               f"{STAGE_CONTROL}; exactly one is required.")
    binding_id, rows = _binding_rows(names, trees)
    found = []
    for pid, track in tracks.items():
        if names.get(pid) != "AnimationTrack" or not paths[pid].startswith(STAGE_CONTROL) or track["m_Children"]:
            continue
        bound = [row for row in rows if row["playableAssetPath"] == paths[pid]]
        if (len(track["m_Clips"]) != 1 or len(bound) != 1 or bound[0]["bindReferenceType"] != 0
                or not bound[0]["bindObjectTypeName"].startswith("UnityEngine.Animator, ")):
            continue
        clip = track["m_Clips"][0]
        playable = objects.get(clip["m_Asset"]["m_PathID"]) if clip["m_Asset"]["m_FileID"] == 0 else None
        if playable is None:
            continue
        target = playable.read_typetree()["m_Clip"]
        local = objects.get(target["m_PathID"]) if target["m_FileID"] == 0 else None
        if local is None or local.type.name != "AnimationClip":
            continue
        found.append((pid, paths[pid]))
    if len(found) != 1:
        raise NoStageSlotError(f"The Timeline has {len(found)} stage animation slots under {STAGE_CONTROL} "
                               f"({sorted(path for _, path in found)}); exactly one is required.")
    (pid, path), = found
    return {"cab": asset.name, "track": pid, "bindings": binding_id, "trackPath": path}


def _body_ready(raw, clip_path_id, duration):
    """The retargeted body bundle holds clip `clip_path_id` at 60 Hz covering the soundtrack (sifac_0540_fixture._ready_body
    without the 0540 CAB pin)."""
    asset, = UnityPy.load(raw).assets
    clip = asset.objects.get(clip_path_id)
    check(int(asset.target_platform) == 13 and clip is not None and clip.type.name == "AnimationClip",
          "The body is not an Android bundle holding the template clip.")
    muscle = clip.read_typetree(check_read=True)["m_MuscleClip"]
    dense = muscle["m_Clip"]["data"]["m_DenseClip"]
    check(dense["m_SampleRate"] == 60 and dense["m_CurveCount"] > 0 and muscle["m_StartTime"] == 0
          and muscle["m_StopTime"] >= duration, "The body animation does not cover the soundtrack at the source rate.")
    return asset.name


def prepare_group_timeline(template, bodies, *, bscam, lyrics, score, source_start, duration, slots, lip_profile=None):
    """template: plaintext stock Timeline bytes. bodies: [(body bundle bytes, clip path id)] in slot order.
    slots: [(native slot k, SIFAC chara id)]. lip_profile: the sifac-lip-context/1 profile (sifac_port_lips: every
    slot's lips calibrated, receipt["lipRecord"] the sifac-port-lips/1 record), or None for the uncalibrated cues.
    Returns (Timeline bytes, receipt)."""
    check(len(bodies) == len(slots) >= 2, "A group port needs one body per slot and at least two slots.")
    check(math.isfinite(duration) and 0 < duration <= 3600 and source_start >= 0, "Choose the source clock.")
    stage_clip_slot(template)  # NoStageSlotError before any edit: compose needs the template's own stage slot
    from sifac_0540_fixture import _source_lip_cues
    from webtools.core import mv_studio_sifac_camera, sifac_native_lips, sifac_stage_program, sifac_stage_source
    from webtools.core.mv_studio_timeline import export_timeline, parse_timeline
    from sifac_port_timeline import _detach_member_scale
    name = "SIFAC group"
    raw = template
    receipt = {"schema": SCHEMA, "templateSha256": sha256(template).hexdigest(), "sourceStartFrame": source_start,
               "durationSeconds": duration}
    # Camera.
    _, bmarc, _, _ = sifac_stage_source.decoder_modules()
    tracks = parse_timeline(raw, name)["tracks"]
    bound = [track for track in tracks if track["kind"] == "camera"
             and (track.get("binding") or "").endswith(MAIN_CAMERA)]
    main = [track for track in bound if track["label"].startswith("CameraMotion/")]
    check(len(main) == 1, f"The template has {len(main)} CameraMotion tracks on MainCamera, not one.")
    offsets = [track for track in bound if track is not main[0]]
    check(all(track["label"].startswith("CameraOffset/") and track["binding"] == main[0]["binding"]
              for track in offsets), "The template has another camera track on MainCamera.")
    source = mv_studio_sifac_camera.build_track(
        bscam, parse_bscam=bmarc.parse_bscam, track_id="source-camera", name="SIFAC BSCAM", timeline_start=0,
        source_axes="right-handed-y-up-reflect-z", source_forward="negative-z", meters_per_unit=1.,
        source_fov="vertical-degrees", source_start_frame=source_start, playback_duration=duration)
    camera = mv_studio_sifac_camera.bind_native_track(bscam, main, source)
    raw = export_timeline(raw, name, [camera if track["id"] == camera["id"] else track for track in tracks])
    receipt["camera"] = {"track": main[0]["label"], "shots": len(camera["events"]),
                         "mutedOffsets": [track["label"] for track in offsets]}
    # Lips, one source lane per slot.
    lead, _ = sifac_stage_program.score_clock(score)
    receipt["scoreLeadMs"] = lead
    lip_ids, lips, records = set(), [], []
    lyrics_raw = lyrics.read_bytes()
    for slot, chara in slots:
        if lip_profile is None:
            cues, calibration = _source_lip_cues(lyrics, performer_id=chara, audio_lead=lead, duration=duration)
        else:
            import sifac_port_lips

            cues, calibration = sifac_port_lips.slot_cues(lyrics_raw, chara=chara, audio_lead=lead, duration=duration,
                                                          profile=lip_profile)
        check(cues, f"Source chara {chara} has no lip cues on this soundtrack clock.")
        try:
            raw2, track = sifac_native_lips.export_native_track(raw, name, parse_timeline(raw, name), cues,
                                                                member_slot=slot)
        except ValueError as error:
            if lip_profile is None or "fallback" in calibration:
                raise
            cues, calibration = sifac_port_lips.fallback(lyrics_raw, chara=chara, audio_lead=lead, duration=duration,
                                                         error=error)  # sifac_port_lips.FALLBACK_RULE
            raw2, track = sifac_native_lips.export_native_track(raw, name, parse_timeline(raw, name), cues,
                                                                member_slot=slot)
        raw = raw2
        lip_ids.add(track["id"].rsplit(":", 1)[1])
        if lip_profile is not None:
            records.append(sifac_port_lips.record(slot, chara, cues, calibration))
            calibration = {key: calibration.get(key) for key in ("pool", "standInPool", "changed", "crossfades",
                                                                 "fallback") if key in calibration}
        lips.append({"slot": slot, "chara": chara, "phonemeCues": len(cues), "track": track["label"],
                     "calibration": calibration})
    receipt["lips"] = lips
    if lip_profile is not None:
        receipt["lipRecord"] = sifac_port_lips.document(records, lyrics_sha256=sha256(lyrics_raw).hexdigest(),
                                                        audio_lead=lead, duration=duration, profile=lip_profile)
    # Donor tracks.
    slot_info = stage_clip_slot(raw)
    env, objects, names, trees, tracks, reachable, paths = _graph(raw)
    asset, = env.assets
    externals = [external.path.rsplit("/", 1)[-1].casefold() for external in asset.externals]
    camera_id = int(camera["id"].rsplit(":", 1)[1])
    offset_ids = {int(track["id"].rsplit(":", 1)[1]) for track in offsets}
    _, rows = _binding_rows(names, trees)
    binding_of = {row["playableAssetPath"]: row["bindObjectPath"] for row in rows}
    edited, muted, disconnected, kept, bodies_bound = {}, [], [], [], {}
    for pid, track in sorted(tracks.items(), key=lambda item: paths[item[0]]):
        kind, path = names.get(pid), paths[pid]
        if kind == "GroupTrack" or pid not in reachable:
            continue
        if pid == camera_id or str(pid) in lip_ids:
            kept.append(path)
            continue
        motion = MEMBER_MOTION.fullmatch(path)
        if motion is not None:
            slot = int(motion[1])
            check(1 <= slot <= len(bodies), f"{path} has no source slot.")
            clip, = track["m_Clips"]
            check(clip["m_Start"] == clip["m_ClipIn"] == 0 and clip["m_TimeScale"] == 1,
                  f"The donor clip of {path} has an incompatible source span.")
            playable = trees.get(clip["m_Asset"]["m_PathID"]) or objects[clip["m_Asset"]["m_PathID"]].read_typetree()
            body_raw, clip_id = bodies[slot - 1]
            cab = _body_ready(body_raw, clip_id, duration).casefold()
            pointer = playable["m_Clip"]
            check(pointer["m_PathID"] == clip_id and 1 <= pointer["m_FileID"] <= len(externals)
                  and externals[pointer["m_FileID"] - 1] == cab,
                  f"{path} does not play template body {slot} ({cab}:{clip_id}).")
            edited[pid] = {**track, "m_Clips": [{**clip, "m_Duration": duration}]}
            bodies_bound[slot] = {"cab": cab, "clipPathId": clip_id}
            kept.append(path)
            continue
        if MEMBER_SCALE.fullmatch(path) is not None:
            if track["m_Clips"]:
                clip, = track["m_Clips"]
                edited[pid] = {**track, "m_Clips": [{**clip, "m_Duration": duration}]}
            continue  # detached below (node-scaling rule)
        if pid == slot_info["track"]:
            clip, = track["m_Clips"]
            edited[pid] = {**track, "m_Muted": 1, "m_Clips": [{**clip, "m_Start": 0.}]}
            kept.append(path)
            receipt["stageSlot"] = {**slot_info, "donorClipStart": clip["m_Start"], "donorBinding": binding_of.get(path)}
            continue
        check("m_Muted" in track, f"The donor track {path} cannot be muted.")
        if not track["m_Muted"]:
            edited[pid] = {**track, "m_Muted": 1}
        muted.append({"track": path, "class": kind, "clips": len(track["m_Clips"]),
                      "pack": kind in PACK_TIME, "offset": pid in offset_ids})
    check(sorted(bodies_bound) == list(range(1, len(bodies) + 1)), "Not every slot has a MemberMotion track.")
    for pid, track in tracks.items():
        if names.get(pid) == "GroupTrack" and paths[pid].endswith("/Post") and track["m_Children"] and pid in reachable:
            disconnected += [paths[child["m_PathID"]] for child in track["m_Children"]]
            edited[pid] = {**edited.get(pid, track), "m_Children": []}
    for pid, tree in edited.items():
        objects[pid].save_typetree(tree)
    raw = env.file.save(packer="lz4")
    raw, member_scale = _detach_member_scale(raw)
    receipt.update(bodies=bodies_bound, kept=kept, muted=muted, disconnectedPost=sorted(disconnected),
                   memberScale=member_scale, sha256=sha256(raw).hexdigest())
    # Read back: the kept tracks are live, every other reachable leaf is muted, the Post groups are empty.
    _, _, names2, trees2, tracks2, reachable2, paths2 = _graph(raw)
    live = sorted(paths2[pid] for pid, track in tracks2.items() if names2.get(pid) != "GroupTrack"
                  and pid in reachable2 and not track.get("m_Muted") and track["m_Clips"])
    expected = sorted(set(kept) - {receipt["stageSlot"]["trackPath"]})
    check(live == expected, f"Live tracks after the group port {live} differ from the kept tracks {expected}.")
    check(all(not tracks2[pid]["m_Children"] for pid in tracks2 if names2.get(pid) == "GroupTrack"
              and paths2[pid].endswith("/Post") and pid in reachable2), "A Post group still has children.")
    receipt["liveTracks"] = live
    return raw, receipt
