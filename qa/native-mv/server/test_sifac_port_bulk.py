"""Tests of sifac_port_bulk.py, the bulk driver of port_song: target list, failure grouping, resume, lock, cleanup.

A fake port_song script stands in for the real one (sifac_port_bulk.PORT_SONG is patched): it writes the receipts and
files port_song would, or fails the way port_song fails, by song id.
"""
import fcntl
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import sifac_port_bulk as bulk  # noqa: E402

FAKE_PORT_SONG = r'''
import json, sys
from pathlib import Path
args = sys.argv[1:]
song, stage, work = args[args.index("--song") + 1], args[args.index("--stage") + 1], None
rest = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] not in
        ("--song", "--stage", "--host", "--stages", "--until"))]
work = Path(rest[0])
calls = Path(sys.argv[0]).with_name("calls.jsonl")
with calls.open("a") as stream:
    stream.write(json.dumps({"song": song, "stage": stage, "args": args}) + "\n")
if song == "0003":
    print("Traceback (most recent call last):")
    print("PortError: 0003 on st101: the stage cue lane for this series is not decoded (gap G4b)")
    sys.exit(1)
work.mkdir(parents=True, exist_ok=True)
intake = Path(sys.argv[0]).parent / "data" / song / work.name
intake.mkdir(parents=True, exist_ok=True)
(intake / "song.pac").write_bytes(b"x")
(work / "config.json").write_text(json.dumps({"inputs": {"p0": str(intake)}}))
(work / "steps").mkdir(exist_ok=True)
(work / "cache").mkdir(exist_ok=True)
(work / "cache" / "body1.unity3d").write_bytes(b"big")
timing = work / "timing.jsonl"
if song == "0004":
    with timing.open("a") as stream:
        stream.write(json.dumps({"step": "P1", "rc": "failed: PortError: The stage compose failed; see p1.log"}) + "\n")
    (work / "p1" / "compose").mkdir(parents=True, exist_ok=True)
    (work / "p1" / "compose" / "report.json").write_text(json.dumps({"complete": False, "phases": [
        {"phase": "inputs", "ok": True}, {"phase": "cue_table", "ok": False,
                                          "error": "NoStageCues: unit_stage_commands at 12.5 s"}]}))
    print("PortError: The stage compose failed; see p1.log and p1/compose.log")
    sys.exit(1)
with timing.open("a") as stream:
    stream.write(json.dumps({"step": "P10", "rc": 0}) + "\n")
(work / "pack").mkdir(exist_ok=True)
(work / "pack" / "a.sifasmv").write_bytes(b"pack")
(work / "steps" / "P10.json").write_text(json.dumps({"result": {"pack": "pack/a.sifasmv", "sha256": "ab" * 32,
                                                                "bytes": 4}}))
passed = song != "0002"
(work / "steps" / "P11.json").write_text(json.dumps({"result": {"pass": passed, "gates": {
    "G-SIZE": True, "G-INSTALL": passed}}}))
(work / "gates.json").write_text("{}")
'''


def inventory():
    def song(song_id, group, status="complete", mv=False):
        row = {"id": song_id, "status": status, "music_row": {"group": group} if group else {},
               "sifas": {"has_3d_mv": mv}}
        return row
    return {"songs": [song("0001", "mu's"), song("0002", "mu's"), song("0003", "Aqours"), song("0004", "mu's"),
                      song("0010", "mu's", mv=True), song("0280", "mu's"), song("1130", None, status="stub: no"),
                      song("1500", "Saint Snow"), song("0011", "Aqours", status="debug")]}


class TargetList(unittest.TestCase):
    def test_target_songs(self):
        self.assertEqual(bulk.target_songs(inventory()), {"0001": "mu's", "0002": "mu's", "0003": "Aqours",
                                                         "0004": "mu's", "1500": "Saint Snow"})

    def test_exclusions_are_the_stubs_and_the_ledgered_songs(self):
        self.assertEqual(sorted(bulk.EXCLUDED), ["0280", "0330", "1130", "1140", "1380", "1390", "1920", "9999"])

    def test_fold(self):
        folded = bulk.fold("ValueError: 0580: /tmp/w/0580/p1.log has 104855 keys, sha 0123456789abcdef0123 x1.5",
                           "0580")
        self.assertEqual(folded, "ValueError: <song>: <path> has <n> keys, sha <sha> x1.5")
        self.assertEqual(bulk.fold("stage st101 gap G4b: 12.5 s, -3", "0580"), "stage st101 gap G4b: <n> s, <n>")


