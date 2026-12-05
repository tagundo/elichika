"""Prove that a registered MV plays through inside the standalone GL client."""

from contextlib import closing
import json
import math
import os
from pathlib import Path
import sqlite3
import time


PACKAGE = "com.klab.lovelive.allstars.global"
LIVE_SCENES = {"LiveMv", "LiveMvCore"}
RETURN_SCENES = {"LiveMvDeckSelect", "LiveMusicSelect"}
VERIFIED = "REGISTERED_STANDALONE_VERIFIED"
SIFAC_STAGE_BINDING = "/EntryPoint/Live/Stages/MainStage/bg0006_01_mdl/ElichikaStageRig"
SIFAC_SHAFT_COUNT = 9
SIFAC_SHAFT_CUE = 48.0
SIFAC_SHAFT_WINDOWS = (("before", 45.7, 47.0), ("after", 48.16, 50.35))
SIFAC_STAGE_WINDOWS = (
    ("beforeFirstHold", 0.25, 2.31, 0.0),
    ("afterFirstHold", 2.56, 5.0, 4.237485885620117),
    ("beforeSecondHold", 45.7, 47.87, 4.237485885620117),
    ("afterSecondHold", 48.16, 50.35, 0.0),
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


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
    return {"live": live, "asset": asset, "timeline": timeline[0][1], "stage": scene[0], "stageModel": scene[1],
            "member": manifest["memberId"], "suit": manifest["suitId"], "duration": manifest["durationSeconds"],
            "stageTransform": stage_transform, "shaftActivationBindings": shafts}


def original_tab(mv, live):
    tabs = [tab for group in mv.get("deckTabGroups", ()) for tab in group.get("tabs", ())
            if tab.get("deckType") == 1 and tab.get("liveMasterId") == live]
    if len(tabs) != 1:
        return None, None
    tab = tabs[0]
    toggle = tab.get("toggle") or {}
    if toggle.get("isOn") is True:
        return True, None
    point = tab.get("target") or {}
    if point.get("visible") is True and (point.get("hit") or {}).get("hittable") is True:
        return False, point.get("path")
    return None, None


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
        self.stage_transform = StageTransformWitness() if target.get("stageTransform") else None
        shafts = target.get("shaftActivationBindings", 0)
        self.stage_shafts = StageShaftWitness(shafts) if shafts else None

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
                return
            require(0 <= wall - self.last_wall and sample["seconds"] - self.last["seconds"]
                    <= (wall - self.last_wall) * 1.6 + .7, "The standalone director jumped instead of playing.")
        self.max_clock_delta = max(self.max_clock_delta, delta)
        self.last_wall = wall
        self.last = sample
        self.samples += 1
        if sample["seconds"] >= self.target["duration"] - 1.25:
            self.phase = "native-end"
        if self.stage_transform:
            self.stage_transform.observe(sample)
        if self.stage_shafts:
            self.stage_shafts.observe(sample)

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
        playback = Playback(target)
        deadline = time.monotonic() + target["duration"] + 75
        context["lifetime"]("registered-start")
        while not playback.finished and time.monotonic() < deadline:
            proof["phase"] = playback.phase
            sample = context["rpc"](lambda: context["agent"]().exports_sync.registeredmv(
                target["stageTransform"], observe_depth, playback.stage_shafts is not None), timeout=8)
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
        context["lifetime"]("registered-finish")
        require_standalone(context)
        proof.update(playback.metrics())
        if playback.stage_transform:
            proof["phase"] = "stage-transform"
            require(proof["nativeStageTransform"]["verified"], "The native stage transform did not follow both source holds.")
        if playback.stage_shafts:
            proof["phase"] = "stage-shafts"
            require(proof["nativeStageShafts"]["verified"], "The native source shaft renderers did not follow their registered cue.")
        proof.update(status="verified", phase="finished")
        result["status"] = VERIFIED
    except (AssertionError, RuntimeError, ValueError, OSError, KeyError) as error:
        if playback is not None and proof["phase"] not in {"stage-transform", "stage-shafts"}:
            proof["phase"] = playback.phase
        proof.update(failureType=type(error).__name__)
        result["status"] = "REGISTERED_STANDALONE_FAILED"
    finally:
        if playback is not None:
            proof.update(playback.snapshot())
        try:
            context["release_observers"]()
        finally:
            with out.open("x", encoding="utf-8") as stream:
                json.dump(proof, stream, indent=2, allow_nan=False)
                stream.write("\n")
            context["save"]()
    return result
