"""Turn the Android packs of the SIFAC songs and stages into packs the GL iOS client loads.

A stock asset has the same type trees, externals and object bytes on both platforms. Only the
target platform of every serialized file and the Shader programs differ, and for some textures
the compression format, where iOS reads the Android one as well. So the untouched blocks are
copied as they are: nothing is decoded, resampled or serialized again, and only the blocks that
hold an edit are packed anew. unity_platforms builds on this for costumes, in both directions.

A pack is the UnityFS file behind the game's XOR stream with keys 0/0, as stored in static/.
"""
import hashlib
import io
import os
import struct
import tempfile
from pathlib import Path

import sifas_asset_crypto as crypto

MARK = b"UnityFS\0"
KEY = 12345
ANDROID, IOS = 13, 9
SHADER = 48
METAL = 14
CHUNK = 0x20000
PIECE = 1 << 20
# What damaged or hostile files may announce. The largest real pack here has 3,015 objects and 4 KB of table.
MAX_TABLE, MAX_BLOCK, MAX_COUNT, MAX_STEPS = 1 << 20, 1 << 29, 1 << 18, 1 << 24


class ShaderNeeded(ValueError):
    """The bundle draws with Shader objects that have no Metal programs yet."""

    def __init__(self, names):
        self.names = sorted(set(names))
        super().__init__("No Metal programs for " + ", ".join(self.names))


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


# The game's stream. Its state at any offset is known, so a pack is never held twice.
def _state(offset):
    a, c, step_a, step_c = 1, 0, 0x343FD, 0x269EC3
    while offset:
        if offset & 1:
            a, c = a * step_a & 0xFFFFFFFF, (c * step_a + step_c) & 0xFFFFFFFF
        step_a, step_c = step_a * step_a & 0xFFFFFFFF, step_c * (step_a + 1) & 0xFFFFFFFF
        offset >>= 1
    return (a * KEY + c) & 0xFFFFFFFF


def crypt(data, offset=0):
    """XOR `data`, which stands at `offset` of a pack with keys 0/0."""
    data = bytearray(data)
    try:
        import numpy as np
    except ModuleNotFoundError:
        crypto.decrypt_section_scalar(data, _state(offset), 0, 0)
        return data
    factors, additions, *_ = crypto._lcg_coefficients()
    view = np.frombuffer(data, dtype=np.uint8)
    for start in range(0, len(data), len(factors)):
        part = view[start:start + len(factors)]
        stream = factors[:len(part)] * np.uint32(_state(offset + start)) + additions[:len(part)]
        part ^= (stream >> np.uint32(24)).astype(np.uint8)
    return data


class Source:
    """Plain bytes of a pack, read piece by piece."""

    def __init__(self, stream):
        self.stream = stream
        self.size = stream.seek(0, os.SEEK_END)
        self.encrypted = False
        head = self.read(0, len(MARK))
        if head != MARK:
            self.encrypted = bytes(crypt(head)) == MARK
        self.bundle = self.encrypted or head == MARK

    def raw(self, offset, size):
        self.stream.seek(offset)
        data = self.stream.read(size)
        need(offset >= 0 and len(data) == min(size, max(0, self.size - offset)), "Truncated pack")
        return data

    def read(self, offset, size):
        data = self.raw(offset, size)
        return bytes(crypt(data, offset)) if self.encrypted else data


# LZ4 blocks. A small packer of our own keeps the result the same on every host.
def _length(data, at, count):
    """The rest of an LZ4 length after its four bits."""
    if count == 15:
        while True:
            count += data[at]
            at += 1
            if data[at - 1] != 255:
                break
    return count, at


def lz4_unpack(data, size):
    try:
        import lz4.block
        return lz4.block.decompress(data, uncompressed_size=size)
    except ModuleNotFoundError:
        pass
    out, at = bytearray(), 0
    while True:
        token = data[at]
        count, at = _length(data, at + 1, token >> 4)
        out += data[at:at + count]
        at += count
        if at >= len(data):
            break
        back = data[at] | data[at + 1] << 8
        count, at = _length(data, at + 2, token & 15)
        need(0 < back <= len(out) and len(out) + count + 4 <= size, "Damaged LZ4 block")
        start, count = len(out) - back, count + 4
        while count:
            part = out[start:start + count]
            out += part
            count -= len(part)
    need(len(out) == size, "Damaged LZ4 block")
    return bytes(out)


