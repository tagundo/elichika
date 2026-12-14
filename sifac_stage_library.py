#!/usr/bin/env python3
"""Maintainer helper for the SIFAC stage library (assetdata/sifac_stage_library.json).

Converted SIFAC stage packs are separate data, one file per stage. Elichika downloads them only
from the maintainer's archive.org item and the GitHub release of tagundo/elichika, and checks each
file against the size and SHA-256 pinned in the manifest. This script turns converted stage pack
files into manifest entries plus an upload folder, and checks a manifest or a folder of files.
It uses only the standard library and never touches the network.

  python3 -I sifac_stage_library.py add --out NEW_DIR [--manifest PATH]
          [--archive-item ITEM] [--github-tag TAG] [--relocate-files DIR]
          [--stage ID SOURCE PACK_FILE ...] [--thumbnail ID PNG_FILE ...]
  python3 -I sifac_stage_library.py check [--manifest PATH] [--files DIR [--only-present]]
  python3 -I sifac_stage_library.py format [--manifest PATH]

A stage entry may pin a thumbnail: one PNG picture of the stage, rendered from the stage's own 3D
data with the same fixed camera for every stage (qa/native-mv/server/sifac_stage_thumbnail.py). It
is published next to the stage file (same archive.org item and GitHub release, never committed) as
sifacstage_<id>_thumb_<sha256[:16]>.png and pinned by size and SHA-256 like the stage file:

  "thumbnail": {"file": "sifacstage_st011_thumb_0123456789abcdef.png", "size": 61234, "sha256": "..."}

The server admin page (SIFAC stages) shows it next to each stage choice; a stage without one, or
whose thumbnail cannot be fetched, is shown by name only. A new stage version keeps its thumbnail.

See docs/sifac_stage_library.ko.md. The validation rules match assetdata/sifac_stages.go; the
shared cases in tests/fixtures/sifac_stage_library_cases.json keep them identical.
"""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import sys
import tempfile
from urllib.parse import quote

REPOSITORY = Path(__file__).resolve().parent
DEFAULT_MANIFEST = REPOSITORY / "assetdata" / "sifac_stage_library.json"
GITHUB_REPOSITORY = "tagundo/elichika"
ARCHIVE_DOWNLOAD_BASE = "https://archive.org/download/"
GITHUB_DOWNLOAD_BASE = "https://github.com/" + GITHUB_REPOSITORY + "/releases/download/"
# Printed into every archive.org upload command (the ownership markers) and into the command that
# creates the GitHub release.
ARCHIVE_ACCOUNT = "tagundo"
ARCHIVE_TITLE = "Elichika SIFAC stage library"
ARCHIVE_DESCRIPTION = ("Stage packs converted from SIFAC (School Idol Festival after school ACTIVITY) stage data "
                       "for the Elichika server, https://github.com/tagundo/elichika. Elichika downloads each file on demand "
                       "and checks its size and SHA-256 against assetdata/sifac_stage_library.json. No new license is asserted.")
RELEASE_TITLE = "SIFAC stage library"
RELEASE_NOTES = "SIFAC stage packs that Elichika downloads and checks automatically. Do not delete or replace these files."

SCHEMA = 1
MAX_SIZE = 256 << 20
MAX_STAGES = 512
MAX_VERSION = 999999
MAX_LINK_BYTES = 64 << 10
MAX_LINK_DEPTH = 32
MAX_THUMBNAIL_SIZE = 4 << 20
CHUNK = 1 << 20
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# The same archive.org identifier rule as tools/archive_inventory (5 to 80 characters). That tool
# does not adopt the stage item as it is; the stage upload workflow (ci/sifac_stage_upload.py)
# checks the identifier, elichikaaccount and the pinned elichikasession (archive_session).
ITEM = re.compile(r"[a-z0-9][a-z0-9_.-]{4,79}")
# The elichikasession marker of the archive.org item (secrets.token_hex(16)), pinned in the manifest.
SESSION = re.compile(r"[0-9a-f]{32}")
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
STAGE_ID = re.compile(r"st[0-9]{3,4}")
SOURCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")

LIBRARY_KEYS = ("schema", "archive_item", "archive_session", "github_release_tag", "stages")
STAGE_KEYS = ("id", "source", "version", "platform", "pack_name", "file", "size", "sha256")
OPTIONAL_STAGE_KEYS = ("link", "thumbnail")
THUMBNAIL_KEYS = ("file", "size", "sha256")


