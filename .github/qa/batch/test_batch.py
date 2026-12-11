"""Offline tests of the batch harness (no device, no network): python3 -B -m unittest -v test_batch"""
import ast
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
QA = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(QA / "member-lighting"))
import assert_aliases  # noqa: E402
import batch_lanes  # noqa: E402
import batch_result  # noqa: E402
import build_clients  # noqa: E402


def manifest(jobs, head="a" * 40):
    lanes, listed = {}, {}
    for job in jobs:
        listed[job] = sorted(batch_lanes.JOBS[job]["lanes"])
        for lane, role in batch_lanes.JOBS[job]["lanes"].items():
            digest = format(abs(hash(role)) % (1 << 60), "x").rjust(64, "0")[:64]
            lanes[lane] = {"job": job, "role": role, "sha256": digest, "bytes": 10 + len(role)}
    return {"schema": batch_lanes.SCHEMA, "head": head, "lanes": lanes, "jobs": listed}


def ready_pins(head="a" * 40):
    pins = batch_lanes.load_pins()
    pins = json.loads(json.dumps(pins))
    for spec in pins["checks"].values():
        spec["hook"] = "ready" if spec["hook"] != "offline" else "offline"
    pins["signedApk"] = {"run": 1, "head": head, "sha256": "f" * 64, "version": "2026.12.12.1", "code": "2026121201"}
    return pins


def profiles_without_pending(directory):
    data = json.loads(batch_lanes.PROFILES.read_text())
    for profile in data["songs"].values():
        profile.pop("pending", None)
    path = Path(directory) / "profiles.json"
    path.write_text(json.dumps(data))
    return path


