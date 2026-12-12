"""Tests of sifac_port_expression: op 10 eye expressions -> SIFAS Eye carriers, the trim rule and the committed map."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import sifac_port_expression as ex  # noqa: E402

LEAD = 1000  # ms


def motion(frames, weights, fps=60):
    return {"fps": fps, "endFrame": frames[-1],
            "tracks": [{"curves": [[{"frame": f, "weight": w} for f, w in zip(frames, weights)]]}]}


RAMP = motion([0, 6], [0., 1.])
PULSE = motion([0, 2, 4, 6], [0., 1., .5, 0.])
LAYERS = {1100: {"type": 1, "suppressMask": 0, "flags": 2}, 1101: {"type": 3, "suppressMask": 2, "flags": 2},
          1110: {"type": 3, "suppressMask": 2, "flags": 2}, 1115: {"type": 3, "suppressMask": 2, "flags": 2},
          1050: {"type": 3, "suppressMask": 2, "flags": 12}, 1304: {"type": 1, "suppressMask": 0, "flags": 2},
          1211: {"type": 3, "suppressMask": 0, "flags": 2}}
PRESETS = {1: [{"facialId": 115, "weight": 1.}], 2: [{"facialId": 110, "weight": .5}, {"facialId": 211, "weight": 1.}],
           3: [{"facialId": 101, "weight": 1.}], 4: [{"facialId": 100, "weight": 1.}], 5: [{"facialId": 50, "weight": 1.}],
           6: [{"facialId": 304, "weight": 1.}], 7: [{"facialId": 211, "weight": 1.}]}
CARRIERS = {115: {"index": 1, "weight": 1., "standIn": False}, 110: {"index": 1, "weight": .1, "standIn": False},
            50: {"index": 101, "weight": 1., "standIn": False}, 304: {"index": 12, "weight": 1., "standIn": True}}
ANIMATIONS = {115: RAMP, 110: RAMP, 50: RAMP, 304: PULSE}


def row(index, frame, span, preset, *, t_in=0, t_out=7, control=100, rate=1.):
    return {"opcode": 10, "index": index, "sourceFrame": frame, "sourceDuration": span,
            "values": {"presetId": preset, "controlId": control, "transitionIn": t_in, "transitionOut": t_out,
                       "reserved": 0, "playbackRate": rate}}


def at(frame):
    return LEAD / 1000 + frame / 60


class Curve(unittest.TestCase):
    def test_ramp_hold_attack_and_release(self):
        curve, pulse_end = ex._curve(RAMP, 1., 0., 40., 7., 47.)
        self.assertIsNone(pulse_end)
        values = dict(curve)
        self.assertEqual(curve[0], (0., 0.))
        self.assertAlmostEqual(values[6 / 47], 1.)
        self.assertAlmostEqual(values[40 / 47], 1.)
        self.assertAlmostEqual(curve[-1][1], 0.)
        self.assertAlmostEqual(values[43 / 47], (1 - 3 / 7) ** 2)  # (1 - t)^2 release
        self.assertEqual([t for t, _ in curve], sorted(t for t, _ in curve))

    def test_attack_ease_out_and_rate(self):
        curve, _ = ex._curve(RAMP, 2., 10., 40., 0., 40.)  # rate 2: the ramp is 3 frames; fade-in over 10 frames
        values = dict(curve)
        self.assertAlmostEqual(values[3 / 40], 1. - (1. - .3) ** 2)
        self.assertAlmostEqual(values[10 / 40], 1.)


class Cues(unittest.TestCase):
    def cues(self, events, duration=60.):
        return ex.expression_cues({"events": events}, PRESETS, LAYERS, ANIMATIONS, CARRIERS, audio_lead=LEAD,
                                  duration=duration)

    def test_control_variants_and_release_only(self):
        events = [row(0, 0, 45, 1, control=101), row(1, 60, 55, 2, control=99),
                  row(2, 160, 0, 1), row(3, 200, 0, 1, t_out=0), row(4, 300, 20, 1, control=98)]
        cues, coverage = ex.expression_cues({"events": events}, PRESETS, LAYERS, ANIMATIONS, CARRIERS,
                                             audio_lead=LEAD, duration=60., allow_variants=True)
        self.assertEqual([c["sourceEvent"] for c in cues], [0, 1, 2])
        self.assertEqual(coverage["unmapped"], {"values": 1, "controlId": 1})
        self.assertEqual(coverage["releaseOnly"], 1)
        self.assertAlmostEqual(cues[-1]["stop"] - cues[-1]["start"], 7 / 60)
        self.assertGreater(max(w for _, w in cues[-1]["curve"]), 0)

    def test_timing_weight_and_index(self):
        cues, coverage = self.cues([row(0, 60, 100, 1), row(1, 300, 60, 2, t_out=14)])
        first, second = cues
        self.assertEqual((first["sourceFacialId"], first["index"], first["weight"]), (1115, 1, 1.))
        self.assertAlmostEqual(first["start"], at(60))
        self.assertAlmostEqual(first["stop"], at(60 + 100 - 10.8 + 7))  # 180 ms early end, then the fade-out
        self.assertAlmostEqual(second["weight"], .05)  # component .5 x carrier .1
        self.assertAlmostEqual(second["stop"], at(300 + 60 - 10.8 + 14))
        self.assertEqual(coverage["boundIds"], {"1110->1": 1, "1115->1": 1})
        self.assertEqual(coverage["expressionRows"], 2)

    def test_unmapped_reasons_and_blink_rows(self):
        cues, coverage = self.cues([row(0, 0, 30, 3), row(1, 50, 30, 1, control=99), row(2, 100, 30, 4),
                                    row(3, 150, 30, 7), row(4, 200, 30, 1, rate=0.)])
        self.assertEqual(cues, [])
        self.assertEqual(coverage["unmapped"], {"noCarrier": 1, "controlId": 1, "values": 1})
        self.assertEqual(coverage["unmappedIds"], {"1101": 1, "1115": 2})
        self.assertEqual((coverage["ordinaryBlinkRows"], coverage["eyeRows"]), (1, 4))  # the brow row is no eye row

    def test_no_fade_flag_same_id_cut_and_soundtrack_end(self):
        cues, coverage = self.cues([row(0, 0, 60, 5), row(1, 100, 200, 1), row(2, 150, 60, 1), row(3, 3000, 600, 1)],
                                   duration=at(3100))
        rin, cut, later, end = cues
        self.assertAlmostEqual(rin["stop"], at(60 - 10.8))  # flags 0x4: no fade-out
        self.assertAlmostEqual(cut["stop"], at(150))  # the same id starts again: the earlier cue ends there
        self.assertEqual(coverage["sameIdCuts"], 1)
        self.assertAlmostEqual(end["stop"], at(3100))
        self.assertEqual(rin["index"], 101)

    def test_pulse_ends_at_rest_and_stand_in_flag(self):
        cues, _ = self.cues([row(0, 0, 120, 6)])
        self.assertAlmostEqual(cues[0]["stop"] - cues[0]["start"], 6 / 60)
        self.assertTrue(cues[0]["standIn"])


class Trim(unittest.TestCase):
    def test_eye_order(self):
        def cue(kind, start, length, weight=1.):
            item = {"start": start, "stop": start + length, "weight": weight}
            if kind == "expression":
                item.update(sourceFacialId=1115, sourceEvent=int(start))
            elif kind == "timer":
                item["facialId"] = 1100
            return item
        cues = [cue("expression", 0, 1, .05), cue("expression", 2, 3, .05), cue("timer", 10, .2), cue("timer", 10.5, .2),
                cue("timer", 20, .2), cue("blink", 30, .1), cue("blink", 40, .2), cue("expression", 50, 2),
                cue("expression", 60, 1)]
        kept, dropped = ex.trim_eye(cues, 3)
        self.assertEqual([item["reason"] for item in dropped],
                         ["light expression", "light expression", "timer blink", "timer blink", "timer blink",
                          "authored blink"])
        self.assertEqual(dropped[2]["start"], 10)  # the most crowded timer blink first
        self.assertEqual([item["start"] for item in kept], [40, 50, 60])
        self.assertEqual(ex.trim_eye(cues, 20), (sorted(cues, key=lambda c: (c["start"], c["stop"])), []))

    def test_gaze_shortest_first(self):
        gaze = [{"start": 0, "stop": 5, "target": 21}, {"start": 5, "stop": 6, "target": 31},
                {"start": 6, "stop": 9, "target": 21}]
        kept, dropped = ex.trim_gaze(gaze, 2)
        self.assertEqual([item["target"] for item in kept], [21, 21])
        self.assertEqual(dropped[0]["target"], 31)


class Map(unittest.TestCase):
    def test_committed_map(self):
        face_map = ex.load_map()
        self.assertEqual(face_map["schema"], ex.MAP_SCHEMA)
        rin, maki, dia, leah = (ex.carriers(face_map, chara) for chara in (5, 6, 14, 21))
        self.assertEqual(rin[50]["index"], 101)
        self.assertNotIn(50, maki)
        self.assertNotIn(100, maki)  # the ordinary blink is blink_cues' own
        self.assertEqual({key: maki[key]["index"] for key in (101, 102, 103, 104, 105, 115, 125)},
                         {101: 4, 102: 12, 103: 13, 104: 12, 105: 13, 115: 1, 125: 5})
        self.assertLess(maki[110]["weight"], maki[114]["weight"])
        self.assertTrue(all(item["standIn"] for item in leah.values()))
        self.assertEqual(ex.blink_layers(face_map, 6), {1100: 1})
        self.assertEqual(ex.blink_layers(face_map, 14), {1100: 1, 1304: 12, 1305: 13})
        for chara in face_map["members"]:
            for entry in face_map["members"][chara]["eye"].values():
                self.assertIsInstance(entry["weight"], float)
                self.assertRegex(entry["motionSha256"], r"\A[0-9a-f]{64}\Z")

    def test_tampered_map_is_refused(self):
        document = json.loads(ex.FACE_MAP.read_text())
        document["members"]["6"]["eye"]["1115"]["index"] = 2
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.json"
            path.write_text(json.dumps(document))
            with self.assertRaisesRegex(ex.ExpressionError, "sha256"):
                ex.load_map(path)


if __name__ == "__main__":
    unittest.main()
