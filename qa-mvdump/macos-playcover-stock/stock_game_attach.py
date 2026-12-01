"""Bounded, read-only debugger readiness on the verified original game process."""

import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import signal
import struct
import subprocess
import time


BUNDLE = "com.klab.lovelive.allstars.global"
EXPECTED_UUID = bytes.fromhex("10dff3f5cfc33be8aaaa3c38a99d1717")
PREFERRED_TEXT = 0x100000000
# The source-verified Size read and preceding writer instruction windows.
WINDOWS = {
    "size_read_match": (0x647868, 0x28, "c8822e4eafb2949f99020092f4837030c6d03a3d90fdc5a2ef90d73eddcf8e88"),
    "scanner_store_match": (0x671A28, 0x18, "f076ec3a09c21ac679df82dc6ed93bbef99d785375d43a52da9bf20f31a97514"),
}
PREFIX = "STOCK_LLDB "
CAMERA1_PREFIX = "STOCK_CAMERA1_IMAGE "
CONVERTED_PREFIX = "STOCK_CAMERA1_CONVERTED "
PHASE_PREFIX = "STOCK_LLDB_PHASE "
PHASES = ("cli_ready", "python_ready", "bridge_ready", "target_ready", "owner_reverified", "attach_issued",
          "attach_returned", "attached", "read_started", "read_complete", "detach_issued",
          "detach_returned")
TIMEOUT_CLEANUP = {"interrupt", "terminate", "kill", "pipes_closed"}
ATTACH_TIMEOUT = 38
CLEANUP_TIMEOUT = 2
LLDB_FIELDS = {"attached", "loaded_executable_match", "loaded_uuid_match", "bounded_read_ok",
               "size_read_match", "scanner_store_match", "detach_verified"}
ATTEMPT_FIELDS = LLDB_FIELDS | {"attach_denial_observed"}
REPORT_FIELDS = LLDB_FIELDS | {"archive_uuid_match", "archive_windows_match", "same_uid",
                               "window_settled_before", "same_window_alive_after", "ready",
                               "attach_denial_observed", "debugger_reaped"}
STATUSES = {"not_reached", "archive_pin_unverified", "owned_window_unverified", "debugger_unavailable",
            "attach_denied", "attach_timed_out", "attach_unverified", "loaded_image_unverified",
            "detach_unverified", "window_after_detach_unverified", "verified_readonly"}


def need(test):
    if not test:
        raise ValueError("original-game attach preflight failed")


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def original_pins(source):
    from verify_playcover_install import image, read

    parsed = image(source)
    commands = [bytes.fromhex(raw) for command, raw in parsed["commands"] if command == 0x1B]
    uuid_match = len(commands) == 1 and len(commands[0]) == 24 and commands[0][8:] == EXPECTED_UUID
    text = parsed["sections"]["__TEXT,__text"]
    verified = []
    for offset, length, expected in WINDOWS.values():
        within_text = PREFERRED_TEXT + offset - text["address"]
        need(0 <= within_text and within_text + length <= text["size"])
        actual = read(source, parsed["slice_offset"] + text["offset"] + within_text, length)
        verified.append(hash_bytes(actual) == expected)
    return uuid_match, all(verified)


def own_running_process(pid):
    fields = subprocess.check_output(["/bin/ps", "-p", str(pid), "-o", "uid=", "-o", "state="],
                                     text=True, timeout=4).split()
    return (len(fields) == 2 and fields[0].isdigit() and int(fields[0]) == os.getuid()
            and not any(flag in fields[1] for flag in "TZ"))


def window(host, pid, executable):
    snapshot = json.loads(subprocess.check_output([str(host), BUNDLE], text=True, timeout=5))
    [app] = snapshot["applications"]
    need(snapshot["frontmost_pid"] == pid and app["pid"] == pid and app["active"] is True)
    for key in ("frontmost_before_NSScreen", "frontmost_after_NSScreen"):
        front = snapshot[key]
        need(front["pid"] == pid and front["bundle_identifier"] == BUNDLE and front["active"] is True)
        need(Path(front["executable_url"]).resolve(strict=True) == executable)
    [visible] = [item for item in app["windows"]
                 if item.get("kCGWindowLayer") == 0 and
                 (item.get("kCGWindowBounds", {}).get("Width") or 0) >= 200 and
                 (item.get("kCGWindowBounds", {}).get("Height") or 0) >= 150]
    bounds = visible["kCGWindowBounds"]
    return visible["kCGWindowNumber"], tuple(bounds[k] for k in ("X", "Y", "Width", "Height"))


