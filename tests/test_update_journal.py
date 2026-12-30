"""The update scripts must keep the accounts of a server that was killed while it was saving."""
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# stands for every program that must not really run: nothing is killed, downloaded or built
STUB = """#!/bin/sh
case "$(basename "$0")" in
pgrep) exit 1 ;;
go) cp "$STUB_SERVER" elichika ;;
curl)
    case "$*" in
    *install.sh*) cat "$STUB_INSTALLER" ;;
    *) exit 1 ;;
    esac ;;
esac
exit 0
"""

# opens the database like the real server, so it uses up the journal
SERVER = """#!/usr/bin/env python3
import sqlite3
database = sqlite3.connect('userdata.db')
database.execute('CREATE TABLE IF NOT EXISTS u_new (id INTEGER)')
database.commit()
"""

INSTALLER = """rm -rf "$INSTALL_NAME"
mkdir -p "$INSTALL_NAME/assets/db"
cp "$STUB_SERVER" "$INSTALL_NAME/elichika"
"""


@unittest.skipUnless(shutil.which("bash"), "requires bash")
class UpdateScriptTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory)
        self.install = self.directory / "elichika3"
        for name in (".git", "assets/db"):
            (self.install / name).mkdir(parents=True)
        self.tools = self.directory / "tools"
        self.tools.mkdir()
        for name in ("pkill", "pgrep", "git", "go", "curl", "sleep"):
            self.write(self.tools / name, STUB)
        self.write(self.directory / "server", SERVER)
        self.write(self.directory / "installer", INSTALLER)
        self.write(self.install / "elichika", SERVER)

    def write(self, path, contents):
        path.write_text(contents, encoding="utf-8")
        path.chmod(0o755)

    def killed_while_saving(self):
        running = self.directory / "running.db"
        database = sqlite3.connect(running, isolation_level=None)
        self.addCleanup(database.close)
        database.execute("CREATE TABLE u_test (id INTEGER PRIMARY KEY, value TEXT)")
        database.execute("CREATE INDEX i_test ON u_test (value)")
        database.execute("BEGIN")
        database.executemany("INSERT INTO u_test VALUES (?, ?)", ((i, f"saved{i}") for i in range(5000)))
        database.execute("COMMIT")
        # a small cache makes SQLite write to the database before the commit
        database.execute("PRAGMA cache_size = 10")
        database.execute("BEGIN")
        database.execute("UPDATE u_test SET value = 'unfinished' || id")
        database.execute("DELETE FROM u_test WHERE id % 3 = 0")
        for suffix in ("", "-journal"):
            shutil.copyfile(f"{running}{suffix}", self.install / f"userdata.db{suffix}")

    def run_script(self, script):
        environment = {
            **os.environ,
            "PATH": f"{self.tools}{os.pathsep}{os.environ['PATH']}",
            "STUB_SERVER": str(self.directory / "server"),
            "STUB_INSTALLER": str(self.directory / "installer"),
        }
        return subprocess.run(["bash", str(ROOT / "bin" / script)], cwd=self.install, env=environment,
                              capture_output=True, text=True, timeout=120)

    def update(self, script):
        result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([path.name for path in self.directory.glob("*journal*") if "running" not in path.name], [])

    def check(self, path=None):
        database = sqlite3.connect(path or self.install / "userdata.db")
        self.addCleanup(database.close)
        self.assertEqual(database.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertEqual(database.execute("SELECT count(*) FROM u_test WHERE value LIKE 'saved%'").fetchone(), (5000,))

    def test_update_undoes_the_unfinished_write(self):
        self.killed_while_saving()
        self.update("update.sh")
        self.check()

    def test_reinstallation_undoes_the_unfinished_write(self):
        self.killed_while_saving()
        self.update("basic_update.sh")
        self.check()

    def test_older_journal_is_not_used(self):
        self.killed_while_saving()
        (self.install / "userdata.db-journal").rename(self.directory / "old")
        with sqlite3.connect(self.directory / "good.db") as database:
            database.execute("CREATE TABLE u_test (id INTEGER PRIMARY KEY, value TEXT)")
            database.executemany("INSERT INTO u_test VALUES (?, ?)", ((i, f"saved{i}") for i in range(5000)))
        database.close()
        shutil.copyfile(self.directory / "good.db", self.install / "userdata.db")
        # the updated server is killed while it is saving
        self.write(self.directory / "server", f"#!/bin/sh\ncp '{self.directory}/old' userdata.db-journal\n")
        self.update("update.sh")
        self.check()

    def stop_before_the_database_is_put_back(self, script, backup):
        # Termux is closed, or the phone turned off, between the journal and its database
        self.write(self.tools / "mv", f"""#!/bin/sh
for last; do :; done
case "$last" in userdata.db|*/userdata.db) kill -9 $PPID; exit 1 ;; esac
exec {shutil.which("mv")} "$@"
""")
        self.assertNotEqual(self.run_script(script).returncode, 0)
        (self.tools / "mv").unlink()
        self.assertFalse((self.install / "userdata.db").exists())
        # opening the backup would use up its journal
        for suffix in ("", "-journal"):
            shutil.copyfile(f"{backup}{suffix}", self.directory / f"copied.db{suffix}")
        self.check(self.directory / "copied.db")

    def test_a_stop_between_the_two_files_keeps_the_backup(self):
        backup = self.directory / "userdata.db.temp"
        self.killed_while_saving()
        self.stop_before_the_database_is_put_back("basic_update.sh", backup)
        self.stop_before_the_database_is_put_back("basic_update.sh", backup)  # the next update puts it back first
        self.update("basic_update.sh")
        self.check()

    def test_a_stop_before_the_next_update_keeps_the_backup(self):
        backup = self.directory / "userdata.db.backup"
        self.killed_while_saving()
        for suffix in ("", "-journal"):
            (self.install / f"userdata.db{suffix}").rename(f"{backup}{suffix}")
        self.stop_before_the_database_is_put_back("update.sh", backup)
        self.update("update.sh")
        self.check()

    def check_failure(self, script, backup):
        self.killed_while_saving()
        result = self.run_script(script)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"{backup}\n", result.stderr)
        self.assertIn(f"{backup}-journal\n", result.stderr)

    def test_a_failed_update_names_both_files(self):
        self.write(self.tools / "go", "#!/bin/sh\nexit 1\n")
        self.check_failure("update.sh", "userdata.db.backup")

    def test_a_failed_reinstallation_names_both_files(self):
        self.write(self.directory / "installer", 'rm -rf "$INSTALL_NAME"\n')
        self.check_failure("basic_update.sh", "userdata.db.temp")


if __name__ == "__main__":
    unittest.main()
