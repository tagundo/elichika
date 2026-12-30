"""The settings text of an add-on ZIP is read, never run; its files stay in their folder."""
from pathlib import Path
import json
import re
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import addon_zip  # noqa: E402
from addon_zip import AddonError, load_addon, parse_settings  # noqa: E402

# What the Mod Packer of the modding tools writes (single and two-platform), and the text of the first add-ons.
PACKER = '''costume_name_en = "Dress"
costume_name_ko = "드레스"
costume_name_zh = "Dress"
costume_name_ja = "ドレス"
costume_description = "Dress"

costume_file = "dress.unity"
thumbnail_file = "thumbnail.png"
chara_id = 209

rina_unmask_costume_file = "dressopen.unity"

# dual platform package (new installer registers iOS side too;
# old installer safely ignores these and installs the android files above)
costume_file_ios = "dressios.unity"
rina_unmask_costume_file_ios = ""'''
FIRST = '''costume_name_en = "Basebody"
costume_name_ja = "Basebody"
costume_description = "Self Explain"

costume_file = "4h6u6z0.unity"
thumbnail_file = "nesodia.jpg"
chara_id = 104

# uncomment rina_unmask_costume_file if you going add rina costume
# rina_unmask_costume_file = "assets/data/temp/your_rina_unmasked_file"

# do not delete "assets/data/temp/"
'''
LIVE = '''music_name_en = "Song" ; music_file = "song.acb"
music_name_ko = music_name_zh = music_name_ja = music_name_en
member_group_live = 2
	# 1 - Myuzu
evaluation_score_hard = 100 * 5000
stage_gimmick_easy = [
    {
        'id': 2,
        'skill_id': 3
    }
]
note_gimmick_easy = [{'note_id': [1, 2, 3, 4], 'skill_description_id': 50022301}]
appeal_chance_hard = [
    {
        'note_start': 2,
        'note_end': 3,
        'mission_type': 16,
        'reward_voltage': 267000,
        'time': 255,
        'skill_id': 50000001,
    }
]
'''
TOWER = '''tower_name = "Tower"
tower_description = """two
lines"""
tower_thumbnail_file = temp_directory + "thumb.png"
tower_composition_preset = [(10001101, 1000, 1), [10001201, -5, 2]]
'''


def fenced(path):
    """The code blocks of a document of this repository that set a file."""
    return [block for block in re.findall(r"```\w*\n(.*?)```", path.read_text(encoding="utf-8"), re.S)
            if re.search(r"(?m)^\w+_file\w* *=", block)]


def as_before(text, names):
    """What running the text gave: only for the texts of this file and this repository."""
    values = dict(names)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        exec(text, values)
    return {name: value for name, value in values.items() if not name.startswith("__")}


