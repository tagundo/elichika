"""Tests of the committed SIFAC stage registry (sifac_stage_registry.py, data/sifac_stage_registry.json).

Synthetic data roots only: the committed document is checked for its shape (relative pinned paths, the st011 and st101
entries, the group defaults), and config_entry / data_root / palette run on small pinned files in a temp directory.
"""
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import sifac_stage_registry as registry  # noqa: E402

TOOLS = {"modtools": "/m", "noesisTools": "/n/tools"}


def pinned_root(root):
    """(registry document, data root) over small pinned files under root/data."""
    data = Path(root) / "data"

    def pinned(rel):
        path = data / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(rel.encode())
        return {"path": rel, "sha256": sha256(rel.encode()).hexdigest()}
    document = {"schema": registry.SCHEMA, "files": {role: pinned(f"f/{role}") for role in registry.FILE_ROLES},
                "stages": {"st011": {"pac": pinned("stage/st011.pac"), "pickerStage": 1000601,
                                     "ledger": pinned("ledgers/st011.json"), "palette": "centre-member",
                                     "compose": {"profile": "r18c", "takeStorage": "auto"}},
                           "st101": {"pac": pinned("stage/st101.pac"), "pickerStage": 1000601, "ledger": None,
                                     "ledgerMissing": "not built", "palette": "centre-member",
                                     "compose": {"profile": "r18c"}}},
                "groupDefaults": {"about": "x", "mu's": "st011", "Aqours": "st101"}}
    return document, data


def write_registry(root, document):
    path = Path(root) / "registry.json"
    path.write_text(json.dumps(document))
    return path


class CommittedRegistry(unittest.TestCase):
    def setUp(self):
        self.document = registry.load()
        self.text = registry.REGISTRY.read_text(encoding="utf-8")

    def test_the_committed_registry_holds_no_host_path(self):
        for marker in ("/tmp/", "/home/", "/dev/shm", "/root/", "scratchpad", "C:\\"):
            self.assertNotIn(marker, self.text)
        entries = [*self.document["files"].values()]
        for stage in self.document["stages"].values():
            entries += [stage["pac"], *([stage["ledger"]] if stage["ledger"] else [])]
        for entry in entries:
            self.assertFalse(Path(entry["path"]).is_absolute(), entry)
            self.assertRegex(entry["sha256"], r"\A[0-9a-f]{64}\Z")

    def test_st011_and_st101_entries(self):
        stages = self.document["stages"]
        self.assertEqual(stages["st011"]["pac"]["sha256"],
                         "8b105f8f7206e80c0ae8c38cb7bb1b81648e012c36113017eb05d08f58803f60")
        self.assertEqual(stages["st101"]["pac"]["sha256"],
                         "86ff80119d8a655ad9ff725fb2d1802477ef16903511461d5a7bdd34cdff5dd7")
        self.assertEqual(stages["st011"]["ledger"]["sha256"],
                         "6f686207d37353c1354215f954614f3d9c2f90cb43852d6b5a648d4a1076e94a")
        # the st101 unit stage ledger (sifac_stage_unit_ledger.py, song 1210)
        self.assertEqual(stages["st101"]["ledger"]["path"], "ledgers/st101/ledger.json")
        self.assertEqual(stages["st101"]["ledger"]["sha256"],
                         "28a80878adc13f5289867e416167b3804cdaa451198ba7a68bc88edc110cf201")
        self.assertNotIn("ledgerMissing", stages["st101"])
        for stage in stages.values():
            self.assertEqual(stage["pickerStage"], 1000601)
            self.assertEqual(stage["palette"], "centre-member")
            self.assertEqual(stage["compose"]["profile"], "r18c")
            self.assertNotIn("engineOptions", stage["compose"])  # the engine pass-through is off

    def test_group_defaults(self):
        self.assertEqual(registry.default_stage(self.document, "mu's"), "st011")
        self.assertEqual(registry.default_stage(self.document, "Aqours"), "st101")
        self.assertEqual(registry.default_stage(self.document, "Saint Snow"), "st101")
        with self.assertRaises(registry.RegistryError):
            registry.default_stage(self.document, "Nijigasaki")

    def test_the_compose_is_slot_aware(self):
        # port_song.require_slot_compose looks for stage_compose_slot.py in the registry's compose script.
        self.assertIn("stage_compose_slot.py", registry.COMPOSE.read_text(encoding="utf-8"))


class PaletteRule(unittest.TestCase):
    def test_centre_member(self):
        self.assertEqual(registry.palette("centre-member", [5])[0], [5, 5])
        self.assertEqual(registry.palette("centre-member", [2, 9, 6]), ([9, 9], {"rule": "centre-member",
                                                                               "centre": 9, "slot": 2}))
        self.assertEqual(registry.palette("centre-member", [11, 12, 13, 14, 15])[0], [13, 13])

    def test_even_count_slot_1_stands_in(self):
        # CONTROLLER_STAND_IN_RULE (decision made for the user 2026-12-12): no centre, so slot 1 stands in; no song is
        # refused for a controller cue
        values, receipt = registry.palette("centre-member", [1, 5])
        self.assertEqual(values, [1, 1])
        self.assertEqual({key: receipt[key] for key in ("centre", "slot", "standIn")},
                         {"centre": 1, "slot": 1, "standIn": True})
        self.assertNotIn("standIn", registry.palette("centre-member", [2, 9, 6])[1])

    def test_bad_input(self):
        for rule, slots in (("member-1", [5]), ("centre-member", []), ("centre-member", [0]),
                            ("centre-member", ["5"])):
            with self.assertRaises(registry.RegistryError):
                registry.palette(rule, slots)


