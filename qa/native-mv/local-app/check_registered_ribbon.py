#!/usr/bin/env python3
"""Observe the installed 0540 ribbon in the actual Elichika Unity worker."""
import argparse
from itertools import groupby
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import (
    catalog, device_hashes, forwarded, pack_identity, ready_tool, start_install, upload_for_stage, verify_catalog,
)
from native_member_prop_witness import _MERGED, _SUBMESH
from replay_registered_mv_qa import CONTENT, COSTUME, REGISTERED_CLOCK, REGISTERED_END, opened_editor

ASSET = 9300001
MEMBER = 9
DURATION = 110.700
COORD = r"(-?\d+,-?\d+,-?\d+)"
RIBBON = re.compile(
    rf"Original member ribbon asset=(\d+) member=(\d+) keyHex=([0-9a-f]{{2,126}}) timeMS=(\d+) "
    rf"prop1e5={COORD} hand1e5={COORD} handWorldMM={COORD} "
    r"tipLocalQ1e5=(-?\d+,-?\d+,-?\d+,-?\d+) weighted=([01])"
)


def expected_keys(path):
    with ZipFile(path) as archive:
        entry = archive.getinfo("catalog/editor.json")
        ensure(entry.file_size <= 8 * 1024 * 1024, "Ribbon verification catalog exceeds its limit")
        master = json.loads(archive.read(entry))["catalogs"]["masterdata.db"]
    meta = master["_elichika_mv_studio_song"]
    revision = [dict(zip(meta["columns"], row)) for _, row in meta["rows"] if row and row[0] == 93000]
    ensure(len(revision) == 1 and revision[0]["revision"] >= 3, "Expected a revised 0540 ribbon registration")
    table = master["m_live_3d_asset"]
    rows = [dict(zip(table["columns"], row)) for _, row in table["rows"] if row and row[0] == ASSET]
    ensure(len(rows) == 1, "The archive does not contain a unique 0540 native actor asset")
    row, = rows
    for name in ("live_prop_skeleton_asset_path", "timeline"):
        ensure(re.fullmatch(r"[!-~]{1,63}", row.get(name, "")) is not None, "Invalid 0540 native asset binding")
    return row["live_prop_skeleton_asset_path"].encode("ascii").hex(), row["timeline"].encode("ascii").hex()


def ribbon_samples(log, key):
    rows = {}
    def point(csv):
        return tuple(map(int, csv.split(",")))

    for asset, member, prop_key, time, relative, hand, world, quat, weighted in RIBBON.findall(log):
        if (int(asset), int(member), prop_key) != (ASSET, MEMBER, key):
            continue
        rotation = tuple(value / 1e5 for value in point(quat))
        norm = math.sqrt(sum(value * value for value in rotation))
        ensure(.999 <= norm <= 1.001, "The original ribbon returned an invalid local quaternion")
        rows[int(time)] = (point(relative), point(hand), point(world), tuple(value / norm for value in rotation), weighted == "1")
    return sorted(rows.items())


def verify_motion(log, key, *, full=False):
    samples = ribbon_samples(log, key)
    ensure(len(samples) >= (32 if full else 4), "The original animator did not expose enough live ribbon tip samples")
    ensure(samples[0][0] < 8_000 and (not full or samples[-1][0] > 98_000),
           "The live ribbon was not observed across the requested native playback")
    origin = samples[0][1]
    q0 = origin[3]

    def spread(index, scale):
        return max(math.dist(origin[index], shape[index]) for _, shape in samples) * scale

    degrees = max(math.degrees(2 * math.acos(min(1, abs(sum(a*b for a, b in zip(q0, shape[3]))))))
                  for _, shape in samples)
    prop_mm, hand_mm, wrist_mm = spread(0, .01), spread(1, .01), spread(2, 1)
    ensure(degrees >= 2 and prop_mm >= 1 and hand_mm >= 1 and wrist_mm >= 10,
           "The ribbon tip did not move independently in local, prop and hand spaces")
    ensure(any(shape[4] for _, shape in samples),
           "No visible native microphone SkinnedMeshRenderer provided a positive weight for the live ribbon joint")

    slots = {"nicomic_mt", "nicomic_fur_mt"}
    visible = 0
    for asset, member, observed, _, _, socket, materials in _MERGED.findall(log):
        if (int(asset), int(member), observed) != (ASSET, MEMBER, key) or not socket.endswith("/LeftHand"):
            continue
        rows = [_SUBMESH.fullmatch(record) for record in materials.rstrip(".").split(",")]
        if all(rows) and {row[1] for row in rows} == slots and all(row[5] == "1" for row in rows):
            visible += 1
    ensure(visible, "The original merged microphone and ribbon material partitions were never both visible")
    return {"samples": len(samples), "firstSeconds": samples[0][0] / 1000, "lastSeconds": samples[-1][0] / 1000,
            "tipLocalRotationDegrees": round(degrees, 3), "tipPropRelativeMM": round(prop_mm, 3),
            "tipHandRelativeMM": round(hand_mm, 3), "leftHandWorldMM": round(wrist_mm, 3),
            "weightedVisibleNativeMesh": True, "bothMergedMicMaterialSlotsVisibleSamples": visible}


