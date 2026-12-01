"""Classify an exact native title prompt from private startup receipts."""

import hashlib
import json
import math
import re

from stock_uikit_exit import BUNDLE


MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_PNG_BYTES = 32 * 1024 * 1024
GAME_RECT = ("x", "y", "width", "height")
QUARTZ_RECT = ("X", "Y", "Width", "Height")


def _json(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError("No private startup receipt")
    with path.open("rb") as stream:
        raw = stream.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("Private startup receipt exceeds bound")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Invalid private startup receipt")
    return parsed


def _number(value):
    return type(value) in (float, int) and math.isfinite(value)


def _rect(row, fields):
    result = tuple(row[key] for key in fields)
    if not all(_number(value) for value in result) or not all(value > 50 for value in result[2:]):
        raise ValueError("Invalid observed window")
    return result


def _same(a, b, tolerance):
    return all(abs(x - y) < tolerance for x, y in zip(a, b))


def _owned_window(rows, expected):
    if not isinstance(rows, list):
        raise ValueError("Invalid owned window list")
    visible = [row for row in rows if isinstance(row, dict) and row.get("kCGWindowLayer") == 0
               and row["kCGWindowBounds"]["Width"] > 50 and row["kCGWindowBounds"]["Height"] > 50]
    [row] = visible
    if type(row.get("kCGWindowNumber")) is not int or row["kCGWindowNumber"] != expected:
        raise ValueError("Window identity changed")
    return _rect(row["kCGWindowBounds"], QUARTZ_RECT)


def _host_window(path, pid, window):
    host = _json(path)
    [app] = host["applications"]
    if (host.get("frontmost_pid") != pid or host.get("screen_capture_authorized") is not True or
            app.get("pid") != pid or app.get("bundle_identifier") != BUNDLE or app.get("active") is not True or
            not isinstance(app.get("bundle_path"), str) or not app["bundle_path"]):
        raise ValueError("Original game no longer owns this foreground window")
    return app["bundle_path"], _owned_window(app["windows"], window)


def _observed_vision(folder, pid):
    observed = _json(folder / "initial.json")
    result = _json(folder / "result.json")
    window = observed["window"]
    identifier = window["id"]
    width = observed["imageWidth"]
    height = observed["imageHeight"]
    digest = observed["screenshotSHA256"]
    bounds = _rect(window, GAME_RECT)
    if (window.get("pid") != pid or type(identifier) is not int or not 0 < identifier <= 0xFFFFFFFF or
            result != {"status": "CAPTURED_REAL_PID_WINDOW_OCR", "action": "snapshot", "pid": pid,
                       "windowID": identifier} or observed["screenshot"] != "initial.png" or
            not _number(observed["capturedUptime"]) or observed["capturedUptime"] <= 0 or
            type(width) is not int or type(height) is not int or not (0 < width <= 8192 and 0 < height <= 8192) or
            abs((width / bounds[2]) / (height / bounds[3]) - 1) >= 0.015 or
            not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None):
        raise ValueError("Invalid original Vision snapshot")
    screenshot = folder / "initial.png"
    if (screenshot.is_symlink() or not screenshot.is_file() or screenshot.stat().st_size > MAX_PNG_BYTES):
        raise ValueError("Unverified original Vision snapshot file")
    with screenshot.open("rb") as stream:
        header = stream.read(24)
        if (header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" or
                (int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")) != (width, height)):
            raise ValueError("Invalid snapshot signature or dimensions")
        stream.seek(0)
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError("Snapshot and Vision receipt differ")
    return observed, identifier, bounds


CAPTION_RESULTS = ("invalid_rows", "missing_exact_caption", "no_confident_caption",
                   "multiple_confident_captions", "invalid_normalized_box",
                   "outside_lower_quarter", "outside_center_band", "eligible")
CAPTION_OCCURRENCES = ("none", "one", "multiple")


def _caption_diagnostic(observed):
    texts = observed["text"]
    if not isinstance(texts, list) or len(texts) > 512:
        return "invalid_rows", "none", None
    exact = [row for row in texts if isinstance(row, dict) and isinstance(row.get("text"), str) and
             " ".join(row["text"].split()).casefold() == "tap to start"]
    if not exact:
        return "missing_exact_caption", "none", None
    occurrence = "one" if len(exact) == 1 else "multiple"
    matches = [row for row in exact if _number(row.get("confidence")) and 0.75 <= row["confidence"] <= 1]
    if not matches:
        return "no_confident_caption", occurrence, None
    if len(matches) != 1:
        return "multiple_confident_captions", occurrence, None
    box = tuple(matches[0].get(key) for key in GAME_RECT)
    if not all(_number(value) for value in box):
        return "invalid_normalized_box", occurrence, None
    x, y, width, height = box
    if not (0 <= x < x + width <= 1 and 0 <= y < y + height <= 1):
        return "invalid_normalized_box", occurrence, None
    if y + height > 0.25:
        return "outside_lower_quarter", occurrence, None
    if not 0.25 <= x + width / 2 <= 0.75:
        return "outside_center_band", occurrence, None
    return "eligible", occurrence, box


def _caption(observed):
    return _caption_diagnostic(observed)[2]


def original_title_metadata(folder, observed, startup_pass, original_sha, *, authenticated_samples=None):
    result = {"same_original_window_verified": False, "native_title_prompt_observed": False}
    pid = observed.get("actual_pid")
    if (startup_pass is not True or type(pid) is not int or pid <= 0 or observed.get("role") != "original-control" or
            observed.get("sha256") != original_sha or observed.get("bundle_id") != BUNDLE):
        return result
    try:
        initial, window, bounds = _observed_vision(folder / "vision-initial", pid)
        final, final_window, final_bounds = _observed_vision(folder / "vision-final", pid)
        before_app, before = _host_window(folder / "game-initial-host.json", pid, window)
        after_app, after = _host_window(folder / "game-final-host.json", pid, window)
        ax = _json(folder / "ax-original-control" / "accessibility.json")
        if (ax.get("pid") != pid or ax.get("bundle_identifier") != BUNDLE or ax.get("AX_trusted") is not True or
                ax.get("action") != {"command": "dump", "performed": False} or
                not isinstance(ax.get("elements"), list) or any(
                    isinstance(row, dict) and isinstance(row.get("AXIdentifier"), str) and
                    row["AXIdentifier"].startswith("SIFASFeatures.") for row in ax["elements"])):
            return result
        if (window != final_window or before_app != after_app or
                initial["capturedUptime"] >= final["capturedUptime"] or not all(
                    _same(bounds, proof, 0.5) for proof in (final_bounds, before, after, _owned_window(ax["windows"], window)))):
            return result
        result["same_original_window_verified"] = True
        if authenticated_samples is not None:
            authenticated_samples.extend((initial, final))
        first, second = _caption(initial), _caption(final)
        result["native_title_prompt_observed"] = first is not None and second is not None and _same(first, second, 0.02)
    except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError):
        pass
    return result
