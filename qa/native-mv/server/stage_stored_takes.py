"""Store each time-varying SIFAC stage take once and play it per lane (``compile_takes(take_storage="stored")``).

``compile_takes`` unrolls a take into one window per lane cycle and copies every source key into each window. The
original engine instead keeps one copy of the take and moves one clock over it (eboot 0x466190: loop wrap, A7 phase
carry, A8 freeze). The stored form does the same: every source key of a take is written once, on take-local time
[0, L] (L = endFrame / fps), and a lane table says which take time each song time shows. The lanes are exactly
``compile_takes``' (``compile_cues`` lanes, relay lead extension, ``_segments`` with the later ``sourceCueOrder``
winning, ``_windows`` cycles with the finished-cycle pop, ``L0_LANE_RULE``, ``L2_FINISH_RULE`` and restore); only
the storage changes. Nothing is resampled, fitted or decimated.

Document (motion ``storedTakes``, schema ``SCHEMA``): ``groups`` are the playback units (a Unity Timeline child
track, or one MVSTG06 group). A group holds channels (joint properties) with an identical winning-segment schedule:

- ``targets``: path, property (``localPosition`` / ``localRotation`` / ``localScale``), the BML rest value, the
  emitted axes and the varying axes, decided exactly as ``compile_takes`` decides them (rotation 1e-7, vector 1e-6
  variation; a held axis is emitted when it differs from rest by more than 1e-5; other axes keep rest).
- ``clips``: one per take of the group, with its length and, per target, either every source key (``times`` in
  take seconds, ``values`` with the held axes at their held value and the other axes at rest) or one held value.
- ``segments``: start, stop, phase, rate (1.0), repeat, endTau, restoreAtEnd, finished and the ``_windows``
  windows (first, last, clipIn) of each winning lane segment. Inside [start, stop) the take time is
  tau = phase + rate * (t - start), wrapped mod L (repeat) or clamped to L (one-shot); from stop to the next start
  the pose holds E(endTau), or the rest pose when ``restoreAtEnd``; before the first segment the pose is rest.

A group whose stored keys exceed ``MAX_KEYS`` (per-axis keys of one take clip, the per-group rule of
``stream_motion``) is split by sorted bound property into chunks that share the segments.

Engine lanes (``compile_takes(engine=True)``, ``ENGINE_STORED_RULE``): the clips are the same; the segments are one
row per lane window at the take speed (kind 'window'), one held instant per freeze / kind-3 fade piece (kind 'hold')
and a 'close' instant where a restoring segment ends after its last row, all on the MVSTG06 segment format above.
"""

from bisect import bisect_right
from collections import defaultdict
from math import fmod, frexp, inf, isfinite, nextafter
from struct import pack, unpack

from stage_scene_fixture import require
from stage_scene_motion import MAX_BYTES, MAX_KEYS
import stage_scene_takes as takes
from webtools.core import sifac_stage_spotlight_motion as rotations


SCHEMA = "elichika-stored-takes/1"
STORED_RULE = ("take_storage='stored': every time-varying take that wins a lane segment is stored once on its own "
               "clock (take seconds [0, L], every source key of a varying channel, a held channel as its held value, "
               "axes decided as compile_takes decides them); a lane table plays it: before the first segment rest, in "
               "[start, stop) tau = phase + rate*(t - start) wrapped mod L (repeat) or clamped to L (one-shot), from "
               "stop to the next start E(endTau) (endTau = clipIn + last - first of the last _windows window, after "
               "the finished-cycle pop, at most L for a one-shot) or rest when the segment restores; lanes, "
               "segments, windows and holds are compile_takes' (rate 1.0); channels with one winning-segment "
               "schedule form a group, split by sorted bound property into MAX_KEYS chunks")
ENGINE_STORED_RULE = (
    "take_storage='stored' with compile_takes(engine=True) (stage_scene_takes.ENGINE_RULE; user decision: the stage "
    "take payload limits are not raised, each take is stored once and played looped / replayed as the engine does, "
    "eboot 0x466190): the take is stored once on take seconds [0, L] at its own fps, as above; the lane table holds "
    "one row per _windows window of each winning segment (kind 'window': start = window first, stop = window last, "
    "rate = the activation's values.speed, phase = clipIn * speed, which carries the take advance and the carried "
    "phase of the lane; repeat off, so the clock runs clipIn*speed + speed*(t - first) and stops at L; endTau = "
    "min(phase + speed*(last - first), L)), so a loop lane is one row per cycle and a loop-mode 2 finish_cycle_hold "
    "lane ends on its finished cycle; one held instant per ENGINE_RULE freeze / kind-3 fade piece (kind 'hold': "
    "[first, next double), phase = endTau = take time, the frozen take time wrapped into the take for a frozen loop, "
    "held from there to the next row); and, when the segment restores rest at a stop that its last row does not "
    "reach, a 'close' instant [previous double of stop, stop) that keeps the last pose and restores rest at stop. A "
    "held instant that the next row starts on is dropped (it is never shown). The speed must be a power of two: then "
    "speed * (clipIn + (t - first)) == clipIn*speed + speed*(t - first) and the source keys at time / speed sample "
    "to the same value bit for bit, so the take time of every row equals the unrolled ENGINE_RULE window time * "
    "speed exactly. The Timeline route writes a window row as one TimelineClip (clipIn = phase, timeScale = speed), "
    "a one-shot window that outlasts the take is cut at the take end and followed by a zero-length clip with clipIn "
    "= L, a window row with a gap after it gets a zero-length clip with clipIn = endTau at its stop, and a held "
    "instant is a zero-length clip with clipIn = its take time, all with Hold extrapolation")
