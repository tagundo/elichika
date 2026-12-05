#!/usr/bin/env python3
"""Exercise the real Android 3D MV tab, the shipped editor, and Unity's transport.

The caller provides a debuggable composed APK, its private stock GL 12035 fixture,
and the ADB reverse mapping for the fixture server. The stock packs must also be
readable by the normal editor importer. This test installs no additional app.
"""

import argparse
from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit
from urllib.request import urlopen
from uuid import uuid4
from xml.etree import ElementTree

from websockets.exceptions import ConnectionClosed, InvalidHandshake
from websockets.sync.client import connect


APP = "com.tagundo.elichika"
EDITOR = f"{APP}/.MainActivity"
EDITOR_WINDOWS = (EDITOR, f"{APP}/{APP}.MainActivity")
ORIGINAL_WORKER = f"{APP}:original_mv"
LIVE = "12035"
ASSET = "1203503"
STAGE = "1000601"
SEEK_TIME = 24.0
OPENING_HOME_HOLD_SECONDS = 7
TRUSTED_QUERIES = {f"embedded=1&lang={lang}" for lang in ("en", "ko", "ja")}
GUIDE_TITLES = {"Getting started", "시작하기", "はじめに"}
GUIDE_CLOSE = {"Close", "닫기", "閉じる"}
NATIVE_COMMAND_ERRORS = {
    "The original MV is still starting.",
    "An original MV command is already pending.",
    "The original MV command timed out.",
    "The original MV rejected this command.",
    "The original MV engine did not respond.",
    "The original MV runtime could not complete the request.",
    "Invalid original MV request.",
}
NATIVE_PAUSE_REPORT = re.compile(r"\bOriginal transport token=(\d+) pause=1\b([^\r\n]*)")
READ_TRANSPORT_ERRORS = (ConnectionClosed, OSError)
REBIND_ERRORS = (*READ_TRANSPORT_ERRORS, InvalidHandshake)


