"""Apply the compared-song lip calibration to the installed 0540 Android editor pack."""

import argparse
import gc
from hashlib import sha256
import json
from pathlib import Path
from struct import pack, unpack
import sys

from build_mv_song_pack import REPO
from build_sifac_0540_native_ambient import (
    ANDROID_CATALOGS, RevisionSource, _managed_bundle, _managed_row, _replace_pack, _write_revision,
)
from build_sifac_0540_overlay_fix import _fingerprints
from live_install_core import encrypt_bytes
from mv_studio_native_assets import _read
from prepare_sifac_0540_body_audio import check
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows


SOURCE = RevisionSource(
    "0b109171efc07168eec9e51a2329c55aa9cf1749e3cd636a63cec2d6b10f0c8f",
    {
        "editor": ("ddce1b212efd3118d5e20c45e4f640561495523f15d9ea14ed3454be04180eda", 13, 12),
        "standalone": ("155de2961a720c0c6ce1d0e2058aded10ad4bd541690f9516d3721ac2ed5934d", 14, 12),
    },
    "mvstudio_e98d505cd5754a96_dd98cc8f99a1", (0, 0), False,
)
REPEAT_SOURCE = RevisionSource(
    "3eaf8d25269028815817405e4decae1262341dded06269c48a8c8378b4fe764a",
    {
        "editor": ("b2f0d14c74cf19ad9b42b09b5ab60fd0ba606e341d35f4faf2329739b596beab", 14, 12),
        "standalone": ("155de2961a720c0c6ce1d0e2058aded10ad4bd541690f9516d3721ac2ed5934d", 14, 12),
    },
    "mvstudio_e98d505cd5754a96_dd98cc8f99a1", (0, 0), False,
)
TIMELINE_KEY = "6842da74"
TIMELINE_PACK = "mvstudio_8fee4b22b0480e62_972af07558e2"
PREVIOUS_TIMELINE_SHA256 = "0691dcdf39069093e14e75794e527d8d981432461c3cec2b63ae75bd256dc2f7"
REPEAT_TIMELINE_PACK = "mvstudio_f3b942c9b9b1d3da_de9ee79066ee"
REPEAT_TIMELINE_SHA256 = "68590bfcda1c2cc84df79b89ca982bcc65a2d51639a258054dac634aaf1ed1bb"
LYRICS_SHA256 = "a30baac897e1a5f5340a3fa846e9683baf5df6a228b8a27ce8a32f80e07c743d"
MEMBER_BINDING = "/EntryPoint/Live/Members/Member1"


def _native_snapshot(raw, scoped):
    import UnityPy

    source = UnityPy.load(raw)
    objects, streams = _fingerprints(source)
    trees = {}
    for obj in source.objects:
        identity = f"{obj.assets_file.name.casefold()}:{obj.path_id}"
        if identity in scoped:
            trees[identity] = obj.read_typetree(check_read=True)
    check(trees.keys() == scoped, "The 0540 native mouth objects no longer match the editor Timeline.")
    return objects, streams, trees


def _verify_native_graph(raw, output, mouth_id, weights, eases):
    from webtools.core.mv_studio_timeline import _set_lip_ease_curves

    scoped = {mouth_id, *weights}
    original, streams, before = _native_snapshot(raw, scoped)
    gc.collect()
    revised, final_streams, after = _native_snapshot(output, scoped)
    check(revised.keys() == original.keys() and streams == final_streams,
          "The 0540 lip adjustment changed the Timeline objects or streams.")
    for identity, weight in weights.items():
        before[identity]["weight"] = weight
    for index, values in eases.items():
        clip = before[mouth_id]["m_Clips"][index]
        clip.update(m_EaseInDuration=values["easeIn"], m_EaseOutDuration=values["easeOut"],
                    m_BlendInDuration=-1., m_BlendOutDuration=-1.)
        _set_lip_ease_curves(clip)
    check(before == after, "The 0540 lip adjustment changed an unrequested field within a native mouth object.")
    altered = {f"{cab.casefold()}:{path_id}" for (cab, path_id), digest in original.items()
               if revised[cab, path_id] != digest}
    permitted = scoped if eases else weights.keys()
    check(weights.keys() <= altered <= permitted,
          "The 0540 lip adjustment changed objects outside its selected native mouth slots.")
    return len(original) - len(altered)


