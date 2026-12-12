"""Engine take lanes (stage_scene_takes.ENGINE_RULE, compile_takes(engine=True)) and the engine rule set of
prepare_stage (engine_rules 'e3', ENGINE_RULES_RULE): the take speed, the take advance, the frozen take, the kind-3
fade, the shared joint channel rule (ATTACH_ORDER_RULE), the removal hold, the ending of the played chart and the
activations no consumer plays, all read from the ModTools lanes and the song's own source data."""

from contextlib import ExitStack
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import sifac_0540_stage
import stage_scene_takes
from sifac_0540_stage import (ENDING_APPEAL_RULE, ENGINE_RULES_GAPS, ENGINE_TAKE_FILTER_RULE, LASER_ENDING_RULE,
                              REMOVAL_HOLD_SOURCE, prepare_stage)
from stage_scene_takes import ATTACH_ORDER_RULE, ENGINE_RULE, UNREAD_MOTION_RULE, compile_takes
from test_stage_scene_takes import (NODES, RAY, SWING, WAVE, angle_degrees, clip_end, event, f32, source_pose,
                                    stage_of, swing, take, unity_clip, unity_pose)
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_cues, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source, sifac_stage_timeline


ADVANCE = 2 / 60
SPEED = 2.


def engine(row, **values):
    """A take activation of compile_cues' approved engine set: speed 2.0 and the 2-frame take advance."""
    return {**row, "values": {**row["values"], "speed": SPEED, "takeAdvance": ADVANCE, **values}}


def compile_engine(takes, lanes, duration=8., material_takes=(), **options):
    stage = stage_of(NODES, takes, material_takes)
    return compile_takes(stage, lanes, duration, sources={row[0].name: row[1] for row in takes},
                         base=lambda *_, **__: [], l0_lane_ends=True, restore_rest_on_removal=True, engine=True,
                         **options)


def swing_pose(local):
    """SWING's source rotation (relay normalized path) at a take time in seconds (repeating take of 1.5 s)."""
    return source_pose(SWING[0].tracks[0].rotation, 60., local % 1.5, "rotation", nlerp=True)


