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


def f32(value):
    return unpack("<f", pack("<f", value))[0]


MATERIALS = {"ray": {"vEmissionRgba": [0., 0., 0., 1.], "vModifierRgba": [1., 1., 1., 1.],
                     "gEmissionByShader": [], "uvOffset": [0., 0.]}}
# Source-like alpha ramp: linear keys every 2 frames, mostly non-integer, 0 -> 255 -> 0 over 0.4 s.
RAMP = {"code": 6, "frames": [0., 2., 4., 6., 8., 10., 12., 18., 24.],
        "values": [[0.], [.47024300694465637], [1.849061], [63.298343], [254.999], [255.], [255.], [8.086150], [0.]]}


def program(events, channel=RAMP, end_frame=24.):
    take = {"name": "ray", "fps": 60., "endFrame": end_frame, "tracks": [{"material": "ray", "channels": [channel]}]}
    lanes = [{"id": f"ray:{order}", "start": start, "duration": duration,
              "values": {"animationTake": "ray", "clipIn": clip_in, "repeat": repeat, "sourceCueOrder": [order, 0]},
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

    def run_prepare(self, compile_curves, **options):
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": [], "materials": []}, "textures": [],
                 "sourceCues": [], "motionTakes": [], "materialTakes": [], "sourceMaterialEmission": {}}
        surface = program([(1., .3, 0., False)])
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
            stub(sifac_stage_program, "score_clock", (3750, []))
            stub(sifac_stage_program, "compile_cues", [])
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", surface)
            stub(sifac_native_stage, "build_motion_curves", [])
            stack.enter_context(patch.object(sifac_stage_material_motion, "compile_native_material_curves",
                                             compile_curves))
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": []})
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
            stub(sifac_0540_stage, "describe_effects", {})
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
            take_names={take.name for take in stage["motionTakes"]} | {take["name"] for take in stage["materialTakes"]})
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


if __name__ == "__main__":
    unittest.main()
