"""Tap the exact Stage checklist cue on signed Android and witness a native frame."""

from hashlib import sha256
from importlib import import_module
import json
import time
from zipfile import ZipFile

from capture_signed_original_stage import PAUSE, PLAY, SEEK_ACK, picture_change, visible_picture
from editor_transport_qa import APP, ensure, position, wait_for
from signed_original_post_observer import observe as observe_native
from verify_signed_0540_costume_selection import stage_webview
import verify_signed_stage_document_picker as picker


TARGET = 66.8
SECONDARY_TARGET = 8.6
PACK_SHA256 = "17e75ca658504008ed5c1164709db99decd37dae10e05b0fe2077aed8c181aee"
SUMMARY = "#mv-stage-review > summary"
CHECKPOINT = '#mv-stage-review-fields li[data-mv-review-state="bound"] button'
PLAY_BUTTON = "#mv-play"


def pinned_checkpoint(path, pins, *, secondary=False):
    ensure(pins["packageSha256"] == PACK_SHA256 and pins["sourceSongId"] == "0510" and pins["originalRoster"]
           == [[1, 6, 400063008]], "Use the annotated exact R13 Daring package and Original roster")
    package_reader = import_module("native-song-pins")
    with ZipFile(path) as archive:
        manifest, _ = package_reader.small_json(archive, "manifest.json")
        catalog, _ = package_reader.small_json(archive, "catalog/standalone.json")
    review = manifest["stageReview"]["standalone"]
    timeline = package_reader.one(catalog["catalogs"]["asset_a_en.db"], "live_timeline", asset_path=pins["timelineKey"])
    ensure(review["schema"] == 1 and review["stage"] == "st013"
           and f"static/{review['stagePack']}" == pins["stagePack"]
           and review["timelinePack"] == timeline["pack_name"], "The annotation does not bind the exact R13 native files")
    target, effect_id, label = ((SECONDARY_TARGET, "efx88-450", "First active monitor cue") if secondary else
                                (TARGET, "efx88-3543", "Reported monitor pattern"))
    rows = [row for row in review["effects"] if row["id"] == effect_id]
    ensure(len(rows) == 1 and rows[0]["state"] == "bound" and rows[0]["start"] <= target < rows[0]["end"],
           "The package lacks the reviewed EFX88 interval")
    checkpoint = {"time": target, "label": label, "evidence": "gles3"}
    ensure(checkpoint in rows[0]["checkpoints"], "The annotation lacks the exact EFX88 review checkpoint")
    compact = json.dumps(review, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return {"stage": review["stage"], "stagePack": review["stagePack"], "timelinePack": review["timelinePack"],
            "installedReviewSha256": sha256(compact).hexdigest(),
            "effect": rows[0]["name"], **checkpoint}


def web_probe(device, editor, selector, *, scroll=False, mark=False):
    expression = r"""
      (() => {
        if (location.origin !== "http://127.0.0.1:8770" || location.hash !== "#mv") return {};
        const selector = QA_SELECTOR;
        const matches = document.querySelectorAll(selector), node = matches[0];
        if (matches.length !== 1 || node.disabled || !node.getClientRects().length) return {};
        if (QA_SCROLL) node.scrollIntoView({block:"center", inline:"nearest", behavior:"instant"});
        const rect = node.getBoundingClientRect(), scene = document.querySelector('#mv-scene').getBoundingClientRect();
        const vp = visualViewport;
        const [left, top] = [Math.max(vp.offsetLeft, scene.left), Math.max(vp.offsetTop, scene.top)];
        const [right, bottom] = [Math.min(vp.offsetLeft + vp.width, scene.right), Math.min(vp.offsetTop + vp.height, scene.bottom)];
        const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
        if (!node.contains(document.elementFromPoint(x, y)) || right <= left || bottom <= top) return {};
        if (QA_MARK) {
          window.__daringReviewQaTap = null;
          document.addEventListener('click', function observeClick(event) {
            if (!event.target.closest(selector)) return;
            document.removeEventListener('click', observeClick, true);
            window.__daringReviewQaTap = {trusted:event.isTrusted, x:event.clientX, y:event.clientY};
          }, true);
        }
        return {x, y, left, top, width:right-left, height:bottom-top,
          label:node.textContent.trim(), aria:node.getAttribute('aria-label'),
          effect:node.closest('li')?.querySelector('strong')?.textContent || null,
          stage:document.querySelector('#mv-stage-review-fields > p')?.textContent || null,
          reviewOpen:document.querySelector('#mv-stage-review').open,
          clock:document.querySelector('#mv-time').textContent};
      })()
    """.replace("QA_SELECTOR", json.dumps(selector)).replace("QA_SCROLL", json.dumps(scroll)).replace("QA_MARK", json.dumps(mark))
    return stage_webview(device, editor, expression)


def wait_probe(device, editor, selector, *, seconds=30):
    ready = lambda value: isinstance(value, dict) and "x" in value
    return wait_for("the real Stage checklist control", lambda: web_probe(device, editor, selector, scroll=True),
                    seconds, ready, interval=0.5)


def viewport_for(device, editor, worker):
    ensure(device.renderer_pid(editor) == worker, "The original engine worker changed")
    return wait_for("the visible native preview bounds", lambda: device.worker_viewport(editor), 12)


def physical_tap(device, editor, worker, selector, *, expected_viewport=None, mark=False):
    # A real accessibility node supplies the absolute coordinates when the
    # WebView exposes it. Resolve an exact DOM hit immediately before each tap.
    nodes = picker.tree(device)
    probe = web_probe(device, editor, selector, mark=mark)
    ensure("x" in probe, "The actual Stage checklist control moved before the physical tap")
    viewport = viewport_for(device, editor, worker)
    ensure(expected_viewport is None or expected_viewport == viewport,
           "The Original viewport shifted between the baseline image and the checklist tap")
    left, top, width, height = viewport
    css_scale = (width / probe["width"], height / probe["height"])
    x = left + round((probe["x"] - probe["left"]) * css_scale[0])
    y = top + round((probe["y"] - probe["top"]) * css_scale[1])
    labels = {label for label in (probe["label"], probe["aria"]) if label}
    candidates = {position(node) for node in nodes
                  if node.get("package") == APP and node.get("enabled") == "true"
                  and (node.get("text") in labels or node.get("content-desc") in labels)}
    accessible = [point for point in candidates if point and abs(point[0] - x) <= 24 and abs(point[1] - y) <= 24]
    coordinate_source = "live-webview-dom"
    if len(accessible) == 1:
        (x, y), = accessible
        coordinate_source = "uiautomator-accessibility-tree"
    ensure(0 <= x < 1600 and 0 <= y < 1200 and not (left <= x < left + width and top <= y < top + height),
           "The checklist control is outside Android's visible inspector")
    ensure(device.worker_viewport(editor) == viewport and device.renderer_pid(editor) == worker,
           "The signed Original viewport or worker changed before the actual tap")
    device.run("shell", "input", "tap", str(x), str(y))
    return {"position": [x, y], "coordinateSource": coordinate_source, "aria": probe["aria"],
            "viewportAtTap": list(viewport),
            "expectedBrowserPoint": [probe["left"] + (x - left) / css_scale[0],
                                     probe["top"] + (y - top) / css_scale[1]]}


def acknowledge(log, previous, target=TARGET):
    for match in reversed(list(SEEK_ACK.finditer(log))):
        token, requested, director, audio = match.groups()
        if (int(token) not in previous and abs(float(requested) - target) <= .003
                and abs(float(director) - target) <= .006 and abs(int(audio) - 1000 * target) <= 36):
            return {"token": int(token), "requestedSeconds": float(requested),
                    "directorSeconds": float(director), "audioMilliseconds": int(audio)}
    return None


def save_frame(directory, picture, filename):
    path = directory / filename
    picture.save(path, format="PNG", optimize=True)
    return {"name": path.name, "sha256": sha256(path.read_bytes()).hexdigest(), "size": list(picture.size)}


def read_clicked(device, editor):
    reported = stage_webview(device, editor, r"""(() => {
      if (location.origin !== "http://127.0.0.1:8770" || location.hash !== "#mv") return {};
      return {click:window.__daringReviewQaTap || null};
    })()""")
    return reported.get("click")


def capture_checkpoint(device, editor, worker, directory, checkpoint, read_native, receipt, *, suffix=""):
    target = checkpoint["time"]
    centiseconds = round(target * 100)
    clock_label = f"{centiseconds // 6000}:{centiseconds // 100 % 60:02d}.{centiseconds % 100:02d}"
    selector = CHECKPOINT + f"[aria-label^={json.dumps(checkpoint['label'] + ' · ', ensure_ascii=False)}]"
    witness = wait_probe(device, editor, selector)
    ensure(witness["effect"] == checkpoint["effect"] and clock_label in witness["label"]
           and checkpoint["stage"] in (witness["stage"] or ""), "The displayed checklist differs from the exact R13 checkpoint")

    viewport = viewport_for(device, editor, worker)
    initial_clock = read_native()["clock"]
    ensure(isinstance(initial_clock["directorTime"], (int, float))
           and abs(initial_clock["directorTime"] - target) > .1,
           "The Original worker requires a live director away from the review timestamp")
    initial = visible_picture(device, editor, worker, viewport, directory)
    receipt["before"] = save_frame(directory, initial, f"original-stage-before-review{suffix}.png")
    receipt.update(beforeClock=initial_clock, viewport=list(viewport))
    before_tokens = {int(row[1]) for row in SEEK_ACK.finditer(device.native_mv_log(worker))}
    receipt["checkpointTap"] = physical_tap(device, editor, worker, selector, expected_viewport=viewport, mark=True)
    clicked = wait_for("the trusted checklist click", lambda: read_clicked(device, editor), 10)
    expected_x, expected_y = receipt["checkpointTap"]["expectedBrowserPoint"]
    ensure(clicked.get("trusted") is True and abs(clicked["x"] - expected_x) < 8 and abs(clicked["y"] - expected_y) < 8,
           "The browser did not receive the actual physical checkpoint tap")
    receipt["checkpointTap"]["trusted"] = True
    receipt["ack"] = wait_for("a fresh native seek acknowledgement for the checklist tap",
                              lambda: acknowledge(device.native_mv_log(worker), before_tokens, target), 18)

    def at_target():
        clock = read_native()["clock"]
        if (isinstance(clock["directorTime"], (int, float)) and abs(clock["directorTime"] - target) <= .006
                and clock["frameCount"] > initial_clock["frameCount"]):
            return clock
        return None

    receipt["captureAttempts"] = []
    for _ in range(3):
        before = wait_for(f"the Original director at {target:.3f} seconds", at_target, 15)
        frame = visible_picture(device, editor, worker, viewport, directory)
        ensure(device.worker_viewport(editor) == viewport and device.renderer_pid(editor) == worker,
               "The worker viewport changed during the compositor capture")
        after = at_target()
        ensure(after is not None and after["frameCount"] >= before["frameCount"],
               "The original director moved away from the target during the Android capture")
        change = picture_change(initial, frame)
        receipt["captureAttempts"].append({"before": before, "after": after, "changedPixelFraction": change})
        if change >= .01:
            name = f"original-stage-checklist-{round(target * 1000):06d}.png"
            receipt.update(frame=save_frame(directory, frame, name), compositorChangedPixelFraction=change)
            break
        time.sleep(.35)
    else:
        receipt["failureSurface"] = save_frame(directory, frame, f"original-stage-frozen-after-review{suffix}.png")
        receipt["surfaceDiagnostic"] = "Original worker acknowledged the jump and held the target clock, but three unforced compositor samples retained the pre-seek image."
        raise RuntimeError("The Original Android surface stayed frozen after the checklist acknowledgement")
    picker.observe(device, "the Stage remains paused after the checklist jump", label=PLAY, enabled=True, seconds=12)
    playhead = web_probe(device, editor, PLAY_BUTTON).get("clock", "")
    ensure(playhead.startswith(f"{clock_label} / "), "The visible Stage playhead does not report the acknowledged timestamp")
    receipt["visiblePlayhead"] = playhead


def inspect_review(device, editor, worker, root, args, pins, receipt):
    checkpoint = pinned_checkpoint(args.pack, pins)
    review_path = f"{root}/native-stage-review/{pins['assetId']}/{pins['catalogSha256']}.json"
    ensure(device.run("shell", "sha256sum", review_path).split() == [checkpoint["installedReviewSha256"], review_path],
           "The native Stage did not install the authenticated checklist document")
    args.frames.mkdir(mode=0o700)
    receipt.update(nativeCheckpoint=checkpoint, workerPid=worker, originalEngine=device.original_engine(editor),
                   transport="trusted Android inspector tap", observerCameraWake=False,
                   renderEvidenceScope="Native director time bracket and changed Android compositor surface",
                   sameDrawGpuPairVerified=False)
    with observe_native(device, worker, args.apk, args.post_observer_toolkit, args.post_observer_server) as read_native:
        paused = picker.select(picker.tree(device), label=PLAY, enabled=True)
        if paused is None:
            picker.tap(device, picker.observe(device, "the real Original Pause control", label=PAUSE, enabled=True))
        picker.observe(device, "the paused Original Stage controls", label=PLAY, enabled=True, seconds=15)

        summary = wait_probe(device, editor, SUMMARY)
        if not summary["reviewOpen"]:
            receipt["openChecklistTap"] = physical_tap(device, editor, worker, SUMMARY)
        capture_checkpoint(device, editor, worker, args.frames, checkpoint, read_native, receipt)
        # Keep the primary proof independently readable if this second real
        # paused tap exposes a different failure on the reverse jump.
        second = pinned_checkpoint(args.pack, pins, secondary=True)
        additional = receipt["secondary"] = {"nativeCheckpoint": second}
        try:
            capture_checkpoint(device, editor, worker, args.frames, second, read_native, additional, suffix="-008600")
        except (RuntimeError, TimeoutError) as error:
            additional.update(status="FAIL", issue=str(error).splitlines()[0][:240])
        else:
            additional["status"] = "PASS"
    device.require_same_apk_uid(editor, worker)

    stage_name = pins["stagePack"].removeprefix("static/").encode("ascii")
    with args.capture.open("rb") as traffic:
        receipt["exactStageRequestsObserved"] = traffic.read(8 << 20).count(stage_name)
