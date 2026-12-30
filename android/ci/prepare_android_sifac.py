"""Prepare the private Android installer assets from the verified 17.45 base APK.
Run with Python 3.13. The inputs are data only. No APK code is imported.
"""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ci"))
from build_sifac_kit import MODULES, constant, function, module, need, table

APK = "b9348aae293c226f7c37adeb7b6cd6a74b71953757e5757a60c021d4f80b5eb1"
IMY = "778c2e30a4be3cba0cc593b952cdb220b11bbe2ad295bd4aee3663ca3d18f510"


def metadata(blob):
    need(hashlib.sha256(blob).hexdigest() == IMY, "Unexpected Android installer modules")
    with zipfile.ZipFile(io.BytesIO(blob)) as modules:
        bank = module(modules, "sifac_bank_index")
        controls = module(modules, "sifac_local_index")
        units = module(modules, "adminui/tools/sifac_units")
        raw = zlib.decompress(base64.b64decode(constant(bank, "DATA"), validate=True))
        need(hashlib.sha256(raw).hexdigest() == constant(bank, "HASH"), "Catalog mismatch")
        stages = table(function(units, "_install_bodies"), "patches")
        gaze = max((s for s in function(units, "_install_gaze").co_consts if isinstance(s, str)), key=len)
        need(len(stages) == 30 and len(json.loads(zlib.decompress(base64.b64decode(gaze)))) == 65,
             "Wrong stage or timeline count")
        return dict(catalog=constant(bank, "DATA").decode("ascii"), neutral=constant(bank, "NEUTRAL"),
                    controls=constant(controls, "BANK"), count=constant(controls, "APK"), stages=stages,
                    gaze=gaze, revisions=[s for s in function(units, "check_missing").co_consts
                                          if isinstance(s, str) and re.fullmatch("[a-f0-9]{64}", s)])


def prepare(source, output):
    with source.open("rb") as handle:
        need(hashlib.file_digest(handle, "sha256").hexdigest() == APK, "Use verified Elichika 17.45")
        with zipfile.ZipFile(handle) as apk:
            data = metadata(apk.read(MODULES))
            root = "assets/sifac-runtime/"
            index = apk.read(root + "index")
            need(hashlib.sha256(index).hexdigest() == data["controls"], "Runtime index mismatch")
            files = [row.split(" ") for row in index.decode("ascii").splitlines()]
            need(len(files) == data["count"], "Incomplete runtime")
            with tempfile.TemporaryDirectory(dir=output.parent) as work:
                assets = Path(work) / "assets"
                apk.extract(root + "index", work)
                for name, size, digest in files:
                    path = root + name
                    record = apk.getinfo(path)
                    with apk.open(record) as f:
                        need(record.file_size == int(size) and hashlib.file_digest(f, "sha256").hexdigest() == digest,
                             "Runtime file mismatch " + name)
                    apk.extract(record, work)
                for code, row in data["stages"].items():
                    name = "assets/sifac-patches/" + code + ".diff"
                    with apk.open(name) as f:
                        need(hashlib.file_digest(f, "sha256").hexdigest() == row[-1], "Wrong stage " + code)
                    apk.extract(name, work)
                (assets / "sifac-android.json").write_text(json.dumps(data, separators=(",", ":")), encoding="ascii")
                need(not output.exists(), "Choose an empty destination outside the source tree")
                shutil.move(assets, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.apk, args.output)
