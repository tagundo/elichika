"""Remove MV: an installed MV file's song comes out exactly, with player data repaired and a backup."""

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import costume_management
import database_maintenance
import mv_song_ledger as ledger
import mv_song_pack
import mv_song_remove as remover
import mv_studio_manage as manage

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mv_pack_fixture import (DICTIONARIES, GL, HOME_SUITS, STAGE_SUIT, STOCK_MAIN_ROWS, Song, dump, install, listing, make_stock,
                             make_userdata, write_pack)


class RemoveTestCase(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "runtime"
        self.root.mkdir()
        make_stock(self.root)
        make_userdata(self.root)
        self.stock = dump(self.root)
        stopped = patch.object(costume_management, "assert_server_stopped", lambda: None)
        stopped.start()
        self.addCleanup(stopped.stop)
        backups = patch.dict("os.environ", {"SUKUSTA_BACKUP_ROOT": str(self.base / "backups")})
        backups.start()
        self.addCleanup(backups.stop)

    def pack(self, song, name=None, **options):
        return write_pack(self.base / "packs" / (name or f"{song.live}-{song.revision}.sifasmv"), song, **options)

    def remove(self, live_id, pack_dirs=(), **expect):
        review = remover.plan(self.root, live_id, pack_dirs=list(pack_dirs))
        self.assertEqual(review["blocked"], expect.get("blocked", []))
        result = remover.remove(self.root, live_id, review_token=review["review_token"], pack_dirs=list(pack_dirs),
                                log=None)
        return review, result

    def user(self, sql, *values):
        with closing(sqlite3.connect(self.root / "userdata.db")) as db, db:
            return db.execute(sql, values).fetchall()

    def catalogs_equal_stock(self, *, userdata=False):
        after = dump(self.root, userdata=userdata)
        expected = {key: value for key, value in self.stock.items() if userdata or key[0] != "userdata.db"}
        self.assertEqual(sorted(after), sorted(expected))
        for key in expected:
            self.assertEqual(after[key], expected[key], key)

    def database_bytes(self):
        return {str(path.relative_to(self.root)): path.read_bytes()
                for path in sorted([*(self.root / GL).glob("*.db"), self.root / "userdata.db"])}

    @staticmethod
    def backed_up(backup, relative):
        """A file as the backup keeps it: plain, or compressed when lz4 is available."""
        path = Path(backup) / relative
        if path.is_file():
            return path.read_bytes()
        frame = manage._lz4_frame()
        with frame.open(str(path) + ".lz4", "rb") as reader:
            return reader.read()

    def backups(self):
        folder = self.base / "backups"
        return sorted(path.name for path in folder.rglob("*") if path.is_dir()) if folder.is_dir() else []

    def game_files(self):
        return sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*")
                      if path.is_file() and not str(path.relative_to(self.root)).startswith(("assets/db", "userdata.db"))
                      and path.name != database_maintenance.LOCK_NAME)


