"""Engine take lanes (stage_scene_takes.ENGINE_RULE, compile_takes(engine=True)) and the engine song option of
prepare_stage (ENGINE_SONG_RULE): the take speed, the take advance, the frozen take, the kind-3 fade, the shared
joint channel rule and the explicit per-song removal hold, all read from the ModTools lanes."""

from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import sifac_0540_stage
import stage_scene_takes
from sifac_0540_stage import ENGINE_SONGS, REMOVAL_HOLD_SOURCE, prepare_stage
from stage_scene_takes import ENGINE_RULE, compile_takes
from test_stage_scene_takes import (NODES, RAY, SWING, WAVE, angle_degrees, clip_end, event, f32, source_pose,
                                    stage_of, swing, take, unity_clip, unity_pose)
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_cues, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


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
                        {"l0_lane_ends": True, "restore_rest_on_removal": True, "take_storage": "stored"}):
            with self.assertRaisesRegex(ValueError, "Engine take lanes need"):
                compile_takes(stage, lanes, 8., sources={"ray": RAY[1]}, base=lambda *_: [], engine=True, **options)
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
        early = {"id": "wave", "events": [engine(event("wave", 2., 2., order=0, mode=1, clip_in=ADVANCE))]}
        with self.assertRaisesRegex(ValueError, "the later attached one with the earlier source cue order"):
            compile_engine([SWING, WAVE], [swing_lane, early], material_takes=("swing", "wave"))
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


class EngineSongTest(unittest.TestCase):
    """prepare_stage(engine_song=...) with stand-ins for the source readers and the ModTools compilers."""

    OPTIONS = {"time_varying_takes": True, "restore_rest_on_removal": True, "l0_lane_ends": True,
               "loop2": "finish_cycle_hold", "material_lane_ends": True, "byte_quantized_ramps": True}
    ENTRIES = [{"name": "ray.bmarc", "chunks": ["ANSK"], "fps": 60., "endFrame": 120.},
               {"name": "glow.bmarc", "chunks": ["ANMT"], "fps": 30., "endFrame": 15.}]

    def run_prepare(self, song="0550", laser_changes=False, **options):
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": NODES, "materials": []}, "textures": [],
                 "sourceCues": [], "motionTakes": [RAY[0]], "materialTakes": [], "sourceMaterialEmission": {}}
        ray = clip_end(engine(event("ray", 1., 1., order=1, clip_in=ADVANCE)), 2.)
        plain = clip_end(event("ray", 1., 1., order=1), 2.)
        self.cue_calls, self.laser_calls = [], []

        def cues(raw, source, **kwargs):
            if kwargs["source_id"] == "laser":
                self.laser_calls.append(kwargs)
                beam = {"start": 1., "duration": 2. if laser_changes and "ending" in kwargs else 1.,
                        "values": {"laserIndex": 0, "clipIn": 0.}, "stageSourceCue": {"attachment": "laser"}}
                return [{"label": "laser:0", "events": [beam]}]
            self.cue_calls.append(kwargs)
            return [{"id": "ray", "events": [ray if "rate" in kwargs else plain]}]

        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "common/laserbeam1.btx", "stage.btlb", "stock.unity3d",
                         "score.pac"):
                (root / name).write_bytes(name.encode())

            def stub(owner, name, value=None, **kwargs):
                return stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))

            stub(sifac_stage_source, "load_native", stage)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"})
            stub(sifac_stage_source, "read_motion_entries", self.ENTRIES)
            stub(sifac_stage_program, "score_clock", (3750, [(0, 500000)]))
            stub(sifac_stage_program, "score_appeal_frame", 4608)
            stub(sifac_stage_program, "ending_switch_frame", 4610)
            stub(sifac_stage_program, "compile_cues", side_effect=cues)
            stub(sifac_stage_cues, "parse_gimmick_data", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", {"events": [], "takes": {}})
            stub(stage_scene_takes, "read_take_sources", {"ray": RAY[1]})
            stack.enter_context(patch.object(sifac_native_stage, "build_motion_curves",
                                             lambda stage, tracks, duration, **kwargs: []))
            self.material = stub(sifac_stage_material_motion, "compile_native_material_curves", [])
            stub(sifac_stage_material_motion, "source_lane_fades", [])
            stub(sifac_stage_material_motion, "byte_ramp_channels", [])
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": []})
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)
            return prepare_stage(root, root / "stock.unity3d", root / "stage-shader.unity3d",
                                 root / "stock-cube.unity3d", root / "laser-shader.unity3d", stage_pac=root / "st.pac",
                                 stage_timeline_path=root / "stage.btlb", score_path=root / "score.pac", duration=8.,
                                 skip_empty_laser_rig=True, engine_song=song, **{**self.OPTIONS, **options})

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
        self.assertEqual((engine_rules["song"], engine_rules["appealFrame"], engine_rules["switchFrame"],
                          engine_rules["bindings"], engine_rules["takeAdvanceFrames"]), ("0550", 4608, 4610, "engine", 2))
        self.assertEqual(engine_rules["laserLanes"],
                         {"clock": "nominal", "ending": None, "unchangedBySuccessEnding": True, "lanes": 1})
        self.assertEqual(engine_rules["rule"], sifac_0540_stage.ENGINE_SONG_RULE)
        self.assertEqual(motion["curves"][0]["property"], "localPosition.z")

    def test_removal_hold_is_an_explicit_per_song_setting_on_for_0550_only(self):
        self.assertEqual({song: row["removalHold"] for song, row in ENGINE_SONGS.items()},
                         {"0510": False, "0540": False, "0550": True, "0340": False})
        for song in ENGINE_SONGS:
            _, _, receipt = self.run_prepare(song)
            _, kwargs = self.material.call_args
            hold = song == "0550"
            self.assertEqual({key: kwargs[key] for key in ("activation_speed", "cue_fade_expiry", "removal_hold",
                                                           "source_lane_ends", "byte_quantized_ramps")},
                             {"activation_speed": True, "cue_fade_expiry": "dispatch_frame", "removal_hold": hold,
                              "source_lane_ends": True, "byte_quantized_ramps": True}, song)
            rules = receipt["engineRules"]
            self.assertEqual((rules["song"], rules["removalHold"], rules["materialOptions"]["removal_hold"],
                              rules["removalHoldSource"]), (song, hold, hold, REMOVAL_HOLD_SOURCE))

    def test_the_engine_song_keeps_every_gate(self):
        with self.assertRaisesRegex(ValueError, "explicit engine setting"):
            self.run_prepare("0999")
        for option, value in (("restore_rest_on_removal", False), ("loop2", "lane"), ("material_lane_ends", False)):
            with self.assertRaisesRegex(ValueError, "The engine rules need"):
                self.run_prepare(**{option: value})
        with self.assertRaisesRegex(ValueError, "The engine rules need"):
            self.run_prepare(take_storage="stored")
        with self.assertRaisesRegex(ValueError, "cracker particles"):
            self.run_prepare(include_cracker_particles=True)
        with self.assertRaisesRegex(ValueError, "The success ending changes a laser lane"):
            self.run_prepare(laser_changes=True)

    def test_without_engine_song_the_lanes_and_receipt_are_the_previous_ones(self):
        _, _, receipt = self.run_prepare(song=None, laser_changes=True)
        self.assertNotIn("engineRules", receipt)
        self.assertEqual(self.laser_calls, [])
        self.assertTrue(all("rate" not in call and "ending" not in call for call in self.cue_calls))
        _, kwargs = self.material.call_args
        self.assertFalse({"activation_speed", "cue_fade_expiry", "removal_hold"} & set(kwargs))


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
