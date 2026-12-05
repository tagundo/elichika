"""Test private Android hand prop fixture preparation with an authored accessory."""

import argparse
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from prepare_member_prop import _PROFILE, _digest, _prepare, _profile, prepare, stock_socket
from test_member_prop_hierarchy import _GRIP, _MEMBER, _SOCKET, _TEMPLATE, _skin_fixture


_AVATAR = os.environ.get("ELICHIKA_TEST_MEMBER_MODEL_AVATAR", "ch0009_co0012_bodyAvatar")
_FIXTURE = {
    "schema": _PROFILE, "sourceSha256": _digest(b"authored hand prop"), "textureSha256": {}, "dynamicsSha256": None,
    "stockPropSha256": _digest(b"fixture stock prop"), "stockMemberSha256": _digest(b"fixture stock member"),
    "avatar": _AVATAR, "member": 1, "socket": _SOCKET, "socketRestSha256": _digest(b"fixture rest"), "grip": _GRIP,
}


class PrivateMemberPropTests(unittest.TestCase):
    def test_profile_rejects_unpinned_source_and_stock_inputs(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            path.write_text(json.dumps(_FIXTURE))
            self.assertEqual(_profile(path), _FIXTURE)
            profile = {**_FIXTURE, "stockPropSha256": "", "dynamicsSha256": None}
            path.write_text(json.dumps(profile))
            with self.assertRaisesRegex(ValueError, "required SHA-256"):
                _profile(path)

    @unittest.skipUnless(_TEMPLATE and _MEMBER, "Stock Android prop and member model ABI templates are required.")
    def test_private_cli_prepares_authored_geometry_and_rejects_different_rest(self):
        prop = Path(_TEMPLATE).read_bytes()
        member = Path(_MEMBER).read_bytes()
        rest, _ = stock_socket(member, _AVATAR, _SOCKET)
        profile = {**_FIXTURE, "stockPropSha256": _digest(prop), "stockMemberSha256": _digest(member),
                   "socketRestSha256": rest["socketRestSha256"]}
        image = BytesIO()
        Image.new("RGBA", (4, 4), (31, 194, 42, 255)).save(image, format="PNG")
        model = {"hierarchy": _skin_fixture(), "textures": [image.getvalue()],
                 "propSource": {"sha256": profile["sourceSha256"], "textureSha256": {}},
                 "dynamics": {"groups": [], "unmappedBones": []},
                 "coverage": {"unresolvedDiffuseTextures": [], "dynamicsApplied": False}}
        altered = {**profile, "socketRestSha256": "0" * 64}
        with self.assertRaisesRegex(ValueError, "rest rig differs"):
            prepare(prop, member, altered, deepcopy(model))
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "authored.bmarc"
            source.write_bytes(b"authored hand prop")
            profile_path = root / "profile.json"
            profile_path.write_text(json.dumps(profile))
            out = root / "private"
            args = argparse.Namespace(profile=profile_path, stock_prop=Path(_TEMPLATE), stock_member=Path(_MEMBER),
                                      source_root=root, source=source, dynamics=None, texture_root=None, output_dir=out)
            with patch.dict(os.environ), patch("webtools.core.sifac_native_prop.load_accessory", return_value=model) as load:
                _prepare(args)
                self.assertEqual(load.call_args.kwargs["expected_sha256"], profile["sourceSha256"])
            bundle = out / "member-prop.unity3d"
            receipt = json.loads((out / "coverage.json").read_bytes())
            self.assertEqual(out.stat().st_mode & 0o777, 0o700)
            self.assertEqual(bundle.stat().st_mode & 0o777, 0o600)
            self.assertEqual(receipt["nativeBundleSha256"], _digest(bundle.read_bytes()))
            self.assertEqual(receipt["binding"]["skinnedDraws"], 1)
            self.assertFalse(receipt["runtimeSupport"]["sourceDynamics"])
            self.assertFalse(receipt["runtimeSupport"]["sourceMaterialShaders"])
            self.assertNotIn(str(root), json.dumps(receipt))
