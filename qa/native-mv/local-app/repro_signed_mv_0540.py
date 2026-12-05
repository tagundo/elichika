#!/usr/bin/env python3
"""Exercise the exact signed APK through Android accessibility and report safe diagnostics."""

import argparse
from collections import Counter
from collections.abc import Callable
import json
from pathlib import Path
import re
import time
from xml.etree import ElementTree

from editor_transport_qa import APP, Device, ensure, position, wait_for
from install_mv_song_pack_qa import (
    catalog, forwarded, installed_apk, pack_identity, ready_tool, start_install, upload_for_stage,
    verify_catalog,
)

LOAD_GAME = ("Load MV from game", "게임에서 MV 불러오기", "ゲームからMVを読み込む")
LOAD_MV = ("Load MV", "MV 불러오기", "MVを読み込む")
SEARCH = ("Search MVs", "MV 검색", "MVを検索")
COSTUME = ("Customize", "커스터마이즈", "カスタマイズ")
MODEL_TAB = ("3D Model", "3D Models", "3D 모델", "3Dモデル")
ORIGINAL_DECK = ("Original", "오리지널", "オリジナル")
EVENTS = {
    "packPreparationStarted": r"MV_EDITOR native preview pack preparation started",
    "packPreparationCount": r"MV_EDITOR native preview packs prepared count=(\d+)",
    "workerConnected": r"MV_(?:EDITOR WORKER|WORKER) CONNECTED",
    "unityOriginalScene": r"MV_EDITOR SCENE_READY GL live 93000\b",
    "unityFirstFrame": r"MV_WORKER ORIGINAL_FIRST_FRAME",
    "ownerFrame": r"MV_EDITOR WORKER_FIRST_FRAME",
    "workerFailed": r"MV_EDITOR (?:FAILED|private Unity worker failed)",
    "bodyLoadError": r"(?:failed|unable|could not)[^\n]{0,48}(?:body|character|suit|costume)[^\n]{0,22}(?:asset|model|load)"
                     r"|(?:body|character|suit|costume)[^\n]{0,28}(?:asset|model)[^\n]{0,38}(?:failed|missing)",
}


def ui_tree(device):
    path = "/data/local/tmp/elichika-signed-mv-check.xml"
    device.run("shell", "uiautomator", "dump", path, timeout=12, required=False)
    xml = device.run("shell", "cat", path, timeout=5, required=False)
    device.run("shell", "rm", "-f", path, required=False)
    try:
        return tuple(ElementTree.fromstring(xml).iter("node"))
    except ElementTree.ParseError:
        return ()


def label(node):
    return node.get("text") or node.get("content-desc", "")


def has_id(node, element):
    return node.get("resource-id", "").rsplit("/", 1)[-1] == element


def find(nodes, element, labels=(), check=None):
    for node in nodes:
        if ((element and has_id(node, element)) or label(node) in labels) and (check is None or check(node)):
            if position(node):
                return node
    return None


def click(device, name, finder: Callable, seconds=45):
    node = wait_for(name, lambda: finder(ui_tree(device)), seconds, lambda target: target is not None)
    device.run("shell", "input", "tap", *map(str, position(node)))
    return node


def configure_picker(device, use_original, result):
    result["step"] = "openCatalog"
    click(device, "the 3D MV catalog button",
          lambda nodes: find(nodes, "mv-import-game", LOAD_GAME))
    def editable(node):
        return node.get("class") == "android.widget.EditText"

    result["step"] = "focusSearchField"
    click(device, "the 3D MV search field", lambda nodes:
          find(nodes, "mv-game-search", SEARCH, check=editable) or
          next((node for node in nodes if editable(node) and position(node)), None))
    result["step"] = "enterSearch"
    device.run("shell", "input", "text", "93000")
    wait_for("the registered song ID typed into the real search field",
             lambda: any(editable(node) and node.get("text") == "93000" for node in ui_tree(device)), 20)
    keyboard = device.run("shell", "dumpsys", "input_method", timeout=8, required=False)
    if "mInputShown=true" in keyboard:
        device.run("shell", "input", "keyevent", "KEYCODE_BACK")
    result["step"] = "filteredSong"
    # The exact numeric catalog search puts the matching entry into the
    # selection. Some WebView versions omit the selected spinner label.
    def showed_target(nodes):
        return any(re.search(r"\b(?:9300001|93000)\b", label(node)) for node in nodes if not editable(node))

    nodes = ui_tree(device)
    result["pickerExposesSongIdentity"] = showed_target(nodes)
    if use_original:
        result["step"] = "selectOriginalDeck"
        click(device, "the native catalog costume deck selector",
              lambda nodes: find(nodes, "mv-game-deck", COSTUME + ORIGINAL_DECK))
        click(device, "the Original costume deck",
              lambda nodes: find(nodes, "", ORIGINAL_DECK))
    deck_label = next((label(node) for node in ui_tree(device) if has_id(node, "mv-game-deck")), "")
    result["step"] = "loadMv"
    click(device, "the genuine Load MV action", lambda nodes: find(
        nodes, "mv-game-load", LOAD_MV, check=lambda node: node.get("enabled") == "true"))
    return deck_label in ORIGINAL_DECK


def restore_editor(device):
    device.launch_editor()
    pid = wait_for("the signed Android editor process", device.pid, 90)
    node = wait_for("the real Android 3D MV tab", device.tab_position, 150)
    device.run("shell", "input", "tap", *map(str, node))
    return pid


