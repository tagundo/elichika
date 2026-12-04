"""Verify Android touch moves the original Unity preview camera while paused."""

import json
import math
import re
import time

from editor_floor_render_qa import center_preview, changed_pixels, load_viewport
from editor_live_camera_qa import IN_SHOT, NUMBER, bridge_request, close
from editor_transport_qa import ensure, wait_for


MODE = "#mv-camera-mode"
CAMERA_REPORT = re.compile(
    r"\bOriginal free camera token=(\d+) result=(-?\d+) active=([01]) timelinePlaying=([01]) musicPaused=([01]) "
    rf"time={NUMBER} audioMS=(-?\d+)\b"
)
SEEK_REPORT = re.compile(
    rf"\bOriginal seek token=(\d+) target={NUMBER} timeline={NUMBER}/{NUMBER} audioMS=(-?\d+)/(-?\d+) result=(-?\d+)\b"
)


def project_signature(editor):
    return editor.evaluate("""(async () => {
        const {project, history} = window.MVStudio.getState();
        if (!project?.nativeTimeline) throw new Error('The original editor project is missing');
        const bytes = new TextEncoder().encode(JSON.stringify(project));
        const digest = await crypto.subtle.digest('SHA-256', bytes);
        return {digest: Array.from(new Uint8Array(digest)), history, documentStart: performance.timeOrigin};
    })()""", read_only=True)


