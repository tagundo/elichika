import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from registered_replay import PEDESTRIAN_MALL_ACTOR_TINT, PEDESTRIAN_MALL_OBJECTS, Playback, RibbonWitness
from registered_replay import StageCrackerWitness, StageShaftWitness, StageTransformWitness
from registered_replay import cracker_receipt, original_tab, run_registered, stage_rig_receipt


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
    def test_source_ambient_is_read_from_visible_nico_body_at_opening_and_later(self):
        replay = Playback({**TARGET, "verifyPedestrianMallActorLighting": True})
        visible_body = {"materialId": -44, "rendererId": 20, "materialSlot": 0, "shader": "AS/Member", "body": True,
                        "controllerMatches": {"ambient": True, "privateRef": "must stay on the runner"},
                        "properties": {"_AmbientColor": [1, 1, 1, 0], "_TintColor": list(PEDESTRIAN_MALL_ACTOR_TINT),
                                       "_RimglightIntensity": .35, "_RimglightPower": 13, "private": 30}}

        def observe(second, draw=visible_body, *, suit=TARGET["suit"]):
            light = {"memberId": TARGET["member"], "suitId": suit, "visibleMaterials": [draw]}
            post = sample(second, phase="main-camera-post-render", memberLighting=light)
            replay.observe(sample(second + .14, stagePostRender=post), second + .14)
            return replay.snapshot()["nativeMemberLighting"]

        self.assertFalse(observe(1.9)["verified"])
        self.assertFalse(observe(79.1, suit=7)["verified"])
        self.assertFalse(observe(79.5, dict(visible_body, body=False))["verified"])
        receipt = observe(80.)
        self.assertTrue(receipt["verified"])
        self.assertEqual(len(receipt["samples"]), 2)
        body = receipt["samples"][0]["bodyMaterials"][0]
        self.assertEqual(body["controllerMatches"], {"ambient": True})
        self.assertEqual(body["properties"]["_RimglightIntensity"], .35)
        self.assertNotIn("private", body["properties"])
        donor_tint = dict(visible_body["properties"], _TintColor=[.3, .3, .3, 1])
        self.assertFalse(observe(81., dict(visible_body, properties=donor_tint))["verified"])

    def test_pedestrian_mall_requires_the_authored_meshes_and_hidden_donor_boards(self):
        rig = {"matches": 1, "rootEnumeration": True, "relativePath": "Model/ElichikaStageRig"}
        self.assertTrue(stage_rig_receipt(rig, pedestrian_mall=True)["verified"])
        self.assertFalse(stage_rig_receipt(rig)["verified"])
        self.assertFalse(stage_rig_receipt(dict(rig, matches=2), pedestrian_mall=True)["verified"])
        self.assertFalse(stage_rig_receipt(dict(rig, relativePath="Model"), pedestrian_mall=True)["verified"])

        def proof(*, wrong_geometry=False, boards_visible=False):
            played = Playback({**TARGET, "verifyPedestrianMall": True})
            for second in (1., 35., 79.9):
                objects = {key: {"vertices": vertices, "submeshes": len(materials), "materials": list(materials),
                                 "active": True, "enabled": True, "visible": key in ("floor", "buildings"),
                                 "privateData": "must stay on runner"}
                           for key, (vertices, materials) in PEDESTRIAN_MALL_OBJECTS.items()}
                if second == 35. and wrong_geometry:
                    objects["buildings"]["materials"][2] = "stand_in_material"
                mall = {"donorBoardsInactive": second != 35. or not boards_visible, "objects": objects}
                post = sample(second, phase="main-camera-post-render", pedestrianMall=mall)
                played.observe(sample(second + .1, stagePostRender=post), second + .1)
            return played.snapshot()["nativePedestrianMall"]

        receipt = proof()
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["visibleFrames"], {"floor": 3, "road": 0, "buildings": 3, "sky": 0})
        self.assertNotIn("privateData", receipt["firstSample"]["objects"]["floor"])
        self.assertFalse(proof(wrong_geometry=True)["verified"])
        self.assertFalse(proof(boards_visible=True)["verified"])

    def test_native_optics_need_removed_donor_outputs_across_actual_render_windows(self):
        played = Playback({**TARGET, "verifyDetachedDonorPost": True})
        settings = {"outputTracks": 42, "donorPostOutputs": 0, "bloomEnabled": False, "depthOfFieldEnabled": False,
                    "donorParticleOutputs": 0, "donorDisplayPatternOutputs": 0, "donorFlashOutputs": 0,
                    "focusDistance": 4.25, "privateSource": "must not leave runner"}
        for second in (1., 58., 83.33):
            post = sample(second, phase="main-camera-post-render", optics=settings)
            played.observe(sample(second + .1, stagePostRender=post), second + .1)
        receipt = played.snapshot()["nativeCameraOptics"]
        self.assertTrue(receipt["verifiedDetachedDonorEffects"])
        self.assertEqual(receipt["windows"]["around83"][0]["focusDistance"], 4.25)
        self.assertNotIn("privateSource", receipt["windows"]["around83"][0])
        post = sample(84., phase="main-camera-post-render", optics=dict(settings, donorParticleOutputs=1))
        played.observe(sample(84.1, stagePostRender=post), 84.1)
        self.assertFalse(played.snapshot()["nativeCameraOptics"]["verifiedDetachedDonorEffects"])

    def test_exact_main_camera_post_render_frames_can_prove_a_stage_that_pre_eval_reads_miss(self):
        played = Playback({**TARGET, "stageTransform": True})
        for second, z in ((.9, 0.), (3., 4.237485885620117), (46.8, 4.237485885620117), (49., 0.)):
            post = sample(second, phase="main-camera-post-render", stageFloor={"instanceId": 72, "z": z})
            current = sample(second + .1, stagePostRender=post, stagePostRenderArmed=True,
                             stageFloor={"instanceId": 72, "z": 0.})
            played.observe(current, second + .1)
        proof = played.snapshot()
        self.assertTrue(proof["nativeStageTransform"]["verified"])
        self.assertFalse(proof["nativeStagePreRenderEffects"]["nativeStageTransform"]["verified"])
        self.assertTrue(proof["nativeStageTimingProbe"]["verified"])
        foreign = sample(49.2, phase="main-camera-post-render", director=999)
        played.observe(sample(49.3, stagePostRender=foreign), 49.3)
        self.assertEqual(played.snapshot()["nativeStageTransform"]["samples"], 4)

    def test_native_stage_rig_receipt_distinguishes_the_authored_scene_from_a_stock_namesake(self):
        markers = {"serializedAnimator": True, "floorPresent": True, "crackerPresent": True}
        stock = {"rootCount": 2, "authoredRoots": 1, "directRigs": 0}
        author = {"rootCount": 3, "authoredRoots": 1, "directRigs": 1, "privatePath": "must not leave runner"}
        self.assertFalse(stage_rig_receipt({"matches": 0, "sameNameScenes": 1, "rootSignatures": [stock]})["verified"])
        observed = {**markers, "matches": 1, "sameNameScenes": 2, "rootSignatures": [stock, author],
                    "relativePath": "bg0006_01_mdl/ElichikaStageRig"}
        receipt = stage_rig_receipt(observed)
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["sameNameScenes"], 2)
        self.assertNotIn("privatePath", receipt["rootSignatures"][1])
        self.assertFalse(stage_rig_receipt(dict(observed, matches=2))["verified"])

    def test_ribbon_needs_motion_in_the_same_visible_weighted_native_joint(self):
        def witness_for(*, weighted=True, instance=5, moved=True, late_time=103.):
            witness = RibbonWitness()
            origin = [0., 0., 0., 1.]
            tilt = [0., 0., math.sin(.08), math.cos(.08)] if moved else [0., 0., 0., -1.]
            for seconds, rotation, hand, joint in (
                    (2., origin, [0., 0., 0.], 5), (54., tilt, [.002, 0., 0.], 5),
                    (79., tilt, [.003, 0., 0.], 5), (late_time, tilt, [.003, 0., 0.], instance)):
                witness.observe({"seconds": seconds, "memberRibbon": {"instanceId": joint, "rotation": rotation,
                    "handRelative": hand, "weightedVisible": weighted, "privatePath": "must not leave runner"}})
            return witness.metrics()

        receipt = witness_for()
        self.assertTrue(receipt["verified"])
        self.assertNotIn("privatePath", receipt)
        self.assertFalse(witness_for(instance=6)["verified"])
        self.assertFalse(witness_for(weighted=False)["verified"])
        self.assertFalse(witness_for(moved=False)["verified"])
        self.assertFalse(witness_for(late_time=100.)["verified"])

    def test_right_topology_only_verifies_when_all_left_hand_prop_parts_are_visible(self):
        replay = Playback(dict(TARGET, verifyCorrectedProp=True))
        draw = {"handBound": True, "furParts": 1, "micParts": 2, "micIndices": 5658, "visibleParts": 2,
                "privatePath": "should not leave runner"}
        replay.observe(sample(1, memberProp=draw), 1)
        self.assertFalse(replay.snapshot()["nativeMemberProp"]["verified"])
        replay.observe(sample(2, memberProp=dict(draw, visibleParts=3)), 2)
        prop = replay.snapshot()["nativeMemberProp"]
        self.assertTrue(prop["verified"])
        self.assertNotIn("privatePath", prop)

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

    def test_cracker_boundary_still_needs_exact_cue_evidence(self):
        clock = cracker_receipt(CRACKER_CLOCK)
        boundary = sample(79.35, phase="main-camera-post-render", graph={"stageClipSeconds": 79.35},
                          stageCracker=cracker(559))
        witness = StageCrackerWitness(clock)
        for seconds, row in ((47.5, -1), (48.26, 15), (78.8, -1)):
            witness.observe(sample(seconds, stageCracker=cracker(row)))
        witness.observe(boundary)
        metrics = witness.metrics()
        self.assertFalse(metrics["verified"])
        self.assertEqual(metrics["invalidInspections"], 0)
        self.assertEqual(metrics["boundarySamples"][0]["laterFloat32"], 79.35000610351562)
        witness.observe(sample(79.46, stageCracker=cracker(565)))
        self.assertTrue(witness.metrics()["verified"])

        for changes in ({"seconds": 79.349, "graph": {"stageClipSeconds": 79.349}},
                        {"phase": "before-render"}, {"graph": {"stageClipSeconds": 79.351}},
                        {"stageCracker": cracker(560)}, {"stageCracker": cracker(559, shaderSupported=False)}):
            with self.subTest(changes=changes):
                witness = StageCrackerWitness(clock)
                witness.observe({**boundary, **changes})
                self.assertEqual(witness.metrics()["invalidInspections"], 1)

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
