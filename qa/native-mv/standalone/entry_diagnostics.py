"""Bounded observations of the real standalone client after its ordinary Play tap."""

from collections import Counter
import json
from pathlib import Path
import re
import subprocess


SCENES = {"EntryPoint", "LiveMvDeckSelect", "LiveMv", "LiveMvCore", "LiveMusicSelect", "Loading", "Background", "Home", "Error"}
ENTRY_FLAGS = ("stateSongMatches", "stateStageMatchesPicker", "stateStageMatchesAsset", "stateHasPlayNonce",
               "assetStatePresent", "loadingBusy", "loadingShown", "loadingGuardActive", "loadingPanelActive",
               "liveMvSceneLoaded", "liveMvCoreSceneLoaded", "importedStageLoaded", "pickerStageLoaded")
HTTP = re.compile(rb'^\[GIN\].*?\|\s*(\d{3})\s*\|.*?\|\s*(GET|HEAD|POST)\s+"([^"\r\n]+)"\s*$')
EPOCH_LOG = re.compile(r'^\s*(\d+\.\d+)\s+\d+\s+\d+\s+([A-Z])\s+([A-Za-z0-9_.-]+)\s*:\s*(.*)$')
STACK_SYMBOL = re.compile(r'^\s*(?:at\s+)?((?:LLAS|DotUnder|Jigbox|UnityEngine|System)\.[A-Za-z_0-9.<>+`/:]+)\s*\(')
DICTIONARY = re.compile(r'^\s*(?:at\s+)?System\.Collections\.Generic\.Dictionary(?:`\d+)?(?:\s|\[|\(|[.:])')
ERROR_NAMES = ("NullReferenceException", "ArgumentException", "KeyNotFoundException", "InvalidOperationException",
               "FileNotFoundException", "IOException", "UnityException", "MissingReferenceException", "TimeoutException")
ERROR_SITES = {"liveEnter": ("LiveMvScene+<OnEnter>", "LiveMvScene.<OnEnter>"),
               "assetLoad": ("LiveAssetLoader", "AssetBundle"), "stageLoad": ("LiveStageAssetLoader",),
               "director": ("LiveDirectorBase", "LiveDirector"), "music": ("LiveMusicMachine", "CriWare"),
               "mvState": ("LiveMvDeckSelectDM", "UserModelDiffDM", "StartLiveMv")}


class EntryObservation:
    def __init__(self):
        self.scenes = Counter()
        self.ever = {name: False for name in ENTRY_FLAGS}
        self.last = {}

    def observe(self, scene, values):
        label = scene if isinstance(scene, str) and scene in SCENES else "other"
        self.scenes[label] += 1
        self.last["scene"] = label
        if isinstance(values, dict):
            for name in ENTRY_FLAGS:
                if type(values.get(name)) is bool:
                    self.last[name] = values[name]
                    self.ever[name] |= values[name]

    def receipt(self):
        return {"sceneSamples": dict(self.scenes), "last": self.last, "ever": self.ever}


def read_entry_marker(host, shell):
    if host is None:
        return {}
    try:
        path = host.log_path
        marker = {"path": path, "offset": path.stat().st_size}
    except (AttributeError, OSError):
        return {}
    try:
        marker["deviceEpoch"] = int(shell("date +%s", timeout=4).strip())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        pass
    return marker


def read_catalog_probe(fixture_path):
    if not fixture_path:
        return None
    try:
        fields = json.loads((Path(fixture_path) / "registration.json").read_text(encoding="utf-8"))
        return fields.get("nativeCatalogProbe")
    except (OSError, ValueError):
        return None


def native_catalog_receipt(observed):
    if not isinstance(observed, dict):
        return {}
    names = [role + suffix for role in ("timeline", "stage", "prop") for suffix in ("RowPresent", "PackMatches")]
    names += [role + suffix for role in ("live", "stage", "music") for suffix in ("PackagePresent", "PackageVersionMatches")]
    return {name: observed[name] for name in names if type(observed.get(name)) is bool}


