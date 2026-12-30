"""Converted arcade charts of installed SIFAC songs: packages, rows, files, both regions, removal and cut-off work.

Everything runs on the synthetic servers of the SIFAC tests, for the Global and for the Japanese databases. The
chart packages are made here in the layout the converter writes (charts.json and <song>/<set>.json); no
converter and no game data is used.
"""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import unittest
from unittest.mock import patch
import zipfile

from database_maintenance import BusyError, LockError, guard
import mv_song_remove
import mv_studio_live as studio
import mv_studio_manage as manage
import sifac_charts as charts
import sifac_install as sifac
from tests import test_sifac_install as songs
from tests.sifac_fixture import FakeKit
from tests.test_mv_studio_manage import closing_db, dump, query, region_paths
from tests.test_sifac_install import Case, Report, digests, tree

# Arcade chart set -> difficulty type, and arcade note number -> side (1 left, 2 right), as docs/sifac_charts.ko.md
# has them. Both are written out here: the installer has its own tables.
SETS = {"00": 10, "01": 20, "02": 30, "03": 35, "04": 37}
NOTE_SIDE = {"55": 2, "56": 2, "57": 2, "58": 2, "59": 2, "60": 1, "61": 1, "62": 1, "63": 1}
KEPT = ".sifac-charts/assets/stages"
# Open rows to copy play settings from. The songs of the fixture were made from live 21, which has a Beginner
# row (21101) already. 22351 has no constants and 23351 is not open: neither can be a template.
TEMPLATES = """
INSERT INTO m_live_difficulty VALUES (21201,21,2101,20,1,2000,12,21201,0,16001,NULL,1),
 (22351,22,2201,35,1,9400,20,22351,0,NULL,NULL,1),(23351,23,2301,35,3,9450,20,23351,0,NULL,NULL,1),
 (25351,25,2501,35,1,9500,20,25351,0,NULL,NULL,1),(25371,25,2501,37,1,9900,20,25371,0,NULL,NULL,1);
INSERT INTO m_live_difficulty_const VALUES (21201,4800,12),(23351,7100,29),(25351,7200,30),(25371,8400,40);
INSERT INTO m_live_difficulty_mission VALUES (21101,1,1,1),(21101,2,6,100),(25351,1,1,1);
INSERT INTO m_live_evaluation_drop VALUES (21101,1),(25371,2);
"""


DEFAULT = charts.INSTALLED
_all = patch.object(charts, "INSTALLED", tuple(charts.TYPES))


def setUpModule():
    """The machinery is tested with all five sets; the choice of the owner has its own test (ChosenDifficultyTests)."""
    _all.start()


def tearDownModule():
    _all.stop()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def note(time, kind=1, side=1):
    return {"id": 0, "call_time": time, "note_type": kind, "note_position": side, "gimmick_id": 0, "note_action": 1,
            "wave_id": 0, "note_random_drop_color": 99, "auto_judge_type": 20}


def number(notes):
    for ident, item in enumerate(notes, 1):
        item["id"] = ident
    return notes


def stage(seed, taps):
    """A chart as the converter writes it: taps on both sides around one hold on the right."""
    notes = [note(900 + seed, 2, 2), *(note(1000 + seed + 500 * index, side=1 + index % 2) for index in range(taps)),
             note(9000 + seed, 3, 2)]
    return {"live_difficulty_id": 0, "live_notes": number(notes), "live_wave_settings": [], "note_gimmicks": [],
            "stage_gimmick_dict": []}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def make_package(target, songs, *, revision=0, change=None, tamper=None, archive=False):
    """Write a chart package for the song codes. ``change(name, chart)`` alters a chart before it is written and
    counted; ``tamper(manifest, members)`` alters what is written afterwards."""
    members, manifest = {}, {"schema": 1, "format": "elichika-sifac-charts", "converter": 1, "note_side": dict(NOTE_SIDE), "songs": {}}
    for code in songs:
        entries = {}
        for index, (name, kind) in enumerate(SETS.items()):
            chart = stage(int(code) % 50 + index + 7 * revision, 3 + index)
            if change:
                change(name, chart)
            raw, notes = encode(chart), chart["live_notes"]
            members[f"{code}/{name}.json"] = raw
            entries[name] = {
                "type": kind, "file": f"{code}/{name}.json", "sha256": sha(raw), "score": f"score_{code}_{name}_test_ch1.scd",
                "score_sha256": sha(raw + b"score"), "lead": 0, "records": len(notes),
                "taps": sum(item["note_type"] == 1 for item in notes), "holds": sum(item["note_type"] == 2 for item in notes),
                "skipped": 0, "notes": len(notes), "first": notes[0]["call_time"] if notes else 0,
                "last": notes[-1]["call_time"] if notes else 0}
        manifest["songs"][code] = {"source": {"file": f"{code}.pac", "sha256": sha(code.encode())}, "charts": entries}
    if tamper:
        tamper(manifest, members)
    members.setdefault("charts.json", encode(manifest))
    target = Path(target)
    if archive:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as pack:
            for name, data in members.items():
                pack.writestr(name, data)
        return target
    for name, data in members.items():
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).write_bytes(data)
    return target


class ChartCase(Case):
    def setUp(self):
        super().setUp()
        for region in manage.REGIONS:
            with closing_db(self.root / "assets/db" / region / "masterdata.db") as db:
                db.executescript(TEMPLATES)
        self.stock, self.before = self.tables(), digests(self.other)
        self.master = self.folder / "masterdata.db"
        self.package = make_package(self.root.parent / "charts", ["0001", "0101"])

    def put(self, package=None, codes=None, regions=None, **options):
        return charts.install(self.root, package or self.package, codes, regions or [self.region], **options)

    def take(self, codes=None, regions=None, **options):
        return charts.remove(self.root, codes, regions or [self.region], **options)

    def chart(self, ident):
        return self.root / "assets/stages" / f"{ident}.json"

    def packaged(self, code, name, package=None):
        """What the installed file of a chart must hold."""
        chart = json.loads((Path(package or self.package) / code / f"{name}.json").read_bytes())
        return {**chart, "live_difficulty_id": (93000 + int(code)) * 1000 + SETS[name] * 10 + 1}

    def marks(self, region=None):
        """The list of converted charts without the mark of the change that wrote it."""
        try:
            return query(self.root / "assets/db" / (region or self.region) / "masterdata.db",
                         f"SELECT live_difficulty_id,live_id,kind,template_id,sha256,notes,saved FROM {charts.CHARTS} ORDER BY 1")
        except sqlite3.OperationalError:
            return None

    def snapshot(self):
        return self.tables((charts.CHARTS,)), self.marks(), tree(self.root)

    def work_files(self):
        """What a finished or abandoned change may not leave behind."""
        return [str(path.relative_to(self.root)) for path in self.root.rglob("*") if path.is_file() and (
            path.name.endswith("-journal") or "-mj" in path.name or (
                ".sifac-charts" in path.parts and path.parent != self.root / KEPT))]

    def put_back(self, saved):
        """Give the region the databases of an earlier time, as a restored backup does."""
        for path, data in saved.items():
            path.write_bytes(data)

    def databases(self):
        return {path: path.read_bytes() for path in self.folder.glob("*.db")}

    def difficulties(self, live=93001):
        return query(self.master, "SELECT live_difficulty_id,live_difficulty_type,live_3d_asset_master_id,unlock_pattern,"
                     "target_voltage,difficulty_const_master_id FROM m_live_difficulty WHERE live_id=? ORDER BY 1", (live,))


class OneSong(ChartCase):
    """0001 is installed in the region; ``self.song`` is the state every removal of its charts must give back."""

    def setUp(self):
        super().setUp()
        self.install("0001")
        self.song = self.tables(), tree(self.root)

    def unchanged(self):
        self.assertEqual((self.tables(), tree(self.root)), self.song)


