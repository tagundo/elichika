"""Member-lighting MV QA inside the standalone GL client (QA only, installed into a disposable toolkit copy).

Derived from .github/qa/same-member/same_member_watch.py. Additions for the stage performer lighting check:
- at the LiveMv scene and after the MV plays, the MV adapter's status is read (amv_game_get_status). If its hooks
  are not installed, amv_game_try_bind_loaded is run once, the data-only bind the in-game "Export MP4" panel runs
  first (android_mv_export_jni.cpp nativeQuery). Nothing else is called in the client.
- each performer's materials are read twice while playing: material name, shader name, queue and keywords.
- screenshots every 4 s of play, each with the director time; the SIFAS-MV log lines are kept.

prepare_lighting.py appends an override to the toolkit's registered_replay module:
- scenario_tab() replaces registered_replay._original_tab, so the existing verified deck-tab tap
  selects the scenario's deck tab (1 = Original, 2 = Custom) instead of always the Original tab.
- run_same_member() replaces registered_replay.run_registered. It runs right after the ordinary
  Play tap and only watches: scene, loading flags, the director and music clocks, the members the
  director bound, per-member material instance IDs, managed exception constructors, screenshots,
  the device log and the server's request log. It taps nothing except a confirmation popup, at most
  three times, the way a player would.
"""

from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time

PACKAGE = "com.klab.lovelive.allstars.global"
LIVE_SCENES = {"LiveMv", "LiveMvCore"}
RETURN_SCENES = {"LiveMvDeckSelect", "LiveMusicSelect", "Home"}
LOAD_TIMEOUT_SECONDS = int(os.getenv("SAME_MEMBER_LOAD_TIMEOUT", "180"))
PLAY_AFTER_LOAD_SECONDS = int(os.getenv("SAME_MEMBER_PLAY_SECONDS", "32"))
LIGHTING_SHOTS = (4, 8, 12, 16, 20, 24, 28)
LIGHTING_READS = (6, 26)
SCREEN_EVERY_SECONDS = 15
TREE_EVERY_SECONDS = 10
VERIFIED = "REGISTERED_STANDALONE_VERIFIED"
LOG_TAGS = {"Unity", "IL2CPP", "il2cpp", "SIFAS-Material", "SIFAS-MV", "SIFAS-FoV", "SIFAS-FOV", "AndroidRuntime",
            "DEBUG", "libc", "CRIWARE", "CRIW", "FovMod", "crash_dump64", "tombstoned", "lowmemorykiller", "lmkd"}
EPOCH_LINE = re.compile(r"^\s*(\d+\.\d+)\s+(\d+)\s+(\d+)\s+([VDIWEFS])\s+(.*?)\s*:\s?(.*)$")
GIN_LINE = re.compile(r'^\[GIN\].*?\|\s*(\d{3})\s*\|.*?\|\s*(GET|HEAD|POST|PUT)\s+"([^"\r\n]+)"\s*$')
SERVER_NOTE = re.compile(r"mv deck|liveMv|live_mv|getPackUrl|panic|error|Error|ERROR|warn|WARN")


def scenario():
    return json.loads(os.environ["SAME_MEMBER_SCENARIO"])


def lighting_pins():
    """{"status": {offset, bytes}, "bind": {offset, bytes}} of the installed client's libfovmod.so."""
    return json.loads(os.environ["MEMBER_LIGHTING_PINS"])


def lighting_lines(lines):
    return [line for line in lines if (EPOCH_LINE.match(line) or [None] * 5)[4] == "SIFAS-MV"
            or "performer lighting" in line or "performer shaders" in line]


def out_dir():
    path = Path(os.environ["SAME_MEMBER_OUT"])
    path.mkdir(parents=True, exist_ok=True)
    return path


