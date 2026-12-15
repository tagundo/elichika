"""Verify every byte from the public download route with bounded, retriable reads."""
import hashlib
import http.client
import time
import urllib.request

import sifac_stage_upload as ia


def verify(opener, url, entry, *, block=4 << 20, sleep=time.sleep):
    size = entry["size"]
    if ia.url_refusal(url) or not url.startswith("https://archive.org/download/") or size <= 0 or block <= 0:
        raise ia.Refused("Invalid trial verification input")
    digest = hashlib.sha256()
    for start in range(0, size, block):
        end = min(size, start + block) - 1
        request = urllib.request.Request(url, headers={
            "Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"})
        for attempt in range(4):
            try:
                with opener.open(request, timeout=55) as resp:
                    if ia.url_refusal(resp.geturl()) or resp.status != 206:
                        raise ia.Refused("Expected HTTP 206 on approved host")
                    if resp.headers.get("Content-Range") != f"bytes {start}-{end}/{size}":
                        raise ia.Refused("Incorrect range or total size")
                    data = resp.read(end - start + 2)
                    if len(data) != end - start + 1:
                        raise OSError("Incomplete or oversized range")
                break
            except (OSError, http.client.HTTPException) as exc:
                if attempt == 3:
                    raise ia.Refused(f"{entry['file']}: range {start}-{end} failed") from exc
                sleep(2 ** attempt)
        digest.update(data)
    if digest.hexdigest() != entry["sha256"]:
        raise ia.Refused(f"{entry['file']}: SHA-256 mismatch")
