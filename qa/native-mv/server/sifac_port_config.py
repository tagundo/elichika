"""Derive one song's port_song config from the source inventory, and stream the song's inputs out of the supplied ZIPs.

Every song-specific value comes from the inventory (songs.json, built from the PS4 live.zip, the research ZIP and
live_datas.bin) or from the source tables; nothing is typed per song:
- song PACs: songs.json folder_files[*].zip_member and sha256 (live.zip, PS4 live/ folder);
- audio: songs.json audio.files, the one AWB whose md5 equals the ACB StreamAwbHash and whose HCA sample count equals the
  ACB NumSamples. Two routes: research ZIP sifac_input/sound/dlc/MUSIC_<id>.awb (checked against the inventory sha256),
  or, for the songs whose cue streams from ACB port 'MUSIC' (0120, 0130, 0340, 0670, 1120, 1320, 1370, 1460), one entry
  of the base sound/music.awb: the intake reads music.acb out of sound.pac (sha256 pinned by the inventory), follows
  the s_music_datas cue to its waveform (port, wave id, NumSamples), checks the music.awb md5 against the port hash,
  cuts that AFS2 entry's bytes unchanged, checks they are exactly one HCA stream of NumSamples samples, and writes them
  as a one-entry AWB in the dlc layout (music_awb_<wave id>.awb), so both routes feed the same P6 audio step. The host
  file then names "soundPac" (sound.pac, or a ZIP of the PS4 sound/ folder) and "musicAwb" (music.awb, or that ZIP);
- rest pose per slot: research ZIP .../chr/cNN/model/mod_NN_<name>.bmarc, <name> from the song's motion file name;
- file names: the stage BTLB, the lyric BTLB and the _00_main camera as the inventory lists them (exactly one each),
  casefolded as the P0 reader names them. Retail play always loads camera id 0 (_00_main): the camera index the
  eboot reads is zeroed by the constructor 0x94b00 and never written, so the other camera variants the inventory lists
  (0060, 0070, 0190, 0210: _01_main, _11_fin) are kept in "unusedCameras" and ledgered as dropped. The chart SCD is not
  named here: P0 finds it in the song's score.pac by the eboot's name rule at the port's choice of variant 00 and
  channel 1 (sifac_port_source.chart_score; the eboot reads both at run time), because the lyric token in its name is
  not the eboot's key (0290, 1240 differ);
- title slug: the romaji title's ASCII words, capitalised and joined;
- SIFAS match: the lowest GL live id of the one SIFAS music the inventory matched (it supplies the audio template sheet
  and the stock jacket); without a match use template audio metadata and a song-specific title card;
- stage: the stage registry entry the caller names, after the series check (stage_datas +0x28 == s_music_datas +0x10),
  resolved by sifac_stage_registry.config_entry: pinned files under the host's stage data root, the song's controller
  palette from the entry's palette rule and its slots, the compose command and its composeArgs.
Optional host stageEffectShells supplies the two pinned plaintext neutral shells (android and ios paths) for P9.
Host paths (stock root, Blender, the ZIPs, the stage data root) come from a host file, never from the song. The tools
are this checkout, its gitlinked ModTools and the pinned noesis tools (sifac_port_tools.resolve refuses any other tree).
"""

from hashlib import sha256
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
SOUND_HOST_KEYS = ("soundPac", "musicAwb")  # only for the music.awb-entry audio route
MUSIC_ACB, MUSIC_AWB_PORT, MUSIC_AWB_MEMBER = "music.acb", "MUSIC", "sound/music.awb"
MD5_HEX, SHA256_HEX = re.compile(r"[0-9a-f]{32}"), re.compile(r"[0-9a-f]{64}")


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
    """The lowest GL live id of the single SIFAS music the inventory matched to this song, or None.

    A match whose lives are all debug lives (sifac_port_stock.DEBUG_LIVES, decision D12 (가)) is dropped first: the
    debug live 9999 shares music 1's title, so 0120 matches music 1 only."""
    from sifac_port_stock import DEBUG_LIVES

    matches = [match for match in (record.get("sifas") or {}).get("matches") or []
               if not (match.get("lives") and all(live.get("live_id") in DEBUG_LIVES for live in match["lives"]))]
    if not matches:
        return None
    check(len(matches) == 1, f"{record['id']}: {len(matches)} SIFAS music matches; the base port needs exactly one")
    lives = [live["live_id"] for live in matches[0].get("lives", ()) if "gl" in live.get("regions", ())]
    return min(lives) if lives else None


