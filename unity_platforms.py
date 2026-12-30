"""Make one modding file work in the Android and in the iOS game.

A costume, face, prop, timeline or dance is the same file for both games with another target
platform number. The other version is a copy with that number, in which only a texture the
other game cannot read is stored again, uncompressed and with all its mip levels. Nothing is
scaled or compressed twice. An original of the other game is needed only for a Shader object.

    platform_of(data)                 "android", "ios" or None (no target, PC build, no bundle)
    check(data, target)               what fit would do, without packing anything
    fit(data, target)                 (data, notes); the same object when nothing has to change
    both(data)                        ({"android": data, "ios": data}, notes)
    compare(a, b), same_costume(a, b) what differs between two files, textures included
    complete_zip(data)                (Mod ZIP for both games, notes); addon_zip reads its settings
    convert_stored(pack, target file, target)   an installed pack, as it lies on the server
    originals(root)                   finds the game's own file for a face with its own shader
    sentence(notes, language)         what the user reads; games(notes) where the result works

`data` is a file as authors ship it or a pack as the server stores it. A file no game can load
and a version that cannot be made raise CannotFit, whose `note` goes into sentence() as well.
With a `reason` in REFUSED nothing should be written; those in ONLY say what works in one game.
Notes are plain dictionaries: {"kind": ..., "A": "android", ...}.

Python's standard library is enough for everything an ordinary costume needs. DXT and BC
textures need Pillow or texture2ddecoder, a Shader that has to be translated needs UnityPy.
None of this has been seen in a running game yet.
"""
import ast
from collections import Counter
import errno
import hashlib
import importlib.util
import io
from operator import sub
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import warnings
import zipfile
import zlib

import addon_zip
import sifac_ios_pack as packs

NUMBERS = {"android": packs.ANDROID, "ios": packs.IOS}
NAMES = {number: name for name, number in NUMBERS.items()}
# TextureFormat values for which the GL iOS 3.12.0 client names a Metal pixel format, from the switch
# at file offset 0xc2c260 of its executable. DXT and BC formats get none. 65 (crunched ETC2) is
# not in it, but most textures of the stock iOS packs have it.
METAL_FORMATS = {*range(1, 10), *range(13, 23), *range(30, 35), *range(41, 60), 62, 63, 65}
# Android reads the same without PVRTC, and crunched ETC. Whether the iOS game really draws ETC (34),
# the drop shadow of every Android costume, needs a look at a device. If not, taking 34 out of the
# iOS set is enough: the shadow is then stored uncompressed there too.
READS = {"android": METAL_FORMATS - {30, 31, 32, 33} | {64}, "ios": METAL_FORMATS}
FORMATS = {10: "DXT1", 12: "DXT5", 24: "BC6H", 25: "BC7", 26: "BC4", 27: "BC5", 28: "DXT1 Crunched", 29: "DXT5 Crunched",
           30: "PVRTC", 31: "PVRTC", 32: "PVRTC", 33: "PVRTC", 34: "ETC", 64: "ETC Crunched"}
PROGRAMS = {"android": {9, 18}, "ios": {packs.METAL}}  # GLES 3 and Vulkan, Metal
RGBA32 = 4
TEXTURES = {28, 89, 117, 187, 188}  # Texture2D, Cubemap, Texture3D, Texture2DArray, CubemapArray
BUNDLE = 142  # the AssetBundle object: only names, which a private face changes
ROLES = ("costume_file", "rina_unmask_costume_file", "costume_facedynamic_file")
# What an add-on can set, as the costume installer presets it. A text may use these names.
DEFAULTS = {**dict.fromkeys(("costume_name_en", "costume_name_ko", "costume_name_zh", "costume_name_ja", "costume_description", "thumbnail_file",
                             *ROLES, *(role + "_ios" for role in ROLES)), ""),
            **dict.fromkeys(("chara_id", "chara_id_append", "id_costume", "id_trade_product"))}
# Far more than a costume needs. A small damaged or hostile file must not fill the memory of a phone.
MAX_FILES, MAX_BYTES, MAX_MODEL, MAX_PIXELS = 65535, 1 << 30, 1 << 28, 1 << 24
DAMAGED = (ValueError, IndexError, KeyError, TypeError, AttributeError, struct.error, EOFError, OverflowError, MemoryError, RecursionError)


class CannotFit(ValueError):
    """The file cannot be used, or not be made for the other game. `note` says why."""

    def __init__(self, reason, **values):
        self.reason, self.note = reason, {"kind": reason, **values}
        super().__init__(text(reason, "en", **values))


def other(platform):
    return "ios" if platform == "android" else "android"


def _bytes(data):
    return Path(data).read_bytes() if isinstance(data, (str, os.PathLike)) else data


def _bundle(source):
    bundle = packs.Bundle(source)
    packs.need(bundle.size <= MAX_MODEL, "Too much data for a model")
    return bundle


def _open(data):
    return _bundle(packs.Source(io.BytesIO(data)))


def _version(data):
    """The Unity version a bundle names, for the sentence about files no game can load."""
    try:
        head = packs.Source(io.BytesIO(data)).read(0, 128)
        return head[12:].split(b"\0")[1].decode("ascii")[:20] if head.startswith(packs.MARK) else ""
    except DAMAGED:
        return ""


def _damaged(data, error):
    if isinstance(error, CannotFit):
        return error
    return CannotFit("unusable", version=_version(data))


def _errors():
    """What damaged data can raise. The packages load only when a file needs them."""
    import lzma
    block = sys.modules.get("lz4.block")
    return (*DAMAGED, lzma.LZMAError, *([block.LZ4BlockError] if block else []))


def platform_of(data):
    """The game a file was made for, from its header and never from its name. Reads the header only."""
    with open(data, "rb") if isinstance(data, (str, os.PathLike)) else io.BytesIO(data) as stream:
        try:
            bundle = _bundle(packs.Source(stream))
            offset, *_ = [node[0] for node in bundle.nodes if not node[3].endswith((".resS", ".resource"))]
            head = bundle.peek(offset, 128)
            packs.need(struct.unpack_from(">I", head, 8)[0] == 17 and head[16] == 0, "Unexpected serialized file")
            return NAMES.get(struct.unpack_from("<i", head, head.index(b"\0", 20) + 1)[0])
        except _errors():
            return None


# Pictures

def _string(body, field):
    start, end, _ = field[2]["Array"]
    return body[start + 4:end].decode("utf-8", "replace")


