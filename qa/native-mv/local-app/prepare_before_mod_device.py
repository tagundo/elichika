#!/usr/bin/env python3
"""Install QA override catalog files in the second disposable delivery device."""

import argparse
from functools import partial
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from editor_before_mod_qa import installed_catalog_hashes, managed_pack_name, verify_installed_managed_pack
from editor_transport_qa import APP, Device, Editor, editor_socket, ensure, wait_for

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from original_before_mod_fixture import copied_catalogs, digest, stage_fixture
import payload_revision


SERIAL = "127.0.0.1:5556"
RELATIVE_CATALOGS = "assets/db/gl"
CATALOGS = "files/" + RELATIVE_CATALOGS
DESCRIPTOR = "files/.payload-upgrade/current.json"
JOURNAL = "files/.payload-upgrade/journal.json"


def app_command(script):
    return f"run-as {APP} sh -c {shlex.quote(script)}"


def signed_payload(device, apk, expected_sha):
    ensure(re.fullmatch(r"[0-9a-f]{64}", expected_sha) and digest(apk) == expected_sha,
           "The local comparison APK does not match the exact signed candidate")
    paths = device.run("shell", "pm", "path", APP).splitlines()
    prefix = "package:"
    ensure(len(paths) == 1 and paths[0].startswith(prefix), "The disposable app must be installed from one exact APK")
    installed = paths[0][len(prefix):]
    ensure(re.fullmatch(r"/data/app/[A-Za-z0-9._~+/=-]+/base\.apk", installed) and
           ".." not in PurePosixPath(installed).parts, "Unexpected disposable Android base APK path")
    checksum = device.run("shell", f"sha256sum {shlex.quote(installed)}", timeout=90).split()
    ensure(checksum == [expected_sha, installed], "The physically installed APK differs from the signed candidate")

    with ZipFile(apk) as archive:
        raw_manifest = archive.read(payload_revision.MANIFEST_ASSET)
        manifest = payload_revision.parse_manifest(raw_manifest)
        bundled = {}
        for path in copied_catalogs(Path(RELATIVE_CATALOGS)):
            key = path.as_posix()
            expected = manifest["files"].get(key)
            entry = archive.getinfo(f"assets/payload/{key}")
            ensure(expected and entry.file_size == expected["bytes"], f"The signed payload is missing catalog {path.name}")
            with archive.open(entry) as stream:
                ensure(hashlib.file_digest(stream, "sha256").hexdigest() == expected["sha256"],
                       f"The signed APK entry does not match the bundled catalog manifest: {path.name}")
            bundled[path.name] = expected["sha256"]
    return manifest, bundled, hashlib.sha256(raw_manifest).hexdigest()


def verify_installed_payload(device, manifest):
    script = f"""set -e
        test -s {DESCRIPTOR}
        test ! -L {DESCRIPTOR}
        test ! -e {JOURNAL}
        test ! -L {JOURNAL}
        test ! -L files/installed_version
        test "$(wc -c < {DESCRIPTOR})" -le {payload_revision.MAX_METADATA_BYTES}
        cat files/installed_version
        printf '\\n'
        cat {DESCRIPTOR}"""
    version, separator, text = device.run("shell", "-T", app_command(script)).partition("\n")
    descriptor = json.loads(text)
    expected = {name: record for name, record in manifest["files"].items() if payload_revision._is_database(name)}
    ensure(separator and version == manifest["revision"] and descriptor.get("payload_version") == version and
           descriptor.get("contract_version") == 1 and descriptor.get("baseline_format") == 1 and
           descriptor.get("baseline_index") == ".payload-upgrade/baseline.sqlite" and
           descriptor.get("jp_global_algorithm") == manifest["jp_global_algorithm"] and
           descriptor.get("incoming_databases") == expected,
           "The completed installed payload receipt does not match the signed APK database inputs")
    return descriptor


def capture_catalogs(device, destination, hashes):
    files = " ".join(hashes)
    script = f"""set -eu
        cd {CATALOGS}
        for name in {files}; do
          test -f "$name"
          test ! -L "$name"
          for suffix in -wal -shm -journal; do
            test ! -e "$name$suffix"
            test ! -L "$name$suffix"
          done
        done
        exec tar -cf - {files}"""
    destination.mkdir(parents=True)
    with subprocess.Popen([*device.command, "exec-out", app_command(script)], stdout=subprocess.PIPE) as transfer:
        captured = set()
        try:
            with tarfile.open(fileobj=transfer.stdout, mode="r|") as archive:
                for member in archive:
                    ensure(member.isfile() and member.name in hashes and member.name not in captured and
                           0 < member.size <= payload_revision.MAX_FILE_BYTES, "The stopped app returned an invalid catalog capture")
                    path = destination / member.name
                    with archive.extractfile(member) as source, path.open("xb") as output:
                        shutil.copyfileobj(source, output)
                    ensure(digest(path) == hashes[member.name], f"The app catalog changed during capture: {member.name}")
                    captured.add(member.name)
            ensure(transfer.wait(timeout=120) == 0 and captured == hashes.keys(), "The stopped app did not provide all catalogs")
        finally:
            if transfer.poll() is None:
                transfer.kill()


