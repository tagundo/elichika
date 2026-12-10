from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from unittest.mock import patch

from live_install_core import encrypt_bytes
from sifac_pack_gate import (ANCHORS_PATH, CARRIER, load_anchors, owned_suits, require_song_pack_gate,
                             travel_proofs)


SUIT = 1_000_930_011


def _catalog(suits):
    catalog = {"catalogs": {"masterdata.db": {}}}
    if suits:
        catalog["catalogs"]["masterdata.db"]["m_suit"] = {"columns": ["id"], "rows": [[[suit], [suit]] for suit in suits]}
    return json.dumps(catalog).encode()


def _write_pack(path, payloads, *, suits=(), previous=None, requires=None):
    raw = _catalog(suits)
    profile = {"catalog": {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}}
    if requires is not None:
        profile["requires"] = requires
    files = {}
    with ZipFile(path, "x") as archive:
        archive.writestr("catalog/standalone.json", raw)
        if previous is not None:
            archive.writestr("catalog/standalone.previous.json", _catalog(previous))
        for index, data in enumerate(payloads):
            digest = sha256(data).hexdigest()
            files[f"static/mvstudio_{digest[:16]}_{index:012x}"] = {"sha256": digest, "bytes": len(data)}
            archive.writestr("payload/" + digest, data)
        archive.writestr("manifest.json", json.dumps({"targets": {"standalone": {**profile, "files": files}}}))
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
        self.assertEqual(receipt["travelProof"], "no member body clips")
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
        raw = _write_pack(self.root / "source.sifasmv", [encrypt_bytes(body)])
        moved, _ = travel_on_move_bundle(body)
        environment = UnityPy.load(moved)
        game = next(obj for obj in environment.objects if obj.type.name == "GameObject")
        tree = game.read_typetree()
        tree["m_Name"] = CARRIER
        game.save_typetree(tree)
        carrier = environment.file.save(packer="original")
        receipt = require_song_pack_gate(_write_pack(self.root / "moved.sifasmv", [encrypt_bytes(carrier)]),
                                         reference=raw)
        self.assertEqual((receipt["violations"], receipt["travelProof"]), (0, "anchored reference"))
        with self.assertRaisesRegex(ValueError, "carrier and unexpectedly owns a cloned costume"):
            require_song_pack_gate(_write_pack(self.root / "clone.sifasmv", [encrypt_bytes(carrier)], suits=(SUIT,)),
                                   reference=raw)


class OwnedCostumeBesideCarrierTest(unittest.TestCase):
    """A carrier pack owns no costume: a retired slot costume with stock materials is refused too."""

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_any_owned_costume_beside_the_carrier_is_refused(self):
        path = _write_pack(self.root / "retained.sifasmv", [b"carrier", b"stock materials"], suits=(SUIT,))
        with patch("sifac_pack_gate.gate", return_value=([], {"sha256": "0" * 64})), \
                patch("sifac_pack_gate.stage_carriers", return_value=["static/carrier"]):
            with self.assertRaisesRegex(ValueError, "carrier and unexpectedly owns a cloned costume.*1000930011"):
                require_song_pack_gate(path)
        with patch("sifac_pack_gate.gate", return_value=([], {"sha256": "0" * 64})), \
                patch("sifac_pack_gate.stage_carriers", return_value=[]):
            self.assertEqual(require_song_pack_gate(path)["ownedSuits"], {"standalone": [SUIT]})


class RetiredCostumeTest(unittest.TestCase):
    """An update that drops a costume must make older installers (which cannot repair saved decks) refuse it."""

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_a_retired_costume_needs_the_repair_requirement(self):
        clean = patch("sifac_pack_gate.gate", return_value=([], {"sha256": "0" * 64}))
        with clean:
            path = _write_pack(self.root / "undeclared.sifasmv", [], previous=(SUIT,))
            with self.assertRaisesRegex(ValueError, "retires costumes but does not require.*1000930011"):
                require_song_pack_gate(path)
            path = _write_pack(self.root / "declared.sifasmv", [], previous=(SUIT,),
                               requires=["retired-costume-repair/1"])
            self.assertEqual(require_song_pack_gate(path)["retiredSuits"], {"standalone": [SUIT]})
            path = _write_pack(self.root / "kept.sifasmv", [], suits=(SUIT,), previous=(SUIT,))
            self.assertNotIn("retiredSuits", require_song_pack_gate(path))


def _clip(digest, payload="static/body"):
    return {"payload": payload, "clipSha256": digest}


