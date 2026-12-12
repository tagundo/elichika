"""Stage library ledger of a SIFAC unit stage (st101-st112: the stages Aqours / Saint Snow songs drive with op 201-212).

port_song P12 reads a stage library ledger (sifac_port_rows.stage_library_rows / stage_event_rows): one record per
source record of the stage PAC (GMK, EFX, BMA, LSB, LGT, MAD), the layers this pipeline replaces, and the stage BTLB
events of the song the ledger was generated from. The st011 ledger came from the Daring stage-swap generator, which
compiles op 299 cues; it cannot read a unit stage. This generator builds the same record shape
("daring-stage-swap-ledger/1" keys and statuses: realized, realized-partly, dropped, missing) for a unit stage from:

- the stage PAC (ModTools readers: gimmick_data.gmk unit cues, laser_data.lsb, light_data.lgt, the motion archive);
- one song's stage BTLB (ModTools read_timeline: event index = file order, as compile_unit_cues' sourceCueOrder);
- that song's compose report (sifac_stage_compose.py: the prepare_stage receipt and the cue table with stageLedger
  kind 'unit', whose activations and command ledger judge every op 2xx event);
- a decisions file (data/sifac_stage_ledger_decisions_<stage>.json): the status, gaps and reason of every record
  class. A record no decision classifies is listed in 'unclassified' and the CLI exits 1, so nothing is silent.

The status of a stage-level record does not depend on the song (a song differs only by which records it commands,
which its own P12 unit rows judge, sifac_port_unit_rows).

    python sifac_stage_unit_ledger.py --stage-pac st101.pac --btlb scene_stage_1210_00.btlb \
        --report WORK/p1/compose/report.json --decisions data/sifac_stage_ledger_decisions_st101.json \
        --song 1210 --out ledger.json
"""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

SCHEMA = "daring-stage-swap-ledger/1"
GENERATOR = "sifac-unit-stage-ledger/1"
UNIT_OPCODES = frozenset(range(201, 213))
_TAKE_SUFFIX = re.compile(r"_?\d{2}")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def _record(key, decision, values, **extra):
    """A ledger record from a decision {"status", "gaps", "reason"} with its reason formatted by ``values``."""
    return {"key": key, **extra, "status": decision["status"], "reason": decision["reason"].format(**values),
            "gaps": list(decision["gaps"])}


def take_records(entry, cues):
    """The GMK records whose clip names the motion entry ``entry`` (a name without .bmarc): the clip itself, or the
    clip plus a two-digit take number ('101_laser_04_' -> '101_laser_04_01', '101_starglow' -> '101_starglow_01')."""
    found = []
    for cue in cues:
        clip = cue.get("clip")
        if clip and (entry == clip or entry.startswith(clip) and _TAKE_SUFFIX.fullmatch(entry[len(clip):])):
            found.append(cue)
    return found


def _addressable(cue):
    return cue["unitFields"]["unitType"] >= 0


def btlb_records(tracks, report, decisions, *, source):
    """One record per event of the song's stage BTLB (ModTools read_timeline tracks)."""
    cues = report["cues"]
    ledger = cues["stageLedger"]
    activations = {}
    for event in cues["events"]:
        if "sourceCueOrder" in event:
            activations.setdefault(event["sourceCueOrder"][0], []).append(event)
    commands = {}
    for command in ledger["ledger"]["commands"]:
        commands.setdefault(command["event"], []).append(command)
    records, unclassified = [], []
    for track in tracks:
        where = [track["kind"], track["id"]]
        for event in track["events"]:
            op, index = event["opcode"], event["index"]
            key = f"btlb/stage/t{where[0]}.{where[1]}/ev{index}"
            base = {"source": source, "track": where, "eventIndex": index, "opcode": op,
                    "sourceFrame": event["sourceFrame"], "sourceDuration": event["sourceDuration"],
                    "payloadHex": event["payload"]}
            values = {"opcode": op, "track": tuple(where)}
            if op in UNIT_OPCODES:
                played = activations.get(index, [])
                if played:
                    kinds = Counter(item["sourceCueKind"] for item in played)
                    other = {kind: n for kind, n in kinds.items() if kind != 1}
                    missing = "; ".join(f"{n} kind-{kind}" for kind, n in sorted(other.items())) or "none"
                    name = "kind1" if kinds.get(1) else "other"
                    decision = decisions["unitActivations"][name]
                    gaps = sorted(set(decision["gaps"]) | {gap for kind in other for gap in _KIND_GAPS.get(kind, ())})
                    records.append({**_record(key, decision, {**values, "activations": kinds.get(1, len(played)),
                                                              "other": missing, "kinds": sorted(kinds),
                                                              "missing": missing}, **base,
                                              decoded={"activations": len(played),
                                                       "kinds": {str(k): n for k, n in sorted(kinds.items())},
                                                       "cues": sorted({item["cue.id"] for item in played})}),
                                    "gaps": gaps})
                    continue
                found = commands.get(index)
                decision = decisions["unitOutcomes"].get(found[0]["outcome"]) if found else None
                if decision is None:
                    unclassified.append({"key": key, "why": "op 2xx event with neither an activation nor a known "
                                                            f"ledger outcome ({found and found[0]['outcome']})"})
                    continue
                records.append(_record(key, decision, {**values, "unitType": found[0]["unitType"]}, **base,
                                       decoded={"outcome": found[0]["outcome"], "unitType": found[0]["unitType"]}))
                continue
            decision = decisions["opcodes"].get(str(op))
            if decision is None:
                unclassified.append({"key": key, "why": f"op {op} has no decision"})
                continue
            records.append(_record(key, decision, values, **base))
    return records, unclassified


