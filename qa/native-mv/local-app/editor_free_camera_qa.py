"""Verify Android touch moves the original Unity preview camera while paused."""

import json
import math
import re
import time

from editor_floor_render_qa import center_preview, load_viewport
from editor_live_camera_qa import IN_SHOT, NUMBER, close
from editor_transport_qa import ensure, wait_for


GAME_MODE = "#mv-native-camera-game"
FREE_MODE = "#mv-native-camera-free"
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


def stage_edge_profile(view):
    # Pausing the director does not stop every light or exposure effect. Track
    # the vertical stage structure above the audience using horizontal edges.
    grayscale = view.convert("L")
    pixels = grayscale.load()
    return [sum(min(100, abs(pixels[x + 1, y] - pixels[x - 1, y])) for y in range(view.height * 3 // 4))
            for x in range(1, view.width - 1)]


def stage_horizontal_shift(first, second):
    margin = len(first) // 7

    def normalized(values):
        average = sum(values) / len(values)
        centered = [value - average for value in values]
        norm = math.sqrt(sum(value * value for value in centered))
        return [value / norm for value in centered] if norm else centered

    left, right = margin, len(first) - margin
    reference = normalized(first[left:right])
    shifts = range(-margin, margin + 1)
    score, shift = max((sum(a * b for a, b in zip(reference, normalized(second[left + delta:right + delta]))), delta)
                       for delta in shifts)
    return {"shift": shift, "correlation": round(score, 4)}


def exercise_free_camera(editor, device, pid, report):
    receipt = report.with_name(report.stem + "-free-camera.json")
    captures = {}
    proof = {"stage": "waiting-for-capability", "captures": captures}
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

        def camera_after(previous, active):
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
                if (token > previous["completedRequestId"] and camera["active"] is active and
                        camera["commandResult"] == 1 and time.monotonic() - changed_at >= 0.5):
                    return camera
                return None

            return wait_for("a new settled native free camera readback", settled, 15)

        proof["stage"] = "capturing-game-camera"
        wait_for("the editor camera mode control", lambda: editor.visible(GAME_MODE), 15)
        ensure(editor.visible(f'{GAME_MODE}[aria-pressed="true"]'),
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
        editor.click(FREE_MODE, touch=True)
        entered = camera_after(camera, True)
        proof["entered"] = entered
        wait_for("the scene to activate the free camera gesture",
                 lambda: editor.visible("#mv-scene.mv-native-free-camera"), 10)

        proof["stage"] = "orbiting-free-camera"
        bounds = center_preview(editor, device, pid)
        proof["gesture"] = swipe_preview(editor, device, bounds)
        orbited = camera_after(entered, True)
        proof["orbited"] = orbited
        capture("orbited")

        proof["stage"] = "changing-free-camera-lens"
        editor.evaluate("""(() => {
            const lens = document.querySelector('#mv-native-camera-fov');
            lens.value = '120';
            lens.dispatchEvent(new Event('input', { bubbles: true }));
        })()""")
        lens = camera_after(orbited, True)
        proof["lens"] = lens
        ensure(close(lens["pose"][7], 120), "The editor lens control did not reach the original Unity camera")

        proof["stage"] = "resetting-free-camera-view"
        editor.click("#mv-native-camera-reset", touch=True)
        reset = camera_after(lens, True)
        proof["reset"] = reset
        ensure(all(close(value, initial) for value, initial in zip(reset["pose"], entered["pose"])),
               "Reset View did not restore the initial free camera pose")

        proof["stage"] = "restoring-game-camera"
        editor.click(GAME_MODE, touch=True)
        restored = camera_after(reset, False)
        proof["restored"] = restored
        ensure(all(close(value, initial) for value, initial in zip(restored["pose"], entered["pose"])),
               "Game camera did not resume the original Unity pose")
        capture("restored")
        ensure(editor.visible(f'{GAME_MODE}[aria-pressed="true"]'), "The camera controls did not return to Game camera")
        proof["projectUnchanged"] = project_signature(editor) == project
        ensure(proof["projectUnchanged"], "Free camera altered the editor project, its history, or its document")

        proof["stage"] = "checking-native-clocks"
        tokens = [camera["completedRequestId"] for camera in (entered, orbited, lens, reset, restored)]
        reports = wait_for("native free camera clock witnesses", lambda: camera_clock_reports(device, worker), 5,
                           lambda rows: all(token in rows for token in tokens))
        clocks = {phase: reports[token] for phase, token in zip(("entered", "orbited", "lens", "reset", "restored"), tokens)}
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
               "The Android gesture did not orbit the original Unity pose while retaining its lens")
        ensure(len({row["bounds"] for row in captures.values()}) == 1,
               "The same Unity viewport could not be compared across the free camera views")
        times = [row[key] for row in captures.values() for key in ("timeBefore", "timeAfter")]
        ensure(max(times) - min(times) <= 0.02, "The original scene time changed between camera captures")
        views = [load_viewport(report.parent, row) for row in captures.values()]
        game, free, returned = map(stage_edge_profile, views)
        orbit_shift = stage_horizontal_shift(game, free)
        restored_shift = stage_horizontal_shift(game, returned)
        width = views[0].width
        proof["stageEdges"] = {"gameToFree": orbit_shift, "gameToRestored": restored_shift}
        ensure(orbit_shift["correlation"] > 0.25 and restored_shift["correlation"] > 0.25 and
               abs(orbit_shift["shift"]) >= width * 0.025 and abs(restored_shift["shift"]) <= width * 0.02,
               "The Unity stage geometry did not move with the orbit and return to the Game camera view")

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
