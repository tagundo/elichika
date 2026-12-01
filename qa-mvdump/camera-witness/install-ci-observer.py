"""Install the camera witness in one disposable QA copy, without dump log blobs."""
import argparse
import ast
import hashlib
from pathlib import Path
import shutil

SAMPLER_SHA = "085660f2d3f0f6909393c31e320fb8caf4bbac3c6d4872a06aea06ebf7a7e5e6"
ANCHOR = b"    return Dumper(c, Config()).run()\n"
REPLACEMENT = b"""    from camera_witness_host import build_dumper
    witness = build_dumper(Dumper, Path(__file__).with_name("display01-role-plan.json"))
    # This run consumes only the narrow Camera1 report. Preserve the sampler's
    # live timing, cleanup, and local output while omitting raw log blobs.
    witness.emit = lambda self, doc: []
    return witness(c, Config()).run()
"""


def install(qa, source):
    path = qa / "mvdump_sampler.py"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != SAMPLER_SHA or data.count(ANCHOR) != 1:
        raise ValueError("Original QA sampler copy differs")
    patched = data.replace(ANCHOR, REPLACEMENT)
    ast.parse(patched)
    for name in ("camera_witness_host.py", "display01-role-plan.json", "camera_witness_role_presence.py",
                 "display01-role-presence-plan.json"):
        shutil.copyfile(source / name, qa / name)
    path.write_bytes(patched)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--qa", required=True, type=Path)
    options = args.parse_args()
    install(options.qa, Path(__file__).resolve().parent)