class ReadTests(unittest.TestCase):
    def test_every_template_and_example_reads_as_it_ran(self):
        texts = [(ROOT / "sdk/costume/template.txt").read_text(encoding="utf-8"),
                 *fenced(ROOT / "sdk/costume/README.md"), *fenced(ROOT / "docs/dance_live_timeline.md"),
                 *fenced(ROOT / "docs/live_addon_reuse.md"), PACKER, FIRST, LIVE, TOWER]
        self.assertGreaterEqual(len(texts), 8)
        # The defaults of the live and card installers are the only list of all their settings.
        for script in ("live_addon_installer.py", "card_addon_installer.py"):
            source = (ROOT / script).read_text(encoding="utf-8")
            texts.append(re.search(r'(?s)_installer_names"}\n(.*?)\nADDON_DEFAULTS', source)[1])
        for text in texts:
            names = {"temp_directory": "assets/data/temp/", "costume_name_en": ""}
            with self.subTest(text=text[:60]):
                expected = as_before(text, names)
                self.assertGreater(len(expected), 4)
                self.assertEqual({**names, **parse_settings(text, names=dict(names))}, expected)
                for raw in (text.encode("utf-8-sig"), text.replace("\n", "\r\n").encode(), text.encode("utf-16")):
                    self.assertEqual({**names, **parse_settings(raw, names=dict(names))}, expected)

    def test_the_modding_tools_packer_is_understood(self):
        source = ROOT / "modtools/unity_costumemod_packer.py"
        if not source.is_file():
            self.skipTest("modtools is not checked out")
        code = re.search(r"(?ms)^def generate_modinstall_txt\(.*?(?=^\S)", source.read_text(encoding="utf-8"))[0]
        packer = {"re": re, "_json": json}
        exec(code, packer)
        for values in (("이름", "a.unity", "thumb.png", 101), ('The "best" \\ one', "a.unity", "thumb.png", 101), ("R", "a.unity", "thumb.png", 209, "b.unity"),
                       ("R", "a.unity", "thumb.png", 209, "b.unity", "c.unity", "d.unity")):
            text = packer["generate_modinstall_txt"](*values)
            self.assertEqual(parse_settings(text), as_before(text, {}))

    def test_what_authors_build(self):
        text = '''"""a comment"""
chara_id = 101
costume_file = "body." + str(chara_id)   # the member as extension
rina_unmask_costume_file = f"open{chara_id}.{chara_id}"
costume_name_en, costume_name_ko = "A", 'It\\'s "B"'
costume_name_en += " v" "2"
id_costume: int = int("77") * 10 + 5 - 1
costume_description = r"C:\\mods" + """ x
y"""
print("thank you")
pass
half = 7 / 2; whole = 7 // 2; rest = 7 % 2; plus = +1; minus = -2.5
values = {"a": (1, None, True), 2: [], "s": {1, 2}}
chara_id_append = None
notes = list(range(2, 6)) + [9, 11] + list((20, 21)); pairs = ((1, 2),) + ((3, 4),); odd = tuple(range(1, 9, 2))
'''
        self.assertEqual(parse_settings(text), as_before(text, {}))
        self.assertEqual(parse_settings("notes = range(2, 5)"), {"notes": [2, 3, 4]})
        for text in ("a = [1] * 99", "a = range(99999999999999999999)", "a = list(range(600000)) + list(range(600000))", "a = range()",
                     "a = range(1.5)", "a = range(1, 9, 0)", "a = [1] + (2,)", "a = list('abc')", "a = list([1], [2])"):
            with self.subTest(text=text), self.assertRaises(AddonError):
                parse_settings(text)

    def test_a_line_that_sets_nothing_is_skipped(self):
        """Running such a line failed after everything before it was set, so these add-ons were installed."""
        log = []
        text = "chara_id = 1\n%s\ncostume_name_en = 'A'\n"
        for line in ("Author: Yousifrill", "www.example.com", "Enjoy", "a, b", "x = y",
                     "costume_name_th = costume_name_thai"):
            names = {"chara_id": None, "costume_name_en": "", "costume_file": ""}
            with self.subTest(line=line):
                self.assertEqual(parse_settings(text % line, "a.txt", names, log.append), {"chara_id": 1, "costume_name_en": "A"})
                self.assertEqual(log.pop(), f"a.txt, line 2: “{line}” sets nothing and was skipped.")
        # What names a setting, or would have been run, is never skipped
        for line in ("costume_file: body.unity", "costume_name_en = chara", "chara_id: 5", "Author: input()", "a.b()", "x = open('y')",
                     "a[input()]", "[input() for i in 'a']", "x = [y]", "Author: [i for i in y]", "import os", "x = y\ncostume_name_en = x"):
            with self.subTest(line=line), self.assertRaises(AddonError):
                parse_settings(text % line, "a.txt", {"chara_id": None, "costume_name_en": "", "costume_file": ""}, log.append)

    def test_nothing_in_a_text_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "ran"
            for line in (f"open({str(marker)!r}, 'w').write('x')", "import os", "__import__('os').system('true')",
                         f"costume_name_en = open({str(marker)!r}, 'w')", "costume_name_en = [i for i in range(3)]", "range(3)", "x = range(9999999999999)",
                         "costume_name_en = (lambda: 1)()", "costume_name_en = 'a'.upper()", "costume_name_en = missing",
                         "if True:\n    costume_name_en = 1", "for i in (1,): pass", "def f(): pass", "class A: pass",
                         "costume_name_en = f'{1!r}'", "costume_name_en = f'{1:>9999999999}'", "costume_name_en = 'a' * 9",
                         "costume_name_en = 9 ** 9", "costume_name_en = 1 / 0", "costume_name_en = int('x')",
                         "costume_name_en = {[]: 1}", "costume_name_en = str", "costume_name_en = b'x'", "del chara_id",
                         "costume_name_en.x = 1", "a, b = 1", "raise SystemExit", "x = print('a')",
                         "costume_name_en = [*'ab']", "costume_name_en = {**{}}", "assert False", "global x", "x = y = z"):
                with self.subTest(line=line), self.assertRaises(AddonError) as raised:
                    parse_settings("chara_id = 1\n" + line + "\nchara_id = 2\n", "mod/a.txt")
                self.assertIn("mod/a.txt, line ", str(raised.exception))
                self.assertIn(line.split("\n")[0][:40], str(raised.exception))
            self.assertFalse(marker.exists())

    def test_a_small_text_cannot_grow_or_crash(self):
        grown = "a = 'x' * 1\n"
        for text in ("a = 'xxxxxxxx'\n" + "a = a + a\n" * 60, "a = 'xxxxxxxx'\n" + "a = f'{a}{a}'\n" * 60,
                     "a = 9\n" + "a = a * a\n" * 60, "a = [1]\n" + "a = [a, a]\n" * 60,
                     "a = {1: 2}\n" + "a = {1: a, 2: a}\n" * 60, "a = [1]\nb = f'{a}'", "a = 1\n" + "a += a\n" * 5000,
                     "x = " + "-" * 60000 + "1\n", "x = " + "[" * 5000 + "]" * 5000 + "\n", "x = " + "9" * 9000, "a\0 = 1",
                     grown):
            with self.subTest(text=text[:20]), self.assertRaises(AddonError):
                parse_settings(text)

    def test_a_hostile_text_needs_no_time_memory_or_stack(self):
        """In a job thread with the 1 MB stack of a phone: too deep a text ended the whole app there."""
        import subprocess
        script = """
import sys, threading, time
sys.path.insert(0, sys.argv[1])
import addon_zip, live_install_core
TEXTS = ('a=' + '1 if 1 else ' * 6000 + '1', 'costume_file=1' + '\\n' * 100000 + ')', '!' + '\\n' * 1000000,
         'a=[' + '1,' * 400000 + ']', 'a="' + 'x' * 60000 + '"\\nb=[' + 'a+"1",' * 9000 + ']',
         'a="' + 'x' * 60000 + '"\\nb=[' + 'f"{a}1",' * 6000 + ']', 'a=' + 'not ' * 30000 + '1', 'a=[' + 'str(' * 30000)
def job():
    for text in TEXTS:
        start = time.monotonic()
        for read in (addon_zip.parse_settings, live_install_core.parse_modinstall_txt):
            try:
                read(text)
            except addon_zip.AddonError:
                pass
        addon_zip._sets(text.encode(), {'costume_file'})
        print('%.1f' % (time.monotonic() - start), text[:20].strip(), flush=True)
threading.stack_size(1 << 20)
thread = threading.Thread(target=job); thread.start(); thread.join()
try:
    import resource
    print('MB', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss >> (20 if sys.platform == 'darwin' else 10))
except ImportError:
    print('MB', 0)
"""
        done = subprocess.run([sys.executable, "-B", "-c", script, str(ROOT)], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 9, done.stdout + done.stderr)
        self.assertLess(int(lines[-1].split()[1]), 300, done.stdout)

    def test_the_sentence_names_file_line_and_text(self):
        with self.assertRaises(AddonError) as raised:
            parse_settings('costume_name_en = "A"\n\ncostume_file = “body.unity”\n', "modinstall.txt")
        self.assertEqual(str(raised.exception), "modinstall.txt, line 3: “costume_file = “body.unity”” cannot be read. "
                                                "Only text, numbers and lists can be used there.")
        with self.assertRaises(AddonError) as raised:
            parse_settings("costume_name_en = '한'".encode("cp949"), "a.txt")
        self.assertEqual(str(raised.exception), "a.txt is not saved as UTF-8 text.")

    def test_every_sentence_is_translated(self):
        from adminui import i18n
        sentences = [value for name, value in vars(addon_zip).items() if name.isupper() and isinstance(value, str)
                     and " " in value]
        self.assertEqual(len(sentences), 26)
        for sentence in sentences:
            for language in ("ko", "ja"):
                translated = i18n.tr(sentence, language)
                self.assertNotEqual(translated, sentence)
                self.assertEqual(sorted(re.findall(r"{\w+}", translated)), sorted(re.findall(r"{\w+}", sentence)))


