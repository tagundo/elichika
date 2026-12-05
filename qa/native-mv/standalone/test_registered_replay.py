import unittest

from registered_replay import Playback, original_tab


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
