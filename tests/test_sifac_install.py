"""SIFAC songs and stages for Android and iOS clients: files, rows, stage slots, removal and interrupted work.

Everything but the last classes runs on synthetic data, for the Global and for the Japanese databases. The last ones
run with SIFAC_TEST_DATABASES (the folder assets/db/gl of a server that was started once, with jp beside it), SIFAC_TEST_KIT (sifac-kit.zip of ci/build_sifac_kit.py) and SIFAC_TEST_UNITS (a folder with the
hosted files of 0220, st003 and st011).
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import archive_profile_download as archive
from database_maintenance import guard
import mv_studio_manage as manage
import payload_db_upgrade
import sifac_catalog as catalog
import sifac_install as sifac
import sifac_region
import sifac_units as units
from tests.sifac_fixture import JAPANESE_PACKS, STOCK, FakeConverter, FakeKit, make_root, pack_name
from tests.test_archive_profile_download import Response
from tests.test_mv_studio_manage import closing_db, dump, query, region_paths

SLOTS = {1: "st001", 2: "st001", 3: "st001"}


class Report:
    """The part of adminui's progress the downloads talk to."""

    def __init__(self):
        self.workers, self.seen = 1, []

    def begin(self, units, workers):
        self.workers = workers

    def limit(self):
        return self.workers

    def __getattr__(self, name):
        return lambda unit, *values: self.seen.append((name, unit["code"], *values))


def tree(root):
    """Every file but the databases: what an installation may leave behind."""
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(Path(root).rglob("*"))
            if path.is_file() and not path.name.endswith((".db", ".db-journal", ".lock"))}


def digests(folder):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(Path(folder).glob("*.db"))}


class Case(unittest.TestCase):
    region, other_stays = "gl", True

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        pinned = patch.dict(sifac_region.JAPANESE_PACKS, JAPANESE_PACKS)
        pinned.start()
        self.addCleanup(pinned.stop)
        self.root = make_root(Path(temporary.name).resolve() / "server")
        self.hosted = self.root.parent / "hosted"
        self.kit = FakeKit(self.hosted)
        self.converter = FakeConverter()
        self.stock, self.stock_files = self.tables(), tree(self.root)
        self.folder = self.root / "assets/db" / self.region
        self.languages = manage.REGIONS[self.region]
        # Nothing here may touch a byte of the other region's databases.
        self.other = self.root / "assets/db" / ("jp" if self.region == "gl" else "gl")
        if self.other_stays:
            self.before = digests(self.other)
            self.addCleanup(lambda: self.assertEqual(digests(self.other), self.before))

    def tables(self, skip=(), root=None):
        return {path.name: dump(path, skip) for path in region_paths(root or self.root, self.region)}

    def state(self):
        return sifac.state(self.root, self.region)

    def remove(self, codes=None, **options):
        return sifac.remove(self.root, codes, region=self.region, **options)

    def choose(self, *choice):
        return sifac.choose(self.root, *choice, region=self.region)

    def regional(self, kit=None, codes=None):
        return sifac_region.regional(kit or self.kit, self.root, self.region, codes)

    def prepare(self, codes, *, kit=None, android=False, **options):
        state = self.state()
        have = list(state["bank"].units) if state else []
        kit = self.regional(kit, [*codes, *have])
        work = units.Preparation(self.root, kit, kit.catalog.with_stages([*codes, *have]), android=android,
                                 packs=sifac.known_packs(self.root, self.region), converter=self.converter)
        options = {"folders": [kit.folder], "download": False, **options}
        return work.run(options.pop("report", Report()), **options)

    def install(self, *codes, step=lambda name: None, **options):
        return sifac.install(self.root, self.prepare(codes, **options), step=step)

    def asset_rows(self, platform, sql, *values):
        """The same answer in every language of a platform."""
        found = [query(self.folder / f"asset_{platform}_{language}.db", sql, values) for language in self.languages]
        self.assertTrue(all(rows == found[0] for rows in found))
        return found[0]


