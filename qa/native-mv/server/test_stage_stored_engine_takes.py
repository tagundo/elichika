"""Stored engine takes (stage_stored_takes.ENGINE_STORED_RULE): every time-varying take stored once and replayed per
lane window at the engine take speed, against the unrolled ENGINE_RULE path, with tolerance 0.

The reference is what the unrolled compile_takes(engine=True) writes for a channel: each _windows window (first, last,
clipIn) shows the source keys at clipIn + (t - first) (key times / speed), each freeze / kind-3 fade piece shows its
held pose, and a rest restore shows the rest pose; between them the last pose holds. The stored path must show the
same source pose, bit for bit, on the editor lane clock (MVSTG06, lane_clocks, the native evaluator) and on the Unity
Timeline clock (timeline_plan rows through the TimelinePlayable / ToLocalTime model) at every 60 Hz update."""

from bisect import bisect_right
from collections import defaultdict
from math import ceil, inf, nextafter
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

import stage_scene_takes
import stage_stored_takes as stored_takes
from stage_scene_takes import compile_takes
from stage_stored_takes import ENGINE_STORED_RULE, lane_clocks, timeline_clocks, timeline_plan
from test_stage_scene_takes import NODES, RAY, SWING, WAVE, clip_end, event, finish_cycle, paths_of, stage_of
from test_stage_stored_takes import DELTA_REP, compare, emitted_axes, split
from test_stage_take_engine_lanes import ADVANCE, SPEED, engine
from webtools.core import sifac_stage_spotlight_motion as rotations


def unrolled_pieces(stage, lanes, duration, **options):
    """compile_takes(take_storage='unrolled') (MAX_KEYS lifted: the reference only) with what it writes for every
    channel recorded in order: ('window', first, last, clipIn, times, values), ('hold', first, last, pose) and
    ('restore', stamp, rest). Returns (curves, receipt, {(joint, prop): pieces})."""
    pieces = defaultdict(list)
    vector, rotation, restore = (stage_scene_takes._append_vector_window, rotations._append_window,
                                 stage_scene_takes._restore)

    def recorder(original):
        def append(points, first, last, phase, times, values):
            caller = sys._getframe(1).f_locals
            channel = caller["joint"], caller["prop"]
            if times is caller["times"]:
                pieces[channel].append(("window", first, last, phase, times, values))
            else:  # an ENGINE_RULE held piece: append(points, first, last, 0., [0.], [pose])
                pieces[channel].append(("hold", first, last, values[0]))
            return original(points, first, last, phase, times, values)
        return append

    def restored(points, stamp, rest, rotation_):
        caller = sys._getframe(1).f_locals
        pieces[caller["joint"], caller["prop"]].append(("restore", stamp, rest))
        return restore(points, stamp, rest, rotation_)

    with patch.object(stage_scene_takes, "_append_vector_window", recorder(vector)), \
            patch.object(rotations, "_append_window", recorder(rotation)), \
            patch.object(stage_scene_takes, "_restore", restored), \
            patch.object(stage_scene_takes, "MAX_KEYS", 10 ** 8):
        curves, receipt = compile_takes(stage, lanes, duration, take_storage="unrolled", **options)
    return curves, receipt, pieces


def _sampler(prop):
    return rotations._sample if prop == "rotation" else stage_scene_takes._sample_vector


def reference_poses(pieces, rest, prop, times):
    """The unrolled pose of one channel at each time (double clock): the last piece that started at or before it."""
    sample = _sampler(prop)
    starts = [piece[1] for piece in pieces]
    result = []
    for time in times:
        index = bisect_right(starts, time) - 1
        if index < 0:
            result.append(tuple(rest))
            continue
        piece = pieces[index]
        if piece[0] == "window":
            _, first, last, phase, keys, values = piece
            result.append(tuple(sample(keys, values, phase + (min(time, last) - first))))
        elif piece[0] == "hold":
            result.append(tuple(piece[3]))
        else:
            result.append(tuple(rest))
    return result


