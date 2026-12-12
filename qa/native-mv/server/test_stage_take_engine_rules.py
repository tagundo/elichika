"""Engine rules of the SIFAC stage takes (PS4 eboot): the skeletal key limit is per channel (the key locator's 16-bit
cursor), and a loop-mode 1/2 cue never restores the rest pose when it is removed. With the SIFAC stage data: st003
reads every source key, st101's doubly bound joint (identical keys) is read once (DUPLICATE_BINDING_RULE), and st014
passes the full song-level path on 0510 and 0540."""

import os
from pathlib import Path
from struct import pack, pack_into
from tempfile import TemporaryDirectory
import unittest

import sifac_0540_stage
import stage_scene_takes
from stage_scene_takes import (HOLD_RULE, MAX_CHANNEL_KEYS, compile_takes, held_constant_takes, read_take_channels,
                               read_take_sources)
from test_stage_scene_takes import NODES, RAY, event, f32, finish_cycle, node, stage_of, take, unity_clip, unity_pose
from webtools.core import sifac_native_stage


def _chunk(data, tag, payload):
    start = len(data) + 12
    data.extend(pack("<4sII", tag, len(payload), 0x40000))
    data.extend(payload)
    data.extend(bytes(-len(data) % 4))
    return start


def ansk(tracks, *, fps=60., end=120.):
    """A BMA member with one ANSK block: ``tracks`` = [(joint, [(code, [(frame, value), ...]), ...]), ...]."""
    data = bytearray()
    _chunk(data, b"ANHD", pack("<4sff", b"019\0", fps, end))
    header = _chunk(data, b"ANSK", bytes(16))
    rows, total = [], 0
    for joint, channels in tracks:
        name = _chunk(data, b"DATA", joint.encode() + b"\0")
        table = b""
        for code, keys in channels:
            size = 16 if code == 3 else 12
            values = _chunk(data, b"DATA", b"".join(pack(f"<{size // 4}f", *value) for _, value in keys))
            frames = _chunk(data, b"DATA", b"".join(pack("<fII", frame, index * size, 0)
                                                     for index, (frame, _) in enumerate(keys)))
            table += pack("<QQII", frames, values, len(keys), code)
        rows.append(pack("<QQIHH", name, _chunk(data, b"DATA", table), 0, len(channels), 0))
        total += len(channels)
    pack_into("<QHH", data, header, _chunk(data, b"DATA", b"".join(rows)), len(tracks), total)
    _chunk(data, b"\0" * 4, b"")
    return bytes(data)


def steps(count, value=(0., 1., 0.)):
    return [(float(frame), (value[0], value[1] + frame, value[2])) for frame in range(count)]


