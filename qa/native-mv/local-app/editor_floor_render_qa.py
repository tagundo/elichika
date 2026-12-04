"""Opt-in ARM64 QA for the original Floor effect at its old and new times."""

import math
import os
import re
from time import monotonic
from xml.etree import ElementTree

from PIL import Image, ImageChops

from editor_live_floor_qa import FLOOR_FRAME_TIME, SOURCE_START, TARGET_START
from editor_transport_qa import APP, ensure, wait_for


OLD_TIME = FLOOR_FRAME_TIME
NEW_TIME = TARGET_START + (OLD_TIME - SOURCE_START)
WINDOWS = {"old": OLD_TIME, "new": NEW_TIME}
SAMPLE_TOLERANCE = 0.030
RENDER_SAMPLE = re.compile(
    r"Original Floor render frame=(?P<frame>\d+) revision=(?P<revision>\d+)"
    r" root=(?P<root>\d+(?:\.\d+)?) owner=(?P<owner>\d+(?:\.\d+)?)"
    r" expected=(?P<expected>\d+) active=(?P<active>[01]) systems=(?P<systems>\d+)"
    r" emitting=(?P<emitting>\d+) particles=(?P<particles>\d+)"
    r" visible=(?P<visible>\d+) visibleParticles=(?P<visibleParticles>\d+)"
    r" quality=(?P<quality>-?\d+) stage=(?P<stage>-?\d+) overlay=(?P<overlay>-?\d+) mutedLayers=\d+"
    r" cameraPaused=(?P<cameraPaused>-?\d+) cameraDraws=(?P<cameraDraws>-?\d+)"
    r" timelinePlaying=(?P<timelinePlaying>[01]) musicPaused=(?P<musicPaused>[01]) audioMS=(?P<audioMS>-?\d+)"
)


def render_samples(device, pid):
    renderer = device.renderer_pid(pid)
    if renderer is None:
        return []
    text = device.run("logcat", "-d", "-b", "main", "--pid=" + str(renderer), "-v", "brief", "-s",
                      "ElichikaNativeMV:I")
    return [{key: float(raw) if key in ("root", "owner") else int(raw) for key, raw in row.groupdict().items()}
            for row in RENDER_SAMPLE.finditer(text)]


def webview_bounds(device):
    path = "/data/local/tmp/elichika-floor-render-qa.xml"
    device.run("shell", "uiautomator", "dump", path, timeout=20)
    try:
        root = ElementTree.fromstring(device.run("shell", "cat", path))
    finally:
        device.run("shell", "rm", "-f", path, required=False)
    matches = set()
    for node in root.iter("node"):
        if node.get("package") != APP or node.get("class") != "android.webkit.WebView":
            continue
        raw = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        if raw:
            left, top, right, bottom = map(int, raw.groups())
            if right > left and bottom > top:
                matches.add((left, top, right, bottom))
    ensure(len(matches) == 1, "The current editor WebView does not have a unique Android screen rectangle")
    return matches.pop()


def surface_bounds(editor, device, pid):
    if device.isolated_editor:
        last = None
        changed = monotonic()

        def settled_surface():
            nonlocal last, changed
            current = device.worker_viewport(pid)
            if current != last:
                last = current
                changed = monotonic()
            if current and current[2] >= 250 and current[3] >= 120 and monotonic() - changed >= 0.5:
                return current
            return None

        x, y, width, height = wait_for("the Unity preview surface to settle", settled_surface, 10)
        return x, y, x + width, y + height
    left, top, right, bottom = webview_bounds(device)
    rect = editor.evaluate("""(() => {
        const box = document.querySelector('#mv-scene')?.getBoundingClientRect();
        const viewport = visualViewport;
        if (!box || !viewport || document.querySelector('dialog[open]')) return null;
        const x = box.left - viewport.offsetLeft, y = box.top - viewport.offsetTop;
        return {x, y, width: box.width, height: box.height, vpWidth: viewport.width, vpHeight: viewport.height};
    })()""", read_only=True)
    ensure(rect and rect["vpWidth"] > 0 and rect["vpHeight"] > 0 and rect["width"] > 0 and rect["height"] > 0,
           "The editor did not expose a visible native preview rectangle")
    width, height = right - left, bottom - top

    def pixel(value, css_extent, screen_extent):
        return math.floor(min(max(value / css_extent, 0), 1) * screen_extent + 0.5)

    x, y = rect["x"], rect["y"]
    bounds = (left + pixel(x, rect["vpWidth"], width), top + pixel(y, rect["vpHeight"], height),
              left + pixel(x + rect["width"], rect["vpWidth"], width),
              top + pixel(y + rect["height"], rect["vpHeight"], height))
    ensure(bounds[2] - bounds[0] >= 250 and bounds[3] - bounds[1] >= 120,
           "The original preview was clipped too tightly to capture the stage")
    return bounds


