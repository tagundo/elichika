"""Run port_song for a list of SIFAC songs, one process per song, and keep one summary JSON.

usage: python3 -I -B sifac_port_bulk.py --host HOST.json --work-root DIR --summary SUMMARY.json
           [--inventory INVENTORY.json | --songs ID [ID ...]] [--stage ID=stNNN ...] [--until STEP]
           [--redo] [--keep-work] [--min-free BYTES] [--min-memory BYTES] [--nice N] [--timeout SECONDS]
           [--python PY] [--include-kept] [--dry-run]

Songs: --songs, or the target list of --inventory (the research song inventory: every song whose status is
"complete" and that has no SIFAS 3D MV, sifas.has_3d_mv false), minus EXCLUDED (stub folders only). Stage: --stage ID=stNNN, else the stage registry's default for the song's group
(groupDefaults by music_row.group: mu's st011, Aqours and Saint Snow st101).

Each song runs as `python -I -B port_song.py --song ID --stage stNNN --host HOST [--stages REGISTRY] WORK_ROOT/ID`
in its own process (stdout and stderr appended to WORK_ROOT/logs/ID.log), one song at a time, so no two heavy steps
(Blender P3, the P1 compose, the pack) ever run together; a lock file in WORK_ROOT (bulk.lock) keeps a second driver
off the same work root. Each port_song runs in its own process group (session): when it times out, the whole group
(port_song and its Blender, compose or pack children) is stopped (SIGTERM, then SIGKILL after KILL_GRACE seconds)
before the next song starts, and after every song any process left in the group is killed. port_song resumes inside a
song from its step receipts, and the driver resumes over the list: a song whose summary status is "ok" on the same
stage and --until can be skipped only for the same build inputs, unless --redo. A legacy row without a build
digest is checked again. Keep the checkout and sources fixed during a run. The driver hashes the host, registry,
server scripts, GL databases and configured source archives once before processing the list.
After every song the summary is rewritten (atomically) with
each song's status ("ok", "gates-failed", "failed", "timeout"), stage, failing step (PC: the config derive, which holds
the source and stage refusals), failure message (for a P1 failure, the failing phase of the compose report), the P1
take storage (the compose report's takeStorage), the authored motion tracks P3 dropped per slot (droppedTracks: bones
the slot's rest model lacks; the song's ledger has a row for each), the peak resident memory of the song's process
tree, pack and gate results, and the failures grouped by cause (the step and the message with the song id, hashes,
paths and free-standing numbers folded). A P9 failure after stored takes were composed
gets the STORED_TAKES prefix for diagnosis. Its actual exception remains in the summary. Full runs verify the
pack size and SHA-256 before treating it as complete or using it as a neighbour. --until P11 checks the gates.

Kept (delivered): the songs of KEPT_DELIVERED (0340, 0510, 0540, 0550) already shipped as hand-made packs (R19,
R18c, R29, R6; handover 2026-12-12: "the hand-made packs stay as they are and leave the bulk manifest"). The driver
does not build them: their summary row gets status "kept-delivered" with the delivered pack's file name, live id and
revision, and counts as done (exit status 0, like "ok"). --include-kept builds them like any other song (for a
comparison build; the delivered pack stays the shipped one). They are not neighbours of other ports (not "ok").

Neighbours: each song's G-INSTALL first installs the packs of the latest NEIGHBOURS other songs whose summary row is
"ok" on the same stage (port_song --neighbour-pack, newest first), so a port that cannot be installed beside another
port of its stage (bulk 1212: one shared stage key, a different pack per song) fails its gates instead of shipping.
The first song of a stage has none; the row lists the neighbours used.

Disk: a song that reached a pack ("ok" or "gates-failed") keeps only KEEP in its WORK (the pack, the config, receipts,
ledger, gates, the compose report); a "failed" or "timeout" song keeps only FAILED_KEEP (the config, the step receipts,
timing, the P1 compose report and every *.log), so its cause can be read but its intermediates (about 1.4 GB for a
group song) are gone. Either way its intake directory (<host dataRoot>/ID/<WORK name>) is deleted; a re-run resumes
from the receipts whose outputs are still there and rebuilds the rest. --until keeps everything of a song that
reached the step (a later run resumes it); --keep-work keeps everything of every song.

Fresh WORK: port_song refuses a WORK whose config.json differs from the config it derives now ("holds another
config"), and a failed song's WORK keeps its config.json, so a re-run after the host, the registry or the derive changed
would fail at PC forever. A song whose previous row is "failed" or "timeout" and whose WORK was pruned (nothing left to
resume) starts in a fresh WORK; a run refused with "holds another config" is started once more in a fresh WORK. The old
WORK's KEEP files and logs are archived under WORK_ROOT/logs/ID.work-<UTC>/ and the WORK and its intake are
deleted (with --keep-work both are renamed to *.stale-<UTC> instead); logs/ID.log keeps every section. The row records
it under freshWork (the reason, the archive or the renamed paths, and the previous row's status, step and error).

Space: before each song the driver checks the free space of the work root and of the intake root (host dataRoot)
against --min-free (default: the host's diskFloorBytes, port_song's own floor, plus SONG_WORK_BYTES, one group song's
WORK), and the memory headroom of its cgroup (the lowest limit minus usage up the cgroup v1 or v2 hierarchy, with the
reclaimable file cache in that usage counted as free and tmpfs / shared memory counted as used, else MemAvailable)
against --min-memory (default: PEAK_RSS_BYTES, plus SONG_WORK_BYTES when the work root or the intake root
is on tmpfs, whose files are charged to that memory). When either is short the run stops before that song with one
message (exit status 3, summary "stopped"); the songs not run stay "pending", and a later run continues there.
Neither check coordinates with other workloads that share the disk or the cgroup.
"""

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

