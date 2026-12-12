"""Tests of the authored motion tracks port_song P3 drops (sifac_anim_retarget --drop-unbound-tracks): the P3 command
and result, the report check, and the P12 ledger rows of sifac_port_motion_rows. A fake Blender stands in for the
retarget; no game data is read.
"""
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import port_song  # noqa: E402
import sifac_port_ledger as ledger  # noqa: E402
import sifac_port_motion_rows as motion_rows  # noqa: E402

# The --drop-unbound-tracks report of slot 8 of 0170 (mot_08_hanayo_0170_kso.bmarc on mod_08_hanayo.bmarc), as the
# retarget wrote it on the real data, minus four of the arm/hand rows.
HANAYO = {"schema": "sifac-dropped-tracks/1", "motion": "mot_08_hanayo_0170_kso.bmarc",
          "sourceRest": "mod_08_hanayo.bmarc", "take": "mot_08_hanayo_0170_KSO", "activeTracks": 83, "boundTracks": 80,
          "dropped": [{"bone": "armL_04", "track": "armL_04", "keys": {"translation": 26, "rotation": 1889, "scale": 2}},
                      {"bone": "handR_06", "track": "handR_06", "keys": {"translation": 2, "rotation": 58, "scale": 2}},
                      {"bone": "sensu_mode_root", "track": "sensu_mode_root",
                       "keys": {"translation": 1, "rotation": 1, "scale": 1}}]}

FAKE_BLENDER = r'''#!{python}
import json, sys
from pathlib import Path
args = sys.argv[sys.argv.index("--") + 1:]
value = lambda flag: args[args.index(flag) + 1]
Path(sys.argv[0]).with_name("calls.jsonl").open("a").write(json.dumps(args) + "\n")
motion, rest = Path(value("--sifac")), Path(value("--source-rest"))
document = json.loads(Path(sys.argv[0]).with_name("reports.json").read_text()).get(motion.name)
if document is None:
    print("Traceback (most recent call last):")
    print("ValueError: The source bind does not contain authored tracks: XRefs")
    sys.exit(1)
Path(value("--out")).write_bytes(b"anim")
Path(value("--drop-unbound-tracks")).write_text(json.dumps(document))
'''


class FakeRun:
    def __init__(self, work, state, config):
        self.work, self.state, self.config = Path(work), state, config

    def path(self, *parts):
        return self.work.joinpath(*parts)


