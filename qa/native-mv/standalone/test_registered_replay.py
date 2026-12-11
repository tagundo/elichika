import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from registered_replay import Playback, StageCrackerWitness, StageShaftWitness, StageTransformWitness
from registered_replay import cracker_receipt, original_tab, run_registered


TARGET = {"live": 93000, "asset": 9300001, "timeline": "test-timeline", "stage": "test-stage", "stageModel": "test-model",
          "member": 9, "suit": 400092002, "duration": 110.7}
CRACKER_CLOCK = {"trajectoryRows": 1100, "rowScale": 8192, "rowRate": 60, "cues": [
    {"startSeconds": 48., "firstRow": 0, "rowCount": 550},
    {"startSeconds": 79.2, "firstRow": 550, "rowCount": 550}]}


def sample(second, **changes):
    member = {"memberId": TARGET["member"], "suitId": TARGET["suit"]}
    return {**TARGET, "scene": "LiveMvCore", "stageLoaded": True, "members": [member], "boundMembers": [member],
            "musicPlaying": True, "musicPaused": False, "seconds": second, "musicMs": round(second * 1000),
            "frame": round(second * 30), "director": 456, "musicGeneration": 1, **changes}


def terminal(**changes):
    return {"scene": "LiveMvCore", "live": TARGET["live"], "director": 456, "musicGeneration": 1,
            "musicPlaying": False, "musicFinished": True, "musicMs": 110700, "musicLengthMs": 110700,
            "seconds": 110.7, **changes}


def shafts(active, *, visible=0, count=9, rig=100, replace=False, wrong_shader=0):
    return {"rigId": rig, "wrongShader": wrong_shader, "draws": [
        {"id": index + (200 if replace else 1), "selfActive": active, "active": active, "enabled": True,
         "visible": index < visible} for index in range(count)]}


def cracker(row, **changes):
    return {"row": row, "clockId": 10, "rendererId": 11, "shaderId": 12, "sourceShader": True,
            "shaderSupported": True, "rendererEnabled": True, "rendererVisible": True, "carrierVertices": 320,
            "atlas": {"id": 13, "width": 256, "height": 256},
            "trajectory": {"id": 14, "width": 160, "height": 1100}, **changes}