class EngineTakeLaneTest(unittest.TestCase):
    def rotation_at(self, curves, stamp):
        columns, _ = unity_clip(curves, NODES, 8.)
        return unity_pose(columns, NODES, "root/bone", "rotation", f32(stamp))

    def test_engine_fields_need_the_engine_compile_and_its_lane_options(self):
        lanes = [{"id": "ray", "events": [clip_end(engine(event("ray", 1., 1., order=1, clip_in=ADVANCE)), 2.)]}]
        stage = stage_of(NODES, [RAY])
        with self.assertRaisesRegex(ValueError, r"compile them with compile_takes\(engine=True\)"):
            compile_takes(stage, lanes, 8., sources={"ray": RAY[1]}, base=lambda *_: [], l0_lane_ends=True)
        for options in ({"l0_lane_ends": True}, {"restore_rest_on_removal": True},
                        {"l0_lane_ends": True, "take_storage": "stored"}):
            with self.assertRaisesRegex(ValueError, "Engine take lanes need"):
                compile_takes(stage, lanes, 8., sources={"ray": RAY[1]}, base=lambda *_: [], engine=True, **options)
        # stage_stored_takes.ENGINE_STORED_RULE: stored takes replay the engine lanes (test_stage_stored_engine_takes)
        _, receipt, document = compile_takes(stage, lanes, 8., sources={"ray": RAY[1]}, base=lambda *_, **__: [],
                                             engine=True, l0_lane_ends=True, restore_rest_on_removal=True,
                                             take_storage="stored")
        self.assertEqual([(row["kind"], row["rate"]) for row in document["groups"][0]["segments"]],
                         [("window", SPEED)])
        no_speed = [{"id": "ray", "events": [clip_end(event("ray", 1., 1., order=1), 2.)]}]
        with self.assertRaisesRegex(ValueError, "needs its take speed"):
            compile_engine([RAY], no_speed)

    def test_a_clip_end_lane_starts_at_the_take_advance_and_plays_at_the_take_speed(self):
        """Loop mode 0, clip_end: clipIn = takeAdvance (2 frames), so the frame-0 pop (16.686) is never shown; the
        take (2 s) ends at 1 + (2 - 2/60) / 2 s, holds its end to the window end (2 s) and the lane end rests."""
        lanes = [{"id": "ray", "events": [clip_end(engine(event("ray", 1., 1., order=1, clip_in=ADVANCE)), 2.)]}]
        curves, receipt = compile_engine([RAY], lanes)
        self.assertEqual(receipt["engineRule"], ENGINE_RULE)
        row, = receipt["activations"]
        self.assertEqual((row["speed"], row["phase"], row["stop"], row["restoresRest"]), (SPEED, ADVANCE, 2., True))
        self.assertAlmostEqual(row["holdsFrom"], 1. + (2. - ADVANCE) / SPEED, 12)
        columns, _ = unity_clip(curves, NODES, 8.)
        z = lambda stamp: unity_pose(columns, NODES, "root/ray", "translation", f32(stamp))[2]
        self.assertAlmostEqual(z(1.), 0., 5)
        self.assertAlmostEqual(z(1.97), 16.446 * (118.4 - 118) / 2, 3)  # take frame 2 + 2 x 0.97 x 60 = 118.4
        self.assertAlmostEqual(z(1.99), 16.446, 4)
        self.assertAlmostEqual(z(2.5), 182.224, 4)

    def test_a_loop_take_runs_at_the_take_speed_and_freezes_at_freeze_start(self):
        """TAKE_FREEZE_RULE: the take follows clipIn + speed x (t - start) until freezeStart, then holds the pose of
        freezeClipIn to its lane end and after it (loop mode 1 keeps its pose)."""
        freeze = 1. + 118 / 60
        row = engine(event("swing", 1., 2., order=1, mode=1, clip_in=ADVANCE), freezeStart=freeze,
                     freezeClipIn=ADVANCE + SPEED * (freeze - 1.))
        curves, receipt = compile_engine([SWING], [{"id": "swing", "events": [row]}])
        self.assertEqual(receipt["activations"][0]["freezeStart"], freeze)
        for stamp in (1.25, 2., 2.6, 2.9):
            self.assertLessEqual(angle_degrees(self.rotation_at(curves, stamp),
                                               swing_pose(ADVANCE + SPEED * (stamp - 1.))), 1e-3, stamp)
        for stamp in (2.99, 3.5, 6.):
            self.assertLessEqual(angle_degrees(self.rotation_at(curves, stamp),
                                               swing_pose(ADVANCE + SPEED * (freeze - 1.))), 1e-3, stamp)
        bad = engine(event("swing", 1., 2., order=1, mode=1, clip_in=ADVANCE), freezeStart=freeze, freezeClipIn=0.)
        with self.assertRaisesRegex(ValueError, "TAKE_FREEZE_RULE"):
            compile_engine([SWING], [{"id": "swing", "events": [bad]}])

    def test_a_kind_3_run_then_fade_clip_steps_through_the_fade_times(self):
        """KIND3_FADE_RULE: the ANSK-only clip runs until fadeStart (the expiry frame), then shows fadeClipIn[j - 1]
        at fadeStart + j / 60 until fadeStop, which holds the last one."""
        fade = 1. + 118 / 60
        times = [.5, .4, .3, .2, .1, .05, .02, 0.]
        row = engine(event("swing", 1., 2., order=1, mode=1, clip_in=ADVANCE), kind3Clip="run_then_fade",
                     fadeStart=fade, fadeClipIn=times, fadeStop=fade + 8 / 60, fadeOutFrames=8)
        row["stageSourceCue"] = {**row["stageSourceCue"], "kind": 3}
        curves, receipt = compile_engine([SWING], [{"id": "swing", "events": [row]}])
        activation, = receipt["activations"]
        self.assertEqual((activation["kind3Clip"], activation["stop"]), ("run_then_fade", fade + 8 / 60))
        self.assertLessEqual(angle_degrees(self.rotation_at(curves, 2.5), swing_pose(ADVANCE + SPEED * 1.5)), 1e-3)
        self.assertLessEqual(angle_degrees(self.rotation_at(curves, fade + .5 / 60),
                                           swing_pose(ADVANCE + SPEED * (fade - 1.))), 1e-3)
        for index, time in enumerate(times):
            self.assertLessEqual(angle_degrees(self.rotation_at(curves, fade + (index + 1.5) / 60), swing_pose(time)),
                                 1e-3, index)
        self.assertLessEqual(angle_degrees(self.rotation_at(curves, 6.), swing_pose(0.)), 1e-3)
        for values, reason in (({"kind3Clip": "fade"}, "kind3Clip 'fade'"),
                               ({"fadeStop": fade + 7 / 60}, "KIND3_FADE_RULE")):
            bad = {**row, "values": {**row["values"], **values}}
            with self.assertRaisesRegex(ValueError, reason):
                compile_engine([SWING], [{"id": "swing", "events": [bad]}])

    def test_a_joint_channel_of_several_lanes_follows_the_same_joint_rule_or_is_refused(self):
        """SAME_JOINT_RULE: the most recently attached rotation wins (the one-winner segments when the attach order
        is the source cue order), a frozen binding stays attached, translation / scale are averaged."""
        swing_lane = {"id": "swing", "events": [engine(event("swing", 1., 2., order=1, mode=1, clip_in=ADVANCE))]}
        wave_lane = {"id": "wave", "events": [engine(event("wave", 2., 2., order=2, mode=1, clip_in=ADVANCE))]}
        curves, _ = compile_engine([SWING, WAVE], [swing_lane, wave_lane], material_takes=("swing", "wave"))
        wave = lambda local: source_pose(WAVE[0].tracks[0].rotation, 60., local % 1., "rotation", nlerp=True)
        self.assertLessEqual(angle_degrees(self.rotation_at(curves, 1.5), swing_pose(ADVANCE + 1.)), 1e-3)
        self.assertLessEqual(angle_degrees(self.rotation_at(curves, 2.5), wave(ADVANCE + 1.)), 1e-3)
        with self.assertRaisesRegex(ValueError, "stays attached after its lane"):
            compile_engine([SWING, WAVE], [swing_lane, wave_lane])  # no ANMT block: the loop-mode 1 mains freeze
        # ATTACH_ORDER_RULE: the later attached lane wins although its source cue order is the earlier one (0230 and
        # 0360 Bone001 were refused before); the receipt lists the pair
        early = {"id": "wave", "events": [engine(event("wave", 2., 2., order=0, mode=1, clip_in=ADVANCE))]}
        curves, receipt = compile_engine([SWING, WAVE], [swing_lane, early], material_takes=("swing", "wave"))
        self.assertLessEqual(angle_degrees(self.rotation_at(curves, 1.5), swing_pose(ADVANCE + 1.)), 1e-3)
        self.assertLessEqual(angle_degrees(self.rotation_at(curves, 2.5), wave(ADVANCE + 1.)), 1e-3)
        self.assertEqual(receipt["attachOrder"], {"rule": ATTACH_ORDER_RULE, "pairs": [
            {"joint": "bone", "property": "rotation", "earlier": "lane:1", "later": "lane:0"}]})
        _, receipt = compile_engine([SWING, WAVE], [swing_lane, wave_lane], material_takes=("swing", "wave"))
        self.assertNotIn("attachOrder", receipt)
        # st011 flagmove_max / flagmove_min: varying rotations, one and the same constant translation
        def moving(name, z):
            return take(name, {("ray", "translation"): [(0, (0., 0., z)), (60, (0., 0., z))],
                               ("bone", "rotation"): swing(6., 90)}, end=90.)

        first, same, other = moving("first", 5.), moving("same", 5.), moving("other", 6.)
        lanes = lambda second: [
            {"id": "first", "events": [clip_end(engine(event("first", 1., 2., order=1, clip_in=ADVANCE)), 3.)]},
            {"id": "second", "events": [clip_end(engine(event(second, 2., 2., order=2, clip_in=ADVANCE)), 4.)]}]
        compile_engine([first, same], lanes("same"))
        with self.assertRaisesRegex(ValueError, "averages their translation"):
            compile_engine([first, other], lanes("other"))


