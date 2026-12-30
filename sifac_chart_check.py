"""Compare a SIFAC chart package with the original SIFAC charts, note by note.

    python3 sifac_chart_check.py --live <live folder | live zip | one <code>.pac | one score.pac>
            --charts <folder | .zip> [--song CODE ...] [--report report.json] [--markdown report.md]
            [--stock <assets/stages folder>]

The checker shares no code with the converter: it reads the original scores again with its own reader, works out
what the package must hold from the rules below, and lists every difference. Exit code 0 only when nothing differs.
The reasons and the result line are printed first; ``--report`` and ``--markdown`` are written after them (a missing
parent folder is made). A file that cannot be written is one fixed sentence and the system's text on stderr, and
exit code 1.

Source rules (SIFAC PS4 CUSA24620, eboot addresses):
  * the game loads channel 1 of a set (0x8f6a5) and then the channels of table 0x5e7830 = 2, 3, 4, 6, 7 into one
    note manager (0xa08b0). The notes are the kind 0 records of channels 1, 2, 3 and 4 (track builder 0xabac0,
    flags 1). A channel 2-4 note is an ordinary note for every player: it is spawned (0xa2a10), gets its view
    (0xc7517), is judged and is counted (0xa94f0) like a channel 1 note; the skill system only adds bonus flags to
    some of them while the game runs. A set without its channel 2, 3 or 4 score must not be converted;
  * channel 5 holds the skill section windows (0x98a98), no notes. A kind 0 record of channel 6 or 7 that passes
    the filter gets event 0xd9 (0xa2efe), whose meaning is not known: a set that has one must not be converted;
  * filter 0xa29e0 accepts note numbers 43..51, 54..64, 67..75; table 0x5e8550 makes lanes of 55..63 only. A
    rejected number (0 included) is no note: ``skipped``. An accepted number outside 55..63 (object types 9/10)
    or a long note with velocity 1 (flag 0x100000, 0xa16a1) has no known meaning: such a chart must not exist;
  * long note iff gate > division / 4, signed (0xa1690); it ends at tick + gate;
  * time, for the notes of every channel: the clock is built on the channel 1 score (0x8f5c7) and the lead is
    the channel 1 header's (0xa08c3). Tempo segments of 0x38dbf0 from channel 1's kind 2 records in file order,
    tick -> ms of 0x38e030, in exact IEEE single / double steps; audio time = channel 1 lead (+0x14) + ms(tick)
    (clock 0x8f5dd). A set whose channel 2, 3 or 4 has other tempo rows, another lead or another division than
    channel 1 is a failure, because it needs a decision: with other tempo rows or lead the notes are still
    compared, timed by channel 1; with another division the ticks are not one unit and nothing is compared;
  * sets 00..04 are chart types 10, 20, 30, 35, 37.

The package must hold every accepted note of channels 1..4 exactly once, as one tap or one hold, in the order
(call_time, side, hold end < tap < hold start, channel, place in the channel's file).

Two time computations are made for every note start and hold end:
  1. the eboot rule above; the package must equal it exactly;
  2. exact rational time (fractions.Fraction): a kind 2 record sets the tempo from its tick on (of two records on
     one tick the later one in the file counts); us = sum of tempo x ticks / division;
     ms = floor(us / 1000 + 1/2). The eboot rule must be within 1 ms of it, and the largest difference is reported.

What fails the check (each with a listed reason): a chart note without a source note, a source note without a
chart note (the reason names its channel and record, so a chart made without the channel 2-4 notes, or with only
some of them, is named note by note), a wrong side, a wrong time, a hold end that is the end of no long note, a
wrong note type, ids that are not 1..N, call_time out of order, a constant other than gimmick_id 0 / note_action 1
/ wave_id 0 / note_random_drop_color 99 / auto_judge_type 20, a wave, note gimmick or stage gimmick, manifest
numbers or SHA-256 that are not those of the package and the source (``records``, ``taps``, ``holds``, ``skipped``
are the sums over channels 1..4, and ``channels`` gives score name, sha256 and the four numbers of each of them), a
set missing for a song whose source has the five sets, a chart for a song or set the source does not have, and a
source set that the rules above do not settle: no channel 2, 3 or 4 score, a channel 2-4 score whose tempo rows,
lead or division are not channel 1's, a note in channel 6 or 7, a special note number, a long note with velocity
1, a score that cannot be read. ``--song`` narrows the check to the songs named.

Risk counts (information, never a failure). They are worked out from the source notes of channels 1..4 with the
sides of the manifest, i.e. from the chart the package must hold. An "entry" is one element of live_notes: a
tap, a hold start or a hold end. A hold is (start, end, side).
  same      entries that share call_time and side with an earlier entry: for each (call_time, side) group of k
            entries, k - 1.
  inhold    taps and hold starts whose call_time is strictly inside (start < t < end) another hold of the same side.
  holdsame  unordered pairs of holds of one side whose spans overlap: max(starts) < min(ends).
  holdboth  unordered pairs of one left and one right hold whose spans overlap: max(starts) < min(ends).
  gap       pairs of consecutive entries of one side, in call_time order, with 0 < gap < 141 ms.
  short     holds with end - start < 324 ms.
  early     1 when the first call_time is < 1999 ms, else 0.
  many      1 when the chart has more than 325 entries, else 0.
141, 324, 1999 and 325 are the stock SIFAS extremes (smallest same-side gap, shortest hold, earliest first note,
most notes in one chart); ``--stock`` measures them again on a stock assets/stages folder. Every count is the same
when left and right are exchanged.
"""
import argparse
import bisect
from collections import Counter
from fractions import Fraction
import hashlib
import json
import lzma
import math
import os
from pathlib import Path
import re
import struct
import sys
import zipfile

VERSION = 2
SETS = {"00": 10, "01": 20, "02": 30, "03": 35, "04": 37}
SET_LABELS = {"00": "초급", "01": "중급", "02": "상급", "03": "상급+", "04": "챌린지"}
LANE_NOTES = range(55, 64)  # table 0x5e8550: lane = 63 - note
SPECIAL_NOTES = frozenset((*range(43, 52), 54, 64, *range(67, 76)))  # filter 0xa29e0, object types 9/10
NOTE_CHANNELS = (1, 2, 3, 4)  # 0x8f6a5 and table 0x5e7830: one note manager (0xa08b0)
EVENT_CHANNELS = (6, 7)  # table 0x5e7830 too; their notes would get event 0xd9 (0xa2efe)
COUNTS = ("records", "taps", "holds", "skipped")
CONSTANTS = {"gimmick_id": 0, "note_action": 1, "wave_id": 0, "note_random_drop_color": 99, "auto_judge_type": 20}
FIELDS = ("id", "call_time", "note_type", "note_position", *CONSTANTS)
CHART_KEYS = ("live_difficulty_id", "live_notes", "live_wave_settings", "note_gimmicks", "stage_gimmick_dict")
STOCK_RANGES = {"gap": 141, "hold": 324, "first": 1999, "notes": 325}
STOCK_SOURCE = "stock SIFAS charts (3,433 files), measured 2026-12"  # where the built-in ranges come from
RISKS = ("same", "inhold", "holdsame", "holdboth", "gap", "short", "early", "many")
FORMAT = "elichika-sifac-charts"
MANIFEST = "charts.json"

