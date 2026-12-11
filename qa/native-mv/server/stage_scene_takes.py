"""Compile time-varying SIFAC stage transform takes (TRS) on the soundtrack clock.

This generalizes the relay's verified Cyber compiler (SIFAS-Client b13d540 ``st013_transform_motion.compile_motion``)
from three hard-coded rotation takes to every source take whose BMA (ANSK) translation, rotation or scale keys vary.

Rules (each one is the relay's or the pinned ModTools' rule, nothing is fitted):

- Keys: only the source keys inside a lane window, at ``window start + (key time - phase)``, plus the interpolated
  pose at each window start and end (relay ``_append_window``). No resampling. Interpolation is linear (the only
  supported source mode, flags & 255 == 0); rotations use the relay's normalized quaternion path exactly.
- Axes: an axis is emitted with every point only when its source values vary (rotation 1e-7, the relay's
  ``_same_rotation``; translation and scale 1e-6, the relay's unit-scale noise bound). Every other axis is a held
  constant: it is emitted as held keys only where it differs from the rest pose by more than 1e-5
  (``sifac_native_stage._TRANSFORM_PRECISION``); otherwise the stage keeps the rest value.
- Lanes: the ``compile_cues`` events (onset, stop, ``repeat`` and the accumulated ``clipIn``). Repeat lanes loop
  with the relay seam rule. A one-shot lane ends with the take. A lane whose first activation is the frame-0
  command and is contiguous with the second gets the relay's lead extension (loop modes 1 and 3 only).
- Lane end: the take's last sampled pose is held until the next activation (relay: "the original mode-1 BMA holds
  its sampled pose while its cue is detached"). ``restore_rest_on_removal=True`` instead restores the BML rest pose
  when a loop-mode 0 or 3 take with an ANMT block is removed (``sifac_native_stage.build_motion_curves``' rule).
- Overlap on one transform channel: the activation with the later ``sourceCueOrder`` wins while it is active.
- Takes whose transforms are all constant keep the existing ``build_motion_curves`` path unchanged, except a constant
  non-rest take whose every activation has loop mode 1 or 2: ``build_motion_curves`` refuses it, and ``HOLD_RULE``
  (the engine never restores rest for these cues) compiles it here as a held pose (``held_constant_takes``).
- Source keys: ``read_take_channels`` reads every key; the only key limit is the original's per-channel one
  (``MAX_CHANNEL_KEYS_RULE``).
- Budget: more than ``MAX_KEYS`` transform keys is an error. Keys are never decimated.
- Clock gate (receipt ``clockGate``, maintainer decision on PLAN A2 test 2): a lane-frame sample of a translation or
  scale channel passes at |error| <= 1e-4, or, inside a source pop segment, at |error| <= |segment slope| *
  0.5 ulp(float32(stamp)) + 1e-6 (Unity evaluates the clip on a float32 clock). The receipt lists every lane frame
  where the second bound applies (it exceeds 1e-4) with its bound; nothing is fitted, added or decimated for it.
"""

from bisect import bisect_right
from collections import defaultdict
from math import hypot, isclose, isfinite
from struct import Struct, error as StructError, pack, unpack, unpack_from

from stage_scene_fixture import require
from stage_scene_motion import MAX_KEYS
from webtools.core import sifac_native_stage, sifac_stage_source
from webtools.core import sifac_stage_material_curves as bma
from webtools.core import sifac_stage_spotlight_motion as rotations


RULE = ("source keys only inside each compile_cues lane window (+ interpolated window start/end); linear; "
        "relay quaternion path; varying axes only (rotation 1e-7, vector 1e-6), other axes held where they "
        "differ from rest by > 1e-5; repeat lanes loop with the relay seam rule, one-shot lanes end with the take; "
        "relay lead extension for a contiguous frame-0 first activation (loop modes 1/3); lane end holds the last "
        "sampled pose (relay); a later sourceCueOrder wins on a shared channel; constant takes use "
        "build_motion_curves")
RESTORE_RULE = ("restore_rest_on_removal: a loop-mode 0/3 take with an ANMT block restores the BML rest pose when "
                "its activation ends (sifac_native_stage.build_motion_curves)")
