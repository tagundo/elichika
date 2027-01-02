"""MV timeline pack (.sifasmv; "MV 타임라인 팩", "MVタイムラインパック"): share an edited MV timeline.

A pack is a zip that MV Studio writes and Elichika installs ("Server content" > "Install MV timeline
pack"). Reader and writer live here only; modtools imports this module the way it imports
``mv_studio_stock``. Format v1:

``manifest.json``::

    {"format": "elichika-mv-timeline-pack", "version": 1, "name": str, "note": str,
     "created": ISO 8601 str, "song": {"liveId": int, "title": str},
     "source": {"region": "gl" | "jp", "assetId": int},   # the 3D MV the timeline was made from
     "target": {"assetId": int},                         # the slot it is meant for (an install may override)
     "stage": null | {"live_stage_master_id": int, "stage_effect_asset_path": str,
                      "live_prop_skeleton_asset_path": str | null, "quality_setitng_set_id": int,
                      "shader_variant_asset_path": str | null},
     "platforms": {"android"?: {"file": "timeline_android.unity", "sha256": hex, "size": int},
                   "ios"?: {"file": "timeline_ios.unity", "sha256": hex, "size": int}}}

``stage`` is the source MV's stage, written exactly when applied (null writes NULL; a field left
out keeps the target slot's original value, as ``mv_studio_stock.apply_mv_timeline`` fills it). The
timeline files are plain UnityFS bundles as MV Studio's native export writes them.

``mvstudio.json`` (optional, outside the manifest so that every reader that knows the manifest
reads the pack): what exported it, ``{"timelineFormat": int, "modtools": str}``: the timeline
export format of that MV Studio (modtools' ``mv_timeline_platform.EXPORT_FORMAT``) and its version.
A reader only reads the manifest and the files it names, so a reader that does not know the entry
ignores it; this one reads it as ``editor`` (unknown keys ignored) for the install's check.

Legacy layout: a pack with an Android timeline also carries ``livetimeline.txt`` and
``<target>android.unity`` for the "Replace Live Camera Timeline" tool of earlier Elichika versions.
That tool registered this ONE Android file for both platforms and both regions and could not be
undone except from a database backup. The layout is only written when the txt can name a complete
stage. This module ignores those two files when it reads a pack.

Reading is safe: a size and entry limit, only the known entry names (no paths, no duplicates, no
encrypted entries), JSON only (never exec or eval), sha256 and size checks, and every platform file
must be UnityFS. ``read_legacy_livetimeline_zip`` reads an old livetimeline zip with
``live_install_core.parse_modinstall_txt`` (literals only, no code runs) into the same shape, and
``inside`` finds the zips in a zip of several.

``install_pack`` installs through ``mv_studio_stock`` (validated against the source's TRUE stock,
backed up, restorable with ``restore_mv_timeline``), per region and platform. Legacy camera ZIPs transfer edits onto native templates
without copying platform-specific resources. MV Studio packs can request a missing platform via ``unity_platforms.fit``.
"""

from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import io
import json
import lzma
from pathlib import Path
import re
import struct
import unicodedata
import zipfile
import zlib

import mv_studio_native_assets as native
import mv_studio_stock as stock
from addon_zip import OLD_FOLDER
from unity_platforms import CannotFit, fit, platform_of

FORMAT = "elichika-mv-timeline-pack"
VERSION = 1
EXTENSION = ".sifasmv"
NAMES = {"en": "MV timeline pack", "ko": "MV 타임라인 팩", "ja": "MVタイムラインパック"}
PLATFORMS = ("android", "ios")
REGIONS = ("gl", "jp")
FILES = {"android": "timeline_android.unity", "ios": "timeline_ios.unity"}
MANIFEST = "manifest.json"
EDITOR = "mvstudio.json"  # optional: the exporting MV Studio's timeline export format and version
LEGACY_TXT = "livetimeline.txt"
STAGE_FIELDS = stock.STAGE_FIELDS

# write_pack takes a stage naming only some STAGE_FIELDS, as read_pack returns it (modtools passes a read
# pack's stage through when this is set, instead of completing it).
PARTIAL_STAGE = True

MAX_PACK_BYTES = 3 * native.MAX_TIMELINE_BYTES + 4 * 1024 * 1024
MAX_ENTRIES = 16
MAX_INSIDE = 256  # the zips in a zip of several
MAX_MANIFEST_BYTES = 64 * 1024
MAX_TXT_BYTES = 64 * 1024
MAX_EDITOR_BYTES = 4 * 1024
MAX_NAME = 120
MAX_NOTE = 2000
MAX_TITLE = 160

INVALID = "The file is not a valid MV timeline pack."
TOO_LARGE = "The MV timeline pack is too large or has too many files."
BAD_ENTRY = "The MV timeline pack contains a file name it may not use."
BAD_TIMELINE = "A timeline in the MV timeline pack is damaged or is not a UnityFS bundle."
NO_TIMELINE = "The MV timeline pack has no timeline."
NEWER = "This MV timeline pack needs a newer Elichika."
LEGACY_INVALID = "The live timeline zip has no readable livetimeline.txt or timeline file."
LEGACY_FILE = "Check live_timeline_file in the TXT. It must name one existing file in the ZIP."
LEGACY_TARGET = "Check live_timeline_num in the TXT. Enter a positive 3D MV slot ID."
LEGACY_STAGE = "The stage settings in the timeline TXT are invalid. Check the stage and quality IDs."
LEGACY_MULTIPLE = "The ZIP contains multiple timeline settings. Put each timeline in a separate ZIP."
CHOOSE_REGION = "Choose GL, JP or both."
CHOOSE_TARGET = "Choose the 3D MV slot to install into."
SOURCE_MISSING = "The pack's source MV is not in this region's game data."
WARN_MISSING_PLATFORM = "This platform has no timeline in the pack and plays the source MV's original timeline."
WARN_DIFFERENT = "The Android and the iOS timeline in this pack are different. Both were installed as they are."
NOT_MV_STUDIO = ("This timeline was not made with MV Studio, so only its structure was checked, not its values. "
                 "Restore MV timeline puts the original back.")
