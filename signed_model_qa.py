"""Observe the standalone 3D Model canvas in the exact signed Android APK."""
import argparse
from http.client import HTTPException
from io import BytesIO
import json
import re
import subprocess
import time
from urllib.parse import urlencode

from PIL import Image, ImageChops
from editor_transport_qa import APP, Device, ensure, position, wait_for
from install_mv_song_pack_qa import forwarded, installed_apk, json_request
from repro_signed_mv_0540 import click, find, has_id, label, ui_tree

TAB = {"3d model", "3d models", "3d 모델", "3dモデル"}
SUIT = "suit:400092002"
DIGEST = "f95d16f67a2f18f60a7fc3859ea355a747ddcc4d1e1470a8ec82ba44bc14ea7d"
RESULT = {"status": "pending", "step": "androidBoot", "apkSha256": DIGEST}


def step(value):
    RESULT["step"] = value
    print("stage=" + value, flush=True)


def catalog(port, character="", search=""):
    query = urlencode({"lang": "en", "region": "gl", "character": character, "search": search})
    try:
        return json_request(port, "/api/viewer/game/catalog?" + query, timeout=6)
    except (OSError, HTTPException, ValueError, RuntimeError):
        return {}


def bounds(node):
    values = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    return tuple(map(int, values.groups())) if values else None


def pane(nodes):
    focused = [n for n in nodes if has_id(n, "viewer-stage") or (label(n).casefold() in TAB and not n.get("resource-id"))]
    focused += [n for n in nodes if n.get("class") == "android.webkit.WebView"]
    for node in focused:
        box = bounds(node)
        if box and box[2] - box[0] >= 250 and box[3] - box[1] >= 220:
            return box, "viewerCanvas" if node.get("class") != "android.webkit.WebView" else "viewerWebView"
    return None


def screen(device, box):
    png = subprocess.check_output([*device.command, "exec-out", "screencap", "-p"], timeout=30)
    with Image.open(BytesIO(png)) as image:
        ensure(0 <= box[0] < box[2] <= image.width and 0 <= box[1] < box[3] <= image.height,
               "Viewer bounds exceed the visible app frame")
        return image.crop(box).convert("RGB")


def difference(first, second):
    red, green, blue = ImageChops.difference(first, second).split()
    maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    mask = maximum.point([0] * 18 + [255] * (256 - 18))
    return {"pixels": mask.histogram()[255], "bounds": mask.getbbox()}