def _one_file(items, label):
    files = sorted({item["file"] for item in items})
    check(len(files) == 1, f"{label}: {len(files)} source files {files}; the base port reads exactly one")
    # The P0 reader (sifac_stage_source._arc) casefolds ARC entry names: 'score_0320_lyrics_Wonder.btlb' is written as
    # 'score_0320_lyrics_wonder.btlb'. Other characters ('!' in 1030 'step!zero') are kept.
    return source.safe_name(files[0].rsplit("/", 1)[-1]).casefold()


def _cameras(record):
    """(the _00_main camera, sorted unused camera variants): retail play loads camera id 0 only."""
    cameras = [item for item in record.get("camera", ()) if item["file"].endswith("_00_main.bscam")]
    others = sorted({source.safe_name(item["file"].rsplit("/", 1)[-1]).casefold()
                     for item in record.get("camera", ()) if item not in cameras})
    return _one_file(cameras, "camera"), others


def _music_awb_entry(record, audio, music, inventory):
    """The music.awb-entry route: the s_music_datas cue streams its one waveform from ACB port 'MUSIC' (music.awb)."""
    song = record["id"]
    cue = record["audio"].get("acb_cue") or {}
    waves = cue.get("waveforms") or []
    check(len(waves) == 1 and waves[0].get("awb_name") == MUSIC_AWB_PORT and waves[0].get("streaming") == 1,
          f"{song}: audio route {audio.get('path')!r} is neither a research ZIP AWB nor the one streamed waveform of "
          f"ACB port {MUSIC_AWB_PORT!r} (music.awb entry)")
    wave = waves[0]
    check(cue.get("cue_id") == music["cueId"],
          f"{song}: the inventory ACB cue {cue.get('cue_id')!r} is not the s_music_datas cue {music['cueId']}")
    entry, samples = audio.get("entry"), wave.get("num_samples")
    check(type(entry) is int and entry == wave.get("stream_awb_id"),
          f"{song}: music.awb entry {entry!r} is not the ACB wave id {wave.get('stream_awb_id')!r}")
    check(type(samples) is int and samples > 0 and audio.get("hca_samples") == samples,
          f"{song}: HCA samples {audio.get('hca_samples')!r} differ from the ACB NumSamples {samples!r}")
    awb_md5 = wave.get("awb_md5_in_acb")
    check(MD5_HEX.fullmatch(str(awb_md5)) is not None, f"{song}: the inventory has no music.awb md5 from the ACB")
    acb_sha = ((inventory.get("inputs") or {}).get("music_acb") or {}).get("sha256")
    check(SHA256_HEX.fullmatch(str(acb_sha)) is not None, f"{song}: the inventory pins no music.acb sha256")
    return {"name": f"music_awb_{entry:02d}.awb",
            "entry": {"acb": MUSIC_ACB, "acbSha256": acb_sha, "port": MUSIC_AWB_PORT, "cueId": music["cueId"],
                      "waveId": entry, "numSamples": samples, "awbMd5": awb_md5}}


def _audio(record, music, inventory):
    files = record.get("audio", {}).get("files") or []
    check(len(files) == 1, f"{record['id']}: {len(files)} audio files; the base port reads exactly one")
    audio = files[0]
    check(audio.get("md5_matches_acb") is True and audio.get("hca_samples_equal_acb") is True,
          f"{record['id']}: the audio file is not the one the ACB names (md5 / sample count)")
    if not str(audio.get("path", "")).startswith(RESEARCH):
        return _music_awb_entry(record, audio, music, inventory)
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