NO_LIVE = "Choose the SIFAC live folder, its ZIP, one song PAC or one score PAC."
NO_CHARTS = "Choose the chart package folder or ZIP."
BAD_ARCHIVE = "This is not a SIFAC archive."
BAD_SCORE = "This is not a SIFAC score of that channel."
BAD_SONG = "A song code is four digits."
BAD_STOCK = "Choose the stock assets/stages folder."
NO_REPORT = "The report could not be written."

_HEADER = struct.Struct("<4s7I")
_RECORD = struct.Struct("<HH7I")
_SCORE_NAME = re.compile(r"score_(\d{4})_(\d{2})_(.+)_ch([1-7])\.scd")
_PAC_NAME = re.compile(r"(\d{4})\.pac")
_CHART_NAME = re.compile(r"(\d{4})/(\d{2})\.json")
_LIMIT = 256 << 20
_CHART_LIMIT = 8 << 20
_MAX_REASONS = 12
_RANK = {3: 0, 1: 1, 2: 2}
_KIND = {1: "tap", 2: "hold start", 3: "hold end"}


def _need(condition, message):
    if not condition:
        raise ValueError(message)


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _f32(value):
    """The nearest IEEE single, as the eboot's vcvtsi2ss / vmulss / vaddss / vdivss results are."""
    try:
        return struct.unpack("<f", struct.pack("<f", value))[0]
    except OverflowError:
        raise ValueError(BAD_SCORE) from None


# ---------------------------------------------------------------------------------------------------------------
# Source: archives and scores


