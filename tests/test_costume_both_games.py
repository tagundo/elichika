"""A costume that is installed works in the Android and in the iOS game, whatever the ZIP holds."""
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import textwrap
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from adminui.tools import costume_games, installers, registry  # noqa: E402
import costume_installed  # noqa: E402
import costume_management  # noqa: E402
import costume_prepare  # noqa: E402
import sifac_ios_pack as packs  # noqa: E402
import unity_platforms as platforms  # noqa: E402
from test_addon_installers import ASSETS, MASTERS, Job, Server  # noqa: E402
from unity_bundle_fixture import model  # noqa: E402

IOS, NO_TARGET = packs.IOS, -2
WORKS = "Works in both the Android and the iOS game."


class Costumes(Server):
    def setUp(self):
        super().setUp()
        for master in MASTERS:
            self.run_sql(master, "DELETE FROM m_suit WHERE id=100011001")
        self.run_sql("userdata.db", "INSERT INTO u_status(user_id) VALUES(7)")
        for member in (1, 209):
            self.run_sql("userdata.db", "INSERT INTO u_member VALUES(7,?,1)", member)

    def run_sql(self, database, query, *values):
        connection = sqlite3.connect(self.root / database)
        connection.execute(query, values)
        connection.commit()
        connection.close()

    def costume(self, files, name="mod.zip", **settings):
        """Put a ZIP into the add-on folder; `files` are {field: (file name, data)}."""
        settings = {"chara_id": 1, "costume_name_en": "Dress", "costume_name_ko": "드레스", **{field: file for field, (file, _) in files.items()}, **settings}
        self.addon(name, *dict(files.values()).items(), ("modinstall.txt", "".join(f"{key} = {value!r}\n" for key, value in settings.items())))
        return name

    def served(self, suit):
        """{catalog: {model path: plain file}} of a costume, as each game gets it."""
        found = {}
        for catalog in ASSETS:
            master = MASTERS["/jp/" in catalog]
            paths = self.rows(master, "SELECT model_asset_path FROM m_suit WHERE id=?", suit) + self.rows(
                master, "SELECT model_asset_path FROM m_suit_view WHERE suit_master_id=?", suit)
            paths += [link for path, in paths for link in self.rows(catalog, "SELECT dependency FROM member_model_dependency WHERE asset_path=?", path)]
            rows = {path: row for path, in paths for row in self.rows(catalog, "SELECT pack_name,size FROM member_model WHERE asset_path=?", path)}
            found[catalog] = {}
            for path, (pack, size) in rows.items():
                data = (self.root / "library/packs" / pack).read_bytes()
                self.assertEqual(len(data), size)
                self.assertEqual(self.rows(catalog, "SELECT file_size FROM m_asset_package_mapping WHERE package_key=? AND pack_name=?", f"suit:{suit}", pack), [(size,)])
                self.assertEqual(len(self.rows(catalog, "SELECT 1 FROM m_asset_pack WHERE pack_name=?", pack)), 1)
                found[catalog][path] = bytes(packs.crypt(data))
            self.assertEqual(self.rows(catalog, "SELECT CAST(pack_num AS INTEGER) FROM m_asset_package WHERE package_key=?", f"suit:{suit}"),
                             [(len(rows),)] if rows else [])
        return found

    def assert_both(self, suit, count=1):
        served = self.served(suit)
        for catalog, files in served.items():
            self.assertEqual([platforms.platform_of(data) for data in files.values()], ["ios" if "asset_i" in catalog else "android"] * count, catalog)
        return served

    def suits(self):
        return [number for number, in self.rows(MASTERS[0], "SELECT id FROM m_suit ORDER BY rowid")]

    def home(self):
        return dict(self.rows("userdata.db", "SELECT member_master_id,suit_master_id FROM u_member"))

    def without_names(self):
        """All rows of the catalogs without what is chosen at random."""
        return {name: {table: sorted(map(str, self.rows(name, f"SELECT {columns} FROM {table}"))) for table, columns in {
            "member_model": "asset_path,CAST(head AS INTEGER),CAST(size AS INTEGER)", "member_model_dependency": "*", "texture": "*", "m_asset_pack": "count(*)",
            "m_asset_package": "package_key,CAST(pack_num AS INTEGER)", "m_asset_package_mapping": "package_key,CAST(file_size AS INTEGER),CAST(category AS INTEGER)"}.items()}
            for name in ASSETS}