class ExactRemovalTests(RemoveTestCase):
    def test_recorded_install_comes_out_row_for_row_with_its_files(self):
        song = Song(93004, suit=True, jacket=True)
        install(self.root, self.pack(song, review=True))
        self.assertEqual(remover.list_installed(self.root), [
            {"liveId": 93004, "title": "Test MV", "kind": "pack", "revision": 1, "packFile": "93004-1.sifasmv",
         "recorded": True}])
        review, result = self.remove(93004)
        summary = review["summary"]
        self.assertEqual((summary["source"], summary["kind"], summary["installedDigest"]),
                         ("record", "pack", song.digest))
        self.assertEqual(set(summary["mainPackage"].values()), {"restored"})
        self.assertEqual(sorted(summary["packs"]["move"]), sorted(song.packs.values()))
        self.catalogs_equal_stock(userdata=True)
        self.assertEqual(self.game_files(), [])
        backup = Path(result["backup"])
        self.assertEqual(sorted(path.name for path in (backup / "static").iterdir()), sorted(song.packs.values()))
        self.assertTrue((backup / "assets/db/gl").is_dir())
        self.assertEqual(sorted(path.name for path in backup.parent.iterdir()), [backup.name])
        self.assertEqual(remover.list_installed(self.root), [])
        before = self.database_bytes()
        with self.assertRaisesRegex(ValueError, "Select an MV installed"):
            remover.plan(self.root, 93004)
        with self.assertRaisesRegex(ValueError, "Select an MV installed"):
            remover.remove(self.root, 93004, review_token=review["review_token"], log=None)
        self.assertEqual(self.database_bytes(), before)

    def test_two_songs_share_a_stage_until_the_last_one_goes(self):
        first, second = Song(93004), Song(93005, stage_of=93004)
        install(self.root, self.pack(first))
        install(self.root, self.pack(second))
        review, _ = self.remove(93004)
        self.assertIn("stage:1900093004", review["summary"]["kept"])
        self.assertEqual(set(review["summary"]["mainPackage"].values()), {"recounted"})
        self.assertIn(first.packs["stage"], review["summary"]["packs"]["kept"])
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db:
            self.assertEqual(db.execute("SELECT id FROM m_live_stage WHERE id>=1900000000").fetchall(),
                             [(1900093004,)])
            self.assertIsNone(db.execute("SELECT 1 FROM m_live WHERE live_id=93004").fetchone())
        self.assertTrue((self.root / "static" / first.packs["stage"]).is_file())
        self.assertFalse((self.root / "static" / first.packs["timeline"]).exists())
        self.remove(93005)
        self.catalogs_equal_stock()
        self.assertEqual(self.game_files(), [])

    def test_update_history_is_removed_with_retired_costume_returned_to_the_player(self):
        first = Song(93004, suit=True)
        install(self.root, self.pack(first))
        self.user("INSERT INTO u_suit VALUES (1, ?, 0)", first.suit)
        self.user("INSERT INTO u_live_mv_deck (user_id, live_master_id, member_master_id_1, suit_master_id_1) "
                  "VALUES (1, 1001, '6', ?)", str(first.suit))
        second = Song(93004, revision=2, variants={"timeline": "b"})
        install(self.root, self.pack(second, predecessors=[first]))
        # The update already gave every deck the original costume back, so the removal has none to change.
        self.assertEqual(self.user("SELECT suit_master_id_1 FROM u_live_mv_deck WHERE live_master_id=1001"),
                         [(str(STAGE_SUIT),)])
        review, _ = self.remove(93004)
        self.assertEqual(review["summary"]["costumes"], [])
        self.catalogs_equal_stock()
        self.assertEqual(self.user("SELECT suit_master_id_1 FROM u_live_mv_deck WHERE live_master_id=1001"),
                         [(str(STAGE_SUIT),)])
        self.assertEqual(self.user("SELECT COUNT(*) FROM u_suit WHERE suit_master_id=?", first.suit), [(0,)])
        for pack in {*first.packs.values(), *second.packs.values()}:
            self.assertFalse((self.root / "static" / pack).exists(), pack)

    def test_player_records_are_deleted_and_costumes_go_back_keeping_their_stored_type(self):
        song = Song(93004, suit=True)
        install(self.root, self.pack(song))
        statements = [
            ("INSERT INTO u_suit VALUES (1, ?, 0)", (song.suit,)),
            ("UPDATE u_member SET suit_master_id=? WHERE member_master_id=6", (song.suit,)),
            ("INSERT INTO u_live_deck (user_id, user_live_deck_id, card_master_id_1, suit_master_id_1) "
             "VALUES (1, 1, '200061001', ?)", (str(song.suit),)),
            ("INSERT INTO u_live_mv_deck_custom (user_id, live_master_id, member_master_id_2, suit_master_id_2) "
             "VALUES (1, 1001, X'36', ?)", (str(song.suit).encode(),)),
            ("INSERT INTO u_live_mv_deck (user_id, live_master_id, member_master_id_1, suit_master_id_1) "
             "VALUES (1, 93004, '6', ?)", (str(song.suit),)),
            ("INSERT INTO u_live_difficulty VALUES (1, ?, 900)", (song.difficulty,)),
            ("INSERT INTO u_play_list VALUES (1, 1, 93004)", ()),
            ("UPDATE u_status SET last_live_difficulty_id=?, max_score_live_difficulty_master_id=?",
             (song.difficulty, str(song.difficulty))),
        ]
        for sql, values in statements:
            self.user(sql, *values)
        review, _ = self.remove(93004)
        self.assertEqual(review["summary"]["users"], {
            "u_live_difficulty": 1, "u_live_mv_deck": 1, "u_play_list": 1, "u_status.last_live_difficulty_id": 1,
            "u_status.max_score_live_difficulty_master_id": 1, "u_suit": 1})
        home = HOME_SUITS[6]
        self.assertEqual(self.user("SELECT suit_master_id FROM u_member WHERE member_master_id=6"), [(home,)])
        self.assertEqual(self.user("SELECT suit_master_id_1 FROM u_live_deck"), [(str(home),)])
        self.assertEqual(self.user("SELECT typeof(suit_master_id_2), suit_master_id_2 FROM u_live_mv_deck_custom"),
                         [("blob", str(home).encode())])
        self.assertEqual(self.user("SELECT COUNT(*) FROM u_live_mv_deck"), [(0,)])
        self.assertEqual(self.user("SELECT last_live_difficulty_id, max_score_live_difficulty_master_id FROM u_status"),
                         [(manage.DEFAULT_LAST_LIVE_DIFFICULTY, "null")])
        self.catalogs_equal_stock()


    def test_after_removal_an_older_version_installs_fresh(self):
        first = Song(93004, suit=True)
        second = Song(93004, revision=2, variants={"timeline": "b"})
        install(self.root, self.pack(first))
        install(self.root, self.pack(second, predecessors=[first]))
        self.remove(93004)
        install(self.root, self.pack(first))
        self.assertEqual([(item["liveId"], item["revision"]) for item in remover.list_installed(self.root)],
                         [(93004, 1)])
        self.remove(93004)
        self.catalogs_equal_stock()
        self.assertEqual(self.game_files(), [])

    def test_editor_motion_and_stage_review_files_of_every_layout_are_removed(self):
        song = Song(93004)
        install(self.root, self.pack(song, review=True))
        asset = song.live * 100 + 1
        made = [f"native-stage-motion/{asset}.bin", f"native-stage-motion/{asset}/{'a' * 64}.bin",
                f"native-stage-review/{asset}/{'b' * 64}.json"]
        for relative in made:
            (self.root / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.root / relative).write_bytes(relative.encode())
        other = self.root / "native-stage-motion/9300501.bin"
        other.write_bytes(b"another song")
        review, result = self.remove(93004)
        listed = [entry["path"] for entry in review["summary"]["files"]]
        for relative in made:
            self.assertIn(relative, listed)
            self.assertFalse((self.root / relative).exists(), relative)
            self.assertEqual(self.backed_up(result["backup"], relative), relative.encode())
        self.assertFalse((self.root / f"native-stage-motion/{asset}").exists())
        self.assertFalse((self.root / f"native-stage-review/{asset}").exists())
        self.assertEqual(other.read_bytes(), b"another song")
        self.assertFalse((self.root / "native-stage-review").exists(), "empty once the last review file goes")
        other.unlink()
        install(self.root, self.pack(song, review=True))
        (self.root / made[0]).write_bytes(b"motion")
        self.remove(93004)
        self.assertFalse((self.root / "native-stage-review").exists())
        self.assertFalse((self.root / "native-stage-motion").exists())
        # The server saves the charts it generates in assets/stages without creating the folder.
        self.assertTrue((self.root / "assets/stages").is_dir())

    def schema(self):
        result = {}
        for path in sorted([*(self.root / GL).glob("*.db"), self.root / "userdata.db"]):
            with closing(sqlite3.connect(path)) as db:
                result[path.name] = (sorted(db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master")),
                                     db.execute("PRAGMA user_version").fetchone())
        return result

    def test_mv_studio_song_table_from_before_the_first_pack_song_stays(self):
        # MV Studio leaves its song table empty after removing its own last song.
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute(remover.catalog_delta._NEW_TABLE.replace("main.", ""))
        before, schema = dump(self.root), self.schema()
        first, second = Song(93004, suit=True), Song(93005)
        install(self.root, self.pack(first))
        install(self.root, self.pack(second))
        self.remove(93004)
        self.remove(93005)
        self.assertEqual(dump(self.root), before)
        self.assertEqual(self.schema(), schema)
        # Without MV Studio's table before, the pack songs' table goes with the last of them.
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute(f"DROP TABLE {remover.SONGS}")
        before, schema = dump(self.root), self.schema()
        install(self.root, self.pack(first))
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db:
            self.assertIsNotNone(db.execute(f"SELECT 1 FROM {remover.SONGS}").fetchone())
        self.remove(93004)
        self.assertEqual(dump(self.root), before)
        self.assertEqual(self.schema(), schema)


class OlderInstallTests(RemoveTestCase):
    def forget_records(self):
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute(f"DROP TABLE {ledger.INSTALLS}")
            db.execute(f"DROP TABLE {ledger.ORIGINS}")

    def test_without_a_record_the_mv_file_in_the_mv_folder_identifies_every_version(self):
        first = Song(93004, suit=True)
        install(self.root, self.pack(first))
        second = Song(93004, revision=2, variants={"timeline": "b"})
        folder = self.base / "mvsong"
        pack = write_pack(folder / "Song-R2.sifasmv", second, predecessors=[first])
        install(self.root, pack)
        self.forget_records()
        (folder / "unrelated.zip").write_bytes(b"not a zip")
        derived = remover.plan(self.root, 93004, pack_dirs=[])["summary"]
        retired = sorted(set(first.packs.values()) - set(second.packs.values()))
        self.assertTrue(retired)
        self.assertEqual(derived["source"], "derived")
        self.assertEqual(derived["packs"]["unclaimed"], retired)
        self.assertFalse(set(retired) & set(derived["packs"]["move"]))
        review, _ = self.remove(93004, pack_dirs=[folder])
        self.assertEqual((review["summary"]["source"], review["summary"]["packFile"]), ("pack", "Song-R2.sifasmv"))
        self.assertEqual(review["summary"]["packs"]["unclaimed"], [])
        self.assertTrue(set(retired) <= set(review["summary"]["packs"]["move"]))
        self.assertEqual(set(review["summary"]["mainPackage"].values()), {"recounted"})
        after = dump(self.root, userdata=False)
        for key, value in self.stock.items():
            if key[0] == "userdata.db":
                continue
            if key[1] == "m_asset_package":
                # Without the recorded original header, the main package is recounted like MV Studio does.
                main = [row for row in after[key] if row[0] == "main"]
                self.assertEqual(main, [("main", listing(STOCK_MAIN_ROWS), 3)])
                value = [row if row[0] != "main" else main[0] for row in value]
            self.assertEqual(after[key], value, key)

    def test_without_record_or_file_only_the_song_rows_and_mv_files_go(self):
        song = Song(93004, jacket=True)
        install(self.root, self.pack(song))
        self.forget_records()
        review, _ = self.remove(93004)
        self.assertEqual(review["summary"]["source"], "derived")
        rows = review["summary"]["rows"]
        self.assertEqual(rows["asset_a_en"]["m_asset_pack"], len(song.packs))
        self.assertEqual(rows["asset_a_en"]["texture"], 1)
        after = dump(self.root, userdata=False)
        for key, value in self.stock.items():
            if key[0] != "userdata.db" and key[1] != "m_asset_package":
                self.assertEqual(after[key], value, key)
        self.assertEqual(self.game_files(), [])

    def test_derived_removal_keeps_rows_that_look_like_original_game_data(self):
        song = Song(93004, stage=False, effect=False)
        install(self.root, self.pack(song))
        self.forget_records()
        with closing(sqlite3.connect(self.root / GL / "asset_a_en.db")) as db, db:
            # Another tool pointed the song at a stock timeline key and pack.
            db.execute("INSERT INTO live_timeline VALUES ('t99','ddd444',0,10,1,2)")
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute("UPDATE m_live_3d_asset SET timeline='t99' WHERE id=?", (song.asset,))
        self.remove(93004)
        with closing(sqlite3.connect(self.root / GL / "asset_a_en.db")) as db:
            # The song's own timelines are no longer what its 3D asset names, so they are not attributed.
            self.assertEqual(db.execute("SELECT asset_path FROM live_timeline ORDER BY 1").fetchall(),
                             sorted([("t11",), ("t99",), (song.timeline,), (song.timeline_dep,)]))


    def test_sifac_stage_library_rows_are_never_removed(self):
        song = Song(93004)
        install(self.root, self.pack(song))
        self.forget_records()
        library = "sifacstage_st013_v1_0123456789abcdef"
        for path in sorted((self.root / GL).glob("asset_*.db")):
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE stage SET pack_name=? WHERE asset_path=?", (library, song.stage_model))
        review, _ = self.remove(93004)
        self.assertIn(f"stage:{song.stage_id}", review["summary"]["kept"])
        self.assertEqual(review["summary"]["library"], [f"stage:{song.stage_id}"])
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db:
            self.assertEqual(db.execute("SELECT id FROM m_live_stage WHERE id=?", (song.stage_id,)).fetchall(),
                             [(song.stage_id,)])
            self.assertIsNone(db.execute("SELECT 1 FROM m_live WHERE live_id=93004").fetchone())
        with closing(sqlite3.connect(self.root / GL / "asset_i_zh.db")) as db:
            self.assertEqual(db.execute("SELECT pack_name FROM stage WHERE asset_path=?", (song.stage_model,)).fetchall(),
                             [(library,)])


def _with_stock_sheet(song, sheet="bgm_0002"):
    """The song's catalog changed to point its preview at an original game cue sheet, with that sheet's
    original row listed as if the pack added it (a pack that claims a row it never added)."""
    delta = json.loads(song.catalog)
    for filename, tables in delta["catalogs"].items():
        if filename == "masterdata.db":
            entry = tables["m_live"]
            entry["rows"][0][1][entry["columns"].index("chorus_bgm_path")] = sheet
        elif "m_asset_sound" in tables:
            rows = tables["m_asset_sound"]["rows"]
            rows[:] = [pair for pair in rows if not pair[1][0].endswith("_SABI")] + [[None, [sheet, "aaa111", "bbb222"]]]
    song.delta = delta
    song.catalog = json.dumps(delta, sort_keys=True).encode()
    song.digest = sha256(song.catalog).hexdigest()
    return song


class OriginalRowsTests(RemoveTestCase):
    """Only rows an install added are removed: a catalog that lists an original game row never takes it."""

    SHEET = ("bgm_0002", "aaa111", "bbb222")  # an original cue sheet that no song uses (the menu music)

    def setUp(self):
        super().setUp()
        for name in remover.ASSETS:
            with closing(sqlite3.connect(self.root / GL / f"{name}.db")) as db, db:
                db.execute("INSERT INTO m_asset_sound VALUES (?,?,?)", self.SHEET)
        self.stock = dump(self.root)

    def sheet_kept(self):
        for name in remover.ASSETS:
            with closing(sqlite3.connect(self.root / GL / f"{name}.db")) as db:
                self.assertEqual(db.execute("SELECT * FROM m_asset_sound WHERE sheet_name=?", (self.SHEET[0],))
                                 .fetchall(), [self.SHEET], name)

    def forget_records(self):
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute(f"DROP TABLE {ledger.INSTALLS}")
            db.execute(f"DROP TABLE {ledger.ORIGINS}")

    def test_an_original_row_listed_in_the_installed_catalog_is_recorded_as_found_and_kept(self):
        song = _with_stock_sheet(Song(93004))
        install(self.root, self.pack(song))
        with remover._open(self.root, write=False) as db:
            entry, = ledger.entries(db, 93004)
        claims = ledger.read_claims(entry)
        self.assertEqual(claims["foreign"][("asset_a_en.db", "m_asset_sound")], {("bgm_0002",)})
        self.assertEqual(claims["unverified"], {})
        review, _ = self.remove(93004)
        self.assertNotIn("bgm_0002", review["summary"]["rowKeys"]["asset_a_en"]["m_asset_sound"])
        self.sheet_kept()
        self.catalogs_equal_stock(userdata=True)

    def test_an_earlier_version_never_installed_here_decides_no_row(self):
        old = _with_stock_sheet(Song(93004))
        new = Song(93004, revision=2, variants={"timeline": "b"})
        install(self.root, self.pack(new, predecessors=[old]))
        review, _ = self.remove(93004)
        self.assertEqual(review["summary"]["rows"]["asset_a_en"]["m_asset_sound"], 2)
        self.sheet_kept()
        self.catalogs_equal_stock(userdata=True)

    def test_an_mv_file_that_names_the_installed_catalog_as_its_earlier_version_adds_no_row(self):
        song = Song(93004)
        install(self.root, self.pack(song))
        self.forget_records()
        folder = self.base / "mvsong"
        crafted = _with_stock_sheet(Song(93004, revision=2, variants={"timeline": "b"}))
        write_pack(folder / "0000-update.sifasmv", crafted, predecessors=[song])
        review, _ = self.remove(93004, pack_dirs=[folder])
        self.assertEqual((review["summary"]["source"], review["summary"]["installedDigest"]), ("pack", song.digest))
        self.sheet_kept()
        after = dump(self.root, userdata=False)
        for key, value in self.stock.items():
            if key[0] != "userdata.db" and key[1] != "m_asset_package":
                self.assertEqual(after[key], value, key)
        self.assertEqual(self.game_files(), [])

    def test_a_receipt_only_install_whose_own_catalog_lists_an_original_row_keeps_it(self):
        song = _with_stock_sheet(Song(93004))
        install(self.root, self.pack(song))
        self.forget_records()
        folder = self.base / "mvsong"
        write_pack(folder / "song.sifasmv", song)
        review, _ = self.remove(93004, pack_dirs=[folder])
        self.assertEqual(review["summary"]["source"], "pack")
        self.sheet_kept()
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM m_live WHERE live_id=93004").fetchone())

    def test_an_update_over_an_unrecorded_install_still_comes_out_completely(self):
        first = Song(93004, suit=True, jacket=True)
        install(self.root, self.pack(first))
        self.forget_records()
        second = Song(93004, revision=2, suit=True, jacket=True, variants={"timeline": "b"})
        install(self.root, self.pack(second, predecessors=[first]))
        with remover._open(self.root, write=False) as db:
            entry, = [item for item in ledger.entries(db, 93004) if item["state"] == "installed"]
        claims = ledger.read_claims(entry)
        # Rows the unrecorded first version added cannot be told from older data: they go only as MV data.
        self.assertIn((first.stage_model,), claims["unverified"][("asset_a_en.db", "stage")])
        self.assertEqual(claims["foreign"], {})
        review, _ = self.remove(93004)
        self.assertEqual(review["summary"]["source"], "record")
        after = dump(self.root, userdata=False)
        for key, value in self.stock.items():
            if key[0] == "userdata.db":
                continue
            if key[1] == "m_asset_package":
                # The header recorded at the update was the first version's, so the main package is recounted.
                value = [row if row[0] != "main" else ("main", listing(STOCK_MAIN_ROWS), 3) for row in value]
            self.assertEqual(after[key], value, key)
        self.assertEqual(self.game_files(), [])

    def test_an_original_dictionary_row_or_chart_constant_is_never_taken(self):
        song = Song(93004)
        delta = json.loads(song.catalog)
        # The song's chart points at an original chart constant that no other chart uses.
        entry = delta["catalogs"]["masterdata.db"]["m_live_difficulty"]
        entry["rows"][0][1][entry["columns"].index("difficulty_const_master_id")] = 1001999
        delta["catalogs"]["masterdata.db"].pop("m_live_difficulty_const")
        song.delta, song.catalog = delta, json.dumps(delta, sort_keys=True).encode()
        song.digest = sha256(song.catalog).hexdigest()
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute("INSERT INTO m_live_difficulty_const VALUES (1001999, 7)")
        self.stock = dump(self.root)
        install(self.root, self.pack(song))
        self.forget_records()
        self.remove(93004)  # derived: the song's own rows only
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db:
            self.assertEqual(db.execute("SELECT * FROM m_live_difficulty_const WHERE id=1001999").fetchall(),
                             [(1001999, 7)])
            self.assertIsNone(db.execute("SELECT 1 FROM m_live WHERE live_id=93004").fetchone())
        for name in DICTIONARIES:
            with closing(sqlite3.connect(self.root / GL / name)) as db:
                self.assertEqual(db.execute("SELECT id FROM m_dictionary ORDER BY 1").fetchall(), [("song_name_1001",)])

    def test_the_review_token_covers_which_rows_go_not_only_how_many(self):
        song = Song(93004)
        install(self.root, self.pack(song))
        review = remover.plan(self.root, 93004, pack_dirs=[])
        with patch.object(remover, "_key_text", lambda key: "other"):
            changed = remover.plan(self.root, 93004, pack_dirs=[])
        self.assertEqual(changed["summary"]["rows"], review["summary"]["rows"])
        self.assertNotEqual(changed["review_token"], review["review_token"])


class BeforeReceiptsTests(RemoveTestCase):
    """Songs an MV file installed before installs kept a receipt (the legacy 0540 installs)."""

    def forget_receipt(self):
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            for table in (ledger.INSTALLS, ledger.ORIGINS, remover.RECEIPTS):
                db.execute(f"DROP TABLE {table}")

    def test_the_songs_own_stage_identifies_it_and_it_is_removed_by_its_song_id(self):
        song = Song(93004, suit=True)
        install(self.root, self.pack(song))
        self.forget_receipt()
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db:
            self.assertTrue(manage.pack_installed(db, 93004))
            self.assertFalse(manage.pack_installed(db, 1001))
        self.assertEqual([(item["liveId"], item["kind"], item["recorded"]) for item in remover.list_installed(self.root)],
                         [(93004, "pack", False)])
        review, _ = self.remove(93004)
        self.assertEqual(review["summary"]["source"], "derived")
        after = dump(self.root, userdata=False)
        for key, value in self.stock.items():
            if key[0] != "userdata.db" and key[1] != "m_asset_package":
                self.assertEqual(after[key], value, key)
        self.assertEqual(self.game_files(), [])
        self.assertEqual(remover.list_installed(self.root), [])

    def test_a_known_older_version_in_the_mv_folder_is_matched_by_its_song_row(self):
        first = Song(93004, suit=True)
        install(self.root, self.pack(first))
        self.forget_receipt()
        folder = self.base / "mvsong"
        other = Song(93004, revision=2, variants={"timeline": "b"})
        write_pack(folder / "Other.sifasmv", other)
        write_pack(folder / "Song.sifasmv", first)
        legacy = patch.dict(remover.catalog_delta._LEGACY_RECEIPTS, {93004: {first.digest, other.digest}})
        legacy.start()
        self.addCleanup(legacy.stop)
        review = remover.plan(self.root, 93004, pack_dirs=[folder])["summary"]
        # Both catalogs are accepted versions, but only one holds the installed song row.
        self.assertEqual((review["source"], review["packFile"], review["installedDigest"]),
                         ("pack", "Song.sifasmv", first.digest))
        self.remove(93004, pack_dirs=[folder])
        after = dump(self.root, userdata=False)
        for key, value in self.stock.items():
            if key[0] != "userdata.db" and key[1] == "m_asset_package":
                # No original header was recorded before receipts: the main package is recounted.
                value = [row if row[0] != "main" else ("main", listing(STOCK_MAIN_ROWS), 3) for row in value]
            if key[0] != "userdata.db":
                self.assertEqual(after[key], value, key)


class IncompleteAndBlockedTests(RemoveTestCase):
    real_server_check = staticmethod(costume_management.assert_server_stopped)

    def test_an_install_that_stopped_before_its_catalog_commit_can_be_removed(self):
        song = Song(93004)
        real = mv_song_pack.apply_delta

        def stop(root, delta, **options):
            if not options.get("dry_run"):
                raise OSError("power lost")
            return real(root, delta, **options)

        with patch.object(mv_song_pack, "apply_delta", side_effect=stop), self.assertRaises(OSError):
            install(self.root, self.pack(song))
        self.assertTrue(self.game_files())
        self.assertEqual([item["kind"] for item in remover.list_installed(self.root)], ["incomplete"])
        review, _ = self.remove(93004)
        self.assertEqual((review["summary"]["kind"], review["summary"]["source"]), ("incomplete", "incomplete"))
        self.catalogs_equal_stock(userdata=True)
        self.assertEqual(self.game_files(), [])

    def test_blocked_and_out_of_date_reviews_change_nothing(self):
        song = Song(93004, suit=True)
        install(self.root, self.pack(song))
        before = dump(self.root)
        self.user("UPDATE u_member SET suit_master_id=? WHERE member_master_id=6", song.suit)
        self.user("DELETE FROM u_suit WHERE suit_master_id=?", HOME_SUITS[6])
        review = remover.plan(self.root, 93004, pack_dirs=[])
        self.assertEqual(review["blocked"], [remover.COSTUME_NOT_OWNED])
        with self.assertRaisesRegex(ValueError, "does not have the original costume"):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[])
        self.user("INSERT INTO u_suit VALUES (1, ?, 0)", HOME_SUITS[6])
        self.user("INSERT INTO u_start_live_request VALUES (1, ?)", song.difficulty)
        self.assertEqual(remover.plan(self.root, 93004, pack_dirs=[])["blocked"], [manage.BLOCK_LIVE])
        self.user("DELETE FROM u_start_live_request")
        with self.assertRaisesRegex(ValueError, "out of date"):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[])
        self.user("CREATE TABLE u_unknown(user_id INTEGER, costume_id INTEGER)")
        self.user("INSERT INTO u_unknown VALUES (1, ?)", song.suit)
        self.assertEqual(remover.plan(self.root, 93004, pack_dirs=[])["blocked"], [remover.COSTUME_UNKNOWN])
        self.user("DROP TABLE u_unknown")
        self.user("UPDATE u_member SET suit_master_id=? WHERE member_master_id=6", HOME_SUITS[6])
        after = dump(self.root)
        self.assertEqual({key: value for key, value in after.items() if key[0] != "userdata.db"},
                         {key: value for key, value in before.items() if key[0] != "userdata.db"})
        with patch.object(costume_management, "assert_server_stopped",
                          side_effect=costume_management.ManagementError("running")):
            review = remover.plan(self.root, 93004, pack_dirs=[])
            with self.assertRaisesRegex(ValueError, "Stop the game server"):
                remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[])

    def test_refusals_before_any_write(self):
        song = Song(93004)
        install(self.root, self.pack(song))
        self.user("INSERT INTO u_set_profile VALUES (1, ?, NULL)", song.difficulty)
        self.assertEqual(remover.plan(self.root, 93004, pack_dirs=[])["blocked"], [manage.BLOCK_SHOWCASE])
        self.user("DELETE FROM u_set_profile")
        before = self.database_bytes()
        review = remover.plan(self.root, 93004, pack_dirs=[])
        with self.assertRaisesRegex(ValueError, "GL"):
            remover.plan(self.root, 93004, region="jp", pack_dirs=[])
        with self.assertRaisesRegex(ValueError, "GL"):
            remover.remove(self.root, 93004, region="jp", review_token=review["review_token"], pack_dirs=[])
        with self.assertRaisesRegex(ValueError, "out of date"):
            remover.remove(self.root, 93004, review_token="0" * 64, pack_dirs=[])
        # The real server check: an app controller that reports a running server, or a server process.
        real_check = patch.object(costume_management, "assert_server_stopped", self.real_server_check)
        from adminui import serverctl

        class Running:
            def is_running(self):
                return True

        with real_check, patch.object(serverctl, "_controller", Running()):
            with self.assertRaisesRegex(ValueError, "Stop the game server"):
                remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[])
        proc = self.base / "proc"
        (proc / "4242").mkdir(parents=True)
        (proc / "4242/cmdline").write_bytes(b"/data/app/lib/libelichika.so\0serve\0")
        fake = lambda value, *rest: Path(proc) if str(value) == "/proc" else Path(value, *rest)
        with real_check, patch.object(serverctl, "_controller", None), \
                patch.object(costume_management, "Path", side_effect=fake):
            with self.assertRaisesRegex(ValueError, "Stop the game server"):
                remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[])
        # Another tool holds the maintenance guard.
        import threading
        held, release = threading.Event(), threading.Event()

        def hold():
            with database_maintenance.guard(self.root):
                held.set()
                release.wait(10)

        thread = threading.Thread(target=hold)
        thread.start()
        try:
            held.wait(10)
            with self.assertRaises(database_maintenance.BusyError):
                remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[])
        finally:
            release.set()
            thread.join()
        self.assertEqual(self.database_bytes(), before)
        self.assertEqual(self.backups(), [])

    def test_without_proc_or_app_the_process_list_decides(self):
        """macOS or Windows terminal (Developer Menu 14) with no /proc and no app controller."""
        import subprocess
        from adminui import serverctl

        install(self.root, self.pack(Song(93004)))
        review = remover.plan(self.root, 93004, pack_dirs=[])
        before = self.database_bytes()
        refuse = patch.object(costume_management, "assert_server_stopped",
                              side_effect=AssertionError("no /proc: the costume check cannot decide"))
        no_proc = patch.object(remover, "_PROC", str(self.base / "no-proc"))

        def listing_of(stdout, code=0):
            return patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], code, stdout, ""))

        cases = [
            (False, listing_of("/sbin/launchd\n/Users/me/sukusta/elichika\n/usr/bin/python3\n"), remover.STOP_SERVER),
            (False, listing_of("/Applications/Elichika.app/Contents/MacOS/Elichika\n"
                               "/Applications/Elichika.app/Contents/Resources/runtime/arm64/bin/elichika\n"),
             remover.STOP_SERVER),
            (True, listing_of('"ELICHIKA.EXE","4242","Console","1","9 K"\n'), remover.STOP_SERVER),
            (True, listing_of('"System","4","Services","0","1,234 K"\n"elichika.exe","4242","Console","1","9 K"\n'),
             remover.STOP_SERVER),
            (False, patch.object(subprocess, "run", side_effect=FileNotFoundError("ps")), remover.SERVER_UNKNOWN),
            (True, listing_of("", 1), remover.SERVER_UNKNOWN),
        ]
        for windows, listed, message in cases:
            with self.subTest(windows=windows, message=message), refuse, no_proc, listed, \
                    patch.object(remover, "_WINDOWS", windows), patch.object(serverctl, "_controller", None):
                with self.assertRaises(ValueError) as caught:
                    remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
                self.assertEqual(str(caught.exception), message)
        self.assertEqual(self.database_bytes(), before)
        self.assertEqual(self.backups(), [])
        with refuse, no_proc, patch.object(serverctl, "_controller", None), \
                listing_of("/sbin/launchd\n/Applications/Elichika Tools.app/Contents/MacOS/python3\n"
                           # The Mac app open with its server stopped: its own executable is not the server.
                           "/Applications/Elichika.app/Contents/MacOS/Elichika\n"):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        self.catalogs_equal_stock()
        self.assertIn(remover.SERVER_UNKNOWN, remover.MESSAGES)

    def test_a_locked_database_or_a_full_disk_is_a_message_and_changes_nothing(self):
        import errno
        import subprocess

        install(self.root, self.pack(Song(93004, suit=True)))
        before, files = dump(self.root), self.game_files()
        review = remover.plan(self.root, 93004, pack_dirs=[])
        token = review["review_token"]
        # A database editor keeps a read transaction open on one catalog: the removal cannot commit.
        holder = subprocess.Popen([sys.executable, "-I", "-c", (
            "import sqlite3, sys, time\n"
            "db = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
            "db.execute('BEGIN'); db.execute('SELECT count(*) FROM sqlite_master').fetchone()\n"
            "print('holding', flush=True); time.sleep(30)\n"), str(self.root / GL / "asset_i_zh.db")],
            stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "holding")
            with patch.object(remover, "_TIMEOUT", 0.2):
                with self.assertRaises(ValueError) as caught:
                    remover.remove(self.root, 93004, review_token=token, pack_dirs=[], log=None)
            self.assertEqual(str(caught.exception), remover.LOCKED)
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        self.assertEqual(dump(self.root), before)
        self.assertEqual(self.game_files(), files)
        self.assertEqual(self.backups(), [])
        failures = [
            (patch.object(manage, "_backup", side_effect=OSError(errno.ENOSPC, "No space left on device")),
             remover.NO_SPACE),
            (patch.object(remover, "_apply", side_effect=sqlite3.OperationalError("database or disk is full")),
             remover.NO_SPACE),
            (patch.object(remover, "_apply", side_effect=sqlite3.OperationalError("database is locked")),
             remover.LOCKED),
        ]
        for failure, message in failures:
            with self.subTest(message=message), failure:
                with self.assertRaises(ValueError) as caught:
                    remover.remove(self.root, 93004, review_token=token, pack_dirs=[], log=None)
                self.assertEqual(str(caught.exception), message)
        self.assertEqual(dump(self.root), before)
        self.assertEqual(self.backups(), [])
        with patch.object(remover, "_Rows", side_effect=sqlite3.OperationalError("database is locked")):
            for call in (lambda: remover.plan(self.root, 93004, pack_dirs=[]), lambda: remover.list_installed(self.root)):
                with self.assertRaises(ValueError) as caught:
                    call()
                self.assertEqual(str(caught.exception), remover.LOCKED)
        self.remove(93004)
        self.catalogs_equal_stock()

    def test_a_failure_after_the_deletes_rolls_everything_back_and_leaves_no_backup(self):
        song = Song(93004, suit=True)
        install(self.root, self.pack(song))
        self.user("INSERT INTO u_suit VALUES (1, ?, 0)", song.suit)
        before, files = dump(self.root), self.game_files()
        review = remover.plan(self.root, 93004, pack_dirs=[])
        real = remover._apply

        def apply_then_fail(db, details):
            real(db, details)
            self.assertIsNone(db.execute("SELECT 1 FROM main.m_live WHERE live_id=93004").fetchone())
            raise sqlite3.OperationalError("disk I/O error")

        with patch.object(remover, "_apply", side_effect=apply_then_fail), \
                self.assertRaises(ValueError) as caught:
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        # A storage error is a message, not SQLite's own text.
        self.assertEqual(str(caught.exception), remover.IO_ERROR)
        self.assertEqual(dump(self.root), before)
        self.assertEqual(self.game_files(), files)
        self.assertEqual([path for path in self.backups() if "packremove" in path], [])
        self.remove(93004)
        self.catalogs_equal_stock()

    def test_stock_and_mv_studio_songs_are_not_offered(self):
        for live_id in (1001, 93010, 0):
            with self.assertRaisesRegex(ValueError, "Select an MV installed"):
                remover.plan(self.root, live_id, pack_dirs=[])


