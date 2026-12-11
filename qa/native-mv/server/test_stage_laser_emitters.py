"""Every source laser emitter gets its own draw, Unity path and name, and each route's emitter cap.

Real data (optional): SIFAC_TEST_STAGE_PAC_DIR (the 30 PS4 stage PACs), SIFAC_TEST_LIVE_ZIP (PS4 live.zip) and
SIFAC_TOOLS_DIR.
"""
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import stage_laser_emitters
from stage_laser_emitters import EDITOR_MAX_EMITTERS, MAX_EMITTERS, SHIPPED_EDITOR_MAX_EMITTERS, place
from stage_laser_scene import add_laser_meshes
import stage_scene_hierarchy
import stage_scene_motion
from stage_scene_motion import _encode_laser, encode_motion
import stage_timeline_laser
from stage_timeline_transforms import stream_motion
from webtools.core import sifac_native_laser

PRESET = {"rayCount": 2, "visibleInterval": 5, "tilt": 15, "length": 10, "midpoint": 0.5, "nearWidth": 1,
          "farWidth": 2, "rotation": 5, "spread": 20}
# A synthetic stage: Stage/Rack/{a,b,c,d} joints.
NODES = [{"name": "Stage", "parent": None}, {"name": "Rack", "parent": 0}, *({"name": name, "parent": 1}
                                                                             for name in "abcd")]
PATHS = ["Stage", "Stage/Rack", *(f"Stage/Rack/{name}" for name in "abcd")]
RAY = {"positions": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "uv0": [[0, 0], [1, 0], [0, 1]],
       "colors": [[255, 255, 255, 255]] * 3, "indices": [0, 1, 2]}


def emitter(name, joint, preset=1, start=0.):
    return {"name": name, "path": f"Stage/Rack/{joint}", "preset": preset,
            "spans": [{"start": start, "end": start + 1, "phase": 0}]}


def schedule(*rows):
    return {"fps": 60, "presets": {1: PRESET}, "emitters": list(rows)}


