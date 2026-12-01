"""Validate and separate an optional original Display_01 sampling schedule."""
from hashlib import sha256
from json import loads
from math import floor, isfinite
from re import fullmatch
from struct import unpack

PLAN_FILE = "display01-role-presence-plan.json"
CAPTURE_FILE = "camera1-role-presence-1202203.json"
PLAN_SHA = "5687d2b7e43dbb0bc199a91bb7b60d45d4966d6ccffa289fc1907306da94597c"
CAPTURE_SCHEMA = "android-display01-camera1-role-presence/1"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_plan(path, source, cues):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == PLAN_SHA, "Original adjacent Camera1 schedule differs")
    document = loads(data)
    require(document["schema"] == "elichika-display01-role-presence-plan/1" and document["optInOnly"] is True
            and document["source"] == source, "Wrong source for the adjacent Camera1 schedule")
    schedules = {s["clipOrdinal"]: s for s in document["schedules"]}
    require(set(schedules) == {1, 3, 4} and len(document["schedules"]) == 3, "Unexpected cue schedule")
    for cue in cues:
        ordinal = cue["clipOrdinal"]
        row = schedules[ordinal]
        require(row["eventId"] == cue["eventId"] and row["anchorKey"] == cue["anchorKey"],
                "Adjacent Camera1 schedule has a different source clip")
        middle = cue["primaryCapture"]
        earlier, exact, later = row["windows"]
        cue_end = cue["startSeconds"] + cue["durationSeconds"]
        expected_window = (max(cue["startSeconds"], middle["timeSeconds"] - .095),
                           min(cue_end, middle["timeSeconds"] + .095))
        require(exact["id"] == f"display01-{ordinal}" and exact["purpose"] == "existing-exact" and
                (exact["first"], exact["last"]) == expected_window and exact["nominalTick"] == middle["tick"] and
                all(w["fps"] == middle["fps"] and w["first"] <= w["nominalTick"]/w["fps"] < w["last"]
                    and 0 < w["last"] - w["first"] <= .3 for w in row["windows"]),
                "Adjacent schedule changes the existing witness")
        require((earlier["id"], later["id"]) == (exact["id"]+"-role-before", exact["id"]+"-role-after") and
                earlier["purpose"] == later["purpose"] == "role-presence" and
                earlier["last"] == exact["first"] and exact["last"] == later["first"],
                "Adjacent Camera1 requests must be disjoint")
        cut = row["pairedCamera1Cut"]
        require(max(cue["startSeconds"], cut["first"]) <= earlier["first"] and
                later["last"] <= min(cue_end, cut["last"]), "Adjacent request crosses an authored Camera1 cut")
    return schedules


