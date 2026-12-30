"""Reconstruct a missing pre-receipt clone record only on disposable copies."""
from contextlib import chdir
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from adminui.tools import addon_history as history, addon_remove as remove, registry
from live_addon_clone import install_reused_live
from tests import test_live_addon_clone as fixture
from tests.test_mv_studio_manage import closing_db, png


class HistoryTests(TestCase):
    _addon = fixture.LiveAddonCloneTests._addon

    def setUp(self):
        fixture.LiveAddonCloneTests.setUp(self)
        self.job = SimpleNamespace(should_stop=lambda: False, lang="en")
        self.enterContext(chdir(self.root))
        self.enterContext(patch.dict(os.environ, SUKUSTA_DIR=str(self.root / "library"),
                                     SUKUSTA_BACKUP_ROOT=str(self.root / "backup_db"), ELICHIKA_GAME_REGION=""))
        self.enterContext(patch("adminui.tools.installers.running_on_android", return_value=False))

    def older(self, *settings, files=None):
        zip_path = self._addon("region = 'gl'", *settings, files=files)
        self.archive = self.root / "library/addons" / zip_path.name
        self.archive.parent.mkdir(parents=True)
        zip_path.rename(self.archive)
        result = install_reused_live(self.root, self.archive, backup=True, log=lambda _: None)
        self.snapshot = Path(result["backup"])
        self.params = {"addon": self.archive.name, "snapshot": self.snapshot.name}
        token = remove.options()[0]["value"]
        self.expected = remove._read(token)
        remove._path(token).unlink()
        self.assertFalse(remove.options())
        self.target = self.stages / f"{result['difficultyIds'][0]}.json"

    def state(self):
        return {p: hashlib.sha256(p.read_bytes()).digest() for p in self.root.rglob("*")
                if p.is_file() and p.suffix in (".db", ".json", ".zip", ".lz4") and remove.HISTORY.name not in p.parts}

    def refuses(self, params=None):
        before = self.state()
        with self.assertRaises(ValueError):
            history.run(self.job, self.params if params is None else params)
        self.assertFalse(remove.options())
        self.assertEqual(before, self.state())

    def restored(self):
        before = self.state()
        self.assertIn(history.DONE, history.run(self.job, self.params))
        self.assertEqual(before, self.state())
        option, = remove.options()
        actual = remove._read(option["value"])
        self.assertNotEqual(actual.pop("generation"), self.expected.pop("generation"))
        self.assertEqual(actual, self.expected)
        return option["value"]

    def test_plain_snapshot_and_automatic_id(self):
        with patch("mv_studio_manage._lz4_frame", return_value=None):
            self.older("music_name_ko = '복제 곡'")
        self.assertEqual(history.options()[0]["value"], self.snapshot.name)
        self.assertEqual(history.options({"snapshot": self.snapshot.name})[0]["value"], self.archive.name)
        self.params["addon"] = [self.archive.name]
        token = self.restored()
        with self.assertRaisesRegex(ValueError, history.EXISTS):
            history.run(self.job, self.params)
        self.assertEqual(remove._remove(token), remove.DONE)
        self.assertTrue(self.snapshot.exists() and self.archive.exists())
        self.assertFalse(self.target.exists())
        self.refuses()

    def test_missing_wrong_and_ambiguous_inputs(self):
        self.older("id_live = 94001")
        for changes in ({"base_live_id": 22}, {"snapshot": "../"+self.snapshot.name}, {"addon": "../song.zip"},
                        {"addon": "missing.zip"}, {"snapshot": "backup_db"}, {"addon": []}, {"addon": ["song.zip","song.zip"]}):
            self.refuses(dict(self.params, **changes))
        with patch.dict(os.environ, ELICHIKA_GAME_REGION="jp"):
            self.assertFalse(history.options())
            self.refuses()
        with patch.object(self.job, "should_stop", return_value=True):
            self.assertEqual(history.run(self.job, self.params), history.STOPPED)
            self.assertFalse(remove.options())
        self.archive.write_bytes(b"broken")
        self.refuses()

    def test_missing_backup_changed_record_and_chart(self):
        self.older("id_live = 94001")
        data = self.target.read_bytes()
        self.target.write_bytes(b"changed")
        self.refuses()
        self.target.unlink()
        self.refuses()
        self.target.write_bytes(data)
        with closing_db(self.master) as db:
            db.execute("UPDATE m_live SET member_group=99 WHERE live_id=94001")
        self.refuses()

    def test_corrupt_backup_or_extra_schema(self):
        with patch("mv_studio_manage._lz4_frame", return_value=None):
            self.older("id_live = 94001")
        db_path = self.snapshot / "assets/db/gl/masterdata.db"
        with closing_db(db_path) as db:
            db.execute("CREATE TABLE unexpected(id INTEGER)")
        self.refuses()
        db_path.write_bytes(b"broken")
        self.refuses()
        db_path.unlink()
        self.refuses()
        db_path.symlink_to(self.master)
        self.refuses()

    def test_ambiguous_override_and_unchanged_original(self):
        self.older("id_live = 94001", "thumbnail_file = 'jacket.png'", files={"jacket.png": png(400, 400)})
        pack, = Path("static").glob("mvstudio_*")
        copy = pack.with_name(pack.name[:-12]+"feedfeedfeed")
        copy.write_bytes(pack.read_bytes())
        self.refuses()
        copy.unlink()
        token = self.restored()
        with closing_db("userdata.db") as db:
            db.execute("CREATE TABLE scores(live_id INTEGER)")
            db.execute("INSERT INTO scores VALUES(94001)")
        with self.assertRaisesRegex(ValueError, remove.USED):
            remove._remove(token)
        self.assertTrue(pack.exists())

    def test_recovered_audio_and_late_cancel(self):
        payload = {"music": None, "preview": {"sheet": "music_94001_SABI", "acb": b"ACB", "awb": None},
                   "thumbnail": None, "charts": {}}
        with patch("live_addon_clone.load_reuse_payloads", return_value=payload):
            self.older("id_live = 94001", "music_sabi_file = 'preview.acb'", files={"preview.acb": b"ACB"})
            with patch.object(self.job, "should_stop", side_effect=lambda: bool(list(remove.HISTORY.iterdir()))):
                self.assertEqual(history.run(self.job, self.params), history.STOPPED)
                self.assertEqual(list(remove.HISTORY.iterdir()), [])
            token = self.restored()
            self.assertEqual(remove._remove(token), remove.DONE)
        self.assertFalse(list(Path("static").glob("mvstudio_*")))

    def test_localized_registry(self):
        for lang in ("ko", "ja"):
            tools = {r["id"]: r for r in registry.public_tools(lang)}
            item = tools["recover_live_record"]
            for key in ("label", "run_label", "description"):
                self.assertNotEqual(item[key], registry.get_tool(item["id"])[key])
            self.assertEqual(item["fields"][1]["depends_on"], "snapshot")
            self.assertEqual(item["fields"][1]["file_add"]["max_files"], 1)
            self.assertNotIn("copies of existing songs are excluded", tools["remove_addon"]["description"])
