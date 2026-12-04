"""Check drawing-buffer support in the installed Android editor's WebView."""

import argparse
import json
from pathlib import Path
import subprocess

from websockets.exceptions import ConnectionClosed, InvalidHandshake

from editor_transport_qa import Device, Editor, editor_socket, ensure, wait_for


CONTEXTS = (
    ("editor-webgl2", "webgl2", True, True),
    ("webgl2-without-aa-or-stencil", "webgl2", False, False),
    ("webgl1", "webgl", True, True),
)


def check_context(editor, attempt):
    request = json.dumps(attempt["requested"])
    attempt["stage"] = "context"
    context = editor.evaluate(f"""(() => {{
        const {{kind, ...attributes}} = {request};
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = 8;
        const gl = canvas.getContext(kind, attributes);
        if (!gl) return null;
        window.__elichikaQaContext = gl;
        const actual = gl.getContextAttributes();
        return {{version: gl.getParameter(gl.VERSION),
                antialias: actual?.antialias, stencil: actual?.stencil, depth: actual?.depth}};
    }})()""")
    if context is None:
        attempt["stage"] = "context-unavailable"
        return
    attempt["actual"] = context
    attempt["stage"] = "drawing-buffer"
    pixel = editor.evaluate("""(() => {
        const gl = window.__elichikaQaContext;
        const rgba = new Uint8Array(4);
        gl.clearColor(.25, .5, .75, 1);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.readPixels(4, 4, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, rgba);
        delete window.__elichikaQaContext;
        return {rgba: Array.from(rgba), error: gl.getError()};
    })()""")
    attempt["pixel"] = pixel
    expected = (64, 128, 191, 255)
    ensure(pixel["error"] == 0 and len(pixel["rgba"]) == len(expected) and
           all(abs(actual - target) <= 1 for actual, target in zip(pixel["rgba"], expected)),
           "The WebView drawing buffer did not preserve the expected clear color")
    attempt["stage"] = "drawing-buffer-verified"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    device = Device(args.adb, args.serial)
    report = {"schema": "elichika.android-webview-contexts/1", "provider": device.webview_provider(),
              "status": "failed", "attempts": []}
    pid = None

    try:
        ensure(not device.run("reverse", "--list").strip(), "The WebView check started with an ADB reverse mapping")
        device.launch_editor()
        pid = wait_for("the normal Elichika process", device.pid, 60)
        x, y = wait_for("the native 3D MV tab", device.tab_position, 90)
        device.run("shell", "input", "tap", str(x), str(y))
        with device.devtools(pid) as port:
            address = wait_for("the shipped editor's WebView", lambda: editor_socket(port), 240)
            editor = Editor(device, pid, port, address)
            try:
                for name, kind, antialias, stencil in CONTEXTS:
                    attempt = {"name": name, "requested": {"kind": kind, "antialias": antialias, "stencil": stencil,
                                                          "alpha": False, "powerPreference": "high-performance"}}
                    report["attempts"].append(attempt)
                    check_context(editor, attempt)
                    device.require_pid(pid)
            finally:
                editor.close()
        report["status"] = "observed"
    except (RuntimeError, ConnectionClosed, InvalidHandshake, OSError, subprocess.TimeoutExpired) as failure:
        report["failureType"] = type(failure).__name__
        if pid is not None:
            report["process"] = device.diagnostics(pid)
        raise
    finally:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