def center_preview(editor, device, pid):
    editor.evaluate("document.querySelector('#mv-scene').scrollIntoView({block: 'center', inline: 'nearest'})")
    editor.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))", read_only=True)
    return surface_bounds(editor, device, pid)


def running_stock_witness(editor, device, pid, session):
    preroll = 17.65
    editor.seek(preroll)
    wait_for("original playback before the stock Floor window", editor.original_status, 15,
             lambda status: status["session"] == session and not status["playing"] and
             math.isclose(status["time"], preroll, abs_tol=SAMPLE_TOLERANCE))
    baseline = max((sample["frame"] for sample in render_samples(device, pid)), default=0)
    editor.play_control(False)

    def observed():
        records = [sample for sample in render_samples(device, pid) if sample["frame"] > baseline]
        for sample in records:
            if 18.85 <= sample["root"] <= 19.45 and sample["expected"] == 1 and sample["visibleParticles"] > 0:
                return {"visibleEffect": True, "observation": sample}
        if records and records[-1]["root"] >= 19.5:
            return {"visibleEffect": False, "observation": records[-1]}
        return None

    try:
        return wait_for("original Unity to run into the first stock Floor clip", observed, 15, interval=0.25)
    finally:
        status = editor.original_status()
        if status["phase"] == "ready" and status["session"] == session and status["playing"]:
            editor.play_control(True)
            wait_for("original engine to pause after the running Floor sample", editor.original_status, 15,
                     lambda result: result["session"] == session and not result["playing"])


def capture_window(editor, device, pid, session, evidence_path, phase, window):
    time = WINDOWS[window]
    bounds = center_preview(editor, device, pid)
    baseline = max((sample["frame"] for sample in render_samples(device, pid)), default=0)
    editor.seek(time)

    def held(status):
        return (status["phase"] == "ready" and status["session"] == session and not status["playing"]
                and math.isclose(status["time"], time, abs_tol=SAMPLE_TOLERANCE))

    wait_for(f"the original MV paused at {time}s", editor.original_status, 15, held)
    wait_for("the visible playhead to catch up to the original MV",
             lambda: editor.evaluate("Number(document.querySelector('#mv-seek').value)", read_only=True),
             5, lambda seen: math.isclose(seen, time, abs_tol=SAMPLE_TOLERANCE))

    def sample(after_frame):
        for observed in reversed(render_samples(device, pid)):
            if observed["frame"] > after_frame and math.isclose(observed["root"], time, abs_tol=SAMPLE_TOLERANCE):
                return observed
        return None

    observed = wait_for(f"a new Unity Floor render observation at {time:.3f}s", lambda: sample(baseline),
                        12, interval=0.25)
    ensure(surface_bounds(editor, device, pid) == bounds, "The original preview resized while sampling the Floor")
    before = editor.original_status()
    ensure(held(before), "Unity moved before capturing the Floor output")
    capture = evidence_path.with_name(evidence_path.stem + f"-floor-{phase}-{window}.png")
    device.capture_preview(capture, pid)
    after = editor.original_status()
    ensure(held(after) and abs(before["time"] - after["time"]) < 0.008, "Unity moved during the compositor capture")
    ensure(capture.is_file(), "The original Android compositor PNG was not captured")
    clock_evidence = {}
    if os.environ.get("ELICHIKA_QA_FLOOR_COMPOSITOR_ONLY") == "1":
        later = wait_for("the Unity Floor and audio clocks after the capture", lambda: sample(observed["frame"]), 5)
        for row in (observed, later):
            ensure(row["cameraPaused"] == 0 and row["cameraDraws"] == 1,
                   "The original camera was not rendering the paused preview")
            ensure(row["timelinePlaying"] == 0 and row["musicPaused"] == 1 and row["audioMS"] >= 0,
                   "The original timeline or music was not paused for the Floor capture")
        ensure(later["audioMS"] == observed["audioMS"] and abs(later["root"] - observed["root"]) < 0.008,
               "The original timeline or music clock changed during the compositor capture")
        clock_evidence["unityAfterCapture"] = later
    return {"unity": observed, **clock_evidence, "bounds": bounds, "image": capture.name,
            "timeBefore": before["time"], "timeAfter": after["time"]}


