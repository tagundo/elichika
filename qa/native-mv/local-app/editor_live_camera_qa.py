"""Check the installed editor's live Camera1 bridge against original Unity projection."""

import json
import math
import re

from editor_floor_render_qa import center_preview, changed_pixels, load_viewport, surface_bounds
from editor_transport_qa import ensure, wait_for, wait_for_web_handoff


CAMERA_TRACK = "CameraMotion/Camera1"
CAMERA_CLIP = "0_442"
STOCK_FOV = 28.072487
EDITED_FOV = 30.072487
IN_SHOT = 6.1
NUMBER = r"(-?\d+(?:\.\d+)?)"
FRAME = re.compile(
    r"Original Camera1 (stock|preview|outside|restored) request=(\d+) frame=(\d+) "
    rf"time={NUMBER} span={NUMBER}/{NUMBER} stock={NUMBER} requested={NUMBER} fov={NUMBER} projectionY={NUMBER}"
)


def read_frames(device, pid):
    text = device.run("logcat", "-d", "-b", "main", f"--pid={pid}", "-v", "brief", "-s", "ElichikaNativeMV:I")
    rows = []
    for row in FRAME.finditer(text):
        state, request, frame, position, start, duration, stock, requested, fov, projection = row.groups()
        rows.append({"state": state, "request": int(request), "frame": int(frame), "time": float(position),
                     "span": [float(start), float(duration)], "stockFov": float(stock), "requestedFov": float(requested),
                     "renderedFov": float(fov), "projectionY": float(projection)})
    return rows


def bridge_request(editor, session, edits):
    identifier = 1_700_000_000 + editor.sequence
    request = json.dumps({"version": 1, "id": identifier, "command": "previewEdits", "session": session, "edits": edits})
    return editor.evaluate(f"""new Promise((resolve, reject) => {{
        const bridge = window.ElichikaOriginalMvNative;
        const multiple = typeof bridge.addEventListener === 'function';
        const previous = bridge.onmessage;
        function cleanup() {{
            clearTimeout(timer);
            if (multiple) bridge.removeEventListener('message', receive);
            else if (bridge.onmessage === receive) bridge.onmessage = previous;
        }}
        function receive(event) {{
            if (!multiple && typeof previous === 'function') previous.call(bridge, event);
            let answer;
            try {{ answer = JSON.parse(event.data); }} catch (_) {{ return; }}
            if (answer.version !== 1 || answer.id !== {identifier}) return;
            cleanup();
            resolve(answer);
        }}
        const timer = setTimeout(() => {{ cleanup(); reject(new Error('Original Camera1 bridge timed out')); }}, 6000);
        if (multiple) bridge.addEventListener('message', receive); else bridge.onmessage = receive;
        bridge.postMessage(JSON.stringify({request}));
    }})""")


def events(editor):
    return editor.evaluate(f"""(() => {{
        const p = window.MVStudio?.getState()?.project;
        const camera = p?.tracks.filter(t => t.label === {json.dumps(CAMERA_TRACK)}
                                          && t.nativeClass === 'AnimationTrack');
        const floor = p?.tracks.find(t => t.label === 'StageEffect/Expert/Control/Floor'
                                        && t.nativeClass === 'CustomControlTrack');
        if (!p?.nativeTimeline || camera?.length !== 1 || !floor?.events.length) return null;
        const track = camera[0];
        return {{id: track.id, shots: track.events.map(e => ({{
            id: e.id, label: e.label, start: e.start, duration: e.duration,
            fovs: (e.values?.keyframes || []).map(k => k.fov)
        }})), floor: floor.events[0]}};
    }})()""")


def edit_event(event, kind, value=0):
    return {"kind": kind, "track": 1 if kind == 1 else 2, "sourceStartSeconds": event["start"],
            "sourceDurationSeconds": event["duration"], "startSeconds": 0, "durationSeconds": 0, "value": value}


def close(value, target, tolerance=0.02):
    return math.isclose(value, target, abs_tol=tolerance)