STORED_CLOCK_GATE_RULE = ("PLAN A2 test 2 on the take clock (stored takes): a lane-frame sample of a translation or "
                          "scale channel passes at |error| <= 1e-4, or, inside a source pop segment, at |error| <= "
                          "|segment slope| * 0.5 ulp(stamp) + 1e-6 with stamp = float32(clipIn_w + t - start_w), the "
                          "take-local time of its window (Unity evaluates a stored take clip on that float32 clock, "
                          "ulp(stamp) <= ulp(L)); the main curves keep CLOCK_GATE_RULE")
BUDGET_RULE = ("K1: main transform + material + node alpha keys <= MAX_KEYS (unchanged checks); K2: each stored chunk "
               "clip <= MAX_KEYS per-axis keys (stream_motion's per-group rule; an axis that is not stored counts its "
               "one rest key); K3 (editor packet MVSTG06, maintainer decision M1): legacy curve keys + material keys "
               "+ stored source records (one f32 time and 3 or 4 f32 values) <= MAX_KEYS, bytes <= MAX_BYTES; K4 "
               "(Timeline): main stream <= 2*MAX_BYTES and main + every take stream <= 2*MAX_BYTES")
PROPERTIES = {"translation": "localPosition", "rotation": "localRotation", "scale": "localScale"}
SOURCE_PROPERTIES = {value: key for key, value in PROPERTIES.items()}
AXES = {"localPosition": "xyz", "localRotation": "xyzw", "localScale": "xyz"}
ATTRIBUTES = {"localPosition": 1, "localRotation": 2, "localScale": 3}
KINDS = {"localPosition": 0, "localRotation": 1, "localScale": 2}
FIELDS = {"localPosition": "m_LocalPosition", "localRotation": "m_LocalRotation", "localScale": "m_LocalScale"}
REPEAT, RESTORE, FINISHED = 1, 2, 4
RATE = 1.
K_TIME_EPSILON = 1e-14  # UnityEngine.Timeline.TimeUtility.kTimeEpsilon
K_MAX_TIME = 1e6  # UnityEngine.Timeline.TimelineClip.kMaxTimeValue
TICK = 1. / 1e12  # UnityEngine.Timeline.DiscreteTime.tickValue
HOLD = 1  # UnityEngine.Timeline.TimelineClip.ClipExtrapolation.Hold


def f32(value):
    return unpack("<f", pack("<f", value))[0]


def _ulp32(value):
    return takes._ulp32(value)