class RegisteredReplayTest(unittest.TestCase):
    def test_natural_end_with_same_director_and_music_clock(self):
        playback = Playback(TARGET)
        for second in range(111):
            playback.observe(sample(second), second)
        playback.observe(terminal(), 110.7)
        self.assertFalse(playback.finished)
        playback.observe({"scene": "LiveMvDeckSelect"}, 111)
        self.assertEqual(playback.metrics()["lastAudioMs"], 110000)
        self.assertEqual(playback.metrics()["nativeTerminalAudioMs"], 110700)
        self.assertIsNone(playback.stage_transform)

    def test_samples_the_same_stage_transform_at_both_source_holds(self):
        playback = Playback({**TARGET, "stageTransform": True})
        for second in range(111):
            floor = {"instanceId": -20, "z": 4.237485885620117 if 3 <= second < 48 else 0.0}
            playback.observe(sample(second, stageFloor=floor), second)
        playback.observe(terminal(), 110.7)
        playback.observe({"scene": "LiveMvDeckSelect"}, 111)
        self.assertTrue(playback.metrics()["naturalFinish"])
        witness = playback.stage_transform.metrics()
        self.assertTrue(witness["verified"])
        self.assertEqual(witness["boundarySeconds"], {"beforeFirstHold": 2, "afterFirstHold": 3,
                                                     "beforeSecondHold": 47, "afterSecondHold": 49})

    def test_rejects_unobserved_static_or_replaced_stage_transform(self):
        for variant in ("missed", "static", "replaced"):
            with self.subTest(variant=variant):
                witness = StageTransformWitness()
                for index, (seconds, expected) in enumerate(((2.0, 0), (2.7, 4.237485885620117),
                                                              (47.5, 4.237485885620117), (48.3, 0))):
                    if variant == "missed" and index == 0:
                        continue
                    position = 0 if variant == "static" else expected
                    instance = index + 1 if variant == "replaced" else 1
                    witness.observe({"seconds": seconds, "stageFloor": {"instanceId": instance, "z": position}})
                self.assertFalse(witness.metrics()["verified"])

    def test_shaft_fixture_witnesses_the_same_nine_renderers_alongside_the_floor(self):
        playback = Playback({**TARGET, "stageTransform": True, "shaftActivationBindings": 9})
        for second in range(111):
            floor = {"instanceId": -20, "z": 4.237485885620117 if 3 <= second < 48 else 0.0}
            playback.observe(sample(second, stageFloor=floor,
                                    stageShafts=shafts(second >= 48, visible=3 if second == 49 else 0)), second)
        playback.observe(terminal(), 110.7)
        playback.observe({"scene": "LiveMvDeckSelect"}, 111)
        evidence = playback.metrics()
        self.assertTrue(evidence["nativeStageTransform"]["verified"])
        witness = evidence["nativeStageShafts"]
        self.assertTrue(witness["verified"])
        self.assertEqual(witness["windows"], {
            "before": {"seconds": 46, "selfActive": 0, "active": 0, "enabled": 9, "visible": 0},
            "after": {"seconds": 49, "selfActive": 9, "active": 9, "enabled": 9, "visible": 3}})

    def test_rejects_wrong_shader_missing_or_replaced_renderer_and_incorrect_gating(self):
        for before, after in ((shafts(True), shafts(True, visible=3)), (shafts(False), shafts(False)),
                              (shafts(False), shafts(True)), (shafts(False), None),
                              (shafts(False), shafts(True, visible=3, count=8)),
                              (shafts(False), shafts(True, visible=3, wrong_shader=1)),
                              (shafts(False), shafts(True, visible=3, replace=True)),
                              (shafts(False), shafts(True, visible=3, rig=101))):
            with self.subTest(before=before, after=after):
                witness = StageShaftWitness(9)
                witness.observe(sample(46, stageShafts=before))
                witness.observe(sample(49, stageShafts=after))
                self.assertFalse(witness.metrics()["verified"])

    def test_cracker_gate_uses_the_exact_rows_and_bound_shader_and_textures(self):
        clock = cracker_receipt(CRACKER_CLOCK)
        good = [(47.5, cracker(-1)), (48.26, cracker(15)), (78.8, cracker(-1)), (79.46, cracker(565))]
        witness = StageCrackerWitness(clock)
        for offset, state in good:
            witness.observe(sample(offset, stageCracker=state))
        metrics = witness.metrics()
        self.assertTrue(metrics["verified"])
        self.assertEqual([cue["after"]["row"] for cue in metrics["cues"]], [15, 565])
        for invalid in (None, cracker(564), cracker(565, shaderSupported=False),
                        cracker(565, trajectory={"id": 14, "width": 160, "height": 1110}),
                        cracker(565, rendererId=99)):
            with self.subTest(invalid=invalid):
                witness = StageCrackerWitness(clock)
                for offset, state in [*good[:-1], (good[-1][0], invalid)]:
                    witness.observe(sample(offset, stageCracker=state))
                self.assertFalse(witness.metrics()["verified"])
                self.assertEqual(witness.metrics()["firstInvalid"]["expectedRow"], 565)

    def test_waits_for_playback_when_the_stage_is_still_loading(self):
        playback = Playback(TARGET)
        playback.observe(sample(0, stageLoaded=False, boundMembers=[], musicPlaying=False), 0)
        self.assertFalse(playback.snapshot()["stageSceneVerified"])
        playback.observe(sample(.2), 1)
        self.assertTrue(playback.snapshot()["stageSceneVerified"])
        self.assertEqual(playback.snapshot()["firstSeconds"], .2)

    def test_rejects_replacement_identity_or_divergent_music_clock(self):
        for change in ({"timeline": "stock"}, {"stageLoaded": False}, {"stageModel": "stock-model"},
                       {"musicMs": 9000}, {"boundMembers": []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                Playback(TARGET).observe(sample(1, **change), 1)

    def test_rejects_premature_return_and_timeline_jump(self):
        playback = Playback(TARGET)
        playback.observe(sample(1), 1)
        with self.assertRaisesRegex(ValueError, "jumped"):
            playback.observe(sample(95), 2)
        with self.assertRaisesRegex(ValueError, "without the original audio finish signal"):
            playback.observe({"scene": "LiveMvDeckSelect"}, 3)

    def test_rejects_end_from_another_music_machine_or_different_track_length(self):
        for variant in ({"musicGeneration": 2}, {"live": 93001}, {"director": 457},
                        {"musicMs": 110699}, {"musicMs": 112000, "musicLengthMs": 112000}):
            playback = Playback(TARGET)
            for second in range(111):
                playback.observe(sample(second), second)
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                playback.observe(terminal(**variant), 110.7)
            self.assertFalse(playback.snapshot()["nativeMusicFinished"])

    def test_deduplicates_clock_pairs_and_rejects_near_end_picker_return_without_native_finish(self):
        playback = Playback(TARGET)
        for second in range(111):
            playback.observe(sample(second), second)
            playback.observe(sample(second, frame=second * 30 + 1), second + .02)
        self.assertEqual(playback.snapshot()["samples"], 111)
        self.assertEqual(playback.snapshot()["duplicateClockSamples"], 111)
        with self.assertRaisesRegex(ValueError, "without the original audio finish signal"):
            playback.observe({"scene": "LiveMusicSelect"}, 110.9)
        self.assertTrue(playback.snapshot()["returnedToPicker"])
        self.assertFalse(playback.snapshot()["naturalFinish"])

    def test_probe_failure_keeps_partial_clock_and_stage_metrics(self):
        target = {**TARGET, "stageTransform": True}
        context = {"result": {"target_live": TARGET["live"], "mv_selection": {
            "music": {"verified": True}, "deck": {"verified": True, "originalDeck": True}}},
            "lifetime": Mock(), "release_observers": Mock(), "save": Mock(),
            "rpc": Mock(side_effect=[sample(1, stageFloor={"instanceId": 20, "z": 0}),
                                     RuntimeError("private observer error")])}
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "proof.json"
            with patch.dict(os.environ, {"REGISTERED_STANDALONE_FIXTURE": temporary,
                                         "REGISTERED_STANDALONE_METRICS": str(path)}), (
                    patch("registered_replay.target_from_fixture", return_value=target)), (
                    patch("registered_replay.require_standalone")), patch("registered_replay.time.sleep"):
                run_registered(context)
            proof = json.loads(path.read_bytes())
        self.assertEqual((proof["status"], proof["phase"], proof["failureType"]), ("failed", "playback", "RuntimeError"))
        self.assertEqual((proof["samples"], proof["firstSeconds"], proof["lastAudioMs"]), (1, 1, 1000))
        self.assertEqual(proof["nativeStageTransform"]["samples"], 1)
        self.assertFalse(proof["nativeStageTransform"]["verified"])
        self.assertNotIn("private observer error", json.dumps(proof))
        context["release_observers"].assert_called_once()

    def test_stored_take_capture_drains_every_poll_and_never_fails_the_proof(self):
        target = {**TARGET, "stageTransform": False}
        agent = Mock()
        agent.exports_sync.registeredmv.side_effect = [sample(1), sample(1, frame=31), RuntimeError("private observer error")]
        first = {"rows": [[60, 0.5, None, None, None, [[0, 1, 2, 0, 0, 0, 1, 1, 1, 1]], [True], None]] * 3,
                 "loads": [{"frame": 60}], "dropped": 0, "duplicates": 1, "errors": 0}
        last = {"rows": [], "loads": [], "dropped": 2, "duplicates": 0, "errors": 1}
        loading = {"rows": [], "loads": [], "dropped": 0, "duplicates": 0, "errors": 0}
        agent.exports_sync.registeredstoredtakes.side_effect = [loading, first, RuntimeError("private drain error"),
                                                                last]
        context = {"result": {"target_live": TARGET["live"], "mv_selection": {
            "music": {"verified": True}, "deck": {"verified": True, "originalDeck": True}}},
            "lifetime": Mock(), "release_observers": Mock(), "save": Mock(), "agent": lambda: agent,
            "rpc": lambda call, timeout: call()}
        with TemporaryDirectory() as temporary:
            path, spec, capture = (Path(temporary) / name for name in ("proof.json", "spec.json", "capture.jsonl"))
            spec.write_text(json.dumps({"rig": "ElichikaStageRig", "joints": [{"name": "flag", "path": "a/flag"}]}))
            variables = {"REGISTERED_STANDALONE_FIXTURE": temporary, "REGISTERED_STANDALONE_METRICS": str(path),
                         "REGISTERED_STANDALONE_STORED_TAKES": str(spec),
                         "REGISTERED_STANDALONE_STORED_TAKES_CAPTURE": str(capture)}
            with patch.dict(os.environ, variables), patch("registered_replay.target_from_fixture", return_value=target), (
                    patch("registered_replay.require_standalone")), patch("registered_replay.time.sleep"):
                run_registered(context)
            proof = json.loads(path.read_bytes())
            lines = [json.loads(line) for line in capture.read_text().splitlines()]
        self.assertEqual(proof["storedTakeCapture"], {"drains": 3, "rows": 3, "loads": 1, "dropped": 2, "duplicates": 1,
                                                      "errors": 1, "rpcErrors": 1, "file": "capture.jsonl"})
        self.assertEqual(lines, [loading, first, last])
        self.assertEqual(agent.exports_sync.registeredstoredtakes.call_args_list[0].args,
                         ({"lease": {"rig": "ElichikaStageRig", "joints": [{"name": "flag", "path": "a/flag"}]}},))
        # the ring is leased before the first playback sample: it holds the MV load (U7)
        calls = [name for name, _, _ in agent.mock_calls if name.startswith("exports_sync.registered")]
        self.assertEqual(calls[:2], ["exports_sync.registeredstoredtakes", "exports_sync.registeredmv"])
        self.assertEqual(agent.exports_sync.registeredstoredtakes.call_args_list[-1].args, ({"stop": True},))
        self.assertEqual((proof["status"], proof["failureType"]), ("failed", "RuntimeError"))
        self.assertNotIn("private", json.dumps(proof))
        context["release_observers"].assert_called_once()

    def test_stored_take_capture_needs_both_variables(self):
        target = {**TARGET, "stageTransform": False}
        context = {"result": {"target_live": TARGET["live"], "mv_selection": {
            "music": {"verified": True}, "deck": {"verified": True, "originalDeck": True}}},
            "lifetime": Mock(), "release_observers": Mock(), "save": Mock(), "agent": Mock(), "rpc": Mock()}
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "proof.json"
            with patch.dict(os.environ, {"REGISTERED_STANDALONE_FIXTURE": temporary,
                                         "REGISTERED_STANDALONE_METRICS": str(path),
                                         "REGISTERED_STANDALONE_STORED_TAKES": str(path)}), (
                    patch("registered_replay.target_from_fixture", return_value=target)), (
                    patch("registered_replay.require_standalone")):
                os.environ.pop("REGISTERED_STANDALONE_STORED_TAKES_CAPTURE", None)
                run_registered(context)
            proof = json.loads(path.read_bytes())
        self.assertEqual((proof["status"], proof["failureType"]), ("failed", "ValueError"))
        self.assertNotIn("storedTakeCapture", proof)
        context["rpc"].assert_not_called()

    def test_selects_only_the_live_original_tab(self):
        original = {"deckType": 1, "liveMasterId": 93000, "toggle": {"isOn": False},
                    "target": {"path": "target/Original", "visible": True, "hit": {"hittable": True}}}
        custom = {"deckType": 2, "liveMasterId": 93000, "toggle": {"isOn": True}}
        mv = {"deckTabGroups": [{"tabs": [custom, original]}]}
        self.assertEqual(original_tab(mv, 93000), (False, "target/Original"))
        original["toggle"]["isOn"] = True
        self.assertEqual(original_tab(mv, 93000), (True, None))
        self.assertEqual(original_tab(mv, 93001), (None, None))


if __name__ == "__main__":
    unittest.main()
