"""No network or signing keys. Simulate the direct, encrypted-link fetch."""
import hashlib
import io
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

with patch.dict(os.environ, RUNNER_TEMP="/tmp"):
    from ci import sifac_trial_source as source


class TrialSourceTest(TestCase):
    def test_size_and_order(self):
        class Open:
            def open(self, url, timeout):
                return io.BytesIO(parts[int(url[-3:])])
        src = "a"*40
        url = "https://raw.githubusercontent.com/tagundo/SIFAS-Client/"+src+"/pack.sifasmv.part"
        links = [(url+str(i).zfill(3)).encode("ascii") for i in range(3)]
        parts = [b"a"*(45*2**20), b"b"*(45*2**20), b"c"*(10*2**20)]
        h = hashlib.sha256()
        for part in parts:
            h.update(part)
        row = {"song": {"size": sum(map(len, parts)), "sha256": h.hexdigest(), "file": "trial"}}
        for order, valid in ((links, True), (links[::-1], False), (links[:2], False)):
            with tempfile.TemporaryDirectory() as tmp, patch.object(source, "TEMP", Path(tmp)), \
                    patch.dict(source.DATA, source=src), patch.object(source.subprocess, "check_output", side_effect=order):
                if valid:
                    source.fetch(Open(), ["00"]*len(order), row)
                else:
                    with self.assertRaises(AssertionError):
                        source.fetch(Open(), ["00"]*len(order), row)