def ensure(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait_for(label, read, seconds, acceptable=bool, *, interval=0.25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = read()
        if acceptable(value):
            return value
        time.sleep(interval)
    raise RuntimeError(f"Timed out waiting for {label}")


class Device:
    def __init__(self, adb, serial, *, isolated_editor=False):
        self.command = [adb, "-s", serial]
        self.isolated_editor = isolated_editor

    def run(self, *args, timeout=30, required=True):
        result = subprocess.run([*self.command, *args], capture_output=True, encoding="utf-8", errors="replace",
                                timeout=timeout)
        if required and result.returncode:
            raise RuntimeError(f"ADB {args[0]} failed (exit {result.returncode})")
        return result.stdout if not result.returncode else ""

    def pid(self):
        return self.process_id(APP)

    def platform(self):
        abi = self.run("shell", "getprop", "ro.product.cpu.abi", timeout=10, required=False).strip()
        raw_size = self.run("shell", "getconf", "PAGE_SIZE", timeout=10, required=False).strip()
        return {"abi": abi or None, "pageSize": int(raw_size) if re.fullmatch(r"[1-9][0-9]*", raw_size) else None}

    def process_id(self, name):
        rows = self.run("shell", "pidof", name, required=False).split()
        return int(rows[0]) if len(rows) == 1 and rows[0].isdigit() else None

    def renderer_pid(self, editor_pid):
        if not self.isolated_editor:
            return editor_pid
        worker = self.process_id(ORIGINAL_WORKER)
        return None if worker == editor_pid else worker

    def require_same_apk_uid(self, editor_pid, renderer_pid):
        ensure(self.pid() == editor_pid and self.process_id(ORIGINAL_WORKER) == renderer_pid,
               "The original worker or editor changed during UID verification")
        rows = self.run("shell", "ps", "-A", "-o", "PID,UID").splitlines()
        identities = {}
        for row in rows:
            fields = row.split()
            if len(fields) == 2 and all(field.isdigit() for field in fields):
                identities[int(fields[0])] = int(fields[1])
        parent = identities.get(editor_pid)
        worker = identities.get(renderer_pid)
        ensure(parent is not None and parent == worker, "The original Unity worker did not share the installed Elichika APK UID")
        return parent

    def require_pid(self, expected):
        current = self.pid()
        if current == expected:
            return
        if self.run("get-state", timeout=8, required=False).strip() != "device":
            raise RuntimeError("The Android device was unavailable while checking the Elichika process")
        detail = f"replacement PID {current}" if current is not None else "process absent"
        raise RuntimeError(f"The original Elichika PID {expected} was lost ({detail})")

    def launch_editor(self):
        # Use the launcher intent on both entry and return to the existing task.
        launched = self.run("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN",
                            "-c", "android.intent.category.LAUNCHER", "-f", "0x10200000", "-n", EDITOR,
                            timeout=60)
        ensure("Status: ok" in launched, "Android did not open the normal Elichika task")

    @staticmethod
    def parse_window_focus(displays):
        # Modern Android puts mCurrentFocus in DisplayContent, outside the windows dump.
        return re.findall(r"(?m)^\s*mCurrentFocus=(Window\{[^\r\n]+\})\s*$", displays)

    def window_focus(self):
        return self.parse_window_focus(self.run("shell", "dumpsys", "window", "displays"))

    def native_mv_log(self, pid, *, output_format="brief"):
        return self.run("logcat", "-d", "-b", "main", "--pid=" + str(pid), "-v", output_format, "-s",
                        "ElichikaNativeMV:I")

    def worker_task(self, pid, worker):
        host = self.native_mv_log(pid)
        preview = self.native_mv_log(worker)
        owner_tasks = re.findall(rf"MV_EDITOR WORKER_WINDOW_STARTED hostPid={pid} task=(\d+)", host)
        worker_tasks = re.findall(rf"MV_WORKER CONNECTED pid={worker} task=(\d+) display=\d+", preview)
        ensure(owner_tasks and worker_tasks and owner_tasks[-1] == worker_tasks[-1],
               "Android did not attach the original Unity output to the editor task")
        return int(worker_tasks[-1])

    def task_in_recents(self, task_id):
        recents = self.run("shell", "dumpsys", "activity", "recents")
        return bool(re.search(rf"(?m)^\s*\* Recent #\d+: Task\{{[^\r\n]* #{task_id}\b", recents))

    def diagnostics(self, expected):
        def read(*args):
            try:
                return self.run(*args, timeout=8, required=False)
            except subprocess.TimeoutExpired:
                return ""

        online = read("get-state").strip() == "device"
        rows = read("shell", "pidof", APP).split()
        current = int(rows[0]) if len(rows) == 1 and rows[0].isdigit() else None
        exit_info = read("shell", "dumpsys", "activity", "exit-info", APP)
        exit_reason = None
        for record in re.split(r"ApplicationExitInfo #\d+:", exit_info):
            if not re.search(rf"\bpid\s*=\s*{expected}\b", record):
                continue
            reason = re.search(r"\breason\s*=\s*(\d+)(?:\s*\(([A-Z0-9_]+)\))?", record)
            status = re.search(r"\bstatus\s*=\s*(-?\d+)", record)
            if reason:
                exit_reason = {"code": int(reason[1]), "name": reason[2],
                               "status": int(status[1]) if status else None}
                break
        focused = read("shell", "dumpsys", "activity", "activities")
        window_focus = self.parse_window_focus(read("shell", "dumpsys", "window", "displays"))
        app_log = read("logcat", "-d", "-b", "main", "--pid=" + str(expected), "-v", "brief", "-s",
                       "ElichikaNativeMV:I", "chromium:W", "cr_AwContents:W", "AndroidRuntime:E", "libc:F")
        original_log = app_log
        original_frame = "MV_EDITOR FIRST_FRAME" in original_log
        if self.isolated_editor:
            frame_workers = re.findall(rf"MV_EDITOR WORKER_FIRST_FRAME hostPid={expected} workerPid=(\d+)", app_log)
            if frame_workers:
                worker = frame_workers[-1]
                original_log = read("logcat", "-d", "-b", "main", "--pid=" + worker, "-v", "brief", "-s",
                                    "ElichikaNativeMV:I")
                original_frame = f"MV_WORKER ORIGINAL_FIRST_FRAME pid={worker}" in original_log
        editor_foreground = (any(component in window for window in window_focus for component in EDITOR_WINDOWS)
                             if self.isolated_editor else
                             any(EDITOR in line and ("ResumedActivity" in line or "mResumed" in line)
                                 for line in focused.splitlines()))

        def crash_record(log):
            for record in re.split(r"(?=pid:\s*\d+,\s*tid:)", log):
                if not re.search(rf"pid:\s*{expected},\s*tid:", record) or f">>> {APP} <<<" not in record:
                    continue
                signal = re.search(r"\bsignal\s+\d+\s+\((SIG[A-Z0-9]+)\)", record)
                frames = re.findall(
                    r"#\d+\s+pc\s+([0-9a-f]{1,16})\s+\S*/([A-Za-z0-9_.+-]{1,100}\.so)(?:\s|$)", record)
                return {"signal": signal[1] if signal else None,
                        "frames": [{"library": library, "pc": pc} for pc, library in frames[:8]]}
            return None

        crash = crash_record(read("logcat", "-d", "-b", "crash", "-v", "brief", "-t", "300"))
        if crash is None and online and current is None:
            crash = crash_record(read("shell", "dumpsys", "dropbox", "--print", "data_app_native_crash"))
        if crash is None and online and current is None:
            recent = read("shell", "ls", "-t", "/data/tombstones")
            names = [name for name in recent.splitlines() if re.fullmatch(r"tombstone_\d{2}", name)]
            for name in names[:4]:
                crash = crash_record(read("shell", "cat", "/data/tombstones/" + name))
                if crash:
                    break
        if crash is None:
            signal = re.search(r"Fatal signal\s+\d+\s+\((SIG[A-Z0-9]+)\)", app_log)
            if signal:
                crash = {"signal": signal[1]}
        renderer_loss = bool(re.search(
            r"(?:renderer|render) process[^\n]*(?:crash|died|kill|gone)|onRenderProcessGone",
            app_log, re.IGNORECASE))
        return {"deviceOnline": online, "expectedPid": expected, "observedPid": current, "sameProcess": current == expected,
                "mainActivityForeground": editor_foreground, "focusedWindows": window_focus,
                "exitReason": exit_reason, "nativeCrash": crash, "webViewRendererLoss": renderer_loss,
                "immersiveGuideFocused": any("ImmersiveModeConfirmation" in window for window in window_focus),
                "surfaceBound": "MV_EDITOR SURFACE_BOUND" in original_log or "MV_EDITOR STOCK_SURFACE_READY" in original_log,
                "originalDomain": "original IL2CPP domain and UnityMain thread observed" in original_log,
                "originalFrame": original_frame}

    def tab_position(self):
        path = "/data/local/tmp/elichika-editor-transport-qa.xml"
        self.run("shell", "uiautomator", "dump", path, timeout=15, required=False)
        hierarchy = self.run("shell", "cat", path, required=False)
        self.run("shell", "rm", "-f", path, required=False)
        if not hierarchy:
            return None
        nodes = [node for node in ElementTree.fromstring(hierarchy).iter("node") if node.get("package") == APP]
        if any(node.get("text") in GUIDE_TITLES for node in nodes):
            close = next((position(node) for node in nodes if node.get("text") in GUIDE_CLOSE), None)
            if close:
                self.run("shell", "input", "tap", *map(str, close))
            return None
        for node in nodes:
            if "3D MV" in (node.get("text"), node.get("content-desc")):
                centre = position(node)
                if centre:
                    return centre
        return None

    @contextmanager
    def devtools(self, pid):
        # Android's WebView debugging socket belongs to this exact Elichika process.
        port = self.run("forward", "tcp:0", f"localabstract:webview_devtools_remote_{pid}").strip()
        ensure(port.isdigit(), "ADB did not report a DevTools port")
        try:
            yield int(port)
        finally:
            self.run("forward", "--remove", f"tcp:{port}", required=False)

    def original_engine(self, pid):
        renderer = self.renderer_pid(pid)
        if renderer is None:
            return {"originalDomain": False, "originalScene": False, "originalFrame": False}
        output = self.native_mv_log(renderer)
        if "MV_EDITOR FAILED" in output or "original MV stage -1" in output:
            raise RuntimeError("The original engine reported an editor playback failure")
        first_frame = "MV_EDITOR FIRST_FRAME" in output
        scene = f"MV_EDITOR SCENE_READY GL live {LIVE}" in output
        if self.isolated_editor:
            host_output = self.native_mv_log(pid)
            first_frame = (f"MV_WORKER ORIGINAL_FIRST_FRAME pid={renderer}" in output and
                           f"MV_EDITOR WORKER_FIRST_FRAME hostPid={pid} workerPid={renderer}" in host_output)
            scene = f"MV_EDITOR WORKER_CONNECTED hostPid={pid} workerPid={renderer}" in host_output
        return {
            "originalDomain": "original IL2CPP domain and UnityMain thread observed" in output,
            "originalScene": "original MV stage 3 " in output and scene,
            "originalFrame": first_frame,
        }

    def worker_viewport(self, pid):
        renderer = self.renderer_pid(pid)
        ensure(renderer is not None and renderer != pid, "The worker has no independent preview surface")
        output = self.run("logcat", "-d", "-b", "main", "--pid=" + str(renderer), "-v", "brief", "-s",
                          "ElichikaNativeMV:I")
        bounds = re.findall(rf"MV_WORKER (?:VIEWPORT pid={renderer} x=(-?\d+) y=(-?\d+) width=(\d+) height=(\d+)"
                            rf"|VIEWPORT_HIDDEN pid={renderer}\b)", output)
        if bounds and all(bounds[-1]):
            return tuple(map(int, bounds[-1]))
        return None

    def original_mappings(self, pid):
        maps = self.run("shell", "cat", f"/proc/{pid}/maps", required=False)
        if not maps:
            maps = self.run("shell", "run-as", APP, "cat", f"/proc/{pid}/maps", required=False)
        return [name for name in ("libunity.so", "libil2cpp.so") if re.search(
            rf"^\S+\s+r.xp\s+[^\n]*{re.escape(name)}$", maps, re.MULTILINE)]

    def capture_preview(self, path, pid, *, timeout=10):
        self.require_pid(pid)
        capture = subprocess.run([*self.command, "exec-out", "screencap", "-p"], capture_output=True, timeout=timeout)
        if capture.returncode == 0 and capture.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(capture.stdout)
            return True
        return False


def position(node):
    bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    if bounds:
        left, top, right, bottom = map(int, bounds.groups())
        if right > left and bottom > top:
            return (left + right) // 2, (top + bottom) // 2
    return None


def editor_socket(port):
    try:
        with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as response:
            targets = json.load(response)
    except (OSError, ValueError):
        return None
    for page in targets:
        address = urlsplit(page.get("url", ""))
        endpoint = urlsplit(page.get("webSocketDebuggerUrl", ""))
        if (page.get("type") == "page" and address.scheme == "http"
                and address.netloc == "127.0.0.1:8770" and address.path == "/"
                and address.query in TRUSTED_QUERIES and address.fragment == "mv"
                and endpoint.scheme == "ws" and endpoint.path.startswith("/devtools/page/")):
            return f"ws://127.0.0.1:{port}{endpoint.path}"
    return None


class Editor:
    def __init__(self, device, pid, port, address, *, on_event=None):
        self.device = device
        self.pid = pid
        self.port = port
        self.socket = None
        self.sequence = 0
        self.reconnections = 0
        self.document_id = None
        self.on_event = on_event
        self.bind(address, timeout=12)

    def close(self):
        if self.socket is not None:
            self.socket.close()
            self.socket = None

    def bind(self, address, timeout):
        self.device.require_pid(self.pid)
        self.socket = connect(address, open_timeout=timeout, close_timeout=1, max_size=1024 * 1024)
        try:
            observed = wait_for("the Android editor document to finish attaching",
                                lambda: self.current_document(read_only=False), timeout)
            if self.document_id is None:
                self.document_id = observed
            else:
                ensure(observed == self.document_id, "The Android editor document was replaced after transport loss")
            self.device.require_pid(self.pid)
        except BaseException:
            self.close()
            raise

    def reconnect(self):
        self.close()
        # The forward belongs to this package and PID. Discover the trusted
        # /#mv target again without launching or reloading the app or editor.
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            self.device.require_pid(self.pid)
            address = editor_socket(self.port)
            if address is not None:
                try:
                    self.bind(address, timeout=3)
                    self.reconnections += 1
                    return
                except REBIND_ERRORS:
                    pass
            time.sleep(0.5)
        self.device.require_pid(self.pid)
        raise RuntimeError("The same Elichika process did not restore its trusted editor transport")

    def read(self, action):
        try:
            return action()
        except READ_TRANSPORT_ERRORS:
            self.reconnect()
            return action()

    def call(self, method, **params):
        self.sequence += 1
        self.socket.send(json.dumps({"id": self.sequence, "method": method, "params": params}))
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            message = json.loads(self.socket.recv(timeout=max(0, deadline - time.monotonic())))
            if message.get("id") != self.sequence:
                if self.on_event is not None and "method" in message:
                    self.on_event(message)
                continue
            if "error" in message:
                raise RuntimeError(f"WebView DevTools {method} failed")
            return message["result"]
        raise TimeoutError(f"WebView DevTools {method} timed out")

    def evaluate(self, javascript, read_only=False):
        def take():
            result = self.call("Runtime.evaluate", expression=javascript, returnByValue=True, awaitPromise=True)
            if "exceptionDetails" in result:
                raise RuntimeError("The Android editor returned a JavaScript exception during QA")
            return result["result"].get("value")
        return self.read(take) if read_only else take()

    def current_document(self, *, read_only=True):
        marker = json.dumps(uuid4().hex)
        return self.evaluate(f"""(() => {{
            if (typeof document === 'undefined' || !document.body || location.hash !== '#mv') return null;
            if (!document.__elichikaQaDocumentId) Object.defineProperty(document, '__elichikaQaDocumentId', {{
                value: {marker}
            }});
            return document.__elichikaQaDocumentId;
        }})()""", read_only=read_only)

    def visible(self, selector):
        return self.evaluate(f"""(() => {{
            const node = document.querySelector({json.dumps(selector)});
            return !!node && !node.disabled && !!node.getClientRects().length &&
                getComputedStyle(node).visibility === "visible";
        }})()""", read_only=True)

    def click(self, selector, *, touch=False, physical=False):
        centre = self.evaluate(f"""(() => {{
            const node = document.querySelector({json.dumps(selector)});
            if (!node || node.disabled) return null;
            node.scrollIntoView({{block: 'nearest', inline: 'nearest'}});
            const {{left, top, width, height}} = node.getBoundingClientRect();
            const x = left + width / 2, y = top + height / 2;
            return width && height && node.contains(document.elementFromPoint(x, y)) ? {{x, y}} : null;
        }})()""")
        ensure(centre, f"The real editor control {selector} is not on screen")
        if physical:
            surface = self.evaluate("""new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => {
                const box = document.querySelector('#mv-scene').getBoundingClientRect();
                const viewport = visualViewport;
                const left = Math.max(box.left, viewport.offsetLeft);
                const top = Math.max(box.top, viewport.offsetTop);
                resolve({ left, top, width: Math.min(box.right, viewport.offsetLeft + viewport.width) - left,
                          height: Math.min(box.bottom, viewport.offsetTop + viewport.height) - top });
            })))""", read_only=True)
            ensure(surface["width"] > 0 and surface["height"] > 0, "The editor viewport was hidden before a real touch")
            x, y, width, height = wait_for("the visible Unity worker bounds",
                                          lambda: self.device.worker_viewport(self.pid), 5)
            screen_x = x + round((centre["x"] - surface["left"]) * width / surface["width"])
            screen_y = y + round((centre["y"] - surface["top"]) * height / surface["height"])
            self.device.run("shell", "input", "tap", str(screen_x), str(screen_y))
            return
        if touch:
            self.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=[centre])
            self.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            return
        self.call("Input.dispatchMouseEvent", type="mousePressed", button="left", clickCount=1, **centre)
        self.call("Input.dispatchMouseEvent", type="mouseReleased", button="left", clickCount=1, **centre)

    def select(self, selector, value, timeout=30):
        # The dropdown is a genuine editor widget. Select its value without depending on
        # Android's OEM popup implementation, then let its ordinary handlers run.
        selected = f"""(() => {{
            const node = document.querySelector({json.dumps(selector)});
            const value = {json.dumps(value)};
            if (!node || node.disabled || ![...node.options].some(option => option.value === value && !option.disabled)) return false;
            if (node.value !== value) {{
                node.value = value;
                node.dispatchEvent(new Event('change', {{bubbles: true}}));
            }}
            return true;
        }})()"""
        wait_for(f"{value} in {selector}", lambda: self.evaluate(selected), timeout)

    def original_status(self):
        return self.read(self._original_status)

    def _original_status(self):
        # All launches and controls go through actual UI handlers.
        request_id = 2_000_000_000 + self.sequence
        return self.evaluate(f"""new Promise((resolve, reject) => {{
            const bridge = window.ElichikaOriginalMvNative;
            const previous = bridge.onmessage;
            const events = typeof bridge.addEventListener === 'function';
            function finish(answer, error) {{
                clearTimeout(timer);
                if (events) bridge.removeEventListener('message', receive);
                else if (bridge.onmessage === receive) bridge.onmessage = previous;
                if (error) reject(new Error(error)); else resolve(answer);
            }}
            function receive(event) {{
                if (!events && typeof previous === 'function') previous.call(bridge, event);
                let answer;
                try {{ answer = JSON.parse(event.data); }} catch (_) {{ return; }}
                if (answer.version !== 1 || answer.id !== {request_id}) return;
                finish(answer.result?.status || answer.result, answer.ok ? null : 'Native status rejected');
            }}
            const timer = setTimeout(() => finish(null, 'Native status timed out'), 5000);
            if (events) bridge.addEventListener('message', receive); else bridge.onmessage = receive;
            bridge.postMessage(JSON.stringify({{version:1, id:{request_id}, command:'status'}}));
        }})""")

    def play_control(self, playing):
        button = f"#mv-play[aria-pressed={json.dumps(str(playing).lower())}]"
        wait_for("playback button to reflect the original engine state", lambda: self.visible(button), 15)
        self.evaluate("""(() => {
            const probe = window.__elichikaQaPlayback = { received: false, trusted: false };
            document.querySelector('#mv-play').addEventListener('click', (event) => {
                probe.received = true;
                probe.trusted = event.isTrusted;
            }, { capture: true, once: true });
        })()""")
        self.click(button, physical=self.device.isolated_editor)
        accepted = wait_for("the editor playback button to receive the pointer click",
                            lambda: self.evaluate("window.__elichikaQaPlayback", read_only=True), 3,
                            lambda value: value and value["received"])
        ensure(accepted["trusted"], "The editor playback button received a synthetic DOM click")

    def playback_notice(self):
        notice = self.evaluate("document.querySelector('#mv-native-status')?.textContent", read_only=True)
        return notice if notice in NATIVE_COMMAND_ERRORS else None

    def seek(self, seconds):
        self.evaluate(f"""(() => {{
            const node = document.querySelector('#mv-seek');
            if (node.disabled || Number(node.max) < {seconds}) throw new Error('Clip cannot be scrubbed');
            node.value = {seconds};
            node.dispatchEvent(new Event('input', {{bubbles: true}}));
            node.dispatchEvent(new Event('change', {{bubbles: true}}));
        }})()""")


def switch_home_while_opening(editor, device, pid, startup_seconds, evidence_path, evidence):
    resolved = device.run("shell", "cmd", "package", "resolve-activity", "--brief", "-a",
                          "android.intent.action.MAIN", "-c", "android.intent.category.HOME")
    launcher = re.search(r"(?m)^([A-Za-z0-9_.]+)/[A-Za-z0-9_.$]+\s*$", resolved)
    ensure(launcher is not None and launcher[1] != APP, "Android did not resolve a distinct system launcher")

    def starting_worker():
        device.require_pid(pid)
        worker = device.renderer_pid(pid)
        if worker is None:
            return None
        output = device.native_mv_log(worker)
        ensure("MV_EDITOR FAILED" not in output and "original MV stage -1" not in output,
               "The original Unity worker stopped before the opening HOME check")
        if "MV_EDITOR PLAYER_CREATED" not in output:
            return None
        status = editor.original_status()
        ensure(status.get("phase") == "opening" and status.get("session"),
               "The original Unity worker was no longer opening before the HOME check")
        return worker, status["session"]

    evidence["stage"] = "waiting-for-opening-worker"
    worker, session = wait_for("the original Unity player to start opening", starting_worker, startup_seconds)
    task = device.worker_task(pid, worker)
    screenshot = evidence_path.with_name(evidence_path.stem + "-opening-before-home.png")
    opening_bounds = device.worker_viewport(pid)
    try:
        # The frame is supporting evidence. Give screencap a short budget so it cannot hold the transition.
        if device.capture_preview(screenshot, pid, timeout=1):
            evidence["openingScreenshot"] = screenshot.name
    except (OSError, subprocess.TimeoutExpired) as failure:
        evidence["openingScreenshotFailure"] = type(failure).__name__
    evidence.update({"stage": "dispatching-home", "openingWorkerPid": worker, "task": task})
    device.run("shell", "input", "keyevent", "KEYCODE_HOME")

    def focused_launcher():
        windows = device.window_focus()
        return windows if any(f" {launcher[1]}/" in window for window in windows) else None

    evidence["launcherFocus"] = wait_for("Android's launcher to take focus", focused_launcher, 15)
    evidence["stage"] = "launcher-focused"
    host_log = device.native_mv_log(pid)
    ensure(f"MV_EDITOR WORKER_FIRST_FRAME hostPid={pid} " not in host_log,
           "The editor presented an original frame before the launcher switch was observed")
    evidence["homeBeforeFirstEditorFrame"] = True
    ensure(device.task_in_recents(task), "Android did not retain the opening editor task in recents")
    started = time.monotonic()

    def held_on_launcher():
        ensure(focused_launcher(), "Android left the launcher during the opening HOME check")
        ensure(device.renderer_pid(pid) == worker, "The original Unity worker changed while Android was on the launcher")
        return time.monotonic() - started >= OPENING_HOME_HOLD_SECONDS

    wait_for("seven seconds on the launcher during Unity startup", held_on_launcher,
             OPENING_HOME_HOLD_SECONDS + 5, interval=0.5)
    evidence["launcherHoldSeconds"] = round(time.monotonic() - started, 3)
    device.launch_editor()
    evidence["stage"] = "editor-relaunch-requested"
    before = evidence_path.with_name(evidence_path.stem + "-before-inline.png")
    if opening_bounds and screenshot.is_file() and before.is_file():
        from PIL import Image

        x, y, width, _ = opening_bounds
        band = (x + 8, max(0, y - 28), x + width - 8, y - 4)
        with Image.open(before) as original, Image.open(screenshot) as opened:
            reference = original.convert("RGB").crop(band).getdata()
            visible = opened.convert("RGB").crop(band).getdata()
            covered = sum(old != (0, 0, 0) and new == (0, 0, 0) for old, new in zip(reference, visible)) / len(visible)
        evidence["openingBlackOutsideViewport"] = round(covered, 4)
        ensure(covered < 0.8, "Unity's startup cover obscured the toolbar above the original preview")
    return session


def native_pause_reports(device, worker):
    return {int(token): dict(re.findall(r"\b([A-Za-z]+)=(\S+)", fields))
            for token, fields in NATIVE_PAUSE_REPORT.findall(device.native_mv_log(worker))}


def verify_paused_preview(device, pid, read, settled, evidence_path, evidence, previous_pauses):
    worker = evidence["workerPid"]
    ensure(device.renderer_pid(pid) == worker, "The original Unity worker changed during the pause check")
    bounds = device.worker_viewport(pid)
    ensure(bounds and bounds[2] > 1 and bounds[3] > 1, "The paused original preview has no visible viewport")
    evidence["viewport"] = dict(zip(("x", "y", "width", "height"), bounds))
    evidence["stage"] = "capturing-paused-preview"
    capture = evidence_path.with_name(evidence_path.stem + "-paused-preview.png")
    ensure(device.capture_preview(capture, pid), "Android did not capture the paused editor preview")
    evidence["capture"] = capture.name
    captured = read()
    evidence["time"] = captured["time"]
    ensure(not captured["playing"] and abs(captured["time"] - settled["time"]) < 0.12,
           "The original MV no longer held its paused timeline position during the capture")

    def new_report():
        reports = native_pause_reports(device, worker)
        return [(token, fields) for token, fields in reports.items() if token not in previous_pauses]

    evidence["stage"] = "checking-original-pause-ui"
    reports = wait_for("the original Unity pause UI diagnostic", new_report, 5)
    ensure(len(reports) == 1, "Could not identify the original engine response to the editor pause")
    token, fields = reports[0]
    evidence["transport"] = {"token": token, **fields}
    ensure(re.fullmatch(r"[01]/0", fields.get("timelinePlaying", "")) and
           re.fullmatch(r"[01]/1", fields.get("musicPaused", "")) and fields.get("result") == "1",
           "The original Unity timeline and music did not report a paused state")
    popup = fields.get("stockPausePopup", "missing diagnostic")
    ensure(popup == "0", f"Expected stock Pause popup visibility 0, observed {popup}")
    evidence["stage"] = "stock-pause-popup-absent"


def verify_catalog_controls(editor):
    wait_for("the installed GL song catalog", lambda: editor.visible("#mv-game-load"), 90)
    hide, performance, act = "#mv-game-hide-unlisted", "#mv-game-performance", "#mv-game-act"
    ensure(editor.evaluate(f"""{json.dumps([hide, performance, act])}.every(id =>
        [...document.querySelector(id).labels].some(label => label.textContent.trim()))""", read_only=True),
           "The Android MV picker filters need accessible labels")

    def options(selector):
        return set(editor.evaluate(f"""[...document.querySelector({json.dumps(selector)}).options]
            .filter(option => !option.disabled).map(option => option.value)""", read_only=True))

    ensure({"group:1", "group:2", "group:3", "unit:2"} <= options(act),
           "The GL picker is missing a stock group or BiBi")
    songs = "#mv-game-song"
    listed = options(songs)
    checked = f"document.querySelector({json.dumps(hide)}).checked"
    ensure(editor.evaluate(checked, read_only=True) and {LIVE, "10043"} <= listed and "50043" not in listed,
           "The GL picker did not hide the live-only Cutie Panther entry by default")
    editor.click(hide)
    try:
        ensure("50043" in options(songs), "Turning off Hide entries did not reveal the live-only Cutie Panther entry")
    finally:
        editor.click(hide)
    try:
        editor.select(performance, "solo")
        solo = options(songs)
        ensure(LIVE in solo and "10001" not in solo, "The solo filter returned the wrong GL songs")
        editor.select(performance, "group")
        groups = options(songs)
        ensure({"10001", "11001"} <= groups and LIVE not in groups, "The group filter returned the wrong GL songs")
        editor.select(act, "group:1")
        muse = options(songs)
        ensure("10001" in muse and "11001" not in muse and muse < groups, "The μ's filter returned the wrong GL songs")
        editor.select(act, "unit:2")
        bibi = options(songs)
        ensure({"10005", "10043"} <= bibi and "10001" not in bibi and bibi < muse,
               "The BiBi filter returned the wrong GL songs")
    finally:
        editor.select(act, "")
        editor.select(performance, "")
    ensure(options(songs) == listed, "Resetting the picker filters did not restore the GL song list")
    return {"hiddenByDefault": True, "liveOnlySong": 50043, "soloSongs": len(solo), "groupSongs": len(groups),
            "museSongs": len(muse), "bibiSongs": len(bibi)}


def verify_playhead_reveal(editor):
    follow, zoom, scroll = "#mv-follow-playhead", "#mv-zoom", "document.querySelector('#mv-timeline-scroll')"
    pressed = f"document.querySelector({json.dumps(follow)}).getAttribute('aria-pressed')"
    original_pressed = editor.evaluate(pressed, read_only=True)
    original_zoom, original_scroll = editor.evaluate(f"[document.querySelector('#mv-zoom').value, {scroll}.scrollLeft]",
                                                    read_only=True)

    def visible():
        return editor.evaluate(f"""(() => {{
            const scroll = {scroll}, head = scroll.querySelector('.mv-playhead').getBoundingClientRect();
            const lane = scroll.querySelector('.mv-lane-label').getBoundingClientRect();
            const right = scroll.getBoundingClientRect().left + scroll.clientLeft + scroll.clientWidth;
            return head.left >= lane.right && head.right <= right;
        }})()""", read_only=True)

    try:
        if original_pressed == "true":
            editor.click(follow)
        editor.select(zoom, "96")
        editor.evaluate(f"{scroll}.scrollLeft = {scroll}.scrollWidth")
        wait_for("the paused playhead to be outside the timeline viewport", lambda: not visible(), 5)
        editor.click(follow)
        ensure(editor.evaluate(pressed, read_only=True) == "true", "Follow playhead did not turn on")
        wait_for("Follow playhead to reveal the paused time", visible, 5)
    finally:
        if editor.evaluate(pressed, read_only=True) != original_pressed:
            editor.click(follow)
        editor.select(zoom, original_zoom)
        editor.evaluate(f"{scroll}.scrollLeft = {original_scroll}")


def exercise(editor, device, pid, startup_seconds, evidence_path, *, original_quality=None, private_worker=None,
             opening_home=None, paused_preview=None, preview_layer=None, verify_original_import=False,
             verify_managed_override=False, verify_picker_controls=False):
    wait_for("shipped Original renderer control", lambda: editor.visible("#mv-native-toggle"), 90)
    original_toggle = "document.querySelector('#mv-native-toggle').getAttribute('aria-pressed')"
    selected_original = editor.evaluate(original_toggle, read_only=True) == "true"
    if verify_original_import:
        ensure(editor.original_status().get("preferredRenderer") == "original" and selected_original,
               "The shipped Android editor did not default to the original renderer")
    elif not selected_original:
        editor.click("#mv-native-toggle")
    ensure(editor.evaluate(original_toggle, read_only=True) == "true",
           "The editor did not select its original renderer")
    before_inline = evidence_path.with_name(evidence_path.stem + "-before-inline.png")
    if verify_original_import:
        # Automatic import may reach the first frame while a screenshot is being collected.
        device.capture_preview(before_inline, pid)
    editor.click("#mv-import-game")
    editor.select("#mv-game-region", "gl")
    editor.select("#mv-game-platform", "android")
    picker_controls = verify_catalog_controls(editor) if verify_picker_controls else None
    editor.select("#mv-game-song", LIVE)
    editor.select("#mv-game-variant", ASSET)
    if verify_original_import:
        editor.select("#mv-game-deck", "1")
    if private_worker:
        download_option = "document.querySelector('#mv-game-download')?.checked"
        if not editor.evaluate(download_option, read_only=True):
            editor.click("#mv-game-download")
        ensure(editor.evaluate(download_option, read_only=True),
               "The editor did not enable its standard missing-asset download")
        if verify_original_import:
            private_worker.start(pid, before_editor_import=True)
    opening_session = None
    if verify_original_import:
        editor.document_id = editor.current_document()
    import_started = time.monotonic()
    editor.click("#mv-game-load")
    if verify_original_import and opening_home is not None:
        opening_session = switch_home_while_opening(editor, device, pid, startup_seconds, evidence_path, opening_home)

    def loaded_stage():
        ensure(not editor.visible("#mv-status.mv-error"), "The installed editor rejected the stock MV import")
        return editor.visible("#mv-native-open")

    wait_for("imported MV's native stage", loaded_stage, startup_seconds)
    if opening_session is None:
        # Anchor lifecycle assertions to the imported, interactive document.
        editor.document_id = editor.current_document()
    original_import = None
    if verify_original_import:
        original_import = editor.evaluate("""(() => {
            const project = window.MVStudio?.getState()?.project;
            return project ? {
                originalTimeline: project.nativeTimeline === true,
                webPreviewPending: project.webPreviewPending === true,
                hasConvertedStage: !!project.stage?.glb,
                hasConvertedSoundtrack: !!project.soundtrack?.url,
                deckType: project.source.deck?.deckType,
                defaultQuality: project.quality?.mode,
                graphicsFirst: document.querySelector('#mv-inspector > details')?.id === 'mv-quality',
                tracks: project.tracks.length,
                events: project.tracks.reduce((count, track) => count + track.events.length, 0),
            } : null;
        })()""", read_only=True)
        ensure(original_import and original_import["originalTimeline"] and original_import["webPreviewPending"] and
               not original_import["hasConvertedStage"] and not original_import["hasConvertedSoundtrack"] and
               original_import["tracks"] > 0 and original_import["events"] > 0,
               "The original Android import did not return an editable timeline independently of the Web assets")
        ensure(original_import.get("deckType") == 1 and original_import.get("defaultQuality") == 10 and
               original_import.get("graphicsFirst") is True,
               "The shipped Android editor lost the Original outfit selection or Max 3D graphics defaults")
        original_import["seconds"] = round(time.monotonic() - import_started, 3)
        original_import["defaultRenderer"] = "original"
    if not verify_original_import and editor.visible("#mv-native-stage"):
        editor.select("#mv-native-stage", STAGE)
    if original_quality is not None and not verify_original_import:
        status = editor.original_status()
        ensure(original_quality in status.get("qualityModes", []),
               "The Android editor worker did not advertise the requested runtime quality preset")
        if not editor.visible("#mv-quality-mode"):
            editor.click("#mv-quality > summary")
        editor.select("#mv-quality-mode", str(original_quality))
    if not verify_original_import:
        device.capture_preview(before_inline, pid)
    if private_worker and not verify_original_import:
        private_worker.start(pid)
    open_started = import_started if verify_original_import else time.monotonic()
    if not verify_original_import:
        editor.click("#mv-native-open")
    if opening_home is not None and opening_session is None:
        opening_session = switch_home_while_opening(editor, device, pid, startup_seconds, evidence_path, opening_home)

    def read_ready():
        device.require_pid(pid)
        status = editor.original_status()
        ensure(status.get("phase") not in {"error", "closed"}, "Unity stopped opening the imported MV")
        if opening_session is not None:
            ensure(status.get("session") == opening_session,
                   "Returning during original MV startup replaced the opening native session")
            ensure(device.renderer_pid(pid) == opening_home["openingWorkerPid"],
                   "Returning during original MV startup replaced the opening Unity worker")
        evidence = device.original_engine(pid)
        if not evidence["originalFrame"]:
            return None
        if status.get("phase") == "ready":
            ensure(all(evidence.values()), "Unity did not report its original domain, scene, and first frame")
            return status
        return None

    ready = wait_for("rendered original Unity MV in the editor", read_ready, startup_seconds, interval=1)
    open_to_first_frame = time.monotonic() - open_started
    ensure(ready.get("duration", 0) > SEEK_TIME + 3 and ready.get("session"), "Native clip identity or duration is missing")
    if original_quality is not None:
        ensure(ready.get("qualityMode") == original_quality and ready.get("stageControl") is True,
               "The original Unity renderer did not use the editor's selected quality preset")
    if verify_original_import:
        witness = "Original MV costumes deck=1 members=211:102112001"
        worker = device.renderer_pid(pid)
        ensure(worker is not None and witness in device.native_mv_log(worker),
               "The actual Unity MV did not load the original costume selected in the importer")
        original_import.update({"openedAutomatically": True, "loadedQuality": ready["qualityMode"],
                                "loadedCostumes": witness.removeprefix("Original MV costumes ")})
    if private_worker:
        private_worker.running("first-open", pid, device.renderer_pid(pid), require_stock_packs=not verify_managed_override)
    if verify_managed_override:
        # The standard device pass checks the transport controls. This second
        # pass needs a live edited preview so the stock button can switch it.
        return {"pid": pid, "activity": EDITOR, "originalImport": original_import,
                "duration": ready["duration"], **device.original_engine(pid)}
    if opening_home is not None:
        opening_home["stage"] = "original-frame-presented"
        renderer = device.renderer_pid(pid)
        ensure(renderer is not None and device.worker_task(pid, renderer) == opening_home["task"],
               "Android returned the original MV to a different editor task")
        ensure(editor.current_document() == editor.document_id,
               "Returning during original MV startup replaced the editor document")
        source = editor.evaluate("""(() => {
            const source = window.MVStudio?.getState()?.project?.source;
            return source ? [source.region, source.platform, Number(source.liveId), Number(source.assetId)] : null;
        })()""", read_only=True)
        ensure(source == ["gl", "android", int(LIVE), int(ASSET)],
               "Returning during original MV startup lost the original editor project")
        opening_home.update({"resumedWorkerPid": renderer, "sameNativeSession": True,
                             "sameEditorDocument": True, "sameProject": True})
    device.capture_preview(evidence_path.with_name(evidence_path.stem + "-inline.png"), pid)

    def read():
        status = editor.original_status()
        ensure(status.get("phase") == "ready" and status.get("session") == ready["session"],
               "The original MV session changed while controlling its timeline")
        notice = editor.playback_notice()
        ensure(not notice, f"The original MV editor reported: {notice}")
        return status

    if not ready.get("playing"):
        editor.play_control(False)
        ready = wait_for("first native play", read, 15, lambda value: value["playing"])
    rising = wait_for("original music clock to advance", read, 15,
                      lambda value: value["playing"] and value["time"] > ready["time"] + 0.3)
    open_to_advancing_audio = time.monotonic() - open_started
    previous_pauses = set()
    if paused_preview is not None:
        worker = device.renderer_pid(pid)
        ensure(worker is not None, "The original Unity worker was unavailable before the editor pause")
        paused_preview.update({"stage": "pausing-original-preview", "workerPid": worker})
        previous_pauses.update(native_pause_reports(device, worker))
    editor.play_control(True)
    paused = wait_for("original engine pause", read, 15, lambda value: not value["playing"])
    time.sleep(1)
    settled = read()
    ensure(not settled["playing"] and abs(settled["time"] - paused["time"]) < 0.12,
           "Original clock advanced while paused")
    if paused_preview is not None:
        verify_paused_preview(device, pid, read, settled, evidence_path, paused_preview, previous_pauses)
    if preview_layer is not None:
        from editor_preview_layer_qa import verify_preview_layer
        verify_preview_layer(editor, device, pid, read, evidence_path, preview_layer)

    editor.seek(SEEK_TIME)
    sought = wait_for("original clock scrub while paused", read, 15,
                      lambda value: not value["playing"] and abs(value["time"] - SEEK_TIME) < 0.2)
    if picker_controls is not None:
        verify_playhead_reveal(editor)
        held = read()
        ensure(not held["playing"] and abs(held["time"] - sought["time"]) < 0.12,
               "Follow playhead changed the paused original engine time")
        picker_controls["pausedPlayheadRevealed"] = True
    editor.play_control(False)
    resumed = wait_for("original engine resume at scrubbed time", read, 15,
                       lambda value: value["playing"] and value["time"] > sought["time"] + 0.3)

    if not device.isolated_editor:
        focus = device.run("shell", "dumpsys", "activity", "activities")
        ensure(any(EDITOR in line and ("ResumedActivity" in line or "mResumed" in line) for line in focus.splitlines()),
               "The original editor Activity did not stay foreground during playback")
    ensure(device.pid() == pid, "The original Elichika editor process did not survive playback")
    renderer = device.renderer_pid(pid)
    ensure(renderer is not None, "The original Unity renderer process disappeared")
    mapped = device.original_mappings(renderer)
    ensure(len(mapped) == 2, "Original libunity and libil2cpp executable mappings are missing from Elichika")
    if device.isolated_editor:
        device.require_same_apk_uid(pid, renderer)
        ensure(not device.original_mappings(pid), "The editor process itself mapped the original Unity engine")
    if opening_home is not None:
        opening_home.update({"stage": "playback-controls-verified", "sameEditorProcess": True})
    return {"pid": pid, "activity": EDITOR, "runtimeLibraries": mapped, "duration": ready["duration"],
            **({"originalImport": original_import} if original_import is not None else {}),
            **({"rendererPid": renderer, "focusedWindows": device.window_focus()} if device.isolated_editor else {}),
            **({"openingHome": opening_home} if opening_home is not None else {}),
            **({"pausedPreview": paused_preview} if paused_preview is not None else {}),
            **({"pickerControls": picker_controls} if picker_controls is not None else {}),
            **({"coldOpenWallSeconds": {"firstFrame": round(open_to_first_frame, 3),
                                        "advancingAudio": round(open_to_advancing_audio, 3)}}
               if private_worker and private_worker.verify_boot else {}),
            "begin": ready["time"], "playing": rising["time"], "paused": paused["time"],
            "held": settled["time"], "seek": sought["time"], "resumed": resumed["time"],
            **device.original_engine(pid)}


def wait_for_web_handoff(editor, device, pid):
    wait_for("the native close acknowledgement", editor.original_status, 15,
             lambda status: status["phase"] == "closed" and status["session"] is None)
    wait_for("the WebGL preview in the original editor document", lambda: editor.evaluate("""(() => {
        const canvas = document.querySelector('#mv-scene canvas');
        return !!canvas?.getClientRects().length && !!window.MVStudio?.getState()?.project?.nativeTimeline &&
               document.__elichikaQaDocumentId;
    })()""", read_only=True), 15, lambda document_id: document_id == editor.document_id)
    editor.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))", read_only=True)
    device.require_pid(pid)


