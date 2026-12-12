"""The unit stage route of port_song (Aqours / Saint Snow songs on st101): the P0 unit compile check, the P1
controller palette reads by commanded colour code and the P12 unit rows (sifac_port_unit_rows). Synthetic data only."""

from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import port_song
import sifac_port_ledger as ledger
import sifac_port_unit_rows as unit_rows


def stage(palette=(18, 18), ledger_path=None):
    entry = {"id": "st101", "palette": list(palette), "paletteRule": {"rule": "centre-member", "centre": palette[0],
                                                                      "slot": 2}}
    if ledger_path is not None:
        entry.update(ledger=str(ledger_path), ledgerSha256=sha256(Path(ledger_path).read_bytes()).hexdigest())
    return entry


def unit_event(cue_id, *, kind=1, mode=None, duration=1.0, order=(0, 0), take=None, code=0, outcomes=()):
    return {"lane": f"l{cue_id}", "start": 0.0, "duration": duration, "sourceCueKind": kind, "cue.id": cue_id,
            "cue.kind": kind, "opcode": 201, "sourceCueOrder": list(order), "colourCode": code,
            "selectorMode": mode, "outcomes": list(outcomes), **({"animationTake": take} if take else {})}


class ControllerPaletteReads(unittest.TestCase):
    """port_song CONTROLLER_RULE."""

    def test_a_unit_stage_reads_the_commanded_code(self):
        cues = {"stageLedger": {"kind": "unit"}, "events": [
            unit_event(1, mode=1, code=1), unit_event(3, mode=0), unit_event(70, kind=6, code=1),
            unit_event(6, mode=1, duration=0.0, code=1), unit_event(1, mode=1, code=1)]}
        reads = port_song.controller_palette_reads(stage(), cues)
        self.assertEqual(reads["argument"], [18, 18])
        self.assertEqual(reads["commandedSelectorCues"], [1])  # a kind-6 code 1 and a zero-length window read nothing
        self.assertEqual(reads["activations"], 2)
        self.assertEqual(reads["standIn"], port_song.CONTROLLER_RULE)
        self.assertNotIn("selectorCues", reads)

    def test_an_op299_stage_reads_the_authored_selector(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ledger.json"
            path.write_text(json.dumps({"records": [
                {"key": "gmk/00:a", "decoded": {"id": 5, "name": "a", "materialPalette": {"selectorMode": 1}}},
                {"key": "gmk/01:b", "decoded": {"id": 7, "name": "b", "materialPalette": {"selectorMode": 0}}},
                {"key": "lsb/0", "decoded": [1, 2]}]}))
            reads = port_song.controller_palette_reads(stage(ledger_path=path), {"events": [
                {"cue.id": 5, "duration": 1.0}, {"cue.id": 7, "duration": 1.0}]})
            self.assertEqual((reads["selectorCues"], reads["commandedSelectorCues"]), ({5: "a"}, [5]))
            unread = port_song.controller_palette_reads(stage(ledger_path=path), {"events": [{"cue.id": 7}]})
            self.assertEqual(unread["commandedSelectorCues"], [])
            self.assertNotIn("standIn", unread)

    def test_only_a_rule_without_a_value_refuses(self):
        cues = {"stageLedger": {"kind": "unit"}, "events": [unit_event(1, mode=1, code=1)]}
        with self.assertRaisesRegex(port_song.PortError, r"cues \[1\] read the gameplay controller palette"):
            port_song.controller_palette_reads(stage(palette=("none", "none")), cues)
        cues["events"][0]["selectorMode"] = 0
        self.assertEqual(port_song.controller_palette_reads(stage(palette=("none", "none")), cues)
                         ["commandedSelectorCues"], [])


class UnitCheck(unittest.TestCase):
    """port_song.unit_check (P0, stage_static.UNIT_CHECK_RULE)."""

    def run_check(self, error):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "src"
            src.mkdir()
            (src / "scene_stage_1210_00.btlb").write_bytes(b"BTL")
            run = mock.Mock(config={"song": "1210", "stageBtlb": "scene_stage_1210_00.btlb",
                                    "stage": {"id": "st101", "pac": "/data/stage/st101.pac", "pacSha256": "ab"}},
                            path=lambda *parts: Path(folder, *parts))
            summary = {"rule": "r", "compiles": error is None}
            with mock.patch("stage_static.unit_program_check", return_value=(error, summary)) as check, \
                    mock.patch("sifac_port_template_pick.source_duration", return_value=108.169):
                result = port_song.unit_check(run, {"slots": [12, 18, 17], "group": 1}, {}, "score.scd")
            check.assert_called_once_with(Path("/data/stage/st101.pac"), b"BTL", Path(folder, "src", "score.scd"),
                                          duration=108.169, expected_sha256="ab")
            return result

    def test_a_compiling_song_passes_with_its_summary(self):
        self.assertEqual(self.run_check(None), {"rule": "r", "compiles": True, "stage": "st101", "duration": 108.169})

    def test_a_song_whose_program_does_not_compile_is_refused_early(self):
        with self.assertRaisesRegex(port_song.PortError, "unit stage program does not compile"):
            self.run_check("NoStageCues: no single (3, 1) track")


def btlb():
    """Four stage events on (3, 1) / (3, 2) / (6, 1): an activation, a ledger command, a branch command, an op 50."""
    events = [{"type": 201, "offset": 0x10, "start_frame": 0, "duration_frames": 10, "payload_hex": "00"},
              {"type": 212, "offset": 0x20, "start_frame": 100, "duration_frames": 10, "payload_hex": "01"},
              {"type": 201, "offset": 0x30, "start_frame": 200, "duration_frames": 10, "payload_hex": "02"},
              {"type": 50, "offset": 0x40, "start_frame": 3, "duration_frames": 1, "payload_hex": "03"}]
    tracks = [{"track_type": 3, "track_index": 1, "cells": [{"event_offset": 0x10}, {"event_offset": 0x20}]},
              {"track_type": 3, "track_index": 2, "cells": [{"event_offset": 0x30}]},
              {"track_type": 6, "track_index": 1, "cells": [{"event_offset": 0x40}]}]
    return {"events": events, "tracks": tracks}


def unit_cues():
    return {"stageLedger": {
        "kind": "unit", "lasers": {"droppedActivations": 1, "lanes": ["laserbeam_01"], "presets": [3]},
        "laneRules": {"loopMode2LaneOnly": 0},
        "materialBudget": {"dropped": [{"take": "101_colorLine_01", "keys": 87316, "events": 1, "materials": ["m"]}]},
        "ledger": {"commands": [
            {"event": 1, "track": [3, 1], "opcode": 212, "frame": 100, "unitType": 27, "outcome": "no_stage_target"},
            {"event": 2, "track": [3, 2], "opcode": 201, "frame": 200, "unitType": 5,
             "outcome": "branch_not_selected"}]}},
        "events": [unit_event(1, mode=1, code=1, order=(0, 0), take="101_colorLine_01"),
                   unit_event(28, kind=2, order=(0, 15), outcomes=["sub_animation_unresolved"])]}


class UnitRows(unittest.TestCase):
    """sifac_port_unit_rows.apply."""

    def test_unit_rows_replace_the_carried_rows(self):
        identities = [unit_rows._identity("1210", event, track) for event, track in zip(
            btlb()["events"], [(3, 1), (3, 1), (3, 2), (6, 1)])]
        carried = [ledger.row(identity, "stage.op", "unread", reason="carried") for identity in identities]
        controller = {"argument": [18, 18], "paletteRule": {"centre": 18, "slot": 2}, "commandedSelectorCues": [1],
                      "activations": 1}
        stand_ins = [{"slot": 1, "chara": 21, "member": 204, "source": "Kazuno Sarah (SIFAC c21)",
                      "standIn": "Asaka Karin (SIFAS 204)", "rule": "STAND_IN_RULE"}]
        rows = unit_rows.apply(carried, song="1210", btlb=btlb(), cues=unit_cues(), stage="st101",
                               controller=controller, stand_ins=stand_ins)
        by = {entry["record"]: entry for entry in rows}
        self.assertEqual([by[identity]["state"] for identity in identities],
                         ["approximated", "dropped", "deferred", "unread"])  # op 50 keeps its carried row
        self.assertIn("material take 101_colorLine_01 left out", by[identities[0]]["reason"])
        self.assertIn("1 kind-2 activation(s)", by[identities[0]]["reason"])
        self.assertEqual(by[identities[2]]["target"]["outcome"], "branch_not_selected")
        self.assertIn("success latch", by[identities[2]]["adapter"])
        gaps = {record.rsplit("/", 1)[-1]: entry["state"] for record, entry in by.items() if "/stage/unit/" in record}
        self.assertEqual(gaps, {"lasers": "deferred", "subAnimations": "deferred", "colourWrites": "deferred",
                                "takeRate": "approximated", "101_colorLine_01": "deferred"})
        self.assertEqual(by["song:1210/stage/controllerPalette"]["state"], "approximated")
        self.assertEqual(by["song:1210/slot1/member"]["target"], {"slot": 1, "chara": 21, "member": 204})
        findings, _ = ledger.gate(identities, rows)
        self.assertEqual(findings, [])
        self.assertEqual(len(rows), len(by))  # one row per record

    def test_an_op299_stage_keeps_its_rows_and_adds_no_unit_rows(self):
        carried = [ledger.row("song:0580/x", "stage.op299", "converted")]
        self.assertEqual(unit_rows.apply(carried, song="0580", btlb=btlb(), cues={"events": []}, stage="st011"),
                         carried)

    def test_an_event_without_activation_or_command_stays_unread(self):
        cues = unit_cues()
        cues["stageLedger"]["ledger"]["commands"] = []
        rows = unit_rows.unit_event_rows("1210", btlb()["events"], btlb()["tracks"], cues, "st101")
        self.assertEqual(sorted(entry["state"] for entry in rows.values()), ["approximated", "unread", "unread"])


if __name__ == "__main__":
    unittest.main()