def lz4_pack(data):
    out, seen = bytearray(), {}
    anchor = at = misses = 0
    last, limit = len(data) - 12, len(data) - 5

    def emit(literals, back, count):
        def rest(n):
            out.extend(b"\xff" * (n // 255))
            out.append(n % 255)
        out.append(min(len(literals), 15) << 4 | min(count, 15))
        if len(literals) >= 15:
            rest(len(literals) - 15)
        out.extend(literals)
        if back:
            out.extend(struct.pack("<H", back))
            if count >= 15:
                rest(count - 15)

    while at <= last:
        word = data[at:at + 4]
        old = seen.get(word)
        seen[word] = at
        if old is None or at - old > 65535:
            misses += 1
            at += 1 + (misses >> 6)
            continue
        size, step = 4, 16
        while at + size + step <= limit and data[old + size:old + size + step] == data[at + size:at + size + step]:
            size += step
            step = min(step * 2, 4096)
        while step:
            while at + size + step <= limit and data[old + size:old + size + step] == data[at + size:at + size + step]:
                size += step
            step >>= 1
        emit(data[anchor:at], at - old, size - 4)
        at += size
        anchor, misses = at, 0
    emit(data[anchor:], 0, 0)
    return bytes(out)


def lz4_poke(packed, before, wanted):
    """Change bytes that stand as literals in an LZ4 block, or None when a match repeats them."""
    changes = [i for i, (a, b) in enumerate(zip(before, wanted)) if a != b]
    out, at, done = bytearray(packed), 0, 0
    while changes and at < len(packed):
        token = packed[at]
        count, at = _length(packed, at + 1, token >> 4)
        while changes and changes[0] < done + count:
            if changes[0] < done:
                return None
            offset = changes.pop(0)
            out[at + offset - done] = wanted[offset]
        at, done = at + count, done + count
        if at < len(packed):
            count, at = _length(packed, at + 2, token & 15)
            done += count + 4
    out = bytes(out)
    return out if not changes and lz4_unpack(out, len(wanted)) == wanted else None


def _lzma_filter(props, size=None):
    """`size` of the plain data keeps the memory for the dictionary at what the data can use."""
    import lzma
    rest, lc = divmod(props[0], 9)
    pb, lp = divmod(rest, 5)
    window = int.from_bytes(props[1:5], "little")
    if size is not None:
        window = min(window, max(size, 4096))
    return [{"id": lzma.FILTER_LZMA1, "dict_size": window, "lc": lc, "lp": lp, "pb": pb}]


def lzma_unpack(data, size):
    import lzma
    out = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=_lzma_filter(data, size)).decompress(data[5:], size)
    need(len(out) == size, "Damaged LZMA block")
    return out


def lzma_pack(data, props, fast=False):
    """`fast` takes a third of the time and `data` in pieces. A stock costume grows by 5 %, one with
    large uncompressed maps by up to 15 %."""
    import lzma
    filters = _lzma_filter(props, sum(map(len, data)) if fast else None)
    if fast:
        filters[0] |= {"mode": lzma.MODE_FAST, "mf": lzma.MF_HC4, "nice_len": 32, "depth": 8}
    packer = lzma.LZMACompressor(lzma.FORMAT_RAW, filters=filters)
    return b"".join([bytes(props[:5]), *map(packer.compress, data if fast else [data]), packer.flush()])


def unpack(data, size, kind):
    need(size <= MAX_BLOCK, "Damaged block size")
    if kind == 0:
        return data
    if kind == 1:
        return lzma_unpack(data, size)
    need(kind in (2, 3), "Unknown compression")
    need(size <= 255 * len(data), "Damaged block size")
    return lz4_unpack(data, size)


# Unity keeps these field names in the engine. A type tree names them by their place there.
COMMON_NAMES = {49: "Array", 106: "data", 427: "m_Name", 795: "size"}


class Node:
    """One field of a type tree."""

    def __init__(self, name, size, array, align):
        self.name, self.size, self.array, self.align, self.children = name, size, array, align, []
        self._fixed = self._links = None

    def fixed(self):
        """Bytes of a value that always has the same length, else 0."""
        if self._fixed is None:
            sizes = [child.fixed() for child in self.children] or [max(self.size, 0)]
            self._fixed = sum(sizes) if all(sizes) and not self.array and not self.align else 0
        return self._fixed

    def links(self):
        """Whether a value can hold a reference to another object."""
        if self._links is None:
            self._links = self.link() or any(child.links() for child in self.children)
        return self._links

    def link(self):
        return [child.name for child in self.children] == ["m_FileID", "m_PathID"]

    def read(self, body, at, found=None, room=None):
        """(start, end, value): a number, the fields by name, or None for arrays and plain data.

        `found` collects (place, file, object) of every reference to another object. `room` holds
        how many items may still be read one by one.
        """
        start = at
        if self.array:
            count, item = struct.unpack_from("<i", body, at)[0], self.children[1]
            at, size, value = at + 4, item.fixed(), None
            need(0 <= count <= len(body), "Damaged object")
            if size and (found is None or not item.links()):
                at += count * size
            else:
                room = room or [MAX_STEPS]
                room[0] -= count
                need(room[0] >= 0, "Too many items in an object")
                for _ in range(count):
                    before, at = at, item.read(body, at, found, room)[1]
                    at += -at % 4 if item.align else 0
                    need(at > before, "Damaged object")
        elif found is not None and self.link():
            found.append((at, *struct.unpack_from("<iq", body, at)))
            at, value = at + 12, None
        elif self.children:
            value = {}
            for child in self.children:
                value[child.name] = child.read(body, at, found, room)
                at = value[child.name][1]
                at += -at % 4 if child.align else 0
        else:
            need(self.size >= 0, "Damaged type tree")
            at += self.size
            value = int.from_bytes(body[start:at], "little") if self.size <= 8 else None
        need(at <= len(body), "Damaged object")
        return start, at, value


class Bundle:
    """The block table and directory of a UnityFS file, with reads from the unpacked stream."""

    def __init__(self, source):
        self.source = source
        head = source.read(0, 256)
        need(head.startswith(MARK) and struct.unpack_from(">I", head, 8)[0] == 6, "Not a UnityFS 6 bundle")
        at = head.index(b"\0", head.index(b"\0", 12) + 1) + 1
        self.head = head[:at]
        size, packed, plain, self.flags = struct.unpack_from(">QIII", head, at)
        need(size == source.size and self.flags & 0x40 and plain <= MAX_TABLE, "Damaged bundle header")
        at += 20
        self.table_at_end = bool(self.flags & 0x80)
        self.table = source.read(size - packed if self.table_at_end else at, packed)
        self.start = at if self.table_at_end else at + packed
        table = unpack(self.table, plain, self.flags & 63)
        self.hash, at = table[:16], 16
        count, at = struct.unpack_from(">I", table, at)[0], at + 4
        self.blocks = [struct.unpack_from(">IIH", table, at + 10 * i) for i in range(count)]
        at += 10 * count
        count, at = struct.unpack_from(">I", table, at)[0], at + 4
        self.nodes = []
        for _ in range(count):
            offset, length, flags = struct.unpack_from(">QQI", table, at)
            end = table.index(b"\0", at + 20)
            self.nodes.append((offset, length, flags, table[at + 20:end].decode()))
            at = end + 1
        need(at == len(table), "Damaged bundle directory")
        self.where, plain, packed = [], 0, self.start
        for block in self.blocks:
            self.where.append((plain, packed))
            plain, packed = plain + block[0], packed + block[1]
        self.size = plain
        need(packed == size - (len(self.table) if self.table_at_end else 0), "Damaged block table")
        self.cached = None, b""

    def block(self, i):
        if self.cached[0] != i:
            size, packed, flags = self.blocks[i]
            self.cached = i, unpack(self.source.read(self.where[i][1], packed), size, flags & 63)
        return self.cached[1]

    def find(self, offset):
        low, high = 0, len(self.blocks)
        while high - low > 1:
            middle = (low + high) // 2
            low, high = (middle, high) if self.where[middle][0] <= offset else (low, middle)
        return low

    def read(self, offset, size):
        need(0 <= offset and offset + size <= self.size, "Read outside the bundle")
        out, i = [], self.find(offset)
        while size:
            start, (plain, packed) = offset - self.where[i][0], self.where[i]
            count = min(size, self.blocks[i][0] - start)
            if self.blocks[i][2] & 63:
                out.append(self.block(i)[start:start + count])
            else:
                out.append(self.source.read(packed + start, count))
            offset, size, i = offset + count, size - count, i + 1
        return b"".join(out)

    def peek(self, offset, size):
        """The same without unpacking a whole LZMA block for its first bytes. It can be shorter."""
        i = self.find(offset)
        start, (plain, packed, flags) = offset - self.where[i][0], self.blocks[i]
        if flags & 63 != 1 or self.cached[0] == i:
            return self.read(offset, min(size, self.size - offset))
        import lzma
        data = self.source.read(self.where[i][1], min(packed, 2 * (start + size) + 4096))
        packer = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=_lzma_filter(data, plain))
        return packer.decompress(data[5:], min(start + size, plain))[start:]

    def files(self):
        """Every serialized file. Resource streams have no such header."""
        for index, (offset, size, _, name) in enumerate(self.nodes):
            if not name.endswith((".resS", ".resource")):
                yield Serialized(self, index)


