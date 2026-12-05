import errno
import hashlib
import json
from pathlib import Path
import os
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
IDENTITY = {"difficultyIds": [DIFFICULTY], "pickerStageId": 1000601}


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

    @patch("mv_song_pack.apply_delta")
    def test_reviewed_pack_must_match_the_actual_archive(self, mutate):
        create_pack(self.path)
        reviewed = packs.describe(self.path, include_sha256=True)
        self.assertEqual(reviewed["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        create_pack(self.path, targets=("standalone",))
        with self.assertRaisesRegex(packs.PackError, "has changed"):
            packs.install_package(self.root, self.path, expected_sha256=reviewed["sha256"])
        mutate.assert_not_called()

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
    @patch("mv_song_pack.validate_delta", return_value=IDENTITY)
    @patch("mv_song_pack.apply_delta", return_value={"inserted": 1})
    def test_installs_and_reuses_the_same_assets(self, mutate, validate, _):
        create_pack(self.path)
        self.assertEqual(packs.install_package(self.root, self.path)["filesAdded"], 5)
        self.assertTrue((self.root / MOTION).is_file())
        self.assertTrue((self.root / CHART).is_file())
        self.assertEqual(packs.install_package(self.root, self.path)["filesAdded"], 0)
        self.assertEqual(mutate.call_count, 4)
        self.assertEqual(validate.call_args.kwargs["live_id"], LIVE)

    @unittest.skipUnless(os.name == "posix", "The denial targets POSIX hard links.")
    @patch("mv_song_pack.validate_delta", return_value=IDENTITY)
    @patch("mv_song_pack.apply_delta", return_value={"inserted": 1})
    def test_install_publishes_files_when_hard_links_are_forbidden(self, _, __):
        create_pack(self.path)
        denied = PermissionError(errno.EACCES, "Android disallows hard links")
        with patch("os.link", side_effect=denied) as link:
            result = packs.install_package(self.root, self.path)
        self.assertEqual(result["filesAdded"], 4)
        self.assertTrue((self.root / CHART).is_file())
        self.assertEqual(len(list((self.root / "static").iterdir())), 3)
        link.assert_not_called()

    @patch("mv_song_pack.validate_delta", return_value=IDENTITY)
    @patch("mv_song_pack.apply_delta")
    def test_publish_never_replaces_an_asset_created_after_preflight(self, mutate, _):
        create_pack(self.path)
        chart = self.root / CHART
        existing = b"earlier asset"

        def preflight(*args, **kwargs):
            self.assertTrue(kwargs["dry_run"])
            chart.parent.mkdir(parents=True)
            chart.write_bytes(existing)

        mutate.side_effect = preflight
        with self.assertRaises(FileExistsError):
            packs.install_package(self.root, self.path)
        self.assertEqual(chart.read_bytes(), existing)
        mutate.assert_called_once()

    @unittest.skipUnless(os.name == "posix", "This test interrupts the exclusive rename.")
    @patch("mv_song_pack.validate_delta", return_value=IDENTITY)
    @patch("mv_song_pack.apply_delta", return_value={"inserted": 1})
    def test_retry_uses_the_verified_file_left_by_interrupted_publish(self, mutate, _):
        create_pack(self.path)
        rename = packs._rename_no_replace

        def interrupted(dir_fd, source, destination):
            if str(destination).startswith("static/"):
                raise PermissionError(errno.EACCES, "interrupted before remaining asset")
            rename(dir_fd, source, destination)

        with patch.object(packs, "_rename_no_replace", side_effect=interrupted):
            with self.assertRaises(PermissionError):
                packs.install_package(self.root, self.path)
        self.assertTrue((self.root / CHART).is_file())
        self.assertEqual(mutate.call_count, 1)
        self.assertTrue(mutate.call_args.kwargs["dry_run"])
        result = packs.install_package(self.root, self.path)
        self.assertEqual(result["filesAdded"], 3)
        self.assertFalse(mutate.call_args.kwargs.get("dry_run", False))

    @patch("mv_song_pack.validate_delta", return_value=IDENTITY)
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
