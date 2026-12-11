"""Byte-quantized packed-colour ramps reach the streamed Unity clip as one held byte per 60 fps lane frame."""

from contextlib import ExitStack
from fractions import Fraction
import math
import os
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

import sifac_0540_stage
from sifac_0540_stage import prepare_stage
from stage_scene_motion import MATERIAL_PROPERTIES, _encode_curves
from stage_timeline_materials import material_binding
from stage_timeline_transforms import stream_motion
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source
from webtools.core.model_animation import _evaluate, _streamed

import numpy as np


def f32(value):
    return unpack("<f", pack("<f", value))[0]


MATERIALS = {"ray": {"vEmissionRgba": [0., 0., 0., 1.], "vModifierRgba": [1., 1., 1., 1.],
                     "gEmissionByShader": [], "uvOffset": [0., 0.]}}
# Source-like alpha ramp: linear keys every 2 frames, mostly non-integer, 0 -> 255 -> 0 over 0.4 s.
RAMP = {"code": 6, "frames": [0., 2., 4., 6., 8., 10., 12., 18., 24.],
        "values": [[0.], [.47024300694465637], [1.849061], [63.298343], [254.999], [255.], [255.], [8.086150], [0.]]}


def program(events, channel=RAMP, end_frame=24., *, channels=None, lane_values=None):
    take = {"name": "ray", "fps": 60., "endFrame": end_frame,
            "tracks": [{"material": "ray", "channels": channels or [channel]}]}
    lanes = [{"id": f"ray:{order}", "start": start, "duration": duration,
              "values": {"animationTake": "ray", "clipIn": clip_in, "repeat": repeat, "sourceCueOrder": [order, 0],
                         **((lane_values or {}) and {key: value(start) if callable(value) else value
                                                     for key, value in lane_values.items()})},
              "stageSourceCue": {"kind": 1, "loopMode": 3 if repeat else 0, "unknownIds": [-1, 3, -1],
                                 "materialPalette": {"selectorMode": 1, "applyMode": 0}}}
             for order, (start, duration, clip_in, repeat) in enumerate(events)]
    return sifac_stage_emission.compile_program(MATERIALS, [take], [{"events": lanes}], palette=[[1., 1., 1., 1.]],
                                                controller_palette=[0, 0])


def reference_byte(channel, seconds, fps=60.):
    """Independent exact evaluation of the stored keys, then the stored-byte rule."""
    position = Fraction(seconds) * Fraction(fps)
    frames = [Fraction(frame) for frame in channel["frames"]]
    values = [Fraction(row[0]) for row in channel["values"]]
    value = values[0] if position < frames[0] else values[-1]
    for index in range(len(frames) - 1):
        if frames[index] <= position < frames[index + 1]:
            share = (position - frames[index]) / (frames[index + 1] - frames[index])
            value = values[index] * (1 - share) + values[index + 1] * share
    return math.trunc(value) & 255


def stream(curves, duration):
    """Validate the material keys like the motion encoder, then stream and decode them like Unity."""
    _encode_curves(bytearray(), curves, "material", MATERIAL_PROPERTIES, duration, 0)
    path = "Rig/sunray/ElichikaMaterialSlot_01"
    rows = [(material_binding(path, curve["property"].rsplit(".", 1)[0], "rgba".index(curve["property"][-1])),
             curve["keys"]) for curve in curves]
    _, bindings, endpoints, words = stream_motion({"duration": duration, "curves": []}, {}, rows)
    if [binding["typeID"] for binding in bindings] != [23] * len(rows):
        raise AssertionError("material rows were not bound to the MeshRenderer")
    return _streamed({"curveCount": len(endpoints), "data": words}, None)