def exercise_live_camera(editor, device, pid, report, *, leave_open=False):
    ready = wait_for("original Camera1 live FoV capability", editor.original_status, 20,
                     lambda s: s["phase"] == "ready" and {1, 4} <= set(s.get("previewEdits", [])))
    session = ready["session"]
    renderer = device.renderer_pid(pid)
    ensure(renderer is not None, "The original Camera1 renderer is missing")
    if ready["playing"]:
        editor.play_control(True)
    original = events(editor)
    ensure(original, "The installed editor did not import the original Camera1 and Floor lanes")
    matches = [item for item in original["shots"] if item["label"] == CAMERA_CLIP
               and item["start"] < IN_SHOT < item["start"] + item["duration"]]
    ensure(len(matches) == 1, "The exact original Camera1 test shot was not found")
    selected = matches[0]

    def seek(seconds):
        editor.seek(seconds)
        wait_for(f"original session at {seconds:g}s", editor.original_status, 15,
                 lambda s: s["session"] == session and not s["playing"] and close(s["time"], seconds, 0.08))

    def frame(label, action, condition=lambda row: True, *, closing=False):
        previous = read_frames(device, renderer)
        after = previous[-1]["frame"] if previous else -1
        action()

        def observe():
            if not closing:
                device.require_pid(pid)
                ensure(device.renderer_pid(pid) == renderer, "The original Camera1 renderer changed unexpectedly")
            return next((r for r in read_frames(device, renderer) if r["state"] == label and
                         r["frame"] > after and condition(r)), None)

        return wait_for(f"original Camera1 {label} projection", observe, 15)

    def send(edits, accepted=True):
        answer = bridge_request(editor, session, edits)
        ensure(answer["ok"] is accepted, f"Camera1 bridge response differed from expected: {answer}")
        return answer

    def at(seconds):
        return lambda row: close(row["time"], seconds, 0.10)

    def capture(name, expected_bounds):
        before = editor.original_status()
        ensure(before["session"] == session and not before["playing"] and close(before["time"], IN_SHOT, 0.08),
               "Original Camera1 moved before the compositor capture")
        bounds = surface_bounds(editor, device, pid)
        ensure(bounds == expected_bounds, "The original preview resized while sampling Camera1")
        path = report.with_name(report.stem + f"-camera-{name}.png")
        device.capture_preview(path, pid)
        after = editor.original_status()
        ensure(after["session"] == session and not after["playing"] and close(before["time"], after["time"], 0.008),
               "Original Camera1 moved during the compositor capture")
        ensure(path.is_file(), "The original Camera1 compositor PNG was not captured")
        return {"bounds": bounds, "image": path.name, "time": before["time"]}

    ensure(selected["fovs"] and all(isinstance(fov, (int, float)) and close(fov, STOCK_FOV, 0.00001) for fov in selected["fovs"]),
           "This stock shot needs a constant FoV to use the original offset control")
    from editor_live_floor_qa import clip_selector
    editor.click("#mv-tab-camera")
    selector = clip_selector(original["id"], selected["id"])
    wait_for("the stock Camera1 shot in the camera lane", lambda: editor.visible(selector), 15)

    def select_shot():
        selection = editor.evaluate("window.MVStudio.getState().selection", read_only=True)
        if selection == {"track": original["id"], "event": selected["id"]}:
            return True
        editor.click(selector, touch=True)
        return False

    wait_for("the original timeline shot selection", select_shot, 10)
    editor.select("#mv-cam-shot-mode", "offset")

    def change_ui_fov():
        applied = editor.evaluate("""(() => {
            const field = document.querySelector('input[data-mv-cam="offset.fov"]');
            if (!field || field.disabled) return false;
            field.value = 2;
            field.dispatchEvent(new Event('change', {bubbles: true}));
            return true;
        })()""")
        ensure(applied, "The original editor Camera1 FOV field is unavailable")

    # Scrolling a camera lane into view can temporarily resize and rebind Unity's Surface.
    # Re-evaluate the stock shot once the editor has returned to the full preview.
    stock_bounds = center_preview(editor, device, pid)
    seek(IN_SHOT)
    stock = frame("stock", lambda: send([]), at(IN_SHOT))
    ensure(close(stock["stockFov"], STOCK_FOV) and close(stock["renderedFov"], STOCK_FOV) and
           close(stock["projectionY"], 4.0), "Stock Camera1 values differ from the pinned fixture")
    stock_capture = capture("stock", stock_bounds)

    edit = edit_event(selected, 1, EDITED_FOV)
    preview = frame("preview", change_ui_fov, at(IN_SHOT))
    ensure(close(preview["stockFov"], stock["stockFov"]) and close(preview["requestedFov"], EDITED_FOV) and
           close(preview["renderedFov"], EDITED_FOV) and
           close(preview["projectionY"], 1 / math.tan(math.radians(EDITED_FOV / 2)), 0.025),
           "Edited FoV did not reach original Unity projection")
    edit_capture = capture("preview", stock_bounds)

    floor = edit_event(original["floor"], 4)
    send([edit, floor], accepted=False)
    send([floor], accepted=False)
    wrong = dict(edit, sourceDurationSeconds=edit["sourceDurationSeconds"] + 0.125)
    send([wrong], accepted=False)

    edge = selected["start"] + selected["duration"]
    ensure(edge + 0.35 < ready["duration"], "A later shot is needed for the interval test")
    outside = frame("outside", lambda: seek(edge + 0.35), lambda r: r["time"] >= edge)
    ensure(outside["request"] == preview["request"] and close(outside["stockFov"], outside["renderedFov"]),
           "The Camera1 edit leaked into another shot")
    returning = frame("preview", lambda: seek(IN_SHOT), at(IN_SHOT))
    ensure(returning["request"] == preview["request"] and close(returning["renderedFov"], EDITED_FOV),
           "A rejected edit altered the previously accepted Camera1 preview")

    restored = frame("restored", lambda: editor.click("#mv-undo"), at(IN_SHOT))
    ensure(close(restored["renderedFov"], stock["renderedFov"]) and
           close(restored["projectionY"], stock["projectionY"]), "Undo did not restore the original Camera1 projection")
    restored_bounds = center_preview(editor, device, pid)
    seek(IN_SHOT - 0.2)
    seek(IN_SHOT)
    restored_capture = capture("restored", restored_bounds)
    edit_evidence = {"editorPid": pid, "rendererPid": renderer, "verifiedTimelineClip": {
        key: value for key, value in selected.items() if key != "fovs"
    }, "originalFovSamples": len(selected["fovs"]), "usedCameraFovInputAndUndoRedo": True,
        "bridgeRejectedMixedAndInvalidEdits": True, "stock": stock, "preview": preview,
        "outside": outside, "returned": returning, "undo": restored, "close": None}
    edit_evidence["redo"] = frame("preview", lambda: editor.click("#mv-redo"), at(IN_SHOT))
    ensure(close(edit_evidence["redo"]["renderedFov"], EDITED_FOV) and
           close(edit_evidence["redo"]["projectionY"], preview["projectionY"]),
           "Redo did not reapply the Camera1 projection")
    receipt = report.with_name(report.stem + "-camera-projection.json")
    captures = (stock_capture, edit_capture, restored_capture)
    compositor = {"stock": stock_capture, "edited": edit_capture, "restored": restored_capture}
    edit_evidence["compositor"] = compositor
    try:
        ensure(len({row["bounds"] for row in captures}) == 1, "The original Camera1 viewport changed across captures")
        ensure(max(row["time"] for row in captures) - min(row["time"] for row in captures) <= 0.02,
               "The original Camera1 scene time changed across captures")
        stock_image, edit_image, restored_image = [load_viewport(report.parent, row) for row in captures]
        edited_pixels = changed_pixels(stock_image, edit_image)
        restored_pixels = changed_pixels(restored_image, edit_image)
        noise = changed_pixels(stock_image, restored_image)
        threshold = max(32, math.ceil(stock_image.width * stock_image.height * 0.001), noise * 4 + 1)
        compositor.update({"stockToEditPixels": edited_pixels, "editToUndoPixels": restored_pixels,
                           "stockToUndoPixels": noise, "requiredPixels": threshold})
        ensure(min(edited_pixels, restored_pixels) >= threshold,
               "The original Camera1 compositor pixels did not distinguish the edit from Undo")
    except RuntimeError as failure:
        compositor["failure"] = str(failure)
        if not leave_open:
            raise
    finally:
        receipt.write_text(json.dumps(edit_evidence, indent=2) + "\n", encoding="utf-8")

    if leave_open:
        undo = frame("restored", lambda: editor.click("#mv-undo"), at(IN_SHOT))
        ensure(close(undo["projectionY"], stock["projectionY"]), "Camera1 was not restored before the Floor test")
        return edit_evidence

    closed = frame("restored", lambda: editor.click("#mv-native-toggle"), at(IN_SHOT), closing=True)
    ensure(close(closed["renderedFov"], stock["renderedFov"]) and
           close(closed["projectionY"], stock["projectionY"]), "Closing the original preview did not restore Camera1")
    edit_evidence["close"] = closed
    receipt.write_text(json.dumps(edit_evidence, indent=2) + "\n", encoding="utf-8")
    wait_for_web_handoff(editor, device, pid)
    if device.isolated_editor:
        wait_for("the Camera1 worker to exit normally", lambda: device.renderer_pid(pid), 10,
                 lambda process: process is None)
    return edit_evidence
