import re
from textwrap import dedent, indent
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from prepare_toolkit import DECK_GATE, DECK_PLAY_WAIT, HOME_READY, HOME_STOP, REPO, registered_focus


class RegisteredToolkitHandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ordinary = (REPO / "qa-mv/mv_export_focus.py").read_text(encoding="utf-8")
        patched = registered_focus(cls.ordinary)
        begin = patched.index(DECK_GATE)
        end = patched.index("        # On Home only modal popups count", begin)
        selector = indent(dedent(patched[begin:end]), " " * 8)
        cls.attempt = "def attempt():\n    for _ in (0,):\n" + selector

    def run_deck(self, *, selected_live, original):
        target = 93000
        choose, sleep = Mock(return_value=True), Mock()
        result = {"mv_selection": {}}
        tab = {"deckType": 1, "liveMasterId": target, "toggle": {"isOn": original},
               "target": {"path": "Original", "visible": True, "hit": {"hittable": True}}}
        scope = {"TARGET": target, "deck_live": selected_live, "mv": {"deckTabGroups": [{"tabs": [tab]}]},
                 "tree": {}, "deck": {}, "re": re, "time": SimpleNamespace(sleep=sleep, monotonic=lambda: 1),
                 "started": 0, "choose": choose, "result": result, "mv_clock": {}, "write_json": Mock(),
                 "rpc": Mock(), "release_observers": Mock(), "lifetime_check": Mock(),
                 "identity": {}, "save": Mock(), "sh": Mock(), "package": "com.klab.lovelive.allstars.global"}
        exec(self.attempt, scope)
        with patch("registered_replay.run_registered", return_value="registered") as run:
            returned = scope["attempt"]()
            return returned, choose, sleep, run, result, scope["rpc"]

    def test_exact_original_tap_hands_off_without_waiting_or_seeking(self):
        returned, choose, sleep, run, result, rpc = self.run_deck(selected_live=93000, original=True)
        self.assertEqual(returned, "registered")
        choose.assert_called_once_with({}, ["^PlayButton$"], "start-mv")
        self.assertTrue(result["mv_selection"]["deck"]["originalDeck"])
        self.assertTrue(result["mv_selection"]["deck"]["verified"])
        run.assert_called_once()
        sleep.assert_not_called()
        rpc.assert_not_called()

    def test_other_live_or_unselected_original_never_enters_playback(self):
        _, choose, _, run, _, _ = self.run_deck(selected_live=93001, original=True)
        choose.assert_not_called()
        run.assert_not_called()
        _, choose, _, run, _, _ = self.run_deck(selected_live=93000, original=False)
        choose.assert_called_once_with({}, ["^Original$"], "select-original-deck")
        run.assert_not_called()

    def test_ordinary_export_wait_and_stock_home_probe_are_preserved(self):
        self.assertIn(DECK_PLAY_WAIT, self.ordinary)
        self.assertIn(HOME_READY + HOME_STOP, registered_focus(self.ordinary, stop_at_home=True))


if __name__ == "__main__":
    unittest.main()
