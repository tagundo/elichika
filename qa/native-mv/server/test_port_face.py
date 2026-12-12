"""Tests of the D10 face step of port_song.py (sifac_port_face): options, inert hooks, the ModTools probe, gate G-FACE.

The synthetic tests always run (fake ModTools trees in a fresh interpreter). Optional real-data checks read originals
in place (never committed):
  SIFAC_TEST_FACE_MODTOOLS   a ModTools tree with the D10 face options (lineage 571e5e1 or later)
  SIFAC_TEST_RESEARCH_ZIP    the SIFAC research ZIP (common.pac and the chr/cNN/motion blink morphs)
  SIFAC_TEST_FACE_RUNS       CONFIG:WORK[,CONFIG:WORK]: port_song configs and WORKs that finished P7 with every face
                             option off (steps/P0,P2,P6.json, src/, src-index.json, p7-timeline.unity3d), e.g. 0580 and
                             0220; the qa profile is applied to a copy and G-FACE must pass, and fail when tampered with.
                             A song whose gaze lane is too short for the qa cues (0580: gazeWeights) must be refused
                             with the clip-count message, and then pass with gazeWeights off
  SIFAC_TEST_GROUP_0220_RUN, SIFAC_TEST_GROUP_0220_SHA256, SIFAC_TEST_NOESIS_LINEAGE, SIFAC_TEST_GROUP_0220_CONFIG
                             (as test_port_group): port_song's own group P7 with no face setting reproduces the pilot
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import port_song  # noqa: E402
import sifac_port_face as face  # noqa: E402

FACE_MODTOOLS = os.environ.get("SIFAC_TEST_FACE_MODTOOLS")
RESEARCH_ZIP = os.environ.get("SIFAC_TEST_RESEARCH_ZIP")
FACE_RUNS = [item.split(":", 1) for item in os.environ.get("SIFAC_TEST_FACE_RUNS", "").split(",") if item]
GROUP_RUN = os.environ.get("SIFAC_TEST_GROUP_0220_RUN")
GROUP_SHA = os.environ.get("SIFAC_TEST_GROUP_0220_SHA256")
LINEAGE = os.environ.get("SIFAC_TEST_NOESIS_LINEAGE")
GROUP_CONFIG = os.environ.get("SIFAC_TEST_GROUP_0220_CONFIG")
ZIP = "/research.zip"


def config(**face_setting):
    base = {"song": "0580", "inputs": {"intake": {"researchZip": ZIP}, "restModels": {"5": "mod_05_rin.bmarc"}}}
    return {**base, **({"face": face_setting} if face_setting else {})}


class Options(unittest.TestCase):
    def test_no_setting_and_profile_off_are_off(self):
        self.assertIsNone(face.resolve(config()))
        self.assertIsNone(face.resolve(config(profile="off")))
        self.assertIsNone(face.resolve(config(options={"gaze": False, "timerBlinks": False})))

    def test_qa_profile_turns_every_option_on(self):
        spec = face.resolve(config(profile="qa"))
        self.assertEqual(spec["options"], {"blinks": True, "timerBlinks": {"dtPerFrame": 1, "enableFrame": 0},
                                           "gaze": True, "gazeWeights": True, "gazeMemberTargets": True,
                                           "gazeLowerDiagonals": True, "gazeSpeed": True, "gazeSourceTiming": True})
        self.assertEqual((spec["researchZip"], spec["blinkMix"], spec["seed"]), (ZIP, "source", "song * 100 + chara"))
        self.assertEqual(face.seed("0580", 5), 58005)

    def test_every_default_is_off(self):
        self.assertFalse(any(face.DEFAULTS.values()))
        self.assertEqual(set(face.DEFAULTS), set(face.OPTION_KEYS))

    def test_single_options_and_overrides(self):
        spec = face.resolve(config(options={"gaze": True}, researchZip="/other.zip"))
        self.assertEqual([key for key, value in spec["options"].items() if value], ["gaze"])
        self.assertEqual(spec["researchZip"], "/other.zip")
        spec = face.resolve(config(profile="qa", options={"timerBlinks": False, "gazeSpeed": False}))
        self.assertEqual([key for key, value in spec["options"].items() if not value], ["timerBlinks", "gazeSpeed"])

    def test_refusals(self):
        cases = [({"blinkMix": "source"}, "blinkMix is not a face option"),
                 ({"options": {"blinkMix": "sifas_threshold"}}, "'sifas_threshold' mix was proven wrong"),
                 ({"profile": "all"}, "unknown face profile"),
                 ({"mode": "qa"}, "unknown face config keys"),
                 ({"options": {"eyes": True}}, "unknown face options"),
                 ({"options": {"gaze": 1}}, "must be true or false"),
                 ({"options": {"gazeWeights": True}}, "need the gaze option"),
                 ({"options": {"timerBlinks": True}}, "needs exactly"),
                 ({"options": {"timerBlinks": {"dtPerFrame": 1}}}, "needs exactly"),
                 ({"options": {"timerBlinks": {"dtPerFrame": 0, "enableFrame": 0}}}, "dtPerFrame"),
                 ({"options": {"timerBlinks": {"dtPerFrame": 1, "enableFrame": "0"}}}, "enableFrame")]
        for setting, message in cases:
            with self.subTest(setting=setting), self.assertRaisesRegex(face.FaceError, message):
                face.resolve(config(**setting))
        with self.assertRaisesRegex(face.FaceError, "research ZIP"):
            face.resolve({"song": "0580", "inputs": {}, "face": {"profile": "qa"}})
        with self.assertRaisesRegex(face.FaceError, "must be an object"):
            face.resolve({"face": "qa"})

    def test_profile_config(self):
        base = config()
        self.assertIs(face.profile_config(base, "off"), base)
        self.assertEqual(face.profile_config(base, "qa")["face"], {"profile": "qa"})
        self.assertNotIn("face", base)
        with self.assertRaisesRegex(face.FaceError, "already names"):
            face.profile_config(config(profile="off"), "qa")

    def test_chara_btlb_is_the_songs_own(self):
        entries = ["0580.pac/timeline.pac/scene_chara_0580_00.btlb", "0580.pac/timeline.pac/scene_stage_0580_00.btlb"]
        self.assertEqual(face.chara_btlb({}, "0580", entries), "scene_chara_0580_00.btlb")
        with self.assertRaisesRegex(face.FaceError, "exactly one"):
            face.chara_btlb({}, "0580", entries + ["x/scene_chara_0580_00.btlb"])
        with self.assertRaisesRegex(face.FaceError, "exactly one"):
            face.chara_btlb({}, "1390", entries)
        with self.assertRaisesRegex(face.FaceError, "is not"):
            face.chara_btlb({"charaBtlb": "scene_chara_0570_00.btlb"}, "0580", entries)


class InertHooks(unittest.TestCase):
    """With no face option on, port_song's P7 inputs, outputs, bytes, ledger and gates are what they were."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        work = Path(self.tmp.name)
        (work / "src").mkdir()
        (work / "src-index.json").write_text(json.dumps({"entries": ["0580.pac/timeline.pac/scene_chara_0580_00.btlb"]}))
        (work / "src" / "scene_chara_0580_00.btlb").write_bytes(b"btlb")
        self.config = {**config(), "camera": "c.bscam", "lyrics": "l.btlb", "stageBtlb": "s.btlb", "stage": {},
                       "buildEpoch": 0, "stock": "/stock", "inputs": {"p0": str(work), "intake": {"researchZip": ZIP},
                                                                       "restModels": {"5": "mod_05_rin.bmarc"}}}

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self, conf):
        run = port_song.Run(conf, Path(self.tmp.name) / "work")
        (run.path("src")).mkdir(exist_ok=True)
        (run.path("src-index.json")).write_text((Path(self.tmp.name) / "src-index.json").read_text())
        (run.path("src", "scene_chara_0580_00.btlb")).write_bytes(b"btlb")
        run.state.update(P0={"music": {}}, P2={"roster": [(1, 5, 1)]}, P3={}, P6={"durationSeconds": 1.})
        step, = [item for item in port_song.step_plan(run) if item[0] == "P7"]
        return run, step[1](), step[2]()

    def test_p7_plan_without_face_is_unchanged(self):
        _, inputs, outputs = self.plan(self.config)
        self.assertEqual(sorted(inputs), ["P6", "body", "camera", "lyrics", "template"])
        self.assertEqual(outputs, ["p7-timeline.unity3d"])
        _, inputs_off, _ = self.plan({**self.config, "face": {"profile": "off"}})
        self.assertEqual(sorted(inputs_off), sorted(inputs))

    def test_p7_plan_with_face_adds_its_inputs_and_receipt(self):
        _, inputs, outputs = self.plan({**self.config, "face": {"profile": "qa"}})
        self.assertEqual(sorted(inputs), ["P6", "body", "camera", "charaBtlb", "face", "lyrics", "template"])
        self.assertEqual(json.loads(inputs["face"])["profile"], "qa")
        self.assertEqual(outputs, ["p7-timeline.unity3d", "p7-face.json"])

    def test_step_ledger_and_gate_hooks_do_nothing_when_off(self):
        run, _, _ = self.plan(self.config)
        raw = b"timeline bytes"
        out, extra = port_song._face_step(run, raw)
        self.assertIs(out, raw)
        self.assertEqual(extra, {})
        run.state["P7"] = {"solo": {}}
        rows, enumerated, donors = [{"record": "r"}], ["r"], [{"track": "/t"}]
        self.assertEqual(port_song._face_ledger(run, "0580", rows, enumerated, donors), (rows, enumerated, donors))
        self.assertIs(port_song._face_ledger(run, "0580", rows, enumerated, donors)[0], rows)
        self.assertEqual(port_song._face_gate(run), [])

    def test_face_profile_goes_with_song(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            port_song.main(["config.json", "work", "--face-profile", "qa"])

    def test_derived_config_gets_the_profile_only_when_asked(self):
        import sifac_port_config

        derived = {"song": "0580", "inputs": {"intake": {"researchZip": ZIP}}}
        texts = {}
        for name, extra in (("plain", {}), ("off", {"face_profile": "off"}), ("qa", {"face_profile": "qa"})):
            args = argparse.Namespace(song="0580", stage="st011", host=Path("/host.json"), stages=None, revision=1,
                                      **extra)
            work = Path(self.tmp.name) / name / "w"  # one WORK name: inputs.p0 ends with it
            with mock.patch.object(sifac_port_config, "load_json",
                                   return_value={"stages": "/s.json", "songsJson": "/x", "dataRoot": "/d"}), \
                    mock.patch.object(sifac_port_config, "derive", return_value=json.loads(json.dumps(derived))):
                port_song.derive_config(args, work)
            texts[name] = json.loads((work / "config.json").read_text())
        self.assertEqual(texts["plain"], texts["off"])
        self.assertNotIn("face", texts["plain"])
        self.assertEqual(texts["qa"]["face"], {"profile": "qa"})


FAKE_FACE = "def read_performer_timeline(raw, *, performer_id):\n    raise AssertionError\n"
OLD_EYES = textwrap.dedent('''
    def blink_cues(timeline, presets, animation, *, audio_lead, duration): pass
    def gaze_cues(timeline, *, audio_lead, duration): pass
    def patch_timeline(raw, name, *, blinks, gaze, member_slot): pass
''')
NEW_EYES = textwrap.dedent('''
    SOURCE_END_ADVANCE_FRAMES = 180 * 60 / 1000
    BLINK_TIMER_RATE = .8
    _DIRECTIONS = {0: 31, 1: 35, 2: 33, 4: 32, 6: 34, 7: 36}
    _LOWER_DIAGONALS = {3: (33, 32), 5: (32, 34)}
    THRESHOLD = False
    def blink_cues(timeline, presets, animation, *, audio_lead, duration): pass
    def timer_blink_cues(timeline, presets, layers, animation, *, audio_lead, duration, dt_per_frame, enable_frame,
                         seed, layer_indices=None): pass
    def merge_blink_cues(authored, timer): pass
    def cast_look_targets(cast, slot_members): pass
    def gaze_cues(timeline, *, audio_lead, duration, weights=False, member_targets=None, lower_diagonals=False,
                  speed=False, source_timing=False): pass
    def _approach_curve(speed, length, *, falling):
        return [(0., 0.), (1., 1.)]
    def patch_timeline(raw, name, *, blinks, gaze, member_slot, blink_mix="source"):
        if blink_mix != "source" and not THRESHOLD:
            raise ValueError("Only the source blink mix is supported.")
''')
PROBE = textwrap.dedent('''
    import json, sys
    sys.path[:0] = json.loads(sys.argv[1])
    import sifac_port_face as face
    try:
        print(json.dumps({"ok": face.require_modtools(sys.argv[2])}))
    except face.FaceError as error:
        print(json.dumps({"refused": str(error)}))
''')
ANCHOR = textwrap.dedent('''
    import json, sys
    sys.path[:0] = json.loads(sys.argv[1])
    import sifac_port_face as face
    events = [{"opcode": 10, "index": 0, "sourceFrame": 600, "sourceDuration": 60, "values": {"presetId": 7,
                                                                                            "playbackRate": 1.}},
              {"opcode": 21, "index": 1, "sourceFrame": 120, "sourceDuration": 300,
               "values": {"lookType": 0, "lookParamX": 0, "lookTarget": 0}},
              {"opcode": 21, "index": 2, "sourceFrame": 900, "sourceDuration": 120,
               "values": {"lookType": 2, "lookParamX": 3, "lookTarget": 0}},
              {"opcode": 22, "index": 3, "sourceFrame": 200, "sourceDuration": 50, "values": {"eyeControlValue": 150}}]
    presets = {7: [{"facialId": 100, "weight": 1.}]}
    morph = {"endFrame": 12, "fps": 60}
    lead = 1000
    t = lambda frame: lead / 1000 + frame / 60
    options = {"timerBlinks": {"dtPerFrame": 1, "enableFrame": 0}}
    good = {"blinks": [{"start": t(600), "stop": t(612), "weight": 1., "curve": []},
                       {"start": t(700), "stop": t(712), "weight": 1., "index": 1, "facialId": 1100, "curve": []}],
            "gaze": [{"sourceEvent": 1, "start": t(120), "stop": t(200), "target": 21},
                     {"sourceEvent": 1, "start": t(200), "stop": t(250 - 10.8) + .05, "target": 21,
                      "weightForDirection": 1., "timing": {"easeOut": .05}},
                     {"sourceEvent": 2, "start": t(900), "stop": t(1020), "target": 33},
                     {"sourceEvent": 2, "start": t(900), "stop": 30., "target": 32}],
            "coverage": {}}
    bad = json.loads(json.dumps(good))
    bad["blinks"][0]["start"] += .5 / 60
    bad["blinks"][1]["start"] += .5 / 60
    bad["gaze"][0]["start"] += .5 / 60
    bad["gaze"][1]["stop"] += .5 / 60
    bad["gaze"][2]["target"] = 31
    long = json.loads(json.dumps(good))
    long["blinks"][0]["stop"] += 1 / 60
    found = {name: face.anchoring(entry, {"events": events}, presets, morph, lead=lead, duration=30.,
                                  options=options) for name, entry in (("good", good), ("bad", bad), ("long", long))}
    print(json.dumps(found))
''')


def fake_modtools(root, eyes):
    core = Path(root) / "webtools" / "core"
    core.mkdir(parents=True)
    (core.parent / "__init__.py").write_text("")
    (core / "__init__.py").write_text("")
    (core / "sifac_native_face.py").write_text(FAKE_FACE)
    (core / "sifac_native_eye_binding.py").write_text(eyes)
    return Path(root)


def fresh(script, *args):
    done = subprocess.run([sys.executable, "-I", "-B", "-c", script, *args], capture_output=True, text=True,
                          timeout=600)
    if done.returncode != 0:
        raise AssertionError(done.stderr[-4000:])
    return json.loads(done.stdout.strip().splitlines()[-1])


class ModToolsProbe(unittest.TestCase):
    def probe(self, eyes):
        with tempfile.TemporaryDirectory() as tmp:
            root = fake_modtools(tmp, eyes)
            return fresh(PROBE, json.dumps([str(root), str(HERE)]), str(root))

    def test_modtools_without_the_face_options_is_refused(self):
        found = self.probe(OLD_EYES)
        self.assertIn("timer_blink_cues", found["refused"])
        self.assertIn("571e5e1", found["refused"])

    def test_modtools_that_still_takes_the_threshold_mix_is_refused(self):
        found = self.probe(NEW_EYES.replace("THRESHOLD = False", "THRESHOLD = True"))
        self.assertIn("sifas_threshold", found["refused"])

    def test_timer_parameters_must_be_stated(self):
        found = self.probe(NEW_EYES.replace("enable_frame,\n", "enable_frame=0,\n"))
        self.assertIn("without defaults", found["refused"])

    def test_current_lineage_passes(self):
        found = self.probe(NEW_EYES)
        self.assertIn("ok", found, found)
        self.assertIsNone(found["ok"]["head"])

    def test_anchoring_keeps_frame_exact_cues_and_flags_shifted_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = fake_modtools(tmp, NEW_EYES)
            found = fresh(ANCHOR, json.dumps([str(root), str(HERE)]))
        self.assertEqual(found["good"], [])
        bad = " | ".join(found["bad"])
        for text in ("blink 0: start frame", "timer blink 1: start frame", "gaze 0: start frame",
                     "gaze 1: core stop frame", "gaze 2: target 31"):
            self.assertIn(text, bad)
        self.assertEqual(len(found["bad"]), 5, found["bad"])
        self.assertEqual(found["long"], ["blink 0: longer than its op 10 morph"])


APPLY = textwrap.dedent('''
    import json, shutil, sys
    from pathlib import Path
    sys.path[:0] = json.loads(sys.argv[1])
    conf_path, work_src, out = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    conf = json.loads(conf_path.read_text())
    conf["tools"].update(elichikaServer=json.loads(sys.argv[1])[0], elichika=json.loads(sys.argv[1])[1],
                         modtools=sys.argv[5])
    conf["face"] = {"profile": "qa", "researchZip": sys.argv[6]}
    import port_song, sifac_port_face as face
    (out / "src").symlink_to(work_src / "src")
    shutil.copy2(work_src / "src-index.json", out / "src-index.json")
    run = port_song.Run(conf, out)
    for step in ("P0", "P2", "P6"):
        run.state[step] = json.loads((work_src / "steps" / f"{step}.json").read_text())["result"]
    report = {}
    with port_song.tool_environment(conf):
        raw = (work_src / "p7-timeline.unity3d").read_bytes()
        try:
            patched, summary = face.apply(run, raw, face.resolve(conf), run.path("src", port_song.score_name(run)))
        except face.FaceError as error:  # a lane too short for the cues: no clip is added
            report["refused"] = str(error)
            conf["face"]["options"] = {"gazeWeights": False}
            patched, summary = face.apply(run, raw, face.resolve(conf), run.path("src", port_song.score_name(run)))
        report.update(summary=summary, clean=face.gate(patched, out, conf))
        import UnityPy
        receipt = json.loads((out / "p7-face.json").read_text())
        slot = next(entry for entry in receipt["slots"] if "lanes" in entry)
        env = UnityPy.load(patched)
        track, = [obj for obj in env.objects if obj.path_id == slot["lanes"]["gaze"]["pathId"]]
        tree = track.read_typetree()
        tree["m_Clips"][0]["m_Start"] += 1 / 120
        track.save_typetree(tree)
        report["movedClip"] = face.gate(env.file.save(packer="lz4"), out, conf)
        slot["gaze"][0]["start"] += .5 / 60
        (out / "p7-face.json").write_text(json.dumps(receipt))
        report["movedCue"] = face.gate(patched, out, conf)
    print(json.dumps(report))
''')


@unittest.skipUnless(FACE_MODTOOLS and RESEARCH_ZIP and FACE_RUNS,
                     "set SIFAC_TEST_FACE_MODTOOLS, SIFAC_TEST_RESEARCH_ZIP and SIFAC_TEST_FACE_RUNS")
class RealSongs(unittest.TestCase):
    def test_qa_profile_passes_g_face_and_tampering_fails_it(self):
        for conf, work in FACE_RUNS:
            with self.subTest(work=work), tempfile.TemporaryDirectory() as tmp:
                lineage = json.loads(Path(conf).read_text())["tools"]["noesisTools"]
                paths = [str(HERE), str(ROOT), FACE_MODTOOLS, lineage]
                env = {**os.environ, "SIFAC_TOOLS_DIR": lineage, "PYTHONHASHSEED": "0"}
                done = subprocess.run([sys.executable, "-I", "-B", "-c", APPLY, json.dumps(paths), conf, work, tmp,
                                       FACE_MODTOOLS, RESEARCH_ZIP], env=env, capture_output=True, text=True,
                                      timeout=1800)
                self.assertEqual(done.returncode, 0, done.stderr[-4000:])
                report = json.loads(done.stdout.strip().splitlines()[-1])
                if "refused" in report:  # 0580: gazeWeights splits the gaze into more cues than the lane's clips
                    self.assertRegex(report["refused"], r"gaze: \d+ cues, the template lane has \d+ clips")
                    self.assertIn("camera copies", report["refused"])
                    self.assertFalse(report["summary"]["options"]["gazeWeights"])
                self.assertTrue(report["clean"]["pass"], report["clean"]["findings"])
                self.assertTrue(all(slot["rederived"] for slot in report["clean"]["slots"]))
                self.assertFalse(report["movedClip"]["pass"])
                self.assertTrue(any("gaze clip 0" in text for text in report["movedClip"]["findings"]))
                self.assertFalse(report["movedCue"]["pass"])
                moved = " | ".join(report["movedCue"]["findings"])
                self.assertIn("re-derived", moved)
                self.assertIn("gaze 0: start frame", moved)


REPRO = textwrap.dedent('''
    import json, sys
    from pathlib import Path
    sys.path[:0] = json.loads(sys.argv[1])
    conf, work_src, out = json.loads(Path(sys.argv[2]).read_text()), Path(sys.argv[3]), Path(sys.argv[4])
    import port_song
    import webtools
    conf["tools"].update(elichikaServer=json.loads(sys.argv[1])[0], elichika=json.loads(sys.argv[1])[1],
                         noesisTools=sys.argv[5], modtools=str(Path(webtools.__file__).resolve().parents[1]))
    conf.pop("face", None)
    for name in ("src", "cache", "p3"):
        (out / name).symlink_to(work_src / name)
    run = port_song.Run(conf, out)
    for step in ("P0", "P2", "P3", "P6"):
        run.state[step] = json.loads((work_src / "steps" / f"{step}.json").read_text())["result"]
    with port_song.tool_environment(conf):
        result = port_song.p7_timeline(run)
    print(json.dumps({"sha256": result["sha256"], "face": "face" in result,
                      "files": sorted(path.name for path in out.iterdir())}))
''')


@unittest.skipUnless(GROUP_RUN and GROUP_SHA and LINEAGE and GROUP_CONFIG,
                     "set SIFAC_TEST_GROUP_0220_RUN, _SHA256, _CONFIG and SIFAC_TEST_NOESIS_LINEAGE")
class DefaultOffGroupRepro(unittest.TestCase):
    def test_port_song_group_p7_without_face_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [str(HERE), str(ROOT), LINEAGE, *[p for p in sys.path if p and p != LINEAGE]]
            env = {**os.environ, "SIFAC_TOOLS_DIR": LINEAGE, "PYTHONHASHSEED": "0"}
            done = subprocess.run([sys.executable, "-I", "-B", "-c", REPRO, json.dumps(paths), GROUP_CONFIG,
                                   GROUP_RUN, tmp, LINEAGE], env=env, capture_output=True, text=True, timeout=1800)
            self.assertEqual(done.returncode, 0, done.stderr[-4000:])
            found = json.loads(done.stdout.strip().splitlines()[-1])
            self.assertEqual(found["sha256"], GROUP_SHA)
            self.assertFalse(found["face"])
            self.assertNotIn("p7-face.json", found["files"])
            self.assertNotIn("face", found["files"])


if __name__ == "__main__":
    unittest.main()
