import unittest
from zlib import crc32

import numpy as np

from stage_timeline_laser import bone_geometry, next_stamp, source_keys
from stage_timeline_transforms import f32, stream_motion
from webtools.core.model_animation import _evaluate, _streamed


class NativeStageLaserTest(unittest.TestCase):
    def test_cue_and_blink_transitions_use_the_first_representable_timestamp(self):
        cue = {"start": 2.433333333333333, "end": 2.6, "phase": 0}
        start = next_stamp(cue["start"])
        off = next_stamp(cue["start"] + (5 - 1e-8) / 60)
        self.assertGreater(start, cue["start"])
        self.assertLess(float(np.nextafter(np.float32(start), np.float32(-np.inf))), cue["start"])
        gate, poses = source_keys([cue], 5, 3)
        self.assertEqual(gate, [(0, 0), (start, 1), (off, 0)])
        self.assertEqual([tick for stamp, tick in poses], list(range(5)))
        _, bindings, endpoints, words = stream_motion({"duration": 3, "curves": []}, {"BeamMesh": {}},
                                                       activation={"BeamMesh": gate})
        self.assertEqual((bindings[0]["path"], bindings[0]["attribute"], bindings[0]["typeID"]),
                         (crc32(b"BeamMesh"), 2086281974, 1))
        scalar, = _streamed({"curveCount": len(endpoints), "data": words}, None)
        self.assertEqual([_evaluate(scalar, t) for t in (0, start - 1e-6, start, off - 1e-6, off, 3)],
                         [0, 0, 1, 1, 0, 0])

    def test_skin_binds_both_crossed_grids_to_the_same_row(self):
        preset = {"rayCount": 2, "tilt": 15, "length": 50, "rotation": 5, "spread": 20, "midpoint": 0.5}
        _, bones, curves, joints, weights = bone_geometry(preset, [(0, 0), (1, 61)], "Anchor", 2)
        self.assertEqual(len(bones), 4)
        self.assertEqual(joints[:, 0].tolist(), ([0] * 3 + [1] * 3 + [2] * 3) * 2 +
                         ([0] * 3 + [3] * 3 + [4] * 3) * 2)
        self.assertTrue((weights[:, 0] == 1).all() and (weights[:, 1:] == 0).all())
        self.assertEqual([curves[i]["keys"][-1][1] for i in (2, 3)],
                         [f32(2 * curves[i]["keys"][-1][1]) for i in (0, 1)])

    def test_retrigger_restarts_with_the_source_phase_and_half_open_span(self):
        spans = [{"start": 0, "end": 1, "phase": 0}, {"start": 1, "end": 2, "phase": 0.5}]
        gate, poses = source_keys(spans, 0, 3)
        self.assertEqual(gate, [(0, 1), (2, 0)])
        self.assertEqual(dict(poses)[1], 30)
        self.assertEqual(poses[-1][1], 89)


if __name__ == "__main__":
    unittest.main()