def derive(song, *, inventory, host, stages, stage_id, revision=1, tools=None, registry_path=None):
    """The port_song config of one song on one registered stage (inputs.p0 is set by the caller).

    stages: a sifac-stage-registry/1 document (sifac_stage_registry.load; read from registry_path, default the
    committed registry). tools: the verified tool trees; None resolves them from host["tools"] with
    sifac_port_tools.resolve (this checkout, its gitlinked ModTools, the pinned noesis tools)."""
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
    if tools is None:
        import sifac_port_tools

        tools = sifac_port_tools.resolve(host["tools"])
    audio = _audio(record, music, inventory)
    rest = _rest_models(record)
    lyrics = _one_file(record["timelines"]["lipsync"], "lip-sync timeline")
    check(lyrics.startswith(f"score_{song}_lyrics_") and lyrics.endswith(".btlb"),
          f"{song}: lip-sync timeline {lyrics!r} is not score_{song}_lyrics_*.btlb")
    camera, unused_cameras = _cameras(record)
    intake_spec = {
        "liveZip": host["liveZip"],
        "researchZip": host["researchZip"],
        "songPacs": {item["zip_member"]: item["sha256"] for item in record["folder_files"].values()},
        "audio": {audio["member"]: audio["sha256"]} if "member" in audio else {},
        "restModels": sorted(set(rest.values())),
    }
    if "entry" in audio:
        missing = [key for key in SOUND_HOST_KEYS if key not in host]
        check(not missing, f"host file lacks {missing} (the music.awb-entry audio route)")
        intake_spec["musicAwbEntry"] = {"soundPac": host["soundPac"], "musicAwb": host["musicAwb"],
                                        "name": audio["name"], **audio["entry"]}
    return {
        "schema": SCHEMA,
        "song": song,
        "titleSlug": title_slug(record["title"].get("romaji"), song),
        "baseRevision": int(revision),
        "buildEpoch": int(host["buildEpoch"]),
        "sifasMatchLive": sifas_match_live(record),
        "stock": host["stock"],
        **({"stageEffectShells": host["stageEffectShells"]} if "stageEffectShells" in host else {}),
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
            "intake": intake_spec,
        },
        "lyrics": lyrics,
        "camera": camera,
        "unusedCameras": unused_cameras,
        "stageBtlb": _one_file(record["timelines"]["stage"], "stage timeline"),
        "stage": _stage_entry(stages, stage_id, host, music["slots"], tools, registry_path),
        "tools": tools,
        # D16: only a song with a timeline named after another id gets the key (every other config is unchanged).
        **({"folderTimelines": folders} if (folders := source.folder_timelines(song, record)[0]) else {}),
    }


def _stage_entry(stages, stage_id, host, slots, tools, registry_path):
    """The registry stage under the host's stage data root (pinned files, palette rule, compose command)."""
    import sifac_stage_registry as registry

    check(stages.get("schema") == registry.SCHEMA, f"the stage registry is not a {registry.SCHEMA} document")
    return registry.config_entry(stages, stage_id, root=registry.data_root(host), slots=slots, tools=tools,
                                 python=host.get("composePython") or host["python"], registry_path=registry_path)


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


def sound_acb(path, name):
    """(bytes, sound.pac sha256, sound.pac size) of the one ACB `name` in sound.pac (ARC, read with the P0 reader)."""
    from webtools.core import sifac_stage_source

    with source.sound_file(path, "sound.pac") as (stream, size):
        pac = source.read_exact(stream, size, "sound.pac")
        check(not stream.read(1), "sound.pac is longer than its recorded size")
    found = [value for entry, value in source.pac_entries(pac, sifac_stage_source.decoder_modules()[0],
                                                           sifac_stage_source._arc)
             if entry.rsplit("/", 1)[-1] == name]
    check(len(found) == 1, f"sound.pac holds {len(found)} {name}")
    return found[0], sha256(pac).hexdigest(), size


