"""Remove MV from the command line and the utility script's Developer Menu."""
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import costume_management
import mv_song_remove as remover

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mv_pack_fixture import GL, Song, install, make_stock, make_userdata, write_pack

REPO = Path(__file__).resolve().parents[1]


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "runtime"
        self.root.mkdir()
        make_stock(self.root)
        make_userdata(self.root)
        for patcher in (patch.object(costume_management, "assert_server_stopped", lambda: None),
                        patch.dict(os.environ, {"SUKUSTA_BACKUP_ROOT": str(self.base / "backups"),
                                                "HOME": str(self.base / "home")})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def main(self, *argv, answers=()):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("builtins.input", side_effect=list(answers)):
            code = remover.main(["--root", str(self.root), *argv])
        return code, out.getvalue(), err.getvalue()

    def installed(self):
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db:
            return db.execute("SELECT 1 FROM m_live WHERE live_id=93004").fetchone() is not None

    def test_list_review_and_remove_with_the_reviewed_token(self):
        install(self.root, write_pack(self.base / "Daring.sifasmv", Song(93004, suit=True)))
        code, out, _ = self.main("--list", "--json")
        self.assertEqual(code, 0)
        self.assertEqual([song["liveId"] for song in json.loads(out)], [93004])
        code, out, _ = self.main("--review", "93004", "--json")
        review = json.loads(out)
        self.assertEqual((code, review["blocked"], review["summary"]["source"]), (0, [], "record"))
        code, _, err = self.main("--remove", "93004", "--token", "0" * 64)
        self.assertEqual(code, 1)
        self.assertIn(remover.STALE, err)
        self.assertTrue(self.installed())
        code, out, _ = self.main("--remove", "93004", "--token", review["review_token"], "--json")
        result = json.loads(out)
        self.assertEqual((code, result["removed"], result["liveId"]), (0, True, 93004))
        self.assertFalse(self.installed())
        code, out, _ = self.main("--list")
        self.assertEqual((code, out), (0, ""))
        code, _, err = self.main("--review", "93004")
        self.assertEqual(code, 1)
        self.assertIn(remover.SELECT, err)

    def test_interactive_removal_needs_the_song_id_typed(self):
        install(self.root, write_pack(self.base / "Daring.sifasmv", Song(93004)))
        code, out, _ = self.main(answers=["1", "no"])
        self.assertEqual(code, 0)
        self.assertIn("1) 93004  Test MV", out)
        self.assertIn("Cancelled.", out)
        self.assertTrue(self.installed())
        code, out, _ = self.main(answers=["1", "93004"])
        self.assertEqual(code, 0)
        self.assertIn("Removed. Backup:", out)
        self.assertFalse(self.installed())
        code, out, _ = self.main()
        self.assertEqual((code, out.strip()), (0, "No MV installed from an MV file was found."))

    def test_closed_input_or_ctrl_c_cancels(self):
        install(self.root, write_pack(self.base / "Daring.sifasmv", Song(93004)))
        for answers in ([EOFError()], ["1", EOFError()], [KeyboardInterrupt()], ["1", KeyboardInterrupt()]):
            with self.subTest(answers=answers):
                code, out, err = self.main(answers=answers)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("Cancelled.", out)
                self.assertTrue(self.installed())

    def test_a_running_server_refuses_the_removal(self):
        install(self.root, write_pack(self.base / "Daring.sifasmv", Song(93004)))
        _, out, _ = self.main("--review", "93004", "--json")
        token = json.loads(out)["review_token"]

        def running():
            raise costume_management.ManagementError("The Elichika server is still running; deletion was not started")

        with patch.object(costume_management, "assert_server_stopped", running):
            code, _, err = self.main("--remove", "93004", "--token", token)
        self.assertEqual(code, 1)
        self.assertIn(remover.STOP_SERVER, err)
        self.assertTrue(self.installed())

    def test_a_console_that_cannot_show_every_character_still_prints_the_review(self):
        """Japanese Windows (cp932) cannot encode the separator the review uses: it prints "?" instead of failing."""
        import subprocess

        install(self.root, write_pack(self.base / "Daring.sifasmv", Song(93004, suit=True)))
        environment = dict(os.environ, PYTHONIOENCODING="cp932")
        listed = subprocess.run([sys.executable, "-B", str(REPO / "mv_song_remove.py"), "--root", str(self.root),
                                 "--review", "93004"], capture_output=True, env=environment, cwd=str(self.base))
        self.assertEqual(listed.returncode, 0, listed.stderr.decode("cp932", "replace"))
        self.assertIn(b"token: ", listed.stdout)
        self.assertNotIn("\xb7".encode("utf-8"), listed.stdout)


class UtilityMenuTests(unittest.TestCase):
    def test_developer_menu_runs_remove_mv_after_stopping_the_server(self):
        script = (REPO / "elichika_utility.sh").read_text(encoding="utf-8")
        menu = script[script.index('echo "==== Developer Menu ===="'):]
        self.assertIn('echo "14. Remove an installed MV"', menu)
        case = re.search(r"\n\s*14\)\n(.*?);;", menu, re.S)
        self.assertIsNotNone(case)
        steps = [line.strip() for line in case[1].splitlines() if line.strip()]
        self.assertEqual(steps[:3], ["clear", "stop_server", "python3 mv_song_remove.py"])


if __name__ == "__main__":
    unittest.main()
