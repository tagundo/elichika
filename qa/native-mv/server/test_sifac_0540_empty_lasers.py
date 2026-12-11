"""An empty source laser set attaches no laser rig when asked, and changes nothing otherwise."""

from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import sifac_0540_stage
from sifac_0540_stage import prepare_stage
from stage_timeline_laser import source_emitters
from stage_timeline_transforms import install
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


EMITTER = {"name": "laser-0", "path": "Rig/locate_ef_laser_0/BeamMesh", "preset": 3,
           "spans": [{"start": 7.5, "end": 9.0, "phase": 0}]}


def schedule(*emitters):
    return {"fps": 60, "presets": {3: {"rayCount": 2}} if emitters else {}, "emitters": list(emitters)}


class SourceEmittersTest(unittest.TestCase):
    def test_documents_without_laser_motion_or_emitters_schedule_none(self):
        self.assertEqual(source_emitters({"duration": 9, "curves": []}), [])
        self.assertEqual(source_emitters({"duration": 9, "curves": [], "laserMotion": schedule()}), [])
        self.assertEqual(source_emitters({"duration": 9, "curves": [], "laserMotion": schedule(EMITTER)}), [EMITTER])

    def test_malformed_laser_motion_is_rejected(self):
        for laser in ([], {"fps": 60}, {"emitters": None}):
            with self.assertRaisesRegex(ValueError, "Invalid stage laser emitters"):
                source_emitters({"laserMotion": laser})


class PrepareStageLaserRigTest(unittest.TestCase):
    """Drive prepare_stage with stand-ins for the source decoders and the Unity writer."""

    def run_prepare(self, lasers, **options):
        calls = {}
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": [], "materials": []}, "textures": [],
                 "sourceCues": [], "motionTakes": [], "materialTakes": [], "sourceMaterialEmission": {}}
        beam_stage = {**stage, "hierarchy": {"nodes": [], "materials": [{"name": "SIFACStageBeam"}]}}
        texture = {"sourceSha256": "b" * 64}
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "common/laserbeam1.btx", "stage.btlb", "stock.unity3d"):
                (root / name).write_bytes(name.encode())

            def stub(owner, name, value=None, **kwargs):
                mock = stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))
                calls[name] = mock
                return mock

            stub(sifac_stage_source, "load_native", stage)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"})
            stub(sifac_stage_source, "read_motion_entries", [])  # CLIP_LOOKUP_DEFAULT_RULE
            stub(sifac_stage_program, "score_clock", (3750, []))
            stub(sifac_stage_program, "compile_cues", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", {})
            stub(sifac_native_stage, "build_motion_curves", [])
            stub(sifac_stage_material_motion, "compile_native_material_curves", [])
            stub(sifac_native_laser, "compile_schedule", lasers)
            stub(sifac_native_laser, "decode_texture", texture)
            stub(sifac_0540_stage, "add_laser_meshes", (beam_stage, lasers))
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)  # the stand-in timeline bytes are no BTLB
            result = prepare_stage(root, root / "stock.unity3d", root / "stage-shader.unity3d",
                                   root / "stock-cube.unity3d", root / "laser-shader.unity3d",
                                   stage_pac=root / "st.pac", stage_timeline_path=root / "stage.btlb",
                                   score_path=root / "score.scd", duration=97.5, **options)
        return result, calls

    def test_default_keeps_the_unused_beam_material_texture_and_shader(self):
        (data, motion, receipt), calls = self.run_prepare(schedule())
        calls["decode_texture"].assert_called_once()
        calls["add_laser_meshes"].assert_called_once()
        _, stage = calls["replace_sifac_stage"].call_args.args
        self.assertEqual(stage["hierarchy"]["materials"], [{"name": "SIFACStageBeam"}])
        self.assertEqual(calls["replace_sifac_stage"].call_args.kwargs["laser_shader"],
                         ("laser-shader.unity3d", "Shader", "AS/General/Transparent"))
        self.assertEqual(motion["laserMotion"], schedule())
        self.assertEqual((receipt["laserEmitters"], receipt["laserTextureSha256"]), (0, "b" * 64))
        self.assertNotIn("laserRigSkipped", receipt)

    def test_empty_schedule_skips_the_whole_rig_when_asked(self):
        (data, motion, receipt), calls = self.run_prepare(schedule(), skip_empty_laser_rig=True)
        calls["decode_texture"].assert_not_called()
        calls["add_laser_meshes"].assert_not_called()
        self.assertEqual([(call.args[0].name, *call.args[1:]) for call in calls["_template"].call_args_list],
                         [("stage-shader.unity3d", "Shader", "AS/Stage"), ("stock-cube.unity3d", "Cubemap")])
        _, stage = calls["replace_sifac_stage"].call_args.args
        self.assertEqual(stage["hierarchy"]["materials"], [])
        self.assertEqual(stage["textures"], [])
        self.assertIsNone(calls["replace_sifac_stage"].call_args.kwargs["laser_shader"])
        self.assertEqual(set(motion), {"duration", "curves", "materialCurves"})
        self.assertEqual((receipt["laserEmitters"], receipt["laserTextureSha256"], receipt["laserRigSkipped"]),
                         (0, None, True))

    def test_scheduled_emitters_ignore_the_option(self):
        lasers = schedule(EMITTER)
        default, default_calls = self.run_prepare(lasers)
        skipped, skipped_calls = self.run_prepare(lasers, skip_empty_laser_rig=True)
        self.assertEqual(skipped, default)
        def portable(calls):  # each run has its own temporary folder
            return [(tuple(arg.name if isinstance(arg, Path) else arg for arg in call.args), call.kwargs)
                    for call in calls.call_args_list]

        for name in ("decode_texture", "add_laser_meshes", "_template", "replace_sifac_stage"):
            self.assertTrue(default_calls[name].called, name)
            self.assertEqual(portable(skipped_calls[name]), portable(default_calls[name]), name)

    def test_shafts_and_particles_keep_needing_the_transparent_template(self):
        for option in ("include_spotlight_shafts", "include_cracker_particles"):
            with self.assertRaisesRegex(ValueError, "cannot be skipped"):
                self.run_prepare(schedule(), skip_empty_laser_rig=True, **{option: True})


