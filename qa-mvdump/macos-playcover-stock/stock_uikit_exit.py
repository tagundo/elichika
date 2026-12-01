"""Classify private pinned startup receipts using fixed public categories."""

import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import time

from stock_game_attach import own_running_process
from stock_crash_frames import LAST_EXCEPTION_FIELD, public_frame_receipts


REGION = "GL_LOCAL_ORIGINAL_CONTROL"
BUNDLE = "com.klab.lovelive.allstars.global"
EARLY_EXIT = "FAIL_PROCESS_EXITED_BEFORE_VISIBLE_UI"
RELAUNCH_REGION = REGION + "_RELAUNCH"
VERIFIED_LAUNCH = ("bundle_verification_passed", "actual_library_doubleclick_delivered",
                   "post_actual_gui_launch_bundle_verified")
EXACT_LOG = "READ_EXACT_PID_ALLOWLISTED_STARTUP_ONLY"
SCENE_NAMES = ("FBWorkspaceScene", "FBSSceneErrorDomain", "UISceneErrorDomain")
PLAYCOVER = "io.playcover.PlayCover"
PLAYCOVER_APP = Path("/Applications/PlayCover.app")
AX_REJECTIONS = {
    "Accessibility permission is unavailable": "permission_unavailable",
    "Screen capture permission is unavailable": "permission_unavailable",
    "The exact target PID must already be the foreground app": "foreground_unverified",
    "Target PID is absent": "foreground_unverified",
    "Target app must be active and running": "foreground_unverified",
    "No visible layer-zero window": "library_window_unverified",
    "Target window moved during the screenshot": "library_window_unverified",
    "PlayCover window changed": "library_window_unverified",
    "Require exactly one enabled positive-rectangle native AXStaticText": "caption_not_unique",
    "Native AX caption rectangle changed": "caption_unstable",
    "Native AX caption center lies outside": "caption_unstable",
    "Native AX enumeration": "caption_unverified",
    "Native AX/screenshot proof is stale": "caption_unverified",
    "PlayCover changed before second native-AX-derived click": "second_click_blocked",
    "Exact settled PlayCover library owner is unavailable": "retry_library_owner_unverified",
    "Exact settled PlayCover library window is unavailable": "retry_library_window_unverified",
    "Exact settled PlayCover library activation did not stabilize": "retry_activation_unverified",
    "Exact settled PlayCover Workspace open could not verify the same owner": "retry_workspace_open_unverified",
}
FRONT_CATEGORIES = {"expected_playcover", "this_helper", "known_system_ui", "other_app", "none"}
WORKSPACE_OPEN_STATUSES = {"not_needed", "same_pid", "different_owner", "callback_error", "callback_timeout"}
FOREGROUND_PREFIX = "STOCK_LIBRARY_FOREGROUND "
AX_PHASE_PREFIX = "STOCK_LIBRARY_AX "
AX_PHASES = (
    "workspace_handoff", "initial_window", "initial_capture_complete", "initial_window_recheck",
    "initial_caption", "initial_caption_recheck", "fresh_window", "fresh_capture_complete",
    "fresh_window_recheck", "fresh_caption", "fresh_caption_recheck", "click1_preflight",
    "click1_window", "before_click1", "after_click1", "click2_preflight",
    "click2_window", "before_click2", "after_input",
)


def categories(data):
    assertions = set()
    scenes = set()
    for record in data.get("unified_startup", {}).get("records", [])[:160]:
        row = record.get("objc_launch_assertion")
        if isinstance(row, dict):
            if row.get("framework") == "UIKitMacHelper":
                assertions.add("UIKitMacHelperDelegate")
            if row.get("name") == "NSInternalInconsistencyException":
                assertions.add("NSInternalInconsistencyException")
        scene = record.get("scene_creation_failure")
        if isinstance(scene, str) and scene:
            known = {name for name in SCENE_NAMES
                     if re.search(rf"\b{re.escape(name)}\b", scene[:1000], re.IGNORECASE)}
            scenes.update(known or {"scene_creation_generic"})
    return sorted(assertions), sorted(scenes)