class Serialized:
    """Positions of the fields we may edit and of the objects, all relative to the file."""

    def __init__(self, bundle, index):
        self.bundle, self.index = bundle, index
        self.offset, self.size, _, self.name = bundle.nodes[index]
        meta, size, version, self.data, big = struct.unpack(">IIIIB3x", bundle.read(self.offset, 20))
        need(version == 17 and size == self.size and big == 0 and 20 + meta <= size, "Unexpected serialized file " + self.name)
        self.meta = m = bundle.read(self.offset, 20 + meta)
        self.trees, self.layouts, self.room = {}, {}, [MAX_STEPS]

        def integer(at):
            return struct.unpack_from("<i", m, at)[0], at + 4

        def number(at):
            """A count, which the metadata must have room for."""
            count, at = integer(at)
            need(0 <= count <= min(len(m), MAX_COUNT), "Damaged metadata in " + self.name)
            return count, at

        def text(at):
            end = m.index(b"\0", at)
            return m[at:end].decode(), end + 1

        self.unity, at = text(20)
        self.platform_at = at
        self.platform, at = integer(at)
        self.has_trees, at = bool(m[at]), at + 1
        count, at = number(at)
        self.types = []
        for _ in range(count):
            kind, stripped, script = struct.unpack_from("<iBh", m, at)
            at += 7 + (16 if kind == 114 else 0)
            type_hash, at = m[at:at + 16], at + 16
            tree = at
            if self.has_trees:
                nodes, strings = struct.unpack_from("<ii", m, at)
                at += 8 + 24 * nodes + strings
            self.types.append((kind, type_hash, tree, at))
        count, at = number(at)
        self.objects = {}
        for _ in range(count):
            at = at + 3 & ~3
            path, start, length, kind = struct.unpack_from("<qIIi", m, at)
            self.objects[path] = (start, length, kind, at)
            at += 20
        count, at = number(at)
        for _ in range(count):
            at = (at + 4 + 3 & ~3) + 8
        count, at = number(at)
        self.externals = []
        for _ in range(count):
            _, at = text(at)
            at += 20
            path, at = text(at)
            self.externals.append(path)
        _, at = text(at)
        need(at == len(m), "Unread metadata in " + self.name)
        end = 0
        for start, length, *_ in sorted(self.objects.values()):
            need(not length or start >= end, "Objects on top of each other in " + self.name)
            end = max(end, start + length)
        need(self.data + end <= size, "Objects outside " + self.name)

    def kind(self, path):
        return self.types[self.objects[path][2]][0]

    def of(self, kind):
        return [path for path in self.objects if self.kind(path) == kind]

    def body(self, path):
        start, length, *_ = self.objects[path]
        return self.bundle.read(self.offset + self.data + start, length)

    def layout(self, path):
        """The type tree of an object, without UnityPy."""
        need(self.has_trees, "No type tree in " + self.name)
        index = self.objects[path][2]
        if index not in self.layouts:
            at = self.types[index][2]
            count, _ = struct.unpack_from("<ii", self.meta, at)
            need(0 < count <= MAX_COUNT, "Damaged type tree")
            strings, stack = at + 8 + 24 * count, []
            for i in range(count):
                _, level, flags, _, name, size, _, meta = struct.unpack_from("<HBBIIiiI", self.meta, at + 8 + 24 * i)
                if name >> 31:
                    name = COMMON_NAMES.get(name & 0x7FFFFFFF, "")
                else:
                    name = self.meta[strings + name:self.meta.index(b"\0", strings + name)].decode()
                node = Node(name, size, flags & 1, meta & 0x4000)
                need(level <= len(stack) and (level or not i), "Damaged type tree")
                del stack[level:]
                if stack:
                    stack[-1].children.append(node)
                    if [child.name for child in stack[-1].children] == ["size", "data"]:
                        stack[-1].array = True  # some tools write type trees without the mark
                stack.append(node)
            self.layouts[index] = stack[0]
        return self.layouts[index]

    def fields(self, path):
        """The body of an object and its fields as name -> (start, end, value)."""
        body = self.body(path)
        return body, self.layout(path).read(body, 0, None, self.room)[2]

    def links(self, path):
        """(place in the body, file, object) of every object this one names."""
        found, layout = [], self.layout(path)
        if layout.links():
            layout.read(self.body(path), 0, found, self.room)
        return found

    def _nodes(self, path):
        from UnityPy.helpers.TypeTreeNode import TypeTreeNode
        from UnityPy.streams import EndianBinaryReader
        need(self.has_trees, "No type tree in " + self.name)
        index = self.objects[path][2]
        if index not in self.trees:
            _, _, start, end = self.types[index]
            self.trees[index] = TypeTreeNode.parse_blob(EndianBinaryReader(self.meta[start:end], endian="<"), 17)
        return self.trees[index]

    def tree(self, path):
        """The object as UnityPy reads it. Only Shader conversion and the checks need this."""
        from UnityPy.helpers.TypeTreeHelper import read_typetree
        from UnityPy.streams import EndianBinaryReader
        body = self.body(path)
        return read_typetree(self._nodes(path), EndianBinaryReader(body, endian="<"), as_dict=True, byte_size=len(body))

    def write(self, path, tree):
        from UnityPy.helpers.TypeTreeHelper import write_typetree
        from UnityPy.streams import EndianBinaryWriter
        out = EndianBinaryWriter(endian="<")
        write_typetree(tree, self._nodes(path), out)
        return bytes(out.bytes)


