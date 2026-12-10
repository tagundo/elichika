"""Verify a native authored test accessory on a copy of the private Android fixture."""

from io import BytesIO
import os
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from original_before_mod_fixture import digest
from prepare_member_prop import _digest, _json_bytes, prepare, stock_socket
from register_android_member_prop import register
from test_prepare_member_prop import _AVATAR, _FIXTURE, _MEMBER, _SOCKET, _TEMPLATE, _skin_fixture


_PRIVATE = os.environ.get("ELICHIKA_TEST_PRIVATE_MV_FIXTURE")


class AndroidMemberPropRegistrationTests(unittest.TestCase):
    @unittest.skipUnless(_PRIVATE and _TEMPLATE and _MEMBER, "Private Android MV fixture and stock ABI templates are required.")
    def test_exact_authored_geometry_is_in_native_plan_and_other_catalogs_stay_unchanged(self):
        prop = Path(_TEMPLATE).read_bytes()
        member = Path(_MEMBER).read_bytes()
        rest, _ = stock_socket(member, _AVATAR, _SOCKET)
        profile = {**_FIXTURE, "stockPropSha256": _digest(prop), "stockMemberSha256": _digest(member),
                   "socketRestSha256": rest["socketRestSha256"]}
        png = BytesIO()
        Image.new("RGBA", (4, 4), (31, 194, 42, 255)).save(png, format="PNG")
        model = {"hierarchy": _skin_fixture(), "textures": [png.getvalue()],
                 "propSource": {"sha256": profile["sourceSha256"], "textureSha256": {}},
                 "dynamics": {"groups": [], "unmappedBones": []},
                 "coverage": {"unresolvedDiffuseTextures": [], "dynamicsApplied": False}}
        raw, coverage = prepare(prop, member, profile, model)
        source = Path(_PRIVATE)
        original = source / "assets/db/gl"
        before = {path: digest(path) for path in original.glob("*.db")}
        with TemporaryDirectory() as temporary:
            fixture = Path(temporary) / "fixture"
            catalogs = fixture / "assets/db/gl"
            copytree(original, catalogs)
            (fixture / "registration.json").write_bytes((source / "registration.json").read_bytes())
            prepared = Path(temporary) / "prepared"
            prepared.mkdir()
            (prepared / "member-prop.unity3d").write_bytes(raw)
            (prepared / "coverage.json").write_bytes(_json_bytes(coverage))
            receipt = register(fixture, prepared, profile, 1202803, "zd")
            self.assertEqual(receipt["coverage"]["nativeBundleSha256"], _digest(raw))
            self.assertEqual(receipt["draws"][0]["renderer"], "SkinnedMeshRenderer")
            self.assertEqual(receipt["draws"][0]["skinBones"], ["Handle", "Indicator"])
            self.assertEqual(receipt["draws"][0]["materials"][0]["name"], "Authored Marker")
            self.assertEqual(receipt["draws"][0]["materials"][0]["diffuseSha256"], _digest(bytes((31, 194, 42, 255)) * 16))
            self.assertTrue(receipt["donorUnchanged"])
            self.assertTrue(receipt["otherCatalogsUnchanged"])
            self.assertTrue(receipt["nativePackVerified"])
            self.assertEqual((fixture / "android-member-prop-verification.json").read_bytes(), _json_bytes(receipt) + b"\n")
            self.assertEqual(register(fixture, prepared, profile, 1202803, "zd"), receipt)
            self.assertEqual({path: digest(path) for path in before}, before)
            for path in catalogs.glob("asset_i_*.db"):
                self.assertEqual(digest(path), before[original / path.name])