class SkeletalKeyLimitTest(unittest.TestCase):
    def test_the_limit_is_the_16_bit_key_cursor_of_one_channel(self):
        self.assertEqual(MAX_CHANNEL_KEYS, 65536)
        self.assertIn("0x4f0136 movzx esi, cx", stage_scene_takes.MAX_CHANNEL_KEYS_RULE)

    def test_a_take_over_the_old_64000_key_budget_is_read_in_full(self):
        """st003's seagull take has 73103 keys in 276 channels (at most 601 per channel); nothing is dropped."""
        member = ansk([("a", [(0, steps(40_000))]), ("b", [(0, steps(30_000)), (2, steps(4_000, (1., 1., 1.)))])],
                      end=40_000.)
        result = read_take_channels(member)
        self.assertEqual({channel: len(keys) for channel, keys in result["channels"].items()},
                         {("a", "translation"): 40_000, ("b", "translation"): 30_000, ("b", "scale"): 4_000})
        self.assertEqual(result["channels"]["a", "translation"][-1], (39_999., (0., 40_000., 0.), 0))
        self.assertEqual(result["channels"]["b", "scale"][3], (3., (1., 4., 1.), 0))

    def test_65536_keys_in_one_channel_are_read_and_65537_are_refused(self):
        member = ansk([("a", [(0, steps(MAX_CHANNEL_KEYS))])], end=70_000.)
        self.assertEqual(len(read_take_channels(member)["channels"]["a", "translation"]), MAX_CHANNEL_KEYS)
        with self.assertRaisesRegex(ValueError, "65537 keys, more than the 65536 .* 16-bit key cursor"):
            read_take_channels(ansk([("a", [(0, steps(MAX_CHANNEL_KEYS + 1))])], end=70_000.))

    def test_a_joint_property_bound_twice_is_read_once_only_with_identical_keys(self):
        """DUPLICATE_BINDING_RULE, st101 101_kaidan_01: LiveStage_root in tracks 0 and 2 with identical keys reads once;
        two bindings with different keys stay refused (the engine rule for them is not settled)."""
        root = [(0, [(0., (0., 4.5, 0.))]), (3, [(0., (0., 0., 0., 1.))]), (2, [(0., (1., 1., 1.))])]
        once = read_take_channels(ansk([("LiveStage_root", root)]))
        for tracks in ([("LiveStage_root", root), ("x", root), ("LiveStage_root", root)],
                       [("LiveStage_root", [*root, root[0]])]):
            channels = read_take_channels(ansk(tracks))["channels"]
            self.assertEqual({key: value for key, value in channels.items() if key[0] == "LiveStage_root"},
                             once["channels"])
        moved = [(0, [(0., (0., 4.5, 1.))])]
        for tracks in ([("LiveStage_root", root), ("LiveStage_root", moved)],
                       [("LiveStage_root", [*root, (0, [(0., (0., 4.5, 0.)), (1., (0., 4.5, 0.))])])]):
            with self.assertRaisesRegex(ValueError, "binds the translation of joint 'LiveStage_root' twice with "
                                                    "different keys"):
                read_take_channels(ansk(tracks))
        self.assertEqual(len(once["channels"]), 3)

    def test_identical_later_tracks_of_a_joint_are_collapsed_for_the_decoder_takes(self):
        """collapse_identical_bindings: build_motion_curves (ModTools) refuses any joint property bound twice, so
        prepare_stage drops a later track of a joint whose bound keys repeat an earlier track's (receipt
        duplicateBindings)."""
        from types import SimpleNamespace
        from stage_scene_takes import collapse_identical_bindings

        def track(joint, **props):
            return SimpleNamespace(bone_name=joint, translation=props.get("translation", []),
                                   rotation=props.get("rotation", []), scale=props.get("scale", []))

        pose = {"translation": [(0, (0., 4.5, 0.))], "rotation": [(0, (0., 0., 0., 1.))], "scale": [(0, (1., 1., 1.))]}
        kaidan = SimpleNamespace(name="kaidan", tracks=[track("root", **pose), track("step", **pose),
                                                        track("root", translation=[(0, [0., 4.5, 0.])]),
                                                        track("root", **pose)])
        other = SimpleNamespace(name="other", tracks=[track("root", **pose),
                                                      track("root", translation=[(0, (0., 4.5, 1.))])])
        takes, collapsed = collapse_identical_bindings([kaidan, other])
        self.assertEqual(collapsed, {"kaidan": ["root", "root"]})
        self.assertIs(takes[1], other)
        self.assertEqual([row.bone_name for row in takes[0].tracks], ["root", "step"])
        self.assertEqual(len(kaidan.tracks), 4)  # the decoder's take is not changed

    def test_equal_or_decreasing_key_times_stay_refused(self):
        with self.assertRaisesRegex(ValueError, "Invalid SIFAC skeletal key reference"):
            read_take_channels(ansk([("a", [(0, [(1., (0., 0., 0.)), (1., (0., 1., 0.))])])]))