def _metal(file, shaders):
    """New bodies for the Shader objects that have no Metal programs."""
    bodies, unknown = {}, []
    for path in file.of(SHADER):
        tree = file.tree(path)
        if METAL in tree["platforms"]:
            continue
        name = tree["m_ParsedForm"]["m_Name"]
        try:
            new = shaders and shaders.convert(tree)
        except ShaderNeeded:
            new = None
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from error
        if not new:
            unknown.append(name)
            continue
        need(METAL in new["platforms"] and new["m_ParsedForm"]["m_Name"] == name, "Unexpected shader " + name)
        bodies[path] = file.write(path, new)
    return bodies, unknown


def file_edits(file, bodies, target=IOS):
    """(offset in the unpacked stream, removed size, new bytes) for one serialized file."""
    edits = [(file.offset + file.platform_at, 4, struct.pack("<i", target))]
    extra = bytearray()
    for path, new in bodies.items():
        start, length, _, entry = file.objects[path]
        at = file.offset + file.data + start
        if len(new) > length:
            # The object table takes any position, so nothing else has to move.
            edits.append((at, length, bytes(length)))
            extra += bytes(-(file.size + len(extra)) % 16)
            start = file.size + len(extra) - file.data
            extra += new
        else:
            edits.append((at, length, new + bytes(length - len(new))))
        edits.append((file.offset + entry + 8, 8, struct.pack("<II", start, len(new))))
    if extra:
        extra += bytes(-len(extra) % 16)
        edits.append((file.offset + 4, 4, struct.pack(">I", file.size + len(extra))))
        edits.append((file.offset + file.size, 0, bytes(extra)))
    return edits, len(extra)