def source_keys(stage, sources, take, joint, prop):
    """A take's channel keys on its own clock (take seconds), as compile_takes reads them."""
    joints = {row["name"]: row for row in stage["hierarchy"]["nodes"]}
    source = sources[take]
    channel = source["channels"][joint, prop]
    basis = stage_scene_takes._BASIS[prop]
    if prop == "rotation":
        return rotations._key_values(channel, basis, source["fps"], joints[joint][prop])
    return stage_scene_takes._vector_key_values(channel, basis, source["fps"])


def update_times(duration):
    """Every 60 Hz update of the song: k / 60 < duration."""
    frames = np.arange(int(ceil(duration * stage_scene_takes.LANE_FRAME_RATE)) + 1)
    times = frames / stage_scene_takes.LANE_FRAME_RATE
    return times[times < duration]


def boundary_times(document, pieces, duration):
    """Every row start / stop and piece start / end, and the double just before each."""
    edges = {0.}
    for group in document["groups"]:
        for segment in group["segments"]:
            edges.update((segment["start"], segment["stop"]))
    for channel in pieces.values():
        for piece in channel:
            edges.update(piece[1:3] if piece[0] != "restore" else piece[1:2])
    edges |= {nextafter(edge, -inf) for edge in edges}
    return np.array(sorted(edge for edge in edges if 0. <= edge < duration))


def exact_check(stage, sources, pieces, document, duration, times):
    """(report, mismatches): the stored pose on the editor lane clock and on the Timeline clock against the unrolled
    reference at ``times``, compared with ==, every axis, on the source keys.

    The editor clock has no exception. The Timeline clock resolves time on DiscreteTime ticks (1e-12 s): at a sample
    less than a tick away from a Timeline row boundary b (a ``tickSeam``; a frame-aligned piece start such as a kind-3
    fade frame fadeStart + j/60 rounds to either side of the update k/60 in double) it must show the reference at b or
    just before b, exactly."""
    names = dict(zip(paths_of(stage["hierarchy"]["nodes"]), (row["name"] for row in stage["hierarchy"]["nodes"])))
    joints = {row["name"]: row for row in stage["hierarchy"]["nodes"]}
    report = {"samples": 0, "rest": 0, "window": 0, "hold": 0, "targets": 0, "tickSeams": 0}
    mismatches = []
    for group in document["groups"]:
        clips, taus = lane_clocks(group, times)
        rows = timeline_plan(group, duration)
        row_index, local = timeline_clocks(rows, times)
        if (row_index < 0).any():
            mismatches.append((group["name"], "timeline gap", float(times[row_index < 0][0])))
            continue
        timeline = [-1 if rows[index]["clip"] is None else rows[index]["clip"] for index in row_index]
        edges = np.array(sorted({edge for row in rows for edge in (row["start"], row["start"] + row["duration"])}))
        nearest = np.clip(np.searchsorted(edges, times), 1, len(edges) - 1)
        seam_edges = [[edge for edge in edges[index - 1:index + 1]
                       if edge != time and abs(edge - time) < stored_takes.TICK] for index, time in zip(nearest, times)]
        kinds = {index: segment.get("kind") for index, segment in enumerate(group["segments"])}
        starts = np.array([segment["start"] for segment in group["segments"]])
        segment_index = np.searchsorted(starts, times, side="right") - 1
        for target in group["targets"]:
            joint, prop = names[target["path"]], stored_takes.SOURCE_PROPERTIES[target["property"]]
            rest = tuple(joints[joint][prop])
            sample = _sampler(prop)
            keys = [source_keys(stage, sources, clip["take"], joint, prop) for clip in group["clips"]]
            channel = pieces[joint, prop]
            expected = reference_poses(channel, rest, prop, times)
            report["targets"] += 1
            for k, time in enumerate(times):
                editor = rest if clips[k] < 0 else tuple(sample(*keys[clips[k]], float(taus[k])))
                played = rest if timeline[k] < 0 else tuple(sample(*keys[timeline[k]], float(local[k])))
                report["samples"] += 1
                state = "rest" if clips[k] < 0 else ("hold" if kinds[segment_index[k]] in ("hold", "close")
                                                     else "window")
                report[state] += 1
                allowed = [expected[k]]
                if seam_edges[k]:
                    report["tickSeams"] += 1
                    sides = [side for edge in seam_edges[k] for side in (edge, nextafter(edge, -inf))]
                    allowed += reference_poses(channel, rest, prop, sides)
                if editor != expected[k] or played not in allowed:
                    mismatches.append((group["name"], target["path"], target["property"], float(time),
                                       expected[k], editor, played))
    return report, mismatches


