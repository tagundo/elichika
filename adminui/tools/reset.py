"""Clear the downloaded game packs, and find installed costumes whose files are gone.

Installed mods and the packs the game downloads share one folder (Download/sukusta/packs in the apps,
static/ on a PC), and the folder has the only copy of a mod's files. So a file is deleted only when the
source CDN brings it back: every catalog could be read, one of them lists its name, one has a row for it
that only the game has, none has a row that only an installer writes, and it has the kind of name all
packs of the game have. The name alone decides nothing: the author of a mod can call a picture "jacket".
"""
from contextlib import closing
import glob
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from addon_store import IMPORTED_PACKS, files_below, imported_packs
from adminui import i18n
from adminui.tools.installers import running_on_android
from sukusta_paths import configured_root, is_termux, library_path

CATALOGS = [f"assets/db/gl/asset_{platform}_{language}.db" for platform in "ai" for language in ("en", "ko", "zh")] + [
    "assets/db/jp/asset_a_ja.db", "assets/db/jp/asset_i_ja.db"]
ANDROID_PACKS = "~/storage/downloads/sukusta/packs"  # config.DefaultCdnCacheDir of the server
DEFAULT_SOURCE = "https://llsifas.imsofucking.gay/static/"  # config.DefaultCdnServer
GAME_NAME = re.compile(r"[0-9a-z]{6}")
CLIENT_DATABASES = re.compile(r"[0-9a-f]{16}")  # static/<version>: the server's own files, no packs
# Downloads and installations that stopped halfway: of the server, the installers, the asset extractor, the
# CDN restore; and the working folder of the archive.org download.
UNFINISHED = re.compile(r"\.(?:tmp|gl-preview)-.*|\.?[0-9a-z]{6}(?:\.metapack)?\.part|\.restore-.*\.part|\.sifacstage-.*\.tmp")
DOWNLOAD_FOLDER = ".elichika-download-"
REMOVED = ".elichika-quarantine"  # files of removed mods
BUCKET = re.compile(r"(?:assets|pac\w{1,3})?")  # folders of the pack library that hold packs
WEB_PAGE = re.compile(rb"\s*<(?:!doctype|html|\?xml)", re.I)  # no pack begins like this

NO_CONFIG = "config.json cannot be read, so nothing was deleted."
NO_SOURCE = "This server has no download source for game files (cdn_server), so nothing was deleted."
SILENT_SOURCE = ("The download source ({source}) does not offer these files right now, so nothing was deleted. "
                 "Check the network connection and try again.")
UNREADABLE = "{file} cannot be read, so nothing was deleted: mods and game files cannot be told apart."
UNREADABLE_CHECK = "{file} cannot be read, so the installed costumes cannot be checked."
NOTHING = "There are no downloaded game files to delete. Mod files kept: {kept}."
CLEARED = ("Downloaded game files deleted: {deleted} ({size} MB freed). Mod files kept: {kept}. "
           "The game downloads what it needs again.")
DAMAGED = ("Game files of the wrong size, damaged or replaced by hand: {count} ({size} MB). Tick “Also delete damaged game "
           "files” to delete them.")
UNUSED = ("Files that belong to nothing installed: {count} ({size} MB). Tick “Also delete files of removed mods” to delete "
          "them.")
LINKS = "Linked folders were left out: {names}"
COMPLETE = "All installed costumes have their files."
MISSING = "Costumes whose files are gone: {count}. Install them again from their ZIP, or clone them again: {names}"


def _say(job, text, **values):
    return i18n.tr(text, getattr(job, "lang", None)).format(**values)


def _some(names):
    return ", ".join(names[:20]) + (" …" if len(names) > 20 else "")


def _config():
    """config.json, or {} before the server wrote one."""
    try:
        with open("config.json", encoding="utf-8") as source:
            value = json.load(source)
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError("config.json is not an object")
    return value


