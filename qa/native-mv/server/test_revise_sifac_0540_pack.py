from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from mv_song_pack import SCHEMA
from revise_sifac_0540_pack import EDITOR_MOTION_PATH, _descriptor, _standalone_stock_deck, build
from stage_scene_motion import encode_motion


class StandaloneStockDeckTest(unittest.TestCase):
    snapshot = {"catalogs": {"masterdata.db": {
        "m_live_mv": {"columns": ["live_id", "live_stage_master_id", "position", "live_3d_asset_master_id"],
                      "primaryKey": ["live_id", "live_stage_master_id"], "rows": [[None, [93000, 1000601, 1, 9300001]]]},
        "_elichika_mv_studio_song": {"columns": ["revision"], "rows": [[None, [2]]]},
        "m_live_difficulty": {
            "columns": ["live_id", "live_3d_asset_master_id", "live_difficulty_id", "live_difficulty_type",
                        "difficulty_const_master_id", "skip_master_id", "autoplay_requirement_id", "is_count_target"],
            "rows": [[None, [93000, 9300001, 93000301, 30, 93000301, 123, 456, 1]]],
        }},
        "asset_a_en.db": {"unrelated": "exact retained catalog bytes"}}}

    def catalog_bytes(self, revision):
        snapshot = deepcopy(self.snapshot)
        snapshot["catalogs"]["masterdata.db"]["_elichika_mv_studio_song"]["rows"][0][1][0] = revision
        return json.dumps(snapshot, indent=2).encode()

    def write_pack(self, path, revision, standalone_previous=()):
        current = self.catalog_bytes(revision)
        previous = self.catalog_bytes(1)
        assets = {f"static/mvstudio_{index:016x}_{index:012x}": f"asset {index}".encode() for index in range(3)}
        assets["assets/stages/93000301.json"] = b'{"live_difficulty_id":93000301}'
        editor_motion = b"MVSTG04\0"
        profile = {"catalog": _descriptor(current), "files": {name: _descriptor(data) for name, data in assets.items()}}
        editor = {**profile, "replaces": _descriptor(previous),
                  "files": {**profile["files"], "native-stage-motion/9300001.bin": _descriptor(editor_motion)}}
        if standalone_previous:
            profile["replaces"] = [_descriptor(raw) for raw in standalone_previous]
        manifest = {"schema": SCHEMA, "liveId": 93000, "assetId": 9300001, "name": "Example", "region": "gl",
                    "nativeAssetPlatform": "android", "targets": {"editor": editor, "standalone": profile}}
        with ZipFile(path, "w") as source:
            source.writestr("manifest.json", json.dumps(manifest))
            source.writestr("catalog/editor.json", current)
            source.writestr("catalog/editor.previous.json", previous)
            source.writestr("catalog/standalone.json", current)
            for raw in standalone_previous:
                source.writestr(f"catalog/standalone.previous.{_descriptor(raw)['sha256']}.json", raw)
            for payload in (*assets.values(), editor_motion):
                source.writestr("payload/" + _descriptor(payload)["sha256"], payload)
        return manifest, current, previous

    def test_adds_only_the_two_stock_slots_and_tolerates_an_existing_layout(self):
        catalog = deepcopy(self.snapshot)
        master = catalog["catalogs"]["masterdata.db"]
        _standalone_stock_deck(master)
        _standalone_stock_deck(master)
        self.assertEqual(master["m_live_mv"]["rows"], [[None, [93000, 1000601, 1, 9300001]],
                                                       [None, [93000, 1000702, 2, 9300001]],
                                                       [None, [93000, 1000801, 3, 9300001]]])
        self.assertEqual(catalog["catalogs"]["asset_a_en.db"], self.snapshot["catalogs"]["asset_a_en.db"])

    def test_stage_only_bundle_keeps_the_editor_catalog_and_payload_bytes(self):
        with TemporaryDirectory() as directory:
            base, output = (Path(directory) / name for name in ("base.sifasmv", "fixed.sifasmv"))
            manifest, current, previous = self.write_pack(base, 2)
            editor, profile = (manifest["targets"][target] for target in ("editor", "standalone"))
            with patch("revise_sifac_0540_pack.validate_delta") as validate:
                build(base, output, {}, None, standalone_stock_deck=True)
                self.assertEqual(validate.call_count, 3)
            with ZipFile(base) as source, ZipFile(output) as archive:
                self.assertEqual(archive.read("catalog/editor.json"), current)
                self.assertEqual(archive.read("catalog/editor.previous.json"), previous)
                for name in source.namelist():
                    if name.startswith("payload/"):
                        self.assertEqual(archive.read(name), source.read(name))
                outgoing = json.loads(archive.read("manifest.json"))["targets"]
                self.assertEqual(outgoing["editor"], editor)
                self.assertEqual(outgoing["standalone"]["replaces"], _descriptor(current))
                self.assertEqual(outgoing["standalone"]["files"], profile["files"])
                adjusted = json.loads(archive.read("catalog/standalone.json"))
        rows = adjusted["catalogs"]["masterdata.db"]["m_live_mv"]["rows"]
        self.assertEqual([row[1][2] for row in rows], [1, 2, 3])
        self.assertEqual(adjusted["catalogs"]["masterdata.db"]["_elichika_mv_studio_song"]["rows"], [[None, [3]]])
        self.assertEqual(adjusted["catalogs"]["asset_a_en.db"], self.snapshot["catalogs"]["asset_a_en.db"])

    @patch("revise_sifac_0540_pack.validate_delta")
    def test_alias_only_bundle_retains_all_three_exact_predecessors(self, _):
        r1, r2 = (self.catalog_bytes(version) for version in (1, 2))
        with TemporaryDirectory() as directory:
            base, output = (Path(directory) / name for name in ("base.sifasmv", "fixed.sifasmv"))
            old, r3, _ = self.write_pack(base, 3, (r2, r1))
            with patch("revise_sifac_0540_pack._legacy_catalogs", return_value={"standalone": r1}):
                build(base, output, {}, None, standalone_difficulty_aliases=True)
            with ZipFile(output) as archive:
                manifest = json.loads(archive.read("manifest.json"))["targets"]
                self.assertEqual(manifest["editor"], old["targets"]["editor"])
                self.assertEqual(manifest["standalone"]["files"], old["targets"]["standalone"]["files"])
                descriptors = [_descriptor(raw) for raw in (r3, r2, r1)]
                self.assertEqual(manifest["standalone"]["replaces"], descriptors)
                for descriptor, raw in zip(descriptors, (r3, r2, r1)):
                    self.assertEqual(archive.read(f"catalog/standalone.previous.{descriptor['sha256']}.json"), raw)
                rows = json.loads(archive.read("catalog/standalone.json"))["catalogs"]["masterdata.db"]
        self.assertEqual(rows["m_live_difficulty"]["rows"], [
            [None, [93000, 9300001, 93000301, 30, 93000301, 123, 456, 1]],
            [None, [93000, 9300001, 93000101, 10, 93000301, None, None, 0]],
            [None, [93000, 9300001, 93000201, 20, 93000301, None, None, 0]]])
        self.assertEqual(rows["_elichika_mv_studio_song"]["rows"], [[None, [4]]])

    @patch("revise_sifac_0540_pack.validate_delta")
    def test_rejects_an_inherited_snapshot_from_a_newer_revision(self, _):
        with TemporaryDirectory() as directory:
            base, output = (Path(directory) / name for name in ("base.sifasmv", "fixed.sifasmv"))
            self.write_pack(base, 3, tuple(self.catalog_bytes(version) for version in (1, 4)))
            with self.assertRaisesRegex(ValueError, "older catalog generation"):
                build(base, output, {}, None, standalone_difficulty_aliases=True)
            self.assertFalse(output.exists())

    def test_encodes_only_the_editor_motion_and_rejects_invalid_replacements(self):
        stage = b"UnityFS\0authored scene fixture"
        document = {"duration": 3, "curves": [{"path": "Lamp", "property": "localPosition.x", "keys": [[0, 0, 0, 0]]}]}
        motion = encode_motion(document, 9300001, "Stage", "Model")
        snapshot = deepcopy(self.snapshot)
        snapshot["catalogs"]["masterdata.db"]["m_live_stage"] = {
            "columns": ["scene_name", "stage_model_asset_path"], "rows": [[None, ["Stage", "Model"]]]}
        with TemporaryDirectory() as directory, patch.object(self, "snapshot", snapshot), \
                patch("revise_sifac_0540_pack.validate_delta"), \
                patch("revise_sifac_0540_pack._rewrite_catalog", return_value={}) as rewrite, \
                patch("stage_scene_fixture.scene_identity", return_value=("Stage",)) as scene:
            base, output = (Path(directory) / name for name in ("base.sifasmv", "fixed.sifasmv"))
            old, _, _ = self.write_pack(base, 2)
            build(base, output, {}, None, stages={"editor": stage}, editor_stage_motion=document)
            self.assertEqual([call.args[1] for call in rewrite.call_args_list], ["editor", "standalone"])
            with ZipFile(output) as archive:
                profiles = json.loads(archive.read("manifest.json"))["targets"]
                self.assertEqual(profiles["standalone"]["files"], old["targets"]["standalone"]["files"])
                self.assertEqual(profiles["editor"]["files"],
                                 {**old["targets"]["editor"]["files"], EDITOR_MOTION_PATH: _descriptor(motion)})
                self.assertEqual(archive.read("payload/" + _descriptor(motion)["sha256"]), motion)
                self.assertNotIn("payload/" + old["targets"]["editor"]["files"][EDITOR_MOTION_PATH]["sha256"],
                                 archive.namelist())

            invalid = Path(directory) / "invalid.sifasmv"
            with self.assertRaisesRegex(ValueError, "corresponding editor stage"):
                build(base, invalid, {}, None, stages={"standalone": stage}, editor_stage_motion=document)
            with self.assertRaisesRegex(ValueError, "Invalid stage animation curve count"):
                build(base, invalid, {}, None, stages={"editor": stage}, editor_stage_motion={**document, "curves": []})
            scene.return_value = ("DifferentStage",)
            with self.assertRaisesRegex(ValueError, "different scene identity"):
                build(base, invalid, {}, None, stages={"editor": stage}, editor_stage_motion=document)
            self.assertFalse(invalid.exists())


if __name__ == "__main__":
    unittest.main()
