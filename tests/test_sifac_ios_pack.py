"""Android packs to iOS packs: only the target platform and the Shader objects may change."""
import hashlib
import io
from pathlib import Path
import random
import struct
import sys
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import sifac_ios_bodies as bodies  # noqa: E402
import sifac_ios_pack as packs  # noqa: E402
import sifas_asset_crypto as crypto  # noqa: E402

LZMA = bytes([0x5D]) + struct.pack("<I", 1 << 20)
UNITY = b"2018.4.23f1\0"


def serialized(objects, platform=packs.ANDROID, externals=("archive:/cab-1/cab-1",)):
    """A version 17 file with (path, class, body) objects and no type trees."""
    kinds = sorted({kind for _, kind, _ in objects})
    meta = bytearray(UNITY + struct.pack("<iBi", platform, 0, len(kinds)))
    for kind in kinds:
        meta += struct.pack("<iBh", kind, 0, -1) + (bytes(16) if kind == 114 else b"") + bytes([kind]) * 16
    meta += struct.pack("<i", len(objects))
    data = bytearray()
    for path, kind, body in objects:
        data += bytes(-len(data) % 8)
        meta += bytes(-len(meta) % 4) + struct.pack("<qIIi", path, len(data), len(body), kinds.index(kind))
        data += body
    meta += struct.pack("<ii", 0, len(externals))
    for name in externals:
        meta += b"\0" + bytes(20) + name.encode() + b"\0"
    meta += b"\0"
    start = 20 + len(meta) + (-(20 + len(meta)) % 16)
    head = struct.pack(">IIIIB3x", len(meta), start + len(data), 17, start, 0)
    return (head + meta).ljust(start, b"\0") + bytes(data)


def unityfs(files, kind=2, chunk=packs.CHUNK, at_end=True):
    raw = b"".join(files.values())
    step = chunk if kind != 1 else len(raw)
    blocks = [packs._pack_block(raw[at:at + step], kind, LZMA) for at in range(0, len(raw), step)]
    table = bytearray(bytes(16) + struct.pack(">I", len(blocks)))
    for _, block in blocks:
        table += struct.pack(">IIH", *block)
    table += struct.pack(">I", len(files))
    offset = 0
    for name, data in files.items():
        table += struct.pack(">QQI", offset, len(data), 0 if name.endswith(".resS") else 4) + name.encode() + b"\0"
        offset += len(data)
    packed = packs.lzma_pack(bytes(table), LZMA) if kind == 1 else packs.lz4_pack(bytes(table)) if kind else bytes(table)
    head = packs.MARK + struct.pack(">I", 6) + b"5.x.x\0" + UNITY
    body = b"".join(data for data, _ in blocks)
    size = len(head) + 20 + len(packed) + len(body)
    head += struct.pack(">QIII", size, len(packed), len(table), kind | 0x40 | (0x80 if at_end else 0))
    return head + body + packed if at_end else head + packed + body


def sample(platform=packs.ANDROID):
    noise = random.Random(4).randbytes(300_000)
    return {"CAB-a": serialized([(1, 142, b"names"), (-5, 114, noise[:90_001]), (7, 28, b"texture" * 9000)], platform),
            "CAB-a.resS": noise[90_001:], "CAB-b": serialized([(3, 74, bytes(200_000))], platform, ())}


