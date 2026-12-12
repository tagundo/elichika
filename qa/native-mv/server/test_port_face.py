"""Tests of the face step of port_song.py (sifac_port_face): profiles, hooks, the ModTools probe, F0, gate G-FACE.

The synthetic tests always run (fake ModTools trees in a fresh interpreter). Optional real-data checks read originals
in place (never committed):
  SIFAC_TEST_FACE_MODTOOLS   a ModTools tree with the D10 face options (lineage 571e5e1 or later)
  SIFAC_TEST_RESEARCH_ZIP    the SIFAC research ZIP (common.pac, the chr/cNN/motion blink and expression morphs)
  SIFAC_TEST_FACE_RUNS       CONFIG:WORK[,CONFIG:WORK]: port_song configs and WORKs that finished P7 (steps/P0,P2,P6
                             .json, src/, src-index.json, p7-timeline.unity3d); the base profile is applied again to a
                             copy and G-FACE must pass, and fail when a clip or a recorded cue is moved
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
import sifac_port_rows as rows_module  # noqa: E402

FACE_MODTOOLS = os.environ.get("SIFAC_TEST_FACE_MODTOOLS")
RESEARCH_ZIP = os.environ.get("SIFAC_TEST_RESEARCH_ZIP")
FACE_RUNS = [item.split(":", 1) for item in os.environ.get("SIFAC_TEST_FACE_RUNS", "").split(",") if item]
ZIP = "/research.zip"
BASE = {"blinks": True, "timerBlinks": {"dtPerFrame": 1, "enableFrame": 0}, "expressions": True, "gaze": True,
        "gazeWeights": True, "gazeMemberTargets": True, "gazeLowerDiagonals": True, "gazeSpeed": True,
        "gazeSourceTiming": True}


def config(**face_setting):
    base = {"song": "0580", "inputs": {"intake": {"researchZip": ZIP}, "restModels": {"5": "mod_05_rin.bmarc"}}}
    return {**base, **({"face": face_setting} if face_setting else {})}


class Options(unittest.TestCase):
    def test_default_is_the_base_profile(self):
        spec = face.resolve(config())
        self.assertEqual((spec["profile"], spec["options"]), ("base", BASE))
        self.assertEqual((spec["researchZip"], spec["blinkMix"], spec["seed"], spec["rule"]),
                         (ZIP, "source", "song * 100 + chara", face.RULE))
        self.assertEqual(face.seed("0580", 5), 58005)

    def test_off_keeps_only_f0_and_qa_has_no_expressions(self):
        spec = face.resolve(config(profile="off"))
        self.assertFalse(face.active(spec))
        self.assertIsNone(spec["researchZip"])
        self.assertEqual(face.resolve({"face": {"profile": "off"}})["profile"], "off")  # no research ZIP needed
        qa = face.resolve(config(profile="qa"))["options"]
        self.assertEqual(qa, {**BASE, "expressions": False})

    def test_every_option_default_is_off_without_a_profile(self):
        self.assertFalse(any(face.DEFAULTS.values()))
        self.assertEqual(set(face.DEFAULTS), set(face.OPTION_KEYS))

    def test_single_options_and_overrides(self):
        spec = face.resolve(config(profile="off", options={"gaze": True}, researchZip="/other.zip"))
        self.assertEqual([key for key, value in spec["options"].items() if value], ["gaze"])
        self.assertEqual(spec["researchZip"], "/other.zip")
        spec = face.resolve(config(options={"timerBlinks": False, "gazeSpeed": False}))
        self.assertEqual([key for key, value in spec["options"].items() if not value], ["timerBlinks", "gazeSpeed"])

    def test_refusals(self):
        cases = [({"blinkMix": "source"}, "blinkMix is not a face option"),
                 ({"options": {"blinkMix": "sifas_threshold"}}, "'sifas_threshold' mix was proven wrong"),
                 ({"profile": "all"}, "unknown face profile"),
                 ({"mode": "qa"}, "unknown face config keys"),
                 ({"options": {"eyes": True}}, "unknown face options"),
                 ({"options": {"gaze": 1}}, "must be true or false"),
                 ({"profile": "off", "options": {"gazeWeights": True}}, "need the gaze option"),
                 ({"options": {"timerBlinks": True}}, "needs exactly"),
                 ({"options": {"timerBlinks": {"dtPerFrame": 1}}}, "needs exactly"),
                 ({"options": {"timerBlinks": {"dtPerFrame": 0, "enableFrame": 0}}}, "dtPerFrame"),
                 ({"options": {"timerBlinks": {"dtPerFrame": 1, "enableFrame": "0"}}}, "enableFrame")]
        for setting, message in cases:
            with self.subTest(setting=setting), self.assertRaisesRegex(face.FaceError, message):
                face.resolve(config(**setting))
        with self.assertRaisesRegex(face.FaceError, "research ZIP"):
            face.resolve({"song": "0580", "inputs": {}})
        with self.assertRaisesRegex(face.FaceError, "must be an object"):
            face.resolve({"face": "qa"})

    def test_profile_config(self):
        base = config()
        self.assertIs(face.profile_config(base, "base"), base)
        self.assertEqual(face.profile_config(base, "off")["face"], {"profile": "off"})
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


class Hooks(unittest.TestCase):
    """P7 carries the lip and face rule versions (old WORKs redo P7) and writes their receipts."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = {**config(), "camera": "c.bscam", "lyrics": "l.btlb", "stageBtlb": "s.btlb", "stage": {},
                       "buildEpoch": 0, "stock": "/stock",
                       "inputs": {"p0": self.tmp.name, "intake": {"researchZip": ZIP},
                                  "restModels": {"5": "mod_05_rin.bmarc"}}}

    def tearDown(self):
        self.tmp.cleanup()

    def plan(self, conf, roster=((1, 5, 1),)):
        run = port_song.Run(conf, Path(self.tmp.name) / "work")
        run.path("src").mkdir(exist_ok=True)
        run.path("src-index.json").write_text(json.dumps({"entries": ["0580.pac/timeline.pac/scene_chara_0580_00.btlb"]}))
        run.path("src", "scene_chara_0580_00.btlb").write_bytes(b"btlb")
        run.state.update(P0={"music": {}}, P2={"roster": list(roster), "template": {"liveId": 1}}, P3={},
                         P6={"durationSeconds": 1.})
        step, = [item for item in port_song.step_plan(run) if item[0] == "P7"]
        return run, step[1](), step[2]()

    def test_p7_plan_carries_the_rules(self):
        _, inputs, outputs = self.plan(self.config)
        self.assertEqual(sorted(inputs), ["P6", "body", "camera", "charaBtlb", "effects", "face", "faceMap", "faceRule", "lipModule",
                                          "lipProfile", "lipRule", "lyrics", "template"])
        self.assertEqual(json.loads(inputs["face"])["profile"], "base")
        self.assertEqual(outputs, ["p7-timeline.unity3d", "p7-face.json", "p7-effects.json", "p7-lips.json"])
        _, inputs_off, outputs_off = self.plan({**self.config, "lipContext": False, "face": {"profile": "off"}})
        self.assertNotIn("lipProfile", inputs_off)
        self.assertEqual(json.loads(inputs_off["face"])["profile"], "off")
        self.assertEqual(outputs_off, ["p7-timeline.unity3d", "p7-face.json", "p7-effects.json"])

    def test_p12_inputs_carry_the_rules(self):
        run, _, _ = self.plan({**self.config, "stage": {"ledger": "/stage-ledger.json"}})
        run.state["P10"] = {}
        step, = [item for item in port_song.step_plan(run) if item[0] == "P12"]
        inputs = step[1]()
        self.assertEqual((inputs["faceRule"], inputs["lipRule"]), (port_song.FACE_RULE, port_song.LIP_RULE))

    def test_face_profile_goes_with_song(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            port_song.main(["config.json", "work", "--face-profile", "qa"])

    def test_derived_config_gets_a_profile_only_when_asked(self):
        import sifac_port_config
        import sifac_stage_registry

        derived = {"song": "0580", "inputs": {"intake": {"researchZip": ZIP}}}
        texts = {}
        for name, extra in (("plain", {}), ("base", {"face_profile": "base"}), ("off", {"face_profile": "off"})):
            args = argparse.Namespace(song="0580", stage="st011", host=Path("/host.json"), stages=None, revision=1,
                                      **extra)
            work = Path(self.tmp.name) / name / "w"  # one WORK name: inputs.p0 ends with it
            with mock.patch.object(sifac_port_config, "load_json",
                                   return_value={"songsJson": "/x", "dataRoot": "/d"}), \
                    mock.patch.object(sifac_stage_registry, "load", return_value={}), \
                    mock.patch.object(sifac_port_config, "derive", return_value=json.loads(json.dumps(derived))):
                port_song.derive_config(args, work)
            texts[name] = json.loads((work / "config.json").read_text())
        self.assertEqual(texts["plain"], texts["base"])
        self.assertNotIn("face", texts["plain"])
        self.assertEqual(texts["off"]["face"], {"profile": "off"})


class F0AndAccounting(unittest.TestCase):
    def test_f0_lanes(self):
        lanes = [("eyes", 1, 10, False, 30), ("eyes", 2, 11, True, 25), ("eyes", 3, 12, True, 0),
                 ("mouth", 1, 20, False, 200), ("mouth", 2, 21, True, 0), ("mouth", 4, 22, False, 50),
                 ("mouth", 1, 23, True, 9)]
        with mock.patch.object(face, "member_lanes", return_value=lanes):
            self.assertEqual(face.f0_lanes(b"", "t", {1, 2, 3}, {10}), [11, 12, 21, 22, 23])
            found = face.f0_findings(b"", [{"slot": 1, "lanes": {}}], {1, 2, 3})
        self.assertEqual(len(found), 3)
        self.assertTrue(any("Member2 eye lane 11 plays 25" in text for text in found))
        self.assertTrue(any("Member1 mouth lane 23 (muted) plays 9" in text for text in found))
        self.assertTrue(any("Member4 mouth lane 22" in text for text in found))

    def test_accounting(self):
        entry = {"slot": 1, "blinks": [{"start": 0}, {"start": 1, "facialId": 1100},
                                       {"start": 2, "sourceFacialId": 1115}],
                 "gaze": [{}, {}], "trimmed": [{"kind": "expression"}, {"kind": "gaze"}],
                 "coverage": {"blinks": {"boundBlinkCommands": 2, "unsupportedBlinkCommands": 1}, "authoredBlinks": 2,
                              "authoredInMerge": 1, "timerBlinks": {}, "timerBlinkCues": 3, "gazeCues": 3,
                              "expressions": {"ordinaryBlinkRows": 3, "expressionRows": 4, "boundExpressions": 2,
                                              "unmapped": {"noCarrier": 1}, "outsidePlayback": 1}}}
        counts, findings = face.accounting(entry)
        self.assertEqual(findings, [])
        self.assertEqual((counts["mergedAway"], counts["gazeCues"]), (1, 3))
        entry["coverage"]["expressions"]["boundExpressions"] = 3
        _, findings = face.accounting(entry)
        self.assertEqual(len(findings), 2)

    def test_op10_row_states_what_the_lane_plays(self):
        # 1210 slot 1 shape: 4 authored blinks and 9 of 37 expressions trimmed, so the lane plays 0 and 28
        cue = {"sourceFacialId": 1125, "index": 5}
        entry = {"slot": 1, "blinks": [cue] * 28,
                 "trimmed": [{"kind": "blink"}] * 4 + [{"kind": "expression"}] * 9 + [{"kind": "gaze"}] * 3,
                 "accounting": {"mergedAway": 0}}
        coverage = {"blinks": {"boundBlinkCommands": 4, "unsupportedBlinkCommands": 1},
                    "expressions": {"boundExpressions": 37, "boundIds": {"1115->1": 9, "1125->5": 28}, "unmapped": {},
                                    "unmappedIds": {}, "extraEyeComponents": 0, "sameIdCuts": 0}}
        stub = lambda identity, kind, state, **fields: {"record": identity, "kind": kind, "state": state, **fields}  # noqa: E731
        found = face._op_row(stub, "song:1210/slot1/face/op10", 10, 57, {}, coverage, entry)
        self.assertIn("0 ordinary blinks on Eye index 1", found["reason"])
        self.assertIn("of 4 bound: 0 merged into timer blinks, 4 trimmed", found["reason"])
        self.assertIn("28 eye expressions on their carriers {'1125->5': 28} (of 37 bound: 9 trimmed",
                      found["reason"])
        self.assertEqual(found["target"]["onLane"], {"blinks": 0, "expressions": 28,
                                                     "expressionIds": {"1125->5": 28}, "mergedAway": 0,
                                                     "trimmed": {"blink": 4, "expression": 9}})

    def test_op10_row_states_the_grown_lane(self):
        cue = {"sourceFacialId": 1125, "index": 5}
        entry = {"slot": 1, "blinks": [{"start": 0}] * 4 + [cue] * 37, "trimmed": [], "accounting": {"mergedAway": 0},
                 "lanes": {"eyes": {"clips": 28, "copies": 13}, "gaze": {"clips": 24, "copies": 3}}}
        coverage = {"blinks": {"boundBlinkCommands": 4, "unsupportedBlinkCommands": 1},
                    "expressions": {"boundExpressions": 37, "unmapped": {}, "unmappedIds": {}, "extraEyeComponents": 0,
                                    "sameIdCuts": 0}}
        stub = lambda identity, kind, state, **fields: {"record": identity, "kind": kind, "state": state, **fields}  # noqa: E731
        found = face._op_row(stub, "song:1210/slot1/face/op10", 10, 57, {}, coverage, entry)
        self.assertIn("4 ordinary blinks on Eye index 1", found["reason"])
        self.assertIn("of 4 bound: 0 merged into timer blinks, 0 trimmed", found["reason"])
        self.assertIn("the Eye lane holds 28 template clips and 13 copies of its own clip", found["reason"])
        self.assertEqual(found["target"]["onLane"]["laneCopies"], 13)

    def test_donor_rows_never_strip_a_playing_eye_lane(self):
        donors = rows_module.donor_rows([("/Members/Member1/Eye", "MemberEyeTrack", 1, 4),
                                         ("/Members/Member2/Eye", "MemberEyeTrack", 1, 0),
                                         ("/Members/Member1/Gaze", "MemberGazeTrack", 1, 3),
                                         ("/Members/Member1/Eye2", "MemberEyeTrack", 0, 5)])
        decisions = {item["track"]: item["decision"] for item in donors}
        self.assertEqual(decisions, {"/Members/Member1/Eye": "undecided", "/Members/Member2/Eye": "strip",
                                     "/Members/Member1/Gaze": "strip", "/Members/Member1/Eye2": "keep"})
        self.assertIn("ignores mute", donors[1]["reason"])

def _blinks(count):
    return [{"start": float(index), "stop": index + .5, "weight": 1., "curve": []} for index in range(count)]


def _gaze(count):
    return [{"start": float(index), "stop": index + .25 * (1 + index % 3), "target": 31} for index in range(count)]


class GrowAndTrim(unittest.TestCase):
    """GROW_RULE: every lane that can grows to its cue count; TRIM_RULE only where a lane cannot."""

    LANES = {"eyes": {"clips": 3, "label": "Member2/Eye"}, "gaze": {"clips": 4, "label": "Member2/Gaze"}}

    def test_every_lane_that_can_grows(self):
        eye, gaze, copies, trimmed, causes = face.fit(_blinks(5), _gaze(4), self.LANES)
        self.assertEqual((len(eye), len(gaze), copies, trimmed, causes), (5, 4, {"eyes": 2, "gaze": 0}, [], {}))
        eye, gaze, copies, trimmed, causes = face.fit(_blinks(97), _gaze(55), self.LANES)
        self.assertEqual((len(eye), len(gaze), copies, trimmed, causes), (97, 55, {"eyes": 94, "gaze": 51}, [], {}))
        self.assertEqual(face.max_clips(), 512)

    def test_only_a_lane_that_cannot_grow_is_trimmed(self):
        no_clip = {**self.LANES, "gaze": {"clips": 0, "label": "Member2/Gaze"}}
        eye, gaze, copies, trimmed, causes = face.fit(_blinks(5), _gaze(3), no_clip)
        self.assertEqual((len(eye), gaze, copies), (5, [], {"eyes": 2, "gaze": 0}))
        self.assertEqual(causes, {"gaze": "no clip to copy"})
        self.assertEqual([item["kind"] for item in trimmed], ["gaze"] * 3)
        with mock.patch.object(face, "max_clips", return_value=4):
            eye, gaze, copies, trimmed, causes = face.fit(_blinks(5), _gaze(4), self.LANES)
        self.assertEqual((len(eye), len(gaze), copies), (3, 4, {"eyes": 0, "gaze": 0}))
        self.assertEqual(causes, {"eyes": "over the install check's 4 clips per lane"})
        self.assertEqual(len(trimmed), 2)
        other = {**self.LANES, "eyes": {"clips": 3, "label": "Member2/Eye (old)"}}
        _, _, copies, trimmed, causes = face.fit(_blinks(5), _gaze(4), other)
        self.assertEqual((copies["eyes"], len(trimmed)), (0, 2))
        self.assertIn("is not a /Member<k>/Eye track", causes["eyes"])
        # a lane that has enough clips needs no growth whatever its label
        self.assertEqual(face.fit(_blinks(3), _gaze(4), other)[2:], ({"eyes": 0, "gaze": 0}, [], {}))

    def test_lane_rows(self):
        stub = lambda identity, kind, state, **fields: {"record": identity, "kind": kind, "state": state, **fields}  # noqa: E731
        lanes = {"eyes": {"label": "Member1/Eye", "clips": 28, "copies": 13},
                 "gaze": {"label": "Member1/Gaze", "clips": 24, "copies": 3}}
        grown, = face.lane_rows(stub, "song:1210/slot1/face", {"lanes": lanes, "trimmed": []})
        self.assertEqual((grown["record"], grown["kind"], grown["state"]),
                         ("song:1210/slot1/face/grow", "face.grow", "converted"))
        self.assertEqual(grown["target"], {"eyes": {"template": 28, "copies": 13}, "gaze": {"template": 24,
                                                                                          "copies": 3}})
        self.assertIn("16 clips added as byte copies of the lane's own first clip", grown["reason"])
        self.assertIn("device-check item", grown["reason"])
        fallback = {"lanes": {**lanes, "gaze": {"label": "Member1/Gaze", "clips": 0, "copies": 0,
                                                "trimCause": "no clip to copy"}},
                    "trimmed": [{"kind": "gaze"}] * 2}
        growth, trim = face.lane_rows(stub, "song:1210/slot1/face", fallback)
        self.assertIn("Cues trimmed after fitting both lanes: 0.", grown["reason"])
        self.assertIn("Cues trimmed after fitting both lanes: 2.", growth["reason"])
        self.assertNotIn("every cue has a clip", growth["reason"])
        self.assertEqual((trim["record"], trim["kind"], trim["state"]),
                         ("song:1210/slot1/face/trim", "face.trim", "approximated"))
        self.assertEqual(trim["target"], {"dropped": {"gaze": 2}, "causes": {"gaze": "no clip to copy"}})
        self.assertIn("because the lane could not grow", trim["reason"])
        self.assertNotIn("camera copies", trim["reason"])
        self.assertEqual(face.lane_rows(stub, "p", {"trimmed": []}), [])

    def test_rule_versions(self):
        self.assertEqual(face.SCHEMA, "sifac-port-face/3")
        self.assertIn(face.GROW_RULE, face.RULE)
        self.assertIn("grown by copies of their own clip", port_song.FACE_RULE)

    def test_untouched_allows_only_the_recorded_copies(self):
        old = {1: mock.Mock(**{"get_raw_data.return_value": b"a"}), 2: mock.Mock(**{"get_raw_data.return_value": b"b"})}
        old[1].type.name, old[2].type.name = "MonoBehaviour", "AssetBundle"
        grown = {**old, 3: mock.Mock(), 2: mock.Mock(**{"get_raw_data.return_value": b"c"})}
        grown[2].type.name = "AssetBundle"
        with mock.patch.object(face, "_objects", side_effect=[old, grown]), mock.patch("UnityPy.load"):
            face._untouched(b"", b"", set(), [3])
        for added in ([], [3, 4]):
            with self.subTest(added=added), mock.patch.object(face, "_objects", side_effect=[old, grown]), \
                    mock.patch("UnityPy.load"), self.assertRaises(face.FaceError):
                face._untouched(b"", b"", set(), added)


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
    # an op 10 expression: on its row frame, the carrier's index, within the early end plus fade-out
    held_events = events + [{"opcode": 10, "index": 9, "sourceFrame": 1200, "sourceDuration": 100,
                             "values": {"presetId": 8, "playbackRate": 1., "transitionOut": 7}}]
    held_presets = {**presets, 8: [{"facialId": 115, "weight": 1.}]}
    layers = {1115: {"flags": 2}}
    face_map = {"members": {"5": {"eye": {"1115": {"index": 1, "weight": 1., "standIn": False}}}}}
    held = {"chara": 5, "gaze": [], "coverage": {},
            "blinks": [{"start": t(1200), "stop": t(1200 + 100 - 10.8 + 7), "weight": 1., "index": 1,
                        "sourceEvent": 9, "sourceFacialId": 1115, "curve": []}]}
    late = json.loads(json.dumps(held))
    late["blinks"][0]["stop"] += 1 / 60
    late["blinks"][0]["index"] = 5
    found.update({name: face.anchoring(entry, {"events": held_events}, held_presets, morph, lead=lead, duration=30.,
                                       options=options, layers=layers, face_map=face_map)
                  for name, entry in (("held", held), ("late", late))})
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
        found = self.probe(NEW_EYES.replace("seed, layer_indices=None", "seed"))
        self.assertIn("layer_indices", found["refused"])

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
        self.assertEqual(found["held"], [])
        self.assertEqual(len(found["late"]), 2, found["late"])


APPLY = textwrap.dedent('''
    import json, shutil, sys
    from pathlib import Path
    sys.path[:0] = json.loads(sys.argv[1])
    conf_path, work_src, out = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    conf = json.loads(conf_path.read_text())
    conf["tools"].update(elichikaServer=json.loads(sys.argv[1])[0], elichika=json.loads(sys.argv[1])[1],
                         modtools=sys.argv[5])
    conf["face"] = {"profile": "base", "researchZip": sys.argv[6]}
    import port_song, sifac_port_face as face
    (out / "src").symlink_to(work_src / "src")
    shutil.copy2(work_src / "src-index.json", out / "src-index.json")
    run = port_song.Run(conf, out)
    for step in ("P0", "P2", "P6"):
        run.state[step] = json.loads((work_src / "steps" / f"{step}.json").read_text())["result"]
    report = {}
    with port_song.tool_environment(conf):
        raw = (work_src / "p7-timeline.unity3d").read_bytes()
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
    def test_base_profile_passes_g_face_and_tampering_fails_it(self):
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
                self.assertTrue(report["clean"]["pass"], report["clean"]["findings"])
                self.assertTrue(all(slot.get("rederived", True) for slot in report["clean"]["slots"]))
                self.assertFalse(report["movedClip"]["pass"])
                self.assertTrue(any("gaze clip 0" in text for text in report["movedClip"]["findings"]))
                self.assertFalse(report["movedCue"]["pass"])
                moved = " | ".join(report["movedCue"]["findings"])
                self.assertIn("re-derived", moved)
                self.assertIn("gaze 0: start frame", moved)


if __name__ == "__main__":
    unittest.main()
