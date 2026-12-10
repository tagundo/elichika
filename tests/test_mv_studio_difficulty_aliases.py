"""Chartless Beginner and Intermediate aliases of MV-only songs: the rule, installs, repairs, charts and removal.

The stock music select assumes difficulty types 10, 20 and 30 exist; an MV-only song without them hangs on
"Now Loading" after the MV Play tap. The real-pack test runs only with ELICHIKA_SUSUME_PACK (an MV song pack of
live 93002, for example Susume R18) and ELICHIKA_GL_STOCK_CATALOGS (a folder with the stock GL catalogs).
"""

from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import costume_management
from database_maintenance import guard
from mv_song_catalog_delta import _SONGS, apply_delta, standalone_difficulty_aliases, validate_delta
import mv_studio_live as studio
import mv_studio_manage as manage
from test_mv_song_predecessors import ASSETS, MASTER, digest, revision, row, with_aliases
from test_mv_studio_manage import StudioCase, query


SUSUME, SUSUME_ASSET = 93002, 9300201
BEGINNER, INTERMEDIATE, ADVANCED = 93002101, 93002201, 93002301
# The R18 Advanced row of Susume (catalog/standalone.json of the pack).
SUSUME_ADVANCED = {
    "live_difficulty_id": ADVANCED, "live_id": SUSUME, "live_3d_asset_master_id": SUSUME_ASSET,
    "live_difficulty_type": 30, "unlock_pattern": 1, "default_attribute": 3, "target_voltage": 2485100,
    "note_emit_msec": 2534, "consumed_lp": 15, "autoplay_requirement_id": None, "skip_master_id": 16001,
    "difficulty_const_master_id": ADVANCED, "is_count_target": 1, "insufficient_rate": 6000,
}
OVERRIDDEN = {"live_difficulty_id", "live_difficulty_type", "skip_master_id", "autoplay_requirement_id",
              "is_count_target"}


def song_revision(version, *, live_id=SUSUME, emit=2534):
    """A minimal old-style package catalog (no aliases) of one MV-only song."""
    snapshot = revision(version)
    master = snapshot["catalogs"][MASTER]
    asset, chart = live_id * 100 + 1, live_id * 1000 + 301
    replace = {93000: live_id, 9300001: asset, 93000301: chart}
    for table in (_SONGS, "m_live", "m_live_3d_asset", "m_live_difficulty", "m_live_difficulty_const", "m_live_mv"):
        values = master[table]["rows"][0][1]
        master[table]["rows"][0][1] = [replace.get(value, value) if type(value) is int else value for value in values]
    entry = master["m_live_difficulty"]
    entry["columns"].append("note_emit_msec")
    entry["rows"][0][1].append(emit)
    return snapshot


def alias_rows(path, live_id=SUSUME):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        return {row["live_difficulty_id"]: dict(row) for row in db.execute(
            "SELECT * FROM m_live_difficulty WHERE live_id=? ORDER BY live_difficulty_id", (live_id,))}


