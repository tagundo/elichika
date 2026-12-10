"""Restore 0540's source gaze directions in both Android MV profiles."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from build_sifac_0540_native_ambient import (
    ANDROID_CATALOGS, REPO, RevisionSource, _managed_bundle, _managed_row, _replace_pack, _write_revision,
)
from build_sifac_0540_shared_lighting import STOCK_MODEL_PACK
from live_install_core import encrypt_bytes
from prepare_sifac_0540_body_audio import check
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows


SOURCE = RevisionSource(
    "d9afb622bb00b32f9a08ea392a68830a2e99134a8e326fd22f5864e5081c458f",
    {
        "editor": ("93c2aa59e9129b046d7c36903283af75caf20f5669237d35f8c07ab23741ffff", 19, 12),
        "standalone": ("eff1b9ffd80e1d22622eacfbe2a5b685fd6ea6ca12a0289cfa2ee890fe372e28", 17, 12),
    },
    STOCK_MODEL_PACK, (0, 0), False,
)
TIMELINES = {
    "editor": ("6842da74", "mvstudio_eb54d05cd537f1c3_3dae4670ddd3",
               "c4ccfaf72e0bb76a32bdf995d628154a6e01a791e333659e9db471b328bbcadf"),
    "standalone": ("2bbd7694", "mvstudio_e97c38f32a80394b_f46db1967a9b",
                   "1fa008b580f47ad18df95abd322741fd754fefa6cc3295ce612c5d318329e91e"),
}
CHARACTER_TIMELINE = "6d21a189537c88e68a252b9216eac58b0eb76a05477372473ff30dc58fbef250"
GAZE_TRACK = ("cab-2b0f3449d98ea2679bdee5e841dc2315", -45452633569410540)


def source_gaze(raw, duration):
    from webtools.core.sifac_native_eye_binding import gaze_cues
    from webtools.core.sifac_native_face import read_performer_timeline

    check(sha256(raw).hexdigest() == CHARACTER_TIMELINE and duration == 110.7,
          "Choose the verified 0540 character timeline and playback duration.")
    timeline = read_performer_timeline(raw, performer_id=9)
    cues, coverage = gaze_cues(timeline, audio_lead=2400, duration=duration)
    check(coverage["sourceCommands"] == coverage["boundCommands"] == len(cues) == 19
          and sum(cue["target"] == 21 for cue in cues) == 12,
          "The source 0540 camera and fixed gaze directions must be represented in the native timeline.")
    return cues, coverage


def patch_timeline(raw, cues, expected_sha):
    import UnityPy

    from member_prop_relighting import _fingerprints

    check(sha256(raw).hexdigest() == expected_sha, "Choose the pinned native 0540 timeline bundle.")
    environment = UnityPy.load(raw)
    track, = (obj for obj in environment.objects
              if (obj.assets_file.name.casefold(), obj.path_id) == GAZE_TRACK)
    tree = track.read_typetree(check_read=True)
    clips = tree["m_Clips"]
    check(tree["m_Name"] == "Gaze" and not tree["m_Muted"] and len(clips) == 34,
          "The 0540 member gaze lane differs from its installed native timeline.")
    fingerprints, streams = _fingerprints(environment)
    expected = {cue["start"]: cue for cue in cues}
    spares = []
    changes = []
    altered = []
    objects = track.assets_file.objects
    seen = set()

    def update(playable, value, start, duration, cue):
        previous = value["target"] if duration else None
        if previous != cue["target"]:
            value.update(target=cue["target"], weightForDirection=1.)
            playable.save_typetree(value)
            altered.append(playable)
            changes.append({"start": start, "stop": cue["stop"], "previousTarget": previous, "target": cue["target"]})

    for clip in clips:
        link = clip["m_Asset"]
        path = link["m_PathID"]
        check(link["m_FileID"] == 0 and path not in seen, "Gaze intervals need separate native clip playables.")
        seen.add(path)
        playable = objects[path]
        value = playable.read_typetree(check_read=True)
        start, duration = clip["m_Start"], clip["m_Duration"]
        check(value["m_Name"] == "MemberGazeClip(Clone)" and not value["splitScreenSetting"]["UseSetting"]
              and value["weightForDirection"] == (1. if duration else 0.),
              "A 0540 gaze interval has different native playback controls.")
        if not duration:
            spares.append((clip, playable, value))
            continue
        cue = expected.pop(start, None)
        check(cue is not None and duration == cue["stop"] - cue["start"],
              "An existing 0540 gaze interval differs from the source timing.")
        update(playable, value, start, duration, cue)

    check(len(expected) == 2 and len(spares) == 17 and len(changes) == 5,
          "The 0540 gaze correction must restore two missing directions and replace five incorrect directions.")
    for (clip, playable, value), cue in zip(spares, expected.values()):
        clip.update(m_Start=cue["start"], m_Duration=cue["stop"] - cue["start"])
        update(playable, value, cue["start"], 0., cue)
    track.save_typetree(tree)
    for obj in [track, *altered]:
        fingerprints[(obj.assets_file.name, obj.path_id)] = sha256(obj.data).digest()
    output = environment.file.save(packer="lz4")
    check(_fingerprints(UnityPy.load(output)) == (fingerprints, streams),
          "The gaze revision altered an unrelated Timeline object or resource stream.")
    return output, {"timelineSha256": sha256(output).hexdigest(), "gazeIntervals": len(cues),
                    "changedDirections": sorted(changes, key=lambda change: change["start"])}


def build(archive, output, character_timeline):
    def rewrite(base, profile, delta, target, manifest):
        cues, coverage = source_gaze(character_timeline, manifest["durationSeconds"])
        catalogs = delta["catalogs"]
        master = catalogs["masterdata.db"]
        live, = _rows(master, "m_live_3d_asset")
        key, old_pack, old_sha = TIMELINES[target]
        row = _managed_row(catalogs[ANDROID_CATALOGS[0]], "live_timeline", key)
        check(live["id"] == 9300001 and live["timeline"] == key and row["pack_name"] == old_pack,
              "The native 0540 timeline no longer matches its catalog.")
        timeline, receipt = patch_timeline(_managed_bundle(base, profile, row), cues, old_sha)
        encrypted = encrypt_bytes(timeline)
        replacement = _new_pack(target, old_pack, encrypted)
        for filename in ANDROID_CATALOGS:
            check(_replace_pack(catalogs[filename], "live_timeline", key, old_pack, replacement,
                                len(encrypted)) == ["live:9300001"], "The 0540 Timeline has an unexpected owner.")

        def revise(song):
            owned = json.loads(song["owned"])
            check(owned["packs"].get(old_pack) == row["size"] and replacement not in owned["packs"]
                  and owned["content"]["android"] == old_sha,
                  "The 0540 registry does not own the pinned native Timeline.")
            del owned["packs"][old_pack]
            owned["packs"][replacement] = len(encrypted)
            owned["content"]["android"] = receipt["timelineSha256"]
            song["owned"] = _json(owned).decode()
            fingerprints = json.loads(song["fingerprints"] or "{}")
            fingerprints.pop("android", None)
            song["fingerprints"] = _json(fingerprints).decode()
            song["revision"] += 1

        _replace_rows(master, "_elichika_mv_studio_song", revise)
        return {f"static/{old_pack}": (f"static/{replacement}", encrypted)}, {**receipt, "sourceGaze": coverage}

    return _write_revision(archive, output, SOURCE, rewrite, {target: {"live_timeline"} for target in SOURCE.catalogs},
                           retain_latest_predecessors=tuple(SOURCE.catalogs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--character-timeline", type=Path, required=True)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    with args.character_timeline.open("rb") as source:
        character_timeline = source.read((2 << 20) + 1)
    print(json.dumps(build(args.archive, args.output, character_timeline), ensure_ascii=False))


if __name__ == "__main__":
    main()
