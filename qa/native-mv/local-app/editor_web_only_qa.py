"""Load the original Android MV project in WebGL without opening a Unity session."""

import argparse
from collections import deque
from contextlib import nullcontext
import json
from pathlib import Path
import re
import subprocess

from websockets.exceptions import ConnectionClosed, InvalidHandshake

from editor_floor_render_qa import changed_pixels, load_viewport, surface_bounds
from editor_transport_qa import (
    APP, ASSET, EDITOR, LIVE, SEEK_TIME, Device, Editor, editor_socket, ensure, wait_for,
)


class WebGlTrace:
    BINDING = "__elichikaWebOnlyQaRecord"
    EVENT_TYPES = {"context", "compile", "link", "firstDraw"}

    def __init__(self, path):
        self.path = path
        self.tail = deque(maxlen=256)
        self.total = 0

    def enable(self, editor):
        editor.call("Runtime.addBinding", name=self.BINDING)
        script = Path(__file__).with_name("editor_web_gl_trace.js").read_text(encoding="utf-8")
        editor.evaluate(script)

    def record_event(self, message):
        if message["method"] != "Runtime.bindingCalled":
            return
        params = message["params"]
        if params.get("name") != self.BINDING:
            return
        value = params.get("payload")
        if not isinstance(value, str) or len(value) > 4096:
            return
        try:
            event = json.loads(value)
        except ValueError:
            return
        if isinstance(event, dict) and event.get("event") in self.EVENT_TYPES:
            self.total += 1
            self.tail.append(event)

    def save(self, device):
        provider = None
        try:
            rows = device.run("shell", "dumpsys", "webviewupdate", timeout=8, required=False)
            current = re.search(r"Current WebView package \(name, version\):\s*"
                                r"\(([A-Za-z0-9_.]+),\s*([A-Za-z0-9_.+-]+)\)", rows)
            if current:
                provider = {"package": current[1], "version": current[2]}
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.path.write_text(json.dumps({"provider": provider, "totalEvents": self.total,
                                         "events": list(self.tail)}, indent=2) + "\n", encoding="utf-8")


def assert_unity_unloaded(device, pid):
    device.require_pid(pid)
    maps = device.run("shell", "cat", f"/proc/{pid}/maps", required=False)
    if not maps:
        maps = device.run("shell", "run-as", APP, "cat", f"/proc/{pid}/maps", required=False)
    ensure(re.search(r"^[0-9a-f]+-[0-9a-f]+\s+r.xp\s+", maps, re.MULTILINE),
           "The WebGL-only fixture could not inspect actual Elichika executable mappings")
    ensure(not re.search(r"/(?:libunity|libil2cpp|libelichika_mv_host)\.so(?:\s|$)", maps),
           "Original Unity code loaded during the WebGL-only control")


def open_stock_import(editor):
    # Mirror the successful native test's import, suppressing its WebGL mount
    # until the control below. Never press the Open original MV button.
    wait_for("the normal renderer choice", lambda: editor.visible("#mv-native-toggle"), 90)
    editor.click("#mv-native-toggle")
    editor.click("#mv-import-game")
    editor.select("#mv-game-region", "gl")
    editor.select("#mv-game-platform", "android")
    editor.select("#mv-game-song", LIVE)
    editor.select("#mv-game-variant", ASSET)
    editor.click("#mv-game-load")


def project_identity(editor):
    return editor.evaluate("""(() => {
        const project = window.MVStudio?.getState()?.project;
        if (!project) return null;
        return { kind: project.source?.kind, region: project.source?.region,
                 platform: project.source?.platform, live: Number(project.source?.liveId),
                 asset: Number(project.source?.assetId), stage: !!project.stage?.glb,
                 performers: project.performers.filter(actor => !!actor.glb).length,
                 timeline: !!project.nativeTimeline };
    })()""", read_only=True)


def capture(editor, device, pid, report, seconds):
    editor.evaluate("document.querySelector('#mv-scene').scrollIntoView({block:'center',inline:'nearest'})")
    bounds = surface_bounds(editor, device)
    image = report.with_name(f"{report.stem}-{seconds:g}s.png")
    device.capture_preview(image, pid)
    ensure(image.is_file(), "The Android renderer did not yield a screenshot")
    return {"bounds": bounds, "image": image.name, "time": seconds}


