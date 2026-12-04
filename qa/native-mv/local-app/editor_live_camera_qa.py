"""Check the installed editor's live Camera1 bridge against original Unity projection."""

import json
import math
import re

from editor_transport_qa import ensure, wait_for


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


def exercise_live_camera(editor, device, pid, report):
    ready = wait_for("original Camera1 live FoV capability", editor.original_status, 20,
                     lambda s: s["phase"] == "ready" and {1, 4} <= set(s.get("previewEdits", [])))
    session = ready["session"]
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

    def frame(label, action, condition=lambda row: True):
        previous = read_frames(device, pid)
        after = previous[-1]["frame"] if previous else -1
        action()

        def observe():
            device.require_pid(pid)
            return next((r for r in read_frames(device, pid) if r["state"] == label and
                         r["frame"] > after and condition(r)), None)

        return wait_for(f"original Camera1 {label} projection", observe, 15)

    def send(edits, accepted=True):
        answer = bridge_request(editor, session, edits)
        ensure(answer["ok"] is accepted, f"Camera1 bridge response differed from expected: {answer}")
        return answer

    def at(seconds):
        return lambda row: close(row["time"], seconds, 0.10)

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
    seek(IN_SHOT)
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

    stock = frame("stock", lambda: send([]), at(IN_SHOT))
    ensure(close(stock["stockFov"], STOCK_FOV) and close(stock["renderedFov"], STOCK_FOV) and
           close(stock["projectionY"], 4.0), "Stock Camera1 values differ from the pinned fixture")
    device.capture_preview(report.with_name(report.stem + "-camera-stock.png"), pid)

    edit = edit_event(selected, 1, EDITED_FOV)
    preview = frame("preview", change_ui_fov, at(IN_SHOT))
    ensure(close(preview["stockFov"], stock["stockFov"]) and close(preview["requestedFov"], EDITED_FOV) and
           close(preview["renderedFov"], EDITED_FOV) and
           close(preview["projectionY"], 1 / math.tan(math.radians(EDITED_FOV / 2)), 0.025),
           "Edited FoV did not reach original Unity projection")
    device.capture_preview(report.with_name(report.stem + "-camera-preview.png"), pid)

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
    device.capture_preview(report.with_name(report.stem + "-camera-restored.png"), pid)
    edit_evidence = {"sessionStayedInElichikaProcess": True, "verifiedTimelineClip": {
        key: value for key, value in selected.items() if key != "fovs"
    }, "originalFovSamples": len(selected["fovs"]), "usedCameraFovInputAndUndoRedo": True,
        "bridgeRejectedMixedAndInvalidEdits": True, "stock": stock, "preview": preview,
        "outside": outside, "returned": returning, "undo": restored, "close": None}
    edit_evidence["redo"] = frame("preview", lambda: editor.click("#mv-redo"), at(IN_SHOT))
    receipt = report.with_name(report.stem + "-camera-projection.json")
    receipt.write_text(json.dumps(edit_evidence, indent=2) + "\n", encoding="utf-8")
    closed = frame("restored", lambda: editor.click("#mv-native-toggle"), at(IN_SHOT))
    wait_for("original preview session closes", editor.original_status, 15,
             lambda s: s.get("phase") == "closed" or not s.get("session"))
    ensure(close(closed["renderedFov"], stock["renderedFov"]) and
           close(closed["projectionY"], stock["projectionY"]), "Closing the original preview did not restore Camera1")
    device.require_pid(pid)
    edit_evidence["close"] = closed
    receipt.write_text(json.dumps(edit_evidence, indent=2) + "\n", encoding="utf-8")
    return edit_evidence
