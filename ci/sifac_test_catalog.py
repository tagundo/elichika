"""Generate an index from committed private GitHub files. No public release or upload."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adminui.tools import sifac_github as trial
import mv_song_pack


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


def _number(path):
    return int(trial.FILE.fullmatch(path)[3])


def _stage(row):
    return row["song"]["live_id"], trial.FILE.fullmatch(row["path"])[4]


def _checked_revision(root, row):
    path = root / row["path"]
    # Old packs remain available for manual recovery. Never infer a revision from a filename alone.
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Keep the previous pack for recovery: {path.name}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != row["song"]["sha256"]:
            raise ValueError(f"Pack bytes changed: {path.name}")
    with zipfile.ZipFile(path) as archive:
        revision = mv_song_pack._revision(json.loads(archive.read("catalog/standalone.json")))
    if revision != _number(row["path"]):
        raise ValueError(f"Pack revision mismatch: {path.name}")
    return revision


def _carry(root, previous, rows):
    """Keep every previously offered route. Only supersede a removed pack on the same stage."""
    by_path = {row["path"]: row for row in rows}
    prior_paths = {row["path"] for row in previous}
    for old in previous:
        path = old["path"]
        if path in by_path:
            row = by_path[path]
            if row != {k: v for k, v in old.items() if k not in ("local_bases", "archived")}:
                raise ValueError(f"Use a new versioned filename for {path}")
            bases = set(old.get("local_bases", ()))
        else:
            newer = [r for r in rows if r["path"] not in prior_paths and _stage(r) == _stage(old)
                     and _number(r["path"]) > _number(path) and (not old["fresh"] or r["fresh"])]
            if len(newer) != 1:
                raise ValueError(f"Missing or ambiguous successor for {path}")
            row, = newer
            if _checked_revision(root, row) <= _checked_revision(root, old):
                raise ValueError(f"Revision did not increase for {path}")
            bases = set(old["song"]["catalogs"]) | set(old["replaces"]) | set(old.get("local_bases", ()))
        bases.update(row.get("local_bases", ()))
        bases.difference_update(row["replaces"], row["song"]["catalogs"])
        if bases:
            row["local_bases"] = sorted(bases)


def _parts(root, source, song, commit=None):
    """Before commit, materialize small Git blobs. At publication, verify every blob against the pack."""
    digests = []
    with source.open("rb") as stream:
        while data := stream.read(trial.PART_SIZE):
            rel = trial.chunk_path(song["sha256"], len(digests))
            path = root / rel
            if path.resolve() != path:
                raise ValueError("Unsafe chunk path")
            if commit is None:
                path.parent.mkdir(parents=True, exist_ok=True)
                if not path.exists():
                    with path.open("xb") as out:
                        out.write(data)
            if not path.is_file() or path.read_bytes() != data:
                raise ValueError(f"Invalid chunk: {rel}")
            if commit and git(root, "rev-parse", commit + ":" + rel) != git(root, "hash-object", "--no-filters", rel):
                raise ValueError(f"Not the committed bytes of {rel}")
            digests.append(hashlib.sha256(data).hexdigest())
    return digests


def archive(root, paths):
    """Extract exact target and embedded catalog bytes once, before the payload commit."""
    root = root.resolve()
    folder = root / "catalogs"
    if folder.is_symlink():
        raise ValueError("Unsafe archive directory")
    folder.mkdir(exist_ok=True)
    for path in paths:
        source = root / path
        if not trial.FILE.fullmatch(path) or source.resolve() != source or not source.is_file():
            raise ValueError("Invalid pack path")
        row = trial.describe(source, path, True)
        if row["song"]["size"] >= trial.SINGLE_LIMIT:
            _parts(root, source, row["song"])
        expected = set(row["song"]["catalogs"] + row["replaces"])
        with zipfile.ZipFile(source) as z:
            for key in z.namelist():
                if not key.startswith("catalog/standalone."):
                    continue
                raw = z.read(key)
                digest = hashlib.sha256(raw).hexdigest()
                expected.remove(digest)
                dest = folder / (digest + ".json")
                if dest.is_symlink() or (dest.exists() and dest.read_bytes() != raw):
                    raise ValueError(f"Damaged or unsafe catalog: {dest.name}")
                if not dest.exists():
                    with dest.open("xb") as out:
                        out.write(raw)
        if expected:
            raise ValueError(f"Missing catalog in {path}")


def _require_archive(root, commit, rows):
    checked = set()
    for row in rows:
        bases = row.get("local_bases", [])
        for digest in row["song"]["catalogs"] + row["replaces"] + bases:
            if digest not in checked:
                path = "catalogs/" + digest + ".json"
                raw = subprocess.check_output(["git", "-C", root, "show", commit + ":" + path])
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise ValueError(f"Damaged catalog in payload commit: {path}")
                checked.add(digest)
        if bases:
            row["archived"] = True


def build(root, paths, upgrades):
    root = root.resolve()
    commit = git(root, "rev-parse", "HEAD")
    if len(paths) != len(set(paths)) or not set(upgrades).issubset(paths):
        raise ValueError("List each pack once, including all upgrade-only packs.")
    rows = []
    for path in sorted(paths):
        source = root / path
        if not trial.FILE.fullmatch(path) or source.resolve() != source or not source.is_file():
            raise ValueError("Invalid pack path")
        # The branch may move while a tester is choosing a song. Always pin the payload commit.
        row = trial.describe(source, path, path not in upgrades)
        if row["song"]["size"] >= trial.SINGLE_LIMIT:
            row["parts"] = _parts(root, source, row["song"], commit)
        elif git(root, "rev-parse", commit + ":" + path) != git(root, "hash-object", "--no-filters", path):
            raise ValueError(f"Not the committed bytes of {path}")
        rows.append(row)
    if git(root, "ls-tree", "--name-only", commit, "--", trial.INDEX):
        raw = subprocess.check_output(["git", "-C", root, "show", commit + ":" + trial.INDEX])
        _, previous = trial.parse(raw)
        _carry(root, previous["packs"], rows)
    _require_archive(root, commit, rows)
    data = (json.dumps(dict(schema="sifac-github/1", commit=commit, packs=rows),
                       indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    _, doc = trial.parse(data)
    from adminui.tools import sifac_stage_download as stages
    offers = root / stages.INDEX
    if offers.is_symlink():
        raise ValueError("Expected a regular stage index")
    if offers.exists():
        # Do not silently break the private stage list when retiring a source pack.
        stages.parse(offers.read_bytes(), doc)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("packs", nargs="+", help="repo-relative paths")
    parser.add_argument("--upgrade-only", action="append", default=[])
    parser.add_argument("--archive-only", action="store_true", help="extract exact catalogs before committing packs")
    args = parser.parse_args()
    if args.archive_only:
        archive(args.checkout, args.packs)
        sys.exit(0)
    output = build(args.checkout, args.packs, args.upgrade_only)
    dest = args.checkout / trial.INDEX
    if dest.is_symlink():
        raise ValueError("Expected a regular index file")
    trial.mv_download._library()._atomic_write(dest, output)
    print(hashlib.sha256(output).hexdigest(), dest)