def _engine_rows(segments, joint, prop, *, sample, channel_keys, duration):
    """``ENGINE_STORED_RULE``: the lane rows of one stored channel under ``stage_scene_takes.ENGINE_RULE`` (rows,
    pool, first held take time per take, sub-ulp windows)."""
    rows, pool, first_phase, sub_ulp = [], [], {}, 0
    pushed = [0]

    def push(row):
        # A held instant that the next row starts on is never shown (the unrolled points replace it there too).
        while rows and rows[-1]["kind"] == "hold" and rows[-1]["start"] >= row["start"]:
            rows.pop()
        require(not rows or rows[-1]["stop"] <= row["start"],
                "Stored engine take rows must be ordered and must not overlap.")
        rows.append(row)
        pushed[0] += 1

    for segment in segments:
        span = segment["span"]
        speed = span["speed"]
        require(frexp(speed)[0] == .5, f"Stage take '{span['take']}' plays at speed {speed!r}; a stored engine take "
                                       "needs a power-of-two speed, so that its take clock equals the unrolled one "
                                       "bit for bit (ENGINE_STORED_RULE).")
        times, values = channel_keys(span["take"], (joint, prop))
        pool.extend(values)
        length = span["length"] * speed  # take seconds, exact for a power-of-two speed
        windows, holds = takes._segment_pieces(segment)
        finished = bool(span.get("finished")) and segment["stop"] == span["stop"]
        restore = span["restore"] and segment["stop"] == span["stop"] and segment["stop"] < duration
        common = {"take": span["take"], "event": span["event"], "spanStart": span["start"], "rate": speed,
                  "repeat": False, "length": length, "restoreAtEnd": False, "finished": False}
        pushed[0] = 0
        for first, last, clip_in in windows:
            phase = clip_in * speed
            end = phase + speed * (last - first)
            pool.extend((sample(times, values, phase), sample(times, values, end)))
            sub_ulp += f32(last) == f32(first)
            first_phase.setdefault(span["take"], phase)
            push({**common, "kind": "window", "start": first, "stop": last, "phase": phase, "endTau": min(end, length),
                  "windows": [[first, last, phase]]})
        piece_end = windows[-1][1] if windows else None
        for first, last, local in holds:
            held = local * speed
            pool.append(sample(times, values, held))
            first_phase.setdefault(span["take"], held)
            piece_end = last
            if first < duration:
                push({**common, "kind": "hold", "start": first, "stop": nextafter(first, inf),
                      "phase": min(held, length), "endTau": min(held, length), "windows": []})
        if not pushed[0]:
            require(not restore, "A removed stage take does not end on its window.")
            continue
        if restore:
            stop = segment["stop"]
            require(f32(piece_end) == f32(stop), "A removed stage take does not end on its window.")
            if rows[-1]["stop"] == stop:
                rows[-1]["restoreAtEnd"] = True
            else:
                before = nextafter(stop, -inf)
                push({**common, "kind": "close", "start": before, "stop": stop, "phase": rows[-1]["endTau"],
                      "endTau": rows[-1]["endTau"], "restoreAtEnd": True, "windows": []})
        if finished:
            rows[-1]["finished"] = True
    return rows, pool, first_phase, sub_ulp


def _plan_channel(joint, prop, channel_spans, *, rest, path, channel_keys, duration, engine=False):
    """The lane rows, overrides and axis decision of one stored channel (``compile_takes``' per-channel loop)."""
    rotation = prop == "rotation"
    sample = rotations._sample if rotation else takes._sample_vector
    segments = takes._segments(channel_spans)
    lost = []
    for span in channel_spans:
        won = sum(min(segment["stop"], span["stop"]) - max(segment["start"], span["start"])
                  for segment in segments if segment["span"] is span)
        if won < span["stop"] - span["start"]:
            winners = sorted({(segment["span"]["take"], segment["span"]["event"]) for segment in segments
                              if segment["span"] is not span and segment["start"] < span["stop"]
                              and span["start"] < segment["stop"]})
            lost.append({"path": path, "property": PROPERTIES[prop], "take": span["take"], "event": span["event"],
                         "start": span["start"], "stop": span["stop"], "activeSeconds": won,
                         "overriddenBy": [list(row) for row in winners]})
    rows, pool, first_phase, sub_ulp = [], [], {}, 0
    if engine:
        rows, pool, first_phase, sub_ulp = _engine_rows(segments, joint, prop, sample=sample,
                                                        channel_keys=channel_keys, duration=duration)
        segments = ()
    for segment in segments:
        span = segment["span"]
        times, values = channel_keys(span["take"], (joint, prop))
        pool.extend(values)
        phase = span["phase"] + (segment["start"] - span["start"])
        windows = rotations._windows(segment["start"], segment["stop"], phase, span["length"], span["repeat"])
        finished = bool(span.get("finished")) and segment["stop"] == span["stop"]
        if finished and len(windows) > 1 and windows[-1][1] - windows[-1][0] < 1e-9:
            windows.pop()  # float overshoot past a finished cycle: the lane ends on the cycle-end pose
        kept = [window for window in windows if window[1] > window[0]]
        restore = span["restore"] and segment["stop"] == span["stop"] and segment["stop"] < duration
        if not kept:
            require(not restore, "A removed stage take does not end on its window.")
            continue
        for first, last, clip_in in kept:
            pool.extend((sample(times, values, clip_in), sample(times, values, clip_in + last - first)))
            sub_ulp += f32(last) == f32(first)
        first_phase.setdefault(span["take"], kept[0][2])
        first, last, clip_in = kept[-1]
        rows.append({"take": span["take"], "event": span["event"], "spanStart": span["start"],
                     "start": segment["start"], "stop": last, "phase": phase, "rate": RATE, "repeat": span["repeat"],
                     "length": span["length"], "restoreAtEnd": restore,
                     # a one-shot clock stops at the take end (a loop-mode 0 lane holds its end pose past it)
                     "endTau": clip_in + (last - first) if span["repeat"] else min(clip_in + (last - first),
                                                                                   span["length"]),
                     "finished": finished, "windows": [list(window) for window in kept]})
    if not pool:
        return None
    precision = takes.AXIS_PRECISION[prop]
    emitted, varying = [], []
    for index in range(len(rest)):
        column = [value[index] for value in pool]
        if max(column) - min(column) > precision:
            emitted.append(index)
            varying.append(index)
        elif any(abs(value - rest[index]) > takes.REST_PRECISION for value in column):
            emitted.append(index)
    if not emitted:
        return None
    held = {}
    for take, phase in first_phase.items():
        times, values = channel_keys(take, (joint, prop))
        held[take] = tuple(sample(times, values, phase))
    return {"joint": joint, "prop": prop, "path": path, "property": PROPERTIES[prop], "rest": rest,
            "emitted": emitted, "varying": varying, "rows": rows, "held": held, "lost": lost, "subUlpWindows": sub_ulp}