_REASON_RULES = (
    ("scene_configuration_missing", r'Info\.plist contained no UIScene configuration dictionary'
     r'(?: \(looking for configuration named "[A-Za-z0-9_(). -]{1,80}"\))?\.?'),
    ("scene_manifest_not_dictionary", r"(?:UIApplicationSceneManifest|UISceneConfigurations)"
     r" (?:must be a|is not a) dictionary\.?"),
    ("delegate_window_property_required", r"The (?:app|application|scene) delegate must implement the window"
     r" property if it wants to use a main storyboard file\.?"),
    ("appkit_window_main_thread", r"NSWindow drag regions should only be invalidated on the Main Thread!"),
)
_SCENE_EXCEPTION_LINE = re.compile(
    r"""^(?:\*\*\* )?Terminating app due to uncaught exception (['"])NSInternalInconsistencyException\1, """
    r"""reason: (['"])([^\r\n]{1,480})\2\s*$"""
)
_MAC_SCENE_ASSERTION = re.compile(r"^-\[UINSApplicationDelegate [A-Za-z0-9_:]*(?:Scene|scene)[A-Za-z0-9_:]*\]$")


def _uikit_reason_family(assertion):
    if not isinstance(assertion, dict):
        return None
    if assertion.get("framework") == "UIKitMacHelper":
        method = assertion.get("assertion_method")
        if isinstance(method, str) and len(method) <= 256 and _MAC_SCENE_ASSERTION.fullmatch(method):
            return "mac_compatibility_delegate_scene_assertion"
    if assertion.get("name") != "NSInternalInconsistencyException":
        return None
    reason = assertion.get("reason")
    if not isinstance(reason, str) or len(reason) > 480:
        return None
    return next((family for family, pattern in _REASON_RULES if re.fullmatch(pattern, reason)), None)


def _exact_uikit_assertions(data, pid):
    """Read assertions from the existing private exact-original-process projection."""
    if (type(pid) is not int or pid <= 0 or type(data.get("pid")) is not int or data["pid"] != pid or
            data.get("bundle_identifier") != BUNDLE or data.get("executable") != "global" or
            data.get("raw_log_contents_exported") is not False):
        return
    unified = data.get("unified_startup")
    if isinstance(unified, dict) and unified.get("status") == EXACT_LOG and isinstance(unified.get("records"), list):
        for row in unified["records"][:160]:
            if not isinstance(row, dict):
                continue
            yield row.get("objc_launch_assertion")
            # The pinned reader puts scene-related exception lines in this lane before its
            # ordinary assertion parser. A standalone scene warning does not qualify.
            line = row.get("scene_creation_failure")
            match = _SCENE_EXCEPTION_LINE.fullmatch(line) if isinstance(line, str) and len(line) <= 600 else None
            if match is not None:
                yield {"name": "NSInternalInconsistencyException", "reason": match[3]}
    crashes = data.get("crashes")
    if isinstance(crashes, list):
        for crash in crashes[:32]:
            if not isinstance(crash, dict) or crash.get("executable") != "global" or crash.get("bundle_identifier") not in (None, BUNDLE):
                continue
            # This stack field is generated only after the original image UUID check.
            postmortems = public_frame_receipts((crash,), pid)
            if not any("uikit_scene" in row.get(LAST_EXCEPTION_FIELD, ()) for row in postmortems):
                continue
            assertions = crash.get("objc_launch_assertions")
            if isinstance(assertions, list):
                yield from assertions[:16]


def exact_uikit_reason_families(data, pid):
    return {family for assertion in _exact_uikit_assertions(data, pid)
            if (family := _uikit_reason_family(assertion)) is not None}


# These are subject mentions, with UIKit's API names kept separate from reasons
# established by the stricter whole-phrase classifier above.
_ASSERTION_SUBJECTS = tuple((subject, re.compile(r"(?<![\w./@=-])(?:" + names + r")(?![\w./@-])", re.I))
                            for subject, names in (
    ("scene", r"UIScene|UIWindowScene|FBSScene|FBWorkspaceScene|UISceneLifecycleMultiplexer|scene"),
    ("session", r"UISceneSession|UIWindowSceneSessionRoleApplication|UIWindowSceneSessionRoleExternalDisplay"
                r"|scene session|session role|session"),
    ("manifest", r"UIApplicationSceneManifest|UISceneConfigurations?|scene configuration|scene manifest|manifest"),
    ("window", r"UIWindow|NSWindow|window"),
    ("display", r"UIScreen|NSScreen|CGDisplay(?:Mode)?|display|screen"),
    ("orientation", r"UIInterfaceOrientation(?:Mask)?(?:LandscapeLeft|LandscapeRight|Landscape|PortraitUpsideDown|Portrait)?"
                    r"|UIDeviceOrientation|CGDisplayRotation|orientation|landscape|portrait"),
))


