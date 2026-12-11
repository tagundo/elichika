import errno
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import os
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import mv_song_pack as packs
import mv_song_stage_review


LIVE = 93000
ASSET = 9300001
DIFFICULTY = 93000301
CHART = f"assets/stages/{DIFFICULTY}.json"
MOTION = f"native-stage-motion/{ASSET}.bin"
EDITOR_MOTION = b"MVSTG04\0" + ASSET.to_bytes(4, "little")
IDENTITY = {"difficultyIds": [DIFFICULTY], "pickerStageId": 1000601}


def encode(value):
    return json.dumps(value).encode("utf-8")


def descriptor(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def create_pack(path, *, targets=("editor", "standalone"), extra=None, corrupt=False, predecessors=None,
                editor_motion=EDITOR_MOTION, stage_review=None, requires=None):
    chart = encode({"live_difficulty_id": DIFFICULTY})
    catalog = encode({"mock": True})
    profiles = {}
    members = {}
    for target in targets:
        assets = {CHART: chart}
        for index in range(3):
            assets[f"static/mvstudio_{index:016x}_{index:012x}"] = f"pack {index}".encode()
        if target == "editor":
            assets[MOTION] = editor_motion
        files = {key: descriptor(value) for key, value in assets.items()}
        profiles[target] = {"files": files, "catalog": descriptor(catalog)}
        if requires is not None:
            profiles[target]["requires"] = requires
        members[f"catalog/{target}.json"] = catalog
        members.update({"payload/" + files[key]["sha256"]: value for key, value in assets.items()})
        previous = (predecessors or {}).get(target, ())
        if len(previous) == 1:
            profiles[target]["replaces"] = descriptor(previous[0])
            members[f"catalog/{target}.previous.json"] = previous[0]
        elif previous:
            profiles[target]["replaces"] = [descriptor(value) for value in previous]
            members.update({f"catalog/{target}.previous.{descriptor(value)['sha256']}.json": value for value in previous})
    members["manifest.json"] = encode({"schema": packs.SCHEMA, "name": "Nico", "liveId": LIVE,
                                       "assetId": ASSET, "region": "gl", "nativeAssetPlatform": "android",
                                       "targets": profiles, **({"stageReview": stage_review} if stage_review else {})})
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

    def test_stage_review_only_surfaces_for_the_exact_installed_bundles(self):
        names = {key: f"mvstudio_{index:016x}_{index:012x}"
                 for index, key in enumerate(("stagePack", "timelinePack"))}
        review = {"schema": 1, "stage": "st013", **names, "effects": [
            {"id": "front-stars", "name": "Stars", "kind": "monitor", "start": 59.05, "end": 74.05,
             "state": "bound", "checkpoints": [{"time": 66.8, "label": "Monitor overlap", "evidence": "gles3"}]}
        ]}
        create_pack(self.path, targets=("standalone",), stage_review={"standalone": review})
        digest = descriptor(encode({"mock": True}))["sha256"]
        installed = mv_song_stage_review.read_installed
        with patch.object(packs, "apply_delta"), patch.object(packs, "validate_delta") as validate:
            validate.return_value = {**IDENTITY, "stageReviewPacks": {**names, "stagePack": names["timelinePack"]}}
            with self.assertRaisesRegex(packs.PackError, "does not match"):
                packs.install_package(self.root, self.path, target="standalone")
            validate.return_value["stageReviewPacks"] = names.copy()
            first = packs.install_package(self.root, self.path, target="standalone")
            sidecar = self.root / mv_song_stage_review.relative_path(ASSET, digest)
            original_mtime = sidecar.stat().st_mtime_ns
            second = packs.install_package(self.root, self.path, target="standalone")
        self.assertEqual((first["filesAdded"], second["filesAdded"]), (4, 0))
        self.assertEqual(sidecar.stat().st_mtime_ns, original_mtime)
        with patch.object(mv_song_stage_review, "installed_catalog_digest", return_value=digest):
            self.assertEqual(installed(self.root, LIVE, ASSET, names["stagePack"], names["timelinePack"]), review)
            self.assertIsNone(installed(self.root, LIVE, ASSET, names["timelinePack"], names["stagePack"]))
        with patch.object(mv_song_stage_review, "installed_catalog_digest", return_value="a" * 64):
            self.assertIsNone(installed(self.root, LIVE, ASSET, names["stagePack"], names["timelinePack"]))

    def test_archive_rejects_unexpected_files_and_case_collisions(self):
        for entry in ("../outside", "install.py", "MANIFEST.JSON"):
            with self.subTest(entry=entry):
                create_pack(self.path, extra=entry)
                with self.assertRaises(packs.PackError):
                    packs.describe(self.path)

    def test_target_requirements_need_a_known_installer_capability(self):
        create_pack(self.path, requires=["retired-costume-repair/1"])
        self.assertEqual(packs.describe(self.path)["targets"], ("editor", "standalone"))
        create_pack(self.path, requires=["retired-costume-repair/2"])
        with self.assertRaisesRegex(packs.PackError, "needs a newer Elichika"):
            packs.describe(self.path)
        for requires in ([], "retired-costume-repair/1", [1], ["retired-costume-repair/1"] * 2):
            with self.subTest(requires=requires):
                create_pack(self.path, requires=requires)
                with self.assertRaisesRegex(packs.PackError, "target is incomplete"):
                    packs.describe(self.path)

    def test_chartless_aliases_require_standalone_and_cannot_claim_the_chart_file(self):
        create_pack(self.path)
        aliases = [93000101, 93000201]
        validated = {**IDENTITY, "difficultyIds": [DIFFICULTY, *aliases], "chartlessDifficultyIds": aliases}
        with packs._archive(self.path) as archive, patch.object(packs, "validate_delta", return_value=validated):
            package = packs._read_package(archive)
            with self.assertRaisesRegex(packs.PackError, "standalone target"):
                packs._catalog(archive, package, "editor", package.profiles["editor"])
            standalone = package.profiles["standalone"]
            packs._catalog(archive, package, "standalone", standalone)
            with self.assertRaisesRegex(packs.PackError, "lacks its installed chart"):
                packs._catalog(archive, replace(package, stage_id=aliases[0]), "standalone", standalone)

    @patch("mv_song_pack.validate_delta", return_value=IDENTITY)
    def test_reads_single_and_alternate_predecessor_archive_members(self, _):
        first, second = (encode({"revision": version}) for version in (1, 2))
        for previous in ((first,), (first, second)):
            with self.subTest(count=len(previous)):
                create_pack(self.path, predecessors={"standalone": previous})
                with packs._archive(self.path) as archive:
                    package = packs._read_package(archive)
                    _, scope, _ = packs._catalog(archive, package, "standalone", package.profiles["standalone"])
                    if len(previous) == 1:
                        self.assertEqual(scope["previous"], json.loads(first))
                        self.assertEqual(scope["previous_sha256"], descriptor(first)["sha256"])
                    else:
                        self.assertEqual(scope["predecessors"],
                                         {descriptor(body)["sha256"]: json.loads(body) for body in previous})
        create_pack(self.path, predecessors={"standalone": (first, first)})
        with self.assertRaisesRegex(packs.PackError, "repeats a previous catalog"):
            packs.describe(self.path)

    def test_profile_selection_keeps_the_receipted_standalone_install(self):
        first, second, other = (encode({"base": name}) for name in ("r1", "r2", "editor"))
        create_pack(self.path, predecessors={"editor": (other,), "standalone": (first, second)})
        master = self.root / "assets/db/gl/masterdata.db"
        master.parent.mkdir(parents=True)
        with sqlite3.connect(master) as connection:
            connection.execute("CREATE TABLE _elichika_mv_song_pack_receipt (live_id INTEGER PRIMARY KEY, digest TEXT NOT NULL)")
            connection.execute("INSERT INTO _elichika_mv_song_pack_receipt VALUES (?,?)", (LIVE, descriptor(second)["sha256"]))
        with packs._archive(self.path) as archive, patch.object(packs, "_editor_version", return_value=4):
            package = packs._read_package(archive)
            self.assertEqual(packs._selected_target(self.root, archive, package, None), "standalone")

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

    def test_v5_motion_requires_the_new_editor_bridge(self):
        create_pack(self.path, editor_motion=b"MVSTG05\0" + ASSET.to_bytes(4, "little"))
        with packs._archive(self.path) as archive:
            pack = packs._read_package(archive)
            with patch.object(packs, "_editor_version", return_value=4):
                self.assertEqual(packs._selected_target(self.root, archive, pack, None), "standalone")
                with self.assertRaisesRegex(packs.PackError, "stage motion version 5"):
                    packs._selected_target(self.root, archive, pack, "editor")
            with patch.object(packs, "_editor_version", return_value=5):
                self.assertEqual(packs._selected_target(self.root, archive, pack, None), "editor")

    def test_v6_stored_take_motion_requires_the_v6_editor_bridge(self):
        # MVSTG06 (stored SIFAC stage takes): a v5 bridge keeps the standalone route or refuses the editor target.
        create_pack(self.path, editor_motion=b"MVSTG06\0" + ASSET.to_bytes(4, "little"))
        with packs._archive(self.path) as archive:
            pack = packs._read_package(archive)
            with patch.object(packs, "_editor_version", return_value=5):
                self.assertEqual(packs._selected_target(self.root, archive, pack, None), "standalone")
                with self.assertRaisesRegex(packs.PackError, "native stage motion version 6"):
                    packs._selected_target(self.root, archive, pack, "editor")
            with patch.object(packs, "_editor_version", return_value=6):
                self.assertEqual(packs._selected_target(self.root, archive, pack, None), "editor")
        create_pack(self.path, targets=("editor",), editor_motion=b"MVSTG06\0" + ASSET.to_bytes(4, "little"))
        with patch.object(packs, "_editor_version", return_value=5), \
                self.assertRaisesRegex(packs.PackError, "native stage motion version 6"):
            packs.install_package(self.root, self.path)

    @patch("mv_song_pack._editor_version", return_value=4)
    @patch("mv_song_pack._catalog")
    def test_newer_motion_never_switches_an_installed_editor_to_standalone(self, read_catalog, _):
        previous = encode({"revision": 1})
        create_pack(self.path, predecessors={"editor": (previous,)},
                    editor_motion=b"MVSTG05\0" + ASSET.to_bytes(4, "little"))
        master = self.root / "assets/db/gl/masterdata.db"
        master.parent.mkdir(parents=True)
        with sqlite3.connect(master) as connection:
            connection.execute("CREATE TABLE _elichika_mv_song_pack_receipt (live_id INTEGER PRIMARY KEY, digest TEXT)")
            connection.execute("INSERT INTO _elichika_mv_song_pack_receipt VALUES (?,?)", (LIVE, descriptor(previous)["sha256"]))

        with self.assertRaisesRegex(packs.PackError, "stage motion version 5"):
            packs.install_package(self.root, self.path)
        read_catalog.assert_not_called()
        self.assertFalse((self.root / "static").exists())
        self.assertFalse((self.root / MOTION).exists())

    @patch("mv_song_pack._editor_version", return_value=5)
    def test_distinguishes_unknown_format_version_from_invalid_header_and_wrong_owner(self, _):
        identity = ASSET.to_bytes(4, "little")
        cases = (
            (b"MVSTG06\0" + identity, "stage motion version 6"),
            (b"MVSTG06\0" + (ASSET + 1).to_bytes(4, "little"), "does not belong to this MV"),
            (b"MVSTG00\0" + identity, "invalid header"),
            (b"INVALID\0" + identity, "invalid header"),
            (b"MVSTG05\0", "invalid header"),
        )
        for packet, error in cases:
            with self.subTest(packet=packet):
                create_pack(self.path, targets=("editor",), editor_motion=packet)
                with self.assertRaisesRegex(packs.PackError, error):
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

    @patch("mv_song_pack._supports_versioned_stage_motion", return_value=True)
    @patch("mv_song_pack._editor_version", return_value=4)
    @patch("mv_song_pack.validate_delta", return_value=IDENTITY)
    @patch("mv_song_pack.apply_delta")
    def test_editor_update_keeps_legacy_motion_and_publishes_before_selecting_new_motion(self, mutate, *_):
        create_pack(self.path, predecessors={"editor": (encode({"revision": 1}),)})
        old = self.root / MOTION
        old.parent.mkdir()
        old_bytes = b"MVSTG03\0" + ASSET.to_bytes(4, "little") + b"old motion"
        old.write_bytes(old_bytes)
        digest = descriptor(EDITOR_MOTION)["sha256"]
        motion = old.parent / str(ASSET) / f"{digest}.bin"

        def apply_catalog(*args, **kwargs):
            self.assertEqual(kwargs["stage_motion_sha256"], digest)
            self.assertEqual(old.read_bytes(), old_bytes)
            if kwargs.get("dry_run") and mutate.call_count == 1:
                self.assertFalse(motion.exists())
            if not kwargs.get("dry_run"):
                self.assertEqual(motion.read_bytes(), EDITOR_MOTION)
            return {}

        mutate.side_effect = apply_catalog
        self.assertEqual(packs.install_package(self.root, self.path, target="editor")["filesAdded"], 5)
        self.assertEqual(packs.install_package(self.root, self.path, target="editor")["filesAdded"], 0)

    @patch("mv_song_pack._supports_versioned_stage_motion", return_value=True)
    @patch("mv_song_pack._editor_version", return_value=4)
    @patch("mv_song_pack.validate_delta", return_value=IDENTITY)
    @patch("mv_song_pack.apply_delta", side_effect=ValueError("This MV update is for a different installed version."))
    def test_declined_editor_update_leaves_only_the_previous_motion(self, mutate, *_):
        create_pack(self.path, predecessors={"editor": (encode({"revision": 1}),)})
        old = self.root / MOTION
        old.parent.mkdir()
        old.write_bytes(b"existing stage motion")
        with self.assertRaisesRegex(ValueError, "different installed version"):
            packs.install_package(self.root, self.path, target="editor")
        self.assertEqual(list(old.parent.iterdir()), [old])
        self.assertEqual(old.read_bytes(), b"existing stage motion")
        self.assertTrue(mutate.call_args.kwargs["dry_run"])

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
