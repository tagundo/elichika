"""Ledger rows of one SIFAC base port, assembled from what the source readers enumerated and what the steps produced.

Every source record identity the readers list gets one row (sifac_port_ledger states). The rules:

- song PAC entries (sifac_port_source.pac_entries) by kind; the chart variant a base port reads is the _00_ chart;
- the s_music_datas fields the port reads or leaves (clock +0x104, the +0x10C/+0x114 windows);
- every stage BTLB event, by op code and track, with the classification carried from the selected stage's library
  ledger (the stage-swap ledger of that stage: same engine op semantics, same GMK descriptors) and, for op 299 gimmick
  commands, checked against the cues the compose actually compiled for THIS song;
- the stage PAC rows of the stage library ledger (GMK, EFX, BMA, LSB, LGT, MAD, texture, layer): carried with the
  ledger's sha256, except the layers this pipeline replaces (R9 -> pack-time carrier, R17 -> the song's own Timeline),
  and without the lane times the ledger's own song measured (SONG_LANE_CLAUSE);
- the donor tracks of the template Timeline: every leaf track is either muted (strip) or a known realized track (keep).
Nothing here is per song: a song differs only by its inputs.
"""

from collections import Counter
import json
import re

from sifac_port_ledger import donor, row

STAGE_GROUP_OP = 299
SCORE_CHART = "_00_"
MUSIC_FIELDS = ("+0x14", "+0x104", "+0x10C", "+0x114")  # the s_music_datas fields a base port reads or classifies


class RowsError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise RowsError(message)


def entry_rows(song, entries, *, used):
    """One row per song PAC entry. used: {entry name: (handler, note)} for the entries the steps consumed."""
    from sifac_port_source import classify_entry

    rows = []
    for path in entries:
        name = path.rsplit("/", 1)[-1]
        kind = classify_entry(path)
        record = f"song:{song}/pac/{path}"
        if name in used:
            handler, note = used[name]
            rows.append(row(record, kind, "converted", handler=handler, target=note))
        elif kind == "score.chart" and SCORE_CHART not in name:
            rows.append(row(record, kind, "dropped", reason="Another chart variant (difficulty). The MV clock, tempo "
                            "and stage cue times come from the _00_ chart only (prepare_sifac_song_audio, "
                            "compose_generic_stage)."))
        elif kind == "score.lyrics" and not name.endswith("_ch1.scd"):
            rows.append(row(record, kind, "unread", reason="Per-channel lyric score; the lip cues are read from the "
                            "lyrics BTLB (sifac_native_lips) and no reader consumes this channel."))
        elif kind == "score.lyrics":
            rows.append(row(record, kind, "unread", reason="Lyric score channel 1; the lip cues are read from the "
                            "lyrics BTLB (sifac_native_lips) and no reader consumes the SCD form."))
        elif kind == "score.scene":
            rows.append(row(record, kind, "dropped", reason="Scene score: tempo and note records only, no stage "
                            "opcode (st011 stage ledger d4c12b36 scd/score_scene); the face channel duplicates the "
                            "chara BTLB op10, which is deferred with the face (G9)."))
        elif kind == "timeline.chara":
            rows.append(row(record, kind, "deferred", adapter="sifac_port_face (P7 face step, profile base)",
                            reason="No face cue from this chara BTLB (the face profile binds none, or the record is "
                                   "not the song's own scene_chara_<id>_00): P7 F0 zeroes every template Eye clip and "
                                   "every spare mouth clip on the Member lanes (the client plays MemberEyeTrack and "
                                   "MemberLipSyncTrack clips even when muted), so no donor expression plays; the "
                                   "donor Gaze and Cheek tracks stay muted."))
        elif kind == "camera.bscam":
            rows.append(row(record, kind, "dropped", reason="Another camera variant: retail play loads camera id 0 "
                            "(_00_main) only; the camera index the eboot reads is zeroed by the constructor 0x94b00 "
                            "and never written, so this variant is reached by no retail path."))
        elif kind == "camera.bmarc":
            rows.append(row(record, kind, "unread", reason="The camera is read from the BSCAM of the same take; the "
                            "BMARC camera rig form is not decoded."))
        elif kind == "timeline.camera":
            rows.append(row(record, kind, "unread", reason="noesis btl_parse identifies no chara or stage timeline "
                            "kind in this BTLB (scene default timeline), so no reader decodes it."))
        else:
            rows.append(row(record, kind, "unread", reason="No base-tier reader consumes this entry."))
    return rows


