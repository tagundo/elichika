"""Group template pick (rule A-2, decisions D12 and D13 (나)) for port_song P2, and the template's stage slot for P7.

Nothing here is per song; every value is read from the SIFAC source, the stock catalog or the stock Timeline.

Rule A-2 (SIFAC_전곡_리더점검 §2-A2 and §4-4, R14 §3, research-1211h C4): a group song's template is a stock 3D live with
the song's member count (sifac_port_stock.template_candidates) that
  1. holds exactly one stage animation slot under /StageEffect/Expert/Control/ (sifac_port_group_timeline.
     stage_clip_slot; the stage compose installs the song's stage clip there), once ready_template has run, and
  2. holds, on the lip track of every member slot k (the one MemberLipSyncTrack bound to /EntryPoint/Live/Members/
     Member<k>), at least as many clips as SIFAC slot k has phoneme cues: sifac_native_lips.bind_native_track refuses
     fewer, slot by slot, and the group route gives template slot k the lyric lane of SIFAC slot k (no reordering).
The candidates are tried in sifac_port_stock.template_for's order: the live a device has validated for the member
count (VALIDATED), then the same SIFAS member group, then any group, lowest live id first. The debug live 9999 is never
a candidate (DEBUG_LIVES, D12 (가)). Their Timelines are read one at a time and the search stops at the first one that
meets both conditions; if none does, the refusal names every candidate's shortfall (gap A-2).

The phoneme cues per slot are the P7 cues (sifac_0540_fixture._source_lip_cues: the SIFAC lyric lane of the slot's
chara, the score lead of the song's chart, cut at the soundtrack end); the soundtrack end used here is the source cue's
own length (inventory audio.acb_cue: NumSamples / sampling rate). P7 checks the same counts again on its own clock.

Stage slot of 10015 (D13 (나)): stock 10015 asset 1001503, the 3-member template Susume (0340) played on a device in
R18/R19, has no AnimationTrack under /StageEffect/Expert/Control/ (only the CustomControlTracks fx_stg_so0015_01/02).
Susume R19 carries its stage clip on 10015's own AnimationTrack /StageEffect/Expert/Animation/Animation Track (bound
to an Animator by path, first TimelineClip at 0 s with clip-in 0 and scale 1). ready_template turns exactly that track
into 10015's stage slot: the track moves under /StageEffect/Expert/Control/ (it leaves the Animation GroupTrack's
children, joins the Control GroupTrack's children, its m_Parent and its binding row path follow) and keeps only that
first TimelineClip. Nothing is added or removed and only those four objects change, so the registration's timeline
check (stock objects edited only as MonoBehaviour or AnimationClip, camera copies the only additions) still holds, and
the existing group route (stage_clip_slot, stage_compose_slot.py, write_timeline) uses the slot unchanged. The move is
pinned to the exact stock Timeline bytes (SLOT_SOURCES); other bytes are refused. Every other template is returned
byte for byte.
"""

from hashlib import sha256
import re

SCHEMA = "sifac-port-template-pick/1"
RULE = ("A-2: same member count, exactly one /StageEffect/Expert/Control/ stage animation slot (after ready_template), "
        "lip clips >= phoneme cues on every member slot; order VALIDATED, same SIFAS group, any group, lowest live id; "
        "debug lives excluded (D12); 10015 stage slot from Susume R19's Animation Track (D13 (나))")
MEMBER = re.compile(r"/EntryPoint/Live/Members/Member([1-9][0-9]*)")
CONTROL_GROUP = "/StageEffect/Expert/Control"
# D13 (나): the stock Timeline whose own Animator track becomes its stage slot (the track Susume R19 played its stage
# clip on, device-checked on 10015), pinned by the plaintext stock bytes (GL asset 1001503, pack 7x1o4q).
SLOT_SOURCES = {
    12097: {"assetId": 1209703, "cab": "CAB-2e12f79cc58a045f58c74618694c013b",
            "timelineSha256": "cdf8309d42fad22ed76d638e8b9f33834ceb21fdcd59fb53d57353e9e7c1dd38",
            "track": "/StageEffect/Expert/OverlayEffect/Animation Track"},
    10015: {"assetId": 1001503, "cab": "CAB-74d9fe88e829d28874847c60acf09a88",
            "timelineSha256": "906c2e674562987d699ba66c0b5ee5797a7397e299c4adb8cecf266eb201e781",
            "track": "/StageEffect/Expert/Animation/Animation Track"},
}


class SlotSourceError(ValueError):
    """A pinned slot source Timeline does not have the pinned bytes or structure."""


def _require(condition, message):
    if not condition:
        raise SlotSourceError(message)


