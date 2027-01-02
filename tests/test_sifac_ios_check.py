"""The iOS check must notice a wrong pack, and real song 0220 and stage st003 must pass it."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import sifac_ios_check as check  # noqa: E402
import sifac_ios_pack as packs  # noqa: E402
from test_sifac_ios_pack import sample, serialized, unityfs  # noqa: E402

INPUTS = {"--kit": "ELICHIKA_SIFAC_KIT", "--units": "ELICHIKA_SIFAC_UNITS", "--catalog": "ELICHIKA_GL_IOS_CATALOG",
          "--packs": "ELICHIKA_GL_IOS_PACKS", "--resources": "ELICHIKA_GL_IOS_RESOURCES"}
MISSING = [name for name in INPUTS.values() if not os.environ.get(name)]


class GateTests(unittest.TestCase):
    def test_all_slot_downloads_must_match_the_timeline(self):
        from types import SimpleNamespace
        slots = [dict(live_id=5, position=i, live_3d_asset_master_id=n)
                 for i, n in enumerate([502, 501, 503], start=1)]
        assets = [dict(id=n, timeline="t", stage_effect_asset_path="effect")
                  for n in [501, 502, 503]]
        packages = [dict(package_key=f"live:{n}", pack_name="p", file_size=13)
                    for n in [501, 502, 503]]
        tables = dict(m_live_mv=slots, m_live_3d_asset=assets, m_asset_package_mapping=packages)
        kit = SimpleNamespace(master=None, rows=lambda name, *_: tables[name])

        def validate():
            return check.check_links(kit, 5, 501, {"p": 13})

        validate()
        for row in packages:
            row["file_size"] = 12
            with self.assertRaises(ValueError):
                validate()
            row["file_size"] = 13
        assets[1]["timeline"] = "other"
        with self.assertRaises(ValueError):
            validate()
        assets[1]["timeline"] = "t"
        slots[0]["live_3d_asset_master_id"] = 501
        with self.assertRaises(ValueError):
            validate()
        slots[2]["live_3d_asset_master_id"] = 501
        validate()

    def test_a_changed_object_stream_or_table_is_noticed(self):
        android = unityfs(sample())
        good = packs.to_ios(android)
        self.assertIn("target 9 in 2 files, 4 objects and 1 resource streams unchanged", check.check_same(android, good))
        files = sample(packs.IOS)
        stream = files["CAB-a.resS"]
        changes = {
            "Object 3 differs": files | {"CAB-b": serialized([(3, 74, bytes(199_999) + b"\1")], packs.IOS, ())},
            "Resource data differs": files | {"CAB-a.resS": stream[:-1] + bytes([stream[-1] ^ 1])},
            "Tables differ": files | {"CAB-b": serialized([(3, 74, bytes(200_000))], packs.IOS)},
            "Files of the bundle differ": {k: v for k, v in files.items() if k != "CAB-b"},
        }
        for reason, wrong in changes.items():
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                check.check_same(android, unityfs(wrong))
        with self.assertRaisesRegex(ValueError, "Wrong target platform"):
            check.check_same(android, android)

    def test_references_are_collected(self):
        tree = dict(a=dict(m_FileID=2, m_PathID=5), b=[dict(m_FileID=0, m_PathID=7), dict(c=dict(m_FileID=1, m_PathID=0))],
                    d=[(1, dict(m_FileID=1, m_PathID=-3))], e=b"bytes", f="text")
        self.assertEqual(list(check.pointers(tree)), [(2, 5), (1, -3)])

    def test_the_exit_code_tells_waiting_from_failed(self):
        def raising(error):
            raise error
        report = check.Report()
        with contextlib.redirect_stdout(io.StringIO()):
            report.gate("a", lambda: "fine")
            self.assertEqual(report.code, 0)
            report.gate("b", raising, packs.ShaderNeeded(["X"]))
            report.gate("c", raising, check.Missing("a pack"))
            self.assertEqual(report.code, 2)
            report.gate("d", raising, ValueError("wrong"))
        self.assertEqual(report.code, 1)
        self.assertEqual([row["state"] for row in report.rows], ["passed", "waiting", "not checked", "failed"])

    def test_a_unit_is_joined_and_verified(self):
        data = bytes(range(256)) * 9
        unit = dict(file="x.sifasmv", size=len(data), sha256=hashlib.sha256(data).hexdigest())
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as scratch:
            folder, scratch = Path(folder), Path(scratch)
            with self.assertRaises(check.Missing):
                check.unit_file(folder, unit, scratch)
            for i in range(3):
                (folder / f"{unit['sha256']}.sifasmv.part{i:03}").write_bytes(data[i * 1000:(i + 1) * 1000])
            self.assertEqual(check.unit_file(folder, unit, scratch).read_bytes(), data)
            (folder / f"{unit['sha256']}.sifasmv.part001").write_bytes(bytes(1000))
            with self.assertRaisesRegex(ValueError, "Damaged unit"):
                check.unit_file(folder, unit, scratch)


@unittest.skipIf(MISSING, "The private SIFAC and GL iOS files are not here, set " + ", ".join(MISSING))
class RealTests(unittest.TestCase):
    def test_song_0220_on_stage_st003(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as text:
            options = [item for name, key in INPUTS.items() for item in (name, os.environ[key])]
            code = check.main(["--song", "0220", "--stage", "st003", "--report", folder + "/report", *options])
            gates = {row["gate"]: row for row in json.loads(Path(folder, "report").read_text())["gates"]}
        metal = importlib.util.find_spec("sifac_metal_shaders") is not None
        self.assertEqual(code, 0 if metal else 2, text.getvalue())
        self.assertEqual({name for name, row in gates.items() if row["state"] != "passed"}, set() if metal else {"st003 body"})
        # The stage-selectable kit changed the input timeline. Keep a separate
        # expected output for each source, rather than accepting either result.
        source_hash = check.Kit(os.environ["ELICHIKA_SIFAC_KIT"]).row("0220")["sha256"]
        expected = ("1540583 bytes, 96380658a837b7d4"
                    if source_hash == "2db96c590498c58433b535ec0326a215b76e15e32a783e14f24d671295205e8e"
                    else "1534549 bytes, 941be978e849bb50")
        self.assertIn(expected, gates["0220 timeline"]["detail"])
        self.assertIn("2015 curve keys", gates["0220 gaze"]["detail"])
        self.assertEqual(gates["0220 dances"]["detail"].count("7345 rows x 266 at 60 Hz, 122.384127 s"), 2)
        self.assertIn("the dances end with the music", gates["0220 music_90220"]["detail"])


if __name__ == "__main__":
    unittest.main()