def _apply(data, start, edits):
    """The changed data in pieces."""
    data, out, at = memoryview(data), [], 0
    for offset, removed, new in edits:
        out += [data[at:offset - start], new]
        at = offset - start + removed
    return out + [data[at:]]


def _pack_block(data, flags, props, fast=False):
    kind = flags & 63
    if fast and kind == 1:
        size, packed = sum(map(len, data)), lzma_pack(data, props, True)
        if len(packed) < size:
            return packed, (size, len(packed), flags)
        kind = 0
    if not isinstance(data, bytes):
        data = b"".join(data)
    packed = lzma_pack(data, props) if kind == 1 else lz4_pack(data) if kind else data
    if len(packed) >= len(data):
        return data, (len(data), len(data), flags & ~63)
    return packed, (len(data), len(packed), flags)


def rebuild(bundle, edits, grown, fast=False):
    """New pack as a list of bytes and of (offset, size) pieces copied from the source."""
    edits.sort(key=lambda e: (e[0], e[1]))
    need(all(a[0] + a[1] <= b[0] for a, b in zip(edits, edits[1:])), "Overlapping edits")
    parts, blocks, i, count = [], [], 0, len(bundle.blocks)
    insertion = min((e[0] for e in edits if len(e[2]) != e[1]), default=None)
    while i < count:
        start, packed_at = bundle.where[i]
        size, packed, flags = bundle.blocks[i]
        end = start + size
        if insertion is not None and end >= insertion:
            break
        inside = []
        for offset, removed, new in edits:
            low, high = max(offset, start), min(offset + removed, end)
            if low < high:
                inside.append((low, high - low, new[low - offset:high - offset]))
        if not inside:
            parts.append((packed_at, packed))
        elif not flags & 63:
            at = start
            for offset, removed, new in inside:
                parts += [(packed_at + at - start, offset - at), new]
                at = offset + removed
            parts.append((packed_at + at - start, end - at))
        else:
            before = bundle.block(i)
            wanted, new = _apply(before, start, inside), None
            if flags & 63 != 1 and sum(e[1] for e in inside) <= 8:
                wanted = b"".join(wanted)
                new = lz4_poke(bundle.source.read(packed_at, packed), before, wanted)
            if new is None:
                new, (size, packed, flags) = _pack_block(wanted, flags, bundle.source.read(packed_at, 5), fast)
            parts.append(new)
        blocks.append((size, packed, flags))
        i += 1
    if i < count:
        # Everything after an insertion moves. Keep the blocks at Unity's own size.
        start = bundle.where[i][0]
        # A block that Unity could not pack does not decide for those behind it.
        like = next((j for j in range(i, count) if bundle.blocks[j][2] & 63), i) if fast else i
        flags, props = bundle.blocks[like][2], bundle.source.read(bundle.where[like][1], 5)
        moved = []
        for offset, removed, new in edits:
            if offset < start and removed == len(new):
                skip = min(removed, start - offset)
                offset, removed, new = offset + skip, removed - skip, new[skip:]
            if offset >= insertion or removed:
                need(offset >= start, "Edit across the insertion")
                moved.append((offset, removed, new))
        rest = _apply(bundle.read(start, bundle.size - start), start, moved)
        if flags & 63 in (2, 3):
            rest = b"".join(rest)
            rest = [rest[at:at + CHUNK] for at in range(0, len(rest), CHUNK)]
        else:
            rest = [rest]
        for chunk in rest:
            new, block = _pack_block(chunk, flags, props, fast)
            parts.append(new)
            blocks.append(block)
    nodes = []
    for index, (offset, size, flags, name) in enumerate(bundle.nodes):
        nodes.append((offset + sum(n for j, n in grown.items() if bundle.nodes[j][0] < offset), size + grown.get(index, 0), flags, name))
    if blocks == bundle.blocks and nodes == bundle.nodes:
        head = (0, bundle.start)
        return [head, *parts, (bundle.source.size - len(bundle.table), len(bundle.table))] if bundle.table_at_end else [head, *parts]
    table = bytearray(bundle.hash + struct.pack(">I", len(blocks)))
    for block in blocks:
        table += struct.pack(">IIH", *block)
    table += struct.pack(">I", len(nodes))
    for offset, size, flags, name in nodes:
        table += struct.pack(">QQI", offset, size, flags) + name.encode() + b"\0"
    kind = bundle.flags & 63
    packed = lzma_pack([bytes(table)] if fast else bytes(table), bundle.table, fast) if kind == 1 else lz4_pack(bytes(table)) if kind else bytes(table)
    head = len(bundle.head) + 20
    total = head + len(packed) + sum(block[1] for block in blocks)
    head = bundle.head + struct.pack(">QIII", total, len(packed), len(table), bundle.flags)
    return [head, *parts, packed] if bundle.table_at_end else [head, packed, *parts]


