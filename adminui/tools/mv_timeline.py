"""Server content: install an MV timeline pack (.sifasmv, or an old livetimeline .zip) and restore
an MV timeline that MV Studio or a pack replaced.

Both run as admin jobs: the pack is read and validated first (nothing is written for a refused
pack), then the game server is stopped with installation_server (as the add-on installers do) and
mv_timeline_pack.install_pack / mv_studio_stock.restore_mv_timeline write under the database
maintenance guard, with a restorable backup. The timeline of a platform the pack has none for is
made from the other one. The source MV's original timeline the check needs is read from this server
(either game's will do), or downloaded through modtools when it is not here.
"""
import functools
import hashlib
import io
import os
from pathlib import Path
import zipfile

from adminui import i18n, serverctl
from adminui.serverctl import installation_server
from adminui.tools.common import ensure_repo_on_path
from adminui.tools.installers import _addon_list, _candidate_dirs, _checked_addon_name, _locate
import unity_platforms

KEY = "mvpack"
SONG_KEY = "mvsong"
EXTENSIONS = (".sifasmv", ".zip")
REGION_CHOICES = {"gl": ("gl",), "jp": ("jp",), "both": ("gl", "jp"), "auto": None}  # None: see _regions_of


def repo_root():
    # Desktop admin starts in the data directory. On mobile, the runtime
    # supplies the same cwd while __file__ points into the packaged code.
    # Use the data directory for plans, originals, backups and restores.
    from adminui.jobs import MANAGER
    return Path(MANAGER._runtime_root).resolve()


def _modules():
    ensure_repo_on_path()
    import mv_studio_stock
    import mv_timeline_pack
    return mv_timeline_pack, mv_studio_stock


def _modtools():
    """(stage track counter, original(region, asset_id, platform), check(raw, platform, region, asset_id,
    editor)) from modtools' MV Studio. Without it there is no counter and no check (nor with an older modtools
    whose check_editor_bytes does not answer with UncheckedValues).

    ``check`` is mv_timeline_pack.install_pack's: None when a timeline is exactly what this MV Studio
    writes, else the English reason it could not be confirmed (a newer MV Studio, data changed
    elsewhere, or a check that could not run, e.g. without its original).

    ``original`` is the 3D MV's TRUE stock timeline for a platform, read from this server or
    downloaded; one job fetches each original once."""
    try:
        from adminui.tools.assets_extract import _ensure_modtools_on_path
        _ensure_modtools_on_path()
        from webtools.core import mv_studio_timeline as timeline
        from webtools.core import mv_timeline_platform as platform
    except Exception:  # noqa: BLE001 - optional companion
        return None, functools.partial(_modules()[0].download_original, repo_root()), None
    root = str(repo_root())
    cache = {}

    pack_module, stock = _modules()

    def template_of(region, asset_id, platform_name, download):
        if not stock.replaced_elsewhere(root, region=region, asset_id=asset_id):
            return platform.template(root, region, asset_id, platform_name, download=download)
        raw = (pack_module.download_original(root, region, asset_id, platform_name) if download
               else stock.local_originals(root, region=region, asset_id=asset_id).get(platform_name))
        if raw is None:
            raise ValueError(pack_module.ORIGINAL_DOWNLOAD)
        return raw

    def original(region, asset_id, platform_name):
        key = (region, asset_id, platform_name)
        if key not in cache:
            cache[key] = template_of(region, asset_id, platform_name, True)
        return cache[key]

    def reference(region, asset_id, platform_name):
        """The original to check against. One that was made from the other game's one here spares a download."""
        for source in (platform_name, unity_platforms.other(platform_name)):
            if (region, asset_id, source) in cache:
                raw = cache[region, asset_id, source]
            else:
                try:
                    raw = template_of(region, asset_id, source, False)
                except ValueError:  # not here
                    continue
            if source == platform_name:
                return raw
            try:
                return unity_platforms.fit(raw, platform_name)[0]
            except unity_platforms.CannotFit:
                pass
        return original(region, asset_id, platform_name)

    counted = {}

    def tracks(raw):
        key = hashlib.sha256(raw).digest()
        if key not in counted:
            counted[key] = len(platform.stage_bound_tracks(timeline.parse_timeline(raw, "pack")["tracks"]))
        return counted[key]

    check = None
    if hasattr(platform, "check_editor_bytes") and hasattr(platform, "UncheckedValues"):
        def check(raw, platform_name, region, asset_id, editor=None):
            try:
                template = reference(region, asset_id, platform_name)
            except Exception:  # noqa: BLE001 - no original: the check says it could not run
                template = None
            pack_format = editor.get("timelineFormat") if isinstance(editor, dict) else None
            try:
                platform.check_editor_bytes(raw, template, pack_format=pack_format)
            except platform.UncheckedValues as error:
                # Another program, or an original that was made here, packs the same content in another way.
                if error.reason != "unchecked" and _writes_the_same(platform, raw, template):
                    return None
                return str(error)
            return None

    return tracks, original, check