class PackTests(unittest.TestCase):
    def test_stream_starts_anywhere(self):
        data = random.Random(1).randbytes(2_100_000)
        whole = bytearray(data)
        crypto.crypt_section(whole, packs.KEY, 0, 0)
        self.assertEqual(packs.crypt(data), whole)
        for start, end in ((0, 9), (1, 70_000), (1_048_570, 1_048_600), (65_536, 2_100_000)):
            self.assertEqual(packs.crypt(data[start:end], start), whole[start:end])
        with patch.dict(sys.modules, numpy=None):
            self.assertEqual(packs.crypt(data[777:9000], 777), whole[777:9000])

    def test_lz4_reads_back_with_and_without_the_library(self):
        rng = random.Random(2)
        for size in (0, 1, 12, 13, 14, 300, 70_000, 131_072):
            for data in (bytes(size), rng.randbytes(size), (b"stage" * (size // 5 + 1))[:size], bytes(rng.choices(b"abc", k=size))):
                packed = packs.lz4_pack(data)
                with patch.dict(sys.modules, {"lz4": None, "lz4.block": None}):
                    self.assertEqual(packs.lz4_unpack(packed, size), data)
                try:
                    import lz4.block
                except ModuleNotFoundError:
                    continue
                self.assertEqual(lz4.block.decompress(packed, uncompressed_size=size), data)

    def test_only_the_target_platform_changes(self):
        android, ios = sample(), sample(packs.IOS)
        for kind in (0, 1, 2, 3):
            for at_end in (False, True):
                for hidden in (False, True):
                    with self.subTest(kind=kind, at_end=at_end, hidden=hidden):
                        source = unityfs(android, kind, at_end=at_end)
                        result = packs.to_ios(bytes(packs.crypt(source)) if hidden else source)
                        self.assertEqual(bytes(packs.crypt(result[:8])), packs.MARK)
                        self.assertEqual(packs.plain(result), ios)
                        self.assertEqual(packs.to_ios(result), result)
                        if kind != 1:
                            self.assertEqual(len(result), len(source))
                            # One byte for each serialized file, nothing repacked.
                            self.assertEqual(sum(a != b for a, b in zip(packs.crypt(result), source)), 2)

    def test_a_repeated_platform_byte_is_packed_anew(self):
        # Both files are in one block here, so the second platform field can be a match of the first.
        small = {"CAB-a": serialized([(1, 142, b"names")]), "CAB-b": serialized([(1, 142, b"names")])}
        result = packs.to_ios(unityfs(small))
        self.assertEqual(packs.plain(result), {name: serialized([(1, 142, b"names")], packs.IOS) for name in small})

    def test_audio_and_images_stay(self):
        for data in (b"@UTF" + bytes(50), b"AFS2" + bytes(50), b"\xff\xd8\xff\xe0", b"{}", b""):
            self.assertEqual(packs.to_ios(data), data)

    def test_damaged_packs_are_refused(self):
        source = unityfs(sample())
        for data in (source[:-1], source + b"x", unityfs({"CAB-a": serialized([(1, 142, b"")], 5)})):
            with self.assertRaises(ValueError):
                packs.to_ios(data)

    def test_the_file_version_is_the_same_and_appears_only_when_complete(self):
        source = bytes(packs.crypt(unityfs(sample())))
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "a").write_bytes(source)
            found, size = packs.to_ios_file(folder / "a", folder / "a_i")
            result = (folder / "a_i").read_bytes()
            self.assertEqual((result, found, size), (packs.to_ios(source), hashlib.sha256(result).hexdigest(), len(result)))
            (folder / "b").write_bytes(source[:-1])
            with self.assertRaises(ValueError):
                packs.to_ios_file(folder / "b", folder / "b_i")
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["a", "a_i", "b"])


class ShaderTests(unittest.TestCase):
    """The committed transparency shader, a real Unity bundle for either platform."""

    @classmethod
    def setUpClass(cls):
        try:
            import UnityPy  # noqa: F401
        except ModuleNotFoundError:
            raise unittest.SkipTest("UnityPy is needed to read shaders")
        cls.android = (ROOT / "member_main_TRANSPARENT_Android.unity").read_bytes()
        file, = cls.files((ROOT / "member_main_TRANSPARENT_iOS.unity").read_bytes())
        cls.path, = file.of(packs.SHADER)
        cls.metal, cls.metal_body = file.tree(cls.path), file.body(cls.path)

    @staticmethod
    def files(data):
        return list(packs.Bundle(packs.Source(io.BytesIO(data))).files())

    def convert(self, change):
        class Shaders:
            @staticmethod
            def convert(tree):
                return change(tree)
        return packs.to_ios(self.android, shaders=Shaders)

    def test_a_shader_without_metal_programs_is_named(self):
        for shaders in (None, type("Shaders", (), {"convert": staticmethod(lambda tree: None)})):
            with self.assertRaises(packs.ShaderNeeded) as caught:
                packs.to_ios(self.android, shaders=shaders)
            self.assertEqual(caught.exception.names, [self.metal["m_ParsedForm"]["m_Name"]])

    def test_an_error_of_the_converter_is_not_hidden(self):
        def broken(tree):
            raise ValueError("no such function")
        with self.assertRaisesRegex(ValueError, "no such function") as caught:
            self.convert(broken)
        self.assertNotIsInstance(caught.exception, packs.ShaderNeeded)
        with self.assertRaisesRegex(ValueError, "Unexpected shader"):
            self.convert(lambda tree: tree)

    def test_a_shader_may_grow_or_shrink(self):
        before, = self.files(self.android)
        blob = self.metal["compressedBlob"]
        for size in (0, len(blob), len(blob) + 400_000):
            with self.subTest(size=size):
                wanted = dict(self.metal, compressedBlob=type(blob)(bytes(blob)[:size].ljust(size, b"\0")))
                result = self.convert(lambda tree: wanted)
                file, = self.files(result)
                self.assertEqual((file.platform, file.unity, file.types, file.externals), (packs.IOS, before.unity, before.types, before.externals))
                self.assertEqual(file.body(self.path), before.write(self.path, wanted))
                for path in before.objects:
                    if path != self.path:
                        self.assertEqual(file.body(path), before.body(path))
                self.assertEqual(packs.to_ios(result), result)
                import UnityPy
                read = {o.path_id: o for o in UnityPy.load(bytes(packs.crypt(result)), path=str(ROOT)).objects}
                self.assertEqual(read[self.path].read_typetree()["platforms"], [packs.METAL])

    def test_a_stored_ios_pack_is_mended_in_place(self):
        ios = self.convert(lambda tree: self.metal)
        blob = self.metal["compressedBlob"]
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder) / "old", Path(folder) / "new"
            source.write_bytes(ios)
            sound = type("Shaders", (), {"repair": staticmethod(lambda tree: None)})
            self.assertIsNone(packs.repair_file(source, target, shaders=sound))
            self.assertEqual([path.name for path in Path(folder).iterdir()], ["old"])
            for size in (len(blob) - 4, len(blob) + 400_000):
                wanted = dict(self.metal, compressedBlob=type(blob)(bytes(blob)[:size].ljust(size, b"\0")))
                shaders = type("Shaders", (), {"repair": staticmethod(lambda tree: wanted)})
                digest, length = packs.repair_file(source, target, shaders=shaders)
                result = target.read_bytes()
                self.assertEqual((hashlib.sha256(result).hexdigest(), len(result)), (digest, length))
                (before,), (file,) = self.files(ios), self.files(result)
                self.assertEqual(file.body(self.path), before.write(self.path, wanted))
                self.assertTrue(all(file.body(path) == before.body(path) for path in before.objects if path != self.path))
            source.write_bytes(self.android)
            with self.assertRaisesRegex(ValueError, "not an iOS file"):
                packs.repair_file(source, target, shaders=sound)

    def test_the_metal_body_is_written_as_unity_wrote_it(self):
        file, = self.files(self.convert(lambda tree: self.metal))
        self.assertEqual(file.body(self.path), self.metal_body)


