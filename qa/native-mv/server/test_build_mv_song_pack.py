from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copytree
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from build_mv_song_pack import build_package
from live_install_core import encrypt_bytes
from mv_song_catalog_delta import _NEW_TABLE, _SUPPORTED
from mv_song_pack import install_package
from mv_studio_manage import _package_version
from stage_scene_motion import encode_motion


LIVE = 93001
ASSET = 9300101
DIFFICULTY = 93001301
MUSIC = 90550
STAGE = 1900000002
CHART = f"assets/stages/{DIFFICULTY}.json"
MOTION = f"native-stage-motion/{ASSET}.bin"
MASTER = """
CREATE TABLE m_live (live_id INTEGER PRIMARY KEY, live_member_mapping_id INTEGER, music_id INTEGER, name TEXT,
                     bgm_path TEXT, chorus_bgm_path TEXT);
CREATE TABLE m_live_3d_asset (id INTEGER PRIMARY KEY, timeline TEXT, live_stage_master_id INTEGER);
CREATE TABLE m_live_difficulty (live_difficulty_id INTEGER PRIMARY KEY, live_id INTEGER, live_3d_asset_master_id INTEGER);
CREATE TABLE m_live_mv (live_id INTEGER, position INTEGER, live_stage_master_id INTEGER, live_3d_asset_master_id INTEGER,
                        PRIMARY KEY (live_id, position));
CREATE TABLE m_live_stage (id INTEGER PRIMARY KEY, stage_model_asset_path TEXT, scene_name TEXT);
"""
ASSETS = """
CREATE TABLE live_timeline (asset_path TEXT PRIMARY KEY, pack_name TEXT, size INTEGER);
CREATE TABLE stage (asset_path TEXT PRIMARY KEY, pack_name TEXT, size INTEGER);
CREATE TABLE m_asset_sound (sheet_name TEXT PRIMARY KEY, acb_pack_name TEXT, awb_pack_name TEXT);
CREATE TABLE m_asset_pack (pack_name TEXT PRIMARY KEY);
CREATE TABLE m_asset_package (package_key TEXT PRIMARY KEY, version TEXT, pack_num INTEGER);
CREATE TABLE m_asset_package_mapping (package_key TEXT, pack_name TEXT, file_size INTEGER,
                                      PRIMARY KEY (package_key, pack_name));
"""


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _fixture(stock, root, *, editor):
    copytree(stock, root)
    gl = root / "assets/db/gl"
    with closing(sqlite3.connect(gl / "masterdata.db")) as db, db:
        db.execute(_NEW_TABLE)
        db.execute("INSERT INTO _elichika_mv_studio_song (live_id,source_live_id,asset_3d_id,title) VALUES (?,?,?,?)",
                   (LIVE, 10001, ASSET, "New MV"))
        db.execute("INSERT INTO m_live VALUES (?,?,?,?,?,?)",
                   (LIVE, LIVE, MUSIC, f"k.elichika_mv_studio_{LIVE}", "music_90550", "music_90550"))
        db.execute("INSERT INTO m_live_3d_asset VALUES (?,?,?)", (ASSET, "timeline", STAGE))
        db.execute("INSERT INTO m_live_difficulty VALUES (?,?,?)", (DIFFICULTY, LIVE, ASSET))
        db.execute("INSERT INTO m_live_mv VALUES (?,?,?,?)", (LIVE, 1, STAGE, ASSET))
        db.execute("INSERT INTO m_live_stage VALUES (?,?,?)", (STAGE, "stage_rig", "Stage"))
    with closing(sqlite3.connect(gl / "asset_a_en.db")) as db, db:
        def payload(data, package):
            name = f"mvstudio_{sha256(data).hexdigest()[:16]}_000000000000"
            _write(root / "static" / name, data)
            db.execute("INSERT INTO m_asset_pack VALUES (?)", (name,))
            db.execute("INSERT INTO m_asset_package_mapping VALUES (?,?,?)", (package, name, len(data)))
            return name, len(data)

        live, stage, music = f"live:{ASSET}", f"live:{STAGE}", f"music:{LIVE}"
        timeline = payload(b"editor timeline" if editor else b"standalone timeline", live)
        db.execute("INSERT INTO live_timeline VALUES (?,?,?)", ("timeline", *timeline))
        db.execute("INSERT INTO stage VALUES (?,?,?)", ("stage_rig", *payload(b"stage", stage)))
        db.execute("INSERT INTO m_asset_sound VALUES (?,?,?)",
                   ("music_90550", payload(b"acb", music)[0], payload(b"awb", music)[0]))
        db.row_factory = sqlite3.Row
        for package in (live, stage, music):
            rows = db.execute("SELECT pack_name,file_size FROM m_asset_package_mapping WHERE package_key=?",
                              (package,)).fetchall()
            db.execute("INSERT INTO m_asset_package VALUES (?,?,?)", (package, _package_version(rows), len(rows)))
    _write(root / CHART, json.dumps({"live_difficulty_id": DIFFICULTY}).encode("utf-8"))
    _write(root / "static/unrelated", b"must stay out of the package")
    if editor:
        packet = encode_motion({"duration": 3, "curves": [{
            "path": "Lamp", "property": "localPosition.x", "keys": [[0, 0, 0, 0], [1, 2, 0, 0]],
        }]}, ASSET, "Stage", "stage_rig")
        _write(root / MOTION, packet)


class FreshPackTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.stock = self.root / "stock"
        gl = self.stock / "assets/db/gl"
        gl.mkdir(parents=True)
        for name in _SUPPORTED:
            with closing(sqlite3.connect(gl / name)) as db:
                db.executescript({"masterdata.db": MASTER, "asset_a_en.db": ASSETS}.get(name, ""))
        self.profiles = {target: self.root / target for target in ("editor", "standalone")}
        for target, root in self.profiles.items():
            _fixture(self.stock, root, editor=target == "editor")
        self.output = self.root / "new.sifasmv"

    def test_fresh_pack_installs_both_profiles_and_deduplicates_bytes(self):
        report = build_package(self.stock, self.profiles, LIVE, os.path.relpath(self.output))
        self.assertEqual((report["liveId"], report["assetId"], report["targets"]),
                         (LIVE, ASSET, ("editor", "standalone")))
        with ZipFile(self.output) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(len([name for name in archive.namelist() if name.startswith("payload/")]), 7)
            self.assertNotIn(MOTION, manifest["targets"]["standalone"]["files"])
        with patch("mv_song_pack._editor_version", return_value=4):
            for target, fixture in self.profiles.items():
                installed = self.root / f"installed-{target}"
                copytree(self.stock, installed)
                receipt = install_package(installed, self.output, target=target)
                self.assertEqual((receipt["liveId"], receipt["target"]), (LIVE, target))
                self.assertEqual((installed / CHART).read_bytes(), (fixture / CHART).read_bytes())
                self.assertEqual((installed / MOTION).exists(), target == "editor")
                self.assertFalse((installed / "static/unrelated").exists())
        with self.assertRaises(FileExistsError):
            build_package(self.stock, self.profiles, LIVE, self.output)
        self.assertEqual(sha256(self.output.read_bytes()).hexdigest(), report["sha256"])

    def test_rejects_wrong_sidecar_or_managed_pack_without_publishing(self):
        editor = self.profiles["editor"]
        motion = editor / MOTION
        original = motion.read_bytes()
        motion.write_bytes(original[:12])
        with self.assertRaisesRegex(ValueError, "complete prepared stage-motion"):
            build_package(self.stock, self.profiles, LIVE, self.output)
        self.assertFalse(self.output.exists())
        motion.write_bytes(original)
        filename = next((editor / "static").glob("mvstudio_*"))
        filename.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "bytes do not match"):
            build_package(self.stock, self.profiles, LIVE, self.output)
        self.assertFalse(self.output.exists())

    def test_shared_directional_uses_both_original_engines_and_keeps_stock_suits(self):
        from sifac_member_light_source import SCHEMA

        pack_names = {}
        for name, root in {"stock": self.stock, **self.profiles}.items():
            gl = root / "assets/db/gl"
            with closing(sqlite3.connect(gl / "asset_a_en.db")) as db, db:
                for table in ("stage", "live_timeline"):
                    for column in ("head", "key1", "key2"):
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0")
                if name != "stock":
                    pack_name, size = db.execute("SELECT pack_name,size FROM stage").fetchone()
                    pack_names[name] = pack_name
                    live = f"live:{ASSET}"
                    db.execute("INSERT INTO m_asset_package_mapping VALUES (?,?,?)", (live, pack_name, size))
                    db.row_factory = sqlite3.Row
                    mappings = db.execute("SELECT * FROM m_asset_package_mapping WHERE package_key=?", (live,)).fetchall()
                    db.execute("UPDATE m_asset_package SET version=?,pack_num=? WHERE package_key=?",
                               (_package_version(mappings), len(mappings), live))
                    saved = dict(db.execute("SELECT pack_name,file_size FROM m_asset_package_mapping"))
            with closing(sqlite3.connect(gl / "masterdata.db")) as db, db:
                db.execute("CREATE TABLE m_live_member_mapping (mapping_id INTEGER, position INTEGER, "
                           "member_master_id INTEGER, suit_master_id INTEGER, PRIMARY KEY (mapping_id, position))")
                if name != "stock":
                    db.execute("INSERT INTO m_live_member_mapping VALUES (?,?,?,?)", (LIVE, 1, 9, 400092002))
                    db.execute("UPDATE _elichika_mv_studio_song SET owned=?", (json.dumps({"packs": saved}),))

        stage_profile = {
            "schema": SCHEMA, "directionBasis": "sifac-native-y-up", "stageSha256": "a" * 64, "lightSha256": "b" * 64,
            "records": [{"kind": "ambient", "color": [210, 200, 200, 255], "groupMask": 2},
                        {"kind": "directional", "color": [170, 150, 150, 255], "groupMask": 2, "direction": (0., 1., 0.)}],
        }
        editor = self.profiles["editor"]
        legacy_motion = (editor / MOTION).read_bytes()
        with (patch("sifac_song_lighting.read_member_light_profile", return_value=stage_profile),
              patch("sifac_song_lighting.SifacSongLighting._shader_templates", return_value=(None,) * 4) as shaders,
              patch("sifac_song_lighting.SifacSongLighting._prepare_costumes") as costumes,
              patch("stage_scene_fixture.scene_identity", return_value=("Stage",)),
              patch("stage_performer_lighting.embed_performer_lighting", return_value=(b"lit stage", {})) as embed,
              patch("sifac_song_lighting.apply_performer_lighting", side_effect=lambda raw, *_args, **_: (raw + b"lit", {}))
              as ambient):
            report = build_package(self.stock, self.profiles, LIVE, self.output, stage_pac=self.root / "source.pac")
            self.assertEqual((editor / MOTION).read_bytes(), legacy_motion)
            (editor / MOTION).unlink()
            static_output = self.root / "static-shared.sifasmv"
            build_package(self.stock, {"editor": editor}, LIVE, static_output, stage_pac=self.root / "source.pac",
                          shared_directional=True, duration=3)
        self.assertEqual(shaders.call_count, 3)
        costumes.assert_not_called()
        self.assertEqual(embed.call_count, 3)
        self.assertEqual(embed.call_args.args[2], ASSET)
        self.assertTrue(all(call.kwargs["stock_color"] for call in embed.call_args_list))
        self.assertTrue(all(not item.kwargs.get("directional_as_ambient") for item in ambient.call_args_list))
        self.assertTrue(all(item.kwargs["ambient_in_shader"] for item in ambient.call_args_list))
        targets = report["performerLighting"]["targets"]
        self.assertEqual(targets["editor"]["requiredStageMotionVersion"], 5)
        self.assertEqual(targets["standalone"]["mode"], "shared-directional")
        self.assertNotIn("requiredStageMotionVersion", targets["standalone"])
        self.assertNotIn("motionSha256", targets["standalone"]["stageCarrier"])
        self.assertFalse((editor / MOTION).exists())
        with ZipFile(static_output) as archive:
            files = json.loads(archive.read("manifest.json"))["targets"]["editor"]["files"]
            packet = archive.read("payload/" + files[MOTION]["sha256"])
        self.assertEqual(packet, encode_motion({"duration": 3, "curves": [], "memberLighting": True},
                                              ASSET, "Stage", "stage_rig"))

        for target in self.profiles:
            with ZipFile(self.output) as archive:
                files = json.loads(archive.read("manifest.json"))["targets"][target]["files"]
                old = f"static/{pack_names[target]}"
                self.assertNotIn(old, files)
                self.assertEqual(MOTION in files, target == "editor")
                if target == "editor":
                    motion = archive.read("payload/" + files[MOTION]["sha256"])
                    self.assertEqual(motion, b"MVSTG05\0" + legacy_motion[8:24] + b"\0\0\0\0\x04" + legacy_motion[24:])
            installed = self.root / f"shared-{target}"
            copytree(self.stock, installed)
            with patch("mv_song_pack._editor_version", return_value=5):
                install_package(installed, self.output, target=target)
            catalog = installed / "assets/db/gl/asset_a_en.db"
            with closing(sqlite3.connect(catalog)) as db:
                name, size = db.execute("SELECT pack_name,size FROM stage").fetchone()
                mapped = dict(db.execute("SELECT package_key,file_size FROM m_asset_package_mapping WHERE pack_name=?",
                                         (name,)))
            self.assertEqual(mapped, {f"live:{ASSET}": size, f"live:{STAGE}": size})
            self.assertNotEqual(name, pack_names[target])
            self.assertEqual(encrypt_bytes((installed / "static" / name).read_bytes()), b"lit stage")
            with closing(sqlite3.connect(installed / "assets/db/gl/masterdata.db")) as db:
                suit, = db.execute("SELECT suit_master_id FROM m_live_member_mapping WHERE mapping_id=?", (LIVE,)).fetchone()
            self.assertEqual(suit, 400092002)


if __name__ == "__main__":
    unittest.main()
