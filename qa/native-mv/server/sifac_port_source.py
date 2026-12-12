"""SIFAC (PS4 CUSA24620) source readers for the generic base port: music table, stage series, intake, record census.

Anchors (checked 2026-12-10 against live_datas.bin ae8e825a..., stage_datas.bin 0b6fc57d...):
- s_music_datas: base 0x1107C0, stride 0x340, 125 rows. +0x00 music id, +0x04 ACB cue id, +0x10 group
  (0 mu's, 1 Aqours, 2 Saint Snow), +0x18 member count, +0x1C int32 slot chara ids (count = +0x18),
  +0x104 float32 sourceFrameAtAudioZero (0340 792, 0510 256, 0540 749 equal the hand-measured clocks; 0550 599),
  +0x10C/+0x110 int32 (fade candidates), +0x114/+0x118 int32 microseconds (SABI preview window CANDIDATE, gap G7:
  recorded, never used until confirmed).
- stage_datas: records from 0x2C8, stride 0x148. +0x00 stage id, +0x04 base stage id, +0x28 series
  (0 for 1-19, 1 for 101-112, 2 for 301-312). A song's stage must be of the song's series: the eboot maps group 0
  to stage series 0 and groups 1 and 2 to series 1 (0x18a79c, table 0x18a520..0x18a52f); series 2 is reached only by
  the debug viewer. mu's stage BTLBs use op 299, Aqours ones op 2xx, and the stage GMK cues key on unknownIds[1] / [2]
  accordingly.
- chart SCD: the eboot's chart loader 0xa8760 formats "score_%04d_%02d" (0x5e881d) with the variant read at run time
  from [[r12+0x1b8]+4] and +8 (sprintf at 0xa8850), and "_ch%d" (0x5e882d) with the channel its caller passes
  (1 at 0x8f6a5; 2, 3, 4, 6, 7 from the table 0x5e7830 in the loop at 0x8f777; 5 at 0x98a9d). It loads the score.pac
  entry whose name contains both (predicate 0xa8fa0: strstr and strstr). Every retail song PAC holds variants 00-04
  and 10-13 for channels 1-7, so the eboot does not load one fixed chart: variant 00 + channel 1 is the port's choice,
  the retail default, made by name. The lyric token in the file name is never used to find it.
- SIFAC chara ids c01-c09 are SIFAS members 1-9, c11-c19 are SIFAS 101-109; c21/c22 (Saint Snow) have no SIFAS
  member: they play with the stand-ins of sifac_port_stock.STAND_INS (user decision D18), so they are not refused.
- PS4 sound/ folder (checked 2026-12-11): sound.pac is an ARC of ll3.acf, music.acb, sys.acb, voice.acb; music.acb
  (sheet MUSIC, sha256 0d6fb7d3...) streams each song cue from the bank of its StreamAwbHash port: port 'MUSIC' is the
  base music.awb (AFS2 v2, 31 entries, alignment 32, subkey 0, md5 8d77c2e6... = the port hash), ports MUSIC_<id> are
  dlc/MUSIC_<id>.awb (one entry each: offsets [table end 26, size], the entry at 32).
"""

from contextlib import contextmanager
from hashlib import md5, sha256
import os
from pathlib import Path
import struct
import zipfile

MUSIC_BASE, MUSIC_STRIDE, MUSIC_ROWS = 0x1107C0, 0x340, 125
STAGE_BASE, STAGE_STRIDE, STAGE_END = 0x2C8, 0x148, 0x3898
GROUPS = {0: "mu's", 1: "Aqours", 2: "Saint Snow"}
SIFAS_GROUP = {0: 1, 1: 2}
# Orphan ids: no row in the music table or no score / audio folder (inventory songs.json base_port_blockers).
ORPHANS = {"1130", "1140", "1390", "1920", "9999"}
MAX_PAC_BYTES = 256 << 20
ZIP_MAGIC, AFS2_MAGIC = b"PK\x03\x04", b"AFS2"


class SourceError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise SourceError(message)