def verify_playback(log):
    clocks = [(float(director), int(audio) / 1000)
              for (director, audio), _ in groupby(REGISTERED_CLOCK.findall(log))]
    ends = REGISTERED_END.findall(log)
    ensure(len(clocks) >= 80 and clocks[0][0] <= 2.5 and len(ends) == 1,
           "The native director did not provide a complete uninterrupted 0540 playthrough")
    director, audio, signal = ends[0]
    ensure(110.35 <= float(director) <= 110.75 and 110350 <= int(audio) <= 110850,
           "The registered 0540 director/audio did not reach the original soundtrack end")
    ensure(all(0 < b[0]-a[0] <= 3 and 0 < b[1]-a[1] <= 3 for a, b in zip(clocks, clocks[1:])),
           "The native 0540 clocks were not continuous")
    delta = max(abs(director - audio) for director, audio in clocks)
    ensure(delta <= .30, "The 0540 native director diverged from its sound clock")
    return {"durationSeconds": DURATION, "clockSamples": len(clocks), "finalDirectorSeconds": float(director),
            "finalAudioMilliseconds": int(audio), "endSignal": signal, "maxAudioDirectorDelta": round(delta, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--pack", required=True, type=Path)
    parser.add_argument("--pack-sha256", required=True)
    parser.add_argument("--binding-only", action="store_true")
    args = parser.parse_args()
    package = pack_identity(args.pack, args.pack_sha256)
    prop_key, timeline_key = expected_keys(args.pack)
    device = Device("adb", args.serial, isolated_editor=True)
    device.run("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    device.run("shell", "appops", "set", "--uid", APP, "MANAGE_EXTERNAL_STORAGE", "allow")
    evidence = {"phase": "launch", "packSha256": package["sha256"], "bindingOnly": args.binding_only}
    print("Ribbon gate: private pinned candidate ready", flush=True)
    try:
        with opened_editor(device) as (editor, pid):
            evidence["phase"] = "install"
            with forwarded(device, 8770) as stage, forwarded(device, 8772) as admin:
                wait_for("the actual Stage installer", lambda: ready_tool(admin), 120)
                ensure(not catalog(stage), "The ribbon probe device already has 0540")
                start_install(admin, stage, upload_for_stage(stage, args.pack, package), stage_open=True, receipt={})
                verify_catalog(catalog(stage))
                user = device.run("shell", "cmd", "activity", "get-current-user").strip()
                ensure(user.isdecimal(), "Could not identify the Android app owner")
                device_hashes(device, f"/data/user/{user}/{APP}/files", package)
            evidence["installedPayloadHashesMatch"] = True
            print("Ribbon gate: actual Stage installation verified", flush=True)
            evidence["phase"] = "load-original"
            editor.click("#mv-import-game")
            for selector, value in (("#mv-game-region", "gl"), ("#mv-game-platform", "android"),
                                    ("#mv-game-song", "93000"), ("#mv-game-variant", "9300001"),
                                    ("#mv-game-deck", "1")):
                editor.select(selector, value)
            if not editor.evaluate("document.querySelector('#mv-game-download').checked", read_only=True):
                editor.click("#mv-game-download")
            editor.click("#mv-game-load")

            def ready():
                state = editor.original_status()
                ensure(state["phase"] != "error", "The original engine reported a ribbon verification playback failure")
                return state if state["phase"] == "ready" and all(device.original_engine(pid).values()) else None

            state = wait_for("the actual 0540 Original Unity worker", ready, 160)
            worker = device.renderer_pid(pid)
            device.require_same_apk_uid(pid, worker)
            ensure(abs(state["duration"] - DURATION) <= .025, "Unexpected duration in the original 0540 renderer")
            if not state["playing"]:
                editor.play_control(False)
            evidence["phase"] = "native-playback"
            print("Ribbon gate: same-UID original Unity worker ready for full playback", flush=True)
            def observed():
                log = device.native_mv_log(worker)
                if args.binding_only:
                    return log if len(ribbon_samples(log, prop_key)) >= 5 or any(
                        float(timeline) >= 16 for timeline, _ in REGISTERED_CLOCK.findall(log)) else None
                return log if REGISTERED_END.search(log) else None

            log = wait_for("the original ribbon binding and playback observations", observed,
                           35 if args.binding_only else DURATION + 55, interval=1)
            ensure(set(COSTUME.findall(log)) == {("9", "400092002")},
                   "The native actor or costume differs from the registered Nico binding")
            ensure(any(int(asset) == ASSET and key == timeline_key for asset, key, _ in CONTENT.findall(log)),
                   "The Unity worker did not bind the candidate's 0540 timeline")
            evidence["nativeNicoCostume"] = 400092002
            evidence["ribbonRows"] = len(ribbon_samples(log, prop_key))
            evidence["ribbonObserverUnavailable"] = log.count("Original member ribbon observation unavailable")
            evidence["ribbon"] = verify_motion(log, prop_key, full=not args.binding_only)
            if not args.binding_only:
                evidence["originalPlayback"] = verify_playback(log)
            evidence["phase"] = "passed"
    finally:
        print(json.dumps(evidence, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
