"""One modding file, both games: made-up bundles, and real pairs where they are at hand.

ELICHIKA_COSTUME_PAIRS names a folder with real files <name>_a.unity and <name>_i.unity.
"""
from contextlib import closing
import errno
import hashlib
import io
import os
from pathlib import Path
import random
import sqlite3
import string
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from unittest.mock import patch
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import addon_zip  # noqa: E402
import sifac_ios_pack as packs  # noqa: E402
import unity_bundle_fixture as made  # noqa: E402
import unity_platforms as platforms  # noqa: E402
from test_sifac_ios_pack import unityfs  # noqa: E402

BLOCKED = {name: None for name in ("UnityPy", "PIL", "PIL.Image", "texture2ddecoder", "webtools", "lz4", "lz4.block")}
PVRTC = random.Random(7).randbytes(32 * 32 // 2 + 16 * 16 // 2 + 4 * 32)
ASTC = random.Random(8).randbytes(16)
GREY_ETC = bytes([0x88, 0x88, 0x88, 0, 0, 0, 0, 0])
GREY_PVRTC = struct.pack("<II", 0, 0x8000 | 17 << 10 | 17 << 5 | 16 | (0x8000 | 17 << 10 | 17 << 5 | 17) << 16)


def costume(platform=packs.ANDROID, *, shadow=(34, b"\x11" * 32), rim=ASTC, bone=1, name="skin", kind=1, **options):
    form, data = shadow
    objects = {1: (1, dict(m_Name="Body")), 2: (4, dict(m_LocalPosition=dict(x=bone))), 3: (114, dict(m_Name="Swing", stiffness=7)),
               4: (28, made.texture("body_rim", 56, rim, 4)), 5: (28, made.texture("dropshadow", form, data, stream=0)),
               6: (43, dict(m_Name="Hair", m_IndexBuffer=bytes(range(250)) * 40)), 7: (142, dict(m_Name=name))}
    objects |= options.pop("more", {})
    return made.bundle(objects, platform, kind, stream=data + bytes(3000), **options)


def plain_astc(red, green, blue):
    """An 8x8 ASTC map of one colour, which needs no decoder."""
    return (b"\xfc\xfd" + b"\xff" * 6 + struct.pack("<4H", *(257 * value for value in (red, green, blue, 255)))) * 4


def opened(data):
    return list(packs.Bundle(packs.Source(io.BytesIO(bytes(data)))).files())


def bodies(data):
    return {(file.index, path): file.body(path) for file in opened(data) for path in file.objects}


def texture(data, path):
    return platforms.Texture(opened(data)[0], path)


def mod(files, config="modinstall.txt", **fields):
    """A Mod ZIP. A text or bytes in `files` under the name of the config replaces the fields."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(zipfile.ZipInfo(name, (2024, 5, 6, 7, 8, 10)), data)
        if fields:
            archive.writestr(zipfile.ZipInfo(config, (2024, 5, 6, 7, 8, 12)), "".join(f"{k} = {v!r}\n" for k, v in fields.items()))
    return out.getvalue()


def read(data, config="modinstall.txt"):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None
        values = addon_zip.parse_settings(archive.read(config), config)
        return values, {name: archive.read(name) for name in archive.namelist()}


def roles(data, **options):
    """field -> platform of the file it names."""
    values, files = read(data, **options)
    return {key: platforms.platform_of(files[value]) for key, value in values.items() if key.split("_ios")[0] in platforms.ROLES and value}


def kinds(notes):
    return [note["kind"] for note in notes]


class PlatformTests(unittest.TestCase):
    def test_the_header_decides(self):
        for kind in (0, 1, 2):
            for number, name in ((13, "android"), (9, "ios"), (-2, None), (19, None)):
                data = costume(number, kind=kind)
                self.assertEqual(platforms.platform_of(data), name)
                self.assertEqual(platforms.platform_of(bytes(packs.crypt(data))), name)

    def test_other_files_have_none(self):
        data = costume()
        for wrong in (b"", b"hello", b"\x89PNG\r\n\x1a\n" + bytes(90), data[:200], data[:-1], b"UnityRaw\0" + data[9:]):
            self.assertIsNone(platforms.platform_of(wrong))

    def test_a_path_will_do(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "x.unity")
            path.write_bytes(costume(packs.IOS))
            self.assertEqual(platforms.platform_of(path), "ios")


class FitTests(unittest.TestCase):
    def test_only_the_number_changes(self):
        for kind in (0, 1, 2, 3):
            source = costume(kind=kind)
            result, notes = platforms.fit(source, "ios")
            self.assertEqual((notes, platforms.platform_of(result)), ([], "ios"))
            self.assertEqual(packs.plain(result), packs.plain(costume(packs.IOS, kind=kind)))
            self.assertEqual(packs.plain(platforms.fit(result, "android")[0]), packs.plain(source))
            self.assertEqual(platforms.fit(source, "ios")[0], result)

    def test_a_file_that_fits_is_the_same_object(self):
        for number, name in ((13, "android"), (9, "ios")):
            source = costume(number)
            self.assertIs(platforms.fit(source, name)[0], source)

    def test_any_old_number_is_replaced(self):
        for number in (-2, 5, 19):
            for name, wanted in platforms.NUMBERS.items():
                self.assertEqual(packs.plain(platforms.fit(costume(number), name)[0]), packs.plain(costume(wanted)))
        two = {"CAB-a": made.serialized({1: (1, dict(m_Name="a"))}, 13), "CAB-b": made.serialized({1: (1, dict(m_Name="b"))}, 9)}
        for name, wanted in platforms.NUMBERS.items():
            result, _ = platforms.fit(unityfs(two), name)
            self.assertEqual([file.platform for file in opened(result)], [wanted, wanted])

    def test_stored_packs_stay_stored(self):
        stored = bytes(packs.crypt(costume()))
        result, _ = platforms.fit(stored, "ios")
        self.assertEqual(bytes(packs.crypt(result)), platforms.fit(costume(), "ios")[0])

    def test_the_drop_shadow_of_an_ios_costume_is_stored_with_all_mips(self):
        for kind in (0, 1, 2):
            for form in (32, 33):
                source = costume(packs.IOS, shadow=(form, PVRTC), kind=kind, more={
                    5: (28, made.texture("dropshadow", form, PVRTC, 32, mips=6, stream=0)), 8: (28, made.texture("other", 4, b"\1\2\3\4", 1))})
                result, notes = platforms.fit(source, "android")
                self.assertEqual([(n["kind"], n["name"], n["format"]) for n in notes], [("stored", "dropshadow", "PVRTC")])
                before, after = bodies(source), bodies(result)
                self.assertEqual([path for path in before if before[path] != after[path]], [(0, 5)])
                shadow = texture(result, 5)
                self.assertEqual(shadow.facts(), (4, 32, 32, 6, 1))
                self.assertEqual(shadow.fields["m_StreamData"][2]["size"][2], 0)
                sizes, at, wanted = (32, 16, 8, 4, 2, 1), 0, b""
                for size in sizes:
                    whole = max(8, size)
                    wanted += platforms.pvrtc(PVRTC[at:at + whole * whole // 2], size, size, form == 32)
                    at += whole * whole // 2
                self.assertEqual(shadow.data(), wanted)
                self.assertIs(platforms.fit(result, "android")[0], result)
                self.assertEqual(texture(result, 8).data(), b"\1\2\3\4")

    def test_one_entry_of_the_table_decides_about_etc_on_ios(self):
        data = random.Random(4).randbytes(24) + bytes(8)
        source = costume(shadow=(34, data))
        self.assertEqual(texture(platforms.fit(source, "ios")[0], 5).data(), data)
        with patch.dict(platforms.READS, ios=platforms.READS["ios"] - {34}):
            result, notes = platforms.fit(source, "ios")
        self.assertEqual((texture(result, 5).data(), notes[0]["format"]), (platforms.etc1(data, 8, 8), "ETC"))

    def test_every_picture_of_a_cube_or_an_array(self):
        faces = [random.Random(i).randbytes(32) for i in range(6)]
        for kind, count in ((89, 6), (187, 3)):
            values = made.texture("sky", 32, b"".join(faces[:count]), images=count)
            values |= dict(m_Format=32, m_Depth=count, m_DataSize=32 * count, m_SourceTextures=[])
            result, _ = platforms.fit(made.bundle({1: (kind, values), 2: (1, dict(m_Name="a"))}, packs.IOS), "android")
            found = texture(result, 1)
            self.assertEqual((found.format, found.images), (4, count))
            self.assertEqual(found.data(), b"".join(platforms.pvrtc(face, 8, 8, True) for face in faces[:count]))
            self.assertEqual(found.fields["m_CompleteImageSize" if kind == 89 else "m_DataSize"][2], 256 * (1 if kind == 89 else count))

    def test_a_format_neither_game_reads(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is missing")
        for form, number, size in ((10, 1, 8), (12, 3, 16), (25, 7, 16), (26, 4, 8), (27, 5, 16)):
            data = random.Random(form).randbytes(4 * size)
            source = costume(shadow=(form, data))
            for target in ("android", "ios"):
                result, notes = platforms.fit(source, target)
                self.assertEqual((kinds(notes), notes[0]["B"]), (["stored"], target))
                found = texture(result, 5)
                pixels = found.data()
                self.assertEqual((found.format, len(pixels)), (4, 256))
                if number in (3, 7):
                    self.assertEqual(pixels, Image.frombytes("RGBA", (8, 8), data, "bcn", number).tobytes())
                else:
                    self.assertEqual(set(pixels[3::4]), {255})

    def test_a_format_nothing_here_can_decode_is_refused(self):
        with patch.dict(sys.modules, BLOCKED):
            for target in ("android", "ios"):
                for call in (platforms.fit, platforms.check):
                    with self.assertRaises(platforms.CannotFit) as caught:
                        call(costume(shadow=(12, bytes(64))), target)
                    self.assertEqual((caught.exception.reason, caught.exception.note["format"]), ("format_both", "DXT5"))
            with self.assertRaises(platforms.CannotFit) as caught:
                platforms.fit(costume(packs.IOS, shadow=(30, bytes(32))), "android")
            self.assertEqual(caught.exception.reason, "format")

    def test_a_check_packs_and_decodes_nothing(self):
        source = costume(packs.IOS, shadow=(32, bytes(32)))
        wanted = platforms.fit(source, "android")[1]
        with patch.object(packs, "rebuild", side_effect=AssertionError), patch.object(platforms, "pvrtc", side_effect=AssertionError):
            self.assertEqual(platforms.check(source, "android"), wanted)
            self.assertEqual(platforms.working(source), [{"kind": "working"}])

    def broken_maps(self):
        """iOS costumes whose drop shadow is fine for iOS but cannot be decoded: (what is wrong, file)."""
        outside = made.texture("dropshadow", 32, bytes(32), stream=0)
        outside["m_StreamData"]["path"] = "archive:/CAB-z/other.resS"
        for name, values in (("no power of two", made.texture("dropshadow", 33, bytes(5000), 100)), ("no pixels", made.texture("dropshadow", 33, b"")),
                             ("levels missing", made.texture("dropshadow", 33, bytes(8192), 128, mips=8)), ("stream missing", outside),
                             ("a byte missing", made.texture("dropshadow", 32, bytes(31))), ("many levels", made.texture("dropshadow", 32, bytes(32), mips=2_000_000_000)),
                             ("many pictures", made.texture("dropshadow", 32, bytes(32), images=1_000_000_000)), ("huge", made.texture("dropshadow", 32, bytes(32), 1 << 30))):
            yield name, costume(packs.IOS, more={5: (28, values)})

    def test_a_check_knows_what_fit_will_say(self):
        for name, source in self.broken_maps():
            with self.subTest(name):
                self.assertIs(platforms.fit(source, "ios")[0], source)
                for call in (platforms.fit, platforms.check):
                    with self.assertRaises(platforms.CannotFit) as caught:
                        call(source, "android")
                    self.assertEqual(caught.exception.note, dict(kind="format", name="dropshadow", format="PVRTC", A="ios", B="android"))
                self.assertEqual(kinds(platforms.working(source)), ["format"])
                result, notes = platforms.both(source)
                self.assertIs(result["ios"], source)
                self.assertEqual((list(result), kinds(notes), platforms.games(notes)), (["ios"], ["format"], ("ios",)))
        for form, size in ((10, 8), (12, 16), (25, 16), (26, 8), (27, 16)):
            source = costume(shadow=(form, bytes(4 * size - 1)))
            for target in ("android", "ios"):
                for call in (platforms.fit, platforms.check):
                    with self.assertRaises(platforms.CannotFit) as caught:
                        call(source, target)
                    self.assertEqual(caught.exception.reason, "format_both")

    def test_every_map_that_cannot_be_read_is_named(self):
        more = {number: (28, made.texture(name, 12, bytes(15), 4)) for number, name in ((8, "one"), (9, "two"), (10, "three"))}
        with self.assertRaises(platforms.CannotFit) as caught:
            platforms.check(costume(more=more | {11: (28, made.texture("four", 25, bytes(15), 4))}), "ios")
        self.assertIn('DXT5, BC7 textures: "one", "two", "three", "four"', str(caught.exception))
        self.assertIn("「one」「two」", platforms.sentence([caught.exception.note], "ja"))

    def test_a_decoder_that_does_not_run(self):
        source = costume(packs.IOS, shadow=(31, bytes(32)))
        with patch.object(platforms, "_child_possible", lambda: True), patch.object(platforms, "_child", lambda *a: None):
            result, notes = platforms.complete_zip(mod({"a.unity": source}, costume_file="a.unity"))
        self.assertEqual((kinds(notes), notes[0]["name"], platforms.games(notes)), (["unread"], "dropshadow", ("ios",)))

    def test_small_files_that_announce_a_lot(self):
        many = made.serialized({1: (1, dict(m_Name="a"))})
        for files in ({"CAB-a": many, "CAB-a.resS": bytes(1000)},):
            with patch.object(platforms, "MAX_MODEL", len(many) + 900):
                self.assertIsNone(platforms.platform_of(unityfs(files, 1)))
                with self.assertRaises(platforms.CannotFit):
                    platforms.fit(unityfs(files, 1), "ios")
        with patch.object(packs.Bundle, "files", side_effect=MemoryError), self.assertRaises(platforms.CannotFit) as caught:
            platforms.fit(costume(), "ios")
        self.assertEqual(caught.exception.reason, "unusable")

    def test_blocks_behind_a_stored_one_stay_packed(self):
        packed, seen = packs._pack_block, []

        def pack(data, flags, props, fast=False):
            seen.append(data)
            return packed(data, 0 if len(seen) == 1 else flags, props, fast)
        with patch.object(packs, "_pack_block", pack):
            source = made.bundle({5: (28, made.texture("dropshadow", 32, bytes(32), stream=0))}, packs.IOS, 2, bytes(3 * packs.CHUNK))
        self.assertEqual([block[2] for block in packs.Bundle(packs.Source(io.BytesIO(source))).blocks][:2], [0, 2])
        result, _ = platforms.fit(source, "android")
        self.assertEqual({block[2] for block in packs.Bundle(packs.Source(io.BytesIO(result))).blocks}, {2})
        self.assertLess(len(result), len(source))

    def test_the_same_pack_twice_at_the_same_time(self):
        with tempfile.TemporaryDirectory() as folder:
            folder, results, real, barrier = Path(folder), [], packs.write_file, threading.Barrier(4, timeout=20)
            (folder / "pack").write_bytes(packs.crypt(costume()))

            def write(*arguments):
                found = real(*arguments)
                barrier.wait()  # everybody has written before anybody renames
                return found

            def run():
                try:
                    results.append(platforms.convert_stored(folder / "pack", folder / "new", "ios"))
                except Exception as error:
                    results.append(error)
            with patch.object(packs, "write_file", write):
                threads = [threading.Thread(target=run) for _ in range(4)]
                [thread.start() for thread in threads], [thread.join() for thread in threads]
            self.assertEqual([result for result in results if isinstance(result, Exception)], [])
            self.assertEqual(len({result[0] for result in results}), 1)
            self.assertEqual(sorted(path.name for path in folder.iterdir()), ["new", "pack"])

    def test_type_trees_without_the_mark_of_an_array(self):
        """Some tools leave it out. An array is the field that holds a size and data."""
        marked, pack = costume(), struct.pack
        with patch.object(struct, "pack", lambda form, *values: pack(form, *(
                (*values[:2], 0, *values[3:]) if form == "<HBBIIiiI" else values))):
            plain = costume()
        self.assertNotEqual(packs.plain(plain), packs.plain(marked))
        self.assertEqual(platforms.check(plain, "android"), [])
        self.assertEqual(texture(plain, 4).name, "body_rim")
        self.assertTrue(platforms.same_costume(plain, platforms.fit(plain, "ios")[0]))

    def test_files_no_game_can_load(self):
        source = costume()
        table = len(packs.Bundle(packs.Source(io.BytesIO(source))).table)
        flipped = bytearray(source)
        flipped[-table // 2] ^= 0xFF
        newer = bytearray(costume(kind=0))
        place = packs.Bundle(packs.Source(io.BytesIO(newer))).start + 11
        self.assertEqual(newer[place], 17)
        newer[place] = 21
        for wrong in (b"", b"hello", source[:len(source) // 2], source[:-1], bytes(flipped), bytes(newer)):
            for call in (platforms.fit, platforms.check):
                with self.assertRaises(platforms.CannotFit) as caught:
                    call(wrong, "ios")
                self.assertEqual(caught.exception.reason, "unusable")
        self.assertIn("damaged or not a Unity file", str(caught.exception))
        self.assertIn("(2020.3.1f1)", str(platforms.CannotFit("unusable", version="2020.3.1f1")))
        newer = b"UnityFS\0" + struct.pack(">I", 7) + b"5.x.x\x002020.3.1f1\0" + bytes(200)
        with self.assertRaises(platforms.CannotFit) as caught:
            platforms.fit(newer, "ios")
        self.assertEqual(caught.exception.note, dict(kind="unusable", version="2020.3.1f1"))

    def test_a_result_that_is_not_the_expected_one_is_never_returned(self):
        real = packs.rebuild

        def broken(bundle, edits, grown, fast=False):
            at = bundle.nodes[0][0] + opened(source)[0].data
            return real(bundle, edits + [(at, 1, b"\xEE")], grown, fast)
        source = costume()
        with patch.object(packs, "rebuild", broken), self.assertRaises(ValueError):
            platforms.fit(source, "ios")

    def test_a_stored_pack_is_converted_into_a_new_file(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for number, target in ((13, "ios"), (9, "android")):
                source = costume(number, shadow=(32 if number == 9 else 34, bytes(32)))
                (folder / "pack").write_bytes(packs.crypt(source))
                found, size, notes = platforms.convert_stored(folder / "pack", folder / target, target)
                result = (folder / target).read_bytes()
                self.assertEqual((found, size), (hashlib.sha256(result).hexdigest(), len(result)))
                self.assertEqual(bytes(packs.crypt(result)), platforms.fit(source, target)[0])
                self.assertEqual(kinds(notes), ["stored"] if number == 9 else [])
            (folder / "pack").write_bytes(packs.crypt(source)[:-1])
            with self.assertRaises(platforms.CannotFit):
                platforms.convert_stored(folder / "pack", folder / "new", "android")
            self.assertEqual(sorted(path.name for path in folder.iterdir()), ["android", "ios", "pack"])

    def test_without_type_trees_only_a_plain_file_can_be_converted(self):
        objects = {1: (28, made.texture("a", 4, bytes(4), 1))}
        source = made.bundle(objects, trees=False)
        self.assertIs(platforms.fit(source, "android")[0], source)
        with self.assertRaises(platforms.CannotFit) as caught:
            platforms.fit(source, "ios")
        self.assertEqual(caught.exception.reason, "unread")
        plain = {1: (1, dict(m_Name="a"))}
        self.assertEqual(packs.plain(platforms.fit(made.bundle(plain, trees=False), "ios")[0]), packs.plain(made.bundle(plain, packs.IOS, trees=False)))

    def test_both_versions_of_a_file(self):
        for number, own in ((13, "android"), (9, "ios"), (-2, None)):
            source = costume(number)
            result, notes = platforms.both(source)
            self.assertEqual({name: platforms.platform_of(data) for name, data in result.items()}, dict(android="android", ios="ios"))
            if own:
                self.assertIs(result[own], source)
            self.assertEqual(kinds(notes), ["finished", "made"] if own else ["finished"])


class ShaderTests(unittest.TestCase):
    def face(self, platform=packs.ANDROID, name="Standard", programs=None, blob=b"blob"):
        programs = programs or ([9, 18] if platform == packs.ANDROID else [14])
        return made.bundle({1: (1, dict(m_Name="Face")), 2: (48, made.shader(name, programs, blob))}, platform)

    def test_the_original_gives_the_shader(self):
        android, ios = self.face(), self.face(packs.IOS, blob=b"another and longer blob")
        for source, target, native in ((android, "ios", ios), (ios, "android", android)):
            with self.assertRaises(platforms.CannotFit) as caught:
                platforms.fit(source, target)
            self.assertIn(caught.exception.reason, ("shader", "unread"))
            result, _ = platforms.fit(source, target, native=native)
            self.assertEqual(bodies(result), bodies(native))
            wrong = self.face(platforms.NUMBERS[target], "Another")
            with self.assertRaises(platforms.CannotFit):
                platforms.fit(source, target, native=wrong)

    def test_a_shader_with_programs_for_the_game_stays(self):
        source = self.face(programs=[9, 14])
        self.assertEqual(bodies(platforms.fit(source, "ios")[0]), bodies(source))

    def test_a_shader_of_the_android_game_is_translated_when_that_works(self):
        class Shaders:
            @staticmethod
            def convert(tree):
                return dict(tree, platforms=[14], compressedBlob=b"metal")
        try:
            import UnityPy  # noqa: F401
        except ModuleNotFoundError:
            self.skipTest("UnityPy is needed to write shaders")
        # The made-up type tree has no type names for UnityPy, so its own reader stands in here.
        wanted = made.body(made.LAYOUTS[48], made.shader("Standard", [14], b"metal"))
        with patch.dict(sys.modules, sifac_metal_shaders=Shaders), patch.object(packs.Serialized, "tree", lambda *a: {}), \
                patch.object(packs.Serialized, "write", lambda self, path, tree: wanted if tree["platforms"] == [14] else None):
            self.assertEqual(bodies(platforms.fit(self.face(), "ios")[0])[0, 2], wanted)

    def test_the_committed_shader_bundle(self):
        """A real bundle of either game."""
        android, ios = ((ROOT / f"member_main_TRANSPARENT_{name}.unity").read_bytes() for name in ("Android", "iOS"))
        self.assertEqual((platforms.platform_of(android), platforms.platform_of(ios)), ("android", "ios"))
        with self.assertRaises(platforms.CannotFit) as caught:
            platforms.fit(ios, "android")
        self.assertEqual(caught.exception.reason, "shader")
        for source, target, native in ((android, "ios", ios), (ios, "android", android)):
            result, _ = platforms.fit(source, target, native=native)
            file, wanted = opened(result)[0], opened(native)[0]
            for path in file.of(packs.SHADER):
                self.assertEqual(file.body(path), wanted.body(path))


class DecoderTests(unittest.TestCase):
    # texture2ddecoder gave these pictures; the values are SHA-256 of their pixels.
    PVRTC = {(8, 8): "3a31f5b8753902013e4421c8", (16, 8): "5c981bb970ba29b29040f9e4", (8, 32): "44780cac8820a946f72c2157", (32, 32): "acb5c52e42c5b8b00e7199d2"}

    @staticmethod
    def sample(width, height):
        return random.Random(width * 1000 + height).randbytes(width * height // 2)

    @staticmethod
    def plain(data):
        """Without the "differential" bit, whose colours can overflow in random data. Only ETC2 defines that."""
        return bytes(value & 0xFC if at % 8 == 3 else value for at, value in enumerate(data))

    def test_known_pictures(self):
        for (width, height), wanted in self.PVRTC.items():
            pixels = platforms.pvrtc(self.sample(width, height), width, height, False)
            self.assertEqual(hashlib.sha256(pixels).hexdigest()[:24], wanted, (width, height))
            solid = platforms.pvrtc(self.sample(width, height), width, height, True)
            self.assertEqual((set(solid[3::4]), solid[::4], solid[1::4]), ({255}, pixels[::4], pixels[1::4]))
        self.assertEqual(hashlib.sha256(platforms.etc1(self.plain(self.sample(16, 8)), 16, 8)).hexdigest()[:24], "5495c4250079d9cf8bbc31be")

    def test_small_levels_are_cut_from_their_blocks(self):
        data = self.sample(8, 8)
        whole = platforms.pvrtc(data, 8, 8, False)
        self.assertEqual(platforms.pvrtc(data, 2, 1, False), whole[:8])
        self.assertEqual(platforms.pvrtc(data, 4, 4, False), b"".join(whole[32 * y:32 * y + 16] for y in range(4)))

    def test_the_same_as_the_library(self):
        try:
            import texture2ddecoder as library
        except ModuleNotFoundError:
            self.skipTest("texture2ddecoder is missing")

        def rgba(data):
            data = bytearray(data)
            data[0::4], data[2::4] = data[2::4], data[0::4]
            return bytes(data)
        for width, height in ((8, 8), (64, 64), (64, 8), (8, 128)):
            data = self.sample(width, height)
            self.assertEqual(platforms.pvrtc(data, width, height, False), rgba(library.decode_pvrtc(data, width, height, False)))
            data = self.plain(data)
            self.assertEqual(platforms.etc1(data, width, height), rgba(library.decode_etc1(data, width, height)))


    def test_dxt5_always_has_four_colours(self):
        random_block = random.Random(1).randbytes(8)
        for first, second, codes, wanted in ((9, 5, 0x1B1B, (9, 5, 0x1B1B)), (5, 9, 0x1B1B, (9, 5, 0x1B1B ^ 0x55555555)), (7, 7, 0xFFFF, (7, 7, 0))):
            block = platforms._four_colours(random_block + struct.pack("<HHI", first, second, codes))
            self.assertEqual((block[:8], struct.unpack_from("<HHI", block, 8)), (random_block, wanted))

    def test_the_library_and_pillow_agree(self):
        try:
            import texture2ddecoder  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError:
            self.skipTest("texture2ddecoder or Pillow is missing")
        for form, size in ((12, 16), (10, 8), (26, 8), (27, 16)):
            data = random.Random(form).randbytes(64 * size)
            one, two = platforms._child(form, data, 32, 32), platforms._decode(form, data, 32, 32)
            self.assertLessEqual(max(abs(a - b) for a, b in zip(one, two)), 1, form)
        self.assertEqual(set(platforms._decode(30, random.Random(2).randbytes(64), 16, 16)[3::4]), {255})


class CompareTests(unittest.TestCase):
    def test_the_two_versions_of_one_costume(self):
        android, ios = costume(shadow=(34, GREY_ETC * 4)), costume(packs.IOS, shadow=(32, GREY_PVRTC * 4), name="another bundle name")
        self.assertEqual(platforms.compare(android, ios), [])
        self.assertTrue(platforms.same_costume(android, bytes(packs.crypt(ios))))
        black = costume(packs.IOS, shadow=(32, bytes.fromhex("0000000001800080") * 4))
        self.assertEqual(platforms.compare(android, black), [dict(name="dropshadow", group="texture", sure=True)])

    def test_a_colour_of_the_same_costume_is_another_costume(self):
        red, blue = (costume(number, more={9: (28, made.texture("body", 4, colour * 16, 4))})
                     for number, colour in ((13, b"\xff\0\0\xff"), (9, b"\0\0\xff\xff")))
        self.assertFalse(platforms.same_costume(red, blue))
        self.assertEqual([entry["name"] for entry in platforms.compare(red, blue)], ["body"])
        compressed = costume(more={9: (28, made.texture("body", 4, b"\xff\0\0\xff" * 16, 4))}, rim=bytes(16))
        self.assertEqual([entry["name"] for entry in platforms.compare(red, compressed)], ["body_rim"])

    def test_edits_have_a_name(self):
        plain = costume()
        self.assertEqual(platforms.compare(plain, costume(bone=9)), [dict(name=None, group="bones", sure=True)])
        found = platforms.compare(plain, costume(more={3: (114, dict(m_Name="Swing", stiffness=8)), 9: (43, dict(m_Name="New"))}))
        self.assertEqual([entry["group"] for entry in found], ["mesh", "settings"])

    def test_the_place_in_the_resource_stream_does_not_count(self):
        def mesh(offset, data):
            return made.bundle({1: (43, dict(m_Name="a", m_StreamData=dict(offset=offset, size=9, path="archive:/CAB-a/CAB-a.resS")))}, stream=data)
        self.assertEqual(platforms.compare(mesh(0, b"123456789" + bytes(9)), mesh(5, b"abcde123456789")), [])
        self.assertEqual([x["group"] for x in platforms.compare(mesh(0, b"123456789"), mesh(5, b"abcde123456780"))], ["mesh"])

    def test_without_a_decoder_nothing_is_claimed(self):
        crunched = costume(more={4: (28, made.texture("body_rim", 65, b"crunched", 4))})
        with patch.dict(sys.modules, BLOCKED):
            found = platforms.compare(crunched, costume(packs.IOS))
            same = platforms.same_costume(crunched, costume(packs.IOS))
        self.assertEqual((found, same), ([dict(name="body_rim", group="texture", sure=False, usual=True)], True))

    def test_without_a_decoder_a_map_stored_again_can_be_an_edit(self):
        painted = costume(rim=ASTC, more={9: (28, made.texture("x_body", 4, b"\xff\0\0\xff" * 16, 4))})
        ios = costume(packs.IOS, more={9: (28, made.texture("x_body", 56, ASTC, 4))})
        source = mod({"a.unity": painted, "i.unity": ios}, costume_file="a.unity", costume_file_ios="i.unity")
        with patch.dict(sys.modules, BLOCKED), patch.object(platforms, "_have", lambda name: False):
            self.assertEqual(platforms.compare(painted, ios), [dict(name="x_body", group="texture", sure=False)])
            self.assertIsNone(platforms.same_costume(painted, ios))
            result, notes = platforms.complete_zip(source)
            self.assertIs(result, source)
            self.assertEqual(kinds(notes), ["finished", "unsure"])
            for language, word in (("en", "may show different pictures: x_body."), ("ko", "x_body"), ("ja", "x_body")):
                self.assertIn(word, platforms.sentence(notes, language))
            # Maps the games always store in different ways are only for the log.
            crunched = costume(more={4: (28, made.texture("body_rim", 65, b"crunched", 4))})
            _, notes = platforms.complete_zip(mod({"a.unity": crunched, "i.unity": costume(packs.IOS)}, costume_file="a.unity", costume_file_ios="i.unity"))
            self.assertEqual((kinds(notes), platforms.sentence(notes, "en")), (["finished", "unsure"], "Works in both the Android and the iOS game."))

    def test_two_compressions_of_one_picture(self):
        rng = random.Random(3)
        first = bytes(rng.randrange(60, 190) for _ in range(64 * 64 * 4))
        noisy = bytes(min(255, max(0, value + rng.randrange(-9, 10))) for value in first)
        painted = bytearray(first)
        for y in range(8, 16):
            painted[4 * (64 * y + 8):4 * (64 * y + 16)] = b"\xff\0\0\xff" * 8
        for data, wanted in ((first, True), (noisy, True), (bytes(painted), False)):
            self.assertEqual(platforms._alike(first, data, 64, 64), wanted)

    @staticmethod
    def maps(name, first, second, size=8, **options):
        """One texture as (format, pixels) in the Android and in the iOS file."""
        return [made.bundle({1: (28, made.texture(name, form, data, size, **options))}, number)
                for (form, data), number in ((first, packs.ANDROID), (second, packs.IOS))]

    def test_an_edit_is_never_taken_for_a_compression(self):
        grey = bytes((120, 120, 120, 255)) * 64
        dot = bytearray(grey)
        dot[4 * 9:4 * 9 + 3] = bytes((109, 109, 109))
        original = 56, plain_astc(120, 120, 120)
        for name, sure in (("ch0101_co0013_body", True), ("ch0101_co0013_head", True), ("ch0101_co0013_head_rim", False)):
            wanted = [dict(name=name, group="texture", sure=sure)]
            for other in ((56, plain_astc(108, 108, 108)), (56, plain_astc(125, 118, 114)), (4, bytes(dot))):
                for pair in ((other, original), (original, other)) if other[0] == 4 else (((4, grey), other), (other, (4, grey))):
                    self.assertEqual(platforms.compare(*self.maps(name, *pair)), wanted, (name, other))
                    self.assertIs(platforms.same_costume(*self.maps(name, *pair)), False if sure else None)
            # Stored without loss, by any decoder.
            for value in (120, 121):
                self.assertEqual(platforms.compare(*self.maps(name, (4, bytes((value, 120, 120, 255)) * 64), original)), [])
            self.assertEqual(platforms.compare(*self.maps(name, (4, bytes((255, 0, 0, 255)) * 64), original)), [dict(wanted[0], sure=True)])
        # Two ASTC maps with other bytes hold two pictures.
        self.assertTrue(platforms.compare(*self.maps("x_rim", original, (56, plain_astc(119, 120, 120))))[0]["sure"])

    def test_rim_maps_that_both_models_store_uncompressed(self):
        first, close = bytes((90, 80, 70, 255)) * 64, bytes((96, 80, 66, 255)) * 64
        self.assertEqual(platforms.compare(*self.maps("a_rim", (4, first), (4, close))), [dict(name="a_rim", group="texture", sure=False)])
        self.assertEqual(platforms.compare(*self.maps("a_rim", (4, first), (4, bytes(256)))), [dict(name="a_rim", group="texture", sure=True)])
        self.assertEqual(platforms.compare(*self.maps("a_body", (4, first), (4, close))), [dict(name="a_body", group="texture", sure=True)])

    def test_a_map_that_ios_stores_as_a_square(self):
        for wide, high in ((8, 16), (32, 8)):
            side = max(wide, high)
            etc, square = (34, GREY_ETC * (wide * high // 16)), (32, GREY_PVRTC * (side * side // 16))
            android = made.bundle({1: (28, made.texture("sky", *etc, wide, high))})
            self.assertEqual(platforms.compare(android, made.bundle({1: (28, made.texture("sky", *square, side))}, packs.IOS)), [])
            black = 32, bytes.fromhex("0000000001800080") * (side * side // 16)
            for other in (made.texture("sky", *black, side), made.texture("sky", 32, GREY_PVRTC * (side * side // 4), 2 * side), made.texture("sky", 4, bytes(4 * side * side), side)):
                self.assertTrue(platforms.compare(android, made.bundle({1: (28, other)}, packs.IOS))[0]["sure"])
            # And the Android version made from the square map, which is not PVRTC any more.
            stored, _ = platforms.fit(made.bundle({1: (28, made.texture("sky", *square, side))}, packs.IOS), "android")
            self.assertEqual(platforms.compare(android, stored), [])

    def test_settings_of_a_texture_count(self):
        first = made.texture("a_body", 4, bytes(64), 4)
        for change in (dict(m_TextureSettings=dict(m_FilterMode=0, m_Aniso=1)), dict(m_IsReadable=0), dict(m_MipCount=2)):
            self.assertEqual([entry["name"] for entry in platforms.compare(*(made.bundle({1: (28, values)}) for values in (first, first | change)))], ["a_body"])
        # That one only says what a device without the format does, and it differs between the games.
        self.assertEqual(platforms.compare(*(made.bundle({1: (28, values)}) for values in (first, first | dict(m_DownscaleFallback=1)))), [])

    def test_the_bundles_a_costume_refers_to(self):
        shader, face, own = (f"archive:/cab-{name}/cab-{name}" for name in ("5", "face", "private"))
        first = costume(externals=(shader, face))
        for others in ((shader, own), (face, shader), (shader,), ()):
            found = platforms.compare(first, costume(packs.IOS, externals=others))
            self.assertEqual(found, [dict(name=None, group="links", sure=True)])
        self.assertIn("the shader or face files", platforms.text("different", "en", names=found))
        # A tool gives the private faces of a ZIP names of their own. The faces are compared by themselves.
        mine, theirs = (made.bundle({1: (1, dict(m_Name="Face"))}, number, cab=cab) for number, cab in ((13, "CAB-private"), (9, "CAB-other")))
        ios = costume(packs.IOS, externals=(shader, "archive:/cab-other/cab-other"))
        self.assertTrue(platforms.same_costume(costume(externals=(shader, own)), ios, faces=(mine, theirs)))
        self.assertFalse(platforms.same_costume(first, ios, faces=(None, theirs)))

    @staticmethod
    def graft(number, start, *, vertices=b"hair", bones=(0, 1), last="right"):
        """A costume to which a tool added a mesh, two bones and a map under the numbers from `start` on."""
        ids = [start + 7 * i % 5 for i in range(5)]
        point = [dict(m_FileID=0, m_PathID=path) for path in ids]
        form, data = (34, GREY_ETC * 4) if number == 13 else (32, GREY_PVRTC * 4)
        return costume(number, more={
            8: (137, dict(m_GameObject=dict(m_PathID=1), m_Mesh=point[2], m_Bones=[point[i] for i in bones])),
            ids[0]: (1, dict(m_Name="left")), ids[1]: (1, dict(m_Name=last)), ids[2]: (43, dict(m_Name="New", m_IndexBuffer=vertices)),
            ids[3]: (28, made.texture("new_shadow", form, data)), ids[4]: (137, dict(m_GameObject=point[0], m_Mesh=point[2], m_Bones=point[:2]))})

    def test_new_objects_have_random_numbers(self):
        first = self.graft(13, 1000)
        self.assertEqual(platforms.compare(first, self.graft(9, 5000)), [])
        self.assertTrue(platforms.same_costume(first, self.graft(9, 5000)))
        for changed, group in ((self.graft(9, 5000, vertices=b"other"), "mesh"), (self.graft(9, 5000, bones=(1, 0)), "mesh"), (costume(9), "bones")):
            found = platforms.compare(first, changed)
            self.assertIn(group, [entry["group"] for entry in found])
            self.assertFalse(platforms.same_costume(first, changed))
        # What only refers to the changed mesh is not named.
        self.assertEqual([entry["group"] for entry in platforms.compare(first, self.graft(9, 5000, last="other"))], ["bones"])


class DeriveTests(unittest.TestCase):
    """The other model of a Mod ZIP that holds both, after an edit of one."""
    GREY, SAME = GREY_ETC * 4, GREY_PVRTC * 4

    def test_edits_arrive_and_other_maps_stay_native(self):
        before, native = costume(shadow=(34, self.GREY)), costume(packs.IOS, shadow=(32, self.SAME))
        edited = costume(shadow=(34, self.GREY), bone=5, rim=bytes(16))
        result, _ = platforms.fit(edited, "ios", before=before, native=native)
        self.assertEqual(texture(result, 5).data(), self.SAME)
        self.assertEqual(texture(result, 4).data(), bytes(16))
        self.assertEqual(bodies(result)[0, 2], bodies(edited)[0, 2])
        self.assertEqual(platforms.compare(edited, result), [])

    def test_an_older_edit_of_one_model_is_not_kept_from_the_other(self):
        # The opened model was painted before, the other one still has the old map.
        before, native = costume(shadow=(4, b"\xff\0\0\xff" * 64)), costume(packs.IOS, shadow=(32, self.SAME))
        edited = costume(shadow=(4, b"\xff\0\0\xff" * 64), bone=5)
        result, _ = platforms.fit(edited, "ios", before=before, native=native)
        self.assertEqual(texture(result, 5).data(), b"\xff\0\0\xff" * 64)

    def test_an_older_edit_that_is_small_is_not_lost_either(self):
        old = {9: (28, made.texture("x_body", 56, plain_astc(120, 120, 120), 8))}
        for painted in (bytes((106, 106, 106, 255)) * 64, bytes((130, 120, 112, 255)) * 64):
            new = {9: (28, made.texture("x_body", 4, painted, 8))}
            result, _ = platforms.fit(costume(bone=5, more=new), "ios", before=costume(more=new), native=costume(packs.IOS, more=old))
            self.assertEqual(texture(result, 9).data(), painted)
        # Settings are an edit as well.
        before, native = costume(shadow=(34, self.GREY)), costume(packs.IOS, shadow=(32, self.SAME))
        sharp = {5: (28, made.texture("dropshadow", 34, self.GREY, stream=0) | dict(m_TextureSettings=dict(m_FilterMode=0, m_Aniso=1)))}
        result, _ = platforms.fit(costume(shadow=(34, self.GREY), more=sharp), "ios", before=before, native=native)
        self.assertEqual(texture(result, 5).data(), self.GREY)

    def test_a_map_nobody_can_compare_is_the_opened_one(self):
        before = costume(more={4: (28, made.texture("body_rim", 65, b"crunched", 4))})
        with patch.dict(sys.modules, BLOCKED):
            result, _ = platforms.fit(before, "ios", before=before, native=costume(packs.IOS))
        self.assertEqual(texture(result, 4).data(), b"crunched")


class SettingsTests(unittest.TestCase):
    """addon_zip reads the texts and has tests of its own. Here one is changed."""

    def test_a_value_changes_in_its_place(self):
        text = "\ufeff이름 = '가'; costume_file = 'old'  # 설명\r\nlast = 1"
        changed = platforms._set(text, "costume_file", "new")
        self.assertEqual(changed, "\ufeff이름 = '가'; costume_file = 'new'  # 설명\r\nlast = 1")
        self.assertEqual(platforms._set(changed, "more", ""), changed + "\r\nmore = ''\r\n")
        self.assertEqual(platforms._set("a = 'x'\na += 'y'\n", "a", "z"), "a = 'x'\na += 'y'\na = 'z'\n")
        self.assertEqual(platforms._set("a = ('x'\n 'y')\nb = 1\n", "a", "z"), "a = ('z')\nb = 1\n")


class ZipTests(unittest.TestCase):
    ANDROID, IOS = costume(), costume(packs.IOS)

    def complete(self, data, **options):
        """Checks what holds for every ZIP: a second run has nothing to do, the same input gives the same output."""
        result, notes = platforms.complete_zip(data, **options)
        self.assertEqual(platforms.complete_zip(data, **options)[0], result)
        again, _ = platforms.complete_zip(result)
        self.assertIs(again, result)
        return result, notes

    def test_one_version_becomes_two(self):
        for own, raw in (("android", self.ANDROID), ("ios", self.IOS)):
            source = mod({"body.unity": raw, "thumb.png": b"picture"}, costume_file="body.unity", costume_file_ios="", thumbnail_file="thumb.png")
            result, notes = self.complete(source)
            self.assertEqual(kinds(notes), ["finished", "made"])
            self.assertEqual(notes[1], {"kind": "made", "A": own, "B": platforms.other(own)})
            self.assertEqual(roles(result), dict(costume_file="android", costume_file_ios="ios"))
            values, files = read(result)
            self.assertEqual((files["body.unity"], files["thumb.png"], values["thumbnail_file"]), (raw, b"picture", "thumb.png"))
            self.assertEqual(len(files), 4)
            self.assertEqual(set(values.values()), {"body.unity", "body" + platforms.other(own) + ".unity", "thumb.png"})
            with zipfile.ZipFile(io.BytesIO(result)) as archive:
                self.assertEqual(archive.namelist()[:3], ["body.unity", "thumb.png", "modinstall.txt"])
                self.assertEqual({info.date_time[:3] for info in archive.infolist()}, {(2024, 5, 6)})

    def test_a_finished_zip_is_left_alone(self):
        source = mod({"a.unity": self.ANDROID, "i.unity": self.IOS}, costume_file="a.unity", costume_file_ios="i.unity")
        result, notes = platforms.complete_zip(source)
        self.assertIs(result, source)
        self.assertEqual(notes, [{"kind": "finished"}])

    def test_files_are_placed_by_their_header(self):
        result, notes = self.complete(mod({"a.unity": self.IOS, "i.unity": self.ANDROID}, costume_file="a.unity", costume_file_ios="i.unity"))
        values, files = read(result)
        self.assertEqual((values["costume_file"], values["costume_file_ios"], len(files)), ("i.unity", "a.unity", 3))
        self.assertEqual(kinds(notes), ["finished"])
        for files in ({"a.unity": self.ANDROID, "b.unity": self.ANDROID}, {"a.unity": self.ANDROID}):
            result, notes = self.complete(mod(files, costume_file="a.unity", costume_file_ios="b.unity" if len(files) > 1 else "a.unity"))
            self.assertEqual(roles(result), dict(costume_file="android", costume_file_ios="ios"))
            self.assertEqual(read(result)[0]["costume_file"], "a.unity")
            self.assertEqual(kinds(notes), ["finished", "made"])

    def test_two_different_files_for_one_game_are_named(self):
        result, notes = self.complete(mod({"a.unity": self.ANDROID, "b.unity": costume(bone=3)}, costume_file="a.unity", costume_file_ios="b.unity"))
        self.assertIn({"kind": "extra", "A": "android", "name": "a.unity", "other": "b.unity"}, notes)
        self.assertEqual(read(result)[0]["costume_file"], "a.unity")

    def test_no_target_becomes_both(self):
        for number in (-2, 19):
            result, notes = self.complete(mod({"n.unity": costume(number)}, costume_file="n.unity"))
            self.assertEqual(roles(result), dict(costume_file="android", costume_file_ios="ios"))
            self.assertEqual(packs.plain(read(result)[1]["n.unity"]), packs.plain(self.ANDROID))
            self.assertEqual(kinds(notes), ["finished"])

    def test_no_target_beside_the_other_game_is_the_missing_version(self):
        result, notes = self.complete(mod({"n.unity": costume(-2, bone=6), "i.unity": self.IOS}, costume_file="n.unity", costume_file_ios="i.unity"))
        values, files = read(result)
        self.assertEqual((roles(result), len(files)), (dict(costume_file="android", costume_file_ios="ios"), 3))
        self.assertEqual(bodies(files["n.unity"]), bodies(costume(bone=6)))
        self.assertEqual(kinds(notes), ["finished", "different"])

    def test_different_models_stay_until_the_user_chooses(self):
        painted = costume(more={9: (28, made.texture("body", 4, b"\xff\0\0\xff" * 16, 4))})
        plain = costume(packs.IOS, more={9: (28, made.texture("body", 4, bytes(64), 4))})
        source = mod({"a.unity": painted, "i.unity": plain}, costume_file="a.unity", costume_file_ios="i.unity")
        result, notes = platforms.complete_zip(source)
        self.assertIs(result, source)
        self.assertEqual(kinds(notes), ["finished", "different"])
        self.assertIn("different: body.", platforms.sentence(notes, "en"))
        for name, kept, new in (("android", "a.unity", "i.unity"), ("ios", "i.unity", "a.unity")):
            result, notes = self.complete(source, make_from=name)
            files = read(result)[1]
            self.assertEqual((files[kept], platforms.compare(files[kept], files[new])), (read(source)[1][kept], []))
            self.assertEqual(roles(result), dict(costume_file="android", costume_file_ios="ios"))
            self.assertEqual(kinds(notes), ["finished", "remade"])

    def test_rina_with_any_of_her_files_missing(self):
        names = {"costume_file": self.ANDROID, "rina_unmask_costume_file": costume(bone=4), "costume_file_ios": self.IOS,
                 "rina_unmask_costume_file_ios": costume(packs.IOS, bone=4)}
        for missing in names:
            files = {key.replace("_", "") + ".unity": data for key, data in names.items() if key != missing}
            fields = {key: "" if key == missing else key.replace("_", "") + ".unity" for key in names}
            result, notes = self.complete(mod(files, chara_id=209, **fields))
            self.assertEqual(roles(result), {key: "ios" if key.endswith("_ios") else "android" for key in names})
            own = "android" if missing.endswith("_ios") else "ios"
            self.assertEqual(notes, [{"kind": "finished"}, {"kind": "made", "A": own, "B": platforms.other(own)}])
            values, files = read(result)
            self.assertEqual(platforms.compare(files[values["rina_unmask_costume_file"]], files[values["rina_unmask_costume_file_ios"]]), [])

    def test_a_private_face_keeps_the_naming_rule(self):
        name = "v0123456789abcdefrole{}.unity".format
        fields = dict(costume_file=name(1), rina_unmask_costume_file="", costume_file_ios="", rina_unmask_costume_file_ios="",
                      thumbnail_file="v0123456789abcdefrole2.png", costume_facedynamic_file=name(3), costume_facedynamic_file_ios="")
        result, _ = self.complete(mod({name(1): self.ANDROID, name(3): costume(bone=8), "v0123456789abcdefrole2.png": b"png"}, **fields))
        values, files = read(result)
        self.assertEqual({key: values[key] for key in fields if key.endswith("_ios")},
                         dict(costume_file_ios=name(2), rina_unmask_costume_file_ios="", costume_facedynamic_file_ios=name(4)))
        self.assertEqual(set(values), set(fields))
        self.assertEqual(roles(result), dict(costume_file="android", costume_file_ios="ios", costume_facedynamic_file="android",
                                             costume_facedynamic_file_ios="ios"))

    def test_the_template_of_the_project(self):
        text = (ROOT / "sdk/costume/template.txt").read_text(encoding="utf-8").replace("filename.chara_id", "tshirt.101")
        for config in ("modinstall.txt", "umi.txt", "folder/any name.TXT"):
            for data in (text.encode(), b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode()):
                source = mod({"tshirt.101": self.ANDROID, "readme.txt": b"Put this into the add-on folder!\nHave fun.", config: data})
                result, notes = self.complete(source)
                values, files = read(result, config)
                self.assertEqual((values["costume_file"], values["costume_file_ios"]), ("tshirt.101", "tshirtios.101"))
                self.assertEqual(platforms.platform_of(files["tshirtios.101"]), "ios")
                self.assertTrue(files[config].startswith(data[:40]))
                self.assertEqual(files[config].count(b"\r\n"), files[config].count(b"\n") if b"\r\n" in data else 0)
                self.assertEqual(files["readme.txt"][:3], b"Put")

    def test_a_value_that_names_another_one(self):
        text = "costume_file = 'i.unity'\ncostume_file_ios = costume_file\nthumbnail_file = 't.png'\ncostume_description = costume_file\n"
        result, _ = self.complete(mod({"i.unity": self.IOS, "t.png": b"png", "modinstall.txt": text}))
        values, _ = read(result)
        self.assertEqual(values, dict(costume_file="iandroid.unity", costume_file_ios="i.unity", thumbnail_file="t.png", costume_description="i.unity"))

    def test_settings_that_cannot_be_read(self):
        with self.assertRaises(platforms.CannotFit) as caught:
            platforms.complete_zip(mod({"a.unity": self.ANDROID, "mine.txt": "import os\ncostume_file = 'a.unity'\n"}))
        self.assertEqual((caught.exception.reason, caught.exception.note["name"]), ("settings", "mine.txt"))
        self.assertIn('Line 1 of the settings file "mine.txt"', str(caught.exception))

    def test_zips_inside_a_zip(self):
        inner = mod({"a.unity": self.ANDROID}, costume_file="a.unity")
        done = mod({"a.unity": self.ANDROID, "i.unity": self.IOS}, costume_file="a.unity", costume_file_ios="i.unity")
        broken = mod({"a.unity": b"hello"}, costume_file="a.unity")
        outer = mod({"one.zip": inner, "two.zip": done, "three.zip": broken, "note.md": b"text"})
        result, notes = platforms.complete_zip(outer)
        with zipfile.ZipFile(io.BytesIO(result)) as archive:
            self.assertEqual(archive.namelist(), ["one.zip", "two.zip", "three.zip", "note.md"])
            self.assertEqual(roles(archive.read("one.zip")), dict(costume_file="android", costume_file_ios="ios"))
            self.assertEqual((archive.read("two.zip"), archive.read("three.zip")), (done, broken))
        self.assertEqual([(note["zip"], note["kind"]) for note in notes],
                         [("one.zip", "finished"), ("one.zip", "made"), ("two.zip", "finished"), ("three.zip", "unusable")])
        self.assertIn("three.zip: This file cannot be used", platforms.sentence(notes, "en"))
        other = mod({"two.zip": done})
        self.assertIs(platforms.complete_zip(other)[0], other)

    def test_other_zips_pass_through(self):
        for source in (mod({"a.txt": b"hello"}), mod({"song.acb": b"@UTF"}, music_file="song.acb"), mod({"a.unity": self.ANDROID})):
            self.assertEqual(platforms.complete_zip(source), (source, []))

    def test_a_text_in_another_encoding(self):
        text = "# 의상\ncostume_file = 'a.unity'\n"
        for codec in ("utf-16", "utf-8-sig"):
            result, _ = self.complete(mod({"a.unity": self.ANDROID, "modinstall.txt": text.encode(codec)}))
            with zipfile.ZipFile(io.BytesIO(result)) as archive:
                self.assertEqual(archive.read("modinstall.txt").decode(codec), text + "costume_file_ios = 'aios.unity'\n")

    def test_a_missing_file_is_named(self):
        for fields in (dict(costume_file="gone.unity"), dict(costume_file="a.unity", costume_file_ios="gone.unity"),
                       dict(costume_file="a.unity", costume_facedynamic_file="gone.unity"), dict(costume_file="a.unity", thumbnail_file="gone.unity"),
                       dict(costume_file="a.unity", rina_unmask_costume_file="gone.unity", chara_id=209), dict(costume_file="../gone.unity"),
                       dict(costume_file=["a.unity"]), dict(costume_file=0), dict(costume_file="C:/gone.unity")):
            with self.assertRaises(platforms.CannotFit) as caught:
                platforms.complete_zip(mod({"a.unity": self.ANDROID}, **fields))
            self.assertEqual(caught.exception.reason, "missing")
            self.assertIn(caught.exception.note["field"], fields)
        self.assertIn('"C:/gone.unity"', str(caught.exception))

    def test_lines_left_over_from_the_template_do_not_matter(self):
        for chara in ({}, dict(chara_id=101)):
            values, _ = read(self.complete(mod({"a.unity": self.ANDROID}, costume_file="a.unity", rina_unmask_costume_file="gone.unity", **chara))[0])
            self.assertEqual((values["costume_file_ios"], values["rina_unmask_costume_file"]), ("aios.unity", "gone.unity"))
        # The extension of the model names the member, and the installers do not look at this file then.
        result, notes = self.complete(mod({"a.101": self.ANDROID, "n.unity": b"damaged"}, costume_file="a.101", rina_unmask_costume_file="n.unity"))
        self.assertEqual((kinds(notes), read(result)[0]["rina_unmask_costume_file"]), (["finished", "made"], "n.unity"))

    def test_the_folder_that_early_installers_wanted(self):
        for name in ("assets/data/temp/a.unity", "./a.unity", "./assets/data/temp/a.unity"):
            result, notes = self.complete(mod({"a.unity": self.ANDROID}, costume_file=name))
            values, files = read(result)
            self.assertEqual((values["costume_file"], values["costume_file_ios"], len(files), kinds(notes)), (name, "aios.unity", 3, ["finished", "made"]))

    def test_of_two_files_with_one_name_the_last_counts(self):
        def twice(first, second, name="a.unity"):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                out = io.BytesIO()
                with zipfile.ZipFile(out, "w") as archive:
                    archive.writestr(name, first)
                    archive.writestr(name, second)
                    if name == "a.unity":
                        archive.writestr("modinstall.txt", "costume_file = 'a.unity'\n")
            return out.getvalue()
        newer = costume(bone=5)
        # The older one would even need a repair.
        for older in (self.ANDROID, costume(shadow=(33, bytes(32)))):
            result, _ = self.complete(twice(older, newer))
            with zipfile.ZipFile(io.BytesIO(result)) as archive:
                self.assertEqual(archive.namelist(), ["a.unity", "modinstall.txt", "aios.unity"])
                self.assertEqual(archive.read("a.unity"), newer)
                self.assertEqual(platforms.compare(archive.read("aios.unity"), newer), [])
        result, notes = platforms.complete_zip(twice(mod({"a.unity": self.ANDROID}, costume_file="a.unity"), mod({"a.unity": newer}, costume_file="a.unity"), "in.zip"))
        with zipfile.ZipFile(io.BytesIO(result)) as archive:
            self.assertEqual((archive.namelist(), len(notes)), (["in.zip"], 2))
            self.assertEqual(read(archive.read("in.zip"))[1]["a.unity"], newer)

    def test_a_file_from_the_pack_folder_is_decrypted(self):
        # The installers encrypt every body, so an encrypted one would come out plain.
        android, ios = (bytes(packs.crypt(data)) for data in (self.ANDROID, self.IOS))
        result, notes = self.complete(mod({"a.unity": android}, costume_file="a.unity"))
        self.assertEqual(kinds(notes), ["finished", "made", "decrypted"])
        self.assertIn("only its copy was repaired", platforms.sentence(notes, "en"))
        self.assertEqual(read(result)[1]["a.unity"], self.ANDROID)
        self.assertTrue(read(result)[1]["aios.unity"].startswith(packs.MARK))
        result, notes = self.complete(mod({"a.unity": android, "i.unity": ios}, costume_file="a.unity", costume_file_ios="i.unity"))
        self.assertEqual((read(result)[1]["a.unity"], read(result)[1]["i.unity"], kinds(notes)), (self.ANDROID, self.IOS, ["finished", "decrypted", "decrypted"]))

    def test_never_finished_when_a_version_is_missing(self):
        for name, source in FitTests.broken_maps(None):
            with self.subTest(name):
                data = mod({"a.unity": source}, costume_file="a.unity")
                result, notes = platforms.complete_zip(data)
                self.assertIs(result, data)
                self.assertEqual((kinds(notes), platforms.games(notes)), (["format"], ("ios",)))
                self.assertTrue(platforms.sentence(notes, "en").startswith("Works only in the iOS game."))
        # The reason does not matter.
        real = platforms.fit

        def fit(data, target, **options):
            if target == "ios":
                raise platforms.CannotFit("unusable", version="")
            return real(data, target, **options)
        with patch.object(platforms, "fit", fit):
            _, notes = platforms.complete_zip(mod({"a.unity": self.ANDROID}, costume_file="a.unity"))
            self.assertEqual((kinds(notes), platforms.games(notes)), (["unmade"], ("android",)))
            result, notes = platforms.both(self.ANDROID)
            self.assertEqual((list(result), kinds(notes), platforms.games(notes)), (["android"], ["unmade"], ("android",)))

    def test_the_users_choice_is_always_made(self):
        def pair(first, second):
            return mod({"a.unity": first, "i.unity": second}, costume_file="a.unity", costume_file_ios="i.unity")
        tan, plain = {9: (28, made.texture("x_rim", 4, bytes((106, 106, 106, 255)) * 64, 8))}, {9: (28, made.texture("x_rim", 56, plain_astc(120, 120, 120), 8))}
        close = pair(costume(more=tan), costume(packs.IOS, more=plain))
        unknown = pair(costume(more={9: (28, made.texture("x_body", 4, bytes(64), 4))}), costume(packs.IOS, more={9: (28, made.texture("x_body", 56, ASTC, 4))}))
        with patch.dict(sys.modules, BLOCKED), patch.object(platforms, "_have", lambda name: False):
            for source in (close, unknown):
                self.assertEqual(kinds(platforms.complete_zip(source)[1]), ["finished", "unsure"])
                result, notes = platforms.complete_zip(source, make_from="android")
                self.assertEqual(kinds(notes), ["finished", "remade"])
                files, old = read(result)[1], read(source)[1]
                self.assertEqual(files["a.unity"], old["a.unity"])
                self.assertEqual(texture(files["i.unity"], 9).data(), texture(old["a.unity"], 9).data())
                # Once is enough.
                again, notes = platforms.complete_zip(result, make_from="android")
                self.assertIs(again, result)
                self.assertEqual(kinds(notes), ["finished"])
        # The same objects in another package are no reason to write the ZIP again.
        other = pair(self.ANDROID, costume(packs.IOS, kind=2))
        self.assertIs(platforms.complete_zip(other, make_from="android")[0], other)
        with self.assertRaises(ValueError):
            platforms.complete_zip(other, make_from="iOS")

    def test_a_choice_that_cannot_be_made_keeps_both_models(self):
        own = {8: (48, made.shader("Own", [14]))}
        source = mod({"a.unity": self.ANDROID, "i.unity": costume(packs.IOS, more=own)}, costume_file="a.unity", costume_file_ios="i.unity")
        result, notes = platforms.complete_zip(source, make_from="ios")
        self.assertIs(result, source)
        self.assertEqual((kinds(notes), platforms.games(notes)), (["finished", "not_remade", "different"], ("android", "ios")))
        self.assertIn('because of "Own"', platforms.sentence(notes, "en"))

    def test_two_files_without_a_number_stay_where_the_author_put_them(self):
        result, notes = self.complete(mod({"a.unity": costume(-2, bone=2), "b.unity": costume(-2, bone=3)}, costume_file="a.unity", costume_file_ios="b.unity"))
        values, files = read(result)
        self.assertEqual((values["costume_file"], values["costume_file_ios"], kinds(notes)), ("a.unity", "b.unity", ["finished", "different"]))
        self.assertEqual((bodies(files["a.unity"]), bodies(files["b.unity"])), (bodies(costume(bone=2)), bodies(costume(bone=3))))

    def test_private_faces_with_names_of_their_own(self):
        def face(number, cab):
            return made.bundle({1: (1, dict(m_Name="Face"))}, number, cab=cab)
        files = {"a.unity": costume(externals=("archive:/cab-one/cab-one",)), "i.unity": costume(packs.IOS, externals=("archive:/cab-two/cab-two",)),
                 "f.unity": face(13, "CAB-one"), "g.unity": face(9, "CAB-two")}
        source = mod(files, costume_file="a.unity", costume_file_ios="i.unity", costume_facedynamic_file="f.unity", costume_facedynamic_file_ios="g.unity")
        self.assertEqual(platforms.complete_zip(source), (source, [{"kind": "finished"}]))

    def test_names_set_in_another_text(self):
        files = {"a.101": self.ANDROID, "one.txt": "member = 101\n", "two.txt": "costume_file = f'a.{member}'\ncostume_description = costume_name_ko\n",
                 "three.txt": "costume_file_ios = ''\n"}
        result, notes = self.complete(mod(files))
        self.assertEqual(kinds(notes), ["finished", "made"])
        with zipfile.ZipFile(io.BytesIO(result)) as archive:
            texts = {name: archive.read(name).decode() for name in ("one.txt", "two.txt", "three.txt")}
        self.assertEqual(texts, {name: files[name] for name in ("one.txt", "two.txt")} | {"three.txt": "costume_file_ios = 'aios.101'\n"})

    def test_what_the_installers_read_can_be_completed(self):
        for text in ("chara_id = 101\ncostume_file = 'a.' + str(chara_id)", "costume_file, costume_name_en = 'a.101', 'x'", "\"\"\"A note\"\"\"\ncostume_file = 'a.101'",
                     "print('hi')\ncostume_file = 'a.101'", "costume_file = 'a'\ncostume_file += '.101'", "Author: somebody\ncostume_file = 'a.101'",
                     "path = 'C:\\mods'\rcostume_file = 'a.101'\r"):
            result, _ = self.complete(mod({"a.101": self.ANDROID, "modinstall.txt": text}))
            self.assertEqual(read(result)[0]["costume_file_ios"], "aios.101", text)

    def test_texts_that_hold_no_settings(self):
        long = b"a = 1\n" * 30_000
        for name, data in (("notes.txt", long), ("license.txt", b"x=" + b"-" * 100_000 + b"1"), ("list.txt", b"a=[1]\n" + b"a=[a,a]\n" * 40),
                           ("readme.txt", "의상 설명".encode("cp949"))):
            _, notes = self.complete(mod({"a.unity": self.ANDROID, name: data}, costume_file="a.unity"))
            self.assertEqual(kinds(notes), ["finished", "made"], name)
        for text, reason in ((b"a=['x']\n" + b"a=[a,a]\n" * 30, "settings"), (b"x=-'a'\n", "settings"), ("costume_name_ko='의상'\n".encode("cp949"), "encoding"),
                             (long, "long")):
            with self.assertRaises(platforms.CannotFit) as caught:
                platforms.complete_zip(mod({"a.unity": self.ANDROID, "m.txt": b"costume_file='a.unity'\n" + text}))
            self.assertEqual((caught.exception.reason, caught.exception.note["name"]), (reason, "m.txt"))

    def test_a_text_without_room_for_another_line(self):
        text = "costume_file = 'a.unity'\n" + "#" * (addon_zip.MAX_TEXT - 30)
        with self.assertRaises(platforms.CannotFit) as caught:
            platforms.complete_zip(mod({"a.unity": self.ANDROID, "modinstall.txt": text}))
        self.assertEqual(caught.exception.reason, "settings")

    def test_one_bad_zip_does_not_stop_the_others(self):
        inner = mod({"a.unity": self.ANDROID}, costume_file="a.unity")
        bad = {"code.zip": (mod({"a.unity": self.ANDROID, "m.txt": "import os\ncostume_file='a.unity'\n"}), "settings"), "text.zip": (b"no ZIP", "zip"),
               "many.zip": (mod({"a.unity": self.ANDROID} | {f"{i}.png": b"" for i in range(50)}, costume_file="a.unity"), "large"),
               "gone.zip": (mod({}, costume_file="a.unity"), "missing")}
        with patch.object(platforms, "MAX_FILES", 40):
            result, notes = platforms.complete_zip(mod({"good.zip": inner} | {name: data for name, (data, _) in bad.items()}))
        self.assertEqual([(note["zip"], note["kind"]) for note in notes[2:]], [(name, reason) for name, (_, reason) in bad.items()])
        with zipfile.ZipFile(io.BytesIO(result)) as archive:
            self.assertEqual(roles(archive.read("good.zip")), dict(costume_file="android", costume_file_ios="ios"))

    def test_large_zips(self):
        self.complete(mod({"a.unity": self.ANDROID} | {f"t/{i}": b"" for i in range(5000)}, costume_file="a.unity"))
        with patch.object(platforms, "MAX_BYTES", 5000), self.assertRaises(platforms.CannotFit) as caught:
            platforms.complete_zip(mod({"a.unity": self.ANDROID, "x": bytes(5_000_000)}, costume_file="a.unity"))
        self.assertIn("too large", str(caught.exception))
        self.assertIn("5 MB", str(caught.exception))
        with patch.object(platforms, "_complete", side_effect=MemoryError), self.assertRaises(platforms.CannotFit) as caught:
            platforms.complete_zip(mod({"a.unity": self.ANDROID}, costume_file="a.unity"))
        self.assertEqual(caught.exception.reason, "large")
        # What is no model is not unpacked at all, whatever size it announces.
        with patch.object(zipfile.ZipFile, "read", side_effect=AssertionError), self.assertRaises(platforms.CannotFit) as caught:
            platforms.complete_zip(mod({"a.unity": bytes(1_000_000)}, costume_file="a.unity"))
        self.assertEqual(caught.exception.reason, "unusable")

    def test_files_a_mac_adds(self):
        inner, junk = mod({"a.unity": self.ANDROID}, costume_file="a.unity"), b"\0\5\x16\7" + bytes(50)
        _, notes = platforms.complete_zip(mod({"one.zip": inner, "__MACOSX/._one.zip": junk, "._two.zip": junk}))
        self.assertEqual([(note["zip"], note["kind"]) for note in notes], [("one.zip", "finished"), ("one.zip", "made")])
        _, notes = self.complete(mod({"a.unity": self.ANDROID, "__MACOSX/._modinstall.txt": b"costume_file" + junk}, costume_file="a.unity"))
        self.assertEqual(kinds(notes), ["finished", "made"])

    def test_names_that_windows_wrote_keep_their_bytes(self):
        korean = "의상".encode("cp949")
        source = mod({"a.unity": self.ANDROID, "AAAA.png": b"png", "설명.md": b"text"}, costume_file="a.unity").replace(b"AAAA", korean)
        result, _ = self.complete(source)
        self.assertEqual(result.count(korean + b".png"), 2)
        with zipfile.ZipFile(io.BytesIO(source)) as old, zipfile.ZipFile(io.BytesIO(result)) as new:
            names = [info.filename for info in old.infolist()]
            self.assertEqual([info.filename for info in new.infolist()], names + ["aios.unity"])
            self.assertEqual([info.flag_bits & 0x800 for info in new.infolist()], [info.flag_bits & 0x800 for info in old.infolist()] + [0])
            self.assertEqual((new.read(names[1]), new.read("설명.md")), (b"png", b"text"))

    def test_damage_is_refused(self):
        for body in (b"hello", b"", self.ANDROID[:len(self.ANDROID) // 2]):
            with self.assertRaises(platforms.CannotFit) as caught:
                platforms.complete_zip(mod({"a.unity": body}, costume_file="a.unity"))
            self.assertEqual(caught.exception.reason, "unusable")
        packed = bytearray(mod({"a.unity": self.ANDROID}, costume_file="a.unity"))
        locked = bytearray(packed)
        packed[200] ^= 0xFF
        at = -1
        while (at := locked.find(b"PK\1\2", at + 1)) >= 0:
            locked[at + 8] |= 1  # the "encrypted" bit
        for data in (b"no ZIP", bytes(packed), bytes(locked)):
            with self.assertRaises(platforms.CannotFit) as caught:
                platforms.complete_zip(data)
            self.assertEqual(caught.exception.reason, "zip")

    def test_without_space_the_costume_stays_for_one_game(self):
        source = costume()
        archive = mod({"rina.101": source}, costume_file="rina.101", rina_unmask_costume_file="rina.101", chara_id=209)
        for room, missing in ((0, True), (len(source) - 1, True), (len(source) * 3, False)):
            result, notes = platforms.complete_zip(archive, room=room)
            self.assertEqual("space" in kinds(notes), missing, room)
            self.assertEqual(platforms.games(notes), ("android",) if missing else ("android", "ios"))
            self.assertEqual(result is archive, missing)
        self.assertRegex(platforms.sentence(platforms.complete_zip(archive, room=0)[1], "en"), "^Works only in the Android game for now: 1 MB of space")

    def test_only_a_few_zips_deep(self):
        data = mod({"a.unity": self.ANDROID}, costume_file="a.unity")
        for depth in range(4):
            data = mod({"in.zip": data})
        self.assertEqual(platforms.complete_zip(data), (data, []))

    def test_the_users_own_file_is_repaired_when_its_game_cannot_read_it(self):
        source = mod({"a.unity": costume(shadow=(33, bytes(32)))}, costume_file="a.unity")
        result, notes = self.complete(source)
        files = read(result)[1]
        self.assertEqual((texture(files["a.unity"], 5).format, texture(files["aios.unity"], 5).format), (4, 33))
        self.assertIn("dropshadow", platforms.sentence(notes, "en"))
        # The same map in an iOS costume is what every iOS costume has, so nobody is told.
        _, notes = self.complete(mod({"a.unity": costume(packs.IOS, shadow=(33, bytes(32)))}, costume_file="a.unity"))
        self.assertNotIn("dropshadow", platforms.sentence(notes, "en"))

    def test_a_format_nothing_reads_keeps_the_users_version(self):
        source = mod({"a.unity": costume(shadow=(12, bytes(64)))}, costume_file="a.unity")
        with patch.dict(sys.modules, BLOCKED):
            result, notes = platforms.complete_zip(source)
        self.assertIs(result, source)
        self.assertEqual((set(kinds(notes)), platforms.games(notes)), ({"format_both"}, ("android",)))
        self.assertEqual(platforms.sentence(notes, "en").count("Neither game can read"), 1)


class FaceTests(unittest.TestCase):
    """A face with its own Shader object."""

    def setUp(self):
        self.enterContext(patch.dict(sys.modules, UnityPy=None))
        self.face, self.native = (ShaderTests.face(self, number) for number in (13, 9))
        self.fields = dict(costume_file="a.unity", costume_facedynamic_file="f.unity", costume_file_ios="", costume_facedynamic_file_ios="")
        self.files = {"a.unity": ZipTests.ANDROID, "f.unity": self.face}

    def test_with_its_original(self):
        asked = []

        def original(data, target):
            asked.append((data == self.face, target))
            return self.native
        result, notes = platforms.complete_zip(mod(self.files, **self.fields), original=original)
        self.assertEqual((asked, kinds(notes)), ([(True, "ios")], ["finished", "made"]))
        values, files = read(result)
        self.assertEqual(bodies(files[values["costume_facedynamic_file_ios"]]), bodies(self.native))

    def test_without_it_the_costume_works_in_one_game(self):
        source = mod(self.files, **self.fields)

        def missing(data, target):
            raise platforms.CannotFit("original", name="Standard", A="android", B="ios")
        for original, kind in ((missing, "original"), (lambda *a: None, "unread"), (None, "unread")):
            result, notes = platforms.complete_zip(source, original=original)
            self.assertIs(result, source)
            self.assertEqual((kinds(notes), platforms.games(notes)), ([kind], ("android",)))
        self.assertIn("Works only in the Android game", platforms.sentence(notes, "en"))

    def test_a_failing_search_never_stops_the_costume(self):
        source = mod(self.files, **self.fields)
        for original, kind in ((lambda *a: b"hello", "unread"), (lambda *a: self.native[:300], "unread"), (lambda *a: self.face, "unread")):
            result, notes = platforms.complete_zip(source, original=original)
            self.assertEqual((result, kinds(notes), platforms.games(notes)), (source, [kind], ("android",)))
        for error in (OSError("no route"), sqlite3.DatabaseError("malformed")):
            def original(data, target):
                raise error
            result, notes = platforms.complete_zip(source, original=original)
            self.assertEqual((result, kinds(notes), notes[0]["name"], platforms.games(notes)), (source, ["original"], notes[0]["name"], ("android",)))

    def test_an_author_who_gave_both_bodies_keeps_them(self):
        files, fields = dict(self.files, **{"i.unity": ZipTests.IOS}), dict(self.fields, costume_file_ios="i.unity")
        source = mod(files, **fields)
        result, notes = platforms.complete_zip(source)
        self.assertIs(result, source)
        self.assertEqual((kinds(notes), notes[-1]["B"], platforms.games(notes)), (["finished", "face"], "ios", ("android", "ios")))


class OriginalTests(unittest.TestCase):
    """The game's own face, found in a small catalog of the other game."""

    @staticmethod
    def face(platform, native, start, blob):
        names = [(1, dict(m_Name=f"ch0{native}_co0000_facedynamic"))] * 5
        return made.bundle({start + i: value for i, value in enumerate(names)} | {7: (48, made.shader("Standard", [9] if platform == 13 else [14], blob))}, platform)

    def setUp(self):
        import costume_scene_installer
        import llas_asset_extractor as extractor
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root, self.packs = folder, folder / "packs"
        self.packs.mkdir()
        (folder / "assets/db/gl").mkdir(parents=True)
        self.enterContext(patch.object(costume_scene_installer, "_pack_destination", lambda root: self.packs))
        self.enterContext(patch.object(extractor, "detect_game_candidates", lambda: []))
        self.enterContext(patch.object(extractor, "download_url", self.download))
        self.enterContext(patch.dict(os.environ, LLAS_INDEX_CACHE_DIR=str(folder / "index")))
        self.server, self.asked = {}, []
        with closing(sqlite3.connect(folder / "assets/db/gl/masterdata.db")) as db, db:
            db.execute("CREATE TABLE m_suit(id INTEGER, member_m_id INTEGER, model_asset_path TEXT)")
            db.executemany("INSERT INTO m_suit VALUES (?, ?, ?)", [(i, 212 if i < 4 else 210, f"suit{i}") for i in range(8)])
        self.faces = {number: {212: self.face(number, 211, 100, b"twelve"), 210: self.face(number, 210, 300, b"ten")} for number in (13, 9)}
        for letter, number in (("a", 13), ("i", 9)):
            with closing(sqlite3.connect(folder / f"assets/db/gl/asset_{letter}_en.db")) as db, db:
                db.execute("CREATE TABLE member_model(asset_path TEXT, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER)")
                db.execute("CREATE TABLE member_model_dependency(asset_path TEXT, dependency TEXT)")
                for member, data in self.faces[number].items():
                    pack = bytearray(data)
                    extractor.decrypt_section(pack, extractor.FIXED_KEY0, -5, 9)
                    self.server[f"{letter}{member}"] = b"head" + bytes(pack)
                    db.execute("INSERT INTO member_model VALUES (?, ?, 4, ?, -5, 9)", (f"face{member}", f"{letter}{member}", len(data)))
                db.executemany("INSERT INTO member_model_dependency VALUES (?, ?)", [(f"suit{i}", "face212" if i < 4 else "face210") for i in range(8)])

    def download(self, url, target):
        name = url.rpartition("/")[2]
        self.asked.append(name)
        if name not in self.server:
            return False, "offline"
        Path(target).write_bytes(self.server[name])
        return True, None

    def test_the_face_of_the_right_member(self):
        # The model names of Lanzhu and Mia are swapped: ch0211 is member 212.
        for member in (212, 210):
            for source, target, letter in ((13, "ios", "i"), (9, "android", "a")):
                self.asked.clear()
                found = platforms.originals(self.root)(self.faces[source][member], target)
                self.assertEqual((found, self.asked), (self.faces[platforms.NUMBERS[target]][member], [f"{letter}{member}"]))
                # Now it is on the device.
                self.assertEqual(platforms.originals(self.root, download=False)(self.faces[source][member], target), found)

    def test_an_edited_face_in_a_mod_zip(self):
        self.enterContext(patch.dict(sys.modules, UnityPy=None))
        edited = made.bundle({100 + i: (1, dict(m_Name=f"ch0211_{i}")) for i in range(5)} | {7: (48, made.shader("Standard", [9], b"twelve"))}, cab="CAB-private")
        source = mod({"a.unity": ZipTests.ANDROID, "f.unity": edited}, costume_file="a.unity", costume_facedynamic_file="f.unity")
        result, notes = platforms.complete_zip(source, original=platforms.originals(self.root))
        self.assertEqual(kinds(notes), ["finished", "made"])
        values, files = read(result)
        self.assertEqual(bodies(files[values["costume_facedynamic_file_ios"]])[0, 7], bodies(self.faces[9][212])[0, 7])

    def test_a_damaged_pack_is_downloaded_again(self):
        find, face, wanted = platforms.originals(self.root), self.faces[13][212], self.faces[9][212]
        whole = self.server["i212"]
        for damaged in (whole[:len(whole) // 2], bytes(len(whole)), whole[:-1]):
            self.server["i212"] = damaged
            (self.packs / "i212").unlink(missing_ok=True)
            with self.assertRaises(platforms.CannotFit) as caught:
                find(face, "ios")
            self.assertEqual(caught.exception.reason, "original")
            self.assertTrue((self.packs / "i212").is_file())
            with self.assertRaises(platforms.CannotFit):
                platforms.originals(self.root, download=False)(face, "ios")
            self.server["i212"] = whole
            self.assertEqual(find(face, "ios"), wanted)
            self.assertEqual((self.packs / "i212").read_bytes(), whole)

    def test_no_space_for_the_original(self):
        import llas_asset_extractor as extractor
        for number, kind in ((errno.ENOSPC, "space"), (errno.EACCES, "original")):
            with patch.object(extractor.PackResolver, "_finalize", side_effect=OSError(number, "x")), self.assertRaises(platforms.CannotFit) as caught:
                platforms.originals(self.root)(self.faces[13][212], "ios")
            self.assertEqual(caught.exception.reason, kind)
        self.assertIn('press "Make them work in both"', platforms.text("space", "en", A="ios", B="android", size="1 MB"))

    def test_catalogs_that_cannot_be_read(self):
        for name in ("asset_i_en.db", "masterdata.db"):
            (self.root / "assets/db/gl" / name).write_bytes(b"garbage" * 1000)
            with self.assertRaises(platforms.CannotFit) as caught:
                platforms.originals(self.root)(self.faces[13][212], "ios")
            self.assertEqual(caught.exception.reason, "original")

    def test_what_is_missing_is_said(self):
        self.server.clear()
        for download in (True, False):
            with self.assertRaises(platforms.CannotFit) as caught:
                platforms.originals(self.root, download=download)(self.faces[13][212], "ios")
            self.assertEqual((caught.exception.reason, caught.exception.note["B"]), ("original", "ios"))
        stranger = made.bundle({1: (1, dict(m_Name="stage")), 7: (48, made.shader("Standard", [9]))})
        self.assertIsNone(platforms.originals(self.root)(stranger, "ios"))
        another = made.bundle({900 + i: (1, dict(m_Name="ch0210_x")) for i in range(5)} | {7: (48, made.shader("Another", [9]))})
        with self.assertRaises(platforms.CannotFit):
            platforms.originals(self.root)(another, "ios")


class TextTests(unittest.TestCase):
    def test_every_sentence_in_three_languages(self):
        for table in (platforms.TEXTS, platforms.PARTS):
            for kind, texts in table.items():
                self.assertEqual(len(texts), 3, kind)
                fields = [sorted({name for _, name, _, _ in string.Formatter().parse(text) if name}) for text in texts]
                self.assertEqual(fields[0], fields[1], kind)
                self.assertEqual(fields[0], fields[2], kind)
                self.assertRegex(texts[0], "[가-힣]", kind)
                self.assertRegex(texts[1], "^[ -~]+$", kind)
                self.assertRegex(texts[2], "[ぁ-んァ-ヶ形]", kind)
        self.assertLessEqual(platforms.ONLY | platforms.REFUSED, platforms.TEXTS.keys())

    def test_order_and_repeats(self):
        notes = [{"kind": "stored", "own": True, "name": "x", "format": "DXT5", "A": "ios", "B": "android"}, {"kind": "stored", "name": "y"},
                 {"kind": "unsure", "usual": True, "names": []}, {"kind": "finished"}, {"kind": "finished"}]
        for language in ("ko", "en-US", "ja", "zh"):
            lines = platforms.sentence(notes, language).split("\n")
            self.assertEqual(len(lines), 2)
            self.assertIn("DXT5", lines[1])
        more = [dict(notes[0], name=name) for name in ("x", "y", "x", "z")] + [dict(notes[0], format="BC7")]
        self.assertEqual(platforms.sentence(more, "en").count("\n"), 1)
        self.assertIn('"x", "y", "z"', platforms.sentence(more, "en"))
        self.assertIn("「x」「y」「z」", platforms.sentence(more, "ja"))

    def test_sentences_are_true_for_one_and_for_many(self):
        for name in ("a", ["a", "b"]):
            for kind in ("format", "format_both", "stored"):
                line = platforms.text(kind, "en", name=name, format="BC7", A="android", B="ios")
                self.assertIn('"a", "b"' if len(name) == 2 else '"a"', line)
                self.assertNotRegex(line, r"\b(is|are) now\b")
        for language, column in (("ko", 0), ("en", 1), ("ja", 2)):
            self.assertIn("3", platforms.text("settings", language, name="m.txt", line=3))
        self.assertIn("only its copy was repaired", platforms.text("made", "en", A="ios", B="android", repaired=True))

    def test_zips_inside_stay_together(self):
        notes = [{"kind": kind, "zip": name, "A": "android", "B": "ios"} for name in ("a.zip", "b.zip") for kind in ("made", "finished")]
        lines = platforms.sentence(notes, "en").split("\n")
        self.assertEqual([line[:12] for line in lines], ["a.zip: Works", "a.zip: The i", "b.zip: Works", "b.zip: The i"])

    def test_names_of_what_differs(self):
        entries = [dict(name=f"map{i}", group="texture", sure=True) for i in range(6)] + [dict(name=None, group="bones", sure=True)]
        self.assertIn("map0, map1, map2, map3, map4 (+2)", platforms.text("different", "en", names=entries))
        self.assertIn("뼈대", platforms.text("different", "ko", names=entries[-1:]))


class StandardLibraryTests(unittest.TestCase):
    def test_ordinary_costumes_need_nothing_else(self):
        """Both directions, a comparison and a Mod ZIP in a Python that has no other package."""
        code = textwrap.dedent("""
            import sys
            class Refuse:
                def find_spec(self, name, path=None, target=None):
                    if name.partition(".")[0] in ("UnityPy", "PIL", "numpy", "lz4", "texture2ddecoder", "webtools", "attr", "sifac_metal_shaders"):
                        raise ModuleNotFoundError(name, name=name)
            sys.meta_path.insert(0, Refuse())
            sys.path[:0] = sys.argv[1:3]
            import test_unity_platforms as tests, unity_platforms as platforms
            for number, name, form in ((13, "android", 34), (9, "ios", 32)):
                source = tests.costume(number, shadow=(form, bytes(32)), kind=2 if form == 34 else 1)
                target = platforms.other(name)
                result, notes = platforms.fit(source, target)
                assert platforms.platform_of(result) == target and platforms.compare(source, result) == [], notes
                done, notes = platforms.complete_zip(tests.mod({"a.unity": source}, costume_file="a.unity"))
                assert tests.kinds(notes) == ["finished", "made"], notes
            print("fine")
        """)
        done = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT), str(ROOT / "tests")], capture_output=True, text=True, timeout=120)
        self.assertEqual((done.stdout, done.stderr), ("fine\n", ""))