def exercise(editor, device, pid, report, trace, web_gl, checks, startup):
    open_stock_import(editor)
    wait_for("the stock project to load", lambda: editor.visible("#mv-native-open"), startup)
    project = project_identity(editor)
    expected = {"kind": "game", "region": "gl", "platform": "android", "live": int(LIVE),
                "asset": int(ASSET), "stage": True, "timeline": True}
    ensure(project and all(project.get(key) == value for key, value in expected.items()) and project["performers"] > 0,
           "The ordinary importer did not supply the verified stage and performer GLBs")
    checks["project"] = project
    ensure(not editor.original_status().get("session"), "The original engine entered a session during import")
    assert_unity_unloaded(device, pid)
    checks["unityUnloadedBefore"] = True
    web_gl.enable(editor)

    def draw_count():
        device.require_pid(pid)
        value = editor.evaluate("window.__elichikaWebOnlyQaDraws", read_only=True)
        return sum(value.values())

    with trace:
        editor.click("#mv-native-toggle")
        wait_for("the real WebGL preview to load the stock project",
                 lambda: editor.visible("#mv-preview-controls") and draw_count() > 0, startup)
        checks["captures"] = []
        for time in (11.5, SEEK_TIME):
            before_seek = draw_count()
            editor.seek(time)
            wait_for("actual WebGL draws after scrubbing the stock timeline", draw_count, 15,
                     lambda value: value > before_seek)
            observed = wait_for("the stock WebGL timeline time", lambda: editor.evaluate(
                "window.MVStudio?.getState()?.time", read_only=True), 15,
                lambda value: isinstance(value, (int, float)) and abs(value - time) < 0.05)
            checks["captures"].append(capture(editor, device, pid, report, observed))
        images = [load_viewport(report.parent, row) for row in checks["captures"]]
        ensure(images[0].size == images[1].size, "The WebGL scene viewport changed during the capture")
        changed = changed_pixels(*images)
        ensure(changed >= 128,
               "The stock preview did not change in its rendered viewport after scrubbing")
        assert_unity_unloaded(device, pid)
        ensure(not editor.original_status().get("session"), "WebGL inspection opened an original Unity session")
        checks.update({"canvasDraws": editor.evaluate("window.__elichikaWebOnlyQaDraws", read_only=True),
                       "changedViewportPixels": changed,
                       "unityUnloadedAfter": True, "sameAppProcess": True})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--startup-seconds", default=240, type=int)
    parser.add_argument("--trace-container")
    args = parser.parse_args()
    device = Device(args.adb, args.serial)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    ensure("Status: ok" in device.run("shell", "am", "start", "-W", "-n", EDITOR, timeout=60),
           "Android did not open the normal Elichika Activity")
    pid = wait_for("normal Elichika process", device.pid, 60)
    x, y = wait_for("native 3D MV tab", device.tab_position, 90)
    device.run("shell", "input", "tap", str(x), str(y))
    trace = nullcontext()
    if args.trace_container:
        from editor_native_close_trace import trace_close
        trace = trace_close(args.trace_container, pid, args.report.with_name(args.report.stem + "-trace.json"))

    receipt = {"schema": "elichika.android-web-mv-only/1", "status": "failed", "checks": {}}
    web_gl = WebGlTrace(args.report.with_name(args.report.stem + "-webgl.json"))
    try:
        with device.devtools(pid) as port:
            address = wait_for("trusted Android editor WebView", lambda: editor_socket(port), 180)
            editor = Editor(device, pid, port, address, on_event=web_gl.record_event)
            try:
                exercise(editor, device, pid, args.report, trace, web_gl, receipt["checks"], args.startup_seconds)
                receipt["status"] = "passed"
            finally:
                editor.close()
    except (RuntimeError, ConnectionClosed, InvalidHandshake, OSError, subprocess.TimeoutExpired) as failure:
        receipt["failureType"] = type(failure).__name__
        receipt["process"] = device.diagnostics(pid)
        raise
    finally:
        payload = json.dumps(receipt, indent=2) + "\n"
        args.report.write_text(payload, encoding="utf-8")
        print(payload, end="")
        web_gl.save(device)


if __name__ == "__main__":
    main()
