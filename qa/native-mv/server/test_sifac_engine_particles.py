"""Engine-song particles (sifac_0540_particles.ENGINE_PARTICLE_RULE): the kind-4 cues of the success-ending lanes
simulated by webtools.core.sifac_efx_sim on the StageCracker carrier, and the generalized carrier and clock receipt."""

import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

import sifac_0540_particles as particles
from stage_cracker_clock import ROW_SCALE, cracker_clock_curve, registered_cracker_clock_receipt
from stage_cracker_scene import MAX_SLOTS, add_cracker_geometry
from test_stage_cracker_clock import transform


def node(name, parent, translation=(0., 0., 0.), rotation=(0., 0., 0., 1.), scale=(1., 1., 1.)):
    return {"name": name, "parent": parent, "translation": translation, "rotation": rotation, "scale": scale}


class NodeOrderTest(unittest.TestCase):
    """0x22e710 walks the model nodes in BML NODE order; the hierarchy lists them breadth-first."""

    def setUp(self):
        # NODE order: root, a (child of root), locate_ef_X2 (child of a), locate_ef_X1 (child of root)
        self.records = [{"name": "root", "parentIndex": 0xFFFF}, {"name": "a", "parentIndex": 0},
                        {"name": "locate_ef_X2", "parentIndex": 1}, {"name": "locate_ef_X1", "parentIndex": 0}]
        # breadth-first: root, a, locate_ef_X1, locate_ef_X2
        self.stage = {"hierarchy": {"nodes": [node("root", None), node("a", 0), node("locate_ef_X1", 0),
                                              node("locate_ef_X2", 1)]}}

    def order(self, records=None):
        with patch("webtools.core.sifac_stage_node_fade.read_bml_nodes",
                   lambda data: {"nodes": records or self.records}):
            return particles._bml_node_order(self.stage, b"")

    def test_the_match_set_follows_node_order_not_the_hierarchy(self):
        records, hierarchy = self.order()
        self.assertEqual(hierarchy, [0, 1, 3, 2])
        matches = [index for index, record in enumerate(records) if record["name"].startswith("locate_ef_X")]
        self.assertEqual([self.stage["hierarchy"]["nodes"][hierarchy[index]]["name"] for index in matches],
                         ["locate_ef_X2", "locate_ef_X1"])

    def test_a_hierarchy_that_is_not_the_node_table_is_refused(self):
        self.stage["hierarchy"]["nodes"][2]["name"] = "other"
        with self.assertRaisesRegex(ValueError, "does not follow its BML NODE table"):
            self.order()


class EmitterMatrixTest(unittest.TestCase):
    def test_rows_are_the_source_basis_images_then_the_translation(self):
        half = math.sqrt(.5)
        # Unity: 90 degrees about +y, at (1, 2, 3)
        world = particles._basis(node("n", None, (1., 2., 3.), (0., half, 0., half)))
        rows = np.array(particles._emitter_matrix(world))
        # source space = Unity with z negated: translation (1, 2, -3); the rotation is about +y by -90 degrees there
        np.testing.assert_allclose(rows[3], [1., 2., -3., 1.], atol=1e-6)
        np.testing.assert_allclose(rows[:3, :3] @ rows[:3, :3].T, np.eye(3), atol=1e-6)
        source = np.diag([1., 1., -1.]) @ world[:3, :3] @ np.diag([1., 1., -1.])
        np.testing.assert_allclose(np.array([1., 0., 0.]) @ rows[:3, :3], source @ [1., 0., 0.], atol=1e-6)
        self.assertTrue(all(np.float32(value) == value for row in rows for value in row))

    def test_a_scaled_attachment_is_refused(self):
        with self.assertRaisesRegex(ValueError, "rigid frame"):
            particles._emitter_matrix(particles._basis(node("n", None, scale=(2., 2., 2.))))


class AtlasCellTest(unittest.TestCase):
    def test_the_registered_frame_rate_rule(self):
        self.assertEqual([particles._atlas_cell(45, 16, row) for row in (0, 1, 2, 4, 21, 22)], [0, 0, 1, 3, 15, 0])
        self.assertEqual([particles._atlas_cell(30, 16, row) for row in (0, 1, 2, 3, 31, 32)], [0, 0, 1, 1, 15, 0])


