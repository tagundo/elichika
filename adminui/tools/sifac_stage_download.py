"""Register reversible stage choices from verified private MV files, without replacing songs."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from urllib.request import Request

from adminui import i18n, serverctl
from adminui.tools import mv_download
from adminui.tools import sifac_github as github

INDEX = "sifac-stage-test.json"
FOLDER = ".sifac-stages"
READY = "Register alternate stage"
DONE = "Stage registered. Select it under SIFAC stages and restart the server."
INVALID = "The private stage list or installed stage data could not be verified."


def require(condition):
    if not condition:
        raise ValueError(INVALID)


def library(stages):
    return dict(
        schema=1, archive_item="", archive_session="", github_release_tag="", local_only=True, stages=stages
    )


def checked(manifest):
    from sifac_stage_library import validate
    from sifac_stage_links import song_links

    validate(manifest)
    require(manifest.get("local_only"))
    links, problems = song_links(manifest)
    require(not problems and all(links.get(s["id"]) and not s.get("thumbnail") for s in manifest["stages"]))
    return links


def parse(data, doc):
    """Each offer refers to an exact pack on the existing trial list. Accept no URLs or disk paths."""
    songs = mv_download._library()
    require(0 < len(data) <= github.LIMIT)
    raw = json.loads(data.decode(), object_pairs_hook=songs.stage_library._no_duplicate_keys)
    require(isinstance(raw, dict) and set(raw) == {"schema", "offers"} and raw["schema"] == "sifac-github-stages/1")
    require(isinstance(raw["offers"], list) and len(raw["offers"]) <= songs.MAX_SONGS)
    packs = {p["song"]["sha256"]: p for p in doc["packs"]}
    result = {}
    seen = set()
    for row in raw["offers"]:
        require(isinstance(row, dict) and set(row) == {"stage", "pack"})
        digest, stage = row["pack"], row["stage"]
        require(isinstance(digest, str) and digest in packs and digest not in result)
        links = checked(library([stage]))
        require(len(links[stage["id"]]) == 1)
        link = links[stage["id"]][0]
        item = packs[digest]
        require(
            link["live_id"] == item["song"]["live_id"] and github.FILE.fullmatch(item["path"])[4] == stage["id"]
        )
        require(link["base"] not in item["song"]["catalogs"])
        key = (stage["id"], link["live_id"])
        require(key not in seen)
        seen.add(key)
        require(
            any(
                a["table"] == "stage" and (a["size"], a["sha256"]) == (stage["size"], stage["sha256"])
                for a in link["assets"]
            )
        )
        result[digest] = (item, stage, link)
    return result


def read(reader):
    revision, doc = reader.index()
    with reader.open(Request(github._url(INDEX, github.BRANCH), headers={"Cache-Control": "no-cache"}), 30) as src:
        data = src.read(github.LIMIT + 1)
    return sha256(revision.encode() + data).hexdigest(), doc, parse(data, doc)


def current(root):
    from sifac_stage_library import parse_manifest

    folder = root / FOLDER
    path = folder / "installed"
    require(not folder.is_symlink() and not path.is_symlink())
    if not path.exists():
        return []
    require(path.is_file() and path.stat().st_size <= github.LIMIT + 65)
    digest, data = path.read_bytes().split(b"\n", 1)
    require(sha256(data).hexdigest().encode() == digest)
    manifest = parse_manifest(data)
    checked(manifest)
    return manifest["stages"]


def merged(stages, stage):
    """Preserve other songs. Refuse to displace a different shared stage binary."""
    by_id = {s["id"]: s for s in stages}
    old = by_id.get(stage["id"])
    if old and stage["version"] > old["version"]:
        # An updated binary can only replace all of its links together.
        previous = {row["live_id"] for row in old["link"]["songs"]}
        require(previous == {row["live_id"] for row in stage["link"]["songs"]})
        require(stage["source"] == old["source"])
    elif old:
        require({k: v for k, v in stage.items() if k != "link"} == {k: v for k, v in old.items() if k != "link"})
        entries = {s["live_id"]: s for s in old["link"]["songs"]}
        for row in stage["link"]["songs"]:
            existing = entries.get(row["live_id"])
            require(not existing or existing["base"] != row["base"] or row == existing)
            entries[row["live_id"]] = row
        stage = dict(stage, link=dict(stage["link"], songs=[entries[i] for i in sorted(entries)]))
    by_id[stage["id"]] = stage
    manifest = library([by_id[k] for k in sorted(by_id)])
    checked(manifest)
    return manifest


def state(root, item, stage, link):
    from sifac_stage_library import sha256_file

    if github._current(root, item) != link["base"]:
        return "incompatible"
    stages = current(root)
    try:
        after = merged(stages, stage)
    except ValueError:
        return "incompatible"
    if stages == after["stages"]:
        for a in link["assets"]:
            path = root / FOLDER / a["sha256"]
            if path.is_symlink() or not path.is_file() or sha256_file(path) != (a["size"], a["sha256"]):
                break
        else:
            return "installed"
    blocked = mv_download.blocker(root, link["live_id"], link["base"])
    return next((k for k, v in github.BLOCKS.items() if v == blocked), "new" if not blocked else "unknown")


def options(token, lang):
    root = mv_download._root()
    revision, doc, offers = read(github.Reader(token))
    choices = []
    labels = {
        "new": READY,
        "installed": "installed",
        "incompatible": "Incompatible with this installation",
        **github.BLOCKS,
    }
    for digest, (item, stage, link) in offers.items():
        song = item["song"]
        try:
            value = state(root, item, stage, link)
        except (ValueError, sqlite3.Error, OSError):
            value = "unknown"
        title = song["title"]
        for base in doc["packs"]:
            if base["song"]["live_id"] == link["live_id"] and link["base"] in base["song"]["catalogs"]:
                title = base["song"]["title"] + " ↔ " + stage["id"]
                break
        label = f"{title} · {mv_download._megabytes(song['size'])} · {i18n.tr(labels[value], lang)}"
        choices.append(dict(value=digest, label=label, state=value))
    return dict(revision=revision, choices=choices)


def install(root, path, item, stage, link, job):
    """Write immutable files first and publish only the complete, validated list."""
    import mv_song_pack as pack
    import mv_song_remove
    import sifac_stage_library as lib
    from database_maintenance import guard

    with guard(root):
        mv_song_remove._require_server_stopped()
        require(state(root, item, stage, link) == "new")
        folder = root / FOLDER
        folder.mkdir(exist_ok=True, mode=0o700)
        data = lib.dump_manifest(merged(current(root), stage))
        require(len(data) <= github.LIMIT)
        with pack._archive(path, item["song"]["sha256"]) as archive, tempfile.TemporaryDirectory(dir=folder) as tmp:
            package = pack._read_package(archive)
            require(package.live_id == link["live_id"] and "standalone" in package.profiles)
            files = package.profiles["standalone"].files
            pending = []
            for asset in link["assets"]:
                digest = asset["sha256"]
                dest = folder / digest
                desc = pack.Content(asset["size"], digest)
                require(any(p.startswith("static/") and f == desc for p, f in files.items()))
                require(not dest.is_symlink())
                if dest.is_file() and lib.sha256_file(dest) == (desc.bytes, digest):
                    continue
                scratch = Path(tmp) / digest
                with scratch.open("xb") as out:
                    pack._copy_verified(archive, "payload/" + digest, desc, out.write)
                    out.flush()
                    os.fsync(out.fileno())
                pending.append((scratch, dest))
            if job.should_stop():
                raise mv_download._library().Cancelled()
            for scratch, dest in pending:
                os.replace(scratch, dest)
            lib._fsync_directory(folder)
            lib._atomic_write(folder / "installed", sha256(data).hexdigest().encode() + b"\n" + data)


def run(job, params):
    lang = params.get("lang")
    songs = mv_download._library()
    root = mv_download._root()
    token = params.pop("token", None)
    try:
        reader = github.Reader(token)
        revision, doc, offers = read(reader)
        if revision != params.get("revision") or params.get("pack") not in offers:
            raise ValueError(github.CHANGED)
        item, stage, link = offers[params["pack"]]
        require(state(root, item, stage, link) == "new")
        if job.should_stop():
            raise songs.Cancelled()
        job.log(item["song"]["title"])
        path, _ = github.transfer(reader, doc, item, root / github.CACHE, job)
        reader = token = None
        if job.should_stop():
            raise songs.Cancelled()
        with serverctl.installation_server(job.log, stop=True, restart=serverctl._controller is not None):
            install(root, path, item, stage, link, job)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return i18n.tr(DONE, lang)
    except songs.Cancelled:
        return i18n.tr("Cancelled. Downloaded parts are kept and the next run continues them.", lang)
    except (ValueError, TypeError, KeyError, RecursionError) as error:
        message = str(error) if str(error) in (github.CHANGED, github.ERROR) else INVALID
        raise ValueError(i18n.tr(message, lang)) from None
