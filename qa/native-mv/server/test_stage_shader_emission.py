"""Shader program directory and additive emission round-trips."""

import struct
import unittest

from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.streams import EndianBinaryReader

from stage_shader_emission import REPEATED_NAME_REFUSAL, _rewrite_blob, refuse_repeated_name, source_emission_rgba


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


class RepeatedMateNameTests(unittest.TestCase):
    """ModTools REPEATED_MATE_RULE (r21 M5-M7; st102-st104 light_bulb and move_head_01): a later MATE record of a
    repeated name with draws keeps the constructor defaults and draws with the program-less lit builtin shader, which
    is not decoded, so the stage material is refused with that reason."""

    SOURCE = {"vEmissionRgba": [0., 0., 0., 1.], "gEmissionByShader": [{"shader": "ll3model-00000000",
                                                                         "rgba": [0., 0., 0., 1.]}]}

    def repeated(self, *records):
        return {**self.SOURCE, "repeatedName": {"owner": {"mate": 10, "draws": [1, 2]},
                                                "programLessRecords": list(records)}}

    def test_a_later_record_with_draws_is_refused_with_its_reason(self):
        reason = "a later record of a repeated MATE name has no program"
        source = self.repeated({"mate": 63, "draws": [176, 178], "reason": reason, "renderState": {}})
        with self.assertRaisesRegex(ValueError, r"The stage material light_bulb repeats its BML MATE name \(MATE 63 "
                                                r"\(2 draws\): a later record of a repeated MATE name has no program\)"):
            source_emission_rgba("light_bulb", source)
        with self.assertRaisesRegex(ValueError, "REPEATED_MATE_RULE"):
            refuse_repeated_name("light_bulb", source)
        self.assertIn("program-less lit builtin shader", REPEATED_NAME_REFUSAL)

    def test_no_repeated_record_or_one_without_draws_changes_nothing(self):
        for source in (self.SOURCE, self.repeated(), self.repeated({"mate": 5, "draws": [], "reason": "r"}), None):
            refuse_repeated_name("x", source)
        self.assertEqual(source_emission_rgba("x", self.repeated({"mate": 5, "draws": []})),
                         source_emission_rgba("x", self.SOURCE))