def scroll_options(device, nodes):
    boxes = [bounds(n) for n in nodes if n.get("scrollable") == "true"]
    boxes = [box for box in boxes if box and box[3] - box[1] >= 100]
    if boxes:
        l, t, r, b = boxes[-1]
        mid = (l + r) // 2
        device.run("shell", "input", "swipe", *map(str, (mid, t + (b-t)*4//5, mid, t + (b-t)//5, 450)))


def target_choice(port, device):
    source = wait_for("stock GL Nico catalog", lambda: catalog(port, character="9"), 125,
                      lambda data: any(i["value"] == SUIT for i in data.get("costumes", [])))
    suit = next(i for i in source["costumes"] if i["value"] == SUIT)
    ensure(any(row["value"] == "primary" for row in suit["variants"]), "Nico primary costume is missing")
    words = [word for word in re.findall(r"[A-Za-z0-9]+", suit["label"]) if len(word) > 2]
    queries = []
    for term in sorted(set(words + ["Nico"]), key=len, reverse=True)[:8]:
        found = catalog(port, search=term).get("costumes", [])
        selected = next((i for i in found if i["value"] == SUIT), None)
        if selected is not None and sum(i["label"] == selected["label"] for i in found) == 1:
            queries.append((len(found), found.index(selected), term, selected["label"]))
    ensure(queries, "No unique stock Nico costume search was found")
    count, index, term, selected = min(queries)
    RESULT.update({"region": "gl", "characterId": 9, "suit": SUIT, "searchMatchCount": count, "variant": "primary"})
    edit = lambda node: node.get("class") == "android.widget.EditText"
    click(device, "stock costume search", lambda ns: find(ns, "viewer-game-search", ("Search costumes",), check=edit))
    device.run("shell", "input", "text", term)
    wait_for("visible costume filter text", lambda: any(edit(n) and n.get("text") == term for n in ui_tree(device)), 20)
    if "mInputShown=true" in device.run("shell", "dumpsys", "input_method", timeout=8, required=False):
        device.run("shell", "input", "keyevent", "KEYCODE_BACK")

    def submit(nodes, require_enabled=True):
        return find(nodes, "viewer-game-import", ("Load model",),
                    check=(lambda n: n.get("enabled") == "true") if require_enabled else None)

    wait_for("the enabled stock import form", lambda: submit(ui_tree(device)), 40, lambda n: n is not None)
    def exact(nodes):
        return next((n for n in nodes if label(n).strip() == selected.strip() and position(n)), None)

    if exact(ui_tree(device)) is None or index:
        click(device, "the real costume dropdown",
              lambda ns: next((n for n in ns if has_id(n, "viewer-game-costume") and position(n)), None))
        for _ in range(5):
            nodes = ui_tree(device)
            option = exact(nodes)
            if option is not None:
                device.run("shell", "input", "tap", *map(str, position(option)))
                break
            scroll_options(device, nodes)
        else:
            raise RuntimeError("Exact Nico costume option is not visible")
    RESULT["uiSelectedExactSuit"] = exact(ui_tree(device)) is not None
    ensure(RESULT["uiSelectedExactSuit"], "The selected costume is not exposed by the app")
    click(device, "the stock Load model action", submit)
    step("waitForAppModel")
    wait_for("the import and render jobs to close the selection dialog",
             lambda: submit(ui_tree(device), False) is None, 240)


def prove(device, apk):
    def booted():
        device.run("connect", "127.0.0.1:5555", required=False)
        return device.run("shell", "getprop", "sys.boot_completed", required=False).strip() == "1"

    wait_for("ARM64 disposable Android boot", booted, 180)
    RESULT["android"] = device.platform()
    ensure(RESULT["android"]["abi"] == "arm64-v8a", "The disposable device is not ARM64")
    ensure(not device.run("shell", "pm", "path", APP, required=False).strip(), "Android test device is not fresh")
    step("installSignedProductionApk")
    device.run("install", "--abi", "arm64-v8a", "--no-streaming", apk, timeout=150)
    installed_apk(device, DIGEST)
    device.run("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    device.run("shell", "appops", "set", "--uid", APP, "MANAGE_EXTERNAL_STORAGE", "allow")
    device.launch_editor()
    wait_for("production editor startup", device.pid, 100)
    wait_for("native editor tabs and startup guide dismissal", device.tab_position, 150)
    step("actualNative3dModelTab")
    with forwarded(device, 8770) as port:
        def viewer(nodes):
            return next((n for n in nodes if label(n).casefold() in TAB and n.get("package") == APP and position(n)), None)

        def assets(nodes):
            return find(nodes, "viewer-game-assets", ("Load from game assets",))

        click(device, "the Android 3D model tab", viewer)
        RESULT["nativeTabSelected"] = True
        if assets(ui_tree(device)) is None:
            wait_for("signed app viewer catalog endpoint", lambda: catalog(port), 140)
            click(device, "the ready Android 3D model tab", viewer)
        wait_for("the standalone model picker", lambda: assets(ui_tree(device)), 60, lambda n: n is not None)
        geometry, RESULT["pixelScope"] = wait_for("the visible viewer panel", lambda: pane(ui_tree(device)), 25)
        l, t, r, b = geometry
        box = (l + (r-l)//8, t + (b-t)*13//100, r - (r-l)//8, b - (b-t)*15//100)
        RESULT["pixelCrop"] = box
        empty = screen(device, box)
        click(device, "the standalone stock asset picker", assets)
        step("pickOfficialNicoThroughApp")
        target_choice(port, device)

    def camera(name):
        return lambda nodes: next((n for n in nodes if label(n).casefold() == name.casefold()
                                   and n.get("enabled") == "true" and position(n)), None)

    step("observeStandaloneWebGlDrawing")
    frames = []
    for name in ("Front", "Back", "Front"):
        click(device, "the standalone " + name + " view", camera(name), 55)
        time.sleep(1.5)
        frames.append(screen(device, box))
    front, back, returned = frames
    changes = {"emptyToFront": difference(empty, front), "frontToBack": difference(front, back),
               "frontReturn": difference(front, returned)}
    RESULT["pixelChanges"] = changes
    minimum = max(300, front.width * front.height // 200)
    front_back = changes["frontToBack"]
    window = front_back["bounds"]
    ensure(window and window[2] - window[0] >= 15 and window[3] - window[1] >= 25
           and front_back["pixels"] >= minimum and changes["emptyToFront"]["pixels"] >= minimum,
           "There is no meaningful standalone model canvas change")
    ensure(changes["frontReturn"]["pixels"] < front_back["pixels"] // 2,
           "The reversible front/back orbit does not reproduce its pixels")
    RESULT["status"] = "PASS_SIGNED_ANDROID_STANDALONE_3D_MODEL"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True)
    device = Device("adb", "127.0.0.1:5555")
    try:
        prove(device, parser.parse_args().apk)
    except Exception as error:
        RESULT["status"] = "FAIL"
        RESULT["failureType"] = type(error).__name__
        if isinstance(error, RuntimeError):
            RESULT["failure"] = str(error)
        try:
            nodes = ui_tree(device)
            RESULT["visibleControls"] = sorted({n.get("resource-id", "").rsplit("/", 1)[-1] for n in nodes
                                                if re.fullmatch(r"viewer-[a-z0-9-]+", n.get("resource-id", "").rsplit("/", 1)[-1])})
            RESULT["modelErrors"] = sorted({label(n) for n in nodes
                if label(n) in ("The model could not be displayed.", "Model ready.", "No costumes found.", "Choose a character")})
        except Exception:
            pass
        raise SystemExit(1) from None
    finally:
        print(json.dumps(RESULT, ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
