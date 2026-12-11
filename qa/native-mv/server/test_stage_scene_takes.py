"""Time-varying source TRS takes reach the streamed Unity clip with their source keys, lanes and overrides."""

from collections import Counter
from contextlib import ExitStack
from fractions import Fraction
import importlib.util
import json
import math
import os
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from zlib import crc32

import numpy as np

import sifac_0540_stage
import stage_scene_takes
from sifac_0540_stage import prepare_stage
from stage_scene_motion import MAX_BYTES, MAX_KEYS, PROPERTIES, _encode_curves
from stage_scene_takes import compile_takes, read_take_sources
from stage_timeline_transforms import stream_motion
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source, sifac_stage_timeline
from webtools.core.model_animation import _evaluate, _streamed
from webtools.core import sifac_actor_motion as actor_motion


_SOURCE_BASIS = {"translation": (1, 1, -1), "rotation": (-1, -1, 1, 1), "scale": (1, 1, 1)}
_FIELDS = {"translation": "m_LocalPosition", "rotation": "m_LocalRotation", "scale": "m_LocalScale"}
_ATTRIBUTES = {1: ("translation", "xyz"), 2: ("rotation", "xyzw"), 3: ("scale", "xyz")}
IDENTITY = (0., 0., 0., 1.)


def f32(value):
    return unpack("<f", pack("<f", value))[0]


def node(name, parent=None, translation=(0., 0., 0.), rotation=IDENTITY, scale=(1., 1., 1.)):
    return {"name": name, "parent": parent, "translation": list(translation), "rotation": list(rotation),
            "scale": list(scale)}


def take(name, channels, *, fps=60., end=120.):
    """A noesis-like take and its ANSK source from Unity-basis keys {(joint, prop): [(frame, value)]}."""
    def source(prop, value):
        return tuple(axis * sign for axis, sign in zip(value, _SOURCE_BASIS[prop]))

    tracks = {}
    for (joint, prop), keys in channels.items():
        track = tracks.setdefault(joint, SimpleNamespace(bone_name=joint, translation=[], rotation=[], scale=[]))
        getattr(track, prop).extend((int(frame), source(prop, value)) for frame, value in keys)
    ansk = {"fps": fps, "endFrame": end,
            "channels": {channel: [(float(frame), source(channel[1], value), 0) for frame, value in keys]
                         for channel, keys in channels.items()}}
    return SimpleNamespace(name=name, end_frame=int(end), fps=fps, tracks=list(tracks.values())), ansk


def event(name, start, duration, *, order, mode=0, clip_in=0., repeat=None, frame=1, source_duration=1):
    repeat = mode != 0 if repeat is None else repeat
    return {"id": f"lane:{order}", "start": start, "duration": duration,
            "stageSourceCue": {"kind": 1, "loopMode": mode, "clip": name},
            "values": {"animationTake": name, "repeat": repeat, "clipIn": clip_in, "sourceCueOrder": [order, 0],
                       "sourceFrame": frame, "sourceDuration": source_duration}}


def clip_end(row, window_stop):
    """A ``compile_cues(loop0="clip_end")`` loop-mode 0 activation: ``row["duration"]`` is already the lane end."""
    return {**row, "values": {**row["values"], "laneEnd": "clip_end", "windowStop": window_stop,
                              "windowMilliseconds": round((window_stop - row["start"]) * 1000), "fadeOutFrames": 8}}


def finish_cycle(row, window_stop, cycle_finish):
    """A ``compile_cues(loop2="finish_cycle_hold")`` loop-mode 2 activation (``row`` carries its phase)."""
    return {**row, "values": {**row["values"], "loop2": "finish_cycle_hold", "windowStop": window_stop,
                              "cycleFinish": cycle_finish, "windowMilliseconds": 0, "fadeOutFrames": 8}}


def stage_of(nodes, takes, material_takes=()):
    return {"hierarchy": {"nodes": nodes, "materials": []}, "motionTakes": [row[0] for row in takes],
            "materialTakes": [{"name": name} for name in material_takes]}


def paths_of(nodes):
    paths = []
    for row in nodes:
        paths.append(row["name"] if row["parent"] is None else paths[row["parent"]] + "/" + row["name"])
    return paths


def transforms_of(nodes):
    return {path: {_FIELDS[prop]: dict(zip("xyzw", row[prop])) for prop in _FIELDS}
            for path, row in zip(paths_of(nodes), nodes)}


def unity_clip(curves, nodes, duration):
    """Validate the keys like the motion encoder, stream them like install(), and decode them like Unity."""
    _encode_curves(bytearray(), curves, "path", PROPERTIES, duration, 0)
    transforms = transforms_of(nodes)
    _, bindings, endpoints, words = stream_motion({"duration": duration, "curves": curves}, transforms)
    decoded = _streamed({"curveCount": len(endpoints), "data": words}, None)
    hashes = {crc32(path.encode()): path for path in transforms}
    columns, index = {}, 0
    for binding in bindings:
        prop, axes = _ATTRIBUTES[binding["attribute"]]
        columns[hashes[binding["path"]], prop] = decoded[index:index + len(axes)]
        index += len(axes)
    if index != len(endpoints):
        raise AssertionError("binding walk does not cover the stream")
    return columns, len(words) * 4


_RESTS = {}


def unity_pose(columns, nodes, path, prop, stamp):
    """The Unity value of one transform property at a float32 time (rest when the clip does not bind it)."""
    rests = _RESTS.get(id(nodes))
    if rests is None or rests[0] is not nodes:
        rests = _RESTS[id(nodes)] = nodes, dict(zip(paths_of(nodes), nodes))
    row = rests[1][path]
    curves = columns.get((path, prop))
    value = tuple(f32(axis) for axis in row[prop]) if curves is None else tuple(
        _evaluate(curve, stamp) for curve in curves)
    if prop == "rotation":
        length = math.hypot(*value)
        value = tuple(axis / length for axis in value)
    return value


_TABLES = {}


def source_pose(keys, fps, local, prop, *, nlerp=False):
    """The ModTools source evaluation (``sifac_actor_motion._sample``: linear, slerp for rotations) of noesis keys
    (source basis -> Unity basis) at a take-local time; ``nlerp`` evaluates the relay's normalized-lerp path."""
    table = _TABLES.get((id(keys), prop))
    if table is None or table[0] is not keys:
        values = np.asarray([[axis * sign for axis, sign in zip(value, _SOURCE_BASIS[prop])] for _, value in keys],
                            dtype=float)
        if prop == "rotation":
            values = actor_motion._continuous(values / np.linalg.norm(values, axis=1, keepdims=True))
        table = _TABLES[id(keys), prop] = keys, np.asarray([frame for frame, _ in keys], dtype=float), values
    _, frames, values = table
    position = local * fps
    if not nlerp or prop != "rotation":
        return tuple(float(axis) for axis in actor_motion._sample((frames, values), np.asarray([position]),
                                                                  angular=prop == "rotation")[0])
    if position <= frames[0] or len(frames) == 1:
        return tuple(values[0])
    if position >= frames[-1]:
        return tuple(values[-1])
    index = int(np.searchsorted(frames, position, side="right")) - 1
    share = (position - frames[index]) / (frames[index + 1] - frames[index])
    lerp = values[index] + (values[index + 1] - values[index]) * share
    return tuple(float(axis) for axis in lerp / np.linalg.norm(lerp))


def ulp32(value):
    """The float32 spacing at ``value`` (Unity's clip clock resolution there)."""
    bits, = unpack("<I", pack("<f", abs(value)))
    return unpack("<f", pack("<I", bits + 1))[0] - unpack("<f", pack("<I", bits))[0]


def within_clock(sample, exact, actual, tolerance):
    """True when ``actual`` matches the source somewhere within two float32 clock steps of the lane time: the
    source range over [t - 2 ulp, t + 2 ulp] widened by ``tolerance`` (vector properties)."""
    delta = 2 * ulp32(f32(exact))
    values = [sample(exact + offset) for offset in (-delta, 0., delta)]
    return all(min(row[i] for row in values) - tolerance <= axis <= max(row[i] for row in values) + tolerance
               for i, axis in enumerate(actual))


