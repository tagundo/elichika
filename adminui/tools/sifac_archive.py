"""Verified Archive trials. Elichika selects editions from one small, versioned list."""
import hashlib
from http.client import HTTPException
import json
import os
import sqlite3
import urllib.request

from adminui import i18n, serverctl
from adminui.tools import mv_download as mv, sifac_github as trial, sifac_stage_download as stages

INDEX = ("https://raw.githubusercontent.com/tagundo/elichika/refs/heads/"
         "codex/sifac-archive-trial-20261215/trial/active.json")
HOSTS = {"songs": "elichika-sifac-songs", "stages": "elichika-sifac-stages"}
ERROR = "Could not load the test list."


def parse(raw):
    lib = mv._library()
    check = stages.require
    check(0 < len(raw) <= trial.LIMIT)
    data = json.loads(raw.decode(), object_pairs_hook=lib.stage_library._no_duplicate_keys)
    check(set(data) == {"schema", "songs", "stages"} and data["schema"] == "elichika.archive-trial/1")
    check(isinstance(data["songs"], list) and len(data["songs"]) <= lib.MAX_SONGS)
    songs, bases = {}, {}
    for item in data["songs"]:
        check(set(item) == {"song", "fresh", "replaces"})
        song = item["song"]
        lib._validate_song(song)
        check(not song["stages"] and len(song["catalogs"]) == 1 and song["sha256"] not in songs)
        old = item["replaces"]
        check(isinstance(old, list) and len(old) <= 12 and old == sorted(set(old)))
        check(all(lib.SHA256.fullmatch(k) and k not in song["catalogs"] for k in old))
        check(type(item["fresh"]) is bool and (item["fresh"] or old))
        songs[song["sha256"]] = item
        bases[song["live_id"], song["catalogs"][0]] = item
    check(len(bases) == len(songs))
    library = stages.library(data["stages"])
    links = stages.checked(library)
    offers = {}
    for stage in data["stages"]:
        for link in links[stage["id"]]:
            check(len(links[stage["id"]]) == 1)
            base = bases[link["live_id"], link["base"]]
            asset, = [a for a in link["assets"] if a["table"] == "stage"]
            check((asset["sha256"], asset["size"]) == (stage["sha256"], stage["size"]))
            offers[stage["id"] + "-" + str(link["live_id"])] = base, stage, link
    return hashlib.sha256(raw).hexdigest(), songs, offers


def read():
    opener = urllib.request.build_opener(trial._NoRedirect)
    try:
        req = urllib.request.Request(INDEX, headers={"Cache-Control": "no-cache"})
        with opener.open(req, timeout=30) as response:
            if response.status != 200 or response.geturl() != INDEX:
                raise ValueError(ERROR)
            return parse(response.read(trial.LIMIT + 1))
    except (ValueError, TypeError, KeyError, OSError, HTTPException, RecursionError, AttributeError):
        raise ValueError(ERROR) from None


def options(alternate, lang):
    revision, songs, offers = read()
    root = mv._root()
    choices = []
    for key, row in (offers if alternate else songs).items():
        item = row[0] if alternate else row
        song = item["song"]
        name, size = song["title"], song["size"]
        if alternate:
            name += " ↔ " + row[1]["id"]
            size = sum(a["size"] for a in row[2]["assets"])
        try:
            status = (stages.state(root, *row) if alternate else
                      trial.status(item, trial._current(root, item), root))
        except (OSError, sqlite3.Error, ValueError):
            status = "unknown"
        labels = {"new": stages.READY if alternate else "New installation", "installed": "installed",
                  "update": "Compatible update", "incompatible": "Incompatible with this installation",
                  "unknown": "install state unknown", **trial.BLOCKS}
        label = f"{name} · {mv._megabytes(size)} · {i18n.tr(labels[status], lang)}"
        choices.append(dict(value=key, state=status, label=label))
    return dict(revision=revision, choices=choices)


def fetch(job, kind, entries):
    lib = mv._library()
    folder = mv._root() / "sifac-archive-trial"
    progress = mv._Progress(job, sum(a["size"] for a in entries))
    files = {}
    for entry in entries:
        if job.should_stop():
            raise lib.Cancelled()
        if folder.is_symlink() or any((folder/(entry["file"] + ext)).is_symlink() for ext in ("", ".part")):
            raise ValueError("Unsafe trial cache")
        sources = dict(archive_item=HOSTS[kind], github_release_tag="")
        path, _ = lib.download(sources, entry, folder, log=job.log, progress=progress, cancelled=job.should_stop)
        files[entry["sha256"]] = path
    return files


def publish_stage(root, files, row, job):
    from database_maintenance import guard
    import mv_song_remove
    import sifac_stage_library as lib
    with guard(root):
        mv_song_remove._require_server_stopped()
        stages.require(stages.state(root, *row) == "new")
        folder = root / stages.FOLDER
        folder.mkdir(exist_ok=True, mode=0o700)
        data = lib.dump_manifest(stages.merged(stages.current(root), row[1]))
        stages.require(len(data) <= trial.LIMIT)
        for asset in row[2]["assets"]:
            if job.should_stop():
                raise mv._library().Cancelled()
            digest = asset["sha256"]
            path = files[digest]
            dest = folder / digest
            stages.require(not path.is_symlink() and not dest.is_symlink())
            stages.require(lib.sha256_file(path) == (asset["size"], digest))
            os.replace(path, dest)
        lib._fsync_directory(folder)
        if job.should_stop():
            raise mv._library().Cancelled()
        lib._atomic_write(folder / "installed", hashlib.sha256(data).hexdigest().encode() + b"\n" + data)


def run(job, params):
    lang = params.get("lang")
    revision, songs, offers = read()
    alternate, key = params.get("stages") is True, params.get("pack")
    if revision != params.get("revision") or key not in (offers if alternate else songs):
        raise ValueError(i18n.tr(trial.CHANGED, lang))
    root = mv._root()
    lib = mv._library()
    try:
        if alternate:
            row = offers[key]
            stages.require(stages.state(root, *row) == "new")
            files = fetch(job, "stages", row[2]["assets"])
        else:
            item = songs[key]
            song = item["song"]
            before = trial._current(root, item)
            if trial.status(item, before, root) not in ("new", "update"):
                raise ValueError(i18n.tr("Incompatible with this installation", lang))
            path = fetch(job, "songs", [song])[key]
            actual = trial.describe(path, "", item["fresh"])
            del actual["path"]
            if actual != item:
                raise ValueError(i18n.tr(trial.CHANGED, lang))
        if job.should_stop():
            raise lib.Cancelled()
        if read()[0] != revision:
            raise ValueError(i18n.tr(trial.CHANGED, lang))
        with serverctl.installation_server(job.log, stop=True, restart=serverctl._controller is not None):
            if job.should_stop():
                raise lib.Cancelled()
            if alternate:
                publish_stage(root, files, row, job)
                return i18n.tr(stages.DONE, lang)
            if trial._current(root, item) != before or trial.status(item, before, root) not in ("new", "update"):
                raise ValueError(i18n.tr(trial.CHANGED, lang))
            mv.install_verified(root, path, song, clean=params.get("clean"), log=job.log)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return song["title"] + " · " + i18n.tr("installed", lang)
    except lib.Cancelled:
        return i18n.tr("Cancelled. Downloaded parts are kept and the next run continues them.", lang)
