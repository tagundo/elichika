from hashlib import sha256
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from add_sifac_stage_review import add_review
from build_mv_song_pack import build_package
from live_install_core import encrypt_bytes
import test_build_mv_song_pack as fresh


def _pack(data):
    return f"mvstudio_{sha256(data).hexdigest()[:16]}_000000000000"


REVIEW = {"schema": 1, "stage": "st013", "stagePack": _pack(b"stage"), "timelinePack": _pack(b"standalone timeline"),
          "effects": [{"id": "front-stars", "name": "Stars", "kind": "monitor", "start": 59.05, "end": 74.05,
                       "state": "bound", "checkpoints": [{"time": 66.8, "label": "Monitor overlap", "evidence": "gles3"}]}]}


class StageReviewGateTest(unittest.TestCase):
    def setUp(self):
        fixture = fresh.FreshPackTest("test_fresh_pack_installs_both_profiles_and_deduplicates_bytes")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root = fixture.root
        self.source = self.root / "source.sifasmv"
        build_package(fixture.stock, fixture.profiles, fresh.LIVE, self.source)

    def test_review_is_gated_against_its_source_pack(self):
        output = self.root / "reviewed.sifasmv"
        with patch("sifac_pack_gate.gate", return_value=([], {"sha256": "0" * 64, "R5a": [], "bodyClips": []})) as gate:
            add_review(self.source, output, "standalone", REVIEW)
        self.assertEqual(gate.call_args.kwargs["reference"], self.source)
        self.assertTrue(output.is_file())

    def test_a_failing_gate_publishes_nothing(self):
        output = self.root / "reviewed.sifasmv"
        violation = {"rule": "R4", "where": "static/timeline track 'Member1'", "detail": "compiled LiveMemberScalingTrack"}
        with patch("sifac_pack_gate.gate", return_value=([violation], {"sha256": "0" * 64})) as gate:
            with self.assertRaisesRegex(ValueError, "breaks costume node scaling.*R4"):
                add_review(self.source, output, "standalone", REVIEW)
        self.assertEqual(gate.call_args.kwargs["reference"], self.source)
        self.assertFalse(output.exists())
        self.assertEqual(sorted(path.name for path in self.root.glob("*.sifasmv")), ["source.sifasmv"])
        self.assertEqual(list(self.root.glob(".sifac-stage-review-*")), [])


@unittest.skipUnless(os.environ.get("NODESCALE_ANCHORED_BODY"),
                     "set NODESCALE_ANCHORED_BODY=a plaintext UnityFS body bundle whose clip is a travel anchor")
class AnchoredInputTest(unittest.TestCase):
    """A review of an input that already hides a Move-lane division publishes nothing (it equals its input)."""

    def setUp(self):
        fixture = fresh.FreshPackTest("test_fresh_pack_installs_both_profiles_and_deduplicates_bytes")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root, self.stock = fixture.root, fixture.stock

    def test_only_an_anchored_input_can_be_reviewed(self):
        from test_sifac_pack_gate import divide_move_lane

        body = Path(os.environ["NODESCALE_ANCHORED_BODY"]).read_bytes()
        for name, data in (("anchored", body), ("divided", divide_move_lane(body, 0.963))):
            timeline = encrypt_bytes(data)
            fixture = self.root / f"fixture-{name}"
            fresh._fixture(self.stock, fixture, editor=False, timeline=timeline)
            source = self.root / f"{name}.sifasmv"
            # A divided pack made outside the gated writers (the refuted mutant), so the review is the only gate.
            build_package(self.stock, {"standalone": fixture}, fresh.LIVE, source,
                          nodescale_require_proof=name == "anchored")
            output = self.root / f"{name}-reviewed.sifasmv"
            review = {**REVIEW, "timelinePack": _pack(timeline)}
            if name == "anchored":
                add_review(source, output, "standalone", review)
                self.assertTrue(output.is_file())
                continue
            with self.assertRaisesRegex(ValueError, "not proven undivided: ch"):
                add_review(source, output, "standalone", review)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