class InstallLaserSkinTest(unittest.TestCase):
    """The option is decided before the combined-stage contract and before the stage is opened."""

    generated = [[{"path": "Rig/Joint", "property": "localPosition.x", "keys": [[0, 0, 0, 0, True]]}]]

    def test_default_still_rejects_a_skin_template_without_material_targets(self):
        with self.assertRaisesRegex(ValueError, "single laser source"):
            install(b"not unity", b"", b"", {"duration": 9, "curves": []}, generated_curves=self.generated,
                    laser_skin_template=b"skin")

    def test_empty_document_drops_the_skin_template_when_asked(self):
        for document in ({"duration": 9, "curves": []}, {"duration": 9, "curves": [], "laserMotion": schedule()}):
            with patch("stage_timeline_laser.prepare_rig", side_effect=AssertionError("laser skin prepared")):
                with self.assertRaisesRegex(ValueError, "not a plaintext UnityFS bundle"):
                    install(b"not unity", b"", b"", document, generated_curves=self.generated,
                            laser_skin_template=b"skin", skip_empty_laser_rig=True)

    def test_scheduled_emitters_keep_the_skin_template(self):
        document = {"duration": 9, "curves": [], "laserMotion": schedule(EMITTER)}
        with self.assertRaisesRegex(ValueError, "single laser source"):
            install(b"not unity", b"", b"", document, generated_curves=self.generated,
                    laser_skin_template=b"skin", skip_empty_laser_rig=True)


if __name__ == "__main__":
    unittest.main()