class ArchiveTests(unittest.TestCase):
    DEFAULTS = {"costume_file": "", "thumbnail_file": "", "costume_name_en": "", "chara_id": None}

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = str(self.root / "cache") + "/"
        self.log = []

    def zipped(self, *members):
        path = self.root / "mod.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in members:
                archive.writestr(name, data)
        return path

    def load(self, *members, required=("costume_file",), files=("costume_file", "thumbnail_file")):
        return load_addon(self.zipped(*members), self.folder, self.DEFAULTS, required, files, log=self.log.append)

    def refused(self, text, *members, **options):
        with self.assertRaises(AddonError) as raised:
            self.load(*members, **options)
        self.assertEqual(raised.exception.text, text, raised.exception)
        return str(raised.exception)

    def test_any_name_and_a_readme(self):
        settings = 'costume_file = "a.unity"\nunknown = 1\n'
        got = self.load(("umi.txt", settings), ("a.unity", b"A"), ("README.txt", "Hello!\nUse costume_file = \"x\" & enjoy"),
                        ("__MACOSX/._umi.txt", b"\0\5\x16"), ("docs/notes.TXT", "just words"))
        self.assertEqual(got, {**self.DEFAULTS, "costume_file": "a.unity"})
        self.assertEqual((Path(self.folder) / "a.unity").read_bytes(), b"A")
        self.assertEqual(len(self.log), 2)

    def test_long_texts_are_no_settings(self):
        words = b"!" + b"\n" * 5000000
        got = self.load(("a.txt", 'costume_file = "a.unity"'), ("a.unity", b"A"), ("readme.txt", words))
        self.assertEqual(got["costume_file"], "a.unity")
        self.assertEqual(self.log, ["readme.txt is too long for a settings text."])
        many = [(f"{number}.txt", b"x = '%s'" % (b"y" * 120000)) for number in range(12)]
        self.assertEqual("a.txt is too long for a settings text.", self.refused(
            addon_zip.TOO_LONG, ("a.txt", "costume_file = 'a.unity'" + " " * addon_zip.MAX_TEXT), ("a.unity", b"A")))
        self.refused(addon_zip.TOO_LONG, *many, ("a.unity", b"A"), ("z.txt", b"costume_file = 'a.unity'" + b"\n" * 99999))

    def test_later_texts_add_to_earlier_ones(self):
        got = self.load(("1.txt", 'costume_name_en = "N"\ncostume_file = "a.unity"'), ("a.unity", b"A"),
                        ("2.txt", "chara_id = 5\ncostume_name_en = costume_name_en + '!'"))
        self.assertEqual((got["costume_name_en"], got["chara_id"]), ("N!", 5))

    def test_a_settings_text_with_code_is_refused_even_beside_a_good_one(self):
        good = ("a.txt", 'costume_file = "a.unity"')
        self.assertIn("b.txt, line 1", self.refused(addon_zip.UNREADABLE, good, ("a.unity", b"A"),
                                                    ("b.txt", "chara_id = eval('1')")))
        self.assertEqual(self.load(good, ("a.unity", b"A"), ("b.txt", "import os"))["costume_file"], "a.unity")
        self.assertIn("a.txt, line 2", self.refused(addon_zip.UNREADABLE, ("a.unity", b"A"),
                                                    ("a.txt", 'costume_file = "a.unity"\nchara_id = 101)')))

    def test_missing_settings_and_files(self):
        self.refused(addon_zip.NO_SETTINGS, ("readme.txt", "hello"), ("a.unity", b"A"))
        self.refused(addon_zip.NO_SETTINGS, ("a.unity", b"A"))
        # The guard text of shared-board packages, which this installer cannot use
        self.refused(addon_zip.NO_SETTINGS, ("modinstall.txt", "costume_file = None\ncostume_file_ios = None\n"))
        self.assertIn("“t.png”", self.refused(addon_zip.NO_FILE, ("a.txt", 'costume_file="a.unity"\nthumbnail_file="t.png"'),
                                              ("a.unity", b"A")))
        self.assertEqual(self.load(("a.txt", 'costume_file="a.unity"\nthumbnail_file=None'), ("a.unity", b"A"))
                         ["thumbnail_file"], "")

    def test_only_files_that_are_used_have_to_be_there(self):
        text = "costume_file = 'a.unity'\nthumbnail_file = 'your_picture'"
        got = load_addon(self.zipped(("a.txt", text), ("a.unity", b"A")), self.folder, self.DEFAULTS, ("costume_file",),
                         ("costume_file", "thumbnail_file"), log=self.log.append, unused=lambda values: ["thumbnail_file"])
        self.assertEqual((got["costume_file"], got["thumbnail_file"]), ("a.unity", ""))
        self.assertEqual(self.log, ["thumbnail_file is not used for this add-on and was ignored."])

    def test_one_file_cannot_have_two_uses(self):
        for second in ("costume_file", "'./x.unity'", "'assets/data/temp/x.unity'"):
            text = f"costume_file = 'x.unity'\nthumbnail_file = {second}"
            self.assertEqual("costume_file and thumbnail_file name the same file, “x.unity”.",
                             self.refused(addon_zip.TWICE, ("a.txt", text), ("x.unity", b"A")))
        got = load_addon(self.zipped(("a.txt", text), ("x.unity", b"A")), self.folder, self.DEFAULTS, ("costume_file",),
                         ("costume_file", "thumbnail_file"), log=self.log.append, shared=("thumbnail_file",))
        self.assertEqual(got["thumbnail_file"], "x.unity")

    def test_a_whole_number_in_any_spelling(self):
        for value, expected in ((5, 5), (5.0, 5), ("5", 5), (" -7 ", -7), (5.5, None), ("5.0", None), ("x", None), (None, None),
                                ([5], None), (float("inf"), None), (float("nan"), None), (True, 1)):
            self.assertEqual(addon_zip.whole(value), expected, value)

    def test_the_folder_of_the_first_installers_is_understood(self):
        for name in ("assets/data/temp/a.unity", "./a.unity", "a.unity"):
            self.assertEqual(self.load(("a.txt", f"costume_file = {name!r}"), ("a.unity", b"A"))["costume_file"], "a.unity")
        self.assertEqual(self.load(("a.txt", "costume_file = 'sub/a.unity'"), ("sub/a.unity", b"A"))["costume_file"],
                         "sub/a.unity")

    def test_a_text_cannot_name_a_file_outside_the_zip(self):
        secret = self.root / "userdata.db"
        secret.write_bytes(b"accounts")
        for name in ("../userdata.db", str(secret), "x/../../userdata.db", "..\\userdata.db", "assets/data/temp/../userdata.db",
                     "C:/userdata.db", "..", ".", "a\0b", 5, 0, [], ["a.unity"]):
            with self.subTest(name=name):
                self.refused(addon_zip.NO_FILE, ("a.txt", f"costume_file = {name!r}"), ("a.unity", b"A"), ("x/b", b""))
        self.assertEqual(secret.read_bytes(), b"accounts")

    def test_zip_names_stay_inside_and_links_become_files(self):
        link = zipfile.ZipInfo("link.unity")
        link.external_attr = 0o120777 << 16
        outside = self.root / "outside"
        self.load(("a.txt", "costume_file = 'link.unity'"), (link, str(outside)), ("../up.txt", b"x"), ("/abs.bin", b"x"))
        unpacked = Path(self.folder) / "link.unity"
        self.assertFalse(unpacked.is_symlink())
        self.assertEqual(unpacked.read_text(), str(outside))
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["cache", "mod.zip"])

    def test_a_zip_that_does_not_fit_or_open(self):
        mod = (("a.txt", "costume_file = 'a.unity'"), ("a.unity", bytes(3 << 20)))
        with patch.object(addon_zip.shutil, "disk_usage", return_value=SimpleNamespace(free=66 << 20)):
            self.assertIn("67 MB, but only 66 MB", self.refused(addon_zip.NO_SPACE, *mod))
        self.assertFalse((Path(self.folder) / "a.unity").exists())
        path = self.zipped(*mod)
        for broken in (path.read_bytes()[:-30], b"no zip", b"", path.read_bytes().replace(b"\x78\x9c", b"\0\0", 1)[:200]):
            path.write_bytes(broken)
            with self.assertRaises(AddonError) as raised:
                load_addon(path, self.folder, self.DEFAULTS, ("costume_file",), ())
            self.assertEqual(raised.exception.text, addon_zip.DAMAGED)

    def test_names_that_cannot_be_unpacked(self):
        text = ("a.txt", "costume_file = 'a.unity'")
        for members in ((("a.unity", b"A"), text, ("a.unity/b", b"B")), (text, ("a.unity", b"A"), ("x" * 300, b"B"))):
            self.assertRegex(self.refused(addon_zip.UNPACK, *members), "^This ZIP cannot be unpacked: [A-Z]")
        for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):  # damaged in the middle: each method has its own error
            path = self.root / "mod.zip"
            with zipfile.ZipFile(path, "w", method) as archive:
                archive.writestr("a.txt", text[1] + "#" * 5000)
            data = bytearray(path.read_bytes())
            data[40:60] = b"\xff" * 20
            path.write_bytes(data)
            with self.assertRaises(AddonError) as raised:
                load_addon(path, self.folder, self.DEFAULTS, ("costume_file",), ())
            self.assertEqual(raised.exception.text, addon_zip.DAMAGED)

    def test_a_used_name_is_refused_before_anything_is_written(self):
        catalogs = [str(self.root / name) for name in ("one.db", "two.db")]
        for name, pack in zip(catalogs, ("abc123", "jacket")):
            with sqlite3.connect(name) as db:
                db.execute("CREATE TABLE m_asset_pack(pack_name TEXT PRIMARY KEY, auto_delete)")
                db.execute("INSERT INTO m_asset_pack VALUES(?, 0)", (pack,))
        addon_zip.check_new_packs(["song", "songsabi"], catalogs)
        for names, text in ((["song", "abc123"], addon_zip.TAKEN), (["jacket"], addon_zip.TAKEN),
                            (["song", "song"], addon_zip.SAME_NAME)):
            with self.assertRaises(AddonError) as raised:
                addon_zip.check_new_packs(names, catalogs)
            self.assertEqual(raised.exception.text, text)

    def test_a_sound_file_without_a_name_ends_the_search(self):
        path = self.root / "a.acb"
        path.write_bytes(bytes(1438) + "곡".encode() + b"\0rest")
        self.assertEqual(addon_zip.acb_sheet_name(path), "곡")
        for data in (b"", bytes(1438), bytes(1438) + b"no end", bytes(1438) + b"\xff\0", bytes(1438) + b"x" * 5000):
            path.write_bytes(data)
            with self.assertRaises(AddonError) as raised:  # the search used to go on for ever
                addon_zip.acb_sheet_name(path)
            self.assertEqual(raised.exception.text, addon_zip.NO_SOUND)


if __name__ == "__main__":
    unittest.main()