_KIND_GAPS = {2: ("U-LASER", "U-COLOUR"), 3: ("U-KIND3", "U-COLOUR"), 4: ("U-EFX",), 6: ("U-EFX",)}


def gmk_records(cues, decisions):
    records, unclassified = [], []
    for ordinal, cue in enumerate(cues):
        fields = cue["unitFields"]
        key = f"gmk/{ordinal:02d}:{cue['name']}"
        values = {"name": cue["name"], "kind": cue["kind"], "unitType": fields["unitType"],
                  "loopMode": cue["loopMode"], "clip": cue.get("clip"), "attachment": cue.get("attachment"),
                  "colourCode": fields["colourCode"], "laserPreset": fields["laserPreset"], "efxId": fields["efxId"]}
        if not _addressable(cue):
            name = "noUnitType"
        elif cue["kind"] == 1:
            name = "kind1LoopMode2" if cue["loopMode"] == 2 else "kind1"
        else:
            name = f"kind{cue['kind']}"
        decision = decisions["gmk"].get(name)
        if decision is None:
            unclassified.append({"key": key, "why": f"GMK record class {name} has no decision"})
            continue
        records.append(_record(key, decision, values, source="gimmick_data.gmk", ordinal=ordinal, decoded=cue))
    return records, unclassified


def efx_records(cues, decisions):
    by_efx = {}
    for ordinal, cue in enumerate(cues):
        if cue["unitFields"]["efxId"]:
            by_efx.setdefault(cue["unitFields"]["efxId"], []).append((ordinal, cue))
    records = []
    for efx, named in sorted(by_efx.items()):
        names = ", ".join(f"gmk/{ordinal:02d}:{cue['name']}" for ordinal, cue in named)
        decision = decisions["efx"]["played" if any(_addressable(cue) for _, cue in named) else "unplayed"]
        records.append(_record(f"efx/ef_{efx:03d}", decision, {"efx": efx, "records": names},
                               source="gimmick_data.gmk", efx=efx, referencedBy=[f"gmk/{o:02d}:{c['name']}"
                                                                                 for o, c in named]))
    return records, []


def bma_records(entries, cues, decisions, *, played_takes):
    records, unclassified = [], []
    for name in entries:
        stem = name[:-len(".bmarc")] if name.endswith(".bmarc") else name
        named = take_records(stem, cues)
        addressed = [cue for cue in named if _addressable(cue)]
        kinds = {cue["kind"] for cue in addressed}
        if not named:
            klass = "unnamed"
        elif not addressed:
            klass = "unaddressed"
        elif 1 in kinds and any(cue["loopMode"] != 2 for cue in addressed if cue["kind"] == 1):
            klass = "played"
        elif 1 in kinds:
            klass = "loopMode2"
        elif 2 in kinds:
            klass = "laser"
        elif 3 in kinds:
            klass = "kind3"
        else:
            unclassified.append({"key": f"bma/{name}", "why": f"take of record kinds {sorted(kinds)}"})
            continue
        if stem in played_takes and klass != "played":
            unclassified.append({"key": f"bma/{name}", "why": f"the song plays it, but its class is {klass}"})
            continue
        records.append(_record(f"bma/{name}", decisions["bma"][klass],
                               {"records": ", ".join(cue["name"] for cue in named) or "-"}, source="motion.pac",
                               decoded={"take": stem, "records": [cue["id"] for cue in named],
                                        "playedBySong": stem in played_takes}))
    return records, unclassified


def lsb_records(lasers, decisions):
    return [_record(f"lsb/{row['index']}", decisions["lsb"], {"index": row["index"]}, source="laser_data.lsb",
                    words=row["words"]) for row in lasers["records"]], []


