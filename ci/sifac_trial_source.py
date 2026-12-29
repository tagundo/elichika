"""Fetch the pinned trial inputs with expiring, file-specific download links.

No repository credential is needed here. Only the runner can open the short-lived
transfer envelope. There are no Archive credentials in this job step.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

TEMP = Path(os.environ["RUNNER_TEMP"])
KEY = TEMP/"trial.pem"
BATCH = Path("trial/batch.json")
INCREMENTAL = __name__ == "__main__" and BATCH.is_file()
DATA = json.loads((BATCH if INCREMENTAL else Path("trial/input.json")).read_bytes())


def prepare():
    os.umask(0o077)
    subprocess.run(["openssl", "genrsa", "-out", str(KEY), "3072"], check=True)
    public = subprocess.check_output(["openssl", "rsa", "-in", str(KEY), "-noout", "-modulus"])
    modulus = public.decode().strip().split("=")[1]
    assert re.fullmatch("[0-9A-F]{768}", modulus)
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for i in range(4):
            print(f"part{i}={modulus[192*i:192*i+192]}", file=out)
    (TEMP/"issuer.txt").write_text(os.environ["GITHUB_SHA"] + "\n")


class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def get_blob(opener, generation):
    root = "https://api.github.com/repos/tagundo/elichika"
    name = "trial/requests/" + os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"] + "-" + str(generation) + ".json"
    ref = urllib.parse.quote(os.environ["GITHUB_REF_NAME"], safe="")
    headers = {"Authorization": "Bearer " + os.environ["GH_TOKEN"]}
    def get(path):
        req = urllib.request.Request(root + path, headers=headers)
        with opener.open(req, timeout=20) as src:
            return base64.b64decode(json.loads(src.read(260000))["content"])
    for _ in range(90):
        try:
            request = json.loads(get("/contents/" + name + "?ref=" + ref))
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            time.sleep(8)
            continue
        assert request["commit"] == os.environ["GITHUB_SHA"]
        assert re.fullmatch("[0-9a-f]{40}", request["envelope"])
        data = get("/git/blobs/" + request["envelope"])
        return json.loads(data)
    raise SystemExit("Transfer request timed out.")


def fetch(opener, encrypted, row):
    command = ["openssl", "pkeyutl", "-decrypt", "-inkey", str(KEY),
               "-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256",
               "-pkeyopt", "rsa_mgf1_md:sha256"]
    parts = encrypted if isinstance(encrypted, list) else [encrypted]
    song = row["song"]
    chunk = 45 * 2**20
    split = song["size"] >= 100 * 2**20
    assert len(parts) == ((song["size"] + chunk - 1) // chunk if split else 1)
    dest = TEMP / song["sha256"]
    digest = hashlib.sha256()
    with dest.open("xb") as out:
        for i, cipher in enumerate(parts):
            link = subprocess.check_output(command, input=bytes.fromhex(cipher)).decode("ascii")
            url = urllib.parse.urlsplit(link)
            assert url.scheme == "https" and url.netloc == "raw.githubusercontent.com"
            assert url.path.startswith("/tagundo/SIFAS-Client/" + row["source"] + "/")
            assert url.path.endswith(".sifasmv" + (f".part{i:03d}" if split else "")) and not url.fragment
            end = min(song["size"], (i + 1) * chunk) if split else song["size"]
            for retry in range(5):
                try:
                    stream = opener.open(link, timeout=90)
                    break
                except urllib.error.HTTPError as exc:
                    if retry == 4 or exc.code not in (429, 500, 502, 503, 504):
                        raise
                    time.sleep(2 + retry)
            with stream as src:
                while block := src.read(1 << 20):
                    if out.tell() + len(block) > end:
                        raise ValueError("oversized")
                    out.write(block)
                    digest.update(block)
            assert out.tell() == end
    assert dest.stat().st_size == song["size"] and digest.hexdigest() == song["sha256"]
    print("Checked", song["file"], dest.stat().st_size, flush=True)


def receive():
    import concurrent.futures
    def one(pair):
        enc, item = pair
        dest = TEMP / item["song"]["sha256"]
        if dest.is_file():
            with dest.open("rb") as src:
                if hashlib.file_digest(src, "sha256").hexdigest() == item["song"]["sha256"]:
                    return True
            dest.unlink()
        try:
            fetch(urllib.request.build_opener(Direct()), enc, item)
            return True
        except urllib.error.HTTPError as exc:
            print("Source status", exc.code, item["song"]["file"], flush=True)
        except Exception:
            print("Incomplete source", item["song"]["file"], flush=True)
        return False
    try:
        for generation in range(5):
            envelopes = get_blob(urllib.request.build_opener(Direct()), generation)
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                checks = list(pool.map(one, zip(envelopes, DATA["files"], strict=True)))
            if len(checks) == 8 and all(checks):
                return
        raise SystemExit("Transfer not verified.")
    finally:
        KEY.unlink(missing_ok=True)


if __name__ == "__main__":
    {"prepare": prepare, "receive": receive}[sys.argv[1]]()
