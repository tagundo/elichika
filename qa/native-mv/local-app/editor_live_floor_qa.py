"""Verify temporary edits through the shipped Android MV Studio Floor controls."""

import json
import math
import os
import re
import time
from collections.abc import Callable
from contextlib import nullcontext

from editor_transport_qa import ensure, wait_for, wait_for_web_handoff


FLOOR_LABEL = "StageEffect/Expert/Control/Floor"
SOURCE_LABEL = "fx_flo_so2035_01"
SOURCE_START = 18.316666666666666
SOURCE_LENGTH = 3.5166666666666657
TARGET_START = 21.560
CLONE_START = 8.5
FLOOR_FRAME_TIME = 18.957
ORIGINAL_COUNT = 4
EDIT_TIMEOUT = 20
OBSERVATION = re.compile(
    r"Original Floor preview edits=(?P<edits>\d+) clipCount=(?P<count>\d+)"
    r"(?: kind=(?P<kind>[234]) source=(?P<source_start>\d+(?:\.\d+)?)/(?P<source_length>\d+(?:\.\d+)?))?"
    r"(?: result=(?P<start>\d+(?:\.\d+)?)/(?P<length>\d+(?:\.\d+)?))?"
)


def close_enough(value, expected):
    return value is not None and math.isclose(float(value), expected, abs_tol=0.02)


def floor_state(editor):
    return editor.evaluate(f"""(() => {{
        const project = window.MVStudio?.getState()?.project;
        if (!project?.nativeTimeline) return null;
        const tracks = project.tracks.filter(t => t.label === {json.dumps(FLOOR_LABEL)});
        if (tracks.length !== 1) return null;
        const track = tracks[0];
        return {{id: track.id, events: track.events.map(e => ({{
            id: e.id, label: e.label, start: e.start, duration: e.duration, source: e.sourceEvent
        }}))}};
    }})()""")


def clip_selector(track, clip):
    return f".mv-clip[data-track={json.dumps(track)}][data-event={json.dumps(clip)}]"


def set_field(editor, selector, value, event_type="change"):
    changed = editor.evaluate(f"""(() => {{
        const node = document.querySelector({json.dumps(selector)});
        if (!node || node.disabled) return false;
        node.value = {json.dumps(value)};
        node.dispatchEvent(new Event({json.dumps(event_type)}, {{bubbles: true}}));
        return true;
    }})()""")
    ensure(changed, f"The real Floor editor control {selector} is unavailable")


def observations(device, pid):
    renderer = device.renderer_pid(pid)
    if renderer is None:
        return []
    text = device.run("logcat", "-d", "-b", "main", "--pid=" + str(renderer), "-v", "brief", "-s",
                      "ElichikaNativeMV:I")
    return [record.groupdict() for record in OBSERVATION.finditer(text)]


def choose_floor_clip(editor, track_id, event_id):
    selector = clip_selector(track_id, event_id)
    wait_for("the stock Floor clip in the real lane", lambda: editor.visible(selector), 15)

    def is_selected():
        current = editor.evaluate("window.MVStudio?.getState()?.selection", read_only=True)
        return current == {"track": track_id, "event": event_id}

    def select():
        if not is_selected():
            editor.click(selector, touch=True)
        return is_selected()

    # Mobile WebView can redraw a lane between centering it and generating the
    # tap. A second real tap on an unselected clip leaves the editor in control.
    wait_for("a touch selection of the original Floor clip", select, 10, interval=0.5)


def check_original(device, pid, label, action: Callable, count, *, kind=0, changed=None):
    prior = len(observations(device, pid))
    action()

    def read():
        after = observations(device, pid)
        for event in after[prior:]:
            if int(event["count"]) != count or int(event["kind"] or 0) != kind:
                continue
            if kind == 0 and int(event["edits"]) != 0:
                continue
            if kind and (int(event["edits"]) != 1 or not close_enough(event["source_start"], SOURCE_START) or
                         not close_enough(event["source_length"], SOURCE_LENGTH)):
                continue
            if changed and (not close_enough(event["start"], changed[0]) or
                            not close_enough(event["length"], changed[1])):
                continue
            return event
        return None

    return wait_for(f"the original Unity Floor track to {label}", read, EDIT_TIMEOUT)


