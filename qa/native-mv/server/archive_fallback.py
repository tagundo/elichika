"""Private Archive origin for the Go fixture's existing on-demand pack cache."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import re
import secrets
from threading import Lock, Thread
import time

from archive_https import PublicHTTP

PACK = re.compile(r"[a-z0-9]{6}\Z")
RANGE = re.compile(r"bytes=(\d+)-(\d+)\Z")
BUDGET = 128_000_000
VERIFY_SECONDS = 23
GO_WAIT_SECONDS = 26


class ArchiveRequestError(Exception):
    def __init__(self, status, category):
        self.status = status
        self.category = category


def read_pack(source):
    """Return the full physical bytes only after length, scope and hash verification."""
    size = source["size"]
    deadline = time.monotonic() + VERIFY_SECONDS
    fingerprint = hashlib.sha256()
    result = bytearray()
    with PublicHTTP().open(source["url"], size, timeout=5) as response:
        while len(result) < size + 1:
            if time.monotonic() >= deadline:
                raise ArchiveRequestError(504, "verification-timeout")
            chunk = response.read(min(128 * 1024, size + 1 - len(result)))
            if not chunk:
                break
            fingerprint.update(chunk)
            result.extend(chunk)
    if time.monotonic() > deadline:
        raise ArchiveRequestError(504, "verification-timeout")
    if len(result) != size or fingerprint.hexdigest() != source["sha256"]:
        raise ArchiveRequestError(502, "verification-failed")
    return result


class VerifiedOrigin:
    def __init__(self, inventory, executor, observe, fetch):
        if inventory["profile"] != "gl/android/en":
            raise ValueError("Expected pinned GL Android English inventory")
        self.packs = {item["name"]: item for item in inventory["objects"]}
        if len(self.packs) != len(inventory["objects"]):
            raise ValueError("The Archive inventory repeats a physical pack")
        self.executor, self.observe, self.fetch = executor, observe, fetch
        self.lock, self.pending, self.reserved = Lock(), {}, 0

    def retrieve(self, name):
        source = self.packs.get(name)
        if source is None:
            raise ArchiveRequestError(404, "outside-pinned-inventory")
        with self.lock:
            future = self.pending.get(name)
            if future is None:
                size = source["size"]
                if type(size) is not int or not 0 < size <= BUDGET - self.reserved:
                    raise ArchiveRequestError(413, "download-budget")
                self.reserved += size
                future = self.executor.submit(self.fetch, source)
                self.pending[name] = future
        try:
            return future.result(GO_WAIT_SECONDS)
        except TimeoutError as error:
            raise ArchiveRequestError(504, "verification-timeout") from error
        except OSError as error:
            raise ArchiveRequestError(502, "archive-unavailable") from error
        except ValueError as error:
            raise ArchiveRequestError(502, "verification-failed") from error


@contextmanager
def private_archive_origin(inventory, observe, fetch=read_pack):
    prefix = "/" + secrets.token_hex(16) + "/static/"
    with ThreadPoolExecutor(max_workers=3) as jobs:
        content = VerifiedOrigin(inventory, jobs, observe, fetch)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                tail = self.path[len(prefix):]
                if not self.path.startswith(prefix) or not PACK.fullmatch(tail):
                    self.send_error(404)
                    return
                # Validate requested byte span before fetching an otherwise approved object.
                source = content.packs.get(tail)
                span = self.headers.get("Range")
                extent = None
                if span and source:
                    match = RANGE.fullmatch(span)
                    if match is None:
                        self.send_error(416)
                        return
                    extent = int(match[1]), int(match[2])
                    if not 0 <= extent[0] <= extent[1] < source["size"]:
                        self.send_error(416)
                        return
                try:
                    data = content.retrieve(tail)
                except ArchiveRequestError as error:
                    content.observe(cdnFixture=error.category, resource=tail, status=error.status)
                    self.send_error(error.status)
                    return
                if extent is None:
                    self.send_response(200)
                    outgoing = data
                else:
                    start, end = extent
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                    outgoing = memoryview(data)[start:end+1]
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(outgoing)))
                self.end_headers()
                self.wfile.write(outgoing)
                content.observe(cdnFixture="served-verified", resource=tail, bytes=len(outgoing))

            def log_message(self, *_):
                return

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            service = Thread(target=server.serve_forever, daemon=True)
            service.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}{prefix}"
            finally:
                server.shutdown()
                service.join(timeout=3)