def _schedule(rows):
    return tuple((row["take"], row["event"], row["start"], row["stop"], row["phase"], row["rate"], row["repeat"],
                  row["endTau"], row["restoreAtEnd"], row["finished"], row.get("kind")) for row in rows)


def _target_data(plan, take, channel_keys):
    """One target of one take clip: every source key (varying) or one held value; other axes at held / rest."""
    count = len(plan["rest"])
    held = plan["held"][take]

    def fill(value):
        return [float(value[index] if index in plan["varying"] else held[index] if index in plan["emitted"]
                      else plan["rest"][index]) for index in range(count)]

    if not plan["varying"]:
        return {"value": fill(held)}
    times, values = channel_keys(take, (plan["joint"], plan["prop"]))
    return {"times": [float(time) for time in times], "values": [fill(value) for value in values]}


def target_axis_keys(target, data):
    """Per-axis Unity keys of one target in one take clip (K2): every key of a varying axis, one key otherwise."""
    count = len(AXES[target["property"]])
    if "value" in data:
        return count
    return len(data["times"]) * len(target["varying"]) + count - len(target["varying"])


def target_records(data):
    """MVSTG06 source records of one target in one take clip (K3)."""
    return 1 if "value" in data else len(data["times"])


def stored_take_budget(motion):
    """K3 of a motion document with ``storedTakes`` (the MVSTG06 editor packet, maintainer decision M1): legacy
    transform keys + material keys + stored source records <= MAX_KEYS."""
    curves = sum(len(curve["keys"]) for curve in motion.get("curves", ()))
    materials = sum(len(curve["keys"]) for curve in motion.get("materialCurves", ()))
    records = sum(target_records(data) for group in motion.get("storedTakes", {}).get("groups", ())
                  for clip in group["clips"] for data in clip["channels"])
    total = curves + materials + records
    return {"curveKeys": curves, "materialKeys": materials, "storedRecords": records, "total": total,
            "maxKeys": MAX_KEYS, "fits": total <= MAX_KEYS}


