#!/usr/bin/env python3
"""Report 0540 actor geometry and local/world motion from original Unity."""

import argparse
from itertools import groupby
import json
from pathlib import Path
import re

from editor_transport_qa import Device, ensure, wait_for
from install_mv_song_pack_qa import (
    PACKAGE_SHA, catalog, forwarded, pack_identity, ready_tool, start_install, upload_for_stage, verify_catalog,
)
from replay_registered_mv_qa import (
    CONTENT, COSTUME, REGISTERED_CLOCK, REGISTERED_END, opened_editor,
    verify_stage_cracker, verify_stage_geometry, verify_stage_shafts,
)
from native_member_prop_witness import verify_live_member_prop

ROW = re.compile(
    r"Original member skins deck=(\d+) timeMS=(\d+) actors=(\d+) initialized=(\d+) "
    r"animated=(\d+) skins=(\d+) cameraVisible=(\d+) firstMember=(\d+) "
    r"body=([\d/]+) hair=([\d/]+) face=([\d/]+)"
    r"(?: bodyFlags=([\d/]+) bodyLayer=(-?\d+) cameraMask=(\d+))?"
    r"(?: char=(\d+)/(\d+)/(\d+))?"
    r"(?: rootMM=([\d,-]+) rootQ1e4=([\d,-]+) rootScale1e3=([\d,-]+))?"
    r"(?: (?:parentMM=([\d,-]+) parentQ1e4=([\d,-]+)|parent=none))?"
    r"(?: hipsLocalMM=([\d,-]+) hipsWorldMM=([\d,-]+))?"
    r"(?: hipsQ1e4=([\d,-]+))?"
)
FIELDS = ("deck", "timeMS", "actors", "initialized", "animated", "skins", "cameraVisible", "firstMember")
VECTORS = ("rootMM", "rootQ1e4", "rootScale1e3", "parentMM", "parentQ1e4", "hipsLocalMM", "hipsWorldMM", "hipsQ1e4")


def samples(log):
    unique = {}
    for match in ROW.finditer(log):
        lanes = match.groups()
        metadata = dict(zip(FIELDS, map(int, lanes[:8])))
        for name, value in zip(("body", "hair", "face"), lanes[8:11]):
            values = [int(part) for part in value.split("/")]
            ensure(len(values) == 5, "Unexpected original member skin record shape")
            metadata[name] = dict(zip(("vertices", "indices", "bones", "materials", "cameraVisible"), values))
        flags, layer, mask = lanes[11:14]
        if flags is not None:
            values = [int(part) for part in flags.split("/")]
            ensure(len(values) == 4, "Unexpected original member visibility flags")
            metadata["body"].update(dict(zip(("active", "enabled", "unityVisible", "cameraLayer"), values)))
            metadata["body"].update(layer=int(layer), cameraMask=int(mask))
        if lanes[14] is not None:
            metadata["visibleCharacter"] = dict(zip(("vertices", "indices", "renderers"), map(int, lanes[14:17])))
        for name, value in zip(VECTORS, lanes[17:]):
            if value is not None:
                metadata[name] = [int(part) for part in value.split(",")]
        unique[metadata["timeMS"]] = metadata
    return list(unique.values())


def verify(samples_seen):
    early = next((row for row in samples_seen if row["timeMS"] < 3000), None)
    late = next((row for row in samples_seen if 22000 <= row["timeMS"] < 24000), None)
    ensure(early and late, "Original Unity did not report 0540 skin observations near the start and 22 seconds")
    for row in (early, late):
        ensure(row["deck"] == 1 and row["actors"] == 1 and row["firstMember"] == 9
               and row["animated"] == 1, "The live rig did not instantiate Nico")
        visible = row.get("visibleCharacter", {})
        ensure(row["initialized"] == 1 and visible.get("vertices", 0) >= 6223
               and visible.get("indices", 0) >= 23130 and visible.get("renderers", 0) >= 1,
               "Nico's combined native skin did not become visible on the original Character layer")
        ensure(len(row.get("rootQ1e4", ())) == 4 and len(row.get("hipsLocalMM", ())) == 3
               and len(row.get("hipsWorldMM", ())) == 3, "The live Nico root and hip basis were unavailable")


