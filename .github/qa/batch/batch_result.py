"""Per-check result of one batch job (result.json inside the sealed evidence) and the owner's table of all jobs.

  write --job KEY --step-outcome success|failure [--verifier result.json] [--watch same-member-result.json]
        [--aliases aliases.json] [--install install-pack.json] --out batch-result.json
  table DIR...      print one row per (check, job) from decrypted batch-result.json files (owner side)

Statuses:
- PASS: an automated gate passed.
- RECORDED: the evidence for owner review was captured (frames at the check's stage cues, lighting materials).
- FAIL: the gate or its evidence says no.
- INCONCLUSIVE: the data the gate needs was not recorded (for example no director deck comparison or no member-root
  snapshot while playing).
- SKIPPED: the check's hook is deferred in batch.json, or route G cannot observe the check (the GL watcher takes no
  frame at a stage cue; those frames are read on route O).
A job passes only when none of its checks is FAIL or INCONCLUSIVE. The check list of a job is the committed table in
batch_lanes.py.

Route G gates:
- C11 (same member in two slots): the run is LOADED_AND_PLAYING, the director's bound members equal the expected deck
  (directorMatchesExpected), the expected deck has one member/suit in two or more positions, and while playing each of
  those positions has its own member root with renderers (materialsPlaying).
- C4 (Susume centre): the director's bound members equal the expected deck, and the install receipt's formation has
  exactly one centre (is_center) at x_2d 0 with the other positions' x_2d symmetric about 0 and the same positions as
  the deck. Which side is +x_2d is left to the owner's review of the frames.
"""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch_lanes  # noqa: E402

SCHEMA = "elichika.batch-check-result/1"
NOT_PASSING = {"FAIL", "INCONCLUSIVE"}


def _read(path):
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _int(value):
    return int(value) if type(value) in (int, float) and float(value).is_integer() else None


def _number(value):
    return type(value) in (int, float)


def _aliases_pass(aliases_text):
    try:
        rows = [json.loads(line) for line in (aliases_text or "").splitlines() if line.strip()]
    except ValueError:
        return False
    return bool(rows) and all(isinstance(row, dict) and row.get("pass") is True for row in rows)


def _expected(watch):
    """The watcher's expected deck {"1": [member, suit], ...} with integer values, or None."""
    expected = watch.get("expectedDeck")
    if not isinstance(expected, dict) or not expected:
        return None
    out = {}
    for position, value in expected.items():
        if not (isinstance(position, str) and position.isascii() and position.isdigit()):
            return None
        if not isinstance(value, list) or len(value) != 2 or any(_int(part) is None for part in value):
            return None
        out[str(int(position))] = [_int(value[0]), _int(value[1])]
    return out


def same_member(watch):
    """C11 on a LOADED_AND_PLAYING run: (status, evidence)."""
    bound = watch.get("directorMatchesExpected")
    if bound is False:
        return "FAIL", "the director's bound members are not the expected deck (directorMatchesExpected false)"
    expected = _expected(watch)
    if bound is not True or expected is None:
        return "INCONCLUSIVE", "the watcher recorded no director deck comparison (directorMatchesExpected missing)"
    groups = {}
    for position, value in expected.items():
        groups.setdefault(tuple(value), []).append(position)
    positions = sorted((p for group in groups.values() if len(group) > 1 for p in group), key=int)
    if not positions:
        return "FAIL", f"the expected deck {expected} has no member/suit in two positions"
    snapshot = watch.get("materialsPlaying")
    members = snapshot.get("members") if isinstance(snapshot, dict) else None
    if not isinstance(members, list) or not members:
        return "INCONCLUSIVE", (f"the director bound positions {positions}, but no member-root snapshot was recorded "
                                "while playing (materialsPlaying)")
    roots = {}
    for position in positions:
        rows = [row for row in members if isinstance(row, dict) and _int(row.get("formationPosition")) == int(position)]
        if len(rows) != 1:
            return "FAIL", f"position {position} has {len(rows)} member roots while playing"
        row = rows[0]
        if row.get("error") or row.get("rootId") is None:
            return "INCONCLUSIVE", f"position {position}: its member root was not read ({str(row.get('error'))[:80]})"
        if [_int(row.get("memberId")), _int(row.get("suitId"))] != expected[position]:
            return "FAIL", (f"position {position} plays member {row.get('memberId')} suit {row.get('suitId')}, "
                            f"not {expected[position]}")
        if not (type(row.get("renderers")) is int and row["renderers"] > 0):
            return "FAIL", f"position {position} has no renderer under its member root while playing"
        roots[position] = json.dumps(row["rootId"], sort_keys=True)
    if len(set(roots.values())) != len(roots):
        return "FAIL", f"positions {positions} share one member root while playing"
    deck_ui = (watch.get("deckAtPlay") or {}).get("matchesExpected")
    pairs = sorted({tuple(expected[p]) for p in positions})
    return "PASS", (f"the director bound member/suit {pairs} in positions {positions}; {len(roots)} separate member "
                    f"roots with renderers while playing (deck cells at Play match: {deck_ui})")


