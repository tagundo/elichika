"""Tests of the group (more than one slot) P7 route of port_song.py: sifac_port_group_timeline and the noesis lineage pin.

The synthetic tests always run. Two optional real-data checks read originals in place (never committed):
  SIFAC_TEST_GROUP_0220_RUN      a port_song WORK of song 0220 that has finished P6 and P3 (steps/P0,P2,P6.json, src/,
                                 cache/timeline.unity3d, p3/body*.unity3d), e.g. the 12-10 pilot run1
  SIFAC_TEST_GROUP_0220_SHA256   the pilot's P7 output sha256 the route must reproduce byte for byte
  SIFAC_TEST_NOESIS_LINEAGE      tools/ of a noesis-llsifac checkout at port_song.NOESIS_LINEAGE or later
  SIFAC_TEST_TEMPLATE_NO_STAGE_SLOT  a plaintext Timeline without a /StageEffect/Expert/Control/ slot, e.g. the stock
                                 12035 asset 1203501 Timeline (17 tracks; stock 10015 asset 1001501 has none either).
                                 Neither is picked as a template: template_candidates takes the max-position asset.
"""
import json
import os
from pathlib import Path
import subprocess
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

GROUP_RUN = os.environ.get("SIFAC_TEST_GROUP_0220_RUN")
GROUP_SHA = os.environ.get("SIFAC_TEST_GROUP_0220_SHA256")
LINEAGE = os.environ.get("SIFAC_TEST_NOESIS_LINEAGE")
NO_SLOT = os.environ.get("SIFAC_TEST_TEMPLATE_NO_STAGE_SLOT")

