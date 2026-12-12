"""Regression checks for the three slot projections and exact-clock retargeting."""
import os
import sqlite3
import unittest

import sifac_exact_clock as clock
import sifac_port_slots as plan
from sifac_port_formation import projected_formation, template_mapping


class Clock(unittest.TestCase):
    def test_restore_dense_times_without_changing_values(self):
        exact = [(i / 60, (0., 0., 0.)) for i in range(6454)]
        keys = [(float("%.9g" % t), (i,)) for i, (t, _) in enumerate(exact)]
        parsed = {"sample_rate": 60, "stop": keys[-1][0], "pos": {"Move": keys}, "rot": {}}
        self.assertNotEqual(keys[6452][0], exact[6452][0])
        self.assertEqual(clock.align(parsed, exact)["pos"]["Move"][6452], (6452 / 60, (6452,)))

    def test_refuse_missing_shifted_or_reordered_keys(self):
        src = [(0., ()), (1 / 60, ())]
        for bad in [[(0., ())], [(0., ()), (.01, ())], list(reversed(src))]:
            with self.assertRaises(ValueError):
                clock.align({"sample_rate": 60, "stop": float("%.9g" % (1 / 60)), "pos": {"Move": bad},
                             "rot": {}}, src)


class Projection(unittest.TestCase):
    def test_paths_have_exact_slot_boundaries(self):
        for count in (6, 7, 11):
            self.assertFalse(plan.unused(f"/MemberMotion/Member{count}", count))
            self.assertTrue(plan.unused(f"/EntryPoint/Live/Members/Member{count+1}/Model", count))
            self.assertTrue(plan.unused("/MemberIK/InteractiveIK/InteractiveIKEffector1", count))
            self.assertFalse(plan.unused("/MemberEffect/Expert/MemberRimLight", count))

    def test_classify_removed_tracks_without_approving_unknown_donors(self):
        from sifac_port_rows import donor_rows
        tracks = [("/Member8/Cheek", "Cheek", 0, 2), ("/Unknown", "Light", 0, 1)]
        rows = donor_rows(tracks, projected=["/Member8/Cheek"])
        self.assertEqual([row["decision"] for row in rows], ["strip", "undecided"])
        self.assertTrue(plan.unused("/MemberScale/Member1", 11))

    def test_refuse_different_cast_or_unpinned_bytes(self):
        for song, (slots, _) in plan.CASTS.items():
            with self.assertRaisesRegex(ValueError, "cast"):
                plan.prepare(b"", song, slots[::-1])
            with self.assertRaisesRegex(ValueError, "stock timeline"):
                plan.prepare(b"", song, slots)

    @unittest.skipUnless(os.environ.get("SIFAC_TEST_STOCK_MASTERDATA"), "GL masterdata required")
    def test_projected_decks(self):
        from contextlib import closing

        with closing(sqlite3.connect("file:" + os.environ["SIFAC_TEST_STOCK_MASTERDATA"] + "?mode=ro", uri=True)) as db:
            for song, (slots, (live, _, asset, _)) in plan.CASTS.items():
                template = {"projection": song, "liveId": live, "assetId": asset}
                _, rows = template_mapping(db, live)
                x = ([-5, -4, -3, -2, .01, 1, 2, 3, 4, -1, -.5] if song == "1380" else
                     [i - (len(slots) - 1) / 2 for i in range(len(slots))])
                result = projected_formation(db, template, slots, x, rows)
                self.assertEqual(result["centreSlots"], {"0280": [3, 4], "0330": [4], "1380": [5]}[song])
                self.assertEqual([r["card_position"] for r in result["rows"]], list(range(1, len(slots) + 1)))
                self.assertTrue(all(r["x_2d"] * x[i] >= 0 for i, r in enumerate(result["rows"])))
