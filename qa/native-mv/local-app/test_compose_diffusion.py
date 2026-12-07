"""The Original MV helper override preserves the pinned composition inputs."""
import hashlib
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from compose import read_runtime_helper


class RuntimeHelperTest(unittest.TestCase):
    def test_verified_android_elf_and_scoped_override(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'libfovmod.so'
            header = bytearray(64)
            header[:7] = b'\x7fELF\x02\x01\x01'
            struct.pack_into('<HH', header, 16, 3, 183)
            source.write_bytes(header)
            expected = hashlib.sha256(header).hexdigest()
            self.assertIsNone(read_runtime_helper(SimpleNamespace(runtime_helper=None, runtime_helper_sha256=None)))
            good = SimpleNamespace(runtime_helper=source, runtime_helper_sha256=expected, isolated_editor=True)
            self.assertEqual(read_runtime_helper(good), header)
            for change in ({'isolated_editor': False}, {'runtime_helper_sha256': None},
                           {'runtime_helper': None}, {'runtime_helper_sha256': '0' * 64}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    read_runtime_helper(SimpleNamespace(**(vars(good) | change)))
            alias = root / 'alias.so'
            alias.symlink_to(source)
            with self.assertRaises(ValueError):
                read_runtime_helper(SimpleNamespace(**(vars(good) | {'runtime_helper': alias})))
            struct.pack_into('<H', header, 18, 62)
            source.write_bytes(header)
            with self.assertRaises(ValueError):
                read_runtime_helper(SimpleNamespace(**(vars(good) | {'runtime_helper_sha256': hashlib.sha256(header).hexdigest()})))


if __name__ == '__main__':
    unittest.main()