def same_window(a, b):
    return a[0] == b[0] and all(abs(x-y) < 0.5 for x, y in zip(a[1], b[1]))


def size_from_header(header):
    magic, cpu, subtype, filetype, count, length, *_ = struct.unpack("<8I", header)
    need(magic == 0xFEEDFACF and cpu == 0x100000C and subtype == 0 and filetype == 2)
    need(0 < count <= 512 and 8 * count <= length <= 16 * 1024)
    return count, length


def uuid_matches(count, commands):
    seen = []
    offset = 0
    for _ in range(count):
        command, length = struct.unpack_from("<II", commands, offset)
        need(length >= 8 and length % 8 == 0 and offset + length <= len(commands))
        if command == 0x1B:
            need(length == 24)
            seen.append(commands[offset + 8:offset + 24])
        offset += length
    need(offset == len(commands))
    return seen == [EXPECTED_UUID]


def phase(name):
    print(PHASE_PREFIX + name, flush=True)


def camera1_helpers():
    return runpy.run_path(str(Path(__file__).with_name("stock_camera1_image.py")))


def inspect_lldb(lldb, debugger, expected_pid, path, host, before, camera1_source=None,
                 converted_pin=None, check_converted=False):
    flags = dict.fromkeys(ATTEMPT_FIELDS, False)
    target = None
    process = None
    attach_started = False
    camera1_loaded = None
    camera1_converted = None

    def read(address, length):
        error = lldb.SBError()
        data = process.ReadMemory(address, length, error)
        need(error.Success() and isinstance(data, (bytes, bytearray)) and len(data) == length)
        return bytes(data)

    try:
        phase("bridge_ready")
        debugger.SetAsync(False)
        target = debugger.CreateTarget(path)
        need(target.IsValid())
        phase("target_ready")
        need(same_window(before, window(Path(host), expected_pid, Path(path))) and
             own_running_process(expected_pid))
        phase("owner_reverified")
        # The standard by-PID attach uses LLDB's detach-on-error default.
        attach_info = lldb.SBAttachInfo(expected_pid)
        error = lldb.SBError()
        phase("attach_issued")
        attach_started = True
        process = target.Attach(attach_info, error)
        phase("attach_returned")
        if not error.Success():
            cause = (error.GetCString() or "").lower()
            flags["attach_denial_observed"] = any(
                code in cause for code in ("not allowed to attach", "operation not permitted", "permission denied")
            )
            return
        flags["attached"] = (process.IsValid() and process.GetProcessID() == expected_pid
                             and process.GetState() == lldb.eStateStopped)
        need(flags["attached"])
        phase("attached")
        module = target.FindModule(target.GetExecutable())
        spec = module.GetFileSpec()
        flags["loaded_executable_match"] = (module.IsValid() and spec.GetDirectory() is not None and
                                            Path(spec.GetDirectory(), spec.GetFilename()).resolve(strict=True) == Path(path))
        need(flags["loaded_executable_match"])
        text = module.FindSection("__TEXT")
        code = text.FindSubSection("__text")
        base = text.GetLoadAddress(target)
        need(text.IsValid() and text.GetFileAddress() == PREFERRED_TEXT and
             code.IsValid() and base != lldb.LLDB_INVALID_ADDRESS)
        phase("read_started")
        count, length = size_from_header(read(base, 32))
        flags["loaded_uuid_match"] = uuid_matches(count, read(base + 32, length))
        need(flags["loaded_uuid_match"])
        start, end = code.GetLoadAddress(target), code.GetLoadAddress(target) + code.GetByteSize()
        for field, (offset, length, expected) in WINDOWS.items():
            need(start <= base + offset and base + offset + length <= end)
            flags[field] = hash_bytes(read(base + offset, length)) == expected
        flags["bounded_read_ok"] = True
        phase("read_complete")
        # These image-only receipts are independent of the legacy attach gates.
        if camera1_source is not None or check_converted:
            try:
                camera1 = camera1_helpers()
                if camera1_source is not None:
                    camera1_loaded = camera1["stopped_loaded_report"](
                        lldb, process, expected_pid, camera1_source, base, text.GetByteSize())
                if check_converted:
                    camera1_converted = camera1["stopped_converted_report"](
                        lldb, process, expected_pid, camera1_source, converted_pin, base, text.GetByteSize())
            except (AttributeError, ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError):
                pass
    except (AttributeError, KeyError, OSError, ValueError, struct.error, TypeError, subprocess.SubprocessError):
        pass
    finally:
        try:
            # LLDB may have installed the process on the target before an
            # interrupted Attach returned to Python.
            if attach_started and (process is None or not process.IsValid()) and target.IsValid():
                process = target.GetProcess()
            if (process is not None and process.IsValid() and process.GetProcessID() == expected_pid
                    and process.GetState() not in (lldb.eStateInvalid, lldb.eStateUnloaded,
                                                   lldb.eStateDetached, lldb.eStateExited)):
                phase("detach_issued")
                flags["detach_verified"] = process.Detach().Success()
                phase("detach_returned")
        finally:
            print(PREFIX + json.dumps(flags, sort_keys=True), flush=True)
            if camera1_loaded is not None:
                print(CAMERA1_PREFIX + json.dumps(camera1_loaded, sort_keys=True), flush=True)
            if camera1_converted is not None:
                print(CONVERTED_PREFIX + json.dumps(camera1_converted, sort_keys=True), flush=True)


