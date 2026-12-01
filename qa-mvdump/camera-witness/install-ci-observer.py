"""Install the camera witness in one disposable QA copy, without dump log blobs."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import sys

SAMPLER_SHA = "085660f2d3f0f6909393c31e320fb8caf4bbac3c6d4872a06aea06ebf7a7e5e6"
ANCHOR = b"    return Dumper(c, Config()).run()\n"
REPLACEMENT = b"""    from camera_witness_host import build_dumper
    witness = build_dumper(Dumper, Path(__file__).with_name("display01-role-plan.json"))
    # This run consumes only the narrow Camera1 report. Preserve the sampler's
    # live timing, cleanup, and local output while omitting raw log blobs.
    witness.emit = lambda self, doc: []
    return witness(c, Config()).run()
"""


def caption_recovery(qa, source):
    floor = source.with_name("camera-witness-floor")
    pins = json.loads((floor / "pins.json").read_text())
    sys.path.insert(0, str(floor))
    try:
        recipe = runpy.run_path(str(floor / "install.py"))
    finally:
        sys.path.pop(0)
    verify = recipe["verify"]
    helper_name = "floor_settings_captions.py"
    helper = verify((floor / helper_name).read_bytes(), pins["sourceFiles"][helper_name], "shared caption recognizer")
    driver = qa / "native_download_driver.py"
    original = verify(driver.read_bytes(), pins["downloadDriverInputSHA256"], "original download driver")
    patched = recipe["install_caption_recovery"](original)
    verify(patched, pins["downloadDriverInstalledSHA256"], "shared caption recovery driver")
    ast.parse(patched)
    ast.parse(helper)
    return driver, patched, qa / helper_name, helper


def install(qa, source):
    path = qa / "mvdump_sampler.py"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != SAMPLER_SHA or data.count(ANCHOR) != 1:
        raise ValueError("Original QA sampler copy differs")
    patched = data.replace(ANCHOR, REPLACEMENT)
    ast.parse(patched)
    driver, fixed, helper_path, helper = caption_recovery(qa, source)
    for name in ("camera_witness_host.py", "display01-role-plan.json", "camera_witness_role_presence.py",
                 "display01-role-presence-plan.json"):
        shutil.copyfile(source / name, qa / name)
    driver.write_bytes(fixed)
    helper_path.write_bytes(helper)
    path.write_bytes(patched)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--qa", required=True, type=Path)
    options = args.parse_args()
    install(options.qa, Path(__file__).resolve().parent)