WARN_STAGE = ("The stage is not applied. The timeline's stage-bound tracks (stage effects, stage lights) address "
              "objects of the source MV's stage, which this slot's stage may not have: they may not play or may "
              "show errors.")
WARN_SHARED = "Other MV slots or 3D rhythm-game lives use this 3D MV too; they change with it."
ORIGINAL_UNAVAILABLE = ("The source MV's original timeline is not on this server. Install the asset editing tools "
                        "(modtools) so Elichika can download it, then install again.")
ORIGINAL_DOWNLOAD = "The source MV's original timeline could not be downloaded. Check the connection, then install again."
# The editor check (install_pack ``check``) asks; it never refuses. UNCHECKED_VALUES is the code of that question.
UNCHECKED_VALUES = "UNCHECKED_VALUES"
CONSENT_NEEDED = ("Nothing was installed yet: this server could not check the pack's timeline values. Choose Install "
                  "anyway to install it as it is, or Cancel.")
CHECK_FAILED = "The pack's timeline values could not be checked."
WARN_UNCHECKED = "Installed without checking the timeline values (you chose Install anyway)."
MESSAGES = (WARN_DIFFERENT, NOT_MV_STUDIO, INVALID, TOO_LARGE, BAD_ENTRY, BAD_TIMELINE, NO_TIMELINE, NEWER, LEGACY_INVALID,
            LEGACY_FILE, LEGACY_TARGET, LEGACY_STAGE, LEGACY_MULTIPLE, CHOOSE_REGION,
            CHOOSE_TARGET, SOURCE_MISSING, ORIGINAL_UNAVAILABLE, ORIGINAL_DOWNLOAD, CONSENT_NEEDED, CHECK_FAILED,
            WARN_UNCHECKED)

_HEX = re.compile(r"[0-9a-f]{64}\Z")
# What zipfile raises for a damaged or crafted zip besides BadZipFile: an entry whose "version needed to
# extract" or compression method it does not support (NotImplementedError), an encrypted entry
# (RuntimeError), a corrupt deflate, LZMA or bz2 stream (zlib.error, LZMAError, OSError), a stream that
# ends early (EOFError), a field it cannot unpack (struct.error) or decode (ValueError). Any of them
# means "not a valid pack".
ZIP_ERRORS = (zipfile.BadZipFile, ValueError, OSError, RuntimeError, EOFError, NotImplementedError, zlib.error,
              lzma.LZMAError, struct.error, IndexError, KeyError, OverflowError)
_LEGACY_UNITY = re.compile(r"[0-9]{1,10}(android|ios)?\.unity\Z", re.IGNORECASE)


class UncheckedValues(ValueError):
    """install_pack's answer when the editor check could not confirm a timeline and the caller did not
    consent (``accept_unchecked``): nothing was written. ``items`` [{"platform", "text"}] say why, one per
    such timeline; ``code`` is UNCHECKED_VALUES. Installing it then needs ``accept_unchecked=True``."""

    code = UNCHECKED_VALUES

    def __init__(self, items):
        super().__init__(CONSENT_NEEDED)
        self.items = [dict(item) for item in items]


# ---------------------------------------------------------------- small checks

def _one_line(value, limit, *, empty=True):
    return (isinstance(value, str) and len(value) <= limit and (empty or value.strip())
            and not any(unicodedata.category(char) in ("Cc", "Cs", "Zl", "Zp") for char in value))


def _note(value):
    return (isinstance(value, str) and len(value) <= MAX_NOTE
            and not any(unicodedata.category(char) in ("Cc", "Cs") and char not in "\n\t" for char in value))


def _positive(value):
    return type(value) is int and 0 < value <= 2 ** 31 - 1


def _stage(value, *, complete):
    """A manifest stage: None or a dict of STAGE_FIELDS checked like mv_studio_stock's stage input."""
    if value is None:
        return None
    if not isinstance(value, dict) or (set(value) != set(STAGE_FIELDS) if complete else
                                       not value or value.keys() - set(STAGE_FIELDS)):
        raise ValueError(INVALID)
    try:
        return stock._stage_input(dict(value))
    except ValueError:
        raise ValueError(INVALID) from None


def _editor(value):
    """The exporter record write_pack takes: None or {"timelineFormat": positive int, "modtools"?: str}."""
    if value is None:
        return None
    if (not isinstance(value, dict) or not value.keys() <= {"timelineFormat", "modtools"}
            or not _positive(value.get("timelineFormat"))
            or ("modtools" in value and not _one_line(value["modtools"], 64, empty=False))):
        raise ValueError(INVALID)
    return {key: value[key] for key in ("timelineFormat", "modtools") if key in value}


def _read_editor(raw):
    """The exporter record of a read pack, or None: it is advisory (the install's check uses it to say a
    pack is newer), so an unreadable one counts as absent and keys this reader does not know are ignored."""
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        return None
    if not isinstance(value, dict) or not _positive(value.get("timelineFormat")):
        return None
    editor = {"timelineFormat": value["timelineFormat"]}
    if _one_line(value.get("modtools"), 64, empty=False):
        editor["modtools"] = value["modtools"]
    return editor


def _timeline(data):
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError(BAD_TIMELINE)
    data = bytes(data)
    if not data.startswith(b"UnityFS\0") or len(data) > native.MAX_TIMELINE_BYTES:
        raise ValueError(BAD_TIMELINE)
    return data


# ---------------------------------------------------------------- writer

def _literal(value):
    return "None" if value is None else repr(value)


def _legacy_txt(target, stage, source_timeline_key):
    lines = ["# MV timeline pack (elichika-mv-timeline-pack v1): legacy layout for camera_live_timeline_replacer.py.",
             "# Install the .sifasmv with Elichika's Server content > Install MV timeline pack instead when you can:",
             "# it installs a timeline per platform and region, checks it and can restore the original.",
             "# The legacy tool registers this ONE Android file for Android AND iOS in GL and JP and can only be",
             "# undone from a database backup.",
             f"live_timeline_file = {_literal(f'{target}android.unity')}",
             f"live_timeline_num = {target}",
             f"timeline = {_literal(source_timeline_key or '')}"]
    lines += [f"{name} = {_literal(stage.get(name))}" for name in STAGE_FIELDS]
    return "\n".join(lines) + "\n"


