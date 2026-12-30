#!/usr/bin/env python3
"""Public, pinned archive.org asset downloads; no login, unpacking, or DB edits.

Call download() only inside the application's existing server/tool operation
barrier. The publication URL and digest must come from the reviewed release.
The UI callback uses its own download progress, not DB-upgrade stage weights.
"""
from __future__ import annotations

import concurrent.futures
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import errno
import hashlib
from http.client import HTTPException
import http.client
from itertools import chain
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

CHUNK = 128 * 1024
MAX_CATALOG = 256 * 1024
MAX_PROFILE = 64 * 1024 * 1024
METADATA_DIR = ".elichika-archive-index"
MAX_OBJECT = 141834336
TOTAL_OBJECTS = 42830
MAX_REQUIRED_NAMES = 100000
DEFAULT_WORKERS = 8
MAX_WORKERS = 32
PROFILES = tuple(f"gl/{p}/{lang}" for p in ("android", "ios") for lang in ("en", "ko", "zh")) + ("jp/android/ja", "jp/ios/ja")
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\Z")
ITEM = re.compile(r"[a-z0-9][a-z0-9_.-]{2,99}\Z")
HEX64 = re.compile(r"[a-f0-9]{64}\Z")
HEX32 = re.compile(r"[a-f0-9]{32}\Z")


class DownloadError(Exception):
    """Human-readable failure without remote response bodies or credentials."""


class StorageError(DownloadError):
    """Abort the job on local storage failures."""


class RangeUnsupported(DownloadError):
    """The public host returned a whole object to a range request."""


class Cancelled(Exception):
    """The caller requested cancellation; completed verified files are retained."""


def require(value, message):
    if not value:
        raise DownloadError(message)


def whole(value, maximum=None):
    return type(value) is int and value >= 0 and (maximum is None or value <= maximum)


def digest(value, pattern=HEX64):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def archive_url(item, path):
    require(isinstance(item, str) and ITEM.fullmatch(item), "Invalid archive item identifier.")
    require(isinstance(path, str) and all(NAME.fullmatch(p) for p in path.split("/")), "Invalid archive object path.")
    return "https://archive.org/download/" + item + "/" + path


def check_public_url(url):
    require(isinstance(url, str) and len(url) < 1024, "Invalid archive download URL.")
    parsed = urllib.parse.urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc == "archive.org" and not parsed.query and not parsed.fragment,
            "Downloads must use a public HTTPS archive.org URL.")
    parts = parsed.path.split("/")
    require(len(parts) >= 4 and parts[0] == "" and parts[1] == "download", "Invalid archive download URL path.")
    require(url == archive_url(parts[2], "/".join(parts[3:])), "Noncanonical archive download URL.")
    return url


class ArchiveRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlsplit(newurl)
        host = parsed.hostname or ""
        require(parsed.scheme == "https" and (host == "archive.org" or host.endswith(".archive.org")) and
                parsed.port in (None, 443) and parsed.username is None and parsed.password is None,
                "archive.org redirected outside its public HTTPS hosts.")
        return super().redirect_request(request, fp, code, msg, headers, newurl)


class PublicHTTP:
    def __init__(self):
        self.opener = urllib.request.build_opener(ArchiveRedirects())

    def _open(self, url, headers):
        check_public_url(url)
        request = urllib.request.Request(url, headers={"Accept-Encoding": "identity", "User-Agent": "Elichika-asset-download/1", **headers})
        return self.opener.open(request, timeout=20)

    def open(self, url):
        return self._open(url, {})

    def open_range(self, url, first, last):
        return self._open(url, {"Range": f"bytes={first}-{last}"})


_REDIRECTS = (301, 302, 303, 307, 308)
_DOWNLOAD = "https://archive.org/download/"


def _archive_host(url):
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    require(parsed.scheme == "https" and (host == "archive.org" or host.endswith(".archive.org")) and
            parsed.port in (None, 443) and parsed.username is None and parsed.password is None,
            "archive.org redirected outside its public HTTPS hosts.")
    return host