def _writes_the_same(platform, raw, template):
    try:
        return unity_platforms.same_content(platform.convert_parsed(raw, template), raw)
    except Exception:  # noqa: BLE001 - what check_editor_bytes said stays
        return False


def _is_pack(path):
    """A .sifasmv, or a zip that looks like an old livetimeline zip or holds some. A damaged or crafted zip
    (whatever zipfile raises for it: mv_timeline_pack.ZIP_ERRORS) is not a pack; it never breaks the list."""
    if _song_pack_module().is_song_pack(path):
        return False
    if path.lower().endswith(".sifasmv"):
        return True
    info = os.stat(path)
    return _looks_like_a_pack(path, info.st_size, info.st_mtime_ns)


@functools.lru_cache(maxsize=1024)  # the drop folder is shared with large add-ons
def _looks_like_a_pack(path, _size, _changed):
    pack_module, _ = _modules()

    def looks(file, inner=False):
        with zipfile.ZipFile(file) as archive:
            infos = [info for info in archive.infolist() if not info.filename.startswith("__MACOSX/")]
            texts = [info for info in infos if info.filename.lower().endswith(".txt")]
            if len(infos) > (pack_module.MAX_ENTRIES if texts or inner else pack_module.MAX_INSIDE):
                return False
            if pack_module.MANIFEST in archive.namelist():
                return pack_module.is_timeline_archive(archive)
            if texts:  # other add-ons have a text and a Unity file, too
                return any(b"live_timeline_file" in archive.open(info).read(pack_module.MAX_TXT_BYTES) for info in texts)
            if inner:
                return False
            first = next((info for info in infos if info.filename.lower().endswith((".zip", ".sifasmv"))), None)
            return (first is not None and first.file_size <= pack_module.native.MAX_TIMELINE_BYTES
                    and looks(io.BytesIO(archive.read(first)), inner=True))
    try:
        return bool(looks(path))
    except pack_module.ZIP_ERRORS:
        return False


def _list_packs(key, accepts):
    seen, out = set(), []
    for folder in _candidate_dirs(key):
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if name in seen or not name.lower().endswith(EXTENSIONS) or not os.path.isfile(path):
                continue
            seen.add(name)
            try:
                _checked_addon_name(name)
            except ValueError:
                continue  # Ignore files the install form cannot accept.
            if accepts(path):
                out.append({"value": name, "label": name})
    return out


def _pack_file(name):
    """(bytes, sha256 hex) of a drop-folder pack file, read once (within the reader's size limit)."""
    pack_module, _ = _modules()
    path = _locate(KEY, _checked_addon_name(name))
    if not path:
        raise FileNotFoundError(f"{name}: not found in the drop folders")
    if _song_pack_module().is_song_pack(path):
        raise ValueError("Use Install MV for a full MV song package.")
    data = pack_module._bytes(path)
    return data, hashlib.sha256(data).hexdigest()


def _read(name):
    pack_module, _ = _modules()
    return pack_module.read_any(_pack_file(name)[0])


def _summary(pack, lang):
    manifest = pack["manifest"]
    song = manifest.get("song") or {}
    source = manifest.get("source") or {}
    parts = [i18n.tr("Legacy live timeline zip", lang) if pack.get("legacy") else manifest["name"]]
    if song:
        parts.append(f"{song.get('liveId')} {song.get('title') or ''}".strip())
    if source:
        parts.append(i18n.tr("source", lang) + f" {source['region'].upper()} {source['assetId']}")
    parts.append(i18n.tr("stage", lang) + ": " + i18n.tr("yes" if manifest.get("stage") else "no", lang))
    parts.append(", ".join(sorted(pack["timelines"])))
    return " · ".join(parts)