class InstallTests(OneSong):
    def test_the_five_charts_have_rows_constants_and_files(self):
        advanced = query(self.master, "SELECT * FROM m_live_difficulty WHERE live_difficulty_id=93001301")
        result = self.put()
        self.assertEqual(result, {"changed": True, "dry_run": False, "regions": {self.region: {
            "installed": ["0001"], "unchanged": [], "skipped": ["0101"], "absent": []}}})
        self.assertEqual(self.difficulties(), [
            (93001101, 10, 9300101, 1, 1000, 93001101), (93001201, 20, 9300101, 1, 2000, 93001201),
            (93001301, 30, 9300101, 1, 1000, 93001301), (93001351, 35, 9300101, 1, 9500, 93001351),
            (93001371, 37, 9300101, 1, 9900, 93001371)])
        self.assertEqual(query(self.master, "SELECT * FROM m_live_difficulty WHERE live_difficulty_id=93001301"), advanced)
        self.assertEqual(query(self.master, "SELECT id,sp_gauge_length FROM m_live_difficulty_const WHERE id/1000=93001 "
                               "ORDER BY 1"), [(93001101, 4000), (93001201, 4800), (93001301, 4000), (93001351, 7200),
                                               (93001371, 8400)])
        self.assertEqual(query(self.master, "SELECT * FROM m_live_difficulty_mission WHERE live_difficulty_master_id/1000=93001 "
                               "ORDER BY 1,2"), [(93001101, 1, 1, 1), (93001101, 2, 6, 100), (93001351, 1, 1, 1)])
        self.assertEqual(query(self.master, "SELECT * FROM m_live_evaluation_drop WHERE live_difficulty_master_id/1000=93001 "
                               "ORDER BY 1"), [(93001101, 1), (93001371, 2)])
        for table, column in (("m_live_difficulty_gimmick", "live_difficulty_master_id"),
                              ("m_live_difficulty_note_gimmick", "live_difficulty_id"),
                              ("m_live_note_wave_gimmick_group", "live_difficulty_id")):
            self.assertEqual(query(self.master, f"SELECT 1 FROM {table} WHERE {column}/1000=93001"), [])
        for name, kind in SETS.items():
            ident = 93001001 + kind * 10
            self.assertEqual(json.loads(self.chart(ident).read_bytes()), self.packaged("0001", name))
            self.assertFalse(self.chart(ident).read_bytes().endswith(b"\n"))
        self.assertEqual(json.loads((self.root / KEPT / "93001301.json").read_bytes()), {"revision": 1})
        self.assertEqual([row[:4] + row[5:6] for row in self.marks()], [
            (93001101, 93001, 10, 21101, 5), (93001201, 93001, 20, 21201, 6), (93001301, 93001, 30, None, 7),
            (93001351, 93001, 35, 25351, 8), (93001371, 93001, 37, 25371, 9)])
        self.assertEqual([row[4] for row in self.marks()], [sha(self.chart(row[0]).read_bytes()) for row in self.marks()])
        self.assertEqual(self.work_files(), [])

    def test_the_song_is_still_a_complete_and_settled_sifac_song(self):
        self.put()
        rows, files = self.tables(), tree(self.root)
        with closing_db(self.master) as db:
            db.row_factory = sqlite3.Row
            self.assertEqual(manage.sync_difficulty_aliases(db, self.root), 0)
            self.assertEqual(manage.difficulty_alias_rows(db, self.root, 93001), {})
            self.assertEqual(charts.installed(db, 93001), {93001101: 10, 93001201: 20, 93001301: 30, 93001351: 35,
                                                           93001371: 37})
            self.assertEqual(charts.installed(db, 93101), {})
        with manage._read_master(self.root, self.region) as db:
            sifac.check(db, sifac.installed(db)[0])
        self.assertFalse(self.install("0001"))
        self.assertEqual((self.tables(), tree(self.root)), (rows, files))

    def test_a_second_install_changes_nothing(self):
        self.put()
        rows, files, bytes_ = self.tables(), tree(self.root), digests(self.folder)
        self.assertEqual(self.put(), {"changed": False, "dry_run": False, "regions": {self.region: {
            "installed": [], "unchanged": ["0001"], "skipped": ["0101"], "absent": []}}})
        self.assertEqual((self.tables(), tree(self.root), digests(self.folder)), (rows, files, bytes_))

    def test_a_dry_run_checks_everything_and_writes_nothing(self):
        bytes_ = digests(self.folder)
        result = self.put(dry_run=True)
        self.assertEqual((result["changed"], result["dry_run"]), (True, True))
        self.assertEqual(result["regions"][self.region]["installed"], ["0001"])
        self.unchanged()
        self.assertEqual((digests(self.folder), self.work_files()), (bytes_, []))
        with closing_db(self.master) as db:  # A refusal of the rows shows in the dry run too.
            db.execute("INSERT INTO m_live_difficulty VALUES (93001352,93001,9300101,35,1,1,1,93001301,0,NULL,NULL,1)")
        with self.assertRaisesRegex(ValueError, "chart of that difficulty from another tool"):
            self.put(dry_run=True)
        (self.root / ".sifac-charts").mkdir()
        (self.root / ".sifac-charts/journal.json").write_text('{"schema":1,"after":{},"files":[],"clean":[]}')
        with self.assertRaisesRegex(ValueError, "was cut off"):
            self.put(dry_run=True)

    def test_songs_are_matched_with_what_is_installed(self):
        self.install("0101")
        package = make_package(self.root.parent / "two", ["0001", "0220"])
        self.assertEqual(self.put(package)["regions"][self.region], {
            "installed": ["0001"], "unchanged": [], "skipped": ["0220"], "absent": ["0101"]})
        rows, files = self.tables(), tree(self.root)
        with self.assertRaisesRegex(ValueError, "does not have this song.\n0101"):
            self.put(package, ["0101"])
        self.assertEqual((self.tables(), tree(self.root)), (rows, files))
        self.assertEqual(self.put(codes=["0101"])["regions"][self.region], {
            "installed": ["0101"], "unchanged": [], "skipped": [], "absent": []})
        self.assertEqual([row[1] for row in self.difficulties(93101)], [10, 20, 30, 35, 37])
        self.assertEqual(self.take(["0001", "0220"])["regions"][self.region], {"removed": ["0001"], "lost": []})
        self.assertEqual(len(self.marks()), 5)
        self.assertEqual(self.take(["0001"]), {"changed": False, "regions": {self.region: {"removed": [], "lost": []}},
                                               "leftovers": []})
        self.take()
        self.assertEqual((self.marks(), self.remove()), (None, []))
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))

    def test_the_template_is_the_source_songs_row_then_the_groups_then_the_lowest(self):
        def pick(kind, live=93001):
            with manage._read_master(self.root, self.region, catalogs=False) as db:
                row = charts.template(db, live, kind)
                return row and row["live_difficulty_id"]

        self.assertEqual([pick(kind) for kind in (10, 20, 35, 37)], [21101, 21201, 25351, 25371])
        with closing_db(self.master) as db:
            db.execute("INSERT INTO m_live_difficulty VALUES (22371,22,2201,37,1,9000,20,22371,0,NULL,NULL,1)")
            db.execute("INSERT INTO m_live_difficulty_const VALUES (22371,8400,41)")
        self.assertEqual(pick(37), 22371)
        with closing_db(self.master) as db:  # The songs of the fixture are of group 1, like live 25 now.
            db.execute("UPDATE m_live SET member_group=1 WHERE live_id=25")
        self.assertEqual(pick(37), 25371)
        self.install("0101")
        self.put(codes=["0001"])
        with closing_db(self.master) as db:  # The chart of another SIFAC song is no template.
            db.execute("DELETE FROM m_live_difficulty WHERE live_difficulty_id=25351")
        self.assertIsNone(pick(35, 93101))
        rows, files = self.tables(), tree(self.root)
        with self.assertRaisesRegex(ValueError, "no open song of that difficulty"):
            self.put()
        self.assertEqual((self.tables(), tree(self.root)), (rows, files))

    def test_the_song_keeps_its_attribute_in_every_difficulty(self):
        with closing_db(self.master) as db:
            db.execute("ALTER TABLE m_live_difficulty ADD COLUMN default_attribute INTEGER NOT NULL DEFAULT 2")
            db.execute("UPDATE m_live_difficulty SET default_attribute=4 WHERE live_id=93001")
        rows = self.tables()
        self.put()
        self.assertEqual(query(self.master, "SELECT DISTINCT default_attribute FROM m_live_difficulty WHERE live_id=93001"),
                         [(4,)])
        self.take()
        self.assertEqual(self.tables(), rows)

    def test_a_chart_of_another_tool_is_not_replaced(self):
        for statement in ("INSERT INTO m_live_difficulty VALUES (93001352,93001,9300101,35,1,1,1,93001301,0,NULL,NULL,1)",
                          "INSERT INTO m_live_difficulty_const VALUES (93001101,1,1)",  # a Beginner chart of its own
                          "INSERT INTO m_live_difficulty_const VALUES (93001371,1,1)"):
            with closing_db(self.master) as db:
                db.execute(statement)
            rows, files = self.tables(), tree(self.root)
            with self.assertRaisesRegex(ValueError, "chart of that difficulty from another tool"):
                self.put()
            self.assertEqual((self.tables(), tree(self.root), self.work_files()), (rows, files, []))
            with closing_db(self.master) as db:
                db.execute("DELETE FROM m_live_difficulty WHERE live_difficulty_id=93001352")
                db.execute("DELETE FROM m_live_difficulty_const WHERE id IN (93001101,93001371)")
        self.unchanged()

    def test_the_songs_own_advanced_chart_must_be_the_catalogs(self):
        self.chart(93001301).write_bytes(b'{"mine":1}')
        rows, files = self.tables(), tree(self.root)
        with self.assertRaisesRegex(ValueError, "Advanced chart of this SIFAC song is missing or changed"):
            self.put()
        self.assertEqual((self.tables(), tree(self.root), self.work_files()), (rows, files, []))

    def test_other_charts_replace_the_first_ones(self):
        self.put()
        other = make_package(self.root.parent / "other", ["0001"], revision=1)
        self.assertEqual(self.put(other)["regions"][self.region]["installed"], ["0001"])
        for name, kind in SETS.items():
            self.assertEqual(json.loads(self.chart(93001001 + kind * 10).read_bytes()), self.packaged("0001", name, other))
        self.assertEqual(json.loads((self.root / KEPT / "93001301.json").read_bytes()), {"revision": 1})
        self.assertEqual((len(self.marks()), self.work_files()), (5, []))
        self.assertEqual(self.put(other)["changed"], False)
        self.take()
        self.unchanged()

    def test_a_chart_file_that_is_missing_or_changed_is_written_again(self):
        self.put()
        files = tree(self.root)
        self.chart(93001351).unlink()
        self.chart(93001301).write_bytes(b"{}")
        song = charts.status(self.root)["regions"][self.region]["0001"]
        self.assertEqual({kind: chart["file"] for kind, chart in song["charts"].items()},
                         {"10": "ok", "20": "ok", "30": "changed", "35": "missing", "37": "ok"})
        self.assertEqual(self.put()["regions"][self.region]["installed"], ["0001"])
        self.assertEqual((tree(self.root), self.work_files()), (files, []))
        self.take()
        self.unchanged()

    def test_charts_that_a_restored_database_left_are_taken_over(self):
        saved = {path: path.read_bytes() for path in self.folder.glob("*.db")}
        self.put()
        files = tree(self.root)
        for path, data in saved.items():
            path.write_bytes(data)
        self.assertFalse(self.install("0001"))  # The kept chart is the one the SIFAC installer knows.
        self.assertEqual(self.put()["regions"][self.region]["installed"], ["0001"])
        self.assertEqual(tree(self.root), files)
        self.take()
        self.unchanged()

    def test_the_catalog_chart_is_kept_when_the_list_is_older_than_the_files(self):
        self.put()
        files, saved = tree(self.root), self.databases()
        self.take()
        self.put_back(saved)  # The region lists the charts again; the files are the catalog's.
        song = charts.status(self.root)["regions"][self.region]["0001"]
        self.assertEqual((song["original"], song["charts"]["30"]["file"]), (False, "changed"))
        self.assertEqual(self.put()["regions"][self.region]["installed"], ["0001"])
        self.assertEqual((tree(self.root), self.work_files()), (files, []))
        self.assertEqual(json.loads((self.root / KEPT / "93001301.json").read_bytes()), {"revision": 1})
        self.assertEqual(self.take()["regions"][self.region], {"removed": ["0001"], "lost": []})
        self.unchanged()

    def test_a_listed_advanced_chart_that_is_not_the_catalogs_is_not_kept(self):
        self.put()
        saved = self.databases()
        self.take()
        self.put_back(saved)
        self.chart(93001301).write_bytes(b'{"mine":1}')
        self.assertEqual(self.put()["regions"][self.region]["installed"], ["0001"])
        self.assertFalse((self.root / KEPT / "93001301.json").exists())
        self.assertEqual(self.take()["regions"][self.region], {"removed": ["0001"], "lost": ["0001"]})

    def test_rows_that_were_left_under_a_new_chart_id_are_replaced(self):
        with closing_db(self.master) as db:  # as the copy of the Japanese rows of a chart installation leaves them
            db.execute("INSERT INTO m_live_difficulty_mission VALUES (93001351,1,9,9),(93001351,3,9,9),(93001101,2,9,9)")
            db.execute("INSERT INTO m_live_evaluation_drop VALUES (93001101,1),(93001101,3),(93001201,1)")
        left = self.tables()
        self.assertEqual(self.put(dry_run=True)["regions"][self.region]["installed"], ["0001"])
        self.assertEqual(self.tables(), left)
        self.assertEqual(self.put()["regions"][self.region]["installed"], ["0001"])
        self.assertEqual(query(self.master, "SELECT * FROM m_live_difficulty_mission WHERE live_difficulty_master_id/1000=93001 "
                               "ORDER BY 1,2"), [(93001101, 1, 1, 1), (93001101, 2, 6, 100), (93001351, 1, 1, 1)])
        self.assertEqual(query(self.master, "SELECT * FROM m_live_evaluation_drop WHERE live_difficulty_master_id/1000=93001 "
                               "ORDER BY 1"), [(93001101, 1), (93001371, 2)])
        self.take()
        self.unchanged()

    def test_rows_under_the_id_of_a_chart_of_another_tool_stay(self):
        with closing_db(self.master) as db:
            db.execute("INSERT INTO m_live_difficulty_const VALUES (93001351,1,1)")
            db.execute("INSERT INTO m_live_difficulty_mission VALUES (93001351,1,9,9)")
        rows = self.tables()
        with self.assertRaisesRegex(ValueError, "chart of that difficulty from another tool"):
            self.put()
        self.assertEqual(self.tables(), rows)


