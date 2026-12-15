"""Exercise the embedded instrumentation verifier with a distinct served SQLite DB."""
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import textwrap
import unittest
import zlib


class ViewerCatalogTest(unittest.TestCase):
    def test_served_database_needs_a_complete_matching_stream(self):
        source, = (Path(__file__).resolve().parents[1] / "android/app/src/androidTest").rglob("ViewerPersistenceTest.kt")
        script = source.read_text().split('private val goManifestInspectionScript = """', 1)[1].split('""".trimIndent()', 1)[0]
        namespace = {}
        exec(textwrap.dedent(script), namespace)
        check = namespace["check_served_catalog"]
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        raw = work / "asset_i_ko.db"
        output = work / "served"
        with sqlite3.connect(raw) as db:
            db.execute("CREATE TABLE mappings(v BLOB)")
            db.execute("INSERT INTO mappings VALUES(randomblob(150000))")
            db.commit()
            data = raw.read_bytes()
            db.execute("INSERT INTO mappings VALUES('retained locally')")
        self.assertNotEqual(raw.read_bytes(), data)
        digest = hashlib.sha1(data).hexdigest()
        keys = [int(digest[i:i+8], 16) ^ key for i, key in
                zip((0, 8, 16), (0x49e66da3, 0x59e1e89a, 0x24ebb207))]
        compressed = bytearray(zlib.compress(data, wbits=-15))
        for n in range(len(compressed)):
            compressed[n] ^= (keys[0] ^ keys[1] ^ keys[2]) >> 24
            keys = [(k * 214013 + 2531011) % 2**32 for k in keys]
        output.write_bytes(compressed)
        check(output, digest, raw)
        for damaged in (compressed[:-1], compressed + b"extra", b"garbage"):
            output.write_bytes(damaged)
            with self.assertRaises((zlib.error, AssertionError)):
                check(output, digest, raw)