DETACH = "\ndef _detach_member_scale(raw):\n    return raw, {}\n"


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class NoesisLineage(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.tools = Path(self.folder.name) / "tools"
        self.tools.mkdir()

    def tearDown(self):
        self.folder.cleanup()

    def test_tools_without_the_detach_are_refused_with_the_branch_named(self):
        (self.tools / "sifac_port_timeline.py").write_text("def plan():\n    pass\n")
        with self.assertRaises(port_song.PortError) as caught:
            port_song.require_noesis_lineage(self.tools)
        self.assertIn("codex/sifac-group-stage-placement", str(caught.exception))
        (self.tools / "sifac_port_timeline.py").unlink()
        with self.assertRaises(port_song.PortError):
            port_song.require_noesis_lineage(self.tools)

    def test_a_plain_tree_with_the_detach_passes_without_a_head(self):
        (self.tools / "sifac_port_timeline.py").write_text(DETACH)
        found = port_song.require_noesis_lineage(self.tools)
        self.assertIsNone(found["head"])
        self.assertEqual(found["path"], str(self.tools))

    def test_a_checkout_must_contain_the_lineage_commit(self):
        (self.tools / "sifac_port_timeline.py").write_text(DETACH)
        git(self.folder.name, "init", "-q")
        git(self.folder.name, "add", "-A")
        git(self.folder.name, "commit", "-q", "-m", "x")
        with self.assertRaises(port_song.PortError) as caught:  # a function of the same name on another history
            port_song.require_noesis_lineage(self.tools)
        self.assertIn(port_song.NOESIS_LINEAGE, str(caught.exception))

    def test_a_plain_copy_inside_another_repository_names_it(self):
        git(self.folder.name, "init", "-q")
        (Path(self.folder.name) / "README").write_text("another project\n")
        git(self.folder.name, "add", "README")
        git(self.folder.name, "commit", "-q", "-m", "x")
        (self.tools / "sifac_port_timeline.py").write_text(DETACH)  # untracked copy
        with self.assertRaises(port_song.PortError) as caught:
            port_song.require_noesis_lineage(self.tools)
        self.assertIn("plain copy", str(caught.exception))
        self.assertIn(str(Path(self.folder.name).resolve()), str(caught.exception))

    def test_git_missing_is_a_port_error(self):
        (self.tools / "sifac_port_timeline.py").write_text(DETACH)
        with mock.patch.object(port_song.subprocess, "run", side_effect=FileNotFoundError("git")):
            with self.assertRaisesRegex(port_song.PortError, "git is not installed"):
                port_song.require_noesis_lineage(self.tools)

    @unittest.skipUnless(LINEAGE, "Set SIFAC_TEST_NOESIS_LINEAGE.")
    def test_the_lineage_checkout_passes(self):
        found = port_song.require_noesis_lineage(LINEAGE)
        if found["head"] is not None:
            self.assertEqual(len(found["head"]), 40)


class FakeRun:
    def __init__(self, work, state, config):
        self.work, self.state, self.config = Path(work), state, config

    def path(self, *parts):
        return self.work.joinpath(*parts)


class GroupRoute(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        work = Path(self.folder.name)
        for name in ("p3/body1.unity3d", "p3/body2.unity3d", "cache/timeline.unity3d", "src/cam.bscam"):
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_bytes(b"x")
        state = {"P0": {"music": {"slots": [1, 5], "sourceFrameAtAudioZero": 980.0}},
                 "P2": {"roster": [[1, 1, 100011001], [2, 5, 100051001]], "template": {"liveId": 12035},
                        "fetched": {"body1": {"clipPathId": 1}, "body2": {"clipPathId": 2}}},
                 "P6": {"durationSeconds": 10.0}}
        self.run = FakeRun(work, state, {"song": "0220", "camera": "cam.bscam", "lyrics": "l.btlb", "score": "s.scd",
                                         "tools": {"noesisTools": "N", "elichikaServer": str(HERE)}})

    def tearDown(self):
        self.folder.cleanup()

    def test_a_template_without_a_stage_slot_is_a_typed_refusal(self):
        import sifac_port_group_timeline as group

        lineage = {"path": "N", "sifacPortTimelineSha256": "0", "head": None}
        with mock.patch.object(port_song, "require_noesis_lineage", return_value=lineage), \
                mock.patch.object(group, "prepare_group_timeline", side_effect=group.NoStageSlotError("0 slots")):
            with self.assertRaises(port_song.PortError) as caught:
                port_song.p7_timeline(self.run)
        self.assertIn("12035", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, group.NoStageSlotError)
        self.assertFalse(self.run.path("p7-timeline.unity3d").exists())

    def test_any_other_group_timeline_refusal_is_a_port_error(self):
        import sifac_port_group_timeline as group

        lineage = {"path": "N", "sifacPortTimelineSha256": "0", "head": None}
        with mock.patch.object(port_song, "require_noesis_lineage", return_value=lineage), \
                mock.patch.object(group, "prepare_group_timeline", side_effect=group.GroupTimelineError("body 2")):
            with self.assertRaisesRegex(port_song.PortError, "body 2") as caught:
                port_song.p7_timeline(self.run)
        self.assertIsInstance(caught.exception.__cause__, group.GroupTimelineError)
        self.assertFalse(self.run.path("p7-timeline.unity3d").exists())

    def test_a_timeline_without_binding_info_has_no_stage_slot(self):
        import sifac_port_group_timeline as group

        env = mock.Mock(assets=[mock.Mock(name="asset")])
        graph = (env, {}, {1: "AnimationTrack", 2: "TimelineAsset"}, {}, {1: {}}, set(), {1: "/StageEffect"})
        with mock.patch.object(group, "_graph", return_value=graph):
            with self.assertRaises(group.NoStageSlotError):
                group.stage_clip_slot(b"")

    def test_the_group_route_is_taken_for_more_than_one_slot(self):
        import sifac_port_group_timeline as group

        receipt = {"camera": {"shots": 3, "mutedOffsets": []}, "lips": [], "stageSlot": {}, "scoreLeadMs": 0,
                   "bodies": {}, "disconnectedPost": [], "liveTracks": [], "muted": [1, 2], "memberScale": {},
                   "sha256": "s"}
        lineage = {"path": "N", "sifacPortTimelineSha256": "0", "head": None}
        faced = []
        with mock.patch.object(port_song, "require_noesis_lineage", return_value=lineage), \
                mock.patch.object(port_song, "_face_step",
                                  side_effect=lambda run, raw: faced.append(raw) or (raw, {"face": "stub"})), \
                mock.patch.object(group, "prepare_group_timeline", return_value=(b"T", receipt)) as called:
            found = port_song.p7_timeline(self.run)
        self.assertEqual(faced, [b"T"])  # the face step (F0 and the face cues) runs on the group Timeline
        self.assertEqual(found["face"], "stub")
        self.assertIsNotNone(called.call_args.kwargs["lip_profile"])  # every slot's lips are calibrated
        self.assertEqual(called.call_args.kwargs["slots"], [(1, 1), (2, 5)])
        self.assertEqual(called.call_args.kwargs["source_start"], 980)
        self.assertEqual(self.run.path("p7-timeline.unity3d").read_bytes(), b"T")
        self.assertEqual(found["mutedDonors"], 2)
        self.assertEqual(found["noesis"], lineage)

    def test_the_lineage_is_checked_before_any_route(self):
        with mock.patch.object(port_song, "require_noesis_lineage", side_effect=port_song.PortError("lineage")):
            with self.assertRaises(port_song.PortError):
                port_song.p7_timeline(self.run)
        self.assertFalse(self.run.path("p7-timeline.unity3d").exists())


SLOT = {"cab": "CAB-0123456789abcdef0123456789abcdef", "track": 11, "bindings": -12,
        "trackPath": "/StageEffect/Expert/Control/fx_root"}


class GroupStageCompose(unittest.TestCase):
    """P1 of a group song: the registry compose must run under stage_compose_slot.py and use P7's stage slot."""

    def setUp(self):
        from test_stage_material_blend import brightness_timeline

        self.folder = tempfile.TemporaryDirectory()
        base = Path(self.folder.name)
        ledger = base / "ledger.json"
        ledger.write_text(json.dumps({"records": []}))
        self.compose = base / "compose.sh"
        config = {"song": "0220", "stageBtlb": "stage.btlb", "camera": "camera.bscam",
                  "stage": {"id": "st011", "compose": str(self.compose), "palette": [6, 6], "ledger": str(ledger),
                            "ledgerSha256": port_song.file_sha256(ledger)}}
        self.run = port_song.Run(config, base / "work")
        self.run.state.update({"P0": {"music": {"sourceFrameAtAudioZero": 0}, "score": "s.scd"},
                               "P6": {"durationSeconds": 1.},
                               "P7": {"group": {"stageSlot": {**SLOT, "donorClipStart": 0.0}}}})
        self.run.path("src").mkdir()
        self.run.path("src", "stage.btlb").write_bytes(brightness_timeline([(0, 100)]))

    def tearDown(self):
        self.folder.cleanup()

    def composer(self, printed):
        def compose(command, stdout, **kwargs):
            out = Path(command[-1])
            (out / "compose").mkdir(parents=True)
            (out / "layers").mkdir()
            if printed is not None:
                (out / "compose.log").write_text("start\n" + json.dumps({"stageSlot": printed, "source": "structure"})
                                                 + "\nend\n")
            (out / "compose/report.json").write_text(json.dumps({
                "complete": True, "cues": {"events": []}, "motion": {"sha256": "m"}, "scene": {"scene": "s"},
                "bindings": {"transformBindings": 1, "materialBindings": 0, "nodeAlphaBindings": 0}}))
            (out / "bundles.sha256").write_text("x  compose/timeline.unity3d\n")
            return subprocess.CompletedProcess(command, 0)
        return compose

    def test_a_compose_without_the_slot_runner_is_refused_before_it_runs(self):
        self.compose.write_text("#!/bin/sh\npython compose_generic_stage.py --timeline \"$3\"\n")
        with mock.patch.object(port_song.subprocess, "run") as compose:
            with self.assertRaisesRegex(port_song.PortError, "stage_compose_slot.py"):
                port_song.p1_stage(self.run)
        compose.assert_not_called()

    def test_the_compose_must_print_the_p7_stage_slot(self):
        self.compose.write_text("#!/bin/sh\npython stage_compose_slot.py compose_generic_stage.py\n")
        for printed, error in ((None, "printed no"), ({**SLOT, "track": 99}, "not the P7 template slot")):
            with self.subTest(printed=printed), \
                    mock.patch.object(port_song.subprocess, "run", side_effect=self.composer(printed)):
                with self.assertRaisesRegex(port_song.PortError, error):
                    port_song.p1_stage(self.run)
        upper = self.composer({**SLOT, "cab": SLOT["cab"].upper()})  # the CAB name is compared casefolded
        with mock.patch.object(port_song.subprocess, "run", side_effect=upper):
            found = port_song.p1_stage(self.run)
        self.assertEqual(found["stageSlot"]["trackPath"], SLOT["trackPath"])

    def test_a_solo_compose_is_not_checked(self):
        self.run.state["P7"] = {"solo": {}}
        self.compose.write_text("#!/bin/sh\npython compose_generic_stage.py\n")
        with mock.patch.object(port_song.subprocess, "run", side_effect=self.composer(None)):
            self.assertNotIn("stageSlot", port_song.p1_stage(self.run))

    @unittest.skipUnless(GROUP_RUN, "Set SIFAC_TEST_GROUP_0220_RUN.")
    def test_the_pilot_compose_log_holds_the_p7_slot(self):
        run = Path(GROUP_RUN)
        p7 = json.loads((run / "steps/P7.json").read_text())["result"]["group"]["stageSlot"]
        printed = port_song.compose_stage_slot(run / "p1.log", run / "p1/compose.log")
        self.assertIsNotNone(printed)
        self.assertEqual({key: printed["stageSlot"][key] for key in port_song.SLOT_KEYS},
                         {key: p7[key] for key in port_song.SLOT_KEYS})


class SlotRunner(unittest.TestCase):
    """stage_compose_slot.py sets the template's stage slot for the compose it runs, for the transform clip and for
    the stored stage takes (stage_timeline_takes), whether or not the latter was imported before."""

    def run_slot(self, preload):
        import stage_compose_slot
        import sifac_port_group_timeline as group
        import stage_timeline_transforms as transforms

        import stage_timeline_takes

        if not preload:  # the compose imports a fresh copy; the shared module is put back afterwards
            sys.modules.pop("stage_timeline_takes")
            self.addCleanup(sys.modules.__setitem__, "stage_timeline_takes", stage_timeline_takes)
        pinned = (transforms.TIMELINE_CAB, transforms.TRACK, transforms.BINDINGS, transforms.TRACK_PATH)
        slot = {"cab": "CAB-00000000000000000000000000000001", "track": 7, "bindings": 8,
                "trackPath": "/StageEffect/Expert/Control/x"}
        with tempfile.TemporaryDirectory() as folder:
            timeline, out, script = (Path(folder) / name for name in ("t.unity3d", "out.json", "compose.py"))
            timeline.write_bytes(b"")
            script.write_text("import json, sys\nimport stage_timeline_takes as t, stage_timeline_transforms as s\n"
                              "json.dump([t.TIMELINE_CAB, t.TRACK, s.TIMELINE_CAB, s.TRACK], open(sys.argv[1], 'w'))\n")
            try:
                with mock.patch.object(group, "stage_clip_slot", return_value=slot), \
                        mock.patch.object(sys, "argv", ["stage_compose_slot.py", str(script), str(out),
                                                        "--timeline", str(timeline)]), \
                        mock.patch.object(sys, "path", list(sys.path)), mock.patch("sys.stderr"):
                    stage_compose_slot.main()
                return json.loads(out.read_text())
            finally:
                transforms.TIMELINE_CAB, transforms.TRACK, transforms.BINDINGS, transforms.TRACK_PATH = pinned
                for takes in {sys.modules.get("stage_timeline_takes"), stage_timeline_takes} - {None}:
                    takes.TIMELINE_CAB, takes.TRACK = pinned[:2]

    def test_stored_takes_imported_before_the_run_get_the_slot(self):
        self.assertEqual(self.run_slot(preload=True), ["CAB-00000000000000000000000000000001", 7] * 2)

    def test_stored_takes_imported_by_the_compose_get_the_slot(self):
        self.assertEqual(self.run_slot(preload=False), ["CAB-00000000000000000000000000000001", 7] * 2)


@unittest.skipUnless(NO_SLOT, "Set SIFAC_TEST_TEMPLATE_NO_STAGE_SLOT (a Timeline without a stage slot).")
class NoStageSlotTemplate(unittest.TestCase):
    def test_refused_before_any_edit(self):
        import sifac_port_group_timeline as group

        template = Path(NO_SLOT).read_bytes()
        with self.assertRaises(group.NoStageSlotError):
            group.stage_clip_slot(template)
        with self.assertRaises(group.NoStageSlotError):
            group.prepare_group_timeline(template, [(b"", 1), (b"", 2)], bscam=b"", lyrics=None, score=None,
                                         source_start=0, duration=10.0, slots=[(1, 1), (2, 5)])


REPRO = """
import json, os, sys
from pathlib import Path
paths, run = json.loads(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = paths
from sifac_port_group_timeline import prepare_group_timeline
step = lambda n: json.loads((run / "steps" / f"{n}.json").read_text())["result"]
p0, p2, p6 = step("P0"), step("P2"), step("P6")
config = json.loads((run / "config.json").read_text()) if (run / "config.json").is_file() else {}
camera = config.get("camera") or next(p.name for p in (run / "src").glob("camera_anim_*_00_main.bscam"))
lyrics = config.get("lyrics") or next(p.name for p in (run / "src").glob("score_*_lyrics_*.btlb"))
score = config.get("score") or next(p.name for p in (run / "src").glob("score_*_00_*_ch1.scd"))
slots = [(k, p0["music"]["slots"][k - 1]) for k, _, _ in p2["roster"]]
bodies = [((run / "p3" / f"body{k}.unity3d").read_bytes(), p2["fetched"][f"body{k}"]["clipPathId"])
          for k, _, _ in p2["roster"]]
raw, receipt = prepare_group_timeline((run / "cache/timeline.unity3d").read_bytes(), bodies,
    bscam=(run / "src" / camera).read_bytes(), lyrics=run / "src" / lyrics, score=run / "src" / score,
    source_start=int(p0["music"]["sourceFrameAtAudioZero"]), duration=p6["durationSeconds"], slots=slots)
print(json.dumps({"sha256": receipt["sha256"], "slot": receipt["stageSlot"]["trackPath"], "muted": len(receipt["muted"])}))
"""


@unittest.skipUnless(GROUP_RUN and GROUP_SHA and LINEAGE,
                     "Set SIFAC_TEST_GROUP_0220_RUN, SIFAC_TEST_GROUP_0220_SHA256 and SIFAC_TEST_NOESIS_LINEAGE.")
class Group0220Repro(unittest.TestCase):
    def test_p7_output_is_byte_identical_to_the_pilot(self):
        # A fresh interpreter: the lineage tools must win over any other noesis tree on this process's path.
        paths = [str(HERE), str(ROOT), LINEAGE, *[p for p in sys.path if p and p != LINEAGE]]
        env = {**os.environ, "SIFAC_TOOLS_DIR": LINEAGE, "PYTHONHASHSEED": "0"}
        done = subprocess.run([sys.executable, "-I", "-B", "-c", REPRO, json.dumps(paths), GROUP_RUN], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=1800)
        self.assertEqual(done.returncode, 0, done.stderr[-4000:])
        found = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(found["sha256"], GROUP_SHA)
        self.assertTrue(found["slot"].startswith("/StageEffect/Expert/Control/"))


if __name__ == "__main__":
    unittest.main()
