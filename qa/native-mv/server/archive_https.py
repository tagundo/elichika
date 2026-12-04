"""Bounded HTTPS reads from the public Archive.org native-fixture inventory."""

import urllib.parse
import urllib.request


def archive_url(value):
    address = urllib.parse.urlsplit(value)
    host = address.hostname or ""
    if (address.scheme != "https" or address.username or address.password or address.port not in (None, 443)
            or address.fragment or not (host == "archive.org" or host.endswith(".archive.org"))):
        raise ValueError("Expected a public Archive.org HTTPS object")
    return value


class ArchiveRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, status, message, headers, target):
        return super().redirect_request(request, file, status, message, headers, archive_url(target))


class PublicHTTP:
    def __init__(self):
        self.transport = urllib.request.build_opener(ArchiveRedirect())

    def open(self, url, size=None):
        headers = {"User-Agent": "Elichika-native-mv-fixture", "Accept-Encoding": "identity"}
        if size is not None:
            if type(size) is not int or not 0 < size <= 128_000_000:
                raise ValueError("Invalid approved Archive byte range")
            headers["Range"] = f"bytes=0-{size - 1}"
        response = self.transport.open(urllib.request.Request(archive_url(url), headers=headers), timeout=45)
        expected_range = None if size is None else f"bytes 0-{size - 1}/{size}"
        if response.status == 206 and (expected_range is None or response.headers.get("Content-Range") != expected_range):
            response.close()
            raise ValueError("Archive object does not match the approved physical range")
        if response.status not in (200, 206):
            response.close()
            raise ValueError("Archive object could not be read")
        return response