SCHEMA = "sifac-port-bulk/1"
HERE = Path(__file__).resolve().parent
PORT_SONG = HERE / "port_song.py"
# Only folders with no playable source are excluded. The three irregular casts use sifac_port_slots.
EXCLUDED = {song: "stub folder" for song in ("1130", "1140", "1390", "1920", "9999")}
KEEP = ("pack", "config.json", "steps", "timing.jsonl", "gates.json", "ledger.json", "pack-result.json", "intake.json",
        "source-travel.json", "repro.json", "p1/compose/report.json")
# What a failed or timed-out song keeps (plus every *.log): enough to read the cause, none of the intermediates.
FAILED_KEEP = ("config.json", "steps", "timing.jsonl", "intake.json", "p1/compose/report.json")
KEEP_SUFFIXES = (".log",)
STATUSES = ("ok", "gates-failed", "failed", "timeout", "kept-delivered")
# Songs already delivered as hand-made packs (module docstring, Kept): not built unless --include-kept.
KEPT_DELIVERED = {
    "0340": {"pack": "R19-candidate.sifasmv", "liveId": 93002, "revision": "R19"},
    "0510": {"pack": "SIFAC-0510-Daring-R18c.sifasmv", "liveId": 93004, "revision": "R18c"},
    "0540": {"pack": "SIFAC-0540-MahoutsukaiHajimemashita-R29.sifasmv", "liveId": 93000, "revision": "R29"},
    "0550": {"pack": "SIFAC-0550-Someday-of-My-Life-R6.sifasmv", "liveId": 93001, "revision": "R6"},
}
DONE = ("ok", "kept-delivered")  # statuses a run ends on with exit status 0
# One group song's WORK (0220, measured in the 2026-12-12 bulk-route proof: about 1.4 GB) rounded up.
SONG_WORK_BYTES = 3 << 29  # 1.5 GiB
# The peak resident memory of one song's process tree (port_song and its children; the P1 compose is the largest).
# Measured 2026-12-12 (the summary rows' peakRssBytes): 0580 solo 2.4 GiB, 0220 duet with stored takes 3.0 GiB, the
# 0510 compose alone 2.9 GiB; 5 GiB leaves room for larger group songs, which were not measured.
PEAK_RSS_BYTES = 5 << 30
KILL_GRACE = 30  # seconds between SIGTERM and SIGKILL of a timed-out song's process group
STORED_TAKES = "stored takes (P1 composed stored takes)"
_STEP = re.compile(r"\A(PC|PI|P\d+)\Z")
STALE_CONFIG = "holds another config"  # port_song derive_config: the WORK's config.json is not the derived one
NEIGHBOURS = 2  # other ports on the same stage G-INSTALL installs first; one shows a shared row, two vary the cast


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
    no_config = step is None and not (Path(work) / "config.json").is_file()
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
    if no_config or step is None and message is not None and STALE_CONFIG in message:
        step = "PC"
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


