"""Run the fresh-song installer against the original private 0540 ZIP if supplied."""

from copy import deepcopy
from hashlib import sha256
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
from mv_song_pack import install_package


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
        result = install_package(root, package)
        self.assertEqual(result["filesAdded"], 0)
        self.assertEqual(preview, {**result["catalog"], "dryRun": True})
        retry = install_package(root, package)["catalog"]
        self.assertEqual((retry["inserted"], retry["updated"], retry["deleted"]), (0, 0, 0))
        with sqlite3.connect(gl / "masterdata.db") as db:
            self.assertEqual(db.execute("SELECT timeline FROM m_live_3d_asset WHERE id=9300001").fetchone(), (new_alias,))
            self.assertEqual(db.execute("SELECT live_id FROM m_live_difficulty WHERE live_difficulty_id=93000301").fetchone(), (93000,))
