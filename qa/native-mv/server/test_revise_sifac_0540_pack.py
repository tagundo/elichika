from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from revise_sifac_0540_pack import _descriptor, _standalone_stock_deck, build


class StandaloneStockDeckTest(unittest.TestCase):
    snapshot = {"catalogs": {"masterdata.db": {
        "m_live_mv": {"columns": ["live_id", "live_stage_master_id", "position", "live_3d_asset_master_id"],
                      "primaryKey": ["live_id", "live_stage_master_id"], "rows": [[None, [93000, 1000601, 1, 9300001]]]},
        "_elichika_mv_studio_song": {"columns": ["revision"], "rows": [[None, [2]]]}},
        "asset_a_en.db": {"unrelated": "exact retained catalog bytes"}}}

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
        current = json.dumps(self.snapshot, indent=2).encode()
        previous = b"reviewed editor catalog"
        asset = b"unchanged payload"
        member = "payload/" + _descriptor(asset)["sha256"]
        profile = {"catalog": _descriptor(current), "files": {"static/test-pack": _descriptor(asset)}}
        editor = dict(profile, replaces=_descriptor(previous))
        manifest = {"liveId": 93000, "assetId": 9300001, "targets": {"editor": editor, "standalone": profile}}
        with TemporaryDirectory() as directory:
            base, output = (Path(directory) / name for name in ("base.sifasmv", "fixed.sifasmv"))
            with ZipFile(base, "w") as source:
                source.writestr("manifest.json", json.dumps(manifest))
                source.writestr("catalog/editor.json", current)
                source.writestr("catalog/editor.previous.json", previous)
                source.writestr("catalog/standalone.json", current)
                source.writestr(member, asset)
            with patch("revise_sifac_0540_pack.validate_delta") as validate:
                build(base, output, {}, None, standalone_stock_deck=True)
                self.assertEqual(validate.call_count, 2)
            with ZipFile(output) as archive:
                self.assertEqual(archive.read("catalog/editor.json"), current)
                self.assertEqual(archive.read("catalog/editor.previous.json"), previous)
                self.assertEqual(archive.read(member), asset)
                outgoing = json.loads(archive.read("manifest.json"))["targets"]
                self.assertEqual(outgoing["editor"], editor)
                self.assertEqual(outgoing["standalone"]["replaces"], _descriptor(current))
                self.assertEqual(outgoing["standalone"]["files"], profile["files"])
                adjusted = json.loads(archive.read("catalog/standalone.json"))
        rows = adjusted["catalogs"]["masterdata.db"]["m_live_mv"]["rows"]
        self.assertEqual([row[1][2] for row in rows], [1, 2, 3])
        self.assertEqual(adjusted["catalogs"]["masterdata.db"]["_elichika_mv_studio_song"]["rows"], [[None, [3]]])
        self.assertEqual(adjusted["catalogs"]["asset_a_en.db"], self.snapshot["catalogs"]["asset_a_en.db"])


if __name__ == "__main__":
    unittest.main()