def wide(count):
    """``count`` emitters with distinct paths (two per joint path, as carriers give them)."""
    rows = []
    for index in range(count):
        row = emitter(f"lane{index % 2}#{index // 2 + 1}", "abcd"[index // 2 % 4])
        row["path"] = f"{row['path']}/BeamEmitter{index % 2 + 1:02d}{index // 8:02d}/BeamMesh"
        rows.append(row)
    return {"fps": 60, "presets": {"1": PRESET}, "emitters": rows}


class PlaceTest(unittest.TestCase):
    def test_a_joint_with_one_emitter_keeps_its_beam_path(self):
        rows = [emitter("A1", "a"), emitter("A2", "b")]
        self.assertEqual(place(PATHS, rows), [(2, None, "Stage/Rack/a/BeamMesh", "A1"),
                                              (3, None, "Stage/Rack/b/BeamMesh", "A2")])

    def test_two_lanes_on_the_same_joints_get_one_carrier_per_emitter(self):
        """st019 rows 2/3 and st017 rows 34/35: every lane binds the same prefix joints."""
        rows = [emitter("floor2#1", "a"), emitter("floor2#2", "b"), emitter("floor1#1", "a"),
                emitter("floor1#2", "b"), emitter("single", "c")]
        self.assertEqual(place(PATHS, rows), [
            (2, "BeamEmitter01", "Stage/Rack/a/BeamEmitter01/BeamMesh", "floor2#1"),
            (3, "BeamEmitter01", "Stage/Rack/b/BeamEmitter01/BeamMesh", "floor2#2"),
            (2, "BeamEmitter02", "Stage/Rack/a/BeamEmitter02/BeamMesh", "floor1#1"),
            (3, "BeamEmitter02", "Stage/Rack/b/BeamEmitter02/BeamMesh", "floor1#2"),
            (4, None, "Stage/Rack/c/BeamMesh", "single")])

    def test_a_repeated_lane_label_gets_the_joint_name(self):
        """st002 records 53 and 54 are both 'laserbeamB1' on different joints; the first row keeps the name."""
        rows = [emitter("laserbeamB1", "b"), emitter("laserbeamB1", "c"), emitter("laserbeamA1", "a")]
        self.assertEqual([row[3] for row in place(PATHS, rows)], ["laserbeamB1", "laserbeamB1@c", "laserbeamA1"])
        rows = [emitter("B1", "c"), emitter("B1@c", "b"), emitter("B1", "c"), emitter("B1", "c")]
        self.assertEqual([row[3] for row in place(PATHS, rows)], ["B1", "B1@c", "B1@c~2", "B1@c~3"])

    def test_unresolvable_or_ambiguous_joints_are_refused(self):
        with self.assertRaisesRegex(ValueError, "is not a stage joint"):
            place(PATHS, [emitter("x", "e")])
        with self.assertRaisesRegex(ValueError, "share the laser attachment path"):
            place([*PATHS, "Stage/Rack/a"], [emitter("x", "a")])
        place([*PATHS, "Stage/Rack/d"], [emitter("x", "a")])  # a repeated path that binds no laser is not refused
        with self.assertRaisesRegex(ValueError, "already has a BeamMesh child"):
            place([*PATHS, "Stage/Rack/a/BeamMesh"], [emitter("x", "a")])
        with self.assertRaisesRegex(ValueError, "BeamEmitter02 or BeamMesh"):
            place([*PATHS, "Stage/Rack/a/BeamEmitter02"], [emitter("x", "a"), emitter("y", "a")])
        with self.assertRaisesRegex(ValueError, "at most 65535"):
            place(PATHS, [emitter("x", "a")] * (MAX_EMITTERS + 1))


class AddLaserMeshesTest(unittest.TestCase):
    def attach(self, rows):
        stage = {"hierarchy": {"nodes": [dict(node) for node in NODES], "materials": [{"name": "Rack"}]},
                 "textures": [b"png"]}
        texture = {"width": 1, "height": 1, "rgba": b"\xff" * 4}
        with patch.object(sifac_native_laser, "sample_preset", return_value=[RAY]):
            return add_laser_meshes(stage, schedule(*rows), texture)

    def test_unshared_joints_are_attached_as_before(self):
        rows = [emitter("A1", "a"), emitter("A2", "b")]
        stage, lasers = self.attach(rows)
        added = stage["hierarchy"]["nodes"][len(NODES):]
        self.assertEqual([(node["name"], node["parent"], node["readable"]) for node in added],
                         [("BeamMesh", 2, True), ("BeamMesh", 3, True)])
        # The emitter rows are the previous rows with the joint path extended, keys in the same order.
        self.assertEqual([json.dumps(row) for row in lasers["emitters"]],
                         [json.dumps({**row, "path": row["path"] + "/BeamMesh"}) for row in rows])

    def test_shared_joints_get_identity_carriers_the_writer_accepts(self):
        rows = [emitter("floor2#1", "a"), emitter("floor2#2", "b"), emitter("floor1#1", "a", start=2),
                emitter("floor1#2", "b", start=2), emitter("B1", "c"), emitter("B1", "d")]
        stage, lasers = self.attach(rows)
        nodes = stage["hierarchy"]["nodes"]
        added = [(node["name"], node["parent"], "submeshes" in node) for node in nodes[len(NODES):]]
        self.assertEqual(added, [("BeamEmitter01", 2, False), ("BeamMesh", 6, True),
                                 ("BeamEmitter01", 3, False), ("BeamMesh", 8, True),
                                 ("BeamEmitter02", 2, False), ("BeamMesh", 10, True),
                                 ("BeamEmitter02", 3, False), ("BeamMesh", 12, True),
                                 ("BeamMesh", 4, True), ("BeamMesh", 5, True)])
        carriers = [node for node in nodes[len(NODES):] if node["name"].startswith("BeamEmitter")]
        self.assertTrue(all(node.keys() == {"name", "parent"} for node in carriers))  # identity transform
        self.assertEqual([(row["name"], row["path"]) for row in lasers["emitters"]], [
            ("floor2#1", "Stage/Rack/a/BeamEmitter01/BeamMesh"), ("floor2#2", "Stage/Rack/b/BeamEmitter01/BeamMesh"),
            ("floor1#1", "Stage/Rack/a/BeamEmitter02/BeamMesh"), ("floor1#2", "Stage/Rack/b/BeamEmitter02/BeamMesh"),
            ("B1", "Stage/Rack/c/BeamMesh"), ("B1@d", "Stage/Rack/d/BeamMesh")])
        _, paths = stage_scene_hierarchy._joints(stage["hierarchy"], len(stage["hierarchy"]["materials"]))
        self.assertEqual(paths[len(NODES):len(NODES) + 2], ["Stage/Rack/a/BeamEmitter01",
                                                            "Stage/Rack/a/BeamEmitter01/BeamMesh"])
        # Both routes accept the shared-joint schedule: the paths are unique and end in BeamMesh.
        _encode_laser(bytearray(), lasers, 9)
        with self.assertRaisesRegex(ValueError, "Choose unique source emitters"):
            stage_timeline_laser.prepare_rig(None, {}, None, {"duration": 9, "laserMotion": lasers}, emitter_names=())


class EmitterCapTest(unittest.TestCase):
    def test_the_cap_does_not_change_the_bytes_and_editor_packets_keep_the_shipped_cap(self):
        self.assertEqual((SHIPPED_EDITOR_MAX_EMITTERS, EDITOR_MAX_EMITTERS, MAX_EMITTERS), (8, 8, 0xFFFF))
        eight = wide(8)
        default, raised = bytearray(), bytearray()
        _encode_laser(default, eight, 3)
        _encode_laser(raised, eight, 3, max_emitters=MAX_EMITTERS)
        self.assertEqual(default, raised)
        fourteen = wide(14)
        with self.assertRaisesRegex(ValueError, "schedules 14 source laser emitters; this route holds at most 8"):
            _encode_laser(bytearray(), fourteen, 3)
        document = {"duration": 3, "curves": [], "laserMotion": fourteen}
        with self.assertRaisesRegex(ValueError, "holds at most 8"):
            encode_motion(document, 101, "Stage", "Rig")
        output = bytearray()
        _encode_laser(output, fourteen, 3, max_emitters=MAX_EMITTERS)
        self.assertEqual(struct.unpack_from("<H", output)[0], 14)
        with self.assertRaisesRegex(ValueError, "Invalid stage laser emitters"):
            _encode_laser(bytearray(), {**fourteen, "emitters": []}, 3, max_emitters=MAX_EMITTERS)

    def test_the_standalone_rig_takes_more_than_eight_emitters(self):
        # prepare_rig validates the schedule with MAX_EMITTERS, then reaches the emitter selection.
        with self.assertRaisesRegex(ValueError, "Choose unique source emitters"):
            stage_timeline_laser.prepare_rig(None, {}, None, {"duration": 3, "laserMotion": wide(14)}, emitter_names=())
        # One generated curve group per emitter: 1 document group + 14 laser groups + 1 stored-take rest group.
        rest = {"m_LocalPosition": dict.fromkeys("xyz", 0.), "m_LocalRotation": dict(zip("xyzw", (0., 0., 0., 1.))),
                "m_LocalScale": dict.fromkeys("xyz", 1.)}
        transforms = {f"Rig/J{index}": rest for index in range(16)}
        groups = [[{"path": f"Rig/J{index}", "property": "localPosition.x", "keys": [[0, 0, 0, 0, True],
                                                                                    [1, index, 0, 0, True]]}]
                  for index in range(1, 16)]
        duration, bindings, _, _ = stream_motion({"duration": 3, "curves": [{
            "path": "Rig/J0", "property": "localPosition.x", "keys": [[0, 0, 0, 0, True]]}]}, transforms,
            generated_curves=groups)
        self.assertEqual((duration, len(bindings)), (3, 16))

    def test_member_lighting_upgrade_keeps_the_editor_cap(self):
        packet = encode_motion({"duration": 3, "curves": [], "laserMotion": wide(8)}, 101, "Stage", "Rig")
        self.assertEqual(stage_scene_motion.enable_member_lighting(packet)[:8], b"MVSTG05\0")


@unittest.skipUnless(shutil.which("c++") and shutil.which("git"), "Requires a host C++ compiler and git")
class EditorDecoderTest(unittest.TestCase):
    """The raised decoder takes more than 8 emitters; the shipped one (d6b5f035) refuses them. Both take the
    shared-joint carrier paths, which need no client change."""

    SOURCE = """
    #include "mv_stage_motion.h"
    #include <iostream>
    #include <iterator>
    int main() {
        const std::vector<uint8_t> packet(std::istreambuf_iterator<char>(std::cin), {});
        try {
            const auto motion = mv_stage_motion::decode(packet.data(), packet.size(), 101);
            for (const auto &beam : motion.beams) std::cout << beam.path << '\\n';
        } catch (const std::exception &error) {
            std::cout << error.what();
            return 1;
        }
    }
    """

    def decoder(self, directory, include, name):
        decoder = Path(directory) / name
        current = Path(__file__).resolve().parents[1] / "managed/runtime-adapter"
        subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", str(include), "-I", str(current),
                        "-x", "c++", "-", "-o", str(decoder)], input=self.SOURCE.encode(), check=True)
        return decoder

    def test_raised_and_shipped_decoders(self):
        repo = Path(__file__).resolve().parents[3]
        old = subprocess.run(["git", "-C", str(repo), "show",
                              "d6b5f035:qa/native-mv/managed/runtime-adapter/mv_stage_motion.h"], capture_output=True)
        if old.returncode:
            self.skipTest("The shipped decoder revision is not in this checkout")
        eight = encode_motion({"duration": 3, "curves": [], "laserMotion": wide(8)}, 101, "Stage", "Rig")
        with patch.object(stage_laser_emitters, "EDITOR_MAX_EMITTERS", MAX_EMITTERS):
            fourteen = encode_motion({"duration": 3, "curves": [], "laserMotion": wide(14)}, 101, "Stage", "Rig")
        with TemporaryDirectory() as directory:
            shipped_dir = Path(directory) / "shipped-header"
            shipped_dir.mkdir()
            (shipped_dir / "mv_stage_motion.h").write_bytes(old.stdout)
            raised = self.decoder(directory, Path(__file__).resolve().parents[1] / "managed/runtime-adapter", "raised")
            shipped = self.decoder(directory, shipped_dir, "shipped")
            for decoder in (raised, shipped):
                result = subprocess.run([decoder], input=eight, capture_output=True)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout.decode().split(), [row["path"] for row in wide(8)["emitters"]])
            result = subprocess.run([raised], input=fourteen, capture_output=True)
            self.assertEqual((result.returncode, result.stdout.decode().split()),
                             (0, [row["path"] for row in wide(14)["emitters"]]))
            result = subprocess.run([shipped], input=fourteen, capture_output=True)
            self.assertEqual((result.returncode, result.stdout), (1, b"Invalid stage laser emitter count"))


