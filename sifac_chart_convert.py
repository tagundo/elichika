#!/usr/bin/env python3
"""Turn the arcade charts of the original SIFAC song archives into SIFAS charts.

Every rule below is the rule of the SIFAC PS4 program (CUSA24620 eboot.bin), with the address it was read at.
docs/sifac_charts.ko.md gives these rules and addresses for users. Nothing is guessed: what the program was
not read to do is refused, and nothing is merged, moved or dropped.

Source
  live/<code>/<code>.pac is an ``ARC\\0`` archive. Its member score.pac is another one, and that holds
  score_<code>_<set>_<token>_ch<1..7>.scd (0xa8760: "score_%04d_%02d" from the live row's music and chart
  columns, then "_ch%d"). An archive or a member can be wrapped: ``cmp\\0``, a codec tag (lzma or zlib), the
  packed size, the size, then the packed bytes (lzma: 5 property bytes and a raw LZMA1 stream).
  An SCD is ``Scor``, file length, record count, tempo, division, lead (ms), X and channel as ``<4s7I``, and from
  byte 64 the records of 32 bytes, ``<HH7I``: index, kind, tick, a, b, c, d, e, f.

Chart sets (0xc04540, 0xc086d0, live row +0x14)
  00..04 are AC EASY, NORMAL, HARD, EXTREME and CHALLENGE, the nine-button arcade charts. They become the SIFAS
  types 10, 20, 30, 35 and 37. 10..13 are the home version's own four-button and six-button charts and are not
  converted. No other set exists in the program or in the files.

Notes
  1. A note is a kind 0 record of channel 1, 2, 3 or 4: a = note number, b = velocity, c = gate in ticks. The
     game loads the channel 1 score (0x8f6a5) and then the channels of the table 0x5e7830, which are 2, 3, 4, 6
     and 7, into one and the same note manager (0xa08b0). The track builder 0xabac0 is only ever called with
     flags 1 (0xa08ef, 0xa0911, 0x98b07, 0x98fd7), which takes kind 0 alone; kind 3 and 4 records are never
     loaded and kind 2 is the tempo. A note of channel 2, 3 or 4 is a note like any other, for every player:
     the track builder keeps with each record the score it is of (0xabc21), the one build loop takes the
     channel and the division from the header of that score (0xa13a4, 0xa13ac) and then goes through the same
     filter, lane table and long rule whatever the channel; the spawn (0xa2a10), the view (0xc7517) and the
     judge do not read the channel, and the note counter (0xa94f0) counts every note. The skill system only
     adds bonus flags to some of these notes while the game runs (0xa1df0). So the rules 2 to 5 hold for the
     records of all four channels alike, and a set that lacks its channel 2, 3 or 4 score is refused: the game
     loads them all. The channel of a score is the one its header says (0x38df20), and a score whose header
     does not say the channel of its name is refused.
  2. The filter 0xa29e0 keeps the note numbers 43..51, 54..64 and 67..75 (bit note - 43 of 0x1ff3ff9ff). Any
     other number, 0 included, never becomes a note: it is skipped and counted. The table 0x5e8550 gives
     lane = 63 - note for 55..63. The numbers 54, 64, 43..51 and 67..75 make objects of type 9 and 10 (0xa164d),
     which no chart has and which were not read: a chart with one is refused.
  3. The velocity is read once (0xa16a1), on a long note, and only compared with 1, which sets the flag
     0x100000. No chart has it and the flag was not read: a long note of velocity 1 is refused. Every other
     value, 97 and 100 alike, changes nothing and is ignored.
  4. A note is long when gate > division / 4 (0xa1690, signed whole division 0xa15cf..0xa1642: 120 for 480).
     Gates 0, 60, 80 and 120 are taps. The gate is compared as a signed 32-bit number, so a gate of 0x80000000
     or more is below zero there and its note is a tap; no file has one. The division is that of the score the
     record is of (0xa13ac); every file has 480.
  5. Time. 0x38dbf0 makes one tempo segment of each kind 2 record (a = microseconds per quarter) in the order
     of the file: usPerTick = f32(f32(tempo) / f32(division)), and the next segment starts at
     us = int(f32(f32(usPerTick x f32(nextTick - tick)) + f32(us))). The header tempo is not read. 0x38e030 takes
     the first segment with start <= tick and (end == 0 or tick < end), the first of all when none has it, and
     ms = trunc(((tick - start) x float64(usPerTick) + us) / 1000.0 + 0.5). The last segment has end 0. Of two
     rows on one tick the second one counts (0450, 1470 and 1510 have such rows); only at tick 0 the first one
     would, its end being 0, and no file has that or a tick before its first row.
     The clock (0x8f5dd..0x8f605) is the audio position less 1000 x the lead of the channel 1 header (+0x14,
     0xabaa0), so a note is at lead + ms(tick) of the audio, and a long note ends at lead + ms(tick + gate)
     (0x9e93b, 0xa18d0). The ported SIFAS audio is the whole SIFAC stream and SIFAS adds nothing, so that time
     is the call_time.
     There is one clock for the notes of all channels. It is built on the channel 1 score ([game+0x1d40],
     0x8f5c7), and 0xa08b0 takes the lead only from the score whose header says channel 1 (0xa08c3). So the
     tempo rows, the division of the time and the lead are those of the same set's channel 1 score for the
     notes of the channels 2, 3 and 4 too; what the other scores hold of these is not read for the time. In
     every file the channel 2, 3 and 4 scores have the tempo rows, the lead and the division of their channel 1
     score. A set in which one of them differs is refused: no file shows what the game makes of that, and a
     chart of it would rest on the guess that the difference means nothing.
  6. Channel 5 holds the skill sections (0x98a98), not notes, and is not read. Channels 6 and 7 hold no kind 0
     record in any file. For a note of theirs the game raises the event 0xd9 (0xa2efe), which was not read: a
     chart whose channel 6 or 7 has a kind 0 record that the filter keeps is refused. A set without a channel
     5, 6 or 7 score is converted.
  7. Nothing else of a record or of the header is a rule: the header's X (+0x18) has no reader (its getter
     0x38def0 is never called), the note path does not read the record fields d, e and f, and the marks of
     notes at one time are worked out by the game when it loads (0xa1838..0xa1c92), not stored.

SIFAS chart
  A tap is one note of type 1; a long note is a note of type 2 at its start and one of type 3 at its end, on the
  same side. NOTE_SIDE gives the side (1 left, 2 right) of a note number. On the screen the nine buttons are,
  from the left, the notes 63 62 61 60 | 59 | 58 57 56 55 (lanes 0..8): the places of the lanes in 0xcaf30 (lane 1
  at the left end and lane 7 at the right end of the six-button arcs, lanes 0 and 8 on the outer places) and the
  pad tables 0x5f5e00.. (L2, L1, left, down for the lanes 0..3; cross, circle, R1, R2 for the lanes 5..8) agree.
  So 60..63 are left and 55..58 are right. The centre lane (note 59) is right: in the program's own six-button
  charts (sets 12 and 13, record for record the arcade charts 03 and 04) note 59 is kept in 4,568 places and
  goes to a button of the right hand (56..58) in 4,526 of them, to note 58 itself in 4,436, and to a left-hand
  button in 42. These are the channel 1 scores of all songs whose two charts pair up record for record.
  Every note has gimmick_id 0, note_action 1, wave_id 0, note_random_drop_color 99 and auto_judge_type 20.
  The notes are sorted by (call_time, side, rank, channel, place in the channel's file) with rank 0 for the end
  of a long note, 1 for a tap and 2 for a start, and numbered from 1. There are no appeal chances, note effects
  or stage effects: the source has none. Every note the filter keeps gives exactly one tap or one long note.

Chart package
  charts.json and <code>/<set>.json, in a folder or at the top of a ZIP. The same input always gives the
  same bytes. charts.json has for every chart the numbers of its records, taps, long notes and skipped records,
  added up over the channels 1 to 4 and, under "channels", for each of these channels with the name and the
  SHA-256 of its score.

    python3 sifac_chart_convert.py --live LIVE --output FOLDER-OR-ZIP [--song CODE ...]

  LIVE is the live folder, a ZIP of it, one <code>.pac or one score.pac.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
from typing import NamedTuple
import zipfile
import zlib

SCHEMA, FORMAT, CONVERTER = 1, "elichika-sifac-charts", 1
MANIFEST = "charts.json"
SETS = {"00": 10, "01": 20, "02": 30, "03": 35, "04": 37}      # 0xc04540: AC EASY .. AC CHALLENGE

NOTE_FIRST, NOTE_FILTER = 43, 0x1FF3FF9FF                      # 0xa29e0
LANES = {note: 63 - note for note in range(55, 64)}            # 0x5e8550
# 1 left, 2 right. Screen order from the left: 63 62 61 60 | 59 | 58 57 56 55 (0xcaf30, 0x5f5e00); see the docstring.
NOTE_SIDE = {55: 2, 56: 2, 57: 2, 58: 2, 59: 2, 60: 1, 61: 1, 62: 1, 63: 1}
NOTE_CHANNELS = (1, 2, 3, 4)                                   # 0x8f6a5, 0x5e7830: ordinary notes
EMPTY_CHANNELS = (6, 7)                                        # 0x5e7830 too; a note would raise 0xd9 (0xa2efe)
TAP, LONG_START, LONG_END = 1, 2, 3
NOTE = {"gimmick_id": 0, "note_action": 1, "wave_id": 0, "note_random_drop_color": 99, "auto_judge_type": 20}

MAX_ARCHIVE = 64 << 20      # a song archive is about 1 MB
MAX_SCORE = 1 << 20         # a score is under 100 KB
MAX_MEMBERS = 4096
_INT32 = 0x7FFFFFFF
_EXACT = 1 << 53            # whole numbers a float64 holds exactly

NOT_AN_ARCHIVE = "This file is not a SIFAC archive."
DAMAGED_ARCHIVE = "The SIFAC archive is damaged."
TOO_LARGE = "The SIFAC archive is larger than a song archive can be."
NOT_A_SCORE = "This file is not a SIFAC score."
DAMAGED_SCORE = "The SIFAC score is damaged."
NOT_A_CHART = "This SIFAC score is not the channel 1 score of a chart."
NO_TEMPO = "The SIFAC score has no tempo."
NO_TIME = "The SIFAC score has a time the game cannot count."
SPECIAL_NOTE = "The SIFAC chart has a special note. Its meaning in the game is not known, so it is not converted."
FLAGGED_LONG = ("The SIFAC chart has a long note of velocity 1. Its meaning in the game is not known, so it is not "
                "converted.")
OTHER_NOTE = ("The SIFAC chart has a note in channel 6 or 7. Its meaning in the game is not known, so it is not "
              "converted.")
NO_NOTES = "The SIFAC chart has no notes."
NO_CHANNEL = "The SIFAC chart does not have its channel 2, 3 and 4 scores."
OTHER_CHANNEL = "The SIFAC scores are not the channels of one chart."
OTHER_TIME = ("The SIFAC chart has a channel 2, 3 or 4 score whose tempo, lead or division is not that of channel 1. "
              "The game times every note by channel 1 and no original chart is like this, so it is not converted.")
OTHER_CHARTS = "The SIFAC archive does not hold the charts of one song."
NO_SETS = "The SIFAC song does not have the five arcade charts."
TWO_ARCHIVES = "There are two archives of one SIFAC song."
NOT_A_LIVE = "Choose the SIFAC live folder, a ZIP of it, a song archive or a score.pac."
NO_SONG = "That SIFAC song is not there."
NOT_A_PACKAGE = "A chart package holds whole songs with the charts of the sets 00 to 04."
OTHER_FILES = "The output folder holds other files. Choose a new folder."
NOT_WRITTEN = "The chart package could not be written."

_F32 = struct.Struct("<f")
_HEADER = struct.Struct("<4s7I")
_RECORD = struct.Struct("<HH7I")
_RECORDS = 64
_CHART = re.compile(r"score_(\d{4})_(\d{2})_(.+)_ch1\.scd")
_SONG = re.compile(r"\d{4}")


class Record(NamedTuple):
    index: int
    kind: int
    tick: int
    a: int
    b: int
    c: int
    d: int
    e: int
    f: int


class Score(NamedTuple):
    tempo: int
    division: int
    lead: int
    x: int
    channel: int
    records: tuple


def need(ok, reason, detail=""):
    """The first line of a refusal is a fixed sentence."""
    if not ok:
        raise ValueError(f"{reason}\n{detail}" if detail else reason)


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


# The archives

def _unwrap(data, limit):
    """The bytes inside a ``cmp\\0`` wrapper, or the data itself when it has none.

    +4 codec tag, +8 packed size, +12 size, +16 the packed bytes. lzma: 5 property bytes (lc, lp and pb in
    one, the dictionary size) and a raw LZMA1 stream, which is read up to the size and needs no end mark.
    zlib: a zlib stream. The size is checked against the limit before a byte is unpacked, and the result has to
    be exactly that long.
    """
    if data[:4] != b"cmp\0":
        return data
    need(len(data) >= 16, DAMAGED_ARCHIVE, "The compression header is cut off.")
    codec = data[4:8].lower()
    packed, size = struct.unpack_from("<II", data, 8)
    need(0 < packed <= len(data) - 16 and size, DAMAGED_ARCHIVE, "The compressed size is not that of the file.")
    need(size <= limit, TOO_LARGE)
    body = data[16:16 + packed]
    try:
        if codec == b"lzma":
            need(packed > 5 and body[0] < 225, DAMAGED_ARCHIVE, "The LZMA properties are invalid.")
            pb, rest = divmod(body[0], 45)
            lp, lc = divmod(rest, 9)
            need(lc + lp <= 4, DAMAGED_ARCHIVE, "The LZMA properties are invalid.")
            # A distance never reaches past the output, so a dictionary larger than the size is not needed.
            dictionary = max(4096, min(struct.unpack_from("<I", body, 1)[0], size))
            decoder = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[
                {"id": lzma.FILTER_LZMA1, "dict_size": dictionary, "lc": lc, "lp": lp, "pb": pb}])
            plain = decoder.decompress(body[5:], size)
        elif codec == b"zlib":
            plain = zlib.decompressobj().decompress(body, size + 1)
        else:
            raise ValueError(f"{DAMAGED_ARCHIVE}\nThe compression {codec!r} is not one of the game's.")
    except (lzma.LZMAError, zlib.error, EOFError) as error:
        raise ValueError(f"{DAMAGED_ARCHIVE}\nThe compressed data cannot be read.") from error
    need(len(plain) == size, DAMAGED_ARCHIVE, "The compressed data does not have its stated size.")
    return plain


def _align(position):
    return position + -position % 32


def read_archive(data):
    """The members of an ``ARC\\0`` archive, {name: bytes}. A wrapped archive or member is unpacked.

    +8 member count; +0x10 the archive's own name; +0x30 one offset per member; then, from the next multiple
    of 32, one name entry per member (4-byte type tag, 16 bytes with the name size at +10, the name, padding
    to 32); at each offset the member's size and the place of its bytes, counted from that offset. A name is
    kept as it is stored, and a member without one has its number.
    Refused: a count, name or member that does not lie in the file, members that add up to more than the file,
    two members of one name, and anything larger than a song archive can be.
    """
    need(isinstance(data, (bytes, bytearray, memoryview)), NOT_AN_ARCHIVE)
    need(len(data) <= MAX_ARCHIVE, TOO_LARGE)
    data = _unwrap(bytes(data), MAX_ARCHIVE)
    need(len(data) >= 0x30 and data[:4] == b"ARC\0", NOT_AN_ARCHIVE)
    count = struct.unpack_from("<I", data, 8)[0]
    need(count <= MAX_MEMBERS and 0x30 + 4 * count <= len(data), DAMAGED_ARCHIVE, "The member count is invalid.")
    offsets = struct.unpack_from(f"<{count}I", data, 0x30)
    position = _align(0x30 + 4 * count)
    names = []
    for number in range(count):
        need(position + 20 <= len(data), DAMAGED_ARCHIVE, "The name table is cut off.")
        size = struct.unpack_from("<H", data, position + 14)[0]
        need(position + 20 + size <= len(data), DAMAGED_ARCHIVE, "The name table is cut off.")
        try:
            name = data[position + 20:position + 20 + size].split(b"\0", 1)[0].decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(f"{DAMAGED_ARCHIVE}\nA member name cannot be read.") from error
        names.append(name or str(number))
        position = _align(position + 20 + size)
    need(len(set(names)) == count, DAMAGED_ARCHIVE, "Two members have one name.")
    members, stored, unpacked = {}, 0, 0
    for name, base in zip(names, offsets):
        need(base + 8 <= len(data), DAMAGED_ARCHIVE, f"The member {name} is outside the file.")
        size, offset = struct.unpack_from("<II", data, base)
        need(base + offset + size <= len(data), DAMAGED_ARCHIVE, f"The member {name} is outside the file.")
        stored += size
        need(stored <= len(data), DAMAGED_ARCHIVE, "The members are larger than the file.")
        member = _unwrap(data[base + offset:base + offset + size], MAX_ARCHIVE - unpacked)
        unpacked += len(member)
        need(unpacked <= MAX_ARCHIVE, TOO_LARGE)
        members[name] = member
    return members


# The score

def read_score(data):
    """The header and the records of an SCD file.

    ``<4s7I``: ``Scor``, file length, record count, tempo, division, lead (ms), X, channel. The records are at
    byte 64, 32 bytes each, ``<HH7I``: index, kind, tick, a, b, c, d, e, f. Refused: another magic, a length that
    is not the file's, more records than the file holds.
    """
    need(isinstance(data, (bytes, bytearray, memoryview)) and _RECORDS <= len(data) <= MAX_SCORE
         and bytes(data[:4]) == b"Scor", NOT_A_SCORE)
    data = bytes(data)
    _, length, count, tempo, division, lead, x, channel = _HEADER.unpack_from(data)
    need(length == len(data), DAMAGED_SCORE, "The length in the header is not the file's.")
    need(count <= (length - _RECORDS) // _RECORD.size, DAMAGED_SCORE, "The file ends before its last record.")
    records = _RECORD.iter_unpack(data[_RECORDS:_RECORDS + count * _RECORD.size])
    return Score(tempo, division, lead, x, channel, tuple(Record(*row) for row in records))


def _f32(value):
    """The IEEE single nearest to a value, as the program's float registers hold it."""
    return _F32.unpack(_F32.pack(value))[0]