@unittest.skipUnless(os.environ.get("ELICHIKA_COSTUME_PAIRS"), "No folder with real files")
class RealPairs(unittest.TestCase):
    def test_real_pairs(self):
        folder = Path(os.environ["ELICHIKA_COSTUME_PAIRS"])
        files = sorted(folder.glob("*_a.unity"))
        self.assertTrue(files)
        for path in files[:int(os.environ.get("ELICHIKA_COSTUME_COUNT", 6))]:
            android, ios = path.read_bytes(), path.with_name(path.name[:-8] + "_i.unity").read_bytes()
            for source, target, stock in ((android, "ios", ios), (ios, "android", android)):
                with self.subTest(file=path.name, target=target):
                    result, _ = platforms.fit(source, target)
                    self.assertEqual(platforms.platform_of(result), target)
                    self.assertEqual([entry for entry in platforms.compare(result, stock) if entry["sure"]], [])
                    back, _ = platforms.fit(result, platforms.other(target))
                    self.assertEqual(platforms.compare(back, source), [])
                    if target == "ios":
                        self.assertEqual(packs.plain(back), packs.plain(source))

    def test_an_edit_of_a_real_body_map(self):
        path = sorted(Path(os.environ["ELICHIKA_COSTUME_PAIRS"]).glob("*_a.unity"))[0]
        android, ios = path.read_bytes(), path.with_name(path.name[:-8] + "_i.unity").read_bytes()
        file = opened(android)[0]
        body = next(found for found in (platforms.Texture(file, number) for number in file.of(28)) if found.name.endswith("_body"))
        pixels = platforms._first(body, body.data())
        if pixels is None:
            self.skipTest("Nothing here can decode ASTC")
        number = next(number for number in file.of(28) if platforms.Texture(file, number).name == body.name)

        def stored(pixels):
            edits, grown = packs.file_edits(file, {number: body.stored(platforms.RGBA32, pixels)}, packs.ANDROID)
            parts = packs.rebuild(file.bundle, edits, {file.index: grown}, fast=True)
            return b"".join(file.bundle.source.read(*part) if isinstance(part, tuple) else part for part in parts)
        self.assertEqual(platforms.compare(stored(pixels), ios), [])
        for change in (lambda value: max(0, value - 14), lambda value: value * 93 // 100):
            edited = bytearray(pixels)
            edited[0::4] = bytes(map(change, edited[0::4]))
            self.assertEqual(platforms.compare(stored(bytes(edited)), ios), [dict(name=body.name, group="texture", sure=True)])
            derived, _ = platforms.fit(stored(bytes(edited)), "ios", before=stored(bytes(edited)), native=ios)
            self.assertEqual(platforms.compare(derived, stored(bytes(edited))), [])


if __name__ == "__main__":
    unittest.main()