def take_storage(work):
    """The takeStorage record of the song's P1 compose report ({"rule", "used", ...}), or None."""
    try:
        return json.loads((Path(work) / "p1/compose/report.json").read_text()).get("takeStorage")
    except (OSError, ValueError, AttributeError):
        return None


def dropped_tracks(work):
    """{slot: [bone, ...]} of the authored motion tracks P3 dropped (sifac_anim_retarget --drop-unbound-tracks; the P3
    receipt's bodies[].droppedTracks), for the slots that dropped any; {} without a P3 receipt."""
    try:
        bodies = json.loads((Path(work) / "steps/P3.json").read_text())["result"]["bodies"]
        return {str(body["position"]): body["droppedTracks"] for body in bodies if body.get("droppedTracks")}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def prune(work, keep=KEEP, suffixes=KEEP_SUFFIXES):
    """Delete everything in WORK that is not listed in keep (paths relative to WORK) and is not a file whose name
    ends with one of suffixes."""
    work = Path(work)
    kept = {Path(item) for item in keep}
    if suffixes:
        kept |= {path.relative_to(work) for path in work.rglob("*")
                 if path.name.endswith(tuple(suffixes)) and path.is_file() and not path.is_symlink()}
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
    packed = row["status"] in ("ok", "gates-failed")
    if args.keep_work or packed and args.until:
        return
    intake = intake_dir(work)
    if work.exists():
        prune(work, KEEP if packed else FAILED_KEEP)
    if intake is not None and intake.exists():
        shutil.rmtree(intake)
        if intake.parent.is_dir() and not any(intake.parent.iterdir()):
            intake.parent.rmdir()
    row["pruned"] = True


def fresh_work(work, logs, song, *, reason, previous=None, keep_work=False):
    """Clear a failed song's WORK and intake so port_song starts it fresh (module docstring, Fresh WORK); returns the
    row's freshWork record."""
    work = Path(work)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    intake = intake_dir(work)
    record = {"utc": utc(), "reason": reason}
    if previous:
        record["previous"] = {key: previous.get(key) for key in ("status", "step", "error", "endUtc")}
    if keep_work:
        record["movedTo"] = str(work.rename(work.with_name(f"{work.name}.stale-{stamp}")))
        if intake is not None and intake.exists():
            record["intakeMovedTo"] = str(intake.rename(intake.with_name(f"{intake.name}.stale-{stamp}")))
        return record
    archive = Path(logs) / f"{song}.work-{stamp}"
    kept = [Path(item) for item in KEEP if (work / item).exists()]
    kept += [path.relative_to(work) for path in work.rglob("*")
             if path.name.endswith(KEEP_SUFFIXES) and path.is_file() and not path.is_symlink()]
    for rel in dict.fromkeys(kept):
        target = archive / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if (work / rel).is_dir():
            shutil.copytree(work / rel, target, symlinks=True, dirs_exist_ok=True)
        else:
            shutil.copy2(work / rel, target)
    archive.mkdir(parents=True, exist_ok=True)
    record["archive"] = str(archive)
    shutil.rmtree(work)
    if intake is not None and intake.exists():
        shutil.rmtree(intake)
        if intake.parent.is_dir() and not any(intake.parent.iterdir()):
            intake.parent.rmdir()
    return record