def exact_uikit_assertion_subjects(data, pid):
    subjects = set()
    for assertion in _exact_uikit_assertions(data, pid):
        if not isinstance(assertion, dict) or assertion.get("name") != "NSInternalInconsistencyException":
            continue
        reason = assertion.get("reason")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000 or "\n" in reason or "\r" in reason:
            continue
        matched = {subject for subject, pattern in _ASSERTION_SUBJECTS if pattern.search(reason)}
        subjects.update(matched or {"unclassified"})
    return subjects


def should_relaunch(base, folder):
    pid = base.get("actual_pid")
    if (base.get("region") != REGION or base.get("role") != "original-control" or
            base.get("bundle_id") != BUNDLE or base.get("status") != EARLY_EXIT or
            base.get("actual_playcover_import") is not True or
            not all(base.get(field) is True for field in VERIFIED_LAUNCH) or
            base.get("process_alive_after_observation") is not False or
            type(pid) is not int or pid <= 0):
        return False
    path = folder / "startup-early-exit" / "startup-diagnostic.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    if (data.get("pid") != pid or data.get("bundle_identifier") != BUNDLE or
            data.get("raw_log_contents_exported") is not False or data.get("crashes") or
            data.get("unified_startup", {}).get("status") != EXACT_LOG):
        return False
    assertions, scenes = categories(data)
    return bool(assertions and scenes)


def refresh_library(pc, bundle, host_state, command, wait_for):
    if (pc, bundle) != (PLAYCOVER_APP, PLAYCOVER):
        raise ValueError("Expected the pinned PlayCover application")

    def current():
        state = host_state(bundle)
        apps = state.get("applications")
        if (state.get("error") or not isinstance(apps, list) or len(apps) > 1 or
                any(item.get("bundle_identifier") != bundle or item.get("bundle_path") != str(pc) or
                    type(item.get("pid")) is not int or item["pid"] <= 0 for item in apps)):
            raise ValueError("PlayCover library process identity is ambiguous")
        return apps[0] if apps else None

    old = current()
    prior = old["pid"] if old is not None else None
    if prior is not None:
        os.kill(prior, signal.SIGTERM)
        if not wait_for(lambda: current() is None, 10):
            raise ValueError("Prior PlayCover library process remains registered")
        prior_process = command(["/bin/ps", "-p", prior, "-o", "pid="])
        if prior_process["code"] != 1 or prior_process.get("stdout", "").strip():
            raise ValueError("Prior PlayCover library process exit could not be verified")

    if command(["/usr/bin/open", "-a", pc])["code"] != 0:
        raise ValueError("Ordinary PlayCover open failed")

    def fresh():
        app = current()
        return app if app and app["pid"] != prior and app.get("windows") else None

    app = wait_for(fresh, 30)
    if app is None:
        raise ValueError("Fresh PlayCover library window was not observed")
    return {"prior_library_pid": prior, "fresh_library_pid": app["pid"]}


def refreshed_library_verified(receipt):
    old = receipt.get("prior_library_pid")
    fresh = receipt.get("fresh_library_pid")
    return ((old is None or type(old) is int and old > 0) and type(fresh) is int and
            fresh > 0 and fresh != old and receipt.get("settled_library_pid") == fresh and
            receipt.get("PlayCover_restarted") is (old is not None))


def settled_library_window_id(app):
    visible = [row for row in app["windows"] if row.get("kCGWindowLayer") == 0 and
               row.get("kCGWindowBounds", {}).get("Width", 0) > 50]
    if len(visible) == 1 and visible[0].get("kCGWindowName") == "App Library":
        identifier = visible[0].get("kCGWindowNumber")
        if type(identifier) is int and 0 < identifier <= 0xFFFFFFFF:
            return identifier
    raise ValueError("Expected the sole settled PlayCover App Library window")


