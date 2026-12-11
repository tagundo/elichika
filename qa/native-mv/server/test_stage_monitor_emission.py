"""SIFAC monitor emission (ANALYSIS2 2026-12-11 A5): ll3monitor has none, 'monitor_' follows the logo mode."""

from contextlib import ExitStack
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import sifac_0540_stage
from sifac_0540_stage import prepare_stage
from stage_monitor_emission import monitor_logo_curves, monitor_modes
from stage_shader_emission import source_emission_rgba
from webtools.core import (
    sifac_native_laser, sifac_native_stage, sifac_stage_emission, sifac_stage_material_motion, sifac_stage_program,
    sifac_stage_source,
)


def command(frame, selector, index=0, condition=0):
    """One opcode 114 row as read_monitor_commands gives it (ModTools 130f3f5: with gEmissionColorSource)."""
    row = {"sourceFrame": frame, "sourceIndex": index, "condition": "normal" if condition == 0 else "state4",
           "conditionValue": condition, "appliesInNormalPlay": condition == 0, "selector": selector, "mode": None}
    if 0 <= selector <= 9:
        if selector < 3:
            row.update(mode=("original", "rendererTexture", "movie")[selector], gEmissionColorSource="mad")
        else:
            row.update(mode="logo", logoIndex=selector - 3, gEmissionColor=[0., 0., 0., 1.],
                       gEmissionColorSource="logo")
    return row


def monitor_timeline(rows):
    """A stage BTLB of one kind 4 track of opcode 114 events (frame, condition word, selector)."""
    commands = b"".join(struct.pack("<IIHHIHh", frame, 0, 114, 4, 0, condition, selector)
                        for frame, condition, selector in rows)
    references = b"".join(struct.pack("<2I", 1, index * 20) for index in range(len(rows)))
    return (struct.pack("<4s5I", b"BTL\0", 1, len(rows), len(rows), 0, 0) +
            struct.pack("<4I", 4, 1, len(rows), 0) + references + commands)


def source(rgba, program="ll3model-00000000", emission=(0., 0., 0., 1.)):
    return {"vEmissionRgba": list(emission), "vModifierRgba": [1., 1., 1., 1.],
            "gEmissionByShader": [{"shader": program, "rgba": list(rgba)}]}


GREY = (0.1, 0.1, 0.1, 1.)
SOURCES = {"monitor_001": source(GREY), "monitor": source(GREY), "mon_002": source(GREY),
           "monitor_floor": source(GREY, "ll3monitor"), "monitor_004": source((0., 0., 0., 1.)),
           "wall_mt": source(GREY)}
DAILY = [command(0, 3), command(1350, 2, 1)]  # the 0510 Daring pattern: logo at frame 0, movie from frame 1350


class SourceEmissionTests(unittest.TestCase):
    def test_emission_colour_and_the_logo_mode(self):
        self.assertAlmostEqual(source_emission_rgba("wall_mt", SOURCES["wall_mt"])[0], 0.01)
        self.assertEqual(source_emission_rgba("wall_mt", SOURCES["wall_mt"], logo=True),
                         source_emission_rgba("wall_mt", SOURCES["wall_mt"]))
        self.assertEqual(source_emission_rgba("monitor_001", SOURCES["monitor_001"], logo=True), (0., 0., 0., 1.))
        for name in ("monitor", "mon_002"):  # the controller compares 8 bytes: 'monitor_'
            self.assertAlmostEqual(source_emission_rgba(name, SOURCES[name], logo=True)[0], 0.01)

    def test_ll3monitor_has_no_emission_term(self):
        self.assertIsNone(source_emission_rgba("monitor_floor", SOURCES["monitor_floor"]))
        self.assertIsNone(source_emission_rgba("monitor_floor", SOURCES["monitor_floor"], logo=True))
        self.assertIsNone(source_emission_rgba("none", None))