def pop_bounds(schedule, joint, prop, exact, stamp):
    """Independent PLAN A2 test 2 clock bound (maintainer decision): per axis |slope| * 0.5 ulp(stamp) + 1e-6 when the
    winning activation's take-local time lies strictly inside a source key segment, else None (Unity basis)."""
    active = [row for row in schedule if f32(row["start"]) <= stamp < f32(row["stop"])
              and any(track.bone_name == joint and getattr(track, prop) for track in row["take"].tracks)]
    if not active:
        return None
    row = max(active, key=lambda item: item["order"])
    keys = getattr(next(track for track in row["take"].tracks if track.bone_name == joint), prop)
    local = row["clipIn"] + (exact - row["start"])
    local = local % row["length"] if row["repeat"] else min(local, row["length"])
    position = local * row["take"].fps
    for (f0, v0), (f1, v1) in zip(keys, keys[1:]):
        if f0 < position < f1:
            seconds = (f1 - f0) / row["take"].fps
            return [abs((b - a) * sign / seconds) * .5 * ulp32(stamp) + CLOCK_SLACK
                    for a, b, sign in zip(v0, v1, _SOURCE_BASIS[prop])]
    return None


def angle_degrees(a, b):
    """Rotation angle between two quaternions (normalized; chord form, exact near zero unlike acos)."""
    a, b = (tuple(axis / math.hypot(*q) for axis in q) for q in (a, b))
    if sum(x * y for x, y in zip(a, b)) < 0:
        b = tuple(-axis for axis in b)
    return math.degrees(4 * math.asin(min(1., math.hypot(*(x - y for x, y in zip(a, b))) / 2)))


def reference_schedule(lanes, takes_by_name, duration):
    """Independent lane model: (start, stop, clipIn, repeat, order, take) per activation of a time-varying take."""
    rows = []
    for lane in lanes:
        for row in lane["events"]:
            values = row["values"]
            name = values.get("animationTake")
            if name not in takes_by_name or row["duration"] <= 0:
                continue
            length = takes_by_name[name].end_frame / takes_by_name[name].fps
            stop = min(duration, row["start"] + row["duration"])
            if not values["repeat"] and values.get("laneEnd") != "clip_end":  # DECISIONS 2.3: no cut at take end
                stop = min(stop, row["start"] + length - values["clipIn"])
            rows.append({"start": row["start"], "stop": stop, "clipIn": values["clipIn"], "repeat": values["repeat"],
                         "order": tuple(values["sourceCueOrder"]), "take": takes_by_name[name], "length": length,
                         "id": row["id"]})
    return rows


def expected_pose(schedule, joint, prop, exact, rest):
    """The source pose at lane time ``exact`` (seconds, float64): the winning activation's take evaluated at its
    local time ``clipIn + (exact - start)``; the last sampled pose when none is active. Which activations are
    active is decided on Unity's float32 clock, where the clip's window keys sit."""
    stamp = f32(exact)
    def keys_of(row):
        track = next((track for track in row["take"].tracks if track.bone_name == joint), None)
        return getattr(track, prop) if track is not None else None

    def local_of(row, at):
        local = row["clipIn"] + (at - row["start"])
        return local % row["length"] if row["repeat"] else min(local, row["length"])

    active = [row for row in schedule if keys_of(row) and f32(row["start"]) <= stamp < f32(row["stop"])]
    if active:
        row = max(active, key=lambda item: item["order"])
        return source_pose(keys_of(row), row["take"].fps, local_of(row, exact), prop), row
    ended = [row for row in schedule if keys_of(row) and f32(row["stop"]) <= stamp]
    if not ended:
        return tuple(rest), None
    row = max(ended, key=lambda item: (f32(item["stop"]), item["order"]))
    return source_pose(keys_of(row), row["take"].fps, local_of(row, row["stop"]), prop), row


# Synthetic stage: a grass_ray-like translation pop and a swinging banner joint.
NODES = [node("root"), node("ray", 0, translation=(0., 0., 182.224)),
         node("bone", 0, rotation=(0., -.70710677, 0., .70710677))]
RAY = take("ray", {("ray", "translation"): [(0, (0., 0., 16.686)), (2, (0., 0., 0.)), (118, (0., 0., 0.)),
                                            (120, (0., 0., 16.446))],
                   ("ray", "rotation"): [(0, IDENTITY), (120, IDENTITY)],
                   ("root", "translation"): [(0, (0., 0., 0.))]})


def swing(degrees, frames, axis=1):
    keys = []
    for frame in range(0, frames + 1, 2):
        angle = math.radians(degrees * math.sin(2 * math.pi * frame / frames)) / 2
        base = (0., -.70710677, 0., .70710677)
        q = [0., 0., 0., math.cos(angle)]
        q[axis] = math.sin(angle)
        x1, y1, z1, w1 = base
        x2, y2, z2, w2 = q
        keys.append((frame, (w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2, w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
                             w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2, w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2)))
    return keys


SWING = take("swing", {("bone", "rotation"): swing(6., 90)}, end=90.)
WAVE = take("wave", {("bone", "rotation"): swing(14.5, 60, axis=2)}, end=60.)


