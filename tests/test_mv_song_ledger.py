"""Install records that let Remove MV undo a pack install exactly."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

import mv_song_ledger as ledger
import mv_song_pack

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mv_pack_fixture import GL, STOCK_MAIN_VERSION, Song, install, make_stock, write_pack


def _master(root):
    return closing(sqlite3.connect(Path(root, GL, "masterdata.db")))


class CatalogEncodingTests(unittest.TestCase):
    def test_round_trip_checks_the_digest_and_bounds_the_size(self):
        raw = json.dumps({"format": "x", "catalogs": {}}).encode()
        digest = sha256(raw).hexdigest()
        blob = ledger.encode(raw)
        self.assertEqual(ledger.decode(blob, digest), {"format": "x", "catalogs": {}})
        self.assertIsNone(ledger.decode(blob, "0" * 64))
        self.assertIsNone(ledger.decode(b"not zlib", digest))
        self.assertIsNone(ledger.decode(None, digest))
        bomb = zlib.compress(b" " * (ledger.MAX_JSON + 10))
        self.assertIsNone(ledger.decode(bomb, sha256(b" " * (ledger.MAX_JSON + 10)).hexdigest()))
        listed = zlib.compress(b"[1]")
        self.assertIsNone(ledger.decode(listed, sha256(b"[1]").hexdigest()))
        with self.assertRaises(ValueError):
            ledger.encode(b"")


class InstallRecordTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "runtime"
        self.root.mkdir()
        make_stock(self.root)

    def entries(self):
        with _master(self.root) as db:
            return ledger.entries(db)

    def test_install_records_catalog_files_and_original_main_header(self):
        song = Song(93004, suit=True, jacket=True)
        pack = write_pack(self.base / "song.sifasmv", song, review=True)
        install(self.root, pack)
        entry, = self.entries()
        self.assertEqual((entry["live_id"], entry["digest"], entry["state"], entry["revision"], entry["target"]),
                         (93004, song.digest, "installed", 1, "standalone"))
        self.assertEqual(entry["pack_sha256"], sha256(pack.read_bytes()).hexdigest())
        self.assertEqual((entry["pack_file"], entry["pack_name"]), ("song.sifasmv", "Test MV"))
        self.assertEqual(ledger.decode(entry["catalog"], entry["digest"]), song.delta)
        expected = {relative: [len(data), sha256(data).hexdigest()] for relative, data in song.files.items()}
        review = [path for path in entry["files"] if path.startswith("native-stage-review/9300401/")]
        self.assertEqual(review, [f"native-stage-review/9300401/{song.digest}.json"])
        self.assertEqual({path: value for path, value in entry["files"].items() if path not in review}, expected)
        for relative, (size, digest) in entry["files"].items():
            self.assertEqual(sha256((self.root / relative).read_bytes()).hexdigest(), digest)
            self.assertEqual((self.root / relative).stat().st_size, size)
        with _master(self.root) as db:
            origins = ledger.origins(db)
        self.assertEqual(sorted(origins), sorted(f"asset_{p}_{l}.db" for p in "ai" for l in ("en", "ko", "zh")))
        self.assertEqual({(value["version"], value["pack_num"]) for value in origins.values()},
                         {(STOCK_MAIN_VERSION, 3)})

    def test_reinstall_leaves_every_catalog_byte_for_byte_unchanged(self):
        pack = write_pack(self.base / "song.sifasmv", Song(93004, suit=True))
        install(self.root, pack)
        catalogs = sorted((self.root / GL).glob("*.db"))
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in catalogs]
        result = install(self.root, pack)
        self.assertEqual(result["catalog"]["inserted"] + result["catalog"]["updated"], 0)
        self.assertEqual([(path.read_bytes(), path.stat().st_mtime_ns) for path in catalogs], before)

    def test_update_keeps_the_old_version_and_every_listed_predecessor(self):
        first = Song(93004, suit=True)
        install(self.root, write_pack(self.base / "r1.sifasmv", first))
        never = Song(93004, revision=2, variants={"timeline": "x"})
        second = Song(93004, revision=3, variants={"timeline": "b"})
        install(self.root, write_pack(self.base / "r3.sifasmv", second, predecessors=[first, never]))
        states = {entry["digest"]: (entry["state"], bool(entry["files"])) for entry in self.entries()}
        self.assertEqual(states, {second.digest: ("installed", True), first.digest: ("predecessor", True),
                                  never.digest: ("predecessor", False)})
        with _master(self.root) as db:
            catalogs = {entry["digest"]: ledger.decode(entry["catalog"], entry["digest"])
                        for entry in ledger.entries(db)}
        self.assertEqual(catalogs[never.digest], never.delta)

    def test_interrupted_install_stays_pending_with_its_published_files(self):
        song = Song(93004)
        pack = write_pack(self.base / "song.sifasmv", song)
        real = mv_song_pack.apply_delta

        def stop_after_publishing(root, delta, **options):
            if not options.get("dry_run"):
                raise OSError("power lost")
            return real(root, delta, **options)

        with patch.object(mv_song_pack, "apply_delta", side_effect=stop_after_publishing):
            with self.assertRaises(OSError):
                install(self.root, pack)
        entry, = self.entries()
        self.assertEqual((entry["state"], entry["digest"]), ("pending", song.digest))
        self.assertTrue(all((self.root / relative).is_file() for relative in entry["files"]))
        with _master(self.root) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM m_live WHERE live_id=93004").fetchone())
        install(self.root, pack)
        entry, = self.entries()
        self.assertEqual(entry["state"], "installed")

    def test_original_main_header_is_recorded_once_and_a_refused_install_writes_nothing(self):
        install(self.root, write_pack(self.base / "a.sifasmv", Song(93004)))
        with _master(self.root) as db:
            first = ledger.origins(db)
        install(self.root, write_pack(self.base / "b.sifasmv", Song(93005, title="Other")))
        with _master(self.root) as db:
            self.assertEqual(ledger.origins(db), first)
            self.assertEqual(len(ledger.entries(db)), 2)
            # Another tool already put a different song at 93006.
            db.execute("CREATE TEMP TABLE other AS SELECT * FROM m_live WHERE live_id=93005")
            db.execute("UPDATE other SET live_id=93006, name='Elsewhere', display_order=display_order+77")
            db.execute("INSERT INTO m_live SELECT * FROM other")
            db.commit()
        catalogs = sorted((self.root / GL).glob("*.db"))
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in catalogs]
        files = sorted(path for path in self.root.rglob("*") if path.is_file() and path.suffix != ".db")
        with self.assertRaisesRegex(ValueError, "Conflicting installed row"):
            install(self.root, write_pack(self.base / "c.sifasmv", Song(93006)))
        self.assertEqual([(path.read_bytes(), path.stat().st_mtime_ns) for path in catalogs], before)
        self.assertEqual(sorted(path for path in self.root.rglob("*") if path.is_file() and path.suffix != ".db"),
                         files)

    def test_pending_record_needs_a_matching_catalog_and_skips_a_runtime_without_one(self):
        song = Song(93004)
        record = {"catalog": song.catalog, "files": {}}
        empty = self.base / "empty"
        empty.mkdir()
        self.assertFalse(ledger.record_pending(empty, 93004, song.digest, record))
        with self.assertRaises(ValueError):
            ledger.record_pending(self.root, 93004, "0" * 64, record)
        with self.assertRaises(ValueError):
            ledger.record_pending(self.root, 93004, song.digest, {**record, "files": {"../x": [1, "0" * 64]}})
        self.assertTrue(ledger.record_pending(self.root, 93004, song.digest, record))
        self.assertFalse(ledger.record_pending(self.root, 93004, song.digest, record))


if __name__ == "__main__":
    unittest.main()
