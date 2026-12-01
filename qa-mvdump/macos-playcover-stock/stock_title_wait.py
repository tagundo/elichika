"""Bounded passive OCR follow-up for the already verified original window."""

import os
from pathlib import Path
import signal
import struct
import subprocess
import tempfile
import time

from stock_game_attach import LLDB_FIELDS, original_pins, own_running_process
from stock_title_probe import (BUNDLE, CAPTION_OCCURRENCES, CAPTION_RESULTS, GAME_RECT, _caption,
                               _caption_diagnostic, _host_window, _json, _number, _observed_vision,
                               _same, original_title_metadata)
from stock_uikit_exit import VERIFIED_LAUNCH, reuse_verified


FLAGS = ("baseline_pair_verified", "baseline_span_at_least_2s", "baseline_text_observed",
         "attempted", "later_pair_verified", "later_text_observed", "later_text_observed_in_both",
         "stable_native_title_prompt_observed")
SAMPLE_OFFSETS = (8, 16)
MIN_SAMPLE_SPACING = 6
OBSERVATION_SECONDS = 29
TOTAL_SECONDS = 30
CHOOSER_HELPER_SECONDS = 15
CHOOSER_CLEANUP_SECONDS = 1
CONTEXT_PAIRS = (("baseline", "baseline_pair_verified"), ("later", "later_pair_verified"))
CONTEXT_FLAGS = ("split_title_tokens", "language_options", "language_confirmation", "terms_context",
                 "download_settings_caption", "download_progress_caption", "download_error_caption")
CHOOSER_FLAGS = ("chooser_ocr_attempted", "chooser_languages_supported", "chooser_picker_layout_observed")
CHOOSER_PROVIDER_STATUSES = {"unsupported", "query_failed", "recognition_failed", "complete"}
CHOOSER_STATUSES = CHOOSER_PROVIDER_STATUSES | {"deadline", "helper_timeout", "helper_failed", "invalid_receipt"}
ENGLISH_GEOMETRY = {"missing_or_ambiguous", "changed", "stable"}
TOKEN_COUNTS = {"absent", "unique", "multiple"}
TOKEN_LAYOUT_RESULTS = {"unverified_tokens", "layout_mismatch", "layout_match"}


class ObservationDeadline(ValueError):
    pass


class ObservationHelperFailed(ValueError):
    pass
BOX_RESULTS = ("unavailable", "stable", "changed")
DETACH_WINDOW_FIELDS = LLDB_FIELDS | {"archive_uuid_match", "archive_windows_match", "same_uid",
                                     "window_settled_before", "debugger_reaped"}


def public_title_wait(row, startup_pass):
    if startup_pass is not True or not isinstance(row, dict):
        row = {}
    flags = {key: row.get(key) is True for key in FLAGS}
    recovered = row.get("post_detach_window_reverified")
    if type(recovered) is bool:
        flags["post_detach_window_reverified"] = recovered and flags["later_pair_verified"]
    return flags


def _public_chooser_token_detail(frame):
    state = frame.get("chooser_token_detail")
    if not isinstance(state, dict) or set(state) != {"traditional_chinese", "korean", "result"}:
        return {}
    if not all(type(state[key]) is str and state[key] in TOKEN_COUNTS for key in ("traditional_chinese", "korean")):
        return {}
    layout = state["result"]
    both_unique = state["traditional_chinese"] == state["korean"] == "unique"
    if (frame.get("chooser_ocr_status") != "complete" or type(layout) is not str or
            layout not in TOKEN_LAYOUT_RESULTS or both_unique == (layout == "unverified_tokens")):
        return {}
    return {"chooser_token_detail": state}


