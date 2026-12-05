"""Verify source atlas pixels and sampler binding through a stock UnityFS bundle."""

from io import BytesIO
import os
from pathlib import Path
from struct import unpack_from
import unittest

from PIL import Image
import UnityPy

from stage_particle_atlas import bind_particle_atlas
from stage_scene_hierarchy import replace_hierarchy


_STOCK = os.environ.get("ELICHIKA_TEST_PARTICLE_ATLAS_STAGE")
_SOURCE = os.environ.get("ELICHIKA_TEST_PARTICLE_ATLAS_BTX")
_SAMPLER = {"filter_mode": 1, "wrap_u": 0, "wrap_v": 0, "color_space": 0}


def _materials(environment):
    return {obj.read().m_Name: obj for obj in environment.objects if obj.type.name == "Material"}


def _main(material):
    return dict(material.read_typetree()["m_SavedProperties"]["m_TexEnvs"])["_MainTex"]["m_Texture"]


class NativeParticleAtlasTests(unittest.TestCase):
    def test_requires_explicit_supported_sampler_values(self):
        with self.assertRaisesRegex(ValueError, "base-level"):
            bind_particle_atlas(None, **{**_SAMPLER, "filter_mode": 2})
        with self.assertRaisesRegex(ValueError, "base-level"):
            bind_particle_atlas(None, **{**_SAMPLER, "color_space": True})

    def _round_trip(self, width, height, top_first):
        part = {"positions": [[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]],
                "triangles": [[0, 2, 1]], "material": 0}
        names = ("ParticleSamplerTarget", "OtherMaterial")
        document = {"nodes": [{"name": "Authored", "parent": None, "submeshes": [part]}],
                    "materials": [{"name": name, "texture": 0} for name in names]}
        png = BytesIO()
        with Image.frombytes("RGBA", (width, height), top_first) as image:
            image.save(png, format="PNG")
        png.seek(0)
        with Image.open(png) as image:
            raw, _ = replace_hierarchy(Path(_STOCK).read_bytes(), document, [image])
        environment = UnityPy.load(raw)
        materials = _materials(environment)
        selected, other = (materials[name] for name in names)
        reference = _main(other)
        self.assertEqual(_main(selected), reference)
        donor = other.assets_file.objects[reference["m_PathID"]]
        donor_bytes = donor.get_raw_data()
        native = b"".join(top_first[y * width * 4:(y + 1) * width * 4] for y in range(height - 1, -1, -1))
        self.assertNotEqual(native, top_first)
        self.assertEqual(donor.read().get_image_data(), native)

        atlas = bind_particle_atlas(selected, **_SAMPLER)
        reopened = UnityPy.load(environment.file.save(packer="lz4"))
        selected, other = (_materials(reopened)[name] for name in names)
        self.assertEqual(_main(selected), {"m_FileID": 0, "m_PathID": atlas.path_id})
        self.assertEqual(_main(other), reference)
        self.assertEqual(other.assets_file.objects[donor.path_id].get_raw_data(), donor_bytes)
        texture = selected.assets_file.objects[atlas.path_id]
        data = texture.read_typetree()
        self.assertEqual((data["m_Width"], data["m_Height"], data["m_MipCount"], data["m_ColorSpace"],
                          data["m_TextureFormat"], data["m_StreamingMipmaps"]), (width, height, 1, 0, 4, False))
        sampling = data["m_TextureSettings"]
        self.assertEqual([sampling[name] for name in ("m_FilterMode", "m_WrapU", "m_WrapV", "m_Aniso", "m_MipBias")],
                         [1, 0, 0, 1, 0.])
        self.assertEqual(texture.read().get_image_data(), native)

    @unittest.skipUnless(_STOCK, "Set ELICHIKA_TEST_PARTICLE_ATLAS_STAGE to the authorized stock stage.")
    def test_authored_nonsquare_rgba_atlas_reverses_rows_once(self):
        self._round_trip(3, 2, bytes(range(24)))

    @unittest.skipUnless(_STOCK and _SOURCE, "Set the authorized stock stage and source BTX fixture paths.")
    def test_original_bc7_atlas_base_mip_matches_independent_decoder(self):
        from webtools.core.sifac_stage_source import decoder_modules

        raw = Path(_SOURCE).read_bytes()
        _, _, decoder, _ = decoder_modules()
        atlas = decoder.decode_btx(raw)
        self.assertEqual((atlas.name, atlas.width, atlas.height, raw[18] + 1),
                         ("ef_00_kamihubuki01_alp", 256, 256, 4))
        offset, = unpack_from("<I", raw, 24)
        with Image.frombytes("RGBA", (atlas.width, atlas.height), raw[offset:offset + 65536], "bcn", (7, "BC7")) as bc7:
            self.assertEqual(atlas.rgba, bc7.tobytes())
        self._round_trip(atlas.width, atlas.height, atlas.rgba)