class StoredEngineTakeTest(unittest.TestCase):
    """Synthetic engine lanes: the stored rows of each ENGINE_RULE case and the exact replay."""

    def compile(self, takes, lanes, duration=8., material_takes=()):
        stage = stage_of(NODES, takes, material_takes)
        sources = {row[0].name: row[1] for row in takes}
        options = dict(sources=sources, base=lambda *_, **__: [], l0_lane_ends=True, restore_rest_on_removal=True,
                       engine=True)
        unrolled, unrolled_receipt, pieces = unrolled_pieces(stage, lanes, duration, **options)
        curves, receipt, document = compile_takes(stage, lanes, duration, take_storage="stored", **options)
        main, moved = split(unrolled, document)
        self.assertEqual(curves, main)
        self.assertEqual({(curve["path"], curve["property"]) for curve in moved}, emitted_axes(document))
        self.assertEqual(receipt["activations"], unrolled_receipt["activations"])
        self.assertEqual(receipt["engineStoredRule"], ENGINE_STORED_RULE)
        sets = update_times(duration), boundary_times(document, pieces, duration)
        for times in sets:
            report, mismatches = exact_check(stage, sources, pieces, document, duration, times)
            self.assertEqual(mismatches, [])
            self.assertGreater(report["samples"], 0)
        self.encodes(duration, curves, document, np.concatenate(sets))
        return document, receipt

    def encodes(self, duration, curves, document, times):
        """The MVSTG06 editor packet takes the rows, and the host build of the editor evaluator plays them bitwise as
        lane_clocks / stored_values at ``times``."""
        import shutil

        from stage_scene_motion import encode_motion
        from test_stage_scene_motion import assert_native_matches_python

        packet = encode_motion({"duration": duration, "curves": curves, "storedTakes": document}, 101, "Stage", "Rig")
        if shutil.which("c++"):
            assert_native_matches_python(self, packet, document, times)

    @staticmethod
    def rows(document):
        segments = document["groups"][0]["segments"]
        return [(row["kind"], row["start"], row["stop"], row["phase"], row["rate"], row["endTau"],
                 row["restoreAtEnd"], row["finished"]) for row in segments]

    def test_a_clip_end_lane_is_one_row_at_the_take_speed_from_the_take_advance_and_restores_rest(self):
        """Loop mode 0, clip_end: clipIn = takeAdvance (2 frames) in take time, rate 2; the take (2 s) ends at
        1 + (2 - 2/60) / 2 s, the clock stops at L and the lane end (2 s) restores rest."""
        lanes = [{"id": "ray", "events": [clip_end(engine(event("ray", 1., 1., order=1, clip_in=ADVANCE)), 2.)]}]
        document, receipt = self.compile([RAY], lanes)
        self.assertEqual(self.rows(document), [("window", 1., 2., ADVANCE, SPEED, 2., True, False)])
        rows = timeline_plan(document["groups"][0], 8.)
        cut = 1. + (2. - ADVANCE) / SPEED
        self.assertEqual([(row["clip"], row["start"], row["duration"], row["clipIn"], row["timeScale"])
                          for row in rows],
                         [(None, 0., 1., 0., 1.), (0, 1., stored_takes._clip_span(1., cut), ADVANCE, SPEED),
                          (0, cut, 0., 2., SPEED), (None, 2., 6., 0., 1.)])

    def test_a_loop_lane_is_one_row_per_cycle_and_a_freeze_holds_its_frozen_take_time(self):
        """TAKE_FREEZE_RULE: rows per 1.5 s take cycle at rate 2, then one held instant at freezeStart showing
        freezeClipIn wrapped into the take; loop mode 1 keeps the pose after the lane."""
        freeze = 1. + 118 / 60
        row = engine(event("swing", 1., 2., order=1, mode=1, clip_in=ADVANCE), freezeStart=freeze,
                     freezeClipIn=ADVANCE + SPEED * (freeze - 1.))
        document, _ = self.compile([SWING], [{"id": "swing", "events": [row]}])
        rows = self.rows(document)
        self.assertEqual([row[0] for row in rows], ["window", "window", "window", "hold"])
        self.assertEqual(rows[0][1:5], (1., 1. + (1.5 - ADVANCE) / SPEED, ADVANCE, SPEED))
        self.assertEqual(rows[-1][1:4], (freeze, nextafter(freeze, inf), (ADVANCE + SPEED * (freeze - 1.)) % 1.5))
        self.assertFalse(rows[-1][6])

    def test_a_kind_3_fade_is_one_held_instant_per_fade_frame(self):
        fade = 1. + 118 / 60
        times = [.5, .4, .3, .2, .1, .05, .02, 0.]
        row = engine(event("swing", 1., 2., order=1, mode=1, clip_in=ADVANCE), kind3Clip="run_then_fade",
                     fadeStart=fade, fadeClipIn=times, fadeStop=fade + 8 / 60, fadeOutFrames=8)
        row["stageSourceCue"] = {**row["stageSourceCue"], "kind": 3}
        document, _ = self.compile([SWING], [{"id": "swing", "events": [row]}])
        holds = [row for row in self.rows(document) if row[0] == "hold"]
        self.assertEqual([row[1] for row in holds], [fade + (index + 1) / 60 for index in range(8)])
        self.assertEqual([row[3] for row in holds], times)
        rows = timeline_plan(document["groups"][0], 8.)
        self.assertEqual([(row["start"], row["clipIn"]) for row in rows if row["duration"] == 0.][-8:],
                         [(fade + (index + 1) / 60, time) for index, time in enumerate(times)])

    def test_a_fade_cut_by_the_next_activation_drops_its_last_held_instant(self):
        """The last fade time is shown on fadeStop; when the lane's next activation starts there, that instant is
        never shown (the unrolled points replace it with the next window too)."""
        fade = 1. + 118 / 60
        times = [.5, .4, .3, .2, .1, .05, .02, 0.]
        first = engine(event("swing", 1., 2., order=1, mode=1, clip_in=ADVANCE), kind3Clip="run_then_fade",
                       fadeStart=fade, fadeClipIn=times, fadeStop=fade + 8 / 60, fadeOutFrames=8)
        first["stageSourceCue"] = {**first["stageSourceCue"], "kind": 3}
        second = engine(event("swing", fade + 8 / 60, 2., order=2, mode=1, clip_in=ADVANCE))
        document, _ = self.compile([SWING], [{"id": "swing", "events": [first, second]}])
        rows = self.rows(document)
        holds = [row for row in rows if row[0] == "hold"]
        self.assertEqual([row[1] for row in holds], [fade + (index + 1) / 60 for index in range(7)])
        self.assertEqual(rows[len(rows) - [row[0] for row in reversed(rows)].index("hold")][1], fade + 8 / 60)

    def test_a_loop_mode_3_anmt_take_restores_rest_after_its_frozen_pose(self):
        """Loop mode 3 with an ANMT block rests at its lane end; a freeze before it needs a closing instant that keeps
        the frozen pose until the lane end."""
        freeze = 1.5
        row = engine(event("swing", 1., 2., order=1, mode=3, clip_in=ADVANCE), freezeStart=freeze,
                     freezeClipIn=ADVANCE + SPEED * (freeze - 1.))
        document, _ = self.compile([SWING], [{"id": "swing", "events": [row]}], material_takes=("swing",))
        rows = self.rows(document)
        self.assertEqual([row[0] for row in rows], ["window", "hold", "close"])
        self.assertEqual(rows[-1][1:3], (nextafter(3., -inf), 3.))
        self.assertEqual((rows[-1][3], rows[-1][5], rows[-1][6]), (rows[1][3], rows[1][3], True))

    def test_loop_mode_2_finish_cycle_hold_ends_on_the_finished_cycle(self):
        """L2_FINISH_RULE at the take speed: the lane repeats from the carried phase until the cycle that runs at the
        window expiry ends, then holds the cycle-end pose."""
        start, phase = 1., ADVANCE
        finish = start + (1.5 - phase) / SPEED + 1.5 / SPEED
        row = finish_cycle(engine(event("swing", start, finish - start, order=1, mode=2, clip_in=phase)),
                           start + 1., finish)
        document, receipt = self.compile([SWING], [{"id": "swing", "events": [row]}])
        rows = self.rows(document)
        self.assertEqual([row[0] for row in rows], ["window", "window"])
        self.assertTrue(rows[-1][7])
        self.assertEqual(rows[-1][5], 1.5)

    def test_two_lanes_on_one_joint_alternate_rows_by_source_cue_order(self):
        swing_lane = {"id": "swing", "events": [engine(event("swing", 1., 2., order=1, mode=1, clip_in=ADVANCE))]}
        wave_lane = {"id": "wave", "events": [engine(event("wave", 2., 2., order=2, mode=1, clip_in=ADVANCE))]}
        document, _ = self.compile([SWING, WAVE], [swing_lane, wave_lane], material_takes=("swing", "wave"))
        group, = document["groups"]
        self.assertEqual(group["takes"], ["swing", "wave"])
        self.assertEqual({segment["take"] for segment in group["segments"] if segment["start"] >= 2.}, {"wave"})

    def test_a_speed_that_is_not_a_power_of_two_is_refused(self):
        lanes = [{"id": "ray", "events": [clip_end(engine(event("ray", 1., 1., order=1, clip_in=ADVANCE)), 2.)]}]
        lanes[0]["events"][0]["values"]["speed"] = 1.5
        stage = stage_of(NODES, [RAY])
        with self.assertRaisesRegex(ValueError, "power-of-two speed"):
            compile_takes(stage, lanes, 8., sources={"ray": RAY[1]}, base=lambda *_, **__: [], l0_lane_ends=True,
                          restore_rest_on_removal=True, engine=True, take_storage="stored")


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_LIVE_ZIP = os.environ.get("SIFAC_TEST_LIVE_ZIP")
_ST011 = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")
_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
_SKIN = os.environ.get("ELICHIKA_TEST_STAGE_SKIN_TEMPLATE")
_LASER = os.environ.get("SIFAC_TEST_LASER_TEXTURE")
_TOOLS = os.environ.get("SIFAC_TOOLS_DIR")