class DataRootAndEntries(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.document, self.data = pinned_root(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_data_root_precedence(self):
        other = self.root / "other"
        other.mkdir()
        env = {registry.DATA_ROOT_ENV: str(other)}
        self.assertEqual(registry.data_root({"stageDataRoot": str(self.data)}, env), self.data.resolve())
        self.assertEqual(registry.data_root({}, env), other.resolve())
        with self.assertRaisesRegex(registry.RegistryError, "stageDataRoot"):
            registry.data_root({}, {})
        with self.assertRaisesRegex(registry.RegistryError, "not a directory"):
            registry.data_root({"stageDataRoot": str(self.root / "missing")}, {})

    def test_config_entry(self):
        path = write_registry(self.root, self.document)
        entry = registry.config_entry(registry.load(path), "st011", root=self.data, slots=[2, 9, 6], tools=TOOLS,
                                      python="/py", registry_path=path)
        self.assertEqual(entry["palette"], [9, 9])
        self.assertEqual(entry["pac"], str(self.data / "stage/st011.pac"))
        self.assertEqual(entry["ledger"], str(self.data / "ledgers/st011.json"))
        self.assertEqual(entry["stockStage"], str(self.data / "f/stockStage"))
        self.assertEqual(entry["compose"], str(registry.COMPOSE))
        self.assertEqual(entry["composeArgs"], ["--stage", "st011", "--registry", str(path.resolve()), "--data-root",
                                                str(self.data), "--modtools", "/m", "--noesis-tools", "/n/tools",
                                                "--python", "/py", "--take-storage", "auto"])
        # port_song P1 and P12 read the stage ledger: a stage without one is a clear refusal, not a later TypeError.
        with self.assertRaisesRegex(registry.RegistryError, "st101 has no stage ledger, which port_song P1 and P12 "
                                                            "read: not built"):
            registry.config_entry(self.document, "st101", root=self.data, slots=[11], tools=TOOLS, python="p")

    def test_engine_options_and_take_storage_pass_through(self):
        self.document["stages"]["st011"]["compose"]["engineOptions"] = {"prepareStage": {"b": 1, "a": [2]}}
        entry = registry.config_entry(self.document, "st011", root=self.data, slots=[5], tools=TOOLS, python="p",
                                      take_storage="stored")
        args = entry["composeArgs"]
        self.assertEqual(args[args.index("--take-storage") + 1], "stored")
        self.assertEqual(args[args.index("--engine-options") + 1], '{"prepareStage":{"a":[2],"b":1}}')

    def test_a_file_off_its_pin_is_refused(self):
        (self.data / "f/skinTemplate").write_bytes(b"changed")
        with self.assertRaisesRegex(registry.RegistryError, "skinTemplate .* not the registry pin"):
            registry.config_entry(self.document, "st011", root=self.data, slots=[5], tools=TOOLS, python="p")
        (self.data / "stage/st011.pac").unlink()
        with self.assertRaisesRegex(registry.RegistryError, "st011 stage PAC .* is missing"):
            registry.config_entry(self.document, "st011", root=self.data, slots=[5], tools=TOOLS, python="p")
        with self.assertRaisesRegex(registry.RegistryError, "st999"):
            registry.config_entry(self.document, "st999", root=self.data, slots=[5], tools=TOOLS, python="p")

    def test_load_refuses(self):
        cases = {
            "path": lambda d: d["files"]["stockStage"].update(path="/abs/stage.unity3d"),
            "inside the data root": lambda d: d["stages"]["st011"]["pac"].update(path="../st011.pac"),
            "sha256": lambda d: d["files"]["envPrograms"].update(sha256="abc"),
            "ledgerMissing": lambda d: d["stages"]["st101"].pop("ledgerMissing"),
            "profile": lambda d: d["stages"]["st011"]["compose"].update(profile="r18b"),
            "takeStorage": lambda d: d["stages"]["st011"]["compose"].update(takeStorage="looped"),
            "palette rule": lambda d: d["stages"]["st011"].update(palette="member-1"),
            "not registered": lambda d: d["groupDefaults"].update({"Saint Snow": "st110"}),
            "files must be exactly": lambda d: d["files"].pop("skinTemplate"),
            "stNNN": lambda d: d["stages"].update({"palace": d["stages"]["st011"]}),
            "not a sifac-stage-registry/1": lambda d: d.update(schema="sifac-stage-registry/0"),
            # engine_song is per song (it checks the song's own sha256 identity); a stage entry applies to every song.
            "per-song prepare_stage keywords": lambda d: d["stages"]["st011"]["compose"].update(
                engineOptions={"prepareStage": {"engine_song": "0510"}}),
            "with a prepareStage object": lambda d: d["stages"]["st011"]["compose"].update(
                engineOptions={"compileCues": {"rate": "engine_double"}}),
        }
        for expected, change in cases.items():
            document = json.loads(json.dumps(self.document))
            change(document)
            path = write_registry(self.root, document)
            with self.subTest(expected), self.assertRaises(registry.RegistryError) as caught:
                registry.load(path)
            if expected not in ("path",):
                self.assertIn(expected, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