class _KeptResponse:
    """A response on a kept-alive connection. The connection goes back to its thread's pool only after the
    body was read to the end; any other close drops it (and the item's remembered data node)."""

    def __init__(self, owner, host, connection, response, forget):
        self._owner, self._host, self._connection, self._response, self._forget = owner, host, connection, response, forget
        self.status, self.headers, self._complete = response.status, response.headers, False

    def read(self, amount=-1):
        block = self._response.read() if amount is None or amount < 0 else self._response.read(amount)
        if not block or self._response.isclosed():
            self._complete = True
        return block

    def read1(self, amount):
        # Yield a small arriving block promptly so the slow-link check can run.
        block = getattr(self._response, "read1", self._response.read)(amount)
        if not block or self._response.isclosed():
            self._complete = True
        return block

    def close(self):
        if self._connection is None:
            return
        connection, self._connection = self._connection, None
        if self._complete and self._response.isclosed():
            self._owner._release(self._host, connection, self._response)
        else:
            connection.close()
            self._forget()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class KeepAliveHTTP:
    """archive.org over kept-alive HTTPS connections.

    archive.org answers /download/ITEM/PATH with a redirect to the data node that holds the item, so the
    plain opener paid two new TLS connections per file: with tens of thousands of small files that latency,
    not bandwidth, set the speed. The node prefix of each item is remembered and later files of the item go
    straight to it, over a connection each worker thread keeps open. A node that fails or answers an error is
    forgotten and the same request is made once more through archive.org. Every host, redirect or not, must
    be archive.org or *.archive.org on port 443. HTTP 429/503 pauses every worker for its Retry-After.
    """

    MAX_REDIRECTS = 5

    def __init__(self, connect=None, timeout=20, sleep=time.sleep, clock=time.monotonic):
        self._connect = connect or (lambda host: http.client.HTTPSConnection(host, 443, timeout=timeout))
        self._local, self._lock, self._nodes = threading.local(), threading.Lock(), {}
        self._sleep, self._clock, self._pause_until = sleep, clock, 0.0

    def open(self, url):
        return self._open(url, {})

    def open_range(self, url, first, last):
        return self._open(url, {"Range": f"bytes={first}-{last}"})

    def _pool(self):
        pool = getattr(self._local, "pool", None)
        if pool is None:
            pool = self._local.pool = {}
        return pool

    def _release(self, host, connection, response):
        if response.will_close:
            connection.close()
        else:
            old = self._pool().pop(host, None)
            if old is not None and old is not connection:
                old.close()
            self._pool()[host] = connection

    def _send(self, url, headers):
        host = _archive_host(url)
        parsed = urllib.parse.urlsplit(url)
        path = parsed.path + ("?" + parsed.query if parsed.query else "")
        connection = self._pool().pop(host, None)
        reused = connection is not None
        while True:
            if connection is None:
                connection = self._connect(host)
            try:
                connection.request("GET", path, headers=headers)
                return host, connection, connection.getresponse()
            except (OSError, HTTPException):
                connection.close()
                connection = None
                if not reused:
                    raise
                reused = False  # The server closed an idle kept-alive connection: once more on a new one.

    def _wait(self):
        while True:
            with self._lock:
                left = self._pause_until - self._clock()
            if left <= 0:
                return
            self._sleep(min(left, 1.0))

    def _throttle(self, retry_after):
        pause = min(30, int(retry_after)) if isinstance(retry_after, str) and retry_after.isdigit() else 5
        with self._lock:
            self._pause_until = max(self._pause_until, self._clock() + pause)

    def _forget(self, item, node=None):
        with self._lock:
            if item in self._nodes and node in (None, self._nodes[item]):
                del self._nodes[item]

    def _learn(self, item, rest, target):
        parsed = urllib.parse.urlsplit(target)
        suffix = "/items/" + item + "/" + rest
        if parsed.hostname != "archive.org" and not parsed.query and parsed.path.endswith(suffix):
            with self._lock:
                self._nodes[item] = target[:len(target) - len(rest)]

    def _open(self, url, headers):
        check_public_url(url)
        headers = {"Accept-Encoding": "identity", "User-Agent": "Elichika-asset-download/1", **headers}
        item, rest = url[len(_DOWNLOAD):].split("/", 1)
        with self._lock:
            node = self._nodes.get(item)
        routes = [node + rest, url] if node else [url]
        for index, start in enumerate(routes):
            direct = start != url
            try:
                return self._follow(start, headers, item, rest, lambda: self._forget(item))
            except (OSError, HTTPException, urllib.error.HTTPError, DownloadError):
                if not direct:
                    raise
                self._forget(item, node)  # A moved or failing node: ask archive.org again.

    def _follow(self, target, headers, item, rest, forget):
        for _ in range(self.MAX_REDIRECTS + 1):
            self._wait()
            host, connection, response = self._send(target, headers)
            if response.status in _REDIRECTS:
                location = response.headers.get("Location", "")
                response.read()
                self._release(host, connection, response)
                target = urllib.parse.urljoin(target, location)
                _archive_host(target)
                self._learn(item, rest, target)
                continue
            if response.status >= 400:
                connection.close()
                if response.status in (429, 503):
                    self._throttle(response.headers.get("Retry-After", ""))
                raise urllib.error.HTTPError(target, response.status, response.reason, response.headers, None)
            return _KeptResponse(self, host, connection, response, forget)
        raise DownloadError("archive.org redirected too many times.")


def public_http():
    """Kept-alive connections, unless HTTPS goes through a proxy (only urllib's opener uses it)."""
    return PublicHTTP() if urllib.request.getproxies().get("https") else KeepAliveHTTP()


@dataclass(frozen=True)
class Source:
    catalog_url: str
    catalog_sha256: str
    target_manifest_sha256: str

    def validate(self):
        check_public_url(self.catalog_url)
        require(self.catalog_url.endswith("/catalog.json"), "Archive source is not a catalog.json publication.")
        require(digest(self.catalog_sha256) and digest(self.target_manifest_sha256), "Archive publication SHA256 pins are missing or invalid.")


def select_profiles(region="gl", platform="android", language="all"):
    require(region in ("gl", "jp", "both"), "Choose GL, JP, or both regions.")
    require(platform in ("android", "ios", "both"), "Choose Android, iOS, or both platforms.")
    allowed = {"gl": ("all", "en", "ko", "zh"), "jp": ("all", "ja"), "both": ("all",)}
    require(language in allowed[region], "Choose a language valid for the selected region; both regions require all languages.")
    return tuple(p for p in PROFILES if (region == "both" or p.startswith(region + "/")) and
                 (platform == "both" or p.split("/")[1] == platform) and (language == "all" or p.endswith("/" + language)))


def validate_required_names(value):
    require(isinstance(value, (list, tuple, set, frozenset)) and len(value) <= MAX_REQUIRED_NAMES,
            "The server's required archive file list is invalid or too large.")
    require(all(isinstance(name, str) and NAME.fullmatch(name) for name in value),
            "The server's required archive file list contains an invalid filename.")
    names = set(value)
    require(len(names) == len(value), "The server's required archive file list contains duplicate filenames.")
    return names


@dataclass(frozen=True)
class CompactPack:
    name: str
    metapack: str
    offset: int
    size: int
    metapack_size: int
    sha256: str


@dataclass(frozen=True)
class RequiredFiles:
    names: frozenset
    compact: tuple


