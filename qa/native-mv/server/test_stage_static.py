"""Static stages (stage_static, maintainer decision D02 static (a)): a song whose timeline gives the stage no stage
command installs it without cue movement; cues missing for other reasons stay refused."""

from hashlib import sha256
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from stage_scene_motion import encode_motion
from stage_static import (
    STATIC_DEVICE_CHECK, STATIC_EDITOR_GAP, STATIC_STAGE_REASONS, STATIC_STAGE_RULE, stage_cue_tracks,
    stage_laser_schedule,
)
from stage_timeline_materials import GEOMETRY_COUNTS, MATERIAL_TARGETS_SCHEMA, material_target_geometry
from stage_timeline_transforms import stream_motion
from webtools.core import sifac_native_laser, sifac_stage_program
from webtools.core.sifac_stage_program import NO_CUE_REASONS, NoStageCues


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


if __name__ == "__main__":
    unittest.main()
