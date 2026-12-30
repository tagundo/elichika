"""One SIFAC song from its archive to charts in the game and back: converter, checker and installer together.

The song archive is made here, with the builders of the converter's tests: an ARC whose score.pac holds the sets
00 to 04 with the scores of the channels 1 to 7. No game file is used. The converter writes the chart package as a
ZIP and as a folder, the checker compares both with the archive, and the installer puts the ZIP into the
synthetic server of the installer's tests and takes it out again.
"""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sifac_chart_check as check  # noqa: E402
import sifac_chart_convert as convert  # noqa: E402
import sifac_charts as charts  # noqa: E402
from tests import test_sifac_chart_convert as arcade  # noqa: E402
from tests import test_sifac_charts as game  # noqa: E402
from tests.test_sifac_charts import setUpModule, tearDownModule  # noqa: E402,F401

CODE, LIVE = "0001", 93001      # a song of the installer's fixture and its live id
SETS = {"00": 10, "01": 20, "02": 30, "03": 35, "04": 37}
LEAD = 1500                     # of set 00; every next set has 10 ms more
TEMPO = [arcade.tempo(0, 500000), arcade.tempo(1920, 375000)]
# What ``channels`` puts into the chart of each set: taps, long notes, skipped records and SIFAS notes.
NUMBERS = {"00": (7, 5, 2, 17), "01": (11, 5, 2, 21), "02": (15, 5, 2, 25), "03": (19, 5, 2, 29), "04": (23, 5, 2, 33)}
LAST = 10625                    # ms of tick 12960, where the last long note ends: 1920 x 500000 / 480 + 11040 x 375000 / 480


def channels(place):
    """{channel: rows} of the chart set number ``place`` (0 to 4).

    Channel 1 has taps and long notes on both sides, a gate of 120 (a tap) and of 121 (long), a velocity of 97
    and a record that is no note; every higher set has four more taps. The channels 2, 3 and 4 have the tempo
    rows of channel 1 and a few notes. Channel 5 has records that are no notes, and 6 and 7 have a tempo only.
    """
    note = arcade.note
    one = [*TEMPO, note(0, 63), note(0, 55), note(480, 59, 120), note(960, 61, 121, 97), note(1440, 0),
           *(note(2400 + 240 * step, 55 + step % 9, 60) for step in range(4 * place + 2)),
           note(9600, 56, 960), note(9600, 62, 960)]
    return {1: one, 2: [*TEMPO, note(10800, 60), note(10800, 58)], 3: [*TEMPO, note(11520, 57, 480)],
            4: [*TEMPO, note(12480, 63, 480), note(12480, 0)],
            5: [arcade.tempo(0, 250000), note(0, 55, 4800), note(4800, 43, 240, 1)],
            6: [arcade.tempo(0, 125000)], 7: [arcade.tempo(0, 500000)]}


def song():
    """The archive of the song: the channels 1 to 4 of a set have its lead, the others one of their own."""
    members = {}
    for place, name in enumerate(SETS):
        for channel, rows in channels(place).items():
            members[f"score_{CODE}_{name}_round_trip_ch{channel}.scd"] = arcade.scd(
                rows, lead=LEAD + 10 * place if channel < 5 else 7 * channel, channel=channel)
    return arcade.arc({"score.pac": arcade.arc(members), "timeline.pac": b"timeline"}, f"{CODE}.pac", b"scds")


def files_of(package):
    """{name: bytes} of a chart package, a folder or a ZIP."""
    package = Path(package)
    if package.is_dir():
        return {path.relative_to(package).as_posix(): path.read_bytes() for path in sorted(package.rglob("*"))
                if path.is_file()}
    with zipfile.ZipFile(package) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def encode(value):
    """A file of a chart package."""
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def write(package, files):
    package = Path(package)
    if package.suffix == ".zip":
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        return package
    for name, data in files.items():
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_bytes(data)
    return package


