"""Observe the final 0540 on the signed Android app Stage Web surface."""
import argparse
import hashlib
import tempfile
from pathlib import Path
from io import BytesIO
import json
import re
import subprocess
import time

from PIL import Image, ImageChops
from editor_transport_qa import APP, Device, ensure, position, wait_for
from install_mv_song_pack_qa import (
    catalog, device_hashes, forwarded, installed_apk, pack_identity, ready_tool, request, start_install,
    upload_for_stage, verify_catalog,
)
from repro_signed_mv_0540 import click, configure_picker, find, label, reenter_mv_tab, restore_editor, ui_tree

WEB = ("Web preview", "웹 미리보기", "Webプレビュー")
ORIGINAL = ("Original renderer", "원본 엔진", "オリジナルレンダラー")
PLAY = ("Play", "재생", "再生")
SEEK = ("Playhead", "재생 헤드", "再生ヘッド")
STAGE = ("MV stage preview", "MV 무대 미리보기", "MVステージプレビュー")
PACK_SHA = "461d7e8be84de9abddd529492059c1156251c6ef7935fe2859b99a862f4ec67a"
TIME = re.compile(r"(\d+):(\d\d\.\d\d)\s*/\s*(\d+):(\d\d\.\d\d)")
RESULT = {"status": "pending", "step": "androidBoot", "packSha256": PACK_SHA}


def step(value):
    RESULT["step"] = value
    print("stage=" + value, flush=True)


def bounds(node):
    values = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    return tuple(map(int, values.groups())) if values else None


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