def camera_options(params):
    """The old menu lists ZIPs, with the same validated slot choices as the pack installer."""
    if params.get("addon"):
        return pack_options(params)
    return [item for item in pack_options(params) if item["value"].lower().endswith(".zip")]


def pack_options(params):
    """No addon: the pack files. With addon: target slots, the pack's own target first (the default)."""
    lang = params.get("lang")
    name = params.get("addon")
    if not name:
        return _list_packs(KEY, _is_pack)
    try:
        several = "," in name and not _locate(KEY, _checked_addon_name(name))  # the form joins the names of several files
        if several or _modules()[0].inside(_pack_file(name)[0]):
            return []  # every one goes into the slot it names
    except FileNotFoundError:
        return []
    pack = _read(name)
    manifest = pack["manifest"]
    target = manifest["target"]["assetId"]
    options = [{"value": str(target), "label": i18n.tr("Pack target", lang) + f" {target} — " + _summary(pack, lang)}]
    source = (manifest.get("source") or {}).get("assetId")
    if source and source != target:
        options.append({"value": str(source), "label": i18n.tr("Source slot", lang) + f" {source}"})
    song = (manifest.get("song") or {}).get("liveId")
    if song:
        import mv_studio_manage as manage
        for region in ("gl", "jp"):
            try:
                with manage._read_master(repo_root(), region, catalogs=False) as database:
                    rows = database.execute("SELECT position,live_3d_asset_master_id FROM m_live_mv WHERE live_id=? "
                                            "ORDER BY position", (song,)).fetchall()
            except ValueError:
                continue
            for position, asset in rows:
                if str(asset) not in {option["value"] for option in options}:
                    options.append({"value": str(asset), "label": i18n.tr("MV", lang) + f" {position} — 3D {asset}"})
            break
    return options


def _target(params, pack):
    custom = str(params.get("target_custom") or "").strip()
    chosen = custom or str(params.get("target") or "").strip()
    if not chosen:
        return pack["manifest"]["target"]["assetId"]
    if not chosen.isdigit() or not 0 < int(chosen) <= 2 ** 31 - 1:
        raise ValueError("Choose the 3D MV slot to install into.")
    return int(chosen)


def _stage_count(tracks, pack):
    """The most stage-bound tracks of the pack's timelines, or None (no counter, or unreadable)."""
    if tracks is None:
        return None
    try:
        return max(int(tracks(raw)) for raw in pack["timelines"].values())
    except Exception:  # noqa: BLE001 - the count is advisory
        return None


class _ConsentNeeded(ValueError):
    """Nothing was installed: the job needs the user's explicit choice. adminui.jobs puts ``consent``
    ({code, param, title, message, accept, items}, in the job's language) on the job's done event; the
    panel asks and runs the job again with ``param`` set to true."""

    def __init__(self, message, consent):
        super().__init__(message)
        self.consent = consent


def _consent_unchecked(error, lang, digest):
    """The question for an UncheckedValues answer of install_pack (code UNCHECKED_VALUES). ``pack`` is the
    sha256 of the file asked about: the panel sends it back as ``consent_pack`` with accept_unchecked, and
    the consent holds only for that same file."""
    items = [f"{item['platform']}: " + i18n.tr(item["text"], lang) for item in error.items]
    message = i18n.tr(str(error), lang)
    return _ConsentNeeded(message, {
        "code": error.code, "param": "accept_unchecked", "message": message, "items": items, "pack": digest,
        "title": i18n.tr("Install without checking the timeline values?", lang),
        "accept": i18n.tr("Install anyway (values not checked)", lang)})


def _translated(run):
    """A refusal's message in the job's language (the stores raise fixed English messages)."""
    @functools.wraps(run)
    def wrapper(job, params):
        try:
            return run(job, params)
        except _ConsentNeeded:
            raise  # already in the job's language, with the question for the panel
        except ValueError as error:
            text = str(error)
            labels = getattr(error, "labels", None)
            if labels:  # a refused conversion names the tracks concerned
                job.log(", ".join(str(label) for label in labels))
            translated = i18n.tr(text, params.get("lang"))
            if translated == text:
                raise
            raise ValueError(translated) from error
    return wrapper


