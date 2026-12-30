#!/usr/bin/env python3
"""SIFAC arcade chart -> SIFAS chart: every rule of sifac_chart_convert on scores and archives made here.

No game file is used. The expected times are written out as numbers, and a second writing of the game's
float32 rule (with ctypes singles instead of struct) is compared on generated tempo maps.
"""
import contextlib
import ctypes
import errno
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import random
import struct
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sifac_chart_convert as convert  # noqa: E402

SIDE = convert.NOTE_SIDE
LEFT, RIGHT = 1, 2
A, B = 58, 61           # one note number of each side group, whichever side that group is on
CONSTANT = {"gimmick_id": 0, "note_action": 1, "wave_id": 0, "note_random_drop_color": 99, "auto_judge_type": 20}
TYPES = {"00": 10, "01": 20, "02": 30, "03": 35, "04": 37}
SPECIAL = [*range(43, 52), 54, 64, *range(67, 76)]
REJECTED = [0, 1, 42, 52, 53, 65, 66, 76, 127, 255, 0x80000037, 0xFFFFFFFF]


# Builders

def tempo(tick, microseconds):
    return (2, tick, microseconds, 0, 0)


def note(tick, number, gate=120, velocity=100):
    return (0, tick, number, velocity, gate)


def scd(rows, division=480, lead=0, channel=1, length=None, count=None):
    """An SCD file of rows (kind, tick, a, b, c) in this order."""
    body = b"".join(struct.pack("<HH7I", place + 1, kind, tick, a, b, c, 1, 0, 0)
                    for place, (kind, tick, a, b, c) in enumerate(rows))
    first = next((row[2] for row in rows if row[0] == 2), 500000)
    size = 64 + len(body)
    header = struct.pack("<4s8I", b"Scor", size if length is None else length, len(rows) if count is None else count,
                         first, division, lead, 2000, channel, 1920)
    return header.ljust(64, b"\0") + body


def chart(rows, **header):
    rows = rows if any(row[0] == 2 for row in rows) else [tempo(0, 500000), *rows]
    return convert.convert_score(convert.read_score(scd(rows, **header)))


def notes(rows, **header):
    """(call_time, type, side) of every note of the converted chart."""
    return [(row["call_time"], row["note_type"], row["note_position"]) for row in chart(rows, **header)[0]["live_notes"]]


def score(rows, channel, **header):
    """The score of another channel than 1, with these rows and no others."""
    return convert.read_score(scd(rows, channel=channel, **header))


def shared(one, rows):
    """The rows of a channel 2, 3 or 4 score with the tempo rows of channel 1 before them, which such a score has
    to have. Rows with a tempo row of their own are left as they are."""
    return rows if any(row[0] == 2 for row in rows) else [*(row for row in one if row[0] == 2), *rows]


def chart_set(one, others, **header):
    """convert_score of the rows of channel 1 and {channel: rows} of the other channels.

    A channel 2, 3 or 4 score gets the header of channel 1 and ``shared`` rows; a channel 5, 6 or 7 score is
    made of its rows alone.
    """
    one = one if any(row[0] == 2 for row in one) else [tempo(0, 500000), *one]
    return convert.convert_score(convert.read_score(scd(one, **header)),
                                 [score(shared(one, rows), channel, **header) if channel in (2, 3, 4)
                                  else score(rows, channel) for channel, rows in others.items()])


def set_notes(one, others, **header):
    return [(row["call_time"], row["note_type"], row["note_position"])
            for row in chart_set(one, others, **header)[0]["live_notes"]]


def arc(members, name="score.pac", tag=b"scd\0", offsets=None):
    """An ARC archive as the game's: header, offsets, name table, then each member behind its size and place."""
    names = b""
    for place, member in enumerate(members):
        raw = member.encode() + b"\0"
        names += tag + struct.pack("<HHIHHI", 0, place, 0, 0, len(raw), 0) + raw
        names += bytes(-len(names) % 32)
    start = 0x30 + 4 * len(members)
    start += -start % 32
    blocks, bases = b"", []
    for data in members.values():
        bases.append(start + len(names) + len(blocks))
        blocks += struct.pack("<II", len(data), 32).ljust(32, b"\0") + data
        blocks += bytes(-len(blocks) % 32)
    head = b"ARC\0" + bytes((0, 1, 3, 0)) + struct.pack("<II", len(members), 0) + name.encode().ljust(32, b"\0")
    table = struct.pack(f"<{len(members)}I", *(bases if offsets is None else offsets))
    return (head + table).ljust(start, b"\0") + names + blocks


def cmp(data, codec=b"lzma", size=None):
    """The ``cmp\\0`` wrapper: codec tag, packed size, size, packed bytes."""
    if codec.lower() == b"lzma":
        packed = bytes((93,)) + struct.pack("<I", 1 << 16) + lzma.compress(data, lzma.FORMAT_RAW, filters=[
            {"id": lzma.FILTER_LZMA1, "dict_size": 1 << 16, "lc": 3, "lp": 0, "pb": 2}])
    else:
        packed = zlib.compress(data)
    return b"cmp\0" + codec + struct.pack("<II", len(packed), len(data) if size is None else size) + packed


def scores(code, sets=("00", "01", "02", "03", "04", "10", "11", "12", "13"), token="test_song", rows=None):
    """The members of a score.pac: the seven channels of every set and a lyrics score.

    Channel 1 of set N has N + 1 holds, two taps and a skipped record, and the lead 1000 + N. Channel 2 has two
    taps, channel 3 a hold, channel 4 a tap and a skipped record; they have the lead of channel 1 and ``shared``
    rows. Channel 5 has what would be notes, channels 6 and 7 have none; these three have a tempo and a lead of
    their own. rows replaces the rows of {set: channel 1} and {(set, channel): another channel}.
    """
    members, rows = {}, rows or {}
    for chart_set in sets:
        own = [tempo(0, 500000)] + [note(960 * place, A if place % 2 else B, 240) for place in range(int(chart_set) + 1)]
        own += [note(9600, 59), note(9600, 60), note(10080, 0)]
        one, lead = rows.get(chart_set, own), 1000 + int(chart_set)
        others = {2: [note(11520, 63), note(11520, 56)], 3: [note(12480, 55, 480)],
                  4: [note(13440, 57), note(13440, 0)], 5: [tempo(0, 250000), note(0, 55, 4800), note(0, 43, 240, 1)],
                  6: [tempo(0, 125000), note(0, 0), (4, 0, 55, 100, 120)], 7: [tempo(0, 500000)]}
        members[f"score_{code}_{chart_set}_{token}_ch1.scd"] = scd(one, lead=lead)
        for channel, default in others.items():
            own = rows.get((chart_set, channel), default)
            members[f"score_{code}_{chart_set}_{token}_ch{channel}.scd"] = (
                scd(shared(one, own), lead=lead, channel=channel) if channel in (2, 3, 4)
                else scd(own, lead=7 * channel, channel=channel))
    members[f"score_{code}_lyrics_{token}_ch1.scd"] = scd([tempo(0, 500000), note(0, 55)], lead=7)
    return members


def set_numbers(chart_set):
    """What ``scores`` puts into the chart of a set: the numbers of the manifest without the scores."""
    lead, holds = 1000 + int(chart_set), int(chart_set) + 1
    return {"lead": lead, "records": holds + 3 + 2 + 1 + 2, "taps": 5, "holds": holds + 1, "skipped": 2,
            "notes": 5 + 2 * (holds + 1), "first": lead, "last": lead + 14000,
            "channels": {"1": {"records": holds + 3, "taps": 2, "holds": holds, "skipped": 1},
                         "2": {"records": 2, "taps": 2, "holds": 0, "skipped": 0},
                         "3": {"records": 1, "taps": 0, "holds": 1, "skipped": 0},
                         "4": {"records": 2, "taps": 1, "holds": 0, "skipped": 1}}}


def song(code, **options):
    return arc({"score.pac": arc(scores(code, **options)), "scene.pac": arc({"a.bin": b"scene"}, "scene.pac", b"scn\0"),
                "timeline.pac": b"timeline"}, f"{code}.pac", b"scds")


def first_line(test, sentence, call, *arguments, **options):
    with test.assertRaises(ValueError) as caught:
        call(*arguments, **options)
    test.assertEqual(str(caught.exception).split("\n")[0], sentence)
    return str(caught.exception)


def fails_after(real, calls):
    """A stand-in for a method that writes: its first calls write, every later one finds the disk full."""
    left = [calls]

    def write(*arguments, **options):
        if not left[0]:
            raise OSError(errno.ENOSPC, "No space left on device")
        left[0] -= 1
        return real(*arguments, **options)
    return write


def f32(value):
    return ctypes.c_float(value).value


def game_milliseconds(tempos, division, tick):
    """0x38dbf0 and 0x38e030 written a second time."""
    segments, us = [], 0
    for place, (start, value) in enumerate(tempos):
        rate = f32(f32(value) / f32(division))
        if place + 1 == len(tempos):
            segments.append((start, 0, us, rate))
            break
        following = tempos[place + 1][0]
        segments.append((start, following, us, rate))
        us = int(f32(f32(rate * f32(following - start)) + f32(us)))
    for start, end, us, rate in segments:
        if start <= tick and (end == 0 or tick < end):
            break
    else:
        start, end, us, rate = segments[0]
    return int(((tick - start) * rate + us) / 1000.0 + 0.5)


