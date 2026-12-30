"""The costume, live, card and tower installers, run as the admin page runs them on a made-up server."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from adminui.tools import installers  # noqa: E402
import addon_store  # noqa: E402
import unity_platforms  # noqa: E402
from unity_bundle_fixture import model, packs  # noqa: E402

ASSETS = [f"assets/db/gl/asset_{platform}_{language}.db" for language in ("en", "ko", "zh") for platform in "ai"] + [
    "assets/db/jp/asset_a_ja.db", "assets/db/jp/asset_i_ja.db"]
MASTERS = ["assets/db/gl/masterdata.db", "assets/db/jp/masterdata.db"]
DICTIONARIES = [f"assets/db/{region}/dictionary_{language}_{kind}.db" for region, language in
                (("gl", "en"), ("gl", "ko"), ("gl", "zh"), ("jp", "ja")) for kind in ("k", "m", "inline_image")]
KEYS = {"m_asset_pack": "pack_name", "m_suit": "id", "texture": "asset_path", "member_model": "asset_path",
        "m_asset_package": "package_key", "m_asset_package_mapping": "package_key,pack_name", "m_live": "live_id",
        "m_card": "id", "m_asset_sound": "sheet_name", "m_dictionary": "id", "u_suit": "user_id,suit_master_id", "m_suit_view": "suit_master_id,view_status",
        "member_model_dependency": "asset_path,dependency"}
ACB = bytes(1438) + b"sheet_%s\0" + bytes(20)
CHART = json.dumps({"live_notes": [{"id": number, "call_time": number} for number in (1, 2, 3)], "live_wave_settings": []})


def tables():
    """{table: columns} of every INSERT of the installers: they know the schema they write."""
    found = {"m_live_3d_asset": dict.fromkeys(("id", "timeline", "live_stage_master_id", "stage_effect_asset_path",
                                               "quality_setitng_set_id", "shader_variant_asset_path")),
             "s_gacha": dict.fromkeys(("gacha_master_id", "client_gacha")), "u_status": {"user_id": None}, "m_trade_product": {"id": None},
             "m_trade_product_content": {"id": None}, "live_timeline_dependency": dict.fromkeys(("asset_path", "dependency")),
             "live_timeline": dict.fromkeys(("asset_path", "pack_name", "head", "size", "key1", "key2")), "u_member": dict.fromkeys(("user_id", "member_master_id", "suit_master_id"))}
    for script in ("costume_addon_installer", "live_addon_installer", "tower_addon_installer", "card_addon_installer"):
        source = (ROOT / (script + ".py")).read_text(encoding="utf-8")
        for table, columns in re.findall(r"(?:INSERT|REPLACE) INTO main\.(\w+)\s*\(([^)]*)\)", source):
            found.setdefault(table, {}).update(dict.fromkeys(re.findall(r"\w+", columns)))
    return found


class Job:
    lang = "en"

    def __init__(self):
        self.lines = []

    def log(self, line):
        self.lines.append(str(line))

    def progress(self, *_):
        pass

    def should_stop(self):
        return False


class Server(unittest.TestCase):
    """A small server folder with empty catalogs, in which the installers run."""

    def setUp(self):
        warnings.simplefilter("ignore", ResourceWarning)  # the scripts leave closing to Python
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.addCleanup(os.chdir, os.getcwd())
        environment = patch.dict(os.environ, {"SUKUSTA_DIR": str(self.root / "library")})
        environment.start()
        self.addCleanup(environment.stop)
        patch.object(os, "system", return_value=0).start()
        self.addCleanup(patch.stopall)
        schema = "PRAGMA synchronous=OFF;" + "".join(f"CREATE TABLE {table}({','.join(columns)},UNIQUE({KEYS.get(table, 'rowid_')}));"
                         .replace(",UNIQUE(rowid_)", "").replace(",key1,key2", ",key1 INTEGER,key2 INTEGER")
                         for table, columns in tables().items())
        for name in ASSETS + MASTERS + DICTIONARIES + ["userdata.db", "serverdata.db"]:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.closing(sqlite3.connect(path)) as db:
                db.executescript(schema)
                db.execute("INSERT INTO m_suit(id,member_m_id,display_order) VALUES(100011001,1,1)")
                db.execute("INSERT INTO m_live_3d_asset(id,timeline) VALUES(7,'stock')")
                db.executemany("INSERT INTO m_live_difficulty(live_difficulty_id) VALUES(?)", [(1,), (4,)])
                db.execute("INSERT INTO m_live_difficulty_note_gimmick VALUES(1,1,1,1,1,'n','k.live_detail_notes_desc_5')")
                db.execute("INSERT INTO m_live_difficulty_gimmick(id,skill_master_id,name,description) VALUES(3,50,'n','d')")
                db.execute("INSERT INTO m_live_note_wave_gimmick_group(state,skill_id,name,description) VALUES(255,60,'n','d')")
                db.execute("INSERT INTO m_asset_pack VALUES('abc123',0)")
                db.execute("INSERT INTO live_timeline_dependency VALUES('stock','shader')")
                db.commit()
        for name in ("dictionary_live_en.txt", "dictionary_skill_en.txt"):
            (self.root / name).write_bytes((ROOT / name).read_bytes())
        (self.root / "config.json").write_text("{}")
        for folder in ("assets/stages", "assets/data", "library/addons"):
            (self.root / folder).mkdir(parents=True)
        os.chdir(self.root)

    def rows(self, database, query, *values):
        with contextlib.closing(sqlite3.connect(self.root / database)) as db:
            return db.execute(query, values).fetchall()

    def addon(self, name, *members):
        data = self.zipped(*members)
        (self.root / "library/addons" / name).write_bytes(data)
        return data

    @staticmethod
    def zipped(*members):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            for member, content in members:
                archive.writestr(member, content)
        return data.getvalue()

    def install(self, kind, name="mod.zip"):
        self.job = Job()
        return getattr(installers, "run_" + kind)(self.job, {"addon": [name], "backup": False, "stop_server": False})

    def packs(self):
        return sorted(path.name[8:] for path in (self.root / "library/packs").iterdir())

    def files(self, folder):
        return sorted(path.name for path in (self.root / folder).rglob("*") if path.is_file())

    def state(self):
        """Every database and every file an installer can write."""
        folders = [self.root / name for name in ("library/packs", "static", "assets/stages", "encrypted_data")]
        return {str(path): path.read_bytes() for path in [*self.root.rglob("*.db"), *(
            path for folder in folders for path in folder.rglob("*"))] if path.is_file() and "/backup/" not in str(path)}


class InstallerTests(Server):
    # ---- all or nothing

    def test_an_installer_that_stops_anywhere_leaves_nothing(self):
        """Stop at every database in turn, as a full disk or a locked file does, and at the end."""
        self.card(chara=209, extra="rina_unmask_costume_file = 'cardopen.unity'")
        installs = [("card", self.root / "library/addons/mod.zip")]
        for kind, members in (
                ("costume", [("a.209", model("A")), ("i.209", model("A", 9)), ("o.unity", model("O")), ("t.png", b"T"), ("f.unity", model("F")), ("m.txt", (
                    "costume_file = 'a.209'\ncostume_file_ios = 'i.209'\nthumbnail_file = 't.png'\n"
                    "rina_unmask_costume_file = 'o.unity'\ncostume_facedynamic_file = 'f.unity'"))]),
                ("live", [*self.LIVE, ("clip.usm", b"M"), ("m.txt", self.LIVE_TEXT + "videoprime_file = 'clip.usm'")]),
                ("tower", [("thumb.png", b"P"), ("a.txt", "tower_name = 'T'\ntower_thumbnail_file = 'thumb.png'\n"
                                                          "tower_composition_preset = [(1, 2, 3)]")])):
            self.addon(kind + ".zip", *members)
            installs.append((kind, self.root / f"library/addons/{kind}.zip"))
        real = addon_store.database
        for kind, path in installs:
            before, calls = self.state(), []
            for stop in range(99):
                calls.clear()

                def database(name):
                    calls.append(name)
                    if len(calls) > stop:
                        raise OSError("the disk is full")
                    return real(name)

                try:
                    with patch.object(addon_store, "database", database):
                        self.install(kind, path.name)
                except (RuntimeError, ValueError) as error:
                    self.assertIn("nothing was changed (OSError: the disk is full)", str(error))
                    self.assertEqual(set(self.state().items()) ^ set(before.items()), set(), (kind, stop))
                else:
                    break
            self.assertGreaterEqual(stop, 5, kind)
            self.assertNotEqual(self.state(), before)  # the same ZIP installs afterwards
            self.assertEqual([name for name in self.files("library/packs") if name.startswith(".")], [])

    def three_kinds(self):
        """[(kind, name of its ZIP)] of a costume, a card and a song. The page finishes each of them after a restart."""
        self.card()
        self.addon("costume.zip", ("a.209", model("A")), ("o.unity", model("O")), ("t.png", b"T"), ("m.txt", (
            "costume_name_en = 'Dress'\ncostume_file = 'a.209'\nthumbnail_file = 't.png'\nrina_unmask_costume_file = 'o.unity'")))
        self.addon("live.zip", *self.LIVE, ("m.txt", self.LIVE_TEXT))
        with contextlib.closing(sqlite3.connect(self.root / "userdata.db")) as db:
            db.execute("INSERT INTO u_status(user_id) VALUES(7)")
            db.commit()
        return [("costume", "costume.zip"), ("card", "mod.zip"), ("live", "live.zip")]

    def counts(self):
        """How many rows every table has. The numbers and names are chosen at random."""
        return {(name, table): self.rows(name, f"SELECT count(*) FROM {table}") for name in ASSETS + MASTERS + DICTIONARIES + ["userdata.db", "serverdata.db"]
                for table, in self.rows(name, "SELECT name FROM sqlite_master WHERE type='table'")}

    def test_a_busy_database_is_noticed_before_anything_is_written(self):
        """A commit fails while somebody only reads. It came after the first databases had been written."""
        for kind, name in self.three_kinds():
            before = self.state()
            for busy in (ASSETS[-1], MASTERS[1], DICTIONARIES[9], "userdata.db" if kind == "costume" else DICTIONARIES[9]):
                with self.subTest(kind=kind, busy=busy), contextlib.closing(sqlite3.connect(self.root / busy)) as reader:
                    reader.execute("BEGIN")
                    reader.execute("SELECT * FROM m_suit").fetchone()
                    with patch.object(addon_store, "WAIT", 0.01), self.assertRaisesRegex((RuntimeError, ValueError), "in use, so nothing was changed. Stop the Elichika server"):
                        self.install(kind, name)
                    self.assertEqual(self.state(), before)
            self.assertIn("installed 1/1", self.install(kind, name))

    @unittest.skipUnless(hasattr(os, "fork"), "Needs a process of its own")
    def test_a_process_that_ends_between_two_databases(self):
        """The next installation finishes the add-on first, so the same ZIP is never refused and nothing is half there."""
        kinds, start = self.three_kinds(), self.state()

        def back():
            for path in self.state():
                if path not in start:
                    os.remove(path)
            for path, data in start.items():
                Path(path).write_bytes(data)
        for kind, name in kinds:
            self.install(kind, name)
            whole, packs = self.counts(), len(self.packs())
            for stop in range(0, 99, 1 if kind != "live" else 4):
                back()
                child = os.fork()
                if not child:
                    try:
                        real, calls = addon_store._Database.commit, []
                        addon_store._Database.commit = lambda connection: os._exit(9) if len(calls) == stop else calls.append(real(connection))
                        self.install(kind, name)
                        os._exit(0)
                    finally:
                        os._exit(1)
                ended = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
                self.assertIn(ended, (0, 9))
                if not ended:
                    break
                with self.subTest(kind=kind, stop=stop):
                    self.assertEqual((self.root / addon_store.JOURNAL).is_file(), True)
                    result = self.install(kind, name)
                    self.assertRegex(result, "installed 1/1" if stop == 0 or kind != "costume" else "already installed for both games: Dress")
                    if stop and kind != "costume":
                        self.assertIn("The installation that was interrupted is finished now.", result)
                    self.assertEqual(self.counts(), whole)
                    self.assertEqual(len(self.packs()), packs)
                    self.assertFalse((self.root / addon_store.JOURNAL).exists())
            self.assertGreater(stop, 4, kind)
            back()

    def test_a_disk_that_is_full_between_two_databases(self):
        self.three_kinds()
        before, real = self.counts(), addon_store._Database.commit
        for fails in (1, 2):  # once, and also when the rest is tried again
            calls = []

            def commit(connection):
                calls.append(1)
                if 6 < len(calls) < 7 + fails:
                    raise sqlite3.OperationalError("database or disk is full")
                real(connection)
            with patch.object(addon_store._Database, "commit", commit):
                if fails == 1:
                    self.assertIn("Works in both", self.install("costume", "costume.zip"))
                    whole = self.counts()
                    self.assertNotEqual(whole, before)
                    self.addon("costume.zip", ("a.1", model("B")), ("m.txt", "costume_name_en = 'Second'\ncostume_file = 'a.1'"))
                else:
                    with self.assertRaisesRegex(ValueError, "failed halfway .*disk is full.*installed only in part"):
                        self.install("costume", "costume.zip")
        self.assertIn("already installed for both games: Second", self.install("costume", "costume.zip"))
        for master in MASTERS:
            self.assertEqual(self.rows(master, "SELECT count(*) FROM m_suit"), [(3,)])

    def test_a_backup_that_was_restored_after_an_interrupted_installation(self):
        """The first database tells that nothing of the add-on is there any more, so it is not finished."""
        self.three_kinds()
        before = self.state()
        with patch.object(addon_store, "recover"), patch.object(addon_store._Database, "commit", side_effect=KeyboardInterrupt), \
                patch.object(addon_store, "undo"), patch.object(addon_store, "_forget"), self.assertRaises(KeyboardInterrupt):
            self.install("costume", "costume.zip")
        addon_store._new_files.clear()  # the process is gone
        addon_store.undo()
        self.assertGreater(len(self.packs()), 0)
        self.assertIsNone(addon_store.recover())
        self.assertEqual(self.state(), before)

    def test_a_costume_that_fails_late_is_undone_and_the_rest_installs(self):
        """A name of None is found by the last database; three costumes, and the second one is wrong."""
        zips = [(f"{number}.zip", self.zipped((f"c{number}.1", model(f"C{number}")), ("m.txt", f"costume_file = 'c{number}.1'")))
                for number in range(3)]
        self.addon("mod.zip", *zips)
        real, seen = addon_store.commit, []

        def commit():
            seen.append(1)
            if len(seen) == 2:
                raise OSError(28, "No space left on device")
            real()

        with patch.object(addon_store, "commit", commit), \
                self.assertRaisesRegex(RuntimeError, "installed 2/3 .*1.zip: .*nothing was changed .*No space left"):
            self.install("costume")
        self.assertEqual(self.packs(), ["c0", "c0ios", "c2", "c2ios"])
        for master in MASTERS:
            self.assertEqual(self.rows(master, "SELECT count(*) FROM m_suit"), [(3,)])

    # ---- costume

    def test_values_never_carry_over_between_the_addons_of_one_zip(self):
        first = self.zipped(("a.unity", model("A")), ("t.png", b"T"), ("open.unity", model("O")), ("modinstall.txt", (
            "costume_name_en = costume_name_ko = 'One'\ncostume_file = 'a.unity'\nthumbnail_file = 't.png'\n"
            "chara_id = 209\nrina_unmask_costume_file = 'open.unity'\nid_costume = 777\nchara_id_append = 5\n"
            "id_trade_product = 12\ncostume_description = 'first'\n")))
        second = self.zipped(("b.101", model("B")), ("umi.txt", "costume_file = 'b.101'\n"))
        third = self.zipped(("c.unity", model("C")), ("umi.txt", "costume_file = 'c.unity'\n"))  # no member at all
        fourth = self.zipped(("d.102", model("D")), ("a.txt", "costume_name_en = 'Four'\ncostume_file = 'd.102'\n"))
        self.addon("mod.zip", ("1.zip", first), ("2.zip", second), ("3.zip", third), ("4.zip", fourth))
        with self.assertRaisesRegex(RuntimeError, "only installed 3/4 .*3.zip: No .txt in this ZIP sets chara_id"):
            self.install("costume")
        for master in MASTERS:
            suits = self.rows(master, "SELECT id,member_m_id,thumbnail_image_asset_path FROM m_suit WHERE id<>100011001 "
                                      "ORDER BY rowid")
            self.assertEqual(suits[0][:2], (777, 5))
            self.assertEqual([member for _, member, _ in suits[1:]], [101, 102])
            self.assertEqual(len({picture for _, _, picture in suits}), 3)
        names = dict(self.rows(DICTIONARIES[0], "SELECT id,message FROM m_dictionary"))
        self.assertEqual(names["suit_name_777"], "One")
        self.assertEqual(names[f"suit_name_{suits[1][0]}"], f"suit:{suits[1][0]}")
        self.assertEqual(names[f"suit_name_{suits[2][0]}"], "Four")
        self.assertEqual(self.packs(), ["a", "aios", "b", "bios", "d", "dios", "open", "openios", "t"])

    def test_a_broken_addon_does_not_stop_the_others(self):
        good = self.zipped(("a.1", model("A")), ("m.txt", "costume_file = 'a.1'"))
        for number, bad in enumerate((
                self.zipped(("a.1", model("A")), ("m.txt", "costume_file = 'a.1'\nimport os\nos.remove('config.json')")),
                self.zipped(("a.1", model("A")), ("m.txt", "costume_file = 'x.1'")), b"no zip at all",
                self.zipped(("a.1", model("A")), ("m.txt", "costume_file = '../../../userdata.db'\nchara_id = 1")),
                self.zipped(("a.unity", model("R")), ("m.txt", "costume_file = 'a.unity'\nchara_id = 209")))):
            with self.subTest(number=number):
                one = self.zipped(("a.1", model(f"N{number}")), ("m.txt", "costume_file = 'a.1'"))
                self.addon("mod.zip", ("1.zip", bad), ("2.zip", one))
                with self.assertRaisesRegex(RuntimeError, "only installed 1/2"):
                    self.install("costume")
        self.addon("mod.zip", ("m.txt", "costume_file = 'a.1'\nchara_id = open('x', 'w')"), ("a.1", model("A")))
        Job.lang = "ko"
        self.addCleanup(setattr, Job, "lang", "en")
        with self.assertRaisesRegex(ValueError, "^mod.zip: m.txt 2번째 줄 “chara_id = open"):
            self.install("costume")
        Job.lang = "en"
        (self.root / "library/addons/mod.zip").write_bytes(good)
        self.assertIn("installed 1/1", self.install("costume"))
        self.assertTrue((self.root / "userdata.db").is_file())
        self.assertFalse((self.root / "x").exists())

    def test_a_costume_that_lost_its_files_gets_them_back_from_its_zip(self):
        def mod(picture):
            self.addon("mod.zip", ("a.unity", model("A")), ("open.unity", model("O")), ("t.png", picture), ("modinstall.txt", (
                "costume_name_en = 'One'\ncostume_file = 'a.unity'\nthumbnail_file = 't.png'\nchara_id = 209\n"
                "rina_unmask_costume_file = 'open.unity'\nid_costume = 777")))  # an ID of its own, which it has already
        mod(b"T")
        self.install("costume")
        folder = self.root / "library/packs"
        files = {path.name: path.read_bytes() for path in folder.iterdir()}
        suits = self.rows(MASTERS[0], "SELECT * FROM m_suit")
        self.assertIn("Nothing new was installed", said := self.install("costume"))
        self.assertIn("This costume is already installed for both games: One", said)
        for lost in list(files), *([name] for name in files), list(files)[2:]:
            for name in lost:
                (folder / name).unlink()
            self.assertIn('installed costume "One" were put back', self.install("costume"))
            self.assertIn("Its missing files were put back.", self.job.lines)
            self.assertEqual({path.name: path.read_bytes() for path in folder.iterdir()}, files)
        # A newly drawn picture takes the place of the lost one, and only of a lost one
        mod(b"another")
        self.assertIn("already installed", self.install("costume"))
        for path in folder.iterdir():
            path.unlink()
        self.install("costume")
        for catalog in ASSETS:
            (name, size), = self.rows(catalog, "SELECT pack_name,size FROM texture")
            self.assertEqual((name in {path.name for path in folder.iterdir()}, size), (True, 7))
            self.assertEqual(self.rows(catalog, "SELECT pack_name,file_size FROM m_asset_package_mapping "
                                                "WHERE package_key='main'"), [(name, 7)])
        self.assertEqual(self.rows(MASTERS[0], "SELECT * FROM m_suit"), suits)

    def test_a_line_left_from_the_template_does_not_stop_an_addon(self):
        """The packer writes the Rina lines as a comment into every ZIP; authors take the # away."""
        self.addon("mod.zip", ("a.101", model("A")), ("m.txt", (
            "costume_file = 'a.101'\nchara_id = 209\nrina_unmask_costume_file = 'your_rina_unmasked_file'\n"
            "rina_unmask_costume_file_ios = 'x'")))
        self.assertIn("installed 1/1", self.install("costume"))
        self.addon("mod.zip", ("a.unity", model("R")), ("i.unity", model("R", 9)), ("open.unity", model("O")), ("m.txt", (
            "costume_file = 'a.unity'\nchara_id = 209.0\nrina_unmask_costume_file = 'open.unity'\ncostume_file_ios = 'i.unity'\n"
            "rina_unmask_costume_file_ios = 'missing'")))
        with self.assertRaisesRegex(ValueError, "rina_unmask_costume_file_ios: the ZIP has no file"):
            self.install("costume")  # Rina does need hers
        self.card(extra="rina_unmask_costume_file = 'your_file'")
        self.assertIn("installed 1/1", self.install("card"))

    def test_a_removed_costume_can_be_installed_again(self):
        self.addon("mod.zip", ("a.1", model("A")), ("t.png", b"T"), ("m.txt", "costume_file = 'a.1'\nthumbnail_file = 't.png'"))
        self.install("costume")
        for master in MASTERS:  # Remove Costume keeps the catalog rows of a costume without a receipt
            with contextlib.closing(sqlite3.connect(master)) as db:
                db.execute("DELETE FROM m_suit WHERE id<>100011001")
                db.commit()
        self.assertIn("installed 1/1", self.install("costume"))
        for master in MASTERS:
            self.assertEqual(self.rows(master, "SELECT count(*) FROM m_suit WHERE id<>100011001"), [(1,)])
        for catalog in ASSETS:
            self.assertEqual(self.rows(catalog, "SELECT pack_num FROM m_asset_package WHERE package_key='main'"), [(1,)])

    # ---- card

    PICTURES = ("card_normal_file", "card_normal_thumbnail_file", "card_normal_still_file", "card_normal_deck_file",
                "card_awaken_file", "card_awaken_thumbnail_file", "card_awaken_still_file", "card_awaken_deck_file",
                "costume_thumbnail_file")

    def test_a_wrong_card_is_named_before_anything_is_written(self):
        before = self.state()
        for line in ("rarity_card = 'R'", "attribute_card = 7", "role_card = 5", "is_gacha1_or_event2_card = 3", "chara_id = 5000",
                     "card_base_appeal = 'x'", "card_base_appeal = 4000000000", "id_card = 'abc'", "id_card = 99999999999",
                     "active_skill_effect_type = 999", "active_skill_effect_type = 1.5", "passive_skill_target_id1 = 900",
                     "active_skill_effect_finish_type = 255", "active_skill_ability_chance_percent = 101",
                     "active_skill_effect_value = 999999999", "card_normal_trimming_live_cutin_offset_x = 'x'",
                     "card_name_ja = []", "id_active_skill = 99999999", "card_normal_still_file = ''", "card_gacha_voice_file = ''",
                     "id_passive_skill = id_active_skill = 5", "active_skill_ability_condition_id1 = 999"):
            self.card(extra=line)
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, "mod.zip: ") as raised:
                self.install("card")
            if " = 5" not in line[8:]:
                self.assertIn(line.split(" ")[0], str(raised.exception))
            self.assertEqual(self.state(), before, line)
        self.card(chara=209)
        with self.assertRaisesRegex(ValueError, "sets rina_unmask_costume_file"):
            self.install("card")
        self.card(extra="active_skill_effect_type = 2\nactive_skill_effect_value = 1.5")  # no percentage: a whole number
        with self.assertRaisesRegex(ValueError, "active_skill_effect_value must be a whole number"):
            self.install("card")

    def test_every_rarity_and_role_installs(self):
        """SR cards, the default, stopped halfway; so did skills whose effect is a whole number."""
        for number, (rarity, chara, extra) in enumerate((
                ("SR", 101, ""), ("SR", 212, "active_skill_ability_effect_type = 2\nactive_skill_ability_effect_value = 5\n"),
                ("UR", 209, "rina_unmask_costume_file = 'c2open.unity'\n"), ("FES", 1, "active_skill_chance_percent = 25.5\n"),
                ("PARTY", "201", "active_skill_effect_type = 3\nactive_skill_effect_value = 40\n"))):
            with self.subTest(rarity=rarity, chara=chara):
                self.card(rarity, chara, f"active_skill_ability_chance_percent = 30\nrole_card = {number % 4 + 1}\n" + extra,
                          name=f"c{number}")
                self.assertIn("installed 1/1", self.install("card"))
                (card,), = self.rows(MASTERS[1], "SELECT id FROM m_card ORDER BY rowid DESC LIMIT 1")
                (performance,) = self.rows(MASTERS[1], "SELECT voice,serif FROM m_gacha_card_performance WHERE card_master_id=?", card)
                self.assertEqual(performance, (f"sheet_c{number}gacha", f"k.gacha_sheet_c{number}gacha") if rarity == "UR" else (None, None))
                self.assertEqual(self.rows(MASTERS[1], "SELECT trigger_probability FROM m_passive_skill WHERE trigger_type=2 "
                                                       "ORDER BY rowid DESC LIMIT 1"), [(3000,)])
                self.assertEqual(self.rows(MASTERS[1], "SELECT sp_gauge_point,trigger_probability FROM m_active_skill "
                                                       "ORDER BY rowid DESC LIMIT 1"),
                                 [(150, 3000) if rarity == "SR" else (200, 2550) if rarity == "FES" else (200, 3300)])
                cells = self.rows(MASTERS[1], "SELECT count(*),count(DISTINCT training_content_no),max(training_content_no+0),"
                                              "count(DISTINCT training_content_type) FROM m_training_tree_card_param WHERE id=?", card)
                self.assertEqual(cells, [(60, 60, 60, 3) if rarity == "SR" else (72, 72, 72, 3)])

    def test_a_card_is_in_both_japanese_games(self):
        """The two games share the list of cards. Until now only the Android game got the files."""
        for number, platform in enumerate(("android", "ios")):
            name = f"k{number}"
            body, bare = (model(text, unity_platforms.NUMBERS[platform]) for text in (name, name + "open"))
            self.card(chara=209, name=name, extra=f"rina_unmask_costume_file = '{name}open.unity'", **{
                f"{name}body.unity": body, f"{name}open.unity": bytes(packs.crypt(bare)) if number else bare})
            result = self.install("card")
            self.assertIn("\nThis card is in the Japanese game only (Android and iOS).\nThe ", result)
            (card, costume, view), = self.rows(MASTERS[1], "SELECT s.id,s.model_asset_path,v.model_asset_path FROM m_suit s JOIN m_suit_view v "
                                                           "ON v.suit_master_id=s.id ORDER BY s.rowid DESC LIMIT 1")
            found = {}
            for game, catalog in (("android", ASSETS[-2]), ("ios", ASSETS[-1])):
                for path, plain in ((costume, body), (view, bare)):
                    (pack, size), = self.rows(catalog, "SELECT pack_name,size FROM member_model WHERE asset_path=?", path)
                    stored = (self.root / "library/packs" / pack).read_bytes()
                    self.assertEqual((len(stored), unity_platforms.platform_of(bytes(packs.crypt(stored)))), (int(size), game))
                    self.assertEqual(bytes(packs.crypt(stored)) == plain, game == platform)
                    self.assertEqual(unity_platforms.compare(bytes(packs.crypt(stored)), plain), [])
                    self.assertTrue(self.rows(catalog, "SELECT 1 FROM m_asset_package_mapping WHERE package_key=? AND pack_name=?", f"suit:{card}", pack))
                    self.assertTrue(self.rows(catalog, "SELECT 1 FROM m_asset_pack WHERE pack_name=?", pack))
                self.assertEqual(self.rows(catalog, "SELECT pack_num FROM m_asset_package WHERE package_key=?", f"suit:{card}"), [(2,)])
                self.assertEqual(*(self.rows(catalog, query) for query in (
                    "SELECT pack_num FROM m_asset_package WHERE package_key='main'", "SELECT count(*) FROM m_asset_package_mapping WHERE package_key='main'")))
                found[game] = [self.rows(catalog, query) for query in (
                    "SELECT * FROM texture ORDER BY asset_path", "SELECT * FROM m_asset_sound ORDER BY sheet_name",
                    "SELECT * FROM member_model_dependency ORDER BY 1,2", "SELECT asset_path FROM member_model ORDER BY 1",
                    "SELECT pack_name,file_size,category FROM m_asset_package_mapping WHERE package_key='main' ORDER BY 1")]
                self.assertEqual([len(rows) for rows in found[game]], [9 * (number + 1), 2 * (number + 1), 17 * (number + 1), 2 * (number + 1), 11 * (number + 1)])
            self.assertEqual(found["android"], found["ios"])
        for catalog in ASSETS[:-2]:
            self.assertEqual(self.rows(catalog, "SELECT count(*) FROM texture"), [(0,)])

    def test_a_card_whose_costume_cannot_be_converted(self):
        self.card()
        problem = unity_platforms.CannotFit("shader", name="Eye", A="android", B="ios")
        with patch("costume_prepare._with_original", side_effect=lambda data, target, _: (data, []) if target == "android" else self.refuse(problem)):
            result = self.install("card")
        self.assertTrue(result.endswith("This card is in the Japanese game only (Android and iOS).\nThe costume of the card: Works only in the Android "
                                        'game: the shader "Eye" was made for Android and cannot be converted.'), result)
        self.assertEqual([self.rows(catalog, query) for catalog in ASSETS[-2:] for query in (
            "SELECT count(*) FROM texture", "SELECT count(*) FROM member_model", "SELECT count(*) FROM m_asset_package")], [[(9,)], [(1,)], [(2,)], [(9,)], [(0,)], [(1,)]])

    def test_a_damaged_costume_of_a_card_changes_nothing(self):
        for data in (b"B", model()[:300]):
            self.card(**{"cardbody.unity": data})
            before = self.state()
            with self.assertRaisesRegex(ValueError, "mod.zip: This file cannot be used"):
                self.install("card")
            self.assertEqual(self.state(), before)

    @staticmethod
    def refuse(problem):
        raise problem

    def card(self, rarity="UR", chara=101, extra="", name="card", **files):
        """A card add-on whose files begin with ``name``; ``files`` replaces or, with None, leaves out some."""
        files = {**{f"{name}pic{number}.png": b"P%d" % number for number in range(9)}, f"{name}body.unity": model(name),
                 f"{name}voice.acb": ACB % (name + "voice").encode(), f"{name}gacha.acb": ACB % (name + "gacha").encode(),
                 f"{name}open.unity": model(name + "open"), **files}
        text = (f"card_name_ja = card_name_en = 'Card'\nrarity_card = '{rarity}'\nchara_id = {chara!r}\n"
                f"costume_file = '{name}body.unity'\nactive_skill_voice_file = '{name}voice.acb'\n"
                f"card_gacha_voice_file = '{name}gacha.acb'\ncard_base_appeal = card_base_stamina = card_base_technique = 9000\n"
                "active_skill_effect_type = active_skill_ability_effect_type = 17\nactive_skill_ability_trigger_type = 2\n"
                "active_skill_effect_finish_type = active_skill_ability_effect_finish_type = 1\n"
                + "".join(f"{field} = '{name}pic{number}.png'\n" for number, field in enumerate(self.PICTURES)))
        self.addon("mod.zip", *((file, data) for file, data in files.items() if data is not None), ("m.txt", text + extra))

    def test_cards_with_the_same_costume(self):
        """The name of the version made for the other game follows from its content, so it can be there already."""
        self.card()
        self.install("card")
        self.card(name="second", **{"secondbody.unity": model("card")})
        self.assertIn("installed 1/1", self.install("card"))
        for catalog, platform in ((ASSETS[6], "android"), (ASSETS[7], "ios")):
            suits = self.rows(MASTERS[1], "SELECT model_asset_path FROM m_suit WHERE id<>100011001")
            self.assertEqual(len(suits), 2)
            for path, in suits:
                (pack, size), = self.rows(catalog, "SELECT pack_name,size FROM member_model WHERE asset_path=?", path)
                file = self.root / "library/packs" / pack
                self.assertEqual((unity_platforms.platform_of(file), file.stat().st_size), (platform, size))
        self.assertEqual(self.rows(ASSETS[7], "SELECT count(DISTINCT pack_name) FROM member_model"), [(1,)])
        self.assertEqual(self.rows(ASSETS[6], "SELECT count(DISTINCT pack_name) FROM member_model"), [(2,)])
        self.card(name="third", extra="costume_file = 'cardbody.unity'", **{"cardbody.unity": model("other")})
        before = self.state()
        with self.assertRaisesRegex(ValueError, "“cardbody” is already used"):  # the author's own names still have to be free
            self.install("card")
        self.assertEqual(self.state(), before)

    def test_the_costume_of_a_card_is_not_the_costume_of_a_zip(self):
        """A card is in the Japanese game only, and only players with the card have its costume."""
        with contextlib.closing(sqlite3.connect(self.root / "userdata.db")) as db:
            db.execute("INSERT INTO u_status(user_id) VALUES(7)")
            db.commit()
        self.card()
        self.install("card")
        self.addon("mod.zip", ("a.101", model("card")), ("m.txt", "costume_name_en = 'Dress'\ncostume_file = 'a.101'"))
        self.assertIn("installed 1/1", self.install("costume"))
        suit, = [number for number, in self.rows(MASTERS[0], "SELECT id FROM m_suit WHERE id<>100011001")]
        self.assertIn((suit,), self.rows(MASTERS[1], "SELECT id FROM m_suit"))
        self.assertEqual(self.rows("userdata.db", "SELECT suit_master_id FROM u_suit"), [(suit,)])
        self.assertIn("already installed for both games: Dress", self.install("costume"))

    def test_a_card_of_an_earlier_version_is_completed(self):
        """It was added to the Android game alone: the model, the pictures and the sounds."""
        from adminui.tools import costume_games
        self.card()
        self.install("card")

        def rows():
            return {name: {table: sorted(map(repr, self.rows(name, f"SELECT {columns} FROM {table}"))) for table, columns in {
                "texture": "*", "m_asset_sound": "*", "member_model": "asset_path,size", "member_model_dependency": "*", "m_asset_pack": "count(*)",
                "m_asset_package": "package_key,CAST(pack_num AS INTEGER)", "m_asset_package_mapping": "package_key,file_size,category"}.items()} for name in ASSETS}
        wanted, job = rows(), Job()
        with contextlib.closing(sqlite3.connect(self.root / ASSETS[7])) as db:
            for table in ("texture", "m_asset_sound", "m_asset_package_mapping", "m_asset_package"):
                db.execute(f"DELETE FROM {table}")
            db.execute("DELETE FROM m_asset_pack WHERE pack_name<>'abc123'")
            db.commit()
        label = "Chika Takami · Card"
        self.assertEqual([option["label"] for option in costume_games.options({"lang": "ko"})], [label])  # its model is there
        with contextlib.closing(sqlite3.connect(self.root / ASSETS[7])) as db:
            db.execute("DELETE FROM member_model")
            db.execute("DELETE FROM member_model_dependency WHERE asset_path<>'stock'")
            db.commit()
        result = costume_games.run(job, {"backup": False, "stop_server": False})
        self.assertEqual(result.splitlines()[1:], [label + ": Works in both the Android and the iOS game.", "This card is in the Japanese game only (Android and iOS)."])
        self.assertEqual(rows(), wanted)
        self.assertEqual(costume_games.options({}), [])

    # ---- sql

    def test_sql_that_names_a_3d_file_of_one_game_says_so(self):
        """The rows go into the catalogs of both games."""
        packs_folder = self.root / "library/packs"
        packs_folder.mkdir()
        for name, data in (("body1", model("S")), ("body2", model("S", packs.IOS)), ("picture", b"\x89PNG\r\n\x1a\n")):
            (packs_folder / name).write_bytes(bytes(packs.crypt(data)))
        for names, said in (("body1", ['These 3D files were made for Android, and the iOS game cannot load them: "body1".']),
                            ("body2 body1", ['for Android, and the iOS game cannot load them: "body1".', 'for iOS, and the Android game cannot load them: "body2".']),
                            ("picture elsewhere", [])):
            (self.root / "library/addons/asset.x.sql").write_text("".join(
                f"INSERT INTO member_model(asset_path,pack_name,head,size,key1,key2) VALUES('{names}{name}','{name}',0,9,0,0);" for name in names.split()))
            result = self.install("db", "asset.x.sql")
            self.assertEqual("3D files" in result, bool(said))
            for part in said:
                self.assertIn(part, result)

    # ---- live, tower

    LIVE = [("song.acb", ACB % b"a"), ("sabi.acb", ACB % b"b"), ("jacket.png", b"J"), ("emblem.png", b"E"),
            ("charts/e.json", CHART), ("charts/n.json", CHART), ("charts/h.json", CHART)]
    LIVE_TEXT = """music_name_en = "Song"
music_file = "song.acb"; music_sabi_file = "sabi.acb"
thumbnail_file = "jacket.png"
emblem_file = "emblem.png"
easy_difficulty_file, normal_difficulty_file, hard_difficulty_file = "charts/e.json", "charts/n.json", "charts/h.json"
member_group_live = 2
attribute_live = 1
"""

    def test_a_live_installs(self):
        self.addon("mod.zip", *self.LIVE, ("modinstall.txt", self.LIVE_TEXT))
        self.assertIn("installed 1/1", self.install("live"))
        self.assertEqual(self.rows(MASTERS[1], "SELECT bgm_path,member_group FROM m_live"), [("sheet_a", 2)])
        self.assertEqual(self.files("library/packs"), ["emblem", "jacket", "sabi", "song"])
        self.assertEqual(len(self.files("assets/stages")), 3)

    def test_a_jacket_as_a_unity_file_is_made_for_both_games(self):
        """One file was registered for both games, whichever it was for."""
        def stock():
            for name in (*MASTERS, *ASSETS):
                with contextlib.closing(sqlite3.connect(self.root / name)) as db:
                    db.execute("INSERT INTO m_live(live_id,jacket_asset_path,display_order) VALUES(10001,'stockjacket',1)")
                    db.execute("INSERT INTO texture VALUES('stockjacket','abc123',5,6,7,8)")
                    db.commit()

        def install(jacket, emblem):
            files = {"jacket.unity": jacket, "emblem.unity": emblem}
            self.addon("mod.zip", *(item for item in self.LIVE if not item[0].endswith(".png")), *files.items(), (
                "m.txt", self.LIVE_TEXT.replace("jacket.png", "jacket.unity").replace("emblem.png", "emblem.unity")))
            result = self.install("live")
            shown = {}
            for number, catalog in enumerate(ASSETS):
                for table, column in (("m_live", "jacket_asset_path"), ("m_emblem", "emblem_asset_path")):
                    path, = self.rows(MASTERS["/jp/" in catalog], f"SELECT {column} FROM {table} ORDER BY rowid DESC")[0]
                    (pack, size, key), = self.rows(catalog, "SELECT pack_name,size,key1 FROM texture WHERE asset_path=?", path)
                    if int(key):
                        shown.setdefault((table, number % 2), set()).add(pack)
                        continue
                    data = (self.root / "library/packs" / pack).read_bytes()
                    self.assertEqual((len(data), self.rows(catalog, "SELECT package_key,CAST(file_size AS INTEGER) FROM m_asset_package_mapping WHERE pack_name=?", pack)),
                                     (size, [("main", size)]))
                    shown.setdefault((table, number % 2), set()).add(unity_platforms.platform_of(data))
                count, = self.rows(catalog, "SELECT count(*) FROM m_asset_package_mapping WHERE package_key='main'")[0]
                self.assertEqual(self.rows(catalog, "SELECT CAST(pack_num AS INTEGER) FROM m_asset_package WHERE package_key='main'"), [(count,)])
            return result, shown
        stock()
        result, shown = install(model("J"), model("E", packs.IOS))
        self.assertEqual(shown, {("m_live", 0): {"android"}, ("m_live", 1): {"ios"}, ("m_emblem", 0): {"android"}, ("m_emblem", 1): {"ios"}})
        self.assertIn("\nThe jacket: The iOS version was made from your Android file.", result)
        self.assertIn("\nThe emblem: The Android version was made from your iOS file.", result)
        # What cannot be made for a game shows a picture of the game there, and the result says so.
        self.setUp()
        stock()
        result, shown = install(model("J", trees=False), b"\x89PNG emblem")
        self.assertEqual((shown["m_live", 0], shown["m_live", 1]), ({"android"}, {"abc123"}))
        self.assertIn("\nThe jacket: Works only in the Android game: a part of the file", result)
        before = self.state()
        self.addon("mod.zip", *(item for item in self.LIVE if item[0] != "jacket.png"), ("jacket2.unity", b"UnityFS\0damaged"), (
            "m.txt", self.LIVE_TEXT.replace("jacket.png", "jacket2.unity")))
        with self.assertRaisesRegex((RuntimeError, ValueError), "is already used|cannot be used"):
            self.install("live")
        self.assertEqual(self.state(), before)

    def test_a_live_that_lacks_something_leaves_no_trace(self):
        before = {name: (self.root / name).read_bytes() for name in ASSETS + MASTERS}
        for text in (self.LIVE_TEXT.replace("hard_difficulty_file =", "x ="), self.LIVE_TEXT + "id_live = input()",
                     self.LIVE_TEXT.replace("sabi.acb", "../../../userdata.db")):
            self.addon("mod.zip", *self.LIVE, ("modinstall.txt", text))
            with self.subTest(text=text[-60:]), self.assertRaisesRegex(ValueError, "^mod.zip: "):
                self.install("live")
        self.assertEqual({name: (self.root / name).read_bytes() for name in before}, before)
        self.assertFalse((self.root / "library/packs").exists())
        self.assertTrue((self.root / "userdata.db").is_file())

    def test_a_name_that_is_in_use_replaces_nothing(self):
        self.addon("mod.zip", *self.LIVE, ("modinstall.txt", self.LIVE_TEXT))
        self.install("live")
        written = {path: path.read_bytes() for path in (self.root / "library/packs").rglob("*") if path.is_file()}
        self.assertEqual(len(written), 4)
        databases = {name: (self.root / name).read_bytes() for name in ASSETS + MASTERS}
        # Another song whose preview has the name of the first one's, and songs that bring a game pack's name
        song = [("two.acb", ACB % b"c"), ("sabi.acb", ACB % b"d"), ("j2.png", b"J"), ("e2.png", b"E"), *self.LIVE[4:]]
        text = self.LIVE_TEXT.replace("song.acb", "two.acb").replace("jacket", "j2").replace("emblem.png", "e2.png")
        self.addon("mod.zip", *song, ("modinstall.txt", text))
        with self.assertRaisesRegex(ValueError, "“sabi” is already used"):
            self.install("live")
        renamed = text.replace("sabi.acb", "abc123.acb")
        self.addon("mod.zip", *song, ("abc123.acb", ACB % b"d"), ("modinstall.txt", renamed))
        with self.assertRaisesRegex(ValueError, "“abc123” is already used"):
            self.install("live")
        self.addon("mod.zip", *song, ("x.acb", bytes(5000)[:1400]), ("modinstall.txt", text.replace("sabi.acb", "x.acb")))
        with self.assertRaisesRegex(ValueError, "“x.acb” is not a sound file"):
            self.install("live")
        self.assertEqual({path: path.read_bytes() for path in written}, written)
        self.assertEqual(len(self.files("library/packs")), len(written))
        self.assertEqual({name: (self.root / name).read_bytes() for name in databases}, databases)

    def test_a_tower_installs(self):
        for picture in ('"assets/data/temp/thumb.png"', 'temp_directory + "thumb.png"'):
            with self.subTest(picture=picture):
                self.addon("mod.zip", ("thumb.png", b"P"), ("a.txt", (
                    f"tower_name = 'T'\ntower_thumbnail_file = {picture}\n"
                    "tower_composition_preset = [(1, 2, 3), (4, 5, 6)]\n")))
                self.assertIn("installed 1/1", self.install("tower"))
                self.assertEqual(self.rows(MASTERS[0], "SELECT floor_no,live_difficulty_id FROM m_tower_composition"),
                                 [("1", 1), ("2", 4)])
                for name in ASSETS + MASTERS:
                    with contextlib.closing(sqlite3.connect(name)) as db:
                        for table in ("m_asset_pack", "texture", "m_tower_composition"):
                            db.execute(f"DELETE FROM {table}")
                        db.commit()

    GIMMICKS = """note_gimmick_easy = [{'note_id': [1, 2], 'skill_description_id': 5}]
stage_gimmick_hard = [{'id': 9, 'skill_id': 50}]
appeal_chance_normal = [{'note_start': 1, 'note_end': 3, 'mission_type': 16, 'mission_value': 7000, 'reward_voltage': 5,
                         'wave_damage': 2, 'time': 255, 'skill_id': 60}]
"""

    def test_a_wrong_value_is_named_before_anything_is_written(self):
        """The databases take any value, and then the server stops at its start."""
        costume = [("a.unity", model("A")), ("t.png", b"T")], "costume_file = 'a.unity'\nthumbnail_file = 't.png'\nchara_id = 1\n"
        live = self.LIVE, self.LIVE_TEXT + self.GIMMICKS
        tower = [("thumb.png", b"P")], ("tower_name = 'T'\ntower_thumbnail_file = 'thumb.png'\n"
                                        "tower_composition_preset = [(1, 2, 3)]\n")
        cases = {"costume": (costume, (
                     "chara_id = 999", "chara_id = 'x'", "chara_id = 1.5", "chara_id_append = 999", "id_costume = 'abc'",
                     "id_costume = 1 << 40", "id_costume = 1099511627776", "id_costume = 100011001", "id_costume = 0",
                     "costume_name_ko = ['x']", "costume_name_ko = '\\ud800'", "id_trade_product = 'x'")),
                 "live": (live, (
                     "note_emit_msec_hard = 'x'", "note_emit_msec_hard = 3620.5", "evaluation_score_hard = 3000000000",
                     "note_stamina_damage_easy = 1000000000", "member_group_live = 100", "attribute_live = 7", "id_live = 3",
                     "id_live = 99999999999", "id_live = '/7'", "id_emblem = 'x'", "id_mission1 = id_mission2 = 5",
                     "note_gimmick_easy = [{'note_id': [1], 'skill_description_id': 6}]", "note_gimmick_easy = [1]",
                     "note_gimmick_easy = {'note_id': [1], 'skill_description_id': 5}", "note_gimmick_easy = [{'note_id': [1]}]",
                     "note_gimmick_easy = [{'note_id': 1, 'skill_description_id': 5}]", "stage_gimmick_hard = [{'id': 9, 'skill_id': 51}]",
                     "stage_gimmick_hard = [{'id': 3, 'skill_id': 50}]", "stage_gimmick_easy = stage_gimmick_hard",
                     "appeal_chance_normal = [{'note_start': 1}]", "appeal_chance_normal = [{'note_start': 1, 'note_end': 3, "
                     "'mission_type': 99, 'mission_value': 1, 'reward_voltage': 5, 'wave_damage': 2, 'time': 255, 'skill_id': 60}]",
                     "music_name_ja = {}", "easy_difficulty_file = 'jacket.png'")),
                 "tower": (tower, (
                     "tower_composition_preset = [(1, 2)]", "tower_composition_preset = []", "tower_composition_preset = 5",
                     "tower_composition_preset = [(2, 2, 2)]", "tower_composition_preset = [('a', 2, 2)]", "tower_name = []"))}
        for kind, ((members, text), lines) in cases.items():
            before = self.state()
            for line in lines:
                self.addon("mod.zip", *members, ("m.txt", text + line))
                with self.subTest(kind=kind, line=line), self.assertRaisesRegex((ValueError, RuntimeError), "mod.zip: ") as raised:
                    self.install(kind)
                if "<<" not in line and "jacket" not in line and "stage_gimmick_easy" not in line and "mission1" not in line:
                    self.assertIn(line.split(" ")[0], str(raised.exception))
                self.assertNotIn("Error", str(raised.exception))
                self.assertEqual(self.state(), before, line)
            self.addon("mod.zip", *members, ("m.txt", text))  # the corrected ZIP is not refused as "already used"
            self.assertIn("installed 1/1", self.install(kind))
        self.assertEqual(self.rows(MASTERS[1], "SELECT count(*) FROM m_live_difficulty_note_gimmick"), [(3,)])

    def test_numbers_in_any_spelling_are_written_as_numbers(self):
        self.addon("mod.zip", ("a.unity", model("A")), ("m.txt", (
            "costume_file = 'a.unity'\nchara_id = '102'\nid_costume = 77.0\ncostume_name_ko = None\ncostume_name_ja = 2024")))
        self.assertIn("installed 1/1", self.install("costume"))
        self.assertEqual(self.rows(MASTERS[0], "SELECT id,member_m_id FROM m_suit WHERE id=77"), [(77, 102)])
        self.assertEqual([self.rows(name, "SELECT message FROM m_dictionary") for name in DICTIONARIES if name.endswith("_k.db")],
                         [[("suit:77",)], [("",)], [("",)], [("2024",)]])
        self.addon("mod.zip", *self.LIVE, ("m.txt", self.LIVE_TEXT + (
            "evaluation_score_hard = '1000000'\nnote_emit_msec_easy = 3620.0\nattribute_live = '3'\nid_live = 29999.0")))
        self.assertIn("installed 1/1", self.install("live"))
        self.assertEqual(self.rows(MASTERS[0], "SELECT live_id,evaluation_s_score,note_emit_msec,default_attribute,"
                                               "live_difficulty_id FROM m_live_difficulty WHERE live_id IS NOT NULL"),
                         [(29999, 37500, 3620, 3, "29999101"), (29999, 75000, 3077, 3, "29999201"),
                          (29999, 1000000, 2534, 3, "29999301")])

    def test_a_dance_pack_cannot_name_a_file_of_the_server(self):
        import live_install_core
        for text in ("live_timeline_file = '../../userdata.db'", "live_timeline_file = 'a.unity'\ndependency_files = ['/etc/hosts']"):
            data = self.addon("dance.zip", ("a.unity", b"A"), ("modinstall.txt", text))
            self.assertTrue(data)
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "the ZIP has no file"):
                live_install_core.load_plan_from_pack("library/addons/dance.zip", str(self.root / "work"))
        self.addon("dance.zip", ("a.unity", b"A"), ("b.unity", b"B"), (
            "modinstall.txt", "live_timeline_file = 'a.unity'\ndependency_files = ['b.unity']"))
        plan = live_install_core.load_plan_from_pack("library/addons/dance.zip", str(self.root / "work"))
        self.assertEqual([Path(asset.path).read_bytes() for asset in plan.assets], [b"A", b"B"])

    def test_a_dance_pack_replaces_no_file_and_leaves_nothing_when_it_stops(self):
        import live_install_core as core
        def install(name, *members, dry_run=False):
            files = ", ".join(repr(file) for file, _ in members[1:])
            self.addon(name, *members, ("modinstall.txt", (
                f"live_timeline_file = {members[0][0]!r}\ndependency_files = [{files}]\nlive_timeline_num = 7")))
            return core.install_from_pack(f"library/addons/{name}", str(self.root), static_dir=str(self.root / "static"),
                                          backup=False, dry_run=dry_run, log=lambda line: None)
        (self.root / "static").mkdir()
        (self.root / "static/abc123").write_bytes(b"a pack of the game")
        before = self.state()
        self.assertEqual(install("a.zip", ("one.unity", model("1")), ("motion.unity", model("M")), dry_run=True)["mode"], "replace")
        real, calls = addon_store.database, []
        for stop in range(20):
            def database(name):
                calls.append(name)
                if len(calls) > stop:
                    raise OSError("the disk is full")
                return real(name)
            with patch.object(addon_store, "database", database):
                try:
                    install("a.zip", ("one.unity", model("1")), ("motion.unity", model("M")))
                    break
                except OSError:
                    calls.clear()
            self.assertEqual(self.state(), before, stop)
        self.assertEqual(stop, 10)
        self.assertEqual(self.files("static"), ["abc123", "motion", "motion_ios", "one", "one_ios"])
        installed = self.state()
        for name in ("motion", "abc123"):  # another dance with a file of that name, and one named like the game's
            with self.assertRaisesRegex(ValueError, f"“{name}” is already used"):
                install("b.zip", ("two.unity", model("2")), (name + ".unity", model("other")))
            self.assertEqual(self.state(), installed)

    def test_no_space_for_the_zips_inside_a_zip(self):
        inner = self.zipped(("a.1", model("A")), ("m.txt", "costume_file = 'a.1'"))
        self.addon("mod.zip", ("1.zip", inner))
        full = type("Usage", (), {"free": 1000})
        with patch("shutil.disk_usage", return_value=full), self.assertRaisesRegex(ValueError, "^mod.zip: This ZIP needs"):
            self.install("costume")

    def test_no_installer_runs_a_text(self):
        for script in ("costume", "live", "card", "tower"):
            source = (ROOT / f"{script}_addon_installer.py").read_text(encoding="utf-8")
            # The skill and mission texts of the server itself are the only thing left to run.
            self.assertEqual(re.findall(r"\b(?:exec|eval|compile)\((\w*)", source),
                             {"live": ["keyload"], "card": ["keyload_en"]}.get(script, []))
            self.assertNotIn("extractall(temp_directory", source)


if __name__ == "__main__":
    unittest.main()
