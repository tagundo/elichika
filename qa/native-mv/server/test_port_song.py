"""Unit tests for the SIFAC base-port pipeline (port_song.py and its sifac_port_* modules): synthetic inputs only.

Gates covered: node scaling (the fixed nodescale_safe.py ce8a6d65 pin), same-member binding rule, ledger
completeness, the 96 MiB relay size, the install-removal residue check, and the deterministic build tokens.
One optional class runs the fixed gate on a real pilot pack: set PORT_SONG_PILOT_PACK and PORT_SONG_SOURCE_TRAVEL.
"""
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import sifac_port_gates as gates  # noqa: E402
import sifac_port_ledger as ledger  # noqa: E402
import sifac_port_rows as rows  # noqa: E402
import sifac_port_source as source  # noqa: E402
import sifac_port_stock as stock  # noqa: E402


class LedgerGate(unittest.TestCase):
    def test_clean_ledger_passes(self):
        entries = [ledger.row("a", "k", "converted", handler="h"),
                   ledger.row("b", "k", "dropped", reason="no target")]
        findings, summary = ledger.gate(["a", "b"], entries, donors=[ledger.donor("/T", "strip", "muted")])
        self.assertEqual(findings, [])
        self.assertEqual(summary["states"], {"converted": 1, "dropped": 1})

    def test_enumerated_record_without_row_is_unmapped(self):
        findings, _ = ledger.gate(["a", "b"], [ledger.row("a", "k", "converted")])
        self.assertEqual([(f["code"], f["record"]) for f in findings], [("UNMAPPED", "b")])

    def test_states_that_need_a_reason(self):
        for state in sorted(ledger.NEEDS_REASON):
            findings, _ = ledger.gate(["a"], [ledger.row("a", "k", state, adapter="x")])
            self.assertIn("NO_REASON", [f["code"] for f in findings], state)
        findings, _ = ledger.gate(["a"], [ledger.row("a", "k", "deferred", reason="later")])
        self.assertEqual([f["detail"] for f in findings], ["deferred without an adapter"])

    def test_invalid_state_is_unmapped(self):
        findings, _ = ledger.gate(["a"], [ledger.row("a", "k", "skipped", reason="x")])
        self.assertEqual(findings[0]["code"], "UNMAPPED")

    def test_two_rows_disagreeing_on_one_record_conflict(self):
        findings, _ = ledger.gate(["a"], [ledger.row("a", "k", "converted"), ledger.row("a", "k", "dropped",
                                                                                         reason="x")])
        self.assertEqual([f["code"] for f in findings], ["CONFLICT"])

    def test_undecided_donor_track_is_a_finding(self):
        findings, _ = ledger.gate([], [], donors=[ledger.donor("/MemberScale/Member1", "undecided", "")])
        self.assertEqual([f["code"] for f in findings], ["DONOR"])

    def test_document_hash_is_stable_and_gate_reads_findings(self):
        entries = [ledger.row("b", "k", "dropped", reason="r"), ledger.row("a", "k", "converted")]
        one = ledger.document("0580", entries, ["a", "b"])
        two = ledger.document("0580", list(reversed(entries)), ["b", "a"])
        self.assertEqual(one["sha256"], two["sha256"])
        self.assertTrue(gates.gate_ledger(one)["pass"])
        self.assertFalse(gates.gate_ledger(ledger.document("0580", entries[:1], ["a", "b"]))["pass"])


def stage_ledger():
    """A stage library ledger in the st011 shape: groups 3 and 4 have GMK listeners, group 0 has none."""
    def op(opcode, track, status, reason, group=None, members=None):
        record = {"key": f"btlb/stage/t{track[0]}.{track[1]}/ev{opcode}{group}", "track": list(track),
                  "opcode": opcode, "status": status, "reason": reason}
        if group is not None:
            record["decoded"] = {"gimmickGroup": group}
        if members is not None:
            record["members"] = members
        return record

    return {"records": [
        op(50, (6, 1), "dropped", "listener ignores op50"),
        op(114, (4, 1), "missing", "untraced visual"),
        op(299, (3, 1), "dropped", "no listener", group=0),
        op(299, (3, 1), "realized", "", group=3,
           members=[{"gmk": 4, "id": 24, "name": "grass_ray", "kind": 1},
                    {"gmk": 2, "id": 22, "name": "dustray", "kind": 4}]),
        op(299, (3, 1), "realized", "", group=4, members=[{"gmk": 7, "id": 27, "name": "flagmove_max", "kind": 1}]),
        {"key": "gmk/04:grass_ray", "status": "realized", "reason": ""},
        {"key": "gmk/02:dustray", "status": "missing", "reason": "EFX kind 4"},
    ]}