def _tempo_rows(score):
    """(tick, microseconds per quarter) of the kind 2 records, in the order of the file."""
    return [(record.tick, record.a) for record in score.records if record.kind == 2]


def tick_milliseconds(score):
    """The program's tick -> ms of a score, without the lead (0x38dbf0 and 0x38e030; rule 5 above).

    Refused: no tempo record, a division, tempo or tick that the program would read as zero or negative, a tick
    after 0x7fffffff, a segment start a float64 no longer holds exactly.
    """
    tempos = _tempo_rows(score)
    need(tempos, NO_TEMPO)
    need(0 < score.division <= _INT32, NO_TIME, f"division {score.division}")
    for tick, tempo in tempos:
        need(tick <= _INT32 and 0 < tempo <= _INT32, NO_TIME, f"tempo {tempo} at tick {tick}")
    division = _f32(score.division)
    segments, start = [], 0
    for place, (tick, tempo) in enumerate(tempos):
        per_tick = _f32(_f32(tempo) / division)
        end = tempos[place + 1][0] if place + 1 < len(tempos) else 0
        segments.append((tick, end, start, per_tick))
        if place + 1 < len(tempos):
            start = int(_f32(_f32(per_tick * _f32(end - tick)) + _f32(start)))
            need(-_EXACT <= start <= _EXACT, NO_TIME, f"tempo at tick {end}")

    def milliseconds(tick):
        need(type(tick) is int and 0 <= tick <= _INT32, NO_TIME, f"tick {tick}")
        first, _, start, per_tick = next((segment for segment in segments if segment[0] <= tick
                                          and (segment[1] == 0 or tick < segment[1])), segments[0])
        return int(((tick - first) * per_tick + start) / 1000.0 + 0.5)

    return milliseconds