def patch_timeline(raw, lyrics, plan_raw, duration):
    from webtools.core import mv_studio_timeline, sifac_native_lips

    check(sha256(raw).hexdigest() == PREVIOUS_TIMELINE_SHA256 and sha256(lyrics).hexdigest() == LYRICS_SHA256,
          "Choose the verified 0540 editor Timeline and original SIFAC lyrics.")
    plan = json.loads(plan_raw)
    clock = {"performer_id": 9, "audio_lead": 2400, "duration": duration}
    source_cues = sifac_native_lips.lyrics(lyrics, **clock)
    cues = sifac_native_lips.apply_calibrated_plan(source_cues, plan, lyrics_raw=lyrics, **clock)
    before = mv_studio_timeline.parse_timeline(raw, "0540")
    mouth, = (track for track in before["tracks"] if track["kind"] == "mouth" and track.get("binding") == MEMBER_BINDING)
    active = [(index, event) for index, event in enumerate(mouth["events"]) if event["duration"] > 0.]
    check(not mouth["muted"] and len(active) == len(cues) == 208,
          "The 0540 native member mouth lane does not match the source cue count.")

    changes = {}
    weights = {}
    eases = {}
    for (slot, event), cue in zip(active, cues):
        values = event["values"]
        check((event["start"], event["duration"], values["index"], values["weight"]) ==
              (cue["start"], cue["duration"], cue["index"], 1.) and
              values["playableClass"] == "MemberLipSyncClip" and "weight" in event["editableValues"],
              "An imported 0540 lip cue no longer matches its original native slot.")
        weight, = unpack("<f", pack("<f", cue["weight"]))
        updated = {**values, "weight": weight}
        if weight != values["weight"]:
            check(values["asset"] not in weights, "The 0540 lip plan needs independent native weight playables.")
            weights[values["asset"]] = weight
        if "easeIn" in cue:
            eases[slot] = {"easeIn": cue["easeIn"], "easeOut": cue["easeOut"], "blendIn": -1., "blendOut": -1.}
            updated.update(eases[slot])
        if updated != values or slot in eases:
            changes[event["id"]] = {**event, "values": updated}
    updated_mouth = {**mouth, "events": [changes.get(event["id"], event) for event in mouth["events"]]}
    tracks = [updated_mouth if track is mouth else track for track in before["tracks"]]
    serialized = mv_studio_timeline.prepare_tracks(raw, "0540", tracks, before["tracks"], legacy_camera=False)
    slots = [(mouth["id"], index) for index in eases]
    output = mv_studio_timeline._rewrite_timeline(raw, before, {**before, "tracks": serialized}, lip_curve_slots=slots)
    check(mv_studio_timeline.parse_timeline(output, "0540") == {**before, "tracks": tracks},
          "The 0540 Timeline readback differs from the intended lip adjustment.")
    unchanged_tracks = len(tracks) - 1
    mouth_id = mouth["id"]
    changed_count = len(changes)
    del before, tracks, mouth, active, updated_mouth, changes
    unchanged_objects = _verify_native_graph(raw, output, mouth_id, weights, eases)
    return output, {"planSha256": sha256(plan_raw).hexdigest(), "calibration": plan["calibration"],
                    "timelineSha256": sha256(output).hexdigest(), "sourceCues": len(cues),
                    "adjustedCues": changed_count, "strengthAdjustedCues": len(weights), "envelopedCues": len(eases),
                    "unchangedTracks": unchanged_tracks, "unchangedTimelineObjects": unchanged_objects}


def patch_repeat_timeline(raw, lyrics, plan_raw, duration):
    from webtools.core import mv_studio_timeline, sifac_native_lips

    check(sha256(raw).hexdigest() == REPEAT_TIMELINE_SHA256 and sha256(lyrics).hexdigest() == LYRICS_SHA256,
          "Choose the verified 0540 lip-sync pack and original lyrics for a repeat-edge revision.")
    plan = json.loads(plan_raw)
    check(plan.get("schema") == "sifac-lip-plan/3", "A repeat-edge revision needs a version 3 lip-sync plan.")
    clock = {"performer_id": 9, "audio_lead": 2400, "duration": duration}
    source = sifac_native_lips.lyrics(lyrics, **clock)
    cues = sifac_native_lips.apply_calibrated_plan(source, plan, lyrics_raw=lyrics, **clock)
    parsed = mv_studio_timeline.parse_timeline(raw, "0540")
    mouth, = (track for track in parsed["tracks"] if track["kind"] == "mouth" and track.get("binding") == MEMBER_BINDING)
    active = [(index, event) for index, event in enumerate(mouth["events"]) if event["duration"] > 0.]
    check(not mouth["muted"] and len(active) == len(cues) == 208,
          "The 0540 native mouth track no longer matches the calibrated lip cues.")
    curve_slots = []
    for (slot, event), cue in zip(active, cues):
        values = event["values"]
        weight, = unpack("<f", pack("<f", cue["weight"]))
        check((event["start"], event["duration"], values["index"], values["weight"], values["easeIn"], values["easeOut"]) ==
              (cue["start"], cue["duration"], cue["index"], weight, cue["easeIn"], cue["easeOut"]),
              "A repeat-edge revision must preserve the installed mouth weights, times, poses and fade lengths.")
        if "easeInStart" in cue or "easeOutEnd" in cue:
            curve_slots.append((mouth["id"], slot, cue.get("easeInStart", 0.), cue.get("easeOutEnd", 0.)))
    check(bool(curve_slots), "The repeat plan contains no changed 0540 mouth edges.")
    output = mv_studio_timeline._rewrite_timeline(raw, parsed, parsed, lip_curve_slots=curve_slots)
    check(mv_studio_timeline.parse_timeline(output, "0540") == parsed,
          "A repeat-edge revision changed an unrelated Timeline property.")
    mouth_id = mouth["id"]
    untouched_tracks = len(parsed["tracks"]) - 1
    del parsed, mouth, active
    original, streams, before = _native_snapshot(raw, {mouth_id})
    gc.collect()
    revised, final_streams, after = _native_snapshot(output, {mouth_id})
    for _, slot, incoming, outgoing in curve_slots:
        mv_studio_timeline._set_lip_ease_curves(before[mouth_id]["m_Clips"][slot], incoming_start=incoming, outgoing_end=outgoing)
    altered = {f"{cab.casefold()}:{path_id}" for (cab, path_id), digest in original.items()
               if revised.get((cab, path_id)) != digest}
    check(before == after and original.keys() == revised.keys() and streams == final_streams and altered == {mouth_id},
          "A repeat-edge revision changed serialized data outside the selected mouth curve edges.")
    return output, {"planSha256": sha256(plan_raw).hexdigest(), "timelineSha256": sha256(output).hexdigest(),
                    "sourceCues": len(cues), "repeatJoins": plan["repeatJoins"], "changedCurveClips": len(curve_slots),
                    "unchangedTracks": untouched_tracks, "unchangedTimelineObjects": len(original) - len(altered)}


