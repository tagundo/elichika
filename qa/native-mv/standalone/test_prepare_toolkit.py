import re
import shutil
import subprocess
from textwrap import dedent, indent
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from prepare_toolkit import (DECK_GATE, DECK_HELPER_ANCHOR, DECK_PLAY_WAIT, DECK_TYPE_ANCHOR, DECK_TYPE_HELPER,
                             HOME_READY, HOME_STOP, REPO, registered_focus, standalone_observer)


class RegisteredToolkitHandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ordinary = (REPO / "qa-mv/mv_export_focus.py").read_text(encoding="utf-8")
        patched = registered_focus(cls.ordinary)
        begin = patched.index(DECK_GATE)
        end = patched.index("        # On Home only modal popups count", begin)
        selector = indent(dedent(patched[begin:end]), " " * 8)
        cls.attempt = "def attempt():\n    for _ in (0,):\n" + selector

    def run_deck(self, *, selected_live, original, now=1, entered=None, deck_type=1, nodes=(), confirm_popup=None):
        target = 93000
        choose, sleep = Mock(return_value=True), Mock()
        result = {"mv_selection": {}}
        tab = {"deckType": deck_type, "liveMasterId": target, "toggle": {"isOn": original},
               "target": {"path": "Original", "visible": True, "hit": {"hittable": True}}}
        scope = {"TARGET": target, "deck_live": selected_live,
                 "mv": {"liveMasterId": selected_live, "deckTabGroups": [{"tabs": [tab]}]},
                 "state": {} if entered is None else {"registered_deck_entered": entered},
                 "tree": {"nodes": list(nodes)}, "deck": {}, "re": re,
                 "confirm_popup": confirm_popup or Mock(return_value=False),
                 "time": SimpleNamespace(sleep=sleep, monotonic=lambda: now),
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
        choose.assert_called_once_with({"nodes": []}, ["^PlayButton$"], "start-mv")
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
        choose.assert_called_once_with({"nodes": []}, ["^Original$"], "select-original-deck")
        run.assert_not_called()

    def test_ordinary_export_wait_and_stock_home_probe_are_preserved(self):
        self.assertIn(DECK_PLAY_WAIT, self.ordinary)
        self.assertIn(HOME_READY + HOME_STOP, registered_focus(self.ordinary, stop_at_home=True))

    def test_unreadable_deck_type_has_a_bounded_safe_failure(self):
        returned, choose, sleep, run, _, _ = self.run_deck(selected_live=93000, original=True, deck_type=None,
                                                        now=76, entered=1)
        self.assertEqual(returned["status"], "BLOCKED_BEFORE_MV")
        evidence = returned["registered_deck"]
        self.assertTrue(evidence["rootMatches"])
        self.assertEqual((evidence["originalTabs"], evidence["undecodedTabs"], evidence["waitSeconds"]), (0, 1, 75))
        self.assertFalse(evidence["originalControlPresent"])
        self.assertFalse(evidence["originalControlHittable"])
        choose.assert_not_called()
        sleep.assert_not_called()
        run.assert_not_called()

    def test_popup_controls_run_before_selecting_original_or_playing(self):
        ok = {"path": "EntryPoint/PopupView/LiveDownloadPopup/OK", "visible": True}
        deck_start = {"path": "EntryPoint/LiveMvDeckSelect/PlayButton/Text", "visible": True, "text": "Start"}
        popup_start = {"path": "EntryPoint/PopupView/SomeOtherView/PlayButton", "visible": True, "text": "Start"}
        for original in (False, True):
            with self.subTest(original=original):
                confirm = Mock(return_value=True)
                _, choose, sleep, run, result, _ = self.run_deck(selected_live=93000, original=original,
                    nodes=[ok, deck_start, popup_start], confirm_popup=confirm)
                confirm.assert_called_once_with({"nodes": [ok]})
                choose.assert_not_called()
                run.assert_not_called()
                sleep.assert_called_once_with(4)
                self.assertEqual(result["registered_deck"]["popupConfirms"], 1)

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the observer helper")
    def test_observer_reads_nullable_enum_backing(self):
        source = (DECK_HELPER_ANCHOR + "\nreturn " + DECK_TYPE_ANCHOR + ";\n}\n").encode()
        patched = standalone_observer(source).decode()
        self.assertIn(DECK_TYPE_HELPER, patched)
        self.assertNotIn(DECK_TYPE_ANCHOR, patched)
        mock_fields = """
const assert = require('node:assert/strict');
function wrapper(values) { return {field: name => ({value: values[name]})}; }
function mvReadField(object, name) { return object ? object.field(name).value : null; }
function mvBacking(object, name) { return mvReadField(object, '<' + name + '>k__BackingField'); }
function numericField(object, name) {
  const value = mvReadField(object, name);
  return typeof value === 'number' ? value : mvReadField(value, 'value__');
}
function tab(has_value, value) {
  return wrapper({'<LiveMvDeckType>k__BackingField': wrapper({has_value, value})});
}
"""
        script = mock_fields + patched + """
assert.equal(standaloneDeckType(tab(true, wrapper({value__: 1}))), 1);
assert.equal(standaloneDeckType(tab(true, wrapper({value__: 2}))), 2);
assert.equal(standaloneDeckType(tab(false, wrapper({value__: 1}))), null);
assert.equal(standaloneDeckType(tab(true, 1)), 1);
assert.equal(standaloneDeckType(tab(true, null)), null);
"""
        subprocess.run(["node"], input=script, text=True, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