def lgt_records(lights, receipt, report, decisions):
    records, unclassified = [], []
    rules = decisions["lgt"]
    for row in lights["records"]:
        light = row["light"]
        group = {1: "group1", 2: "group2"}.get(light["groupMask"])
        if group is None:
            unclassified.append({"key": f"lgt/light{row['index']}", "why": f"group mask {light['groupMask']}"})
            continue
        records.append(_record(f"lgt/light{row['index']}", rules[group],
                               {"kind": light["kind"], "sourceStageLights": receipt.get("sourceStageLights")},
                               source="light_data.lgt", decoded=light))
    sections = lights["sections"]
    fog = sections["fogData"]
    unrealized = (receipt.get("sourceFog") or {}).get("unrealized") or {}
    records.append(_record("lgt/fogData", rules["fogData"],
                           {"near": fog["near"], "far": fog["far"], "intensity": fog["intensity"],
                            "unrealized": "; ".join(f"{k}: {v}" for k, v in sorted(unrealized.items()))
                            or "every fogged material realized"},
                           source="light_data.lgt", decoded=fog))
    correction = sections["colorCorrectionData"]
    identity = all(value == 1.0 for value in correction["values"]) or not correction["enabled"]
    records.append(_record("lgt/colorCorrectionData",
                           rules["colorCorrectionData" if identity else "colorCorrectionActive"],
                           {"values": correction["values"], "enabled": correction["enabled"]},
                           source="light_data.lgt", decoded=correction))
    diffusion = report.get("diffusion") or {}
    if diffusion.get("applied"):
        records.append(_record("lgt/diffusionData", rules["diffusionData"], {"lgt": diffusion.get("lgtSha256", "")[:8]},
                               source="light_data.lgt", decoded=sections["diffusionData"]))
    else:
        unclassified.append({"key": "lgt/diffusionData", "why": "the compose report has no applied diffusion"})
    dof = sections["dofData"]
    records.append(_record("lgt/dofData", rules["dofData"], dof, source="light_data.lgt", decoded=dof))
    return records, unclassified


def mad_records(receipt, decisions):
    records, unclassified = [], []
    rules = decisions["mad"]
    for name, row in sorted(receipt["sourceRenderStates"]["materials"].items()):
        realization = row.get("realization")
        if realization in ("emission", "emissionCutout"):
            klass = "emissionNoted" if row.get("notes") else "emission"
        elif realization in ("unresolved", "absent"):
            klass = realization
        else:
            unclassified.append({"key": f"mad/{name}", "why": f"realization {realization!r}"})
            continue
        values = {"realization": realization, "queue": row.get("queue"), "blendPreset": row.get("blendPreset"),
                  "notes": " | ".join(row.get("notes") or ()), "reasons": "; ".join(row.get("reasons") or ())}
        records.append(_record(f"mad/{name}", rules[klass], values, source="model.pac MAD",
                               decoded={k: row[k] for k in ("list", "programLess", "blendPreset", "queue", "lit",
                                                            "realization") if k in row}))
    return records, unclassified