class CatalogTests(unittest.TestCase):
    def test_another_catalog_or_kit_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not the SIFAC catalog"):
            catalog.read_catalog(b'{"schema":1,"units":[],"files":{},"tables":{},"controls":{}}')
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(catalog.find_kit([folder]))
            (Path(folder) / "sifac-kit.zip").write_bytes(b"something else")
            with self.assertRaisesRegex(ValueError, "not the SIFAC kit"):
                catalog.find_kit([folder])
            (Path(folder) / "sifac-kit").mkdir()
            (Path(folder) / "sifac-kit/kit.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "not the SIFAC kit"):
                catalog.find_kit([folder])

    def test_a_second_copy_of_the_kit_is_used_when_the_first_is_damaged(self):
        valid = SimpleNamespace(manifest_sha256=catalog.KIT_TRIAL[2])
        with tempfile.TemporaryDirectory() as folder, patch.object(
            catalog, "Kit", side_effect=[ValueError("damaged"), valid]
        ) as kit:
            for name in ("sifac-kit.zip", "sifac-kit (1).zip"):
                (Path(folder) / name).touch()
            self.assertIs(catalog.find_kit([Path(folder) / "none", folder]), valid)
            self.assertEqual(kit.call_count, 2)

    def test_a_masterdata_id_names_its_unit(self):
        for number, code in ((93220, "0220"), (9322001, "0220"), (93220301, "0220"), (931010012, "0101"),
                             (1900000003, "st003"), (1900000112, "st112")):
            self.assertEqual(catalog.code_of(number), code)
        self.assertEqual([catalog.live_id(code) for code in ("0220", "st003")], [93220, 1900000003])

    def test_every_row_has_an_owner_and_all_units_give_the_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            bank = FakeKit(folder).catalog
        self.assertTrue(all(owner for owned in bank._owners.values() for owners in owned.values() for owner in owners))
        self.assertEqual(bank.rows(bank.units), bank.tables)
        self.assertEqual(bank.with_stages(["0101"]), ["0101", "st101"])
        self.assertEqual((bank.group("0001"), bank.group("st101")), ("μ's", "Aqours"))
        part = bank.part(["0001", "st001"])
        self.assertEqual((part.songs, part.stages), (["0001"], ["st001"]))
        self.assertLess(len(part.files), len(bank.files))


class InstallTests(Case):
    def test_both_platforms_get_complete_rows_and_the_files_they_name(self):
        self.assertTrue(self.install("0001", android=True))
        body, stage = self.kit.patch("0001")["pack"], self.kit.patch("st001")["pack"]
        self.assertEqual(self.asset_rows("a", "SELECT pack_name FROM live_timeline WHERE asset_path='T0001'"), [(body,)])
        name, size = self.asset_rows("i", "SELECT pack_name,size FROM live_timeline WHERE asset_path='T0001'")[0]
        self.assertEqual((name, size), (body + "_i", self.kit.patch("0001")["size"] + 3))
        self.assertEqual(self.asset_rows("i", "SELECT pack_name FROM stage WHERE asset_path='sfbody_st001'"), [(stage + "_i2",)])
        self.assertEqual(self.asset_rows("i", "SELECT asset_path,dependency FROM live_timeline_dependency WHERE "
                                         "asset_path='T0001' ORDER BY dependency"), [("T0001", "D0001"), ("T0001", "stock-dance")])
        # The game's own pack has the size and name of the platform; sound and jacket are the same file for both.
        packs = dict(self.asset_rows("i", "SELECT pack_name,file_size FROM m_asset_package_mapping WHERE package_key='live:9300101'"))
        stock = ("jp" if self.region == "jp" else "") + STOCK  # The Japanese game has another name for its pack.
        self.assertEqual(packs[stock + "i"], 300)
        self.assertNotIn(stock, packs)
        self.assertEqual(self.asset_rows("a", "SELECT file_size FROM m_asset_package_mapping WHERE package_key='live:9300101' "
                                         "AND pack_name=?", stock), [(300,)])
        for table, column in (("m_asset_sound", "acb_pack_name"), ("texture", "pack_name")):
            android, ios = (self.asset_rows(platform, f"SELECT {column} FROM {table} WHERE {column} LIKE 'mvstudio%'")
                            for platform in "ai")
            self.assertEqual(android, ios)
        for platform in "ai":
            named = self.asset_rows(platform, "SELECT pack_name,file_size FROM m_asset_package_mapping WHERE pack_name "
                                    "LIKE 'mvstudio%'")
            self.assertEqual(len(named), 8)
            for name, size in named:
                self.assertEqual((self.root / "static" / name).stat().st_size, size)
            for key, version, count in self.asset_rows(platform, "SELECT * FROM m_asset_package"):
                rows = self.asset_rows(platform, "SELECT pack_name,file_size FROM m_asset_package_mapping WHERE package_key=?", key)
                self.assertEqual(count, len(rows))
                if key in ("main", "live:9300101", "music:93001", "live:1900000001"):
                    self.assertEqual(version, hashlib.sha1("".join(f"{name}\0{size}\n" for name, size in sorted(rows))
                                                           .encode()).hexdigest())
        self.assertEqual(json.loads((self.root / "assets/stages/93001301.json").read_text()), {"revision": 1})
        self.assertEqual({row[0] for row in query(self.folder / "masterdata.db", "SELECT live_difficulty_type FROM "
                                                  "m_live_difficulty WHERE live_id=93001")}, {10, 20, 30})

    def test_android_rows_and_the_shared_tables_are_the_catalogs(self):
        self.install("0001", "0101", "st002")
        for name, contents in self.regional().catalog.tables.items():
            before = dict((table, rows) for table, _, rows in self.stock[name])
            for table, (columns, rows) in contents.items():
                now = query(self.folder / name, f"SELECT {','.join(columns)} FROM {table}")
                old = {tuple(row) for row in before.get(table, [])}
                new = sorted(repr(tuple(row)) for row in now if tuple(row) not in old and row[0] != "main" and not (
                    table == "m_live_difficulty" and row[3] != 30))
                if table == "m_asset_package_mapping":
                    rows = [row for row in rows if row[0] != "main"]
                self.assertEqual(new, sorted(repr(tuple(row)) for row in rows), (name, table))

    def test_only_the_files_of_the_chosen_platforms_are_kept(self):
        self.install("0001")
        names = {name for name in tree(self.root) if name.startswith("static/")}
        self.assertEqual({"static/" + name for name, in self.asset_rows("i", "SELECT pack_name FROM m_asset_pack WHERE "
                                                                        "pack_name LIKE 'mvstudio%'")}, names)
        self.install("0001", android=True)
        names = {name for name in tree(self.root) if name.startswith("static/")}
        self.assertTrue(names >= {"static/" + name for name in self.kit.catalog.packs["0001"]})
        # The hosted timeline and stage have been replaced by the corrected ones.
        self.assertFalse(names & {"static/" + self.kit.patch(code)["source"] for code in ("0001", "st001")})
        with self.assertRaisesRegex(ValueError, "changed"):
            sifac.install(self.root, self.prepare(["0001"]))

    def test_a_repeated_installation_changes_nothing(self):
        self.install("0001")
        rows, files, made = self.tables(), tree(self.root), len(self.converter.made)
        self.assertFalse(self.install("0001"))
        self.assertFalse(self.install("st001"))
        self.assertEqual((self.tables(), tree(self.root), len(self.converter.made)), (rows, files, made))

    def test_a_damaged_or_missing_file_is_made_again(self):
        cache = self.root / "packs"
        cache.mkdir()
        (self.root / "config.json").write_text(json.dumps({"cdn_cache_dir": str(cache)}))
        self.install("0001")
        files = tree(self.root)
        body, stage = self.kit.patch("0001")["pack"] + "_i", self.kit.patch("st001")["pack"] + "_i2"
        shutil.move(self.root / "static" / stage, cache / stage)  # what the server does on the first request
        self.assertFalse(self.install("0001"))
        (cache / stage).write_bytes(b"cut off")
        (self.root / "static" / body).unlink()
        rows = self.tables((sifac.RECORD,))
        self.assertTrue(self.install("0001"))
        self.assertEqual((tree(self.root), self.tables((sifac.RECORD,))), (files, rows))

    def install_like_the_first_version(self, *codes, **options):
        """Its stages have the name every other iOS pack still has."""
        with patch.object(units, "ios_name", lambda pack, stage=False: pack + "_i"):
            self.install(*codes, **options)

    def test_stages_of_the_first_version_are_mended_without_a_download(self):
        for android in (False, True):
            with self.subTest(android=android):
                self.install_like_the_first_version("0001", "0101", android=android)
                self.choose("0001", "st001")
                stages = [self.kit.patch(code)["pack"] for code in ("st001", "st101")]
                self.assertEqual(sorted(sifac.unmended(self.root, self.region)), sorted(stages))
                android_rows, files, seen = self.asset_rows("a", "SELECT * FROM stage"), tree(self.root), []
                unfinished = units.incoming(self.root) / "ready/another.json"
                unfinished.parent.mkdir()
                unfinished.write_text("{}")
                hosted = self.hosted.rename(self.hosted.with_name("away"))
                self.assertEqual(sifac.mend(self.root, lambda *row: seen.append(row), converter=self.converter), 2)
                hosted.rename(self.hosted)
                self.assertEqual(seen, [(1, 2), (2, 2)])
                self.assertEqual(unfinished.read_text(), "{}")  # What a stopped installation prepared is still there.
                shutil.rmtree(unfinished.parent)
                units.incoming(self.root).rmdir()
                self.assertEqual(self.asset_rows("a", "SELECT * FROM stage"), android_rows)
                self.assertEqual({name for name, in self.asset_rows("i", "SELECT pack_name FROM stage WHERE pack_name LIKE "
                                                                    "'mvstudio%'")}, {pack + "_i2" for pack in stages})
                after = tree(self.root)
                changed = {f"static/{pack}{end}" for pack in stages for end in ("_i", "_i2")}
                self.assertEqual({name for name in files.keys() ^ after.keys()}, changed)
                for pack in stages:
                    self.assertTrue((self.root / "static" / (pack + "_i2")).read_bytes().startswith(b"M"))
                self.assertEqual(sifac.mend(self.root, converter=self.converter), 0)
                self.assertFalse(self.install("0001", "0101", android=android))
                self.assertEqual(self.remove(), [])
                self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))

    def test_a_first_stage_without_its_file_waits_for_the_installer(self):
        self.install_like_the_first_version("0001", "0101")
        lost, kept = (self.kit.patch(code)["pack"] for code in ("st001", "st101"))
        (self.root / "static" / (lost + "_i")).write_bytes(b"cut off")
        self.assertEqual(sifac.mend(self.root, converter=self.converter), 1)
        self.assertEqual(list(sifac.unmended(self.root, self.region)), [lost])
        rows = self.tables()
        self.assertEqual(sifac.mend(self.root, converter=self.converter), 0)
        self.assertEqual(self.tables(), rows)

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_mending_that_was_cut_off_is_finished_or_taken_back(self):
        self.install_like_the_first_version("0001")
        rows, files = self.tables(), tree(self.root)
        for stop, result in (("journal", "undone"), ("commit", "undone"), ("committed", "finished")):
            child = os.fork()
            if child == 0:
                sifac.mend(self.root, converter=self.converter, step=lambda name: name == stop and os._exit(9))
                os._exit(1)
            self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)
            with guard(self.root):
                self.assertEqual(sifac.recover(self.root), result)
            if result == "undone":
                self.assertEqual(self.tables(), rows)
                self.assertTrue(files.items() <= tree(self.root).items())
        self.assertEqual(sifac.unmended(self.root, self.region), {})
        self.assertFalse(self.install("0001"))

    def test_units_are_added_and_updated_in_place(self):
        self.install("0001")
        self.choose("0001", "st001")
        self.install("0101")
        self.assertEqual(sorted(self.state()["bank"].units), ["0001", "0101", "st001", "st101"])
        newer = FakeKit(self.root.parent / "newer", revision=2)
        self.assertTrue(self.install("0001", kit=newer))
        self.assertEqual(query(self.folder / "masterdata.db", "SELECT DISTINCT target_voltage FROM m_live_difficulty WHERE "
                               "live_id IN (93001,93101)"), [(2000,)])
        self.assertEqual(json.loads((self.root / "assets/stages/93001301.json").read_text()), {"revision": 2})
        named = {name for name, in self.asset_rows("i", "SELECT pack_name FROM m_asset_pack WHERE pack_name LIKE 'mvstudio%'")}
        self.assertEqual({path.name for path in (self.root / "static").iterdir()}, named)
        self.assertEqual(self.remove(), [])
        self.assertEqual(self.tables(), self.stock)

    def install_like_the_android_app(self):
        """Elichika 17.39 writes no iOS rows, files or record."""
        self.install("0001", android=True)
        with closing_db(self.folder / "masterdata.db") as db:
            db.execute(f"DROP TABLE {sifac.RECORD}")
        for language in self.languages:
            shutil.copy(self.folder / f"asset_i_{language}.db", self.root.parent)
            with closing_db(self.folder / f"asset_i_{language}.db") as db:
                db.row_factory = sqlite3.Row
                for table, column in (("live_timeline", "pack_name"), ("live_timeline_dependency", "dependency"),
                                      ("stage", "asset_path"), ("stage_dependency", "asset_path"), ("stage_effect", "pack_name"),
                                      ("texture", "pack_name"), ("m_asset_sound", "acb_pack_name"),
                                      ("m_asset_pack", "pack_name"), ("m_asset_package_mapping", "pack_name")):
                    db.execute(f"DELETE FROM {table} WHERE {column} LIKE 'mvstudio%' OR {column} LIKE 'sfbody%' OR "
                               f"{column} IN ('stock-dance','D0001')")
                db.execute("DELETE FROM m_asset_package_mapping WHERE package_key='live:9300101'")
                db.execute("DELETE FROM m_asset_package WHERE package_key IN ('live:9300101','music:93001','live:1900000001')")
                manage._recount_main(db, "main")
        for path in (self.root / "static").glob("*_i*"):
            path.unlink()

    def test_an_installation_of_the_android_app_is_taken_over(self):
        self.install_like_the_android_app()
        self.assertFalse(self.state()["ios"])
        self.assertTrue(self.install("0001", android=True))
        self.assertTrue(self.state()["ios"])
        for language in self.languages:
            self.assertEqual(dump(self.folder / f"asset_i_{language}.db"), dump(self.root.parent / f"asset_i_{language}.db"))

    def test_an_installation_of_the_android_app_is_removed_with_the_packs_it_made(self):
        for again in ({}, {"android": True}, {"android": False}):
            with self.subTest(again=again):
                self.install_like_the_android_app()
                if again:
                    self.install("0001", **again)
                self.assertEqual(self.remove(), [])
                self.assertIsNone(self.state())
                self.assertEqual(tree(self.root), self.stock_files)
                sifac.preflight(self.root, self.regional(), ["0001"])

    def test_the_numbers_of_another_song_are_not_taken(self):
        with closing_db(self.folder / "masterdata.db") as db:
            db.execute("INSERT INTO m_live SELECT 93001,is_2d_live,9,'b','c',1,name,NULL,1,NULL,NULL,'c',NULL,'j','b',900 "
                       "FROM m_live WHERE live_id=21")
        rows = self.tables()
        with self.assertRaisesRegex(ValueError, "Another MV"):
            sifac.preflight(self.root, self.regional(), ["0001"])
        with self.assertRaisesRegex(ValueError, "Another MV"):
            self.install("0001")
        self.assertEqual(self.tables(), rows)
        self.assertFalse(list((self.root / "static").glob("*")) if (self.root / "static").exists() else [])

    def test_a_preflight_writes_nothing(self):
        self.assertEqual(sifac.preflight(self.root, self.regional(), ["0101"]), ["0101", "st101"])
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))

    def test_three_original_android_slots_survive_updates_and_leave_with_the_song(self):
        # 17.45 catalogs already include a separate asset and package for each slot.
        tables = self.kit.info["tables"]
        master = tables["masterdata.db"]
        rows = master["m_live_3d_asset"][1]
        base = next(row for row in rows if row[0] == 9300101)
        for asset in (9300102, 9300103):
            rows.append([asset, *base[1:]])
            for name in self.kit.catalog.asset_catalogs:
                for table in ("m_asset_package", "m_asset_package_mapping"):
                    packs = tables[name][table][1]
                    packs.extend([[f"live:{asset}", *row[1:]] for row in packs if row[0] == "live:9300101"])
        for row in master["m_live_mv"][1]:
            if row[0] == 93001:
                row[3] = {1000702: 9300102, 1000801: 9300101, 1000601: 9300103}[row[1]]
        self.kit.catalog = catalog.Bank(self.kit.info)
        self.install("0001", "st002")
        self.choose("0001", "st002", sifac.HALL)
        self.install("0101")
        self.assertEqual(self.state()["slots"]["0001"], {**SLOTS, sifac.HALL: "st002"})
        self.choose("0001", "st001")
        for platform in ("a", "i"):
            self.assertEqual(self.asset_rows(platform, "SELECT COUNT(*) FROM m_asset_package "
                                            "WHERE package_key LIKE 'live:930010_'"), [(3,)])
        self.remove(["0001"])
        self.assertEqual(self.state()["bank"].songs, ["0101"])
        self.remove()
        self.assertEqual(self.tables(), self.stock)

    def test_a_row_another_tool_changed_stops_the_removal(self):
        self.install("0001")
        with closing_db(self.folder / f"asset_i_{self.languages[-1]}.db") as db:
            db.execute("UPDATE live_timeline SET size=1 WHERE asset_path='T0001'")
        rows, files = self.tables(), tree(self.root)
        with self.assertRaisesRegex(ValueError, "changed by another tool"):
            self.remove()
        self.assertEqual((self.tables(), tree(self.root)), (rows, files))


