"""Check gaze and lid composition at the exact timeline times."""

import unittest
from itertools import pairwise

from sifac_gaze_lids import protect, sample


class GazeTests(unittest.TestCase):
    def setUp(self):
        self.look = {
            "start": 1.0,
            "stop": 5.0,
            "target": 3,
            "weightForDirection": 0.72,
            "timing": {"easeIn": 0.5, "easeOut": 0.25},
            "mixInCurve": [[0.0, 0.0], [0.5, 0.8], [1.0, 1.0]],
            "mixOutCurve": [[0.0, 1.0], [1.0, 0.0]],
        }
        self.close = {
            "start": 2.0,
            "stop": 4.0,
            "weight": 1.0,
            "index": 5,
            "curve": [[0.0, 0.0], [0.25, 1.0], [0.75, 1.0], [1.0, 0.0]],
        }

    def test_smiling_close_preserves_target_eases_and_original_expressions(self):
        (cue,) = protect([self.close], [self.look])
        self.assertEqual(cue["timing"], {"easeIn": 0.0, "easeOut": 0.25, "blendIn": 4.0})
        self.assertEqual(cue["mixOutCurve"], self.look["mixOutCurve"])
        self.assertEqual((cue["target"], cue["weightForDirection"]), (3, 0.72))
        self.assertEqual(self.look["timing"]["easeIn"], 0.5)
        self.assertEqual(
            [sample(cue["mixInCurve"], x) for x in (0.0625, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 1.0)],
            [0.8, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 1.0],
        )

    def test_closure_straddles_an_incoming_and_outgoing_gaze_transition(self):
        close = {**self.close, "start": 0.0, "stop": 3.0, "index": 1}
        look = {**self.look, "timing": {"blendIn": 0.5, "blendOut": 0.2}}
        (cue,) = protect([close, self.close], [look])
        self.assertEqual(cue["timing"]["blendOut"], 0.2)
        self.assertEqual(sample(cue["mixInCurve"], 0.125), 0.0)
        self.assertEqual(sample(cue["mixInCurve"], 0.5), 0.0)
        self.assertEqual(sample(cue["mixInCurve"], 0.875), 1.0)
        self.assertTrue(all(a[0] < b[0] for a, b in pairwise(cue["mixInCurve"])))

    def test_no_gaze_change_for_winks_partial_lids_or_disjoint_clips(self):
        cues = [
            {**self.close, **settings}
            for settings in (
                {"weight": 0.8},
                {"index": 12},
                {"index": 13},
                {"start": 6.0, "stop": 7.0},
                {"curve": [[0.0, 0.0], [0.5, 0.75], [1.0, 0.0]]},
            )
        ]
        self.assertEqual(protect(cues, [self.look]), [self.look])
