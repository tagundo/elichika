"""The SIFAC chart checker: a correct package passes, and every single difference from the source is named.

All data is synthetic and built here: the scores, the archives and the chart package, whose notes are written out by
hand. The converter is not used.
"""
import contextlib
from fractions import Fraction
import hashlib
import io
import json
import lzma
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

import sifac_chart_check as check

# The side table of the conversion rules, and its mirror, which the checker refuses.
SIDE = {**dict.fromkeys(range(55, 60), 2), **dict.fromkeys(range(60, 64), 1)}
MIRROR = {number: 3 - side for number, side in SIDE.items()}
LEADS = {"00": 1000, "01": 1010, "02": 1020, "03": 1030, "04": 1040}
TOKEN = "synthetic"

# (kind, tick, a, b, c): kind 2 = tempo (a = us per quarter), kind 0 = note (a = number, b = velocity, c = gate).
# Division 480. 500000 us per quarter = 500 ms per 480 ticks; from tick 1920 (2000 ms) 250 ms per 480 ticks.
TEMPO = [(2, 0, 500000, 0, 0), (2, 1920, 250000, 0, 0)]
# Channel 1.
ROWS = [
    (2, 0, 500000, 0, 0),
    (0, 480, 58, 100, 120),   # tap 500
    (0, 480, 61, 97, 120),    # tap 500, velocity 97 changes nothing
    (0, 960, 59, 100, 480),   # long 1000..1500 (the centre lane)
    (0, 1200, 62, 100, 120),  # tap 1250
    (0, 1200, 0, 100, 120),   # note number 0: no note
    (2, 1920, 250000, 0, 0),
    (0, 1920, 63, 100, 960),  # long 2000..2500
    (0, 2400, 55, 100, 80),   # tap 2250
    (4, 2400, 7, 7, 7),       # kind 4 is never loaded
    (0, 2880, 56, 100, 120),  # tap 2500
    (0, 2880, 57, 127, 0),    # tap 2500, same time and side as the one before
]
# One set, {channel: rows}. Channels 2..4 are the notes of the skill sections: ordinary notes, with the tempo rows
# of channel 1. Channel 5 is a section window, channels 6 and 7 have no note.
TRACKS = {
    1: ROWS,
    2: [TEMPO[0], (0, 1680, 60, 100, 120), (0, 1700, 0, 100, 120), TEMPO[1], (4, 2400, 7, 7, 7)],  # tap 1750, a 0
    3: [*TEMPO, (0, 2880, 56, 90, 120)],   # tap 2500, where channel 1 has two taps of that side
    4: [*TEMPO, (0, 3360, 61, 100, 960)],  # long 2750..3250
    5: [*TEMPO, (0, 960, 60, 100, 1920)],
    6: TEMPO,
    7: [*TEMPO, (4, 2400, 7, 7, 7)],
}
# The chart of channel 1 alone and of the four channels, by hand: (ms after the lead, note number, note_type).
CHANNEL_1_NOTES = [(500, 58, 1), (500, 61, 1), (1000, 59, 2), (1250, 62, 1), (1500, 59, 3), (2000, 63, 2),
                   (2250, 55, 1), (2500, 56, 1), (2500, 57, 1), (2500, 63, 3)]