def select_stock_floor(editor):
    baseline = floor_state(editor)
    ensure(baseline and len(baseline["events"]) == ORIGINAL_COUNT, "The stock Floor clip count differs")
    candidates = [clip for clip in baseline["events"]
                  if clip["label"] == SOURCE_LABEL and close_enough(clip["start"], SOURCE_START)
                  and close_enough(clip["duration"], SOURCE_LENGTH)]
    ensure(len(candidates) == 1, "The stock active Floor clip is ambiguous")
    source = candidates[0]
    editor.click("#mv-tab-effects")
    set_field(editor, "#mv-track-search", FLOOR_LABEL, "input")
    choose_floor_clip(editor, baseline["id"], source["id"])

    timing = '#mv-event-fields [data-mv-field="start"]'
    wait_for("editable Floor start field", lambda: editor.visible(timing), 15)
    return baseline, source, timing


def exercise_running_floor_retime(editor, device, pid):
    status = editor.original_status()
    ensure(status["phase"] == "ready" and status["playing"] and 2 in status.get("previewEdits", ()),
           "Original Unity is unavailable for the independent running Floor retime check")
    _baseline, _source, timing = select_stock_floor(editor)
    edited = check_original(device, pid, "retime while the original MV is running",
                            lambda: set_field(editor, timing, TARGET_START), ORIGINAL_COUNT,
                            kind=2, changed=(TARGET_START, SOURCE_LENGTH))
    restored = check_original(device, pid, "restore while the original MV is running",
                              lambda: editor.click("#mv-undo"), ORIGINAL_COUNT)
    after = editor.original_status()
    ensure(after["playing"] and after["session"] == status["session"] and after["time"] > status["time"]
           and device.pid() == pid, "The original MV did not stay running through Floor edit and Undo")
    return {"retimed": int(edited["count"]), "restored": int(restored["count"]), "sameAppProcess": True,
            "newStartSeconds": float(edited["start"]), "timeBefore": status["time"], "timeAfter": after["time"]}


def capture_floor_frame(editor, device, pid, session, evidence_path, phase):
    editor.evaluate("document.querySelector('#mv-scene').scrollIntoView({block: 'center', inline: 'nearest'})")
    editor.seek(FLOOR_FRAME_TIME)
    frame = wait_for(f"the original MV at {FLOOR_FRAME_TIME}s for the {phase} Floor frame", editor.original_status, 15,
                     lambda result: result["session"] == session and not result["playing"] and
                     math.isclose(result["time"], FLOOR_FRAME_TIME, abs_tol=0.02))
    wait_for("the visible playhead to catch up to the original MV",
             lambda: editor.evaluate("Number(document.querySelector('#mv-seek').value)", read_only=True),
             5, lambda time: math.isclose(time, FLOOR_FRAME_TIME, abs_tol=0.02))
    editor.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))", read_only=True)
    device.capture_preview(evidence_path.with_name(evidence_path.stem + f"-floor-{phase}.png"), pid)
    return frame["time"]


def wait_for_web_preview(editor, device, pid):
    def preview_visible():
        device.require_pid(pid)
        return editor.evaluate("""(() => {
            const toggle = document.querySelector('#mv-native-toggle');
            const canvas = document.querySelector('#mv-scene canvas');
            return toggle?.getAttribute('aria-pressed') === 'false' &&
                !!canvas?.getClientRects().length && canvas.width > 0 && canvas.height > 0;
        })()""", read_only=True)

    wait_for("the same editor to display its Web preview after closing Unity", preview_visible, 25)
    # The compositor and WebGL mount asynchronously after the close reply.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        ensure(preview_visible(), "The restored Web preview became unavailable after closing Unity")
        time.sleep(0.5)