def decode_required_files(value):
    """Decode the effective catalog and preview pins from the local Go server."""
    if value is None:
        return None
    require(isinstance(value, dict) and value.keys() == {"names", "compact"},
            "The server returned an invalid compact Archive selection.")
    names = frozenset(validate_required_names(value["names"]))
    compact = value["compact"]
    require(isinstance(compact, list) and len(names) + len(compact) <= MAX_REQUIRED_NAMES,
            "The server's compact Archive selection is invalid or too large.")
    alias_names, packs = set(), []
    for row in compact:
        require(isinstance(row, dict) and row.keys() == {"name", "metapack", "offset", "size", "metapack_size", "sha256"},
                "The server returned an invalid compact Archive pack.")
        pack = CompactPack(**row)
        require(all(isinstance(name, str) and NAME.fullmatch(name) for name in (pack.name, pack.metapack)) and
                pack.name not in names and pack.name not in alias_names and
                whole(pack.metapack_size, MAX_OBJECT) and whole(pack.offset, pack.metapack_size) and
                whole(pack.size, pack.metapack_size - pack.offset) and pack.size > 0 and digest(pack.sha256),
                "The server returned invalid compact Archive pack pins.")
        packs.append(pack)
        alias_names.add(pack.name)
    require(all(pack.metapack not in alias_names for pack in packs), "A compact Archive pack cannot be its own metapack.")
    return RequiredFiles(names, tuple(packs))