def existing(path):
    """The nearest existing ancestor of path (itself when it exists)."""
    path = Path(path).absolute()
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def on_tmpfs(path, mounts="/proc/mounts"):
    """Whether path is on a tmpfs mount (the longest mount point of /proc/mounts that holds it)."""
    target = str(existing(path).resolve())
    best, kind = "", None
    try:
        lines = Path(mounts).read_text().splitlines()
    except OSError:
        return False
    for line in lines:
        fields = line.split()
        if len(fields) < 3:
            continue
        point = fields[1].replace("\\040", " ")
        if (target == point or target.startswith(point.rstrip("/") + "/")) and len(point) >= len(best):
            best, kind = point, fields[2]
    return kind == "tmpfs"


def reclaimable_file_cache(folder, version):
    """Bytes of the page cache a memory cgroup's usage counts that the kernel reclaims under pressure (its
    memory.stat): v1 total_inactive_file + total_active_file (the hierarchical totals, as memory.usage_in_bytes counts
    the subtree; shmem and tmpfs pages sit on the anon lists, so they are not in these), v2 file minus shmem (v2 "file"
    includes tmpfs and shared memory). Shared memory and tmpfs files (a WORK on /dev/shm) stay counted as used. 0 when
    memory.stat is missing or lacks the fields."""
    stat = {}
    try:
        for line in (Path(folder) / "memory.stat").read_text().splitlines():
            key, _, value = line.partition(" ")
            if value.strip().isdigit():
                stat[key] = int(value)
    except OSError:
        return 0
    if version == 1:
        inactive = stat.get("total_inactive_file", stat.get("inactive_file"))
        active = stat.get("total_active_file", stat.get("active_file"))
        return inactive + active if inactive is not None and active is not None else 0
    return max(0, stat["file"] - stat.get("shmem", 0)) if "file" in stat else 0


def memory_headroom(proc="/proc", cgroup_root="/sys/fs/cgroup"):
    """(bytes, source) of the memory this process tree may still use: the lowest headroom of its memory cgroup and the
    cgroups above it, each limit minus usage plus the reclaimable file cache in that usage (reclaimable_file_cache;
    v2 memory.max / memory.current, v1 memory.limit_in_bytes / memory.usage_in_bytes; tmpfs files and shared memory
    stay counted as used), else MemAvailable of /proc/meminfo."""
    found = []
    try:
        lines = Path(proc, "self/cgroup").read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        _, controllers, rel = parts
        if controllers == "":
            base, names, version = Path(cgroup_root), ("memory.max", "memory.current"), 2
        elif "memory" in controllers.split(","):
            base, names, version = (Path(cgroup_root) / "memory", ("memory.limit_in_bytes", "memory.usage_in_bytes"),
                                    1)
        else:
            continue
        level = Path("/") / rel.lstrip("/")
        for directory in (level, *level.parents):
            folder = base / str(directory).lstrip("/")
            try:
                limit = (folder / names[0]).read_text().strip()
                usage = int((folder / names[1]).read_text().strip())
            except (OSError, ValueError):
                continue
            if limit.isdigit() and int(limit) < 1 << 60:
                cache = min(usage, reclaimable_file_cache(folder, version))
                found.append((int(limit) - usage + cache,
                              f"{folder}, {cache >> 20} MiB reclaimable file cache counted as free"))
    if found:
        return min(found)
    try:
        for line in Path(proc, "meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024, "/proc/meminfo MemAvailable"
    except (OSError, ValueError, IndexError):
        pass
    return None, "unknown"


def shortfall(args, roots):
    """The message that stops the run before the next song (module docstring, Space), or None."""
    for root in roots:
        free = shutil.disk_usage(existing(root)).free
        if free < args.min_free:
            return (f"free space on {existing(root)} is {free >> 20} MiB, below --min-free {args.min_free >> 20} MiB "
                    "(port_song's disk floor plus one song's WORK); free space or give a work root with room, then "
                    "run again: the songs not run stay pending")
    need = args.min_memory
    if need is None:
        need = PEAK_RSS_BYTES + (SONG_WORK_BYTES if any(on_tmpfs(root) for root in roots) else 0)
    if need > 0:
        headroom, source = memory_headroom()
        if headroom is not None and headroom < need:
            return (f"memory headroom is {headroom >> 20} MiB ({source}), below {need >> 20} MiB (one song's peak "
                    "resident memory, plus its WORK when that is on tmpfs); the next song could push the shared "
                    "memory to its limit, so the run stops here: the songs not run stay pending")
    return None


def signal_group(group, number):
    try:
        os.killpg(group, number)
    except (ProcessLookupError, PermissionError):
        pass


def _exited(pid, block=False):
    """Whether the child pid has exited, leaving it unreaped (WNOWAIT), so its pid (the group id) is not reused."""
    return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT | (0 if block else os.WNOHANG)) is not None