def file_sha256(path):
    digest = sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def music_row(data, music_id):
    """The s_music_datas row of one SIFAC music id, with every field the base port reads."""
    for index in range(MUSIC_ROWS):
        offset = MUSIC_BASE + index * MUSIC_STRIDE
        if offset + MUSIC_STRIDE > len(data):
            break
        if struct.unpack_from("<I", data, offset)[0] != music_id:
            continue
        group, = struct.unpack_from("<I", data, offset + 0x10)
        unit, = struct.unpack_from("<i", data, offset + 0x14)  # sifac_port_profile.SOURCE_UNITS (-1: other)
        count, = struct.unpack_from("<I", data, offset + 0x18)
        check(1 <= count <= 12, f"music {music_id:04d}: member count {count} is outside 1..12")
        slots = list(struct.unpack_from(f"<{count}i", data, offset + 0x1C))
        clock, = struct.unpack_from("<f", data, offset + 0x104)
        fades = struct.unpack_from("<2i", data, offset + 0x10C)
        preview = struct.unpack_from("<2i", data, offset + 0x114)
        return {"recordOffset": offset, "musicId": music_id, "cueId": struct.unpack_from("<I", data, offset + 4)[0],
                "group": group, "groupName": GROUPS.get(group), "unit": unit, "memberCount": count, "slots": slots,
                "sourceFrameAtAudioZero": clock, "fieldsAt0x10C": list(fades),
                "previewWindowCandidateUs": list(preview)}
    raise SourceError(f"music {music_id:04d} has no s_music_datas row")


def stage_rows(data):
    rows = {}
    offset = STAGE_BASE
    while offset + STAGE_STRIDE <= min(len(data), STAGE_END + STAGE_STRIDE):
        stage_id, base_id = struct.unpack_from("<2i", data, offset)
        if stage_id <= 0:
            break
        series, = struct.unpack_from("<i", data, offset + 0x28)
        rows[stage_id] = {"recordOffset": offset, "stageId": stage_id, "baseStageId": base_id, "series": series}
        offset += STAGE_STRIDE
    return rows


def stage_series(data, stage_number):
    rows = stage_rows(data)
    check(stage_number in rows, f"stage {stage_number} has no stage_datas record")
    return rows[stage_number]


def sifas_member(chara):
    if 1 <= chara <= 9:
        return chara
    if 11 <= chara <= 19:
        return 100 + chara - 10
    return None


UNIT_PROGRAM_RULE = (
    "gap G4b closed (2026-12-12): the op 201-212 unit stage commands of an Aqours / Saint Snow song (groups 1 and 2) "
    "compile with ModTools sifac_stage_unit_program.compile_unit_cues, which prepare_stage runs at the stage step "
    "(stage_static.UNIT_STAGE_RULE) and which refuses the song there when its unit program does not compile on the "
    "chosen stage. Census 2026-12-12 (PS4 live.zip, st101.pac): all 55 group 1/2 songs with op 2xx commands compile "
    "on st101 (1130 and 1140 have none and are orphans). refusals refuses a group 1/2 song for G4b only when the "
    "caller passes the error of a unit program compile that failed (unit_program_error)")


FOLDER_TIMELINE_RULE = (
    "decision D16 (2026-12-12, approximated): a timeline file of a song's own PAC that is named after another song id "
    "(1370: timeline.pac/scene_stage_1360_00.btlb) is read as the song's own when its embedded BTL source path is in "
    "the song's own folder (data\\live\\<song>\\timeline\\...): 1370's file is its own data under 1360's name "
    "(sha256 f52f7191... with 745 events; 1360's own is a329c016... with 1019). The eboot's rule for that name was not "
    "traced (the R12 alias-PAC-first lead is unconfirmed); a file whose source path names another folder is refused")


def source_folder(source_path):
    """The song folder of an embedded BTL source path ('data\\live\\1370\\timeline\\stage\\x.btl' -> '1370')."""
    parts = [part for part in str(source_path or "").replace("\\", "/").split("/") if part]
    folders = [parts[index + 1] for index, part in enumerate(parts[:-1]) if part.casefold() == "live"]
    return folders[0] if len(folders) == 1 else None


def folder_timelines(song_id, record):
    """(accepted, refused) timeline files named after the ids of record["uses_other_song_timelines"]
    (FOLDER_TIMELINE_RULE): accepted [{"file", "kind", "namedAfter", "sourcePath"}], refused [reason]."""
    accepted, refused = [], []
    for other in record.get("uses_other_song_timelines") or []:
        files = [(kind, item) for kind, items in sorted((record.get("timelines") or {}).items()) for item in items
                 if str(other) in item["file"].rsplit("/", 1)[-1]]
        if not files:
            refused.append(f"{other}: no timeline file of the record is named after it")
        for kind, item in files:
            folder = source_folder(item.get("source_path"))
            entry = {"file": item["file"], "kind": kind, "namedAfter": str(other), "sourcePath": item.get("source_path")}
            if folder == song_id:
                accepted.append(entry)
            else:
                refused.append(f"{item['file']}: embedded source path {item.get('source_path')!r} is in folder "
                               f"{folder!r}, not {song_id}")
    return accepted, refused


