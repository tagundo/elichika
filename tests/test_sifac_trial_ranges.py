import hashlib
from io import BytesIO
from unittest import TestCase
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"ci"))
from sifac_trial_ranges import verify, ia


class Ranges(TestCase):
    def run_check(self, **opts):
        url = "https://archive.org/download/test/file"
        entry = dict(file="file", size=5, sha256=hashlib.sha256(b"abcde").hexdigest())
        calls = []

        class Open:
            def open(self, req, timeout):
                calls.append(req.get_header("Range"))
                if opts.get("delay") and len(calls) == 1:
                    raise TimeoutError()
                a, b = map(int, calls[-1].split("=")[1].split("-"))
                resp = BytesIO(opts.get("data", b"abcde")[a:b+1])
                resp.geturl = lambda: opts.get("final", url)
                resp.status = opts.get("code", 206)
                resp.headers = {"Content-Range": opts.get("range", f"bytes {a}-{b}/5")}
                return resp

        verify(Open(), url, entry, block=3, sleep=lambda n: None)
        return calls

    def test_order_and_retry(self):
        self.assertEqual(self.run_check(delay=True), ["bytes=0-2", "bytes=0-2", "bytes=3-4"])

    def test_refuse(self):
        for bad in [dict(range="bytes 0-2/4"), dict(data=b"abcd"), dict(data=b"abcdf"),
                    dict(code=200), dict(final="https://example.com/p")]:
            with self.subTest(bad=bad), self.assertRaises(ia.Refused):
                self.run_check(**bad)
