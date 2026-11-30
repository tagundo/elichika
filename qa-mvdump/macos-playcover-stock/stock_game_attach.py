"""Bounded, read-only debugger readiness on the verified original game process."""

import hashlib
import json
import os
from pathlib import Path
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
LLDB_FIELDS = {"attached", "loaded_executable_match", "loaded_uuid_match", "bounded_read_ok",
               "size_read_match", "scanner_store_match", "detach_verified"}
REPORT_FIELDS = LLDB_FIELDS | {"archive_uuid_match", "archive_windows_match", "same_uid",
                               "window_settled_before", "same_window_alive_after", "ready"}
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


def inspect_lldb(debugger, expected_pid, path):
    import lldb

    flags = dict.fromkeys(LLDB_FIELDS, False)
    process = None
    owns_process = False

    def read(address, length):
        error = lldb.SBError()
        data = process.ReadMemory(address, length, error)
        need(error.Success() and isinstance(data, (bytes, bytearray)) and len(data) == length)
        return bytes(data)

    try:
        target = debugger.GetSelectedTarget()
        process = target.GetProcess()
        owns_process = process.IsValid() and process.GetProcessID() == expected_pid
        flags["attached"] = owns_process and process.GetState() == lldb.eStateStopped
        need(flags["attached"])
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
        count, length = size_from_header(read(base, 32))
        flags["loaded_uuid_match"] = uuid_matches(count, read(base + 32, length))
        need(flags["loaded_uuid_match"])
        start, end = code.GetLoadAddress(target), code.GetLoadAddress(target) + code.GetByteSize()
        for field, (offset, length, expected) in WINDOWS.items():
            need(start <= base + offset and base + offset + length <= end)
            flags[field] = hash_bytes(read(base + offset, length)) == expected
        flags["bounded_read_ok"] = True
    except (AttributeError, OSError, ValueError, struct.error, TypeError):
        pass
    finally:
        if owns_process:
            flags["detach_verified"] = process.Detach().Success()
        print(PREFIX + json.dumps(flags, sort_keys=True), flush=True)


def attach_before_exit(pid, app, original, host):
    result = dict.fromkeys(REPORT_FIELDS, False)
    result["status"] = "archive_pin_unverified"
    try:
        result["archive_uuid_match"], result["archive_windows_match"] = original_pins(original)
        need(result["archive_uuid_match"] and result["archive_windows_match"])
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
        invoke = (f"script import lldb, runpy; runpy.run_path({str(Path(__file__).resolve())!r})"
                  f"['inspect_lldb'](lldb.debugger, {pid}, {str(executable)!r})")
        result["status"] = "attach_unverified"
        try:
            captured = subprocess.run([lldb, "--no-lldbinit", "--batch", "-p", str(pid), "-o", invoke],
                                      capture_output=True, text=True, timeout=15)
        except subprocess.TimeoutExpired:
            result["status"] = "attach_timed_out"
            return result
        rows = [json.loads(line[len(PREFIX):]) for line in captured.stdout.splitlines()
                if line.startswith(PREFIX)]
        if not rows:
            raw = (captured.stdout + captured.stderr).lower()
            if any(code in raw for code in ("not allowed to attach", "operation not permitted", "permission denied")):
                result["status"] = "attach_denied"
            return result
        [row] = rows
        need(set(row) == LLDB_FIELDS and all(type(value) is bool for value in row.values()))
        result.update(row)
        if not result["attached"]:
            return result
        result["status"] = "detach_unverified"
        need(result["detach_verified"] and captured.returncode == 0)
        result["status"] = "window_after_detach_unverified"
        time.sleep(0.2)
        after = window(host, pid, executable)
        time.sleep(0.15)
        result["same_window_alive_after"] = (same_window(second, after) and
                                             same_window(after, window(host, pid, executable)) and
                                             own_running_process(pid))
        need(result["same_window_alive_after"])
        result["ready"] = all(result[key] for key in LLDB_FIELDS)
        result["status"] = "verified_readonly" if result["ready"] else "loaded_image_unverified"
    except (KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError, struct.error):
        pass
    return result


def public_report(row):
    if not isinstance(row, dict) or not isinstance(row.get("status"), str) or row["status"] not in STATUSES:
        return {"status": "not_reached", "ready": False}
    return {"status": row["status"], **{key: row[key] is True for key in REPORT_FIELDS if key in row}}