def wait_group(process, timeout, poll=0.2):
    """Wait for a song's port_song, the leader of its own process group (start_new_session). On timeout the whole group
    gets SIGTERM, then SIGKILL after KILL_GRACE seconds. Before the leader is reaped, any process still in its group
    (an orphaned Blender, compose or pack child) is killed. Returns (exit code, or None on timeout; peak resident
    bytes of the reaped process tree)."""
    pid = process.pid
    timed_out = False
    try:
        deadline = time.monotonic() + timeout
        while not _exited(pid):
            if time.monotonic() >= deadline:
                timed_out = True
                signal_group(pid, signal.SIGTERM)
                grace = time.monotonic() + KILL_GRACE
                while not _exited(pid) and time.monotonic() < grace:
                    time.sleep(poll)
                signal_group(pid, signal.SIGKILL)
                _exited(pid, block=True)
                break
            time.sleep(poll)
    except BaseException:
        signal_group(pid, signal.SIGKILL)
        raise
    signal_group(pid, signal.SIGKILL)  # the leader is a zombie here, so its group id cannot name another group
    _, status, usage = os.wait4(pid, 0)
    process.returncode = os.waitstatus_to_exitcode(status)
    return (None if timed_out else process.returncode), usage.ru_maxrss * 1024


def build_digest(args, host):
    """One key per invocation, saved on each row so a partial rerun cannot bless old rows."""
    import sifac_port_tools
    import sifac_stage_registry

    try:
        revision = sifac_port_tools.tree_head(sifac_port_tools.CHECKOUT)
    except sifac_port_tools.ToolPinError:
        revision = None  # source-only snapshot; port_song still checks tool pins when deriving a config
    files = {PORT_SONG, args.registry or sifac_stage_registry.REGISTRY, args.host}
    files.update(p for p in HERE.glob("*.py") if not p.name.startswith("test_"))
    files.update(Path(host[k]) for k in ("songsJson", "liveDatas", "stageDatas", "liveZip", "researchZip",
                                        "soundPac", "musicAwb") if host.get(k))
    files.update(Path(p) for p in (host.get("stageEffectShells") or {}).values())
    if host.get("stock"):
        gl = Path(host["stock"]) / "assets/db/gl"
        files.update([gl / "masterdata.db", *gl.glob("asset_a_*.db")])
    sources = {}
    for path in sorted(files):
        if not path.is_file():
            sources[str(path.resolve())] = None  # port_song diagnoses missing inputs for each affected song
            continue
        with path.open("rb") as stream:
            sources[str(path.resolve())] = hashlib.file_digest(stream, "sha256").hexdigest()
    inputs = [revision, sources, str(args.work_root), args.python,
              host.get("stageDataRoot") or os.environ.get(sifac_stage_registry.DATA_ROOT_ENV)]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def pack_matches(pack):
    """Match a complete pack receipt, including when a previous run is resumed."""
    if not isinstance(pack, dict) or not isinstance(pack.get("path"), str):
        return False
    path = Path(pack["path"])
    try:
        if not path.is_file() or path.stat().st_size != pack.get("bytes"):
            return False
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest() == pack.get("sha256")
    except OSError:
        return False


def reusable(row, stage, until):
    if row.get("status") != "ok" or row.get("stage") != stage or row.get("until") != until:
        return False
    if until in (None, "P11") and not (row.get("gates") or {}).get("pass"):
        return False
    return until not in (None, "P10", "P12", "P11") or pack_matches(row.get("pack"))