class CompileTakesTest(unittest.TestCase):

    def compile(self, takes, lanes, duration=8., **options):
        stage = stage_of(NODES, takes, options.pop("material_takes", ()))
        return compile_takes(stage, lanes, duration, sources={row[0].name: row[1] for row in takes},
                             base=lambda *_: [], **options)

    def evaluate(self, takes, lanes, curves, duration=8.):
        """Every lane frame matches the source within the gate, or (2-frame pops) within the float32 clock steps."""
        result = evaluate_lanes(NODES, {row[0].name: row[0] for row in takes}, lanes, curves, duration)
        self.assertEqual([row for row in result["exceedances"] if not row["clockLimited"]], [], result["worst"])
        self.assertEqual([row for row in result["exceedances"] if not row["popPass"]], [], result["worst"])
        self.assertLessEqual(result["worst"]["rotation"], GATE["rotation"], result["worst"])
        return sum(result["samples"].values()), result["worst"]

    def test_one_shot_lanes_emit_the_source_keys_and_hold_the_last_pose(self):
        lanes = [{"id": "ray", "events": [event("ray", 1., 1.5, order=1), event("ray", 3., 1., order=2),
                                          event("ray", 4., 3., order=3)]}]
        curves, receipt = self.compile([RAY], lanes)
        curve, = curves
        self.assertEqual((curve["path"], curve["property"]), ("root/ray", "localPosition.z"))
        times = [key[0] for key in curve["keys"]]
        values = [key[1] for key in curve["keys"]]
        before = sifac_native_stage.sifac_stage_spotlight_motion._previous_f32(f32(4.))
        self.assertEqual(times, [0., 1., 1. + 2 / 60, 2.5, 3., 3. + 2 / 60, before, 4., 4. + 2 / 60,
                                 4. + 118 / 60, 6.])
        self.assertEqual(values, [182.224, 16.686, 0., 0., 16.686, 0., 0., 16.686, 0., 0., 16.446])
        self.assertEqual([key[4] for key in curve["keys"]],
                         [True, False, False, True, False, False, True, False, False, False, False])
        self.assertEqual([(row["start"], row["stop"]) for row in receipt["activations"]],
                         [(1., 2.5), (3., 4.), (4., 6.)])
        self.evaluate([RAY], lanes, curves)
        columns, _ = unity_clip(curves, NODES, 8.)
        for stamp, z in ((.5, 182.224), (2.6, 0.), (3.99, 0.), (6.5, 16.446), (8., 16.446)):
            self.assertAlmostEqual(unity_pose(columns, NODES, "root/ray", "translation", f32(stamp))[2], z, 4)

    def test_restore_rest_on_removal_follows_the_mode_0_3_anmt_rule(self):
        lanes = [{"id": "ray", "events": [event("ray", 1., 1.5, order=1), event("ray", 4., 3., order=3)]}]
        curves, receipt = self.compile([RAY], lanes, restore_rest_on_removal=True, material_takes=("ray",))
        columns, _ = unity_clip(curves, NODES, 8.)
        for stamp, z in ((.5, 182.224), (1.2, 0.), (2.6, 182.224), (3.9, 182.224), (5.5, 0.), (6.5, 182.224)):
            self.assertAlmostEqual(unity_pose(columns, NODES, "root/ray", "translation", f32(stamp))[2], z, 3, stamp)
        self.assertTrue(all(row.get("restoresRest") for row in receipt["activations"]))
        self.assertIn("restoreRule", receipt)
        held, _ = self.compile([RAY], lanes, restore_rest_on_removal=True)  # no ANMT block: still held
        columns, _ = unity_clip(held, NODES, 8.)
        self.assertAlmostEqual(unity_pose(columns, NODES, "root/ray", "translation", f32(2.6))[2], 0., 4)
        mode1 = [{"id": "ray", "events": [event("ray", 1., 1.5, order=1, mode=1)]}]
        held, _ = self.compile([RAY], mode1, restore_rest_on_removal=True, material_takes=("ray",))
        columns, _ = unity_clip(held, NODES, 8.)
        self.assertAlmostEqual(unity_pose(columns, NODES, "root/ray", "translation", f32(2.6))[2], 0., 4)

    def test_l0_lane_ends_play_the_take_hold_its_end_and_restore_rest(self):
        """DECISIONS 2.3 (A2-L0): no cut at the take end; the last pose holds to the lane end, which restores rest."""
        lanes = [{"id": "ray", "events": [clip_end(event("ray", 1., 3.5, order=1), 4.5),
                                          clip_end(event("ray", 5., 2., order=2), 5.6)]}]
        curves, receipt = self.compile([RAY], lanes, l0_lane_ends=True)
        self.assertEqual([(row["start"], row["stop"], row["holdsFrom"], row["windowStop"], row.get("restoresRest"))
                          for row in receipt["activations"]], [(1., 4.5, 3., 4.5, True), (5., 7., 7., 5.6, True)])
        self.assertEqual(receipt["l0LaneRule"], stage_scene_takes.L0_LANE_RULE)
        curve, = curves
        seam = sifac_native_stage.sifac_stage_spotlight_motion._previous_f32
        self.assertEqual([(key[0], round(key[1], 3), key[4]) for key in curve["keys"]],
                         [(0., 182.224, True), (1., 16.686, False), (1. + 2 / 60, 0., False),
                          (1. + 118 / 60, 0., False), (3., 16.446, False), (seam(f32(4.5)), 16.446, True),
                          (4.5, 182.224, True), (5., 16.686, False), (5. + 2 / 60, 0., False),
                          (5. + 118 / 60, 0., False), (seam(f32(7.)), 16.446, True), (7., 182.224, False)])
        self.evaluate([RAY], lanes, curves)
        columns, _ = unity_clip(curves, NODES, 8.)
        for stamp, z in ((.5, 182.224), (2., 0.), (3.5, 16.446), (4.49, 16.446), (4.6, 182.224), (6., 0.),
                         (7.5, 182.224), (8., 182.224)):
            self.assertAlmostEqual(unity_pose(columns, NODES, "root/ray", "translation", f32(stamp))[2], z, 3, stamp)
        default = [{"id": "ray", "events": [event("ray", 1., 3.5, order=1), event("ray", 5., 2., order=2)]}]
        with self.assertRaisesRegex(ValueError, "loop0='clip_end'"):
            self.compile([RAY], default, l0_lane_ends=True)
        with self.assertRaisesRegex(ValueError, "loop0='clip_end'"):
            self.compile([RAY], lanes)
        repeat = [{"id": "ray", "events": [clip_end(event("ray", 1., 3.5, order=1, mode=1), 4.5)]}]
        with self.assertRaisesRegex(ValueError, "loop0='clip_end'"):
            self.compile([RAY], repeat, l0_lane_ends=True)

    def test_finish_cycle_hold_lanes_end_on_the_cycle_end_pose(self):
        """A8: a finished loop-mode 2 lane ends on the take-local time = length pose and holds it (no rest), also
        when float rounding leaves a sub-nanosecond window past the cycle end."""
        ramp = take("ramp", {("bone", "translation"): [(0, (0., 0., 0.)), (20, (0., 1., 0.))]}, end=20.)
        start, phase = 3.75 + 225 / 60, 9 / 60
        stop = start + float(Fraction(40 - 9, 60))
        windows = sifac_native_stage.sifac_stage_spotlight_motion._windows(start, stop, phase, 1 / 3, True)
        self.assertTrue(0 < windows[-1][1] - windows[-1][0] < 1e-9)  # the float overshoot this guards against
        row = finish_cycle(event("ramp", start, stop - start, order=1, mode=2, clip_in=phase), start + .2, stop)
        lanes = [{"id": "ramp", "events": [row]}]
        curves, receipt = self.compile([ramp], lanes, duration=12.)
        activation, = receipt["activations"]
        self.assertEqual((activation["loop2"], activation["cycleFinish"], activation["finished"]),
                         ("finish_cycle_hold", stop, True))
        self.assertEqual(receipt["l2FinishRule"], stage_scene_takes.L2_FINISH_RULE)
        curve, = curves
        self.assertEqual(curve["property"], "localPosition.y")
        self.assertAlmostEqual(curve["keys"][-1][1], 1., places=12)  # the f20 pose, not the f0 pose of a next cycle
        self.evaluate([ramp], lanes, curves, duration=12.)
        columns, _ = unity_clip(curves, NODES, 12.)
        for stamp in (stop + .5, 11.):
            self.assertAlmostEqual(unity_pose(columns, NODES, "root/bone", "translation", f32(stamp))[1], 1., places=6)
        cut = finish_cycle(event("ramp", start, 0.5, order=1, mode=2, clip_in=phase), start + .2, stop)
        _, receipt = self.compile([ramp], [{"id": "ramp", "events": [cut]}], duration=12.)
        self.assertFalse(receipt["activations"][0]["finished"])
        with self.assertRaisesRegex(ValueError, "loop-mode 2 stage take"):
            self.compile([ramp], [{"id": "ramp", "events": [finish_cycle(event("ramp", 1., 1., order=1), 1.2, 2.)]}])

    def test_repeat_lanes_loop_on_the_accumulated_clip_in(self):
        lanes = [{"id": "swing", "events": [event("swing", .5, 2.2, order=1, mode=1),
                                            event("swing", 3.2, 2.9, order=2, mode=1, clip_in=2.2),
                                            event("swing", 6.3, 1.7, order=3, mode=2, clip_in=0.)]}]
        curves, receipt = self.compile([SWING], lanes)
        self.assertEqual(sorted(curve["property"] for curve in curves), ["localRotation.w", "localRotation.y"])
        checked, worst = self.evaluate([SWING], lanes, curves)
        self.assertEqual(checked, 132 + 174 + 102)  # bone rotation at every lane frame
        source = SWING[1]["channels"]["bone", "rotation"]
        self.assertLessEqual(len(curves[0]["keys"]), 1 + 3 * 2 + 6 + math.ceil(6.8 * 60 / 2) + 2 * 6)
        self.assertEqual(len(source), 46)
        self.assertEqual([row["phase"] for row in receipt["activations"]], [0., 2.2, 0.])

    def test_the_later_source_cue_order_wins_on_a_shared_channel(self):
        lanes = [{"id": "swing", "events": [event("swing", .5, 6., order=1, mode=1)]},
                 {"id": "wave", "events": [event("wave", 2., 1.5, order=2, mode=2)]}]
        curves, receipt = self.compile([SWING, WAVE], lanes)
        self.evaluate([SWING, WAVE], lanes, curves)
        override, = receipt["overrides"]
        self.assertEqual((override["take"], override["overriddenBy"]), ("swing", [["wave", "lane:2"]]))
        self.assertAlmostEqual(override["activeSeconds"], 4.5)
        reverse = [{"id": "swing", "events": [event("swing", .5, 6., order=3, mode=1)]},
                   {"id": "wave", "events": [event("wave", 2., 1.5, order=2, mode=2)]}]
        curves, receipt = self.compile([SWING, WAVE], reverse)
        self.evaluate([SWING, WAVE], reverse, curves)
        self.assertEqual([row["take"] for row in receipt["overrides"]], ["wave"])
        self.assertEqual(receipt["channels"][0]["takes"], ["swing"])

    def test_constant_non_rest_channels_hold_from_the_first_activation(self):
        fixture = take("fixture", {("bone", "translation"): [(0, (0., 1., 0.)), (60, (0., 1., 0.))],
                                   ("bone", "rotation"): swing(6., 60)}, end=60.)
        late = [{"id": "fixture", "events": [event("fixture", 1., 2., order=1, mode=1)]}]
        curves, _ = self.compile([fixture], late)
        position, = [curve for curve in curves if curve["property"].startswith("localPosition")]
        self.assertEqual((position["property"], position["keys"]), ("localPosition.y",
                                                                    [[0., 0., 0., 0., True], [1., 1., 0., 0., True]]))
        early = [{"id": "fixture", "events": [event("fixture", 0, 2., order=1, mode=1)]}]
        curves, _ = self.compile([fixture], early)
        position, = [curve for curve in curves if curve["property"].startswith("localPosition")]
        self.assertEqual(position["keys"], [[0, 1., 0., 0., True]])  # the relay's constant-scale form

    def test_frame_zero_first_activation_gets_the_relay_lead_extension(self):
        lanes = [{"id": "swing", "events": [event("swing", 0, 2.0, order=1, mode=1, frame=0, source_duration=180),
                                            event("swing", 3.5, 1., order=2, mode=1, clip_in=2.0, frame=180)]}]
        curves, receipt = self.compile([SWING], lanes)
        first, second = receipt["activations"]
        self.assertEqual((first["stop"], first["leadExtension"], second["phase"]), (3.5, 1.5, 3.5))
        self.assertNotIn("leadExtension", second)
        reference, _ = self.compile([SWING], [{"id": "swing", "events": [
            {**lanes[0]["events"][0], "duration": 3.5}, {**lanes[0]["events"][1], "values": {
                **lanes[0]["events"][1]["values"], "clipIn": 3.5, "sourceFrame": 1}}]}])
        self.assertEqual(curves, reference)  # the extension is the relay's clock shift, nothing else
        late = [{"id": "swing", "events": [lanes[0]["events"][0], {**lanes[0]["events"][1], "start": 6.75}]}]
        with self.assertRaisesRegex(ValueError, "frame-0 stage group clock"):
            self.compile([SWING], late)
        one_shot = [{"id": "swing", "events": [event("swing", 0, 2.0, order=1, mode=0, frame=0, source_duration=180),
                                               event("swing", 6.75, 1., order=2, mode=0, frame=180)]}]
        _, receipt = self.compile([SWING], one_shot)
        self.assertEqual([(row["stop"], row["phase"]) for row in receipt["activations"]], [(1.5, 0.), (7.75, 0.)])

    def test_the_key_budget_is_an_error_and_keys_are_never_decimated(self):
        lanes = [{"id": "swing", "events": [event("swing", 0., 8., order=1, mode=1)]}]
        curves, receipt = self.compile([SWING], lanes)
        with patch.object(stage_scene_takes, "MAX_KEYS", receipt["transformKeys"] - 1):
            with self.assertRaisesRegex(ValueError, "over MAX_KEYS .* never decimated"):
                self.compile([SWING], lanes)

    def test_constant_takes_keep_build_motion_curves_and_other_modes_are_rejected(self):
        still = take("still", {("bone", "translation"): [(0, (0., 1., 0.))]})
        seen = []

        def base(stage, tracks, duration):
            seen.append([row.name for row in stage["motionTakes"]])
            return [{"path": "root/bone", "property": "localPosition.y", "keys": [[0., 1., 0., 0., True]]}]

        lanes = [{"id": "x", "events": [event("still", 1., 1., order=1), event("ray", 2., 1., order=2)]}]
        stage = stage_of(NODES, [still, RAY])
        curves, receipt = compile_takes(stage, lanes, 8., sources={"still": still[1], "ray": RAY[1]}, base=base)
        self.assertEqual((seen, receipt["takes"], receipt["ordinaryTakes"]), ([["still"]], ["ray"], ["still"]))
        self.assertEqual(curves[0]["path"], "root/bone")
        stepped = {**RAY[1], "channels": {key: [(f, v, 2) for f, v, _ in rows]
                                          for key, rows in RAY[1]["channels"].items()}}
        with self.assertRaisesRegex(ValueError, "unsupported .*interpolation"):
            compile_takes(stage_of(NODES, [RAY]), lanes, 8., sources={"ray": stepped}, base=lambda *_: [])


