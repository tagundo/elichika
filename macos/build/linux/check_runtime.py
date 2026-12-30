#!/usr/bin/env python3
"""Run the packaged Python entry of a built Elichika.app on Linux, with a Linux build of the same server.

The files are the app's own: its Python sources, server data, SIFAC data and tools. Only the machine code
differs: the interpreter is the Linux build of the same Python release, and the server is compiled for
Linux from the same commit. This does not run the app window, the Mac interpreter or the Mac server.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from unittest import mock
import urllib.error
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2] / "qa/native-mv/server")]

from common import BUILD_ROOT, extract_python, require, run, sha256, source_identity, verified_download, write_json
import probe_protocol

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch(url, *, body=None, headers=None, timeout=30):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers={**({"Content-Type": "application/json"} if data else {}), **(headers or {})})
    try:
        with OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read()


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def linux_python(repo, downloads, target):
    """The Linux build of the app's Python with the same package versions and the same UnityPy patch."""
    if target.exists():
        return target / "bin/python3"
    extract_python(verified_download(json.loads((HERE / "toolchain.lock.json").read_text())["linux_python"], downloads), target)
    packages = json.loads((BUILD_ROOT / "dependencies.lock.json").read_text())["packages"]
    run([target / "bin/python3", "-I", "-B", "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-deps", "--only-binary=:all:",
         "--root-user-action=ignore", *(f"{name}=={version}" for name, version in packages.items())])
    site = next(target.glob("lib/python3.*/site-packages"))
    for boost in (site / "UnityPy").glob("UnityPyBoost*.so"):
        boost.unlink()
    run([sys.executable, "-B", repo / "android/ci/patch_unitypy.py", site])
    return target / "bin/python3"


def linux_resources(app, server, target):
    """The app's Resources by hard link, with the Linux server where a Linux process looks for it.

    The server knows that it belongs to an app by the folder names above it."""
    source = Path(app) / "Contents/Resources"
    shutil.copytree(source, target, symlinks=True, copy_function=os.link, ignore=lambda folder, names: ["runtime"] if Path(folder) == source else [])
    binaries = target / "runtime/x86_64/bin"
    binaries.mkdir(parents=True)
    shutil.copy2(server, binaries / "elichika")
    return target


class App:
    """What AppModel.swift does with the runtime: start it, read its ready line, use its control address."""

    def __init__(self, python, resources, data, library):
        data.mkdir(parents=True, exist_ok=True)
        environment = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
        environment.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONUNBUFFERED="1")
        self.errors = (data.parent / "runtime-stderr.txt").open("ab")
        self.child = subprocess.Popen(
            [python, "-I", "-B", resources / "python-app/elichika_macos.py", "--resources", resources, "--data-dir", data,
             "--sukusta-dir", library, "--lang", "ko", "--parent-pid", str(os.getpid())],
            cwd=data, env=environment, stdout=subprocess.PIPE, stderr=self.errors, text=True)
        line = self.child.stdout.readline()
        require(line.startswith("ELICHIKA_READY "), "The runtime did not become ready")
        self.ready = json.loads(line.removeprefix("ELICHIKA_READY "))

    def call(self, path, body=None):
        status, raw = fetch(self.ready["control_url"] + path, body=body, headers={"Authorization": "Bearer " + self.ready["token"]}, timeout=120)
        value = json.loads(raw)
        require(status in (200, 202), f"{path} answered {status}: {value}")
        return value

    def wait(self, what, done, limit):
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            require(self.child.poll() is None, "The runtime exited")
            state = self.call("/v1/state")
            require(state["phase"] != "error", f"Preparation failed: {state['error']}")
            if done(state):
                return state
            time.sleep(.5)
        raise RuntimeError("Timed out: " + what)

    def log(self, after=0):
        """Console lines after a cursor and the next cursor."""
        lines = []
        while True:
            page = self.call(f"/v1/logs?after={after}")
            lines += [row["line"] for row in page["entries"]]
            after = page["next"]
            if not page["entries"]:
                return lines, after

    def quit(self):
        self.call("/v1/shutdown", {})
        code = self.child.wait(timeout=60)
        self.errors.close()
        return code


