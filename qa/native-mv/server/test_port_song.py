"""Unit tests for the SIFAC base-port pipeline (port_song.py and its sifac_port_* modules): synthetic inputs only.

Gates covered: node scaling (the fixed nodescale_safe.py ce8a6d65 pin), same-member binding rule, ledger
completeness, the MV install size limit, the install-removal residue check, the install gate on a real MV-file install
(tests/mv_pack_fixture), the deterministic build tokens, and the music.awb-entry audio intake.
One optional class runs the fixed gate on a real pilot pack: set PORT_SONG_PILOT_PACK and PORT_SONG_SOURCE_TRAVEL.
One reads song PACs out of the PS4 live.zip (SIFAC_TEST_LIVE_ZIP) for the chart name rule. Another reads the PS4
sound/ files: set SIFAC_TEST_SOUND_PAC (sound.pac) and SIFAC_TEST_MUSIC_AWB (music.awb, or the
ZIP of the sound/ folder, which also lets it check the dlc/ banks); either may be that ZIP.
"""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools", ROOT / "tests"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import mv_pack_fixture as pack_fixture  # noqa: E402  (synthetic GL runtime and installable .sifasmv packs)
import sifac_port_gates as gates  # noqa: E402
import sifac_port_ledger as ledger  # noqa: E402
import sifac_port_rows as rows  # noqa: E402
import sifac_port_source as source  # noqa: E402
import sifac_port_stock as stock  # noqa: E402


class BulkResume(unittest.TestCase):
    def test_build_change_invalidates_even_a_step_with_no_file_outputs(self):
        import port_song
        with tempfile.TemporaryDirectory() as work:
            compute = mock.Mock(return_value="ok")
            for build in (None, "a" * 64, "a" * 64, "b" * 64):
                run = port_song.Run({"diskFloorBytes": 0}, work, bulk_inputs=build)
                self.assertEqual(run.step("P0", {}, [], compute), "ok")
            self.assertEqual(compute.call_count, 3)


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

    def test_success_ending_keeps_3_1_before_the_switch_and_only_3_2_from_it(self):
        # Engine cues start on the BTL clock, not the nominal frame time: they are matched by their source frame.
        cues = [{"cue.id": 24, "start": 9.0, "sourceFrame": 60, "sourceTrack": [3, 1], "ending": "success",
                 "endingSwitchFrame": 100},
                {"cue.id": 27, "start": 9.5, "sourceFrame": 120, "sourceTrack": [3, 2], "ending": "success",
                 "endingSwitchFrame": 100}]
        events = [event(0x10, 299, 60, "03000000"), event(0x20, 299, 120, "03000000"),
                  event(0x30, 299, 50, "04000000"), event(0x40, 299, 120, "04000000")]
        found = self.build(events, [(0x10, (3, 1)), (0x20, (3, 1)), (0x30, (3, 2)), (0x40, (3, 2))], cues=cues)
        tops = {entry["target"]["offset"]: entry for entry in found if entry["kind"] == "stage.op299"}
        self.assertEqual({offset: entry["state"] for offset, entry in tops.items()},
                         {0x10: "converted", 0x20: "dropped", 0x30: "dropped", 0x40: "converted"})
        self.assertIn("at or after the switch frame 100", tops[0x20]["reason"])
        self.assertIn("from the switch frame 100; this one lies before it", tops[0x30]["reason"])
        self.assertEqual(tops[0x20]["target"]["switchFrame"], 100)
        members = {entry["record"].split("/")[-2] + "/" + entry["record"].rsplit("/", 1)[-1]: entry["state"]
                   for entry in found if entry["kind"] == "stage.gmk.kind1"}
        self.assertEqual(members, {"op299@0x10/gmk4:grass_ray": "converted",
                                   "op299@0x40/gmk7:flagmove_max": "converted"})
        findings, _ = ledger.gate(rows.stage_event_identities("0580", events, tracks(
            (0x10, (3, 1)), (0x20, (3, 1)), (0x30, (3, 2)), (0x40, (3, 2)))), found)
        self.assertEqual(findings, [])

    def test_success_ending_without_a_switch_frame_never_runs_the_3_2_track(self):
        cues = [{"cue.id": 24, "start": 9.0, "sourceFrame": 60, "sourceTrack": [3, 1], "ending": "success",
                 "endingSwitchFrame": None}]
        events = [event(0x10, 299, 60, "03000000"), event(0x20, 299, 9000, "03000000"),
                  event(0x30, 299, 9000, "04000000")]
        found = self.build(events, [(0x10, (3, 1)), (0x20, (3, 1)), (0x30, (3, 2))], cues=cues)
        tops = {entry["target"]["offset"]: entry for entry in found if entry["kind"] == "stage.op299"}
        self.assertEqual({offset: entry["state"] for offset, entry in tops.items()},
                         {0x10: "converted", 0x20: "converted", 0x30: "dropped"})
        self.assertIn("never is", tops[0x30]["reason"])