def debugger_command(lldb, pid, executable, host, before, camera1_source=None,
                     converted_pin=None, check_converted=False):
    python_ready = f"script print({(PHASE_PREFIX + 'python_ready')!r}, flush=True)"
    invoke = (f"script import lldb, runpy; runpy.run_path({str(Path(__file__).resolve())!r})"
              f"['inspect_lldb'](lldb, lldb.debugger, {pid}, {str(executable)!r}, {str(host)!r}, "
              f"{before!r}, {camera1_source!r}, {converted_pin!r}, {check_converted!r})")
    return [lldb, "--no-lldbinit", "--batch", "-o", "version", "-o", python_ready, "-o", invoke]


def debugger_output(argv):
    # Signal only the debugger we started. The application was launched
    # separately by PlayCover and is never signaled by this probe.
    worker = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    with worker.stdout:
        try:
            output, _ = worker.communicate(timeout=ATTACH_TIMEOUT)
            return output, worker.returncode, None
        except subprocess.TimeoutExpired as error:
            partial = error.output or b""

        for action, signum in (("interrupt", signal.SIGINT), ("terminate", signal.SIGTERM),
                               ("kill", signal.SIGKILL)):
            if worker.poll() is None:
                worker.send_signal(signum)
            else:
                action = "pipes_closed"
            try:
                output, _ = worker.communicate(timeout=CLEANUP_TIMEOUT)
                return output, worker.returncode, action
            except subprocess.TimeoutExpired as error:
                partial = error.output or partial
        # An inherited pipe may survive LLDB. The context closes it at the
        # deadline. Do not wait indefinitely after the last kill attempt.
        return partial, worker.poll(), "pipes_closed"


def debugger_receipt(output):
    phases, rows = [], []
    for line in output.decode("utf-8", errors="replace").splitlines():
        if not phases and re.match(r"^lldb(?:-[0-9]| version )", line):
            phases.append("cli_ready")
        elif line.startswith(PHASE_PREFIX):
            name = line[len(PHASE_PREFIX):]
            if name != "cli_ready" and name in PHASES and (
                    not phases or PHASES.index(name) > PHASES.index(phases[-1])):
                phases.append(name)
        elif line.startswith(PREFIX) and len(line) <= 512:
            try:
                value = json.loads(line[len(PREFIX):])
            except ValueError:
                continue
            if (isinstance(value, dict) and set(value) == ATTEMPT_FIELDS and
                    all(type(item) is bool for item in value.values())):
                rows.append(value)
    return phases, rows[0] if len(rows) == 1 else {}


def camera1_debugger_receipt(output, helpers, *, converted=False):
    prefix = CONVERTED_PREFIX if converted else CAMERA1_PREFIX
    records = []
    for line in output.splitlines():
        if line.startswith(prefix.encode()) and len(line) <= 512:
            try:
                records.append(json.loads(line[len(prefix):]))
            except (ValueError, UnicodeDecodeError):
                continue
    public = helpers["public_converted" if converted else "public_loaded"]
    return public(records[0] if len(records) == 1 else None)