def music_rows(song, music, preview=None):
    """The s_music_datas field rows. preview: the P6 receipt; with a chorus sheet (port_song PREVIEW_RULE) the
    +0x114 window start cut it, ledgered approximated (gap G7: the field's consumer is not traced)."""
    unit = music.get("unit")
    rows = [row(f"song:{song}/music/+0x14", "music.unit", "converted",
                handler="sifac_port_profile (checks the cast's unit / group / solo / other case)",
                target={"unit": unit}) if unit is not None else
            row(f"song:{song}/music/+0x14", "music.unit", "unread",
                reason="The P0 receipt predates the unit field; the profile rule ran without the source check."),
            row(f"song:{song}/music/+0x104", "music.clock", "converted", handler="sifac_anim_retarget --start",
                target={"sourceFrameAtAudioZero": music["sourceFrameAtAudioZero"]}),
            row(f"song:{song}/music/+0x10C", "music.window", "unread",
                reason=f"Two int32 values {music['fieldsAt0x10C']} (fade-like); their consumer is not traced."),
            row(f"song:{song}/music/+0x114", "music.preview", "approximated",
                handler="prepare_sifac_song_audio --preview-start (port_song PREVIEW_RULE)",
                target={"sheet": preview["preview"], "startSeconds": preview["previewStartSeconds"],
                        "startSample": preview["previewStartSample"], "samples": preview["previewSamples"]},
                reason=f"The chorus sheet starts at the source preview window candidate "
                       f"{music['previewWindowCandidateUs']} us (start, end); the window's consumer is not traced "
                       "(gap G7), and its length is the stock _SABI template's, not the window's.")
            if preview and preview.get("preview") else
            row(f"song:{song}/music/+0x114", "music.preview", "input-missing",
                reason=f"Preview window candidate {music['previewWindowCandidateUs']} us is unconfirmed (gap G7); "
                       "no preview start is invented, the song uses its full cue for preview.")]
    return rows


def _carried(stage_ledger):
    """{(opcode, track tuple, group or None): [status, reason]} from a stage library ledger, uniform per key."""
    rules = {}
    for record in stage_ledger["records"]:
        if not record["key"].startswith("btlb/"):
            continue
        key = (record["opcode"], tuple(record["track"]),
               (record.get("decoded") or {}).get("gimmickGroup") if record["opcode"] == STAGE_GROUP_OP else None)
        reason = record.get("reason") or ""
        rules.setdefault(key, set()).add((record["status"], reason if record["opcode"] != STAGE_GROUP_OP else ""))
    return rules


def _group_members(stage_ledger):
    members = {}
    for record in stage_ledger["records"]:
        decoded = record.get("decoded") or {}
        if record["key"].startswith("btlb/") and record.get("opcode") == STAGE_GROUP_OP and record.get("members"):
            members[decoded["gimmickGroup"]] = [{k: m[k] for k in ("gmk", "id", "name", "kind")}
                                                for m in record["members"]]
    return members


def _gmk_state(stage_ledger):
    return {record["key"].split(":", 1)[1]: (record["status"], record.get("reason") or "")
            for record in stage_ledger["records"] if record["key"].startswith("gmk/")}


ORDINARY_TRACK = (3, 1)
SUCCESS_TRACK = (3, 2)
SUCCESS_ENDING_ROWS = (
    "success ending rows (2026-12-12, sifac_stage_program.ENDING_RULE, prepare_stage engine_rules): the compose cue "
    "rows say the ending ('success') and its switch frame S. A (3, 1) op299 event at or after S does not run (the "
    "latch is set from S on); a (3, 2) op299 event runs from S on and is judged like an ordinary one (its GMK members "
    "by their compiled cues); a (3, 2) event before S, or every one when no event lies at or after F69 (no S), never "
    "runs. Compiled cues are matched by (cue id, source frame) when the rows carry the source frame (the BTL fire "
    "clock moves a cue off the nominal frame time), else by (cue id, nominal start)")


def event_tracks(tracks):
    """Map each BTLB event offset to its (track_type, track_index)."""
    track_of = {}
    for track in tracks:
        for cell in track["cells"]:
            for offset in (cell.get("start_event_offset"), cell.get("end_event_offset"), cell.get("event_offset")):
                if offset is not None:
                    track_of[offset] = (track["track_type"], track["track_index"])
    return track_of


