"""Static stages (stage_static, maintainer decision D02 static (a)): a song whose timeline gives the stage no stage
command installs it without cue movement; cues missing for other reasons stay refused. Unit stage commands
(UNIT_STAGE_RULE): op 2xx commands compile with the unit stage program and feed the same stage path."""

from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import stage_static
from stage_scene_motion import encode_motion
from stage_static import (
    STATIC_DEVICE_CHECK, STATIC_EDITOR_GAP, STATIC_STAGE_REASONS, STATIC_STAGE_RULE, UNIT_ENGINE_GAPS, UNIT_ENGINE_RULE,
    UNIT_GAPS, UNIT_LANE_RULE, UNIT_CHECK_RULE, UNIT_LASER_RULE, UNIT_MATERIAL_BUDGET_RULE, UNIT_PALETTE_RULE,
    UNIT_STAGE_REASON, UNIT_STAGE_RULE, SCENE_MODE_RULE, chart_tempo, scene_mode, stage_cue_tracks,
    stage_laser_schedule, unit_engine_options, unit_inputs, unit_material_curves, unit_palette_lanes,
    unit_program_check, unit_stage_tracks,
)
from stage_timeline_materials import GEOMETRY_COUNTS, MATERIAL_TARGETS_SCHEMA, material_target_geometry
from stage_timeline_transforms import stream_motion
from webtools.core import sifac_native_laser, sifac_stage_program
from webtools.core.sifac_stage_program import NO_CUE_REASONS, NoStageCues
from webtools.core.sifac_stage_timeline import read_timeline


class StageCueTrackTests(unittest.TestCase):
    def outcome(self, reason):
        error = NoStageCues(reason, f"no cue: {reason}", stage="stX", commands=0)
        with patch.object(sifac_stage_program, "compile_cues", side_effect=error) as compile_cues:
            return stage_cue_tracks("timeline", ["cue"], duration=8., source_id="s"), compile_cues

    def test_only_a_source_without_stage_commands_is_static(self):
        self.assertEqual(set(STATIC_STAGE_REASONS), {"no_op299", "no_op299_record", "past_duration"})
        self.assertLessEqual(set(STATIC_STAGE_REASONS), set(NO_CUE_REASONS))
        for reason in STATIC_STAGE_REASONS:
            with self.subTest(reason=reason):
                (tracks, ledger), compile_cues = self.outcome(reason)
                compile_cues.assert_called_once_with("timeline", ["cue"], duration=8., source_id="s")
                self.assertEqual(tracks, [])
                self.assertEqual(ledger, {"rule": STATIC_STAGE_RULE, "reason": reason, "message": f"no cue: {reason}",
                                          "details": {"stage": "stX", "commands": 0}, "editor": STATIC_EDITOR_GAP,
                                          "deviceChecks": [{"check": "staticStage", "rule": STATIC_DEVICE_CHECK}]})

    def test_the_ledger_names_the_editor_gap(self):
        """STATIC_EDITOR_GAP: an empty motion document has no editor MVSTG packet; one with a curve has."""
        with self.assertRaisesRegex(ValueError, "Invalid stage animation curve count"):
            encode_motion({"duration": 8., "curves": []}, 1, "scene", "key")
        packet = encode_motion({"duration": 8., "curves": [], "materialCurves": [
            {"material": "monitor_001", "property": "_EmissiveColor.r", "keys": [[0., 1., 0., 0.]]}]}, 1, "scene", "key")
        self.assertEqual(packet[:8], b"MVSTG02\0")

    def test_missing_cues_for_other_reasons_stay_refused(self):
        refused = set(NO_CUE_REASONS) - set(STATIC_STAGE_REASONS)
        self.assertEqual(refused, {"no_soundtrack", "bad_duration", "no_ordinary_track", "unit_stage_commands"})
        for reason in refused:
            with self.subTest(reason=reason), self.assertRaisesRegex(NoStageCues, f"no cue: {reason}"):
                self.outcome(reason)
        with patch.object(sifac_stage_program, "compile_cues", side_effect=ValueError("other")), \
                self.assertRaisesRegex(ValueError, "other"):
            stage_cue_tracks("timeline", [])

    def test_compiled_cues_pass_through(self):
        with patch.object(sifac_stage_program, "compile_cues", return_value=[{"id": "lane"}]):
            self.assertEqual(stage_cue_tracks("timeline", []), ([{"id": "lane"}], None))


class StageLaserScheduleTests(unittest.TestCase):
    """The laser schedule of a static stage: its cue compile (same gimmick cues, same timeline) has no cue either."""

    @staticmethod
    def schedule(static_stage, compile_schedule):
        return stage_laser_schedule(static_stage, compile_schedule, "timeline", "gimmicks", "lasers", "hierarchy",
                                    audio_lead=.5, tempos=[], duration=8.)

    def test_a_static_stage_starts_no_laser(self):
        for reason in STATIC_STAGE_REASONS:
            with self.subTest(reason=reason):
                compile_schedule = MagicMock(side_effect=NoStageCues(reason, "no cue"))
                self.assertEqual(self.schedule({"reason": reason}, compile_schedule),
                                 {"fps": sifac_native_laser._FPS, "presets": {}, "emitters": []})
                compile_schedule.assert_called_once_with("timeline", "gimmicks", "lasers", "hierarchy",
                                                         audio_lead=.5, tempos=[], duration=8.)

    def test_other_outcomes_are_unchanged(self):
        schedule = {"fps": 60, "presets": {0: {}}, "emitters": [{"name": "laser"}]}
        self.assertIs(self.schedule({"reason": "no_op299"}, MagicMock(return_value=schedule)), schedule)
        self.assertIs(self.schedule(None, MagicMock(return_value=schedule)), schedule)
        for static_stage, reason in ((None, "no_op299"), ({"reason": "no_op299"}, "no_op299_record"),
                                     ({"reason": "no_op299"}, "unit_stage_commands")):
            with self.subTest(static_stage=static_stage, reason=reason), \
                    self.assertRaisesRegex(NoStageCues, "no cue"):
                self.schedule(static_stage, MagicMock(side_effect=NoStageCues(reason, "no cue")))
        with self.assertRaisesRegex(ValueError, "one laser emitter"):
            self.schedule({"reason": "no_op299"}, MagicMock(side_effect=ValueError("The stage needs one laser emitter")))

    def test_a_unit_stage_starts_no_laser(self):
        """UNIT_LASER_RULE: the laser compile of a unit stage ends with the same 'unit_stage_commands'."""
        compile_schedule = MagicMock(side_effect=NoStageCues(UNIT_STAGE_REASON, "no cue"))
        self.assertEqual(self.schedule({"rule": UNIT_STAGE_RULE, "reason": UNIT_STAGE_REASON}, compile_schedule),
                         {"fps": sifac_native_laser._FPS, "presets": {}, "emitters": []})
        with self.assertRaisesRegex(NoStageCues, "no cue"):
            self.schedule({"reason": UNIT_STAGE_REASON}, MagicMock(side_effect=NoStageCues("no_op299", "no cue")))