def changed_pixels(first, second):
    red, green, blue = ImageChops.difference(first, second).split()
    largest = ImageChops.lighter(red, ImageChops.lighter(green, blue))
    return sum(largest.histogram()[18:])


def load_viewport(directory, row):
    with Image.open(directory / row["image"]) as screenshot:
        ensure(screenshot.format == "PNG", "Expected an actual Android PNG capture")
        x, y, right, bottom = row["bounds"]
        ensure(0 <= x < right <= screenshot.width and 0 <= y < bottom <= screenshot.height,
               "The measured Unity region is outside the Android compositor capture")
        viewport = screenshot.crop(row["bounds"]).convert("RGB")
    luminance = viewport.convert("L").histogram()
    ensure(sum(luminance[16:]) >= viewport.width * viewport.height * 0.05, "Unity preview was nearly black")
    return viewport


def verify_render(captures, directory):
    effects = {"stock": {"old": 1, "new": 0}, "retimed": {"old": 0, "new": 1},
               "restored": {"old": 1, "new": 0}}
    revisions = []
    last_frame = 0
    ensure(set(captures) == set(effects), "Stock, retimed and restored captures are all required")
    for phase in effects:
        windows = captures[phase]
        ensure(set(windows) == set(WINDOWS), f"{phase} is missing an old or new Floor time")
        samples = []
        for window in WINDOWS:
            row = windows[window]
            observed = row["unity"]
            expected = effects[phase][window]
            ensure(observed["frame"] > last_frame, f"{phase}/{window} sampled an old Unity frame")
            ensure(abs(observed["root"] - observed["owner"]) <= 0.035,
                   f"{phase}/{window} Floor director is out of sync with the root director")
            ensure(observed["expected"] == expected, f"{phase}/{window} has the wrong native clip coverage")
            if expected:
                ensure(observed["active"] == 1 and observed["visible"] > 0 and observed["visibleParticles"] > 0,
                       f"{phase}/{window} has no original visible Floor particles")
            else:
                ensure(observed["visibleParticles"] == 0, f"{phase}/{window} retained visible Floor particles")
            samples.append(observed["revision"])
            last_frame = observed["frame"]
        ensure(len(set(samples)) == 1, f"{phase} changed edits while capturing the Floor")
        revisions.append(samples[0])
    ensure(revisions[0] < revisions[1] < revisions[2], "Native edit revisions did not advance through edit and Undo")

    differences = {}
    for window in WINDOWS:
        rows = [captures[phase][window] for phase in effects]
        ensure(len({tuple(row["bounds"]) for row in rows}) == 1, f"{window} Unity viewport changed across edits")
        times = [row[key] for row in rows for key in ("timeBefore", "timeAfter")]
        ensure(max(times) - min(times) <= 0.02, f"{window} compositor scene times differ")
        stock, edited, restored = [load_viewport(directory, row) for row in rows]
        stock_edit = changed_pixels(stock, edited)
        restored_edit = changed_pixels(restored, edited)
        noise = changed_pixels(stock, restored)
        minimum = max(32, math.ceil(stock.width * stock.height * 0.001), noise * 4 + 1)
        ensure(min(stock_edit, restored_edit) >= minimum,
               f"{window} Unity pixels did not change enough to distinguish the edit from Undo")
        differences[window] = {"stockToRetime": stock_edit, "retimeToUndo": restored_edit, "stockToUndo": noise}
    return {"nativeRevisions": revisions, "changedPixels": differences,
            "source": "Android compositor, restricted to measured Unity preview rectangle", "captures": captures}
