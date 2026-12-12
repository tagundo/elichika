"""Tests of the context-aware lip calibration (sifac_lip_context) and its port_song wrapper (sifac_port_lips).

Synthetic tests only; the committed profile and pairs summary are checked for integrity and provenance.
"""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import sifac_lip_context as context  # noqa: E402
import sifac_port_lips as lips  # noqa: E402

FPS = context.FPS


def cue(frame, frames, shape, lead=1.0):
    return {"start": lead + frame / FPS, "duration": frames / FPS, "index": context.INDEX[shape],
            "sourceShape": shape, "sourceFrame": frame, "sourceDurationFrames": frames}


def profile(cells, selected="M2", weight=None):
    """A minimal profile: every target selected `selected` with the given cells {target: {level: rows}}."""
    targets = {}
    for target in context.TARGETS:
        if target == "weight":
            targets[target] = {"selectedByShape": weight or {}, "evaluation": {}, "pairs": {},
                               "cells": cells.get(target, {})}
        else:
            targets[target] = {"selected": selected, "evaluation": {}, "pairs": 0, "cells": cells.get(target, {})}
    return context.profile_document(targets, {"test": True})


class Contexts(unittest.TestCase):
    def test_relations(self):
        found = context.contexts([(0, 10, 1), (10, 20, 2), (20, 30, 3), (35, 40, 6), (100, 110, 7)])
        self.assertEqual([item["relPrev"] for item in found], ["none", "touch-diff", "touch-same", "gap-short",
                                                                "gap-long"])
        self.assertEqual([item["relNext"] for item in found], ["touch-diff", "touch-same", "gap-short", "gap-long",
                                                                "none"])
        # i (2) and i_small (3) play the same SIFAS clip: touch-same; prev/next only for near neighbours
        self.assertEqual((found[2]["prev"], found[2]["next"]), (2, 6))
        self.assertEqual((found[4]["prev"], found[3]["next"]), (0, 0))

    def test_level_keys(self):
        ctx = {"prev": 1, "shape": 6, "next": 7, "relPrev": "touch-diff", "relNext": "gap-short"}
        self.assertEqual(context.level_keys("start", 6, "mus", ctx),
                         [("L3", (6, 1, 6, "touch-diff")), ("L2", ("mus", 1, 6, "touch-diff")),
                          ("L1", ("mus", 6, "touch-diff")), ("L0", ("mus", 6))])
        self.assertEqual([level for level, _ in context.level_keys("weight", 6, "mus", ctx)], ["L3", "L2", "L0"])
        self.assertEqual(context.level_keys("easeOut", 6, "mus", ctx)[1], ("L2", ("mus", 6, 7, "gap-short")))

    def test_pools(self):
        self.assertEqual(context.pool_of(6), ("mus", False))
        self.assertEqual(context.pool_of(17), ("aqours", False))
        self.assertEqual(context.pool_of(21), ("aqours", True))
        with self.assertRaises(context.LipContextError):
            context.pool_of(30)

    def test_sign_test_and_selection(self):
        self.assertAlmostEqual(context._sign_p(10, 0), 2 / 1024)
        self.assertEqual(context._sign_p(0, 0), 1.)
        rows = []
        for song in range(8):
            for n in range(40):
                rows.append({"song": f"s{song}", "member": 6, "pool": "mus", "prev": 0, "shape": 1, "next": 0,
                             "relPrev": "gap-long", "relNext": "gap-long", "start": -3. + (n % 3 - 1) * .1,
                             "end": 0., "easeIn": .1, "easeOut": .1, "weight": 1., "stable": True})
        targets = context.fit(rows)
        self.assertNotEqual(targets["start"]["selected"], "plain")  # a consistent -3 frame shift is learned
        self.assertEqual(targets["end"]["selected"], "plain")  # nothing to learn: plain stays
        self.assertEqual(targets["weight"]["selectedByShape"], {"1": "plain"})


class Calibrate(unittest.TestCase):
    def test_plain_profile_keeps_the_cues(self):
        cues = [cue(0, 10, 1), cue(12, 10, 6)]
        out, receipt = context.calibrate(cues, profile({}, selected="plain"), chara=6, duration=60.)
        for before, after in zip(cues, out):
            self.assertAlmostEqual(after["start"], before["start"])
            self.assertAlmostEqual(after["duration"], before["duration"])
            self.assertEqual((after["weight"], after["easeIn"], after["easeOut"]), (1., 0., 0.))
        self.assertEqual(receipt["changed"].get("any", 0), 0)
        self.assertEqual(receipt["levels"]["start"], {"plain": 2})

    def test_crossfade_and_same_shape_cut(self):
        # every cue starts 4 frames early and ends 4 frames late (L0 cells): different shapes crossfade, same cut
        cells = {"start": {"L0": [["mus", shape, -4., 50, 9] for shape in range(1, 8)]},
                 "end": {"L0": [["mus", shape, 4., 50, 9] for shape in range(1, 8)]},
                 "easeIn": {"L0": [["mus", shape, .05, 50, 9] for shape in range(1, 8)]},
                 "easeOut": {"L0": [["mus", shape, .05, 50, 9] for shape in range(1, 8)]}}
        cues = [cue(100, 12, 1), cue(112, 12, 6), cue(124, 12, 2), cue(136, 12, 3)]
        out, receipt = context.calibrate(cues, profile(cells), chara=6, duration=60.)
        self.assertAlmostEqual(out[0]["start"], cues[0]["start"] - 4 / FPS)
        # a / o overlap by 8 frames, within half of either cue: a crossfade with ease-out = ease-in = overlap
        overlap = out[0]["start"] + out[0]["duration"] - out[1]["start"]
        self.assertAlmostEqual(overlap, 8 / FPS)
        self.assertAlmostEqual(out[0]["easeOut"], overlap)
        self.assertAlmostEqual(out[1]["easeIn"], overlap)
        # i and i_small are the same SIFAS clip: the earlier one ends where the later starts
        self.assertAlmostEqual(out[2]["start"] + out[2]["duration"], out[3]["start"])
        self.assertEqual(receipt["crossfades"], 2)
        for item in out:
            self.assertLessEqual(item["easeIn"] + item["easeOut"], item["duration"] + 1e-9)
        starts = [item["start"] for item in out]
        self.assertEqual(starts, sorted(starts))
        # no third clip ever plays: each cue ends before the one after the next starts
        for a, c in zip(out, out[2:]):
            self.assertLessEqual(a["start"] + a["duration"], c["start"] + 1e-9)

    def test_weight_only_for_selected_shapes(self):
        cells = {"weight": {"L0": [["mus", 6, .8, 50, 9]]}}
        out, _ = context.calibrate([cue(0, 10, 1), cue(30, 10, 6)],
                                   profile(cells, selected="plain", weight={"1": "plain", "6": "M0"}), chara=6,
                                   duration=60.)
        self.assertEqual([item["weight"] for item in out], [1., .8])

    def test_soundtrack_clip(self):
        cells = {"end": {"L0": [["mus", 1, 30., 50, 9]]}}
        out, _ = context.calibrate([cue(0, 10, 1, lead=0.)], profile(cells), chara=6, duration=.3)
        self.assertAlmostEqual(out[0]["start"] + out[0]["duration"], .3)