class UnitLaneTest(unittest.TestCase):
    def test_unit_lanes_take_the_engine_rules_without_the_loop_mode_0_lane_ends(self):
        """stage_static.UNIT_LANE_RULE: a unit stage's lanes have no clip_end form; a loop-mode 0 take plays to its
        take end at the take speed."""
        lanes = [{"id": "ray", "events": [engine(event("ray", 1., 3., order=1, clip_in=ADVANCE))]}]
        stage = stage_of(NODES, [RAY])
        compile = lambda **options: compile_takes(stage, lanes, 8., sources={"ray": RAY[1]},
                                                  base=lambda *_, **__: [], restore_rest_on_removal=True, **options)
        with self.assertRaisesRegex(ValueError, "Engine take lanes need"):
            compile(engine=True)
        _, receipt = compile(engine=True, unit_lanes=True)
        row, = receipt["activations"]
        self.assertEqual((receipt["unitLaneRule"], row["speed"]), ("stage_static.UNIT_LANE_RULE", SPEED))
        self.assertAlmostEqual(row["stop"], 1. + (2. - ADVANCE) / SPEED, 12)
        for options in ({"unit_lanes": True}, {"engine": True, "unit_lanes": True, "l0_lane_ends": True}):
            with self.assertRaisesRegex(ValueError, "Unit stage lanes"):
                compile(**options)


