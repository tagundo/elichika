from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sys
import unittest

from startup_metrics import SCHEMA, main, summarize


class StartupMetricsTest(unittest.TestCase):
    def test_publishes_only_allowlisted_crumbs_and_milestones(self):
        with TemporaryDirectory() as directory:
            log = Path(directory) / "control.log"
            log.write_text(json.dumps({"event": "qa-primary-failure", "exception_class": "NativeRunDeadline",
                                       "trace_frames": [{"filename": "native_download_driver.py", "line": 348},
                                                        {"filename": "/private/token.py", "line": 2}],
                                       "password": "private-content", "elapsed_seconds": 223.021}) + "\n"
                           + json.dumps({"event": "qa-secondary-failure", "exception_class": "ValueError"}) + "\n")
            result = summarize({
                "status": "FAIL", "error": "abcdef", "traceback": "/private/token.py",
                "native_download_progress": {"phase": "home_wait", "state": "waiting-for-native-home-candidate",
                                             "last_capture": "private.png"},
                "genuine_requests": {"/login/login": 1, "/private?token=abcdef": 99},
                "observed_download_settings": True, "observer_attached": "false",
                "actions": [{"kind": "title-start", "caption": "private-content"}, {"kind": "private-action"}],
                "mv_export": {"registered_deck": {"rootMatches": True, "originalTabs": 0, "undecodedTabs": 2,
                                                   "customTabs": "/private/token.py", "originalSelected": False,
                                                   "originalControlHittable": False, "waitSeconds": 75,
                                                   "unverifiedPath": "/private/token.py"}},
            }, log, 1)
            self.assertEqual(result["primaryFailure"], {"exceptionClass": "NativeRunDeadline", "elapsedSeconds": 223.021,
                                                        "frames": [{"file": "native_download_driver.py", "line": 348}]})
            self.assertEqual(result["downloadPhase"], "home_wait")
            self.assertEqual(result["downloadState"], "waiting-for-native-home-candidate")
            self.assertEqual(result["requests"], {"login": 1})
            self.assertEqual(result["actions"], ["title-start"])
            self.assertFalse(result["observerAttached"])
            self.assertEqual(result["registeredDeckEvidence"], {"rootMatches": True, "originalTabs": 0,
                "undecodedTabs": 2, "originalSelected": False, "originalControlHittable": False, "waitSeconds": 75})
            for secret in ("private-content", "abcdef", "/private/token.py", "private.png"):
                self.assertNotIn(secret, json.dumps(result))

    def test_recovers_which_settings_captions_were_read_after_each_scroll(self):
        with TemporaryDirectory() as directory:
            report = {"actions": [{"kind": "scroll-download", "caption": "private"}] * 2,
                      "native_download_progress": {
                          "phase": "settings", "state": "blocked-settings-caption-context",
                          "observations": {"light_caption": {"text": "private"}, "ok_caption": {"text": "OK"}},
                          "sequence": [{"state": "settings-radio-clipped"}, {"state": "/private/image.png"},
                                       {"state": "blocked-settings-caption-context"}]}}
            result = summarize(report, Path(directory) / "no-log", 1)["downloadSettingsEvidence"]
        self.assertEqual(result, {"captionsSeen": {"full": False, "light": True, "ok": True, "cancel": False},
                                  "scrolls": 2, "recentStates": ["settings-radio-clipped",
                                                               "blocked-settings-caption-context"]})
        self.assertNotIn("private", json.dumps(result))

    def test_keeps_native_clickability_and_does_not_report_unknown_generic_control_false(self):
        report = {"mv_focus": {"registered_deck": {"originalControlInteractable": None,
                                                   "originalNativeClickable": True, "originalNativeSubmitHeld": False,
                                                   "pointerTaps": 1}}}
        with TemporaryDirectory() as directory:
            witness = summarize(report, Path(directory) / "absent", 1)["registeredDeckEvidence"]
        self.assertTrue(witness["originalNativeClickable"])
        self.assertFalse(witness["originalNativeSubmitHeld"])
        self.assertEqual(witness["pointerTaps"], 1)
        self.assertNotIn("originalControlInteractable", witness)

    def test_blocker_evidence_retains_only_safe_owner_coverage_and_counts(self):
        report = {"mv_focus": {"registered_deck": {"blockerId": "private-object", "blockerOwner": "transition",
            "blockerScope": "/private/runtime/path", "originalAreaSamples": 9, "originalBlockedSamples": 8,
            "blockerOverCustom": False, "blockerOverPlay": True}}}
        with TemporaryDirectory() as directory:
            witness = summarize(report, Path(directory) / "absent", 1)["registeredDeckEvidence"]
        self.assertEqual(witness, {"blockerOwner": "transition", "originalAreaSamples": 9, "originalBlockedSamples": 8,
                                  "blockerOverCustom": False, "blockerOverPlay": True, "waitSeconds": None})

    def test_wrapper_failure_preserves_actual_playthrough_and_marks_finalization_failed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            metrics = root / "metrics.json"
            metrics.write_text(json.dumps({"schema": SCHEMA, "status": "verified", "phase": "finished",
                                           "naturalFinish": True, "lastSeconds": 110.69}))
            with patch.object(sys, "argv", ["startup_metrics", "--evidence", str(root), "--log", str(root / "absent"),
                                            "--metrics", str(metrics), "--exit-code", "1"]):
                main()
            result = json.loads(metrics.read_text())
            self.assertEqual(result["phase"], "playback-finalization")
            self.assertEqual(result["status"], "failed")
            self.assertTrue(result["naturalFinish"])
            self.assertEqual(result["startup"]["exitCode"], 1)

    def test_reports_the_completed_download_from_full_native_navigation(self):
        report = {"mv_focus": {"status": "BLOCKED_BEFORE_MV",
                               "native_download": {"completion_and_close_observed": True}}}
        with TemporaryDirectory() as directory:
            result = summarize(report, Path(directory) / "no-log", 1)
        self.assertTrue(result["completionAndCloseObserved"])
        self.assertEqual(result["mvStatus"], "BLOCKED_BEFORE_MV")

    def test_draft_playback_requires_the_actual_native_mv_start_route(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "native-only-control-report.json"
            metrics = root / "metrics.json"
            native = {"status": "REGISTERED_STANDALONE_VERIFIED", "owned_diagnostic_game_stop_proved": True,
                      "client_bytes_unchanged": True, "actual_client_authentication": {"successful_recent_accounts": 1},
                      "mv_focus": {"mv_selection": {"music": {"verified": True}, "deck": {"originalDeck": True}},
                                   "registered_deck": {"nativePickerVerified": True}}}
            witness = {"schema": SCHEMA, "status": "verified", "phase": "finished", "naturalFinish": True,
                       "standaloneProcessVerified": True, "stageSceneVerified": True, "loadedCostumeVerified": True}
            command = ["startup_metrics", "--evidence", str(root), "--log", str(root / "absent"),
                       "--metrics", str(metrics), "--exit-code", "0", "--record-playback"]
            for count, expected in ((0, "failed"), (1, "verified")):
                with self.subTest(mvStart=count):
                    native["genuine_requests"] = {"/liveMv/start": count}
                    report.write_text(json.dumps(native))
                    metrics.write_text(json.dumps(witness))
                    with patch.object(sys, "argv", command):
                        main()
                    result = json.loads(metrics.read_text())
                    self.assertEqual(result["status"], expected)
                    self.assertEqual(result["startup"]["requests"]["mvStart"], count)

    def test_stock_probe_requires_login_and_requested_native_milestone(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "native-only-control-report.json"
            metrics = root / "metrics.json"
            proof = {"status": "NATIVE_HOME_CANDIDATE_FOR_READ_ONLY_SCENE_VERIFICATION",
                     "observed_download_settings": True, "native_light_download_confirmed": {"present": True},
                     "owned_diagnostic_game_stop_proved": True, "client_bytes_unchanged": True,
                     "genuine_requests": {"/login/login": 1}, "actual_client_authentication": {"successful_recent_accounts": 1},
                     "mv_focus": {"completion_and_close_observed": True}}
            command = ["startup_metrics", "--evidence", str(root), "--log", str(root / "absent"),
                       "--metrics", str(metrics), "--exit-code", "0", "--probe", "home"]
            report.write_text(json.dumps(proof))
            with patch.object(sys, "argv", command):
                main()
            self.assertEqual(json.loads(metrics.read_text())["status"], "verified")
            proof["genuine_requests"]["/login/login"] = 0
            report.write_text(json.dumps(proof))
            with patch.object(sys, "argv", command):
                main()
            self.assertEqual(json.loads(metrics.read_text())["status"], "failed")


if __name__ == "__main__":
    unittest.main()
