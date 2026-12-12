"""P12 rows of the P1 compose's rule decisions (sifac_port_compose_rows): synthetic inputs only."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import sifac_port_ledger as ledger  # noqa: E402
from sifac_port_compose_rows import compose_rule_rows  # noqa: E402

REFUSED = "The stage transform curves need 103759 keys, over MAX_KEYS 100000. Keys are never decimated."
GODRAY = {"node": "Godray_18", "near": 5.0, "prerollFrames": 792, "prerollFramesInside": 792,
          "songFrame0Inside": True, "alphaAtSongFrame0": 0, "alphaAtSongFrame0WithoutPreroll": 239,
          "differingSongFrames": 15, "firstDifferingSongFrame": 0, "lastDifferingSongFrame": 14}
AGREE = {**GODRAY, "node": "Godray_02", "prerollFramesInside": 10, "songFrame0Inside": False, "alphaAtSongFrame0": 255,
         "alphaAtSongFrame0WithoutPreroll": 255, "differingSongFrames": 0, "firstDifferingSongFrame": None,
         "lastDifferingSongFrame": None}


class ComposeRuleRows(unittest.TestCase):
    def test_no_decision_no_row(self):
        self.assertEqual(compose_rule_rows("0200", {}), [])
        self.assertEqual(compose_rule_rows("0200", {"takeStorage": {"rule": "auto", "used": "unrolled"},
                                                    "prepareStage": {"nodeNearFades": {"nodes": []}}}), [])

    def test_stored_takes_row(self):
        storage = {"rule": "auto", "used": "stored", "unrolled": {"refused": REFUSED}}
        row, = compose_rule_rows("0230", {"takeStorage": storage})
        self.assertEqual((row["record"], row["kind"], row["state"], row["target"]),
                         ("song:0230/stage/takeStorage", "stage.takes", "approximated", storage))
        self.assertIn("(The stage transform curves need 103759 keys, over MAX_KEYS 100000. Keys are never "
                      "decimated)", row["reason"])
        self.assertIn("device check (G6)", row["reason"])
        budget = {"rule": "auto", "used": "stored", "unrolled": {"keyBudget": {"total": 100010, "maxKeys": 100000}}}
        self.assertIn("would hold 100010 keys, not below 100000", compose_rule_rows("0530", {"takeStorage": budget})[0]
                      ["reason"])
        explicit, = compose_rule_rows("0530", {"takeStorage": {"rule": "stored", "used": "stored"}})
        self.assertIn("The take storage 'stored' was set for this compose", explicit["reason"])

    def test_preroll_rows(self):
        report = {"prepareStage": {"nodeNearFades": {"nodes": [], "preroll": {"rule": "r", "refused": "x",
                                                                               "nodes": [GODRAY, AGREE]}}}}
        first, second = compose_rule_rows("0340", report)
        self.assertEqual((first["record"], first["kind"], first["state"], first["target"]),
                         ("song:0340/stage/nearFade/Godray_18/preroll", "stage.nodeNearFade", "approximated", GODRAY))
        self.assertIn("on 792 of the 792 camera frames before song frame 0", first["reason"])
        self.assertIn("gives 0/255 at song frame 0; with no frame rendered before the song it would be 239/255",
                      first["reason"])
        self.assertIn("differ on 15 song frame(s) (0..14, 60 Hz)", first["reason"])
        self.assertIn("differ on 0 song frame(s) and agree", second["reason"])

    def test_rows_pass_the_ledger_gate(self):
        rows = compose_rule_rows("0340", {
            "takeStorage": {"rule": "auto", "used": "stored", "unrolled": {"refused": REFUSED}},
            "prepareStage": {"nodeNearFades": {"preroll": {"nodes": [GODRAY]}}}})
        findings, summary = ledger.gate([], rows)
        self.assertEqual((findings, summary["states"]), ([], {"approximated": 2}))
        self.assertEqual(len(ledger.delivery_note_rows(ledger.document("0340", rows, []))), 2)


if __name__ == "__main__":
    unittest.main()