CUE_OPTIONS = {"audio_lead": .5, "tempos": [(0, 500000)], "source_id": "s", "duration": 8., "take_names": {"a"},
               "motion_entries": ["entry"]}
ENGINE_KIND3 = {"kind3": "fade_driven", "anmt_takes": ["glow"], "take_fps": {"glow": 30.},
                "take_end_frames": {"glow": 15.}}
# UNIT_ENGINE_RULE: the compile_unit_cues options of the engine set (without the track of the ending)
UNIT_ENGINE = {"rate": "engine_double", "take_advance": "engine", "first_update": "dispatch_frame",
               "kind3": "fade_driven", "anmt_takes": ["glow"], "take_fps": {"glow": 30.},
               "take_end_frames": {"glow": 15.}, "sub_animation": "engine"}
UNIT = {"gimmicks": b"gmk", "lasers": b"lsb", "stage_id": "st101", "score": Path("score.pac")}


class StageCueUnitTests(unittest.TestCase):
    """stage_cue_tracks with unit inputs: compile_cues first; 'unit_stage_commands' compiles the unit program
    (UNIT_STAGE_RULE). The bulk route's cue table calls the same helper."""

    def program(self, outcome, unit=UNIT, **options):
        effect = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
        with patch.object(sifac_stage_program, "compile_cues", **effect) as compile_cues, \
                patch.object(stage_static, "unit_stage_tracks",
                             return_value=([{"label": "lane"}], {"rule": UNIT_STAGE_RULE})) as unit_tracks:
            return stage_cue_tracks("timeline", ["cue"], unit=unit, **options), compile_cues, unit_tracks

    def test_unit_commands_compile_the_unit_program_from_the_same_options(self):
        error = NoStageCues(UNIT_STAGE_REASON, "op 2xx", stage="st101", commands=3)
        (tracks, receipt), compile_cues, unit_tracks = self.program(error, **CUE_OPTIONS)
        compile_cues.assert_called_once_with("timeline", ["cue"], **CUE_OPTIONS)
        unit_tracks.assert_called_once_with("timeline", **UNIT, **CUE_OPTIONS)
        self.assertEqual(tracks, [{"label": "lane"}])
        self.assertEqual(receipt, {"rule": UNIT_STAGE_RULE, "noStageCues": {
            "message": "op 2xx", "details": {"stage": "st101", "commands": 3}}})

    def test_without_unit_inputs_and_for_other_reasons_the_outcome_is_unchanged(self):
        with self.assertRaisesRegex(NoStageCues, "op 2xx"):
            self.program(NoStageCues(UNIT_STAGE_REASON, "op 2xx"), unit=None)
        for reason in ("no_ordinary_track", "no_soundtrack", "bad_duration"):
            with self.subTest(reason=reason), self.assertRaisesRegex(NoStageCues, "no cue"):
                self.program(NoStageCues(reason, "no cue"))
        for reason in STATIC_STAGE_REASONS:
            with self.subTest(reason=reason):
                (tracks, static), _, unit_tracks = self.program(NoStageCues(reason, "no cue"))
                self.assertEqual((tracks, static["rule"], static["reason"]), ([], STATIC_STAGE_RULE, reason))
                unit_tracks.assert_not_called()
        (tracks, static), _, unit_tracks = self.program([{"id": "lane"}], **CUE_OPTIONS)
        self.assertEqual((tracks, static), ([{"id": "lane"}], None))
        unit_tracks.assert_not_called()

    def test_a_compile_cues_option_without_a_unit_form_is_refused(self):
        """A lane rule option has no unit form, and the engine scene options map only as the whole rule set
        (UNIT_ENGINE_RULE); neither is dropped."""
        with self.assertRaisesRegex(ValueError, r"\['loop0'\] have no unit form"):
            self.program(NoStageCues(UNIT_STAGE_REASON, "op 2xx"), **CUE_OPTIONS, loop0="clip_end")
        with self.assertRaisesRegex(ValueError, "the whole engine rule set"):
            self.program(NoStageCues(UNIT_STAGE_REASON, "op 2xx"), **CUE_OPTIONS, rate="engine", ending="success")

    def test_the_engine_scene_options_compile_the_unit_program_with_the_unit_engine_options(self):
        """UNIT_ENGINE_RULE: the whole engine set maps to compile_unit_cues' options with the latch frame of the
        ending."""
        scene = {**sifac_stage_program.ENGINE_SCENE_OPTIONS, **ENGINE_KIND3, "ending": "success", "appeal_frame": 5070}
        with patch.object(sifac_stage_program, "ending_switch_frame", return_value=5071) as switch:
            _, _, unit_tracks = self.program(NoStageCues(UNIT_STAGE_REASON, "op 2xx"), **CUE_OPTIONS, **scene)
        switch.assert_called_once_with("timeline", 5070)
        unit_tracks.assert_called_once_with("timeline", **UNIT, **CUE_OPTIONS, engine=(
            {**UNIT_ENGINE, "track": "success_latch_on", "latch_frame": 5071},
            {"rule": UNIT_ENGINE_RULE, "ending": "success", "appealFrame": 5070, "latchFrame": 5071,
             "track": "success_latch_on"}))

    def test_without_a_switch_frame_or_with_the_fail_ending_the_latch_stays_off(self):
        scene = {**sifac_stage_program.ENGINE_SCENE_OPTIONS, **ENGINE_KIND3}
        with patch.object(sifac_stage_program, "ending_switch_frame", return_value=None):
            options, record = unit_engine_options({**scene, "ending": "success", "appeal_frame": 5070}, "timeline")
        self.assertEqual((options, record["track"], record["latchFrame"]), (UNIT_ENGINE, "success_latch_off", None))
        with patch.object(sifac_stage_program, "ending_switch_frame") as switch:
            options, record = unit_engine_options({**scene, "ending": "fail"}, "timeline")
        switch.assert_not_called()
        self.assertEqual((options, record["ending"], record["appealFrame"]), (UNIT_ENGINE, "fail", None))
        for bad in ({**scene, "ending": "fail", "clock": "nominal"}, {**scene, "ending": "success"},
                    {**scene, "ending": "fail", "kind3": "none"}):
            with self.assertRaisesRegex(ValueError, "the whole engine rule set"):
                unit_engine_options(bad, "timeline")

    def test_unit_inputs_read_the_stage_pac_controls(self):
        from webtools.core import sifac_stage_source

        arcs = [{"data.pac": b"data"}, {"gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"}]
        with patch.object(sifac_stage_source, "_read_pac", return_value=(b"raw", None)) as read_pac, \
                patch.object(sifac_stage_source, "decoder_modules", return_value=["native"]), \
                patch.object(sifac_stage_source, "_arc", side_effect=lambda data, native: arcs.pop(0)):
            self.assertEqual(unit_inputs(Path("in/st101.pac"), "score.pac", expected_sha256="ab"),
                             {"gimmicks": b"gmk", "lasers": b"lsb", "stage_id": "st101", "score": Path("score.pac")})
        read_pac.assert_called_once_with(Path("in/st101.pac"), "ab")
        arcs = [{"data.pac": b"data"}, {"laser_data.lsb": b"lsb"}]
        with patch.object(sifac_stage_source, "_read_pac", return_value=(b"raw", None)), \
                patch.object(sifac_stage_source, "decoder_modules", return_value=["native"]), \
                patch.object(sifac_stage_source, "_arc", side_effect=lambda data, native: arcs.pop(0)), \
                self.assertRaisesRegex(ValueError, "missing its original cue table"):
            unit_inputs(Path("st101.pac"), "score.pac")