def compile_stored(stored_channels, *, joints, path_by_name, channel_keys, duration, main_curves, engine=False):
    """Return (stored document or None, receipt fields) for the stored channels of ``compile_takes``
    (``engine``: the lane rows of ``ENGINE_STORED_RULE``)."""
    plans = []
    for (joint, prop), channel_spans in stored_channels:
        plan = _plan_channel(joint, prop, channel_spans, rest=tuple(joints[joint][prop]), path=path_by_name[joint],
                             channel_keys=channel_keys, duration=duration, engine=engine)
        if plan is not None:
            plans.append(plan)
    if not plans:
        return None, {}
    bound = defaultdict(set)
    for curve in main_curves:
        prop, _ = curve["property"].split(".")
        bound[curve["path"]].add(prop)
    for plan in plans:
        require(plan["property"] not in bound[plan["path"]],
                f"A stored take binds {plan['path']} {plan['property']}, which the main stage curves also drive; "
                "a Timeline binding or a native write always covers the whole property (stored takes D8).")
    grouped = {}
    for plan in plans:
        grouped.setdefault(_schedule(plan["rows"]), []).append(plan)
    groups, receipt_groups, overrides, channels = [], [], [], []
    records = sub_ulp = 0
    largest = 0
    for group_index, members in enumerate(grouped.values()):
        rows = members[0]["rows"]
        order = []
        for row in rows:
            if row["take"] not in order:
                order.append(row["take"])
        members.sort(key=lambda plan: (plan["path"], ATTRIBUTES[plan["property"]]))
        targets = [{"path": plan["path"], "property": plan["property"],
                    "rest": [float(value) for value in plan["rest"]],
                    "emitted": "".join("xyzw"[index] for index in plan["emitted"]),
                    "varying": "".join("xyzw"[index] for index in plan["varying"])} for plan in members]
        data = [[_target_data(plan, take, channel_keys) for plan in members] for take in order]
        chunks, current, totals = [], [], [0] * len(order)
        for index, target in enumerate(targets):
            counts = [target_axis_keys(target, data[clip][index]) for clip in range(len(order))]
            require(max(counts) <= MAX_KEYS, f"The stored take channel {target['path']} {target['property']} needs "
                                             f"{max(counts)} keys, over MAX_KEYS {MAX_KEYS}. Keys are never decimated.")
            if current and any(total + count > MAX_KEYS for total, count in zip(totals, counts)):
                chunks.append(current)
                current, totals = [], [0] * len(order)
            current.append(index)
            totals = [total + count for total, count in zip(totals, counts)]
        chunks.append(current)
        segments = [{"clip": order.index(row["take"]), "take": row["take"], "event": row["event"],
                     "start": row["start"], "stop": row["stop"], "phase": row["phase"], "rate": row["rate"],
                     "repeat": row["repeat"], "endTau": row["endTau"], "restoreAtEnd": row["restoreAtEnd"],
                     "finished": row["finished"], "windows": row["windows"],
                     **({"kind": row["kind"]} if "kind" in row else {})} for row in rows]
        lengths = {row["take"]: row["length"] for row in rows}
        name = "+".join(order)
        for chunk_index, chunk in enumerate(chunks):
            group = {"name": f"ElichikaTake/{name}#{chunk_index}", "group": group_index, "chunk": chunk_index,
                     "chunks": len(chunks), "takes": order, "targets": [targets[index] for index in chunk],
                     "clips": [{"take": take, "length": lengths[take],
                                "channels": [data[clip][index] for index in chunk]} for clip, take in enumerate(order)],
                     "segments": segments}
            groups.append(group)
            axis_keys = [sum(target_axis_keys(target, channel) for target, channel in zip(group["targets"],
                                                                                         clip["channels"]))
                         for clip in group["clips"]]
            source_records = [sum(map(target_records, clip["channels"])) for clip in group["clips"]]
            records += sum(source_records)
            largest = max(largest, *axis_keys)
            receipt_groups.append({
                "name": group["name"], "takes": order, "targets": len(group["targets"]), "chunk": chunk_index,
                "chunks": len(chunks), "axisKeys": axis_keys, "sourceRecords": source_records,
                "timelineClips": len(timeline_plan(group, duration)),
                "segments": [{"take": row["take"], "event": row["event"], "start": row["start"], "stop": row["stop"],
                              "phase": row["phase"], "rate": row["rate"], "repeat": row["repeat"],
                              "windows": len(row["windows"]), "endTau": row["endTau"],
                              "hold": "rest" if row["restoreAtEnd"] else row["endTau"],
                              "finished": row["finished"], **({"kind": row["kind"]} if "kind" in row else {})}
                             for row in rows]})
        for plan, target in zip(members, targets):
            overrides.extend(plan["lost"])
            sub_ulp += plan["subUlpWindows"]
            channels.append({"path": plan["path"], "property": plan["property"], "axes": target["emitted"],
                             "varying": target["varying"], "takes": order, "group": group_index})
    document = {"schema": SCHEMA, "rule": STORED_RULE, "duration": duration, "groups": groups}
    main = sum(len(curve["keys"]) for curve in main_curves)
    receipt = {"takeStorage": "stored", "storedRule": STORED_RULE,
               **({"engineStoredRule": ENGINE_STORED_RULE} if engine else {}), "storedChannels": channels,
               "storedGroups": receipt_groups, "overrides": overrides,
               "storedBudget": {"rule": BUDGET_RULE, "maxKeys": MAX_KEYS, "maxBytes": MAX_BYTES,
                                "K1": {"mainTransformKeys": main},
                                "K2": {"largestChunkAxisKeys": largest},
                                "K3": {"storedRecords": records},
                                "subUlpWindows": sub_ulp},
               "clockGate": {"rule": STORED_CLOCK_GATE_RULE,
                             "popSamples": _stored_pop_samples(plans, channel_keys)}}
    return document, receipt