class RemovalTests(Case):
    def test_everything_goes_back_and_other_songs_stay(self):
        self.install("0001", "0101", "st002", android=True)
        self.choose("0001", "st002", sifac.HALL)
        with closing_db(self.root / "userdata.db") as db:
            db.execute("INSERT INTO u_live_mv_deck VALUES (1,93001,'101')")
        self.assertEqual(self.remove(["0101", "st101"]), ["0001", "st001", "st002"])
        self.assertEqual(self.state()["slots"], {"0001": {1: "st002", 2: "st001", 3: "st001"}})
        self.assertEqual(self.remove(), [])
        self.assertEqual((self.tables(), tree(self.root)), (self.stock, self.stock_files))
        self.assertEqual(query(self.root / "userdata.db", "SELECT live_master_id FROM u_live_mv_deck"), [(21,)])
        with self.assertRaisesRegex(ValueError, "Install the SIFAC song first"):
            self.remove()

    def test_a_live_that_was_not_finished_goes_with_its_song(self):
        self.install("0001", "0101")
        with closing_db(self.root / "userdata.db") as db:
            for user, chart in ((1, 93001301), (2, 93101301), (3, 21301)):
                db.execute("INSERT INTO u_live VALUES (?,1,1,?)", (user, json.dumps({"live_difficulty_id": chart})))
                db.execute("INSERT INTO u_start_live_request VALUES (?,?)", (user, chart))
        for codes, left in ((["0001"], [2, 3]), (None, [3])):
            self.remove(codes)
            for table in ("u_live", "u_start_live_request"):
                self.assertEqual(query(self.root / "userdata.db", f"SELECT user_id FROM {table} ORDER BY 1"),
                                 [(user,) for user in left], table)

    def test_a_stage_in_use_stays_with_its_song(self):
        self.install("0001")
        self.assertEqual(self.remove(["st001"]), ["0001", "st001"])

    def test_a_slot_returns_to_the_songs_stage_when_its_own_is_removed(self):
        self.install("0001", "st002")
        self.choose("0001", "st002")
        self.assertEqual(self.remove(["st002"]), ["0001", "st001"])
        self.assertEqual(self.state()["slots"], {"0001": SLOTS})

    def test_a_replaced_pack_of_the_game_stops_new_songs_but_no_removal(self):
        self.install("0001", "st002")
        for path in self.folder.glob("asset_*.db"):
            with closing_db(path) as db:
                db.execute("UPDATE live_timeline SET pack_name='ownpack' WHERE pack_name GLOB '*tl2201*'")
        rows = self.tables()
        self.assertFalse(self.install("0001"))
        self.assertTrue(self.install("0101"))  # Its name is known from the first song.
        self.assertEqual(self.remove(["0101", "st101"]), ["0001", "st001", "st002"])
        self.assertEqual(self.tables((sifac.RECORD,)), {name: [table for table in tables if table[0] != sifac.RECORD]
                                                        for name, tables in rows.items()})
        self.assertEqual(self.remove(["st002"]), ["0001", "st001"])
        self.assertEqual(self.remove(), [])
        rows = self.tables()
        with self.assertRaisesRegex(ValueError, "replaced a pack(.|\n)*tl2201"):
            self.install("0001")
        self.assertEqual(self.tables(), rows)

    def test_a_main_package_another_tool_changed_is_counted_again(self):
        self.install("0001")
        for path in self.folder.glob("asset_*.db"):
            with closing_db(path) as db:
                db.row_factory = sqlite3.Row
                db.execute("INSERT INTO m_asset_package_mapping VALUES ('main','costume',5,NULL,0,1)")
                manage._recount_main(db, "main")
        self.remove()
        for path in self.folder.glob("asset_*.db"):
            rows = query(path, "SELECT pack_name,file_size FROM m_asset_package_mapping WHERE package_key='main'")
            self.assertEqual(query(path, "SELECT version,pack_num FROM m_asset_package WHERE package_key='main'"), [(
                hashlib.sha1("".join(f"{name}\0{size}\n" for name, size in sorted(rows)).encode()).hexdigest(), 7)])