def ready_template(raw, live_id):
    """(Timeline bytes, receipt or None): the template with its stage slot ready for the group route.

    Templates outside SLOT_SOURCES come back unchanged (same bytes, receipt None)."""
    source = SLOT_SOURCES.get(live_id)
    if source is None:
        return raw, None
    import sifac_port_group_timeline as group

    stock_sha = sha256(raw).hexdigest()
    _require(stock_sha == source["timelineSha256"],
             f"Template {live_id}: the stock Timeline is {stock_sha}, not the pinned {source['timelineSha256']} whose "
             f"{source['track']} carries the stage slot (D13).")
    env, objects, names, trees, tracks, reachable, paths = group._graph(raw)
    asset, = env.assets
    _require(asset.name.casefold() == source["cab"].casefold(), f"Template {live_id} is not {source['cab']}.")
    by_path = {}
    for pid, path in paths.items():
        by_path.setdefault(path, []).append(pid)
    found = by_path.get(source["track"], [])
    controls = by_path.get(CONTROL_GROUP, [])
    _require(len(found) == 1 and len(controls) == 1, f"Template {live_id} lacks one {source['track']} and one "
                                                     f"{CONTROL_GROUP}.")
    track_id, control_id = found[0], controls[0]
    track, control = tracks[track_id], tracks[control_id]
    parent_id = track["m_Parent"]["m_PathID"]
    _require(names.get(track_id) == "AnimationTrack" and not track["m_Children"] and track_id in reachable
             and names.get(control_id) == "GroupTrack" and names.get(parent_id) == "GroupTrack"
             and track["m_Parent"]["m_FileID"] == 0 and parent_id != control_id,
             f"Template {live_id}: {source['track']} is not a leaf AnimationTrack outside {CONTROL_GROUP}.")
    pointer = {"m_FileID": 0, "m_PathID": track_id}
    parent = tracks[parent_id]
    _require(parent["m_Children"].count(pointer) == 1 and pointer not in control["m_Children"],
             f"Template {live_id}: {source['track']} is not one child of its group.")
    first = track["m_Clips"][0]
    _require(first["m_Start"] == first["m_ClipIn"] == 0 and first["m_TimeScale"] == 1
             and first["m_Asset"]["m_FileID"] == 0, f"Template {live_id}: the first clip of {source['track']} does "
                                                    "not start at 0 with clip-in 0 and scale 1.")
    binding_id, rows = group._binding_rows(names, trees)
    moved = CONTROL_GROUP + "/" + track["m_Name"]
    old_rows = [row for row in rows if row["playableAssetPath"] == source["track"]]
    _require(len(old_rows) == 1 and moved not in by_path
             and not any(row["playableAssetPath"] == moved for row in rows),
             f"Template {live_id}: {source['track']} has no single binding row, or {moved} is taken.")
    edits = {
        parent_id: {**parent, "m_Children": [child for child in parent["m_Children"] if child != pointer]},
        control_id: {**control, "m_Children": [*control["m_Children"], pointer]},
        track_id: {**track, "m_Parent": {"m_FileID": 0, "m_PathID": control_id}, "m_Clips": [first]},
        binding_id: {**trees[binding_id], "bindingInfos": [{**row, "playableAssetPath": moved}
                                                           if row is old_rows[0] else row for row in rows]},
    }
    for pid, tree in edits.items():
        objects[pid].save_typetree(tree)
    result = env.file.save(packer="lz4")
    # Read back: the slot rule finds exactly the moved track, and no other object changed.
    slot = group.stage_clip_slot(result)
    _require(slot["track"] == track_id and slot["trackPath"] == moved and slot["bindings"] == binding_id,
             f"Template {live_id}: the stage slot rule finds {slot}, not the moved {moved}.")
    import UnityPy

    stock_objects = UnityPy.load(raw).assets[0].objects
    written = UnityPy.load(result).assets[0].objects
    changed = sorted(pid for pid in written if pid not in stock_objects
                     or written[pid].get_raw_data() != stock_objects[pid].get_raw_data())
    _require(written.keys() == stock_objects.keys() and changed == sorted(edits),
             f"Template {live_id}: the slot move changed {changed}, not only {sorted(edits)}.")
    return result, {"schema": SCHEMA, "rule": ("D13 (나): Susume R19's Animator track becomes the stage slot"
                                       if live_id == 10015 else "Move the stock overlay track to the stage slot"),
                    "templateLive": live_id, "assetId": source["assetId"], "stockSha256": stock_sha,
                    "sourceTrack": source["track"], "slot": slot, "droppedClips": len(track["m_Clips"]) - 1,
                    "changedObjects": changed, "sha256": sha256(result).hexdigest()}


