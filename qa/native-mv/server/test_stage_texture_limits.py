"""Stage and member prop texture limits (maintainer decision 2026-12-11: raise the stage limits, never shrink a
texture) and, with the SIFAC stage data, the largest original stages through prepare_stage with their exact source
textures."""

from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest import mock

from PIL import Image
import UnityPy

import member_prop_hierarchy
import prepare_member_prop
import sifac_0540_stage
import stage_scene_mesh
from stage_scene_mesh import MAX_TEXTURE_BYTES, MAX_TEXTURE_EDGE, _check_dimensions, _local_materials


def _template():
    """A renderer with one local material whose _MainTex is a local Texture2D, as ``_local_materials`` reads it."""
    shared = NS(objects={})
    texture = NS(type=NS(name="Texture2D"), read_typetree=lambda: {"m_Name": "Template"})
    material = NS(assets_file=shared, read_typetree=lambda: {"m_Name": "Template", "m_SavedProperties": {
        "m_TexEnvs": [("_MainTex", {"m_Texture": {"m_FileID": 0, "m_PathID": 1}})], "m_Colors": []}})
    shared.objects.update({1: texture, 2: material})
    reference = NS(m_FileID=0, deref=lambda: material)
    return NS(read=lambda: NS(m_Materials=[reference])), shared


def _materials(images, **limits):
    """Run ``_local_materials`` on the template; return the decoded byte size of every texture it wrote."""
    renderer, shared = _template()
    written = []

    def append(template, path_id, tree=None):
        if "image data" in tree:
            written.append(len(tree["image data"]))

    with mock.patch.object(stage_scene_mesh, "_append_object", side_effect=append):
        links = _local_materials(renderer, shared, images, **limits)
    assert len(links) == len(images)
    return written


def _solid(width, height, shade):
    return Image.new("RGBA", (width, height), (shade, 255 - shade, 7, 255))


class StageTextureLimitTest(unittest.TestCase):
    def test_the_stage_limits_follow_the_largest_sifac_stages(self):
        self.assertEqual((MAX_TEXTURE_EDGE, MAX_TEXTURE_BYTES), (4096, 128 << 20))

    def test_a_4096_edge_is_kept_and_4097_is_refused(self):
        for size in ((4096, 1), (1, 4096)):
            _check_dimensions(_solid(*size, 1))
        for size in ((4097, 1), (1, 4097), (0, 1)):
            with self.assertRaisesRegex(ValueError, "exceeds the supported dimensions"):
                _check_dimensions(_solid(*size, 1))
        # The st003 shape goes in at its exact size (RGBA32, no resampling).
        self.assertEqual(_materials([_solid(4096, 2048, 3)]), [4096 * 2048 * 4])
        with self.assertRaisesRegex(ValueError, "exceeds the supported dimensions"):
            _materials([_solid(4097, 1, 3)])

    def test_128_mib_of_decoded_textures_is_kept_and_more_is_refused(self):
        full = [_solid(4096, 4096, 10), _solid(4096, 4096, 20)]
        # A repeated texture is written once and counted once.
        self.assertEqual(_materials([*full, full[0]]), [64 << 20, 64 << 20])
        with self.assertRaisesRegex(ValueError, "Decoded stage textures exceed the supported size"):
            _materials([*full, _solid(1, 1, 30)])


