"""Exercise complete authored face/mip input and an optional stock cross-CAB ABI."""

import os
from pathlib import Path
import unittest

import UnityPy
from UnityPy.enums import TextureFormat

from stage_cubemap import _layout, clone_rgba_cube, verify_rgba_cube


_TEMPLATE = os.environ.get("ELICHIKA_TEST_CUBEMAP_TEMPLATE")
_TARGET = os.environ.get("ELICHIKA_TEST_CUBEMAP_TARGET")


class NativeCubemapTests(unittest.TestCase):
    def test_complete_rgba_chain_and_block_compressed_stock_sizes(self):
        self.assertEqual(_layout(8, int(TextureFormat.RGBA32)), (4, 340))
        self.assertEqual(_layout(256, int(TextureFormat.ETC_RGB4)), (9, 43704))
        with self.assertRaisesRegex(ValueError, "power-of-two"):
            _layout(3, int(TextureFormat.RGBA32))
        with self.assertRaisesRegex(ValueError, "complete authored mip"):
            clone_rgba_cube(None, 8, bytes(2039), name="Base Only")

    @unittest.skipUnless(_TEMPLATE and _TARGET, "Set the original cubemap template and stage UnityFS fixtures.")
    def test_all_authored_faces_and_mips_round_trip_in_target_cab(self):
        template_env = UnityPy.load(Path(_TEMPLATE).read_bytes())
        template, = [obj for obj in template_env.objects if obj.type.name == "Cubemap"]
        donor_objects = {identity: obj.get_raw_data() for identity, obj in template.assets_file.objects.items()}
        stage_env = UnityPy.load(Path(_TARGET).read_bytes())
        target = next(file for file in stage_env.assets if file.name.endswith(".sharedAssets"))
        original = {identity: obj.get_raw_data() for identity, obj in target.objects.items()}
        side = 8
        levels = []
        for face in range(6):
            for mip in range(side.bit_length()):
                edge = side >> mip
                rows = bytes(value for y in range(edge) for x in range(edge)
                             for value in (face * 39 + 1, mip * 53 + 1, x * 15 + y, 255))
                levels.append(rows)
        payload = b"".join(levels)
        cube = clone_rgba_cube(template, side, payload, name="Authored Face and Mip Markers", target=target)
        reopened = UnityPy.load(stage_env.file.save(packer="lz4"))
        file = next(file for file in reopened.assets if file.name == target.name)
        verify_rgba_cube(file.objects[cube.path_id], side, payload)
        self.assertEqual({identity: file.objects[identity].get_raw_data() for identity in original}, original)
        self.assertEqual({identity: obj.get_raw_data() for identity, obj in template.assets_file.objects.items()}, donor_objects)