def stage_event_identity(song, event, track):
    """The ledger identity of one stage BTLB event; the byte offset keeps two events of one (track, frame, op) apart."""
    where = f"t{track[0]}.{track[1]}" if track else "untracked"
    return f"song:{song}/stage-btlb/{where}/f{event['start_frame']}/op{event['type']}@{event['offset']:#x}"


def stage_event_identities(song, events, tracks):
    track_of = event_tracks(tracks)
    return [stage_event_identity(song, event, track_of.get(event["offset"])) for event in events]


def stage_event_rows(song, events, tracks, *, stage_ledger, stage_ledger_sha256, cues, audio_lead_ms):
    """One row per stage BTLB event (op, track, frame), plus one per (ordinary op 299 event, GMK member)."""
    rules = _carried(stage_ledger)
    members = _group_members(stage_ledger)
    gmk = _gmk_state(stage_ledger)
    descriptor_groups = sorted(members)
    framed = any("sourceFrame" in cue for cue in cues)  # SUCCESS_ENDING_ROWS: match by source frame
    compiled = Counter((cue["cue.id"], cue["sourceFrame"] if framed else round(cue["start"], 3)) for cue in cues)
    ending, switch = next(((cue["ending"], cue.get("endingSwitchFrame")) for cue in cues if "ending" in cue),
                          (None, None))
    track_of = event_tracks(tracks)
    by_track = {}
    for event in events:
        by_track.setdefault(track_of.get(event["offset"]), []).append(event)
    rows = []
    for event in events:
        track = track_of.get(event["offset"])
        op = event["type"]
        start = round((audio_lead_ms + event["start_frame"] * 1000 / 60) / 1000, 3)
        record = stage_event_identity(song, event, track)
        base = {"opcode": op, "track": list(track) if track else None, "frame": event["start_frame"],
                "offset": event["offset"], "durationFrames": event["duration_frames"],
                "payloadHex": event["payload_hex"], "startSeconds": start}
        if op != STAGE_GROUP_OP:
            carried = rules.get((op, track, None))
            if not carried or len(carried) != 1:
                rows.append(row(record, f"stage.op{op}", "unread", target=base,
                                reason=f"op {op} on track {track} has no uniform classification in the stage ledger "
                                       f"{stage_ledger_sha256[:8]}."))
                continue
            (status, reason), = carried
            state = {"dropped": "dropped", "missing": "deferred", "realized": "converted"}.get(status, "unread")
            extra = {"adapter": f"stage ledger {stage_ledger_sha256[:8]} op{op}: untraced visual effect"} \
                if state == "deferred" else {}
            rows.append(row(record, f"stage.op{op}", state, target=base,
                            reason=f"Carried from the stage ledger {stage_ledger_sha256[:8]}: {reason}", **extra))
            continue
        group = int.from_bytes(bytes.fromhex(event["payload_hex"])[:4], "little")
        base["gimmickGroup"] = group
        after = switch is not None and event["start_frame"] >= switch
        if ending == "success" and track == ORDINARY_TRACK and after:
            rows.append(row(record, "stage.op299", "dropped", target={**base, "switchFrame": switch},
                            reason=f"Success ending (SUCCESS_ENDING_ROWS): a (3, 1) event at or after the switch "
                                   f"frame {switch} does not run; the success branch (3, 2) plays from there."))
            continue
        if ending == "success" and track == SUCCESS_TRACK and not after:
            rows.append(row(record, "stage.op299", "dropped", target={**base, "switchFrame": switch},
                            reason="Success ending (SUCCESS_ENDING_ROWS): a (3, 2) event runs only once the latch is "
                                   "set, " + (f"from the switch frame {switch}; this one lies before it."
                                              if switch is not None else
                                              "and with no event at or after the appeal note frame it never is.")))
            continue
        if track != ORDINARY_TRACK and not (ending == "success" and track == SUCCESS_TRACK):
            twins = [other for other in by_track.get(ORDINARY_TRACK, ())
                     if (other["start_frame"], other["duration_frames"], other["payload_hex"])
                     == (event["start_frame"], event["duration_frames"], event["payload_hex"])]
            if twins:
                rows.append(row(record, "stage.op299", "dropped", target=base,
                                reason="Byte-identical (frame, duration, payload) twin of the ordinary (3,1) event, "
                                       "which carries the activation (st011 DECISIONS 6: the 3:2 track is selected "
                                       "by a gameplay-latched flag; the MV compiles from 3:1)."))
                continue
            rows.append(row(record, "stage.op299", "deferred", target={**base, "members": members.get(group, [])},
                            adapter="SIFAC gameplay-latched stage track selector (eboot 0xbc196/0xbc19d/0xbc1a4)",
                            reason="This event exists only on the alternative track, with no byte-identical (3,1) "
                                   "twin. compile_cues replays the ordinary (3,1) track only (ModTools "
                                   "sifac_stage_program.compile_cues); the gameplay condition that selects the "
                                   "alternative is not modelled (st011 DECISIONS 6 caveat), so its group is not "
                                   "commanded in the MV."))
            continue
        if group not in members:
            rows.append(row(record, "stage.op299", "dropped", target=base,
                            reason=f"No stage GMK descriptor listens to group {group} (descriptor groups "
                                   f"{descriptor_groups}, stage ledger {stage_ledger_sha256[:8]}): no target."))
            continue
        rows.append(row(record, "stage.op299", "converted", target=base, handler="compose_generic_stage cue_table",
                        reason=None))
        for member in members[group]:
            sub = f"{record}/gmk{member['gmk']}:{member['name']}"
            state_in_library, library_reason = gmk.get(f"{member['gmk']:02d}:{member['name']}", ("unknown", ""))
            hit = compiled.get((member["id"], event["start_frame"] if framed else start), 0)
            target = {**base, "gmk": member}
            if member["kind"] == 4:
                rows.append(row(sub, "stage.gmk.kind4", "deferred", target=target,
                                adapter="EFX kind4 3D adapter (W3, later tier)",
                                reason=f"Kind-4 EFX cue; compiled as an event ({hit}) but no visual is built. "
                                       f"Library: {library_reason[:160]}"))
            elif hit:
                rows.append(row(sub, "stage.gmk.kind1", "converted", target=target,
                                handler="compose_generic_stage (BMA take on ElichikaStageRig)"))
            else:
                rows.append(row(sub, "stage.gmk.kind1", "unread", target=target,
                                reason=f"No compiled cue for GMK {member['name']} at {start} s although its group is "
                                       "commanded."))
    return rows


