"""Run the fresh-song installer against the original private 0540 ZIP if supplied."""

from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import database_maintenance
import mv_studio_manage
from mv_song_catalog_delta import apply_delta, validate_delta


_ZIP = os.getenv("ELICHIKA_TEST_MV_REGISTRATION_ZIP")
_BASE = os.getenv("ELICHIKA_TEST_MV_REGISTRATION_ROOT")
_OTHER_PACK = "mvstudio_0000000000000000_000000000000"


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