def swipe_preview(editor, device, bounds):
    editor.evaluate("""(() => {
        const scene = document.querySelector('#mv-scene');
        const gesture = window.__elichikaQaFreeCameraGesture = {};
        scene.addEventListener('pointerdown', event => {
            gesture.start = {trusted: event.isTrusted, type: event.pointerType, x: event.clientX};
        }, {capture: true, once: true});
        scene.addEventListener('pointerup', event => {
            gesture.end = {trusted: event.isTrusted, type: event.pointerType, x: event.clientX};
        }, {capture: true, once: true});
    })()""")
    left, top, right, bottom = bounds
    width = right - left
    start_x, y = left + width * 2 // 5, (top + bottom) // 2
    end_x = start_x + max(54, min(100, width // 10))
    device.run("shell", "input", "swipe", str(start_x), str(y), str(end_x), str(y), "450")
    gesture = wait_for("the editor scene to receive the Android swipe",
                       lambda: editor.evaluate("window.__elichikaQaFreeCameraGesture", read_only=True), 5,
                       lambda value: value and value.get("end"))
    start, end = gesture.get("start"), gesture["end"]
    ensure(start and start["trusted"] and end["trusted"] and start["type"] == end["type"] == "touch" and
           end["x"] > start["x"], "The editor did not receive a trusted Android touch drag on the preview")
    return gesture


def camera_clock_reports(device, worker):
    return {int(token): {"result": int(result), "active": active == "1", "timelinePlaying": playing == "1",
                         "musicPaused": paused == "1", "time": float(position), "audioMS": int(audio)}
            for token, result, active, playing, paused, position, audio in
            CAMERA_REPORT.findall(device.native_mv_log(worker))}


def orbit_for_bridge(pose):
    x, y, z, w = pose[3:7]
    angle = math.radians(-18) / 2
    s, c = math.sin(angle), math.cos(angle)
    orientation = [c * x + s * z, c * y + s * w, c * z - s * x, c * w - s * y]

    def forward(q):
        x, y, z, w = q
        return [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]

    position = [origin + 4 * (before - after) for origin, before, after in
                zip(pose[:3], forward(pose[3:7]), forward(orientation))]
    return [*position, *orientation, pose[7]]


def exercise_free_camera(editor, device, pid, report, *, direct_bridge=False):
    receipt = report.with_name(report.stem + "-free-camera.json")
    captures = {}
    proof = {"stage": "waiting-for-capability", "captures": captures,
             "driver": "native-bridge" if direct_bridge else "editor-controls"}
    try:
        ready = wait_for("the original free camera capability", editor.original_status, 20,
                         lambda s: s["phase"] == "ready" and "camera" in s["actions"] and s.get("freeCamera"))
        worker = device.renderer_pid(pid)
        ensure(worker is not None, "The original free camera worker is missing")
        proof["workerPid"] = worker

        def native_state():
            state = editor.original_status()
            ensure(state["phase"] == "ready" and state["session"] == ready["session"] and
                   device.renderer_pid(pid) == worker, "The original Unity session changed during free camera preview")
            ensure(state.get("freeCamera"), "The original Unity camera stopped reporting its pose")
            return state

        def held(state):
            return not state["playing"] and close(state["time"], IN_SHOT, 0.08)

        def capture(name):
            bounds = center_preview(editor, device, pid)
            before = native_state()
            ensure(held(before), "The original timeline moved before a free camera capture")
            path = report.with_name(report.stem + f"-free-camera-{name}.png")
            ensure(device.capture_preview(path, pid), "Android did not capture the original camera viewport")
            row = {"bounds": bounds, "image": path.name, "timeBefore": before["time"]}
            captures[name] = row
            after = native_state()
            row["timeAfter"] = after["time"]
            ensure(held(after) and close(before["time"], after["time"], 0.008) and
                   before["freeCamera"]["completedRequestId"] == after["freeCamera"]["completedRequestId"],
                   "The original timeline or camera moved during a compositor capture")

        def camera_after(previous, active, request=None):
            latest = None
            changed_at = time.monotonic()

            def settled():
                nonlocal latest, changed_at
                state = native_state()
                ensure(held(state), "The original timeline advanced during a free camera request")
                camera = state["freeCamera"]
                token = camera["completedRequestId"]
                if token != latest:
                    latest, changed_at = token, time.monotonic()
                if (token > previous["completedRequestId"] and (request is None or token == request) and
                        camera["active"] is active and
                        camera["commandResult"] == 1 and time.monotonic() - changed_at >= 0.5):
                    return camera
                return None

            return wait_for("a new settled native free camera readback", settled, 15)

        def direct_request(phase, previous, pose):
            answer = bridge_request(editor, ready["session"], pose, command="camera")
            token = (answer.get("result") or {}).get("cameraRequestId")
            proof[f"{phase}Request"] = token
            ensure(answer.get("ok") and token, f"The original camera bridge rejected {phase}")
            return camera_after(previous, pose is not None, token)

        proof["stage"] = "capturing-game-camera"
        if not direct_bridge:
            wait_for("the editor camera mode control", lambda: editor.visible(MODE), 15)
            ensure(editor.evaluate("document.querySelector('#mv-camera-mode').value", read_only=True) == "live",
                   "The original editor did not start in Game camera mode")
        project = project_signature(editor)
        if ready["playing"]:
            editor.play_control(True)
            wait_for("the original Unity director to pause", native_state, 15, lambda s: not s["playing"])
        previous = {row[0] for row in SEEK_REPORT.findall(device.native_mv_log(worker))}
        editor.seek(IN_SHOT)
        baseline = wait_for("the original timeline at the paused Camera1 shot", native_state, 15, held)

        def seek_log():
            for token, target, _, position, _, audio, result in SEEK_REPORT.findall(device.native_mv_log(worker)):
                if token not in previous and result == "1" and close(float(target), IN_SHOT, 0.001):
                    return {"token": int(token), "time": float(position), "audioMS": int(audio)}
            return None

        seek = wait_for("the original CRI clock to seek to the paused camera shot", seek_log, 5)
        proof["seek"] = seek
        capture("game")
        camera = baseline["freeCamera"]
        ensure(not camera["active"], "The original camera was already overridden at the stock frame")

        proof["stage"] = "enabling-free-camera"
        if direct_bridge:
            entered = direct_request("enter", camera, camera["pose"])
        else:
            editor.select(MODE, "orbit")
            entered = camera_after(camera, True)
        proof["entered"] = entered

        proof["stage"] = "orbiting-free-camera"
        if direct_bridge:
            orbited = direct_request("orbit", entered, orbit_for_bridge(entered["pose"]))
        else:
            wait_for("the scene to activate the free camera gesture",
                     lambda: editor.visible("#mv-scene.mv-native-free-camera"), 10)
            bounds = center_preview(editor, device, pid)
            proof["gesture"] = swipe_preview(editor, device, bounds)
            orbited = camera_after(entered, True)
        proof["orbited"] = orbited
        capture("orbited")

        proof["stage"] = "restoring-game-camera"
        if direct_bridge:
            restored = direct_request("restore", orbited, None)
        else:
            editor.select(MODE, "live")
            restored = camera_after(orbited, False)
            ensure(editor.evaluate("document.querySelector('#mv-camera-mode').value", read_only=True) == "live",
                   "The camera selector did not return to Game camera")
        proof["restored"] = restored
        capture("restored")
        proof["projectUnchanged"] = project_signature(editor) == project
        ensure(proof["projectUnchanged"], "Free camera altered the editor project, its history, or its document")

        proof["stage"] = "checking-native-clocks"
        tokens = [camera["completedRequestId"] for camera in (entered, orbited, restored)]
        reports = wait_for("native free camera clock witnesses", lambda: camera_clock_reports(device, worker), 5,
                           lambda rows: all(token in rows for token in tokens))
        clocks = {phase: reports[token] for phase, token in zip(("entered", "orbited", "restored"), tokens)}
        proof["clocks"] = clocks
        ensure(all(row["result"] == 1 and row["active"] == (phase != "restored") and not row["timelinePlaying"] and
                   row["musicPaused"] and row["audioMS"] == seek["audioMS"] and close(row["time"], seek["time"], 0.008)
                   for phase, row in clocks.items()),
               "The original Unity director or CRI audio advanced during the free camera preview")

        proof["stage"] = "checking-viewport"
        first, last = entered["pose"], orbited["pose"]
        movement = math.dist(first[:3], last[:3])
        orientation = min(math.dist(first[3:7], last[3:7]), math.dist(first[3:7], [-value for value in last[3:7]]))
        proof["orbitDelta"] = {"position": movement, "rotation": orientation, "fov": last[7] - first[7]}
        ensure(movement > 0.04 and orientation > 0.01 and close(first[7], last[7]),
               "The original Unity pose did not orbit while retaining its lens")
        ensure(len({row["bounds"] for row in captures.values()}) == 1,
               "The same Unity viewport could not be compared across the free camera views")
        times = [row[key] for row in captures.values() for key in ("timeBefore", "timeAfter")]
        ensure(max(times) - min(times) <= 0.02, "The original scene time changed between camera captures")
        game, free, reset = [load_viewport(report.parent, row) for row in captures.values()]
        game_to_free = changed_pixels(game, free)
        free_to_reset = changed_pixels(free, reset)
        game_to_reset = changed_pixels(game, reset)
        threshold = max(128, math.ceil(game.width * game.height * 0.005), 4 * game_to_reset + 1)
        proof["pixels"] = {"gameToFree": game_to_free, "freeToRestored": free_to_reset,
                           "gameToRestored": game_to_reset, "required": threshold}
        ensure(min(game_to_free, free_to_reset) >= threshold,
               "The original view did not change on orbit and return to the Game camera frame")

        proof["stage"] = "resuming-playback"
        editor.play_control(False)
        wait_for("original playback to resume after leaving free camera", native_state, 15,
                 lambda s: s["playing"] and s["time"] > IN_SHOT + 0.3)
        proof["stage"] = "verified"
        return proof
    except (RuntimeError, OSError) as failure:
        proof["failure"] = str(failure)
        raise
    finally:
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
