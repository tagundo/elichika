"""Export only allowlisted navigation evidence for the Display_02 original fixture."""
import argparse
import json
from pathlib import Path
import re
from runpy import run_path


SHARED = run_path(str(Path(__file__).resolve().parent.parent / "camera-witness" / "early-runtime-status.py"))
MUSIC_INPUT_STATUSES = {
    "typed-music-hit-unavailable", "typed-music-scene-changed", "typed-music-surface-unverified",
    "typed-music-hit-unstable", "typed-music-target-unavailable", "typed-music-hit-confirmed",
    "typed-music-probe-failed",
}
CAPTURE_REASONS = {
    "original target Live scene was not reached": "target-mv-not-reached",
    "display02-selection-unconfirmed": "typed-song-selection-unconfirmed",
    "display02-adjustment-unresolved": "typed-song-adjustment-unresolved",
}
BLOCKERS = (
    (r"Song 10016 is listed but not playable \(IsPlayable=(False|None)\)", "song-not-playable"),
    (r"Song 10016 not in the song list after \d{1,4} search steps \(\d{1,4} songs seen, \d{1,4} steps without a new one\)", "song-not-found"),
    (r"Song 10016 was not the selected song after \d{1,2} taps", "song-selection-unconfirmed"),
    (r"Song 10016: the MV Download label did not respond to 3 taps", "mv-download-unresponsive"),
    (r"Song 10016 selected but no hittable MV or download control \(\d{1,4} loops\)", "mv-control-unavailable"),
    (r"MV deck LiveMasterId \d{1,6} differs from MV_EXPORT_LIVE 10016", "wrong-mv-deck"),
)


def summary(evidence):
    report = SHARED["load_report"](evidence / "native-only-control-report.json")
    result = {
        "schema": "elichika-display02-navigation/1",
        "reportAvailable": report is not None,
        "targetReportAvailable": False,
    }
    focus = report.get("mv_export") if report is not None else None
    if not isinstance(focus, dict) or type(focus.get("target_live")) is not int or focus["target_live"] != 10016:
        return result
    result["targetReportAvailable"] = True
    statuses = SHARED["STATUS"] | {"EARLY_CAPTURE_FAILED": "early-capture-failed"}
    result["mvStatus"] = SHARED["mapped"](statuses, focus.get("status"), "other")
    selection = focus.get("mv_selection")
    if isinstance(selection, dict):
        for key in ("music", "deck"):
            branch = selection.get(key)
            if isinstance(branch, dict) and type(branch.get("verified")) is bool:
                result[key + "Verified"] = branch["verified"]
        status = selection.get("musicInputStatus")
        if isinstance(status, str) and status in MUSIC_INPUT_STATUSES:
            result["musicInputStatus"] = status
    reason = focus.get("blocked_reason")
    if isinstance(reason, str) and len(reason) <= 200:
        result["blocker"] = next((category for pattern, category in BLOCKERS if re.fullmatch(pattern, reason)), "other")
    capture = focus.get("early_camera_capture")
    if isinstance(capture, dict) and capture.get("case") == "display02" and capture.get("window") == "display02-5182":
        category = SHARED["mapped"](CAPTURE_REASONS, capture.get("reason"))
        if category is not None:
            result["earlyCapture"] = category
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.write_text(json.dumps(summary(args.evidence), indent=2) + "\n")
