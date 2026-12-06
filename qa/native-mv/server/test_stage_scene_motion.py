import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest

from stage_scene_motion import SHAFT_ALPHA_PROPERTY, enable_member_lighting, encode_motion


TRANSFORMS = {"duration": 3, "curves": [{"path": "Lamp", "property": "localPosition.x", "keys": [[0, 0, 0, 0]]}]}
MATERIALS = {"materialCurves": [{"material": "Lamp", "property": "_TintColor.r", "keys": [[0, 1, 0, 0]]}]}
LASERS = {"laserMotion": {
    "fps": 60,
    "presets": {"1": {"rayCount": 2, "visibleInterval": 5, "tilt": 15, "length": 10, "midpoint": 0.5,
                      "nearWidth": 1, "farWidth": 2, "rotation": 5, "spread": 20}},
    "emitters": [{"path": "Lamp/BeamMesh", "preset": 1, "spans": [{"start": 0, "end": 3, "phase": 0}]}],
}}
SHAFTS = {"materialCurves": [{"material": "Shaft", "property": SHAFT_ALPHA_PROPERTY,
                             "keys": [[0, 0, 0, 0, True], [2, 1, 0, 0, True]]}]}


def encode(document):
    return encode_motion(document, 101, "Stage", "Rig")


class StageMotionTest(unittest.TestCase):
    def test_omitted_or_disabled_depth_preserves_legacy_bytes(self):
        for extra, digest in (
            ({}, "95d379a40c20834f94c090d2bf0a206a937e8eb3714f82f52ef8458e64dba330"),
            (MATERIALS, "e01584d715a41a0dd7c697990917a52ef6ccecbf5da4952fc0a71cd57532b4f1"),
            (MATERIALS | LASERS, "1dbe517f3f6f271d2bf01770edfdbd3d3ef7d71cdf26f072eb3c840900363829"),
        ):
            with self.subTest(extra=extra.keys()):
                packet = encode(TRANSFORMS | extra)
                self.assertEqual(encode(TRANSFORMS | extra | {"requiresCameraDepth": False}), packet)
                self.assertEqual(encode(TRANSFORMS | extra | {"memberLighting": False}), packet)
                self.assertEqual(hashlib.sha256(packet).hexdigest(), digest)
        for invalid in (1, None, "true"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                encode(TRANSFORMS | {"requiresCameraDepth": invalid})
        with self.assertRaises(ValueError):
            encode(TRANSFORMS | SHAFTS)

    def test_upgrades_framed_v3_and_v4_without_reencoding_any_motion(self):
        flags_index = struct.calcsize("<8sIfIHHI")
        for extra in (SHAFTS, MATERIALS | LASERS):
            document = TRANSFORMS | extra | {"requiresCameraDepth": True}
            legacy = encode(document)
            self.assertEqual(encode(document | {"memberLighting": False}), legacy)
            upgraded = enable_member_lighting(legacy)
            self.assertEqual(upgraded, encode(document | {"memberLighting": True}))
            self.assertEqual(upgraded[:8], b"MVSTG05\0")
            self.assertEqual(upgraded[flags_index], legacy[flags_index] | 4)
            self.assertEqual(upgraded[8:flags_index], legacy[8:flags_index])
            self.assertEqual(upgraded[flags_index + 1:], legacy[flags_index + 1:])
            invalid_flags = legacy[:flags_index] + b"\x05" + legacy[flags_index + 1:]
            for bad in (legacy[:flags_index], legacy[:-1], legacy + b"x", invalid_flags, upgraded):
                with self.assertRaises(ValueError):
                    enable_member_lighting(bad)
        legacy = encode(TRANSFORMS | MATERIALS | LASERS)
        upgraded = enable_member_lighting(legacy)
        self.assertEqual(upgraded, encode(TRANSFORMS | MATERIALS | LASERS | {"memberLighting": True}))
        self.assertEqual(upgraded[flags_index], 6)
        self.assertEqual(upgraded[flags_index + 1:], legacy[flags_index:])
        for bad in (legacy[:-1], legacy + b"x", b"MVSTG00\0" + legacy[8:]):
            with self.assertRaises(ValueError):
                enable_member_lighting(bad)
        for invalid in (1, None, "true"):
            with self.assertRaises(ValueError):
                encode(TRANSFORMS | {"memberLighting": invalid})

    def test_upgrades_v1_and_v2_and_checks_registered_identity(self):
        for extra in ({}, MATERIALS):
            document = TRANSFORMS | extra
            legacy = encode(document)
            self.assertEqual(enable_member_lighting(legacy, asset_id=101, scene="Stage", model_key="Rig"),
                             encode(document | {"memberLighting": True}))
            for wrong in ({"asset_id": 102}, {"scene": "Other"}, {"model_key": "Other"}):
                with self.assertRaisesRegex(ValueError, "does not match the registered"):
                    enable_member_lighting(legacy, **wrong)
            for broken in (legacy[:24], legacy[:-1], legacy + b"x"):
                with self.assertRaises(ValueError):
                    enable_member_lighting(broken)
        legacy_v2 = encode(TRANSFORMS | MATERIALS)
        with self.assertRaises(ValueError):
            enable_member_lighting(legacy_v2[:24] + b"\0" * 4 + legacy_v2[28:])

    @unittest.skipUnless(shutil.which("c++"), "Requires a host C++ compiler")
    def test_native_decoder_accepts_legacy_and_opt_in_packets(self):
        include = Path(__file__).resolve().parents[1] / "managed/runtime-adapter"
        source = """
        #include "mv_stage_motion.h"
        #include <iostream>
        #include <iterator>
        int main() {
            const std::vector<uint8_t> packet(std::istreambuf_iterator<char>(std::cin), {});
            try {
                const auto motion = mv_stage_motion::decode(packet.data(), packet.size(), 101);
                std::cout << motion.requiresCameraDepth << ' ' << motion.curves.size() << ' '
                    << motion.materialCurves.size() << ' ' << motion.beams.size() << ' ' << motion.memberLighting;
            } catch (const std::exception &) {
                return 1;
            }
        }
        """
        with TemporaryDirectory() as directory:
            decoder = Path(directory) / "stage-motion"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(include),
                            "-x", "c++", "-", "-o", str(decoder)], input=source.encode(), check=True)
            for extra, counts in (({}, b"1 0 0"), (MATERIALS, b"1 1 0"), (MATERIALS | LASERS, b"1 1 1")):
                for depth, lighting in ((False, False), (True, False), (False, True), (True, True)):
                    packet = encode(TRANSFORMS | extra | {"requiresCameraDepth": depth, "memberLighting": lighting})
                    with self.subTest(extra=extra.keys(), depth=depth, lighting=lighting):
                        result = subprocess.run([decoder], input=packet, capture_output=True, check=True)
                        self.assertEqual(result.stdout, f"{int(depth)} ".encode() + counts + f" {int(lighting)}".encode())
            packet = bytearray(encode(TRANSFORMS | {"requiresCameraDepth": True}))
            flags_index = struct.calcsize("<8sIfIHHI")
            self.assertEqual(packet[:8], b"MVSTG04\0")
            self.assertEqual(packet[flags_index], 1)
            for invalid in (0, 2, 5):
                packet[flags_index] = invalid
                result = subprocess.run([decoder], input=packet, capture_output=True)
                self.assertEqual(result.returncode, 1)
            packet = encode(TRANSFORMS | SHAFTS | {"requiresCameraDepth": True})
            result = subprocess.run([decoder], input=packet, capture_output=True, check=True)
            self.assertEqual(result.stdout, b"1 1 1 0 0")
            legacy_packet = b"MVSTG02\0" + packet[8:flags_index] + packet[flags_index + 1:]
            result = subprocess.run([decoder], input=legacy_packet, capture_output=True)
            self.assertEqual(result.returncode, 1)

            lighting_only = encode({"duration": 3, "curves": [], "memberLighting": True})
            self.assertEqual(subprocess.run([decoder], input=lighting_only, capture_output=True, check=True).stdout,
                             b"0 0 0 0 1")
            for invalid in (0, 1, 2, 3, 8, 12):
                rejected = lighting_only[:flags_index] + bytes([invalid]) + lighting_only[flags_index + 1:]
                self.assertEqual(subprocess.run([decoder], input=rejected, capture_output=True).returncode, 1)
            wrong_asset = lighting_only[:8] + struct.pack("<I", 102) + lighting_only[12:]
            self.assertEqual(subprocess.run([decoder], input=wrong_asset, capture_output=True).returncode, 1)


if __name__ == "__main__":
    unittest.main()
