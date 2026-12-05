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
from mv_song_catalog_delta import _LEGACY_RECEIPTS, _RECEIPTS, _SONGS, SCHEMA, apply_delta, installed_catalog_digest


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
        "m_live_difficulty": row(("live_difficulty_id", "live_id", "live_3d_asset_master_id"), ("live_difficulty_id",),
                                 (CHART_ID, LIVE_ID, ASSET_ID)),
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


if __name__ == "__main__":
    unittest.main()
