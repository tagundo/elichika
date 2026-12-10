"""Remove MV on real game catalogs and delivered MV files (opt-in; no game data is in the repository).

Set ELICHIKA_MV_REMOVE_STOCK to a stock GL ``assets/db/gl`` folder and ELICHIKA_MV_REMOVE_PACKS to
``name=path`` pairs separated by commas, with names from qa/native-mv/server/mv_remove_scenarios.py
(daring-r2, daring-r16, daring-r17, s0540-r27, s0540-r28) or ``pack`` for any other MV file. Every
scenario whose packs are given runs in a new folder under the system temporary folder; the packs are
read by the installer's own hardened readers in a separate, isolated interpreter.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / "qa/native-mv/server/mv_remove_scenarios.py"
NAMES = ("daring-r2", "daring-r16", "daring-r17", "s0540-r27", "s0540-r28", "pack")


def _packs(value):
    result = []
    for item in filter(None, (part.strip() for part in value.split(","))):
        name, _, path = item.partition("=")
        if name not in NAMES or not Path(path).is_file():
            raise ValueError(f"ELICHIKA_MV_REMOVE_PACKS: unknown name or missing file: {item}")
        result += [f"--{name}", str(Path(path).resolve())]
    return result


@unittest.skipUnless(os.environ.get("ELICHIKA_MV_REMOVE_STOCK") and os.environ.get("ELICHIKA_MV_REMOVE_PACKS"),
                     "Real game catalogs and MV files are optional")
class RealPackRemovalTests(unittest.TestCase):
    def test_every_scenario_with_its_packs_passes(self):
        stock = Path(os.environ["ELICHIKA_MV_REMOVE_STOCK"]).resolve(strict=True)
        packs = _packs(os.environ["ELICHIKA_MV_REMOVE_PACKS"])
        with TemporaryDirectory(prefix="mv-remove-real-") as temporary:
            work, out, cwd = Path(temporary) / "work", Path(temporary) / "result.json", Path(temporary) / "cwd"
            cwd.mkdir()
            completed = subprocess.run([sys.executable, "-I", "-B", str(RUNNER), "--stock", str(stock),
                                        "--work", str(work), "--out", str(out), *packs],
                                       cwd=cwd, capture_output=True, text=True, timeout=3 * 3600)
            results = json.loads(out.read_text()) if out.is_file() else {}
        failed = {name: result.get("error") for name, result in results.items() if result["status"] == "failed"}
        self.assertEqual(failed, {}, completed.stdout[-4000:] + completed.stderr[-4000:])
        self.assertEqual(completed.returncode, 0, completed.stderr[-4000:])
        self.assertTrue(any(result["status"] == "passed" for result in results.values()), results)


if __name__ == "__main__":
    unittest.main()