class Progress:
    def __init__(self, callback, cancelled):
        self.callback, self.cancelled = callback, cancelled
        self.abort = threading.Event()
        self.lock, self.last = threading.Lock(), 0.0
        self.callback_lock, self.sequence, self.delivered = threading.RLock(), 0, 0
        self.value = {"stage": "catalog", "completed_files": 0, "total_files": 0, "completed_bytes": 0,
                      "total_bytes": 0, "transferred_bytes": 0, "reused_files": 0, "downloaded_files": 0, "current": ""}

    def check(self):
        if self.abort.is_set() or self.cancelled():
            raise Cancelled()

    def update(self, force=False, add=None, **changes):
        self.check()
        packet = None
        with self.lock:
            self.value.update(changes)
            for name, amount in (add or {}).items():
                self.value[name] += amount
            now = time.monotonic()
            if force or now - self.last >= .25:
                self.last = now
                self.sequence += 1
                packet = dict(self.value)
                packet["sequence"] = self.sequence
                total = packet["total_bytes"]
                packet["percent"] = 100 if packet["stage"] == "complete" else (min(100, packet["completed_bytes"] * 100 // total) if total else 0)
        if packet is not None and self.callback:
            with self.callback_lock:
                if packet["sequence"] <= self.delivered:
                    return
                self.delivered = packet["sequence"]
                try:
                    self.callback(packet)
                except Exception:
                    # UI observers do not own the verified filesystem transaction.
                    pass

    def wait(self, seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            self.check()
            time.sleep(min(.1, max(0, until - time.monotonic())))


def fetch(http, url, output, maximum, progress, *, size=None, sha256=None, md5=None, label="catalog", attempts=4, compact=None, resume=False):
    """Use a private temporary file. Only opt-in pinned whole files may retain a partial prefix."""
    if resume:
        require(compact is None and size == maximum and whole(size) and size > 0 and digest(sha256),
                "A resumable object needs a pinned length and SHA-256.")
    check_public_url(url)
    for attempt in range(attempts):
        progress.check()
        pause = min(8, 2 ** attempt)
        offset = 0
        if resume:
            offset = output.seek(0, os.SEEK_END)
            if offset >= size:
                if offset == size:
                    output.seek(0)
                    if hashlib.file_digest(output, "sha256").hexdigest() == sha256:
                        progress.position(size)
                        return size
                output.seek(0)
                output.truncate()
                offset = 0
            progress.position(offset)
        try:
            if offset:
                opened = http.open_range(url, offset, size - 1)
            elif compact is None:
                opened = http.open(url)
            else:
                last = compact.offset + compact.size - 1
                opened = http.open_range(url, compact.offset, last)
            with opened as response:
                status = response.status
                if offset and status == 206:
                    expected = f"bytes {offset}-{size - 1}/{size}"
                    if response.headers.get("Content-Range", "").strip() != expected:
                        # Never append an ambiguous range.
                        raise ConnectionError("unexpected resume range")
                elif compact is None:
                    # A 200 response ignored Range. Validate headers before replacing the prefix.
                    offset = 0
                    require(status == 200, f"{label}: expected a complete HTTP 200 response, received {status}.")
                else:
                    if status == 200:
                        raise RangeUnsupported(f"{label}: Archive did not return a byte range.")
                    content_range = f"bytes {compact.offset}-{last}/{compact.metapack_size}"
                    require(status == 206 and response.headers.get("Content-Range") == content_range,
                            f"{label}: Archive returned an unexpected byte range.")
                require(response.headers.get("Content-Encoding", "identity").lower() == "identity", f"{label}: server returned encoded content.")
                length = response.headers.get("Content-Length")
                require(length is None or (length.isdigit() and int(length) <= maximum), f"{label}: response length exceeds its limit.")
                if size is not None:
                    require(length is None or int(length) == size - offset, f"{label}: response length differs from the published size.")
                sha, checksum, count = hashlib.sha256(), hashlib.md5(), 0
                try:
                    output.seek(0)
                    if offset:
                        while count < offset:
                            progress.check()
                            block = output.read(min(CHUNK, offset - count))
                            require(block, f"{label}: missing local prefix.")
                            sha.update(block)
                            checksum.update(block)
                            count += len(block)
                    else:
                        output.truncate()
                    if resume:
                        progress.position(count)
                except OSError as error:
                    raise StorageError(f"{label}: temporary file reset failed ({error.strerror or type(error).__name__}).") from None
                deadline = time.monotonic() + 1800
                window_start, window_bytes = deadline - 1800, count
                read_block = getattr(response, "read1", response.read) if resume else response.read
                while True:
                    progress.check()
                    require(time.monotonic() < deadline, f"{label}: complete transfer exceeded 30 minutes.")
                    block = read_block(min(CHUNK, maximum - count + 1))
                    if not block:
                        break
                    count += len(block)
                    require(count <= maximum, f"{label}: response exceeds its published byte limit.")
                    try:
                        output.write(block)
                    except OSError as error:
                        raise StorageError(f"{label}: temporary asset write failed ({error.strerror or type(error).__name__}).") from None
                    sha.update(block)
                    checksum.update(block)
                    if resume:
                        progress.position(count)
                        now = time.monotonic()
                        if now - window_start >= 45 and count < size:
                            if count - window_bytes < 8192 * (now - window_start):
                                raise TimeoutError("slow Archive transfer")
                            window_start, window_bytes = now, count
                    else:
                        progress.update(add={"transferred_bytes": len(block)}, current=label)
                if resume and count < size:
                    raise ConnectionError("incomplete Archive transfer")
                if resume and sha.hexdigest() != sha256:
                    output.seek(0)
                    output.truncate()
                    progress.position(0)
                    raise ConnectionError("SHA-256 mismatch, restarting from zero")
                require(size is None or count == size, f"{label}: received {count} bytes; expected {size}.")
                require(sha256 is None or sha.hexdigest() == sha256, f"{label}: SHA256 verification failed.")
                require(md5 is None or checksum.hexdigest() == md5, f"{label}: MD5 verification failed.")
                try:
                    output.flush()
                    os.fsync(output.fileno())
                except OSError as error:
                    raise StorageError(f"{label}: temporary asset save failed ({error.strerror or type(error).__name__}).") from None
                return count
        except urllib.error.HTTPError as error:
            if resume and offset and error.code == 416:
                output.seek(0)
                output.truncate()
                progress.position(0)
            elif error.code not in (429, 500, 502, 503, 504):
                raise DownloadError(f"{label}: archive.org returned HTTP {error.code}.") from None
            reason_text = f"HTTP {error.code}"
            retry = (error.headers or {}).get("Retry-After", "")
            error.close()
            if retry.isdigit():
                pause = min(60, max(pause, int(retry)))
        except (OSError, urllib.error.URLError, TimeoutError, HTTPException) as error:
            reason_text = type(error).__name__
            if attempt + 1 == attempts:
                reason = getattr(error, "reason", error)
                detail = getattr(reason, "strerror", None) or str(reason) or type(reason).__name__
                detail = " ".join(detail.split())[:180]
                raise DownloadError(f"{label}: archive.org download failed after {attempts} attempts ({type(error).__name__}: {detail}).") from None
        if attempt + 1 == attempts:
            raise DownloadError(f"{label}: archive.org remained unavailable after {attempts} attempts.")
        if resume:
            progress.retry(attempt + 2, attempts, pause, reason_text)
        progress.wait(pause)


def load_catalog(path, source):
    with open(path, "r", encoding="utf-8") as f:
        value = json.load(f)
    require(isinstance(value, dict) and type(value.get("schema")) is int and value["schema"] == 1 and value.get("document_type") == "catalog", "Unsupported archive catalog schema.")
    require(value.get("status") == value.get("target_status") == "COMPLETE" and value.get("scope") == "authoritative_target", "Archive publication is incomplete or not authoritative.")
    require(value.get("requested_total") == value.get("expected_objects") == value.get("available_objects") == TOTAL_OBJECTS,
            "Archive catalog does not cover all 42,830 required files.")
    require(value.get("target_manifest_sha256") == source.target_manifest_sha256, "Archive target differs from the reviewed release target.")
    require(all(type(value.get(k)) is int and value[k] == 0 for k in ("missing_objects", "conflicting_objects", "unavailable_objects")), "Archive catalog reports missing or conflicting files.")
    require(digest(value.get("inventory_sha256")), "Archive inventory SHA256 is invalid.")
    require(whole(value.get("declared_bytes")) and value.get("declared_bytes") == value.get("verified_bytes") and value["declared_bytes"] > 0,
            "Archive catalog byte coverage is inconsistent.")
    descriptors = value.get("profile_manifests")
    require(isinstance(descriptors, list) and len(descriptors) == len(PROFILES), "Archive catalog must contain exactly eight profile manifests.")
    by_profile = {}
    for row in descriptors:
        require(isinstance(row, dict) and row.get("profile") in PROFILES and row["profile"] not in by_profile, "Duplicate or unknown archive profile.")
        profile = row["profile"]
        require(row.get("status") == row.get("target_status") == "COMPLETE" and row.get("scope") == "authoritative_target", f"{profile}: profile is incomplete.")
        require(all(whole(row.get(k), TOTAL_OBJECTS) for k in ("expected_objects", "available_objects")) and row["expected_objects"] == row["available_objects"] and
                all(whole(row.get(k)) for k in ("declared_bytes", "verified_bytes")) and row["declared_bytes"] == row["verified_bytes"], f"{profile}: profile counts or byte totals are inconsistent.")
        require(whole(row.get("bytes"), MAX_PROFILE) and row["bytes"] > 0 and digest(row.get("sha256")) and digest(row.get("md5"), HEX32), f"{profile}: manifest size or digests are invalid.")
        check_public_url(row.get("url"))
        require(row["url"] == source.catalog_url.removesuffix("catalog.json") + "profiles/" + profile + ".json", f"{profile}: manifest is outside the published index item.")
        by_profile[profile] = row
    return value, by_profile


def profile_records(path):
    """Read the producer's final objects array with at most one record buffered."""
    marker = ',"objects":['
    decoder = json.JSONDecoder()
    with open(path, "r", encoding="utf-8") as stream:
        prefix = ""
        while marker not in prefix:
            more = stream.read(4096)
            require(bool(more) and len(prefix) < 128 * 1024, "Profile objects array is missing or its header is too large.")
            prefix += more
        header, rest = prefix.split(marker, 1)
        value = json.loads(header + "}")
        require(isinstance(value, dict) and "objects" not in value, "Profile header is invalid.")
        yield value
        need_value = True
        first = True
        while True:
            rest = rest.lstrip()
            if not rest:
                rest = stream.read(4096)
                require(bool(rest), "Profile objects array ended unexpectedly.")
                continue
            if rest.startswith("]"):
                require(first or not need_value, "Profile objects array has a trailing comma.")
                tail = rest[1:] + stream.read(4096)
                require(tail.strip() == "}" and not stream.read(1), "Profile has data after its final objects array.")
                return
            if not need_value:
                require(rest.startswith(","), "Profile objects array separator is invalid.")
                rest, need_value = rest[1:], True
                continue
            while True:
                try:
                    obj, end = decoder.raw_decode(rest)
                    break
                except json.JSONDecodeError:
                    require(len(rest) < 32 * 1024, "Profile object exceeds its record size limit.")
                    more = stream.read(4096)
                    require(bool(more), "Profile contains an invalid JSON object.")
                    rest += more
            require(isinstance(obj, dict), "Profile asset record is not an object.")
            yield obj
            rest, need_value, first = rest[end:], False, False


def add_profile(db, path, row, catalog, progress=None):
    records = profile_records(path)
    header = next(records)
    profile = row["profile"]
    require(type(header.get("schema")) is int and header["schema"] == 1 and header.get("document_type") == "profile" and header.get("profile") == profile and
            header.get("inventory_sha256") == catalog["inventory_sha256"] and header.get("status") == header.get("target_status") == "COMPLETE" and
            header.get("scope") == "authoritative_target" and header.get("unavailable") == [], f"{profile}: manifest identity or completion status is invalid.")
    require(all(whole(header.get(k)) and header[k] == row[k] for k in ("expected_objects", "available_objects", "declared_bytes", "verified_bytes")), f"{profile}: manifest totals differ from its catalog descriptor.")
    count, size_total = 0, 0
    with db:
        for obj in records:
            if progress is not None and count % 128 == 0:
                progress.check()
            name, size = obj.get("name"), obj.get("size")
            require(isinstance(name, str) and NAME.fullmatch(name) and obj.get("path") == "packs/" + name, f"{profile}: invalid asset name or path.")
            require(whole(size, MAX_OBJECT) and digest(obj.get("sha256")) and digest(obj.get("md5"), HEX32), f"{name}: invalid asset size or digests.")
            require(obj.get("url") == archive_url(obj.get("item"), obj["path"]), f"{name}: download URL differs from its item and path.")
            membership = obj.get("profiles")
            require(isinstance(membership, list) and all(isinstance(p, str) and p in PROFILES for p in membership) and
                    profile in membership and len(membership) == len(set(membership)), f"{name}: invalid profile memberships.")
            identity = (size, obj["sha256"], obj["md5"], obj["url"], json.dumps(sorted(membership), separators=(",", ":")))
            try:
                db.execute("INSERT INTO membership VALUES (?, ?)", (profile, name))
            except sqlite3.IntegrityError:
                raise DownloadError(f"{profile}: duplicate asset {name}.") from None
            old = db.execute("SELECT size, sha256, md5, url, profiles FROM objects WHERE name=?", (name,)).fetchone()
            require(old is None or old == identity, f"{name}: selected profiles disagree on the asset identity.")
            if old is None:
                db.execute("INSERT INTO objects VALUES (?, ?, ?, ?, ?, ?)", (name, *identity))
            count += 1
            size_total += size
            require(count <= row["expected_objects"] and size_total <= row["declared_bytes"], f"{profile}: manifest exceeds its published totals.")
    require(count == row["expected_objects"] and size_total == row["declared_bytes"], f"{profile}: manifest record totals do not match its descriptor.")


def indexed_packs(packs, names, progress):
    """Snapshot the same depth-first, last-basename index as the Go server."""
    seen, files = set(), {}

    def entries(path):
        progress.check()
        try:
            resolved = Path(path).resolve(strict=True)
            if resolved not in seen:
                seen.add(resolved)
                with os.scandir(path) as children:
                    return iter(sorted(children, key=lambda child: os.fsencode(child.name)))
        except (OSError, RuntimeError):
            # The server skips unreadable folders and broken directory links.
            pass
        return iter(())

    stack = [entries(packs)]
    visited = 0
    while stack:
        entry = next(stack[-1], None)
        if entry is None:
            stack.pop()
            continue
        visited += 1
        if visited % 128 == 0:
            progress.check()
        try:
            if entry.is_dir():
                stack.append(entries(entry.path))
            elif len(stack) > 1 and entry.name in names and entry.is_file():
                # Flat canonical files are always checked separately first.
                files[entry.name] = Path(entry.path)
        except OSError:
            pass
    return files


def regular_pack(info):
    return stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def existing_matches(path, name, size, sha256, progress, *, root_fd=None, primary=False,
                     offset=0, container_size=None, output=None):
    """Return True for verified bytes, False for corruption, None if absent."""
    opened = path
    if primary and root_fd is None:
        try:
            require(regular_pack(path.lstat()), f"{name}: destination is not a regular file.")
        except FileNotFoundError:
            return None
    elif root_fd is None:
        # A cache read may follow the same owner symlink as Go. Open only its
        # resolved regular file, then prove the named route still goes there.
        try:
            opened = path.resolve(strict=True)
            if not stat.S_ISREG(opened.stat().st_mode):
                return None
        except RuntimeError:  # pathlib's symlink-loop error before Python 3.13
            return None
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                return None
            raise DownloadError(f"{name}: the existing served file cannot be inspected safely.") from None
    try:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(opened, flags, dir_fd=root_fd)
    except FileNotFoundError:
        return None
    except OSError:
        raise DownloadError(f"{name}: existing file cannot be opened safely; check permissions or symbolic links.") from None
    try:
        info = os.fstat(fd)
        require(regular_pack(info), f"{name}: destination is not a regular file.")
        if info.st_size != (size if container_size is None else container_size):
            return False
        sha, remaining = hashlib.sha256(), size
        with os.fdopen(fd, "rb", closefd=False) as source:
            source.seek(offset)
            if output is not None:
                output.seek(0)
                output.truncate()
            while remaining and (block := source.read(min(CHUNK, remaining))):
                progress.check()
                sha.update(block)
                remaining -= len(block)
                if output is not None:
                    output.write(block)
                progress.update(current=name)
        after = os.fstat(fd)
        try:
            current = os.stat(path, dir_fd=root_fd, follow_symlinks=root_fd is None and not primary)
            if os.name == "nt" and regular_pack(current):
                # Windows path stats and descriptor stats can report different
                # file identifiers. Compare the opened file with a second
                # descriptor for the currently served pathname.
                named = os.open(path, flags)
                try:
                    current = os.fstat(named)
                finally:
                    os.close(named)
        except OSError:
            current = None
        require(current is not None and regular_pack(current) and os.path.samestat(info, current) and
                (info.st_size, info.st_mtime_ns, info.st_ctime_ns) == (after.st_size, after.st_mtime_ns, after.st_ctime_ns) ==
                (current.st_size, current.st_mtime_ns, current.st_ctime_ns),
                f"{name}: existing file changed while checking it; stop other asset writers.")
        return remaining == 0 and sha.hexdigest() == sha256
    finally:
        os.close(fd)


def restrict_to_required(db, names):
    """Retain exact names after validating the published selection's totals."""
    with db:
        db.execute("CREATE TEMP TABLE required (name TEXT PRIMARY KEY COLLATE BINARY)")
        db.executemany("INSERT INTO required VALUES (?)", ((name,) for name in names))
        # Use the indexed case-insensitive lookup first, then require the exact
        # server filename. A case-folded match cannot authorize a download.
        unpublished = [name for (name,) in db.execute("""
            SELECT r.name FROM required r
            LEFT JOIN objects o ON o.name=r.name AND o.name COLLATE BINARY=r.name
            WHERE o.name IS NULL ORDER BY r.name
        """)]
        db.execute("DELETE FROM objects WHERE NOT EXISTS (SELECT 1 FROM required r WHERE r.name=objects.name)")
    return unpublished


def compact_archive_objects(db, required):
    """Keep parent metadata before filtering the published whole-object list."""
    compact = {}
    for pack in required.compact:
        parent = db.execute("SELECT size,sha256,md5,url FROM objects WHERE name=? AND name COLLATE BINARY=?",
                            (pack.metapack, pack.metapack)).fetchone()
        if parent is not None:
            require(parent[0] == pack.metapack_size, f"{pack.name}: Archive metapack size differs from the server's preview pin.")
            if pack.metapack in required.names:
                # The server can derive the alias from the verified whole pack.
                continue
        compact[pack.name] = (pack, parent)
    return compact


def fetch_compact(http, pack, parent, output, work, progress):
    require(parent is not None, f"{pack.name}: its source metapack is unavailable in this Archive selection and the local cache.")
    whole_size, whole_sha, whole_md5, url = parent
    try:
        fetch(http, url, output, pack.size, progress, size=pack.size, sha256=pack.sha256, label=pack.name, compact=pack)
    except RangeUnsupported:
        require(shutil.disk_usage(work).free >= whole_size + 8 * 1024 * 1024,
                f"{pack.name}: insufficient free disk space to verify its Archive metapack.")
        with tempfile.TemporaryFile(dir=work) as original:
            fetch(http, url, original, whole_size, progress, size=whole_size, sha256=whole_sha, md5=whole_md5, label=pack.metapack)
            original.seek(pack.offset)
            data = original.read(pack.size)
        require(len(data) == pack.size and hashlib.sha256(data).hexdigest() == pack.sha256,
                f"{pack.name}: SHA256 verification failed for the metapack's preview.")
        output.seek(0)
        output.truncate()
        output.write(data)


def served_regular(path, *, root_fd=None):
    try:
        return stat.S_ISREG(os.stat(path, dir_fd=root_fd).st_mode)
    except OSError:
        return False


@contextmanager
def pack_destination(packs):
    if os.name != "nt":
        descriptor = os.open(packs, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            yield packs, descriptor
        finally:
            os.close(descriptor)
        return

    # Windows cannot rename relative to a directory descriptor. Hold the real
    # destination and every ancestor open without FILE_SHARE_DELETE so the
    # absolute paths used by the download workers cannot be moved underneath them.
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_dir = kernel.CreateFileW
    open_dir.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                         wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    open_dir.restype = wintypes.HANDLE
    close_dir = kernel.CloseHandle
    close_dir.argtypes = (wintypes.HANDLE,)
    close_dir.restype = wintypes.BOOL
    reparse = stat.FILE_ATTRIBUTE_REPARSE_POINT
    require(not packs.lstat().st_file_attributes & reparse, "The Archive cache folder cannot be a symbolic link or junction.")
    packs = packs.resolve(strict=True)
    with ExitStack() as locked:
        for folder in (*reversed(packs.parents), packs):
            flags = 0x02000000 | 0x00200000  # BACKUP_SEMANTICS (directory), OPEN_REPARSE_POINT
            handle = open_dir(str(folder), 0x80, 0x03, None, 3, flags, None)  # read attributes, share read/write, open existing
            require(handle != ctypes.c_void_p(-1).value, "The Archive cache folder could not be locked for safe writes.")
            locked.callback(close_dir, handle)
            info = folder.lstat()
            require(stat.S_ISDIR(info.st_mode) and not info.st_file_attributes & reparse,
                    "The Archive cache folder changed or contains a junction.")
        yield packs, None


@contextmanager
def metadata_destination(packs, root_fd, *, create=False):
    """Open an optional cache of one catalog and one manifest per profile."""
    folder = packs / METADATA_DIR
    name = METADATA_DIR if root_fd is not None else folder
    with ExitStack() as locked:
        try:
            if create:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=root_fd)
                except FileExistsError:
                    pass
            if root_fd is None:
                destination = locked.enter_context(pack_destination(folder))
            else:
                descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
                locked.callback(os.close, descriptor)
                destination = folder, descriptor
        except (OSError, DownloadError):
            # Cache access is optional, including on read-only and symlinked paths.
            destination = None
        yield destination


def read_cached_metadata(cache, name, output, maximum, report, *, size, sha256, md5):
    """Take a verified private snapshot before parsing cache contents."""
    if cache is None:
        return False
    directory, descriptor = cache
    path = name if descriptor is not None else directory / name
    try:
        if not regular_pack(os.stat(path, dir_fd=descriptor, follow_symlinks=False)):
            return False
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        source = os.fdopen(os.open(path, flags, dir_fd=descriptor), "rb")
    except OSError:
        return False
    sha = hashlib.sha256()
    checksum = hashlib.md5() if md5 is not None else None
    with source:
        info = os.fstat(source.fileno())
        if not regular_pack(info) or info.st_size > maximum or (size is not None and info.st_size != size):
            return False
        count = 0
        while True:
            report.check()
            try:
                block = source.read(min(CHUNK, maximum - count + 1))
            except OSError:
                return False
            if not block:
                break
            count += len(block)
            if count > maximum:
                return False
            output.write(block)
            sha.update(block)
            if checksum is not None:
                checksum.update(block)
    return ((size is None or count == size) and sha.hexdigest() == sha256 and
            (checksum is None or checksum.hexdigest() == md5))


def stage_metadata(cache, path, http, url, maximum, report, *, size=None, sha256, md5=None, label="catalog"):
    with path.open("w+b") as output:
        if read_cached_metadata(cache, path.name, output, maximum, report, size=size, sha256=sha256, md5=md5):
            return True
        fetch(http, url, output, maximum, report, size=size, sha256=sha256, md5=md5, label=label)
    return False


def load_metadata(source, selected, packs, root_fd, work, db, http, report):
    fetched = []
    with metadata_destination(packs, root_fd) as cache:
        path = work / ".catalog.json"
        reused = stage_metadata(cache, path, http, source.catalog_url, MAX_CATALOG, report, sha256=source.catalog_sha256)
        catalog, descriptors = load_catalog(path, source)
        if not reused:
            fetched.append(path)
        for profile in selected:
            report.update(force=True, stage="profile", current=profile)
            row = descriptors[profile]
            path = work / ("." + profile.replace("/", "-") + ".json")
            reused = stage_metadata(cache, path, http, row["url"], MAX_PROFILE, report, size=row["bytes"],
                                    sha256=row["sha256"], md5=row["md5"], label=profile)
            add_profile(db, path, row, catalog, report)
            if reused:
                path.unlink()
            else:
                fetched.append(path)
    return catalog, fetched


def save_metadata(packs, root_fd, fetched):
    if not fetched:
        return
    with metadata_destination(packs, root_fd, create=True) as cache:
        if cache is None:
            return
        directory, descriptor = cache
        for path in fetched:
            name = path.name if descriptor is not None else directory / path.name
            try:
                try:
                    if not regular_pack(os.stat(name, dir_fd=descriptor, follow_symlinks=False)):
                        continue
                except FileNotFoundError:
                    pass
                os.replace(path, name, dst_dir_fd=descriptor)
            except OSError:
                # A failed optional cache write must not block the asset transfer.
                continue
        if descriptor is not None:
            try:
                os.fsync(descriptor)
            except OSError:
                pass  # Reuse always verifies the cache again.


def remove_stopped_downloads(packs, age=3600):
    """Delete the working folders of downloads that were ended with the app; a running one still writes to its files."""
    for folder in Path(packs).glob(".elichika-download-*"):
        try:
            if not folder.is_symlink() and max(path.stat().st_mtime for path in (folder, *folder.iterdir())) < time.time() - age:
                shutil.rmtree(folder)
        except OSError:
            pass  # another download has just finished and removed it


def _download(source, packs, *, region="gl", platform="android", language="all", workers=DEFAULT_WORKERS, progress=None, cancelled=None, http=None,
              static_packs=None, required_names=None):
    """Download selected verified originals. Valid completed files resume across calls.

    Returns counts. Raises Cancelled or DownloadError. Does not start/stop a
    server, edit config/masterdata, add mods, or use archive.org credentials.
    """
    require(isinstance(source, Source), "Archive source must contain reviewed publication URL and SHA256 pins.")
    source.validate()
    selected = select_profiles(region, platform, language)
    required = required_names if isinstance(required_names, RequiredFiles) else None
    required_names = required.names if required is not None else (None if required_names is None else validate_required_names(required_names))
    require(type(workers) is int and 1 <= workers <= MAX_WORKERS, "Download workers must be between 1 and 32.")
    report = Progress(progress, cancelled or (lambda: False))
    report.update(force=True)
    http = http or public_http()
    packs = Path(packs).absolute()
    static_packs = Path(static_packs).absolute() if static_packs is not None else None
    if static_packs == packs:
        static_packs = None
    packs.mkdir(parents=True, exist_ok=True)
    with pack_destination(packs) as (packs, root_fd):
        remove_stopped_downloads(packs)
        with tempfile.TemporaryDirectory(prefix=".elichika-download-", dir=packs) as temporary:
            work = Path(temporary)
            db = sqlite3.connect(work / "selection.sqlite3")
            try:
                db.executescript("PRAGMA journal_mode=DELETE; PRAGMA cache_size=-1024; CREATE TABLE objects(name TEXT PRIMARY KEY COLLATE NOCASE,size INTEGER,sha256 TEXT,md5 TEXT,url TEXT,profiles TEXT); CREATE TABLE membership(profile TEXT,name TEXT,PRIMARY KEY(profile,name));")
                catalog, fetched = load_metadata(source, selected, packs, root_fd, work, db, http, report)
                total, total_bytes = db.execute("SELECT count(*),coalesce(sum(size),0) FROM objects").fetchone()
                require(total <= TOTAL_OBJECTS, "Selected archive union exceeds the catalog's file count.")
                if selected == PROFILES:
                    require(total == TOTAL_OBJECTS and total_bytes == catalog["declared_bytes"], "Complete selected profile union does not cover the catalog's 42,830 files and byte total.")
                compact = compact_archive_objects(db, required) if required is not None else {}
                unpublished = []
                if required_names is not None:
                    unpublished = restrict_to_required(db, required_names)
                    total, total_bytes = db.execute("SELECT count(*),coalesce(sum(size),0) FROM objects").fetchone()
                    total += len(compact)
                    total_bytes += sum(pack.size for pack, _ in compact.values())
                report.update(force=True, stage="files", total_files=total, total_bytes=total_bytes, current="")
                names = required_names if required_names is not None else {name for (name,) in db.execute("SELECT name FROM objects")}
                names = names | set(compact) | {pack.metapack for pack, _ in compact.values()}
                indexed = indexed_packs(packs, names, report) if names else {}

                def available(name, size, sha256, **section):
                    canonical = name if root_fd is not None else packs / name
                    reused = existing_matches(canonical, name, size, sha256, report, root_fd=root_fd, primary=True, **section)
                    if reused is None:
                        alternate = indexed.get(name)
                        if alternate is not None:
                            reused = existing_matches(alternate, name, size, sha256, report, **section)
                        if reused is None and static_packs is not None:
                            reused = existing_matches(static_packs / name, name, size, sha256, report, **section)
                        if reused:
                            # A new canonical file shadows these read-only sources.
                            primary_match = existing_matches(canonical, name, size, sha256, report, root_fd=root_fd, primary=True, **section)
                            if primary_match is not None:
                                reused = primary_match
                    return reused

                missing = []
                for name in unpublished:
                    report.check()
                    alternate = indexed.get(name)
                    # The catalog has no digest for these names. Keep already
                    # served local assets separate from verified public files.
                    canonical = name if root_fd is not None else packs / name
                    if not (served_regular(canonical, root_fd=root_fd) or
                            (alternate is not None and served_regular(alternate)) or
                            (static_packs is not None and (served_regular(static_packs / name) or
                             served_regular(static_packs / "assets" / name)))):  # songs and cards of earlier installers
                        missing.append(name)
                for pack, parent in compact.values():
                    if parent is None and not available(pack.name, pack.size, pack.sha256) and not available(
                            pack.metapack, pack.size, pack.sha256, offset=pack.offset, container_size=pack.metapack_size):
                        missing.append(pack.name)
                require(not missing, f"{len(missing)} required files are unavailable in this Archive selection and the local cache: {', '.join(missing[:8])}.")
                report.check()
                save_metadata(packs, root_fd, fetched)

                def one(row):
                    name, size, sha256, md5, url = row
                    report.check()
                    canonical = name if root_fd is not None else packs / name
                    reused = available(name, size, sha256)
                    if not reused:
                        require(shutil.disk_usage(work).free >= size + 8 * 1024 * 1024,
                                f"{name}: insufficient free disk space for the next verified asset.")
                        fd, filename = tempfile.mkstemp(prefix="asset-", dir=work)
                        try:
                            with os.fdopen(fd, "w+b") as output:
                                if name in compact:
                                    pack, parent = compact[name]
                                    reused = available(pack.metapack, size, sha256, offset=pack.offset,
                                                       container_size=pack.metapack_size, output=output)
                                    if not reused:
                                        fetch_compact(http, pack, parent, output, work, report)
                                    output.flush()
                                    os.fsync(output.fileno())
                                else:
                                    fetch(http, url, output, size, report, size=size, sha256=sha256, md5=md5, label=name)
                            report.check()
                            try:
                                target = os.stat(canonical, dir_fd=root_fd, follow_symlinks=False)
                                require(regular_pack(target), f"{name}: destination changed to a nonregular file.")
                            except FileNotFoundError:
                                pass
                            os.replace(filename, canonical, dst_dir_fd=root_fd)
                            if root_fd is not None:
                                os.fsync(root_fd)
                        finally:
                            Path(filename).unlink(missing_ok=True)
                    report.update(add={"completed_files": 1, "completed_bytes": size, "reused_files" if reused else "downloaded_files": 1}, current=name)

                rows = iter(db.execute("SELECT name,size,sha256,md5,url FROM objects ORDER BY name"))
                rows = chain(rows, ((name, pack.size, pack.sha256, None, None) for name, (pack, _) in compact.items()))
                # At most workers live tasks; never enqueue the entire catalog.
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers, thread_name_prefix="archive-assets") as pool:
                    active = set()
                    try:
                        for row in rows:
                            report.check()
                            active.add(pool.submit(one, row))
                            if len(active) >= workers:
                                done, active = concurrent.futures.wait(active, return_when=concurrent.futures.FIRST_COMPLETED)
                                for future in done:
                                    future.result()
                        for future in active:
                            future.result()
                    except BaseException:
                        report.abort.set()
                        for future in active:
                            future.cancel()
                        raise
                report.update(force=True, stage="complete", current="")
                return {"profiles": list(selected), "local_unpublished_files": len(unpublished), **report.value}
            finally:
                db.close()


def download(source, packs, *, region="gl", platform="android", language="all", workers=DEFAULT_WORKERS, progress=None, cancelled=None, http=None,
             static_packs=None, required_names=None):
    """Verify and reuse served cache files, including optional flat static/."""
    try:
        return _download(source, packs, region=region, platform=platform, language=language,
                         workers=workers, progress=progress, cancelled=cancelled, http=http, static_packs=static_packs,
                         required_names=required_names)
    except (Cancelled, DownloadError):
        raise
    except (json.JSONDecodeError, UnicodeError):
        raise DownloadError("The published archive manifest is not valid UTF-8 JSON.") from None
    except sqlite3.Error as error:
        raise DownloadError(f"The temporary selected-file index failed ({type(error).__name__}); check available storage.") from None
    except OSError as error:
        raise DownloadError(f"The asset folder or temporary files could not be accessed ({error.strerror or type(error).__name__}).") from None


def console_progress_record(packet):
    """Map a module event to existing Mac ConsoleJob.Progress JSON keys.

    Assign this directly under the runtime job lock. Do not pass it through
    payload_upgrade_progress.make_record, whose stages describe DB upgrades.
    """
    return {"stage": "archive_" + packet["stage"], "completed": packet["completed_bytes"],
            "total": packet["total_bytes"], "current": packet["current"], "percent": packet["percent"]}