class StreamedByteRampTest(unittest.TestCase):

    def test_unity_value_times_255_is_the_source_byte_at_every_lane_frame(self):
        lanes = [(1.5, .3, 0., False), (2.5, .6, 0., False), (3.4, .5, .1, True)]
        curves = sifac_stage_material_motion.compile_native_material_curves(
            program(lanes), duration=4., byte_quantized_ramps=True)
        self.assertEqual([(curve["material"], curve["property"]) for curve in curves], [("ray", "_TintColor.a")])
        decoded, = stream(curves, 4.)
        period = Fraction(24, 60)
        checked = 0
        for start, length, clip_in, repeat in lanes:
            for frame in range(math.ceil(length * 60)):
                local = Fraction(clip_in) + Fraction(frame, 60)
                if repeat:
                    local %= period
                elif local >= period:
                    break
                byte = reference_byte(RAMP, local)
                for stamp in (f32(start + frame / 60), f32(start + (frame + .5) / 60)):
                    if stamp < f32(start + length):
                        value = f32(_evaluate(decoded, stamp))
                        self.assertEqual(value, f32(byte / 255), (start, frame))
                        self.assertEqual(round(value * 255), byte)
                        checked += 1
        self.assertGreater(checked, 100)
        # Rest alpha (vModifierRgba) before, between and after the lanes; the one-shot take ends after 0.4 s.
        for stamp in (0., 1.49, 1.81, 2.45, 3.05, 3.3, 3.95):
            self.assertEqual(_evaluate(decoded, f32(stamp)), 1., stamp)

    def test_streamed_segments_are_constant(self):
        curves = sifac_stage_material_motion.compile_native_material_curves(
            program([(0., 1., 0., False)]), duration=1., byte_quantized_ramps=True)
        decoded, = stream(curves, 1.)
        mode, segments = decoded
        self.assertEqual(mode, "cubic")
        self.assertTrue(all(coefficients[:3] == (0., 0., 0.) for _, coefficients in segments))
        values = [coefficients[3] for stamp, coefficients in segments if 0 <= stamp < f32(.4)]
        self.assertTrue(all(left != right for left, right in zip(values, values[1:])))


class PrepareStageByteRampTest(unittest.TestCase):
    """prepare_stage with stand-ins: the option reaches the compiler only when asked."""

    def run_prepare(self, compile_curves, surface=None, **options):
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": [], "materials": []}, "textures": [],
                 "sourceCues": [], "motionTakes": [], "materialTakes": [], "sourceMaterialEmission": {}}
        surface = surface or program([(1., .3, 0., False)])
        self.mocks = {}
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
            stub(sifac_stage_source, "read_motion_entries", [])  # CLIP_LOOKUP_DEFAULT_RULE
            stub(sifac_stage_program, "score_clock", (3750, []))
            self.mocks["cues"] = stub(sifac_stage_program, "compile_cues",
                                      side_effect=lambda *args, **kwargs: [] if "loop0" not in kwargs else SOURCE_LANES)
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            self.mocks["program"] = stub(sifac_stage_emission, "compile_program", surface)
            import stage_scene_takes
            stub(stage_scene_takes, "read_take_sources", {})
            stub(sifac_native_stage, "build_motion_curves", [])
            stack.enter_context(patch.object(sifac_stage_material_motion, "compile_native_material_curves",
                                             compile_curves))
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": []})
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)  # the stand-in timeline bytes are no BTLB
            return prepare_stage(root, root / "stock.unity3d", root / "stage-shader.unity3d",
                                 root / "stock-cube.unity3d", root / "laser-shader.unity3d",
                                 stage_pac=root / "st.pac", stage_timeline_path=root / "stage.btlb",
                                 score_path=root / "score.scd", duration=97.5, skip_empty_laser_rig=True, **options)

    def test_default_calls_the_compiler_as_before(self):
        calls = []

        def relay_style(program, *, duration):  # the relay replaces the compiler with exactly this signature
            calls.append(duration)
            return []

        _, motion, receipt = self.run_prepare(relay_style)
        self.assertEqual((calls, motion["materialCurves"]), ([97.5], []))
        self.assertNotIn("byteQuantizedRamps", receipt)
        with self.assertRaisesRegex(ValueError, "requiring byte quantization"):
            self.run_prepare(sifac_stage_material_motion.compile_native_material_curves)

    def test_option_quantizes_and_records_the_channels(self):
        _, motion, receipt = self.run_prepare(sifac_stage_material_motion.compile_native_material_curves,
                                              byte_quantized_ramps=True)
        curve, = motion["materialCurves"]
        self.assertEqual((curve["material"], curve["property"]), ("ray", "_TintColor.a"))
        self.assertEqual(receipt["byteQuantizedRamps"], {
            "rule": sifac_stage_material_motion.BYTE_RAMP_RULE,
            "channels": [{"take": "ray", "material": "ray", "code": 6, "property": "_TintColor.a", "sourceKeys": 9,
                          "rampSegments": 6, "events": ["ray:0"], "keys": len(curve["keys"])}]})
        self.assertEqual(receipt["materialCurves"], 1)

    def test_material_lane_ends_follow_the_source_lanes(self):
        compile_curves = sifac_stage_material_motion.compile_native_material_curves
        for options in ({"material_lane_ends": True},
                        {"material_lane_ends": True, "time_varying_takes": True, "l0_lane_ends": True},
                        {"material_lane_ends": True, "byte_quantized_ramps": True}):
            with self.assertRaisesRegex(ValueError, "Material lane ends need"):
                self.run_prepare(compile_curves, **options)
        surface = program([(1., .5, 0., False)], channels=[ONE_KEY], end_frame=60., lane_values=LANE_VALUES)
        _, motion, receipt = self.run_prepare(compile_curves, surface, material_lane_ends=True,
                                              time_varying_takes=True, l0_lane_ends=True, byte_quantized_ramps=True)
        self.assertIs(self.mocks["program"].call_args.args[2], SOURCE_LANES)  # the loop0="clip_end" lanes
        curve, = motion["materialCurves"]
        self.assertEqual((curve["material"], curve["property"]), ("ray", "_TintColor.a"))
        self.assertEqual(receipt["sourceLaneEnds"]["rule"], sifac_stage_material_motion.SOURCE_LANE_RULE)
        fade, = receipt["sourceLaneEnds"]["fades"]
        self.assertEqual((fade["event"], fade["form"], fade["fadeStart"]), ("ray:0", "compounding, then held",
                                                                             1. + 15 / 60))
        _, _, receipt = self.run_prepare(compile_curves, surface=None, time_varying_takes=True, l0_lane_ends=True,
                                         byte_quantized_ramps=True)
        self.assertEqual(self.mocks["program"].call_args.args[2], [])  # off: the window lanes, as before
        self.assertNotIn("sourceLaneEnds", receipt)


