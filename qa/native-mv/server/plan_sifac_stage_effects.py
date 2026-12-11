"""Inspect SIFAC song effect references before building a native stage."""

import argparse
from collections import Counter
import json
from pathlib import Path


def describe_effects(timeline, lanes):
    """The effect plan of a song. An op 299 command counts as resolved on the stage cue track its lane activation came
    from: (3, 1), or with compile_cues' success ending (ENDING_RULE) the (3, 2) commands from the switch frame on
    (``values.sourceTrack``); every other command is listed under ``commandsOutsideResolvedGroups``."""
    from webtools.core.sifac_stage_timeline import read_timeline

    events = [event for lane in lanes for event in lane["events"]]
    resolved = {(tuple(event["values"].get("sourceTrack", (3, 1))), event["values"]["sourceCueOrder"][0])
                for event in events}
    kinds = Counter(event["stageSourceCue"]["kind"] for event in events)
    known = {1: "animation", 2: "laser", 3: "spotlight"}
    manual = Counter((event["stageSourceCue"]["kind"], event["stageSourceCue"]["name"])
                     for event in events if event["stageSourceCue"]["kind"] not in known)
    other = []
    for track in read_timeline(timeline):
        source = track["kind"], track["id"]
        counts = Counter(event["opcode"] for event in track["events"]
                         if not (event["opcode"] == 299 and (source, event["index"]) in resolved))
        if counts:
            other.append({"trackKind": track["kind"], "trackId": track["id"], "opcodes": dict(sorted(counts.items()))})
    return {"resolvedGroupCommands": len(resolved), "resolvedCueKinds": {
                name: kinds[kind] for kind, name in known.items() if kinds[kind]},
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