def write(name, value):
    (out_dir() / name).write_text(json.dumps(value, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def _int(value):
    return int(value) if type(value) in (int, float) and float(value).is_integer() else None


def scenario_tab(mv, live):
    """Replacement for registered_replay._original_tab: the one tab of the scenario's deck type."""
    wanted = int(scenario()["deckType"])
    found = [tab for group in mv.get("deckTabGroups", ()) for tab in group.get("tabs", ())
             if tab.get("deckType") == wanted and tab.get("liveMasterId") == live]
    return found[0] if len(found) == 1 else None


def deck_cells(mv):
    """Every active deck cell by formation position; repeated members are kept as they are."""
    cells = {}
    for cell in (mv or {}).get("deckCells") or ():
        if cell.get("active") is not True:
            continue
        position = _int(cell.get("formationPosition"))
        if position is None:
            continue
        cells.setdefault(str(position), []).append({
            "memberId": _int(cell.get("memberId")), "suitId": _int(cell.get("suitId")),
            "voClass": str(cell.get("voClass") or "").rsplit(".", 1)[-1]})
    return cells


def deck_matches(cells, expected):
    """expected = {"1": [member, suit], ...}. Every expected slot shows exactly that member and suit."""
    if not expected or set(cells) != set(expected):
        return False
    return all(len(cells[pos]) == 1 and [cells[pos][0]["memberId"], cells[pos][0]["suitId"]] == list(value)
               for pos, value in expected.items())


def bound_matches(members, expected):
    """The director's own member VOs (formation position, member, suit) equal the expected deck."""
    if not expected or not isinstance(members, list):
        return False
    actual = {}
    for member in members:
        position = _int((member or {}).get("formationPosition"))
        if position is None or str(position) in actual:
            return False
        actual[str(position)] = [_int(member.get("memberId")), _int(member.get("suitId"))]
    return actual == {pos: list(value) for pos, value in expected.items()}


def shared_materials(snapshot):
    """Material instance IDs that appear under more than one member root."""
    owners = {}
    for member in (snapshot or {}).get("members") or ():
        for material in set(member.get("materials") or ()):
            owners.setdefault(material, set()).add(member.get("slot"))
    return sorted(str(material) for material, slots in owners.items() if len(slots) > 1)


def texts(tree, limit=60):
    out = []
    for node in (tree or {}).get("nodes") or ():
        value = str(node.get("text") or "").strip()
        if value and node.get("visible") and node.get("active") and value[:80] not in out:
            out.append(value[:80])
    return out[:limit]


def popup_nodes(tree):
    """Visible nodes under a popup or dialog view (the rule of registered_replay.deck_popup_controls)."""
    found = []
    for node in (tree or {}).get("nodes") or ():
        parts = str(node.get("path") or "").casefold().split("/")
        if (node.get("visible") is True and "playbutton" not in parts
                and any(part.endswith(("popup", "popupview", "dialog", "dialogview")) for part in parts[:-1])):
            found.append(node)
    return found


class Recorder:
    def __init__(self, context):
        self.context = context
        self.record = {"schema": "elichika.same-member-mv/1", "status": "RUNNING", "steps": []}
        self.started = time.monotonic()

    def t(self):
        return round(time.monotonic() - self.started, 1)

    def step(self, name, **values):
        self.record["steps"].append(dict(values, step=name, t=self.t()))

    def shot(self, label):
        device = self.context.get("device")
        if device is None:
            return None
        try:
            image = device.adb("exec-out", "screencap", "-p", raw=True, timeout=20)
        except Exception as error:
            self.record.setdefault("screenshotErrors", []).append(f"{label}: {type(error).__name__}")
            return None
        if not (isinstance(image, bytes) and image.startswith(b"\x89PNG\r\n\x1a\n")):
            self.record.setdefault("screenshotErrors", []).append(f"{label}: not a PNG")
            return None
        shots = self.record.setdefault("screenshots", [])
        name = f"shot-{len(shots):02d}-{label}.png"
        (out_dir() / name).write_bytes(image)
        shots.append({"file": name, "label": label, "t": self.t(), "sha256": sha256(image).hexdigest()})
        return name

    def call(self, label, function, timeout):
        try:
            return self.context["rpc"](function, timeout=timeout)
        except Exception as error:
            errors = self.record.setdefault("rpcErrors", [])
            if len(errors) < 80:
                errors.append({"t": self.t(), "call": label, "error": type(error).__name__, "message": str(error)[:200]})
            return None


def _pids(sh):
    try:
        text = sh(f"pidof {PACKAGE}", timeout=6)
    except Exception:
        return set()
    return {int(value) for value in str(text).split() if value.isdigit()}


def collect_server(recorder, marker):
    path, offset = (marker or {}).get("path"), (marker or {}).get("offset")
    if path is None or type(offset) is not int:
        recorder.record["serverLog"] = {"available": False}
        return
    try:
        with Path(path).open("rb") as log:
            log.seek(offset)
            data = log.read(32 << 20)
    except OSError as error:
        recorder.record["serverLog"] = {"available": False, "error": type(error).__name__}
        return
    lines, counts, failures = [], Counter(), []
    for raw in data.decode("utf-8", "replace").splitlines():
        match = GIN_LINE.match(raw)
        if match:
            status, method, target = match.groups()
            route = target.split("?", 1)[0]
            bucket = route if not route.startswith("/static") else "/" + route.split("/", 2)[1]
            counts[f"{method} {bucket} {status}"] += 1
            if not route.startswith("/static") or not 200 <= int(status) < 300:
                lines.append(raw[:400])
            if int(status) >= 400:
                failures.append(raw[:400])
        elif SERVER_NOTE.search(raw):
            lines.append(raw[:400])
    (out_dir() / "server-after-play.log").write_text("\n".join(lines[:8000]) + "\n", encoding="utf-8")
    recorder.record["serverLog"] = {"available": True, "bytes": len(data), "requests": dict(counts),
                                    "failedRequests": failures[:60], "noteLines": len(lines)}


def collect_logcat(recorder, sh, pids, play_epoch):
    try:
        text = sh("logcat -d -v epoch -b main,system,crash", timeout=90)
    except Exception as error:
        recorder.record["logcat"] = {"error": type(error).__name__}
        return
    text = str(text)
    owned, highlights, tags = [], [], Counter()
    for line in text.splitlines():
        match = EPOCH_LINE.match(line)
        if not match:
            continue
        stamp, pid, _, level, tag, body = match.groups()
        mine = int(pid) in pids
        if not (mine or tag in LOG_TAGS or PACKAGE in body):
            continue
        owned.append(line)
        tags[tag] += 1
        if (tag in LOG_TAGS or "Exception" in body or "exception" in body or "ANR" in body
                or (mine and level in "EF")):
            highlights.append(line)
    (out_dir() / "logcat-ring-game.txt").write_text("\n".join(owned[-80000:]) + "\n", encoding="utf-8")
    (out_dir() / "logcat-ring-highlights.txt").write_text("\n".join(highlights[-20000:]) + "\n", encoding="utf-8")
    after = [line for line in highlights if (EPOCH_LINE.match(line) and play_epoch is not None
                                             and float(EPOCH_LINE.match(line).group(1)) >= play_epoch)]
    recorder.record["logcat"] = {
        "ringBytes": len(text), "gameLines": len(owned), "highlightLines": len(highlights), "tags": dict(tags.most_common(40)),
        "materialLines": [line for line in highlights if "SIFAS-Material" in line][-120:],
        "fovLines": [line for line in highlights if "SIFAS-FoV" in line or "SIFAS-FOV" in line][-40:],
        "lightingLines": lighting_lines(owned)[-400:],
        "afterPlayHighlights": after[-300:]}


def run_same_member(context):
    plan = scenario()
    pins = lighting_pins()
    recorder = Recorder(context)
    record = recorder.record
    result = context["result"]
    expected = plan.get("expectedDeck")
    record.update(scenario=plan["name"], liveId=plan["liveId"], deckType=plan["deckType"], expectedDeck=expected,
                  loadTimeoutSeconds=LOAD_TIMEOUT_SECONDS, playAfterLoadSeconds=PLAY_AFTER_LOAD_SECONDS)
    sh, agent = context["sh"], context["agent"]
    marker = context.get("entry_marker") or {}
    play_epoch = marker.get("deviceEpoch")
    record["marker"] = {"deviceEpoch": play_epoch, "serverOffset": marker.get("offset")}
    deck_tree = context.get("deck_tree") or {}
    deck_mv = (deck_tree.get("features") or {}).get("mv") or {}
    cells = deck_cells(deck_mv)
    record["deckAtPlay"] = {"scene": (deck_tree.get("screen") or {}).get("scene"),
                            "liveMasterId": deck_mv.get("liveMasterId"), "cells": cells,
                            "standingMemberNum": deck_mv.get("standingMemberNum"),
                            "tabs": [{"deckType": tab.get("deckType"), "index": tab.get("index"),
                                      "isOn": (tab.get("toggle") or {}).get("isOn")}
                                     for group in deck_mv.get("deckTabGroups") or () for tab in group.get("tabs") or ()
                                     if tab.get("liveMasterId") == plan["liveId"]],
                            "matchesExpected": deck_matches(cells, expected) if expected else None}
    record["deckSelection"] = result.get("registered_deck")
    pids = _pids(sh) | ({context["identity"]["pid"]} if type((context.get("identity") or {}).get("pid")) is int else set())
    record["pids"] = sorted(pids)
    samples, scenes = [], []
    first_live = loaded = None
    first_clock = None
    last_screen = last_tree = -1e9
    popup_taps = 0
    snapshots_taken = set()
    outcome = None
    recorder.shot("after-play")
    try:
        while True:
            elapsed = time.monotonic() - recorder.started
            sample = recorder.call("registeredmv", lambda: agent().exports_sync.registeredmv(
                False, False, False, False, False, True, None, False, False, False, False, False, False, False,
                None, None), timeout=10)
            if sample is None:
                if not _pids(sh):
                    outcome = "PROCESS_DIED"
                    recorder.step("process-died")
                    break
                if elapsed >= LOAD_TIMEOUT_SECONDS and loaded is None:
                    outcome = "LOAD_TIMEOUT"
                    break
                time.sleep(2)
                continue
            scene = sample.get("scene")
            if not scenes or scenes[-1]["scene"] != scene:
                scenes.append({"scene": scene, "t": round(elapsed, 1)})
                recorder.step("scene", scene=scene)
            entry = sample.get("entry") or {}
            row = {"t": round(elapsed, 1), "scene": scene}
            for key in ("seconds", "frame", "musicMs", "musicLengthMs", "musicPlaying", "musicPaused", "musicFinished",
                        "timeline", "stage", "stageLoaded", "duration"):
                if key in sample:
                    row[key] = sample[key]
            for key in ("loadingBusy", "loadingShown", "loadingGuardActive", "loadingPanelActive", "liveMvSceneLoaded",
                        "liveMvCoreSceneLoaded", "stateHasPlayNonce", "assetStatePresent"):
                if key in entry:
                    row[key] = entry[key]
            if "boundMembers" in sample:
                row["boundMembers"] = len(sample.get("members") or ())
                record["directorMembers"] = sample.get("members")
            samples.append(row)
            seconds = sample.get("seconds")
            if scene in LIVE_SCENES and first_live is None:
                first_live = elapsed
                recorder.step("live-scene")
                recorder.shot("live-scene")
                record.setdefault("lighting", {})["statusAtLiveScene"] = recorder.call(
                    "lightingstatus", lambda: agent().exports_sync.lightingstatus(pins["status"]), timeout=15)
            if type(seconds) in (int, float) and first_clock is None:
                first_clock = (elapsed, seconds)
                recorder.step("director-clock", seconds=seconds)
            if (loaded is None and first_clock is not None and type(seconds) in (int, float)
                    and seconds - first_clock[1] >= 2.0 and (sample.get("musicPlaying") is True
                                                             or (sample.get("musicMs") or 0) > 1000)):
                loaded = elapsed
                record["loadedAfterSeconds"] = round(loaded, 1)
                recorder.step("playing", seconds=seconds, musicMs=sample.get("musicMs"))
                recorder.shot("playing")
            if loaded is None and first_live is not None and scene in RETURN_SCENES:
                outcome = "RETURNED_BEFORE_PLAYBACK"
                recorder.step("returned", scene=scene)
                recorder.shot("returned")
                break
            if loaded is None and elapsed - last_screen >= SCREEN_EVERY_SECONDS:
                last_screen = elapsed
                recorder.shot(f"loading-{int(elapsed):03d}s")
            if loaded is None and elapsed - last_tree >= TREE_EVERY_SECONDS:
                last_tree = elapsed
                tree = recorder.call("snapshot", lambda: agent().exports_sync.snapshot(
                    {"maxNodes": 800, "featureRegion": "GL"}), timeout=12)
                if tree:
                    record.setdefault("loadingTexts", []).append({"t": round(elapsed, 1), "scene": scene,
                                                                  "texts": texts(tree, 40)})
                    popups = popup_nodes(tree)
                    if popups:
                        popup = {"t": round(elapsed, 1), "texts": texts({"nodes": popups}, 16),
                                 "paths": [str(node.get("path"))[:160] for node in popups][:16]}
                        popup["screenshot"] = recorder.shot(f"popup-{int(elapsed):03d}s")
                        if popup_taps < 3 and context.get("confirm_popup") and context["confirm_popup"]({"nodes": popups}):
                            popup_taps += 1
                            popup["confirmed"] = True
                        record.setdefault("popups", []).append(popup)
            if loaded is None and first_live is not None and "membersLoading" not in snapshots_taken and elapsed - first_live >= 20:
                snapshots_taken.add("membersLoading")
                record["materialsWhileLoading"] = recorder.call(
                    "samemembermaterials", lambda: agent().exports_sync.samemembermaterials(), timeout=60)
            if loaded is None and elapsed >= LOAD_TIMEOUT_SECONDS:
                outcome = "LOAD_TIMEOUT"
                recorder.step("load-timeout")
                recorder.shot("timeout")
                if scene in LIVE_SCENES:
                    record["materialsAtTimeout"] = recorder.call(
                        "samemembermaterials", lambda: agent().exports_sync.samemembermaterials(), timeout=60)
                break
            if loaded is not None:
                after = elapsed - loaded
                lighting = record.setdefault("lighting", {})
                if after >= 1 and "statusBeforeArm" not in lighting:
                    before = recorder.call("lightingstatus", lambda: agent().exports_sync.lightingstatus(
                        pins["status"]), timeout=15)
                    lighting["statusBeforeArm"] = before
                    lighting["directorSecondsAtArm"] = seconds
                    if isinstance(before, dict) and before.get("installed") != 1:
                        lighting["arm"] = recorder.call("lightingarm", lambda: agent().exports_sync.lightingarm(
                            pins["bind"]), timeout=15)
                        recorder.step("lighting-armed", result=(lighting["arm"] or {}).get("result"))
                    else:
                        lighting["arm"] = {"skipped": "hooks already installed" if isinstance(before, dict) else
                                           "status unavailable"}
                    lighting["statusAfterArm"] = recorder.call("lightingstatus", lambda: agent().exports_sync.lightingstatus(
                        pins["status"]), timeout=15)
                for mark in LIGHTING_READS:
                    key = f"materials{mark:02d}s"
                    if after >= mark and key not in lighting:
                        lighting[key] = recorder.call("lightingmaterials", lambda: agent().exports_sync.lightingmaterials(),
                                                      timeout=60) or {"error": "unavailable"}
                        if isinstance(lighting[key], dict):
                            lighting[key]["directorSeconds"] = seconds
                for mark in LIGHTING_SHOTS:
                    if after >= mark and f"lit-{mark}s" not in snapshots_taken:
                        snapshots_taken.add(f"lit-{mark}s")
                        name = recorder.shot(f"playing-{mark:02d}s")
                        if name:
                            record["screenshots"][-1]["directorSeconds"] = seconds
                if after >= 3 and "materialsPlaying" not in snapshots_taken:
                    snapshots_taken.add("materialsPlaying")
                    record["materialsPlaying"] = recorder.call(
                        "samemembermaterials", lambda: agent().exports_sync.samemembermaterials(), timeout=60)
                if sample.get("musicFinished") is True or after >= PLAY_AFTER_LOAD_SECONDS:
                    last = [row for row in samples if type(row.get("seconds")) in (int, float)]
                    advanced = len(last) >= 2 and last[-1]["seconds"] > record.get("secondsAtLoad", -1)
                    outcome = "LOADED_AND_PLAYING" if advanced else "LOADED_THEN_STALLED"
                    break
                record.setdefault("secondsAtLoad", seconds)
            time.sleep(1.0)
    finally:
        record["outcome"] = outcome or "WATCH_ERROR"
        record["scenes"] = scenes
        record["samples"] = samples[-600:]
        record["firstLiveSceneAfterSeconds"] = None if first_live is None else round(first_live, 1)
        record["firstClock"] = first_clock
        record["directorMatchesExpected"] = (bound_matches(record.get("directorMembers"), expected)
                                             if expected else None)
        for key in ("materialsPlaying", "materialsAtTimeout", "materialsWhileLoading"):
            if isinstance(record.get(key), dict):
                record[key + "Shared"] = shared_materials(record[key])
        record["exceptions"] = recorder.call("samememberexceptions",
                                             lambda: agent().exports_sync.samememberexceptions(), timeout=20)
        record["keyNotFoundTrace"] = recorder.call("registeredexceptiontrace",
                                                   lambda: agent().exports_sync.registeredexceptiontrace(), timeout=8)
        try:
            record["fovmodStatus"] = str(sh(f"cat /data/user/0/{PACKAGE}/files/fovmod_status.txt 2>&1", timeout=8))[:800]
        except Exception as error:
            record["fovmodStatus"] = type(error).__name__
        collect_logcat(recorder, sh, pids | _pids(sh), play_epoch)
        collect_server(recorder, marker)
        loaded_ok = record["outcome"] == "LOADED_AND_PLAYING"
        record["status"] = "SAME_MEMBER_" + record["outcome"]
        result["status"] = VERIFIED if loaded_ok else "REGISTERED_STANDALONE_FAILED"
        result["sameMember"] = {key: record.get(key) for key in (
            "scenario", "outcome", "loadedAfterSeconds", "firstLiveSceneAfterSeconds", "directorMatchesExpected")}
        result["memberLighting"] = {"lighting": {key: value for key, value in (record.get("lighting") or {}).items()
                                                 if not key.startswith("materials")},
                                    "lightingLines": ((record.get("logcat") or {}).get("lightingLines") or [])[-40:]}
        write("same-member-result.json", record)
        metrics = os.getenv("REGISTERED_STANDALONE_METRICS")
        if metrics:
            try:
                with open(metrics, "x", encoding="utf-8") as stream:
                    json.dump({"schema": "elichika.same-member-mv/1", "status": record["status"],
                               "scenario": plan["name"], "outcome": record["outcome"]}, stream)
            except OSError:
                pass
        try:
            context["release_observers"]()
        finally:
            context["save"]()
    return result