L0_LANE_RULE = ("l0_lane_ends (DECISIONS 2.1/2.3): a loop-mode 0 activation compiled with compile_cues(loop0="
                "'clip_end') is not cut at the take end: it plays from t = 0 and holds the last source pose from "
                "onset + take length to its lane end (max(window expiry, onset + take length), capped at the "
                "duration and cut by the next activation of the cue); a lane end before the duration restores the "
                "BML rest pose (stop(1) of a non-looping take resets rest for loop mode 0, eboot 0x22ea00)")
L2_FINISH_RULE = ("loop mode 2 lanes of compile_cues(loop2='finish_cycle_hold') (DECISIONS 2.2, A8): repeat from the "
                  "carried phase until the cycle that is running at window expiry ends; the lane end holds that "
                  "cycle-end pose (take-local time = take length) until the next activation (relay hold, no rest)")
MAX_CHANNEL_KEYS = 1 << 16
MAX_CHANNEL_KEYS_RULE = ("the original's key locator (eboot 0x4f0090) keeps its left/right key cursors as 16-bit "
                         "indices (0x4f0128 movzx eax, word [rdi+0x22]; 0x4f0136 movzx esi, cx; 0x4f015b/0x4f019c/"
                         "0x4f01a4 word stores), so one channel holds at most 65536 keys; nothing in the locator, the "
                         "skeletal evaluator 0x474620 or the player 0x466190 counts the keys of a take, so a take has "
                         "no key budget beyond the 8 MiB BMA member cap")
HOLD_RULE = ("engine removal of a loop-mode 1 or 2 cue (eboot): the clip's detach reset flag is (loop byte == 0 or "
             "== 3) (0x23947c-0x239498), so it is 0 for these cues; with flag 0 the ANSK reset hook (vtable 0xc13b48 "
             "+0x28 = 0x474fe0: test dl, dl; je ret) writes nothing, and the model update (0x4649f0) only applies "
             "attached clips, so the last applied pose stays after any stop(1) (0x22ea00: freeze or detach). A "
             "constant take whose pose differs from rest and whose every activation has loop mode 1 or 2 "
             "(build_motion_curves refuses it: it restores only loop modes 0/3 with an ANMT block) is compiled here: "
             "rest until its first activation, its value held from then on, never restored")
_CODES = {0: "translation", 2: "scale", 3: "rotation"}
_VALUES = {0: Struct("<3f"), 2: Struct("<3f"), 3: Struct("<4f")}
_BASIS = {name: basis for name, (_, basis) in sifac_native_stage._NATIVE_PROPERTIES.items()}
_UNITY = {name: unity for name, (unity, _) in sifac_native_stage._NATIVE_PROPERTIES.items()}
AXIS_PRECISION = {"rotation": 1e-7, "translation": 1e-6, "scale": 1e-6}
SEAM_PRECISION = 1e-7
REST_PRECISION = sifac_native_stage._TRANSFORM_PRECISION
_MAX_LEAD_EXTENSION = 4.
LANE_FRAME_RATE = 60
CLOCK_GATE = 1e-4
CLOCK_SLACK = 1e-6
CLOCK_GATE_RULE = ("PLAN A2 test 2 as redefined by the maintainer: a lane-frame sample (stamp = float32(lane start + "
                   "k/60)) passes if |Unity - source| <= 1e-4 (stage units), or if its take-local time lies strictly "
                   "inside a source pop segment and |Unity - source| <= |segment slope| * 0.5 ulp(float32(stamp)) "
                   "+ 1e-6, the float32 Unity clip-clock resolution at that stamp; every other bound is unchanged "
                   "(rotation 1e-3 degrees, scale 1e-4); no key-time fitting, no added keys, no decimation")


