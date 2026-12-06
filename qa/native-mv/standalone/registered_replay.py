"""Prove that a registered MV plays through inside the standalone GL client."""

from bisect import bisect_right
from contextlib import closing
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
from struct import pack, unpack
import time
from traceback import extract_tb

from entry_diagnostics import EntryObservation, hook_exception_receipt, http_receipt, owned_native_errors


PACKAGE = "com.klab.lovelive.allstars.global"
LIVE_SCENES = {"LiveMv", "LiveMvCore"}
RETURN_SCENES = {"LiveMvDeckSelect", "LiveMusicSelect"}
VERIFIED = "REGISTERED_STANDALONE_VERIFIED"
SIFAC_STAGE_BINDING = "/EntryPoint/Live/Stages/MainStage/Model/ElichikaStageRig"
SIFAC_SHAFT_COUNT = 9
SIFAC_SHAFT_CUE = 48.0
SIFAC_SHAFT_WINDOWS = (("before", 45.7, 47.0), ("after", 48.16, 50.35))
SIFAC_CRACKER_CUES = (48., 79.2)
SIFAC_STAGE_WINDOWS = (
    ("beforeFirstHold", 0.25, 2.31, 0.0),
    ("afterFirstHold", 2.56, 5.0, 4.237485885620117),
    ("beforeSecondHold", 45.7, 47.87, 4.237485885620117),
    ("afterSecondHold", 48.16, 50.35, 0.0),
)
DONOR_EFFECT_OUTPUTS = ("donorPostOutputs", "donorParticleOutputs", "donorDisplayPatternOutputs", "donorFlashOutputs")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cracker_receipt(receipt):
    require(isinstance(receipt, dict) and receipt.get("rowScale") == 8192 and receipt.get("rowRate") == 60
            and isinstance(receipt.get("cues"), list) and len(receipt["cues"]) == len(SIFAC_CRACKER_CUES),
            "Invalid standalone source cracker clock receipt.")
    rows, previous_end = 0, 0.
    for cue, seconds in zip(receipt["cues"], SIFAC_CRACKER_CUES):
        require(isinstance(cue, dict) and previous_end < seconds and cue.get("startSeconds") == seconds
                and type(cue.get("firstRow")) is int
                and cue["firstRow"] == rows and type(cue.get("rowCount")) is int and cue["rowCount"] > 0,
                "Invalid standalone source cracker cue or trajectory rows.")
        previous_end = seconds + cue["rowCount"] / receipt["rowRate"]
        rows += cue["rowCount"]
    require(previous_end <= 110.7 and type(receipt.get("trajectoryRows")) is int and receipt["trajectoryRows"] == rows < 8192,
            "The standalone cracker clock rows do not match its trajectory texture.")
    return receipt


def target_from_fixture(fixture):
    manifest = json.loads((fixture / "registration.json").read_text(encoding="utf-8"))
    live, asset = manifest["liveId"], manifest["assetId"]
    require(type(live) is int and live > 0 and asset == live * 100 + 1, "Invalid registered live or asset ID.")
    catalog = (fixture / "assets/db/gl/masterdata.db").resolve(strict=True)
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        timeline = db.execute("SELECT id,timeline,live_stage_master_id FROM m_live_3d_asset WHERE timeline=?",
                              (manifest["timelineKey"],)).fetchall()
        require(len(timeline) == 1 and timeline[0][0] == asset, "The loaded timeline cannot identify one registered asset.")
        scene = db.execute("SELECT scene_name,stage_model_asset_path FROM m_live_stage WHERE id=?",
                           (timeline[0][2],)).fetchone()
        require(scene == (manifest["scene"], manifest["stageModelKey"]), "The registered stage differs from the catalog.")
        selection = db.execute("SELECT live_stage_master_id FROM m_live_mv "
                               "WHERE live_id=? AND live_3d_asset_master_id=?",
                               (live, asset)).fetchall()
        require((manifest["pickerStageId"],) in selection, "The registered live is absent from the native MV picker.")
        picker_slots = None
        if manifest.get("verifyStandalonePickerSlots") is True:
            picker_slots = db.execute("SELECT live_stage_master_id,position,live_3d_asset_master_id FROM m_live_mv "
                                      "WHERE live_id=? ORDER BY position", (live,)).fetchall()
            require(picker_slots == [(manifest["pickerStageId"], 1, asset), (1000702, 2, asset), (1000801, 3, asset)],
                    "The registered standalone scene does not have the three native stage slots.")
        normal_difficulty_ids = manifest.get("chartlessNormalDifficultyIds")
        if normal_difficulty_ids is not None:
            difficulty_rows = db.execute(
                "SELECT live_difficulty_id,live_difficulty_type,live_3d_asset_master_id "
                "FROM m_live_difficulty WHERE live_id=? ORDER BY live_difficulty_type", (live,)).fetchall()
            require(normal_difficulty_ids == [93000101, 93000201] and difficulty_rows == [
                (93000101, 10, asset), (93000201, 20, asset), (93000301, 30, asset)],
                "The disposable standalone catalog is missing the native normal difficulty metadata.")
        suits = db.execute("SELECT member_m_id FROM m_suit WHERE id=?", (manifest["suitId"],)).fetchall()
        require(suits == [(manifest["memberId"],)], "The registered costume does not belong to its performer.")
    stage_timeline = manifest.get("nativeStageTimeline", {})
    stage_transform = (isinstance(stage_timeline, dict) and stage_timeline.get("target") == SIFAC_STAGE_BINDING
                       and manifest.get("musicId") == 90540 and scene[0] == "bg0006_01_s1"
                       and abs(manifest["durationSeconds"] - 110.7) < .002)
    shafts = 0
    if isinstance(stage_timeline, dict) and "shaftActivationBindings" in stage_timeline:
        shafts = stage_timeline["shaftActivationBindings"]
        require(stage_transform and type(shafts) is int and shafts == SIFAC_SHAFT_COUNT,
                "Invalid standalone source shaft activation receipt.")
    cracker = None
    if isinstance(stage_timeline, dict) and "crackerClock" in stage_timeline:
        require(stage_transform, "The standalone cracker clock needs the original 0540 stage rig.")
        cracker = cracker_receipt(stage_timeline["crackerClock"])
    return {"live": live, "asset": asset, "timeline": timeline[0][1], "stage": scene[0], "stageModel": scene[1],
            "member": manifest["memberId"], "suit": manifest["suitId"], "duration": manifest["durationSeconds"],
            "stageTransform": stage_transform, "shaftActivationBindings": shafts, "crackerClock": cracker,
            "verifyCorrectedProp": manifest.get("verifyCorrectedProp") is True, "pickerSlots": picker_slots,
            "stageMaster": timeline[0][2], "chartlessNormalDifficultyIds": normal_difficulty_ids,
            "observeAnimatedRibbon": manifest.get("observeAnimatedRibbon") is True,
            "verifyNativeStageIdentity": manifest.get("verifyNativeStageIdentity") is True,
            "verifyStandingMicHidden": manifest.get("verifyStandingMicHidden") is True,
            "verifyStageBackdrop": manifest.get("verifyStageBackdrop") is True,
            "verifyPedestrianMall": manifest.get("verifyPedestrianMall") is True,
            "verifyPedestrianMallActorLighting": manifest.get("verifyPedestrianMallActorLighting") is True,
            "directionalMemberShader": manifest.get("directionalMemberShader"),
            "verifyDetachedDonorPost": manifest.get("verifyDetachedDonorPost") is True}


DECK_WAIT_SECONDS = 75
ENTRY_WAIT_SECONDS = 95
SAME_SCENE_PICKER_WAIT_SECONDS = 16


def _original_tab(mv, live):
    tabs = [tab for group in mv.get("deckTabGroups", ()) for tab in group.get("tabs", ())
            if tab.get("deckType") == 1 and tab.get("liveMasterId") == live]
    return tabs[0] if len(tabs) == 1 else None


