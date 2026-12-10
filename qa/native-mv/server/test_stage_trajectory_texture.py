"""Check bit-exact authored trajectory data packing and a stock UnityFS round trip."""

import os
from pathlib import Path
from struct import pack
import unittest

import numpy as np
import UnityPy

from stage_trajectory_texture import _payload, append_trajectory_texture


_STOCK = os.environ.get("ELICHIKA_TEST_TRAJECTORY_STAGE")
_ROWS = [
    [(10., -2.5, .25, 0.), (2.**-24, 1.75, 2.**23, -0.), (7., -8., 9., -2.)],
    [(3.5, -1., .125, .0625), (-6.5, 4.25, .75, 2.), (0., -0., 1024., .875)],
]
_PIXELS = b"".join(pack("<4f", *pixel) for row in _ROWS for pixel in row)


class StageTrajectoryTextureTests(unittest.TestCase):
    def test_serializes_rows_in_native_little_endian_rgba_order(self):
        samples = np.asarray(_ROWS, dtype=">f4")
        self.assertEqual(_payload(samples), (3, 2, _PIXELS))
        self.assertEqual(_payload(np.asfortranarray(samples)), (3, 2, _PIXELS))

    def test_rejects_non_float32_malformed_and_nonfinite_samples(self):
        with self.assertRaisesRegex(ValueError, "float32"):
            _payload(np.asarray(_ROWS, dtype=np.float64))
        with self.assertRaisesRegex(ValueError, "float32"):
            _payload(np.empty((3, 2, 3), dtype=np.float32))
        with self.assertRaisesRegex(ValueError, "dimensions"):
            _payload(np.empty((0, 1, 4), dtype=np.float32))
        for invalid in (np.nan, np.inf, -np.inf):
            data = np.asarray(_ROWS, dtype=np.float32)
            data[0, 0, 3] = invalid
            with self.assertRaisesRegex(ValueError, "finite"):
                _payload(data)

    @unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_TRAJECTORY_STAGE to an authorized stock Android stage bundle.")
    def test_stock_unityfs_round_trip_preserves_metadata_and_every_float_bit(self):
        env = UnityPy.load(Path(_STOCK).read_bytes())
        donor = next(obj for obj in env.objects if obj.type.name == "Texture2D")
        original = donor.get_raw_data()
        blank = (0., 0., 0., 0.)
        rows = [row + [blank] * 157 for row in _ROWS]
        rows.append([blank] * 159 + [(15.75, -773.5, 7., 1.)])
        expected_pixels = b"".join(pack("<4f", *pixel) for row in rows for pixel in row)
        texture = append_trajectory_texture(donor, np.asarray(rows, dtype=np.float32), name="Authored Trajectory")
        self.assertNotEqual(donor.path_id, texture.path_id)
        reopened = UnityPy.load(env.file.save(packer="lz4"))
        file = next(file for file in reopened.assets if file.name == donor.assets_file.name)
        saved = file.objects[texture.path_id]
        self.assertEqual(file.objects[donor.path_id].get_raw_data(), original)
        data = saved.read_typetree()
        expected = {"m_Name": "Authored Trajectory", "m_Width": 160, "m_Height": 3, "m_CompleteImageSize": 7680,
                    "m_TextureFormat": 20, "m_ForcedFallbackFormat": 20, "m_DownscaleFallback": False,
                    "m_MipCount": 1, "m_ImageCount": 1, "m_TextureDimension": 2, "m_ColorSpace": 0,
                    "m_IsReadable": False, "m_StreamingMipmaps": False, "m_LightmapFormat": 0}
        self.assertEqual({key: data[key] for key in expected}, expected)
        self.assertEqual(data["m_TextureSettings"], {"m_FilterMode": 0, "m_Aniso": 1, "m_MipBias": 0.,
                                                     "m_WrapU": 1, "m_WrapV": 1, "m_WrapW": 1})
        self.assertEqual(data["m_StreamData"], {"offset": 0, "size": 0, "path": ""})
        self.assertEqual(saved.read().get_image_data(), expected_pixels)
        np.testing.assert_array_equal(np.frombuffer(data["image data"], dtype="<f4").reshape(3, 160, 4), rows)
