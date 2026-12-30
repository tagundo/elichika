"""Validate and install native, template-compatible MV Studio asset overrides.

Every user-facing error message raised here is a constant string listed in
``mv_studio_manage.MESSAGES`` so the tools UI can translate it.
"""

from collections import OrderedDict
from contextlib import contextmanager
from functools import lru_cache
import hashlib
import math
import os
from pathlib import Path
import re
import secrets
import stat
import struct
import tempfile
import threading
import time

from live_install_core import encrypt_bytes


PLATFORMS = {"android": ("a", 13), "ios": ("i", 9)}
# Same bound as webtools.core.mv_studio_game.MAX_ASSET_BYTES; checked before any database is opened.
MAX_TIMELINE_BYTES = 64 * 1024 * 1024
MAX_JACKET_BYTES = 2 * 1024 * 1024
JACKET_SIZE = 400
_MUSIC_CUE = re.compile(r"music_([0-9]{4,8})\Z")
_UNITYFS = b"UnityFS\0"
_CAMERA_COPIES = "The independent camera objects do not match the selected stage template."
_TOO_LARGE = "The native timeline exceeds the supported file size."
# Stored SIFAC stage takes (qa/native-mv/server/stage_timeline_takes.add_take_tracks), see _stage_takes. The budgets
# are stage_stored_takes' K2 and K4 with stage_scene_motion.MAX_KEYS (100000) and MAX_BYTES (5 MiB); never raised.
_TAKE_PREFIX = "ElichikaTake/"
_STAGE_CONTROL = "/StageEffect/Expert/Control/"
_TAKE_MAX_KEYS = 100_000
_TAKE_MAX_STREAM_BYTES = 2 * (5 << 20)
_TAKE_CURVES = {1: 3, 2: 4, 3: 3}  # transform binding attribute (localPosition, localRotation, localScale) -> curves
_NULL = {"m_FileID": 0, "m_PathID": 0}
# Face clip copies on a /Member<k>/Eye, Gaze or Mouth lane (qa/native-mv/server/sifac_port_face.grow_lanes), see
# _face_copies: lane track class -> (playable class, lane track name) and the playable fields a copy may set.
_FACE_LANES = {"MemberEyeTrack": ("MemberEyeClip", "Eye"), "MemberGazeTrack": ("MemberGazeClip", "Gaze"),
               "MemberLipSyncTrack": ("MemberLipSyncClip", "Mouth")}
_FACE_VALUES = {"MemberEyeClip": ("index", "weight"), "MemberGazeClip": ("target", "weightForDirection"),
                "MemberLipSyncClip": ("index", "weight")}
# Clips per grown lane, stock ones included. Stock face lanes hold 2..59 clips and stock lip lanes about 272-281; the
# SIFAC census (130 songs) peaks at 97 op 10 eye events and 55 op 21 gaze commands per slot.
_FACE_MAX_CLIPS = 512
_FACE_MAX_CURVE_KEYS = 1024  # keys per mix curve of a copy (the port writes at most a few dozen)
_FACE_MEMBER = re.compile(r"Member[1-9][0-9]?\Z")
# TimelineClip fields of a copy: fixed values, and the fields the writer sets per cue. Every other field equals a stock
# clip of the same lane (m_ParentTrack, m_AnimationCurves, m_ExposedParameterNames, m_Recordable, m_Version).
_FACE_FIXED = {"m_ClipIn": 0., "m_TimeScale": 1., "m_PreExtrapolationMode": 0, "m_PostExtrapolationMode": 0,
               "m_PreExtrapolationTime": 0., "m_PostExtrapolationTime": 0.}
_FACE_FREE = ("m_Start", "m_Duration", "m_EaseInDuration", "m_EaseOutDuration", "m_BlendInDuration",
              "m_BlendOutDuration", "m_MixInCurve", "m_MixOutCurve", "m_BlendInCurveMode", "m_BlendOutCurveMode",
              "m_DisplayName", "m_Asset")
_FACE_LANE_FIELDS = ("m_GameObject", "m_Script", "m_Name", "m_Parent", "m_Children")


