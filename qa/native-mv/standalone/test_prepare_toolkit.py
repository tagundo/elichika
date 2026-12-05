import os
import re
import shutil
import subprocess
from struct import pack
from textwrap import dedent, indent
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from prepare_toolkit import (CLIPPING_ANCHOR, DECK_GATE, DECK_HELPER_ANCHOR, DECK_PLAY_WAIT, DECK_TARGET_ANCHOR, DECK_TYPE_ANCHOR,
                             DECK_TYPE_HELPER, HOME_MAIN_RETRY, HOME_READY, HOME_STOP, RAYCAST_ID_ANCHOR, REPO,
                             DECK_STOP, STAGE_VO_ANCHOR, UI_TARGET_ANCHOR, registered_focus, standalone_observer)
from unity_main_tid import TidProofError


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
                 first=None, second=None, tap=None, clickable=True, display_size=(720, 1280), surface_matches=True,
                 repeat=False, stage_entered=None):
        target = 93000
        choose, sleep = Mock(return_value=True), Mock()
        result = {"mv_selection": {}}
        tab = {"deckType": deck_type, "liveMasterId": target, "toggle": {"isOn": original},
               "target": {"path": "Original", "visible": True, "nativeClickable": clickable, "nativeSubmitHeld": False,
                          "hit": {"hittable": True}}}
        mv = first["features"]["mv"] if first else {"liveMasterId": selected_live, "deckTabGroups": [{"tabs": [tab]}]}
        scope = {"TARGET": target, "deck_live": selected_live, "mv": mv,
                 "state": {} if entered is None else {"registered_deck_entered": entered},
                 "tree": first or {"nodes": list(nodes)}, "deck": {}, "re": re, "os": os,
                 "confirm_popup": confirm_popup or Mock(return_value=False),
                 "time": SimpleNamespace(sleep=sleep, monotonic=lambda: now),
                 "started": 0, "choose": choose, "result": result, "mv_clock": {}, "write_json": Mock(),
                 "tap": tap or Mock(), "rpc": Mock(return_value=second), "release_observers": Mock(), "lifetime_check": Mock(),
                 "identity": {}, "save": Mock(), "sh": Mock(), "package": "com.klab.lovelive.allstars.global"}
        screenshot = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR" + pack(">II", *display_size)
        surface_bounds = Mock(side_effect=None if surface_matches else ValueError("Different native Surface bounds"))
        scope.update(context={"native": Mock(return_value=[])}, device=SimpleNamespace(adb=Mock(return_value=screenshot)),
                     semantics=SimpleNamespace(unity_surface_bounds=surface_bounds))
        if stage_entered is not None:
            scope["state"]["same_scene_picker_started"] = stage_entered
        attempt = self.attempt
        if repeat:
            scope["capture_screen"] = Mock()
            attempt = attempt.replace("    for _ in (0,):\n",
                                      "    screen = capture_screen\n    for _ in (0, 1):\n        screen('deck')\n", 1)
        exec(attempt, scope)
        with patch("registered_replay.run_registered", return_value="registered") as run:
            returned = scope["attempt"]()
            if repeat:
                self.assertEqual(scope["capture_screen"].call_count, 2)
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
        choose.assert_not_called()
        run.assert_not_called()

    def test_unreadable_or_false_native_clickable_blocks_tab_taps(self):
        for clickable in (None, False):
            with self.subTest(clickable=clickable):
                _, choose, _, run, result, _ = self.run_deck(selected_live=93000, original=False, clickable=clickable)
                choose.assert_not_called()
                run.assert_not_called()
                self.assertIs(result["registered_deck"]["originalNativeClickable"], clickable)

    def test_deck_display_probe_preserves_the_screenshot_callback_for_the_next_iteration(self):
        _, choose, _, run, result, _ = self.run_deck(selected_live=93000, original=False, repeat=True)
        choose.assert_not_called()
        run.assert_not_called()
        self.assertTrue(result["registered_deck"]["nativeSurfaceMatches"])

    def test_ordinary_export_wait_and_stock_home_probe_are_preserved(self):
        self.assertIn(DECK_PLAY_WAIT, self.ordinary)
        self.assertIn(HOME_READY + HOME_STOP, registered_focus(self.ordinary, stop_at_home=True))

    def test_main_thread_proof_retries_only_the_same_typed_proof_failure(self):
        statement = "def qualify():\n" + HOME_MAIN_RETRY + "    return home_proof, home_build\n"
        proof = Mock(side_effect=[TidProofError('strict snapshot miss'), TidProofError('second miss'), ('proof', 'build')])
        report = {}
        environment = {"native_main_proof": proof, "result": report, "time": SimpleNamespace(sleep=Mock())}
        exec(statement, environment)
        self.assertEqual(environment["qualify"](), ('proof', 'build'))
        self.assertEqual([call.args for call in proof.call_args_list], [('home',)] * 3)
        self.assertEqual(report["native_main_proof_attempts"], 3)
        proof.side_effect = TidProofError('strict repeated miss')
        with self.assertRaises(TidProofError):
            environment["qualify"]()
        self.assertEqual(report["native_main_proof_attempts"], 4)

    def test_same_scene_standalone_play_prefers_special_and_bounds_the_default_fallback(self):
        tab = {"deckType": 1, "liveMasterId": 93000, "toggle": {"isOn": True}}
        root = {"liveMasterId": 93000, "stageOptions": [1000601, 1000702, 1000801]}
        for stage, expected_calls in ((1000601, 1), (1000801, 0), (1234567, 0)):
            with self.subTest(stage=stage), patch.dict(os.environ, {"REGISTERED_EXPECT_NATIVE_PICKER": "1"}):
                mv = {"liveMasterId": 93000, "deckTabGroups": [{"tabs": [tab]}],
                      "deckRoots": [dict(root, selectedStageId=stage)]}
                tree = {"features": {"mv": mv}, "nodes": []}
                _, choose, _, run, result, _ = self.run_deck(selected_live=93000, original=True, first=tree)
                self.assertEqual(choose.call_count, expected_calls)
                self.assertEqual(run.call_count, expected_calls)
                self.assertIs(result["registered_deck"]["nativePickerVerified"], stage in root["stageOptions"])
        mv = {"liveMasterId": 93000, "deckTabGroups": [{"tabs": [tab]}],
              "deckRoots": [dict(root, selectedStageId=1000801)]}
        tree = {"features": {"mv": mv}, "nodes": []}
        with patch.dict(os.environ, {"REGISTERED_EXPECT_NATIVE_PICKER": "1"}):
            _, choose, _, run, result, _ = self.run_deck(selected_live=93000, original=True, first=tree,
                                                       now=18, entered=1, stage_entered=1)
        choose.assert_called_once()
        run.assert_called_once()
        self.assertTrue(result["registered_deck"]["sameScenePickerFallback"])

    def test_packaged_run_accepts_the_native_default_without_touching_the_stage_picker(self):
        tab = {"deckType": 1, "liveMasterId": 93000, "toggle": {"isOn": True}}
        root = {"liveMasterId": 93000, "stageOptions": [1000601, 1000702, 1000801]}
        with patch.dict(os.environ, {"REGISTERED_EXPECT_NATIVE_PICKER": "1", "REGISTERED_PREFER_SAME_SCENE_PICKER": "0"}):
            for stage in (1000801, None):
                mv = {"liveMasterId": 93000, "deckTabGroups": [{"tabs": [tab]}],
                      "deckRoots": [dict(root, selectedStageId=stage)]}
                tap = Mock()
                _, choose, _, run, result, _ = self.run_deck(selected_live=93000, original=True, tap=tap,
                    first={"features": {"mv": mv}, "nodes": []})
                self.assertEqual(choose.call_count, int(stage is not None))
                self.assertEqual(run.call_count, int(stage is not None))
                tap.assert_not_called()
                self.assertIs(result["registered_deck"]["defaultStageUnavailable"], stage is None)

    def test_stock_deck_probe_checks_the_exact_selected_original_and_has_no_play_action(self):
        focus = registered_focus(self.ordinary, stop_at_deck=True)
        self.assertIn(DECK_STOP, focus)
        self.assertNotIn("'start-mv'", focus)
        self.assertNotIn("return run_registered", focus)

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

    def test_pointer_tap_requires_the_same_native_receiver_and_display(self):
        def observed(frame, *, button="42", modal=False, first_hit="original-receiver", area="area"):
            tab = {"deckType": 1, "liveMasterId": 93000, "index": 0, "toggle": {"isOn": False},
                   "nativeArea": {"point": {"x": 30, "y": 40}, "firstHit": first_hit, "graphicTarget": True,
                                  "target": {"id": area, "visibleBounds": {"left": 10, "top": 10, "right": 60, "bottom": 60}}},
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
        self.assertTrue(result["registered_deck"]["nativeSurfaceMatches"])
        self.assertTrue(result["registered_deck"]["screenshotMatches"])
        for second in (observed(101), observed(102, button="43"), observed(102, modal=True),
                       observed(102, area="different"), observed(102, first_hit="scene-blocker")):
            tap = Mock()
            _, choose, _, run, _, _ = self.run_deck(selected_live=93000, original=False, first=first,
                                                    second=second, tap=tap)
            tap.assert_not_called()
            choose.assert_not_called()
            run.assert_not_called()
        tap = Mock()
        self.run_deck(selected_live=93000, original=False, first=first, second=observed(102),
                      tap=tap, display_size=(1280, 720))
        tap.assert_not_called()
        self.run_deck(selected_live=93000, original=False, first=first, second=observed(102),
                      tap=tap, surface_matches=False)
        tap.assert_not_called()

    def test_stage_tap_waits_for_original_deck_and_another_exact_native_receiver_frame(self):
        def observed(frame, *, selected=1000801, original=True, hit="original-receiver"):
            stage = {"index": 0, "toggle": {"isOn": False}, "nativeArea": {
                "firstHit": hit, "point": {"x": 30, "y": 40}, "graphicTarget": True,
                "target": {"id": "stage-raycast", "visibleBounds": {"left": 10, "top": 10, "right": 60, "bottom": 60}}},
                "target": {**dict.fromkeys(("visible", "enabled", "active", "nativeClickable", "groupsInteractable",
                                             "blocksRaycasts"), True), "id": "stage-control", "nativeSubmitHeld": False}}
            tab = {"deckType": 1, "liveMasterId": 93000, "index": 1, "toggle": {"isOn": original}}
            root = {"liveMasterId": 93000, "selectedStageId": selected, "stageOptions": [1000601, 1000702, 1000801],
                    "pickerTarget": stage}
            return {"screen": {"scene": "LiveMvDeckSelect", "width": 720, "height": 1280, "frame": frame}, "nodes": [],
                    "features": {"mv": {"liveMasterId": 93000, "deckTabGroups": [{"tabs": [tab]}], "deckRoots": [root]}}}

        first = observed(101)
        with patch.dict(os.environ, {"REGISTERED_EXPECT_NATIVE_PICKER": "1"}):
            tap = Mock()
            _, choose, _, _, result, _ = self.run_deck(selected_live=93000, original=True, first=first,
                                                       second=observed(102), tap=tap)
            tap.assert_called_once_with(30, 40, "select-original-stage-pointer")
            choose.assert_not_called()
            self.assertTrue(result["registered_deck"]["stagePointerReceiverVerified"])
            for second in (observed(102, original=False), observed(102, selected=1000601), observed(102, hit="scene-blocker")):
                tap.reset_mock()
                self.run_deck(selected_live=93000, original=True, first=first, second=second, tap=tap)
                tap.assert_not_called()
            _, choose, _, _, result, _ = self.run_deck(selected_live=93000, original=True, first=observed(101, selected=1000601))
            choose.assert_called_once()
            self.assertTrue(result["registered_deck"]["nativePickerVerified"])

    @unittest.skipUnless(shutil.which("node"), "Node is needed to run the observer helper")
    def test_observer_reads_nullable_enum_backing(self):
        source = (DECK_HELPER_ANCHOR + "\nif (false) { var entry = {}" + DECK_TARGET_ANCHOR
                  + "\nreturn " + DECK_TYPE_ANCHOR + ";\n}\n"
                  + "function mockTest() { return {" + RAYCAST_ID_ANCHOR + "}\n"
                  + "function mockStage() {\n" + STAGE_VO_ANCHOR + "}\n"
                  + "function anchors() {\n" + CLIPPING_ANCHOR + "return canvas;}\n"
                  + UI_TARGET_ANCHOR + "return geometry;}}\n").encode()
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
function instanceId(object) { return object.id; }
function gameObject(object) { return object; }
function descendsFrom(hit, area) { return hit === area; }
function mvUiTarget(area, screen, raycaster, projection) { return projection ? area.projectedGeometry : area.geometry; }
function call(object, method) { return object[method]; }
function component(canvas) { return canvas.raycaster; }
function nullObject() { return null; }
function findClass(name) {
  if (name.endsWith("ExecuteEvents")) return {method: () => ({inflate: () => ({invoke: hit => hit.receiver})})};
  return {};
}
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
const rect = {left: 25, right: 125, top: 35, bottom: 135};
const geometry = {active: true, enabled: true, visible: true, groupsInteractable: true,
  blocksRaycasts: true, visibleBounds: rect, center: {x:75,y:85}};
const area = {geometry, get_raycastTarget: true};
const button = {...wrapper({raycastArea: area}), id: 'button'};
area.receiver = button;
const target = {nativeClickable: true, nativeSubmitHeld: false};
const hit = {inspect: point => ({hit: point.x === 50 && point.y === 85 ? area : null, proof: {}})};
assert.deepEqual(standaloneDeckArea(button, target, {}, hit, '').point, {x: 50, y: 85});
assert.equal(standaloneDeckArea(button, {...target, nativeSubmitHeld: true}, {}, hit, '').point, null);
const blocked = standaloneDeckArea(button, target, {}, {inspect: () => ({hit: {id: 99},
  proof: {firstPath: 'EntryPoint/PopupView/InputBlocker Transition'}})}, 'Tabs');
assert.equal(blocked.firstHit, 'popup');
assert.equal(blocked.blockerOwner, 'transition');
assert.equal(blocked.blockerScope, 'popup');
assert.equal(blocked.blockedSamples, 9);
assert.equal(blocked.areaSamples, 9);
area.get_canvas = {raycaster: {get_isActiveAndEnabled: true, get_eventCamera: null}};
area.projectedGeometry = {...geometry, center: {x:50,y:85}, visibleBounds: {...rect,left:0,right:100}};
const projected = standaloneDeckArea(button, target, {}, hit, 'Tabs');
assert.equal(projected.eventCameraKnown, true);
assert.equal(projected.eventCameraIsNull, true);
assert.equal(projected.eventCameraCenterMatches, false);
assert.deepEqual(projected.point, {x:50,y:85});
function nativeArray(items) { return {length:items.length, get: index => items[index]}; }
button.geometry = geometry;
const stageToggle = {...wrapper({button, isOn: false}), id: 'special'};
const otherToggle = {...wrapper({button: {...button,id:'other-button'}}), id: 'other'};
const stageSettings = nativeArray([wrapper({button}), wrapper({button:otherToggle}),wrapper({})]);
const stageOptions = nativeArray([wrapper({'<IsLocked>k__BackingField':false}),wrapper({}),wrapper({})]);
const stageInfo = {stageOptions:[1000601,1000702,1000801], path:'Stages'};
function rootWithGroup(group) {
  return wrapper({stageInformation:wrapper({consumedSettings:stageSettings, toggleGroup:wrapper({toggles:group})})});
}
const validStageGroup = wrapper({_items:nativeArray([stageToggle,otherToggle,otherToggle]),_size:3});
const wrongStageGroup = wrapper({_items:nativeArray([otherToggle,stageToggle,otherToggle]),_size:3});
const pickedStage = standaloneStageTarget(rootWithGroup(validStageGroup),stageInfo,stageOptions,{},hit);
assert.equal(pickedStage.index, 0);
assert.equal(pickedStage.nativeArea.firstHit, 'original-receiver');
assert.equal(standaloneStageTarget(rootWithGroup(wrongStageGroup),stageInfo,stageOptions,{},hit).status, 'different-button');
area.receiver = {id: 'other'};
assert.equal(standaloneDeckArea(button, target, {}, hit, '').point, null);
"""
        subprocess.run(["node"], input=script, text=True, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