@_translated
def run_install(job, params):
    lang = params.get("lang")
    pack_module, _ = _modules()
    names = _addon_list(params.get("addon"))
    if not names:
        raise ValueError("Select a file first (drop it into Download/sukusta/mvtimeline or …/addons).")
    if (params.get("region") or "gl") not in REGION_CHOICES:
        raise ValueError("Choose GL, JP or both.")
    regions = REGION_CHOICES[params.get("region") or "gl"]
    # The files are read once: what is checked, asked about and installed are these bytes.
    files = [(name, *_pack_file(name)) for name in names]
    digest = files[0][2] if len(files) == 1 else hashlib.sha256("".join(each for _, _, each in files).encode()).hexdigest()
    # The user's "Install anyway (values not checked)": only an explicit true, from the consent question about
    # this same file (its sha256). Another file dropped under the name meanwhile is asked about again.
    accept_unchecked = params.get("accept_unchecked") is True and params.get("consent_pack") == digest
    if params.get("accept_unchecked") is True and isinstance(params.get("consent_pack"), str) and not accept_unchecked:
        job.log(i18n.tr("The pack file changed after you were asked, so it is asked about again.", lang))
    if len(files) == 1:
        return install_data(job, params, files[0][1], digest, regions, accept_unchecked)
    several = [item for name, data, _ in files for item in (pack_module.inside(data) or [(name, data)])]
    return install_several(job, params, several, digest, regions, accept_unchecked)


def install_data(job, params, data, digest, regions, accept_unchecked=False):
    """Install the bytes of a pack, an old zip, or a zip of several. ``regions`` None: those each one is for."""
    several = _modules()[0].inside(data)
    if several:
        return install_several(job, params, several, digest, regions, accept_unchecked)
    job.progress(0, 1)
    said = _install_pack(job, params, data, digest, regions, accept_unchecked, _modtools())
    job.progress(1, 1)
    return _installed(said, params.get("lang"))


def install_several(job, params, several, digest, regions, accept_unchecked):
    """[(name, bytes)]: every one goes into the slot it names."""
    lang, tools, said = params.get("lang"), _modtools(), []
    params = {**params, "target": None, "target_custom": None}
    tracks, original, check = tools
    # Local to this submission, even when the worker is reused for a later job.
    backed_up_regions = set()
    job.progress(0, len(several))
    if check is not None:
        if not accept_unchecked:  # one question for all, while nothing is installed
            _ask_about_all(job, several, regions, original, check, lang, digest)
        tools = tracks, original, lambda *arguments: None
    for number, (inner, content) in enumerate(several):
        job.log(inner)
        try:
            said += [f"{inner}: {line}" for line in _install_pack(
                job, params, content, digest, regions, accept_unchecked, tools, backed_up_regions=backed_up_regions)]
        except ValueError as error:
            if number and not isinstance(error, _ConsentNeeded):
                raise ValueError(i18n.tr("Installed before this error: {count} of {total}.", lang).format(
                    count=number, total=len(several)) + f" {inner}: " + i18n.tr(str(error), lang)) from error
            raise
        job.progress(number + 1, len(several))
    return _installed(said, lang)


def _installed(said, lang):
    return "\n".join([i18n.tr("MV timeline pack installed — restart the server to apply.", lang), *dict.fromkeys(said)])


def _regions_of(pack, target):
    """The games a pack is for when the user does not choose: that of its MV; both for an old zip, as the tool did that
    these zips were made for, as far as they have the slot."""
    import mv_studio_manage as manage

    source = pack["manifest"].get("source")
    if source:
        return (source["region"],)
    found = []
    for region in ("gl", "jp"):
        with manage._read_master(repo_root(), region, catalogs=False) as database:
            if database.execute("SELECT 1 FROM m_live_3d_asset WHERE id=?", (target,)).fetchone():
                found.append(region)
    return tuple(found) or ("gl",)


def _ask_about_all(job, several, regions, original, check, lang, digest):
    pack_module, _ = _modules()
    items = []
    for inner, content in several:
        pack = pack_module.read_any(content)
        if pack["legacy"]:
            continue  # install_pack says that these are not checked
        first = pack_module.plan_install(repo_root(), pack, regions=regions or _regions_of(pack, _target({}, pack)), originals=original)["regions"][0]
        items += [{"platform": f"{inner} ({item['platform']})", "text": item["text"]} for item in pack_module._check_values(
            check, pack, first["region"], first["sourceAssetId"], job.log)]
    if items:
        raise _consent_unchecked(pack_module.UncheckedValues(items), lang, digest)


