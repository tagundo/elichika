"""Read the original Camera1 render pose across an authored BSCAM lane cut."""

import json
import math

from editor_before_mod_qa import CONTENT, installed_catalog_hashes, verify_installed_managed_pack
from editor_free_camera_qa import SEEK_REPORT
from editor_transport_qa import ASSET, ensure, wait_for


def pose_error(measured, expected):
    if not isinstance(measured, list) or len(measured) != 8 or not all(math.isfinite(value) for value in measured):
        return None
    rotation = measured[3:7]
    dot = abs(sum(a * b for a, b in zip(rotation, expected[3:7])))
    angle = math.degrees(2 * math.acos(min(1., dot / max(1e-7, math.hypot(*rotation)))))
    return {"position": math.dist(measured[:3], expected[:3]), "degrees": angle, "verticalFov": abs(measured[7] - expected[7])}


def matches(error):
    return error and error["position"] < .03 and error["degrees"] < .5 and error["verticalFov"] < .05


def verify_playback(editor, device, pid, report, fixture):
    receipt = report.with_name(report.stem + "-sifac-camera.json")
    proof = {"stage": "waiting-for-camera", "samples": []}
    try:
        ensure(fixture.get("schema") == "elichika.synthetic-bscam-native-proof/1"
               and fixture["stockClipCount"] == 36 and fixture["editedClipCount"] == 2,
               "The synthetic native BSCAM fixture receipt is invalid")
        renderer = device.renderer_pid(pid)
        ensure(renderer and all(device.original_engine(pid).values()), "The original Android camera frame is missing")
        device.require_same_apk_uid(pid, renderer)
        ready = wait_for("the original Camera1 readback", editor.original_status, 20,
                         lambda state: state["phase"] == "ready" and state.get("freeCamera"))
        proof.update(workerPid=renderer, cameraBinding=fixture["cameraBinding"], cutSeconds=fixture["cutSeconds"])
        witness = set(CONTENT.findall(device.native_mv_log(renderer)))
        ordinary = fixture["ordinary"]
        ensure(witness == {(ASSET, ordinary["timelineKeyHex"], ordinary["stageScene"])},
               "Unity did not report its managed BSCAM timeline and expected stock stage")
        hashes, managed = fixture["canonicalCatalogSha256"], fixture["managedPack"]
        ensure(installed_catalog_hashes(device, hashes) == hashes, "The installed BSCAM fixture catalogs differ")
        verify_installed_managed_pack(device, managed, require_cached=True)
        proof.update(timelineKeyHex=ordinary["timelineKeyHex"], managedPackSha256=managed["sha256"])

        tracks = editor.evaluate("""(() => window.MVStudio.getState().project.tracks
          .filter(track => track.label === 'CameraMotion/Camera1')
          .map(track => ({binding:track.binding, spans:track.events.map(e=>[e.start,e.duration])})))()""", read_only=True)
        expected_track = {"binding": fixture["cameraBinding"],
                          "spans": [[shot["start"], shot["duration"]] for shot in fixture["shots"]]}
        ensure(tracks == [expected_track], "The opened editor did not show the same complete replacement lane")

        def status():
            state = editor.original_status()
            ensure(state["phase"] == "ready" and state["session"] == ready["session"]
                   and device.renderer_pid(pid) == renderer, "The original Camera1 session changed during the cut")
            camera = state.get("freeCamera")
            ensure(camera and not camera["active"] and camera["completedRequestId"] == ready["freeCamera"]["completedRequestId"],
                   "Camera1 did not stay in passive Game camera mode")
            return state

        if ready["playing"]:
            editor.play_control(True)
        wait_for("the game camera to pause", status, 15, lambda state: not state["playing"])
        first, second = fixture["shots"]
        for label, shot in (("before-cut", first), ("after-cut", second), ("reverse", first)):
            proof["stage"] = label
            target, expected = shot["sampleTime"], shot["worldPose"]
            prior = {int(row[0]) for row in SEEK_REPORT.findall(device.native_mv_log(renderer))}
            evidence = {"sample": label, "target": target, "expectedPose": expected}
            proof["samples"].append(evidence)
            editor.seek(target)

            def observed():
                current = status()
                camera = current["freeCamera"]
                evidence.update(time=current["time"], pose=camera["pose"], error=pose_error(camera["pose"], expected))
                if current["playing"] or abs(current["time"] - target) > .025 or not matches(evidence["error"]):
                    return None
                for row in reversed(SEEK_REPORT.findall(device.native_mv_log(renderer))):
                    token, requested, director, _, audio, _, result = row
                    if (int(token) not in prior and result == "1" and abs(float(requested) - target) < .001
                            and abs(float(director) - target) < .025 and abs(int(audio) - target * 1000) < 35):
                        evidence.update(seekToken=int(token), directorTime=float(director), audioMilliseconds=int(audio))
                        return True
                return None

            wait_for(f"original Camera1 pose {label}", observed, 12)
        ensure(installed_catalog_hashes(device, hashes) == hashes, "Sampling Camera1 changed the installed catalogs")
        verify_installed_managed_pack(device, managed, require_cached=True)
        proof.update(stage="verified", cameraOverrideInactive=True, catalogUnchanged=True)
        return proof
    finally:
        receipt.write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