def _stored_pop_samples(plans, channel_keys):
    """``CLOCK_GATE_RULE``'s pop rows on the take clock: lane frames of a varying vector channel whose take time lies
    strictly inside a source segment steep enough that half a float32 step of the take clock exceeds the gate."""
    result = []
    for plan in plans:
        if plan["prop"] == "rotation" or not plan["varying"]:
            continue
        for row in plan["rows"]:
            times, values = channel_keys(row["take"], (plan["joint"], plan["prop"]))
            slopes = [tuple((b - a) / (t1 - t0) for a, b in zip(v0, v1))
                      for t0, t1, v0, v1 in zip(times, times[1:], values, values[1:])]
            if not slopes:
                continue
            steepest = max(abs(slope[index]) for slope in slopes for index in plan["varying"])
            if steepest * .5 * _ulp32(max(row["length"], row["endTau"])) + takes.CLOCK_SLACK <= takes.CLOCK_GATE:
                continue
            for first, last, clip_in in row["windows"]:
                frame = max(0, int((first - row["spanStart"]) * takes.LANE_FRAME_RATE) - 1)
                while True:
                    exact = row["spanStart"] + frame / takes.LANE_FRAME_RATE
                    if exact >= last:
                        break
                    frame += 1
                    if exact < first:
                        continue
                    local = clip_in + row["rate"] * (exact - first)
                    stamp = f32(local)
                    index = bisect_right(times, local) - 1
                    if not (0 <= index < len(slopes) and times[index] < local < times[index + 1]):
                        continue
                    for axis in plan["varying"]:
                        bound = abs(slopes[index][axis]) * .5 * _ulp32(stamp) + takes.CLOCK_SLACK
                        if bound > takes.CLOCK_GATE:
                            result.append({"path": plan["path"], "property": f"{plan['property']}.{'xyz'[axis]}",
                                           "take": row["take"], "event": row["event"], "laneFrame": frame - 1,
                                           "time": exact, "stamp": stamp, "clock": "take",
                                           "segmentSeconds": [times[index], times[index + 1]],
                                           "slope": slopes[index][axis], "bound": bound})
    return result


def _clip_span(start, end):
    """A Timeline clip duration whose double end ``start + duration`` is ``end`` where a double allows it, and never
    after it (touching clips share the exact double; no clip ends after the song)."""
    duration = end - start
    for candidate in (duration, nextafter(duration, inf), nextafter(duration, 0.)):
        if candidate > 0 and start + candidate == end:
            return candidate
    while duration > 0 and start + duration > end:
        duration = nextafter(duration, 0.)
    return duration


def extrapolation_times(rows):
    """``TrackAsset.CalculateExtrapolationTimes`` for clips with Hold pre/post extrapolation (rows: start, duration).
    Returns [(pre time, post time)]."""
    ordered = sorted(range(len(rows)), key=lambda index: rows[index]["start"])
    result = [[0., 0.] for _ in rows]
    for position, i in enumerate(ordered):
        end = rows[i]["start"] + rows[i]["duration"]
        best = inf
        for j in ordered:
            if j == i:
                continue
            delta = rows[j]["start"] - end
            if -K_TIME_EPSILON <= delta < best:
                best = min(best, delta)
            if rows[j]["start"] <= end < rows[j]["start"] + rows[j]["duration"]:
                best = 0.
        result[i][1] = 0. if best <= K_TIME_EPSILON else best
    if ordered:
        result[ordered[0]][0] = max(0., rows[ordered[0]]["start"])
    # every clip's post mode is Hold, so a later clip never gets pre-extrapolation time
    return [tuple(row) for row in result]