# A3-lanes fixtures: a one-key (godray-like) Mod.a and a UV scroll on a 1 s take; the window expires 0.234 s
# (14.04 lane frames -> k_exp = 15) into a 0.5 s lane.
SOURCE_LANES = [{"id": "source-lanes", "events": []}]
ONE_KEY = {"code": 6, "frames": [0.], "values": [[255.]]}
SCROLL = {"code": 4, "frames": [0., 60.], "values": [[0.], [-1.]]}
LANE_VALUES = {"laneEnd": "clip_end", "windowMilliseconds": 200 + 34, "windowStop": lambda start: start + .234,
               "fadeOutFrames": 8}


def eboot_fade(byte, step, count=8):
    """Independent float32 evaluation of the eboot cue fade multiply (0x22dd5a..0x22dd78)."""
    weight = np.float32(1) - np.float32(step) / np.float32(count)
    return math.trunc(float(np.float32(np.float32(np.float32(byte) / np.float32(255.)) * weight) * np.float32(255.)))


class StreamedLaneEndTest(unittest.TestCase):
    """A3-lanes through the streamed Unity clip: the B1 cue fade and the take-end hold, one byte per lane frame."""

    def test_one_key_alpha_compounds_and_keyed_alpha_returns_to_the_clip(self):
        for channels, keyed in (([ONE_KEY, SCROLL], False), ([RAMP], True)):
            end_frame = 60. if not keyed else 24.
            surface = program([(1., .5, 0., False)], channels=channels, end_frame=end_frame, lane_values=LANE_VALUES)
            curves = sifac_stage_material_motion.compile_native_material_curves(
                surface, duration=2., byte_quantized_ramps=True, source_lane_ends=True)
            alpha, = [curve for curve in curves if curve["property"] == "_TintColor.a"]
            decoded, = stream([alpha], 2.)
            clip, current = [], None
            for frame in range(30):
                byte = 255 if not keyed else reference_byte(RAMP, min(Fraction(frame, 60), Fraction(24, 60)))
                step = frame - 15
                if keyed and 0 <= step <= 8:
                    byte = eboot_fade(byte, step)
                elif not keyed and step >= 0:
                    if step <= 8:
                        current = eboot_fade(byte if current is None else current, step)
                    byte = current
                clip.append(byte)
            for frame, byte in enumerate(clip):
                for stamp in (f32(1. + frame / 60), f32(1. + (frame + .5) / 60)):
                    self.assertEqual(f32(_evaluate(decoded, stamp)), f32(byte / 255), (keyed, frame))
            if not keyed:
                self.assertEqual(clip[15:24], [255, 223, 167, 104, 52, 19, 4, 0, 0])
                self.assertEqual(set(clip[24:]), {0})
            else:
                self.assertEqual(clip[24:], [reference_byte(RAMP, Fraction(24, 60))] * 6)  # take-end hold
            for stamp in (.5, 1.5, 1.9):
                self.assertEqual(_evaluate(decoded, f32(stamp)), 1., stamp)  # rest outside the lane


_INPUTS = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")