def alive(pid):
    try:
        os.kill(pid, 0)
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def same_rows(installed, packaged):
    """Installing rewrites SQLite's own counters, never a row."""
    database = sqlite3.connect(installed.as_uri() + "?mode=ro", uri=True)
    try:
        database.execute("ATTACH ? AS packaged", (packaged.as_uri() + "?mode=ro&immutable=1",))
        schemas = [database.execute(f"SELECT type,name,sql FROM {side}.sqlite_schema ORDER BY 1,2").fetchall() for side in ("main", "packaged")]
        return schemas[0] == schemas[1] and not any(
            database.execute(f'SELECT * FROM {one}."{name}" EXCEPT SELECT * FROM {other}."{name}" LIMIT 1').fetchone()
            for kind, name, _ in schemas[0] if kind == "table" for one, other in (("main", "packaged"), ("packaged", "main")))
    finally:
        database.close()


def start_server(app, port, announced=None):
    """announced collects the data versions the server names at a start with unchanged data."""
    _, before = app.log()
    app.call("/v1/server/start", {})
    state = app.wait("server start", lambda state: state["server"]["http_ready"] or state["server"]["error"], 600)
    require(state["server"]["http_ready"] and not state["server"]["error"], f"The server did not start: {state['server']['error']}")
    require(state["server"]["url"].endswith(f":{port}"), "The server listens somewhere else")
    if announced is not None:
        for region, version in re.findall(r"(gl|jp) master version: +(\w+)", "\n".join(app.log(before)[0])):
            announced[region].append(version)
    return state["server"]["pid"]


def stop_server(app, pid, port):
    app.call("/v1/server/stop", {})
    app.wait("server stop", lambda state: not state["server_running"], 60)
    require(not alive(pid), "The stopped server is still running")
    with socket.socket() as probe:
        require(probe.connect_ex(("127.0.0.1", port)) != 0, "The stopped server still answers")


def play(url, data, language):
    """Log a synthetic account in, over the game's own signed protocol; a second call continues with the same account."""
    versions, verify = set(), probe_protocol.verify_response

    def verified(raw, path, key):
        payload = verify(raw, path, key)
        versions.add(json.loads(raw)[1])  # the data version the client is told to use
        return payload

    with mock.patch.object(probe_protocol, "verify_response", verified):
        report = probe_protocol.probe(url, data, language=language, account_state=data / f".probe-{language}.json", timeout=120,
                                      master_database=data / "assets/db" / ("jp" if language == "ja" else "gl") / "masterdata.db")
    require(report["passed"], f"The {language} client failed: {report['failures']}")
    require(len(versions) == 1, f"The {language} client was told several data versions")
    return {"data_version": versions.pop(), "requests": report["request_count"],
            "gates": {name: gate["status"] for name, gate in report["gates"].items()}}