def original_tab(mv, live):
    tab = _original_tab(mv, live)
    if tab is None:
        return None, None
    toggle = tab.get("toggle") or {}
    if toggle.get("isOn") is True:
        return True, None
    point = tab.get("target") or {}
    if point.get("visible") is True and (point.get("hit") or {}).get("hittable") is True:
        return False, point.get("path")
    return None, None


def _popup_path(path):
    parts = str(path or "").casefold().split("/")
    return "playbutton" not in parts and any(
        part.endswith(("popup", "popupview", "dialog", "dialogview")) for part in parts[:-1])


def deck_popup_controls(tree):
    return {"nodes": [node for node in tree.get("nodes", ()) if _popup_path(node.get("path"))]}


def _deck_tree(tree, live):
    screen = tree.get("screen") or {}
    mv = (tree.get("features") or {}).get("mv") or {}
    if tree.get("truncated") is True or screen.get("scene") != "LiveMvDeckSelect" or mv.get("liveMasterId") != live:
        return None
    return mv


def original_tab_point(tree, live):
    """Resolve an ordinary tap for the exact, clickable native Original tab."""
    mv = _deck_tree(tree, live)
    return _native_toggle_point(tree, _original_tab(mv, live)) if mv else None


def stage_tab_point(tree, live):
    mv = _deck_tree(tree, live)
    if not mv or live != 93000 or original_tab(mv, live)[0] is not True:
        return None
    roots = [root for root in mv.get("deckRoots", ()) if root.get("liveMasterId") == live]
    if len(roots) != 1 or roots[0].get("selectedStageId") == 1000601:
        return None
    options = roots[0].get("stageOptions") or []
    if len(options) != 3 or any(stage not in options for stage in (1000601, 1000702, 1000801)):
        return None
    return _native_toggle_point(tree, roots[0].get("pickerTarget"))


def _native_toggle_point(tree, tab):
    screen = tree.get("screen") or {}
    if tab is None or (tab.get("toggle") or {}).get("isOn") is not False:
        return None
    target = tab.get("target") or {}
    if (not all(target.get(key) is True for key in ("active", "enabled", "visible", "nativeClickable",
                                                    "groupsInteractable", "blocksRaycasts"))
            or target.get("nativeSubmitHeld") is not False
            or any(node.get("visible") is True for node in deck_popup_controls(tree)["nodes"])):
        return None
    area = tab.get("nativeArea") or {}
    area_target = area.get("target") or {}
    if (area.get("firstHit") != "original-receiver" or area.get("graphicTarget") is not True
            or not isinstance(area_target.get("id"), str) or not area_target["id"]):
        return None
    point = area.get("point") or {}
    x, y = point.get("x"), point.get("y")
    width, height, frame = (screen.get(key) for key in ("width", "height", "frame"))
    if any(type(value) is not int for value in (x, y, width, height, frame, tab.get("index"))):
        return None
    bounds = area_target.get("visibleBounds") or {}
    edges = tuple(bounds.get(key) for key in ("left", "top", "right", "bottom"))
    if any(type(edge) not in (int, float) or not math.isfinite(edge) for edge in edges):
        return None
    left, top, right, bottom = edges
    if (not 0 <= left < x < right <= width or not 0 <= top < y < bottom <= height or frame < 0
            or not isinstance(target.get("id"), str) or not target["id"]):
        return None
    return frame, (target["id"], area_target["id"], tab["index"], width, height, screen.get("orientation"), (x, y)), edges


def stable_tab_point(first, second):
    if (second is not None and first[0] < second[0] and first[1] == second[1]
            and all(abs(a - b) <= 1 for a, b in zip(first[2], second[2]))):
        return second[1][-1]
    return None



def display_evidence(screen, read_native, device, surface_bounds):
    width, height = screen.get("width"), screen.get("height")
    result = {"unityWidth": width, "unityHeight": height, "nativeSurfaceMatches": False, "screenshotMatches": False}
    try:
        surface_bounds(read_native("registered-original-tab"), screen)
        result["nativeSurfaceMatches"] = True
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    try:
        screenshot = device.adb("exec-out", "screencap", "-p", raw=True, timeout=6)
        if screenshot.startswith(b"\x89PNG\r\n\x1a\n") and screenshot[12:16] == b"IHDR" and len(screenshot) >= 24:
            frame_width, frame_height = unpack(">II", screenshot[16:24])
            result.update(screenshotWidth=frame_width, screenshotHeight=frame_height,
                          screenshotMatches=(frame_width, frame_height) == (width, height))
    except (OSError, subprocess.SubprocessError):
        pass
    return result


def corrected_prop_witness(value):
    if not isinstance(value, dict) or value.get("handBound") is not True:
        return None
    maximums = {"furParts": 16, "micParts": 16, "micIndices": 300_000, "visibleParts": 32}
    if any(type(value.get(key)) is not int or not 0 <= value[key] <= maximum for key, maximum in maximums.items()):
        return None
    result = {key: value[key] for key in maximums}
    result["handBound"] = True
    result["verified"] = (result["furParts"], result["micParts"], result["micIndices"], result["visibleParts"]) == (1, 2, 5658, 3)
    return result

def same_center_hit(blocker, targets):
    ids = [(target.get("hit") or {}).get("firstId") for target in targets if target.get("visible") is True]
    if not isinstance(blocker, str) or not ids or any(not isinstance(identity, str) for identity in ids):
        return None
    hits = set(ids)
    return blocker in hits if len(hits) == 1 else None


def deck_evidence(mv, live, selected, waiting, nodes=()):
    tabs = [(group, tab) for group in mv.get("deckTabGroups", ()) for tab in group.get("tabs", ())
            if tab.get("liveMasterId") == live]
    types = [tab.get("deckType") for _, tab in tabs]
    original = [(group, tab) for group, tab in tabs if tab.get("deckType") == 1]
    group, tab = original[0] if len(original) == 1 else ({}, {})
    target = tab.get("target") or {}
    hit = target.get("hit") or {}
    area = tab.get("nativeArea") or {}
    blocker = area.get("blockerId")
    custom = [(item.get("target") or {}) for _, item in tabs if item.get("deckType") == 2]
    play = [node for node in nodes if node.get("name") == "PlayButton"]
    roots = [root for root in mv.get("deckRoots", ()) if root.get("liveMasterId") == live]
    root = roots[0] if len(roots) == 1 else {}
    stage_options = root.get("stageOptions") or []
    native_stage = root.get("selectedStageId")
    native_slots_verified = len(stage_options) == 3 and all(stage in stage_options for stage in (1000601, 1000702, 1000801))
    stage_target = root.get("pickerTarget") or {}
    return {"rootMatches": mv.get("liveMasterId") == live, "originalTabs": types.count(1),
            "customTabs": types.count(2), "undecodedTabs": types.count(None),
            "originalSelected": selected is True, "originalControlPresent": bool(target),
            "originalControlActive": target.get("active") is True,
            "originalControlVisible": target.get("visible") is True,
            "originalControlEnabled": target.get("enabled") is True,
            "originalControlInteractable": target.get("interactable"),
            "originalNativeClickable": target.get("nativeClickable"),
            "originalNativeSubmitHeld": target.get("nativeSubmitHeld"),
            "originalGroupsInteractable": target.get("groupsInteractable") is True,
            "originalBlocksRaycasts": target.get("blocksRaycasts") is True,
            "originalHitAvailable": hit.get("available") is True,
            "originalControlHittable": target.get("visible") is True and hit.get("hittable") is True,
            "originalRaycastAreaPresent": area.get("present") is True,
            "originalRaycastGraphicTarget": area.get("graphicTarget"),
            "originalRaycastReceiverProved": area.get("firstHit") == "original-receiver",
            "originalFirstHit": area.get("firstHit"),
            "blockerOwner": area.get("blockerOwner"), "blockerScope": area.get("blockerScope"),
            "eventCameraKnown": area.get("eventCameraKnown"), "eventCameraIsNull": area.get("eventCameraIsNull"),
            "eventCameraCenterMatches": area.get("eventCameraCenterMatches"),
            "originalAreaSamples": area.get("areaSamples"), "originalBlockedSamples": area.get("blockedSamples"),
            "blockerOverCustom": same_center_hit(blocker, custom), "blockerOverPlay": same_center_hit(blocker, play),
            "nativeStageOptionCount": len(stage_options), "nativeSelectedStage": native_stage,
            "nativePickerSlotsVerified": native_slots_verified,
            "nativePickerVerified": native_slots_verified and native_stage in stage_options,
            "stageTargetPresent": bool(stage_target.get("target")), "stageTargetStatus": stage_target.get("status"),
            "stageTargetClickable": (stage_target.get("target") or {}).get("nativeClickable"),
            "stageTargetReceiverProved": (stage_target.get("nativeArea") or {}).get("firstHit") == "original-receiver",
            "originalHitPopup": _popup_path(hit.get("firstPath")), "selectedIndex": group.get("selectedDeckIndex"),
            "originalIndex": tab.get("index"),
            "waitSeconds": round(waiting, 3)}