class SceneModeTests(unittest.TestCase):
    def test_the_scene_mode_is_the_stage_group_and_only_a_group_other_than_0_is_receipted(self):
        """SCENE_MODE_RULE: st001-st019 0 (the previous value), st101-st112 1, st301-st312 2; a stand-in name 0."""
        self.assertEqual(scene_mode(Path("in/st001.pac")), (0, None))
        self.assertEqual(scene_mode(Path("st019.pac")), (0, None))
        self.assertEqual(scene_mode(Path("in/st101.pac")),
                         (1, {"rule": SCENE_MODE_RULE, "stage": "st101", "sceneMode": 1}))
        self.assertEqual(scene_mode("st305.pac")[0], 2)
        for name in ("st.pac", "x.pac", "stage/st010.pac", "st999.pac"):
            with self.subTest(name=name):
                self.assertEqual(scene_mode(Path(name)), (0, None))

def unit_lanes():
    def event(kind, loop_mode=1, outcomes=(), authored=None, cue=0, **values):
        palette = {} if authored is None else {"materialPalette": {"selectorMode": authored, "applyMode": 2}}
        return {"stageSourceCue": {"id": cue, "kind": kind, "loopMode": loop_mode, **palette},
                "values": {"sourceCueKind": kind, "outcomes": [{"type": row} for row in outcomes], **values}}

    def ledger(index, opcode, outcome, track=(3, 1)):
        return {"id": f"sifac-stage:ledger:{index}:{track[0]}.{track[1]}",
                "values": {"opcode": opcode, "outcome": {"type": outcome}, "track": list(track),
                           "sourceFrame": 100 * index, "unitType": 27}}

    return [{"kind": "take", "label": "kaidan", "events": [
                event(1, 0, authored=1, cue=1, colourCode=12, animationTake="101_kaidan_01"),
                event(1, 0x100, authored=1, cue=3, colourCode=1, animationTake="101_five_01"),
                event(1, 2, ["loop_mode_2_take_lane_only"], authored=15, cue=4, colourCode=15, colourLocked=True)]},
            {"kind": "laser", "label": "laserbeam_01", "events": [event(2, laserIndex=7), event(2, laserIndex=3)]},
            {"kind": "spot", "label": "spot", "events": [event(3, outcomes=["kind3_clip_time_fade_driven"])]},
            {"kind": "ledger", "label": "ledger", "events": [
                ledger(17, 212, "no_stage_target"), ledger(18, 201, "branch_not_selected", (3, 2)),
                ledger(19, 212, "no_stage_target")]}]