# (stage, soundtrack duration): 0510 97.5 s (the st011 inputs), 0540 / 0550 the measured soundtracks of the solo
# builds, 0340 the HCA fmt sample count of the base sound/music.awb wave 29 (research r8: 0340 plays entry 29),
# 6153601 samples at 48 kHz.
ENGINE_SONG_DATA = {"0510": ("st011", 97.5), "0540": ("st004", 5_313_601 / 48_000),
                    "0550": ("st001", 5_090_015 / 44_100), "0340": ("st019", 6_153_601 / 48_000)}


class _Captured(Exception):
    pass


def song_files(folder, song):
    """The song's scene BTL and score PAC from the PS4 live.zip (live/<song>/<song>.pac)."""
    import zipfile

    from webtools.core import sifac_stage_source

    native = sifac_stage_source.decoder_modules()[0]
    with zipfile.ZipFile(_LIVE_ZIP) as archive:
        live = sifac_stage_source._arc(archive.read(f"live/{song}/{song}.pac"), native)
    timeline = Path(folder) / f"scene_stage_{song}_00.btlb"
    timeline.write_bytes(sifac_stage_source._arc(live["timeline.pac"], native)[timeline.name])
    score = Path(folder) / "score.pac"
    score.write_bytes(live["score.pac"])
    return timeline, score


