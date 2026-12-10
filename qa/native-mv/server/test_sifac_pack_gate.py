from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from live_install_core import encrypt_bytes
from sifac_pack_gate import CARRIER, owned_suits, require_song_pack_gate, suit_model_packs


SUIT = 1_000_930_011


def _write_pack(path, payloads, *, suits=()):
    catalog = {"catalogs": {"masterdata.db": {}}}
    if suits:
        catalog["catalogs"]["masterdata.db"]["m_suit"] = {"columns": ["id"], "rows": [[[suit], [suit]] for suit in suits]}
    raw = json.dumps(catalog).encode()
    files = {}
    with ZipFile(path, "x") as archive:
        archive.writestr("catalog/standalone.json", raw)
        for index, data in enumerate(payloads):
            digest = sha256(data).hexdigest()
            files[f"static/mvstudio_{digest[:16]}_{index:012x}"] = {"sha256": digest, "bytes": len(data)}
            archive.writestr("payload/" + digest, data)
        archive.writestr("manifest.json", json.dumps({"targets": {"standalone": {
            "catalog": {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}, "files": files}}}))
    return path


class SongPackGateTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_pack_without_unity_payloads_passes_and_reports_the_gate(self):
        pack = _write_pack(self.root / "plain.sifasmv", [b"timeline bytes"], suits=(SUIT,))
        receipt = require_song_pack_gate(pack)
        self.assertEqual((receipt["violations"], receipt["bodyClips"], receipt["ownedSuits"]),
                         (0, 0, {"standalone": [SUIT]}))
        self.assertEqual(receipt["travelProof"], "not evaluated (no reference or source root motion)")
        self.assertEqual(owned_suits(pack), {"standalone": [SUIT]})
        self.assertEqual(owned_suits(_write_pack(self.root / "none.sifasmv", [b"x"])), {})

    def test_an_unreadable_unity_payload_is_a_hard_failure(self):
        pack = _write_pack(self.root / "broken.sifasmv", [encrypt_bytes(b"UnityFS\0not a bundle")])
        with self.assertRaisesRegex(ValueError, "node-scaling gate cannot read the pack"):
            require_song_pack_gate(pack)

    @unittest.skipUnless(os.environ.get("NODESCALE_BODY_BUNDLE"),
                         "set NODESCALE_BODY_BUNDLE=a plaintext UnityFS member body bundle with Hips_Position travel")
    def test_stage_carrier_next_to_an_owned_costume_is_refused(self):
        import UnityPy

        from nodescale_safe import travel_on_move_bundle

        body = Path(os.environ["NODESCALE_BODY_BUNDLE"]).read_bytes()
        with self.assertRaisesRegex(ValueError, "breaks costume node scaling.*R2"):
            require_song_pack_gate(_write_pack(self.root / "raw.sifasmv", [encrypt_bytes(body)]))
        moved, _ = travel_on_move_bundle(body)
        environment = UnityPy.load(moved)
        game = next(obj for obj in environment.objects if obj.type.name == "GameObject")
        tree = game.read_typetree()
        tree["m_Name"] = CARRIER
        game.save_typetree(tree)
        carrier = environment.file.save(packer="original")
        self.assertEqual(require_song_pack_gate(_write_pack(self.root / "moved.sifasmv", [encrypt_bytes(carrier)]))
                         ["violations"], 0)
        with self.assertRaisesRegex(ValueError, "carrier and unexpectedly owns a cloned costume"):
            require_song_pack_gate(_write_pack(self.root / "clone.sifasmv", [encrypt_bytes(carrier)], suits=(SUIT,)))


class RetainedCostumeTest(unittest.TestCase):
    """A carrier beside an owned costume passes only when no costume model can light itself."""

    MODEL = "elichika_mv_suit_93000_1"

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def _pack(self, name, model_payload, *, model_row=True):
        payloads = {"static/mvstudio_carrier": encrypt_bytes(b"UnityFS\0carrier"),
                    "static/mvstudio_model": encrypt_bytes(b"UnityFS\0" + model_payload)}
        master = {"m_suit": {"columns": ["id", "model_asset_path"], "rows": [[None, [SUIT, self.MODEL]]]}}
        catalog = {"catalogs": {"masterdata.db": master}}
        if model_row:
            for locale in ("en", "ko", "zh"):
                catalog["catalogs"][f"asset_a_{locale}.db"] = {"member_model": {
                    "columns": ["asset_path", "pack_name"], "rows": [[None, [self.MODEL, "mvstudio_model"]]]}}
            catalog["catalogs"]["asset_i_en.db"] = {"member_model": {
                "columns": ["asset_path", "pack_name"], "rows": [[None, [self.MODEL, "jc09zn"]]]}}
        raw = json.dumps(catalog).encode()
        path = self.root / name
        files = {}
        with ZipFile(path, "x") as archive:
            archive.writestr("catalog/standalone.json", raw)
            for static, data in payloads.items():
                digest = sha256(data).hexdigest()
                files[static] = {"sha256": digest, "bytes": len(data)}
                archive.writestr("payload/" + digest, data)
            archive.writestr("manifest.json", json.dumps({"targets": {"standalone": {
                "catalog": {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}, "files": files}}}))
        return path

    def _gate(self, path):
        from unittest.mock import patch

        def shaders(plain):
            return ["Hidden/Elichika/Member/s9300001/Main"] if b"shader" in plain else []

        with patch("sifac_pack_gate.gate", return_value=([], {"sha256": "0" * 64})), \
                patch("sifac_pack_gate.stage_carriers", return_value=["static/mvstudio_carrier"]), \
                patch("sifac_pack_gate._shader_names", side_effect=shaders):
            return require_song_pack_gate(path)

    def test_stock_material_costume_beside_the_carrier_passes(self):
        path = self._pack("retained.sifasmv", b"stock materials")
        self.assertEqual(suit_model_packs(path), {"standalone": {SUIT: ["jc09zn", "mvstudio_model"]}})
        receipt = self._gate(path)
        self.assertEqual(receipt["stockMaterialSuitsBesideCarrier"], {"standalone": [SUIT]})

    def test_costume_with_its_own_shader_beside_the_carrier_is_refused(self):
        with self.assertRaisesRegex(ValueError, "carrier and unexpectedly owns a cloned costume.*mvstudio_model ships"):
            self._gate(self._pack("clone.sifasmv", b"shader"))

    def test_costume_without_a_model_row_beside_the_carrier_is_refused(self):
        with self.assertRaisesRegex(ValueError, "carrier and unexpectedly owns a cloned costume.*no member_model row"):
            self._gate(self._pack("bare.sifasmv", b"stock materials", model_row=False))


if __name__ == "__main__":
    unittest.main()