class UnitStageTracksTests(unittest.TestCase):
    def tracks(self, lasers=b"lsb"):
        from webtools.core import sifac_stage_lighting, sifac_stage_unit_program as unit

        chart = {"ppqn": 480, "rows": [(0, 500000)]}
        with patch.object(unit, "compile_unit_cues", return_value=unit_lanes()) as compile_unit_cues, \
                patch.object(unit, "unit_cues", return_value=["unit cue"]) as unit_cues, \
                patch.object(sifac_stage_lighting, "parse_stage_laser_data",
                             return_value={"records": [0] * 9}) as laser_data, \
                patch.object(stage_static, "chart_tempo",
                             return_value=(chart, "score_1210_00_x_ch1.scd", True)) as tempo:
            result = unit_stage_tracks("timeline", b"gmk", lasers, stage_id="st101", score="score.pac", **CUE_OPTIONS)
        unit_cues.assert_called_once_with(b"gmk")
        tempo.assert_called_once_with(Path("score.pac"))
        compile_unit_cues.assert_called_once_with(
            "timeline", ["unit cue"], **CUE_OPTIONS, clip_lookup="engine", stage_group=1,
            laser_presets=None if lasers is None else 9, chart_tempo_map=chart, tempo_maps_agree=True)
        self.assertEqual(laser_data.call_count, 0 if lasers is None else 1)
        return result

    def test_the_stage_lanes_and_the_receipt(self):
        tracks, receipt = self.tracks()
        self.assertEqual([lane["label"] for lane in tracks], ["kaidan", "laserbeam_01", "spot"])
        # UNIT_PALETTE_RULE: the commanded code is the kind-1 palette selector of the lanes
        self.assertEqual([event["stageSourceCue"]["materialPalette"]["selectorMode"] for event in tracks[0]["events"]],
                         [12, 1, 15])
        self.assertEqual(receipt, {
            "rule": UNIT_STAGE_RULE, "reason": UNIT_STAGE_REASON, "stage": "st101",
            "options": {"track": "success_latch_off", "rate": "unit", "clip_lookup": "engine", "stage_group": 1,
                        "laser_presets": 9, "kind3": "none", "sub_animation": "unresolved", "take_advance": "none",
                        "dispatch_delay_ms": 0, "first_update": "dispatch_frame"},
            "chartTempo": {"chart": "score_1210_00_x_ch1.scd", "mapsAgree": True, "tempoRows": 1},
            "lanes": 3, "activations": 6, "activationsByKind": {"1": 3, "2": 2, "3": 1},
            "takeActivations": 2, "takes": ["101_five_01", "101_kaidan_01"],
            "outcomes": {"kind3_clip_time_fade_driven": 1, "loop_mode_2_take_lane_only": 1},
            "ledger": {"rule": receipt["ledger"]["rule"], "events": 3,
                       "outcomes": {"branch_not_selected": 1, "no_stage_target": 2}, "opcodes": {"201": 1, "212": 2},
                       # ledger_commands: one row per command, its timeline event index from the event id
                       "commands": [
                           {"event": 17, "track": [3, 1], "opcode": 212, "frame": 1700, "unitType": 27,
                            "outcome": "no_stage_target"},
                           {"event": 18, "track": [3, 2], "opcode": 201, "frame": 1800, "unitType": 27,
                            "outcome": "branch_not_selected"},
                           {"event": 19, "track": [3, 1], "opcode": 212, "frame": 1900, "unitType": 27,
                            "outcome": "no_stage_target"}]},
            "laneRules": {"rule": UNIT_LANE_RULE, "loopMode0TakeActivations": 2, "loopMode2LaneOnly": 1},
            "lasers": {"rule": UNIT_LASER_RULE, "droppedActivations": 2, "lanes": ["laserbeam_01"], "presets": [3, 7]},
            "palette": {"rule": UNIT_PALETTE_RULE, "kind1Activations": 3, "commandedDiffers": 1, "takeActivations": 2,
                        "takeActivationsCommandedDiffers": 1, "colourLocked": 1, "codes": {"1": 1, "12": 1, "15": 1},
                        "authoredController": 2, "controller": 1, "controllerCues": [3]},
            "gaps": list(UNIT_GAPS)})
        from webtools.core.sifac_stage_unit_program import LEDGER_RULE

        self.assertEqual(receipt["ledger"]["rule"], LEDGER_RULE)

    def test_a_stage_without_laser_data_passes_no_preset_count(self):
        self.assertIsNone(self.tracks(lasers=None)[1]["options"]["laser_presets"])

    def test_the_engine_options_reach_the_unit_program_and_the_receipt(self):
        """UNIT_ENGINE_RULE: the options of unit_engine_options go to compile_unit_cues; the receipt says them, counts
        the sub-animation takes and kind-3 clips, and lists the engine gaps."""
        from webtools.core import sifac_stage_lighting, sifac_stage_unit_program as unit

        lanes = unit_lanes()
        lanes[2]["events"][0]["values"].update(kind3Clip="fade", subAnimationTake="101_spot01")
        engine = ({**UNIT_ENGINE, "track": "success_latch_on", "latch_frame": 5070},
                  {"rule": UNIT_ENGINE_RULE, "ending": "success", "appealFrame": 5070, "latchFrame": 5070,
                   "track": "success_latch_on"})
        with patch.object(unit, "compile_unit_cues", return_value=lanes) as compile_unit_cues, \
                patch.object(unit, "unit_cues", return_value=["unit cue"]), \
                patch.object(sifac_stage_lighting, "parse_stage_laser_data", return_value={"records": [0] * 9}), \
                patch.object(stage_static, "chart_tempo", return_value=(None, None, None)):
            _, receipt = unit_stage_tracks("timeline", b"gmk", b"lsb", stage_id="st101", score="score.pac",
                                           **CUE_OPTIONS, engine=engine)
        self.assertEqual(compile_unit_cues.call_args.kwargs, {
            **CUE_OPTIONS, "clip_lookup": "engine", "stage_group": 1, "laser_presets": 9, "chart_tempo_map": None,
            "tempo_maps_agree": None, **engine[0]})
        self.assertEqual(receipt["options"], {
            "track": "success_latch_on", "rate": "engine_double", "clip_lookup": "engine", "stage_group": 1,
            "laser_presets": 9, "kind3": "fade_driven", "sub_animation": "engine", "take_advance": "engine",
            "dispatch_delay_ms": 0, "first_update": "dispatch_frame", "latch_frame": 5070})
        self.assertEqual(receipt["engine"], {**engine[1], "subAnimationActivations": 1, "kind3Clips": {"fade": 1}})
        self.assertEqual(receipt["gaps"], list(UNIT_ENGINE_GAPS))


class UnitProgramCheckTests(unittest.TestCase):
    """UNIT_CHECK_RULE: stage_cue_tracks on the PAC's own inputs; a ValueError (NoStageCues included) is the
    refusal text, anything else compiles."""

    def check(self, **tracks):
        from webtools.core import sifac_stage_cues, sifac_stage_program, sifac_stage_source

        unit = {"gimmicks": b"gmk", "lasers": None, "stage_id": "st101", "score": Path("score.pac")}
        with patch.object(stage_static, "unit_inputs", return_value=unit) as inputs, \
                patch.object(sifac_stage_source, "read_motion_entries", return_value=[{"name": "101_a.bmarc"}]), \
                patch.object(sifac_stage_program, "score_clock", return_value=(1.5, ["tempo"])), \
                patch.object(sifac_stage_cues, "parse_gimmick_data", return_value=["cue"]), \
                patch.object(stage_static, "stage_cue_tracks", **tracks) as cue_tracks:
            result = unit_program_check(Path("st101.pac"), b"timeline", "score.pac", duration=99.0)
        inputs.assert_called_once_with(Path("st101.pac"), "score.pac", expected_sha256=None)
        cue_tracks.assert_called_once_with(
            b"timeline", ["cue"], unit=unit, audio_lead=1.5, tempos=["tempo"], source_id="sifac-stage", duration=99.0,
            take_names={"101_a"}, motion_entries=[{"name": "101_a.bmarc"}])
        return result

    def test_a_unit_program_compiles(self):
        lanes = [{"events": [1, 2]}, {"events": [3]}]
        error, summary = self.check(return_value=(lanes, {"reason": UNIT_STAGE_REASON}))
        self.assertIsNone(error)
        self.assertEqual(summary, {"rule": UNIT_CHECK_RULE, "compiles": True, "reason": UNIT_STAGE_REASON,
                                   "lanes": 2, "activations": 3})

    def test_an_op299_program_has_no_reason(self):
        self.assertEqual(self.check(return_value=([], None))[1]["reason"], None)

    def test_a_refusal_is_the_error_text(self):
        error, summary = self.check(side_effect=NoStageCues("no_ordinary_track", "no single (3, 1) track"))
        self.assertEqual(error, "NoStageCues: no single (3, 1) track")
        self.assertEqual(summary, {"rule": UNIT_CHECK_RULE, "compiles": False})


