"""Prepare GL Android SIFAC timeline fixes offline, before packaging Elichika.

Run with the path to assets/sifac-android.json, a folder containing the
original timeline packs named by song code, the Elichika source directory,
and a NEW output directory. Requires lz4. No network access or APK signing.
Use the resulting asset and pins.patch together. Existing inputs stay intact.
"""
import argparse
import base64
import difflib
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

import lz4.block as lz

# Byte offsets in the serialized Unity file from the two MemberGazeClip
# objects verified by the type tree. Only accept audited manifests.
FIRST = {
    '0220': 430328, '0230': 429128, '0240': 425720, '0590': 434520,
    '0600': 417432, '1220': 423320, '1230': 420992, '1240': 409464,
    '1900': 453768, '1910': 456480, '1930': 461376, '1940': 458520,
}
BANKS = (
    '70fb612a7f05ace964c589fc07b985597d87944edd9e36accb8c97eeeaaf2ea6',
    'ad642ad1922dba17dcfd3a7a8f35e2ae0c93ceb64b9d517025e1922f6349220c',
)


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def compact(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def unpack(value):
    return zlib.decompress(base64.b64decode(value, validate=True))


def pack(data):
    return base64.b64encode(zlib.compress(data, 9)).decode()


def read_piece(source, op):
    if isinstance(op, str):
        return base64.b64decode(op, validate=True)
    start, length = op
    need(0 <= start < start + length <= len(source), 'invalid source interval')
    return source[start:start+length]


def rebuild(source, operations):
    return b''.join(read_piece(source, op) for op in operations)


def splice(source, operations, edits):
    """Keep all copy commands outside the changed intervals."""
    pieces = []
    cursor = 0
    for op in operations:
        data = read_piece(source, op)
        pieces.append((cursor, cursor + len(data), op, data))
        cursor += len(data)
    result = []

    def emit(data):
        if data:
            result.append(base64.b64encode(data).decode())

    def keep(left, right):
        for lo, hi, op, data in pieces:
            i, j = max(left, lo) - lo, min(right, hi) - lo
            if i < j:
                if isinstance(op, str):
                    emit(data[i:j])
                else:
                    result.append([op[0] + i, j - i])

    at = 0
    for i, j, replacement in edits:
        need(at <= i < j <= cursor, 'overlapping edits')
        keep(at, i)
        emit(replacement)
        at = j
    keep(at, cursor)
    return result


def repair(song, source, ops):
    raw = rebuild(source, ops)
    size, packed, length, flags = struct.unpack_from('>QIII', raw, 30)
    need(raw.startswith(b'UnityFS\0') and flags == 194 and size == len(raw), 'unexpected bundle')
    directory = bytearray(lz.decompress(raw[-packed:], uncompressed_size=length))
    count, = struct.unpack_from('>I', directory, 16)
    need(directory[:16] == bytes(16) and count > 3, 'unexpected directory')
    table = list(struct.iter_unpack('>IIH', directory[20:20 + count * 10]))
    offset = sum(t[0] for t in table[:3])
    pos = 50 + sum(t[1] for t in table[:3])
    full, old, mode = table[3]
    need(mode in (2, 3) and 50 + sum(t[1] for t in table) + packed == size, 'unexpected blocks')
    compressed = raw[pos:pos + old]
    block = bytearray(lz.decompress(compressed, uncompressed_size=full))
    for i, target in enumerate((38, 39)):
        at = FIRST[song] + 1392 * i - offset
        need(64 <= at <= full - 12 and block[at-32:at-11] == b'MemberGazeClip(Clone)', 'wrong clip')
        need(block[at:at+12] == struct.pack('<IIf', 1, target, 1.0), 'wrong split override')
        block[at] = 0
    updated = lz.compress(bytes(block), store_size=False)
    struct.pack_into('>I', directory, 20 + 3 * 10 + 4, len(updated))
    tail = lz.compress(bytes(directory), store_size=False)
    header = struct.pack('>QI', size - old - packed + len(updated) + len(tail), len(tail))
    # Retain common compressed data instead of embedding a new full timeline.
    left = 0
    right = 0
    limit = min(len(updated), old)
    while left < limit and compressed[left] == updated[left]:
        left += 1
    while right < limit - left and compressed[-1-right] == updated[-1-right]:
        right += 1
    if left + right == limit:
        left = right = 0
    return splice(source, ops, [
        (30, 42, header),
        (pos + left, pos + old - right, updated[left:len(updated)-right]),
        (size - packed, size, tail),
    ])


def version(rows, key):
    files = sorted((n, sz) for k, n, sz, *_ in rows if k == key)
    body = ''.join(f'{n}\0{sz}\n' for n, sz in files)
    return [hashlib.sha1(body.encode()).hexdigest(), len(files)]


def replace(t, song, path, before, after, oldsize, size):
    timeline, = [r for r in t['live_timeline'][1] if r[0] == path]
    need((timeline[1], timeline[3]) == (before, oldsize), 'timeline mismatch')
    row, = [r for r in t['m_asset_pack'][1] if r[0] == before]
    mapping = t['m_asset_package_mapping'][1]
    links = [r for r in mapping if r[1] == before]
    keys = {f'live:{93000 + int(song)}{i:02}' for i in (1, 2, 3)}
    need(len(links) == 3 and {r[0] for r in links} == keys, 'wrong package set')
    for link in links:
        key = link[0]
        pkg, = [r for r in t['m_asset_package'][1] if r[0] == key]
        need(link[2] == oldsize and pkg[1:] == version(mapping, key), 'package mismatch')
        link[1:3] = [after, size]
        pkg[1:] = version(mapping, key)
    timeline[1], timeline[3], row[0] = after, size, after


def pins(root, raw, new, previous, current):
    changes = {
        'sifac_android_data.py': [(sha(raw), sha(new)), (str(len(raw)), str(len(new)))],
        'sifac_common.py': [(previous, current)],
    }
    patch = []
    for filename, pairs in changes.items():
        name = 'adminui/tools/' + filename
        old = text = (root / name).read_text()
        for a, b in pairs:
            need(text.count(a) == 1, 'source pin mismatch in ' + name)
            text = text.replace(a, b)
        patch.extend(difflib.unified_diff(old.splitlines(True), text.splitlines(True), 'a/'+name, 'b/'+name))
    return ''.join(patch)


def build(asset, timelines, root, out):
    raw = asset.read_bytes()
    need(sha(raw) in BANKS, 'unreviewed bank or patch already applied')
    sys.path.insert(0, str(root.resolve()))
    from live_install_core import encrypt_bytes
    bank = json.loads(raw)
    original = unpack(bank['catalog'])
    info = json.loads(original)
    need(original == compact(info), 'unexpected catalog encoding')
    gaze = json.loads(unpack(bank['gaze']))
    for song in FIRST:
        path, old, before, digest, size, ops = gaze[song]
        data = (timelines / song).read_bytes()
        need(info['files']['static/'+old][2:] == [sha(data), len(data)], 'wrong input '+song)
        source = encrypt_bytes(data)
        existing = encrypt_bytes(rebuild(source, ops))
        need(len(existing) == size and sha(existing) == digest, 'unexpected timeline '+song)
        ops = repair(song, source, ops)
        plain = rebuild(source, ops)
        digest = sha(encrypt_bytes(plain))
        after = 'mvstudio_' + digest[:16] + '_' + sha(plain)[:12]
        for lang in ('ko', 'en', 'zh'):
            replace(info['tables']['asset_a_'+lang+'.db'], song, path, before, after, size, len(plain))
        gaze[song] = [path, old, after, digest, len(plain), ops]
    current = compact(info)
    bank['catalog'] = pack(current)
    bank['gaze'] = pack(compact(gaze))
    need(sha(original) not in bank['revisions'], 'duplicate catalog revision')
    bank['revisions'].append(sha(original))
    new = json.dumps(bank, separators=(',', ':')).encode()
    patch = pins(root, raw, new, sha(original), sha(current))
    out.mkdir(exist_ok=False)
    (out / 'sifac-android.json').write_bytes(new)
    (out / 'pins.patch').write_text(patch)
    print('catalog', sha(current), 'manifest', sha(new), len(new))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('asset', 'timelines', 'root', 'out'):
        parser.add_argument(arg, type=Path)
    a = parser.parse_args()
    build(a.asset, a.timelines, a.root, a.out)
