"""Remove MV: review, then remove, an installed MV.

MVs installed from an MV file (.sifasmv) go through mv_song_remove, which takes out exactly what the
installation added. MVs made in MV Studio go through MV Studio's own removal (mv_studio_manage). The
panel (web/ui/mv-remove.js) shows the review, asks for confirmation and sends the review token back.
"""
import json
from pathlib import Path
import re
import sqlite3

from adminui import i18n, serverctl
from adminui.serverctl import installation_server
from adminui.tools.common import ensure_repo_on_path

_VALUE = re.compile(r"(pack|incomplete|cleanup):([0-9]{1,9})\Z|studio:(gl|jp):([0-9]{1,9})\Z")
_TOKEN = re.compile(r"[0-9a-f]{64}\Z")

SELECT = "Select an installed MV."
NOT_INSTALLED = "This MV is not installed. It may have been removed already."
REVIEW_FIRST = "Review the removal first."


def _modules():
    ensure_repo_on_path()
    import mv_song_remove
    import mv_studio_manage
    return mv_song_remove, mv_studio_manage


def _root():
    from adminui.jobs import MANAGER
    return Path(MANAGER._runtime_root)


def _pack_dirs():
    """The MV folders the installer reads, where an older install's MV file may still be."""
    from adminui.tools.installers import _candidate_dirs

    remover, _ = _modules()
    folders = []
    try:
        folders += [Path(path) for path in _candidate_dirs("mvsong")]
    except (OSError, ValueError):
        pass
    root = _root()
    folders += [root / "assets/package/mvsong", root / "modded/imported"]
    seen, result = set(), []
    for folder in folders + list(remover._default_pack_dirs(root)):
        key = str(folder)
        if key not in seen:
            seen.add(key)
            result.append(folder)
    return result


def _label(parts):
    return " · ".join(str(part) for part in parts if part not in (None, ""))


def options(params=None):
    """Installed MVs: from MV files first, then installs that stopped halfway, then MV Studio songs."""
    lang = (params or {}).get("lang")
    remover, manage = _modules()
    root = _root()
    out = []
    try:
        installed, failed = remover.list_installed(root), None
    except (ValueError, OSError, sqlite3.Error) as error:
        # A runtime without GL data (or with a GL catalog that cannot be read) still lists the songs
        # made in MV Studio, which are removed through their own catalogs.
        installed, failed = [], error
    notes = {"incomplete": "installation did not finish", "cleanup": "removed; its files are not all cleaned up yet"}
    for song in installed:
        if song["kind"] in notes:
            out.append({"value": f"{song['kind']}:{song['liveId']}", "kind": song["kind"],
                        "label": _label([song["title"], song["liveId"], song.get("packFile"),
                                         i18n.tr(notes[song["kind"]], lang)])})
            continue
        out.append({"value": f"pack:{song['liveId']}", "kind": "pack",
                    "label": _label([song["title"], song["liveId"], song.get("packFile"),
                                     i18n.tr("installed from an MV file", lang)])})
    for region in ("gl", "jp"):
        try:
            songs = manage.list_mv_songs(root, region=region)
        except (ValueError, OSError, sqlite3.Error):
            continue  # this region's catalogs cannot be read: the other region's songs are still listed
        for song in songs:
            if song.get("source") in ("pack", "sifac"):
                continue  # listed above, or removed with the SIFAC tools
            out.append({"value": f"studio:{region}:{song['liveId']}", "kind": "studio",
                        "label": _label([song["title"], f"{region.upper()} {song['liveId']}",
                                         i18n.tr("made in MV Studio", lang)])})
    if failed is not None and not out and str(failed) != remover.INCOMPLETE:
        raise ValueError(i18n.tr(str(failed), lang)) from failed
    return out


def _selection(value):
    match = _VALUE.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError(SELECT)
    if match[1]:
        return match[1], "gl", int(match[2])
    return "studio", match[3], int(match[4])


def _count(value):
    return sum(value.values()) if isinstance(value, dict) else int(value or 0)


_NAME_LANGUAGES = {"ko": ("ko", "en"), "ja": ("en",), "en": ("en",)}  # GL has no Japanese dictionary


def _costumes(summary, lang):
    """Costume changes with the costumes' names in the panel's language (the ID where the game has none)."""
    names = summary.get("suitNames") or {}
    order = _NAME_LANGUAGES.get(i18n.normalize(lang) if lang else "en", ("en",))

    def name(suit):
        found = names.get(str(suit)) or {}
        return next((found[code] for code in order if found.get(code)), None) or str(suit)

    return [dict(change, fromName=name(change["from"]), toName=name(change["to"]))
            for change in summary.get("costumes") or []]