def check(app_bundle, python, server, repo, work):
    announced = {"gl": [], "jp": []}
    checks, resources = {}, linux_resources(app_bundle, server, work / "Contents/Resources")
    provenance = json.loads((resources / "bundle-provenance.json").read_text())
    data, library, port = work / "data", work / "library", free_port()
    url = f"http://127.0.0.1:{port}"
    databases = {region: resources / f"payload/assets/db/{region}/masterdata.db" for region in ("gl", "jp")}

    app = App(python, resources, data, library)
    began = time.monotonic()
    app.wait("first preparation", lambda state: state["prepared"] and state["phase"] == "ready", 1800)
    revision = json.loads((resources / "payload_revision.json").read_text())["revision"]
    require((data / "installed_version").read_text().strip() == revision, "Another data revision was installed")
    checks["first_start"] = {"seconds": round(time.monotonic() - began, 1), "data_revision": revision}
    for region, source in databases.items():
        require(same_rows(data / f"assets/db/{region}/masterdata.db", source), f"The {region} data differs from the app's")

    app.call("/v1/server/config", {"server_address": f"127.0.0.1:{port}", "cdn_server": "http://127.0.0.1:9/"})
    first = start_server(app, port, announced)
    require(fetch(url + "/sifac/runtime/current")[0] == 404, "SIFAC data is offered without a SIFAC song")
    checks["accounts"] = {language: play(url, data, language) for language in ("en", "ja")}
    versions = {language: {checks["accounts"][language]["data_version"]} for language in ("en", "ja")}
    stop_server(app, first, port)
    second = start_server(app, port, announced)
    require(second != first, "The restart kept the old process")
    checks["after_restart"] = {language: play(url, data, language) for language in ("en", "ja")}
    stop_server(app, second, port)
    checks["start_stop_restart"] = "PASS"

    # With one language loaded the server answers everyone with that region's data and loads nothing of the other.
    checks["one_language_only"] = {}
    for language, other in (("ja", "en"), ("en", "ja")):
        app.call("/v1/settings", {"locales": language})
        pid = start_server(app, port, announced)
        told = {name: play(url, data, name)["data_version"] for name in (language, other)}
        require(told[language] == told[other], f"With {language} only, clients were told {told}")
        versions[language].add(told[language])
        checks["one_language_only"][language] = told
        stop_server(app, pid, port)
    app.call("/v1/settings", {"locales": "ja,en,zh,ko"})

    checks["changed_jp_catalog"] = changed_jp_catalog(app, data, port)
    checks["sifac"] = sifac(app, data, url, port, resources, announced)
    checks["quit"] = {"exit_code": app.quit()}
    # Open the same data again, as after moving or updating the app.
    app = App(python, resources, data, library)
    app.wait("second preparation", lambda state: state["prepared"] and state["phase"] == "ready", 900)
    require(any("Game data: skip" in line for line in app.log()[0]), "The second start installed the data again")
    third = start_server(app, port, announced)
    checks["after_relaunch"] = {language: play(url, data, language) for language in ("en", "ja")}
    # Quitting the app ends its own server too.
    checks["quit_with_server"] = {"exit_code": app.quit(), "server_ended": not alive(third)}
    require(checks["quit_with_server"]["server_ended"], "Quitting left the server running")

    identity = source_identity(repo)
    require(provenance["source"] == identity, "The app was built from another commit")
    tools = subprocess.run(["git", "-C", repo / "modtools", "ls-tree", "-r", "--name-only", identity["modtools_commit"], "webtools"],
                           check=True, capture_output=True, text=True).stdout.splitlines()
    differing = []
    for name in tools:
        packaged = resources / "python-app" / name
        expected = subprocess.run(["git", "-C", repo / "modtools", "show", f"{identity['modtools_commit']}:{name}"], check=True, capture_output=True).stdout
        if not packaged.is_file() or packaged.read_bytes() != expected:
            differing.append(name)
    require(not [name for name in differing if Path(name).name != ".gitignore"], f"Tools differ from modtools: {differing[:5]}")
    checks["modtools"] = {"commit": identity["modtools_commit"], "files_equal_to_commit": len(tools) - len(differing)}
    for region, source in databases.items():
        require(sha256(source) == json.loads((resources / "payload_revision.json").read_text())["files"][f"assets/db/{region}/masterdata.db"]["sha256"],
                "The app's own data changed while running")
    for name in ("after_restart", "after_relaunch"):
        for language, result in checks[name].items():
            versions[language].add(result["data_version"])
            require(result["gates"]["retained_account_persistence"] == result["gates"]["retained_mv_persistence"] == "PASS",
                    f"{name}: the {language} account was not kept")
    require(not versions["en"] & versions["ja"], "JP and GL clients are told the same data version")
    require(versions["en"] <= set(announced["gl"]) and versions["ja"] <= set(announced["jp"]), "Clients were told a version the server never named")
    checks["data_versions"] = announced
    findings = [f"The {region} data version changed between starts although the data did not: clients update again for nothing"
                for region, seen in announced.items() if len(set(seen)) > 1]
    return {"status": "PASS_ON_LINUX_WITH_A_LINUX_SERVER", "source": identity, "version": provenance["version"], "checks": checks, "findings": findings,
            "not_covered": ["the app window", "the Mac interpreter and codecs", "the Mac server binary"]}