class StageTransformWitness:
    def __init__(self):
        self.instance = None
        self.samples = 0
        self.maximum_error = 0.0
        self.stable_instance = True
        self.boundaries = {}

    def observe(self, sample):
        seconds, floor = sample["seconds"], sample.get("stageFloor")
        if not isinstance(floor, dict) or type(floor.get("instanceId")) is not int or not floor["instanceId"]:
            return
        z = floor.get("z")
        if type(z) not in (int, float) or not math.isfinite(z):
            return
        for label, start, end, expected in SIFAC_STAGE_WINDOWS:
            if not start <= seconds <= end:
                continue
            if self.instance is None:
                self.instance = floor["instanceId"]
            self.stable_instance &= self.instance == floor["instanceId"]
            self.samples += 1
            self.maximum_error = max(self.maximum_error, abs(z - expected))
            if label.startswith("before") or label not in self.boundaries:
                self.boundaries[label] = round(seconds, 3)
            break

    def metrics(self):
        verified = (len(self.boundaries) == len(SIFAC_STAGE_WINDOWS) and self.stable_instance
                    and self.maximum_error <= .025)
        return {"verified": verified, "samples": self.samples, "boundarySeconds": self.boundaries,
                "stableInstance": self.samples > 0 and self.stable_instance,
                "maximumLocalZError": round(self.maximum_error, 6) if self.samples else None}


class StageShaftWitness:
    def __init__(self, expected):
        self.expected = expected
        self.instances = None
        self.stable_instances = True
        self.inspections = 0
        self.invalid = 0
        self.windows = {}

    def observe(self, sample):
        seconds, state = sample["seconds"], sample.get("stageShafts")
        window = next((label for label, start, stop in SIFAC_SHAFT_WINDOWS if start <= seconds <= stop), None)
        if window is None or not isinstance(state, dict):
            return
        self.inspections += 1
        rig, draws = state.get("rigId"), state.get("draws")
        fields = ("selfActive", "active", "enabled", "visible")
        if (type(rig) is not int or not rig or state.get("wrongShader") != 0 or not isinstance(draws, list)
                or len(draws) != self.expected or not all(isinstance(draw, dict)
                    and type(draw.get("id")) is int and draw["id"]
                    and all(type(draw.get(field)) is bool for field in fields) for draw in draws)):
            self.invalid += 1
            return
        ids = frozenset(draw["id"] for draw in draws)
        if len(ids) != self.expected:
            self.invalid += 1
            return
        if self.instances is None:
            self.instances = (rig, ids)
        self.stable_instances &= self.instances == (rig, ids)
        counts = {field: sum(draw[field] for draw in draws) for field in fields}
        expected_active = 0 if window == "before" else self.expected
        if (counts["selfActive"] != expected_active or counts["active"] != expected_active
                or counts["enabled"] != self.expected or window == "before" and counts["visible"]):
            self.invalid += 1
        if window not in self.windows or counts["visible"] > self.windows[window]["visible"]:
            self.windows[window] = {"seconds": round(seconds, 3), **counts}

    def metrics(self):
        stable = self.instances is not None and self.stable_instances
        visible = self.windows.get("after", {}).get("visible", 0)
        verified = stable and not self.invalid and self.windows.keys() == {"before", "after"} and visible > 0
        return {"verified": verified, "sourceCueSeconds": SIFAC_SHAFT_CUE, "expectedDraws": self.expected,
                "inspections": self.inspections, "invalidInspections": self.invalid,
                "stableInstances": stable, "windows": dict(self.windows)}


def unity_stamp(seconds, *, ceiling=False):
    stored = pack("<f", seconds)
    value, = unpack("<f", stored)
    if ceiling and value < seconds:
        value, = unpack("<f", pack("<I", unpack("<I", stored)[0] + 1))
    return value


class StageCrackerWitness:
    def __init__(self, clock):
        self.table_rows = clock["trajectoryRows"]
        self.row_rate = clock["rowRate"]
        self.cues = [{**cue} for cue in clock["cues"]]
        times, rows = [0.], [-1]
        for cue in self.cues:
            start, count = cue["startSeconds"], cue["rowCount"]
            times.extend(unity_stamp(start + tick / clock["rowRate"], ceiling=True) for tick in range(count + 1))
            rows.extend(range(cue["firstRow"], cue["firstRow"] + count))
            rows.append(-1)
        self.times, self.rows = times, rows
        self.instances = None
        self.inspections = 0
        self.invalid = 0
        self.first_invalid = None
        self.boundary_samples = []

    def boundary_receipt(self, sample, cue, row, expected_index):
        """Distinguish two adjacent rows at a nominal tick between Unity floats."""
        stage_seconds = (sample.get("graph") or {}).get("stageClipSeconds")
        if (sample.get("phase") != "main-camera-post-render" or type(stage_seconds) not in (int, float)
                or not math.isfinite(stage_seconds) or expected_index + 1 >= len(self.rows)):
            return None
        expected = self.rows[expected_index]
        if (type(row) is not int or row != expected + 1 or row != self.rows[expected_index + 1]
                or not cue["firstRow"] <= expected < row < cue["firstRow"] + cue["rowCount"]):
            return None
        authored = cue["startSeconds"] + (row - cue["firstRow"]) / self.row_rate
        radius = math.ulp(stage_seconds)
        if abs(stage_seconds - authored) > radius or abs(stage_seconds - sample["seconds"]) > radius:
            return None
        lower = unity_stamp(stage_seconds)
        upper = unity_stamp(stage_seconds, ceiling=True)
        if not lower < stage_seconds < upper or self.times[expected_index + 1] != upper:
            return None
        return {"seconds": stage_seconds, "nominalTick": authored, "earlierFloat32": lower,
                "laterFloat32": upper, "earlierRow": expected, "observedRow": row}

    def observe(self, sample):
        seconds = sample["seconds"]
        cue = next((cue for cue in self.cues if .099999 <= abs(seconds - cue["startSeconds"]) <= 2.000001), None)
        if cue is None:
            return
        phase = "before" if seconds < cue["startSeconds"] else "after"
        expected_index = bisect_right(self.times, unity_stamp(seconds)) - 1
        expected = self.rows[expected_index]
        state = sample.get("stageCracker") or {}
        atlas, trajectory = state.get("atlas") or {}, state.get("trajectory") or {}
        ids = (state.get("clockId"), state.get("rendererId"), state.get("shaderId"),
               atlas.get("id"), trajectory.get("id"))
        stable = all(type(instance) is int and instance for instance in ids) and len(set(ids)) == len(ids)
        if stable and self.instances is None:
            self.instances = ids
        row = state.get("row")
        visible = state.get("rendererVisible")
        values = {"seconds": round(seconds, 6), "row": row, "expectedRow": expected,
                  "sourceShader": state.get("sourceShader"), "shaderSupported": state.get("shaderSupported"),
                  "rendererEnabled": state.get("rendererEnabled"), "rendererVisible": visible,
                  "carrierVertices": state.get("carrierVertices"),
                  "atlasSize": [atlas.get("width"), atlas.get("height")],
                  "trajectorySize": [trajectory.get("width"), trajectory.get("height")]}
        self.inspections += 1
        boundary = self.boundary_receipt(sample, cue, row, expected_index)
        if (not stable or self.instances != ids or type(row) is not int or (row != expected and boundary is None)
                or (expected < 0) != (phase == "before") or type(visible) is not bool
                or not all(values[key] is True for key in ("sourceShader", "shaderSupported", "rendererEnabled"))
                or values["carrierVertices"] != 320 or values["atlasSize"] != [256, 256]
                or values["trajectorySize"] != [160, self.table_rows]):
            self.invalid += 1
            if self.first_invalid is None:
                self.first_invalid = values
            return
        if boundary is not None:
            self.boundary_samples.append(boundary)
            return
        cue.setdefault(phase, values)

    def metrics(self):
        return {"verified": not self.invalid and all("before" in cue and "after" in cue for cue in self.cues),
                "inspections": self.inspections, "invalidInspections": self.invalid,
                "trajectoryRows": self.table_rows, "cues": self.cues, "firstInvalid": self.first_invalid,
                "boundarySamples": self.boundary_samples}


