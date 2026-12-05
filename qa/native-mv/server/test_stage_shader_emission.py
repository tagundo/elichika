"""Shader program directory and additive emission round-trips."""

import struct
import unittest

from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.streams import EndianBinaryReader

from stage_shader_emission import _rewrite_blob


def _blob_member(keywords, code):
    def array(data):
        return struct.pack("<I", len(data)) + data + bytes((-len(data)) % 4)

    return (struct.pack("<6I", 201802150, 4, 0, 0, 0, 0) + struct.pack("<I", len(keywords))
            + b"".join(array(keyword.encode("ascii")) for keyword in keywords) + array(code) + b"tail")


class StageShaderEmissionTests(unittest.TestCase):
    def test_rewrites_program_by_directory_index_and_keeps_unaffected_variants(self):
        code = (b"#ifdef FRAGMENT\n"
                b"uniform \tmediump vec4 _EmissiveColor;\n"
                b"uniform \tfloat _EmissiveIntensity;\n"
                b"out mediump vec4 SV_Target0;\n"
                b"void main() {\n    SV_Target0 = vec4(1.0);\n    return;\n}\n#endif")
        first = _blob_member([], code)
        second = _blob_member(["_THIRD_TEX_MODE_EMISSIVE"], code)
        original = struct.pack("<5I", 2, 20 + len(first), len(second), 20, len(first)) + first + second
        updated, count = _rewrite_blob(original)
        self.assertEqual(count, 1)
        _, changed_offset, changed_length, base_offset, base_length = struct.unpack_from("<5I", updated)
        self.assertEqual(updated[base_offset:base_offset + base_length], first)
        changed = updated[changed_offset:changed_offset + changed_length]
        self.assertTrue(changed.endswith(b"tail"))
        program = ShaderSubProgram(EndianBinaryReader(changed, endian="<"))
        self.assertEqual(program.m_Keywords, ["_THIRD_TEX_MODE_EMISSIVE"])
        self.assertIn(b"SV_Target0.xyz += _EmissiveColor.rgb * _EmissiveIntensity;", program.m_ProgramCode)
