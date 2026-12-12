"""Run port_song for a list of SIFAC songs, one process per song, and keep one summary JSON.

usage: python3 -I -B sifac_port_bulk.py --host HOST.json --work-root DIR --summary SUMMARY.json
           [--inventory INVENTORY.json | --songs ID [ID ...]] [--stage ID=stNNN ...] [--until STEP]
           [--redo] [--keep-work] [--prune-failed] [--nice N] [--timeout SECONDS] [--python PY] [--dry-run]

Songs: --songs, or the target list of --inventory (the research song inventory: every song whose status is
"complete" and that has no SIFAS 3D MV, sifas.has_3d_mv false), minus EXCLUDED (stub folders, and the 6/7/11-member
songs ledgered out for now). Stage: --stage ID=stNNN, else the stage registry's default for the song's group
(groupDefaults by music_row.group: mu's st011, Aqours and Saint Snow st101).

Each song runs as `python -I -B port_song.py --song ID --stage stNNN --host HOST [--stages REGISTRY] WORK_ROOT/ID`
in its own process (stdout and stderr appended to WORK_ROOT/logs/ID.log), one song at a time, so no two heavy steps
(Blender P3, the P1 compose, the pack) ever run together; a lock file in WORK_ROOT (bulk.lock) keeps a second driver
off the same work root. port_song resumes inside a song from its step receipts, and the driver resumes over the list:
a song whose summary status is "ok" on the same stage (and the same --until) is skipped unless --redo. After every
song the summary is rewritten (atomically) with each song's status ("ok", "gates-failed", "failed", "timeout"),
stage, failing step (PC: the config derive, which holds the source and stage refusals), failure message (for a P1
failure, the failing phase of the compose report), pack and gate results, and the failures grouped by cause (the step
and the message with the song id, hashes, paths and free-standing numbers folded).

Disk: a song that reached a pack ("ok" or "gates-failed") keeps only KEEP in its WORK (the pack, the config, receipts,
ledger, gates, the compose report) and its intake directory (<host dataRoot>/ID/<WORK name>) is deleted; a re-run
rebuilds it. A "failed" or "timeout" song keeps its WORK and intake for the resume unless --prune-failed (which deletes
both). --until keeps everything of a song that reached the step (a later run resumes it); --keep-work keeps
everything.
"""

import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

SCHEMA = "sifac-port-bulk/1"
HERE = Path(__file__).resolve().parent
PORT_SONG = HERE / "port_song.py"
# Not ported by the bulk route: stub folders (no song data) and the 6/7/11-member songs ledgered out (user decision).
EXCLUDED = {"1130": "stub folder", "1140": "stub folder", "1390": "stub folder", "1920": "stub folder",
            "9999": "stub folder", "0280": "6/7/11-member song, ledgered out for now",
            "0330": "6/7/11-member song, ledgered out for now", "1380": "6/7/11-member song, ledgered out for now"}
KEEP = ("pack", "config.json", "steps", "timing.jsonl", "gates.json", "ledger.json", "pack-result.json", "intake.json",
        "source-travel.json", "repro.json", "p1/compose/report.json")
STATUSES = ("ok", "gates-failed", "failed", "timeout")
_STEP = re.compile(r"\A(PC|PI|P\d+)\Z")


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def target_songs(inventory):
    """{id: group} of the bulk target list: complete songs without a SIFAS 3D MV, minus EXCLUDED."""
    songs = inventory["songs"] if isinstance(inventory, dict) else inventory
    return {song["id"]: song["music_row"]["group"] for song in sorted(songs, key=lambda item: item["id"])
            if song.get("status") == "complete" and not (song.get("sifas") or {}).get("has_3d_mv")
            and song["id"] not in EXCLUDED}


def fold(message, song):
    """A failure message with the song id, hashes, paths and free-standing numbers folded, for grouping by cause."""
    text = message.replace(song, "<song>")
    text = re.sub(r"\b[0-9a-f]{12,64}\b", "<sha>", text)
    text = re.sub(r"(?:/[^\s/'\"(),:]+)+/?", "<path>", text)
    text = re.sub(r"(?<![\w.])-?\d+(?:\.\d+)?(?![\w.])", "<n>", text)  # not inside names (st101, G4b)
    return text[:300]


def timing_rows(work):
    timing = Path(work) / "timing.jsonl"
    return timing.read_text().splitlines() if timing.is_file() else []