class P3Command(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        base = Path(self.folder.name)
        self.blender = base / "blender" / "blender"
        self.blender.parent.mkdir()
        self.blender.write_text(FAKE_BLENDER.replace("{python}", sys.executable))
        self.blender.chmod(self.blender.stat().st_mode | stat.S_IEXEC)
        work = base / "work"
        (work / "src").mkdir(parents=True)
        for name in ("mot_02_eli_0170_kso.bmarc", "mot_08_hanayo_0170_kso.bmarc"):
            (work / "src" / name).write_bytes(b"motion")
        clean = {**HANAYO, "motion": "mot_02_eli_0170_kso.bmarc", "sourceRest": "mod_02_eli.bmarc",
                 "take": "mot_02_eli_0170_KSO", "activeTracks": 84, "boundTracks": 84, "dropped": []}
        self.reports = {"mot_08_hanayo_0170_kso.bmarc": HANAYO, "mot_02_eli_0170_kso.bmarc": clean}
        self.write_reports()
        state = {"P0": {"music": {"slots": [2, 8], "sourceFrameAtAudioZero": 600.0}},
                 "P2": {"roster": [[1, 2, 100021001], [2, 8, 100081001]],
                        "fetched": {"body1": {"clip": "c1"}, "body2": {"clip": "c2"}}},
                 "P6": {"sourceFrames": 4800000, "sourceRate": 48000}}
        self.run = FakeRun(work, state, {"song": "0170", "blender": str(self.blender),
                                         "tools": {"noesisTools": str(base / "noesis/tools")},
                                         "inputs": {"p0": str(base / "p0"),
                                                    "restModels": {"2": "mod_02_eli.bmarc", "8": "mod_08_hanayo.bmarc"}}})

    def tearDown(self):
        self.folder.cleanup()

    def write_reports(self):
        self.blender.with_name("reports.json").write_text(json.dumps(self.reports))

    def p3(self):
        def bundle(config, paths, script, args, log, timeout=3600):
            Path(args[args.index("--out") + 1]).write_bytes(b"body")
            return ""
        with mock.patch.object(port_song, "run_trusted", side_effect=bundle):
            return port_song.p3_motion(self.run)

    def test_the_retarget_drops_unbound_tracks_and_the_result_names_them_per_slot(self):
        result = self.p3()
        calls = [json.loads(line) for line in self.blender.with_name("calls.jsonl").read_text().splitlines()]
        self.assertEqual([call[call.index("--drop-unbound-tracks") + 1] for call in calls],
                         [str(self.run.path("p3/dropped1.json")), str(self.run.path("p3/dropped2.json"))])
        eli, hanayo = result["bodies"]
        self.assertEqual((eli["droppedTracks"], eli["droppedKeys"]), ([], {}))
        self.assertEqual(hanayo["droppedTracks"], ["armL_04", "handR_06", "sensu_mode_root"])
        self.assertEqual(hanayo["droppedKeys"]["armL_04"], {"translation": 26, "rotation": 1889, "scale": 2})
        self.assertEqual((hanayo["motion"], hanayo["restModel"]), ("mot_08_hanayo_0170_kso.bmarc",
                                                                   "mod_08_hanayo.bmarc"))
        self.assertFalse(self.run.path("p3/body2.anim").exists())  # hashed, then deleted

    def test_a_failed_retarget_names_its_reason(self):
        del self.reports["mot_08_hanayo_0170_kso.bmarc"]
        self.write_reports()
        with self.assertRaisesRegex(port_song.PortError, "retarget of slot 2 failed: ValueError: The source bind does "
                                                          "not contain authored tracks: XRefs"):
            self.p3()

    def test_a_report_of_another_motion_or_with_counts_that_disagree_is_refused(self):
        for change in ({"motion": "mot_08_hanayo_0150_bbmb.bmarc"}, {"sourceRest": "mod_02_eli.bmarc"},
                       {"schema": "x"}, {"boundTracks": 81}, {"activeTracks": 3, "boundTracks": 0}):
            with self.subTest(change=change):
                self.reports["mot_08_hanayo_0170_kso.bmarc"] = {**HANAYO, **change}
                self.write_reports()
                with self.assertRaises(port_song.PortError):
                    self.p3()

    def test_a_missing_report_is_refused(self):
        with self.assertRaisesRegex(port_song.PortError, "wrote no dropped-track report"):
            port_song.dropped_report(self.run.path("p3/none.json"), "m.bmarc", "r.bmarc")

    def test_last_error(self):
        log = self.run.path("x.log")
        log.write_text("[progress] 1/2\nTraceback (most recent call last):\n  File x\nRuntimeError: first\n"
                       "ValueError: The authored take has no active bone tracks.\nBlender quit\n")
        self.assertEqual(port_song.last_error(log), "ValueError: The authored take has no active bone tracks.")
        log.write_text("Blender quit\n")
        self.assertEqual(port_song.last_error(log), "see x.log")


class MotionRows(unittest.TestCase):
    P3 = {"bodies": [
        {"position": 2, "motion": "mot_08_hanayo_0170_kso.bmarc", "restModel": "mod_08_hanayo.bmarc",
         "droppedTracks": ["armL_04", "handR_06", "sensu_mode_root"],
         "droppedKeys": {item["bone"]: item["keys"] for item in HANAYO["dropped"]}},
        {"position": 1, "motion": "mot_02_eli_0170_kso.bmarc", "restModel": "mod_02_eli.bmarc", "droppedTracks": [],
         "droppedKeys": {}},
        {"position": 3, "motion": "mot_09_nico_1480_x.bmarc", "restModel": "mod_09_nico.bmarc",
         "droppedTracks": ["XRefs"], "droppedKeys": {}}]}

    def test_kinds(self):
        self.assertEqual([motion_rows.kind(bone) for bone in (
            "sensu_mode_root", "fan_mode_root", "armL_04", "armR_05", "handL_06", "handR_6", "XRefs",
            "Eli_model_mof_root", "Hanayo_model_root", "armL")],
            ["prop", "prop", "limb", "limb", "limb", "limb", "other", "other", "other", "other"])

    def test_one_dropped_row_per_slot_and_bone_with_the_reason_of_its_kind(self):
        rows, records = motion_rows.dropped_track_rows("0170", self.P3)
        self.assertEqual(records, ["song:0170/slot2/motion/track/armL_04", "song:0170/slot2/motion/track/handR_06",
                                   "song:0170/slot2/motion/track/sensu_mode_root",
                                   "song:0170/slot3/motion/track/XRefs"])
        self.assertEqual({row["state"] for row in rows}, {"dropped"})
        self.assertEqual({row["kind"] for row in rows}, {"motion.track"})
        arm, hand, fan, xrefs = rows
        self.assertTrue(fan["reason"].startswith("Prop motion not ported: no prop model."))
        self.assertIn("the fan (sensu)", fan["reason"])
        self.assertTrue(arm["reason"].startswith("Extra arm/hand bone without a SIFAS bone"))
        self.assertIn("rotation 1889", arm["reason"])
        self.assertIn("mod_08_hanayo.bmarc", hand["reason"])
        self.assertEqual(arm["source"], {"motion": "mot_08_hanayo_0170_kso.bmarc", "restModel": "mod_08_hanayo.bmarc",
                                         "kind": "limb", "keys": {"translation": 26, "rotation": 1889, "scale": 2}})
        self.assertIn("has no bone XRefs", xrefs["reason"])
        self.assertIn("key counts not recorded", xrefs["reason"])

    def test_the_rows_pass_the_ledger_gate_and_an_unlisted_one_is_unmapped(self):
        rows, records = motion_rows.dropped_track_rows("0170", self.P3)
        findings, summary = ledger.gate(records, rows)
        self.assertEqual(findings, [])
        self.assertEqual(summary["states"], {"dropped": 4})
        findings, _ = ledger.gate(records, rows[1:])
        self.assertEqual([item["code"] for item in findings], ["UNMAPPED"])

    def test_a_p3_result_from_before_the_option_drops_nothing(self):
        self.assertEqual(motion_rows.dropped_track_rows("0580", {"bodies": [{"position": 1, "clip": "c"}]}), ([], []))
        self.assertEqual(motion_rows.dropped_track_rows("0580", None), ([], []))


if __name__ == "__main__":
    unittest.main()