def refusals(song_id, row, record, *, unit_program_error=None):
    """Reasons the base port must refuse this song (empty = may proceed).

    ``unit_program_error`` (default None: not checked here): the error text of compiling the song's unit stage
    program on its stage; a group 1/2 song is refused with it (``UNIT_PROGRAM_RULE``). Without it the unit program is
    compiled, and a song refused, by prepare_stage at the stage step."""
    reasons = []
    if song_id in ORPHANS:
        reasons.append("orphan id: no music row, score or audio")
    from sifac_port_stock import STAND_INS

    bad = [chara for chara in row["slots"] if sifas_member(chara) is None and chara not in STAND_INS]
    if bad:
        reasons.append(f"slot chara ids {bad} have no SIFAS member and no stand-in")
    others = record.get("uses_other_song_timelines") or []
    _, refused = folder_timelines(song_id, record)
    if others and refused:
        reasons.append(f"uses other songs' timelines {others} without a recorded rule (FOLDER_TIMELINE_RULE: "
                       f"{refused})")
    if row["group"] != 0 and unit_program_error is not None:
        reasons.append(f"the song's op 2xx unit stage program does not compile (UNIT_PROGRAM_RULE): {unit_program_error}")
    return reasons


def song_series(group):
    """The stage series the eboot plays a song group on: group 0 (mu's) -> 0, groups 1 and 2 -> 1 (0x18a79c)."""
    return 0 if group == 0 else 1


def check_series(song_row, stage_row):
    series = song_series(song_row["group"])
    check(stage_row["series"] == series,
          f"stage {stage_row['stageId']} is series {stage_row['series']}, the song (group {song_row['group']}) "
          f"plays on series {series}: a song's stage timeline only drives stages of its own series")


def chart_score(entries, song, *, variant=0, channel=1):
    """The chart SCD of the port: the entry of the song's score.pac whose name contains "score_<id>_<variant>" and
    "_ch<channel>", the eboot's name rule (0xa8760, predicate 0xa8fa0). The eboot takes the variant and channel at
    run time; the port's choice is variant 00, channel 1 (the retail default). entries: P0 entry paths
    ("<song>.pac/score.pac/<name>", names sorted by pac_entries). Every retail song has exactly one such entry; more
    or none is refused rather than resolved by order."""
    container = f"{song}.pac/score.pac/"
    head, tail = f"score_{int(song):04d}_{variant:02d}", f"_ch{channel}"
    hits = [path[len(container):] for path in entries
            if path.startswith(container) and head in path[len(container):] and tail in path[len(container):]]
    check(len(hits) == 1, f"{song}: {len(hits)} score.pac entries match the chart rule ({head!r} and {tail!r}): {hits}")
    return safe_name(hits[0])