class PackLookupTests(RemoveTestCase):
    """The review reads which rows name each MV file once per column; the answers must not change."""

    def test_reading_mv_file_use_once_gives_the_same_review_as_one_query_per_file(self):
        first, second = Song(93004, suit=True), Song(93005, stage_of=93004)
        install(self.root, self.pack(first))
        install(self.root, self.pack(second))
        upper = first.packs["timeline"].upper()
        for name in remover.ASSETS:
            with closing(sqlite3.connect(self.root / GL / f"{name}.db")) as db, db:
                # A case-blind column: the one-pass read must fall back to the per-file query.
                db.execute("CREATE TABLE m_case_blind(id INTEGER PRIMARY KEY, pack_name TEXT COLLATE NOCASE)")
                db.execute("INSERT INTO m_case_blind VALUES (1, ?)", (upper,))
        with patch.object(remover._Rows, "read_pack_names", lambda *args: None):
            per_file = {live_id: remover.plan(self.root, live_id) for live_id in (93004, 93005)}
        once = {live_id: remover.plan(self.root, live_id) for live_id in (93004, 93005)}
        self.assertEqual(once, per_file)
        self.assertIn(first.packs["timeline"], once[93004]["summary"]["packs"]["kept"])
        with remover._open(self.root, write=False) as db:
            rows = remover._Rows(db)
            rows.read_pack_names("asset_a_en", [*first.packs.values(), *second.packs.values()])
            self.assertIsNone(rows.naming("asset_a_en", "m_case_blind", "pack_name", first.packs["timeline"]))
            self.assertEqual(rows.naming("asset_a_en", "m_asset_package_mapping", "pack_name", first.packs["sabi_acb"]),
                             [(("main", first.packs["sabi_acb"]), "main")])
            for pack in {*first.packs.values(), *second.packs.values()}:
                for main_too in (True, False):
                    with patch.object(rows, "naming", lambda *args: None):
                        expected = remover._pack_used(rows, "asset_a_en", pack, main_too=main_too)
                    self.assertEqual(remover._pack_used(rows, "asset_a_en", pack, main_too=main_too), expected,
                                     (pack, main_too))