class Lanes(unittest.TestCase):
    def test_self_test(self):
        batch_lanes.self_test()

    def test_table(self):
        self.assertEqual(len(batch_lanes.JOBS), 15)
        lanes = [lane for spec in batch_lanes.JOBS.values() for lane in spec["lanes"]]
        self.assertEqual(len(lanes), 22)
        self.assertEqual(batch_lanes.SCENARIOS["0540-dup"]["slots"], [[1, 9, 400092002], [2, 9, 400092002]])
        self.assertEqual(batch_lanes.SCENARIOS["0510-dup"]["liveId"], 93004)
        self.assertEqual(batch_lanes.SCENARIOS["0550-original"]["expected"], "catalog")

    def test_committed_pins_fail_closed(self):
        data = batch_lanes.parse(json.dumps(manifest(list(batch_lanes.JOBS))))
        result = batch_lanes.plan(data, "", batch_lanes.load_pins())
        text = "\n".join(result["issues"])
        for needle in ("C3a", "C3b", "C3c", "C3f", "C8", "signedApk", "0510-edited pending"):
            self.assertIn(needle, text)
        self.assertNotIn("C1u", text)  # deferred, not required

    def test_plan_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            profiles = profiles_without_pending(tmp)
            data = batch_lanes.parse(json.dumps(manifest(list(batch_lanes.JOBS))))
            result = batch_lanes.plan(data, "", ready_pins(), profiles)
            self.assertEqual(result["issues"], [])
            self.assertEqual(len(result["original"]), 4)
            self.assertEqual(len(result["gl"]), 10)
            self.assertEqual(result["stored"], ["G6-stored-takes-st003"])
            self.assertTrue(result["client"])
            subset = batch_lanes.plan(data, "G7b-0540-same-member, O2-0540-edited", ready_pins(), profiles)
            self.assertEqual(subset["jobs"], ["O2-0540-edited", "G7b-0540-same-member"])
            out = Path(tmp) / "out"
            batch_lanes.write_outputs(out, subset)
            self.assertIn('gl=["G7b-0540-same-member"]', out.read_text())
            for bad in ("nope", "O2-0540-edited,O2-0540-edited"):
                with self.assertRaises(ValueError):
                    batch_lanes.plan(data, bad, ready_pins(), profiles)
            small = batch_lanes.parse(json.dumps(manifest(["O2-0540-edited"])))
            with self.assertRaises(ValueError):
                batch_lanes.plan(small, "G4-stock-control", ready_pins(), profiles)
            other = batch_lanes.plan(data, "", ready_pins("b" * 40), profiles)
            self.assertTrue(any("signedApk head" in issue for issue in other["issues"]))

    def test_pins(self):
        data = batch_lanes.parse(json.dumps(manifest(["O1-0510-edited", "O2-0540-edited"])))
        o2 = batch_lanes.verifier_pins(data, "O2-0540-edited", ready_pins())
        self.assertEqual(set(o2) >= {"baselinePackage", "suitsArchive", "predecessorPackage", "signedApk"}, True)
        o1 = batch_lanes.verifier_pins(data, "O1-0510-edited", ready_pins())
        self.assertNotIn("predecessorPackage", o1)
        self.assertIn("C3a", o1["stageChecks"])

    def test_gl_pins(self):
        jobs = ["G7a-0510-same-member", "G3-lighting-fixed-mixed", "G3c-lighting-release-mixed", "G4-stock-control",
                "G1-susume-original"]
        data = batch_lanes.parse(json.dumps(manifest(jobs)))
        clients = {"schema": "elichika.member-lighting-clients/1", "commit": "a" * 40,
                   "fixed": {"apk": "batch.apk", "apkSha256": "1" * 64, "signer": "2" * 64}}
        dup = batch_lanes.gl_pins(data, "G7a-0510-same-member", ready_pins(), clients)
        self.assertEqual(dup["server"]["commit"], "a" * 40)
        self.assertEqual(dup["client"]["sha256"], "1" * 64)
        self.assertEqual(dup["scenarios"]["0510-dup"]["slots"], [[1, 6, 400063008], [2, 6, 400063008]])
        self.assertEqual(dup["pack"]["liveId"], 93004)
        self.assertIs(dup["scenarios"]["0510-dup"]["pack"], True)
        stock = batch_lanes.gl_pins(data, "G4-stock-control", ready_pins(), clients)
        self.assertNotIn("pack", stock)
        self.assertIs(stock["scenarios"]["stock-dup"]["pack"], False)
        release = batch_lanes.gl_pins(data, "G3c-lighting-release-mixed", ready_pins(), clients)
        self.assertEqual(release["client"]["sha256"], batch_lanes.load_pins()["client"]["sha256"])
        self.assertEqual(release["clonePack"]["cloneSuit"], 1000930011)
        self.assertIn("mixed", release["decks"])
        with self.assertRaises(ValueError):
            batch_lanes.gl_pins(data, "G4-stock-control", ready_pins(), dict(clients, commit="b" * 40))

    def test_cli_never_echoes_bad_input(self):
        env = {"BATCH_MANIFEST": '{"schema": "$(touch /tmp/x)"}', "PATH": "/usr/bin:/bin"}
        run = subprocess.run([sys.executable, "-I", "-B", str(HERE / "batch_lanes.py"), "check", "--head", "a" * 40],
                             env=env, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(run.stdout, "")


class Aliases(unittest.TestCase):
    def build(self, root, aliases=True, chart=False):
        db_path = Path(root) / "assets/db/gl/masterdata.db"
        db_path.parent.mkdir(parents=True)
        (Path(root) / "assets/stages").mkdir(parents=True)
        db = sqlite3.connect(db_path)
        db.execute("CREATE TABLE m_live_difficulty (live_difficulty_id INTEGER PRIMARY KEY, live_id INTEGER, "
                   "live_difficulty_type INTEGER, skip_master_id INTEGER, autoplay_requirement_id INTEGER, "
                   "is_count_target INTEGER, note_drop_group_id INTEGER)")
        db.execute("INSERT INTO m_live_difficulty VALUES (93004301, 93004, 30, 5, 6, 1, 77)")
        if aliases:
            db.execute("INSERT INTO m_live_difficulty VALUES (93004101, 93004, 10, NULL, NULL, 0, 77)")
            db.execute("INSERT INTO m_live_difficulty VALUES (93004201, 93004, 20, NULL, NULL, 0, 77)")
        db.commit()
        db.close()
        if chart:
            (Path(root) / "assets/stages/93004101.json").write_text("{}")

    def test_pass_and_fail(self):
        for aliases, chart, ok in ((True, False, True), (False, False, False), (True, True, False)):
            with tempfile.TemporaryDirectory() as root:
                self.build(root, aliases, chart)
                issues, _ = assert_aliases.check(root, 93004)
                self.assertEqual(not issues, ok, issues)


class Results(unittest.TestCase):
    def test_original(self):
        pins = ready_pins()
        pins["checks"]["C3c"]["hook"] = "todo"
        pins["checks"]["C3c"]["required"] = False
        verifier = {"status": "PASS_SIGNED_NODESCALE_0340-edited",
                    "batch": {"stageCues": [{"seconds": 72.93, "check": "C3e", "status": "read"},
                                            {"seconds": None, "check": "C3c", "status": "skipped"},
                                            {"seconds": 1.0, "check": "C3a", "status": "read"}]},
                    "stageSamples": {"72.930": {}, "1.000": {}}}
        result = batch_result.decide("O4-0340-edited", True, pins, verifier=verifier)
        status = {row["checkId"]: row["status"] for row in result["checks"]}
        self.assertEqual(status, {"C2": "PASS", "C3a": "RECORDED", "C3c": "SKIPPED", "C3e": "RECORDED",
                                  "C4": "RECORDED", "C7": "PASS", "C9": "PASS"})
        self.assertTrue(result["pass"])
        failed = batch_result.decide("O4-0340-edited", False, pins, verifier=dict(verifier, status="FAIL"))
        self.assertFalse(failed["pass"])

    def test_gl(self):
        watch = {"outcome": "LOADED_AND_PLAYING", "directorMatchesExpected": True}
        aliases = json.dumps({"pass": True}) + "\n"
        ok = batch_result.decide("G2-susume-dup", True, ready_pins(), watch=watch, aliases_text=aliases)
        self.assertTrue(ok["pass"])
        no_alias = batch_result.decide("G7c-0550-same-member", True, ready_pins(), watch=watch, aliases_text=None)
        self.assertFalse(no_alias["pass"])
        stall = batch_result.decide("G4-stock-control", True, ready_pins(), watch={"outcome": "LOAD_TIMEOUT"})
        self.assertFalse(stall["pass"])


class Clients(unittest.TestCase):
    def test_allow_list(self):
        changed = ["sifas-client/ci/sifas_mv_export/android/a.h", "sifas-client/ci/sifas_mv_export/source-lock-MV.json",
                   "sifas-client/ci/sifas_mv_export/build_android_mv.py"]
        outside = build_clients.allowed(changed, {"sifas-client/ci/sifas_mv_export/source-lock-MV.json"},
                                        ["sifas-client/ci/sifas_mv_export/android/"])
        self.assertEqual(outside, ["sifas-client/ci/sifas_mv_export/build_android_mv.py"])
        with self.assertRaises(SystemExit):
            build_clients.allowed(changed, set(), ["sifas-client/ci/sifas_mv_export/android"])

    def test_base_depth(self):
        with tempfile.TemporaryDirectory() as repo:
            def git(*args):
                return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout
            git("init", "-q")
            git("config", "user.email", "qa@example.invalid")
            git("config", "user.name", "qa")
            shas = []
            for index in range(5):
                Path(repo, "f").write_text(str(index))
                git("add", "f")
                git("commit", "-q", "-m", str(index))
                shas.append(git("rev-parse", "HEAD").strip())
            self.assertEqual(build_clients.check_base(Path(repo), shas[1], shas[4], 3, shas[2]), 3)
            with self.assertRaises(SystemExit):
                build_clients.check_base(Path(repo), shas[0], shas[4], 3)
            with self.assertRaises(SystemExit):
                build_clients.check_base(Path(repo), "e" * 40, shas[4], 59)
            with self.assertRaises(SystemExit):
                build_clients.check_base(Path(repo), shas[4], shas[1], 59)


class VerifierBatchPins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (QA / "0510-review" / "verify-signed-nodescale.py").read_text()
        tree = ast.parse(source)
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "apply_batch_pins")
        def ensure(condition, message):
            if not condition:
                raise RuntimeError(message)
        namespace = {"json": json, "re": re, "ensure": ensure}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "apply_batch_pins", "exec"), namespace)
        cls.apply = staticmethod(namespace["apply_batch_pins"])
        cls.profiles = json.loads((QA / "0510-review" / "nodescale-profiles.json").read_text())["songs"]

    def pins(self, **extra):
        out = {"schema": "elichika.batch-nodescale-pins/1", "head": "a" * 40,
               "baselinePackage": {"sha256": "1" * 64, "bytes": 5}, "suitsArchive": {"sha256": "2" * 64, "bytes": 6},
               "predecessorPackage": {"sha256": "3" * 64, "bytes": 7},
               "signedApk": {"run": 9, "head": "a" * 40, "sha256": "4" * 64, "version": "v", "code": "c"},
               "stageChecks": ["C3e"]}
        out.update(extra)
        return out

    def test_overrides(self):
        profile, cues = self.apply(self.profiles["0550-edited"], self.pins())
        self.assertEqual(profile["predecessorPackage"]["sha256"], "3" * 64)
        self.assertEqual(profile["predecessorPackage"]["retiredSuit"], 1000930011)
        self.assertEqual(profile["signedApk"]["run"], 9)
        self.assertTrue(all(row["status"] == "skipped" for row in cues))
        profile, cues = self.apply(self.profiles["0340-edited"], {k: v for k, v in self.pins().items()
                                                                  if k != "predecessorPackage"})
        self.assertEqual([row["seconds"] for row in cues if row["status"] == "read"], [72.93, 86.83])

    def test_refusals(self):
        with self.assertRaises(RuntimeError):  # 0340-edited installs no predecessor
            self.apply(self.profiles["0340-edited"], self.pins())
        with self.assertRaises(RuntimeError):  # 0550-edited needs one
            self.apply(self.profiles["0550-edited"], {k: v for k, v in self.pins().items() if k != "predecessorPackage"})
        with self.assertRaises(RuntimeError):  # APK not built at H
            self.apply(self.profiles["0550-edited"], self.pins(signedApk={"run": 9, "head": "b" * 40, "sha256": "4" * 64}))
        with self.assertRaises(RuntimeError):  # a ready check with a null cue fails closed
            self.apply(self.profiles["0550-edited"], self.pins(stageChecks=["C3c"]))
        with self.assertRaises(RuntimeError):  # pair profiles are not batch profiles
            self.apply(self.profiles["0510"], self.pins())


if __name__ == "__main__":
    unittest.main()
