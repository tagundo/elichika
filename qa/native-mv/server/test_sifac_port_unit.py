"""The unit stage route of port_song (Aqours / Saint Snow songs on st101): the P0 unit compile check, the P1
controller palette reads by commanded colour code, the P12 unit rows (sifac_port_unit_rows) and the unit stage ledger
generator (sifac_stage_unit_ledger). Synthetic data only."""

from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import port_song
import sifac_port_ledger as ledger
import sifac_port_unit_rows as unit_rows
import sifac_stage_unit_ledger as unit_ledger

HERE = Path(__file__).resolve().parent
DECISIONS = HERE / "data/sifac_stage_ledger_decisions_st101.json"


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

    def test_the_engine_rules_judge_the_latch_and_list_the_engine_gaps(self):
        """stage_static.UNIT_ENGINE_RULE: the success latch outcomes are dropped (the original plays nothing for
        them), and the engine gap rows replace the 1x / kind-3 / sub-animation rows."""
        identities = [unit_rows._identity("1210", event, track) for event, track in zip(
            btlb()["events"], [(3, 1), (3, 1), (3, 2), (6, 1)])]
        carried = [ledger.row(identity, "stage.op", "unread", reason="carried") for identity in identities]
        cues = unit_cues()
        cues["stageLedger"]["options"] = {"rate": "engine_double", "track": "success_latch_on", "latch_frame": 150}
        commands = cues["stageLedger"]["ledger"]["commands"]
        commands[0]["outcome"], commands[1]["outcome"] = "skipped_after_latch", "branch_before_latch"
        cues["events"] = [unit_event(1, mode=1, code=1, order=(0, 0), take="101_colorLine_01"),
                          {**unit_event(28, kind=3, order=(0, 15)), "kind3Clip": "fade",
                           "takeNotPlayed": {"take": "101_spot", "reason": "kind3_anmt_fade_clip"}},
                          {**unit_event(29, kind=3, order=(0, 16), take="101_spotside"), "kind3Clip": "run_then_fade",
                           "subAnimationTake": "101_spot01"},
                          {**unit_event(30, order=(0, 17)), "takeNotPlayed": {"take": "101_five_01",
                                                                              "reason": "engine_speed_0"}}]
        rows = unit_rows.apply(carried, song="1210", btlb=btlb(), cues=cues, stage="st101")
        by = {entry["record"]: entry for entry in rows}
        self.assertEqual([by[identity]["state"] for identity in identities[1:3]], ["dropped", "dropped"])
        self.assertIn("at or after the success latch frame", by[identities[1]]["reason"])
        self.assertIn("before the success latch frame", by[identities[2]]["reason"])
        self.assertIn("engine 2x rate", by[identities[0]]["reason"])
        gaps = {record.rsplit("/", 1)[-1]: entry for record, entry in by.items() if "/stage/unit/" in record}
        self.assertEqual({name: entry["state"] for name, entry in gaps.items()},
                         {"lasers": "deferred", "colourWrites": "deferred", "engineClock": "approximated",
                          "kind3Fade": "deferred", "subAnimationTakes": "deferred", "speedZero": "approximated",
                          "101_colorLine_01": "deferred"})
        self.assertEqual(gaps["kind3Fade"]["target"], {"count": 2, "played": 1, "notPlayed": 1})
        self.assertEqual(gaps["engineClock"]["target"], {"count": 2})
        findings, _ = ledger.gate(identities, rows)
        self.assertEqual(findings, [])

    def test_an_op299_stage_keeps_its_rows_and_adds_no_unit_rows(self):
        carried = [ledger.row("song:0580/x", "stage.op299", "converted")]
        self.assertEqual(unit_rows.apply(carried, song="0580", btlb=btlb(), cues={"events": []}, stage="st011"),
                         carried)

    def test_an_event_without_activation_or_command_stays_unread(self):
        cues = unit_cues()
        cues["stageLedger"]["ledger"]["commands"] = []
        rows = unit_rows.unit_event_rows("1210", btlb()["events"], btlb()["tracks"], cues, "st101")
        self.assertEqual(sorted(entry["state"] for entry in rows.values()), ["approximated", "unread", "unread"])