def stream_members(zip_path, members, output, expected=None):
    """Extract exactly `members` from a (large) zip into `output`, checking sizes and sha256 against `expected`."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    written = {}
    with zipfile.ZipFile(zip_path) as archive:
        for member in members:
            info = archive.getinfo(member)
            check(0 < info.file_size <= MAX_PAC_BYTES, f"{member} has an unexpected size")
            target = output / Path(member).name
            check(not target.exists(), f"{target} already exists")
            digest = sha256()
            with archive.open(info) as source, open(target, "xb") as sink:
                for block in iter(lambda: source.read(1 << 20), b""):
                    digest.update(block)
                    sink.write(block)
            value = digest.hexdigest()
            if expected and member in expected:
                check(value == expected[member], f"{member} sha256 {value} differs from the inventory")
            written[member] = {"path": str(target), "sha256": value, "bytes": info.file_size}
    return written


@contextmanager
def sound_file(path, name):
    """Stream one PS4 sound/ file: `path` is the file itself, or a ZIP of the sound/ folder (member sound/<name>, read
    as a stream, never extracted). Yields (binary stream, size)."""
    with open(path, "rb") as stream:
        zipped = stream.read(4) == ZIP_MAGIC
    if zipped:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo(f"sound/{name}")
            check(0 < info.file_size <= MAX_PAC_BYTES, f"sound/{name} has an unexpected size")
            with archive.open(info) as stream:
                yield stream, info.file_size
        return
    size = os.path.getsize(path)
    check(0 < size <= MAX_PAC_BYTES, f"{path} has an unexpected size")
    with open(path, "rb") as stream:
        yield stream, size


def read_exact(stream, count, label):
    data = bytearray()
    while len(data) < count:
        block = stream.read(count - len(data))
        check(block, f"{label} is truncated")
        data += block
    return bytes(data)


def afs2_cut(stream, size, wave_id, label="music.awb"):
    """Read an AFS2 bank once, front to back: its md5 and sha256, header fields, and the exact bytes of entry `wave_id`.

    Entry i spans [offset i rounded up to the alignment, offset i + 1), the rule of ModTools
    cri_audio_decode.awb_entries, and every entry range is checked as that reader checks it. Nothing is decoded."""
    head = read_exact(stream, 16, label)
    check(head[:4] == AFS2_MAGIC, f"{label} is not an AFS2 bank")
    version, offset_size, id_size, flags = head[4:8]
    count, alignment, subkey = struct.unpack_from("<IHH", head, 8)
    check(offset_size in (2, 4, 8) and id_size in (2, 4) and 0 < count <= 65536 and alignment > 0,
          f"{label} has invalid AFS2 entry metadata")
    table = read_exact(stream, count * id_size + (count + 1) * offset_size, label)
    table_end = 16 + len(table)
    ids = [int.from_bytes(table[i * id_size:(i + 1) * id_size], "little") for i in range(count)]
    base = count * id_size
    offsets = [int.from_bytes(table[base + i * offset_size:base + (i + 1) * offset_size], "little")
               for i in range(count + 1)]
    check(len(set(ids)) == count, f"{label} has duplicate wave ids")
    ranges = [(-(-offsets[i] // alignment) * alignment, offsets[i + 1]) for i in range(count)]
    check(all(table_end <= start < end <= size for start, end in ranges), f"{label} has an invalid entry range")
    check(wave_id in ids, f"{label} has no wave id {wave_id}")
    index = ids.index(wave_id)
    start, end = ranges[index]
    hashes = md5(head + table), sha256(head + table)
    position, piece = table_end, bytearray()
    for block in iter(lambda: stream.read(1 << 20), b""):
        low, high = max(start, position), min(end, position + len(block))
        if low < high:
            piece += block[low - position:high - position]
        for digest in hashes:
            digest.update(block)
        position += len(block)
    check(position == size, f"{label} is {position} bytes, not {size}")
    check(len(piece) == end - start, f"{label} entry {wave_id} is truncated")
    return {"header": {"version": version, "offsetSize": offset_size, "idSize": id_size, "flags": flags,
                       "entries": count, "alignment": alignment, "subkey": subkey},
            "md5": hashes[0].hexdigest(), "sha256": hashes[1].hexdigest(), "bytes": size,
            "entry": {"waveId": wave_id, "index": index, "start": start, "end": end}, "data": bytes(piece)}


def single_entry_afs2(header, wave_id, data):
    """A one-entry AFS2 bank holding `data` unchanged, in the layout of every dlc/MUSIC_<id>.awb: the source bank's
    version, offset and id sizes, flags, alignment and subkey (the HCA key modifier), the source wave id, offsets
    [table end, entry end] and the entry at the first aligned offset after the table (zero bytes between)."""
    id_size, offset_size, alignment = header["idSize"], header["offsetSize"], header["alignment"]
    table_end = 16 + id_size + 2 * offset_size
    start = -(-table_end // alignment) * alignment
    check(data and start + len(data) < 1 << 8 * offset_size, "the entry does not fit an AFS2 bank of this offset size")
    return b"".join((AFS2_MAGIC, bytes((header["version"], offset_size, id_size, header["flags"])),
                     struct.pack("<IHH", 1, alignment, header["subkey"]), wave_id.to_bytes(id_size, "little"),
                     table_end.to_bytes(offset_size, "little"), (start + len(data)).to_bytes(offset_size, "little"),
                     bytes(start - table_end), data))


def acb_stream_wave(acb, cue_id, cri):
    """The one streamed waveform of ACB cue `cue_id` (`cri` = ModTools webtools.core.cri_audio_decode): the cue's
    reference walk, then the WaveformTable row (port, wave id, NumSamples) and the port's StreamAwbHash (name, md5)."""
    header = cri.utf_rows(acb)["rows"]
    check(len(header) == 1, "the ACB has no single header row")
    root = header[0]

    def table(name):
        blob = root.get(name)
        check(isinstance(blob, bytes) and blob, f"the ACB has no {name}")
        return cri.utf_rows(blob)["rows"]

    cues = [cue for cue in cri.inspect_cues(acb)["cues"] if cue["id"] == cue_id]
    check(len(cues) == 1, f"ACB cue {cue_id}: {len(cues)} named cues")
    waves = cues[0]["waveforms"]
    check(len(waves) == 1, f"ACB cue {cue_id}: {len(waves)} waveforms {cues[0].get('error', '')}".rstrip())
    check(waves[0]["streaming"], f"ACB cue {cue_id}: the waveform is not streamed from an AWB")
    rows, ports = table("WaveformTable"), table("StreamAwbHash")
    wave = rows[waves[0]["waveformIndex"]]
    port = wave.get("StreamAwbPortNo")
    check(type(port) is int and 0 <= port < len(ports), f"ACB cue {cue_id}: stream port {port!r} has no StreamAwbHash")
    digest = ports[port].get("Hash")
    check(isinstance(digest, bytes) and len(digest) == 16, f"ACB cue {cue_id}: port {port} has no md5")
    return {"cueId": cue_id, "cueName": cues[0]["name"], "sheet": root.get("Name"),
            "waveformIndex": waves[0]["waveformIndex"], "portNo": port, "port": ports[port].get("Name"),
            "portMd5": digest.hex(), "waveId": waves[0]["awbId"], "numSamples": wave.get("NumSamples"),
            "samplingRate": wave.get("SamplingRate"), "channels": wave.get("NumChannels")}


