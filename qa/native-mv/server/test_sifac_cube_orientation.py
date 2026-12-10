import unittest
from struct import pack

from UnityPy.enums import ShaderGpuProgramType

from sifac_cube_orientation import (
    _CORRECTED_SAMPLE, _KEYWORDS, _REFLECTION, _SOURCE_SAMPLE, _rewrite_blob, _rewrite_program,
)


def aligned(raw):
    return raw + bytes((-len(raw)) % 4)


def program(code, keywords=_KEYWORDS, platform=ShaderGpuProgramType.kShaderGpuProgramGLES3):
    header = pack("<7i", 201806140, platform.value, 0, 0, 0, 0, len(keywords))
    keywords = b"".join(pack("<I", len(word)) + aligned(word.encode("ascii")) for word in sorted(keywords))
    return header + keywords + pack("<2I", 0, len(code)) + aligned(code) + b"DATA"


def blob(programs):
    # A deliberate gap verifies that native non-program blob bytes also survive.
    padding = b"GAP!"
    offset = 4 + 8 * len(programs) + len(padding)
    rows = []
    for data in programs:
        rows.append(pack("<2I", offset, len(data)))
        offset += len(data)
    return pack("<I", len(programs)) + b"".join(rows) + padding + b"".join(programs) + b"TAIL"


class CubeOrientationTests(unittest.TestCase):
    def test_patches_only_exact_transplanted_source_sample(self):
        src = program(b"#ifdef FRAGMENT\n" + _REFLECTION + b"\n" + _SOURCE_SAMPLE)
        untouched = program(b"#ifdef FRAGMENT\ntexture(_Cube, unrelated);")
        raw = blob((untouched, src))
        updated, indices = _rewrite_blob(raw)
        self.assertEqual(indices, [1])
        self.assertIn(untouched, updated)
        self.assertEqual(updated.count(_CORRECTED_SAMPLE), 1)
        self.assertEqual(_rewrite_blob(updated, reverse=True), (raw, [1]))

    def test_unknown_or_already_patched_programs_are_rejected(self):
        code = b"#ifdef FRAGMENT\n" + _REFLECTION + b"\n"
        for src in (program(code + _SOURCE_SAMPLE, keywords=()),
                    program(code + _SOURCE_SAMPLE + _SOURCE_SAMPLE),
                    program(code + _CORRECTED_SAMPLE)):
            with self.subTest(program=src):
                with self.assertRaises(ValueError):
                    _rewrite_program(src)


if __name__ == "__main__":
    unittest.main()