def read_take_channels(data):
    """Read every ANSK translation (0), scale (2) and rotation (3) channel with its raw frames and flags.

    Key limit (``MAX_CHANNEL_KEYS_RULE``): the original bounds the keys of one channel, not of a take. A joint
    property bound twice in one take is refused on its own (st101 ``101_kaidan_01``); the engine rule for it is
    not settled.
    """
    require(isinstance(data, (bytes, bytearray, memoryview)) and 24 <= len(data) <= bma._MAX_BYTES
            and bytes(data[:8]) == b"ANHD\x0c\0\0\0", "Invalid SIFAC BMA skeletal animation source.")
    fps, end = unpack_from("<2f", data, 16)
    require(0 < fps <= 1000 and isfinite(end) and end > 0, "Invalid SIFAC BMA skeletal animation timing.")
    header, chunks = bma._read_chunks(data, b"ANSK")
    if header is None:
        return None
    table, track_count, channel_count = header
    require(track_count <= bma._MAX_TRACKS and channel_count <= bma._MAX_CHANNELS,
            "SIFAC skeletal animation exceeds the channel limit.")
    source = memoryview(data)
    tracks = bma._payload(source, chunks, table, track_count * bma._TRACK.size) if track_count else b""
    channels = {}
    for name, channel_offset, _, count, _ in bma._TRACK.iter_unpack(tracks):
        channel_count -= count
        require(channel_count >= 0, "Invalid SIFAC skeletal animation channel count.")
        joint = bma._read_name(source, chunks, name)
        rows = bma._payload(source, chunks, channel_offset, count * bma._CHANNEL.size) if count else b""
        for frame_offset, value_offset, keys, code in bma._CHANNEL.iter_unpack(rows):
            if not keys:
                continue
            require(code in _CODES, "SIFAC stage take uses an unsupported skeletal channel code.")
            channel = joint, _CODES[code]
            require(channel not in channels, f"The SIFAC skeletal take binds the {_CODES[code]} of joint '{joint}' "
                                             "twice; how the original resolves two bindings is not settled.")
            require(keys <= MAX_CHANNEL_KEYS, f"A SIFAC skeletal channel has {keys} keys, more than the "
                                              f"{MAX_CHANNEL_KEYS} that the original's 16-bit key cursor addresses.")
            frames = bma._payload(source, chunks, frame_offset, keys * bma._FRAME.size)
            values = bma._payload(source, chunks, value_offset)
            value_type = _VALUES[code]
            result, previous = [], -1.
            for frame, offset, flags in bma._FRAME.iter_unpack(frames):
                require(isfinite(frame) and 0 <= frame <= end and frame > previous and not offset % 4
                        and offset + value_type.size <= len(values), "Invalid SIFAC skeletal key reference.")
                value = value_type.unpack_from(values, offset)
                require(all(map(isfinite, value)) and (code != 3 or hypot(*value) > 1e-10),
                        "Invalid SIFAC skeletal key value.")
                result.append((frame, value, flags))
                previous = frame
            channels[channel] = result
    require(not channel_count, "Invalid SIFAC skeletal animation channel count.")
    return {"fps": fps, "endFrame": end, "channels": channels}


def read_take_sources(pac, *, expected_sha256=None):
    """Return {take name: ANSK channels} for every skeletal take in the PAC's motion.pac.

    Each take is cross-checked against the noesis decoder's tracks (integer frames, values) that
    ``load_native`` uses for ``motionTakes``, so both readers describe the same keys.
    """
    raw, _ = sifac_stage_source._read_pac(pac, expected_sha256)
    native, bmarc, *_ = sifac_stage_source.decoder_modules()
    result = {}
    try:
        packs = sifac_stage_source._arc(raw, native)
        for name, data in sorted(sifac_stage_source._motion_files(packs, native).items()):
            animations = sifac_stage_source._parse_bmarc(data, name, bmarc, native=native).animations
            member = sifac_stage_source._bmarc_member(data, native, b"ANHD")
            source = read_take_channels(member) if member is not None else None
            if not animations:
                require(source is None or not source["channels"], "A SIFAC motion has unread skeletal channels.")
                continue
            require(len(animations) == 1 and source is not None, "A SIFAC motion has ambiguous skeletal takes.")
            take, = animations
            require(take.name not in result, "Two SIFAC motions share one take name.")
            decoded = {(track.bone_name, prop): [(frame, tuple(value)) for frame, value in getattr(track, prop)]
                       for track in take.tracks for prop in _BASIS if getattr(track, prop)}
            mine = {channel: [(int(frame), tuple(value)) for frame, value, _ in keys]
                    for channel, keys in source["channels"].items()}
            require(decoded == mine and int(source["endFrame"]) == take.end_frame and source["fps"] == take.fps,
                    f"The SIFAC take '{take.name}' skeletal keys differ between the two readers.")
            result[take.name] = source
    except (IndexError, KeyError, StructError) as error:
        raise ValueError("The SIFAC stage PAC contains invalid or truncated skeletal data.") from error
    return result