@unittest.skipUnless(_INPUTS, "Set ELICHIKA_TEST_ST011_INPUTS to a folder with st011.pac, the 0510 btlb/scd and "
                     "character_params.bin (and SIFAC_TOOLS_DIR).")
class St011ByteRampTest(unittest.TestCase):
    """Real source: grass_ray stendgrass_ray_mt alpha (code 6, 118 keys) on the three 0510 lanes."""

    def test_every_lane_frame_through_the_streamed_clip(self):
        from collections import Counter

        root = Path(_INPUTS)
        owner = sifac_native_stage._owner

        def heaviest(mesh, joints):  # A1 is a separate adapter; the owner does not touch material curves
            try:
                return owner(mesh, joints)
            except ValueError:
                totals = Counter()
                for influences in mesh.skin:
                    for joint, weight in influences:
                        totals[joint] += weight
                return max(totals, key=totals.get)

        with patch.object(sifac_native_stage, "_owner", heaviest):
            stage = sifac_stage_source.load_native(root / "st011.pac")
        lead, tempos = sifac_stage_program.score_clock(root / "score_0510_00_daring_ch1.scd")
        tracks = sifac_stage_program.compile_cues(
            (root / "scene_stage_0510_00.btlb").read_bytes(), stage["sourceCues"], audio_lead=lead, tempos=tempos,
            source_id="sifac-stage", duration=97.5,
            take_names={take.name for take in stage["motionTakes"]} | {take["name"] for take in stage["materialTakes"]},
            motion_entries=sifac_stage_source.read_motion_entries(root / "st011.pac"))
        surface = sifac_stage_emission.compile_program(
            stage["sourceMaterialEmission"], stage["materialTakes"], tracks,
            palette=sifac_stage_emission.parse_image_color_palette((root / "character_params.bin").read_bytes()),
            controller_palette=[6, 6], scene_mode=0)
        lanes = [(event["start"], event["duration"]) for event in surface["events"] if event["take"] == "grass_ray"]
        self.assertEqual(lanes, [(7.5, 16.9), (59.05, 15.0), (74.05, 23.450000000000003)])
        curves = sifac_stage_material_motion.compile_native_material_curves(surface, duration=97.5,
                                                                           byte_quantized_ramps=True)
        alpha, = [curve for curve in curves if (curve["material"], curve["property"]) == ("stendgrass_ray_mt",
                                                                                           "_TintColor.a")]
        channel, = [channel for take in stage["materialTakes"] if take["name"] == "grass_ray"
                    for track in take["tracks"] if track["material"] == "stendgrass_ray_mt"
                    for channel in track["channels"] if channel["code"] == 6]
        self.assertEqual((len(channel["frames"]), {word & 255 for _, word in channel["frameExtras"]}), (118, {0}))
        decoded, = stream([alpha], 97.5)
        frames = 0
        for start, length in lanes:
            stop = min(97.5, start + length)
            for frame in range(1200):
                stamp = f32(start + frame / 60)
                if stamp >= f32(stop):
                    break
                self.assertEqual(f32(_evaluate(decoded, stamp)), f32(reference_byte(channel, Fraction(frame, 60)) / 255),
                                 (start, frame))
                frames += 1
        self.assertEqual(frames, 1014 + 900 + 1200)


    def test_lane_ends_and_cue_fades_through_the_streamed_clip(self):
        """A3-lanes on st011 x 0510: grass_ray / godray Mod.a and UV follow the DECISIONS 2.3 lanes and the B1 fade."""
        from collections import Counter

        root = Path(_INPUTS)
        owner = sifac_native_stage._owner

        def heaviest(mesh, joints):
            try:
                return owner(mesh, joints)
            except ValueError:
                totals = Counter()
                for influences in mesh.skin:
                    for joint, weight in influences:
                        totals[joint] += weight
                return max(totals, key=totals.get)

        with patch.object(sifac_native_stage, "_owner", heaviest):
            stage = sifac_stage_source.load_native(root / "st011.pac")
        lead, tempos = sifac_stage_program.score_clock(root / "score_0510_00_daring_ch1.scd")
        lengths = {**{take.name: take.end_frame / take.fps for take in stage["motionTakes"]},
                   **{take["name"]: take["endFrame"] / take["fps"] for take in stage["materialTakes"]}}
        tracks = sifac_stage_program.compile_cues(
            (root / "scene_stage_0510_00.btlb").read_bytes(), stage["sourceCues"], audio_lead=lead, tempos=tempos,
            source_id="sifac-stage", duration=97.5, take_names=set(lengths), loop0="clip_end",
            loop2="finish_cycle_hold", take_lengths=lengths,
            motion_entries=sifac_stage_source.read_motion_entries(root / "st011.pac"))
        surface = sifac_stage_emission.compile_program(
            stage["sourceMaterialEmission"], stage["materialTakes"], tracks,
            palette=sifac_stage_emission.parse_image_color_palette((root / "character_params.bin").read_bytes()),
            controller_palette=[6, 6], scene_mode=0)
        lanes = {(event["take"], round(event["start"], 6), round(event["start"] + event["duration"], 6))
                 for event in surface["events"]}
        self.assertEqual(lanes, {("grass_ray", 7.5, 27.5), ("grass_ray", 59.05, 74.05), ("grass_ray", 74.05, 97.5),
                                 ("godray", 7.5, 27.5), ("godray", 59.05, 79.05)})
        curves = sifac_stage_material_motion.compile_native_material_curves(
            surface, duration=97.5, byte_quantized_ramps=True, source_lane_ends=True)
        fades = sifac_stage_material_motion.source_lane_fades(surface, duration=97.5)
        self.assertEqual([(row["take"], row["material"], round(row["fadeStart"], 6), row["sourceKeys"], row["form"])
                          for row in fades],
                         [("grass_ray", "stendgrass_ray_mt", 24.4, 118, "clip byte x w"),
                          ("godray", "godray01_mt", 24.4, 1, "compounding, then held"),
                          ("godray", "godray01_mt", 74.1, 1, "compounding, then held")])
        by_key = {(curve["material"], curve["property"]): curve for curve in curves}

        def channel_of(take_name, material, code):
            channel, = [channel for take in stage["materialTakes"] if take["name"] == take_name
                        for track in take["tracks"] if track["material"] == material
                        for channel in track["channels"] if channel["code"] == code]
            return channel

        def check(material, take_name, lanes, fades, held=()):
            decoded, = stream([by_key[material, "_TintColor.a"]], 97.5)
            rest = stage["sourceMaterialEmission"][material]["vModifierRgba"][3]
            channel = channel_of(take_name, material, 6)
            keyed = len(channel["frames"]) >= 2
            starts = {start for start, _ in lanes}
            frames = 0
            for start, stop, first_fade in zip(*zip(*lanes), fades):
                current = None
                for frame in range(round((stop - start) * 60) + 1):
                    stamp = f32(start + frame / 60)
                    if stamp >= f32(stop):
                        break
                    byte = reference_byte(channel, min(Fraction(frame, 60), Fraction(20)))
                    step = frame - first_fade if first_fade is not None else -1
                    if keyed and 0 <= step <= 8:
                        byte = eboot_fade(byte, step)
                    elif not keyed and step >= 0:
                        if step <= 8:
                            current = eboot_fade(byte if current is None else current, step)
                        byte = current
                    self.assertEqual(f32(_evaluate(decoded, stamp)), f32(byte / 255), (material, start, frame))
                    frames += 1
                if stop < 97.5 and stop not in starts:  # stop(1) restores the material (no re-trigger)
                    self.assertEqual(_evaluate(decoded, f32(stop)), f32(rest), (material, stop))
            return frames

        grass = check("stendgrass_ray_mt", "grass_ray", [(7.5, 27.5), (59.05, 74.05), (74.05, 97.5)],
                      [1014, None, None])
        self.assertEqual(grass, 1200 + 900 + 1407)
        godray = check("godray01_mt", "godray", [(7.5, 27.5), (59.05, 79.05)], [1014, 903])
        self.assertEqual(godray, 1200 + 1200)
        decoded, = stream([by_key["godray01_mt", "_TintColor.a"]], 97.5)
        self.assertEqual([round(_evaluate(decoded, f32(7.5 + frame / 60)) * 255) for frame in range(1012, 1024)],
                         [255, 255, 255, 223, 167, 104, 52, 19, 4, 0, 0, 0])
        for stamp, value in ((27.49, 0.), (40., 1.), (74.0, 1.), (74.1, 1.), (74.25, 0.), (79.0, 0.), (80., 1.)):
            self.assertEqual(_evaluate(decoded, f32(stamp)), value, stamp)
        # UV plays to the take end, then the grass_ray lane 3 holds -1.0 from 94.05 to 97.5
        keys = by_key["stendgrass_ray_mt", "_MainTex.offset.x"]["keys"]
        self.assertEqual([(key[0], key[1], key[3]) for key in keys[-2:]], [(f32(94.05), -1., 0.), (97.5, -1., 0.)])


if __name__ == "__main__":
    unittest.main()
