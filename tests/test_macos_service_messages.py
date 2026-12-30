"""Error codes of the Mac runtime are shown as sentences in every language."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CODE = re.compile(r'"([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)"')


class ServiceMessageTests(unittest.TestCase):
    def test_no_language_shows_the_code_name(self):
        contract = (ROOT / "macos/App/RuntimeContract.swift").read_text(encoding="utf-8")
        table = contract.split("static func serviceMessage(", 1)[1].split("default:", 1)[0]
        cases = re.findall(r"case (.+):\n\s+return value\((.+), language: language\)", table)
        seen = set()
        for labels, texts in cases:
            codes = CODE.findall(labels)
            if not codes:
                continue
            seen.update(codes)
            sentences = re.findall(r'"((?:[^"\\]|\\.)*)"', texts)
            self.assertEqual(len(sentences), 3, "%s: %s" % (codes, texts))
            for sentence in sentences:
                self.assertIsNone(CODE.search('"%s"' % sentence), codes)
                self.assertTrue(sentence.strip(), codes)
        self.assertLessEqual({"SERVER_ADDRESS_INVALID", "AUTO_STOP_INVALID", "CDN_URL_INVALID",
                              "CONFIG_INVALID", "CONFIG_SYMLINK"}, seen)


if __name__ == "__main__":
    unittest.main()
