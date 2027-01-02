"""Offline checks. Run from the checkout root with the pinned modtools present."""
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from adminui import nas_policy, serverctl
from docker.tools import runtime


class Process:
    def __init__(self, *_args, **_kwargs):
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = 0

    def wait(self, timeout):
        return self.code


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.game = runtime.Game(["server"], "/", {})
        for item in (patch.object(runtime.subprocess, "Popen", Process),
                     patch.object(self.game, "ready", self.game.is_running),
                     patch.object(serverctl, "_controller", self.game)):
            item.start()
            self.addCleanup(item.stop)
        self.game.launch()

    def test_shared_lease_restart_after_guard(self):
        game = self.game
        first = game.child
        with serverctl.whole_job_server() as job:
            with self.assertRaises(serverctl.BusyError):
                with serverctl.whole_job_server():
                    self.fail("second panel entered")
            with serverctl.installation_server(restart=True):
                self.assertFalse(game.is_running())
                self.assertFalse(game.launch())
            self.assertFalse(game.is_running())
            job.successful = True
        self.assertTrue(job.restarted)
        self.assertIsNot(first, game.child)
        self.assertTrue(game.is_running())

    def test_cancelled_and_failed_stay_off(self):
        game = self.game
        for fail in (False, True):
            game.launch()
            try:
                with serverctl.whole_job_server():
                    with serverctl.installation_server(restart=True):
                        if fail:
                            raise ValueError("failed")
            except ValueError:
                self.assertTrue(fail)
            self.assertFalse(game.is_running())

    def test_close_drains_job(self):
        game = self.game
        self.assertTrue(game.begin_job())
        thread = threading.Thread(target=game.close)
        thread.start()
        with game.lock:
            self.assertTrue(game.busy)
        game.finish_job(True)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertFalse(game.launch())
        self.assertFalse(game.is_running())

    def test_startup_blocks_jobs(self):
        with patch.object(self.game, "ready", return_value=False):
            self.assertFalse(self.game.begin_job())


class Storage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = self.root / "library"
        self.data = self.root / "data"
        for path in (self.library, self.data):
            path.mkdir()

    def test_link_and_special_files(self):
        outside = self.root / "secret"
        outside.write_text("private")
        member = self.library / "file.zip"
        for create in (lambda: member.symlink_to(outside), lambda: member.hardlink_to(outside),
                       lambda: os.mkfifo(member)):
            create()
            with self.assertRaises(RuntimeError):
                runtime.regular_tree(self.library)
            self.assertFalse(nas_policy.regular_addon(member))
            member.unlink()
        member.write_text("ordinary file")
        self.assertTrue(nas_policy.regular_addon(member))
        (self.library / "editor-copy").hardlink_to(member)
        runtime.regular_tree(self.library)
        self.assertFalse(nas_policy.regular_addon(member))

    def test_browse(self):
        from webtools import filebrowser
        with patch.multiple(filebrowser, allowed_roots=filebrowser.allowed_roots,
                            may_open=filebrowser.may_open, is_within_allowed=filebrowser.is_within_allowed,
                            list_dir=filebrowser.list_dir), patch.dict(os.environ, SUKUSTA_DIR=str(self.library)):
            runtime.restrict_library(filebrowser, self.library)
            (self.library / "bad").symlink_to(self.data, target_is_directory=True)
            (self.library / "DB.zip").write_bytes(b"SQLite format 3\x00")
            for name in ["bad/key", "config.json", "secret.pem", "DB.zip", "dir/../name",
                         "../library2", "/run/tools-secrets", "/data/config.json", "user.db", "file:/etc"]:
                self.assertFalse(filebrowser.may_open(self.library / name if ":" not in name else name), name)
            self.assertTrue(filebrowser.may_open(self.library / "out" / "model.unity"))
            self.assertNotIn("home", filebrowser.allowed_roots())
            with self.assertRaises(PermissionError):
                filebrowser.list_dir(self.data)
            with self.assertRaises(PermissionError):
                nas_policy.check_folder(self.library / "bad", self.library, self.data)

    def test_prepare_keeps_data(self):
        self.addCleanup(os.chdir, os.getcwd())
        seed = self.root / "seed"
        for region in ("gl", "jp"):
            folder = seed / "db" / region
            folder.mkdir(parents=True)
            (folder / "masterdata.db").write_text("original")
        with patch.dict(os.environ):
            runtime.prepare(self.data, self.library, seed)
            for name in ("assets/db/gl/masterdata.db", "webui/custom", "config.json"):
                (self.data / name).write_text("preserve")
            runtime.prepare(self.data, self.library, seed)
            for name in ("assets/db/gl/masterdata.db", "webui/custom", "config.json"):
                self.assertEqual((self.data / name).read_text(), "preserve")
            with self.assertRaises(RuntimeError):
                runtime.prepare(self.data, self.data, seed)

    def test_sql_limited_to_open_database(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        nas_policy.restrict_sql(db)
        db.executescript("CREATE TABLE t(a); INSERT INTO t VALUES (3); UPDATE t SET a=5;")
        self.assertEqual(db.execute("SELECT a FROM t").fetchone(), (5,))
        for sql in ("ATTACH DATABASE ':memory:' AS other", "PRAGMA writable_schema=1",
                    f"VACUUM INTO '{self.root / 'extra.db'}'"):
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute(sql)
        self.assertFalse((self.root / "extra.db").exists())


if __name__ == "__main__":
    unittest.main()