class Profiles(unittest.TestCase):
    def test_load_checks_sha_and_rule(self):
        document = profile({})
        with mock.patch("builtins.open", mock.mock_open(read_data=json.dumps(document))):
            self.assertEqual(context.load_profile("p.json")["sha256"], document["sha256"])
        tampered = {**document, "inputs": {"other": 1}}
        with mock.patch("builtins.open", mock.mock_open(read_data=json.dumps(tampered))), \
                self.assertRaisesRegex(context.LipContextError, "sha256"):
            context.load_profile("p.json")
        old = {**document, "rule": "older"}
        body = {key: value for key, value in old.items() if key != "sha256"}
        old["sha256"] = context.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with mock.patch("builtins.open", mock.mock_open(read_data=json.dumps(old))), \
                self.assertRaisesRegex(context.LipContextError, "another rule"):
            context.load_profile("p.json")

    def test_committed_profile_and_pairs(self):
        document = context.load_profile(lips.PROFILE)
        self.assertEqual(document["constants"]["phonemeLeadMs"], 180)
        self.assertEqual({target: document["targets"][target].get("selected") for target in
                          ("start", "end", "easeIn", "easeOut")}, {"start": "M2", "end": "M2", "easeIn": "M2",
                                                                    "easeOut": "M2"})
        pairs = json.loads((lips.PROFILE.parent / "sifac_lip_context_pairs.json").read_text())
        self.assertEqual(len(pairs["songs"]), 60)
        self.assertEqual(document["inputs"]["pairsSummarySha256"],
                         context.sha256((lips.PROFILE.parent / "sifac_lip_context_pairs.json").read_bytes())
                         .hexdigest())
        for song in pairs["songs"]:
            self.assertRegex(song["lyricsSha256"], r"\A[0-9a-f]{64}\Z")
            self.assertRegex(song["stockSha256"], r"\A[0-9a-f]{64}\Z")
        for key in ("masterdataSha256", "assetCatalogSha256", "inventorySha256"):
            self.assertRegex(pairs["inputs"][key], r"\A[0-9a-f]{64}\Z")


class PortLips(unittest.TestCase):
    def test_enabled(self):
        self.assertTrue(lips.enabled({}))
        self.assertFalse(lips.enabled({"lipContext": False}))
        with self.assertRaises(lips.LipsError):
            lips.enabled({"lipContext": "no"})

    def test_calibration_failure_falls_back_to_plain(self):
        plain = [cue(0, 10, 1)]
        with mock.patch.object(lips, "plain_cues", return_value=plain), \
                mock.patch.dict(sys.modules, {"webtools": mock.MagicMock(), "webtools.core": mock.MagicMock(),
                                              "webtools.core.sifac_native_lips": mock.MagicMock()}), \
                mock.patch.object(context, "calibrate", side_effect=context.LipContextError("boom")):
            cues, receipt = lips.slot_cues(b"", chara=6, audio_lead=0, duration=10., profile={"sha256": "x"})
        self.assertIs(cues, plain)
        self.assertIn("boom", receipt["fallback"])

    def test_ledger_rows(self):
        recorded = {"slots": [
            {"slot": 1, "chara": 21, "cues": [], "receipt": {"pool": "aqours", "standInPool": True,
                                                            "profileSha256": "ab" * 32, "changed": {"any": 5},
                                                            "cues": 9, "crossfades": 2, "phonemeLeadMs": 180}},
            {"slot": 2, "chara": 6, "cues": [], "receipt": {"fallback": "binding: ValueError: x", "chara": 6}}]}
        rows, records = lips.ledger_rows("0690", recorded)
        self.assertEqual(records, ["song:0690/lips/slot1", "song:0690/lips/slot2"])
        self.assertTrue(all(row["state"] == "approximated" for row in rows))
        self.assertIn("stand-in", rows[0]["reason"])
        self.assertIn("Plain source cues", rows[1]["reason"])


if __name__ == "__main__":
    unittest.main()
