"""Classify private pinned startup receipts using fixed public categories."""

import json
import re


REGION = "GL_LOCAL_ORIGINAL_CONTROL"
BUNDLE = "com.klab.lovelive.allstars.global"
EARLY_EXIT = "FAIL_PROCESS_EXITED_BEFORE_VISIBLE_UI"
RELAUNCH_REGION = REGION + "_RELAUNCH"
VERIFIED_LAUNCH = ("bundle_verification_passed", "actual_library_doubleclick_delivered",
                   "post_actual_gui_launch_bundle_verified")
EXACT_LOG = "READ_EXACT_PID_ALLOWLISTED_STARTUP_ONLY"
SCENE_NAMES = ("FBWorkspaceScene", "FBSSceneErrorDomain", "UISceneErrorDomain")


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
    return (receipt.get("original_import_region") == REGION and
            receipt.get("import_called") is False and receipt.get("PlayCover_restarted") is False)
