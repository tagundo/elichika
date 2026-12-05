import unittest

from registered_replay import Playback, StageTransformWitness, original_tab


TARGET = {"timeline": "test-timeline", "stage": "test-stage", "stageModel": "test-model",
          "member": 9, "suit": 400092002, "duration": 110.7}


def sample(second, **changes):
    member = {"memberId": TARGET["member"], "suitId": TARGET["suit"]}
    return {**TARGET, "scene": "LiveMvCore", "stageLoaded": True, "members": [member], "boundMembers": [member],
            "musicPlaying": True, "seconds": second, "musicMs": round(second * 1000), "frame": round(second * 30),
            "director": 456, **changes}


class RegisteredReplayTest(unittest.TestCase):
    def test_natural_end_with_same_director_and_music_clock(self):
        playback = Playback(TARGET)
        for second in range(111):
            playback.observe(sample(second), second)
        playback.observe({"scene": "LiveMvDeckSelect"}, 111)
        self.assertEqual(playback.metrics()["lastAudioMs"], 110000)
        self.assertIsNone(playback.stage_transform)

    def test_samples_the_same_stage_transform_at_both_source_holds(self):
        playback = Playback({**TARGET, "stageTransform": True})
        for second in range(111):
            floor = {"instanceId": -20, "z": 4.237485885620117 if 3 <= second < 48 else 0.0}
            playback.observe(sample(second, stageFloor=floor), second)
        playback.observe({"scene": "LiveMvDeckSelect"}, 111)
        self.assertTrue(playback.metrics()["naturalFinish"])
        witness = playback.stage_transform.metrics()
        self.assertTrue(witness["verified"])
        self.assertEqual(witness["boundarySeconds"], {"beforeFirstHold": 2, "afterFirstHold": 3,
                                                     "beforeSecondHold": 47, "afterSecondHold": 49})

    def test_rejects_unobserved_static_or_replaced_stage_transform(self):
        for variant in ("missed", "static", "replaced"):
            with self.subTest(variant=variant):
                witness = StageTransformWitness()
                for index, (seconds, expected) in enumerate(((2.0, 0), (2.7, 4.237485885620117),
                                                              (47.5, 4.237485885620117), (48.3, 0))):
                    if variant == "missed" and index == 0:
                        continue
                    position = 0 if variant == "static" else expected
                    instance = index + 1 if variant == "replaced" else 1
                    witness.observe({"seconds": seconds, "stageFloor": {"instanceId": instance, "z": position}})
                self.assertFalse(witness.metrics()["verified"])

    def test_rejects_replacement_identity_or_divergent_music_clock(self):
        for change in ({"timeline": "stock"}, {"stageLoaded": False}, {"stageModel": "stock-model"},
                       {"musicMs": 9000}, {"boundMembers": []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                Playback(TARGET).observe(sample(1, **change), 1)

    def test_rejects_premature_return_and_timeline_jump(self):
        playback = Playback(TARGET)
        playback.observe(sample(1), 1)
        with self.assertRaisesRegex(ValueError, "jumped"):
            playback.observe(sample(95), 2)
        with self.assertRaisesRegex(ValueError, "before the end"):
            playback.observe({"scene": "LiveMvDeckSelect"}, 3)

    def test_selects_only_the_live_original_tab(self):
        original = {"deckType": 1, "liveMasterId": 93000, "toggle": {"isOn": False},
                    "target": {"path": "target/Original", "visible": True, "hit": {"hittable": True}}}
        custom = {"deckType": 2, "liveMasterId": 93000, "toggle": {"isOn": True}}
        mv = {"deckTabGroups": [{"tabs": [custom, original]}]}
        self.assertEqual(original_tab(mv, 93000), (False, "target/Original"))
        original["toggle"]["isOn"] = True
        self.assertEqual(original_tab(mv, 93000), (True, None))
        self.assertEqual(original_tab(mv, 93001), (None, None))


if __name__ == "__main__":
    unittest.main()
