"""Exercise Live Addon inheritance on small synthetic regional catalogs."""

import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from live_addon_clone import install_reused_live, read_reuse_config
from live_install_core import encrypt_bytes
from tests.test_mv_studio_manage import build_root, closing_db, dump, png, query, region_paths, stage_chart


class LiveAddonCloneTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory(prefix="live-addon-clone-")
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name)
        self.root = build_root(self.workspace / "game")
        self.gl = self.root / "assets/db/gl"
        self.master = self.gl / "masterdata.db"
        self.stages = self.root / "assets/stages"
        self.catalogs = sorted(self.gl.glob("asset_*.db"))
        with closing_db(self.master) as database:
            database.executescript("""
                INSERT INTO m_live_difficulty VALUES
                    (21201,21,2101,20,1,2800,12,21101,12),
                    (21401,21,2102,40,1,8700,20,21301,14);
                INSERT INTO m_live_mv VALUES (21,103,3,2102);
                CREATE TABLE m_live_member_mapping (mapping_id INTEGER NOT NULL, position INTEGER NOT NULL,
                    member_master_id INTEGER NOT NULL, is_center INTEGER NOT NULL, suit_master_id INTEGER,
                    PRIMARY KEY (mapping_id,position));
                INSERT INTO m_live_member_mapping VALUES (11,1,9,1,5001),(11,2,8,0,NULL);
            """)
        for difficulty in (21101, 21201, 21401):
            chart = stage_chart(difficulty)
            chart["live_notes"][0]["call_time"] = difficulty % 1000
            chart["stage_gimmick_dict"] = [2, []]
            (self.stages / f"{difficulty}.json").write_text(json.dumps(chart), encoding="utf-8")
        for language in ("en", "ko", "zh"):
            with closing_db(self.gl / f"dictionary_{language}_k.db") as database:
                database.executemany("UPDATE m_dictionary SET message=? WHERE id=?", (
                    (f"Base title {language}", "song_name_21"),
                    (f"Base credits {language}", "song_copyright_21"),
                ))

    def _addon(self, *settings, files=None):
        path = self.workspace / "song.zip"
        with ZipFile(path, "x") as archive:
            archive.writestr("modinstall.txt", "\n".join(("base_live_id = 21", *settings)) + "\n")
            for name, content in (files or {}).items():
                archive.writestr(name, content)
        return path

    def _install(self, addon, **kwargs):
        return install_reused_live(self.root, addon, backup=False, log=lambda _message: None, **kwargs)

    def _difficulty_rows(self, live_id):
        # Chart IDs and constant IDs are new. All inherited difficulty and constant values still match.
        return query(self.master, """
            SELECT d.live_difficulty_id, d.live_3d_asset_master_id, d.live_difficulty_type,
                   d.unlock_pattern, d.target_voltage, d.consumed_lp, d.updated_at,
                   c.sp_gauge_length, c.note_stamina_reduce
            FROM m_live_difficulty d JOIN m_live_difficulty_const c ON c.id=d.difficulty_const_master_id
            WHERE d.live_id=? ORDER BY d.live_difficulty_type,d.unlock_pattern
        """, (live_id,))

    def _music_mappings(self, catalog, live_id):
        return query(catalog, """
            SELECT pack_name,file_size,metapack_name,metapack_offset,category
            FROM m_asset_package_mapping WHERE package_key=? ORDER BY pack_name
        """, (f"music:{live_id}",))

    def test_inherits_all_difficulties_selectors_charts_and_music_banks(self):
        live_id = 94000
        addon = self._addon(f"id_live = {live_id}")
        config = read_reuse_config(addon)
        self.assertEqual((config["base_live_id"], config["id_live"]), (21, live_id))
        jp = {path: path.read_bytes() for path in region_paths(self.root, "jp")}
        original_live, = query(self.master, "SELECT * FROM m_live WHERE live_id=21")
        original_rows = self._difficulty_rows(21)
        source_charts = {path.name: path.read_bytes() for path in self.stages.glob("*.json")}
        native_assets = query(self.master, "SELECT * FROM m_live_3d_asset ORDER BY id")
        formations = query(self.master, "SELECT * FROM m_live_member_mapping ORDER BY position")

        result = self._install(addon, config=config)

        self.assertEqual((result["liveId"], result["baseLiveId"], result["region"]), (live_id, 21, "gl"))
        cloned_live, = query(self.master, "SELECT * FROM m_live WHERE live_id=?", (live_id,))
        self.assertEqual(cloned_live[1:-1], original_live[1:-1])
        self.assertEqual(query(self.master, "SELECT * FROM m_live WHERE live_id=21"), [original_live])
        self.assertEqual(query(self.master, "SELECT * FROM m_live_3d_asset ORDER BY id"), native_assets)
        self.assertEqual(query(self.master, "SELECT * FROM m_live_member_mapping ORDER BY position"), formations)
        selectors = "SELECT live_stage_master_id,position,live_3d_asset_master_id FROM m_live_mv WHERE live_id=? ORDER BY position"
        self.assertEqual(query(self.master, selectors, (live_id,)), query(self.master, selectors, (21,)))
        self.assertEqual(query(self.master, "SELECT safe_swing_bone FROM m_live_visible_definition WHERE live_m_id=?", (live_id,)), [(1,)])

        cloned_rows = self._difficulty_rows(live_id)
        self.assertEqual(len(cloned_rows), 5)
        self.assertEqual({row[0] for row in cloned_rows}, set(result["difficultyIds"]))
        self.assertEqual([row[1:] for row in cloned_rows], [row[1:] for row in original_rows])
        self.assertEqual(self._difficulty_rows(21), original_rows)
        self.assertEqual({name: (self.stages / name).read_bytes() for name in source_charts}, source_charts)
        for original, cloned in zip(original_rows, cloned_rows, strict=True):
            source = self.stages / f"{original[0]}.json"
            destination = self.stages / f"{cloned[0]}.json"
            if not source.exists():
                self.assertFalse(destination.exists())
                continue
            source_chart, cloned_chart = (json.loads(path.read_text(encoding="utf-8")) for path in (source, destination))
            self.assertEqual(cloned_chart["live_difficulty_id"], cloned[0])
            self.assertEqual(cloned_chart["live_notes"], source_chart["live_notes"])
            self.assertEqual(cloned_chart["live_wave_settings"], source_chart["live_wave_settings"])
            if original[0] == 21301:
                rows = query(self.master, "SELECT id,skill_master_id FROM m_live_difficulty_gimmick WHERE live_difficulty_master_id=?",
                             (cloned[0],))
                gimmick, = cloned_chart["stage_gimmick_dict"][1]
                self.assertEqual(rows, [(gimmick["gimmick_master_id"], 50006001)])
                missions = "SELECT position,target_type,target_value FROM m_live_difficulty_mission WHERE live_difficulty_master_id=? ORDER BY position"
                self.assertEqual(query(self.master, missions, (cloned[0],)), query(self.master, missions, (21301,)))
        for catalog in self.catalogs:
            with self.subTest(catalog=catalog.name):
                self.assertEqual(self._music_mappings(catalog, live_id), self._music_mappings(catalog, 21))
                self.assertEqual(query(catalog, "SELECT pack_num FROM m_asset_package WHERE package_key=?", (f"music:{live_id}",)), [(2,)])
        self.assertEqual({path: path.read_bytes() for path in jp}, jp)

    def test_preview_and_partial_locale_overrides_keep_the_inherited_main_audio(self):
        live_id, sheet = 94001, "music_94001_SABI"
        acb, awb = b"ACB:music_94001_SABI", b"AFS2-preview-fixture"
        addon = self._addon(f"id_live = {live_id}", "music_sabi_file = 'preview.acb'",
                            "music_sabi_awb_file = 'preview.awb'", "music_name_ko = '새 제목'",
                            "music_copyright_name_zh = '新署名'", files={"preview.acb": acb, "preview.awb": awb})
        payload = {"music": None, "preview": {"sheet": sheet, "acb": acb, "awb": awb},
                   "thumbnail": None, "charts": {}}
        with patch("live_addon_clone.load_reuse_payloads", return_value=payload):
            self._install(addon)

        music_id, main, preview, title, credit = query(self.master,
            "SELECT music_id,bgm_path,chorus_bgm_path,name,copyright FROM m_live WHERE live_id=?", (live_id,))[0]
        self.assertEqual((music_id, main, preview), (21, "music_0021", sheet))
        for language in ("en", "ko", "zh"):
            with self.subTest(language=language):
                dictionary = self.gl / f"dictionary_{language}_k.db"
                find = "SELECT message FROM m_dictionary WHERE id=?"
                self.assertEqual(query(dictionary, find, (title.removeprefix("k."),)),
                                 [("새 제목" if language == "ko" else f"Base title {language}",)])
                self.assertEqual(query(dictionary, find, (credit.removeprefix("k."),)),
                                 [("新署名" if language == "zh" else f"Base credits {language}",)])
                self.assertEqual(query(dictionary, find, ("song_name_21",)), [(f"Base title {language}",)])
                self.assertEqual(query(dictionary, find, ("song_copyright_21",)), [(f"Base credits {language}",)])
        for catalog in self.catalogs:
            with self.subTest(catalog=catalog.name):
                sound = "SELECT acb_pack_name,awb_pack_name FROM m_asset_sound WHERE sheet_name=?"
                self.assertEqual(query(catalog, sound, ("music_0021_SABI",)), [("sabi21a", "sabi21w")])
                packs, = query(catalog, sound, (sheet,))
                for pack, content in zip(packs, (acb, awb), strict=True):
                    published = (self.root / "static" / pack).read_bytes()
                    self.assertEqual(published, content)
                    self.assertEqual(query(catalog, "SELECT category,file_size FROM m_asset_package_mapping "
                                                    "WHERE package_key='main' AND pack_name=?", (pack,)), [(6, len(published))])
                self.assertEqual(self._music_mappings(catalog, live_id), self._music_mappings(catalog, 21))

    def test_main_audio_thumbnail_and_chart_replacements_preserve_unrelated_assets(self):
        live_id, sheet, difficulty = 94003, "music_98124", 21201
        acb, awb = b"ACB:music_98124", b"AFS2-replacement-fixture"
        thumbnail = png(400, 400)
        chart = stage_chart(difficulty)
        chart["live_notes"][0]["call_time"] = 1750
        chart["stage_gimmick_dict"] = [2, []]
        addon = self._addon(f"id_live = {live_id}", "music_file = 'main.acb'", "music_awb_file = 'main.awb'",
                            "thumbnail_file = 'new.png'", f"difficulty_files = {{{difficulty}: 'chart.json'}}",
                            files={"main.acb": acb, "main.awb": awb, "new.png": thumbnail,
                                   "chart.json": json.dumps(chart)})
        for catalog in self.catalogs:
            with closing_db(catalog) as database:
                database.executescript("""
                    UPDATE m_asset_package SET pack_num=3 WHERE package_key='music:21';
                    UPDATE m_asset_package_mapping SET metapack_name='music_meta',metapack_offset=2048
                        WHERE package_key='music:21' AND pack_name='m21awb';
                    INSERT INTO m_asset_package_mapping VALUES ('music:21','demo_extra',725,'music_meta',128000,2);
                    INSERT INTO m_asset_pack VALUES ('demo_extra',0),('music_meta',0);
                    INSERT INTO m_asset_sound VALUES ('music_0022_alt','m22acb','m21awb');
                """)
        stock = {catalog: self._music_mappings(catalog, 21) for catalog in self.catalogs}
        source_chart = (self.stages / f"{difficulty}.json").read_bytes()
        fields = "SELECT music_id,bgm_path,chorus_bgm_path,jacket_asset_path,background_asset_path FROM m_live WHERE live_id=?"
        source_live, = query(self.master, fields, (21,))

        limits = SimpleNamespace(cri_audio_decode=SimpleNamespace(MAX_ACB_BYTES=1024, MAX_AWB_BYTES=1024))
        with patch.dict(sys.modules, {"webtools.core": limits}), patch("mv_studio_native_assets.audio_cue", return_value=sheet) as decode:
            self._install(addon)
        decode.assert_called_once_with(acb, awb)

        music_id, main, preview, jacket, background = query(self.master, fields, (live_id,))[0]
        self.assertEqual((music_id, main, preview, background), (98124, sheet, source_live[2], source_live[4]))
        self.assertNotEqual(jacket, source_live[3])
        self.assertEqual(query(self.master, fields, (21,)), [source_live])
        replacement, = query(self.master, "SELECT live_difficulty_id FROM m_live_difficulty WHERE live_id=? AND live_difficulty_type=20",
                             (live_id,))
        replacement_id = replacement[0]
        installed_chart = json.loads((self.stages / f"{replacement_id}.json").read_text(encoding="utf-8"))
        self.assertEqual(installed_chart, {**chart, "live_difficulty_id": replacement_id})
        self.assertEqual((self.stages / f"{difficulty}.json").read_bytes(), source_chart)

        for catalog in self.catalogs:
            with self.subTest(catalog=catalog.name):
                self.assertEqual(self._music_mappings(catalog, 21), stock[catalog])
                sound = "SELECT acb_pack_name,awb_pack_name FROM m_asset_sound WHERE sheet_name=?"
                self.assertEqual(query(catalog, sound, (source_live[1],)), [("m21acb", "m21awb")])
                self.assertEqual(query(catalog, sound, (preview,)), [("sabi21a", "sabi21w")])
                self.assertEqual(query(catalog, "SELECT pack_name,category FROM m_asset_package_mapping WHERE "
                                       "package_key='main' AND pack_name IN ('sabi21a','sabi21w') ORDER BY pack_name"),
                                 [("sabi21a", 6), ("sabi21w", 6)])
                packs, = query(catalog, sound, (sheet,))
                for pack, content in zip(packs, (acb, awb), strict=True):
                    self.assertEqual((self.root / "static" / pack).read_bytes(), content)
                kept = [row for row in stock[catalog] if row[0] != "m21acb"]
                expected = sorted(kept + [(packs[0], len(acb), None, 0, 0), (packs[1], len(awb), None, 0, 0)])
                self.assertEqual(self._music_mappings(catalog, live_id), expected)
                texture = "SELECT pack_name,head,size,key1,key2 FROM texture WHERE asset_path=?"
                self.assertEqual(query(catalog, texture, (source_live[3],)), [("jk_pack", 100, 2000, 3, 4)])
                jacket_pack, = query(catalog, "SELECT pack_name FROM texture WHERE asset_path=?", (jacket,))[0]
                self.assertEqual(encrypt_bytes((self.root / "static" / jacket_pack).read_bytes()), thumbnail)
                self.assertEqual(query(catalog, "SELECT category FROM m_asset_package_mapping WHERE package_key='main' AND pack_name=?",
                                       (jacket_pack,)), [(8,)])

    def test_late_failure_rolls_back_catalogs_and_published_files(self):
        live_id, sheet = 94002, "music_94002_SABI"
        acb = b"ACB:music_94002_SABI"
        addon = self._addon(f"id_live = {live_id}", "music_sabi_file = 'preview.acb'", files={"preview.acb": acb})
        payload = {"music": None, "preview": {"sheet": sheet, "acb": acb, "awb": None},
                   "thumbnail": None, "charts": {}}
        with closing_db(self.master) as database:
            database.execute(f"""
                CREATE TRIGGER fail_fixture_difficulty BEFORE INSERT ON m_live_difficulty
                WHEN NEW.live_id={live_id} AND NEW.live_difficulty_type=40
                BEGIN SELECT RAISE(ABORT, 'fixture rollback'); END
            """)
        before = {path: dump(path) for path in region_paths(self.root, "gl")}
        stages = sorted(self.stages.iterdir())
        packs = sorted((self.root / "static").glob("*"))

        with patch("live_addon_clone.load_reuse_payloads", return_value=payload):
            with self.assertRaisesRegex((sqlite3.Error, ValueError, RuntimeError), "fixture rollback"):
                self._install(addon)

        self.assertEqual({path: dump(path) for path in before}, before)
        self.assertEqual(sorted(self.stages.iterdir()), stages)
        self.assertEqual(sorted((self.root / "static").glob("*")), packs)


if __name__ == "__main__":
    unittest.main()
