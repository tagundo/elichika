#!/usr/bin/env python3
"""Measure the on-screen original MV viewport of the unmodified signed Android app."""

import argparse
from hashlib import sha256
from itertools import pairwise
import json
from pathlib import Path
import re
import time

from PIL import Image, ImageChops

from editor_transport_qa import APP, Device, ensure, position, wait_for
from install_mv_song_pack_qa import (
    catalog, device_hashes, forwarded, installed_apk, pack_identity, ready_tool, start_install, upload_for_stage,
    verify_catalog,
)
from repro_signed_mv_0540 import (
    configure_picker, find, label, model_errors_from_ui, picker_tree_state, reenter_mv_tab, restore_editor,
    summarize_log, ui_tree,
)

PLAY = ("Play", "재생", "再生")
IDLE_ORIGINAL = ("Open native MV", "Open original preview", "원본 엔진으로 열기", "原本プレビューを開く")
TIMELINE = re.compile(r"(?<!\d)(\d+):(\d+(?:\.\d+)?)\s*/\s*1:50(?:\.\d+)?(?!\d)")
COSTUME = re.compile(r"Original MV costumes deck=(\d+) members=([0-9,:]+)")


def variation(image):
    colors = image.resize((96, 54), Image.Resampling.BOX).quantize(colors=64).getcolors(maxcolors=64)
    return len(colors or ())


def difference(first, later):
    mask = ImageChops.difference(first, later).convert("L").point(lambda value: int(value >= 12) * 255)
    return round(mask.histogram()[255] / (mask.width * mask.height), 4)


def timeline_at(device):
    for node in ui_tree(device):
        match = TIMELINE.search(label(node))
        if match:
            return int(match[1]) * 60 + float(match[2])
    return None


def tap_ready(device, selector, labels):
    control = find(ui_tree(device), selector, labels, lambda node: node.get("enabled") == "true")
    if control is not None:
        device.run("shell", "input", "tap", *map(str, position(control)))
        return True
    return False


def visible_worker(device, pid):
    events = summarize_log(device)
    ensure(not events.get("workerFailed") and not model_errors_from_ui(device),
           "The real app reported an original renderer or model failure")
    worker = device.renderer_pid(pid)
    if not worker or not events.get("ownerFrame") or not events.get("unityFirstFrame"):
        return None
    if not events.get("unityOriginalScene"):
        return None
    bounds = device.worker_viewport(pid)
    return (worker, bounds, events) if bounds else None