class InstallTests(Costumes):
    def test_whatever_the_zip_holds(self):
        a, i, n = model("A"), model("A", IOS), model("A", NO_TARGET)
        cases = {
            "Android": ({"costume_file": ("a.unity", a)}, {"android": a}, "The iOS version was made from your Android file."),
            "iOS": ({"costume_file": ("i.unity", i)}, {"ios": i}, "The Android version was made from your iOS file."),
            "both": ({"costume_file": ("a.unity", a), "costume_file_ios": ("i.unity", i)}, {"android": a, "ios": i}, ""),
            "swapped": ({"costume_file": ("i.unity", i), "costume_file_ios": ("a.unity", a)}, {"android": a, "ios": i}, ""),
            "Android twice": ({"costume_file": ("a.unity", a), "costume_file_ios": ("b.unity", a)}, {"android": a}, "The iOS version was made"),
            "no target": ({"costume_file": ("n.unity", n)}, {}, ""),
            "only the iOS field": ({"costume_file_ios": ("i.unity", i)}, {"ios": i}, "The Android version was made")}
        for label, (files, own, said) in cases.items():
            with self.subTest(label):
                self.setUp()
                self.costume({**files, "thumbnail_file": ("t.png", b"T")})
                result = self.install("costume")
                self.assertIn(WORKS, result)
                self.assertIn(said, result)
                suit, = self.suits()
                for catalog, files in self.assert_both(suit).items():
                    name = "ios" if "asset_i" in catalog else "android"
                    self.assertIn(own.get(name), [None, *files.values()])
                    self.assertEqual(len(self.rows(catalog, "SELECT 1 FROM texture")), 1)
                self.assertEqual(self.home(), {1: suit, 209: 1})
                before = self.state()
                result = self.install("costume")
                self.assertEqual(result, "Nothing new was installed. If the server was running, start it again.\n"
                                         "This costume is already installed for both games: Dress")
                self.assertEqual(self.state(), before)
                self.assertEqual(self.files("assets/package"), ["mod.zip"])  # nothing stays in the work folders

    def test_rina_with_any_of_her_files_missing(self):
        files = {"costume_file": ("a.unity", model("A")), "costume_file_ios": ("i.unity", model("A", IOS)),
                 "rina_unmask_costume_file": ("oa.unity", model("O")), "rina_unmask_costume_file_ios": ("oi.unity", model("O", IOS))}
        for gone in (*files, None):
            with self.subTest(gone=gone):
                self.setUp()
                self.costume({field: file for field, file in files.items() if field != gone}, chara_id=209)
                self.assertIn(WORKS, self.install("costume"))
                served = self.assert_both(self.suits()[0], 2)
                kept = {data for field, (_, data) in files.items() if field != gone}
                self.assertLessEqual(kept, {data for models in served.values() for data in models.values()})

    def test_content_decides_what_is_installed_already(self):
        self.costume({"costume_file": ("a.unity", model("A"))})
        self.install("costume")
        before = self.state()
        for files in ({"costume_file": ("x.unity", model("A", IOS))}, {"costume_file": ("y.unity", model("A"))},
                      {"costume_file": ("y.unity", model("A")), "costume_file_ios": ("x.unity", model("A", IOS))}):
            self.costume(files, costume_name_en="Other name")
            self.assertIn("already installed for both games: Dress", self.install("costume"))
        self.assertEqual(self.state(), before)
        for number, files in enumerate(({"costume_file": ("a.unity", model("B"))}, {"costume_file": ("a.unity", model("C", IOS))},
                                        {"costume_file": ("a.unity", model("A")), "costume_facedynamic_file": ("f.unity", model("F"))})):
            self.costume(files)
            self.assertIn("installed 1/1", self.install("costume"))
            self.assertEqual(len(self.suits()), number + 2)
            self.assert_both(self.suits()[-1], 1 + (number == 2))
        self.costume({"costume_file": ("a.unity", model("A"))}, chara_id=3)  # the same files for somebody else
        self.assertIn("installed 1/1", self.install("costume"))

    def test_two_models_that_differ_stay_until_the_user_chooses(self):
        mine, old = model("A", textures=b"\xf0\x05\x05\xff" * 16), model("A", IOS)
        self.costume({"costume_file": ("a.unity", mine), "costume_file_ios": ("i.unity", old)})
        result = self.install("costume")
        self.assertRegex(result, "are different: body_rim. Both were kept as they are.")
        self.assertEqual([(offer["label"], offer["params"]) for offer in self.job.offers], [
            ("Make the iOS version from the Android one", {"addon": ["mod.zip"], "make_from": "android"}),
            ("Make the Android version from the iOS one", {"addon": ["mod.zip"], "make_from": "ios"})])
        suit, = self.suits()
        self.assertEqual({*self.assert_both(suit)[ASSETS[1]].values()}, {old})
        result = installers.run_costume(Job(), {"addon": ["mod.zip"], "backup": False, "stop_server": False, "make_from": "android"})
        self.assertIn("The iOS version was made again from the Android model.", result)
        self.assertEqual(self.suits(), [suit])
        self.assertEqual({*self.assert_both(suit)[ASSETS[1]].values()}, {platforms.fit(mine, "ios")[0]})
        for path in ASSETS:  # the replaced file has no rows any more
            self.assertEqual(self.rows(path, "SELECT count(*) FROM m_asset_pack"), [(2,)])
        with self.assertRaisesRegex(ValueError, "make_from"):
            installers.run_costume(Job(), {"addon": ["mod.zip"], "make_from": "windows"})

    def differing(self, name, seed, newer=None):
        """A ZIP with two models. `newer` is the game with the one that was edited last, None: they are one costume."""
        old, new = (model(seed, textures=bytes([red, 5, 5, 255]) * 16) for red in (240, 90))
        android, ios = (platforms.fit(new if platform == newer else old, platform)[0] for platform in platforms.NUMBERS)
        self.costume({"costume_file": (seed.lower() + ".unity", android), "costume_file_ios": (seed.lower() + "i.unity", ios)}, name, costume_name_en=seed)
        return {"android": android, "ios": ios}

    def shown(self, suit):
        """{game: the model it gets}"""
        served = self.served(suit)
        return {game: next(iter(served[ASSETS[number]].values())) for number, game in enumerate(platforms.NUMBERS)}

    def test_a_choice_counts_for_the_zip_it_was_offered_for(self):
        """One answer was used for every ZIP: a newer model of another ZIP was lost, and one that did not differ was made anew."""
        zips = {"d1.zip": self.differing("d1.zip", "One", "android"), "d2.zip": self.differing("d2.zip", "Two", "ios"), "d3.zip": self.differing("d3.zip", "Three")}
        params, job = {"addon": list(zips), "backup": False, "stop_server": False}, Job()
        installers.run_costume(job, params)
        self.assertEqual([offer["label"] for offer in job.offers], [name + text for name in ("d1.zip", "d2.zip") for text in (
            ": Make the iOS version from the Android one", ": Make the Android version from the iOS one")])
        with self.assertRaisesRegex(ValueError, "one add-on"):
            installers.run_costume(Job(), params | {"make_from": "android"})
        suits = dict(zip(zips, self.suits()))
        self.assertIn("The iOS version was made again from the Android model.", installers.run_costume(Job(), params | job.offers[0]["params"]))
        self.assertEqual(self.shown(suits["d1.zip"]), {"android": zips["d1.zip"]["android"], "ios": platforms.fit(zips["d1.zip"]["android"], "ios")[0]})
        for name in ("d2.zip", "d3.zip"):
            self.assertEqual(self.shown(suits[name]), zips[name])
        before = self.state()  # nothing differs, so there is nothing to make
        result = installers.run_costume(Job(), params | {"addon": ["d3.zip"], "make_from": "android"})
        self.assertIn("already installed for both games: Three", result)
        self.assertNotIn("again", result.split("\n", 1)[1])
        self.assertEqual(self.state(), before)

    def test_a_choice_for_one_of_the_zips_inside_a_zip(self):
        zips = {f"d{number}.zip": self.differing(f"d{number}.zip", f"C{number}", "ios") for number in (1, 2)}
        self.addon("mod.zip", *((name, (self.root / "library/addons" / name).read_bytes()) for name in zips))
        self.install("costume")
        self.assertEqual([offer["params"] for offer in self.job.offers][2:], [
            {"addon": ["mod.zip"], "make_from": platform, "make_from_inside": "d2.zip"} for platform in platforms.NUMBERS])
        first, second = self.suits()
        installers.run_costume(Job(), {"backup": False, "stop_server": False} | self.job.offers[3]["params"])
        self.assertEqual(self.suits(), [first, second])
        self.assertEqual(self.shown(first), zips["d1.zip"])
        self.assertEqual(self.shown(second), {"android": platforms.fit(zips["d2.zip"]["ios"], "android")[0], "ios": zips["d2.zip"]["ios"]})

    def test_the_same_zip_after_a_choice_is_the_same_costume(self):
        """The next installation, or the other button after a wrong click, put a second costume beside the first."""
        zipped = self.differing("mod.zip", "One", "android")
        made = {"android": {"android": zipped["android"], "ios": platforms.fit(zipped["android"], "ios")[0]},
                "ios": {"android": platforms.fit(zipped["ios"], "android")[0], "ios": zipped["ios"]}}
        params = {"addon": ["mod.zip"], "backup": False, "stop_server": False}
        for first in (None, "android", "ios"):  # the choice can also come with the first installation
            with self.subTest(first=first):
                self.setUp()
                self.differing("mod.zip", "One", "android")
                installers.run_costume(Job(), params | {"make_from": first})
                suit, = self.suits()
                self.assertEqual(self.shown(suit), made.get(first, zipped))
                for choice in ("ios", "android", "android", "ios"):
                    installers.run_costume(Job(), params | {"make_from": choice})
                    self.assertEqual((self.suits(), self.shown(suit)), ([suit], made[choice]))
                    result = self.install("costume")
                    self.assertIn("already installed for both games: One", result)
                    self.assertIn(f"was made from the {platforms.GAMES[choice]} model of this ZIP.", result)
                    self.assertEqual([offer["params"]["make_from"] for offer in self.job.offers], [platforms.other(choice)])
                    self.assertEqual((self.suits(), self.shown(suit)), ([suit], made[choice]))
        # Another ZIP with one of these models is another costume.
        self.costume({"costume_file": ("other.unity", zipped["android"]), "costume_file_ios": ("own.unity", zipped["ios"])})
        self.install("costume")
        self.assertEqual(len(self.suits()), 2)

    def test_a_costume_for_one_game_is_said_and_does_not_become_the_home_costume(self):
        plain = model("A", trees=False)  # without type trees nobody can convert the picture
        Job.lang = "ko"
        self.addCleanup(setattr, Job, "lang", "en")
        self.costume({"costume_file": ("a.unity", plain), "thumbnail_file": ("t.png", b"T")})
        result = self.install("costume")
        self.assertRegex(result, "^파일 1/1개 설치 완료 — .*\nAndroid 게임에서만 쓸 수 있습니다. .*\niOS 게임에 이 의상이 없어서 홈 의상은 바꾸지 않았습니다.$")
        suit, = self.suits()
        self.assertEqual({catalog: list(files.values()) for catalog, files in self.served(suit).items()},
                         {catalog: [plain] if "asset_a" in catalog else [] for catalog in ASSETS})
        self.assertEqual(self.home(), {1: 1, 209: 1})
        self.assertEqual(self.rows("userdata.db", "SELECT suit_master_id FROM u_suit"), [(suit,)])
        for catalog in ASSETS:  # both games show the costume in their lists
            self.assertEqual(self.rows(catalog, "SELECT count(*) FROM texture"), [(1,)])
        self.assertRegex(self.install("costume"), "이 의상은 이미 설치되어 있습니다: 드레스")

    def test_without_space_the_own_game_gets_its_version_and_later_the_other_one(self):
        self.costume({"costume_file": ("i.unity", model("A", IOS))})
        with patch.object(costume_prepare.Session, "room", return_value=10):
            result = self.install("costume")
        self.assertRegex(result, "Works only in the iOS game for now: 1 MB of space is missing for the Android version. Free some space, then press .Make them work in both..\n"
                                 "The home costume was not changed, because the Android game does not have this costume.")
        suit, = self.suits()
        self.assertEqual([len(files) for files in self.served(suit).values()], [0, 1] * 4)
        self.assertIn('The Android version was added to the installed costume "Dress".', self.install("costume"))
        self.assertEqual(self.suits(), [suit])
        self.assert_both(suit)

    def test_costumes_that_earlier_installers_put_in_wrongly(self):
        """For one game only, or with a file of the wrong game: the rows end like those of a new installation."""
        self.costume({"costume_file": ("a.unity", model("A")), "rina_unmask_costume_file": ("o.unity", model("O")),
                      "costume_facedynamic_file": ("f.unity", model("F")), "thumbnail_file": ("t.png", b"T")}, chara_id=209)
        self.install("costume")
        suit, = self.suits()
        wanted, folder = self.without_names(), self.root / "library/packs"
        for name in ("a", "f", "o"):
            other = next(path for path in folder.iterdir() if path.name[8:] == name + "ios")
            own = next(path for path in folder.iterdir() if path.name[8:] == name)
            for catalog in ASSETS[1::2]:
                self.run_sql(catalog, "UPDATE member_model SET pack_name=?,size=? WHERE pack_name=?", own.name, own.stat().st_size, other.name)
                self.run_sql(catalog, "UPDATE m_asset_package_mapping SET pack_name=?,file_size=? WHERE pack_name=?", own.name, own.stat().st_size, other.name)
                self.run_sql(catalog, "UPDATE m_asset_pack SET pack_name=? WHERE pack_name=?", own.name, other.name)
        self.assertIn('The iOS version was added to the installed costume "Dress".', self.install("costume"))
        self.assertEqual((self.without_names(), self.suits()), (wanted, [suit]))
        self.assert_both(suit, 3)
        for gone in ASSETS[1::2], ASSETS[::2]:
            for catalog in gone:
                for table in ("member_model", "member_model_dependency", "m_asset_pack", "m_asset_package", "m_asset_package_mapping", "texture"):
                    self.run_sql(catalog, f"DELETE FROM {table}")
            result = self.install("costume")
            self.assertRegex(result, 'The .* version was added to the installed costume "Dress".')
            self.assertEqual({name: {**tables, "m_asset_pack": 0} for name, tables in self.without_names().items()},
                             {name: {**tables, "m_asset_pack": 0} for name, tables in wanted.items()})
            self.assert_both(suit, 3)

    def test_what_an_interrupted_installation_of_an_earlier_version_lacks_is_added(self):
        """It wrote one database after the other: the list of one game, owners, names or downloads can be missing."""
        for master in MASTERS:
            self.run_sql(master, "INSERT INTO m_suit(id,member_m_id,display_order) VALUES(1,209,1)")

        def rows():
            return {name: {table: sorted(str(row).replace("'", "") for row in self.rows(name, f"SELECT * FROM {table}")) for table in (
                "m_suit", "m_suit_view", "m_dictionary", "u_suit", "m_asset_package_mapping")}
                for name in (*ASSETS, *MASTERS, *costume_installed.DICTIONARIES.values(), "userdata.db")}
        self.costume({"costume_file": ("a.unity", model("A")), "rina_unmask_costume_file": ("o.unity", model("O")), "thumbnail_file": ("t.png", b"T")}, chara_id=209)
        self.install("costume")
        (_, suit), everything = self.suits(), rows()
        for label, gone in {"GL list": [(MASTERS[0], "m_suit", "id"), (MASTERS[0], "m_suit_view", "suit_master_id")],
                            "JP list": [(MASTERS[1], "m_suit", "id"), (MASTERS[1], "m_suit_view", "suit_master_id")],
                            "owners and names": [("userdata.db", "u_suit", "suit_master_id"), *((path, "m_dictionary", "id") for path in costume_installed.DICTIONARIES.values())],
                            "downloads": [(path, table, "package_key") for path in ASSETS[3:] for table in ("m_asset_package", "m_asset_package_mapping")]}.items():
            with self.subTest(label):
                for path, table, column in gone:
                    self.run_sql(path, f"DELETE FROM {table} WHERE {column} LIKE '%{suit}'")
                self.assertRegex(self.install("costume"), 'The costume "Dress" was only partly installed. The rest was added.')
                self.assertEqual(rows(), everything)
                self.assert_both(suit, 2)
                self.assertIn("already installed for both games: Dress", self.install("costume"))

    def test_damaged_files_change_nothing(self):
        good, before = model("A"), self.state()
        for data in (good[:len(good) // 2], b"hello", b"", good[:90] + bytes([good[90] ^ 255]) + good[91:]):
            self.costume({"costume_file": ("a.unity", data)})
            with self.assertRaisesRegex(ValueError, "^mod.zip: This file cannot be used."):
                self.install("costume")
            self.assertEqual(self.state(), before)

    def test_everything_is_ready_before_the_server_stops(self):
        events, complete = [], platforms.complete_zip
        for number in range(3):
            self.costume({"costume_file": (f"a{number}.unity", model(f"A{number}"))}, f"{number}.zip")
        job, bars = Job(), []
        job.progress = lambda done, total: bars.append((done, total))
        with patch.object(costume_prepare, "complete_zip", lambda *args, **options: events.append("complete") or complete(*args, **options)), \
                patch.object(installers, "installation_server", lambda log, **options: _Server(events)):
            result = installers.run_costume(job, {"addon": ["0.zip", "1.zip", "2.zip"], "backup": False})
        self.assertEqual(events, ["complete"] * 3 + ["stop"])
        self.assertEqual(bars, [(1, 3), (2, 3), (3, 3), (0, 3), (1, 3), (2, 3), (3, 3)])
        self.assertRegex(result, "installed 3/3 .*\n0.zip, 1.zip, 2.zip: Works in both")  # once for all with the same words

    def test_cancelled_while_the_versions_are_made(self):
        for number in range(3):
            self.costume({"costume_file": (f"a{number}.unity", model(f"A{number}"))}, f"{number}.zip")
        before, job, calls = self.state(), Job(), []
        job.should_stop = lambda: len(calls) > 1
        complete = platforms.complete_zip
        with patch.object(costume_prepare, "complete_zip", lambda *args, **options: calls.append(1) or complete(*args, **options)), \
                patch.object(installers, "installation_server", side_effect=AssertionError("the server must keep running")):
            result = installers.run_costume(job, {"addon": ["0.zip", "1.zip", "2.zip"], "backup": False})
        self.assertEqual((result, len(calls)), ("Cancelled before anything was installed. The server was not stopped.", 2))
        self.assertEqual(self.state(), before)

    def test_zips_inside_a_zip(self):
        inside = []
        for number in range(3):
            self.costume({"costume_file": (f"a{number}.unity", b"broken" if number == 1 else model(f"A{number}"))}, f"{number}.zip")
            inside.append((f"{number}.zip", (self.root / f"library/addons/{number}.zip").read_bytes()))
        self.addon("mod.zip", *inside)
        with self.assertRaisesRegex(RuntimeError, "only installed 2/3 .* 1.zip: This file cannot be used"):
            self.install("costume")
        for suit in self.suits():
            self.assert_both(suit)
        self.addon("mod.zip", inside[0], inside[2])
        self.assertRegex(self.install("costume"), "\n0.zip, 2.zip: This costume is already installed for both games: Dress")

    def test_add_to_game(self):
        path = self.root / "library" / self.costume({"costume_file": ("v" + "1" * 16 + "role1.unity", model("A"))})
        (self.root / "library/addons/mod.zip").rename(path)

        def add():
            with patch.object(installers, "installation_server", lambda log, **options: _Server([])), \
                    patch("database_backup.backup_database_files", return_value=True):
                return installers.run_costume_file(Job(), str(path), installers._file_sha256(path))
        self.assertRegex(add(), "^Costume added to the game.\n" + WORKS)
        with self.assertRaisesRegex(ValueError, "^This costume is already installed for both games: Dress$"):
            add()
        self.costume({"costume_file": ("v" + "2" * 16 + "role1.unity", model("A"))}, costume_name_en="A copy")
        (self.root / "library/addons/mod.zip").rename(path)
        add()  # the page offers another copy with another name
        for suit in self.suits():
            self.assert_both(suit)
        self.assertEqual(len(self.suits()), 2)

    def test_the_menu_of_a_phone_without_any_package(self):
        """The installer as the Termux menu starts it, with Python alone; it asks where two models differ."""
        script = textwrap.dedent("""
            import runpy, sys
            sys.modules.update(dict.fromkeys(("UnityPy", "PIL", "numpy", "lz4", "lz4.block", "texture2ddecoder", "webtools")))
            sys.path.insert(0, sys.argv[1])
            sys.argv = ["costume_addon_installer.py"]
            runpy.run_path(sys.path[0] + "/costume_addon_installer.py", run_name="__main__")
        """)
        (self.root / "library/suit").mkdir()

        def menu(answers, **environment):
            done = subprocess.run([sys.executable, "-B", "-c", script, str(ROOT)], input=answers, capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "ELICHIKA_TOOL_MODE": "cli", "TERM": "dumb", "PYTHONIOENCODING": "utf-8", **environment})
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout
        self.costume({"costume_file": ("i.unity", model("A", IOS))})
        (self.root / "library/addons/mod.zip").rename(self.root / "library/suit/mod.zip")
        self.assertIn("Android와 iOS 게임에서 모두 쓸 수 있습니다.\niOS용 파일로 Android용도 만들었습니다.", menu("1\ny\nn\n", LANG="ko_KR.UTF-8"))
        self.assertIn("This costume is already installed for both games: Dress", menu("1\ny\nn\n", LANG="C.UTF-8"))
        self.assert_both(self.suits()[0])
        self.costume({"costume_file": ("a.unity", model("B")), "costume_file_ios": ("i.unity", model("C", IOS))})
        (self.root / "library/addons/mod.zip").rename(self.root / "library/suit/mod.zip")
        self.assertIn("2. Make the Android version from the iOS one", menu("1\ny\nn\n2\n", LANG="C.UTF-8"))
        self.assertIn(platforms.fit(model("C", IOS), "android")[0], self.assert_both(self.suits()[1])[ASSETS[0]].values())
        # Each ZIP is asked about by itself, also when it is installed already.
        for name, seed in (("n1.zip", "One"), ("n2.zip", "Two")):
            wanted = self.differing(name, seed, "ios")
            (self.root / "library/addons" / name).rename(self.root / "library/suit" / name)
        said = menu("all\ny\nn\n\n1\n\n", LANG="C.UTF-8")
        self.assertEqual([line for line in said.splitlines() if "are different" in line and line.startswith("n")], [
            f"n{number}.zip: The Android and the iOS model in this ZIP are different: body_rim. Both were kept as they are. If only one of them is up to date, "
            "you can make the other one from it again." for number in (1, 2)])
        self.assertIn("The installed Android version was made from the iOS model of this ZIP.", said)
        self.assertEqual(len(self.suits()), 4)
        self.assertEqual(self.shown(self.suits()[3]), wanted)
        self.assertEqual(self.shown(self.suits()[2])["ios"], platforms.fit(self.shown(self.suits()[2])["android"], "ios")[0])


    def test_the_menu_waits_for_the_job_of_the_page(self):
        """It emptied the work folder of the page, which then called a good ZIP damaged."""
        from database_maintenance import guard
        self.costume({"costume_file": ("a.unity", model("A"))})
        for name in ("suit", "live", "card"):
            (self.root / "library" / name).mkdir()
            (self.root / "library" / name / "mod.zip").write_bytes((self.root / "library/addons/mod.zip").read_bytes())
        work = self.root / "assets/package/.cache/file"
        work.parent.mkdir(parents=True)
        work.write_text("of the page")
        environment = {**os.environ, "ELICHIKA_TOOL_MODE": "cli", "TERM": "dumb", "PYTHONIOENCODING": "utf-8", "LANG": "ko_KR.UTF-8"}
        before = self.state()
        with guard("."):
            for script, answers in (("costume_addon_installer", "1\ny\nn\n"), ("live_addon_installer", "1\ny\nn\n"), ("card_addon_installer", "\n1\ny\nn\n")):
                done = subprocess.run([sys.executable, "-B", str(ROOT / (script + ".py"))], input=answers, capture_output=True, text=True, timeout=60, env=environment)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIn("다른 작업이 아직 끝나지 않았습니다.", done.stdout)
        self.assertEqual((self.state(), work.read_text()), (before, "of the page"))


class RepairTests(Costumes):
    """Costumes that are installed for one game, or with a file of the wrong one."""

    def one_game(self, name, platform=packs.ANDROID, **files):
        """Install a costume as earlier versions did, for the game of its files."""
        self.costume({"costume_file": (name.lower() + ".unity", model(name, platform)), **files}, costume_name_en=name, costume_name_ko=name)
        with patch.object(costume_prepare.Session, "room", return_value=0):
            self.install("costume")
        return self.suits()[-1]

    def repair(self, language="en", **params):
        self.job = Job()
        self.job.lang = language
        return registry.get_tool("costume_games")["run"](self.job, {"backup": False, "stop_server": False, **params})

    def listed(self):
        return [option["label"].split(" · ")[1] for option in costume_games.options({"lang": "en"})]

    def test_every_costume_gets_what_it_lacks(self):
        self.costume({"costume_file": ("z.unity", model("Z"))})
        self.install("costume")
        self.costume({"costume_file": ("a.unity", model("A")), "thumbnail_file": ("t.png", b"T")}, costume_name_en="A")
        self.install("costume")
        wanted = self.without_names()
        a = self.suits()[-1]
        for catalog in ASSETS[1::2]:  # as an installation for Android left them
            other = [path for path, in self.rows(MASTERS[0], "SELECT model_asset_path FROM m_suit WHERE id=?", a)]
            pack, = self.rows(catalog, "SELECT pack_name FROM member_model WHERE asset_path=?", *other)[0]
            for table, where, value in (("member_model", "pack_name", pack), ("m_asset_pack", "pack_name", pack), ("member_model_dependency", "asset_path", other[0]),
                                        ("m_asset_package", "package_key", f"suit:{a}"), ("m_asset_package_mapping", "package_key", f"suit:{a}")):
                self.run_sql(catalog, f"DELETE FROM {table} WHERE {where}=?", value)
            self.run_sql(catalog, "DELETE FROM texture")
            self.run_sql(catalog, "DELETE FROM m_asset_pack WHERE pack_name LIKE '%t'")
            self.run_sql(catalog, "DELETE FROM m_asset_package_mapping WHERE package_key='main'")
            self.run_sql(catalog, "UPDATE m_asset_package SET pack_num=0 WHERE package_key='main'")
        masters = {name: (self.root / name).read_bytes() for name in (*MASTERS, "userdata.db")}
        self.assertEqual(self.listed(), ["A"])
        result = self.repair("ko")
        self.assertEqual(result, "의상 1개 중 1개에 추가했습니다 — 서버를 다시 시작한 뒤 게임을 다시 실행하면 적용됩니다.\nHonoka Kousaka · 드레스: Android와 iOS 게임에서 모두 쓸 수 있습니다.")
        self.assertEqual(self.without_names(), wanted)
        self.assert_both(a)
        self.assertEqual({name: (self.root / name).read_bytes() for name in masters}, masters)  # number, name, owners
        before = self.state()
        self.assertEqual((self.listed(), self.repair()), ([], "All installed costumes work in both games."))
        self.assertEqual(self.state(), before)

    def test_the_file_of_the_wrong_game(self):
        """The header decides, also where every catalog has a row: swapped files, one file for both, no target."""
        def files(catalog):
            return self.rows(catalog, "SELECT pack_name,size FROM member_model")[0]
        for label in ("swapped", "Android for both", "no target"):
            with self.subTest(label):
                self.setUp()
                self.costume({"costume_file": ("a.unity", model("A"))})
                self.install("costume")
                suit, folder = self.suits()[0], self.root / "library/packs"
                android, ios = files(ASSETS[0]), files(ASSETS[1])
                if label == "no target":
                    data = bytes(packs.crypt(model("A", NO_TARGET)))
                    (folder / "00000000none").write_bytes(data)
                    android = ios = "00000000none", len(data)
                rows = {"swapped": (ios, android), "Android for both": (android, android), "no target": (android, android)}[label]
                for number, catalog in enumerate(ASSETS):
                    for table, size in (("member_model", "size"), ("m_asset_package_mapping", "file_size")):
                        self.run_sql(catalog, f"UPDATE {table} SET pack_name=?,{size}=?", *rows[number % 2])
                    self.run_sql(catalog, "UPDATE m_asset_pack SET pack_name=? WHERE pack_name<>'abc123'", rows[number % 2][0])
                self.assertEqual(self.listed(), ["Dress"])
                with patch.object(costume_installed, "_convert", side_effect=AssertionError("both files are there")) if label == "swapped" else contextlib.nullcontext():
                    self.assertIn("Dress: Works in both the Android and the iOS game.", self.repair())
                self.assert_both(suit)
                for catalog in ASSETS:  # the wrong file has no rows any more
                    self.assertEqual(self.rows(catalog, "SELECT pack_name FROM m_asset_pack ORDER BY pack_name<>'abc123'")[1:], [files(catalog)[:1]])

    def test_only_the_chosen_ones_and_costumes_with_the_same_model(self):
        first, second = self.one_game("A"), self.one_game("B", IOS)
        # A colour of a costume is a costume of its own with the same model.
        for master in MASTERS:
            self.run_sql(master, "INSERT INTO m_suit(id,member_m_id,name,model_asset_path) SELECT 5,member_m_id,name,model_asset_path "
                                 "FROM m_suit WHERE id=?", first)
        for catalog in ASSETS[::2]:
            for table in ("m_asset_package", "m_asset_package_mapping"):
                columns = [column for _, column, *_ in self.rows(catalog, f"PRAGMA table_info({table})")]
                self.run_sql(catalog, f"INSERT INTO {table}({','.join(columns)}) SELECT {','.join(columns).replace('package_key', chr(39) + 'suit:5' + chr(39))} "
                                      f"FROM {table} WHERE package_key=?", f"suit:{first}")
        self.assertEqual(sorted(self.listed()), ["A", "A", "B"])
        self.assertIn("1 of 1", self.repair(costumes=[str(second)]))
        self.assert_both(second)
        self.assertEqual(self.listed(), ["A", "A"])
        real = costume_installed._convert
        with patch.object(costume_installed, "_convert", side_effect=real) as convert:
            self.assertIn("2 of 2", self.repair())
        self.assertEqual(convert.call_count, 1)
        for suit in (first, 5):
            self.assert_both(suit)

    def test_what_cannot_be_made_is_said_once(self):
        """Without type trees nobody can convert the picture. The page does not go on asking for it."""
        self.costume({"costume_file": ("a.unity", model("A", trees=False))}, costume_name_en="A")
        self.install("costume")
        fine = self.one_game("B")
        self.assertEqual(sorted(self.listed()), ["A", "B"])
        result = self.repair()
        self.assertIn("1 of 2 — ", result)
        self.assertIn("\nHonoka Kousaka · A: Works only in the Android game: a part of the file ", result)
        self.assertIn("\nHonoka Kousaka · B: Works in both", result)
        self.assertEqual(self.listed(), [])
        costume_installed._hopeless.clear()  # the page was started again
        self.assertEqual(self.listed(), [])
        with patch.object(costume_installed, "RULES", 2):  # a later version may be able to do it
            self.assertEqual(self.listed(), ["A"])
        self.assert_both(fine)
        self.assertEqual([len(files) for files in self.served(self.suits()[0]).values()], [1, 0] * 4)

    def test_costumes_whose_files_are_gone(self):
        self.one_game("A")
        self.assertEqual(self.listed(), ["A"])
        for path in (self.root / "library/packs").iterdir():
            path.unlink()
        before = self.state()
        self.assertEqual(self.repair(), 'The files of the costume "A" are no longer on this device. Install it again.')
        self.assertEqual((self.state(), self.listed()), (before, []))

    def test_packs_that_somebody_sorted_into_folders(self):
        """The server serves them from there, and so does the tool that looks for lost files."""
        from adminui.tools import reset
        suit = self.one_game("A")
        folder, addons = self.root / "library/packs", self.root / "library/addons"
        for number, sorted_into in enumerate(("mods", "mods/deeper", "")):
            (folder / sorted_into).mkdir(exist_ok=True)
            for path in [path for path in folder.rglob("*") if path.is_file()]:
                path.rename(folder / sorted_into / path.name)
            self.assertEqual(reset.run_missing_costumes(Job(), {}), reset.COMPLETE)
            if not number:
                self.assertEqual(self.listed(), ["A"])
                self.assertIn("A: Works in both", self.repair())
            self.assertEqual(self.listed(), [])
            self.assertIn("already installed for both games: A", self.install("costume"))
        self.assert_both(suit)
        (addons / "mod.zip").unlink()

    def test_the_missing_space_of_a_costume_with_two_models(self):
        files = {"costume_file": ("a.unity", model("A")), "rina_unmask_costume_file": ("o.unity", model("O"))}
        self.costume(files, chara_id=209)
        said = f"{sum(len(data) for _, data in files.values())} B of space is missing"
        with patch.object(platforms, "_megabytes", side_effect=lambda size: f"{size} B"), patch.object(costume_prepare.Session, "space", return_value=0), \
                patch.object(costume_prepare.Session, "room", return_value=0):
            for result in (self.install("costume"), self.repair()):
                self.assertEqual(result.count("of space is missing"), 1)
                self.assertIn(said, result)

    def test_without_space_and_when_it_is_cancelled(self):
        suits = [self.one_game(name) for name in "ABC"]
        before = self.state()
        with patch.object(costume_prepare.Session, "space", return_value=0):
            self.assertRegex(self.repair(), 'Works only in the Android game for now: 1 MB of space is missing for the iOS version. Free some space, then press "Make them work in both".')
        self.job = Job()
        self.job.should_stop = lambda: sum("Preparing" in line for line in self.job.lines) == 2
        self.assertRegex(costume_games.run(self.job, {"backup": False}), "^Cancelled before anything was installed.")
        self.assertEqual(self.state(), before)
        self.assertEqual(sorted(self.listed()), ["A", "B", "C"])  # it is offered again
        real, calls = costume_installed.put, []

        def put(*arguments):
            calls.append(arguments)
            return real(*arguments)
        self.job = Job()
        self.job.should_stop = lambda: len(calls) == 2
        with patch.object(costume_installed, "put", put):
            self.assertRegex(costume_games.run(self.job, {"backup": False, "stop_server": False}), "2 of 3 — .*\nHonoka Kousaka · ., Honoka Kousaka · .: Works in both")
        for suit in sorted(suits)[:2]:
            self.assert_both(suit)
        self.assertEqual(len(self.listed()), 1)

    def test_a_cancelled_repair_does_not_praise_a_private_face_of_the_other_game(self):
        self.costume({"costume_file": ("a.unity", model("A")), "costume_facedynamic_file": ("f.unity", model("F"))})
        self.install("costume")
        face, = {link for link, in self.rows(ASSETS[0], "SELECT dependency FROM member_model_dependency") if link in {
            path for path, in self.rows(ASSETS[0], "SELECT asset_path FROM member_model")}}
        packs_of = [self.rows(ASSETS[number], "SELECT pack_name,size FROM member_model WHERE asset_path=?", face)[0] for number in (0, 1)]
        for number, catalog in enumerate(ASSETS):  # as an earlier version registered them
            self.run_sql(catalog, "UPDATE member_model SET pack_name=?,size=? WHERE asset_path=?", *packs_of[1 - number % 2], face)
        self.assertEqual(self.listed(), ["Dress"])
        self.job = Job()
        self.job.should_stop = lambda: any("Preparing" in line for line in self.job.lines)
        self.assertNotIn("Works in both", costume_games.run(self.job, {"backup": False, "stop_server": False}))
        self.assertEqual(costume_installed.works_in(costume_installed.gaps()[0].suit), ())
        self.assertIn("Dress: Works in both", self.repair())
        self.assert_both(self.suits()[0], 2)

    def test_the_server_stops_for_the_writes_alone_and_a_backup_comes_first(self):
        events, convert, put = [], costume_installed._convert, costume_installed.put
        for name in "AB":
            self.one_game(name)
        with patch.object(costume_games, "installation_server", lambda log, **options: _Server(events)), \
                patch("database_backup.backup_database_files", side_effect=lambda: events.append("backup") or True), \
                patch.object(costume_installed, "_convert", side_effect=lambda *args: events.append("make") or convert(*args)), \
                patch.object(costume_installed, "put", side_effect=lambda *args: events.append("write") or put(*args)):
            self.repair(backup=True)
        self.assertEqual(events, ["make", "make", "stop", "backup", "write", "write"])

    def test_a_busy_database_is_said_and_nothing_is_written(self):
        import addon_store
        self.one_game("A")
        before = self.state()
        with contextlib.closing(sqlite3.connect(self.root / ASSETS[7])) as reader, patch.object(addon_store, "WAIT", 0.01):
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM m_asset_pack").fetchone()
            with self.assertRaisesRegex(RuntimeError, "A: 게임 데이터가 사용 중이라 아무것도 바꾸지 않았습니다."):
                self.repair("ko")
        self.assertEqual(self.state(), before)
        self.assertIn("Works in both", self.repair())

    def test_a_restored_backup_is_offered_again_and_makes_no_second_file(self):
        suit = self.one_game("A")
        backup = {path: path.read_bytes() for path in self.root.rglob("*.db")}
        self.repair()
        files = self.files("library/packs")
        for path, data in backup.items():
            path.write_bytes(data)
        self.assertEqual(self.listed(), ["A"])
        self.repair()
        self.assert_both(suit)
        self.assertEqual((self.files("library/packs"), self.listed()), (files, []))

    def test_an_error_in_the_middle_leaves_the_costume_as_it_was(self):
        import addon_store
        suit, before = self.one_game("A"), self.state()
        real, calls = addon_store.database, []
        for stop in range(0, 5000, 23):
            def database(path):
                calls.append(path)
                if len(calls) > stop:
                    raise OSError("the disk is full")
                return real(path)
            with patch.object(addon_store, "database", database):
                try:
                    self.repair()
                    break
                except OSError:
                    calls.clear()
            self.assertEqual(self.state(), before, stop)
        self.assertGreater(stop, 100)
        self.assert_both(suit)

    def test_the_menu_of_a_phone(self):
        suit = self.one_game("A", IOS)
        environment = {**os.environ, "LANG": "ja_JP.UTF-8", "PYTHONIOENCODING": "utf-8"}
        done = subprocess.run([sys.executable, "-B", str(ROOT / "costume_installed.py")], input="y\nn\n", capture_output=True, text=True, env=environment, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("インストール済みの衣装1着は片方のゲームでしか使えません。\n- A\n両方のゲーム用にする? (y/n): ", done.stdout)
        self.assertIn("A: AndroidとiOSのどちらのゲームでも使えます。", done.stdout)
        self.assert_both(suit)

    def test_the_page_and_the_module_use_the_same_words(self):
        from adminui import i18n
        for kind in ("repair", "repair_button"):
            korean, english, japanese = platforms.TEXTS[kind]
            self.assertEqual((i18n.tr(english, "ko"), i18n.tr(english, "ja")), (korean, japanese))


class RemovalTests(Costumes):
    """Remove Costume of the page, for costumes from ordinary ZIPs. They have no record of their installation."""

    def setUp(self):
        super().setUp()
        for master in MASTERS:
            self.run_sql(master, "INSERT INTO m_suit(id,member_m_id,name,model_asset_path,display_order) VALUES(1,209,'k.stock','stockmodel',1)")
        costume_management.write_stock_index(self.root / "assets", self.root / costume_management.STOCK_INDEX, "a" * 40)

    def remove(self, *suits):
        from adminui.tools import costume_delete
        self.run_sql("userdata.db", "UPDATE u_member SET suit_master_id=1")
        params, lines = {"installations": [f"legacy:{suit}" for suit in suits]}, Job()
        with patch.object(costume_management, "assert_server_stopped"), patch("adminui.serverctl.stop_server"):
            preview = costume_delete.run_costume_delete(lines, params | {"action": "preview"})
            self.assertIn("Review complete", preview)
            costume_delete.run_costume_delete(Job(), params | {"action": "delete", "review_token": json.loads(lines.lines[-1])["review_token"]})

    def everything(self):
        """All rows without versions, and the packs."""
        return {(name, table): sorted(map(str, self.rows(name, f"SELECT {'package_key,CAST(pack_num AS INTEGER)' if table == 'm_asset_package' else '*'} FROM {table}")))
                for name in (*ASSETS, *MASTERS, *costume_installed.DICTIONARIES.values(), "userdata.db")
                for table, in self.rows(name, "SELECT name FROM sqlite_master WHERE type='table'") if table != "u_member"}, self.kept()

    def kept(self):
        """The packs that no removal moved away."""
        return sorted(path.name for path in (self.root / "library/packs").rglob("*") if path.is_file() and ".elichika-quarantine" not in path.parts)

    def rina(self, name="mod.zip", seed="A", **settings):
        self.costume({"costume_file": ("a.unity", model(seed)), "rina_unmask_costume_file": ("o.unity", model(seed + "O")),
                      "costume_facedynamic_file": ("f.unity", model(seed + "F")), "thumbnail_file": ("t.png", seed.encode())}, name, chara_id=209, **settings)

    def test_nothing_stays_of_an_ordinary_costume(self):
        self.rina(costume_name_en="First", seed="B")
        self.install("costume")
        (self.root / "library/packs/mods").mkdir()  # and where somebody sorted its packs
        before = self.everything()
        self.rina()
        self.install("costume")
        suit = self.suits()[-1]
        for path in (self.root / "library/packs").iterdir():
            if path.is_file() and path.name not in before[1]:
                path.rename(self.root / "library/packs/mods" / path.name)
        self.remove(suit)
        self.assertEqual(self.everything(), before)

    def test_what_another_costume_uses_stays(self):
        self.rina()
        self.install("costume")
        first = self.suits()[-1]
        self.costume({"costume_file": ("a.unity", model("A")), "rina_unmask_costume_file": ("o.unity", model("AO"))}, chara_id=209)  # without the face
        self.install("costume")
        second = self.suits()[-1]
        self.assertNotEqual(first, second)
        before = self.served(second)
        self.remove(first)
        self.assertEqual(self.served(second), before)
        self.assertEqual(sorted(name[8:] for name in self.kept()), ["a", "aios", "o", "oios"])

    def test_the_number_of_a_costume_is_free_after_its_removal(self):
        self.rina(id_costume=777)
        self.install("costume")
        self.remove(777)
        self.assertIn("installed 1/1", self.install("costume"))
        # Earlier versions left the downloads and the name behind.
        for master in MASTERS:
            for table, column in (("m_suit", "id"), ("m_suit_view", "suit_master_id")):
                self.run_sql(master, f"DELETE FROM {table} WHERE {column}=777")
        self.assertIn("installed 1/1", self.install("costume"))
        self.assert_both(777, 3)
        self.assertEqual(self.rows("userdata.db", "SELECT count(*) FROM u_suit WHERE suit_master_id=777"), [(1,)])


class _Server:
    restart_pending = restarted = restart_allowed = False

    def __init__(self, events):
        self.events = events

    def __enter__(self):
        self.events.append("stop")
        return self

    def __exit__(self, *_):
        return False


if __name__ == "__main__":
    unittest.main()