def gimmick(record_id, name, kind, unit_type, *, clip=None, loop_mode=1, efx=0, attachment=None):
    return {"id": record_id, "name": name, "kind": kind, "clip": clip, "attachment": attachment, "loopMode": loop_mode,
            "unknownIds": [0, -1, unit_type], "materialPalette": {"selectorMode": 1, "applyMode": 2},
            "unitFields": {"unitType": unit_type, "colourCode": 1, "laserPreset": 2 if kind == 2 else -1,
                           "efxId": efx}}


def compose_report():
    material = {"realization": "emission", "queue": 2000, "blendPreset": 1, "notes": []}
    return {
        "cues": {"stageLedger": {"kind": "unit", "activations": 2, "ledger": {"commands": [
            {"event": 1, "track": [3, 1], "opcode": 212, "frame": 100, "unitType": 27, "outcome": "no_stage_target"},
            {"event": 2, "track": [3, 2], "opcode": 201, "frame": 200, "unitType": 5,
             "outcome": "branch_not_selected"}]}},
                 "events": [unit_event(1, mode=1, order=(0, 0), take="101_kaidan_01"),
                            unit_event(15, kind=2, order=(0, 1))]},
        "diffusion": {"applied": True, "lgtSha256": "0123456789"},
        "prepareStage": {
            "sourceStageLights": 1, "sourceFog": {"unrealized": {}},
            "sourceEffectPlan": {"effectsRequiringAnAdapter": [{"kind": 4, "effect": "fireFlower01", "triggers": 1}]},
            "sourceRenderStates": {"materials": {
                "a_mt": material, "b_mt": {**material, "notes": ["unlit"]},
                "c_mt": {**material, "realization": "unresolved", "reasons": ["blend"]},
                "d_mt": {**material, "realization": "absent", "reasons": ["no draw"]}}}}}


def stage_inputs():
    cues = [gimmick(1, "kaidan_color", 1, 6, clip="101_kaidan_01", loop_mode=3),
            gimmick(2, "five_02", 1, -1, clip="101_five_02"),
            gimmick(4, "Starglow01", 1, 0, clip="101_starglow", loop_mode=2),
            gimmick(15, "laserbeam_01", 2, 19, clip="101_laser_04_", attachment="locate"),
            gimmick(16, "spot", 3, 25, clip="101_spotlight_03_"),
            gimmick(47, "fireFlower01", 4, 12, efx=5), gimmick(48, "fireFlowerSkill", 4, -1, efx=5),
            gimmick(59, "logo", 6, -1, efx=188)]
    lights = {"records": [
        {"index": 0, "light": {"kind": "ambient", "groupMask": 1}},
        {"index": 1, "light": {"kind": "directional", "groupMask": 2}}],
        "sections": {"fogData": {"near": 1000.0, "far": 2000.0, "intensity": 0.5},
                     "colorCorrectionData": {"values": [1.0] * 5, "enabled": False},
                     "diffusionData": {"words": [1]},
                     "dofData": {"farStart": 15.0, "farEnd": 60.0, "farRate": 1.0}}}
    tracks = [{"index": 0, "kind": 3, "id": 1, "events": [
        {"index": 0, "opcode": 201, "sourceFrame": 0, "sourceDuration": 10, "payload": "00"},
        {"index": 1, "opcode": 212, "sourceFrame": 100, "sourceDuration": 10, "payload": "01"}]},
              {"index": 1, "kind": 3, "id": 2, "events": [
                  {"index": 2, "opcode": 201, "sourceFrame": 200, "sourceDuration": 10, "payload": "02"}]},
              {"index": 2, "kind": 16, "id": 1, "events": [
                  {"index": 3, "opcode": 70, "sourceFrame": 508, "sourceDuration": 812, "payload": "ffff0000"}]}]
    entries = ["101_kaidan_01.bmarc", "101_five_02.bmarc", "101_starglow_01.bmarc", "101_laser_04_01.bmarc",
               "101_laser_04_02.bmarc", "101_spotlight_03_04.bmarc", "101_other.bmarc"]
    return {"cues": cues, "lasers": {"records": [{"index": 0, "words": [1]}]}, "lights": lights,
            "motion_entries": entries, "tracks": tracks}


