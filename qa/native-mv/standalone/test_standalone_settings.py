import unittest
from unittest.mock import Mock, call

from standalone_settings import recover_settings_captions


def caption(text, bounds):
    return {"text": text, "bounds": bounds}


CANCEL = caption("Cancel", [210, 800, 251, 810])
OK = caption("OK", [480, 800, 499, 810])
LIGHT = {**caption("Light Download", [193, 740, 300, 755]), "variant": "regular"}
AUTO = {**caption("Light Download", [193, 650, 292, 663]), "variant": "auto-delete"}
FULL = caption("Full Download", [193, 642, 290, 653])


def observed(*, full=FULL, ok=OK, options=(LIGHT,)):
    return {"observations": {"full_caption": full, "light_caption": LIGHT, "ok_caption": ok,
                             "cancel_caption": CANCEL, "light_options": options}}


class StandaloneSettingsTest(unittest.TestCase):
    def test_reads_missing_caption_from_same_frame_at_higher_resolution(self):
        image = object()
        original = observed(full=None)
        recovered = observed()
        text_ocr = Mock(return_value=([FULL], {"scale": 2}))
        analyze = Mock(return_value=recovered)
        self.assertIs(recover_settings_captions(image, {}, original, text_ocr, analyze), recovered)
        text_ocr.assert_called_once_with(image, scale=2, psm=11)
        analyze.assert_called_once_with(image, {"words": [FULL]}, "settings")

    def test_missing_ok_only_retries_the_current_pink_footer_button(self):
        image = object()
        missing = observed(ok=None)
        found = observed()
        box = (443, 783, 536, 826)
        metadata = {"ocr_transforms": [{"mode": "pink", "psm": 7, "crop": box},
                                      {"mode": "pink", "psm": 7, "crop": (50, 55, 90, 90)}]}
        text_ocr = Mock(side_effect=[([FULL], {}), ([OK], {})])
        analyze = Mock(side_effect=[missing, found])
        self.assertIs(recover_settings_captions(image, metadata, missing, text_ocr, analyze), found)
        self.assertEqual(text_ocr.call_args_list, [call(image, scale=2, psm=11),
                                                  call(image, crop=box, scale=4, mode="pink", psm=7)])

    def test_fallback_cannot_discard_a_second_light_option(self):
        image = object()
        previous = observed(full=None, options=(LIGHT, AUTO))
        reread = observed()
        self.assertIs(recover_settings_captions(image, {}, previous, Mock(return_value=([], {})),
                                               Mock(return_value=reread)), previous)


if __name__ == "__main__":
    unittest.main()
