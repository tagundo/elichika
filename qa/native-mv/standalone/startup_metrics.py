"""Project a private r8 startup report onto publishable QA measurements."""

import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


SCHEMA = "elichika.registered-standalone-mv/1"
PROBE_SCHEMA = "elichika.standalone-native-startup/1"
REPORT_LIMIT = 8 * 1024 * 1024
LOG_TAIL = 1024 * 1024
STATUSES = {
    "INCOMPLETE", "FAIL", "RUNNING", "RUNNING_MV_FOCUS", "RUNNING_REGULAR_LIGHT_DIAGNOSTIC",
    "PARTIAL_NATIVE_STARTUP_PROGRESS", "PARTIAL_REGULAR_LIGHT_DOWNLOAD_STARTED",
    "NATIVE_HOME_CANDIDATE_FOR_READ_ONLY_SCENE_VERIFICATION", "BLOCKED_BEFORE_MV", "WRONG_SONG",
    "NATIVE_ORIGINAL_DECK_VERIFIED",
    "OBSERVER_FAILED", "OBSERVER_POISONED", "REGISTERED_STANDALONE_FAILED", "REGISTERED_STANDALONE_VERIFIED",
}
ACTIONS = {
    "language-English", "title-start", "terms-agree", "download-settings-observed", "scroll-download",
    "choose-light", "confirm-light", "close-complete", "native-dialog-OK", "settings-English",
    "settings-orientation", "settings-intro", "settings-save-and-start",
}
SCENES = {"Title", "LanguageSetting", "Home", "LiveMusicSelect", "LiveMvDeckSelect", "LiveMv", "LiveMvCore"}
DOWNLOAD_STATES = {
    "unrecognized", "blocked-settings-regular-light-identity", "blocked-settings-caption-context",
    "blocked-settings-row-layout", "blocked-settings-header-context", "blocked-radio-not-unique",
    "blocked-marker-not-owned-by-one-row", "blocked-scroll-geometry", "settings-radio-clipped",
    "blocked-unselected-radio-not-observed", "settings-full-selected", "settings-light-exclusively-selected",
    "download-complete-candidate", "blocked-complete-without-exact-close", "downloading-observed-progress",
    "downloading-progress-text-unreadable", "unrecognized-download-wait-screen", "native-home-candidate",
    "waiting-for-native-home-candidate", "native-game-download-error",
}
FRAMES = {
    "native_ocr_control.py", "native_download_driver.py", "native_download_flow.py", "native_download_guard.py",
    "native_download_errors.py", "native_network_diagnostics.py", "android_release_smoke.py", "mv_export_focus.py",
    "registered_replay.py", "host_go_fixture.py", "resource_phases.py", "unity_main_tid.py",
    "feature_client_smoke.py", "subprocess.py", "Image.py", "core.py",
}
EXCEPTIONS = {
    "AssertionError", "RuntimeError", "ValueError", "KeyError", "ImportError", "ModuleNotFoundError", "OSError",
    "FileNotFoundError", "PermissionError", "CalledProcessError", "TimeoutExpired", "NativeRunDeadline",
    "NativeDownloadError", "FixtureError", "RPCException", "ProcessNotFoundError", "TransportError",
    "TidProofError",
}
REQUESTS = {"startup": "/login/startup", "login": "/login/login", "bootstrap": "/bootstrap/fetchBootstrap",
            "mvStart": "/liveMv/start"}


def object_value(value):
    return value if isinstance(value, dict) else {}


def read_object(path):
    try:
        with path.open("rb") as stream:
            data = stream.read(REPORT_LIMIT + 1)
        if len(data) <= REPORT_LIMIT:
            return object_value(json.loads(data))
    except (OSError, UnicodeError, ValueError, RecursionError):
        pass
    return {}


def allowed(value, choices):
    return value if isinstance(value, str) and value in choices else None


def seconds(value):
    return round(value, 3) if type(value) in (int, float) and 0 <= value <= 10_800 else None


def request_counts(value):
    result = {}
    for label, route in REQUESTS.items():
        count = object_value(value).get(route)
        if type(count) is int and 0 <= count <= 10_000:
            result[label] = count
    return result


def primary_failure(log):
    try:
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - LOG_TAIL))
            lines = stream.read(LOG_TAIL).splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if not line.startswith(b"{") or len(line) > 16_384 or b'"qa-primary-failure"' not in line:
            continue
        try:
            event = object_value(json.loads(line))
        except (UnicodeError, ValueError, RecursionError):
            continue
        if event.get("event") != "qa-primary-failure":
            continue
        result = {"exceptionClass": allowed(event.get("exception_class"), EXCEPTIONS) or "OtherError"}
        elapsed = seconds(event.get("elapsed_seconds"))
        if elapsed is not None:
            result["elapsedSeconds"] = elapsed
        frames = event.get("trace_frames")
        if isinstance(frames, list):
            result["frames"] = []
            for row in map(object_value, frames[-16:]):
                filename = allowed(row.get("filename"), FRAMES)
                number = row.get("line")
                if filename and type(number) is int and 0 < number < 20_000:
                    result["frames"].append({"file": filename, "line": number})
        return result
    return None


