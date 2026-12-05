#!/usr/bin/env python3
"""Verify a locally staged GL Android registration on disposable ARM64 Android."""

import argparse
from contextlib import contextmanager, suppress
import hashlib
from itertools import groupby
import json
import math
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
import time
from zipfile import ZipFile

from editor_before_mod_qa import CONTENT, installed_catalog_hashes, managed_pack_name, verify_installed_managed_pack
from editor_free_camera_qa import SEEK_REPORT
from editor_private_worker_qa import PrivateWorkerProof
from editor_transport_qa import APP, Device, Editor, editor_socket, ensure, wait_for
from native_member_prop_witness import verify_live_member_prop
from prepare_before_mod_device import (
    RELATIVE_CATALOGS, app_command, capture_catalogs, digest, signed_payload, verify_installed_payload,
)
from stage_scene_motion import MAX_BYTES as MAX_MOTION_BYTES


STOCK_PRESET = "assets/stages/12035301.json"
CAMERA = "/EntryPoint/Live/Cameras/MainCamera"
SCHEMA = "elichika.registered-mv-metrics/1"
PROP_RECEIPT = "android-member-prop-verification.json"
PROP_SCHEMA = "elichika.android-native-member-prop-verification/1"
HEX = re.compile(r"[0-9a-f]{64}")
SMALL_JSON = 1024 * 1024
COSTUME = re.compile(r"\bOriginal MV costumes deck=1 members=(\d+):(\d+)\b")
FRAME = re.compile(r"\bMV_WORKER ORIGINAL_FIRST_FRAME pid=\d+ width=([1-9]\d*) height=([1-9]\d*)\b")
REGISTERED_CLOCK = re.compile(r"\bOriginal registered clock timeline=(\d+\.\d+) audioMS=(\d+)\b")
REGISTERED_END = re.compile(r"\bOriginal registered end lastTimeline=(\d+\.\d+) lastAudioMS=(\d+)"
                            r" signal=([a-z-]+)\b")
STAGE_GEOMETRY = re.compile(r"\bOriginal stage geometry frame=(\d+) time=(\d+\.\d+) "
                            r"uniqueMeshes=(\d+) uniqueVertices=(\d+) meshInstances=(\d+) vertices=(\d+) "
                            r"draws=(\d+) boundDraws=(\d+) enabledDraws=(\d+) visibleDraws=(\d+) "
                            r"cameraLayerDraws=(\d+) visibleCameraLayerDraws=(\d+)\b")
STAGE_SHAFTS = re.compile(r"\bOriginal stage shafts time=(\d+\.\d+) depth=([01]) draws=(\d+) enabled=(\d+) "
                         r"visible=(\d+) alphaOff=(\d+) alphaOn=(\d+)\b")
STAGE_CRACKER = re.compile(r"\bOriginal stage cracker time=(\d+\.\d+) row=(-?\d+) expected=(-?\d+) "
                           r"atlas=(\d+)x(\d+) trajectory=(\d+)x(\d+) vertices=(\d+) "
                           r"supported=([01]) enabled=([01]) visible=([01])\b")


def local_file(root, relative):
    path = root / relative
    ensure(path.is_relative_to(root) and path.resolve(strict=True) == path and path.is_file(),
           "Invalid staged fixture file")
    return path


def read_json(path):
    with path.open("rb") as source:
        data = source.read(SMALL_JSON + 1)
    ensure(0 < len(data) <= SMALL_JSON, "Invalid fixture metadata length")
    value = json.loads(data)
    ensure(isinstance(value, dict), "Invalid fixture metadata")
    return value


def checked_device(device, apk, expected):
    platform = device.platform()
    ensure(platform["abi"] == "arm64-v8a" and platform["pageSize"] in (4096, 16384) and
           device.run("shell", "id", "-u").strip() == "0" and not device.run("reverse", "--list").strip() and
           not device.pid() and not device.run("shell", "pm", "path", "com.klab.lovelive.allstars.global",
                                               required=False).strip(), "A fresh disposable ARM64 app is required")
    return platform, signed_payload(device, apk, expected)