class UnitPaletteTests(unittest.TestCase):
    """UNIT_PALETTE_RULE: compile_program colours a unit activation's take from its commanded colour code; only code
    1 reads controller_palette, and a locked record keeps its authored code."""

    @staticmethod
    def lanes():
        from webtools.core import sifac_stage_unit_program as unit

        def event(index, authored, code, locked=False, slot=0):
            cue = {"id": index, "kind": 1, "loopMode": 1, "unknownIds": [slot, 0, 17],
                   "materialPalette": {"selectorMode": authored, "applyMode": 2},
                   "unitFields": {"colourCode": authored}}
            values = {"sourceCueKind": 1, "animationTake": "take", "clipIn": 0., "repeat": True, "colourCode": code,
                      "paletteIndex": unit.palette_index(code, 1), "outcomes": []}
            return {"id": index, "start": float(index), "duration": 1., "stageSourceCue": cue,
                    "values": {**values, **({"colourLocked": True} if locked else {})}}

        return [{"kind": "take", "label": "lamp", "events": [
                    event(0, 1, 12), event(1, 1, 1, slot=1), event(2, 15, 15, locked=True), event(3, 1, 20),
                    event(4, 1, 0)]},
                {"kind": "spot", "label": "spot", "events": [
                    {"stageSourceCue": {"id": 9, "kind": 3}, "values": {"sourceCueKind": 3, "colourCode": 12}}]}]

    def test_the_commanded_code_selects_the_palette_and_only_code_1_reads_the_controller(self):
        from webtools.core import sifac_stage_emission

        source = self.lanes()
        lanes, receipt = unit_palette_lanes(source)
        self.assertEqual(self.lanes(), source)  # the input lanes are not changed
        self.assertIs(lanes[0]["events"][1], source[0]["events"][1])  # code == authored: the same event
        self.assertIs(lanes[1]["events"][0], source[1]["events"][0])  # not a kind-1 record
        self.assertEqual(lanes[0]["events"][0]["stageSourceCue"]["unitFields"], {"colourCode": 1})
        self.assertEqual(receipt, {"rule": UNIT_PALETTE_RULE, "kind1Activations": 5, "commandedDiffers": 3,
                                   "takeActivations": 5, "takeActivationsCommandedDiffers": 3, "colourLocked": 1,
                                   "codes": {"0": 1, "1": 1, "12": 1, "15": 1, "20": 1}, "authoredController": 4,
                                   "controller": 1, "controllerCues": [1]})
        materials = {"lamp": {"bmlRecords": [0]}}
        takes = [{"name": "take", "fps": 30., "endFrame": 30., "tracks": [
            {"material": "lamp", "channels": [{"code": 10, "frames": [[0, 1., 1., 1.]]}]}]}]
        palette = [[index / 32, 0., 0., 1.] for index in range(23)]
        program = sifac_stage_emission.compile_program(materials, takes, lanes, palette=palette,
                                                       controller_palette=[5, 6], scene_mode=1)
        events = {event["id"]: event for event in program["events"]}
        self.assertEqual({key: (event["paletteSelectorMode"], event["paletteControllerSlot"], event["paletteIndex"])
                          for key, event in events.items()},
                         {0: (12, None, 12), 1: (1, 1, 6), 2: (15, None, 15), 3: (20, None, 21), 4: (0, None, 0)})
        for event in lanes[0]["events"]:  # PALETTE_RULE: the same mapping as the activation's paletteIndex
            expected = event["values"]["paletteIndex"]
            if expected != "controller" and not event["values"].get("colourLocked"):
                self.assertEqual(events[event["id"]]["paletteIndex"], expected)
        self.assertEqual(events[0]["paletteRgba"], palette[12])

    def test_an_activation_without_a_colour_code_is_refused(self):
        lanes = self.lanes()
        lanes[0]["events"][0]["values"]["colourCode"] = None
        with self.assertRaisesRegex(ValueError, "gimmick 0 has no colour code"):
            unit_palette_lanes(lanes)


class ChartTempoTests(unittest.TestCase):
    def test_a_chart_channel_1_scd_is_read_as_given_and_other_scores_give_none(self):
        from webtools.core import sifac_stage_unit_program as unit

        with TemporaryDirectory() as folder, \
                patch.object(unit, "read_chart_tempo_map", side_effect=lambda data: {"rows": [data]}):
            root = Path(folder)
            for name in ("score_1210_00_natunotobira_ch1.scd", "score_1210_00_natunotobira_ch2.scd", "x.btlb"):
                (root / name).write_bytes(b"scd")
            self.assertEqual(chart_tempo(root / "score_1210_00_natunotobira_ch1.scd"),
                             ({"rows": [b"scd"]}, "score_1210_00_natunotobira_ch1.scd", None))
            for name in ("score_1210_00_natunotobira_ch2.scd", "x.btlb"):
                self.assertEqual(chart_tempo(root / name), (None, None, None), name)

    def test_a_score_pac_gives_chart_00_and_whether_the_charts_agree(self):
        from webtools.core import sifac_stage_source, sifac_stage_unit_program as unit

        def run(members):
            with TemporaryDirectory() as folder, \
                    patch.object(sifac_stage_source, "decoder_modules", return_value=[None]), \
                    patch.object(sifac_stage_source, "_arc", return_value=members), \
                    patch.object(unit, "read_chart_tempo_map", side_effect=lambda data: {"rows": [data[:1]]}):
                (Path(folder) / "score.pac").write_bytes(b"pac")
                return chart_tempo(Path(folder) / "score.pac")

        members = {"score_1210_01_a_ch1.scd": b"A1", "score_1210_00_a_ch1.scd": b"A0",
                   "score_1210_00_a_ch2.scd": b"B", "score_1210_lyrics_a.btlb": b"C"}
        self.assertEqual(run(members), ({"rows": [b"A"]}, "score_1210_00_a_ch1.scd", True))
        self.assertEqual(run({**members, "score_1210_02_a_ch1.scd": b"D"})[2], False)
        self.assertEqual(run({"score_1210_01_a_ch1.scd": b"A"}), (None, None, None))


