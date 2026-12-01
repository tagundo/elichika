"""Launch one passive exact-owner probe and publish fixed categories only."""

import json
import subprocess

from stock_uikit_exit import BUNDLE, REGION, RELAUNCH_REGION, VERIFIED_LAUNCH, verified_live_retry_game


RECEIPT = "stock-launch-lifecycle.json"
SAMPLES = {"observed", "not_observed", "unavailable"}
END = {"alive_at_probe_deadline", "terminated_during_probe", "owner_unavailable", "owner_changed"}


def start_lifecycle(observed, running, folder, build, app, alias, installed_info, original_sha):
    if (observed.get("role") != "original-control" or observed.get("sha256") != original_sha or
            observed.get("region") not in (REGION, RELAUNCH_REGION) or
            observed.get("bundle_id") != BUNDLE or installed_info.get("CFBundleExecutable") != "global" or
            type(running) is not list or len(running) != 1 or type(running[0]) is not dict or
            not all(observed.get(key) is True for key in (
                "bundle_verification_passed", "pinned_standard_playtools_verified",
                "actual_library_doubleclick_delivered"))):
        return None
    try:
        owned = verified_live_retry_game({"applications": running}, app, alias, app / "global")
        if not owned or owned[0]["pid"] != observed.get("actual_pid") or (folder / RECEIPT).exists():
            return None
        return subprocess.Popen([str(build / "HostEvidence"), "--stock-launch-lifecycle",
                                 str(owned[0]["pid"]), BUNDLE, str(app), str(alias), str(folder / RECEIPT)],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def stop_lifecycle(worker):
    if worker is not None:
        try:
            if worker.poll() is None:
                worker.kill()
            worker.wait(timeout=1)
        except (OSError, subprocess.SubprocessError):
            pass


def public_lifecycle(folder, observed, original_sha):
    pid = observed.get("actual_pid")
    if (observed.get("role") != "original-control" or observed.get("sha256") != original_sha or
            observed.get("region") not in (REGION, RELAUNCH_REGION) or observed.get("bundle_id") != BUNDLE or
            type(pid) is not int or pid <= 0 or
            not all(observed.get(key) is True for key in
                    (*VERIFIED_LAUNCH, "pinned_standard_playtools_verified"))):
        return {}
    try:
        with (folder / RECEIPT).open("rb") as source:
            raw = source.read(257)
        if len(raw) > 256:
            return {}
        row = json.loads(raw)
    except (OSError, ValueError, UnicodeError):
        return {}
    if (type(row) is not dict or set(row) != {"end", "window", "foreground"} or
            not all(type(row[name]) is str and row[name] in allowed for name, allowed in
                    (("end", END), ("window", SAMPLES), ("foreground", SAMPLES)))):
        return {}
    return row
