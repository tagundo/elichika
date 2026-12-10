"""Check registered-fixture validation and the actual native seek log format."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from replay_registered_mv_qa import (
    PROP_RECEIPT, PROP_SCHEMA, SEEK_REPORT, main, planned_files, seek_witness, verify_stage_geometry,
    verify_stage_cracker, verify_stage_shafts, witness_geometry,
)


class RegisteredFixtureTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.receipt = {"liveId": 93000, "assetId": 9300001, "pickerStageId": 1000601,
                        "durationSeconds": 110.7, "timelineKey": "qa_alias", "scene": "bg0006_01_s1",
                        "preflight": {"deckType": 1, "nativeDifficultyId": 93000301}, "packs": {}}
        self.baseline = {}
        for name in ("asset_a_en.db", "masterdata.db", "dictionary_ko_k.db", "dictionary_en_v.db"):
            relative = "assets/db/gl/" + name
            self.baseline[name] = self.write(relative, b"stock")
            if name != "dictionary_en_v.db":
                self.write(relative, b"local registration")
        self.receipt["sourceCatalogSha256"] = dict(self.baseline)
        for index, name in enumerate(("bodyPack", "stagePack", "audioPack")):
            pack = "mvstudio_" + "0" * 16 + "_" + str(index) * 12
            self.receipt[name] = pack
            self.receipt["packs"][pack] = self.write("static/" + pack, bytes([index]))
        self.write("assets/stages/93000301.json", b"{}")
        relative = "native-stage-motion/9300001.bin"
        self.receipt["stageMotion"] = {"file": relative, "sha256": self.write(relative, b"source motion")}

    def write(self, name, data):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def test_stage_cracker_witness_uses_both_native_cues_and_their_live_rows(self):
        def observation(time, row, expected_row, atlas="256x256", supported=1):
            return (f"Original stage cracker time={time:.6f} row={row} expected={expected_row} atlas={atlas} "
                    f"trajectory=160x1100 vertices=320 supported={supported} enabled=1 visible=1")

        samples = [observation(47.2, -1, -1), observation(48.25, 15, 15),
                   observation(78.8, -1, -1), observation(79.45, 565, 565)]
        expected = {"starts": [48., 79.2]}
        result = verify_stage_cracker("\n".join(samples), expected)
        self.assertTrue(result["verified"])
        self.assertEqual(result["trajectoryRows"], 1100)
        self.assertEqual([row["on"]["row"] for row in result["cues"]], [15, 565])
        with self.assertRaisesRegex(RuntimeError, "both sides of both"):
            verify_stage_cracker("\n".join(samples[:-1]), expected)
        for invalid in (observation(79.45, 565, 564), observation(79.45, 565, 565, atlas="128x128"),
                        observation(79.45, 565, 565, supported=0), observation(79.45, 15, 15)):
            with self.assertRaises(RuntimeError):
                verify_stage_cracker("\n".join([*samples[:-1], invalid]), expected)

    def test_stage_shaft_witness_requires_live_depth_and_both_source_gate_windows(self):
        before = "Original stage shafts time=46.100000 depth=1 draws=9 enabled=9 visible=2 alphaOff=9 alphaOn=0"
        after = "Original stage shafts time=48.200000 depth=1 draws=9 enabled=9 visible=4 alphaOff=0 alphaOn=9"
        expected = {"draws": 9, "start": 48.}
        result = verify_stage_shafts(before + "\n" + after, expected)
        self.assertTrue(result["verified"])
        self.assertEqual(result["after"]["alphaOnDraws"], 9)
        with self.assertRaisesRegex(RuntimeError, "both shaft gate windows"):
            verify_stage_shafts(after, expected)
        with self.assertRaisesRegex(RuntimeError, "source shaft render gate"):
            verify_stage_shafts(before + "\n" + after.replace("depth=1", "depth=0"), expected)
        with self.assertRaisesRegex(RuntimeError, "source shaft render gate"):
            verify_stage_shafts(before + "\n" + after.replace("enabled=9", "enabled=8"), expected)

    def test_plans_only_declared_outputs_and_changed_databases(self):
        files, canonical, packs = planned_files(self.root, self.receipt, self.baseline)
        self.assertEqual((len(files), len(canonical), len(packs)), (8, 4, 3))
        self.assertNotIn("assets/db/gl/dictionary_en_v.db", files)
        self.assertIn("assets/db/gl/dictionary_ko_k.db", files)
        self.assertIn("assets/stages/93000301.json", files)
        self.assertIn("native-stage-motion/9300001.bin", files)

    def test_rejects_stale_baseline_and_unsafe_files(self):
        with self.assertRaisesRegex(RuntimeError, "stale registration"):
            planned_files(self.root, self.receipt, {**self.baseline, "masterdata.db": "0" * 64})
        self.write("assets/db/gl/dictionary_en_v.db", b"unrelated mutation")
        with self.assertRaisesRegex(RuntimeError, "Unexpected registered catalog changes"):
            planned_files(self.root, self.receipt, self.baseline)
        self.write("assets/db/gl/dictionary_en_v.db", b"stock")
        path = self.root / "static" / self.receipt["stagePack"]
        path.unlink()
        path.symlink_to(self.root / "static" / self.receipt["bodyPack"])
        with self.assertRaisesRegex(RuntimeError, "Invalid staged fixture file"):
            planned_files(self.root, self.receipt, self.baseline)

    def test_optional_android_prop_receipt_requires_exact_pack(self):
        self.receipt.update(memberId=9, suitId=400092002)
        name = "mvstudio_" + "a" * 16 + "_" + "b" * 12
        relative = "static/" + name
        fingerprint = self.write(relative, b"native prop package")
        prop = {"schema": PROP_SCHEMA, "platform": "android", "locale": "en", "liveId": 93000, "assetId": 9300001,
                "memberId": 9, "suitId": 400092002, "nativePackVerified": True, "donorUnchanged": True,
                "otherCatalogsUnchanged": True, "propPack": name, "propPackSha256": fingerprint}
        self.write(PROP_RECEIPT, json.dumps(prop).encode())
        files, _, packs = planned_files(self.root, self.receipt, self.baseline)
        self.assertEqual(files[relative], fingerprint)
        self.assertEqual([pack["name"] for pack in packs if pack.get("registeredProp")], [name])
        self.assertNotIn(name, self.receipt["packs"])
        self.write(PROP_RECEIPT, json.dumps({**prop, "assetId": 9300002}).encode())
        with self.assertRaisesRegex(RuntimeError, "stale Android prop"):
            planned_files(self.root, self.receipt, self.baseline)
        self.write(PROP_RECEIPT, json.dumps(prop).encode())
        self.write(relative, b"different pack")
        with self.assertRaisesRegex(RuntimeError, "generated pack differs"):
            planned_files(self.root, self.receipt, self.baseline)
        (self.root / PROP_RECEIPT).unlink()
        self.receipt["propPack"] = name
        with self.assertRaisesRegex(RuntimeError, "no matching Android verification"):
            planned_files(self.root, self.receipt, self.baseline)

    def test_reads_post_seek_clocks_and_keeps_previous_clock_values(self):
        rows = SEEK_REPORT.findall("Original seek token=4 target=105.700000 "
                                   "timeline=106.350000/105.700000 audioMS=106347/105700 result=1")
        self.assertEqual(seek_witness(rows, 105.7, set()),
                         {"director": 105.7, "audio": 105700, "previousDirector": 106.35, "previousAudio": 106347})
        self.assertIsNone(seek_witness(rows, 105.7, {4}))
        self.assertIsNone(seek_witness(rows, 106.35, set()))

    def test_requires_only_declared_geometry_witnesses(self):
        self.assertEqual(witness_geometry("", {}),
                         {"meshIdentityVerified": False, "materialTexturesVerified": False})
        self.assertEqual(witness_geometry("stageMeshVertices=170 stageMaterialTextureWidths=1024,512,0",
                                          {"meshVertices": 170, "materialTextureWidths": [1024, 512, 0]}),
                         {"meshIdentityVerified": True, "materialTexturesVerified": True})
        with self.assertRaisesRegex(RuntimeError, "Unexpected native stage textures"):
            witness_geometry("stageMaterialTextureWidths=256", {"materialTextureWidths": [512]})

    def test_native_stage_geometry_requires_matching_inventory_and_visibility(self):
        log = ("Original stage geometry frame=40 time=0.500000 uniqueMeshes=2 uniqueVertices=72 "
               "meshInstances=3 vertices=100 draws=5 boundDraws=5 enabledDraws=4 visibleDraws=2 "
               "cameraLayerDraws=4 visibleCameraLayerDraws=2")
        expected = {"vertices": 100, "draws": 5}
        self.assertTrue(verify_stage_geometry(log, expected)["nativeStageGeometryVerified"])
        with self.assertRaisesRegex(RuntimeError, "differs from its geometry receipt"):
            verify_stage_geometry(log.replace("boundDraws=5", "boundDraws=4"), expected)
        with self.assertRaisesRegex(RuntimeError, "did not see any stage geometry"):
            verify_stage_geometry(log.replace("visibleCameraLayerDraws=2", "visibleCameraLayerDraws=0"), expected)

    def test_public_failure_metrics_do_not_include_private_diagnostic_text(self):
        metrics = self.root / "public.json"
        args = ["verify", "--serial", "dummy", "--apk", "proof.apk", "--apk-sha256", "0" * 64,
                "--fixture", str(self.root), "--metrics", str(metrics)]
        with patch("sys.argv", ["qa", *args]), patch("replay_registered_mv_qa.verify",
                                                    side_effect=RuntimeError("a private source link or path")):
            with self.assertRaises(SystemExit) as failed:
                main()
        self.assertEqual(failed.exception.code, 1)
        receipt = json.loads(metrics.read_text())
        self.assertEqual((receipt["status"], receipt["failureType"]), ("failed", "RuntimeError"))
        self.assertNotIn("a private", metrics.read_text())


if __name__ == "__main__":
    unittest.main()