def time_varying(take, joints):
    """True when ``build_motion_curves`` would reject the take ("needs time-varying transform sampling")."""
    return any(track.bone_name in joints and any(tuple(key) != tuple(keys[0][1]) for _, key in keys[1:])
               for track in take.tracks for keys in (track.translation, track.rotation, track.scale) if keys)


def _vector_key_values(keys, basis, fps):
    times, values = [], []
    for index, (frame, source, flags) in enumerate(keys):
        require(index == len(keys) - 1 or not flags & 255, "SIFAC stage take uses an unsupported interpolation mode.")
        times.append(frame / fps)
        values.append(tuple(axis * sign for axis, sign in zip(source, basis)))
    return times, values


def _sample_vector(times, values, phase):
    left = bisect_right(times, phase) - 1
    if left < 0 or left == len(times) - 1:
        return values[max(0, left)]
    first, second = values[left:left + 2]
    weight = (phase - times[left]) / (times[left + 1] - times[left])
    return tuple(a + (b - a) * weight for a, b in zip(first, second))


def _same_vector(left, right):
    return all(abs(a - b) <= SEAM_PRECISION for a, b in zip(left, right))


def _append_vector_window(points, first, last, phase, times, values):
    """``sifac_stage_spotlight_motion._append_window`` for translation and scale (no quaternion normalization)."""
    sampled = _sample_vector(times, values, phase)
    stamp = rotations._f32(first)
    if rotations._f32(points[-1][0]) == stamp:
        if _same_vector(points[-1][1], sampled):
            points[-1] = (first, sampled, False)
        else:
            before = rotations._previous_f32(stamp) if len(points) > 1 else 0.
            if len(points) > 1 and before > rotations._f32(points[-2][0]):
                points[-1] = (before, points[-1][1], True)
            else:
                points.pop()
            points.append((first, sampled, False))
    else:
        time, value, _ = points[-1]
        points[-1] = (time, value, True)
        points.append((first, sampled, False))
    end_phase = phase + (last - first)
    for index in range(bisect_right(times, phase), bisect_right(times, end_phase)):
        time = min(last, first + times[index] - phase)
        if rotations._f32(time) > rotations._f32(points[-1][0]):
            points.append((time, values[index], False))
    if rotations._f32(last) > rotations._f32(points[-1][0]):
        points.append((last, _sample_vector(times, values, end_phase), False))


def _restore(points, stamp, rest, rotation):
    """End a removed activation at ``stamp`` with a step back to the rest pose (held key before it)."""
    time, value, _ = points[-1]
    same = rotations._same_rotation if rotation else _same_vector
    if same(value, rest):
        return
    target = rotations._continuous(rest, value) if rotation else tuple(rest)
    fstamp = rotations._f32(stamp)
    require(rotations._f32(time) == fstamp, "A removed stage take does not end on its window.")
    before = rotations._previous_f32(fstamp)
    if len(points) > 1 and before > rotations._f32(points[-2][0]):
        points[-1] = (before, value, True)
    else:
        points.pop()
    points.append((stamp, target, False))


def _ulp32(value):
    """The float32 spacing above ``|value|`` (Unity's clip clock resolution there)."""
    bits, = unpack("<I", pack("<f", abs(value)))
    return unpack("<f", pack("<I", bits + 1))[0] - unpack("<f", pack("<I", bits))[0]


