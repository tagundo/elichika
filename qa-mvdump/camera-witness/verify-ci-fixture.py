"""Verify the disposable original test APK and its observer-compatible engine."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

CLIENT = "69649940ed03730cb312644f407e802824d93f1f1f30a2c3bf3b16511605dc5b"
UNITY = "ed307e29ccb15b857749334da2b23e04021c6299849050d9f81d0cc7af6602e4"
FRIDA = "65770e25c81e5a2d83d6d11f6529701ebe22dce73d3e38d515881f036b77f7d9"
TOOLKIT = "c04501f6ad25184dd63deadd9e976e835756ad2c"
SERVER = "51727bae11df587bb49bb0a0fd69a270018c380b"
BASE = "b3b904b8d29b5ed3e21b97e94571c6810a8927b2130c23e2924ddad6b1d821c1"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verify(folder, out):
    apk = folder / "client.apk"
    frida = folder / "frida-server.xz"
    if apk.stat().st_size != 83654520 or digest(apk) != CLIENT or digest(frida) != FRIDA:
        raise ValueError("Pinned QA fixture differs")
    with ZipFile(apk) as archive:
        member = "lib/arm64-v8a/libunity.so"
        if archive.namelist().count(member) != 1:
            raise ValueError("Expected one original ARM64 libunity.so")
        with archive.open(member) as image:
            if hashlib.file_digest(image, "sha256").hexdigest() != UNITY:
                raise ValueError("Original ARM64 Unity image differs")
    payload = {
        "schema": "elichika-display01-fixture/1",
        "clientAssetId": 760565296, "clientAPK": "LLAS_GL_FOVMOD_2026.11.18.7.apk",
        "clientSHA256": CLIENT, "unitySHA256": UNITY, "fridaServerSHA256": FRIDA,
        "toolkitSHA": TOOLKIT, "serverSHA": SERVER, "baseAgentSHA256": BASE,
    }
    out.write_text(json.dumps(payload, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    verify(args.fixtures, args.out)
