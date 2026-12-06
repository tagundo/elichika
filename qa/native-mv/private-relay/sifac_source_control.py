"""Rendezvous with an ephemeral ARM verifier using a sealed source link."""

import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from sifac_source_relay import prepare, run_once, seal


def _api(*parts, document=None, missing=False):
    command = ["gh", "api", *parts]
    payload = None
    if document is not None:
        command += ["--input", "-"]
        payload = json.dumps(document).encode()
    result = subprocess.run(command, input=payload, capture_output=True, timeout=30, check=False)
    if result.returncode:
        if missing and b"HTTP 404" in result.stderr:
            return None
        raise ValueError("GitHub could not establish the temporary verification channel.")
    return json.loads(result.stdout) if result.stdout else None


def _put(repo, branch, name, content):
    _api("--method", "PUT", f"repos/{repo}/contents/{name}", document={
        "message": "Exchange single-use ARM verification control data",
        "branch": branch,
        "content": base64.b64encode(content).decode("ascii"),
    })


def _wait(repo, branch, name, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        row = _api(f"repos/{repo}/contents/{name}?ref={branch}", missing=True)
        if row is not None:
            if not 0 < row.get("size", 0) <= 4096:
                raise ValueError("Invalid verification control data size.")
            return base64.b64decode(row["content"])
        time.sleep(5)
    raise ValueError("The ephemeral verification peer did not connect.")


def _branch(run, attempt):
    if not run.isascii() or not run.isdecimal() or not attempt.isascii() or not attempt.isdecimal():
        raise ValueError("Invalid GitHub verification run identity.")
    return f"codex/0540-r7-qa-transfer-{run}-{attempt}"


def receive(repo, run, attempt, commit, command):
    branch = _branch(run, attempt)
    with TemporaryDirectory(prefix="sifac-worker-") as temp:
        root = Path(temp)
        public = prepare(root / "worker")
        _api("--method", "POST", f"repos/{repo}/git/refs", document={"ref": f"refs/heads/{branch}", "sha": commit})
        try:
            _put(repo, branch, ".sifac-control/public.pem", public)
            ticket = _wait(repo, branch, ".sifac-control/source.enc", 600)
        finally:
            _api("--method", "DELETE", f"repos/{repo}/git/refs/heads/{branch}")
        sealed = root / "source.enc"
        sealed.write_bytes(ticket)
        run_once(root / "worker/private.pem", sealed, command)


def send(repo, run, attempt, source):
    branch = _branch(run, attempt)
    public = _wait(repo, branch, ".sifac-control/public.pem", 2400)
    with TemporaryDirectory(prefix="sifac-sender-") as temp:
        key = Path(temp) / "public.pem"
        key.write_bytes(public)
        _put(repo, branch, ".sifac-control/source.enc", seal(key, source))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    sender, receiver = actions.add_parser("send"), actions.add_parser("receive")
    for action in (sender, receiver):
        action.add_argument("--repo", required=True)
        action.add_argument("--run", required=True)
        action.add_argument("--attempt", default="1")
    receiver.add_argument("--commit", required=True)
    receiver.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "send":
            send(args.repo, args.run, args.attempt, sys.stdin.buffer.read(191))
        else:
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            receive(args.repo, args.run, args.attempt, args.commit, command)
    except (KeyError, OSError, ValueError, subprocess.TimeoutExpired):
        parser.exit(1, "The ephemeral ARM verification source channel failed.\n")


if __name__ == "__main__":
    main()