class RibbonWitness:
    def __init__(self):
        self.origin = None
        self.instance = None
        self.stable = True
        self.max_angle = self.max_distance = 0.
        self.angle_windows = {}
        self.weighted_visible = False
        self.first = self.last = None
        self.samples = 0

    def observe(self, sample):
        ribbon = sample.get("memberRibbon")
        if not isinstance(ribbon, dict) or type(ribbon.get("instanceId")) is not int or not ribbon["instanceId"]:
            return
        rotation, hand = ribbon.get("rotation"), ribbon.get("handRelative")
        if not (isinstance(rotation, list) and len(rotation) == 4 and isinstance(hand, list) and len(hand) == 3
                and all(type(value) in (int, float) and math.isfinite(value) for value in [*rotation, *hand])):
            return
        norm = math.sqrt(sum(value * value for value in rotation))
        if not .999 <= norm <= 1.001:
            return
        rotation = [value / norm for value in rotation]
        if self.origin is None:
            self.origin = rotation, hand
            self.instance = ribbon["instanceId"]
            self.first = sample["seconds"]
        self.last = sample["seconds"]
        self.stable &= ribbon["instanceId"] == self.instance
        self.weighted_visible |= ribbon.get("weightedVisible") is True
        self.samples += 1
        dot = abs(sum(a * b for a, b in zip(rotation, self.origin[0])))
        angle = math.degrees(2 * math.acos(min(1, dot)))
        self.max_angle = max(self.max_angle, angle)
        for key, start, stop in (("around55", 53, 57), ("around79", 77, 82), ("late", 101.25, 104.9)):
            if start <= self.last <= stop:
                self.angle_windows[key] = max(self.angle_windows.get(key, 0.), angle)
                break
        self.max_distance = max(self.max_distance, math.dist(hand, self.origin[1]) * 1000)

    def metrics(self):
        # The exact installed clip stays more than six degrees from every opening
        # sample throughout the late interval. Earlier cues can move past the rest pose.
        verified = (self.samples >= 4 and .5 <= self.first <= 5 and self.stable and self.weighted_visible
                    and self.angle_windows.get("late", 0.) >= 6. and self.max_distance >= 1.)
        return {"verified": verified, "samples": self.samples, "firstSeconds": self.first, "lastSeconds": self.last,
                "stableJoint": self.instance is not None and self.stable, "weightedVisibleNativeMesh": self.weighted_visible,
                "localRotationDegrees": round(self.max_angle, 3), "handRelativeTravelMm": round(self.max_distance, 3),
                "localRotationByWindowDegrees": {key: round(value, 3) for key, value in self.angle_windows.items()}}


def stage_rig_receipt(observed, *, pedestrian_mall=False):
    if not isinstance(observed, dict):
        return None
    flags = ("rootEnumeration", "sceneInventoryBounded", "directFind", "animatorInventoryBounded",
             "serializedAnimator", "floorPresent", "crackerPresent", "modelInstancePresent", "modelInstanceInStageScene",
             "modelInstanceRig", "timelineTrackInventoryBounded", "timelineAnimatorBound")
    receipt = {name: observed[name] for name in flags if type(observed.get(name)) is bool}
    counts = ("matches", "sameNameScenes", "timelineTrackMatches")
    receipt.update({name: observed[name] for name in counts if type(observed.get(name)) is int and 0 <= observed[name] <= 64})
    signatures = observed.get("rootSignatures")
    if isinstance(signatures, list) and len(signatures) <= 32:
        keys = ("rootCount", "authoredRoots", "postSpawnModelRoots", "directRigs")
        receipt["rootSignatures"] = [{key: item[key] for key in keys if type(item.get(key)) is int and 0 <= item[key] <= 4096}
                                     for item in signatures if isinstance(item, dict)]
    known_paths = {"bg0006_01_mdl/ElichikaStageRig", "Model/ElichikaStageRig", "ElichikaStageRig",
                   SIFAC_STAGE_BINDING.lstrip("/")}
    path = observed.get("relativePath")
    if isinstance(path, str) and path in known_paths:
        receipt["relativePath"] = path
    model_name = observed.get("modelInstanceName")
    if model_name in ("bg0006_01_mdl", "Model"):
        receipt["modelInstanceName"] = model_name
    if pedestrian_mall:
        # The mall scene can use a static rig. Requiring the previous song-specific
        # Animator/particle nodes would reject the intended native replacement.
        loaded = receipt.get("modelInstanceRig") is True or (
            receipt.get("rootEnumeration") is True and "relativePath" in receipt)
    else:
        loaded = all(receipt.get(key) is True for key in ("serializedAnimator", "floorPresent", "crackerPresent"))
    receipt["verified"] = receipt.get("matches") == 1 and loaded
    return receipt


PEDESTRIAN_MALL_OBJECTS = {
    "floor": (298, ("hoko_stage_mt",)),
    "road": (712, ("hoko_asphart_mt", "line_orange_mt", "line_white_mt")),
    "buildings": (1694, ("building_002_mt", "building_001_mt", "stage_mt", "building_003_mt", "building_007_mt",
                         "building_006_mt", "building_005_mt", "building_008_mt", "building_010_mt", "building_009_mt")),
    "sky": (296, ("hoko_sky_mt",)),
}


def pedestrian_mall_sample(post):
    value = post.get("pedestrianMall")
    if not isinstance(value, dict) or type(value.get("donorBoardsInactive")) is not bool:
        return None
    draws = value.get("objects")
    if not isinstance(draws, dict):
        return None
    fields = ("active", "enabled", "visible")
    objects = {}
    for key, (vertices, materials) in PEDESTRIAN_MALL_OBJECTS.items():
        draw = draws.get(key)
        if not isinstance(draw, dict) or any(type(draw.get(field)) is not bool for field in fields):
            return None
        objects[key] = {field: draw[field] for field in fields}
        objects[key]["sourceGeometry"] = (
            draw.get("vertices") == vertices and draw.get("submeshes") == len(materials) and
            draw.get("materials") == list(materials))
    return {"seconds": round(post["seconds"], 6), "donorBoardsInactive": value["donorBoardsInactive"], "objects": objects}


PEDESTRIAN_MALL_ACTOR_TINT = (210 / 255, 200 / 255, 200 / 255, 1.)