class EngineRulesTest(unittest.TestCase):
    """prepare_stage(engine_rules="e3") with stand-ins for the source readers and the ModTools compilers."""

    OPTIONS = {"time_varying_takes": True, "restore_rest_on_removal": True, "l0_lane_ends": True,
               "loop2": "finish_cycle_hold", "material_lane_ends": True, "byte_quantized_ramps": True}
    ENTRIES = [{"name": "ray.bmarc", "chunks": ["ANSK"], "fps": 60., "endFrame": 120.},
               {"name": "glow.bmarc", "chunks": ["ANMT"], "fps": 30., "endFrame": 15.}]

    def run_prepare(self, rules="e3", laser_changes=False, appeal=4608, switch=4610, unit_ops=(), light=False,
                    unread=None, score="score.pac", values=None, hold_refused=False, **options):
        """``appeal`` / ``switch``: what the stand-in F69 and switch frame readers return (``appeal`` None: F69 cannot
        be read); ``unit_ops`` adds op 2xx events to the stand-in BTL; ``light`` gives the engine take activation
        KIND3_LIGHT_RULE values; ``unread`` is what the stand-in take reader lists as unread motions; ``score`` the
        score file name; ``values`` extra values of the engine take activation; ``hold_refused`` makes the material
        compile refuse removal_hold."""
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": NODES, "materials": []}, "textures": [],
                 "sourceCues": [{"clip": "ray"}, {"clip": None}], "motionTakes": [RAY[0]], "materialTakes": [],
                 "sourceMaterialEmission": {}}
        ray = clip_end(engine(event("ray", 1., 1., order=1, clip_in=ADVANCE),
                              **({"lightPlayValue": 1.} if light else {}), **(values or {})), 2.)
        plain = clip_end(event("ray", 1., 1., order=1), 2.)
        self.cue_calls, self.laser_calls, self.source_calls = [], [], []

        def sources(pac, **kwargs):
            self.source_calls.append(kwargs)
            kwargs["unread"].update(unread or {})
            return {"ray": RAY[1]}

        def cues(raw, source, **kwargs):
            if kwargs["source_id"] == "laser":
                self.laser_calls.append(kwargs)
                beam = {"start": 1., "duration": 2. if laser_changes and "ending" in kwargs else 1.,
                        "values": {"laserIndex": 0, "clipIn": 0.}, "stageSourceCue": {"attachment": "laser"}}
                return [{"label": "laser:0", "events": [beam]}]
            self.cue_calls.append(kwargs)
            return [{"id": "ray", "events": [ray if "rate" in kwargs else plain]}]

        def materials(surface, **kwargs):
            if hold_refused and kwargs.get("removal_hold"):
                raise ValueError(hold_refused if isinstance(hold_refused, str) else
                                 "The removal of a palette-replaced modifier on a loop-mode 1/2 SIFAC cue is not "
                                 "traced.")
            return []

        def appeal_frame(*args, **kwargs):
            if appeal is None:
                raise ValueError("The SIFAC chart's channel 5 score needs exactly one appeal note of type 69.")
            return appeal

        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "common/laserbeam1.btx", "stage.btlb", "stock.unity3d",
                         "score.pac", "score_0690_00_x_ch1.scd", "score_0690_00_x_ch5.scd"):
                (root / name).write_bytes(name.encode())

            def stub(owner, name, value=None, **kwargs):
                return stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))

            stub(sifac_stage_source, "load_native", stage)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"})
            stub(sifac_stage_source, "read_motion_entries", self.ENTRIES)
            stub(sifac_stage_program, "score_clock", (3750, [(0, 500000)]))
            self.score_appeal = stub(sifac_stage_program, "score_appeal_frame", side_effect=appeal_frame)
            self.note_appeal = stub(sifac_stage_program, "appeal_note_frame", side_effect=appeal_frame)
            self.switch = stub(sifac_stage_program, "ending_switch_frame", switch)
            stub(sifac_stage_program, "compile_cues", side_effect=cues)
            stub(sifac_stage_timeline, "read_timeline",
                 [{"kind": 3, "id": 1, "events": [{"opcode": 299}, *({"opcode": op} for op in unit_ops)]}])
            stub(sifac_stage_cues, "parse_gimmick_data", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            self.program = stub(sifac_stage_emission, "compile_program", {"events": [], "takes": {}})
            stub(stage_scene_takes, "read_take_sources", side_effect=sources)
            stack.enter_context(patch.object(sifac_native_stage, "build_motion_curves",
                                             lambda stage, tracks, duration, **kwargs: []))
            self.material = stub(sifac_stage_material_motion, "compile_native_material_curves", side_effect=materials)
            stub(sifac_stage_material_motion, "source_lane_fades", [])
            stub(sifac_stage_material_motion, "byte_ramp_channels", [])
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": []})
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)
            return prepare_stage(root, root / "stock.unity3d", root / "stage-shader.unity3d",
                                 root / "stock-cube.unity3d", root / "laser-shader.unity3d", stage_pac=root / "st.pac",
                                 stage_timeline_path=root / "stage.btlb", score_path=root / score, duration=8.,
                                 skip_empty_laser_rig=True, **({"engine_rules": rules} if rules else {}),
                                 **{**self.OPTIONS, **options})

    def test_one_timeline_with_the_engine_set_and_the_success_ending(self):
        _, motion, receipt = self.run_prepare()
        window, lanes = self.cue_calls
        scene = {**sifac_stage_program.ENGINE_SCENE_OPTIONS, "kind3": "fade_driven", "anmt_takes": ["glow"],
                 "take_fps": {"ray": 60., "glow": 30.}, "take_end_frames": {"ray": 120., "glow": 15.},
                 "ending": "success", "appeal_frame": 4608, "motion_entries": self.ENTRIES}
        self.assertEqual({key: window[key] for key in scene}, scene)
        self.assertEqual({key: value for key, value in lanes.items() if key not in ("loop0", "loop2", "take_lengths")},
                         window)
        self.assertEqual((lanes["loop0"], lanes["loop2"], lanes["take_lengths"]),
                         ("clip_end", "finish_cycle_hold", {"ray": 2.}))
        self.assertEqual([sorted(call) for call in self.laser_calls],
                         [["audio_lead", "duration", "source_id", "tempos"],
                          ["appeal_frame", "audio_lead", "duration", "ending", "source_id", "tempos"]])
        self.assertEqual(receipt["timeVaryingTakes"]["engineRule"], ENGINE_RULE)
        self.assertEqual(receipt["timeVaryingTakes"]["activations"][0]["speed"], SPEED)
        engine_rules = receipt["engineRules"]
        self.assertEqual((engine_rules["ruleSet"], engine_rules["appealFrame"], engine_rules["switchFrame"],
                          engine_rules["ending"], engine_rules["bindings"], engine_rules["takeAdvanceFrames"]),
                         ("e3", 4608, 4610, "success", "engine", 2))
        self.assertEqual(engine_rules["appealSource"], {"score": "score.pac", "chart": "00"})
        self.score_appeal.assert_called_once()
        self.assertEqual(self.score_appeal.call_args.kwargs, {"difficulty": "00"})
        self.assertEqual(engine_rules["laserLanes"],
                         {"rule": LASER_ENDING_RULE, "clock": "nominal", "ending": None, "unchangedByEnding": True,
                          "lanes": 1, "changedLanes": []})
        self.assertEqual(engine_rules["rule"], sifac_0540_stage.ENGINE_RULES_RULE)
        self.assertEqual(motion["curves"][0]["property"], "localPosition.z")

    def test_the_appeal_frame_comes_from_the_played_chart_and_its_channel_5_sibling(self):
        """ENDING_APPEAL_RULE: a chart channel 1 SCD is read with the channel 5 SCD next to it."""
        _, _, receipt = self.run_prepare(score="score_0690_00_x_ch1.scd")
        self.assertEqual(self.note_appeal.call_args.args, (b"score_0690_00_x_ch1.scd", b"score_0690_00_x_ch5.scd"))
        self.assertEqual(receipt["engineRules"]["appealSource"],
                         {"score": "score_0690_00_x_ch1.scd", "channel5": "score_0690_00_x_ch5.scd"})
        self.assertEqual(self.cue_calls[0]["ending"], "success")

    def test_without_an_appeal_frame_the_song_builds_with_the_fail_ending(self):
        """ENDING_APPEAL_RULE: F69 that cannot be read gives ending 'fail' ((3, 1) for the whole song), recorded."""
        _, _, receipt = self.run_prepare(appeal=None)
        rules = receipt["engineRules"]
        self.assertEqual((rules["ending"], rules["appealFrame"], rules["switchFrame"]), ("fail", None, None))
        self.assertIn("exactly one appeal note", rules["appealSource"]["appealError"])
        self.assertEqual((self.cue_calls[0]["ending"], "appeal_frame" in self.cue_calls[0]), ("fail", False))
        self.switch.assert_not_called()
        self.assertEqual(self.laser_calls[1]["ending"], "fail")
        _, _, receipt = self.run_prepare(score="score.scd")  # not a chart channel 1 SCD
        self.assertIn("is not a chart channel 1 SCD", receipt["engineRules"]["appealSource"]["appealError"])
        _, _, receipt = self.run_prepare(score="score_0690_00_x_ch5.scd")
        self.assertEqual(receipt["engineRules"]["ending"], "fail")

    def test_removal_hold_is_on_for_every_song_and_falls_back_when_refused(self):
        _, _, receipt = self.run_prepare()
        _, kwargs = self.material.call_args
        self.assertEqual({key: kwargs[key] for key in ("activation_speed", "cue_fade_expiry", "removal_hold",
                                                       "source_lane_ends", "byte_quantized_ramps")},
                         {"activation_speed": True, "cue_fade_expiry": "dispatch_frame", "removal_hold": True,
                          "source_lane_ends": True, "byte_quantized_ramps": True})
        rules = receipt["engineRules"]
        self.assertEqual((rules["removalHold"], rules["materialOptions"]["removal_hold"], rules["removalHoldSource"]),
                         (True, True, REMOVAL_HOLD_SOURCE))
        self.assertNotIn("removalHoldFallback", rules)
        _, _, receipt = self.run_prepare(hold_refused=True)
        rules = receipt["engineRules"]
        self.assertEqual([call.kwargs["removal_hold"] for call in self.material.call_args_list], [True, False])
        self.assertEqual((rules["removalHold"], rules["materialOptions"]["removal_hold"]), (False, False))
        self.assertIn("palette-replaced modifier", rules["removalHoldFallback"])
        # every refusal only the hold raises (REMOVAL_HOLD_FALLBACK) falls back; any other is raised
        for message in ("A SIFAC material property loses a holding and a restoring cue at one time, whose order the "
                        "removal rule does not settle.",
                        "A loop-mode 2 SIFAC material cue window ends exactly on a take cycle boundary, which the "
                        "removal rule does not settle."):
            _, _, receipt = self.run_prepare(hold_refused=message)
            self.assertEqual(receipt["engineRules"]["removalHoldFallback"], message)
        with self.assertRaisesRegex(ValueError, "The native stage exceeds the material key limit"):
            self.run_prepare(hold_refused="The native stage exceeds the material key limit.")

    def test_the_engine_rules_keep_every_gate(self):
        with self.assertRaisesRegex(ValueError, "Choose an engine rule set"):
            self.run_prepare("e2")
        for option, value in (("restore_rest_on_removal", False), ("loop2", "lane"), ("material_lane_ends", False)):
            with self.assertRaisesRegex(ValueError, "The engine rules need"):
                self.run_prepare(**{option: value})
        _, motion, receipt = self.run_prepare(take_storage="stored")  # ENGINE_STORED_RULE: allowed with the engine set
        self.assertEqual([row["rate"] for row in motion["storedTakes"]["groups"][0]["segments"]], [SPEED])
        with self.assertRaisesRegex(ValueError, "cracker particles"):
            self.run_prepare(include_cracker_particles=True)

    def test_a_laser_lane_the_ending_changes_is_recorded_not_refused(self):
        """LASER_ENDING_RULE: the laser lanes keep the nominal clock and no ending; the receipt names the lanes the
        ending would change."""
        _, _, receipt = self.run_prepare(laser_changes=True)
        self.assertEqual(receipt["engineRules"]["laserLanes"],
                         {"rule": LASER_ENDING_RULE, "clock": "nominal", "ending": None, "unchangedByEnding": False,
                          "lanes": 1, "changedLanes": ["laser:0"]})

    def test_without_engine_rules_the_lanes_and_receipt_are_the_previous_ones(self):
        _, _, receipt = self.run_prepare(rules=None, laser_changes=True)
        self.assertNotIn("engineRules", receipt)
        self.assertEqual(self.laser_calls, [])
        self.assertTrue(all("rate" not in call and "ending" not in call for call in self.cue_calls))
        _, kwargs = self.material.call_args
        self.assertFalse({"activation_speed", "cue_fade_expiry", "removal_hold"} & set(kwargs))
        self.score_appeal.assert_not_called()

    def test_the_spotlight_shafts_are_refused(self):
        with self.assertRaisesRegex(ValueError, "spotlight shafts"):
            self.run_prepare(include_spotlight_shafts=True)
        with self.assertRaisesRegex(ValueError, "spotlight shafts"):
            self.run_prepare(standalone_spotlight_shafts=True, standalone_output=Path("/nonexistent/standalone"))

    def test_activations_no_consumer_plays_keep_their_lane_without_the_take(self):
        """ENGINE_TAKE_FILTER_RULE (a) / (b): a kind-3 ANMT 'fade' clip and an engine speed 0 take lose their take
        (values.takeNotPlayed), so neither the take lanes nor the material program plays them."""
        for values, reason in (({"kind3Clip": "fade", "speed": 0.}, "kind3_anmt_fade_clip"),
                               ({"speed": 0.}, "engine_speed_0")):
            with self.subTest(reason=reason):
                _, _, receipt = self.run_prepare(values=values)
                rules = receipt["engineRules"]
                self.assertEqual(rules["takeFilter"], {"rule": ENGINE_TAKE_FILTER_RULE,
                                                       "takesNotPlayed": {reason: 1}, "kind34MaterialActivations": 0})
                self.assertEqual(receipt["timeVaryingTakes"]["activations"], [])
                lane, = self.program.call_args.args[2]
                values = lane["events"][0]["values"]
                self.assertEqual((values.get("animationTake"), values["takeNotPlayed"]),
                                 (None, {"take": "ray", "reason": reason}))
        _, _, receipt = self.run_prepare()
        self.assertEqual(receipt["engineRules"]["takeFilter"]["takesNotPlayed"], {})

    def test_a_kind_3_or_4_material_activation_at_the_engine_rate_is_not_given_to_the_material_program(self):
        """ENGINE_TAKE_FILTER_RULE (c): compile_program compiles kind-1 records only."""
        filtered, dropped = sifac_0540_stage._engine_material_tracks(
            [{"id": "l", "events": [
                {"stageSourceCue": {"kind": 3}, "values": {"animationTake": "glow", "speed": 2.}},
                {"stageSourceCue": {"kind": 3}, "values": {"animationTake": "ray", "speed": 2.}},
                {"stageSourceCue": {"kind": 1}, "values": {"animationTake": "glow", "speed": 2.}},
                {"stageSourceCue": {"kind": 4}, "values": {"animationTake": "glow"}}]}], {"glow"})
        self.assertEqual(dropped, 1)
        self.assertEqual([event["stageSourceCue"]["kind"] for event in filtered[0]["events"]], [3, 1, 4])

    def test_the_receipt_lists_the_gaps_and_the_unused_kind_3_light_values(self):
        _, _, receipt = self.run_prepare()
        rules = receipt["engineRules"]
        self.assertEqual((rules["gaps"], rules["kind3LightActivations"]), (list(ENGINE_RULES_GAPS), 0))
        self.assertEqual(rules["rules"]["KIND3_LIGHT_RULE"], sifac_stage_program.KIND3_LIGHT_RULE)
        self.assertEqual(rules["rules"]["ENDING_APPEAL_RULE"], ENDING_APPEAL_RULE)
        _, _, receipt = self.run_prepare(light=True)
        self.assertEqual(receipt["engineRules"]["kind3LightActivations"], 1)

    def test_unread_motions_are_listed_in_the_take_receipt(self):
        """UNREAD_MOTION_RULE: prepare_stage hands the take reader the stage's cue clips (with or without the engine
        rules) and lists what it could not read."""
        motions = {"x_04kaidan_01.bmarc": "Invalid SIFAC BMA skeletal animation timing."}
        for rules in ("e3", None):
            _, _, receipt = self.run_prepare(rules, unread=motions)
            self.assertEqual(self.source_calls[-1]["cue_clips"], ["ray", None])
            self.assertEqual(receipt["timeVaryingTakes"]["unreadMotions"],
                             {"rule": UNREAD_MOTION_RULE, "motions": motions})
            _, _, receipt = self.run_prepare(rules)
            self.assertNotIn("unreadMotions", receipt["timeVaryingTakes"])