class UpgradeTests(Case):
    other_stays = False

    def upgrade(self, change, before, after):
        """Bring the game data of another app version, as the start of the iOS and Mac apps does."""
        staged = self.root / ".payload-incoming/new/payload"
        shutil.copytree(self.root.parent / "game", staged)
        for path in region_paths(staged, self.region):
            with closing_db(path) as db:
                db.row_factory = sqlite3.Row
                change(path.name, db)
        for path in region_paths(staged, "gl") if (staged / "assets/db/jp").is_dir() else ():
            source = staged / "assets/db/jp" / (path.name if path.name == "masterdata.db" else path.name[:8] + "ja.db")
            if not path.name.startswith("dictionary"):  # The app's Global databases know which Japanese ones they include.
                with closing_db(path) as db:
                    db.execute("CREATE TABLE IF NOT EXISTS elichika_jp_global_merge (id INTEGER PRIMARY KEY, source_sha TEXT "
                               "NOT NULL, algorithm_version TEXT NOT NULL)")
                    db.execute("REPLACE INTO elichika_jp_global_merge VALUES (1,?,?)",
                               (hashlib.sha256(source.read_bytes()).hexdigest(), payload_db_upgrade.ALGORITHM))
        shutil.copytree(staged, self.root.parent / ("game" + after))
        work = payload_db_upgrade.prepare_upgrade(self.root, staged, before, after, "upgrade" if before else "fresh")
        payload_db_upgrade.commit_upgrade(self.root, work["transaction_id"])
        shutil.rmtree(staged)
        return self.root.parent / ("game" + after)

    def test_songs_stay_when_the_app_brings_new_game_data(self):
        game = self.root.parent / "game"
        self.root.rename(game)
        if self.region == "gl":
            shutil.rmtree(game / "assets/db/jp")
        with closing_db(game / "serverdata.db") as db:
            db.execute("CREATE TABLE s_setting (id INTEGER PRIMARY KEY)")
        self.root.mkdir()
        self.upgrade(lambda name, db: None, "", "1")
        self.install("0001", "st002")
        self.choose("0001", "st002", sifac.HALL)

        def news(name, db):
            if name == "masterdata.db":
                db.execute("INSERT INTO m_live_stage VALUES (77,'stage/new','new')")
            elif name.startswith("asset"):
                db.execute("INSERT INTO m_asset_pack (pack_name,auto_delete) VALUES ('newpack','0')")
                db.execute("INSERT INTO m_asset_package_mapping VALUES ('main','newpack',5,NULL,0,1)")
                manage._recount_main(db, "main")
        stock = self.upgrade(news, "1", "2")
        self.assertEqual(self.state()["slots"], {"0001": {**SLOTS, sifac.HALL: "st002"}})
        self.assertFalse(self.install("0001", "st002"))
        with manage._read_master(self.root, self.region, catalogs=True) as db:
            sifac.check(db, sifac.installed(db)[0])
        self.remove()
        self.assertEqual(self.tables(), self.tables(root=stock))


