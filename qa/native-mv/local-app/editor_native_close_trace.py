"""Observe a native fault during one editor close on the disposable ARM runner."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time


APP = "com.tagundo.elichika"
ARMED = "ELICHIKA_CLOSE_TRACE_ARMED"
FAULT = "ELICHIKA_CLOSE_TRACE_FAULT "
DETACHED = "ELICHIKA_CLOSE_TRACE_DETACHED"
MAPPING = re.compile(r"([0-9a-f]+)-([0-9a-f]+)\s+r.x.\s+([0-9a-f]+)\s+\S+\s+\d+\s+(.*)")
LIBRARY = re.compile(r"[A-Za-z0-9_.+-]{1,100}\.so(?:\.\d+)*")
THREAD_NAME = re.compile(r"[A-Za-z0-9_. -]{1,32}")


def host_pid(container, android_pid):
    listing = subprocess.run(["docker", "top", container, "-eo", "pid,args"], check=True,
                             capture_output=True, text=True, timeout=10)
    for line in listing.stdout.splitlines():
        columns = line.split(None, 1)
        if len(columns) != 2 or not columns[0].isdigit() or columns[1].split()[0] != APP:
            continue
        pid = int(columns[0])
        status = Path(f"/proc/{pid}/status").read_text(encoding="ascii", errors="replace")
        row = re.search(r"^NSpid:\s+([0-9 \t]+)$", status, re.MULTILINE)
        if row and int(row[1].split()[-1]) == android_pid:
            return pid
    raise RuntimeError("The verified Android editor PID is not in the dedicated runner container")


def executable_maps(pid):
    maps = []
    for line in Path(f"/proc/{pid}/maps").read_text(encoding="utf-8", errors="replace").splitlines():
        row = MAPPING.fullmatch(line)
        if row:
            library = Path(row[4]).name.removesuffix(" (deleted)")
            maps.append((int(row[1], 16), int(row[2], 16), int(row[3], 16),
                         library if LIBRARY.fullmatch(library) else None))
    return maps


def code_address(maps, pc):
    match = next((row for row in maps if row[0] <= pc < row[1]), None)
    if match and match[3]:
        return {"library": match[3], "offset": f"0x{pc - match[0] + match[2]:x}"}
    return {"library": None, "nullProgramCounter": pc == 0}


def thread_name(gdb, pid):
    thread = gdb.selected_thread()
    if thread is None:
        return None
    name = thread.name
    if not name:
        name = Path(f"/proc/{pid}/task/{thread.ptid[1]}/comm").read_text(encoding="ascii", errors="replace")
    name = name.strip()
    return name if THREAD_NAME.fullmatch(name) else None


def read_frames(gdb, maps):
    frames = []
    frame = gdb.newest_frame()
    while frame is not None and len(frames) < 12:
        frames.append(code_address(maps, frame.pc()))
        frame = frame.older()
    return frames


def saved_frame_links(gdb, maps, frame_pointer):
    # The pinned ANGLE translator uses the AArch64 frame record at x29.
    links = []
    for _ in range(12):
        if frame_pointer < 4096 or frame_pointer % 16:
            break
        try:
            record = bytes(gdb.selected_inferior().read_memory(frame_pointer, 16))
        except gdb.error:
            break
        parent = int.from_bytes(record[:8], "little")
        saved_link = int.from_bytes(record[8:], "little")
        links.append(code_address(maps, saved_link))
        if not 16 <= parent - frame_pointer <= (1 << 20):
            break
        frame_pointer = parent
    return links


def run_gdb_probe(pid):
    import gdb

    faults = 0
    armed = False
    interrupted = False

    def marker(line):
        os.write(1, (line + "\n").encode("ascii"))

    def continuing(_event):
        nonlocal armed
        if not armed:
            armed = True
            marker(ARMED)

    def stopped(event):
        nonlocal faults, interrupted
        if not isinstance(event, gdb.SignalEvent):
            return
        if event.stop_signal == "SIGINT":
            interrupted = True
            return
        if event.stop_signal not in {"SIGSEGV", "SIGBUS", "SIGABRT"}:
            return
        faults += 1
        if faults > 6:
            return
        record = {"signal": event.stop_signal, "timeEpochMs": time.time_ns() // 1_000_000}
        try:
            record["signalCode"] = int(gdb.parse_and_eval("$_siginfo.si_code"))
        except gdb.error:
            pass
        try:
            address = int(gdb.parse_and_eval("$_siginfo._sifields._sigfault.si_addr"))
            if 0 <= address < 4096:
                record["nearNullFaultAddress"] = f"0x{address:x}"
        except gdb.error:
            pass
        try:
            record["thread"] = thread_name(gdb, pid)
        except (OSError, gdb.error):
            pass
        try:
            maps = executable_maps(pid)
            record["frames"] = read_frames(gdb, maps)
        except (OSError, gdb.error):
            maps = []
            record["stackUnavailable"] = True
        frame = gdb.newest_frame()
        if maps and frame is not None:
            try:
                record["linkRegister"] = code_address(maps, int(frame.read_register("x30")))
                record["framePointerLinks"] = saved_frame_links(
                    gdb, maps, int(frame.read_register("x29")))
            except gdb.error:
                pass
        marker(FAULT + json.dumps(record, separators=(",", ":")))

    gdb.execute("set pagination off")
    gdb.execute("set print thread-events off")
    gdb.execute("set debuginfod enabled off")
    gdb.execute("set sysroot /proc/%d/root" % pid)
    gdb.execute("attach %d" % pid, to_string=True)
    gdb.execute("handle SIGSEGV SIGBUS SIGABRT stop print pass", to_string=True)
    gdb.events.cont.connect(continuing)
    gdb.events.stop.connect(stopped)
    try:
        while gdb.selected_inferior().pid and not interrupted:
            gdb.execute("continue", to_string=True)
    except (KeyboardInterrupt, gdb.error):
        pass
    finally:
        if gdb.selected_inferior().pid:
            gdb.execute("detach", to_string=True)
            marker(DETACHED)


def stop_tracer(process):
    for stop in (signal.SIGINT, signal.SIGTERM):
        if process.poll() is not None:
            return
        try:
            try:
                os.killpg(process.pid, stop)
            except PermissionError:
                subprocess.run(["sudo", "-n", "kill", "-s", stop.name.removeprefix("SIG"), "--", f"-{process.pid}"],
                               check=True, capture_output=True, timeout=5)
            process.wait(timeout=5)
            return
        except ProcessLookupError:
            return
        except subprocess.TimeoutExpired:
            pass
    raise RuntimeError("The local close debugger did not exit")


@contextmanager
def trace_close(container, android_pid, report):
    pid = host_pid(container, android_pid)
    script = str(Path(__file__).resolve())
    command = f"python import runpy; runpy.run_path({script!r})['run_gdb_probe']({pid})"
    with tempfile.TemporaryFile(mode="w+b") as private_log:
        process = subprocess.Popen(["sudo", "-n", "gdb", "--batch", "-nx", "-ex", command],
                                   stdout=private_log, stderr=subprocess.STDOUT, start_new_session=True)

        def output():
            return os.pread(private_log.fileno(), 256 * 1024, 0).decode("utf-8", errors="replace").splitlines()

        try:
            until = time.monotonic() + 30
            while ARMED not in output() and time.monotonic() < until and process.poll() is None:
                time.sleep(0.1)
            if ARMED not in output():
                raise RuntimeError("The late close debugger did not attach and resume the Android process")
            yield
        finally:
            try:
                stop_tracer(process)
            finally:
                rows = output()
                artifact = {"armed": ARMED in rows, "detached": DETACHED in rows,
                            "faults": [json.loads(line[len(FAULT):]) for line in rows if line.startswith(FAULT)]}
                report.parent.mkdir(parents=True, exist_ok=True)
                report.write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
