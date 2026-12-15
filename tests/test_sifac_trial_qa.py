"""Regression coverage for incremental, full and stale-cache activation checks."""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch
from ci import sifac_trial_qa as qa


class TrialSelection(unittest.TestCase):
    def setUp(self):
        base = dict(song=dict(sha256="abc"), replaces=[])
        self.current = ("rev", {"abc": base, "other": dict(song=dict(sha256="other"))},
                        {"stage": (base, {"id": "st1"}, {"assets": ["scene", "timeline"]})})

    def test_manual_and_first_run(self):
        self.assertIsNone(qa.previous("workflow_dispatch", "a" * 40))
        self.assertIsNone(qa.previous("push", ""))
        self.assertEqual(qa.select(self.current), {
            "songs": [{"sha256": "abc"}, {"sha256": "other"}],
            "stages": ["scene", "timeline"]})

    def test_unchanged(self):
        self.assertEqual(qa.select(self.current, self.current), {"songs": [], "stages": []})

    def test_stage_only(self):
        old = ("old", self.current[1], {})
        self.assertEqual(qa.select(self.current, old), {"songs": [], "stages": ["scene", "timeline"]})

    def test_new_song(self):
        old = deepcopy(self.current)
        del old[1]["other"]
        self.assertEqual(qa.select(self.current, old), {"songs": [{"sha256": "other"}], "stages": []})

    def test_extended_history_includes_affected_links(self):
        old = deepcopy(self.current)
        old[1]["abc"]["replaces"].append("older")
        self.assertEqual(qa.select(self.current, old), {
            "songs": [{"sha256": "abc"}], "stages": ["scene", "timeline"]})

    def test_cache_retries(self):
        delay = Mock()
        qa.match_index(self.current, Mock(side_effect=[OSError(), ("old", {}, {}), self.current]), delay)
        self.assertEqual(delay.call_count, 2)
        with self.assertRaises(ValueError):
            qa.match_index(self.current, lambda: ("other", {}, {}), delay)

    def test_full_fallback(self):
        sha = "a" * 40
        with patch.object(qa.subprocess, "check_output", return_value=b"unexpected"):
            self.assertIsNone(qa.previous("push", sha))
        with patch.object(qa.subprocess, "check_output", side_effect=[sha.encode(), b"x\ntrial/active.json\n"]):
            self.assertIsNone(qa.previous("push", sha))

    def test_exact_predecessor(self):
        sha = "a" * 40
        with patch.object(qa.subprocess, "check_output", side_effect=[sha.encode(), b"trial/active.json\n", b"prev"]), \
                patch.object(qa.archive, "parse", return_value=self.current) as parse:
            self.assertEqual(qa.previous("push", sha), self.current)
            parse.assert_called_once_with(b"prev")