_LIVE_ZIP = os.environ.get("SIFAC_TEST_LIVE_ZIP")
_TOOLS = os.environ.get("SIFAC_TOOLS_DIR")


# F69 / switch frame per song, read from the song's own PS4 data (live/<song>/<song>.pac of the live.zip): the four
# rebuild songs as recorded by research r20 (0510 4218 / 4218, 0540 4608 / 4608, 0550 5056 / 5056, 0340 6231 / 6256;
# before 2026-12-12 they were the ENGINE_SONGS identity rows of prepare_stage(engine_song=...)), and the bulk proof
# songs (0690 and 0200 on st011, 1210 Aqours on st101; 0200's difficulties differ, chart 00 is played).
APPEAL_FRAMES = {"0510": (4218, 4218), "0540": (4608, 4608), "0550": (5056, 5056), "0340": (6231, 6256),
                 "0690": (4430, 4430), "0200": (5941, 5941), "1210": (5070, 5070)}


@unittest.skipUnless(_LIVE_ZIP and _TOOLS, "Set SIFAC_TEST_LIVE_ZIP (the PS4 live.zip) and SIFAC_TOOLS_DIR.")
class EngineAppealSourceTest(unittest.TestCase):
    """ENDING_APPEAL_RULE on each song's own data: the score PAC (chart 00) and the chart 00 channel 1 SCD with its
    channel 5 sibling give the same F69, and ending_switch_frame of its scene BTL the recorded switch frame."""

    def test_each_song_reads_its_recorded_appeal_and_switch_frames(self):
        import re
        import zipfile

        native = sifac_stage_source.decoder_modules()[0]
        found = {}
        with TemporaryDirectory() as folder, zipfile.ZipFile(_LIVE_ZIP) as archive:
            for song in APPEAL_FRAMES:
                live = sifac_stage_source._arc(archive.read(f"live/{song}/{song}.pac"), native)
                timeline = sifac_stage_source._arc(live["timeline.pac"], native)[f"scene_stage_{song}_00.btlb"]
                score = Path(folder) / f"{song}.pac"
                score.write_bytes(live["score.pac"])
                pac_frame, source = sifac_0540_stage._appeal_frame(score)
                self.assertEqual(source, {"score": score.name, "chart": "00"})
                members = sifac_stage_source._arc(live["score.pac"], native)
                for name, data in members.items():
                    if re.fullmatch(rf"score_{song}_00_.+_ch[15]\.scd", name, re.IGNORECASE):
                        (Path(folder) / name).write_bytes(data)
                chart, = (Path(folder) / name for name in members
                          if re.fullmatch(rf"score_{song}_00_.+_ch1\.scd", name, re.IGNORECASE))
                chart_frame, _ = sifac_0540_stage._appeal_frame(chart)
                self.assertEqual(pac_frame, chart_frame, song)
                found[song] = (pac_frame, sifac_stage_program.ending_switch_frame(timeline, pac_frame))
        self.assertEqual(found, APPEAL_FRAMES)


