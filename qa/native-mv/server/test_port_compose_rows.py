"""P12 rows of the P1 compose's rule decisions (sifac_port_compose_rows) and port_song's WORK temporary directory
(WORK_TMP_RULE): synthetic inputs only."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import port_song  # noqa: E402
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
        # bulk 2026-12-12 0200 (and 0220 at 102893 keys): stored takes by the node alpha budget, built before the rows
        alpha = {"rule": "auto", "used": "stored", "unrolled": {"refused": (
            "The stage clip would hold 101124 keys, not below 100000; the node alpha curves are not decimated.")}}
        row_0200, = compose_rule_rows("0200", {"takeStorage": alpha})
        self.assertEqual(row_0200["record"], "song:0200/stage/takeStorage")
        self.assertIn("(The stage clip would hold 101124 keys, not below 100000; the node alpha curves are not "
                      "decimated); every time-varying take is stored once", row_0200["reason"])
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


class P12RuleVersion(unittest.TestCase):
    """A WORK ledgered before the compose rule rows (bulk 2026-12-12 0200 / 0220, stored takes) runs P12 again."""

    def test_p12_inputs_carry_the_rule_and_an_older_receipt_runs_again(self):
        with tempfile.TemporaryDirectory() as folder:
            stage_ledger = Path(folder) / "stage-ledger.json"
            stage_ledger.write_text("{}\n")
            run = port_song.Run({"song": "0200", "inputs": {"p0": folder}, "stage": {"ledger": str(stage_ledger)}},
                                Path(folder) / "work")
            run.state["P10"] = {"pack": "pack/x.sifasmv", "sha256": "0" * 64}
            inputs = dict(next(entry for entry in port_song.step_plan(run) if entry[0] == "P12")[1]())
            self.assertEqual(inputs["rule"], port_song.P12_RULE)
            self.assertIn("sifac_port_compose_rows", port_song.P12_RULE)
            self.assertIn(port_song.P12_RULE, inputs["rule"])
            import sifac_port_effects as effects

            self.assertEqual(inputs["effects"], [effects.P7_RULE, effects.SHELL_RULE, effects.FLARE_RULE])
            # P12's inputs before the rules
            older = {key: value for key, value in inputs.items() if key not in ("rule", "effects")}
            self.assertEqual(set(older), {"pack", "stageLedger"})
            calls = []
            run.step("P12", older, [], lambda: calls.append("old") or {"rows": "without takeStorage"})
            self.assertEqual(run.step("P12", older, [], lambda: calls.append("again")),
                             {"rows": "without takeStorage"})  # same inputs: resumed
            self.assertEqual(run.step("P12", inputs, [], lambda: calls.append("new") or {"rows": "with takeStorage"}),
                             {"rows": "with takeStorage"})
            self.assertEqual(calls, ["old", "new"])


class WorkTemporaryDirectory(unittest.TestCase):
    def test_steps_and_trusted_tools_use_work_tmp(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder) / "work"
            run = port_song.Run({}, work)
            before = os.environ.get("TMPDIR"), tempfile.tempdir
            script = Path(folder) / "probe.py"
            script.write_text("import json, os, tempfile; print(json.dumps([os.environ.get('TMPDIR'), "
                              "tempfile.gettempdir()]))\n")
            config = {"python": sys.executable, "tools": {"noesisTools": folder}}
            with port_song.work_tmp(run) as scratch:
                self.assertEqual(scratch, work / "tmp")
                self.assertTrue(scratch.is_dir())
                self.assertEqual((os.environ["TMPDIR"], tempfile.gettempdir()), (str(scratch), str(scratch)))
                with tempfile.TemporaryDirectory() as inner:
                    self.assertEqual(Path(inner).parent, scratch)
                printed = port_song.run_trusted(config, [], script, [], Path(folder) / "probe.log")
                self.assertEqual(json.loads(printed.strip().splitlines()[-1]), [str(scratch), str(scratch)])
            self.assertEqual((os.environ.get("TMPDIR"), tempfile.tempdir), before)


if __name__ == "__main__":
    unittest.main()
