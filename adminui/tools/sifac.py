"""SIFAC songs and stages: install or repair them, choose the stage a song plays on, remove them.

The songs, stages and rows are the ones of Elichika 17.39 (sifac_catalog). sifac_units downloads and
converts what is missing, and sifac_install changes the server's databases and files in one step
while the server is stopped. Android and iOS clients both get their rows. The Global and the Japanese
game (``region``) are installed separately and share the files.

The converted arcade charts of the installed songs (sifac_charts) are installed and removed here too. They come
as a ZIP file that sifac_chart_convert.py wrote, found among the SIFAC add-on files. One run serves every region
that has the song, because the regions share the chart files.
"""
from functools import lru_cache
from pathlib import Path
import sqlite3
import sys
import threading
import zipfile

from adminui import i18n, serverctl
from adminui.serverctl import installation_server
from adminui.tools.common import ensure_repo_on_path, repo_root
from adminui.tools.installers import _addon_list, _candidate_dirs, _locate

KEY = "sifac"
PICTURES = "sifac-stages.zip"  # ci/prepare_sifac.py
KIT_MISSING = 'The SIFAC song list file (sifac-kit.zip) is missing. Add it with "Add files" below, then press "Try again".'
KIT_MISSING_REPAIR = ('The SIFAC song list file (sifac-kit.zip) is missing. Open "Install SIFAC songs and stages", add the file there '
                      'with "Add files", then come back and run this tool again.')
SELECT = "Select songs or stages."
SELECT_STAGE = "Select a song and a stage."
CANCELLED = "Cancelled. Finished downloads are kept."
CURRENT = "Everything is already installed."
NEXT_INSTALLED = 'Next, you can change a song\'s stage in "SIFAC stages" and add arcade charts in "Install converted SIFAC charts".'
NEXT_REMOVED = 'To use them again, install them again in "Install SIFAC songs and stages".'
NEXT_CHARTS_REMOVED = 'To use the charts again, install them again in "Install converted SIFAC charts".'
COUNTS = "{songs} songs · {stages} stages"
NOTHING_REMOVED = "Nothing was removed."
NO_CHARTS = "No SIFAC song has converted charts yet."
CHARTS_CURRENT = "The converted charts are already installed."
CHARTS_NO_SONG = "None of the installed SIFAC songs is in the chart package."
CHARTS_INSTALLED = "Converted charts installed"
CHARTS_SKIPPED = "In the chart package, but the SIFAC song is not installed"
CHARTS_ABSENT = "Not in the chart package"
CHARTS_REMOVED = "Converted charts removed"
CHARTS_DAMAGED = "a chart file is missing or changed: install the charts again"
CHARTS_LEFT = "files are left of converted charts that the restored databases do not know"
REGIONS = ("gl", "jp")
SLOTS = {"all": None, "hall": 1, "outdoor": 2, "special": 3}
STAGE_NAMES = {
    "st001": "Stage of Live", "st002": "School Gymnasium", "st003": "Beach", "st004": "Pedestrian Street",
    "st005": "Outdoor Arena", "st006": "Night and Light", "st007": "Grass Park", "st008": "Fairy Tale World",
    "st009": "Broadway", "st011": "Grand Castle", "st012": "Chinatown", "st013": "Cyberspace",
    "st014": "Dream Marine", "st015": "Twinkle Park", "st016": "Floral Garden", "st017": "Nine's Dream Hall",
    "st018": "Seaside Park", "st019": "Cherry Blossom Garden", "st101": "Grand Arena",
    "st102": "Sunshine Arena · Day", "st103": "Sunshine Arena · Sunset", "st104": "Sunshine Arena · Night",
    "st105": "Natural Cafe", "st106": "Twilight City", "st107": "Rock Fire", "st108": "Nakamise Street",
    "st109": "Ancient City Garden", "st110": "Tropical Resort", "st111": "Live of Night Rock",
    "st112": "Starry Hill Road",
}


def _root():
    from adminui.jobs import MANAGER
    return Path(MANAGER._runtime_root)


def _folders(root):
    """An app can carry the kit and the pictures beside its Python files; otherwise the user adds them like an add-on."""
    return [root, *_candidate_dirs(KEY), repo_root(), repo_root().parent]