class UnitMaterialBudgetTests(unittest.TestCase):
    """UNIT_MATERIAL_BUDGET_RULE with a stand-in compile: take a has 5 keys, b 60, c 30."""

    KEYS = {"a": 5, "b": 60, "c": 30}
    SURFACE = {"takes": {"a": {"bindings": {"m1": 0}}, "b": {"bindings": {"m3": 0, "m2": 0}},
                         "c": {"bindings": {"m4": 0}}},
               "events": [{"take": "a"}, {"take": "b"}, {"take": "b"}, {"take": "c"}], "other": 1}

    def compile(self, limit):
        def compile_curves(surface, **options):
            self.assertEqual(options, {"duration": 8.})
            self.assertEqual({event["take"] for event in surface["events"]}, set(surface["takes"]))
            keys = sum(self.KEYS[name] for name in surface["takes"])
            if keys > limit:
                raise ValueError("The native stage exceeds the material key limit.")
            return [{"material": name, "keys": [[0.]] * self.KEYS[name]} for name in sorted(surface["takes"])]

        return compile_curves

    def test_a_program_within_the_limits_is_unchanged(self):
        surface, curves, budget = unit_material_curves(self.SURFACE, self.compile(95), duration=8.)
        self.assertIs(surface, self.SURFACE)
        self.assertEqual((len(curves), budget), (3, None))

    def test_the_largest_takes_are_left_out_until_the_program_fits(self):
        surface, curves, budget = unit_material_curves(self.SURFACE, self.compile(50), duration=8.)
        self.assertEqual((sorted(surface["takes"]), [event["take"] for event in surface["events"]], surface["other"]),
                         (["a", "c"], ["a", "c"], 1))
        self.assertEqual(budget, {"rule": UNIT_MATERIAL_BUDGET_RULE, "materialKeys": 35, "dropped": [
            {"take": "b", "keys": None, "events": 2, "materials": ["m2", "m3"]}]})  # b is over the limit alone
        _, _, budget = unit_material_curves(self.SURFACE, self.compile(20), duration=8.)
        self.assertEqual(([row["take"] for row in budget["dropped"]], budget["materialKeys"]), (["b", "c"], 5))
        _, _, budget = unit_material_curves(self.SURFACE, self.compile(70), duration=8.)
        self.assertEqual(budget["dropped"], [{"take": "b", "keys": 60, "events": 2, "materials": ["m2", "m3"]}])

    def test_other_errors_and_a_program_that_never_fits_are_refused(self):
        with self.assertRaisesRegex(ValueError, "other"):
            unit_material_curves(self.SURFACE, MagicMock(side_effect=ValueError("other")), duration=8.)
        with self.assertRaisesRegex(ValueError, "every take left out"):
            unit_material_curves(self.SURFACE, self.compile(-1), duration=8.)


class StaticInstallInputTests(unittest.TestCase):
    def test_a_static_stage_streams_an_empty_clip(self):
        empty = {"duration": 8., "curves": []}
        with self.assertRaisesRegex(ValueError, "Choose the typed source and generated transform curves"):
            stream_motion(empty, {})
        _, bindings, endpoints, _ = stream_motion(empty, {}, static_stage=True)
        self.assertEqual((bindings, endpoints), ([], []))

    def test_static_material_targets_may_name_no_target(self):
        descriptor = {"schema": MATERIAL_TARGETS_SCHEMA, "stageSha256": sha256(b"stage").hexdigest(),
                      "geometry": dict.fromkeys(GEOMETRY_COUNTS, 0), "targets": {}}
        with self.assertRaisesRegex(ValueError, "Invalid standalone material renderer paths"):
            material_target_geometry(b"stage", None, {}, descriptor)
        static = {**descriptor, "staticStage": {"rule": STATIC_STAGE_RULE, "reason": "no_op299"}}
        self.assertEqual(material_target_geometry(b"stage", None, {}, static), ({}, dict.fromkeys(GEOMETRY_COUNTS, 0)))


_DONOR = os.environ.get("ELICHIKA_TEST_TIMELINE_DONOR")


@unittest.skipUnless(_DONOR, "Set ELICHIKA_TEST_TIMELINE_DONOR to the stock Android so2035 expert bindings Timeline.")
class StaticInstallTest(unittest.TestCase):
    """install() of a static stage on the real Timeline donor (stage side stood in, as StoredTakeTimelineTest)."""

    def install(self, material_targets):
        import UnityPy
        import stage_timeline_materials
        import stage_timeline_transforms as writer
        from test_stage_scene_takes import NODES, transforms_of

        original = UnityPy.load
        rig = MagicMock(path_id=7)
        rig.assets_file.name = "CAB-stage"
        animator = MagicMock()
        animator.type.name = "Animator"
        animator.read_typetree.return_value = {"m_GameObject": writer.pptr(7)}
        stage = MagicMock()
        stage.file.save.return_value = b"saved stage"
        reopened = MagicMock()
        reopened.assets = [SimpleNamespace(name="CAB-stage", objects={99: animator})]
        geometry = dict.fromkeys(GEOMETRY_COUNTS, 0)

        def load(raw):
            return stage if raw == b"UnityFS\0stage" else reopened if raw == b"saved stage" else original(raw)

        with patch.object(writer.UnityPy, "load", side_effect=load), \
                patch.object(writer, "parsed_scene_identity", return_value="scene"), \
                patch.object(writer, "transform_tree", return_value=(rig, {}, transforms_of(NODES), "/Target/Rig")), \
                patch.object(writer, "add_animator", return_value=99), \
                patch.object(stage_timeline_materials, "material_target_geometry", return_value=({}, geometry)):
            return writer.install(b"UnityFS\0stage", Path(_DONOR).read_bytes(), b"animator",
                                  {"duration": 8., "curves": [], "materialCurves": []},
                                  material_targets=material_targets)

    def test_the_static_clip_binds_nothing_and_the_receipt_names_the_reason(self):
        import UnityPy
        import stage_timeline_transforms as writer

        _, timeline, receipt = self.install({"staticStage": {"rule": STATIC_STAGE_RULE, "reason": "no_op299_record"}})
        self.assertEqual((receipt["staticStage"], receipt["transformBindings"], receipt["materialBindings"],
                          receipt["scalarChannels"]), ("no_op299_record", 0, 0, 0))
        written, = UnityPy.load(timeline).assets
        item, = written.objects[writer.TRACK].read_typetree(check_read=True)["m_Clips"]
        clip = written.objects[written.objects[item["m_Asset"]["m_PathID"]].read_typetree(
            check_read=True)["m_Clip"]["m_PathID"]].read_typetree(check_read=True)
        self.assertEqual(clip["m_ClipBindingConstant"]["genericBindings"], [])
        with self.assertRaisesRegex(ValueError, "Choose the typed source and generated transform curves"):
            self.install({})