def prepare_engine_song(song, *, take_storage, stop_at_takes):
    """prepare_stage(engine_rules="e3") on the song's own data with the run options of the rebuild. With
    ``stop_at_takes`` it returns the take step's inputs (stage, lanes, duration, options) without building; otherwise
    (take step outputs, result or the refusal)."""
    import sifac_0540_stage
    from webtools.core import sifac_stage_source

    stage_id, duration = ENGINE_SONG_DATA[song]
    pac = Path(_PACS) / f"{stage_id}.pac"
    skinned = bool(sifac_stage_source.load_native(pac, skinned_draws=True).get("skinnedDraws"))
    stock, compiled = Path(_STOCK), []
    original = sifac_0540_stage._transform_curves

    def spy(*args):
        if stop_at_takes:
            compiled.append(args)
            raise _Captured
        compiled.append(original(*args))
        return compiled[-1]

    with TemporaryDirectory() as folder, patch.object(sifac_0540_stage, "_transform_curves", spy):
        root = Path(folder)
        (root / "common").mkdir()
        (root / "common/character_params.bin").write_bytes((Path(_ST011) / "character_params.bin").read_bytes())
        (root / "common/laserbeam1.btx").write_bytes(Path(_LASER).read_bytes())
        timeline, score = song_files(folder, song)
        try:
            result = sifac_0540_stage.prepare_stage(
                root, stock / "stage.unity3d", stock / "stage-shader.unity3d", stock / "stage-cube.unity3d",
                stock / "laser-shader.unity3d", standalone_output=root / "standalone", stage_pac=pac,
                stage_timeline_path=timeline, score_path=score, duration=duration, skip_empty_laser_rig=True,
                source_render_states=True, source_draw_order=True, byte_quantized_ramps=True, time_varying_takes=True,
                restore_rest_on_removal=True, l0_lane_ends=True, loop2="finish_cycle_hold", material_lane_ends=True,
                engine_rules="e3", take_storage=take_storage,
                **({"skinned_draws": True, "skin_template": Path(_SKIN)} if skinned else {}))
        except _Captured:
            return compiled[0]
        except ValueError as error:
            return compiled, error
    return compiled, result


