"""Capture playing frames from the signed Android Original 0540 Stage."""

from hashlib import sha256
import json
import re
import subprocess
import time

from PIL import Image, ImageChops

from editor_transport_qa import APP, ensure, position, wait_for


SEEK_ACK = re.compile(
    r"\bOriginal seek token=(\d+) target=(\d+(?:\.\d+)?) "
    r"timeline=\d+(?:\.\d+)?/(\d+(?:\.\d+)?) audioMS=-?\d+/(\d+) result=1\b")
SCREEN_TIMES = re.compile(r"(?m)^(\d{1,2}) (\d{18,20}) (\d{18,20})$")
TIME = re.compile(r"(?<!\d)(\d+):(\d{2}(?:\.\d+)?)\s*/\s*(\d+):(\d{2}(?:\.\d+)?)(?!\d)")
BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
PLAY = ("Play", "재생", "再生")
PAUSE = ("Pause", "일시 정지", "一時停止")
SIDE_PANEL = ("Side panel", "사이드 패널", "サイドパネル")
TIMELINE_GRIP = ("Timeline height", "타임라인 높이", "タイムラインの高さ")
PNG_NAMES = {
    1.938: "0540-Pedestrian-Mall-Original-Lighting-Establishing.png",
}


def live_clock(nodes):
    for node in nodes:
        match = TIME.search(node.get("text") or node.get("content-desc") or "")
        if match:
            clock, duration = [int(match[i]) * 60 + float(match[i + 1]) for i in (1, 3)]
            if 110.0 <= duration <= 111.0 and 0 <= clock <= duration:
                return clock, duration
    return None


def worker_ready(device, pid):
    worker = device.renderer_pid(pid)
    if not worker:
        return None
    witness = device.run("logcat", "-d", "-b", "main", f"--pid={worker}", "-t", "3500", "-v", "brief", "-s",
                         "ElichikaNativeMV:I", "Unity:W", timeout=12, required=False) + device.native_mv_log(pid)
    if not re.search(r"MV_EDITOR SCENE_READY GL live 93000\b", witness):
        return None
    if not all(device.original_engine(pid).values()):
        return None
    viewport = device.worker_viewport(pid)
    return (worker, viewport) if viewport else None