class ChosenDifficultyTests(OneSong):
    def test_only_beginner_intermediate_and_advanced_are_installed(self):
        """The package has five sets. Advanced+ and Challenge stay out of the game."""
        self.assertEqual(DEFAULT, ("00", "01", "02"))
        with patch.object(charts, "INSTALLED", DEFAULT):
            self.assertTrue(self.put()["changed"])
            self.assertEqual([row[1] for row in self.difficulties()], [10, 20, 30])
            self.assertEqual([row[0] for row in self.marks()], [93001101, 93001201, 93001301])
            for ident, name in ((93001101, "00"), (93001201, "01"), (93001301, "02")):
                self.assertEqual(json.loads(self.chart(ident).read_bytes()), self.packaged("0001", name))
            self.assertFalse(self.chart(93001351).exists() or self.chart(93001371).exists())
            self.assertFalse(self.put()["changed"])
            self.take()
        self.unchanged()

    def test_a_server_that_had_all_five_loses_the_two_with_the_next_change(self):
        self.put()
        self.assertEqual(len(self.difficulties()), 5)
        with patch.object(charts, "INSTALLED", DEFAULT):
            self.take()
            self.put()
            self.assertEqual([row[1] for row in self.difficulties()], [10, 20, 30])


class SongTests(OneSong):
    """What the SIFAC installer does while a song has converted charts."""

    def test_the_song_stays_while_it_has_converted_charts(self):
        self.put()
        rows, files = self.tables(), tree(self.root)
        for codes in (None, ["0001"]):
            with self.assertRaisesRegex(ValueError, "Remove the chart that was added to this SIFAC song first"):
                self.remove(codes)
            self.assertEqual((self.tables(), tree(self.root)), (rows, files))

    def test_beginner_and_intermediate_charts_alone_keep_the_song_too(self):
        self.put()
        with closing_db(self.master) as db:  # Their numbers are the ones of the aliases, which a removal deletes unseen.
            db.execute("DELETE FROM m_live_difficulty WHERE live_difficulty_id IN (93001351,93001371)")
            db.execute("DELETE FROM m_live_difficulty_const WHERE id IN (93001351,93001371)")
            db.execute(f"DELETE FROM {charts.CHARTS} WHERE kind NOT IN (10,20)")
        rows, files = self.tables(), tree(self.root)
        with self.assertRaisesRegex(ValueError, "Remove the chart that was added to this SIFAC song first"):
            self.remove()
        self.assertEqual((self.tables(), tree(self.root)), (rows, files))

    def test_another_song_is_added_without_making_this_one_again(self):
        self.put()
        converted = self.chart(93001301).read_bytes()
        (self.hosted / "song_0001.zip").unlink()  # It could not be made again: nothing is downloaded here.
        report = Report()
        self.assertTrue(self.install("0101", report=report))
        self.assertEqual({entry[1] for entry in report.seen}, {"0101", "st101"})
        self.assertEqual(self.chart(93001301).read_bytes(), converted)
        self.assertEqual(self.put()["regions"][self.region], {"installed": ["0101"], "unchanged": ["0001"], "skipped": [],
                                                              "absent": []})
        self.assertFalse(self.install("0001", "0101"))
        self.take()
        self.assertEqual(self.remove(), [])
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))

    def test_the_song_gets_its_own_chart_again_after_a_reset_of_the_server_data(self):
        assets, saved = self.root / "assets", self.root.parent / "before"
        self.remove()
        shutil.copytree(assets, saved)
        self.install("0001")
        self.put()
        shutil.rmtree(assets)  # The apps replace assets/ as a whole. The folder of the kept charts stays.
        shutil.copytree(saved, assets)
        self.assertTrue(self.install("0001"))
        self.assertEqual(self.chart(93001301).read_bytes(), (self.root / KEPT / "93001301.json").read_bytes())
        self.assertFalse(self.install("0001"))
        self.put()
        self.take()
        self.assertEqual((tree(self.root), self.work_files()), (self.song[1], []))
        self.assertEqual(self.remove(), [])

    def test_a_newer_catalog_chart_waits_under_the_converted_one(self):
        self.put()
        converted = self.chart(93001301).read_bytes()
        self.assertTrue(self.install("0001", kit=FakeKit(self.root.parent / "newer", revision=2)))
        self.assertEqual(self.chart(93001301).read_bytes(), converted)
        self.assertEqual(json.loads((self.root / KEPT / "93001301.json").read_bytes()), {"revision": 2})
        self.assertEqual([row[1] for row in self.difficulties()], [10, 20, 30, 35, 37])
        self.take()
        self.assertEqual(json.loads(self.chart(93001301).read_bytes()), {"revision": 2})
        self.assertEqual([row[4] for row in self.difficulties()], [2000, 2000, 2000])  # The aliases follow the new row.
        self.assertEqual(self.remove(), [])
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))

    def left_behind(self):
        """The charts are installed, and the databases are the ones of before: no region lists a chart."""
        saved = self.databases()
        self.put()
        self.put_back(saved)
        self.assertIsNone(self.marks())

    def test_a_song_whose_charts_a_restored_database_forgot_stays_until_they_are_tidied(self):
        rows = self.tables((sifac.RECORD,))
        self.left_behind()
        files = tree(self.root)
        for codes in (None, ["0001"]):
            with self.assertRaisesRegex(ValueError, "Remove the chart that was added to this SIFAC song first"):
                self.remove(codes)
            self.assertEqual((self.tables(), tree(self.root)), (self.song[0], files))
        listed = charts.status(self.root)
        self.assertEqual((listed["regions"][self.region], listed["leftovers"]), ({}, {"0001": [
            "assets/stages/93001101.json", "assets/stages/93001201.json", ".sifac-charts/assets/stages/93001301.json",
            "assets/stages/93001351.json", "assets/stages/93001371.json"]}))
        user = self.root / "userdata.db"
        with closing_db(user) as db:
            db.execute("INSERT INTO u_live_difficulty VALUES (1,93001351,7),(1,93001301,6)")
        self.assertEqual(self.take(["0101"]), {"changed": False, "regions": {self.region: {"removed": [], "lost": []}},
                                               "leftovers": []})
        self.assertEqual(self.take(), {"changed": True, "regions": {self.region: {"removed": [], "lost": []}},
                                       "leftovers": ["0001"]})
        self.unchanged()
        self.assertEqual((self.work_files(), charts.status(self.root)["leftovers"]), ([], {}))
        self.assertFalse((self.root / ".sifac-charts").exists())
        self.assertEqual(query(user, "SELECT live_difficulty_id FROM u_live_difficulty WHERE live_difficulty_id/1000=93001"),
                         [(93001301,)])
        self.assertEqual(self.take()["changed"], False)
        self.assertEqual(self.remove(), [])
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))
        self.assertTrue(self.install("0001"))
        self.assertEqual((self.tables((sifac.RECORD,)), tree(self.root)), (rows, self.song[1]))
        self.assertEqual(self.put()["regions"][self.region]["installed"], ["0001"])

    def test_the_song_is_installed_again_after_a_backup_from_before_it(self):
        databases, saved = self.root / "assets/db", self.root.parent / "before"
        self.remove()
        shutil.copytree(databases, saved)
        self.install("0001")
        rows = self.difficulties()
        self.put()
        shutil.rmtree(databases)
        shutil.copytree(saved, databases)
        self.assertTrue(self.install("0001"))
        self.assertEqual(self.difficulties(), rows)
        self.assertEqual(self.put()["regions"][self.region]["installed"], ["0001"])
        self.take()
        self.assertEqual((self.difficulties(), self.work_files()), (rows, []))
        self.assertEqual(self.remove(), [])

    def test_leftover_files_go_without_the_kept_chart_and_a_chart_of_another_tool_stays(self):
        self.left_behind()
        shutil.rmtree(self.root / ".sifac-charts")
        with closing_db(self.master) as db:  # A chart of its own under the Challenge number, and its file.
            db.execute("INSERT INTO m_live_difficulty VALUES (93001371,93001,9300101,37,1,1,1,93001371,0,NULL,NULL,1)")
            db.execute("INSERT INTO m_live_difficulty_const VALUES (93001371,1,1)")
        converted = self.chart(93001301).read_bytes()
        self.assertEqual(charts.status(self.root)["leftovers"], {"0001": [
            "assets/stages/93001101.json", "assets/stages/93001201.json", "assets/stages/93001351.json"]})
        self.assertEqual(self.take()["leftovers"], ["0001"])
        self.assertEqual([self.chart(ident).exists() for ident in (93001101, 93001201, 93001351, 93001371)],
                         [False, False, False, True])
        self.assertEqual((self.chart(93001301).read_bytes(), self.work_files()), (converted, []))
        self.assertEqual(self.take()["changed"], False)

    def test_the_files_of_a_listed_song_are_no_leftovers(self):
        self.put()
        with closing_db(self.master) as db:  # The list has only two of the charts, as after a change by hand.
            db.execute(f"DELETE FROM {charts.CHARTS} WHERE kind NOT IN (10,20)")
            db.execute("DELETE FROM m_live_difficulty WHERE live_difficulty_id IN (93001351,93001371)")
            db.execute("DELETE FROM m_live_difficulty_const WHERE id IN (93001351,93001371)")
            db.execute("DELETE FROM m_live_difficulty_mission WHERE live_difficulty_master_id IN (93001351,93001371)")
            db.execute("DELETE FROM m_live_evaluation_drop WHERE live_difficulty_master_id IN (93001351,93001371)")
        self.assertEqual(charts.status(self.root)["leftovers"], {})
        # Once its last charts go, the song is listed no more: the same removal tidies what the list did not have.
        self.assertEqual(self.take(), {"changed": True, "regions": {self.region: {"removed": ["0001"], "lost": []}},
                                       "leftovers": ["0001"]})
        self.unchanged()
        self.assertEqual(self.remove(), [])
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))

    def test_without_the_kept_chart_the_installer_brings_advanced_back(self):
        rows = self.tables((sifac.RECORD,))
        self.put()
        shutil.rmtree(self.root / ".sifac-charts")
        self.assertFalse(charts.status(self.root)["regions"][self.region]["0001"]["original"])
        self.assertEqual(self.take()["regions"][self.region], {"removed": ["0001"], "lost": ["0001"]})
        self.assertFalse(self.chart(93001301).exists())
        self.assertTrue(self.install("0001"))
        self.assertEqual((self.tables((sifac.RECORD,)), tree(self.root)), (rows, self.song[1]))