def _view(kind, region, review, lang=None):
    """The review in one shape for the panel, whatever removal reviewed it."""
    summary = review["summary"]
    if kind == "studio":
        packs = summary.get("packs") or {}
        users = summary.get("users") or {}
        return {"title": summary.get("title"), "liveId": summary.get("liveId"), "region": region, "kind": kind,
                "source": "studio", "packFile": None, "rows": summary.get("rows") or {},
                "files": [f"assets/stages/{name}" for name in summary.get("stageFiles") or []],
                "packs": {"move": packs.get("quarantine") or [], "kept": packs.get("kept") or [], "unclaimed": []},
                "users": {table: _count(count) for table, count in users.items()} if isinstance(users, dict) else {},
                "costumes": [], "kept": summary.get("kept") or [], "library": [], "versions": 0, "rowKeys": {}}
    return {"title": summary["title"], "liveId": summary["liveId"], "region": region, "kind": summary["kind"],
            "source": summary["source"], "packFile": summary.get("packFile"), "rows": summary["rows"],
            "files": [entry["path"] for entry in summary["files"]], "packs": summary["packs"],
            "users": summary["users"], "costumes": _costumes(summary, lang), "kept": summary["kept"],
            "library": summary.get("library", []), "versions": len(summary.get("versions") or []),
            "rowKeys": summary.get("rowKeys") or {}}


def _translated(run):
    def wrapper(job, params):
        try:
            return run(job, params)
        except ValueError as error:
            text = str(error)
            translated = i18n.tr(text, params.get("lang"))
            if translated == text:
                raise
            raise ValueError(translated) from error
    wrapper.__name__ = run.__name__
    return wrapper


@_translated
def run(job, params):
    lang = params.get("lang")
    value = params.get("installation")
    if isinstance(value, list):
        value = value[0] if len(value) == 1 else None
    kind, region, live_id = _selection(value)
    action = params.get("action", "preview")
    if action not in ("preview", "remove"):
        raise ValueError("Choose preview or remove")
    remover, manage = _modules()
    root = _root()
    try:
        if kind == "studio":
            review = manage.plan_remove_mv_song(root, region=region, live_id=live_id)
        else:
            review = remover.plan(root, live_id, pack_dirs=_pack_dirs())
    except ValueError as error:
        if str(error) in (remover.SELECT, "Select a song registered by MV Studio."):
            raise ValueError(NOT_INSTALLED) from error
        raise
    if action == "preview":
        blocked = [i18n.tr(reason, lang) for reason in review["blocked"]]
        job.log(json.dumps({"event": "mv-remove-review", "action_performed": False, "installation": value,
                            "kind": kind, "region": region, "live_id": live_id,
                            "review_token": review["review_token"], "summary": _view(kind, region, review, lang),
                            "blocked": blocked}, ensure_ascii=False, sort_keys=True))
        if blocked:
            return i18n.tr("Removal blocked: ", lang) + " ".join(blocked)
        return i18n.tr("Review complete. Nothing has been removed yet.", lang)

    token = params.get("review_token")
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ValueError(REVIEW_FIRST)
    # Checked before the server stops, so an out-of-date or blocked review leaves a running server
    # running. The removal checks both again with the databases locked.
    if review["review_token"] != token:
        raise ValueError(remover.STALE)
    if review["blocked"]:
        raise ValueError(review["blocked"][0])
    managed = serverctl._controller is not None
    job.progress(0, 1)
    with installation_server(job.log, stop=True, restart=managed) as server:
        if kind == "studio":
            result = manage.remove_mv_song(root, region=region, live_id=live_id, review_token=token, log=job.log)
            freed, moved = None, result.get("quarantined") or []
        else:
            result = remover.remove(root, live_id, review_token=token, pack_dirs=_pack_dirs(), log=job.log)
            freed, moved = result.get("freedBytes"), result.get("movedPacks") or []
    job.progress(1, 1)
    if result.get("removed") is not True:
        raise ValueError("The MV removal did not report a completed operation.")
    warnings = [i18n.tr(warning, lang) for warning in result.get("warnings") or []]
    for warning in warnings:
        job.log(warning)
    job.log(json.dumps({"event": "mv-remove-complete", "status": "removed", "action_performed": True,
                        "installation": value, "kind": kind, "region": region, "live_id": live_id,
                        "backup": result.get("backup"), "freed_bytes": freed, "moved_packs": len(moved),
                        "warnings": warnings, "restart_required": not result.get("cleanup")},
                       ensure_ascii=False, sort_keys=True))
    if result.get("cleanup"):
        # Only files the game no longer used were deleted: the game needs no reconnect.
        return i18n.tr(remover.CLEANED, lang)
    if managed and (server.restarted or server.restart_pending):
        return i18n.tr("MV removed. Reconnect the game from its title screen.", lang)
    if managed:
        # The server was not running before, or its restart was cancelled: it stays stopped.
        return i18n.tr("MV removed. Start the server, then connect the game.", lang)
    return i18n.tr("MV removed. Restart the server, then reconnect the game.", lang)
