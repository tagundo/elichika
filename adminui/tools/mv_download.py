"""Server content: Download SIFAC MV songs.

Lists the ported SIFAC MV songs pinned in assetdata/sifac_song_packs.json (sifac_song_packs), each
with its install state, downloads the chosen song packs from the archive.org item, then the GitHub
release (size and SHA-256 checked, stored atomically in <runtime>/sifac-songs, a cancelled or broken
download resumes on the next run), and installs them with the normal MV package install
(mv_song_pack.install_package) under one server stop. The MV install cannot use SIFAC stage
library packs yet, so a song whose manifest entry names some ("stages") is skipped before download
with a clear message (sifac_song_packs.add never pins such a pack). A build that does not package the
manifest (macOS, iOS) shows that no song is published. Each run first deletes the files in
<runtime>/sifac-songs that the current manifest does not name (old packs and parts).
"""
import os
import time
from pathlib import Path

from adminui import i18n, serverctl
from adminui.serverctl import installation_server
from adminui.tools.common import ensure_repo_on_path

FOLDER = "sifac-songs"
STATES = {"installed": "installed", "update": "older version installed", "missing": "not installed",
          "unknown": "install state unknown"}
NONE_PUBLISHED = "No SIFAC MV songs are published for this Elichika version yet."


def _library():
    ensure_repo_on_path()
    import sifac_song_packs
    return sifac_song_packs


def _root():
    from adminui.jobs import MANAGER
    return Path(MANAGER._runtime_root)


def _manifest(library):
    """The pinned manifest, or None where this build does not package it (the macOS and iOS builds
    copy no assetdata/sifac_song_packs.json)."""
    try:
        return library.load_manifest()
    except FileNotFoundError:
        return None


def _remove_stale(folder, manifest):
    """Delete the pack files and partial downloads (regular files named *.sifasmv or *.sifasmv.part)
    directly in folder whose names the manifest does not list. Nothing else: no other file, no folder,
    no symlink (followed or removed), nothing outside folder, and nothing when folder itself is a
    symlink. Returns the removed names."""
    if folder.is_symlink() or not folder.is_dir():
        return []
    keep = {name for song in manifest["songs"] for name in (song["file"], song["file"] + ".part")}
    removed = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if (entry.name in keep or not entry.name.endswith((".sifasmv", ".sifasmv.part"))
                    or not entry.is_file(follow_symlinks=False)):
                continue
            try:
                os.unlink(entry.path)
            except FileNotFoundError:
                continue
            removed.append(entry.name)
    return sorted(removed)


BLOCKED_STAGE = "Restore the song’s own stage and restart the server before updating."
BLOCKED_EDIT = "Installed MV data changed. Check the installation before updating."
BLOCKED_DB = "Cannot verify the local MV database. Check the installation."


def blocker(root, live_id, current, snapshot=None):
    """Do not download an update which would predictably fail after the server stops."""
    ensure_repo_on_path()
    import sqlite3
    import sifac_stage_links
    import mv_song_catalog_delta as catalog
    try:
        sifac_stage_links.require_own_stage(root, live_id)
        if current:
            if snapshot is None:
                snapshot = catalog.installed_standalone_catalog(root, live_id, current)
            if snapshot is not None and not catalog.matches_installed_song(root, live_id, current, snapshot):
                return BLOCKED_EDIT
    except ValueError as error:
        return BLOCKED_STAGE if str(error) == sifac_stage_links.OWN_STAGE_FIRST else BLOCKED_DB
    except (sqlite3.Error, OSError):
        return BLOCKED_DB
    return None


def _state(root, song):
    ensure_repo_on_path()
    import mv_song_catalog_delta
    try:
        digest = mv_song_catalog_delta.installed_catalog_digest(root, song["live_id"])
    except Exception:  # noqa: BLE001 - a damaged catalog: show the song, the install decides
        return "unknown"
    if digest in song["catalogs"]:
        return "installed"
    return blocker(root, song["live_id"], digest) or ("missing" if digest is None else "update")


def _megabytes(size):
    return f"{size / 1_000_000:.1f} MB"


def options(params):
    lang = params.get("lang")
    manifest = _manifest(_library())
    if manifest is None:
        raise ValueError(i18n.tr(NONE_PUBLISHED, lang))
    root = _root()
    def label(song):
        state = _state(root, song)
        return i18n.tr(STATES.get(state, state), lang)
    return [{"value": str(song["live_id"]),
             "label": f"{song['title']} · MV {song['live_id']} · {_megabytes(song['size'])} · "
                      + label(song)}
            for song in manifest["songs"]]


def _chosen(params, songs, lang):
    if params.get("all") is True:
        return list(songs.values())
    values = params.get("songs")
    values = values if isinstance(values, list) else [] if values in (None, "") else [values]
    if not all(isinstance(value, str) and value in songs for value in values):
        raise ValueError(i18n.tr("Choose songs from the list.", lang))
    if not values:
        raise ValueError(i18n.tr("Choose the songs to download, or tick Download every song that is not installed.", lang))
    return [songs[value] for value in dict.fromkeys(values)]