class StageLibraryRows(unittest.TestCase):
    # The two reasons of the st011 R18c ledger (song 0510) that quote that song's lane times, verbatim.
    EF_018 = ("ef_018 (dustray): in ef.pac (name record 0x9a0, EFX data 0x1ca880), texture ef_00_hikari02_w 64x64 in "
              "ef_common.pac; lanes 7.50-24.40 and 59.05-74.084 (3:1 only). No existing adapter carries a 3D kind-4 "
              "effect; port = W3 (post-R18).")
    EF_019 = ("ef_019 (flower): in ef.pac (0x9e0, EFX data 0x1cc800), texture ef_00_sakura 512x512; lane 74.05 to the "
              "song end (window 117.217). Port = W3 (post-R18).")

    def test_the_ledger_songs_lane_times_stay_out_of_other_songs_rows(self):
        ledger = {"song": "0510", "records": [
            {"key": "efx/ef_018", "status": "missing", "reason": self.EF_018},
            {"key": "efx/ef_019", "status": "missing", "reason": self.EF_019},
            {"key": "gmk/01:candle_color_max", "status": "dropped", "reason": "not song-driven (DECISIONS 4)."},
            {"key": "btlb/stage/t3.1/ev0", "status": "dropped", "reason": "lane 3.75"}]}
        found = {entry["record"]: entry for entry in rows.stage_library_rows("st011", ledger, "6f686207" * 8)}
        self.assertEqual(sorted(found), ["stage:st011/efx/ef_018", "stage:st011/efx/ef_019",
                                         "stage:st011/gmk/01:candle_color_max"])
        note = (" [The lane times of the stage ledger's source song 0510 are left out; this song's stage commands are "
                "its stage event rows.]")
        import json

        texts = {key: json.dumps(entry, ensure_ascii=False) for key, entry in found.items()}
        self.assertIn("in ef_common.pac. No existing adapter carries a 3D kind-4 effect; port = W3 (post-R18)." + note,
                      texts["stage:st011/efx/ef_018"])
        self.assertIn("texture ef_00_sakura 512x512. Port = W3 (post-R18)." + note, texts["stage:st011/efx/ef_019"])
        for text in texts.values():
            for measured in ("7.50", "24.40", "59.05", "74.08", "74.05", "117.217"):
                self.assertNotIn(measured, text)
        self.assertEqual(found["stage:st011/efx/ef_018"]["state"], "deferred")
        self.assertIn("not song-driven (DECISIONS 4).", texts["stage:st011/gmk/01:candle_color_max"])
        self.assertNotIn("left out", texts["stage:st011/gmk/01:candle_color_max"])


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
    def test_install_limit_is_inclusive_and_the_relay_lane_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pack"
            with open(path, "wb") as handle:
                handle.truncate((96 << 20) + 1)
            result = gates.gate_size(path)
            self.assertTrue(result["pass"])
            self.assertFalse(result["relayLane"]["fits"])
            with open(path, "r+b") as handle:
                handle.truncate(96 << 20)
            self.assertTrue(gates.gate_size(path)["relayLane"]["fits"])
            with open(path, "r+b") as handle:
                handle.truncate(512 << 20)
            self.assertTrue(gates.gate_size(path)["pass"])
            with open(path, "r+b") as handle:
                handle.truncate((512 << 20) + 1)
            self.assertFalse(gates.gate_size(path)["pass"])

    def test_install_limit_is_the_mv_install_limit(self):
        sys.path.insert(0, str(HERE.parents[2]))
        import mv_song_pack

        self.assertEqual(gates.INSTALL_LIMIT, mv_song_pack.MAX_ARCHIVE)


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
        # STAND_IN_RULE: Saint Snow's c21 / c22 have stand-ins; a chara with neither member nor stand-in is refused
        self.assertEqual(source.refusals("0580", {"slots": [21, 22], "group": 0}, {}), [])
        self.assertEqual(len(source.refusals("0580", {"slots": [23], "group": 0}, {})), 1)
        self.assertEqual(len(source.refusals("0580", ok, {"uses_other_song_timelines": ["0570"]})), 1)
        # UNIT_PROGRAM_RULE (G4b closed): an Aqours song is refused only when its unit stage program fails
        self.assertEqual(source.refusals("1210", {"slots": [11], "group": 1}, {}), [])
        reasons = source.refusals("1210", {"slots": [11], "group": 1}, {}, unit_program_error="no clip")
        self.assertEqual(reasons, ["the song's op 2xx unit stage program does not compile (UNIT_PROGRAM_RULE): no clip"])
        self.assertEqual(source.refusals("0580", ok, {}, unit_program_error="no clip"), [])  # a group 0 song has none
        self.assertEqual(source.refusals("1900", {"slots": [21, 22], "group": 2}, {}), [])  # Saint Snow: stand-ins

    def test_stand_ins(self):
        """STAND_IN_RULE (decision made for the user 2026-12-12): Kazuno Sarah (c21) -> Asaka Karin (SIFAS 204),
        Kazuno Leah (c22) -> Yuki Setsuna (SIFAS 207); a chara with a SIFAS member keeps it."""
        self.assertEqual(stock.roster_member(18), (source.sifas_member(18), None))
        member, row = stock.roster_member(21)
        self.assertEqual((member, row["member"], row["chara"], row["rule"]), (204, 204, 21, stock.STAND_IN_RULE))
        member, row = stock.roster_member(22)
        self.assertEqual((member, row["standIn"]), (207, "Yuki Setsuna (SIFAS 207)"))
        with self.assertRaises(stock.StockError):
            stock.roster_member(23)

    def test_every_pac_entry_gets_exactly_one_row(self):
        entries = ["0580.pac/timeline.pac/scene_stage_0580_00.btlb", "0580.pac/score.pac/score_0580_01_x.scd",
                   "0580.pac/score.pac/score_0580_00_x.scd", "0580.pac/scene.pac/mot_05_rin_0580_ksr.bmarc",
                   "0580.pac/x/unknown.bin"]
        found = rows.entry_rows("0580", entries, used={"scene_stage_0580_00.btlb": ("compose", None)})
        findings, summary = ledger.gate([f"song:0580/pac/{entry}" for entry in entries], found)
        self.assertEqual(findings, [])
        self.assertEqual(summary["records"], len(entries))

    def test_unused_camera_variants_are_dropped_with_the_eboot_reason(self):
        entries = ["0060.pac/scene.pac/camera_anim_0060_00_main.bscam",
                   "0060.pac/scene.pac/camera_anim_0060_01_main.bscam",
                   "0060.pac/scene.pac/camera_anim_0060_11_fin.bscam"]
        found = rows.entry_rows("0060", entries, used={"camera_anim_0060_00_main.bscam": ("camera", None)})
        states = {entry["record"].rsplit("/", 1)[-1]: entry["state"] for entry in found}
        self.assertEqual(states, {"camera_anim_0060_00_main.bscam": "converted",
                                  "camera_anim_0060_01_main.bscam": "dropped",
                                  "camera_anim_0060_11_fin.bscam": "dropped"})
        self.assertIn("0x94b00", found[1]["reason"])

    def test_stage_series_of_a_song_group(self):
        # eboot 0x18a79c: group 0 (mu's) plays on series 0, groups 1 (Aqours) and 2 (Saint Snow) on series 1.
        self.assertEqual([source.song_series(group) for group in (0, 1, 2)], [0, 1, 1])
        source.check_series({"group": 2}, {"stageId": 101, "series": 1})
        source.check_series({"group": 0}, {"stageId": 11, "series": 0})
        for group, series in ((2, 2), (1, 0), (0, 1), (0, 2)):
            with self.subTest(group=group, series=series), self.assertRaises(source.SourceError):
                source.check_series({"group": group}, {"stageId": 7, "series": series})

    def test_chart_score_is_the_eboot_name_rule_at_variant_00_channel_1(self):
        # 0290: the chart is ..._00_waowao_ch1 while the lyric token is 'music'; 1240: natunoowari vs natunoowarino.
        score = [f"0290.pac/score.pac/{name}" for name in (
            "score_0290_00_waowao_ch1.scd", "score_0290_00_waowao_ch2.scd", "score_0290_01_waowao_ch1.scd",
            "score_0290_lyrics_music_ch1.scd", "score_scene_0290_00_ch1.scd")]
        self.assertEqual(source.chart_score(score, "0290"), "score_0290_00_waowao_ch1.scd")
        self.assertEqual(source.chart_score(score, "0290", variant=1), "score_0290_01_waowao_ch1.scd")
        with self.assertRaises(source.SourceError):  # only the song's own score.pac is searched
            source.chart_score(["0290.pac/scene.pac/score_0290_00_waowao_ch1.scd"], "0290")
        with self.assertRaises(source.SourceError):  # two candidates: refused, not resolved by order
            source.chart_score(score + ["0290.pac/score.pac/score_0290_00_other_ch1.scd"], "0290")


def music_table(rows_by_id):
    """A synthetic live_datas.bin: s_music_datas rows (id, group, slots, clock) at the real base and stride."""
    import struct

    data = bytearray(source.MUSIC_BASE + source.MUSIC_ROWS * source.MUSIC_STRIDE)
    for index, (music_id, group, slots, clock) in enumerate(rows_by_id):
        offset = source.MUSIC_BASE + index * source.MUSIC_STRIDE
        struct.pack_into("<II", data, offset, music_id, music_id)
        struct.pack_into("<I", data, offset + 0x10, group)
        struct.pack_into("<I", data, offset + 0x18, len(slots))
        struct.pack_into(f"<{len(slots)}i", data, offset + 0x1C, *slots)
        struct.pack_into("<f", data, offset + 0x104, clock)
    return bytes(data)


def stage_table(series_by_stage):
    import struct

    data = bytearray(source.STAGE_BASE + (len(series_by_stage) + 1) * source.STAGE_STRIDE)
    for index, (stage, series) in enumerate(series_by_stage):
        offset = source.STAGE_BASE + index * source.STAGE_STRIDE
        struct.pack_into("<2i", data, offset, stage, stage)
        struct.pack_into("<i", data, offset + 0x28, series)
    return bytes(data)


AUDIO_MEMBER = "H/01_AUDIO/sifac_input/sound/dlc/MUSIC_0580.awb"
REST_MEMBER = "H/02_SOURCE/sifac_extracted_extracted/chr/c05/model/mod_05_rin.bmarc"


def mini_stage_registry(root):
    """(registry, data root) of a sifac-stage-registry/1 document over small pinned files under root/stage-data."""
    import sifac_stage_registry as registry

    data = Path(root) / "stage-data"

    def pinned(rel):
        path = data / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(rel.encode())
        return {"path": rel, "sha256": sha256(rel.encode()).hexdigest()}
    files = {role: pinned(f"files/{role}.bin") for role in registry.FILE_ROLES}
    stages = {"st011": {"pac": pinned("stage/st011.pac"), "pickerStage": 1000601,
                        "ledger": pinned("ledgers/st011.json"), "palette": "centre-member",
                        "compose": {"profile": "r18c", "takeStorage": "auto"}},
              "st101": {"pac": pinned("stage/st101.pac"), "pickerStage": 1000601, "ledger": None,
                        "ledgerMissing": "none yet", "palette": "centre-member", "compose": {"profile": "r18c"}}}
    return {"schema": registry.SCHEMA, "files": files, "stages": stages,
            "groupDefaults": {"mu's": "st011", "Aqours": "st101"}}, data