class Texture:
    def __init__(self, file, path):
        self.bundle, (self.body, self.fields) = file.bundle, file.fields(path)
        self.kind, value = file.kind(path), {name: field[2] for name, field in self.fields.items()}
        self.name = _string(self.body, self.fields["m_Name"])
        self.format = value["m_TextureFormat" if "m_TextureFormat" in value else "m_Format"]
        self.width, self.height, self.mips = value["m_Width"], value["m_Height"], value["m_MipCount"]
        self.images = value.get("m_ImageCount") or value.get("m_Depth") or 1

    def look(self):
        """Every field that counts for the picture, so not how its pixels are stored."""
        return {name: self.body[start:end] for name, (start, end, _) in self.fields.items() if name not in STORED}

    def length(self):
        """Bytes of pixels, without reading them."""
        start, end, _ = self.fields["image data"]
        if "m_StreamData" in self.fields and self.fields["m_StreamData"][2]["size"][2]:
            return _place(self.bundle, self.body, self.fields["m_StreamData"])[1]
        return end - start - 4

    def storable(self):
        """Whether this device can store the pixels uncompressed, all of them. Nothing is decoded."""
        if self.kind not in (28, 89, 187) or not _readable(self.format) or not 0 < self.mips < 16 or not 0 < self.width * self.height <= MAX_PIXELS:
            return False
        if self.format in PVRTC and (self.width & self.width - 1 or self.height & self.height - 1):
            return False
        try:
            step, rest = divmod(self.length(), self.images)
        except ValueError:
            return False  # they lie outside the file
        return not rest and step >= sum(_size(self.format, max(1, self.width >> mip), max(1, self.height >> mip)) for mip in range(self.mips))

    def data(self):
        start, end, _ = self.fields["image data"]
        if "m_StreamData" in self.fields:
            stream = self.fields["m_StreamData"]
            if stream[2]["size"][2]:
                return _stream(self.bundle, self.body, stream)
        return self.body[start + 4:end]

    def facts(self):
        return self.format, self.width, self.height, self.mips, self.images

    def stored(self, form, data):
        """The object with these pixels inside it."""
        packs.need(self.kind in (28, 89, 187) and data and not len(data) % self.images, "Unexpected texture " + self.name)
        edits = {"image data": struct.pack("<I", len(data)) + data + bytes(-len(data) % 4)}
        if "m_TextureFormat" in self.fields:
            edits["m_TextureFormat"], edits["m_CompleteImageSize"] = struct.pack("<i", form), struct.pack("<i", len(data) // self.images)
        else:
            edits["m_Format"], edits["m_DataSize"] = struct.pack("<i", form), struct.pack("<I", len(data))
        if "m_StreamData" in self.fields:
            edits["m_StreamData"] = bytes(12)
        out, at = [], 0
        for name, new in sorted(edits.items(), key=lambda item: self.fields[item[0]][0]):
            start, end, _ = self.fields[name]
            out += [self.body[at:start], new]
            at = end + (-end % 4 if name in ("image data", "m_StreamData") else 0)
        return b"".join(out + [self.body[at:]])

    def pixels(self):
        """Every mip level as RGBA, each decoded from the stored one."""
        data, out = self.data(), []
        packs.need(data and not len(data) % self.images, "Missing pixels")
        step = len(data) // self.images
        for image in range(self.images):
            at = image * step
            for mip in range(self.mips):
                width, height = max(1, self.width >> mip), max(1, self.height >> mip)
                size = _size(self.format, width, height)
                packs.need(at + size <= (image + 1) * step, "Truncated pixels")
                out.append(_decode(self.format, data[at:at + size], width, height))
                at += size
        return b"".join(out)


def _place(bundle, body, field):
    """(offset in the bundle, size) of what an object keeps in a resource stream."""
    values = field[2]
    leaf = PurePosixPath(_string(body, values["path"])).name
    offset, size = next(((node[0], node[1]) for node in bundle.nodes if node[3] == leaf), (0, 0))
    packs.need(values["offset"][2] + values["size"][2] <= size, "Pixels outside " + leaf)
    return offset + values["offset"][2], values["size"][2]


def _stream(bundle, body, field):
    return bundle.read(*_place(bundle, body, field))


# (width, height, bytes) of the blocks of a format. One pixel is a block of the uncompressed ones.
BLOCKS = {3: (1, 1, 3), 4: (1, 1, 4), 5: (1, 1, 4), 14: (1, 1, 4), **dict.fromkeys((10, 26, 34, 45, 46), (4, 4, 8)),
          **dict.fromkeys((12, 24, 25, 27, 47), (4, 4, 16)), **{48 + i: (side, side, 16) for i, side in enumerate((4, 5, 6, 8, 10, 12) * 2)}}
PVRTC = {30, 31, 32, 33}


def _size(form, width, height):
    """Bytes of one picture, 0 when nobody can say (crunched formats)."""
    if form in (32, 33):
        return max(8, width) * max(8, height) // 2
    if form in (30, 31):
        return max(16, width) * max(8, height) // 4
    wide, high, size = BLOCKS.get(form, (1, 1, 0))
    return -(-width // wide) * -(-height // high) * size


def _colours(word):
    """The two colours of a PVRTC block: 5 bits for red, green and blue, 4 for alpha."""
    if word & 0x8000:
        first = word >> 10 & 31, word >> 5 & 31, word & 30 | word >> 4 & 1, 15
    else:
        red, green, blue = word >> 8 & 15, word >> 4 & 15, word >> 1 & 7
        first = red << 1 | red >> 3, green << 1 | green >> 3, blue << 2 | blue >> 1, word >> 11 & 14
    word >>= 16
    if word & 0x8000:
        second = word >> 10 & 31, word >> 5 & 31, word & 31, 15
    else:
        red, green, blue = word >> 8 & 15, word >> 4 & 15, word & 15
        second = red << 1 | red >> 3, green << 1 | green >> 3, blue << 1 | blue >> 3, word >> 11 & 14
    return first, second


def pvrtc(data, width, height, opaque):
    """PVRTC with 4 bits per pixel as RGBA. Every pixel blends the colours of four blocks."""
    wide, high = max(8, width), max(8, height)
    across, down = wide // 4, high // 4
    shared = min(across, down).bit_length() - 1
    packs.need(not wide & wide - 1 and not high & high - 1, "PVRTC sizes are powers of two")

    def place(x, y):
        # Morton order as far as both sides go, y first.
        at = 0
        for bit in range(shared):
            at |= (y >> bit & 1) << 2 * bit | (x >> bit & 1) << 2 * bit + 1
        return at | (x >> shared | y >> shared) << 2 * shared
    blocks = [struct.unpack_from("<II", data, 8 * place(x, y)) for y in range(down) for x in range(across)]
    colours = [_colours(word) for _, word in blocks]
    # A blend counts 16 parts. These are the hardware's steps back to 8 bits.
    colour, alpha = [(v >> 1) + (v >> 6) for v in range(31 * 16 + 1)], [v + (v >> 4) for v in range(15 * 16 + 1)]
    out = bytearray(4 * wide * high)
    for y in range(down):
        for x in range(across):
            right, below = (x + 1) % across, (y + 1) % down
            corners = [colours[y * across + x], colours[y * across + right], colours[below * across + x], colours[below * across + right]]
            blends = []
            for which in (0, 1):
                for channel in range(4):
                    a, b, c, d = (corner[which][channel] for corner in corners)
                    steps, values = alpha if channel == 3 else colour, []
                    for j in range(4):
                        near, far = a * (4 - j) + c * j, b * (4 - j) + d * j
                        values += [steps[near * 4], steps[near * 3 + far], steps[near * 2 + far * 2], steps[near + far * 3]]
                    blends.append(values)
            for j in range(4):
                row = (4 * y + 2 + j) % high
                for i in range(4):
                    column = (4 * x + 2 + i) % wide
                    bits, word = blocks[row // 4 * across + column // 4]
                    code = bits >> 2 * (4 * (row & 3) + (column & 3)) & 3
                    weight = (0, 4, 4, 8)[code] if word & 1 else (0, 3, 5, 8)[code]
                    at, n = 4 * (row * wide + column), 4 * j + i
                    for channel in range(4):
                        out[at + channel] = blends[channel][n] * (8 - weight) + blends[channel + 4][n] * weight >> 3
                    if opaque:
                        out[at + 3] = 255
                    elif word & 1 and code == 2:
                        out[at + 3] = 0
    return _cut(out, wide, high, width, height)


ETC_STEPS = ((2, 8), (5, 17), (9, 29), (13, 42), (18, 60), (24, 80), (33, 106), (47, 183))


def etc1(data, width, height):
    """ETC1 as RGBA."""
    across, down = (width + 3) // 4, (height + 3) // 4
    out = bytearray(64 * across * down)
    for block in range(across * down):
        head, bits = struct.unpack_from(">II", data, 8 * block)
        base = []
        for shift in (24, 16, 8):
            value = head >> shift & 255
            if head & 2:
                first = value >> 3
                second = first + (value & 3) - (value & 4)
                base.append((first << 3 | first >> 2, (second << 3 | second >> 2) & 255))
            else:
                base.append(((value >> 4) * 17, (value & 15) * 17))
        for x in range(4):
            for y in range(4):
                half, bit = (y if head & 1 else x) >> 1, 4 * x + y
                step = ETC_STEPS[head >> (2 if half else 5) & 7][bits >> bit & 1]
                if bits >> 16 + bit & 1:
                    step = -step
                at = 4 * ((block // across * 4 + y) * 4 * across + block % across * 4 + x)
                out[at:at + 4] = bytes([min(255, max(0, part[half] + step)) for part in base] + [255])
    return _cut(out, 4 * across, 4 * down, width, height)


def _cut(pixels, wide, high, width, height):
    """The smallest mip levels fill only a part of their blocks."""
    if (wide, high) == (width, height):
        return bytes(pixels)
    return b"".join(pixels[4 * wide * row:4 * (wide * row + width)] for row in range(height))


def _have(module):
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _pillow():
    try:
        from PIL import Image
        return Image
    except ImportError:
        return None  # not there, or not for this Python


BC = {10: 1, 12: 3, 25: 7, 26: 4, 27: 5}


def _readable(form):
    """Whether a texture the target game cannot read can be stored uncompressed on this device."""
    return form in (32, 33, 34) or form in BC and (_pillow() or _child_possible()) or form in (30, 31) and _child_possible()


def _decode(form, data, width, height):
    if form in (32, 33):
        return pvrtc(data, width, height, form == 32)
    if form == 34:
        return etc1(data, width, height)
    Image = _pillow() if form in BC else None
    if Image:
        # Unity's DXT1 has no alpha, and BC4 holds red only.
        image = Image.frombytes({26: "L", 27: "RGB"}.get(form, "RGBA"), (width, height), data, "bcn", BC[form])
        if form == 26:
            image = Image.merge("RGB", (image, *[Image.new("L", image.size)] * 2))
        return (image.convert("RGB") if form == 10 else image).convert("RGBA").tobytes()
    result = _child(form, data, width, height)
    packs.need(result, "No decoder for texture format " + str(form))
    return result


# texture2ddecoder is native code that some phones cannot run, so it never enters this process.
CHILD = """import sys, texture2ddecoder as t
form, w, h = map(int, sys.argv[1:4])
data = sys.stdin.buffer.read()
if form in (30, 31): out = t.decode_pvrtc(data, w, h, True)
elif 48 <= form < 60: out = t.decode_astc(data, w, h, *[(4, 5, 6, 8, 10, 12)[(form - 48) % 6]] * 2)
elif form in (64, 65): out = (t.decode_etc1 if form == 64 else t.decode_etc2a8)(t.unpack_unity_crunch(data), w, h)
else: out = {10: t.decode_bc1, 12: t.decode_bc3, 25: t.decode_bc7, 26: t.decode_bc4, 27: t.decode_bc5, 45: t.decode_etc2, 47: t.decode_etc2a8}[form](data, w, h)
out = bytearray(out)
out[0::4], out[2::4] = out[2::4], out[0::4]
if form in (10, 30): out[3::4] = b"\\xff" * (w * h)
sys.stdout.buffer.write(out)
"""


def _four_colours(data):
    """DXT5 always has four colours. The library takes a block whose first one is not the larger for DXT1's other kind."""
    out = bytearray(data)
    for at in range(8, len(out) - 7, 16):
        first, second, codes = struct.unpack_from("<HHI", out, at)
        if first <= second:
            struct.pack_into("<HHI", out, at, second, first, codes ^ 0x55555555 if first < second else 0)
    return bytes(out)


def _child_possible():
    return bool(sys.executable) and Path(sys.executable).name.startswith("python") and _have("texture2ddecoder")


def _child(form, data, width, height):
    if not _child_possible():
        return None
    wide, high = (max(16, width), max(8, height)) if form in (30, 31) else (width, height)
    if form == 12:
        data = _four_colours(data)
    try:
        done = subprocess.run([sys.executable, "-c", CHILD, str(form), str(wide), str(high)], input=data, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode or len(done.stdout) != 4 * wide * high:
        return None
    return _cut(done.stdout, wide, high, width, height)


class _Picture:
    """What the app's own decoder wants to know about one texture."""
    m_ImageCount, m_TextureDimension, m_StreamData, object_reader = 1, 2, None, None

    def __init__(self, form, data, width, height):
        self.m_TextureFormat, self.image_data, self.m_Width, self.m_Height = form, data, width, height

    def get_image_data(self):
        return self.image_data


def _first(texture, data):
    """The largest mip level as RGBA, or None when nothing here can decode it."""
    form, width, height = texture.format, texture.width, texture.height
    size = _size(form, width, height)
    packs.need(0 < width * height <= MAX_PIXELS and size <= len(data), "Truncated pixels")
    if form in PLAIN:
        step = BLOCKS[form][2]
        order = {3: (0, 1, 2), 4: (0, 1, 2, 3), 5: (1, 2, 3, 0), 14: (2, 1, 0, 3)}[form]
        out = bytearray(b"\xff") * (4 * width * height)
        for channel, source in enumerate(order):
            out[channel::4] = data[source:size:step]
        return bytes(out)
    if form in (32, 33, 34):
        return _decode(form, data[:size], width, height)
    if data.startswith(ONE_COLOUR) and 48 <= form < 60 and data[:size] == data[:16] * (size // 16):
        return bytes(value // 257 for value in struct.unpack_from("<4H", data, 8)) * (width * height)
    try:
        from webtools.core import decode
        from PIL import Image
        with decode._android_image(_Picture(form, data, width, height), time.monotonic() + 30, stage=True) as image:
            return image.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
    except (ImportError, OSError, ValueError, AttributeError, subprocess.SubprocessError):
        pass
    return _child(form, data[:size or None], width, height)


PLAIN = {3, 4, 5, 14}  # 8 bits for every colour
ONE_COLOUR = b"\xfc\xfd" + b"\xff" * 6  # an ASTC block without a picture, which some stock rim maps are
# Fields that say how a map is stored. The fallback is for devices that cannot read the format.
STORED = {"m_TextureFormat", "m_Format", "m_CompleteImageSize", "m_DataSize", "m_StreamData", "image data", "m_DownscaleFallback"}
# The formats of maps that the two games compress in different ways, from 172 stock pairs: rim maps, drop
# shadows, stage maps. Body and head maps have the same bytes in both games.
USUAL = {frozenset(pair) for pair in ((34, 32), (34, 33), (65, 56), (65, 32), (65, 33), (47, 32), (47, 33), (47, 65))}
# Two compressions of one picture. Over 130 rim maps of 60 stock costumes the mean difference was at
# most 9.5 of 255, and the mean of any of 16 x 16 tiles moved by at most 11.3.
MEAN, TILE = 14, 18
# The maps of a costume that have the same bytes in both games, in all of these 60.
SHARED = re.compile(r"_(body|head)$")


def _alike(x, y, width, height):
    """Whether two pictures can be two compressions of one."""
    if sum(map(abs, map(sub, x, y))) > MEAN * len(x):
        return False
    row, wide, high = 4 * width, max(1, width // 16), max(1, height // 16)
    for top in range(0, height, high):
        for left in range(0, width, wide):
            for channel in range(4):
                total = count = 0
                for line in range(top * row, min(top + high, height) * row, row):
                    part = slice(line + 4 * left + channel, line + min(4 * (left + wide), row), 4)
                    total += sum(x[part]) - sum(y[part])
                    count += len(x[part])
                if abs(total) > TILE * count:
                    return False
    return True


def _shrunk(pixels, width, height, wide, high):
    """Half the width or height, until both are the wanted ones."""
    while width > wide:
        out = bytearray(len(pixels) // 2)
        for channel in range(4):
            out[channel::4] = bytes(a + b >> 1 for a, b in zip(pixels[channel::8], pixels[channel + 4::8]))
        pixels, width = bytes(out), width // 2
    while height > high:
        row = 4 * width
        pixels = b"".join(bytes(a + b >> 1 for a, b in zip(pixels[at:at + row], pixels[at + row:at + 2 * row])) for at in range(0, len(pixels), 2 * row))
        height //= 2
    return pixels


def _square(a, b):
    """Whether `a` is the square version that PVRTC needs of a map with another shape, or was made from it."""
    return a.format in PVRTC | PLAIN and a.width == a.height == max(b.width, b.height) and all(side and not side & side - 1 for side in (b.width, b.height))


def _same_map(a, b):
    """True, False, or None when nobody can say here whether two textures show the same.

    Only the usual formats of the two games may differ as two compressions do. With any other pair one
    side was stored again by a tool, without loss, so a visible difference is an edit.
    """
    one, two = a.look(), b.look()
    usual = frozenset((a.format, b.format)) in USUAL
    if _square(a, b) or _square(b, a):
        for name in ("m_Width", "m_Height"):
            one.pop(name), two.pop(name)
    if one != two or a.images != b.images:
        return False
    first, second = a.data(), b.data()
    if a.format == b.format and (first == second or a.format not in PLAIN):
        return first == second
    result, wide, high = True, min(a.width, b.width), min(a.height, b.height)
    for image in range(a.images):
        pictures = []
        for texture, data in ((a, first), (b, second)):
            size = len(data) // a.images
            picture = _first(texture, data[image * size:][:size])
            if picture is None:
                return None
            pictures.append(_shrunk(picture, texture.width, texture.height, wide, high))
        # Two decoders of one format can round differently.
        if pictures[0] == pictures[1] or not usual and max(map(abs, map(sub, *pictures))) <= 2:
            continue
        if not _alike(*pictures, wide, high) or not usual and SHARED.search(a.name):
            return False
        result = result if usual else None
    return result


# One file

def _shader(file, path):
    body, fields = file.fields(path)
    start, end, _ = fields["platforms"][2]["Array"]
    return _string(body, fields["m_ParsedForm"][2]["m_Name"]), set(struct.unpack_from(f"<{(end - start) // 4 - 1}I", body, start + 4))


def _translated(file, path, name, target):
    """The Shader object with programs for the iOS game, made from the Android ones."""
    note = dict(name=name, A=other(target), B=target)
    if target != "ios":
        raise CannotFit("shader", **note)
    try:
        import sifac_metal_shaders
        import UnityPy  # noqa: F401
    except ImportError as error:
        raise CannotFit("unread", **note) from error
    try:
        return file.write(path, sifac_metal_shaders.convert(file.tree(path)))
    except (ValueError, KeyError) as error:
        raise CannotFit("shader", **note) from error


def _changes(bundle, target, before, native, make):
    """New object bodies for every serialized file, and notes. `make` is off for a mere check."""
    result, notes, unfit = [], [], {}
    files = list(bundle.files())
    pairs = [list(x.files()) if x else [] for x in (before, native)]
    pairs = [x if len(x) == len(files) else [None] * len(files) for x in pairs]
    for file, old, own in zip(files, *pairs):
        bodies = {}
        result.append((file, bodies))
        if not file.has_trees and any(file.kind(path) in (*TEXTURES, packs.SHADER) for path in file.objects):
            # Without type trees nobody can say what is inside. Its own game may still load it.
            if file.platform != NUMBERS[target]:
                raise CannotFit("unread", name=file.name, A=other(target), B=target)
            continue
        for path in file.objects:
            kind = file.kind(path)
            if kind in TEXTURES:
                texture = Texture(file, path)
                if old and own and path in old.objects and path in own.objects:
                    # A map the edit did not touch: the other game has its own copy of it.
                    a, b = Texture(old, path), Texture(own, path)
                    if (b.format in READS[target] and (texture.facts(), texture.look()) == (a.facts(), a.look()) and texture.data() == a.data()
                            and (b.facts() != a.facts() or b.data() != a.data()) and _same_map(a, b)):
                        bodies[path] = b.stored(b.format, b.data()) if make else b""
                        continue
                if texture.format in READS[target]:
                    continue
                values = dict(name=texture.name, format=FORMATS.get(texture.format, str(texture.format)), A=other(target), B=target)
                if not texture.storable():
                    unknown = all(texture.format not in formats for formats in READS.values())
                    unfit.setdefault("format_both" if unknown else "format", []).append(values)
                    continue
                notes.append({"kind": "stored", "game": target, **values})
                if make:
                    try:
                        bodies[path] = texture.stored(RGBA32, texture.pixels())
                    except DAMAGED as error:
                        raise CannotFit("unread", name=texture.name, A=other(target), B=target) from error
            elif kind == packs.SHADER:
                name, programs = _shader(file, path)
                if programs & PROGRAMS[target]:
                    continue
                if own and path in own.objects and own.kind(path) == kind:
                    label, programs = _shader(own, path)
                    if label == name and programs & PROGRAMS[target]:
                        bodies[path] = own.body(path)
                        continue
                bodies[path] = _translated(file, path, name, target)
    for reason, found in unfit.items():
        # Every map at once, so that nobody has to try again for each of them.
        names, formats = (list(dict.fromkeys(values[key] for values in found)) for key in ("name", "format"))
        raise CannotFit(reason, name=names if len(names) > 1 else names[0], format=", ".join(formats), A=other(target), B=target)
    return result, notes


def _digests(bundle):
    """Every object and resource stream of a bundle by its place."""
    found, files = {}, set()
    for file in bundle.files():
        files.add(file.index)
        for path in file.objects:
            found[file.index, path] = file.kind(path), hashlib.sha1(file.body(path)).digest()
        found[file.index] = file.unity, tuple(file.externals), file.platform
    for index, (offset, size, *_) in enumerate(bundle.nodes):
        if index not in files:
            found[index] = hashlib.sha1(bundle.read(offset, size)).digest()
    return found


def _work(bundle, target, before, native):
    """The pieces of the new file (None when nothing changes), its expected content and the notes."""
    changes, notes = _changes(bundle, target, before, native, True)
    number, edits, grown = NUMBERS[target], [], {}
    for file, bodies in changes:
        if bodies or file.platform != number:
            more, size = packs.file_edits(file, bodies, number)
            edits += more
            if size:
                grown[file.index] = size
    if not edits:
        return None, None, notes
    expected = _digests(bundle)
    for file, bodies in changes:
        expected[file.index] = file.unity, tuple(file.externals), number
        for path, body in bodies.items():
            expected[file.index, path] = file.kind(path), hashlib.sha1(body).digest()
    parts = packs.rebuild(bundle, edits, grown, fast=True)
    bundle.cached = None, b""
    return parts, expected, notes


def _others(before, native):
    return [_open(_bytes(x)) if x is not None else None for x in (before, native)]


def fit(data, target, *, before=None, native=None):
    """The file for one game: (data, notes). It is the same object when nothing has to change.

    With `native`, the other game's own version of the file, a Shader comes from there. With
    `before` as well, the version of `data` before it was edited, a map the edit did not touch
    is the one of `native`, as long as both show the same picture.
    """
    data = _bytes(data)
    try:
        bundle = _open(data)
        parts, expected, notes = _work(bundle, target, *_others(before, native))
        if parts is None:
            return data, notes
        result = b"".join(bundle.source.read(*part) if isinstance(part, tuple) else part for part in parts)
        # Objects of a damaged file can lie on top of each other, so nothing is returned unread.
        packs.need(_digests(_open(result)) == expected, "The new file is not the expected one")
    except _errors() as error:
        raise _damaged(data, error) from error
    return bytes(packs.crypt(result)) if bundle.source.encrypted else result, notes


def check(data, target):
    """The notes of fit, or its CannotFit, from the formats, sizes and shaders alone."""
    data = _bytes(data)
    try:
        return _changes(_open(data), target, None, None, False)[1]
    except _errors() as error:
        raise _damaged(data, error) from error


def working(data):
    """Notes for a file that stays as it is: does every game get its version later?"""
    data = _bytes(data)
    own = platform_of(data)
    for target in ([own, other(own)] if own else NUMBERS):
        try:
            check(data, target)
        except CannotFit as error:
            if error.reason == "unusable":
                raise
            return [error.note]
    return [{"kind": "working"}]


def convert_stored(pack, destination, target, *, native=None):
    """An installed pack for the other game. Returns (sha256, size, notes).

    The destination appears only when it is complete.
    """
    destination = Path(destination)
    # A name of its own, because the same pack can be made twice at the same time.
    handle, draft = tempfile.mkstemp(prefix=".", suffix=".new", dir=destination.parent)
    os.close(handle)
    draft = Path(draft)
    with open(pack, "rb") as stream:
        source = packs.Source(stream)
        try:
            bundle = _bundle(source)
            parts, expected, notes = _work(bundle, target, *_others(None, native))
            found, size = packs.write_file(source, parts or [(0, source.size)], draft)
            if expected:
                with open(draft, "rb") as result:
                    packs.need(_digests(packs.Bundle(packs.Source(result))) == expected, "The new pack is not the expected one")
            os.replace(draft, destination)
        except _errors() as error:
            raise _damaged(source.read(0, 128), error) from error
        finally:
            draft.unlink(missing_ok=True)
    return found, size, notes


def both(data, *, original=None, make=None):
    """Both versions of one file: ({"android": data, "ios": data}, notes).

    The user's own version stays the same object unless its own game cannot read it. A version
    that cannot be made is missing, and a note says why. `original` comes from originals().
    `make` (data, target) takes the place of fit, for callers that keep what they made.
    """
    data = _bytes(data)
    own, result, notes = platform_of(data), {}, []
    for target in ([own, other(own)] if own else NUMBERS):
        try:
            result[target], more = make(data, target) if make else _with_original(data, target, original)
            notes += [note | {"own": target == own} for note in more]
        except CannotFit as error:
            if not result and (error.reason not in ONLY or not own and target == "ios"):
                raise
            if target == own:
                result[own] = data
            notes.append(_why_not(error, target) | {"own": target == own})
    if len(result) == 2 and not any(note["kind"] in ONLY for note in notes):
        made = {"kind": "made", "A": own, "B": other(own)} if own else None
        if own and result[own] is not data:
            made["repaired"] = True
        notes = [{"kind": "finished"}, *([made] if own else []), *notes]
    return result, notes


def both_of(files, make=None):
    """The files of one thing, {name: data}, for both games: ({game: {name: data}}, notes). A game for which one of them
    cannot be made is missing."""
    found = {name: both(data, make=make) for name, data in files.items()}
    names = [game for game in NUMBERS if all(game in versions for versions, _ in found.values())]
    notes = []
    for _, more in found.values():
        notes += [note for note in more if note not in notes]
    if len(names) < 2:
        notes = [note for note in notes if note["kind"] not in ("finished", "made")]
        if not names:  # one works in the Android game only, and another one in the iOS game
            note = next(note for note in notes if note["kind"] in ONLY)
            raise CannotFit(note["kind"], **{key: value for key, value in note.items() if key not in ("kind", "own")})
    return {game: {name: versions[game] for name, (versions, _) in found.items()} for game in names}, notes


def _why_not(error, target):
    """The note for a version that could not be made, while the one it was made from is fine."""
    return error.note if error.reason in ONLY else {"kind": "unmade", "A": other(target), "B": target}


def _with_original(data, target, original, native=None):
    """fit, with a Shader from the other version at hand or else from the game's own file."""
    if native is not None:
        try:
            return fit(data, target, native=native)
        except CannotFit:
            pass  # it can be the other version that is damaged
    try:
        return fit(data, target)
    except CannotFit as error:
        if error.reason not in ("shader", "unread") or original is None:
            raise
        problem = error
    try:
        found = original(data, target)
        if not found:
            raise problem
        return fit(data, target, native=found)
    except CannotFit as error:
        raise error if error.reason in ONLY else problem  # a damaged original is as good as none
    except (OSError, sqlite3.Error) as error:
        raise CannotFit("original", name=problem.note["name"], A=other(target), B=target) from error


# Two files

GROUPS = {**dict.fromkeys((23, 33, 43, 137), "mesh"), **dict.fromkeys((1, 4), "bones"), 21: "materials", 114: "settings"}
ROUNDS = 16


def _content(file, path, loose=()):
    """(bytes, numbers of the `loose` objects they refer to), without what each game stores in its own way."""
    kind = file.kind(path)
    if file.has_trees and kind in TEXTURES:
        return Texture(file, path).name.encode(), []
    if file.has_trees and kind == packs.SHADER:
        return _shader(file, path)[0].encode(), []
    if file.has_trees and kind == 43:
        # Not the place in the resource stream, but what lies there.
        body, fields = file.fields(path)
        start, end, values = fields["m_StreamData"]
        stream = _stream(file.bundle, body, fields["m_StreamData"]) if values["size"][2] else b""
        return body[:start] + body[end + -end % 4:] + stream, []
    body = file.body(path)
    links = [(at, number) for at, place, number in file.links(path) if not place and number in loose] if loose and file.has_trees else []
    parts, last = [], 0
    for at, _ in links:
        parts, last = [*parts, body[last:at + 4]], at + 12
    return b"".join([*parts, body[last:]]), [number for _, number in links]


def _labels(file, loose):
    """number -> (label, content alone) of every object. No label contains the number of a `loose` one.

    It says what such an object holds and what it refers to, a few steps far. That is how the same
    object of two files is found when a tool gave it a random number in each.
    """
    own, links = {}, {}
    for path in file.objects:
        if file.kind(path) != BUNDLE:
            body, links[path] = _content(file, path, loose)
            own[path] = hashlib.sha1(b"%d " % file.kind(path) + body).digest()

    def named(path, labels):
        return hashlib.sha1(own[path] + b"".join(labels.get(number, b"?") for number in links[path])).digest()
    labels = {path: own[path] for path in own if path in loose}
    for _ in range(ROUNDS):
        labels = {path: named(path, labels) for path in labels}
    return {path: (labels.get(path) or named(path, labels), own[path]) for path in own}


def _pairs(x, y):
    """Objects of two files that belong together, and (file, object) of those that differ, textures aside."""
    here, there = ({path: file.kind(path) for path in file.objects if file.kind(path) != BUNDLE} for file in (x, y))
    same = [path for path, kind in here.items() if there.get(path) == kind]
    if len(same) == len(here) == len(there):
        return [(path, path) for path in same], [
            (x, path) for path in same if here[path] not in TEXTURES and x.body(path) != y.body(path) and _content(x, path) != _content(y, path)]
    one, two = (_labels(file, file.objects.keys() - set(same)) for file in (x, y))
    pairs, waiting = [(path, path) for path in same], {}
    differ = [(x, path) for path in same if here[path] not in TEXTURES and one[path] != two[path]]
    for path in sorted(there.keys() - set(same)):
        waiting.setdefault(two[path][0], []).append(path)
    for path in sorted(here.keys() - set(same)):
        found = waiting.get(one[path][0])
        if not found:
            differ.append((x, path))
            continue
        partner = found[0]
        if len(found) > 1 and here[path] in TEXTURES:
            partner = next((other for other in found if _same_map(Texture(x, path), Texture(y, other))), partner)
        found.remove(partner)
        pairs.append((path, partner))
    differ += [(y, path) for found in waiting.values() for path in found]
    # Objects also differ because they refer to one that does. Name the ones that hold something else, if there are any.
    counts = Counter()
    for file, path in differ:
        counts[(one if file is x else two)[path][1]] += 1 if file is x else -1
        if path in here and there.get(path) == here[path]:
            counts[two[path][1]] -= 1
    return pairs, [(file, path) for file, path in differ if counts[(one if file is x else two)[path][1]]] or differ


def _outside(file, own):
    """The other bundles a file refers to: the shaders and the face. A face of its own is compared by itself."""
    return ["" if PurePosixPath(name).name.casefold() in own else name for name in file.externals]


def compare(a, b, *, faces=(None, None)):
    """What differs between two files as [{"name", "group", "sure"}], whatever game they are for.

    Textures of one format must have the same bytes. Where the games themselves compress a map in
    different ways (rim maps, drop shadow) the pictures may differ as two compressions do. "sure" is
    False where nobody can say here: the pictures are close but not the same, or there is no decoder;
    "usual": True then marks a map the two games always store in different ways. `faces` are the private
    faces of the two files, whose names tools choose at random.
    """
    a, b = _bytes(a), _bytes(b)
    found, groups = [], set()
    try:
        first, second = list(_open(a).files()), list(_open(b).files())
        own = [{file.name.casefold() for file in _open(_bytes(face)).files()} if face is not None else () for face in faces]
        if len(first) != len(second):
            groups.add("other")
        for x, y in zip(first, second):
            if _outside(x, own[0]) != _outside(y, own[1]):
                groups.add("links")
            pairs, differ = _pairs(x, y)
            for file, path in differ:
                if file.kind(path) in TEXTURES and file.has_trees:
                    found.append(dict(name=Texture(file, path).name, group="texture", sure=True))
                else:
                    groups.add(GROUPS.get(file.kind(path), "other"))
            for path, partner in pairs:
                if x.kind(path) not in TEXTURES:
                    continue
                if not (x.has_trees and y.has_trees):
                    if x.body(path) != y.body(partner):
                        groups.add("other")
                    continue
                one, two = Texture(x, path), Texture(y, partner)
                try:
                    same = _same_map(one, two)
                except _errors():
                    same = one.body == two.body  # pixels that lie outside one of the files
                if not same:
                    found.append(dict(name=one.name, group="texture", sure=same is not None))
                    if same is None and frozenset((one.format, two.format)) in USUAL:
                        found[-1]["usual"] = True
    except _errors() as error:
        raise _damaged(a if platform_of(a) is None else b, error) from error
    found = [entry for at, entry in enumerate(found) if entry not in found[:at]]
    found.sort(key=lambda entry: (not entry["sure"], entry["name"]))
    return found + [dict(name=None, group=group, sure=True) for group in sorted(groups)]


def same_costume(a, b, *, faces=(None, None)):
    """Whether two files are the Android and the iOS version, or two copies, of one costume.

    None when nobody can say: a map was stored again by a tool and is close, or cannot be decoded here.
    An added Android version holds the drop shadow of iOS uncompressed, which is close to that of an
    author's Android file. So ask about an installed costume with both of its packs: one is the original.
    """
    entries = compare(a, b, faces=faces)
    if any(entry["sure"] for entry in entries):
        return False
    return True if all(entry.get("usual") for entry in entries) else None


# Mod ZIPs

def _set(text, name, value):
    """A settings text with one value replaced in its place, or added at the end."""
    mark = "\ufeff" if text.startswith("\ufeff") else ""
    data, found = text.removeprefix(mark).encode(), None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # "C:\\mods" is a text like any other
        tree = ast.parse(data.decode())
    for node in tree.body:
        if any(isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store) and x.id == name for x in ast.walk(node)):
            plain = isinstance(node, ast.Assign) and [getattr(target, "id", None) for target in node.targets] == [name]
            found = node.value if plain else None
    if found is None:
        line = "\r\n" if b"\r\n" in data else "\n"
        gap = "" if not data or data.endswith(b"\n") else line
        return mark + data.decode() + f"{gap}{name} = {value!r}{line}"
    starts = [0]
    for line in data.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    start, end = starts[found.lineno - 1] + found.col_offset, starts[found.end_lineno - 1] + found.end_col_offset
    return mark + (data[:start] + repr(value).encode() + data[end:]).decode()


def _hidden(name):
    """Files a Mac adds to a ZIP on its own."""
    path = name.split("/")
    return path[0] == "__MACOSX" or path[-1].startswith("._")


class _Texts:
    """The settings of an add-on, from all its .txt files in their order, as addon_zip reads them."""

    def __init__(self, archive, defaults):
        self.defaults, self.texts, problems, room = defaults, [], [], addon_zip.MAX_VALUES
        names, self.values = dict(defaults), dict(defaults)
        for info in archive.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".txt") or _hidden(info.filename):
                continue
            limit = min(addon_zip.MAX_TEXT, room)
            with archive.open(info) as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                problems.append((CannotFit("long", name=info.filename), False, addon_zip._sets(raw, ("costume_file", "costume_file_ios"))))
                continue
            room -= len(raw)
            found = None
            try:
                found = addon_zip.parse_settings(raw, info.filename, names)
                self.values |= found
            except addon_zip.AddonError as error:
                if addon_zip._sets(raw, defaults):
                    line = error.values.get("line")
                    problems.append((CannotFit("settings", name=info.filename, line=line) if line else CannotFit("encoding", name=info.filename),
                                     line and error.__cause__ is None, addon_zip._sets(raw, ("costume_file", "costume_file_ios"))))
            self.texts.append((info, "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", raw, found))
        self.costume = any(self.values[key] not in (None, "") for key in ("costume_file", "costume_file_ios"))
        for problem, code, model in problems:
            # The installers refuse a text with a line that would have been run, and one that hides the model.
            if code if self.costume else model:
                raise problem

    def _read(self, raws):
        names, values = dict(self.defaults), dict(self.defaults)
        for (info, _, _, found), raw in zip(self.texts, raws):
            try:
                values |= addon_zip.parse_settings(raw, info.filename, names)
            except addon_zip.AddonError:
                packs.need(found is None, "The settings could not be changed")
        return values

    def changed(self, fields):
        """entry -> its new text, after the role fields got their new values."""
        wanted = self.values | {key: value for key, value in fields.items() if value or self.values[key]}
        raws = [raw for _, _, raw, _ in self.texts]
        if wanted == self.values:
            return {}

        main = max(at for at, text in enumerate(self.texts) if any((text[3] or {}).get(key) for key in ("costume_file", "costume_file_ios")))
        try:
            for _ in range(2):
                # A value can be the name of another one, so the second round puts back what moved with it.
                values = self._read(raws)
                for key, value in wanted.items():
                    if values.get(key) != value and value == value:
                        at = max((at for at, text in enumerate(self.texts) if key in (text[3] or {})), default=main)
                        codec = self.texts[at][1]
                        raws[at] = addon_zip.on_big_stack(_set, raws[at].decode(codec), key, value).encode(codec)
            values = self._read(raws)
            packs.need(all(values[key] == value for key, value in fields.items() if value), "The settings could not be changed")
        except ValueError as error:  # no room for another line, for one
            raise CannotFit("settings", name=self.texts[main][0].filename, line=raws[main].count(b"\n") + 1) from error
        return {text[0]: raw for text, raw in zip(self.texts, raws) if raw != text[2]}


def _member_of(values):
    """The member of a costume as the installer finds it: the extension of the model counts first."""
    extension = str(values["costume_file"] or values["costume_file_ios"]).rpartition(".")[2]
    return addon_zip.whole(extension if extension.isdigit() else values["chara_id"])


def _entries(archive):
    """Name -> entry as an unpacked ZIP has them: of two entries with one name the last."""
    return {"/".join(part for part in info.filename.split("/") if part not in ("", ".", "..")): info for info in archive.infolist() if not info.is_dir()}


def _entry(entries, field, values):
    """The entry a field names, by the rules of the installers, or None when it names none."""
    name = values.get(field)
    if name in (None, ""):
        return None
    plain = name.removeprefix("./").removeprefix(addon_zip.OLD_FOLDER) if isinstance(name, str) else "\\"
    info = None if re.search(r"[\\\0]|^/|^[A-Za-z]:|(^|/)\.\.(/|$)", plain) else entries.get("/".join(part for part in plain.split("/") if part not in ("", ".")))
    if info is None:
        raise CannotFit("missing", field=field, name=str(name)[:200])
    return info


def _named(entries, field, values):
    try:
        return _entry(entries, field, values)
    except CannotFit:
        return None


def _model(archive, info):
    """(the plain model file of an entry, whether it was encrypted). Only what can be one is unpacked."""
    with archive.open(info) as stream:
        head = stream.read(len(packs.MARK))
    stored = head != packs.MARK and bytes(packs.crypt(head)) == packs.MARK
    if info.file_size > MAX_MODEL or head != packs.MARK and not stored:
        raise CannotFit("unusable", version="")
    data = archive.read(info)
    return (bytes(packs.crypt(data)), True) if stored else (data, False)


class _Entry(zipfile.ZipInfo):
    """An entry that keeps the bytes of its name. Windows stores Korean names in its own encoding and without
    a mark, and zipfile would store what it took them for."""
    __slots__ = ("raw",)

    def __init__(self, info):
        for name in zipfile.ZipInfo.__slots__:
            if hasattr(info, name):
                setattr(self, name, getattr(info, name))
        self.raw = None if info.flag_bits & 0x800 else info.orig_filename.encode("cp437")

    def _encodeFilenameFlags(self):
        return super()._encodeFilenameFlags() if self.raw is None else (self.raw, self.flag_bits & ~0x800)


def _free(name, target, taken):
    """A name beside the user's own. The extension stays, because it can be the member number."""
    path = PurePosixPath(name)
    stem, tail = path.stem, path.suffix
    if stem.startswith("v") and stem.rpartition("role")[2].isdigit() and "role" in stem:
        # A ZIP with a private face numbers its files.
        count, stem = 1, stem.rpartition("role")[0] + "role"
    else:
        count, stem = 0, stem + target
    while True:
        new = str(path.with_name(f"{stem}{count or ''}{tail}"))
        if new.casefold() not in taken:
            taken.add(new.casefold())
            return new
        count += 1


def complete_zip(data, *, make_from=None, original=None, defaults=None, room=None, _inside=0):
    """A Mod ZIP for both games: (data, notes). It is the same object when nothing is missing.

    Files are placed by their header, not by the field that names them. Two versions an author
    made stay as they are; what differs is named. `make_from` ("android" or "ios") then makes
    the other version anew from that one, where something differs. `original` comes from originals(). `defaults` are more
    names the settings may use, as the installer presets them. `room` is how many bytes added files
    may have; without enough of it the costume stays for one game, and a "space" note says so. ZIPs
    inside the ZIP are completed one by one, their notes carry "zip"; whoever installs them one by
    one saves memory by passing them one by one.
    """
    data = _bytes(data)
    packs.need(make_from in (None, *NUMBERS), "make_from is android or ios")
    import lzma
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            size = sum(info.file_size for info in infos)
            too_large = CannotFit("large", files=len(infos), size=_megabytes(size))
            if len(infos) > MAX_FILES or size > MAX_BYTES:
                raise too_large
            try:
                return _complete_zip(data, archive, make_from, original, {**DEFAULTS, **(defaults or {})}, room, _inside)
            except MemoryError as error:
                raise too_large from error
    except (zipfile.BadZipFile, zlib.error, lzma.LZMAError, RuntimeError, EOFError, OSError, struct.error) as error:
        raise CannotFit("zip") from error


def _complete_zip(data, archive, make_from, original, defaults, room, inside):
    entries, notes, replaced, added = _entries(archive), [], {}, []
    texts = _Texts(archive, defaults)
    if texts.costume:
        fields, replaced, added, notes = _complete(entries, archive, texts.values, make_from, original, room)
        replaced |= texts.changed(fields)
    for info in entries.values():
        if info.filename.lower().endswith(".zip") and inside < 2 and not _hidden(info.filename):
            try:
                if info.file_size > MAX_MODEL:
                    raise CannotFit("large", files=1, size=_megabytes(info.file_size))
                old = archive.read(info)
                new, more = complete_zip(old, make_from=make_from, original=original, defaults=defaults, room=room, _inside=inside + 1)
                if new is not old:
                    replaced[info] = new
            except CannotFit as error:
                more = [error.note]
            notes += [{"zip": info.filename} | note for note in more]
    if not replaced and not added:
        return data, notes
    out, kept = io.BytesIO(), set(entries.values())
    with zipfile.ZipFile(out, "w") as result:
        result.comment = archive.comment
        for info in archive.infolist():
            entry = _Entry(info)
            if info in replaced:
                result.writestr(entry, replaced[info])
            elif info in kept or info.is_dir() or info.filename.lower().endswith(".txt"):
                # Of two files with one name only the last is ever unpacked. Texts count all.
                with archive.open(info) as source, result.open(entry, "w") as target:
                    shutil.copyfileobj(source, target, packs.PIECE)
        for name, like, new in added:
            entry = zipfile.ZipInfo(name, like.date_time)
            entry.compress_type, entry.external_attr = like.compress_type, like.external_attr
            result.writestr(entry, new)
    return out.getvalue(), notes


def _roles(entries, archive, values, replaced):
    """role -> platform -> (entry, plain data); the files without a game's number; notes."""
    have, neutral, notes, member = {}, {}, [], _member_of(values)
    for role in ROLES:
        if role.startswith("rina") and member not in (None, 209):
            continue  # a line left over from the template, which the installers skip too
        for key in (role, role + "_ios"):
            try:
                info = _entry(entries, key, values)
                if not info:
                    continue
                data, stored = _model(archive, info)
            except CannotFit:
                if role.startswith("rina") and (member is None or key.endswith("_ios") and not values["costume_file_ios"]):
                    continue
                raise
            if stored:
                replaced[info] = data
                notes.append({"kind": "decrypted", "name": info.filename})
            platform = platform_of(data)
            if platform is None:
                known = neutral.setdefault(role, [])
                if all(old != data for _, old in known):
                    known.append((info, data))
                have.setdefault(role, {})
                continue
            kept = have.setdefault(role, {}).setdefault(platform, (info, data))
            if kept[0] is not info and kept[1] != data:
                notes.append({"kind": "extra", "A": platform, "name": kept[0].filename, "other": info.filename})
    _entry(entries, "thumbnail_file", values)
    return have, neutral, [note for at, note in enumerate(notes) if note not in notes[:at]]


def _numbered(data, targets, original):
    """(platform, data, notes) for the first game a file without a game's number can be made for."""
    problem = None
    for target in targets:
        try:
            new, notes = _with_original(data, target, original)
            return target, new, [note | {"own": True} for note in notes]
        except CannotFit as error:
            problem = problem or error
    raise problem


def same_content(a, b):
    """Whether two files hold the same objects for the same game, however they are packed."""
    try:
        return a == b or _digests(_open(a)) == _digests(_open(b))
    except _errors():
        return False


def _megabytes(size):
    return f"{max(1, (size + (1 << 20) - 1) >> 20)} MB"


def _fits(size, room, own):
    if room is not None and size > room:
        raise CannotFit("space", A=own, B=other(own), size=_megabytes(size - max(room, 0)))


def _complete(entries, archive, values, make_from, original, room):
    """New field values, replaced files, added files and notes for one costume."""
    replaced = {}
    have, neutral, notes = _roles(entries, archive, values, replaced)
    taken = {info.filename.casefold() for info in archive.infolist()}
    added, made, failed, agreed = [], [], {}, set()
    author = set(have["costume_file"])

    def told(role):
        """What differs between the two versions of an author."""
        if len(have[role]) < 2:
            return []
        # Two faces of the ZIP itself have names a tool chose. They are compared as a role of their own.
        faces = [have.get("costume_facedynamic_file", {}).get(name, (None, None))[1] for name in NUMBERS]
        return differences(have[role]["android"][1], have[role]["ios"][1], role, faces=faces)
    for role, found in have.items():
        for info, raw in neutral.get(role, ()):
            # A file without a game's number stands for the game that has none yet, Android first.
            free = [name for name in NUMBERS if name not in found]
            if free:
                target, new, more = _numbered(raw, free, original)
                replaced[info], found[target] = new, (info, new)
                notes += more
    if make_from:
        # A pair without a difference stays. A body names its private face, so these are made together.
        differ = {role for role in have if any(not note.get("usual") for note in told(role))}
        remake = set(have) if differ and "costume_facedynamic_file" in have else differ
    alone, space = [dict(found) for found in have.values() if len(found) == 1], room
    for role, found in have.items():
        if len(found) == 2 and make_from and role in remake:
            target = other(make_from)
            info, old = found[target]
            try:
                new, _ = _with_original(found[make_from][1], target, original, old)
                if not same_content(new, old):
                    replaced[info], found[target] = new, (info, new)
                    notes.append({"kind": "remade", "A": make_from, "B": target})
                agreed.add(role)
            except CannotFit as error:
                notes.append({"kind": "not_remade", "A": make_from, "B": target, "name": error.note.get("name", info.filename)})
        for platform, (info, raw) in found.items():
            # The user's own file changes only where its own game could not read it.
            try:
                new, more = fit(raw, platform)
                notes += [note | {"own": True} for note in more]
                if new is not raw:
                    replaced[info] = new
            except CannotFit as error:
                if error.reason not in ONLY:
                    raise
                notes.append(error.note | {"own": True})
        if len(found) == 1:
            (own, (info, raw)), = found.items()
            target = other(own)
            try:
                _fits(sum(len(lone[own][1]) for lone in alone if own in lone), space, own)  # said once for all models
                new, _ = _with_original(raw, target, original)
                _fits(len(new), room, own)
            except CannotFit as error:
                failed[target] = role, _why_not(error, target)
                continue
            room = room and room - len(new)
            found[target] = info, new
            added.append((target, role, _free(info.filename, target, taken)))
            agreed.add(role)
            if info not in (entry for entry, _ in neutral.get(role, ())):
                made.append({"kind": "made", "A": own, "B": target} | ({"repaired": True} if info in replaced else {}))
    for role in have:
        if role not in agreed:
            notes += told(role)
    for target, (role, note) in failed.items():
        if target in author and role == "costume_facedynamic_file":
            notes.append({"kind": "face", "B": target})
            continue
        # A costume that lacks a part does not work there, so its other parts are not added.
        notes.insert(0, note)
        for _, role, _ in [entry for entry in added if entry[0] == target]:
            del have[role][target]
        added, made = [entry for entry in added if entry[0] != target], [note for note in made if note["B"] != target]
    new, fields = {(role, target): name for target, role, name in added}, {}
    for role, found in have.items():
        names = {platform: (new.get((role, platform)), info) for platform, (info, _) in found.items()}
        if "android" not in names and "android" not in have["costume_file"]:
            names = {"android": names["ios"]}  # a costume for one game has its files in the plain fields
        for platform, key in (("android", role), ("ios", role + "_ios")):
            name, info = names.get(platform, ("", None))
            # The author's spelling of a name stays.
            fields[key] = name if name is not None else values[key] if _named(entries, key, values) is info else info.filename
    if not any(note["kind"] in ONLY for note in notes):
        if any(note.get("repaired") for note in made):
            made = [note | {"repaired": True} for note in made]
        notes = [{"kind": "finished"}, *(note for at, note in enumerate(made) if note not in made[:at]), *notes]
    return fields, replaced, [(name, *have[role][target]) for target, role, name in added], notes


def differences(android, ios, role, *, faces=(None, None)):
    """The notes about two versions that an author made of one model. Both stay as they are."""
    differ = compare(android, ios, faces=faces)
    told = [entry for entry in differ if not entry.get("usual")]
    if told:
        return [{"kind": "different" if told[0]["sure"] else "unsure", "names": told, "role": role}]
    return [{"kind": "unsure", "names": differ, "role": role, "usual": True}] if differ else []


# The game's own file for a Shader

def originals(root=".", *, download=True):
    """A function (data, target) that finds the original of a face with its own Shader object.

    Those are the faces of Shioriko, Lanzhu and Mia. It looks at the faces their costumes name in
    the other game's catalog and reads them from the packs on this device, else from the download
    server. The original is the file with the same Shader and the same objects. None means the
    game has no such file; when a pack is missing, CannotFit("original") says so.
    """
    root = Path(root).resolve()

    def facts(data):
        files = list(_open(data).files())
        return {path for file in files for path in file.objects}, {path: _shader(file, path)[0] for file in files for path in file.of(packs.SHADER)}

    def find(data, target):
        data = _bytes(data)
        objects, shaders = facts(data)
        member, missing, looked, values = _member(data), False, False, dict(name=", ".join(sorted(set(shaders.values()))), A=other(target), B=target)
        if member is None:
            return None

        def read(pack):
            """The facts of a pack that is whole and for the right game."""
            try:
                return facts(pack) if platform_of(pack) == target else None
            except _errors():
                return None
        for region in ("gl", "jp"):
            master = root / "assets/db" / region / "masterdata.db"
            for catalog in sorted((root / "assets/db" / region).glob(f"asset_{target[0]}_*.db")) if master.is_file() else ():
                rows = _faces(master, catalog, member)
                if rows is None:
                    missing = True
                    continue
                looked = True
                for row in rows:
                    try:
                        pack = _pack(root, catalog, row, download, read)
                    except OSError as error:
                        if error.errno in (errno.ENOSPC, errno.EDQUOT):
                            raise CannotFit("space", size=_megabytes(int(row[1]) + int(row[2])), **values) from error
                        pack = None
                    if pack is None:
                        missing = True
                        continue
                    found = read(pack)
                    # Other members have another version of the shader under the same number.
                    if shaders.items() <= found[1].items() and 2 * len(objects & found[0]) > len(objects):
                        return pack
                break  # the languages of a region share their models
        if missing or not looked:
            raise CannotFit("original", **values)
        return None
    return find


def _read_only(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def _member(data):
    """The member whose objects are in the file. The model names of Lanzhu and Mia are swapped."""
    names = Counter(int(number) for file in _open(data).files() for path in file.objects
                    for number in re.findall(rb"ch0(\d{3})", file.body(path)[:256]))
    number = names.most_common(1)[0][0] if names else None
    return 423 - number if number in (211, 212) else number


def _faces(master, catalog, member):
    """The models a member's costumes share, the most used one first. None when a catalog cannot be read."""
    db = _read_only(catalog)
    try:
        db.execute("ATTACH ? AS master", (Path(master).resolve().as_uri() + "?mode=ro",))
        return db.execute(
            "SELECT m.pack_name, m.head, m.size, m.key1, m.key2 FROM master.m_suit s "
            "JOIN member_model_dependency d ON d.asset_path = s.model_asset_path JOIN member_model m ON m.asset_path = d.dependency "
            "WHERE s.member_m_id = ? GROUP BY m.asset_path HAVING COUNT(*) > 1 ORDER BY COUNT(*) DESC, m.size DESC LIMIT 8", (member,)).fetchall()
    except sqlite3.Error:
        return None
    finally:
        db.close()


def _pack(root, catalog, row, download, usable):
    """A pack from this device, or, with `download` and its catalog, from the download server when it is missing or
    damaged here."""
    from costume_scene_installer import _pack_destination
    import llas_asset_extractor as extractor
    name, head, size, *keys = row
    folder = _pack_destination(root)
    roots = extractor.build_pack_roots(str(root), [str(folder)], [path for path, state in extractor.detect_game_candidates() if state == "found"])

    def section(path):
        with open(path, "rb") as stream:
            stream.seek(int(head))
            data = bytearray(stream.read(int(size)))
        extractor.decrypt_section(data, extractor.FIXED_KEY0, int(keys[0]), int(keys[1]))
        return bytes(data)
    db = _read_only(catalog) if download else None
    resolver = extractor.PackResolver(roots, str(folder), extractor.DEFAULT_CDN_BASE if download else None, db)
    try:
        path = resolver.resolve(name)
        data = section(path) if path else None
        if data and usable(data):
            return data
        if path and download:
            # The new file takes the place of the damaged one only when it is there.
            path = resolver._download_direct(name) or resolver._download_via_metapack(name)
            data = section(path) if path else None
        return data if data and usable(data) else None
    finally:
        resolver.cleanup()
        if db is not None:
            db.close()


# What the user reads

# These say that the result works in one game only.
ONLY = {"original", "shader", "format", "format_both", "space", "unread", "unmade", "no_data"}
# And these that a file or a ZIP cannot be used at all, so nothing should be written.
REFUSED = {"unusable", "zip", "large", "settings", "encoding", "long", "missing"}
GAMES = {"android": "Android", "ios": "iOS"}
PARTS = {
    "mesh": ("모델 모양", "the shape", "形"),
    "bones": ("뼈대", "the bones", "ボーン"),
    "materials": ("재질", "the materials", "マテリアル"),
    "links": ("연결된 셰이더나 얼굴 파일", "the shader or face files it uses", "使用するシェーダーや顔のファイル"),
    "settings": ("흔들림 등의 설정", "the physics and other settings", "揺れものなどの設定"),
    "other": ("그 밖의 부분", "other parts", "その他の部分"),
}
TEXTS = {
    "tool": ("양쪽 게임용으로 만들기", "Make a file for both games", "両方のゲーム用にする"),
    "finished": (
        "Android와 iOS 게임에서 모두 쓸 수 있습니다.",
        "Works in both the Android and the iOS game.",
        "AndroidとiOSのどちらのゲームでも使えます。"),
    "made": (
        "{A}용 파일로 {B}용도 만들었습니다. 원본 파일은 바꾸지 않았습니다.",
        "The {B} version was made from your {A} file. Your own file was not changed.",
        "{A}用のファイルから{B}用も作りました。元のファイルは変更していません。"),
    "made_repaired": (
        "{A}용 파일로 {B}용도 만들었습니다. 원본 파일은 그대로 두고 사본만 고쳤습니다.",
        "The {B} version was made from your {A} file. Your own file was not changed, only its copy was repaired.",
        "{A}用のファイルから{B}用も作りました。元のファイルはそのままで、コピーだけを修正しました。"),
    "decrypted": (
        "\"{name}\" 파일은 게임 저장용으로 암호화되어 있어서 풀어서 사용했습니다.",
        "\"{name}\" was encrypted the way the game stores its files, so it was decrypted first.",
        "「{name}」はゲームの保存形式で暗号化されていたため、復号して使いました。"),
    "working": (
        "어느 게임용인지 고르지 않아도 됩니다. 모드 ZIP을 만들거나 설치할 때 나머지 버전이 자동으로 추가됩니다. "
        "이 파일만 따로 다른 사람에게 줄 때는 \"양쪽 게임용으로 만들기\"를 쓰세요.",
        "You do not need to choose a game. When you make a Mod ZIP or install this file, Elichika adds the other version. "
        "To pass on this single file, use \"Make a file for both games\".",
        "どちらのゲーム用かを選ぶ必要はありません。Mod ZIPを作るかインストールすると、もう一方の版が自動で追加されます。"
        "このファイルだけを人に渡すときは「両方のゲーム用にする」を使ってください。"),
    "original": (
        "{A} 게임에서만 쓸 수 있습니다. 전용 셰이더 \"{name}\"에 필요한 {B} 원본이 이 기기에 없습니다. 인터넷에 연결한 뒤 다시 해 보세요.",
        "Works only in the {A} game: it has its own shader, \"{name}\", and the {B} original for it is not on this device. "
        "Connect to the internet and try again.",
        "{A}のゲームでのみ使えます。専用シェーダー「{name}」に必要な{B}用の元データがこの端末にありません。インターネットに接続して、もう一度お試しください。"),
    "shader": (
        "{A} 게임에서만 쓸 수 있습니다. \"{name}\" 셰이더는 {A} 전용이라 변환할 수 없습니다.",
        "Works only in the {A} game: the shader \"{name}\" was made for {A} and cannot be converted.",
        "{A}のゲームでのみ使えます。シェーダー「{name}」は{A}専用のため変換できません。"),
    "format": (
        "{A} 게임에서만 쓸 수 있습니다. {B} 게임은 {format} 텍스처를 읽을 수 없습니다: \"{name}\". RGBA32나 ASTC로 저장한 뒤 다시 해 보세요.",
        "Works only in the {A} game. The {B} game cannot read {format} textures: \"{name}\". "
        "Save them as RGBA32 or ASTC and try again.",
        "{A}のゲームでのみ使えます。{B}のゲームは{format}のテクスチャを読み込めません：「{name}」。RGBA32かASTCで保存し直してください。"),
    "format_both": (
        "{format} 텍스처는 어느 게임에서도 읽을 수 없습니다: \"{name}\". RGBA32나 ASTC로 저장한 뒤 다시 해 보세요.",
        "Neither game can read {format} textures: \"{name}\". Save them as RGBA32 or ASTC and try again.",
        "{format}のテクスチャはどちらのゲームでも読み込めません：「{name}」。RGBA32かASTCで保存し直してください。"),
    "stored": (
        "{B} 게임은 {format} 텍스처를 읽을 수 없어 무압축으로 저장했습니다: \"{name}\". 화질은 그대로입니다.",
        "Stored uncompressed and without loss, because the {B} game cannot read {format} textures: \"{name}\".",
        "{B}のゲームは{format}のテクスチャを読み込めないため、無圧縮で保存しました：「{name}」。画質は変わりません。"),
    "unread": (
        "{A} 게임에서만 쓸 수 있습니다. 파일의 일부(\"{name}\")를 이 기기에서 처리할 수 없어 {B}용을 만들지 못했습니다.",
        "Works only in the {A} game: a part of the file (\"{name}\") cannot be handled on this device, so the {B} version was not made.",
        "{A}のゲームでのみ使えます。ファイルの一部（「{name}」）をこの端末で処理できず、{B}用を作れませんでした。"),
    "unmade": (
        "{A} 게임에서만 쓸 수 있습니다. 이 파일로는 {B}용을 만들 수 없습니다.",
        "Works only in the {A} game: the {B} version could not be made from this file.",
        "{A}のゲームでのみ使えます。このファイルからは{B}用を作れませんでした。"),
    "no_data": (
        "지금은 {A} 게임에서만 쓸 수 있습니다. 이 서버에 {B} 게임의 데이터가 일부 없습니다. 게임 데이터를 갖춘 뒤 \"{button}\" 버튼을 눌러 주세요.",
        "Works only in the {A} game for now: some game data of the {B} game is missing on this server. When it is there, press \"{button}\".",
        "今は{A}のゲームでのみ使えます。このサーバーに{B}のゲームのデータが一部ありません。データがそろってから「{button}」を押してください。"),
    "face": (
        "{B} 게임에서는 이 의상의 전용 얼굴 대신 기본 얼굴이 나옵니다.",
        "In the {B} game this costume is shown with the normal face, because its own face could not be converted.",
        "{B}のゲームでは、この衣装専用の顔の代わりに通常の顔が表示されます。"),
    "space": (
        "지금은 {A} 게임에서만 쓸 수 있습니다. {B}용을 만들 공간이 {size} 부족합니다. 공간을 비운 뒤 \"{button}\" 버튼을 눌러 주세요.",
        "Works only in the {A} game for now: {size} of space is missing for the {B} version. "
        "Free some space, then press \"{button}\".",
        "今は{A}のゲームでのみ使えます。{B}用を作るには空き容量が{size}足りません。空きを作ってから「{button}」を押してください。"),
    "unusable": (
        "이 파일은 쓸 수 없습니다. 손상되었거나 게임과 다른 Unity 버전({version})으로 만든 파일입니다.",
        "This file cannot be used. It is damaged or was made with another Unity version than the game ({version}).",
        "このファイルは使えません。壊れているか、ゲームと異なるUnityバージョン（{version}）で作られています。"),
    "damaged": (
        "이 파일은 쓸 수 없습니다. 손상되었거나 게임에서 쓰는 Unity 파일이 아닙니다.",
        "This file cannot be used. It is damaged or not a Unity file of the game.",
        "このファイルは使えません。壊れているか、ゲームで使うUnityファイルではありません。"),
    "zip": (
        "이 ZIP을 열 수 없습니다. 손상되었거나, 암호가 걸려 있거나, 지원하지 않는 방식으로 압축되어 있습니다.",
        "This ZIP cannot be opened. It is damaged, has a password or uses an unknown compression.",
        "このZIPを開けません。壊れているか、パスワード付きか、未対応の圧縮方式です。"),
    "large": (
        "너무 커서 처리할 수 없습니다. (파일 {files}개, 압축을 풀면 {size})",
        "This is too large to be handled here (files: {files}, unpacked: {size}).",
        "大きすぎて処理できません。（ファイル{files}個、展開後{size}）"),
    "settings": (
        "ZIP의 설정 파일 \"{name}\"에서 {line}번째 줄을 읽을 수 없습니다. 문자, 숫자, 목록만 쓸 수 있습니다.",
        "Line {line} of the settings file \"{name}\" in the ZIP cannot be read. Only text, numbers and lists can be used there.",
        "ZIPの設定ファイル「{name}」の{line}行目を読み取れません。使えるのは文字、数値、リストだけです。"),
    "encoding": (
        "ZIP의 설정 파일 \"{name}\"이(가) UTF-8 텍스트로 저장되어 있지 않습니다. UTF-8로 저장한 뒤 다시 해 보세요.",
        "The settings file \"{name}\" in the ZIP is not saved as UTF-8 text. Save it as UTF-8 and try again.",
        "ZIPの設定ファイル「{name}」がUTF-8のテキストとして保存されていません。UTF-8で保存し直してください。"),
    "long": (
        "\"{name}\"은(는) 설정 파일로 쓰기에는 너무 깁니다.",
        "\"{name}\" is too long for a settings file.",
        "「{name}」は設定ファイルとしては長すぎます。"),
    "missing": (
        "설정 파일의 {field}에 적힌 \"{name}\" 파일이 ZIP에 없습니다.",
        "The settings name \"{name}\" as {field}, but the ZIP has no such file.",
        "設定の{field}に書かれた「{name}」がZIPの中にありません。"),
    "different": (
        "이 ZIP의 Android 모델과 iOS 모델이 서로 다릅니다: {names}. 둘 다 그대로 두었습니다. 한쪽만 최신이라면 그 모델로 다른 쪽을 다시 만들 수 있습니다.",
        "The Android and the iOS model in this ZIP are different: {names}. Both were kept as they are. "
        "If only one of them is up to date, you can make the other one from it again.",
        "このZIPのAndroid用モデルとiOS用モデルは内容が異なります：{names}。どちらもそのまま残しました。片方だけが最新の場合は、そのモデルからもう一方を作り直せます。"),
    "unsure": (
        "Android와 iOS의 이 텍스처가 같은 그림인지 확실하지 않습니다: {names}. 둘 다 그대로 두었습니다. 한쪽만 최신이라면 그 모델로 다른 쪽을 다시 만들 수 있습니다.",
        "These textures of the Android and the iOS model may show different pictures: {names}. Both were kept as they are. "
        "If only one model is up to date, you can make the other one from it again.",
        "AndroidとiOSの次のテクスチャは絵が異なる可能性があります：{names}。どちらもそのまま残しました。片方だけが最新の場合は、そのモデルからもう一方を作り直せます。"),
    "remake": ("{A} 모델로 {B}용 만들기", "Make the {B} version from the {A} one", "{A}用のモデルから{B}用を作る"),
    "remade": (
        "{A} 모델로 {B}용을 다시 만들었습니다.",
        "The {B} version was made again from the {A} model.",
        "{A}用のモデルから{B}用を作り直しました。"),
    "made_before": (
        "설치된 {B}용은 이 ZIP의 {A} 모델로 만든 것입니다.",
        "The installed {B} version was made from the {A} model of this ZIP.",
        "インストール済みの{B}用は、このZIPの{A}用モデルから作ったものです。"),
    "not_remade": (
        "{A} 모델로 {B}용을 다시 만들 수 없어 ZIP에 있던 {B} 모델을 그대로 두었습니다. (\"{name}\")",
        "The {B} version could not be made from the {A} model because of \"{name}\", so the {B} model of the ZIP was kept.",
        "{A}用のモデルから{B}用を作り直せなかったため（「{name}」）、ZIPにあった{B}用のモデルをそのまま残しました。"),
    "edited_one": (
        "이 ZIP의 Android 모델과 iOS 모델은 서로 다릅니다. {names} 편집은 {A} 모델에만 저장했습니다.",
        "The Android and the iOS model in this ZIP are different. The edits of {names} were saved in the {A} model only.",
        "このZIPのAndroid用モデルとiOS用モデルは内容が異なります。{names}の編集は{A}用モデルにのみ保存しました。"),
    "extra": (
        "이 ZIP에는 서로 다른 {A} 모델이 두 개 있습니다. \"{name}\" 파일을 사용했고 \"{other}\" 파일은 사용하지 않았습니다.",
        "This ZIP names two different {A} models. \"{name}\" was used, \"{other}\" was not.",
        "このZIPには内容の異なる{A}用モデルが2つあります。「{name}」を使い、「{other}」は使っていません。"),
    "installed": (
        "이 의상은 이미 양쪽 게임에 설치되어 있습니다: {name}",
        "This costume is already installed for both games: {name}",
        "この衣装はすでに両方のゲームにインストールされています：{name}"),
    "known": (
        "이 의상은 이미 설치되어 있습니다: {name}",
        "This costume is already installed: {name}",
        "この衣装はすでにインストールされています：{name}"),
    "added": (
        "설치되어 있던 의상 \"{name}\"에 {B}용을 추가했습니다.",
        "The {B} version was added to the installed costume \"{name}\".",
        "インストール済みの衣装「{name}」に{B}用を追加しました。"),
    "restored": (
        "설치되어 있던 의상 \"{name}\"의 사라진 파일을 다시 넣었습니다.",
        "The missing files of the installed costume \"{name}\" were put back.",
        "インストール済みの衣装「{name}」の失われたファイルを元に戻しました。"),
    "busy": (
        "다른 작업이 아직 끝나지 않았습니다. 끝난 뒤 다시 해 보세요.",
        "Another job is still running. Try again when it has finished.",
        "ほかの作業がまだ終わっていません。終わってから、もう一度お試しください。"),
    "resumed": (
        "중간에 끊겼던 설치를 마저 끝냈습니다.",
        "The installation that was interrupted is finished now.",
        "途中で止まっていたインストールの残りを終えました。"),
    "rest": (
        "의상 \"{name}\"은(는) 일부만 설치되어 있었습니다. 나머지를 추가했습니다.",
        "The costume \"{name}\" was only partly installed. The rest was added.",
        "衣装「{name}」は一部しか入っていませんでした。残りを追加しました。"),
    "repair": (
        "설치된 의상 {n}개는 한쪽 게임에서만 쓸 수 있습니다.",
        "Installed costumes that work in only one game: {n}.",
        "インストール済みの衣装{n}着は片方のゲームでしか使えません。"),
    "all_both": (
        "설치된 의상은 모두 양쪽 게임에서 쓸 수 있습니다.",
        "All installed costumes work in both games.",
        "インストール済みの衣装はすべて両方のゲームで使えます。"),
    "repair_button": ("양쪽 게임용으로 만들기", "Make them work in both", "両方のゲーム用にする"),
    "gone": (
        "\"{name}\" 의상의 파일이 이 기기에 없습니다. 의상을 다시 설치해 주세요.",
        "The files of the costume \"{name}\" are no longer on this device. Install it again.",
        "衣装「{name}」のファイルがこの端末にありません。もう一度インストールしてください。"),
    "imported": (
        "다음 3D 파일은 {A}용이라 {B} 게임에서는 불러올 수 없습니다: \"{name}\". 의상이라면 \"설치된 의상을 양쪽 게임용으로 만들기\"를 실행하세요.",
        "These 3D files were made for {A}, and the {B} game cannot load them: \"{name}\". "
        "For costumes, use \"Make Installed Costumes Work in Both Games\".",
        "次の3Dファイルは{A}用のため、{B}のゲームでは読み込めません：「{name}」。衣装の場合は「インストール済みの衣装を両方のゲーム用にする」を実行してください。"),
    "card": (
        "이 카드는 일본판 게임에서만 쓸 수 있습니다. (Android, iOS)",
        "This card is in the Japanese game only (Android and iOS).",
        "このカードは日本版のゲームでのみ使えます（Android・iOS）。"),
    "card_costume": ("카드의 의상", "The costume of the card", "カードの衣装"),
    "jacket": ("곡 그림", "The jacket", "ジャケット"),
    "emblem": ("엠블럼", "The emblem", "エンブレム"),
    "home": (
        "{B} 게임에 이 의상이 없어서 홈 의상은 바꾸지 않았습니다.",
        "The home costume was not changed, because the {B} game does not have this costume.",
        "{B}のゲームにこの衣装がないため、ホームの衣装は変更していません。"),
}


def _language(language):
    return {"ko": 0, "ja": 2}.get(str(language)[:2].lower(), 1)


def _names(entries, language):
    names = [entry["name"] or PARTS[entry["group"]][language] for entry in entries]
    return ", ".join(names[:5]) + (f" (+{len(names) - 5})" if len(names) > 5 else "")


def _listed(names, language):
    """Names for a place that has the quotation marks of one. `language` is a column of TEXTS."""
    names = list(dict.fromkeys(names))
    return ("」「" if language == 2 else '", "').join(names[:20] + ["…"] * (len(names) > 20))


def text(kind, language, **values):
    """One sentence, button or name. A and B are "android" or "ios", names a result of compare, name can be a list."""
    language = _language(language)
    for key in ("A", "B"):
        if key in values:
            values[key] = GAMES[values[key]]
    if not isinstance(values.get("names", ""), str):
        values["names"] = _names(values["names"], language)
    if isinstance(values.get("name"), (list, tuple)):
        values["name"] = _listed(values["name"], language)
    if kind == "unusable" and values["version"][:6] in ("", "2018.4"):
        kind = "damaged"  # the game's own Unity version, so that is not the reason
    if kind == "made" and values.get("repaired"):
        kind = "made_repaired"
    values.setdefault("button", TEXTS["repair_button"][language])
    return TEXTS[kind][language].format(**values)


def games(notes):
    """The games to install a result for, from its notes."""
    missing = {note["B"] for note in notes if note["kind"] in ONLY and not (note["kind"] == "format_both" and note.get("own"))}
    return tuple(name for name in NUMBERS if name not in missing)


def _quiet(note):
    """What only the log needs: the drop shadow of every iOS costume, and maps the games always store in
    different ways where nobody can compare them."""
    return note["kind"] == "stored" and not note.get("own") or note["kind"] == "unsure" and note.get("usual")


def sentence(notes, language):
    """The notes as short lines, the most important one first and those of a ZIP inside together."""
    groups, stored = {}, {}
    for note in sorted(notes, key=lambda note: note["kind"] not in ONLY | REFUSED | {"finished"}):
        lines = groups.setdefault(note.get("zip", ""), [])
        if _quiet(note):
            continue
        values = {key: value for key, value in note.items() if key not in ("kind", "zip")}
        if note["kind"] == "stored":
            # One line for all maps of one format.
            names = stored.setdefault((note.get("zip"), note["format"], note["B"]), [])
            names.append(note["name"])
            if len(names) > 1:
                lines.remove(text("stored", language, **values | {"name": names[:-1]}))
            values["name"] = names
        line = text(note["kind"], language, **values)
        if line not in lines:
            lines.append(line)
    return "\n".join((name + ": " if name else "") + line for name, lines in groups.items() for line in lines)