def milliseconds(tempos, division=480):
    return convert.tick_milliseconds(convert.read_score(scd([tempo(*row) for row in tempos], division=division)))


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.members = {"score_0220_00_a_ch1.scd": bytes(range(200)), "b.bin": b"", "c": b"c" * 33}
        self.archive = arc(self.members)

    def test_members_come_back_with_their_names_and_bytes(self):
        self.assertEqual(convert.read_archive(self.archive), self.members)
        self.assertEqual(convert.read_archive(bytearray(self.archive)), self.members)
        self.assertEqual(convert.read_archive(arc({})), {})

    def test_a_member_without_a_name_has_its_number(self):
        self.assertEqual(convert.read_archive(arc({"a": b"1", "": b"2"})), {"a": b"1", "1": b"2"})

    def test_a_wrapped_archive_and_wrapped_members_are_unpacked(self):
        for codec in (b"lzma", b"LZMA", b"zlib"):
            with self.subTest(codec=codec):
                self.assertEqual(convert.read_archive(cmp(self.archive, codec)), self.members)
                inside = arc({"plain": b"p" * 100, "packed": cmp(b"q" * 5000, codec), "score.pac": cmp(self.archive, codec)})
                self.assertEqual(convert.read_archive(inside),
                                 {"plain": b"p" * 100, "packed": b"q" * 5000, "score.pac": self.archive})

    def test_an_lzma_dictionary_larger_than_the_data_is_no_obstacle(self):
        packed = cmp(self.archive)
        huge = packed[:17] + struct.pack("<I", 0xFFFFFFFF) + packed[21:]
        self.assertEqual(convert.read_archive(huge), self.members)

    def test_what_is_not_an_archive_is_refused(self):
        for data in (b"", b"ARC\0", self.archive[:0x2F], b"PAC\0" + self.archive[4:], b"Scor" + bytes(100), "ARC", None,
                     cmp(b"Scor" + bytes(100))):
            with self.subTest(data=data if not isinstance(data, bytes) else data[:8]):
                first_line(self, convert.NOT_AN_ARCHIVE, convert.read_archive, data)

    def test_counts_offsets_and_sizes_outside_the_file_are_refused(self):
        def patched(offset, form, *values):
            data = bytearray(self.archive)
            struct.pack_into(form, data, offset, *values)
            return bytes(data)
        base = struct.unpack_from("<I", self.archive, 0x30)[0]
        damaged = {
            "count past the file": patched(8, "<I", 0xFFFFFFFF),
            "count past the table": patched(8, "<I", len(self.archive) // 4),
            "more members than names": patched(8, "<I", 4),
            "offset outside": patched(0x30, "<I", len(self.archive) - 4),
            "offset far outside": patched(0x34, "<I", 0xFFFFFFF0),
            "size outside": patched(base, "<I", len(self.archive)),
            "place outside": patched(base + 4, "<I", 0xFFFFFFFF),
            "name outside": patched(0x40 + 14, "<H", 0xFFFF),
            "cut inside the names": self.archive[:0x50],
            "cut inside a member": self.archive[:-40],
            "name that is not text": arc({"a": b"1"}).replace(b"a\0", b"\xff\0", 1),
            "two members of one name": arc({"a": b"1", "b": b"2"}).replace(b"b\0", b"a\0", 1),
        }
        for case, data in damaged.items():
            with self.subTest(case=case):
                first_line(self, convert.DAMAGED_ARCHIVE, convert.read_archive, data)

    def test_too_many_members_are_refused(self):
        data = bytearray(arc({}) + bytes(4 * 5000 + 64))
        struct.pack_into("<I", data, 8, convert.MAX_MEMBERS + 1)
        first_line(self, convert.DAMAGED_ARCHIVE, convert.read_archive, bytes(data))

    def test_members_that_share_their_bytes_are_refused(self):
        """Every offset names the same large member: the members would be larger than the file."""
        large = arc({"a": b"x" * 4096, "b": b"", "c": b"", "d": b""})
        base = struct.unpack_from("<I", large, 0x30)[0]
        shared = arc({"a": b"x" * 4096, "b": b"", "c": b"", "d": b""}, offsets=[base] * 4)
        text = first_line(self, convert.DAMAGED_ARCHIVE, convert.read_archive, shared)
        self.assertIn("larger than the file", text)

    def test_damaged_compression_is_refused(self):
        good = cmp(self.archive)
        packed = struct.unpack_from("<I", good, 8)[0]
        damaged = {
            "header cut": good[:15],
            "packed size past the file": good[:8] + struct.pack("<I", packed + 1) + good[12:],
            "no packed bytes": good[:8] + struct.pack("<I", 0) + good[12:],
            "size zero": good[:12] + struct.pack("<I", 0) + good[16:],
            "stream cut": good[:8] + struct.pack("<I", packed - 40) + good[12:-40],
            "size larger than the stream": cmp(self.archive, size=len(self.archive) + 1),
            "properties": good[:16] + bytes((225,)) + good[17:],
            "properties lc + lp": good[:16] + bytes((4 * 9 + 4,)) + good[17:],
            "only properties": b"cmp\0lzma" + struct.pack("<II", 5, 10) + good[16:21],
            "another codec": cmp(self.archive, b"lz4\0"),
            "zlib noise": b"cmp\0zlib" + struct.pack("<II", 64, 64) + bytes(range(64)),
            "zlib cut": b"cmp\0zlib" + struct.pack("<II", len(zlib.compress(self.archive)) - 20, len(self.archive))
                        + zlib.compress(self.archive)[:-20],
            "zlib longer than its size": cmp(self.archive, b"zlib", size=len(self.archive) - 1),
            "zlib shorter than its size": cmp(self.archive, b"zlib", size=len(self.archive) + 1),
        }
        for case, data in damaged.items():
            with self.subTest(case=case):
                first_line(self, convert.DAMAGED_ARCHIVE, convert.read_archive, data)
        with self.subTest(case="lzma noise"):
            with self.assertRaises(ValueError):
                convert.read_archive(good[:21] + bytes(reversed(good[21:])))

    def test_nothing_larger_than_a_song_archive_is_unpacked(self):
        bomb = zlib.compress(bytes(convert.MAX_ARCHIVE + 1), 9)
        self.assertLess(len(bomb), 1 << 20)
        truthful = b"cmp\0zlib" + struct.pack("<II", len(bomb), convert.MAX_ARCHIVE + 1) + bomb
        first_line(self, convert.TOO_LARGE, convert.read_archive, truthful)
        first_line(self, convert.TOO_LARGE, convert.read_archive, arc({"a": truthful}))
        first_line(self, convert.TOO_LARGE, convert.read_archive,
                   b"cmp\0lzma" + struct.pack("<II", 64, 0xFFFFFFFF) + bytes(64))
        lying = b"cmp\0zlib" + struct.pack("<II", len(bomb), 4096) + bomb       # stops after 4097 bytes
        first_line(self, convert.DAMAGED_ARCHIVE, convert.read_archive, lying)
        with mock.patch.object(convert, "MAX_ARCHIVE", 8192):
            self.assertEqual(len(convert.read_archive(arc({"a": cmp(bytes(3000)), "b": cmp(bytes(3000))}))), 2)
            first_line(self, convert.TOO_LARGE, convert.read_archive,
                       arc({"a": cmp(bytes(3000)), "b": cmp(bytes(3000)), "c": cmp(bytes(3000))}))
            first_line(self, convert.TOO_LARGE, convert.read_archive, bytes(8193))

    def test_any_cut_or_changed_archive_gives_members_or_a_refusal(self):
        """Nothing but ValueError leaves the reader, whatever the bytes."""
        samples = [self.archive, cmp(self.archive), cmp(self.archive, b"zlib"), arc({"m": cmp(self.archive)})]
        chance = random.Random(20260527)
        for sample in samples:
            trials = [sample[:length] for length in range(len(sample))]
            for _ in range(1500):
                data = bytearray(sample)
                for _ in range(chance.randint(1, 3)):
                    data[chance.randrange(len(data))] = chance.choice((0, 1, 0x7F, 0x80, 0xFF, chance.randrange(256)))
                trials.append(bytes(data))
            for data in trials:
                try:
                    members = convert.read_archive(data)
                except ValueError:
                    continue
                self.assertTrue(all(isinstance(name, str) and isinstance(body, bytes) for name, body in members.items()))


class ScoreTests(unittest.TestCase):
    def test_header_and_records(self):
        score = convert.read_score(scd([tempo(0, 397350), note(480, 57, 240, 97)], lead=4768))
        self.assertEqual(score[:5], (397350, 480, 4768, 2000, 1))
        self.assertEqual(score.records, ((1, 2, 0, 397350, 0, 0, 1, 0, 0), (2, 0, 480, 57, 97, 240, 1, 0, 0)))
        self.assertEqual(score.records[1].a, 57)
        self.assertEqual(convert.read_score(scd([])).records, ())

    def test_what_is_not_a_score_is_refused(self):
        good = scd([tempo(0, 500000), note(0, 55)])
        for data in (b"", good[:63], b"Scox" + good[4:], convert.read_archive, None, arc({}), bytes(convert.MAX_SCORE + 1),
                     b"Scor" + bytes(convert.MAX_SCORE)):
            with self.subTest(data=data[:8] if isinstance(data, bytes) else data):
                first_line(self, convert.NOT_A_SCORE, convert.read_score, data)

    def test_a_length_or_count_that_is_not_the_files_is_refused(self):
        rows = [tempo(0, 500000), note(0, 55)]
        good = scd(rows)
        for case, data in {"cut": good[:-1], "one byte more": good + b"\0", "short length": scd(rows, length=64),
                           "one record more": scd(rows, count=3), "count": scd(rows, count=0xFFFFFFFF)}.items():
            with self.subTest(case=case):
                first_line(self, convert.DAMAGED_SCORE, convert.read_score, data)
        self.assertEqual(len(convert.read_score(scd(rows, count=1)).records), 1)

    def test_any_cut_or_changed_score_gives_a_chart_or_a_refusal(self):
        good = scd([tempo(0, 500000), note(0, 55), tempo(960, 400000), note(960, 60, 480), note(1920, 59)])
        chance = random.Random(650)
        trials = [good[:length] for length in range(len(good))]
        for _ in range(3000):
            data = bytearray(good)
            for _ in range(chance.randint(1, 3)):
                data[chance.randrange(len(data))] = chance.choice((0, 1, 2, 0x7F, 0x80, 0xFF, chance.randrange(256)))
            trials.append(bytes(data))
        converted = 0
        for data in trials:
            try:
                made, numbers = convert.convert_score(convert.read_score(data))
            except ValueError:
                continue
            converted += 1
            self.assertEqual(numbers["notes"], len(made["live_notes"]))
        self.assertGreater(converted, 100)
        one, converted = convert.read_score(good), 0
        for data in trials:
            data = data[:0x1C] + bytes((chance.choice((2, 2, 3, 4, 6, 7)),)) + data[0x1D:]
            try:
                made, numbers = convert.convert_score(one, [convert.read_score(data)])
            except ValueError:
                continue
            converted += 1
            self.assertEqual(numbers["notes"], len(made["live_notes"]))
            self.assertEqual(numbers["records"], sum(row["records"] for row in numbers["channels"].values()))
        self.assertGreater(converted, 100)


class TimeTests(unittest.TestCase):
    def test_one_tempo(self):
        ms = milliseconds([(0, 500000)])
        self.assertEqual([ms(tick) for tick in (0, 1, 240, 480, 481, 960, 48000)], [0, 1, 250, 500, 501, 1000, 50000])
        self.assertEqual(milliseconds([(0, 397350)])(132480), 109669)       # 827.8125 us per tick, exact

    def test_the_half_millisecond_goes_up(self):
        ms = milliseconds([(0, 120000)])                                    # 250 us per tick
        self.assertEqual([ms(tick) for tick in range(9)], [0, 0, 1, 1, 1, 1, 2, 2, 2])
        ms = milliseconds([(0, 240000)])                                    # 500 us per tick
        self.assertEqual([ms(tick) for tick in range(6)], [0, 1, 1, 2, 2, 3])

    def test_the_division_of_the_header_counts(self):
        self.assertEqual(milliseconds([(0, 500000)], 240)(240), 500)
        self.assertEqual(milliseconds([(0, 500000)], 960)(240), 125)
        self.assertEqual(milliseconds([(0, 500000)], 7)(7), 500)

    def test_the_header_tempo_is_not_read(self):
        data = bytearray(scd([tempo(0, 500000), note(480, 55)]))
        struct.pack_into("<I", data, 12, 999999)
        self.assertEqual(convert.convert_score(convert.read_score(bytes(data)))[0]["live_notes"][0]["call_time"], 500)

    def test_tempo_changes(self):
        ms = milliseconds([(0, 500000), (960, 250000), (1920, 1000000)])
        self.assertEqual([ms(tick) for tick in (0, 480, 959, 960, 1440, 1919, 1920, 2400, 4800)],
                         [0, 500, 999, 1000, 1250, 1499, 1500, 2500, 7500])

    def test_tempo_rows_count_in_the_order_of_the_file(self):
        rows = [tempo(0, 500000), note(1440, B), note(480, A), tempo(960, 1000000), note(2400, A)]
        self.assertEqual(sorted(time for time, _, _ in notes(rows)), [500, 2000, 4000])

    def test_of_two_tempo_rows_on_one_tick_the_second_counts(self):
        ms = milliseconds([(0, 500000), (960, 250000), (960, 1000000), (1920, 500000)])
        self.assertEqual([ms(tick) for tick in (959, 960, 1440, 1920, 2400)], [999, 1000, 2000, 3000, 3500])
        ms = milliseconds([(0, 500000), (960, 250000), (960, 1000000)])
        self.assertEqual([ms(tick) for tick in (960, 1440)], [1000, 2000])

    def test_a_segment_that_ends_at_tick_0_is_open(self):
        """end == 0 is how 0x38e030 knows the last segment, so the first of two rows at tick 0 holds every tick."""
        ms = milliseconds([(0, 500000), (0, 250000)])
        self.assertEqual([ms(tick) for tick in (0, 480, 960)], [0, 500, 1000])

    def test_a_tick_before_the_first_tempo_row_uses_the_first_segment(self):
        ms = milliseconds([(960, 500000), (1920, 250000)])
        self.assertEqual([ms(tick) for tick in (960, 1440, 1920, 2400)], [0, 500, 1000, 1250])
        self.assertEqual([ms(tick) for tick in (0, 480)], [-999, -499])         # trunc(-999.99996 + 0.5)

    def test_float32_rate(self):
        """The rate is a single: these ticks differ by one millisecond from the exact time."""
        for value, tick, game, exact in ((333333, 38659, 26846, 26847), (428571, 40007, 35721, 35720),
                                         (461538, 39012, 37511, 37512), (352941, 80034, 58849, 58848),
                                         (631578, 13175, 17335, 17336)):
            with self.subTest(tempo=value):
                self.assertEqual(milliseconds([(0, value)])(tick), game)
                self.assertEqual(int(value * tick / 480 / 1000 + 0.5), exact)

    def test_float32_segment_start(self):
        """The start of a segment is added up in singles and cut to whole microseconds."""
        for tempos, tick, game in (([(0, 500000), (200000, 400000)], 200005, 208337),
                                   ([(0, 333333), (150001, 461538)], 175604, 128785),
                                   ([(0, 428571), (123457, 352941)], 123464, 110234),
                                   ([(0, 600000), (99999, 500000)], 149169, 176217)):
            with self.subTest(tempos=tempos):
                self.assertEqual(milliseconds(tempos)(tick), game)
        # 1041.6666259765625 x 200000 = 208333325.2, and the nearest single is 208333328
        self.assertEqual(milliseconds([(0, 500000), (200000, 1000)])(200000), 208333)
        ms = milliseconds([(0, 500000), (200000, 480)])                     # then 1 us per tick
        self.assertEqual([ms(200000 + ticks) for ticks in (0, 166, 167, 171, 172)], [208333] * 4 + [208334])
        self.assertEqual(int((200000 * 500000 / 480 + 167) / 1000 + 0.5), 208334)   # the exact start: 208333333.3

    def test_the_rule_written_twice_agrees(self):
        chance = random.Random(38)
        for _ in range(300):
            division = chance.choice((480, 480, 480, 240, 960, 96, 1000))
            ticks = sorted(chance.sample(range(1, 300000), chance.randint(0, 12)))
            if chance.random() < 0.3 and ticks:
                ticks.insert(chance.randrange(len(ticks)), chance.choice(ticks))
            tempos = [(tick, chance.randint(150000, 1500000)) for tick in [0, *sorted(ticks)]]
            ms = milliseconds(tempos, division)
            for tick in [0, 1, 299999, 400000, *ticks, *(tick - 1 for tick in ticks), *chance.sample(range(400000), 40)]:
                self.assertEqual(ms(tick), game_milliseconds(tempos, division, tick), (tempos, division, tick))

    def test_scores_the_game_could_not_time_are_refused(self):
        self.assertEqual(first_line(self, convert.NO_TEMPO, convert.convert_score,
                                    convert.read_score(scd([note(0, 55)]))), convert.NO_TEMPO)
        for case, data in {"division 0": scd([tempo(0, 500000), note(0, 55)], division=0),
                           "division negative": scd([tempo(0, 500000), note(0, 55)], division=0x80000000),
                           "tempo 0": scd([tempo(0, 0), note(0, 55)]),
                           "tempo negative": scd([tempo(0, 0x80000000), note(0, 55)]),
                           "tempo tick negative": scd([tempo(0, 500000), tempo(0x80000000, 500000), note(0, 55)]),
                           "tick negative": scd([tempo(0, 500000), note(0x80000000, 55)]),
                           "end past int32": scd([tempo(0, 480), note(1, 55, 0x7FFFFFFF)]),
                           "end negative": scd([tempo(0, 500000), note(0x7FFFFFFF, 55, 240)]),
                           "lead negative": scd([tempo(0, 500000), note(0, 55)], lead=0x80000000),
                           "time past int32": scd([tempo(0, 0x7FFFFFFF), note(0x7FFFFFF, 55)]),
                           "lead past int32": scd([tempo(0, 500000), note(480, 55)], lead=0x7FFFFFFF),
                           "hold without length": scd([tempo(0, 1), note(0, 55, 240)]),
                           "hold backwards": scd([tempo(0, 500000), tempo(960, 500000), tempo(480, 100),
                                                  note(900, 55, 200)])}.items():
            with self.subTest(case=case):
                first_line(self, convert.NO_TIME, convert.convert_score, convert.read_score(data))
        ms = milliseconds([(0, 500000)])
        for tick in (-1, 0x80000000, 1.0, "1", None):
            with self.subTest(tick=tick):
                first_line(self, convert.NO_TIME, ms, tick)


class NoteTests(unittest.TestCase):
    def test_the_sides_are_those_of_the_screen(self):
        # From the left: 63 62 61 60 | 59 | 58 57 56 55. The centre goes with the right hand (docstring of the module).
        self.assertEqual(convert.NOTE_SIDE, {55: 2, 56: 2, 57: 2, 58: 2, 59: 2, 60: 1, 61: 1, 62: 1, 63: 1})

    def test_lane_table_and_sides(self):
        self.assertEqual(convert.LANES, {55: 8, 56: 7, 57: 6, 58: 5, 59: 4, 60: 3, 61: 2, 62: 1, 63: 0})
        self.assertEqual(sorted(SIDE), list(range(55, 64)))
        self.assertEqual({SIDE[number] for number in range(55, 60)}, {SIDE[59]})        # the centre goes with 55..58
        self.assertEqual({SIDE[number] for number in range(60, 64)}, {LEFT + RIGHT - SIDE[59]})
        self.assertNotEqual(SIDE[A], SIDE[B])
        made, numbers = chart([note(480 * place, number) for place, number in enumerate(range(55, 64))])
        self.assertEqual([(row["call_time"], row["note_position"]) for row in made["live_notes"]],
                         [(500 * place, SIDE[number]) for place, number in enumerate(range(55, 64))])
        self.assertEqual((numbers["records"], numbers["taps"], numbers["holds"], numbers["skipped"]), (9, 9, 0, 0))

    def test_the_filter_keeps_three_ranges(self):
        kept = [number for number in range(200) if 0 <= number - convert.NOTE_FIRST <= 32
                and convert.NOTE_FILTER >> (number - convert.NOTE_FIRST) & 1]
        self.assertEqual(kept, [*range(43, 52), *range(54, 65), *range(67, 76)])
        self.assertEqual(sorted(set(kept) - set(SPECIAL)), list(range(55, 64)))

    def test_a_note_number_the_filter_rejects_is_skipped_and_counted(self):
        rows = [note(0, A)] + [note(480 + place, number, gate, 1) for place, number in enumerate(REJECTED)
                               for gate in (0, 240)] + [note(960, B, 240)]
        made, numbers = chart(rows)
        self.assertEqual([(row["call_time"], row["note_type"], row["note_position"]) for row in made["live_notes"]],
                         [(0, 1, SIDE[A]), (1000, 2, SIDE[B]), (1250, 3, SIDE[B])])
        counted = {"records": 2 + 2 * len(REJECTED), "taps": 1, "holds": 1, "skipped": 2 * len(REJECTED)}
        self.assertEqual(numbers, {"lead": 0, **counted, "notes": 3, "first": 0, "last": 1250, "channels": {"1": counted}})

    def test_a_special_note_number_is_refused(self):
        for number in SPECIAL:
            for gate in (120, 240):
                with self.subTest(number=number, gate=gate):
                    text = first_line(self, convert.SPECIAL_NOTE, chart, [note(0, A), note(960, number, gate)])
                    self.assertIn(f"note number {number}", text)

    def test_only_kind_0_records_are_notes(self):
        rows = [tempo(0, 500000), (3, 0, 55, 100, 120), (4, 0, 56, 100, 120), (1, 0, 57, 100, 120), (5, 0, 43, 1, 240),
                note(480, A)]
        made, numbers = chart(rows)
        self.assertEqual(len(made["live_notes"]), 1)
        self.assertEqual((numbers["records"], numbers["taps"], numbers["skipped"]), (1, 1, 0))

    def test_the_first_score_is_the_channel_1_score(self):
        for channel in (0, 2, 3, 4, 5, 6, 7):
            with self.subTest(channel=channel):
                first_line(self, convert.NOT_A_CHART, chart, [note(0, A)], channel=channel)
                first_line(self, convert.NOT_A_CHART, convert.convert_score, score([tempo(0, 500000), note(0, A)], channel),
                           [score([note(0, A)], 2), score([], 3), score([], 4)])

    def test_a_chart_without_a_note_is_refused(self):
        first_line(self, convert.NO_NOTES, chart, [])
        first_line(self, convert.NO_NOTES, chart, [note(0, 0), (4, 0, 55, 100, 120)])

    def test_gate_thresholds(self):
        gates = (0, 60, 80, 120, 121, 240)
        made = notes([note(4800 * place, A, gate) for place, gate in enumerate(gates)])
        kinds = {time // 5000: [] for time, _, _ in made}
        for time, kind, _ in made:
            kinds[time // 5000].append(kind)
        self.assertEqual([kinds[place] for place in range(6)], [[1], [1], [1], [1], [2, 3], [2, 3]])
        self.assertIn((20000 + 126, 3, SIDE[A]), made)                      # ms(19200 + 121), 126.04 + 0.5
        self.assertIn((25000 + 250, 3, SIDE[A]), made)

    def test_the_threshold_is_a_quarter_of_the_division_cut_to_a_whole(self):
        for division, tap, long in ((480, 120, 121), (240, 60, 61), (481, 120, 121), (483, 120, 121), (484, 121, 122),
                                    (960, 240, 241), (3, 0, 1), (4, 1, 2)):
            with self.subTest(division=division):
                self.assertEqual([kind for _, kind, _ in notes([note(0, A, tap)], division=division)], [1])
                self.assertEqual([kind for _, kind, _ in notes([note(0, A, long)], division=division)], [2, 3])

    def test_a_gate_the_game_reads_as_a_negative_number_is_a_tap(self):
        """0xa1690 compares the gate as a signed 32-bit number, so 0x80000000 and more is less than any quarter."""
        for gate in (0x80000000, 0x80000079, 0x800000F0, 0xC0000000, 0xFFFFFF10, 0xFFFFFFFF):
            for velocity in (100, 97, 1):
                for division in (480, 3, 0x7FFFFFFF):
                    with self.subTest(gate=gate, velocity=velocity, division=division):
                        made, numbers = chart([note(0, B, 0), note(division, A, gate, velocity)], division=division)
                        self.assertEqual([(row["call_time"], row["note_type"], row["note_position"])
                                          for row in made["live_notes"]], [(0, 1, SIDE[B]), (500, 1, SIDE[A])])
                        self.assertEqual((numbers["taps"], numbers["holds"], numbers["skipped"]), (2, 0, 0))

    def test_the_largest_gate_is_a_long_note(self):
        self.assertEqual(notes([tempo(0, 480), note(0, A, 0x7FFFFFFF)]), [(0, 2, SIDE[A]), (2147484, 3, SIDE[A])])

    def test_only_a_long_note_needs_its_last_tick(self):
        """tick + gate is read for the end of a long note alone: a tap may have any gate up to its quarter."""
        self.assertEqual(notes([tempo(0, 480), note(0x7FFFFFFF, A, 120)]), [(2147484, 1, SIDE[A])])
        self.assertEqual(notes([tempo(0, 480), note(0x7FFFFFFF, A, 1)]), [(2147484, 1, SIDE[A])])
        self.assertEqual(notes([tempo(0, 480), note(0x7FFFFF87, A, 120)]), [(2147484, 1, SIDE[A])])
        for row in (note(0x7FFFFFFF, A, 121), note(0x7FFFFF87, A, 121), note(1, A, 0x7FFFFFFF)):
            with self.subTest(row=row):
                text = first_line(self, convert.NO_TIME, chart, [tempo(0, 480), row])
                self.assertIn(f"channel 1, record 1, tick {row[1]}, note number {A}", text)

    def test_velocity_97_is_velocity_100(self):
        def rows(velocity):
            return [note(0, A, 120, velocity), note(480, B, 240, velocity), note(1920, 59, 0, velocity)]
        expected = chart(rows(100))
        for velocity in (97, 0, 2, 9, 40, 90, 127, 255, 0xFFFFFFFF):
            with self.subTest(velocity=velocity):
                self.assertEqual(chart(rows(velocity)), expected)

    def test_velocity_1_is_refused_on_a_long_note_only(self):
        self.assertEqual(notes([note(0, A, 120, 1), note(480, B, 0, 1)]), notes([note(0, A), note(480, B, 0)]))
        for gate in (121, 240, 4800):
            with self.subTest(gate=gate):
                text = first_line(self, convert.FLAGGED_LONG, chart, [note(0, A), note(960, B, gate, 1)])
                self.assertIn("record 2, tick 960", text)

    def test_the_lead_is_added_to_every_time(self):
        rows = [note(480, A), note(960, B, 480), note(4800, A)]
        plain, _ = chart(rows)
        late, numbers = chart(rows, lead=4768)
        self.assertEqual([row["call_time"] for row in plain["live_notes"]], [500, 1000, 1500, 5000])
        self.assertEqual([row["call_time"] for row in late["live_notes"]], [5268, 5768, 6268, 9768])
        self.assertEqual((numbers["lead"], numbers["first"], numbers["last"]), (4768, 5268, 9768))

    def test_a_hold_ends_at_the_time_of_its_last_tick(self):
        """ms(tick + gate) through the tempo map: not ms(tick) + gate, and not the gate at the starting tempo."""
        rows = [tempo(0, 500000), tempo(480, 1000000), note(0, A, 960), note(240, B, 480)]
        self.assertEqual(notes(rows), sorted([(0, 2, SIDE[A]), (1500, 3, SIDE[A]), (250, 2, SIDE[B]), (1000, 3, SIDE[B])]))
        # rounded once at the end: 1041.67 us x 121 ticks after tick 1 is 127.08 ms from 1.04 ms
        self.assertEqual(notes([note(1, A, 121)]), [(1, 2, SIDE[A]), (127, 3, SIDE[A])])
        self.assertEqual(notes([note(3, A, 477)], lead=10), [(13, 2, SIDE[A]), (510, 3, SIDE[A])])

    def test_every_note_has_the_constant_fields(self):
        made, _ = chart([note(0, A), note(480, B, 480), note(480, 59)])
        self.assertEqual(list(made), ["live_difficulty_id", "live_notes", "live_wave_settings", "note_gimmicks",
                                      "stage_gimmick_dict"])
        self.assertEqual((made["live_difficulty_id"], made["live_wave_settings"], made["note_gimmicks"],
                          made["stage_gimmick_dict"]), (0, [], [], []))
        for place, row in enumerate(made["live_notes"], 1):
            self.assertEqual(list(row), ["id", "call_time", "note_type", "note_position", "gimmick_id", "note_action",
                                         "wave_id", "note_random_drop_color", "auto_judge_type"])
            self.assertEqual(row["id"], place)
            self.assertEqual({key: row[key] for key in CONSTANT}, CONSTANT)
            self.assertTrue(all(type(value) is int for value in row.values()))

    def test_order_at_one_time(self):
        """Left before right; on one side the end of a hold, then a tap, then the start of a hold."""
        left, right = (next(number for number in (A, B) if SIDE[number] == side) for side in (LEFT, RIGHT))
        rows = [note(960, right, 480), note(960, left, 480), note(960, right), note(960, left),
                note(0, right, 960), note(0, left, 960), note(1440, right), note(480, left)]
        self.assertEqual(notes(rows), [
            (0, 2, LEFT), (0, 2, RIGHT), (500, 1, LEFT),
            (1000, 3, LEFT), (1000, 1, LEFT), (1000, 2, LEFT), (1000, 3, RIGHT), (1000, 1, RIGHT), (1000, 2, RIGHT),
            (1500, 3, LEFT), (1500, 3, RIGHT), (1500, 1, RIGHT)])
        self.assertEqual([row["id"] for row in chart(rows)[0]["live_notes"]], list(range(1, 13)))

    def test_the_order_does_not_follow_the_file(self):
        rows = [note(960, B), note(0, A, 960), note(480, A), note(0, B)]
        self.assertEqual(notes(rows), notes(list(reversed(rows))))
        self.assertEqual([time for time, _, _ in notes(rows)], [0, 0, 500, 1000, 1000])

    def test_nothing_is_merged_or_dropped(self):
        rows = [note(0, A), note(0, A), note(0, 59), note(0, A, 240), note(0, A, 240), note(60, A), note(0, B, 960)]
        made, numbers = chart(rows)
        self.assertEqual((numbers["taps"], numbers["holds"], numbers["notes"]), (4, 3, 10))
        self.assertEqual(len(made["live_notes"]), 10)
        self.assertEqual(sum(row["note_type"] == 2 for row in made["live_notes"]),
                         sum(row["note_type"] == 3 for row in made["live_notes"]))


class ChannelTests(unittest.TestCase):
    def test_the_records_of_the_channels_2_3_and_4_are_notes(self):
        one = [note(480, A), note(960, B, 480), note(960, 0)]
        others = {2: [note(1920, A)], 3: [note(2400, B, 480), note(2400, 1), note(2880, 59, 0, 97)],
                  4: [(4, 0, 55, 100, 120), (3, 0, 55, 100, 120), note(3840, 63, 121), note(5000, 200)]}
        made, numbers = chart_set(one, others)
        self.assertEqual([(row["call_time"], row["note_type"], row["note_position"]) for row in made["live_notes"]],
                         [(500, 1, SIDE[A]), (1000, 2, SIDE[B]), (1500, 3, SIDE[B]), (2000, 1, SIDE[A]),
                          (2500, 2, SIDE[B]), (3000, 3, SIDE[B]), (3000, 1, SIDE[59]), (4000, 2, SIDE[63]),
                          (4126, 3, SIDE[63])])
        self.assertEqual([row["id"] for row in made["live_notes"]], list(range(1, 10)))
        self.assertEqual(numbers, {"lead": 0, "records": 9, "taps": 3, "holds": 3, "skipped": 3, "notes": 9, "first": 500,
                                   "last": 4126,
                                   "channels": {"1": {"records": 3, "taps": 1, "holds": 1, "skipped": 1},
                                                "2": {"records": 1, "taps": 1, "holds": 0, "skipped": 0},
                                                "3": {"records": 3, "taps": 1, "holds": 1, "skipped": 1},
                                                "4": {"records": 2, "taps": 0, "holds": 1, "skipped": 1}}})
        self.assertEqual(list(numbers["channels"]), ["1", "2", "3", "4"])

    def test_every_channel_alone_gives_the_notes_channel_1_would(self):
        rows = [note(0, 63), note(480, 55, 480), note(480, 59), note(1440, 60, 121), note(1920, 0), note(2400, 58, 120, 1)]
        alone, numbers = chart(rows)
        for channel in (2, 3, 4):
            with self.subTest(channel=channel):
                made, counted = chart_set([], {channel: rows})
                self.assertEqual(made, alone)
                self.assertEqual(counted, {**numbers, "channels": {"1": {"records": 0, "taps": 0, "holds": 0, "skipped": 0},
                                                                   str(channel): numbers["channels"]["1"]}})

    def test_the_scores_given_are_the_channels_that_are_counted(self):
        self.assertEqual(list(chart([note(0, A)])[1]["channels"]), ["1"])
        self.assertEqual(list(chart_set([note(0, A)], {4: [], 7: [], 2: []})[1]["channels"]), ["1", "2", "4"])

    def test_the_tempo_and_the_lead_are_those_of_channel_1(self):
        one = [tempo(0, 500000), tempo(960, 1000000), note(0, A)]
        expected = [(4768, 1, SIDE[A]), (5268, 1, SIDE[B]), (6768, 2, SIDE[B]), (7768, 3, SIDE[B]), (9768, 1, SIDE[A])]
        rows = [note(480, B), note(1440, B, 480), note(2880, A)]
        for channel in (2, 3, 4):
            with self.subTest(channel=channel):
                self.assertEqual(set_notes(one, {channel: rows}, lead=4768), expected)
                # The tempo rows may stand anywhere among the notes, and only their tick and tempo are rows.
                mixed = [rows[0], (2, 0, 500000, 7, 9), rows[1], tempo(960, 1000000), rows[2]]
                other = bytearray(scd(mixed, lead=4768, channel=channel))
                struct.pack_into("<I", other, 12, 123456)                   # the header's tempo and X are not read
                struct.pack_into("<I", other, 24, 7)
                made, numbers = convert.convert_score(convert.read_score(scd(one, lead=4768)),
                                                      [convert.read_score(bytes(other))])
                self.assertEqual([(row["call_time"], row["note_type"], row["note_position"])
                                  for row in made["live_notes"]], expected)
                self.assertEqual(numbers["lead"], 4768)

    def test_a_channel_2_3_or_4_score_with_another_tempo_lead_or_division_is_refused(self):
        """The game times every note by channel 1. No original chart has a channel that differs, so none is made."""
        one = [tempo(0, 500000), tempo(960, 1000000), note(0, A)]
        rows = [note(480, B), note(1440, B, 480), note(2880, A)]
        tempos = {"none": [], "another": [tempo(0, 500000), tempo(960, 1000001)],
                  "another tick": [tempo(0, 500000), tempo(961, 1000000)], "one less": [tempo(0, 500000)],
                  "one more, after the notes": [tempo(0, 500000), tempo(960, 1000000), tempo(96000, 1000000)],
                  "one twice": [tempo(0, 500000), tempo(960, 1000000), tempo(960, 1000000)],
                  "another order": [tempo(960, 1000000), tempo(0, 500000)]}
        for channel in (2, 3, 4):
            first = convert.read_score(scd(one, lead=4768))
            for case, own in tempos.items():
                with self.subTest(channel=channel, tempo=case):
                    text = first_line(self, convert.OTHER_TIME, convert.convert_score, first,
                                      [score([*own, *rows], channel, lead=4768)])
                    self.assertEqual(text.split("\n")[1], f"channel {channel}: tempo rows")
            for lead in (0, 4767, 4769, 0xFFFFFFFF):
                with self.subTest(channel=channel, lead=lead):
                    text = first_line(self, convert.OTHER_TIME, convert.convert_score, first,
                                      [score([*one[:2], *rows], channel, lead=lead)])
                    self.assertEqual(text.split("\n")[1], f"channel {channel}: lead")
            for division in (240, 479, 481, 960, 0, 0x80000000, 0xFFFFFFFF):
                with self.subTest(channel=channel, division=division):
                    text = first_line(self, convert.OTHER_TIME, convert.convert_score, first,
                                      [score([*one[:2], *rows], channel, lead=4768, division=division)])
                    self.assertEqual(text.split("\n")[1], f"channel {channel}: division")
            with self.subTest(channel=channel, case="all three"):
                text = first_line(self, convert.OTHER_TIME, convert.convert_score, first,
                                  [score(rows, channel, lead=1, division=240)])
                self.assertEqual(text.split("\n")[1], f"channel {channel}: tempo rows, lead, division")
            with self.subTest(channel=channel, case="without a note"):
                first_line(self, convert.OTHER_TIME, convert.convert_score, first, [score([], channel, lead=4768)])
                first_line(self, convert.OTHER_TIME, convert.convert_score, first, [score(one[:2], channel)])
        with self.subTest(case="the first channel that differs is named"):
            others = [score([*one[:2], *rows], 2, lead=4768), score(rows, 4, lead=4768), score(rows, 3, lead=4768)]
            text = first_line(self, convert.OTHER_TIME, convert.convert_score, first, others)
            self.assertEqual(text.split("\n")[1], "channel 3: tempo rows")
        self.assertEqual(convert.OTHER_TIME.count("\n"), 0)

    def test_the_tempo_lead_and_division_of_the_channels_5_6_and_7_are_not_compared(self):
        one = convert.read_score(scd([tempo(0, 500000), tempo(960, 1000000), note(0, A)], lead=4768))
        for channel in (5, 6, 7):
            for own in ([], [tempo(0, 250000)], [tempo(0, 500000), tempo(960, 1000000), tempo(1920, 1)]):
                for lead, division in ((0, 480), (4768, 240), (0xFFFFFFFF, 0), (9, 0x80000000)):
                    with self.subTest(channel=channel, own=own, lead=lead, division=division):
                        self.assertEqual(convert.convert_score(one, [score(own, channel, lead=lead, division=division)]),
                                         convert.convert_score(one))

    def test_the_ticks_of_all_channels_are_counted_with_the_division_of_channel_1(self):
        self.assertEqual(set_notes([note(480, A, 0)], {2: [note(480, B, 0)]}, division=240),
                         sorted([(1000, 1, SIDE[A]), (1000, 1, SIDE[B])], key=lambda row: row[2]))

    def test_the_long_rule_of_the_other_channels_is_that_of_the_division(self):
        """0xa13ac reads the division of the file a record is of, which is that of channel 1 in every chart."""
        for division, tap, long in ((480, 120, 121), (960, 240, 241), (240, 60, 61), (481, 120, 121), (484, 121, 122),
                                    (3, 0, 1)):
            def time(tick):
                return game_milliseconds([(0, 500000)], division, tick)
            for channel in (2, 3, 4):
                with self.subTest(division=division, channel=channel):
                    made, numbers = chart_set([note(0, A, long), note(10 * division, A, tap)],
                                              {channel: [note(2 * division, B, tap), note(4 * division, B, long)]},
                                              division=division)
                    self.assertEqual([(row["call_time"], row["note_type"]) for row in made["live_notes"]],
                                     [(0, 2), (time(long), 3), (1000, 1), (2000, 2), (time(4 * division + long), 3),
                                      (5000, 1)])
                    self.assertEqual(numbers["channels"][str(channel)], {"records": 2, "taps": 1, "holds": 1, "skipped": 0})

    def test_the_channels_are_sorted_as_one_chart(self):
        """By time, then side, then the end of a hold, a tap and a start - whatever the channel."""
        left, right = (next(number for number in (A, B) if SIDE[number] == side) for side in (LEFT, RIGHT))
        one = [note(960, left, 480), note(960, right), note(2880, left)]
        others = {2: [note(960, left), note(480, right, 480), note(1920, right)],
                  3: [note(0, left, 960), note(960, right, 480)], 4: [note(240, right), note(960, left, 0)]}
        expected = [(0, 2, LEFT), (250, 1, RIGHT), (500, 2, RIGHT),
                    (1000, 3, LEFT), (1000, 1, LEFT), (1000, 1, LEFT), (1000, 2, LEFT),
                    (1000, 3, RIGHT), (1000, 1, RIGHT), (1000, 2, RIGHT),
                    (1500, 3, LEFT), (1500, 3, RIGHT), (2000, 1, RIGHT), (3000, 1, LEFT)]
        self.assertEqual(set_notes(one, others), expected)
        made = chart_set(one, others)[0]
        self.assertEqual([row["id"] for row in made["live_notes"]], list(range(1, 15)))
        turned = {2: others[4], 3: others[2], 4: others[3]}
        self.assertEqual(chart_set(one, turned)[0], made)
        self.assertEqual(chart_set(others[3], {2: one, 3: others[4], 4: others[2]})[0], made)

    def test_the_order_of_the_scores_given_does_not_count(self):
        one = convert.read_score(scd([tempo(0, 500000), note(0, A)]))
        others = [score([tempo(0, 500000), note(480 * channel, B, 240)], channel) for channel in (2, 3, 4)]
        others += [score([], 6), score([], 7)]
        expected = convert.convert_score(one, others)
        self.assertEqual(convert.convert_score(one, reversed(others)), expected)
        self.assertEqual(convert.convert_score(one, iter(others[1:] + others[:1])), expected)

    def test_nothing_of_the_channels_is_merged_or_dropped(self):
        rows = [note(0, A), note(0, A, 240), note(0, 59)]
        made, numbers = chart_set(rows, {2: rows, 3: rows, 4: rows})
        self.assertEqual((numbers["taps"], numbers["holds"], numbers["notes"], len(made["live_notes"])), (8, 4, 16, 16))
        self.assertEqual([row["note_type"] for row in made["live_notes"]], [1] * 8 + [2] * 4 + [3] * 4)

    def test_a_note_in_channel_6_or_7_is_refused(self):
        for channel in (6, 7):
            for number in (*range(55, 64), *SPECIAL):
                for gate, velocity in ((0, 100), (120, 1), (240, 1)):
                    with self.subTest(channel=channel, number=number, gate=gate):
                        text = first_line(self, convert.OTHER_NOTE, chart_set, [note(0, A)],
                                          {channel: [tempo(0, 500000), note(480, number, gate, velocity)]})
                        self.assertIn(f"channel {channel}, record 1, tick 480, note number {number}", text)
            with self.subTest(channel=channel, case="no note"):
                rows = [note(0, number, 240, 1) for number in REJECTED] + [(kind, 0, 55, 1, 240) for kind in (1, 2, 3, 4, 5)]
                self.assertEqual(chart_set([note(0, A)], {channel: rows}), chart([note(0, A)]))

    def test_channel_5_is_not_read(self):
        rows = [note(0, 55), note(0, 43, 240, 1), note(0, 64), note(0x80000000, 59, 0x80000000), note(0, 0)]
        self.assertEqual(chart_set([note(0, A)], {5: rows}), chart([note(0, A)]))
        self.assertEqual(convert.convert_score(convert.read_score(scd([tempo(0, 500000), note(0, A)])),
                                               [score(rows, 5, division=0, lead=0xFFFFFFFF)]), chart([note(0, A)]))

    def test_scores_that_are_not_the_channels_of_one_chart_are_refused(self):
        one = convert.read_score(scd([tempo(0, 500000), note(0, A)]))
        for channel in (0, 1, 8, 255, 0xFFFFFFFF):
            with self.subTest(channel=channel):
                text = first_line(self, convert.OTHER_CHANNEL, convert.convert_score, one, [score([note(0, B)], channel)])
                self.assertIn(f"channel {channel}", text)
        for channel in (2, 3, 4, 5, 6, 7):
            with self.subTest(twice=channel):
                text = first_line(self, convert.OTHER_CHANNEL, convert.convert_score, one,
                                  [score([], channel), score([], 9 - channel), score([], channel)])
                self.assertIn(f"channel {channel}", text)

    def test_what_is_refused_in_channel_1_is_refused_in_the_other_channels(self):
        for channel in (2, 3, 4):
            cases = {convert.SPECIAL_NOTE: [note(480, number) for number in SPECIAL],
                     convert.FLAGGED_LONG: [note(480, B, 121, 1), note(480, B, 4800, 1)],
                     convert.NO_TIME: [note(0x80000000, B), note(480, B, 0x7FFFFFFF), note(0x7FFFFFFF, B, 240)]}
            for sentence, rows in cases.items():
                for row in rows:
                    with self.subTest(channel=channel, row=row):
                        text = first_line(self, sentence, chart_set, [note(0, A)], {channel: [note(0, A), row]})
                        self.assertIn(f"channel {channel}, record 2, tick {row[1]}, note number {row[2]}", text)
            with self.subTest(channel=channel, case="tap of velocity 1"):
                self.assertEqual(set_notes([note(0, A)], {channel: [note(480, B, 120, 1)]}),
                                 [(0, 1, SIDE[A]), (500, 1, SIDE[B])])
            for gate in (0x80000000, 0xFFFFFFFF):
                with self.subTest(channel=channel, case="tap of a gate below zero", gate=gate):
                    self.assertEqual(set_notes([note(0, A)], {channel: [note(480, B, gate, 1)]}),
                                     [(0, 1, SIDE[A]), (500, 1, SIDE[B])])

    def test_a_chart_needs_a_note_in_one_of_the_four_channels(self):
        first_line(self, convert.NO_NOTES, chart_set, [], {2: [], 3: [note(0, 0)], 4: [(4, 0, 55, 100, 120)]})
        first_line(self, convert.NO_NOTES, chart_set, [], {5: [note(0, 55)], 6: [note(0, 0)]})
        for channel in (2, 3, 4):
            with self.subTest(channel=channel):
                self.assertEqual(set_notes([], {channel: [note(480, A)]}), [(500, 1, SIDE[A])])

    def test_the_time_of_the_other_channels_is_the_games_float32_time(self):
        """The ticks of test_float32_rate and test_float32_segment_start, in another channel."""
        for tempos, tick, game in (([(0, 333333)], 38659, 26846), ([(0, 631578)], 13175, 17335),
                                   ([(0, 500000), (200000, 400000)], 200005, 208337),
                                   ([(0, 600000), (99999, 500000)], 149169, 176217)):
            for channel in (2, 3, 4):
                with self.subTest(tempos=tempos, channel=channel):
                    one = [tempo(*row) for row in tempos]
                    self.assertEqual(set_notes(one, {channel: [note(tick, A), note(0, B, tick)]}, lead=9),
                                     [(9, 2, SIDE[B]), *sorted([(game + 9, 1, SIDE[A]), (game + 9, 3, SIDE[B])],
                                                               key=lambda row: (row[2], row[1] != 3))])


class SongTests(unittest.TestCase):
    def test_the_five_arcade_sets_of_a_song_archive(self):
        self.assertEqual(convert.SETS, TYPES)
        charts = convert.convert_song(song("0220"))
        self.assertEqual(list(charts), ["00", "01", "02", "03", "04"])
        members = scores("0220")
        for chart_set, (made, numbers, name, raw) in charts.items():
            self.assertEqual(name, f"score_0220_{chart_set}_test_song_ch1.scd")
            self.assertEqual(raw, members[name])
            files = {channel: f"score_0220_{chart_set}_test_song_ch{channel}.scd" for channel in "1234567"}
            expected = set_numbers(chart_set)
            expected["channels"] = {channel: {"score": files[channel],
                                              "sha256": hashlib.sha256(members[files[channel]]).hexdigest(), **row}
                                    for channel, row in expected["channels"].items()}
            self.assertEqual(numbers, expected)
            self.assertEqual([list(row) for row in numbers["channels"].values()],
                             [["score", "sha256", "records", "taps", "holds", "skipped"]] * 4)
            again, counted = convert.convert_score(convert.read_score(raw),
                                                   [convert.read_score(members[files[channel]]) for channel in "765432"])
            self.assertEqual((made, set_numbers(chart_set)), (again, counted))
            lead = 1000 + int(chart_set)
            self.assertEqual([(row["call_time"], row["note_type"], row["note_position"])
                              for row in made["live_notes"][-5:]],
                             [(lead + 12000, 1, LEFT), (lead + 12000, 1, RIGHT), (lead + 13000, 2, RIGHT),
                              (lead + 13500, 3, RIGHT), (lead + 14000, 1, RIGHT)])
        self.assertEqual(convert.song_code(charts), "0220")

    def test_a_score_pac_alone_and_wrapped_archives(self):
        expected = convert.convert_song(song("0220"))
        inner = arc(scores("0220"))
        self.assertEqual(convert.convert_song(inner), expected)
        self.assertEqual(convert.convert_song(cmp(inner)), expected)
        self.assertEqual(convert.convert_song(cmp(arc({"score.pac": cmp(inner, b"zlib")}), b"zlib")), expected)
        packed = arc({name: cmp(data) for name, data in scores("0220").items()})
        self.assertEqual(convert.convert_song(packed), expected)

    def test_a_missing_set_is_not_in_the_result(self):
        self.assertEqual(list(convert.convert_song(song("0220", sets=("00", "02", "04", "10")))), ["00", "02", "04"])
        self.assertEqual(convert.convert_song(song("0220", sets=("10", "11", "12", "13"))), {})
        self.assertEqual(convert.convert_song(arc({"scene.pac": b"x"})), {})
        first_line(self, convert.NO_SETS, convert.song_code, {})

    def test_charts_of_two_songs_or_two_scores_of_one_set_are_refused(self):
        first_line(self, convert.OTHER_CHARTS, convert.convert_song, arc({**scores("0220"), **scores("0230", sets=("01",))}))
        first_line(self, convert.OTHER_CHARTS, convert.convert_song,
                   arc({**scores("0220"), **scores("0220", sets=("03",), token="other")}))

    def test_a_refusal_names_the_score(self):
        rows = {"03": [tempo(0, 500000), note(0, A), note(480, 64)]}
        text = first_line(self, convert.SPECIAL_NOTE, convert.convert_song, song("0220", rows=rows))
        self.assertTrue(text.endswith("score_0220_03_test_song_ch1.scd"))
        text = first_line(self, convert.DAMAGED_SCORE, convert.convert_song,
                          arc({**scores("0220"), "score_0220_01_test_song_ch1.scd": scd([note(0, A)], count=9)}))
        self.assertIn("score_0220_01_test_song_ch1.scd", text)

    def test_the_sets_10_to_13_the_lyrics_and_channel_5_are_not_read(self):
        members = scores("0220")
        for name in members:
            if "_ch5" in name or name.split("_")[2] in ("10", "11", "12", "13", "lyrics"):
                members[name] = b"not a score"
        self.assertEqual(convert.convert_song(arc(members)), convert.convert_song(song("0220")))

    def test_a_set_without_its_channel_2_3_or_4_score_is_refused(self):
        whole = convert.convert_song(song("0220"))
        for chart_set in ("00", "03"):
            for channel in (2, 3, 4):
                with self.subTest(chart_set=chart_set, channel=channel):
                    members = scores("0220")
                    del members[f"score_0220_{chart_set}_test_song_ch{channel}.scd"]
                    text = first_line(self, convert.NO_CHANNEL, convert.convert_song, arc(members))
                    self.assertTrue(text.endswith(f"score_0220_{chart_set}_test_song_ch{channel}.scd"))
        members = scores("0220")
        members["score_0220_02_other_ch3.scd"] = members.pop("score_0220_02_test_song_ch3.scd")     # another name
        first_line(self, convert.NO_CHANNEL, convert.convert_song, arc(members))
        members = {name: data for name, data in scores("0220").items() if name[-5] in "1"}
        first_line(self, convert.NO_CHANNEL, convert.convert_song, arc(members))
        for missing in ("5", "6", "7", "567"):
            with self.subTest(missing=missing):
                members = {name: data for name, data in scores("0220").items() if name[-5] not in missing}
                self.assertEqual(convert.convert_song(arc(members)), whole)

    def test_a_set_without_its_channel_1_score_is_not_there(self):
        members = scores("0220")
        del members["score_0220_03_test_song_ch1.scd"]
        self.assertEqual(list(convert.convert_song(arc(members))), ["00", "01", "02", "04"])

    def test_the_other_channels_give_notes_at_the_times_of_channel_1(self):
        """A tempo change in channel 1, which the scores made here have in their other channels too."""
        rows = {"02": [tempo(0, 500000), tempo(11520, 1000000), note(0, A), note(11520, B, 1920)]}
        made, numbers, _, _ = convert.convert_song(song("0220", rows=rows))["02"]
        self.assertEqual([(row["call_time"], row["note_type"], row["note_position"]) for row in made["live_notes"]],
                         [(1002, 1, SIDE[A]), (13002, 1, LEFT), (13002, 2, SIDE[B]), (13002, 1, RIGHT), (15002, 2, RIGHT),
                          (16002, 3, RIGHT), (17002, 3, SIDE[B]), (17002, 1, RIGHT)])
        self.assertEqual((numbers["lead"], numbers["first"], numbers["last"]), (1002, 1002, 17002))

    def test_a_note_in_channel_6_or_7_is_refused(self):
        whole = convert.convert_song(song("0220"))
        for channel in (6, 7):
            for number in (55, 59, 63, 43, 54, 64, 75):
                for gate in (120, 240):
                    with self.subTest(channel=channel, number=number, gate=gate):
                        rows = {("01", channel): [tempo(0, 500000), note(0, 0), note(960, number, gate)]}
                        text = first_line(self, convert.OTHER_NOTE, convert.convert_song, song("0220", rows=rows))
                        self.assertIn(f"channel {channel}, record 2, tick 960, note number {number}", text)
                        self.assertTrue(text.endswith("score_0220_01_test_song_ch1.scd"))
            with self.subTest(channel=channel, case="no note"):
                rows = {(chart_set, channel): [note(0, number, 240, 1) for number in REJECTED]
                        + [(kind, 0, 55, 100, 120) for kind in (1, 2, 3, 4, 5)] for chart_set in TYPES}
                self.assertEqual({key: value[:2] for key, value in convert.convert_song(song("0220", rows=rows)).items()},
                                 {key: value[:2] for key, value in whole.items()})

    def test_a_score_of_another_channel_than_its_name_says_is_refused(self):
        whole = convert.convert_song(song("0220"))
        for channel in (2, 3, 4, 6, 7):
            for header in (0, 1, 5, 8, 2 if channel != 2 else 3):
                with self.subTest(channel=channel, header=header):
                    members = scores("0220")
                    name = f"score_0220_04_test_song_ch{channel}.scd"
                    members[name] = scd([tempo(0, 500000)], channel=header)
                    text = first_line(self, convert.OTHER_CHANNEL, convert.convert_song, arc(members))
                    self.assertTrue(text.endswith(f"channel {header}\n{name}"))
        members = scores("0220")
        members["score_0220_04_test_song_ch1.scd"] = scd([tempo(0, 500000), note(0, A)], channel=2)
        text = first_line(self, convert.NOT_A_CHART, convert.convert_song, arc(members))
        self.assertTrue(text.endswith("score_0220_04_test_song_ch1.scd"))
        members = scores("0220")
        members["score_0220_04_test_song_ch5.scd"] = scd([tempo(0, 500000), note(0, A)], channel=2)
        self.assertEqual(convert.convert_song(arc(members)), whole)

    def test_a_damaged_score_of_another_channel_is_refused_by_its_name(self):
        for channel in (2, 3, 4, 6, 7):
            with self.subTest(channel=channel):
                members = scores("0220")
                name = f"score_0220_00_test_song_ch{channel}.scd"
                members[name] = members[name][:-1]
                text = first_line(self, convert.DAMAGED_SCORE, convert.convert_song, arc(members))
                self.assertTrue(text.endswith(name))
                members[name] = b"not a score"
                first_line(self, convert.NOT_A_SCORE, convert.convert_song, arc(members))

    def test_a_refusal_in_another_channel_names_the_channel(self):
        for channel in (2, 3, 4):
            for sentence, row in ((convert.SPECIAL_NOTE, note(480, 64)), (convert.FLAGGED_LONG, note(480, A, 240, 1)),
                                  (convert.NO_TIME, note(0x80000000, A))):
                with self.subTest(channel=channel, sentence=sentence):
                    rows = {("03", channel): [note(0, B), row]}
                    text = first_line(self, sentence, convert.convert_song, song("0220", rows=rows))
                    self.assertIn(f"channel {channel}, record 2, tick ", text)

    def test_a_set_whose_other_channel_has_another_tempo_lead_or_division_is_refused(self):
        whole = convert.convert_song(song("0220"))
        for channel in (2, 3, 4):
            name = f"score_0220_03_test_song_ch{channel}.scd"
            lead = 1003
            for what, data in {"tempo rows": scd([tempo(0, 250000), note(480, A)], lead=lead, channel=channel),
                               "lead": scd([tempo(0, 500000), note(480, A)], lead=7 * channel, channel=channel),
                               "division": scd([tempo(0, 500000), note(480, A)], lead=lead, channel=channel,
                                               division=240)}.items():
                with self.subTest(channel=channel, what=what):
                    text = first_line(self, convert.OTHER_TIME, convert.convert_song,
                                      arc({**scores("0220"), name: data}))
                    self.assertEqual(text.split("\n")[1:], [f"channel {channel}: {what}",
                                                           "score_0220_03_test_song_ch1.scd"])
        for chart_set in ("10", "11", "12", "13"):                         # the sets that are not read
            name = f"score_0220_{chart_set}_test_song_ch2.scd"
            self.assertEqual(convert.convert_song(arc({**scores("0220"), name: scd([tempo(0, 1)], lead=1, channel=2)})),
                             whole)


class PackageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.sources = {code: song(code) for code in ("0230", "0220")}
        self.songs = {code: (f"{code}.pac", hashlib.sha256(data).hexdigest(), convert.convert_song(data))
                      for code, data in self.sources.items()}

    def tree(self, folder):
        return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}

    def test_layout_and_manifest(self):
        manifest = convert.write_package(self.root / "out", self.songs)
        files = self.tree(self.root / "out")
        self.assertEqual(sorted(files), sorted(["charts.json"] + [f"{code}/{chart_set}.json" for code in ("0220", "0230")
                                                                 for chart_set in TYPES]))
        self.assertEqual(json.loads(files["charts.json"]), manifest)
        self.assertEqual(files["charts.json"],
                         (json.dumps(manifest, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
        self.assertEqual(list(manifest), ["schema", "format", "converter", "note_side", "songs"])
        self.assertEqual((manifest["schema"], manifest["format"], manifest["converter"]), (1, "elichika-sifac-charts", 1))
        self.assertEqual(manifest["note_side"], {str(number): SIDE[number] for number in range(55, 64)})
        self.assertEqual(list(manifest["songs"]), ["0220", "0230"])
        members = scores("0220")
        for code, entry in manifest["songs"].items():
            self.assertEqual(entry["source"], {"file": f"{code}.pac",
                                               "sha256": hashlib.sha256(self.sources[code]).hexdigest()})
            self.assertEqual(list(entry["charts"]), list(TYPES))
            for chart_set, row in entry["charts"].items():
                body = files[row["file"]]
                made = json.loads(body)
                self.assertEqual(list(row), ["type", "file", "sha256", "score", "score_sha256", "lead", "records", "taps",
                                             "holds", "skipped", "notes", "first", "last", "channels"])
                self.assertEqual((row["type"], row["file"]), (TYPES[chart_set], f"{code}/{chart_set}.json"))
                self.assertEqual(row["sha256"], hashlib.sha256(body).hexdigest())
                self.assertEqual(body, (json.dumps(made, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
                self.assertEqual(row["score"], f"score_{code}_{chart_set}_test_song_ch1.scd")
                if code == "0220":
                    self.assertEqual(row["score_sha256"], hashlib.sha256(members[row["score"]]).hexdigest())
                self.assertEqual(made["live_difficulty_id"], 0)
                self.assertEqual(row["notes"], len(made["live_notes"]))
                self.assertEqual(row["notes"], row["taps"] + 2 * row["holds"])
                self.assertEqual(row["records"], row["taps"] + row["holds"] + row["skipped"])
                self.assertEqual((row["first"], row["last"]),
                                 (made["live_notes"][0]["call_time"], made["live_notes"][-1]["call_time"]))
                self.assertEqual((made, {key: row[key] for key in list(row)[5:]}), self.songs[code][2][chart_set][:2])
                expected = set_numbers(chart_set)
                self.assertEqual({key: row[key] for key in list(row)[5:-1]},
                                 {key: value for key, value in expected.items() if key != "channels"})
                self.assertEqual(list(row["channels"]), ["1", "2", "3", "4"])
                for channel, counted in row["channels"].items():
                    self.assertEqual(list(counted), ["score", "sha256", "records", "taps", "holds", "skipped"])
                    self.assertEqual(counted["score"], f"score_{code}_{chart_set}_test_song_ch{channel}.scd")
                    self.assertEqual(counted["sha256"], hashlib.sha256(scores(code)[counted["score"]]).hexdigest())
                    self.assertEqual({key: counted[key] for key in list(counted)[2:]}, expected["channels"][channel])
                self.assertEqual((row["score"], row["score_sha256"]),
                                 (row["channels"]["1"]["score"], row["channels"]["1"]["sha256"]))
                for key in ("records", "taps", "holds", "skipped"):
                    self.assertEqual(row[key], sum(counted[key] for counted in row["channels"].values()))

    def test_a_zip_holds_the_same_files_at_its_top_level(self):
        convert.write_package(self.root / "out", self.songs)
        convert.write_package(self.root / "sub/out.ZIP", self.songs)
        with zipfile.ZipFile(self.root / "sub/out.ZIP") as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist()[0], "charts.json")
            self.assertEqual(archive.namelist()[1:], sorted(archive.namelist()[1:]))
            self.assertEqual({name: archive.read(name) for name in archive.namelist()}, self.tree(self.root / "out"))
            self.assertEqual({info.date_time for info in archive.infolist()}, {(1980, 1, 1, 0, 0, 0)})
        self.assertEqual([path.name for path in (self.root / "sub").iterdir()], ["out.ZIP"])

    def test_the_same_songs_give_the_same_bytes(self):
        again = {code: (f"{code}.pac", hashlib.sha256(song(code)).hexdigest(), convert.convert_song(song(code)))
                 for code in ("0220", "0230")}
        convert.write_package(self.root / "a.zip", self.songs)
        convert.write_package(self.root / "b.zip", again)
        convert.write_package(self.root / "a", self.songs)
        convert.write_package(self.root / "b", again)
        self.assertEqual((self.root / "a.zip").read_bytes(), (self.root / "b.zip").read_bytes())
        self.assertEqual(self.tree(self.root / "a"), self.tree(self.root / "b"))
        self.assertEqual(convert.package(self.songs), convert.package(again))

    def test_an_earlier_package_is_replaced_and_other_files_are_kept(self):
        out = self.root / "out"
        convert.write_package(out, self.songs)
        convert.write_package(out, {"0220": self.songs["0220"]})
        self.assertEqual(sorted(self.tree(out)), ["0220/00.json", "0220/01.json", "0220/02.json", "0220/03.json",
                                                  "0220/04.json", "charts.json"])
        convert.write_package(self.root / "out.zip", self.songs)
        convert.write_package(self.root / "out.zip", {"0220": self.songs["0220"]})
        with zipfile.ZipFile(self.root / "out.zip") as archive:
            self.assertEqual(len(archive.namelist()), 6)
        (out / "0220/00.json").unlink()                                 # a package that was cut short
        (out / "charts.json").unlink()
        convert.write_package(out, self.songs)
        self.assertEqual(len(self.tree(out)), 11)
        for name in ("notes.txt", "0220/readme.txt", "0220/05.json", "abcd/00.json", "02200/00.json"):
            with self.subTest(name=name):
                other = self.root / "other" / name.replace("/", "-")
                convert.write_package(other, self.songs)
                (other / name).parent.mkdir(exist_ok=True)
                (other / name).write_text("mine")
                before = self.tree(other)
                first_line(self, convert.OTHER_FILES, convert.write_package, other, self.songs)
                self.assertEqual(self.tree(other), before)
        (self.root / "file").write_text("mine")
        first_line(self, convert.OTHER_FILES, convert.write_package, self.root / "file", self.songs)
        self.assertEqual((self.root / "file").read_text(), "mine")

    @unittest.skipIf(os.name == "nt", "a file has no mode of this kind there")
    def test_a_zip_has_the_mode_of_any_new_file(self):
        """0644 less the umask, not the 0600 of the temporary file it is written as."""
        self.addCleanup(os.umask, os.umask(0o022))
        for mask in (0o022, 0o002, 0o027, 0o077, 0o137, 0):
            with self.subTest(mask=oct(mask)):
                os.umask(mask)
                convert.write_package(self.root / "new" / f"{mask}.zip", self.songs)
                convert.write_package(self.root / "out.zip", self.songs)       # from the second time on it replaces one
                self.assertEqual(os.umask(mask), mask)
                for path in (self.root / "new" / f"{mask}.zip", self.root / "out.zip"):
                    self.assertEqual(oct(path.stat().st_mode & 0o7777), oct(0o644 & ~mask))

    def test_a_package_that_cannot_be_written_leaves_nothing_behind(self):
        def refused(name, calls):
            method = (zipfile.ZipFile, "writestr") if name.endswith(".zip") else (Path, "write_bytes")
            with mock.patch.object(*method, fails_after(getattr(*method), calls)), self.assertRaises(OSError) as caught:
                convert.write_package(self.root / name, self.songs)
            self.assertEqual(caught.exception.errno, errno.ENOSPC)
        for name in ("out", "out.zip", "new/deep/out", "new/deep/out.zip"):
            for calls in (0, 1, 6, 10):                                 # 11 files; the manifest of a folder is the last
                with self.subTest(name=name, calls=calls):
                    refused(name, calls)
                    self.assertEqual(list(self.root.iterdir()), [])
        (self.root / "empty").mkdir()
        refused("empty", 3)
        self.assertEqual(list((self.root / "empty").iterdir()), [])     # the folder was there before
        convert.write_package(self.root / "old.zip", {"0220": self.songs["0220"]})
        before = (self.root / "old.zip").read_bytes()
        refused("old.zip", 3)
        self.assertEqual((self.root / "old.zip").read_bytes(), before)
        convert.write_package(self.root / "old", {"0220": self.songs["0220"]})
        refused("old", 8)
        self.assertEqual(self.tree(self.root / "old"), {})
        self.assertEqual(sorted(path.name for path in self.root.rglob("*")), ["empty", "old", "old.zip"])
        convert.write_package(self.root / "old", self.songs)
        self.assertEqual(len(self.tree(self.root / "old")), 11)

    def test_a_package_under_a_file_cannot_be_written(self):
        (self.root / "file").write_text("mine")
        for name in ("file/out.zip", "file/out", "file/deep/out.zip", "file/deep/out"):
            with self.subTest(name=name), self.assertRaises(OSError):
                convert.write_package(self.root / name, self.songs)
        self.assertEqual([(path.name, path.read_text()) for path in self.root.iterdir()], [("file", "mine")])

    def test_a_package_holds_whole_songs(self):
        name, digest, charts = self.songs["0220"]
        for case, songs in {"a set less": {"0220": (name, digest, {key: charts[key] for key in ("00", "01", "02", "03")})},
                            "another set": {"0220": (name, digest, {**charts, "10": charts["00"]})},
                            "a code that is no code": {"../x": (name, digest, charts)},
                            "a number": {220: (name, digest, charts)}}.items():
            with self.subTest(case=case):
                first_line(self, convert.NOT_A_PACKAGE, convert.write_package, self.root / "none", songs)
                self.assertFalse((self.root / "none").exists())


class CommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.live = self.root / "live"
        self.sources = {"0220": song("0220"), "0230": song("0230", token="b"),
                        "1130": song("1130", sets=("00", "01", "02", "03", "10")), "1140": song("1140", sets=())}
        for code, data in self.sources.items():
            (self.live / code).mkdir(parents=True)
            (self.live / code / f"{code}.pac").write_bytes(data)
        (self.live / "common").mkdir()
        (self.live / "common/live_common.pac").write_bytes(arc({"live_datas.bin": b"rows"}))
        (self.live / "0240").mkdir()
        (self.live / "0240/other.pac").write_bytes(song("0240"))
        (self.live / "readme.txt").write_text("live")

    def run_main(self, *arguments):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = convert.main([str(argument) for argument in arguments])
        return code, out.getvalue(), err.getvalue()

    def manifest(self, path):
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                return json.loads(archive.read("charts.json"))
        return json.loads((path / "charts.json").read_bytes())

    def zipped(self, prefix="live/", separator="/"):
        """A ZIP of the live folder. Some tools part the folders of a name with a backslash."""
        path = self.root / "live.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            if prefix and separator == "/":
                archive.writestr(prefix, b"")
            for file in sorted(self.live.rglob("*")):
                if file.is_file():
                    archive.write(file, (prefix + file.relative_to(self.live).as_posix()).replace("/", separator))
        return path

    def test_every_song_with_the_five_sets_is_converted(self):
        code, out, err = self.run_main("--live", self.live, "--output", self.root / "out")
        self.assertEqual(code, 0, err)
        self.assertEqual(list(self.manifest(self.root / "out")["songs"]), ["0220", "0230"])
        self.assertEqual([line[:5] for line in err.splitlines()], ["1130:", "1140:"])
        self.assertIn("no chart set 04", err.splitlines()[0])
        self.assertIn("no chart set 00, 01, 02, 03, 04", err.splitlines()[1])
        self.assertIn("2 songs, 10 charts, 50 taps, 40 holds, 20 skipped, 0 refused", out.splitlines()[-1])
        self.assertEqual(out.splitlines()[0], "0220 00:9 01:11 02:13 03:15 04:17")

    def test_chosen_songs(self):
        code, _, err = self.run_main("--live", self.live, "--output", self.root / "one", "--song", "0230")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(list(self.manifest(self.root / "one")["songs"]), ["0230"])
        code, _, err = self.run_main("--live", self.live, "--song", "0230", "0220", "--output", self.root / "two.zip")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(list(self.manifest(self.root / "two.zip")["songs"]), ["0220", "0230"])
        code, _, err = self.run_main("--live", self.live, "--output", self.root / "three", "--song", "0220", "--song", "0230")
        self.assertEqual(list(self.manifest(self.root / "three")["songs"]), ["0220", "0230"])

    def test_a_chosen_song_without_the_five_sets_fails(self):
        code, _, err = self.run_main("--live", self.live, "--output", self.root / "out", "--song", "1130")
        self.assertEqual(code, 1)
        self.assertIn("1130: " + convert.NO_SETS, err)
        self.assertIn("missing: 04", err)
        self.assertFalse((self.root / "out").exists())
        code, out, err = self.run_main("--live", self.live, "--output", self.root / "out", "--song", "0220", "1130", "0999",
                                       "0240")
        self.assertEqual(code, 1)
        self.assertEqual(list(self.manifest(self.root / "out")["songs"]), ["0220"])
        self.assertEqual([line[:5] for line in err.splitlines()[:3]], ["0240:", "0999:", "1130:"])
        self.assertIn("0999: " + convert.NO_SONG, err)
        self.assertIn("1 songs, 5 charts", out)
        self.assertIn("3 refused", out)

    def test_a_song_code_has_four_digits(self):
        for code in ("220", "02200", "abcd", "../x"):
            with self.subTest(code=code), self.assertRaises(SystemExit) as caught:
                self.run_main("--live", self.live, "--output", self.root / "out", "--song", code)
            self.assertEqual(caught.exception.code, 2)
        self.assertFalse((self.root / "out").exists())

    def test_a_refused_chart_fails_its_song_and_the_run(self):
        rows = {"02": [tempo(0, 500000), note(0, A), note(480, B, 240, 1)]}
        (self.live / "0230/0230.pac").write_bytes(song("0230", rows=rows))
        (self.live / "0250").mkdir()
        (self.live / "0250/0250.pac").write_bytes(song("0260"))
        (self.live / "0270").mkdir()
        (self.live / "0270/0270.pac").write_bytes(b"ARC\0" + bytes(20))
        code, out, err = self.run_main("--live", self.live, "--output", self.root / "out.zip")
        self.assertEqual(code, 1)
        self.assertEqual(list(self.manifest(self.root / "out.zip")["songs"]), ["0220"])
        lines = {line[:4]: line for line in err.splitlines()}
        self.assertIn(convert.FLAGGED_LONG, lines["0230"])
        self.assertIn("score_0230_02_test_song_ch1.scd", lines["0230"])
        self.assertIn(convert.OTHER_CHARTS, lines["0250"])
        self.assertIn(convert.NOT_AN_ARCHIVE, lines["0270"])
        self.assertIn("3 refused", out)

    def test_a_song_without_a_channel_score_fails_and_is_named(self):
        members = scores("0230", token="b")
        del members["score_0230_02_b_ch4.scd"]
        (self.live / "0230/0230.pac").write_bytes(arc({"score.pac": arc(members)}))
        code, out, err = self.run_main("--live", self.live, "--output", self.root / "out")
        self.assertEqual(code, 1)
        self.assertEqual(list(self.manifest(self.root / "out")["songs"]), ["0220"])
        self.assertIn("0230: " + convert.NO_CHANNEL + " | score_0230_02_b_ch4.scd", err.splitlines())
        self.assertIn("1 refused", out)

    def test_a_zip_of_the_live_folder_gives_the_same_package(self):
        self.assertEqual(self.run_main("--live", self.live, "--output", self.root / "folder.zip")[0], 0)
        for prefix in ("live/", "", "x/y/live/"):
            with self.subTest(prefix=prefix):
                code, _, err = self.run_main("--live", self.zipped(prefix), "--output", self.root / "zipped.zip")
                self.assertEqual(code, 0, err)
                self.assertEqual((self.root / "zipped.zip").read_bytes(), (self.root / "folder.zip").read_bytes())
        code, _, err = self.run_main("--live", self.zipped(), "--output", self.root / "one", "--song", "0230", "1130")
        self.assertEqual(code, 1)
        self.assertEqual(list(self.manifest(self.root / "one")["songs"]), ["0230"])

    def test_a_zip_whose_names_have_backslashes_gives_the_same_package(self):
        self.assertEqual(self.run_main("--live", self.live, "--output", self.root / "folder.zip")[0], 0)
        for prefix in ("live/", "", "x/y/live/"):
            with self.subTest(prefix=prefix):
                path = self.zipped(prefix, "\\")
                if os.sep == "/":                                       # elsewhere zipfile turns them itself
                    with zipfile.ZipFile(path) as archive:
                        self.assertIn(prefix.replace("/", "\\") + "0220\\0220.pac", archive.namelist())
                        self.assertFalse(any("/" in name for name in archive.namelist()))
                code, out, err = self.run_main("--live", path, "--output", self.root / "zipped.zip")
                self.assertEqual(code, 0, err)
                self.assertIn("2 songs, 10 charts", out)
                self.assertEqual((self.root / "zipped.zip").read_bytes(), (self.root / "folder.zip").read_bytes())
        path = self.zipped(separator="\\")
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("backup\\0220.pac", self.sources["0220"])
        code, _, err = self.run_main("--live", path, "--output", self.root / "out")
        self.assertEqual((code, err.splitlines()[0]), (1, convert.TWO_ARCHIVES))
        self.assertFalse((self.root / "out").exists())

    def test_two_archives_of_one_song_in_a_zip_are_refused(self):
        path = self.zipped()
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("backup/0220.pac", self.sources["0220"])
        code, _, err = self.run_main("--live", path, "--output", self.root / "out")
        self.assertEqual(code, 1)
        self.assertEqual(err.splitlines()[0], convert.TWO_ARCHIVES)
        self.assertFalse((self.root / "out").exists())
        (self.live / "0220.pac").write_bytes(self.sources["0220"])
        code, _, err = self.run_main("--live", self.live, "--output", self.root / "out")
        self.assertEqual((code, err.splitlines()[0]), (1, convert.TWO_ARCHIVES))
        self.assertFalse((self.root / "out").exists())

    def test_song_archives_directly_in_the_folder(self):
        flat = self.root / "flat"
        flat.mkdir()
        for code in ("0220", "0230"):
            (flat / f"{code}.pac").write_bytes(self.sources[code])
        self.assertEqual(self.run_main("--live", self.live, "--output", self.root / "a.zip")[0], 0)
        self.assertEqual(self.run_main("--live", flat, "--output", self.root / "b.zip")[:1], (0,))
        self.assertEqual((self.root / "a.zip").read_bytes(), (self.root / "b.zip").read_bytes())

    def test_one_song_archive_and_one_score_pac(self):
        self.assertEqual(self.run_main("--live", self.live, "--output", self.root / "all", "--song", "0220")[0], 0)
        expected = self.manifest(self.root / "all")["songs"]["0220"]
        code, _, err = self.run_main("--live", self.live / "0220/0220.pac", "--output", self.root / "pac")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.manifest(self.root / "pac")["songs"], {"0220": expected})
        (self.root / "renamed.bin").write_bytes(cmp(self.sources["0230"]))
        code, _, err = self.run_main("--live", self.root / "renamed.bin", "--output", self.root / "renamed.zip",
                                     "--song", "0230")
        self.assertEqual((code, err), (0, ""))
        entry = self.manifest(self.root / "renamed.zip")["songs"]["0230"]
        self.assertEqual(entry["source"], {"file": "renamed.bin",
                                           "sha256": hashlib.sha256(cmp(self.sources["0230"])).hexdigest()})
        inner = arc(scores("0220"))
        (self.root / "score.pac").write_bytes(inner)
        code, _, err = self.run_main("--live", self.root / "score.pac", "--output", self.root / "score")
        self.assertEqual((code, err), (0, ""))
        made = self.manifest(self.root / "score")["songs"]
        self.assertEqual(made["0220"]["source"], {"file": "score.pac", "sha256": hashlib.sha256(inner).hexdigest()})
        self.assertEqual(made["0220"]["charts"], expected["charts"])
        for chart_set in TYPES:
            self.assertEqual((self.root / "score/0220" / f"{chart_set}.json").read_bytes(),
                             (self.root / "all/0220" / f"{chart_set}.json").read_bytes())

    def test_one_archive_that_is_not_the_chosen_or_a_whole_song(self):
        code, _, err = self.run_main("--live", self.live / "0220/0220.pac", "--output", self.root / "out", "--song", "0230")
        self.assertEqual(code, 1)
        self.assertIn("0230: " + convert.NO_SONG, err)
        code, _, err = self.run_main("--live", self.live / "1130/1130.pac", "--output", self.root / "out")
        self.assertEqual(code, 1)
        self.assertIn("1130: passed over, no chart set 04", err)
        code, _, err = self.run_main("--live", self.live / "1130/1130.pac", "--output", self.root / "out", "--song", "1130")
        self.assertEqual(code, 1)
        self.assertIn("1130: " + convert.NO_SETS, err)
        code, _, err = self.run_main("--live", self.live / "common/live_common.pac", "--output", self.root / "out")
        self.assertEqual(code, 1)
        self.assertIn("live_common.pac: passed over", err)
        self.assertFalse((self.root / "out").exists())

    def test_what_is_not_a_live_folder_is_refused(self):
        (self.root / "text.txt").write_text("live")
        (self.root / "empty").mkdir()
        (self.root / "broken.zip").write_bytes(self.zipped().read_bytes()[:-30])
        with zipfile.ZipFile(self.root / "none.zip", "w") as archive:
            archive.writestr("readme.txt", "live")
        for path in ("text.txt", "empty", "broken.zip", "none.zip", "missing"):
            with self.subTest(path=path):
                code, out, err = self.run_main("--live", self.root / path, "--output", self.root / "out")
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err.splitlines()[0], convert.NOT_A_LIVE)
        self.assertFalse((self.root / "out").exists())

    def test_a_damaged_member_of_a_zip_fails_its_song_only(self):
        path = self.zipped()
        data = bytearray(path.read_bytes())
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("live/0230/0230.pac")
        place = info.header_offset + 30 + len(info.filename) + info.compress_size // 2
        data[place:place + 8] = bytes(8)
        path.write_bytes(bytes(data))
        code, _, err = self.run_main("--live", path, "--output", self.root / "out")
        self.assertEqual(code, 1)
        self.assertIn("0230: ", err)
        self.assertEqual(list(self.manifest(self.root / "out")["songs"]), ["0220"])

    def test_an_output_folder_with_other_files_is_kept(self):
        (self.root / "mine").mkdir()
        (self.root / "mine/photo.jpg").write_bytes(b"photo")
        code, out, err = self.run_main("--live", self.live, "--output", self.root / "mine")
        self.assertEqual((code, out), (1, ""))
        self.assertIn(convert.OTHER_FILES, err)
        self.assertEqual([path.name for path in (self.root / "mine").iterdir()], ["photo.jpg"])

    def test_a_package_that_cannot_be_written_is_said_in_one_sentence(self):
        for name in ("out.zip", "out", "deep/out.zip", "deep/out"):
            with self.subTest(name=name):
                method = (zipfile.ZipFile, "writestr") if name.endswith(".zip") else (Path, "write_bytes")
                with mock.patch.object(*method, fails_after(getattr(*method), 4)):
                    code, out, err = self.run_main("--live", self.live, "--output", self.root / name,
                                                   "--song", "0220", "0230")
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err.splitlines()[0], convert.NOT_WRITTEN)
                self.assertEqual(len(err.splitlines()), 2)
                self.assertIn("No space left on device", err.splitlines()[1])
                self.assertEqual([path.name for path in self.root.iterdir()], ["live"])
        (self.root / "file").write_text("mine")
        for name in ("file/out.zip", "file/out"):
            with self.subTest(name=name):
                code, out, err = self.run_main("--live", self.live, "--output", self.root / name)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err.splitlines()[2], convert.NOT_WRITTEN)      # after the two songs passed over
                self.assertEqual(len(err.splitlines()), 4)
                self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["file", "live"])
        self.assertEqual(convert.NOT_WRITTEN, "The chart package could not be written.")

    def test_a_set_whose_channels_differ_in_time_fails_its_song_and_is_named(self):
        members = scores("0230", token="b")
        members["score_0230_01_b_ch3.scd"] = scd([tempo(0, 500000), note(480, A)], lead=1000, channel=3)
        (self.live / "0230/0230.pac").write_bytes(arc({"score.pac": arc(members)}))
        code, out, err = self.run_main("--live", self.live, "--output", self.root / "out")
        self.assertEqual(code, 1)
        self.assertEqual(list(self.manifest(self.root / "out")["songs"]), ["0220"])
        self.assertIn("0230: " + convert.OTHER_TIME + " | channel 3: lead | score_0230_01_b_ch1.scd", err.splitlines())
        self.assertIn("1 refused", out)

    def test_running_twice_gives_the_same_bytes(self):
        for name in ("a.zip", "b.zip", "a", "b"):
            self.assertEqual(self.run_main("--live", self.live, "--output", self.root / name)[0], 0)
        self.assertEqual((self.root / "a.zip").read_bytes(), (self.root / "b.zip").read_bytes())
        self.assertEqual({path.relative_to(self.root / "a").as_posix(): path.read_bytes()
                          for path in (self.root / "a").rglob("*") if path.is_file()},
                         {path.relative_to(self.root / "b").as_posix(): path.read_bytes()
                          for path in (self.root / "b").rglob("*") if path.is_file()})
        with zipfile.ZipFile(self.root / "a.zip") as archive:
            self.assertEqual({name: archive.read(name) for name in archive.namelist()},
                             {path.relative_to(self.root / "a").as_posix(): path.read_bytes()
                              for path in (self.root / "a").rglob("*") if path.is_file()})


if __name__ == "__main__":
    unittest.main()
