"""The real server with SIFAC songs of the Japanese game, and the requests its client makes for them.

Needs SIFAC_TEST_SERVER (the server program built from this tree), SIFAC_TEST_DATABASES (the folder assets/db/gl of a
server that was started once, with jp beside it), SIFAC_TEST_KIT and SIFAC_TEST_UNITS; see test_sifac_install.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import mv_studio_manage as manage  # noqa: E402
import sifac_catalog as catalog  # noqa: E402
import sifac_install as sifac  # noqa: E402
import sifac_region  # noqa: E402
import sifac_units as units  # noqa: E402
import sifas_asset_crypto  # noqa: E402
from tests.android_release_smoke import Client  # noqa: E402
from tests.test_mv_studio_manage import closing_db, query  # noqa: E402
from tests.test_sifac_install import DATABASES, KIT, UNITS, Report, digests  # noqa: E402

SERVER = os.environ.get("SIFAC_TEST_SERVER")
SONG, STAGE, OWN_STAGE = 93220, 1900000003, 1900000011
LISTS = ("m_asset_package", "m_asset_package_mapping", "m_asset_pack")


class Converter(units.Converter):
    """The real Android files. The iOS ones only have to differ: this test has an Android client."""

    def __init__(self):
        import sifac_ios_bodies
        self._build = sifac_ios_bodies.build

    def pack(self, source, target):
        return self._write(Path(source).read_bytes(), target)

    def body(self, row, source, difference, target, *, ios):
        made = self._build(row, source, difference, target, ios=False)
        return self._write(Path(target).read_bytes(), target) if ios else made

    def _write(self, data, target):
        Path(target).write_bytes(data + b"iOS")
        return hashlib.sha256(data + b"iOS").hexdigest(), len(data) + 3


def files_of(data):
    """{database: SHA-1 of the clear file} of a client manifest."""
    at, texts = 20, []

    def text():
        nonlocal at
        size = data[at]
        at += 1 + size
        return data[at - size:at].decode()
    version, _ = text(), text()
    count, at = data[at], at + 1
    texts = [(text(), text()) for _ in range(count)]
    return version, dict(texts)


@unittest.skipUnless(SERVER and DATABASES and KIT and UNITS, "needs SIFAC_TEST_SERVER, _DATABASES, _KIT and _UNITS")
class ServerCase(unittest.TestCase):
    def program(self):
        return SERVER

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=os.environ.get("SIFAC_TEST_TEMP"))
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root / "assets/stages").mkdir(parents=True)
        for path in (ROOT / "assets").iterdir():
            if path.name not in ("db", "stages", ".git"):
                (self.root / "assets" / path.name).symlink_to(path)
        for path in (ROOT / "assets/stages").iterdir():
            (self.root / "assets/stages" / path.name).symlink_to(path)
        for region in manage.REGIONS:
            shutil.copytree(Path(DATABASES).parent / region, self.root / "assets/db" / region)
        for name in ("server init jsons", "webui", "publickey.pem", "privatekey.pem", "yumemichi_userdata.db", "dictionary"):
            if (ROOT / name).exists():
                (self.root / name).symlink_to(ROOT / name)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.address = "127.0.0.1:%d" % probe.getsockname()[1]
        (self.root / "config.json").write_text(json.dumps(
            {"server_address": self.address, "locales": "ja,ko", "cdn_cache": False, "tutorial": False}))
        self.server, self.executable, self.lost = None, self.program(), {}
        self.addCleanup(self.stop)

    def environment(self, **more):
        # Without git the server takes the databases for prepared ones, as in the apps.
        return {"PATH": "", "HOME": str(self.root), "TMPDIR": tempfile.gettempdir(), "GOMAXPROCS": "2", **more}

    def start(self):
        token = secrets.token_hex(16)
        self.log = open(self.root / "server.log", "ab")
        self.server = subprocess.Popen([self.executable], cwd=self.root, env=self.environment(ELICHIKA_READY_TOKEN=token),
                                       stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(2400):
            self.assertIsNone(self.server.poll(), (self.root / "server.log").read_text(errors="replace")[-3000:])
            try:
                if json.loads(self.get("/_elichika/ready"))["token"] == token:
                    return
            except (OSError, ValueError):
                time.sleep(.25)
        self.fail("The server did not become ready")

    def stop(self):
        if self.server:
            server, self.server = self.server, None
            ended = server.poll()
            server.terminate()
            server.wait(60)
            self.log.close()
            self.assertIsNone(ended, "The server ended before it was asked to")

    def get(self, path):
        with urllib.request.urlopen("http://" + self.address + path if path.startswith("/") else path, timeout=60) as answer:
            return answer.read()

    def required(self, region):
        """How many packs the game's own archive has to have for a region, and their hash."""
        result = subprocess.run([self.executable, "archive_required", region, "android", "all"], cwd=self.root,
                                env=self.environment(), capture_output=True, check=True)
        lines = [line for line in result.stdout.splitlines() if line.startswith(b"ELICHIKA_ARCHIVE")]
        self.assertTrue(lines)
        return [(line.count(b'"') // 2, hashlib.sha256(line).hexdigest()) for line in lines]

    def databases(self, region):
        return digests(self.root / "assets/db" / region)

    def manifests(self, region):
        """{manifest: (version, {database: SHA-1})}, what a client compares with its own copies."""
        return {path.name: files_of(path.read_bytes()) for path in (self.root / "assets/db" / region).glob("masterdata_*")}

    def served(self, region, phase):
        """{catalog: path} of the asset catalogs a client gets from the server, opened as the game opens them."""
        result = {}
        for manifest, (version, files) in self.manifests(region).items():
            name = "asset_" + manifest.removeprefix("masterdata_") + ".db"
            keys = [key ^ int(files[name][at:at + 8], 16) for key, at in ((0x49e66da3, 0), (0x59e1e89a, 8), (0x24ebb207, 16))]
            data = bytearray(self.get(f"/static/{version}/{name}"))
            sifas_asset_crypto.crypt_section(data, *keys)
            clear = zlib.decompressobj(-15).decompress(data)
            self.assertEqual(hashlib.sha1(clear).hexdigest(), files[name])
            result[name] = self.root / "served" / phase / name
            result[name].parent.mkdir(parents=True, exist_ok=True)
            result[name].write_bytes(clear)
            with closing_db(result[name]) as db:
                db.execute("ATTACH ? AS installed", (str(self.root / "assets/db" / region / name),))
                rows, all_rows = (db.execute(f"SELECT count(*) FROM {schema}.m_asset_package_mapping").fetchone()[0]
                                  for schema in ("main", "installed"))
                # A pack that was left out must not be named by anything a client looks up. The pinned list for
                # unchanged Global databases leaves out the pack of one Japanese background, songs or not.
                lost = {(table, pack) for table, column in manage._pack_columns(db, "main") if table not in LISTS
                        for pack, in db.execute(f"SELECT DISTINCT {column} FROM main.{table} WHERE {column} IN (SELECT "
                                                "pack_name FROM installed.m_asset_package_mapping EXCEPT SELECT pack_name "
                                                "FROM main.m_asset_package_mapping)")}
                known = self.lost.setdefault(name, lost)
                self.assertLessEqual(lost, known, name)
                self.assertLessEqual({table for table, _ in known}, set() if self.changed else {"background"}, name)
            print(f"{phase} {name}: {all_rows} rows installed, {rows} served, {len(lost)} lookups lost their pack", flush=True)
        return result

    def changes(self, before, after):
        """{catalog: {table: (rows that are gone, new rows)}}, without tables that are the same."""
        result = {}
        for name, path in after.items():
            with closing_db(path) as db:
                db.execute("ATTACH ? AS before", (str(before[name]),))
                for table in LISTS:
                    rows = [set(db.execute(f"SELECT * FROM {a}.{table} EXCEPT SELECT * FROM {b}.{table}"))
                            for a, b in (("before", "main"), ("main", "before"))]
                    if any(rows):
                        result.setdefault(name, {})[table] = rows
        return result

    def assert_only_the_song_is_new(self, before, after):
        changed = self.changes(before, after)
        self.assertEqual(changed.keys(), after.keys())
        keys = {f"music:{SONG}", *(f"live:{SONG * 100 + number}" for number in (1, 2, 3)), f"live:{STAGE}", f"live:{OWN_STAGE}"}
        for name, tables in changed.items():
            self.assertEqual({row[0] for row in tables["m_asset_package"][0]}, {"main"})  # its version
            self.assertLessEqual({row[0] for row in tables["m_asset_package"][1]}, {"main", *keys})
            gone, new = tables["m_asset_package_mapping"]
            self.assertEqual(gone, set(), name)
            self.assertTrue(all(row[0] in keys or row[0] == "main" and row[1].startswith(catalog.OWN) for row in new), name)
            self.assertEqual(tables["m_asset_pack"][0], set())
            self.assertTrue(all(row[0].startswith(catalog.OWN) for row in tables["m_asset_pack"][1]))

    def install(self, region):
        kit = sifac_region.regional(catalog.Kit(KIT), self.root, region)
        work = units.Preparation(self.root, kit, kit.catalog.with_stages(["0220", "st003"]), android=True,
                                 packs=sifac.known_packs(self.root, region), converter=Converter())
        work.run(Report(), folders=[UNITS], download=False)
        self.assertTrue(sifac.install(self.root, work))
        self.files = work.files

    def login(self, language):
        client = Client(language, ROOT / "publickey.pem")
        client.server = "http://" + self.address
        client.create()
        client.login()
        return client

    def package(self, region, key):
        language = manage.REGIONS[region][-1]
        return dict(query(self.root / f"assets/db/{region}/asset_a_{language}.db",
                          "SELECT pack_name,file_size FROM m_asset_package_mapping WHERE package_key=?", (key,)))

    def download(self, client, region, *keys):
        """Ask for the packs of the packages like the game does and fetch the ones that no CDN has."""
        for key in keys:
            packs = self.package(region, key)
            self.assertTrue(packs, key)
            urls = client.request("/asset/getPackUrl", {"pack_names": list(packs)})["url_list"]
            for (pack, size), url in zip(packs.items(), urls, strict=True):
                own = pack.startswith(catalog.OWN)
                self.assertEqual(url.startswith(f"http://{self.address}/static/"), own, (key, pack, url))
                if own:
                    data = self.get(url)
                    self.assertEqual([hashlib.sha256(data).hexdigest(), len(data)], self.files["static/" + pack], (key, pack))
                    self.assertEqual(len(data), size)

    def play(self, client, slot):
        """Save a formation and start the MV as the game does. The order of a dictionary's values is key, value."""
        members = [1, 1, 2, 5]
        saved = client.request("/liveMv/saveDeck", {
            "live_master_id": SONG, "live_mv_deck_type": 2, "member_master_id_by_pos": members,
            "suit_master_id_by_pos": [1, 100011001, 2, 100051001], "view_status_by_pos": [1, 1, 2, 1]})
        decks = saved["user_model"]["user_live_mv_deck_custom_by_id"]
        self.assertIn(SONG, decks)
        started = client.request("/liveMv/start", {"live_master_id": SONG, "live_mv_deck_type": 2, "stage_master_id": slot})
        self.assertGreater(started["uniq_id"], 0)

    @staticmethod
    def live(difficulty):
        return {"live_difficulty_id": difficulty, "deck_id": 1, "partner_user_id": 0, "partner_card_master_id": 0,
                "lp_magnification": 1, "is_auto_play": False}


class ServerTests(ServerCase):
    """A server without an app around it. Its Global databases are the game's own until SIFAC songs come."""
    reference, changed = "verified the content of JP a", False

    def test_the_japanese_game_gets_its_song_and_the_global_one_stays_as_it_was(self):
        self.start()
        stock = self.login("ja").request("/live/start", self.live(10001101))
        lists = {region: self.served(region, "before") for region in manage.REGIONS}
        self.stop()
        state = {region: (self.databases(region), self.manifests(region)) for region in manage.REGIONS}
        wanted = {region: self.required(region) for region in manage.REGIONS}

        self.install("jp")
        self.assertTrue(sifac.choose(self.root, "0220", "st003", sifac.HALL, region="jp"))
        self.start()
        # No byte of the Global databases, the record of the merge included, and no row of the six served lists.
        self.assertEqual(self.databases("gl"), state["gl"][0])
        self.assertEqual(self.changes(lists["gl"], self.served("gl", "jp-song")), {})
        self.assert_only_the_song_is_new(lists["jp"], self.served("jp", "jp-song"))
        self.assertNotEqual(self.manifests("jp"), state["jp"][1])
        client = self.login("ja")
        version, files = self.manifests("jp")["masterdata_a_ja"]
        self.assertEqual(files_of(self.get(f"/static/{version}/masterdata_a_ja")), (version, files))
        for name in ("masterdata.db", "asset_a_ja.db", "dictionary_ja_k.db"):
            clear = (self.root / "assets/db/jp" / name).read_bytes()
            self.assertEqual(files[name], hashlib.sha1(clear).hexdigest())
            self.assertGreater(len(self.get(f"/static/{version}/{name}")), 1000)
        client.request("/live/fetchLiveMusicSelect", None)
        slots = dict(query(self.root / "assets/db/jp/masterdata.db", "SELECT mv.live_stage_master_id,asset.id FROM m_live_mv mv "
                           "JOIN m_live_3d_asset asset ON asset.id=mv.live_3d_asset_master_id WHERE mv.live_id=?", (SONG,)))
        self.assertEqual(slots, {1000702: 9322002, 1000801: 9322001, 1000601: 9322003})
        self.download(client, "jp", f"music:{SONG}", "live:9322001", "live:9322002", "live:9322003", f"live:{STAGE}",
                      f"live:{OWN_STAGE}")
        jacket, chorus = query(self.root / "assets/db/jp/masterdata.db",
                               "SELECT jacket_asset_path,chorus_bgm_path FROM m_live WHERE live_id=?", (SONG,))[0]
        assets = self.root / "assets/db/jp/asset_a_ja.db"
        shown = {pack for row in query(assets, "SELECT pack_name,NULL FROM texture WHERE asset_path=? UNION SELECT acb_pack_name,"
                                       "awb_pack_name FROM m_asset_sound WHERE sheet_name=?", (jacket, chorus)) for pack in row if pack}
        self.assertEqual({pack for pack in self.package("jp", "main") if pack.startswith(catalog.OWN)}, shown)
        for slot in slots:
            self.play(client, slot)
        live = client.request("/live/start", self.live(SONG * 1000 + 301))["live"]
        self.assertEqual(live["live_stage"]["live_difficulty_id"], SONG * 1000 + 301)
        again = self.login("ja").request("/live/start", self.live(10001101))
        self.assertEqual(*(answer["live"]["live_stage"]["live_notes"] and [
            (note["id"], note["call_time"], note["note_position"]) for note in answer["live"]["live_stage"]["live_notes"]]
            for answer in (stock, again)))
        self.login("ko").request("/live/start", self.live(10001101))
        self.stop()
        self.assertEqual({region: self.required(region) for region in manage.REGIONS}, wanted)

        # The Global game beside it: nothing of the Japanese one changes, and both are served.
        japanese = self.databases("jp"), self.manifests("jp")
        self.install("gl")
        self.start()
        self.assertEqual((self.databases("jp"), self.manifests("jp")), japanese)
        both = self.served("gl", "both-songs")
        if self.changed:  # Otherwise the first change of these databases also turns the simplest list off.
            self.assert_only_the_song_is_new(lists["gl"], both)
        self.download(self.login("ko"), "gl", f"music:{SONG}", "live:9322001", f"live:{OWN_STAGE}")
        self.download(self.login("ja"), "jp", "live:9322002", f"live:{STAGE}")
        self.stop()
        installed = self.databases("gl")

        # The Japanese songs go again, then the Global ones.
        self.assertEqual(sifac.remove(self.root, region="jp"), [])
        self.start()
        self.assertEqual(self.databases("gl"), installed)
        self.assertEqual(self.changes(both, self.served("gl", "gl-song")), {})
        self.assertEqual(self.changes(lists["jp"], self.served("jp", "gl-song")), {})
        self.login("ja").request("/live/start", self.live(10001101))
        self.download(self.login("ko"), "gl", "live:9322001")
        self.stop()
        self.assertEqual(sifac.remove(self.root), [])
        self.start()
        self.assertEqual(self.changes(lists["gl"], self.served("gl", "after")), {})
        self.login("ko").request("/live/start", self.live(10001101))
        self.stop()
        text = (self.root / "server.log").read_text(errors="replace")
        self.assertEqual(re.findall(r"(?im)^.*(?:panic|JP-to-GL content upgrade failed|JP [ai] differs).*$", text), [])
        self.assertIn(self.reference, text)
        self.assertEqual(list(self.root.glob(".jp-reference-*")), [])


class AppServerTests(ServerTests):
    """The server of the Mac app, which carries the untouched databases, with a local change in the Global ones."""
    reference, changed = "using verified app bundle reference for GL downloads", True

    def program(self):
        resources = self.root.parent / (self.root.name + "-app") / "Elichika.app/Contents/Resources"
        self.addCleanup(shutil.rmtree, resources.parents[2])
        program = resources / "runtime/any/bin" / Path(SERVER).name
        program.parent.mkdir(parents=True)
        shutil.copy2(SERVER, program)
        (resources / "payload/assets/db/jp").mkdir(parents=True)
        for platform in "ai":
            shutil.copy(Path(DATABASES).parent / f"jp/asset_{platform}_ja.db", resources / "payload/assets/db/jp")
        with closing_db(self.root / "assets/db/gl/masterdata.db") as db:
            db.execute("CREATE TABLE local_edit (x TEXT)")  # Such a change alone turns the simplest list off.
        return str(program)


class RemovedSongTests(ServerCase):
    """GL and JP share the accounts, not the songs: a player can have begun a chart that is not there at the next login."""

    def again(self, client, language, resume, last, formation):
        """Log in as a client of that region and compare what it is told about the song."""
        client.language = language
        answer = client.login()
        model = answer["user_model"]
        offered, decks = answer["live_resume"], model["user_live_mv_deck_custom_by_id"]
        self.assertEqual((offered and offered["live_difficulty_id"], model["user_status"]["last_live_difficulty_id"], SONG in decks),
                         (resume, last, formation), language)

    def test_a_song_that_is_not_there_never_stops_a_login(self):
        chart, first = SONG * 1000 + 301, 10001101
        self.install("jp")
        self.start()
        japanese = self.login("ja")
        self.play(japanese, 1000801)
        japanese.request("/live/start", self.live(chart))
        self.again(japanese, "ja", chart, chart, True)
        self.again(japanese, "ko", None, first, True)  # Only the Japanese game has the song.
        self.again(japanese, "ja", chart, first, True)
        japanese.request("/live/start", self.live(chart))
        self.stop()

        self.install("gl")
        self.start()
        self.again(japanese, "ja", chart, chart, True)
        both = self.login("ko")
        both.request("/live/start", self.live(chart))
        self.stop()
        self.assertEqual(sifac.remove(self.root, region="jp"), [])
        self.start()
        self.again(japanese, "ja", None, first, True)  # What the account has of the song stays for the Global game.
        self.again(japanese, "ko", chart, first, True)
        self.again(both, "ko", chart, chart, False)
        self.stop()

        self.assertEqual(sifac.remove(self.root), [])
        self.start()
        for client in (japanese, both):
            for language in ("ja", "ko"):
                self.again(client, language, None, first, False)
        self.login("ko").request("/live/start", self.live(first))
        self.stop()
        with closing_db(self.root / "userdata.db") as db:
            for table in ("u_live", "u_start_live_request"):
                self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone(), (1,), table)
        self.assertNotIn("nil pointer", (self.root / "server.log").read_text(errors="replace"))


if __name__ == "__main__":
    unittest.main()