def convert_score(score, others=()):
    """(SIFAS chart, numbers) of one chart set: its channel 1 score and the scores of its other channels.

    Rules 1 to 6 above. The channel 1, 2, 3 and 4 scores give the notes, all at the times of the channel 1
    score's tempo rows and lead; a channel 6 or 7 score may hold no note; a channel 5 score is not read. Which
    scores a set has to have is the business of ``convert_song``. Refused: scores that are not one channel 1
    score and each of the channels 2 to 7 at most once; a channel 2, 3 or 4 score with other tempo rows, another
    lead or another division than the channel 1 score.
    The numbers are those of the manifest: lead, records (kind 0), taps, holds, skipped, notes, first, last, and
    channels, which holds records, taps, holds and skipped of each channel that gave notes. The four numbers
    outside are their sums.
    """
    need(score.channel == 1, NOT_A_CHART, f"channel {score.channel}")
    scores = {1: score}
    for other in others:
        need(2 <= other.channel <= 7 and other.channel not in scores, OTHER_CHANNEL, f"channel {other.channel}")
        scores[other.channel] = other
    milliseconds = tick_milliseconds(score)                                 # 0x8f5c7: the clock is channel 1's
    need(score.lead <= _INT32, NO_TIME, f"lead {score.lead}")              # 0xa08c3
    rows, channels = [], {}
    for channel in (*NOTE_CHANNELS, *EMPTY_CHANNELS):
        if channel not in scores:
            continue
        own, counted = scores[channel], {"records": 0, "taps": 0, "holds": 0, "skipped": 0}
        if channel in NOTE_CHANNELS:
            other = [what for what, mine, first in (("tempo rows", _tempo_rows(own), _tempo_rows(score)),
                                                    ("lead", own.lead, score.lead),
                                                    ("division", own.division, score.division)) if mine != first]
            need(not other, OTHER_TIME, f"channel {channel}: {', '.join(other)}")
            longest_tap = own.division // 4                                 # 0xa13ac, 0xa15cf..0xa1642
            channels[str(channel)] = counted
        for place, record in enumerate(own.records):
            if record.kind != 0:                                            # 0xabac0, flags 1
                continue
            counted["records"] += 1
            note, velocity, gate = record.a, record.b, record.c
            if not (0 <= note - NOTE_FIRST <= 32 and NOTE_FILTER >> (note - NOTE_FIRST) & 1):   # 0xa29e0
                counted["skipped"] += 1
                continue
            where = f"channel {channel}, record {place}, tick {record.tick}, note number {note}"
            need(channel in NOTE_CHANNELS, OTHER_NOTE, where)               # 0xa2efe
            need(note in LANES, SPECIAL_NOTE, where)                        # 0x5e8550, types 9 and 10
            need(record.tick <= _INT32, NO_TIME, where)
            side, start = NOTE_SIDE[note], score.lead + milliseconds(record.tick)
            if longest_tap < gate <= _INT32:                                # 0xa1690: signed, so 0x80000000.. is a tap
                need(record.tick + gate <= _INT32, NO_TIME, where)
                need(velocity != 1, FLAGGED_LONG, where)                    # 0xa16a1
                end = score.lead + milliseconds(record.tick + gate)         # 0x9e93b
                need(end > start, NO_TIME, where)
                rows += [(start, side, 2, channel, place, LONG_START), (end, side, 0, channel, place, LONG_END)]
                counted["holds"] += 1
            else:
                rows.append((start, side, 1, channel, place, TAP))
                counted["taps"] += 1
    need(rows, NO_NOTES)
    rows.sort()
    need(0 <= rows[0][0] and rows[-1][0] <= _INT32, NO_TIME, f"call_time {rows[0][0]} to {rows[-1][0]}")
    notes = [{"id": number, "call_time": time, "note_type": kind, "note_position": side, **NOTE}
             for number, (time, side, _, _, _, kind) in enumerate(rows, 1)]
    chart = {"live_difficulty_id": 0, "live_notes": notes, "live_wave_settings": [], "note_gimmicks": [],
             "stage_gimmick_dict": []}
    sums = {key: sum(counted[key] for counted in channels.values()) for key in ("records", "taps", "holds", "skipped")}
    return chart, {"lead": score.lead, **sums, "notes": len(notes), "first": rows[0][0], "last": rows[-1][0],
                   "channels": channels}


