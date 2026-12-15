"""Check the complete published index, then download changed songs and affected stage links."""
from pathlib import Path
import json
import os
import re
import subprocess
import tempfile
import time
from unittest.mock import patch
from urllib.request import urlopen

from adminui.jobs import Job
from adminui.tools import sifac_archive as archive


def select(current, previous=None):
    _, songs, offers = current
    _, old_songs, old_offers = previous or (None, {}, {})
    changed = {key for key, row in songs.items() if old_songs.get(key) != row}
    stages = {key for key, offer in offers.items() if old_offers.get(key) != offer}
    # Also exercise links whose installed base gained a new upgrade history.
    stages.update(k for k, (base, _, _) in offers.items() if base["song"]["sha256"] in changed)
    return {
        "songs": [row["song"] for k, row in songs.items() if k in changed],
        "stages": [entry for key, (_, _, link) in offers.items() if key in stages
                   for entry in link["assets"]],
    }


def previous(event, before):
    # A manual run or any simultaneous downloader change must exercise all files.
    if event != "push" or not re.fullmatch("[0-9a-f]{40}", before):
        return None
    def git(*args):
        return subprocess.check_output(["git", *args])
    try:
        if git("rev-parse", "HEAD^").decode().strip() != before:
            return None
        if git("diff", "--name-only", before, "HEAD") != b"trial/active.json\n":
            return None
        return archive.parse(git("show", before + ":trial/active.json"))
    except (subprocess.CalledProcessError, ValueError, KeyError):
        return None


def match_index(expected, read, sleep):
    # A public CDN may temporarily return the previous revision just after activation.
    for attempt in range(31):
        try:
            if read() == expected:
                return
        except (ValueError, OSError):
            pass
        if attempt < 30:
            sleep(10)
    raise ValueError("The public index did not converge on this activation")


def run():
    current = archive.parse(Path("trial/active.json").read_bytes())
    old = previous(os.getenv("GITHUB_EVENT_NAME"), os.getenv("PRIOR_SHA", ""))
    match_index(current, archive.read, time.sleep)
    expected = json.loads(Path("trial/input.json").read_bytes())["sessions"]
    selected = select(current, old)
    print("Full check" if old is None else "Changed entries", {k: len(v) for k, v in selected.items()})
    with tempfile.TemporaryDirectory() as folder, patch.object(archive.mv, "_root", return_value=Path(folder)):
        for kind, rows in selected.items():
            if not rows:
                continue
            with urlopen("https://archive.org/metadata/" + archive.HOSTS[kind], timeout=35) as src:
                meta = json.load(src)
            if meta["metadata"]["elichikasession"] != expected[kind]:
                raise ValueError("Unexpected Archive.org item")
            have = {row["name"]: row for row in meta["files"]}
            for ref in rows:
                assert str(ref["size"]) == str(have[ref["file"]]["size"])
                sha = ref["sha256"]
                started = time.monotonic()
                file = archive.fetch(Job("live", "archive"), kind, [ref])[sha]
                assert archive.mv._library().sha256_file(file) == (ref["size"], sha)
                if kind == "songs":
                    desc = archive.trial.describe(file, "", current[1][sha]["fresh"])
                    del desc["path"]
                    assert desc == current[1][sha]
                print("Verified", ref["file"], sha, "seconds", round(time.monotonic() - started, 2))


if __name__ == "__main__":
    run()