def timeline_plan(group, duration):
    """The TimelineClip rows of one stored group's child track: one take clip per ``_windows`` window (clipIn = the
    window's take time, timeScale = rate) and explicit rest clips (before the first segment, and after a segment
    that restores rest until the next one), all with Hold pre/post extrapolation and
    ``CalculateExtrapolationTimes`` times. ``clip`` indexes ``group["clips"]``; None is the group's rest clip.

    A one-shot window that outlasts its take (a loop-mode 0 lane holding its end pose to the window stop) ends its
    row at the take end; the Hold post-extrapolation then holds clipIn + duration = L, so the clip time never
    passes L and nothing depends on how a non-looping clip is sampled past its end. A one-shot window that starts
    at or past the take end (a lane that a higher-order take overrode until or after onset + L resumes there; the
    engine's one-shot clock stays at L, eboot 0x466190) is one zero-length row at the window start with clipIn = L:
    ``ToLocalTime`` gives clipIn + 0 at its start and on its Hold post-extrapolation, so it shows E(L) until the
    next row, as the lane clock's min(tau, L) does.

    Engine rows (``ENGINE_STORED_RULE``, segments with a ``kind``): a window row is one clip at timeScale = rate; a
    one-shot window that outlasts its take is cut at the first double at which the lane clock reaches L and a
    zero-length clip with clipIn = L follows it; a window with a gap after it gets a zero-length clip with clipIn =
    endTau at its stop; a held instant is a zero-length clip with clipIn = its take time; a close instant adds no clip
    (the clip before it holds until the rest clip)."""
    rows = []

    def add(clip, start, end, clip_in, scale):
        if end > start:
            rows.append({"clip": clip, "start": start, "duration": _clip_span(start, end), "clipIn": clip_in,
                         "timeScale": scale})

    def instant(clip, start, clip_in, scale):
        rows.append({"clip": clip, "start": start, "duration": 0., "clipIn": clip_in, "timeScale": scale})

    segments = group["segments"]
    add(None, 0., segments[0]["start"], 0., 1.)
    for index, segment in enumerate(segments):
        length = group["clips"][segment["clip"]]["length"]
        following = segments[index + 1]["start"] if index + 1 < len(segments) else duration
        kind = segment.get("kind")
        if kind is not None:  # ENGINE_STORED_RULE rows
            if kind == "hold":
                instant(segment["clip"], segment["start"], segment["phase"], segment["rate"])
            elif kind == "window":
                (first, last, clip_in), = segment["windows"]
                cut = clip_in + (last - first) * segment["rate"] > length
                if cut:
                    last = first + (length - clip_in) / segment["rate"] if clip_in < length else first
                    # the first double at which the lane clock clipIn + rate*(t - first) reaches L (it is min(tau, L)
                    # from there on)
                    while last > first and clip_in + segment["rate"] * (nextafter(last, -inf) - first) >= length:
                        last = nextafter(last, -inf)
                    while clip_in + segment["rate"] * (last - first) < length:
                        last = nextafter(last, inf)
                    add(segment["clip"], first, last, clip_in, segment["rate"])
                    if last < following:
                        instant(segment["clip"], last, length, segment["rate"])
                else:
                    add(segment["clip"], first, last, clip_in, segment["rate"])
                    if last < following and not segment["restoreAtEnd"] and last < duration:
                        instant(segment["clip"], last, segment["endTau"], segment["rate"])
            if segment["restoreAtEnd"]:
                add(None, segment["stop"], following, 0., 1.)
            continue
        for first, last, clip_in in segment["windows"]:
            if not segment["repeat"] and clip_in + (last - first) * segment["rate"] > length:
                if clip_in >= length:
                    rows.append({"clip": segment["clip"], "start": first, "duration": 0., "clipIn": length,
                                 "timeScale": segment["rate"]})
                    continue
                last = first + (length - clip_in) / segment["rate"]
            add(segment["clip"], first, last, clip_in, segment["rate"])
        following = segments[index + 1]["start"] if index + 1 < len(segments) else duration
        if segment["restoreAtEnd"]:
            add(None, segment["stop"], following, 0., 1.)
    for row, (pre, post) in zip(rows, extrapolation_times(rows)):
        row.update(preExtrapolationMode=HOLD, postExtrapolationMode=HOLD, preExtrapolationTime=pre,
                   postExtrapolationTime=post)
    require(all(row["start"] + row["duration"] <= duration for row in rows),
            "A stored take Timeline clip would end after the song.")
    return rows


def take_clip_curves(group, clip_index):
    """The per-axis curves (``stream_motion`` keys) of one take clip of a group: a varying axis keeps every source
    key with secant (linear) tangents, any other emitted axis one held key; an axis that is not emitted is left to
    ``stream_motion``, which fills it with the rig's rest value."""
    curves = []
    for target, data in zip(group["targets"], group["clips"][clip_index]["channels"]):
        for axis in target["emitted"]:
            index = "xyzw".index(axis)
            if axis in target["varying"]:
                points = [(time, value, False) for time, value in zip(data["times"], data["values"])]
                keys = takes._axis_keys(points, index)
            else:
                value = data["value"] if "value" in data else data["values"][0]
                keys = [[0., value[index], 0., 0., True]]
            curves.append({"path": target["path"], "property": f"{target['property']}.{axis}", "keys": keys})
    return curves


def rest_curves(groups, transforms):
    """One held rest key per axis of every stored property, from the rig (the main clip's stored-property state)."""
    curves = []
    for group in groups:
        for target in group["targets"]:
            field = transforms[target["path"]][FIELDS[target["property"]]]
            for axis in AXES[target["property"]]:
                curves.append({"path": target["path"], "property": f"{target['property']}.{axis}",
                               "keys": [[0., field[axis], 0., 0., True]]})
    return curves


# Reference evaluators (tests and receipts). They read the document only.

def lane_clock(group, time):
    """Editor rule (MVSTG06 evaluator): (clip index, take time) at song time ``time`` (double), clip None = rest."""
    segments = group["segments"]
    index = bisect_right([segment["start"] for segment in segments], time) - 1
    if index < 0:
        return None, 0.
    segment = segments[index]
    length = group["clips"][segment["clip"]]["length"]
    if time < segment["stop"]:
        tau = segment["phase"] + segment["rate"] * (time - segment["start"])
        return segment["clip"], fmod(tau, length) if segment["repeat"] else min(tau, length)
    if segment["restoreAtEnd"]:
        return None, 0.
    return segment["clip"], segment["endTau"]


