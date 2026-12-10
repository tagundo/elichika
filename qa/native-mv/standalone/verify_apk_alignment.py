"""Verify the signed candidate's exact APK member payloads and local ZIP alignment."""

import argparse
import json
from pathlib import Path
from struct import unpack
from zipfile import ZIP_STORED, ZipFile

from assemble_diffusion_apk import (EDITIONS, HELPER, MANIFEST, _SIGNATURE, digest, helper_alignment,
                                    member_digest, release_manifest)
from client_build_version import BuildVersion
from client_metadata import android_manifest_versions


def verify_apks(base, signed, helper_sha, build, edition="GL"):
    base_sha = EDITIONS[edition][0]
    if digest(base) != base_sha:
        raise ValueError("The official base APK differs from its reviewed digest.")
    with ZipFile(base) as donor, ZipFile(signed) as candidate, signed.open("rb") as raw:
        names = [entry.filename for entry in donor.infolist() if not _SIGNATURE.fullmatch(entry.filename)]
        entries = [entry for entry in candidate.infolist() if not _SIGNATURE.fullmatch(entry.filename)]
        replacements = [entry.filename for entry in entries]
        manifest = release_manifest(donor, build, edition)
        if (names != replacements or len(candidate.namelist()) != len(set(candidate.namelist())) or
            member_digest(candidate, HELPER) != helper_sha or candidate.read(MANIFEST) != manifest):
            raise ValueError("The candidate membership, manifest or native helper changed after signing.")
        native_stored = 0
        for entry in entries:
            name = entry.filename
            if entry.compress_type != donor.getinfo(name).compress_type:
                raise ValueError("The stored/compressed APK layout changed.")
            if name not in (HELPER, MANIFEST) and member_digest(donor, name) != member_digest(candidate, name):
                raise ValueError("An original member differs after signing.")
            if entry.compress_type == ZIP_STORED:
                raw.seek(entry.header_offset)
                header = raw.read(30)
                if header[:4] != b"PK\x03\x04":
                    raise ValueError("Invalid local APK ZIP member.")
                filename_bytes, extra_bytes = unpack("<HH", header[26:30])
                offset = entry.header_offset + 30 + filename_bytes + extra_bytes
                boundary = 16384 if name.startswith("lib/") and name.endswith(".so") else 4
                if offset % boundary:
                    raise ValueError(f"The exact APK member {name} is not aligned to {boundary} bytes.")
                if boundary == 16384:
                    native_stored += 1
        with candidate.open(HELPER) as helper:
            native_alignment = helper_alignment(helper.read(2 * 1024 * 1024 + 1))
        helper_stored = candidate.getinfo(HELPER).compress_type == ZIP_STORED
    return {"edition": edition, "baseSha256": base_sha, "helperSha256": helper_sha, "apkSha256": digest(signed),
            "unchangedMembers": len(names) - 2, "changedMembers": [MANIFEST, HELPER],
            "pageAlignedStoredNativeMembers": native_stored, "helperElfLoadAlignment": native_alignment,
            "helperZipStored": helper_stored, **android_manifest_versions(manifest)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--signed", type=Path, required=True)
    parser.add_argument("--helper-sha256", required=True)
    parser.add_argument("--build", type=BuildVersion.parse, required=True)
    parser.add_argument("--edition", choices=sorted(EDITIONS), default="GL")
    options = parser.parse_args()
    print(json.dumps(verify_apks(options.base, options.signed, options.helper_sha256, options.build, options.edition),
                     indent=2))
