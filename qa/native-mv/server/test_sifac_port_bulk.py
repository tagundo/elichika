"""Tests of sifac_port_bulk.py, the bulk driver of port_song: target list, failure grouping, resume, lock, cleanup,
the space / memory stop, the process-group timeout and the stored-take cause.

A fake port_song script stands in for the real one (sifac_port_bulk.PORT_SONG is patched): it writes the receipts and
files port_song would, or fails the way port_song fails, by song id.
"""
import fcntl
import hashlib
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
import json, sys, hashlib
from pathlib import Path
args = sys.argv[1:]
song, stage, work = args[args.index("--song") + 1], args[args.index("--stage") + 1], None
rest = [a for i, a in enumerate(args) if not a.startswith("--") and (i == 0 or args[i - 1] not in
        ("--song", "--stage", "--host", "--stages", "--until", "--neighbour-pack"))]
work = Path(rest[0])
calls = Path(sys.argv[0]).with_name("calls.jsonl")
with calls.open("a") as stream:
    stream.write(json.dumps({"song": song, "stage": stage, "args": args}) + "\n")
if song == "0007":  # hangs with a child of its own: the driver must stop the whole process group
    import subprocess, time
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    Path(sys.argv[0]).with_name("grandchild.pid").write_text(str(child.pid))
    time.sleep(120)
if song == "0008" and "old" in ((work / "config.json").read_text() if (work / "config.json").is_file() else ""):
    print("Traceback (most recent call last):")  # port_song derive_config on a WORK made under an older config
    print(f"port_song.PortError: {work / 'config.json'} holds another config; use a fresh WORK or the config form")
    sys.exit(1)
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
(work / "p1.log").write_text("compose log")
if song == "0006":  # P1 composed stored takes; P9 refuses the timeline
    (work / "p1" / "compose").mkdir(parents=True, exist_ok=True)
    (work / "p1" / "compose" / "report.json").write_text(json.dumps({"complete": True, "takeStorage": {
        "rule": "auto", "used": "stored", "unrolled": {"refused": "The stage clip would hold 102893 keys"}}}))
    with timing.open("a") as stream:
        stream.write(json.dumps({"step": "P9", "rc": "failed: ValueError: x"}) + "\n")
    print("ValueError: The independent camera objects do not match the selected stage template.")
    sys.exit(1)
if song == "0004":
    with timing.open("a") as stream:
        stream.write(json.dumps({"step": "P1", "rc": "failed: PortError: The stage compose failed; see p1.log"}) + "\n")
    (work / "p1" / "compose").mkdir(parents=True, exist_ok=True)
    (work / "p1" / "compose" / "report.json").write_text(json.dumps({"complete": False, "phases": [
        {"phase": "inputs", "ok": True}, {"phase": "cue_table", "ok": False,
                                          "error": "NoStageCues: unit_stage_commands at 12.5 s"}]}))
    print("PortError: The stage compose failed; see p1.log and p1/compose.log")
    sys.exit(1)
if song == "0001":  # P3 dropped the fan prop root of slot 1
    (work / "steps" / "P3.json").write_text(json.dumps({"result": {"bodies": [
        {"position": 1, "droppedTracks": ["sensu_mode_root"]}, {"position": 2, "droppedTracks": []}]}}))
with timing.open("a") as stream:
    stream.write(json.dumps({"step": "P10", "rc": 0}) + "\n")
