"""Tests of sifac_stage_compose.py, the generic per-stage compose of the stage registry (port_song P1).

Synthetic tests: the P1 argument contract (registry composeArgs + the song's positionals), the deterministic child
environment and its data root, the default-off engine options pass-through, the cue table taken from prepare_stage's
own cue tracks, the controller palette refusal, the take storage rule.

One optional real-data test composes Daring (0510) on st011 with the R18c flag set and pins its standalone stage and
canonical motion. Standalone 9f1e2d13: on lineage d6b5f035 the same compose gave 7418342f; the r21 stage rules of
b378d8f2 changed 66 meshes (every UV channel stored as float32), 23 materials and 3 shaders (the point lights by draw
path, the unlit route of candle_mt and sky_mt). Motion 04d8582a: unchanged by b378d8f2. Only this test holds these pins.
It also checks the cue table against the 13 events of the delivered R18c compose (lane ends included). Set
SIFAC_TEST_COMPOSE_0510 to a JSON file with dataRoot, modtools, noesisTools, python and the song inputs btlb, score,
timeline, animator, bscam (duration 97.5, start 256, palette 6 6). It runs the compose in a child process (about 90 s,
peak resident memory about 3 GB).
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
                    "stages": {"st011": {"pac": {"sha256": "a"}, "pickerStage": 1000601,
                                         "ledger": {"path": "l", "sha256": "b"}, "palette": "centre-member",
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

    def test_the_data_root_variable_reaches_the_child_as_an_argument(self):
        # The child gets only PASSED_ENV, so $SIFAC_STAGE_DATA_ROOT is resolved in the parent and passed as --data-root.
        class Exec(Exception):
            pass

        def execve(path, argv, env):
            raise Exec(argv, env)
        with tempfile.TemporaryDirectory() as temp:
            argv = ["--stage", "st011", "--modtools", "/m", "--noesis-tools", "/n", *POSITIONALS[:9],
                    str(Path(temp) / "p1")]
            with mock.patch.dict(os.environ, {registry.DATA_ROOT_ENV: temp}), \
                    mock.patch.object(compose.os, "execve", execve), self.assertRaises(Exec) as caught:
                compose.main(argv)
            child, env = caught.exception.args
            self.assertNotIn(registry.DATA_ROOT_ENV, env)
            self.assertEqual(child[child.index("--data-root") + 1], str(Path(temp).resolve()))
            self.assertEqual(compose.parser().parse_args(child[child.index("--child") + 1:]).data_root,
                             Path(temp).resolve())
            with mock.patch.dict(os.environ, {registry.DATA_ROOT_ENV: str(Path(temp) / "given")}), \
                    mock.patch.object(compose.os, "execve", execve), self.assertRaises(Exec) as caught:
                compose.main(["--data-root", temp, *argv])
            child = caught.exception.args[0]
            self.assertEqual(child.count("--data-root"), 1)
            self.assertEqual(child[child.index("--data-root") + 1], temp)
            with mock.patch.dict(os.environ, {}, clear=True), \
                    self.assertRaisesRegex(compose.ComposeError, "no --data-root given"):
                compose.main(argv)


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
        self.assertEqual(compose.engine_options('{"prepareStage": {}}'), {})
        self.assertEqual(compose.engine_options('{"prepareStage": {"x": 1}}'), {"prepareStage": {"x": 1}})

    def test_shape_is_checked(self):
        for text in ('[]', '{"prepare": {}}', '{"prepareStage": 1}'):
            with self.assertRaises(compose.ComposeError):
                compose.engine_options(text)
        # The cue table is prepare_stage's own, so there is no separate cue compile to pass options to.
        with self.assertRaisesRegex(compose.ComposeError, "no compileCues pass-through"):
            compose.engine_options('{"prepareStage": {}, "compileCues": {"rate": "engine_double"}}')

    def test_keywords_must_be_parameters_and_not_compose_options(self):
        def prepare(root, *, duration=None, engine_rules=None, loop2="lane"):
            return root
        self.assertEqual(compose.engine_keywords({"engine_rules": {"a": 1}}, prepare), {"engine_rules": {"a": 1}})
        with self.assertRaisesRegex(compose.ComposeError, "not parameters"):
            compose.engine_keywords({"engine_song": 1}, prepare)  # retired with ENGINE_SONGS (2026-12-12)
        with self.assertRaisesRegex(compose.ComposeError, "cannot be overridden"):
            compose.engine_keywords({"loop2": "lane"}, prepare)
        with self.assertRaisesRegex(compose.ComposeError, "cannot be overridden"):
            compose.engine_keywords({"duration": 1}, prepare)

    def test_the_installed_prepare_stage_takes_every_compose_keyword(self):
        import inspect
        from sifac_0540_stage import prepare_stage

        parameters = set(inspect.signature(prepare_stage).parameters)
        self.assertLessEqual(compose.COMPOSE_KEYWORDS, parameters)

    def test_the_registry_engine_options_are_prepare_stage_keywords(self):
        """The registry stages' compose.engineOptions (the engine rule set E3) pass engine_keywords unchanged."""
        import json
        from sifac_0540_stage import ENGINE_RULE_SETS, prepare_stage

        document = json.loads((compose.HERE / "data/sifac_stage_registry.json").read_text())
        for stage_id, entry in document["stages"].items():
            options = entry["compose"]["engineOptions"]["prepareStage"]
            self.assertEqual(compose.engine_keywords(options, prepare_stage), options, stage_id)
            self.assertIn(options["engine_rules"], ENGINE_RULE_SETS)


