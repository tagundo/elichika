"""Capture the actual Android Original 0540 Stage viewport on disposable QA."""

from hashlib import sha256
from io import BytesIO
import json
import re
import shutil
import subprocess
import time

from PIL import Image, ImageChops

from editor_transport_qa import APP, ensure, position, wait_for


TIME = re.compile(r"(?<!\d)(\d+):(\d{2}(?:\.\d+)?)\s*/\s*(\d+):(\d{2}(?:\.\d+)?)(?!\d)")
BOUNDS = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")
PLAY = ("Play", "재생", "再生")
PAUSE = ("Pause", "일시 정지", "一時停止")
SIDE_PANEL = ("Side panel", "사이드 패널", "サイドパネル")
TIMELINE_GRIP = ("Timeline height", "타임라인 높이", "タイムラインの高さ")
PNG_NAMES = {
    55.0: "0540-Body-Android-Original-Stage-55s.png",
    79.35: "0540-Body-Android-Original-Stage-79p35s.png",
    80.0: "0540-Body-Android-Original-Stage-80s.png",
    80.45: "0540-Body-Android-Original-Stage-80p45s.png",
}
VIDEO_NAME = "0540-Body-Android-Original-Stage-79s.mp4"
VIDEO_START_SECONDS = 78.8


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


def playing_picture(device, pid, worker, viewport, directory, timestamp, tree, select, tap):
    paused = seek(device, timestamp, tree, select, tap)
    frame = visible_picture(device, pid, worker, viewport, directory)
    nodes = tree(device)
    after = live_clock(nodes)
    ensure(after is not None and abs(after[0] - paused) <= .04, "The named Original snapshot was not at a held playhead")
    play = select(nodes, label=PLAY, enabled=True)
    ensure(play is not None, "Stage Play was unavailable after seeking")
    tap(device, play)
    clock = wait_for("the original Stage clock to advance after Play", lambda: live_clock(tree(device)), 30,
                     lambda value: value is not None and value[0] > paused + .20)
    first = visible_picture(device, pid, worker, viewport, directory)
    time.sleep(.8)
    second = visible_picture(device, pid, worker, viewport, directory)
    latest = live_clock(tree(device))
    change = picture_change(first, second)
    motion = {"requestedSeconds": timestamp, "snapshotSeconds": paused, "playingSeconds": clock[0],
              "clockAfterPlaybackCheck": latest[0] if latest else None, "pausedToPlayingPixels": round(picture_change(frame, first), 6),
              "playingPixelChange": round(change, 6)}
    print(json.dumps({"nativeViewCapture": motion}), flush=True)
    ensure(latest and latest[0] > clock[0] and change >= .002,
           "The rendered Original viewport did not visibly advance in the requested playback window")
    return frame, motion