def changed_jp_catalog(app, data, port):
    """A song or mod installed into JP changes its catalogs; GL's download lists then rely on the copy inside the app."""
    catalogs = {platform: data / f"assets/db/jp/asset_{platform}_ja.db" for platform in ("a", "i")}
    original = {platform: path.read_bytes() for platform, path in catalogs.items()}
    for path in catalogs.values():
        with contextlib.closing(sqlite3.connect(path)) as database, database:
            database.execute("CREATE TABLE elichika_runtime_check (id INTEGER PRIMARY KEY)")
    _, before = app.log()
    try:
        pid = start_server(app, port)
        lines, _ = app.log(before)
        stop_server(app, pid, port)
    finally:
        for platform, path in catalogs.items():
            path.write_bytes(original[platform])
    found = {}
    for platform in catalogs:
        used = [line for line in lines if f"JP {platform} has local changes; using verified app bundle reference" in line]
        require(len(used) == 1, f"The app's own JP {platform} catalog was not used")
        omitted = [re.search(r"Omitted (\d+) alternate pack mappings from the served asset_" + platform + r"_(\w+)\.db", line) for line in lines]
        found[platform] = {match[2]: int(match[1]) for match in omitted if match}
        require(set(found[platform]) == {"en", "ko", "zh"}, f"GL's {platform} download lists were not shortened: {found[platform]}")
    return {"status": "PASS", "omitted_mappings": found}


def release_server(repo, commit, go, work):
    """The Linux build of the released app's server, from the commit that app names."""
    source = work / "source"
    source.mkdir(parents=True)
    with subprocess.Popen(["git", "-C", repo, "archive", commit], stdout=subprocess.PIPE) as archive:
        subprocess.run(["tar", "-x", "-C", source], stdin=archive.stdout)
    require(archive.returncode == 0, f"The release's commit {commit} is not in this clone")
    subprocess.run([go, "build", "-trimpath", "-o", work / "elichika", "."], cwd=source, check=True, env=dict(os.environ, CGO_ENABLED="0"))
    shutil.rmtree(source)
    return work / "elichika"


def upgrade(released, app_bundle, python, server, repo, go, work):
    """Open the data folder of the released app with this one, twice: accounts stay and the second start changes nothing."""
    provenance = json.loads((released / "Contents/Resources/bundle-provenance.json").read_text())
    old = linux_resources(released, release_server(repo, provenance["source"]["parent_commit"], go, work / "server"), work / "old/Contents/Resources")
    new = linux_resources(app_bundle, server, work / "new/Contents/Resources")
    data, library, port, starts = work / "data", work / "library", free_port(), []
    url = f"http://127.0.0.1:{port}"
    for resources in (old, new, new):
        app = App(python, resources, data, library)
        app.wait("preparation", lambda state: state["prepared"] and state["phase"] == "ready", 1800)
        revision = json.loads((resources / "payload_revision.json").read_text())["revision"]
        require((data / "installed_version").read_text().strip() == revision, "Another data revision is installed")
        if not starts:
            app.call("/v1/server/config", {"server_address": f"127.0.0.1:{port}", "cdn_server": "http://127.0.0.1:9/"})
        pid = start_server(app, port)
        starts.append({language: play(url, data, language) for language in ("en", "ja")})
        stop_server(app, pid, port)
        app.quit()
    for start in starts[1:]:
        for language, result in start.items():
            require(result["gates"]["retained_account_persistence"] == result["gates"]["retained_mv_persistence"] == "PASS",
                    f"The upgrade lost the {language} account")
    told = {region: [start[language]["data_version"] for start in starts] for region, language in (("gl", "en"), ("jp", "ja"))}
    require(all(versions[1] == versions[2] for versions in told.values()), f"The data version changes again after the upgrade: {told}")
    return {"status": "PASS", "from": provenance["version"], "data_versions": told,
            "clients_that_update_once": [region for region, versions in told.items() if versions[0] != versions[1]]}


