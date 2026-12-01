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
LAST_EXCEPTION_FIELD = "last_exception_frame_families"
FIRST_SCENE_FIELD = "first_exception_scene_family"
SCENE_CLASS = re.compile(
    r"^(?:__\d{1,6})?[-+]\[([A-Za-z0-9]+) [A-Za-z_][A-Za-z0-9_:]*\]"
    r"(?:_block_invoke(?:_\d{1,6})?)?$"
)
SCENE_CLASSES = {
    "UIKit": {"UIScene": "ui_scene", "UIWindowScene": "ui_window_scene",
              "UISceneLifecycleMultiplexer": "ui_scene_lifecycle"},
    "UIKitCore": {"UIScene": "ui_scene", "UIWindowScene": "ui_window_scene",
                  "UISceneLifecycleMultiplexer": "ui_scene_lifecycle"},
    "UIKitMacHelper": {"UINSApplicationDelegate": "mac_compatibility_delegate_scene"},
    "FrontBoard": {"FBWorkspaceScene": "frontboard_workspace_scene", "FBSScene": "frontboard_client_scene"},
    "FrontBoardServices": {"FBSScene": "frontboard_client_scene", "FBWorkspaceScene": "frontboard_workspace_scene"},
}
FIRST_SCENE_FAMILIES = {family for classes in SCENE_CLASSES.values() for family in classes.values()}
APPKIT_SELECTOR = re.compile(r"^(?:__\d+)?[-+]\[(NSApplication|NSWindow|NSWindowController) "
                              r"[A-Za-z_][A-Za-z0-9_:]*\](?:_block_invoke(?:_\d+)?)?$")
APPKIT_EXCEPTION_DELIVERY = {"-[NSApplication reportException:]", "-[NSApplication _crashOnException:]"}
LAST_EXCEPTION_FAMILIES = FRAME_FAMILIES | {"appkit_application", "appkit_window", "appkit_bootstrap",
                                           "appkit_exception_delivery"}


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


def _image_uuid(image):
    raw = image.get("uuid")
    return raw.replace("-", "").lower() if isinstance(raw, str) else None


def _original_image(image):
    return (isinstance(image, dict) and image.get("name") == "global" and
            _image_uuid(image) == EXPECTED_UUID.hex())


def _frame_family(images, frame, playtools_uuid):
    index = frame.get("imageIndex") if isinstance(frame, dict) else None
    if type(index) is not int or not 0 <= index < min(len(images), MAX_IMAGES):
        return "unknown"
    image = images[index]
    if not isinstance(image, dict):
        return "unknown"
    path = image.get("path")
    if _original_image(image):
        return "original_game"
    if image.get("name") == "PlayTools" and playtools_uuid is not None and _image_uuid(image) == playtools_uuid:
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


def _last_exception_family(images, frame, playtools_uuid):
    family = _frame_family(images, frame, playtools_uuid)
    if family != "appkit":
        return family
    symbol = frame.get("symbol")
    if not isinstance(symbol, str) or len(symbol) > 256:
        return family
    if symbol in APPKIT_EXCEPTION_DELIVERY:
        return "appkit_exception_delivery"
    if symbol.removeprefix("_") == "NSApplicationMain":
        return "appkit_bootstrap"
    match = APPKIT_SELECTOR.fullmatch(symbol)
    if match:
        return "appkit_application" if match[1] == "NSApplication" else "appkit_window"
    return family


def _first_exception_scene(frames, images, families):
    for frame, family in zip(frames, families, strict=True):
        if family != "uikit_scene":
            continue
        image = images[frame["imageIndex"]]
        path, symbol = image.get("path"), frame.get("symbol")
        framework = SYSTEM_FRAMEWORK.fullmatch(path) if isinstance(path, str) else None
        klass = SCENE_CLASS.fullmatch(symbol) if isinstance(symbol, str) and len(symbol) <= 256 else None
        if framework and klass:
            return SCENE_CLASSES.get(framework[1], {}).get(klass[1])
        return None
    return None


def _last_exception_frames(frames, images):
    if not isinstance(frames, list) or not frames or sum(map(_original_image, images[:MAX_IMAGES])) != 1:
        return []
    selected = frames[:MAX_FRAMES]
    if not all(isinstance(frame, dict) and type(frame.get("imageIndex")) is int and
               0 <= frame["imageIndex"] < len(images) for frame in selected):
        return []
    return selected


def private_frame_receipt(payload, pid, executable, bundle):
    if (type(pid) is not int or pid <= 0 or executable != "global" or bundle != BUNDLE or
            type(payload.get("pid")) is not int or payload["pid"] != pid or payload.get("procName") != executable):
        return None
    binding, thread = _faulting_thread(payload)
    frames = thread.get("frames") if thread is not None else None
    images = payload.get("usedImages")
    result = {"thread_binding": binding, "frame_families": []}
    if not isinstance(images, list):
        return result
    exception_frames = _last_exception_frames(payload.get("lastExceptionBacktrace"), images)
    if isinstance(frames, list) or exception_frames:
        playtools_uuid = _playtools_uuid()
        if isinstance(frames, list):
            result["frame_families"] = [_frame_family(images, frame, playtools_uuid) for frame in frames[:MAX_FRAMES]]
        if exception_frames:
            families = [_last_exception_family(images, frame, playtools_uuid) for frame in exception_frames]
            result[LAST_EXCEPTION_FIELD] = families
            first = _first_exception_scene(exception_frames, images, families)
            if first is not None:
                result[FIRST_SCENE_FIELD] = first
    return result


def _allowlisted_families(families, allowed):
    return (isinstance(families, list) and len(families) <= MAX_FRAMES and
            all(isinstance(item, str) and item in allowed for item in families))


def public_frame_receipts(crashes, pid):
    if type(pid) is not int or pid <= 0:
        return []
    results = []
    for crash in crashes:
        if type(crash.get("pid")) is not int or crash["pid"] != pid:
            continue
        receipt = crash.get("stock_frame_families")
        core = {"thread_binding", "frame_families"}
        if not isinstance(receipt, dict) or not core <= receipt.keys() <= core | {LAST_EXCEPTION_FIELD, FIRST_SCENE_FIELD}:
            continue
        binding = receipt["thread_binding"]
        families = receipt["frame_families"]
        if (not isinstance(binding, str) or binding not in THREAD_BINDINGS or
                not _allowlisted_families(families, FRAME_FAMILIES)):
            continue
        result = {"thread_binding": binding, "frame_families": families}
        last_exception = receipt.get(LAST_EXCEPTION_FIELD)
        if last_exception and _allowlisted_families(last_exception, LAST_EXCEPTION_FAMILIES):
            result[LAST_EXCEPTION_FIELD] = last_exception
            first = receipt.get(FIRST_SCENE_FIELD)
            if "uikit_scene" in last_exception and type(first) is str and first in FIRST_SCENE_FAMILIES:
                result[FIRST_SCENE_FIELD] = first
        if result not in results:
            results.append(result)
        if len(results) == MAX_REPORTS:
            break
    return results