def exercise_stock_close(editor, device, pid, evidence_path, capture_trace):
    from editor_live_floor_qa import observations

    ensure(not observations(device, pid), "Stock close baseline already contains Floor edits")
    with capture_trace():
        before = editor.original_status()
        ensure(before["phase"] == "ready" and before["playing"], "Stock MV was not playing before close")
        advanced = wait_for("the stock Unity clock with close observation armed", editor.original_status, 15,
                            lambda status: status["playing"] and status["session"] == before["session"] and
                            status["time"] > before["time"] + 0.1)
        editor.click("#mv-native-toggle")
        wait_for_web_handoff(editor, device, pid)
        device.capture_preview(evidence_path.with_name(evidence_path.stem + "-stock-closed.png"), pid)
    ensure(not observations(device, pid), "Stock closure rebuilt the edited Floor graph")
    return {"sameAppProcess": True, "sameEditorDocument": True, "webPreviewReturned": True,
            "clockBeforeClose": [before["time"], advanced["time"]]}


def exercise_isolated_editor(editor, device, pid, evidence_path, startup_seconds, *, private_worker=None,
                             reopen_native=False):
    from editor_live_floor_qa import floor_state, select_stock_floor, set_field

    _, source, _ = select_stock_floor(editor)
    selector = '#mv-event-fields [data-mv-field="label"]'
    label = "Q"
    focused = editor.evaluate("""(() => {
        const field = document.querySelector('#mv-event-fields [data-mv-field="label"]');
        if (!field || field.disabled) return false;
        window.__elichikaQaKeyboard = false;
        field.addEventListener('input', event => { window.__elichikaQaKeyboard = event.isTrusted; });
        field.focus({preventScroll: true});
        field.select();
        return document.activeElement === field;
    })()""")
    ensure(focused, "The editor could not focus the real Floor clip name")
    try:
        device.run("shell", "input", "text", label, timeout=12, required=False)
        device.run("shell", "input", "keyevent", "KEYCODE_TAB", timeout=12, required=False)
    except subprocess.TimeoutExpired:
        # Leave the device and document in place for the independent worker lifecycle checks.
        pass
    keyboard_received = editor.evaluate("""new Promise(resolve => requestAnimationFrame(() =>
        resolve(window.__elichikaQaKeyboard === true)))""", read_only=True)

    def clip_label():
        device.require_pid(pid)
        state = floor_state(editor)
        if state is None:
            return None
        return next((event["label"] for event in state["events"] if event["id"] == source["id"]), None)

    observed = clip_label()
    keyboard_edit = keyboard_received and observed == label
    keyboard_receipt = evidence_path.with_name(evidence_path.stem + "-keyboard.json")
    keyboard_receipt.write_text(json.dumps({"trustedInput": keyboard_received, "clipEditCommitted": keyboard_edit},
                                         indent=2) + "\n", encoding="utf-8")
    if observed != label:
        if observed != source["label"]:
            editor.click("#mv-undo")
            wait_for("the original clip name before the independent lifecycle check", clip_label, 8,
                     lambda value: value == source["label"])
        set_field(editor, selector, label)
        wait_for("the editor project to accept the independent lifecycle edit", clip_label, 8,
                 lambda value: value == label)
    document_id = editor.document_id
    before = editor.original_status()
    worker = device.renderer_pid(pid)
    ensure(worker is not None, "The private Unity worker is not running")
    device.require_same_apk_uid(pid, worker)
    task = device.worker_task(pid, worker)
    device.run("shell", "input", "keyevent", "KEYCODE_HOME")

    def home_foreground():
        focused = device.window_focus()
        return focused and all(APP not in window for window in focused)

    wait_for("Android to leave the original editor task", home_foreground, 15)
    wait_for("the original Unity viewport to hide while the app is in the background",
             lambda: device.worker_viewport(pid) is None, 15)
    ensure(device.task_in_recents(task), "The original editor did not retain its Android recent task")
    device.launch_editor()
    wait_for("the original Unity viewport to return to the editor", lambda: device.worker_viewport(pid), 15)
    device.require_same_apk_uid(pid, worker)
    ensure(editor.current_document() == document_id and clip_label() == label,
           "Returning to the editor task replaced its document or lost its edit")
    ensure(device.worker_task(pid, worker) == task, "Returning to the editor launched another Android task")
    returned = wait_for("the original Unity session to remain ready after returning to the editor",
                        editor.original_status, 15,
                        lambda value: value["phase"] == "ready" and value["session"] == before["session"])
    if private_worker:
        wait_for("the editor to clear transport warnings after returning to the task",
                 lambda: not editor.playback_notice(), 8)
        device.capture_preview(evidence_path.with_name(evidence_path.stem + "-returned-from-home.png"), pid)
    if not returned["playing"]:
        editor.play_control(False)
    wait_for("the same original Unity session to advance after returning to the editor", editor.original_status, 15,
             lambda value: value["session"] == before["session"] and value["playing"] and
             value["time"] > returned["time"] + 0.3)
    focused_after_home = device.window_focus()

    if private_worker is None and not reopen_native:
        editor.click("#mv-native-toggle")
        wait_for_web_handoff(editor, device, pid)
        ensure(device.renderer_pid(pid) is None and clip_label() == label,
               "The normal isolation close did not retire the worker and preserve the editor draft")
    else:
        # The shipped Reopen native preview control acknowledges close before starting the next worker.
        ensure(editor.evaluate("document.querySelector('#mv-native-toggle')?.getAttribute('aria-pressed')",
                               read_only=True) == "true", "The original preview was unavailable for a clean restart")

    def open_again(previous_session):
        pressed = editor.evaluate("document.querySelector('#mv-native-toggle')?.getAttribute('aria-pressed')",
                                  read_only=True)
        if pressed != "true":
            editor.click("#mv-native-toggle")
        wait_for("the same original MV to become available to reopen", lambda: editor.visible("#mv-native-open"), 30)
        editor.click("#mv-native-open")

        def current():
            device.require_pid(pid)
            status = editor.original_status()
            if status["phase"] == "ready" and status["session"] and status["session"] != previous_session:
                return status if all(device.original_engine(pid).values()) else None
            return None

        return wait_for("the real original renderer to reopen from the same editor", current, startup_seconds, interval=1)

    reopened = open_again(before["session"])
    restarted = device.renderer_pid(pid)
    ensure(restarted is not None and restarted != worker and clip_label() == label,
           "The editor did not reopen its original MV in a fresh worker with the same draft")
    device.require_same_apk_uid(pid, restarted)
    if private_worker:
        private_worker.running("graceful-reopen", pid, restarted, previous_worker=worker)
    # Deliberately kill only the app-owned Unity worker in this disposable QA
    # device. The editor's existing document and draft must survive that loss.
    device.run("shell", "run-as", APP, "kill", "-KILL", str(restarted))

    def worker_lost():
        device.require_pid(pid)
        return (device.renderer_pid(pid) is None and
                editor.original_status()["phase"] in {"error", "closed", "idle"})

    wait_for("the editor to handle loss of its private Unity worker", worker_lost, 20)
    ensure(clip_label() == label, "Unity worker loss erased the editor's real project edit")
    if private_worker:
        private_worker.worker_stopped()
    recovered = open_again(reopened["session"])
    replacement = device.renderer_pid(pid)
    ensure(replacement is not None and replacement not in {worker, restarted},
           "Reopening did not start a fresh private Unity worker")
    device.require_same_apk_uid(pid, replacement)
    if not recovered["playing"]:
        editor.play_control(False)
    wait_for("original Unity playback from the replacement worker", editor.original_status, 15,
             lambda status: status["session"] == recovered["session"] and status["playing"] and
             status["time"] > recovered["time"] + 0.3)
    ensure(clip_label() == label, "Replacing Unity lost the same editor's project edit")
    editor.click("#mv-undo")
    wait_for("Undo to restore the original clip name after worker loss", clip_label, 8,
             lambda value: value == source["label"])
    editor.click("#mv-redo")
    wait_for("Redo to restore the typed clip name after worker loss", clip_label, 8, lambda value: value == label)
    ensure(editor.current_document() == document_id,
           "Recovering Unity replaced the original editor document")
    if private_worker:
        private_worker.running("recovered-after-owner-loss", pid, replacement)
    device.capture_preview(evidence_path.with_name(evidence_path.stem + "-worker-recovered.png"), pid)
    result = {"normalClose": True, "sameEditorDocument": True, "draftRetained": True,
              "keyboardEdit": keyboard_edit, "sameTaskAfterHome": task, "focusedWindowsAfterHome": focused_after_home,
              "undoRedoRetained": True, "retiredWorkerPid": worker, "stoppedWorkerPid": restarted,
              "replacementWorkerPid": replacement}
    if not keyboard_edit:
        lifecycle = evidence_path.with_name(evidence_path.stem + "-isolated-lifecycle.json")
        lifecycle.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        raise RuntimeError("Android keyboard input did not commit a clip edit with the original Unity preview open")
    return result