def centre(watch, install):
    """C4 on a LOADED_AND_PLAYING run: (status, evidence) from the director deck and the install formation receipt."""
    bound = watch.get("directorMatchesExpected")
    if bound is False:
        return "FAIL", "the director's bound members are not the expected deck (directorMatchesExpected false)"
    expected = _expected(watch)
    if bound is not True or expected is None:
        return "INCONCLUSIVE", "the watcher recorded no director deck comparison (directorMatchesExpected missing)"
    rows = install.get("formation") if isinstance(install, dict) else None
    if not isinstance(rows, list) or not rows:
        return "INCONCLUSIVE", "no formation receipt (install-pack.json formation) was recorded"
    table = {}
    for row in rows:
        position = _int(row.get("position")) if isinstance(row, dict) else None
        if position is None or not _number(row.get("x_2d")) or row.get("is_center") not in (0, 1, True, False):
            return "INCONCLUSIVE", f"the formation receipt row {str(row)[:120]} is not readable"
        if str(position) in table:
            return "FAIL", f"the formation receipt repeats position {position}"
        table[str(position)] = row
    if set(table) != set(expected):
        return "FAIL", (f"the formation receipt positions {sorted(table, key=int)} are not the deck positions "
                        f"{sorted(expected, key=int)}")
    centres = [position for position, row in table.items() if row["is_center"] in (1, True)]
    if len(centres) != 1:
        return "FAIL", f"the formation receipt has {len(centres)} centre rows (is_center), not one"
    middle = table[centres[0]]
    if middle["x_2d"] != 0:
        return "FAIL", f"the centre position {centres[0]} is at x_2d {middle['x_2d']}, not 0"
    sides = sorted(row["x_2d"] for position, row in table.items() if position != centres[0])
    if sorted(-x for x in sides) != sides:
        return "FAIL", f"the side positions' x_2d {sides} are not symmetric about 0"
    return "PASS", (f"the director deck equals the expected deck; formation receipt: centre position {centres[0]} "
                    f"(member {middle.get('member_master_id')}) at x_2d 0, side x_2d {sides} symmetric; which side "
                    "is +x_2d is for owner review in the frames")


def not_observable(job, check, watch, profiles):
    """Route G: a stage check has no frame at its cues on the GL watcher."""
    song = (batch_lanes.SCENARIOS.get(batch_lanes.JOBS[job].get("scenario")) or {}).get("song")
    name = f"{song}-edited" if song else None
    cues = [row["seconds"] for row in (profiles.get(name) or {}).get("stageCues") or ()
            if row.get("check") == check and _number(row.get("seconds"))]
    readers = [other for other, spec in batch_lanes.JOBS.items()
               if spec["route"] == "O" and spec["profile"] == name and check in spec["checks"]]
    clock = [row["seconds"] for row in (watch.get("samples") or ()) if isinstance(row, dict)
             and _number(row.get("seconds"))]
    return "SKIPPED", (f"not observable on route G: the GL watcher takes no frame at stage cues (it stops "
                       f"{watch.get('playAfterLoadSeconds')} s after load; the song clock reached "
                       f"{max(clock) if clock else None} s); cues {cues or 'none'} are read on route O "
                       f"{readers or '(no O job)'}")


