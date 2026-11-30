"""Export fixed, bounded startup milestones from the disposable r8 Android run."""
import argparse
import json
from pathlib import Path
import re

REPORT_LIMIT = 8 * 1024 * 1024
LOG_LIMIT = 2 * 1024 * 1024
STATUS = {
    "INCOMPLETE": "starting",
    "FAIL": "failed",
    "RUNNING": "running",
    "RUNNING_MV_FOCUS": "running",
    "PARTIAL_NATIVE_STARTUP_PROGRESS": "startup-partial",
    "MV_FOCUS_CASES_VERIFIED_NATIVE_REVIEW_PENDING": "mv-observed",
    "BLOCKED_BEFORE_MV": "blocked-before-mv",
    "WRONG_SONG": "wrong-song",
    "OBSERVER_FAILED": "observer-failed",
    "OBSERVER_POISONED": "observer-poisoned",
    "EXPORT_GAME_LOST": "game-lost",
    "RUNTIME_DUMPED": "runtime-observed",
    "RUNTIME_DUMP_PARTIAL": "runtime-partial",
    "RUNTIME_DUMP_FAILED": "runtime-failed",
}
SCENES = {
    "Home": "home",
    "LiveMusicSelect": "song-selection",
    "LiveMvDeckSelect": "mv-deck",
    "LiveMv": "mv-scene",
}
ACTIONS = {
    "language-English": "select-language",
    "language-confirm": "confirm-language",
    "title-start": "start-title",
    "terms-agree": "accept-terms",
}
MILESTONES = {
    "observed_download_settings": "downloadSettingsObserved",
    "observer_installed": "observerInstalled",
    "observer_loaded": "observerLoaded",
    "observer_attached": "observerAttached",
    "primary_failure_recorded": "primaryFailureRecorded",
    "client_bytes_unchanged": "clientBytesUnchanged",
}
TRACE_FILES = {
    "native_ocr_control.py",
    "android_release_smoke.py",
    "disposable_android.py",
    "feature_client_smoke.py",
    "host_go_fixture.py",
    "mvdump_prefs.py",
    "mvdump_sampler.py",
    "mv_export_focus.py",
    "native_download_driver.py",
    "native_music_selection.py",
    "resource_phases.py",
    "rtdump_codec.py",
}
EXCEPTION_CLASSES = {
    "AssertionError",
    "CalledProcessError",
    "ConnectionError",
    "FileNotFoundError",
    "FridaError",
    "KeyError",
    "NativeRunDeadline",
    "OSError",
    "PermissionError",
    "ProcessNotFoundError",
    "RPCException",
    "RuntimeError",
    "ServerNotRunningError",
    "TimeoutError",
    "TimeoutExpired",
    "TypeError",
    "ValueError",
}


def mapped(table, value, default=None):
    return table.get(value, default) if isinstance(value, str) else default