def inventory_record(**override):
    record = {
        "id": "0580", "title": {"romaji": "Koi no Signal Rin Rin Rin!"}, "lyric_file_token": "koinosigunarurin",
        "folder_files": {"0580": {"zip_member": "live/0580/0580.pac", "sha256": sha256(b"song").hexdigest()},
                         "c05_0580": {"zip_member": "live/0580/c05_0580.pac", "sha256": sha256(b"chara").hexdigest()}},
        "members": [{"slot": 1, "sifac_chara_id": 5, "name_from_motion_file": "rin"}],
        "camera": [{"file": "scene.pac/camera_anim_0580_00_main.bscam"}],
        "timelines": {"lipsync": [{"file": "timeline.pac/score_0580_lyrics_koinosigunarurin.btlb"}],
                      "stage": [{"file": "timeline.pac/scene_stage_0580_00.btlb"}]},
        "audio": {"files": [{"awb": "MUSIC_0580", "path": "research ZIP:" + AUDIO_MEMBER,
                             "sha256": sha256(b"awb").hexdigest(), "md5_matches_acb": True,
                             "hca_samples_equal_acb": True}]},
        "sifas": {"matches": [{"music_id": 70, "lives": [{"live_id": 50070, "regions": ["gl", "jp"]},
                                                         {"live_id": 10070, "regions": ["gl", "jp"]},
                                                         {"live_id": 10001, "regions": ["jp"]}]}]},
    }
    record.update(override)
    return record


class DerivedConfig(unittest.TestCase):
    def setUp(self):
        import sifac_port_config as config

        self.config = config
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name)
        (root / "live_datas.bin").write_bytes(music_table([(580, 0, [5], 715.0), (220, 0, [1, 5], 980.0),
                                                           (1470, 1, [11], 0.0)]))
        (root / "stage_datas.bin").write_bytes(stage_table([(11, 0), (101, 1)]))
        self.host = {"stock": "S", "blender": "B", "python": "P", "diskFloorBytes": 1, "buildEpoch": 2,
                     "tools": {"t": 1}, "liveDatas": str(root / "live_datas.bin"),
                     "stageDatas": str(root / "stage_datas.bin"), "songsJson": "J", "liveZip": str(root / "live.zip"),
                     "researchZip": str(root / "research.zip"), "dataRoot": str(root / "data")}
        self.stages, data = mini_stage_registry(root)
        self.host["stageDataRoot"] = str(data)
        self.tools = {"modtools": str(root / "modtools"), "noesisTools": str(root / "noesis/tools"), "t": 1}
        self.root = root

    def tearDown(self):
        self.folder.cleanup()

    def derive(self, record, stage="st011", song="0580"):
        return self.config.derive(song, inventory={"songs": [record]}, host=self.host, stages=self.stages,
                                  stage_id=stage, tools=self.tools)

    def test_every_song_value_comes_from_the_inventory(self):
        found = self.derive(inventory_record())
        self.assertEqual(found["titleSlug"], "KoiNoSignalRinRinRin")
        self.assertEqual(found["sifasMatchLive"], 10070)  # lowest GL live of the one matched SIFAS music
        self.assertNotIn("score", found)  # P0 finds the chart by its name rule (sifac_port_source.chart_score)
        self.assertEqual(found["unusedCameras"], [])
        self.assertEqual(found["lyrics"], "score_0580_lyrics_koinosigunarurin.btlb")
        self.assertEqual(found["camera"], "camera_anim_0580_00_main.bscam")
        self.assertEqual(found["stageBtlb"], "scene_stage_0580_00.btlb")
        self.assertEqual(found["inputs"]["p0Files"], ["MUSIC_0580.awb", "mod_05_rin.bmarc"])
        self.assertEqual(found["inputs"]["restModels"], {"5": "mod_05_rin.bmarc"})
        self.assertEqual(found["inputs"]["intake"]["audio"], {AUDIO_MEMBER: sha256(b"awb").hexdigest()})
        stage = found["stage"]
        self.assertEqual((stage["id"], stage["palette"], stage["pickerStage"]), ("st011", [5, 5], 1000601))
        self.assertEqual(stage["paletteRule"], {"rule": "centre-member", "centre": 5, "slot": 1})  # solo: the singer
        self.assertEqual(Path(stage["compose"]).name, "sifac_stage_compose.py")
        self.assertEqual(stage["composeArgs"][:2], ["--stage", "st011"])
        self.assertEqual(Path(stage["ledger"]), Path(self.host["stageDataRoot"]).resolve() / "ledgers/st011.json")
        self.assertIs(found["tools"], self.tools)
        self.assertIsNone(self.derive(inventory_record(sifas={"matches": []}))["sifasMatchLive"])

    def test_stage_registry_must_be_the_pinned_schema(self):
        self.stages = {"stages": {"st011": {"id": "st011", "compose": "/scratch/st011_compose.sh"}}}
        with self.assertRaises(self.config.ConfigError) as caught:
            self.derive(inventory_record())
        self.assertIn("sifac-stage-registry/1", str(caught.exception))

    def test_refusals(self):
        cases = [
            (inventory_record(), "st101", "series"),  # mu's song on an Aqours stage
            (inventory_record(), "st099", "registry"),
            (inventory_record(camera=[{"file": "scene.pac/camera_anim_0580_01_main.bscam"}]), "st011", "camera"),
            (inventory_record(timelines={"lipsync": [{"file": "timeline.pac/score_0570_lyrics_x.btlb"}],
                                         "stage": [{"file": "timeline.pac/scene_stage_0580_00.btlb"}]}),
             "st011", "lip-sync"),
            (inventory_record(audio={"files": [{"awb": "MUSIC_0580", "path": "music.awb#3", "sha256": "0",
                                                "md5_matches_acb": True, "hca_samples_equal_acb": True}]}),
             "st011", "music.awb"),
            (inventory_record(audio={"files": [{"awb": "MUSIC_0580", "path": "research ZIP:" + AUDIO_MEMBER,
                                                "sha256": "0", "md5_matches_acb": False,
                                                "hca_samples_equal_acb": True}]}), "st011", "ACB"),
            (inventory_record(members=[{"slot": 1, "sifac_chara_id": 1, "name_from_motion_file": "honoka"}]),
             "st011", "slots"),
            (inventory_record(sifas={"matches": [{"lives": []}, {"lives": []}]}), "st011", "exactly one"),
        ]
        for record, stage, needle in cases:
            with self.subTest(needle=needle), self.assertRaises(Exception) as caught:
                self.derive(record, stage)
            self.assertIn(needle, str(caught.exception))
        # Aqours: G4b no longer refuses 1470 (UNIT_PROGRAM_RULE); its inventory slots must still match its music row
        with self.assertRaisesRegex(Exception, r"the inventory slots \[5\] differ from s_music_datas \[11\]"):
            self.derive(inventory_record(id="1470"), "st101", song="1470")

    def test_a_stage_without_a_ledger_is_refused_at_derive(self):
        # Once the G4b refusal goes (the static st101 route), st101 still has no stage ledger; P1 and P12 read it, so
        # derive refuses the song with the registry's reason instead of P1 crashing on Path(None).
        # (The source refusals and the series check are patched away so that the stage entry is the first thing that
        # refuses; the record is the 0580 one.)
        import sifac_stage_registry as registry

        with mock.patch.object(self.config.source, "refusals", lambda song, music, record: []), \
                mock.patch.object(self.config.source, "check_series", lambda music, series: None), \
                self.assertRaisesRegex(registry.RegistryError, "st101 has no stage ledger, which port_song P1 and P12 "
                                                               "read: none yet"):
            self.derive(inventory_record(), "st101")

    def test_extra_cameras_take_the_main_one_and_list_the_rest(self):
        # 0060/0070/0190/0210 (was gap G15): retail play loads camera id 0, the others are ledgered as dropped.
        found = self.derive(inventory_record(camera=[{"file": "scene.pac/camera_anim_0580_00_main.bscam"},
                                                     {"file": "scene.pac/camera_anim_0580_11_fin.bscam"},
                                                     {"file": "scene.pac/camera_anim_0580_01_main.bscam"}]))
        self.assertEqual(found["camera"], "camera_anim_0580_00_main.bscam")
        self.assertEqual(found["unusedCameras"], ["camera_anim_0580_01_main.bscam", "camera_anim_0580_11_fin.bscam"])

    def test_lyric_names_are_the_p0_reader_names(self):
        # 1030 'step!zero', 0320 'Wonder', 1310 'Gsen': the lyric token is not checked; the name is casefolded like
        # the ARC reader's, and '!' is kept.
        for given, written in (("score_0580_lyrics_step!zero.btlb", "score_0580_lyrics_step!zero.btlb"),
                               ("score_0580_lyrics_Wonder.btlb", "score_0580_lyrics_wonder.btlb"),
                               ("score_0580_lyrics_Gsen.btlb", "score_0580_lyrics_gsen.btlb")):
            record = inventory_record(lyric_file_token=given[len("score_0580_lyrics_"):-len(".btlb")],
                                      timelines={"lipsync": [{"file": f"timeline.pac/{given}"}],
                                                 "stage": [{"file": "timeline.pac/scene_stage_0580_00.btlb"}]})
            with self.subTest(given=given):
                self.assertEqual(self.derive(record)["lyrics"], written)

    def test_intake_streams_exactly_the_inputs_and_checks_hashes(self):
        import zipfile

        with zipfile.ZipFile(self.root / "live.zip", "w") as archive:
            archive.writestr("live/0580/0580.pac", b"song")
            archive.writestr("live/0580/c05_0580.pac", b"chara")
            archive.writestr("live/0570/0570.pac", b"other")
        with zipfile.ZipFile(self.root / "research.zip", "w") as archive:
            archive.writestr(AUDIO_MEMBER, b"awb")
            archive.writestr(REST_MEMBER, b"rest")
            archive.writestr("H/02_SOURCE/sifac_extracted_extracted/chr/c06/model/mod_06_maki.bmarc", b"maki")
        found = self.derive(inventory_record())
        dest = self.root / "data/0580/c1"
        receipt = self.config.intake(found, dest)
        self.assertEqual(sorted(path.name for path in dest.iterdir()),
                         ["0580.pac", "MUSIC_0580.awb", "c05_0580.pac", "mod_05_rin.bmarc"])
        self.assertEqual(receipt["members"][REST_MEMBER]["sha256"], sha256(b"rest").hexdigest())
        with self.assertRaises(Exception):  # not a fresh directory
            self.config.intake(found, dest)
        bad = self.derive(inventory_record(folder_files={"0580": {"zip_member": "live/0580/0580.pac",
                                                                  "sha256": sha256(b"x").hexdigest()}}))
        with self.assertRaises(Exception):  # inventory sha256 mismatch
            self.config.intake(bad, self.root / "data/0580/c2")

    def test_rest_model_member_must_be_unique(self):
        names = [REST_MEMBER, "elsewhere/chr/c05/model/mod_05_rin.bmarc"]
        with self.assertRaises(Exception):
            self.config.research_rest_members(names, ["mod_05_rin.bmarc"])
        with self.assertRaises(Exception):
            self.config.research_rest_members([REST_MEMBER], ["mod_06_maki.bmarc"])
        self.assertEqual(self.config.research_rest_members([REST_MEMBER], ["mod_05_rin.bmarc"]), [REST_MEMBER])