def write_pack(*, name, song, source, target_asset_id, timelines, stage=None, note="", created=None,
               target_stage=None, source_timeline_key=None, editor=None):
    """Return the bytes of a .sifasmv pack.

    ``song`` {liveId, title}; ``source`` {region, assetId}: the 3D MV the timelines were made from;
    ``target_asset_id``: the slot it is meant for; ``timelines`` {android?, ios?: plaintext UnityFS
    bytes}; ``stage``: None, or the STAGE_FIELDS to apply with the timeline: the source's five, or
    (a pack read back, e.g. to add a platform) only some, as read_pack accepts them; the install fills
    the others from the target slot's original stage. ``target_stage`` (the target slot's original
    five STAGE_FIELDS) and ``source_timeline_key`` (the source's stock timeline key, whose dependency
    rows the legacy tool copies) are only used for the legacy layout: its stage is
    ``dict(target_stage, **stage)``, the stage the install gives the target. The layout is left out
    without an Android timeline or without a complete stage that way. ``editor`` (optional) is the
    exporting MV Studio's ``{"timelineFormat": int, "modtools": str}``, written as ``mvstudio.json``."""
    if not _one_line(name, MAX_NAME, empty=False) or not _note(note):
        raise ValueError(INVALID)
    if (not isinstance(song, dict) or set(song) != {"liveId", "title"} or not _positive(song["liveId"])
            or not _one_line(song["title"], MAX_TITLE)):
        raise ValueError(INVALID)
    if (not isinstance(source, dict) or set(source) != {"region", "assetId"} or source["region"] not in REGIONS
            or not _positive(source["assetId"]) or not _positive(target_asset_id)):
        raise ValueError(INVALID)
    stage = _stage(stage, complete=False)
    editor = _editor(editor)
    if not isinstance(timelines, dict) or timelines.keys() - set(PLATFORMS):
        raise ValueError(INVALID)
    payloads = {platform: _timeline(data) for platform, data in timelines.items() if data is not None}
    if not payloads:
        raise ValueError(NO_TIMELINE)
    if created is None:
        created = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    if not _one_line(created, 64, empty=False):
        raise ValueError(INVALID)
    manifest = {"format": FORMAT, "version": VERSION, "name": name, "note": note, "created": created,
                "song": {"liveId": song["liveId"], "title": song["title"]},
                "source": {"region": source["region"], "assetId": source["assetId"]},
                "target": {"assetId": target_asset_id}, "stage": stage,
                "platforms": {platform: {"file": FILES[platform], "sha256": hashlib.sha256(data).hexdigest(),
                                         "size": len(data)} for platform, data in sorted(payloads.items())}}
    target_stage = _stage(target_stage, complete=True) if target_stage is not None else None
    if stage is not None and set(stage) == set(STAGE_FIELDS):
        legacy_stage = stage
    elif target_stage is not None:
        legacy_stage = dict(target_stage, **(stage or {}))
    else:
        legacy_stage = None
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True))
        for platform, data in sorted(payloads.items()):
            archive.writestr(FILES[platform], data)
        if editor is not None:
            archive.writestr(EDITOR, json.dumps(editor, ensure_ascii=False, sort_keys=True))
        if "android" in payloads and legacy_stage is not None:
            archive.writestr(LEGACY_TXT, _legacy_txt(target_asset_id, legacy_stage, source_timeline_key))
            archive.writestr(f"{target_asset_id}android.unity", payloads["android"])
    return buffer.getvalue()


# ---------------------------------------------------------------- reader

def _bytes(value):
    if isinstance(value, (str, Path)):
        path = Path(value)
        try:
            if path.stat().st_size > MAX_PACK_BYTES:
                raise ValueError(TOO_LARGE)
            return path.read_bytes()
        except OSError:
            raise ValueError(INVALID) from None
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise ValueError(INVALID)
    if len(value) > MAX_PACK_BYTES:
        raise ValueError(TOO_LARGE)
    return bytes(value)


def _safe_name(name):
    return (isinstance(name, str) and name and name not in (".", "..") and "/" not in name and "\\" not in name
            and ":" not in name and not any(unicodedata.category(char).startswith("C") for char in name))