def same_window_running(host, pid, executable, before):
    time.sleep(0.2)
    after = window(host, pid, executable)
    time.sleep(0.15)
    return (same_window(before, after) and same_window(after, window(host, pid, executable))
            and own_running_process(pid))


def attach_before_exit(pid, app, original, host, camera1_source=None, verification_folder=None, candidate_sha=None):
    result = dict.fromkeys(REPORT_FIELDS, False)
    result["status"] = "archive_pin_unverified"
    try:
        result["archive_uuid_match"], result["archive_windows_match"] = original_pins(original)
        need(result["archive_uuid_match"] and result["archive_windows_match"])
        camera1 = None
        converted_pin = None
        if camera1_source is not None or verification_folder is not None:
            try:
                camera1 = camera1_helpers()
                source = camera1["public_source"](camera1_source)
                result["camera1_image"] = {"source": source, "loaded": camera1["public_loaded"](None)}
                if verification_folder is not None:
                    result["camera1_converted"] = camera1["public_converted"](None)
            except (AttributeError, ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError):
                pass
        executable = (app / "global").resolve(strict=True)

        result["status"] = "owned_window_unverified"
        result["same_uid"] = own_running_process(pid)
        need(result["same_uid"])
        first = window(host, pid, executable)
        time.sleep(0.15)
        second = window(host, pid, executable)
        result["window_settled_before"] = same_window(first, second)
        need(result["window_settled_before"] and own_running_process(pid))

        result["status"] = "debugger_unavailable"
        lldb = subprocess.check_output(["xcrun", "-f", "lldb"], text=True, timeout=5).strip()
        result["status"] = "attach_unverified"
        if "camera1_converted" in result and result["camera1_image"]["source"]["code_windows_match"]:
            converted_pin = camera1["same_run_converted_pin"](verification_folder, candidate_sha, app)
        argv = debugger_command(lldb, pid, executable, host, second,
                                result.get("camera1_image", {}).get("source"),
                                converted_pin, "camera1_converted" in result)
        output, exit_code, timeout_cleanup = debugger_output(argv)
        if "camera1_image" in result:
            result["camera1_image"]["loaded"] = camera1_debugger_receipt(output, camera1)
        if "camera1_converted" in result:
            result["camera1_converted"] = camera1_debugger_receipt(output, camera1, converted=True)
        result["debugger_reaped"] = exit_code is not None
        result["phases"], flags = debugger_receipt(output)
        result.update(flags)
        if timeout_cleanup is not None:
            result["status"] = "attach_timed_out"
            result["timeout_cleanup"] = timeout_cleanup
            result["same_window_alive_after"] = same_window_running(host, pid, executable, second)
            return result
        if not result["attached"]:
            if result["attach_denial_observed"]:
                result["status"] = "attach_denied"
            return result
        result["status"] = "detach_unverified"
        need(result["detach_verified"] and exit_code == 0)
        result["status"] = "window_after_detach_unverified"
        result["same_window_alive_after"] = same_window_running(host, pid, executable, second)
        need(result["same_window_alive_after"])
        result["ready"] = all(result[key] for key in LLDB_FIELDS)
        result["status"] = "verified_readonly" if result["ready"] else "loaded_image_unverified"
    except (KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError, struct.error):
        pass
    return result


def public_report(row):
    if not isinstance(row, dict) or not isinstance(row.get("status"), str) or row["status"] not in STATUSES:
        return {"status": "not_reached", "ready": False}
    result = {"status": row["status"], **{key: row[key] is True for key in REPORT_FIELDS if key in row}}
    if isinstance(row.get("phases"), list):
        result["phases"] = [name for name in PHASES if name in row["phases"]]
    if isinstance(row.get("timeout_cleanup"), str) and row["timeout_cleanup"] in TIMEOUT_CLEANUP:
        result["timeout_cleanup"] = row["timeout_cleanup"]
    if isinstance(row.get("camera1_converted"), dict):
        try:
            result["camera1_converted"] = camera1_helpers()["public_converted"](row["camera1_converted"])
        except (AttributeError, ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError):
            pass
    if isinstance(row.get("camera1_image"), dict):
        try:
            camera1 = camera1_helpers()
            image = row["camera1_image"]
            result["camera1_image"] = {"source": camera1["public_source"](image.get("source")),
                                       "loaded": camera1["public_loaded"](image.get("loaded"))}
        except (AttributeError, ImportError, KeyError, OSError, RuntimeError, TypeError, ValueError):
            pass
    return result