class TravelProofTest(unittest.TestCase):
    """A revision's own input proves nothing unless its body clip is a travel anchor."""

    ANCHOR, OTHER = "a" * 64, "b" * 64

    def test_the_shipped_anchor_list_loads(self):
        anchors = load_anchors()
        self.assertEqual(ANCHORS_PATH.name, "sifac_body_travel_anchors.json")
        self.assertIn("d2747a470f8e48ad4b6f3765b060d37a5555a0d3310b995cefa5469f4e5ebd6e", anchors)  # 0540 R29 body
        self.assertTrue(all(len(key) == 64 and entry["clip"] for key, entry in anchors.items()))

    def test_proof_kinds(self):
        anchors = {self.ANCHOR: {"clip": "body"}}
        staged = {("body", 1): _clip(self.OTHER)}
        self.assertEqual(travel_proofs(staged, anchors)[1], ["body (static/body, clip sha256 bbbbbbbbbbbbbbbb)"])
        self.assertEqual(travel_proofs(staged, anchors, reference_clips={("body", 1): _clip(self.OTHER)})[1],
                         ["body (static/body, clip sha256 bbbbbbbbbbbbbbbb)"])
        self.assertEqual(travel_proofs(staged, anchors, reference_clips={("body", 1): _clip(self.ANCHOR)})[0],
                         {("body", 1): "anchored reference"})
        self.assertEqual(travel_proofs(staged, anchors, reference_clips={("body", 2): _clip(self.ANCHOR)})[0],
                         {("body", 1): "anchored reference"})
        self.assertEqual(travel_proofs({("body", 1): _clip(self.ANCHOR)}, anchors)[0],
                         {("body", 1): "anchored body clip"})
        self.assertEqual(travel_proofs(staged, anchors, source_names={"body"})[0], {("body", 1): "source root motion"})

    def test_an_unproven_body_publishes_nothing_and_proof_is_on_by_default(self):
        path = _write_pack(Path(self.enterContext(TemporaryDirectory())) / "p.sifasmv", [b"x"])
        clips = {("ch0212_so2035", 7): _clip(self.OTHER)}
        with patch("sifac_pack_gate.gate", return_value=([], {"sha256": "0" * 64})), \
                patch("sifac_pack_gate.body_clips", return_value=clips):
            with self.assertRaisesRegex(ValueError, "not proven undivided: ch0212_so2035"):
                require_song_pack_gate(path)
            with self.assertRaisesRegex(ValueError, "not proven undivided"):
                require_song_pack_gate(path, reference=path)  # the input itself is no proof
            receipt = require_song_pack_gate(path, require_proof=False)
        self.assertEqual(receipt["travelProof"], "not proven (proof not required)")


def divide_move_lane(body, value):
    """A plaintext body bundle whose Reference/Move X/Z travel is divided by ``value`` (the refuted R17 bake)."""
    from zlib import crc32

    import numpy as np
    import UnityPy

    from nodescale_safe import curve_layout, member_body_clips

    environment = UnityPy.load(body)
    clip, = member_body_clips(list(environment.objects))
    tree = clip.read_typetree()
    data = tree["m_MuscleClip"]["m_Clip"]["data"]
    streamed, dense = data["m_StreamedClip"]["curveCount"], data["m_DenseClip"]
    layout, _ = curve_layout(tree)
    move = crc32(b"Reference/Move") & 0xFFFFFFFF
    index = next(first for binding, first, width in layout
                 if (binding["path"] & 0xFFFFFFFF, binding["attribute"], width) == (move, 1, 3))
    column = index - streamed
    if not 0 <= column < dense["m_CurveCount"]:
        raise AssertionError("the Move position lane is not dense")
    grid = np.asarray(dense["m_SampleArray"], dtype=np.float32).reshape(dense["m_FrameCount"], dense["m_CurveCount"])
    grid[:, [column, column + 2]] /= np.float32(value)
    dense["m_SampleArray"] = grid.ravel().tolist()
    delta = tree["m_MuscleClip"]["m_ValueArrayDelta"]
    for offset in (0, 2):
        delta[index + offset] = {"m_Start": float(grid[0, column + offset]), "m_Stop": float(grid[-1, column + offset])}
    clip.save_typetree(tree)
    return environment.file.save(packer="original")


@unittest.skipUnless(os.environ.get("NODESCALE_ANCHORED_BODY"),
                     "set NODESCALE_ANCHORED_BODY=a plaintext UnityFS body bundle whose clip is a travel anchor "
                     "(the 0540 R29 body 656dca82 or the 0550 R6 body b2bde590)")
class AnchoredBodyTest(unittest.TestCase):
    """The refuted case: a revision writer given an input whose Move lane is already divided."""

    def test_a_division_already_in_the_input_is_refused(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        body = Path(os.environ["NODESCALE_ANCHORED_BODY"]).read_bytes()
        source = _write_pack(root / "source.sifasmv", [encrypt_bytes(body)])
        receipt = require_song_pack_gate(source, reference=source)
        self.assertEqual(receipt["travelProof"], "anchored reference")
        self.assertEqual(require_song_pack_gate(source)["travelProof"], "anchored body clip")
        divided = divide_move_lane(body, 0.963)  # the Nico suit Move value, hidden on the Move lane
        mutant = _write_pack(root / "mutant.sifasmv", [encrypt_bytes(divided)])
        with self.assertRaisesRegex(ValueError, "not proven undivided"):
            require_song_pack_gate(mutant, reference=mutant)
        with self.assertRaisesRegex(ValueError, r"reference / 0\.96299.*= suit Move \[0\.96299"):
            require_song_pack_gate(mutant, reference=source)


if __name__ == "__main__":
    unittest.main()