class AliasRuleTests(unittest.TestCase):
    def test_rule_clones_the_advanced_row_into_beginner_and_intermediate(self):
        aliases = manage.difficulty_aliases(SUSUME_ADVANCED)
        self.assertEqual(manage.difficulty_alias_ids(SUSUME), {BEGINNER: 10, INTERMEDIATE: 20})
        self.assertEqual(list(aliases), [BEGINNER, INTERMEDIATE])
        for identifier, kind in ((BEGINNER, 10), (INTERMEDIATE, 20)):
            alias = aliases[identifier]
            self.assertEqual(list(alias), list(SUSUME_ADVANCED), "the alias keeps the column order")
            self.assertEqual({key: alias[key] for key in OVERRIDDEN},
                             {"live_difficulty_id": identifier, "live_difficulty_type": kind, "skip_master_id": None,
                              "autoplay_requirement_id": None, "is_count_target": 0})
            self.assertEqual({key: value for key, value in alias.items() if key not in OVERRIDDEN},
                             {key: value for key, value in SUSUME_ADVANCED.items() if key not in OVERRIDDEN})
        self.assertEqual(SUSUME_ADVANCED["live_difficulty_type"], 30, "the Advanced row itself is not changed")

    def test_rule_refuses_anything_but_the_songs_advanced_row(self):
        for change in ({"live_difficulty_id": 93002302}, {"live_difficulty_type": 20}, {"live_id": 93003},
                       {"live_id": None}, {"live_id": 3_000_000}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Advanced chart"):
                manage.difficulty_aliases({**SUSUME_ADVANCED, **change})
        missing = dict(SUSUME_ADVANCED)
        del missing["is_count_target"]
        with self.assertRaisesRegex(ValueError, "Advanced chart"):
            manage.difficulty_aliases(missing)

    def test_the_0540_package_aliases_are_the_same_rule(self):
        advanced = {**SUSUME_ADVANCED, "live_difficulty_id": 93000301, "live_id": 93000, "live_3d_asset_master_id": 9300001,
                    "difficulty_const_master_id": 93000301}
        self.assertEqual(standalone_difficulty_aliases(advanced), manage.difficulty_aliases(advanced))
        with self.assertRaisesRegex(ValueError, "0540"):
            standalone_difficulty_aliases(SUSUME_ADVANCED)
        # An exact 0540 package still validates its own aliases, and only 0540 may carry them.
        self.assertEqual(validate_delta(with_aliases(revision(3)))["chartlessDifficultyIds"], [93000101, 93000201])
        self.assertNotIn("chartlessDifficultyIds", validate_delta(song_revision(1)))


class InstallTests(unittest.TestCase):
    """apply_delta, the catalog step of every MV song pack install and update."""

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.gl = self.root / "assets/db/gl"
        self.gl.mkdir(parents=True)
        self.first, self.second = song_revision(1), song_revision(2, emit=3000)
        for filename, tables in self.first["catalogs"].items():
            with closing(sqlite3.connect(self.gl / filename)) as db, db:
                for table, entry in tables.items():
                    if table == _SONGS:
                        continue
                    columns = ",".join(f'{name} {"TEXT" if isinstance(value, str) else "INTEGER"}'
                                       for name, value in zip(entry["columns"], entry["rows"][0][1]))
                    db.execute(f"CREATE TABLE {table} ({columns}, PRIMARY KEY ({','.join(entry['primaryKey'])}))")
        self.master = self.gl / MASTER

    def assert_aliases(self, emit):
        rows = alias_rows(self.master)
        self.assertEqual(sorted(rows), [BEGINNER, INTERMEDIATE, ADVANCED])
        self.assertEqual(rows[ADVANCED]["note_emit_msec"], emit)
        self.assertEqual({key: rows[key] for key in (BEGINNER, INTERMEDIATE)},
                         manage.difficulty_aliases(rows[ADVANCED]))
        self.assertEqual(query(self.master, "SELECT id FROM m_live_difficulty_const"), [(ADVANCED,)])

    def test_an_old_package_installs_with_both_aliases_and_a_retry_writes_nothing(self):
        options = {"catalog_sha256": digest(self.first)}
        with guard(self.root):
            preview = apply_delta(self.root, self.first, dry_run=True, **options)
            self.assertEqual(preview["difficultyAliases"], 2)
            self.assertEqual(alias_rows(self.master), {})
            self.assertEqual(apply_delta(self.root, self.first, **options), {**preview, "dryRun": False})
            self.assert_aliases(2534)
            retry = apply_delta(self.root, self.first, **options)
        self.assertNotIn("difficultyAliases", retry)
        self.assertEqual((retry["inserted"], retry["updated"], retry["deleted"]), (0, 0, 0))

    def test_an_update_keeps_the_aliases_equal_to_the_new_advanced_row(self):
        with guard(self.root):
            apply_delta(self.root, self.first, catalog_sha256=digest(self.first))
            proof = apply_delta(self.root, self.second, catalog_sha256=digest(self.second), previous=self.first,
                                previous_sha256=digest(self.first))
        self.assertEqual(proof["difficultyAliases"], 2)
        self.assert_aliases(3000)

    def test_an_alias_id_with_a_chart_file_stays_free(self):
        stages = self.root / "assets/stages"
        stages.mkdir(parents=True)
        (stages / f"{INTERMEDIATE}.json").write_text("{}")
        with guard(self.root):
            proof = apply_delta(self.root, self.first, catalog_sha256=digest(self.first))
        self.assertEqual(proof["difficultyAliases"], 1)
        self.assertEqual(sorted(alias_rows(self.master)), [BEGINNER, ADVANCED])

    def test_a_song_installed_before_the_aliases_is_repaired_once(self):
        with guard(self.root):
            apply_delta(self.root, self.first, catalog_sha256=digest(self.first))
        query(self.master, "DELETE FROM m_live_difficulty WHERE live_difficulty_id<>?", (ADVANCED,))
        with closing(sqlite3.connect(self.master)) as db, db:
            self.assertEqual(manage.sync_difficulty_aliases(db, self.root), 2)
            self.assertEqual(manage.sync_difficulty_aliases(db, self.root), 0)
        self.assert_aliases(2534)


class StudioAliasTests(StudioCase):
    """MV Studio songs: chart templates, chart attach and removal with the aliases in place."""

    def setUp(self):
        super().setUp()
        for column, value in (("skip_master_id", "NULL"), ("autoplay_requirement_id", "NULL"),
                              ("is_count_target", "1")):
            query(self.gl / "masterdata.db", f"ALTER TABLE m_live_difficulty ADD COLUMN {column} INTEGER DEFAULT {value}")
        self.master = self.gl / "masterdata.db"
        self.chart = self.root / "chart.json"
        self.chart.write_text(json.dumps({"live_difficulty_id": 1, "live_notes": [{
            "id": 1, "call_time": 900, "note_type": 1, "note_position": 1, "gimmick_id": 0, "note_action": 1,
            "wave_id": 0, "note_random_drop_color": 99, "auto_judge_type": 20}]}))

    def server_start(self):
        """The server-start repair (clientdb/upgrades/mv_difficulty_aliases.go) applies the same rule."""
        with closing(sqlite3.connect(self.master)) as db, db:
            return manage.sync_difficulty_aliases(db, self.root)

    def test_aliases_neither_hide_chart_templates_nor_block_a_real_beginner_chart(self):
        self.register()
        self.assertEqual(self.server_start(), 2)
        with closing(sqlite3.connect(self.master)) as db:
            self.assertEqual(manage.difficulty_alias_rows(db, self.root, 93000), {93000101: 10, 93000201: 20})
        song, = studio.list_mv_studio_songs(self.root, region="gl")
        self.assertTrue(song["mv_only"])
        templates = studio.chart_templates(self.root, region="gl", live_id=93000)
        self.assertIn({"live_difficulty_id": 21101, "live_difficulty_type": 10}, templates)
        with self.guard():
            attached = studio.attach_live_charts(self.root, region="gl", live_id=93000, backup=False,
                                                 charts={10: {"path": self.chart, "template_difficulty_id": 21101}})
        self.assertTrue(attached["mv_only"] is False)
        # The real chart takes the alias id; its own constant and chart file make it playable.
        self.assertEqual(query(self.master, "SELECT live_difficulty_type,difficulty_const_master_id,is_count_target "
                                            "FROM m_live_difficulty WHERE live_difficulty_id=93000101"), [(10, 93000101, 1)])
        self.assertTrue((self.stages / "93000101.json").is_file())
        self.assertEqual(self.server_start(), 0)
        with closing(sqlite3.connect(self.master)) as db:
            self.assertEqual(manage.difficulty_alias_rows(db, self.root, 93000), {93000201: 20})

    def test_removal_deletes_the_aliases_and_their_player_records(self):
        self.register()
        self.server_start()
        users = self.root / "userdata.db"
        query(users, "INSERT INTO u_live_difficulty VALUES (2,93000201,0)")
        query(users, "UPDATE u_status SET last_live_difficulty_id=93000101 WHERE user_id=2")
        plan = manage.plan_remove_mv_song(self.root, region="gl", live_id=93000)
        self.assertEqual(plan["summary"]["difficulties"], [93000101, 93000201, 93000301])
        self.assertEqual(plan["summary"]["stageFiles"], ["93000301.json"])
        self.remove(93000, backup=False)
        self.assertEqual(query(self.master, "SELECT COUNT(*) FROM m_live_difficulty WHERE live_id=93000 OR "
                                            "live_difficulty_id BETWEEN 93000000 AND 93000999"), [(0,)])
        self.assertEqual(query(users, "SELECT COUNT(*) FROM u_live_difficulty WHERE live_difficulty_id>=93000000"), [(0,)])
        self.assertEqual(query(users, "SELECT last_live_difficulty_id FROM u_status WHERE user_id=2"),
                         [(manage.DEFAULT_LAST_LIVE_DIFFICULTY,)])
        self.assertEqual(self.server_start(), 0)


@unittest.skipUnless(os.environ.get("ELICHIKA_SUSUME_PACK") and os.environ.get("ELICHIKA_GL_STOCK_CATALOGS"),
                     "needs a real Susume song pack and the stock GL catalogs")
class RealSusumePackTests(unittest.TestCase):
    CATALOGS = ("masterdata.db", "asset_a_en.db", "asset_a_ko.db", "asset_a_zh.db", "asset_i_en.db", "asset_i_ko.db",
                "asset_i_zh.db", "dictionary_en_k.db", "dictionary_ko_k.db", "dictionary_zh_k.db")

    def test_install_repair_and_removal_of_the_real_pack(self):
        import mv_song_pack

        pack, stock = Path(os.environ["ELICHIKA_SUSUME_PACK"]), Path(os.environ["ELICHIKA_GL_STOCK_CATALOGS"])
        with TemporaryDirectory(prefix="susume-aliases-") as scratch:
            root = Path(scratch)
            gl = root / "assets/db/gl"
            gl.mkdir(parents=True)
            for name in self.CATALOGS:
                shutil.copyfile(stock / name, gl / name)
            master = gl / "masterdata.db"
            receipt = mv_song_pack.install_package(root, pack, target="standalone")
            self.assertEqual((receipt["liveId"], receipt["nativeDifficultyId"]), (SUSUME, ADVANCED))
            self.assertEqual(receipt["catalog"]["difficultyAliases"], 2)
            installed = alias_rows(master)
            self.assertEqual(sorted(installed), [BEGINNER, INTERMEDIATE, ADVANCED])
            self.assertEqual([installed[key]["live_difficulty_type"] for key in sorted(installed)], [10, 20, 30])
            self.assertEqual({key: installed[key] for key in (BEGINNER, INTERMEDIATE)},
                             manage.difficulty_aliases(installed[ADVANCED]))
            self.assertEqual(query(master, "SELECT id FROM m_live_difficulty_const WHERE id IN (?,?,?)",
                                   (BEGINNER, INTERMEDIATE, ADVANCED)), [(ADVANCED,)])
            stages = root / "assets/stages"
            self.assertEqual(sorted(path.name for path in stages.iterdir()), [f"{ADVANCED}.json"])

            # A server that installed the pack before the fix: the repair restores the same rows.
            query(master, "DELETE FROM m_live_difficulty WHERE live_difficulty_id IN (?,?)", (BEGINNER, INTERMEDIATE))
            with closing(sqlite3.connect(master)) as db, db:
                self.assertEqual(manage.sync_difficulty_aliases(db, root), 2)
            self.assertEqual(alias_rows(master), installed)
            # Installing the same pack again is a no-op for the catalogs.
            again = mv_song_pack.install_package(root, pack, target="standalone")["catalog"]
            self.assertEqual((again["inserted"], again["updated"], again.get("difficultyAliases")), (0, 0, None))

            token = manage.plan_remove_mv_song(root, region="gl", live_id=SUSUME)["review_token"]
            with patch.object(costume_management, "assert_server_stopped"), guard(root):
                manage.remove_mv_song(root, region="gl", live_id=SUSUME, review_token=token, backup=False, log=None)
            self.assertEqual(alias_rows(master), {})


if __name__ == "__main__":
    unittest.main()