def _original(check, spec, step_ok, verifier):
    ok = step_ok and (verifier or {}).get("status") == f"PASS_SIGNED_NODESCALE_{spec['profile']}"
    why = "the job step failed" if not step_ok else "the verifier did not pass"
    if check in batch_lanes.O_VERIFIER_CHECKS:
        return ("PASS", "node-scaling verifier PASS") if ok else ("FAIL", why)
    if check in batch_lanes.O_HELD_CHECKS:
        return (("RECORDED", "frames at the held cues (the Original deck order is checked on route G)") if ok
                else ("FAIL", why))
    if not ok:
        return "FAIL", why
    cues = [row for row in ((verifier or {}).get("batch") or {}).get("stageCues", ()) if row.get("check") == check]
    if not cues:
        return "FAIL", f"no stage cue serves {check} in profile {spec['profile']}"
    read = (verifier or {}).get("stageSamples") or {}
    wanted = [row["seconds"] for row in cues if row.get("status") == "read"]
    missing = [seconds for seconds in wanted if not _number(seconds) or f"{seconds:.3f}" not in read]
    if not wanted or missing:
        return "FAIL", f"no frame at the stage cues {missing or [row.get('seconds') for row in cues]}"
    return "RECORDED", f"frames at {wanted}"


def _gl(job, check, step_ok, watch, aliases_text, install, profiles):
    spec = batch_lanes.JOBS[job]
    watch = watch if isinstance(watch, dict) else {}
    if check not in batch_lanes.G_OBSERVED_CHECKS:
        return not_observable(job, check, watch, profiles)
    playing = step_ok and watch.get("outcome") == "LOADED_AND_PLAYING"
    if not playing:
        return "FAIL", "the job step failed" if not step_ok else f"outcome {watch.get('outcome')}"
    if check in ("C10", "C7"):
        return "PASS", "LOADED_AND_PLAYING"
    if check == "C11":
        return same_member(watch)
    if check == "C5":
        ok = spec["lanes"] == {} or _aliases_pass(aliases_text)
        return ("PASS", "aliases asserted and MV Play passed") if ok else ("FAIL", "the host alias assert did not pass")
    if check == "C4":
        return centre(watch, install)
    return "RECORDED", "playback evidence for owner review"


def decide(job, step_ok, pins, verifier=None, watch=None, aliases_text=None, install=None, profiles=None):
    spec = batch_lanes.JOBS[job]
    rows = []
    for check in spec["checks"]:
        hook = pins["checks"][check]["hook"]
        if hook != "ready":
            rows.append({"checkId": check, "status": "SKIPPED", "evidence": f"hook {hook} (deferred)"})
            continue
        if spec["route"] == "O":
            status, evidence = _original(check, spec, step_ok, verifier)
        elif spec["route"] == "G":
            if profiles is None:
                profiles = batch_lanes.loads(batch_lanes.PROFILES.read_text(encoding="utf-8"))["songs"]
            status, evidence = _gl(job, check, step_ok, watch, aliases_text, install, profiles)
        else:
            status, evidence = "FAIL", "the job step failed"
        rows.append({"checkId": check, "status": status, "evidence": evidence})
    return {"schema": SCHEMA, "job": job, "checks": rows,
            "pass": all(row["status"] not in NOT_PASSING for row in rows)}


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
    return 0 if all(line[2] not in NOT_PASSING for line in lines) else 1


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    write = sub.add_parser("write")
    write.add_argument("--job", required=True, choices=sorted(batch_lanes.JOBS))
    write.add_argument("--step-outcome", required=True)
    write.add_argument("--verifier")
    write.add_argument("--watch")
    write.add_argument("--aliases")
    write.add_argument("--install")
    write.add_argument("--out", required=True, type=Path)
    show = sub.add_parser("table")
    show.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    if args.command == "table":
        return table(args.paths)
    aliases = Path(args.aliases).read_text(encoding="utf-8") if args.aliases and Path(args.aliases).is_file() else None
    result = decide(args.job, args.step_outcome == "success", batch_lanes.load_pins(), _read(args.verifier),
                    _read(args.watch), aliases, _read(args.install))
    args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    for row in result["checks"]:
        print(f"{row['checkId']}\t{row['status']}")
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
