"""Measure Unity player-loop and Android owner SurfaceView cadence separately."""

import json
import re
import shlex
import statistics
import subprocess
import time

from editor_transport_qa import APP, ensure, wait_for


UNITY_WINDOW = re.compile(
    r"\bMV_FPS unity startNs=(\d+) endNs=(\d+) startFrame=(\d+) endFrame=(\d+) "
    r"targetFps=(-?\d+) vsync=(\d+) qualityMode=(-?\d+) director=(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)\b"
)
NS_PER_SECOND = 1_000_000_000
INVALID_TIMESTAMP = 2**63 - 1


def unity_windows(log):
    windows = []
    for start, end, first, last, target, vsync, quality, director_start, director_end in UNITY_WINDOW.findall(log):
        start, end, first, last, target, vsync, quality = map(int, (start, end, first, last, target, vsync, quality))
        if end <= start or last <= first:
            continue
        windows.append({"startNs": start, "endNs": end, "firstFrame": first, "lastFrame": last,
                        "targetFrameRate": target, "vSyncCount": vsync, "qualityMode": None if quality < 0 else quality,
                        "directorTime": [float(director_start), float(director_end)],
                        "unityFramesPerSecond": round(NS_PER_SECOND * (last - first) / (end - start), 2)})
    return windows


def sf_latency(output):
    # SurfaceFlinger frame records are desired-present, actual-present, and frame-ready time in ns.
    lines = output.splitlines()
    first = lines[0].strip() if lines else ""
    refresh = int(first) if first.isdigit() and int(first) > 0 else None
    actual = set()
    for line in lines[1:]:
        fields = line.split()
        if len(fields) == 3 and all(field.isdigit() for field in fields):
            timestamp = int(fields[1])
            if 0 < timestamp < INVALID_TIMESTAMP:
                actual.add(timestamp)
    return refresh, actual


def owner_layers(output):
    return [name for line in output.splitlines() if (name := line.strip()).startswith("SurfaceView")
            and any(owner in name for owner in (f"{APP}/.MainActivity", f"{APP}/{APP}.MainActivity"))]


def presentation_windows(windows, timestamps):
    metrics = []
    for window in windows:
        start, end = window["startNs"], window["endNs"]
        presents = sorted(stamp for stamp in timestamps if start <= stamp < end)
        intervals = [(later - earlier) / 1_000_000 for earlier, later in zip(presents, presents[1:])]
        metrics.append({"startNs": start, "endNs": end, "presentedFrames": len(presents),
                        "presentedFramesPerWindowSecond": round(NS_PER_SECOND * len(presents) / (end - start), 2),
                        "firstPresentOffsetMs": round((presents[0] - start) / 1_000_000, 3) if presents else None,
                        "lastPresentOffsetMs": round((presents[-1] - start) / 1_000_000, 3) if presents else None,
                        "medianIntervalMs": round(statistics.median(intervals), 3) if intervals else None,
                        "longestIntervalMs": round(max(intervals), 3) if intervals else None})
    return metrics


def exercise_native_fps(editor, device, pid, report):
    worker = device.renderer_pid(pid)
    ensure(worker is not None and worker != pid, "The original Unity worker is unavailable for FPS measurement")
    playing = editor.original_status()
    ensure(playing.get("phase") == "ready" and playing.get("playing"), "FPS measurement needs playing original Unity")
    receipt = report.with_name(report.stem + "-native-fps.json")
    proof = {"schema": "elichika.android-native-mv-fps/1", "workerPid": worker, "platform": device.platform(),
             "viewport": device.worker_viewport(pid), "unity": [],
             "ownerSurface": {"status": "not-sampled"}}
    try:
        ensure(proof["viewport"], "FPS measurement needs a visible original preview")
        try:
            listing = device.run("shell", "dumpsys", "SurfaceFlinger", "--list", required=False, timeout=8)
            layers = owner_layers(listing)
            layer_error = None if listing.strip() else "SurfaceFlinger returned no layer list"
        except subprocess.TimeoutExpired:
            layers = []
            layer_error = "SurfaceFlinger layer listing timed out"
        latency = {name: {"refresh": None, "presents": set()} for name in layers}
        before = unity_windows(device.native_mv_log(worker))
        previous_end = before[-1]["endNs"] if before else 0

        def capture_present_times():
            for name, entry in latency.items():
                try:
                    output = device.run("shell", "dumpsys", "SurfaceFlinger", "--latency", shlex.quote(name),
                                        required=False, timeout=3)
                except subprocess.TimeoutExpired:
                    continue
                refresh, timestamps = sf_latency(output)
                entry["refresh"] = refresh or entry["refresh"]
                entry["presents"].update(timestamps)

        def collect():
            capture_present_times()
            log = device.native_mv_log(worker)
            failure = re.search(r"\bMV_FPS unavailable: ([^\r\n]+)", log)
            ensure(not failure, failure[0] if failure else "")
            new = [window for window in unity_windows(log) if window["endNs"] > previous_end]
            # The first new window may have started before polling the SurfaceFlinger ring.
            proof["unity"] = new[1:]
            return len(proof["unity"]) >= 2

        wait_for("two complete, steady Unity FPS windows", collect, 12, interval=0.4)
        # Read once more after the last native window ended so its latest present can arrive.
        capture_present_times()
        playing_after = editor.original_status()
        ensure(device.renderer_pid(pid) == worker and playing_after.get("session") == playing.get("session") and
               playing_after.get("playing") and playing_after["time"] > playing["time"],
               "The original playback or worker changed during FPS measurement")
        proof["viewportAfter"] = device.worker_viewport(pid)
        ensure(proof["viewportAfter"] == proof["viewport"], "The original viewport changed during FPS measurement")

        candidates = {}
        for name, entry in latency.items():
            metrics = presentation_windows(proof["unity"], entry["presents"])
            candidates[name] = {"reportedRefreshPeriodNs": entry["refresh"], "windows": metrics}
        visible = [name for name, candidate in candidates.items()
                   if all(row["presentedFrames"] > 1 for row in candidate["windows"])]
        blast = [name for name in visible if "BLAST" in name]
        selected = blast[0] if len(blast) == 1 else visible[0] if len(visible) == 1 else None
        if selected:
            proof["ownerSurface"] = {"status": "measured", "layer": selected, **candidates[selected]}
        else:
            reason = "insufficient actual present timestamps in the Unity windows"
            if visible:
                reason = "multiple advancing owner layers"
            elif not layers:
                reason = layer_error or "no matching owner layer"
            proof["ownerSurface"] = {"status": "unavailable", "reason": reason, "candidates": candidates}
        return proof
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as failure:
        proof["failure"] = str(failure)
        raise
    finally:
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
