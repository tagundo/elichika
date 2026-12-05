#!/usr/bin/env python3
"""Relay a bounded binary motion correction through the existing ephemeral QA channel."""

import argparse
import base64
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from sifac_source_control import _api, _branch, _put, _wait
from sifac_source_relay import prepare


MAX_INPUT = 64 * 1024
RSA_BYTES = 256
NONCE_BYTES = 12
TAG_BYTES = 16
MAX_TICKET = MAX_INPUT + RSA_BYTES + NONCE_BYTES + TAG_BYTES
SEALED_NAME = ".sifac-control/compact.enc"
PUBLIC_NAME = ".sifac-control/public.pem"
OAEP = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


def seal(public, source, context):
    if not 0 < len(source) <= MAX_INPUT:
        raise ValueError("Invalid compact motion correction size.")
    key = AESGCM.generate_key(bit_length=256)
    wrapped = serialization.load_pem_public_key(public).encrypt(key, OAEP)
    if len(wrapped) != RSA_BYTES:
        raise ValueError("Unexpected ephemeral worker key.")
    nonce = os.urandom(NONCE_BYTES)
    return wrapped + nonce + AESGCM(key).encrypt(nonce, source, context)


def unseal(private, ticket, context):
    offset = RSA_BYTES + NONCE_BYTES
    if not offset + TAG_BYTES < len(ticket) <= MAX_TICKET:
        raise ValueError("Invalid sealed compact correction size.")
    key = serialization.load_pem_private_key(private, password=None).decrypt(ticket[:RSA_BYTES], OAEP)
    return AESGCM(key).decrypt(ticket[RSA_BYTES:offset], ticket[offset:], context)


def context(repo, run, attempt):
    return f"sifac-0540-compact-motion/1 {repo} {run} {attempt}".encode("ascii")


def wait_ticket(repo, branch):
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        response = _api(f"repos/{repo}/contents/{SEALED_NAME}?ref={branch}", missing=True)
        if response is not None:
            expected_size = response.get("size", 0)
            if not 0 < expected_size <= MAX_TICKET:
                raise ValueError("Invalid sealed compact correction metadata.")
            ticket = base64.b64decode(response["content"])
            if len(ticket) != expected_size:
                raise ValueError("The compact correction storage receipt differs.")
            return ticket
        time.sleep(5)
    raise ValueError("The compact correction sender did not connect.")


def receive(repo, run, attempt, commit, output, expected):
    branch = _branch(run, attempt)
    with TemporaryDirectory(prefix="sifac-compact-worker-") as scratch:
        root = Path(scratch)
        public = prepare(root / "worker")
        _api("--method", "POST", f"repos/{repo}/git/refs", document={"ref": f"refs/heads/{branch}", "sha": commit})
        try:
            _put(repo, branch, PUBLIC_NAME, public)
            ticket = wait_ticket(repo, branch)
        finally:
            _api("--method", "DELETE", f"repos/{repo}/git/refs/heads/{branch}")
        key = root / "worker/private.pem"
        try:
            source = unseal(key.read_bytes(), ticket, context(repo, run, attempt))
        finally:
            key.unlink()
        if sha256(source).hexdigest() != expected:
            raise ValueError("The compact motion correction SHA-256 differs.")
        with output.open("xb") as destination:
            destination.write(source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    sender, receiver = actions.add_parser("send"), actions.add_parser("receive")
    for peer in (sender, receiver):
        peer.add_argument("--repo", required=True)
        peer.add_argument("--run", required=True)
        peer.add_argument("--attempt", default="1")
    sender.add_argument("--input", required=True, type=Path)
    receiver.add_argument("--commit", required=True)
    receiver.add_argument("--output", required=True, type=Path)
    receiver.add_argument("--sha256", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "send":
            with args.input.open("rb") as stream:
                source = stream.read(MAX_INPUT + 1)
            branch = _branch(args.run, args.attempt)
            public = _wait(args.repo, branch, PUBLIC_NAME, 2400)
            _put(args.repo, branch, SEALED_NAME, seal(public, source, context(args.repo, args.run, args.attempt)))
        else:
            receive(args.repo, args.run, args.attempt, args.commit, args.output, args.sha256)
    except (InvalidTag, KeyError, OSError, ValueError):
        parser.exit(1, "The sealed compact verification channel failed.\n")


if __name__ == "__main__":
    main()
