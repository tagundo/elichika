"""Per-check result of one batch job (result.json inside the sealed evidence) and the owner's table of all jobs.

  write --job KEY --step-outcome success|failure [--verifier result.json] [--watch same-member-result.json]
        [--aliases aliases.json] --out batch-result.json
  table DIR...      print one row per (check, job) from decrypted batch-result.json files (owner side)

Statuses: PASS (an automated gate passed), RECORDED (the evidence for owner review was captured: frames at the
check's cues, lighting materials), FAIL, SKIPPED (the check's hook is deferred in batch.json). A job passes only
when none of its checks is FAIL. The check list of a job is the committed table in batch_lanes.py.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch_lanes  # noqa: E402

SCHEMA = "elichika.batch-check-result/1"


def _read(path):
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _aliases_pass(aliases_text):
    rows = [json.loads(line) for line in (aliases_text or "").splitlines() if line.strip()]
    return bool(rows) and all(row.get("pass") is True for row in rows)


def decide(job, step_ok, pins, verifier=None, watch=None, aliases_text=None):
    spec = batch_lanes.JOBS[job]
    rows = []
    for check in spec["checks"]:
        hook = pins["checks"][check]["hook"]
        if hook != "ready":
            rows.append({"checkId": check, "status": "SKIPPED", "evidence": f"hook {hook} (deferred)"})
            continue
        status, evidence = "FAIL", "the job step failed"
        if spec["route"] == "O":
            ok = step_ok and (verifier or {}).get("status") == f"PASS_SIGNED_NODESCALE_{spec['profile']}"
            cues = [row for row in ((verifier or {}).get("batch") or {}).get("stageCues", ()) if row["check"] == check]
            read = (verifier or {}).get("stageSamples") or {}
            if check in ("C1", "C2", "C9", "C7"):
                status, evidence = ("PASS", "node-scaling verifier PASS") if ok else ("FAIL", "verifier did not pass")
            elif ok and cues and all(f"{row['seconds']:.3f}" in read for row in cues if row["status"] == "read"):
                status, evidence = "RECORDED", f"frames at {[row['seconds'] for row in cues if row['status'] == 'read']}"
            elif ok and check == "C4":
                status, evidence = "RECORDED", "frames at the held cues (Original deck order is checked on route G)"
            elif ok and not cues:
                status, evidence = "FAIL", f"no stage cue serves {check} in profile {spec['profile']}"
        else:
            playing = step_ok and (watch or {}).get("outcome") == "LOADED_AND_PLAYING"
            if check in ("C10", "C11", "C7"):
                status, evidence = ("PASS", "LOADED_AND_PLAYING") if playing else ("FAIL", (watch or {}).get("outcome"))
            elif check == "C5":
                ok = playing and (spec["lanes"] == {} or _aliases_pass(aliases_text))
                status, evidence = ("PASS", "aliases asserted and MV Play passed") if ok else ("FAIL", "aliases/playback")
            elif check == "C4":
                ok = playing and (watch or {}).get("directorMatchesExpected") is True
                status, evidence = ("PASS", "director deck equals the catalog formation") if ok else ("FAIL", "deck")
            elif playing:
                status, evidence = "RECORDED", "playback evidence for owner review"
        rows.append({"checkId": check, "status": status, "evidence": evidence})
    return {"schema": SCHEMA, "job": job, "checks": rows,
            "pass": all(row["status"] != "FAIL" for row in rows)}


def table(paths):
    lines = []
    for path in paths:
        for file in sorted(Path(path).rglob("batch-result.json")) if Path(path).is_dir() else [Path(path)]:
            data = json.loads(file.read_text(encoding="utf-8"))
            for row in data["checks"]:
                lines.append((row["checkId"], data["job"], row["status"], row["evidence"]))
    order = {check: index for index, check in enumerate(sorted({line[0] for line in lines},
                                                               key=lambda c: (len(c.rstrip("abcdefu")), c)))}
    for line in sorted(lines, key=lambda line: (order[line[0]], line[1])):
        print("\t".join(str(part) for part in line))
    return 0 if all(line[2] != "FAIL" for line in lines) else 1


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    write = sub.add_parser("write")
    write.add_argument("--job", required=True, choices=sorted(batch_lanes.JOBS))
    write.add_argument("--step-outcome", required=True)
    write.add_argument("--verifier")
    write.add_argument("--watch")
    write.add_argument("--aliases")
    write.add_argument("--out", required=True, type=Path)
    show = sub.add_parser("table")
    show.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    if args.command == "table":
        return table(args.paths)
    aliases = Path(args.aliases).read_text(encoding="utf-8") if args.aliases and Path(args.aliases).is_file() else None
    result = decide(args.job, args.step_outcome == "success", batch_lanes.load_pins(), _read(args.verifier),
                    _read(args.watch), aliases)
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    for row in result["checks"]:
        print(f"{row['checkId']}\t{row['status']}")
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
