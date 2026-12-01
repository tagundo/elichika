"""Bounded passive OCR follow-up for the already verified original window."""

import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

from stock_title_probe import (BUNDLE, _caption, _host_window, _json, _number,
                               _observed_vision, _same, original_title_metadata)


FLAGS = ("baseline_pair_verified", "baseline_span_at_least_2s", "baseline_text_observed",
         "attempted", "later_pair_verified", "later_text_observed", "later_text_observed_in_both",
         "stable_native_title_prompt_observed")
SAMPLE_OFFSETS = (8, 16)
MIN_SAMPLE_SPACING = 6
OBSERVATION_SECONDS = 29
TOTAL_SECONDS = 30


def public_title_wait(row, startup_pass):
    if startup_pass is not True or not isinstance(row, dict):
        row = {}
    return {key: row.get(key) is True for key in FLAGS}


def _readable_text(observation):
    rows = observation.get("text")
    if not isinstance(rows, list) or len(rows) > 512:
        return False
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str) or not row["text"].strip():
            continue
        confidence, x, y, width, height = (row.get(key) for key in ("confidence", "x", "y", "width", "height"))
        if (all(_number(value) for value in (confidence, x, y, width, height)) and
                0.75 <= confidence <= 1 and 0 <= x < x + width <= 1 and 0 <= y < y + height <= 1):
            return True
    return False


def _run(argv, deadline, finish, cap, stdout=subprocess.DEVNULL):
    if time.monotonic() >= deadline:
        raise ValueError("Passive observation expired")
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.DEVNULL,
                               start_new_session=True)
    try:
        status = process.wait(timeout=min(cap, max(0, deadline - time.monotonic())))
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=max(0, finish - time.monotonic()))
        raise
    if status != 0 or time.monotonic() >= deadline:
        raise ValueError("Passive observation did not complete")


def _live_window(path, host, pid, window, bounds, app_path, executable, deadline, finish):
    with path.open("xb") as stream:
        _run([host, BUNDLE], deadline, finish, 4, stdout=stream)
    current_app, current_bounds = _host_window(path, pid, window)
    state = _json(path)
    if current_app != app_path or not _same(bounds, current_bounds, 0.5):
        raise ValueError("Original window moved or changed")
    for key in ("frontmost_before_NSScreen", "frontmost_after_NSScreen"):
        front = state[key]
        if (front.get("pid") != pid or front.get("bundle_identifier") != BUNDLE or
                front.get("active") is not True or Path(front["executable_url"]).resolve(strict=True) != executable):
            raise ValueError("Original window lost its authenticated owner")


def observe_title_wait(folder, observed, original_sha, app, build):
    flags = dict.fromkeys(FLAGS, False)
    attach = observed.get("game_attach")
    if (not isinstance(attach, dict) or attach.get("status") != "verified_readonly" or not all(
            attach.get(key) is True for key in ("ready", "detach_verified", "same_window_alive_after"))):
        return flags
    began = time.monotonic()
    deadline = began + OBSERVATION_SECONDS
    finish = began + TOTAL_SECONDS
    try:
        baseline = original_title_metadata(folder, observed, True, original_sha)
        if not baseline["same_original_window_verified"]:
            return flags
        pid = observed["actual_pid"]
        initial = _json(folder / "vision-initial" / "initial.json")
        final, window, bounds = _observed_vision(folder / "vision-final", pid)
        app_path, _ = _host_window(folder / "game-final-host.json", pid, window)
        flags.update(baseline_pair_verified=True,
                     baseline_span_at_least_2s=final["capturedUptime"] - initial["capturedUptime"] >= 2,
                     baseline_text_observed=_readable_text(initial) or _readable_text(final))
        if baseline["native_title_prompt_observed"]:
            return flags

        executable = (app / "global").resolve(strict=True)
        host = build / "HostEvidence"
        vision = build / "VisionQA"
        flags["attempted"] = True
        samples = []
        with tempfile.TemporaryDirectory(prefix="stock-title-wait-", dir=folder) as tmp:
            temporary = Path(tmp)
            for index, offset in enumerate(SAMPLE_OFFSETS):
                wait = began + offset - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                target = temporary / f"capture-{index}"
                _live_window(temporary / f"before-{index}.json", host, pid, window, bounds,
                             app_path, executable, deadline, finish)
                _run([vision, "snapshot", "--pid", str(pid), "--window-id", str(window),
                      "--proof-dir", target], deadline, finish, 12)
                _live_window(temporary / f"after-{index}.json", host, pid, window, bounds,
                             app_path, executable, deadline, finish)
                shot, shot_window, shot_bounds = _observed_vision(target, pid)
                age = shot["capturedUptime"] - (samples[-1] if samples else final)["capturedUptime"]
                if (shot_window != window or not _same(bounds, shot_bounds, 0.5) or
                        age <= 0 or (samples and age < MIN_SAMPLE_SPACING) or time.monotonic() >= deadline):
                    return flags
                samples.append(shot)
        text = [_readable_text(sample) for sample in samples]
        first, second = map(_caption, samples)
        flags.update(later_pair_verified=True, later_text_observed=any(text), later_text_observed_in_both=all(text),
                     stable_native_title_prompt_observed=(first is not None and second is not None and
                                                          _same(first, second, 0.02)))
    except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError, subprocess.SubprocessError):
        pass
    return flags