class MemberPropTextureLimitTest(unittest.TestCase):
    """Hand accessories keep the former limits: 2048 edge and 64 MiB decoded."""

    LIMITS = {"max_edge": member_prop_hierarchy.MAX_PROP_TEXTURE_EDGE,
              "max_bytes": member_prop_hierarchy.MAX_PROP_TEXTURE_BYTES}

    def test_member_props_keep_their_own_limits(self):
        self.assertEqual((member_prop_hierarchy.MAX_PROP_TEXTURE_EDGE, member_prop_hierarchy.MAX_PROP_TEXTURE_BYTES),
                         (2048, 64 << 20))
        self.assertIs(prepare_member_prop.MAX_PROP_TEXTURE_EDGE, member_prop_hierarchy.MAX_PROP_TEXTURE_EDGE)
        self.assertNotIn("MAX_TEXTURE_EDGE", vars(prepare_member_prop))

    def test_2048_edge_is_kept_and_2049_is_refused(self):
        self.assertEqual(_materials([_solid(2048, 1, 1)], **self.LIMITS), [2048 * 4])
        for size in ((2049, 1), (1, 2049), (4096, 1)):
            with self.assertRaisesRegex(ValueError, "exceeds the supported dimensions"):
                _materials([_solid(*size, 1)], **self.LIMITS)

    def test_64_mib_of_decoded_textures_is_kept_and_more_is_refused(self):
        full = [_solid(2048, 2048, shade) for shade in (10, 20, 30, 40)]
        self.assertEqual(_materials(full, **self.LIMITS), [16 << 20] * 4)
        with self.assertRaisesRegex(ValueError, "Decoded stage textures exceed the supported size"):
            _materials([*full, _solid(1, 1, 50)], **self.LIMITS)

    def test_the_accessory_palette_passes_the_member_prop_limits(self):
        with mock.patch.object(member_prop_hierarchy, "_local_materials", side_effect=RuntimeError("stop")) as call:
            with self.assertRaisesRegex(RuntimeError, "stop"):
                member_prop_hierarchy._material_palette("renderer", "file", ["image"], ["name"], [None])
        self.assertEqual(call.call_args.kwargs, {"names": ["name"], "tints": [None], **self.LIMITS})


# --------------------------------------------------------------------------------------------------------------
# st003 / st014 / st015 with their original textures through prepare_stage (editor and standalone)
# --------------------------------------------------------------------------------------------------------------

_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_ST011 = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")
_SONG = os.environ.get("SIFAC_TEST_0540_SONG_DIR")
_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
_SKIN = os.environ.get("ELICHIKA_TEST_STAGE_SKIN_TEMPLATE")
_LASER = os.environ.get("SIFAC_TEST_LASER_TEXTURE")
# stage: (unique source textures, their decoded RGBA32 bytes, largest (width, height), skinned draws)
LARGE_STAGES = {"st003": (27, 68_764_928, (4096, 2048), 1),
                "st014": (29, 115_041_792, (2048, 2048), 2),
                "st015": (39, 71_438_080, (2048, 2048), 3)}


# Besides the source textures a stage bundle holds the white 1x1 of untextured materials and, with laser emitters,
# the decoded laserbeam1.btx (stage_laser_scene.add_laser_meshes).
WHITE = ((1, 1), sha256(b"\xff" * 4).digest())


def _stub_takes(stage, tracks, duration, take_options):
    return [], None


@unittest.skipUnless(_PACS and _ST011 and _SONG and _STOCK and _SKIN and _LASER and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_STAGE_PAC_DIR (the SIFAC stage PACs), ELICHIKA_TEST_ST011_INPUTS "
                     "(character_params.bin), SIFAC_TEST_0540_SONG_DIR (SIFAC live/0540 with timeline/ and score/), "
                     "SIFAC_TEST_LASER_TEXTURE (common/laserbeam1.btx), ELICHIKA_TEST_STAGE_BLEND_STOCK, "
                     "ELICHIKA_TEST_STAGE_SKIN_TEMPLATE and SIFAC_TOOLS_DIR.")
