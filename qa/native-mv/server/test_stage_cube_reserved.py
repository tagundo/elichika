"""prepare_stage decodes reserved-mode BC7 cube blocks as RGBA (0, 0, 0, 0) only when asked (adapter A12b, finding F1)."""

import os
from pathlib import Path
import unittest
from unittest.mock import patch

import test_stage_material_blend as blend_tests
from webtools.core import sifac_stage_cube, sifac_stage_source


class _Cube:
    size, mip_count = 1024, 11

    @staticmethod
    def reserved_blocks():
        return [{"face": face, "mip": mip, "side": 1024 >> mip, "blocks": 1} for face in range(6) for mip in (9, 10)]


class PrepareStageCubeTests(unittest.TestCase):
    def run_prepare(self, **options):
        helper = blend_tests.PrepareStageOptionTests("test_default_never_reads_render_states_or_binds")
        stage_of = blend_tests.stage_of

        def with_cube(*args, **kwargs):
            return {**stage_of(*args, **kwargs), "cubeTextures": {"cubemap": _Cube()}}
        with patch.object(blend_tests, "stage_of", with_cube):
            return helper.run_prepare(**options)

    def test_default_keeps_the_pillow_decode(self):
        (_, _, receipt), calls, _ = self.run_prepare()
        self.assertEqual(calls["load_native"].call_args.kwargs, {})
        self.assertNotIn("cubeDecode", receipt)
        (_, _, receipt), calls, _ = self.run_prepare(bc7_reserved="pillow")
        self.assertEqual(calls["load_native"].call_args.kwargs, {})
        self.assertNotIn("cubeDecode", receipt)

    def test_zero_rule_reaches_the_loader_and_the_receipt(self):
        (_, _, receipt), calls, _ = self.run_prepare(bc7_reserved="zero")
        self.assertEqual(calls["load_native"].call_args.kwargs, {"bc7_reserved": "zero"})
        self.assertEqual(receipt["cubeDecode"], {
            "bc7Reserved": "zero", "rule": sifac_stage_cube.BC7_RESERVED_RULE,
            "cubes": {"cubemap": {"size": 1024, "mips": 11, "reservedBlocks": _Cube.reserved_blocks()}}})

    def test_unknown_rule_is_refused(self):
        with self.assertRaisesRegex(ValueError, "reserved-mode decode rule"):
            self.run_prepare(bc7_reserved="texture2ddecoder")


_ST011_INPUTS = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")
_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")


@unittest.skipUnless(_ST011_INPUTS and _STOCK, "Set ELICHIKA_TEST_ST011_INPUTS (st011.pac), SIFAC_TOOLS_DIR and "
                                               "ELICHIKA_TEST_STAGE_BLEND_STOCK (stage-cube.unity3d).")
class St011NativeCubeTest(unittest.TestCase):
    """The native RGBA Cubemap written from the st011 cube: only the 30 alpha bytes of mips 9-10 differ."""

    def test_written_cube(self):
        import UnityPy
        from stage_cubemap import clone_rgba_cube, verify_rgba_cube

        raw, _ = sifac_stage_source._read_pac(Path(_ST011_INPUTS) / "st011.pac", None)
        native, *_ = sifac_stage_source.decoder_modules()
        btx = sifac_stage_source._texture_files(sifac_stage_source._arc(raw, native), native)["cubemap"]
        written = {}
        for rule in ("pillow", "zero"):
            cube = sifac_stage_cube.decode_btx_cube(btx, expected_name="cubemap", bc7_reserved=rule)
            env = UnityPy.load((Path(_STOCK) / "stage-cube.unity3d").read_bytes())
            template, = [obj for obj in env.objects if obj.type.name == "Cubemap"]
            side, rgba = cube.rgba()
            clone = clone_rgba_cube(template, side, rgba, name="cubemap", target=template.assets_file)
            reopened = UnityPy.load(env.file.save(packer="lz4"))
            cube_object, = [obj for obj in reopened.objects
                            if obj.type.name == "Cubemap" and obj.path_id == clone.path_id]
            verify_rgba_cube(cube_object, side, rgba)
            written[rule] = bytes(cube_object.read().get_image_data())
        pillow, zero = written["pillow"], written["zero"]
        self.assertEqual(len(pillow), len(zero))
        differ = [index for index in range(3, len(pillow), 4) if pillow[index] != zero[index]]
        self.assertEqual(len(differ), 30)
        self.assertEqual(sum(1 for a, b in zip(pillow, zero) if a != b), 30)
        self.assertTrue(all(pillow[index] == 255 and zero[index] == 0 for index in differ))


if __name__ == "__main__":
    unittest.main()