class CarrierSlotsTest(unittest.TestCase):
    def test_the_carrier_takes_any_bounded_slot_count(self):
        stage = {"hierarchy": {"nodes": [{"name": "Stage", "parent": None}], "materials": []}, "textures": []}
        table = np.zeros((2, 320, 4), dtype=np.float32)
        table[0, 318] = (1., 2., 3., .5)
        table[0, 319] = (1., 0., 4., 1.)
        tints = np.ones((160, 4))
        scene, payload = add_cracker_geometry(stage, table, bytes(256 * 256 * 4), tints)
        geometry, = scene["hierarchy"]["nodes"][-1]["submeshes"]
        self.assertEqual((len(geometry["positions"]), geometry["positions"][-1]), (640, [1., 1., 159.]))
        with self.assertRaisesRegex(ValueError, "original primary tint"):
            add_cracker_geometry(stage, table, bytes(256 * 256 * 4), np.ones((80, 4)))
        with self.assertRaisesRegex(ValueError, "native texture shape"):
            add_cracker_geometry(stage, np.zeros((2, 2 * MAX_SLOTS + 2, 4), np.float32), bytes(256 * 256 * 4),
                                 np.ones((MAX_SLOTS + 1, 4)))


class ClockReceiptTest(unittest.TestCase):
    def setUp(self):
        root, rig = transform(0), transform(1)
        self.paths = {"": rig, "ElichikaCrackerClock": transform(2), "Anchor": transform(2)}
        self.scene = SimpleNamespace(objects={1: SimpleNamespace(read_typetree=lambda **_: root),
                                              2: SimpleNamespace(read_typetree=lambda **_: rig)})

    def receipt(self, windows, rows, duration=120.):
        curve = cracker_clock_curve(self.scene, self.paths, (), ["Anchor"], windows, duration, table_rows=rows)
        return curve, registered_cracker_clock_receipt({"duration": duration, "curves": [curve]})

    def test_an_engine_song_cue_reports_its_first_stamp(self):
        curve, receipt = self.receipt([{"start": 73.281, "end": 73.281 + 550 / 60, "firstRow": 0, "rowCount": 550}],
                                      550)
        self.assertEqual(receipt["cues"], [{"startStamp": curve["keys"][1][0], "firstRow": 0, "rowCount": 550}])
        self.assertEqual(receipt["trajectoryRows"], 550)

    def test_a_registered_start_keeps_its_seconds_and_a_broken_run_is_refused(self):
        curve, receipt = self.receipt([{"start": 48., "end": 48. + 550 / 60, "firstRow": 0, "rowCount": 550}], 550)
        self.assertEqual(receipt["cues"], [{"startSeconds": 48., "firstRow": 0, "rowCount": 550}])
        stamp = curve["keys"][300][0]
        curve["keys"][300][0] = float(np.nextafter(np.float32(stamp), np.float32(np.inf)))
        with self.assertRaisesRegex(ValueError, "exact row"):
            registered_cracker_clock_receipt({"duration": 120., "curves": [curve]})
        curve["keys"][300][0] = stamp
        self.assertEqual(registered_cracker_clock_receipt({"duration": 120., "curves": [curve]})["cues"][0]["rowCount"],
                         550)
        curve["keys"][5][1] = 1. + 9 / ROW_SCALE
        with self.assertRaisesRegex(ValueError, "exact row"):
            registered_cracker_clock_receipt({"duration": 120., "curves": [curve]})


_LIVE_ZIP = os.environ.get("SIFAC_TEST_LIVE_ZIP")
_TOOLS = os.environ.get("SIFAC_TOOLS_DIR")
_STAGES = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_EFFECTS = os.environ.get("SIFAC_TEST_EFFECT_PAC_DIR")
_SONGS = {"0540": ("st004", 5_313_601 / 48_000), "0550": ("st001", 5_090_015 / 44_100)}


def _resimulate(effect_data, anchors):
    """Every anchor's run straight from sifac_efx_sim (seed and emitter matrix of the receipt), to its end."""
    from webtools.core import sifac_efx_sim as sim

    runs = {}
    for anchor in anchors:
        effect = sim.Effect(effect_data, seed=anchor["seed"], render=True)
        for emitter in effect.emitters:
            emitter.matrix = anchor["emitterMatrix"]
        effect.play()
        frames = []
        while not effect.finished:
            effect.tick()
            frames.append((sim.snapshot(effect), sim.render_snapshot(effect)))
        runs[anchor["side"]] = frames
    return runs