class UnreadMotionTest(unittest.TestCase):
    """UNREAD_MOTION_RULE: a motion the decoder reads no take from is listed, not refused, only when no cue clip of
    the stage can name it (st001 04kaidan_01 / _05: ANHD end frame 0)."""

    def read(self, members, **options):
        from contextlib import ExitStack
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch
        from webtools.core import sifac_stage_source

        with ExitStack() as stack:
            for name, value in (("_read_pac", (b"", None)), ("decoder_modules", [None, None]), ("_arc", {}),
                                ("_motion_files", members), ("_parse_bmarc", SimpleNamespace(animations=[]))):
                stack.enter_context(patch.object(sifac_stage_source, name, MagicMock(return_value=value)))
            stack.enter_context(patch.object(sifac_stage_source, "_bmarc_member",
                                             MagicMock(side_effect=lambda data, native, tag: data)))
            return read_take_sources(Path("st.pac"), **options)

    def test_an_unnameable_motion_is_listed_and_a_nameable_one_still_refuses_the_stage(self):
        pose = ansk([("a", [(0, [(0., (0., 1., 0.))])])], end=0.)
        members = {"001_x_04kaidan_01.bmarc": pose}
        with self.assertRaisesRegex(ValueError, "Invalid SIFAC BMA skeletal animation timing"):
            self.read(members)
        unread = {}
        self.assertEqual(self.read(members, cue_clips=["001_x_04kaidan_02", None, ""], unread=unread), {})
        self.assertEqual(unread, {"001_x_04kaidan_01.bmarc": "Invalid SIFAC BMA skeletal animation timing."})
        for clip in ("001_x_04kaidan_01", "04kaidan_0", "kaidan"):  # the engine lookup is a substring match
            with self.assertRaisesRegex(ValueError, "Invalid SIFAC BMA skeletal animation timing"):
                self.read(members, cue_clips=[clip], unread={})
        channels = {"001_x_04kaidan_05.bmarc": ansk([("a", [(0, [(0., (0., 1., 0.))])])])}
        unread = {}
        self.assertEqual(self.read(channels, cue_clips=["denkyu"], unread=unread), {})
        self.assertEqual(unread, {"001_x_04kaidan_05.bmarc": "A SIFAC motion has unread skeletal channels."})
        with self.assertRaisesRegex(ValueError, "unread skeletal channels"):
            self.read(channels, cue_clips=["04kaidan_05"], unread={})
        unread = {}
        self.assertEqual(self.read({"001_x_empty.bmarc": ansk([])}, cue_clips=["denkyu"], unread=unread), {})
        self.assertEqual(unread, {})  # nothing to read: skipped as before
        for options in ({"cue_clips": ["denkyu"]}, {"unread": {}}):
            with self.assertRaisesRegex(ValueError, "Unread motions need"):
                self.read(members, **options)


GLOW_NODES = [*NODES, node("glow", 0, translation=(0., 11.32592, 0.)),
              node("lamp", 0, translation=(0.00129, 30.47324, -2.375099))]
GLOW = take("glow", {("glow", "translation"): [(0, (0., 11.326, 0.))]})
LAMP = take("lamp", {("lamp", "translation"): [(0, (0.00129, 30.47324, -2.375))]}, end=180.)
REST_GLOW = take("rest_glow", {("glow", "translation"): [(0, (0., 11.32592, 0.))]})
REST_LAMP = take("rest_lamp", {("lamp", "translation"): [(0, (0.00129, 30.47324, -2.375099))]})


def glow_stage(takes, material_takes=()):
    return {**stage_of(GLOW_NODES, takes, material_takes), "sourceSpotlightRotations": {}}