def failure(work, log, song, since=0):
    """(step, message) of a failed port_song run: the last failed step among the timing.jsonl rows after the first
    `since` (this run's rows; "PC" when there is none and no config.json, i.e. the derive refused), and the last
    exception line of this run's log section (for P1, the failing phase of the compose report when it has one)."""
    step = None
    for line in timing_rows(work)[since:]:
        row = json.loads(line)
        if str(row.get("rc", "")).startswith("failed"):
            step = row["step"]
    if step is None and not (Path(work) / "config.json").is_file():
        step = "PC"
    message = None
    if Path(log).is_file():
        lines = Path(log).read_text(errors="replace").splitlines()
        start = max((index for index, line in enumerate(lines) if line.startswith("==== ")), default=-1)
        for line in reversed(lines[start + 1:]):
            if re.match(r"\A[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt|Cues)\b:?", line):
                message = line.strip()
                break
        if message is None:
            tail = [line for line in lines[start + 1:] if line.strip()]
            message = tail[-1].strip() if tail else "no output"
    compose = compose_failure(Path(work) / "p1/compose/report.json") if step == "P1" else None
    return step, compose or message or "no log"


def compose_failure(path):
    """The failing phase and error of an incomplete stage compose report (P1 only says "see p1.log"), or None."""
    try:
        report = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    if report.get("complete") is not False:
        return None
    failed = [row for row in report.get("phases", ()) if row.get("ok") is False]
    if failed:
        return f"compose {failed[-1]['phase']}: {failed[-1].get('error')}"
    return f"compose: {report['error']}" if report.get("error") else None