def _entries(data, *, folders=False, limit=MAX_ENTRIES):
    """{name: ZipInfo} of a zip whose every entry is a plain, unique, unencrypted file name. ``folders``: old zips
    can have some, and the hidden files a Mac adds. Nothing is unpacked, so a name is only a key."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except ZIP_ERRORS:
        raise ValueError(INVALID) from None
    infos = [info for info in archive.infolist() if not folders or not (
        info.is_dir() or info.filename.startswith("__MACOSX/") or info.filename.rpartition("/")[2].startswith("._"))]
    if len(infos) > limit:
        raise ValueError(TOO_LARGE)
    entries, total = {}, 0
    for info in infos:
        parts = info.filename.split("/") if folders else [info.filename]
        if info.is_dir() or not all(map(_safe_name, parts)) or info.filename in entries:
            raise ValueError(BAD_ENTRY)
        if info.flag_bits & 0x1:
            raise ValueError(BAD_ENTRY)
        total += info.file_size
        if info.file_size > native.MAX_TIMELINE_BYTES or total > MAX_PACK_BYTES:
            raise ValueError(TOO_LARGE)
        entries[info.filename] = info
    return archive, entries


def _read_entry(archive, info, limit):
    if info.file_size > limit:
        raise ValueError(TOO_LARGE)
    try:
        with archive.open(info) as handle:
            data = handle.read(limit + 1)
    except ZIP_ERRORS:
        # A corrupt deflate stream raises zlib.error and a corrupt LZMA entry LZMAError: a damaged
        # pack, refused like any other (bz2's errors are OSError).
        raise ValueError(INVALID) from None
    if len(data) > limit or len(data) != info.file_size:
        raise ValueError(TOO_LARGE if len(data) > limit else INVALID)
    return data


def _manifest(raw):
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError(INVALID) from None
    if not isinstance(value, dict) or value.get("format") != FORMAT:
        raise ValueError(INVALID)
    if type(value.get("version")) is not int or value["version"] < 1:
        raise ValueError(INVALID)
    if value["version"] > VERSION:
        raise ValueError(NEWER)
    required = {"format", "version", "name", "note", "created", "song", "source", "target", "stage", "platforms"}
    if set(value) != required:
        raise ValueError(INVALID)
    song, source, target = value["song"], value["source"], value["target"]
    if (not _one_line(value["name"], MAX_NAME) or not _note(value["note"]) or not _one_line(value["created"], 64)
            or not isinstance(song, dict) or set(song) != {"liveId", "title"} or not _positive(song["liveId"])
            or not _one_line(song["title"], MAX_TITLE)
            or not isinstance(source, dict) or set(source) != {"region", "assetId"} or source["region"] not in REGIONS
            or not _positive(source["assetId"])
            or not isinstance(target, dict) or set(target) != {"assetId"} or not _positive(target["assetId"])):
        raise ValueError(INVALID)
    stage = _stage(value["stage"], complete=False)
    platforms = value["platforms"]
    if not isinstance(platforms, dict) or platforms.keys() - set(PLATFORMS):
        raise ValueError(INVALID)
    if not platforms:
        raise ValueError(NO_TIMELINE)
    for platform, item in platforms.items():
        if (not isinstance(item, dict) or set(item) != {"file", "sha256", "size"} or item["file"] != FILES[platform]
                or not isinstance(item["sha256"], str) or not _HEX.match(item["sha256"])
                or type(item["size"]) is not int or not 0 < item["size"] <= native.MAX_TIMELINE_BYTES):
            raise ValueError(INVALID)
    return dict(value, stage=stage)


def is_timeline_archive(archive):
    """Lightweight list-time check. read_pack still verifies payload digests and UnityFS before use."""
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES or MANIFEST not in archive.NameToInfo:
        return False
    entries = {info.filename: info for info in infos}
    if (len(entries) != len(infos) or sum(i.file_size for i in infos) > MAX_PACK_BYTES
            or any(i.flag_bits & 1 or not _safe_name(i.filename) for i in infos)):
        return False
    try:
        manifest = _manifest(_read_entry(archive, entries[MANIFEST], MAX_MANIFEST_BYTES))
        return all(item["file"] in entries and entries[item["file"]].file_size == item["size"]
                   for item in manifest["platforms"].values())
    except ZIP_ERRORS:
        return False


def read_pack(pack):
    """Read a .sifasmv (bytes or a path) into {manifest, timelines {platform: bytes}, legacy: False, editor}
    (``editor``: the exporting MV Studio's record, or None, also for a damaged or unreadable record).

    Nothing is extracted to disk and nothing in the pack is executed."""
    data = _bytes(pack)
    archive, entries = _entries(data)
    with archive:
        if MANIFEST not in entries:
            raise ValueError(INVALID)
        manifest = _manifest(_read_entry(archive, entries[MANIFEST], MAX_MANIFEST_BYTES))
        timelines = {}
        for platform, item in sorted(manifest["platforms"].items()):
            info = entries.get(item["file"])
            if info is None or info.file_size != item["size"]:
                raise ValueError(BAD_TIMELINE)
            raw = _read_entry(archive, info, native.MAX_TIMELINE_BYTES)
            if hashlib.sha256(raw).hexdigest() != item["sha256"]:
                raise ValueError(BAD_TIMELINE)
            timelines[platform] = _timeline(raw)
        info, editor = entries.get(EDITOR), None
        if info is not None and info.file_size <= MAX_EDITOR_BYTES:
            try:
                editor = _read_editor(_read_entry(archive, info, MAX_EDITOR_BYTES))
            except ValueError:  # advisory: a damaged record (a bad CRC, a corrupt stream) is absent, not a bad pack
                editor = None
    return {"manifest": manifest, "timelines": timelines, "legacy": False, "editor": editor}


def _legacy_number(value):
    # Older installers passed decimal strings straight to SQLite. Keep the modern manifest strict.
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value.strip()):
        return int(value.strip())
    return value


def _legacy_stage(values):
    """The stage fields an old livetimeline.txt sets. An empty or missing value keeps the target's original
    (the legacy tool wrote its empty defaults, which the game cannot load)."""
    stage = {}
    for name in STAGE_FIELDS:
        value = values.get(name)
        if value is None or value == "":
            continue
        stage[name] = _legacy_number(value) if name in ("live_stage_master_id", "quality_setitng_set_id") else value
    if not stage:
        return None
    try:
        return stock._stage_input(stage)
    except ValueError:
        raise ValueError(LEGACY_STAGE) from None


def read_legacy_livetimeline_zip(pack):
    """Read an old live camera timeline zip (livetimeline.txt + one .unity) into read_pack's shape.

    The txt is parsed for literal assignments only (live_install_core.parse_modinstall_txt); nothing
    in it runs. ``live_timeline_num`` is the target asset, ``timeline`` the stock key whose dependency
    rows the legacy tool copied (returned as ``legacyTimelineKey``, used to find the source MV). The
    zip names no platform: the header of its file says which game it is for."""
    from live_install_core import parse_modinstall_txt

    data = _bytes(pack)
    archive, entries = _entries(data, folders=True)
    with archive:
        values, folder = {}, ""
        for name, info in entries.items():
            if not name.lower().endswith(".txt"):
                continue
            raw_text = _read_entry(archive, info, MAX_TXT_BYTES)
            # Unrelated readmes can be in a different encoding. Never combine two install records.
            if name.rsplit("/", 1)[-1].lower() != LEGACY_TXT and b"live_timeline_file" not in raw_text:
                continue
            try:
                record = parse_modinstall_txt(raw_text.decode("utf-8-sig"))
            except (UnicodeError, MemoryError, RecursionError):
                raise ValueError(LEGACY_INVALID) from None
            if "live_timeline_file" not in record:
                continue
            if values:
                raise ValueError(LEGACY_MULTIPLE)
            values = record
            folder = name.removesuffix(name.rsplit("/", 1)[-1])
        if not values:
            raise ValueError(LEGACY_INVALID)
        target = _legacy_number(values.get("live_timeline_num"))
        if not _positive(target):
            raise ValueError(LEGACY_TARGET)
        file_name = values["live_timeline_file"]
        if not isinstance(file_name, str):
            raise ValueError(LEGACY_FILE)
        file_name = file_name.replace("\\", "/").removeprefix("./")
        # Only ZIP member keys. No filesystem lookup or basename guessing.
        if not all(_safe_name(part) for part in file_name.split("/")):
            raise ValueError(LEGACY_FILE)
        relative = file_name.removeprefix(OLD_FOLDER)
        candidates = {file_name, relative, folder + relative}.intersection(entries)
        if len(candidates) != 1:
            raise ValueError(LEGACY_FILE)
        file_name = candidates.pop()
        raw = _timeline(_read_entry(archive, entries[file_name], native.MAX_TIMELINE_BYTES))
    key = values.get("timeline")
    platform = platform_of(raw) or ("ios" if "ios" in file_name.lower() else "android")
    manifest = {"format": FORMAT, "version": VERSION, "name": file_name, "note": "", "created": None, "song": None,
                "source": None, "target": {"assetId": target}, "stage": _legacy_stage(values),
                "platforms": {platform: {"file": file_name, "sha256": hashlib.sha256(raw).hexdigest(),
                                         "size": len(raw)}},
                "legacyTimelineKey": key if isinstance(key, str) and key and len(key) <= 64 else None}
    return {"manifest": manifest, "timelines": {platform: raw}, "legacy": True, "editor": None}


def read_any(pack):
    """read_pack for a pack with a manifest, read_legacy_livetimeline_zip for an old livetimeline zip."""
    data = _bytes(pack)
    archive, entries = _entries(data, folders=True)
    archive.close()
    return read_pack(data) if MANIFEST in entries else read_legacy_livetimeline_zip(data)


def inside(pack):
    """[(name, bytes)] of the zips in a zip of several old zips or packs; [] for a pack or an old zip itself."""
    data = _bytes(pack)
    archive, entries = _entries(data, folders=True, limit=MAX_INSIDE)
    with archive:
        if MANIFEST in entries or any(name.lower().endswith((".txt", ".unity")) for name in entries):
            return []
        return [(name.rpartition("/")[2], _read_entry(archive, info, native.MAX_TIMELINE_BYTES))
                for name, info in entries.items() if name.lower().endswith((".zip", EXTENSION))]


# ---------------------------------------------------------------- install

def _regions(value):
    regions = (value,) if isinstance(value, str) else tuple(value) if isinstance(value, (list, tuple)) else ()
    if not regions or len(set(regions)) != len(regions) or any(region not in REGIONS for region in regions):
        raise ValueError(CHOOSE_REGION)
    return regions


def _names(raw):
    """(the name of the file inside a timeline, which an edit keeps, and the number of its song), as far as they are there."""
    from unity_platforms import _errors, _open

    try:
        file, = _open(raw).files()
        song = next(filter(None, (re.search(rb"so(\d{4})_", file.body(path)[:256]) for path in file.of(142))), None)  # AssetBundle
    except _errors():
        return None, None
    return file.name, song and int(song[1])


def _by_content(repo_root, region, timelines, first, target, fetch, log):
    """The 3D MV whose original an old zip's timeline was made from. Its text can name none, or the slot it is for: the old
    tool did not check. The MVs of one song share its number, so a few originals are enough to tell."""
    import mv_studio_manage as manage

    platform, raw = sorted(timelines.items())[0]
    wanted, song = _names(raw)
    if wanted is None:
        return first
    with manage._read_master(repo_root, region, catalogs=False) as database:
        known = {row[0] for row in database.execute("SELECT id FROM m_live_3d_asset")}
    candidates = [asset for asset in dict.fromkeys((first, target, *sorted(known))) if asset in known and (
        asset in (first, target) or song is not None and asset // 100 == 10000 + song)]
    missing = []
    for asset in candidates:
        try:
            originals = stock.local_originals(repo_root, region=region, asset_id=asset)
        except ValueError:
            continue
        if any(_names(original)[0] == wanted for original in originals.values()):
            return asset
        if not originals:
            missing.append(asset)
    for asset in missing if fetch is not None else ():
        try:
            original = fetch(region, asset, platform)
        except Exception as error:  # noqa: BLE001 - the provider's own refusal or a network error
            log(f"[{region}] {error}")
            continue
        if original is not None and _names(original)[0] == wanted:
            return asset
    return first


def _source_asset(repo_root, region, pack, target, fetch=None, log=lambda message: None):
    """The asset id whose TRUE stock the pack's timelines were made from, in this region."""
    import mv_studio_manage as manage

    manifest = pack["manifest"]
    if manifest.get("source"):
        source = manifest["source"]["assetId"]
        try:
            stock.describe_mv_timeline(repo_root, region=region, asset_id=source)
        except ValueError as error:
            if str(error) not in (stock.NO_TIMELINE, stock.CHOOSE_ASSET):
                raise  # e.g. incomplete databases: their own message
            raise ValueError(SOURCE_MISSING) from None
        return source
    key, first = manifest.get("legacyTimelineKey"), target
    if key:
        with manage._read_master(repo_root, region, catalogs=False) as database:
            rows = [row[0] for row in database.execute("SELECT id FROM m_live_3d_asset WHERE timeline=? ORDER BY id",
                                                       (key,))]
            if manage._table_exists(database, "main", stock.TABLE):
                rows += [row[0] for row in database.execute(
                    f"SELECT asset_id FROM {stock.TABLE} WHERE stock_key=? ORDER BY asset_id", (key,))]
        if rows:
            first = target if target in rows else rows[0]
    return _by_content(repo_root, region, pack["timelines"], first, target, fetch, log)


def plan_install(repo_root, pack, *, regions, target_asset_id=None, apply_stage=True, originals=None, log=None):
    """What install_pack would do, without writing: per region {region, assetId, sourceAssetId,
    timelineKey, platforms {platform: pack|convert}, stage (applied fields or None),
    stageWarning, usage, current}. Raises the first refusal (unknown source or target). ``originals``
    is install_pack's: the source of an old zip is found by its content."""
    if not isinstance(pack, dict):
        pack = read_any(pack)
    manifest = pack["manifest"]
    target = target_asset_id if target_asset_id is not None else manifest["target"]["assetId"]
    if not _positive(target):
        raise ValueError(CHOOSE_TARGET)
    if type(apply_stage) is not bool:
        raise ValueError(CHOOSE_TARGET)
    plans = []
    for region in _regions(regions):
        source = _source_asset(repo_root, region, pack, target, originals, log or (lambda message: None))
        current = stock.describe_mv_timeline(repo_root, region=region, asset_id=target)
        stage = manifest["stage"] if apply_stage else None
        platforms = {platform: "pack" if platform in pack["timelines"] else "convert" for platform in PLATFORMS}
        cross = source != target
        plans.append({"region": region, "assetId": target, "sourceAssetId": source, "crossSlot": cross,
                      "timelineKey": current["timelineKey"], "platforms": platforms, "stage": stage,
                      "stageWarning": cross and stage is None, "usage": current["usage"], "current": current})
    return {"name": manifest["name"], "song": manifest.get("song"), "legacy": pack.get("legacy", False),
            "packStage": manifest["stage"], "regions": plans}


def download_original(repo_root, region, asset_id, platform):
    """install_pack's ``originals`` for a server without the asset editing tools: the 3D MV's TRUE stock timeline
    from this device or the download server, or None."""
    import mv_studio_manage as manage
    from unity_platforms import _pack

    name = f"asset_{native.PLATFORMS[platform][0]}_{manage.REGIONS[region][0]}"
    with manage._read_master(repo_root, region) as database:
        key = stock._true_stock_key(database, asset_id)[1]
        row = database.execute(f"SELECT pack_name,head,size,key1,key2 FROM {name}.live_timeline WHERE asset_path=?",
                               (key,)).fetchone()
    return row and _pack(Path(repo_root).resolve(), manage._regional_root(repo_root, region) / (name + ".db"), tuple(row),
                         True, platform_of)


def _fetch_original(fetch, region, source, platform, log):
    """The source MV's TRUE stock timeline for ``platform`` from the caller's provider (plaintext UnityFS)."""
    log(f"[{region}] The original {platform} timeline of 3D {source} is not on this server: fetching it")
    if fetch is None:
        raise ValueError(ORIGINAL_UNAVAILABLE)
    try:
        raw = fetch(region, source, platform)
    except Exception as error:  # noqa: BLE001 - the provider's own refusal or a network error
        log(f"[{region}] {error}")
        raw = None
    if raw is None:
        raise ValueError(ORIGINAL_DOWNLOAD)
    try:
        return native.timeline_bytes(raw)
    except ValueError:
        raise ValueError(ORIGINAL_DOWNLOAD) from None


def _validate_region(repo_root, region, target, source, source_id, timelines, stage, fetch, log):
    """Validate one region's payloads against the source's TRUE stock. A platform whose stock pack is
    not local is fetched with ``fetch`` and validated again; returns {platform: original} fetched."""
    fetched = {}
    while True:
        try:
            stock.validate_mv_timelines(repo_root, region=region, asset_id=target, timelines=timelines,
                                        originals=fetched or None, source_asset_id=source_id, stage=stage)
            return fetched
        except native.OriginalMissing as error:
            if error.platform in fetched or error.platform not in timelines:
                raise
            fetched[error.platform] = _fetch_original(fetch, region, source, error.platform, log)


def _check_values(check, pack, region, source, log):
    """[{"platform", "text"}] of the pack's timelines the editor check could not confirm."""
    items = []
    for platform, raw in sorted(pack["timelines"].items()):
        log(f"[{region}] Checking that the {platform} timeline is one MV Studio writes")
        try:
            text = check(raw, platform, region, source, pack.get("editor"))
        except Exception as error:  # noqa: BLE001 - the check is advisory: its own failure means "not checked"
            log(f"[{region}] {error}")
            text = CHECK_FAILED
        if text:
            items.append({"platform": platform, "text": str(text)})
    return items


def _with_targets(timelines):
    """A timeline without a target platform, as some tools save it, gets the one it is meant for."""
    result = {}
    for platform, raw in timelines.items():
        result[platform] = raw
        if platform_of(raw) is None and _names(raw)[0] is not None:
            try:
                result[platform] = native.timeline_bytes(fit(raw, platform)[0])
            except CannotFit:
                pass  # the validation says what is wrong with it
    return result


def _different(timelines):
    """The names of what differs between the two timelines of a pack, or None when they are one timeline."""
    from unity_platforms import _errors, _open, _string, same_content

    if len(timelines) < 2:
        return None
    try:
        android, ios = fit(timelines["android"], "ios")[0], timelines["ios"]
        if same_content(android, ios):
            return None
        names, files = [], [list(_open(data).files()) for data in (android, ios)]
        for one, two in zip(*files):
            for path in sorted(one.objects.keys() | two.objects.keys()):
                if path in one.objects and path in two.objects and one.body(path) == two.body(path):
                    continue
                file = one if path in one.objects else two
                try:
                    body, fields = file.fields(path)
                    names.append(_string(body, fields["m_Name"]))
                except _errors():
                    pass
        return list(dict.fromkeys(name for name in names if name))
    except (CannotFit, *_errors()):
        return None  # the validation says what is wrong with them


PENLIGHT_REPAIR = "Repaired a truncated legacy penlight clip from the complete clip on the same track."


def _legacy_penlight(raw, log):
    """Repair only the identified truncated two-clip aud_01 record, never an arbitrary
    parse failure. Its second clip stops 88 bytes before the track version. The first
    clip has the complete suffix, identical to the stock track's serialization.
    The rebuilt payload still has to pass the normal stock validation before use.
    """
    import unity_platforms as unity

    try:
        bundle = unity._open(raw)
        files = list(bundle.files())
    except unity._errors():
        return raw  # The regular reader reports invalid bundles.
    if len(files) != 1:
        return raw
    file = files[0]
    for key, entry in file.objects.items():
        if entry[1] != 560 or file.kind(key) != 114:
            continue
        body = file.body(key)
        if hashlib.sha256(body).hexdigest() != "2564fe6bd3d140040d213220fa181c614e73b8c223bb406021caa3ff279d2210":
            continue
        fixed = body[:-4] + body[304:392] + body[-4:]
        edits, size = unity.packs.file_edits(file, {key: fixed}, file.platform)
        parts = unity.packs.rebuild(bundle, edits, {file.index: size} if size else {}, fast=True)
        repaired = native.timeline_bytes(b"".join(bundle.source.read(*part) if isinstance(part, tuple)
                                                  else part for part in parts))
        log(PENLIGHT_REPAIR)
        return repaired
    return raw


CAMERA_FALLBACK = "Camera conversion failed. Only the original platform was updated."
CAMERA_MISMATCH = "The base timelines do not have matching editable objects."
CAMERA_UNAVAILABLE = "The target platform’s original timeline is unavailable."
CAMERA_INVALID = "The converted camera did not pass the original MV checks."


def _transfer_camera(raw, original, target):
    """Port only edited AnimationClip and MonoBehaviour objects. Do not transplant
    shaders, textures, streaming resources or platform-specific bundle headers."""
    import unity_platforms as unity

    source_bundle, base_bundle, target_bundle = (unity._open(data) for data in (raw, original, target))
    source, = source_bundle.files()
    base, = base_bundle.files()
    dest, = target_bundle.files()
    if not (source.name == base.name == dest.name and source.objects.keys() == base.objects.keys() == dest.objects.keys()):
        raise ValueError(CAMERA_MISMATCH)
    patches = {}
    for key in source.objects:
        if source.body(key) == base.body(key):
            continue
        if (source.kind(key) not in (74, 114) or source.kind(key) != base.kind(key)
                or source.kind(key) != dest.kind(key) or base.body(key) != dest.body(key)):
            raise ValueError(CAMERA_MISMATCH)
        patches[key] = source.body(key)
    if not patches:
        return target
    edits, size = unity.packs.file_edits(dest, patches, dest.platform)
    parts = unity.packs.rebuild(target_bundle, edits, {dest.index: size} if size else {}, fast=True)
    result = native.timeline_bytes(b"".join(target_bundle.source.read(*part) if isinstance(part, tuple)
                                            else part for part in parts))
    check, = unity._open(result).files()
    if (check.platform != dest.platform or check.objects.keys() != dest.objects.keys()
            or any(check.body(key) != (patches[key] if key in patches else dest.body(key)) for key in dest.objects)):
        raise ValueError(CAMERA_INVALID)
    return result


def _legacy_other(root, item, timelines, fetched, fetch, log, warnings):
    """The source has passed validation. Only conversion and destination checks are optional.
    Database writes, cancellation and source validation stay outside this fallback."""
    import unity_platforms as unity

    region, target, source = item["region"], item["assetId"], item["sourceAssetId"]
    origin, = timelines
    other = unity.other(origin)
    source_id = source if source != target else None
    reason = CAMERA_UNAVAILABLE
    try:
        originals = stock.local_originals(root, region=region, asset_id=source)
        originals.update(fetched)
        verified = dict(fetched)
        for name in (origin, other):
            if name in originals:
                continue
            try:
                data = _fetch_original(fetch, region, source, name, log)
            except ValueError:
                # Mirror the stock validator only for platform-neutral bundles.
                # Never pass a synthesized twin as a catalogued original.
                twin = originals.get(unity.other(name))
                if not twin:
                    raise
                file, = unity._open(twin).files()
                if any(file.kind(key) in (28, 48) for key in file.objects):
                    raise
                data = native._from_other_game(bytes(twin), name)
                if not data:
                    raise
            else:
                verified[name] = data
            originals[name] = data
        reason = CAMERA_MISMATCH
        converted = _transfer_camera(timelines[origin], originals[origin], originals[other])
        reason = CAMERA_INVALID
        stock.validate_mv_timelines(root, region=region, asset_id=target, timelines={other: converted},
                                    originals=verified or None, source_asset_id=source_id, stage=item["stage"])
    except (CannotFit, *unity._errors()):
        current = item["current"]
        if current["platforms"][other] == "custom" and (current.get("source") or {}).get("assetId", target) == source:
            timelines[other] = stock.KEEP
        warnings.append({"region": region, "code": "missing-platform", "platform": other,
                         "text": CAMERA_FALLBACK, "reason": reason})
        return [], [other]
    timelines[other] = converted
    fetched.update(verified)
    return [other], []


def _made(provided, log):
    """({platform: timeline}, {platform: why not}) of the platforms the pack has no timeline for."""
    made, problems = {}, {}
    for platform in PLATFORMS:
        if platform not in provided:
            origin = next(iter(sorted(provided)))
            log(f"Making the {platform} timeline from the {origin} one")
            try:
                made[platform] = native.timeline_bytes(fit(provided[origin], platform)[0])
            except CannotFit as error:
                problems[platform] = error
                log(str(error))
    return made, problems


def install_pack(repo_root, pack, *, regions, target_asset_id=None, apply_stage=True, backup=True,
                 log=print, around_writes=None, stage_tracks=None, originals=None, check=None,
                 accept_unchecked=False, backed_up_regions=None):
    """Install an MV timeline pack (a read_pack/read_legacy_livetimeline_zip result, bytes or a path).

    Per region of ``regions`` ("gl", "jp" or both): the target slot (``target_asset_id``, default the
    manifest's) plays the pack's timelines through ``mv_studio_stock.apply_mv_timeline`` with the
    pack's source MV as ``source_asset_id`` (validated against the source's TRUE stock; the source
    must exist in that region). ``apply_stage`` (default True) applies the pack's stage; False puts
    the target's original stage back.

    Legacy cameras are validated first. Edits are transferred to the other platform's own
    stock template when possible. Only the supplied platform is installed if that conversion
    is unavailable, keeping a compatible existing edit on the other one. For MV Studio packs, a platform
    the pack has no timeline for gets the pack's other one with another target platform
    (``unity_platforms.fit``, which compares every object of the result with the given file). No original is
    needed for it. If that is not possible, it plays the source MV's original timeline (or the target's
    own stock, for a pack made from the target) and is listed in ``missing``, with a warning that says why.

    Payloads are validated against the source MV's TRUE stock timeline of each region (GL and JP
    keep the same timeline in different packs). The original of one game is enough for both. When
    neither is on this server, ``originals(region, source_asset_id, platform) -> bytes | None`` supplies
    it (modtools' ``mv_timeline_platform.template(..., download=True)``); without a provider, or when it
    gives nothing, the install is refused with ORIGINAL_UNAVAILABLE or ORIGINAL_DOWNLOAD. The fetched
    bytes go to the write as well.

    The validation checks structure (the timeline is the source MV's, with its objects, tracks and
    clips) and is the only gate: a refusal stops the install. ``check(raw, platform, region,
    source_asset_id, editor)`` (adminui's wrapper of modtools' ``mv_timeline_platform.
    check_editor_bytes`` against the source MV's TRUE stock of that platform; ``editor`` is the
    pack's exporter record or None) also looks at content: it returns None when a timeline is
    exactly what this server's MV Studio writes for its own parsed content, else the reason (a pack
    made by a newer MV Studio, data changed elsewhere, or a check that could not run). It runs on
    every timeline the pack carries, in the first region, after every region validated, but not on those of an
    old livetimeline zip, which no MV Studio wrote (a line in the log says so). A timeline it could not confirm is never refused: without
    ``accept_unchecked=True`` the install raises UncheckedValues (code UNCHECKED_VALUES, nothing
    written) so the caller can ask the user; with it, the install goes on and lists each one as an
    unchecked-values warning.

    Every payload of every region is validated before ``around_writes()`` (a context manager factory
    the caller uses to stop a managed game server, e.g. adminui's installation_server) is entered;
    the writes then run under database_maintenance.guard, one region after another. ``stage_tracks``
    (optional ``callable(bytes) -> int``) counts a timeline's stage-bound tracks for the warning.
    Returns {regions: [{region, assetId, sourceAssetId, converted, missing, stageApplied, result}],
    warnings: [{region, code, text, ...}], stageBoundTracks: int | None}; codes: missing-platform
    (+platform, note: unity_platforms' reason), different-timelines (+names), stage-not-applied (+stageBoundTracks), shared-asset (+usage), unchecked-values
    (+platform, reason), store (the store's own clean-up warnings)."""
    import database_maintenance

    if not isinstance(pack, dict):
        pack = read_any(pack)
    if type(backup) is not bool or type(accept_unchecked) is not bool:
        raise ValueError(CHOOSE_TARGET)
    log = log or (lambda message: None)
    plan = plan_install(repo_root, pack, regions=regions, target_asset_id=target_asset_id, apply_stage=apply_stage,
                        originals=originals, log=log)
    provided = _with_targets(pack["timelines"])
    if pack.get("legacy"):
        provided = {key: _legacy_penlight(raw, log) for key, raw in provided.items()}
        made, problems = {}, {}
    else:
        made, problems = _made(provided, log)
    pack = dict(pack, timelines=provided)
    jobs, warnings = [], []
    different = _different(provided)
    if different is not None:
        warnings.append({"region": plan["regions"][0]["region"], "code": "different-timelines", "names": different, "text": WARN_DIFFERENT})
    if check is not None and pack.get("legacy"):
        log(NOT_MV_STUDIO)
        check = None  # its values were never what an MV Studio writes
    tracks = None
    if stage_tracks is not None:
        try:
            tracks = max(int(stage_tracks(raw)) for raw in provided.values())
        except Exception:  # the count is advisory
            tracks = None
    for item in plan["regions"]:
        region, target, source = item["region"], item["assetId"], item["sourceAssetId"]
        timelines = {**provided, **made}
        warnings.extend({"region": region, "code": "missing-platform", "platform": platform,
                         "text": WARN_MISSING_PLATFORM, "note": error.note} for platform, error in problems.items())
        if item["stageWarning"]:
            warnings.append({"region": region, "code": "stage-not-applied", "stageBoundTracks": tracks,
                             "text": WARN_STAGE})
        if item["usage"]["rhythm"] or len(item["usage"]["mv"]) > 1:
            warnings.append({"region": region, "code": "shared-asset", "usage": item["usage"], "text": WARN_SHARED})
        source_id, stage = (source if source != target else None), item["stage"]
        log(f"[{region}] Checking the timelines against the original MV {source}")
        fetched = _validate_region(repo_root, region, target, source, source_id, timelines, stage, originals, log)
        converted, missing = sorted(made), sorted(problems)
        if pack.get("legacy") and len(provided) == 1:
            converted, missing = _legacy_other(repo_root, item, timelines, fetched, originals, log, warnings)
        jobs.append((item, timelines, source_id, stage, fetched, converted, missing))
    first = plan["regions"][0]
    unchecked = _check_values(check, pack, first["region"], first["sourceAssetId"], log) if check is not None else []
    if unchecked and not accept_unchecked:
        raise UncheckedValues(unchecked)
    warnings.extend({"region": first["region"], "code": "unchecked-values", "platform": item["platform"],
                     "reason": item["text"], "text": WARN_UNCHECKED} for item in unchecked)
    results = []
    with (around_writes() if around_writes is not None else nullcontext()):
        with database_maintenance.guard(repo_root):
            for item, timelines, source_id, stage, fetched, converted, missing in jobs:
                region, target = item["region"], item["assetId"]
                log(f"[{region}] Installing into 3D MV {target}")
                try:
                    result = stock.apply_mv_timeline(
                        repo_root, region=region, asset_id=target, timelines=timelines, expected_key=item["timelineKey"],
                        originals=fetched or None, log=log, source_asset_id=source_id, stage=stage,
                        backup=backup and (backed_up_regions is None or region not in backed_up_regions))
                    # No-op slots do not create a snapshot. The first real write must still take one.
                    if backed_up_regions is not None and result.get("backup"):
                        backed_up_regions.add(region)
                except BaseException:
                    if results:
                        log("Installed before the failure: " + ", ".join(entry["region"] for entry in results))
                    raise
                warnings.extend({"region": region, "code": "store", "text": text} for text in result["warnings"])
                results.append({"region": region, "assetId": target, "sourceAssetId": item["sourceAssetId"],
                                "converted": converted, "missing": missing, "stageApplied": stage is not None,
                                "result": result})
    return {"regions": results, "warnings": warnings, "stageBoundTracks": tracks}