class BodyTests(unittest.TestCase):
    def test_a_correction_gives_the_named_pack_and_its_ios_twin(self):
        download = unityfs(sample())
        literal = b"other bytes"
        noise = download.index(sample()["CAB-a.resS"][140_000:140_050])
        ops = [[0, noise], [-1, 5], [noise + 5, 100], [-1, 6], [noise + 111, len(download) - noise - 111]]
        wanted = download[:noise] + literal[:5] + download[noise + 5:noise + 105] + literal[5:] + download[noise + 111:]
        wanted = bytes(packs.crypt(wanted))
        row = dict(ops=ops, size=len(wanted), sha256=hashlib.sha256(wanted).hexdigest())
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "a").write_bytes(packs.crypt(download))
            self.assertEqual(bodies.build(row, folder / "a", literal, folder / "b", ios=False), (row["sha256"], row["size"]))
            self.assertEqual((folder / "b").read_bytes(), wanted)
            found, size = bodies.build(row, folder / "a", literal, folder / "b_i")
            result = (folder / "b_i").read_bytes()
            self.assertEqual((result, found), (packs.to_ios(wanted), hashlib.sha256(result).hexdigest()))
            for change in (dict(sha256="0" * 64), dict(size=1), dict(ops=ops[:-1])):
                with self.assertRaises(ValueError):
                    bodies.build(row | change, folder / "a", literal, folder / "c")
            with self.assertRaises(ValueError):
                bodies.build(row, folder / "a", b"other bytez", folder / "c")
            self.assertFalse((folder / "c").exists())