def public_title_context(row, startup_pass):
    """Expose only fixed categories from authenticated frame pairs."""
    contexts = {}
    if startup_pass is not True or not isinstance(row, dict):
        return contexts
    for label, gate in CONTEXT_PAIRS:
        state = row.get(f"{label}_context")
        if row.get(gate) is not True or not isinstance(state, dict):
            continue
        frames, boxes = state.get("frames"), state.get("title_box_consistency")
        if (not isinstance(frames, list) or len(frames) != 2 or boxes not in BOX_RESULTS or
                any(not isinstance(frame, dict) or frame.get("caption_result") not in CAPTION_RESULTS or
                    frame.get("exact_caption_occurrences") not in CAPTION_OCCURRENCES for frame in frames)):
            continue
        contexts[label] = {
            "title_box_consistency": boxes,
            "frames": [{"caption_result": frame["caption_result"],
                        "exact_caption_occurrences": frame["exact_caption_occurrences"],
                        **{key: frame.get(key) is True for key in CONTEXT_FLAGS},
                        **{key: frame[key] is True for key in CHOOSER_FLAGS if key in frame},
                        **({"chooser_ocr_status": frame["chooser_ocr_status"]}
                           if isinstance(frame.get("chooser_ocr_status"), str) and
                           frame["chooser_ocr_status"] in CHOOSER_STATUSES else {}),
                        **_public_chooser_token_detail(frame)} for frame in frames],
        }
        geometry = state.get("english_option_geometry")
        if label == "later" and isinstance(geometry, str) and geometry in ENGLISH_GEOMETRY:
            contexts[label]["english_option_geometry"] = geometry
    return contexts


def public_title_before_attach(row, startup_pass):
    if startup_pass is not True or not isinstance(row, dict) or row.get("archive_source_verified") is not True:
        return {}
    return {"archive_source_verified": True, "observation": {key: row.get(key) is True for key in FLAGS},
            "context": public_title_context(row, True)}


def _confident_rows(sample):
    rows = sample.get("text")
    if not isinstance(rows, list) or len(rows) > 512:
        return []
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("text"), str):
            continue
        confidence = row.get("confidence")
        box = tuple(row.get(key) for key in GAME_RECT)
        if not all(_number(value) for value in (confidence, *box)):
            continue
        x, y, width, height = box
        if 0.75 <= confidence <= 1 and 0 <= x < x + width <= 1 and 0 <= y < y + height <= 1:
            result.append((" ".join(row["text"].split()).casefold(), box))
    return result


def _split_title_tokens(rows):
    """Only an advisory fingerprint for three adjacent lower-caption OCR rows."""
    groups = [[box for text, box in rows if text == word and box[1] + box[3] <= 0.25]
              for word in ("tap", "to", "start")]
    if any(len(group) != 1 for group in groups):
        return False
    boxes = [group[0] for group in groups]
    height = max(box[3] for box in boxes)
    centers = [box[1] + box[3] / 2 for box in boxes]
    right = boxes[-1][0] + boxes[-1][2]
    return (max(centers) - min(centers) <= height / 2 and 0.25 <= (boxes[0][0] + right) / 2 <= 0.75 and
            all(0 <= after[0] - (before[0] + before[2]) <= height for before, after in zip(boxes, boxes[1:])))


def _startup_context(rows):
    captions = {text for text, _ in rows}
    # Pinned original GL native OCR frames 002–005 and 008–009 supplied these context tokens.
    # The exact full download captions below are GL dictionary keys title_l_p701,
    # download_ls_102_4 and common_l_p602. These are text cues, not navigation or network evidence.
    words = {word.strip(".,:;!()[]\"'") for text in captions for word in text.split()}
    return {
        "split_title_tokens": _split_title_tokens(rows),
        "language_options": {"english", "繁體中文", "한국어"} <= captions,
        "language_confirmation": {"select", "language", "english?"} <= words and {"ok", "cancel"} <= captions,
        "terms_context": {"contract", "terms", "agreement", "privacy"} <= words and {"agree", "no"} <= captions,
        "download_settings_caption": "data download settings" in captions,
        "download_progress_caption": "downloading data..." in captions,
        "download_error_caption": "download error has occurred. will you retry?" in captions,
    }


def _record_context(flags, label, samples):
    try:
        measurements = [_caption_diagnostic(sample) for sample in samples]
        first, second = (value[2] for value in measurements)
        boxes = "unavailable" if first is None or second is None else "stable" if _same(first, second, 0.02) else "changed"
        frames = [{"caption_result": reason, "exact_caption_occurrences": occurrence,
                   **_startup_context(_confident_rows(sample))}
                  for sample, (reason, occurrence, _) in zip(samples, measurements)]
        flags[f"{label}_context"] = {"frames": frames, "title_box_consistency": boxes}
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
        pass