def lip_capacity(raw, name="template"):
    """{member slot k: clip count of the one MemberLipSyncTrack bound to Member<k>} (0 when not exactly one)."""
    from webtools.core.mv_studio_timeline import parse_timeline

    found = {}
    for track in parse_timeline(raw, name)["tracks"]:
        match = MEMBER.fullmatch(track.get("binding") or "") if track["kind"] == "mouth" else None
        if match is not None:
            found.setdefault(int(match[1]), []).append(len(track["events"]))
    return {slot: counts[0] if len(counts) == 1 else 0 for slot, counts in sorted(found.items())}


def song_cues(lyrics, score, slots, duration):
    """{slot k: phoneme cue count of SIFAC slot k} on the P7 lip route (sifac_0540_fixture._source_lip_cues)."""
    from sifac_0540_fixture import _source_lip_cues
    from webtools.core import sifac_stage_program

    lead, _ = sifac_stage_program.score_clock(score)
    return {slot: len(_source_lip_cues(lyrics, performer_id=chara, audio_lead=lead, duration=duration)[0])
            for slot, chara in slots}


def source_duration(record):
    """The source cue's length in seconds: NumSamples / sampling rate of its one waveform (inventory audio.acb_cue)."""
    waves = ((record.get("audio") or {}).get("acb_cue") or {}).get("waveforms") or []
    if len(waves) != 1 or not waves[0].get("num_samples") or not waves[0].get("sampling_rate"):
        raise ValueError(f"{record.get('id')}: the inventory has no single source waveform length.")
    return waves[0]["num_samples"] / waves[0]["sampling_rate"]


def candidate_order(candidates, members, sifas_group):
    """[(candidate row, order rule)] in sifac_port_stock.template_for's preference order (and its rule names), debug
    lives excluded."""
    from sifac_port_stock import DEBUG_LIVES, VALIDATED

    same = sorted(row for row in candidates if row[1] == members and row[0] not in DEBUG_LIVES)
    order, seen = [], set()
    for rule, rows in (("validated", [row for live in VALIDATED.get(members, ()) for row in same if row[0] == live]),
                       ("same-group-lowest-id", [row for row in same if row[2] == sifas_group]),
                       ("any-group-lowest-id", same)):
        for row in rows:
            if row[0] not in seen:
                seen.add(row[0])
                order.append((row, rule))
    return order


def pick_template(candidates, members, sifas_group, cues, timeline):
    """(template dict as sifac_port_stock.template_for returns it, receipt). cues: {slot k: phoneme cues};
    timeline(row): the plaintext stock Timeline of a candidate row. Raises sifac_port_stock.StockError."""
    import sifac_port_group_timeline as group
    from sifac_port_stock import StockError, template_for

    order = candidate_order(candidates, members, sifas_group)
    if not order:
        template_for(candidates, members, sifas_group)  # the existing G3 refusal (no live with this member count)
        raise StockError(f"No stock 3D live has {members} performers.")
    if sorted(cues) != list(range(1, members + 1)):
        raise StockError(f"The phoneme cue counts {cues} do not name member slots 1..{members}.")
    tried = []
    for row, rule in order:
        live = row[0]
        raw = timeline(row)
        entry = {"liveId": live, "group": row[2], "order": rule, "stockSha256": sha256(raw).hexdigest()}
        try:
            ready, slot_receipt = ready_template(raw, live)
        except SlotSourceError as error:
            tried.append({**entry, "stageSlot": None, "refused": str(error)})
            continue
        try:
            entry["stageSlot"] = group.stage_clip_slot(ready)["trackPath"]
        except group.NoStageSlotError as error:
            entry["stageSlot"], entry["noStageSlot"] = None, str(error)
        if slot_receipt is not None:
            entry["slotSynthesized"] = True
        capacity = lip_capacity(ready, str(live))
        entry["lipClips"] = {str(slot): capacity.get(slot, 0) for slot in sorted(cues)}
        short = {str(slot): {"cues": cues[slot], "clips": capacity.get(slot, 0)} for slot in sorted(cues)
                 if capacity.get(slot, 0) < cues[slot]}
        if short:
            entry["lipShort"] = short
        tried.append(entry)
        if entry["stageSlot"] is not None and not short:
            template = {"liveId": live, "members": row[1], "group": row[2], "assetId": row[3], "timeline": row[4],
                        "rule": f"a2-{rule}"}
            return template, {"schema": SCHEMA, "rule": RULE, "cues": {str(k): v for k, v in sorted(cues.items())},
                              "tried": tried}
    reasons = "; ".join(
        f"{item['liveId']}: " + ", ".join(
            ([] if item.get("stageSlot") else ["no single stage slot"]) +
            [f"slot {slot} has {short['clips']} lip clips for {short['cues']} cues"
             for slot, short in item.get("lipShort", {}).items()] +
            ([item["refused"]] if "refused" in item else []))
        for item in tried)
    raise StockError(f"gap A-2: no stock {members}-member template has exactly one stage slot and enough lip clips "
                     f"on every member slot (cues per slot {dict(sorted(cues.items()))}): {reasons}")