class UnitStageLedger(unittest.TestCase):
    """sifac_stage_unit_ledger.build_ledger with the committed st101 decisions."""

    def build(self, **changes):
        inputs = {**stage_inputs(), **changes}
        return unit_ledger.build_ledger(stage="st101", song="1210", report=compose_report(),
                                        decisions=json.loads(DECISIONS.read_text()), identities={},
                                        btlb_name="scene_stage_1210_00.btlb", **inputs)

    def test_every_record_is_classified(self):
        document, unclassified = self.build()
        self.assertEqual(unclassified, [])
        status = {record["key"]: record["status"] for record in document["records"]}
        self.assertEqual({key: value for key, value in status.items() if key.startswith(("btlb/", "gmk/", "bma/"))}, {
            "btlb/stage/t3.1/ev0": "realized-partly", "btlb/stage/t3.1/ev1": "dropped",
            "btlb/stage/t3.2/ev2": "missing", "btlb/stage/t16.1/ev3": "missing",
            "gmk/00:kaidan_color": "realized-partly", "gmk/01:five_02": "dropped", "gmk/02:Starglow01": "missing",
            "gmk/03:laserbeam_01": "missing", "gmk/04:spot": "missing", "gmk/05:fireFlower01": "missing",
            "gmk/06:fireFlowerSkill": "dropped", "gmk/07:logo": "dropped",
            "bma/101_kaidan_01.bmarc": "realized-partly", "bma/101_five_02.bmarc": "dropped",
            "bma/101_starglow_01.bmarc": "missing", "bma/101_laser_04_01.bmarc": "missing",
            "bma/101_laser_04_02.bmarc": "missing", "bma/101_spotlight_03_04.bmarc": "missing",
            "bma/101_other.bmarc": "dropped"})
        self.assertEqual((status["efx/ef_005"], status["efx/ef_188"]), ("missing", "dropped"))
        self.assertEqual([status[f"mad/{name}"] for name in ("a_mt", "b_mt", "c_mt", "d_mt")],
                         ["realized", "realized-partly", "realized-partly", "dropped"])
        self.assertEqual([status[f"lgt/{name}"] for name in ("light0", "light1", "fogData", "colorCorrectionData",
                                                             "diffusionData", "dofData")],
                         ["realized", "realized", "realized", "realized", "realized", "missing"])
        self.assertEqual((status["lsb/0"], status["layer/R9-performer-carrier"], status["check/device-unit-stage"]),
                         ("missing", "realized", "missing"))
        self.assertTrue(document["crossChecks"]["effectsRequiringAnAdapter"]["match"])
        self.assertEqual(set(document["gaps"]), {gap for record in document["records"] for gap in record["gaps"]})
        laser = next(record for record in document["records"] if record["key"] == "btlb/stage/t3.1/ev0")
        self.assertIn("U-LASER", laser["gaps"])  # its kind-2 activation is not realized

    def test_p12_reads_it(self):
        """sifac_port_rows: the library rows of every non-btlb record and one uniform carried state per (op, track)
        for the ops the unit rows do not replace."""
        import sifac_port_rows as rows

        document, _ = self.build()
        library = rows.stage_library_rows("st101", document, "0" * 64)
        self.assertEqual(len(library), sum(not record["key"].startswith("btlb/") for record in document["records"]))
        self.assertEqual(rows._carried(document)[(70, (16, 1), None)], {("missing", document["records"][3]["reason"])})

    def test_an_unknown_record_class_is_unclassified(self):
        tracks = stage_inputs()["tracks"]
        tracks[2]["events"][0]["opcode"] = 71
        lights = stage_inputs()["lights"]
        lights["records"][0]["light"]["groupMask"] = 4
        _, unclassified = self.build(tracks=tracks, lights=lights)
        self.assertEqual([row["key"] for row in unclassified], ["btlb/stage/t16.1/ev3", "lgt/light0"])

    def test_a_played_take_must_be_realized(self):
        report = compose_report()
        report["cues"]["events"].append(unit_event(16, kind=3, order=(0, 2), take="101_spotlight_03_04"))
        _, unclassified = unit_ledger.build_ledger(
            stage="st101", song="1210", report=report, decisions=json.loads(DECISIONS.read_text()), identities={},
            btlb_name="b", **stage_inputs())
        self.assertEqual([row["key"] for row in unclassified], ["bma/101_spotlight_03_04.bmarc"])

    def test_the_decisions_must_be_for_the_stage(self):
        with self.assertRaisesRegex(ValueError, "decisions are for st101, not st102"):
            unit_ledger.build_ledger(stage="st102", song="1210", report=compose_report(),
                                     decisions=json.loads(DECISIONS.read_text()), identities={}, btlb_name="b",
                                     **stage_inputs())


if __name__ == "__main__":
    unittest.main()