class RemovalTests(OneSong):
    def test_removal_gives_back_the_rows_and_files_and_then_the_song_goes(self):
        self.put()
        self.assertEqual(self.take(), {"changed": True, "regions": {self.region: {"removed": ["0001"], "lost": []}},
                                       "leftovers": []})
        self.unchanged()
        self.assertEqual(self.work_files(), [])
        self.assertFalse((self.root / ".sifac-charts").exists())
        self.assertEqual(self.take(), {"changed": False, "regions": {self.region: {"removed": [], "lost": []}},
                                       "leftovers": []})
        self.unchanged()
        self.assertEqual(self.remove(), [])
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))

    def test_removal_cleans_the_players_records_of_the_charts_only(self):
        self.put()
        user = self.root / "userdata.db"
        with closing_db(user) as db:
            db.executemany("INSERT INTO u_live_difficulty VALUES (?,?,?)",
                           [(1, 93001101, 5), (1, 93001301, 6), (1, 93001351, 7), (2, 93001371, 8)])
            db.execute("INSERT INTO u_last_play_live_difficulty_deck VALUES (1,93001351,9),(1,93001301,9)")
            db.execute("INSERT INTO u_live_mv_deck VALUES (1,93001,'101')")
            db.execute("INSERT INTO u_play_list VALUES (1,2,1,93001)")
            db.execute("UPDATE u_status SET last_live_difficulty_id=93001371,max_score_live_difficulty_master_id='93001351' "
                       "WHERE user_id=1")
            db.execute("UPDATE u_status SET last_live_difficulty_id=93001301,max_combo_live_difficulty_master_id='93001301' "
                       "WHERE user_id=2")
            db.execute("INSERT INTO u_start_live_request VALUES (1,93001371),(2,93001301)")
            db.execute("INSERT INTO u_live VALUES (1,93001,1,'{}'),(2,93001,1,'{}')")
        self.take()
        self.assertEqual(query(user, "SELECT * FROM u_live_difficulty ORDER BY 1,2"), [(1, 21301, 1000), (1, 93001301, 6)])
        self.assertEqual(query(user, "SELECT * FROM u_last_play_live_difficulty_deck"), [(1, 93001301, 9)])
        self.assertEqual(query(user, "SELECT live_master_id FROM u_live_mv_deck ORDER BY 1"), [(21,), (93001,)])
        self.assertEqual(query(user, "SELECT live_id FROM u_play_list ORDER BY 1"), [(21,), (93001,)])
        self.assertEqual(query(user, "SELECT * FROM u_status ORDER BY 1"), [
            (1, manage.DEFAULT_LAST_LIVE_DIFFICULTY, "null", "21101"), (2, 93001301, "null", "93001301")])
        self.assertEqual(query(user, "SELECT * FROM u_start_live_request"), [(2, 93001301)])
        self.assertEqual(query(user, "SELECT user_id FROM u_live"), [(2,)])
        self.unchanged()