class PrepareStageTakesTest(unittest.TestCase):
    """prepare_stage with stand-ins: build_motion_curves is used unless the option is on."""

    def run_prepare(self, real_motion=False, **options):
        stage = {"sha256": "0" * 64, "hierarchy": {"nodes": NODES, "materials": []}, "textures": [],
                 "sourceCues": [], "motionTakes": [RAY[0]], "materialTakes": [], "sourceMaterialEmission": {}}
        lanes = [{"id": "ray", "events": [event("ray", 1., 1.5, order=1)]}]
        calls = []
        with TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            (root / "common").mkdir()
            for name in ("common/character_params.bin", "common/laserbeam1.btx", "stage.btlb", "stock.unity3d"):
                (root / name).write_bytes(name.encode())

            def stub(owner, name, value=None, **kwargs):
                return stack.enter_context(patch.object(owner, name, MagicMock(return_value=value, **kwargs)))

            stub(sifac_stage_source, "load_native", stage)
            stub(sifac_stage_source, "_read_pac", (b"", None))
            stub(sifac_stage_source, "decoder_modules", [None])
            stub(sifac_stage_source, "_arc", {"data.pac": b"", "gimmick_data.gmk": b"gmk", "laser_data.lsb": b"lsb"})
            stub(sifac_stage_source, "read_motion_entries", [])  # CLIP_LOOKUP_DEFAULT_RULE
            stub(sifac_stage_program, "score_clock", (3750, []))
            self.cue_calls = []

            def cues(*args, **kwargs):
                self.cue_calls.append(kwargs)
                if kwargs.get("loop0") == "clip_end" or kwargs.get("loop2") == "finish_cycle_hold":
                    return [{"id": "ray", "events": [clip_end(event("ray", 1., 2., order=1), 2.5)]}]
                return lanes

            stub(sifac_stage_program, "compile_cues", side_effect=cues)
            stub(sifac_stage_emission, "parse_image_color_palette", [])
            stub(sifac_stage_emission, "compile_program", {"events": [], "takes": {}})
            stub(stage_scene_takes, "read_take_sources", {"ray": RAY[1]})

            def relay_style(motion_stage, tracks, duration):  # the relay patches exactly this attribute
                calls.append(sorted(take.name for take in motion_stage["motionTakes"]))
                return []

            if not real_motion:
                stack.enter_context(patch.object(sifac_native_stage, "build_motion_curves", relay_style))
            stub(sifac_stage_material_motion, "compile_native_material_curves", [])
            stub(sifac_native_laser, "compile_schedule", {"fps": 60, "presets": {}, "emitters": []})
            stub(sifac_0540_stage, "_template", side_effect=lambda path, type_, name=None: (path.name, type_, name))
            stub(sifac_0540_stage, "replace_sifac_stage", (b"UnityFS\0stage", {"draws": 1}))
            stub(sifac_0540_stage, "describe_effects", {})
            stub(sifac_0540_stage, "check_stage_brightness", 0)  # the stand-in timeline bytes are no BTLB
            result = prepare_stage(root, root / "stock.unity3d", root / "stage-shader.unity3d",
                                   root / "stock-cube.unity3d", root / "laser-shader.unity3d",
                                   stage_pac=root / "st.pac", stage_timeline_path=root / "stage.btlb",
                                   score_path=root / "score.scd", duration=8., skip_empty_laser_rig=True, **options)
        return result, calls

    def test_default_calls_build_motion_curves_as_before(self):
        (_, motion, receipt), calls = self.run_prepare()
        self.assertEqual((calls, motion["curves"]), ([["ray"]], []))
        self.assertNotIn("timeVaryingTakes", receipt)
        with self.assertRaisesRegex(ValueError, "only to time-varying takes"):
            self.run_prepare(restore_rest_on_removal=True)
        with self.assertRaisesRegex(ValueError, "time-varying transform sampling"):
            self.run_prepare(real_motion=True)  # the real default still rejects a moving take
        (_, motion, _), _ = self.run_prepare(real_motion=True, time_varying_takes=True)
        self.assertEqual([curve["property"] for curve in motion["curves"]], ["localPosition.z"])

    def test_l0_lane_ends_recompile_only_the_take_lanes(self):
        (_, motion, receipt), _ = self.run_prepare(time_varying_takes=True)
        self.assertEqual([sorted(call) for call in self.cue_calls],
                         [["audio_lead", "duration", "motion_entries", "source_id", "take_names", "tempos"]])
        with self.assertRaisesRegex(ValueError, "Loop-mode 0 lane ends apply only to time-varying takes"):
            self.run_prepare(l0_lane_ends=True)
        (_, motion, receipt), _ = self.run_prepare(time_varying_takes=True, l0_lane_ends=True)
        window, lanes = self.cue_calls
        self.assertNotIn("loop0", window)
        self.assertEqual((lanes["loop0"], lanes["take_lengths"]), ("clip_end", {"ray": 2.}))
        self.assertEqual({key: value for key, value in lanes.items() if key not in ("loop0", "take_lengths")}, window)
        takes = receipt["timeVaryingTakes"]
        self.assertEqual(takes["l0LaneRule"], stage_scene_takes.L0_LANE_RULE)
        self.assertEqual([(row["start"], row["stop"], row["holdsFrom"]) for row in takes["activations"]],
                         [(1., 3., 3.)])
        curve, = motion["curves"]
        self.assertEqual((curve["keys"][-1][0], round(curve["keys"][-1][1], 3)), (3., 182.224))

    def test_loop2_recompiles_the_take_lanes_with_finish_cycle_hold(self):
        with self.assertRaisesRegex(ValueError, "Loop-mode 2 take lanes apply only to time-varying takes"):
            self.run_prepare(loop2="finish_cycle_hold")
        with self.assertRaisesRegex(ValueError, "loop-mode 2 lane rule"):
            self.run_prepare(time_varying_takes=True, loop2="repeat")
        self.run_prepare(time_varying_takes=True, loop2="finish_cycle_hold", l0_lane_ends=True)
        window, lanes = self.cue_calls
        self.assertEqual((lanes["loop0"], lanes["loop2"], lanes["take_lengths"]), ("clip_end", "finish_cycle_hold",
                                                                                     {"ray": 2.}))
        self.assertEqual({key: value for key, value in lanes.items() if key not in ("loop0", "loop2", "take_lengths")},
                         window)
        with self.assertRaisesRegex(ValueError, "loop0='clip_end'"):  # the stub's L0 lanes need l0_lane_ends
            self.run_prepare(time_varying_takes=True, loop2="finish_cycle_hold")
        self.assertEqual(self.cue_calls[1]["loop2"], "finish_cycle_hold")
        self.assertNotIn("loop0", self.cue_calls[1])

    def test_option_compiles_the_time_varying_takes_and_records_them(self):
        (_, motion, receipt), calls = self.run_prepare(time_varying_takes=True)
        self.assertEqual(calls, [[]])  # the patched build_motion_curves still gets the constant takes (none)
        curve, = motion["curves"]
        self.assertEqual((curve["path"], curve["property"]), ("root/ray", "localPosition.z"))
        self.assertEqual(receipt["timeVaryingTakes"]["takes"], ["ray"])
        self.assertEqual(receipt["timeVaryingTakes"]["transformKeys"], len(curve["keys"]))
        self.assertEqual(receipt["transformCurves"], 1)