class UnitPrepareStageTest(unittest.TestCase):
    """prepare_stage on a unit stage, with stand-ins for the source decoders and the Unity writer: the unit lanes feed
    the takes (no lane-rule recompile, no l0_lane_ends), the material budget and an empty laser schedule."""

    DURATION = 108.169021  # 1210: float32(duration) > duration (MATERIAL_END_KEY_RULE)

    def run_prepare(self, **options):
        import sifac_0540_stage
        import stage_scene_takes
        from sifac_0540_stage import prepare_stage
        from webtools.core import sifac_native_stage, sifac_stage_emission, sifac_stage_material_motion
        from webtools.core import sifac_stage_source

        edge = unpack("<f", pack("<f", self.DURATION))[0]
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": [], "materials": []}, "textures": [],
                 "sourceCues": [{"clip": None}], "motionTakes": [], "materialTakes": [], "sourceMaterialEmission": {}}
        surface = {"takes": {"big": {"bindings": {"floor": 0}}, "small": {"bindings": {"lamp": 0}}},
                   "events": [{"take": "big"}, {"take": "small"}]}
        unit_error = NoStageCues(UNIT_STAGE_REASON, "op 2xx", stage="st101", commands=2)

        def materials(program, **kwargs):
            if "big" in program["takes"]:
                raise ValueError("The native stage exceeds the material key limit.")
            return [{"material": "lamp", "property": "_EmissiveColor.r", "keys": [[0., 1., 0., 0.], [edge, 1., 0., 0.]]}]

        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "common/laserbeam1.btx", "stage.btlb", "stock.unity3d"):
                (root / name).write_bytes(name.encode())

            def stub(owner, name, value=None, **kwargs):
                return stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))

            stub(sifac_stage_source, "load_native", stage)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"})
            stub(sifac_stage_source, "read_motion_entries", ["entry"])
            stub(sifac_stage_program, "score_clock", (3750, []))
            self.compile_cues = stub(sifac_stage_program, "compile_cues", side_effect=unit_error)
            self.unit_tracks = stub(stage_static, "unit_stage_tracks",
                                    ([{"label": "lane", "events": []}], {"rule": UNIT_STAGE_RULE,
                                                                         "reason": UNIT_STAGE_REASON}))
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            self.program = stub(sifac_stage_emission, "compile_program", surface)
            stub(stage_scene_takes, "read_take_sources", {})
            self.takes = stub(stage_scene_takes, "compile_takes", ([], {"activations": []}))
            stub(sifac_native_stage, "build_motion_curves", [])
            self.materials = stub(sifac_stage_material_motion, "compile_native_material_curves", side_effect=materials)
            stub(sifac_native_laser, "compile_schedule", side_effect=unit_error)
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)
            self.root = root
            return prepare_stage(root, root / "stock.unity3d", root / "stage-shader.unity3d",
                                 root / "stock-cube.unity3d", root / "laser-shader.unity3d",
                                 stage_pac=root / "st101.pac", stage_timeline_path=root / "stage.btlb",
                                 score_path=root / "score.pac", duration=self.DURATION, skip_empty_laser_rig=True,
                                 **options)

    def test_the_unit_lanes_build_the_stage(self):
        from sifac_0540_stage import MATERIAL_END_KEY_RULE

        _, motion, receipt = self.run_prepare(time_varying_takes=True, l0_lane_ends=True, loop2="finish_cycle_hold")
        self.compile_cues.assert_called_once()  # no lane-rule recompile (UNIT_LANE_RULE)
        self.unit_tracks.assert_called_once_with(
            b"stage.btlb", gimmicks=b"gmk", lasers=b"lsb", stage_id="st101", score=self.root / "score.pac",
            audio_lead=3750, tempos=[], source_id="sifac-stage", duration=self.DURATION, take_names=set(),
            motion_entries=["entry"])
        tracks, _ = self.takes.call_args.args[1:3]
        self.assertEqual(tracks, [{"label": "lane", "events": []}])
        self.assertNotIn("l0_lane_ends", self.takes.call_args.kwargs)
        unit = receipt["unitStageProgram"]
        self.assertEqual((unit["rule"], unit["noStageCues"]),
                         (UNIT_STAGE_RULE, {"message": "op 2xx", "details": {"stage": "st101", "commands": 2}}))
        self.assertEqual(unit["materialBudget"]["dropped"],
                         [{"take": "big", "keys": None, "events": 1, "materials": ["floor"]}])
        self.assertNotIn("staticStage", receipt)
        self.assertEqual((receipt["laserEmitters"], receipt["laserRigSkipped"]), (0, True))
        curve, = motion["materialCurves"]
        self.assertEqual(curve["keys"][-1][0], self.DURATION)
        self.assertEqual(receipt["materialEndKeys"], {"rule": MATERIAL_END_KEY_RULE, "moved": 1})
        self.assertEqual(self.program.call_args.kwargs["scene_mode"], 1)  # SCENE_MODE_RULE: st101 is group 1
        # UNIT_PALETTE_RULE: compile_program gets the unit lanes, which carry the commanded colour codes
        self.assertEqual(self.program.call_args.args[2], [{"label": "lane", "events": []}])
        self.assertEqual(receipt["sceneMode"], {"rule": SCENE_MODE_RULE, "stage": "st101", "sceneMode": 1})

    def test_the_engine_rules_compile_the_unit_program_with_its_engine_options(self):
        """prepare_stage(engine_rules='e3') on a unit stage: the unit program gets the engine options
        (UNIT_ENGINE_RULE) and the takes the engine rules on the unit lanes (unit_lanes, no l0_lane_ends); the lasers
        are not built (no laser lane compile)."""
        scene = {**sifac_stage_program.ENGINE_SCENE_OPTIONS, **ENGINE_KIND3, "ending": "success", "appeal_frame": 5070}
        from webtools.core import sifac_stage_material_motion

        with patch("sifac_0540_stage._engine_scene", return_value=(scene, {"rules": {}})), \
                patch.object(sifac_stage_program, "ending_switch_frame", return_value=5070), \
                patch.object(sifac_stage_material_motion, "byte_ramp_channels", return_value=[]), \
                patch.object(sifac_stage_material_motion, "source_lane_fades", return_value=[]):
            _, _, receipt = self.run_prepare(engine_rules="e3", time_varying_takes=True, restore_rest_on_removal=True,
                                             l0_lane_ends=True, loop2="finish_cycle_hold", material_lane_ends=True,
                                             byte_quantized_ramps=True)
        options, record = self.unit_tracks.call_args.kwargs["engine"]
        self.assertEqual((options["rate"], options["track"], options["latch_frame"], record["rule"]),
                         ("engine_double", "success_latch_on", 5070, UNIT_ENGINE_RULE))
        self.assertEqual({key: self.takes.call_args.kwargs.get(key) for key in ("engine", "unit_lanes", "l0_lane_ends")},
                         {"engine": True, "unit_lanes": True, "l0_lane_ends": None})
        self.assertEqual(receipt["engineRules"]["laserLanes"]["built"], False)
        self.assertTrue(self.materials.call_args.kwargs["removal_hold"])

    def test_end_keys_move_only_when_the_duration_rounds_up_in_float32(self):
        from sifac_0540_stage import _clamp_end_keys

        edge = unpack("<f", pack("<f", self.DURATION))[0]
        curves = [{"keys": [[0., 1.], [edge, 2.]]}, {"keys": [[edge, 3.]]}]
        self.assertEqual(_clamp_end_keys(curves, self.DURATION), 2)
        self.assertEqual(curves, [{"keys": [[0., 1.], [self.DURATION, 2.]]}, {"keys": [[self.DURATION, 3.]]}])
        self.assertEqual(pack("<f", self.DURATION), pack("<f", edge))  # the stored time is unchanged
        curves = [{"keys": [[97.5, 1.]]}]
        self.assertEqual((_clamp_end_keys(curves, 97.5), curves), (0, [{"keys": [[97.5, 1.]]}]))


