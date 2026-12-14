"""Check multi-base song replacement on small, isolated GL catalog fixtures."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from database_maintenance import guard
from mv_studio_manage import _package_version
from mv_song_catalog_delta import (_LEGACY_RECEIPTS, _RECEIPTS, _SONGS, SCHEMA, apply_delta,
                                   installed_catalog_digest, standalone_difficulty_aliases, validate_delta)


LIVE_ID, ASSET_ID, CHART_ID = 93000, 9300001, 93000301
ASSETS = "asset_a_en.db"
MASTER = "masterdata.db"
SONG_COLUMNS = ("live_id", "source_live_id", "asset_3d_id", "title", "schema_version", "template_asset_id",
                "credit", "revision", "updated_at", "owned", "fingerprints")


def row(columns, key, values):
    return {"columns": list(columns), "primaryKey": list(key), "rows": [[None, list(values)]]}


def revision(version):
    timeline = f"timeline{version}"
    pack = f"mvstudio_{version:016x}_{version:012x}"
    master = {
        _SONGS: row(SONG_COLUMNS, ("live_id",), (LIVE_ID, 12035, ASSET_ID, "Example", 2, 1203503, None,
                                                 version, version, '{"timelines":["' + timeline + '"]}', "{}")),
        "m_live": row(("live_id", "live_member_mapping_id", "music_id", "bgm_path", "chorus_bgm_path"), ("live_id",),
                      (LIVE_ID, LIVE_ID, 90540, "example", "example_preview")),
        "m_live_3d_asset": row(("id", "timeline", "live_stage_master_id", "live_prop_skeleton_asset_path"),
                               ("id",), (ASSET_ID, timeline, 1900000001, None)),
        "m_live_difficulty": row(("live_difficulty_id", "live_id", "live_3d_asset_master_id", "live_difficulty_type",
                                  "difficulty_const_master_id", "skip_master_id", "autoplay_requirement_id",
                                  "is_count_target", "note_count"), ("live_difficulty_id",),
                                 (CHART_ID, LIVE_ID, ASSET_ID, 30, CHART_ID, 123, 456, 1, 100)),
        "m_live_difficulty_const": row(("id", "note_count"), ("id",), (CHART_ID, 100)),
        "m_live_mv": row(("live_id", "live_stage_master_id", "position", "live_3d_asset_master_id"),
                         ("live_id", "live_stage_master_id"), (LIVE_ID, 1000601, 1, ASSET_ID)),
    }
    assets = {
        "m_asset_pack": row(("pack_name", "auto_delete"), ("pack_name",), (pack, 0)),
        "live_timeline": row(("asset_path", "pack_name"), ("asset_path",), (timeline, pack)),
    }
    return {"format": SCHEMA, "catalogs": {MASTER: master, ASSETS: assets}}


def digest(snapshot):
    return sha256(json.dumps(snapshot).encode()).hexdigest()


def with_aliases(snapshot):
    result = deepcopy(snapshot)
    entry = result["catalogs"][MASTER]["m_live_difficulty"]
    template = dict(zip(entry["columns"], entry["rows"][0][1]))
    entry["rows"].extend([None, list(alias.values())] for alias in standalone_difficulty_aliases(template).values())
    return result


class PackagedMemberCostumeTest(unittest.TestCase):
    def setUp(self):
        self.delta = revision(1)
        catalogs = self.delta["catalogs"]
        self.suit = 1_000_000_000 + LIVE_ID * 10 + 1
        key = f"suit:{self.suit}"
        path = f"elichika_mv_suit_{LIVE_ID}_1"
        private_pack = "mvstudio_0000000000000001_000000000002"
        master = catalogs[MASTER]
        master["m_live_member_mapping"] = row(("mapping_id", "member_master_id", "position", "suit_master_id"),
                                              ("mapping_id", "member_master_id"), (LIVE_ID, 9, 1, self.suit))
        master["m_suit"] = row(("id", "member_m_id", "model_asset_path", "suit_release_route", "suit_release_value"),
                               ("id",), (self.suit, 9, path, 2, 0))
        template = deepcopy(catalogs[ASSETS])
        for platform in ("a", "i"):
            private = platform == "a"
            model_pack = private_pack if private else "abcd12"
            for language in ("en", "ko", "zh"):
                tables = catalogs[f"asset_{platform}_{language}.db"] = deepcopy(template)
                if private:
                    tables["m_asset_pack"]["rows"].append([None, [private_pack, 0]])
                tables["member_model"] = row(("asset_path", "pack_name", "head", "size", "key1", "key2"),
                                             ("asset_path",), (path, model_pack, 0, 100, 0, 0))
                tables["member_model_dependency"] = row(("asset_path", "dependency"), ("asset_path", "dependency"),
                                                        (path, "stock-model-shader"))
                mapping = {"package_key": key, "pack_name": model_pack, "file_size": 100,
                           "metapack_name": None, "metapack_offset": 0, "category": 3}
                tables["m_asset_package_mapping"] = row(mapping, ("package_key", "pack_name"), mapping.values())
                tables["m_asset_package"] = row(("package_key", "version", "pack_num"), ("package_key",),
                                                (key, _package_version([mapping]), 1))

    def test_costume_is_scoped_to_its_member_and_payload(self):
        self.assertEqual(len(validate_delta(self.delta)["packNames"]), 2)
        for filename, table, field, invalid, reason in (
            (MASTER, "m_suit", "member_m_id", 8, "does not match"),
            (MASTER, "m_live_member_mapping", "suit_master_id", self.suit - 1, "exactly one MV member slot"),
            (ASSETS, "member_model", "size", 101, "outside its costume package"),
            (ASSETS, "member_model_dependency", "asset_path", "another-model", "Unrelated costume model dependencies"),
        ):
            with self.subTest(table=table, field=field):
                changed = deepcopy(self.delta)
                entry = changed["catalogs"][filename][table]
                entry["rows"][0][1][entry["columns"].index(field)] = invalid
                with self.assertRaisesRegex(ValueError, reason):
                    validate_delta(changed)


class MultiplePredecessorsTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.gl = self.root / "assets/db/gl"
        self.gl.mkdir(parents=True)
        self.old = revision(1)
        self.intermediate = revision(2)
        self.latest = revision(3)
        self.r1 = digest(self.old)
        self.r2 = digest(self.intermediate)
        self.r3 = digest(self.latest)
        self.options = {"catalog_sha256": self.r3, "predecessors": {self.r2: self.intermediate, self.r1: self.old}}
        for filename, tables in self.old["catalogs"].items():
            with sqlite3.connect(self.gl / filename) as db:
                for table, entry in tables.items():
                    if table == _SONGS:
                        continue
                    columns = ",".join(f'{name} {"TEXT" if isinstance(value, str) else "INTEGER"}'
                                       for name, value in zip(entry["columns"], entry["rows"][0][1]))
                    key = ",".join(entry["primaryKey"])
                    db.execute(f"CREATE TABLE {table} ({columns}, PRIMARY KEY ({key}))")
        with sqlite3.connect(self.gl / MASTER) as db:
            db.execute("INSERT INTO m_live VALUES (1,1,1,'other','other_preview')")
        legacy = patch.dict(_LEGACY_RECEIPTS, {LIVE_ID: {self.r1}})
        legacy.start()
        self.addCleanup(legacy.stop)

    def timeline(self):
        with sqlite3.connect(self.gl / MASTER) as db:
            return db.execute("SELECT timeline FROM m_live_3d_asset WHERE id=?", (ASSET_ID,)).fetchone()

    def test_preserves_template_visibility_settings_for_the_new_song(self):
        columns = ("live_m_id", "safe_swing_bone", "live_mixer_base_mode", "live_enable_skin_merge")
        master = self.latest["catalogs"][MASTER]
        for values in ((LIVE_ID, None, 1, 0), (LIVE_ID, 1, 2, None)):
            master["m_live_visible_definition"] = row(columns, ("live_m_id",), values)
            self.assertEqual(validate_delta(self.latest)["liveId"], LIVE_ID)
        for values in ((1, None, 1, 0), (LIVE_ID, None, 1, 2)):
            master["m_live_visible_definition"] = row(columns, ("live_m_id",), values)
            with self.assertRaisesRegex(ValueError, "native visibility settings"):
                validate_delta(self.latest)

    def test_catalog_and_stage_motion_receipt_advance_in_the_same_transaction(self):
        def receipt():
            with sqlite3.connect(self.gl / MASTER) as db:
                columns = [row[1] for row in db.execute(f"PRAGMA table_info({_RECEIPTS})")]
                digest, = db.execute(f"SELECT digest FROM {_RECEIPTS} WHERE live_id=?", (LIVE_ID,)).fetchone()
                motion = None
                if "stage_motion_sha256" in columns:
                    motion, = db.execute(f"SELECT stage_motion_sha256 FROM {_RECEIPTS} WHERE live_id=?", (LIVE_ID,)).fetchone()
                return digest, motion

        with guard(self.root):
            apply_delta(self.root, self.intermediate, catalog_sha256=self.r2)
            self.assertEqual(receipt(), (self.r2, None))
            options = {**self.options, "stage_motion_sha256": "e" * 64}
            apply_delta(self.root, self.latest, dry_run=True, **options)
            self.assertEqual(receipt(), (self.r2, None))
            apply_delta(self.root, self.latest, **options)
            self.assertEqual(receipt(), (self.r3, "e" * 64))
            apply_delta(self.root, self.latest, **self.options)
            self.assertEqual(receipt(), (self.r3, "e" * 64))
            apply_delta(self.root, self.latest, **{**self.options, "stage_motion_sha256": ""})
            self.assertEqual(receipt(), (self.r3, ""))

    def assert_upgrade_and_retry(self, previous_version):
        preview = apply_delta(self.root, self.latest, dry_run=True, **self.options)
        self.assertGreater(preview["updated"], 0)
        self.assertEqual(self.timeline(), (f"timeline{previous_version}",))
        self.assertEqual(apply_delta(self.root, self.latest, **self.options), {**preview, "dryRun": False})
        self.assertEqual(self.timeline(), ("timeline3",))
        self.assertEqual(installed_catalog_digest(self.root, LIVE_ID), self.r3)
        retried = apply_delta(self.root, self.latest, **self.options)
        self.assertEqual((retried["inserted"], retried["updated"], retried["deleted"]), (0, 0, 0))
        with sqlite3.connect(self.gl / ASSETS) as db:
            self.assertEqual(db.execute("SELECT pack_name FROM m_asset_pack ORDER BY pack_name").fetchall(),
                             [(f"mvstudio_{version:016x}_{version:012x}",) for version in (previous_version, 3)])
        with sqlite3.connect(self.gl / MASTER) as db:
            self.assertEqual(db.execute("SELECT bgm_path FROM m_live WHERE live_id=1").fetchone(), ("other",))

    def _mapped_update(self):
        with sqlite3.connect(self.gl / MASTER) as db:
            db.execute("CREATE TABLE m_live_member_mapping (mapping_id INTEGER, member_master_id INTEGER, "
                       "position INTEGER NOT NULL, card_position INTEGER NOT NULL, suit_master_id INTEGER, "
                       "PRIMARY KEY(mapping_id, member_master_id), UNIQUE(mapping_id, position), "
                       "UNIQUE(mapping_id, card_position))")
            db.execute("INSERT INTO m_live_member_mapping VALUES (1,101,1,1,2)")
        for snapshot, order in [(self.intermediate, [(1, 1), (2, 2), (3, 3)]),
                                (self.latest, [(3, 2), (2, 3), (1, 1)])]:
            entry = {"columns": ["mapping_id", "member_master_id", "position", "card_position", "suit_master_id"],
                     "primaryKey": ["mapping_id", "member_master_id"],
                     "rows": [[None, [LIVE_ID, member, pos, card, member + 1000]]
                              for member, (pos, card) in enumerate(order, 101)]}
            snapshot["catalogs"][MASTER]["m_live_member_mapping"] = entry
        self.r2, self.r3 = digest(self.intermediate), digest(self.latest)
        self.options = {"catalog_sha256": self.r3, "predecessors": {self.r2: self.intermediate, self.r1: self.old}}
        apply_delta(self.root, self.intermediate, catalog_sha256=self.r2)

    def _mapping(self):
        with sqlite3.connect(self.gl / MASTER) as db:
            return db.execute("SELECT rowid,* FROM m_live_member_mapping ORDER BY mapping_id,member_master_id").fetchall()

    def test_member_position_swap_and_card_cycle_preserve_row_ids(self):
        with guard(self.root):
            self._mapped_update()
            before = self._mapping()
            apply_delta(self.root, self.latest, dry_run=True, **self.options)
            self.assertEqual(self._mapping(), before)
            self.assert_upgrade_and_retry(2)
            after = self._mapping()
            self.assertEqual(after[0], before[0])
            self.assertEqual([(r[:3], r[-1]) for r in after], [(r[:3], r[-1]) for r in before])
            self.assertEqual([r[3:5] for r in after[1:]], [(3, 2), (2, 3), (1, 1)])

    def test_conflicting_member_aborts_the_entire_position_swap(self):
        with guard(self.root):
            self._mapped_update()
            with sqlite3.connect(self.gl / MASTER) as db:
                db.execute("UPDATE m_live_member_mapping SET suit_master_id=5 WHERE member_master_id=103")
            before = self._mapping()
            with self.assertRaisesRegex(ValueError, "Conflicting installed row"):
                apply_delta(self.root, self.latest, **self.options)
            self.assertEqual(self._mapping(), before)
            self.assertEqual(installed_catalog_digest(self.root, LIVE_ID), self.r2)
            self.assertEqual(self.timeline(), ("timeline2",))

    def test_no_receipt_uses_exact_pinned_legacy_snapshot(self):
        with guard(self.root):
            apply_delta(self.root, self.old)
            self.assertIsNone(installed_catalog_digest(self.root, LIVE_ID))
            self.assert_upgrade_and_retry(1)

    def test_receipt_selects_intermediate_and_retries(self):
        with guard(self.root):
            apply_delta(self.root, self.intermediate, catalog_sha256=self.r2)
            self.assert_upgrade_and_retry(2)

    def test_unknown_receipt_and_player_edits_rollback(self):
        with guard(self.root):
            apply_delta(self.root, self.intermediate, catalog_sha256=self.r2)
            with sqlite3.connect(self.gl / MASTER) as db:
                db.execute(f"UPDATE {_RECEIPTS} SET digest=?", ("a" * 64,))
            with self.assertRaisesRegex(ValueError, "different installed version"):
                apply_delta(self.root, self.latest, **self.options)
            with sqlite3.connect(self.gl / MASTER) as db:
                db.execute(f"UPDATE {_RECEIPTS} SET digest=?", (self.r2,))
                db.execute(f"UPDATE {_SONGS} SET title='Player edit' WHERE live_id=?", (LIVE_ID,))
            with self.assertRaisesRegex(ValueError, "changed since"):
                apply_delta(self.root, self.latest, **self.options)
            self.assertEqual(self.timeline(), ("timeline2",))
            self.assertEqual(installed_catalog_digest(self.root, LIVE_ID), self.r2)
            with sqlite3.connect(self.gl / MASTER) as db:
                self.assertEqual(db.execute(f"SELECT title FROM {_SONGS}").fetchone(), ("Player edit",))

    def test_unused_predecessor_must_also_validate(self):
        invalid = deepcopy(self.old)
        invalid["catalogs"][MASTER]["m_live"]["rows"][0][1][0] += 1
        candidates = {self.r2: self.intermediate, digest(invalid): invalid}
        with guard(self.root):
            with self.assertRaisesRegex(ValueError, "requested new MV song"):
                apply_delta(self.root, self.latest, catalog_sha256=self.r3, predecessors=candidates)
            self.assertIsNone(self.timeline())

    def test_standalone_upgrade_adds_exact_aliases_and_is_repeatable(self):
        aliased = with_aliases(self.latest)
        update = {**self.options, "catalog_sha256": digest(aliased)}
        self.assertEqual(validate_delta(aliased)["chartlessDifficultyIds"], [93000101, 93000201])
        with guard(self.root):
            apply_delta(self.root, self.intermediate, catalog_sha256=self.r2)
            dry_run = apply_delta(self.root, aliased, dry_run=True, **update)
            self.assertEqual(apply_delta(self.root, aliased, **update), {**dry_run, "dryRun": False})
            retry = apply_delta(self.root, aliased, **update)
            self.assertEqual(tuple(retry[key] for key in ("inserted", "updated", "deleted")), (0, 0, 0))
            newer = revision(4)
            with self.assertRaisesRegex(ValueError, "preserve existing chart IDs"):
                apply_delta(self.root, newer, catalog_sha256=digest(newer),
                            previous=aliased, previous_sha256=digest(aliased))
        with sqlite3.connect(self.gl / MASTER) as db:
            self.assertEqual(db.execute("SELECT * FROM m_live_difficulty ORDER BY live_difficulty_id").fetchall(), [
                (93000101, LIVE_ID, ASSET_ID, 10, CHART_ID, None, None, 0, 100),
                (93000201, LIVE_ID, ASSET_ID, 20, CHART_ID, None, None, 0, 100),
                (CHART_ID, LIVE_ID, ASSET_ID, 30, CHART_ID, 123, 456, 1, 100)])
            self.assertEqual(db.execute("SELECT id FROM m_live_difficulty_const").fetchall(), [(CHART_ID,)])

    def test_standalone_aliases_reject_changed_advanced_and_existing_chart(self):
        altered = deepcopy(self.latest)
        altered["catalogs"][MASTER]["m_live_difficulty"]["rows"][0][1][-1] += 1
        aliased = with_aliases(self.latest)
        with guard(self.root):
            apply_delta(self.root, self.intermediate, catalog_sha256=self.r2)
            changed = with_aliases(altered)
            with self.assertRaisesRegex(ValueError, "preserve existing chart IDs"):
                apply_delta(self.root, changed, **{**self.options, "catalog_sha256": digest(changed)})
            chart = self.root / "assets/stages/93000101.json"
            chart.parent.mkdir()
            chart.write_text("existing chart")
            update = {**self.options, "catalog_sha256": digest(aliased)}
            with self.assertRaisesRegex(ValueError, "chart already exists"):
                apply_delta(self.root, aliased, **update)
            self.assertEqual(chart.read_text(), "existing chart")
            chart.unlink()
            with sqlite3.connect(self.gl / MASTER) as db:
                db.execute("INSERT INTO m_live_difficulty_const VALUES (93000201, 100)")
            with self.assertRaisesRegex(ValueError, "chart constant already exists"):
                apply_delta(self.root, aliased, **update)
            self.assertEqual(installed_catalog_digest(self.root, LIVE_ID), self.r2)

    def test_incomplete_or_malformed_chartless_aliases_reject(self):
        incomplete, altered, with_constant = (with_aliases(self.latest) for _ in range(3))
        incomplete["catalogs"][MASTER]["m_live_difficulty"]["rows"].pop()
        altered["catalogs"][MASTER]["m_live_difficulty"]["rows"][-1][1][-1] += 1
        with_constant["catalogs"][MASTER]["m_live_difficulty_const"]["rows"].append([None, [93000101, 100]])
        for snapshot in (incomplete, altered, with_constant):
            with self.assertRaisesRegex(ValueError, "alias|difficulty"):
                validate_delta(snapshot)


if __name__ == "__main__":
    unittest.main()