def _english_option(sample):
    boxes = [box for text, box in _confident_rows(sample) if text == "english"]
    return boxes[0] if len(boxes) == 1 else None


def _valid_chooser_boxes(boxes):
    return (isinstance(boxes, list) and len(boxes) == 2 and
            all(isinstance(box, list) and len(box) == 4 and
                all(_number(value) for value in box) and
                0 <= box[0] < box[0]+box[2] <= 1 and 0 <= box[1] < box[1]+box[3] <= 1
                for box in boxes))


def _chooser_picker_layout(english, boxes):
    # Stock Android GL frames 002/003: English left of Traditional Chinese on
    # one row. Korean shares the English column below. Compare relative centers
    # in the authenticated image, independent of portrait versus landscape.
    if not _valid_chooser_boxes(boxes):
        return False
    chinese, korean = boxes
    x, y, w, h = english
    x += w/2
    y += h/2
    cx, cy, cw, ch = chinese
    kx, ky, kw, kh = korean
    return (cx+cw/2-x > max(w,cw) and abs(cy+ch/2-y) <= max(h,ch)/2 and
            abs(kx+kw/2-x) <= max(w,kw)/2 and y-(ky+kh/2) >= 2*max(h,kh))


def _supplement_chooser(flags, samples, temporary, vision, *, chooser_token_detail=False):
    context = flags.get("later_context")
    if not context:
        return
    english = [_english_option(sample) for sample in samples]
    geometry = ("stable" if _same(*english, 0.02) else "changed") if all(english) else "missing_or_ambiguous"
    context["english_option_geometry"] = geometry
    for index, (sample, frame, option) in enumerate(zip(samples, context["frames"], english, strict=True)):
        if option is None:
            continue
        if frame["language_options"]:
            rows = _confident_rows(sample)
            boxes = [[list(box) for text, box in rows if text == caption] for caption in ("繁體中文", "한국어")]
            frame["chooser_picker_layout_observed"] = (all(len(match) == 1 for match in boxes) and
                                                       _chooser_picker_layout(option, [match[0] for match in boxes]))
            continue
        receipt = temporary / f"chooser-{index}.json"
        try:
            with receipt.open("xb") as stream:
                frame["chooser_ocr_attempted"] = True
                image = temporary / f"capture-{index}" / sample["screenshot"]
                # The live observation is complete. Re-read only its authenticated image.
                deadline = time.monotonic() + CHOOSER_HELPER_SECONDS
                args = [vision, "stock-chooser-ocr", image, sample["screenshotSHA256"]]
                if chooser_token_detail:
                    args.append("--token-detail")
                _run(args, deadline, deadline + CHOOSER_CLEANUP_SECONDS, CHOOSER_HELPER_SECONDS, stdout=stream)
        except ObservationDeadline:
            frame["chooser_ocr_status"] = "deadline"
            continue
        except subprocess.TimeoutExpired:
            frame["chooser_ocr_status"] = "helper_timeout"
            continue
        except (KeyError, OSError, ValueError, subprocess.SubprocessError):
            frame["chooser_ocr_status"] = "helper_failed"
            continue
        try:
            result = _json(receipt) if receipt.stat().st_size <= 512 else None
            if not isinstance(result, dict):
                raise ValueError("Invalid private chooser receipt")
            status = result.get("status")
            fields = {"status", "option_boxes"}
            details = chooser_token_detail and status == "complete"
            if details:
                fields.add("token_matches")
            if set(result) != fields:
                raise ValueError("Invalid private chooser receipt")
            boxes = result["option_boxes"]
            if (not isinstance(status, str) or status not in CHOOSER_PROVIDER_STATUSES or
                    not isinstance(boxes, list) or (boxes and (status != "complete" or not _valid_chooser_boxes(boxes)))):
                raise ValueError("Invalid private chooser receipt")
            if details:
                matches = result["token_matches"]
                if (not isinstance(matches, list) or len(matches) != 2 or
                        not all(type(value) is str and value in TOKEN_COUNTS for value in matches) or
                        (matches == ["unique", "unique"]) != bool(boxes)):
                    raise ValueError("Invalid private chooser token detail")
        except (OSError, ValueError):
            frame["chooser_ocr_status"] = "invalid_receipt"
            continue
        frame["chooser_ocr_status"] = status
        if status != "query_failed":
            frame["chooser_languages_supported"] = status in {"recognition_failed", "complete"}
        layout = status == "complete" and _chooser_picker_layout(option, boxes)
        if layout:
            frame["chooser_picker_layout_observed"] = True
            frame["language_options"] = True
        if details:
            layout_status = ("layout_match" if layout else "layout_mismatch") if boxes else "unverified_tokens"
            frame["chooser_token_detail"] = {
                "traditional_chinese": matches[0], "korean": matches[1], "result": layout_status}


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
        raise ObservationDeadline("Passive observation expired")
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
    if status != 0:
        raise ObservationHelperFailed("Passive helper did not complete")
    if time.monotonic() >= deadline:
        raise ObservationDeadline("Passive observation expired")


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