# song: the take activations (per loop mode, and those with a clip_end lane end, a loop-mode 2 finish, a freeze, a
# kind-3 clip and a kind-3 fade start), the stored engine rows by kind (with the rows that restore rest and the
# finished cycles), groups, Timeline clips, main transform keys (K1), largest chunk axis keys (K2), stored records
# (K3), the stored take stream bytes of the Timeline child tracks (K4; with ELICHIKA_TEST_TIMELINE_DONOR also written
# into the donor Timeline bundle), the unrolled engine transform keys (the MAX_KEYS refusal of the unrolled path)
# and the 60 Hz samples compared per state. On these four songs no time-varying take activation freezes or fades
# inside the song (0550's kind-3 lane fades at 119.031 s, after its 115.42 s soundtrack), so the freeze, fade and
# close rows are proven on the synthetic lanes of StoredEngineTakeTest only.
_NONE = {"fadeStart": 0, "freezeStart": 0, "kind3Clip": 0, "laneEnd": 0, "loop2": 0}
ENGINE_SONGS = {
    "0510": {"activations": {**_NONE, "laneEnd": 3, "loop2": 5, "loopMode0": 3, "loopMode2": 5},
             "rows": {"finished": 1, "restoreAtEnd": 2, "window": 17}, "groups": 3, "timelineClips": 25, "K1": 0,
             "K2": 15071, "K3": 12551, "K4": 661476, "unrolledKeys": 152090,
             "updates": {"rest": 28794, "window": 58956, "hold": 0}},
    "0540": {"activations": {**_NONE, "laneEnd": 1, "loopMode0": 1},
             "rows": {"finished": 0, "restoreAtEnd": 0, "window": 1}, "groups": 1, "timelineClips": 3, "K1": 0,
             "K2": 7015, "K3": 3505, "K4": 147256, "unrolledKeys": 7020,
             "updates": {"rest": 23760, "window": 9455, "hold": 0}},
    "0550": {"activations": {**_NONE, "fadeStart": 1, "kind3Clip": 2, "loopMode1": 2},
             "rows": {"finished": 0, "restoreAtEnd": 0, "window": 7}, "groups": 1, "timelineClips": 8, "K1": 7,
             "K2": 34818, "K3": 8775, "K4": 707756, "unrolledKeys": 183165,
             "updates": {"rest": 105528, "window": 60696, "hold": 0}},
    # All 20 windows play motion. No rest window means no preloaded rest clip (7,232 bytes).
    "0340": {"activations": {**_NONE, "loopMode1": 4},
             "rows": {"finished": 0, "restoreAtEnd": 0, "window": 20}, "groups": 1, "timelineClips": 20, "K1": 0,
             "K2": 8256, "K3": 3620, "K4": 169544, "unrolledKeys": 130720,
             "updates": {"rest": 0, "window": 230790, "hold": 0}},
}