def try_record(device, pid, worker, viewport, directory, tree, select, tap):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return None
    remote = "/data/local/tmp/elichika-0540-original-capture.mp4"
    raw = directory / ".temporary-full-display.mp4"
    path = directory / VIDEO_NAME
    keep = False
    try:
        play = select(tree(device), label=PLAY, enabled=True)
        if play is not None:
            tap(device, play)
        elif select(tree(device), label=PAUSE, enabled=True) is None:
            return None
        device.run("shell", "screenrecord", "--time-limit", "5", "--bit-rate", "8000000", remote, timeout=17)
        with raw.open("xb") as enclosed:
            subprocess.run([*device.command, "exec-out", "cat", remote], stdout=enclosed,
                           stderr=subprocess.DEVNULL, check=True, timeout=12)
        if not 0 < raw.stat().st_size <= 12 * 1024 * 1024 or device.renderer_pid(pid) != worker:
            return None
        x, y, width, height = viewport
        # Crop only the exact rendered rectangle. H.264 4:2:0 needs even edges.
        crop = f"crop={width & ~1}:{height & ~1}:{x}:{y}"
        ffmpeg = ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(raw)]
        subprocess.run([*ffmpeg, "-vf", crop, "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-preset", "fast", "-crf", "20", "-movflags", "+faststart", str(path)],
                       check=True, timeout=25, capture_output=True)
        seconds = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                                 "-of", "default=nw=1:nk=1", str(path)], timeout=12, text=True))
        if not 3 <= seconds <= 5.5 or not 0 < path.stat().st_size <= 12 * 1024 * 1024 or device.worker_viewport(pid) != viewport:
            return None
        images = []
        for point in (0.65, 2.8):
            frame = subprocess.check_output(["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", str(point),
                                             "-i", str(path), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"], timeout=12)
            with Image.open(BytesIO(frame)) as picture:
                images.append(picture.convert("RGB").resize((96, 54)))
        ensure(ImageChops.difference(*images).convert("L").point(lambda value: 255 if value >= 12 else 0).histogram()[255] >= 12,
               "The recorded original display did not visibly advance")
        keep = True
        return {"name": path.name, "sha256": sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size,
                "seconds": seconds, "audio": False}
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return None
    finally:
        try:
            device.run("shell", "rm", "-f", remote, timeout=5, required=False)
        except subprocess.SubprocessError:
            pass  # The runner removes the disposable guest after the PNG gate.
        raw.unlink(missing_ok=True)
        if not keep:
            path.unlink(missing_ok=True)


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
        for target in (55.0, 79.35, 80.0, 80.45):
            for attempt, lead in enumerate((1.15, .88, 1.42), 1):
                seek(device, target - lead, tree, select, tap)
                setup = body("arm", [target])
                ensure(setup.get("mainThread") is True and setup.get("memberId") == 9
                       and setup.get("jointCount") >= 29
                       and type(setup.get("directorTime")) in (int, float)
                       and target - 2.25 <= setup["directorTime"] <= target - .20,
                       "BODY_STAGE_PLAYHEAD_UNAVAILABLE")
                play = select(tree(device), label=PLAY, enabled=True)
                ensure(play is not None, "BODY_STAGE_PLAY_UNAVAILABLE")
                tap(device, play)

                def finished():
                    progress = body("progress") or {}
                    latest = progress.get("latestSeconds")
                    return type(latest) in (int, float) and latest >= target + .31

                wait_for("Original Stage playback to cross the actual joint scan window", finished, 23, interval=.3)
                outcome = body("finish")
                ensure(outcome is not None and device.renderer_pid(pid) == worker, "BODY_STAGE_POST_RENDER_UNAVAILABLE")
                times = [sample["seconds"] for sample in outcome["samples"]]
                print(json.dumps({"bodyClockWindow": {"target": target, "attempt": attempt,
                                                       "observed": times, "discarded": outcome["discarded"]}}),
                      flush=True)
                if any(abs(target - time) <= .22 for time in times):
                    groups.append(([target], setup, outcome))
                    break
            else:
                raise RuntimeError("BODY_RENDER_TARGET_MISSING_AFTER_RETRY")
        pause = select(tree(device), label=PAUSE, enabled=True)
        if pause is not None:
            tap(device, pause)
        wait_for("the signed Original Stage paused after body observation",
                 lambda: select(tree(device), label=PLAY, enabled=True), 20,
                 lambda value: value is not None)
    return pose_report(groups)


def capture_original(device, pid, directory, tree, select, tap, *, post_observer=None):
    directory.mkdir(mode=0o700)
    worker, viewport = wait_for("the original Unity frame of exact GL live 93000",
                                lambda: worker_ready(device, pid), 185, interval=1)
    device.require_same_apk_uid(pid, worker)
    ensure(set(device.original_mappings(worker)) == {"libunity.so", "libil2cpp.so"},
           "The Android worker did not map the actual Original Unity runtime")
    viewport, layout = expand_preview(device, pid, viewport, tree, select, tap)
    frames = []
    for timestamp, name in PNG_NAMES.items():
        picture, motion = playing_picture(device, pid, worker, viewport, directory, timestamp, tree, select, tap)
        target = directory / name
        with target.open("xb") as output:
            picture.save(output, format="PNG", optimize=True)
        frames.append({"name": name, "sha256": sha256(target.read_bytes()).hexdigest(), "bytes": target.stat().st_size,
                       **motion})
    video_start = seek(device, VIDEO_START_SECONDS, tree, select, tap)
    video = try_record(device, pid, worker, viewport, directory, tree, select, tap)
    if video is not None:
        video["playheadBeforeRecordSeconds"] = video_start
    return {"scene": 93000, "viewport": list(viewport), "layout": layout, "nativeWorker": True,
            "frames": frames, "video": video,
            "postObservation": measure_post(device, worker, post_observer, tree, select, tap) if post_observer else None}