_LIVE_ZIP = os.environ.get("SIFAC_TEST_LIVE_ZIP")
_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_TOOLS = os.environ.get("SIFAC_TOOLS_DIR")


@unittest.skipUnless(_LIVE_ZIP and _PACS and _TOOLS,
                     "Set SIFAC_TEST_LIVE_ZIP (the PS4 live.zip), SIFAC_TEST_STAGE_PAC_DIR and SIFAC_TOOLS_DIR.")
class UnitStageSourceTest(unittest.TestCase):
    """1210 (Aqours) on st101 through stage_cue_tracks with prepare_stage's inputs (proof 2026-12-12)."""

    def test_1210_on_st101(self):
        import zipfile
        from webtools.core import sifac_stage_source as source

        native = source.decoder_modules()[0]
        pac = Path(_PACS) / "st101.pac"
        stage = source.load_native(pac)
        packed, _ = source._read_pac(pac, stage["sha256"])
        controls = source._arc(source._arc(packed, native)["data.pac"], native)
        with TemporaryDirectory() as folder, zipfile.ZipFile(_LIVE_ZIP) as archive:
            live = source._arc(archive.read("live/1210/1210.pac"), native)
            timeline = source._arc(live["timeline.pac"], native)["scene_stage_1210_00.btlb"]
            if timeline.startswith(b"cmp\0"):
                timeline = source._decompress(timeline, native)
            score = Path(folder) / "score.pac"
            score.write_bytes(live["score.pac"])
            lead, tempos = sifac_stage_program.score_clock(score)
            options = {"audio_lead": lead, "tempos": tempos, "source_id": "sifac-stage", "duration": 108.169021,
                       "take_names": {take.name for take in stage["motionTakes"]} |
                       {take["name"] for take in stage["materialTakes"]},
                       "motion_entries": source.read_motion_entries(pac, expected_sha256=stage["sha256"])}
            with self.assertRaisesRegex(NoStageCues, "") as caught:
                stage_cue_tracks(timeline, stage["sourceCues"], **options)
            self.assertEqual(caught.exception.reason, UNIT_STAGE_REASON)
            unit = unit_inputs(pac, score, expected_sha256=stage["sha256"])
            self.assertEqual(unit, {"gimmicks": controls["gimmick_data.gmk"], "lasers": controls.get("laser_data.lsb"),
                                    "stage_id": "st101", "score": score})
            tracks, receipt = stage_cue_tracks(timeline, stage["sourceCues"], unit=unit, **options)
        self.assertEqual(receipt["reason"], UNIT_STAGE_REASON)
        self.assertEqual(len(tracks), receipt["lanes"])
        self.assertEqual(receipt["chartTempo"], {"chart": "score_1210_00_natunotobira_ch1.scd", "mapsAgree": True,
                                                 "tempoRows": 1})
        self.assertEqual((receipt["lanes"], receipt["activations"], receipt["activationsByKind"],
                          receipt["takeActivations"]),
                         (25, 350, {"1": 111, "2": 12, "3": 215, "4": 5, "6": 7}, 90))
        self.assertEqual(receipt["takes"], ["101_Lightbar", "101_colorLine_01", "101_five_01", "101_kaidan_01",
                                            "101_s_spot_side_01", "101_spotside"])
        self.assertEqual(receipt["outcomes"], {"kind3_clip_time_fade_driven": 215, "loop_mode_2_take_lane_only": 21,
                                               "sub_animation_unresolved": 28})
        self.assertEqual((receipt["ledger"]["events"], receipt["ledger"]["outcomes"], receipt["ledger"]["opcodes"]),
                         (225, {"branch_not_selected": 103, "no_stage_target": 122},
                          {"201": 91, "207": 6, "210": 3, "212": 125}))
        self.assertEqual((receipt["lasers"]["droppedActivations"], receipt["lasers"]["presets"]), (12, [3, 4, 7, 8]))
        # UNIT_PALETTE_RULE: 68 of the 90 take activations get a commanded code other than the authored one; 109 of the
        # 111 kind-1 activations hit records authored with code 1, of which 22 (cues 1, 3, 6, 8, 10) still command 1
        self.assertEqual({key: value for key, value in receipt["palette"].items() if key != "rule"}, {
            "kind1Activations": 111, "commandedDiffers": 87, "takeActivations": 90,
            "takeActivationsCommandedDiffers": 68, "colourLocked": 0,
            "codes": {"0": 8, "1": 22, "11": 15, "12": 20, "15": 3, "17": 23, "18": 20}, "authoredController": 109,
            "controller": 22, "controllerCues": [1, 3, 6, 8, 10]})
        for lane in tracks:
            for event in lane["events"]:
                palette = event["stageSourceCue"].get("materialPalette")
                if palette is not None:
                    self.assertEqual(palette["selectorMode"], event["values"]["colourCode"])
        # ledger_commands: one row per ledger command, its event index the timeline's
        commands = receipt["ledger"]["commands"]
        self.assertEqual(len(commands), 225)
        indices = {event["index"]: event for track in read_timeline(timeline) for event in track["events"]}
        for row in commands:
            self.assertEqual((indices[row["event"]]["opcode"], indices[row["event"]]["sourceFrame"]),
                             (row["opcode"], row["frame"]))

    def test_1210_unit_program_check(self):
        """UNIT_CHECK_RULE (port_song P0): the cheap check compiles 1210 on st101 as prepare_stage does, and the
        st011 op 299 stage (no op 299 command: a static stage) also compiles."""
        import zipfile
        from webtools.core import sifac_stage_source as source

        native = source.decoder_modules()[0]
        with TemporaryDirectory() as folder, zipfile.ZipFile(_LIVE_ZIP) as archive:
            live = source._arc(archive.read("live/1210/1210.pac"), native)
            timeline = source._arc(live["timeline.pac"], native)["scene_stage_1210_00.btlb"]
            if timeline.startswith(b"cmp\0"):
                timeline = source._decompress(timeline, native)
            score = Path(folder) / "score.pac"
            score.write_bytes(live["score.pac"])
            error, summary = unit_program_check(Path(_PACS) / "st101.pac", timeline, score, duration=108.169021)
            static = unit_program_check(Path(_PACS) / "st011.pac", timeline, score, duration=108.169021)
        self.assertIsNone(error)
        self.assertEqual({key: value for key, value in summary.items() if key != "rule"},
                         {"compiles": True, "reason": UNIT_STAGE_REASON, "lanes": 25, "activations": 350})
        self.assertEqual((static[0], static[1]["compiles"], static[1]["reason"], static[1]["lanes"]),
                         (None, True, "no_op299", 0))


if __name__ == "__main__":
    unittest.main()