def prune(work, keep=KEEP):
    """Delete everything in WORK that is not listed in keep (paths relative to WORK)."""
    work = Path(work)
    kept = {Path(item) for item in keep}
    for path in sorted(work.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        rel = path.relative_to(work)
        if any(rel == item or item in rel.parents for item in kept):
            continue
        if any(rel in item.parents for item in kept):
            continue  # a directory that holds a kept path
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def intake_dir(work):
    config = Path(work) / "config.json"
    if not config.is_file():
        return None
    p0 = json.loads(config.read_text()).get("inputs", {}).get("p0")
    return Path(p0) if p0 else None


def groups(songs):
    found = {}
    for song, row in sorted(songs.items()):
        if row["status"] in ("failed", "timeout", "gates-failed"):
            found.setdefault(row["cause"], []).append(song)
    return [{"cause": cause, "count": len(items), "songs": items}
            for cause, items in sorted(found.items(), key=lambda item: (-len(item[1]), item[0]))]


def write_summary(path, summary):
    summary["failureGroups"] = groups(summary["songs"])
    summary["counts"] = {status: sum(row["status"] == status for row in summary["songs"].values())
                         for status in (*STATUSES, "pending")}
    summary["updatedUtc"] = utc()
    temporary = Path(str(path) + ".tmp")
    temporary.write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n")
    os.replace(temporary, path)


def cleanup(work, row, args):
    """Delete what the song no longer needs (module docstring, Disk); marks row["pruned"]."""
    packed = row["status"] in ("ok", "gates-failed") and not args.until
    if args.keep_work or not (packed or args.prune_failed and row["status"] in ("failed", "timeout")):
        return
    intake = intake_dir(work)
    if packed:
        prune(work)
    elif work.exists():
        shutil.rmtree(work)
    if intake is not None and intake.exists():
        shutil.rmtree(intake)
        if intake.parent.is_dir() and not any(intake.parent.iterdir()):
            intake.parent.rmdir()
    row["pruned"] = True


def run_song(song, stage, args, log):
    """One port_song process; returns the summary row."""
    work = args.work_root / song
    command = [args.python, "-I", "-B", str(PORT_SONG), "--song", song, "--stage", stage, "--host", str(args.host),
               *(["--stages", str(args.registry)] if args.registry else []), str(work),
               *(["--until", args.until] if args.until else [])]
    since = len(timing_rows(work))
    start, clock = utc(), time.monotonic()
    with open(log, "a") as stream:
        stream.write(f"==== {start} {' '.join(command)}\n")
        stream.flush()
        try:
            done = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, cwd="/", timeout=args.timeout,
                                  preexec_fn=(lambda: os.nice(args.nice)) if args.nice else None)
            rc = done.returncode
        except subprocess.TimeoutExpired:
            rc = None
    row = {"stage": stage, "work": str(work), "log": str(log), "startUtc": start, "endUtc": utc(),
           "seconds": round(time.monotonic() - clock, 1), "rc": rc}
    if rc is None:
        return {**row, "status": "timeout", "step": None, "error": f"timed out after {args.timeout} s",
                "cause": "timeout"}
    if rc != 0:
        step, message = failure(work, log, song, since)
        return {**row, "status": "failed", "step": step, "error": message, "cause": f"{step}: {fold(message, song)}"}
    steps = work / "steps"
    pack = json.loads((steps / "P10.json").read_text())["result"] if (steps / "P10.json").is_file() else None
    gates = json.loads((steps / "P11.json").read_text())["result"] if (steps / "P11.json").is_file() else None
    row.update(pack=pack and {"path": str(work / pack["pack"]), "sha256": pack["sha256"], "bytes": pack["bytes"]},
               gates=gates)
    if args.until:
        return {**row, "status": "ok", "until": args.until}
    if not gates or not gates["pass"]:
        failed = sorted(name for name, passed in ((gates or {}).get("gates") or {}).items() if not passed)
        error = f"gates failed: {failed}" if gates else "no gate results (steps/P11.json)"
        return {**row, "status": "gates-failed", "step": "P11", "error": error, "cause": f"P11: {error}"}
    return {**row, "status": "ok"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", type=Path, required=True)
    parser.add_argument("--work-root", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, help="research song inventory (the default target list)")
    parser.add_argument("--songs", nargs="+", help="song ids instead of the target list")
    parser.add_argument("--stage", action="append", default=[], metavar="ID=stNNN", help="stage of one song")
    parser.add_argument("--registry", type=Path, help="stage registry (default: the committed one)")
    parser.add_argument("--until", help="stop every song after this port_song step")
    parser.add_argument("--redo", action="store_true", help="run songs whose status is ok again")
    parser.add_argument("--keep-work", action="store_true", help="never prune a WORK")
    parser.add_argument("--prune-failed", action="store_true",
                        help="also delete a failed or timed-out song's WORK and intake")
    parser.add_argument("--nice", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=4 * 3600, help="seconds per song")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--dry-run", action="store_true", help="print the song list and stages, run nothing")
    args = parser.parse_args(argv)
    if args.until is not None and not _STEP.match(args.until):
        parser.error("--until takes a port_song step (PI, P0, P2, ...)")
    sys.path[:0] = [str(HERE)]
    import sifac_stage_registry

    registry = sifac_stage_registry.load(args.registry)
    groups_by_song = {}
    if args.inventory is not None:
        groups_by_song = {song["id"]: song["music_row"].get("group") for song in
                          json.loads(args.inventory.read_text())["songs"]}
    if args.songs:
        order = list(dict.fromkeys(args.songs))
    else:
        if args.inventory is None:
            parser.error("give --songs or --inventory")
        order = list(target_songs(json.loads(args.inventory.read_text())))
    chosen = dict(item.split("=", 1) for item in args.stage)
    unknown = sorted(set(chosen.values()) - set(registry["stages"]))
    if unknown:
        parser.error(f"--stage names stages that are not in the stage registry: {unknown}")
    stages = {}
    for song in order:
        if song in chosen:
            stages[song] = chosen[song]
        else:
            if groups_by_song.get(song) is None:
                parser.error(f"{song}: no --stage {song}=stNNN and no inventory group for its default stage")
            stages[song] = sifac_stage_registry.default_stage(registry, groups_by_song[song])
    if args.dry_run:
        print(json.dumps({"songs": stages, "excluded": EXCLUDED}, indent=1))
        return 0
    args.work_root = args.work_root.resolve()
    args.host = args.host.resolve()
    args.registry = args.registry and args.registry.resolve()
    logs = args.work_root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    with open(args.work_root / "bulk.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"another driver holds {args.work_root / 'bulk.lock'}", file=sys.stderr)
            return 2
        return run_all(args, order, stages)


def run_all(args, order, stages):
    """The song loop under the work root lock: summary, one port_song per song, cleanup."""
    logs = args.work_root / "logs"
    summary = (json.loads(args.summary.read_text()) if args.summary.is_file() else
               {"schema": SCHEMA, "createdUtc": utc(), "songs": {}})
    summary.update(host=str(args.host), workRoot=str(args.work_root), excluded=EXCLUDED)
    for song in order:
        summary["songs"].setdefault(song, {"stage": stages[song], "status": "pending"})
    write_summary(args.summary, summary)
    for song in order:
        done = summary["songs"][song]
        if (not args.redo and done.get("status") == "ok" and done.get("stage") == stages[song]
                and done.get("until") == args.until):
            continue
        print(f"{utc()} {song} {stages[song]}", flush=True)
        row = run_song(song, stages[song], args, logs / f"{song}.log")
        cleanup(args.work_root / song, row, args)
        summary["songs"][song] = row
        write_summary(args.summary, summary)
        print(f"{utc()} {song} {row['status']} {row.get('error') or ''}", flush=True)
    return 0 if all(summary["songs"][song]["status"] == "ok" for song in order) else 1


if __name__ == "__main__":
    sys.exit(main())