class FailureAndPrune(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.work = Path(self.temp.name) / "0580"
        self.work.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_failure_reads_this_runs_rows_and_log_section(self):
        timing = self.work / "timing.jsonl"
        timing.write_text(json.dumps({"step": "P3", "rc": "failed: X"}) + "\n")
        (self.work / "config.json").write_text("{}")
        log = Path(self.temp.name) / "0580.log"
        log.write_text("==== a\nValueError: old\n==== b\nTraceback\n  File x\nKeyError: 'slot'\nprinted\n")
        self.assertEqual(bulk.failure(self.work, log, "0580", since=0), ("P3", "KeyError: 'slot'"))
        self.assertEqual(bulk.failure(self.work, log, "0580", since=1), (None, "KeyError: 'slot'"))
        (self.work / "config.json").unlink()
        self.assertEqual(bulk.failure(self.work, log, "0580", since=1)[0], "PC")
        log.write_text("==== a\n\nlast words\n")
        self.assertEqual(bulk.failure(self.work, log, "0580", since=1)[1], "last words")

    def test_a_p1_failure_names_the_compose_phase(self):
        (self.work / "timing.jsonl").write_text(json.dumps({"step": "P1", "rc": "failed: PortError: x"}) + "\n")
        (self.work / "p1/compose").mkdir(parents=True)
        report = self.work / "p1/compose/report.json"
        report.write_text(json.dumps({"complete": False, "phases": [{"phase": "prepare_stage", "ok": False,
                                                                     "error": "ValueError: y"}]}))
        log = Path(self.temp.name) / "log"
        log.write_text("==== a\nPortError: The stage compose failed\n")
        self.assertEqual(bulk.failure(self.work, log, "0580"), ("P1", "compose prepare_stage: ValueError: y"))
        report.write_text(json.dumps({"complete": False, "phases": [], "error": "ComposeError: z"}))
        self.assertEqual(bulk.failure(self.work, log, "0580")[1], "compose: ComposeError: z")
        report.write_text(json.dumps({"complete": True}))
        self.assertEqual(bulk.failure(self.work, log, "0580")[1], "PortError: The stage compose failed")

    def test_prune_keeps_the_pack_and_receipts(self):
        for rel in ("pack/a.sifasmv", "steps/P1.json", "config.json", "cache/body1.unity3d", "p1/compose/report.json",
                    "p1/layers/r6-stage.unity3d", "p3/body1.unity3d", "ledger.json"):
            (self.work / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.work / rel).write_text(rel)
        bulk.prune(self.work)
        kept = sorted(str(path.relative_to(self.work)) for path in self.work.rglob("*") if path.is_file())
        self.assertEqual(kept, ["config.json", "ledger.json", "p1/compose/report.json", "pack/a.sifasmv",
                                "steps/P1.json"])
        self.assertFalse((self.work / "cache").exists())
        self.assertFalse((self.work / "p3").exists())


class Driver(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.fake = base / "fake" / "port_song.py"
        self.fake.parent.mkdir()
        self.fake.write_text(FAKE_PORT_SONG)
        self.inventory = base / "inventory.json"
        self.inventory.write_text(json.dumps(inventory()))
        self.host = base / "host.json"
        self.host.write_text("{}")
        self.root = base / "bulk"
        self.summary = base / "summary.json"

    def tearDown(self):
        self.temp.cleanup()

    def main(self, *extra):
        argv = ["--host", str(self.host), "--work-root", str(self.root), "--summary", str(self.summary), *extra]
        with mock.patch.object(bulk, "PORT_SONG", self.fake), redirect_stdout(io.StringIO()) as out:
            rc = bulk.main(argv)
        return rc, out.getvalue()

    def calls(self):
        path = self.fake.with_name("calls.jsonl")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_dry_run_lists_the_default_stages(self):
        rc, out = self.main("--inventory", str(self.inventory), "--dry-run")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["songs"], {"0001": "st011", "0002": "st011", "0003": "st101",
                                                    "0004": "st011", "1500": "st101"})
        rc, out = self.main("--inventory", str(self.inventory), "--songs", "0004", "0001", "--stage", "0001=st101",
                            "--dry-run")
        self.assertEqual(json.loads(out)["songs"], {"0004": "st011", "0001": "st101"})
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            self.main("--songs", "0001", "--dry-run")  # no inventory group and no --stage
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            self.main("--songs", "0001", "--stage", "0001=st011", "--until", "P99x", "--dry-run")

    def test_run_summary_cleanup_and_resume(self):
        rc, _ = self.main("--inventory", str(self.inventory))
        self.assertEqual(rc, 1)
        summary = json.loads(self.summary.read_text())
        songs = summary["songs"]
        self.assertEqual({song: row["status"] for song, row in songs.items()},
                         {"0001": "ok", "0002": "gates-failed", "0003": "failed", "0004": "failed",
                          "1500": "ok"})
        self.assertEqual(summary["counts"], {"ok": 2, "gates-failed": 1, "failed": 2, "timeout": 0, "pending": 0})
        self.assertEqual(songs["0003"]["step"], "PC")
        self.assertEqual(songs["0003"]["error"],
                         "PortError: 0003 on st101: the stage cue lane for this series is not decoded (gap G4b)")
        self.assertEqual(songs["0004"]["error"], "compose cue_table: NoStageCues: unit_stage_commands at 12.5 s")
        self.assertEqual(songs["0002"]["error"], "gates failed: ['G-INSTALL']")
        self.assertEqual(songs["0001"]["pack"], {"path": str(self.root.resolve() / "0001/pack/a.sifasmv"),
                                                 "sha256": "ab" * 32, "bytes": 4})
        causes = {group["cause"]: group["songs"] for group in summary["failureGroups"]}
        self.assertEqual(causes, {"P11: gates failed: ['G-INSTALL']": ["0002"],
                                  "PC: PortError: <song> on st101: the stage cue lane for this series is not "
                                  "decoded (gap G4b)": ["0003"],
                                  "P1: compose cue_table: NoStageCues: unit_stage_commands at <n> s": ["0004"]})
        # cleanup: packed songs keep KEEP only and lose their intake; failed songs keep everything
        intake = self.fake.parent / "data"
        for song in ("0001", "0002"):
            self.assertTrue((self.root / song / "pack/a.sifasmv").is_file())
            self.assertFalse((self.root / song / "cache").exists())
            self.assertFalse((intake / song).exists())
            self.assertTrue(songs[song]["pruned"])
        self.assertTrue((self.root / "0004/cache/body1.unity3d").is_file())
        self.assertTrue((intake / "0004").is_dir())
        # one process per song, with the host and stage
        first = self.calls()
        self.assertEqual([call["song"] for call in first], ["0001", "0002", "0003", "0004", "1500"])
        self.assertEqual(first[2]["stage"], "st101")
        self.assertIn(str(self.host.resolve()), first[0]["args"])
        # resume: ok songs are skipped; the rest run again
        self.main("--inventory", str(self.inventory), "--prune-failed")
        again = [call["song"] for call in self.calls()[len(first):]]
        self.assertEqual(again, ["0002", "0003", "0004"])
        self.assertFalse((self.root / "0004").exists())
        self.assertFalse((intake / "0004").exists())
        self.assertEqual(json.loads(self.summary.read_text())["songs"]["0001"]["status"], "ok")
        self.main("--songs", "0001", "--stage", "0001=st011", "--redo", "--keep-work")
        self.assertEqual(self.calls()[-1]["song"], "0001")
        self.assertTrue((self.root / "0001/cache/body1.unity3d").is_file())
        count = len(self.calls())
        self.main("--songs", "0001", "--stage", "0001=st011")  # ok on st011: skipped
        self.assertEqual(len(self.calls()), count)
        self.main("--songs", "0001", "--stage", "0001=st101")  # another stage: runs
        self.assertEqual(self.calls()[-1]["stage"], "st101")
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            self.main("--songs", "0001", "--stage", "0001=st110")

    def test_until_keeps_the_work_and_passes_the_registry(self):
        registry = Path(self.temp.name) / "r.json"
        registry.write_text((HERE / "data/sifac_stage_registry.json").read_text())
        rc, _ = self.main("--songs", "0001", "--stage", "0001=st011", "--until", "P7", "--registry", str(registry))
        self.assertEqual(rc, 0)
        row = json.loads(self.summary.read_text())["songs"]["0001"]
        self.assertEqual((row["status"], row["until"]), ("ok", "P7"))
        self.assertNotIn("pruned", row)
        self.assertTrue((self.root / "0001/cache/body1.unity3d").is_file())
        args = self.calls()[-1]["args"]
        self.assertEqual(args[args.index("--stages") + 1], str(registry.resolve()))
        self.assertEqual(args[args.index("--until") + 1], "P7")

    def test_a_second_driver_on_the_work_root_is_refused(self):
        self.root.mkdir()
        with open(self.root / "bulk.lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch("sys.stderr"):
                rc, _ = self.main("--songs", "0001", "--stage", "0001=st011")
        self.assertEqual(rc, 2)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