def seek(device, seconds, tree, select, tap):
    nodes = tree(device)
    paused = select(nodes, label=PLAY, enabled=True)
    if paused is None:
        pause = select(nodes, label=PAUSE, enabled=True)
        ensure(pause is not None, "The actual Stage timeline has no active play or pause button")
        tap(device, pause)
    play = wait_for("the paused Stage transport", lambda: select(tree(device), label=PLAY, enabled=True),
                    20, lambda value: value is not None)
    nodes = tree(device)
    timeline = live_clock(nodes)
    ensure(timeline is not None, "The actual Stage timeline does not expose the 0540 soundtrack duration")
    node = select(nodes, identity="mv-seek", enabled=True)
    if node is None:
        candidates = [row for row in nodes if row.get("package") == APP and row.get("class") == "android.widget.SeekBar"
                      and row.get("enabled") == "true" and position(row) and abs(position(row)[1] - position(play)[1]) <= 40]
        ensure(len(candidates) == 1, "Could not uniquely locate the real Stage playhead")
        node = candidates[0]
    rectangle = BOUNDS.fullmatch(node.get("bounds", ""))
    ensure(rectangle is not None, "The real Stage playhead has no on-screen rectangle")
    left, top, right, bottom = map(int, rectangle.groups())
    ensure(right - left >= 120, "The real Stage playhead is too narrow for touch seeking")
    pixels_per_second = (right - left - 14) / timeline[1]
    x = round(left + 7 + pixels_per_second * seconds)
    for attempt in range(3):
        device.run("shell", "input", "tap", str(x), str((top + bottom) // 2))
        actual = wait_for("the Stage playhead near the requested original frame", lambda: live_clock(tree(device)),
                          18, lambda clock: clock is not None and abs(clock[0] - seconds) <= 3)
        if abs(actual[0] - seconds) <= .45:
            break
        x = min(right - 7, max(left + 7, x + round(pixels_per_second * (seconds - actual[0]))))
    ensure(abs(actual[0] - seconds) <= .75, "The real Stage playhead did not reach the requested frame")
    time.sleep(.6)
    return actual[0]


def visible_picture(device, pid, worker, viewport, directory):
    ensure(device.renderer_pid(pid) == worker and device.worker_viewport(pid) == viewport
           and any(APP in window for window in device.window_focus()),
           "The original worker or its visible Stage rectangle changed before capture")
    raw = directory / ".temporary-full-display.png"
    try:
        ensure(device.capture_preview(raw, pid), "Android could not capture the Stage compositor output")
        x, y, width, height = viewport
        with Image.open(raw) as image:
            ensure(width >= 160 and height >= 90 and 0 <= x < x + width <= image.width
                   and 0 <= y < y + height <= image.height,
                   "The native preview rectangle is outside the actual displayed image")
            result = image.convert("RGB").crop((x, y, x + width, y + height))
        colors = result.resize((96, 54), Image.Resampling.BOX).quantize(colors=64).getcolors(maxcolors=64)
        ensure(len(colors or ()) >= 18, "The Android Original preview is blank or unrendered")
        return result
    finally:
        raw.unlink(missing_ok=True)


def picture_change(first, next_picture):
    mask = ImageChops.difference(first, next_picture).convert("L").point(lambda value: 255 if value >= 12 else 0)
    return mask.histogram()[255] / (mask.width * mask.height)


def expand_preview(device, pid, initial, tree, select, tap):
    opened_panel = select(tree(device), identity="mv-inspector-toggle", label=SIDE_PANEL, enabled=True)
    if opened_panel is not None:
        tap(device, opened_panel)
        time.sleep(.8)
    after_panel = device.worker_viewport(pid) or initial
    nodes = tree(device)
    grip = select(nodes, identity="mv-timeline-resizer", label=TIMELINE_GRIP)
    drag = position(grip) if grip is not None else None
    if drag is None:
        # The separator is sometimes missing from the native accessibility tree.
        # Its marked strip lies between the measured preview and transport row.
        play = select(nodes, identity="mv-play", label=PLAY + PAUSE)
        bounds = BOUNDS.fullmatch(play.get("bounds", "")) if play is not None else None
        bottom = after_panel[1] + after_panel[3]
        if bounds:
            toolbar_top = int(bounds[2])
            if 12 <= toolbar_top - bottom <= 64:
                drag = after_panel[0] + after_panel[2] // 2, (bottom + toolbar_top) // 2
    if drag is not None:
        x, y = drag
        target = min(1175, y + 300)
        if target >= y + 30:
            device.run("shell", "input", "swipe", str(x), str(y), str(x), str(target), "450")
            time.sleep(.8)
    final = device.worker_viewport(pid) or after_panel
    observed = {"initial": list(initial), "sidePanel": list(after_panel), "final": list(final),
                "sidePanelTouched": opened_panel is not None, "timelineGripFound": drag is not None}
    print(json.dumps({"nativeViewportLayout": observed}), flush=True)
    ensure(final[2] >= 1000 and final[3] >= 350 and final[2] / final[3] <= 2.9,
           "The ordinary Stage controls did not expose a substantially larger Original viewport")
    return final, observed


def active_frame(device, pid, worker, viewport, directory, timestamp, tree, select, tap, observe_frame,
                 actor_suit, actor_shader, *, seek_control=None, matched_window=None):
    sustained = timestamp >= 80
    leads = (.28, .44, .62) if matched_window is not None else ((2.65,) if sustained else (.80, 1.20, 1.65))
    for lead in leads:
        old_tokens = {match[1] for match in SEEK_ACK.finditer(device.native_mv_log(worker))}
        target = max(.1, timestamp - lead)
        held = seek_control(target) if seek_control else seek(device, target, tree, select, tap)

        def seek_ack():
            for match in reversed(list(SEEK_ACK.finditer(device.native_mv_log(worker)))):
                token, requested, director, audio = match.groups()
                if token not in old_tokens and abs(float(requested) - held) < .045 and abs(float(director) - held) < .06 \
                        and abs(int(audio) / 1000 - held) < .09:
                    return {"token": int(token), "director": float(director), "audioMs": int(audio)}

        acknowledgement = wait_for("a fresh native director/audio seek acknowledgement", seek_ack, 15)
        play = select(tree(device), label=PLAY, enabled=True)
        ensure(play is not None, "Stage Play was unavailable for active capture")
        arm = observe_frame("arm", timestamp, actor_suit, actor_shader, False, matched_window is not None)
        ensure(arm["nativeCamera"] and abs(arm["heldSeconds"] - acknowledgement["director"]) < .06,
               "The exact native camera and timeline did not settle to the requested lead-in")
        remote = "/data/local/tmp/elichika-native-stage-capture"
        device.run("shell", "mkdir", "-p", remote)
        try:
            tap(device, play)
            # Measure around each Android compositor copy in Android wall time,
            # the same clock used by the native main-camera post-render observer.
            command = (
                f"'i=0; while [ $i -lt 7 ]; do b=$(date +%s%N); "
                f"screencap -p {remote}/$i.png || exit; a=$(date +%s%N); "
                "echo $i $b $a; i=$((i+1)); sleep .04; done'"
            )
            times = device.run("shell", "sh", "-c", command, timeout=28)
            native = observe_frame("finish")
            screenshot = []
            for index, begin, end in SCREEN_TIMES.findall(times):
                capture_ms = (int(begin) + int(end)) / 2_000_000
                presented = [row for row in native if 17 <= capture_ms - row["atMs"] <= 450]
                if presented:
                    latest = presented[-1]
                    screenshot.append((abs(latest["seconds"] - timestamp),
                                       round(capture_ms - latest["atMs"], 1), index, latest))
            observed = [row["seconds"] for row in native]
            print(json.dumps({"stageCaptureTiming": {"requestedSeconds": timestamp, "leadSeconds": lead,
                  "nativeSamples": len(native), "compositorSamples": len(SCREEN_TIMES.findall(times)),
                  "cameraTimes": [min(observed), max(observed)] if observed else [],
                  "nearestMatchedSeconds": min(screenshot, key=lambda row: (row[0], row[1]))[-1]["seconds"]
                  if screenshot else None}}), flush=True)
            if matched_window is not None:
                matching = [item for item in screenshot if abs(item[-1]["seconds"] - timestamp) <= matched_window]
            elif sustained:
                matching = [item for item in screenshot if abs(item[-1]["seconds"] - timestamp) <= .85
                            and item[-1]["seconds"] - native[0]["seconds"] >= 2]
            else:
                matching = [item for item in screenshot if .75 <= item[-1]["seconds"] <= 3.40]
            if not matching:
                continue
            _, lag, index, frame = min(matching, key=lambda row: (row[0], row[1]))
            ensure(device.renderer_pid(pid) == worker and device.worker_viewport(pid) == viewport
                   and any(APP in window for window in device.window_focus()),
                   "The signed original worker or its visible viewport changed")
            raw = directory / ".original-active.png"
            device.run("pull", f"{remote}/{index}.png", str(raw), timeout=15)
            try:
                x, y, width, height = viewport
                with Image.open(raw) as picture:
                    ensure(0 <= x < x + width <= picture.width and 0 <= y < y + height <= picture.height,
                           "The native viewport changed during active frame capture")
                    image = picture.convert("RGB").crop((x, y, x + width, y + height))
                colors = image.resize((96, 54), Image.Resampling.BOX).quantize(colors=64).getcolors(maxcolors=64)
                ensure(len(colors or ()) >= 18, "The playing Original viewport is blank")
                motion = {"requestedSeconds": timestamp, "renderedSeconds": frame["seconds"],
                               "nativeFrame": frame["frame"], "renderToCaptureMs": lag,
                               "nativeFramesObserved": len(native), "seekAck": acknowledgement,
                               "observedContinuousSeconds": round(frame["seconds"] - native[0]["seconds"], 4),
                               "stageObjectsActive": frame["stageObjectsActive"],
                               "camera": frame["camera"],
                               "actorIdentity": arm["actorIdentity"],
                               "actorLightingBound": arm["actorLightingBound"],
                               "actorLightingProbeError": frame["actorLightingProbeError"],
                               "actorLighting": frame["actorLighting"]}
                if sustained:
                    motion["skirtProbeBound"] = arm["skirtProbeBound"]
                    motion["nativeSkirtSamples"] = [{"seconds": item["seconds"], "nativeFrame": item["frame"], **item["nativeSkirt"]}
                                                     for item in native if item["nativeSkirt"] is not None]
                return image, motion
            finally:
                raw.unlink(missing_ok=True)
        finally:
            observe_frame("finish")
            device.run("shell", "rm", "-rf", remote, required=False)
    raise RuntimeError("The active compositor frames missed the requested Original Stage time")


def measure_post(device, worker, configuration, tree, select, tap):
    from signed_original_post_observer import observe

    samples = []
    try:
        paused = seek(device, 58.0, tree, select, tap)
        with observe(device, worker, *configuration) as sample:
            for target in [58.0, 83.0]:
                if target != 58.0:
                    paused = seek(device, target, tree, select, tap)
                reading = sample()
                clock = reading["clock"]["directorTime"]
                reading["requestedSeconds"] = target
                reading["snapshotSeconds"] = paused
                reading["timeVerified"] = (type(clock) in (float, int) and abs(clock - target) <= .75)
                samples.append(reading)
        return {"samples": samples}
    except Exception as error:
        detail = str(error)
        code = detail if re.fullmatch(r"[A-Z_]{10,64}", detail) else None
        return {"samples": samples, "failureType": type(error).__name__, "failureCode": code}


def measure_native_body(device, pid, configuration, tree, select, tap):
    from signed_original_post_observer import observe
    from signed_stage_body_metrics import pose_report

    worker, _ = wait_for("the signed Original 0540 worker before body observation",
                         lambda: worker_ready(device, pid), 185, interval=1)
    device.require_same_apk_uid(pid, worker)
    ensure(set(device.original_mappings(worker)) == {"libunity.so", "libil2cpp.so"},
           "BODY_ANDROID_ENGINE_UNAVAILABLE")
    groups = []
    with observe(device, worker, *configuration, body=True) as body:
        for points in ([55.0], [79.35, 80.0, 80.45]):
            seek(device, points[0] - 1.15, tree, select, tap)
            setup = body("arm", points)
            ensure(setup.get("mainThread") is True and setup.get("memberId") == 9
                   and setup.get("jointCount") >= 29
                   and type(setup.get("directorTime")) in (int, float)
                   and points[0] - 2.0 <= setup["directorTime"] <= points[0] - .35,
                   "BODY_STAGE_PLAYHEAD_UNAVAILABLE")
            play = select(tree(device), label=PLAY, enabled=True)
            ensure(play is not None, "BODY_STAGE_PLAY_UNAVAILABLE")
            tap(device, play)

            def finished():
                progress = body("progress") or {}
                latest = progress.get("latestSeconds")
                return type(latest) in (int, float) and latest >= points[-1] + .23

            wait_for("Original Stage playback to cross the actual joint scan windows", finished, 23, interval=.3)
            outcome = body("finish")
            ensure(outcome and outcome.get("samples") and device.renderer_pid(pid) == worker,
                   "BODY_STAGE_POST_RENDER_UNAVAILABLE")
            groups.append((points, setup, outcome))
        pause = select(tree(device), label=PAUSE, enabled=True)
        if pause is not None:
            tap(device, pause)
        wait_for("the signed Original Stage paused after body observation",
                 lambda: select(tree(device), label=PLAY, enabled=True), 20,
                 lambda value: value is not None)
    return pose_report(groups)


def capture_original(device, pid, directory, tree, select, tap, *, post_observer=None,
                     shot_prefix=None, actor_suit=400092002, actor_shader="AS/Member", prior=None, keep_stage_layout=False):
    directory.mkdir(mode=0o700, exist_ok=prior is not None or keep_stage_layout)
    worker, viewport = wait_for("the original Unity frame of exact GL live 93000",
                                lambda: worker_ready(device, pid), 185, interval=1)
    device.require_same_apk_uid(pid, worker)
    ensure(set(device.original_mappings(worker)) == {"libunity.so", "libil2cpp.so"},
           "The Android worker did not map the actual Original Unity runtime")
    if prior and tuple(prior["viewport"]) == tuple(viewport):
        layout = prior["layout"]
    elif keep_stage_layout:
        layout = {"initial": list(viewport), "final": list(viewport)}
    else:
        viewport, layout = expand_preview(device, pid, viewport, tree, select, tap)
    worker_start = device.run("shell", "cat", f"/proc/{worker}/stat", timeout=6).rsplit(")", 1)[-1].split()[19]
    from signed_original_post_observer import observe

    ensure(post_observer is not None, "Active native Stage capture needs the signed-worker frame observer")
    frames, misses, hashes = [], [], set()
    opening_time, opening_name = next(iter(PNG_NAMES.items()))
    if prior:
        opening_time = prior["frames"][0]["renderedSeconds"]
    if shot_prefix:
        opening_name = f"0540-Pedestrian-Mall-Original-{shot_prefix}-Opening.png"
    cues = [(opening_time, opening_name)]
    if shot_prefix == "directional":
        cues.append((81.209, "0540-Pedestrian-Mall-Original-directional-Sustained.png"))
    try:
        with observe(device, worker, *post_observer, playing=True) as observe_frame:
            for timestamp, name in cues:
                try:
                    picture, motion = active_frame(device, pid, worker, viewport, directory, timestamp,
                                                   tree, select, tap, observe_frame, actor_suit, actor_shader)
                    target = directory / name
                    with target.open("xb") as output:
                        picture.save(output, format="PNG", optimize=True)
                    digest = sha256(target.read_bytes()).hexdigest()
                    if digest in hashes:
                        target.unlink()
                        raise RuntimeError("The original camera returned a retained frame at two different times")
                    hashes.add(digest)
                    frames.append({"name": name, "sha256": digest, "bytes": target.stat().st_size, **motion})
                    notes = {key: value for key, value in motion.items() if key != "nativeSkirtSamples"}
                    print(json.dumps({"activeOriginalStageFrame": notes}), flush=True)
                except (RuntimeError, subprocess.SubprocessError) as error:
                    misses.append({"requestedSeconds": timestamp, "failureType": type(error).__name__})
                    print(json.dumps({"activeOriginalStageMiss": misses[-1]}), flush=True)
    except Exception as error:
        if not frames:
            raise
        misses.append({"failureType": type(error).__name__, "phase": "nativeObserver"})
    ensure(frames, "No active Original Stage frame was verified")
    if shot_prefix == "control":
        pause = select(tree(device), label=PAUSE, enabled=True)
        if pause:
            tap(device, pause)
    return {"scene": 93000, "viewport": list(viewport), "layout": layout, "nativeWorker": True,
            "nativeWorkerIdentity": [int(worker), int(worker_start)],
            "frames": frames, "misses": misses}