class HeldConstantTakeTest(unittest.TestCase):
    """st014 stair_glow_001 / lumpglow: one-key non-rest takes on loop-mode 1 cues with an ANMT block."""

    def compile(self, takes, lanes, duration=8., material_takes=(), **options):
        stage = glow_stage(takes, material_takes)
        return compile_takes(stage, lanes, duration, sources={row[0].name: row[1] for row in takes}, **options)

    def lanes(self, mode=1):
        return [{"id": "glow", "events": [event("glow", 2., 1., order=1, mode=mode),
                                          event("glow", 5., 1., order=2, mode=mode, clip_in=1.)]},
                {"id": "lamp", "events": [event("lamp", 1.5, 2., order=3, mode=mode)]}]

    def test_build_motion_curves_holds_them_and_refuses_only_an_unknown_removal(self):
        """ModTools now holds a constant loop-mode 1/2 take itself (its HOLD_RULE; SAME_JOINT_RULE by default), with
        the keys of this compiler's HOLD_RULE. The refusal that remains is the previous binding rule's: a loop-mode
        0/3 take without an ANMT block, whose removal it does not know."""
        held, _ = self.compile([GLOW], self.lanes()[:1])
        for mode in (1, 2):
            for bindings in ({}, {"bindings": "previous"}):
                self.assertEqual(sifac_native_stage.build_motion_curves(glow_stage([GLOW]), self.lanes(mode)[:1], 8.,
                                                                        **bindings), held, (mode, bindings))
        for mode in (0, 3):
            with self.assertRaisesRegex(ValueError, "needs the source clip's removal behavior"):
                sifac_native_stage.build_motion_curves(glow_stage([GLOW]), self.lanes(mode)[:1], 8.,
                                                       bindings="previous")

    def test_the_hold_rule_and_its_take_selection_are_the_modtools_ones(self):
        """ModTools owns HOLD_RULE and held_constant_takes; this compiler only drops the takes it has no keys for
        (build_motion_curves then holds them, with the same keys) and the time-varying ones."""
        self.assertIs(HOLD_RULE, sifac_native_stage.HOLD_RULE)
        self.assertNotIn("refuses", HOLD_RULE)
        stage, lanes = glow_stage([GLOW, LAMP]), self.lanes()
        sources = {"glow": GLOW[1], "lamp": LAMP[1]}
        self.assertEqual(held_constant_takes(stage, lanes, 8., varying=set(), sources=sources),
                         sifac_native_stage.held_constant_takes(stage, lanes, 8.))
        self.assertEqual(held_constant_takes(stage, lanes, 8., varying=set(), sources=sources), {"glow", "lamp"})
        self.assertEqual(held_constant_takes(stage, lanes, 8., varying=set(), sources={"glow": GLOW[1]}), {"glow"})
        self.assertEqual(held_constant_takes(stage, lanes, 8., varying={"lamp"}, sources=sources), {"glow"})
        both, _ = compile_takes(stage, lanes, 8., sources=sources)
        one, receipt = compile_takes(stage, lanes, 8., sources={"glow": GLOW[1]})
        self.assertEqual((receipt["heldConstantTakes"], receipt["ordinaryTakes"], receipt["holdRule"]),
                         (["glow"], ["lamp"], sifac_native_stage.HOLD_RULE))
        key = lambda curve: (curve["path"], curve["property"])
        self.assertEqual(sorted(one, key=key), sorted(both, key=key))

    def test_a_loop_mode_1_take_holds_its_value_from_its_first_activation_and_never_restores(self):
        for material_takes in ((), ("glow", "lamp")):  # the ANMT block does not matter for loop mode 1
            curves, receipt = self.compile([GLOW, LAMP], self.lanes(), material_takes=material_takes)
            self.assertEqual(sorted((curve["path"], curve["property"], [key[:2] for key in curve["keys"]])
                                    for curve in curves),
                             [("root/glow", "localPosition.y", [[0., 11.32592], [2., 11.326]]),
                              ("root/lamp", "localPosition.z", [[0., -2.375099], [1.5, -2.375]])])
            self.assertTrue(all(key[4] for curve in curves for key in curve["keys"]))
            self.assertEqual((receipt["heldConstantTakes"], receipt["holdRule"], receipt["ordinaryTakes"]),
                             (["glow", "lamp"], HOLD_RULE, []))
            self.assertEqual(receipt["takes"], ["glow", "lamp"])
            self.assertFalse(any(row.get("restoresRest") for row in receipt["activations"]))
            columns, _ = unity_clip(curves, GLOW_NODES, 8.)
            for stamp, y in ((1.9, 11.32592), (2., 11.326), (3.5, 11.326), (5.5, 11.326), (8., 11.326)):
                self.assertEqual(unity_pose(columns, GLOW_NODES, "root/glow", "translation", f32(stamp))[1], f32(y))
            for stamp, z in ((1.4, -2.375099), (1.5, -2.375), (4., -2.375), (8., -2.375)):
                self.assertEqual(unity_pose(columns, GLOW_NODES, "root/lamp", "translation", f32(stamp))[2], f32(z))

    def test_restore_rest_on_removal_does_not_restore_loop_mode_1(self):
        held, _ = self.compile([GLOW, LAMP], self.lanes(), material_takes=("glow", "lamp"))
        restored, _ = self.compile([GLOW, LAMP], self.lanes(), material_takes=("glow", "lamp"),
                                   restore_rest_on_removal=True)
        self.assertEqual(restored, held)

    def test_a_loop_mode_2_finish_cycle_take_holds_too(self):
        lanes = [{"id": "glow", "events": [finish_cycle(event("glow", 2., 2., order=1, mode=2), 2.5, 4.)]}]
        curves, receipt = self.compile([GLOW], lanes)
        self.assertEqual([(curve["property"], [key[:2] for key in curve["keys"]]) for curve in curves],
                         [("localPosition.y", [[0., 11.32592], [2., 11.326]])])
        self.assertEqual(receipt["heldConstantTakes"], ["glow"])

    def test_every_other_constant_take_stays_with_build_motion_curves(self):
        seen = []

        def base(stage, tracks, duration):
            seen.append(sorted(row.name for row in stage["motionTakes"]))
            return []

        def ordinary(takes, lanes, material_takes=(), sources=None):
            seen.clear()
            stage = glow_stage(takes, material_takes)
            sources = {row[0].name: row[1] for row in takes} if sources is None else sources
            _, receipt = compile_takes(stage, lanes, 8., sources=sources, base=base)
            self.assertNotIn("heldConstantTakes", receipt)
            self.assertNotIn("holdRule", receipt)
            self.assertEqual(held_constant_takes(stage, lanes, 8., varying=set(), sources=sources), set())
            return seen[0]

        glow = self.lanes()[:1]
        for mode, material_takes in ((0, ()), (0, ("glow",)), (3, ()), (3, ("glow",))):
            self.assertEqual(ordinary([GLOW], self.lanes(mode)[:1], material_takes), ["glow"], (mode, material_takes))
        mixed = [{"id": "glow", "events": [event("glow", 2., 1., order=1, mode=1), event("glow", 5., 1., order=2)]}]
        self.assertEqual(ordinary([GLOW], mixed), ["glow"])
        rest = [{"id": "rest", "events": [event("rest_glow", 2., 1., order=1, mode=1)]}]
        self.assertEqual(ordinary([REST_GLOW], rest), ["rest_glow"])
        shared = glow + [{"id": "rest", "events": [event("rest_glow", 4., 1., order=2, mode=3)]}]
        self.assertEqual(ordinary([GLOW, REST_GLOW], shared, ("rest_glow",)), ["glow", "rest_glow"])
        self.assertEqual(ordinary([GLOW], glow, sources={}), ["glow"])
        self.assertEqual(ordinary([GLOW], [{"id": "glow", "events": [event("glow", 9., 1., order=1, mode=1)]}]),
                         ["glow"])  # not activated within the duration

    def test_stages_that_build_motion_curves_accepts_compile_as_before(self):
        """No held take: the base curves and the receipt keys are those of the previous compiler."""
        lanes = [{"id": "rest", "events": [event("rest_lamp", 1., 1., order=1, mode=1)]},
                 {"id": "glow", "events": [event("glow", 2., 1., order=2, mode=3)]},
                 {"id": "ray", "events": [event("ray", 3., 1., order=3)]}]
        stage = glow_stage([REST_LAMP, GLOW, RAY], ("glow",))
        sources = {"rest_lamp": REST_LAMP[1], "glow": GLOW[1], "ray": RAY[1]}
        curves, receipt = compile_takes(stage, lanes, 8., sources=sources)
        base = sifac_native_stage.build_motion_curves({**stage, "motionTakes": [REST_LAMP[0], GLOW[0]]}, lanes, 8.)
        self.assertEqual([(curve["path"], [key[:2] for key in curve["keys"]]) for curve in base],
                         [("root/glow", [[0., 11.32592], [2., 11.326], [3., 11.32592]])])
        self.assertEqual(curves[:len(base)], base)
        self.assertEqual([curve["path"] for curve in curves[len(base):]], ["root/ray"])
        self.assertEqual(set(receipt), {"rule", "takes", "ordinaryTakes", "activations", "overrides", "channels",
                                        "authoredCurves", "authoredKeys", "transformKeys", "clockGate"})