class CuesAndStorage(unittest.TestCase):
    def test_controller_palette_reads(self):
        def event(kind, mode, duration=1.0, cue_id=21):
            return {"duration": duration, "stageSourceCue": {"id": cue_id, "kind": kind, "name": f"c{cue_id}",
                                                             "materialPalette": {"selectorMode": mode}}}
        tracks = [{"events": [event(1, 1), event(1, 0, cue_id=22), event(4, 1, cue_id=23),
                              event(1, 1, duration=0, cue_id=24), {"duration": 1.0}]}]
        self.assertEqual(compose.controller_palette_reads(tracks), {21: "c21"})

    def test_recorded_take_tracks(self):
        import types

        module = types.ModuleType("fake_stage")
        original = lambda stage, tracks, duration, options: ("curves", len(tracks), duration, options)  # noqa: E731
        module._transform_curves = original
        lanes = ["a", "b"]
        with compose.recorded_take_tracks(module) as seen:
            self.assertEqual(module._transform_curves({}, lanes, 9.5, None), ("curves", 2, 9.5, None))
            self.assertEqual(module._transform_curves({}, lanes, 9.5, {"x": 1})[3], {"x": 1})
        self.assertEqual(len(seen), 2)
        self.assertIs(seen[0], lanes)
        self.assertIs(module._transform_curves, original)
        with self.assertRaises(KeyError), compose.recorded_take_tracks(module):
            raise KeyError("x")
        self.assertIs(module._transform_curves, original)

    def test_the_installed_prepare_stage_plays_its_take_tracks_through_transform_curves(self):
        # recorded_take_tracks relies on this seam of the engine-rule file: prepare_stage hands the tracks it plays
        # (take_tracks: its cue compile, with the take lane rules when the profile asks) to _transform_curves, looked
        # up as a module global, and passes no other tracks there.
        import inspect
        import re
        import sifac_0540_stage

        self.assertEqual(list(inspect.signature(sifac_0540_stage._transform_curves).parameters)[:2],
                         ["stage", "tracks"])
        source = inspect.getsource(sifac_0540_stage.prepare_stage)
        calls = re.findall(r"_transform_curves\(\s*(.*?),\s*(\w+),", source, re.S)
        self.assertTrue(calls)
        self.assertEqual({tracks for _, tracks in calls}, {"take_tracks"})
        self.assertIn("take_tracks = tracks", source)

    def test_cue_rows(self):
        tracks = [{"label": "L", "events": [
            {"start": 1.23456, "duration": 2.0, "values": {"animationTake": "t", "laneEnd": 3.0, "other": 1},
             "stageSourceCue": {"id": 23, "kind": 1, "name": "godray", "loopMode": 0, "clip": "godray"}}]}]
        self.assertEqual(compose.cue_rows(tracks), [{"lane": "L", "start": 1.2346, "duration": 2.0,
                                                      "animationTake": "t", "laneEnd": 3.0, "cue.id": 23,
                                                      "cue.kind": 1, "cue.loopMode": 0, "cue.name": "godray"}])

    def test_unit_cue_rows_export_the_commanded_colour(self):
        # a unit stage's rows carry the op fields and the commanded selector (stage_static.UNIT_PALETTE_RULE)
        values = {"animationTake": "101_kaidan_01", "sourceCueKind": 1, "opcode": 201, "sourceCueOrder": [17, 0],
                  "colourCode": 1, "paletteIndex": "controller", "outcomes": [{"type": "sub_animation_unresolved"}]}
        tracks = [{"label": "kaidan", "events": [
            {"start": 0.5, "duration": 1.0, "values": values,
             "stageSourceCue": {"id": 1, "kind": 1, "name": "kaidan_color", "loopMode": 3,
                                "materialPalette": {"selectorMode": 1, "applyMode": 2}}}]}]
        self.assertEqual(compose.cue_rows(tracks, unit=True), [{
            "lane": "kaidan", "start": 0.5, "duration": 1.0, "animationTake": "101_kaidan_01", "sourceCueKind": 1,
            "cue.id": 1, "cue.kind": 1, "cue.loopMode": 3, "cue.name": "kaidan_color", "opcode": 201,
            "sourceCueOrder": [17, 0], "colourCode": 1, "paletteIndex": "controller", "selectorMode": 1,
            "outcomes": ["sub_animation_unresolved"]}])
        self.assertNotIn("selectorMode", compose.cue_rows(tracks)[0])  # an op 299 table is unchanged

    def test_engine_cue_rows_carry_the_source_frame_and_the_ending(self):
        """ENGINE_ROW_FIELDS: P12 matches a BTLB event by its source frame (the BTL fire clock moves the start) and
        reads the ending and its switch frame; a take no consumer plays is named."""
        values = {"sourceFrame": 4430, "sourceTrack": [3, 2], "ending": "success", "endingSwitchFrame": 4430,
                  "speed": 2.0, "sourceCueKind": 3, "kind3Clip": "fade",
                  "takeNotPlayed": {"take": "spot", "reason": "kind3_anmt_fade_clip"}, "fadeValueKeys": [[0, 1]]}
        tracks = [{"label": "L", "events": [{"start": 77.0, "duration": 1.0, "values": values,
                                             "stageSourceCue": {"id": 5, "kind": 3}}]}]
        row, = compose.cue_rows(tracks)
        self.assertEqual({key: row[key] for key in compose.ENGINE_ROW_FIELDS if key in row},
                         {key: values[key] for key in compose.ENGINE_ROW_FIELDS if key in values})
        self.assertNotIn("fadeValueKeys", row)

    def test_stage_ledger_is_labelled_by_its_reason(self):
        unit = {"reason": "unit_stage_commands", "stage": "st101", "options": {}, "activations": 3,
                "activationsByKind": {"1": 3}, "outcomes": {}, "ledger": {"commands": []}, "lasers": {},
                "laneRules": {}, "palette": {}, "gaps": [], "rule": "x", "takes": []}
        self.assertEqual(compose.stage_ledger({"unitStageProgram": unit}),
                         {"kind": "unit", **{key: unit[key] for key in (
                             "reason", "stage", "options", "activations", "activationsByKind", "outcomes", "ledger",
                             "lasers", "laneRules", "palette", "gaps")}})
        budget = {"dropped": [{"take": "t"}]}
        self.assertEqual(compose.stage_ledger({"unitStageProgram": {**unit, "materialBudget": budget}})
                         ["materialBudget"], budget)
        self.assertEqual(compose.stage_ledger({"staticStage": {"reason": "no_op299", "message": "m", "rule": "r"}}),
                         {"kind": "static", "reason": "no_op299", "message": "m"})
        self.assertIsNone(compose.stage_ledger({}))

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

    def test_auto_falls_back_to_stored_on_the_transform_budget(self):
        # bulk 2026-12-12: 0230 / 0530 on st011 stopped here; the unrolled takes are refused by transform_curves
        # before the node alpha budget is reached.
        message = "The stage transform curves need 103759 keys, over MAX_KEYS 100000. Keys are never decimated."
        calls = []

        def refused(form):
            calls.append(form)
            if form == "unrolled":
                raise ValueError(message)
            return form, {}, {}
        result, receipt = compose.prepare_with_storage(refused, "auto")
        self.assertEqual((calls, result[0]), (["unrolled", "stored"], "stored"))
        self.assertEqual(receipt, {"rule": "auto", "used": "stored", "unrolled": {"refused": message}})

    def test_a_stored_refusal_is_not_retried(self):
        def refused(form):
            raise ValueError(f"The stage transform curves need 9 keys ({form})")
        with self.assertRaisesRegex(ValueError, r"\(stored\)"):
            compose.prepare_with_storage(refused, "auto")
        with self.assertRaisesRegex(ValueError, r"\(unrolled\)"):
            compose.prepare_with_storage(refused, "unrolled")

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
    """The registry st011 compose of 0510: the R18c flag set on this lineage (module docstring for the pins)."""
    STANDALONE = "9f1e2d13bdfac405a1282de2a47b8c087915e81567045cff19e4f66cb32efa54"
    MOTION_CANONICAL = "04d8582a05d62e9c4528658fc8c656cf1329736727bad06734d913b48ef286df"
    # The delivered R18c compose's cue table: (cue id, start, duration, lane end, take, clip in). The take lane rules
    # show (godray / grass_ray clip_end, the loop-mode 2 finish-cycle durations), so it is the program that is played.
    R18C_CUES = [(22, 7.5, 16.9, None, None, None), (23, 7.5, 20.0, "clip_end", "godray", 0),
                 (24, 7.5, 20.0, "clip_end", "grass_ray", 0), (26, 7.5, 25.0, None, "flagmove_min", 0.0),
                 (22, 59.05, 15.034, None, None, None), (23, 59.05, 20.0, "clip_end", "godray", 0),
                 (24, 59.05, 15.0, "clip_end", "grass_ray", 0), (26, 59.05, 15.0, None, "flagmove_min", 0.0),
                 (24, 74.05, 23.45, "clip_end", "grass_ray", 0), (25, 74.05, 23.45, None, None, None),
                 (26, 74.05, 23.45, None, "flagmove_min", 2.5), (27, 74.05, 23.45, None, "flagmove_max", 0.0),
                 (35, 74.05, 23.45, None, "chandelier_move", 0.0)]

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
            self.assertEqual([row["phase"] for row in report["phases"]][:4],
                             ["inputs", "load_native", "prepare_stage", "cue_table"])
            self.assertEqual(report["cues"]["source"], "prepare_stage")
            self.assertEqual(sorted(((row["cue.id"], row["start"], row["duration"], row.get("laneEnd"),
                                      row.get("animationTake"), row.get("clipIn")) for row in report["cues"]["events"]),
                                    key=lambda row: (row[1], row[0])), self.R18C_CUES)
            self.assertEqual(report["standaloneStage"]["sha256"], self.STANDALONE)
            motion = json.loads((out / "compose/motion.json").read_text())
            canonical = json.dumps(motion, sort_keys=True, separators=(",", ":"), default=str).encode()
            self.assertEqual(sha256(canonical).hexdigest(), self.MOTION_CANONICAL)
            self.assertEqual(report["takeStorage"], {"rule": "auto", "used": "unrolled"})
            self.assertEqual(report["controllerPalette"], {"argument": [6, 6], "used": [6, 6]})
            self.assertTrue(report["diffusion"]["applied"])
            self.assertEqual(report["toolchain"]["pins"]["noesis"], "dc3088a856a5509cc9eb862c331170b70e899859")
            self.assertEqual(sorted(path.name for path in (out / "layers").iterdir()),
                             ["r6-stage.unity3d", "r6-stage.unity3d.json"])


if __name__ == "__main__":
    unittest.main()