def _pictures():
    """(file, {name: entry}) of the stage pictures, or (None, {}). Everything also works without them."""
    for folder in _folders(_root()):
        path = Path(folder) / PICTURES
        try:
            stat = path.stat()
            return path, _picture_names(path, stat.st_mtime_ns, stat.st_size)
        except (OSError, zipfile.BadZipFile):
            continue
    return None, frozenset()


@lru_cache(maxsize=2)
def _picture_names(path, *_):
    with zipfile.ZipFile(path) as archive:
        return frozenset(entry.filename for entry in archive.infolist() if entry.file_size <= 4 << 20)


def picture(name):
    """The PNG of a stage, or None."""
    path, names = _pictures()
    if name not in names:
        return None
    with zipfile.ZipFile(path) as archive:
        return archive.read(name)


def _image(code, names):
    return {"image": f"/api/sifac-stage/{code}.png"} if f"{code}.png" in names else {}


def _kit(root):
    ensure_repo_on_path()
    import sifac_catalog
    from adminui.jobs import sifac_updates
    active=sifac_updates.current()
    if active:return active[0]
    kit = sifac_catalog.find_kit(_folders(root))
    if kit is None:
        raise ValueError(KIT_MISSING)
    return kit


def _region(params):
    region = params.get("region") or "gl"
    if region not in REGIONS:
        raise ValueError("Select the GL or JP catalog.")
    return region


def _state(root, region):
    """What is installed. Work that was cut off is finished or taken back first, unless a job runs now."""
    ensure_repo_on_path()
    import sifac_install
    from database_maintenance import BusyError, guard
    try:
        with guard(root):
            sifac_install.recover(root)
    except BusyError:
        pass
    return sifac_install.state(root, region)


def files_missing(root):
    """Whether files of an installed song or stage are gone, as after a restored backup from before its removal."""
    ensure_repo_on_path()
    import mv_studio_manage as manage
    import sifac_install
    for region in REGIONS:
        try:
            with manage._read_master(root, region) as db:
                files = sifac_install.installed(db)[1].get("files", {})  # the ones this installer made or placed
        except (OSError, ValueError, sqlite3.Error):  # A region without its databases has no SIFAC songs.
            continue
        # The server moves a pack that a game asked for from static/ into the pack folder (cdn_cache_dir).
        if any(not any(path.is_file() for path in sifac_install.places(root, name)) for name in files):
            return True
    return False


def _name(bank, code, lang):
    if code in bank.songs:
        return f"{code} · {bank.title(code)}"
    return f"{code} · {i18n.tr(STAGE_NAMES.get(code, ''), lang)}".removesuffix(" · ")


def _counts(bank, lang):
    """How many songs and stages a catalog or an installation has, in words."""
    return i18n.tr(COUNTS, lang).format(songs=len(bank.songs), stages=len(bank.stages))


def _translated(run):
    def wrapper(*args):
        try:
            return run(*args)
        except ValueError as error:
            sentence, *details = str(error).split("\n", 1)
            translated = i18n.tr(sentence, args[-1].get("lang"))
            if translated == sentence:
                raise
            raise ValueError("\n".join([translated, *details])) from error
    wrapper.__name__ = run.__name__
    return wrapper


def _codes(params):
    values = params.get("units")
    values = values if isinstance(values, list) else [values]
    values = [value for value in values if value]
    if not values or not all(isinstance(value, str) for value in values):
        raise ValueError(SELECT)
    return values


@_translated
def install_options(params):
    """The songs and stages of the kit; with a selection, the files of it that are already here."""
    lang, root = params.get("lang"), _root()
    catalog, state = _kit(root).catalog, _state(root, _region(params))
    if "units" in params:
        return _files(catalog, set(params["units"].split(",")))
    have = state["bank"].units if state else {}
    size = sum(unit["size"] for unit in catalog.units.values()) / (1 << 30)
    out = [{"value": "all", "label": i18n.tr("All songs and stages", lang) +
            f" ({_counts(catalog, lang)} · {size:.1f} GB)"}]
    if have:
        out.append({"value": "installed", "label": i18n.tr("Check and repair what is installed", lang)})
    names = _pictures()[1]
    for code in catalog.songs + catalog.stages:
        label = [_name(catalog, code, lang), catalog.group(code)]
        if code in catalog.songs:
            label.append(_name(catalog, catalog.default_stage(code), lang))
        if code in have:
            label.append(i18n.tr("installed", lang))
        out.append({"value": code, "label": " · ".join(label), "title": label[0], "note": " · ".join(label[1:]),
                    **_image(catalog.default_stage(code) if code in catalog.songs else code, names)})
    return out