def lane_clocks(group, times):
    """``lane_clock`` for an array of song times (numpy): (clip index array, -1 = rest; take time array)."""
    import numpy as np

    times = np.asarray(times, dtype=np.float64)
    segments = group["segments"]
    starts = np.array([segment["start"] for segment in segments])
    index = np.searchsorted(starts, times, side="right") - 1
    clip = np.full(times.shape, -1, dtype=np.int64)
    tau = np.zeros(times.shape)
    for k, segment in enumerate(segments):
        mask = index == k
        if not mask.any():
            continue
        length = group["clips"][segment["clip"]]["length"]
        inside = mask & (times < segment["stop"])
        value = segment["phase"] + segment["rate"] * (times[inside] - segment["start"])
        tau[inside] = np.fmod(value, length) if segment["repeat"] else np.minimum(value, length)
        clip[inside] = segment["clip"]
        after = mask & ~(times < segment["stop"])
        if not segment["restoreAtEnd"]:
            tau[after] = segment["endTau"]
            clip[after] = segment["clip"]
    return clip, tau


def stored_values(group, clips, taus):
    """The editor evaluator in float32: per target an array (n, 3 or 4) of the stored pose at the given lane clocks
    (``lane_clocks``): rest, or the take's keys at float32(tau) by binary search and linear interpolation in float32;
    rotations are normalized in float32."""
    import numpy as np

    f = np.float32
    taus32 = np.asarray(taus, dtype=np.float64).astype(f)
    result = []
    for index, target in enumerate(group["targets"]):
        rest = np.array(target["rest"], dtype=np.float64).astype(f)
        values = np.tile(rest, (len(taus32), 1))
        for clip_index, clip in enumerate(group["clips"]):
            mask = clips == clip_index
            if not mask.any():
                continue
            data = clip["channels"][index]
            if "value" in data:
                values[mask] = np.array(data["value"], dtype=np.float64).astype(f)
                continue
            key_times = np.array(data["times"], dtype=np.float64).astype(f)
            key_values = np.array(data["values"], dtype=np.float64).astype(f)
            tau = taus32[mask]
            left = np.searchsorted(key_times, tau, side="right") - 1
            low, high = left < 0, left >= len(key_times) - 1
            middle = ~(low | high)
            out = np.empty((len(tau), key_values.shape[1]), dtype=f)
            out[low] = key_values[0]
            out[high] = key_values[-1]
            i = left[middle]
            t0, t1 = key_times[i], key_times[i + 1]
            weight = ((tau[middle] - t0) / (t1 - t0)).astype(f)
            a, b = key_values[i], key_values[i + 1]
            delta = ((b - a) * weight[:, None]).astype(f)
            out[middle] = (a + delta).astype(f)
            values[mask] = out
        if target["property"] == "localRotation":
            values = normalize32(values)
        result.append(values)
    return result


def normalize32(values):
    """Quaternion normalization in float32 (x*x + y*y + z*z + w*w, sqrt, divide), the evaluator's order."""
    import numpy as np

    f = np.float32
    values = np.asarray(values, dtype=f)
    squares = (values * values).astype(f)
    total = (((squares[:, 0] + squares[:, 1]).astype(f) + squares[:, 2]).astype(f) + squares[:, 3]).astype(f)
    length = np.sqrt(total).astype(f)
    safe = np.where(length > 0, length, f(1))
    return (values / safe[:, None]).astype(f)


def ticks(time):
    """``DiscreteTime.GetNearestTick``: (long)(time / tickValue + 0.5) for non-negative times."""
    import numpy as np

    return np.floor(np.asarray(time, dtype=np.float64) / TICK + .5)


def timeline_clocks(rows, times):
    """The Unity Timeline model of a child track (TimelinePlayable interval query on DiscreteTime ticks, then
    ``TimelineClip.ToLocalTime`` with Hold extrapolation): (row index array, -1 = no clip; clip-local time array)."""
    import numpy as np

    times = np.asarray(times, dtype=np.float64)
    tick = ticks(times)
    row_index = np.full(times.shape, -1, dtype=np.int64)
    local = np.zeros(times.shape)
    for k, row in enumerate(rows):
        start, duration = row["start"], row["duration"]
        pre, post = row["preExtrapolationTime"], row["postExtrapolationTime"]
        extrapolated_start = start - pre
        length = duration + min(post, K_MAX_TIME) + pre
        mask = (tick >= ticks(extrapolated_start)) & (tick < ticks(extrapolated_start + length))
        require(not (mask & (row_index >= 0)).any(), "Two stored take Timeline clips are active at one time.")
        row_index[mask] = k
        end = start + duration
        value = times[mask] - start
        before = times[mask] < start
        after = (times[mask] > end) & (times[mask] - end < post)
        value = np.where(before, 0., np.where(after, duration, value))
        local[mask] = value * row["timeScale"] + row["clipIn"]
    return row_index, local