def _pack_dir(config):
    """The server's pack folder (config.CdnPackDirectory); an app's own library when it names none."""
    folder = config.get("cdn_cache_dir")
    folder = folder.strip() if isinstance(folder, str) else ""
    phone = is_termux() or running_on_android()
    if folder == ANDROID_PACKS and not phone:
        folder = ""  # the server takes this old default back on a PC, too
    if not folder:
        folder = library_path("packs") if configured_root() or phone else "static"
    return os.path.abspath(os.path.expanduser(folder))


def _files(folder, links=None):
    """(path, name, stat, the folders below ``folder`` it is in) of every regular file. Links are neither followed
    nor listed; the linked folders are added to ``links``."""
    for parent, folders, names in os.walk(folder):
        below = os.path.relpath(parent, folder)
        below = [] if below == "." else below.split(os.sep)
        linked = [name for name in folders if os.path.islink(os.path.join(parent, name))]
        if links is not None:
            links += linked
        folders[:] = sorted(name for name in folders if name not in linked and not CLIENT_DATABASES.fullmatch(name))
        for name in names:
            path = os.path.join(parent, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                yield path, name, info, below


def _catalog(path):
    """A catalog, read only. (The iOS app gives a relative path only to functions that open files.)"""
    db = sqlite3.connect(Path(os.path.abspath(path)).as_uri() + "?mode=ro", uri=True)
    db.execute("PRAGMA temp_store=MEMORY")
    return db


def _keyed(db):
    """The tables that say which part of which pack an asset is."""
    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        if {"pack_name", "key1", "key2"} <= {row[1] for row in db.execute(f'PRAGMA table_info("{table}")')}:
            yield table


# What tells the game's own rows from those of installers, checked against the catalogs of both games: packs of
# the game are encrypted with keys, its movies have names of up to three characters, and its sounds are part of
# a metapack or bring a second file, except in the story. Every pack of both games has such a row.
_ADDED_KEYS = "CAST(key1 AS INTEGER)=0 AND CAST(key2 AS INTEGER)=0"
_HERE = "IN (SELECT name FROM present)"
_ORIGINS = (  # (pack name, whether an installer wrote the row)
    f"SELECT pack_name, length(pavement)>3 FROM m_movie WHERE pack_name {_HERE}",
    "SELECT acb_pack_name, coalesce(awb_pack_name,'') IN ('','0') AND metapack_name IS NULL AND package_key NOT LIKE 'story%' "
    f"FROM m_asset_sound JOIN m_asset_package_mapping ON pack_name=acb_pack_name WHERE acb_pack_name {_HERE}",
    f"SELECT awb_pack_name, 0 FROM m_asset_sound WHERE awb_pack_name {_HERE}",
    f"SELECT metapack_name, 0 FROM metapack WHERE metapack_name {_HERE}")


def _in_untouched_catalogs(game):
    """Those of ``game`` that the catalogs from before every mod have, too. The apps keep them, compressed, for
    their updates; a mod that came with an .sql file of an earlier version is only found this way."""
    from payload_db_upgrade import BASELINE, BASELINE_FILES, UpgradeError, _restore_stock

    if not game or not os.path.isfile(BASELINE):
        return game
    left, found = dict(game), {}
    try:
        with tempfile.TemporaryDirectory(prefix=".stock-") as work, closing(_catalog(BASELINE)) as index:
            for catalog in CATALOGS:
                path = _restore_stock(index, Path(os.path.abspath(BASELINE_FILES)), catalog, Path(work) / "stock.db")
                if path is None:
                    return game  # an app without copies of its catalogs
                with closing(_catalog(path)) as db:
                    for query in ("SELECT metapack_name,file_size FROM metapack",
                                  "SELECT pack_name,file_size FROM m_asset_package_mapping"):
                        for name, size in db.execute(query):
                            if left.get(name) == size:
                                found[name] = left.pop(name)
                if not left:
                    break
    except (UpgradeError, OSError, sqlite3.Error, ValueError):
        return game  # no space for a copy, for example; the other rules still hold
    return found


def _known(names):
    """({name: size} of those ``names`` that are packs of the game, all ``names`` that a catalog has). Raises
    LookupError(file) for a bad catalog."""
    sizes, stock, named = {}, set(), set()
    try:
        added = imported_packs() & names
    except (OSError, ValueError) as error:
        raise LookupError(IMPORTED_PACKS) from error
    found = glob.glob("assets/db/gl/asset_*.db") + glob.glob("assets/db/jp/asset_*.db")
    for catalog in sorted(set(map(os.path.abspath, CATALOGS + found))):
        try:
            with closing(_catalog(catalog)) as db:
                if not db.execute("SELECT 1 FROM m_asset_package_mapping LIMIT 1").fetchone():
                    raise ValueError("an empty catalog would make every mod look removed")
                db.execute("CREATE TEMP TABLE present(name TEXT PRIMARY KEY)")
                db.executemany("INSERT INTO present VALUES(?)", ((name,) for name in names))
                for name, size in db.execute(
                        f"SELECT metapack_name,file_size FROM metapack WHERE metapack_name {_HERE} UNION "
                        f"SELECT pack_name,file_size FROM m_asset_package_mapping WHERE pack_name {_HERE}"):
                    if sizes.setdefault(name, size) != size:
                        added.add(name)  # a pack of the game never changes: someone replaced it
                named.update(name for name, in db.execute(f"SELECT pack_name FROM m_asset_pack WHERE pack_name {_HERE}"))
                for query in (*_ORIGINS, *(f'SELECT pack_name, {_ADDED_KEYS} FROM "{table}" WHERE pack_name {_HERE}'
                                           for table in _keyed(db))):
                    for name, by_installer in db.execute(query):
                        (added if by_installer else stock).add(name)
        except (sqlite3.Error, OSError, ValueError) as error:  # ValueError: a text that is no UTF-8
            raise LookupError(os.path.basename(catalog)) from error
    game = {name: size for name, size in sizes.items()
            if name in stock and name not in added and GAME_NAME.fullmatch(name)}
    return _in_untouched_catalogs(game), named | added | stock | sizes.keys()


def _is_own(host, port, config):
    """Whether an address is this server's: it would be asked for the files it has just lost."""
    listen, _, own_port = str(config.get("server_address") or "0.0.0.0:8080").rpartition(":")
    if str(port) != own_port:
        return False
    if host == listen:
        return True
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    for address in addresses:
        try:  # only an address of this machine can be bound
            with socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind((address, 0))
            return True
        except OSError:
            pass
    return False


def _source(config):
    """The download source of the server with a slash at its end, or None (sourceCDNURL in the server)."""
    source = config.get("cdn_server", DEFAULT_SOURCE)  # the server fills in its default for a missing one
    try:
        parts = urlsplit(source)
        port = parts.port or {"http": 80, "https": 443}[parts.scheme]
        if (parts.hostname and not (parts.username or parts.query or parts.fragment)
                and not _is_own(parts.hostname, port, config)):
            return source.rstrip("/") + "/"
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def _offers(url, size):
    """Whether the source has a file of this size at the address."""
    for method in ("HEAD", "GET"):
        request = urllib.request.Request(url, method=method, headers={"Accept-Encoding": "identity", "User-Agent": "Elichika"})
        try:
            with urllib.request.urlopen(request, timeout=15) as answer:
                length = answer.headers.get("Content-Length")
                if length is None and method == "HEAD":
                    continue
                return int(length if length is not None else len(answer.read(size + 1))) == size
        except urllib.error.HTTPError as error:
            if method == "GET" or error.code == 404:
                return False
        except (OSError, ValueError):
            return False
    return False


def _never_a_pack(path, size):
    """Nothing at all, or the login page of a network that was stored as a pack."""
    if not size:
        return True
    try:
        with open(path, "rb") as source:
            return WEB_PAGE.match(source.read(100)) is not None
    except OSError:
        return False


def _megabytes(items):
    return sum(size for _, _, size in items) >> 20


def _sorted_files(folder):
    """([(file, folders)] of packs, [file] of leftovers, [linked folder]) of the pack folder; a file is (path, name, size)."""
    packs, unfinished, working, links, old = [], [], {}, [], time.time() - 3600
    for path, name, info, below in _files(folder, links):
        item = path, name, info.st_size
        if below and below[0].startswith(DOWNLOAD_FOLDER):
            working.setdefault(below[0], []).append((info.st_mtime, item))
        elif UNFINISHED.fullmatch(name):
            unfinished += [item] * (info.st_mtime < old)
        elif REMOVED in below or not any(part.startswith(".") for part in (*below, name)):
            packs.append((item, below))
    for items in working.values():  # a running download still writes to one of its files
        if max(changed for changed, _ in items) < old:
            unfinished += [item for _, item in items]
    return packs, unfinished, links


def run_clear_packs(job, params):
    try:
        config = _config()
    except (OSError, ValueError) as error:
        raise ValueError(_say(job, NO_CONFIG)) from error
    source = _source(config)
    if source is None:
        raise ValueError(_say(job, NO_SOURCE))
    folder = _pack_dir(config)
    job.log(folder)
    packs, unfinished, links = _sorted_files(folder)
    try:
        sizes, named = _known({name for (_, name, _), _ in packs})
    except LookupError as error:
        raise ValueError(_say(job, UNREADABLE, file=error)) from error
    game, unused = [], []
    for item, below in packs:
        if REMOVED in below or item[1] not in named and BUCKET.fullmatch("/".join(below)) and (
                not item[1].startswith("sifacstage_")):  # a downloaded stage waits for its song
            unused.append(item)
        elif item[1] in sizes:
            game.append(item)
    kept = len(packs) - len(game) - len(unused)
    damaged = [item for item in game if sizes[item[1]] != item[2] and not _never_a_pack(item[0], item[2])]
    if params.get("damaged"):
        damaged = []
    skip = {path for path, _, _ in damaged}
    delete = [item for item in game if item[0] not in skip]
    asked = [(delete[index][1], sizes[delete[index][1]]) for index in {0, len(delete) // 2, len(delete) - 1}] if delete else []
    if asked and not any(_offers(source + name, size) for name, size in asked):
        raise ValueError(_say(job, SILENT_SOURCE, source=urlsplit(source).hostname))
    delete += unfinished
    if params.get("unused"):
        delete, unused = delete + unused, []
    deleted = freed = 0
    for number, (path, name, size) in enumerate(delete):
        if job.should_stop():
            break
        if number % 500 == 0:
            job.progress(number, len(delete))
        try:
            os.remove(path)
        except OSError as error:
            job.log(f"skip {name}: {error}")
            continue
        deleted, freed = deleted + 1, freed + size
        parent = os.path.dirname(path)
        while REMOVED in parent or DOWNLOAD_FOLDER in parent:  # the emptied folders of a removal or a download
            try:
                os.rmdir(parent)
            except OSError:
                break
            parent = os.path.dirname(parent)
    result = [_say(job, CLEARED, deleted=deleted, size=freed >> 20, kept=kept) if deleted else _say(job, NOTHING, kept=kept)]
    if damaged:
        job.log(", ".join(name for _, name, _ in damaged))
        result.append(_say(job, DAMAGED, count=len(damaged), size=_megabytes(damaged)))
    if unused:
        result.append(_say(job, UNUSED, count=len(unused), size=_megabytes(unused)))
    if links:
        result.append(_say(job, LINKS, names=", ".join(sorted(links))))
    return " ".join(result)


# ---------------------------------------------------------------- costumes without files

def _present(folder):
    """{name: size} of every pack the server finds."""
    present = {}
    for path in files_below(folder):
        name = os.path.basename(path)
        present[name] = max(os.path.getsize(path), present.get(name, 0))
    return present


def _lost_costumes(present):
    """{suit id: (member id, dictionary key)} of the added costumes that need a file that is not in ``present`` or
    is shorter than the model or picture in it."""
    lost = {}
    for region in ("gl", "jp"):
        packs, needs = {}, {}
        for catalog in (name for name in CATALOGS if f"/{region}/" in name):
            try:
                with closing(_catalog(catalog)) as db:
                    for table in ("member_model", "texture"):
                        for asset, pack, end in db.execute(f"SELECT asset_path,pack_name,head+size FROM {table} "
                                                           f"WHERE {_ADDED_KEYS}"):
                            packs.setdefault(asset, set()).add((pack, max(int(end or 0), 1)))
                    for asset, needed in db.execute("SELECT asset_path,dependency FROM member_model_dependency"):
                        if asset in packs and needed in packs:
                            needs.setdefault(asset, set()).add(needed)
            except (sqlite3.Error, OSError, ValueError) as error:
                raise LookupError(os.path.basename(catalog)) from error
        master = f"assets/db/{region}/masterdata.db"
        try:
            with closing(_catalog(master)) as db:
                views = {}
                for suit, model in db.execute("SELECT suit_master_id,model_asset_path FROM m_suit_view"):
                    views.setdefault(suit, []).append(model)
                for suit, member, key, model, picture in db.execute(
                        "SELECT id,member_m_id,name,model_asset_path,thumbnail_image_asset_path FROM m_suit"):
                    assets = {model, picture, *views.get(suit, ())}
                    assets.update(*(needs.get(asset, ()) for asset in tuple(assets)))
                    if any(present.get(pack, 0) < size for asset in assets for pack, size in packs.get(asset, ())):
                        lost[suit] = member, key
        except (sqlite3.Error, OSError, ValueError) as error:
            raise LookupError(f"{region}/masterdata.db") from error
    return lost


def _costume_names(lost, lang):
    from character_names import CHARACTERS
    first = {"ko": "gl/dictionary_ko_k", "ja": "jp/dictionary_ja_k"}.get(i18n.normalize(lang), "gl/dictionary_en_k")
    names = {}
    for file in (first, "gl/dictionary_en_k", "jp/dictionary_ja_k"):  # a card exists in one game only
        try:
            with closing(_catalog(f"assets/db/{file}.db")) as db:
                for suit, (_, key) in lost.items():
                    row = db.execute("SELECT message FROM m_dictionary WHERE id=?",
                                     (str(key).removeprefix("k."),)).fetchone()
                    names[suit] = names.get(suit) or row and row[0]
        except (sqlite3.Error, ValueError):
            pass  # the list is as useful with numbers
    return [f"{CHARACTERS.get(member, member)} · {names.get(suit) or suit}"
            for suit, (member, _) in sorted(lost.items(), key=lambda item: (item[1][0], item[0]))]


def run_missing_costumes(job, params):
    """Only looks: which installed costumes have to be installed again."""
    try:
        folders = {_pack_dir(_config()), os.path.abspath("static")}
    except (OSError, ValueError):
        folders = {_pack_dir({}), os.path.abspath("static")}
    present = {}
    for folder in folders:
        for name, size in _present(folder).items():
            present[name] = max(size, present.get(name, 0))
    try:
        lost = _lost_costumes(present)
    except LookupError as error:
        raise ValueError(_say(job, UNREADABLE_CHECK, file=error)) from error
    if not lost:
        return _say(job, COMPLETE)
    names = _costume_names(lost, getattr(job, "lang", None))
    for name in names:
        job.log(name)
    return _say(job, MISSING, count=len(names), names=_some(names))
