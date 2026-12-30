#!/usr/bin/env python3
"""Collect what the SIFAC installer needs besides the song and stage files, from the Elichika 17.39 or 17.45 app.

    python3.13 -I ci/build_sifac_kit.py --apk elichika-17.39.apk --output sifac-kit.zip

The kit holds the catalog, the neutral stage effect and the corrections of 65 timelines and 30 stages.
Nothing of the app is run: its constants are read from the compiled modules. The kit is an input of a
build or of the installer and is never committed. The same app gives the same kit, byte for byte;
sifac_catalog.py pins its table of contents.
"""
import argparse
import base64
import dis
import hashlib
import importlib.util
import io
import json
import marshal
from pathlib import Path
import shutil
import sys
import zipfile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sifac_catalog  # noqa: E402

APK = (597177432, "d3e14d800b1e03854aa0f4a908365627d677f900a080815fe62c6b212a714eff")
# The reconstructed, unsigned 17.45 test input has its own exact byte pin.
APK_1745 = (599516248, "67516cabdf09b01eb5845968df42eba2bed5d6795554021f866b75a3710f64a6")
APP_KITS = {APK: sifac_catalog.KIT, APK_1745: sifac_catalog.KIT_1745}
MODULES = "assets/chaquopy/app.imy"


def need(ok, reason):
    if not ok:
        raise SystemExit(reason)


def module(archive, name):
    raw = archive.read(name + ".pyc")
    need(raw[:4] == importlib.util.MAGIC_NUMBER, "Run this with the Python the app uses (3.13).")
    return marshal.loads(raw[16:])


def function(code, name):
    return next(part for part in code.co_consts if hasattr(part, "co_code") and part.co_name == name)


def table(code, name):
    """The value of a local built from constants only, without running anything."""
    stack = []
    for step in dis.get_instructions(code):
        kind, value = step.opname, step.argval
        if kind == "LOAD_CONST":
            stack.append(value)
        elif kind in ("BUILD_LIST", "BUILD_TUPLE"):
            split = len(stack) - value
            stack[split:] = [list(stack[split:])]
        elif kind == "LIST_APPEND":
            item = stack.pop()
            stack[-value].append(item)
        elif kind == "BUILD_MAP" and value == 0:
            stack.append({})
        elif kind == "MAP_ADD":
            item, key = stack.pop(), stack.pop()
            stack[-value][key] = item
        elif kind == "BUILD_CONST_KEY_MAP":
            keys = stack.pop()
            split = len(stack) - value
            stack[split:] = [dict(zip(keys, stack[split:]))]
        elif kind == "DICT_UPDATE":
            item = stack.pop()
            stack[-value].update(item)
        elif kind == "STORE_FAST" and value == name:
            return stack.pop()
        elif kind != "EXTENDED_ARG":
            stack = []
    raise SystemExit("Table not found: " + name)


def constant(code, name):
    """A module level string."""
    steps = list(dis.get_instructions(code))
    return next(a.argval for a, b in zip(steps, steps[1:])
                if a.opname == "LOAD_CONST" and b.opname in ("STORE_NAME", "STORE_GLOBAL") and b.argval == name)


def timelines(code):
    packed = max((value for value in function(code, "_install_gaze").co_consts if isinstance(value, str)), key=len)
    return timeline_files(packed)


def timeline_files(packed):
    result, files = {}, {}
    for song, (path, old, new, digest, size, steps) in json.loads(zlib.decompress(base64.b64decode(packed))).items():
        literal, ops = bytearray(), []
        for step in steps:
            if isinstance(step, str):
                step, start = base64.b64decode(step, validate=True), len(literal)
                literal += step
                ops.append([-1, len(literal) - start])
            else:
                ops.append(step)
        files[f"timelines/{song}.diff"] = bytes(literal)
        result[song] = {"asset": path, "source": old, "pack": new, "sha256": digest, "size": size, "ops": ops}
    return result, files


def build(apk):
    files = {}
    with zipfile.ZipFile(apk) as app, zipfile.ZipFile(io.BytesIO(app.read(MODULES))) as modules:
        bank, units = module(modules, "sifac_bank_index"), module(modules, "adminui/tools/sifac_units")
        files["sifac_bank_index.json"] = zlib.decompress(base64.b64decode(constant(bank, "DATA")))
        files["stage-effect.bin"] = base64.b64decode(constant(bank, "NEUTRAL"))
        songs, diffs = timelines(units)
        files.update(diffs)
        stages = {}
        for code, (path, old, new, digest, size, ops, literal) in table(function(units, "_install_bodies"), "patches").items():
            stages[code] = {"asset": path, "source": old, "pack": new, "sha256": digest, "size": size, "ops": ops}
            data = app.read(f"assets/sifac-patches/{code}.diff")
            need(hashlib.sha256(data).hexdigest() == literal, "Damaged correction " + code)
            files[f"stages/{code}.diff"] = data
    index = {"schema": 1, "timelines": songs, "stages": stages,
             "files": {name: [len(data), hashlib.sha256(data).hexdigest()] for name, data in files.items()}}
    files["kit.json"] = json.dumps(index, sort_keys=True, separators=(",", ":")).encode()
    return files


def add_to_app(kit, resources):
    """Check a finished sifac-kit.zip and put it beside the Python folder of an app, where the installer looks."""
    ready = sifac_catalog.Kit(kit)
    for name in ready.index["files"]:
        ready.read(name)
    target = Path(resources) / (sifac_catalog.KIT_NAME + ".zip")
    shutil.copyfile(kit, target)
    return {"name": target.name, "bytes": target.stat().st_size, "kit_json_sha256": ready.manifest_sha256}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="a new .zip, or a new folder")
    args = parser.parse_args()
    with args.apk.open("rb") as stream:
        expected = APP_KITS.get((args.apk.stat().st_size, hashlib.file_digest(stream, "sha256").hexdigest()))
        need(expected, "Use the pinned Elichika 17.39 or unsigned 17.45 APK.")
    need(not args.output.exists(), "The output exists already.")
    files = build(args.apk)
    size, digest = len(files["kit.json"]), hashlib.sha256(files["kit.json"]).hexdigest()
    need((size, digest) == expected[1:], f"Unexpected kit: kit.json {size} {digest}")
    if args.output.suffix == ".zip":
        with zipfile.ZipFile(args.output, "x", zipfile.ZIP_DEFLATED) as out:
            for name in sorted(files):
                out.writestr(zipfile.ZipInfo(name), files[name], zipfile.ZIP_DEFLATED)
    else:
        for name, data in files.items():
            path = args.output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    print(f"{len(files)} files, kit.json {size} {digest}")


if __name__ == "__main__":
    main()
