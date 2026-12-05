import re
import shutil
import subprocess
from textwrap import dedent, indent
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from prepare_toolkit import (DECK_GATE, DECK_HELPER_ANCHOR, DECK_PLAY_WAIT, DECK_TARGET_ANCHOR, DECK_TYPE_ANCHOR,
                             DECK_TYPE_HELPER, HOME_READY, HOME_STOP, REPO, registered_focus, standalone_observer)


class RegisteredToolkitHandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ordinary = (REPO / "qa-mv/mv_export_focus.py").read_text(encoding="utf-8")
        patched = registered_focus(cls.ordinary)
        begin = patched.index(DECK_GATE)
        end = patched.index("        # On Home only modal popups count", begin)
        selector = indent(dedent(patched[begin:end]), " " * 8)
        cls.attempt = "def attempt():\n    for _ in (0,):\n" + selector

    def run_deck(self, *, selected_live, original, now=1, entered=None, deck_type=1, nodes=(), confirm_popup=None,
                 first=None, second=None, tap=None, clickable=True):
        target = 93000
        choose, sleep = Mock(return_value=True), Mock()
        result = {"mv_selection": {}}
        tab = {"deckType": deck_type, "liveMasterId": target, "toggle": {"isOn": original},
               "target": {"path": "Original", "visible": True, "nativeClickable": clickable, "nativeSubmitHeld": False,
                          "hit": {"hittable": True}}}
        mv = first["features"]["mv"] if first else {"liveMasterId": selected_live, "deckTabGroups": [{"tabs": [tab]}]}
        scope = {"TARGET": target, "deck_live": selected_live, "mv": mv,
                 "state": {} if entered is None else {"registered_deck_entered": entered},
                 "tree": first or {"nodes": list(nodes)}, "deck": {}, "re": re,
                 "confirm_popup": confirm_popup or Mock(return_value=False),
                 "time": SimpleNamespace(sleep=sleep, monotonic=lambda: now),
                 "started": 0, "choose": choose, "result": result, "mv_clock": {}, "write_json": Mock(),
                 "tap": tap or Mock(), "rpc": Mock(return_value=second), "release_observers": Mock(), "lifetime_check": Mock(),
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

    def test_unreadable_or_false_native_clickable_blocks_tab_taps(self):
        for clickable in (None, False):
            with self.subTest(clickable=clickable):
                _, choose, _, run, result, _ = self.run_deck(selected_live=93000, original=False, clickable=clickable)
                choose.assert_not_called()
                run.assert_not_called()
                self.assertIs(result["registered_deck"]["originalNativeClickable"], clickable)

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

    def test_interior_tap_requires_same_native_tab_in_fresh_unobscured_frames(self):
        def observed(frame, *, button="42", modal=False):
            tab = {"deckType": 1, "liveMasterId": 93000, "index": 0, "toggle": {"isOn": False},
                   "interiorHit": {"x": 30, "y": 40},
                   "target": {**dict.fromkeys(("visible", "enabled", "active", "nativeClickable",
                                                "groupsInteractable", "blocksRaycasts"), True),
                              "hit": {"hittable": False}, "id": button, "nativeSubmitHeld": False,
                              "visibleBounds": {"left": 10, "top": 10, "right": 60, "bottom": 60}}}
            nodes = [{"path": "EntryPoint/PopupView/Modal/OK", "visible": True}] if modal else []
            return {"screen": {"scene": "LiveMvDeckSelect", "width": 720, "height": 1280, "frame": frame},
                    "features": {"mv": {"liveMasterId": 93000, "deckTabGroups": [{"tabs": [tab]}]}}, "nodes": nodes}

        first = observed(101)
        tap = Mock()
        _, choose, _, run, result, _ = self.run_deck(selected_live=93000, original=False, first=first,
                                                    second=observed(102), tap=tap)
        tap.assert_called_once_with(30, 40, "select-original-deck-pointer")
        choose.assert_not_called()
        run.assert_not_called()
        self.assertEqual(result["registered_deck"]["pointerTaps"], 1)
        for second in (observed(101), observed(102, button="43"), observed(102, modal=True)):
            tap = Mock()
            _, choose, _, run, _, _ = self.run_deck(selected_live=93000, original=False, first=first,
                                                    second=second, tap=tap)
            tap.assert_not_called()
            choose.assert_not_called()
            run.assert_not_called()

    def test_center_tap_uses_native_clickable_when_generic_interaction_is_unknown(self):
        def observed(frame, *, clickable=True, held=False, top_path="EntryPoint/LiveMvDeckSelect/Original/Label"):
            target = {**dict.fromkeys(("visible", "enabled", "active", "groupsInteractable", "blocksRaycasts"), True),
                      "id": "42", "nativeClickable": clickable, "interactable": None, "nativeSubmitHeld": held,
                      "center": {"x": 35, "y": 35}, "hit": {"available": True, "hittable": False, "firstPath": top_path},
                      "visibleBounds": {"left": 10, "top": 10, "right": 60, "bottom": 60}}
            tab = {"deckType": 1, "liveMasterId": 93000, "index": 1, "toggle": {"isOn": False}, "target": target}
            return {"screen": {"scene": "LiveMvDeckSelect", "width": 720, "height": 1280, "frame": frame},
                    "features": {"mv": {"liveMasterId": 93000, "deckTabGroups": [{"tabs": [tab]}]}}, "nodes": []}

        tap = Mock()
        _, _, _, run, result, _ = self.run_deck(selected_live=93000, original=False, first=observed(101),
                                                second=observed(102), tap=tap)
        tap.assert_called_once_with(35, 35, "select-original-deck-pointer")
        run.assert_not_called()
        self.assertEqual(result["registered_deck"]["pointerTaps"], 1)
        for invalid in (observed(102, clickable=False), observed(102, held=True), observed(102, held=None),
                        observed(102, top_path="EntryPoint/LiveMvDeckSelect/PlayButton")):
            tap = Mock()
            self.run_deck(selected_live=93000, original=False, first=observed(101), second=invalid, tap=tap)
            tap.assert_not_called()

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the observer helper")
    def test_observer_reads_nullable_enum_backing(self):
        source = (DECK_HELPER_ANCHOR + "\nif (false) { var entry = {}" + DECK_TARGET_ANCHOR
                  + "\nreturn " + DECK_TYPE_ANCHOR + ";\n}\n").encode()
        patched = standalone_observer(source).decode()
        self.assertIn(DECK_TYPE_HELPER, patched)
        self.assertNotIn(DECK_TYPE_ANCHOR, patched)
        mock_fields = """
const assert = require('node:assert/strict');
function wrapper(values) { return {field: name => ({value: values[name]})}; }
function mvReadField(object, name) { return object && typeof object.field === 'function' ? object.field(name).value : null; }
function mvBacking(object, name) { return mvReadField(object, '<' + name + '>k__BackingField'); }
function numericField(object, name) {
  const value = mvReadField(object, name);
  return typeof value === 'number' ? value : mvReadField(value, 'value__');
}
function exists(object) { return object != null; }
function maybe(object, method, fallback) { return object && object[method] !== undefined ? object[method] : fallback; }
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
assert.deepEqual(standaloneDeckControl({get_Clickable: true}), {nativeClickable: true, nativeSubmitHeld: null});
assert.deepEqual(standaloneDeckControl({...wrapper({colleague: {get_IsEnable: true}}), get_Clickable: true}),
  {nativeClickable: true, nativeSubmitHeld: true});
assert.deepEqual(standaloneDeckControl({...wrapper({colleague: {get_IsEnable: false}}), get_Clickable: true}),
  {nativeClickable: true, nativeSubmitHeld: false});
assert.deepEqual(standaloneDeckControl({get_Clickable: false}), {nativeClickable: false, nativeSubmitHeld: null});
assert.deepEqual(standaloneDeckControl({}), {nativeClickable: null, nativeSubmitHeld: null});
const button = {};
const rect = {left: 25, right: 125, top: 35, bottom: 135};
const target = {active: true, enabled: true, visible: true, groupsInteractable: true,
  blocksRaycasts: true, interactable: null, nativeClickable: true, nativeSubmitHeld: false, visibleBounds: rect, hit: {hittable: false}};
const raycaster = {available: true, test: (p, o) => ({available: true, hittable: p.x===50 && p.y===85 && o===button})};
assert.deepEqual(standaloneDeckInterior(button, target, raycaster), {x: 50, y: 85});
assert.equal(standaloneDeckInterior(button, {...target, nativeClickable: false}, raycaster), null);
assert.equal(standaloneDeckInterior(button, {...target, nativeSubmitHeld: true}, raycaster), null);
assert.equal(standaloneDeckInterior(button, target, {available: true, test: () => ({available: true, hittable: false})}), null);
"""
        subprocess.run(["node"], input=script, text=True, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
