"""Update the exact GL or JP client APK helper and its Android build identity."""

import argparse
from copy import copy
from hashlib import file_digest, sha256
import json
from pathlib import Path
import re
from shutil import copyfileobj
from struct import pack, unpack_from
from zipfile import ZIP_STORED, ZipFile

from client_build_version import BuildVersion
from client_metadata import android_manifest_versions, update_android_manifest


# The exact published, officially signed client APK that each edition updates.
EDITIONS = {
    "GL": ("cbb589db6c0cad6680c7c1b86d4d423ffa12218a625be480bbcced5d832f0924", "2026.11.27.1"),
    "JP": ("ed25b874a684ed3122c065b50ce972d61746632a5102cd5e9ad10ea894174770", "2026.12.03.2"),
}
BASE_APK_SHA, BASE_VERSION = EDITIONS["GL"]
HELPER = "lib/arm64-v8a/libfovmod.so"
MANIFEST = "AndroidManifest.xml"
_SIGNATURE = re.compile(r"\AMETA-INF/(?:MANIFEST\.MF|[^/]+\.(?:SF|RSA|DSA|EC))\Z", re.IGNORECASE)
_BLOCK = 128 * 1024


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def member_digest(archive, name):
    with archive.open(name) as stream:
        return file_digest(stream, "sha256").hexdigest()


def require(valid, message):
    if not valid:
        raise ValueError(message)


def align_stored(target, donor):
    entry = copy(donor)
    if entry.compress_type != ZIP_STORED:
        return entry
    boundary = 16384 if entry.filename.startswith("lib/") and entry.filename.endswith(".so") else 4
    offset = target.fp.tell() + 30 + len(entry.filename.encode("utf-8")) + len(entry.extra)
    gap = -offset % boundary
    if gap:
        if gap < 4:
            gap += boundary
        entry.extra += pack("<HH", 0xd935, gap - 4) + bytes(gap - 4)
        require(len(entry.extra) <= 65535, "The ZIP alignment extra field is too large.")
    return entry


def release_manifest(archive, build, edition="GL"):
    entry = archive.getinfo(MANIFEST)
    require(0 < entry.file_size <= 256 * 1024, f"The original {edition} manifest has an unsupported size.")
    original = archive.read(entry)
    base_build = BuildVersion.parse(EDITIONS[edition][1])
    require(build > base_build and android_manifest_versions(original) == {
        "versionCode": base_build.android_version_code, "versionName": base_build.android_version_name,
    }, f"Expected a version increase from the exact published {edition} build.")
    return update_android_manifest(original, build)


def helper_alignment(data):
    require(64 <= len(data) <= 2 * 1024 * 1024 and data[:7] == b"\x7fELF\x02\x01\x01" and
            unpack_from("<HH", data, 16) == (3, 183), "The helper must be an ELF64 little-endian Android ARM64 shared library.")
    table = unpack_from("<Q", data, 32)[0]
    entry_size, entries = unpack_from("<HH", data, 54)
    require(entry_size == 56 and 1 <= entries <= 64 and table + entry_size * entries <= len(data),
            "The helper has an invalid ELF program table.")
    alignments = []
    for index in range(entries):
        kind, _, offset, vaddr, _, size, memory, alignment = unpack_from("<IIQQQQQQ", data, table + entry_size * index)
        if kind == 1:
            require(size <= memory and offset + size <= len(data) and alignment >= 16384 and
                    alignment & (alignment - 1) == 0 and offset % alignment == vaddr % alignment,
                    "The helper has an unsupported ELF load segment alignment.")
            alignments.append(alignment)
    require(alignments, "The helper contains no ELF load segments.")
    return min(alignments)


def repack(base, helper, output, helper_sha, build, edition="GL"):
    base_sha = EDITIONS[edition][0]
    require(digest(base) == base_sha, f"The original signed {edition} client APK differs from the verified build.")
    require(helper.is_file() and not helper.is_symlink() and 64 <= helper.stat().st_size <= 2 * 1024 * 1024,
            "The selected helper is not an Android ELF input.")
    helper_bytes = helper.read_bytes()
    require(sha256(helper_bytes).hexdigest() == helper_sha, "The selected ARM64 helper differs from its reviewed digest.")
    native_alignment = helper_alignment(helper_bytes)
    with ZipFile(base) as source:
        expected = [entry for entry in source.infolist() if not _SIGNATURE.fullmatch(entry.filename)]
        names = [entry.filename for entry in expected]
        require(len(names) == len(set(names)) and {HELPER, MANIFEST} <= set(names),
                "The APK has duplicate or missing member names.")
        manifest = release_manifest(source, build, edition)
        with ZipFile(output, "x") as target:
            for entry in expected:
                aligned = align_stored(target, entry)
                if entry.filename in (HELPER, MANIFEST):
                    with target.open(aligned, "w") as destination:
                        destination.write(helper_bytes if entry.filename == HELPER else manifest)
                    continue
                with source.open(entry) as stream, target.open(aligned, "w") as destination:
                    copyfileobj(stream, destination, _BLOCK)
        with ZipFile(output) as rebuilt:
            require(rebuilt.namelist() == names and member_digest(rebuilt, HELPER) == helper_sha and
                    rebuilt.read(MANIFEST) == manifest, "The repack changed its expected manifest, layout or helper.")
            require(all(member_digest(source, name) == member_digest(rebuilt, name)
                        for name in names if name not in (HELPER, MANIFEST)), "An original game resource changed during repack.")
    return {"edition": edition, "baseSha256": base_sha, "helperSha256": helper_sha, "outputSha256": digest(output),
            "unchangedMembers": len(names) - 2, "helperElfLoadAlignment": native_alignment,
            **android_manifest_versions(manifest)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--helper", type=Path, required=True)
    parser.add_argument("--helper-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build", type=BuildVersion.parse, required=True)
    parser.add_argument("--edition", choices=sorted(EDITIONS), default="GL")
    args = parser.parse_args()
    require(re.fullmatch(r"[a-f0-9]{64}", args.helper_sha256) is not None, "A complete helper SHA-256 is required.")
    print(json.dumps(repack(args.base, args.helper, args.output, args.helper_sha256, args.build, args.edition), indent=2))


if __name__ == "__main__":
    main()
