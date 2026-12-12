"""Engine take lanes (stage_scene_takes.ENGINE_RULE, compile_takes(engine=True)) and the engine song option of
prepare_stage (ENGINE_SONG_RULE): the take speed, the take advance, the frozen take, the kind-3 fade, the shared
joint channel rule and the explicit per-song removal hold, all read from the ModTools lanes."""

from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import sifac_0540_stage
import stage_scene_takes
from sifac_0540_stage import (ENGINE_SONG_GAPS, ENGINE_SONG_IDENTITY_RULE, ENGINE_SONGS, REMOVAL_HOLD_SOURCE,
                              prepare_stage)
from stage_scene_takes import ENGINE_RULE, UNREAD_MOTION_RULE, compile_takes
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

    def run_prepare(self, song="0550", laser_changes=False, data_song=None, identity=None, unit_ops=(), light=False,
                    unread=None, laser_emitters=(), **options):
        """``data_song`` (default: ``song``) is the ENGINE_SONGS song whose identity the stand-in scene BTL and score
        PAC carry (F69 4608, switch 4610, or ``identity``); ``unit_ops`` adds op 2xx events to the stand-in BTL;
        ``light`` gives the engine take activation KIND3_LIGHT_RULE values; ``unread`` is what the stand-in take
        reader lists as unread motions; ``laser_emitters`` is the stand-in laser schedule's emitters."""
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": NODES, "materials": []}, "textures": [],
                 "sourceCues": [{"clip": "ray"}, {"clip": None}], "motionTakes": [RAY[0]], "materialTakes": [],
                 "sourceMaterialEmission": {}}
        ray = clip_end(engine(event("ray", 1., 1., order=1, clip_in=ADVANCE),
                              **({"lightPlayValue": 1.} if light else {})), 2.)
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
            stub(sifac_stage_timeline, "read_timeline",
                 [{"kind": 3, "id": 1, "events": [{"opcode": 299}, *({"opcode": op} for op in unit_ops)]}])
            owner = song if data_song is None else data_song
            if owner in ENGINE_SONGS:
                stack.enter_context(patch.dict(ENGINE_SONGS, {owner: {
                    **ENGINE_SONGS[owner], "timelineSha256": sha256(b"stage.btlb").hexdigest(),
                    "scorePacSha256": sha256(b"score.pac").hexdigest(), "appealFrame": 4608, "switchFrame": 4610,
                    **(identity or {})}}))
            stub(sifac_stage_cues, "parse_gimmick_data", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", {"events": [], "takes": {}})
            stub(stage_scene_takes, "read_take_sources", side_effect=sources)
            stack.enter_context(patch.object(sifac_native_stage, "build_motion_curves",
                                             lambda stage, tracks, duration, **kwargs: []))
            self.material = stub(sifac_stage_material_motion, "compile_native_material_curves", [])
            stub(sifac_stage_material_motion, "source_lane_fades", [])
            stub(sifac_stage_material_motion, "byte_ramp_channels", [])
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": list(laser_emitters)})
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            self.writer = stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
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
        for song in list(ENGINE_SONGS):  # run_prepare patches the song's identity row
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
        for song in ("0510", "0340"):
            with self.assertRaisesRegex(ValueError, "particles are built for songs 0540 / 0550 only"):
                self.run_prepare(song, include_cracker_particles=True)
        with self.assertRaisesRegex(ValueError, "need the effect PAC folder"):
            self.run_prepare(include_cracker_particles=True)
        with self.assertRaisesRegex(ValueError, "feeds only the engine-song particles"):
            self.run_prepare(effect_pacs=Path("effect"))
        with self.assertRaisesRegex(ValueError, "The success ending changes a laser lane"):
            self.run_prepare(laser_changes=True)

    def test_the_particles_take_the_kind_4_cues_of_the_success_lanes(self):
        """ENGINE_PARTICLE_RULE is fed the same success-ending compile_cues lanes as the takes, the gimmick table and
        the effect PACs; its receipt is engineRules.particles and its carrier goes to the stage writer."""
        import sifac_0540_particles

        built = {"rule": "r", "effects": [], "refused": [{"cue": "kamihubuki"}]}
        cracker = {"path": "ElichikaCrackerClock", "windows": [], "anchors": []}
        with ExitStack() as stack:
            prepare = stack.enter_context(patch.object(
                sifac_0540_particles, "prepare_engine_particles",
                MagicMock(side_effect=lambda stage, *args, **kwargs: (stage, cracker, built))))
            stack.enter_context(patch.object(sifac_stage_source, "read_model_members",
                                             MagicMock(return_value={"bml": b"bml"})))
            stack.enter_context(patch.object(sifac_native_laser, "decode_texture",
                                             MagicMock(return_value={"sourceSha256": "0" * 64})))
            stack.enter_context(patch.object(sifac_0540_stage, "add_laser_meshes", MagicMock(
                side_effect=lambda stage, lasers, texture: (stage, {"emitters": [{}], "fps": 60}))))
            _, _, receipt = self.run_prepare(include_cracker_particles=True, effect_pacs=Path("effect"),
                                             laser_emitters=[{}])
        (stage, lanes, gmk, folder, duration), kwargs = prepare.call_args
        self.assertEqual((gmk, folder, duration, kwargs), (b"gmk", Path("effect"), 8., {"bml": b"bml"}))
        engine_calls = [call for call in self.cue_calls if call.get("ending") == "success" and "take_lengths" not in call]
        self.assertEqual(len(engine_calls), 1)
        self.assertEqual(lanes[0]["events"][0]["values"]["speed"], SPEED)
        self.assertIs(receipt["engineRules"]["particles"], built)
        written = self.writer.call_args.kwargs["cracker"]
        self.assertEqual({key: written[key] for key in (*cracker, "duration")}, {**cracker, "duration": 8.})
        self.assertIsInstance(written["existingCurves"], list)

    def test_without_engine_song_the_lanes_and_receipt_are_the_previous_ones(self):
        _, _, receipt = self.run_prepare(song=None, laser_changes=True)
        self.assertNotIn("engineRules", receipt)
        self.assertEqual(self.laser_calls, [])
        self.assertTrue(all("rate" not in call and "ending" not in call for call in self.cue_calls))
        _, kwargs = self.material.call_args
        self.assertFalse({"activation_speed", "cue_fade_expiry", "removal_hold"} & set(kwargs))

    def test_the_engine_song_must_be_built_from_its_own_source_data(self):
        """ENGINE_SONG_IDENTITY_RULE: the per-song removal_hold follows the song's scene BTL and score PAC, not the
        label alone."""
        with self.assertRaisesRegex(ValueError, r"not song 0540's source data \(they match song 0550\)"):
            self.run_prepare("0540", data_song="0550")
        with self.assertRaisesRegex(ValueError, r"not song 0550's source data \(they match no rebuild song\)"):
            self.run_prepare("0550", data_song="none")
        with self.assertRaisesRegex(ValueError, "read as 4608 / 4610, not the recorded 4608 / 4611"):
            self.run_prepare("0550", identity={"switchFrame": 4611})
        with self.assertRaisesRegex(ValueError, "read as 4608 / 4610, not the recorded 4607 / 4610"):
            self.run_prepare("0550", identity={"appealFrame": 4607})
        _, _, receipt = self.run_prepare("0550")
        self.assertEqual(receipt["engineRules"]["identity"],
                         {"timelineSha256": sha256(b"stage.btlb").hexdigest(),
                          "scorePacSha256": sha256(b"score.pac").hexdigest(), "rule": ENGINE_SONG_IDENTITY_RULE})

    def test_an_op_2xx_timeline_and_the_spotlight_shafts_are_refused(self):
        with self.assertRaisesRegex(ValueError, "has 1 op 201-212 event"):
            self.run_prepare(unit_ops=(212,))
        with self.assertRaisesRegex(ValueError, "has 2 op 201-212 event"):
            self.run_prepare(unit_ops=(201, 207))
        self.run_prepare(unit_ops=(200, 213, 299))
        self.run_prepare(song=None, unit_ops=(201,))  # the gate is the engine song's
        with self.assertRaisesRegex(ValueError, "spotlight shafts"):
            self.run_prepare(include_spotlight_shafts=True)
        with self.assertRaisesRegex(ValueError, "spotlight shafts"):
            self.run_prepare(standalone_spotlight_shafts=True, standalone_output=Path("/nonexistent/standalone"))

    def test_the_receipt_lists_the_gaps_and_the_unused_kind_3_light_values(self):
        _, _, receipt = self.run_prepare()
        rules = receipt["engineRules"]
        self.assertEqual((rules["gaps"], rules["kind3LightActivations"]), (list(ENGINE_SONG_GAPS), 0))
        self.assertEqual(rules["rules"]["KIND3_LIGHT_RULE"], sifac_stage_program.KIND3_LIGHT_RULE)
        _, _, receipt = self.run_prepare(light=True)
        self.assertEqual(receipt["engineRules"]["kind3LightActivations"], 1)

    def test_unread_motions_are_listed_in_the_take_receipt(self):
        """UNREAD_MOTION_RULE: prepare_stage hands the take reader the stage's cue clips (with or without the engine
        song) and lists what it could not read."""
        motions = {"x_04kaidan_01.bmarc": "Invalid SIFAC BMA skeletal animation timing."}
        for song in ("0550", None):
            _, _, receipt = self.run_prepare(song, unread=motions)
            self.assertEqual(self.source_calls[-1]["cue_clips"], ["ray", None])
            self.assertEqual(receipt["timeVaryingTakes"]["unreadMotions"],
                             {"rule": UNREAD_MOTION_RULE, "motions": motions})
            _, _, receipt = self.run_prepare(song)
            self.assertNotIn("unreadMotions", receipt["timeVaryingTakes"])


_LIVE_ZIP = os.environ.get("SIFAC_TEST_LIVE_ZIP")
_TOOLS = os.environ.get("SIFAC_TOOLS_DIR")


@unittest.skipUnless(_LIVE_ZIP and _TOOLS, "Set SIFAC_TEST_LIVE_ZIP (the PS4 live.zip) and SIFAC_TOOLS_DIR.")
class EngineSongIdentitySourceTest(unittest.TestCase):
    """ENGINE_SONGS holds the identity of each rebuild song's own PS4 data: its scene BTL and score PAC pass under
    its own label only, with the F69 / switch frames of research r20 and no op 201-212 event."""

    def test_each_rebuild_song_passes_under_its_own_label_only(self):
        import zipfile

        native = sifac_stage_source.decoder_modules()[0]
        data = {}
        with TemporaryDirectory() as folder, zipfile.ZipFile(_LIVE_ZIP) as archive:
            for song in ENGINE_SONGS:
                live = sifac_stage_source._arc(archive.read(f"live/{song}/{song}.pac"), native)
                timeline = sifac_stage_source._arc(live["timeline.pac"], native)[f"scene_stage_{song}_00.btlb"]
                score = Path(folder) / f"{song}.pac"
                score.write_bytes(live["score.pac"])
                appeal = sifac_stage_program.score_appeal_frame(score)
                data[song] = (timeline, live["score.pac"], appeal,
                              sifac_stage_program.ending_switch_frame(timeline, appeal))
                self.assertEqual(sifac_0540_stage._unit_commands(timeline), 0, song)
        self.assertEqual({song: row[2:] for song, row in data.items()},
                         {"0510": (4218, 4218), "0540": (4608, 4608), "0550": (5056, 5056), "0340": (6231, 6256)})
        for label in ENGINE_SONGS:
            for song, row in data.items():
                if label == song:
                    identity = sifac_0540_stage._engine_song_identity(label, *row)
                    self.assertEqual((identity["timelineSha256"], identity["scorePacSha256"]),
                                     (ENGINE_SONGS[song]["timelineSha256"], ENGINE_SONGS[song]["scorePacSha256"]))
                else:
                    with self.assertRaisesRegex(ValueError, rf"not song {label}'s source data \(they match song {song}\)"):
                        sifac_0540_stage._engine_song_identity(label, *row)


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
