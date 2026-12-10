#!/usr/bin/env python3
"""Build and exercise the inline viewport with real UIKit/WebKit in Simulator."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import plistlib
import re
import struct
import subprocess
import sys
import time
import uuid
import zlib


def run(*command, timeout=45, check=True):
    return subprocess.run(
        tuple(map(str, command)), check=check, capture_output=True, text=True, timeout=timeout,
    ).stdout.strip()


def safe_diagnostic(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    value = re.sub(r"https?://[^\s<>\"']+", "<URL omitted>", value or "", flags=re.I)
    value = re.sub(r"(?im)^(\s*(?:proxy-)?authorization\s*:).+$", r"\1 <redacted>", value)
    value = re.sub(r"(?i)\b((?:[a-z_]*?(?:token|password|secret|api_key))\s*=)\S+", r"\1<redacted>", value)
    return re.sub(r"(?i)\b(?:gh[pousr]_|github_pat_)[a-z0-9_]+", "<redacted>", value)


def wait_json(path, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            return json.loads(path.read_text())
        time.sleep(0.15)
    raise RuntimeError(f"Simulator app produced no {path.name}")


def prepare_owned_simulator(report, out, bundle):
    # Use the official runner's compatible-device selection (including its
    # cold 120 s inventories), GUI request, and environment-only boot budgets.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ci"))
    from run_simulator import choose_runtime_and_types, request_simulator_gui

    runtime, devices = choose_runtime_and_types(selection_path=out / "runtime-selection.json")
    model = devices[0]
    device = str(uuid.UUID(run("xcrun", "simctl", "create", f"ElichikaInlineMV-{bundle[-8:]}",
                               model["identifier"], runtime["identifier"], timeout=15))).upper()
    # Publish our own device identity before boot so failures still clean it up.
    report.update(device=device, model=model["name"], runtime=runtime["version"])

    run("xcrun", "simctl", "boot", device, timeout=15)
    run("xcrun", "simctl", "bootstatus", device, "-b", timeout=300)
    gui = request_simulator_gui(device, out / "optional-gui-request.json")
    report["gui_request_accepted"] = gui["gui_request_accepted"]
    return device


def install_probe(device, bundle, app, attempts):
    # The full-candidate installer is controlled by its job deadline. This
    # optional probe gives MobileInstallation a separate budget inside its
    # shorter CI job and retries only failures likely to clear on the same OS.
    attempt_timeouts = (180, 120)
    for number, timeout in enumerate(attempt_timeouts, start=1):
        began = time.monotonic()
        entry = {"attempt": number, "timeout_seconds": timeout}
        attempts.append(entry)
        try:
            run("xcrun", "simctl", "install", device, app, timeout=timeout)
            entry["outcome"] = "installed"
            return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            stderr = safe_diagnostic(error.stderr)
            entry.update(outcome="failed", error=safe_diagnostic(str(error)), stderr=stderr[-8000:])
            recoverable = isinstance(error, subprocess.TimeoutExpired) or any(
                reason in stderr.lower() for reason in (
                    "timed out", "timeout", "connection interrupted", "connection invalid",
                    "temporarily unavailable", "device is busy", "operation in progress",
                )
            )
            if number == len(attempt_timeouts) or not recoverable:
                raise
            # Killing simctl on a timeout may leave the OS install in progress.
            # Use only our private bundle ID and verify its app bundle finished.
            try:
                installed = Path(run("xcrun", "simctl", "get_app_container", device, bundle, "app", timeout=20))
                if ((installed / "Info.plist").read_bytes() == (app / "Info.plist").read_bytes() and
                        (installed / "ELInlineMVProbe").read_bytes() == (app / "ELInlineMVProbe").read_bytes()):
                    entry["outcome"] = "installed_after_interrupted_command"
                    return
            except (OSError, subprocess.SubprocessError):
                pass
            print(f"Retrying the probe install on the same Simulator after attempt {number}")
        finally:
            entry["elapsed_seconds"] = round(time.monotonic() - began, 3)


def use_existing_simulator(device):
    requested = str(uuid.UUID(device)).upper()
    records = json.loads(run("xcrun", "simctl", "list", "devices", "booted", "--json"))["devices"]
    if any(row["udid"].upper() == requested and row["state"] == "Booted"
           for runtime, devices in records.items() if ".iOS-" in runtime for row in devices):
        return requested
    raise RuntimeError("The requested iOS Simulator device is not booted")


def build_app(out, bundle, native_source):
    sdk = run("xcrun", "--sdk", "iphonesimulator", "--show-sdk-path")
    compiler = run("xcrun", "--sdk", "iphonesimulator", "--find", "clang++")
    source = Path(__file__).with_name("InlineMVViewportProbe.mm")
    app = out / "ELInlineMVProbe.app"
    app.mkdir()
    (app / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": bundle, "CFBundleExecutable": "ELInlineMVProbe",
        "CFBundleName": "ELInlineMVProbe", "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
        "MinimumOSVersion": "13.0", "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
        "LSRequiresIPhoneOS": True, "UIDeviceFamily": [1], "UILaunchScreen": {},
        "UISupportedInterfaceOrientations": ["UIInterfaceOrientationPortrait"],
    }))
    triplet = f"{platform.machine()}-apple-ios13.0-simulator"
    run(compiler, "-target", triplet, "-isysroot", sdk, "-std=c++17",
        "-fobjc-arc", "-fblocks", "-Wall", "-Wextra", "-Werror",
        "-Wno-nullability-completeness", "-Wno-deprecated-declarations", "-I", native_source, source,
        "-framework", "Foundation", "-framework", "UIKit", "-framework", "WebKit",
        "-framework", "QuartzCore", "-framework", "CoreGraphics", "-o", app / "ELInlineMVProbe", timeout=55)
    run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
    return app


def paeth(left, up, corner):
    guess = left + up - corner
    distances = abs(guess - left), abs(guess - up), abs(guess - corner)
    if distances[0] <= distances[1] and distances[0] <= distances[2]:
        return left
    return up if distances[1] <= distances[2] else corner


def read_simulator_png(path):
    """Read the native simctl 8-bit truecolor (RGB or RGBA) PNG without third-party packages."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path.name} is not a PNG")
    offset = 8
    compressed = []
    width = height = channels = 0
    while offset + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        contents = data[offset + 8:offset + 8 + length]
        if len(contents) != length or offset + length + 12 > len(data):
            raise ValueError(f"{path.name} has a truncated PNG chunk")
        offset += length + 12
        if kind == b"IHDR":
            width, height, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", contents)
            if (not 0 < width <= 4096 or not 0 < height <= 4096 or depth != 8 or
                    color not in (2, 6) or compression or filtering or interlace):
                raise ValueError(f"{path.name} has unsupported simctl PNG encoding")
            channels = 3 if color == 2 else 4
        if kind == b"IDAT":
            compressed.append(contents)
        if kind == b"IEND":
            break
    if not channels or not compressed:
        raise ValueError(f"{path.name} is missing PNG image data")
    stride = width * channels
    raw = zlib.decompress(b"".join(compressed))
    if len(raw) != (stride + 1) * height:
        raise ValueError(f"{path.name} has inconsistent image dimensions")
    rows = []
    up = bytearray(stride)
    for y in range(height):
        offset = y * (stride + 1)
        mode, row = raw[offset], bytearray(raw[offset + 1:offset + 1 + stride])
        if mode not in range(5):
            raise ValueError(f"{path.name} has an unknown PNG filter")
        if mode == 2:
            row = bytearray((current + above) & 255 for current, above in zip(row, up))
        elif mode:
            for i, sample in enumerate(row):
                left = row[i - channels] if i >= channels else 0
                above = up[i]
                if mode == 1:
                    prediction = left
                elif mode == 3:
                    prediction = (left + above) // 2
                else:
                    prediction = paeth(left, above, up[i - channels] if i >= channels else 0)
                row[i] = (sample + prediction) & 255
        rows.append(row)
        up = row
    return width, height, channels, rows