def _install_pack(job, params, data, digest, regions, accept_unchecked, tools, *, backed_up_regions=None):
    """Install one pack or old zip. ``digest`` is that of the whole file, for the consent question. Returns the lines the
    result needs besides its success."""
    lang = params.get("lang")
    pack_module, _ = _modules()
    tracks, original, check = tools
    pack = pack_module.read_any(data)
    target = _target(params, pack)
    regions = regions or _regions_of(pack, target)
    apply_stage = bool(params.get("apply_stage", True))
    job.log(_summary(pack, lang))
    plan = pack_module.plan_install(repo_root(), pack, regions=regions, target_asset_id=target,
                                    apply_stage=apply_stage, originals=original, log=job.log)
    for item in plan["regions"]:
        usage = item["usage"]
        job.log(f"[{item['region']}] 3D {item['assetId']} ← {item['sourceAssetId']} · "
                + i18n.tr("stage", lang) + ": " + i18n.tr("yes" if item["stage"] else "no", lang)
                + " · " + ", ".join(f"{platform}={state}" for platform, state in sorted(item["platforms"].items()))
                + " · MV " + ", ".join(f"{live}/{position}" for live, position in usage["mv"])
                + (" · " + i18n.tr("3D lives", lang) + " " + ", ".join(sorted({str(live) for live, _ in usage["rhythm"]}))
                   if usage["rhythm"] else ""))
    # The stage-bound track count, before anything is written or the server stops.
    count = _stage_count(tracks, pack)
    if count is not None and any(item["crossSlot"] for item in plan["regions"]):
        job.log(i18n.tr("Stage-bound tracks in this timeline: ", lang) + str(count))
        for item in plan["regions"]:
            if item["stageWarning"]:
                job.log(f"⚠ [{item['region']}] " + i18n.tr(pack_module.WARN_STAGE, lang))
    # What the install checks beyond structure (a shared pack's values could be anything).
    if check is None:
        job.log(i18n.tr("The pack's timeline values are checked for structure only: install the asset editing "
                        "tools (modtools) to check that MV Studio made them.", lang))
    try:
        result = pack_module.install_pack(
            repo_root(), pack, regions=regions, target_asset_id=target, apply_stage=apply_stage,
            backup=bool(params.get("backup", True)), log=lambda line: job.log(i18n.tr(line, lang)),
            around_writes=lambda: installation_server(job.log, stop=params.get("stop_server", True), restart=False),
            stage_tracks=tracks, originals=original, check=check, accept_unchecked=accept_unchecked,
            backed_up_regions=backed_up_regions)
    except pack_module.UncheckedValues as error:
        for item in error.items:
            job.log(f"⚠ {item['platform']}: " + i18n.tr(item["text"], lang))
        raise _consent_unchecked(error, lang, digest) from None
    said = []
    for warning in result["warnings"]:
        if warning["code"] == "stage-not-applied" and count is not None:
            continue  # logged with its count before the write
        detail = f" ({warning['platform']})" if warning.get("platform") else ""
        if warning.get("stageBoundTracks") is not None:
            detail = " (" + i18n.tr("Stage-bound tracks in this timeline: ", lang) + str(warning["stageBoundTracks"]) + ")"
        if warning.get("reason"):
            detail += ": " + i18n.tr(warning["reason"], lang)
        if warning.get("note"):
            detail += ": " + unity_platforms.sentence([warning["note"]], lang)
        if warning.get("names"):
            detail += " (" + ", ".join(warning["names"][:5]) + (" …" if len(warning["names"]) > 5 else "") + ")"
        line = i18n.tr(warning["text"], lang) + detail
        job.log(f"⚠ [{warning['region']}] " + line)
        if warning["code"] in ("missing-platform", "different-timelines"):
            said.append(line)  # one of the two games does not play what the other one does
    return said


def _song_pack_module():
    ensure_repo_on_path()
    import mv_song_pack
    return mv_song_pack


def song_pack_options(_params):
    return _list_packs(SONG_KEY, _song_pack_module().is_song_pack)


