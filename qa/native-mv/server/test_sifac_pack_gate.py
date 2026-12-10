from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from live_install_core import encrypt_bytes
from sifac_pack_gate import CARRIER, owned_suits, require_song_pack_gate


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


if __name__ == "__main__":
    unittest.main()