def unwrap(data):
    """The bytes inside ``cmp\\0`` wrappers: codec tag, u32 packed size, u32 size, 5 property bytes, raw LZMA1."""
    while data[:4] == b"cmp\0":
        _need(len(data) >= 21, BAD_ARCHIVE)
        packed, size = struct.unpack_from("<II", data, 8)
        _need(packed >= 5 and 16 + packed <= len(data) and size <= _LIMIT, BAD_ARCHIVE)
        properties, dictionary = data[16], struct.unpack_from("<I", data, 17)[0]
        _need(properties < 225, BAD_ARCHIVE)
        filters = [{"id": lzma.FILTER_LZMA1, "dict_size": max(dictionary, 4096), "lc": properties % 9,
                    "lp": properties // 9 % 5, "pb": properties // 45}]
        try:
            data = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=filters).decompress(data[21:16 + packed], size)
        except (lzma.LZMAError, ValueError, EOFError):
            raise ValueError(BAD_ARCHIVE) from None
        _need(len(data) == size, BAD_ARCHIVE)
    return data


def archive_members(data):
    """{name: bytes} of an ``ARC\\0`` archive: u32 count at 8, offsets from 0x30, then name records (4-byte tag,
    16 bytes with the u16 name size at +10, name) each padded to 0x20; an offset points at u32 size, u32 data
    offset from there."""
    data = unwrap(data)
    _need(data[:4] == b"ARC\0" and len(data) >= 0x30, BAD_ARCHIVE)
    count = struct.unpack_from("<I", data, 8)[0]
    _need(0x30 + 4 * count <= len(data), BAD_ARCHIVE)
    offsets = struct.unpack_from(f"<{count}I", data, 0x30)
    position, members = -(-(0x30 + 4 * count) // 0x20) * 0x20, {}
    for offset in offsets:
        _need(position + 20 <= len(data) and offset + 8 <= len(data), BAD_ARCHIVE)
        size = struct.unpack_from("<H", data, position + 14)[0]
        try:
            name = data[position + 20:position + 20 + size].split(b"\0", 1)[0].decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(BAD_ARCHIVE) from None
        position = -(-(position + 20 + size) // 0x20) * 0x20
        length, start = struct.unpack_from("<II", data, offset)
        _need(offset + start + length <= len(data) and name not in members, BAD_ARCHIVE)
        members[name] = data[offset + start:offset + start + length]
    return members


def song_scores(data, code=None):
    """{code: {set: {channel: (member name, score bytes)}}} for the channel 1..7 scores of a song PAC or of a
    score PAC.

    The game asks for ``score_<music id>_<set>`` + ``_ch<n>`` (0xa8760), so with ``code`` only that song's scores
    count. Lyrics scores have no two-digit set and are not charts."""
    members = archive_members(data)
    if "score.pac" in members:
        members = archive_members(members["score.pac"])
    found = {}
    for name, value in members.items():
        match = _SCORE_NAME.fullmatch(name)
        if match and code in (None, match[1]):
            channels = found.setdefault(match[1], {}).setdefault(match[2], {})
            _need(int(match[4]) not in channels, BAD_ARCHIVE)
            channels[int(match[4])] = (name, unwrap(value))
    return found


def read_score(data, channel=1):
    """The header and records of the score of a channel: ``<4s7I`` magic ``Scor``, length, record count, tempo,
    division, lead (ms), X, channel; 32-byte ``<HH7I`` records from 64: index, kind, tick, a, b, c, d, e, f.
    Channel 1 carries the clock of its set (0x8f5c7), so it must have usable tempo rows."""
    _need(len(data) >= 64 and data[:4] == b"Scor", BAD_SCORE)
    _, length, count, _, division, lead, _, stated = _HEADER.unpack_from(data)
    _need(length == len(data) and 64 + 32 * count <= length and stated == channel, BAD_SCORE)
    _need(0 < division < 1 << 31 and lead < 1 << 31, BAD_SCORE)
    records = [_RECORD.unpack_from(data, 64 + 32 * index) for index in range(count)]
    tempos = [(record[2], record[3]) for record in records if record[1] == 2]
    if channel == 1:
        _need(tempos and all(tick < 1 << 31 and 0 < tempo < 1 << 31 for tick, tempo in tempos), BAD_SCORE)
    return {"channel": channel, "division": division, "lead": lead, "records": records, "tempos": tempos}


def tempo_segments(score):
    """0x38dbf0: one segment per kind 2 record in file order, (tick, end tick or 0 for the last, start us,
    us per tick as a single). The next start is trunc(single(us per tick x single(ticks)) + single(start))."""
    division, tempos, segments, start = score["division"], score["tempos"], [], 0
    for index, (tick, tempo) in enumerate(tempos):
        rate = _f32(_f32(tempo) / _f32(division))
        if index + 1 == len(tempos):
            segments.append((tick, 0, start, rate))
        else:
            following = tempos[index + 1][0]
            segments.append((tick, following, start, rate))
            start = int(_f32(_f32(rate * _f32(following - tick)) + _f32(start)))
    return segments


def tick_milliseconds(segments, tick):
    """0x38e030: trunc(((tick - seg.tick) x double(us per tick) + seg.us) / 1000.0 + 0.5) with the first segment
    that has tick <= the tick and (end == 0 or the tick < end); the first segment when none has."""
    chosen = segments[0]
    for segment in segments:
        if segment[0] <= tick and (segment[1] == 0 or tick < segment[1]):
            chosen = segment
            break
    return int(((tick - chosen[0]) * chosen[3] + chosen[2]) / 1000.0 + 0.5)


def exact_clock(score):
    """tick -> exact microseconds as a Fraction. A kind 2 record sets the tempo from its tick on; of two records on
    one tick the later one in the file counts; before the earliest tick its tempo counts."""
    latest = {}
    for tick, tempo in score["tempos"]:
        latest[tick] = tempo
    ticks = sorted(latest)
    rates, starts = [Fraction(latest[tick], score["division"]) for tick in ticks], [Fraction(0)]
    for index in range(1, len(ticks)):
        starts.append(starts[-1] + rates[index - 1] * (ticks[index] - ticks[index - 1]))

    def microseconds(tick):
        index = max(bisect.bisect_right(ticks, tick) - 1, 0)
        return starts[index] + rates[index] * (tick - ticks[index])
    return microseconds


def _signed(value):
    return value - (1 << 32) if value >= 1 << 31 else value


def source_notes(scores, note_side):
    """What the scores of one set must become: (notes, stats). ``scores`` is {channel: score} with channel 1 and
    the other note channels; every tick is timed with channel 1's tempo rows and lead (0x8f5c7, 0xa08c3), and
    the scores have one division.

    A note is a dict: channel, record (the record's own index field), position (its place in the channel's file),
    tick, note, gate, side, start (ms), end (ms, None for a tap), and start_exact / end_exact (the rational ms).
    ``stats`` counts records (kind 0), taps, holds and skipped numbers, as sums and per channel (``channels``),
    counts the notes of channels 2..4 (``skill``) and holds the largest eboot / rational difference. Raises
    ValueError for a chart that must not be converted."""
    first = scores[1]
    segments, exact, lead = tempo_segments(first), exact_clock(first), first["lead"]
    long_over = first["division"] // 4  # 0xa15cf..0xa1642: signed division; the division is positive here
    notes, skipped, channels, worst, differing = [], Counter(), {}, Fraction(0), 0
    for channel in sorted(scores):
        counts = channels[str(channel)] = dict.fromkeys(COUNTS, 0)
        for position, (index, kind, tick, number, velocity, gate, *_) in enumerate(scores[channel]["records"]):
            if kind != 0:
                continue
            where = f"channel {channel} record {index}"
            counts["records"] += 1
            if number not in SPECIAL_NOTES and number not in LANE_NOTES:
                skipped[number] += 1
                counts["skipped"] += 1
                continue
            _need(number in LANE_NOTES,
                  f"Note number {number} is a special object whose meaning is not known ({where}).")
            hold = _signed(gate) > long_over
            _need(not (hold and velocity == 1),
                  f"A long note with velocity 1 has a flag whose meaning is not known ({where}).")
            _need(tick < 1 << 31 and (not hold or tick + gate < 1 << 31), BAD_SCORE)
            note = {"channel": channel, "record": index, "position": position, "tick": tick, "note": number,
                    "gate": gate, "side": note_side[number], "end": None, "end_exact": None}
            for name, at in (("start", tick), ("end", tick + gate))[:2 if hold else 1]:
                rule, micro = tick_milliseconds(segments, at), exact(at)
                rational = math.floor(micro / 1000 + Fraction(1, 2))
                note[name], note[name + "_exact"] = lead + rule, lead + rational
                worst, differing = max(worst, abs(rule - micro / 1000)), differing + (rule != rational)
            counts["holds" if hold else "taps"] += 1
            notes.append(note)
    holds = sum(note["end"] is not None for note in notes)
    times = [time for note in notes for time in (note["start"], note["end"]) if time is not None]
    stats = {"lead": lead, "division": first["division"], "tempo_records": len(first["tempos"]),
             **{key: sum(counts[key] for counts in channels.values()) for key in COUNTS},
             "skipped_notes": {str(number): count for number, count in sorted(skipped.items())},
             "channels": channels, "skill": sum(note["channel"] != 1 for note in notes),
             "notes": len(notes) + holds, "first": min(times, default=None), "last": max(times, default=None),
             "max_rational_diff_ms": max((abs(note[name] - note[name + "_exact"]) for note in notes
                                          for name in ("start", "end") if note[name] is not None), default=0),
             "rational_diff_entries": differing, "max_rational_error_ms": round(float(worst), 3)}
    return notes, stats


def event_notes(score):
    """The kind 0 records of a channel 6 or 7 score that pass filter 0xa29e0, as (record, tick, note number): the
    game would send event 0xd9 for them (0xa2efe)."""
    return [(index, tick, number) for index, kind, tick, number, *_ in score["records"]
            if kind == 0 and (number in SPECIAL_NOTES or number in LANE_NOTES)]


def expected_entries(notes):
    """The live_notes the package must hold, as (call_time, side, type, note): type 1 tap, 2 hold start, 3 hold
    end, sorted by (call_time, side, hold end < tap < hold start, channel, place in the channel's file)."""
    entries = []
    for note in notes:
        if note["end"] is None:
            entries.append((note["start"], note["side"], 1, note))
        else:
            entries += [(note["start"], note["side"], 2, note), (note["end"], note["side"], 3, note)]
    return sorted(entries, key=lambda entry: (entry[0], entry[1], _RANK[entry[2]], entry[3]["channel"],
                                              entry[3]["position"]))


def risk_counts(notes, ranges=None):
    """The risk counts of the module docstring for one chart's source notes."""
    ranges = ranges or STOCK_RANGES
    entries = expected_entries(notes)
    holds = sorted((note["start"], note["end"], note["side"]) for note in notes if note["end"] is not None)
    counts = dict.fromkeys(RISKS, 0)
    counts["same"] = sum(count - 1 for count in Counter((time, side) for time, side, _, _ in entries).values())
    for side in (1, 2):
        mine, opened, following = [hold for hold in holds if hold[2] == side], [], 0
        for time, other, kind, _ in entries:
            if other != side or kind == 3:
                continue
            while following < len(mine) and mine[following][0] < time:
                opened.append(mine[following][1])
                following += 1
            opened = [end for end in opened if end > time]
            counts["inhold"] += bool(opened)
        times = [time for time, other, _, _ in entries if other == side]
        counts["gap"] += sum(0 < after - before < ranges["gap"] for before, after in zip(times, times[1:]))
    opened = []
    for start, end, side in holds:
        opened = [hold for hold in opened if hold[0] > start]
        if end > start:
            counts["holdsame"] += sum(other == side for _, other in opened)
            counts["holdboth"] += sum(other != side for _, other in opened)
            opened.append((end, side))
    counts["short"] = sum(end - start < ranges["hold"] for start, end, _ in holds)
    counts["early"] = int(bool(entries) and entries[0][0] < ranges["first"])
    counts["many"] = int(len(entries) > ranges["notes"])
    return counts


# ---------------------------------------------------------------------------------------------------------------
# Inputs: the live files and the chart package


def _file_sources(path):
    _need(path.stat().st_size <= _LIMIT, NO_LIVE)
    data = path.read_bytes()
    match = _PAC_NAME.fullmatch(path.name)
    return {code: (path.name, lambda: data) for code in song_scores(data, match and match[1])}


def live_sources(path):
    """{song code: (file name, loader of its bytes)} for a live folder (<code>/<code>.pac or <code>.pac), a ZIP
    of one (its member names may have / or \\ between the folders), a song PAC or a score PAC. A song PAC named
    <code>.pac is that song; any other single archive gives the songs its score names carry."""
    path = Path(path)
    try:
        if path.is_dir():
            found = {}
            for item in sorted(path.iterdir()):
                nested = item / f"{item.name}.pac"
                if re.fullmatch(r"\d{4}", item.name) and nested.is_file():
                    found[item.name] = (nested.name, nested.read_bytes)
                elif _PAC_NAME.fullmatch(item.name) and item.is_file():
                    found.setdefault(item.name[:4], (item.name, item.read_bytes))
            _need(found, NO_LIVE)
            return found
        _need(path.is_file(), NO_LIVE)
        with open(path, "rb") as stream:
            magic = stream.read(4)
        if magic in (b"ARC\0", b"cmp\0"):
            found = _file_sources(path)
            _need(found, NO_LIVE)
            return found
        _need(magic == b"PK\x03\x04", NO_LIVE)
        found = {}
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                parts = info.filename.replace("\\", "/").split("/")
                match = _PAC_NAME.fullmatch(parts[-1])
                if not match or info.is_dir() or info.file_size > _LIMIT:
                    continue
                nested = len(parts) > 1 and parts[-2] == match[1]
                if nested or match[1] not in found:
                    found[match[1]] = (parts[-1], lambda name=info.filename: _zip_member(path, name))
        _need(found, NO_LIVE)
        return found
    except (OSError, zipfile.BadZipFile):
        raise ValueError(NO_LIVE) from None


def _zip_member(path, name):
    with zipfile.ZipFile(path) as archive:
        return archive.read(name)


class Package:
    """The files of a chart package folder or ZIP, by their package path."""

    def __init__(self, path):
        self.path, self.files, self._archive = Path(path), {}, None
        try:
            if self.path.is_dir():
                for folder, _, names in os.walk(self.path):
                    for name in names:
                        item = Path(folder, name)
                        self.files[item.relative_to(self.path).as_posix()] = item.stat().st_size
            else:
                _need(self.path.is_file(), NO_CHARTS)
                self._archive = zipfile.ZipFile(self.path)
                for info in self._archive.infolist():
                    if not info.is_dir():
                        _need(info.filename not in self.files, NO_CHARTS)
                        self.files[info.filename] = info.file_size
        except (OSError, zipfile.BadZipFile):
            raise ValueError(NO_CHARTS) from None
        _need(MANIFEST in self.files, NO_CHARTS)

    def read(self, name, limit=_CHART_LIMIT):
        """The bytes of a file of the package, or None when it is missing, too large or unreadable."""
        if self.files.get(name, limit + 1) > limit:
            return None
        try:
            if self._archive:
                return self._archive.read(name)
            return (self.path / name).read_bytes()
        except (OSError, zipfile.BadZipFile, KeyError):
            return None

    def close(self):
        if self._archive:
            self._archive.close()


# The sides the program itself shows (1 left, 2 right): on the screen the notes are, from the left,
# 63 62 61 60 | 59 | 58 57 56 55 (lane places 0xcaf30, pad tables 0x5f5e00..), and the centre note 59 goes with the
# right hand as in the program's own six-button charts. Kept here on purpose, apart from the converter's table.
NOTE_SIDE = {55: 2, 56: 2, 57: 2, 58: 2, 59: 2, 60: 1, 61: 1, 62: 1, 63: 1}


def side_table(value):
    """{note number: side} of a manifest ``note_side``, or None when it is not the rule (NOTE_SIDE): keys 55..63,
    60..63 left (1), 55..58 and the centre 59 right (2)."""
    if not isinstance(value, dict) or sorted(value) != [str(number) for number in LANE_NOTES]:
        return None
    table = {int(key): side for key, side in value.items()}
    return table if all(_int(side) for side in table.values()) and table == NOTE_SIDE else None


# ---------------------------------------------------------------------------------------------------------------
# Comparison


def _where(note, kind):
    time = note["end"] if kind == 3 else note["start"]
    exact = note["end_exact"] if kind == 3 else note["start_exact"]
    return (f"source channel {note['channel']} record {note['record']} (tick {note['tick']}, "
            f"note {note['note']}, gate {note['gate']}): "
            f"{_KIND[kind]} at {time} on side {note['side']}, rational {exact}")


def compare_notes(live_notes, notes):
    """The differences between a chart's live_notes and the source notes, as reasons that begin with their
    class: format, constant, id, order, count, side, type, time, hold-end, extra, missing."""
    reasons = []
    if not isinstance(live_notes, list) or not live_notes:
        return ["format: live_notes is not a list with notes"]
    for index, item in enumerate(live_notes):
        if not isinstance(item, dict) or sorted(item) != sorted(FIELDS) or not all(_int(item[key]) for key in FIELDS):
            return [f"format: live_notes[{index}] does not have the nine integer fields"]
    for key, value in CONSTANTS.items():
        wrong = [item for item in live_notes if item[key] != value]
        if wrong:
            reasons.append(f"constant: {key} is not {value} in {len(wrong)} notes "
                           f"(first: id {wrong[0]['id']} has {wrong[0][key]})")
    for key, allowed in (("note_type", (1, 2, 3)), ("note_position", (1, 2))):
        wrong = [item for item in live_notes if item[key] not in allowed]
        if wrong:
            return reasons + [f"constant: {key} {wrong[0][key]} in id {wrong[0]['id']} "
                              f"({len(wrong)} notes) is not one of {allowed}"]
    wrong = [(index, item) for index, item in enumerate(live_notes) if item["id"] != index + 1]
    if wrong:
        reasons.append(f"id: ids are not 1..{len(live_notes)} (position {wrong[0][0] + 1} has id {wrong[0][1]['id']})")
    for before, after in zip(live_notes, live_notes[1:]):
        if after["call_time"] < before["call_time"]:
            reasons.append(f"order: call_time is not sorted ({after['call_time']} follows {before['call_time']} "
                           f"at id {after['id']})")
            break

    wanted = expected_entries(notes)
    kinds = Counter(item["note_type"] for item in live_notes)
    taps, holds = sum(kind == 1 for *_, kind, _ in wanted), sum(kind == 2 for *_, kind, _ in wanted)
    if (kinds[1], kinds[2], kinds[3]) != (taps, holds, holds):
        reasons.append(f"count: the chart has {kinds[1]} taps, {kinds[2]} hold starts and {kinds[3]} hold ends; "
                       f"the source has {taps} taps and {holds} long notes")

    # Entries with the same (call_time, side, type) are paired off first; what is left on both sides is then
    # paired by what it most likely is: the same side and type at another time within 100 ms (the nearest first),
    # then the other side at the same time, then another type. So a chart note is on the wrong side only when no
    # source note of its own side and type is left within 100 ms: wrong times alone are never named wrong sides.
    missing, spare = {}, []
    for time, side, kind, note in wanted:
        missing.setdefault((time, side, kind), []).append(note)
    for item in live_notes:
        key = (item["call_time"], item["note_position"], item["note_type"])
        if missing.get(key):
            missing[key].pop(0)
        else:
            spare.append((key, item))
    equal = not spare and not any(missing.values())

    def paired(candidates, item, describe):
        for key in candidates:
            if missing.get(key):
                reasons.append(describe(item, missing[key].pop(0), key))
                return True
        return False

    def side_reason(item, note, key):
        return (f"side: id {item['id']} ({_KIND[key[2]]} at {item['call_time']}) is on side {item['note_position']}; "
                f"{_where(note, key[2])}")

    def type_reason(item, note, key):
        return f"type: id {item['id']} at {item['call_time']} is a {_KIND[item['note_type']]}; {_where(note, key[2])}"

    def time_reason(item, note, key):
        if key[2] == 3:
            return f"hold-end: id {item['id']} ends a hold at {item['call_time']}; {_where(note, 3)}"
        return f"time: id {item['id']} ({_KIND[key[2]]}) has call_time {item['call_time']}; {_where(note, key[2])}"

    spare = [(key, item) for key, item in spare
             if not paired([(key[0] + sign * delta, key[1], key[2]) for delta in range(1, 101) for sign in (-1, 1)],
                           item, time_reason)]
    spare = [(key, item) for key, item in spare if not paired([(key[0], 3 - key[1], key[2])], item, side_reason)]
    spare = [(key, item) for key, item in spare
             if not paired([(key[0], key[1], kind) for kind in (1, 2, 3) if kind != key[2]], item, type_reason)]
    for key, item in spare:
        if key[2] == 3:
            reasons.append(f"hold-end: id {item['id']} (call_time {key[0]}, side {key[1]}) is the end of no "
                           f"source long note")
        else:
            reasons.append(f"extra: id {item['id']} ({_KIND[key[2]]} at {key[0]}, side {key[1]}) has no source note")
    for key, group in missing.items():
        reasons += [f"missing: no chart note for {_where(note, key[2])}" for note in group]

    if equal:
        # Same entries: now the order of the list and the place of every hold end.
        got = [(item["call_time"], item["note_position"], item["note_type"]) for item in live_notes]
        if got != [entry[:3] for entry in wanted] and not any(reason.startswith("order:") for reason in reasons):
            index = next(index for index, entry in enumerate(wanted) if got[index] != entry[:3])
            reasons.append(f"order: id {live_notes[index]['id']} is not in the order call_time, side, "
                           f"hold end < tap < hold start")
        pending, opened = {}, {1: Counter(), 2: Counter()}
        for time, side, kind, note in wanted:
            if kind == 2:
                pending.setdefault((time, side), []).append(note["end"])
        for item in live_notes:
            time, side = item["call_time"], item["note_position"]
            if item["note_type"] == 2:
                opened[side][pending[time, side].pop(0)] += 1
            elif item["note_type"] == 3:
                if not opened[side][time]:
                    reasons.append(f"hold-end: id {item['id']} (call_time {time}, side {side}) comes before the "
                                   f"start of the long note it ends")
                    break
                opened[side][time] -= 1
    return reasons


def _tempo_difference(mine, first):
    """Where the tempo rows of a channel stop being channel 1's, for a reason."""
    for index, (row, other) in enumerate(zip(mine, first)):
        if row != other:
            return (f"row {index + 1} is tick {row[0]} tempo {row[1]}, channel 1 has tick {other[0]} "
                    f"tempo {other[1]}")
    return f"{len(mine)} rows, channel 1 has {len(first)}"


def check_chart(files, entry, chart_data, note_side, ranges=None):
    """One song and set: the report row with ``result`` and ``reasons``. ``files`` is {channel: (member name,
    score bytes)} of the set, with channel 1; ``entry`` is the manifest's chart entry and ``chart_data`` the chart
    file's bytes, both None when the package has no chart for the set."""
    row = {"score": files[1][0], "score_sha256": _sha256(files[1][1]), "result": "FAIL", "reasons": []}
    reasons = row["reasons"]
    refused = " The package must not have this chart." if entry else ""
    scores = {}
    for channel in NOTE_CHANNELS:
        if channel not in files:
            reasons.append(f"source: the channel {channel} score is missing; the game loads the notes of "
                           f"channels 1 to 4.{refused}")
            continue
        try:
            scores[channel] = read_score(files[channel][1], channel)
        except ValueError as error:
            reasons.append(f"source: channel {channel}: {error}")
    for channel in EVENT_CHANNELS:
        try:
            found = event_notes(read_score(files[channel][1], channel)) if channel in files else ()
        except ValueError as error:
            reasons.append(f"source: channel {channel}: {error}")
            continue
        if found:
            index, tick, number = found[0]
            reasons.append(f"source: channel {channel} record {index} (tick {tick}, note {number}) passes the note "
                           f"filter ({len(found)} such records); what a channel {channel} note means is not "
                           f"known.{refused}")
    if reasons:
        return row
    first = scores[1]
    for channel in NOTE_CHANNELS[1:]:
        score = scores[channel]
        if score["division"] != first["division"]:
            reasons.append(f"source: channel {channel} has division {score['division']}, channel 1 has "
                           f"{first['division']}; the ticks are not one unit, nothing is compared")
        if score["tempos"] != first["tempos"]:
            reasons.append(f"source: channel {channel} has other tempo rows than channel 1 "
                           f"({_tempo_difference(score['tempos'], first['tempos'])}); the notes are timed by "
                           f"channel 1")
        if score["lead"] != first["lead"]:
            reasons.append(f"source: channel {channel} has lead {score['lead']}, channel 1 has {first['lead']}; "
                           f"the notes are timed by channel 1")
    if any(score["division"] != first["division"] for score in scores.values()):
        return row
    try:
        notes, stats = source_notes(scores, note_side)
    except ValueError as error:
        reasons.append(f"source: {error}{refused}")
        return row
    for channel in NOTE_CHANNELS:
        stats["channels"][str(channel)] = {"score": files[channel][0], "sha256": _sha256(files[channel][1]),
                                           **stats["channels"][str(channel)]}
    row.update(stats, risks=risk_counts(notes, ranges))
    if stats["max_rational_diff_ms"] > 1:
        reasons.append(f"time: the eboot rule is {stats['max_rational_diff_ms']} ms from the rational time")
    if not notes:
        reasons.append(f"source: the scores have no note{refused}")
        return row
    if entry is None:
        reasons.append("missing: the package has no chart for this set")
        return row
    if chart_data is None:
        reasons.append("missing: the chart file is not in the package")
        return row
    row["chart_sha256"] = _sha256(chart_data)
    try:
        chart = json.loads(chart_data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        reasons.append("format: the chart file is not UTF-8 JSON")
        return row
    if not isinstance(chart, dict) or sorted(chart) != sorted(CHART_KEYS):
        reasons.append("format: the chart does not have exactly the five stage keys")
        return row
    if (json.dumps(chart, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8") != chart_data:
        reasons.append("format: the chart file is not compact JSON followed by one newline")
    if not _int(chart["live_difficulty_id"]) or chart["live_difficulty_id"] != 0:
        reasons.append("constant: live_difficulty_id is not 0")
    for key, name in (("live_wave_settings", "wave"), ("note_gimmicks", "gimmick"), ("stage_gimmick_dict", "gimmick")):
        if chart[key] != [] or not isinstance(chart[key], list):
            reasons.append(f"{name}: {key} is not []")
    reasons += compare_notes(chart["live_notes"], notes)

    # The manifest entry against the source and the package.
    live_notes = chart["live_notes"]
    formed = not any(reason.startswith("format: live_notes") for reason in reasons)
    kinds = Counter(item["note_type"] for item in live_notes) if formed else {}
    for key, value in (("score", row["score"]), ("score_sha256", row["score_sha256"]),
                       ("sha256", row["chart_sha256"]), ("lead", stats["lead"]), ("records", stats["records"]),
                       ("skipped", stats["skipped"])):
        if entry.get(key) != value or isinstance(entry.get(key), bool):
            reasons.append(f"manifest: {key} is {entry.get(key)!r}, not {value!r}")
    for key, source, package in (("taps", stats["taps"], kinds.get(1, 0)), ("holds", stats["holds"], kinds.get(2, 0)),
                                 ("notes", stats["notes"], len(live_notes) if formed else 0),
                                 ("first", stats["first"], live_notes[0]["call_time"] if formed else None),
                                 ("last", stats["last"], live_notes[-1]["call_time"] if formed else None)):
        if entry.get(key) != source or isinstance(entry.get(key), bool) or formed and entry.get(key) != package:
            reasons.append(f"manifest: {key} is {entry.get(key)!r}; the source gives {source}"
                           + (f", the chart {package}" if formed else ""))
    stated = entry.get("channels")
    if (not isinstance(stated, dict) or sorted(stated) != sorted(stats["channels"])
            or not all(isinstance(value, dict) for value in stated.values())):
        reasons.append(f"manifest: channels does not list the channels {', '.join(stats['channels'])}, each with "
                       f"score, sha256, {', '.join(COUNTS)}")
    else:
        for channel, wanted in stats["channels"].items():
            for key, value in wanted.items():
                if stated[channel].get(key) != value or isinstance(stated[channel].get(key), bool):
                    reasons.append(f"manifest: channels {channel} {key} is {stated[channel].get(key)!r}, "
                                   f"not {value!r}")
    if len(reasons) > _MAX_REASONS:
        reasons[_MAX_REASONS:] = [f"... and {len(reasons) - _MAX_REASONS} more"]
    row["result"] = "FAIL" if reasons else "OK"
    return row


def stock_ranges(folder):
    """The stock extremes over the *.json stage files of a folder, for notes of type 1..3: smallest same-side gap
    above 0, shortest hold (a type 2 and the next type 3 of its side), earliest first note, most notes."""
    values = {"gap": [], "hold": [], "first": [], "notes": []}
    try:
        paths = sorted(Path(folder).glob("*.json"))
    except OSError:
        paths = []
    for path in paths:
        try:
            notes = [(item["call_time"], item["note_position"], item["note_type"])
                     for item in json.loads(path.read_bytes())["live_notes"] if item["note_type"] in (1, 2, 3)]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if not notes or not all(_int(value) for note in notes for value in note):
            continue
        values["first"].append(notes[0][0])
        values["notes"].append(len(notes))
        for side in (1, 2):
            mine = [(time, kind) for time, other, kind in notes if other == side]
            values["gap"] += [after[0] - before[0] for before, after in zip(mine, mine[1:]) if after[0] > before[0]]
            values["hold"] += [after[0] - before[0] for before, after in zip(mine, mine[1:])
                               if before[1] == 2 and after[1] == 3]
    _need(all(values.values()), BAD_STOCK)
    return {"gap": min(values["gap"]), "hold": min(values["hold"]), "first": min(values["first"]),
            "notes": max(values["notes"]), "files": len(values["first"])}


def check_package(live, charts, songs=None, stock=None):
    """The whole report (a JSON-ready dict) for a live source and a chart package. ``result`` is "OK" only when
    nothing differs; ``failures`` lists every reason as "<code>/<set>: reason"."""
    songs = sorted(set(songs or ()))
    _need(all(re.fullmatch(r"\d{4}", code) for code in songs), BAD_SONG)
    ranges = dict(STOCK_RANGES, source=STOCK_SOURCE)
    if stock:
        ranges = dict(stock_ranges(stock), source=str(stock))
    sources = live_sources(live)
    package = Package(charts)
    try:
        return _check(sources, package, songs, ranges, str(live), str(charts))
    finally:
        package.close()


def _check(sources, package, songs, ranges, live, charts):
    report = {"tool": "sifac_chart_check", "version": VERSION, "result": "FAIL", "live": live, "charts": charts,
              "stock_ranges": ranges, "manifest": {}, "requested": songs, "failures": [], "songs": {},
              "unchecked": [], "totals": {}}
    failures = report["failures"]
    data = package.read(MANIFEST, _LIMIT)
    try:
        manifest = json.loads(data.decode("utf-8"))
        _need(isinstance(manifest, dict) and isinstance(manifest.get("songs"), dict), "")
        _need(all(isinstance(song, dict) and isinstance(song.get("charts"), dict) and
                  all(isinstance(entry, dict) for entry in song["charts"].values())
                  for song in manifest["songs"].values()), "")
    except (AttributeError, UnicodeDecodeError, ValueError, RecursionError):
        failures.append(f"{MANIFEST}: format: not a chart package manifest")
        return report
    report["manifest"] = {"sha256": _sha256(data), "schema": manifest.get("schema"), "format": manifest.get("format"),
                          "converter": manifest.get("converter"), "note_side": manifest.get("note_side")}
    if manifest.get("schema") != 1 or manifest.get("format") != FORMAT or not _int(manifest.get("converter")):
        failures.append(f"{MANIFEST}: manifest: schema, format or converter is not 1, {FORMAT!r}, a number")
    note_side = side_table(manifest.get("note_side"))
    if note_side is None:
        failures.append(f"{MANIFEST}: side: note_side is not 60..63 -> 1 (left) and 55..59 -> 2 (right)")
        return report

    listed = manifest["songs"]
    chosen = songs or sorted(set(sources) | set(listed))
    report["unchecked"] = sorted(set(listed) - set(chosen))
    used = {MANIFEST}
    for code in chosen:
        song = report["songs"][code] = {"result": "FAIL", "source": None, "reasons": [], "sets": {}}
        entries = listed.get(code, {}).get("charts", {})
        used.update(f"{code}/{name}.json" for name in entries)
        scores = {}
        if code in sources:
            name, load = sources[code]
            try:
                raw = load()
                song["source"] = {"file": name, "sha256": _sha256(raw)}
                scores = song_scores(raw, code).get(code, {})
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                song["reasons"].append("source: the song's archive cannot be read")
        present = [name for name in SETS if 1 in scores.get(name, ())]  # a set is its channel 1 score (0x8f6a5)
        if code not in sources:
            song["reasons"].append("source: the live files do not have this song")
        elif not song["reasons"] and len(present) < len(SETS) and (songs or code not in listed):
            # A song without the five sets is not converted; it only fails when it was asked for or is packed.
            if not songs:
                del report["songs"][code]
                continue
            song["reasons"].append(f"source: the song has only the sets {', '.join(present) or 'none'} of 00..04")
        if code in listed and song["source"]:
            stated = listed[code].get("source")
            stated = stated if isinstance(stated, dict) else {}
            if stated.get("sha256") != song["source"]["sha256"]:
                song["reasons"].append(f"manifest: source sha256 is {stated.get('sha256')!r}, "
                                       f"not {song['source']['sha256']!r}")
            if not isinstance(stated.get("file"), str) or Path(stated["file"]).name != song["source"]["file"]:
                song["reasons"].append(f"manifest: source file is {stated.get('file')!r}, "
                                       f"not {song['source']['file']!r}")
        for name in sorted(set(entries) - set(present)) if song["source"] and code in sources else ():
            song["reasons"].append(f"extra: the package has a chart for set {name}, which the source does not have"
                                   if name in SETS else f"extra: set {name} is not one of 00..04")
        for name in present:
            entry = entries.get(name)
            path = f"{code}/{name}.json"
            row = check_chart(scores[name], entry, package.read(path) if entry else None, note_side, ranges)
            if entry is not None:
                row["file"] = path
                for key, value in (("type", SETS[name]), ("file", path)):
                    if entry.get(key) != value or isinstance(entry.get(key), bool):
                        row["reasons"].append(f"manifest: {key} is {entry.get(key)!r}, not {value!r}")
                        row["result"] = "FAIL"
            row["type"] = SETS[name]
            song["sets"][name] = row
        if code not in listed and not song["reasons"]:
            song["reasons"].append("missing: the package does not have this song")
        failures += [f"{code}: {reason}" for reason in song["reasons"]]
        if code in listed:
            failures += [f"{code}/{name}: {reason}" for name, row in song["sets"].items() for reason in row["reasons"]]
        if not song["reasons"] and all(row["result"] == "OK" for row in song["sets"].values()):
            song["result"] = "OK"
    for name in sorted(set(package.files) - used):
        match = _CHART_NAME.fullmatch(name)
        if not match or match[1] not in report["unchecked"]:
            failures.append(f"{name}: extra: the file is not listed in {MANIFEST}")
    if not report["songs"]:
        failures.append("nothing: no song was compared")

    for name in SETS:
        rows = [song["sets"][name] for song in report["songs"].values() if name in song["sets"]]
        total = {"charts": len(rows), "ok": sum(row["result"] == "OK" for row in rows)}
        for key in (*COUNTS, "skill", "notes", "rational_diff_entries"):
            total[key] = sum(row.get(key, 0) for row in rows)
        total["channels"] = {str(channel): {key: sum(row.get("channels", {}).get(str(channel), {}).get(key, 0)
                                                     for row in rows) for key in COUNTS}
                             for channel in NOTE_CHANNELS}
        for key in ("max_rational_diff_ms", "max_rational_error_ms"):
            total[key] = max((row.get(key, 0) for row in rows), default=0)
        total["risks"] = {key: sum(row.get("risks", {}).get(key, 0) for row in rows) for key in RISKS}
        report["totals"][name] = total
    report["result"] = "FAIL" if failures else "OK"
    return report


# ---------------------------------------------------------------------------------------------------------------
# Output


def _table(head, rows):
    lines = ["| " + " | ".join(head) + " |",
             "|" + "|".join("---" if index < 2 else "--:" for index in range(len(head))) + "|"]
    return lines + ["| " + " | ".join("" if cell is None else str(cell) for cell in row) + " |" for row in rows]


def markdown(report):
    """The Korean report: legend, totals per difficulty, one row per song and set, then the reasons."""
    ranges, manifest = report["stock_ranges"], report["manifest"]
    charts = sum(total["charts"] for total in report["totals"].values())
    passed = sum(total["ok"] for total in report["totals"].values())
    side = side_table(manifest.get("note_side"))
    lines = ["# SIFAC 원본 채보 대조 결과", "",
             f"- 결과: **{report['result']}** (곡 {len(report['songs'])}개, 채보 {charts}개 중 {passed}개 일치, "
             f"불일치 사유 {len(report['failures'])}건)",
             f"- 검사 도구 sifac_chart_check 버전 {report['version']}, 변환기 버전 {manifest.get('converter')}"]
    if side:
        left = [number for number in LANE_NOTES if side[number] == 1]
        right = [number for number in LANE_NOTES if side[number] == 2]
        lines.append(f"- 노트 번호 {left[0]}~{left[-1]} → 왼쪽(1), {right[0]}~{right[-1]} → 오른쪽(2)")
    lines += ["", "## 범례", "",
              "- 원본: 원본 채보(채널 1~4)의 노트 기록 수. 탭 + 롱 + 제외와 같아야 한다.",
              "- 탭 / 롱: 탭 노트 수 / 롱노트 수(원본 gate가 division/4보다 큰 노트). 제외: 게임이 읽지 않는 노트 번호"
              "(0 등)라서 원본 게임에서도 노트가 아닌 기록.",
              "- 스킬: 원작에서 스킬 구간에 나오는 노트(채널 2~4). 원작에서도 모든 플레이어에게 보이고 판정되는 "
              "일반 노트라 채보에 포함. 탭 + 롱 가운데 이 노트의 수이다.",
              "- 노트: SIFAS 채보의 노트 수 = 탭 + 롱 × 2 (롱은 시작과 끝 두 개).",
              "- 처음 / 끝: 첫 노트와 마지막 노트의 시각(ms, 음원 시작 기준).",
              "- 오차: eboot 계산식 시각과 정확한 분수 계산 시각의 최대 차이(ms). 1 이하여야 한다. "
              "채보의 시각은 eboot 계산식과 완전히 같아야 OK.",
              "- 아래는 오류가 아닌 참고 수치(왼쪽·오른쪽 두 줄로 합치면서 생기는 것):",
              "  - 겹침: 같은 시각·같은 쪽에 먼저 나온 노트가 있는 노트 수.",
              "  - 롱중: 같은 쪽 롱노트가 눌려 있는 도중에 시작하는 탭·롱 시작 수.",
              "  - 롱겹: 같은 쪽에서 구간이 겹치는 롱노트 쌍 수.",
              "  - 양롱: 왼쪽 롱과 오른쪽 롱의 구간이 겹치는 쌍 수.",
              f"  - 간격: 같은 쪽에서 이어지는 두 노트의 간격이 0보다 크고 {ranges['gap']}ms보다 짧은 곳의 수.",
              f"  - 짧롱: 길이가 {ranges['hold']}ms보다 짧은 롱노트 수.",
              f"  - 이른: 첫 노트가 {ranges['first']}ms보다 빠른 채보 수. 많음: 노트가 {ranges['notes']}개보다 많은 채보 수.",
              f"  - 기준값 {ranges['gap']} / {ranges['hold']} / {ranges['first']} / {ranges['notes']}: SIFAS 기본 채보의 "
              "가장 짧은 같은 쪽 간격, 가장 짧은 롱노트, 가장 이른 첫 노트, 가장 많은 노트 수.", "",
              "## 난이도별 합계", ""]
    risk_head = ["겹침", "롱중", "롱겹", "양롱", "간격", "짧롱", "이른", "많음"]
    rows = []
    for name, total in report["totals"].items():
        rows.append([SET_LABELS[name], name, total["charts"], total["ok"], total["records"], total["taps"],
                     total["holds"], total["skipped"], total["skill"], total["notes"],
                     total["max_rational_diff_ms"], *(total["risks"][key] for key in RISKS)])
    lines += _table(["난이도", "세트", "채보", "일치", "원본", "탭", "롱", "제외", "스킬", "노트", "오차", *risk_head],
                    rows)
    lines += ["", "## 곡별", ""]
    rows = []
    for code, song in report["songs"].items():
        for name, row in song["sets"].items():
            risks = row.get("risks", {})
            rows.append([code, SET_LABELS[name], row["result"], row.get("records"), row.get("taps"),
                         row.get("holds"), row.get("skipped"), row.get("skill"), row.get("notes"),
                         row.get("first"), row.get("last"), row.get("max_rational_diff_ms"),
                         *(risks.get(key) for key in RISKS)])
        if not song["sets"]:
            rows.append([code, "-", song["result"]] + [None] * 17)
    lines += _table(["곡", "난이도", "결과", "원본", "탭", "롱", "제외", "스킬", "노트", "처음", "끝", "오차",
                     *risk_head], rows)
    if report["failures"]:
        lines += ["", "## 불일치 사유", ""] + [f"- `{reason}`" for reason in report["failures"]]
    if report["unchecked"]:
        lines += ["", f"검사하지 않은 곡(--song으로 제외): {', '.join(report['unchecked'])}"]
    return "\n".join(lines) + "\n"


def _write(path, text):
    """Write a report file as UTF-8, making its folder when it is not there."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Compare a SIFAC chart package with the original SIFAC charts.")
    parser.add_argument("--live", required=True, help="live folder, live ZIP, one <code>.pac or one score.pac")
    parser.add_argument("--charts", required=True, help="chart package folder or ZIP")
    parser.add_argument("--song", action="append", nargs="+", default=[], metavar="CODE")
    parser.add_argument("--report", help="write the whole result as JSON")
    parser.add_argument("--markdown", help="write the Korean table")
    parser.add_argument("--stock", help="stock assets/stages folder to measure the stock ranges on")
    options = parser.parse_args(arguments)
    try:
        report = check_package(options.live, options.charts, [code for group in options.song for code in group],
                               options.stock)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    for reason in report["failures"]:
        print(reason)
    charts = sum(total["charts"] for total in report["totals"].values())
    passed = sum(total["ok"] for total in report["totals"].values())
    worst = max((total["max_rational_diff_ms"] for total in report["totals"].values()), default=0)
    print(f"{report['result']}: {len(report['songs'])} songs, {passed} of {charts} charts equal the source, "
          f"{len(report['failures'])} reasons, eboot rule within {worst} ms of the rational time")
    # The result is on the screen before a file is written: a file that cannot be written does not hide it.
    try:
        if options.report:
            _write(options.report, json.dumps(report, ensure_ascii=False, indent=1) + "\n")
        if options.markdown:
            _write(options.markdown, markdown(report))
    except (OSError, UnicodeError) as error:
        print(f"{NO_REPORT}\n{error}", file=sys.stderr)
        return 1
    return 0 if report["result"] == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
