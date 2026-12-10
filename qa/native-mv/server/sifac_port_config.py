"""Derive one song's port_song config from the source inventory, and stream the song's inputs out of the supplied ZIPs.

Every song-specific value comes from the inventory (songs.json, built from the PS4 live.zip, the research ZIP and
live_datas.bin) or from the source tables; nothing is typed per song:
- song PACs: songs.json folder_files[*].zip_member and sha256 (live.zip, PS4 live/ folder);
- audio: songs.json audio.files, the one AWB whose md5 equals the ACB StreamAwbHash and whose HCA sample count equals the
  ACB NumSamples (research ZIP sifac_input/sound/dlc/MUSIC_<id>.awb). The music.awb-entry route (8 songs) is refused
  here until the intake can cut an AFS2 entry;
- rest pose per slot: research ZIP .../chr/cNN/model/mod_NN_<name>.bmarc, <name> from the song's motion file name;
- file names: the stage BTLB, the lyric BTLB and the _00_main camera as the inventory lists them (exactly one each,
  else refuse: camera selection is gap G15), and the chart SCD score_<id>_00_<lyric token>_ch1.scd (P0 checks it is
  in the song PAC);
- title slug: the romaji title's ASCII words, capitalised and joined;
- SIFAS match: the lowest GL live id of the one SIFAS music the inventory matched (it supplies the audio template sheet
  and the stock jacket); no match means the template live's;
- stage: the stage registry entry the caller names, after the series check (stage_datas +0x28 == s_music_datas +0x10).
Host paths (tools, stock root, Blender, the ZIPs) come from a host file, never from the song.
"""

import json
from pathlib import Path
import re
import zipfile

import sifac_port_source as source

SCHEMA = "sifac-port-config/1"
INTAKE_SCHEMA = "sifac-port-intake/1"
RESEARCH = "research ZIP:"
REST_MODEL = re.compile(r"(?:\A|/)chr/c(\d\d)/model/mod_(\d\d)_([a-z]+)\.bmarc\Z")
STAGE_ID = re.compile(r"\Ast(\d{3})\Z")
HOST_KEYS = ("stock", "blender", "python", "diskFloorBytes", "buildEpoch", "tools", "liveDatas", "stageDatas",
             "songsJson", "liveZip", "researchZip", "dataRoot")


class ConfigError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise ConfigError(message)


def song_record(inventory, song):
    songs = inventory["songs"]
    found = [item for item in songs if item["id"] == song] if isinstance(songs, list) else (
        [songs[song]] if song in songs else [])
    check(len(found) == 1, f"{song}: {len(found)} inventory records")
    return found[0]


def title_slug(romaji, song):
    words = re.findall(r"[A-Za-z0-9]+", romaji or "")
    slug = "".join(word[:1].upper() + word[1:] for word in words)
    return slug or f"Song{song}"


def sifas_match_live(record):
    """The lowest GL live id of the single SIFAS music the inventory matched to this song, or None."""
    matches = (record.get("sifas") or {}).get("matches") or []
    if not matches:
        return None
    check(len(matches) == 1, f"{record['id']}: {len(matches)} SIFAS music matches; the base port needs exactly one")
    lives = [live["live_id"] for live in matches[0].get("lives", ()) if "gl" in live.get("regions", ())]
    return min(lives) if lives else None


def _one_file(items, label):
    files = sorted({item["file"] for item in items})
    check(len(files) == 1, f"{label}: {len(files)} source files {files}; the base port reads exactly one")
    return source.safe_name(files[0].rsplit("/", 1)[-1])


def _main_camera(record):
    cameras = [item for item in record.get("camera", ()) if item["file"].endswith("_00_main.bscam")]
    others = [item["file"] for item in record.get("camera", ()) if item not in cameras]
    check(not others, f"{record['id']}: extra cameras {others} need the camera selection rule (gap G15)")
    return _one_file(cameras, "camera")


def _audio(record):
    files = record.get("audio", {}).get("files") or []
    check(len(files) == 1, f"{record['id']}: {len(files)} audio files; the base port reads exactly one")
    audio = files[0]
    check(audio.get("md5_matches_acb") is True and audio.get("hca_samples_equal_acb") is True,
          f"{record['id']}: the audio file is not the one the ACB names (md5 / sample count)")
    check(str(audio.get("path", "")).startswith(RESEARCH),
          f"{record['id']}: audio route {audio.get('path')!r} (music.awb entry) is not wired in the intake")
    member = audio["path"][len(RESEARCH):]
    name = source.safe_name(member.rsplit("/", 1)[-1])
    check(name == f"{audio['awb']}.awb", f"{record['id']}: audio member {member!r} is not {audio['awb']}.awb")
    return {"member": member, "name": name, "sha256": audio["sha256"]}