def exercise_reopen(editor, device, pid, previous_session, source_id):
    wait_for_web_preview(editor, device, pid)
    editor.click("#mv-native-toggle")
    wait_for("the retained project to offer the original renderer again", lambda: editor.visible("#mv-native-open"), 15)
    previous_observations = len(observations(device, pid))
    editor.click("#mv-native-open")

    def ready():
        device.require_pid(pid)
        status = editor.original_status()
        if status["phase"] == "ready" and status["session"] and status["session"] != previous_session:
            return status
        return None

    reopened = wait_for("the original Unity preview to reopen in the same app", ready, 35)
    wait_for("the retained Floor deletion to reapply on reopen",
             lambda: any(row["kind"] == "4" and int(row["count"]) == ORIGINAL_COUNT - 1
                         for row in observations(device, pid)[previous_observations:]), EDIT_TIMEOUT)
    if not reopened["playing"]:
        editor.play_control(False)

    def advancing():
        status = ready()
        return (status and status["session"] == reopened["session"] and status["playing"]
                and status["time"] > reopened["time"] + 0.25)

    wait_for("original Unity playback to advance after reopening", advancing, 15)
    check_original(device, pid, "restore and close the reopened preview while playing",
                   lambda: editor.click("#mv-native-toggle"), ORIGINAL_COUNT)
    wait_for("the reopened original engine to close", editor.original_status, 15,
             lambda status: status["phase"] == "closed")
    wait_for_web_preview(editor, device, pid)
    ensure(all(clip["id"] != source_id for clip in floor_state(editor)["events"]),
           "Reopening and closing Unity erased the retained editor edit")
    return {"closeCount": 2, "reopenedInSameProcess": True, "originalPlaybackResumed": True,
            "webPreviewRetained": True}


