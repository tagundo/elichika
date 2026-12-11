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


def profiles_without_pending(directory, fill_cues=True, edit=None):
    """Test profiles: no pending items and (fill_cues) a stand-in time for every null stage cue."""
    data = json.loads(batch_lanes.PROFILES.read_text())
    for profile in data["songs"].values():
        profile.pop("pending", None)
        for row in profile.get("stageCues") or ():
            if fill_cues and row["seconds"] is None:
                row["seconds"] = 1.0
    if edit:
        edit(data["songs"])
    path = Path(directory) / "profiles.json"
    path.write_text(json.dumps(data))
    return path


def watch_record(expected, members=None, matches=True, outcome="LOADED_AND_PLAYING", seconds=(1.0, 31.5)):
    """A same-member-result.json as same_member_watch.py writes it (only the fields batch_result reads)."""
    record = {"outcome": outcome, "expectedDeck": {str(p): [m, s] for p, m, s in expected},
              "directorMatchesExpected": matches, "playAfterLoadSeconds": 30,
              "samples": [{"t": 0.0, "seconds": value} for value in seconds],
              "deckAtPlay": {"matchesExpected": True}}
    if members is not None:
        record["materialsPlaying"] = {"scene": "LiveMv", "members": [
            {"slot": index, "formationPosition": p, "memberId": m, "suitId": s, "rootId": root, "renderers": renderers,
             "materials": [index]} for index, (p, m, s, root, renderers) in enumerate(members)]}
    return record