@contextmanager
def opened_editor(device):
    device.launch_editor()
    try:
        pid = wait_for("normal app", device.pid, 60)
        x, y = wait_for("Android MV tab", device.tab_position, 90)
        device.run("shell", "input", "tap", str(x), str(y))
        with device.devtools(pid) as port:
            address = wait_for("app-owned MV editor", lambda: editor_socket(port), 250)
            editor = Editor(device, pid, port, address)
            try:
                wait_for("MV picker control", lambda: editor.visible("#mv-import-game"), 45)
                yield editor, pid
            finally:
                editor.close()
    finally:
        device.run("shell", "am", "force-stop", APP)
        wait_for("stopped disposable app", lambda: not device.pid(), 15)


def capture(device, apk, expected, destination):
    _, (manifest, bundled, _) = checked_device(device, apk, expected)
    destination.mkdir(mode=0o700)
    PrivateWorkerProof(device, None).clean_install()
    with opened_editor(device) as (_, pid):
        ensure(device.renderer_pid(pid) is None, "The original worker opened during initialization")
    verify_installed_payload(device, manifest)
    capture_catalogs(device, destination / RELATIVE_CATALOGS, installed_catalog_hashes(device, bundled))
    preset = manifest["files"][STOCK_PRESET]
    with ZipFile(apk) as archive:
        item = archive.getinfo("assets/payload/" + STOCK_PRESET)
        ensure(item.file_size == preset["bytes"] <= SMALL_JSON, "Invalid signed donor preset size")
        data = archive.read(item)
    ensure(hashlib.sha256(data).hexdigest() == preset["sha256"], "The donor preset differs from the signed payload")
    path = destination / STOCK_PRESET
    path.parent.mkdir()
    with path.open("xb") as output:
        output.write(data)