class RecoveryTests(RemoveTestCase):
    def interrupted(self, song, *, after_commit):
        install(self.root, self.pack(song))
        review = remover.plan(self.root, 93004, pack_dirs=[])
        target = "_finish" if after_commit else "_pending_add"
        with patch.object(remover, target, side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)

    def pending(self):
        return [(entry["liveId"], entry["valid"]) for entry in remover._pending(self.root)]

    def test_a_removal_that_stopped_after_its_commit_is_finished_before_the_next_install(self):
        song = Song(93004)
        self.interrupted(song, after_commit=True)
        self.assertEqual(self.pending(), [(93004, True)])
        self.assertTrue((self.root / "static" / song.packs["timeline"]).exists())
        self.assertTrue((self.root / f"assets/stages/{song.difficulty}.json").exists())
        other = Song(93005)
        install(self.root, self.pack(other))
        self.assertFalse((self.root / "static" / song.packs["timeline"]).exists())
        self.assertFalse((self.root / f"assets/stages/{song.difficulty}.json").exists())
        self.assertEqual([item["liveId"] for item in remover.list_installed(self.root)], [93005])
        self.assertEqual(self.pending(), [])
        self.remove(93005)
        self.catalogs_equal_stock(userdata=True)
        self.assertEqual(self.game_files(), [])

    def test_a_removal_that_never_committed_leaves_the_song_and_no_backup(self):
        song = Song(93004)
        self.interrupted(song, after_commit=False)
        self.assertEqual([item["liveId"] for item in remover.list_installed(self.root)], [93004])
        self.assertTrue((self.root / "static" / song.packs["timeline"]).exists())
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.backups(), [])
        self.remove(93004)
        self.catalogs_equal_stock()

    def test_a_clean_up_that_failed_is_retried_until_it_is_done(self):
        song, other = Song(93004), Song(93005)
        install(self.root, self.pack(song, review=True))
        install(self.root, self.pack(other))
        chart = self.root / f"assets/stages/{song.difficulty}.json"
        real_unlink = Path.unlink

        def unlink(path, missing_ok=False):
            if path == chart:
                raise PermissionError("locked")
            return real_unlink(path, missing_ok=missing_ok)

        def move(source, target):
            raise OSError(28, "No space left on device")

        with patch.object(Path, "unlink", unlink), patch.object(manage, "_move_file", move):
            _, result = self.remove(93004)
        self.assertEqual(result["warnings"], [remover.CLEANUP_PENDING])
        self.assertTrue(chart.is_file())
        self.assertTrue((self.root / "static" / song.packs["timeline"]).is_file())
        self.assertEqual(self.pending(), [(93004, True)])
        # The next removal finishes it first; nothing of the first song is left.
        self.remove(93005)
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.game_files(), [])
        self.catalogs_equal_stock(userdata=True)

    def test_a_locked_database_while_finishing_a_clean_up_is_a_warning_not_an_error(self):
        song, other = Song(93004), Song(93005)
        install(self.root, self.pack(song, review=True))
        install(self.root, self.pack(other))
        real_unlink = Path.unlink
        chart = self.root / f"assets/stages/{song.difficulty}.json"

        def unlink(path, missing_ok=False):
            if path == chart:
                raise PermissionError("locked")
            return real_unlink(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", unlink):
            self.remove(93004)
        self.assertEqual(self.pending(), [(93004, True)])

        def locked(root, name):
            raise sqlite3.OperationalError("database is locked")

        # Finishing that clean-up on its own while another program holds masterdata: no raw sqlite error.
        with patch.object(remover, "_pending_done", locked):
            _, result = self.remove(93004)
        self.assertTrue(result["cleanup"])
        self.assertEqual(result["warnings"], [remover.CLEANUP_PENDING])
        self.assertFalse(chart.exists())
        self.assertEqual(self.pending(), [(93004, True)])
        # The next removal forgets the finished entry.
        self.remove(93005)
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.game_files(), [])
        self.catalogs_equal_stock(userdata=True)

    def test_a_song_installed_again_keeps_its_files_when_an_old_clean_up_finishes(self):
        song = Song(93004)
        pack = self.pack(song)
        self.interrupted(song, after_commit=True)
        with patch.object(mv_song_pack, "_recover_removals", lambda root: None):
            install(self.root, pack)
        files = self.game_files()
        with database_maintenance.guard(self.root):
            self.assertEqual(remover.recover_interrupted(self.root, log=None), [93004])
        self.assertEqual(self.game_files(), files)
        self.assertEqual(self.pending(), [])
        self.remove(93004)
        self.catalogs_equal_stock()

    def test_nothing_in_the_backup_folder_or_outside_the_song_is_ever_deleted_by_recovery(self):
        song = Song(93004)
        install(self.root, self.pack(song))
        victim = self.base / "outside" / "victim.bin"
        victim.parent.mkdir()
        victim.write_bytes(b"keep me")
        master = self.root / GL / "masterdata.db"
        targets = [victim, master, self.root / "userdata.db", self.root / f"assets/stages/{song.difficulty}.json"]
        listed = [{"path": str(path) if path == victim else str(path.relative_to(self.root)),
                   "bytes": path.stat().st_size, "sha256": sha256(path.read_bytes()).hexdigest()} for path in targets]
        # A planted state file of the old layout in a backup-shaped folder: ignored.
        folder = manage._backup_root(self.root) / "2026-12-01_00-00-00_mv-studio-packremove-93999"
        folder.mkdir(parents=True)
        (folder / ".mv-remove.json").write_text(json.dumps({"format": 1, "state": "committed", "liveId": 93999,
                                                            "name": folder.name, "files": listed, "packs": []}))
        (folder / ".mv-remove.json.partial").symlink_to(self.root / "userdata.db")
        files = [path for path in targets if path != master]
        before, rows = {path: path.read_bytes() for path in files}, dump(self.root)
        with database_maintenance.guard(self.root):
            self.assertEqual(remover.recover_interrupted(self.root, log=None), [])
        # Entries in masterdata that name another song's or any game file are never acted on.
        with closing(sqlite3.connect(master)) as db, db:
            remover._pending_add(db, "2026-12-01_00-00-00_mv-studio-packremove-93004", 93004, listed,
                                 [song.packs["timeline"]])
            remover._pending_add(db, "2026-12-01_00-00-01_mv-studio-packremove-93005", 93004, listed[3:], [])
        self.assertEqual(self.pending(), [(93004, False), (93004, False)])
        with database_maintenance.guard(self.root):
            self.assertEqual(remover.recover_interrupted(self.root, log=None), [])
        self.assertEqual({path: path.read_bytes() for path in files}, before)
        self.assertEqual(dump(self.root), rows)
        self.assertTrue((self.root / "static" / song.packs["timeline"]).is_file())
        self.assertEqual(self.pending(), [])
        self.assertEqual([item["liveId"] for item in remover.list_installed(self.root)], [93004])

    def test_a_backup_that_stopped_halfway_is_never_listed_or_kept(self):
        song = Song(93004)
        install(self.root, self.pack(song))
        review = remover.plan(self.root, 93004, pack_dirs=[])
        real_store, stored = manage._store, []

        def store(source, target, frame):
            stored.append(target)
            if len(stored) == 4:
                raise KeyboardInterrupt  # killed while copying the fourth file
            return real_store(source, target, frame)

        with patch.object(manage, "_store", store), patch.object(shutil, "rmtree"), \
                self.assertRaises(KeyboardInterrupt):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        root = manage._backup_root(self.root)
        partial, = [path.name for path in root.iterdir()]
        self.assertTrue(partial.startswith(".") and partial.endswith(".partial"), partial)
        import database_restore
        with patch.dict("os.environ", {"SUKUSTA_BACKUP_ROOT": str(root)}):
            self.assertEqual(database_restore.list_backup_folders(), [])
        self.assertEqual(manage.prune_mv_studio_backups(self.root, keep=0), [])
        _, result = self.remove(93004)
        self.assertEqual([path.name for path in root.iterdir()], [Path(result["backup"]).name])
        self.catalogs_equal_stock()

    def test_free_space_counts_mv_file_copies_onto_another_file_system(self):
        from types import SimpleNamespace

        folder = manage._backup_root(self.root)
        folder.mkdir(parents=True)
        device = folder.stat().st_dev

        class Pack:
            name = "mvstudio_0000000000000000_000000000000"

            def __init__(self, dev):
                self.dev = dev

            def stat(self):
                return SimpleNamespace(st_dev=self.dev, st_size=1 << 30)

        base = sum(path.stat().st_size for path in (self.root / GL).glob("*.db")) + \
            (self.root / "userdata.db").stat().st_size
        usage = SimpleNamespace(total=1 << 40, used=0, free=base + (16 << 20) + (512 << 20))
        with patch.object(shutil, "disk_usage", return_value=usage):
            remover._free_space(self.root, folder, [], [Pack(device)])
            with self.assertRaisesRegex(ValueError, "not enough free space"):
                remover._free_space(self.root, folder, [], [Pack(device + 1)])

    def test_every_kept_backup_restores_the_stage_review_files_another_removal_deleted(self):
        older, newer = Song(93004), Song(93005)
        install(self.root, self.pack(older, review=True))
        install(self.root, self.pack(newer, review=True))
        snapshot = dump(self.root)
        files = self.game_files()
        review_file = next(path for path in files if path.startswith("native-stage-review/9300401/"))
        _, first = self.remove(93005)
        _, second = self.remove(93004)
        self.assertEqual(self.game_files(), [])
        # The first backup was taken while 93004 was installed: it now holds 93004's review file too.
        self.assertEqual(self.backed_up(first["backup"], review_file), self.backed_up(second["backup"], review_file))
        import database_restore
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            with patch("builtins.print"):
                outcome = database_restore.restore_from_backup(first["backup"])
        finally:
            os.chdir(cwd)
        self.assertEqual(outcome["failed"], [])
        self.assertEqual(dump(self.root), snapshot)
        self.assertEqual(self.game_files(), files)
        import mv_song_stage_review
        self.assertIsNotNone(mv_song_stage_review.read_installed(self.root, 93004, older.asset, older.packs["stage"],
                                                                 older.packs["timeline"]))

    def test_reinstall_after_removal_and_backup_restore_bring_the_song_back(self):
        song = Song(93004, jacket=True)
        pack = self.pack(song, review=True)
        install(self.root, pack)
        installed = dump(self.root)
        files = self.game_files()
        _, result = self.remove(93004)
        install(self.root, pack)

        def same_install(rows):  # only the record's time differs
            return {key: [row[:-1] if key[1] == ledger.INSTALLS else row for row in value]
                    for key, value in rows.items() if key[0] != "userdata.db"}

        self.assertEqual(same_install(dump(self.root)), same_install(installed))
        self.assertEqual(self.game_files(), files)
        self.remove(93004)
        self.catalogs_equal_stock()
        import database_restore
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            with patch("builtins.print"):
                outcome = database_restore.restore_from_backup(result["backup"])
        finally:
            os.chdir(cwd)
        self.assertEqual(outcome["failed"], [])
        self.assertEqual(dump(self.root), installed)
        self.assertEqual(self.game_files(), files)
        self.assertEqual([item["liveId"] for item in remover.list_installed(self.root)], [93004])