def summarize(report, log, exit_code):
    download = object_value(report.get("native_download_progress"))
    navigation = object_value(report.get("mv_focus")) or object_value(report.get("mv_export"))
    selection = object_value(navigation.get("mv_selection"))
    completed_download = object_value(navigation.get("native_download"))
    history = navigation.get("scenes")
    action_names = []
    actions = report.get("actions")
    if isinstance(actions, list):
        for action in map(object_value, actions[-256:]):
            name = allowed(action.get("kind"), ACTIONS) or allowed(action.get("reason"), ACTIONS)
            if name and name not in action_names:
                action_names.append(name)
    calls = request_counts(report.get("genuine_requests")) or request_counts(download.get("genuine_requests"))
    authentication = object_value(report.get("actual_client_authentication")).get("successful_recent_accounts")
    result = {
        "exitCode": exit_code, "reportStatus": allowed(report.get("status"), STATUSES),
        "elapsedSeconds": seconds(report.get("elapsed_seconds")), "actions": action_names, "requests": calls,
        "observedDownloadSettings": report.get("observed_download_settings") is True,
        "lightDownloadConfirmed": bool(object_value(report.get("native_light_download_confirmed"))),
        "downloadStartObserved": bool(object_value(report.get("regular_light_download_start"))),
        "completionAndCloseObserved": (navigation.get("completion_and_close_observed") is True
                                       or completed_download.get("completion_and_close_observed") is True),
        "recentAuthentication": type(authentication) is int and 0 < authentication <= 10_000,
        "downloadPhase": allowed(download.get("phase"), {"settings", "download_wait", "home_wait"}),
        "downloadState": allowed(download.get("state"), DOWNLOAD_STATES),
        "mvStatus": allowed(navigation.get("status"), STATUSES),
        "observerAttached": report.get("observer_attached") is True,
        "songVerified": object_value(selection.get("music")).get("verified") is True,
        "originalDeckVerified": object_value(selection.get("deck")).get("originalDeck") is True,
        "gameStopProved": report.get("owned_diagnostic_game_stop_proved") is True,
        "clientBytesUnchanged": report.get("client_bytes_unchanged") is True,
    }
    if result["downloadPhase"] == "settings":
        observations = object_value(download.get("observations"))
        captions = {"full": "full_caption", "light": "light_caption", "ok": "ok_caption", "cancel": "cancel_caption"}
        settings = {"captionsSeen": {name: bool(object_value(observations.get(field)))
                                     for name, field in captions.items()}}
        if isinstance(actions, list):
            settings["scrolls"] = sum(object_value(action).get("kind") == "scroll-download"
                                      for action in actions[-256:])
        sequence = download.get("sequence")
        if isinstance(sequence, list):
            states = (allowed(object_value(row).get("state"), DOWNLOAD_STATES) for row in sequence[-12:])
            settings["recentStates"] = [state for state in states if state is not None]
        result["downloadSettingsEvidence"] = settings
    if isinstance(history, list):
        known = (allowed(row.get("scene"), SCENES) for row in map(object_value, reversed(history[-64:])))
        result["lastKnownScene"] = next((scene for scene in known if scene is not None), None)
    attempts = navigation.get("native_main_proof_attempts")
    if type(attempts) is int and 1 <= attempts <= 4:
        result["nativeMainProofAttempts"] = attempts
    deck = object_value(navigation.get("registered_deck"))
    if deck:
        flags = ("rootMatches", "originalSelected", "originalControlPresent", "originalControlActive",
                 "originalControlVisible", "originalControlEnabled", "originalControlInteractable",
                 "originalNativeClickable", "originalNativeSubmitHeld",
                 "originalGroupsInteractable", "originalBlocksRaycasts",
                 "originalHitAvailable", "originalControlHittable", "originalHitPopup", "originalRaycastAreaPresent",
                 "originalRaycastGraphicTarget", "originalRaycastReceiverProved", "nativeSurfaceMatches",
                 "screenshotMatches", "popupVisible", "blockerOverCustom", "blockerOverPlay",
                 "initialOriginalSelected", "pointerReceiverVerified", "eventCameraKnown", "eventCameraIsNull",
                 "eventCameraCenterMatches", "nativePickerVerified", "nativePickerSlotsVerified", "defaultStageUnavailable",
                 "stageTargetPresent",
                 "stageTargetReceiverProved", "stagePointerReceiverVerified", "stageTargetClickable", "sameScenePickerFallback")
        evidence = {name: deck[name] for name in flags if type(deck.get(name)) is bool}
        evidence.update({name: deck[name] for name in ("originalTabs", "customTabs", "undecodedTabs", "selectedIndex",
                                                       "originalIndex", "popupConfirms", "pointerTaps",
                                                       "originalAreaSamples", "originalBlockedSamples", "nativeStageOptionCount",
                                                       "stagePointerTaps")
                         if type(deck.get(name)) is int and 0 <= deck[name] <= 32})
        evidence.update({name: deck[name] for name in ("unityWidth", "unityHeight", "screenshotWidth", "screenshotHeight")
                         if type(deck.get(name)) is int and 0 < deck[name] <= 8192})
        hit = allowed(deck.get("originalFirstHit"), {"unavailable", "empty", "original-receiver",
                      "area-without-button-receiver", "popup", "scene-blocker", "other-deck-control", "other-surface"})
        if hit:
            evidence["originalFirstHit"] = hit
        for key in ("nativeSelectedStage", "nativeInitialPickerStage"):
            if type(deck.get(key)) is int and deck[key] in (1000601, 1000702, 1000801):
                evidence[key] = deck[key]
        for key, choices in (("blockerOwner", {"back", "transition", "input", "screen", "fade", "loading", "other"}),
                             ("blockerScope", {"tab-group", "popup", "deck", "outside-deck"}),
                             ("stageTargetStatus", {"options", "locked", "unknown-lock", "settings", "setting-button",
                                                    "toggle-group", "group-button", "different-button", "observed"})):
            if allowed(deck.get(key), choices):
                evidence[key] = deck[key]
        evidence["waitSeconds"] = seconds(deck.get("waitSeconds"))
        if "sameScenePickerWaitSeconds" in deck:
            evidence["sameScenePickerWaitSeconds"] = seconds(deck.get("sameScenePickerWaitSeconds"))
        result["registeredDeckEvidence"] = evidence
    event = primary_failure(log)
    if event is not None:
        result["primaryFailure"] = event
    return result


