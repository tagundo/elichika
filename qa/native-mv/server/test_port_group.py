"""Tests of the group (more than one slot) P7 route of port_song.py: sifac_port_group_timeline and the noesis lineage pin.

The synthetic tests always run. Two optional real-data checks read originals in place (never committed):
  SIFAC_TEST_GROUP_0220_RUN      a port_song WORK of song 0220 that has finished P6 and P3 (steps/P0,P2,P6.json, src/,
                                 cache/timeline.unity3d, p3/body*.unity3d), e.g. the 12-10 pilot run1
  SIFAC_TEST_GROUP_0220_SHA256   the pilot's P7 output sha256 the route must reproduce byte for byte
  SIFAC_TEST_NOESIS_LINEAGE      tools/ of a noesis-llsifac checkout at 62300fb or later (codex/sifac-group-stage-placement)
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
        with mock.patch.object(port_song, "require_noesis_lineage", return_value=lineage), \
                mock.patch.object(group, "prepare_group_timeline", return_value=(b"T", receipt)) as called:
            found = port_song.p7_timeline(self.run)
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