class SavedDeckTests(RemoveTestCase):
    """Costumes saved inside player JSON: the Go server keeps last-play decks as a flat [card, suit, ...]."""

    def setUp(self):
        super().setUp()
        self.user("ALTER TABLE u_last_play_live_difficulty_deck ADD COLUMN card_with_suit_dict TEXT")
        self.user("ALTER TABLE u_last_play_live_difficulty_deck ADD COLUMN squad_dict TEXT")
        self.song = Song(93004, suit=True)
        install(self.root, self.pack(self.song))

    def last_play(self, difficulty, value, user=1):
        self.user("INSERT INTO u_last_play_live_difficulty_deck (user_id, live_difficulty_id, card_with_suit_dict, "
                  "squad_dict) VALUES (?,?,?,?)", user, difficulty, value, '[1,{"card_master_ids":[200061001]}]')

    def test_a_last_played_deck_of_another_song_gets_the_original_costume_back(self):
        suit, home = self.song.suit, HOME_SUITS[6]
        self.last_play(1001101, f"[200011001,100011001,200061001,{suit}]")
        self.last_play(1001102, f"[200061001,{suit}]".encode())
        self.last_play(self.song.difficulty, f"[200061001,{suit}]")  # the song's own: deleted with it
        review, _ = self.remove(93004)
        self.assertEqual(review["summary"]["costumes"], [
            {"table": "u_last_play_live_difficulty_deck", "from": suit, "to": home, "count": 2}])
        self.assertEqual(review["summary"]["users"], {"u_last_play_live_difficulty_deck": 1})
        self.assertEqual(self.user("SELECT live_difficulty_id, typeof(card_with_suit_dict), card_with_suit_dict, "
                                   "squad_dict FROM u_last_play_live_difficulty_deck ORDER BY 1"), [
            (1001101, "text", f"[200011001,100011001,200061001,{home}]", '[1,{"card_master_ids":[200061001]}]'),
            (1001102, "blob", f"[200061001,{home}]".encode(), '[1,{"card_master_ids":[200061001]}]')])
        self.catalogs_equal_stock()

    def test_the_review_covers_the_saved_deck_and_unreadable_ones_block(self):
        suit = self.song.suit
        self.last_play(1001101, f"[200061001,{suit}]")
        review = remover.plan(self.root, 93004, pack_dirs=[])
        self.assertEqual(review["blocked"], [])
        self.user("UPDATE u_last_play_live_difficulty_deck SET card_with_suit_dict=? WHERE live_difficulty_id=1001101",
                  f"[200061001, {suit}]")
        with self.assertRaisesRegex(ValueError, "out of date"):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        before = dump(self.root)
        cases = [
            (f"[200011001,{suit}]", remover.COSTUME_UNKNOWN),  # a card of another member wears it
            (f'{{"200061001":{suit}}}', remover.COSTUME_UNKNOWN),  # not the Go layout
            (f"[200061001,\"{suit}\"]", remover.COSTUME_UNKNOWN),
        ]
        for value, reason in cases:
            with self.subTest(value=value):
                self.user("UPDATE u_last_play_live_difficulty_deck SET card_with_suit_dict=? "
                          "WHERE live_difficulty_id=1001101", value)
                self.assertEqual(remover.plan(self.root, 93004, pack_dirs=[])["blocked"], [reason])
        self.user("UPDATE u_last_play_live_difficulty_deck SET card_with_suit_dict=? WHERE live_difficulty_id=1001101",
                  "[200061001,100061001]")
        # Another JSON value with the costume under a suit key: Remove MV cannot change it.
        self.user("CREATE TABLE u_scene(user_id INTEGER, formation TEXT, note TEXT)")
        self.user("INSERT INTO u_scene VALUES (1, ?, ?)",
                  json.dumps({"actors": [{"member_master_id": 6, "suit_master_id": suit}]}), f"id {suit}")
        self.assertEqual(remover.plan(self.root, 93004, pack_dirs=[])["blocked"], [remover.COSTUME_UNKNOWN])
        # The same number outside a suit or costume key is not a costume.
        self.user("UPDATE u_scene SET formation=?", json.dumps({"actors": [{"member_master_id": 6, "pose": suit}]}))
        self.assertEqual(remover.plan(self.root, 93004, pack_dirs=[])["blocked"], [])
        self.user("DROP TABLE u_scene")
        self.assertEqual({key: value for key, value in dump(self.root).items() if key[0] != "userdata.db"},
                         {key: value for key, value in before.items() if key[0] != "userdata.db"})

    def test_without_the_original_costume_the_saved_deck_blocks(self):
        self.user("DELETE FROM u_suit WHERE suit_master_id=?", HOME_SUITS[6])
        self.user("DELETE FROM u_suit WHERE suit_master_id=?", STAGE_SUIT)
        self.last_play(1001101, f"[200061001,{self.song.suit}]")
        self.assertEqual(remover.plan(self.root, 93004, pack_dirs=[])["blocked"], [remover.COSTUME_NOT_OWNED])