def pac_entries(data, native_archive, arc):
    """Flatten nested ARC PACs: [(path, bytes)], depth-first, sorted by name at each level."""
    out = []

    def walk(blob, prefix):
        for name, value in sorted(arc(blob, native_archive).items()):
            if value[:4] == b"ARC\0":
                walk(value, prefix + name + "/")
            else:
                out.append((prefix + name, value))
    walk(data, "")
    return out


def classify_entry(path):
    """Ledger kind of one song PAC entry (by container and name; magic is checked by the readers)."""
    name = path.rsplit("/", 1)[-1]
    if name.endswith(".bmarc") and name.startswith("mot_"):
        return "motion"
    if name.endswith(".bscam"):
        return "camera.bscam"
    if name.endswith(".bmarc") and name.startswith("camera_anim_"):
        return "camera.bmarc"
    if name.startswith("scene_stage_") and name.endswith(".btlb"):
        return "timeline.stage"
    if name.startswith("scene_chara_") and name.endswith(".btlb"):
        return "timeline.chara"
    if "_lyrics_" in name and name.endswith(".btlb"):
        return "timeline.lipsync"
    if name.startswith("scene_") and name.endswith(".btlb"):
        return "timeline.camera"
    if name.startswith("score_scene_") and name.endswith(".scd"):
        return "score.scene"
    if "_lyrics_" in name and name.endswith(".scd"):
        return "score.lyrics"
    if name.startswith("score_") and name.endswith(".scd"):
        return "score.chart"
    if name.endswith(".acb"):
        return "audio.scene_acb"
    return "other"


def btlb_census(data):
    """Tracks and op counts of one BTLB (noesis btl_parse; kind auto)."""
    import btl_parse

    report = btl_parse.parse_btlb(data, "auto")
    ops = {}
    for event in report["events"]:
        ops[event["type"]] = ops.get(event["type"], 0) + 1
    tracks = sorted({(track["track_type"], track["track_index"]) for track in report["tracks"]})
    return {"kind": report["timeline_kind"], "tracks": [list(track) for track in tracks],
            "ops": {str(key): value for key, value in sorted(ops.items())}, "events": len(report["events"])}


def lyrics_btlb_census(data):
    """The lyric BTLB has its own header (root word != 1); census by raw header only."""
    magic, descriptors, cells, events, root, _ = struct.unpack_from("<4s5I", data)
    check(magic == b"BTL\0", "invalid lyric BTLB magic")
    return {"kind": "lyrics", "descriptors": descriptors, "cells": cells, "events": events, "rootWord": root}


def safe_name(path):
    name = os.path.basename(path)
    check(name and name not in (".", "..") and "/" not in name and "\\" not in name, f"unsafe entry name {path!r}")
    return name