def pack_name(stage_id, version, sha):
    return f"sifacstage_{stage_id}_v{version}_{sha[:16]}"


def file_name(name):
    return name + ".bin"


def thumbnail_name(stage_id, sha):
    """The thumbnail's name in the stage namespace (no extension); its file adds ".png"."""
    return f"sifacstage_{stage_id}_thumb_{sha[:16]}"


def thumbnail_file(stage_id, sha):
    return thumbnail_name(stage_id, sha) + ".png"


def thumbnail_files(manifest):
    """Every pinned thumbnail in manifest order, in the shape of a stage entry (id, source, version,
    platform of the stage; pack_name, file, size, sha256 of the picture), like link files."""
    files = []
    for stage in manifest["stages"]:
        thumbnail = stage.get("thumbnail")
        if thumbnail is not None:
            files.append({"id": stage["id"], "source": stage["source"], "version": stage["version"],
                          "platform": stage["platform"], "pack_name": thumbnail_name(stage["id"], thumbnail["sha256"]),
                          "file": thumbnail["file"], "size": thumbnail["size"], "sha256": thumbnail["sha256"]})
    return files


def sha256_file(path):
    """Return (size, lowercase hex SHA-256), streaming the file in 1 MiB chunks."""
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as source:
        while chunk := source.read(CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _reject_constant(name):
    raise ValueError(f"{name} is not valid JSON")


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"number {text} is out of range")
    return value


def parse_manifest(data):
    """Decode strict UTF-8 JSON (no byte order mark, no NaN/Infinity, no duplicate keys), then validate."""
    if not isinstance(data, bytes):
        raise ValueError("manifest must be bytes")
    if data.startswith(b"\xef\xbb\xbf"):
        raise ValueError("manifest starts with a byte order mark")
    try:
        text = data.decode("utf-8")
        manifest = json.loads(text, object_pairs_hook=_no_duplicate_keys,
                              parse_constant=_reject_constant, parse_float=_finite_float)
    except UnicodeDecodeError:
        raise ValueError("manifest is not valid UTF-8") from None
    except RecursionError:
        raise ValueError("manifest nests too deeply") from None
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid JSON: {error}") from None
    validate(manifest)
    return manifest


def load_manifest(path=DEFAULT_MANIFEST):
    return parse_manifest(Path(path).read_bytes())


def _keys(obj, required, optional, where):
    if not isinstance(obj, dict):
        raise ValueError(f"{where} must be a JSON object")
    for key in obj:
        if key not in required and key not in optional:
            raise ValueError(f"unknown field {key!r}")
    for key in required:
        if key not in obj:
            raise ValueError(f"missing field {key!r}")


def _string(value, name):
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


def _tag_starts_with_v(tag):
    """A v* tag starts the APK and Docker release workflows (.github/workflows/android.yml, docker.yml)."""
    return tag[:1] in ("v", "V")


def _integer(value, name):
    if type(value) is not int:  # bool is not an integer here
        raise ValueError(f"{name} must be an integer")
    return value