class StageTests(Case):
    def setUp(self):
        super().setUp()
        self.install("0001", "0101", "st002")
        self.rows = self.tables()

    def played(self):
        """{the game's own stage that names a slot of the MV menu: (3D asset, stage)}"""
        return {slot: (asset, stage) for slot, asset, stage in query(
            self.folder / "masterdata.db", "SELECT mv.live_stage_master_id,mv.live_3d_asset_master_id,asset.live_stage_master_id "
            "FROM m_live_mv mv JOIN m_live_3d_asset asset ON asset.id=mv.live_3d_asset_master_id WHERE mv.live_id=93001")}

    def test_three_slots_commit_once_and_reject_stale_or_partial_edits(self):
        initial = dict.fromkeys(sifac.SLOT_ROWS, "st001")
        changed = {sifac.HALL: "st002", sifac.OUTDOOR: "st001", sifac.SPECIAL: "st002"}

        def save(wanted, prior):
            return sifac.choose_slots(self.root, "0001", wanted, prior, region=self.region)

        with patch.object(sifac, "_split_slots", wraps=sifac._split_slots) as split:
            self.assertTrue(save(changed, initial))
            split.assert_called_once()
        self.assertEqual(self.played(), {1000702: (9300102, 1900000002), 1000801: (9300101, 1900000001),
                                         1000601: (9300103, 1900000002)})
        self.assertFalse(save(changed, initial))
        before = self.tables()
        with self.assertRaisesRegex(ValueError, "assignments changed"):
            save(initial, initial)
        for invalid in ({}, {sifac.HALL: "st002"}, dict.fromkeys(initial, "st101"),
                        dict.fromkeys(initial, "st999"), dict.fromkeys(initial, None)):
            with self.assertRaises(ValueError):
                save(invalid, changed)
        # Force a failure after the attached asset catalogs and master have changed.
        with patch.object(sifac, "check", side_effect=ValueError("forced rollback")):
            with self.assertRaisesRegex(ValueError, "forced rollback"):
                save(initial, changed)
        self.assertEqual(before, self.tables())
        self.assertTrue(save(initial, changed))
        self.assertEqual(self.tables(), self.rows)

    def test_one_slot_changes_on_both_platforms_and_back(self):
        self.assertTrue(self.choose("0001", "st002", sifac.HALL))
        # The client looks a saved slot up by its number, and only with all three of them there.
        self.assertEqual(self.played(), {1000702: (9300102, 1900000002), 1000801: (9300101, 1900000001),
                                         1000601: (9300103, 1900000001)})
        for platform in "ai":
            for table in ("m_asset_package", "m_asset_package_mapping"):
                base, *copies = (self.asset_rows(platform, f"SELECT * FROM {table} WHERE package_key=?", key)
                                 for key in ("live:9300101", "live:9300102", "live:9300103"))
                self.assertTrue(base)
                for copy in copies:
                    self.assertEqual([row[1:] for row in base], [row[1:] for row in copy])
        self.assertFalse(self.choose("0001", "st002", sifac.HALL))
        self.assertTrue(self.choose("0001", "st001", sifac.HALL))
        self.assertEqual(self.tables(), self.rows)

    def test_the_outdoor_slot_keeps_the_others_and_all_slots_share_one_asset(self):
        self.choose("0001", "st002", sifac.OUTDOOR)
        self.assertEqual(self.played(), {1000702: (9300102, 1900000001), 1000801: (9300101, 1900000002),
                                         1000601: (9300103, 1900000001)})
        self.choose("0001", "st002")
        self.assertEqual(self.played(), dict.fromkeys((1000601, 1000702, 1000801), (9300101, 1900000002)))
        self.choose("0001", "st001")
        self.assertEqual(self.tables(), self.rows)

    def test_the_numbers_of_earlier_versions_are_repaired(self):
        """They gave an asset of its own only to a slot that differs, and the released one the hall's number to the special slot."""
        for number in (9300103, 9300102):
            with self.subTest(number=number):
                self.choose("0001", "st002", sifac.SPECIAL)
                good = self.tables((sifac.RECORD,))
                with closing_db(self.folder / "masterdata.db") as db:
                    db.execute("UPDATE m_live_mv SET live_3d_asset_master_id=9300101 WHERE live_3d_asset_master_id=9300102")
                    db.execute("DELETE FROM m_live_3d_asset WHERE id=9300102")
                    db.execute("UPDATE m_live_3d_asset SET id=? WHERE id=9300103", (number,))
                    db.execute("UPDATE m_live_mv SET live_3d_asset_master_id=? WHERE live_3d_asset_master_id=9300103", (number,))
                for path in self.folder.glob("asset_*.db"):
                    with closing_db(path) as db:
                        for table in ("m_asset_package", "m_asset_package_mapping"):
                            db.execute(f"DELETE FROM {table} WHERE package_key='live:9300102'")
                            db.execute(f"UPDATE {table} SET package_key=? WHERE package_key='live:9300103'", (f"live:{number}",))
                self.assertEqual(self.state()["slots"]["0001"], {**SLOTS, sifac.SPECIAL: "st002"})
                self.assertTrue(self.install("0001"))
                self.assertEqual(self.tables((sifac.RECORD,)), good)
                self.assertFalse(self.install("0001"))
                self.choose("0001", "st001")

    def test_choices_survive_an_update(self):
        self.choose("0001", "st002", sifac.SPECIAL)
        self.install("0001", kit=FakeKit(self.root.parent / "newer", revision=2))
        self.assertEqual(self.state()["slots"]["0001"], {1: "st001", 2: "st001", 3: "st002"})

    def test_only_an_installed_stage_of_the_group(self):
        for song, stage, message in (("0001", "st101", "other group"), ("0001", "st003", "other group"),
                                     ("0002", "st001", "first")):
            with self.assertRaisesRegex(ValueError, message):
                self.choose(song, stage)
        self.assertEqual(self.tables(), self.rows)


@unittest.skipUnless(hasattr(os, "fork"), "needs fork")
class CrashTests(Case):
    """The process dies at every step. The next run must find the old state or the new one."""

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

    def every_step(self, work, after):
        """``after`` finishes the interrupted work; the result must not depend on where it stopped."""
        saved = self.root.parent / "saved"
        shutil.copytree(self.root, saved)
        before = self.tables(), {name: data for name, data in tree(self.root).items() if not name.startswith(".")}
        outcomes, count = [], 1
        while self.crash(count, work):
            with guard(self.root):
                result = sifac.recover(self.root)
            files = {name: data for name, data in tree(self.root).items() if not name.startswith(".")}
            if result == "finished":
                self.done = self.tables((sifac.RECORD,)), files
            else:
                self.assertEqual((self.tables(), files), before, f"step {count}")
            self.assertFalse((self.root / sifac.JOURNAL).exists() or (self.root / sifac.PREVIOUS).exists())
            after()
            outcomes.append((self.tables((sifac.RECORD,)), tree(self.root)))
            shutil.rmtree(self.root)
            shutil.copytree(saved, self.root)
            count += 1
        self.assertGreater(count, 5)
        self.assertTrue(all(outcome == outcomes[0] for outcome in outcomes))
        self.assertEqual(self.done, outcomes[0])
        return outcomes[0]

    def test_installation(self):
        self.every_step(lambda step: self.install("0001", step=step), lambda: self.install("0001"))

    def test_update(self):
        self.install("0001", "st002", android=True)
        self.choose("0001", "st002", sifac.HALL)
        newer = FakeKit(self.root.parent / "newer", revision=2)
        self.every_step(lambda step: self.install("0101", kit=newer, android=True, step=step),
                        lambda: self.install("0101", kit=newer, android=True))
        self.assertEqual(self.state()["slots"]["0001"][1], "st002")

    def test_removal(self):
        self.install("0001", "st002", android=True)
        self.choose("0001", "st002", sifac.HALL)

        def again():
            if self.state():
                self.remove()
        result = self.every_step(lambda step: self.remove(step=step), again)
        self.assertEqual(result, (self.stock, self.stock_files))

    def test_a_journal_that_was_never_needed_does_not_stay(self):
        # The server takes a journal that is not empty for changes that wait to be written.
        self.assertTrue(self.crash(2, lambda step: self.install("0001", step=step)))
        left = list(self.folder.glob("*-journal"))
        self.assertTrue(left and all(path.read_bytes()[:1] == b"\0" for path in left))
        with guard(self.root):
            self.assertIsNone(sifac.recover(self.root))
        self.assertEqual((list(self.folder.glob("*-journal")), self.tables()), ([], self.stock))

    def test_an_error_takes_the_change_back_at_once(self):
        self.install("0001")
        rows, files = self.tables(), tree(self.root)
        for name in ("rows", "journal", "file", "commit"):
            def fail(step, name=name):
                if step == name:
                    raise OSError("no space")
            with self.assertRaisesRegex(OSError, "no space"):
                self.install("0101", step=fail)
            kept = {name: data for name, data in tree(self.root).items() if not name.startswith(".sifac-incoming")}
            self.assertEqual((self.tables(), kept), (rows, files), name)
            self.assertFalse((self.root / sifac.JOURNAL).exists())


