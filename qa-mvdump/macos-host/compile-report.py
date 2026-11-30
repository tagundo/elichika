"""Emit bounded diagnostics for the self-authored host capability probe."""

import json
from pathlib import Path
import re
import sys


SOURCE_ERROR = re.compile(
    r"^(?:.*/)?MacHost\.swift:(\d+):(\d+): (?:fatal )?error: (.*)$"
)
DRIVER_ERROR = re.compile(
    r"^(?:<unknown>(?::\d+){0,2}:\s*)?(?:fatal )?error: (.*)$"
)
TOOL_ERROR = re.compile(
    r"^(swiftc|swift-driver|clang|ld|xcrun):\s*(?:fatal error: |error: )?(.*)$"
)


def emit(**fields):
    print("MAC_HOST " + json.dumps({"check": "swift", **fields}, sort_keys=True))


def scrub(message, source_dir, work_dir):
    message = message.replace(source_dir, "<probe-source>").replace(work_dir, "<probe-temp>")
    message = re.sub(r"(?:https?|file)://[^\s\"']+", "<url>", message)
    message = re.sub(r"/[^\s\"'<>]+", "<path>", message)
    return "".join(char for char in message if char.isprintable())[:260]


def main():
    status, elapsed, sdk, swift, source_dir, work_dir = sys.argv[1:]
    sdk_version = sdk if re.fullmatch(r"\d+(?:\.\d+){1,2}", sdk) else "unknown"
    swift_version = swift if re.fullmatch(r"\d+(?:\.\d+){1,2}", swift) else "unknown"
    with (Path(work_dir) / "compile.log").open("rb") as stream:
        log = stream.read(64 * 1024 + 1)
    emit(status="compile_failed", exit_code=int(status), elapsed_seconds=int(elapsed),
         sdk_version=sdk_version, swift_version=swift_version, log_truncated=len(log) > 64 * 1024)
    diagnostics = []
    for line in log[:64 * 1024].decode("utf-8", errors="replace").splitlines():
        source = SOURCE_ERROR.match(line)
        driver = DRIVER_ERROR.match(line)
        tool = TOOL_ERROR.match(line)
        if source:
            position = dict(file="MacHost.swift", line=int(source[1]), column=int(source[2]))
            message = source[3]
        elif driver:
            position = dict(file="driver")
            message = driver[1]
        elif tool:
            position = dict(file="driver", tool=tool[1])
            message = tool[2]
        else:
            continue
        row = dict(status="diagnostic", message=scrub(message, source_dir, work_dir), **position)
        if row not in diagnostics:
            diagnostics.append(row)
        if len(diagnostics) == 4:
            break
    for row in diagnostics:
        emit(**row)


if __name__ == "__main__":
    main()