def event(offset, op, frame, payload="00000000", duration=10):
    return {"offset": offset, "type": op, "start_frame": frame, "duration_frames": duration, "payload_hex": payload}


def tracks(*cells):
    by = {}
    for offset, track in cells:
        by.setdefault(track, []).append({"event_offset": offset})
    return [{"track_type": t[0], "track_index": t[1], "cells": c} for t, c in by.items()]


class StageEventRows(unittest.TestCase):
    LEAD = 2000

    def build(self, events, placed, cues=()):
        return rows.stage_event_rows("0580", events, tracks(*placed), stage_ledger=stage_ledger(),
                                     stage_ledger_sha256="d" * 64, cues=list(cues), audio_lead_ms=self.LEAD)

    @staticmethod
    def by_record(found):
        return {entry["record"]: entry for entry in found}

    def test_events_sharing_track_frame_and_op_get_distinct_identities(self):
        events = [event(0x10, 50, 100), event(0x20, 50, 100)]
        found = self.build(events, [(0x10, (6, 1)), (0x20, (6, 1))])
        self.assertEqual(len({entry["record"] for entry in found}), 2)
        findings, _ = ledger.gate(rows.stage_event_identities("0580", events, tracks((0x10, (6, 1)), (0x20, (6, 1)))),
                                  found)
        self.assertEqual(findings, [])

    def test_carried_classification(self):
        found = self.build([event(0x10, 50, 1), event(0x20, 114, 2)], [(0x10, (6, 1)), (0x20, (4, 1))])
        states = sorted((entry["kind"], entry["state"]) for entry in found)
        self.assertEqual(states, [("stage.op114", "deferred"), ("stage.op50", "dropped")])
        self.assertTrue(all(entry.get("reason") for entry in found))

    def test_unknown_track_for_an_op_is_unread_not_guessed(self):
        found = self.build([event(0x10, 50, 1)], [(0x10, (9, 9))])
        self.assertEqual(found[0]["state"], "unread")

    def test_group_without_descriptor_is_dropped(self):
        found = self.build([event(0x10, 299, 5, "00000000")], [(0x10, (3, 1))])
        self.assertEqual(found[0]["state"], "dropped")

    def test_commanded_group_checks_each_member_against_compiled_cues(self):
        start = round((self.LEAD + 60 * 1000 / 60) / 1000, 3)
        found = self.build([event(0x10, 299, 60, "03000000")], [(0x10, (3, 1))],
                           cues=[{"cue.id": 24, "start": start}])
        states = {entry["record"].rsplit("/", 1)[-1]: entry["state"] for entry in found}
        self.assertEqual(states["gmk4:grass_ray"], "converted")
        self.assertEqual(states["gmk2:dustray"], "deferred")
        missing = self.build([event(0x10, 299, 60, "03000000")], [(0x10, (3, 1))])
        self.assertEqual({entry["record"].rsplit("/", 1)[-1]: entry["state"] for entry in missing}["gmk4:grass_ray"],
                         "unread")

    def test_alternative_track_twin_is_dropped_and_a_distinct_command_is_deferred(self):
        events = [event(0x10, 299, 60, "03000000"), event(0x20, 299, 60, "03000000"),
                  event(0x30, 299, 60, "04000000")]
        found = self.build(events, [(0x10, (3, 1)), (0x20, (3, 2)), (0x30, (3, 2))])
        tops = {entry["target"]["offset"]: entry for entry in found if entry["kind"] == "stage.op299"}
        self.assertEqual(tops[0x20]["state"], "dropped")
        self.assertEqual(tops[0x30]["state"], "deferred")
        self.assertTrue(tops[0x30]["adapter"])
        self.assertFalse([entry for entry in found if "flagmove_max" in entry["record"]],
                         "an alternative-track command must not claim its members were realized")


class DonorTracks(unittest.TestCase):
    def test_muted_strip_known_keep_unknown_undecided(self):
        donors = rows.donor_rows([
            ("/Group", "GroupTrack", 0, 0),
            ("/StageEffect/Expert/Lights", "ActivationTrack", 1, 4),
            ("/CameraMotion/Camera1", "AnimationTrack", 0, 69),
            ("/MemberScale/Member1", "AnimationTrack", 0, 1),
        ])
        decisions = {item["track"]: item["decision"] for item in donors}
        self.assertEqual(decisions, {"/StageEffect/Expert/Lights": "strip", "/CameraMotion/Camera1": "keep",
                                     "/MemberScale/Member1": "undecided"})
        findings, _ = ledger.gate([], [], donors=donors)
        self.assertEqual([f["record"] for f in findings], ["/MemberScale/Member1"])