def _pop_samples(path, prop, axes, span, segment, times, values):
    """Lane frames of one winning segment whose take-local time lies strictly inside a source segment so steep that
    half a float32 clock step at the stamp moves the value by more than ``CLOCK_GATE`` (see ``CLOCK_GATE_RULE``)."""
    slopes = [tuple((b - a) / (t1 - t0) for a, b in zip(v0, v1))
              for t0, t1, v0, v1 in zip(times, times[1:], values, values[1:])]
    if not slopes:
        return []
    steepest = max(abs(slope[index]) for slope in slopes for index in axes)
    ceiling = rotations._f32(segment["stop"])
    if steepest * .5 * _ulp32(ceiling) + CLOCK_SLACK <= CLOCK_GATE:
        return []
    rows, start, length = [], span["start"], span["length"]
    lower, upper = rotations._f32(segment["start"]), ceiling
    frame = 0
    while True:
        stamp = rotations._f32(start + frame / LANE_FRAME_RATE)
        if stamp >= upper or stamp >= rotations._f32(span["stop"]):
            break
        if stamp >= lower:
            local = span["phase"] + frame / LANE_FRAME_RATE
            local = local % length if span["repeat"] else min(local, length)
            index = bisect_right(times, local) - 1
            if 0 <= index < len(slopes) and times[index] < local < times[index + 1]:
                for axis in axes:
                    bound = abs(slopes[index][axis]) * .5 * _ulp32(stamp) + CLOCK_SLACK
                    if bound > CLOCK_GATE:
                        rows.append({"path": path, "property": f"{_UNITY[prop]}.{'xyz'[axis]}", "take": span["take"],
                                     "event": span["event"], "laneFrame": frame,
                                     "time": start + frame / LANE_FRAME_RATE, "stamp": stamp,
                                     "segmentSeconds": [times[index], times[index + 1]],
                                     "slope": slopes[index][axis], "bound": bound})
        frame += 1
    return rows


def _axis_keys(points, index):
    """The relay's ``_curves`` keys for one component: linear slopes, zero slopes on held points."""
    slopes = [0. if hold else (right[index] - left[index]) / (end - start)
              for (start, left, hold), (end, right, _) in zip(points, points[1:])]
    return [[time, value[index], slopes[i - 1] if i else 0., slopes[i] if i < len(slopes) else 0., hold]
            for i, (time, value, hold) in enumerate(points)]


def _held_keys(points, index, precision):
    keys = []
    for time, value, _ in points:
        if not keys or abs(value[index] - keys[-1][1]) > precision:
            keys.append([time, value[index], 0., 0., True])
    return keys


def _lead_extension(effects):
    """The relay's lead extension for a lane whose first activation is the frame-0 command (loop modes 1/3)."""
    if len(effects) < 2:
        return 0.
    first, second = effects[:2]
    values = first["values"]
    if (first["stageSourceCue"].get("loopMode") not in (1, 3) or values["sourceFrame"] != 0 or first["start"] != 0
            or values["sourceDuration"] != second["values"]["sourceFrame"]):
        return 0.
    extension = second["start"] - (first["start"] + first["duration"])
    require(0. <= extension < _MAX_LEAD_EXTENSION, "The frame-0 stage group clock differs from the score introduction.")
    return extension


def _segments(spans):
    """Split one channel's activations so that the later ``sourceCueOrder`` wins wherever two overlap."""
    stamps = sorted({span["start"] for span in spans} | {span["stop"] for span in spans})
    result = []
    for first, last in zip(stamps, stamps[1:]):
        if rotations._f32(last) <= rotations._f32(first):
            continue
        active = [span for span in spans if span["start"] <= first and last <= span["stop"]]
        if not active:
            continue
        winner = max(active, key=lambda span: span["order"])
        if result and result[-1]["span"] is winner and result[-1]["stop"] == first:
            result[-1]["stop"] = last
        else:
            result.append({"span": winner, "start": first, "stop": last})
    return result