def _load_stage(pac):
    owner = sifac_native_stage._owner

    def heaviest(mesh, joints):  # A1 (skinned flag draw) is a separate adapter; node poses do not depend on it
        try:
            return owner(mesh, joints)
        except ValueError:
            totals = Counter()
            for influences in mesh.skin:
                for joint, weight in influences:
                    totals[joint] += weight
            return max(totals, key=totals.get)

    with patch.object(sifac_native_stage, "_owner", heaviest):
        return sifac_stage_source.load_native(pac)


def source_lanes(stage, root, *, pac=None, **options):
    """compile_cues for 0510. ``options`` (loop0 / loop2 source lane rules) go to compile_cues with the take lengths
    (end frame / fps of each reader). ``pac`` (default ``root / "st011.pac"``): the stage PAC whose motion archive
    entries the default engine clip lookup reads (CLIP_LOOKUP_DEFAULT_RULE)."""
    lead, tempos = sifac_stage_program.score_clock(root / "score_0510_00_daring_ch1.scd")
    names = {row.name for row in stage["motionTakes"]} | {row["name"] for row in stage["materialTakes"]}
    if options:
        options["take_lengths"] = {**{row.name: row.end_frame / row.fps for row in stage["motionTakes"]},
                                   **{row["name"]: row["endFrame"] / row["fps"] for row in stage["materialTakes"]}}
    lanes = sifac_stage_program.compile_cues((root / "scene_stage_0510_00.btlb").read_bytes(), stage["sourceCues"],
                                             audio_lead=lead, tempos=tempos, source_id="sifac-stage", duration=97.5,
                                             take_names=names, motion_entries=sifac_stage_source.read_motion_entries(
                                                 pac or root / "st011.pac", expected_sha256=stage["sha256"]),
                                             **options)
    return lanes