class MonitorModeTests(unittest.TestCase):
    def test_modes_follow_the_normal_play_commands(self):
        self.assertEqual(monitor_modes(DAILY, audio_lead=3750, duration=97.5), [[0., 26.25, 3], [26.25, 97.5, 2]])
        self.assertEqual(monitor_modes([], audio_lead=3750, duration=10.), [[0., 10., 0]])
        rows = [command(0, 9), command(60, 3, 1), command(120, 12, 2), command(180, 1, 3, condition=4),
                command(240, 0, 4), command(240, 4, 5), command(6000, 2, 6),
                {"sourceFrame": 300, "sourceIndex": 7, "appliesInNormalPlay": True, "selector": 50, "mode": None,
                 "brightness": .5}]
        # logo (9) at 0, logo again at 1 s (merged), selector 12 and the state-4 command ignored, mode 0 then logo
        # at the same instant (the later one wins), frame 6000 after the song.
        self.assertEqual(monitor_modes(rows, audio_lead=0, duration=50.), [[0., 50., 3]])
        self.assertEqual(monitor_modes([command(0, 2), command(120, 3, 1)], audio_lead=500, duration=10.),
                         [[0., 2.5, 2], [2.5, 10., 3]])

    def test_modes_from_the_modtools_rows(self):
        """The rows come from read_monitor_commands; a command's gEmissionColorSource decides the logo mode and its
        gEmissionColor must be the logo colour."""
        from webtools.core.sifac_stage_special_controls import read_monitor_commands

        rows = read_monitor_commands(monitor_timeline([(0, 0, 3), (1350, 0, 2), (1500, 1, 9), (1600, 0, 12)]))
        self.assertEqual([row.get("gEmissionColorSource") for row in rows], ["logo", "mad", "logo", None])
        for row, expected in zip(rows, (command(0, 3), command(1350, 2, 1))):
            self.assertEqual({key: row[key] for key in expected}, expected)  # the fixture rows are reader rows
        self.assertEqual(monitor_modes(rows, audio_lead=3750, duration=97.5), [[0., 26.25, 3], [26.25, 97.5, 2]])
        with self.assertRaisesRegex(ValueError, "logo monitor command has another colour"):
            monitor_modes([{**command(0, 3), "gEmissionColor": [0., 0., 0., 0.5]}], audio_lead=0, duration=9.)
        with self.assertRaisesRegex(ValueError, "Unknown SIFAC monitor command effect"):
            monitor_modes([{**command(0, 2), "gEmissionColorSource": "logo2"}], audio_lead=0, duration=9.)

    def test_logo_curves_only_for_monitor_materials_whose_emission_changes(self):
        with patch("webtools.core.sifac_stage_special_controls.read_monitor_commands", return_value=DAILY) as read:
            curves, receipt = monitor_logo_curves(b"timeline", SOURCES, set(SOURCES), audio_lead=3750, duration=97.5)
        read.assert_called_once_with(b"timeline")
        self.assertEqual([(curve["material"], curve["property"]) for curve in curves],
                         [("monitor_001", "_EmissiveColor." + axis) for axis in "rgb"])
        rest = source_emission_rgba("monitor_001", SOURCES["monitor_001"])[0]
        self.assertEqual(curves[0]["keys"], [[0., 0., 0., 0., True], [26.25, rest, 0., 0., False],
                                             [97.5, rest, 0., 0., False]])
        self.assertEqual(receipt["logoWindows"], [[0., 26.25]])
        self.assertEqual(list(receipt["materials"]), ["monitor_001"])

    def test_nothing_to_follow(self):
        with patch("webtools.core.sifac_stage_special_controls.read_monitor_commands") as read:
            self.assertEqual(monitor_logo_curves(b"", SOURCES, {"monitor", "mon_002", "monitor_004", "wall_mt",
                                                                "monitor_floor"}, audio_lead=0, duration=9.),
                             ([], None))
            read.assert_not_called()  # no 'monitor_' emission material changes in logo mode
        with patch("webtools.core.sifac_stage_special_controls.read_monitor_commands", return_value=[command(0, 2)]):
            self.assertEqual(monitor_logo_curves(b"", SOURCES, set(SOURCES), audio_lead=0, duration=9.), ([], None))

    def test_monitor_material_with_its_own_emission_curve_is_refused(self):
        other = [{"material": "monitor_001", "property": "_EmissiveColor.g", "keys": [[0., 0., 0., 0.]]}]
        with patch("webtools.core.sifac_stage_special_controls.read_monitor_commands", return_value=DAILY):
            with self.assertRaisesRegex(ValueError, "logo-mode emission is not modelled"):
                monitor_logo_curves(b"", SOURCES, {"monitor_001"}, other, audio_lead=3750, duration=97.5)


