"""Run the fresh-song installer against the original private 0540 ZIP if supplied."""

from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import database_maintenance
import mv_studio_manage
from mv_song_catalog_delta import (SCHEMA, _attach_mv_decks, _repair_mv_deck_costumes, _retired_deck_costumes,
                                   apply_delta, validate_delta)
from mv_song_pack import install_package


_ZIP = os.getenv("ELICHIKA_TEST_MV_REGISTRATION_ZIP")
_BASE = os.getenv("ELICHIKA_TEST_MV_REGISTRATION_ROOT")
_OTHER_PACK = "mvstudio_0000000000000000_000000000000"


class SavedMVDeckCostumeTests(unittest.TestCase):
    def test_retired_costume_repair_changes_every_mv_deck_of_the_member(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            live, old, stock = 93001, 1000930011, 400063008
            prev = {"m_suit": [{"id": old}], "m_live_member_mapping": [
                {"position": 1, "member_master_id": 6, "suit_master_id": old}]}
            current = {"m_live_member_mapping": [
                {"position": 1, "member_master_id": 6, "suit_master_id": stock}]}
            changes = _retired_deck_costumes(current, {"history": ({}, {"masterdata.db": prev}, {})})
            self.assertEqual(changes, [(old, 6, stock)])
            players, catalog = root / "userdata.db", root / "masterdata.db"
            # Another song's deck (row 5) is repaired too: the retired costume is gone from every song.
            unchanged = [(1, live, "6", str(old)), (2, live, b"6", str(old).encode("ascii")),
                         (3, live, "6", "300601"), (4, live, "9", str(old)),
                         (5, 93002, "6", str(old))]
            expected = [(1, live, "6", str(stock)), (2, live, b"6", str(stock).encode("ascii")), *unchanged[2:4],
                        (5, 93002, "6", str(stock))]
            with closing(sqlite3.connect(players)) as db, db:
                for table in ("u_live_mv_deck", "u_live_mv_deck_custom"):
                    db.execute(f"CREATE TABLE {table} (user_id INTEGER, live_master_id INTEGER, "
                               "member_master_id_1 TEXT, suit_master_id_1 TEXT, PRIMARY KEY(user_id,live_master_id))")
                    db.executemany(f"INSERT INTO {table} VALUES (?,?,?,?)", unchanged)
            with closing(sqlite3.connect(catalog.as_uri(), uri=True)) as db:
                db.execute("CREATE TABLE m_suit (id INTEGER PRIMARY KEY, member_m_id INTEGER)")
                db.execute("INSERT INTO m_suit VALUES (?, 6)", (stock,))
                db.commit()
                tables = _attach_mv_decks(db, root)
                db.execute("BEGIN IMMEDIATE")
                self.assertEqual(_repair_mv_deck_costumes(db, live, tables, changes), 6)
                db.rollback()
                for table in tables:
                    self.assertEqual(db.execute(f"SELECT * FROM mv_userdata.{table} ORDER BY user_id").fetchall(),
                                     unchanged)
                with db:
                    self.assertEqual(_repair_mv_deck_costumes(db, live, tables, changes), 6)
                for table in tables:
                    self.assertEqual(db.execute(f"SELECT * FROM mv_userdata.{table} ORDER BY user_id").fetchall(),
                                     expected)
                self.assertEqual(_repair_mv_deck_costumes(db, live, tables, changes), 0)

    def _player_root(self, directory, live, old, stock, first, card):
        """A catalog and a Go-format player database where players 1 and 2 saved the retired costume."""
        root = Path(directory)
        member = ", ".join(f"member_master_id_{i} TEXT" for i in range(1, 13))
        suit = ", ".join(f"suit_master_id_{i} TEXT" for i in range(1, 13))
        cards = ", ".join(f"card_master_id_{i} TEXT, suit_master_id_{i} TEXT" for i in range(1, 10))
        with closing(sqlite3.connect(root / "userdata.db")) as db, db:
            for table in ("u_live_mv_deck", "u_live_mv_deck_custom"):
                db.execute(f"CREATE TABLE {table} (user_id INTEGER, live_master_id INTEGER, {member}, {suit}, "
                           "PRIMARY KEY(user_id, live_master_id))")
            db.execute(f"CREATE TABLE u_live_deck (user_id INTEGER, user_live_deck_id INTEGER, {cards}, "
                       "PRIMARY KEY(user_id, user_live_deck_id))")
            db.execute("CREATE TABLE u_member (user_id INTEGER, member_master_id INTEGER, suit_master_id INTEGER, "
                       "PRIMARY KEY(user_id, member_master_id))")
            db.execute("CREATE TABLE u_last_play_live_difficulty_deck (user_id INTEGER, live_difficulty_id INTEGER, "
                       "card_with_suit_dict TEXT, PRIMARY KEY(user_id, live_difficulty_id))")
            db.execute("CREATE TABLE u_suit (user_id INTEGER, suit_master_id INTEGER, PRIMARY KEY(user_id, suit_master_id))")
            for user in (1, 2):
                db.execute("INSERT INTO u_live_mv_deck (user_id, live_master_id, member_master_id_3, suit_master_id_3) "
                           "VALUES (?,?,?,?)", (user, 1001, "6", str(old)))
                db.execute("INSERT INTO u_live_deck (user_id, user_live_deck_id, card_master_id_2, suit_master_id_2, "
                           "card_master_id_4, suit_master_id_4) VALUES (?,1,?,?,?,?)",
                           (user, str(card), str(old), "100011001", "100011001"))
                db.execute("INSERT INTO u_member VALUES (?,6,?)", (user, old))
                db.execute("INSERT INTO u_last_play_live_difficulty_deck VALUES (?,?,?)",
                           (user, 10011301, json.dumps([card, old, 100011001, 100011001], separators=(",", ":"))))
                db.execute("INSERT INTO u_suit VALUES (?,?)", (user, old))
            db.executemany("INSERT INTO u_suit VALUES (?,?)", [(1, stock), (2, first)])
        with closing(sqlite3.connect(root / "masterdata.db")) as db, db:
            db.execute("CREATE TABLE m_suit (id INTEGER PRIMARY KEY, member_m_id INTEGER)")
            db.executemany("INSERT INTO m_suit VALUES (?, 6)", [(stock,), (first,)])
            db.execute("CREATE TABLE m_member_init (member_m_id INTEGER PRIMARY KEY, suit_m_id INTEGER)")
            db.execute("INSERT INTO m_member_init VALUES (6, ?)", (first,))
            db.execute("CREATE TABLE m_card (id INTEGER PRIMARY KEY, member_m_id INTEGER)")
            db.executemany("INSERT INTO m_card VALUES (?,?)", [(card, 6), (100011001, 1)])
        return root

    def test_retired_costume_repair_covers_every_saved_costume_and_ownership(self):
        live, old, stock, first, card = 93001, 1000930011, 400063008, 100061001, 100062001
        changes = [(old, 6, stock)]
        with TemporaryDirectory() as directory:
            root = self._player_root(directory, live, old, stock, first, card)
            with closing(sqlite3.connect((root / "masterdata.db").as_uri(), uri=True)) as db:
                tables = _attach_mv_decks(db, root)
                self.assertEqual(set(tables), {"u_live_mv_deck", "u_live_mv_deck_custom", "u_live_deck", "u_member",
                                               "u_last_play_live_difficulty_deck", "u_suit"})
                with db:
                    # 2 players x (MV deck, live deck, HOME, last-play pair, ownership)
                    self.assertEqual(_repair_mv_deck_costumes(db, live, tables, changes), 10)
                # Player 1 owns the original costume; player 2 only the member's first costume.
                for user, expected in ((1, stock), (2, first)):
                    query = lambda sql: db.execute(sql, (user,)).fetchall()
                    self.assertEqual(query("SELECT suit_master_id_3 FROM mv_userdata.u_live_mv_deck WHERE user_id=?"),
                                     [(str(expected),)])
                    self.assertEqual(query("SELECT card_master_id_2, suit_master_id_2, suit_master_id_4 "
                                           "FROM mv_userdata.u_live_deck WHERE user_id=?"),
                                     [(str(card), str(expected), "100011001")])
                    self.assertEqual(query("SELECT suit_master_id FROM mv_userdata.u_member WHERE user_id=?"),
                                     [(expected,)])
                    self.assertEqual(query("SELECT card_with_suit_dict FROM mv_userdata.u_last_play_live_difficulty_deck "
                                           "WHERE user_id=?"),
                                     [(json.dumps([card, expected, 100011001, 100011001], separators=(",", ":")),)])
                    self.assertEqual(query("SELECT suit_master_id FROM mv_userdata.u_suit WHERE user_id=? "
                                           "ORDER BY suit_master_id"), [(expected,)])
                self.assertEqual(_repair_mv_deck_costumes(db, live, tables, changes), 0)

    def test_retired_costume_repair_stops_when_a_player_owns_no_replacement(self):
        live, old, stock, first, card = 93001, 1000930011, 400063008, 100061001, 100062001
        with TemporaryDirectory() as directory:
            root = self._player_root(directory, live, old, stock, first, card)
            with closing(sqlite3.connect(root / "userdata.db")) as db, db:
                db.execute("DELETE FROM u_suit WHERE user_id=2 AND suit_master_id=?", (first,))
            with closing(sqlite3.connect(root / "userdata.db")) as db:
                before = db.execute("SELECT * FROM u_live_deck ORDER BY user_id").fetchall()
            with closing(sqlite3.connect((root / "masterdata.db").as_uri(), uri=True)) as db:
                tables = _attach_mv_decks(db, root)
                db.execute("BEGIN IMMEDIATE")
                with self.assertRaisesRegex(ValueError, "owns neither the original costume"):
                    _repair_mv_deck_costumes(db, live, tables, [(old, 6, stock)])
                db.rollback()
                self.assertEqual(db.execute("SELECT * FROM mv_userdata.u_live_deck ORDER BY user_id").fetchall(), before)

    def test_dangling_costume_replacement_needs_the_same_retained_performer(self):
        old = {"m_suit": [{"id": 1000930011}], "m_live_member_mapping": [
            {"position": 1, "member_master_id": 6, "suit_master_id": 1000930011}]}
        new = {"m_live_member_mapping": [
            {"position": 1, "member_master_id": 9, "suit_master_id": 400063008}]}
        self.assertEqual(_retired_deck_costumes(new, {"history": ({}, {"masterdata.db": old}, {})}), [])


class MemberCostumeRowLimitTests(unittest.TestCase):
    LIVE, ASSET, DIFFICULTY = 93001, 9300101, 93001301

    @staticmethod
    def entry(columns, primary_key, rows):
        return {"columns": columns.split(), "primaryKey": primary_key.split(),
                "rows": [[None, list(row)] for row in rows]}

    def fixture(self, slots=6):
        live, asset, difficulty = self.LIVE, self.ASSET, self.DIFFICULTY
        song_package = f"live:{asset}"
        positions = range(slots) if slots == 10 else range(1, slots + 1)
        model_paths = [f"elichika_mv_suit_{live}_{position}" for position in positions]
        suit_ids = [1_000_000_000 + live * 10 + position for position in positions]
        master = {
            "_elichika_mv_studio_song": self.entry("live_id asset_3d_id", "live_id", [(live, asset)]),
            "m_live": self.entry("live_id live_member_mapping_id music_id", "live_id", [(live, live, 90001)]),
            "m_live_3d_asset": self.entry("id timeline live_stage_master_id", "id", [(asset, "timeline", 1000601)]),
            "m_live_difficulty": self.entry("live_difficulty_id live_id live_3d_asset_master_id", "live_difficulty_id",
                                            [(difficulty, live, asset)]),
            "m_live_mv": self.entry("live_id position live_stage_master_id live_3d_asset_master_id", "live_id position",
                                    [(live, 1, 1000601, asset)]),
        }
        if slots:
            master["m_live_member_mapping"] = self.entry(
                "mapping_id position member_master_id suit_master_id", "mapping_id position",
                [(live, position, i, suit) for i, (position, suit) in enumerate(zip(positions, suit_ids), 1)])
            master["m_suit"] = self.entry("id member_m_id model_asset_path suit_release_route suit_release_value", "id",
                                          [(suit, i, path, 2, 0)
                                           for i, (suit, path) in enumerate(zip(suit_ids, model_paths), 1)])
        catalogs = {"masterdata.db": master}
        for platform in "ai":
            for locale in ("en", "ko", "zh"):
                packs = [(_OTHER_PACK,)]
                mappings = [(song_package, _OTHER_PACK, 20, 0)]
                headers, models, dependencies = [], [], []
                for i, (suit, path) in enumerate(zip(suit_ids, model_paths), 1):
                    package = f"suit:{suit}"
                    if platform == "a":
                        pack = f"mvstudio_{i:016x}_000000000000"
                        packs.append((pack,))
                        models.append((path, pack, 0, 10, 0, 0))
                    else:
                        pack = f"ios{i:03d}"
                        models.append((path, pack, 2, 10, 100, 200))
                    mappings.append((package, pack, 12, 3))
                    mappings.extend((package, f"dep{index:03d}", 15, 3) for index in range(5))
                    dependencies.extend((path, f"modelKey{index}") for index in range(10))
                for package in [song_package, *(f"suit:{suit}" for suit in suit_ids)]:
                    headers.append(self.header(package, mappings))
                tables = {
                    "live_timeline": self.entry("asset_path pack_name size", "asset_path", [("timeline", _OTHER_PACK, 20)]),
                    "m_asset_pack": self.entry("pack_name", "pack_name", packs),
                    "m_asset_package": self.entry("package_key version pack_num", "package_key", headers),
                    "m_asset_package_mapping": self.entry("package_key pack_name file_size category", "package_key pack_name",
                                                          mappings),
                }
                if slots:
                    tables["member_model"] = self.entry("asset_path pack_name head size key1 key2", "asset_path", models)
                    tables["member_model_dependency"] = self.entry("asset_path dependency", "asset_path dependency",
                                                                    dependencies)
                catalogs[f"asset_{platform}_{locale}.db"] = tables
        return {"format": SCHEMA, "catalogs": catalogs}

    @staticmethod
    def header(package, mappings):
        rows = [{"pack_name": name, "file_size": size} for key, name, size, _ in mappings if key == package]
        return [package, mv_studio_manage._package_version(rows), len(rows)]

    @staticmethod
    def row_count(delta):
        return sum(len(table["rows"]) for tables in delta["catalogs"].values() for table in tables.values())

    def test_complete_multimember_delta_can_exceed_512_total_rows(self):
        for slots in (6, 10):
            with self.subTest(slots=slots):
                delta = self.fixture(slots=slots)
                self.assertGreater(self.row_count(delta), 512)
                result = validate_delta(delta)
                self.assertEqual(result["liveId"], self.LIVE)
                self.assertEqual(len(result["packNames"]), slots + 1)

    def test_managed_stage_effect_needs_scoped_prefabs_for_both_platforms(self):
        delta = self.fixture(slots=0)
        catalogs = delta["catalogs"]
        master = catalogs["masterdata.db"]
        effect = "mvstagefx_1234567890abcdef"
        asset = master["m_live_3d_asset"]
        asset["columns"].append("stage_effect_asset_path")
        asset["rows"][0][1].append(effect)
        song = master["_elichika_mv_studio_song"]
        song["columns"].append("owned")
        song["rows"][0][1].append(json.dumps({"stageEffects": [effect]}))
        package = f"live:{self.ASSET}"
        for name, catalog in catalogs.items():
            if not name.startswith("asset_"):
                continue
            pack = "mvstudio_1111111111111111_000000000000" if name.startswith("asset_a_") else "mvstudio_2222222222222222_000000000000"
            catalog["stage_effect"] = self.entry("asset_path pack_name head size key1 key2", "asset_path",
                                                [(effect, pack, 0, 100, 0, 0)])
            catalog["m_asset_pack"]["rows"].append([None, [pack]])
            memberships = catalog["m_asset_package_mapping"]["rows"]
            memberships.append([None, [package, pack, 100, 0]])
            catalog["m_asset_package"]["rows"][0][1] = self.header(package, [row for _, row in memberships])
        self.assertEqual(len(validate_delta(delta)["packNames"]), 3)

        invalid = deepcopy(delta)
        del invalid["catalogs"]["asset_i_ko.db"]["stage_effect"]
        with self.assertRaisesRegex(ValueError, "stage effect in asset_i_ko.db"):
            validate_delta(invalid)
        invalid = deepcopy(delta)
        invalid["catalogs"]["asset_a_ko.db"]["stage_effect"]["rows"][0][1][3] = 101
        with self.assertRaisesRegex(ValueError, "stage effect in asset_a_ko.db"):
            validate_delta(invalid)

    def test_packaged_jacket_needs_its_own_image_bound_in_every_catalog(self):
        delta = self.fixture(slots=0)
        catalogs = delta["catalogs"]
        master = catalogs["masterdata.db"]
        key, pack = "11abcdef", "mvstudio_1111111111111111_000000000000"
        live = master["m_live"]
        live["columns"].append("jacket_asset_path")
        live["rows"][0][1].append(key)
        song = master["_elichika_mv_studio_song"]
        song["columns"].append("owned")
        song["rows"][0][1].append(json.dumps({"textures": [key]}))
        for name, catalog in catalogs.items():
            if not name.startswith("asset_"):
                continue
            catalog["texture"] = self.entry("asset_path pack_name head size key1 key2", "asset_path",
                                            [(key, pack, 0, 400, 0, 0)])
            catalog["m_asset_pack"]["rows"].append([None, [pack]])
            catalog["m_asset_package_mapping"]["rows"].append([None, ["main", pack, 400, 8]])
            catalog["m_asset_package"]["rows"].append([["main", "0" * 40, 1], ["main", "1" * 40, 2]])
        self.assertEqual(validate_delta(delta)["jacket"], {"pack": pack, "size": 400})

        invalid = deepcopy(delta)
        del invalid["catalogs"]["asset_i_zh.db"]["texture"]
        with self.assertRaisesRegex(ValueError, "exactly one registered texture"):
            validate_delta(invalid)

        invalid = deepcopy(delta)
        invalid["catalogs"]["asset_a_en.db"]["texture"]["rows"][0][1][0] = "22abcdef"
        with self.assertRaisesRegex(ValueError, "jacket in asset_a_en.db"):
            validate_delta(invalid)

        invalid = deepcopy(delta)
        invalid["catalogs"]["asset_a_en.db"]["m_asset_package_mapping"]["rows"][-1][1][3] = 6
        with self.assertRaisesRegex(ValueError, "jacket in asset_a_en.db"):
            validate_delta(invalid)

    def test_ordinary_rows_still_have_an_exact_512_limit(self):
        for slots in (0, 6):
            with self.subTest(slots=slots):
                delta = self.fixture(slots=slots)
                ordinary = self.row_count(self.fixture(slots=0)) + slots
                master = delta["catalogs"]["masterdata.db"]
                master["m_live_difficulty_note_gimmick"] = self.entry(
                    "live_difficulty_id note_id", "live_difficulty_id note_id",
                    [(self.DIFFICULTY, i) for i in range(512 - ordinary)])
                validate_delta(delta)
                tables = delta["catalogs"]["asset_a_en.db"]
                mappings = tables["m_asset_package_mapping"]["rows"]
                package = f"live:{self.ASSET}"
                mappings.append([None, [package, "extra0", 20, 0]])
                tables["m_asset_package"]["rows"][0][1] = self.header(package, [row for _, row in mappings])
                with self.assertRaisesRegex(ValueError, "delta exceeds its row limit"):
                    validate_delta(delta)

    def test_each_slot_has_a_bounded_and_owned_costume_graph(self):
        delta = self.fixture()
        tables = delta["catalogs"]["asset_a_en.db"]
        orphan = deepcopy(delta)
        dependencies = orphan["catalogs"]["asset_a_en.db"]["member_model_dependency"]
        dependencies["rows"][0][1][0] = f"elichika_mv_suit_{self.LIVE}_9"
        with self.assertRaisesRegex(ValueError, "Unrelated costume model dependencies"):
            validate_delta(orphan)
        orphan = deepcopy(delta)
        headers = orphan["catalogs"]["asset_a_en.db"]["m_asset_package"]["rows"]
        headers[1][1][0] = f"suit:{1_000_000_000 + self.LIVE * 10 + 9}"
        with self.assertRaisesRegex(ValueError, "Unrelated package headers"):
            validate_delta(orphan)

        deps = tables["member_model_dependency"]["rows"]
        path = f"elichika_mv_suit_{self.LIVE}_1"
        extra_deps = [[None, [path, f"addedKey{i}"]] for i in range(7)]
        deps.extend(extra_deps)
        with self.assertRaisesRegex(ValueError, "costume model exceeds its dependency row limit"):
            validate_delta(delta)
        del deps[-len(extra_deps):]

        mappings = tables["m_asset_package_mapping"]["rows"]
        package = f"suit:{1_000_000_000 + self.LIVE * 10 + 1}"
        mappings.extend([None, [package, f"add{i:03d}", 20, 3]] for i in range(11))
        tables["m_asset_package"]["rows"][1][1] = self.header(package, [row for _, row in mappings])
        with self.assertRaisesRegex(ValueError, "costume package exceeds its mapping row limit"):
            validate_delta(delta)


@unittest.skipUnless(_ZIP, "Set the private ZIP path in ELICHIKA_TEST_MV_REGISTRATION_ZIP.")
class MVRegistrationDeltaTests(unittest.TestCase):
    def source(self, mode):
        with ZipFile(_ZIP) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            target = manifest["targets"][mode]
            delta = json.loads(archive.read(f"catalog/{mode}.json"))
        identity = {"live_id": manifest["liveId"], "asset_id": manifest["assetId"],
                    "pack_names": {Path(path).name for path in target["files"] if path.startswith("static/")}}
        return delta, identity

    def test_supplied_deltas_and_unrelated_edit_rejection(self):
        for mode in ("editor", "standalone"):
            with self.subTest(mode=mode):
                delta, identity = self.source(mode)
                checked = validate_delta(delta, **identity)
                self.assertEqual(checked["liveId"], 93000)
                self.assertEqual(checked["difficultyIds"], [93000301])
                wrong = deepcopy(delta)
                live = wrong["catalogs"]["masterdata.db"]["m_live"]["rows"][0]
                live[0] = live[1].copy()
                with self.assertRaisesRegex(ValueError, "cannot update"):
                    validate_delta(wrong, **identity)
                with self.assertRaisesRegex(ValueError, "exactly the managed"):
                    validate_delta(delta, **{**identity, "pack_names": identity["pack_names"] | {_OTHER_PACK}})

    @unittest.skipUnless(_BASE, "Set the corresponding private Elichika base data root.")
    def test_locked_atomic_apply_merges_existing_main_and_is_repeatable(self):
        delta, identity = self.source("standalone")
        scratch = os.getenv("ELICHIKA_TEST_CATALOG_SCRATCH")
        with TemporaryDirectory(prefix="mv-song-delta-", dir=scratch) as temporary:
            root = Path(temporary)
            gl = root / "assets/db/gl"
            gl.mkdir(parents=True)
            for name in delta["catalogs"]:
                shutil.copyfile(Path(_BASE) / "assets/db/gl" / name, gl / name)
            with self.assertRaisesRegex(RuntimeError, "database_maintenance.guard"):
                apply_delta(root, delta, dry_run=True, **identity)
            with database_maintenance.guard(root):
                self._exercise(root, gl, delta, identity)

    def _exercise(self, root, gl, delta, identity):
        asset_file = gl / "asset_a_en.db"
        with sqlite3.connect(asset_file) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM m_asset_package_mapping WHERE package_key='main' LIMIT 1").fetchone()
            values = {**dict(row), "pack_name": _OTHER_PACK, "file_size": 1234, "category": 6}
            db.execute("INSERT INTO m_asset_pack (pack_name, auto_delete) VALUES (?, 0)", (_OTHER_PACK,))
            columns, marks = ",".join(values), ",".join("?" for _ in values)
            db.execute(f"INSERT INTO m_asset_package_mapping ({columns}) VALUES ({marks})", tuple(values.values()))
            mv_studio_manage._recount_main(db, "main")
            count = db.execute("SELECT pack_num FROM m_asset_package WHERE package_key='main'").fetchone()[0]

        # The last dictionary's collision must roll back earlier asset and song changes.
        dictionary = gl / "dictionary_zh_k.db"
        entry = delta["catalogs"][dictionary.name]["m_dictionary"]
        row = entry["rows"][0][1].copy()
        row[1] = "Independent owned dictionary entry"
        with sqlite3.connect(dictionary) as db:
            marks = ",".join("?" for _ in row)
            db.execute(f"INSERT INTO m_dictionary VALUES ({marks})", row)
        with self.assertRaisesRegex(ValueError, "Conflicting installed row"):
            apply_delta(root, delta, **identity)
        with sqlite3.connect(gl / "masterdata.db") as db:
            self.assertIsNone(db.execute("SELECT 1 FROM m_live WHERE live_id=93000").fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_schema WHERE name='_elichika_mv_studio_song'").fetchone())
        with sqlite3.connect(asset_file) as db:
            self.assertEqual(db.execute("SELECT pack_num FROM m_asset_package WHERE package_key='main'").fetchone(), (count,))
        with sqlite3.connect(dictionary) as db:
            db.execute("DELETE FROM m_dictionary WHERE id=?", (row[0],))

        wrote = apply_delta(root, delta, **identity)
        self.assertEqual((wrote["inserted"], wrote["updated"]), (285, 6))
        with sqlite3.connect(asset_file) as db:
            db.row_factory = sqlite3.Row
            current = db.execute("SELECT * FROM m_asset_package_mapping WHERE package_key='main'").fetchall()
            header = db.execute("SELECT version, pack_num FROM m_asset_package WHERE package_key='main'").fetchone()
            self.assertEqual(tuple(header), (mv_studio_manage._package_version(current), count + 2))
            self.assertIn(_OTHER_PACK, {row["pack_name"] for row in current})
        retry = apply_delta(root, delta, **identity)
        self.assertEqual((retry["inserted"], retry["updated"], retry["alreadyPresent"]), (0, 0, 291))
        self._exercise_legacy_update(root, gl, delta, identity)

    def _exercise_legacy_update(self, root, gl, base, identity):
        with ZipFile(_ZIP) as archive:
            base_sha = sha256(archive.read("catalog/standalone.json")).hexdigest()
        update = deepcopy(base)
        master = update["catalogs"]["masterdata.db"]
        registered = master["_elichika_mv_studio_song"]
        registered["rows"][0][1][registered["columns"].index("revision")] += 1
        old_alias = master["m_live_3d_asset"]["rows"][0][1][master["m_live_3d_asset"]["columns"].index("timeline")]
        new_alias = "replacement_" + old_alias
        for filename, tables in update["catalogs"].items():
            for table, entry in tables.items():
                if table in ("m_live_3d_asset", "live_timeline", "live_timeline_dependency", "_elichika_mv_studio_song"):
                    for _, row in entry["rows"]:
                        for index, value in enumerate(row):
                            if value == old_alias or table == "_elichika_mv_studio_song" and entry["columns"][index] == "owned":
                                row[index] = value.replace(old_alias, new_alias)
        new_sha = sha256(json.dumps(update).encode()).hexdigest()
        options = {**identity, "catalog_sha256": new_sha, "previous": base, "previous_sha256": base_sha}
        with sqlite3.connect(gl / "masterdata.db") as db:
            db.execute("UPDATE _elichika_mv_studio_song SET title='Player edit' WHERE live_id=93000")
        with self.assertRaisesRegex(ValueError, "changed since"):
            apply_delta(root, update, **options)
        with sqlite3.connect(gl / "masterdata.db") as db:
            title_index = registered["columns"].index("title")
            db.execute("UPDATE _elichika_mv_studio_song SET title=? WHERE live_id=93000",
                       (registered["rows"][0][1][title_index],))
        preview = apply_delta(root, update, dry_run=True, **options)
        self.assertGreater(preview["deleted"], 0)
        self.assertGreater(preview["updated"], 0)
        revision = json.dumps(update).encode()
        package = root / "revision.sifasmv"
        with ZipFile(_ZIP) as original, ZipFile(package, "w") as replacement:
            manifest = json.loads(original.read("manifest.json"))
            profile = manifest["targets"]["standalone"]
            manifest["targets"] = {"standalone": profile}
            profile["replaces"] = profile["catalog"]
            profile["catalog"] = {"sha256": new_sha, "bytes": len(revision)}
            replacement.writestr("manifest.json", json.dumps(manifest))
            replacement.writestr("catalog/standalone.previous.json", original.read("catalog/standalone.json"))
            replacement.writestr("catalog/standalone.json", revision)
            for path, item in profile["files"].items():
                member = "payload/" + item["sha256"]
                installed = root / path
                installed.parent.mkdir(parents=True, exist_ok=True)
                with original.open(member) as source, installed.open("wb") as output:
                    shutil.copyfileobj(source, output)
                replacement.write(installed, member)
        # The preview knows no iOS files (test_mv_song_ios covers them).
        with patch("mv_song_pack._ios_files", return_value=({}, [], "not converted")):
            result = install_package(root, package)
            retry = install_package(root, package)["catalog"]
        self.assertEqual(result["filesAdded"], 0)
        self.assertEqual(preview, {**result["catalog"], "dryRun": True})
        self.assertEqual((retry["inserted"], retry["updated"], retry["deleted"]), (0, 0, 0))
        with sqlite3.connect(gl / "masterdata.db") as db:
            self.assertEqual(db.execute("SELECT timeline FROM m_live_3d_asset WHERE id=9300001").fetchone(), (new_alias,))
            self.assertEqual(db.execute("SELECT live_id FROM m_live_difficulty WHERE live_difficulty_id=93000301").fetchone(), (93000,))