def simulate_loop_mode_2(raw, lead_ms, rows, length_frames, until_seconds):
    """Independent DECISIONS 2.1 evaluation of loop-mode 2 GMK rows at 60 Hz ticks.

    Every op299 cell of every kind-3 track (3:1 and 3:2), in cell order, triggers the rows of its group: stop(1) +
    play() while attached, play() otherwise; play keeps the anim time t (frames; loop mode != 0), sets the loop flag
    and arms the window floor(dur*1000/60) ms + 34 ms. Per tick: events, then the expiry check (clears the loop
    flag), then detach when the unlooped t reaches the take length; t advances one frame per tick and wraps only
    while looping. Returns {row: [(start tick, end tick, phase frames)]} and the detach ticks.
    """
    cells = []
    for track in sifac_stage_timeline.read_timeline(raw):
        if track["kind"] != 3:
            continue
        for row in track["events"]:
            if row["opcode"] == 299 and len(row["payload"]) == 8:
                cells.append((row["sourceFrame"], row["index"], row["sourceDuration"],
                              int.from_bytes(bytes.fromhex(row["payload"]), "little")))
    lead = Fraction(lead_ms * 60, 1000)
    assert lead.denominator == 1
    until = until_seconds * 60
    result, detached = {}, {}
    for name, group in rows.items():
        length = length_frames[name]
        attached = looping = False
        t, expiry, lanes = 0, None, []
        events = sorted(cell for cell in cells if cell[3] == group)
        for tick in range(int(until) + 1):
            for frame, _, duration, _ in events:
                if int(lead) + frame == tick:  # stop(1) then play(), or play(): t kept, window re-armed
                    if lanes and lanes[-1][1] is None:
                        lanes[-1][1] = tick
                    attached = looping = True
                    expiry = Fraction(tick, 60) + Fraction(duration * 1000 // 60 + 34, 1000)
                    lanes.append([tick, None, t % length])
            if attached and looping and Fraction(tick, 60) >= expiry:
                looping = False
            if attached and not looping and t >= length:
                attached = False
                lanes[-1][1] = tick
                detached.setdefault(name, []).append(tick)
            if attached:
                t = t + 1
                if looping:
                    t %= length
        merged = []
        for start, stop, phase in lanes:
            if merged and merged[-1][0] == start:  # a 3:2 cell on the same tick: the same state
                assert merged[-1][2] == phase
                merged[-1][1] = stop
                continue
            merged.append([start, stop, phase])
        result[name] = [(start, until if stop is None else stop, phase) for start, stop, phase in merged]
    return result, detached


GATE = {"translation": 1e-4, "scale": 1e-4, "rotation": 1e-3}  # m (stage units), degrees
CLOCK_SLACK = 1e-6  # the maintainer's pop rule: |err| <= |slope| * 0.5 ulp(float32(stamp)) + 1e-6


def evaluate_lanes(nodes, varying, lanes, curves, duration):
    """Unity value at every 1/60 s lane frame of each time-varying take activation vs the ModTools source evaluation.

    The Unity side is the streamed clip decoded and evaluated like Unity at the float32 stamp of the lane time; the
    source side is the winning activation's take at its exact local time. ``exceedances`` lists every sample over
    ``GATE``; ``clockLimited`` says whether it still matches the source within two float32 clock steps.
    """
    joints = {row["name"] for row in nodes}
    columns, stream_bytes = unity_clip(curves, nodes, duration)
    schedule = reference_schedule(lanes, varying, duration)
    rows = dict(zip((row["name"] for row in nodes), zip(paths_of(nodes), nodes)))
    worst = {"translation": 0., "rotation": 0., "scale": 0., "rotationNlerp": 0.}
    frames, samples, exceedances = Counter(), Counter(), []
    for row in schedule:
        channels = sorted({(track.bone_name, prop) for track in row["take"].tracks if track.bone_name in joints
                           for prop in _FIELDS if getattr(track, prop)})
        for frame in range(math.ceil((row["stop"] - row["start"]) * 60) + 1):
            exact = row["start"] + frame / 60
            stamp = f32(exact)
            if stamp >= f32(row["stop"]):
                break
            frames[row["id"]] += 1
            for joint, prop in channels:
                path, rest = rows[joint]
                expected, winner = expected_pose(schedule, joint, prop, exact, rest[prop])
                actual = unity_pose(columns, nodes, path, prop, stamp)
                if prop == "rotation":
                    difference = angle_degrees(expected, actual)
                    if winner is not None:
                        keys = getattr(next(t for t in winner["take"].tracks if t.bone_name == joint), prop)
                        local = winner["clipIn"] + (exact - winner["start"])
                        local = local % winner["length"] if winner["repeat"] else min(local, winner["length"])
                        nlerped = source_pose(keys, winner["take"].fps, local, prop, nlerp=True)
                        worst["rotationNlerp"] = max(worst["rotationNlerp"], angle_degrees(nlerped, actual))
                else:
                    difference = max(abs(a - b) for a, b in zip(expected, actual))
                worst[prop] = max(worst[prop], difference)
                samples[prop] += 1
                if difference > GATE[prop]:
                    clock = prop != "rotation" and within_clock(
                        lambda at: expected_pose(schedule, joint, prop, at, rest[prop])[0], exact, actual, GATE[prop])
                    bounds = pop_bounds(schedule, joint, prop, exact, stamp) if prop != "rotation" else None
                    pop = bounds is not None and all(abs(a - b) <= max(GATE[prop], bound)
                                                     for a, b, bound in zip(expected, actual, bounds))
                    exceedances.append({"joint": joint, "property": prop, "event": row["id"], "laneFrame": frame,
                                        "time": exact, "stamp": stamp, "source": expected, "unity": actual,
                                        "difference": difference, "clockLimited": clock,
                                        "popBound": None if bounds is None else max(bounds), "popPass": pop})
    return {"worst": worst, "laneFrames": dict(frames), "samples": dict(samples), "streamBytes": stream_bytes,
            "exceedances": exceedances,
            "activations": [(row["take"].name, row["id"], row["start"], row["stop"]) for row in schedule]}


_ST011 = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")
_ST013 = os.environ.get("ELICHIKA_TEST_ST013_INPUTS")
_RELAY = os.environ.get("ELICHIKA_TEST_RELAY_DIR")


@unittest.skipUnless(_ST013 and _RELAY, "Set ELICHIKA_TEST_ST013_INPUTS (st013.pac, the 0510 btlb/scd) and "
                     "ELICHIKA_TEST_RELAY_DIR (relay b13d540 st013_transform_motion.py), and SIFAC_TOOLS_DIR.")
class St013RelayReproductionTest(unittest.TestCase):
    """The generic compiler reproduces the relay's compile_motion curves for the three Cyber takes."""

    def test_relay_curves_key_for_key(self):
        root, relay = Path(_ST013), Path(_RELAY)
        spec = importlib.util.spec_from_file_location("relay_st013_transform_motion",
                                                      relay / "st013_transform_motion.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        stage = sifac_stage_source.load_native(root / "st013.pac")
        stage = {**stage, "sourceSpotlightRotations": {}}
        lanes = source_lanes(stage, root, pac=root / "st013.pac")
        reference = module.compile_motion(stage, lanes, 97.5, source=module.sources(root / "st013.pac"),
                                          base=sifac_native_stage.build_motion_curves)
        curves, receipt = compile_takes(stage, lanes, 97.5, sources=read_take_sources(root / "st013.pac"))
        self.assertEqual(receipt["takes"], ["013_cyber_logorotate", "013_cyber_pulser", "013_cyber_starrotate"])
        relay_curves = {(curve["path"], curve["property"]): curve["keys"] for curve in reference}
        mine = {(curve["path"], curve["property"]): curve["keys"] for curve in curves}
        self.assertEqual(len(mine), len(curves))
        for key, keys in mine.items():
            self.assertEqual(keys, relay_curves[key], key)  # key times, values, slopes and hold flags
        nodes = stage["hierarchy"]["nodes"]
        rest = {f"{path}": row for path, row in zip(paths_of(nodes), nodes)}
        dropped = set(relay_curves) - set(mine)
        for path, prop in dropped:  # only constant components that equal the stage rest value
            kind, axis = prop.split(".")
            field = {"localPosition": "translation", "localRotation": "rotation", "localScale": "scale"}[kind]
            values = {key[1] for key in relay_curves[path, prop]}
            self.assertEqual(len(values), 1, (path, prop))
            self.assertEqual(values.pop(), rest[path][field]["xyzw".index(axis)], (path, prop))
        self.assertEqual(len(dropped), 10)
        self.assertEqual({prop for _, prop in dropped}, {"localRotation.x", "localRotation.y"})
        rotating = {path for path, prop in mine if prop.startswith("localRotation")}
        self.assertEqual({path.rsplit("/", 1)[1] for path in rotating},
                         {"star01_move", "muse_logo_outer", "Dummy001", "Dummy002", "star02_move"})
        # The streamed Unity clips evaluate identically at every 1/60 s.
        ours, _ = unity_clip(curves, nodes, 97.5)
        theirs, _ = unity_clip(reference, nodes, 97.5)
        for path in sorted(rotating):
            for frame in range(0, 5851):
                stamp = f32(frame / 60)
                self.assertEqual(unity_pose(ours, nodes, path, "rotation", stamp),
                                 unity_pose(theirs, nodes, path, "rotation", stamp), (path, frame))


@unittest.skipUnless(_ST011, "Set ELICHIKA_TEST_ST011_INPUTS to a folder with st011.pac and the 0510 btlb/scd "
                     "(and SIFAC_TOOLS_DIR).")
class St011TakesTest(unittest.TestCase):
    """Real source: st011 x 0510 with A8 loop-mode 2 lanes (finish_cycle_hold) and D4 (the later cue wins)."""

    @classmethod
    def setUpClass(cls):
        root = Path(_ST011)
        cls.stage = {**_load_stage(root / "st011.pac"), "sourceSpotlightRotations": {}}
        cls.sources = read_take_sources(root / "st011.pac")
        cls.lanes = source_lanes(cls.stage, root, loop2="finish_cycle_hold")
        cls.curves, cls.receipt = compile_takes(cls.stage, cls.lanes, 97.5, sources=cls.sources)

    @classmethod
    def evaluation(cls):
        if not hasattr(cls, "_evaluation"):
            joints = {row["name"] for row in cls.stage["hierarchy"]["nodes"]}
            varying = {row.name: row for row in cls.stage["motionTakes"] if stage_scene_takes.time_varying(row, joints)}
            cls._evaluation = evaluate_lanes(cls.stage["hierarchy"]["nodes"], varying, cls.lanes, cls.curves, 97.5)
            summary = {key: value for key, value in cls._evaluation.items() if key != "exceedances"}
            print(f"\nst011 x 0510 evaluation ({cls.__name__}, A8, D4): {json.dumps(summary, default=str)}",
                  flush=True)
            for row in cls._evaluation["exceedances"]:
                print(f"  over the gate: {json.dumps(row, default=str)}", flush=True)
        return cls._evaluation

    EXPECTED_POPS = [("sunray_mesh001", "sifac-stage:4:8", 1), ("sunray_mesh001", "sifac-stage:4:10", 1),
                     ("sunray_mesh001", "sifac-stage:4:10", 1199)]

    def test_unity_evaluation_equals_the_source_evaluation_in_every_lane(self):
        """PLAN A2 test 2 as redefined by the maintainer: every lane frame is within 1e-4 m / 1e-3 degrees / 1e-4, or
        (translation and scale only) lies inside a source pop segment within |slope| * 0.5 ulp(float32(stamp)) +
        1e-6. The samples that need the second bound are the grass_ray pop mid-frames; each is in the receipt."""
        result = self.evaluation()
        worst = result["worst"]
        self.assertLessEqual(worst["rotation"], GATE["rotation"], worst)
        self.assertLessEqual(worst["scale"], GATE["scale"], worst)
        failing = [row for row in result["exceedances"] if not row["popPass"]]
        self.assertEqual(failing, [], worst)
        over = [(row["joint"], row["event"], row["laneFrame"]) for row in result["exceedances"]]
        self.assertEqual(over, self.EXPECTED_POPS)
        listed = {(row["path"].rsplit("/", 1)[1], row["event"], row["laneFrame"]): row
                  for row in self.receipt["clockGate"]["popSamples"]}
        self.assertEqual(self.receipt["clockGate"]["rule"], stage_scene_takes.CLOCK_GATE_RULE)
        for row in result["exceedances"]:
            receipt_row = listed[row["joint"], row["event"], row["laneFrame"]]
            self.assertEqual(receipt_row["stamp"], row["stamp"])
            self.assertAlmostEqual(receipt_row["bound"], row["popBound"], delta=1e-9)
            self.assertLessEqual(row["difference"], receipt_row["bound"])
            self.assertGreater(row["difference"], GATE["translation"])
            print(f"  clock-gated sample: {row['joint']} {row['event']} frame {row['laneFrame']} t={row['time']:.6f} "
                  f"|err|={row['difference']:.4e} bound={receipt_row['bound']:.4e} slope={receipt_row['slope']:.3f}",
                  flush=True)

    def test_every_lane_frame_is_evaluated_and_matches_within_the_float32_clock(self):
        result = self.evaluation()
        worst = result["worst"]
        self.assertLessEqual(worst["rotation"], GATE["rotation"], worst)
        self.assertLessEqual(worst["rotationNlerp"], GATE["rotation"], worst)
        self.assertLessEqual(worst["scale"], GATE["scale"], worst)
        self.assertEqual([row for row in result["exceedances"] if not row["clockLimited"]], [])
        events = {(row["take"], row["event"]): (row["start"], row["stop"]) for row in self.receipt["activations"]}
        self.assertEqual({(name, event): (start, stop) for name, event, start, stop in result["activations"]}, events)
        for name, event, start, stop in result["activations"]:  # every 1/60 s stamp inside the lane was checked
            stamps = sum(1 for frame in range(int((stop - start) * 60) + 2) if f32(start + frame / 60) < f32(stop))
            self.assertEqual(result["laneFrames"][event], stamps, event)

    def test_grass_ray_sunray_pop_is_exact(self):
        curve, = [curve for curve in self.curves if curve["path"].endswith("/sunray_mesh001")]
        self.assertEqual(curve["property"], "localPosition.z")
        source = self.sources["grass_ray"]["channels"]["sunray_mesh001", "translation"]
        self.assertEqual([frame for frame, _, _ in source], [0., 2., 1198., 1200.])
        self.assertEqual([round(value[2], 4) for _, value, _ in source], [-16.6863, 0., 0., -16.4465])
        z0, z1200 = -source[0][1][2], -source[3][1][2]
        keys = [(key[0], key[1], key[4]) for key in curve["keys"]]
        seam = sifac_native_stage.sifac_stage_spotlight_motion._previous_f32(f32(74.05))
        nodes = self.stage["hierarchy"]["nodes"]
        rest = next(row for row in nodes if row["name"] == "sunray_mesh001")["translation"][2]
        self.assertEqual((round(z0, 4), round(z1200, 4), round(rest, 3)), (16.6863, 16.4465, 182.224))
        self.assertEqual(keys, [(0., rest, True),
                                (7.5, z0, False), (7.5 + 2 / 60, -0., False), (24.4, 0., True),
                                (59.05, z0, False), (59.05 + 2 / 60, -0., False), (seam, 0., True),
                                (74.05, z0, False), (74.05 + 2 / 60, -0., False), (74.05 + 1198 / 60, -0., False),
                                (74.05 + 20., z1200, False)])
        columns, _ = unity_clip(self.curves, nodes, 97.5)
        path = curve["path"]
        for stamp, z in ((7.5, z0), (7.5 + 2 / 60, 0.), (74.05 + 1198 / 60, 0.), (74.05 + 20, z1200)):
            self.assertEqual(unity_pose(columns, nodes, path, "translation", f32(stamp))[2], f32(z), stamp)

    def test_lanes_overrides_and_budget(self):
        receipt = self.receipt
        rows = [(row["take"], row["start"], row["stop"], row["repeat"], row["loopMode"])
                for row in receipt["activations"]]
        self.assertEqual(rows, [("grass_ray", 7.5, 24.4, False, 0), ("grass_ray", 59.05, 74.05, False, 0),
                                ("grass_ray", 74.05, 94.05, False, 0)] + self.LOOP_MODE_2_ROWS)
        flag = {row["path"].rsplit("/", 1)[1] for row in receipt["overrides"]}
        self.assertEqual(flag, {f"Bone00{i}" for i in (1, 2, 3, 4, 8, 9)} | {"Bone010", "Bone011"})
        self.assertTrue(all(row["take"] == "flagmove_min" and row["activeSeconds"] == 0
                            and row["overriddenBy"] == [["flagmove_max", row["overriddenBy"][0][1]]]
                            for row in receipt["overrides"]))
        self.assertEqual(receipt["transformKeys"], sum(len(curve["keys"]) for curve in self.curves))
        self.assertLess(receipt["transformKeys"], MAX_KEYS)
        _, stream_bytes = unity_clip(self.curves, self.stage["hierarchy"]["nodes"], 97.5)
        self.assertLess(stream_bytes, MAX_BYTES)
        self.assertEqual(sorted(receipt["takes"]), ["candle_color_max", "candle_color_mid", "candle_color_min",
                                                    "chandelier_move", "flagmove_max", "flagmove_min", "grass_ray"])
        self.assertEqual(receipt["ordinaryTakes"], ["godray"])

    # DECISIONS 2.2 (take, start, stop, repeat, loop mode); phases 0, 0, 2.5 s (150 f), 0, 0
    LOOP_MODE_2_ROWS = [("flagmove_min", 7.5, 32.5, True, 2), ("flagmove_min", 59.05, 74.05, True, 2),
                        ("flagmove_min", 74.05, 97.5, True, 2), ("flagmove_max", 74.05, 97.5, True, 2),
                        ("chandelier_move", 74.05, 97.5, True, 2)]

    def test_loop_mode_2_lanes_equal_an_independent_2_1_evaluation(self):
        """A8 test: the DECISIONS 2.2 lane table = an independent tick evaluation of 2.1 on the BTLB cells (both
        kind-3 tracks, in cell order) and GMK rows #26 (L2, g3), #27 (L2, g4), #35 (L2, g4) = compile_cues lanes."""
        root = Path(_ST011)
        cues = {cue["id"]: cue for cue in self.stage["sourceCues"]}
        rows = {cues[number]["clip"]: (number, cues[number]["kind"], cues[number]["loopMode"],
                                       cues[number]["unknownIds"]) for number in (26, 27, 35)}
        self.assertEqual(rows, {"flagmove_min": (26, 1, 2, [-1, 3, -1]), "flagmove_max": (27, 1, 2, [-1, 4, -1]),
                                "chandelier_move": (35, 1, 2, [-1, 4, -1])})
        self.assertEqual(sorted(cue["id"] for cue in self.stage["sourceCues"]
                                if cue["kind"] == 1 and cue.get("loopMode") == 2), [26, 27, 35])
        frames = {row.name: row.end_frame for row in self.stage["motionTakes"]}
        lead, _ = sifac_stage_program.score_clock(root / "score_0510_00_daring_ch1.scd")
        simulated, detached = simulate_loop_mode_2((root / "scene_stage_0510_00.btlb").read_bytes(), lead,
                                                   {name: row[3][1] for name, row in rows.items()}, frames, 97.5)
        table = {name: [(round(start / 60, 9), round(stop / 60, 9), round(phase / 60, 9))
                        for start, stop, phase in lanes] for name, lanes in simulated.items()}
        decisions = {"flagmove_min": [(7.5, 32.5, 0.), (59.05, 74.05, 0.), (74.05, 97.5, 2.5)],
                     "flagmove_max": [(74.05, 97.5, 0.)], "chandelier_move": [(74.05, 97.5, 0.)]}
        self.assertEqual(table, decisions)
        self.assertEqual(detached, {"flagmove_min": [1950]})  # 32.5 s: the cycle after the 24.4 s expiry ends
        compiled = {}
        for lane in self.lanes:
            for row in lane["events"]:
                if row["values"].get("loop2") == "finish_cycle_hold":
                    compiled.setdefault(row["values"]["animationTake"], []).append(
                        (round(row["start"], 9), round(row["start"] + row["duration"], 9),
                         round(row["values"]["clipIn"], 9)))
        self.assertEqual(compiled, decisions)

    def test_a_finished_cycle_holds_its_end_pose(self):
        """flagmove_min: 32.5-59.05 holds the take-local 12.5 s (f750) pose, which A8 samples at the cycle end."""
        nodes = self.stage["hierarchy"]["nodes"]
        columns, _ = unity_clip(self.curves, nodes, 97.5)
        flag = next(row for row in self.stage["motionTakes"] if row.name == "flagmove_min")
        paths = dict(zip((row["name"] for row in nodes), paths_of(nodes)))
        checked = 0
        for track in flag.tracks:
            if track.bone_name not in paths or not track.rotation:
                continue
            end = source_pose(track.rotation, flag.fps, flag.end_frame / flag.fps, "rotation")
            for stamp in (32.5, 40., 59.):
                unity = unity_pose(columns, nodes, paths[track.bone_name], "rotation", f32(stamp))
                self.assertLessEqual(angle_degrees(unity, end), GATE["rotation"], (track.bone_name, stamp))
            checked += 1
        self.assertGreaterEqual(checked, 9)

    def test_without_loop_mode_2_lanes_only_grass_ray_moves(self):
        lanes = source_lanes(self.stage, Path(_ST011))
        curves, receipt = compile_takes(self.stage, lanes, 97.5, sources=self.sources)
        self.assertEqual([(curve["path"].rsplit("/", 1)[1], curve["property"]) for curve in curves],
                         [("sunray_mesh001", "localPosition.z")])
        self.assertEqual({row["take"] for row in receipt["activations"]}, {"grass_ray"})



@unittest.skipUnless(_ST011, "Set ELICHIKA_TEST_ST011_INPUTS (st011.pac, the 0510 btlb/scd) and SIFAC_TOOLS_DIR.")
class St011L0LaneEndsTest(St011TakesTest):
    """A2-L0 + A8 on st011 x 0510: DECISIONS 2.3 loop-mode 0 lanes and 2.2 loop-mode 2 lanes (D4)."""

    @classmethod
    def setUpClass(cls):
        root = Path(_ST011)
        cls.stage = {**_load_stage(root / "st011.pac"), "sourceSpotlightRotations": {}}
        cls.sources = read_take_sources(root / "st011.pac")
        cls.lanes = source_lanes(cls.stage, root, loop0="clip_end", loop2="finish_cycle_hold")
        cls.curves, cls.receipt = compile_takes(cls.stage, cls.lanes, 97.5, sources=cls.sources, l0_lane_ends=True)

    # 4:8 frame 1199 is new: lane 1 now plays the grass_ray end pop (27.4667-27.5 s) before the rest restore
    EXPECTED_POPS = [("sunray_mesh001", "sifac-stage:4:8", 1), ("sunray_mesh001", "sifac-stage:4:8", 1199),
                     ("sunray_mesh001", "sifac-stage:4:10", 1), ("sunray_mesh001", "sifac-stage:4:10", 1199)]

    def test_lane_table_of_decisions_2_3(self):
        """The L0 rows of the DECISIONS 2.3 table: lane, window expiry (fade window start) and take end."""
        rows = [(row["values"]["animationTake"], round(row["start"], 6), round(row["start"] + row["duration"], 6),
                 round(row["values"]["windowStop"], 6), row["values"]["fadeOutFrames"])
                for lane in self.lanes for row in lane["events"] if row["values"].get("laneEnd") == "clip_end"]
        self.assertEqual(sorted(rows), [("godray", 7.5, 27.5, 24.4, 8), ("godray", 59.05, 79.05, 74.084, 8),
                                        ("grass_ray", 7.5, 27.5, 24.4, 8), ("grass_ray", 59.05, 74.05, 74.084, 8),
                                        ("grass_ray", 74.05, 97.5, 117.217, 8)])
        grass = [(row["start"], row["stop"], row["holdsFrom"], row["restoresRest"])
                 for row in self.receipt["activations"] if row["take"] == "grass_ray"]
        self.assertEqual(grass, [(7.5, 27.5, 27.5, True), (59.05, 74.05, 74.05, True), (74.05, 97.5, 94.05, True)])
        self.assertEqual(self.receipt["l0LaneRule"], stage_scene_takes.L0_LANE_RULE)

    def test_grass_ray_sunray_pop_is_exact(self):
        curve, = [curve for curve in self.curves if curve["path"].endswith("/sunray_mesh001")]
        self.assertEqual(curve["property"], "localPosition.z")
        source = self.sources["grass_ray"]["channels"]["sunray_mesh001", "translation"]
        z0, z1200 = -source[0][1][2], -source[3][1][2]
        seam = sifac_native_stage.sifac_stage_spotlight_motion._previous_f32
        nodes = self.stage["hierarchy"]["nodes"]
        rest = next(row for row in nodes if row["name"] == "sunray_mesh001")["translation"][2]
        keys = [(key[0], key[1], key[4]) for key in curve["keys"]]
        self.assertEqual(keys, [(0., rest, True),
                                (7.5, z0, False), (7.5 + 2 / 60, -0., False), (7.5 + 1198 / 60, -0., False),
                                (seam(f32(27.5)), z1200, True), (27.5, rest, True),
                                (59.05, z0, False), (59.05 + 2 / 60, -0., False), (seam(f32(74.05)), 0., True),
                                (74.05, z0, False), (74.05 + 2 / 60, -0., False), (74.05 + 1198 / 60, -0., False),
                                (74.05 + 20., z1200, False), (97.5, z1200, False)])
        columns, _ = unity_clip(self.curves, nodes, 97.5)
        path = curve["path"]
        for stamp, z in ((7.5, z0), (7.5 + 2 / 60, 0.), (24.4, 0.), (27.5, rest), (40., rest), (74.05 + 20, z1200),
                         (97.5, z1200)):
            self.assertEqual(unity_pose(columns, nodes, path, "translation", f32(stamp))[2], f32(z), stamp)

    def test_lanes_overrides_and_budget(self):
        receipt = self.receipt
        rows = [(row["take"], row["start"], row["stop"], row["repeat"], row["loopMode"])
                for row in receipt["activations"]]
        self.assertEqual(rows, [("grass_ray", 7.5, 27.5, False, 0), ("grass_ray", 59.05, 74.05, False, 0),
                                ("grass_ray", 74.05, 97.5, False, 0)] + self.LOOP_MODE_2_ROWS)
        self.assertEqual(receipt["transformKeys"], sum(len(curve["keys"]) for curve in self.curves))
        self.assertLess(receipt["transformKeys"], MAX_KEYS)
        _, stream_bytes = unity_clip(self.curves, self.stage["hierarchy"]["nodes"], 97.5)
        self.assertLess(stream_bytes, MAX_BYTES)
        self.assertEqual(receipt["ordinaryTakes"], ["godray"])

    def test_key_budget_with_the_w2_lanes(self):
        """PLAN A2 test 4 with the DECISIONS lanes: about 83.7k keys expected, under MAX_KEYS; never decimated."""
        receipt = self.receipt
        _, stream_bytes = unity_clip(self.curves, self.stage["hierarchy"]["nodes"], 97.5)
        takes = Counter()
        for row in receipt["channels"]:
            takes["+".join(row["takes"])] += row["keys"]
        print(f"\n  key budget (A2 + A2-L0 + A8): {receipt['transformKeys']} transform keys, {stream_bytes} stream bytes, "
              f"{dict(takes)}", flush=True)
        self.assertEqual(receipt["transformKeys"], 84140)
        self.assertEqual(dict(takes), {"flagmove_max+flagmove_min": 77082, "chandelier_move": 7044, "grass_ray": 14})
        self.assertLess(receipt["transformKeys"], MAX_KEYS)
        self.assertLess(stream_bytes, MAX_BYTES)

    def test_without_loop_mode_2_lanes_only_grass_ray_moves(self):
        lanes = source_lanes(self.stage, Path(_ST011), loop0="clip_end")
        curves, receipt = compile_takes(self.stage, lanes, 97.5, sources=self.sources, l0_lane_ends=True)
        self.assertEqual([(curve["path"].rsplit("/", 1)[1], curve["property"]) for curve in curves],
                         [("sunray_mesh001", "localPosition.z")])
        self.assertEqual({row["take"] for row in receipt["activations"]}, {"grass_ray"})


if __name__ == "__main__":
    unittest.main()