# The formation receipt of the local install rehearsal of the Susume R19 candidate (ce8af73e) at a7ca337a.
SUSUME_FORMATION = {"formation": [
    {"position": 1, "member_master_id": 4, "suit_master_id": 100041001, "is_center": 1, "card_position": 1,
     "x_2d": 0, "y_2d": -5000, "z_2d": -5000},
    {"position": 2, "member_master_id": 1, "suit_master_id": 100011001, "is_center": 0, "card_position": 2,
     "x_2d": -26000, "y_2d": -9000, "z_2d": -9000},
    {"position": 3, "member_master_id": 3, "suit_master_id": 100031001, "is_center": 0, "card_position": 3,
     "x_2d": 26000, "y_2d": -9000, "z_2d": -9000}]}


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

    def test_plan_refuses_stage_cues(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = batch_lanes.parse(json.dumps(manifest(list(batch_lanes.JOBS))))
            committed = batch_lanes.plan(data, "", ready_pins(), profiles_without_pending(tmp, fill_cues=False))
            text = "\n".join(committed["issues"])
            # 0340 has an explicit null C3a cue: refused before any runner, with the reason from the profile.
            self.assertIn("O4-0340-edited: profile 0340-edited has no stage cue time for ready check C3a: "
                          "No C3a cue is derived for 0340", text)
            # 0540 serves C3a with the held cue 79.2 (no C3a issue); its C3c cue is still null.
            self.assertNotIn("O2-0540-edited: profile 0540-edited has no stage cue time for ready check C3a", text)
            self.assertIn("O2-0540-edited: profile 0540-edited has no stage cue time for ready check C3c", text)
            self.assertNotIn("no stage cue serves", text)
            # C3a is the only open hook: only the null C3a cues refuse (0340, 0550), the null C3c cues do not.
            only_c3a = ready_pins()
            for check in ("C3b", "C3c"):
                only_c3a["checks"][check].update(hook="todo", required=False)
            issues = batch_lanes.plan(data, "O2-0540-edited,O4-0340-edited", only_c3a,
                                      profiles_without_pending(tmp, fill_cues=False))["issues"]
            self.assertEqual([issue.split(":")[0] for issue in issues], ["O4-0340-edited"])

            def drop_c3a(songs):
                songs["0540-edited"]["stageCues"] = [row for row in songs["0540-edited"]["stageCues"]
                                                     if row["check"] != "C3a"]
            missing = batch_lanes.plan(data, "O2-0540-edited", ready_pins(),
                                       profiles_without_pending(tmp, edit=drop_c3a))
            self.assertEqual(missing["issues"],
                             ["O2-0540-edited: no stage cue serves ready check C3a in profile 0540-edited"])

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
        no_frame = batch_result.decide("O4-0340-edited", True, pins,
                                       verifier=dict(verifier, stageSamples={"1.000": {}}))
        self.assertEqual({row["checkId"]: row["status"] for row in no_frame["checks"]}["C3e"], "FAIL")

    def test_original_c3a_cue_0540(self):
        """O2's C3a is the held cue 79.2, listed as a stage cue: RECORDED once its frame is read (was a wrong FAIL)."""
        pins = ready_pins()
        for check in ("C3b", "C3c"):
            pins["checks"][check].update(hook="todo", required=False)
        profile = json.loads(batch_lanes.PROFILES.read_text())["songs"]["0540-edited"]
        cues = [dict(row, status="read" if row["check"] == "C3a" else "skipped") for row in profile["stageCues"]]
        self.assertEqual([row["seconds"] for row in cues if row["status"] == "read"], [79.2])
        verifier = {"status": "PASS_SIGNED_NODESCALE_0540-edited", "batch": {"stageCues": cues},
                    "stageSamples": {"79.200": {}}}
        rows = {row["checkId"]: row for row in batch_result.decide("O2-0540-edited", True, pins, verifier)["checks"]}
        self.assertEqual(rows["C3a"]["status"], "RECORDED")
        self.assertIn("79.2", rows["C3a"]["evidence"])

    def test_gl(self):
        dup = [(1, 1, 100011001), (2, 1, 100011001), (3, 3, 100031001)]
        roots = [(1, 1, 100011001, 501, 12), (2, 1, 100011001, 502, 12), (3, 3, 100031001, 503, 11)]
        watch = watch_record(dup, roots)
        aliases = json.dumps({"pass": True}) + "\n"
        ok = batch_result.decide("G2-susume-dup", True, ready_pins(), watch=watch, aliases_text=aliases,
                                 install=SUSUME_FORMATION)
        self.assertEqual({row["checkId"]: row["status"] for row in ok["checks"]},
                         {"C4": "PASS", "C5": "PASS", "C7": "PASS", "C11": "PASS"})
        self.assertTrue(ok["pass"])
        no_alias = batch_result.decide("G7c-0550-same-member", True, ready_pins(),
                                       watch=watch_record([(1, 1, 400012002), (2, 1, 400012002)],
                                                          [(1, 1, 400012002, 7, 3), (2, 1, 400012002, 8, 3)]),
                                       aliases_text=None)
        self.assertFalse(no_alias["pass"])
        stall = batch_result.decide("G4-stock-control", True, ready_pins(), watch={"outcome": "LOAD_TIMEOUT"})
        self.assertFalse(stall["pass"])

    def c11(self, watch, job="G7a-0510-same-member"):
        aliases = json.dumps({"pass": True}) + "\n"
        result = batch_result.decide(job, True, ready_pins(), watch=watch, aliases_text=aliases)
        row = {row["checkId"]: row for row in result["checks"]}["C11"]
        self.assertEqual(result["pass"], row["status"] == "PASS")
        return row["status"], row["evidence"]

    def test_c11_needs_the_bound_duplicate(self):
        maki = [(1, 6, 400063008), (2, 6, 400063008)]
        two_roots = [(1, 6, 400063008, 11, 9), (2, 6, 400063008, 12, 9)]
        self.assertEqual(self.c11(watch_record(maki, two_roots))[0], "PASS")
        # The review's case: loaded and playing, but the director did not bind the expected deck.
        self.assertEqual(self.c11({"outcome": "LOADED_AND_PLAYING", "directorMatchesExpected": False})[0], "FAIL")
        self.assertEqual(self.c11(watch_record(maki, two_roots, matches=False))[0], "FAIL")
        # Data missing: no comparison, or no member-root snapshot while playing.
        self.assertEqual(self.c11({"outcome": "LOADED_AND_PLAYING"})[0], "INCONCLUSIVE")
        self.assertEqual(self.c11(watch_record(maki, two_roots, matches=None))[0], "INCONCLUSIVE")
        self.assertEqual(self.c11(watch_record(maki))[0], "INCONCLUSIVE")
        self.assertEqual(self.c11(watch_record(maki, []))[0], "INCONCLUSIVE")
        errored = watch_record(maki, two_roots)
        errored["materialsPlaying"]["members"][1].update(error="no transform", rootId=None)
        self.assertEqual(self.c11(errored)[0], "INCONCLUSIVE")
        # A solo MV: one root, or both positions on one root, or a root with no renderer.
        self.assertEqual(self.c11(watch_record(maki, two_roots[:1]))[0], "FAIL")
        self.assertEqual(self.c11(watch_record(maki, [two_roots[0], (2, 6, 400063008, 11, 9)]))[0], "FAIL")
        self.assertEqual(self.c11(watch_record(maki, [two_roots[0], (2, 6, 400063008, 12, 0)]))[0], "FAIL")
        self.assertEqual(self.c11(watch_record(maki, [two_roots[0], (2, 6, 400063009, 12, 9)]))[0], "FAIL")
        # An expected deck without a duplicate does not test the rule.
        self.assertEqual(self.c11(watch_record([(1, 6, 400063008), (2, 9, 400092002)],
                                               [(1, 6, 400063008, 11, 9), (2, 9, 400092002, 12, 9)]))[0], "FAIL")
        self.assertEqual(self.c11(watch_record(maki, two_roots, outcome="LOAD_TIMEOUT"))[0], "FAIL")

    def c4(self, install, matches=True, deck=((1, 4, 100041001), (2, 1, 100011001), (3, 3, 100031001))):
        aliases = json.dumps({"pass": True}) + "\n"
        watch = watch_record(list(deck), matches=matches)
        result = batch_result.decide("G1-susume-original", True, ready_pins(), watch=watch, aliases_text=aliases,
                                     install=install)
        return {row["checkId"]: row["status"] for row in result["checks"]}["C4"]

    def test_c4_asserts_the_formation_receipt(self):
        self.assertEqual(self.c4(SUSUME_FORMATION), "PASS")
        self.assertEqual(self.c4(SUSUME_FORMATION, matches=False), "FAIL")
        self.assertEqual(self.c4(SUSUME_FORMATION, matches=None), "INCONCLUSIVE")
        self.assertEqual(self.c4(None), "INCONCLUSIVE")
        self.assertEqual(self.c4({"formation": []}), "INCONCLUSIVE")

        def edited(**changes):
            rows = json.loads(json.dumps(SUSUME_FORMATION["formation"]))
            for position, values in changes.items():
                rows[int(position[1:]) - 1].update(values)
            return {"formation": rows}
        self.assertEqual(self.c4(edited(p1={"x_2d": 100})), "FAIL")                      # centre off 0
        self.assertEqual(self.c4(edited(p3={"x_2d": -25000})), "FAIL")                   # sides not symmetric
        self.assertEqual(self.c4(edited(p2={"is_center": 1})), "FAIL")                   # two centres
        self.assertEqual(self.c4(edited(p1={"is_center": 0})), "FAIL")                   # no centre
        self.assertEqual(self.c4(edited(p3={"x_2d": None})), "INCONCLUSIVE")              # unreadable row
        self.assertEqual(self.c4(SUSUME_FORMATION, deck=((1, 4, 100041001), (2, 1, 100011001))), "FAIL")

    def test_route_g_does_not_claim_stage_frames(self):
        aliases = json.dumps({"pass": True}) + "\n"
        susume = watch_record([(1, 4, 100041001), (2, 1, 100011001), (3, 3, 100031001)])
        g1 = batch_result.decide("G1-susume-original", True, ready_pins(), watch=susume, aliases_text=aliases,
                                 install=SUSUME_FORMATION)
        rows = {row["checkId"]: row for row in g1["checks"]}
        self.assertEqual(rows["C3e"]["status"], "SKIPPED")
        self.assertIn("not observable on route G", rows["C3e"]["evidence"])
        self.assertIn("[72.93, 86.83]", rows["C3e"]["evidence"])
        self.assertIn("O4-0340-edited", rows["C3e"]["evidence"])
        self.assertIn("31.5 s", rows["C3e"]["evidence"])
        self.assertTrue(g1["pass"])
        for job, checks in (("G5a-0510-gl-original-deck", ("C1", "C3a")),
                            ("G5b-0550-gl-original-deck", ("C3a", "C3b"))):
            result = batch_result.decide(job, True, ready_pins(), watch=watch_record([(1, 6, 400063008)]),
                                         aliases_text=aliases)
            status = {row["checkId"]: row["status"] for row in result["checks"]}
            self.assertEqual({check: status[check] for check in checks}, {check: "SKIPPED" for check in checks})
            self.assertEqual(status["C5"], "PASS")
        # Every check a G job lists is either observed on route G or a stage check read on route O.
        for job, spec in batch_lanes.JOBS.items():
            if spec["route"] == "G":
                for check in set(spec["checks"]) - batch_lanes.G_OBSERVED_CHECKS:
                    self.assertTrue(any(o["route"] == "O" and check in o["checks"] for o in batch_lanes.JOBS.values()),
                                    (job, check))

    def test_table_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, status in (("a", "PASS"), ("b", "INCONCLUSIVE")):
                Path(tmp, name).mkdir()
                Path(tmp, name, "batch-result.json").write_text(json.dumps(
                    {"job": name, "checks": [{"checkId": "C11", "status": status, "evidence": "-"}]}))
            with open(Path(tmp, "out"), "w") as stream:
                saved, sys.stdout = sys.stdout, stream
                try:
                    code = batch_result.table([str(Path(tmp, "a"))]), batch_result.table([tmp])
                finally:
                    sys.stdout = saved
            self.assertEqual(code, (0, 1))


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
        profile, cues = self.apply(self.profiles["0540-edited"], self.pins(stageChecks=["C3a"]))
        self.assertEqual([(row["check"], row["seconds"]) for row in cues if row["status"] == "read"], [("C3a", 79.2)])

    def test_refusals(self):
        with self.assertRaises(RuntimeError):  # 0340-edited installs no predecessor
            self.apply(self.profiles["0340-edited"], self.pins())
        with self.assertRaises(RuntimeError):  # 0550-edited needs one
            self.apply(self.profiles["0550-edited"], {k: v for k, v in self.pins().items() if k != "predecessorPackage"})
        with self.assertRaises(RuntimeError):  # APK not built at H
            self.apply(self.profiles["0550-edited"], self.pins(signedApk={"run": 9, "head": "b" * 40, "sha256": "4" * 64}))
        with self.assertRaises(RuntimeError):  # a ready check with a null cue fails closed
            self.apply(self.profiles["0550-edited"], self.pins(stageChecks=["C3c"]))
        with self.assertRaises(RuntimeError) as refused:  # 0340 has an explicit null C3a cue
            self.apply(self.profiles["0340-edited"], {k: v for k, v in self.pins(stageChecks=["C3a"]).items()
                                                      if k != "predecessorPackage"})
        self.assertIn("C3a", str(refused.exception))
        self.assertIn("No C3a cue is derived for 0340", str(refused.exception))
        with self.assertRaises(RuntimeError):  # pair profiles are not batch profiles
            self.apply(self.profiles["0510"], self.pins())


if __name__ == "__main__":
    unittest.main()
