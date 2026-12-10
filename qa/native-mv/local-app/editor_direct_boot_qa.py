"""Read the authenticated direct startup trace from one original Unity worker."""

import re

from editor_transport_qa import ensure


BOOT_PHASES = ("begin", "services-ready", "auth-request", "authenticated", "play-request", "first-frame")
BOOT_MARKER = re.compile(r"\bMV_BOOT (?:phase=)?([a-z][a-z-]*)\b")
LEGACY_SCENE = re.compile(r"\bMV_BOOT\b.*\blegacy-scene=([a-zA-Z0-9_-]+)")
SCENE = re.compile(r"\bscene=(\d+)\b")
EPOCH_LINE = re.compile(r"^\s*(\d+\.\d+) +.*?\bElichikaNativeMV\s*:\s*(.*)$")


def direct_boot_trace(device, worker):
    observed = {}
    legacy = []
    for line in device.native_mv_log(worker, output_format="epoch").splitlines():
        entry = EPOCH_LINE.match(line)
        if not entry:
            continue
        timestamp, message = entry.groups()
        timestamp = float(timestamp)
        phase = BOOT_MARKER.search(message)
        scene = LEGACY_SCENE.search(message)
        if "requested its Splash scene" in message:
            legacy.append("language-to-splash")
        if "Waiting for the original Title scene" in message:
            legacy.append("title-startup")
        if scene:
            legacy.append(scene[1])
        if phase and phase[1] in BOOT_PHASES[:-1]:
            original_scene = SCENE.search(message)
            observed.setdefault(phase[1], (timestamp, int(original_scene[1]) if original_scene else None))
        if "MV_EDITOR private preview server ready" in message:
            observed.setdefault("private-server-ready", (timestamp, None))
        if re.search(rf"\bMV_WORKER ORIGINAL_FIRST_FRAME pid={worker}\b", message):
            observed.setdefault("first-frame", (timestamp, None))

    events = []
    started = observed.get("begin", (None, None))[0]
    previous = None
    for phase, (timestamp, scene) in observed.items():
        event = {"phase": phase, "wallUnixSeconds": timestamp,
                 "secondsSinceDirectBegin": None if started is None else round(timestamp - started, 3),
                 "secondsSincePreviousPhase": None if previous is None else round(timestamp - previous, 3)}
        if scene is not None:
            event["scene"] = scene
        events.append(event)
        previous = timestamp

    return {"workerPid": worker, "phases": events, "legacySceneMarkers": legacy}


def verify_direct_boot(trace):
    events = [event["phase"] for event in trace["phases"]]
    ensure(not trace["legacySceneMarkers"],
           f"Direct original MV startup reported a legacy phase: {trace['legacySceneMarkers']}")
    ensure([phase for phase in events if phase in BOOT_PHASES] == list(BOOT_PHASES),
           f"Direct original MV startup phases were missing or out of order: {events}")
    ensure("private-server-ready" in events and events.index("private-server-ready") < events.index("auth-request"),
           "The direct original MV login began before the private server was ready")
    ensure(all(event.get("scene") == 1 for event in trace["phases"]
               if event["phase"] in {"services-ready", "authenticated"}),
           "The original services or authentication did not report the expected pre-scene ID 1")