def member_lighting_sample(post, target):
    source = post.get("memberLighting")
    if not isinstance(source, dict) or (source.get("memberId"), source.get("suitId")) != (target["member"], target["suit"]):
        return None
    draws = source.get("visibleMaterials")
    if not isinstance(draws, list) or len(draws) > 6:
        return None
    colors = ("_AmbientColor", "_TintColor", "_RimlightColor", "_RimlightDirection")
    scalars = ("_RimglightIntensity", "_RimglightPower", "_CHEEK", "_CheekIntensity", "_CheekTexArrayIndex")
    body, head = [], []
    directional = target.get("directionalMemberShader")
    for draw in draws:
        if not isinstance(draw, dict) or draw.get("shader") not in {"AS/Member", directional}:
            continue
        role = body if draw.get("body") is True else head if directional and draw.get("head") is True else None
        if role is None:
            continue
        material, renderer, slot = draw.get("materialId"), draw.get("rendererId"), draw.get("materialSlot")
        values, controllers = draw.get("properties"), draw.get("controllerMatches")
        if any(type(value) is not int for value in (material, renderer, slot)) or not 0 <= slot < 16 or not isinstance(values, dict):
            continue
        row = {"materialId": material, "rendererId": renderer, "materialSlot": slot, "properties": {}}
        if isinstance(controllers, dict):
            row["controllerMatches"] = {name: controllers[name] for name in ("ambient", "rim")
                                        if type(controllers.get(name)) is bool}
        for key in colors:
            value = values.get(key)
            if (isinstance(value, list) and len(value) == 4 and
                    all(type(channel) in (int, float) and math.isfinite(channel) for channel in value)):
                row["properties"][key] = value
        for key in scalars:
            value = values.get(key)
            if type(value) in (int, float) and math.isfinite(value):
                row["properties"][key] = value
        ambient, tint = (row["properties"].get(name) for name in ("_AmbientColor", "_TintColor"))
        row["matchesSource"] = bool(ambient and tint and abs(ambient[3]) <= .00002 and
                                    all(abs(value - expected) <= .00002
                                        for value, expected in zip(tint, PEDESTRIAN_MALL_ACTOR_TINT)))
        if directional:
            row.update(shader=draw["shader"], shaderSupported=draw.get("shaderSupported") is True,
                       face=draw.get("face") is True, usesCheek=draw.get("usesCheek") is True)
            textures = draw.get("textures")
            if isinstance(textures, dict):
                row["textures"] = {}
                for key in ("_MainTex", "_CheekTex"):
                    tex = textures.get(key)
                    if (isinstance(tex, dict) and isinstance(tex.get("name"), str) and len(tex["name"]) <= 96 and
                            all(type(tex.get(axis)) is int and 0 < tex[axis] <= 8192 for axis in ("width", "height"))):
                        row["textures"][key] = {field: tex[field] for field in ("name", "width", "height")}
        role.append(row)
    if not body and not head:
        return None
    row = {"seconds": round(post["seconds"], 6), "frame": post["frame"], "bodyMaterials": body}
    if directional:
        row["headMaterials"] = head
        camera = source.get("camera")
        if isinstance(camera, dict):
            row["camera"] = {key: camera[key] for key in ("projection", "worldToCamera")
                             if isinstance(camera.get(key), list) and len(camera[key]) == 16 and
                             all(type(value) in (int, float) and math.isfinite(value) for value in camera[key])}
    return row


