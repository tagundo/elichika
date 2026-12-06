import unittest
from unittest.mock import Mock, call

from standalone_settings import recover_scroll, recover_settings_captions


def caption(text, bounds):
    return {"text": text, "bounds": bounds}


CANCEL = caption("Cancel", [210, 800, 251, 810])
OK = caption("OK", [480, 800, 499, 810])
LIGHT = {**caption("Light Download", [193, 740, 300, 755]), "variant": "regular", "confidence": 98,
         "suffix_words": [{"text": "(100.5"}, {"text": "MB)"}]}
AUTO = {**caption("Light Download", [193, 650, 292, 663]), "variant": "auto-delete"}
FULL = caption("Full Download", [193, 642, 290, 653])


def observed(*, full=FULL, ok=OK, options=(LIGHT,)):
    return {"observations": {"full_caption": full, "light_caption": LIGHT, "ok_caption": ok,
                             "cancel_caption": CANCEL, "light_options": options,
                             "surface": {"left": 0, "top": 0, "right": 720, "bottom": 1280}}}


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

    def test_missing_cancel_retries_only_the_row_measured_from_the_current_ok(self):
        image = Mock(height=1280)
        missing = observed()
        missing["observations"]["cancel_caption"] = None
        cancel = {**CANCEL, "confidence": 90}
        text_ocr = Mock(return_value=([cancel], {"scale": 4}))
        analyzer = Mock(return_value=observed())
        metadata = {"words": [FULL, LIGHT], "button_words": [OK]}
        result = recover_settings_captions(image, metadata, missing, text_ocr, analyzer)
        text_ocr.assert_called_once_with(image, crop=(0, 790, 480, 820), scale=4, psm=7)
        analyzer.assert_called_once_with(image, {**metadata, "words": [FULL, LIGHT, cancel]}, "settings")
        self.assertEqual(result["observations"]["settings_caption_ocr_transforms"], [{"scale": 4}])

    def test_fallback_cannot_discard_a_second_light_option(self):
        image = object()
        previous = observed(full=None, options=(LIGHT, AUTO))
        reread = observed()
        self.assertIs(recover_settings_captions(image, {}, previous, Mock(return_value=([], {})),
                                               Mock(return_value=reread)), previous)

    def test_overtravel_can_only_offer_a_small_swipe_in_the_reverse_direction(self):
        old = {**observed(), "state": "settings-radio-clipped", "action": {"start": [246, 747], "end": [246, 726]}}
        current = {**observed(full=None), "state": "blocked-settings-caption-context", "action": None}
        current["observations"]["light_caption"] = {**LIGHT, "bounds": [193, 550, 300, 565]}
        plan = recover_scroll(current, old)["action"]
        self.assertEqual(plan["kind"], "scroll-download")
        self.assertEqual(plan["start"], [246, 557])
        self.assertEqual(plan["end"], [246, 576])
        for change in ({"ok_caption": None}, {"full_caption": FULL},
                       {"light_caption": {**LIGHT, "bounds": [193, 710, 300, 725]}},
                       {"light_caption": {**LIGHT, "bounds": [193, 550, 300, 565],
                                          "suffix_words": [{"text": "(222.2"}, {"text": "MB)"}]}}):
            unrelated = {**current, "observations": {**current["observations"], **change}}
            self.assertIs(recover_scroll(unrelated, old), unrelated)


if __name__ == "__main__":
    unittest.main()
