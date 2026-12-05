"""Bounded observations of the real standalone client after its ordinary Play tap."""

from collections import Counter
import re
import subprocess


SCENES = {"EntryPoint", "LiveMvDeckSelect", "LiveMv", "LiveMvCore", "LiveMusicSelect", "Loading", "Background", "Home", "Error"}
ENTRY_FLAGS = ("stateSongMatches", "stateStageMatchesPicker", "stateStageMatchesAsset", "stateHasPlayNonce",
               "assetStatePresent", "loadingBusy", "loadingShown", "loadingGuardActive", "loadingPanelActive",
               "liveMvSceneLoaded", "liveMvCoreSceneLoaded", "importedStageLoaded", "pickerStageLoaded")
HTTP = re.compile(rb'^\[GIN\].*?\|\s*(\d{3})\s*\|.*?\|\s*(GET|HEAD|POST)\s+"([^"\r\n]+)"\s*$')
EPOCH_LOG = re.compile(r'^\s*(\d+\.\d+)\s+\d+\s+\d+\s+([EF])\s+(?:Unity|AndroidRuntime|CRIW[ A-Za-z]*)\s*:\s*(.*)$')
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
    for line in log.splitlines():
        match = EPOCH_LOG.fullmatch(line)
        if not match or float(match[1]) < since:
            continue
        for name in ERROR_NAMES:
            if re.search(rf"\b{name}\b", match[3]):
                errors[name] += 1
        for label, alternatives in ERROR_SITES.items():
            if any(text in match[3] for text in alternatives):
                sites[label] += 1
    return {"types": dict(errors), "sites": dict(sites)}


def owned_native_errors(shell, pid, since):
    if type(pid) is not int or pid <= 0 or type(since) not in (int, float):
        return {}
    try:
        log = shell(f"logcat -d -v epoch --pid={pid} -t 2000", timeout=12)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return {}
    return native_error_receipt(log, since)