def music_awb_entry(spec, dest):
    """The music.awb-entry intake: the song's waveform cut out of the base music.awb unchanged, checked against
    music.acb (from sound.pac), and written to dest/<spec name> as a one-entry AWB in the dlc layout."""
    from webtools.core import cri_audio_decode as cri, cri_hca_encode as hca_reader

    acb, pac_sha, pac_bytes = sound_acb(spec["soundPac"], spec["acb"])
    acb_sha = sha256(acb).hexdigest()
    check(acb_sha == spec["acbSha256"], f"{spec['acb']} sha256 {acb_sha} differs from the inventory's")
    wave = source.acb_stream_wave(acb, spec["cueId"], cri)
    for key in ("port", "waveId", "numSamples"):
        check(wave[key] == spec[key], f"ACB cue {spec['cueId']}: {key} {wave[key]!r} differs from the inventory's "
                                      f"{spec[key]!r}")
    check(wave["portMd5"] == spec["awbMd5"], f"ACB port {wave['port']!r} md5 {wave['portMd5']} differs from the "
                                             f"inventory's {spec['awbMd5']}")
    with source.sound_file(spec["musicAwb"], "music.awb") as (stream, size):
        bank = source.afs2_cut(stream, size, spec["waveId"])
    check(bank["md5"] == wave["portMd5"], f"music.awb md5 {bank['md5']} is not the ACB port {wave['port']!r} hash "
                                          f"{wave['portMd5']}")
    hca = bank.pop("data")
    info = hca_reader.hca_info(hca)
    check(info["headerSize"] + info["dataSize"] == len(hca),
          f"music.awb entry {spec['waveId']} is not exactly one HCA stream ({info['headerSize']} header + "
          f"{info['dataSize']} frame bytes, entry {len(hca)} bytes)")
    check(info["sampleCount"] == wave["numSamples"],
          f"music.awb entry {spec['waveId']}: HCA sample count {info['sampleCount']} is not the ACB NumSamples "
          f"{wave['numSamples']}")
    check((info["sampleRate"], info["channels"]) == (wave["samplingRate"], wave["channels"]),
          f"music.awb entry {spec['waveId']}: HCA {info['sampleRate']} Hz x{info['channels']} is not the ACB's "
          f"{wave['samplingRate']} Hz x{wave['channels']}")
    data = source.single_entry_afs2(bank["header"], spec["waveId"], hca)
    entries = cri.awb_entries(data)  # the reader P6 (decode_single_awb) uses
    check(len(entries) == 1 and entries[0]["id"] == spec["waveId"] and entries[0]["subkey"] ==
          bank["header"]["subkey"] and data[entries[0]["start"]:entries[0]["end"]] == hca,
          "the one-entry AWB does not read back as the music.awb entry")
    target = Path(dest) / source.safe_name(spec["name"])
    with open(target, "xb") as sink:
        sink.write(data)
    digest = sha256(data).hexdigest()
    fields = ("headerSize", "frameCount", "frameSize", "encoderDelay", "encoderPadding", "sampleCount", "sampleRate",
              "channels", "cipherType")
    return {"member": f"{MUSIC_AWB_MEMBER}#{spec['waveId']}",
            "written": {"path": str(target), "sha256": digest, "bytes": len(data)},
            "receipt": {"soundPac": {"path": spec["soundPac"], "sha256": pac_sha, "bytes": pac_bytes},
                        "acb": {"name": spec["acb"], "sha256": acb_sha, **wave},
                        "musicAwb": {"path": spec["musicAwb"], "member": MUSIC_AWB_MEMBER,
                                     **{key: bank[key] for key in ("md5", "sha256", "bytes", "header")}},
                        "entry": {**bank["entry"], "bytes": len(hca), "sha256": sha256(hca).hexdigest(),
                                  "hca": {key: info[key] for key in fields}},
                        "awb": {"name": target.name, "sha256": digest, "bytes": len(data),
                                "layout": "one-entry AFS2 (dlc/MUSIC_<id>.awb layout), entry bytes unchanged"}}}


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
    cut = music_awb_entry(spec["musicAwbEntry"], dest) if "musicAwbEntry" in spec else None
    if cut is not None:
        written[cut["member"]] = cut["written"]
    files = sorted(Path(item["path"]).name for item in written.values())
    expected = sorted({Path(member).name for member in spec["songPacs"]} | set(config["inputs"]["p0Files"]))
    check(files == expected, f"intake wrote {files}, expected {expected}")
    receipt = {"schema": INTAKE_SCHEMA, "dest": str(dest),
               "members": {member: {"name": Path(item["path"]).name, "sha256": item["sha256"], "bytes": item["bytes"]}
                           for member, item in sorted(written.items())}}
    if cut is not None:
        receipt["musicAwbEntry"] = cut["receipt"]
    return receipt


def load_json(path):
    return json.loads(Path(path).read_text())
