"""Verify the opt-in shaft program preserves the pinned shader framing."""

import os
from struct import unpack_from
import unittest

import UnityPy
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_shaft_program import (
    FRAGMENT, SHAFT_FLOATS, SHAFT_SHADER, SHAFT_VECTORS, SOURCE_PASS, VERTEX, WORLD_FRAGMENT, WORLD_VERTEX,
    assemble_shaft_program, make_shaft_shader,
)


class StageShaftProgramTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("ELICHIKA_TEST_SHAFT_SHADER"), "Android transparent shader fixture unavailable")
    def test_stock_vertex_color_program_keeps_header_keyword_and_platform_tail(self):
        environment = UnityPy.load(os.environ["ELICHIKA_TEST_SHAFT_SHADER"])
        template, = [obj for obj in environment.objects if obj.type.name == "Shader"
                     and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
        tree = template.read_typetree(check_read=True)
        blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
        for world, vertex, fragment in ((False, VERTEX, FRAGMENT), (True, WORLD_VERTEX, WORLD_FRAGMENT)):
            with self.subTest(world_mesh=world):
                index, rebuilt = assemble_shaft_program(template, world_mesh=world)
                offset, size = unpack_from("<II", blob, 4 + index * 8)
                stock = blob[offset:offset + size]
                stock_reader, new_reader = (EndianBinaryReader(raw, endian="<") for raw in (stock, rebuilt))
                original, authored = ShaderSubProgram(stock_reader), ShaderSubProgram(new_reader)
                self.assertEqual(index, 8)
                self.assertEqual(authored.m_ProgramType, original.m_ProgramType)
                self.assertEqual(authored.m_Keywords, original.m_Keywords)
                self.assertEqual(stock[stock_reader.Position:], rebuilt[new_reader.Position:])
                self.assertEqual(authored.m_ProgramCode,
                                 b"#ifdef VERTEX\n" + vertex + b"#endif\n#ifdef FRAGMENT\n" + fragment + b"#endif\n")

    @unittest.skipUnless(os.getenv("ELICHIKA_TEST_SHAFT_SHADER"), "Android transparent shader fixture unavailable")
    def test_world_shader_roundtrips_with_one_variant_and_fixed_pass(self):
        environment = UnityPy.load(os.environ["ELICHIKA_TEST_SHAFT_SHADER"])
        template, = [obj for obj in environment.objects if obj.type.name == "Shader"
                     and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
        index, program = assemble_shaft_program(template, world_mesh=True)
        template.save_typetree(make_shaft_shader(template))
        reopened = UnityPy.load(environment.file.save(packer="lz4"))
        shader, = [obj.read_typetree(check_read=True) for obj in reopened.objects if obj.type.name == "Shader"
                   and obj.read().m_ParsedForm.m_Name == SHAFT_SHADER]
        parsed = shader["m_ParsedForm"]
        self.assertEqual(shader["m_Dependencies"], [])
        self.assertEqual(parsed["m_FallbackName"], "")
        self.assertEqual({row["m_Name"]: row["m_Type"] for row in parsed["m_PropInfo"]["m_Props"]},
                         {**dict.fromkeys(SHAFT_FLOATS, 2), **dict.fromkeys(SHAFT_VECTORS, 1), "_ShaftLightColor": 0})
        sub, = parsed["m_SubShaders"]
        pass_, = sub["m_Passes"]
        for shader_stage, expected in (("progVertex", 8), ("progFragment", 24)):
            variant, = pass_[shader_stage]["m_SubPrograms"]
            self.assertEqual(variant["m_BlobIndex"], expected)
            self.assertEqual(variant["m_KeywordIndices"], [3])
        state = pass_["m_State"]
        for key, value in SOURCE_PASS.items():
            if key == "stencilEnabled":
                continue
            self.assertEqual((state[key] if key in state else state["rtBlend0"][key])["val"], value)
        self.assertEqual(state["stencilWriteMask"]["val"], 0)
        blob = CompressionHelper.decompress_lz4(bytes(shader["compressedBlob"]), shader["decompressedLengths"][0])
        offset, length = unpack_from("<II", blob, 4 + index * 8)
        self.assertEqual(blob[offset:offset + length], program)


if __name__ == "__main__":
    unittest.main()