class PackageTests(OneSong):
    def refused(self, reason, **options):
        for archive in (False, True):
            self.count = getattr(self, "count", 0) + 1
            package = make_package(self.root.parent / f"bad{self.count}", ["0001"], archive=archive, **options)
            with self.assertRaisesRegex(ValueError, "^" + reason):
                self.put(package)
            with self.assertRaisesRegex(ValueError, "^" + reason):
                charts.validate(package)
            self.unchanged()
            self.assertEqual(self.work_files(), [])

    def test_a_zip_file_gives_what_the_folder_gives(self):
        self.put()
        first = self.snapshot()
        self.take()
        package = make_package(self.root.parent / "charts.zip", ["0001", "0101"], archive=True)
        self.assertEqual(self.put(package)["regions"][self.region]["installed"], ["0001"])
        self.assertEqual(self.snapshot(), first)
        self.assertEqual(self.put()["changed"], False)

    def test_charts_with_appeal_chances_or_effects_are_refused(self):
        wave = {"id": 1, "wave_damage": 1, "mission_type": 1, "arg_1": 1, "arg_2": 0, "reward_voltage": 1}
        gimmick = {"uniq_id": 1, "id": 1, "note_gimmick_type": 1, "arg_1": 0, "arg_2": 0, "effect_m_id": 1, "icon_type": 1}
        effect = [2, [{"gimmick_master_id": 1, "condition_master_id_1": 1, "skill_master_id": 1, "uniq_id": 1}]]

        def with_wave(name, chart):
            chart["live_wave_settings"] = [wave]
            chart["live_notes"][1]["wave_id"] = 1

        def with_gimmick(name, chart):
            chart["note_gimmicks"] = [gimmick]
            chart["live_notes"][1]["gimmick_id"] = 1

        for change in (with_wave, with_gimmick, lambda name, chart: chart.update(live_wave_settings=[wave]),
                       lambda name, chart: chart.update(note_gimmicks=[gimmick]),
                       lambda name, chart: chart.update(stage_gimmick_dict=effect),
                       lambda name, chart: chart["live_notes"][1].update(wave_id=1),
                       lambda name, chart: chart["live_notes"][1].update(gimmick_id=1)):
            self.refused("A converted SIFAC chart is damaged or has notes that cannot be installed", change=change)

    def test_notes_that_are_no_taps_or_whole_holds_are_refused(self):
        def no_end(name, chart):
            number(chart["live_notes"][:-1])
            del chart["live_notes"][-1]

        def end_first(name, chart):
            chart["live_notes"][0]["note_type"], chart["live_notes"][-1]["note_type"] = 3, 2

        for change in (no_end, end_first,
                       lambda name, chart: chart["live_notes"][-1].update(note_position=1),  # the end on the other side
                       lambda name, chart: chart["live_notes"][1].update(note_type=4),  # the mark of an appeal chance
                       lambda name, chart: chart["live_notes"][1].update(note_type=6),
                       lambda name, chart: chart["live_notes"][1].update(note_position=3),
                       lambda name, chart: chart["live_notes"][1].update(call_time=1),
                       lambda name, chart: chart["live_notes"][1].update(id=7),
                       lambda name, chart: chart.update(live_notes=[]),
                       lambda name, chart: chart.update(original=1)):
            self.refused("A converted SIFAC chart is damaged or has notes that cannot be installed", change=change)

    def test_a_chart_must_be_the_one_the_manifest_names(self):
        def other_bytes(manifest, members):
            members["0001/03.json"] = members["0001/04.json"]

        def other_count(manifest, members):
            manifest["songs"]["0001"]["charts"]["01"]["taps"] += 1

        for tamper in (other_bytes, other_count):
            self.refused("A converted SIFAC chart is damaged or has notes that cannot be installed", tamper=tamper)

    def test_a_manifest_that_is_not_the_converters_is_refused(self):
        def entry(**values):
            return lambda manifest, members: manifest["songs"]["0001"]["charts"]["00"].update(values)

        for tamper in (entry(type=30), entry(file="../0001/00.json"), entry(file="0001/01.json"), entry(file="/0001/00.json"),
                       entry(sha256="0"), entry(sha256=None), entry(notes="5"),
                       lambda manifest, members: manifest.update(format="something-else"),
                       lambda manifest, members: manifest.update(schema=2),
                       lambda manifest, members: manifest.update(songs=[]),
                       lambda manifest, members: manifest["songs"]["0001"]["charts"].pop("04"),
                       lambda manifest, members: manifest["songs"]["0001"]["charts"].update({"10": {}}),
                       lambda manifest, members: manifest["songs"].update({"../0001": manifest["songs"]["0001"]}),
                       lambda manifest, members: members.update({"charts.json": b"[]"}),
                       lambda manifest, members: members.update({"charts.json": b"not json"}),
                       lambda manifest, members: members.pop("0001/02.json")):
            self.refused("This is not a package of converted SIFAC charts", tamper=tamper)

    def test_the_side_table_must_be_the_one_of_the_arcade_panel(self):
        def sides(**values):
            return lambda manifest, members: manifest["note_side"].update(values)

        mirrored = {str(number): 1 if number < 60 else 2 for number in range(55, 64)}
        for tamper in (lambda manifest, members: manifest.update(note_side=mirrored),
                       lambda manifest, members: manifest.pop("note_side"),
                       lambda manifest, members: manifest.update(note_side=list(mirrored)),
                       lambda manifest, members: manifest["note_side"].pop("59"),
                       sides(**{"59": 1}), sides(**{"64": 1}), sides(**{"60": True}), sides(**{"55": 2.0})):
            self.refused("This is not a package of converted SIFAC charts", tamper=tamper)
        self.assertEqual(json.loads((self.package / "charts.json").read_bytes())["note_side"], {
            "55": 2, "56": 2, "57": 2, "58": 2, "59": 2, "60": 1, "61": 1, "62": 1, "63": 1})

    def test_json_that_is_nested_too_deeply_is_refused(self):
        deep = b"[" * 100000 + b"]" * 100000
        with self.assertRaises(RecursionError):
            json.loads(deep)

        def chart(manifest, members):
            members["0001/02.json"] = deep
            manifest["songs"]["0001"]["charts"]["02"]["sha256"] = sha(deep)

        self.refused("This is not a package of converted SIFAC charts",
                     tamper=lambda manifest, members: members.update({"charts.json": deep}))
        self.refused("A converted SIFAC chart is damaged or has notes that cannot be installed", tamper=chart)

    def test_members_are_read_within_limits(self):
        with patch.object(studio, "_MAX_CHART_BYTES", 600):
            self.refused("This is not a package of converted SIFAC charts")
        with patch.object(charts, "MAX_MANIFEST", 600):
            self.refused("This is not a package of converted SIFAC charts")
        with patch.object(charts, "MAX_MEMBERS", 5):
            with self.assertRaisesRegex(ValueError, "^This is not a package"):
                self.put(make_package(self.root.parent / "many.zip", ["0001"], archive=True))
        with patch.object(charts, "MAX_PACKAGE", 100):
            with self.assertRaisesRegex(ValueError, "^This is not a package"):
                self.put(make_package(self.root.parent / "large.zip", ["0001"], archive=True))
        self.unchanged()

    def test_only_the_named_members_are_read_and_nothing_is_unpacked(self):
        outside = self.root.parent / "outside.json"
        package = make_package(self.root.parent / "extra.zip", ["0001"], archive=True, tamper=lambda manifest, members: members.update(
            {"../outside.json": b"x", "/tmp/outside.json": b"x", "0001/05.json": b"x", "notes.txt": b"x"}))
        before = sorted(path.name for path in self.root.parent.iterdir())
        self.assertEqual(self.put(package)["regions"][self.region]["installed"], ["0001"])
        self.assertEqual((sorted(path.name for path in self.root.parent.iterdir()), outside.exists()), (before, False))
        self.take()
        self.unchanged()

    def test_what_is_no_package_is_refused(self):
        folder = self.root.parent / "none"
        folder.mkdir()
        (self.root.parent / "none.zip").write_bytes(b"not a ZIP file")
        twice = self.root.parent / "twice.zip"
        with zipfile.ZipFile(twice, "w") as pack, self.assertWarns(UserWarning):
            pack.writestr("charts.json", b"{}")
            pack.writestr("charts.json", b"{}")
        for path, reason in ((folder, "Choose the folder or the ZIP file"), (self.root.parent / "nothing", "Choose the folder"),
                             (self.root.parent / "none.zip", "This is not a package"), (twice, "This is not a package")):
            with self.assertRaisesRegex(ValueError, "^" + reason):
                self.put(path)
        self.unchanged()

    @unittest.skipUnless(hasattr(os, "symlink"), "needs links")
    def test_a_link_in_the_folder_is_not_followed(self):
        package = make_package(self.root.parent / "linked", ["0001"])
        chart = package / "0001/02.json"
        data = chart.read_bytes()
        chart.unlink()
        (self.root.parent / "elsewhere.json").write_bytes(data)
        try:
            chart.symlink_to(self.root.parent / "elsewhere.json")
        except OSError:
            self.skipTest("no links here")
        with self.assertRaisesRegex(ValueError, "^This is not a package"):
            self.put(package)
        self.unchanged()

    @unittest.skipUnless(hasattr(os, "symlink"), "needs links")
    def test_the_package_folder_itself_may_be_a_link(self):
        link, inner = self.root.parent / "link", make_package(self.root.parent / "inner", ["0001"])
        try:
            link.symlink_to(self.package, target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        self.assertEqual(sorted(charts.validate(link)), ["0001", "0101"])
        self.assertEqual(self.put(link)["regions"][self.region]["installed"], ["0001"])
        self.assertEqual(json.loads(self.chart(93001351).read_bytes()), self.packaged("0001", "03"))
        self.take()
        self.unchanged()
        # A folder of a song that is a link is still not followed, whichever way the package is named.
        (inner / "0001").rename(self.root.parent / "moved")
        (inner / "0001").symlink_to(self.root.parent / "moved", target_is_directory=True)
        (self.root.parent / "second").symlink_to(inner, target_is_directory=True)
        for path in (inner, self.root.parent / "second"):
            with self.assertRaisesRegex(ValueError, "^This is not a package"):
                self.put(path)
        self.unchanged()

    @unittest.skipUnless(hasattr(os, "symlink"), "needs links")
    def test_a_linked_work_folder_is_not_used(self):
        elsewhere = self.root.parent / "elsewhere"
        elsewhere.mkdir()
        try:
            (self.root / ".sifac-charts").symlink_to(elsewhere, target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        for work in (self.put, self.take, lambda: self.put(dry_run=True)):
            with self.assertRaisesRegex(ValueError, "^The folder of the kept SIFAC charts is not safe to use"):
                work()
        self.assertEqual((list(elsewhere.iterdir()), self.tables()), ([], self.song[0]))

    def test_every_refusal_begins_with_a_sentence_of_the_list(self):
        self.assertEqual(len(set(charts.MESSAGES)), len(charts.MESSAGES))
        self.assertTrue(all(isinstance(text, str) and text and "\n" not in text for text in charts.MESSAGES))
        for work in (lambda: self.put(self.root.parent / "nothing"), lambda: self.put(codes=["0220"]),
                     lambda: charts.install(self.root, self.package, None, ["kr"])):
            with self.assertRaises(ValueError) as caught:
                work()
            self.assertIn(str(caught.exception).splitlines()[0], charts.MESSAGES + studio.MESSAGES)


class CutOffTests(OneSong):
    """A change stops at every step, by an error or with the process. It ends as it was before or as it should be."""

    def stops(self, work, undo):
        """``work(step)`` fails at each step in turn; ``undo`` takes a finished change back."""
        before = self.snapshot()
        work(lambda name: None)
        done, names = self.snapshot(), []
        undo()
        self.assertEqual(self.snapshot(), before)
        for count in range(1, 100):
            seen = []

            def step(name):
                seen.append(name)
                if len(seen) == count:
                    raise RuntimeError(name)
            try:
                work(step)
            except RuntimeError as error:
                names.append(str(error))
                self.assertEqual(self.snapshot(), done if names[-1] == "committed" else before, f"step {count} {names[-1]}")
                self.assertEqual(self.work_files(), [])
                if names[-1] == "committed":
                    undo()
                continue
            break
        self.assertEqual(self.snapshot(), done)
        return names

    def test_an_error_while_installing_takes_everything_back(self):
        names = self.stops(lambda step: self.put(step=step), self.take)
        self.assertEqual(names, ["staged"] * 5 + ["begin", "rows", "journal", "file", "file", "saved", "file", "file", "file",
                                                 "commit", "committed"])

    def test_an_error_while_removing_takes_everything_back(self):
        self.put()
        names = self.stops(lambda step: self.take(step=step), self.put)
        self.assertEqual(names, ["begin", "rows", "journal", "saved", "saved", "saved", "file", "saved", "saved", "commit", "committed"])

    def test_an_error_while_replacing_charts_takes_everything_back(self):
        self.put()
        other = make_package(self.root.parent / "other", ["0001"], revision=1)
        names = self.stops(lambda step: self.put(other, step=step), self.put)
        self.assertEqual(names.count("saved"), 5)

    def crash(self, count, work):
        """Run ``work(step)`` in a process that ends at the given step. Returns whether it got that far."""
        child = os.fork()
        if child == 0:
            seen = []

            def step(name):
                seen.append(name)
                if len(seen) == count:
                    os._exit(9)
            try:
                work(step)
                os._exit(0)
            except BaseException:
                os._exit(1)
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
        self.assertIn(code, (0, 9))
        return code == 9

    def every_step(self, work, again):
        """The process ends at each step in turn. ``again`` is the same change, asked for once more."""
        saved = self.root.parent / "saved"
        shutil.copytree(self.root, saved)
        before = self.snapshot()
        work(lambda name: None)
        done, results, count = self.snapshot(), [], 1
        while True:
            shutil.rmtree(self.root)
            shutil.copytree(saved, self.root)
            if not self.crash(count, work):
                break
            self.assertTrue(charts.pending(self.root) or count < 9)
            with guard(self.root):
                results.append(charts.recover(self.root))
                self.assertIsNone(charts.recover(self.root))
            self.assertEqual(self.snapshot(), done if results[-1] == "finished" else before, f"step {count}")
            self.assertEqual(self.work_files(), [])
            again()
            self.assertEqual(self.snapshot(), done, f"step {count}")
            count += 1
        shutil.rmtree(saved)
        self.assertGreater(count, 8)
        self.assertLessEqual({"undone", "finished"}, set(results))

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_an_installation_that_was_cut_off_is_taken_back_or_finished(self):
        self.every_step(lambda step: self.put(step=step), self.put)

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_a_removal_that_was_cut_off_is_taken_back_or_finished(self):
        self.put()
        self.every_step(lambda step: self.take(step=step), self.take)

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_the_sifac_installer_works_between_the_cut_and_the_repair(self):
        self.assertTrue(self.crash(12, lambda step: self.put(step=step)))  # The Advanced chart is put aside, no row is there.
        self.assertTrue((self.root / KEPT / "93001301.json").is_file() and charts.pending(self.root))
        with guard(self.root):  # as every SIFAC tool does first
            sifac.recover(self.root)
        self.assertTrue(charts.pending(self.root))
        self.assertFalse(self.install("0001"))
        self.assertTrue(self.install("0101"))
        with guard(self.root):
            self.assertEqual(charts.recover(self.root), "undone")
        self.assertEqual(self.work_files(), [])
        self.assertEqual(self.remove(["0101", "st101"]), ["0001", "st001"])
        self.assertEqual(tree(self.root), self.song[1])


    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_the_song_stays_between_the_cut_and_the_repair(self):
        rows = self.tables((sifac.RECORD,))
        self.assertTrue(self.crash(12, lambda step: self.put(step=step)))
        self.assertTrue((self.root / KEPT / "93001301.json").is_file() and charts.pending(self.root))
        for codes in (None, ["0001"]):  # The removal would delete the kept chart and leave the converted files.
            with self.assertRaisesRegex(ValueError, "Remove the chart that was added to this SIFAC song first"):
                self.remove(codes)
            self.assertTrue((self.root / KEPT / "93001301.json").is_file() and charts.pending(self.root))
        self.assertEqual(self.take(), {"changed": False, "regions": {self.region: {"removed": [], "lost": []}},
                                       "leftovers": []})  # It takes the cut change back first.
        self.unchanged()
        self.assertEqual(self.work_files(), [])
        self.assertEqual(self.remove(), [])
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))
        self.assertTrue(self.install("0001"))
        self.assertEqual((self.tables((sifac.RECORD,)), tree(self.root)), (rows, self.song[1]))

    def left_behind(self):
        """The databases are the ones of before the charts, as a restored backup: only the files tell of them."""
        saved = self.databases()
        self.put()
        self.put_back(saved)

    def test_an_error_while_tidying_leftover_files_takes_everything_back(self):
        self.left_behind()
        names = self.stops(lambda step: self.take(step=step), self.left_behind)
        self.assertEqual(names, ["begin", "rows", "journal", "saved", "saved", "saved", "file", "saved", "saved", "commit",
                                 "committed"])
        self.unchanged()

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_a_tidying_of_leftover_files_that_was_cut_off_is_taken_back_or_finished(self):
        self.left_behind()
        self.every_step(lambda step: self.take(step=step), self.take)
        self.unchanged()


