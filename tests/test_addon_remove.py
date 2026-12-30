"""ZIP receipts and removal. Only disposable server folders, never process control."""
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

import test_addon_installers as fixtures
import addon_store
from adminui.tools import addon_remove as remove, registry


class RemovalTests(fixtures.Server):
    card = fixtures.InstallerTests.card
    PICTURES = fixtures.InstallerTests.PICTURES

    def setUp(self):
        super().setUp()
        self.stop = patch.object(remove, "installation_server").start()
        self.addCleanup(addon_store.undo)
        self.job = fixtures.Job()

    def execute(self, path, sql, args=()):
        db = sqlite3.connect(path)
        try:
            with db:
                db.execute(sql, args)
        finally:
            db.close()

    def add(self, kind="live", name="card", **kw):
        if kind == "card":
            self.card(name=name, **kw)
        else:
            self.addon("mod.zip", *fixtures.InstallerTests.LIVE, ("m.txt", fixtures.InstallerTests.LIVE_TEXT))
        previous = {row["value"] for row in remove.options()}
        self.assertIn("installed 1/1", self.install(kind))
        token, = [row["value"] for row in remove.options() if row["value"] not in previous]
        return token

    def delete(self, token):
        return remove.run(self.job, {"installation": token, "backup": False})

    def test_live_card_and_reinstall(self):
        card = self.add("card")
        before = self.packs()
        live = self.add()
        self.assertEqual(len(remove.options()), 2)
        self.assertEqual(self.delete(live), remove.DONE)
        self.assertEqual(self.packs(), before)
        self.assertEqual(self.files("assets/stages"), [])
        for path in fixtures.MASTERS:
            self.assertEqual(self.rows(path, "SELECT live_id FROM m_live"), [])
        for path in fixtures.ASSETS:
            self.assertEqual(self.rows(path, "SELECT pack_num FROM m_asset_package WHERE package_key='main'"),
                             self.rows(path, "SELECT COUNT(*) FROM m_asset_package_mapping WHERE package_key='main'"))
        self.assertEqual(self.delete(card), remove.DONE)
        self.assertEqual(self.packs(), [])
        self.assertTrue(Path("library/addons/mod.zip").exists())
        self.assertNotEqual(self.add(), live)
        with self.assertRaisesRegex(ValueError, remove.SELECT):
            self.delete(live)

    def test_shared_pack_and_gacha(self):
        before = json.dumps({"gacha_appeals": [{"card_master_id": 81}]})
        for key in (2230615, 2230616, 2230617):
            self.execute("serverdata.db", "INSERT INTO s_gacha VALUES (?,?)", (key, before))
        first = self.add("card")
        query = "SELECT client_gacha FROM s_gacha ORDER BY gacha_master_id"
        changed = self.rows("serverdata.db", query)
        self.assertNotEqual(changed, [(before,)] * 3)
        second = self.add("card", "second", **{"secondbody.unity": fixtures.model("card")})
        state = self.state()
        with self.assertRaises(ValueError):
            self.delete(first)
        self.assertEqual(self.state(), state)
        self.delete(second)
        self.assertEqual(self.rows("serverdata.db", query), changed)
        self.delete(first)
        self.assertEqual(self.rows("serverdata.db", query), [(before,)] * 3)

    def test_shared_costume_without_gacha(self):
        first = self.add("card")
        second = self.add("card", "second", **{"secondbody.unity": fixtures.model("card")})
        with self.assertRaisesRegex(ValueError, remove.USED):
            self.delete(first)
        self.delete(second)
        self.delete(first)

    def test_other_region_uses_card_pack(self):
        token = self.add("card")
        name = remove._read(token)["files"][0][1]
        self.execute(fixtures.ASSETS[0], "INSERT INTO m_asset_pack VALUES (?,0)", (name,))
        state = self.state()
        with self.assertRaisesRegex(ValueError, remove.USED):
            self.delete(token)
        self.assertEqual(self.state(), state)

    def test_existing_stage_is_not_overwritten(self):
        path = Path("assets/stages/99.json")
        path.write_bytes(b"original")
        try:
            addon_store.record_inserts()
            with self.assertRaises(ValueError):
                addon_store.store_file(str(path), b"replacement")
        finally:
            addon_store.undo()
        self.assertEqual(path.read_bytes(), b"original")

    def test_changed_file_or_row_stops_before_commit(self):
        token = self.add()
        pack = Path("library/packs/song")
        previous = pack.read_bytes()
        pack.write_bytes(b"changed")
        state = self.state()
        with self.assertRaisesRegex(ValueError, remove.CHANGED):
            self.delete(token)
        self.assertEqual(self.state(), state)
        pack.write_bytes(previous)
        self.execute(fixtures.MASTERS[1], "UPDATE m_live SET bgm_path='other'")
        state = self.state()
        with self.assertRaisesRegex(ValueError, remove.CHANGED):
            self.delete(token)
        self.assertEqual(self.state(), state)

    def test_account_and_tower_protected(self):
        for kind, field in [("card", "card_master_id_9"), ("live", "last_live_difficulty_id")]:
            token = self.add(kind)
            record = remove._read(token)
            key = record["id"] if kind == "card" else int(Path(self.files("assets/stages")[0]).stem)
            self.execute("userdata.db", f"CREATE TABLE u_{kind} ({field} INTEGER)")
            self.execute("userdata.db", f"INSERT INTO u_{kind} VALUES (?)", (key,))
            state = self.state()
            with self.assertRaisesRegex(ValueError, remove.USED):
                self.delete(token)
            self.assertEqual(self.state(), state)
            if kind == "live":
                self.execute("userdata.db", "DELETE FROM u_live")
                self.execute(fixtures.MASTERS[0], "CREATE TABLE m_tower_stage(live_difficulty_master_id INTEGER)")
                self.execute(fixtures.MASTERS[0], "INSERT INTO m_tower_stage VALUES (?)", (key,))
                with self.assertRaisesRegex(ValueError, remove.USED):
                    self.delete(token)

    def test_interrupted_between_database_commits(self):
        token = self.add()
        original = addon_store._Database.commit
        calls = []

        def interrupted(db):
            if len(calls) == 3:
                raise KeyboardInterrupt
            calls.append(original(db))

        with patch.object(addon_store._Database, "commit", interrupted), self.assertRaises(KeyboardInterrupt):
            self.delete(token)
        self.assertTrue(Path(addon_store.JOURNAL).exists())
        self.assertEqual(self.delete(token), remove.DONE)
        self.assertEqual(remove.options(), [])
        self.assertEqual(self.packs(), [])
        self.assertFalse(Path(addon_store.JOURNAL).exists())
        self.add()

    def test_interrupted_file_cleanup(self):
        token = self.add("card")
        original = Path.unlink
        calls = []

        def interrupted(path):
            if len(calls) == 2:
                raise KeyboardInterrupt
            calls.append(original(path))

        with patch.object(Path, "unlink", interrupted), self.assertRaises(KeyboardInterrupt):
            self.delete(token)
        self.assertEqual(self.delete(token), remove.DONE)
        self.assertEqual(self.packs(), [])

    def test_choices_and_confirmation(self):
        self.assertFalse(remove.options())
        with self.assertRaises(ValueError):
            self.delete("../assets")
        self.stop.assert_not_called()
        token = self.add()
        self.assertIn("라이브", remove.options({"lang": "ko"})[0]["label"])
        for lang in ("ko", "ja"):
            tool, = [t for t in registry.public_tools(lang) if t["id"] == "remove_addon"]
            self.assertNotEqual(tool["label"], registry.get_tool("remove_addon")["label"])
            self.assertTrue(tool["confirm"]["title"])
        with patch.object(self.job, "should_stop", side_effect=[False, True]):
            self.assertEqual(self.delete(token), remove.CANCELLED)
        self.assertEqual(len(remove.options()), 1)
        remove._path(token).write_bytes(b"{}")
        self.assertFalse(remove.options())
        with self.assertRaises(ValueError):
            self.delete(token)