def quiet(tool, *words):
    """(exit code, what the tool printed, what it said on stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = tool.main([str(word) for word in words])
    return code, out.getvalue(), err.getvalue()


class RoundTripTests(game.OneSong):
    def setUp(self):
        super().setUp()
        self.work = self.root.parent / "round-trip"
        self.live = self.work / "live"
        (self.live / CODE).mkdir(parents=True)
        (self.live / CODE / f"{CODE}.pac").write_bytes(song())
        self.made = {}
        for name in ("charts.zip", "charts"):
            code, out, err = quiet(convert, "--live", self.live, "--output", self.work / name)
            self.assertEqual((code, err), (0, ""), out)
            self.made[name] = self.work / name

    def checked(self, package):
        """(result, reasons, charts compared, charts equal to the source, songs) of the checker's report."""
        report = check.check_package(self.live, package)
        totals = report["totals"].values()
        return (report["result"], report["failures"], sum(total["charts"] for total in totals),
                sum(total["ok"] for total in totals), sorted(report["songs"]))

    def test_the_package_is_the_same_as_a_zip_and_as_a_folder_and_equals_the_source(self):
        packed = files_of(self.made["charts.zip"])
        self.assertEqual(packed, files_of(self.made["charts"]))
        self.assertEqual(sorted(packed), [*(f"{CODE}/{name}.json" for name in SETS), "charts.json"])
        manifest = json.loads(packed["charts.json"])
        self.assertEqual(list(manifest["songs"]), [CODE])
        for place, (name, kind) in enumerate(SETS.items()):
            entry = manifest["songs"][CODE]["charts"][name]
            self.assertEqual((entry["type"], entry["taps"], entry["holds"], entry["skipped"], entry["notes"]),
                             (kind, *NUMBERS[name]))
            self.assertEqual((entry["lead"], entry["first"], entry["last"]),
                             (LEAD + 10 * place, LEAD + 10 * place, LEAD + 10 * place + LAST))
            self.assertEqual(len(json.loads(packed[f"{CODE}/{name}.json"])["live_notes"]), NUMBERS[name][3])
        for name, package in self.made.items():
            with self.subTest(package=name):
                self.assertEqual(self.checked(package), ("OK", [], 5, 5, [CODE]))
                code, out, err = quiet(check, "--live", self.live, "--charts", package)
                self.assertEqual((code, err), (0, ""), out)

    def test_the_zip_is_installed_listed_and_removed(self):
        packed = files_of(self.made["charts.zip"])
        self.assertEqual(self.put(self.made["charts.zip"]), {"changed": True, "dry_run": False, "regions": {self.region: {
            "installed": [CODE], "unchanged": [], "skipped": [], "absent": []}}})
        self.assertEqual([row[:2] for row in self.difficulties(LIVE)],
                         [(LIVE * 1000 + kind * 10 + 1, kind) for kind in SETS.values()])
        for name, kind in SETS.items():
            ident = LIVE * 1000 + kind * 10 + 1
            chart = json.loads(packed[f"{CODE}/{name}.json"])
            self.assertEqual(chart["live_difficulty_id"], 0)
            # The installed file is the chart of the package under its own id, and nothing else.
            self.assertEqual(self.chart(ident).read_bytes(), json.dumps(
                {**chart, "live_difficulty_id": ident}, ensure_ascii=False, separators=(",", ":")).encode())
        song = charts.status(self.root)["regions"][self.region][CODE]
        self.assertEqual((song["live_id"], song["original"]), (LIVE, True))
        self.assertEqual({kind: (chart["live_difficulty_id"], chart["notes"], chart["file"])
                          for kind, chart in song["charts"].items()},
                         {str(kind): (LIVE * 1000 + kind * 10 + 1, NUMBERS[name][3], "ok") for name, kind in SETS.items()})
        self.assertEqual(self.put(self.made["charts"])["changed"], False)  # The folder holds the same charts.
        self.assertEqual(self.take(), {"changed": True, "regions": {self.region: {"removed": [CODE], "lost": []}},
                                       "leftovers": []})
        self.unchanged()
        self.assertEqual((self.marks(), self.work_files()), (None, []))
        self.assertEqual(charts.status(self.root), {"unfinished": False, "regions": {"gl": {}, "jp": {}}, "leftovers": {}})

    def test_a_flipped_side_in_the_manifest_is_refused_by_the_checker_and_the_installer(self):
        files = files_of(self.made["charts"])
        manifest = json.loads(files["charts.json"])
        self.assertEqual(sorted(manifest["note_side"]), [str(number) for number in range(55, 64)])
        # Written as the converter writes it: the same bytes when nothing is flipped.
        self.assertEqual(encode(manifest), files["charts.json"])
        for number, side in manifest["note_side"].items():
            flipped = json.loads(files["charts.json"])
            flipped["note_side"][number] = 3 - side
            changed = {**files, "charts.json": encode(flipped)}
            for name in (f"flipped-{number}.zip", f"flipped-{number}"):
                with self.subTest(note=number, package=name):
                    package = write(self.work / name, changed)
                    result, reasons, compared, equal, _ = self.checked(package)
                    self.assertEqual((result, compared, equal), ("FAIL", 0, 0))
                    self.assertEqual([reason.split(": ")[:2] for reason in reasons], [["charts.json", "side"]])
                    self.assertEqual(quiet(check, "--live", self.live, "--charts", package)[0], 1)
                    with self.assertRaises(ValueError) as refusal:
                        self.put(package)
                    self.assertEqual(str(refusal.exception).split("\n")[0], charts.BAD_PACKAGE)
                    self.assertEqual(quiet(charts, "install", "--root", self.root, "--charts", package,
                                           "--region", self.region), (1, "", f"{charts.BAD_PACKAGE}\nnote_side\n"))
        self.unchanged()
        self.assertEqual((self.marks(), self.work_files()), (None, []))


if __name__ == "__main__":
    unittest.main()