_PACS = os.environ.get("SIFAC_TEST_STAGE_PAC_DIR")
_ST011 = os.environ.get("ELICHIKA_TEST_ST011_INPUTS")
_SONG = os.environ.get("SIFAC_TEST_0540_SONG_DIR")
_STOCK = os.environ.get("ELICHIKA_TEST_STAGE_BLEND_STOCK")
_SKIN = os.environ.get("ELICHIKA_TEST_STAGE_SKIN_TEMPLATE")
_LASER = os.environ.get("SIFAC_TEST_LASER_TEXTURE")
_TOOLS = os.environ.get("SIFAC_TOOLS_DIR")


def _songs():
    inputs, song = Path(_ST011), Path(_SONG)
    return {"0510": dict(stage_timeline_path=inputs / "scene_stage_0510_00.btlb",
                         score_path=inputs / "score_0510_00_daring_ch1.scd", duration=97.5),
            "0540": dict(stage_timeline_path=song / "timeline/scene_stage_0540_00.btlb",
                         score_path=song / "score/score_0540_00_mahoutukaihazime_ch1.scd", duration=5_313_601 / 48_000)}


def _take_lanes(stage, song, pac):
    from webtools.core import sifac_stage_program, sifac_stage_source

    lead, tempos = sifac_stage_program.score_clock(song["score_path"])
    return sifac_stage_program.compile_cues(
        song["stage_timeline_path"].read_bytes(), stage["sourceCues"], audio_lead=lead, tempos=tempos,
        source_id="sifac-stage", duration=song["duration"], take_names={take.name for take in stage["motionTakes"]}
        | {take["name"] for take in stage["materialTakes"]}, take_lengths=sifac_0540_stage._take_lengths(stage),
        loop0="clip_end", loop2="finish_cycle_hold",
        motion_entries=sifac_stage_source.read_motion_entries(pac, expected_sha256=stage["sha256"]))