class LargeStageTextureTest(unittest.TestCase):
    """st003 (a 4096x2048 texture, 65.6 MiB decoded), st014 (109.7 MiB) and st015 (68.1 MiB) through prepare_stage on
    the 0540 song (its laser commands resolve on all three; the 0510 ones name an emitter st015 lacks) with the
    St011FlagSkinTest render-state options and skinned draws: every StageTexture of the editor and
    the standalone bundle is RGBA32 with one mip and holds the source pixels exactly.

    The source transform takes of st003 and st015 are refused before the textures are reached, for a reason that is
    not a size: their compiled transform curves need more keys than the motion payload's MAX_KEYS (st003 reads every
    source key since its 73103-key seagull take is within the original's per-channel limit). st014's takes compile
    (test_stage_take_engine_rules). So this test runs without time-varying takes and compiles no transform take;
    every other step, the textures included, is the unchanged song-level path."""

    @classmethod
    def setUpClass(cls):
        from webtools.core import sifac_native_laser, sifac_stage_source

        inputs, song, stock = Path(_ST011), Path(_SONG), Path(_STOCK)
        laser = sifac_native_laser.decode_texture(Path(_LASER).read_bytes())
        cls.laser = ((laser["width"], laser["height"]), sha256(laser["rgba"]).digest())
        cls.built = {}
        for name in LARGE_STAGES:
            pac = Path(_PACS) / f"{name}.pac"
            with TemporaryDirectory() as folder, mock.patch.object(sifac_0540_stage, "_transform_curves", _stub_takes):
                root = Path(folder)
                (root / "common").mkdir()
                (root / "common/character_params.bin").write_bytes((inputs / "character_params.bin").read_bytes())
                (root / "common/laserbeam1.btx").write_bytes(Path(_LASER).read_bytes())
                data, _, receipt = sifac_0540_stage.prepare_stage(
                    root, stock / "stage.unity3d", stock / "stage-shader.unity3d", stock / "stage-cube.unity3d",
                    stock / "laser-shader.unity3d", standalone_output=root / "standalone", stage_pac=pac,
                    stage_timeline_path=song / "timeline/scene_stage_0540_00.btlb",
                    score_path=song / "score/score_0540_00_mahoutukaihazime_ch1.scd", duration=5_313_601 / 48_000,
                    controller_palette=(6, 6),
                    skip_empty_laser_rig=True, source_render_states=True, source_draw_order=True,
                    byte_quantized_ramps=True, skinned_draws=True, skin_template=Path(_SKIN))
                standalone = (root / "standalone/stage.unity3d").read_bytes()
            source = {}
            for png in sifac_stage_source.load_native(pac, skinned_draws=True)["textures"]:
                with Image.open(BytesIO(png), formats=("PNG",)) as image:
                    rgba = image.convert("RGBA")
                    source[rgba.size, sha256(rgba.tobytes()).digest()] = rgba.size
            cls.built[name] = NS(source=source, receipt=receipt,
                                 bundles={"editor": cls.stage_textures(data), "standalone": cls.stage_textures(standalone)})

    @staticmethod
    def stage_textures(raw):
        rows = []
        for obj in UnityPy.load(raw).objects:
            if obj.type.name == "Texture2D" and obj.peek_name().startswith("StageTexture"):
                texture = obj.read()
                image = texture.image.convert("RGBA")
                rows.append(NS(format=int(texture.m_TextureFormat), mips=texture.m_MipCount,
                               data=len(texture.image_data), key=(image.size, sha256(image.tobytes()).digest())))
        return rows

    def test_the_source_textures_are_the_ones_the_limits_were_raised_for(self):
        for name, (count, total, largest, _) in LARGE_STAGES.items():
            source = self.built[name].source
            self.assertEqual(len(source), count, name)
            self.assertEqual(sum(width * height * 4 for width, height in source.values()), total, name)
            self.assertEqual(max(source.values()), largest, name)
            self.assertLessEqual(total, MAX_TEXTURE_BYTES, name)

    def test_both_bundles_hold_every_source_texture_exactly(self):
        for name in LARGE_STAGES:
            built = self.built[name]
            extras = {WHITE, self.laser} if built.receipt["laserEmitters"] else {WHITE}
            for target, rows in built.bundles.items():
                keys = {row.key for row in rows}
                self.assertLessEqual(set(built.source), keys, (name, target))
                self.assertLessEqual(keys - set(built.source), extras, (name, target))
                self.assertEqual(len(keys), len(rows), (name, target))
                self.assertLessEqual(sum(row.data for row in rows), MAX_TEXTURE_BYTES, (name, target))
                for row in rows:
                    (width, height), _ = row.key
                    self.assertEqual((row.format, row.mips, row.data), (4, 1, width * height * 4), (name, target))

    def test_the_skinned_draws_are_installed(self):
        for name, (*_, draws) in LARGE_STAGES.items():
            self.assertEqual(len(self.built[name].receipt["skinnedDraws"]), draws, name)


if __name__ == "__main__":
    unittest.main()
