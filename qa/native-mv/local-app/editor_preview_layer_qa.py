"""Check Android compositor pixels where real editor overlays cross Unity."""

import json
import re

from PIL import Image

from editor_floor_render_qa import center_preview, surface_bounds
from editor_transport_qa import ensure, wait_for


def verify_preview_layer(editor, device, pid, read, evidence_path, evidence):
    evidence["stage"] = "preparing-paused-compositor"
    ensure(read().get("viewportComposited") is True, "The Android bridge did not report a composited preview")
    wait_for("the WebView to expose only the MV stage", lambda: editor.visible("body.mv-composited-preview"), 10)
    editor.seek(6.1)
    frame = wait_for("the paused MV frame for the menu check", read, 15,
                     lambda status: not status["playing"] and abs(status["time"] - 6.1) < 0.1)
    # At tablet widths the right-aligned menu opens over the inspector. Fold
    # the inspector with its own control so the same menu crosses Unity.
    side_panel = "#mv-inspector-toggle"
    expanded = editor.visible(side_panel + '[aria-expanded="true"]')
    if expanded:
        editor.click(side_panel, touch=True)
        wait_for("the side inspector to fold", lambda: editor.visible(side_panel + '[aria-expanded="false"]'), 5)
    bounds = center_preview(editor, device, pid)

    def capture(phase):
        path = evidence_path.with_name(f"{evidence_path.stem}-preview-layer-{phase}.png")
        ensure(device.capture_preview(path, pid), "Android did not capture the composed MV editor")
        evidence.setdefault("captures", {})[phase] = path.name
        current = read()
        ensure(not current["playing"] and abs(current["time"] - frame["time"]) < 0.05,
               "The original frame changed during the menu composition check")
        with Image.open(path) as image:
            ensure(bounds[0] >= 0 and bounds[1] >= 0 and bounds[2] <= image.width and bounds[3] <= image.height,
                   "The MV viewport was outside the Android screenshot")
            return image.crop(bounds).convert("RGB")

    def measure_overlap(selector):
        return editor.evaluate(f"""(() => {{
            const panel = document.querySelector({json.dumps(selector)});
            if (!panel) return null;
            const scene = document.querySelector('#mv-scene').getBoundingClientRect();
            const viewport = visualViewport;
            const stage = {{left: Math.max(scene.left, viewport.offsetLeft), top: Math.max(scene.top, viewport.offsetTop),
                            right: Math.min(scene.right, viewport.offsetLeft + viewport.width),
                            bottom: Math.min(scene.bottom, viewport.offsetTop + viewport.height)}};
            const box = panel.getBoundingClientRect();
            const left = Math.max(stage.left, box.left + 4), right = Math.min(stage.right, box.right - 4);
            const top = Math.max(stage.top, box.top + 4), bottom = Math.min(stage.bottom, box.bottom - 4);
            if (right - left < 8 || bottom - top < 8) return null;
            const width = stage.right - stage.left, height = stage.bottom - stage.top;
            return {{ left: (left - stage.left) / width, right: (right - stage.left) / width,
                      top: (top - stage.top) / height, bottom: (bottom - stage.top) / height,
                      background: getComputedStyle(panel).backgroundColor }};
        }})()""", read_only=True)

    def foreground_pixels(overlap, source, overlay):
        color = tuple(map(int, re.findall(r"\d+", overlap["background"])))
        ensure(len(color) == 3, "The actual editor panel did not provide an opaque RGB background")
        box = (round(overlap["left"] * source.width), round(overlap["top"] * source.height),
               round(overlap["right"] * source.width), round(overlap["bottom"] * source.height))

        def matching_fraction(image):
            area = image.crop(box)
            return sum(max(abs(a - b) for a, b in zip(pixel, color)) <= 6
                       for pixel in area.getdata()) / (area.width * area.height)

        return box, matching_fraction(source), matching_fraction(overlay)

    def unchanged_pixels(source, overlay, bounds):
        first, second = source.crop(bounds), overlay.crop(bounds)
        return sum(max(abs(a - b) for a, b in zip(before, after)) <= 12
                   for before, after in zip(first.getdata(), second.getdata())) / (first.width * first.height)

    clipped = capture("stage")
    menu = "#mv-panel-menu[open] #mv-panel-options"
    editor.evaluate("document.querySelector('#mv-panel-menu > summary').click()")
    wait_for("the real panel menu to open", lambda: editor.visible(menu), 5)
    overlap = measure_overlap(menu)
    evidence["menuUsesNormalPosition"] = overlap is not None
    if overlap is None:
        # The tablet's short viewport can put the toolbar above the stage.
        # Move the real menu into the stage for the pixel test without scrolling either pane.
        editor.evaluate(f"""(() => {{
            const menu = document.querySelector({json.dumps(menu)});
            const stage = document.querySelector('#mv-scene').getBoundingClientRect();
            const top = Math.max(stage.top, visualViewport.offsetTop);
            const right = Math.min(stage.right, visualViewport.offsetLeft + visualViewport.width);
            Object.assign(menu.style, {{position: 'fixed', inset: 'auto',
                top: `${{top + 8}}px`, left: `${{right - menu.offsetWidth - 8}}px`}});
        }})()""")
        overlap = wait_for("the opened panel menu to cross the Unity stage", lambda: measure_overlap(menu), 5)
    evidence.update({"stage": "measuring-overlaid-menu", "viewport": bounds, "menuOverlap": overlap})
    ensure(surface_bounds(editor, device, pid) == bounds, "Opening the editor menu changed the original viewport")
    overlaid = capture("menu")
    box, before, after = foreground_pixels(overlap, clipped, overlaid)
    uncovered = (clipped.width // 8, clipped.height // 4,
                 min(box[0] - 12, clipped.width // 2), clipped.height * 3 // 4)
    ensure(uncovered[2] - uncovered[0] >= 40, "The menu did not leave enough stage visible for the compositor check")
    stage = clipped.crop(uncovered)
    ensure(len(stage.getcolors(stage.width * stage.height)) > 64,
           "The uncovered compositor region did not contain a detailed Unity frame")
    unchanged = unchanged_pixels(clipped, overlaid, uncovered)
    evidence.update({"menuColorShareBefore": round(before, 4), "menuColorShareOpen": round(after, 4),
                     "unchangedVisibleStageShare": round(unchanged, 4)})
    ensure(after >= 0.35 and after - before >= 0.25 and unchanged >= 0.7,
           "The Android compositor did not show the editor menu above the visible Unity frame")
    editor.evaluate("""(() => {
        document.querySelector('#mv-panel-menu > summary').click();
        document.querySelector('#mv-panel-options').removeAttribute('style');
    })()""")
    wait_for("the real panel menu to close", lambda: not editor.visible("#mv-panel-menu[open]"), 5)

    evidence["stage"] = "measuring-overlaid-dialog"
    editor.evaluate("document.querySelector('#mv-import-game').click()")
    overlap = wait_for("the real song picker to cross the Unity stage", lambda: measure_overlap("#mv-game-picker[open]"), 8)
    ensure(editor.visible("body.mv-composited-preview") and surface_bounds(editor, device, pid) == bounds,
           "The Android MV dialog detached or moved the underlying Unity surface")
    _, before, after = foreground_pixels(overlap, clipped, capture("dialog"))
    evidence.update({"dialogOverlap": overlap, "dialogColorShareBefore": round(before, 4),
                     "dialogColorShareOpen": round(after, 4)})
    ensure(after >= 0.25 and after - before >= 0.2,
           "The Android compositor did not show the song picker above Unity")
    editor.evaluate("document.querySelector('#mv-game-close').click()")
    wait_for("the real song picker to close", lambda: not editor.visible("#mv-game-picker"), 5)
    restored = unchanged_pixels(clipped, capture("restored"), uncovered)
    evidence["restoredStageShare"] = round(restored, 4)
    ensure(restored >= 0.7, "Closing the editor dialog did not restore the same visible original MV frame")
    if expanded:
        editor.click(side_panel, touch=True)
    evidence["stage"] = "editor-overlays-composited-over-unity"