class PrepareStageTests(unittest.TestCase):
    """prepare_stage reads the render states only for a forward point light and adds the monitor curves."""

    def run_prepare(self, stage_extra, commands=()):
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": [], "materials": [{"name": "monitor_001"}]},
                 "textures": [], "sourceCues": [], "motionTakes": [], "materialTakes": [],
                 "sourceMaterialEmission": {"monitor_001": source(GREY)}, **stage_extra}
        calls = {}
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "stage.btlb", "stock.unity3d"):
                (root / name).write_bytes(name.encode())

            def stub(owner, name, value=None, **kwargs):
                calls[name] = stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))

            stub(sifac_stage_source, "load_native", stage)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"", "laser_data.lsb": b""})
            stub(sifac_stage_source, "read_motion_entries", [])  # CLIP_LOOKUP_DEFAULT_RULE
            stub(sifac_stage_source, "read_material_render_states", {"monitor_001": "state"})
            stub(sifac_stage_program, "score_clock", (3750, []))
            stub(sifac_stage_program, "compile_cues", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", {})
            stub(sifac_native_stage, "build_motion_curves", [])
            stub(sifac_stage_material_motion, "compile_native_material_curves",
                 [{"material": "wall_mt", "property": "_TintColor.a", "keys": [[0., 1., 0., 0.]]}])
            stub(sifac_native_laser, "compile_schedule", {"emitters": []})
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)  # the stand-in timeline bytes are no BTLB
            stack.enter_context(patch("webtools.core.sifac_stage_special_controls.read_monitor_commands",
                                      return_value=list(commands)))
            result = prepare_stage(root, root / "stock.unity3d", root / "stage-shader.unity3d",
                                   root / "stock-cube.unity3d", root / "laser-shader.unity3d",
                                   stage_pac=root / "st.pac", stage_timeline_path=root / "stage.btlb",
                                   score_path=root / "score.scd", duration=97.5, skip_empty_laser_rig=True)
        return result, calls

    def test_forward_point_light_passes_the_render_states(self):
        point = {"light": {"groupMask": 1, "kind": "point", "position": [0., 0., 0.], "color": [1, 1, 1, 255],
                           "effectiveColor": [1, 1, 1, 255],
                           "rangeMin": 5., "rangeMax": 10., "attenuation": 1.}}
        for attenuation, read in ((1., True), (0., False)):
            lights = {"sourceLighting": {"light": {"records": [{"light": {**point["light"],
                                                                          "attenuation": attenuation}}]}}}
            _, calls = self.run_prepare(lights)
            kwargs = calls["replace_sifac_stage"].call_args.kwargs
            self.assertEqual(calls["read_material_render_states"].called, read)
            self.assertEqual(kwargs.get("render_states"), {"monitor_001": "state"} if read else None)
        _, calls = self.run_prepare({})
        calls["read_material_render_states"].assert_not_called()

    def test_environment_without_file_is_listed_or_refused(self):
        """stage_environment_programs.FILELESS_RULE, always on: a drawn water-00 material without a tEnvMap file is
        listed; an emission material whose program samples tEnvMap without a file refuses the stage."""
        hierarchy = {"nodes": [], "materials": [{"name": "monitor_001"}, {"name": "water03_mt"}]}
        (_, _, receipt), _ = self.run_prepare({"hierarchy": hierarchy, "sourceMaterialEmission": {
            "monitor_001": source(GREY), "water03_mt": source(GREY, "water-00")}})
        self.assertEqual(receipt["sourceEnvironmentWithoutFile"]["materials"], {"water03_mt": ["water-00"]})
        (_, _, receipt), _ = self.run_prepare({})
        self.assertNotIn("sourceEnvironmentWithoutFile", receipt)
        with self.assertRaisesRegex(ValueError, "monitor_001 sample tEnvMap without a MAD file"):
            self.run_prepare({"sourceMaterialEmission": {"monitor_001": source(GREY, "ll3model-00003000")}})

    def test_monitor_logo_curves_join_the_material_curves(self):
        (_, motion, receipt), _ = self.run_prepare({}, DAILY)
        self.assertEqual([(curve["material"], curve["property"]) for curve in motion["materialCurves"]],
                         [*(("monitor_001", "_EmissiveColor." + axis) for axis in "bgr"), ("wall_mt", "_TintColor.a")])
        self.assertEqual(receipt["sourceMonitorEmission"]["logoWindows"], [[0., 26.25]])
        (_, motion, receipt), _ = self.run_prepare({}, [command(0, 2)])
        self.assertEqual(len(motion["materialCurves"]), 1)
        self.assertNotIn("sourceMonitorEmission", receipt)


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_SONG = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")


@unittest.skipUnless(_PACS and _SONG, "Set SIFAC_TEST_STAGE_PAC_DIR (the SIFAC PS4 stage/ folder) and "
                                      "ELICHIKA_TEST_ST011_INPUTS (scene_stage_0510_00.btlb and its score).")
class SourceMonitorTests(unittest.TestCase):
    def test_st101_monitor_001_follows_the_0510_logo_mode(self):
        song = Path(_SONG)
        lead, _ = sifac_stage_program.score_clock(song / "score_0510_00_daring_ch1.scd")
        timeline = (song / "scene_stage_0510_00.btlb").read_bytes()
        expected = lead / 1000 + 1350 / 60
        for name, materials in (("st101", ["monitor_001"]), ("st018", [])):
            with self.subTest(stage=name):
                pac = Path(_PACS) / f"{name}.pac"
                stage = sifac_stage_source.load_native(pac, skinned_draws=True)
                drawn = {row["name"] for row in stage["hierarchy"]["materials"]}
                curves, receipt = monitor_logo_curves(timeline, stage["sourceMaterialEmission"], drawn,
                                                      audio_lead=lead, duration=97.5)
                self.assertEqual(sorted({curve["material"] for curve in curves}), materials)
                if materials:
                    self.assertEqual(receipt["modes"], [[0., expected, 3], [expected, 97.5, 2]])
                    switch, = struct.unpack("<f", struct.pack("<f", expected))  # curve stamps are float32
                    rest = curves[0]["keys"][-1][1]
                    self.assertEqual([key[:2] for key in curves[0]["keys"]], [[0., 0.], [switch, rest], [97.5, rest]])
                    self.assertAlmostEqual(curves[0]["keys"][-1][1], 0.01)


if __name__ == "__main__":
    unittest.main()