def load_report(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > REPORT_LIMIT:
            return None
        with path.open("rb") as source:
            data = source.read(REPORT_LIMIT + 1)
        if len(data) > REPORT_LIMIT:
            return None
        value = json.loads(data)
        return value if isinstance(value, dict) and value.get("schema_version") == 1 else None
    except (OSError, ValueError, RecursionError):
        return None


def elapsed(value):
    return round(value, 3) if type(value) in (int, float) and 0 <= value <= 10800 else None


def event_value(value):
    if not isinstance(value, dict) or value.get("event") != "qa-primary-failure":
        return None
    kind = value.get("exception_class")
    result = {"exceptionClass": kind if isinstance(kind, str) and kind in EXCEPTION_CLASSES else "other"}
    digest = value.get("traceback_sha256")
    if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
        result["tracebackSHA256"] = digest
    frames = value.get("trace_frames")
    if isinstance(frames, list):
        result["frames"] = [
            {"file": row["filename"], "line": row["line"]}
            for row in frames[-16:]
            if isinstance(row, dict) and isinstance(row.get("filename"), str) and row["filename"] in TRACE_FILES
            and type(row.get("line")) is int and 1 <= row["line"] <= 10000
        ]
    duration = elapsed(value.get("elapsed_seconds"))
    if duration is not None:
        result["elapsedSeconds"] = duration
    checkpoint = value.get("checkpoint_error_class")
    if isinstance(checkpoint, str) and checkpoint in EXCEPTION_CLASSES:
        result["checkpointExceptionClass"] = checkpoint
    return result


def read_primary_failure(path):
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as source:
            size = source.seek(0, 2)
            source.seek(max(0, size - LOG_LIMIT))
            data = source.read(LOG_LIMIT)
        for line in data.splitlines():
            if len(line) > 4096 or not line.startswith(b'{"event":"qa-primary-failure"'):
                continue
            try:
                value = event_value(json.loads(line))
            except (ValueError, RecursionError):
                continue
            if value is not None:
                return value
    except OSError:
        return None
    return None


DOWNLOAD_PHASES = {"settings", "download_wait", "home_wait"}
DOWNLOAD_STATES = {
    "unrecognized", "blocked-settings-regular-light-identity", "blocked-settings-caption-context",
    "blocked-settings-row-layout", "blocked-settings-header-context", "blocked-radio-not-unique",
    "blocked-marker-not-owned-by-one-row", "blocked-scroll-geometry", "settings-radio-clipped",
    "blocked-unselected-radio-not-observed", "settings-full-selected", "settings-light-exclusively-selected",
    "download-complete-candidate", "blocked-complete-without-exact-close", "downloading-observed-progress",
    "downloading-progress-text-unreadable", "unrecognized-download-wait-screen", "native-home-candidate",
    "waiting-for-native-home-candidate", "native-game-download-error",
}


def download_progress(report):
    progress = report.get("native_download_progress")
    if not isinstance(progress, dict):
        return None
    phase, state = progress.get("phase"), progress.get("state")
    return {
        "phase": phase if isinstance(phase, str) and phase in DOWNLOAD_PHASES else "other",
        "state": state if isinstance(state, str) and state in DOWNLOAD_STATES else "other",
        "lightConfirmed": isinstance(report.get("native_light_download_confirmed"), dict),
    }


def summarize(evidence, log):
    result = {
        "schema": "elichika-display01-early-runtime/1",
        "reportAvailable": False,
        "nativeStatus": "unreported",
        "lastObservedStage": "unreported",
    }
    report = load_report(evidence / "native-only-control-report.json")
    if report is not None:
        result["reportAvailable"] = True
        result["nativeStatus"] = mapped(STATUS, report.get("status"), "other")
        duration = elapsed(report.get("elapsed_seconds"))
        if duration is not None:
            result["elapsedSeconds"] = duration
        for key, label in MILESTONES.items():
            if type(report.get(key)) is bool:
                result[label] = report[key]
        actions = report.get("actions")
        if isinstance(actions, list):
            for row in actions:
                key = mapped(ACTIONS, row.get("kind")) if isinstance(row, dict) else None
                if key is not None:
                    result["lastObservedStage"] = key
        if report.get("observed_download_settings") is True:
            result["lastObservedStage"] = "download-settings"
        progress = download_progress(report)
        if progress is not None:
            result["nativeDownload"] = progress
        focus = report.get("mv_export")
        if isinstance(focus, dict):
            result["mvStatus"] = mapped(STATUS, focus.get("status"), "other")
            scenes = focus.get("scenes")
            if isinstance(scenes, list):
                for row in scenes:
                    label = mapped(SCENES, row.get("scene")) if isinstance(row, dict) else None
                    if label is not None:
                        result["lastObservedStage"] = label
    failure = read_primary_failure(log)
    if failure is not None:
        result["primaryFailure"] = failure
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.write_text(json.dumps(summarize(args.evidence, args.log), indent=2) + "\n")