def _plan(source, shaders):
    if not source.bundle:
        return [(0, source.size)]
    bundle = Bundle(source)
    edits, grown, unknown = [], {}, []
    for file in bundle.files():
        need(file.platform in (ANDROID, IOS), f"Unexpected target platform {file.platform} in {file.name}")
        bodies, missing = _metal(file, shaders)
        unknown += missing
        if file.platform == IOS and not bodies:
            continue
        more, size = file_edits(file, bodies)
        edits += more
        if size:
            grown[file.index] = size
    if unknown:
        raise ShaderNeeded(unknown)
    return rebuild(bundle, edits, grown) if edits else [(0, source.size)]


def _write(source, parts, out):
    """Write the pieces behind the game's stream. The bytes that stay in place are copied raw."""
    digest, total = hashlib.sha256(), 0
    for part in parts:
        inside = isinstance(part, tuple)
        size = part[1] if inside else len(part)
        for at in range(0, size, PIECE):
            count = min(PIECE, size - at)
            if inside and (not source.bundle or source.encrypted and part[0] + at == total):
                data = source.raw(part[0] + at, count)
            else:
                data = crypt(source.read(part[0] + at, count) if inside else part[at:at + count], total)
            out.write(data)
            digest.update(data)
            total += count
    return digest.hexdigest(), total


