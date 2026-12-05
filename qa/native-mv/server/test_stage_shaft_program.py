"""Verify the opt-in shaft program preserves the pinned shader framing."""

import os
from struct import unpack_from
import unittest

import UnityPy
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_shaft_program import FRAGMENT, VERTEX, assemble_shaft_program


class StageShaftProgramTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("ELICHIKA_TEST_SHAFT_SHADER"), "Android transparent shader fixture unavailable")
    def test_stock_vertex_color_program_keeps_header_keyword_and_platform_tail(self):
        environment = UnityPy.load(os.environ["ELICHIKA_TEST_SHAFT_SHADER"])
        template, = [obj for obj in environment.objects if obj.type.name == "Shader"
                     and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
        index, rebuilt = assemble_shaft_program(template)
        tree = template.read_typetree(check_read=True)
        blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
        offset, size = unpack_from("<II", blob, 4 + index * 8)
        stock = blob[offset:offset + size]
        stock_reader, new_reader = (EndianBinaryReader(raw, endian="<") for raw in (stock, rebuilt))
        original, authored = ShaderSubProgram(stock_reader), ShaderSubProgram(new_reader)
        self.assertEqual(index, 8)
        self.assertEqual(authored.m_ProgramType, original.m_ProgramType)
        self.assertEqual(authored.m_Keywords, original.m_Keywords)
        self.assertEqual(stock[stock_reader.Position:], rebuilt[new_reader.Position:])
        self.assertEqual(authored.m_ProgramCode,
                         b"#ifdef VERTEX\n" + VERTEX + b"#endif\n#ifdef FRAGMENT\n" + FRAGMENT + b"#endif\n")


if __name__ == "__main__":
    unittest.main()
