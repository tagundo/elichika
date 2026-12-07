"""Inspect SIFAC song effect references before building a native stage."""

import argparse
from collections import Counter
import json
from pathlib import Path


def describe_effects(timeline, lanes, *, resolved_assets=None):
    from webtools.core.sifac_stage_timeline import read_timeline

    events = [event for lane in lanes for event in lane["events"]]
    ordinary = {event["values"]["sourceCueOrder"][0] for event in events}
    known = {1: "animation", 2: "laser", 3: "spotlight"}
    counts, manual = Counter(), Counter()
    resolved_assets = resolved_assets or {}
    for event in events:
        cue = event["stageSourceCue"]
        adapter = resolved_assets.get(event["id"], known.get(cue["kind"]))
        if adapter is None:
            manual[cue["kind"], cue["name"]] += 1
        else:
            counts[adapter] += 1
    other = []
    for track in read_timeline(timeline):
        is_ordinary = track["kind"] == 3 and track["id"] == 1
        counts = Counter(event["opcode"] for event in track["events"]
                         if not (is_ordinary and event["opcode"] == 299 and event["index"] in ordinary))
        if counts:
            other.append({"trackKind": track["kind"], "trackId": track["id"], "opcodes": dict(sorted(counts.items()))})
    return {"resolvedGroupCommands": len(ordinary), "resolvedCueKinds": dict(counts),
            "effectsRequiringAnAdapter": [{"kind": kind, "effect": effect, "triggers": count}
                                          for (kind, effect), count in sorted(manual.items())],
            "commandsOutsideResolvedGroups": other}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stage-pac", "stage-timeline", "score"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--duration", type=float, required=True)
    args = parser.parse_args()

    from webtools.core import sifac_stage_program, sifac_stage_source

    timeline = args.stage_timeline.read_bytes()
    cues = sifac_stage_source.read_cues(args.stage_pac, expected_sha256=None)
    lead, tempos = sifac_stage_program.score_clock(args.score)
    lanes = sifac_stage_program.compile_cues(timeline, cues, audio_lead=lead, tempos=tempos,
                                             source_id="source-effect-plan", duration=args.duration)
    print(json.dumps(describe_effects(timeline, lanes), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