class _Progress:
    """Job progress in bytes over the whole batch, at most a few events a second."""

    def __init__(self, job, total):
        self.job, self.total, self.done, self.last = job, total, 0, 0.0
        job.progress(0, total)

    def __call__(self, count):
        self.done += count
        now = time.monotonic()
        if now - self.last >= 0.5:
            self.last = now
            self.job.progress(self.done, self.total)


def install_verified(root, path, song, *, clean=False, log=None, **options):
    """Shared by the public list and the private channel under the server stop."""
    ensure_repo_on_path()
    import mv_song_pack
    result = mv_song_pack.install_package(root, path, expected_sha256=song["sha256"],
                                          rollback_on_error=True, **options)
    if _state(root, song) != "installed":
        raise ValueError("Installed catalog verification failed")
    if clean is True:
        import mv_song_cleanup
        import sqlite3
        import mv_song_catalog_delta as catalog
        try:
            digest = catalog.installed_catalog_digest(root, song["live_id"])
            if digest in song["catalogs"]:
                result["retiredBytes"] = mv_song_cleanup.prune(root, song["live_id"], digest)
                if log:
                    log(i18n.tr("Unused MV files removed") + f" · {_megabytes(result['retiredBytes'])}")
        except (OSError, sqlite3.Error, RuntimeError, TypeError, ValueError, KeyError):
            if log:
                log(i18n.tr("MV installed. Some older files were kept."))
    return result


def run(job, params):
    lang = params.get("lang")
    library = _library()
    manifest = _manifest(library)
    if manifest is None:
        return i18n.tr(NONE_PUBLISHED, lang)
    root = _root()
    folder = root / FOLDER
    removed = _remove_stale(folder, manifest)
    if removed:
        job.log(i18n.tr("Deleted old downloads that the song list no longer names:", lang) + " " + " ".join(removed))
    songs = {str(song["live_id"]): song for song in manifest["songs"]}
    if not songs:
        return i18n.tr(NONE_PUBLISHED, lang)
    chosen = _chosen(params, songs, lang)
    todo, failed, unsupported, current = [], [], [], 0
    for song in chosen:
        label = f"{song['title']} (MV {song['live_id']})"
        state = _state(root, song)
        if state not in ("installed", "missing", "update"):
            failed.append(label)
            job.log(label + " · " + i18n.tr(STATES.get(state, state), lang))
            continue
        if state == "installed":
            current += 1
            job.log(label + ": " + i18n.tr("already installed", lang))
            continue
        if song["stages"]:
            # Not downloaded: the install would refuse it, and running the job again cannot change that.
            failed.append(label)
            unsupported.append(label)
            job.log(label + ": " + i18n.tr("uses SIFAC stage library packs, which this Elichika version cannot install "
                                           "yet; skipped:", lang) + " " + " ".join(song["stages"]))
            continue
        todo.append(song)

    progress = _Progress(job, sum(song["size"] for song in todo))
    ready = []
    for song in todo:
        label = f"{song['title']} (MV {song['live_id']})"
        try:
            path, fetched = library.download(manifest, song, folder, log=job.log, progress=progress,
                                             cancelled=job.should_stop)
        except library.Cancelled:
            break
        except (library.DownloadError, OSError) as error:
            failed.append(label)
            job.log(label + ": " + i18n.tr("download failed", lang) + f" ({error})")
            continue
        job.log(label + ": " + i18n.tr("downloaded and verified" if fetched else "already downloaded and verified", lang))
        ready.append((song, path, label))
    if job.should_stop():
        return i18n.tr("Cancelled. Downloaded parts are kept and the next run continues them.", lang)

    installed = []
    if ready:
        ensure_repo_on_path()
        managed = serverctl._controller is not None
        with installation_server(job.log, stop=True, restart=managed):
            for song, path, label in ready:
                if job.should_stop():
                    break
                try:
                    install_verified(root, path, song, clean=params.get("clean"), log=job.log)
                except (ValueError, OSError, RuntimeError) as error:
                    failed.append(label)
                    job.log(label + ": " + i18n.tr("install failed", lang) + ": " + i18n.tr(str(error), lang))
                    continue
                installed.append(label)
                job.log(label + ": " + i18n.tr("installed", lang))
                path.unlink(missing_ok=True)  # installed: the pack is no longer needed (a re-run skips the song)
    job.progress(progress.total, progress.total)
    summary = (i18n.tr("Installed: {installed}, already installed: {current}, failed: {failed}.", lang)
               .replace("{installed}", str(len(installed))).replace("{current}", str(current))
               .replace("{failed}", str(len(failed))))
    if installed:
        summary += " " + i18n.tr("With the server running, reconnect the GL Android game and check the MV list.", lang)
    if failed:
        summary += " " + i18n.tr("Failed:", lang) + " " + ", ".join(failed) + "."
        if len(failed) > len(unsupported):
            summary += " " + i18n.tr("Run it again to retry; finished downloads are kept.", lang)
        if not installed:
            raise ValueError(summary)
    # Some songs installed: the job succeeds (so the app restarts the server) and the summary names the failures.
    return summary