def reenter_mv_tab(device):
    # The initial tab may have been selected while the embedded server was still booting.
    model = next((node for node in ui_tree(device) if label(node) in MODEL_TAB and position(node)), None)
    if model is not None:
        device.run("shell", "input", "tap", *map(str, position(model)))
    node = wait_for("the ready Android 3D MV tab", device.tab_position, 40)
    device.run("shell", "input", "tap", *map(str, node))


def picker_tree_state(device):
    nodes = ui_tree(device)
    return {
        "nodes": len(nodes),
        "webViews": sum(node.get("class") == "android.webkit.WebView" for node in nodes),
        "mvTabsSelected": sum(label(node) == "3D MV" and node.get("selected") == "true" for node in nodes),
        "recognizableControls": sorted({
            node.get("resource-id", "").rsplit("/", 1)[-1] for node in nodes
            if re.fullmatch(r"(?:[a-zA-Z0-9._:/]+/)?(?:mv|viewer)-[a-z0-9-]+", node.get("resource-id", ""))
        })[:40],
        "mvButtonLabels": [label(node) for node in nodes if label(node) in LOAD_GAME + LOAD_MV + SEARCH],
        "focused": sum(node.get("focused") == "true" for node in nodes),
        "form": [
            {"kind": node.get("class").rsplit(".", 1)[-1], "bounds": node.get("bounds"),
             "selected": node.get("selected") == "true", "focused": node.get("focused") == "true",
             "typedSong": node.get("text") == "93000", "hasContents": bool(node.get("text"))}
            for node in nodes if node.get("class", "") in ("android.widget.EditText", "android.widget.Spinner")
        ],
        "editorFocused": any(APP in focus for focus in device.window_focus()),
    }


def summarize_log(device):
    line_buffer = device.run("logcat", "-d", "-b", "main", "-t", "4500", "-v", "brief",
                             "-s", "ElichikaNativeMV:I", "Unity:W", timeout=12, required=False)
    events = {}
    for key, pattern in EVENTS.items():
        matches = re.findall(pattern, line_buffer, re.IGNORECASE)
        events[key] = int(matches[-1]) if key == "packPreparationCount" and matches else bool(matches)
    return events


def model_errors_from_ui(device):
    counts = Counter()
    for node in ui_tree(device):
        message = label(node)
        if re.search(r"캐릭터.*(못|실패)|モデル.*失敗|character model.*(fail|could not)|could not load.*model",
                     message, re.IGNORECASE):
            counts["memberLoadError"] += 1
        if re.search(r"원본 MV 엔진이 응답하지|engine did not respond", message, re.IGNORECASE):
            counts["workerTimeout"] += 1
    return dict(counts)


def reproduce(device, use_original):
    device.run("logcat", "-c", "-b", "main", required=False)
    result = {"requestedDeck": "explicitOriginal" if use_original else "unchangedDefault",
              "stage": "picker", "bodyVisibility": "unverifiedByProductionTelemetry"}
    phase_end = time.monotonic() + 220
    try:
        reenter_mv_tab(device)
        result["pickerObservedOriginal"] = configure_picker(device, use_original, result)
        result["stage"] = "opening"
        while time.monotonic() < phase_end:
            result["events"] = summarize_log(device)
            result["uiErrors"] = model_errors_from_ui(device)
            if result["events"]["ownerFrame"] or result["events"]["workerFailed"] or result["uiErrors"]:
                break
            time.sleep(3)
        result["stage"] = "observed" if time.monotonic() < phase_end else "playbackTimeout"
    except Exception as error:
        result["failureType"] = type(error).__name__
        result["pickerTree"] = picker_tree_state(device)
        result["events"] = summarize_log(device)
        result["uiErrors"] = model_errors_from_ui(device)
    print(json.dumps(result, sort_keys=True, ensure_ascii=False), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--apk-sha256", required=True)
    parser.add_argument("--pack", type=Path, required=True)
    args = parser.parse_args()
    device = Device("adb", args.serial)

    def booted():
        device.run("connect", args.serial, required=False)
        return device.run("shell", "getprop", "sys.boot_completed", required=False).strip() == "1"

    wait_for("the disposable ARM64 Android boot", booted, 180)
    ensure(device.platform()["abi"] == "arm64-v8a", "The disposable device is not Android ARM64")
    ensure(not device.run("shell", "pm", "path", APP, required=False).strip(),
           "The Android device already has a copy of Elichika")
    device.run("install", "--abi", "arm64-v8a", "--no-streaming", str(args.apk), timeout=150)
    installed_apk(device, args.apk_sha256)
    device.run("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    device.run("shell", "appops", "set", "--uid", APP, "MANAGE_EXTERNAL_STORAGE", "allow")
    restore_editor(device)
    with forwarded(device, 8770) as editor, forwarded(device, 8772) as admin:
        wait_for("the signed app's Stage file importer", lambda: ready_tool(admin), 300)
        ensure(not catalog(editor), "The disposable device already registered song 0540")
        package = pack_identity(args.pack, "1d7fdb8bfa2fab89e87fecb968de02f220e7d7a2f31ba39072a172cdd0cb01f5")
        path = upload_for_stage(editor, args.pack, package)
        receipt = {}
        start_install(admin, editor, path, stage_open=True, receipt=receipt)
        verify_catalog(catalog(editor))
        print("Exact .7 APK and 0540 pack installed and catalog identities verified", flush=True)

    default = reproduce(device, use_original=False)
    device.run("shell", "am", "force-stop", APP)
    restore_editor(device)
    original = reproduce(device, use_original=True)
    ensure(default["stage"] != "picker" and original["stage"] != "picker",
           "The Android 3D MV picker did not run both playback paths")


if __name__ == "__main__":
    main()
