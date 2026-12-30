"""Verification against private copies of pre-install databases."""
import json
from pathlib import Path
import shutil
from unittest.mock import patch

import lz4.frame
import test_addon_remove as previous
import addon_store
from adminui.tools import addon_replay as replay, addon_remove as remove


class ReplayTests(previous.fixtures.Server):
    card = previous.RemovalTests.card
    PICTURES = previous.RemovalTests.PICTURES
    execute = previous.RemovalTests.execute
    add = previous.RemovalTests.add
    delete = previous.RemovalTests.delete

    def setUp(self):
        super().setUp()
        patch.object(remove, "installation_server").start()
        self.addCleanup(addon_store.undo)
        self.job = previous.fixtures.Job()
        self.params = dict(snapshot="2026-12-24_07-00-00", addon=["mod.zip"])
        self.folder = Path("backup_db") / self.params["snapshot"]
        shutil.copytree("assets/db", self.folder / "assets/db")
        shutil.copyfile("serverdata.db", self.folder / "serverdata.db")

    def forget(self, token):
        self.expected = remove._read(token)
        remove._path(token).unlink()

    def restore(self):
        state = self.state()
        kind = self.expected["kind"]
        self.assertEqual(replay.recover(kind, self.job, self.params), self.expected["id"])
        self.assertEqual(self.state(), state)
        token, = [row["value"] for row in remove.options()]
        record = remove._read(token)
        self.assertTrue(record["preserved"])
        self.assertFalse(record["files"])
        for key in ("kind", "title", "id", "databases", "source", "gacha"):
            self.assertEqual(record[key], self.expected[key])
        self.assertIsNone(addon_store.verification.get())
        return token

    def reject(self, kind="live", **changes):
        before = self.state(), remove.options()
        with self.assertRaises(ValueError):
            replay.run(kind, self.job, dict(self.params, **changes))
        self.assertIsNone(addon_store.verification.get())
        self.assertEqual(before, (self.state(), remove.options()))

    def test_live_lz4_removal_reinstall(self):
        for path in self.folder.rglob("*.db"):
            path.with_suffix(".db.lz4").write_bytes(lz4.frame.compress(path.read_bytes()))
            path.unlink()
        self.forget(self.add())
        token = self.restore()
        self.reject()
        files = self.packs(), self.files("assets/stages")
        self.assertEqual(self.delete(token), remove.DONE)
        self.assertEqual(files, (self.packs(), self.files("assets/stages")))
        self.assertIn("installed 1/1", self.install("live"))

    def test_party_two_models(self):
        self.forget(self.add("card", rarity="PARTY", chara=209, extra="rina_unmask_costume_file='cardopen.unity'"))
        token = self.restore()
        files = self.packs()
        self.assertEqual(self.delete(token), remove.DONE)
        self.assertEqual(files, self.packs())
        self.assertIn("installed 1/1", self.install("card"))

    def test_movie_fixed_id(self):
        fixture = previous.fixtures.InstallerTests
        self.addon("mod.zip", *fixture.LIVE, ("clip.usm", b"M"),
                   ("m.txt", fixture.LIVE_TEXT + "id_live=29999\nvideoprime_file='clip.usm'"))
        self.assertIn("installed 1/1", self.install("live"))
        self.forget(remove.options()[0]["value"])
        self.restore()

    def test_bad_input(self):
        self.forget(self.add())
        self.reject(snapshot="../" + self.params["snapshot"])
        self.reject(addon=["mod.zip", "x.zip"])
        self.reject("card")
        self.addon("mod.zip", ("m.txt", "import os"))
        self.reject()

    def test_symlink_and_altered_schema(self):
        self.forget(self.add())
        path = self.folder / replay.GL
        original = path.rename(path.with_suffix(".saved"))
        path.symlink_to(original.resolve())
        self.reject()
        path.unlink()
        original.rename(path)
        self.execute(path, "CREATE TABLE extra(id INTEGER)")
        self.reject()

    def test_changed_pack_or_chart(self):
        self.forget(self.add())
        for path in (Path("library/packs/song"), next(Path("assets/stages").glob("*.json"))):
            original = path.read_bytes()
            path.write_bytes(b"wrong")
            self.reject()
            path.write_bytes(original)
        token = self.restore()
        path.write_bytes(b"wrong again")
        before = self.state()
        with self.assertRaisesRegex(ValueError, remove.CHANGED):
            self.delete(token)
        self.assertEqual(before, self.state())

    def test_changed_region(self):
        self.forget(self.add())
        self.execute(replay.JP, "UPDATE m_live SET bgm_path='different'")
        self.reject()

    def test_account_use(self):
        self.forget(self.add("card"))
        token = self.restore()
        self.execute("userdata.db", "CREATE TABLE u_deck(card_master_id_1 INTEGER)")
        self.execute("userdata.db", "INSERT INTO u_deck VALUES (?)", (self.expected["id"],))
        before = self.state()
        with self.assertRaisesRegex(ValueError, remove.USED):
            self.delete(token)
        self.assertEqual(before, self.state())

    def test_missing_banner_or_nonexistent_prior_card(self):
        banner = json.dumps({"gacha_appeals": [{"card_master_id": 81}]})
        sql = "INSERT INTO s_gacha VALUES (?,?)"
        for key in (2230615, 2230616, 2230617):
            self.execute("serverdata.db", sql, (key, banner))
        self.forget(self.add("card"))
        self.reject("card")
        for key in (2230615, 2230616, 2230617):
            self.execute(self.folder / "serverdata.db", sql, (key, banner))
        self.reject("card")

    def test_cancel_before_publication(self):
        self.forget(self.add())
        before = self.state()
        self.job.should_stop = lambda: True
        replay.run("live", self.job, self.params)
        self.assertEqual(before, self.state())
        self.assertEqual(remove.options(), [])

    def test_guard_real_writes(self):
        token = addon_store.verification.set(object())
        try:
            for action, args in ((addon_store.database, (replay.GL,)), (addon_store.store_file, ("no", b"x")),
                                 (addon_store.commit, ()), (addon_store.commit_removal, ("no",))):
                with self.assertRaises(RuntimeError):
                    action(*args)
        finally:
            addon_store.verification.reset(token)
