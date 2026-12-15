"""Private SIFAC trial channel. No archive.org requests, release credentials or public manifest changes."""
import hashlib
import json
import os
import shutil
import sqlite3
import time
from http.client import HTTPException
from pathlib import Path
import re
import urllib.error
import urllib.request
import zipfile
from urllib.parse import quote

from adminui import i18n, serverctl
from adminui.tools import mv_download

TOOL = "download_sifac_github"
BRANCH = "testing/sifac-packs"
INDEX = "sifac-test.json"
BASE = "https://api.github.com/repos/tagundo/SIFAS-Client/contents/"
LIMIT = 4 << 20
SINGLE_LIMIT = 100 << 20
PART_SIZE = 32 << 20
CACHE = "sifac-github-test"
OFFLINE = "Showing the last verified list. Reconnect and refresh before installing."
FILE = re.compile(r"([0-9]{4})/SIFAC-([0-9]{4})-B([1-9][0-9]*)-(st[0-9]{3})(?:-[a-zA-Z0-9-]+)?[.]sifasmv")
REF = re.compile("[0-9a-f]{40}")
ERROR = "GitHub could not read the private test files. Check repository access and token expiry."
CHANGED = "The test list changed. Refresh it and select a pack again."


def _url(path, ref):
    return BASE + quote(path, safe="/") + "?ref=" + quote(ref, safe="")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError(ERROR)


class Reader:
    """Send the in-memory credential only to an exact GitHub Contents API request."""
    def __init__(self, token):
        if not isinstance(token, str) or (token and not re.fullmatch(r"github_pat_[a-zA-Z0-9_]{20,240}", token)):
            raise ValueError(ERROR)
        self._token = token
        self._opener = urllib.request.build_opener(_NoRedirect)

    def open(self, request, timeout):
        url = request.full_url
        if not url.startswith(BASE) or request.get_method() != "GET":
            raise ValueError(ERROR)
        if self._token:
            request.add_unredirected_header("Authorization", "Bearer " + self._token)
        request.add_header("Accept", "application/vnd.github.raw+json")
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        for attempt in range(3):
            try:
                response = self._opener.open(request, timeout=timeout)
                if response.geturl() != url:
                    response.close()
                    raise ValueError(ERROR)
                return response
            except urllib.error.HTTPError as error:
                error.close()
                if error.code == 416:
                    raise
                if error.code not in (408, 500, 502, 503, 504):
                    break
            except (OSError, HTTPException):
                pass
            except Exception:
                break  # Never log raw headers, URLs or response bodies.
            if attempt < 2:
                time.sleep(0.5 * (attempt + 1))
        raise ValueError(ERROR)

    def catalog(self, commit, digest):
        _require(REF.fullmatch(commit) and re.fullmatch("[0-9a-f]{64}", digest))
        url = _url("catalogs/" + digest + ".json", commit)
        with self.open(urllib.request.Request(url), timeout=30) as response:
            data = response.read((2 << 20) + 1)
        _require(0 < len(data) <= 2 << 20 and hashlib.sha256(data).hexdigest() == digest)
        return data

    def index(self):
        try:
            with self.open(urllib.request.Request(_url(INDEX, BRANCH), headers={"Cache-Control": "no-cache"}),
                           timeout=30) as response:
                data = response.read(LIMIT + 1)
            result = parse(data)
            self.verified = data
            return result
        except Exception:
            pass
        raise ValueError(ERROR)


def _require(condition):
    if not condition:
        raise ValueError("Invalid SIFAC trial manifest")


