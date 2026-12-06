"""Move only a sealed private candidate to a single authorized ARM verification worker."""
import argparse
import base64
from hashlib import sha256
import math
import os
from pathlib import Path
import re
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from sifac_source_control import _api, _branch, _put, _wait
from sifac_source_relay import prepare

MAX_BYTES = 48 * 1024 * 1024
PART_BYTES = 5 * 1024 * 1024
PUBLIC = ".sifac-control/public.pem"
READY = ".sifac-control/ribbon-ready"
SEAL_HEADER_BYTES = 256 + 12
TAG_BYTES = 16
OAEP = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


def object_name(index):
    return f".sifac-control/ribbon-{index:02d}.enc"


def context(repo, run, attempt, size):
    return f"elichika-single-use-native-ribbon/1 {repo} {run} {attempt} {size}".encode("ascii")


def send(repo, run, attempt, path):
    size = path.stat().st_size
    if not 1 <= size <= MAX_BYTES:
        raise ValueError("Unsupported private verification input size.")
    branch = _branch(run, attempt)
    public = _wait(repo, branch, PUBLIC, 1800)
    data = path.read_bytes()
    if len(data) != size:
        raise ValueError("The candidate changed during the private verification transfer.")
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    wrapped = serialization.load_pem_public_key(public).encrypt(key, OAEP)
    if len(wrapped) != 256:
        raise ValueError("The ephemeral worker RSA key differs.")
    encrypted = wrapped + nonce + AESGCM(key).encrypt(nonce, data, context(repo, run, attempt, size))
    del data, key
    for index, offset in enumerate(range(0, len(encrypted), PART_BYTES)):
        _put(repo, branch, object_name(index), encrypted[offset:offset+PART_BYTES])
    _put(repo, branch, READY, str(size).encode("ascii"))


def receive(repo, run, attempt, commit, output, size, expected):
    if not 1 <= size <= MAX_BYTES or re.fullmatch(r"[0-9a-f]{64}", expected) is None:
        raise ValueError("Invalid pinned private fixture identity.")
    branch = _branch(run, attempt)
    sealed_size = size + SEAL_HEADER_BYTES + TAG_BYTES
    with TemporaryDirectory(prefix="native-ribbon-worker-") as temp:
        worker = Path(temp) / "worker"
        public = prepare(worker)
        _api("--method", "POST", f"repos/{repo}/git/refs", document={"ref": f"refs/heads/{branch}", "sha": commit})
        try:
            _put(repo, branch, PUBLIC, public)
            if _wait(repo, branch, READY, 600) != str(size).encode("ascii"):
                raise ValueError("The sender supplied a different candidate size.")
            sealed = bytearray()
            for index in range(math.ceil(sealed_size / PART_BYTES)):
                row = _api(f"repos/{repo}/contents/{object_name(index)}?ref={branch}")
                oid, length = row["sha"], row["size"]
                if re.fullmatch(r"[0-9a-f]{40}", oid) is None or length != min(PART_BYTES, sealed_size-len(sealed)):
                    raise ValueError("A sealed candidate part differs from its receipt.")
                packet = _api(f"repos/{repo}/git/blobs/{oid}")
                block = base64.b64decode(packet["content"])
                if len(block) != length:
                    raise ValueError("A sealed candidate part is incomplete.")
                sealed.extend(block)
        finally:
            _api("--method", "DELETE", f"repos/{repo}/git/refs/heads/{branch}")
        rsa_path = worker / "private.pem"
        try:
            private = serialization.load_pem_private_key(rsa_path.read_bytes(), password=None)
            key = private.decrypt(bytes(sealed[:256]), OAEP)
        finally:
            rsa_path.unlink()
        data = AESGCM(key).decrypt(bytes(sealed[256:SEAL_HEADER_BYTES]), bytes(sealed[SEAL_HEADER_BYTES:]),
                                  context(repo, run, attempt, size))
        if len(data) != size or sha256(data).hexdigest() != expected:
            raise ValueError("The verified candidate differs from the pinned asset.")
        with output.open("xb") as stream:
            stream.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    sender, receiver = actions.add_parser("send"), actions.add_parser("receive")
    for peer in (sender, receiver):
        peer.add_argument("--repo", required=True, choices=["tagundo/elichika"])
        peer.add_argument("--run", required=True)
        peer.add_argument("--attempt", default="1")
    sender.add_argument("--input", required=True, type=Path)
    receiver.add_argument("--commit", required=True)
    receiver.add_argument("--output", required=True, type=Path)
    receiver.add_argument("--bytes", required=True, type=int)
    receiver.add_argument("--sha256", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "send":
            send(args.repo, args.run, args.attempt, args.input)
        else:
            receive(args.repo, args.run, args.attempt, args.commit, args.output, args.bytes, args.sha256)
    except (InvalidTag, KeyError, OSError, ValueError, TimeoutExpired):
        parser.exit(1, "The single-use encrypted ribbon verification transfer failed.\n")


if __name__ == "__main__":
    main()
