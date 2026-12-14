#!/usr/bin/env python3
"""SIFAC MV song library: ported SIFAC MV song packs (.sifasmv) that Elichika downloads and installs.

Like the SIFAC stage library (sifac_stage_library.py), every song pack is a separate file whose
exact size and SHA-256 are pinned in assetdata/sifac_song_packs.json. Elichika fetches the files
only from the maintainer's archive.org item (first) and the GitHub release of the Elichika
repository (second), never from the game CDN, and the admin panel job "Download SIFAC MV songs"
(adminui/tools/mv_download.py) installs them with the normal MV package install (mv_song_pack).

  python3 -I sifac_song_packs.py add [--manifest PATH] [--out NEW_DIR] [--archive-item ITEM]
          [--github-tag TAG] PACK.sifasmv [PACK.sifasmv ...]
  python3 -I sifac_song_packs.py check [--manifest PATH] [--files DIR [--only-present]]

`add` reads each built pack (and refuses one the MV install would refuse), pins it under the name
sifacsong_<live id>_<first 16 hex of its SHA-256>.sifasmv, and with --out copies the new or changed
files into an upload folder. See docs/sifac_song_library.ko.md.
"""

import argparse
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import sys
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

# Under `python3 -I` the script's folder is not on sys.path. It goes last, so it never hides a
# standard library module.
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.append(str(Path(__file__).resolve().parent))

import sifac_stage_library as stage_library  # noqa: E402
from sifac_stage_library import (  # noqa: E402,F401 - shared by ci/sifac_stage_upload.py --library songs
    ARCHIVE_ACCOUNT, ARCHIVE_DOWNLOAD_BASE, CHUNK, GITHUB_DOWNLOAD_BASE, GITHUB_REPOSITORY, ITEM, SESSION, SHA256, TAG,
    _atomic_write, _check_new_out, _durable_copy, _fsync_directory, _keys, _integer, _string, _tag_starts_with_v,
    sha256_file,
)

REPOSITORY = Path(__file__).resolve().parent
DEFAULT_MANIFEST = REPOSITORY / "assetdata" / "sifac_song_packs.json"
# The Android app has no assetdata/ folder next to its Python files; its build copies the manifest
# there (.github/workflows/android.yml).
PACKAGED_MANIFEST = REPOSITORY / "sifac_song_packs.json"
DEFAULT_ARCHIVE_ITEM = "elichika-sifac-songs"
DEFAULT_GITHUB_TAG = "sifac-songs"
ARCHIVE_TITLE = "Elichika SIFAC MV song library"
ARCHIVE_DESCRIPTION = ("MV song packs ported from SIFAC (School Idol Festival after school ACTIVITY) for the Elichika "
                       f"server, https://github.com/{GITHUB_REPOSITORY}. Elichika downloads each file on request and checks "
                       "its size and SHA-256 against assetdata/sifac_song_packs.json. No new license is asserted.")
RELEASE_TITLE = "SIFAC MV song library"
RELEASE_NOTES = "SIFAC MV song packs that Elichika downloads and checks automatically. Do not delete or replace these files."

SCHEMA = 1
MAX_SIZE = 512 << 20  # mv_song_pack.MAX_ARCHIVE
MAX_SONGS = 512
LIBRARY_KEYS = ("schema", "archive_item", "archive_session", "github_release_tag", "songs")
# md5: archive.org lists only md5 (not SHA-256), so the upload job (ci/sifac_stage_upload.py --library songs
# survey) can check a file the item already has from its listing without downloading it again.
SONG_KEYS = ("live_id", "title", "file", "size", "sha256", "md5", "catalogs", "stages")
MD5 = re.compile(r"[0-9a-f]{32}")
STAGE_PACK = re.compile(r"sifacstage_st[0-9]{3,4}_v[0-9]{1,6}_[0-9a-f]{16}")
# The MV install (mv_song_pack / mv_song_catalog_delta.validate_delta) only takes the packs a song
# carries itself; it has no way yet to use a SIFAC stage library pack. Until it has, add refuses a
# pack that names one, check reports a manifest song with "stages", and the admin job skips it.
NO_LIBRARY_STAGES = ("names SIFAC stage library packs, which the MV install cannot use yet, so Elichika "
                     "could not install this song")
