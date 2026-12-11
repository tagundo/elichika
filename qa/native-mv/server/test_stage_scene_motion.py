import atexit
import hashlib
import platform
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import stage_scene_motion
from stage_scene_motion import SHAFT_ALPHA_PROPERTY, enable_member_lighting, encode_motion, refuse_stored_takes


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


def stored_group(targets, clips, segments):
    return {"targets": targets, "clips": clips, "segments": segments}


def segment(start, stop, clip, phase=0., rate=1., end_tau=0., repeat=True, restore=False, finished=False):
    return {"start": start, "stop": stop, "phase": phase, "rate": rate, "endTau": end_tau, "clip": clip,
            "repeat": repeat, "restoreAtEnd": restore, "finished": finished}


# Two groups: a rotation and a position target sharing one joint with a repeat lane, a rate-1.5 one-shot that runs
# past its take end (min L), a gap holding endTau, and a rate-0.5 one-shot that restores; a scale target with a
# 1/3 s cycle over the whole song. One take clip holds a constant rotation (mode 1).
STORED = {"schema": "elichika-stored-takes/1", "groups": [
    stored_group(
        [{"path": "Rig/Arm", "property": "localRotation", "emitted": "xyzw", "varying": "xzw", "rest": [0, 0, 0, 1]},
         {"path": "Rig/Arm", "property": "localPosition", "emitted": "y", "varying": "y", "rest": [0, 1.5, 0]}],
        [{"length": 2., "channels": [
            {"times": [0, 0.5, 2], "values": [[0, 0, 0, 1], [0.3, 0, 0.1, 0.95], [0, 0, 0, 1]]},
            {"times": [0, 1, 2], "values": [[0, 1.5, 0], [0, 2.5, 0], [0, 1.5, 0]]}]},
         {"length": 0.75, "channels": [
            {"value": [0, 0.2, 0, 0.98]},
            {"times": [0, 0.75], "values": [[0, 1, 0], [0, 3, 0]]}]}],
        [segment(0.5, 3.25, 0, phase=0.25, end_tau=1.),
         segment(3.25, 4., 1, rate=1.5, end_tau=0.75, repeat=False),
         segment(5., 7.5, 0, phase=0.1, rate=0.5, end_tau=1.35, repeat=False, restore=True)]),
    stored_group(
        [{"path": "Rig/Flag", "property": "localScale", "emitted": "xyz", "varying": "x", "rest": [1, 1, 1]}],
        [{"length": 1 / 3, "channels": [{"times": [0, 1 / 6, 1 / 3], "values": [[1, 1, 1], [1.25, 1, 1], [1, 1, 1]]}]}],
        [segment(0., 8., 0, restore=True, finished=True)]),
]}
STORED_MOTION = {"duration": 8, "curves": TRANSFORMS["curves"], "storedTakes": STORED}
_EVALUATOR = """
#include "mv_stage_motion.h"
#include <cstdio>
#include <fstream>
#include <iterator>
// evaluator PACKET: print the decoded counts; evaluator PACKET TIMES: per group (clip i32, tau f64) per time, then
// 4 f32 per target per time (mv_stage_takes::clock / evaluate).
int main(int argc, char **argv) {
    if (argc < 2 || argc > 3) return 2;
    std::ifstream source(argv[1], std::ios::binary);
    const std::vector<uint8_t> packet((std::istreambuf_iterator<char>(source)), {});
    std::vector<double> times;
    if (argc == 3) {
        std::ifstream input(argv[2], std::ios::binary);
        const std::vector<char> raw((std::istreambuf_iterator<char>(input)), {});
        times.resize(raw.size() / sizeof(double));
        std::memcpy(times.data(), raw.data(), times.size() * sizeof(double));
    }
    try {
        const auto motion = mv_stage_motion::decode(packet.data(), packet.size(), 101);
        if (argc == 2) {
            std::printf("%zu %d %zu", motion.curves.size(), int(motion.memberLighting), motion.storedTakes.size());
            for (const auto &group : motion.storedTakes) {
                std::printf(" %zu/%zu/%zu", group.targets.size(), group.clips.size(), group.segments.size());
            }
            return 0;
        }
        for (const auto &group : motion.storedTakes) {
            std::vector<int32_t> clips;
            std::vector<double> taus;
            std::vector<float> values;
            for (const double time : times) {
                const auto at = mv_stage_takes::clock(group, time);
                clips.push_back(at.clip);
                taus.push_back(at.tau);
                for (size_t target = 0; target < group.targets.size(); ++target) {
                    float out[4] = {0, 0, 0, 0};
                    mv_stage_takes::evaluate(group, target, at, out);
                    values.insert(values.end(), out, out + 4);
                }
            }
            std::fwrite(clips.data(), sizeof(int32_t), clips.size(), stdout);
            std::fwrite(taus.data(), sizeof(double), taus.size(), stdout);
            std::fwrite(values.data(), sizeof(float), values.size(), stdout);
        }
    } catch (const std::exception &error) {
        std::fputs(error.what(), stderr);
        return 1;
    }
}
"""
_built = {}