def http_receipt(path, start):
    if type(start) is not int or start < 0 or path is None:
        return {}
    limit = 4 << 20
    try:
        with path.open("rb") as log:
            stop = log.seek(0, 2)
            first = max(start, stop - limit)
            log.seek(first)
            lines = log.read(limit).splitlines()
    except OSError:
        return {}
    counts = {}
    for line in lines:
        match = HTTP.fullmatch(line)
        if not match:
            continue
        status, method, target = match.groups()
        status = int(status)
        path_only = target.split(b"?", 1)[0]
        if method == b"POST":
            label = {b"/liveMv/start": "mvStart", b"/asset/getPackUrl": "packUrl"}.get(path_only)
        else:
            label = {b"static": "assetWhole", b"static_api": "assetRange", b"static_map": "assetMapped",
                     b"static_virtual": "assetVirtual"}.get(path_only.split(b"/", 2)[1]) if path_only.startswith(b"/") else None
        if label and 200 <= status < 600:
            bucket = "partial" if status == 206 else f"{status // 100}xx"
            counts.setdefault(label, Counter())[bucket] += 1
    return {"counts": {key: dict(value) for key, value in counts.items()}, "truncated": first > start}


def native_error_receipt(log, since):
    errors, sites = Counter(), Counter()
    frames = []
    first_key_line = None
    stack_continuation = False
    for line in log.splitlines():
        match = EPOCH_LOG.fullmatch(line)
        if match:
            stack_continuation = False
        if match and float(match[1]) >= since and match[3] in {"Unity", "AndroidRuntime", "CRIW"}:
            stamp, priority, _, body = match.groups()
            if priority in "EF":
                for name in ERROR_NAMES:
                    if re.search(rf"\b{name}\b", body):
                        errors[name] += 1
                for label, alternatives in ERROR_SITES.items():
                    if any(text in body for text in alternatives):
                        sites[label] += 1
                if first_key_line is None and re.search(r"\bKeyNotFoundException\b", body):
                    first_key_line = float(stamp)
            if first_key_line is not None and float(stamp) - first_key_line <= .5:
                add_stack_symbol(frames, body)
                stack_continuation = True
        elif not match and stack_continuation:
            add_stack_symbol(frames, line)
    return {"types": dict(errors), "sites": dict(sites), "firstKeyNotFoundFrames": frames}


def add_stack_symbol(frames, line):
    if len(frames) >= 12 or len(line) > 512:
        return
    match = STACK_SYMBOL.match(line)
    if match and len(match[1]) <= 140:
        symbol = match[1]
    elif DICTIONARY.match(line) and re.search(r'\bget_Item\s*\(', line):
        symbol = "System.Collections.Generic.Dictionary.get_Item"
    else:
        return
    if symbol not in frames:
        frames.append(symbol)


def owned_native_errors(shell, pid, since):
    if type(pid) is not int or pid <= 0 or type(since) not in (int, float):
        return {}
    try:
        log = shell(f"logcat -d -v epoch --pid={pid} -t 2000", timeout=12)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return {}
    return native_error_receipt(log, since)


def hook_exception_receipt(observed):
    if not isinstance(observed, dict):
        return {}
    receipt = {key: value for key in ("formatterHook", "constructorSeen", "formatterSeen")
               if type(value := observed.get(key)) is bool}
    hooks = observed.get("constructorHooks")
    if type(hooks) is int and 0 <= hooks <= 4:
        receipt["constructorHooks"] = hooks
    for name in ("nativeFrames", "formattedFrames"):
        frames = observed.get(name)
        if isinstance(frames, list):
            receipt[name] = [value for value in frames[:12] if isinstance(value, str) and len(value) <= 140
                             and (value.startswith(("LLAS.", "DotUnder.", "Jigbox.", "UnityEngine.", "System.", "<")))
                             and re.fullmatch(r"[A-Za-z_0-9.<>+`/:]+", value)]
    return receipt
