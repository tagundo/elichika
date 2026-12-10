from hashlib import sha256
import unittest
from unittest.mock import patch

from add_sifac_stage_review import add_review
from build_mv_song_pack import build_package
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


if __name__ == "__main__":
    unittest.main()