class Playback:
    def __init__(self, target):
        self.target = target
        self.director = self.music_generation = self.first = self.last = None
        self.last_wall = None
        self.samples = 0
        self.duplicate_samples = 0
        self.max_clock_delta = 0.0
        self.phase = "native-entry"
        self.content_verified = False
        self.terminal = None
        self.returned = False
        self.finished = False
        self.member_prop = None
        self.stage_rig = None
        self.native_asset = None
        self.ribbon = RibbonWitness() if target.get("observeAnimatedRibbon") else None
        self.stage_transform = StageTransformWitness() if target.get("stageTransform") else None
        shafts = target.get("shaftActivationBindings", 0)
        self.stage_shafts = StageShaftWitness(shafts) if shafts else None
        cracker = target.get("crackerClock")
        self.stage_cracker = StageCrackerWitness(cracker) if cracker else None
        self.post_transform = StageTransformWitness() if self.stage_transform else None
        self.post_shafts = StageShaftWitness(shafts) if shafts else None
        self.post_cracker = StageCrackerWitness(cracker) if cracker else None
        self.stage_readback = {"beforeRender": {}, "afterRender": {}}
        self.optical_readback = {}
        self.knee_readback = []
        self.standing_mic_readback = []
        self.standing_mic_draws = 0
        self.backdrop_readback = []
        self.pedestrian_mall_readback = []
        self.member_lighting_readback = []
        self.render_hook_armed = False
        self.last_post_frame = None

    def identity(self, sample):
        director, music = sample.get("director"), sample.get("musicGeneration")
        require(sample.get("live") == self.target["live"] and type(director) is int and director != 0
                and type(music) is int and music > 0, "Missing native standalone live identity.")
        if self.director is not None:
            require(director == self.director and music == self.music_generation,
                    "The standalone director or music machine restarted.")

    def observe_finish(self, sample):
        self.phase = "native-end"
        self.identity(sample)
        require(self.last is not None and self.last["seconds"] >= self.target["duration"] - 1.25,
                "The native end preceded the observed standalone soundtrack.")
        audio, length = sample.get("musicMs"), sample.get("musicLengthMs")
        require(type(audio) is int and type(length) is int and audio == length
                and abs(length / 1000 - self.target["duration"]) <= .25,
                "The completed native audio clock did not report the registered length.")
        self.terminal = {"audioMs": audio}
        seconds = sample.get("seconds")
        if type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= self.last["seconds"] - .001:
            self.terminal["directorSeconds"] = round(seconds, 3)

    def observe_stage_readback(self, sample):
        def readback(source, timing, graph):
            seconds, frame = source.get("seconds"), source.get("frame")
            if type(seconds) not in (int, float) or not math.isfinite(seconds) or type(frame) is not int:
                return
            window = next((name for name, start, end in (("opening", .2, 5), ("around48", 45, 52), ("around79", 76, 83))
                           if start <= seconds <= end), None)
            if window is None:
                return
            samples = self.stage_readback[timing].setdefault(window, [])
            if len(samples) >= 18 or samples and samples[-1]["frame"] == frame:
                return
            row = {"seconds": round(seconds, 6), "frame": frame, "audioMs": source["musicMs"]}
            fields = {"floorZ": (source.get("stageFloor") or {}).get("z"),
                      "crackerScaleX": (source.get("stageCracker") or {}).get("clockScaleX"),
                      "crackerRow": (source.get("stageCracker") or {}).get("row")}
            fields.update({key: graph.get(key) for key in ("rootSeconds", "rootPreviousSeconds", "stageClipSeconds",
                                                           "stageClipPreviousSeconds", "rootCount", "searchVisited")})
            row.update({key: round(value, 7) for key, value in fields.items()
                        if type(value) in (int, float) and math.isfinite(value)})
            draws = (source.get("stageShafts") or {}).get("draws")
            if isinstance(draws, list) and len(draws) <= 32:
                row["shaftActive"] = sum(draw.get("active") is True for draw in draws if isinstance(draw, dict))
                row["shaftVisible"] = sum(draw.get("visible") is True for draw in draws if isinstance(draw, dict))
            samples.append(row)

        self.render_hook_armed |= sample.get("stagePostRenderArmed") is True
        readback(sample, "beforeRender", sample.get("stagePreGraph") or {})
        post = sample.get("stagePostRender")
        if (not isinstance(post, dict) or post.get("phase") != "main-camera-post-render"
                or any(post.get(key) != sample.get(key) for key in ("live", "director", "musicGeneration"))
                or type(post.get("seconds")) not in (int, float) or not math.isfinite(post["seconds"])
                or type(post.get("musicMs")) is not int or type(post.get("frame")) is not int
                or abs(post["seconds"] - post["musicMs"] / 1000) > .25
                or not 0 <= post["frame"] <= sample["frame"]
                or self.last_post_frame is not None and post["frame"] <= self.last_post_frame):
            return
        self.last_post_frame = post["frame"]
        readback(post, "afterRender", post.get("graph") or {})
        angles = post.get("knees")
        if isinstance(angles, dict) and len(self.knee_readback) < 24:
            left, right = angles.get("leftDegrees"), angles.get("rightDegrees")
            if all(type(angle) in (int, float) and 0 <= angle <= 180 for angle in (left, right)):
                self.knee_readback.append({"seconds": round(post["seconds"], 6), "frame": post["frame"],
                                           "leftDegrees": round(left, 4), "rightDegrees": round(right, 4)})
        mic = post.get("standingMic")
        fields = ("present", "active", "rendererEnabled", "meshPresent")
        if isinstance(mic, dict) and all(type(mic.get(key)) is bool for key in fields):
            self.standing_mic_draws += all(mic[key] for key in fields)
            self.standing_mic_readback.append({"seconds": round(post["seconds"], 6),
                                               **{key: mic[key] for key in fields}})
        backdrop = post.get("backdrop")
        fields = ("active", "rendererEnabled", "visible", "maskEnabled", "materialIdentity", "textureIdentity",
                  "donorBoardsInactive")
        if isinstance(backdrop, dict) and all(type(backdrop.get(key)) is bool for key in fields):
            self.backdrop_readback.append({"seconds": round(post["seconds"], 6),
                                          **{key: backdrop[key] for key in fields},
                                          "textureSizeMatches": (backdrop.get("width"), backdrop.get("height")) == (960, 540)})
        mall = pedestrian_mall_sample(post)
        if mall is not None:
            self.pedestrian_mall_readback.append(mall)
        if self.target.get("verifyPedestrianMallActorLighting"):
            lighting = member_lighting_sample(post, self.target)
            if lighting is not None:
                self.member_lighting_readback.append(lighting)
        if self.target.get("verifyDetachedDonorPost"):
            self.observe_optics(post)
        if self.post_transform:
            self.post_transform.observe(post)
        if self.post_shafts:
            self.post_shafts.observe(post)
        if self.post_cracker:
            self.post_cracker.observe(post)

    def observe_optics(self, post):
        data, seconds = post.get("optics"), post["seconds"]
        if not isinstance(data, dict):
            return
        window = next((name for name, lower, upper in (("opening", .25, 4), ("around58", 55, 59), ("around83", 80, 85))
                       if lower <= seconds <= upper), None)
        if window is None:
            return
        rows = self.optical_readback.setdefault(window, [])
        if len(rows) >= 6:
            return
        row = {"seconds": round(seconds, 6), "frame": post["frame"]}
        for key in ("outputTracks", *DONOR_EFFECT_OUTPUTS):
            if type(data.get(key)) is int and 0 <= data[key] <= 512:
                row[key] = data[key]
        for key in ("postComponentEnabled", "depthOfFieldEnabled", "bloomEnabled", "useCameraFov"):
            if type(data.get(key)) is bool:
                row[key] = data[key]
        for key in ("focusDistance", "aperture", "focalLength", "bloomIntensity", "bloomThreshold"):
            value = data.get(key)
            if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100000:
                row[key] = round(value, 6)
        rows.append(row)

    def observe(self, sample, wall):
        scene = sample.get("scene")
        if scene in RETURN_SCENES and self.last is not None:
            self.returned = True
            self.phase = "native-end"
            require(self.terminal is not None, "The client returned without the original audio finish signal.")
            self.finished = True
            self.phase = "native-return"
            return
        if scene not in LIVE_SCENES:
            return
        rig = stage_rig_receipt(sample.get("stageRig"), pedestrian_mall=self.target.get("verifyPedestrianMall") is True)
        if rig is not None and (self.stage_rig is None or rig["verified"] or not self.stage_rig["verified"]):
            self.stage_rig = rig
        if sample.get("musicFinished") is True:
            if self.terminal is None:
                self.observe_finish(sample)
            return
        if self.terminal is not None:
            self.phase = "native-return"
            return
        if self.phase == "native-entry":
            self.phase = "native-content"
        if sample.get("timeline") is None or sample.get("musicPlaying") is not True or sample.get("musicPaused"):
            return
        require(all(sample.get(key) == self.target[key] for key in ("timeline", "stage", "stageModel")),
                "The standalone engine loaded a different native timeline or stage.")
        require(sample.get("stageLoaded") is True, "The selected Unity stage scene is not loaded.")
        if self.target.get("verifyNativeStageIdentity") and not self.native_asset:
            identity = sample.get("nativeIdentity") or {}
            actual = (identity.get("picker"), identity.get("asset"), identity.get("stage"))
            expected = (self.target["selectedPicker"], self.target["asset"], self.target["stageMaster"])
            if actual == expected:
                self.native_asset = dict(verified=True, picker=actual[0], asset=actual[1], stage=actual[2])
        actor = (self.target["member"], self.target["suit"])
        for key in ("members", "boundMembers"):
            require({(item["memberId"], item["suitId"]) for item in sample.get(key, ())} == {actor},
                    "The standalone engine did not load the registered performer and costume.")
        self.content_verified = True
        if self.phase != "native-end":
            self.phase = "playback"
        self.identity(sample)
        for key in ("seconds", "duration", "musicMs", "frame", "director"):
            val = sample.get(key)
            require(type(val) in (int, float) and math.isfinite(val), "Missing native standalone playback values.")
        require(abs(sample["duration"] - self.target["duration"]) <= .25 and sample["director"] != 0,
                "The registered native director has a different duration.")
        delta = abs(sample["seconds"] - sample["musicMs"] / 1000)
        require(delta <= .25, "The actual standalone music clock diverged from its Unity director.")
        if self.first is None:
            require(0 <= sample["seconds"] <= 10, "The standalone probe missed the beginning of playback.")
            self.first = sample
            self.director = sample["director"]
            self.music_generation = sample["musicGeneration"]
        if self.last is not None:
            require(sample["director"] == self.director and sample["frame"] >= self.last["frame"]
                    and sample["seconds"] >= self.last["seconds"] - .001
                    and sample["musicMs"] >= self.last["musicMs"],
                    "The standalone director, frame sequence or music clock restarted.")
            if (sample["seconds"], sample["musicMs"]) == (self.last["seconds"], self.last["musicMs"]):
                self.duplicate_samples += 1
                self.observe_stage_readback(sample)
                return
            require(0 <= wall - self.last_wall and sample["seconds"] - self.last["seconds"]
                    <= (wall - self.last_wall) * 1.6 + .7, "The standalone director jumped instead of playing.")
        self.max_clock_delta = max(self.max_clock_delta, delta)
        self.last_wall = wall
        self.last = sample
        self.samples += 1
        self.observe_stage_readback(sample)
        if sample["seconds"] >= self.target["duration"] - 1.25:
            self.phase = "native-end"
        if self.stage_transform:
            self.stage_transform.observe(sample)
        if self.stage_shafts:
            self.stage_shafts.observe(sample)
        if self.stage_cracker:
            self.stage_cracker.observe(sample)
        if self.ribbon:
            self.ribbon.observe(sample)
        if self.target.get("verifyCorrectedProp"):
            prop = corrected_prop_witness(sample.get("memberProp"))
            if prop is not None and (self.member_prop is None or
                    (prop["verified"], prop["visibleParts"]) > (self.member_prop["verified"], self.member_prop["visibleParts"])):
                self.member_prop = prop

    def snapshot(self):
        result = {"samples": self.samples, "duplicateClockSamples": self.duplicate_samples,
                  "stageSceneVerified": self.content_verified, "loadedCostumeVerified": self.content_verified,
                  "nativeMusicFinished": self.terminal is not None, "returnedToPicker": self.returned,
                  "naturalFinish": self.finished}
        if self.samples:
            result.update(firstSeconds=round(self.first["seconds"], 3), lastSeconds=round(self.last["seconds"], 3),
                          lastAudioMs=self.last["musicMs"], maxAudioDirectorDeltaMs=round(self.max_clock_delta * 1000))
        if self.terminal is not None:
            result["nativeTerminalAudioMs"] = self.terminal["audioMs"]
            if "directorSeconds" in self.terminal:
                result["nativeTerminalDirectorSeconds"] = self.terminal["directorSeconds"]
        if self.stage_transform:
            result["nativeStageTransform"] = self.stage_transform.metrics()
        if self.stage_shafts:
            result["nativeStageShafts"] = self.stage_shafts.metrics()
        if self.stage_cracker:
            result["nativeStageCracker"] = self.stage_cracker.metrics()
        if self.render_hook_armed:
            post = {"captureSource": "original-main-camera-post-render", "readback": self.stage_readback}
            after = {}
            for name, witness in (("nativeStageTransform", self.post_transform), ("nativeStageShafts", self.post_shafts),
                                  ("nativeStageCracker", self.post_cracker)):
                if witness:
                    after[name] = witness.metrics()
            post["effects"] = after
            post["verified"] = bool(after) and all(witness["verified"] for witness in after.values())
            result["nativeStageTimingProbe"] = post
            if post["verified"]:
                result["nativeStagePreRenderEffects"] = {key: result[key] for key in after}
                result.update(after)
        if self.target.get("verifyCorrectedProp"):
            result["nativeMemberProp"] = self.member_prop or {"verified": False}
        if self.target.get("verifyNativeStageIdentity"):
            result["nativeSelectedAssetIdentity"] = self.native_asset or {"verified": False}
            result["nativeStageRig"] = self.stage_rig or {"verified": False}
        if self.target.get("verifyDetachedDonorPost"):
            all_rows = [row for window in self.optical_readback.values() for row in window]
            checked = self.optical_readback.keys() == {"opening", "around58", "around83"} and all(
                row.get("outputTracks", 0) > 0 and all(row.get(key) == 0 for key in DONOR_EFFECT_OUTPUTS) for row in all_rows)
            result["nativeCameraOptics"] = {"verifiedDetachedDonorEffects": checked,
                                             "captureSource": "original-main-camera-post-render", "windows": self.optical_readback}
        if self.ribbon:
            result["nativeMemberRibbon"] = self.ribbon.metrics()
        if self.knee_readback:
            result["nativeKneeSamples"] = {"captureSource": "original-main-camera-post-render",
                                           "samples": self.knee_readback}
        if self.target.get("verifyStandingMicHidden"):
            rows = self.standing_mic_readback
            verified = len(rows) >= 3 and rows[0]["seconds"] < 5 and rows[-1]["seconds"] > 75 and not self.standing_mic_draws
            result["nativeStandingMicrophone"] = {"verified": verified, "samples": len(rows),
                                                  "renderableFrames": self.standing_mic_draws, "evidence": rows[:3] + rows[-3:]}
        if self.target.get("verifyStageBackdrop"):
            rows = self.backdrop_readback
            visible = [row for row in rows if row["active"] and row["rendererEnabled"] and row["visible"]]
            verified = (bool(visible) and all(row["materialIdentity"] and row["textureIdentity"] and
                        row["textureSizeMatches"] and row["donorBoardsInactive"] and
                        not row["maskEnabled"] for row in rows))
            result["nativeStageBackdrop"] = {"verified": verified, "samples": len(rows),
                                             "visibleFrames": len(visible), "firstVisible": visible[0] if visible else None}
        if self.target.get("verifyPedestrianMall"):
            rows = self.pedestrian_mall_readback
            visible = {part: sum(row["objects"][part]["visible"] for row in rows) for part in PEDESTRIAN_MALL_OBJECTS}
            verified = (len(rows) >= 3 and rows[0]["seconds"] < 5 and rows[-1]["seconds"] > 75
                        and visible["floor"] > 0 and visible["buildings"] > 0
                        and all(row["donorBoardsInactive"] and
                                all(item["sourceGeometry"] and item["active"] and item["enabled"]
                                    for item in row["objects"].values()) for row in rows))
            result["nativePedestrianMall"] = {"verified": verified, "samples": len(rows), "visibleFrames": visible,
                                             "firstSample": rows[0] if rows else None}
        if self.target.get("verifyPedestrianMallActorLighting"):
            rows = self.member_lighting_readback
            directional = self.target.get("directionalMemberShader")
            opening = [row for row in rows if .75 <= row["seconds"] <= (3.4 if directional else 2.6)]
            late = [row for row in rows if 78 <= row["seconds"] <= 83.2]
            verified = bool(any(row["bodyMaterials"] for row in opening) and any(row["bodyMaterials"] for row in late)
                            and all(item["matchesSource"] for row in rows for item in row["bodyMaterials"]))
            lighting = {"verified": verified, "captureSource": "original-main-camera-post-render",
                        "ambientAlphaExpected": 0., "tintExpected": PEDESTRIAN_MALL_ACTOR_TINT, "samples": rows}
            if directional:
                reference = [row for row in rows if 41 <= row["seconds"] <= 44.8]
                exact = all(item["shader"] == directional and item["shaderSupported"]
                            for row in rows for role in ("bodyMaterials", "headMaterials") for item in row[role])
                opening_roles = {role for row in opening for role in ("bodyMaterials", "headMaterials") if row[role]}
                reference_roles = {role for row in reference + late
                                   for role in ("bodyMaterials", "headMaterials") if row[role]}
                lighting["expectedDirectionalShader"] = directional
                lighting["directionalShaderVerified"] = (exact and opening_roles == reference_roles ==
                                                         {"bodyMaterials", "headMaterials"})
            result["nativeMemberLighting"] = lighting
        return result

    def metrics(self):
        require(self.finished and self.samples >= 30 and self.first["frame"] < self.last["frame"]
                and self.last["musicMs"] > self.first["musicMs"],
                "The standalone process did not complete measured playback.")
        return self.snapshot()