def planned_files(root, receipt, baseline):
    live, asset, stage = (receipt[key] for key in ("liveId", "assetId", "pickerStageId"))
    expected_duration = receipt["durationSeconds"]
    ensure(type(live) is int and 1 <= live <= 200000 and asset == live * 100 + 1 and
           type(stage) is int and 0 < stage < 2**31 and
           type(expected_duration) in (float, int) and 8 <= expected_duration <= 1800 and
           receipt["preflight"]["deckType"] == 1 and receipt["sourceCatalogSha256"] == baseline and
           re.fullmatch(r"[!-~]{1,64}", receipt["timelineKey"]) and
           re.fullmatch(r"[A-Za-z0-9_-]{1,24}", receipt["scene"]), "Invalid or stale registration receipt")
    difficulty = receipt["preflight"]["nativeDifficultyId"]
    ensure(type(difficulty) is int and difficulty // 1000 == live, "Invalid registered difficulty")
    files = {}
    canonical = {name: digest(local_file(root, f"{RELATIVE_CATALOGS}/{name}")) for name in baseline}
    changed = {name for name in baseline if baseline[name] != canonical[name]}
    ensure({"asset_a_en.db", "masterdata.db"} <= changed and
           all(re.fullmatch(r"(?:masterdata|asset_[ai]_(?:en|ko|zh)|dictionary_(?:en|ko|zh)_k)\.db", name)
               for name in changed),
           "Unexpected registered catalog changes")
    for name in changed:
        files[f"{RELATIVE_CATALOGS}/{name}"] = canonical[name]
    preset_name = f"assets/stages/{difficulty}.json"
    preset = local_file(root, preset_name)
    read_json(preset)
    files[preset_name] = digest(preset)

    expected_packs = receipt["packs"]
    ensure(isinstance(expected_packs, dict) and 3 <= len(expected_packs) <= 32 and
           {receipt["bodyPack"], receipt["stagePack"]} <= expected_packs.keys(), "Invalid registered pack inventory")
    expected_packs = dict(expected_packs)
    prop_pack = None
    prop_path = root / PROP_RECEIPT
    if prop_path.exists() or prop_path.is_symlink():
        prop = read_json(local_file(root, PROP_RECEIPT))
        prop_pack, fingerprint = prop.get("propPack"), prop.get("propPackSha256")
        ensure(prop.get("schema") == PROP_SCHEMA and prop.get("platform") == "android" and prop.get("locale") == "en" and
               all(key in receipt and prop.get(key) == receipt[key] for key in ("liveId", "assetId", "memberId", "suitId")) and
               prop.get("nativePackVerified") is True and prop.get("donorUnchanged") is True and
               prop.get("otherCatalogsUnchanged") is True and isinstance(prop_pack, str) and
               re.fullmatch(r"mvstudio_[0-9a-f]{16}_[0-9a-f]{12}", prop_pack) and
               prop_pack not in {receipt["bodyPack"], receipt["stagePack"]} and isinstance(fingerprint, str) and
               HEX.fullmatch(fingerprint) and expected_packs.get(prop_pack, fingerprint) == fingerprint,
               "Invalid or stale Android prop verification receipt")
        expected_packs[prop_pack] = fingerprint
    ensure(receipt.get("propPack", prop_pack) == prop_pack and len(expected_packs) <= 32,
           "The registered prop pack has no matching Android verification receipt")
    packs = []
    for name, fingerprint in expected_packs.items():
        ensure(re.fullmatch(r"mvstudio_[0-9a-f]{16}_[0-9a-f]{12}", name) and HEX.fullmatch(fingerprint),
               "Invalid managed pack identity")
        relative = "static/" + name
        path = local_file(root, relative)
        pack = {"name": name, "sha256": fingerprint, "bytes": path.stat().st_size}
        if name == prop_pack:
            pack["registeredProp"] = True
        managed_pack_name(pack)
        ensure(digest(path) == fingerprint, "The generated pack differs from its receipt")
        files[relative] = fingerprint
        packs.append(pack)

    motion = receipt.get("stageMotion")
    if motion is not None:
        relative = f"native-stage-motion/{asset}.bin"
        ensure(motion["file"] == relative and HEX.fullmatch(motion["sha256"]), "Invalid stage motion descriptor")
        path = local_file(root, relative)
        ensure(0 < path.stat().st_size <= MAX_MOTION_BYTES and digest(path) == motion["sha256"],
               "The stage motion differs from its receipt")
        files[relative] = motion["sha256"]
    return files, canonical, packs


def install_files(device, root, files):
    commands = ["set -eu", "umask 077", "stage=$(mktemp -d files/.registered-mv-qa.XXXXXX)",
                "trap 'rm -rf -- \"$stage\"' EXIT", "tar -xf - -C \"$stage\""]
    for folder in sorted({str(Path(relative).parent) for relative in files}):
        for parent in reversed(Path(folder).parents):
            if parent != Path("."):
                commands.append(f"test ! -L files/{parent}")
        commands.extend([f"test ! -L files/{folder}", f"mkdir -p files/{folder}"])
    for path, expected in sorted(files.items()):
        commands.extend([f"test -f \"$stage/{path}\"", f"test ! -L \"$stage/{path}\"",
                         f"test \"$(sha256sum \"$stage/{path}\" | cut -d ' ' -f 1)\" = {expected}",
                         f"test ! -L files/{path}"])
        if path.startswith(RELATIVE_CATALOGS + "/"):
            commands.extend([f"test -f files/{path}", f"test ! -e files/{path}-wal",
                             f"test ! -e files/{path}-journal", f"test ! -e files/{path}-shm"])
        else:
            commands.append(f"test ! -e files/{path}")
    commands.extend(f"mv -f \"$stage/{path}\" files/{path}" for path in sorted(files))
    with subprocess.Popen([*device.command, "shell", "-T", app_command("\n".join(commands))],
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as transfer:
        try:
            with tarfile.open(fileobj=transfer.stdin, mode="w|") as archive:
                for relative in sorted(files):
                    archive.add(local_file(root, relative), arcname=relative, recursive=False)
            transfer.stdin.close()
            ensure(transfer.wait(timeout=120) == 0, "The staged registration was not installed")
        finally:
            if transfer.poll() is None:
                transfer.kill()


def seek_witness(rows, target, prior):
    for token, requested, before, after, old_audio, audio, result in reversed(rows):
        if (int(token) not in prior and result == "1" and abs(float(requested) - target) < .002 and
                abs(float(after) - target) < .035 and abs(int(audio) / 1000 - target) < .055):
            return {"director": float(after), "audio": int(audio), "previousDirector": float(before),
                    "previousAudio": int(old_audio)}


def verify_motion(device, receipt, log):
    motion = receipt.get("stageMotion")
    if motion is None:
        return False
    path = f"files/native-stage-motion/{receipt['assetId']}.bin"
    ensure(device.run("shell", "run-as", APP, "sha256sum", path).split() == [motion["sha256"], path] and
           "Original stage motion bound" in log, "The original stage motion was not bound")
    return True


def witness_geometry(log, declared):
    expected = declared.get("meshVertices")
    if expected is not None:
        ensure(type(expected) is int and expected > 0 and
               set(re.findall(r"\bstageMeshVertices=(\d+)\b", log)) == {str(expected)}, "Unexpected native stage geometry")
    widths = declared.get("materialTextureWidths")
    if widths is not None:
        ensure(isinstance(widths, list) and 0 < len(widths) <= 256 and
               all(type(width) is int and 0 <= width <= 8192 for width in widths) and
               set(re.findall(r"\bstageMaterialTextureWidths=(\d+(?:,\d+)*)\b", log)) ==
               {",".join(map(str, widths))}, "Unexpected native stage textures")
    return {"meshIdentityVerified": expected is not None, "materialTexturesVerified": widths is not None}


def verify_stage_geometry(log, expected):
    ensure(isinstance(expected, dict) and set(expected) == {"vertices", "draws"} and
           all(type(value) is int and value > 0 for value in expected.values()), "Invalid stage geometry receipt")
    frames = STAGE_GEOMETRY.findall(log)
    ensure(frames, "The original stage did not report its live geometry")
    visible = 0
    for row in frames:
        meshes, unique_vertices, instances, vertices, draws, bound, enabled, engine_visible, layer, in_view = map(int, row[2:])
        ensure(0 < meshes <= instances <= draws and 0 < unique_vertices <= vertices == expected["vertices"] and
               0 < enabled <= bound == draws == expected["draws"] and
               0 <= in_view <= min(engine_visible, layer) <= max(engine_visible, layer) <= enabled,
               "The loaded stage differs from its geometry receipt")
        visible = max(visible, in_view)
    ensure(visible > 0, "The native MV camera did not see any stage geometry")
    return {"nativeStageGeometryVerified": True, "samples": len(frames), "vertices": expected["vertices"],
            "materialBoundDraws": expected["draws"], "maxUnityVisibleCameraLayerDraws": visible}


def verify_stage_shafts(log, expected):
    ensure(isinstance(expected, dict) and set(expected) == {"draws", "start"} and
           type(expected["draws"]) is int and 0 < expected["draws"] <= 64 and
           type(expected["start"]) in (float, int) and 0 < expected["start"] < 900,
           "Invalid stage shaft receipt")
    samples = {}
    for stamp, *values in STAGE_SHAFTS.findall(log):
        seconds = float(stamp)
        offset = seconds - expected["start"]
        if -3.000001 <= offset <= -.099999:
            phase = "before"
        elif .099999 <= offset <= 4.000001:
            phase = "after"
        else:
            continue
        depth, draws, enabled, visible, off, on = map(int, values)
        ensure(depth == 1 and 0 <= visible <= enabled == draws == expected["draws"] and
               (off, on) == ((draws, 0) if phase == "before" else (0, draws)),
               "The original engine did not match the source shaft render gate")
        samples[phase] = {"seconds": seconds, "cameraDepthEnabled": True, "enabledDraws": enabled,
                          "unityVisibleDraws": visible, "alphaOffDraws": off, "alphaOnDraws": on}
    ensure(samples.keys() == {"before", "after"}, "The original engine did not report both shaft gate windows")
    return {"verified": True, "sourceStartSeconds": expected["start"], **samples}


def verify_stage_cracker(log, expected):
    ensure(isinstance(expected, dict) and set(expected) == {"starts"} and expected["starts"] == [48., 79.2],
           "Invalid registered cracker cue receipt")
    starts = expected["starts"]
    samples = {}
    table_rows = None
    for stamp, *values in STAGE_CRACKER.findall(log):
        seconds = float(stamp)
        matches = [(cue, seconds - start) for cue, start in enumerate(starts)
                   if .099999 <= abs(seconds - start) <= 2.000001]
        if not matches:
            continue
        cue, offset = matches[0]
        row, expected_row, atlas_w, atlas_h, trajectory_w, rows, vertices, supported, enabled, visible = map(int, values)
        before = offset < 0
        ensure((atlas_w, atlas_h, trajectory_w, vertices) == (256, 256, 160, 320) and
               900 <= rows <= 1100 and supported == enabled == 1 and row == expected_row and
               (table_rows is None or rows == table_rows), "The original engine did not bind the source cracker renderer")
        first_row, last_row = ((0, 120), (450, min(rows - 1, 670)))[cue]
        ensure((before and row == -1) or (not before and first_row <= row <= last_row),
               "The original cracker row did not match its source cue")
        table_rows = rows
        samples[(cue, before)] = {"seconds": seconds, "row": row, "shaderSupported": True,
                                  "rendererEnabled": True, "unityRendererVisible": bool(visible)}
    ensure(all((cue, before) in samples for cue in range(len(starts)) for before in (True, False)),
           "The original engine did not report both sides of both cracker cues")
    return {"verified": True, "trajectoryRows": table_rows, "carrierVertices": 320,
            "cues": [{"sourceStartSeconds": start, "before": samples[(cue, True)], "on": samples[(cue, False)]}
                     for cue, start in enumerate(starts)]}


def session_playback(editor, device, pid, receipt, declared, proof, timeout, full_playthrough=False):
    private = PrivateWorkerProof(device, None, verify_boot=True)
    wait_for("Original renderer preference", lambda: editor.visible('#mv-native-toggle[aria-pressed="true"]'), 45)
    editor.click("#mv-import-game")
    for selector, value in (("#mv-game-region", "gl"), ("#mv-game-platform", "android"),
                            ("#mv-game-song", str(receipt["liveId"])), ("#mv-game-variant", str(receipt["assetId"])),
                            ("#mv-game-deck", "1")):
        editor.select(selector, value)
    if not editor.evaluate("document.querySelector('#mv-game-download').checked", read_only=True):
        editor.click("#mv-game-download")
    private.start(pid, before_editor_import=True)
    started = time.monotonic()
    editor.click("#mv-game-load")

    def frame_ready():
        ensure(not editor.visible("#mv-status.mv-error"), "The registered MV import failed")
        state = editor.original_status()
        ensure(state["phase"] not in {"error"}, "The registered Unity worker stopped opening")
        return state if state["phase"] == "ready" and all(device.original_engine(pid).values()) else None

    ready = wait_for("a registered original Unity frame", frame_ready, timeout, interval=.7)
    proof.update(firstFrame=True, firstFrameMs=round((time.monotonic() - started) * 1000),
                 firstObservedSeconds=ready["time"], phase="native-content")
    worker = device.renderer_pid(pid)
    device.require_same_apk_uid(pid, worker)
    log = device.native_mv_log(worker)
    actual = receipt["timelineKey"].encode("ascii").hex()
    ensure(set(CONTENT.findall(log)) == {(str(receipt["assetId"]), actual, receipt["scene"])},
           "Unity did not report the registered timeline and scene")
    ensure(set(COSTUME.findall(log)) == {(str(receipt["memberId"]), str(receipt["suitId"]))},
           "Unity did not report the registered costume")
    frames = FRAME.findall(log)
    ensure(frames, "The app-owned surface did not present an original frame")
    proof.update(framePixels=[int(n) for n in frames[0]], stageIdentityVerified=True, loadedCostumeVerified=True,
                 stageMotionBound=verify_motion(device, receipt, log), **witness_geometry(log, declared))
    private.running("registered", pid, worker, require_stock_packs=False)
    startup = private.report["checks"][-1]
    proof.update(directBootVerified=True, packPreparationCount=startup["packCountBeforeUnityStart"],
                 packPreparationMs=round(startup["packPreparationSeconds"] * 1000),
                 previewServerPreparationMs=round(startup["previewServerPreparationSeconds"] * 1000),
                 preparationOverlapMs=round(startup["preparationOverlapSeconds"] * 1000),
                 preparationToFirstFrameMs=round(startup["secondsFromPreparationToFirstFrame"] * 1000))

    def state():
        value = editor.original_status()
        ensure(value["phase"] == "ready" and value["session"] == ready["session"] and
               device.renderer_pid(pid) == worker, "The registered original session changed")
        return value

    def paused():
        if state()["playing"]:
            editor.play_control(True)
        wait_for("a paused original director", state, 15, lambda value: not value["playing"])

    def seek(target):
        read = lambda: SEEK_REPORT.findall(device.native_mv_log(worker))
        prior = {int(row[0]) for row in read()}
        editor.seek(target)
        return wait_for("matching native timeline and audio seek", lambda: seek_witness(read(), target, prior), 15)

    proof["phase"] = "clock"
    duration = ready["duration"]
    ensure(abs(duration - receipt["durationSeconds"]) <= .25, "The registered original duration differs")
    proof["durationSeconds"] = duration
    paused()
    first = seek(1.0)
    proof["earlyClock"] = {"directorSeconds": first["director"], "audioMilliseconds": first["audio"]}
    if declared.get("camera"):
        proof["phase"] = "camera"
        camera = {"samples": [], "verified": False}
        proof["camera"] = camera
        try:
            verify_camera(editor, state, seek, camera)
        except RuntimeError:
            paused()
        else:
            camera["verified"] = True
    if full_playthrough:
        proof["phase"] = "full-playthrough"
        seek(0.0)
        read = lambda: REGISTERED_CLOCK.findall(device.native_mv_log(worker))
        prior = len(read())
        read_end = lambda: REGISTERED_END.findall(device.native_mv_log(worker))
        prior_end = len(read_end())
        editor.play_control(False)

        def playback_rows():
            rows = [(float(director), int(audio) / 1000) for (director, audio), _ in groupby(read()[prior:])]
            if rows:
                furthest = rows[-1][0]
                proof["continuousPlaythroughSeconds"] = furthest
                if furthest >= duration - 1.25:
                    proof["continuousClockSamples"] = len(rows)
                    return rows
            ensure(device.renderer_pid(pid) == worker, "The original worker stopped mid-song")
            return None

        rows = wait_for("continuous original native playback", playback_rows, duration + 60, interval=1)
        proof["phase"] = "clock-continuity"
        maximum_offset = max(abs(director - audio) for director, audio in rows)
        proof.update(firstContinuousDirectorSeconds=rows[0][0], firstContinuousAudioMs=round(rows[0][1] * 1000),
                     maxAudioDirectorOffsetMs=round(maximum_offset * 1000))
        ensure(rows[0][0] <= 1.5 and len(rows) >= duration / 3 and
               all(0 < after[0] - before[0] <= 3 and 0 < after[1] - before[1] <= 3
                   for before, after in zip(rows, rows[1:])), "The original playback clocks were discontinuous")
        ensure(maximum_offset <= .30, "The original director and audio clocks diverged during playback")
        proof.update(continuousPlaythroughVerified=True, phase="natural-finish")
        terminal = wait_for("the original director and audio to finish", lambda: read_end()[prior_end:], 15)
        director, audio, signal = terminal[-1]
        ensure(float(director) >= duration - .35 and int(audio) >= (duration - .35) * 1000,
               "The original worker did not finish the registered MV")
        proof.update(playbackFinished=True, nativeEndSignal=signal,
                     finalDirectorSeconds=float(director), finalAudioMilliseconds=int(audio))
        return worker
    proof["phase"] = "end-clock"
    target = round(duration - min(5, max(2.5, duration * .10)), 3)
    late = seek(target)
    editor.play_control(False)
    resumed = wait_for("playing original director near the end", state, 10,
                       lambda value: value["playing"] and value["time"] > target + .50)
    paused()
    stopped = seek(target)
    ensure(stopped["previousDirector"] >= resumed["time"] - .04 and stopped["previousAudio"] >= late["audio"] + 350 and
           abs(stopped["previousAudio"] / 1000 - stopped["previousDirector"]) < .15,
           "The actual native audio did not advance with the near-end director")
    proof["lateClock"] = {"seekSeconds": late["director"], "seekAudioMilliseconds": late["audio"],
                         "advancedSeconds": stopped["previousDirector"], "advancedAudioMilliseconds": stopped["previousAudio"]}
    return worker


def verify_camera(editor, status, seek, proof):
    frames = editor.evaluate(f"""(() => {{
      const project = window.MVStudio.getState().project;
      const camera = project.tracks.filter(track => track.kind === 'camera' && track.binding === {json.dumps(CAMERA)});
      if (!project.nativeTimeline || camera.length !== 1) return [];
      return camera[0].events.slice(0, 4).flatMap(shot => {{
        const points = shot.values?.keyframes || [];
        const point = points.find(row => row.time >= .08 && row.time <= shot.duration - .04 &&
                             Math.abs((shot.start + row.time)*1000 - Math.round((shot.start+row.time)*1000)) < 1e-6);
        return point ? [{{ time: shot.start + point.time, pose: point }}] : [];
      }});
    }})()""", read_only=True)
    ensure(len(frames) >= 2, "The registered camera lacks two sampleable keyframed shots")
    for frame in frames[:2]:
        target, pose = round(frame["time"], 3), frame["pose"]
        summary = {"seconds": target, "seekVerified": False, "poseVerified": False}
        proof["samples"].append(summary)
        seek(target)
        summary["seekVerified"] = True
        x, y, z, w = pose["rotation"]
        target_quat = (-z, w, x, -y)

        def matched():
            current = status()
            camera = current.get("freeCamera")
            summary.update(observedSeconds=current["time"], overrideActive=bool(camera and camera["active"]))
            if (not camera or camera["active"] or current["playing"] or abs(current["time"] - target) > .035):
                return None
            actual = camera["pose"]
            dot = abs(sum(a * b for a, b in zip(actual[3:7], target_quat)))
            angle = math.degrees(2 * math.acos(min(1., dot / math.hypot(*actual[3:7]))))
            position = math.dist(actual[:3], pose["position"])
            lens = abs(actual[7] - pose["fov"])
            summary.update(positionError=position, rotationErrorDegrees=angle, fovErrorDegrees=lens)
            return position < .08 and angle < 1.0 and lens < .5

        wait_for("the actual registered camera pose", matched, 12)
        summary["poseVerified"] = True
    proof["overrideInactive"] = True


def verify(device, apk, expected, root, proof, declared, timeout, full_playthrough=False):
    proof["phase"] = "device"
    platform, (manifest, bundled, _) = checked_device(device, apk, expected)
    proof.update(platform=platform, signedApkVerified=True)
    proof["phase"] = "baseline"
    official = verify_installed_payload(device, manifest)
    baseline = installed_catalog_hashes(device, bundled)
    receipt = read_json(local_file(root, "registration.json"))
    files, canonical, packs = planned_files(root, receipt, baseline)
    proof.update(propPackDeclared=any(pack.get("registeredProp") for pack in packs), propPackCacheVerified=False)
    proof["phase"] = "install"
    install_files(device, root, files)
    ensure(installed_catalog_hashes(device, canonical) == canonical and verify_installed_payload(device, manifest) == official,
           "The device differs from the expected registered catalogs")
    proof.update(stagedCatalogCount=len(canonical), stagedManagedPackCount=len(packs), phase="playback")
    with opened_editor(device) as (editor, pid):
        try:
            worker = session_playback(editor, device, pid, receipt, declared, proof, timeout, full_playthrough)
            proof["phase"] = "pack-witness"
            for pack in packs:
                verify_installed_managed_pack(device, pack, require_cached=True)
                if pack.get("registeredProp"):
                    proof["propPackCacheVerified"] = True
            ensure(installed_catalog_hashes(device, canonical) == canonical, "Playback changed the registered catalogs")
            proof.update(managedPackCacheVerified=True, catalogUnchanged=True)
            if "stageGeometry" in declared:
                proof["phase"] = "stage-witness"
                proof["stageGeometry"] = verify_stage_geometry(device.native_mv_log(worker), declared["stageGeometry"])
            if "stageShaft" in declared:
                proof["phase"] = "stage-shaft-witness"
                proof["stageShaft"] = verify_stage_shafts(device.native_mv_log(worker), declared["stageShaft"])
            if "stageCracker" in declared:
                proof["phase"] = "stage-cracker-witness"
                proof["stageCracker"] = verify_stage_cracker(device.native_mv_log(worker), declared["stageCracker"])
            if proof["propPackDeclared"]:
                proof["phase"] = "prop-witness"
                prop_receipt = read_json(local_file(root, PROP_RECEIPT))
                proof["prop"] = verify_live_member_prop(device.native_mv_log(worker), prop_receipt)
            if declared.get("camera") and not proof["camera"]["verified"]:
                proof["phase"] = "camera"
                raise RuntimeError("The registered camera pose did not match its source samples")
            proof["phase"] = "verified"
        except Exception:
            try:
                worker = device.renderer_pid(pid)
                log = device.native_mv_log(worker) if worker else ""
                proof["nativeDiagnostics"] = {
                    "workerPresent": worker is not None,
                    "engineDomainObserved": "original IL2CPP domain and UnityMain thread observed" in log,
                    "sceneStageReached": "original MV stage 3 " in log,
                    "renderFrameObserved": bool(FRAME.search(log)),
                    "nativeFailureReported": "MV_EDITOR FAILED" in log or "original MV stage -1" in log,
                }
                if "stageGeometry" in declared and "stageGeometry" not in proof:
                    with suppress(RuntimeError, ValueError):
                        proof["stageGeometry"] = verify_stage_geometry(log, declared["stageGeometry"])
                if proof["propPackDeclared"] and "prop" not in proof:
                    with suppress(RuntimeError, OSError, KeyError, ValueError):
                        prop_receipt = read_json(local_file(root, PROP_RECEIPT))
                        proof["prop"] = verify_live_member_prop(log, prop_receipt)
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                pass
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture_args = commands.add_parser("capture")
    verify_args = commands.add_parser("verify")
    for command in (capture_args, verify_args):
        command.add_argument("--adb", default="adb")
        command.add_argument("--serial", required=True)
        command.add_argument("--apk", required=True, type=Path)
        command.add_argument("--apk-sha256", required=True)
    capture_args.add_argument("--output", required=True, type=Path)
    verify_args.add_argument("--fixture", required=True, type=Path)
    verify_args.add_argument("--metrics", required=True, type=Path)
    verify_args.add_argument("--witnesses", type=Path)
    verify_args.add_argument("--startup-seconds", type=int, default=420)
    verify_args.add_argument("--full-playthrough", action="store_true")
    args = parser.parse_args()
    device = Device(args.adb, args.serial, isolated_editor=True)
    if args.command == "capture":
        try:
            capture(device, args.apk, args.apk_sha256, args.output)
        except Exception as error:
            parser.exit(1, f"Registration capture failed ({type(error).__name__}).\n")
        return
    proof = {"schema": SCHEMA, "status": "failed", "phase": "inputs", "firstFrame": False}
    args.metrics.parent.mkdir(parents=True, exist_ok=True)
    with args.metrics.open("x", encoding="utf-8") as metrics:
        try:
            declared = read_json(args.witnesses) if args.witnesses is not None else {}
            ensure(not (declared.keys() - {"meshVertices", "materialTextureWidths", "stageGeometry", "stageShaft", "stageCracker", "camera"}) and
                   type(declared.get("camera", False)) is bool, "Invalid optional witness request")
            verify(device, args.apk, args.apk_sha256, args.fixture.resolve(strict=True), proof, declared,
                   args.startup_seconds, args.full_playthrough)
        except Exception as error:
            proof["failureType"] = type(error).__name__
            return_code = 1
        else:
            proof["status"] = "verified"
            return_code = 0
        json.dump(proof, metrics, indent=2, allow_nan=False)
        metrics.write("\n")
    raise SystemExit(return_code)


if __name__ == "__main__":
    main()