def install_catalog_changes(device, source, names, pack, motion=None):
    files = " ".join(names)
    pack_name = managed_pack_name(pack)
    motion_path = None
    validate_motion = publish_motion = ""
    if motion is not None:
        asset = motion["assetId"]
        ensure(type(asset) is int and 0 < asset <= 0x7fffffff, "Invalid stage motion asset identity")
        motion_name = f"{asset}.bin"
        motion_folder = "files/native-stage-motion"
        motion_path = source / "native-stage-motion" / motion_name
        ensure(motion_path.is_file() and not motion_path.is_symlink() and motion_path.stat().st_size == motion["bytes"]
               and digest(motion_path) == motion["sha256"], "The stage motion sidecar is missing or changed")
        validate_motion = f"""test -f "$stage/{motion_name}"
        test ! -L "$stage/{motion_name}"
        mkdir -p {motion_folder}
        test ! -L {motion_folder}
        test ! -e {motion_folder}/{motion_name}
        test ! -L {motion_folder}/{motion_name}"""
        publish_motion = f"""chmod 600 "$stage/{motion_name}"
        mv "$stage/{motion_name}" {motion_folder}/{motion_name}"""
    command = f"""set -eu
        umask 077
        test -s {DESCRIPTOR}
        test ! -e {JOURNAL}
        test -d {CATALOGS}
        test ! -L {CATALOGS}
        mkdir -p files/static
        test ! -L files/static
        test ! -e files/static/{pack_name}
        test ! -L files/static/{pack_name}
        stage=$(mktemp -d files/.before-mod-fixture.XXXXXX)
        trap 'rm -rf -- "$stage"' EXIT
        tar -xf - -C "$stage"
        test -f "$stage/{pack_name}"
        test ! -L "$stage/{pack_name}"
        {validate_motion}
        for name in {files}; do
          test -f "$stage/$name"
          test ! -L "$stage/$name"
          test -f {CATALOGS}/"$name"
          test ! -L {CATALOGS}/"$name"
          test ! -e {CATALOGS}/"$name-wal"
          test ! -e {CATALOGS}/"$name-journal"
        done
        chmod 600 "$stage/{pack_name}"
        mv "$stage/{pack_name}" files/static/{pack_name}
        for name in {files}; do
          chmod 600 "$stage/$name"
          mv -f "$stage/$name" {CATALOGS}/"$name"
        done
        {publish_motion}"""
    endpoint = [*device.command, "shell", "-T", app_command(command)]
    with subprocess.Popen(endpoint, stdin=subprocess.PIPE) as transfer:
        try:
            with tarfile.open(fileobj=transfer.stdin, mode="w|") as archive:
                for name in names:
                    path = source / RELATIVE_CATALOGS / name
                    ensure(path.is_file() and not path.is_symlink(), "The fixture contains a linked or missing database")
                    archive.add(path, arcname=name, recursive=False)
                generated = source / "static" / pack_name
                ensure(generated.is_file() and not generated.is_symlink() and generated.stat().st_size == pack["bytes"] and
                       digest(generated) == pack["sha256"], "The fixture's managed edited pack is missing or changed")
                archive.add(generated, arcname=pack_name, recursive=False)
                if motion_path is not None:
                    archive.add(motion_path, arcname=motion_path.name, recursive=False)
            transfer.stdin.close()
            ensure(transfer.wait(timeout=120) == 0, "The disposable app rejected the managed fixture catalogs")
        finally:
            if transfer.poll() is None:
                transfer.kill()