def native_stored_evaluator():
    """The host build of the editor decoder and stored take evaluator (mv_stage_motion.h, mv_stage_takes.h)."""
    if "path" not in _built:
        directory = TemporaryDirectory()
        atexit.register(directory.cleanup)
        include = Path(__file__).resolve().parents[1] / "managed/runtime-adapter"
        binary = Path(directory.name) / "stored-takes"
        subprocess.run(["c++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(include),
                        "-x", "c++", "-", "-o", str(binary)], input=_EVALUATOR.encode(), check=True)
        _built["path"] = binary, directory
    return _built["path"][0]


def native_stored_values(packet, document, times):
    """Run the native evaluator: per group (clips, taus, [values per target, (n, 3 or 4) float32])."""
    import numpy as np

    times = np.ascontiguousarray(times, dtype="<f8")
    with TemporaryDirectory() as directory:
        packet_path, times_path = Path(directory) / "motion.bin", Path(directory) / "times.bin"
        packet_path.write_bytes(packet)
        times_path.write_bytes(times.tobytes())
        raw = subprocess.run([native_stored_evaluator(), packet_path, times_path], capture_output=True,
                             check=True).stdout
    result, offset, n = [], 0, len(times)
    for group in document["groups"]:
        clips = np.frombuffer(raw, "<i4", n, offset)
        offset += 4 * n
        taus = np.frombuffer(raw, "<f8", n, offset)
        offset += 8 * n
        count = len(group["targets"])
        values = np.frombuffer(raw, "<f4", 4 * n * count, offset).reshape(n, count, 4)
        offset += 16 * n * count
        widths = [4 if target["property"] == "localRotation" else 3 for target in group["targets"]]
        result.append((clips, taus, [values[:, index, :width] for index, width in enumerate(widths)]))
    assert offset == len(raw)
    return result


def assert_native_matches_python(test, packet, document, times):
    """The native lane clock is bitwise the Python one (lane_clocks) and its float32 values are bitwise
    stored_values; returns the number of compared values."""
    import numpy as np
    from stage_stored_takes import lane_clocks, stored_values

    compared = 0
    for group, (clips, taus, values) in zip(document["groups"], native_stored_values(packet, document, times)):
        expected_clips, expected_taus = lane_clocks(group, times)
        np.testing.assert_array_equal(clips, expected_clips)
        test.assertEqual(taus.tobytes(), np.asarray(expected_taus, dtype="<f8").tobytes())
        for native, python in zip(values, stored_values(group, expected_clips, expected_taus)):
            test.assertEqual(native.astype("<f4").tobytes(), np.asarray(python, dtype="<f4").tobytes())
            compared += native.size
    return compared


