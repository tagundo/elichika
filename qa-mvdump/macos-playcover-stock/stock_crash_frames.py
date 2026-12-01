"""Project only bounded frame families from the pinned private crash capture."""

from pathlib import Path
import re
import struct

from stock_game_attach import BUNDLE, EXPECTED_UUID


MAX_FRAMES = 12
MAX_IMAGES = 200
MAX_REPORTS = 3
UIKIT = {"UIKit", "UIKitCore", "UIKitMacHelper", "FrontBoard", "FrontBoardServices"}
RUNTIME_FRAMEWORKS = {"CoreFoundation", "Foundation"}
RUNTIME_LIBRARIES = {"libdispatch.dylib", "libobjc.A.dylib", "libsystem_c.dylib",
                     "libsystem_kernel.dylib", "libsystem_pthread.dylib"}
RUNTIME_PATHS = {root + name for root in ("/usr/lib/", "/usr/lib/system/") for name in RUNTIME_LIBRARIES}
SYSTEM_FRAMEWORK = re.compile(
    r"^/System/(?:iOSSupport/System/)?Library/(?:PrivateFrameworks|Frameworks)/"
    r"([A-Za-z0-9]+)\.framework/(?:Versions/[A-Za-z0-9]+/)?\1$"
)
SCENE_SELECTOR = re.compile(
    r"^(?:__\d+)?[-+]\[(?:(?:UIScene|UIWindowScene|UISceneLifecycleMultiplexer|FBSScene|"
    r"FBWorkspaceScene) |UINSApplicationDelegate [^\]]*(?:Scene|scene))"
)
BOOTSTRAP_SYMBOLS = {"UIApplicationMain", "UIApplicationMainWithInfo", "UINSApplicationMain"}
FRAME_FAMILIES = {"uikit_scene", "uikit_bootstrap", "uikit_other", "appkit", "system_runtime",
                  "dynamic_loader", "playtools", "original_game", "unknown"}
THREAD_BINDINGS = {"faulting_index", "unique_triggered", "conflicting", "unresolved"}


def _faulting_thread(payload):
    threads = payload.get("threads")
    if not isinstance(threads, list) or not threads or len(threads) > 512:
        return "unresolved", None
    triggered = [index for index, thread in enumerate(threads)
                 if isinstance(thread, dict) and thread.get("triggered") is True]
    if "faultingThread" in payload:
        fault = payload["faultingThread"]
        if type(fault) is not int or not 0 <= fault < len(threads) or not isinstance(threads[fault], dict):
            return "unresolved", None
        if triggered and triggered != [fault]:
            return "conflicting", None
        return "faulting_index", threads[fault]
    if len(triggered) == 1:
        return "unique_triggered", threads[triggered[0]]
    return ("conflicting" if triggered else "unresolved"), None


def _playtools_uuid():
    binary = Path.home() / "Library/Frameworks/PlayTools.framework/PlayTools"
    try:
        from verify_playcover_install import image

        records = [bytes.fromhex(raw) for kind, raw in image(binary)["commands"] if kind == 0x1B]
    except (ImportError, OSError, ValueError, struct.error):
        return None
    return records[0][8:].hex() if len(records) == 1 and len(records[0]) == 24 else None


def _frame_family(images, frame, playtools_uuid):
    index = frame.get("imageIndex") if isinstance(frame, dict) else None
    if type(index) is not int or not 0 <= index < min(len(images), MAX_IMAGES):
        return "unknown"
    image = images[index]
    if not isinstance(image, dict):
        return "unknown"
    path = image.get("path")
    raw_uuid = image.get("uuid")
    uuid = raw_uuid.replace("-", "").lower() if isinstance(raw_uuid, str) else None
    if image.get("name") == "global" and uuid == EXPECTED_UUID.hex():
        return "original_game"
    if image.get("name") == "PlayTools" and playtools_uuid is not None and uuid == playtools_uuid:
        return "playtools"
    if not isinstance(path, str):
        return "unknown"
    if path in ("/usr/lib/dyld", "/usr/lib/system/libdyld.dylib"):
        return "dynamic_loader"
    if path in RUNTIME_PATHS:
        return "system_runtime"
    support = SYSTEM_FRAMEWORK.fullmatch(path)
    if not support:
        return "unknown"
    [name] = support.groups()
    if name in UIKIT:
        symbol = frame.get("symbol")
        if isinstance(symbol, str):
            if SCENE_SELECTOR.match(symbol):
                return "uikit_scene"
            if symbol.removeprefix("_") in BOOTSTRAP_SYMBOLS:
                return "uikit_bootstrap"
        return "uikit_other"
    if name == "AppKit":
        return "appkit"
    return "system_runtime" if name in RUNTIME_FRAMEWORKS else "unknown"


def private_frame_receipt(payload, pid, executable, bundle):
    if (type(pid) is not int or pid <= 0 or executable != "global" or bundle != BUNDLE or
            type(payload.get("pid")) is not int or payload["pid"] != pid or payload.get("procName") != executable):
        return None
    binding, thread = _faulting_thread(payload)
    frames = thread.get("frames") if thread is not None else None
    images = payload.get("usedImages")
    families = []
    if isinstance(frames, list) and isinstance(images, list):
        playtools_uuid = _playtools_uuid()
        families = [_frame_family(images, frame, playtools_uuid) for frame in frames[:MAX_FRAMES]]
    return {"thread_binding": binding, "frame_families": families}


def public_frame_receipts(crashes, pid):
    if type(pid) is not int or pid <= 0:
        return []
    results = []
    for crash in crashes:
        if type(crash.get("pid")) is not int or crash["pid"] != pid:
            continue
        receipt = crash.get("stock_frame_families")
        if not isinstance(receipt, dict) or set(receipt) != {"thread_binding", "frame_families"}:
            continue
        binding = receipt["thread_binding"]
        families = receipt["frame_families"]
        if (not isinstance(binding, str) or binding not in THREAD_BINDINGS or
                not isinstance(families, list) or len(families) > MAX_FRAMES or
                any(not isinstance(item, str) or item not in FRAME_FAMILIES for item in families)):
            continue
        result = {"thread_binding": binding, "frame_families": families}
        if result not in results:
            results.append(result)
        if len(results) == MAX_REPORTS:
            break
    return results