def full_playthrough(device, worker, stage, evidence):
    def complete():
        log = device.native_mv_log(worker)
        return log if REGISTERED_END.search(log) else None

    log = wait_for("natural completion of the revised 0540 Unity playback", complete, 150, interval=1)
    clocks = [(float(director), int(audio) / 1000)
              for (director, audio), _ in groupby(REGISTERED_CLOCK.findall(log))]
    director, audio, signal = REGISTERED_END.findall(log)[-1]
    evidence.update(clockSamples=len(clocks), finalDirectorSeconds=float(director),
                    finalAudioMilliseconds=int(audio), endSignal=signal)
    ensure(len(clocks) >= 80 and clocks[0][0] <= 2.5 and float(director) >= 110.35 and int(audio) >= 110350,
           "The original Unity clocks did not play the full 0540 span naturally")
    ensure(all(0 < right[0] - left[0] <= 3 and 0 < right[1] - left[1] <= 3
               for left, right in zip(clocks, clocks[1:])), "The full playback clocks were discontinuous")
    evidence["maxAudioDirectorDelta"] = round(max(abs(director - audio) for director, audio in clocks), 3)
    ensure(evidence["maxAudioDirectorDelta"] <= .30, "The Unity director diverged from the 0540 audio clock")
    timeline = "6842da74".encode("ascii").hex()
    ensure(any(int(asset) == 9300001 and key == timeline for asset, key, _ in CONTENT.findall(log)),
           "Unity did not bind the revised 0540 timeline slot")
    observed = next((row for row in samples(log) if 22000 <= row["timeMS"] < 24000), None)
    ensure(observed and len(observed.get("hipsWorldMM", ())) == 3 and len(observed.get("hipsQ1e4", ())) == 4,
           "The revised actor position and orientation were unavailable")
    x, _, z = observed["hipsWorldMM"]
    ensure(-175 <= x <= 175 and -1300 <= z <= -650 and
           observed["rootQ1e4"] == [0, 0, 0, 10000] and observed["rootScale1e3"] == [1000, 1000, 1000],
           "The original actor did not follow the validated stage-aligned path")
    evidence["bodyFollowsStageBasis"] = True
    checks = (
        ("stageGeometry", verify_stage_geometry, {key: stage[key] for key in ("vertices", "draws")}),
        ("stageShafts", verify_stage_shafts, {"start": stage["shaftStart"], "draws": stage["shaftMeshes"]}),
        ("stageCrackers", verify_stage_cracker, {"starts": stage["crackerCueSeconds"]}),
    )
    for name, check, expected in checks:
        try:
            evidence[name] = check(log, expected)
        except RuntimeError as failure:
            evidence.setdefault("witnessFailures", {})[name] = str(failure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--pack-sha256", default=PACKAGE_SHA)
    parser.add_argument("--prop-receipt", type=Path, required=True)
    parser.add_argument("--stage-receipt", type=Path, required=True)
    parser.add_argument("--full-playthrough", action="store_true")
    args = parser.parse_args()
    package = pack_identity(args.pack, args.pack_sha256)
    prop = json.loads(args.prop_receipt.read_text())
    device = Device("adb", args.serial, isolated_editor=True)
    device.run("shell", "pm", "grant", "com.tagundo.elichika", "android.permission.POST_NOTIFICATIONS")
    device.run("shell", "appops", "set", "--uid", "com.tagundo.elichika", "MANAGE_EXTERNAL_STORAGE", "allow")
    stage = "editor"
    worker = None
    evidence = {"packSha256": package["sha256"]}
    with opened_editor(device) as (editor, pid):
        try:
            stage = "install"
            with forwarded(device, 8770) as modtools, forwarded(device, 8772) as admin:
                wait_for("the MV installer", lambda: ready_tool(admin), 120)
                path = upload_for_stage(modtools, args.pack, package)
                start_install(admin, modtools, path, stage_open=True, receipt={})
                verify_catalog(catalog(modtools))
            stage = "original-load"
            editor.click("#mv-import-game")
            for selector, value in (("#mv-game-region", "gl"), ("#mv-game-platform", "android"),
                                    ("#mv-game-song", "93000"), ("#mv-game-variant", "9300001"), ("#mv-game-deck", "1")):
                editor.select(selector, value)
            if not editor.evaluate("document.querySelector('#mv-game-download').checked", read_only=True):
                editor.click("#mv-game-download")
            editor.click("#mv-game-load")

            def frame():
                state = editor.original_status()
                ensure(state["phase"] != "error", "The original engine reported a playback failure")
                return state if state["phase"] == "ready" and all(device.original_engine(pid).values()) else None

            state = wait_for("the registered original Unity frame", frame, 160)
            worker = device.renderer_pid(pid)
            device.require_same_apk_uid(pid, worker)
            ensure(set(COSTUME.findall(device.native_mv_log(worker))) == {("9", "400092002")},
                   "The original engine did not load Nico's registered costume binding")
            stage = "playback"
            if not state["playing"]:
                editor.play_control(False)
            wait_for("actor and hips observation at 22 native seconds",
                     lambda: any(22000 <= row["timeMS"] < 24000 for row in samples(device.native_mv_log(worker))), 55,
                     interval=1)
            stage = "verify"
            log = device.native_mv_log(worker)
            rows = samples(log)
            try:
                evidence["prop"] = verify_live_member_prop(log, prop)
                ensure(evidence["prop"].get("allRenderersUnityVisibleSamples", 0) or
                       evidence["prop"].get("allMaterialSubmeshesUnityVisibleSamples", 0),
                       "The native hand prop did not report visibility on the original camera")
            except RuntimeError as failure:
                evidence.setdefault("witnessFailures", {})["prop"] = str(failure)
                evidence["propDiagnostics"] = {
                    "direct": log.count("Original member prop asset="),
                    "merged": log.count("Original merged member prop asset="),
                    "unavailable": log.count("Original member prop observation unavailable"),
                }
            try:
                verify(rows)
            except RuntimeError as failure:
                evidence.setdefault("witnessFailures", {})["actor"] = str(failure)
            if args.full_playthrough:
                stage = "full-playthrough"
                full_playthrough(device, worker, json.loads(args.stage_receipt.read_text()), evidence)
            ensure(not evidence.get("witnessFailures"), "One or more original Unity render witnesses did not pass")
            stage = "verified"
        finally:
            if worker is None:
                worker = device.renderer_pid(pid)
            print(json.dumps({"phase": stage, "samples": samples(device.native_mv_log(worker)) if worker else [],
                              **evidence}, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