REPLACED_LAYERS = {
    "layer/R9-performer-carrier": ("converted", "build_mv_song_pack --stage-pac --shared-directional",
                                   "The performer carrier ElichikaPerformerLighting is embedded once at pack time "
                                   "from the stage PAC's own LGT (read_member_light_profile), instead of the Daring "
                                   "R9 layer copy."),
    "layer/R17-timeline-edit": ("converted", "prepare_sifac_solo_timeline + sifac_port_timeline._detach_member_scale",
                                "This song's own Timeline: source camera, lips and duration, MemberScale detached; "
                                "the body travel is on Reference/Move (no division)."),
}


# A stage library ledger is generated from one song (its "song"). Its btlb/ and scd/ records are that song's and are
# skipped below; a few stage-level reasons also quote that song's measured lane times, e.g. the st011 R18c ledger
# (song 0510): efx/ef_018 "; lanes 7.50-24.40 and 59.05-74.084 (3:1 only)" and efx/ef_019 "; lane 74.05 to the song
# end (window 117.217)". Those clauses are left out of every song's rows (the status is stage-level and stays); the
# song's own stage commands are its stage event rows.
SONG_LANE_CLAUSE = re.compile(r"; lanes? \d.*?(?=\.(?:\s|\Z))")


def stage_level_reason(reason, ledger_song):
    """A stage ledger reason without the lane times its source song measured (SONG_LANE_CLAUSE), saying so."""
    stripped = SONG_LANE_CLAUSE.sub("", reason)
    if stripped == reason:
        return reason
    return (f"{stripped} [The lane times of the stage ledger's source song {ledger_song} are left out; this song's "
            "stage commands are its stage event rows.]")


