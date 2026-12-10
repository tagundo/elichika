"""SIFAC (PS4 CUSA24620) source readers for the generic base port: music table, stage series, intake, record census.

Anchors (checked 2026-12-10 against live_datas.bin ae8e825a..., stage_datas.bin 0b6fc57d...):
- s_music_datas: base 0x1107C0, stride 0x340, 125 rows. +0x00 music id, +0x04 ACB cue id, +0x10 group
  (0 mu's, 1 Aqours, 2 Saint Snow), +0x18 member count, +0x1C int32 slot chara ids (count = +0x18),
  +0x104 float32 sourceFrameAtAudioZero (0340 792, 0510 256, 0540 749 equal the hand-measured clocks; 0550 599),
  +0x10C/+0x110 int32 (fade candidates), +0x114/+0x118 int32 microseconds (SABI preview window CANDIDATE, gap G7:
  recorded, never used until confirmed).
- stage_datas: records from 0x2C8, stride 0x148. +0x00 stage id, +0x04 base stage id, +0x28 series
  (0 for 1-19, 1 for 101-112, 2 for 301-312). A song's stage must be of the song's series (+0x28 == music +0x10):
  mu's stage BTLBs use op 299, Aqours ones op 2xx, and the stage GMK cues key on unknownIds[1] / [2] accordingly.
- SIFAC chara ids c01-c09 are SIFAS members 1-9, c11-c19 are SIFAS 101-109; c21/c22 (Saint Snow) have no SIFAS
  member.
"""

from hashlib import sha256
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
        count, = struct.unpack_from("<I", data, offset + 0x18)
        check(1 <= count <= 12, f"music {music_id:04d}: member count {count} is outside 1..12")
        slots = list(struct.unpack_from(f"<{count}i", data, offset + 0x1C))
        clock, = struct.unpack_from("<f", data, offset + 0x104)
        fades = struct.unpack_from("<2i", data, offset + 0x10C)
        preview = struct.unpack_from("<2i", data, offset + 0x114)
        return {"recordOffset": offset, "musicId": music_id, "cueId": struct.unpack_from("<I", data, offset + 4)[0],
                "group": group, "groupName": GROUPS.get(group), "memberCount": count, "slots": slots,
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


def refusals(song_id, row, record):
    """Reasons the base port must refuse this song (empty = may proceed)."""
    reasons = []
    if song_id in ORPHANS:
        reasons.append("orphan id: no music row, score or audio")
    bad = [chara for chara in row["slots"] if sifas_member(chara) is None]
    if bad:
        reasons.append(f"slot chara ids {bad} have no SIFAS member (Saint Snow c21/c22)")
    others = record.get("uses_other_song_timelines") or []
    if others:
        reasons.append(f"uses other songs' timelines {others} without a recorded rule")
    if row["group"] != 0:
        reasons.append("the stage cue lane for this series is not decoded (gap G4b: ops 2xx vs GMK unknownIds[2])")
    return reasons


def check_series(song_row, stage_row):
    check(stage_row["series"] == song_row["group"],
          f"stage {stage_row['stageId']} is series {stage_row['series']}, the song is series {song_row['group']}: "
          "a song's stage timeline only drives stages of its own series")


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