@unittest.skipUnless(_PACS and _LIVE_ZIP and _ST011 and _STOCK and _SKIN and _LASER and _TOOLS,
                     "Set SIFAC_TEST_STAGE_PAC_DIR, SIFAC_TEST_LIVE_ZIP (the PS4 live.zip), ELICHIKA_TEST_ST011_INPUTS "
                     "(character_params.bin), ELICHIKA_TEST_STAGE_BLEND_STOCK, ELICHIKA_TEST_STAGE_SKIN_TEMPLATE, "
                     "SIFAC_TEST_LASER_TEXTURE and SIFAC_TOOLS_DIR.")
class StoredEngineSongTest(unittest.TestCase):
    """The 4 rebuild songs: the take step of prepare_stage(engine_rules="e3"), stored against unrolled, exact at every
    60 Hz update and every row boundary, and the MVSTG06 packet through the host editor evaluator."""

    maxDiff = None

    def check(self, song):
        from test_stage_stored_takes import StoredVsUnrolledSongTest

        stage, lanes, duration, options = prepare_engine_song(song, take_storage="stored", stop_at_takes=True)
        self.assertEqual((options["engine"], options["take_storage"]), (True, "stored"))
        sources = options["sources"]
        unrolled_options = {key: value for key, value in options.items() if key != "take_storage"}
        unrolled, unrolled_receipt, pieces = unrolled_pieces(stage, lanes, duration, **unrolled_options)
        curves, receipt, document = compile_takes(stage, lanes, duration, **options)
        main, moved = split(unrolled, document)
        self.assertEqual(curves, main)
        self.assertEqual({(curve["path"], curve["property"]) for curve in moved}, emitted_axes(document))
        self.assertEqual(receipt["activations"], unrolled_receipt["activations"])
        self.assertEqual(sorted(map(repr, receipt["overrides"])), sorted(map(repr, unrolled_receipt["overrides"])))
        StoredVsUnrolledSongTest.conserves_keys(self, stage, sources, document)
        report, sets = {}, {"updates": update_times(duration),
                            "boundaries": boundary_times(document, pieces, duration)}
        for name, times in sets.items():
            report[name], mismatches = exact_check(stage, sources, pieces, document, duration, times)
            self.assertEqual(mismatches[:5], [], (song, name, len(mismatches)))
        StoredEngineTakeTest.encodes(self, duration, curves, document, np.concatenate(list(sets.values())))
        # the float32 proof of test_stage_stored_takes (U, S, E and the Timeline model within Claim 4) holds as well
        report["float32"] = compare(unrolled, document, duration)
        self.assertLessEqual(report["float32"]["cutRotation"], DELTA_REP)
        self.assertLessEqual(report["float32"]["timelineClockUlps"], 1.)
        kinds, modes = defaultdict(int), defaultdict(int)
        for group in document["groups"]:
            for segment in group["segments"]:
                kinds[segment["kind"]] += 1
                kinds["restoreAtEnd"] += segment["restoreAtEnd"]
                kinds["finished"] += segment["finished"]
        for row in receipt["activations"]:
            modes[f"loopMode{row['loopMode']}"] += 1
            for field in ("laneEnd", "loop2", "freezeStart", "kind3Clip", "fadeStart"):
                modes[field] += field in row
        budget = receipt["storedBudget"]
        pins = {"activations": dict(sorted(modes.items())), "rows": dict(sorted(kinds.items())),
                "groups": len(document["groups"]),
                "timelineClips": sum(row["timelineClips"] for row in receipt["storedGroups"]),
                "K1": budget["K1"]["mainTransformKeys"], "K2": budget["K2"]["largestChunkAxisKeys"],
                "K3": budget["K3"]["storedRecords"],
                "K4": StoredVsUnrolledSongTest.timeline_bytes(self, stage, duration, curves, document),
                "unrolledKeys": unrolled_receipt["transformKeys"],
                "updates": {key: report["updates"][key] for key in ("rest", "window", "hold")}}
        if os.environ.get("ELICHIKA_TEST_VERBOSE"):
            print(f"\n{song} {report}\nPINS {pins!r}")
        self.assertEqual(pins, ENGINE_SONGS.get(song))

    def test_0510(self):
        self.check("0510")

    def test_0540(self):
        self.check("0540")

    def test_0550(self):
        self.check("0550")

    def test_0340(self):
        self.check("0340")