class SameMemberBindings(unittest.TestCase):
    def test_slot_paths(self):
        for path in ("/EntryPoint/Live/Members/Member1", "/EntryPoint/Live/Members/Member9/Model",
                     "/EntryPoint/Live/Members/Member12"):
            self.assertTrue(gates.SLOT_PATH.match(path), path)
        for path in ("/EntryPoint/Live/Members/Member0", "/EntryPoint/Live/Members/Member13",
                     "/EntryPoint/Live/Members/Member1/Model/Hips", "/EntryPoint/Live/Members/Rin",
                     "/EntryPoint/Live/Members/Member1/Model/Material"):
            self.assertFalse(gates.SLOT_PATH.match(path), path)


class Lighting(unittest.TestCase):
    CARRIER = {"performerLighting": {"mode": "shared-directional"}}

    def test_carrier_only(self):
        self.assertTrue(gates.gate_lighting(self.CARRIER, {"catalogs": {}})["pass"])

    def test_song_scoped_suits_or_models_fail(self):
        suits = {"catalogs": {"masterdata.db": {"m_suit": {"rows": [[None, [1]]]}}}}
        models = {"catalogs": {"asset_a_en.db": {"member_model": {"rows": []}}}}
        self.assertFalse(gates.gate_lighting(self.CARRIER, suits)["pass"])
        self.assertFalse(gates.gate_lighting(self.CARRIER, models)["pass"])
        self.assertFalse(gates.gate_lighting({"performerLighting": {}}, {"catalogs": {}})["pass"])


