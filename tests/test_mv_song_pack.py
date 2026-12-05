import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import mv_song_pack as packs


LIVE = 93000
ASSET = 9300001
DIFFICULTY = 93000301
CHART = f"assets/stages/{DIFFICULTY}.json"
MOTION = f"native-stage-motion/{ASSET}.bin"


def encode(value):
    return json.dumps(value).encode("utf-8")


def descriptor(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def create_pack(path, *, targets=("editor", "standalone"), extra=None, corrupt=False):
    chart = encode({"live_difficulty_id": DIFFICULTY})
    motion = b"MVSTG04\0" + ASSET.to_bytes(4, "little")
    catalog = encode({"mock": True})
    profiles = {}
    members = {}
    for target in targets:
        assets = {CHART: chart}
        for index in range(3):
            assets[f"static/mvstudio_{index:016x}_{index:012x}"] = f"pack {index}".encode()
        if target == "editor":
            assets[MOTION] = motion
        files = {key: descriptor(value) for key, value in assets.items()}
        profiles[target] = {"files": files, "catalog": descriptor(catalog)}
        members[f"catalog/{target}.json"] = catalog
        members.update({"payload/" + files[key]["sha256"]: value for key, value in assets.items()})
    members["manifest.json"] = encode({"schema": packs.SCHEMA, "name": "Nico", "liveId": LIVE,
                                       "assetId": ASSET, "region": "gl", "nativeAssetPlatform": "android",
                                       "targets": profiles})
    if extra:
        members[extra] = b"unexpected"
    if corrupt:
        members["payload/" + descriptor(chart)["sha256"]] = b"X" * len(chart)
    with ZipFile(path, "w") as archive:
        for name, value in members.items():
            archive.writestr(name, value)


class SongPackTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "song.zip"

    def test_recognizes_package_and_reports_both_targets(self):
        create_pack(self.path)
        self.assertTrue(packs.is_song_pack(self.path))
        self.assertEqual(packs.describe(self.path), {"name": "Nico", "liveId": LIVE, "assetId": ASSET,
            "region": "gl", "platform": "android", "targets": ("editor", "standalone")})

    def test_archive_rejects_unexpected_files_and_case_collisions(self):
        for entry in ("../outside", "install.py", "MANIFEST.JSON"):
            with self.subTest(entry=entry):
                create_pack(self.path, extra=entry)
                with self.assertRaises(packs.PackError):
                    packs.describe(self.path)

    def test_install_uses_editor_only_when_bridge_supports_the_package(self):
        create_pack(self.path)
        with packs._archive(self.path) as archive:
            pack = packs._read_package(archive)
            for revision, expected in ((0, "standalone"), (3, "standalone"), (4, "editor")):
                with self.subTest(revision=revision), patch.object(packs, "_editor_version", return_value=revision):
                    self.assertEqual(packs._selected_target(self.root, archive, pack, None), expected)
        create_pack(self.path, targets=("editor",))
        with patch.object(packs, "_editor_version", return_value=0), self.assertRaises(packs.PackError):
            packs.install_package(self.root, self.path)

    @patch("mv_song_pack._editor_version", return_value=4)
    @patch("mv_song_pack.validate_delta")
    @patch("mv_song_pack.apply_delta", return_value={"inserted": 1})
    def test_installs_and_reuses_the_same_assets(self, mutate, validate, _):
        create_pack(self.path)
        self.assertEqual(packs.install_package(self.root, self.path)["filesAdded"], 5)
        self.assertTrue((self.root / MOTION).is_file())
        self.assertTrue((self.root / CHART).is_file())
        self.assertEqual(packs.install_package(self.root, self.path)["filesAdded"], 0)
        self.assertEqual(mutate.call_count, 4)
        self.assertEqual(validate.call_args.kwargs["live_id"], LIVE)

    @patch("mv_song_pack.validate_delta")
    @patch("mv_song_pack.apply_delta")
    def test_payload_hash_failure_does_not_publish_files_or_catalogs(self, mutate, _):
        create_pack(self.path, corrupt=True)
        with self.assertRaisesRegex(packs.PackError, "hash check"):
            packs.install_package(self.root, self.path)
        self.assertFalse((self.root / "static").exists())
        self.assertFalse((self.root / CHART).exists())
        mutate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