def convert_song(data):
    """{set: (chart, numbers, score name, score bytes)} of a song archive or of its score.pac.

    Only the arcade sets 00..04 are read. A set is found by its channel 1 score, and the scores of its other
    channels have that name with their own number, as the game makes it (0xa8760). The numbers are those of
    ``convert_score`` with the name ("score") and the SHA-256 ("sha256") of its score added to each channel; the
    name and the bytes in the result are the channel 1 score's. A set that is not there is not in the result.
    Refused: charts of two songs, or two scores for one set, in one archive; a set without its channel 2, 3 or
    4 score (the scores of the channels 5, 6 and 7 may be missing); a score of another channel than its name
    says.
    """
    members = read_archive(data)
    if "score.pac" in members:
        members = read_archive(members["score.pac"])
    found = {}
    for name in sorted(members):
        match = _CHART.fullmatch(name)
        if match and match[2] in SETS:
            need(match[2] not in found, OTHER_CHARTS, f"{found.get(match[2])} and {name}")
            found[match[2]] = name
    need(len({_CHART.fullmatch(name)[1] for name in found.values()}) <= 1, OTHER_CHARTS,
         ", ".join(found.values()))
    charts = {}
    for chart_set, name in found.items():
        scores, names = [], {}
        for channel in (*NOTE_CHANNELS, *EMPTY_CHANNELS):
            file = f"{name[:-len('1.scd')]}{channel}.scd"
            if file not in members:
                need(channel not in NOTE_CHANNELS, NO_CHANNEL, file)
                continue
            try:
                scores.append(read_score(members[file]))
                # convert_score refuses a first score that is not channel 1's.
                need(channel == 1 or scores[-1].channel == channel, OTHER_CHANNEL, f"channel {scores[-1].channel}")
            except ValueError as error:
                raise ValueError(f"{error}\n{file}") from None
            names[str(channel)] = file
        try:
            chart, numbers = convert_score(scores[0], scores[1:])
        except ValueError as error:
            raise ValueError(f"{error}\n{name}") from None
        numbers["channels"] = {channel: {"score": names[channel], "sha256": _sha256(members[names[channel]]), **counted}
                               for channel, counted in numbers["channels"].items()}
        charts[chart_set] = (chart, numbers, name, members[name])
    return charts