class Hosted:
    """The two archive.org items: the first answer can be cut, and a broken file has the wrong bytes."""

    def __init__(self, folder, cut=None, broken=()):
        self.folder, self.cut, self.broken, self.requests = Path(folder), cut, broken, []

    def open(self, url):
        return self.open_range(url, 0, None)

    def open_range(self, url, first, last):
        item, name = url.split("/")[-2:]
        assert item == units.HOSTS["songs" if name.startswith("song") else "stages"], url
        data = (self.folder / name).read_bytes()
        response = Response(bytes(len(data)) if name in self.broken else data[first:])
        if first:
            response.status, response.headers["Content-Range"] = 206, f"bytes {first}-{last}/{len(data)}"
        if self.cut and not self.requests:
            response.truncate(self.cut)
        self.requests.append((name, first))
        return response


class UnitTests(Case):
    def test_a_cut_download_continues_where_it_stopped(self):
        hosted, report = Hosted(self.hosted, cut=100), Report()
        with patch.object(archive.Progress, "wait", lambda self, seconds: None):
            work = self.prepare(["0001"], folders=[], download=True, http=hosted, report=report)
        self.assertEqual([name for name, start in hosted.requests], ["song_0001.zip", "song_0001.zip", "stage_st001.bin"])
        self.assertEqual(hosted.requests[1], ("song_0001.zip", 100))
        self.assertIn("retry", {entry[0] for entry in report.seen})
        self.assertTrue(sifac.install(self.root, work))
        self.assertFalse((self.root / units.INCOMING).exists())

    def test_a_stop_keeps_what_was_received(self):
        stop = threading.Event()
        report = Report()
        report.position = lambda unit, count, speed: stop.set() if count else None
        with self.assertRaises(archive.Cancelled):
            self.prepare(["0001"], folders=[], download=True, http=Hosted(self.hosted, cut=60), report=report,
                         stopped=stop.is_set)
        self.assertEqual((self.root / units.INCOMING / "song_0001.zip.part").stat().st_size, 60)
        self.assertEqual(self.tables(), self.stock)
        hosted = Hosted(self.hosted)
        self.prepare(["0001"], folders=[], download=True, http=hosted)
        self.assertEqual(hosted.requests[0], ("song_0001.zip", 60))

    def test_a_finished_unit_survives_the_failure_of_another(self):
        hosted = Hosted(self.hosted, broken=("stage_st001.bin",))
        with patch.object(archive.Progress, "wait", lambda self, seconds: None):
            with self.assertRaisesRegex(ValueError, r"not finished[^\n]*\nst001: "):
                self.prepare(["0001"], folders=[], download=True, http=hosted)
        hosted = Hosted(self.hosted)
        self.prepare(["0001"], folders=[], download=True, http=hosted)
        self.assertEqual([name for name, _ in hosted.requests], ["stage_st001.bin"])

    def test_own_files_are_found_by_name_hash_pieces_or_choice_and_never_changed(self):
        song, stage = (self.kit.catalog.units[code] for code in ("0001", "st001"))
        own = self.root.parent / "own"
        own.mkdir()
        data = (self.hosted / song["file"]).read_bytes()
        for number, start in enumerate(range(0, len(data), 300)):
            (own / f"{song['sha256']}.sifasmv.part{number:03d}").write_bytes(data[start:start + 300])
        (own / "renamed").write_bytes((self.hosted / stage["file"]).read_bytes())
        before = tree(own)
        with self.assertRaisesRegex(ValueError, r"missing[^\n]*\nstage_st001.bin$"):
            self.prepare(["0001"], folders=[own])
        self.assertTrue(sifac.install(self.root, self.prepare(["0001"], folders=[own], files=[own / "renamed"])))
        self.assertEqual(tree(own), before)

    def test_damaged_own_files_are_refused(self):
        song = self.kit.catalog.units["0001"]
        (self.hosted / song["file"]).write_bytes(bytes(song["size"]))
        with self.assertRaisesRegex(ValueError, r"damaged[^\n]*\nsong_0001.zip$"):
            self.prepare(["0001"])
        self.assertEqual(self.tables(), self.stock)

    def test_space_is_counted_for_the_units_that_are_missing(self):
        work = units.Preparation(self.root, self.kit, ["st001"], android=False, converter=self.converter)
        self.assertEqual(work.space(8), work.space(1))

    def test_space_is_checked_first(self):
        with patch.object(units.shutil, "disk_usage", lambda path: SimpleNamespace(free=units.SPACE_RESERVE)):
            with self.assertRaisesRegex(ValueError, "free space"):
                self.prepare(["0001"])