def require_standalone(context):
    require(context["package"] == PACKAGE, "The QA process is not the standalone Global SIFAS package.")
    pid = context["identity"]["pid"]
    require(type(pid) is int and pid > 0, "No standalone process was witnessed.")
    sh = context["sh"]
    require(sh("pm path " + PACKAGE).startswith("package:") and
            "package:" not in sh("pm path com.tagundo.elichika 2>/dev/null || true") and
            not sh("pidof com.tagundo.elichika com.tagundo.elichika:mv_preview 2>/dev/null || true").strip(),
            "The dedicated standalone Android device contains an Elichika app or worker.")
    command = sh(f"tr '\\000' '\\n' < /proc/{pid}/cmdline").splitlines()
    require(command and command[0] == PACKAGE,
            "Unity belongs to the wrong Android process.")
    maps = sh(f"grep -E 'r.xp .*lib(unity|il2cpp)\\.so$' /proc/{pid}/maps")
    require("libunity.so" in maps and "libil2cpp.so" in maps and "com.tagundo.elichika" not in maps,
            "The standalone Android PID did not load the original Unity and IL2CPP libraries.")


def run_registered(context):
    result = context["result"]
    out = Path(os.environ["REGISTERED_STANDALONE_METRICS"])
    proof = {"schema": "elichika.registered-standalone-mv/1", "status": "failed", "phase": "catalog"}
    observe_depth = os.getenv("REGISTERED_STANDALONE_OBSERVE_DEPTH") == "1"
    if observe_depth:
        proof["cameraDepthProbe"] = {"sampling": "unity-main-thread-rpc", "early": [], "around46s": [], "around48s": []}
    playback = None
    entry = EntryObservation()
    marker = context.get("entry_marker") or {}
    try:
        target = target_from_fixture(Path(os.environ["REGISTERED_STANDALONE_FIXTURE"]))
        require(result.get("target_live") == target["live"] and not result.get("fallback_from"),
                "Standalone navigation did not target the registered live.")
        selection = result.get("mv_selection", {})
        require(selection.get("music", {}).get("verified") is True
                and selection.get("deck", {}).get("verified") is True
                and selection.get("deck", {}).get("originalDeck") is True,
                "The native song, deck and Original tab were not independently verified.")
        proof["phase"] = "process"
        require_standalone(context)
        proof.update(package=PACKAGE, liveId=target["live"], assetId=target["asset"], originalDeckVerified=True,
                     standaloneProcessVerified=True)
        if target.get("chartlessNormalDifficultyIds"):
            proof["nativeChartlessNormalDifficultyIds"] = target["chartlessNormalDifficultyIds"]
        if target.get("pickerSlots") is not None:
            deck_picker = result.get("registered_deck") or {}
            selected = deck_picker.get("nativeSelectedStage")
            require(deck_picker.get("nativePickerVerified") is True and
                    any(stage == selected and asset == target["asset"] for stage, _, asset in target["pickerSlots"]),
                    "The native stage selection does not resolve to the registered standalone asset.")
            proof["nativeCatalogPickerSlots"] = [dict(stageId=stage, position=position, assetId=asset)
                                                for stage, position, asset in target["pickerSlots"]]
            proof["nativeSelectedPickerStage"] = selected
            proof["nativeCatalogStageMasterId"] = target["stageMaster"]
            target["selectedPicker"] = selected
        playback = Playback(target)
        started = time.monotonic()
        entry_deadline = started + ENTRY_WAIT_SECONDS
        deadline = entry_deadline + target["duration"] + 30
        context["lifetime"]("registered-start")
        while not playback.finished and time.monotonic() < deadline:
            proof["phase"] = playback.phase
            observing_entry = playback.phase in {"native-entry", "native-content"}
            if observing_entry and time.monotonic() >= entry_deadline:
                proof["entryDeadlineExpired"] = True
                break
            sample = context["rpc"](lambda: context["agent"]().exports_sync.registeredmv(
                target["stageTransform"], observe_depth, playback.stage_shafts is not None,
                playback.stage_cracker is not None, target.get("verifyCorrectedProp") is True,
                observing_entry, proof.get("nativeSelectedPickerStage"), playback.ribbon is not None,
                target.get("verifyNativeStageIdentity") is True, target.get("verifyDetachedDonorPost") is True,
                target.get("verifyStandingMicHidden") is True, target.get("verifyStageBackdrop") is True,
                target.get("verifyPedestrianMall") is True, target.get("verifyPedestrianMallActorLighting") is True,
                target["suit"], target.get("directionalMemberShader")), timeout=8)
            if observing_entry:
                entry.observe(sample.get("scene"), sample.get("entry"))
            playback.observe(sample, time.monotonic())
            if observe_depth and "cameraDepth" in sample:
                seconds = sample["seconds"]
                window = "early" if seconds <= 5 else "around46s" if seconds < 48 else "around48s"
                rows = proof["cameraDepthProbe"][window]
                if len(rows) < 6 and (not rows or rows[-1]["frame"] != sample["frame"]):
                    rows.append({"seconds": round(seconds, 4), "frame": sample["frame"],
                                 "cameraDepth": sample["cameraDepth"]})
            if not playback.finished:
                time.sleep(.12 if playback.phase in {"native-end", "native-return"} else .4)
        proof["phase"] = playback.phase
        proof["deadlineExpired"] = not playback.finished and time.monotonic() >= deadline
        context["lifetime"]("registered-finish")
        require_standalone(context)
        proof.update(playback.metrics())
        if target.get("verifyNativeStageIdentity"):
            proof["phase"] = "stage-identity"
            require(playback.native_asset is not None and proof["nativeStageRig"]["verified"],
                    "The original client did not establish the registered stage asset and its active native rig.")
        if target.get("verifyCorrectedProp"):
            proof["phase"] = "member-prop"
            require(proof["nativeMemberProp"]["verified"], "The original client did not render the complete LeftHand prop.")
        if playback.stage_transform:
            proof["phase"] = "stage-transform"
            require(proof["nativeStageTransform"]["verified"], "The native stage transform did not follow both source holds.")
        if playback.stage_shafts:
            proof["phase"] = "stage-shafts"
            require(proof["nativeStageShafts"]["verified"], "The native source shaft renderers did not follow their registered cue.")
        if playback.stage_cracker:
            proof["phase"] = "stage-cracker"
            require(proof["nativeStageCracker"]["verified"], "The native particle clock or source textures did not match both cues.")
        if target.get("verifyDetachedDonorPost"):
            proof["phase"] = "camera-optics"
            require(proof["nativeCameraOptics"]["verifiedDetachedDonorEffects"],
                    "The actual native Timeline did not prove removal of the inherited donor effect outputs.")
        if target.get("verifyStandingMicHidden"):
            proof["phase"] = "standing-microphone"
            require(proof["nativeStandingMicrophone"]["verified"], "The native stage microphone could still render.")
        if target.get("verifyStageBackdrop"):
            proof["phase"] = "stage-backdrop"
            require(proof["nativeStageBackdrop"]["verified"], "The native stage did not render the revised backdrop.")
        if target.get("verifyPedestrianMall"):
            proof["phase"] = "pedestrian-mall"
            require(proof["nativePedestrianMall"]["verified"], "The selected native stage did not render the actual Pedestrian Mall.")
            require(len(playback.knee_readback) >= 3 and proof["nativeMemberRibbon"]["verified"],
                    "The native Pedestrian Mall playback did not establish the existing body and ribbon motion.")
        if target.get("verifyPedestrianMallActorLighting"):
            proof["phase"] = "member-lighting"
            require(proof["nativeMemberLighting"]["verified"], "The visible Nico body did not receive the source ambient lighting.")
            if target.get("directionalMemberShader"):
                require(proof["nativeMemberLighting"]["directionalShaderVerified"],
                        "The visible original Nico body and head did not render with the directional shader.")
        proof.update(status="verified", phase="finished")
        result["status"] = VERIFIED
    except (AssertionError, RuntimeError, ValueError, OSError, KeyError) as error:
        if playback is not None and proof["phase"] not in {"stage-identity", "member-prop", "stage-transform", "stage-shafts", "stage-cracker",
                                                          "camera-optics", "standing-microphone", "stage-backdrop", "pedestrian-mall",
                                                          "member-lighting"}:
            proof["phase"] = playback.phase
        proof.update(failureType=type(error).__name__)
        sites = {"run_registered", "metrics", "observe", "observe_finish", "identity", "require_standalone"}
        trace = (frame.name for frame in reversed(extract_tb(error.__traceback__))
                 if Path(frame.filename).name == "registered_replay.py" and frame.name in sites)
        proof["failureSite"] = next(trace, None)
        result["status"] = "REGISTERED_STANDALONE_FAILED"
    finally:
        if playback is not None:
            proof.update(playback.snapshot())
        if marker:
            proof["nativeEntryObservation"] = entry.receipt()
            proof["nativeEntryHTTP"] = http_receipt(marker.get("path"), marker.get("offset"))
            proof["nativeEntryErrors"] = owned_native_errors(context["sh"], context["identity"].get("pid"), marker.get("deviceEpoch"))
        if "native_asset_catalog" in result:
            proof["nativeAssetCatalog"] = result["native_asset_catalog"]
        if context.get("exception_watch_attempted"):
            try:
                observed = context["rpc"](lambda: context["agent"]().exports_sync.registeredexceptiontrace(), timeout=6)
                proof["nativeEntryExceptionTrace"] = hook_exception_receipt(observed)
            except Exception:
                proof["nativeEntryExceptionTrace"] = {}
        try:
            if playback and playback.render_hook_armed:
                try:
                    context["rpc"](lambda: context["agent"]().exports_sync.registeredstoprender(), timeout=6)
                except Exception:
                    pass
            context["release_observers"]()
        finally:
            with out.open("x", encoding="utf-8") as stream:
                json.dump(proof, stream, indent=2, allow_nan=False)
                stream.write("\n")
            context["save"]()
    return result
