"""Exact-neutral encoding and optional stock scene ABI regression."""

import os
from pathlib import Path
from struct import unpack
import unittest

from PIL import Image
import UnityPy

from stage_lightmap import _PIXEL, renderer_binding
from stage_scene_hierarchy import replace_hierarchy


_STOCK = os.environ.get("ELICHIKA_TEST_NEUTRAL_LIGHTMAP_STAGE")


class NeutralStageLightmapTests(unittest.TestCase):
    def test_half_float_alpha_and_stock_dldr_decode(self):
        r, g, b, alpha = unpack("<4e", _PIXEL)
        self.assertEqual((r * 2, g * 2, b * 2, alpha), (1., 1., 1., 1.))
        self.assertEqual(renderer_binding(7), {"m_LightmapIndex": 7,
                                               "m_LightmapTilingOffset": {"x": 1., "y": 1., "z": 0., "w": 0.}})

    @unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_NEUTRAL_LIGHTMAP_STAGE to the Android native stage template.")
    def test_only_authored_rig_uses_appended_map(self):
        raw = Path(_STOCK).read_bytes()
        source = UnityPy.load(raw)
        settings = next(obj for obj in source.objects if obj.type.name == "LightmapSettings")
        stock_render = next(obj for obj in source.objects if obj.type.name == "MeshRenderer")
        stock_map = settings.read().m_Lightmaps[0].m_Lightmap.deref()
        geometry = {"positions": [[0., 0., 0.], [.25, 0., 0.], [0., .3, 0.]], "triangles": [[0, 2, 1]],
                    "material": 0, "uv1": [[0., 0.], [.5, .7], [1., 1.]]}
        doc = {"nodes": [{"name": "AuthoredPanel", "parent": None, "submeshes": [geometry]}]}
        image = Image.new("RGBA", (1, 1), (170, 190, 210, 255))
        for enabled in (False, True):
            result, receipt = replace_hierarchy(raw, doc, [image], neutral_lightmap=enabled)
            env = UnityPy.load(result)
            updated = next(obj for obj in env.objects if obj.type.name == "LightmapSettings")
            before = settings.read_typetree()["m_Lightmaps"]
            after = updated.read_typetree()["m_Lightmaps"]
            self.assertEqual(after[:len(before)], before)
            self.assertEqual(len(after), len(before) + int(enabled))
            self.assertEqual(updated.read().m_Lightmaps[0].m_Lightmap.deref().get_raw_data(), stock_map.get_raw_data())
            originals, imports = ({}, {})
            for obj in env.objects:
                if obj.type.name == "MeshRenderer":
                    (originals if obj.path_id == stock_render.path_id else imports)[obj.path_id] = obj.read_typetree()
            self.assertEqual(originals[stock_render.path_id], stock_render.read_typetree())
            renderer, = imports.values()
            self.assertEqual(renderer["m_LightmapIndex"], receipt["neutralLightmap"] if enabled else 65535)
            if enabled:
                self.assertEqual(renderer["m_LightmapTilingOffset"], renderer_binding(len(before))["m_LightmapTilingOffset"])