def build_ledger(*, stage, song, cues, lasers, lights, motion_entries, tracks, report, decisions, identities,
                 btlb_name):
    """The ledger document and its unclassified list (see the module docstring)."""
    if decisions.get("stage") != stage:
        raise ValueError(f"The decisions are for {decisions.get('stage')}, not {stage}.")
    if (report["cues"].get("stageLedger") or {}).get("kind") != "unit":
        raise ValueError("The compose report is not a unit stage cue table (cues.stageLedger kind 'unit').")
    receipt = report["prepareStage"]
    played_takes = {event["animationTake"] for event in report["cues"]["events"] if "animationTake" in event}
    records, unclassified = [], []
    for part, found in (
            btlb_records(tracks, report, decisions, source=btlb_name),
            gmk_records(cues, decisions),
            efx_records(cues, decisions),
            bma_records(motion_entries, cues, decisions, played_takes=played_takes),
            lsb_records(lasers, decisions),
            lgt_records(lights, receipt, report, decisions),
            mad_records(receipt, decisions)):
        records += part
        unclassified += found
    for key, decision in decisions["records"].items():
        records.append(_record(key, decision, {}, source="decisions"))
    keys = Counter(record["key"] for record in records)
    duplicates = sorted(key for key, n in keys.items() if n > 1)
    if duplicates:
        raise ValueError(f"duplicate ledger keys: {duplicates[:5]}")
    effects = {item["effect"] for item in receipt.get("sourceEffectPlan", {}).get("effectsRequiringAnAdapter", ())}
    missing_effects = {record["decoded"]["name"] for record in records
                       if record["key"].startswith("gmk/") and "U-EFX" in record["gaps"]}
    summary = {}
    for record in records:
        prefix = record["key"].split("/", 1)[0]
        summary.setdefault(prefix, Counter())[record["status"]] += 1
    used_gaps = sorted({gap for record in records for gap in record["gaps"]})
    unknown_gaps = [gap for gap in used_gaps if gap not in decisions["gaps"]]
    if unknown_gaps:
        raise ValueError(f"records name gaps the decisions do not define: {unknown_gaps}")
    return {
        "schema": SCHEMA, "generator": GENERATOR, "stage": stage, "song": song, "build": "bulk unit stage",
        "identities": identities,
        "conventions": {"statuses": ["realized", "realized-partly", "dropped", "missing"],
                        "eventIndex": "ModTools read_timeline event index (file order) = compile_unit_cues "
                                      "sourceCueOrder[0]",
                        "songLevel": "the btlb records are the source song's; every port judges its own op 2xx "
                                     "events in P12 (sifac_port_unit_rows)"},
        "gaps": {gap: {"state": "open", "text": decisions["gaps"][gap]} for gap in used_gaps},
        "summary": {prefix: dict(sorted(counts.items())) for prefix, counts in sorted(summary.items())},
        "totals": dict(sorted(Counter(record["status"] for record in records).items())),
        "crossChecks": {
            "effectsRequiringAnAdapter": {"receipt": sorted(effects), "missingInLedger": sorted(effects - missing_effects),
                                          "match": effects <= missing_effects},
            "playedTakes": sorted(played_takes),
            "activations": report["cues"]["stageLedger"]["activations"],
            "ledgerCommands": len(report["cues"]["stageLedger"]["ledger"]["commands"]),
        },
        "unclassified": unclassified,
        "records": records,
    }, unclassified


def read_stage(pac):
    """(cues, lasers, lights, motion entry names, data.pac file sha256s) of a SIFAC stage PAC (ModTools readers)."""
    from webtools.core import sifac_stage_lighting, sifac_stage_source, sifac_stage_unit_program

    raw, _ = sifac_stage_source._read_pac(Path(pac), None)
    native = sifac_stage_source.decoder_modules()[0]
    controls = sifac_stage_source._arc(sifac_stage_source._arc(raw, native)["data.pac"], native)
    cues = sifac_stage_unit_program.unit_cues(controls["gimmick_data.gmk"])
    lasers = sifac_stage_lighting.parse_stage_laser_data(controls["laser_data.lsb"])
    lights = sifac_stage_lighting.parse_stage_light_data(controls["light_data.lgt"])
    entries = [row["name"] for row in sifac_stage_source.read_motion_entries(Path(pac))]
    return cues, lasers, lights, entries, {name: sha256(data) for name, data in sorted(controls.items())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--stage-pac", required=True, type=Path)
    parser.add_argument("--btlb", required=True, type=Path, help="the song's stage BTLB")
    parser.add_argument("--report", required=True, type=Path, help="the song's compose report.json")
    parser.add_argument("--decisions", required=True, type=Path)
    parser.add_argument("--song", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    from webtools.core.sifac_stage_timeline import read_timeline

    cues, lasers, lights, entries, data_pac = read_stage(args.stage_pac)
    btlb = args.btlb.read_bytes()
    report_bytes = args.report.read_bytes()
    report = json.loads(report_bytes)
    decisions_bytes = args.decisions.read_bytes()
    identities = {"stagePac": sha256(args.stage_pac.read_bytes()), "dataPac": data_pac, "btlb": sha256(btlb),
                  "report": sha256(report_bytes), "decisions": sha256(decisions_bytes)}
    stage_sha = (report.get("inputs") or {}).get("stagePac", {}).get("sha256")
    if stage_sha != identities["stagePac"]:
        raise SystemExit(f"The compose report was made on another stage PAC ({stage_sha}).")
    document, unclassified = build_ledger(
        stage=args.stage_pac.stem, song=args.song, cues=cues, lasers=lasers, lights=lights, motion_entries=entries,
        tracks=read_timeline(btlb), report=report, decisions=json.loads(decisions_bytes), identities=identities,
        btlb_name=args.btlb.name)
    args.out.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({"out": str(args.out), "sha256": sha256(args.out.read_bytes()), "records": len(document["records"]),
                      "totals": document["totals"], "summary": document["summary"],
                      "unclassified": len(unclassified)}, indent=1))
    return 1 if unclassified else 0


if __name__ == "__main__":
    sys.exit(main())