class JapaneseInstallTests(InstallTests):
    region = "jp"

    def test_the_games_own_packs_and_numbers_are_the_japanese_ones(self):
        bank = self.regional().catalog
        self.assertEqual((bank.region, sorted(bank.tables)), ("jp", ["asset_a_ja.db", "dictionary_ja_k.db", "masterdata.db"]))
        self.assertEqual((bank.units, bank.files), (self.kit.catalog.units, self.kit.catalog.files))
        self.install("0001", "0101")
        self.assertEqual(query(self.folder / "masterdata.db", "SELECT mapping_id,suit_master_id FROM m_live_member_mapping "
                               "ORDER BY mapping_id"), [(93001, 5001), (93101, 5102)])
        self.assertEqual(query(self.folder / "dictionary_ja_k.db", "SELECT message FROM m_dictionary WHERE id="
                               "'elichika_mv_studio_93101'"), [("Second",)])
        self.assertEqual(self.asset_rows("a", "SELECT DISTINCT pack_name FROM m_asset_package_mapping WHERE package_key LIKE "
                                         "'live:93%' AND pack_name NOT LIKE 'mvstudio%'"), [("jp" + STOCK,)])

    def test_a_song_the_game_has_too_gets_its_japanese_texts(self):
        with closing_db(self.folder / "masterdata.db") as db:  # 0001 has the jacket of the game's own song 21.
            db.execute("UPDATE m_live SET jacket_asset_path='jk0001',name='k.name21',pronunciation='k.reading21',copyright='k.by21' "
                       "WHERE live_id=21")
        with closing_db(self.folder / "dictionary_ja_k.db") as db:
            db.executemany("INSERT INTO m_dictionary VALUES (?,?)", (("name21", "最初の歌"), ("reading21", "さいしょのうた"), ("by21", "作詞")))
        stock = self.tables()
        self.install("0001", "0101")
        self.assertEqual(query(self.folder / "masterdata.db", "SELECT live_id,name,pronunciation,copyright FROM m_live WHERE "
                               "live_id>93000 ORDER BY 1"), [
            (93001, "k.elichika_mv_studio_93001", "k.reading21", "k.by21"),
            (93101, *["k.elichika_mv_studio_93101"] * 3)])
        self.assertEqual(query(self.folder / "dictionary_ja_k.db", "SELECT message FROM m_dictionary WHERE id LIKE "
                               "'elichika_mv_studio_93%' ORDER BY id"), [("最初の歌 (SIFAC 0001)",), ("Second",)])
        self.assertFalse(self.install("0001"))
        self.remove()
        self.assertEqual(self.tables(), stock)

    def test_a_pack_of_a_mod_is_not_taken_for_the_games(self):
        for path in self.folder.glob("asset_*.db"):
            with closing_db(path) as db:  # A mod gave one more asset of the pack a pack of its own.
                db.execute("INSERT INTO m_asset_package_mapping VALUES ('main','ownpack',7,NULL,0,1)")
                db.execute("INSERT INTO stage_effect VALUES ('E2201','ownpack',0,7,1,1)")
        for path in self.other.glob("asset_a_*.db"):
            with closing_db(path) as db:
                db.execute("INSERT INTO stage_effect VALUES ('E2201',?,0,7,1,1)", (STOCK,))
        self.before = digests(self.other)
        self.assertTrue(self.install("0001"))

    def test_a_mod_in_the_global_game_does_not_stop_the_japanese_one(self):
        for path in self.other.glob("asset_a_*.db"):
            with closing_db(path) as db:  # It gave every asset of the pack a pack of its own.
                db.execute("UPDATE live_timeline SET pack_name='ownpack' WHERE pack_name=?", (STOCK,))
        self.before = digests(self.other)
        self.assertTrue(self.install("0001"))

    def test_what_another_song_lacks_does_not_matter(self):
        with closing_db(self.folder / "masterdata.db") as db:
            db.execute("DELETE FROM m_suit WHERE member_m_id=201")
        self.assertTrue(self.install("0001"))
        rows = self.tables()
        with self.assertRaisesRegex(ValueError, "lacks something(.|\n)*m_suit 5002"):
            self.install("0101")
        self.assertEqual(self.tables(), rows)

    def test_what_the_region_lacks_is_named_and_nothing_changes(self):
        for name, change, lacks in (
                ("masterdata.db", "DELETE FROM m_suit WHERE member_m_id=101", "m_suit 5001"),
                ("masterdata.db", "DELETE FROM m_member WHERE id=101", "0001 m_member 101"),
                ("asset_a_ja.db", "DELETE FROM texture WHERE asset_path='bg'", "0001 asset_a_ja bg"),
                ("asset_i_ja.db", "DELETE FROM live_timeline WHERE asset_path='stock-dance'", "0001 asset_i_ja stock-dance")):
            saved = self.root.parent / "saved.db"
            shutil.copy(self.folder / name, saved)
            with closing_db(self.folder / name) as db:
                db.execute(change)
            rows = self.tables()
            with self.subTest(change), self.assertRaisesRegex(ValueError, "lacks something(.|\n)*" + lacks):
                sifac.preflight(self.root, self.regional(), ["0001"])
            self.assertEqual(self.tables(), rows)
            shutil.copy(saved, self.folder / name)

    def test_databases_the_server_has_not_prepared_are_refused(self):
        with closing_db(self.folder / "masterdata.db") as db:
            db.execute("DELETE FROM m_live WHERE live_id=42030")
        with self.assertRaisesRegex(ValueError, "Start the Elichika server once"):
            self.regional()

    def test_a_row_of_the_game_is_never_replaced(self):
        for name, row in (("masterdata.db", "INSERT INTO m_live_difficulty_const VALUES (93001301,1,1)"),
                          ("dictionary_ja_k.db", "INSERT INTO m_dictionary VALUES ('elichika_mv_studio_93001','theirs')"),
                          ("asset_a_ja.db", "INSERT INTO m_asset_sound VALUES ('music_93001','x',NULL)")):
            saved = self.root.parent / "saved.db"
            shutil.copy(self.folder / name, saved)
            with closing_db(self.folder / name) as db:
                db.execute(row)
            rows, files = self.tables(), tree(self.root)
            with self.subTest(row), self.assertRaisesRegex(ValueError, "Another MV already uses"):
                sifac.preflight(self.root, self.regional(), ["0001"])
            self.assertEqual((self.tables(), tree(self.root)), (rows, files))
            shutil.copy(saved, self.folder / name)


class JapaneseRemovalTests(RemovalTests):
    region = "jp"


class JapaneseUpgradeTests(UpgradeTests):
    region = "jp"


class JapaneseStageTests(StageTests):
    region = "jp"


class JapaneseCrashTests(CrashTests):
    region = "jp"


class BothRegionsTests(Case):
    """The regions share packs, charts and the players' data, but not their rows."""
    other_stays = False

    def setUp(self):
        super().setUp()
        self.stocks = {region: self.rows(region) for region in manage.REGIONS}

    def rows(self, region):
        return {path.name: dump(path) for path in region_paths(self.root, region)}

    def use(self, region):
        self.region, self.folder, self.languages = region, self.root / "assets/db" / region, manage.REGIONS[region]

    def both(self, *codes, **options):
        for region in ("gl", "jp"):
            self.use(region)
            self.assertTrue(self.install(*codes, **options))

    def test_the_second_region_makes_nothing_again_and_goes_alone(self):
        self.use("gl")
        self.install("0001", "st002", android=True)
        files, made, rows = tree(self.root), list(self.converter.made), self.rows("gl")
        self.use("jp")
        shutil.rmtree(self.hosted)  # Nothing is read or downloaded either.
        self.install("0001", "st002", android=True)
        self.assertEqual((tree(self.root), self.converter.made, self.rows("gl")), (files, made, rows))
        self.choose("0001", "st002", sifac.HALL)
        self.assertEqual(sifac.state(self.root)["slots"], {"0001": SLOTS})
        self.assertEqual(self.state()["slots"], {"0001": {**SLOTS, sifac.HALL: "st002"}})
        with closing_db(self.root / "userdata.db") as db:
            db.execute("INSERT INTO u_live_mv_deck VALUES (1,93001,'101')")
            db.execute("INSERT INTO u_start_live_request VALUES (1,93001301)")
        for region in ("jp", "gl"):
            self.assertEqual(tree(self.root), files)
            self.assertEqual(len(query(self.root / "userdata.db", "SELECT 1 FROM u_live_mv_deck WHERE live_master_id=93001 "
                                       "UNION ALL SELECT 1 FROM u_start_live_request")), 2)
            self.use(region)
            self.remove()
            self.assertEqual(self.rows(region), self.stocks[region])
        self.assertEqual(tree(self.root), self.stock_files)
        self.assertEqual(query(self.root / "userdata.db", "SELECT 1 FROM u_live_mv_deck WHERE live_master_id=93001 "
                               "UNION ALL SELECT 1 FROM u_start_live_request"), [])

    def test_a_song_of_one_region_leaves_the_files_of_the_other(self):
        self.use("gl")
        self.install("0001")
        gl = tree(self.root)
        self.use("jp")
        self.install("0101", android=True)
        self.assertEqual({name: data for name, data in tree(self.root).items() if name in gl}, gl)
        self.remove()
        left = tree(self.root)
        self.assertEqual({name: data for name, data in left.items() if name in gl}, gl)
        # Only the Android form of a shared pack that the Global rows name can stay, until these go too.
        self.assertEqual(left.keys() - gl.keys(), {"static/" + self.kit.effect()[0]})
        self.use("gl")
        self.remove()
        self.assertEqual(tree(self.root), self.stock_files)

    def test_the_chart_of_a_newer_kit_serves_both_regions(self):
        self.both("0001")
        newer = FakeKit(self.root.parent / "newer", revision=2)
        self.both("0001", kit=newer)
        self.assertEqual(json.loads((self.root / "assets/stages/93001301.json").read_text()), {"revision": 2})
        for region in ("gl", "jp"):
            self.use(region)
            self.remove()
        self.assertEqual((self.rows("gl"), self.rows("jp")), (self.stocks["gl"], self.stocks["jp"]))

    def test_one_pack_name_never_gets_two_sizes(self):
        self.use("gl")
        self.install("0001")
        body = self.root / "static" / (self.kit.patch("0001")["pack"] + "_i")
        body.unlink()  # The next conversion is made by another version of the app.
        with patch.object(self.converter, "body", lambda *values, ios: self.converter._write(b"I newer " + bytes(ios), values[3])):
            self.use("jp")
            rows = self.rows("jp")
            with self.assertRaisesRegex(ValueError, "The other region has an older form"):
                self.install("0001")
            self.assertEqual(self.rows("jp"), rows)

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_an_installation_that_was_cut_off_is_finished_in_its_own_region(self):
        self.use("gl")
        self.install("0001")
        gl = self.rows("gl")
        self.use("jp")
        for stop, result, after in (("journal", "undone", self.stocks["jp"]), ("committed", "finished", None)):
            child = os.fork()
            if child == 0:
                self.install("0101", step=lambda name: name == stop and os._exit(9))
                os._exit(1)
            self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9)
            with guard(self.root):
                self.assertEqual(sifac.recover(self.root), result)
                self.assertIsNone(sifac.recover(self.root))
            self.assertEqual(self.rows("gl"), gl)
            if after:
                self.assertEqual(self.rows("jp"), after)
        self.assertFalse(self.install("0101"))