def _rest_models(record):
    models = {}
    for member in record["members"]:
        chara, name = member["sifac_chara_id"], member["name_from_motion_file"]
        check(re.fullmatch(r"[a-z]+", name or "") is not None, f"{record['id']}: member name {name!r}")
        models[str(chara)] = f"mod_{chara:02d}_{name}.bmarc"
    return models


def _stage_number(stage_id):
    match = STAGE_ID.match(stage_id)
    check(match is not None, f"stage id {stage_id!r} is not stNNN")
    return int(match.group(1))


def derive(song, *, inventory, host, stages, stage_id, revision=1):
    """The port_song config of one song on one registered stage (inputs.p0 is set by the caller)."""
    missing = [key for key in HOST_KEYS if key not in host]
    check(not missing, f"host file lacks {missing}")
    record = song_record(inventory, song)
    check(stage_id in stages.get("stages", {}), f"stage {stage_id} is not in the stage registry")
    music = source.music_row(Path(host["liveDatas"]).read_bytes(), int(song))
    reasons = source.refusals(song, music, record)
    check(not reasons, f"{song}: refused: {reasons}")
    source.check_series(music, source.stage_series(Path(host["stageDatas"]).read_bytes(), _stage_number(stage_id)))
    ordered = [member["sifac_chara_id"] for member in sorted(record["members"], key=lambda item: item["slot"])]
    check(ordered == music["slots"], f"{song}: the inventory slots {ordered} differ from s_music_datas {music['slots']}")
    audio = _audio(record)
    rest = _rest_models(record)
    token = record["lyric_file_token"]
    check(re.fullmatch(r"[a-z0-9]+", token or "") is not None, f"{song}: lyric token {token!r}")
    return {
        "schema": SCHEMA,
        "song": song,
        "titleSlug": title_slug(record["title"].get("romaji"), song),
        "baseRevision": int(revision),
        "buildEpoch": int(host["buildEpoch"]),
        "sifasMatchLive": sifas_match_live(record),
        "stock": host["stock"],
        "blender": host["blender"],
        "python": host["python"],
        "diskFloorBytes": int(host["diskFloorBytes"]),
        "inputs": {
            "liveDatas": host["liveDatas"],
            "songsJson": host["songsJson"],
            "p0": None,
            "p0Files": [audio["name"], *sorted(set(rest.values()))],
            "awb": audio["name"],
            "restModels": rest,
            "intake": {
                "liveZip": host["liveZip"],
                "researchZip": host["researchZip"],
                "songPacs": {item["zip_member"]: item["sha256"] for item in record["folder_files"].values()},
                "audio": {audio["member"]: audio["sha256"]},
                "restModels": sorted(set(rest.values())),
            },
        },
        "score": f"score_{song}_00_{token}_ch1.scd",
        "lyrics": _one_file(record["timelines"]["lipsync"], "lip-sync timeline"),
        "camera": _main_camera(record),
        "stageBtlb": _one_file(record["timelines"]["stage"], "stage timeline"),
        "stage": stages["stages"][stage_id],
        "tools": host["tools"],
    }


def research_rest_members(names, wanted):
    """Research ZIP members of the wanted rest models: exactly one .../chr/cNN/model/mod_NN_<name>.bmarc each."""
    found = {}
    for name in names:
        match = REST_MODEL.search(name)
        if match and match.group(1) == match.group(2):
            leaf = name.rsplit("/", 1)[-1]
            if leaf in wanted:
                check(leaf not in found, f"two research ZIP members for {leaf}: {found.get(leaf)!r}, {name!r}")
                found[leaf] = name
    lost = sorted(set(wanted) - set(found))
    check(not lost, f"the research ZIP has no rest model {lost}")
    return [found[leaf] for leaf in sorted(found)]


def intake(config, dest):
    """Stream the song's PACs, audio and rest models into the fresh directory `dest` (untrusted: written, not run)."""
    spec = config["inputs"]["intake"]
    dest = Path(dest)
    check(not dest.exists() or not any(dest.iterdir()), f"{dest} is not a fresh directory")
    written = source.stream_members(spec["liveZip"], sorted(spec["songPacs"]), dest, expected=spec["songPacs"])
    with zipfile.ZipFile(spec["researchZip"]) as archive:
        rest = research_rest_members(archive.namelist(), spec["restModels"])
    research = sorted(spec["audio"]) + rest
    written.update(source.stream_members(spec["researchZip"], research, dest, expected=spec["audio"]))
    files = sorted(Path(item["path"]).name for item in written.values())
    expected = sorted({Path(member).name for member in spec["songPacs"]} | set(config["inputs"]["p0Files"]))
    check(files == expected, f"intake wrote {files}, expected {expected}")
    return {"schema": INTAKE_SCHEMA, "dest": str(dest),
            "members": {member: {"name": Path(item["path"]).name, "sha256": item["sha256"], "bytes": item["bytes"]}
                        for member, item in sorted(written.items())}}


def load_json(path):
    return json.loads(Path(path).read_text())
