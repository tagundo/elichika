"""Stage UVs stay float32 end to end (r21 G13, stage_scene_mesh.UV_FLOAT32_RULE): the source UVs are real data at any
magnitude (st005 Trus_mesh uv0 up to about 5.8e12, st002 wall uv1 up to about 6.7e4), so a stage mesh stores every UV
channel as float32 and does not clamp or refuse a finite value."""

import os
from pathlib import Path
import unittest

import numpy as np
from PIL import Image
import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

from stage_scene_mesh import MAX_ATTRIBUTE, UV_FLOAT32_RULE, _submeshes, float32_uv_channels


def row(offset, fmt, dimension, stream=0):
    return {"stream": stream, "offset": offset, "format": fmt, "dimension": dimension}


# The stock Android stage template (stage.unity3d mesh 'ground'): normals carry 0x30 in the dimension byte.
STOCK = [row(0, 0, 3), row(12, 1, 52), row(20, 1, 4), row(28, 2, 4), row(32, 1, 2), row(36, 0, 2), row(44, 1, 2),
         *[row(0, 0, 0)] * 7]
TRUS_UV = 5.77e12
WALL_UV1 = 67038.9


def triangle(**attributes):
    return {"positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]], **attributes}


class Float32UvChannelTests(unittest.TestCase):
    def test_the_stock_layout_stores_every_uv_as_float32(self):
        out = float32_uv_channels(STOCK)
        self.assertEqual(out[:7], [row(0, 0, 3), row(12, 1, 52), row(20, 1, 4), row(28, 2, 4), row(32, 0, 2),
                                   row(40, 0, 2), row(48, 0, 2)])
        self.assertEqual(out[7:], STOCK[7:])
        self.assertEqual(STOCK[4], row(32, 1, 2))  # the template rows are not modified
        self.assertEqual(float32_uv_channels(out), out)

    def test_a_layout_that_is_not_one_packed_stream_is_refused(self):
        for rows in ([*STOCK[:5], row(36, 0, 2, stream=1), *STOCK[6:]],
                     [*STOCK[:5], row(40, 0, 2), *STOCK[6:]],
                     [*STOCK[:5], row(36, 3, 2), *STOCK[6:]]):
            with self.assertRaisesRegex(ValueError, "not one stream packed in channel order"):
                float32_uv_channels(rows)

    def test_uv_values_take_any_finite_float32_and_other_attributes_keep_the_bound(self):
        slots = [{}]
        geometry = {"submeshes": [triangle(uv0=[[TRUS_UV, -TRUS_UV], [0, 0], [1, 1]],
                                           uv1=[[WALL_UV1, 0], [0, 0], [0, 0]])]}
        (attributes, _), = _submeshes(geometry, slots, uv_float32=True)[0]
        self.assertEqual(attributes["uv0"][0].tolist(), [TRUS_UV, -TRUS_UV])
        with self.assertRaisesRegex(ValueError, "invalid vertex attribute"):
            _submeshes(geometry, slots)  # the previous bound (|v| <= 10000) without uv_float32
        for bad in (triangle(uv0=[[1e39, 0], [0, 0], [0, 0]]), triangle(uv2=[[float("nan"), 0], [0, 0], [0, 0]]),
                    triangle(normals=[[MAX_ATTRIBUTE + 1, 0, 0], [0, 1, 0], [0, 1, 0]]),
                    triangle(positions=[[MAX_ATTRIBUTE + 1, 0, 0], [1, 0, 0], [0, 1, 0]])):
            with self.assertRaisesRegex(ValueError, "invalid vertex attribute"):
                _submeshes({"submeshes": [bad]}, slots, uv_float32=True)
        self.assertIn("float32 end to end", UV_FLOAT32_RULE)


_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")


@unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_STAGE_BLEND_STOCK to a folder with the Android stage.unity3d template.")
class StockStageUvTests(unittest.TestCase):
    """replace_hierarchy writes the stage geometry with float32 UVs: the source values read back bit-exact."""

    def test_trus_and_wall_uvs_round_trip_exactly(self):
        from stage_scene_hierarchy import replace_hierarchy

        uv0 = [[TRUS_UV, 0.125], [-TRUS_UV, 1 / 3], [0.5, 2049.0009765625]]
        uv1 = [[WALL_UV1, -WALL_UV1], [0, 0], [1, 1]]
        uv2 = [[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]
        document = {"nodes": [{"name": "Root", "parent": None,
                               "submeshes": [{**triangle(uv0=uv0, uv1=uv1, uv2=uv2), "material": 0}]}],
                    "materials": [{"name": "trus_mt", "texture": 0, "color": [1., 1., 1., 1.]}]}
        raw, receipt = replace_hierarchy((Path(_STOCK) / "stage.unity3d").read_bytes(), document,
                                         [Image.new("RGBA", (4, 4), (200, 100, 50, 255))])
        self.assertNotIn("deviceChecks", receipt)
        meshes = [obj.read() for obj in UnityPy.load(raw).objects
                  if obj.type.name == "Mesh" and obj.peek_name() == "Root"]
        mesh, = meshes
        channels = [(c.stream, c.offset, c.format, c.dimension & 15) for c in mesh.m_VertexData.m_Channels][:7]
        self.assertEqual(channels, [(0, 0, 0, 3), (0, 12, 1, 4), (0, 20, 1, 4), (0, 28, 2, 4), (0, 32, 0, 2),
                                    (0, 40, 0, 2), (0, 48, 0, 2)])
        handler = MeshHandler(mesh)
        handler.process()
        for name, expected in (("m_UV0", uv0), ("m_UV1", uv1), ("m_UV2", uv2)):
            got = np.asarray(getattr(handler, name), dtype=np.float32)
            self.assertEqual(got.tobytes(), np.asarray(expected, dtype=np.float32).tobytes(), name)


if __name__ == "__main__":
    unittest.main()
