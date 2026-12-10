"""Offline checks for same_member_watch.py with a fake clock, fake device and fake observer (no device needed)."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import same_member_watch as watch  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
DUP = {"1": [1, 100011001], "2": [1, 100011001], "3": [3, 100031001]}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def time(self):
        return 1_800_000_000 + self.now


class Device:
    def adb(self, *args, raw=False, timeout=None):
        return PNG


def members(slots):
    return [{"memberId": m, "suitId": s, "formationPosition": int(p)} for p, (m, s) in slots.items()]


class Agent:
    def __init__(self, clock, load_at, play=True):
        self.clock, self.load_at, self.play, self.calls = clock, load_at, play, []
        self.exports_sync = self

    def registeredmv(self, *args):
        self.calls.append("registeredmv")
        elapsed = self.clock.now - 1000.0
        if elapsed < 5:
            return {"scene": "LiveMvDeckSelect", "entry": {"loadingBusy": True}}
        if self.load_at is None or elapsed < self.load_at:
            return {"scene": "LiveMv", "entry": {"loadingBusy": True, "loadingShown": True}}
        seconds = elapsed - self.load_at if self.play else 0.0
        return {"scene": "LiveMv", "entry": {}, "seconds": seconds, "musicPlaying": self.play, "musicMs": int(seconds * 1000),
                "members": members(DUP), "boundMembers": [{"memberId": 1, "suitId": 100011001}]}

    def snapshot(self, options):
        return {"nodes": [{"name": "ButtonPositiveM", "path": "EntryPoint/PopupView/DialogView/ButtonPositiveM",
                           "text": "OK", "visible": True, "active": True}]}

    def samemembermaterials(self):
        return {"scene": "LiveMv", "members": [{"slot": 1, "materials": [11, 12]}, {"slot": 2, "materials": [11, 13]},
                                               {"slot": 3, "materials": [21]}]}

    def samememberexceptions(self):
        return {"total": 1, "byType": {"System.ArgumentException": 1}, "events": []}

    def registeredexceptiontrace(self):
        return None


def shell(pid="4242"):
    def sh(command, timeout=40):
        if command.startswith("pidof"):
            return pid
        if command.startswith("logcat"):
            return ("1800000010.100  4242  4300 E Unity   : ArgumentException: An item with the same key has already been added\n"
                    "1800000010.200  4242  4300 I SIFAS-Material: Material isolation: bound (3)\n"
                    "1800000010.300  999  999 I ActivityManager: unrelated\n")
        if command.startswith("cat"):
            return "Material isolation: bound (3)"
        return ""
    return sh


class WatchTest(unittest.TestCase):
    def run_scenario(self, load_at, play=True, pid="4242"):
        clock = Clock()
        watch.time = clock
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        out = Path(directory.name)
        log = out / "server.log"
        log.write_text("old line\n", encoding="utf-8")
        offset = log.stat().st_size
        log.write_text('old line\n[GIN] 2026/12/10 - 01:00:00 | 500 |  1ms | 127.0.0.1 | POST "/liveMv/start?p=a"\n'
                       "mv deck stored\n", encoding="utf-8")
        os.environ.update(SAME_MEMBER_OUT=str(out / "same"), REGISTERED_STANDALONE_METRICS=str(out / "metrics.json"),
                          SAME_MEMBER_SCENARIO=json.dumps({"name": "susume-dup", "liveId": 93002, "deckType": 2,
                                                           "expectedDeck": DUP}))
        agent = Agent(clock, load_at, play)
        saved, released, confirmed = [], [], []
        context = dict(agent=lambda: agent, rpc=lambda fn, timeout: fn(), release_observers=lambda: released.append(1),
                       identity={"pid": 4242}, result={"status": "RUNNING", "registered_deck": {"originalSelected": True}},
                       save=lambda: saved.append(1), sh=shell(pid), package=watch.PACKAGE, device=Device(),
                       entry_marker={"path": log, "offset": offset, "deviceEpoch": 1_800_000_000},
                       deck_tree={"screen": {"scene": "LiveMvDeckSelect"}, "features": {"mv": {
                           "liveMasterId": 93002, "deckCells": [
                               {"active": True, "formationPosition": 1, "memberId": 1, "suitId": 100011001},
                               {"active": True, "formationPosition": 2, "memberId": 1, "suitId": 100011001},
                               {"active": True, "formationPosition": 3, "memberId": 3, "suitId": 100031001}]}}},
                       confirm_popup=lambda tree: confirmed.append(tree) or True)
        result = watch.run_same_member(context)
        record = json.loads((out / "same" / "same-member-result.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, [1])
        self.assertEqual(released, [1])
        return result, record, out, confirmed

    def test_loaded(self):
        result, record, out, _ = self.run_scenario(load_at=40)
        self.assertEqual(record["outcome"], "LOADED_AND_PLAYING")
        self.assertEqual(result["status"], watch.VERIFIED)
        self.assertTrue(record["deckAtPlay"]["matchesExpected"])
        self.assertTrue(record["directorMatchesExpected"])
        self.assertEqual(record["materialsPlayingShared"], ["11"])
        self.assertEqual(record["serverLog"]["requests"], {"POST /liveMv/start 500": 1})
        self.assertEqual(record["logcat"]["gameLines"], 2)
        self.assertEqual(len(record["logcat"]["afterPlayHighlights"]), 2)
        self.assertTrue(any(shot["label"] == "playing-25s" for shot in record["screenshots"]))
        self.assertEqual(json.loads((out / "metrics.json").read_text())["outcome"], "LOADED_AND_PLAYING")

    def test_timeout(self):
        result, record, _, confirmed = self.run_scenario(load_at=None)
        self.assertEqual(record["outcome"], "LOAD_TIMEOUT")
        self.assertEqual(result["status"], "REGISTERED_STANDALONE_FAILED")
        self.assertEqual(len(confirmed), 3)
        self.assertGreaterEqual(record["steps"][-1]["t"], watch.LOAD_TIMEOUT_SECONDS)
        self.assertIn("materialsAtTimeout", record)
        self.assertTrue(record["loadingTexts"])

    def test_stalled(self):
        _, record, _, _ = self.run_scenario(load_at=40, play=False)
        self.assertEqual(record["outcome"], "LOAD_TIMEOUT")

    def test_process_died(self):
        clock = Clock()
        watch.time = clock
        _, record, _, _ = self.run_scenario(load_at=None, pid="")
        self.assertEqual(record["outcome"], "LOAD_TIMEOUT")

    def test_scenario_tab(self):
        os.environ["SAME_MEMBER_SCENARIO"] = json.dumps({"deckType": 2})
        mv = {"deckTabGroups": [{"tabs": [{"deckType": 1, "liveMasterId": 93002, "index": 0},
                                          {"deckType": 2, "liveMasterId": 93002, "index": 1}]}]}
        self.assertEqual(watch.scenario_tab(mv, 93002)["index"], 1)
        self.assertIsNone(watch.scenario_tab(mv, 10015))

    def test_deck_matching(self):
        cells = {"1": [{"memberId": 1, "suitId": 100011001}], "2": [{"memberId": 1, "suitId": 100011001}],
                 "3": [{"memberId": 3, "suitId": 100031001}]}
        self.assertTrue(watch.deck_matches(cells, DUP))
        self.assertFalse(watch.deck_matches(cells, {"1": [4, 100041001], "2": [1, 100011001], "3": [3, 100031001]}))
        self.assertFalse(watch.bound_matches(members(DUP)[:2], DUP))


if __name__ == "__main__":
    unittest.main()
