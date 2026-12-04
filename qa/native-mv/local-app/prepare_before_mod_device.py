#!/usr/bin/env python3
"""Install QA override catalog files in the second disposable delivery device."""

import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import tarfile

from editor_before_mod_qa import installed_catalog_hashes
from editor_transport_qa import APP, Device, Editor, editor_socket, ensure, wait_for


SERIAL = "127.0.0.1:5556"
CATALOGS = "files/assets/db/gl"


def install_catalog_changes(device, source, names):
    files = " ".join(names)
    command = f"""set -eu
        umask 077
        test -s files/.payload-upgrade/current.json
        test ! -e files/.payload-upgrade/journal.json
        test -d {CATALOGS}
        test ! -L {CATALOGS}
        stage=$(mktemp -d files/.before-mod-fixture.XXXXXX)
        trap 'rm -rf -- "$stage"' EXIT
        tar -xf - -C "$stage"
        for name in {files}; do
          test -f "$stage/$name"
          test ! -L "$stage/$name"
          test -f {CATALOGS}/"$name"
          test ! -L {CATALOGS}/"$name"
          test ! -e {CATALOGS}/"$name-wal"
          test ! -e {CATALOGS}/"$name-journal"
        done
        for name in {files}; do
          chmod 600 "$stage/$name"
          mv -f "$stage/$name" {CATALOGS}/"$name"
        done"""
    endpoint = [*device.command, "shell", "-T", f"run-as {APP} sh -c {shlex.quote(command)}"]
    with subprocess.Popen(endpoint, stdin=subprocess.PIPE) as transfer:
        try:
            with tarfile.open(fileobj=transfer.stdin, mode="w|") as archive:
                for name in names:
                    path = source / name
                    ensure(path.is_file() and not path.is_symlink(), "The fixture contains a linked or missing database")
                    archive.add(path, arcname=name, recursive=False)
            transfer.stdin.close()
            ensure(transfer.wait(timeout=120) == 0, "The disposable app rejected the managed fixture catalogs")
        finally:
            if transfer.poll() is None:
                transfer.kill()


def prepare(device, source, fixture):
    ensure(device.run("shell", "id", "-u").strip() == "0" and
           device.platform()["abi"] == "arm64-v8a" and not device.run("reverse", "--list").strip(),
           "The disposable ARM64 delivery device has unexpected privileges or connections")
    ensure(not device.pid(), "The disposable app was already running before fixture setup")
    names = fixture["changedCatalogs"]
    ensure("masterdata.db" in names and "asset_a_en.db" in names and len(names) == len(set(names)) and
           all(re.fullmatch(r"(?:masterdata|asset_[ai]_(?:en|ko|zh))\.db", name) for name in names),
           "The fixture changed files outside the managed Global catalog set")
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
    expected = fixture["sourceCatalogSha256"]
    actual = installed_catalog_hashes(device, expected)
    ensure(all(actual[name] == expected[name] for name in actual),
           "The unpacked app's ordinary catalogs do not match the exact tested APK payload")
    install_catalog_changes(device, source, names)
    expected = fixture["canonicalCatalogSha256"]
    actual = installed_catalog_hashes(device, expected)
    ensure(all(actual[name] == expected[name] for name in actual),
           "The disposable managed fixture did not reach the app's canonical catalog paths")
    return {"installedFromCandidateApk": fixture["sourceApkSha256"], "disposableSerial": SERIAL,
            "changedCatalogs": names, "appOwnedCatalogSha256": actual}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-root", required=True, type=Path)
    parser.add_argument("--fixture", required=True, type=Path)
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    result = prepare(Device("adb", SERIAL, isolated_editor=True), args.fixture_root / "assets/db/gl", fixture)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