def _read(path, suffix, limit):
    path = Path(path)
    if path.suffix.lower() != suffix:
        raise ValueError("Choose a native file of the expected type.")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(descriptor, "rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
            raise ValueError("The selected file is empty, too large or unreadable.")
        data = handle.read(before.st_size + 1)
        after = os.fstat(handle.fileno())
    if (before.st_size != len(data) or before.st_mtime_ns != after.st_mtime_ns or
            before.st_ctime_ns != after.st_ctime_ns):
        raise ValueError("The selected file changed during registration. Try again.")
    return data


@contextmanager
def pack_publication(repo_root):
    """Keep complete pack files durable before their SQLite references commit."""
    files = []

    def publish(data):
        directory = Path(repo_root).resolve() / "static"
        directory.mkdir(exist_ok=True)
        # Include random generation to avoid collisions with concurrent tools or earlier crashes.
        name = "mvstudio_" + hashlib.sha256(data).hexdigest()[:16] + "_" + secrets.token_hex(6)
        path = directory / name
        with path.open("xb") as handle:
            files.append(path)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if hasattr(os, "O_DIRECTORY"):
            for folder in (directory, directory.parent):
                descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
        return name, len(data)

    try:
        yield publish
    except BaseException:
        for path in files:
            path.unlink(missing_ok=True)
        raise


def timeline_bytes(data):
    """Cheap checks for a plaintext native timeline before any database is opened."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("Provide each native timeline as an unpacked UnityFS bundle.")
    data = bytes(data)
    if not data.startswith(_UNITYFS):
        raise ValueError("Provide each native timeline as an unpacked UnityFS bundle.")
    if len(data) > MAX_TIMELINE_BYTES:
        raise ValueError("The native timeline exceeds the supported file size.")
    return data


def _png_size(data):
    if len(data) < 33 or data[12:16] != b"IHDR" or struct.unpack(">I", data[8:12])[0] != 13:
        raise ValueError("The jacket must be a PNG or JPEG image of exactly 400x400 pixels.")
    return struct.unpack(">II", data[16:24])


def _jpeg_size(data):
    position = 2
    while position + 4 <= len(data):
        if data[position] != 0xFF:
            break
        marker = data[position + 1]
        if marker == 0xFF:
            position += 1
            continue
        position += 2
        if marker in (0x01, *range(0xD0, 0xD8)):
            continue
        if marker in (0xD9, 0xDA):
            break
        length, = struct.unpack(">H", data[position:position + 2])
        if length < 2 or position + length > len(data):
            break
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if length < 7:
                break
            height, width = struct.unpack(">HH", data[position + 3:position + 7])
            return width, height
        position += length
    raise ValueError("The jacket must be a PNG or JPEG image of exactly 400x400 pixels.")


def jacket_format(data):
    """Parse a jacket's PNG IHDR or JPEG SOF with the standard library only."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("The jacket must be a PNG or JPEG image of exactly 400x400 pixels.")
    data = bytes(data)
    if not 0 < len(data) <= MAX_JACKET_BYTES:
        raise ValueError("The jacket image must be at most 2 MiB.")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        kind, size = "png", _png_size(data)
    elif data.startswith(b"\xff\xd8"):
        kind, size = "jpeg", _jpeg_size(data)
    else:
        raise ValueError("The jacket must be a PNG or JPEG image of exactly 400x400 pixels.")
    if tuple(size) != (JACKET_SIZE, JACKET_SIZE):
        raise ValueError("The jacket must be a PNG or JPEG image of exactly 400x400 pixels.")
    return kind


def audio_cue(acb, awb):
    """Inspect and fully decode one standalone CRI cue sheet; return its sheet name."""
    if not isinstance(acb, (bytes, bytearray)) or awb is not None and not isinstance(awb, (bytes, bytearray)):
        raise ValueError("Provide the song audio as an ACB cue sheet with its optional AWB bank.")
    from webtools.core import cri_audio_decode as cri

    acb, awb = bytes(acb), (bytes(awb) if awb is not None else None)
    if not 0 < len(acb) <= cri.MAX_ACB_BYTES or awb is not None and not 0 < len(awb) <= min(cri.MAX_AWB_BYTES,
                                                                                           MAX_TIMELINE_BYTES):
        raise ValueError("The audio cue sheet or bank is empty or too large.")
    try:
        audio = cri.inspect_cues(acb)
        sheet = audio["sheet"]
        cues = audio["cues"]
        if (not isinstance(sheet, str) or len(cues) != 1 or cues[0]["name"] != sheet
                or len(cues[0]["waveforms"]) != 1):
            raise ValueError("Provide an ACB containing one playable cue with the same name as the sheet.")
        if cues[0]["waveforms"][0]["streaming"] != (awb is not None):
            raise ValueError("Provide the matching AWB for a streaming cue, or only the ACB for an embedded cue.")
        with tempfile.TemporaryDirectory(prefix="mv-studio-audio-") as folder:
            cri.decode_cue(acb, awb, sheet, Path(folder) / "check.wav")
    except cri.AudioDecodeError as error:
        raise ValueError("The audio cue could not be read or decoded.") from error
    return sheet


def prepare_audio(acb_path, awb_path):
    """Read and decode the exact standalone CRI cue before changing a catalog."""
    if acb_path is None:
        if awb_path is not None:
            raise ValueError("Choose the ACB cue sheet for this AWB bank.")
        return None
    from webtools.core import cri_audio_decode as cri

    acb = _read(acb_path, ".acb", cri.MAX_ACB_BYTES)
    awb = _read(awb_path, ".awb", min(cri.MAX_AWB_BYTES, MAX_TIMELINE_BYTES)) if awb_path is not None else None
    sheet = audio_cue(acb, awb)
    match = _MUSIC_CUE.fullmatch(sheet)
    if match is None or int(match[1]) == 0:
        raise ValueError("The CRI sheet must use an unused music_XXXX game cue name.")
    return sheet, int(match[1]), acb, awb


def _timeline(data, platform, deadline):
    if not data.startswith(_UNITYFS):
        raise ValueError("Provide each native timeline as an unpacked UnityFS bundle.")
    import UnityPy
    from webtools.core.model_viewer import _normalized_bundle, _preflight_bundle

    _, layout = _preflight_bundle(data, _with_layout=True)
    environment = UnityPy.load(_normalized_bundle(data, layout, deadline))
    assets = list(environment.assets)
    if len(assets) != 1 or int(assets[0].target_platform) != platform:
        raise ValueError("The timeline must use the native format of its selected platform.")
    asset = assets[0]
    bundles = [obj for obj in asset.objects.values() if obj.type.name == "AssetBundle"]
    if len(bundles) != 1:
        raise ValueError("The selected Unity file has no unique native timeline container.")
    bundle = bundles[0].read()
    if not bundle.m_Container:
        raise ValueError("The selected Unity timeline container is empty.")
    return environment.file, asset, bundles[0]


def _schema(obj):
    item = obj.serialized_type
    tree = tuple((node.m_Level, node.m_Type, node.m_Name, node.m_ByteSize, node.m_Index,
                  node.m_MetaFlag, node.m_TypeFlags, node.m_Version, node.m_VariableCount,
                  node.m_RefTypeHash) for node in item.node.traverse()) if item.node is not None else None
    return obj.type, item.is_stripped_type, item.script_id, item.old_type_hash, tree


def _file_identity(asset):
    return (asset.name, asset.unity_version, asset.header.version, asset.header.endian,
            tuple((entry.path, entry.temp_empty, entry.type, entry.guid) for entry in asset.externals))


def _resources(bundle, asset):
    return {name: (entry.flags, bytes(entry.bytes)) for name, entry in bundle.files.items() if entry is not asset}


def _references(value):
    if isinstance(value, dict):
        if set(value) == {"m_FileID", "m_PathID"}:
            yield value["m_FileID"], value["m_PathID"]
        else:
            for item in value.values():
                yield from _references(item)
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from _references(item)


def _preloads(additions, stock_container, mod_container):
    """The container may only append one local preload entry per new object (face clip copies, stored stage takes,
    camera copies), in any order."""
    from webtools.core.mv_studio_timeline import extend_camera_preloads

    expected = stock_container.read_typetree(check_read=True)
    actual = mod_container.read_typetree(check_read=True)
    table = actual["m_PreloadTable"][len(expected["m_PreloadTable"]):]
    if (len(table) != len(additions) or {ptr["m_PathID"] for ptr in table} != additions
            or any(ptr["m_FileID"] for ptr in table)):
        raise ValueError(_CAMERA_COPIES)
    extend_camera_preloads(expected, table)
    if actual != expected:
        raise ValueError(_CAMERA_COPIES)


def _local(pointer):
    if isinstance(pointer, dict) and pointer.get("m_FileID") == 0 and pointer.get("m_PathID"):
        return pointer["m_PathID"]
    return None


def _without(tree, *keys):
    return {key: value for key, value in tree.items() if key not in keys}


def _stream_records(streamed):
    """Records of a packed streamed clip, checked against the stage_timeline_transforms.stream_motion layout: frames of
    (f32 time, u32 count, count x (u32 curve < curveCount, 4 f32 coefficients)) in time order, ending with exactly one
    (inf, 0) frame."""
    words, curves = streamed["data"], streamed["curveCount"]
    raw = struct.pack(f"<{len(words)}I", *words)
    position = records = 0
    last = -math.inf
    while position + 8 <= len(raw):
        stamp, count = struct.unpack_from("<fI", raw, position)
        position += 8
        if not stamp >= last:
            break
        if stamp == math.inf:
            if count == 0 and position == len(raw):
                return records
            break
        if (position + 20 * count > len(raw)
                or any(index >= curves for index in struct.unpack_from(f"<{5 * count}I", raw, position)[::5])):
            break
        last, position, records = stamp, position + 20 * count, records + count
    raise ValueError(_CAMERA_COPIES)


def _take_clip(clip, stage, properties):
    """Stream bytes of one stored take clip: a copy of the stage slot's AnimationClip (stage_timeline_takes._fill_clip)
    with its own name, packed keys, stop time, end values, muscle clip size and transform bindings, every one a stage
    property the slot clip binds too, and no reference but null ones."""
    muscle, base = clip["m_MuscleClip"], stage["m_MuscleClip"]
    data, base_data = muscle["m_Clip"]["data"], base["m_Clip"]["data"]
    constant, base_constant = clip["m_ClipBindingConstant"], stage["m_ClipBindingConstant"]
    streamed = data["m_StreamedClip"]
    bindings = constant["genericBindings"]
    bound = [(row["path"], row["attribute"]) for row in bindings]
    size = clip["m_MuscleClipSize"]
    if (_without(clip, "m_Name", "m_MuscleClip", "m_ClipBindingConstant", "m_MuscleClipSize")
            != _without(stage, "m_Name", "m_MuscleClip", "m_ClipBindingConstant", "m_MuscleClipSize")
            or _without(muscle, "m_Clip", "m_StopTime", "m_ValueArrayDelta")
            != _without(base, "m_Clip", "m_StopTime", "m_ValueArrayDelta")
            or _without(muscle["m_Clip"], "data") != _without(base["m_Clip"], "data")
            or _without(data, "m_StreamedClip") != _without(base_data, "m_StreamedClip")
            or _without(constant, "genericBindings") != _without(base_constant, "genericBindings")
            or not isinstance(clip["m_Name"], str) or set(_references(clip)) - {(0, 0)}
            or not bound or len(set(bound)) != len(bound) or not set(bound) <= properties
            or any(row != {**row, "script": _NULL, "typeID": 4, "customType": 0, "isPPtrCurve": 0} for row in bindings)
            or streamed["curveCount"] != sum(_TAKE_CURVES[attribute] for _, attribute in bound)
            or len(muscle["m_ValueArrayDelta"]) != streamed["curveCount"]
            or not (isinstance(muscle["m_StopTime"], float) and 0 < muscle["m_StopTime"] < math.inf)
            or not (isinstance(size, int) and 4 * len(streamed["data"]) <= size <= MAX_TIMELINE_BYTES)):
        raise ValueError(_CAMERA_COPIES)
    # K2: every streamed record less at most three per curve (stream_motion's sentinel and two edge keys).
    if _stream_records(streamed) > _TAKE_MAX_KEYS + 3 * streamed["curveCount"]:
        raise ValueError(_TOO_LARGE)
    return 4 * len(streamed["data"])


def _stage_takes(stock, mod, additions, deadline):
    """The stored SIFAC stage take objects among ``additions`` and the new references they need:
    ({path ids}, {stage track path id: {(0, take track path id)}}), or (set(), {}) without stage take tracks.

    Accepted exactly (stage_timeline_takes.add_take_tracks):
    - the stage track is the template's stage animation slot (sifac_port_group_timeline.stage_clip_slot, checked on
      this timeline: the one AnimationTrack under /StageEffect/Expert/Control/ that one binding row binds to an
      Animator by path and that holds one clip, a stock AnimationPlayableAsset of a stock AnimationClip); it had no
      children in the stock and now has only new take tracks; no binding row addresses anything below it; track
      paths run through stock tracks only (a parent chain looping or reaching a new object is refused), so the work
      is bounded by the template, and the deadline is checked per object, stock track and take track;
    - each take track: a copy of the stage track named ElichikaTake/..., parent the stage track, no children,
      unmuted, unlocked, no infinite clip, one or more TimelineClips;
    - each TimelineClip: a copy of the stage track's clip with Hold pre/post extrapolation, no ease or blend, finite
      non-negative start, clip-in and pre-extrapolation time, a non-negative post-extrapolation time, a positive
      time scale, ending by the stage clip's end, parent its take track, holding one new AnimationPlayableAsset that
      no other TimelineClip holds;
    - each playable: a copy of the stage track's playable (any name) pointing at a new AnimationClip that only
      playables of the same take track use;
    - each clip: ``_take_clip``; K2 per clip, K4 for the stage clip and every take clip together.
    Every other new object is left to the camera copy rule, every other reference to the existing checks."""
    if not additions:
        return set(), {}
    parents = []
    for path, old in stock.objects.items():
        new = mod.objects[path]
        if new.type.name != "MonoBehaviour" or new.get_raw_data() == old.get_raw_data():
            continue
        children = new.read_typetree(check_read=True).get("m_Children")
        if isinstance(children, list) and any(_local(child) in additions for child in children):
            parents.append(path)
    if not parents:
        return set(), {}
    from webtools.core.model_viewer import _remaining

    if len(parents) != 1:
        raise ValueError(_CAMERA_COPIES)
    slot, = parents
    scripts = {path: obj.read_typetree(check_read=True)["m_ClassName"]
               for path, obj in mod.objects.items() if obj.type.name == "MonoScript"}
    trees, names = {}, {}
    for path, obj in mod.objects.items():
        if obj.type.name == "MonoBehaviour":
            _remaining(deadline)
            try:
                trees[path] = obj.read_typetree(check_read=True)
            except (ValueError, KeyError, TypeError):
                continue
            names[path] = scripts.get(_local(trees[path].get("m_Script")))
    tracks = {path: tree for path, tree in trees.items()
              if {"m_Muted", "m_Clips", "m_Parent", "m_Children"} <= tree.keys()}
    if slot not in tracks:
        raise ValueError(_CAMERA_COPIES)
    takes = [_local(child) for child in tracks[slot]["m_Children"]]
    members = set(takes)
    if (stock.objects[slot].read_typetree(check_read=True)["m_Children"] != []
            or len(members) != len(takes) or not members <= additions):
        raise ValueError(_CAMERA_COPIES)

    def track_path(path):
        """A stock track's path. Only stock tracks are walked (the template bounds the work): a parent chain that
        reaches a new object, which the writer never makes, or loops is refused."""
        parts, seen = [], set()
        while path in tracks:
            if path in seen or path not in stock.objects:
                raise ValueError(_CAMERA_COPIES)
            seen.add(path)
            parts.append(tracks[path]["m_Name"])
            path = _local(tracks[path]["m_Parent"])
        if path in additions or not all(isinstance(part, str) for part in parts):
            raise ValueError(_CAMERA_COPIES)
        return "/" + "/".join(reversed(parts))

    infos = [path for path, name in names.items() if name == "TimelineAssetBindingInfo"]
    if len(infos) != 1:
        raise ValueError(_CAMERA_COPIES)
    rows = trees[infos[0]]["bindingInfos"]
    rows_at = {}
    for row in rows:
        rows_at.setdefault(row["playableAssetPath"], []).append(row)
    found = []
    for path, tree in tracks.items():
        if path not in stock.objects:
            continue  # the stage slot is a stock track; a new track is only accepted as a take track below
        _remaining(deadline)
        where = track_path(path)
        if (names.get(path) != "AnimationTrack" or not where.startswith(_STAGE_CONTROL) or len(tree["m_Clips"]) != 1
                or any(_local(child) not in members for child in tree["m_Children"])):
            continue
        bound = rows_at.get(where, [])
        if (len(bound) != 1 or bound[0]["bindReferenceType"] != 0
                or not bound[0]["bindObjectTypeName"].startswith("UnityEngine.Animator, ")):
            continue
        playable = trees.get(_local(tree["m_Clips"][0]["m_Asset"]))
        clip = mod.objects.get(_local(playable.get("m_Clip"))) if playable is not None else None
        if clip is not None and clip.type.name == "AnimationClip":
            found.append(path)
    if found != [slot]:
        raise ValueError(_CAMERA_COPIES)
    slot_tree = tracks[slot]
    item, = slot_tree["m_Clips"]
    slot_playable = _local(item["m_Asset"])
    stage_clip = _local(trees[slot_playable]["m_Clip"])
    below = track_path(slot) + "/"
    if (names.get(slot_playable) != "AnimationPlayableAsset" or slot_playable not in stock.objects
            or stage_clip not in stock.objects or any(row["playableAssetPath"].startswith(below) for row in rows)):
        raise ValueError(_CAMERA_COPIES)
    stage = mod.objects[stage_clip].read_typetree(check_read=True)
    properties = {(row["path"], row["attribute"]) for row in stage["m_ClipBindingConstant"]["genericBindings"]
                  if row["typeID"] == 4 and row["attribute"] in _TAKE_CURVES}
    end = item["m_Start"] + item["m_Duration"]
    free = ("m_Start", "m_ClipIn", "m_Asset", "m_Duration", "m_TimeScale", "m_ParentTrack", "m_PreExtrapolationTime",
            "m_PostExtrapolationTime", "m_DisplayName")
    fixed = {"m_EaseInDuration": 0., "m_EaseOutDuration": 0., "m_BlendInDuration": -1., "m_BlendOutDuration": -1.,
             "m_PreExtrapolationMode": 1, "m_PostExtrapolationMode": 1}
    playables, clips = {}, {}
    for track in takes:
        _remaining(deadline)
        tree = trees.get(track)
        if (tree is None or _schema(mod.objects[track]) != _schema(mod.objects[slot])
                or not isinstance(tree.get("m_Name"), str) or not tree["m_Name"].startswith(_TAKE_PREFIX)
                or not isinstance(tree.get("m_Clips"), list) or not tree["m_Clips"]
                or tree != {**slot_tree, "m_Name": tree["m_Name"], "m_Parent": {"m_FileID": 0, "m_PathID": slot},
                            "m_Children": [], "m_Clips": tree["m_Clips"], "m_Muted": 0, "m_Locked": 0,
                            "m_AnimClip": _NULL}):
            raise ValueError(_CAMERA_COPIES)
        for row in tree["m_Clips"]:
            if not isinstance(row, dict) or row.keys() != item.keys():
                raise ValueError(_CAMERA_COPIES)
            start, duration, clip_in, scale, pre, post = (row[key] for key in (
                "m_Start", "m_Duration", "m_ClipIn", "m_TimeScale", "m_PreExtrapolationTime",
                "m_PostExtrapolationTime"))
            playable = _local(row["m_Asset"])
            if (row != {**item, **fixed, **{key: row[key] for key in free}}
                    or row["m_ParentTrack"] != {"m_FileID": 0, "m_PathID": track}
                    or not isinstance(row["m_DisplayName"], str)
                    or not all(isinstance(value, float) for value in (start, duration, clip_in, scale, pre, post))
                    or not all(0 <= value < math.inf for value in (start, duration, clip_in, pre))
                    or not 0 < scale < math.inf or not post >= 0 or start + duration > end
                    or playable not in additions or playable in playables or playable in members or playable in clips):
                raise ValueError(_CAMERA_COPIES)
            asset = trees.get(playable)
            if (asset is None or _schema(mod.objects[playable]) != _schema(mod.objects[slot_playable])
                    or not isinstance(asset.get("m_Name"), str)
                    or asset != {**trees[slot_playable], "m_Clip": asset.get("m_Clip"), "m_Name": asset["m_Name"]}):
                raise ValueError(_CAMERA_COPIES)
            clip = _local(asset["m_Clip"])
            if (clip not in additions or clip in playables or clip in members
                    or clips.setdefault(clip, track) != track):
                raise ValueError(_CAMERA_COPIES)
            playables[playable] = track
    total = 4 * len(stage["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]["data"])
    for clip in clips:
        _remaining(deadline)
        if (clip in playables or mod.objects[clip].type.name != "AnimationClip"
                or _schema(mod.objects[clip]) != _schema(mod.objects[stage_clip])):
            raise ValueError(_CAMERA_COPIES)
        total += _take_clip(mod.objects[clip].read_typetree(check_read=True), stage, properties)
        if total > _TAKE_MAX_STREAM_BYTES:  # K4
            raise ValueError(_TOO_LARGE)
    return members | set(playables) | set(clips), {slot: {(0, track) for track in takes}}


def _finite(value, low):
    return type(value) in (int, float) and low <= value < math.inf


def _face_copies(stock, mod, additions, deadline):
    """The face clip copies among ``additions`` and the new references they need:
    ({playable path ids}, {lane path id: {(0, playable path id)}}), or (set(), {}) without face clip copies.

    A lane is a stock MonoBehaviour whose bytes changed and whose m_Clips points at a new object. Accepted exactly
    (qa/native-mv/server/sifac_port_face.grow_lanes):
    - the lane's stock class (its stock MonoScript's m_ClassName) is MemberEyeTrack, MemberGazeTrack or MemberLipSyncTrack; any
      other class is left to the camera copy rule, which refuses it. It is the stock track /Member<k>/Eye, /Member<k>/Mouth or
      /Member<k>/Gaze (its name; its stock parent a GroupTrack Member<k> under the TimelineAsset), keeps its stock
      m_GameObject, m_Script, m_Name, m_Parent and m_Children, and had at least one clip in the stock;
    - its m_Clips are the stock clips (the same playables, in order) followed by the copies, at most _FACE_MAX_CLIPS
      in all. On Mouth, insertions can be interleaved in playback order, preserving stock playable order;
    - each copy TimelineClip: the keys of a stock clip; every field but _FACE_FREE and _FACE_FIXED, and the mix
      curves but their keys, equal to a stock clip of the lane (so m_ParentTrack is the lane); _FACE_FIXED exactly;
      start, duration and eases finite and >= 0, blends finite and >= -1, curve modes 0 or 1, at most
      _FACE_MAX_CURVE_KEYS finite mix curve keys, a display name of at most 240 characters; its playable a new
      object that no other clip holds;
    - each copy playable: a MonoBehaviour of the lane's playable class whose serialized type and tree equal a stock
      playable of the lane but the _FACE_VALUES fields (so m_Script, m_GameObject and m_Name are pinned and nothing
      else is referenced); index or target an int >= 0, weight or weightForDirection in [0, 1].
    The deadline is checked per lane and per copy. Every other new object is left to the stored take and camera copy
    rules, every other reference to the existing checks."""
    if not additions:
        return set(), {}
    lanes = []
    for path, old in stock.objects.items():
        new = mod.objects[path]
        if new.type.name != "MonoBehaviour" or new.get_raw_data() == old.get_raw_data():
            continue
        clips = new.read_typetree(check_read=True).get("m_Clips")
        if isinstance(clips, list) and any(isinstance(row, dict) and _local(row.get("m_Asset")) in additions
                                           for row in clips):
            lanes.append(path)
    if not lanes:
        return set(), {}
    from webtools.core.model_viewer import _remaining

    def stock_tree(path):
        obj = stock.objects.get(path)
        return obj.read_typetree(check_read=True) if obj is not None and obj.type.name == "MonoBehaviour" else None

    scripts = {}

    def class_name(tree):
        path = _local(tree.get("m_Script")) if isinstance(tree, dict) else None
        if path not in scripts:
            script = stock.objects.get(path)
            scripts[path] = (script.read_typetree(check_read=True)["m_ClassName"]
                             if script is not None and script.type.name == "MonoScript" else None)
        return scripts[path]

    accepted, references = set(), {}
    for lane in lanes:
        _remaining(deadline)
        before = stock_tree(lane)
        kind = class_name(before)
        if kind not in _FACE_LANES:
            continue  # the camera copy rule decides (and refuses anything but an AnimationTrack)
        playable_class, lane_name = _FACE_LANES[kind]
        values = _FACE_VALUES[playable_class]
        after = mod.objects[lane].read_typetree(check_read=True)
        parent = stock_tree(_local(before.get("m_Parent")))
        root = stock_tree(_local(parent.get("m_Parent"))) if parent is not None else None
        original, clips = before["m_Clips"], after["m_Clips"]
        if playable_class == "MemberLipSyncClip":
            # A new pose can fall between two lyric syllables. Partition for validation only.
            if len(clips) > _FACE_MAX_CLIPS:
                raise ValueError(_CAMERA_COPIES)
            clips = sorted(clips, key=lambda c: _local(c.get("m_Asset")) in additions)
        if (before.get("m_Name") != lane_name or class_name(parent) != "GroupTrack"
                or not isinstance(parent.get("m_Name"), str) or not _FACE_MEMBER.match(parent["m_Name"])
                or class_name(root) != "TimelineAsset"
                or any(after.get(key) != before.get(key) for key in _FACE_LANE_FIELDS)
                or not original or not len(original) < len(clips) <= _FACE_MAX_CLIPS
                or [_local(row.get("m_Asset")) for row in clips[:len(original)]]
                != [_local(row["m_Asset"]) for row in original]):
            raise ValueError(_CAMERA_COPIES)
        shapes, playables = [], []
        for row in original:
            shape = _without(row, *_FACE_FREE, *_FACE_FIXED)
            shape.update({curve: _without(row[curve], "m_Curve") for curve in ("m_MixInCurve", "m_MixOutCurve")})
            if shape not in shapes:
                shapes.append(shape)
            asset = stock.objects.get(_local(row["m_Asset"]))
            if asset is not None and asset.type.name == "MonoBehaviour":
                tree = asset.read_typetree(check_read=True)
                if class_name(tree) == playable_class:
                    playable = (_schema(asset), _without(tree, *values))
                    if playable not in playables:
                        playables.append(playable)
        copies = set()
        for row in clips[len(original):]:
            _remaining(deadline)
            if not isinstance(row, dict) or row.keys() != original[0].keys():
                raise ValueError(_CAMERA_COPIES)
            shape = _without(row, *_FACE_FREE, *_FACE_FIXED)
            shape.update({curve: _without(row[curve], "m_Curve") for curve in ("m_MixInCurve", "m_MixOutCurve")})
            curves = [row[curve]["m_Curve"] for curve in ("m_MixInCurve", "m_MixOutCurve")]
            playable = _local(row["m_Asset"])
            if (shape not in shapes or any(row[key] != value for key, value in _FACE_FIXED.items())
                    or not all(_finite(row[key], 0) for key in ("m_Start", "m_Duration", "m_EaseInDuration",
                                                                  "m_EaseOutDuration"))
                    or not all(_finite(row[key], -1) for key in ("m_BlendInDuration", "m_BlendOutDuration"))
                    or row["m_BlendInCurveMode"] not in (0, 1) or row["m_BlendOutCurveMode"] not in (0, 1)
                    or not isinstance(row["m_DisplayName"], str) or len(row["m_DisplayName"]) > 240
                    or any(not isinstance(keys, list) or len(keys) > _FACE_MAX_CURVE_KEYS
                           or not all(isinstance(key, dict) and all(
                               type(number) in (int, float) and math.isfinite(number) for number in key.values())
                                      for key in keys) for keys in curves)
                    or playable not in additions or playable in copies or playable in accepted
                    or mod.objects[playable].type.name != "MonoBehaviour"):
                raise ValueError(_CAMERA_COPIES)
            asset = mod.objects[playable]
            tree = asset.read_typetree(check_read=True)
            index, weight = (tree.get(key) for key in values)
            if ((_schema(asset), _without(tree, *values)) not in playables or type(index) is not int or index < 0
                    or not _finite(weight, 0) or weight > 1):
                raise ValueError(_CAMERA_COPIES)
            if playable_class == "MemberLipSyncClip" and (index not in (1, 2, 3, 4, 5, 6, 8)
                                                          or tree.get("paramName") != "a"):
                raise ValueError(_CAMERA_COPIES)
            copies.add(playable)
        accepted |= copies
        references[lane] = {(0, playable) for playable in copies}
    return accepted, references


def _camera_copies(stock, mod, additions):
    """Validate new local camera objects against their stock track and source types."""
    if not additions:
        return {}
    from webtools.core.mv_studio_timeline import _camera_sample_order

    def local(pointer):
        return pointer["m_PathID"] if pointer and pointer["m_FileID"] == 0 else None

    @lru_cache(maxsize=None)
    def script_name(path):
        script = stock.objects.get(path)
        return script.read_typetree()["m_ClassName"] if script and script.type.name == "MonoScript" else None

    def class_name(tree):
        return script_name(local(tree.get("m_Script")))

    def slots(tree):
        return {local(clip.get("m_Asset")) for clip in tree.get("m_Clips", ())}

    @lru_cache(maxsize=None)
    def stock_camera(path):
        asset = stock.objects.get(path)
        if not asset or asset.type.name != "MonoBehaviour":
            return None
        tree = asset.read_typetree(check_read=True)
        animation = stock.objects.get(local(tree.get("m_Clip")))
        if class_name(tree) != "AnimationPlayableAsset" or not animation or animation.type.name != "AnimationClip":
            return None
        source = animation.read_typetree(check_read=True)
        try:
            _camera_sample_order(source)
        except (ValueError, KeyError, TypeError):
            return None
        return asset, tree, animation, source

    def camera_metadata(tree):
        # The writer only updates packed motion, stop time and the allocated muscle clip size.
        fields = {key: value for key, value in tree.items() if key not in ("m_MuscleClip", "m_MuscleClipSize")}
        muscle = tree["m_MuscleClip"]
        return fields, {key: value for key, value in muscle.items() if key not in ("m_Clip", "m_StopTime")}

    def check_copy(playable, candidates):
        edited = mod.objects[playable]
        tree = edited.read_typetree(check_read=True)
        clip = local(tree.get("m_Clip"))
        if clip not in additions or clip in owned or mod.objects[clip].type.name != "AnimationClip":
            raise ValueError(_CAMERA_COPIES)
        camera = mod.objects[clip].read_typetree(check_read=True)
        _camera_sample_order(camera)
        references, metadata = set(_references(camera)), camera_metadata(camera)
        for path in candidates:
            original = stock_camera(path)
            if original is None:
                continue
            asset, original_tree, animation, source = original
            if ({**original_tree, "m_Clip": tree["m_Clip"]} == tree and _schema(edited) == _schema(asset)
                    and _schema(mod.objects[clip]) == _schema(animation) and metadata == camera_metadata(source)
                    and references <= set(_references(source))):
                owned.update((playable, clip))
                return
        raise ValueError(_CAMERA_COPIES)

    owned = set()
    allowed = {}
    for path, old in stock.objects.items():
        new = mod.objects[path]
        if new.type.name != "MonoBehaviour" or new.get_raw_data() == old.get_raw_data():
            continue
        after = new.read_typetree(check_read=True)
        copies = slots(after) & additions
        if not copies:
            continue
        before = old.read_typetree(check_read=True)
        if class_name(before) != "AnimationTrack":
            raise ValueError(_CAMERA_COPIES)
        references = tuple(_references(after))
        for playable in sorted(copies):
            edited = mod.objects[playable]
            if playable in owned or edited.type.name != "MonoBehaviour":
                raise ValueError(_CAMERA_COPIES)
            check_copy(playable, slots(before))
            if references.count((0, playable)) != sum(local(item.get("m_Asset")) == playable for item in after["m_Clips"]):
                raise ValueError(_CAMERA_COPIES)
            allowed.setdefault(path, set()).add((0, playable))
    # Deleting a shot from a previously baked bundle can leave its preloaded pair unused.
    orphans = [path for path in additions - owned if mod.objects[path].type.name == "MonoBehaviour"]
    if orphans:
        source_slots = set()
        for obj in stock.objects.values():
            if obj.type.name != "MonoBehaviour":
                continue
            try:
                before = obj.read_typetree(check_read=True)
            except (ValueError, KeyError, TypeError):
                continue
            if class_name(before) == "AnimationTrack":
                source_slots.update(slots(before))
        for playable in sorted(orphans):
            check_copy(playable, source_slots)
    if owned != additions:
        raise ValueError(_CAMERA_COPIES)
    return allowed


def _validate_timeline(raw, original, platform, deadline):
    """Validate a native timeline against its stock template. New objects are accepted only as face clip copies
    (_face_copies), stored stage takes (_stage_takes) or camera copies (_camera_copies), in that order, each rule
    seeing only what the earlier ones left. Returns {"faces": {lane path id: [copy playable path ids]}, "takes": n,
    "cameras": n}; raises ValueError with a MESSAGES text."""
    try:
        mod_bundle, mod, mod_container = _timeline(raw, platform, deadline)
        stock_bundle, stock, stock_container = _timeline(original, platform, deadline)
        if (_file_identity(mod) != _file_identity(stock) or not stock.objects.keys() <= mod.objects.keys() or
                mod_container.path_id != stock_container.path_id or
                _resources(mod_bundle, mod) != _resources(stock_bundle, stock)):
            raise ValueError("The native timeline and its dependencies must match the selected stage template.")
        additions = mod.objects.keys() - stock.objects.keys()
        if len(additions) > 2 * 4096:
            raise ValueError(_CAMERA_COPIES)
        if additions:
            _preloads(additions, stock_container, mod_container)
        faces, new_refs = _face_copies(stock, mod, additions, deadline)
        summary = {"faces": {lane: sorted(path for _, path in refs) for lane, refs in sorted(new_refs.items())}}
        takes, take_refs = _stage_takes(stock, mod, additions - faces, deadline)
        for path_id, references in take_refs.items():
            new_refs.setdefault(path_id, set()).update(references)
        cameras = additions - takes - faces
        summary.update(takes=len(takes), cameras=len(cameras))
        if len(cameras) % 2:
            raise ValueError(_CAMERA_COPIES)
        for path_id, references in _camera_copies(stock, mod, cameras).items():
            new_refs.setdefault(path_id, set()).update(references)
        schemas = set()
        for path_id, native in stock.objects.items():
            edited = mod.objects[path_id]
            pair = id(edited.serialized_type), id(native.serialized_type)
            if pair not in schemas:
                if _schema(edited) != _schema(native):
                    raise ValueError("The timeline changes a serialized game type used by the stage.")
                schemas.add(pair)
            if edited.get_raw_data() == native.get_raw_data():
                continue
            if additions and path_id == mod_container.path_id:
                continue  # _preloads verified the complete container.
            if edited.type.name not in ("MonoBehaviour", "AnimationClip"):
                raise ValueError("The timeline changes native container, script or resource data.")
            edited_refs = set(_references(edited.read_typetree(check_read=True)))
            original_refs = set(_references(native.read_typetree(check_read=True)))
            for file_id, target in edited_refs - original_refs:
                if (file_id or (target and target not in mod.objects)
                        or (target in additions and (file_id, target) not in new_refs.get(path_id, ()))):
                    raise ValueError("The timeline introduces a reference outside the selected stage template.")
        return summary
    except (ImportError, ValueError):
        raise
    except Exception as error:
        raise ValueError("The native Unity timeline could not be read against the selected stage template.") from error


NEEDS_EDITOR = "This timeline has new camera or face clips. Checking them needs the asset editing tools (modtools) and UnityPy."


def _difference(raw, original, platform):
    """Why ``raw`` is not the timeline ``original`` with other values in its clips and behaviours, or None."""
    from unity_platforms import _open

    mod_bundle, stock_bundle = _open(raw), _open(original)
    mods, stocks = list(mod_bundle.files()), list(stock_bundle.files())
    if any(file.platform != platform for file in mods):
        return "The timeline must use the native format of its selected platform."
    resources = [[(name, bundle.read(offset, size)) for index, (offset, size, _, name) in enumerate(bundle.nodes)
                  if index not in {file.index for file in files}] for bundle, files in ((mod_bundle, mods), (stock_bundle, stocks))]
    if (resources[0] != resources[1] or [(file.name, file.unity, file.externals) for file in mods]
            != [(file.name, file.unity, file.externals) for file in stocks]
            or any(not stock.objects.keys() <= mod.objects.keys() for mod, stock in zip(mods, stocks))):
        return "The native timeline and its dependencies must match the selected stage template."
    for mod, stock in zip(mods, stocks):
        if len(mod.objects) != len(stock.objects):
            return NEEDS_EDITOR
        for path in stock.objects:
            kinds = [file.types[file.objects[path][2]][:2] for file in (mod, stock)]  # the class and its hash
            if kinds[0] != kinds[1]:
                return "The timeline changes a serialized game type used by the stage."
            if mod.body(path) == stock.body(path):
                continue
            if mod.kind(path) not in (74, 114):  # AnimationClip, MonoBehaviour
                return "The timeline changes native container, script or resource data."
            known = {link[1:] for link in stock.links(path)}
            if any(file or target and target not in mod.objects for _, file, target in mod.links(path)
                   if (file, target) not in known):
                return "The timeline introduces a reference outside the selected stage template."
    return None


def _validate_plainly(raw, original, platform):
    """_validate_timeline on a server without UnityPy or modtools: the standard library is enough for a timeline
    with the objects of the original."""
    from unity_platforms import _errors

    try:
        message = _difference(raw, original, platform)
    except _errors() as error:
        raise ValueError("The native Unity timeline could not be read against the selected stage template.") from error
    if message is not None:
        raise ValueError(message)


def _stock_timeline(repo_root, row, physical, deadline):
    """Plaintext local stock timeline section for one catalog row, or None when its pack is not local."""
    try:
        from webtools.core import mv_studio_game as game
    except ImportError:
        from unity_platforms import _pack, platform_of

        return _pack(Path(repo_root).resolve(), None, tuple(row[name] for name in ("pack_name", "head", "size", "key1", "key2")),
                     False, platform_of)

    descriptor = {name: row[name] for name in ("pack_name", "head", "size", "key1", "key2")}
    descriptor.update(format="unity", **game._mapping_info(tuple(physical), row["head"] + row["size"]))
    return game.load_asset(repo_root, descriptor, deadline=deadline)


class ValidatedTimelines:
    """Payloads this process already validated against a stock timeline: (payload sha256, stock sha256,
    Unity platform). The validator is a pure function of those bytes, so a store call that validated a
    payload before writing need not parse it again inside the same write (about 3 s per platform)."""

    def __init__(self, size=16):
        self._items, self._size, self._lock = OrderedDict(), size, threading.Lock()

    def __contains__(self, key):
        with self._lock:
            return key in self._items

    def add(self, key):
        with self._lock:
            self._items[key] = True
            self._items.move_to_end(key)
            while len(self._items) > self._size:
                self._items.popitem(last=False)

    def clear(self):
        with self._lock:
            self._items.clear()


ORIGINAL_MISSING = ("Install the base MV's original timeline for this platform locally, or allow the download, to "
                    "verify the edit.")


class OriginalMissing(ValueError):
    """The base MV's original timeline for ``platform`` is not local and the caller supplied none.

    A ValueError with the fixed ORIGINAL_MISSING message; ``platform`` lets a caller that can fetch
    the original (mv_timeline_pack.install_pack) supply it and validate again."""

    def __init__(self, platform):
        super().__init__(ORIGINAL_MISSING)
        self.platform = platform


@lru_cache(maxsize=2)
def _from_other_game(stock, platform):
    """The stock timeline of a platform from the one of the other game: the same file with another target platform."""
    from unity_platforms import CannotFit, fit

    try:
        return fit(stock, platform)[0]
    except CannotFit:
        return None


def _verify_timeline(repo_root, database, schemas, stock_rows, template_asset_id, platform, payload, originals,
                     memo=None):
    """Validate ``payload`` against every distinct stock row of its platform. ``originals`` {platform: plaintext
    stock} are the caller's, for packs that are not local; the original of one game is enough for both. ``memo``
    (ValidatedTimelines) skips a payload already validated against the same stock bytes in this process."""
    label, native_platform = PLATFORMS[platform]
    package = f"live:{template_asset_id}"
    verified = set()
    deadline = time.monotonic() + 60

    def physical(schema):
        row = database.execute(f"SELECT file_size,metapack_name,metapack_offset FROM {schema}.m_asset_package_mapping "
                               "WHERE package_key=? AND pack_name=?", (package, stock_rows[schema]["pack_name"])).fetchone()
        if row is None:
            raise ValueError("A game catalog is missing the base MV's native timeline pack.")
        return row

    def stock_of(schema, name):
        row = stock_rows[schema]
        stock = _stock_timeline(repo_root, row, physical(schema), deadline)
        if stock is None and originals.get(name) is not None:
            stock = originals[name]
            if len(stock) != row["size"] or not stock.startswith(_UNITYFS):
                raise ValueError("The supplied original timeline does not match the base MV's catalogued size.")
        return stock

    for schema in schemas:
        if not schema.startswith(f"asset_{label}_"):
            continue
        identity = tuple(stock_rows[schema]) + tuple(physical(schema))
        if identity in verified:
            continue
        stock = stock_of(schema, platform)
        if stock is None:
            other = next(name for name in PLATFORMS if name != platform)
            twin = schema.replace(f"asset_{label}_", f"asset_{PLATFORMS[other][0]}_")
            twin = stock_of(twin, other) if twin in stock_rows else None
            stock = twin and _from_other_game(bytes(twin), platform)
        if stock is None:
            raise OriginalMissing(platform)
        key = (hashlib.sha256(payload).digest(), hashlib.sha256(stock).digest(), native_platform)
        if memo is None or key not in memo:
            try:
                _validate_timeline(payload, stock, native_platform, deadline)
            except ImportError:
                _validate_plainly(payload, stock, native_platform)
            if memo is not None:
                memo.add(key)
        verified.add(identity)


def unique_key(database, schemas):
    """A random 8-hex asset key unused by every timeline and texture row of the region."""
    while True:
        key = secrets.token_hex(4)
        if not any(database.execute(f"SELECT 1 FROM {name}.{table} WHERE asset_path=?", (key,)).fetchone()
                   for name in schemas for table in ("live_timeline", "texture")
                   if database.execute(f"SELECT 1 FROM {name}.sqlite_master WHERE type='table' AND name=?",
                                       (table,)).fetchone()):
            return key


def install_timelines(repo_root, database, schemas, stock_key, template_asset_id, timelines, publish, originals=None,
                      memo=None, always_new=False):
    """Write one new timeline key across every regional catalog of both platforms.

    ``timelines`` maps a platform to plaintext UnityFS bytes (validated against that
    platform's own stock, then published as a whole-file pack) or to an existing
    ``(pack_name, size)`` custom pack that is kept. A platform without an entry
    aliases the stock row. Dependencies (choreography) are copied from the stock
    key. With no entry at all nothing is written and the stock key is returned, unless
    ``always_new`` asks for a new key aliasing every stock row (a stock MV played in another
    asset's slot). ``memo`` is passed to ``_verify_timeline``.
    Returns ``(key, {platform: (pack_name, size) | None}, {platform: sha256})``.
    """
    if not isinstance(timelines, dict) or timelines.keys() - PLATFORMS.keys():
        raise ValueError("Provide a native timeline for Android, iOS or both.")
    originals = originals or {}
    if not timelines and not always_new:
        return stock_key, {platform: None for platform in PLATFORMS}, {}
    stock_rows = {}
    for schema in schemas:
        row = database.execute(f"SELECT * FROM {schema}.live_timeline WHERE asset_path=?", (stock_key,)).fetchone()
        if row is None:
            raise ValueError("A game catalog is missing the base MV's native timeline.")
        stock_rows[schema] = row
    packs, digests = {}, {}
    for platform, target in sorted(timelines.items()):
        if isinstance(target, (bytes, bytearray)):
            payload = bytes(target)
            _verify_timeline(repo_root, database, schemas, stock_rows, template_asset_id, platform, payload,
                             originals, memo)
            packs[platform] = publish(encrypt_bytes(payload))
            digests[platform] = hashlib.sha256(payload).hexdigest()
        else:
            name, size = target
            packs[platform] = (name, size)
    key = unique_key(database, schemas)
    for schema, row in stock_rows.items():
        platform = next(name for name, (label, _) in PLATFORMS.items() if schema.startswith(f"asset_{label}_"))
        pack = packs.get(platform)
        values = tuple(row[name] for name in ("pack_name", "head", "size", "key1", "key2"))
        if pack is not None:
            values = pack[0], 0, pack[1], 0, 0
        database.execute(f"INSERT INTO {schema}.live_timeline (asset_path,pack_name,head,size,key1,key2) "
                         "VALUES (?,?,?,?,?,?)", (key, *values))
        database.execute(f"INSERT INTO {schema}.live_timeline_dependency (asset_path,dependency) "
                         f"SELECT ?,dependency FROM {schema}.live_timeline_dependency WHERE asset_path=?",
                         (key, stock_key))
    return key, {platform: packs.get(platform) for platform in PLATFORMS}, digests


MESSAGES = (
    _CAMERA_COPIES,
    "Choose a native file of the expected type.",
    "The selected file is empty, too large or unreadable.",
    "The selected file changed during registration. Try again.",
    "Provide each native timeline as an unpacked UnityFS bundle.",
    "The native timeline exceeds the supported file size.",
    "The jacket must be a PNG or JPEG image of exactly 400x400 pixels.",
    "The jacket image must be at most 2 MiB.",
    "Provide the song audio as an ACB cue sheet with its optional AWB bank.",
    "The audio cue sheet or bank is empty or too large.",
    "Provide an ACB containing one playable cue with the same name as the sheet.",
    "Provide the matching AWB for a streaming cue, or only the ACB for an embedded cue.",
    "The audio cue could not be read or decoded.",
    "Choose the ACB cue sheet for this AWB bank.",
    "The CRI sheet must use an unused music_XXXX game cue name.",
    "The timeline must use the native format of its selected platform.",
    "The selected Unity file has no unique native timeline container.",
    "The selected Unity timeline container is empty.",
    "The native timeline and its dependencies must match the selected stage template.",
    "The timeline changes a serialized game type used by the stage.",
    "The timeline changes native container, script or resource data.",
    "The timeline introduces a reference outside the selected stage template.",
    "The native Unity timeline could not be read against the selected stage template.",
    NEEDS_EDITOR,
    "A game catalog is missing the base MV's native timeline pack.",
    "Install the base MV's original timeline for this platform locally, or allow the download, to verify the edit.",
    "The supplied original timeline does not match the base MV's catalogued size.",
    "Provide a native timeline for Android, iOS or both.",
    "A game catalog is missing the base MV's native timeline.",
)