def stage_library_rows(stage, stage_ledger, stage_ledger_sha256, *, skipped_layers=()):
    rows = []
    for record in stage_ledger["records"]:
        key = record["key"]
        if key.startswith(("btlb/", "scd/")):
            continue
        identity = f"stage:{stage}/{key}"
        if key in REPLACED_LAYERS:
            state, handler, reason = REPLACED_LAYERS[key]
            rows.append(row(identity, "stage.layer", state, handler=handler, target={"note": reason}))
            continue
        status = record["status"]
        reason = stage_level_reason(record.get("reason") or "", stage_ledger.get("song"))
        provenance = f"stage ledger {stage_ledger_sha256[:8]}"
        kind = "stage." + key.split("/", 1)[0]
        if status == "realized":
            rows.append(row(identity, kind, "converted", handler=provenance, target={"note": reason[:300]} if reason
                            else None))
        elif status == "realized-partly":
            rows.append(row(identity, kind, "approximated", handler=provenance, reason=reason or "partly realized"))
        elif status == "missing":
            rows.append(row(identity, kind, "deferred", adapter=f"{provenance}: {key}", reason=reason or "missing"))
        else:
            rows.append(row(identity, kind, "dropped", reason=f"{provenance}: {reason}"))
    return rows


KEEP = {
    "AnimationTrack:/CameraMotion/": "Source BSCAM camera (P4).",
    "MemberLipSyncTrack:/Member": "Source lyric lip cues (P5; P7 sifac_port_lips calibration).",
    "MemberEyeTrack:/Member": "Source blinks, timer blinks and op 10 eye expressions (P7 sifac_port_face).",
    "MemberGazeTrack:/Member": "Source gaze (P7 sifac_port_face).",
    "AnimationTrack:/MemberMotion/": "Retargeted source body motion (P3).",
    "AnimationTrack:/StageEffect/Expert/Control/": "The song's stage clip on ElichikaStageRig (compose install).",
    "LiveMemberAmbientTrack:/MemberEffect/": "Performer ambient from the stage PAC LGT (pack-time shared-directional).",
}


# The client plays these track classes even when the track is muted (device finding 2026-12): a muted one of them
# is stripped only when it has no clip with a length (P7 F0, sifac_port_face.zero_lanes).
MUTE_IGNORED = ("MemberEyeTrack", "MemberLipSyncTrack")


def donor_rows(tracks, detached=(), projected=()):
    """tracks: [(path, class name, muted, clips with a length)] leaf tracks of the final Timeline. detached: the category children P7
    detached (sifac_port_effects.DETACH_RULE); they and the tracks under them are stripped whatever their mute."""
    donors = []
    for path, kind, muted, clips in tracks:
        if kind == "GroupTrack":
            continue
        if path in projected:
            donors.append(donor(path, "strip", f"Disconnected by cast projection ({kind}, {clips} clips)."))
            continue
        cut = next((item for item in detached if path == item or path.startswith(item + "/")), None)
        if cut is not None:
            donors.append(donor(path, "strip", f"detached from its quality category group ({kind}, {clips} clips; "
                                               f"sifac_port_effects.DETACH_RULE)"))
            continue
        if muted and kind in MUTE_IGNORED and clips:
            donors.append(donor(path, "undecided", f"muted {kind} with {clips} clips that still play: the client "
                                                   "ignores mute on this class (P7 F0 should have zeroed them)"))
            continue
        if muted or clips == 0:
            note = (f"; the client ignores mute on {kind}, so P7 F0 made every clip zero-length"
                    if kind in MUTE_IGNORED else "")
            donors.append(donor(path, "strip", f"muted template track ({kind}, {clips} clips with a length){note}"))
            continue
        reason = next((text for prefix, text in KEEP.items()
                       if f"{kind}:{path}".startswith(prefix)), None)
        donors.append(donor(path, "keep" if reason else "undecided", reason or ""))
    return donors


def timeline_tracks(raw):
    """Leaf and group tracks of a Timeline bundle: [(path, class, muted, count of clips with a length)]."""
    import UnityPy
    import nodescale_safe

    env = UnityPy.load(raw)
    objects = {}
    for asset in env.assets:
        objects.update(asset.objects)
    names, trees = nodescale_safe._class_names(objects)
    tracks, _ = nodescale_safe._tracks(names, trees)

    def path(pid):
        parts, parent = [trees[pid]["m_Name"]], trees[pid]["m_Parent"]["m_PathID"]
        while parent in tracks:
            parts.insert(0, tracks[parent]["m_Name"])
            parent = tracks[parent]["m_Parent"]["m_PathID"]
        return "/" + "/".join(parts)

    return sorted((path(pid), names.get(pid), int(track.get("m_Muted") or 0),
                   sum(1 for clip in track.get("m_Clips") or () if clip.get("m_Duration", 0) > 0))
                  for pid, track in tracks.items())


def describe(rows):
    return json.dumps(Counter(entry["state"] for entry in rows), sort_keys=True)