def held_constant_takes(stage, cue_tracks, duration, *, varying, sources):
    """The constant takes that ``build_motion_curves`` refuses and that ``HOLD_RULE`` settles.

    A take qualifies when it is activated, every activation has loop mode 1 or 2, it names no repeated joint, one of
    its channels differs from the rest pose (``sifac_native_stage._same_pose``), no other activated take binds one of
    its channels, and its ANSK source keys are known. Any other constant take stays with ``build_motion_curves``.
    """
    nodes = stage["hierarchy"]["nodes"]
    repeated = sifac_native_stage.repeated_names(nodes)
    joints = {node["name"]: node for node in nodes if node["name"] not in repeated}
    takes = {take.name: take for take in stage["motionTakes"]}
    modes, bound = defaultdict(set), defaultdict(set)
    for lane in cue_tracks:
        for event in lane["events"]:
            name = event["values"].get("animationTake")
            if name in takes and event["duration"] > 0 and event["start"] < duration:
                modes[name].add(event["stageSourceCue"].get("loopMode"))
    for name in modes:
        for track in takes[name].tracks:
            for prop in _BASIS:
                if getattr(track, prop):
                    bound[track.bone_name, prop].add(name)
    held = set()
    for name, loop_modes in sorted(modes.items()):
        take = takes[name]
        if (name in varying or name not in sources or not loop_modes <= {1, 2}
                or any(track.bone_name in repeated for track in take.tracks)):
            continue
        channels = sifac_native_stage._constant_channels(take, joints)
        moved = any(not sifac_native_stage._same_pose(value, joints[joint][prop])
                    for (joint, prop), value in channels.items())
        if moved and all(bound[channel] == {name} for channel in channels):
            held.add(name)
    return held


TAKE_STORAGES = ("unrolled", "stored")


