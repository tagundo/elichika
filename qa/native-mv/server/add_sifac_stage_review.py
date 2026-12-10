"""Attach a conversion review to an existing .sifasmv without changing its native assets."""

import argparse
import json
import os
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_mv_song_pack import _encode, _entry, _verify_written, pack
from mv_song_stage_review import MAX_BYTES
from sifac_pack_gate import require_song_pack_gate


def add_review(source, output, target, review, *, expected_sha256=None):
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with pack._archive(source, expected_sha256) as original:
        package = pack._read_package(original)
        if target not in package.profiles:
            raise ValueError("The MV package has no matching playback target.")
        manifest = pack._manifest(original)
        manifest["stageReview"] = {**package.stage_reviews, target: review}
        with TemporaryDirectory(prefix=".sifac-stage-review-", dir=output.parent) as directory:
            staged = Path(directory) / "reviewed.sifasmv"
            with ZipFile(staged, "x") as revised:
                revised.writestr(_entry("manifest.json"), _encode(manifest))
                for entry in original.infolist():
                    if entry.filename != "manifest.json":
                        with original.open(entry) as body, revised.open(_entry(entry.filename), "w") as destination:
                            copyfileobj(body, destination, pack.CHUNK)
            _verify_written(staged)
            # Same travel as the source pack, and that travel proven against the SIFAC source (travel anchors).
            require_song_pack_gate(staged, reference=source)
            staged.chmod(0o600)
            if os.name == "nt":
                os.rename(staged, output)
            else:
                os.link(staged, output)
    return pack.describe(output, include_sha256=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--target", choices=pack.TARGETS, required=True)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    try:
        with args.review.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("The SIFAC stage review is too large.")
        result = add_review(args.source, args.output, args.target, pack._json(raw), expected_sha256=args.sha256)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))