def _original_source_before_attach(folder, observed, original_sha):
    pid = observed.get("actual_pid")
    if (type(pid) is not int or pid <= 0 or "game_attach" in observed or
            observed.get("role") != "original-control" or observed.get("bundle_id") != BUNDLE or
            observed.get("sha256") != original_sha or
            not all(observed.get(key) is True for key in (*VERIFIED_LAUNCH, "pinned_standard_playtools_verified",
                                                         "ordinary_window_fit_verified", "process_alive_after_observation"))):
        return False
    try:
        if (observed.get("final_screen", {}).get("status") != "CAPTURED" or
                not (observed.get("actual_playcover_import") is True or reuse_verified(observed, folder))):
            return False
        source = folder / "post-gui-install-verification" / "candidate-macho" / "global"
        return own_running_process(pid) and original_pins(source) == (True, True)
    except (AttributeError, ImportError, KeyError, OSError, TypeError, ValueError,
            struct.error, subprocess.SubprocessError):
        return False


def observe_title_wait(folder, observed, original_sha, app, build, *, before_attach=False, chooser_token_detail=False):
    flags = dict.fromkeys(FLAGS, False)
    recheck = False
    if before_attach:
        if not _original_source_before_attach(folder, observed, original_sha):
            return flags
        flags["archive_source_verified"] = True
    else:
        attach = observed.get("game_attach")
        if not isinstance(attach, dict):
            return flags
        verified = attach.get("status") == "verified_readonly" and all(
            attach.get(key) is True for key in ("ready", "detach_verified", "same_window_alive_after"))
        recheck = (attach.get("status") == "window_after_detach_unverified" and
                   attach.get("ready") is False and attach.get("same_window_alive_after") is False and
                   all(attach.get(key) is True for key in DETACH_WINDOW_FIELDS))
        if not (verified or recheck):
            return flags
        if recheck:
            flags["post_detach_window_reverified"] = False
    began = time.monotonic()
    deadline = began + OBSERVATION_SECONDS
    finish = began + TOTAL_SECONDS
    try:
        baseline_samples = []
        baseline = original_title_metadata(folder, observed, True, original_sha, authenticated_samples=baseline_samples)
        if not baseline["same_original_window_verified"]:
            return flags
        pid = observed["actual_pid"]
        initial = _json(folder / "vision-initial" / "initial.json")
        final, window, bounds = _observed_vision(folder / "vision-final", pid)
        app_path, _ = _host_window(folder / "game-final-host.json", pid, window)
        flags.update(baseline_pair_verified=True,
                     baseline_span_at_least_2s=final["capturedUptime"] - initial["capturedUptime"] >= 2,
                     baseline_text_observed=_readable_text(initial) or _readable_text(final))
        _record_context(flags, "baseline", baseline_samples)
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
                if (before_attach or recheck) and not own_running_process(pid):
                    return flags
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
            if recheck:
                flags["post_detach_window_reverified"] = True
            _record_context(flags, "later", samples)
            if not flags["stable_native_title_prompt_observed"]:
                _supplement_chooser(flags, samples, temporary, vision, chooser_token_detail=chooser_token_detail)
    except (AttributeError, KeyError, OSError, OverflowError, TypeError, ValueError, subprocess.SubprocessError):
        pass
    return flags