def compile_takes(stage, cue_tracks, duration, *, sources, base=None, restore_rest_on_removal=False,
                  l0_lane_ends=False, take_storage="unrolled"):
    """Return (curves, receipt): ``base`` curves for constant takes plus the time-varying take curves.

    ``l0_lane_ends`` (default off = the previous behaviour, which ends a one-shot activation with its take):
    ``L0_LANE_RULE`` for the loop-mode 0 activations of ``compile_cues(loop0="clip_end")`` lanes, which must then
    mark every loop-mode 0 take activation (``values.laneEnd``).

    ``take_storage`` (default ``"unrolled"`` = the previous behaviour, which copies the source keys into every lane
    window): ``"stored"`` stores every time-varying take that wins a lane segment once, on its own take-local clock,
    with a lane table that plays it (``stage_stored_takes``; same lanes, segments, windows and holds). The call then
    returns (curves, receipt, stored): the main curves keep the ``build_motion_curves`` and ``HOLD_RULE`` takes,
    ``stored`` is the ``storedTakes`` motion document (None when no take is stored).
    """
    require(take_storage in TAKE_STORAGES, "Choose a supported stage take storage.")
    require(type(duration) in (int, float) and isfinite(duration) and 0 < duration <= 900,
            "Choose a native stage playback duration up to 900 seconds.")
    base = sifac_native_stage.build_motion_curves if base is None else base
    nodes = stage["hierarchy"]["nodes"]
    joints, paths, path_by_name = {}, [], {}
    for node in nodes:
        name, parent = node["name"], node["parent"]
        path = name if parent is None else paths[parent] + "/" + name
        paths.append(path)
        joints[name] = node
        path_by_name[name] = path
    takes = {take.name: take for take in stage["motionTakes"]}
    varying = {name for name, take in takes.items() if time_varying(take, joints)}
    require(varying <= sources.keys(), "A time-varying stage take has no source skeletal keys.")
    held = held_constant_takes(stage, cue_tracks, duration, varying=varying, sources=sources)
    ordinary = [take for take in stage["motionTakes"] if take.name not in varying and take.name not in held]
    curves = list(base({**stage, "motionTakes": ordinary}, cue_tracks, duration))
    varying |= held
    material_takes = {take["name"] for take in stage.get("materialTakes", [])}

    converted = {}

    def channel_keys(take_name, channel):
        key = take_name, channel
        if key not in converted:
            source = sources[take_name]
            joint, prop = channel
            if prop == "rotation":
                converted[key] = rotations._key_values(source["channels"][channel], _BASIS[prop], source["fps"],
                                                      joints[joint][prop])
            else:
                converted[key] = _vector_key_values(source["channels"][channel], _BASIS[prop], source["fps"])
        return converted[key]

    spans, lanes = defaultdict(list), []
    for lane in cue_tracks:
        effects = [event for event in lane["events"] if event["values"].get("animationTake") in varying
                   and event["duration"] > 0 and event["start"] < duration]
        lead = _lead_extension(effects)
        for ordinal, event in enumerate(effects):
            values = event["values"]
            name = values["animationTake"]
            mode = event["stageSourceCue"].get("loopMode")
            repeat = values["repeat"]
            require(type(repeat) is bool and isfinite(values["clipIn"]) and values["clipIn"] >= 0,
                    "Invalid stage take activation.")
            source = sources[name]
            length = source["endFrame"] / source["fps"]
            start = event["start"]
            stop = min(duration, start + event["duration"] + (lead if ordinal == 0 else 0.))
            phase = values["clipIn"] + (lead if ordinal else 0.)
            clip_end = values.get("laneEnd") == "clip_end"
            require(clip_end == (l0_lane_ends and mode == 0) and (not clip_end or (not repeat and not phase)),
                    "Loop-mode 0 lane ends need compile_cues(loop0='clip_end') lanes together with l0_lane_ends.")
            if not repeat and not clip_end:
                stop = min(stop, start + max(0., length - phase))
            if not stop > start:
                continue
            finish = values.get("loop2") == "finish_cycle_hold"
            require(not finish or (repeat and mode == 2), "Invalid loop-mode 2 stage take activation.")
            finished = finish and isclose(stop, values["cycleFinish"], rel_tol=0., abs_tol=1e-9)
            restore = restore_rest_on_removal and mode in (0, 3) and name in material_takes or clip_end
            row = {"take": name, "lane": lane["id"], "event": event["id"], "loopMode": mode, "start": start,
                   "stop": stop, "phase": phase, "repeat": repeat, "order": list(values["sourceCueOrder"]),
                   **({"leadExtension": lead} if lead and ordinal == 0 else {}),
                   **({"restoresRest": True} if restore else {}),
                   **({"laneEnd": "clip_end", "windowStop": values["windowStop"],
                       "holdsFrom": min(stop, start + length)} if clip_end else {}),
                   **({"loop2": "finish_cycle_hold", "windowStop": values["windowStop"],
                       "cycleFinish": values["cycleFinish"], "finished": finished} if finish else {})}
            lanes.append(row)
            for channel in source["channels"]:
                if channel[0] in joints:
                    spans[channel].append({"start": start, "stop": stop, "phase": phase, "repeat": repeat,
                                           "take": name, "length": length, "restore": restore,
                                           "order": tuple(values["sourceCueOrder"]), "event": event["id"],
                                           **({"finished": True} if finished else {})})

    authored, channels, overrides, pops = [], [], [], []
    stored_channels = []
    for (joint, prop), channel_spans in sorted(spans.items()):
        if take_storage == "stored" and not all(span["take"] in held for span in channel_spans):
            stored_channels.append(((joint, prop), channel_spans))
            continue
        rest = tuple(joints[joint][prop])
        rotation = prop == "rotation"
        segments = _segments(channel_spans)
        lost = []
        for span in channel_spans:
            won = sum(min(segment["stop"], span["stop"]) - max(segment["start"], span["start"])
                      for segment in segments if segment["span"] is span)
            if won < span["stop"] - span["start"]:
                winners = sorted({(segment["span"]["take"], segment["span"]["event"]) for segment in segments
                                  if segment["span"] is not span and segment["start"] < span["stop"]
                                  and span["start"] < segment["stop"]})
                lost.append({"path": path_by_name[joint], "property": _UNITY[prop], "take": span["take"],
                                  "event": span["event"], "start": span["start"], "stop": span["stop"],
                                  "activeSeconds": won, "overriddenBy": [list(row) for row in winners]})
        points, pool = [(0., rest, True)], []
        append = rotations._append_window if rotation else _append_vector_window
        sample = rotations._sample if rotation else _sample_vector
        for segment in segments:
            span = segment["span"]
            times, values = channel_keys(span["take"], (joint, prop))
            pool.extend(values)
            phase = span["phase"] + (segment["start"] - span["start"])
            windows = rotations._windows(segment["start"], segment["stop"], phase, span["length"], span["repeat"])
            if (span.get("finished") and segment["stop"] == span["stop"] and len(windows) > 1
                    and windows[-1][1] - windows[-1][0] < 1e-9):
                windows.pop()  # float overshoot past a finished cycle: the lane ends on the cycle-end pose
            for first, last, clip_in in windows:
                if last > first:
                    append(points, first, last, clip_in, times, values)
                    pool.extend((sample(times, values, clip_in), sample(times, values, clip_in + last - first)))
            if span["restore"] and segment["stop"] == span["stop"] and segment["stop"] < duration:
                _restore(points, segment["stop"], rest, rotation)
        if not pool:
            continue
        precision = AXIS_PRECISION[prop]
        emitted, moving = [], []
        for index, axis in enumerate("xyzw"[:len(rest)]):
            column = [value[index] for value in pool]
            if max(column) - min(column) > precision:
                keys = _axis_keys(points, index)
                moving.append(index)
            else:
                keys = _held_keys(points, index, precision)
                if all(abs(key[1] - rest[index]) <= REST_PRECISION for key in keys):
                    continue
            emitted.append(axis)
            authored.append({"path": path_by_name[joint], "property": f"{_UNITY[prop]}.{axis}", "keys": keys})
        if moving and not rotation:
            for segment in segments:
                span = segment["span"]
                times, values = channel_keys(span["take"], (joint, prop))
                pops.extend(_pop_samples(path_by_name[joint], prop, moving, span, segment, times, values))
        if emitted:
            overrides.extend(lost)
            channels.append({"path": path_by_name[joint], "property": _UNITY[prop], "axes": "".join(emitted),
                             "takes": sorted({segment["span"]["take"] for segment in segments}),
                             "keys": sum(len(curve["keys"]) for curve in authored[-len(emitted):])})
    original = {(curve["path"], curve["property"]) for curve in curves}
    require(not any((curve["path"], curve["property"]) in original for curve in authored),
            "A time-varying stage take would override another native stage binding.")
    curves.extend(authored)
    total = sum(len(curve["keys"]) for curve in curves)
    require(total <= MAX_KEYS, f"The stage transform curves need {total} keys, over MAX_KEYS {MAX_KEYS}. "
                               "Keys are never decimated.")
    receipt = {"rule": RULE, **({"restoreRule": RESTORE_RULE} if restore_rest_on_removal else {}),
               **({"l0LaneRule": L0_LANE_RULE} if l0_lane_ends else {}),
               **({"l2FinishRule": L2_FINISH_RULE} if any("loop2" in row for row in lanes) else {}),
               "takes": sorted(varying), "ordinaryTakes": sorted(take.name for take in ordinary),
               **({"heldConstantTakes": sorted(held), "holdRule": HOLD_RULE} if held else {}),
               "activations": lanes, "overrides": overrides, "channels": channels,
               "authoredCurves": len(authored), "authoredKeys": sum(len(curve["keys"]) for curve in authored),
               "transformKeys": total, "clockGate": {"rule": CLOCK_GATE_RULE, "popSamples": pops}}
    if take_storage == "unrolled":
        return curves, receipt
    from stage_stored_takes import compile_stored

    stored, stored_receipt = compile_stored(stored_channels, joints=joints, path_by_name=path_by_name,
                                            channel_keys=channel_keys, duration=duration, main_curves=curves)
    if stored is not None:
        overrides.extend(stored_receipt.pop("overrides"))
        stored_receipt["clockGate"]["popSamples"] = pops + stored_receipt["clockGate"]["popSamples"]
        receipt.update(stored_receipt)
    return curves, receipt, stored