def library_launch_diagnostic(result):
    delivered = result.get("actual_library_doubleclick_delivered")
    if delivered is True:
        return "doubleclick_delivered"
    if delivered is not False:
        return "not_reached"
    command = result.get("launch", {})
    if command.get("error") == "timeout":
        return "helper_timed_out"
    stderr = command.get("stderr", "")
    prefix = "AXPlayCoverLaunch failed: "
    for line in stderr.splitlines():
        if line.startswith(prefix):
            reason = line[len(prefix):]
            return next((category for start, category in AX_REJECTIONS.items() if reason.startswith(start)),
                        "helper_rejected")
    return "helper_unverified"


def library_foreground_diagnostic(folder):
    try:
        command = json.loads((folder / "normal-launch.json").read_text())
    except (OSError, ValueError):
        return {}
    stderr = command.get("stderr", "") if isinstance(command, dict) else ""
    if not isinstance(stderr, str):
        return {}
    rows = [line[len(FOREGROUND_PREFIX):] for line in stderr.splitlines()
            if line.startswith(FOREGROUND_PREFIX) and len(line) <= 256]
    if len(rows) != 1:
        return {}
    try:
        receipt = json.loads(rows[0])
    except ValueError:
        return {}
    enums = {"before": FRONT_CATEGORIES, "after": FRONT_CATEGORIES, "workspace_open": WORKSPACE_OPEN_STATUSES}
    if (not isinstance(receipt, dict) or set(receipt) != set(enums) | {"stable_peak", "target_active"} or
            not all(isinstance(receipt[key], str) and receipt[key] in allowed for key, allowed in enums.items()) or
            type(receipt["stable_peak"]) is not int or not 0 <= receipt["stable_peak"] <= 3 or
            type(receipt["target_active"]) is not bool):
        return {}
    return receipt


def library_ax_diagnostic(folder):
    try:
        command = json.loads((folder / "normal-launch.json").read_text())
    except (OSError, ValueError):
        return []
    stderr = command.get("stderr") if isinstance(command, dict) else None
    if not isinstance(stderr, str):
        return []
    phases = []
    last = -1
    for line in stderr.splitlines():
        if not line.startswith(AX_PHASE_PREFIX):
            continue
        fields = line[len(AX_PHASE_PREFIX):].split()
        if len(fields) != 2 or fields[0] not in AX_PHASES or fields[1] not in FRONT_CATEGORIES:
            continue
        phase, front = fields
        index = AX_PHASES.index(phase)
        if index <= last:
            return []
        phases.append({"phase": phase, "front": front})
        last = index
    return phases


def has_posted_retry_click(folder, playcover_pid, window_id, since):
    path = folder / "actual-library-doubleclick" / "stock-click-1-posted.json"
    try:
        if path.is_symlink() or path.stat().st_size > 256:
            return False
        row = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(row, dict) or set(row) != {"click", "playcover_pid", "window_id", "posted_at"}:
        return False
    posted = row["posted_at"]
    return (all(type(row[key]) is int for key in ("click", "playcover_pid", "window_id")) and
            (row["click"], row["playcover_pid"], row["window_id"]) == (1, playcover_pid, window_id) and
            type(posted) in (int, float) and math.isfinite(posted) and
            since <= posted <= min(since + 45, time.time()))


def verified_live_retry_game(state, app, alias, executable):
    apps = state.get("applications")
    if state.get("error") or not isinstance(apps, list) or len(apps) != 1:
        return None
    [live] = apps
    pid = live.get("pid")
    if (live.get("bundle_identifier") != BUNDLE or type(pid) is not int or pid <= 0 or
            live.get("bundle_path") not in (str(app), str(alias)) or
            not isinstance(live.get("executable_url"), str) or not live["executable_url"]):
        return None
    try:
        if (Path(live["executable_url"]).resolve(strict=True) == executable.resolve(strict=True)
                and own_running_process(pid)):
            return apps
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass
    return None


def reuse_verified(result, folder):
    if (result.get("region") != RELAUNCH_REGION or result.get("base_region") != REGION or
            result.get("reuse_previous_install") is not True or
            result.get("reimport_performed") is not False or
            result.get("existing_import_binding") != {
                "region": REGION, "sha256": result.get("sha256"),
                "prelaunch_verification_required_again": True,
                "postlaunch_verification_required_again": True,
            }):
        return False
    try:
        receipt = json.loads((folder / "same-install-no-reimport.json").read_text())
    except (OSError, ValueError):
        return False
    return (receipt.get("original_import_region") == REGION and receipt.get("import_called") is False
            and refreshed_library_verified(receipt))