def exercise_live_floor(editor, device, pid, evidence_path, capture_trace=nullcontext):
    status = editor.original_status()
    ensure(status["phase"] == "ready" and status["session"], "Original MV is not ready for live edit QA")
    ensure("previewEdits" in status["actions"] and {2, 3, 4} <= set(status.get("previewEdits") or ()),
           "The original engine did not expose live Floor retime, clone, and delete")
    session = status["session"]
    if status["playing"]:
        editor.play_control(True)
        wait_for("original MV to pause before Floor editing", editor.original_status, 15,
                 lambda result: result["phase"] == "ready" and not result["playing"])

    baseline, source, timing = select_stock_floor(editor)
    visual_enabled = os.environ.get("ELICHIKA_QA_FLOOR_RENDER") == "1"
    compositor_only = os.environ.get("ELICHIKA_QA_FLOOR_COMPOSITOR_ONLY") == "1"
    ensure(not compositor_only or visual_enabled, "The standalone Floor verdict requires compositor evidence")
    if compositor_only:
        ensure(status.get("qualityMode") == 10 and status.get("stageControl") is True,
               "The original worker did not apply the selected high-quality Floor preset")
    visual_captures = {}
    visual_errors = []
    visual_result = None
    running_stock = None
    if visual_enabled:
        from editor_floor_render_qa import running_stock_witness
        try:
            running_stock = running_stock_witness(editor, device, pid, session)
        except RuntimeError as failure:
            running_stock = {"error": str(failure)}

    def capture_phase(phase):
        if not visual_enabled:
            return capture_floor_frame(editor, device, pid, session, evidence_path, phase)
        from editor_floor_render_qa import WINDOWS, capture_window
        rows = visual_captures[phase] = {}
        for window in WINDOWS:
            device.require_pid(pid)
            try:
                rows[window] = capture_window(editor, device, pid, session, evidence_path, phase, window)
            except RuntimeError as failure:
                visual_errors.append(f"{phase}/{window} {failure}")
        receipt = evidence_path.with_name(evidence_path.stem + "-floor-render-captures.json")
        receipt.write_text(json.dumps({"runningStock": running_stock, "captures": visual_captures,
                                       "errors": visual_errors}, indent=2) + "\n",
                           encoding="utf-8")
        return rows.get("old", {}).get("timeBefore")

    stock_frame = capture_phase("stock")
    retimed = check_original(device, pid, "retime the original clip",
                             lambda: set_field(editor, timing, TARGET_START), ORIGINAL_COUNT,
                             kind=2, changed=(TARGET_START, SOURCE_LENGTH))
    original_retime = floor_state(editor)
    ensure(any(clip["id"] == source["id"] and close_enough(clip["start"], TARGET_START)
               for clip in original_retime["events"]), "The Floor timing field did not change the project")
    retimed_frame = capture_phase("retimed")
    retime_undo = check_original(device, pid, "restore after Undo", lambda: editor.click("#mv-undo"),
                                 ORIGINAL_COUNT)
    restored_frame = capture_phase("restored")
    if visual_enabled and not visual_errors:
        from editor_floor_render_qa import verify_render
        try:
            visual_result = verify_render(visual_captures, evidence_path.parent)
        except RuntimeError as failure:
            visual_errors.append(str(failure))
    if visual_enabled:
        verdict = evidence_path.with_name(evidence_path.stem + "-floor-render.json")
        verdict.write_text(json.dumps({"verified": visual_result is not None, "runningStock": running_stock,
                                       "errors": visual_errors,
                                       "result": visual_result}, indent=2) + "\n", encoding="utf-8")

    if compositor_only:
        ensure(visual_result is not None, "The original Floor compositor check failed: " + ", ".join(visual_errors))
        ensure(running_stock and running_stock.get("visibleEffect"), "The original Floor was not visible while playing")
        ensure(editor.original_status()["session"] == session and device.pid() == pid,
               "Floor renders did not retain the same editor and Unity session")
        return {"originalFloorClips": ORIGINAL_COUNT, "retimed": int(retimed["count"]),
                "retimeUndo": int(retime_undo["count"]), "runningStockFloor": running_stock,
                "newStartSeconds": TARGET_START, "visualRetime": visual_result, "sameAppProcess": True}

    editor.seek(CLONE_START)
    wait_for("the original playhead at the empty Floor interval", editor.original_status, 15,
             lambda result: result["session"] == session and not result["playing"] and
             math.isclose(result["time"], CLONE_START, abs_tol=0.2))
    clone = check_original(device, pid, "clone the existing bound Floor effect",
                           lambda: editor.click("#mv-event-header .mv-add-event"), ORIGINAL_COUNT + 1,
                           kind=3, changed=(CLONE_START, SOURCE_LENGTH))
    ensure(any(clip.get("source") == source["id"] and close_enough(clip["start"], CLONE_START)
               for clip in floor_state(editor)["events"]), "The Floor add-event control did not create a clip")
    clone_undo = check_original(device, pid, "restore after Undo", lambda: editor.click("#mv-undo"),
                                ORIGINAL_COUNT)

    choose_floor_clip(editor, baseline["id"], source["id"])
    removed = check_original(device, pid, "delete the stock Floor effect",
                             lambda: editor.click("#mv-delete-clip"), ORIGINAL_COUNT - 1, kind=4)
    ensure(all(clip["id"] != source["id"] for clip in floor_state(editor)["events"]),
           "The Floor delete control did not remove the project clip")
    ensure(editor.original_status()["session"] == session and device.pid() == pid,
           "Floor edits changed the Unity session or left the Elichika process")

    with capture_trace():
        ensure(editor.original_status()["session"] == session, "The native session was lost while arming observation")
        restored = check_original(device, pid, "restore the original graph on preview close",
                                   lambda: editor.click("#mv-native-toggle"), ORIGINAL_COUNT)
        wait_for_web_handoff(editor, device, pid)
        wait_for_web_preview(editor, device, pid)
    ensure(all(clip["id"] != source["id"] for clip in floor_state(editor)["events"]),
           "Closing the temporary preview unexpectedly erased the project edit")
    ensure(device.pid() == pid and all(device.original_engine(pid).values()),
           "Live Floor editing did not retain the observed Elichika Unity session")

    transition = exercise_reopen(editor, device, pid, session, source["id"])
    ensure(not visual_errors, "The original Floor compositor check failed: " + ", ".join(visual_errors))

    return {"originalFloorClips": ORIGINAL_COUNT,
            "retimed": int(retimed["count"]),
            "retimeUndo": int(retime_undo["count"]),
            "cloned": int(clone["count"]),
            "cloneUndo": int(clone_undo["count"]),
            "deleted": int(removed["count"]),
            "restored": int(restored["count"]),
            "newStartSeconds": TARGET_START,
            "frameTimes": {"stock": stock_frame, "retimed": retimed_frame, "restored": restored_frame},
            "rendererTransitions": transition,
            **({"visualRetime": visual_result} if visual_result else {}),
            "sameAppProcess": True,
            "projectEditRetained": True}