def prepare(device, apk, expected_sha, fixture_root, receipt_path, stock_pack, *, build_fixture=stage_fixture):
    ensure(device.run("shell", "id", "-u").strip() == "0" and
           device.platform()["abi"] == "arm64-v8a" and not device.run("reverse", "--list").strip(),
           "The disposable ARM64 delivery device has unexpected privileges or connections")
    ensure(not device.pid(), "The disposable app was already running before fixture setup")
    manifest, bundled, manifest_sha = signed_payload(device, apk, expected_sha)
    device.launch_editor()
    try:
        pid = wait_for("the disposable Android app process", device.pid, 60)
        x, y = wait_for("the Android 3D MV tab", device.tab_position, 90)
        device.run("shell", "input", "tap", str(x), str(y))
        with device.devtools(pid) as port:
            address = wait_for("the MV editor after app-owned payload installation", lambda: editor_socket(port), 250)
            editor = Editor(device, pid, port, address)
            try:
                wait_for("the unpacked editor's real MV picker", lambda: editor.visible("#mv-import-game"), 30)
            finally:
                editor.close()
    finally:
        device.run("shell", "am", "force-stop", APP)
    wait_for("the disposable app to stop before catalog replacement", lambda: not device.pid(), 15)
    ensure(device.renderer_pid(pid) is None, "The disposable Unity worker started during fixture setup")
    official = verify_installed_payload(device, manifest)
    initialized = installed_catalog_hashes(device, bundled)
    with TemporaryDirectory(prefix="before-mod-initialized-") as temporary:
        captured = Path(temporary)
        capture_catalogs(device, captured / RELATIVE_CATALOGS, initialized)
        fixture = build_fixture(captured, fixture_root, stock_pack)
    names = fixture["changedCatalogs"]
    ensure(fixture["sourceCatalogSha256"] == initialized and
           "masterdata.db" in names and "asset_a_en.db" in names and len(names) == len(set(names)) and
           all(re.fullmatch(r"(?:masterdata|asset_[ai]_(?:en|ko|zh))\.db", name) for name in names),
           "The fixture did not match the actual initialized Global catalog snapshot")
    fixture.update({"sourceApkSha256": expected_sha, "signedPayloadRevision": manifest["revision"],
                    "signedPayloadManifestSha256": manifest_sha, "signedCatalogSha256": bundled,
                    "initializedCatalogsDifferingFromBundled": [name for name in initialized if initialized[name] != bundled[name]]})
    with receipt_path.open("x", encoding="utf-8") as receipt:
        json.dump(fixture, receipt, indent=2, sort_keys=True)
        receipt.write("\n")
    ensure(installed_catalog_hashes(device, initialized) == initialized,
           "The stopped app's initialized catalogs changed before fixture installation")
    pack = fixture["managedPack"]
    install_catalog_changes(device, fixture_root, names, pack, fixture.get("stageMotion"))
    verify_installed_managed_pack(device, pack)
    expected = fixture["canonicalCatalogSha256"]
    actual = installed_catalog_hashes(device, expected)
    ensure(actual == expected and verify_installed_payload(device, manifest) == official,
           "The disposable managed fixture did not reach the app's canonical catalog paths")
    return {"installedFromCandidateApk": expected_sha, "disposableSerial": device.command[-1],
            "signedPayloadRevision": manifest["revision"], "signedPayloadManifestSha256": manifest_sha,
            "officialInputsMatchApk": True, "fixtureUsesInitializedCatalogs": True,
            "changedCatalogs": names, "appOwnedCatalogSha256": actual, "managedPack": pack}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", required=True, type=Path)
    parser.add_argument("--apk-sha256", required=True)
    parser.add_argument("--fixture-root", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--stock-pack", required=True, type=Path)
    parser.add_argument("--serial", default=SERIAL)
    parser.add_argument("--stage-scene", action="store_true",
                        help="Use only the pinned stock scene admission fixture.")
    synthetic = parser.add_mutually_exclusive_group()
    synthetic.add_argument("--synthetic-stage-mesh", action="store_true",
                           help="Use authored QA geometry inside the pinned stage scene.")
    synthetic.add_argument("--synthetic-stage-rig", action="store_true",
                           help="Use an authored articulated QA stage inside the pinned scene.")
    synthetic.add_argument("--synthetic-stage-material", action="store_true",
                           help="Use authored stage material curves on the approved QA scene.")
    synthetic.add_argument("--synthetic-stage-laser", action="store_true",
                           help="Use an authored dynamic laser beam on the approved QA scene.")
    args = parser.parse_args()
    build_fixture = stage_fixture
    if args.stage_scene:
        from stage_scene_fixture import stage_fixture as build_fixture
        if args.synthetic_stage_mesh:
            build_fixture = partial(build_fixture, synthetic_mesh=True)
        elif args.synthetic_stage_rig:
            build_fixture = partial(build_fixture, synthetic_rig=True)
        elif args.synthetic_stage_material:
            build_fixture = partial(build_fixture, synthetic_material=True)
        elif args.synthetic_stage_laser:
            build_fixture = partial(build_fixture, synthetic_laser=True)
    elif args.synthetic_stage_mesh or args.synthetic_stage_rig or args.synthetic_stage_material or args.synthetic_stage_laser:
        parser.error("Synthetic stage geometry requires --stage-scene")
    result = prepare(Device("adb", args.serial, isolated_editor=True), args.apk, args.apk_sha256,
                     args.fixture_root, args.fixture, args.stock_pack, build_fixture=build_fixture)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
