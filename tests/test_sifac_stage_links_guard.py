"""Install MV and Remove MV leave a song alone while the server plays a chosen SIFAC stage for it
(sifac_stage_links.require_own_stage; clientdb/upgrades/sifac_stage_links.go records the swap)."""

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import costume_management
import mv_song_remove as remover
import sifac_stage_links as links

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mv_pack_fixture import GL, Song, dump, install, make_stock, make_userdata, write_pack  # noqa: E402


class OwnStageGuardTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "runtime"
        self.root.mkdir()
        make_stock(self.root)
        make_userdata(self.root)
        stopped = patch.object(costume_management, "assert_server_stopped", lambda: None)
        stopped.start()
        self.addCleanup(stopped.stop)
        backups = patch.dict("os.environ", {"SUKUSTA_BACKUP_ROOT": str(self.base / "backups")})
        backups.start()
        self.addCleanup(backups.stop)

    def swapped(self, live_id, stage_id):
        """What the server writes when it swaps in a library stage (only the record matters here)."""
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute(f'CREATE TABLE IF NOT EXISTS "{links.APPLIED_TABLE}" (live_id INTEGER PRIMARY KEY, '
                       "stage_id TEXT NOT NULL, link TEXT NOT NULL, state TEXT NOT NULL)")
            if stage_id is None:
                db.execute(f'DELETE FROM "{links.APPLIED_TABLE}" WHERE live_id=?', (live_id,))
            else:
                db.execute(f'INSERT INTO "{links.APPLIED_TABLE}" VALUES (?, ?, ?, ?)', (live_id, stage_id, "{}", "{}"))

    def test_install_and_remove_wait_for_the_own_stage(self):
        song = Song(93004)
        pack = write_pack(self.base / "packs/93004-1.sifasmv", song)
        install(self.root, pack)
        self.assertEqual(remover.plan(self.root, 93004, pack_dirs=[])["blocked"], [])
        self.swapped(93004, "st004")
        before = dump(self.root)
        review = remover.plan(self.root, 93004, pack_dirs=[])
        self.assertEqual(review["blocked"], [links.OWN_STAGE_FIRST])
        with self.assertRaisesRegex(ValueError, "SIFAC stages"):
            remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        with self.assertRaisesRegex(ValueError, "SIFAC stages"):
            install(self.root, pack)
        self.assertEqual(dump(self.root), before)
        # Another song is not held back.
        other = write_pack(self.base / "packs/93005-1.sifasmv", Song(93005))
        install(self.root, other)
        # Back on its own stage (the server dropped the record): both work again.
        self.swapped(93004, None)
        install(self.root, pack)
        review = remover.plan(self.root, 93004, pack_dirs=[])
        self.assertEqual(review["blocked"], [])
        remover.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)


if __name__ == "__main__":
    unittest.main()