DATABASES, KIT, UNITS = (os.environ.get("SIFAC_TEST_" + name) for name in ("DATABASES", "KIT", "UNITS"))


@unittest.skipUnless(DATABASES and KIT, "needs SIFAC_TEST_DATABASES and SIFAC_TEST_KIT")
class RealDataTests(unittest.TestCase):
    region = "gl"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=os.environ.get("SIFAC_TEST_TEMP"))
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for region in dict.fromkeys(("gl", self.region)):
            folder = self.root / "assets/db" / region
            folder.mkdir(parents=True)
            for path in manage._paths(Path(DATABASES).parent / region, region, True).values():
                if region == self.region or path.name in ("masterdata.db", "asset_a_en.db"):
                    shutil.copyfile(path, folder / path.name)
        self.folder = self.root / "assets/db" / self.region
        self.kit = sifac_region.regional(catalog.Kit(KIT), self.root, self.region)
        self.before = self.digests()
        if self.region != "gl":
            other = self.root / "assets/db/gl"
            self.addCleanup(lambda before: self.assertEqual(digests(other), before), digests(other))

    def digests(self):
        """One value per table: the sum of its rows' hashes, so the order does not matter."""
        result = {}
        for path in self.folder.glob("*.db"):
            with closing_db(path) as db:
                for table, sql in db.execute("SELECT name,sql FROM sqlite_master WHERE type='table'").fetchall():
                    result[path.name, table] = sql, sum(int.from_bytes(hashlib.sha256(repr(row).encode()).digest(), "big")
                                                        for row in db.execute(f'SELECT * FROM "{table}"'))
        return result

    def test_every_song_and_stage_resolves_on_both_platforms(self):
        packs = {}
        for name, contents in self.kit.catalog.tables.items():
            if name.startswith("asset_a_"):
                for _, pack, size, *_ in contents["m_asset_package_mapping"][1]:
                    if pack.startswith(catalog.OWN):
                        packs[pack] = [pack + "_i", "0" * 64, size + 16]
        work = SimpleNamespace(bank=self.kit.catalog, packs=packs, missing=[], staged={}, android=False,
                               files={"static/" + name: entry for name, *entry in packs.values()})
        self.assertTrue(sifac.install(self.root, work))
        state = sifac.state(self.root, self.region)
        self.assertEqual((len(state["bank"].songs), len(state["bank"].stages), len(state["slots"])), (65, 30, 65))
        self.assertEqual(sifac.remove(self.root, region=self.region), [])
        self.assertEqual(self.digests(), self.before)

    @unittest.skipUnless(UNITS, "needs SIFAC_TEST_UNITS")
    def test_real_units_with_the_real_converter(self):
        try:
            converter = units.Converter()
        except ModuleNotFoundError as error:
            self.skipTest(f"{error.name} is not here")
        codes = self.kit.catalog.with_stages(["0220", "st003"])
        work = units.Preparation(self.root, self.kit, codes, android=True, converter=converter)
        work.run(Report(), folders=[UNITS], download=False)
        self.assertTrue(sifac.install(self.root, work))
        self.assertEqual(work.packs[self.kit.effect()[0]][1][:12], "7b76f811e3d1")  # noted for the handed-over iOS file
        installed = self.digests()
        for language in manage.REGIONS[self.region]:
            path = self.folder / f"asset_i_{language}.db"
            for name, size in query(path, "SELECT DISTINCT pack_name,file_size FROM m_asset_package_mapping WHERE "
                                    "pack_name LIKE 'mvstudio%'"):
                self.assertEqual((self.root / "static" / name).stat().st_size, size)
        self.assertTrue(sifac.choose(self.root, "0220", "st003", sifac.HALL, region=self.region))
        self.assertEqual(sifac.state(self.root, self.region)["slots"], {"0220": {1: "st003", 2: "st011", 3: "st011"}})
        self.assertTrue(sifac.choose(self.root, "0220", "st011", sifac.HALL, region=self.region))
        self.assertEqual(self.digests(), installed)
        self.assertEqual(sifac.remove(self.root, region=self.region), [])
        self.assertEqual(self.digests(), self.before)
        self.assertEqual([path for path in self.root.rglob("*") if path.is_file() and path.suffix != ".db"
                          and path.name != ".database-maintenance.lock"], [])


class JapaneseRealDataTests(RealDataTests):
    region = "jp"

    def test_the_pinned_names_are_the_packs_with_the_same_assets(self):
        source = catalog.Kit(KIT).catalog.tables["asset_a_en.db"]
        packs = sifac_region.stock_packs(source)
        self.assertLessEqual(sifac_region.JAPANESE_PACKS.keys(), packs.keys())
        with closing_db(self.folder / "asset_a_ja.db") as db:
            db.row_factory = sqlite3.Row
            db.execute("ATTACH ? AS gl", (str(self.root / "assets/db/gl/asset_a_en.db"),))
            found = sifac_region.counterparts(db, "gl", "main", packs, {})
        self.assertEqual({name: entry[:2] for name, entry in found.items()},
                         {name: [sifac_region.JAPANESE_PACKS.get(name, name), size] for name, size in packs.items()})

    def test_the_songs_of_the_game_have_its_texts(self):
        tables, source = self.kit.catalog.tables, catalog.Kit(KIT).catalog.tables
        titles = dict(tables["dictionary_ja_k.db"]["m_dictionary"][1])
        before = dict(source["dictionary_en_k.db"]["m_dictionary"][1])
        same = 0
        for row in catalog.records(tables["masterdata.db"]["m_live"]):
            number, title = row["live_id"], titles[row["name"][2:]]
            stock = query(self.folder / "masterdata.db", "SELECT name,pronunciation,copyright FROM m_live WHERE jacket_asset_path=? "
                          "AND live_id<93000 ORDER BY live_id LIMIT 1", (row["jacket_asset_path"],))
            if stock:
                same += 1
                name, = query(self.folder / "dictionary_ja_k.db", "SELECT message FROM m_dictionary WHERE id=?", (stock[0][0][2:],))
                self.assertEqual((title, row["pronunciation"], row["copyright"]),
                                 (f"{name[0]} (SIFAC {catalog.code_of(number)})", *stock[0][1:]))
            else:
                self.assertEqual(title, before[row["name"][2:]])
        self.assertEqual((same, len(titles)), (22, 65))


if __name__ == "__main__":
    unittest.main()