def song_code(charts):
    """The song a result of convert_song belongs to, from the names of its scores."""
    need(charts, NO_SETS)
    return _CHART.fullmatch(next(iter(charts.values()))[2])[1]


# The chart package

def _json(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def package(songs):
    """({path: bytes}, manifest) of a chart package.

    songs is {code: (source file name, source SHA-256, result of convert_song)}. Every song needs the five
    sets. Songs and sets are in order, so the same songs always give the same bytes.
    """
    files = {MANIFEST: b""}
    manifest = {"schema": SCHEMA, "format": FORMAT, "converter": CONVERTER,
                "note_side": {str(note): NOTE_SIDE[note] for note in sorted(NOTE_SIDE)}, "songs": {}}
    for code in sorted(songs):
        name, digest, charts = songs[code]
        need(type(code) is str and _SONG.fullmatch(code) and sorted(charts) == sorted(SETS), NOT_A_PACKAGE, str(code))
        entry = manifest["songs"][code] = {"source": {"file": name, "sha256": digest}, "charts": {}}
        for chart_set in sorted(charts):
            chart, numbers, score, raw = charts[chart_set]
            path = f"{code}/{chart_set}.json"
            files[path] = _json(chart)
            entry["charts"][chart_set] = {"type": SETS[chart_set], "file": path, "sha256": _sha256(files[path]),
                                          "score": score, "score_sha256": _sha256(raw), **numbers}
    files[MANIFEST] = _json(manifest)
    return files, manifest


def _old_package(folder):
    """The files of the chart package a folder already holds, the manifest first. A folder with anything else
    is refused."""
    if not folder.exists() and not folder.is_symlink():
        return []
    need(folder.is_dir() and not folder.is_symlink(), OTHER_FILES, str(folder))
    old = []
    for entry in sorted(folder.iterdir(), key=lambda entry: (entry.name != MANIFEST, entry.name)):
        if entry.name == MANIFEST and entry.is_file() and not entry.is_symlink():
            old.append(entry)
            continue
        need(_SONG.fullmatch(entry.name) and entry.is_dir() and not entry.is_symlink(), OTHER_FILES, str(entry))
        for chart in sorted(entry.iterdir()):
            need(chart.name[:-5] in SETS and chart.name.endswith(".json") and chart.is_file()
                 and not chart.is_symlink(), OTHER_FILES, str(chart))
            old.append(chart)
        old.append(entry)
    return old


def _make_folder(folder, made):
    """Make a folder and its missing parents, and add every folder made to ``made``."""
    if not folder.is_dir():
        _make_folder(folder.parent, made)
        folder.mkdir()
        made.append(folder)


def _take_away(made):
    """Remove the files and folders of ``made``, the last one first. What cannot be removed stays."""
    for path in reversed(made):
        try:
            path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink(missing_ok=True)
        except OSError:
            pass


def write_package(output, songs):
    """Write the chart package of ``package(songs)`` and return its manifest.

    An output named *.zip is a ZIP with the files at its top level and fixed dates; anything else is a folder.
    A ZIP is replaced as a whole, and it can be read as any new file can: its mode is 0644 less the umask of the
    process. A folder may be new, empty or an earlier chart package, which is replaced.
    When the package cannot be written, the files and folders made for it are removed again and the error of
    the system (OSError) is passed on.
    """
    files, manifest = package(songs)
    output = Path(output)
    made = []
    try:
        if output.suffix.casefold() == ".zip":
            _make_folder(output.parent, made)
            handle, temporary = tempfile.mkstemp(prefix=f".{output.name}-", dir=output.parent)
            made.append(Path(temporary))
            with os.fdopen(handle, "wb") as stream, zipfile.ZipFile(stream, "w") as archive:
                for path, body in files.items():
                    info = zipfile.ZipInfo(path, (1980, 1, 1, 0, 0, 0))
                    info.compress_type, info.create_system, info.external_attr = zipfile.ZIP_DEFLATED, 3, 0o644 << 16
                    archive.writestr(info, body, compresslevel=9)
            mask = os.umask(0)                                  # mkstemp made the file 0600
            os.umask(mask)
            os.chmod(temporary, 0o644 & ~mask)
            os.replace(temporary, output)
            return manifest
        for old in _old_package(output):
            old.rmdir() if old.is_dir() else old.unlink()
        _make_folder(output, made)
        for path in sorted(files, key=lambda path: path == MANIFEST):       # last: a folder with a manifest is complete
            _make_folder((output / path).parent, made)
            made.append(output / path)
            (output / path).write_bytes(files[path])
    except BaseException:
        _take_away(made)
        raise
    return manifest


# The live folder

_UNREADABLE = (OSError, zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, RuntimeError)


def _file(path):
    try:
        need(path.stat().st_size <= MAX_ARCHIVE, TOO_LARGE, str(path))
        return path.read_bytes()
    except OSError as error:
        raise ValueError(f"{DAMAGED_ARCHIVE}\n{error}") from error


def _member(archive, info):
    need(info.file_size <= MAX_ARCHIVE, TOO_LARGE, info.filename)
    try:
        with archive.open(info) as stream:
            data = stream.read(MAX_ARCHIVE + 1)
    except _UNREADABLE as error:
        raise ValueError(f"{DAMAGED_ARCHIVE}\n{info.filename}: {error}") from error
    need(len(data) == info.file_size, DAMAGED_ARCHIVE, info.filename)
    return data


def _sources(live):
    """([(code or None, file name, reader)], the open ZIP or None)."""
    found = {}
    if live.is_dir():
        for entry in sorted(live.iterdir()):
            path = entry / f"{entry.name}.pac" if entry.is_dir() else entry
            code = entry.name if entry.is_dir() else entry.stem
            if _SONG.fullmatch(code) and path.name == f"{code}.pac" and path.is_file():
                need(code not in found, TWO_ARCHIVES, code)
                found[code] = (code, path.name, lambda path=path: _file(path))
        return [found[code] for code in sorted(found)], None
    need(live.is_file(), NOT_A_LIVE, str(live))
    with live.open("rb") as stream:
        magic = stream.read(4)
    if magic in (b"ARC\0", b"cmp\0"):
        return [(None, live.name, lambda: _file(live))], None
    need(zipfile.is_zipfile(live), NOT_A_LIVE, str(live))
    archive = zipfile.ZipFile(live)
    try:
        for info in archive.infolist():
            name = info.filename.replace("\\", "/").rsplit("/", 1)[-1]   # some tools write the folders with \\
            if not info.is_dir() and name.endswith(".pac") and _SONG.fullmatch(name[:-4]):
                need(name[:-4] not in found, TWO_ARCHIVES, info.filename)
                found[name[:-4]] = (name[:-4], name, lambda info=info: _member(archive, info))
    except BaseException:
        archive.close()
        raise
    return [found[code] for code in sorted(found)], archive


@contextmanager
def open_live(live):
    """[(code or None, file name, reader)] of the song archives of a live folder, a ZIP of it, or one archive.

    A folder holds <code>/<code>.pac or <code>.pac; a ZIP holds <code>.pac in any folder, whether its names
    part the folders with / or with a backslash. One archive on its own (a <code>.pac or a score.pac) has no
    code here: its scores name the song.
    """
    try:
        sources, archive = _sources(Path(live))
    except _UNREADABLE as error:
        raise ValueError(f"{NOT_A_LIVE}\n{error}") from error
    try:
        yield sources
    finally:
        if archive is not None:
            archive.close()


def convert_live(live, codes=None, note=lambda line: None):
    """(songs for ``package``, {code: refusal}) of the songs of ``open_live(live)``.

    Without codes every song with the five sets is converted, and a song without them is passed over with a
    line for ``note``. With codes only those songs are converted, and one that is missing or lacks a set is
    refused.
    """
    songs, refused = {}, {}
    with open_live(live) as sources:
        for code, name, read in sources:
            if codes is not None and code is not None and code not in codes:
                continue
            try:
                data = read()
                charts = convert_song(data)
                inside = song_code(charts) if charts else code
                need(code in (None, inside), OTHER_CHARTS, f"{name} holds the charts of {inside}")
                code = inside
                missing = [chart_set for chart_set in SETS if chart_set not in charts]
                if code is None or missing and codes is None:
                    note(f"{code or name}: passed over, no chart set {', '.join(missing)}")
                    continue
                if codes is not None and code not in codes:
                    continue
                need(not missing, NO_SETS, f"missing: {', '.join(missing)}")
                songs[code] = (name, _sha256(data), charts)
            except ValueError as error:
                refused[code or name] = str(error)
    for code in sorted(set(codes or ()) - songs.keys() - refused.keys()):
        refused[code] = NO_SONG
    return songs, refused


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Convert the SIFAC arcade charts of song archives to SIFAS charts.")
    parser.add_argument("--live", required=True, help="the live folder, a ZIP of it, one <code>.pac or one score.pac")
    parser.add_argument("--output", required=True, help="the chart package to write: a folder or a .zip")
    parser.add_argument("--song", nargs="+", action="extend", metavar="CODE",
                        help="convert only these songs (default: every song that has the sets 00 to 04)")
    options = parser.parse_args(arguments)
    for code in options.song or ():
        if not _SONG.fullmatch(code):
            parser.error(f"--song takes four-digit song codes, not {code!r}")
    try:
        songs, refused = convert_live(options.live, options.song and set(options.song),
                                      lambda line: print(line, file=sys.stderr))
        for code, reason in sorted(refused.items()):
            print(f"{code}: " + reason.replace("\n", " | "), file=sys.stderr)
        need(songs, NO_SONG if refused else NOT_A_LIVE, "No song was converted.")
        try:
            manifest = write_package(options.output, songs)
        except OSError as error:
            raise ValueError(f"{NOT_WRITTEN}\n{error}") from error
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1
    total = {"taps": 0, "holds": 0, "skipped": 0}
    for code, song in manifest["songs"].items():
        for chart in song["charts"].values():
            for key in total:
                total[key] += chart[key]
        print(code, " ".join(f"{chart_set}:{chart['notes']}" for chart_set, chart in song["charts"].items()))
    print(f"{len(songs)} songs, {5 * len(songs)} charts, {total['taps']} taps, {total['holds']} holds, "
          f"{total['skipped']} skipped, {len(refused)} refused -> {options.output}")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