def afs2_bank(entries, alignment=32, subkey=0):
    """A synthetic AFS2 bank [(wave id, bytes)] laid out as CRI writes it: offset 0 is the table end, each entry starts
    at the next aligned offset and offset i + 1 is the (unaligned) end of entry i."""
    import struct

    count = len(entries)
    position = 16 + 2 * count + 4 * (count + 1)
    offsets, body = [position], bytearray()
    for _, data in entries:
        start = -(-position // alignment) * alignment
        body += bytes(start - position) + data
        position = start + len(data)
        offsets.append(position)
    return (b"AFS2" + bytes((2, 4, 2, 0)) + struct.pack("<IHH", count, alignment, subkey)
            + b"".join(ident.to_bytes(2, "little") for ident, _ in entries)
            + b"".join(offset.to_bytes(4, "little") for offset in offsets) + bytes(body))


def hca_stream(samples):
    """A plain (cipher 0) HCA stream of `samples` samples: the ModTools stock header, then zero frames."""
    from webtools.core import cri_hca_encode

    header = cri_hca_encode.hca_header(samples, encrypted=False)
    return header + bytes(cri_hca_encode.hca_info(header)["dataSize"])


ACB_SHA = sha256(b"acb").hexdigest()


def music_awb_record(**audio):
    """The inventory shape of a song whose cue streams from ACB port 'MUSIC' (the base music.awb), entry 27."""
    file = {"awb": "MUSIC (music.awb)", "path": "/in/music.awb", "entry": 27, "md5_matches_acb": True,
            "hca_samples": 2000, "hca_samples_equal_acb": True}
    wave = {"waveform_index": 11, "streaming": 1, "stream_awb_port": 0, "stream_awb_id": 27, "awb_name": "MUSIC",
            "awb_md5_in_acb": "8d77c2e64bf9adfcf4d8ce6497ac75fe", "num_samples": 2000}
    file.update(audio.pop("file", {}))
    wave.update(audio.pop("wave", {}))
    return inventory_record(audio={"acb_cue": {"cue_id": audio.pop("cue_id", 580), "waveforms": [wave]},
                                   "files": [file]})


class MusicAwbEntry(unittest.TestCase):
    """The music.awb-entry audio route on synthetic inputs (the real-data checks are MusicAwbSource)."""

    def setUp(self):
        DerivedConfig.setUp(self)
        self.host.update(soundPac=str(self.root / "sound.pac"), musicAwb=str(self.root / "sound.zip"))

    def tearDown(self):
        self.folder.cleanup()

    def derive(self, record):
        import sifac_port_config as config

        return config.derive("0580", inventory={"songs": [record], "inputs": {"music_acb": {"sha256": ACB_SHA}}},
                             host=self.host, stages=self.stages, stage_id="st011", tools=self.tools)

    def test_cut_is_the_exact_entry_and_the_rewrap_is_the_dlc_layout(self):
        from hashlib import md5
        import io

        from webtools.core import cri_audio_decode as cri

        entries = [(5, b"a" * 40), (9, b"b" * 7), (2, b"c" * 33)]
        bank = afs2_bank(entries, subkey=0x1234)
        for ident, data in entries:
            cut = source.afs2_cut(io.BytesIO(bank), len(bank), ident)
            self.assertEqual(cut["data"], data)
            self.assertEqual((cut["md5"], cut["sha256"], cut["bytes"]),
                             (md5(bank).hexdigest(), sha256(bank).hexdigest(), len(bank)))
            self.assertEqual(cut["header"], {"version": 2, "offsetSize": 4, "idSize": 2, "flags": 0, "entries": 3,
                                             "alignment": 32, "subkey": 0x1234})
            wrapped = source.single_entry_afs2(cut["header"], ident, cut["data"])
            found = cri.awb_entries(wrapped)
            self.assertEqual([(item["id"], item["subkey"]) for item in found], [(ident, 0x1234)])
            self.assertEqual(wrapped[found[0]["start"]:found[0]["end"]], data)
        dlc = afs2_bank([(0, b"x" * 50)])  # a dlc/MUSIC_<id>.awb: offsets [26, size], the entry at 32
        self.assertEqual(dlc[26:32], bytes(6))
        cut = source.afs2_cut(io.BytesIO(dlc), len(dlc), 0)
        self.assertEqual(source.single_entry_afs2(cut["header"], 0, cut["data"]), dlc)

    def test_cut_refusals(self):
        import io

        bank = afs2_bank([(5, b"a" * 40), (9, b"b" * 7)])
        cases = [(b"AFS3" + bank[4:], len(bank), 5, "not an AFS2"), (bank, len(bank), 7, "no wave id 7"),
                 (bank, len(bank) + 1, 5, "bytes, not"), (bank[:20], len(bank), 5, "truncated"),
                 (bank, len(bank) - 1, 5, "invalid entry range")]
        for data, size, ident, needle in cases:
            with self.subTest(needle=needle), self.assertRaises(source.SourceError) as caught:
                source.afs2_cut(io.BytesIO(data), size, ident)
            self.assertIn(needle, str(caught.exception))

    def test_derive_takes_the_entry_from_the_inventory_and_the_cue_from_the_music_table(self):
        found = self.derive(music_awb_record())
        self.assertEqual(found["inputs"]["awb"], "music_awb_27.awb")
        self.assertEqual(found["inputs"]["p0Files"], ["music_awb_27.awb", "mod_05_rin.bmarc"])
        self.assertEqual(found["inputs"]["intake"]["audio"], {})
        self.assertEqual(found["inputs"]["intake"]["musicAwbEntry"], {
            "soundPac": self.host["soundPac"], "musicAwb": self.host["musicAwb"], "name": "music_awb_27.awb",
            "acb": "music.acb", "acbSha256": ACB_SHA, "port": "MUSIC", "cueId": 580, "waveId": 27,
            "numSamples": 2000, "awbMd5": "8d77c2e64bf9adfcf4d8ce6497ac75fe"})
        dlc = DerivedConfig.derive(self, inventory_record())  # the dlc route keeps its exact shape
        self.assertEqual(list(dlc["inputs"]["intake"]), ["liveZip", "researchZip", "songPacs", "audio", "restModels"])

    def test_derive_refusals(self):
        cases = [(music_awb_record(cue_id=570), "s_music_datas cue"),
                 (music_awb_record(file={"entry": 26}), "ACB wave id"),
                 (music_awb_record(file={"hca_samples": 1999}), "NumSamples"),
                 (music_awb_record(wave={"awb_name": "MUSIC_0580"}), "music.awb entry"),
                 (music_awb_record(wave={"streaming": 0}), "music.awb entry"),
                 (music_awb_record(wave={"awb_md5_in_acb": None}), "md5")]
        for record, needle in cases:
            with self.subTest(needle=needle), self.assertRaises(Exception) as caught:
                self.derive(record)
            self.assertIn(needle, str(caught.exception))
        import sifac_port_config as config

        with self.assertRaises(config.ConfigError) as caught:
            config.derive("0580", inventory={"songs": [music_awb_record()]}, host=self.host, stages=self.stages,
                          stage_id="st011", tools=self.tools)
        self.assertIn("music.acb sha256", str(caught.exception))
        del self.host["musicAwb"]
        with self.assertRaises(config.ConfigError) as caught:
            self.derive(music_awb_record())
        self.assertIn("musicAwb", str(caught.exception))

    def test_intake_cuts_the_entry_unchanged_and_checks_md5_and_samples(self):
        from hashlib import md5
        from unittest import mock
        import zipfile

        import sifac_port_config as config

        hca = hca_stream(2000)
        bank = afs2_bank([(26, b"z" * 10), (27, hca), (28, b"y" * 5)])
        with zipfile.ZipFile(self.root / "live.zip", "w") as archive:
            archive.writestr("live/0580/0580.pac", b"song")
            archive.writestr("live/0580/c05_0580.pac", b"chara")
        with zipfile.ZipFile(self.root / "research.zip", "w") as archive:
            archive.writestr(REST_MEMBER, b"rest")
        with zipfile.ZipFile(self.root / "sound.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("sound/music.awb", bank)
        good = md5(bank).hexdigest()
        wave = {"cueId": 580, "cueName": "c", "sheet": "MUSIC", "waveformIndex": 11, "portNo": 0, "port": "MUSIC",
                "portMd5": good, "waveId": 27, "numSamples": 2000, "samplingRate": 44100, "channels": 2}

        def run(name, record, acb=b"acb", **change):
            dest = self.root / "data" / name
            with mock.patch.object(config, "sound_acb", return_value=(acb, "f" * 64, 3)), \
                    mock.patch.object(source, "acb_stream_wave", return_value={**wave, **change}):
                return dest, config.intake(self.derive(record), dest)

        dest, receipt = run("c1", music_awb_record(wave={"awb_md5_in_acb": good}))
        self.assertEqual(sorted(path.name for path in dest.iterdir()),
                         ["0580.pac", "c05_0580.pac", "mod_05_rin.bmarc", "music_awb_27.awb"])
        written = (dest / "music_awb_27.awb").read_bytes()
        self.assertEqual(written, afs2_bank([(27, hca)]))
        self.assertEqual(receipt["members"]["sound/music.awb#27"],
                         {"name": "music_awb_27.awb", "sha256": sha256(written).hexdigest(), "bytes": len(written)})
        entry = receipt["musicAwbEntry"]["entry"]
        self.assertEqual((entry["sha256"], entry["hca"]["sampleCount"]), (sha256(hca).hexdigest(), 2000))
        self.assertEqual(receipt["musicAwbEntry"]["musicAwb"]["md5"], good)
        longer = music_awb_record(file={"hca_samples": 2001}, wave={"num_samples": 2001, "awb_md5_in_acb": good})
        cases = [("c2", music_awb_record(), {}, "ACB port 'MUSIC' md5"),  # inventory md5 is not the port hash
                 ("c3", music_awb_record(wave={"awb_md5_in_acb": "0" * 32}), {"portMd5": "0" * 32},
                  "music.awb md5"),  # music.awb is not the bank the ACB names
                 ("c4", music_awb_record(wave={"awb_md5_in_acb": good}), {"waveId": 28}, "waveId 28"),
                 ("c5", longer, {"numSamples": 2001}, "HCA sample count 2000"),
                 ("c6", music_awb_record(wave={"awb_md5_in_acb": good}), {"acb": b"other"}, "music.acb sha256")]
        for name, record, change, needle in cases:
            with self.subTest(needle=needle), self.assertRaises(Exception) as caught:
                run(name, record, **change)
            self.assertIn(needle, str(caught.exception))


# The eight songs whose cue streams from ACB port 'MUSIC' (sound/music.awb), from music.acb in sound.pac:
# cue -> (wave id, NumSamples); the HCA streams hold exactly these sample counts.
MUSIC_AWB_SONGS = {120: (27, 4848002), 130: (28, 4730128), 340: (29, 6153601), 670: (26, 5934560),
                   1120: (3, 4599248), 1320: (1, 5307644), 1370: (0, 5546667), 1460: (2, 5319097)}


@unittest.skipUnless(os.environ.get("SIFAC_TEST_SOUND_PAC") and os.environ.get("SIFAC_TEST_MUSIC_AWB"),
                     "set SIFAC_TEST_SOUND_PAC (PS4 sound/sound.pac or a sound/ ZIP) and SIFAC_TEST_MUSIC_AWB "
                     "(PS4 sound/music.awb or the sound/ ZIP)")
class MusicAwbSource(unittest.TestCase):
    """The music.awb-entry route on the PS4 (CUSA24620) sound/ files."""

    ACB_SHA = "0d6fb7d35abd5627e1fb431845fee9067187485a2b9c24fbab325735a280ccf5"
    AWB_MD5 = "8d77c2e64bf9adfcf4d8ce6497ac75fe"

    def test_music_acb_maps_the_eight_cues_to_music_awb_entries(self):
        import sifac_port_config as config
        from webtools.core import cri_audio_decode as cri

        acb, _, _ = config.sound_acb(os.environ["SIFAC_TEST_SOUND_PAC"], "music.acb")
        self.assertEqual(sha256(acb).hexdigest(), self.ACB_SHA)
        for cue, (wave_id, samples) in MUSIC_AWB_SONGS.items():
            wave = source.acb_stream_wave(acb, cue, cri)
            self.assertEqual((wave["port"], wave["portMd5"], wave["waveId"], wave["numSamples"]),
                             ("MUSIC", self.AWB_MD5, wave_id, samples), cue)

    def test_intake_cuts_each_entry_unchanged_as_one_hca_stream_of_num_samples(self):
        import sifac_port_config as config
        from webtools.core import cri_audio_decode as cri

        with tempfile.TemporaryDirectory() as folder:
            for cue, (wave_id, samples) in MUSIC_AWB_SONGS.items():
                spec = {"soundPac": os.environ["SIFAC_TEST_SOUND_PAC"], "musicAwb": os.environ["SIFAC_TEST_MUSIC_AWB"],
                        "name": f"music_awb_{wave_id:02d}.awb", "acb": "music.acb", "acbSha256": self.ACB_SHA,
                        "port": "MUSIC", "cueId": cue, "waveId": wave_id, "numSamples": samples,
                        "awbMd5": self.AWB_MD5}
                cut = config.music_awb_entry(spec, folder)
                receipt = cut["receipt"]
                self.assertEqual(receipt["entry"]["hca"]["sampleCount"], samples, cue)
                self.assertEqual(receipt["musicAwb"]["header"]["entries"], 31)
                data = Path(cut["written"]["path"]).read_bytes()
                found = cri.awb_entries(data)
                self.assertEqual([item["id"] for item in found], [wave_id])
                self.assertEqual(sha256(data[found[0]["start"]:found[0]["end"]]).hexdigest(),
                                 receipt["entry"]["sha256"])
                Path(cut["written"]["path"]).unlink()

    def test_rewrap_reproduces_every_dlc_bank(self):
        import io
        import re
        import zipfile

        path = os.environ["SIFAC_TEST_MUSIC_AWB"]
        if not zipfile.is_zipfile(path):
            self.skipTest("SIFAC_TEST_MUSIC_AWB is not the sound/ ZIP (no dlc/ banks)")
        with zipfile.ZipFile(path) as archive:
            names = [name for name in archive.namelist() if re.fullmatch(r"sound/dlc/MUSIC_\d{4}\.awb", name)]
            self.assertEqual(len(names), 119)
            for name in names:
                raw = archive.read(name)
                wave_id = int.from_bytes(raw[16:18], "little")
                cut = source.afs2_cut(io.BytesIO(raw), len(raw), wave_id, name)
                self.assertEqual(cut["header"]["entries"], 1, name)
                self.assertEqual(source.single_entry_afs2(cut["header"], wave_id, cut["data"]), raw, name)


@unittest.skipUnless(os.environ.get("SIFAC_TEST_LIVE_ZIP") and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_LIVE_ZIP (the PS4 live.zip) and SIFAC_TOOLS_DIR.")
class ChartRuleOnSongPacs(unittest.TestCase):
    """The chart name rule (variant 00, channel 1) on the real song PACs, where the lyric token in the chart name
    differs (0290, 1240) or is not lowercase ASCII (0320, 1030, 1310)."""

    def test_the_port_chart_at_variant_00_channel_1(self):
        import zipfile

        from webtools.core import sifac_stage_source

        native = sifac_stage_source.decoder_modules()[0]
        expected = {"0290": "score_0290_00_waowao_ch1.scd", "1240": "score_1240_00_natunoowari_ch1.scd",
                    "0320": "score_0320_00_wonder_ch1.scd", "1030": "score_1030_00_stepzero_ch1.scd",
                    "1310": "score_1310_00_gsen_ch1.scd", "0580": "score_0580_00_koinosigunarurin_ch1.scd"}
        with zipfile.ZipFile(os.environ["SIFAC_TEST_LIVE_ZIP"]) as archive:
            for song, name in expected.items():
                data = archive.read(f"live/{song}/{song}.pac")
                entries = [f"{song}.pac/{path}" for path, _ in
                           source.pac_entries(data, native, sifac_stage_source._arc)]
                with self.subTest(song=song):
                    self.assertEqual(source.chart_score(entries, song), name)


class StageBrightnessGate(unittest.TestCase):
    """ANALYSIS2 2.1 / A7: P1 refuses a song whose stage BTLB plays an op 60 other than value 100 before the stage
    compose runs (the port draws brightness 1); value 100 at any frame passes."""

    def test_p1_gates_before_the_compose(self):
        from unittest.mock import patch

        import port_song
        from test_stage_material_blend import brightness_timeline

        with tempfile.TemporaryDirectory() as folder:
            config = {"stage": {"compose": "/nonexistent/compose", "palette": [9, 9]}, "stageBtlb": "stage.btlb",
                      "score": "score.pac", "camera": "camera.bscm"}
            run = port_song.Run(config, Path(folder) / "work")
            run.state.update({"P0": {"music": {"sourceFrameAtAudioZero": 0}}, "P6": {"durationSeconds": 1.}})
            run.path("src").mkdir()
            btlb = run.path("src", "stage.btlb")
            for events, text in (([(0, 99)], r"stage\.btlb: .*\(op 60\) to 99 at frame 0"),
                                 ([(3, 100), (120, 1)], "to 1 at frame 120")):
                btlb.write_bytes(brightness_timeline(events))
                with self.subTest(events=events), patch.object(port_song.subprocess, "run") as compose:
                    with self.assertRaisesRegex(port_song.PortError, text):
                        port_song.p1_stage(run)
                    compose.assert_not_called()
            btlb.write_bytes(brightness_timeline([(0, 100), (3, 100)]))
            self.assertEqual(port_song.stage_brightness_events(btlb), 2)
            btlb.write_bytes(brightness_timeline([(30, 1)], mark=0))
            self.assertEqual(port_song.stage_brightness_events(btlb), 0)


class ResumeRules(unittest.TestCase):
    """A WORK made before the chart rule and the P9 row rule: P0 and P9 run again, and a P0 receipt without a chart
    is a PortError, not a KeyError."""

    def run_in(self, folder, config=None):
        import port_song

        config = config or {"song": "0220", "inputs": {"p0": str(Path(folder) / "p0"), "liveDatas": "L",
                                                         "songsJson": "S"}, "buildEpoch": 1}
        (Path(folder) / "p0").mkdir(exist_ok=True)
        return port_song.Run(config, Path(folder) / "work")

    def test_score_name_of_an_old_p0_receipt(self):
        import port_song

        with tempfile.TemporaryDirectory() as folder:
            run = self.run_in(folder)
            run.state["P0"] = {"music": {}}
            with self.assertRaisesRegex(port_song.PortError, "--force P0"):
                port_song.score_name(run)
            run.config["score"] = "score_0220_00_x_ch1.scd"
            self.assertEqual(port_song.score_name(run), "score_0220_00_x_ch1.scd")
            run.state["P0"]["score"] = "score_0220_00_y_ch1.scd"
            self.assertEqual(port_song.score_name(run), "score_0220_00_y_ch1.scd")

    def test_neighbour_packs_reach_g_install_and_its_inputs(self):
        import port_song

        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder) / "other.sifasmv"
            other.write_bytes(b"pack")
            run = self.run_in(folder)
            run.state.update(P10={"pack": "pack/a.sifasmv"})
            plan = {name: inputs for name, inputs, _, _ in port_song.step_plan(run)}
            self.assertNotIn("neighbours", plan["P11"]())  # none: the receipt of an older WORK still matches
            run.neighbours = [other.resolve()]
            self.assertEqual(plan["P11"]()["neighbours"], [sha256(b"pack").hexdigest()])
            with self.assertRaises(FileNotFoundError):
                port_song.Run(run.config, Path(folder) / "work", neighbours=[Path(folder) / "missing.sifasmv"])
            (Path(folder) / "c.json").write_text("{}")
            with mock.patch.object(port_song, "Run", side_effect=RuntimeError("stop at Run")) as start, \
                    self.assertRaisesRegex(RuntimeError, "stop at Run"):
                port_song.main([str(Path(folder) / "c.json"), str(Path(folder) / "w"), "--neighbour-pack", str(other),
                                "--bulk-inputs-sha256", "a" * 64])
            self.assertEqual(start.call_args.args[3], [other])
            self.assertEqual(start.call_args.kwargs["bulk_inputs"], "a" * 64)

    def test_changed_p10_archive_is_rebuilt_even_with_identical_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.run_in(folder)
            pack = run.path("pack-test.sifasmv")
            calls = []

            def build():
                calls.append(True)
                pack.write_bytes(b"test")
                return {"pack": pack.name, "bytes": 4, "sha256": sha256(b"test").hexdigest()}

            run.step("P10", {}, [], build)
            run.step("P10", {}, [], build)
            self.assertEqual(len(calls), 1)
            pack.write_bytes(b"fake")
            run.step("P10", {}, [], build)
            pack.unlink()
            run.step("P10", {}, [], build)
            self.assertEqual(len(calls), 3)

    def test_p0_and_p9_inputs_carry_their_rule(self):
        import port_song
        import sifac_port_register as register

        with tempfile.TemporaryDirectory() as folder:
            run = self.run_in(folder)
            run.state["P3"] = {"bodies": [{"position": 1}]}
            plan = {name: inputs for name, inputs, _, _ in port_song.step_plan(run)}
            for name, rule in (("P0", port_song.P0_RULE), ("P9", port_song.P9_RULE)):
                inputs = plan[name]()
                self.assertEqual(inputs["rule"], rule)
                old = {key: value for key, value in inputs.items() if key != "rule"}
                calls = []
                run.step(name, old, [], lambda: calls.append("old") or {"old": True})
                self.assertEqual(run.step(name, old, [], lambda: calls.append("again")), {"old": True})  # resumed
                self.assertEqual(run.step(name, inputs, [], lambda: calls.append("new") or {"new": True}),
                                 {"new": True})
                self.assertEqual(calls, ["old", "new"], name)
            self.assertIn("live_member_mapping_id", port_song.P9_RULE)
            self.assertIn("picker stage", port_song.P9_RULE)
            self.assertIn("sifac-port-deck/1", port_song.P9_RULE)
            self.assertIn("sifac-port-stage-key/2", port_song.P9_RULE)
            self.assertIn(port_song.PREVIEW_RULE.split(":")[0], port_song.P9_RULE)
            self.assertIn(register.DISPLAY_RULE.split(":")[0], port_song.P9_RULE)


class ChorusSheet(unittest.TestCase):
    """PREVIEW_RULE: P6 cuts music_<id>_SABI at the source preview window candidate, P9 registers it as the chorus."""

    WINDOW = [58000000, 86000000]  # 0690 s_music_datas +0x114 / +0x118

    def run_in(self, folder):
        import port_song

        config = {"song": "0690", "inputs": {"p0": str(Path(folder) / "p0"), "awb": "music.awb"},
                  "tools": {"elichikaServer": str(HERE), "modtools": "/modtools"}, "score": "score_0690_00_x_ch1.scd"}
        run = port_song.Run(config, Path(folder) / "work")
        run.state["P0"] = {"music": {"previewWindowCandidateUs": list(self.WINDOW)}}
        return run

    def test_the_start_is_the_source_window_start(self):
        import port_song

        self.assertEqual(port_song.preview_start({"previewWindowCandidateUs": self.WINDOW}), 58.0)
        for bad in (None, [86000000, 58000000], [-1, 5], [5, 5], [1.5, 3], [1]):
            with self.subTest(window=bad), self.assertRaisesRegex(port_song.PortError, "preview window"):
                port_song.preview_start({"previewWindowCandidateUs": bad})

    def test_p6_cuts_the_sabi_sheet_from_the_p2_chorus_template(self):
        import port_song

        calls = []
        receipt = {"music": "music_90690", "preview": "music_90690_SABI", "previewStartSample": 1}

        def trusted(config, paths, script, args, log, timeout=3600):
            calls.append([str(item) for item in args])
            return "built\n" + json.dumps(receipt)

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(port_song, "run_trusted", trusted):
            run = self.run_in(folder)
            result = port_song.p6_audio(run)
            args = calls[0]
            self.assertEqual(args[args.index("--preview-acb") + 1], str(run.path("cache/preview-template.acb")))
            self.assertEqual(args[args.index("--preview-awb") + 1], str(run.path("cache/preview-template.awb")))
            self.assertEqual(float(args[args.index("--preview-start") + 1]), 58.0)
            self.assertEqual(result, {**receipt, "previewRule": port_song.PREVIEW_RULE})
            receipt.pop("preview")
            with self.assertRaisesRegex(port_song.PortError, "no _SABI chorus sheet"):
                port_song.p6_audio(run)
            plan = {name: inputs for name, inputs, _, _ in port_song.step_plan(run)}
            inputs = plan["P6"]()
            self.assertEqual(inputs["rule"], port_song.PREVIEW_RULE)
            self.assertEqual(inputs["previewWindow"], json.dumps(self.WINDOW))

    def test_p9_registers_the_sabi_sheet_as_the_preview(self):
        import port_song
        import sifac_port_register as register

        with tempfile.TemporaryDirectory() as folder:
            run = self.run_in(folder)
            stock_stage = Path(folder) / "stock-stage"
            stock_stage.write_bytes(b"stock")
            run.config.update(stock=str(Path(folder) / "stock"), buildEpoch=1,
                              stage={"stockStage": str(stock_stage), "pickerStage": 1000601})
            run.state["P0"].update(title="Aki", inputs={}, music={**run.state["P0"]["music"], "slots": [6],
                                                                 "group": 0, "unit": -1})
            run.state["P2"] = {"template": {"liveId": 12035}, "roster": [[1, 6, 100061001]], "bodies": ["b1"]}
            run.state["P7"] = {"effects": {"stageSlot": "/StageEffect/Expert/Control/Animation Track"}}
            run.state["P6"] = {"music": "music_90690", "preview": "music_90690_SABI"}
            for name in ("p6/music_90690.acb", "p6/music_90690.awb", "p6/music_90690_SABI.acb",
                         "p6/music_90690_SABI.awb", "p1/compose/timeline.unity3d", "cache/timeline.unity3d",
                         "p3/body1.unity3d", "p1/layers/r6-stage.unity3d"):
                run.path(name).parent.mkdir(parents=True, exist_ok=True)
                run.path(name).write_bytes(name.encode())
            seen = {}
            shells = {"android": b"shell a", "ios": b"shell i"}
            with mock.patch.object(register, "build_fixture", lambda *a, **k: seen.update(k) or {"liveId": 93690}), \
                    mock.patch.object(port_song, "source_x", lambda run: [0.0]), \
                    mock.patch.object(port_song, "stage_effect_shells", lambda run: shells):
                port_song.p9_register(run)
                self.assertIs(seen["stage_effect"], shells)  # SHELL_RULE: every port binds the neutral shell
                self.assertEqual(seen["audio"], {"music": (b"p6/music_90690.acb", b"p6/music_90690.awb"),
                                                 "preview": (b"p6/music_90690_SABI.acb", b"p6/music_90690_SABI.awb")})
                run.state["P6"].pop("preview")  # a P6 receipt from before PREVIEW_RULE
                with self.assertRaisesRegex(port_song.PortError, "no _SABI chorus sheet; rerun P6"):
                    port_song.p9_register(run)

    def test_the_ledger_row_of_the_window(self):
        music = {"unit": -1, "sourceFrameAtAudioZero": 786.0, "fieldsAt0x10C": [2000000, 2000000],
                 "previewWindowCandidateUs": self.WINDOW}
        preview = {"preview": "music_90690_SABI", "previewStartSeconds": 58.0, "previewStartSample": 2557800,
                   "previewSamples": 661500}
        found = {item["record"]: item for item in rows.music_rows("0690", music, preview=preview)}
        window = found["song:0690/music/+0x114"]
        self.assertEqual(window["state"], "approximated")
        self.assertEqual(window["target"], {"sheet": "music_90690_SABI", "startSeconds": 58.0,
                                            "startSample": 2557800, "samples": 661500})
        self.assertIn("gap G7", window["reason"])
        self.assertEqual(found["song:0690/music/+0x114"]["kind"], "music.preview")
        old = {item["record"]: item for item in rows.music_rows("0690", music)}
        self.assertEqual(old["song:0690/music/+0x114"]["state"], "input-missing")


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


class InstallGate(unittest.TestCase):
    """G-INSTALL on a real MV-file install: tests/mv_pack_fixture builds a stopped GL runtime and a .sifasmv that
    install_package installs unmocked. Like a port_song pack (sifac_port_register.link_parts), the song brings its own
    m_live_member_mapping rows under mapping id = live id, with a stock costume, and its own stage row."""

    LIVE = 93580
    real_mv_catalog = staticmethod(gates.mv_catalog)

    def setUp(self):
        import costume_management

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.stock = self.base / "stock"
        self.stock.mkdir()
        pack_fixture.make_stock(self.stock)
        pack_fixture.make_userdata(self.stock)
        self.before = pack_fixture.dump(self.stock)
        self.pack = pack_fixture.write_pack(self.base / "packs" / f"{self.LIVE}.sifasmv", pack_fixture.Song(self.LIVE))
        self.work = self.base / "work"
        self.work.mkdir()
        stopped = mock.patch.object(costume_management, "assert_server_stopped", lambda: None)
        stopped.start()
        self.addCleanup(stopped.stop)
        # The fixture's stock is not shaped like GL's (one-row stock deck, no dictionary keys), so the MV catalog
        # check (test_sifac_mv_catalog_check) is recorded here, not run: these tests are about install and removal.
        self.checked = []
        catalog = mock.patch.object(gates, "mv_catalog", lambda root, live: self.checked.append(live) or {"deck": []})
        catalog.start()
        self.addCleanup(catalog.stop)

    def scenario(self, result, name):
        return next(row for row in result["scenarios"] if row["scenario"] == name)

    def test_fresh_and_reinstall_check_the_mv_catalog(self):
        result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work)
        self.assertTrue(result["pass"], result["scenarios"])
        self.assertEqual(self.checked, [self.LIVE, self.LIVE])
        self.assertEqual(self.scenario(result, "fresh")["mvCatalog"], {"deck": []})

        def lacks(root, live):
            raise ValueError("the installed MV catalog lacks what every stock MV live has (x): deck: positions [1]")

        with mock.patch.object(gates, "mv_catalog", lacks):
            result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work)
        self.assertFalse(result["pass"])
        for name in ("fresh", "reinstall"):
            self.assertIn("positions [1]", self.scenario(result, name)["error"])

    def test_the_mv_catalog_check_refuses_a_song_without_the_stock_deck(self):
        """The unstubbed check on this fixture: its song's deck is not the stock live's (one row), so it is refused."""
        catalog_check = mock.patch.object(gates, "mv_catalog", self.real_mv_catalog)
        with catalog_check:
            result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work)
        error = self.scenario(result, "fresh")["error"]
        self.assertIn("lacks what every stock MV live has", error)
        self.assertIn("deck: m_live_mv positions [1, 2]; every stock MV live has one of [[1]]", error)

    def test_remove_takes_out_exactly_what_the_install_added(self):
        operator = self.base / "operator-backups"  # Remove MV's backup and pruning must never reach this folder
        with mock.patch.dict(os.environ, {"SUKUSTA_BACKUP_ROOT": str(operator)}):
            result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work)
            self.assertEqual(os.environ["SUKUSTA_BACKUP_ROOT"], str(operator))
        self.assertFalse(operator.exists())
        self.assertTrue(result["pass"], result["scenarios"])
        self.assertEqual([row["scenario"] for row in result["scenarios"]], ["fresh", "repeat", "remove", "reinstall"])
        self.assertEqual(self.scenario(result, "fresh")["memberMapping"], [[1, 6, pack_fixture.STAGE_SUIT]])
        removed = self.scenario(result, "remove")
        self.assertEqual(removed["rows"]["masterdata"]["m_live_member_mapping"], 1)
        self.assertEqual(removed["source"], "record")
        # The gate works on a copy: the stock root is untouched, and nothing is left in the work folder.
        self.assertEqual(pack_fixture.dump(self.stock), self.before)
        self.assertEqual(list(self.work.iterdir()), [])

    def test_a_removal_that_changes_anything_else_fails(self):
        import mv_song_remove

        real = mv_song_remove.remove

        def remove_and_more(root, live_id, **options):
            done = real(root, live_id, **options)
            with closing(sqlite3.connect(Path(root) / "assets/db/gl/masterdata.db")) as db, db:
                db.execute("DELETE FROM m_jacket WHERE music_id=1001")  # a stock row the install never added
            return done

        with mock.patch.object(mv_song_remove, "remove", remove_and_more):
            result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work)
        self.assertFalse(result["pass"])
        removed = self.scenario(result, "remove")
        self.assertFalse(removed["ok"])
        self.assertIn("masterdata.db/m_jacket", removed["error"])
        self.assertTrue(self.scenario(result, "reinstall")["ok"])


    def neighbour(self, live, *, shared_stage_key=False):
        """Another song's pack. shared_stage_key: its stage row has this song's stage model key but its own stage pack
        (the old port_song key, sha256 of the stage bytes alone: the same st011 bytes in every mu's port)."""
        real_hex = pack_fixture._hex

        def hexes(length, *parts):
            if shared_stage_key and parts[:2] == (live, "stage"):
                return real_hex(length, self.LIVE, *parts[1:])
            return real_hex(length, *parts)

        with mock.patch.object(pack_fixture, "_hex", hexes):
            song = pack_fixture.Song(live)
        if shared_stage_key:
            self.assertEqual(song.stage_model, pack_fixture.Song(self.LIVE).stage_model)
        return pack_fixture.write_pack(self.base / "packs" / f"{live}.sifasmv", song)

    def test_a_neighbour_port_installs_first_and_survives_the_removal(self):
        other = self.neighbour(93581)
        result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work, neighbours=[other])
        self.assertTrue(result["pass"], result["scenarios"])
        self.assertEqual([row["scenario"] for row in result["scenarios"]],
                         ["neighbour-0", "fresh", "repeat", "remove", "reinstall"])
        self.assertEqual(self.scenario(result, "neighbour-0")["install"]["liveId"], 93581)
        # After the removal the catalogs are those with the neighbour installed, and the neighbour is still whole.
        self.assertEqual(self.scenario(result, "remove")["neighboursIntact"], {"93581": []})
        self.assertEqual(self.checked, [self.LIVE, 93581, self.LIVE])

    def test_a_neighbour_with_the_same_stage_key_and_its_own_pack_fails_the_fresh_install(self):
        """The bulk 1212 failure: 0690 B1 installed, then 0200 / 0510 B1 refused at asset_a_en.db/stage."""
        other = self.neighbour(93581, shared_stage_key=True)
        result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work, neighbours=[other])
        self.assertFalse(result["pass"])
        self.assertTrue(self.scenario(result, "neighbour-0")["ok"])
        error = self.scenario(result, "fresh")["error"]
        self.assertIn("Conflicting installed row in asset_a_", error)
        self.assertIn("/stage at", error)
        # Alone, the same pack passes: only a neighbour shows the shared row.
        self.assertTrue(gates.gate_install(self.stock, self.pack, self.LIVE, self.work)["pass"])

    def test_a_removal_that_deletes_a_neighbour_file_fails(self):
        import mv_song_remove

        real = mv_song_remove.remove
        other = self.neighbour(93581)

        def remove_and_a_neighbour_file(root, live_id, **options):
            done = real(root, live_id, **options)
            (Path(root) / "static" / pack_fixture.Song(93581).packs["timeline"]).unlink()
            return done

        with mock.patch.object(mv_song_remove, "remove", remove_and_a_neighbour_file):
            result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work, neighbours=[other])
        self.assertFalse(result["pass"])
        self.assertIn("deleted pack files that were there before the install", self.scenario(result, "remove")["error"])

    def test_the_song_itself_is_no_neighbour(self):
        result = gates.gate_install(self.stock, self.pack, self.LIVE, self.work, neighbours=[self.pack])
        self.assertFalse(result["pass"])
        self.assertIn("is not another song's pack", self.scenario(result, "neighbour-0")["error"])


class DriverCli(unittest.TestCase):
    def test_help_lists_the_steps(self):
        done = subprocess.run([sys.executable, "-I", "-B", str(HERE / "port_song.py"), "--help"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("--repro-against", done.stdout)
        self.assertIn("--song", done.stdout)

    def test_song_mode_needs_stage_host_and_one_path(self):
        for argv in (["--song", "0580", "W"], ["--song", "0580", "--stage", "st011", "--host", "H", "C", "W"],
                     ["ONLY_ONE_PATH"]):
            done = subprocess.run([sys.executable, "-I", "-B", str(HERE / "port_song.py"), *argv],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            self.assertEqual(done.returncode, 2, done.stdout)


if __name__ == "__main__":
    unittest.main()