def write_result(path, result):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    Path(stream.name).replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--metrics", required=True, type=Path)
    parser.add_argument("--exit-code", type=int, choices=range(256), required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--probe", choices=("download", "home", "deck"))
    mode.add_argument("--record-playback", action="store_true")
    args = parser.parse_args()
    report = read_object(args.evidence / "native-only-control-report.json")
    startup = summarize(report, args.log, args.exit_code)
    if args.probe:
        if args.probe == "home":
            expected, evidence = ("NATIVE_HOME_CANDIDATE_FOR_READ_ONLY_SCENE_VERIFICATION", "completionAndCloseObserved")
        elif args.probe == "deck":
            expected, evidence = "NATIVE_ORIGINAL_DECK_VERIFIED", "originalDeckVerified"
        else:
            expected, evidence = "PARTIAL_REGULAR_LIGHT_DOWNLOAD_STARTED", "downloadStartObserved"
        verified = (args.exit_code == 0 and startup["reportStatus"] == expected
                    and all(startup[key] for key in ("recentAuthentication", "observedDownloadSettings",
                            "lightDownloadConfirmed", evidence, "gameStopProved", "clientBytesUnchanged"))
                    and startup["requests"].get("login", 0) > 0)
        if args.probe == "deck":
            verified = verified and startup["songVerified"] and startup["requests"].get("mvStart") == 0
        phase = "deck" if args.probe == "deck" else "startup"
        result = {"schema": PROBE_SCHEMA, "status": "verified" if verified else "failed", "phase": phase,
                  "targetMilestone": args.probe, "startup": startup}
    else:
        result = read_object(args.metrics)
        if result.get("schema") != SCHEMA:
            result = {"schema": SCHEMA, "phase": "playback"}
        verified = (args.record_playback and args.exit_code == 0 and result.get("status") == "verified"
                    and all(result.get(key) is True for key in ("naturalFinish", "standaloneProcessVerified",
                                                               "stageSceneVerified", "loadedCostumeVerified"))
                    and startup["reportStatus"] == "REGISTERED_STANDALONE_VERIFIED"
                    and startup["requests"].get("mvStart", 0) > 0
                    and startup.get("registeredDeckEvidence", {}).get("nativePickerVerified") is True
                    and all(startup[key] for key in ("recentAuthentication", "songVerified", "originalDeckVerified",
                                                     "gameStopProved", "clientBytesUnchanged")))
        if result.get("status") == "verified" and not verified:
            result["phase"] = "playback-finalization"
        result.update(status="verified" if verified else "failed", startup=startup)
    write_result(args.metrics, result)


if __name__ == "__main__":
    main()