def _rewrite(base, profile, delta, target, manifest, lyrics, plan, repeat_joins):
    if target != "editor":
        return {}, {}
    catalogs = delta["catalogs"]
    master = catalogs["masterdata.db"]
    live, = _rows(master, "m_live_3d_asset")
    row = _managed_row(catalogs[ANDROID_CATALOGS[0]], "live_timeline", TIMELINE_KEY)
    old_pack = REPEAT_TIMELINE_PACK if repeat_joins else TIMELINE_PACK
    old_sha = REPEAT_TIMELINE_SHA256 if repeat_joins else PREVIOUS_TIMELINE_SHA256
    check(live["id"] == 9300001 and live["timeline"] == TIMELINE_KEY and row["pack_name"] == old_pack,
          "The verified 0540 editor Timeline no longer matches its catalog.")
    patch = patch_repeat_timeline if repeat_joins else patch_timeline
    raw, receipt = patch(_managed_bundle(base, profile, row), lyrics, plan, manifest["durationSeconds"])
    if receipt["timelineSha256"] == old_sha:
        return {}, receipt
    encrypted = encrypt_bytes(raw)
    replacement = _new_pack(target, old_pack, encrypted)
    for filename in ANDROID_CATALOGS:
        check(_replace_pack(catalogs[filename], "live_timeline", TIMELINE_KEY, old_pack, replacement,
                            len(encrypted)) == ["live:9300001"], "The 0540 editor Timeline has an unexpected owner.")

    def revise(song):
        owned = json.loads(song["owned"])
        check(owned["packs"].get(old_pack) == row["size"] and replacement not in owned["packs"]
              and owned["content"]["android"] == old_sha,
              "The 0540 registry does not own the verified editor Timeline.")
        del owned["packs"][old_pack]
        owned["packs"][replacement] = len(encrypted)
        owned["content"]["android"] = receipt["timelineSha256"]
        song["owned"] = _json(owned).decode()
        fingerprints = json.loads(song["fingerprints"] or "{}")
        fingerprints.pop("android", None)
        song["fingerprints"] = _json(fingerprints).decode()
        song["revision"] += 1

    _replace_rows(master, "_elichika_mv_studio_song", revise)
    return {f"static/{old_pack}": (f"static/{replacement}", encrypted)}, receipt


def build(archive, output, lyrics, plan, *, repeat_joins=False):
    def rewrite(base, profile, delta, target, manifest):
        return _rewrite(base, profile, delta, target, manifest, lyrics, plan, repeat_joins)

    return _write_revision(archive, output, REPEAT_SOURCE if repeat_joins else SOURCE,
                           rewrite, {"editor": {"live_timeline"}, "standalone": set()},
                           retain_latest_predecessors=("editor",))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--lyrics", required=True, type=Path)
    parser.add_argument("--lip-calibration-plan", required=True, type=Path)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--repeat-joins", action="store_true", help="Revise the verified 0540 lip-sync pack's measured repeat edges.")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    result = build(args.archive, args.output, _read(args.lyrics, ".btlb", 2 << 20),
                   _read(args.lip_calibration_plan, ".json", 8 << 20), repeat_joins=args.repeat_joins)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