def box_on_stage(nodes):
    candidate = find(nodes, "mv-scene", STAGE)
    if candidate is not None:
        l, t, r, b = bounds(candidate)
        if (r-l) >= 220 and (b-t) >= 90:
            return (l+(r-l)//8, t+(b-t)//8, r-(r-l)//8, b-(b-t)//7), "stageAccessibilityBounds"
    views = [(bounds(n), n) for n in nodes if n.get("class") == "android.webkit.WebView"]
    view = max((box for box, _ in views if box and box[2]-box[0] >= 500),
               key=lambda b: (b[2]-b[0])*(b[3]-b[1]), default=None)
    timeline = find(nodes, "mv-play", PLAY)
    if view and timeline is not None:
        l, t, r, b = view
        timeline_top = bounds(timeline)[1]
        toggle = find(nodes, "mv-native-toggle", WEB + ORIGINAL)
        scene_top = bounds(toggle)[3] if toggle is not None else t + (b-t)//7
        if timeline_top - scene_top >= 100:
            return (l+(r-l)*16//100, scene_top+(timeline_top-scene_top)//5,
                    l+(r-l)*53//100, timeline_top-(timeline_top-scene_top)//7), "stageWithinWebViewAboveTimeline"
    return None


def read_time(nodes):
    for node in nodes:
        match = TIME.search(label(node))
        if match:
            minutes, seconds, totalmin, totalsec = match.groups()
            return float(seconds) + 60*int(minutes), float(totalsec) + 60*int(totalmin)
    return None


def scrub(device, fraction):
    def slider(nodes):
        return find(nodes, "mv-seek", SEEK, check=lambda n: n.get("enabled") == "true") or next(
            (n for n in nodes if n.get("class") == "android.widget.SeekBar" and n.get("enabled") == "true" and position(n)), None)

    node = wait_for("the Stage playhead slider", lambda: slider(ui_tree(device)), 35, lambda n: n is not None)
    l, t, r, b = bounds(node)
    x, y = l+round((r-l)*fraction), (t+b)//2
    device.run("shell", "input", "tap", str(x), str(y))
    actual, total = wait_for("Stage playhead readback", lambda: read_time(ui_tree(device)), 18,
                             lambda identity: identity is not None and identity[1] > 100
                             and abs(identity[0]/identity[1]-fraction) <= 0.075)
    return actual, total


def editor_js(port):
    with request(port, "/static/mv-studio-scene.js", timeout=12) as reply:
        ensure(reply.status == 200, "The installed app did not serve its scene source")
        blob = reply.read(2 * 1024 * 1024 + 1)
    ensure(0 < len(blob) <= 2 * 1024 * 1024, "Unexpected scene script response size")
    return blob


def install_diagnostic_runtime(device, pid):
    digest = lambda value: hashlib.sha256(value).hexdigest()
    with forwarded(device, 8770) as editor:
        original = editor_js(editor)
    original_hash = digest(original)
    old = b"const grid = new T.GridHelper(30, 30, 0x53728c, 0x27354c);"
    new = b"const grid = new T.Group();"
    ensure(original.count(old) == 1, "The verified scene script lacks its exact startup grid helper")
    revised = original.replace(old, new)
    revised_hash = digest(revised)
    user = device.run("shell", "cmd", "activity", "get-current-user").strip()
    ensure(user.isdecimal(), "The Android app owner is unknown")
    root = f"/data/user/{user}/{APP}/files"
    candidates = device.run("shell", "find", root, "-type", "f", "-name", "mv-studio-scene.js",
                            required=False, timeout=15).splitlines()
    matching = []
    for candidate in candidates:
        if (candidate.startswith(root + "/") and candidate.endswith("/webtools/web/static/mv-studio-scene.js")
                and re.fullmatch(r"/[a-zA-Z0-9_./-]+", candidate) and ".." not in candidate.split("/")):
            row = device.run("shell", "sha256sum", candidate, required=False).split()
            if row == [original_hash, candidate]:
                matching.append(candidate)
    ensure(len(matching) == 1, "The exact served Chaquopy scene source was not uniquely found in the private test app")
    destination, = matching
    remote = "/data/local/tmp/elichika-stage-grid-diagnostic.mjs"
    with tempfile.NamedTemporaryFile(suffix=".mjs") as staged:
        staged.write(revised)
        staged.flush()
        device.run("push", staged.name, remote, timeout=30)
        device.run("shell", "cat", remote, ">", destination)
    device.run("shell", "unlink", remote, required=False)
    with forwarded(device, 8770) as editor:
        ensure(digest(editor_js(editor)) == revised_hash, "The runtime test did not alter only the selected editor script")
    # Recreate the Activity/WebView while keeping the Python/Chaquopy process.
    # Force-stop would restore bundled resources on the subsequent Python start.
    launched = device.run("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN",
                          "-c", "android.intent.category.LAUNCHER", "-f", "0x10008000",
                          "-n", f"{APP}/.MainActivity", timeout=60)
    ensure("Status: ok" in launched, "The disposable WebView Activity did not relaunch")
    new_pid = restore_editor(device)
    ensure(new_pid == pid, "Activity recreation unexpectedly stopped the app-owned Python process")
    with forwarded(device, 8770) as editor:
        wait_for("the restarted local editor JS", lambda: try_served_hash(editor), 70)
        ensure(digest(editor_js(editor)) == revised_hash, "Activity recreation restored the original script before the test")
    RESULT.update({"runtimeVariant": "diagnosticStartupGridHelperOmitted", "signedApkUnchanged": True,
                   "runtimeSceneSourceOriginalSha256": original_hash, "runtimeSceneSourceDiagnosticSha256": revised_hash})
    return new_pid


def try_served_hash(port):
    try:
        return bool(editor_js(port))
    except (OSError, RuntimeError):
        return False


def prove(device, apk, pack, apk_sha256, mode):
    def booted():
        device.run("connect", "127.0.0.1:5555", required=False)
        return device.run("shell", "getprop", "sys.boot_completed", required=False).strip() == "1"

    wait_for("ARM64 disposable Android boot", booted, 180)
    RESULT["android"] = device.platform()
    ensure(RESULT["android"]["abi"] == "arm64-v8a", "The disposable device is not ARM64")
    ensure(not device.run("shell", "pm", "path", APP, required=False).strip(), "Android test device is not fresh")
    step("installSignedProductionApk")
    device.run("install", "--abi", "arm64-v8a", "--no-streaming", apk, timeout=150)
    installed_apk(device, apk_sha256)
    RESULT["apkSha256"] = apk_sha256
    device.run("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    device.run("shell", "appops", "set", "--uid", APP, "MANAGE_EXTERNAL_STORAGE", "allow")
    pid = restore_editor(device)
    RESULT["initialOwnerPid"] = pid
    step("stageOpenConfirmOfExactRevision")
    with forwarded(device, 8770) as editor, forwarded(device, 8772) as admin:
        wait_for("Stage single-file installer availability", lambda: ready_tool(admin), 240)
        ensure(not catalog(editor), "Clean device already contains 0540")
        package = pack_identity(pack, PACK_SHA)
        selected = upload_for_stage(editor, pack, package)
        receipt = {}
        start_install(admin, editor, selected, stage_open=True, receipt=receipt)
        user = device.run("shell", "cmd", "activity", "get-current-user").strip()
        ensure(user.isdecimal(), "The Android app owner is unknown")
        device_hashes(device, f"/data/user/{user}/{APP}/files", package)
        RESULT["installedPayloadHashesMatch"] = True
        song = verify_catalog(catalog(editor))
        RESULT.update({"installedLiveId": song["id"], "installedRevision2": True,
                       "preferredDeckType": song.get("preferredDeckType", song["variants"][0].get("preferredDeckType")),
                       "nativeAssetId": song["variants"][0]["id"]})
    step("applyDisposableStartupGridDiagnostic")
    pid = install_diagnostic_runtime(device, pid)
    RESULT["initialOwnerPid"] = pid
    installed_apk(device, apk_sha256)
    reenter_mv_tab(device)
    def switch_to_web():
        click(device, "the actual 3D Stage Web preview switch",
              lambda ns: find(ns, "mv-native-toggle", WEB, check=lambda n: label(n) in WEB and n.get("enabled") == "true"),
              150)
        RESULT["selectedWebPhysically"] = True

    if mode == "coldWeb":
        step("selectStageWebBeforeOpeningAnyMv")
        switch_to_web()
        wait_for("the Stage Web-mode control before loading", lambda: find(ui_tree(device), "mv-native-toggle", ORIGINAL,
                 check=lambda n: label(n) in ORIGINAL), 35, lambda n: n is not None)
    step("normalStageLoadMvFromGame")
    configure_picker(device, False, RESULT)
    if mode == "handoff":
        step("switchLoadedStageToWebPreview")
        switch_to_web()
    def ready():
        device.require_pid(pid)
        ns = ui_tree(device)
        observe_import(ns)
        if all(n.get("class") != "android.webkit.WebView" for n in ns):
            focus = device.window_focus()
            ensure(not focus or any(APP in line for line in focus),
                   "Android moved away from Elichika during the Web transition")
        return (
            find(ns, "mv-native-toggle", ORIGINAL, check=lambda n: label(n) in ORIGINAL) is not None
            and find(ns, "mv-play", PLAY, check=lambda n: n.get("enabled") == "true") is not None
            and all(label(n) != "Cancel import" for n in ns)
        )

    step("waitForSignedAppWebStagePreparation")
    wait_for("the Stage Web preview to finish preparing", ready, 240, interval=0.7)
    box, RESULT["pixelScope"] = wait_for("the visible 3D Stage viewport", lambda: box_on_stage(ui_tree(device)), 25)
    RESULT["pixelBounds"] = box
    RESULT["webControlsVisible"] = find(ui_tree(device), "mv-native-toggle", ORIGINAL) is not None
    step("sampleStageWebAtTimelinePositions")
    frames, timestamps = [], []
    for fraction in (0.17, 0.42, 0.17):
        timestamps.append(scrub(device, fraction))
        time.sleep(1.2)
        frames.append(screen(device, box))
    RESULT["sampledSeconds"] = [item[0] for item in timestamps]
    RESULT["durationSeconds"] = timestamps[0][1]
    ensure(abs(timestamps[0][0]-timestamps[2][0]) < 0.5, "Returning to the Stage playhead did not reproduce the selected time")
    first, second, returned = frames
    change, settled = difference(first, second), difference(first, returned)
    RESULT["pixelChanges"] = {"distinctPlayhead": change, "samePlayhead": settled}
    window = change["bounds"]
    ensure(window and window[2]-window[0] >= 35 and window[3]-window[1] >= 35 and
           change["pixels"] >= max(500, first.width*first.height//100), "Stage Web preview did not visibly redraw")
    ensure(settled["pixels"] < change["pixels"]//2, "Stage Web frame did not settle reproducibly on seek")
    RESULT["status"] = "PASS_MODIFIED_RUNTIME_ANDROID_STAGE_GRID_DIAGNOSTIC"


def observe_import(nodes):
    phrases = {
        "Reading game data": "resolve",
        "Reading the live timeline": "timeline",
        "Converting the stage": "stage",
        "Converting stage effects": "effects",
        "Converting stage props": "props",
        "Converting member ": "member",
        "Decoding the soundtrack": "audio",
        "Finishing the MV project": "finish",
        "Opening the timeline bundle": "bundle",
        "Reading timeline tracks": "tracks",
        "Reading choreography": "choreography",
        "Textures ": "textures",
        "Building dance motion": "animation",
        "Loading 3D model": "webgl",
    }
    observed = RESULT.setdefault("visibleImportPhases", [])
    for node in nodes:
        for prefix, phase in phrases.items():
            if label(node).startswith(prefix) and phase not in observed:
                observed.append(phase)


def parse_crash_log(log, owner_pid):
    header = re.compile(r"(?m)^.*?\bpid:\s*(\d+),\s*tid:\s*\d+,\s*name:\s*([A-Za-z0-9_.:-]+)\s*>>>\s*([A-Za-z0-9_.:$-]+)\s*<<<")
    frames = re.compile(r"#(\d{2})\s+pc\s+[a-fA-F0-9]+\s+(\S+)")
    signal = re.compile(r"\bsignal\s+(\d+)\s+\((SIG[A-Z0-9]+)\)(?:,\s+code\s+[^()]+\(([A-Z0-9_]+)\))?")
    identities = list(header.finditer(log))
    witnesses = []
    for index, match in enumerate(identities):
        pid = int(match[1])
        thread, process = match[2], match[3]
        if pid != owner_pid and not process.startswith(APP + ":") and process != APP:
            continue
        text = log[match.end():identities[index+1].start() if index+1 < len(identities) else None]
        event = signal.search(text)
        def module(path):
            basename = path.rsplit("/", 1)[-1]
            return basename if re.fullmatch(r"[A-Za-z0-9_.+-]{1,120}", basename) else "unresolved"

        witnesses.append({
            "pid": pid,
            "thread": thread,
            "owner": pid == owner_pid,
            "worker": process == APP + ":original_mv",
            "signal": int(event[1]) if event else None,
            "signalName": event[2] if event else None,
            "signalCode": event[3] if event else None,
            "firstModules": [module(frame[2]) for frame in frames.finditer(text)][:12],
            "appNativeModules": [module(frame[2]) for frame in frames.finditer(text)
                                 if "/data/app/" in frame[2] or "/data/user/" in frame[2]][:10],
        })
    return witnesses[-4:]


def parse_owner_exit(exits, owner_pid):
    for entry in re.split(r"ApplicationExitInfo\s+#\d+:", exits):
        if not re.search(r"\bpid=" + str(owner_pid) + r"\b", entry):
            continue
        reason = re.search(r"\breason=(\d+)\s+\(([A-Z0-9_ -]{1,45})\)", entry)
        status = re.search(r"\bstatus=(-?\d+)", entry)
        return {"reason": reason[2] if reason else None, "status": int(status[1]) if status else None}
    return None


def android_diagnostics(device):
    focus = device.window_focus()
    events = device.run("logcat", "-d", "-b", "main", "-b", "system", "-t", "3200",
                        required=False, timeout=10)
    exits = device.run("shell", "dumpsys", "activity", "exit-info", APP, required=False, timeout=8)
    log = device.run("logcat", "-d", "-b", "crash", "-t", "800", required=False, timeout=8)
    installed = device.run("shell", "dumpsys", "webviewupdate", required=False, timeout=8)
    provider = re.search(r"Current WebView package \(name, version\):\s*\(([A-Za-z0-9_.]+),\s*([0-9.]+)\)", installed)
    owner = RESULT.get("initialOwnerPid")
    traces = parse_crash_log(log, owner)
    if not any(trace["owner"] and trace["firstModules"] for trace in traces):
        fallback = device.run("shell", "dumpsys", "dropbox", "--print", "SYSTEM_TOMBSTONE", required=False, timeout=14)
        backup = parse_crash_log(fallback, owner)
        if any(trace["owner"] for trace in backup):
            traces = backup
    return {
        "webViewPackage": {"name": provider[1], "version": provider[2]} if provider else None,
        "ownerPidNow": device.pid(),
        "ownerHasFocus": any(APP in line for line in focus),
        "anyWindowFocused": bool(focus),
        "ownerExit": parse_owner_exit(exits, owner),
        "fatalNativeTrace": traces,
        "exitReasons": re.findall(r"(?:reason|subreason)=\d+\s*\(([A-Z0-9_ -]{1,44})\)", exits, flags=re.I)[-12:],
        "appInCrashBuffer": APP in log,
        "nativeFatalSignalInCrashBuffer": bool(re.search(r"Fatal signal|signal \d+ \(SIG", log)),
        "pythonExceptionInCrashBuffer": "com.chaquo" in log,
        "webViewRendererLost": bool(re.search(
            r"onRenderProcessGone|Renderer process[^\n]{0,120}(?:crash|kill|terminat|died)|AwBrowserTerminator",
            events, re.I)),
        "appLowMemoryKillInSystemLog": any(re.search(r"lmkd|low.memory", line, re.I) and APP in line
                                           for line in events.splitlines()),
        "memoryPressureInExitInfo": bool(re.search(r"LOW_MEMORY|low memory|lmkd", exits, re.I)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--apk-sha256", required=True)
    parser.add_argument("--mode", choices=("handoff", "coldWeb"), required=True)
    device = Device("adb", "127.0.0.1:5555")
    try:
        args = parser.parse_args()
        ensure(re.fullmatch(r"[0-9a-f]{64}", args.apk_sha256), "Malformed approved APK SHA")
        RESULT["mode"] = args.mode
        prove(device, args.apk, args.pack, args.apk_sha256, args.mode)
    except Exception as error:
        RESULT["status"] = "FAIL"
        RESULT["failureType"] = type(error).__name__
        if isinstance(error, RuntimeError):
            # Any in-app error detail may contain filesystem paths; results log only test expectations.
            RESULT["failure"] = re.sub(r"(?:(?<=\s)|^)/[A-Za-z0-9._/ -]+", "[app path]", str(error))[:360]
        try:
            time.sleep(1.0)  # Allow Android debuggerd to flush its native stack.
            RESULT["androidDiagnostics"] = android_diagnostics(device)
            nodes = ui_tree(device)
            keep = WEB + ORIGINAL + PLAY + SEEK + STAGE + ("Cancel import", "Load MV", "Load MV from game", "This MV has no visual assets available for preview.", "Loading 3D model…")
            RESULT["ui"] = {"matchingControls": sorted({label(n) for n in nodes if label(n) in keep}),
                            "seekbars": sum(n.get("class") == "android.widget.SeekBar" for n in nodes), "time": read_time(nodes),
                            "webViews": sum(n.get("class") == "android.webkit.WebView" for n in nodes)}
        except Exception:
            pass
        raise SystemExit(1) from None
    finally:
        print(json.dumps(RESULT, ensure_ascii=False, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