def _check_link(link):
    # The limit applies to the canonical form below, never the source text: escapes, number
    # spellings and whitespace do not count. assetdata/sifac_stages.go computes the same length
    # from the decoded values (checkReservedJSON; repr(float) for numbers with a fraction or exponent).
    try:
        compact = json.dumps(link, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (UnicodeEncodeError, ValueError, TypeError) as error:
        raise ValueError(f"link: {error}") from None
    if len(compact) > MAX_LINK_BYTES:
        raise ValueError(f"link is larger than {MAX_LINK_BYTES} bytes")
    stack = [(link, 1)]
    while stack:
        value, depth = stack.pop()
        if isinstance(value, (dict, list)):
            if depth > MAX_LINK_DEPTH:
                raise ValueError(f"link nests deeper than {MAX_LINK_DEPTH} levels")
            children = value.values() if isinstance(value, dict) else value
            stack.extend((child, depth + 1) for child in children)
        elif type(value) is int:
            try:
                float(value)
            except OverflowError:
                raise ValueError("link: number is out of range") from None


def _validate_stage(stage):
    _keys(stage, STAGE_KEYS, OPTIONAL_STAGE_KEYS, "stage")
    stage_id = _string(stage["id"], "id")
    if not STAGE_ID.fullmatch(stage_id):
        raise ValueError(f"invalid id {stage_id!r}")
    source = _string(stage["source"], "source")
    if not SOURCE.fullmatch(source):
        raise ValueError(f"invalid source {source!r}")
    version = _integer(stage["version"], "version")
    if not 1 <= version <= MAX_VERSION:
        raise ValueError(f"version {version} is outside 1-{MAX_VERSION}")
    if _string(stage["platform"], "platform") != "android":
        raise ValueError(f"unsupported platform {stage['platform']!r}")
    size = _integer(stage["size"], "size")
    if not 1 <= size <= MAX_SIZE:
        raise ValueError(f"size {size} is outside 1-{MAX_SIZE}")
    sha = _string(stage["sha256"], "sha256")
    if not SHA256.fullmatch(sha):
        raise ValueError("sha256 must be 64 lowercase hex digits")
    want = pack_name(stage_id, version, sha)
    if _string(stage["pack_name"], "pack_name") != want:
        raise ValueError(f"pack_name {stage['pack_name']!r} must be {want!r}")
    if _string(stage["file"], "file") != file_name(want):
        raise ValueError(f"file {stage['file']!r} must be {file_name(want)!r}")
    link = stage.get("link")
    if link is not None:
        if not isinstance(link, dict):
            raise ValueError("link must be an object or null")
        _check_link(link)
    thumbnail = stage.get("thumbnail")
    if thumbnail is not None:
        _keys(thumbnail, THUMBNAIL_KEYS, (), "thumbnail")
        size = _integer(thumbnail["size"], "thumbnail size")
        if not 1 <= size <= MAX_THUMBNAIL_SIZE:
            raise ValueError(f"thumbnail size {size} is outside 1-{MAX_THUMBNAIL_SIZE}")
        sha = _string(thumbnail["sha256"], "thumbnail sha256")
        if not SHA256.fullmatch(sha):
            raise ValueError("thumbnail sha256 must be 64 lowercase hex digits")
        want = thumbnail_file(stage_id, sha)
        if _string(thumbnail["file"], "thumbnail file") != want:
            raise ValueError(f"thumbnail file {thumbnail['file']!r} must be {want!r}")


def validate(manifest):
    """Raise ValueError with a reason unless manifest follows the schema-1 rules."""
    _keys(manifest, LIBRARY_KEYS, ("local_only",), "manifest")
    if _integer(manifest["schema"], "schema") != SCHEMA:
        raise ValueError(f"unsupported schema {manifest['schema']}")
    item = _string(manifest["archive_item"], "archive_item")
    if item and (not ITEM.fullmatch(item) or ".." in item):
        raise ValueError(f"invalid archive_item {item!r}")
    session = _string(manifest["archive_session"], "archive_session")
    if session and not SESSION.fullmatch(session):
        raise ValueError("archive_session must be 32 lowercase hex digits")
    if item and not session:
        raise ValueError("archive_item is set but archive_session is empty")
    tag = _string(manifest["github_release_tag"], "github_release_tag")
    if tag and (not TAG.fullmatch(tag) or ".." in tag):
        raise ValueError(f"invalid github_release_tag {tag!r}")
    if _tag_starts_with_v(tag):
        raise ValueError(f"github_release_tag {tag!r} starts with v, which starts the app release workflows")
    stages = manifest["stages"]
    if not isinstance(stages, list):
        raise ValueError("stages must be an array")
    if len(stages) > MAX_STAGES:
        raise ValueError(f"too many stages ({len(stages)}, at most {MAX_STAGES})")
    if "local_only" in manifest:
        if manifest["local_only"] is not True or item or tag or manifest["archive_session"]:
            raise ValueError("local_only must be true with no remote hosts or archive session")
    elif stages and not item and not tag:
        raise ValueError("stages are listed but neither archive_item nor github_release_tag is set")
    ids, sources = set(), set()
    for index, stage in enumerate(stages):
        try:
            _validate_stage(stage)
        except ValueError as error:
            raise ValueError(f"stage {index}: {error}") from None
        if stage["id"] in ids:
            raise ValueError(f"duplicate stage id {stage['id']!r}")
        if stage["source"] in sources:
            raise ValueError(f"duplicate stage source {stage['source']!r}")
        ids.add(stage["id"])
        sources.add(stage["source"])


def dump_manifest(manifest):
    """Canonical bytes: fixed key order, 2-space indent, UTF-8, `"link": null` when absent; a
    thumbnail is written only when the stage has one."""
    def entry(stage):
        items = [(key, stage[key]) for key in STAGE_KEYS] + [("link", stage.get("link"))]
        if stage.get("thumbnail") is not None:
            items.append(("thumbnail", {key: stage["thumbnail"][key] for key in THUMBNAIL_KEYS}))
        return dict(items)

    ordered = {
        "schema": manifest["schema"],
        "archive_item": manifest["archive_item"],
        "archive_session": manifest["archive_session"],
        "github_release_tag": manifest["github_release_tag"],
        **({"local_only": True} if manifest.get("local_only") else {}),
        "stages": [entry(stage) for stage in manifest["stages"]],
    }
    return (json.dumps(ordered, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def archive_metadata(session):
    """The archive.org metadata of every upload to the stage item: ownership markers in the
    convention of tools/archive_inventory. The upload that creates the item stores them, and
    archive.org ignores metadata headers on an item that already exists, so every upload carries
    them. The printed `ia upload` command (next_steps) and the upload workflow
    (ci/sifac_stage_upload.py) both use this."""
    return {"mediatype": "data", "collection": "opensource_media", "title": ARCHIVE_TITLE,
            "description": ARCHIVE_DESCRIPTION, "elichikaaccount": ARCHIVE_ACCOUNT, "elichikasession": session}


def source_urls(manifest, stage):
    """The download URLs Elichika builds for a stage, archive.org first (handler/asset/sifac_stages.go)."""
    urls = []
    if manifest["archive_item"]:
        urls.append(("archive.org", ARCHIVE_DOWNLOAD_BASE + quote(manifest["archive_item"], safe="") + "/" + quote(stage["file"], safe="")))
    if manifest["github_release_tag"]:
        urls.append(("github", GITHUB_DOWNLOAD_BASE + quote(manifest["github_release_tag"], safe="") + "/" + quote(stage["file"], safe="")))
    return urls


def _fsync_directory(directory):
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write(path, data):
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise
    _fsync_directory(path.parent)


def _durable_copy(source, destination):
    descriptor, temporary = tempfile.mkstemp(prefix="." + destination.name + ".", suffix=".tmp", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "wb") as output, open(source, "rb") as data:
            while chunk := data.read(CHUNK):
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _inside(path, root):
    path, root = Path(path).resolve(), Path(root).resolve()
    return path == root or root in path.parents


def _check_new_out(out):
    """One upload folder per run: --out must not exist yet, or be an empty folder, so files/ holds
    exactly this run's uploads (an earlier run's files would make `gh release upload` refuse)."""
    if out.is_symlink() or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
        raise ValueError(f"--out {out} already exists and is not an empty folder; use a new folder for each run")


def _stage_upload_folder(out, folders, entries):
    """Build the upload folder next to OUT and rename it into place, so OUT appears complete or not
    at all. folders maps "files" (always created) and "relocate" (only when used) to
    {name: (path, size, sha)}. Inputs are copied, never linked, and each copy is checked against its
    pin; SHA256SUMS lists the pinned values by path relative to OUT."""
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="." + out.name + ".", suffix=".tmp", dir=out.parent))
    try:
        sums = []
        for folder, staged in folders.items():
            if folder != "files" and not staged:
                continue
            directory = staging / folder
            directory.mkdir()
            for name, (path, size, sha) in sorted(staged.items()):
                destination = directory / name
                _durable_copy(Path(path), destination)
                if sha256_file(destination) != (size, sha):
                    raise ValueError(f"{path} changed while it was copied; run add again")
                sums.append(f"{sha}  {folder}/{name}\n")
            _fsync_directory(directory)
        _atomic_write(staging / "SHA256SUMS", "".join(sums).encode())
        _atomic_write(staging / "entries.json", (json.dumps(entries, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        _check_new_out(out)
        if out.exists():
            out.rmdir()
        os.rename(staging, out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    _fsync_directory(out.parent)


def _hashed_input(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"{path}: not a regular file")
    size = path.stat().st_size
    if size == 0:
        raise ValueError(f"{path}: empty file")
    if size > MAX_SIZE:
        raise ValueError(f"{path}: {size} bytes is over the {MAX_SIZE}-byte limit")
    return sha256_file(path)


def _hashed_thumbnail(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"{path}: not a regular file")
    size = path.stat().st_size
    if not 1 <= size <= MAX_THUMBNAIL_SIZE:
        raise ValueError(f"{path}: {size} bytes is outside the 1-{MAX_THUMBNAIL_SIZE}-byte thumbnail limit")
    with path.open("rb") as stream:
        if stream.read(len(PNG_SIGNATURE)) != PNG_SIGNATURE:
            raise ValueError(f"{path}: not a PNG file")
    return sha256_file(path)


def add(manifest_path, out, stages, archive_item=None, github_tag=None, relocate_files=None, thumbnails=()):
    """Add or update stages and stage thumbnails. Creates the new folder DIR with files/ (this run's
    new or updated stage files and thumbnails, for every host), relocate/ (existing files that a new
    archive item or GitHub tag lacks, for that host only), SHA256SUMS and entries.json, then writes
    the manifest last; any earlier error leaves the manifest byte-identical and DIR absent.
    thumbnails is [(stage id, PNG path)] for stages in the manifest or added in this run. Returns
    entries.json."""
    manifest_path, out = Path(manifest_path), Path(out)
    if _inside(out, REPOSITORY):
        raise ValueError(f"--out {out} is inside the repository; choose a folder outside it so stage files are never committed")
    original = manifest_path.read_bytes()
    manifest = parse_manifest(original)
    current = {stage["id"]: stage for stage in manifest["stages"]}
    item = manifest["archive_item"] if archive_item is None else archive_item
    tag = manifest["github_release_tag"] if github_tag is None else github_tag
    if item and (not ITEM.fullmatch(item) or ".." in item):
        raise ValueError(f"invalid archive item {item!r}")
    if tag and (not TAG.fullmatch(tag) or ".." in tag):
        raise ValueError(f"invalid GitHub release tag {tag!r}")
    if _tag_starts_with_v(tag):
        raise ValueError(f"GitHub release tag {tag!r} starts with v; a v* tag starts the APK and Docker release "
                         "workflows, so choose a tag such as sifac-stages")
    # The elichikasession marker is made once, when the manifest first names an archive.org item,
    # and kept from then on (also for a new item), so every upload command carries the same markers.
    session = manifest["archive_session"]
    if item and not session:
        session = secrets.token_hex(16)

    inputs, seen = [], set()
    for stage_id, source, path in stages:
        if not STAGE_ID.fullmatch(stage_id):
            raise ValueError(f"invalid stage id {stage_id!r} (use st011, st101, ...)")
        if not SOURCE.fullmatch(source):
            raise ValueError(f"invalid source name {source!r}")
        if stage_id in seen:
            raise ValueError(f"stage {stage_id} was given twice")
        seen.add(stage_id)
        size, sha = _hashed_input(path)
        inputs.append((stage_id, source, Path(path), size, sha))
    pictures, seen = [], set()
    for stage_id, path in thumbnails:
        if not STAGE_ID.fullmatch(stage_id):
            raise ValueError(f"invalid stage id {stage_id!r} for a thumbnail (use st011, st101, ...)")
        if stage_id in seen:
            raise ValueError(f"the thumbnail of {stage_id} was given twice")
        seen.add(stage_id)
        size, sha = _hashed_thumbnail(path)
        pictures.append((stage_id, Path(path), size, sha))

    # Source URLs come from one item and one tag, so a new host needs every current file uploaded.
    # Those relocated files go to the new host only: the unchanged host already has them.
    archive_moved = bool(item) and item != manifest["archive_item"]
    github_moved = bool(tag) and tag != manifest["github_release_tag"]
    moved = archive_moved or github_moved
    if relocate_files is not None and not moved:
        raise ValueError("--relocate-files is only for a new archive item or GitHub tag, and neither the archive item "
                         "nor the GitHub tag changed")
    # A host is created by this run's upload when it is new, or when no stage was ever published to it.
    archive_new = bool(item) and (archive_moved or not manifest["stages"])
    github_new = bool(tag) and (github_moved or not manifest["stages"])
    added, updated, unchanged, relocated = [], [], [], []
    staged, relocating = {}, {}
    sources_in_use = {stage["source"]: stage["id"] for stage in manifest["stages"]}
    for stage_id, source, path, size, sha in inputs:
        old = current.get(stage_id)
        if old is None:
            if source in sources_in_use:
                raise ValueError(f"source {source} already belongs to {sources_in_use[source]}")
            version, link, thumbnail = 1, None, None
            added.append(stage_id)
        elif old["source"] != source:
            raise ValueError(f"{stage_id} has source {old['source']}, not {source}; rename it in the manifest by hand")
        elif old["sha256"] == sha:
            unchanged.append(stage_id)
            if moved:
                relocating[old["file"]] = (path, size, sha)
                relocated.append(stage_id)
            continue
        else:
            version, link, thumbnail = old["version"] + 1, old.get("link"), old.get("thumbnail")
            if version > MAX_VERSION:
                raise ValueError(f"{stage_id} has no version left")
            updated.append(stage_id)
        name = pack_name(stage_id, version, sha)
        current[stage_id] = {"id": stage_id, "source": source, "version": version, "platform": "android",
                             "pack_name": name, "file": file_name(name), "size": size, "sha256": sha, "link": link,
                             "thumbnail": thumbnail}
        staged[file_name(name)] = (path, size, sha)

    pictured, pictures_unchanged = [], []
    for stage_id, path, size, sha in pictures:
        stage = current.get(stage_id)
        if stage is None:
            raise ValueError(f"the thumbnail of {stage_id}: {stage_id} is not in the manifest; add the stage with --stage")
        old = stage.get("thumbnail")
        if old is not None and old["sha256"] == sha:
            pictures_unchanged.append(stage_id)
            if moved:
                relocating[old["file"]] = (path, size, sha)
            continue
        thumbnail = {"file": thumbnail_file(stage_id, sha), "size": size, "sha256": sha}
        current[stage_id] = dict(stage, thumbnail=thumbnail)
        staged[thumbnail["file"]] = (path, size, sha)
        pictured.append(stage_id)

    # Every current file the hosts serve: (stage id, what, file, size, sha256).
    served = []
    for stage_id in sorted(current):
        stage = current[stage_id]
        served.append((stage_id, f"{stage_id} v{stage['version']}", stage["file"], stage["size"], stage["sha256"]))
        if stage.get("thumbnail") is not None:
            picture = stage["thumbnail"]
            served.append((stage_id, f"the thumbnail of {stage_id}", picture["file"], picture["size"], picture["sha256"]))
    pending = [item for item in served if item[2] not in staged and item[2] not in relocating]
    if moved and pending and relocate_files is None:
        raise ValueError("a new archive item or GitHub tag needs every current stage file and thumbnail on the new host: "
                         "pass --relocate-files DIR (or --stage / --thumbnail for each of "
                         + " ".join(sorted({item[0] for item in pending})) + ")")
    if relocate_files is not None:
        for stage_id, what, name, size, sha in pending:
            path = Path(relocate_files) / name
            if not path.is_file() or sha256_file(path) != (size, sha):
                raise ValueError(f"{path}: missing, or not the pinned bytes of {what}")
            relocating[name] = (path, size, sha)
            if stage_id not in relocated:
                relocated.append(stage_id)

    result = {"schema": SCHEMA, "archive_item": item, "archive_session": session, "github_release_tag": tag,
              "stages": [current[stage_id] for stage_id in sorted(current)]}
    if manifest.get("local_only"):
        result["local_only"] = True
    validate(result)
    _check_new_out(out)

    upload, archive_upload, github_upload = [], [], []
    by_file = {stage["file"]: stage for stage in result["stages"]}
    by_file.update((picture["file"], picture) for picture in thumbnail_files(result))
    for folder, files, hosts in (("files", staged, {"archive.org": bool(item), "github": bool(tag)}),
                                 ("relocate", relocating, {"archive.org": archive_moved, "github": github_moved})):
        for name in sorted(files):
            _, size, sha = files[name]
            entry = {"file": name, "folder": folder, "size": size, "sha256": sha}
            for host, address in source_urls(result, by_file[name]):
                if hosts[host]:
                    entry["archive_url" if host == "archive.org" else "github_url"] = address
                    (archive_upload if host == "archive.org" else github_upload).append(f"{folder}/{name}")
            upload.append(entry)
    # Every upload command carries the ownership markers, so the item is marked whichever run is
    # uploaded first (archive_metadata).
    metadata = archive_metadata(session) if item else None
    entries = {"archive_item": item, "github_release_tag": tag, "archive_item_new": archive_new,
               "github_release_new": github_new, "added": added, "updated": updated, "unchanged": unchanged,
               "relocated": relocated, "thumbnails": pictured, "thumbnails_unchanged": pictures_unchanged,
               "upload": upload, "archive_upload": archive_upload,
               "github_upload": github_upload, "archive_metadata": metadata}
    _stage_upload_folder(out, {"files": staged, "relocate": relocating}, entries)

    data = dump_manifest(result)
    if data != original:
        _atomic_write(manifest_path, data)
    return entries


def check(manifest_path, files=None, only_present=False):
    """Return a list of problems (empty when the manifest and, if given, the files are good).
    With only_present, listed files missing from the folder are skipped (a folder downloaded back
    after one run), but at least one listed file must be there."""
    try:
        data = Path(manifest_path).read_bytes()
        manifest = parse_manifest(data)
    except (OSError, ValueError) as error:
        return [f"{manifest_path}: {error}"]
    problems = []
    if dump_manifest(manifest) != data:
        problems.append(f"{manifest_path}: not in canonical form; run: python3 -I sifac_stage_library.py format")
    if files is not None:
        present = 0
        for stage in manifest["stages"] + thumbnail_files(manifest):
            path = Path(files) / stage["file"]
            if not path.is_file():
                if not only_present:
                    problems.append(f"{stage['id']}: {path} is missing")
                continue
            present += 1
            size, sha = sha256_file(path)
            if size != stage["size"]:
                problems.append(f"{stage['id']}: {path} has {size} bytes, pinned {stage['size']}")
            elif sha != stage["sha256"]:
                problems.append(f"{stage['id']}: {path} does not match the pinned SHA-256")
        if only_present and not present:
            problems.append(f"{files}: holds no stage file that the manifest lists")
    return problems


def _shell_path(out):
    """OUT as printed in a command: absolute, so the commands work from any folder (step 1 changes
    folder), and quoted for the shell, so a space or other special character stays one argument."""
    return shlex.quote(str(Path(out).resolve()))


def _globs(out, paths):
    """Shell globs for the folders that hold paths ("files/x.bin", "relocate/y.bin")."""
    return " ".join(f"{_shell_path(out)}/{folder}/*" for folder in ("files", "relocate")
                    if any(p.startswith(folder + "/") for p in paths))


def next_steps(out, entries, manifest=DEFAULT_MANIFEST):
    """The upload commands for this run, per host (docs/sifac_stage_library.ko.md). Each command
    is on a line of its own, after its label, and can be pasted as printed in bash, zsh or Git Bash,
    from any folder and in the order printed: paths are absolute and quoted, step 1 runs in a
    subshell so the current folder does not change, and no command carries a # comment (zsh passes
    one on as arguments unless interactive comments are on). The last step changes to the
    repository folder, where the manifest is checked and committed."""
    item, tag = entries["archive_item"], entries["github_release_tag"]
    if not item and not tag:
        return (f"Local files only. Verify SHA256SUMS in {_shell_path(out)}. Install the verified files "
                "under their pack_name in the server pack cache and embed the matching manifest.")
    relocating = any(entry["folder"] == "relocate" for entry in entries["upload"])
    shown = _shell_path(out)
    lines = [f"Next steps (docs/sifac_stage_library.ko.md). {shown}/files holds this run's new or updated stage files, "
             "for every host" + (f"; {shown}/relocate holds existing stage files for the new host only" if relocating else "") + ":",
             "  1. Check the copies against the pinned SHA-256; every line must end in OK.",
             "     Linux, Windows Git Bash:",
             f"       (cd {shown} && sha256sum -c SHA256SUMS)",
             "     macOS:",
             f"       (cd {shown} && shasum -a 256 -c SHA256SUMS)"]
    step = 1
    if item:
        step += 1
        paths = entries["archive_upload"]
        if not paths:
            lines.append(f"  {step}. archive.org item {item}: nothing to upload"
                         + (" yet; the first upload creates it" if entries["archive_item_new"] else ""))
        else:
            # Always with the markers: they mark the item if this upload creates it, and an existing
            # item ignores them. elichikasession is archive_session in the manifest.
            metadata = " ".join(f'--metadata="{key}:{value}"' for key, value in entries["archive_metadata"].items())
            if entries["archive_item_new"]:
                lines.append(f"  {step}. archive.org: create item {item} with the Elichika ownership markers:")
            else:
                lines.append(f"  {step}. archive.org item {item}, with the same ownership markers as every upload:")
            lines.append(f"     ia upload {item} {_globs(out, paths)} --checksum --no-derive {metadata}")
    if tag:
        step += 1
        paths = entries["github_upload"]
        if not paths:
            lines.append(f"  {step}. GitHub release {tag}: nothing to upload"
                         + (" yet; the first upload creates it" if entries["github_release_new"] else ""))
        elif entries["github_release_new"]:
            lines.append(f"  {step}. GitHub: create release {tag}:")
            lines.append(f"     gh release create {tag} --repo {GITHUB_REPOSITORY} --latest=false --title \"{RELEASE_TITLE}\" "
                         f"--notes \"{RELEASE_NOTES}\" {_globs(out, paths)}")
        else:
            lines.append(f"  {step}. GitHub release {tag}: add this run's files:")
            lines.append(f"     gh release upload {tag} --repo {GITHUB_REPOSITORY} {_globs(out, paths)}")
    step += 1
    manifest = Path(manifest).resolve()
    if manifest == DEFAULT_MANIFEST:
        lines.append(f"  {step}. After every upload above has finished, check the manifest in the repository folder, "
                     "then commit assetdata/sifac_stage_library.json only:")
        lines.append(f"     cd {shlex.quote(str(REPOSITORY))} && python3 -I sifac_stage_library.py check")
    else:
        lines.append(f"  {step}. After every upload above has finished, check the manifest, then commit it only:")
        lines.append(f"     cd {shlex.quote(str(REPOSITORY))} && python3 -I sifac_stage_library.py check "
                     f"--manifest {shlex.quote(str(manifest))}")
    lines.append("Use a new --out folder for the next run.")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="SIFAC stage library maintainer helper (no network access).")
    commands = parser.add_subparsers(dest="command", required=True)
    add_command = commands.add_parser("add", help="add or update stages and build an upload folder")
    add_command.add_argument("--out", required=True, type=Path,
                             help="new upload folder for this run (outside the repository; must not exist or be empty)")
    add_command.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    add_command.add_argument("--archive-item")
    add_command.add_argument("--github-tag")
    add_command.add_argument("--relocate-files", type=Path, help="folder with every current stage file, needed when the item or tag changes")
    add_command.add_argument("--stage", nargs=3, action="append", default=[], metavar=("ID", "SOURCE", "PACK_FILE"))
    add_command.add_argument("--thumbnail", nargs=2, action="append", default=[], metavar=("ID", "PNG_FILE"),
                             help="pin this stage's thumbnail (qa/native-mv/server/sifac_stage_thumbnail.py)")
    check_command = commands.add_parser("check", help="validate the manifest and optionally a folder of stage files")
    check_command.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    check_command.add_argument("--files", type=Path)
    check_command.add_argument("--only-present", action="store_true",
                               help="with --files: check only the listed files the folder holds (at least one)")
    format_command = commands.add_parser("format", help="rewrite a valid manifest in canonical form")
    format_command.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args(argv)

    if args.command == "check":
        if args.only_present and args.files is None:
            parser.error("--only-present needs --files")
        problems = check(args.manifest, args.files, args.only_present)
        for problem in problems:
            print(problem)
        if not problems:
            print(f"{args.manifest}: OK")
        return 1 if problems else 0
    try:
        if args.command == "format":
            data = args.manifest.read_bytes()
            canonical = dump_manifest(parse_manifest(data))
            if canonical != data:
                _atomic_write(args.manifest, canonical)
            print(f"{args.manifest}: canonical")
            return 0
        entries = add(args.manifest, args.out, args.stage, args.archive_item, args.github_tag, args.relocate_files,
                      args.thumbnail)
    except (OSError, ValueError) as error:
        print(f"sifac_stage_library: {error}", file=sys.stderr)
        return 1
    for label in ("added", "updated", "unchanged", "relocated", "thumbnails", "thumbnails_unchanged"):
        if entries[label]:
            print(f"{label}: {' '.join(entries[label])}")
    print(f"{len(entries['upload'])} file(s) to upload in {_shell_path(args.out)}")
    if entries["upload"]:
        print(next_steps(args.out, entries, args.manifest), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