def same_frame(receipt, schedule, discovery):
    require(set(receipt) == {"schema", "platform", "unitySha256", "unityBuildId", "loadEpoch", "cameraInstanceId",
                            "cameraOwnerPath", "timelineSHA256", "stageModelSHA256", "stageEffectSHA256", "frames", "witness"},
            "Unexpected optional comparator receipt fields")
    witness = receipt["witness"]
    require(set(witness) == {"id", "first", "last", "nominalTick", "actualDirectorTime", "referenceTickRule"} and
            witness["referenceTickRule"] == "floor-actual-director-time-times-reference-fps", "Unexpected source clock envelope")
    optional = [w for w in schedule["windows"] if w["purpose"] == "role-presence" and w["id"] == witness["id"]]
    require(len(optional) == 1, "Capture is outside a scheduled optional Camera1 request")
    window, = optional
    require((witness["first"], witness["last"], witness["nominalTick"]) ==
            (window["first"], window["last"], window["nominalTick"]), "Camera1 receipt interval was changed")
    frame, = receipt["frames"]
    require(set(frame) == {"tick", "fps", "nativeFrameCount", "renderTag", "directorTimeLE", "worldToCamera", "projection",
                          "transparentMainCameraBatch", "directorInstanceId", "cameraSortView", "transparentCpuProjection"},
            "Unexpected optional comparator frame fields")
    require(type(frame["nativeFrameCount"]) is int and 0 <= frame["nativeFrameCount"] <= 0x7fffffff and
            type(frame["renderTag"]) is int and 0 <= frame["renderTag"] <= 0xffffffff, "Invalid native frame or render epoch")
    clock = frame["directorTimeLE"]
    require(isinstance(clock, str) and fullmatch(r"[0-9a-f]{16}", clock), "Invalid original clock")
    actual, = unpack("<d", bytes.fromhex(clock))
    require(isfinite(actual) and actual == witness["actualDirectorTime"] and
            window["first"] <= actual < window["last"] and frame["fps"] == window["fps"] and
            frame["tick"] == floor(actual * frame["fps"]), "Camera1 receipt does not belong to its raw frame")
    source = discovery["source"]
    require(receipt["schema"] == "unity-camera-order-comparator-projection/1" and
            receipt["cameraOwnerPath"] == source["cameraOwnerPath"] and receipt["cameraInstanceId"] == source["cameraInstanceId"]
            and receipt["loadEpoch"] == source["loadEpoch"] and frame["directorInstanceId"] == discovery["director"]["instanceId"],
            "Optional Camera1 receipt has a different owner, clock or load")
    pins = ("platform","unitySha256","timelineSHA256","stageModelSHA256","stageEffectSHA256")
    require(all(receipt[key] == source[key] for key in pins), "Optional Camera1 receipt has different original asset pins")
    rows = {row["key"]: row for row in discovery["observedRoles"]}
    require(len(rows) == len(discovery["observedRoles"]) == 12, "Optional capture is missing original discovery roles")
    wanted = {(rows[role["key"]]["rendererInstanceId"], role["queue"]) for role in schedule["targetRoles"]
              if rows[role["key"]]["rendererPathId"] == role["rendererPathId"] and rows[role["key"]]["queue"] == role["queue"]}
    batch = frame["transparentMainCameraBatch"]
    require(set(batch) == {"beforeSortHex", "afterSortHex", "drawEntriesHex", "renderNodesHex", "shaderInstanceId",
                           "comparatorContextByte8", "targetDrawEntryIndices", "targetOccurrences"},
            "Unexpected optional comparator batch fields")
    before, after = batch["beforeSortHex"], batch["afterSortHex"]
    require(1 < len(before) <= 2048 and len(before) == len(set(before)) and sorted(before) == sorted(after),
            "Optional Camera1 capture does not hold the full unchanged input set")
    actual_roles = {(row["rendererInstanceId"], row["queue"]) for row in batch["targetOccurrences"] if row["count"] > 0}
    require(wanted == actual_roles and len(wanted) == len(batch["targetOccurrences"]) == 2,
            "Both originally selected roles must submit in the optional frame")


def separate_report(packet, schedule):
    state = packet["status"]
    windows = state["windows"]
    before, exact, after = schedule["windows"]
    require(state["closed"] is True and [w["id"] for w in windows] == [before["id"], exact["id"], after["id"]],
            "Optional Camera1 runtime did not arm the exact approved requests")
    frames = {row["witness"]["id"]: row for row in packet["captures"]}
    require(len(frames) == len(packet["captures"]) and set(frames) == {w["id"] for w in windows if w["captured"] is True},
            "Runtime windows and captured frames differ")
    ordinary = dict(packet, status=dict(state, windows=[windows[1]]),
                    captures=[frames[exact["id"]]] if exact["id"] in frames else [])
    extra = [row for key, row in frames.items() if key != exact["id"]]
    require(len(extra) <= 1, "More than one optional Camera1 sample for the same clip")
    if not extra:
        return ordinary, None
    receipt, = extra
    return ordinary, {"clipOrdinal": schedule["clipOrdinal"], "camera1CutId": schedule["pairedCamera1Cut"]["id"],
                      "discovery": packet["discovery"], "receipt": receipt}


def check_companion(document, source, schedules):
    require(set(document) == {"schema", "source", "samples"} and document["schema"] == CAPTURE_SCHEMA
            and document["source"] == source and isinstance(document["samples"], list) and len(document["samples"]) <= 3,
            "Unexpected optional Camera1 artifact structure")
    seen = set()
    for row in document["samples"]:
        require(set(row) == {"clipOrdinal", "camera1CutId", "discovery", "receipt"}, "Unexpected optional sample shape")
        ordinal = row["clipOrdinal"]
        require(ordinal in schedules and ordinal not in seen, "Repeated or unknown optional cue")
        seen.add(ordinal)
        plan = schedules[ordinal]
        discovery = row["discovery"]
        require(row["camera1CutId"] == plan["pairedCamera1Cut"]["id"] and discovery["eventId"] == plan["eventId"]
                and discovery["anchorKey"] == plan["anchorKey"] and discovery["clipOrdinal"] == ordinal
                and all(discovery["source"].get(k) == v for k, v in source.items()), "Optional role discovery origin differs")
        same_frame(row["receipt"], plan, discovery)