class SuccessEndingEffectPlanTest(unittest.TestCase):
    def test_the_success_ending_resolves_its_track_2_commands_and_leaves_the_rest_of_track_1(self):
        from plan_sifac_stage_effects import describe_effects
        from webtools.core import sifac_stage_timeline

        tracks = [{"kind": 3, "id": 1, "events": [{"index": 0, "opcode": 299}, {"index": 1, "opcode": 299}]},
                  {"kind": 3, "id": 2, "events": [{"index": 2, "opcode": 299}]}]

        def lanes(*rows):
            return [{"events": [{"stageSourceCue": {"kind": 1, "name": "cue"},
                                 "values": {"sourceCueOrder": [index, 0], **track}} for index, track in rows]}]

        with patch.object(sifac_stage_timeline, "read_timeline", MagicMock(return_value=tracks)):
            default = describe_effects(b"", lanes((0, {}), (1, {})))
            success = describe_effects(b"", lanes((0, {"sourceTrack": [3, 1]}), (2, {"sourceTrack": [3, 2]})))
        self.assertEqual((default["resolvedGroupCommands"], default["commandsOutsideResolvedGroups"]),
                         (2, [{"trackKind": 3, "trackId": 2, "opcodes": {299: 1}}]))
        self.assertEqual((success["resolvedGroupCommands"], success["commandsOutsideResolvedGroups"]),
                         (2, [{"trackKind": 3, "trackId": 1, "opcodes": {299: 1}}]))


if __name__ == "__main__":
    unittest.main()
