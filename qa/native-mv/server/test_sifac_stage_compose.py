"""Tests of sifac_stage_compose.py, the generic per-stage compose of the stage registry (port_song P1).

Synthetic tests: the P1 argument contract (registry composeArgs + the song's positionals), the deterministic child
environment, the default-off engine options pass-through, the controller palette refusal, the take storage rule.

One optional real-data test composes Daring (0510) on st011 and pins the R18c standalone stage and motion (lineage
digest fixes-1211/digests/r18c-skin.json, "land-loop"): set SIFAC_TEST_COMPOSE_0510 to a JSON file with dataRoot,
modtools, noesisTools, python and the song inputs btlb, score, timeline, animator, bscam (duration 97.5, start 256,
palette 6 6). It runs the compose in a child process (about 90 s, a few GB).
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

import sifac_stage_compose as compose  # noqa: E402
import sifac_stage_registry as registry  # noqa: E402

POSITIONALS = ["/s/scene_stage.btlb", "/s/score.scd", "/w/p7-timeline.unity3d", "/w/cache/body1.unity3d", "97.5",
               "/s/camera.bscam", "256", "6", "6", "/w/p1"]


class ArgumentContract(unittest.TestCase):
    def test_registry_compose_args_then_the_p1_positionals(self):
        document = {"schema": registry.SCHEMA, "files": {role: {} for role in registry.FILE_ROLES},
                    "stages": {"st011": {"pac": {"sha256": "a"}, "pickerStage": 1000601, "ledger": None,
                                         "ledgerMissing": "x", "palette": "centre-member",
                                         "compose": {"profile": "r18c"}}}}
        with mock.patch.object(registry, "resolve_file", lambda root, item, label: Path(root) / "f"):
            stage = registry.config_entry(document, "st011", root=Path("/d"), slots=[6], python="/py",
                                          tools={"modtools": "/m", "noesisTools": "/n/tools"})
        args = compose.parser().parse_args([*stage["composeArgs"], *POSITIONALS])
        self.assertEqual((args.stage, args.modtools, args.noesis_tools, args.python, args.take_storage),
                         ("st011", Path("/m"), Path("/n/tools"), "/py", "auto"))
        self.assertEqual(args.data_root, Path("/d"))
        self.assertEqual((args.duration, args.start, args.palette_a, args.palette_b), (97.5, 256, 6, 6))
        self.assertEqual((args.btlb, args.outdir), (Path("/s/scene_stage.btlb"), Path("/w/p1")))
        self.assertIsNone(args.engine_options)
        self.assertEqual(stage["palette"], [6, 6])

    def test_palette_none(self):
        args = compose.parser().parse_args(["--stage", "st011", "--modtools", "/m", "--noesis-tools", "/n",
                                            *POSITIONALS[:7], "none", "NONE", "/o"])
        self.assertEqual((args.palette_a, args.palette_b), ("none", "none"))
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            compose.parser().parse_args(["--stage", "st011", "--modtools", "/m", "--noesis-tools", "/n",
                                         *POSITIONALS[:7], "six", "6", "/o"])

    def test_the_compose_runs_under_the_slot_runner(self):
        import port_song

        port_song.require_slot_compose("0220", {"id": "st011", "compose": str(registry.COMPOSE)})

    def test_an_existing_outdir_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(compose.ComposeError, "exists"):
                compose.main(["--stage", "st011", "--modtools", "/m", "--noesis-tools", "/n", *POSITIONALS[:9],
                              temp])


class ChildEnvironment(unittest.TestCase):
    def test_child_command(self):
        environ = {"PATH": "/bin", "HOME": "/h", "TMPDIR": "/t", "PYTHONPATH": "/evil", "PYTHONHASHSEED": "random",
                   "SIFAC_TOOLS_DIR": "/old", "OPENBLAS_NUM_THREADS": "8", "OTHER": "x"}
        argv, env = compose.child_command(["--stage", "st011"], "/py", "/m", "/n/tools", environ)
        self.assertEqual(argv[:5], ["/py", "-P", "-s", "-B", str(Path(compose.__file__).resolve())])
        self.assertEqual(argv[5:], ["--child", "--stage", "st011"])
        self.assertEqual(env, {"PATH": "/bin", "HOME": "/h", "TMPDIR": "/t", "PYTHONHASHSEED": "0",
                               "OPENBLAS_NUM_THREADS": "1", "OPENBLAS_CORETYPE": "Haswell",
                               "SIFAC_TOOLS_DIR": str(Path("/n/tools").resolve()),
                               "PYTHONPATH": os.pathsep.join((str(HERE), str(ROOT), str(Path("/m").resolve())))})


class EngineOptions(unittest.TestCase):
    def test_off_by_default(self):
        self.assertEqual(compose.engine_options(None), {})
        self.assertEqual(compose.engine_options('{"prepareStage": {}, "compileCues": {}}'), {})
        self.assertEqual(compose.engine_options('{"prepareStage": {"x": 1}}'), {"prepareStage": {"x": 1}})

    def test_shape_is_checked(self):
        for text in ('[]', '{"prepare": {}}', '{"prepareStage": 1}'):
            with self.assertRaises(compose.ComposeError):
                compose.engine_options(text)

    def test_keywords_must_be_parameters_and_not_compose_options(self):
        def prepare(root, *, duration=None, engine_song=None, loop2="lane"):
            return root
        self.assertEqual(compose.engine_keywords({"engine_song": {"a": 1}}, prepare), {"engine_song": {"a": 1}})
        with self.assertRaisesRegex(compose.ComposeError, "not parameters"):
            compose.engine_keywords({"engine_rules": 1}, prepare)
        with self.assertRaisesRegex(compose.ComposeError, "cannot be overridden"):
            compose.engine_keywords({"loop2": "lane"}, prepare)
        with self.assertRaisesRegex(compose.ComposeError, "cannot be overridden"):
            compose.engine_keywords({"duration": 1}, prepare)

    def test_the_installed_prepare_stage_takes_every_compose_keyword(self):
        import inspect
        from sifac_0540_stage import prepare_stage

        parameters = set(inspect.signature(prepare_stage).parameters)
        self.assertLessEqual(compose.COMPOSE_KEYWORDS, parameters)


class CuesAndStorage(unittest.TestCase):
    def test_controller_palette_reads(self):
        def event(kind, mode, duration=1.0, cue_id=21):
            return {"duration": duration, "stageSourceCue": {"id": cue_id, "kind": kind, "name": f"c{cue_id}",
                                                             "materialPalette": {"selectorMode": mode}}}
        tracks = [{"events": [event(1, 1), event(1, 0, cue_id=22), event(4, 1, cue_id=23),
                              event(1, 1, duration=0, cue_id=24), {"duration": 1.0}]}]
        self.assertEqual(compose.controller_palette_reads(tracks), {21: "c21"})

    def test_cue_tracks_follow_the_static_stage_route_when_the_tree_has_it(self):
        import types

        calls = []
        compile_cues = lambda raw, cues, **options: calls.append(("compile", sorted(options))) or ["lane"]  # noqa
        with mock.patch.dict(sys.modules, {"stage_static": None}), \
                mock.patch("webtools.core.sifac_stage_program.compile_cues", compile_cues):
            self.assertEqual(compose.cue_tracks(b"t", [], {"duration": 1}, {"loop0": "clip_end"}), (["lane"], None))
        self.assertEqual(calls, [("compile", ["duration", "loop0"])])
        ledger = {"reason": "no_op299"}
        static = types.ModuleType("stage_static")
        static.stage_cue_tracks = lambda raw, cues, **options: calls.append(("static", sorted(options))) or ([], ledger)
        calls.clear()
        with mock.patch.dict(sys.modules, {"stage_static": static}):
            self.assertEqual(compose.cue_tracks(b"t", [], {"duration": 1}, {"loop0": "clip_end"}), ([], ledger))
        self.assertEqual(calls, [("static", ["duration"])])
        static.stage_cue_tracks = lambda raw, cues, **options: calls.append(("static", sorted(options))) or (["x"], None)
        calls.clear()
        with mock.patch.dict(sys.modules, {"stage_static": static}), \
                mock.patch("webtools.core.sifac_stage_program.compile_cues", compile_cues):
            self.assertEqual(compose.cue_tracks(b"t", [], {"duration": 1}, {"loop0": "clip_end"}), (["lane"], None))
        self.assertEqual(calls, [("static", ["duration"]), ("compile", ["duration", "loop0"])])

    def test_explicit_storage(self):
        calls = []
        result, receipt = compose.prepare_with_storage(lambda form: calls.append(form) or (form, {}, {}), "stored")
        self.assertEqual((calls, receipt), (["stored"], {"rule": "stored", "used": "stored"}))

    def test_auto_keeps_unrolled_under_the_budget(self):
        with mock.patch.object(compose, "over_budget", return_value=None):
            result, receipt = compose.prepare_with_storage(lambda form: (form, {}, {}), "auto")
        self.assertEqual((result[0], receipt), ("unrolled", {"rule": "auto", "used": "unrolled"}))

    def test_auto_falls_back_to_stored(self):
        def refused(form):
            if form == "unrolled":
                raise ValueError("The stage clip would hold 104855 keys")
            return form, {}, {}
        result, receipt = compose.prepare_with_storage(refused, "auto")
        self.assertEqual(result[0], "stored")
        self.assertEqual(receipt["unrolled"], {"refused": "The stage clip would hold 104855 keys"})
        budget = {"total": 100001, "maxKeys": 100000}
        with mock.patch.object(compose, "over_budget", return_value=budget):
            result, receipt = compose.prepare_with_storage(lambda form: (form, {}, {}), "auto")
        self.assertEqual((result[0], receipt["unrolled"]), ("stored", {"keyBudget": budget}))

    def test_other_refusals_are_not_retried(self):
        def refused(form):
            raise ValueError("some other refusal")
        with self.assertRaisesRegex(ValueError, "some other"):
            compose.prepare_with_storage(refused, "auto")

    def test_over_budget(self):
        from stage_scene_motion import MAX_KEYS

        keys = [{}] * (MAX_KEYS // 2)
        self.assertIsNone(compose.over_budget({"curves": [{"keys": keys}], "materialCurves": []}))
        found = compose.over_budget({"curves": [{"keys": keys}], "materialCurves": [{"keys": keys}]})
        self.assertEqual(found["total"], 2 * (MAX_KEYS // 2))


@unittest.skipUnless(os.environ.get("SIFAC_TEST_COMPOSE_0510"), "set SIFAC_TEST_COMPOSE_0510 (see module docstring)")
class Daring0510OnSt011(unittest.TestCase):
    """The registry st011 compose of 0510 reproduces the R18c standalone stage and motion (land-loop pins)."""
    STANDALONE = "7418342f0a8283ba74e303e00e8c9dcdb08075fbe294b30343603e1033123295"
    MOTION_CANONICAL = "04d8582a05d62e9c4528658fc8c656cf1329736727bad06734d913b48ef286df"

    def test_reproduces_r18c(self):
        from hashlib import sha256

        spec = json.loads(Path(os.environ["SIFAC_TEST_COMPOSE_0510"]).read_text())
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "p1"
            done = subprocess.run(
                [spec["python"], "-I", "-B", str(Path(compose.__file__).resolve()), "--stage", "st011",
                 "--data-root", spec["dataRoot"], "--modtools", spec["modtools"], "--noesis-tools",
                 spec["noesisTools"], "--python", spec["python"], spec["btlb"], spec["score"], spec["timeline"],
                 spec["animator"], "97.5", spec["bscam"], "256", "6", "6", str(out)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd="/", timeout=3600)
            self.assertEqual(done.returncode, 0, done.stdout[-3000:])
            self.assertIn('{"stageSlot"', done.stdout)
            report = json.loads((out / "compose/report.json").read_text())
            self.assertTrue(report["complete"])
            self.assertEqual(report["standaloneStage"]["sha256"], self.STANDALONE)
            motion = json.loads((out / "compose/motion.json").read_text())
            canonical = json.dumps(motion, sort_keys=True, separators=(",", ":"), default=str).encode()
            self.assertEqual(sha256(canonical).hexdigest(), self.MOTION_CANONICAL)
            self.assertEqual(report["takeStorage"], {"rule": "auto", "used": "unrolled"})
            self.assertEqual(report["controllerPalette"], {"argument": [6, 6], "used": [6, 6]})
            self.assertTrue(report["diffusion"]["applied"])
            self.assertEqual(report["toolchain"]["pins"]["noesis"], "0408763b2f75250d2c806452fc0dca9ecc49d2a6")
            self.assertEqual(sorted(path.name for path in (out / "layers").iterdir()),
                             ["r6-stage.unity3d", "r6-stage.unity3d.json"])


if __name__ == "__main__":
    unittest.main()