def parse(data):
    songs = mv_download._library()
    _require(0 < len(data) <= LIMIT)
    doc = json.loads(data.decode("utf-8"), object_pairs_hook=songs.stage_library._no_duplicate_keys)
    _require(isinstance(doc, dict) and set(doc) == {"schema", "commit", "packs"})
    _require(doc["schema"] == "sifac-github/1" and REF.fullmatch(doc["commit"]))
    _require(isinstance(doc["packs"], list) and 0 < len(doc["packs"]) <= songs.MAX_SONGS)
    seen, paths = set(), set()
    for item in doc["packs"]:
        _require(isinstance(item, dict) and set(item) - {"local_bases", "archived", "parts"} == {"path", "song", "replaces", "fresh"})
        match = FILE.fullmatch(item["path"])
        song, previous = item["song"], item["replaces"]
        songs._validate_song(song)
        _require(match and match[1] == match[2] and song["live_id"] == 93000 + int(match[1]))
        _require(not song["stages"] and len(song["catalogs"]) == 1 and song["sha256"] not in seen)
        if song["size"] >= SINGLE_LIMIT:
            parts = item.get("parts")
            _require(isinstance(parts, list) and len(parts) == (song["size"] + PART_SIZE - 1) // PART_SIZE)
            _require(all(isinstance(h, str) and songs.SHA256.fullmatch(h) for h in parts))
        else:
            _require("parts" not in item)
        _require(isinstance(previous, list) and len(previous) <= 12 and previous == sorted(set(previous)))
        _require(all(songs.SHA256.fullmatch(h) and h not in song["catalogs"] for h in previous))
        bases = item.get("local_bases", [])
        _require(isinstance(bases, list) and len(bases) <= 1024 and all(isinstance(h, str) for h in bases))
        _require(bases == sorted(set(bases)) and all(songs.SHA256.fullmatch(h) and h not in previous
                                                      and h not in song["catalogs"] for h in bases))
        _require("archived" not in item or (item["archived"] is True and bases))
        _require(type(item["fresh"]) is bool and (item["fresh"] or previous or bases))
        _require(item["path"] not in paths)
        paths.add(item["path"])
        seen.add(song["sha256"])
    return hashlib.sha256(data).hexdigest(), doc


def describe(path, relative, fresh):
    """Read the actual package, including all supported predecessor catalogs."""
    song = mv_download._library().read_pack(path)
    with zipfile.ZipFile(path) as z:
        targets = json.loads(z.read("manifest.json"))["targets"]
        _require(set(targets) == {"standalone"})
        previous = targets["standalone"].get("replaces", [])
        if isinstance(previous, dict):
            previous = [previous]
        hashes = sorted(item["sha256"] for item in previous)
        _require(hashes == sorted(hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist()
                                  if k.startswith("catalog/standalone.previous")))
    return dict(path=relative, song=song, replaces=hashes, fresh=fresh)


def _receipt_only(root, item, current):
    from mv_song_catalog_delta import standalone_receipt_only
    song = item["song"]
    return standalone_receipt_only(root, song["live_id"], current,
                                   pending_digest=song["catalogs"][0], pending_pack=song["sha256"])


BLOCKS = {"stage": mv_download.BLOCKED_STAGE, "edited": mv_download.BLOCKED_EDIT, "unknown": mv_download.BLOCKED_DB}


def status(item, current, root=None):
    if current in item["song"]["catalogs"]:
        return "installed"
    if root is not None:
        unavailable = mv_download.blocker(root, item["song"]["live_id"], current)
        if unavailable:
            return next(key for key, reason in BLOCKS.items() if reason == unavailable)
    if current is None:
        return "new" if item["fresh"] else "incompatible"
    if current in item["replaces"]:
        return "update"
    if root is not None and current in item.get("local_bases", ()):
        from mv_song_catalog_delta import installed_standalone_catalog
        live = item["song"]["live_id"]
        if (installed_standalone_catalog(root, live, current)
                or (item.get("archived") and _receipt_only(root, item, current))):
            return "update"
    return "incompatible"


def _current(root, item):
    mv_download.ensure_repo_on_path()
    from mv_song_catalog_delta import installed_catalog_digest
    return installed_catalog_digest(root, item["song"]["live_id"])


def _list(root, token):
    # This cache is for display only. Never use it to authorize an installation.
    reader = Reader(token)
    folder = root / ".sifac-github-list"
    saved = folder / "last-list.json"
    try:
        revision, doc = reader.index()
    except ValueError:
        try:
            if folder.is_symlink() or saved.is_symlink() or not saved.is_file():
                raise ValueError(ERROR)
            with saved.open("rb") as src:
                digest, raw = src.read(LIMIT + 66).split(b"\n", 1)
            if hashlib.sha256(raw).hexdigest().encode() != digest:
                raise ValueError(ERROR)
            return None, parse(raw)[1]
        except (ValueError, OSError, TypeError, RecursionError):
            raise ValueError(ERROR) from None
    try:
        if not folder.is_symlink() and not saved.is_symlink() and getattr(reader, "verified", None):
            folder.mkdir(exist_ok=True)
            mv_download._library()._atomic_write(saved, revision.encode() + b"\n" + reader.verified)
    except OSError:
        pass  # A read-only cache must not prevent a live inventory.
    return revision, doc


def options(token, lang):
    root = mv_download._root()
    revision, doc = _list(root, token)
    choices = []
    for item in doc["packs"]:
        song = item["song"]
        try:
            state = status(item, _current(root, item), root)
        except (OSError, sqlite3.Error, ValueError):
            state = "unknown"
        labels = {"new": "New installation", "installed": "installed", "update": "Compatible update",
                  "incompatible": "Incompatible with this installation", **BLOCKS}
        label = f"{song['title']} · {mv_download._megabytes(song['size'])} · {i18n.tr(labels[state], lang)}"
        choices.append(dict(value=song["sha256"], label=label, state=state))
    return dict(revision=revision, choices=choices, offline=revision is None,
                notice=i18n.tr(OFFLINE, lang) if revision is None else "")


def chunk_path(digest, number):
    return f"chunks/{digest}/{number:03}.bin"


def _split_download(songs, reader, doc, item, folder, job):
    """Reuse checked chunks and resume interrupted HTTP reads. Verify the entire assembled pack too."""
    song = item["song"]
    final = folder / song["file"]
    if final.is_file() and songs.sha256_file(final) == (song["size"], song["sha256"]):
        return final, False
    folder.mkdir(parents=True, exist_ok=True)
    progress = mv_download._Progress(job, song["size"])
    joined = folder / (song["file"] + ".join")
    if joined.is_symlink():
        raise ValueError("Unsafe test cache")
    # A verified part in the assembly survives cancellation. Never trust its length alone.
    with joined.open("r+b" if joined.exists() else "x+b") as out:
        for number, digest in enumerate(item["parts"]):
            if job.should_stop():
                raise songs.Cancelled()
            offset = number * PART_SIZE
            size = min(PART_SIZE, song["size"] - offset)
            out.seek(offset)
            check = hashlib.sha256()
            remaining = size
            while remaining:
                block = out.read(min(songs.CHUNK, remaining))
                if not block:
                    break
                check.update(block)
                remaining -= len(block)
            if remaining == 0 and check.hexdigest() == digest:
                progress(size)
                continue
            out.seek(offset)
            out.truncate()
            name = f"{song['file']}.{number:03}.chunk"
            if any((folder / (name + suffix)).is_symlink() for suffix in ("", ".part")):
                raise ValueError("Unsafe test cache")
            url = _url(chunk_path(song["sha256"], number), doc["commit"])
            part, _ = songs._download_from([("GitHub", url)], dict(file=name, size=size, sha256=digest),
                                           folder, reader, lambda value: "" if value == url else "URL",
                                           job.log, progress, job.should_stop)
            with part.open("rb") as src:
                shutil.copyfileobj(src, out, songs.CHUNK)
            out.flush()
            os.fsync(out.fileno())
            part.unlink()
        out.truncate(song["size"])
        out.flush()
        os.fsync(out.fileno())
    if songs.sha256_file(joined) != (song["size"], song["sha256"]):
        joined.unlink()
        raise songs.DownloadError("The assembled pack differs from the selected version.")
    os.replace(joined, final)
    songs._fsync_directory(folder)
    return final, True


def transfer(reader, doc, item, folder, job):
    songs = mv_download._library()
    song = item["song"]
    url = _url(item["path"], doc["commit"])
    folder = Path(folder)
    if folder.is_symlink() or any((folder / (song["file"] + suffix)).is_symlink() for suffix in ("", ".part")):
        raise ValueError("Unsafe test cache")
    if item.get("parts"):
        return _split_download(songs, reader, doc, item, folder, job)
    return songs._download_from([("GitHub", url)], song, folder, reader,
                                lambda value: "" if value == url else "URL",
                                job.log, mv_download._Progress(job, song["size"]), job.should_stop)


def run(job, params):
    if params.get("archive") is True:
        from adminui.tools import sifac_archive
        params.pop("token", None)
        return sifac_archive.run(job, params)
    if params.get("stages") is True:
        from adminui.tools import sifac_stage_download
        return sifac_stage_download.run(job, params)
    lang = params.get("lang")
    library = mv_download._library()
    token = params.pop("token", None)
    try:
        if job.should_stop():
            raise library.Cancelled()
        reader = Reader(token)
        revision, doc = reader.index()
        if revision != params.get("revision"):
            raise ValueError(CHANGED)
        item, = [p for p in doc["packs"] if p["song"]["sha256"] == params.get("pack")]
        root = mv_download._root()
        song = item["song"]
        current = _current(root, item)
        state = status(item, current, root)
        if state == "installed":
            return i18n.tr("already installed", lang)
        if state in BLOCKS:
            raise ValueError(BLOCKS[state])
        if state not in ("update", "new"):
            raise ValueError("Incompatible with this installation")
        local = current if current in item.get("local_bases", ()) else None
        archived = None
        if local and item.get("archived"):
            if _receipt_only(root, item, local):
                archived = reader.catalog(doc["commit"], local)
                blocked = mv_download.blocker(root, song["live_id"], current, json.loads(archived))
                if blocked:
                    raise ValueError(blocked)
        job.log(song["title"])
        path, _ = transfer(reader, doc, item, root / CACHE, job)
    except library.Cancelled:
        return i18n.tr("Cancelled. Downloaded parts are kept and the next run continues them.", lang)
    except ValueError as error:
        if str(error) in (ERROR, CHANGED, "Incompatible with this installation", *BLOCKS.values()):
            raise ValueError(i18n.tr(str(error), lang)) from None
        raise ValueError(i18n.tr(CHANGED, lang)) from None
    finally:
        token = reader = None
    if job.should_stop():
        return i18n.tr("Cancelled. Downloaded parts are kept and the next run continues them.", lang)
    # The remote index authorizes digest pairs. All other fields must come from the file.
    expected = {k: v for k, v in item.items() if k not in ("local_bases", "archived", "parts")}
    if describe(path, item["path"], item["fresh"]) != expected:
        raise ValueError(i18n.tr(CHANGED, lang))
    job.progress(song["size"], song["size"])
    with serverctl.installation_server(job.log, stop=True, restart=serverctl._controller is not None):
        if job.should_stop():
            return i18n.tr("Cancelled. Downloaded parts are kept and the next run continues them.", lang)
        if _current(root, item) != current or status(item, current, root) != state:
            raise ValueError(i18n.tr(CHANGED, lang))
        mv_download.install_verified(root, path, song, clean=params.get("clean"), log=job.log,
                                     local_base_sha256=local, archived_base=archived)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass  # A locked download cache does not invalidate the committed installation.
    return song["title"] + " · " + i18n.tr("installed", lang)