def _files(catalog, chosen):
    units = [unit for code, unit in catalog.units.items() if code in chosen or chosen & {"all", "installed"}]
    known = {name for unit in units for name in (unit["file"], unit["sha256"] + ".sifasmv")}
    names = {path.name for folder in map(Path, _candidate_dirs(KEY)) if folder.is_dir() for path in folder.iterdir()}
    return [{"value": name, "label": name} for name in sorted(known & names)]


def _http():
    import archive_profile_download as archive
    if sys.platform != "ios":
        return archive.public_http()
    # The Python of the iOS app has no certificates of the system.
    import certifi
    import http.client
    import ssl
    context = ssl.create_default_context(cafile=certifi.where())
    return archive.KeepAliveHTTP(lambda host: http.client.HTTPSConnection(host, 443, timeout=20, context=context))


class Progress:
    """Downloads of several units at once as one bar and a line per event."""

    def __init__(self, job, catalog, lang):
        self.job, self.catalog, self.lang = job, catalog, lang
        self.lock, self.active, self.good = threading.Lock(), {}, 0
        self.done = self.total = self.workers = self.most = 0

    def begin(self, units, workers):
        self.workers = self.most = workers
        self.total = sum(unit["size"] for unit in units)
        self.job.progress(0, self.total)

    def limit(self):
        with self.lock:
            return self.workers

    def _log(self, text, unit, *details):
        self.job.log(" · ".join([i18n.tr(text, self.lang), _name(self.catalog, unit["code"], self.lang), *details]))

    def start(self, unit, folder, own):
        part = folder / (unit["file"] + ".part")
        text = ("Reading the file" if own or (folder / unit["file"]).is_file() else
                "Continuing the download" if part.is_file() and part.stat().st_size else "Downloading")
        with self.lock:
            self.active[unit["code"]] = 0
            self._log(text, unit, f"{unit['size'] / (1 << 20):.1f} MB")

    def position(self, unit, count, speed):
        with self.lock:
            before = self.done
            self.done += count - self.active[unit["code"]]
            self.active[unit["code"]] = count
            if before * 1000 // self.total != self.done * 1000 // self.total:  # The panel keeps every event.
                self.job.progress(self.done, self.total)

    def retry(self, unit, attempt, limit, pause, reason):
        """A troubled connection gets fewer downloads at a time until several went well."""
        with self.lock:
            self.good, self.workers = 0, max(1, self.workers // 2)
            self._log("Trying again", unit, f"{attempt}/{limit}", f"{pause} s", reason)

    def working(self, unit):
        with self.lock:
            self._log("Converting for iOS", unit)

    def failed(self, unit, reason):
        with self.lock:
            self.active.pop(unit["code"], None)
            self._log("Not finished", unit, reason)

    def verified(self, unit):
        with self.lock:
            self.done += unit["size"] - self.active.pop(unit["code"])
            self.good += 1
            if self.good >= 8 and self.workers < self.most:
                self.good, self.workers = 0, self.workers + 1
            self._log("Ready", unit)
            self.job.progress(self.done, self.total)


def _finished(text, server, lang, then=None):
    """The result and what the player has to do: databases are read when the server starts. ``then`` names the next tool."""
    # The iOS app stops its server for a whole job and starts it again afterwards.
    pending = getattr(serverctl._controller, "restart_is_pending", bool)
    after = [i18n.tr(then, lang)] if then else []
    if server.restarted or server.restart_pending or pending():
        return " ".join([i18n.tr(text, lang), i18n.tr("Reconnect the game from its title screen.", lang), *after])
    return " ".join([i18n.tr(text, lang), i18n.tr("Start the server, then connect the game.", lang), *after])


def _stopped_server(job):
    """The server stopped for the change. What serverctl says of it is shown in the language of the job."""
    def log(text):
        words = text.strip()
        job.log(text.replace(words, i18n.tr(words, getattr(job, "lang", None))) if words else text)
    return installation_server(log, stop=True, restart=serverctl._controller is not None)


def _require_server_stopped():
    from mv_song_remove import _require_server_stopped as check
    check()


def _connections(root):
    """The number of downloads at a time that config.json sets for archive.org."""
    from archive_profile_download_bridge import resolve_download_settings
    from sukusta_paths import library_path
    return resolve_download_settings(root, library_path())[1]


@_translated
def run_install(job, params):
    lang, root, region, wanted = params.get("lang"), _root(), _region(params), _codes(params)
    kit, state = _kit(root), _state(root, region)
    import archive_profile_download as archive
    import sifac_install
    import sifac_region
    import sifac_units
    have = list(state["bank"].units) if state else []
    codes = (list(kit.catalog.units) if "all" in wanted else
             [code for value in wanted for code in (have if value == "installed" else [value])])
    kit = sifac_region.regional(kit, root, region, [*codes, *have])
    files = [path for path in (_locate(KEY, name) for name in _addon_list(params.get("addon"))) if path]
    download = params.get("download") is not False
    job.log(i18n.tr("Checking the installed files and databases", lang))
    if sifac_install.unmended(root, region):
        with _stopped_server(job):
            _require_server_stopped()
            sifac_install.mend(root, lambda number, count: job.log(
                f"{i18n.tr('Repairing the installed stages for iPhone and Mac', lang)}: {number}/{count}"))
    codes = sifac_install.preflight(root, kit, codes)
    work = sifac_units.Preparation(root, kit, codes, android=bool(params.get("android") or state and state["android"]),
                                   packs=sifac_install.known_packs(root, region))
    try:
        work.run(Progress(job, kit.catalog, lang), folders=_candidate_dirs(KEY), files=[Path(path) for path in files],
                 download=download, http=_http() if download else None, workers=_connections(root), stopped=job.should_stop)
    except archive.Cancelled:
        return i18n.tr(CANCELLED, lang)
    current = sifac_install.current(root, work)
    # Preflight also lists previously installed songs and supporting stages.
    # Only install charts for the songs the user actually selected.
    songs = sorted(set(codes) & set(kit.catalog.songs))
    selected = songs if "all" in wanted else [
        c for c in songs if c in wanted or ("installed" in wanted and c in have)]
    auto = params.get("charts") is True and bool(selected)
    chart_path, note = None, ""
    failed = i18n.tr("Charts unavailable. Retry the song update or add sifac-charts.zip in the chart installer.", lang)
    success = i18n.tr("Beginner, Intermediate and Advanced charts are ready.", lang)
    if auto and not job.should_stop():
        import sifac_charts as charts
        try:
            chart_path = charts.fetch_charts(root, job, _http) if download else charts.cached_charts(root)
            if not chart_path:
                note = failed
            elif current and not charts.install(root, chart_path, selected, [region], dry_run=True)["changed"]:
                chart_path, note = None, success
        except archive.Cancelled:
            return i18n.tr(CANCELLED, lang)
        except (ValueError, OSError, sqlite3.Error, archive.DownloadError) as error:
            if charts.pending(root):
                raise
            job.log(f"{failed} ({type(error).__name__})")
            chart_path, note = None, failed
    if job.should_stop():
        return i18n.tr(CANCELLED, lang)
    if current and chart_path is None:
        return " ".join(filter(None, [i18n.tr(CURRENT, lang), note]))
    with _stopped_server(job) as server:
        _require_server_stopped()
        if not current:
            sifac_install.install(root, work)
        if chart_path:
            try:
                charts.install(root, chart_path, selected, [region])
                note = success
            except (ValueError, OSError, sqlite3.Error) as error:
                if charts.pending(root):
                    raise
                job.log(f"{failed} ({type(error).__name__})")
                note = failed
    job.log(f"{len(codes)} · {', '.join(codes)}")
    result = _finished("The SIFAC songs and stages are installed.", server, lang, None if auto else NEXT_INSTALLED)
    return " ".join(filter(None, [result, note]))


@_translated
def run_repair(job, params):
    """The first two rows of the install list as a tool of their own: what is installed, or everything."""
    what = params.get("what") or "installed"
    if what not in ("installed", "all"):
        raise ValueError(SELECT)
    state = _state(_root(), _region(params))
    if what == "installed" and not (state and state["bank"].units):
        raise ValueError("No SIFAC song is installed yet.")  # the install list has no such row then
    try:
        _kit(_root())
    except ValueError as error:  # This tool has no "Add files": the installer has it.
        raise ValueError(KIT_MISSING_REPAIR if str(error) == KIT_MISSING else str(error)) from error
    # An installation keeps its own choice about the files for Android; a first one gets the default of the install form.
    return run_install(job, {"lang": params.get("lang"), "region": params.get("region"), "units": [what],
                             "download": params.get("download"), "android": not state and sys.platform != "ios",
                             **({"charts": True} if params.get("charts") is True else {})})


@_translated
def stage_options(params):
    """The installed songs; with a song, the installed stages of its group and the slots that use them."""
    lang, state = params.get("lang"), _state(_root(), _region(params))
    if not state:
        return []
    bank, names = state["bank"], _pictures()[1]
    if "song" not in params:
        return [{"value": song, "label": _name(bank, song, lang), "title": bank.title(song), "code": song,
                 **_image(state["slots"][song].get(SLOTS["outdoor"]) or bank.default_stage(song), names),
                 "note": _plays_on(state["slots"][song], lang)} for song in bank.songs]
    song = params["song"]
    if song not in bank.songs:
        return []
    out = []
    for stage in bank.stages:
        if bank.group(stage) == bank.group(song):
            used = [i18n.tr(name.capitalize(), lang) for name, slot in SLOTS.items() if state["slots"][song].get(slot) == stage]
            default = [i18n.tr("the song's own stage", lang)] if stage == bank.default_stage(song) else []
            everywhere = [i18n.tr("Playing now", lang)] if len(used) == len(SLOTS) - 1 else [
                f"{i18n.tr('Playing now', lang)}: {', '.join(used)}"] if used else []
            out.append({"value": stage, "label": " · ".join([_name(bank, stage, lang), *default, *used]),
                        "title": i18n.tr(STAGE_NAMES.get(stage, stage), lang), "code": stage, **_image(stage, names),
                        "slots": [name for name, slot in SLOTS.items() if slot and state["slots"][song].get(slot) == stage],
                        "current": bool(used), "badges": [*everywhere, *default]})
    return out


def _plays_on(slots, lang):
    """The stage of a song, or of each slot when they differ."""
    names = {name: i18n.tr(STAGE_NAMES.get(slots.get(slot), slots.get(slot) or ""), lang)
             for name, slot in SLOTS.items() if slot}
    if len(set(names.values())) == 1:
        return next(iter(names.values()))
    return " · ".join(f"{i18n.tr(name.capitalize(), lang)}: {stage}" for name, stage in names.items())


@_translated
def run_stage(job, params):
    song, stage, slot = params.get("song"), params.get("stage"), params.get("slot", "all")
    grouped = "assignments" in params or "previous_slots" in params
    if not song or not isinstance(song, str) or (not grouped and (not stage or slot not in SLOTS)):
        raise ValueError(SELECT_STAGE)
    lang, root, region = params.get("lang"), _root(), _region(params)
    state = _state(root, region)
    import sifac_install
    if not state or song not in state["bank"].songs:
        raise ValueError(sifac_install.NOT_INSTALLED)
    bank = state["bank"]
    if grouped:
        def decode(key):
            values = params.get(key)
            if (not isinstance(values, dict) or values.keys() != SLOTS.keys() - {"all"} or
                    not all(isinstance(code, str) and code in bank.stages and bank.group(code) == bank.group(song)
                            for code in values.values())):
                raise ValueError(SELECT_STAGE)
            return {SLOTS[name]: code for name, code in values.items()}

        wanted, expected = decode("assignments"), decode("previous_slots")
        if expected != state["slots"][song] and wanted != state["slots"][song]:
            raise ValueError(sifac_install.STAGES_CHANGED)
    with _stopped_server(job) as server:
        _require_server_stopped()
        if grouped:
            changed = sifac_install.choose_slots(root, song, wanted, expected, region=region)
        else:
            changed = sifac_install.choose(root, song, stage, SLOTS[slot], region=region)
    label = _plays_on(wanted, lang) if grouped else _name(bank, stage, lang)
    job.log(f"{_name(bank, song, lang)} → {label}")
    return _finished("The stage is set." if changed else "The song already plays on this stage.", server, lang)


@_translated
def remove_options(params):
    lang, state = params.get("lang"), _state(_root(), _region(params))
    if not state:
        return []
    bank, names = state["bank"], _pictures()[1]
    return [{"value": "all", "label": i18n.tr("All songs and stages", lang) + f" ({_counts(bank, lang)})"},
            *({"value": code, "label": _name(bank, code, lang), "title": _name(bank, code, lang),
               **_image(bank.default_stage(code) if code in bank.songs else code, names)} for code in bank.songs + bank.stages)]


@_translated
def run_remove(job, params):
    lang, root, region, codes = params.get("lang"), _root(), _region(params), _codes(params)
    state = _state(root, region)
    import sifac_install
    if not state:
        raise ValueError(sifac_install.NOT_INSTALLED)
    with _stopped_server(job) as server:
        _require_server_stopped()
        left, result = sifac_install.remove_with_charts(root, None if "all" in codes else codes, region=region)
        if result:
            _chart_report(job, result, {"removed": CHARTS_REMOVED}, lang)
    for code in state["bank"].units:
        if code not in left:
            job.log(_name(state["bank"], code, lang))
    kept = [code for code in codes if code in left]
    if kept:
        job.log(i18n.tr("Still used by an installed song", lang) + ": " + ", ".join(kept))
    if not any(code not in left for code in state["bank"].units):
        # Nothing went (the stage is still in use): do not say "removed".
        return _finished(NOTHING_REMOVED, server, lang, i18n.tr("Still used by an installed song", lang) + ": " +
                         ", ".join(kept) if kept else None)
    return _finished("The SIFAC songs and stages are removed.", server, lang, NEXT_REMOVED)


def _settled(root):
    """sifac_charts, after work on the songs or their charts that was cut off is finished or taken back."""
    ensure_repo_on_path()
    import sifac_charts
    from database_maintenance import BusyError, guard
    try:
        with guard(root):
            sifac_charts.recover(root)
    except BusyError:
        pass
    return sifac_charts


def _chart_songs(root):
    """({song: (its bank, the regions that have it)}, {region: {song: its converted charts}}) of what is installed."""
    have = _settled(root).status(root)["regions"]
    import sifac_install
    songs = {}
    for region in have:
        try:
            state = sifac_install.state(root, region)
        except ValueError:  # A region without all of its databases has no SIFAC songs.
            continue
        for code in state["bank"].songs if state else ():
            songs.setdefault(code, (state["bank"], []))[1].append(region)
    return songs, have


def _chart_status(songs, have, lang):
    """The status line: in each region, how many of its SIFAC songs have converted charts."""
    counts = {region: [code for code, (_, regions) in songs.items() if region in regions] for region in have}
    return i18n.tr("Songs with converted charts", lang) + ": " + " · ".join(
        f"{region.upper()} {sum(code in have[region] for code in codes)}/{len(codes)}" for region, codes in counts.items() if codes)


def _chart_note(code, regions, have, lang):
    """What a row says of a song's converted charts: the regions that have them when not all have, and damage."""
    holders = [region for region in have if code in have[region]]
    if not holders:
        return []
    note = [i18n.tr("converted charts", lang) + ("" if holders == regions else ": " + ", ".join(map(str.upper, holders)))]
    if any(chart["file"] != "ok" for region in holders for chart in have[region][code]["charts"].values()):
        note.append(i18n.tr(CHARTS_DAMAGED, lang))
    return note


def _chart_leftovers(root):
    """The songs whose converted chart files are here though no region lists them, as after a restored backup."""
    import sifac_charts
    return sorted(sifac_charts.status(root)["leftovers"])


def _packages():
    """The chart packages among the SIFAC add-on files: the ZIP files that have the manifest of the converter.

    A name stands for the file of the first folder that has it, as in ``_locate``.
    """
    ensure_repo_on_path()
    from sifac_charts import MANIFEST
    out, seen = [], set()
    for folder in map(Path, _candidate_dirs(KEY)):
        for path in sorted(folder.iterdir()) if folder.is_dir() else ():
            if path.name in seen or path.suffix.lower() != ".zip" or not path.is_file():
                continue
            seen.add(path.name)
            try:
                with zipfile.ZipFile(path) as archive:
                    archive.getinfo(MANIFEST)
            except (KeyError, OSError, zipfile.BadZipFile):
                continue
            out.append({"value": path.name, "label": path.name})
    import sifac_charts
    if sifac_charts.cached_charts(_root()):
        out.append({"value": "@sifac-archive", "label": "Archive.org · sifac-charts.zip"})
    return out


def _chart_report(job, result, words, lang, regions=REGIONS):
    """A line for each list of a sifac_charts result that has songs, for the given regions."""
    for region, lists in result["regions"].items():
        for key, text in words.items():
            if lists.get(key) and region in regions:
                job.log(f"{region.upper()} · {i18n.tr(text, lang)}: {', '.join(lists[key])}")


@_translated
def chart_options(params):
    """The installed songs and the status of their converted charts; with a selection, the chart packages that are here."""
    if "units" in params:
        return _packages()
    lang, root = params.get("lang"), _root()
    songs, have = _chart_songs(root)
    if not songs:
        return []
    names = _pictures()[1]
    out = [{"value": "all", "label": f"{i18n.tr('All installed songs that the chart package has', lang)} ({len(songs)})",
            "note": _chart_status(songs, have, lang)}]
    for code, (bank, regions) in songs.items():
        label = [_name(bank, code, lang), *_chart_note(code, regions, have, lang)]
        out.append({"value": code, "label": " · ".join(label), "title": label[0], "note": " · ".join(label[1:]),
                    **_image(bank.default_stage(code), names)})
    return out


@_translated
def run_charts(job, params):
    lang, root, codes = params.get("lang"), _root(), _codes(params)
    charts = _settled(root)
    files = _addon_list(params.get("addon"))
    path = (charts.cached_charts(root) if files == ["@sifac-archive"] else
            _locate(KEY, files[0]) if len(files) == 1 else None)
    if not path:
        raise ValueError(charts.NO_PACKAGE)
    wanted = None if "all" in codes else codes
    job.log(i18n.tr("Checking the chart package", lang))
    # Everything is checked and tried first: a package that cannot be installed leaves the server running.
    plan = charts.install(root, path, wanted, dry_run=True)
    if not plan["changed"]:
        return i18n.tr(CHARTS_CURRENT if any(lists["unchanged"] for lists in plan["regions"].values()) else CHARTS_NO_SONG, lang)
    with _stopped_server(job) as server:
        _require_server_stopped()
        result = charts.install(root, path, wanted)
    songs, have = _chart_songs(root)
    # A region without SIFAC songs has nothing to say: there the whole package is "skipped".
    _chart_report(job, result, {"installed": CHARTS_INSTALLED, "skipped": CHARTS_SKIPPED, "absent": CHARTS_ABSENT}, lang,
                  {region for _, regions in songs.values() for region in regions})
    job.log(_chart_status(songs, have, lang))
    return _finished("The converted SIFAC charts are installed.", server, lang)


@_translated
def chart_remove_options(params):
    """The songs that have converted charts in a region, or files that converted charts left."""
    lang, root = params.get("lang"), _root()
    songs, have = _chart_songs(root)
    left = _chart_leftovers(root)
    codes = sorted({*left, *(code for charts in have.values() for code in charts)})
    if not codes:
        return []
    names, out = _pictures()[1], [{"value": "all", "label": f"{i18n.tr('All converted charts', lang)} ({len(codes)})",
                                   "note": _chart_status(songs, have, lang)}]
    for code in codes:
        bank, regions = songs.get(code, (None, []))
        label = [_name(bank, code, lang) if bank else code, *_chart_note(code, regions, have, lang),
                 *([i18n.tr(CHARTS_LEFT, lang)] if code in left else [])]
        out.append({"value": code, "label": " · ".join(label), "title": label[0], "note": " · ".join(label[1:]),
                    **(_image(bank.default_stage(code), names) if bank else {})})
    return out


@_translated
def run_chart_remove(job, params):
    lang, root, codes = params.get("lang"), _root(), _codes(params)
    listed = {code for charts in _chart_songs(root)[1].values() for code in charts} | set(_chart_leftovers(root))
    wanted = sorted(listed) if "all" in codes else codes
    if not listed or not set(wanted) <= listed:
        raise ValueError(NO_CHARTS)
    import sifac_charts
    with _stopped_server(job) as server:
        _require_server_stopped()
        result = sifac_charts.remove(root, wanted)
    _chart_report(job, result, {"removed": CHARTS_REMOVED, "lost": sifac_charts.LOST}, lang)
    if result["leftovers"]:
        job.log(f"{i18n.tr(CHARTS_REMOVED, lang)}: {', '.join(result['leftovers'])}")
    return _finished("The converted SIFAC charts are removed.", server, lang, NEXT_CHARTS_REMOVED)
