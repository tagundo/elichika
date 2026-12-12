"""Server content: Download SIFAC MV songs.

Lists the ported SIFAC MV songs pinned in assetdata/sifac_song_packs.json (sifac_song_packs), each
with its install state, downloads the chosen song packs from the archive.org item, then the GitHub
release (size and SHA-256 checked, stored atomically in <runtime>/sifac-songs, a cancelled or broken
download resumes on the next run), and installs them with the normal MV package install
(mv_song_pack.install_package) under one server stop. A pack that needs SIFAC stage library packs
is checked against the stage library this build pins; the server fetches those stages itself when
the game first asks for them.
"""
import time
from pathlib import Path

from adminui import i18n, serverctl
from adminui.serverctl import installation_server
from adminui.tools.common import ensure_repo_on_path

FOLDER = "sifac-songs"
STATES = {"installed": "installed", "update": "older version installed", "missing": "not installed",
          "unknown": "install state unknown"}


def _library():
    ensure_repo_on_path()
    import sifac_song_packs
    return sifac_song_packs


def _root():
    from adminui.jobs import MANAGER
    return Path(MANAGER._runtime_root)


def _state(root, song):
    ensure_repo_on_path()
    import mv_song_catalog_delta
    try:
        digest = mv_song_catalog_delta.installed_catalog_digest(root, song["live_id"])
    except Exception:  # noqa: BLE001 - a damaged catalog: show the song, the install decides
        return "unknown"
    if digest is None:
        return "missing"
    return "installed" if digest in song["catalogs"] else "update"


def _megabytes(size):
    return f"{size / 1_000_000:.1f} MB"


def options(params):
    lang = params.get("lang")
    root = _root()
    return [{"value": str(song["live_id"]),
             "label": f"{song['title']} · MV {song['live_id']} · {_megabytes(song['size'])} · "
                      + i18n.tr(STATES[_state(root, song)], lang)}
            for song in _library().load_manifest()["songs"]]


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


def run(job, params):
    lang = params.get("lang")
    library = _library()
    manifest = library.load_manifest()
    songs = {str(song["live_id"]): song for song in manifest["songs"]}
    if not songs:
        return i18n.tr("No SIFAC MV songs are published for this Elichika version yet.", lang)
    chosen = _chosen(params, songs, lang)
    root = _root()
    stages = library.stage_pack_names()
    todo, failed, current = [], [], 0
    for song in chosen:
        label = f"{song['title']} (MV {song['live_id']})"
        if _state(root, song) == "installed":
            current += 1
            job.log(label + ": " + i18n.tr("already installed", lang))
            continue
        missing = [name for name in song["stages"] if stages is None or name not in stages]
        if missing:
            failed.append(label)
            job.log(label + ": " + i18n.tr("needs SIFAC stage packs this Elichika build does not list; update Elichika:",
                                           lang) + " " + " ".join(missing))
            continue
        if song["stages"]:
            job.log(label + ": " + i18n.tr("uses SIFAC stages; the server downloads them from the stage library the first "
                                           "time the game asks (or use Download all SIFAC stages):", lang)
                    + " " + " ".join(song["stages"]))
        todo.append(song)

    folder = root / FOLDER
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
        import mv_song_pack
        managed = serverctl._controller is not None
        with installation_server(job.log, stop=True, restart=managed):
            for song, path, label in ready:
                if job.should_stop():
                    break
                try:
                    mv_song_pack.install_package(root, path, expected_sha256=song["sha256"])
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
        summary += (" " + i18n.tr("Failed:", lang) + " " + ", ".join(failed) + ". "
                    + i18n.tr("Run it again to retry; finished downloads are kept.", lang))
        if not installed:
            raise ValueError(summary)
    # Some songs installed: the job succeeds (so the app restarts the server) and the summary names the failures.
    return summary