class CommandTests(OneSong):
    def run_tool(self, *words, stopped=lambda: None, root=None):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(mv_song_remove, "_require_server_stopped", stopped), redirect_stdout(out), redirect_stderr(err):
            code = charts.main([words[0], "--root", str(root or self.root), *words[1:]])
        return code, out.getvalue(), err.getvalue()

    def test_install_status_and_remove(self):
        def running():
            raise ValueError("Stop the game server first.")

        package = ("--charts", str(self.package), "--region", self.region)
        self.assertEqual(self.run_tool("install", *package, stopped=running), (1, "", "Stop the game server first.\n"))
        code, out, err = self.run_tool("install", *package, "--dry-run", stopped=running)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"{self.region} 0001: would be installed\n", out)
        self.unchanged()
        code, out, err = self.run_tool("install", *package)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"{self.region} 0001: installed\n{self.region} 0101: skipped, the SIFAC song is not installed\n"
                              "Start the server, then connect the game.\n")
        self.assertEqual(self.run_tool("install", *package)[1], f"{self.region} 0001: unchanged\n"
                         f"{self.region} 0101: skipped, the SIFAC song is not installed\nNothing to change.\n")
        code, out, err = self.run_tool("status", "--json")
        listed = json.loads(out)
        self.assertEqual((code, listed["unfinished"], sorted(listed["regions"])), (0, False, ["gl", "jp"]))
        self.assertEqual(sorted(listed["regions"][self.region]["0001"]["charts"]), ["10", "20", "30", "35", "37"])
        self.assertEqual(listed["regions"]["jp" if self.region == "gl" else "gl"], {})
        self.assertEqual(self.run_tool("status")[1], f"{self.region} 0001: 10 ok, 20 ok, 30 ok, 35 ok, 37 ok\n")
        self.assertEqual(self.run_tool("remove", "--song", "0101")[1], "Nothing to change.\n")
        self.assertEqual(self.run_tool("remove", stopped=running)[0], 1)
        self.assertEqual(self.run_tool("remove", "--song", "0001"), (
            0, f"{self.region} 0001: removed\nStart the server, then connect the game.\n", ""))
        self.unchanged()

    def test_a_refusal_is_one_sentence_and_the_exit_code(self):
        code, out, err = self.run_tool("install", "--charts", str(self.root.parent / "nothing"))
        self.assertEqual((code, out, err), (1, "", charts.NO_PACKAGE + "\n"))
        code, out, err = self.run_tool("install", "--charts", str(self.package), "--song", "0220", "0001", "--song", "0230")
        self.assertEqual((code, out, err), (1, "", charts.NO_SONG + "\n0220, 0230\n"))
        self.unchanged()

    def test_what_stops_the_tool_is_one_sentence_and_the_exit_code(self):
        nowhere = self.root.parent / "nowhere"
        for words in (("install", "--charts", str(self.package)), ("remove",)):
            self.assertEqual(self.run_tool(*words, root=nowhere), (1, "", f"{LockError()}\n"))
        self.assertFalse(nowhere.exists())
        held, free = threading.Event(), threading.Event()

        def hold():  # other work on the databases, as of another tool
            with guard(self.root):
                held.set()
                free.wait(60)

        other = threading.Thread(target=hold)
        other.start()
        try:
            self.assertTrue(held.wait(60))
            for words in (("install", "--charts", str(self.package)), ("remove",)):
                self.assertEqual(self.run_tool(*words), (1, "", f"{BusyError()}\n"))
        finally:
            free.set()
            other.join()
        self.unchanged()
        self.master.write_bytes(b"This is no database. " * 64)
        code, out, err = self.run_tool("status")
        self.assertEqual((code, out, err.count("\n")), (1, "", 1))
        self.assertIn("not a database", err)

    def test_leftover_files_are_named_and_tidied(self):
        saved = self.databases()
        self.run_tool("install", "--charts", str(self.package), "--region", self.region)
        self.put_back(saved)
        code, out, err = self.run_tool("status")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[0], "0001: " + charts.LEFT)
        self.assertEqual(len(out.splitlines()), 6)
        self.assertEqual(self.run_tool("remove"), (
            0, "0001: leftover files of converted charts tidied\nStart the server, then connect the game.\n", ""))
        self.unchanged()
        self.assertEqual(self.run_tool("status"), (0, "", ""))

    def test_all_regions_are_the_default(self):
        code, out, err = self.run_tool("install", "--charts", str(self.package), "--song", "0001")
        other = "jp" if self.region == "gl" else "gl"
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(sorted(out.splitlines()), sorted([
            f"{self.region} 0001: installed", f"{other} 0001: skipped, the SIFAC song is not installed",
            "Start the server, then connect the game."]))
        self.assertEqual(self.run_tool("remove")[0], 0)
        self.unchanged()