_KILL_IN_TRANSACTION = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
import costume_management
import mv_song_remove as remover
costume_management.assert_server_stopped = lambda: None
real = remover._apply

def apply(db, details):
    # A small page cache makes SQLite write changed pages into the catalogs before the commit.
    for schema in ("main", "userdata", *remover.ASSETS, *remover.DICTIONARIES):
        db.execute(f"PRAGMA {schema}.cache_size=1")
    real(db, details)
    os._exit(9)

remover._apply = apply
remover.remove(sys.argv[2], int(sys.argv[3]), review_token=sys.argv[4], pack_dirs=[], log=None)
"""


class InterruptedTransactionTests(RemoveTestCase):
    """A removal killed inside its transaction leaves hot journals; nothing may then fail or read torn data."""

    def hot_journals(self):
        import database_backup

        return [path.name for path in remover._databases(self.root) if database_backup.has_journal(path)]

    def kill_inside(self, live_id):
        import subprocess

        review = remover.plan(self.root, live_id, pack_dirs=[])
        child = subprocess.run([sys.executable, "-I", "-B", "-c", _KILL_IN_TRANSACTION,
                                str(Path(remover.__file__).resolve().parent), str(self.root), str(live_id),
                                review["review_token"]], capture_output=True, text=True, env=dict(os.environ),
                               cwd=str(self.base))
        self.assertEqual(child.returncode, 9, child.stderr)
        journals = self.hot_journals()
        self.assertTrue(journals)
        # As the verifier saw it: a read-only open cannot roll the journals back.
        with self.assertRaises(sqlite3.OperationalError):
            with closing(sqlite3.connect((self.root / GL / "masterdata.db").as_uri() + "?mode=ro", uri=True)) as db:
                for name in remover._databases(self.root):
                    db.execute("ATTACH DATABASE ? AS x", (name.as_uri() + "?mode=ro",))
                    db.execute("SELECT count(*) FROM x.sqlite_schema").fetchone()
                    db.execute("DETACH DATABASE x")
        return journals

    def test_list_review_and_removal_work_after_a_kill_inside_the_transaction(self):
        song = Song(93004, suit=True, jacket=True)
        install(self.root, self.pack(song, review=True))
        self.user("INSERT INTO u_suit VALUES (1, ?, 0)", song.suit)
        installed, files = dump(self.root), self.game_files()
        self.kill_inside(93004)
        self.assertEqual([(item["liveId"], item["kind"]) for item in remover.list_installed(self.root)],
                         [(93004, "pack")])
        self.assertEqual(self.hot_journals(), [])
        self.assertEqual(dump(self.root), installed)
        self.assertEqual(self.game_files(), files)
        import database_restore
        root = manage._backup_root(self.root)
        staged, = [path.name for path in root.iterdir()]
        self.assertTrue(staged.startswith(".") and staged.endswith(".staged"), staged)
        with patch.dict("os.environ", {"SUKUSTA_BACKUP_ROOT": str(root)}):
            self.assertEqual(database_restore.list_backup_folders(), [])
        self.assertEqual(manage.prune_mv_studio_backups(self.root, keep=0), [])
        _, result = self.remove(93004)
        self.assertEqual([path.name for path in root.iterdir()], [Path(result["backup"]).name])
        self.catalogs_equal_stock()
        self.assertEqual(self.game_files(), [])

    def test_restoring_a_backup_over_a_killed_removal_is_intact(self):
        import database_restore

        first, second = Song(93005), Song(93004, suit=True)
        install(self.root, self.pack(first))
        with_first = dump(self.root)
        _, earlier = self.remove(93005)
        install(self.root, self.pack(second))
        installed = dump(self.root)
        self.kill_inside(93004)
        cwd = os.getcwd()
        os.chdir(self.root)
        try:
            with patch("builtins.print"):
                outcome = database_restore.restore_from_backup(earlier["backup"])
                self.assertEqual(outcome["failed"], [])
                self.assertEqual(sorted(path.name for path in self.root.rglob("*-journal")), [])
                for path in remover._databases(self.root):
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",), path)
                self.assertEqual(dump(self.root), with_first)
                # The pre-restore backup holds the state the killed removal rolled back to, not torn files.
                database_restore.restore_from_backup(outcome["pre_backup_path"])
        finally:
            os.chdir(cwd)
        self.assertEqual(dump(self.root), installed)
        self.assertEqual([item["liveId"] for item in remover.list_installed(self.root)], [93004])

    def test_read_only_and_storage_errors_are_messages(self):
        install(self.root, self.pack(Song(93004)))
        cases = [("attempt to write a readonly database", remover.READ_ONLY), ("disk I/O error", remover.IO_ERROR)]
        for text, message in cases:
            with self.subTest(text=text), patch.object(remover, "_Rows", side_effect=sqlite3.OperationalError(text)):
                for call in (lambda: remover.plan(self.root, 93004, pack_dirs=[]),
                             lambda: remover.list_installed(self.root)):
                    with self.assertRaises(ValueError) as caught:
                        call()
                    self.assertEqual(str(caught.exception), message)


class UnfinishedCleanUpTests(RemoveTestCase):
    """A removal stopped after its commit stays listed until its clean-up is finished."""

    def test_a_clean_up_left_by_a_killed_removal_is_listed_and_finished_on_its_own(self):
        song = Song(93004, jacket=True)
        install(self.root, self.pack(song, review=True))
        review = remover.plan(self.root, 93004, pack_dirs=[])
        with patch.object(remover, "_finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        self.assertEqual({key: value for key, value in dump(self.root).items() if key[1] != remover.PENDING},
                         self.stock)
        left = self.game_files()
        self.assertTrue(left)
        # No MV is installed any more, yet the removed one is offered so its files can go.
        self.assertEqual(remover.list_installed(self.root), [
            {"liveId": 93004, "title": "Test MV", "kind": "cleanup", "revision": None, "packFile": None,
             "recorded": False}])
        cleanup = remover.plan(self.root, 93004, pack_dirs=[])
        summary = cleanup["summary"]
        self.assertEqual((summary["kind"], cleanup["blocked"], summary["rows"]), ("cleanup", [], {}))
        self.assertEqual(sorted(summary["packs"]["move"]), sorted(song.packs.values()))
        self.assertEqual(sorted(item["path"] for item in summary["files"]),
                         sorted(path for path in left if not path.startswith("static/")))
        with self.assertRaisesRegex(ValueError, "out of date"):
            remover.remove(self.root, 93004, review_token="0" * 64, pack_dirs=[], log=None)
        result = remover.remove(self.root, 93004, review_token=cleanup["review_token"], pack_dirs=[], log=None)
        self.assertEqual((result["removed"], result["cleanup"], result["warnings"]), (True, True, []))
        self.assertEqual(self.game_files(), [])
        self.assertEqual(remover.list_installed(self.root), [])
        self.assertEqual(remover._pending(self.root), [])
        backup = Path(result["backup"])
        self.assertEqual(sorted(path.name for path in (backup / "static").iterdir()), sorted(song.packs.values()))
        with self.assertRaisesRegex(ValueError, "Select an MV installed"):
            remover.plan(self.root, 93004, pack_dirs=[])
        self.catalogs_equal_stock(userdata=True)

    def test_a_removal_killed_before_its_backup_got_its_name_keeps_the_backup(self):
        song = Song(93004)
        install(self.root, self.pack(song))
        review = remover.plan(self.root, 93004, pack_dirs=[])
        with patch.object(remover, "_publish_backup", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        root = manage._backup_root(self.root)
        staged, = [path.name for path in root.iterdir()]
        self.assertTrue(staged.endswith(".staged"))
        name = remover._pending(self.root)[0]["name"]
        install(self.root, self.pack(Song(93005)))  # its recovery names the backup and cleans up
        self.assertEqual([path.name for path in root.iterdir()], [name])
        self.assertEqual(sorted(path.name for path in (root / name / "static").iterdir()), sorted(song.packs.values()))
        self.assertEqual(remover._pending(self.root), [])

    def test_the_command_line_lists_it_and_ctrl_c_is_a_message(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout

        install(self.root, self.pack(Song(93004)))
        review = remover.plan(self.root, 93004, pack_dirs=[])
        with patch.object(remover, "_finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(remover.main(["--root", str(self.root), "--list"]), 0)
        self.assertIn("93004  Test MV  (removed; its files are not all cleaned up yet)", out.getvalue())
        with redirect_stdout(out), redirect_stderr(err), patch.object(remover, "remove", side_effect=KeyboardInterrupt):
            self.assertEqual(remover.main(["--root", str(self.root), "--remove", "93004", "--token", "0" * 64]), 130)
        self.assertIn("Stopped.", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())


class ListingTests(RemoveTestCase):
    def test_only_what_the_review_accepts_is_listed(self):
        install(self.root, self.pack(Song(93004)))
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            columns = [row[1] for row in db.execute(f"PRAGMA table_info({remover.RECEIPTS})")]
            row = db.execute(f"SELECT * FROM {remover.RECEIPTS} WHERE live_id=93004").fetchone()
            for live_id in (1001, 93010):  # a stock song, and a receipt with nothing behind it
                db.execute(f"INSERT INTO {remover.RECEIPTS} VALUES ({','.join('?' * len(columns))})",
                           [live_id if column == "live_id" else value for column, value in zip(columns, row)])
        self.assertEqual([item["liveId"] for item in remover.list_installed(self.root)], [93004])
        for live_id in (1001, 93010):
            with self.assertRaisesRegex(ValueError, "Select an MV installed"):
                remover.plan(self.root, live_id, pack_dirs=[])

    def test_the_review_lists_masterdata_first_and_names_costumes(self):
        song = Song(93004, suit=True)
        install(self.root, self.pack(song))
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute("UPDATE m_suit SET name='k.suit_name_100061001' WHERE id=?", (HOME_SUITS[6],))
        for name, text in (("dictionary_en_k.db", "Uniform"), ("dictionary_ko_k.db", "교복")):
            with closing(sqlite3.connect(self.root / GL / name)) as db, db:
                db.execute("INSERT INTO m_dictionary VALUES ('suit_name_100061001', ?)", (text,))
        self.user("UPDATE u_member SET suit_master_id=? WHERE member_master_id=6", song.suit)
        summary = remover.plan(self.root, 93004, pack_dirs=[])["summary"]
        self.assertEqual(list(summary["rows"])[0], "masterdata")
        self.assertEqual(summary["suitNames"][str(HOME_SUITS[6])], {"en": "Uniform", "ko": "교복"})
        self.assertIn(str(song.suit), summary["suitNames"])


if __name__ == "__main__":
    unittest.main()
