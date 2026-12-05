"""Low-memory local QA replay of the pinned 0540 body from its X/Z lanes."""

import argparse
from hashlib import file_digest, sha256
from math import isfinite
import os
from pathlib import Path
from struct import Struct
from zipfile import ZipFile
from zlib import compress, decompressobj

from lz4 import block as lz4

from sifas_asset_crypto import decrypt_section_scalar


MAGIC = b"ELI0540XZ\x01"
PACKAGE_SHA = "1d7fdb8bfa2fab89e87fecb968de02f220e7d7a2f31ba39072a172cdd0cb01f5"
ENCRYPTED_SHA = "b0a36088624f89e63ec6cb5b07e922b1e0a3c5962a597144ca987a1857ec43a4"
OLD_BODY_SHA = "2f1afa734c96e886ff3fafad73bdc943ddd192bf0b20fb235726f7aec5658c57"
ALIGNED_BODY_SHA = "6499e20d7568af49dc57a8e5bce30a48c38717734ddbf2647a3f2b40886e1a29"
FRAMES, CURVES = 6644, 219
PAIR = Struct("<ff")
ROTATION = Struct("<4I")
RAW_SIZE = FRAMES * PAIR.size
MAX_PATCH_SIZE = 64 << 10
MAX_BODY_SIZE = 6 << 20
PREFIX = b"UnityFS\0\0\0\0\x065.x.x\x002018.4.23f1\0"
HEADER = Struct(">QIII")
BLOCK = Struct(">IIH")
COUNT = Struct(">I")
DENSE_HEADER = Struct("<IIffI").pack(FRAMES, CURVES, 60., 0., FRAMES * CURVES)
DENSE_START = 50708


def check(value, message):
    if not value:
        raise ValueError(message)


def _body_from_package(path):
    with path.open("rb") as source:
        check(file_digest(source, "sha256").hexdigest() == PACKAGE_SHA, "The original .7 package differs.")
        with ZipFile(source) as archive:
            item = archive.getinfo("payload/" + ENCRYPTED_SHA)
            check(0 < item.file_size <= MAX_BODY_SIZE, "The original pack size differs.")
            body = bytearray(archive.read(item))
    check(sha256(body).hexdigest() == ENCRYPTED_SHA, "The original encrypted body differs.")
    decrypt_section_scalar(body, 12345, 0, 0)
    check(sha256(body).hexdigest() == OLD_BODY_SHA, "The original .7 body differs.")
    return body


def _bundle(raw):
    check(raw.startswith(PREFIX) and len(raw) >= len(PREFIX) + HEADER.size, "Unexpected body bundle header.")
    size, packed_info, plain_info, flags = HEADER.unpack_from(raw, len(PREFIX))
    check(size == len(raw) and flags == 194 and 0 < packed_info < len(raw) and 0 < plain_info <= 1024,
          "Unexpected body bundle layout.")
    info = bytearray(lz4.decompress(raw[-packed_info:], uncompressed_size=plain_info))
    count, = COUNT.unpack_from(info, 16)
    check(count == 45 and len(info) >= 20 + count * BLOCK.size, "Unexpected body block count.")
    unpacked = bytearray()
    offset = len(PREFIX) + HEADER.size
    for i in range(count):
        plain, packed, mode = BLOCK.unpack_from(info, 20 + i * BLOCK.size)
        check(0 < plain <= 1 << 17 and 0 < packed <= plain and mode in (0, 2), "Unexpected body block.")
        chunk = raw[offset:offset + packed]
        data = lz4.decompress(chunk, uncompressed_size=plain) if mode else chunk
        check(len(data) == plain, "Unexpected body block length.")
        unpacked.extend(data)
        offset += packed
    check(offset == len(raw) - packed_info and len(unpacked) == 5876048
          and unpacked.find(DENSE_HEADER) == DENSE_START
          and unpacked.find(DENSE_HEADER, DENSE_START + 1) == -1,
          "The pinned dense body layout differs.")
    return unpacked, info, count


def _lz4(data):
    return lz4.compress(data, mode="high_compression", compression=9, store_size=False)