def write_file(source, parts, destination):
    """The destination appears only when it is complete. Returns (sha256, size)."""
    destination = Path(destination)
    handle, name = tempfile.mkstemp(prefix=".sifac-ios-", dir=destination.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            result = _write(source, parts, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, destination)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return result


def to_ios(pack, *, shaders=None):
    """Android pack in, iOS pack out. Audio and images come back unchanged."""
    source, out = Source(io.BytesIO(pack)), io.BytesIO()
    _write(source, _plan(source, shaders), out)
    return out.getvalue()


def to_ios_file(source, destination, *, shaders=None):
    """The same for one stored pack, without holding it in memory. Returns (sha256, size)."""
    with open(source, "rb") as stream:
        source = Source(stream)
        return write_file(source, _plan(source, shaders), destination)


def repair_file(source, destination, *, shaders):
    """Mend the shaders of a stored iOS pack that ``shaders.repair`` wants to change.

    Returns (sha256, size) of the new pack, or None when nothing has to change and nothing was written.
    """
    with open(source, "rb") as stream:
        source = Source(stream)
        if not source.bundle:
            return None
        bundle, edits, grown = Bundle(source), [], {}
        for file in bundle.files():
            need(file.platform == IOS, f"{file.name} is not an iOS file")
            bodies = {}
            for path in file.of(SHADER):
                tree = file.tree(path)
                new = shaders.repair(tree)
                if new:
                    bodies[path] = file.write(path, new)
            if bodies:
                more, size = file_edits(file, bodies)
                edits += more
                if size:
                    grown[file.index] = size
        return write_file(source, rebuild(bundle, edits, grown), destination) if edits else None


def plain(pack):
    """The unpacked files of a pack by name, for the checks."""
    bundle = Bundle(Source(io.BytesIO(pack)))
    return {name: bundle.read(offset, size) for offset, size, _, name in bundle.nodes}