(work / "pack").mkdir(exist_ok=True)
(work / "pack" / "a.sifasmv").write_bytes(b"pack")
(work / "steps" / "P10.json").write_text(json.dumps({"result": {"pack": "pack/a.sifasmv", "sha256": hashlib.sha256(b"pack").hexdigest(),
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
                      song("0010", "mu's", mv=True), song("1140", "mu's"), song("1130", None, status="stub: no"),
                      song("1500", "Saint Snow"), song("0011", "Aqours", status="debug")]}


class TargetList(unittest.TestCase):
    def test_target_songs(self):
        self.assertEqual(bulk.target_songs(inventory()), {"0001": "mu's", "0002": "mu's", "0003": "Aqours",
                                                         "0004": "mu's", "1500": "Saint Snow"})

    def test_only_stubs_excluded(self):
        self.assertEqual(sorted(bulk.EXCLUDED), ["1130", "1140", "1390", "1920", "9999"])
        data = inventory()
        for song in ("0280", "0330", "1380"):
            data["songs"].append({**data["songs"][0], "id": song})
        self.assertTrue({"0280", "0330", "1380"} <= bulk.target_songs(data).keys())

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

    def test_prune_of_a_failed_song_keeps_the_cause_and_the_logs(self):
        for rel in ("config.json", "steps/P7.json", "timing.jsonl", "p1.log", "p1/compose.log", "p3/retarget1.log",
                    "p1/compose/report.json", "p1/compose/motion.json", "p1/layers/r6-stage.unity3d",
                    "p7-timeline.unity3d", "cache/body1.unity3d"):
            (self.work / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.work / rel).write_text(rel)
        bulk.prune(self.work, bulk.FAILED_KEEP)
        kept = sorted(str(path.relative_to(self.work)) for path in self.work.rglob("*") if path.is_file())
        self.assertEqual(kept, ["config.json", "p1.log", "p1/compose.log", "p1/compose/report.json",
                                "p3/retarget1.log", "steps/P7.json", "timing.jsonl"])
        self.assertFalse((self.work / "cache").exists())
        self.assertFalse((self.work / "p1/layers").exists())

    def test_take_storage(self):
        self.assertIsNone(bulk.take_storage(self.work))
        (self.work / "p1/compose").mkdir(parents=True)
        (self.work / "p1/compose/report.json").write_text(json.dumps({"takeStorage": {"used": "stored"}}))
        self.assertEqual(bulk.take_storage(self.work), {"used": "stored"})


class Space(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel, text):
        path = self.base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_memory_headroom_v1_takes_the_lowest_limit_up_the_hierarchy(self):
        self.write("proc/self/cgroup", "9:name=systemd:/\n4:memory:/a/b\n0::/\n")
        self.write("cg/memory/a/b/memory.limit_in_bytes", "14000\n")
        self.write("cg/memory/a/b/memory.usage_in_bytes", "4000\n")
        self.write("cg/memory/a/memory.limit_in_bytes", "9223372036854771712\n")  # unlimited
        self.write("cg/memory/a/memory.usage_in_bytes", "5000\n")
        self.write("cg/memory/memory.limit_in_bytes", "12000\n")
        self.write("cg/memory/memory.usage_in_bytes", "9000\n")
        self.assertEqual(bulk.memory_headroom(self.base / "proc", self.base / "cg"),
                         (3000, f"{self.base / 'cg/memory'}, 0 MiB reclaimable file cache counted as free"))

    def test_memory_headroom_v1_counts_the_file_cache_as_free_and_shmem_as_used(self):
        # The 2026-12-12 stop: 13674 MiB limit, 13434 MiB usage of which 1101 + 3254 MiB file cache and 4313 MiB
        # shmem (tmpfs WORK and /dev/shm). Only the file cache comes back: headroom 240 + 4355 MiB.
        mib = 1 << 20
        self.write("proc/self/cgroup", "4:memory:/a\n")
        self.write("cg/memory/a/memory.limit_in_bytes", f"{13674 * mib}\n")
        self.write("cg/memory/a/memory.usage_in_bytes", f"{13434 * mib}\n")
        self.write("cg/memory/a/memory.stat", "\n".join(
            f"{key} {value * mib}" for key, value in (
                ("cache", 8669), ("rss", 4516), ("shmem", 4313), ("inactive_anon", 7821), ("active_anon", 1013),
                ("inactive_file", 1), ("active_file", 2),  # this level only; the subtree totals below count
                ("total_cache", 8669), ("total_shmem", 4313), ("total_inactive_anon", 7821),
                ("total_inactive_file", 1101), ("total_active_file", 3254))) + "\nhierarchical_memory_limit x\n")
        headroom, source = bulk.memory_headroom(self.base / "proc", self.base / "cg")
        self.assertEqual(headroom, (240 + 1101 + 3254) * mib)
        self.assertIn("4355 MiB reclaimable file cache", source)
        # a cgroup without the hierarchical totals (memory.use_hierarchy off) falls back to its own counters
        self.write("cg/memory/a/memory.stat", f"shmem {4313 * mib}\ninactive_file {mib}\nactive_file {2 * mib}\n")
        self.assertEqual(bulk.memory_headroom(self.base / "proc", self.base / "cg")[0], 243 * mib)
        # the cache never counts for more than the usage
        self.write("cg/memory/a/memory.stat", f"total_inactive_file {20000 * mib}\ntotal_active_file 0\n")
        self.assertEqual(bulk.memory_headroom(self.base / "proc", self.base / "cg")[0], 13674 * mib)

    def test_memory_headroom_v2_counts_file_minus_shmem_as_free(self):
        self.write("proc/self/cgroup", "0::/user/x\n")
        self.write("cg/user/x/memory.max", "10000\n")
        self.write("cg/user/x/memory.current", "9000\n")
        # v2 "file" includes tmpfs and shared memory: 5000 file of which 3000 shmem gives back 2000
        self.write("cg/user/x/memory.stat", "anon 1000\nfile 5000\nshmem 3000\nactive_file 1500\ninactive_file 500\n")
        self.assertEqual(bulk.memory_headroom(self.base / "proc", self.base / "cg")[0], 1000 + 2000)
        self.write("cg/user/x/memory.stat", "anon 1000\nshmem 3000\n")  # no file field: nothing comes back
        self.assertEqual(bulk.memory_headroom(self.base / "proc", self.base / "cg")[0], 1000)

    def test_memory_headroom_v2_and_the_meminfo_fallback(self):
        self.write("proc/self/cgroup", "0::/user/x\n")
        self.write("cg/user/x/memory.max", "max\n")
        self.write("cg/user/x/memory.current", "1\n")
        self.write("cg/user/memory.max", "8192\n")
        self.write("cg/user/memory.current", "2048\n")
        self.assertEqual(bulk.memory_headroom(self.base / "proc", self.base / "cg")[0], 6144)
        self.write("cg/user/memory.max", "max\n")
        self.write("proc/meminfo", "MemTotal: 10 kB\nMemAvailable:       7 kB\n")
        self.assertEqual(bulk.memory_headroom(self.base / "proc", self.base / "cg"),
                         (7168, "/proc/meminfo MemAvailable"))

    def test_on_tmpfs(self):
        mounts = self.base / "mounts"
        mounts.write_text(f"/dev/vda / ext4 rw 0 0\ntmpfs {self.base} tmpfs rw 0 0\n"
                          f"/dev/vdb {self.base}/disk ext4 rw 0 0\n")
        (self.base / "disk").mkdir()
        self.assertTrue(bulk.on_tmpfs(self.base / "work/0580", mounts))  # not made yet: its existing ancestor
        self.assertFalse(bulk.on_tmpfs(self.base / "disk/w", mounts))
        self.assertFalse(bulk.on_tmpfs("/usr", mounts))

    def test_shortfall(self):
        import argparse

        args = argparse.Namespace(min_free=1 << 62, min_memory=0)
        self.assertIn("below --min-free", bulk.shortfall(args, [self.base / "not/yet"]))
        args = argparse.Namespace(min_free=0, min_memory=None)
        with mock.patch.object(bulk, "memory_headroom", return_value=(bulk.PEAK_RSS_BYTES - 1, "cg")), \
                mock.patch.object(bulk, "on_tmpfs", return_value=False):
            self.assertIn("memory headroom", bulk.shortfall(args, [self.base]))
        with mock.patch.object(bulk, "memory_headroom", return_value=(bulk.PEAK_RSS_BYTES, "cg")), \
                mock.patch.object(bulk, "on_tmpfs", return_value=False):
            self.assertIsNone(bulk.shortfall(args, [self.base]))
        with mock.patch.object(bulk, "memory_headroom", return_value=(bulk.PEAK_RSS_BYTES, "cg")), \
                mock.patch.object(bulk, "on_tmpfs", return_value=True):  # the WORK on tmpfs is memory too
            self.assertIn("memory headroom", bulk.shortfall(args, [self.base]))
        args = argparse.Namespace(min_free=0, min_memory=0)
        with mock.patch.object(bulk, "memory_headroom", return_value=(0, "cg")):
            self.assertIsNone(bulk.shortfall(args, [self.base]))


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
        argv = ["--host", str(self.host), "--work-root", str(self.root), "--summary", str(self.summary),
                "--min-free", "0", "--min-memory", "0", *extra]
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
        self.assertEqual(summary["counts"], {"ok": 2, "gates-failed": 1, "failed": 2, "timeout": 0,
                                             "kept-delivered": 0, "pending": 0})
        self.assertEqual(songs["0003"]["step"], "PC")
        self.assertEqual(songs["0003"]["error"],
                         "PortError: 0003 on st101: the stage cue lane for this series is not decoded (gap G4b)")
        self.assertEqual(songs["0004"]["error"], "compose cue_table: NoStageCues: unit_stage_commands at 12.5 s")
        self.assertEqual(songs["0002"]["error"], "gates failed: ['G-INSTALL']")
        self.assertEqual(songs["0001"]["pack"], {"path": str(self.root.resolve() / "0001/pack/a.sifasmv"),
                                                 "sha256": hashlib.sha256(b"pack").hexdigest(), "bytes": 4})
        causes = {group["cause"]: group["songs"] for group in summary["failureGroups"]}
        self.assertEqual(causes, {"P11: gates failed: ['G-INSTALL']": ["0002"],
                                  "PC: PortError: <song> on st101: the stage cue lane for this series is not "
                                  "decoded (gap G4b)": ["0003"],
                                  "P1: compose cue_table: NoStageCues: unit_stage_commands at <n> s": ["0004"]})
        # cleanup: packed songs keep KEEP only, failed songs FAILED_KEEP (and the logs); every intake is deleted
        intake = self.fake.parent / "data"
        for song in ("0001", "0002"):
            self.assertTrue((self.root / song / "pack/a.sifasmv").is_file())
            self.assertFalse((self.root / song / "cache").exists())
            self.assertFalse((intake / song).exists())
            self.assertTrue(songs[song]["pruned"])
        self.assertFalse((self.root / "0004/cache").exists())
        self.assertTrue((self.root / "0004/p1/compose/report.json").is_file())
        self.assertTrue((self.root / "0004/p1.log").is_file())
        self.assertTrue((self.root / "0004/timing.jsonl").is_file())
        self.assertFalse((intake / "0004").exists())
        self.assertTrue(songs["0004"]["pruned"])
        self.assertGreater(songs["0001"]["peakRssBytes"], 0)
        self.assertEqual(songs["0001"]["droppedTracks"], {"1": ["sensu_mode_root"]})
        self.assertNotIn("droppedTracks", songs["0002"])
        # one process per song, with the host and stage
        first = self.calls()
        self.assertEqual([call["song"] for call in first], ["0001", "0002", "0003", "0004", "1500"])
        self.assertEqual(first[2]["stage"], "st101")
        self.assertIn(str(self.host.resolve()), first[0]["args"])
        # resume: ok songs are skipped; the rest run again
        self.main("--inventory", str(self.inventory), "--keep-work")
        again = [call["song"] for call in self.calls()[len(first):]]
        self.assertEqual(again, ["0002", "0003", "0004"])
        self.assertTrue((self.root / "0004/cache/body1.unity3d").is_file())  # --keep-work: failed songs too
        self.assertTrue((intake / "0004").is_dir())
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

    def test_missing_or_same_size_corrupt_archive_is_rebuilt_and_never_used_as_neighbour(self):
        args = ["--songs", "0001", "--stage", "0001=st011"]
        self.assertEqual(self.main(*args)[0], 0)
        pack = self.root / "0001/pack/a.sifasmv"
        for count in (2, 3):
            if count == 2:
                pack.write_bytes(b"fake")
            else:
                pack.unlink()
            self.assertFalse(bulk.neighbour_packs(json.loads(self.summary.read_text()), "0002", "st011"))
            self.assertEqual(self.main(*args)[0], 0)
            self.assertEqual(len(self.calls()), count)
            self.assertEqual(pack.read_bytes(), b"pack")

    def test_changed_inputs_invalidate_rows_individually_and_exclude_old_neighbours(self):
        first = ["--songs", "0001", "--stage", "0001=st011"]
        second = ["--songs", "1500", "--stage", "1500=st011"]
        self.assertEqual(self.main(*first)[0], 0)
        self.assertEqual(self.main(*second)[0], 0)
        self.assertIn("--neighbour-pack", self.calls()[-1]["args"])
        self.host.write_text(json.dumps({"buildEpoch": 123}))
        self.assertEqual(self.main(*first)[0], 0)
        self.assertNotIn("--neighbour-pack", self.calls()[-1]["args"])
        self.assertEqual(self.main(*second)[0], 0)
        self.assertIn("--neighbour-pack", self.calls()[-1]["args"])
        self.fake.write_text(FAKE_PORT_SONG + "\n# new builder\n")
        self.assertEqual(self.main(*first)[0], 0)
        self.assertEqual(self.main(*first)[0], 0)
        self.assertEqual([c["song"] for c in self.calls()], ["0001", "1500", "0001", "1500", "0001"])
        command = self.calls()[-1]["args"]
        row = json.loads(self.summary.read_text())["songs"]["0001"]
        self.assertEqual(command[command.index("--bulk-inputs-sha256") + 1], row["buildSha256"])

    def test_same_size_replacement_of_source_archive_invalidates_resume(self):
        args = ["--songs", "0001", "--stage", "0001=st011"]
        media = self.host.with_name("music.awb")
        self.host.write_text(json.dumps({"musicAwb": str(media)}))
        for contents in (b"1111", b"1111", b"2222"):
            media.write_bytes(contents)
            self.assertEqual(self.main(*args)[0], 0)
        self.assertEqual(len(self.calls()), 2)

    def test_until_final_step_still_requires_passing_gates(self):
        rc, _ = self.main("--songs", "0002", "--stage", "0002=st011", "--until", "P11")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(self.summary.read_text())["songs"]["0002"]["status"], "gates-failed")

    def test_kept_delivered_songs_are_not_built_unless_included(self):
        self.assertEqual(sorted(bulk.KEPT_DELIVERED), ["0340", "0510", "0540", "0550"])
        stages = ["--stage", "0510=st011", "--stage", "0340=st011", "--stage", "0001=st011"]
        rc, out = self.main("--songs", "0510", "0001", "0340", *stages, "--dry-run")
        self.assertEqual(sorted(json.loads(out)["keptDelivered"]), ["0340", "0510"])
        rc, _ = self.main("--songs", "0510", "0001", "0340", *stages)
        self.assertEqual(rc, 0)  # kept-delivered counts as done
        self.assertEqual([call["song"] for call in self.calls()], ["0001"])
        summary = json.loads(self.summary.read_text())
        self.assertEqual(summary["songs"]["0510"], {"stage": "st011", "status": "kept-delivered",
                                                    "pack": "SIFAC-0510-Daring-R18c.sifasmv", "liveId": 93004,
                                                    "revision": "R18c"})
        self.assertEqual(summary["songs"]["0340"]["pack"], "R19-candidate.sifasmv")
        self.assertEqual(summary["counts"]["kept-delivered"], 2)
        self.assertEqual(summary["failureGroups"], [])
        rc, _ = self.main("--songs", "0510", *stages, "--include-kept")
        self.assertEqual(self.calls()[-1]["song"], "0510")  # --include-kept builds it like any song
        self.assertEqual(json.loads(self.summary.read_text())["songs"]["0510"]["status"], "ok")

    def test_g_install_gets_the_latest_ok_ports_of_the_same_stage(self):
        self.main("--inventory", str(self.inventory))
        calls = {call["song"]: call["args"] for call in self.calls()}

        def neighbours(args):
            return [args[index + 1] for index, item in enumerate(args) if item == "--neighbour-pack"]

        first = str(self.root.resolve() / "0001/pack/a.sifasmv")
        self.assertEqual(neighbours(calls["0001"]), [])  # the first port of st011
        self.assertEqual(neighbours(calls["0002"]), [first])
        self.assertEqual(neighbours(calls["0004"]), [first])  # 0002 failed its gates: never a neighbour
        self.assertEqual(neighbours(calls["1500"]), [])  # st101: its only earlier song (0003) failed
        songs = json.loads(self.summary.read_text())["songs"]
        self.assertEqual(songs["0002"]["neighbours"], [first])
        self.assertNotIn("neighbours", songs["0001"])

    def test_neighbour_packs_are_the_newest_ok_full_runs_on_the_stage_still_on_disk(self):
        folder = Path(self.temp.name)

        def row(name, end, status="ok", stage="st011", **extra):
            path = folder / f"{name}.sifasmv"
            path.write_bytes(b"p")
            return {"status": status, "stage": stage, "endUtc": end, "gates": {"pass": True},
                    "pack": {"path": str(path), "bytes": 1, "sha256": hashlib.sha256(b"p").hexdigest()}, **extra}

        summary = {"songs": {"0001": row("a", "2026-12-12T01:00:00Z"), "0002": row("b", "2026-12-12T03:00:00Z"),
                             "0003": row("c", "2026-12-12T02:00:00Z"), "0004": row("d", "2026-12-12T04:00:00Z"),
                             "0005": row("e", "2026-12-12T05:00:00Z", stage="st101"),
                             "0006": row("f", "2026-12-12T06:00:00Z", status="gates-failed"),
                             "0007": row("g", "2026-12-12T07:00:00Z", until="P7"),
                             "0008": {"status": "pending", "stage": "st011"}}}
        (folder / "d.sifasmv").unlink()  # pruned or deleted: skipped
        self.assertEqual(bulk.neighbour_packs(summary, "0009", "st011"),
                         [str(folder / "b.sifasmv"), str(folder / "c.sifasmv")])
        self.assertEqual(bulk.neighbour_packs(summary, "0002", "st011", limit=5),
                         [str(folder / "c.sifasmv"), str(folder / "a.sifasmv")])  # never the song itself
        self.assertEqual(bulk.neighbour_packs(summary, "0009", "st101"), [str(folder / "e.sifasmv")])
        self.assertEqual(bulk.neighbour_packs(summary, "0009", "st110"), [])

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

    def test_a_stored_take_song_failing_at_p9_is_grouped_under_stored_takes(self):
        rc, _ = self.main("--songs", "0006", "--stage", "0006=st011")
        self.assertEqual(rc, 1)
        summary = json.loads(self.summary.read_text())
        row = summary["songs"]["0006"]
        self.assertEqual((row["step"], row["takeStorage"]["used"]), ("P9", "stored"))
        self.assertEqual(row["cause"], f"P9: {bulk.STORED_TAKES}: ValueError: The independent camera objects do not "
                                       "match the selected stage template.")
        self.assertEqual(summary["failureGroups"][0]["songs"], ["0006"])
        self.assertTrue((self.root / "0006/p1/compose/report.json").is_file())

    def test_a_timeout_stops_the_whole_process_group(self):
        with mock.patch.object(bulk, "KILL_GRACE", 1):
            rc, _ = self.main("--songs", "0007", "--stage", "0007=st011", "--timeout", "2")
        self.assertEqual(rc, 1)
        row = json.loads(self.summary.read_text())["songs"]["0007"]
        self.assertEqual((row["status"], row["cause"]), ("timeout", "timeout"))
        pid = int(self.fake.with_name("grandchild.pid").read_text())
        stat = Path(f"/proc/{pid}/stat")
        state = stat.read_text().rsplit(")", 1)[1].split()[0] if stat.exists() else None
        self.assertIn(state, (None, "Z", "X"))  # gone (or a zombie of its new parent): not left running

    def test_the_run_stops_before_a_song_without_room(self):
        with mock.patch("sys.stderr"):
            rc, _ = self.main("--songs", "0001", "0002", "--stage", "0001=st011", "--stage", "0002=st011",
                              "--min-free", str(1 << 62))
        self.assertEqual(rc, 3)
        summary = json.loads(self.summary.read_text())
        self.assertEqual(summary["stopped"]["beforeSong"], "0001")
        self.assertIn("below --min-free", summary["stopped"]["reason"])
        self.assertEqual(summary["counts"]["pending"], 2)
        self.assertEqual(self.calls(), [])
        rc, _ = self.main("--songs", "0001", "--stage", "0001=st011")  # room again: continues, the stop is cleared
        self.assertEqual(rc, 0)
        self.assertNotIn("stopped", json.loads(self.summary.read_text()))

    def old_work(self, song):
        """A WORK left by a failed run under an older config (pruned to FAILED_KEEP), and its intake."""
        work = self.root / song
        (work / "steps").mkdir(parents=True)
        intake = self.fake.parent / "data" / song / song
        intake.mkdir(parents=True)
        (work / "config.json").write_text(json.dumps({"old": True, "inputs": {"p0": str(intake)}}))
        (work / "steps/P0.json").write_text("{}")
        (work / "p1.log").write_text("old compose log")
        return work, intake

    def test_a_work_under_another_config_is_started_fresh(self):
        work, intake = self.old_work("0008")
        rc, _ = self.main("--songs", "0008", "--stage", "0008=st011")
        self.assertEqual(rc, 0)
        self.assertEqual([call["song"] for call in self.calls()], ["0008", "0008"])  # refused, then run fresh
        row = json.loads(self.summary.read_text())["songs"]["0008"]
        self.assertEqual(row["status"], "ok")
        fresh = row["freshWork"]
        self.assertIn(bulk.STALE_CONFIG, fresh["reason"])
        self.assertEqual((fresh["previous"]["status"], fresh["previous"]["step"]), ("failed", "PC"))
        archive = Path(fresh["archive"])
        self.assertEqual(archive.parent, self.root.resolve() / "logs")
        self.assertIn('"old": true', (archive / "config.json").read_text())
        self.assertEqual((archive / "p1.log").read_text(), "old compose log")
        self.assertTrue((archive / "steps/P0.json").is_file())
        self.assertNotIn("old", (work / "config.json").read_text())
        log = (self.root / "logs/0008.log").read_text()
        self.assertEqual(log.count("==== "), 2)  # the old log section is kept
        self.assertIn(bulk.STALE_CONFIG, log)

    def test_a_pruned_failed_work_is_started_fresh_and_keep_work_moves_it_aside(self):
        rc, _ = self.main("--songs", "0004", "--stage", "0004=st011")
        self.assertEqual(rc, 1)
        first = json.loads(self.summary.read_text())["songs"]["0004"]
        self.assertTrue(first["pruned"])
        self.main("--songs", "0004", "--stage", "0004=st011")
        row = json.loads(self.summary.read_text())["songs"]["0004"]
        fresh = row["freshWork"]
        self.assertEqual(fresh["previous"], {key: first[key] for key in ("status", "step", "error", "endUtc")})
        self.assertTrue((Path(fresh["archive"]) / "p1/compose/report.json").is_file())
        self.assertEqual(len(self.calls()), 2)
        # --keep-work: the pruned WORK is renamed aside, not deleted; the failed WORK of that run is not pruned, so the
        # next run resumes it.
        self.main("--songs", "0004", "--stage", "0004=st011", "--keep-work")
        row = json.loads(self.summary.read_text())["songs"]["0004"]
        self.assertTrue((Path(row["freshWork"]["movedTo"]) / "p1/compose/report.json").is_file())
        self.assertNotIn("pruned", row)
        self.main("--songs", "0004", "--stage", "0004=st011", "--keep-work")
        self.assertNotIn("freshWork", json.loads(self.summary.read_text())["songs"]["0004"])
        work, intake = self.old_work("0008")
        self.main("--songs", "0008", "--stage", "0008=st011", "--keep-work")
        fresh = json.loads(self.summary.read_text())["songs"]["0008"]["freshWork"]
        self.assertTrue(Path(fresh["movedTo"]).name.startswith("0008.stale-"))
        self.assertIn('"old": true', (Path(fresh["movedTo"]) / "config.json").read_text())
        self.assertTrue(Path(fresh["intakeMovedTo"]).is_dir())
        self.assertTrue((work / "pack/a.sifasmv").is_file())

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