@unittest.skipUnless(_PACS and _ST011 and _SONG and _TOOLS,
                     "Set SIFAC_TEST_STAGE_PAC_DIR (the SIFAC stage PACs), ELICHIKA_TEST_ST011_INPUTS (the 0510 "
                     "btlb/scd), SIFAC_TEST_0540_SONG_DIR (SIFAC live/0540) and SIFAC_TOOLS_DIR.")
class SourceSkeletalKeysTest(unittest.TestCase):
    def test_st003_reads_every_source_key_and_stops_at_the_motion_payload_budget(self):
        from webtools.core import sifac_stage_source

        pac = Path(_PACS) / "st003.pac"
        stage = sifac_stage_source.load_native(pac, skinned_draws=True)
        sources = read_take_sources(pac, expected_sha256=stage["sha256"])
        self.assertEqual({name: sum(map(len, source["channels"].values())) for name, source in sources.items()},
                         {"003_beachday_airplane": 842, "003_beachday_delfin_01": 92, "003_beachday_fixlight_A": 12,
                          "003_beachday_fixlight_B": 12, "003_beachday_fixlight_C": 12,
                          "003_beachday_seaguil_01": 73_103, "003_beachday_spot_01": 2_977,
                          "003_beachday_spot_02": 2_977})
        seagull = sources["003_beachday_seaguil_01"]["channels"]
        self.assertEqual((len(seagull), max(map(len, seagull.values()))), (276, 601))
        # The next gate is the port's motion payload budget (stage_scene_motion.MAX_KEYS), not a source rule.
        song = _songs()["0510"]
        with self.assertRaisesRegex(ValueError, "need 703663 keys, over MAX_KEYS 100000"):
            compile_takes({**stage, "sourceSpotlightRotations": {}}, _take_lanes(stage, song, pac), song["duration"],
                          sources=sources, l0_lane_ends=True)

    def test_st001_lists_its_two_end_frame_0_motions_that_no_cue_names(self):
        """st001 001_stageoflive_04kaidan_01 / _05 (ANHD end frame 0, no decoded take, no cue clip names them) used
        to refuse the whole stage, and so every song on it (0550)."""
        from webtools.core import sifac_stage_source

        pac = Path(_PACS) / "st001.pac"
        with self.assertRaisesRegex(ValueError, "Invalid SIFAC BMA skeletal animation timing"):
            read_take_sources(pac)
        stage = sifac_stage_source.load_native(pac)
        unread = {}
        sources = read_take_sources(pac, expected_sha256=stage["sha256"],
                                    cue_clips=[cue.get("clip") for cue in stage["sourceCues"]], unread=unread)
        self.assertEqual(unread, {f"001_stageoflive_04kaidan_0{index}.bmarc":
                                  "Invalid SIFAC BMA skeletal animation timing." for index in (1, 5)})
        self.assertEqual(set(sources), {take.name for take in stage["motionTakes"]})

    def test_st101_reads_its_doubly_bound_root_once(self):
        """DUPLICATE_BINDING_RULE: 101_kaidan_01 binds LiveStage_root in two tracks with identical constant keys."""
        from stage_scene_takes import collapse_identical_bindings
        from webtools.core import sifac_stage_source

        pac = Path(_PACS) / "st101.pac"
        sources = read_take_sources(pac)
        self.assertEqual({key: value for key, value in sources["101_kaidan_01"]["channels"].items()
                          if key[0] == "LiveStage_root"},
                         {("LiveStage_root", "translation"): [(0., (0., 4.5, 0.), 0)],
                          ("LiveStage_root", "rotation"): [(0., (0., 0., 0., 1.), 0)],
                          ("LiveStage_root", "scale"): [(0., (1., 1., 1.), 0)]})
        takes, collapsed = collapse_identical_bindings(sifac_stage_source.load_native(pac)["motionTakes"])
        self.assertEqual(collapsed, {"101_kaidan_01": ["LiveStage_root"]})


