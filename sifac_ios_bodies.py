"""Rebuild the stage bodies and main timelines that Elichika 17.39 installs over its downloads.

The catalog's `stage` rows and the 65 main `live_timeline` rows do not name the downloaded packs
but packs made from them on the device: [start, length] pieces of the download, and [-1, length]
pieces of a difference (assets/sifac-patches/stNNN.diff, or literals in the installer). Both the
download and the result stand behind the game's stream. `build` makes one of them for Android,
or goes straight on to the iOS pack without keeping the Android one.
"""
import hashlib
import io
import os

import sifac_ios_pack as packs

need = packs.need


class Patched(io.RawIOBase):
    """The corrected bundle as a plain, seekable stream, so it never has to exist on disk."""

    def __init__(self, source, ops, literal):
        self.source, self.literal, self.at, self.pieces = packs.Source(source), literal, 0, []
        total = used = 0
        for start, length in ops:
            if start < 0:
                self.pieces.append((total, length, None, used))
                used += length
            else:
                self.pieces.append((total, length, start, 0))
            total += length
        self.size = total
        need(self.source.encrypted and literal.seek(0, os.SEEK_END) == used, "The steps do not use the whole difference")

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.at

    def seek(self, offset, whence=os.SEEK_SET):
        self.at = offset + (0, self.at, self.size)[whence]
        return self.at

    def read(self, count=-1):
        end = self.size if count < 0 else min(self.size, self.at + count)
        out = []
        for start, length, origin, used in self.pieces:
            low, high = max(self.at, start), min(end, start + length)
            if low >= high:
                continue
            if origin is None:
                self.literal.seek(used + low - start)
                out.append(self.literal.read(high - low))
            else:
                out.append(self.source.read(origin + low - start, high - low))
        data = b"".join(out)
        need(len(data) == max(0, end - self.at), "Truncated download")
        self.at = max(self.at, end)
        return data


def _check(stream, row):
    """The Android pack this would make must be the one the catalog names."""
    need(stream.size == row["size"], "Corrected size differs")
    found, at = hashlib.sha256(), 0
    stream.seek(0)
    while at < stream.size:
        data = stream.read(packs.PIECE)
        found.update(packs.crypt(data, at))
        at += len(data)
    need(found.hexdigest() == row["sha256"], "Corrected pack differs from the catalog")


def build(row, source, difference, destination, *, ios=True, shaders=None):
    """Make one body from the downloaded pack at `source`. Returns (sha256, size) of the new file.

    `row` needs "ops", "size" and "sha256" (of the Android result), as in the SIFAC kit.
    """
    with open(source, "rb") as origin:
        stream = Patched(origin, row["ops"], io.BytesIO(difference))
        _check(stream, row)
        view = packs.Source(stream)
        return packs.write_file(view, packs._plan(view, shaders) if ios else [(0, view.size)], destination)