class UpgradeTests(ChartCase):
    other_stays = False
    upgrade = songs.UpgradeTests.upgrade

    def chart_files(self):
        return {name: data for name, data in tree(self.root).items() if name.startswith(("assets/stages/93", ".sifac-charts/"))}

    def test_charts_stay_when_the_app_brings_new_game_data(self):
        game = self.root.parent / "game"
        self.root.rename(game)
        if self.region == "gl":  # a server with the Global databases only
            shutil.rmtree(game / "assets/db/jp")
        with closing_db(game / "serverdata.db") as db:
            db.execute("CREATE TABLE s_setting (id INTEGER PRIMARY KEY)")
        self.root.mkdir()
        self.upgrade(lambda name, db: None, "", "1")
        self.install("0001")
        self.assertEqual(charts.install(self.root, self.package)["regions"][self.region], {
            "installed": ["0001"], "unchanged": [], "skipped": ["0101"], "absent": []})
        marks, rows = self.marks(), self.difficulties()
        files = self.chart_files()
        self.assertEqual(len(files), 6)

        def news(name, db):
            if name == "masterdata.db":
                db.execute("INSERT INTO m_live_stage VALUES (77,'stage/new','new')")
        stock = self.upgrade(news, "1", "2")
        self.assertEqual((self.marks(), self.difficulties()), (marks, rows))
        self.assertEqual(self.chart_files(), files)
        self.assertEqual(charts.install(self.root, self.package)["changed"], False)
        self.assertFalse(self.install("0001"))
        self.assertEqual(charts.remove(self.root)["regions"][self.region], {"removed": ["0001"], "lost": []})
        self.assertEqual(self.remove(), [])
        self.assertEqual(self.tables(), self.tables(root=stock))