_STAGES = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_LIVE = os.environ.get("SIFAC_TEST_LIVE_ZIP")


@unittest.skipUnless(_STAGES and _LIVE and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_STAGE_PAC_DIR, SIFAC_TEST_LIVE_ZIP and SIFAC_TOOLS_DIR.")
class SourceStageEmitterTest(unittest.TestCase):
    """st013 x 0510 (14 emitters), st017 x 0540 (8 on 4 shared joints), st019 x 0510 (12 on 6 shared joints) and
    st002 x 0540 (two lanes labelled laserbeamB1): every compile_schedule emitter gets its own beam path and name,
    with carriers exactly on the shared joints."""

    def song(self, archive, song):
        from webtools.core import sifac_stage_source as source
        from webtools.core.sifac_stage_program import _read_score

        native = source.decoder_modules()[0]
        live = source._arc(archive.read(f"live/{song}/{song}.pac"), native)
        timeline = source._arc(live["timeline.pac"], native)[f"scene_stage_{song}_00.btlb"]
        scores = source._arc(live["score.pac"], native)
        name = sorted(name for name in scores if re.fullmatch(rf"score_{song}_00_.+_ch1\.scd", name))[0]
        data = scores[name]
        lead, tempos = _read_score(source._decompress(data, native) if data.startswith(b"cmp\0") else data)
        return timeline, lead, tempos

    def stage(self, stem):
        from webtools.core import sifac_native_stage, sifac_stage_source as source

        native, bmarc, *_ = source.decoder_modules()
        raw, _ = source._read_pac(Path(_STAGES) / f"{stem}.pac", None)
        packs = source._arc(raw, native)
        controls = source._arc(packs["data.pac"], native)
        palettes = {}
        model = source._stage_model(packs, native, bmarc, material_colors={}, bind_palettes=palettes)
        hierarchy = sifac_native_stage.build_hierarchy(model, {}, skinned_draws=True, bind_palettes=palettes)
        return controls, hierarchy["hierarchy"]

    def test_every_emitter_gets_its_own_beam_path(self):
        expected = {("st013", "0510"): (14, 0, 0), ("st017", "0540"): (8, 8, 0), ("st019", "0510"): (12, 12, 0),
                    ("st002", "0540"): (4, 0, 1)}
        with zipfile.ZipFile(_LIVE) as archive:
            for (stem, song), (count, carriers, renamed) in expected.items():
                timeline, lead, tempos = self.song(archive, song)
                controls, hierarchy = self.stage(stem)
                rows = sifac_native_laser.compile_schedule(
                    timeline, controls["gimmick_data.gmk"], controls["laser_data.lsb"], hierarchy, audio_lead=lead,
                    tempos=tempos, duration=3600)["emitters"]
                paths = []
                for node in hierarchy["nodes"]:
                    paths.append(node["name"] if node["parent"] is None else f"{paths[node['parent']]}/{node['name']}")
                placed = place(paths, rows)
                with self.subTest(stage=stem, song=song):
                    self.assertEqual(len(rows), count)
                    self.assertEqual(len({row[2] for row in placed}), count)
                    self.assertEqual(len({row[3] for row in placed}), count)
                    self.assertEqual(sum(row[1] is not None for row in placed), carriers)
                    self.assertTrue(all(beam.startswith(row["path"] + "/") for row, (_, _, beam, _) in zip(rows, placed)))
                    changed = [(row, name) for row, (*_, name) in zip(rows, placed) if name != row["name"]]
                    self.assertEqual(len(changed), renamed)
                    self.assertTrue(all(name == f"{row['name']}@{row['path'].rsplit('/', 1)[-1]}"
                                        for row, name in changed))


if __name__ == "__main__":
    unittest.main()