# song: (transform keys, {path tail: (property, [[time, value], ...])})
ST014 = {"0510": (71_638, {"stair_glow_01": ("localPosition.y", [[0., 11.32592], [7.5, 11.326]]),
                           "stair_glow_02": ("localPosition.y", [[0., 11.32592], [7.5, 11.326]]),
                           "lump_glow": ("localPosition.z", [[0., -2.375099], [24.36667, -2.375]])}),
         "0540": (80_134, {"stair_glow_01": ("localPosition.y", [[0., 11.32592], [48., 11.326]]),
                           "stair_glow_02": ("localPosition.y", [[0., 11.32592], [48., 11.326]]),
                           "lump_glow": ("localPosition.z", [[0., -2.375099], [2.43333, -2.375]])})}


@unittest.skipUnless(_PACS and _ST011 and _SONG and _STOCK and _SKIN and _LASER and _TOOLS,
                     "Set SIFAC_TEST_STAGE_PAC_DIR, ELICHIKA_TEST_ST011_INPUTS (the 0510 btlb/scd and "
                     "character_params.bin), SIFAC_TEST_0540_SONG_DIR, SIFAC_TEST_LASER_TEXTURE, "
                     "ELICHIKA_TEST_STAGE_BLEND_STOCK, ELICHIKA_TEST_STAGE_SKIN_TEMPLATE and SIFAC_TOOLS_DIR.")
class St014SongLevelTest(unittest.TestCase):
    """st014 through the full prepare_stage path (time-varying takes, the source lane rules and skinned draws) on
    both songs: its two loop-mode 1 constant takes hold their values instead of being refused."""

    @classmethod
    def setUpClass(cls):
        inputs, stock = Path(_ST011), Path(_STOCK)
        cls.built = {}
        for name, song in _songs().items():
            with TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "common").mkdir()
                (root / "common/character_params.bin").write_bytes((inputs / "character_params.bin").read_bytes())
                (root / "common/laserbeam1.btx").write_bytes(Path(_LASER).read_bytes())
                _, motion, receipt = sifac_0540_stage.prepare_stage(
                    root, stock / "stage.unity3d", stock / "stage-shader.unity3d", stock / "stage-cube.unity3d",
                    stock / "laser-shader.unity3d", standalone_output=root / "standalone",
                    stage_pac=Path(_PACS) / "st014.pac", **song, controller_palette=(6, 6), skip_empty_laser_rig=True,
                    source_render_states=True, source_draw_order=True, byte_quantized_ramps=True,
                    time_varying_takes=True, l0_lane_ends=True, loop2="finish_cycle_hold", material_lane_ends=True,
                    skinned_draws=True, skin_template=Path(_SKIN))
                cls.built[name] = motion, receipt, (root / "standalone/stage.unity3d").stat().st_size

    def test_the_held_takes_and_their_curves(self):
        for song, (keys, expected) in ST014.items():
            motion, receipt, standalone = self.built[song]
            takes = receipt["timeVaryingTakes"]
            self.assertEqual((takes["heldConstantTakes"], takes["transformKeys"]),
                             (["lumpglow", "stair_glow_001"], keys))
            self.assertGreater(standalone, 0)
            found = {}
            for curve in motion["curves"]:
                tail = curve["path"].rsplit("/", 1)[-1]
                if tail in expected:
                    found.setdefault(tail, []).append(curve)
            for tail, (prop, points) in expected.items():
                curve, = found[tail]
                self.assertEqual(curve["property"], prop, (song, tail))
                self.assertEqual(len(curve["keys"]), len(points), (song, tail))
                for key, (time, value) in zip(curve["keys"], points):
                    self.assertAlmostEqual(key[0], time, 5, (song, tail))
                    self.assertEqual(f32(key[1]), f32(value), (song, tail))
                    self.assertTrue(key[4], (song, tail))
            self.assertFalse(any(row.get("restoresRest") for row in takes["activations"]
                                 if row["take"] in takes["heldConstantTakes"]), song)


if __name__ == "__main__":
    unittest.main()