def offered_set(url, expected, limit=300):
    """The app publishes the SIFAC data right after the server is up. Returns what is offered once it is as expected."""
    deadline = time.monotonic() + limit
    while True:
        status, raw = fetch(url + "/sifac/runtime/current")
        if status == expected:
            return json.loads(raw) if status == 200 else None
        require(time.monotonic() < deadline, f"The SIFAC data answers {status} instead of {expected}")
        time.sleep(.5)


def sifac(app, data, url, port, resources, announced):
    """A row like the installer's makes the next start offer the packaged SIFAC data. No song files are used."""
    packaged = resources / "sifac-runtime.zip"
    if not packaged.is_file():
        return {"status": "NOT_PACKAGED"}
    master = data / "assets/db/gl/masterdata.db"
    original = master.read_bytes()
    with sqlite3.connect(master) as database:
        stage, live = 1900000003, 93220
        for table, row in (("m_live_stage", {"id": stage, "stage_model_asset_path": "sfbody_st003", "scene_name": "sf_st003"}),
                           ("m_live_3d_asset", {"id": 9322002, "live_stage_master_id": stage}),
                           ("m_live_mv", {"live_id": live, "live_stage_master_id": stage, "live_3d_asset_master_id": 9322002})):
            columns = database.execute(f"PRAGMA table_info({table})").fetchall()
            values = [row.get(name, 0 if required else None) for _, name, _, required, _, _ in columns]
            database.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(values))})", values)
    database.close()
    try:
        pid = start_server(app, port)
        offered = offered_set(url, 200)
        index = fetch(url + "/sifac/runtime/index")[1]
        links = fetch(url + "/sifac/runtime/stage-links.tsv")[1]
        require(hashlib.sha256(index).hexdigest() == offered["index"] and hashlib.sha256(links).hexdigest() == offered["links"], "Offered SIFAC tables differ")
        require(b"93220\t9322002\tsfbody_st003" in links, "The installed song is not in the stage table")
        with zipfile.ZipFile(packaged) as archive:
            inside = {name.removeprefix("sifac-runtime/") for name in archive.namelist()}
        count = size = 0
        for name, length, digest in (row.split(" ") for row in index.decode().splitlines()):
            require(name in inside, f"Offered but not packaged: {name}")
            status, body = fetch(f"{url}/sifac/runtime/files/{name}", timeout=120)
            require(status == 200 and len(body) == int(length) and hashlib.sha256(body).hexdigest() == digest, f"Offered SIFAC file differs: {name}")
            count, size = count + 1, size + len(body)
        require(fetch(url + "/sifac/runtime/files/../current")[0] != 200, "A file outside the set is served")
        stop_server(app, pid, port)
    finally:
        master.write_bytes(original)
    # The same start without the song withdraws the data.
    pid = start_server(app, port, announced)
    offered_set(url, 404)
    stop_server(app, pid, port)
    return {"status": "PASS", "files": count, "bytes": size, "set": offered["set"], "song": "a synthetic row, no song files"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--downloads", type=Path, required=True, help="pinned inputs; what is missing is downloaded here")
    parser.add_argument("--python", type=Path, required=True, help="folder for the Linux Python; made when it is missing")
    parser.add_argument("--server", type=Path, required=True, help="server compiled for Linux from the same commit")
    parser.add_argument("--work", type=Path, required=True, help="a new folder on the volume of the app")
    parser.add_argument("--released", type=Path, help="the released Elichika.app, to test an upgrade of its data")
    parser.add_argument("--go", default="go", help="the pinned Go, for the released app's server")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    python = linux_python(args.repo.resolve(), args.downloads.resolve(), args.python.resolve())
    app, server, repo, work = (path.resolve() for path in (args.app, args.server, args.repo, args.work))
    report = check(app, python, server, repo, work)
    if args.released:
        report["checks"]["upgrade"] = upgrade(args.released.resolve(), app, python, server, repo, args.go, work / "upgrade")
    write_json(args.report, report)