def neighbour_packs(summary, song, stage, limit=NEIGHBOURS, *, build=None):
    """The packs of the latest `limit` other songs whose row is "ok" on `stage` (a full run, not --until), newest
    first, that are still on disk."""
    rows = [(row.get("endUtc") or "", other, row["pack"]["path"]) for other, row in summary["songs"].items()
            if other != song and row.get("status") == "ok" and row.get("stage") == stage and not row.get("until")
            and (build is None or row.get("buildSha256") == build)
            and isinstance(row.get("pack"), dict) and row["pack"].get("path")]
    chosen = []
    for _, other, path in sorted(rows, reverse=True):
        if len(chosen) >= limit:
            break
        if reusable(summary["songs"][other], stage, None):
            chosen.append(path)
    return chosen


def run_song(song, stage, args, log, neighbours=()):
    """One port_song process (its own process group); returns the summary row."""
    work = args.work_root / song
    command = [args.python, "-I", "-B", str(PORT_SONG), "--song", song, "--stage", stage, "--host", str(args.host),
               *(["--stages", str(args.registry)] if args.registry else []), str(work),
               "--bulk-inputs-sha256", args.build,
               *(["--until", args.until] if args.until else []),
               *(item for path in neighbours for item in ("--neighbour-pack", str(path)))]
    since = len(timing_rows(work))
    start, clock = utc(), time.monotonic()
    with open(log, "a") as stream:
        stream.write(f"==== {start} {' '.join(command)}\n")
        stream.flush()
        process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, cwd="/", start_new_session=True,
                                   preexec_fn=(lambda: os.nice(args.nice)) if args.nice else None)
        rc, peak = wait_group(process, args.timeout)
    row = {"stage": stage, "work": str(work), "log": str(log), "startUtc": start, "endUtc": utc(),
           "seconds": round(time.monotonic() - clock, 1), "rc": rc, "peakRssBytes": peak}
    if neighbours:
        row["neighbours"] = [str(path) for path in neighbours]
    storage = take_storage(work)
    if storage is not None:
        row["takeStorage"] = storage
    dropped = dropped_tracks(work)
    if dropped:
        row["droppedTracks"] = dropped
    if rc is None:
        return {**row, "status": "timeout", "step": None, "error": f"timed out after {args.timeout} s",
                "cause": "timeout"}
    if rc != 0:
        step, message = failure(work, log, song, since)
        stored = step == "P9" and (storage or {}).get("used") == "stored"
        return {**row, "status": "failed", "step": step, "error": message,
                "cause": f"{step}: {STORED_TAKES + ': ' if stored else ''}{fold(message, song)}"}
    steps = work / "steps"
    pack = json.loads((steps / "P10.json").read_text())["result"] if (steps / "P10.json").is_file() else None
    gates = json.loads((steps / "P11.json").read_text())["result"] if (steps / "P11.json").is_file() else None
    row.update(pack=pack and {"path": str(work / pack["pack"]), "sha256": pack["sha256"], "bytes": pack["bytes"]},
               gates=gates)
    if args.until:
        row["until"] = args.until
    if args.until not in (None, "P10", "P12", "P11"):
        return {**row, "status": "ok", "pack": None, "gates": None}
    if not pack_matches(row["pack"]):
        error = "missing pack or P10 size/SHA-256 mismatch"
        return {**row, "status": "failed", "step": "P10", "error": error, "cause": f"P10: {error}"}
    if args.until in ("P10", "P12"):
        return {**row, "status": "ok", "gates": None}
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
    parser.add_argument("--keep-work", action="store_true",
                        help="never prune a WORK or delete an intake (failed songs included)")
    parser.add_argument("--min-free", type=int, metavar="BYTES",
                        help="free bytes the work root and the intake root need before each song (default: the host's "
                             "diskFloorBytes + SONG_WORK_BYTES)")
    parser.add_argument("--min-memory", type=int, metavar="BYTES",
                        help="cgroup memory headroom needed before each song (default: PEAK_RSS_BYTES, + "
                             "SONG_WORK_BYTES on tmpfs; 0 = no check)")
    parser.add_argument("--nice", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=4 * 3600, help="seconds per song")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--include-kept", action="store_true",
                        help="build the KEPT_DELIVERED songs too (default: row \"kept-delivered\", not built)")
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
        kept = {} if args.include_kept else {song: KEPT_DELIVERED[song] for song in order if song in KEPT_DELIVERED}
        print(json.dumps({"songs": stages, "excluded": EXCLUDED, "keptDelivered": kept}, indent=1))
        return 0
    args.work_root = args.work_root.resolve()
    args.host = args.host.resolve()
    args.registry = args.registry and args.registry.resolve()
    host = json.loads(args.host.read_text())
    if args.min_free is None:
        args.min_free = int(host.get("diskFloorBytes", 3 << 30)) + SONG_WORK_BYTES  # port_song's floor default 3 GiB
    args.space_roots = [args.work_root, *([Path(host["dataRoot"]).resolve()] if host.get("dataRoot") else [])]
    logs = args.work_root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    with open(args.work_root / "bulk.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"another driver holds {args.work_root / 'bulk.lock'}", file=sys.stderr)
            return 2
        try:
            args.build = build_digest(args, host)
        except OSError as error:
            parser.error(f"cannot read bulk build inputs: {error}")
        return run_all(args, order, stages)


def run_all(args, order, stages):
    """The song loop under the work root lock: summary, one port_song per song, cleanup."""
    logs = args.work_root / "logs"
    summary = (json.loads(args.summary.read_text()) if args.summary.is_file() else
               {"schema": SCHEMA, "createdUtc": utc(), "songs": {}})
    summary.update(host=str(args.host), workRoot=str(args.work_root), excluded=EXCLUDED)
    include_kept = getattr(args, "include_kept", False)
    summary.pop("stopped", None)
    for song in order:
        summary["songs"].setdefault(song, {"stage": stages[song], "status": "pending"})
    write_summary(args.summary, summary)
    for song in order:
        if song in KEPT_DELIVERED and not include_kept:
            summary["songs"][song] = {"stage": stages[song], "status": "kept-delivered", **KEPT_DELIVERED[song]}
            write_summary(args.summary, summary)
            continue
        done = summary["songs"][song]
        if not args.redo and done.get("buildSha256") == args.build and reusable(done, stages[song], args.until):
            continue
        short = shortfall(args, args.space_roots)
        if short is not None:
            summary["stopped"] = {"utc": utc(), "beforeSong": song, "reason": short}
            write_summary(args.summary, summary)
            print(f"{utc()} stopped before {song}: {short}", file=sys.stderr, flush=True)
            return 3
        print(f"{utc()} {song} {stages[song]}", flush=True)
        work, log, fresh = args.work_root / song, logs / f"{song}.log", None
        if work.exists() and done.get("status") in ("failed", "timeout") and done.get("pruned"):
            fresh = fresh_work(work, logs, song, reason=f"the previous run {done['status']}; its WORK was pruned",
                               previous=done, keep_work=args.keep_work)
        neighbours = neighbour_packs(summary, song, stages[song], build=args.build)
        row = run_song(song, stages[song], args, log, neighbours)
        if fresh is None and row["status"] == "failed" and STALE_CONFIG in (row.get("error") or ""):
            fresh = fresh_work(work, logs, song, reason=f"port_song refused the WORK: {row['error']}", previous=row,
                               keep_work=args.keep_work)
            row = run_song(song, stages[song], args, log, neighbours)
        if fresh is not None:
            row["freshWork"] = fresh
        row["buildSha256"] = args.build
        cleanup(work, row, args)
        summary["songs"][song] = row
        write_summary(args.summary, summary)
        print(f"{utc()} {song} {row['status']} {row.get('error') or ''}", flush=True)
    return 0 if all(summary["songs"][song]["status"] in DONE for song in order) else 1


if __name__ == "__main__":
    sys.exit(main())
