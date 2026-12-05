import unittest
from zlib import crc32

from stage_timeline_laser import next_stamp
from stage_timeline_shafts import activation_windows
from stage_timeline_transforms import stream_motion
from webtools.core.model_animation import _evaluate, _streamed


class NativeStageShaftTimelineTest(unittest.TestCase):
    def test_exact_source_windows_are_held_game_object_keys(self):
        path = "Rig/Anchor/ShaftMesh"
        on, off, on_again = (next_stamp(time) for time in (3.1, 4.2, 4.3))
        keys = activation_windows([[3.1, 4.2], [4.3, 7.5]], 7.5)
        self.assertEqual(keys, [(0, 0), (on, 1), (off, 0), (on_again, 1), (7.5, 0)])
        _, bindings, endpoints, words = stream_motion({"duration": 7.5, "curves": []}, {path: {}}, activation={path: keys})
        self.assertEqual((bindings[0]["path"], bindings[0]["typeID"], bindings[0]["attribute"]),
                         (crc32(path.encode()), 1, 2086281974))
        curve, = _streamed({"curveCount": len(endpoints), "data": words}, None)
        self.assertEqual([_evaluate(curve, stamp) for stamp in (3.1, on, 4.2, off, on_again, 7.5)],
                         [0., 1., 1., 0., 1., 0.])

    def test_adjacent_windows_do_not_flicker_and_overlaps_are_rejected(self):
        self.assertEqual(activation_windows([[1., 2.], [2., 3.]], 4.), [(0., 0), (1., 1), (3., 0)])
        with self.assertRaisesRegex(ValueError, "non-overlapping"):
            activation_windows([[1., 3.], [2., 4.]], 4.)


if __name__ == "__main__":
    unittest.main()