@unittest.skipUnless(_LIVE_ZIP and _TOOLS and _STAGES and _EFFECTS,
                     "Set SIFAC_TEST_LIVE_ZIP, SIFAC_TOOLS_DIR, SIFAC_TEST_STAGE_PAC_DIR and SIFAC_TEST_EFFECT_PAC_DIR.")
class EngineParticleSourceTest(unittest.TestCase):
    """The success-ending lanes of 0540 on st004 and 0550 on st001, compiled as prepare_stage(engine_song) does."""

    @classmethod
    def setUpClass(cls):
        import zipfile

        import sifac_0540_stage as builder
        from webtools.core import sifac_stage_program as program, sifac_stage_source as source

        native = source.decoder_modules()[0]
        cls.built = {}
        with TemporaryDirectory() as folder, zipfile.ZipFile(_LIVE_ZIP) as archive:
            for song, (stage_id, duration) in _SONGS.items():
                live = source._arc(archive.read(f"live/{song}/{song}.pac"), native)
                timeline = source._arc(live["timeline.pac"], native)[f"scene_stage_{song}_00.btlb"]
                score = Path(folder) / f"{song}.pac"
                score.write_bytes(live["score.pac"])
                pac = Path(_STAGES) / f"{stage_id}.pac"
                stage = source.load_native(pac)
                entries = source.read_motion_entries(pac, expected_sha256=stage["sha256"])
                lead, tempos = program.score_clock(score)
                scene, _ = builder._engine_scene(song, builder.ENGINE_SONGS[song], entries, score, timeline)
                names = {take.name for take in stage["motionTakes"]} | {take["name"] for take in stage["materialTakes"]}
                tracks = program.compile_cues(timeline, stage["sourceCues"], audio_lead=lead, tempos=tempos,
                                              source_id="sifac-stage", duration=duration, take_names=names,
                                              motion_entries=entries, **scene)
                packed, _ = source._read_pac(pac, stage["sha256"])
                controls = source._arc(source._arc(packed, native)["data.pac"], native)
                bml = source.read_model_members(pac, expected_sha256=stage["sha256"])["bml"]
                cls.built[song] = (stage, *particles.prepare_engine_particles(
                    stage, tracks, controls["gimmick_data.gmk"], _EFFECTS, duration, bml=bml))

    def test_the_cues_effects_anchors_and_seeds(self):
        expected = {"0540": ("fireFlower", 48., [3, 1], 31.234, [("locate_ef_Fireflower003", 540),
                                                                    ("locate_ef_Fireflower002", 541),
                                                                    ("locate_ef_Fireflower001", 542),
                                                                    ("locate_ef_Fireflower004", 543)],
                             ("kamihubuki", 79.2, "locate_ef_Kamifubuki_001")),
                    "0550": ("fireFlowerF", 73.281, [3, 1], 14.683, [("locate_ef_Fireflower013", 540),
                                                                     ("locate_ef_Fireflower014", 541)],
                             ("kamihubuki", 87.931, None))}
        for song, (cue, start, track, window, anchors, refused) in expected.items():
            with self.subTest(song):
                _, _, payload, receipt = self.built[song]
                effect, = receipt["effects"]
                self.assertEqual((effect["cue"], effect["effect"], effect["effectNumber"], effect["firing"],
                                  list(effect["sourceTrack"])), (cue, "ef.pac/ef_005_cracker.efxa", 5, 0, track))
                self.assertAlmostEqual(effect["start"], start, places=3)
                self.assertAlmostEqual(effect["duration"], window, places=3)
                self.assertEqual([(anchor["node"], anchor["seed"]) for anchor in effect["anchors"]], anchors)
                self.assertEqual([anchor["nodeOrdinal"] for anchor in effect["anchors"]],
                                 sorted(anchor["nodeOrdinal"] for anchor in effect["anchors"]))
                kamihubuki, = receipt["refused"]
                self.assertEqual((kamihubuki["cue"], kamihubuki["effect"], kamihubuki["attachment"]),
                                 (refused[0], "ef.pac/ef_006_kamifubuki.efxa", refused[2]))
                self.assertAlmostEqual(kamihubuki["start"], refused[1], places=3)
                self.assertIn("0x4d7e52", kamihubuki["reason"])
                self.assertEqual(receipt["notDrawn"], [])
                self.assertEqual((receipt["slots"], receipt["atlas"]), (40 * len(anchors), "ef_00_kamihubuki01_alp"))
                self.assertEqual(payload["windows"], [{"start": effect["start"], "end": effect["end"],
                                                       "firstRow": 0, "rowCount": effect["rowCount"]}])
                self.assertLessEqual(effect["end"], effect["start"] + effect["duration"])

    def test_the_carrier_rows_are_the_simulator_s_values_bit_for_bit(self):
        from webtools.core import sifac_efx_v0805 as efx

        with efx.EffectPacs.open(_EFFECTS) as pacs:
            data = bytes(pacs.find(5).data)
        for song in _SONGS:
            with self.subTest(song):
                _, _, payload, receipt = self.built[song]
                effect, = receipt["effects"]
                runs = _resimulate(data, effect["anchors"])
                keys = sorted({(side, p.emitter, p.index) for side, frames in runs.items()
                               for snapshot, _ in frames for p in snapshot})
                slot = {key: n for n, key in enumerate(keys)}
                table = payload["trajectories"]
                self.assertEqual(table.shape, (effect["rowCount"], 2 * len(keys), 4))
                live_rows = [row for frames in runs.values() for row, (snapshot, _) in enumerate(frames) if snapshot]
                self.assertEqual(effect["rowCount"], max(live_rows) + 1)
                rates = {0: 45, 1: 30}
                for row in sorted({0, 1, 59, 60, 240, 480, effect["rowCount"] - 1}):
                    expected = np.zeros_like(table[row])
                    for side, frames in runs.items():
                        if row >= len(frames):
                            continue
                        for p, drawn in zip(*frames[row]):
                            n = slot[(side, p.emitter, p.index)]
                            x, y, z = p.position
                            expected[2 * n] = (x, y, -z, p.alpha)
                            expected[2 * n + 1] = (math.cos(p.angles[2]), math.sin(p.angles[2]),
                                                   particles._atlas_cell(rates[p.emitter], 16, row), 1.)
                            self.assertEqual(drawn.colour[3], p.alpha)
                    np.testing.assert_array_equal(table[row].view(np.uint32), expected.view(np.uint32),
                                                  f"{song} row {row}")

    def test_size_and_colour_are_the_simulator_s_and_the_carrier_ledgers_its_size(self):
        for song in _SONGS:
            with self.subTest(song):
                _, _, _, receipt = self.built[song]
                # rec 0x155c (uniform 0.2) x rec 0x1514 / 0x152c / 0x1544 (0.2, 0.3, 1.0), in f32
                f32 = np.float32
                self.assertEqual(receipt["size"]["simulated"],
                                 [float(f32(f32(.2) * f32(axis))) for axis in (.2, .3, 1.)])
                self.assertEqual(receipt["size"]["carrierHalfSize"], [.02, .03])
                # rec 0x4d4..0x4dc of cracker_01 / cracker_02 (the record tint, alpha slot 1)
                self.assertEqual(receipt["tints"], [(1., float(f32(245 / 255)), float(f32(253 / 255)), 1.),
                                                    (1., 1., 1., 1.)])

    def test_the_anchor_frames_are_the_stage_nodes(self):
        for song in _SONGS:
            with self.subTest(song):
                stage, expanded, payload, receipt = self.built[song]
                effect, = receipt["effects"]
                worlds, paths = particles._world_matrices(stage)
                for anchor in effect["anchors"]:
                    index = paths.index(anchor["path"])
                    rows = np.array(anchor["emitterMatrix"])
                    self.assertTrue(np.allclose(rows[3, :3], worlds[index][:3, 3] * [1., 1., -1.], atol=1e-5))
                self.assertEqual(payload["anchors"], sorted(anchor["path"] for anchor in effect["anchors"]))
                self.assertEqual(expanded["hierarchy"]["nodes"][-1]["name"], "ElichikaCrackerClock")


if __name__ == "__main__":
    unittest.main()