def capture_frames(device, pid, viewport, output, label_prefix, count):
    result = []
    x, y, width, height = viewport
    ensure(width >= 160 and height >= 90, "Original preview rectangle is unexpectedly small")
    for index in range(count):
        path = output / f"{label_prefix}-{index}.png"
        if index:
            time.sleep(.85)
        ensure(device.worker_viewport(pid) == viewport, "The original viewport moved during physical display capture")
        ensure(device.capture_preview(path, pid), "Android could not capture the actual app screen")
        with Image.open(path) as picture:
            ensure(0 <= x < x + width <= picture.width and 0 <= y < y + height <= picture.height,
                   "The player reported bounds outside the real display")
            inner = picture.convert("RGB").crop((x + width // 12, y + height // 12, x + width * 11 // 12,
                                                 y + height * 11 // 12))
        result.append((sha256(inner.tobytes()).hexdigest(), variation(inner), inner))
    changes = [difference(old[2], new[2]) for old, new in pairwise(result)]
    return {"viewport": list(viewport), "frames": [frame[0] for frame in result],
            "colorBins": [frame[1] for frame in result], "differingPixelFraction": changes}


def assert_moving(samples):
    return min(samples["colorBins"]) >= 18 and sum(change >= .002 for change in samples["differingPixelFraction"]) >= 2


def verify(device, args, result):
    def booted():
        device.run("connect", args.serial, required=False)
        return device.run("shell", "getprop", "sys.boot_completed", required=False).strip() == "1"

    wait_for("the clean Android ARM64 guest", booted, 180)
    ensure(device.platform()["abi"] == "arm64-v8a", "The Android guest is not ARM64")
    ensure(not device.run("shell", "pm", "path", APP, required=False).strip(),
           "Android already contained Elichika")
    device.run("install", "--abi", "arm64-v8a", "--no-streaming", str(args.apk), timeout=150)
    installed_apk(device, args.apk_sha256)
    result["installedApkSha256"] = args.apk_sha256
    device.run("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    device.run("shell", "appops", "set", "--uid", APP, "MANAGE_EXTERNAL_STORAGE", "allow")
    pid = restore_editor(device)
    package = pack_identity(args.pack, args.pack_sha256)
    result["phase"] = "stage-file-open"
    with forwarded(device, 8770) as editor, forwarded(device, 8772) as admin:
        wait_for("the Stage file import server", lambda: ready_tool(admin), 300)
        ensure(not catalog(editor), "The clean app already had the 0540 registration")
        path = upload_for_stage(editor, args.pack, package)
        receipt = {}
        start_install(admin, editor, path, stage_open=True, receipt=receipt)
        verify_catalog(catalog(editor))
        user = device.run("shell", "cmd", "activity", "get-current-user").strip()
        ensure(user.isdecimal(), "Could not identify the Android app owner")
        root = f"/data/user/{user}/{APP}/files"
        device_hashes(device, root, package)
    result["installedPackSha256"] = package["sha256"]
    result["installedPayloadHashesMatch"] = True
    result["phase"] = "stage-picker"
    reenter_mv_tab(device)
    configure_picker(device, False, result["picker"])
    result["phase"] = "native-first-frame"

    # Only use a real Stage control if this build does not open its preferred
    # renderer automatically. The original worker and exact scene must then agree.
    try:
        worker, viewport, events = wait_for("the original Unity app-owned 0540 viewport",
                                            lambda: visible_worker(device, pid), 155, interval=1)
    except RuntimeError:
        if not tap_ready(device, "mv-native-open", IDLE_ORIGINAL):
            raise
        worker, viewport, events = wait_for("the original Unity 0540 viewport after the Stage control",
                                            lambda: visible_worker(device, pid), 100, interval=1)
    result["events"] = events
    device.require_same_apk_uid(pid, worker)
    ensure(all(device.original_engine(pid).values()), "The native VM was not drawing in the Elichika owner task")
    result["nativeWorkerMapped"] = sorted(device.original_mappings(worker))
    ensure(set(result["nativeWorkerMapped"]) == {"libunity.so", "libil2cpp.so"},
           "The original Unity libraries were not mapped in Elichika's worker")
    result["firstTimelineSeconds"] = timeline_at(device)
    result["phase"] = "native-visible-motion"
    ensure(any(APP in focus for focus in device.window_focus()), "The actual Elichika Stage lost Android window focus")
    first = capture_frames(device, pid, viewport, args.frames, "captured", 4)
    result["firstCapture"] = first
    if not assert_moving(first):
        ensure(tap_ready(device, "mv-play", PLAY), "The Stage play control was unavailable for a motion check")
        result["playTapped"] = True
        time.sleep(.4)
        first = capture_frames(device, pid, viewport, args.frames, "playing", 4)
        result["playbackCapture"] = first
    ensure(assert_moving(first), "The actual original viewport did not show nonblank moving display pixels")
    result["finalTimelineSeconds"] = timeline_at(device)
    ensure(device.renderer_pid(pid) == worker, "The original player changed during physical screen capture")
    costumes = COSTUME.findall(device.native_mv_log(worker))
    result["nativeSelectedNico"] = any("9:400092002" in members.split(",") for _, members in costumes)
    result["nativeCostumeDecks"] = sorted({int(deck) for deck, _ in costumes})
    result["phase"] = "verified"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--apk-sha256", required=True)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--pack-sha256", required=True)
    parser.add_argument("--frames", type=Path, required=True)
    args = parser.parse_args()
    args.frames.mkdir(mode=0o700)
    device = Device("adb", args.serial, isolated_editor=True)
    result = {"phase": "install", "picker": {}, "actorPixelIdentity": "not measured by the signed app"}
    try:
        verify(device, args, result)
    except Exception:
        if device.pid():
            result["controls"] = picker_tree_state(device)
            result["uiErrors"] = model_errors_from_ui(device)
            result["lastEvents"] = summarize_log(device)
        raise
    finally:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
