import unittest
from zlib import crc32

from stage_timeline_transforms import f32, stream_motion
from webtools.core.model_animation import _evaluate, _streamed


def transforms():
    return {"Floor": {"m_LocalPosition": {"x": 1, "y": 2, "z": 3}}}


def motion(keys, path="Floor"):
    return {"duration": 8, "curves": [{"path": path, "property": "localPosition.z", "keys": keys}]}


class NativeStageTimelineTest(unittest.TestCase):
    def unpack(self, rows):
        _, bindings, endpoints, words = stream_motion(motion(rows), transforms())
        self.assertEqual(bindings[0]["path"], crc32(b"Floor"))
        self.assertEqual(bindings[0]["attribute"], 1)
        return _streamed({"curveCount": len(endpoints), "data": words}, None)

    def test_exact_held_float32_times_and_unaffected_axes(self):
        channels = self.unpack([[0, 3, 0, 0, True], [2.433333333333, 7, 0, 0, True],
                                [4.034, 0, 0, 0, True]])
        self.assertEqual(_evaluate(channels[0], 6), 1)
        self.assertEqual(_evaluate(channels[1], 6), 2)
        self.assertEqual(_evaluate(channels[2], f32(2.433333333333) - .000001), 3)
        self.assertEqual(_evaluate(channels[2], f32(2.433333333333)), 7)
        self.assertEqual(_evaluate(channels[2], f32(4.034)), 0)
        self.assertEqual(_evaluate(channels[2], 8), 0)

    def test_uses_source_hermite_tangents_between_continuous_keys(self):
        channels = self.unpack([[0, 3, 0, 0], [2, 7, 4, 0]])
        self.assertAlmostEqual(_evaluate(channels[2], 1), 4)
        self.assertEqual(_evaluate(channels[2], 2), 7)

    def test_missing_transform_target_fails(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            stream_motion(motion([[0, 3, 0, 0, True]], "Other"), transforms())


if __name__ == "__main__":
    unittest.main()