@unittest.skipUnless(_PACS and _LIVE_ZIP and _ST011 and _STOCK and _SKIN and _LASER and _TOOLS,
                     "Set SIFAC_TEST_STAGE_PAC_DIR, SIFAC_TEST_LIVE_ZIP (the PS4 live.zip), ELICHIKA_TEST_ST011_INPUTS "
                     "(character_params.bin), ELICHIKA_TEST_STAGE_BLEND_STOCK, ELICHIKA_TEST_STAGE_SKIN_TEMPLATE, "
                     "SIFAC_TEST_LASER_TEXTURE and SIFAC_TOOLS_DIR.")
class StoredEnginePrepareTest(unittest.TestCase):
    """prepare_stage(engine_rules="e3", take_storage="stored") under the unchanged MAX_KEYS / MAX_BYTES: 0510, 0540
    and 0550 build (the unrolled take step refuses 0510 and 0550 at MAX_KEYS); 0340 passes the take step and stops at
    the material key timing refusal of ModTools (st019 019_move_lamppost_001, which the 0340 program plays 4 times:
    its lamppost_light1 _EmissiveColor channel interpolates its two keys, 0.65 and 0.651, with key mode 1, whose ANMT
    sampling is not traced; the skeletal rotation rule mode 1 = mode 0 of research r21 A12 does not cover it)."""

    def build(self, song, groups, records, appeal_switch):
        import stage_scene_motion
        from stage_scene_motion import encode_motion

        self.assertEqual((stage_scene_motion.MAX_KEYS, stage_scene_motion.MAX_BYTES), (100_000, 5 << 20))
        compiled, result = prepare_engine_song(song, take_storage="stored", stop_at_takes=False)
        self.assertNotIsInstance(result, Exception, song)
        _, motion, receipt = result
        (curves, takes, document), = compiled
        self.assertIs(motion["storedTakes"], document)
        self.assertEqual((len(document["groups"]), takes["storedBudget"]["K3"]["storedRecords"]), (groups, records))
        budget = receipt["timeVaryingTakes"]["storedBudget"]["K3"]
        self.assertTrue(budget["fits"])
        rules = receipt["engineRules"]
        # rule-based, no song table (2026-12-12): the hold is on for every song (no fallback here) and the ending
        # comes from the song's own score (F69 of chart 00, the switch frame of its scene BTL)
        self.assertEqual((rules["ruleSet"], rules["removalHold"], rules["materialOptions"]["removal_hold"],
                          "removalHoldFallback" in rules, rules["ending"],
                          (rules["appealFrame"], rules["switchFrame"])),
                         ("e3", True, True, False, "success", appeal_switch))
        packet = encode_motion(motion, 101, "Stage", "Rig")
        self.assertEqual(packet[:8], stage_scene_motion.STORED_TAKES_MAGIC)
        self.assertLessEqual(len(packet), stage_scene_motion.MAX_BYTES)

    def test_0510(self):
        self.build("0510", 3, 12_551, (4218, 4218))

    def test_0540(self):
        self.build("0540", 1, 3_505, (4608, 4608))

    def test_0550(self):
        self.build("0550", 1, 8_775, (5056, 5056))

    def test_0340_passes_the_take_step_and_stops_at_the_material_key_timing_refusal(self):
        compiled, error = prepare_engine_song("0340", take_storage="stored", stop_at_takes=False)
        self.assertIsInstance(error, ValueError)
        self.assertEqual(str(error), "SIFAC stage uses unsupported material key timing or interpolation.")
        (curves, takes, document), = compiled
        self.assertEqual((curves, len(document["groups"]), takes["storedBudget"]["K3"]["storedRecords"]),
                         ([], 1, 3_620))


if __name__ == "__main__":
    unittest.main()