class JapaneseUpgradeTests(UpgradeTests):
    region = "jp"


class JapaneseInstallTests(InstallTests):
    region = "jp"


class JapaneseSongTests(SongTests):
    region = "jp"


class JapaneseRemovalTests(RemovalTests):
    region = "jp"


class JapaneseCutOffTests(CutOffTests):
    region = "jp"


class JapaneseCommandTests(CommandTests):
    region = "jp"


class BothRegionsTests(ChartCase):
    """The regions have their own rows and one set of chart files and players' records."""
    other_stays = False

    def setUp(self):
        super().setUp()
        for region in ("gl", "jp"):
            self.use(region)
            self.install("0001")
        self.song = self.snapshot()

    def use(self, region):
        self.region, self.folder, self.languages = region, self.root / "assets/db" / region, manage.REGIONS[region]
        self.master = self.folder / "masterdata.db"

    def rows(self, region):
        return {path.name: dump(path, (charts.CHARTS,)) for path in region_paths(self.root, region)}, self.marks(region)

    def snapshot(self):
        return self.rows("gl"), self.rows("jp"), tree(self.root)

    def test_one_change_gives_both_regions_their_rows_and_one_set_of_files(self):
        result = charts.install(self.root, self.package)
        self.assertEqual(result["regions"], {region: {"installed": ["0001"], "unchanged": [], "skipped": ["0101"], "absent": []}
                                             for region in ("gl", "jp")})
        self.assertEqual(self.marks("gl"), self.marks("jp"))
        self.assertEqual(len(self.marks("gl")), 5)
        tokens = {region: query(self.root / "assets/db" / region / "masterdata.db",
                                f"SELECT DISTINCT token FROM {charts.CHARTS}") for region in ("gl", "jp")}
        self.assertEqual((tokens["gl"], len(tokens["gl"])), (tokens["jp"], 1))
        for region in ("gl", "jp"):
            self.use(region)
            self.assertEqual([row[:2] for row in self.difficulties()],
                             [(93001101, 10), (93001201, 20), (93001301, 30), (93001351, 35), (93001371, 37)])
            self.assertFalse(self.install("0001"))
        self.assertEqual(charts.install(self.root, self.package)["changed"], False)
        self.assertEqual(charts.remove(self.root)["regions"], {region: {"removed": ["0001"], "lost": []} for region in ("gl", "jp")})
        self.assertEqual((self.snapshot(), self.work_files()), (self.song, []))
        for region in ("gl", "jp"):
            self.use(region)
            self.assertEqual(self.remove(), [])
        self.assertEqual(tree(self.root), self.stock_files)

    def test_the_files_and_the_players_records_stay_while_one_region_has_the_charts(self):
        charts.install(self.root, self.package, None, ["gl"])
        files, gl = tree(self.root), digests(self.root / "assets/db/gl")
        self.assertEqual((self.rows("jp"), self.put(regions=["jp"])["changed"]), (self.song[1], True))
        self.assertEqual((tree(self.root), digests(self.root / "assets/db/gl")), (files, gl))
        self.assertEqual(self.marks("gl"), self.marks("jp"))
        with closing_db(self.root / "userdata.db") as db:
            db.execute("INSERT INTO u_live_difficulty VALUES (1,93001351,7)")
            db.execute("INSERT INTO u_start_live_request VALUES (1,93001371)")
        jp = digests(self.root / "assets/db/jp")
        self.assertEqual(self.take(regions=["gl"])["regions"], {"gl": {"removed": ["0001"], "lost": []}})
        self.assertEqual((self.rows("gl"), tree(self.root), digests(self.root / "assets/db/jp")), (self.song[0], files, jp))
        self.assertEqual(len(query(self.root / "userdata.db", "SELECT 1 FROM u_live_difficulty WHERE live_difficulty_id=93001351 "
                                   "UNION ALL SELECT 1 FROM u_start_live_request")), 2)
        self.use("gl")
        with self.assertRaisesRegex(ValueError, "Remove the chart"):  # only where the charts are
            sifac.remove(self.root, region="jp")
        self.assertEqual(self.put(regions=["gl"])["regions"]["gl"]["installed"], ["0001"])  # and back beside the files
        self.assertEqual((tree(self.root), self.marks("gl")), (files, self.marks("jp")))
        self.take(regions=["gl"])
        self.take(regions=["jp"])
        self.assertEqual(self.snapshot(), self.song)
        self.assertEqual(query(self.root / "userdata.db", "SELECT 1 FROM u_live_difficulty WHERE live_difficulty_id=93001351 "
                               "UNION ALL SELECT 1 FROM u_start_live_request"), [])

    def test_other_charts_go_to_both_regions_or_to_none(self):
        charts.install(self.root, self.package)
        state = self.snapshot()
        other = make_package(self.root.parent / "other", ["0001"], revision=1)
        for region in ("gl", "jp"):
            with self.assertRaisesRegex(ValueError, "The other region has other converted charts"):
                self.put(other, regions=[region])
            self.assertEqual((self.snapshot(), self.work_files()), (state, []))
        self.assertEqual(charts.install(self.root, other)["regions"]["jp"]["installed"], ["0001"])
        self.assertEqual(json.loads(self.chart(93001351).read_bytes()), self.packaged("0001", "03", other))
        self.assertEqual(self.marks("gl"), self.marks("jp"))
        charts.remove(self.root)
        self.assertEqual(self.snapshot(), self.song)

    def test_an_error_leaves_both_regions_as_they_were(self):
        for work, undo in ((lambda step: charts.install(self.root, self.package, step=step), lambda: charts.remove(self.root)),
                           (lambda step: charts.remove(self.root, step=step), lambda: charts.install(self.root, self.package))):
            before = self.snapshot()
            for count in range(1, 100):
                seen = []

                def step(name):
                    seen.append(name)
                    if len(seen) == count:
                        raise RuntimeError(name)
                try:
                    work(step)
                except RuntimeError as error:
                    if str(error) == "committed":
                        undo()
                    self.assertEqual((self.snapshot(), self.work_files()), (before, []), f"step {count} {error}")
                    continue
                break
            self.assertGreater(count, 8)

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_a_cut_never_leaves_one_region_ahead_of_the_other(self):
        saved = self.root.parent / "saved"
        shutil.copytree(self.root, saved)
        charts.install(self.root, self.package)
        done, results = self.snapshot(), []
        for count in range(1, 100):
            shutil.rmtree(self.root)
            shutil.copytree(saved, self.root)
            child = os.fork()
            if child == 0:
                seen = []

                def step(name):
                    seen.append(name)
                    if len(seen) == count:
                        os._exit(9)
                try:
                    charts.install(self.root, self.package, step=step)
                    os._exit(0)
                except BaseException:
                    os._exit(1)
            code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
            self.assertIn(code, (0, 9))
            if code == 0:
                break
            with guard(self.root):
                results.append(charts.recover(self.root))
            self.assertEqual(self.snapshot(), done if results[-1] == "finished" else self.song, f"step {count}")
            self.assertEqual(self.work_files(), [])
        self.assertLessEqual({"undone", "finished"}, set(results))

    def test_a_region_adds_the_song_while_the_other_has_its_charts(self):
        """The chart files belong to the other region: here the song gets its chartless rows, and then the charts."""
        self.use("jp")
        alias = self.difficulties()[0]
        self.remove()
        charts.install(self.root, self.package)
        gl, files = self.rows("gl"), tree(self.root / "assets/stages")
        self.assertTrue(self.install("0001"))
        self.assertEqual([row[:2] for row in self.difficulties()], [(93001101, 10), (93001201, 20), (93001301, 30)])
        self.assertEqual((self.rows("gl"), tree(self.root / "assets/stages")), (gl, files))
        self.assertFalse(self.install("0001"))
        self.assertEqual(self.remove(), [])
        self.assertEqual((self.rows("gl"), tree(self.root / "assets/stages")), (gl, files))
        self.assertTrue(self.install("0001"))
        self.assertEqual(charts.install(self.root, self.package)["regions"]["jp"]["installed"], ["0001"])
        self.assertEqual(self.marks("gl"), self.marks("jp"))
        charts.remove(self.root)
        self.assertEqual((self.rows("gl"), self.difficulties()[0], tree(self.root)), (self.song[0], alias, self.song[2]))


if __name__ == "__main__":
    unittest.main()