HOSTS = ("archive.org", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
TIMEOUT = 60  # seconds without a response or without any data: the source has stalled
USER_AGENT = "Elichika-sifac-songs/1"


class DownloadError(Exception):
    """A source failed; the message names no credential and quotes no response body."""


class _BadResume(DownloadError):
    """A retained prefix cannot be trusted. Try this mirror once without a range."""


class Cancelled(Exception):
    """The job was cancelled. A partial download is kept and the next run resumes it."""


def file_name(live_id, sha):
    return f"sifacsong_{live_id}_{sha[:16]}.sifasmv"


def file_hashes(path):
    """(size, SHA-256, md5) of a file, read once."""
    sha, md5, size = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
    with open(path, "rb") as source:
        while chunk := source.read(CHUNK):
            sha.update(chunk)
            md5.update(chunk)
            size += len(chunk)
    return size, sha.hexdigest(), md5.hexdigest()


# ------------------------------------------------------------------------------------- manifest

def _validate_song(song):
    _keys(song, SONG_KEYS, (), "song")
    live_id = _integer(song["live_id"], "live_id")
    if not 93_000 <= live_id <= 200_000:  # mv_song_pack: an allocated GL song slot
        raise ValueError(f"live_id {live_id} is outside 93000-200000")
    title = _string(song["title"], "title")
    if not 0 < len(title.strip()) <= 160 or not title.isprintable():
        raise ValueError("title must be 1-160 printable characters")
    size = _integer(song["size"], "size")
    if not 1 <= size <= MAX_SIZE:
        raise ValueError(f"size {size} is outside 1-{MAX_SIZE}")
    sha = _string(song["sha256"], "sha256")
    if not SHA256.fullmatch(sha):
        raise ValueError("sha256 must be 64 lowercase hex digits")
    if not MD5.fullmatch(_string(song["md5"], "md5")):
        raise ValueError("md5 must be 32 lowercase hex digits")
    if _string(song["file"], "file") != file_name(live_id, sha):
        raise ValueError(f"file {song['file']!r} must be {file_name(live_id, sha)!r}")
    catalogs = song["catalogs"]
    if (not isinstance(catalogs, list) or not 1 <= len(catalogs) <= 2 or catalogs != sorted(set(catalogs))
            or not all(isinstance(item, str) and SHA256.fullmatch(item) for item in catalogs)):
        raise ValueError("catalogs must list the pack's 1-2 catalog SHA-256 values, sorted")
    stages = song["stages"]
    if (not isinstance(stages, list) or len(stages) > 16 or stages != sorted(set(stages))
            or not all(isinstance(item, str) and STAGE_PACK.fullmatch(item) for item in stages)):
        raise ValueError("stages must list SIFAC stage pack names, sorted")


def validate(manifest):
    """Raise ValueError with a reason unless manifest follows the schema-1 rules."""
    _keys(manifest, LIBRARY_KEYS, (), "manifest")
    if _integer(manifest["schema"], "schema") != SCHEMA:
        raise ValueError(f"unsupported schema {manifest['schema']}")
    item = _string(manifest["archive_item"], "archive_item")
    if item and (not ITEM.fullmatch(item) or ".." in item):
        raise ValueError(f"invalid archive_item {item!r}")
    session = _string(manifest["archive_session"], "archive_session")
    if session and not SESSION.fullmatch(session):
        raise ValueError("archive_session must be 32 lowercase hex digits")
    tag = _string(manifest["github_release_tag"], "github_release_tag")
    if tag and (not TAG.fullmatch(tag) or ".." in tag or _tag_starts_with_v(tag)):
        raise ValueError(f"invalid github_release_tag {tag!r} (a v* tag starts the app release workflows)")
    songs = manifest["songs"]
    if not isinstance(songs, list) or len(songs) > MAX_SONGS:
        raise ValueError(f"songs must be an array of at most {MAX_SONGS}")
    if songs and not item and not tag:
        raise ValueError("songs are listed but neither archive_item nor github_release_tag is set")
    if songs and item and not session:
        raise ValueError("archive_item is set but archive_session is empty (add sets it)")
    seen = set()
    for index, song in enumerate(songs):
        try:
            _validate_song(song)
        except ValueError as error:
            raise ValueError(f"song {index}: {error}") from None
        if song["live_id"] in seen:
            raise ValueError(f"duplicate live_id {song['live_id']}")
        seen.add(song["live_id"])
    if [song["live_id"] for song in songs] != sorted(seen):
        raise ValueError("songs must be sorted by live_id")


def parse_manifest(data):
    """Strict UTF-8 JSON (no BOM, NaN or duplicate keys), validated."""
    if not isinstance(data, bytes) or data.startswith(b"\xef\xbb\xbf"):
        raise ValueError("manifest must be UTF-8 bytes without a byte order mark")
    try:
        manifest = json.loads(data.decode("utf-8"), object_pairs_hook=stage_library._no_duplicate_keys,
                              parse_constant=stage_library._reject_constant, parse_float=stage_library._finite_float)
    except (UnicodeDecodeError, RecursionError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid manifest: {error}") from None
    validate(manifest)
    return manifest


def manifest_path():
    """The manifest of this checkout (desktop), or the copy packaged next to the Python files (Android)."""
    return DEFAULT_MANIFEST if DEFAULT_MANIFEST.is_file() else PACKAGED_MANIFEST


def load_manifest(path=None):
    return parse_manifest(Path(path or manifest_path()).read_bytes())


def dump_manifest(manifest):
    ordered = {key: manifest[key] for key in LIBRARY_KEYS[:-1]}
    ordered["songs"] = [{key: song[key] for key in SONG_KEYS} for song in manifest["songs"]]
    return (json.dumps(ordered, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def archive_metadata(session):
    """Ownership markers of every archive.org upload to the song item (as for the stage item)."""
    return {"mediatype": "data", "collection": "opensource_media", "title": ARCHIVE_TITLE,
            "description": ARCHIVE_DESCRIPTION, "elichikaaccount": ARCHIVE_ACCOUNT, "elichikasession": session}


def source_urls(manifest, song):
    """The download URLs of a song pack, archive.org first."""
    urls = []
    if manifest["archive_item"]:
        urls.append(("archive.org", ARCHIVE_DOWNLOAD_BASE + quote(manifest["archive_item"], safe="") + "/"
                     + quote(song["file"], safe="")))
    if manifest["github_release_tag"]:
        urls.append(("github", GITHUB_DOWNLOAD_BASE + quote(manifest["github_release_tag"], safe="") + "/"
                     + quote(song["file"], safe="")))
    return urls


def check(manifest_path=DEFAULT_MANIFEST, files=None, only_present=False):
    """A list of problems (empty when the manifest and, if given, the folder of pack files are good)."""
    try:
        data = Path(manifest_path).read_bytes()
        manifest = parse_manifest(data)
    except (OSError, ValueError) as error:
        return [f"{manifest_path}: {error}"]
    problems = []
    if dump_manifest(manifest) != data:
        problems.append(f"{manifest_path}: not in canonical form (rewrite it with add)")
    for song in manifest["songs"]:
        if song["stages"]:
            problems.append(f"{song['live_id']}: {NO_LIBRARY_STAGES} ({' '.join(song['stages'])})")
    if files is not None:
        present = 0
        for song in manifest["songs"]:
            path = Path(files) / song["file"]
            if not path.is_file():
                if not only_present:
                    problems.append(f"{song['live_id']}: {path} is missing")
                continue
            present += 1
            if file_hashes(path) != (song["size"], song["sha256"], song["md5"]):
                problems.append(f"{song['live_id']}: {path} does not have the pinned size, SHA-256 and md5")
        if only_present and not present:
            problems.append(f"{files}: holds no song file that the manifest lists")
    return problems


# ------------------------------------------------------------------------------------- reading packs

def _stage_refs(value, found):
    if isinstance(value, dict):
        for child in value.values():
            _stage_refs(child, found)
    elif isinstance(value, list):
        for child in value:
            _stage_refs(child, found)
    elif isinstance(value, str) and value[:11].lower() == "sifacstage_":
        found.add(value)


def read_pack(path):
    """The manifest entry of one built pack. Refuses (ValueError) a pack the MV install would refuse:
    one mv_song_pack cannot read, one whose catalog fails the install's catalog check, and (for now)
    one that names SIFAC stage library packs."""
    import mv_song_pack

    path = Path(path)
    try:
        with mv_song_pack._archive(path) as archive:
            package = mv_song_pack._read_package(archive)
            catalogs, stages = set(), set()
            for target, profile in package.profiles.items():
                catalogs.add(profile.catalog.sha256)
                # The catalog check install_package runs (validate_delta with the pack's own pack names):
                # a pack it refuses would be published, downloaded by every user and then fail to install.
                delta, _, _ = mv_song_pack._catalog(archive, package, target, profile)
                # Catalog rows name the packs the game downloads: a SIFAC stage library pack the song uses
                # would be one of them.
                _stage_refs(delta, stages)
    except (OSError, ValueError) as error:  # mv_song_pack.PackError is a ValueError
        raise ValueError(f"{path}: cannot read this MV package: {error}") from None
    if stages:
        raise ValueError(f"{path}: {NO_LIBRARY_STAGES} ({' '.join(sorted(stages))})")
    size, sha, md5 = file_hashes(path)
    return {"live_id": package.live_id, "title": package.name, "file": file_name(package.live_id, sha),
            "size": size, "sha256": sha, "md5": md5, "catalogs": sorted(catalogs), "stages": sorted(stages)}


def add(manifest_path, packs, out=None, archive_item=None, github_tag=None):
    """Add or update one entry per pack (keyed by live id). With out, copy this run's new or changed
    files to out/files with their pinned names plus SHA256SUMS. The manifest is written last."""
    manifest_path = Path(manifest_path)
    manifest = parse_manifest(manifest_path.read_bytes())
    if out is not None:
        out = Path(out)
        if stage_library._inside(out, REPOSITORY):
            raise ValueError("--out must be outside the repository")
        _check_new_out(out)
    entries = [read_pack(path) for path in packs]
    ids = [entry["live_id"] for entry in entries]
    if len(set(ids)) != len(ids):
        raise ValueError("two packs are for the same live id; pass one pack per song")
    if archive_item is not None:
        manifest["archive_item"] = archive_item
    if github_tag is not None:
        manifest["github_release_tag"] = github_tag
    if manifest["archive_item"] and not manifest["archive_session"]:
        manifest["archive_session"] = secrets.token_hex(16)
    current = {song["live_id"]: song for song in manifest["songs"]}
    report = {"added": [], "updated": [], "unchanged": []}
    upload = {}
    for entry, path in zip(entries, packs):
        old = current.get(entry["live_id"])
        label = "added" if old is None else "unchanged" if old == entry else "updated"
        report[label].append(entry["live_id"])
        if label != "unchanged":
            upload[entry["file"]] = (Path(path), entry["size"], entry["sha256"])
        current[entry["live_id"]] = entry
    manifest["songs"] = [current[key] for key in sorted(current)]
    validate(manifest)
    if out is not None:
        stage_library._stage_upload_folder(out, {"files": upload}, {"upload": sorted(upload), **report})
    _atomic_write(manifest_path, dump_manifest(manifest))
    report["upload"] = sorted(upload)
    report["manifest"] = manifest
    return report


def next_steps(out, manifest):
    shown = shlex.quote(str(Path(out).resolve()))
    tag = manifest["github_release_tag"]
    return "\n".join([
        "Next steps (docs/sifac_song_library.ko.md):",
        f"  1. (cd {shown} && sha256sum -c SHA256SUMS)     every line must end in OK",
        f"  2. gh release upload {tag} --repo {GITHUB_REPOSITORY} {shown}/files/*",
        f"     (first time: gh release create {tag} --repo {GITHUB_REPOSITORY} --latest=false "
        f"--title \"{RELEASE_TITLE}\" --notes \"{RELEASE_NOTES}\" {shown}/files/*)",
        "  3. commit assetdata/sifac_song_packs.json, then run the workflow sifac-song-library-upload.yml "
        "(it copies the release files to archive.org)",
    ]) + "\n"


# ------------------------------------------------------------------------------------- download

def url_refusal(url):
    """The part of a URL the song-host allowlist refuses, or "" (the stage hosts, ci/sifac_stage_upload.py)."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "URL"
    if parts.scheme != "https":
        return "scheme"
    if parts.username is not None or parts.password is not None:
        return "userinfo"
    if port not in (None, 443):
        return "port"
    host = (parts.hostname or "").lower()
    if not host.isascii() or not (host in HOSTS or host.endswith(".archive.org")):
        return "host"
    return ""


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        refusal = url_refusal(newurl)
        if refusal:
            raise DownloadError(f"the source redirected to a refused {refusal}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def default_opener():
    return urllib.request.build_opener(_Redirects)


def _hash_file(partial):
    digest = hashlib.sha256()
    with open(partial, "rb") as source:
        while chunk := source.read(CHUNK):
            digest.update(chunk)
    return digest


def _fetch(opener, url, partial, song, progress, cancelled, check_url):
    """Fetch url into partial, resuming the bytes already there, and check size and SHA-256."""
    size = song["size"]
    have = partial.stat().st_size if partial.is_file() else 0
    if have > size:
        partial.unlink()
        have = 0
    if check_url(url):
        raise DownloadError(f"refused {check_url(url)}")
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
    if 0 < have < size:
        headers["Range"] = f"bytes={have}-"
    if have < size:
        if cancelled():
            raise Cancelled()
        try:
            response = opener.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT)
        except urllib.error.HTTPError as error:
            if error.code == 416 and have:
                partial.unlink(missing_ok=True)
                raise _BadResume("HTTP 416") from None
            raise DownloadError(f"HTTP {error.code}") from None
        except (urllib.error.URLError, OSError) as error:
            raise DownloadError(str(getattr(error, "reason", error))[:200]) from None
        except HTTPException as error:  # BadStatusLine, LineTooLong, too many headers: urllib does not wrap them
            raise DownloadError(f"not a valid HTTP answer ({type(error).__name__})") from None
        with response:
            if check_url(response.geturl()):
                raise DownloadError("answered from a refused URL")
            status = getattr(response, "status", None) or response.getcode()
            if status == 206 and "Range" in headers:
                if response.headers.get("Content-Range", "").strip() != f"bytes {have}-{size - 1}/{size}":
                    raise DownloadError("unexpected byte range")
                mode = "ab"
            elif status == 200:
                length = response.headers.get("Content-Length")
                if length is not None and length.strip() != str(size):
                    raise DownloadError(f"announces {length.strip()} bytes, pinned {size}")
                have, mode = 0, "wb"
            else:
                raise DownloadError(f"HTTP {status}")
            count = have
            # A local write error (a full disk) is an OSError for the caller; a failed read is this
            # source's DownloadError, and the bytes written so far stay for the next source or run.
            with open(partial, mode) as output:
                while count <= size:
                    if cancelled():
                        raise Cancelled()
                    try:
                        chunk = response.read(min(CHUNK, size + 1 - count))
                    except (OSError, HTTPException) as error:
                        output.flush()
                        raise DownloadError(f"stopped after {count} of {size} bytes ({type(error).__name__}); "
                                            "the next run resumes") from None
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > size:
                        break
                    output.write(chunk)
                    progress(count)
                output.flush()
                os.fsync(output.fileno())
            if count > size:
                partial.unlink(missing_ok=True)
                raise DownloadError(f"sends more than the pinned {size} bytes")
            if count < size:
                raise DownloadError(f"stopped after {count} of {size} bytes; the next run resumes")
    if _hash_file(partial).hexdigest() != song["sha256"]:
        partial.unlink(missing_ok=True)
        error = _BadResume if have else DownloadError
        raise error("the file does not match the pinned SHA-256")


def download(manifest, song, folder, *, opener=None, log=print, progress=lambda count: None, cancelled=lambda: False):
    """(path, fetched): a verified copy of the song pack in folder. A copy already there is reused;
    otherwise it is fetched from archive.org, then from the GitHub release, into <file>.part (a part
    left by an earlier run is resumed), checked against the pinned size and SHA-256 and renamed into
    place. Raises DownloadError when every source failed, Cancelled when cancelled."""
    return _download_from(source_urls(manifest, song), song, folder, opener or default_opener(), url_refusal,
                          log, progress, cancelled)


def _download_from(urls, song, folder, opener, check_url, log, progress, cancelled):
    """Shared transfer, retry and cache policy. Each transport supplies its own strict URL check."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / song["file"]
    if final.is_file():
        if sha256_file(final) == (song["size"], song["sha256"]):
            progress(song["size"])
            return final, False
        final.unlink()
    partial = folder / (song["file"] + ".part")
    # Report each byte position at most once, even on a mirror change or a full retry.
    reported = 0

    def advance(count):
        nonlocal reported
        if count > reported:
            progress(count - reported)
            reported = count

    errors = []
    for name, url in urls:
        try:
            try:
                _fetch(opener, url, partial, song, advance, cancelled, check_url)
            except _BadResume as error:
                log(f"  {song['file']}: {name}: {error}, retrying from byte zero")
                _fetch(opener, url, partial, song, advance, cancelled, check_url)
        except DownloadError as error:
            errors.append(f"{name}: {error}")
            log(f"  {song['file']}: {name}: {error}")
            continue
        advance(song["size"])
        os.replace(partial, final)
        _fsync_directory(folder)
        return final, True
    raise DownloadError(f"{song['file']}: " + ("; ".join(errors) or "no download source is set"))


def main(argv=None):
    parser = argparse.ArgumentParser(description="SIFAC MV song library maintainer helper (no network access).")
    commands = parser.add_subparsers(dest="command", required=True)
    add_command = commands.add_parser("add", help="pin built MV packs (.sifasmv) in the manifest")
    add_command.add_argument("packs", nargs="+", type=Path)
    add_command.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    add_command.add_argument("--out", type=Path, help="new upload folder for this run's new or changed files")
    add_command.add_argument("--archive-item")
    add_command.add_argument("--github-tag")
    check_command = commands.add_parser("check", help="validate the manifest and optionally a folder of pack files")
    check_command.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    check_command.add_argument("--files", type=Path)
    check_command.add_argument("--only-present", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "check":
        problems = check(args.manifest, args.files, args.only_present)
        for problem in problems:
            print(problem)
        if not problems:
            print(f"{args.manifest}: OK")
        return 1 if problems else 0
    try:
        report = add(args.manifest, args.packs, args.out, args.archive_item, args.github_tag)
    except (OSError, ValueError) as error:
        print(f"sifac_song_packs: {error}", file=sys.stderr)
        return 1
    for label in ("added", "updated", "unchanged"):
        if report[label]:
            print(f"{label}: {' '.join(map(str, report[label]))}")
    if args.out is not None and report["upload"]:
        print(next_steps(args.out, report["manifest"]), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