def _save_bundle(data, info, count):
    output = bytearray(PREFIX)
    output.extend(b"\0" * HEADER.size)
    offset = 0
    for i in range(count):
        record = 20 + i * BLOCK.size
        plain, _, _ = BLOCK.unpack_from(info, record)
        chunk = data[offset:offset + plain]
        candidate = _lz4(chunk)
        block, mode = (candidate, 2) if len(candidate) <= plain else (chunk, 0)
        BLOCK.pack_into(info, record, plain, len(block), mode)
        output.extend(block)
        offset += plain
    check(offset == len(data), "Body bundle block lengths differ.")
    packed_info = _lz4(info)
    output.extend(packed_info)
    HEADER.pack_into(output, len(PREFIX), len(output), len(packed_info), len(info), 194)
    return output


def _frame_offset(frame):
    return DENSE_START + len(DENSE_HEADER) + frame * CURVES * 4


def _create(aligned):
    with aligned.open("rb") as source:
        raw = source.read(MAX_BODY_SIZE + 1)
    check(len(raw) <= MAX_BODY_SIZE and sha256(raw).hexdigest() == ALIGNED_BODY_SHA,
          "The verified aligned body differs.")
    data, _, _ = _bundle(raw)
    pairs = bytearray(RAW_SIZE)
    for frame in range(FRAMES):
        offset = _frame_offset(frame)
        target = frame * PAIR.size
        # Typed Unity bindings verified these as Hips_Position X and Z (lanes 0 and 2).
        pairs[target:target + 4] = data[offset:offset + 4]
        pairs[target + 4:target + 8] = data[offset + 8:offset + 12]
    return MAGIC + sha256(pairs).digest() + compress(pairs, level=9)


def _read_patch(path):
    with path.open("rb") as source:
        packed = source.read(MAX_PATCH_SIZE + 1)
    offset = len(MAGIC) + 32
    check(offset < len(packed) <= MAX_PATCH_SIZE and packed.startswith(MAGIC), "Invalid 0540 horizontal patch.")
    inflater = decompressobj()
    pairs = inflater.decompress(packed[offset:], RAW_SIZE + 1)
    check(inflater.eof and not inflater.unused_data and not inflater.unconsumed_tail
          and len(pairs) == RAW_SIZE and sha256(pairs).digest() == packed[len(MAGIC):offset],
          "The 0540 horizontal patch is incomplete or changed.")
    return pairs


def _apply(package, pairs):
    data, info, count = _bundle(_body_from_package(package))
    for frame, (x, z) in enumerate(PAIR.iter_unpack(pairs)):
        check(isfinite(x) and isfinite(z), "A horizontal lane is not finite.")
        offset = _frame_offset(frame)
        source = frame * PAIR.size
        data[offset:offset + 4] = pairs[source:source + 4]
        data[offset + 8:offset + 12] = pairs[source + 4:source + 8]
        # The typed Hips quaternion occupies lanes 7–10. The 180° Y turn
        # swaps components and flips sign bits, including signed zero.
        turn = offset + 7 * 4
        qx, qy, qz, qw = ROTATION.unpack_from(data, turn)
        ROTATION.pack_into(data, turn, qz, qw, qx ^ 0x80000000, qy ^ 0x80000000)
    raw = _save_bundle(data, info, count)
    check(sha256(raw).hexdigest() == ALIGNED_BODY_SHA, "The reconstructed body does not match the approved output.")
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="action", required=True)
    create = subparsers.add_parser("create")
    create.add_argument("--aligned", type=Path, required=True)
    create.add_argument("--patch", type=Path, required=True)
    apply = subparsers.add_parser("apply")
    apply.add_argument("--package", type=Path, required=True)
    apply.add_argument("--patch", type=Path, required=True)
    apply.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "create":
        payload = _create(args.aligned)
        with args.patch.open("xb") as output:
            output.write(payload)
        print(f"{FRAMES} horizontal float pairs, {len(payload)} compressed patch bytes")
    else:
        payload = _apply(args.package, _read_patch(args.patch))
        with args.output.open("xb") as output:
            output.write(payload)
        print(f"Reconstructed {len(payload)} bytes, SHA-256 {ALIGNED_BODY_SHA}")


if __name__ == "__main__":
    main()