def verify_original_pack_reuse(editor):
    # The clean worker installed the raw original packs. Simulate a Web rebuild
    # from a saved timeline, which does not retain permission to download.
    started = time.monotonic()
    editor.evaluate("""(() => {
        const project = window.MVStudio.getState().project;
        const {region, platform, liveId, assetId, pickerStageId, deck} = project.source;
        window.__elichikaQaPackReuse = null;
        fetch('/api/mv-studio/game?lang=en', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({region, platform, liveId, assetId, pickerStageId,
                ...(deck ? {deck: {deckType: deck.deckType, ...(deck.userId ? {userId: deck.userId} : {})}} : {}),
                previewOf: project.token, download: false})
        }).then(async (response) => {
            const prepared = await response.json();
            window.__elichikaQaPackReuse = {
                ok: response.ok && !prepared.error,
                stage: !!prepared.stage?.glb,
                soundtrack: !!prepared.soundtrack?.url,
                performers: prepared.performers?.filter(actor => !!actor.glb).length ?? 0,
                nativeTimeline: prepared.nativeTimeline === true,
            };
        }).catch(() => { window.__elichikaQaPackReuse = {ok: false}; });
    })()""")
    receipt = wait_for("Web preparation using only the app's original packs",
                       lambda: editor.evaluate("window.__elichikaQaPackReuse", read_only=True), 90)
    ensure(receipt["ok"] and receipt["stage"] and receipt["soundtrack"] and receipt["performers"] > 0 and
           receipt["nativeTimeline"], "The editor could not rebuild a Web preview from cached original Android packs")
    return {**receipt, "downloadRequested": False, "seconds": round(time.monotonic() - started, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", "--device", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--startup-seconds", type=int, default=420)
    parser.add_argument("--verify-live-floor", action="store_true")
    parser.add_argument("--verify-stock-close", action="store_true")
    parser.add_argument("--verify-live-camera", action="store_true")
    parser.add_argument("--verify-camera-delete", action="store_true", help="Delete and Undo a Camera1 shot in the original preview")
    parser.add_argument("--verify-free-camera", action="store_true", help="Orbit the paused original preview with Android touch")
    parser.add_argument("--verify-isolated-editor", action="store_true")
    parser.add_argument("--original-high-quality", action="store_true")
    parser.add_argument("--verify-private-worker", action="store_true", help="Require a fresh app-owned server and profile")
    parser.add_argument("--verify-direct-boot", action="store_true", help="Verify the original worker's direct startup sequence")
    parser.add_argument("--verify-original-import", action="store_true", help="Require the default Original renderer and deferred Web conversion")
    parser.add_argument("--first-open-only", action="store_true", help="Stop the private-worker test after opening and playback")
    parser.add_argument("--verify-opening-home", action="store_true", help="Return from the launcher during original MV startup")
    parser.add_argument("--verify-pause-ui", action="store_true", help="Verify the paused editor has no stock game popup")
    parser.add_argument("--verify-preview-layer", action="store_true", help="Check the editor menu over the Unity stage on Android")
    parser.add_argument("--verify-picker-controls", action="store_true", help="Check the GL picker filters and paused Follow playhead")
    parser.add_argument("--verify-before-mod-fixture", type=Path,
                        help="Check a prepared disposable managed-slot fixture in ordinary and before-mod Unity")
    parser.add_argument("--verify-stage-scene-fixture", type=Path,
                        help="Check the staged scene pack and loaded scene in original Unity.")
    parser.add_argument("--verify-sifac-camera-fixture", type=Path,
                        help="Check Camera1 readback across the authored replacement lane in original Unity.")
    parser.add_argument("--reopen-native", action="store_true", help="Use the editor's native reopen control for worker lifecycle tests")
    parser.add_argument("--require-page-size", type=int, choices=(4096, 16384),
                        help="Require the Android system to report this kernel page size in bytes")
    parser.add_argument("--trace-close-container", help="Trace the close in this dedicated local Android container")
    args = parser.parse_args()
    if (args.verify_direct_boot or args.verify_original_import) and not args.verify_private_worker:
        parser.error("Original startup and import checks require --verify-private-worker")
    if args.first_open_only and not args.verify_direct_boot:
        parser.error("--first-open-only requires --verify-direct-boot")
    if args.verify_before_mod_fixture and not (args.first_open_only and args.verify_original_import):
        parser.error("--verify-before-mod-fixture requires --first-open-only and --verify-original-import")
    if args.verify_stage_scene_fixture and not (args.first_open_only and args.verify_original_import):
        parser.error("--verify-stage-scene-fixture requires --first-open-only and --verify-original-import")
    if args.verify_sifac_camera_fixture and not (args.first_open_only and args.verify_original_import):
        parser.error("--verify-sifac-camera-fixture requires --first-open-only and --verify-original-import")
    if args.trace_close_container and not (args.verify_live_floor or args.verify_stock_close):
        parser.error("--trace-close-container requires a close test")
    if args.verify_stock_close and (args.verify_live_camera or args.verify_live_floor or args.verify_isolated_editor):
        parser.error("--verify-stock-close must run by itself with the inline renderer")
    if (args.verify_private_worker or args.reopen_native or args.verify_opening_home or args.verify_pause_ui or
            args.verify_camera_delete or args.verify_free_camera or args.verify_preview_layer) and not args.verify_isolated_editor:
        parser.error("Worker lifecycle, compositor, and camera checks require --verify-isolated-editor")
    device = Device(args.adb, args.serial, isolated_editor=args.verify_isolated_editor)
    private_worker = None
    opening_home = {"stage": "not-started"} if args.verify_opening_home else None
    paused_preview = {"stage": "not-started"} if args.verify_pause_ui else None
    preview_layer = {"stage": "not-started"} if args.verify_preview_layer else None
    before_mod = {"stage": "not-started"} if args.verify_before_mod_fixture else None
    if args.verify_private_worker:
        from editor_private_worker_qa import PrivateWorkerProof
        private_worker = PrivateWorkerProof(device, args.report.with_name(args.report.stem + "-private-worker.json"),
                                            verify_boot=args.verify_direct_boot)
    platform = {"abi": None, "pageSize": None}
    pid = None
    editor = None
    editor_diagnostics = None
    transport_passed = False

    def capture_trace():
        if not args.trace_close_container:
            return nullcontext()
        from editor_native_close_trace import trace_close
        return trace_close(args.trace_close_container, pid,
                           args.report.with_name(args.report.stem + "-native-close-trace.json"))

    try:
        platform.update(device.platform())
        ensure(platform["abi"] and platform["pageSize"], "Android did not report an ABI and kernel page size")
        if args.require_page_size is not None:
            ensure(platform["pageSize"] == args.require_page_size,
                   f"Expected {args.require_page_size} byte Android pages, measured {platform['pageSize']} bytes")
        ensure(not device.run("shell", "pm", "path", "com.klab.lovelive.allstars.global", required=False).strip(),
               "The standalone GL app is installed on this dedicated test device")
        if private_worker:
            private_worker.clean_install()
        device.launch_editor()
        pid = wait_for("normal Elichika process", device.pid, 60)
        x, y = wait_for("native 3D MV tab", device.tab_position, 90)
        device.run("shell", "input", "tap", str(x), str(y))
        with device.devtools(pid) as port:
            address = wait_for("trusted Android editor WebView or debug socket", lambda: editor_socket(port), 180)
            editor = Editor(device, pid, port, address)
            try:
                result = exercise(editor, device, pid, args.startup_seconds, args.report,
                                  original_quality=10 if args.original_high_quality or args.verify_original_import else None,
                                  private_worker=private_worker, opening_home=opening_home,
                                  paused_preview=paused_preview, preview_layer=preview_layer,
                                  verify_original_import=args.verify_original_import,
                                  verify_managed_override=bool(before_mod is not None or args.verify_stage_scene_fixture or
                                                               args.verify_sifac_camera_fixture),
                                  verify_picker_controls=args.verify_picker_controls)
                if preview_layer is not None:
                    result["previewLayer"] = preview_layer
                if before_mod is not None:
                    from editor_before_mod_qa import verify_before_mod
                    fixture = json.loads(args.verify_before_mod_fixture.read_text(encoding="utf-8"))
                    verify_before_mod(editor, device, pid, args.report, fixture, before_mod, private_worker)
                    result["beforeMod"] = before_mod
                if args.verify_stage_scene_fixture:
                    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
                    from stage_scene_fixture import verify_playback
                    fixture = json.loads(args.verify_stage_scene_fixture.read_text(encoding="utf-8"))
                    result["stageScene"] = verify_playback(fixture, device)
                if args.verify_sifac_camera_fixture:
                    from editor_sifac_camera_qa import verify_playback
                    fixture = json.loads(args.verify_sifac_camera_fixture.read_text(encoding="utf-8"))
                    result["sifacCamera"] = verify_playback(editor, device, pid, args.report, fixture)
                transport_passed = True
                if args.verify_camera_delete:
                    from editor_live_camera_qa import exercise_camera_delete
                    result["cameraDeletion"] = exercise_camera_delete(editor, device, pid, args.report)
                if args.verify_free_camera:
                    from editor_free_camera_qa import exercise_free_camera
                    result["freeCamera"] = exercise_free_camera(editor, device, pid, args.report)
                if args.verify_live_camera:
                    from editor_live_camera_qa import exercise_live_camera
                    result["liveCamera"] = exercise_live_camera(editor, device, pid, args.report,
                                                               leave_open=args.verify_live_floor)
                if args.verify_live_floor:
                    from editor_live_floor_qa import exercise_live_floor
                    result["liveFloor"] = exercise_live_floor(editor, device, pid, args.report, capture_trace)
                elif args.verify_stock_close:
                    result["stockClose"] = exercise_stock_close(editor, device, pid, args.report, capture_trace)
                if (args.verify_isolated_editor and not args.first_open_only and
                        (args.verify_live_floor or not args.verify_live_camera)):
                    playback = args.report.with_name(args.report.stem + "-isolated-playback.json")
                    playback.parent.mkdir(parents=True, exist_ok=True)
                    playback.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
                    result["isolatedRenderer"] = exercise_isolated_editor(
                        editor, device, pid, args.report, args.startup_seconds,
                        private_worker=private_worker, reopen_native=args.reopen_native)
                if args.verify_original_import and not args.first_open_only:
                    result["originalPackReuse"] = verify_original_pack_reuse(editor)
                if args.verify_live_camera and args.verify_live_floor:
                    compositor_failure = result["liveCamera"]["compositor"].get("failure")
                    ensure(not compositor_failure, compositor_failure)
                result["devtoolsReconnects"] = editor.reconnections
            except (RuntimeError, ConnectionClosed, InvalidHandshake, OSError, subprocess.TimeoutExpired):
                try:
                    if device.pid() == pid:
                        editor_diagnostics = editor.evaluate("""(() => {
                            const play = document.querySelector('#mv-play');
                            const surface = document.querySelector('#mv-scene');
                            return { playbackClick: window.__elichikaQaPlayback ?? null,
                                     keyboardTrusted: window.__elichikaQaKeyboard ?? null,
                                     playbackPressed: play?.getAttribute('aria-pressed'),
                                     playbackDisabled: play?.disabled,
                                     importStatus: document.querySelector('#mv-status')?.textContent ?? null,
                                     viewportVisible: !!surface?.getClientRects().length,
                                     documentVisible: document.visibilityState === 'visible' };
                        })()""", read_only=True)
                except (RuntimeError, ConnectionClosed, InvalidHandshake, OSError, subprocess.TimeoutExpired):
                    pass  # Preserve the original failure if WebView diagnostics also fail.
                if args.verify_live_floor and not transport_passed and editor_diagnostics:
                    from editor_live_floor_qa import exercise_running_floor_retime
                    try:
                        editor_diagnostics["runningFloorRetime"] = exercise_running_floor_retime(editor, device, pid)
                    except (RuntimeError, ConnectionClosed, InvalidHandshake, OSError, subprocess.TimeoutExpired) as error:
                        editor_diagnostics["runningFloorRetimeFailure"] = type(error).__name__
                raise
            finally:
                editor.close()
    except (RuntimeError, ConnectionClosed, InvalidHandshake, OSError, subprocess.TimeoutExpired) as failure:
        evidence = device.diagnostics(pid) if pid is not None else {}
        evidence["platform"] = platform
        if args.require_page_size is not None:
            evidence["requiredPageSize"] = args.require_page_size
        evidence["failureType"] = type(failure).__name__
        if isinstance(failure, RuntimeError):
            evidence["failureMessage"] = str(failure)
        evidence["devtoolsReconnects"] = editor.reconnections if editor is not None else 0
        if editor_diagnostics is not None:
            evidence["editor"] = editor_diagnostics
        diagnostic = args.report.with_name(args.report.stem + "-failure.json")
        diagnostic.parent.mkdir(parents=True, exist_ok=True)
        receipt = json.dumps(evidence, indent=2) + "\n"
        diagnostic.write_text(receipt, encoding="utf-8")
        print(receipt, end="")
        raise
    finally:
        if private_worker:
            private_worker.save()
        for suffix, diagnostic in (("opening-home", opening_home), ("paused-preview", paused_preview),
                                   ("preview-layer", preview_layer), ("before-mod", before_mod)):
            if diagnostic is not None:
                path = args.report.with_name(f"{args.report.stem}-{suffix}.json")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(diagnostic, indent=2) + "\n", encoding="utf-8")
    report = {"schema": "elichika.android-native-editor-transport/1", "region": "gl", "liveId": int(LIVE),
              "assetId": int(ASSET), "pickerStageId": int(STAGE), "platform": platform, "checks": result}
    receipt = json.dumps(report, indent=2) + "\n"
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(receipt, encoding="utf-8")
    print(receipt, end="")


if __name__ == "__main__":
    main()
