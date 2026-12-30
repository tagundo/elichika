"""The payload builds reorder the costumes after the Japanese content is in the Global database."""
from contextlib import closing
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import payload_db_upgrade
from tests import validate_jp_global_content as content

SCRIPT = ROOT / "bin/fix_outfit_order.py"
SUITS = "CREATE TABLE m_suit(id INTEGER PRIMARY KEY,display_order INTEGER); INSERT INTO m_suit VALUES(100011001,1),(5,2),(6,9);"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class OutfitOrderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        spec = importlib.util.spec_from_file_location("payload_fixture", ROOT / "android/ci/generate_server_config_payload.py")
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        fixture.generate(self.root / "runtime")
        self.runtime = self.root / "runtime"
        self.gl, self.jp = (self.runtime / f"assets/db/{region}/masterdata.db" for region in ("gl", "jp"))
        self.write(self.jp, SUITS)
        self.write(self.gl, SUITS + f"UPDATE elichika_jp_global_merge SET source_sha='{sha(self.jp)}';")

    def write(self, path, script):
        with closing(sqlite3.connect(path)) as db:
            db.executescript(script)
            db.commit()

    def rows(self, path, query):
        with closing(sqlite3.connect(path)) as db:
            return db.execute(query).fetchall()

    def order(self):
        return subprocess.run([sys.executable, "-B", str(SCRIPT)], cwd=self.runtime, check=True, capture_output=True, text=True).stdout

    def accepted(self):
        """What the build check and what the installer say about the pair of databases. They must agree."""
        with closing(sqlite3.connect(self.gl)) as db:
            try:
                build = bool(content.check_marker(db, self.jp, {}, self.gl))
            except AssertionError:
                build = False
        try:
            installer = len(payload_db_upgrade._coverage(self.runtime)) == 7
        except payload_db_upgrade.UpgradeError as error:
            self.assertEqual(str(error), "INCOMING_JP_GLOBAL_COVERAGE_INVALID")
            installer = False
        self.assertEqual(build, installer)
        return build

    def test_a_complete_import_stays_complete(self):
        self.assertTrue(self.accepted())
        before = sha(self.jp)
        self.order()
        for path in (self.gl, self.jp):
            self.assertEqual(self.rows(path, "SELECT id,display_order FROM m_suit ORDER BY display_order"), [(6, 1), (5, 8), (100011001, 9)])
        self.assertNotEqual(sha(self.jp), before)
        self.assertTrue(self.accepted())
        done = sha(self.gl), sha(self.jp)
        self.order()      # newest first already
        self.assertEqual((sha(self.gl), sha(self.jp)), done)

    def test_an_import_that_was_not_complete_is_not_called_complete(self):
        self.write(self.gl, "UPDATE elichika_jp_global_merge SET source_sha='" + "1" * 64 + "';")
        self.order()
        self.assertEqual(self.rows(self.gl, "SELECT source_sha FROM elichika_jp_global_merge"), [("1" * 64,)])
        self.assertFalse(self.accepted())
        # Nor does the note of a running server make a payload of it.
        self.gl.with_name(".jp-global-checked.json").write_text(json.dumps({self.gl.name: ["1" * 64, sha(self.jp)]}))
        self.assertFalse(self.accepted())

    def test_databases_without_an_import_are_ordered_too(self):
        self.write(self.gl, "DROP TABLE elichika_jp_global_merge;")
        self.assertIn("no JP import to keep", self.order())
        self.assertEqual(self.rows(self.jp, "SELECT id FROM m_suit ORDER BY display_order LIMIT 1"), [(6,)])
        shutil.rmtree(self.jp.parent)
        self.write(self.gl, "DROP TABLE m_suit;" + SUITS)
        self.order()
        self.assertEqual(self.rows(self.gl, "SELECT id FROM m_suit ORDER BY display_order LIMIT 1"), [(6,)])


if __name__ == "__main__":
    unittest.main()