class Size(unittest.TestCase):
    def test_relay_limit_is_inclusive(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pack"
            with open(path, "wb") as handle:
                handle.truncate(96 << 20)
            self.assertTrue(gates.gate_size(path)["pass"])
            with open(path, "r+b") as handle:
                handle.truncate((96 << 20) + 1)
            self.assertFalse(gates.gate_size(path)["pass"])


class NodeScalingPin(unittest.TestCase):
    def test_vendored_gate_is_the_fixed_one(self):
        path, pins = gates.pinned_gate(HERE / "nodescale_safe.py")
        self.assertEqual(pins["gate"][:8], "ce8a6d65")

    def test_another_gate_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "nodescale_safe.py"
            fake.write_text("print('pass')\n")
            (Path(folder) / "data").mkdir()
            (Path(folder) / "data" / "nodescale_data.json").write_bytes(
                (HERE / "data" / "nodescale_data.json").read_bytes())
            with self.assertRaises(ValueError):
                gates.pinned_gate(fake)


@unittest.skipUnless(os.environ.get("PORT_SONG_PILOT_PACK"), "set PORT_SONG_PILOT_PACK and PORT_SONG_SOURCE_TRAVEL")
class NodeScalingPilotPack(unittest.TestCase):
    def test_fixed_gate_passes_the_pilot_pack(self):
        with tempfile.TemporaryDirectory() as folder:
            result = gates.gate_nodescale(os.environ["PORT_SONG_PILOT_PACK"], HERE / "nodescale_safe.py",
                                          os.environ["PORT_SONG_SOURCE_TRAVEL"], folder)
        self.assertTrue(result["pass"], result["violations"])
        self.assertTrue(result["R5a"] and all("no division" in row["result"] for row in result["R5a"]))


class TemplateRule(unittest.TestCase):
    CANDIDATES = [(10015, 3, 1, 1001503, "t15"), (10020, 3, 2, 1002003, "t20"), (12035, 1, 3, 1203503, "$lv"),
                  (12040, 1, 1, 1204003, "t40"), (12085, 2, 3, 1208503, "t85")]

    def test_validated_template_wins(self):
        self.assertEqual(stock.template_for(self.CANDIDATES, 1, 1)["liveId"], 12035)
        self.assertEqual(stock.template_for(self.CANDIDATES, 3, 2)["liveId"], 10015)

    def test_same_group_then_any_group(self):
        self.assertEqual(stock.template_for(self.CANDIDATES, 2, 3)["rule"], "same-group-lowest-id")
        self.assertEqual(stock.template_for(self.CANDIDATES, 2, 1)["rule"], "any-group-lowest-id")

    def test_no_template_for_the_member_count_refuses(self):
        with self.assertRaises(stock.StockError):
            stock.template_for(self.CANDIDATES, 5, 1)

    def test_default_suit_is_highest_display_order_with_a_model(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "masterdata.db"
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE m_suit (id INTEGER, member_m_id INTEGER, model_asset_path TEXT, "
                           "display_order INTEGER)")
                db.executemany("INSERT INTO m_suit VALUES (?,?,?,?)", [
                    (100051001, 5, "m1", 3), (100051002, 5, "", 9), (100051003, 5, "m3", 2), (100011001, 1, "x", 99)])
            self.assertEqual(stock.default_suit(path, 5), {"suit": 100051001, "model": "m1"})
            with self.assertRaises(stock.StockError):
                stock.default_suit(path, 7)


class SourceRules(unittest.TestCase):
    def test_member_mapping(self):
        self.assertEqual([source.sifas_member(c) for c in (1, 9, 11, 19, 21, 0)], [1, 9, 101, 109, None, None])

    def test_refusals(self):
        ok = {"slots": [5], "group": 0}
        self.assertEqual(source.refusals("0580", ok, {}), [])
        self.assertEqual(len(source.refusals("1130", ok, {})), 1)
        self.assertEqual(len(source.refusals("0580", {"slots": [21, 22], "group": 0}, {})), 1)
        self.assertEqual(len(source.refusals("0580", ok, {"uses_other_song_timelines": ["0570"]})), 1)
        self.assertEqual(len(source.refusals("0580", {"slots": [11], "group": 1}, {})), 1)

    def test_every_pac_entry_gets_exactly_one_row(self):
        entries = ["0580.pac/timeline.pac/scene_stage_0580_00.btlb", "0580.pac/score.pac/score_0580_01_x.scd",
                   "0580.pac/score.pac/score_0580_00_x.scd", "0580.pac/scene.pac/mot_05_rin_0580_ksr.bmarc",
                   "0580.pac/x/unknown.bin"]
        found = rows.entry_rows("0580", entries, used={"scene_stage_0580_00.btlb": ("compose", None)})
        findings, summary = ledger.gate([f"song:0580/pac/{entry}" for entry in entries], found)
        self.assertEqual(findings, [])
        self.assertEqual(summary["records"], len(entries))


class LiveIds(unittest.TestCase):
    def test_rule_and_range(self):
        import mv_studio_manage as manage
        import sifac_port_register as register

        self.assertEqual(register.song_live_id(580), 93580)
        low, high = manage.ID_RANGES["gl"]
        self.assertTrue(low <= register.song_live_id(10) and register.song_live_id(2999) <= high)
        self.assertNotIn(register.song_live_id(10), (93000, 93001, 93004))
        self.assertEqual(register.stage_master_id(93580), 1900093580)
        for bad in (0, 9, 3000, "580", 580.0):
            with self.assertRaises(register.RegisterError):
                register.song_live_id(bad)


class DeterministicTokens(unittest.TestCase):
    def test_same_seed_same_tokens_and_restore(self):
        import mv_studio_native_assets as native
        import sifac_port_register as register

        before = native.secrets
        with register.deterministic_tokens("s"):
            first = [native.secrets.token_hex(8) for _ in range(3)]
        with register.deterministic_tokens("s"):
            second = [native.secrets.token_hex(8) for _ in range(3)]
        with register.deterministic_tokens("t"):
            third = native.secrets.token_hex(8)
        self.assertEqual(first, second)
        self.assertEqual(len(set(first)), 3)
        self.assertNotEqual(first[0], third)
        self.assertIs(native.secrets, before)
        self.assertEqual(first[0], sha256(b"s:1").hexdigest()[:16])
        with register.deterministic_tokens(None):
            self.assertIs(native.secrets, before)


class RemovalResidue(unittest.TestCase):
    def test_reports_rows_left_after_removal(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "assets/db/gl/masterdata.db"
            database.parent.mkdir(parents=True)
            with sqlite3.connect(database) as db:
                db.execute("CREATE TABLE m_live (live_id INTEGER)")
                db.execute("CREATE TABLE m_live_mv (live_id INTEGER)")
                db.execute("CREATE TABLE m_live_difficulty (live_id INTEGER)")
                db.execute("CREATE TABLE m_live_member_mapping (mapping_id INTEGER, position INTEGER, "
                           "suit_master_id INTEGER)")
                db.execute("CREATE TABLE m_live_stage (id INTEGER)")
                db.execute("INSERT INTO m_live_member_mapping VALUES (93580, 1, 100051001)")
            self.assertEqual(gates._removal_residue(folder, 93580), {"m_live_member_mapping": [[93580, 1, 100051001]]})
            self.assertEqual(gates._removal_residue(folder, 93581), {})


class DriverCli(unittest.TestCase):
    def test_help_lists_the_steps(self):
        done = subprocess.run([sys.executable, "-I", "-B", str(HERE / "port_song.py"), "--help"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("--repro-against", done.stdout)


if __name__ == "__main__":
    unittest.main()
