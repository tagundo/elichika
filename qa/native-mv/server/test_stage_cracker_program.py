"""Verify the cracker retains the stock Android shader asset and binding ABI."""

import os
from struct import unpack_from
import unittest

import UnityPy
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_cracker_program import ATLAS_PROPERTY, CRACKER_SHADER, TRAJECTORY_PROPERTY, make_cracker_shader


class CrackerShaderTest(unittest.TestCase):
    @unittest.skipUnless(os.getenv("ELICHIKA_TEST_SHAFT_SHADER"), "Android transparent shader fixture unavailable")
    def test_round_trip_stock_transparent_frame_with_two_texture_properties(self):
        env = UnityPy.load(os.environ["ELICHIKA_TEST_SHAFT_SHADER"])
        template, = [obj for obj in env.objects if obj.type.name == "Shader"
                     and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
        with self.assertRaisesRegex(ValueError, "culling disabled"):
            make_cracker_shader(template, culling=2)
        template.save_typetree(make_cracker_shader(template))

        result = UnityPy.load(env.file.save(packer="lz4"))
        shader, = [obj.read_typetree(check_read=True) for obj in result.objects if obj.type.name == "Shader"
                   and obj.read().m_ParsedForm.m_Name == CRACKER_SHADER]
        spec = shader["m_ParsedForm"]
        self.assertEqual({row["m_Name"]: row["m_Type"] for row in spec["m_PropInfo"]["m_Props"]},
                         {ATLAS_PROPERTY: 4, TRAJECTORY_PROPERTY: 4})
        self.assertEqual(spec["m_FallbackName"], "")
        subshader, = spec["m_SubShaders"]
        pass_, = subshader["m_Passes"]
        for stage, blob_index in (("progVertex", 8), ("progFragment", 24)):
            program, = pass_[stage]["m_SubPrograms"]
            self.assertEqual(program["m_BlobIndex"], blob_index)
            self.assertEqual(program["m_KeywordIndices"], [3])
        state = pass_["m_State"]
        self.assertEqual([state["rtBlend0"][f]["val"] for f in
                          ("srcBlend", "destBlend", "srcBlendAlpha", "destBlendAlpha", "blendOp", "blendOpAlpha")],
                         [5., 10., 8., 1., 0., 0.])
        self.assertEqual([state[f]["val"] for f in ("zTest", "zWrite", "culling", "stencilWriteMask")],
                         [4., 0., 0., 0.])
        blob = CompressionHelper.decompress_lz4(bytes(shader["compressedBlob"]), shader["decompressedLengths"][0])
        offset, length = unpack_from("<II", blob, 4 + 8 * 8)
        program = ShaderSubProgram(EndianBinaryReader(blob[offset:offset + length], endian="<"))
        self.assertEqual(program.m_Keywords, ["_VERTEX_COLOR_ON"])
        self.assertIn(b"texelFetch(_CrackerTrajectory", program.m_ProgramCode)
        self.assertIn(b"texture(_MainTex", program.m_ProgramCode)


if __name__ == "__main__":
    unittest.main()
