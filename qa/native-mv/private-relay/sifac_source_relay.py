"""Pass an original download link to a single-use verification worker."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit


_OAEP = ("-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256")
_MAX_TICKET = 256
_MAX_SOURCE = 190
_SOURCE_PROGRESS = re.compile(rb"(?:Original base package [0-9]{1,5} MiB processed\."
                              rb"|Verified [0-9]{1,3} original source components for song 0540\.)\n")


def _source(raw):
    if len(raw) > _MAX_SOURCE:
        raise ValueError("The private source ticket is too large.")
    document = json.loads(raw)
    if not isinstance(document, dict) or set(document) - {"url", "password"}:
        raise ValueError("Invalid private source ticket fields.")
    url, password = document.get("url"), document.get("password", "")
    if not isinstance(url, str) or not isinstance(password, str) or not url.isascii() or not password.isascii():
        raise ValueError("Invalid private source ticket values.")
    if any(ord(char) <= 32 or ord(char) == 127 for char in url) or any(ord(char) < 32 for char in password):
        raise ValueError("Invalid whitespace in the private source ticket.")
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.port not in (None, 443) or parts.username is not None
            or not (host == "gigafile.nu" or host.endswith(".gigafile.nu") or host == "mega.nz")):
        raise ValueError("The private source ticket must use the supplied archive service.")
    return url, password


def _openssl(args, data=None):
    result = subprocess.run(["openssl", *args], input=data, capture_output=True, check=False)
    if result.returncode:
        raise ValueError("The private source ticket could not be processed.")
    return result.stdout


def prepare(directory):
    directory.mkdir(mode=0o700)
    private = directory / "private.pem"
    with private.open("xb") as stream:
        stream.write(_openssl(["genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"]))
    return _openssl(["pkey", "-in", str(private), "-pubout"])


def seal(public, raw):
    _source(raw)
    ciphertext = _openssl(["pkeyutl", "-encrypt", "-pubin", "-inkey", str(public), *_OAEP], raw)
    if len(ciphertext) != _MAX_TICKET:
        raise ValueError("The verification worker key has an unexpected size.")
    return base64.b64encode(ciphertext)


def run_once(private, ticket, command):
    with ticket.open("rb") as source:
        ciphertext = base64.b64decode(source.read(512).strip(), validate=True)
    if len(ciphertext) != _MAX_TICKET:
        raise ValueError("Invalid private source ticket size.")
    if not command:
        raise ValueError("Choose the source extraction command.")
    try:
        url, password = _source(_openssl(["pkeyutl", "-decrypt", "-inkey", str(private), *_OAEP], ciphertext))
    finally:
        private.unlink()
    environment = {key: value for key, value in os.environ.items()
                   if key not in {"GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN"}}
    environment.update(SIFAC_ORIGINAL_URL=url, SIFAC_ORIGINAL_PASSWORD=password)
    with subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as extraction:
        for line in extraction.stdout:
            if _SOURCE_PROGRESS.fullmatch(line):
                print(line.decode("ascii").rstrip(), flush=True)
        code = extraction.wait()
    if code:
        raise ValueError(f"The private original-source extraction failed with status {code}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("prepare")
    create.add_argument("directory", type=Path)
    encode = actions.add_parser("seal")
    encode.add_argument("public", type=Path)
    run = actions.add_parser("run")
    run.add_argument("private", type=Path)
    run.add_argument("ticket", type=Path)
    run.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "prepare":
            sys.stdout.buffer.write(prepare(args.directory))
        elif args.action == "seal":
            sys.stdout.buffer.write(seal(args.public, sys.stdin.buffer.read(_MAX_SOURCE + 1)) + b"\n")
        else:
            command = args.command[1:] if args.command[:1] == ["--"] else args.command
            run_once(args.private, args.ticket, command)
    except (OSError, ValueError):
        parser.exit(1, "The private source handoff failed. Check its input, key, and extractor.\n")


if __name__ == "__main__":
    main()