NOTES = CHANNEL_1_NOTES + [(1750, 60, 1), (2500, 56, 1), (2750, 61, 2), (3250, 61, 3)]
# By hand too: the kind 0 records, taps, long notes and skipped records of each channel.
COUNTS = {1: (9, 6, 2, 1), 2: (2, 1, 0, 1), 3: (1, 1, 0, 0), 4: (1, 0, 1, 0)}
COUNT_KEYS = ("records", "taps", "holds", "skipped")
RANK = {3: 0, 1: 1, 2: 2}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def dump(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def scd(rows, lead, division=480, channel=1):
    records = b"".join(struct.pack("<HH7I", index + 1, kind, tick, a, b, c, 1, 0, 0)
                       for index, (kind, tick, a, b, c) in enumerate(rows))
    tempo = next((a for kind, _, a, _, _ in rows if kind == 2), 500000)
    return struct.pack("<4s7I", b"Scor", 64 + len(records), len(rows), tempo, division, lead, 1800, channel) \
        + bytes(32) + records


def pad(data):
    return data + bytes(-len(data) % 0x20)


def arc(members, name="synthetic.pac"):
    """An ARC archive: header, offset table, name records, then one block per member (size, data offset, data)."""
    names = b"".join(pad(b"scd\0" + struct.pack("<HHIHHI", 0, index, 0, 0, len(member) + 1, 0)
                         + member.encode() + b"\0") for index, member in enumerate(members))
    start = len(pad(bytes(0x30 + 4 * len(members)))) + len(names)
    offsets, blocks = [], b""
    for value in members.values():
        offsets.append(start + len(blocks))
        blocks += pad(struct.pack("<II", len(value), 0x20) + bytes(0x18) + value)
    head = struct.pack("<4sHHII32s", b"ARC\0", 0x100, len(members), len(members), 0, name.encode())
    return pad(head + struct.pack(f"<{len(members)}I", *offsets)) + names + blocks


def cmp(data):
    """A cmp wrapper: tag, packed size, size, 5 property bytes, raw LZMA1."""
    filters = [{"id": lzma.FILTER_LZMA1, "dict_size": 1 << 16, "lc": 3, "lp": 0, "pb": 2}]
    packer = lzma.LZMACompressor(lzma.FORMAT_RAW, filters=filters)
    stream = bytes([93]) + struct.pack("<I", 1 << 16) + packer.compress(data) + packer.flush()
    return b"cmp\0lzma" + struct.pack("<II", len(stream), len(data)) + stream


def score_name(code, name, channel=1):
    return f"score_{code}_{name}_{TOKEN}_ch{channel}.scd"


def tracks(rows):
    """{channel: rows} of one set. A list is channel 1: the other six channels then hold its tempo rows only."""
    if isinstance(rows, dict):
        return rows
    return {1: rows, **dict.fromkeys(range(2, 8), [row for row in rows if row[0] == 2])}


def score_members(code, sets=LEADS, rows=TRACKS, wrap=bytes):
    """{member name: score bytes} of the seven channels of every set, and the lyrics score."""
    members = {score_name(code, name, channel): wrap(scd(track, lead, channel=channel))
               for name, lead in sets.items() for channel, track in tracks(rows).items()}
    members[f"score_{code}_lyrics_{TOKEN}_ch1.scd"] = scd([(2, 0, 500000, 0, 0), (0, 0, 60, 100, 120)], 0)
    return members


def score_pac(code, sets=LEADS, rows=TRACKS):
    return arc(score_members(code, sets, rows), "score.pac")


def song_pac(code, sets=LEADS, rows=TRACKS, members=None):
    score = arc(members, "score.pac") if members else score_pac(code, sets, rows)
    return arc({"score.pac": score, "scene.pac": b"scene"}, f"{code}.pac")


def chart(lead, side=SIDE, notes=NOTES):
    """The SIFAS chart of NOTES for a lead and a side table."""
    entries = sorted(((lead + time, side[number], kind) for time, number, kind in notes),
                     key=lambda entry: (entry[0], entry[1], RANK[entry[2]]))
    return {"live_difficulty_id": 0,
            "live_notes": [{"id": index + 1, "call_time": time, "note_type": kind, "note_position": position,
                            "gimmick_id": 0, "note_action": 1, "wave_id": 0, "note_random_drop_color": 99,
                            "auto_judge_type": 20} for index, (time, position, kind) in enumerate(entries)],
            "live_wave_settings": [], "note_gimmicks": [], "stage_gimmick_dict": []}


def package(sources, side=SIDE, sets=LEADS, rows=TRACKS, notes=NOTES, counts=COUNTS):
    """{package path: bytes} for {code: song PAC bytes}; every chart and manifest number is written by hand:
    ``notes`` is the chart of ``rows``, ``counts`` its records, taps, holds and skipped records per channel (a
    tuple is channel 1's, the other channels then have none). The manifest's four numbers are their sums."""
    if isinstance(counts, tuple):
        counts = {1: counts, **dict.fromkeys((2, 3, 4), (0, 0, 0, 0))}
    records, taps, holds, skipped = (sum(column) for column in zip(*counts.values()))
    manifest = {"schema": 1, "format": "elichika-sifac-charts", "converter": 1,
                "note_side": {str(number): side[number] for number in range(55, 64)}, "songs": {}}
    files = {}
    for code, pac in sources.items():
        charts = {}
        for name, lead in sets.items():
            data = files[f"{code}/{name}.json"] = dump(chart(lead, side, notes))
            scores = {channel: scd(tracks(rows)[channel], lead, channel=channel) for channel in counts}
            charts[name] = {"type": check.SETS[name], "file": f"{code}/{name}.json", "sha256": sha256(data),
                            "score": score_name(code, name), "score_sha256": sha256(scores[1]),
                            "lead": lead, "records": records, "taps": taps, "holds": holds, "skipped": skipped,
                            "notes": taps + 2 * holds, "first": lead + min(note[0] for note in notes),
                            "last": lead + max(note[0] for note in notes),
                            "channels": {str(channel): {"score": score_name(code, name, channel),
                                                        "sha256": sha256(scores[channel]),
                                                        **dict(zip(COUNT_KEYS, counts[channel]))}
                                         for channel in counts}}
        manifest["songs"][code] = {"source": {"file": f"{code}.pac", "sha256": sha256(pac)}, "charts": charts}
    files["charts.json"] = dump(manifest)
    return files


def edit(files, path, change, stats=True):
    """Change one chart (``change(chart)``) and bring its manifest hash, and with ``stats`` its counts, up to date,
    so that the one thing changed is the only thing wrong."""
    value = json.loads(files[path])
    change(value)
    files[path] = dump(value)
    manifest = json.loads(files["charts.json"])
    entry = manifest["songs"][path[:4]]["charts"][path[5:7]]
    entry["sha256"] = sha256(files[path])
    if stats:
        notes = value["live_notes"]
        entry.update(taps=sum(note["note_type"] == 1 for note in notes),
                     holds=sum(note["note_type"] == 2 for note in notes),
                     notes=len(notes), first=notes[0]["call_time"], last=notes[-1]["call_time"])
    files["charts.json"] = dump(manifest)


def edit_manifest(files, change):
    manifest = json.loads(files["charts.json"])
    change(manifest)
    files["charts.json"] = dump(manifest)


def renumber(notes):
    for index, note in enumerate(notes):
        note["id"] = index + 1


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.sources = {"0220": song_pac("0220")}
        self.live = self.write_live(self.sources)

    def write_live(self, sources, name="live"):
        for code, data in sources.items():
            (self.root / name / code).mkdir(parents=True, exist_ok=True)
            (self.root / name / code / f"{code}.pac").write_bytes(data)
        return self.root / name

    def write_package(self, files, name="charts"):
        for path, data in files.items():
            (self.root / name / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name / path).write_bytes(data)
        return self.root / name

    def run_check(self, files, songs=None, live=None, name="charts"):
        return check.check_package(live or self.live, self.write_package(files, name), songs)

    def assertCaught(self, report, *starts, only=False):
        """The report fails and has a reason that starts with each of ``starts``; with ``only``, nothing else."""
        self.assertEqual(report["result"], "FAIL")
        for start in starts:
            self.assertTrue(any(reason.startswith(start) for reason in report["failures"]), (start, report["failures"]))
        if only:
            self.assertEqual(len(report["failures"]), len(starts), report["failures"])


class CorrectPackageTest(Case):
    def test_hand_written_package_is_equal_to_the_source(self):
        # The mirrored table is not the program's: a package made with it is refused as a whole.
        self.assertCaught(self.run_check(package(self.sources, MIRROR), name="mirror"), "charts.json: side:", only=True)
        for side in (SIDE,):
            with self.subTest(left=[number for number in side if side[number] == 1]):
                report = self.run_check(package(self.sources, side), name=f"charts{side[55]}")
                self.assertEqual((report["result"], report["failures"]), ("OK", []))
                self.assertEqual(sorted(report["songs"]["0220"]["sets"]), sorted(LEADS))
                row = report["songs"]["0220"]["sets"]["03"]
                # The numbers are the sums over channels 1..4; the three notes of channels 2..4 are "skill".
                self.assertEqual((row["result"], row["type"], row["lead"], row["records"], row["taps"], row["holds"]),
                                 ("OK", 35, 1030, 13, 8, 3))
                self.assertEqual((row["skipped"], row["skipped_notes"], row["notes"], row["first"], row["last"]),
                                 (2, {"0": 2}, 14, 1530, 4280))
                self.assertEqual(row["skill"], 3)
                self.assertEqual(row["channels"], {
                    str(channel): {"score": score_name("0220", "03", channel),
                                   "sha256": sha256(scd(TRACKS[channel], 1030, channel=channel)),
                                   **dict(zip(COUNT_KEYS, COUNTS[channel]))} for channel in COUNTS})
                self.assertEqual(row["max_rational_diff_ms"], 0)
                self.assertEqual(row["score_sha256"], sha256(scd(ROWS, 1030)))
                self.assertEqual(row["chart_sha256"], sha256(dump(chart(1030, side))))
                self.assertEqual(report["songs"]["0220"]["source"],
                                 {"file": "0220.pac", "sha256": sha256(self.sources["0220"])})
                self.assertEqual((report["tool"], report["version"]), ("sifac_chart_check", check.VERSION))
                total = report["totals"]["04"]
                self.assertEqual((total["charts"], total["records"], total["taps"], total["holds"], total["skipped"],
                                  total["skill"]), (1, 13, 8, 3, 2, 3))
                self.assertEqual(total["channels"], {str(channel): dict(zip(COUNT_KEYS, COUNTS[channel]))
                                                     for channel in COUNTS})

    def test_risks_are_counted_and_do_not_fail(self):
        report = self.run_check(package(self.sources))
        risks = report["songs"]["0220"]["sets"]["00"]["risks"]
        # Notes 56 and 57 of channel 1 and note 56 of channel 3 share a time and a side; the long 59 and the tap 62
        # are on different sides; the first note is at 1500 ms; the three longs are 500 ms long and never open
        # together.
        self.assertEqual(risks, {"same": 2, "inhold": 0, "holdsame": 0, "holdboth": 0, "gap": 0, "short": 0,
                                 "early": 1, "many": 0})
        self.assertEqual(report["result"], "OK")
        self.assertEqual(report["totals"]["00"]["risks"]["same"], 2)

    def test_every_form_of_the_inputs(self):
        files = package(self.sources)
        with zipfile.ZipFile(self.root / "live.zip", "w") as archive:
            archive.writestr("live/0220/0220.pac", self.sources["0220"])
            archive.writestr("live/common/live_common.pac", b"other")
        with zipfile.ZipFile(self.root / "charts.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for path, data in files.items():
                archive.writestr(path, data)
        self.assertEqual(check.check_package(self.root / "live.zip", self.root / "charts.zip")["result"], "OK")
        self.assertEqual(self.run_check(files, live=self.live / "0220" / "0220.pac")["result"], "OK")

        # A score PAC alone is its own source file; a cmp wrapper around an archive or a member is opened.
        score = score_pac("0220")
        (self.root / "score.pac").write_bytes(score)
        alone = package({"0220": score})
        edit_manifest(alone, lambda manifest: manifest["songs"]["0220"]["source"].update(file="score.pac"))
        self.assertEqual(self.run_check(alone, live=self.root / "score.pac", name="alone")["result"], "OK")
        wrapped = cmp(arc({"score.pac": cmp(arc(score_members("0220", wrap=cmp), "score.pac"))}, "0220.pac"))
        folder = self.write_live({"0220": wrapped}, "packed")
        self.assertEqual(self.run_check(package({"0220": wrapped}), live=folder, name="packed-charts")["result"], "OK")

    def main(self, *arguments):
        """(exit code, what was written to stderr); stdout is kept in ``printed``."""
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as errors:
            code = check.main([str(argument) for argument in arguments])
        self.printed = output.getvalue()
        return code, errors.getvalue()

    def test_command_line_writes_the_report_and_the_korean_table(self):
        charts = self.write_package(package(self.sources))
        report, table = self.root / "report.json", self.root / "report.md"
        self.assertEqual(self.main("--live", self.live, "--charts", charts, "--song", "0220",
                                   "--report", report, "--markdown", table), (0, ""))
        self.assertTrue(self.printed.startswith("OK: 1 songs, 5 of 5 charts equal the source"))
        value = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual((value["result"], value["version"]), ("OK", check.VERSION))
        self.assertEqual(value["manifest"]["sha256"], sha256((charts / "charts.json").read_bytes()))
        self.assertEqual(len(value["songs"]["0220"]["sets"]["00"]["chart_sha256"]), 64)
        text = table.read_text(encoding="utf-8")
        for word in ("범례", "난이도별 합계", "초급", "중급", "상급+", "챌린지",
                     "| 원본 | 탭 | 롱 | 제외 | 스킬 | 노트 |",
                     "| 0220 | 상급 | OK | 13 | 8 | 3 | 2 | 3 | 14 | 1520 | 4270 |",
                     "| 상급 | 02 | 1 | 1 | 13 | 8 | 3 | 2 | 3 | 14 |",
                     "- 스킬: 원작에서 스킬 구간에 나오는 노트(채널 2~4). 원작에서도 모든 플레이어에게 보이고 판정되는 일반 "
                     "노트라 채보에 포함"):
            self.assertIn(word, text)
        self.assertEqual((value["songs"]["0220"]["sets"]["02"]["skill"], value["totals"]["02"]["skill"]), (3, 3))
        self.assertNotIn("## 불일치 사유", text)

        edit(package_files := package(self.sources), "0220/02.json",
             lambda value: value["live_notes"][3].update(call_time=value["live_notes"][3]["call_time"] + 1))
        broken = self.write_package(package_files, "broken")
        self.assertEqual(self.main("--live", self.live, "--charts", broken, "--markdown", table), (1, ""))
        self.assertIn("0220/02: time: id 4 (tap) has call_time 2271;", self.printed)
        self.assertIn("FAIL: 1 songs, 4 of 5 charts equal the source, 1 reasons", self.printed)
        self.assertIn("## 불일치 사유", table.read_text(encoding="utf-8"))
        self.assertIn("0220/02: time:", table.read_text(encoding="utf-8"))
        self.assertEqual(self.main("--live", self.root / "none", "--charts", charts), (1, check.NO_LIVE + "\n"))
        self.assertEqual(self.main("--live", self.live, "--charts", self.root / "none"), (1, check.NO_CHARTS + "\n"))

    def test_command_line_prints_the_result_and_then_writes_the_files(self):
        charts = self.write_package(package(self.sources))
        # A folder that is not there yet is made.
        report, table = self.root / "new" / "deep" / "report.json", self.root / "other" / "report.md"
        self.assertEqual(self.main("--live", self.live, "--charts", charts, "--report", report, "--markdown", table),
                         (0, ""))
        self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["result"], "OK")
        self.assertIn("## 범례", table.read_text(encoding="utf-8"))

        # A file where the folder should be, and a folder where the file should be: the result is printed all the
        # same, then one fixed sentence and the system's text, and exit code 1.
        self.assertEqual(check.NO_REPORT, "The report could not be written.")
        (self.root / "file").write_bytes(b"")
        for option, path in (("--report", self.root / "file" / "report.json"),
                             ("--markdown", self.root / "file" / "deep" / "report.md"),
                             ("--report", self.root / "new"), ("--markdown", self.live)):
            with self.subTest(option=option, path=path.name):
                code, errors = self.main("--live", self.live, "--charts", charts, option, path)
                lines = errors.splitlines()
                self.assertEqual((code, lines[0], len(lines)), (1, check.NO_REPORT, 2), errors)
                self.assertTrue(lines[1].strip() and "Traceback" not in errors, errors)
                self.assertTrue(self.printed.startswith("OK: 1 songs, 5 of 5 charts equal the source"), self.printed)
        # A package that differs: its reasons and the result line are printed before the file fails.
        edit(files := package(self.sources), "0220/02.json",
             lambda value: value["live_notes"][3].update(call_time=value["live_notes"][3]["call_time"] + 1))
        code, errors = self.main("--live", self.live, "--charts", self.write_package(files, "broken"),
                                 "--report", self.root / "file" / "report.json")
        self.assertEqual((code, errors.splitlines()[0]), (1, check.NO_REPORT))
        self.assertIn("0220/02: time: id 4 (tap) has call_time 2271;", self.printed)
        self.assertIn("FAIL: 1 songs, 4 of 5 charts equal the source, 1 reasons", self.printed)

    def test_built_in_stock_ranges_name_where_they_were_measured(self):
        report = self.run_check(package(self.sources))
        self.assertEqual(report["stock_ranges"], {"gap": 141, "hold": 324, "first": 1999, "notes": 325,
                                                  "source": "stock SIFAS charts (3,433 files), measured 2026-12"})

    def test_live_zip_whose_names_have_backslashes(self):
        with zipfile.ZipFile(self.root / "backslash.zip", "w") as archive:
            archive.writestr("live\\0220\\0220.pac", self.sources["0220"])
            archive.writestr("live\\common\\live_common.pac", b"other")
            archive.writestr("live\\0230.pac", b"not read: the song is not asked for")
        report = check.check_package(self.root / "backslash.zip", self.write_package(package(self.sources)), ["0220"])
        self.assertEqual((report["result"], report["failures"]), ("OK", []))
        self.assertEqual(report["songs"]["0220"]["source"],
                         {"file": "0220.pac", "sha256": sha256(self.sources["0220"])})
        # The song in its own folder counts before a loose file of its name, with either separator.
        with zipfile.ZipFile(self.root / "both.zip", "w") as archive:
            archive.writestr("live\\0220\\0220.pac", self.sources["0220"])
            archive.writestr("live\\0220.pac", b"loose")
        self.assertEqual(check.check_package(self.root / "both.zip", self.root / "charts")["result"], "OK")


class DifferenceTest(Case):
    def setUp(self):
        super().setUp()
        self.files = package(self.sources)

    def note(self, time, kind, lead=1000):
        """The position in set 00's live_notes of the first note of that time and type."""
        notes = json.loads(self.files["0220/00.json"])["live_notes"]
        return next(index for index, note in enumerate(notes)
                    if (note["call_time"], note["note_type"]) == (lead + time, kind))

    def change(self, change, stats=True):
        edit(self.files, "0220/00.json", change, stats)
        return self.run_check(self.files)

    def test_time_off_by_one_millisecond(self):
        for time, kind, delta in ((1250, 1, 1), (1250, 1, -1), (1000, 2, 1), (2250, 1, -1)):
            with self.subTest(time=time, delta=delta):
                self.files = package(self.sources)
                index = self.note(time, kind)
                report = self.change(lambda value: value["live_notes"][index].update(call_time=1000 + time + delta))
                self.assertCaught(report, "0220/00: time:", only=True)
                self.assertIn(f"has call_time {1000 + time + delta}", report["failures"][0])
                self.assertIn(f"at {1000 + time} on side", report["failures"][0])
                self.assertEqual(report["songs"]["0220"]["sets"]["01"]["result"], "OK")

    def test_side_flipped(self):
        index = self.note(1250, 1)

        def flip(value):
            notes = value["live_notes"]
            notes[index]["note_position"] = 3 - notes[index]["note_position"]
        report = self.change(flip)
        self.assertCaught(report, "0220/00: side:", only=True)
        self.assertIn("note 62", report["failures"][0])

    def test_wrong_times_are_not_named_wrong_sides(self):
        # Note 61 (left) is at 500 ms and note 58 (right) at 525 ms. A chart that has both of them 25 ms late has a
        # left note at 525 ms, where the source has a right one that is left over too: each is paired with the
        # source note of its own side, as a wrong time. Neither is a wrong side, and nothing is extra or missing.
        rows = [(2, 0, 500000, 0, 0), (0, 240, 60, 100, 120), (0, 480, 61, 100, 120), (0, 504, 58, 100, 120),
                (0, 960, 55, 100, 120)]
        pac = song_pac("0220", rows=rows)
        live = self.write_live({"0220": pac}, "late-live")
        files = package({"0220": pac}, rows=rows, notes=[(250, 60, 1), (500, 61, 1), (525, 58, 1), (1000, 55, 1)],
                        counts=(4, 4, 0, 0))
        self.assertEqual(self.run_check(files, live=live, name="in-time")["failures"], [])

        def late(value):
            for note in value["live_notes"][1:3]:
                note["call_time"] += 25
        edit(files, "0220/00.json", late, stats=False)
        self.assertEqual(self.run_check(files, live=live, name="late")["failures"], [
            "0220/00: time: id 2 (tap) has call_time 1525; source channel 1 record 3 (tick 480, note 61, gate 120): "
            "tap at 1500 on side 1, rational 1500",
            "0220/00: time: id 3 (tap) has call_time 1550; source channel 1 record 4 (tick 504, note 58, gate 120): "
            "tap at 1525 on side 2, rational 1525"])

        # The left note alone 25 ms late, on the time of the right one, which is in its place: a wrong time again.
        files = package({"0220": pac}, rows=rows, notes=[(250, 60, 1), (500, 61, 1), (525, 58, 1), (1000, 55, 1)],
                        counts=(4, 4, 0, 0))
        edit(files, "0220/00.json", lambda value: value["live_notes"][1].update(call_time=1525), stats=False)
        self.assertCaught(self.run_check(files, live=live, name="one-late"), "0220/00: time: id 2 (tap)", only=True)

        # A note on the other side at the right time, with no source note of its side left near it: a wrong side.
        files = package({"0220": pac}, rows=rows, notes=[(250, 60, 1), (500, 61, 1), (525, 58, 1), (1000, 55, 1)],
                        counts=(4, 4, 0, 0))
        edit(files, "0220/00.json", lambda value: value["live_notes"][1].update(note_position=2), stats=False)
        self.assertCaught(self.run_check(files, live=live, name="flipped"),
                          "0220/00: side: id 2 (tap at 1500) is on side 2; source channel 1 record 3", only=True)

    def test_note_removed(self):
        for time, kind, reasons in ((1250, 1, ["missing:", "count:"]), (2500, 1, ["missing:", "count:"]),
                                    (1500, 3, ["missing:", "count:"])):
            with self.subTest(time=time, kind=kind):
                self.files = package(self.sources)
                index = self.note(time, kind)

                def remove(value):
                    del value["live_notes"][index]
                    renumber(value["live_notes"])
                report = self.change(remove)
                self.assertCaught(report, *(f"0220/00: {reason}" for reason in reasons))
                self.assertTrue(any("no chart note for source channel" in reason for reason in report["failures"]))

    def test_note_added(self):
        def add(value):
            notes = value["live_notes"]
            notes.insert(4, dict(notes[3], call_time=notes[3]["call_time"] + 100))
            renumber(notes)
        report = self.change(add)
        self.assertCaught(report, "0220/00: extra:", "0220/00: count:")
        self.assertIn("has no source note", "".join(report["failures"]))

    def test_a_copy_of_a_note_is_one_too_many(self):
        def add(value):
            notes = value["live_notes"]
            notes.insert(4, dict(notes[3]))
            renumber(notes)
        self.assertCaught(self.change(add), "0220/00: extra:")

    def test_hold_end_moved(self):
        index = self.note(1500, 3)
        report = self.change(lambda value: value["live_notes"][index].update(call_time=1000 + 1501))
        self.assertCaught(report, "0220/00: hold-end:", only=True)
        self.assertIn("ends a hold at 2501", report["failures"][0])
        self.assertIn("hold end at 2500", report["failures"][0])

    def test_hold_end_of_no_long_note(self):
        index = self.note(1250, 1)

        def end(value):
            notes = value["live_notes"]
            notes.insert(index + 1, dict(notes[index], call_time=1000 + 1300, note_type=3))
            renumber(notes)
        report = self.change(end)
        self.assertCaught(report, "0220/00: hold-end:")
        self.assertIn("is the end of no source long note", "".join(report["failures"]))

    def test_hold_end_before_its_start(self):
        start, end = self.note(1000, 2), self.note(1500, 3)

        def swap(value):
            notes = value["live_notes"]
            notes[start]["call_time"], notes[end]["call_time"] = notes[end]["call_time"], notes[start]["call_time"]
            notes.sort(key=lambda note: note["call_time"])
            renumber(notes)
        report = self.change(swap)
        self.assertCaught(report, "0220/00: type:")
        self.assertIn("is a hold end; source channel 1 record 4 (tick 960, note 59, gate 480): hold start at 2000",
                      "".join(report["failures"]))

    def other_song(self, rows, notes, counts, name):
        """The report for a song with other notes and the package written for them by hand."""
        pac = song_pac("0220", rows=rows)
        live = self.write_live({"0220": pac}, f"{name}-live")
        return self.run_check(package({"0220": pac}, rows=rows, notes=notes, counts=counts), live=live, name=name)

    def test_holds_that_follow_each_other_on_one_side(self):
        # 58 and 57 are on one side: the first long ends at 1000, where the second starts. End, then start.
        rows = [(2, 0, 500000, 0, 0), (0, 480, 58, 100, 480), (0, 960, 57, 100, 480)]
        notes = [(500, 58, 2), (1000, 58, 3), (1000, 57, 2), (1500, 57, 3)]
        report = self.other_song(rows, notes, (2, 0, 2, 0), "chain")
        self.assertEqual((report["result"], report["failures"]), ("OK", []))
        self.assertEqual(report["songs"]["0220"]["sets"]["00"]["risks"]["same"], 1)

        files = package({"0220": song_pac("0220", rows=rows)}, rows=rows, notes=notes, counts=(2, 0, 2, 0))

        def swap(value):
            value["live_notes"][1], value["live_notes"][2] = value["live_notes"][2], value["live_notes"][1]
            renumber(value["live_notes"])
        edit(files, "0220/00.json", swap)
        report = self.run_check(files, live=self.root / "chain-live", name="chain-swapped")
        self.assertCaught(report, "0220/00: order: id 2 is not in the order", only=True)

    def test_long_note_of_no_length(self):
        # One microsecond per quarter: the long note starts and ends in the same millisecond, and the order of the
        # rules (hold end before hold start) would put its end first. That is named, never passed.
        rows = [(2, 0, 1, 0, 0), (0, 0, 58, 100, 480), (0, 960, 60, 100, 120)]
        report = self.other_song(rows, [(0, 58, 2), (0, 58, 3), (0, 60, 1)], (2, 1, 1, 0), "zero")
        # The tap on note 60 is at 1000 ms too; it comes first when its side is the left one.
        place = 2 if SIDE[60] < SIDE[58] else 1
        self.assertCaught(report, f"0220/00: hold-end: id {place} (call_time 1000, side {SIDE[58]}) comes before the start")

    def test_eboot_time_more_than_one_millisecond_from_the_rational_time(self):
        # 1501 tempo rows one tick apart from tick 100000 on. The segment that starts there starts at 104166664 us,
        # where singles are 8 us apart: every row adds 1041.67 us, and the single keeps 1040 of them. After 1500
        # rows the note at tick 101500 is at 105726664 us by the eboot rule, 105727 ms, and at 105729.17 ms in
        # fractions, 105729 ms. The chart has the time of the eboot rule and nothing else to name: the set still
        # fails, because the two rules are 2 ms apart.
        rows = [(2, 0, 500000, 0, 0), *((2, 100000 + index, 500000, 0, 0) for index in range(1501)),
                (0, 101500, 60, 100, 120)]
        report = self.other_song(rows, [(105727, 60, 1)], (1, 1, 0, 0), "drift")
        self.assertEqual(report["failures"], [f"0220/{name}: time: the eboot rule is 2 ms from the rational time"
                                              for name in LEADS])
        row = report["songs"]["0220"]["sets"]["00"]
        self.assertEqual((row["result"], row["first"], row["last"], row["tempo_records"]),
                         ("FAIL", 106727, 106727, 1502))
        self.assertEqual((row["max_rational_diff_ms"], row["rational_diff_entries"], row["max_rational_error_ms"]),
                         (2, 1, 2.167))
        self.assertEqual(report["totals"]["00"]["max_rational_diff_ms"], 2)

    def test_tap_turned_into_hold(self):
        index = self.note(2250, 1)

        def hold(value):
            notes = value["live_notes"]
            notes[index]["note_type"] = 2
            notes.insert(index + 1, dict(notes[index], call_time=1000 + 2400, note_type=3))
            renumber(notes)
        report = self.change(hold)
        self.assertCaught(report, "0220/00: type:", "0220/00: hold-end:", "0220/00: count:")
        self.assertIn("is a hold start", "".join(report["failures"]))

    def test_hold_turned_into_tap(self):
        start, end = self.note(2000, 2), self.note(2500, 3)

        def tap(value):
            notes = value["live_notes"]
            notes[start]["note_type"] = 1
            del notes[end]
            renumber(notes)
        self.assertCaught(self.change(tap), "0220/00: type:", "0220/00: missing:", "0220/00: count:")

    def test_wrong_constant(self):
        for key, value in (("auto_judge_type", 14), ("note_action", 4), ("gimmick_id", 1), ("wave_id", 1),
                           ("note_random_drop_color", 1), ("note_type", 4), ("note_position", 3)):
            with self.subTest(key=key):
                self.files = package(self.sources)
                report = self.change(lambda chart: chart["live_notes"][2].update({key: value}), stats=False)
                self.assertCaught(report, f"0220/00: constant: {key}")
        self.files = package(self.sources)
        self.assertCaught(self.change(lambda chart: chart.update(live_difficulty_id=93220101)),
                          "0220/00: constant: live_difficulty_id", only=True)

    def test_wave_or_gimmick_added(self):
        wave = {"id": 1, "wave_damage": 0, "mission_type": 1, "arg_1": 1, "arg_2": 0, "reward_voltage": 0}
        for key, value, start in (("live_wave_settings", [wave], "wave:"), ("note_gimmicks", [{"id": 1}], "gimmick:"),
                                  ("stage_gimmick_dict", [2, []], "gimmick:"), ("live_wave_settings", None, "wave:")):
            with self.subTest(key=key):
                self.files = package(self.sources)
                report = self.change(lambda chart: chart.update({key: value}))
                self.assertCaught(report, f"0220/00: {start} {key} is not []", only=True)

    def test_ids_and_order(self):
        report = self.change(lambda value: value["live_notes"][4].update(id=7))
        self.assertCaught(report, "0220/00: id:", only=True)

        self.files = package(self.sources)

        def swap(value):
            notes = value["live_notes"]
            notes[3], notes[4] = notes[4], notes[3]
            renumber(notes)
        self.assertCaught(self.change(swap), "0220/00: order: call_time is not sorted", only=True)

        self.files = package(self.sources)

        def sides(value):  # the two notes at 1500 ms: the right one first
            notes = value["live_notes"]
            notes[0], notes[1] = notes[1], notes[0]
            renumber(notes)
        self.assertCaught(self.change(sides), "0220/00: order:", only=True)

    def test_chart_format(self):
        self.files["0220/00.json"] = json.dumps(json.loads(self.files["0220/00.json"]), indent=1).encode()
        edit_manifest(self.files, lambda manifest: manifest["songs"]["0220"]["charts"]["00"].update(
            sha256=sha256(self.files["0220/00.json"])))
        self.assertCaught(self.run_check(self.files), "0220/00: format:", only=True)

        for change in (lambda value: value.update(original=None), lambda value: value.pop("note_gimmicks"),
                       lambda value: value.update(live_notes=[]), lambda value: value["live_notes"][0].pop("wave_id"),
                       lambda value: value["live_notes"][0].update(call_time=1500.0),
                       lambda value: value["live_notes"][0].update(extra=1)):
            self.files = package(self.sources)
            self.assertCaught(self.change(change, stats=False), "0220/00: format:")

    def test_bad_hash(self):
        for key in ("sha256", "score_sha256"):
            with self.subTest(key=key):
                self.files = package(self.sources)
                edit_manifest(self.files,
                              lambda manifest: manifest["songs"]["0220"]["charts"]["01"].update({key: "0" * 64}))
                self.assertCaught(self.run_check(self.files), f"0220/01: manifest: {key}", only=True)
        self.files = package(self.sources)
        edit_manifest(self.files, lambda manifest: manifest["songs"]["0220"]["source"].update(sha256="0" * 64))
        self.assertCaught(self.run_check(self.files), "0220: manifest: source sha256", only=True)
        # A chart file changed after the manifest was written.
        self.files = package(self.sources)
        self.files["0220/04.json"] = self.files["0220/04.json"].replace(b'"auto_judge_type":20',
                                                                        b'"auto_judge_type":30')
        self.assertCaught(self.run_check(self.files), "0220/04: manifest: sha256", "0220/04: constant: auto_judge_type")

    def test_manifest_numbers(self):
        for key, value in (("taps", 7), ("holds", 1), ("notes", 11), ("first", 1499), ("last", 3501), ("lead", 0),
                           ("records", 10), ("skipped", 0), ("type", 20), ("file", "0220/00.json"),
                           ("score", score_name("0220", "00"))):
            with self.subTest(key=key):
                self.files = package(self.sources)
                edit_manifest(self.files,
                              lambda manifest: manifest["songs"]["0220"]["charts"]["02"].update({key: value}))
                self.assertCaught(self.run_check(self.files), f"0220/02: manifest: {key}", only=True)
        for change in (lambda manifest: manifest.update(schema=2), lambda manifest: manifest.update(format="other"),
                       lambda manifest: manifest.pop("converter")):
            self.files = package(self.sources)
            edit_manifest(self.files, change)
            self.assertCaught(self.run_check(self.files), "charts.json: manifest:", only=True)

    def test_note_side_of_the_manifest(self):
        for change in (lambda sides: sides.update({"59": 1}), lambda sides: sides.update({"63": 2}),
                       lambda sides: sides.pop("55"), lambda sides: sides.update({"64": 2}),
                       lambda sides: sides.update({"55": 3, "56": 3, "57": 3, "58": 3, "59": 3})):
            self.files = package(self.sources)
            edit_manifest(self.files, lambda manifest: change(manifest["note_side"]))
            self.assertCaught(self.run_check(self.files), "charts.json: side:", only=True)
        # The other orientation (55..59 left) is not the program's, whatever the charts were made with.
        self.files = package(self.sources)
        edit_manifest(self.files, lambda manifest: manifest.update(
            note_side={str(number): side for number, side in MIRROR.items()}))
        self.assertCaught(self.run_check(self.files), "charts.json: side:", only=True)
        self.assertEqual(check.NOTE_SIDE, {55: 2, 56: 2, 57: 2, 58: 2, 59: 2, 60: 1, 61: 1, 62: 1, 63: 1})

    def test_missing_set(self):
        del self.files["0220/03.json"]
        edit_manifest(self.files, lambda manifest: manifest["songs"]["0220"]["charts"].pop("03"))
        self.assertCaught(self.run_check(self.files), "0220/03: missing: the package has no chart for this set",
                          only=True)
        # Listed, but the file is not there.
        self.files = package(self.sources)
        del self.files["0220/03.json"]
        self.assertCaught(self.run_check(self.files, name="nofile"), "0220/03: missing: the chart file", only=True)

    def test_missing_song_unless_the_songs_are_named(self):
        self.write_live({"0230": song_pac("0230")})
        self.assertCaught(self.run_check(self.files), "0230: missing: the package does not have this song", only=True)
        report = self.run_check(self.files, songs=["0220"])
        self.assertEqual((report["result"], sorted(report["songs"])), ("OK", ["0220"]))
        self.assertCaught(self.run_check(self.files, songs=["0220", "0230"]), "0230: missing:", only=True)
        self.assertCaught(self.run_check(self.files, songs=["0990"]), "0990: source:", only=True)
        with self.assertRaisesRegex(ValueError, check.BAD_SONG):
            self.run_check(self.files, songs=["220"])

    def test_song_without_the_five_sets(self):
        four = {name: lead for name, lead in LEADS.items() if name != "04"}
        self.write_live({"1130": song_pac("1130", four)})
        # Not converted and not packed: nothing to compare, unless it is asked for.
        report = self.run_check(self.files)
        self.assertEqual((report["result"], sorted(report["songs"])), ("OK", ["0220"]))
        self.assertCaught(self.run_check(self.files, songs=["1130"]), "1130: source: the song has only the sets")

        # A chart for a set the source does not have.
        both = package({"0220": self.sources["0220"], "1130": song_pac("1130", four)})
        report = self.run_check(both, name="both")
        self.assertCaught(report, "1130: extra: the package has a chart for set 04", only=True)
        self.assertEqual(report["songs"]["1130"]["sets"]["03"]["result"], "OK")

    def test_chart_for_a_song_or_set_the_source_does_not_have(self):
        files = package({"0220": self.sources["0220"], "0990": song_pac("0990")})
        self.assertCaught(self.run_check(files), "0990: source: the live files do not have this song", only=True)
        report = self.run_check(files, songs=["0220"], name="named")
        self.assertEqual((report["result"], report["unchecked"]), ("OK", ["0990"]))

        self.files["0220/10.json"] = self.files["0220/00.json"]
        self.assertCaught(self.run_check(self.files, name="stray"), "0220/10.json: extra:", only=True)
        edit_manifest(self.files, lambda manifest: manifest["songs"]["0220"]["charts"].update(
            {"10": dict(manifest["songs"]["0220"]["charts"]["00"], file="0220/10.json")}))
        self.assertCaught(self.run_check(self.files, name="stray"), "0220: extra: set 10 is not one of 00..04",
                          only=True)

    def test_source_that_must_not_be_converted(self):
        special = ROWS + [(0, 3000, 64, 100, 120)]
        slow = ROWS + [(0, 3000, 60, 1, 480)]
        for rows, word in ((special, "Note number 64"), (slow, "velocity 1")):
            with self.subTest(word=word):
                live = self.write_live({"0220": song_pac("0220", rows=rows)}, word[:4])
                files = package({"0220": song_pac("0220", rows=rows)})
                report = self.run_check(files, live=live, name="for-" + word[:4])
                self.assertCaught(report, "0220/00: source:")
                self.assertIn(word, "".join(report["failures"]))
        # Velocity 1 on a tap is like any other velocity.
        rows = {**TRACKS, 1: [row if row[2] != 55 else (0, 2400, 55, 1, 80) for row in ROWS]}
        live = self.write_live({"0220": song_pac("0220", rows=rows)}, "tap")
        self.assertEqual(self.run_check(package({"0220": song_pac("0220", rows=rows)}, rows=rows), live=live,
                                        name="for-tap")["failures"], [])

    def test_unreadable_inputs(self):
        (self.root / "empty").mkdir()
        (self.root / "text.pac").write_bytes(b"not an archive")
        for live in (self.root / "empty", self.root / "text.pac", self.root / "none"):
            with self.assertRaisesRegex(ValueError, check.NO_LIVE):
                self.run_check(self.files, live=live)
        with self.assertRaisesRegex(ValueError, check.NO_CHARTS):
            check.check_package(self.live, self.root / "empty")
        self.files["charts.json"] = b"[]\n"
        self.assertCaught(self.run_check(self.files), "charts.json: format:", only=True)
        # A damaged score is a reason, not a crash.
        members = score_members("0220")
        for name in LEADS:
            members[score_name("0220", name)] = members[score_name("0220", name)][:-8]
        damaged = song_pac("0220", members=members)
        live = self.write_live({"0220": damaged}, "damaged")
        report = self.run_check(package({"0220": damaged}), live=live, name="for-damaged")
        self.assertCaught(report, "0220/00: source: channel 1: " + check.BAD_SCORE)


class ChannelTest(Case):
    """Channels 2, 3 and 4 give notes like channel 1; all of them are timed by channel 1."""

    def replaced(self, channel, data, name="00", prepare=None):
        """The report for the song whose ``channel`` score of set ``name`` is ``data`` (None: there is no such
        score) and the package that is right for the unchanged song, its hash of that score brought up to date.
        ``prepare(files)`` changes the package first."""
        members = score_members("0220")
        if data is None:
            del members[score_name("0220", name, channel)]
        else:
            members[score_name("0220", name, channel)] = data
        self.count = getattr(self, "count", 0) + 1
        pac = song_pac("0220", members=members)
        live = self.write_live({"0220": pac}, f"live{self.count}")
        files = package({"0220": pac})
        if prepare:
            prepare(files)
        if data is not None and channel in COUNTS:
            edit_manifest(files, lambda manifest: manifest["songs"]["0220"]["charts"][name]["channels"][str(channel)]
                          .update(sha256=sha256(data)))
            if channel == 1:
                edit_manifest(files, lambda manifest: manifest["songs"]["0220"]["charts"][name]
                              .update(score_sha256=sha256(data)))
        return self.run_check(files, live=live, name=f"charts{self.count}")

    def test_chart_without_the_notes_of_channels_2_to_4(self):
        # What a converter that reads channel 1 alone writes: its ten entries and its own numbers.
        report = self.run_check(package(self.sources, notes=CHANNEL_1_NOTES, counts=COUNTS[1]))
        self.assertCaught(
            report,
            "0220/00: missing: no chart note for source channel 2 record 2 (tick 1680, note 60, gate 120): "
            "tap at 2750 on side 1",
            "0220/00: missing: no chart note for source channel 3 record 3 (tick 2880, note 56, gate 120): "
            "tap at 3500 on side 2",
            "0220/00: missing: no chart note for source channel 4 record 3 (tick 3360, note 61, gate 960): "
            "hold start at 3750 on side 1",
            "0220/00: missing: no chart note for source channel 4 record 3 (tick 3360, note 61, gate 960): "
            "hold end at 4250 on side 1",
            "0220/00: count: the chart has 6 taps, 2 hold starts and 2 hold ends; the source has 8 taps and 3 long",
            "0220/00: manifest: records is 9, not 13", "0220/00: manifest: skipped is 1, not 2",
            "0220/00: manifest: taps is 6; the source gives 8", "0220/00: manifest: holds is 2; the source gives 3",
            "0220/00: manifest: channels 2 records is 0, not 2")
        self.assertEqual([song["result"] for song in report["songs"].values()], ["FAIL"])
        self.assertEqual({row["result"] for row in report["songs"]["0220"]["sets"].values()}, {"FAIL"})

    def test_chart_with_only_some_of_the_notes_of_channels_2_to_4(self):
        # (ms, type) of the entries taken out, and the record whose note the chart then lacks. The three taps at
        # 2500 ms on the right are alike: the one without a chart note is the last of the order, channel 3's.
        for removed, where in (([(1750, 1)], "channel 2 record 2 (tick 1680, note 60, gate 120): tap at 2750"),
                               ([(2500, 1)], "channel 3 record 3 (tick 2880, note 56, gate 120): tap at 3500"),
                               ([(2750, 2), (3250, 3)], "channel 4 record 3 (tick 3360, note 61, gate 960): hold")):
            with self.subTest(where=where):
                files = package(self.sources)

                def remove(value):
                    notes = value["live_notes"]
                    for time, kind in removed:
                        del notes[next(index for index, note in enumerate(notes)
                                       if (note["call_time"], note["note_type"]) == (1000 + time, kind))]
                    renumber(notes)
                edit(files, "0220/00.json", remove)
                report = self.run_check(files)
                self.assertCaught(report, f"0220/00: missing: no chart note for source {where}", "0220/00: count:")
                missing = [reason for reason in report["failures"] if "missing:" in reason]
                self.assertEqual(len(missing), len(removed), missing)
                self.assertEqual(report["songs"]["0220"]["sets"]["01"]["result"], "OK")

    def test_time_of_a_channel_2_note_off_by_one_millisecond(self):
        files = package(self.sources)

        def late(value):
            note = next(note for note in value["live_notes"] if note["call_time"] == 2750)
            note["call_time"] += 1
        edit(files, "0220/00.json", late)
        report = self.run_check(files)
        self.assertCaught(report, "0220/00: time: id 6 (tap) has call_time 2751; source channel 2 record 2 (tick 1680, "
                          "note 60, gate 120): tap at 2750 on side 1", only=True)

    def test_other_lead_or_tempo_rows_in_a_note_channel_fail_and_channel_1_times_the_notes(self):
        # The package is the one for channel 1's clock and lead: nothing but the difference itself is reported.
        report = self.replaced(3, scd(TRACKS[3], 1007, channel=3))
        self.assertCaught(report, "0220/00: source: channel 3 has lead 1007, channel 1 has 1000", only=True)
        self.assertEqual(report["songs"]["0220"]["sets"]["01"]["result"], "OK")
        row = report["songs"]["0220"]["sets"]["00"]
        self.assertEqual((row["result"], row["lead"], row["last"]), ("FAIL", 1000, 4250))

        # With its own tempo rows the long note of channel 4 would be 3500..4500, not 2750..3250.
        slow = [TEMPO[0], (2, 1920, 500000, 0, 0), TRACKS[4][2]]
        report = self.replaced(4, scd(slow, 1000, channel=4))
        self.assertCaught(report, "0220/00: source: channel 4 has other tempo rows than channel 1 (row 2 is tick 1920 "
                          "tempo 500000, channel 1 has tick 1920 tempo 250000)", only=True)
        report = self.replaced(2, scd([row for row in TRACKS[2] if row != TEMPO[1]], 1000, channel=2))
        self.assertCaught(report, "0220/00: source: channel 2 has other tempo rows than channel 1 (1 rows, channel 1 "
                          "has 2)", only=True)
        # Channel 1 itself with another clock: the notes of every channel after tick 1920 are then later.
        report = self.replaced(1, scd([TEMPO[0], (2, 1920, 251000, 0, 0), *ROWS[1:6], *ROWS[7:]], 1000))
        self.assertCaught(report, "0220/00: source: channel 2 has other tempo rows than channel 1 (row 2 is tick 1920 "
                          "tempo 250000, channel 1 has tick 1920 tempo 251000)",
                          "0220/00: hold-end: id 14 ends a hold at 4250; source channel 4 record 3 (tick 3360, "
                          "note 61, gate 960): hold end at 4255 on side 1")

        # Channels 5, 6 and 7 give no note, so their lead and tempo rows are not compared.
        for channel in (5, 6, 7):
            report = self.replaced(channel, scd([(2, 0, 400000, 0, 0), *TRACKS[channel][2:]], 3, channel=channel))
            self.assertEqual((channel, report["failures"]), (channel, []))

    def test_other_division_in_a_note_channel(self):
        report = self.replaced(2, scd(TRACKS[2], 1000, division=960, channel=2))
        self.assertCaught(report, "0220/00: source: channel 2 has division 960, channel 1 has 480", only=True)
        self.assertNotIn("taps", report["songs"]["0220"]["sets"]["00"])

    def test_missing_score_of_a_note_channel(self):
        for channel in (2, 3, 4):
            with self.subTest(channel=channel):
                report = self.replaced(channel, None)
                self.assertCaught(report, f"0220/00: source: the channel {channel} score is missing", only=True)
                self.assertIn("The package must not have this chart.", report["failures"][0])
                self.assertEqual(report["songs"]["0220"]["sets"]["01"]["result"], "OK")
        # The same source without a package chart for it: still a failure of the set, in other words.
        def unpack(files):
            del files["0220/00.json"]
            edit_manifest(files, lambda manifest: manifest["songs"]["0220"]["charts"].pop("00"))
        report = self.replaced(3, None, prepare=unpack)
        self.assertCaught(report, "0220/00: source: the channel 3 score is missing", only=True)
        self.assertNotIn("must not have", report["failures"][0])
        # A score of another channel in its place is not that channel's score.
        report = self.replaced(3, scd(TRACKS[3], 1000, channel=4))
        self.assertCaught(report, "0220/00: source: channel 3: " + check.BAD_SCORE, only=True)
        # Channels 5, 6 and 7 give no note: a set without them has the same chart.
        for channel in (5, 6, 7):
            self.assertEqual((channel, self.replaced(channel, None)["failures"]), (channel, []))
        # Without channel 1 there is no set at all.
        report = self.replaced(1, None)
        self.assertCaught(report, "0220: extra: the package has a chart for set 00, which the source does not have",
                          only=True)

    def test_note_in_channel_6_or_7(self):
        for channel in (6, 7):
            for number in (60, 64, 43):
                with self.subTest(channel=channel, number=number):
                    report = self.replaced(channel, scd([*TEMPO, (4, 0, 60, 100, 120), (0, 480, number, 100, 120),
                                                         (0, 960, 55, 100, 480)], 1000, channel=channel))
                    self.assertCaught(report, f"0220/00: source: channel {channel} record 4 (tick 480, note {number}) "
                                      "passes the note filter (2 such records)", only=True)
                    self.assertIn("The package must not have this chart.", report["failures"][0])
            # A number the filter rejects is no note there either, and a kind 4 record is never loaded.
            report = self.replaced(channel, scd([*TEMPO, (0, 480, 0, 100, 120), (0, 480, 65, 100, 120),
                                                 (4, 480, 60, 100, 120)], 1000, channel=channel))
            self.assertEqual((channel, report["failures"]), (channel, []))
            report = self.replaced(channel, scd(TEMPO, 1000, channel=channel)[:-8])
            self.assertCaught(report, f"0220/00: source: channel {channel}: " + check.BAD_SCORE, only=True)

    def test_kind_3_record_is_no_note_in_any_channel(self):
        # A kind 3 record with a lane's note number, as a tap and as a long note: the game never loads it, so the
        # package for the song without it is still the right one, numbers included.
        for channel in (1, 2, 3, 4, 6, 7):
            with self.subTest(channel=channel):
                rows = [*TRACKS[channel], (3, 480, 60, 100, 120), (3, 960, 57, 100, 960)]
                self.assertEqual(self.replaced(channel, scd(rows, 1000, channel=channel))["failures"], [])

    def test_special_note_or_slow_long_note_in_channel_2_to_4(self):
        for row, word in (((0, 3000, 64, 100, 120), "Note number 64 is a special object whose meaning is not known "
                           "(channel 3 record 4)."), ((0, 3000, 60, 1, 480), "velocity 1 has a flag whose meaning is "
                                                      "not known (channel 3 record 4).")):
            with self.subTest(word=word):
                report = self.replaced(3, scd([*TRACKS[3], row], 1000, channel=3))
                self.assertCaught(report, "0220/00: source:", only=True)
                self.assertIn(word + " The package must not have this chart.", report["failures"][0])

    def test_manifest_channels(self):
        other = score_name("0220", "02", 3)
        for channel, key, value in (("1", "taps", 7), ("1", "records", 13), ("2", "records", 3), ("2", "skipped", 0),
                                    ("2", "taps", True), ("3", "taps", 0), ("4", "holds", 0), ("4", "taps", 1),
                                    ("4", "score", other), ("3", "sha256", "0" * 64), ("1", "sha256", None)):
            with self.subTest(channel=channel, key=key):
                files = package(self.sources)
                edit_manifest(files, lambda manifest: manifest["songs"]["0220"]["charts"]["02"]["channels"][channel]
                              .update({key: value}))
                self.assertCaught(self.run_check(files), f"0220/02: manifest: channels {channel} {key} is {value!r}, "
                                  "not ", only=True)
        for change in (lambda entry: entry.pop("channels"), lambda entry: entry["channels"].pop("4"),
                       lambda entry: entry["channels"].update({"5": entry["channels"]["4"]}),
                       lambda entry: entry["channels"].update({"2": None}),
                       lambda entry: entry.update(channels=list(entry["channels"].values()))):
            files = package(self.sources)
            edit_manifest(files, lambda manifest: change(manifest["songs"]["0220"]["charts"]["02"]))
            self.assertCaught(self.run_check(files), "0220/02: manifest: channels does not list the channels "
                              "1, 2, 3, 4", only=True)
        # A number of one channel left out.
        files = package(self.sources)
        edit_manifest(files, lambda manifest: manifest["songs"]["0220"]["charts"]["02"]["channels"]["3"].pop("skipped"))
        self.assertCaught(self.run_check(files), "0220/02: manifest: channels 3 skipped is None, not 0", only=True)

    def test_set_with_channel_1_missing_in_a_song_that_is_not_packed(self):
        members = score_members("1130")
        del members[score_name("1130", "04")]
        self.write_live({"1130": song_pac("1130", members=members)})
        report = self.run_check(package(self.sources))
        self.assertEqual((report["result"], sorted(report["songs"])), ("OK", ["0220"]))
        self.assertCaught(self.run_check(package(self.sources), songs=["1130"]),
                          "1130: source: the song has only the sets 00, 01, 02, 03 of 00..04")


class RuleTest(unittest.TestCase):
    def score(self, rows, division=480, channel=1, lead=0):
        return check.read_score(scd(rows, lead, division, channel), channel)

    def test_notes_of_the_four_channels_on_the_clock_of_channel_1(self):
        # Channel 4 has its own lead and tempo rows here: its long note is still 2750..3250 after channel 1's lead.
        scores = {channel: self.score(TRACKS[channel], channel=channel, lead=1000) for channel in (1, 2, 3)}
        scores[4] = self.score([(2, 0, 1000000, 0, 0), TRACKS[4][2]], channel=4, lead=77)
        notes, stats = check.source_notes(scores, SIDE)
        self.assertEqual([(note["channel"], note["record"], note["position"], note["note"], note["start"], note["end"])
                          for note in notes if note["channel"] != 1],
                         [(2, 2, 1, 60, 2750, None), (3, 3, 2, 56, 3500, None), (4, 2, 1, 61, 3750, 4250)])
        self.assertEqual(stats["channels"], {str(channel): dict(zip(COUNT_KEYS, COUNTS[channel]))
                                             for channel in COUNTS})
        self.assertEqual([stats[key] for key in COUNT_KEYS], [13, 8, 3, 2])
        self.assertEqual((stats["skill"], stats["notes"], stats["first"], stats["last"], stats["lead"]),
                         (3, 14, 1500, 4250, 1000))
        self.assertEqual(stats["skipped_notes"], {"0": 2})
        # Channel 1 alone, as a reader of one channel has it.
        notes, stats = check.source_notes({1: scores[1]}, SIDE)
        self.assertEqual(([stats[key] for key in COUNT_KEYS], stats["skill"], stats["last"]), ([9, 6, 2, 1], 0, 3500))

    def test_order_of_entries_of_several_channels(self):
        def note(channel, position, side, start, end=None):
            return {"channel": channel, "position": position, "side": side, "start": start, "end": end}
        notes = [note(1, 7, 2, 3000), note(2, 1, 2, 3000), note(1, 9, 2, 3000), note(3, 0, 2, 3000),
                 note(2, 0, 2, 2000, 3000), note(4, 0, 2, 3000, 4000), note(4, 5, 1, 3000), note(1, 3, 2, 3000, 4000)]
        # Time, side, then hold end < tap < hold start, then the channel, then the place in the channel's file.
        self.assertEqual([(time, side, kind, value["channel"], value["position"])
                          for time, side, kind, value in check.expected_entries(notes)],
                         [(2000, 2, 2, 2, 0), (3000, 1, 1, 4, 5), (3000, 2, 3, 2, 0), (3000, 2, 1, 1, 7),
                          (3000, 2, 1, 1, 9), (3000, 2, 1, 2, 1), (3000, 2, 1, 3, 0), (3000, 2, 2, 1, 3),
                          (3000, 2, 2, 4, 0), (4000, 2, 3, 1, 3), (4000, 2, 3, 4, 0)])

    def test_scores_of_a_song_by_set_and_channel(self):
        scores = check.song_scores(song_pac("0220"))
        self.assertEqual((sorted(scores), sorted(scores["0220"])), (["0220"], sorted(LEADS)))
        self.assertEqual(sorted(scores["0220"]["03"]), [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(scores["0220"]["03"][4], (score_name("0220", "03", 4), scd(TRACKS[4], 1030, channel=4)))
        self.assertEqual(check.song_scores(song_pac("0220"), "0230"), {})

    def test_notes_of_channel_6_or_7(self):
        rows = [*TEMPO, (0, 480, 60, 100, 120), (0, 480, 0, 100, 120), (4, 480, 60, 100, 120), (0, 960, 75, 1, 0),
                (0, 960, 76, 100, 120), (0, 960, 53, 100, 120)]
        self.assertEqual(check.event_notes(self.score(rows, channel=6)), [(3, 480, 60), (6, 960, 75)])
        self.assertEqual(check.event_notes(self.score(TEMPO, channel=7)), [])

    def test_eboot_time_rule_in_single_precision(self):
        score = self.score(ROWS)
        segments = check.tempo_segments(score)
        # 500000 / 480 as a single is 1041.6666259765625; x 1920 = 1999999.921875, as a single 1999999.875: the
        # second segment starts at 1999999 us, not at 2000000.
        self.assertEqual(segments, [(0, 1920, 0, 1041.6666259765625), (1920, 0, 1999999, 520.8333129882812)])
        self.assertEqual([check.tick_milliseconds(segments, tick) for tick in (0, 480, 1200, 1919, 1920, 2880)],
                         [0, 500, 1250, 1999, 2000, 2500])
        # Tick 12 is 12.5 ms exactly: the single rate gives 12.4999995 + 0.5 -> 12, the rational rule 13.
        self.assertEqual(check.tick_milliseconds(segments, 12), 12)
        exact = check.exact_clock(score)
        self.assertEqual(exact(12), Fraction(12500))
        self.assertEqual(exact(2880), Fraction(2500000))
        notes, stats = check.source_notes({1: self.score([(2, 0, 500000, 0, 0), (0, 12, 60, 100, 120)])}, SIDE)
        self.assertEqual((notes[0]["start"], notes[0]["start_exact"]), (12, 13))
        self.assertEqual((stats["max_rational_diff_ms"], stats["rational_diff_entries"]), (1, 1))
        self.assertEqual(stats["max_rational_error_ms"], 0.5)  # 12 against 12.5 before rounding

    def test_segment_start_is_a_single_at_every_step(self):
        # 500000 / 480 as a single x 1440 ticks = 1499999.94140625 us: the nearest single is 1500000.0, and the
        # second segment starts at 1500000 us. Kept as a double it would start at 1499999.
        self.assertEqual(check.tempo_segments(self.score([(2, 0, 500000, 0, 0), (2, 1440, 250000, 0, 0)])),
                         [(0, 1440, 0, 1041.6666259765625), (1440, 0, 1500000, 520.8333129882812)])
        # Three roundings, each one seen here. The second start: 48000 ticks = 49999998.046875 us, as a single (4
        # apart there) 50000000. The third: 18 ticks = 18749.999267578125 us, as a single 18750.0; 50000000 + 18750
        # is halfway between the singles 50018748 and 50018752 and goes to the even one, 50018752.
        #   the product not made a single first: 50018749.99926... rounds down, 50018748;
        #   the sum not made a single:           50018750;
        #   all in doubles:                      49999998.046875 + 18749.999267578125, cut to 50018747.
        rows = [(2, 0, 500000, 0, 0), (2, 48000, 500000, 0, 0), (2, 48018, 500000, 0, 0)]
        self.assertEqual(check.tempo_segments(self.score(rows)),
                         [(0, 48000, 0, 1041.6666259765625), (48000, 48018, 50000000, 1041.6666259765625),
                          (48018, 0, 50018752, 1041.6666259765625)])
        # Steps of 8 us: a row one tick on adds 1041.67 us to 104166664, and the single keeps 1040.
        rows = [(2, 0, 500000, 0, 0), (2, 100000, 500000, 0, 0), (2, 100001, 500000, 0, 0), (0, 100001, 60, 100, 120)]
        self.assertEqual([segment[2] for segment in check.tempo_segments(self.score(rows))], [0, 104166664, 104167704])

    def test_tempo_rows_count_in_the_order_of_the_file(self):
        # The row of tick 960 comes after the row of tick 1920 in the file. The second segment, 1920 to 960, holds
        # no tick, and its -960 ticks take 500000 us off the start of the third: 1999999 - 499999.97 -> 1499999.
        rows = [(2, 0, 500000, 0, 0), (2, 1920, 250000, 0, 0), (2, 960, 400000, 0, 0)]
        score = self.score(rows)
        self.assertEqual(score["tempos"], [(0, 500000), (1920, 250000), (960, 400000)])
        segments = check.tempo_segments(score)
        self.assertEqual(segments, [(0, 1920, 0, 1041.6666259765625), (1920, 960, 1999999, 520.8333129882812),
                                    (960, 0, 1499999, 833.3333129882812)])
        # Ticks under 1920 are in the first segment (tick 1000: 1041.67 ms), the others in the third (tick 2000:
        # 1499999 us + 1040 ticks x 833.33 us). With the rows put in tick order the six times would be
        # 500, 1033, 1799, 1800, 1842, 2300.
        self.assertEqual([check.tick_milliseconds(segments, tick) for tick in (480, 1000, 1919, 1920, 2000, 2880)],
                         [500, 1042, 1999, 2300, 2367, 3100])

    def test_tick_before_the_first_tempo_row_is_timed_by_the_first_segment(self):
        rows = [(2, 480, 500000, 0, 0), (2, 960, 250000, 0, 0), (0, 0, 60, 100, 120), (0, 240, 61, 100, 120)]
        score = self.score(rows, lead=1000)
        segments = check.tempo_segments(score)
        self.assertEqual(segments, [(480, 960, 0, 1041.6666259765625), (960, 0, 499999, 520.8333129882812)])
        # No segment holds ticks 0 and 240. The first one counts back from its tick 480: -499.99998 + 0.5 and
        # -249.99999 + 0.5 ms, cut towards zero. The last one would give 0 and 125.
        self.assertEqual([check.tick_milliseconds(segments, tick) for tick in (0, 240, 480)], [-499, -249, 0])
        notes, stats = check.source_notes({1: score}, SIDE)
        self.assertEqual([(note["start"], note["start_exact"]) for note in notes], [(501, 500), (751, 750)])
        self.assertEqual((stats["first"], stats["max_rational_diff_ms"]), (501, 1))

    def test_only_kind_0_records_are_notes(self):
        # Kinds 3 and 4 with a lane's note number, short and long: never loaded. One kind 0 record: one note.
        rows = [(2, 0, 500000, 0, 0), (3, 480, 60, 100, 120), (3, 480, 60, 100, 960), (4, 480, 60, 100, 120),
                (0, 960, 61, 100, 120), (3, 1440, 64, 100, 120), (3, 1440, 57, 1, 960)]
        notes, stats = check.source_notes({1: self.score(rows)}, SIDE)
        self.assertEqual([(note["record"], note["note"], note["start"], note["end"]) for note in notes],
                         [(5, 61, 1000, None)])
        self.assertEqual([stats[key] for key in COUNT_KEYS], [1, 1, 0, 0])
        self.assertEqual(check.event_notes(self.score(rows, channel=6)), [(5, 960, 61)])
        self.assertEqual(check.event_notes(self.score([row for row in rows if row[0]], channel=7)), [])

    def test_two_tempo_records_on_one_tick(self):
        # The first of the two has an empty range (tick < end never holds): the later one counts, in both rules.
        score = self.score([(2, 0, 500000, 0, 0), (2, 960, 123456, 0, 0), (2, 960, 250000, 0, 0)])
        segments = check.tempo_segments(score)
        self.assertEqual([check.tick_milliseconds(segments, tick) for tick in (480, 960, 1440)], [500, 1000, 1250])
        self.assertEqual(check.exact_clock(score)(1440), Fraction(1250000))

    def test_long_note_rule(self):
        def kinds(division, gates):
            rows = [(2, 0, 500000, 0, 0)] + [(0, 480 * index, 60, 100, gate) for index, gate in enumerate(gates)]
            notes, _ = check.source_notes({1: self.score(rows, division)}, SIDE)
            return [note["end"] is not None for note in notes]
        self.assertEqual(kinds(480, [0, 60, 80, 120, 121, 160, 240]), [False] * 4 + [True] * 3)
        self.assertEqual(kinds(483, [120, 121]), [False, True])  # 483 / 4 is 120 in integers
        self.assertEqual(kinds(480, [0xFFFFFFFF]), [False])  # the gate is compared as a signed number

    def test_note_numbers(self):
        rows = [(2, 0, 500000, 0, 0)] + [(0, 480, number, 100, 120) for number in (0, 42, 52, 53, 65, 66, 76, 127)]
        notes, stats = check.source_notes({1: self.score(rows)}, SIDE)
        self.assertEqual((notes, stats["skipped"], stats["records"]), ([], 8, 8))
        for number in (43, 51, 54, 64, 67, 75):
            with self.assertRaisesRegex(ValueError, f"Note number {number} "):
                check.source_notes({1: self.score([(2, 0, 500000, 0, 0), (0, 480, number, 100, 120)])}, SIDE)
        rows = [(2, 0, 500000, 0, 0)] + [(0, 480, number, 100, 120) for number in range(55, 64)]
        notes, _ = check.source_notes({1: self.score(rows)}, SIDE)
        self.assertEqual([note["side"] for note in notes], [SIDE[number] for number in range(55, 64)])

    def test_score_reader(self):
        good = scd(ROWS, 1000)
        self.assertEqual(check.read_score(good)["lead"], 1000)
        for data in (good[:-1], b"Scar" + good[4:], scd(ROWS, 1000, channel=2), scd(ROWS, 1000, division=0),
                     scd([(0, 0, 60, 100, 120)] + ROWS[1:6], 1000), good + bytes(32)):
            with self.assertRaisesRegex(ValueError, check.BAD_SCORE):
                check.read_score(data)
        # The header names the channel; only channel 1, the clock, needs tempo rows.
        self.assertEqual(check.read_score(scd(ROWS, 1000, channel=3), 3)["channel"], 3)
        self.assertEqual(check.read_score(scd(ROWS[1:3], 1000, channel=3), 3)["tempos"], [])
        for channel in (1, 2, 4):
            with self.assertRaisesRegex(ValueError, check.BAD_SCORE):
                check.read_score(scd(ROWS, 1000, channel=3), channel)

    def test_risk_counts_by_hand(self):
        def note(index, side, start, end=None):
            return {"channel": 1, "position": index, "side": side, "start": start, "end": end}
        notes = [note(0, 1, 2100), note(1, 1, 2100), note(2, 1, 3000, 3200), note(3, 1, 3100),
                 note(4, 1, 3150, 4000), note(5, 2, 3500, 5000)]
        # Side 1 entries: 2100, 2100, 3000, 3100, 3150, 3200, 4000. The second 2100 is "same"; 3100 and the start
        # 3150 are inside the long 3000..3200; that long and 3150..4000 overlap; 3150..4000 and the right long
        # 3500..5000 overlap; the gaps 100, 50, 50 are under 141; 3000..3200 is under 324.
        self.assertEqual(check.risk_counts(notes), {"same": 1, "inhold": 2, "holdsame": 1, "holdboth": 1, "gap": 3,
                                                    "short": 1, "early": 0, "many": 0})
        mirrored = [dict(value, side=3 - value["side"]) for value in notes]
        self.assertEqual(check.risk_counts(mirrored), check.risk_counts(notes))
        ranges = {"gap": 51, "hold": 200, "first": 2101, "notes": 8}
        self.assertEqual(check.risk_counts(notes, ranges), {"same": 1, "inhold": 2, "holdsame": 1, "holdboth": 1,
                                                            "gap": 2, "short": 0, "early": 1, "many": 1})
        # Touching spans do not overlap, and a note on the end of a hold is "same", not inside it.
        touching = [note(0, 1, 3000, 4000), note(1, 1, 4000, 5000), note(2, 2, 5000, 6000), note(3, 1, 5000)]
        self.assertEqual(check.risk_counts(touching), {"same": 2, "inhold": 0, "holdsame": 0, "holdboth": 0, "gap": 0,
                                                       "short": 0, "early": 0, "many": 0})

    def test_stock_ranges(self):
        with tempfile.TemporaryDirectory() as folder:
            def stage(name, notes):
                Path(folder, name).write_text(json.dumps({"live_notes": [
                    {"call_time": time, "note_position": side, "note_type": kind} for time, side, kind in notes]}))
            stage("1.json", [(2999, 1, 4), (3000, 1, 1), (3200, 1, 1), (3300, 2, 2), (3350, 1, 1), (3700, 2, 3),
                             (3701, 1, 5)])
            stage("2.json", [(2500, 2, 1), (2500, 1, 1), (2700, 2, 1)])
            Path(folder, "3.json").write_text("{}")
            self.assertEqual(check.stock_ranges(folder),
                             {"gap": 150, "hold": 400, "first": 2500, "notes": 5, "files": 2})
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(ValueError, check.BAD_STOCK):
            check.stock_ranges(folder)

    def test_stock_folder_replaces_the_ranges(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "live" / "0220").mkdir(parents=True)
            (root / "live" / "0220" / "0220.pac").write_bytes(pac := song_pac("0220"))
            for path, data in package({"0220": pac}).items():
                (root / "charts" / path).parent.mkdir(parents=True, exist_ok=True)
                (root / "charts" / path).write_bytes(data)
            (root / "stock").mkdir()
            (root / "stock" / "1.json").write_text(json.dumps({"live_notes": [
                {"call_time": time, "note_position": side, "note_type": kind}
                for time, side, kind in ((1200, 1, 1), (1900, 1, 2), (2500, 1, 3), (2600, 1, 1))]}))
            report = check.check_package(root / "live", root / "charts", stock=root / "stock")
            self.assertEqual(report["result"], "OK")
            self.assertEqual({key: report["stock_ranges"][key] for key in ("gap", "hold", "first", "notes")},
                             {"gap": 100, "hold": 600, "first": 1200, "notes": 4})
            # First note 1500 is not before 1200; fourteen entries are more than 4; the three longs (500 ms) are
            # under 600.
            risks = report["songs"]["0220"]["sets"]["00"]["risks"]
            self.assertEqual((risks["early"], risks["many"], risks["short"]), (0, 1, 3))
            self.assertIn("600ms", check.markdown(report))


if __name__ == "__main__":
    unittest.main()
