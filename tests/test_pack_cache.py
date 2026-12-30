"""Clear Pack Cache deletes what the game downloads again and nothing else; costumes without files are listed."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adminui import i18n  # noqa: E402
from adminui.tools import reset  # noqa: E402

SCHEMA = """
CREATE TABLE m_asset_pack(pack_name TEXT PRIMARY KEY, auto_delete INTEGER);
CREATE TABLE metapack(metapack_name TEXT PRIMARY KEY, file_size INTEGER, category INTEGER);
CREATE TABLE m_asset_package_mapping(package_key TEXT, pack_name TEXT, file_size INTEGER, metapack_name TEXT,
  metapack_offset INTEGER, category INTEGER, PRIMARY KEY(package_key, pack_name));
CREATE TABLE m_asset_sound(sheet_name TEXT PRIMARY KEY, acb_pack_name TEXT, awb_pack_name TEXT);
CREATE TABLE m_movie(pavement TEXT PRIMARY KEY, pack_name TEXT);
CREATE TABLE member_model(asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER);
CREATE TABLE texture(asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER);
CREATE TABLE live_timeline(asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER);
CREATE TABLE member_model_dependency(asset_path TEXT, dependency TEXT);
"""
# (pack, table, asset, package, metapack) of the game, as its own catalogs have them
STOCK = (("aaaa01", "member_model", "Q9", "suit:1", None), ("aaaa02", "texture", "v", "main", "meta01"),
         ("aaaa03", "sound", "music_1", "music:1", None), ("aaaa04", "awb", "music_1", "music:1", None),
         ("aaaa05", "sound", "story_1", "story:1", None), ("aaaa06", "movie", "c89", "main", None),
         ("aaaa07", "live_timeline", "tl", "live:1", None))
SIZE = 100


class Job:
    lang = None

    def __init__(self, stop=False):
        self.lines, self.stop = [], stop

    def log(self, line):
        self.lines.append(line)

    def progress(self, *_):
        pass

    def should_stop(self):
        return self.stop


class PackCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "서버 100%"
        self.root.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("SUKUSTA_DIR", "PREFIX"):
            os.environ.pop(name, None)
        self.offers = reset._offers
        source = patch.object(reset, "_offers", return_value=True)  # nothing here uses the network
        source.start()
        self.addCleanup(source.stop)
        self.packs = self.root / "library/packs"
        self.config(cdn_cache_dir=str(self.packs))
        for name in reset.CATALOGS:
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(name)) as db:
                db.executescript(SCHEMA)
                db.execute("INSERT INTO metapack VALUES('meta01',?,1)", (SIZE * 9,))
                for row in STOCK:
                    self.register(db, *row, keys=(77, -5))
                db.commit()
        for region in ("gl", "jp"):
            with closing(sqlite3.connect(f"assets/db/{region}/masterdata.db")) as db:
                db.execute("CREATE TABLE m_suit(id INTEGER PRIMARY KEY, member_m_id, name, model_asset_path, "
                           "thumbnail_image_asset_path)")
                db.execute("CREATE TABLE m_suit_view(suit_master_id, model_asset_path)")
                db.execute("INSERT INTO m_suit VALUES(1,1,'k.suit_name_1','Q9','v')")
                db.commit()
        for path in ("gl/dictionary_en_k", "gl/dictionary_ko_k", "jp/dictionary_ja_k"):
            with closing(sqlite3.connect(f"assets/db/{path}.db")) as db:
                db.execute("CREATE TABLE m_dictionary(id, message)")
                db.commit()

    def config(self, **values):
        Path("config.json").write_text(json.dumps({"cdn_server": "https://cdn.example/static/", **values}))

    @staticmethod
    def register(db, pack, table, asset, package, metapack=None, keys=(0, 0)):
        """The rows of a pack; keys (0, 0) as every installer writes them."""
        db.execute("INSERT INTO m_asset_pack VALUES(?,'0')", (pack,))
        db.execute("INSERT INTO m_asset_package_mapping VALUES(?,?,?,?,0,1)", (package, pack, SIZE, metapack))
        if table == "sound":
            db.execute("INSERT INTO m_asset_sound VALUES(?,?,NULL)", (asset, pack))
        elif table == "awb":
            db.execute("UPDATE m_asset_sound SET awb_pack_name=? WHERE sheet_name=?", (pack, asset))
        elif table == "movie":
            db.execute("INSERT INTO m_movie VALUES(?,?)", (asset, pack))
        else:
            db.execute(f"INSERT INTO {table} VALUES(?,?,'0',?,?,?)", (asset, pack, SIZE, *map(str, keys)))

    def install(self, *rows, catalogs=reset.CATALOGS):
        for name in catalogs:
            with closing(sqlite3.connect(name)) as db:
                for row in rows:
                    self.register(db, *row)
                db.commit()

    def write(self, folder, *names, size=SIZE):
        folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            (folder / name).write_bytes(bytes(size))

    def left(self, folder=None):
        folder = folder or self.packs
        return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if not path.is_dir())

    MODS = (("jacket", "texture", "9f8e7d6c", "main"), ("emblem", "texture", "1f8e7d6c", "main"),
            ("musica", "sound", "music_9", "music:9"), ("sabiaa", "sound", "music_9s", "main"),
            ("videoa", "movie", "8d2c11aa", "live_movie:9_prime"), ("daring", "live_timeline", "77aa12ff", "live:9"),
            ("0a1b2c3dbody", "member_model", "11112222", "suit:900"), ("0_thumb", "texture", "55aa12ff", "main"),
            ("mvstudio_0123456789abcdef_0123456789ab", "live_timeline", "§x9", "live:10"))

    def fill(self, folder):
        """The game's files, mods with every kind of name, and what is neither."""
        self.install(*self.MODS)
        self.write(folder, *(row[0] for row in STOCK if row[0] != "aaaa07"), *(row[0] for row in self.MODS))
        self.write(folder / "pac0", "aaaa07", "bbbb99")  # a bucket of a dump; a pack no catalog lists
        self.write(folder, "meta01", size=SIZE * 9)
        self.write(folder, "sifacstage_st011_v1_0123456789abcdef", "0123456789abcdef0123456789abcdef", "ccremovedcostume")

    def test_only_game_files_go_in_every_folder_layout(self):
        kept = sorted(["pac0/bbbb99", "sifacstage_st011_v1_0123456789abcdef", "0123456789abcdef0123456789abcdef",
                       "ccremovedcostume", *(row[0] for row in self.MODS)])
        self.fill(self.packs)  # Android, Mac and iPhone: the packs folder of the shared library
        summary = reset.run_clear_packs(Job(), {})
        self.assertEqual(self.left(), kept)
        unused = " Files that belong to nothing installed: 3 (0 MB). Tick “Also delete files of removed mods” to delete them."
        self.assertEqual(summary, "Downloaded game files deleted: 8 (0 MB freed). Mod files kept: 10. "
                                  "The game downloads what it needs again." + unused)
        self.assertEqual(reset.run_clear_packs(Job(), {}),
                         "There are no downloaded game files to delete. Mod files kept: 10." + unused)

    def test_the_pc_layout_keeps_the_server_files_too(self):
        self.config(cdn_cache_dir="")
        static = self.root / "static"
        self.fill(static)
        for version in ("0123456789abcdef", "fedcba9876543210"):
            self.write(static / version, "masterdata_a_ko", "aaaa01")
        self.write(static / "assets", "jacket", "aaaa02")
        with patch.object(reset, "running_on_android", return_value=False):
            reset.run_clear_packs(Job(), {})
        left = self.left(static)
        self.assertIn("0123456789abcdef/aaaa01", left)
        self.assertIn("assets/jacket", left)
        self.assertNotIn("assets/aaaa02", left)
        self.assertFalse({row[0] for row in STOCK} & set(left))
        self.assertTrue({row[0] for row in self.MODS} <= set(left))

    def test_the_folder_is_the_one_the_server_uses(self):
        android = "~/storage/downloads/sukusta/packs"
        home = Path(os.path.expanduser("~"))
        for config, library, phone, expected in (
                ({"cdn_cache_dir": "/x/packs"}, "", False, Path("/x/packs")), ({"cdn_cache_dir": "own"}, "", False, self.root / "own"),
                ({}, "", False, self.root / "static"), ({"cdn_cache_dir": None}, "", False, self.root / "static"),
                ({"cdn_cache_dir": android}, "", False, self.root / "static"),
                ({"cdn_cache_dir": android}, "", True, home / android[2:]), ({"cdn_cache_dir": ""}, "", True, home / android[2:]),
                ({}, "/lib", False, Path("/lib/packs")), ({"cdn_cache_dir": "/x"}, "/lib", False, Path("/x"))):
            with self.subTest(config=config, library=library, phone=phone), \
                    patch.dict(os.environ, {"SUKUSTA_DIR": library}), \
                    patch.object(reset, "running_on_android", return_value=phone):
                self.assertEqual(reset._pack_dir(config), str(expected))

    def test_the_iphone_app_reads_its_own_folders(self):
        """The iPhone app never changes the working directory; its import hook gives the paths."""
        import subprocess
        files = self.costume(900, 1, "Dress ")
        self.write(self.packs, "aaaa01", "jacket", "bbbb99")
        (self.packs / files[0]).unlink()
        script = """
import sys, types
sys.path[:0] = [sys.argv[1], sys.argv[1] + '/ios/python']
from elichika_ios.scoped_imports import ScopedImports
hook = ScopedImports(sys.argv[1], sys.argv[2], sys.argv[3]); hook.install()
from adminui.tools import reset
reset._offers = lambda url, size: True
job = types.SimpleNamespace(lang='en', log=print, progress=lambda *a: None, should_stop=lambda: False)
print(reset.run_missing_costumes(job, {})); print(reset.run_clear_packs(job, {}))
"""
        done = subprocess.run([sys.executable, "-B", "-c", script, str(ROOT), str(self.root), str(self.root / "library")],
                              cwd="/", capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("gone: 1", done.stdout)
        self.assertIn("deleted: 1 ", done.stdout)
        self.assertEqual(self.left(), sorted(["bbbb99", "jacket", *files[1:]]))

    def test_a_mod_that_only_one_catalog_knows_is_kept(self):
        for number, catalog in enumerate(reset.CATALOGS):
            name = f"modsx{number}"
            self.install((name, "member_model", f"aaaa000{number}", f"suit:{900 + number}"), catalogs=[catalog])
            self.write(self.packs, name)
        self.write(self.packs, "aaaa01")
        reset.run_clear_packs(Job(), {})
        self.assertEqual(self.left(), [f"modsx{number}" for number in range(8)])

    def test_nothing_goes_when_a_catalog_cannot_be_read(self):
        self.fill(self.packs)
        before = self.left()
        for number, catalog in enumerate((reset.CATALOGS[0], reset.CATALOGS[-1])):
            original = Path(catalog).read_bytes()
            for broken in (None, b"", b"no database" * 500, original[:len(original) // 2],
                           original[:100] + b"\xff" * (len(original) - 100)):
                Path(catalog).unlink()
                if broken is not None:
                    Path(catalog).write_bytes(broken)
                job = Job()
                job.lang = ("ko", "ja")[number]
                with self.subTest(catalog=catalog, broken=broken and broken[:12]), self.assertRaises(ValueError) as raised:
                    reset.run_clear_packs(job, {})
                self.assertIn(Path(catalog).name, str(raised.exception))
                self.assertIn(("지우지 않았습니다", "削除していません")[number], str(raised.exception))
                self.assertEqual(self.left(), before)
                Path(catalog).write_bytes(original)
        with closing(sqlite3.connect(reset.CATALOGS[4])) as db:  # readable, but with nothing in it
            rows = db.execute("SELECT * FROM m_asset_package_mapping").fetchall()
            db.execute("DELETE FROM m_asset_package_mapping")
            db.commit()
            with self.assertRaisesRegex(ValueError, "asset_i_ko.db cannot be read"):
                reset.run_clear_packs(Job(), {"unused": True})
            self.assertEqual(self.left(), before)
            db.executemany("INSERT INTO m_asset_package_mapping VALUES(?,?,?,?,?,?)", rows)
            db.commit()
        reset.run_clear_packs(Job(), {})
        self.assertLess(len(self.left()), len(before))

    def test_a_mod_whose_row_was_lost_with_a_damaged_page_is_kept(self):
        for catalog in reset.CATALOGS:  # the package list still names the pack, its asset table no longer does
            with closing(sqlite3.connect(catalog)) as db:
                db.execute("INSERT INTO m_asset_package_mapping VALUES('main','jacket',?,NULL,0,8)", (SIZE,))
                db.commit()
        self.write(self.packs, "jacket", "aaaa01")
        reset.run_clear_packs(Job(), {})
        self.assertEqual(self.left(), ["jacket"])

    def test_a_damaged_name_is_a_damaged_catalog(self):
        self.costume(900, 1, "Dress ")
        self.write(self.packs, "aaaa01")
        with closing(sqlite3.connect(reset.CATALOGS[2])) as db:
            db.execute("UPDATE member_model SET pack_name=CAST(x'ff31' AS TEXT) WHERE pack_name IN ('aaaa01','900body')")
            db.commit()
        with self.assertRaisesRegex(ValueError, "asset_a_zh.db cannot be read"):
            reset.run_missing_costumes(Job(), {})
        reset.run_clear_packs(Job(), {"unused": True, "damaged": True})
        self.assertEqual(self.left(), ["900body", "900face", "900open", "900thumb"])

    def test_nothing_goes_without_a_source_to_download_from(self):
        self.write(self.packs, "aaaa01")
        for source in ("elichika", "elichika_tls", "", None, 5, "https://", "http://", "http:///static/", "ftp://a.example/",
                       "http://a.example:x/", "http://127.0.0.1:8080/static/", "http://localhost:8080/static",
                       "http://0.0.0.0:8080/", "https://me@a.example/", "https://a.example/?x=1"):
            self.config(cdn_cache_dir=str(self.packs), cdn_server=source)
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "no download source"):
                reset.run_clear_packs(Job(), {})
        for text in ("{", "[]", '"x"'):
            Path("config.json").write_text(text)
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "config.json cannot be read"):
                reset.run_clear_packs(Job(), {})
        self.assertEqual(self.left(), ["aaaa01"])

    def test_a_changed_game_file_and_unfinished_downloads(self):
        self.write(self.packs, "aaaa01", "aaaa02", ".tmp-old", ".tmp-new", ".gl-preview-1", "aaaa03.part",
                   ".meta01.metapack.part", ".nomedia", "my.part")
        self.write(self.packs, "aaaa05", size=SIZE + 1)
        with closing(sqlite3.connect(reset.CATALOGS[3])) as db:  # a tool that put other bytes under a game name
            db.execute("UPDATE m_asset_package_mapping SET file_size=5 WHERE pack_name='aaaa02'")
            db.commit()
        for path in self.packs.iterdir():
            if path.name != ".tmp-new":
                os.utime(path, (1, 1))
        os.symlink(self.packs / "aaaa02", self.packs / "aaaa04")
        job = Job()
        summary = reset.run_clear_packs(job, {})
        self.assertEqual(self.left(), [".nomedia", ".tmp-new", "aaaa02", "aaaa04", "aaaa05", "my.part"])
        self.assertIn("aaaa05", job.lines)
        self.assertIn("deleted: 5", summary)
        self.assertIn("wrong size, damaged or replaced by hand: 1 (0 MB)", summary)

    def test_damaged_downloads_go_and_files_replaced_by_hand_only_on_request(self):
        """The server keeps what it once stored, so a broken download stays broken until its file is deleted."""
        def fill():
            self.write(self.packs, "aaaa01", size=0)
            (self.packs / "aaaa03").write_bytes(b"\n<!DOCTYPE html><title>Log in</title>")
            (self.packs / "aaaa04").write_bytes(b"<html>" + bytes(SIZE * 2))
            self.write(self.packs, "aaaa05", size=SIZE // 2)
            self.write(self.packs, "aaaa06", size=SIZE * 2)
            self.write(self.packs, "aaaa07", "jacket")
        fill()
        summary = reset.run_clear_packs(Job(), {"damaged": False})
        self.assertEqual(self.left(), ["aaaa05", "aaaa06", "jacket"])
        self.assertIn("deleted: 4", summary)
        self.assertIn("by hand: 2", summary)
        fill()
        summary = reset.run_clear_packs(Job(), {"damaged": True})
        self.assertEqual(self.left(), ["jacket"])
        self.assertNotIn("by hand", summary)

    def test_packs_of_an_sql_file_are_kept(self):
        """Its rows can look like the game's: a second sound file, keys of its own, a new size under a game name."""
        from adminui.tools import installers
        library = self.root / "library"
        (library / "addons").mkdir(parents=True)
        (library / "addons/asset.mod.sql").write_text("""
INSERT INTO m_asset_sound VALUES('so_mod','songaa','songab');INSERT INTO m_asset_pack VALUES('songaa',0);
INSERT INTO m_asset_package_mapping VALUES('music:99999','songaa',100,NULL,0,0);
INSERT INTO m_asset_package_mapping VALUES('music:99999','songab',100,NULL,0,0);
INSERT INTO texture VALUES('zz1','pictur',0,100,123456,654321);
INSERT INTO m_asset_package_mapping VALUES('main','pictur',100,NULL,0,8);
UPDATE m_asset_package_mapping SET file_size=200 WHERE pack_name='aaaa07';
UPDATE live_timeline SET size=200 WHERE pack_name='aaaa07'""")
        os.environ["SUKUSTA_DIR"] = str(library)
        with patch.object(os, "system", return_value=0):
            self.assertIn("installed 1/1", installers.run_db(Job(), {"addon": ["asset.mod.sql"], "stop_server": False}))
        self.write(self.packs, "songaa", "songab", "pictur", "aaaa01")
        self.write(self.packs, "aaaa07", size=200)
        reset.run_clear_packs(Job(), {"damaged": True, "unused": True})
        self.assertEqual(self.left(), ["aaaa07", "pictur", "songaa", "songab"])
        Path("imported_packs.json").write_text("{")
        with self.assertRaisesRegex(ValueError, "imported_packs.json cannot be read"):
            reset.run_clear_packs(Job(), {})

    def test_an_sql_file_that_fails_says_so(self):
        from adminui.tools import installers
        library = self.root / "library"
        (library / "addons").mkdir(parents=True)
        os.environ["SUKUSTA_DIR"] = str(library)
        with closing(sqlite3.connect(reset.CATALOGS[3])) as db:
            db.execute("INSERT INTO m_asset_pack VALUES('only_here',0)")
            db.commit()
        before = {name: Path(name).read_bytes() for name in reset.CATALOGS}
        for text, message, changed in (
                ("INSERT INTO m_asset_pack VALUES('aaaa01',0)", "nothing was changed: UNIQUE", 0),
                ("INSERT INTO m_asset_pack VALUES('only_here',0)", "applied to asset_i_en.db: UNIQUE", 7)):
            (library / "addons/asset.x.sql").write_text(text)
            with self.subTest(text=text), patch.object(os, "system", return_value=0), \
                    self.assertRaisesRegex(ValueError, "^asset.x.sql: .*" + message):
                installers.run_db(Job(), {"addon": ["asset.x.sql"], "stop_server": False})
            self.assertEqual(sum(Path(name).read_bytes() != data for name, data in before.items()), changed)

    def test_the_catalogs_from_before_every_mod_decide_where_an_app_keeps_them(self):
        import gzip
        import hashlib
        stock = {name: Path(name).read_bytes() for name in reset.CATALOGS}
        for name in reset.CATALOGS:  # an .sql file of an earlier version, which nothing has written down
            with closing(sqlite3.connect(name)) as db:
                db.execute("INSERT INTO texture VALUES('zz1','pictur',0,100,123456,654321)")
                db.execute("INSERT INTO m_asset_package_mapping VALUES('main','pictur',100,NULL,0,8)")
                db.commit()
        folder = self.root / ".payload-upgrade/baseline-files"
        folder.mkdir(parents=True)
        with closing(sqlite3.connect(self.root / ".payload-upgrade/baseline.sqlite")) as db:
            db.execute("CREATE TABLE files(file TEXT PRIMARY KEY,sha256 TEXT,bytes INTEGER,snapshot TEXT,codec TEXT,"
                       "compressed_sha256 TEXT,compressed_bytes INTEGER)")
            for name, data in stock.items():
                packed, sha = gzip.compress(data), lambda value: hashlib.sha256(value).hexdigest()
                (folder / (sha(name.encode()) + ".stock")).write_bytes(packed)
                db.execute("INSERT INTO files VALUES(?,?,?,?,'gzip',?,?)", (
                    name, sha(data), len(data), sha(name.encode()) + ".stock", sha(packed), len(packed)))
            db.commit()
        self.write(self.packs, "pictur", "aaaa01", "aaaa07")
        reset.run_clear_packs(Job(), {"unused": True})
        self.assertEqual(self.left(), ["pictur"])
        for path in folder.iterdir():  # copies that cannot be read: the other rules decide
            path.write_bytes(b"x")
        self.write(self.packs, "aaaa01")
        reset.run_clear_packs(Job(), {})
        self.assertNotIn("aaaa01", self.left())

    def test_files_of_removed_mods_go_on_request(self):
        self.fill(self.packs)
        self.write(self.packs / ".elichika-quarantine/0123", "0a1b2c3dbody", "aaaa01")  # Remove Clone, Remove MV
        self.write(self.packs / "pac0/.elichika-quarantine/4567", "clonebody")
        self.write(self.packs / "encrypted", "my_own_output")  # another tool's folder
        before = self.left()
        summary = reset.run_clear_packs(Job(), {"unused": False})
        self.assertIn("nothing installed: 6 (0 MB)", summary)
        gone = {*(row[0] for row in STOCK if row[0] != "aaaa07"), "pac0/aaaa07", "meta01"}
        self.assertEqual(self.left(), sorted(set(before) - gone))
        self.assertIn("deleted: 6", reset.run_clear_packs(Job(), {"unused": True}))
        self.assertEqual(self.left(), sorted([*(row[0] for row in self.MODS), "encrypted/my_own_output",
                                              "sifacstage_st011_v1_0123456789abcdef"]))
        self.assertFalse((self.packs / ".elichika-quarantine").exists())
        self.assertFalse((self.packs / "pac0/.elichika-quarantine").exists())

    def test_leftovers_of_a_stopped_download(self):
        """The archive.org download puts its files into a folder of its own; the app can end in the middle."""
        self.write(self.packs / ".elichika-download-old1", "selection.sqlite3", "asset-ab12", "asset-cd34")
        self.write(self.packs, ".restore-ab12.part", ".sifacstage-1.tmp", "jacket")
        self.install(("jacket", "texture", "9f8e7d6c", "main"))
        for path in self.packs.rglob("*"):
            os.utime(path, (1, 1))
        self.write(self.packs / ".elichika-download-new2", "selection.sqlite3", "asset-ef56")  # running now
        os.utime(self.packs / ".elichika-download-new2/selection.sqlite3", (1, 1))
        self.write(self.packs, ".restore-cd34.part")
        summary = reset.run_clear_packs(Job(), {})
        self.assertEqual(self.left(), [".elichika-download-new2/asset-ef56", ".elichika-download-new2/selection.sqlite3",
                                       ".restore-cd34.part", "jacket"])
        self.assertEqual(sorted(path.name for path in self.packs.iterdir() if path.is_dir()), [".elichika-download-new2"])
        self.assertIn("deleted: 5 (0 MB freed). Mod files kept: 1.", summary)

    def test_a_linked_folder_is_named_and_left_alone(self):
        self.write(self.root / "drive", "aaaa01")
        self.write(self.packs, "aaaa02")
        os.symlink(self.root / "drive", self.packs / "big")
        self.assertIn("Linked folders were left out: big", reset.run_clear_packs(Job(), {}))
        self.assertEqual(self.left(self.root / "drive"), ["aaaa01"])

    def test_the_source_is_asked_for_a_file_before_any_goes(self):
        import http.server
        import threading
        answers = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self, body):
                code, length, get = answers["mode"]
                self.send_response(code if self.command == "GET" or get is None else get)
                if length is not None:
                    self.send_header("Content-Length", str(length))
                self.end_headers()
                if body:
                    self.wfile.write(bytes(answers.get("body", length or 0)))
            def do_GET(self):
                self.answer(True)
            def do_HEAD(self):
                self.answer(False)
            def log_message(self, *_):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        source = f"http://127.0.0.1:{server.server_port}/static/"
        self.config(cdn_cache_dir=str(self.packs), cdn_server=source)
        with patch.object(reset, "_offers", self.offers):
            for mode, body, good in (((200, SIZE, None), 0, True), ((200, SIZE, 405), 0, True), ((200, None, None), SIZE, True),
                                     ((200, 47, None), 0, False), ((404, 0, None), 0, False), ((502, 0, None), 0, False),
                                     ((200, None, None), 47, False)):
                answers.update(mode=mode, body=body or mode[1] or 0)
                self.write(self.packs, "aaaa01", "aaaa03", "jacket")
                with self.subTest(mode=mode, body=body):
                    if good:
                        reset.run_clear_packs(Job(), {})
                        self.assertEqual(self.left(), ["jacket"])
                    else:
                        with self.assertRaisesRegex(ValueError, "127.0.0.1.* does not offer these files"):
                            reset.run_clear_packs(Job(), {})
                        self.assertEqual(self.left(), ["aaaa01", "aaaa03", "jacket"])
            server.shutdown()
            server.server_close()
            with self.assertRaisesRegex(ValueError, "does not offer these files"):
                reset.run_clear_packs(Job(), {})
            self.assertEqual(self.left(), ["aaaa01", "aaaa03", "jacket"])
            # its own address under another name, as a player's settings can have it
            self.config(cdn_cache_dir=str(self.packs), cdn_server=source, server_address=f"0.0.0.0:{server.server_port}")
            with self.assertRaisesRegex(ValueError, "no download source"):
                reset.run_clear_packs(Job(), {})

    def test_the_default_source_is_the_servers(self):
        self.assertIn(f'DefaultCdnServer = "{reset.DEFAULT_SOURCE}"', (ROOT / "config/runtime.go").read_text(encoding="utf-8"))

    def test_a_stopped_job_stops(self):
        self.write(self.packs, "aaaa01")
        reset.run_clear_packs(Job(stop=True), {})
        self.assertEqual(self.left(), ["aaaa01"])

    # ---- costumes without files

    def costume(self, suit, member, name, catalogs=reset.CATALOGS):
        """A costume with a private face, a second body and a picture."""
        self.install((f"{suit}body", "member_model", f"b{suit}", f"suit:{suit}"), (f"{suit}open", "member_model", f"o{suit}", f"suit:{suit}"),
                     (f"{suit}face", "member_model", f"f{suit}", f"suit:{suit}"), (f"{suit}thumb", "texture", f"t{suit}", "main"),
                     catalogs=catalogs)
        for catalog in catalogs:
            with closing(sqlite3.connect(catalog)) as db:
                db.executemany("INSERT INTO member_model_dependency VALUES(?,?)", [(f"b{suit}", f"f{suit}"), (f"b{suit}", "stock")])
                db.commit()
        for region in ("gl", "jp"):
            with closing(sqlite3.connect(f"assets/db/{region}/masterdata.db")) as db:
                db.execute("INSERT INTO m_suit VALUES(?,?,?,?,?)", (suit, member, f"k.suit_name_{suit}", f"b{suit}", f"t{suit}"))
                db.execute("INSERT INTO m_suit_view VALUES(?,?)", (suit, f"o{suit}"))
                db.commit()
        for path in ("gl/dictionary_en_k", "gl/dictionary_ko_k", "jp/dictionary_ja_k"):
            with closing(sqlite3.connect(f"assets/db/{path}.db")) as db:
                db.execute("INSERT INTO m_dictionary VALUES(?,?)", (f"suit_name_{suit}", name + path[-4:-2]))
                db.commit()
        files = [f"{suit}{part}" for part in ("body", "open", "face", "thumb")]
        self.write(self.packs, *files)
        return files

    def test_costumes_without_files_are_listed_and_nothing_changes(self):
        files = self.costume(900, 1, "Dress ") + self.costume(901, 101, "Coat ", catalogs=reset.CATALOGS[:3])
        self.assertEqual(reset.run_missing_costumes(Job(), {}), "All installed costumes have their files.")
        for name in files:
            (self.packs / name).rename(self.root / name)
            before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
            job = Job()
            result = reset.run_missing_costumes(job, {})
            expected = "Honoka Kousaka · Dress en" if name.startswith("900") else "Chika Takami · Coat en"
            self.assertEqual(result, "Costumes whose files are gone: 1. Install them again from their ZIP, "
                                     "or clone them again: " + expected)
            self.assertEqual(job.lines, [expected])
            self.assertEqual({path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}, before)
            # static/ (a pack the server has not moved yet) and a bucket count as present
            self.write(self.root / "static" if "body" in name else self.packs / "pac1", name)
            self.assertEqual(reset.run_missing_costumes(Job(), {}), "All installed costumes have their files.")
        (self.root / "static/900body").unlink()
        (self.root / "static/901body").unlink()
        job = Job()
        job.lang = "ko"
        self.assertIn("2개 있습니다. ZIP으로 다시 설치하거나 다시 복제하세요: Honoka Kousaka · Dress ko, Chika", reset.run_missing_costumes(job, {}))
        Path(reset.CATALOGS[1]).write_bytes(b"x" * 5000)
        with self.assertRaisesRegex(ValueError, "asset_a_ko.db cannot be read"):
            reset.run_missing_costumes(Job(), {})

    def test_a_linked_file_is_there_and_a_damaged_one_is_not(self):
        files = self.costume(900, 1, "Dress ")
        drive = self.root / "drive"
        drive.mkdir()
        (self.packs / files[0]).rename(drive / files[0])
        os.symlink(drive, self.packs / "more")  # the server follows both kinds of links
        (self.packs / files[1]).rename(drive / "elsewhere")
        os.symlink(drive / "elsewhere", self.packs / files[1])
        os.symlink(self.packs, drive / "back")  # a circle ends
        self.assertEqual(reset.run_missing_costumes(Job(), {}), "All installed costumes have their files.")
        for size in (0, SIZE - 1):
            self.write(self.packs, files[2], size=size)
            with self.subTest(size=size):
                self.assertIn("gone: 1", reset.run_missing_costumes(Job(), {}))
        (self.packs / files[2]).unlink()
        os.symlink(drive / "nowhere", self.packs / files[2])
        self.assertIn("gone: 1", reset.run_missing_costumes(Job(), {}))

    def test_the_old_loss_is_found_and_the_new_tool_does_not_repeat_it(self):
        self.costume(900, 1, "Dress ")
        self.write(self.packs, "aaaa01")
        reset.run_clear_packs(Job(), {})
        self.assertEqual(reset.run_missing_costumes(Job(), {}), "All installed costumes have their files.")
        for path in self.packs.iterdir():  # what the tool did before
            path.unlink()
        self.assertIn("gone: 1", reset.run_missing_costumes(Job(), {}))

    def test_every_checkbox_does_something(self):
        from adminui.tools import registry

        class Asked(dict):
            def get(self, name, default=None):
                self[name] = True
                return default

        self.write(self.packs, "aaaa01")
        for tool in ("clear_packs", "missing_costumes"):
            with self.subTest(tool=tool):
                asked, entry = Asked(), registry.get_tool(tool)
                entry["run"](Job(), asked)
                self.assertEqual({field["name"] for field in entry.get("fields", ())}, set(asked))

    def test_every_sentence_is_translated(self):
        from adminui.tools import registry
        tools = [registry.get_tool(name) for name in ("clear_packs", "missing_costumes")]
        sentences = [value for name, value in vars(reset).items() if name.isupper() and isinstance(value, str) and ". " in value + " "
                     and " " in value] + [tool[key] for tool in tools for key in ("label", "description")]
        self.assertEqual(len(sentences), 15)
        for sentence in sentences:
            for language in ("ko", "ja"):
                translated = i18n.tr(sentence, language)
                self.assertNotEqual(translated, sentence)
                self.assertEqual(sorted(re.findall(r"{\w+}", translated)), sorted(re.findall(r"{\w+}", sentence)))


REAL = Path(os.environ.get("ELICHIKA_GAME_DB", ROOT / "assets/db")).resolve()


@unittest.skipUnless(all((REAL / name.removeprefix("assets/db/")).is_file() for name in reset.CATALOGS),
                     "needs the game's catalogs")
class RealCatalogTests(unittest.TestCase):
    def test_every_pack_of_the_game_and_only_those_can_be_downloaded(self):
        self.addCleanup(os.chdir, os.getcwd())
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            os.makedirs("assets")
            os.symlink(REAL, "assets/db")
            names = set()
            for catalog in reset.CATALOGS:
                with closing(reset._catalog(catalog)) as db:
                    names.update(name for name, in db.execute("SELECT metapack_name FROM metapack UNION SELECT pack_name "
                                                              "FROM m_asset_pack"))
            self.assertGreater(len(names), 200000)
            self.assertTrue(all(reset.GAME_NAME.fullmatch(name) for name in names))
            self.assertEqual(set(reset._known(names | {"jacket", "emblem"})[0]), names)
            os.chdir("/")


if __name__ == "__main__":
    unittest.main()
