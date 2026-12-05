#!/usr/bin/env python3
"""Compare stock and registered Nico's initialization on the same Unity worker build."""

import argparse
import json
from pathlib import Path
import re

from check_registered_member_skin import samples
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import (
    PACKAGE_SHA, catalog, forwarded, pack_identity, ready_tool, start_install, upload_for_stage, verify_catalog,
)
from replay_registered_mv_qa import opened_editor


def unity_faults(device, worker):
    """Retain only fixed exception categories and known actor method markers."""
    log = device.run("logcat", "-d", "-b", "main", "--pid=" + str(worker), "-v", "raw", "-s", "Unity:V",
                     timeout=15, required=False)
    types = ("NullReferenceException", "MissingReferenceException", "InvalidOperationException",
             "IndexOutOfRangeException", "ArgumentException", "UnityException")
    phases = ("LiveCoreMember.Initialize", "InitializeSkinnedMeshRenderer", "CombineBody", "CheckIllegalSkinMesh",
              "UpdateCullingCache", "ApplyAttachData", "SetCulling")
    return {"exceptions": {name: log.count(name) for name in types if name in log},
            "memberPhases": {name: log.count(name) for name in phases if name in log},
            "unityMessageCount": len(log.splitlines())}


def play(device, editor, pid, live, asset, result):
    editor.click("#mv-import-game")
    for selector, value in (("#mv-game-region", "gl"), ("#mv-game-platform", "android"),
                            ("#mv-game-song", str(live)), ("#mv-game-variant", str(asset)), ("#mv-game-deck", "1")):
        editor.select(selector, value)
    if not editor.evaluate("document.querySelector('#mv-game-download').checked", read_only=True):
        editor.click("#mv-game-download")
    editor.click("#mv-game-load")

    def frame():
        status = editor.original_status()
        ensure(status["phase"] != "error", "The original Unity worker failed before its first frame")
        return status if status["phase"] == "ready" and all(device.original_engine(pid).values()) else None

    state = wait_for("a first frame on the original Unity worker", frame, 420)
    worker = device.renderer_pid(pid)
    device.require_same_apk_uid(pid, worker)
    result.update(workerReady=True, quality=state.get("qualityMode"), durationSeconds=state["duration"])
    ensure(state.get("qualityMode") == 10, "The compared original Unity session did not use highest 3D quality")
    costume = re.search(r"Original MV costumes deck=1 members=([0-9:,]+)", device.native_mv_log(worker))
    result["stockNicoCostumeBound"] = bool(costume and "9:400092002" in costume[1].split(","))
    ensure(result["stockNicoCostumeBound"], "The compared original Unity session did not select the stock Nico costume")
    if not state["playing"]:
        editor.play_control(False)
    wait_for("native Nico skin samples near 22 seconds",
             lambda: any(22000 <= row["timeMS"] < 24000 for row in samples(device.native_mv_log(worker))),
             55, interval=1)
    return worker


def compare(device, live, asset, pack=None, identity=None):
    result = {"live": live, "asset": asset}
    worker = None
    with opened_editor(device) as (editor, pid):
        try:
            if pack is not None:
                with forwarded(device, 8770) as modtools, forwarded(device, 8772) as admin:
                    wait_for("the MV installer", lambda: ready_tool(admin), 120)
                    path = upload_for_stage(modtools, pack, identity)
                    start_install(admin, modtools, path, stage_open=True, receipt={})
                    verify_catalog(catalog(modtools))
            worker = play(device, editor, pid, live, asset, result)
        finally:
            worker = worker or device.renderer_pid(pid)
            if worker:
                result["samples"] = samples(device.native_mv_log(worker))
                result["unity"] = unity_faults(device, worker)
            print(json.dumps(result, sort_keys=True), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--pack", type=Path, required=True)
    args = parser.parse_args()
    identity = pack_identity(args.pack, PACKAGE_SHA)
    device = Device("adb", args.serial, isolated_editor=True)
    device.run("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    device.run("shell", "appops", "set", "--uid", APP, "MANAGE_EXTERNAL_STORAGE", "allow")
    stock = compare(device, 10001, 1000101)
    imported = compare(device, 93000, 9300001, args.pack, identity)
    rows = [*stock["samples"], *imported["samples"]]
    ensure(rows and all(row["firstMember"] == 9 and row["body"]["vertices"] == 6223 for row in rows),
           "The test did not observe the same equipped Nico body in both original Unity sessions")
    ensure(any(row["memberInitialized"] for row in stock["samples"]), "The stock control did not complete member setup")
    ensure(any(row["memberInitialized"] for row in imported["samples"]), "Imported 0540 never completed member setup")


if __name__ == "__main__":
    main()