class StoredTakesPacketTest(unittest.TestCase):
    """MVSTG06: the stored take section, its editor decoder and evaluator, and the v5 boundary."""

    def test_v6_layout_counts_and_legacy_bytes(self):
        packet = encode(STORED_MOTION)
        self.assertEqual(packet[:8], b"MVSTG06\0")
        flags_index = struct.calcsize("<8sIfIHHI")
        self.assertEqual(packet[flags_index], 8)
        self.assertEqual(encode(STORED_MOTION | {"memberLighting": True, "requiresCameraDepth": True})[flags_index],
                         8 | 4 | 1)
        self.assertEqual(encode(STORED_MOTION | LASERS)[flags_index], 8 | 2)
        self.assertEqual(hashlib.sha256(encode(TRANSFORMS)).hexdigest(),
                         "95d379a40c20834f94c090d2bf0a206a937e8eb3714f82f52ef8458e64dba330")
        self.assertEqual(encode({"duration": 8, "curves": [], "storedTakes": STORED})[:8], b"MVSTG06\0")
        records = 3 + 3 + 1 + 2 + 3
        with patch.object(stage_scene_motion, "MAX_KEYS", 1 + records):
            encode(STORED_MOTION)
        with patch.object(stage_scene_motion, "MAX_KEYS", records), self.assertRaisesRegex(ValueError, "K3"):
            encode(STORED_MOTION)

    def test_encoder_refuses_invalid_stored_sections(self):
        def changed(edit):
            import copy

            document = copy.deepcopy(STORED_MOTION)
            edit(document)
            return document

        groups = lambda document: document["storedTakes"]["groups"]
        bound, numeric, segment = "doubly bound", "invalid numeric field", "Invalid stored stage take segment"
        cases = {
            "doubly bound with a legacy curve": (lambda d: d["curves"].append(
                {"path": "Rig/Arm", "property": "localPosition.x", "keys": [[0, 0, 0, 0]]}), bound),
            "doubly bound across groups": (lambda d: groups(d)[1]["targets"][0].update(
                path="Rig/Arm", property="localPosition"), bound),
            "varying outside emitted": (lambda d: groups(d)[0]["targets"][1].update(varying="xy"), bound),
            "schema": (lambda d: d["storedTakes"].update(schema="elichika-stored-takes/0"), "Invalid stored stage takes"),
            "key past L": (lambda d: groups(d)[0]["clips"][1]["channels"][1]["times"].__setitem__(1, 0.76), numeric),
            "unordered key": (lambda d: groups(d)[0]["clips"][0]["channels"][1]["times"].__setitem__(1, 0),
                              "distinct ordered float times"),
            "endTau past L": (lambda d: groups(d)[0]["segments"][1].update(endTau=0.8), numeric),
            "overlap": (lambda d: groups(d)[0]["segments"][1].update(start=3.), "must not overlap"),
            "stop past the song": (lambda d: groups(d)[1]["segments"][0].update(stop=8.1), numeric),
            "rate": (lambda d: groups(d)[0]["segments"][0].update(rate=0), numeric),
            "clip index": (lambda d: groups(d)[1]["segments"][0].update(clip=1), segment),
            "flag type": (lambda d: groups(d)[1]["segments"][0].update(repeat=1), segment),
            "held width": (lambda d: groups(d)[0]["clips"][1]["channels"][0].update(value=[0, 0, 1]), "held value"),
        }
        for name, (edit, message) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                encode(changed(edit))

    def test_producers_refuse_stored_takes_until_v6_ships(self):
        packet = encode(STORED_MOTION)
        for document in (STORED_MOTION, {"storedTakes": None}):
            with self.assertRaisesRegex(ValueError, "MVSTG06 editor packet"):
                refuse_stored_takes(document)
        with self.assertRaisesRegex(ValueError, "MVSTG06 editor packet"):
            refuse_stored_takes(packet=packet)
        refuse_stored_takes(TRANSFORMS, encode(TRANSFORMS))
        with self.assertRaisesRegex(ValueError, "v1–v4"):
            enable_member_lighting(packet)
        from sifac_song_lighting import _shared_stage_motion

        with TemporaryDirectory() as directory:
            fixture = Path(directory).resolve()
            (fixture / "native-stage-motion").mkdir()
            (fixture / "native-stage-motion/101.bin").write_bytes(packet)
            with self.assertRaisesRegex(ValueError, "MVSTG06 editor packet"):
                _shared_stage_motion(fixture, 101, "Stage", "Rig", None)

    def test_revised_editor_pack_refuses_a_stored_document_before_writing(self):
        from revise_sifac_0540_pack import _write_package

        with TemporaryDirectory() as directory:
            output = Path(directory) / "out.sifasmv"
            with self.assertRaisesRegex(ValueError, "MVSTG06 editor packet"):
                _write_package(Path(directory) / "missing.sifasmv", output, {}, None, None, None,
                               stages={"editor": b"UnityFS\0stage"}, editor_stage_motion=STORED_MOTION)
            self.assertFalse(output.exists())

    @unittest.skipUnless(shutil.which("clang++") and platform.machine() in {"x86_64", "AMD64"},
                         "Requires clang++ on x86-64 (FMA code generation)")
    def test_the_no_fusion_pragma_stays_inside_the_evaluator(self):
        """clang's default -ffp-contract=on fuses a*b+c inside one expression into FMA (fmadd on the arm64 device
        build, NDK clang -O2). The evaluator turns that off for its own bodies only: a function of the including
        translation unit after the header still fuses, as it did before the header existed (a file-scope pragma
        changed every later function of mv_bootstrap.cpp), while the evaluator keeps separate multiplies and adds."""
        include = Path(__file__).resolve().parents[1] / "managed/runtime-adapter"
        source = ('#include "mv_stage_takes.h"\n'
                  "float after(float a, float b, float c) { return a * b + c; }\n"
                  "float split(float a, float b, float c) { const float d = a * b; return c + d; }\n"
                  "void run(const mv_stage_takes::Group &group, const mv_stage_takes::Clock &at, float *out) {\n"
                  "    mv_stage_takes::evaluate(group, 0, at, out);\n}\n"
                  "mv_stage_takes::Clock tick(const mv_stage_takes::Group &group, double time) {\n"
                  "    return mv_stage_takes::clock(group, time);\n}\n")
        functions = {"after": "_Z5afterfff", "split": "_Z5splitfff",
                     "evaluate": "_ZN14mv_stage_takes8evaluateERKNS_5GroupEmRKNS_5ClockEPf",
                     "clock": "_ZN14mv_stage_takes5clockERKNS_5GroupEd"}
        assembly = subprocess.run(["clang++", "-std=c++17", "-O2", "-mfma", "-fno-inline-functions", "-I", str(include),
                                   "-S", "-o", "-", "-x", "c++", "-"], input=source.encode(), capture_output=True,
                                  check=True).stdout
        for name, symbol in functions.items():
            start = assembly.index(f"\n{symbol}:".encode())
            body = assembly[start:assembly.index(b".cfi_endproc", start)]
            self.assertEqual(bool(re.search(rb"vf(n?)m(add|sub)", body)), name == "after", name)
            if name == "evaluate":
                self.assertIn(b"vmulss", body)

    @unittest.skipUnless(shutil.which("c++") and shutil.which("git"), "Requires a host C++ compiler and git")
    def test_the_v5_editor_decoder_refuses_v6(self):
        """An editor build before MVSTG06 (base 2eb5d8df) throws on the v6 header, before allocating anything."""
        repo = Path(__file__).resolve().parents[3]
        old = subprocess.run(["git", "-C", str(repo), "show",
                              "2eb5d8df:qa/native-mv/managed/runtime-adapter/mv_stage_motion.h"], capture_output=True)
        if old.returncode:
            self.skipTest("The MVSTG05 decoder revision is not in this checkout")
        source = """
        #include "mv_stage_motion.h"
        #include <iostream>
        #include <iterator>
        int main() {
            const std::vector<uint8_t> packet(std::istreambuf_iterator<char>(std::cin), {});
            try {
                mv_stage_motion::decode(packet.data(), packet.size(), 101);
            } catch (const std::exception &error) {
                std::cout << error.what();
                return 1;
            }
        }
        """
        with TemporaryDirectory() as directory:
            (Path(directory) / "mv_stage_motion.h").write_bytes(old.stdout)
            decoder = Path(directory) / "v5"
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", directory,
                            "-x", "c++", "-", "-o", str(decoder)], input=source.encode(), check=True)
            self.assertEqual(subprocess.run([decoder], input=encode(TRANSFORMS), capture_output=True).returncode, 0)
            for document in (STORED_MOTION, STORED_MOTION | {"memberLighting": True}):
                result = subprocess.run([decoder], input=encode(document), capture_output=True)
                self.assertEqual((result.returncode, result.stdout),
                                 (1, b"Original stage motion belongs to another asset"))

    @unittest.skipUnless(shutil.which("c++"), "Requires a host C++ compiler")
    def test_native_decoder_and_evaluator_match_the_python_model(self):
        import numpy as np

        evaluator = native_stored_evaluator()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "motion.bin"

            def summary(document):
                path.write_bytes(encode(document) if isinstance(document, dict) else document)
                result = subprocess.run([evaluator, path], capture_output=True)
                return result.stdout if result.returncode == 0 else result.returncode

            self.assertEqual(summary(STORED_MOTION), b"1 0 2 2/2/3 1/1/1")
            self.assertEqual(summary(STORED_MOTION | {"memberLighting": True}), b"1 1 2 2/2/3 1/1/1")
            self.assertEqual(summary({"duration": 8, "curves": [], "storedTakes": STORED}), b"0 0 2 2/2/3 1/1/1")
            self.assertEqual(summary(TRANSFORMS | {"memberLighting": True}), b"1 1 0")
            packet = encode(STORED_MOTION)
            flags_index = struct.calcsize("<8sIfIHHI")
            last = len(packet) - struct.calcsize("<dddddBB")

            def patched(offset, data):
                return packet[:offset] + data + packet[offset + len(data):]

            rejected = {
                "no stored flag": patched(flags_index, b"\0"),
                "unknown flag": patched(flags_index, bytes([8 | 16])),
                "v5 with the stored flag": patched(0, b"MVSTG05\0")[:flags_index] + bytes([8 | 4])
                + packet[flags_index + 1:],
                "trailing byte": packet + b"\0",
                "truncated": packet[:-1],
                "clip index": patched(len(packet) - 2, b"\1"),
                "flags": patched(len(packet) - 1, b"\x08"),
                "stop past the song": patched(last + 8, struct.pack("<d", 8.001)),
                "rate 0": patched(last + 24, struct.pack("<d", 0)),
                "rate 5": patched(last + 24, struct.pack("<d", 5)),
                "endTau past L": patched(last + 32, struct.pack("<d", 1 / 3 + 0.001)),
            }
            for name, bad in rejected.items():
                with self.subTest(name):
                    self.assertEqual(summary(bad), 1)
            # D8 in the decoder: rename one path in place so that the encoder's own refusal is bypassed.
            other = {"path": "Rig/Flah", "property": "localScale.y", "keys": [[0, 1, 0, 0]]}
            legacy = encode(STORED_MOTION | {"curves": [other]})
            self.assertEqual(summary(legacy), b"1 0 2 2/2/3 1/1/1")
            self.assertEqual(summary(legacy.replace(b"Rig/Flah", b"Rig/Flag", 1)), 1)
            rotation = encode(STORED_MOTION | {"curves": [other | {"path": "Rig/Flag", "property": "localRotation.x"}]})
            self.assertEqual(summary(rotation), b"1 0 2 2/2/3 1/1/1")  # another property of the joint stays free
            import copy

            crossed = copy.deepcopy(STORED_MOTION)
            crossed["storedTakes"]["groups"][1]["targets"][0].update(path="Rig/Ar1", property="localPosition")
            crossed = encode(crossed)
            self.assertEqual(summary(crossed), b"1 0 2 2/2/3 1/1/1")
            self.assertEqual(summary(crossed.replace(b"Rig/Ar1", b"Rig/Arm")), 1)
            # K3: legacy keys + stored records (12) <= 100000 in the decoder too.
            with patch.object(stage_scene_motion, "MAX_KEYS", 200_000):
                many = [[index / 10000, 0, 0, 0] for index in range(100_000 - 12)]
                fits = encode(STORED_MOTION | {"duration": 10, "curves": [{"path": "Lamp", "property": "localPosition.x",
                                                                           "keys": many}]})
                over = encode(STORED_MOTION | {"duration": 10, "curves": [{"path": "Lamp", "property": "localPosition.x",
                                                                           "keys": many + [[9.9995, 0, 0, 0]]}]})
            self.assertEqual(summary(fits), b"1 0 2 2/2/3 1/1/1")
            self.assertEqual(summary(over), 1)

        times = np.concatenate([np.arange(0, 8.05, 1 / 240), [0.5, 3.25, 4., 5., 7.5, 8., -1., 3.2499999999999996,
                                                               np.nextafter(0.5, 0), np.nextafter(7.5, 0)]])
        self.assertEqual(assert_native_matches_python(self, encode(STORED_MOTION), STORED, times),
                         len(times) * (4 + 3 + 3))


if __name__ == "__main__":
    unittest.main()