class LimitTests(unittest.TestCase):
    """Damaged or hostile files are refused before they take memory or time."""

    @staticmethod
    def head(table_size, flags=0x41, table=LZMA + bytes(40)):
        head = packs.MARK + struct.pack(">I", 6) + b"5.x.x\0" + UNITY
        return head + struct.pack(">QIII", len(head) + 20 + len(table), len(table), table_size, flags) + table

    def test_announced_sizes(self):
        with patch.object(packs, "lzma_unpack", side_effect=AssertionError):
            for size in (packs.MAX_TABLE + 1, 300 << 20, 0xFFFFFFFF):
                with self.assertRaises(ValueError):
                    packs.Bundle(packs.Source(io.BytesIO(self.head(size))))
            with self.assertRaises(ValueError):
                packs.unpack(LZMA + bytes(40), packs.MAX_BLOCK + 1, 1)
        for modules in ({}, {"lz4": None, "lz4.block": None}):
            with patch.dict(sys.modules, modules), self.assertRaises(ValueError):
                packs.unpack(bytes(40), 200_000_000, 2)

    def test_an_lz4_block_never_grows_beyond_its_size(self):
        # One letter, then a match of 25 million of them.
        block = b"\x1fa\1\0" + b"\xff" * 100_000 + b"\0\x10a"
        with patch.dict(sys.modules, {"lz4": None, "lz4.block": None}):
            tracemalloc.start()
            try:
                with self.assertRaises(ValueError):
                    packs.lz4_unpack(block, 1000)
                self.assertLess(tracemalloc.get_traced_memory()[1], 1_000_000)
            finally:
                tracemalloc.stop()

    def test_the_dictionary_is_no_larger_than_the_data(self):
        data, huge = b"some data " * 1000, bytes([0x5D]) + struct.pack("<I", 3 << 30)
        self.assertEqual(packs._lzma_filter(huge, len(data))[0]["dict_size"], len(data))
        self.assertEqual(packs._lzma_filter(huge)[0]["dict_size"], 3 << 30)
        packed = packs.lzma_pack([data], huge, True)
        self.assertEqual((packed[:5], packs.lzma_unpack(packed, len(data))), (huge, data))

    def test_objects_on_top_of_each_other(self):
        for start, length in ((0, 9000), (8, 500), (0, 1 << 30)):
            data = bytearray(serialized([(1, 1, bytes(400)), (2, 1, bytes(400)), (3, 1, b"")]))
            file = next(packs.Bundle(packs.Source(io.BytesIO(unityfs({"CAB-a": bytes(data)}, 0)))).files())
            entry = file.objects[2][3]
            data[entry + 8:entry + 16] = struct.pack("<II", start, length)
            with self.assertRaises(ValueError):
                next(packs.Bundle(packs.Source(io.BytesIO(unityfs({"CAB-a": bytes(data)}, 0)))).files())

    def test_items_without_a_size_and_too_many_items(self):
        def array(item):
            node = packs.Node("Array", -1, 1, 0)
            node.children = [packs.Node("size", 4, 0, 0), item]
            return node
        with self.assertRaises(ValueError):
            array(packs.Node("data", 0, 0, 0)).read(struct.pack("<i", 90) + bytes(100), 0)
        text = packs.Node("text", -1, 0, 0)
        text.children = [array(packs.Node("data", 1, 0, 0))]
        body = struct.pack("<i", 50) + bytes(4 * 50)
        self.assertEqual(array(text).read(body, 0), (0, len(body), None))
        with self.assertRaises(ValueError):
            array(text).read(body, 0, None, [49])


if __name__ == "__main__":
    unittest.main()