def install_song_path(job, path, *, lang=None, root=None, expected_sha256=None):
    """Install a picker-approved full MV through the normal server lifecycle."""
    from adminui.jobs import MANAGER

    package = _song_pack_module()
    options = {"expected_sha256": expected_sha256} if expected_sha256 is not None else {}
    metadata = package.describe(path, include_sha256=True) if options else package.describe(path)
    if options and metadata["sha256"] != expected_sha256:
        raise ValueError("The selected MV package has changed. Open it again to review it.")
    job.log(f"{metadata['name']} · {metadata['region'].upper()} · MV {metadata['liveId']}")
    job.progress(0, 1)
    if job.should_stop():
        return None
    managed = serverctl._controller is not None
    with installation_server(job.log, stop=True, restart=managed):
        if job.should_stop():
            return None
        try:
            result = package.install_package(Path(root if root is not None else MANAGER._runtime_root), path, **options)
        except Exception as error:
            error.server_stopped = True  # run_install_song says so
            raise
    job.progress(1, 1)
    if result.get("iosProblem"):
        job.log(f"⚠ iOS: {result['iosProblem']}")
    return result


@_translated
def run_install_song(job, params):
    """Install MV. A refusal ends with what happened to the server, in the language of the page."""
    from adminui.tools.installers import joined, server_note
    try:
        return _install_song(job, params)
    except _ConsentNeeded:
        raise
    except (ValueError, RuntimeError) as error:
        if not isinstance(error, ValueError) and type(error) is not RuntimeError:
            raise  # e.g. another tool holds the server: that message is complete
        lang = params.get("lang")
        told = (ValueError if isinstance(error, ValueError) else RuntimeError)(joined(
            i18n.tr(str(error), lang),
            server_note(getattr(error, "server_stopped", False), lang)))
        if getattr(error, "labels", None):
            told.labels = error.labels
        raise told from error


def _install_song(job, params):
    name = params.get("addon")
    if isinstance(name, list):
        name = name[0] if len(name) == 1 else None
    if not name or not _checked_addon_name(name).lower().endswith(EXTENSIONS):
        raise ValueError("Choose one MV package (.sifasmv or .zip).")
    path = _locate(SONG_KEY, name)
    if path is None:
        raise ValueError("The selected MV package is no longer available.")
    lang = params.get("lang")
    result = install_song_path(job, path, lang=lang)
    if result is None:
        return i18n.tr("MV installation cancelled.", lang)
    if result["target"] == "editor":
        text = "MV installed. Open 3D MV and choose Load MV from game."
    elif "ios" in result["platforms"]:
        text = "MV installed. With the server running, reconnect the GL game and check the MV list."
    else:
        text = "MV installed. With the server running, reconnect the GL Android game and check the MV list."
    text = i18n.tr(text, lang)
    if result.get("iosProblem"):
        text += " " + i18n.tr("The GL iOS game cannot play this MV, because its files could not be converted. "
                              "The log says why.", lang)
    return text


def override_options(params):
    """Every MV timeline override of both regions (MV Studio's "apply to game" and installed packs)."""
    lang = params.get("lang")
    _, stock = _modules()
    out = []
    for region in ("gl", "jp"):
        try:
            items = stock.list_mv_timelines(repo_root(), region=region)
        except ValueError:
            continue
        for item in items:
            source = item.get("source")
            label = [f"{region.upper()} · 3D {item['assetId']}"]
            if source:
                label.append(i18n.tr("source", lang) + f" {source['assetId']}")
            if item["stage"]["changed"]:
                label.append(i18n.tr("stage changed", lang))
            label.append(", ".join(f"{platform} {i18n.tr(state, lang)}" for platform, state in
                                   sorted(item["platforms"].items())))
            if item["lives"]:
                label.append(i18n.tr("lives", lang) + " " + ", ".join(str(live) for live in item["lives"]))
            out.append({"value": f"{region}:{item['assetId']}", "label": " · ".join(label)})
    return out


@_translated
def run_restore(job, params):
    lang = params.get("lang")
    _, stock = _modules()
    import database_maintenance

    value = str(params.get("override") or "")
    region, _, asset = value.partition(":")
    if region not in ("gl", "jp") or not asset.isdigit():
        raise ValueError("Choose an installed MV timeline to restore.")
    asset_id = int(asset)
    current = stock.describe_mv_timeline(repo_root(), region=region, asset_id=asset_id)
    if not current["override"]:
        return i18n.tr("This MV already plays its original timeline.", lang)
    job.progress(0, 1)
    with installation_server(job.log, stop=params.get("stop_server", True), restart=False):
        with database_maintenance.guard(repo_root()):
            stock.restore_mv_timeline(repo_root(), region=region, asset_id=asset_id,
                                      expected_key=current["timelineKey"], backup=bool(params.get("backup", True)),
                                      log=job.log)
    job.progress(1, 1)
    return i18n.tr("The original MV timeline and stage are back — restart the server to apply.", lang)