def pixels_in(rect, screen, width, height):
    sx, sy = width / screen["width"], height / screen["height"]
    x = (rect["x"] - screen["x"]) * sx
    y = (rect["y"] - screen["y"]) * sy
    return (max(0, round(x)), max(0, round(y)), min(width, round(x + rect["width"] * sx)),
            min(height, round(y + rect["height"] * sy)))


def inspect_screenshot(path, geometry, showing):
    width, height, channels, rows = read_simulator_png(path)
    screen = geometry["screen"]
    box = pixels_in(geometry["renderer_box"], screen, width, height)
    fit = pixels_in(geometry["fitted_surface"], screen, width, height)
    timeline = pixels_in(geometry["timeline"], screen, width, height)
    overlay = pixels_in(geometry["overlay"], screen, width, height)
    panel = pixels_in(geometry["panel"], screen, width, height)
    inside = outside = beyond_fit = yellow = orange = magenta = black = 0
    left, top, right, bottom = box
    fx0, fy0, fx1, fy1 = fit
    tx0, ty0, tx1, ty1 = timeline
    ox0, oy0, ox1, oy1 = overlay
    px0, py0, px1, py1 = panel
    # Permit a two-pixel sampling edge for CoreAnimation antialiasing.
    for y, row in enumerate(rows):
        for x in range(width):
            i = x * channels
            r, g, b = row[i], row[i + 1], row[i + 2]
            if channels == 4 and row[i + 3] < 240:
                continue
            if r < 45 and g > 205 and b > 205:
                if left - 2 <= x < right + 2 and top - 2 <= y < bottom + 2:
                    inside += 1
                else:
                    outside += 1
                if not (fx0 - 2 <= x < fx1 + 2 and fy0 - 2 <= y < fy1 + 2):
                    beyond_fit += 1
            if tx0 <= x < tx1 and ty0 <= y < ty1 and r > 205 and g > 205 and b < 45:
                yellow += 1
            if ox0 <= x < ox1 and oy0 <= y < oy1 and r > 205 and 80 < g < 190 and b < 45:
                orange += 1
            if px0 <= x < px1 and py0 <= y < py1 and r > 205 and g < 45 and b > 205:
                magenta += 1
            if left <= x < right and top <= y < bottom and max(r, g, b) < 45:
                black += 1
    fit_area = (fit[2] - fit[0]) * (fit[3] - fit[1])
    box_area = (right - left) * (bottom - top)
    timeline_area = (tx1 - tx0) * (ty1 - ty0)
    overlay_area = (ox1 - ox0) * (oy1 - oy0)
    panel_area = (px1 - px0) * (py1 - py0)
    overlay_overlap = max(0, min(ox1, fx1) - max(ox0, fx0)) * max(0, min(oy1, fy1) - max(oy0, fy0))
    letterbox_area = box_area - fit_area
    fit_without_overlay = fit_area - overlay_overlap
    ok = (min(fit_without_overlay, letterbox_area, timeline_area, overlay_area, panel_area) > 0 and
          overlay_overlap >= overlay_area * 0.90 and outside == beyond_fit == 0 and
          yellow >= timeline_area * 0.65 and orange >= overlay_area * 0.65 and magenta >= panel_area * 0.85 and
          (inside >= fit_without_overlay * 0.70 and black >= letterbox_area * 0.70 if showing
           else inside == 0 and black >= box_area * 0.80))
    return {"ok": ok, "screenshot_width": width, "screenshot_height": height, "renderer_box_px": box,
            "fitted_surface_px": fit, "timeline_px": timeline, "overlay_px": overlay, "panel_px": panel,
            "cyan_inside": inside, "cyan_outside": outside, "cyan_beyond_fitted_surface": beyond_fit,
            "yellow_timeline": yellow, "orange_overlay": orange, "magenta_panel": magenta,
            "overlay_over_fitted_surface_px": overlay_overlap, "black_renderer_box": black, "edge_tolerance_px": 2}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Fresh evidence output directory")
    parser.add_argument("--device", help="Existing booted iOS Simulator UUID, or omit to use a disposable iPhone")
    parser.add_argument("--native-source", type=Path, default=Path(__file__).resolve().parents[1],
                        help="Unified or paired native source directory containing SIFASMVInlineViewport.hpp")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = {"schema": 1, "scope": "UIKit/WebKit viewport and hit-test fixture", "actual_game_rendering": False,
              "actual_playcover": False, "ok": False}
    device = None
    install_attempted = False
    owned = args.device is None
    bundle = f"app.elichika.inline-mv-probe.{uuid.uuid4().hex}"
    try:
        if platform.system() != "Darwin" or platform.machine() not in ("arm64", "x86_64"):
            raise RuntimeError("This probe requires macOS with Xcode and iOS Simulator")
        native_source = args.native_source.resolve(strict=True)
        header = native_source / "SIFASMVInlineViewport.hpp"
        report["viewport_header_sha256"] = hashlib.sha256(header.read_bytes()).hexdigest()
        app = build_app(out, bundle, native_source)
        if owned:
            device = prepare_owned_simulator(report, out, bundle)
        else:
            device = use_existing_simulator(args.device)
        report.update(device=device, disposable_device=owned, bundle=bundle, install_attempts=[])
        install_attempted = True
        install_probe(device, bundle, app, report["install_attempts"])
        report["launch"] = run("xcrun", "simctl", "launch", device, bundle)
        documents = Path(run("xcrun", "simctl", "get_app_container", device, bundle, "data")) / "Documents"
        attached = wait_json(documents / "attached.json")
        report["attached"] = attached
        time.sleep(0.35)
        run("xcrun", "simctl", "io", device, "screenshot", out / "attached.png")
        if not attached["ok"]:
            raise RuntimeError("UIKit/WebKit attachment or timeline hit-test failed")
        (documents / "release.request").touch(exist_ok=False)
        released = wait_json(documents / "released.json")
        report["released"] = released
        if not released["ok"]:
            raise RuntimeError("UIKit viewport restoration failed")
        time.sleep(0.35)
        run("xcrun", "simctl", "io", device, "screenshot", out / "released.png")
        report["attached_pixels"] = inspect_screenshot(out / "attached.png", attached, showing=True)
        report["released_pixels"] = inspect_screenshot(out / "released.png", attached, showing=False)
        if not report["attached_pixels"]["ok"] or not report["released_pixels"]["ok"]:
            raise RuntimeError("The real Simulator screenshots did not show the expected inline and restored frames")
        report["ok"] = True
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        report["error"] = safe_diagnostic(str(error))
        if isinstance(error, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
            report["process_stderr"] = safe_diagnostic(error.stderr)[-8000:]
    finally:
        device = device or report.get("device")
        if device and install_attempted:
            for command in ("terminate", "uninstall"):
                try:
                    run("xcrun", "simctl", command, device, bundle, timeout=15, check=False)
                except subprocess.SubprocessError:
                    pass
        if device and owned:
            for command in ("shutdown", "delete"):
                try:
                    run("xcrun", "simctl", command, device, timeout=15, check=False)
                except subprocess.SubprocessError:
                    pass
        (out / "result.json").write_text(json.dumps(report, indent=2) + "\n")
        print(f"{'PASS' if report['ok'] else 'FAIL'} inline MV Simulator fixture: {out / 'result.json'}")
        if not report["ok"]:
            print(report.get("error", "Simulator viewport probe was interrupted"))
            if report.get("process_stderr"):
                print(report["process_stderr"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
