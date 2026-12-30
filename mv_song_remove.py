#!/usr/bin/env python3
"""Remove an MV song that was installed from an MV file (.sifasmv): review, backup, removal, recovery.

What belongs to the song is decided from, in order:

1. the install record kept by mv_song_pack (``mv_song_ledger``) when its catalog is the one in the
   game: the rows of the installed catalog, without the rows the install found already present
   (its claims: original game data is never removed; a row an MV file installed before install
   records may have added goes only when it looks like MV-file data);
2. otherwise an MV file in the MV folders with exactly the installed catalog (songs installed
   before the install record existed): its rows that look like MV-file data;
3. otherwise the song's own rows in the game catalogs: rows keyed by the song's IDs, plus asset rows
   that only this song uses and that point at MV files (``mvstudio_*``). Rows that look like
   original game data (short asset keys, stock packs) are never removed this way.

Earlier versions of the pack never decide which rows go: an update already replaced their rows.
Only their MV files' own pack rows (``mvstudio_*``), which an update keeps, are taken when nothing
names them any more. The iOS file an install made from an MV file (``mvstudio_*_i``) goes with it.

Rows another song still uses stay. Player data is updated in the same transaction: records of the
song are deleted, and a deck, MV deck or home screen that uses one of the song's own costumes gets
the original costume back (the costume the newest known version used for that member and slot, or
the member's starting costume) when the player owns it; otherwise the removal is blocked.

The removal runs under ``database_maintenance.guard`` with the game server stopped (checked through
the app's server controller, /proc, or the process list where there is no /proc). A restorable
backup (the MV Studio backup layout: every GL catalog, userdata.db, the song's chart, motion and
review files) is written under a hidden name inside the write transaction and renamed when
complete. The same transaction records the clean-up still to do in masterdata (``PENDING``): the
MV files the game no longer names move into the backup, and the song's files are deleted after
every kept backup that names them has its own copy. A clean-up that stops or fails is finished by
the next Remove MV or MV install of this runtime; nothing outside the song's own file names is ever
deleted from that record.

Known limit: when the song was installed by an Elichika without install records (or next to such
songs), the stock ``main`` package header of the asset catalogs is not known, so it is recounted
from the remaining files instead of restored; the game reads it the same way.

Command line (stop the server first):

  python3 mv_song_remove.py                       choose an MV and remove it
  python3 mv_song_remove.py --list [--json]
  python3 mv_song_remove.py --review LIVE_ID [--json]
  python3 mv_song_remove.py --remove LIVE_ID --token TOKEN
"""

import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time

import database_backup
import database_maintenance
import mv_song_catalog_delta as catalog_delta
import mv_song_ledger as ledger
import mv_studio_manage as manage


REGION = "gl"
PENDING = "_elichika_mv_song_pack_removal"  # masterdata: removals whose files are not all cleaned up yet
OPERATION = "packremove"
MAX_PACK_FILES = 64
SONGS = catalog_delta._SONGS
RECEIPTS = catalog_delta._RECEIPTS
ASSETS = tuple(manage._asset_schemas(REGION))
DICTIONARIES = tuple(manage._dictionary_schemas(REGION))
SCHEMAS = {"masterdata.db": "main"}
for _language in manage.REGIONS[REGION]:
    SCHEMAS[f"dictionary_{_language}_k.db"] = f"dictionary_{_language}"
    for _platform in ("a", "i"):
        SCHEMAS[f"asset_{_platform}_{_language}.db"] = f"asset_{_platform}_{_language}"
_SLOTS = range(10)
_LIVES = (93_000, 200_000)  # the song slots an MV file can install (mv_song_pack)
_MV_SUITS = (1_000_000_000 + 93_000 * 10, 1_000_000_000 + 200_000 * 10 + 9)
_SUIT_COLUMN = re.compile(r"(?:^|_)(?:suit|costume)(?:_master|_m)?_id(?:_[0-9]+)?\Z")
_PACK = re.compile(r"mvstudio_[0-9a-f]{16}_[0-9a-f]{12}(?:_i)?\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_PACK_SUFFIXES = (".sifasmv", ".zip")
_HEX64 = "[0-9a-f]{64}"
_SONG_FILE = re.compile(rf"assets/stages/([0-9]{{1,12}})\.json|native-stage-motion/([0-9]{{1,12}})\.bin"
                        rf"|native-stage-motion/([0-9]{{1,12}})/{_HEX64}\.bin|native-stage-review/([0-9]{{1,12}})/{_HEX64}\.json")
_REMOVAL_NAME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}_mv-studio-" + OPERATION
                           + r"-([0-9]{1,9})(?:-[0-9]+)?\Z")

SELECT = "Select an MV installed from an MV file."
STOP_SERVER = "Stop the game server before removing an MV."
SERVER_UNKNOWN = "Remove MV could not check whether the game server is running, so nothing was removed."
GL_ONLY = "Remove MV works on GL game data. MVs installed from MV files are GL only."
STALE = "The removal review is out of date. Review the song again before removing it."
INCOMPLETE = "The GL game databases are incomplete."
JOURNAL = "Close the database editor so the MV can be removed from all catalogs in one transaction."
LINKED = "A GL game database is linked to another file. Remove MV cannot change it safely."
CHANGED = "The game data changed during the removal. Review the MV again, then try again."
NO_SPACE = "There is not enough free space. Free up some space, then try again."
READ_ONLY = "A game database cannot be written. Check that the Elichika folder can be written to, then try again."
IO_ERROR = "A game database could not be read or written because of a storage error. Check the storage, then try again."
LOCKED = ("Another program is using the game databases. Close the database editor and stop the game server, "
          "then try again.")
COSTUME_NOT_OWNED = ("A deck or the home screen uses this MV's costume, and the player does not have the original "
                     "costume to put back. Change that costume in the game, then try again.")
COSTUME_UNKNOWN = ("A player record uses this MV's costume in a place Remove MV cannot change. Change that costume "
                   "in the game, then try again.")
TRIGGERS = "The game database has a trigger that would also change other data. Remove MV cannot continue."
FINISHED = "An MV removal that was interrupted has been finished."
CLEANUP_PENDING = ("The MV was removed, but some of its files could not be deleted yet. The game does not use "
                   "them. They are deleted the next time you remove or install an MV.")
CLEANED = "The removed MV's leftover files were cleaned up."
MESSAGES = (SELECT, STOP_SERVER, SERVER_UNKNOWN, GL_ONLY, STALE, INCOMPLETE, JOURNAL, LINKED, CHANGED, NO_SPACE,
            READ_ONLY, IO_ERROR, LOCKED, COSTUME_NOT_OWNED, COSTUME_UNKNOWN, TRIGGERS, FINISHED, CLEANUP_PENDING,
            CLEANED, manage.BLOCK_LIVE, manage.BLOCK_SHOWCASE, manage.BACKUPS_NOT_PRUNED)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


_SQLITE_BUSY, _SQLITE_LOCKED, _SQLITE_READONLY, _SQLITE_IOERR, _SQLITE_FULL = 5, 6, 8, 10, 13
_TIMEOUT = 15  # seconds a locked game database is waited for


@contextmanager
def _friendly():
    """A locked or read-only game database, a storage error or a full disk as a message the user can act
    on. Nothing was changed when these are raised: the removal's transaction was rolled back."""
    import errno

    try:
        yield
    except sqlite3.OperationalError as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        text = str(error).lower()
        if code in (_SQLITE_BUSY, _SQLITE_LOCKED) or "database is locked" in text or "database table is locked" in text:
            raise ValueError(LOCKED) from error
        if code == _SQLITE_FULL or "database or disk is full" in text:
            raise ValueError(NO_SPACE) from error
        if code == _SQLITE_READONLY or "readonly database" in text:
            raise ValueError(READ_ONLY) from error
        if code == _SQLITE_IOERR or "disk i/o error" in text:
            raise ValueError(IO_ERROR) from error
        raise
    except OSError as error:
        if error.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}:
            raise ValueError(NO_SPACE) from error
        raise


def _quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def _marks(values):
    return ",".join("?" for _ in values)


def _say(log, message):
    if log:
        log(message)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _number(value):
    """An ID as the Go server stores it: an integer, or a JSON number as text or bytes."""
    if type(value) is int:
        return value
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,19}", value.strip()):
        return int(value.strip())
    return None


def _stored(identifier):
    return identifier, str(identifier), str(identifier).encode("ascii")


def _default_pack_dirs(root):
    home = Path(os.path.expanduser("~"))
    return [Path(root) / "assets/package/mvsong", home / "storage/downloads/sukusta/mvsong",
            home / "storage/downloads/sukusta/addons"]


# ---------------------------------------------------------------- database access

@contextmanager
def _open(root, *, write):
    repo = Path(root).resolve(strict=True)
    paths = manage._paths(repo / "assets/db" / REGION, REGION, True)
    _require(all(path.is_file() for path in paths.values()), INCOMPLETE)
    user = repo / "userdata.db"
    mode = "rw" if write else "ro"
    if write:
        writable = [*paths.values(), *([user] if user.exists() else [])]
        _require(all(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1 for path in writable),
                 LINKED)
    with closing(sqlite3.connect(paths["main"].as_uri() + f"?mode={mode}", uri=True, isolation_level=None,
                                 timeout=_TIMEOUT)) as db:
        for name, path in paths.items():
            if name != "main":
                db.execute(f"ATTACH DATABASE ? AS {name}", (path.as_uri() + f"?mode={mode}",))
        schemas = list(paths)
        if user.is_file():
            db.execute("ATTACH DATABASE ? AS userdata", (user.as_uri() + f"?mode={mode}",))
            schemas.append("userdata")
        if write:
            for schema in schemas:
                journal, = db.execute(f"PRAGMA {schema}.journal_mode").fetchone()
                _require(journal in {"delete", "truncate", "persist"}, JOURNAL)
                db.execute(f"PRAGMA {schema}.synchronous=FULL")
        db.execute("PRAGMA trusted_schema=OFF")
        yield db


def _databases(root):
    repo = Path(root).resolve()
    return [*manage._paths(repo / "assets/db" / REGION, REGION, True).values(), repo / "userdata.db"]


def _settle(root):
    """Roll back what a removal or install killed in the middle of its transaction left in the databases.

    Until a connection that may write opens such a database, every read-only open fails ("attempt to
    write a readonly database"), and a backup copied or restored next to the leftover journal is torn.
    SQLite decides from the journals, and from the super-journal of a commit across catalogs, whether
    the change committed; it leaves the journal of a transaction that is still running alone.
    """
    left = [path for path in _databases(root) if path.is_file() and database_backup.has_journal(path)]
    if left:
        _require(all(not path.is_symlink() and path.stat().st_nlink == 1 for path in left), LINKED)
        database_backup.settle_journals(left, timeout=_TIMEOUT)


def _attached(db, schema):
    return any(row[1] == schema for row in db.execute("PRAGMA database_list"))


class _Rows:
    """Rows chosen for deletion, by primary key, and whether a matching row stays."""

    def __init__(self, db):
        self.db = db
        self.keys = {}
        self._tables = {}
        self._pk = {}
        self._columns = {}
        self._naming = {}

    def tables(self, schema):
        if schema not in self._tables:
            self._tables[schema] = {row[0] for row in self.db.execute(
                f"SELECT name FROM {schema}.sqlite_schema WHERE type='table'")}
        return self._tables[schema]

    def exists(self, schema, table):
        return table in self.tables(schema)

    def columns(self, schema, table):
        if (schema, table) not in self._columns:
            self._columns[(schema, table)] = [row[1] for row in self.db.execute(
                f"PRAGMA {schema}.table_info({_quote(table)})")] if self.exists(schema, table) else []
        return self._columns[(schema, table)]

    def pk(self, schema, table):
        if (schema, table) not in self._pk:
            info = list(self.db.execute(f"PRAGMA {schema}.table_info({_quote(table)})"))
            key = [row[1] for row in sorted((row for row in info if row[5]), key=lambda row: row[5])]
            self._pk[(schema, table)] = key or ["rowid"]
        return self._pk[(schema, table)]

    def select(self, schema, table, where, params=()):
        if not self.exists(schema, table):
            return []
        fields = ",".join(column if column == "rowid" else _quote(column) for column in self.pk(schema, table))
        return [tuple(row) for row in self.db.execute(
            f"SELECT {fields} FROM {schema}.{_quote(table)} WHERE {where}", tuple(params))]

    def take(self, schema, table, where, params=()):
        found = self.select(schema, table, where, params)
        if found:
            self.keys.setdefault((schema, table), set()).update(found)
        return found

    def gone(self, schema, table, key):
        return key in self.keys.get((schema, table), ())

    def remains(self, schema, table, where, params=()):
        taken = self.keys.get((schema, table), set())
        return any(key not in taken for key in self.select(schema, table, where, params))

    def pack_columns(self, schema):
        if ("pack", schema) not in self._columns:
            self._columns[("pack", schema)] = manage._pack_columns(self.db, schema)
        return self._columns[("pack", schema)]

    def read_pack_names(self, schema, packs):
        """Read, one query per pack column, which rows name these MV files (the catalogs only get read).

        A pack column scan per MV file made a review take seconds. A column whose rows come back under
        another spelling (a case-blind collation) is left to the per-file query.
        """
        packs = sorted({pack for pack in packs if isinstance(pack, str) and _PACK.fullmatch(pack)})
        for table, column in self.pack_columns(schema):
            mapping = table == "m_asset_package_mapping"
            naming = self._naming.setdefault((schema, table, column), {})
            if naming is None or (mapping and "package_key" not in self.columns(schema, table)):
                continue
            todo = [pack for pack in packs if pack not in naming]
            key = self.pk(schema, table)
            fields = ",".join(name if name == "rowid" else _quote(name) for name in key)
            extra = ",package_key" if mapping else ""
            for start in range(0, len(todo), 500):
                chunk = todo[start:start + 500]
                found = {pack: [] for pack in chunk}
                query = (f"SELECT {fields},{_quote(column)}{extra} FROM {schema}.{_quote(table)} "
                         f"WHERE {_quote(column)} IN ({','.join('?' * len(chunk))})")
                for row in self.db.execute(query, chunk):
                    name = row[len(key)]
                    if name not in found:
                        self._naming[(schema, table, column)] = None
                        break
                    found[name].append((tuple(row[:len(key)]), row[len(key) + 1] if mapping else None))
                if self._naming[(schema, table, column)] is None:
                    break
                naming.update(found)

    def naming(self, schema, table, column, pack):
        """[(key, package_key)] of the rows naming the pack, if read by read_pack_names; else None."""
        return (self._naming.get((schema, table, column)) or {}).get(pack)

    def where_key(self, schema, table):
        return " AND ".join(f"{column if column == 'rowid' else _quote(column)} IS ?"
                            for column in self.pk(schema, table))

    def values(self, schema, table, key, columns):
        columns = [column for column in columns if column in self.columns(schema, table)]
        if not columns:
            return {}
        row = self.db.execute(f"SELECT {','.join(map(_quote, columns))} FROM {schema}.{_quote(table)} "
                              f"WHERE {self.where_key(schema, table)}", key).fetchone()
        return dict(zip(columns, row)) if row is not None else {}


def _key_text(key):
    """A row key as one line of text for the review."""
    return " · ".join(value.decode("ascii", "replace") if isinstance(value, bytes) else str(value) for value in key)


def _library(pack):
    """A SIFAC stage library pack: shared downloadable data that Remove MV never touches."""
    return isinstance(pack, str) and pack.startswith("sifacstage_")


def _row(db, query, params=()):
    cursor = db.execute(query, params)
    row = cursor.fetchone()
    return dict(zip([item[0] for item in cursor.description], row)) if row is not None else None


# ---------------------------------------------------------------- what the song owns

def _read_pack_file(path, live_id, accepted, song_row):
    import mv_song_pack

    with mv_song_pack._archive(path) as archive:
        package = mv_song_pack._read_package(archive)
        if package.live_id != live_id:
            return None
        for target, profile in package.profiles.items():
            names = [(f"catalog/{target}.json", profile.catalog),
                     *mv_song_pack._previous_entries(target, profile.replaces)]
            matched = [descriptor.sha256 for _, descriptor in names if descriptor.sha256 in accepted]
            if not matched:
                continue
            catalogs = [(descriptor.sha256, mv_song_pack._read_catalog(archive, name, descriptor))
                        for name, descriptor in names]
            if song_row is not None:
                # No receipt: the catalog must hold exactly the installed song row.
                matched = [digest for digest, delta in catalogs if digest in matched
                           and catalog_delta._same(_registered_row(delta, song_row[0]), song_row[1])]
                if not matched:
                    continue
            return {"file": Path(path).name, "name": package.name, "catalogs": catalogs, "digest": matched[0]}
    return None


def _registered_row(delta, columns):
    """The catalog's MV song row in the installed table's column order, or None."""
    try:
        entry = delta["catalogs"]["masterdata.db"][SONGS]
        (old, new), = entry["rows"]
        row = dict(zip(entry["columns"], catalog_delta._decoded(new, len(entry["columns"]))))
        return tuple(row[column] for column in columns) if old is None and set(columns) == set(row) else None
    except (KeyError, TypeError, ValueError):
        return None


def _pack_file_catalogs(live_id, accepted, directories, song_row=None):
    """The catalogs of an MV file in the MV folders that installed the current version."""
    seen, checked = set(), 0
    for directory in directories or ():
        try:
            directory = Path(directory)
            if not directory.is_dir():
                continue
            candidates = sorted(directory.iterdir())
        except OSError:
            continue
        for path in candidates:
            if checked >= MAX_PACK_FILES:
                return None
            try:
                if (path.suffix.lower() not in _PACK_SUFFIXES or path.is_symlink() or not path.is_file()
                        or path.resolve() in seen):
                    continue
                seen.add(path.resolve())
                checked += 1
                found = _read_pack_file(path, live_id, accepted, song_row)
            except (OSError, ValueError, RecursionError):
                continue
            if found is not None:
                return found
    return None


def _catalog_keys(delta):
    """{(schema, table): {primary key: row}} of the rows a catalog adds, in an iOS catalog also under
    the key of the iOS file (the install chose which of the two the game has)."""
    result = {}
    for filename, tables in delta["catalogs"].items():
        schema = SCHEMAS.get(filename)
        for table, entry in tables.items():
            columns, key = entry["columns"], entry["primaryKey"]
            indexes = [columns.index(column) for column in key]
            for old, new in entry["rows"]:
                if old is None and new is not None:
                    row = catalog_delta._decoded(new, len(columns))
                    found = tuple(row[index] for index in indexes)
                    names = {found, catalog_delta._ios_key(found)} if filename in catalog_delta.IOS_CATALOGS else {found}
                    for name in names:
                        result.setdefault((schema, table), {})[name] = (key, dict(zip(columns, row)))
    return result


def _known(db, root, live_id, pack_dirs):
    """Every catalog version of the song that is known, newest first, and how the song is identified."""
    entries = ledger.entries(db, live_id)
    try:
        receipt = catalog_delta._installed_digest(db, live_id)
    except ValueError:
        receipt = None
    catalogs, seen = [], set()

    def add(digest, delta, state, revision, source, claims=None):
        if digest in seen or not isinstance(delta, dict):
            return
        try:
            catalog_delta._validated(delta, live_id=live_id)
        except (ValueError, KeyError, TypeError):
            return
        seen.add(digest)
        catalogs.append({"digest": digest, "state": state, "revision": revision, "source": source,
                         "rows": _catalog_keys(delta), "claims": claims})

    for entry in entries:
        add(entry["digest"], ledger.decode(entry["catalog"], entry["digest"]), entry["state"], entry["revision"],
            "record", ledger.read_claims(entry))
    installed = db.execute("SELECT 1 FROM main.m_live WHERE live_id=?", (live_id,)).fetchone() is not None
    pack = None
    if any(entry["digest"] == receipt and entry["state"] == "installed" for entry in entries) and receipt in seen:
        mode = "record"
    else:
        if receipt is not None:
            pack = _pack_file_catalogs(live_id, {receipt}, pack_dirs)
        elif installed and catalog_delta._LEGACY_RECEIPTS.get(live_id):
            # Installed before receipts: one of the known versions, with exactly the installed song row.
            song_row = _song_row(db, live_id)
            pack = _pack_file_catalogs(live_id, set(catalog_delta._LEGACY_RECEIPTS[live_id]), pack_dirs,
                                       song_row) if song_row is not None else None
        if pack is not None:
            for digest, delta in pack["catalogs"]:
                add(digest, delta, "installed" if digest == pack["digest"] else "predecessor", None, "pack")
            mode = "pack"
        elif installed:
            mode = "derived"
        else:
            mode = "incomplete" if entries else None
    order = {"installed": 0, "pending": 1, "predecessor": 2}
    catalogs.sort(key=lambda item: (order.get(item["state"], 3), -(item["revision"] or 0)))
    current = None
    if mode == "record":
        current = next(item for item in catalogs if item["digest"] == receipt)
    elif mode == "pack":
        current = next((item for item in catalogs if item["digest"] == pack["digest"]), None)
    return {"entries": entries, "receipt": receipt, "mode": mode, "installed": installed, "catalogs": catalogs,
            "pack": pack, "current": current}


def _song_row(db, live_id):
    if not _Rows(db).exists("main", SONGS):
        return None
    cursor = db.execute(f"SELECT * FROM main.{SONGS} WHERE live_id=?", (live_id,))
    row = cursor.fetchone()
    return ([item[0] for item in cursor.description], tuple(row)) if row is not None else None


def _merged(catalogs):
    rows = {}
    for catalog in catalogs:
        for table, keyed in catalog["rows"].items():
            for key, value in keyed.items():
                rows.setdefault(table, {}).setdefault(key, value)
    return rows


_FILENAMES = {schema: filename for filename, schema in SCHEMAS.items()}


def _claim(claims, schema, table, key):
    """'foreign', 'unverified' or None (the install added the row) for a row of the installed catalog."""
    if claims is None:
        return "unverified"  # damaged claims: nothing proves the install added any row
    place = (_FILENAMES.get(schema), table)
    for kind in ledger.CLAIMS:
        if key in claims.get(kind, {}).get(place, ()):
            return kind
    return None


def _ownership(known, live_id):
    """owned(schema, table, key, looks_like_mv_data): whether removing the song may take this row."""
    mode = known["mode"]
    current = known.get("current")
    fresh = current["rows"] if current is not None else {}
    claims = current.get("claims") if current is not None else None
    packs = {key for catalog in known["catalogs"] for schema in ASSETS
             for key in catalog["rows"].get((schema, "m_asset_pack"), {}) if _PACK.fullmatch(str(key[0]))}

    def owned(schema, table, key, heuristic):
        if mode == "derived":
            return heuristic
        if table == "m_asset_pack" and key in packs:
            # An MV file's own pack row (never original game data); an update keeps older versions' rows.
            return True
        if key not in fresh.get((schema, table), {}):
            return False
        if mode != "record":
            return heuristic  # the installed catalog, but not which rows its install found present
        claim = _claim(claims, schema, table, key)
        return claim is None or claim == "unverified" and heuristic

    return fresh, owned


def _pack_used(rows, schema, pack, *, main_too=True):
    """Whether a row that stays in this asset catalog still names the pack."""
    for table, column in rows.pack_columns(schema):
        skip_main = table == "m_asset_package_mapping" and not main_too
        naming = rows.naming(schema, table, column, pack)
        if naming is not None:
            taken = rows.keys.get((schema, table), ())
            # As SQL's package_key<>'main': a NULL package key does not count either.
            if any(key not in taken and (not skip_main or (package is not None and package != "main"))
                   for key, package in naming):
                return True
            continue
        where = f"{_quote(column)}=?" + (" AND package_key<>'main'" if skip_main else "")
        if rows.remains(schema, table, where, (pack,)):
            return True
    return False


def _family(rows, owned, table, roots, column):
    """An asset key and its dependency chain, where no remaining 3D asset or dependency uses it."""
    dependencies = table + "_dependency"
    for schema in ASSETS:
        if not rows.exists(schema, table):
            continue
        queue, seen = [key for key in roots if isinstance(key, str)], set()
        while queue:
            key = queue.pop(0)
            if key in seen:
                continue
            seen.add(key)
            current = rows.values(schema, table, (key,), ["pack_name"])
            # Original game keys are at most 4 characters; a SIFAC stage library pack is never touched.
            if not current or _library(current.get("pack_name")) or not owned(schema, table, (key,), len(key) > 4):
                continue
            if rows.remains("main", "m_live_3d_asset", f"{_quote(column)}=?", (key,)) or rows.remains(
                    schema, dependencies, "dependency=?", (key,)):
                continue
            children = ([row[0] for row in rows.db.execute(
                f"SELECT dependency FROM {schema}.{dependencies} WHERE asset_path=?", (key,))]
                if rows.exists(schema, dependencies) else [])
            rows.take(schema, table, "asset_path=?", (key,))
            rows.take(schema, dependencies, "asset_path=?", (key,))
            queue.extend(children)


def _costumes(rows, live_id, kept):
    """{suit id: model} of the song's own costumes that nothing else uses."""
    result = {}
    base = 1_000_000_000 + live_id * 10
    for position in _SLOTS:
        suit, model = base + position, f"elichika_mv_suit_{live_id}_{position}"
        row = rows.values("main", "m_suit", (suit,), ["model_asset_path", "suit_release_route", "suit_release_value"])
        if not row or row["model_asset_path"] != model:
            continue
        refs = [("main", "m_live_member_mapping", "suit_master_id=?", (suit,)),
                ("main", "m_suit", "model_asset_path=? AND id<>?", (model, suit))]
        for table, columns in (("m_live_override_member_mapping", ("suit_master_id",)),
                               ("m_live_difficulty_override_member_mapping", ("suit_master_id",)),
                               ("m_suit_attach", ("suit_master_id", "original_suit_master_id")),
                               ("m_suit_view", ("suit_master_id",))):
            refs += [("main", table, f"{column}=?", (suit,)) for column in columns
                     if column in rows.columns("main", table)]
        if "model_asset_path" in rows.columns("main", "m_suit_view"):
            refs.append(("main", "m_suit_view", "model_asset_path=?", (model,)))
        refs += [(schema, "member_model_dependency", "dependency=?", (model,)) for schema in ASSETS]
        if any(rows.remains(*ref) for ref in refs):
            kept.append(f"suit:{suit}")
            continue
        rows.take("main", "m_suit", "id=?", (suit,))
        result[suit] = model
    return result


def _plan_rows(rows, known, live_id):
    fresh, owned = _ownership(known, live_id)

    asset = live_id * 100 + 1
    kept, library = [], []
    db = rows.db
    song = _row(db, "SELECT * FROM main.m_live WHERE live_id=?", (live_id,))
    for table in (SONGS, RECEIPTS, ledger.INSTALLS):
        rows.take("main", table, "live_id=?", (live_id,))
    rows.take("main", "m_live", "live_id=?", (live_id,))
    rows.take("main", "m_live_mv", "live_id=?", (live_id,))
    rows.take("main", "m_live_visible_definition", "live_m_id=?", (live_id,))
    difficulties = {row[0] for row in db.execute(
        "SELECT live_difficulty_id FROM main.m_live_difficulty WHERE live_id=?", (live_id,))}
    difficulties |= {key[0] for key in fresh.get(("main", "m_live_difficulty"), {})
                     if type(key[0]) is int and key[0] // 1000 == live_id}
    difficulties = sorted(difficulties)
    consts = set()
    if difficulties:
        consts = {row[0] for row in db.execute(
            f"SELECT difficulty_const_master_id FROM main.m_live_difficulty WHERE live_difficulty_id "
            f"IN ({_marks(difficulties)})", difficulties)}
        rows.take("main", "m_live_difficulty", f"live_id=? OR live_difficulty_id IN ({_marks(difficulties)})",
                  (live_id, *difficulties))
        for table, column in manage.DIFFICULTY_TABLES:
            if column in rows.columns("main", table):
                rows.take("main", table, f"{_quote(column)} IN ({_marks(difficulties)})", difficulties)
    consts |= {key[0] for key in fresh.get(("main", "m_live_difficulty_const"), {})}
    for const in sorted(consts, key=repr):
        if not rows.remains("main", "m_live_difficulty", "difficulty_const_master_id=?", (const,)) and owned(
                "main", "m_live_difficulty_const", (const,), type(const) is int and const // 1000 == live_id):
            rows.take("main", "m_live_difficulty_const", "id=?", (const,))

    asset_row = _row(db, "SELECT * FROM main.m_live_3d_asset WHERE id=?", (asset,))
    asset_gone = asset_row is not None and not (
        rows.remains("main", "m_live_mv", "live_3d_asset_master_id=?", (asset,))
        or rows.remains("main", "m_live_difficulty", "live_3d_asset_master_id=?", (asset,)))
    if asset_gone:
        rows.take("main", "m_live_3d_asset", "id=?", (asset,))
    elif asset_row is not None:
        kept.append(f"asset:{asset}")
    if not rows.remains("main", "m_live", "live_member_mapping_id=?", (live_id,)):
        rows.take("main", "m_live_member_mapping", "mapping_id=?", (live_id,))
    suits = _costumes(rows, live_id, kept)

    keys = {f"elichika_mv_studio_{live_id}"}
    if song is not None:
        keys.update(song[column][2:] for column in ("name", "pronunciation", "copyright")
                    if isinstance(song.get(column), str) and song[column].startswith("k.elichika_mv_studio_"))
    for schema in DICTIONARIES:
        keys.update(key[0] for key in fresh.get((schema, "m_dictionary"), {}))
    for key in sorted(keys):
        if rows.remains("main", "m_live", "? IN (name,pronunciation,copyright,original_deck_name,source)",
                        ("k." + key,)):
            kept.append(f"dictionary:{key}")
            continue
        for schema in DICTIONARIES:
            if owned(schema, "m_dictionary", (key,), key.startswith("elichika_mv_")):
                rows.take(schema, "m_dictionary", "id=?", (key,))

    # Shared catalog rows: only where nothing that stays uses them any more.
    assets = [asset_row] if asset_gone else []
    assets += [value for key, (_, value) in fresh.get(("main", "m_live_3d_asset"), {}).items()
               if not rows.remains("main", "m_live_3d_asset", "id=?", key)]
    packages = {f"music:{live_id}"} | ({f"live:{asset}"} if asset_gone or asset_row is None else set())
    stages = {row["live_stage_master_id"] for row in assets} | {key[0] for key in fresh.get(("main", "m_live_stage"), {})}
    models = set()
    for stage in sorted(stages, key=repr):
        row = rows.values("main", "m_live_stage", (stage,), ["stage_model_asset_path"])
        model = row.get("stage_model_asset_path")
        if not row:
            continue
        packs = [rows.values(schema, "stage", (model,), ["pack_name"]).get("pack_name") for schema in ASSETS]
        if any(map(_library, packs)):
            kept.append(f"stage:{stage}")
            library.append(f"stage:{stage}")
            continue
        if not owned("main", "m_live_stage", (stage,), isinstance(model, str) and len(model) > 4):
            continue
        if rows.remains("main", "m_live_3d_asset", "live_stage_master_id=?", (stage,)) or rows.remains(
                "main", "m_live_mv", "live_stage_master_id=?", (stage,)):
            kept.append(f"stage:{stage}")
            continue
        rows.take("main", "m_live_stage", "id=?", (stage,))
        packages.add(f"live:{stage}")
        models.add(model)
    models |= {key[0] for schema in ASSETS for key in fresh.get((schema, "stage"), {})}
    for model in sorted(models):
        if not isinstance(model, str) or rows.remains("main", "m_live_stage", "stage_model_asset_path=?", (model,)):
            continue
        for schema in ASSETS:
            pack = rows.values(schema, "stage", (model,), ["pack_name"]).get("pack_name")
            if pack is not None and not _library(pack) and owned(schema, "stage", (model,), len(model) > 4):
                rows.take(schema, "stage", "asset_path=?", (model,))
                rows.take(schema, "stage_dependency", "asset_path=?", (model,))
    timelines = [row["timeline"] for row in assets] + sorted(
        {key[0] for schema in ASSETS for key in fresh.get((schema, "live_timeline"), {})})
    _family(rows, owned, "live_timeline", timelines, "timeline")
    props = [row.get("live_prop_skeleton_asset_path") for row in assets] + sorted(
        {key[0] for schema in ASSETS for key in fresh.get((schema, "live_prop_skeleton"), {})})
    _family(rows, owned, "live_prop_skeleton", props, "live_prop_skeleton_asset_path")
    effects = {row["stage_effect_asset_path"] for row in assets} | {
        key[0] for schema in ASSETS for key in fresh.get((schema, "stage_effect"), {})}
    for effect in sorted(effect for effect in effects if isinstance(effect, str)):
        if rows.remains("main", "m_live_3d_asset", "stage_effect_asset_path=?", (effect,)):
            continue
        for schema in ASSETS:
            pack = rows.values(schema, "stage_effect", (effect,), ["pack_name"]).get("pack_name")
            if pack is not None and not _library(pack) and owned(schema, "stage_effect", (effect,), bool(
                    catalog_delta._STAGE_EFFECT_KEY.fullmatch(effect))):
                rows.take(schema, "stage_effect", "asset_path=?", (effect,))

    songs = ([song] if song is not None else []) + [value for _, value in fresh.get(("main", "m_live"), {}).values()]
    jackets = {row.get("jacket_asset_path") for row in songs} | {
        key[0] for schema in ASSETS for key in fresh.get((schema, "texture"), {})}
    for jacket in sorted(key for key in jackets if isinstance(key, str)):
        if rows.remains("main", "m_live", "? IN (jacket_asset_path,background_asset_path)", (jacket,)) or rows.remains(
                "main", "m_jacket", "jacket_asset_path=?", (jacket,)):
            continue
        for schema in ASSETS:
            pack = rows.values(schema, "texture", (jacket,), ["pack_name"]).get("pack_name")
            if pack is not None and not _library(pack) and owned(schema, "texture", (jacket,), bool(
                    catalog_delta._JACKET_KEY.fullmatch(jacket))):
                rows.take(schema, "texture", "asset_path=?", (jacket,))
    sheets = {row.get(column) for row in songs for column in ("bgm_path", "chorus_bgm_path")} | {
        key[0] for schema in ASSETS for key in fresh.get((schema, "m_asset_sound"), {})}
    for sheet in sorted(key for key in sheets if isinstance(key, str)):
        if rows.remains("main", "m_live", "? IN (bgm_path,chorus_bgm_path)", (sheet,)):
            continue
        for schema in ASSETS:
            row = rows.values(schema, "m_asset_sound", (sheet,), ["acb_pack_name", "awb_pack_name"])
            managed = bool(row) and all(_PACK.fullmatch(value) for value in row.values() if value) and any(row.values())
            if row and owned(schema, "m_asset_sound", (sheet,), managed):
                rows.take(schema, "m_asset_sound", "sheet_name=?", (sheet,))

    packages |= {f"suit:{suit}" for suit in suits}
    for schema in ASSETS:
        for package in sorted(packages):
            rows.take(schema, "m_asset_package_mapping", "package_key=?", (package,))
            rows.take(schema, "m_asset_package", "package_key=?", (package,))
        for model in suits.values():
            rows.take(schema, "member_model", "asset_path=?", (model,))
            rows.take(schema, "member_model_dependency", "asset_path=?", (model,))
    return {"difficulties": difficulties, "suits": suits, "kept": kept, "library": library, "fresh": fresh,
            "owned": owned, "assetGone": asset_gone, "known": _merged(known["catalogs"])}


def _attributed(rows, known, catalogs, live_id):
    """The MV files (``mvstudio_*``) this song brought: from its catalogs, records and removed rows.

    Only MV files that no catalog names any more ever leave static/, so every known version counts.
    """
    packs = {key[0] for schema in ASSETS for key in catalogs.get((schema, "m_asset_pack"), {})}
    for entry in known["entries"]:
        packs.update(Path(path).name for path in entry["files"] if path.startswith("static/"))
    song = rows.db.execute(f"SELECT owned FROM main.{SONGS} WHERE live_id=?", (live_id,)).fetchone() if rows.exists(
        "main", SONGS) and "owned" in rows.columns("main", SONGS) else None
    if song is not None:
        try:
            owned = json.loads(song[0] or "{}")
            packs.update(owned.get("packs") or {})
        except (ValueError, TypeError, AttributeError):
            pass
    for (schema, table), keys in rows.keys.items():
        if schema not in ASSETS:
            continue
        columns = [column for column in manage._PACK_COLUMNS if column in rows.columns(schema, table)]
        for key in keys:
            packs.update(value for value in rows.values(schema, table, key, columns).values() if isinstance(value, str))
    return sorted(pack for pack in packs if isinstance(pack, str) and _PACK.fullmatch(pack))


def _plan_packs(rows, packs, owned):
    """Main-package mappings and pack rows of the song's MV files that nothing else names."""
    for schema in ASSETS:
        for pack in packs:
            row = rows.values(schema, "m_asset_package_mapping", ("main", pack), ["category"])
            if row and row["category"] in (6, 8) and owned(schema, "m_asset_package_mapping", ("main", pack), True) \
                    and not _pack_used(rows, schema, pack, main_too=False):
                rows.take(schema, "m_asset_package_mapping", "package_key='main' AND pack_name=?", (pack,))
        for pack in packs:
            if rows.values(schema, "m_asset_pack", (pack,), ["pack_name"]) and owned(
                    schema, "m_asset_pack", (pack,), True) and not _pack_used(rows, schema, pack):
                rows.take(schema, "m_asset_pack", "pack_name=?", (pack,))


def _unclaimed(rows, packs):
    """MV files (``mvstudio_*``) that only a pack row names, and that no installed MV claims.

    These are left over from older installs whose versions are no longer known. They are shown in the
    review and never removed: nothing proves which MV they came from.
    """
    found = set()
    for schema in ASSETS:
        for (pack,) in rows.db.execute(f"SELECT pack_name FROM {schema}.m_asset_pack") if rows.exists(
                schema, "m_asset_pack") else ():
            if isinstance(pack, str) and _PACK.fullmatch(pack) and pack not in packs \
                    and not _pack_used(rows, schema, pack):
                found.add(pack)
    return sorted(found)


def _plan_main(rows):
    origins = ledger.origins(rows.db)
    result = {}
    for schema in ASSETS:
        removed = {key for key in rows.keys.get((schema, "m_asset_package_mapping"), ()) if key[0] == "main"}
        if not removed:
            continue
        remaining = [(name, size) for name, size in rows.db.execute(
            f"SELECT pack_name, file_size FROM {schema}.m_asset_package_mapping WHERE package_key='main'")
            if ("main", name) not in removed]
        origin = origins.get(schema + ".db")
        listing = ledger.listing(remaining)
        if origin is not None and origin["listing"] == listing:
            result[schema] = {"version": origin["version"], "pack_num": origin["pack_num"], "restored": True}
        else:
            result[schema] = {"version": listing, "pack_num": len(remaining), "restored": False}
    return result


def _plan_tables(rows):
    """Bookkeeping tables that the removal leaves empty are dropped, as on a game that never had a pack.
    MV Studio's song table stays when it existed before the first pack song."""
    empty = []
    for table in (SONGS, RECEIPTS, ledger.INSTALLS):
        if table == SONGS and ledger.songs_table_existed(rows.db):
            continue  # MV Studio's table from before the first pack song: MV Studio keeps it, empty or not
        if rows.exists("main", table) and not rows.remains("main", table, "1"):
            empty.append(table)
    pack_songs = any(rows.exists("main", table) and rows.remains("main", table, "1")
                     for table in (RECEIPTS, ledger.INSTALLS))
    if rows.exists("main", ledger.ORIGINS) and not pack_songs:
        empty.append(ledger.ORIGINS)
    return empty


# ---------------------------------------------------------------- player data

def _user_tables(db):
    if not _attached(db, "userdata"):
        return {}
    return {row[0]: [column[1] for column in db.execute(f"PRAGMA userdata.table_info({_quote(row[0])})")]
            for row in db.execute("SELECT name FROM userdata.sqlite_schema WHERE type='table'")}


def _replacement(db, rows, history, live_id, user, member, suit, removed, tables):
    """The original costume a player gets back for one of the song's costumes, or None."""
    position = suit - (1_000_000_000 + live_id * 10)
    candidates = [row.get("suit_master_id") for row in history
                  if row.get("position") == position and row.get("member_master_id") == member]
    init = db.execute("SELECT suit_m_id FROM main.m_member_init WHERE member_m_id=?", (member,)).fetchone() \
        if rows.exists("main", "m_member_init") else None
    if init is not None:
        candidates.append(init[0])
    for candidate in candidates:
        if (type(candidate) is not int or _MV_SUITS[0] <= candidate <= _MV_SUITS[1] or candidate in removed
                or db.execute("SELECT 1 FROM main.m_suit WHERE id=? AND member_m_id=?",
                              (candidate, member)).fetchone() is None):
            continue
        if "u_suit" not in tables or user is None or db.execute(
                "SELECT 1 FROM userdata.u_suit WHERE user_id=? AND suit_master_id IN (?,?,?)",
                (user, *_stored(candidate))).fetchone():
            return candidate
    return None


_PAIRS = ("card_with_suit_dict", "card_with_suit")  # the Go server's dictionaries as flat JSON [card, suit, ...]


def _json_value(raw):
    """A JSON value stored as text or bytes, or None."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeError:
            return None
    if not isinstance(raw, str):
        return None
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        return None


def _names_suit(value, suits, named=False, depth=0):
    """Whether a JSON value holds one of the costumes under a suit or costume key (anywhere when ``named``)."""
    if depth > 64:
        return True  # too deep to read: treated as a reference, which blocks rather than misses it
    if isinstance(value, dict):
        return any(_names_suit(item, suits, named or "suit" in str(key).lower() or "costume" in str(key).lower(),
                               depth + 1) for key, item in value.items())
    if isinstance(value, list):
        return any(_names_suit(item, suits, named, depth + 1) for item in value)
    return named and _number(value) in suits


def _card_member(db, rows, card):
    if card is None or not rows.exists("main", "m_card"):
        return None
    found = db.execute("SELECT member_m_id FROM main.m_card WHERE id=?", (card,)).fetchone()
    return found[0] if found is not None else None


def _plan_serialized(rows, tables, live_id, suits_removed, suit_members, history, doomed, result, changes):
    """Costumes saved inside JSON values: the last-play decks of other songs (``card_with_suit_dict``, the
    Go server's flat list [card, suit, ...]) get the original costume back, as in a deck; any other
    value that holds one of the song's costumes under a suit or costume key blocks the removal."""
    db = rows.db
    stem = str((1_000_000_000 + live_id * 10) // 10)  # the digits every costume ID of the song starts with
    for table, columns in sorted(tables.items()):
        for column in columns:
            if _SUIT_COLUMN.search(column) or column == "user_id":
                continue
            where = f"typeof({_quote(column)}) IN ('text','blob') AND instr(CAST({_quote(column)} AS TEXT), ?) > 0"
            try:
                if db.execute(f"SELECT 1 FROM userdata.{_quote(table)} WHERE {where} LIMIT 1", (stem,)).fetchone() is None:
                    continue
                user = "user_id" if "user_id" in columns else "NULL"
                found = db.execute(f"SELECT rowid, {user}, {_quote(column)} FROM userdata.{_quote(table)} WHERE {where}",
                                   (stem,)).fetchall()
            except sqlite3.OperationalError:
                result["blocked"].append(COSTUME_UNKNOWN)
                continue
            named = "suit" in column.lower() or "costume" in column.lower()
            for rowid, user, raw in found:
                if rowid in doomed.get(table, ()):
                    continue  # the removal deletes this row
                value = _json_value(raw)
                if column not in _PAIRS:
                    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
                    if _names_suit(value, suits_removed, named) or (value is None and named and any(
                            re.search(rf"(?<![0-9]){suit}(?![0-9])", text) for suit in suits_removed)):
                        result["blocked"].append(COSTUME_UNKNOWN)
                    continue
                if not isinstance(value, list) or len(value) % 2:
                    if value is None or _names_suit(value, suits_removed, True):
                        result["blocked"].append(COSTUME_UNKNOWN)
                    continue
                pairs, replaced, stop = list(value), [], None
                for index in range(1, len(pairs), 2):
                    suit = _number(pairs[index])
                    if suit not in suits_removed:
                        continue
                    member = _card_member(db, rows, _number(pairs[index - 1]))
                    if type(pairs[index]) is not int or member is None or member != suit_members.get(suit, member):
                        stop = COSTUME_UNKNOWN
                        break
                    replacement = _replacement(db, rows, history, live_id, user, member, suit, suits_removed, tables)
                    if replacement is None:
                        stop = COSTUME_NOT_OWNED
                        break
                    pairs[index] = replacement
                    replaced.append((suit, replacement))
                if stop is not None:
                    result["blocked"].append(stop)
                    continue
                if not replaced:
                    continue
                text = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
                result["rewrites"].append((table, column, rowid, raw, text.encode("utf-8") if isinstance(raw, bytes)
                                           else text))
                for suit, replacement in replaced:
                    changes[(table, suit, replacement)] = changes.get((table, suit, replacement), 0) + 1


def _plan_users(rows, live_id, difficulties, suits_removed, suit_members, history):
    """Player rows to delete or reset, costume slots to change back, and what blocks the removal."""
    db = rows.db
    tables = _user_tables(db)
    result = {"deletes": [], "updates": [], "rewrites": [], "costumes": [], "counts": {}, "blocked": [],
              "tables": sorted(tables)}
    if not tables:
        return result
    scopes = {"live": [live_id], "difficulty": difficulties, "suit": sorted(suits_removed)}
    for table, column, kind in manage._USER_DELETES:
        values = [value for identifier in scopes[kind] for value in _stored(identifier)]
        if values and column in tables.get(table, ()):
            count = db.execute(f"SELECT COUNT(*) FROM userdata.{_quote(table)} WHERE {_quote(column)} IN "
                               f"({_marks(values)})", values).fetchone()[0]
            if count:
                result["deletes"].append((table, f"{_quote(column)} IN ({_marks(values)})", values))
                result["counts"][table] = result["counts"].get(table, 0) + count
    ids = [value for identifier in difficulties for value in _stored(identifier)]
    for column, value in manage._USER_STATUS:
        if ids and column in tables.get("u_status", ()):
            count = db.execute(f"SELECT COUNT(*) FROM userdata.u_status WHERE {_quote(column)} IN ({_marks(ids)})",
                               ids).fetchone()[0]
            if count:
                result["updates"].append(("u_status", column, value, ids))
                result["counts"][f"u_status.{column}"] = count
    live = ids and "live_difficulty_id" in tables.get("u_start_live_request", ()) and db.execute(
        f"SELECT 1 FROM userdata.u_start_live_request WHERE live_difficulty_id IN ({_marks(ids)})", ids).fetchone()
    if ids and not live and "live_stage" in tables.get("u_live", ()):
        for (stage,) in db.execute("SELECT live_stage FROM userdata.u_live"):
            try:
                value = json.loads(stage) if isinstance(stage, (str, bytes)) else None
            except ValueError:
                value = None
            if isinstance(value, dict) and value.get("live_difficulty_id") in difficulties:
                live = True
                break
    if live:
        result["blocked"].append(manage.BLOCK_LIVE)
    for table, columns in (("u_set_profile", ("voltage_live_difficulty_id", "commbo_live_difficulty_id")),
                           ("u_steady_voltage_ranking", ("select_live_difficulty_id",))):
        if ids and any(column in tables.get(table, ()) and db.execute(
                f"SELECT 1 FROM userdata.{table} WHERE {column} IN ({_marks(ids)})", ids).fetchone()
                for column in columns):
            result["blocked"].append(manage.BLOCK_SHOWCASE)
            break

    doomed = {}
    for table, where, params in result["deletes"]:
        doomed.setdefault(table, set()).update(row[0] for row in db.execute(
            f"SELECT rowid FROM userdata.{_quote(table)} WHERE {where}", params))
    values = [value for suit in sorted(suits_removed) for value in _stored(suit)]
    changes = {}
    for table, columns in sorted(tables.items()):
        for column in columns:
            if not values or not _SUIT_COLUMN.search(column):
                continue
            found = db.execute(f"SELECT 1 FROM userdata.{_quote(table)} WHERE {_quote(column)} IN ({_marks(values)}) "
                               "LIMIT 1", values).fetchone()
            if found is None or (table, column) == ("u_suit", "suit_master_id"):
                continue
            mv_deck = table in ("u_live_mv_deck", "u_live_mv_deck_custom")
            slot = re.fullmatch(r"suit_master_id_([0-9]+)", column)
            if mv_deck and slot:
                context = f"member_master_id_{slot[1]}"
            elif table == "u_live_deck" and slot:
                context = f"card_master_id_{slot[1]}"
            elif table == "u_member" and column == "suit_master_id":
                context = "member_master_id"
            else:
                context = None
            if context is None or context not in columns or "user_id" not in columns:
                result["blocked"].append(COSTUME_UNKNOWN)
                continue
            scope = " AND live_master_id NOT IN (?,?,?)" if mv_deck and "live_master_id" in columns else ""
            try:
                found = db.execute(f"SELECT rowid, user_id, {_quote(context)}, {_quote(column)} FROM "
                                   f"userdata.{_quote(table)} WHERE {_quote(column)} IN ({_marks(values)}){scope}",
                                   (*values, *(_stored(live_id) if scope else ()))).fetchall()
            except sqlite3.OperationalError:
                result["blocked"].append(COSTUME_UNKNOWN)
                continue
            for rowid, user, owner, stored in found:
                if rowid in doomed.get(table, ()):
                    continue  # the removal deletes this row
                suit = _number(stored)
                member = _number(owner)
                if table == "u_live_deck":
                    card = db.execute("SELECT member_m_id FROM main.m_card WHERE id=?", (member,)).fetchone() \
                        if rows.exists("main", "m_card") and member is not None else None
                    member = card[0] if card is not None else suit_members.get(suit)
                if member is None or member != suit_members.get(suit, member):
                    result["blocked"].append(COSTUME_UNKNOWN)
                    continue
                replacement = _replacement(db, rows, history, live_id, user, member, suit, suits_removed, tables)
                if replacement is None:
                    result["blocked"].append(COSTUME_NOT_OWNED)
                    continue
                result["updates"].append((table, column, replacement, (rowid, *_stored(suit))))
                key = (table, suit, replacement)
                changes[key] = changes.get(key, 0) + 1
    if suits_removed:
        _plan_serialized(rows, tables, live_id, suits_removed, suit_members, history, doomed, result, changes)
    result["costumes"] = [{"table": table, "from": old, "to": new, "count": count}
                          for (table, old, new), count in sorted(changes.items())]
    result["blocked"] = list(dict.fromkeys(result["blocked"]))
    return result


# ---------------------------------------------------------------- files

def _file_entry(root, relative):
    path = root / relative
    try:
        if path.is_symlink() or not path.is_file() or path.resolve() != path or not path.is_relative_to(root):
            return None
        with path.open("rb") as stream:
            digest = sha256()
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
        return {"path": relative, "bytes": path.stat().st_size, "sha256": digest.hexdigest()}
    except OSError:
        return None


def _plan_files(root, live_id, difficulties, entries):
    """The song's chart, editor motion and stage review files (its MV packs are handled separately)."""
    root = Path(root).resolve()
    asset = live_id * 100 + 1
    paths = {f"assets/stages/{identifier}.json" for identifier in difficulties}
    paths.add(f"native-stage-motion/{asset}.bin")
    for folder, suffix in ((f"native-stage-review/{asset}", ".json"), (f"native-stage-motion/{asset}", ".bin")):
        directory = root / folder
        if directory.is_dir() and not directory.is_symlink():
            paths.update(f"{folder}/{child.name}" for child in directory.iterdir() if child.name.endswith(suffix))
    for entry in entries:
        paths.update(path for path in entry["files"] if not path.startswith("static/"))
    found = [_file_entry(root, relative) for relative in sorted(paths) if _song_file(relative, live_id)]
    return [entry for entry in found if entry is not None]


def _song_file(relative, live_id):
    """Whether a runtime-relative path is one of the files an MV file installs for this song."""
    match = _SONG_FILE.fullmatch(relative) if isinstance(relative, str) else None
    if match is None or type(live_id) is not int:
        return False
    chart, *assets = match.groups()
    if chart is not None:
        return int(chart) // 1000 == live_id
    return int(next(value for value in assets if value is not None)) == live_id * 100 + 1


def _pack_paths(root, packs):
    found = {}
    for pack in packs:
        for folder in manage._pack_roots(root):
            path = folder / pack
            if path.is_file() and not path.is_symlink():
                found[pack] = path
                break
    return found


# ---------------------------------------------------------------- review

def _title(db, rows, live_id, known):
    if rows.exists("main", SONGS):
        row = db.execute(f"SELECT title FROM main.{SONGS} WHERE live_id=?", (live_id,)).fetchone()
        if row is not None and isinstance(row[0], str) and row[0].strip():
            return row[0]
    for entry in known["entries"]:
        if entry.get("pack_name"):
            return entry["pack_name"]
    if known.get("pack"):
        return known["pack"]["name"]
    return f"MV {live_id}"


def _suit_names(db, rows, suit):
    """A costume's name in each GL language that has it: {language: name}."""
    if not rows.exists("main", "m_suit") or "name" not in rows.columns("main", "m_suit"):
        return {}
    found = db.execute("SELECT name FROM main.m_suit WHERE id=?", (suit,)).fetchone()
    key = found[0] if found is not None else None
    if not isinstance(key, str) or not key.startswith("k."):
        return {}
    names = {}
    for schema in DICTIONARIES:
        if not rows.exists(schema, "m_dictionary"):
            continue
        message = db.execute(f"SELECT message FROM {schema}.m_dictionary WHERE id=?", (key[2:],)).fetchone()
        if message is not None and isinstance(message[0], str) and message[0].strip():
            names[schema.split("_", 1)[1]] = message[0].strip()[:200]
    return names


def _plan(db, root, live_id, pack_dirs):
    _require(type(live_id) is int, SELECT)
    _require(_LIVES[0] <= live_id <= _LIVES[1], SELECT)
    if not _installed_any(db, live_id) and live_id in _cleanups(db):
        return _plan_cleanup(db, root, live_id)
    rows = _Rows(db)
    known = _known(db, root, live_id, pack_dirs)
    # Only songs an MV file installed: a receipt, an install record, or (before receipts) the song's
    # own stage, which MV Studio never adds.
    _require(known["mode"] is not None and manage.pack_installed(db, live_id), SELECT)
    title = _title(db, rows, live_id, known)
    plan = _plan_rows(rows, known, live_id)
    owned = plan["owned"]
    packs = _attributed(rows, known, plan["known"], live_id)
    for schema in ASSETS:
        if rows.exists(schema, "m_asset_pack"):
            rows.read_pack_names(schema, set(packs) | {pack for (pack,) in db.execute(
                f"SELECT pack_name FROM {schema}.m_asset_pack") if isinstance(pack, str) and _PACK.fullmatch(pack)})
    _plan_packs(rows, packs, owned)
    main = _plan_main(rows)
    drops = _plan_tables(rows)

    base = 1_000_000_000 + live_id * 10
    suit_members = {}
    for key, (_, value) in plan["known"].get(("main", "m_suit"), {}).items():
        suit_members.setdefault(key[0], value.get("member_m_id"))
    for suit in (base + position for position in _SLOTS):
        row = rows.values("main", "m_suit", (suit,), ["member_m_id"])
        if row:
            suit_members[suit] = row["member_m_id"]
    kept_suits = {int(item.split(":")[1]) for item in plan["kept"] if item.startswith("suit:")}
    removed = {base + position for position in _SLOTS} - kept_suits
    history = [dict(zip(("position", "member_master_id", "suit_master_id"), row)) for row in db.execute(
        "SELECT position, member_master_id, suit_master_id FROM main.m_live_member_mapping WHERE mapping_id=?",
        (live_id,))]
    for catalog in known["catalogs"]:
        history += [value for _, value in catalog["rows"].get(("main", "m_live_member_mapping"), {}).values()]
    users = _plan_users(rows, live_id, plan["difficulties"], removed, suit_members, history)

    blocked = list(users["blocked"])
    touched = {(schema, table) for schema, table in rows.keys} | {
        ("userdata", item[0]) for item in users["deletes"] + users["updates"] + users["rewrites"]}
    if any(db.execute(f"SELECT 1 FROM {schema}.sqlite_schema WHERE type='trigger' AND tbl_name=? LIMIT 1",
                      (table,)).fetchone() for schema, table in touched):
        blocked.append(TRIGGERS)

    files = _plan_files(root, live_id, plan["difficulties"], known["entries"])
    present = _pack_paths(root, packs)
    named = {pack for schema in ASSETS for pack in present if _pack_used(rows, schema, pack)
             or rows.remains(schema, "m_asset_pack", "pack_name=?", (pack,))}
    named |= manage._packs_named_region(root, "jp", set(present))
    counts, listed = {}, {}
    # masterdata (the song's own rows) first, then the dictionaries, then the asset catalogs
    for (schema, table), keys in sorted(rows.keys.items(), key=lambda item: (
            item[0][0] != "main", item[0][0] not in DICTIONARIES, item[0])):
        label = "masterdata" if schema == "main" else schema
        counts.setdefault(label, {})[table] = len(keys)
        listed.setdefault(label, {})[table] = sorted(_key_text(key) for key in keys)
    summary = {
        "liveId": live_id, "title": title, "kind": "pack" if known["installed"] else "incomplete",
        "source": known["mode"], "packFile": known["pack"]["file"] if known.get("pack") else None,
        "installedDigest": known["receipt"] or (known["pack"] or {}).get("digest"),
        "versions": [{"digest": catalog["digest"], "state": catalog["state"], "revision": catalog["revision"]}
                     for catalog in known["catalogs"]],
        "difficulties": plan["difficulties"], "rows": counts, "rowKeys": listed,
        "mainPackage": {schema: "restored" if value["restored"] else "recounted" for schema, value in main.items()},
        "droppedTables": drops, "files": files,
        "packs": {"move": sorted(set(present) - named), "kept": sorted(set(present) & named),
                  "unclaimed": _unclaimed(rows, packs)},
        "users": dict(sorted(users["counts"].items())), "costumes": users["costumes"],
        "suitNames": {str(suit): _suit_names(db, rows, suit) for suit in sorted(
            {change[side] for change in users["costumes"] for side in ("from", "to")})},
        "kept": sorted(plan["kept"]),
        "library": sorted(plan["library"]),
    }
    # The token covers every row by its key, and every player row the removal changes.
    players = [[table, where, [repr(value) for value in values]] for table, where, values in users["deletes"]]
    players += [[table, column, repr(value), [repr(item) for item in scope]]
                for table, column, value, scope in users["updates"]]
    players += [[table, column, rowid, repr(old), repr(new)] for table, column, rowid, old, new in users["rewrites"]]
    review = {"summary": summary, "blocked": blocked, "players": players}
    token = sha256(_canonical(review).encode()).hexdigest()
    return {"review_token": token, "summary": summary, "blocked": blocked}, {
        "rows": rows, "main": main, "drops": drops, "users": users, "packs": packs, "present": present}


# ---------------------------------------------------------------- public API

def list_installed(root):
    """MV songs installed from MV files, installs that stopped before the song was added, and removed
    songs whose files are not all cleaned up yet (kind "cleanup"). Only what ``plan`` accepts is listed."""
    with _friendly():
        _settle(root)
        with _open(root, write=False) as db:
            rows = _Rows(db)
            lives = set()
            if rows.exists("main", RECEIPTS):
                lives |= {row[0] for row in db.execute(f"SELECT live_id FROM main.{RECEIPTS}")}
            entries = ledger.entries(db)
            lives |= {entry["live_id"] for entry in entries}
            if rows.exists("main", SONGS):
                # Installed from an MV file before receipts existed (recognised by the song's own stage).
                lives |= {live_id for (live_id,) in db.execute(f"SELECT live_id FROM main.{SONGS}")}
            result = []
            for live_id in sorted(value for value in lives if type(value) is int and _LIVES[0] <= value <= _LIVES[1]):
                mine = [entry for entry in entries if entry["live_id"] == live_id]
                installed = db.execute("SELECT 1 FROM main.m_live WHERE live_id=?", (live_id,)).fetchone() is not None
                if not (installed or mine) or not manage.pack_installed(db, live_id):
                    continue  # a receipt with nothing behind it, or a song MV Studio made: plan refuses it
                known = {"entries": mine, "pack": None}
                current = next((entry for entry in mine if entry["state"] == "installed"),
                               next((entry for entry in mine if entry["state"] == "pending"), {}))
                result.append({"liveId": live_id, "title": _title(db, rows, live_id, known),
                               "kind": "pack" if installed else "incomplete", "revision": current.get("revision"),
                               "packFile": current.get("pack_file"),
                               "recorded": any(entry["state"] == "installed" for entry in mine)})
            listed = {item["liveId"] for item in result}
            for live_id, pending in sorted(_cleanups(db).items()):
                if live_id not in listed:
                    result.append({"liveId": live_id, "title": _cleanup_title(pending, live_id), "kind": "cleanup",
                                   "revision": None, "packFile": None, "recorded": False})
            return sorted(result, key=lambda item: item["liveId"])


def _require_region(region):
    _require(region == REGION, GL_ONLY)


def plan(root, live_id, *, region=REGION, pack_dirs=None):
    """What removing the song deletes, changes and moves, why it is blocked, and the token to remove it."""
    _require_region(region)
    directories = _default_pack_dirs(root) if pack_dirs is None else pack_dirs
    with _friendly():
        _settle(root)
        with _open(root, write=False) as db:
            return _plan(db, Path(root).resolve(), live_id, directories)[0]


_SERVER_NAMES = frozenset({"elichika", "elichika.exe", "libelichika.so"})
_PROC = "/proc"
_WINDOWS = os.name == "nt"


def _process_names():
    """The executable names of the running processes on a host without /proc (macOS, Windows), or None
    when they cannot be listed."""
    import subprocess

    if _WINDOWS:
        command = ["tasklist", "/FO", "CSV", "/NH"]
    else:
        command = ["ps", "-A", "-o", "comm="]
    try:
        listed = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if listed.returncode != 0:
        return None
    names = set()
    for line in listed.stdout.splitlines():
        line = line.strip()
        if _WINDOWS:
            line = line.split('","', 1)[0].strip('"')
        if line:
            # Windows names are case-blind. Elsewhere the case counts: the Mac app's own executable is
            # "Elichika", its game server "elichika".
            name = re.split(r"[\\/]", line)[-1]
            names.add(name.lower() if _WINDOWS else name)
    return names or None


def _require_server_stopped():
    import costume_management
    from adminui import serverctl

    if getattr(serverctl, "_controller", None) is None and not Path(_PROC).is_dir():
        names = _process_names()
        _require(names is not None, SERVER_UNKNOWN)
        _require(not names & _SERVER_NAMES, STOP_SERVER)
        return
    try:
        costume_management.assert_server_stopped()
    except costume_management.ManagementError as error:
        raise ValueError(STOP_SERVER) from error


def _free_space(root, folder, files, packs):
    """The backup (databases and the song's files) and, where the backup folder is on another file system
    than the runtime (shared storage on Android), the copies that moving the song's MV files and giving
    the kept backups their own copies make."""
    repo = Path(root).resolve()
    need = sum(path.stat().st_size for path in manage._paths(repo / "assets/db" / REGION, REGION, True).values())
    if (repo / "userdata.db").is_file():
        need += (repo / "userdata.db").stat().st_size
    need += sum(entry["bytes"] for entry in files)
    probe = folder
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    device = probe.stat().st_dev
    backups = manage._studio_backups(root)
    for path in packs:
        stat = path.stat()
        if stat.st_dev != device:
            receivers = sum(1 for entry in backups if (manage._manifest_packs(entry) is None
                                                       or path.name.removesuffix("_i") in manage._manifest_packs(entry)))
            need += stat.st_size * (1 + receivers)
    if repo.stat().st_dev != device:
        need += sum(entry["bytes"] for entry in files) * len(backups)
    _require(shutil.disk_usage(probe).free >= need + (16 << 20), NO_SPACE)


def _pending_add(db, name, live_id, files, packs, title=None):
    """Inside the removal transaction: what is left to clean up once it commits."""
    db.execute(f"CREATE TABLE IF NOT EXISTS main.{PENDING} (name TEXT PRIMARY KEY, live_id INTEGER NOT NULL, "
               "files TEXT NOT NULL, packs TEXT NOT NULL, created_at INTEGER NOT NULL, title TEXT)")
    if "title" not in {row[1] for row in db.execute(f"PRAGMA main.table_info({PENDING})")}:
        db.execute(f"ALTER TABLE main.{PENDING} ADD COLUMN title TEXT")  # written by an earlier build
    db.execute(f"INSERT INTO main.{PENDING} (name, live_id, files, packs, created_at, title) VALUES (?,?,?,?,?,?)",
               (name, live_id, _canonical(files), _canonical(sorted(packs)), int(time.time()),
                title if isinstance(title, str) else None))


def _master(root, mode):
    path = Path(root).resolve() / "assets/db" / REGION / "masterdata.db"
    _require(path.is_file() and not path.is_symlink() and (mode == "ro" or path.stat().st_nlink == 1), LINKED)
    return closing(sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True, isolation_level=None, timeout=_TIMEOUT))


def _pending(root):
    """The removals of this runtime that committed but whose files are not all cleaned up.

    They are kept in this runtime's own masterdata, written in the removal's transaction, so nothing
    in the (shared) backup folder can add one. An entry that does not describe this song's own files
    is never acted on.
    """
    try:
        with _master(root, "ro") as db:
            return _pending_entries(db)
    except ValueError:
        return []


def _pending_entries(db):
    """``_pending`` on an open connection whose main schema is the GL masterdata."""
    if db.execute("SELECT 1 FROM main.sqlite_schema WHERE type='table' AND name=?", (PENDING,)).fetchone() is None:
        return []
    columns = {row[1] for row in db.execute(f"PRAGMA main.table_info({PENDING})")}
    title = "title" if "title" in columns else "NULL"
    rows = db.execute(f"SELECT name, live_id, files, packs, {title} FROM main.{PENDING} ORDER BY name").fetchall()
    result = []
    for name, live_id, files, packs, title in rows:
        entry = {"name": name, "liveId": live_id, "valid": False,
                 "title": title.strip() if isinstance(title, str) and 0 < len(title.strip()) <= 400
                 and title.isprintable() else None}
        try:
            files, packs = json.loads(files), json.loads(packs)
            match = _REMOVAL_NAME.fullmatch(name) if isinstance(name, str) else None
            valid = (match is not None and type(live_id) is int and int(match[1]) == live_id
                     and _LIVES[0] <= live_id <= _LIVES[1] and isinstance(files, list) and isinstance(packs, list)
                     and all(isinstance(item, dict) and _song_file(item.get("path"), live_id)
                             and type(item.get("bytes")) is int and isinstance(item.get("sha256"), str)
                             and _DIGEST.fullmatch(item["sha256"]) for item in files)
                     and all(isinstance(pack, str) and _PACK.fullmatch(pack) for pack in packs))
        except (TypeError, ValueError):
            valid = False
        if valid:
            entry.update(valid=True, files=files, packs=packs)
        result.append(entry)
    return result


def _installed_any(db, live_id):
    """Whether anything of the song is installed: its song row, a receipt or an install record."""
    if db.execute("SELECT 1 FROM main.m_live WHERE live_id=?", (live_id,)).fetchone():
        return True
    rows = _Rows(db)
    return any(rows.exists("main", table) and db.execute(
        f"SELECT 1 FROM main.{table} WHERE live_id=? LIMIT 1", (live_id,)).fetchone()
        for table in (RECEIPTS, ledger.INSTALLS))


def _cleanups(db):
    """{song ID: [pending entries]} of removed songs whose clean-up has not finished. Listed so that the
    clean-up can be finished on its own, even when no MV is installed any more."""
    found = {}
    for entry in _pending_entries(db):
        if entry["valid"] and not _installed_any(db, entry["liveId"]):
            found.setdefault(entry["liveId"], []).append(entry)
    return found


def _cleanup_title(entries, live_id):
    return next((entry["title"] for entry in entries if entry.get("title")), f"MV {live_id}")


def _plan_cleanup(db, root, live_id):
    """The review of finishing an unfinished clean-up: the files and MV files it deletes or moves."""
    entries = _cleanups(db).get(live_id)
    _require(entries, SELECT)
    files, packs = [], []
    for entry in entries:
        for item in entry["files"]:
            current = _file_entry(Path(root), item["path"])
            if current is not None and current["sha256"] == item["sha256"] and item not in files:
                files.append(item)
        packs += [pack for pack in entry["packs"] if pack not in packs]
    present = _pack_paths(root, packs)
    named = manage._packs_named(root, set(present))
    summary = {
        "liveId": live_id, "title": _cleanup_title(entries, live_id), "kind": "cleanup", "source": "cleanup",
        "packFile": None, "installedDigest": None, "versions": [], "difficulties": [], "rows": {}, "rowKeys": {},
        "mainPackage": {}, "droppedTables": [], "files": files,
        "packs": {"move": sorted(set(present) - named), "kept": sorted(set(present) & named), "unclaimed": []},
        "users": {}, "costumes": [], "suitNames": {}, "kept": [], "library": [],
        "backups": [entry["name"] for entry in entries],
    }
    review = {"summary": summary, "blocked": [], "players": []}
    token = sha256(_canonical(review).encode()).hexdigest()
    return {"review_token": token, "summary": summary, "blocked": []}, entries


def _pending_done(root, name):
    """The clean-up of one removal finished: forget it (and the table, once empty)."""
    with _master(root, "rw") as db:
        journal, = db.execute("PRAGMA main.journal_mode").fetchone()
        _require(journal in {"delete", "truncate", "persist"}, JOURNAL)
        db.execute("PRAGMA main.synchronous=FULL")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (PENDING,)).fetchone():
                db.execute(f"DELETE FROM main.{PENDING} WHERE name IS ?", (name,))
                if db.execute(f"SELECT 1 FROM main.{PENDING} LIMIT 1").fetchone() is None:
                    db.execute(f"DROP TABLE main.{PENDING}")
            db.commit()
        except BaseException:
            db.rollback()
            raise


def _apply(db, details):
    rows = details["rows"]
    for (schema, table), keys in sorted(rows.keys.items()):
        where = rows.where_key(schema, table)
        for key in sorted(keys, key=repr):
            deleted = db.execute(f"DELETE FROM {schema}.{_quote(table)} WHERE {where}", key).rowcount
            _require(deleted == 1, CHANGED)
    for schema, header in sorted(details["main"].items()):
        changed = db.execute(f"UPDATE {schema}.m_asset_package SET version=?, pack_num=? WHERE package_key='main'",
                             (header["version"], header["pack_num"])).rowcount
        _require(changed == 1, CHANGED)
    for table in details["drops"]:
        db.execute(f"DROP TABLE main.{_quote(table)}")
    users = details["users"]
    for table, where, values in users["deletes"]:
        db.execute(f"DELETE FROM userdata.{_quote(table)} WHERE {where}", values)
    for table, column, value, scope in users["updates"]:
        target = f"userdata.{_quote(table)}"
        if table == "u_status":
            db.execute(f"UPDATE {target} SET {_quote(column)}=? WHERE {_quote(column)} IN ({_marks(scope)})",
                       (value, *scope))
            continue
        typed = (f"CASE typeof({_quote(column)}) WHEN 'blob' THEN CAST(? AS BLOB) "
                 "WHEN 'text' THEN CAST(? AS TEXT) ELSE ? END")
        rowid, *stored = scope
        changed = db.execute(f"UPDATE {target} SET {_quote(column)}={typed} WHERE rowid=? AND {_quote(column)} "
                             f"IN (?,?,?)", (value, value, value, rowid, *stored)).rowcount
        _require(changed == 1, CHANGED)
    for table, column, rowid, old, new in users["rewrites"]:
        changed = db.execute(f"UPDATE userdata.{_quote(table)} SET {_quote(column)}=? WHERE rowid=? AND "
                             f"{_quote(column)} IS ?", (new, rowid, old)).rowcount
        _require(changed == 1, CHANGED)


def _give_backups(root, entry, path, own, packs):
    """Give every other kept backup that holds this song its own copy of a file before it is deleted,
    as MV Studio does for MV files (``_quarantine``), so restoring any of them alone is complete.
    A backup holds the song when its catalogs name one of the song's MV files (or it has no manifest).
    Returns False when a backup that needs the file could not get it."""
    complete = True
    for folder in manage._studio_backups(root):
        if folder.name == own:
            continue
        named = manage._manifest_packs(folder)
        if named is not None and not named & set(packs):
            continue
        target = folder / entry["path"]
        if target.exists() or Path(str(target) + ".lz4").exists():
            continue
        try:
            manage._link_file(path, target)
        except OSError:
            pass
        complete = complete and target.is_file()
    return complete


def _delete_files(root, files, own, packs):
    """Delete the listed files where they still hold exactly the reviewed bytes. Returns (bytes, failed)."""
    root = Path(root).resolve()
    freed, failed, folders = 0, False, set()
    live_ids = {int(match[1]) for match in [_REMOVAL_NAME.fullmatch(own)] if match}
    for entry in files:
        if not any(_song_file(entry["path"], live_id) for live_id in live_ids):
            continue
        current = _file_entry(root, entry["path"])
        if current is None or current["sha256"] != entry["sha256"]:
            continue
        path = root / entry["path"]
        try:
            if not _give_backups(root, entry, path, own, packs):
                failed = True
                continue
            path.unlink()
            freed += entry["bytes"]
            folders.add(path.parent)
        except OSError:
            failed = True
    # The per-song folders go when empty, and so do the MV-file-only folders above them (only the MV
    # installer writes there). assets/stages stays: the server saves the charts it generates there and
    # does not create the folder itself.
    tops = {root / name for name in ("native-stage-review", "native-stage-motion")}
    for folder in sorted(folders, key=lambda path: len(path.parts), reverse=True):
        try:
            manage._fsync_dir(folder)
            if folder.name.isdigit() and folder.parent in tops and not any(folder.iterdir()):
                folder.rmdir()
                manage._fsync_dir(folder.parent)
        except OSError:
            failed = True
    for top in sorted(top for top in tops if any(folder == top or folder.parent == top for folder in folders)):
        try:
            if top.is_dir() and not top.is_symlink() and not any(top.iterdir()):
                top.rmdir()
                manage._fsync_dir(root)
        except OSError:
            failed = True
    return freed, failed


def _move_ios_files(root, entry, folder):
    """MV Studio's clean-up and its lists in the backups know an MV file's Android name only: move the
    iOS files nothing names the same way, after every backup that holds the Android one has its copy.
    Returns (moved files, complete)."""
    moved, complete = [], True
    try:
        present = _pack_paths(root, [pack for pack in entry["packs"] if pack.endswith("_i")])
        named = manage._packs_named(root, set(present))
        for pack, path in sorted(present.items()):
            if pack in named:
                continue
            if not _give_backups(root, {"path": f"static/{pack}"}, path, entry["name"], [pack.removesuffix("_i")]):
                complete = False
                continue
            done, failed = manage._quarantine(root, [(pack, path)], entry["name"], folder)
            moved, complete = moved + done, complete and not failed
    except (OSError, sqlite3.Error):
        complete = False
    return moved, complete


def _finish(root, entry, *, delete_files=True):
    """Clean up after a committed removal: MV files nothing names move into its backup (older backups
    that name them get their own copy first), then the song's chart, motion and review files go.
    Returns (bytes freed, moved MV files, warnings, complete)."""
    warnings = []
    folder = manage._backup_root(root) / entry["name"]
    folder = folder if folder.is_dir() and not folder.is_symlink() else None
    sizes = {pack: path.stat().st_size for pack, path in _pack_paths(root, entry["packs"]).items()}
    moved = manage._after_commit(root, warnings, entry["packs"], entry["name"], folder, ())
    ios, complete = _move_ios_files(root, entry, folder)
    moved, complete = moved + ios, complete and manage.FILES_NOT_CLEANED not in warnings
    freed = 0
    if delete_files:
        freed, failed = _delete_files(root, entry["files"], entry["name"], entry["packs"])
        complete = complete and not failed
    warnings = [warning for warning in warnings if warning != manage.FILES_NOT_CLEANED]
    if not complete:
        warnings.append(CLEANUP_PENDING)
    return freed + sum(sizes.get(pack, 0) for pack in moved), moved, warnings, complete


def remove(root, live_id, *, review_token, region=REGION, pack_dirs=None, log=print):
    """Remove a reviewed MV song. Once the catalogs committed nothing raises: a clean-up step that fails
    adds a warning (CLEANUP_PENDING, BACKUPS_NOT_PRUNED); the next Remove MV or MV install finishes it,
    and the song stays listed (kind "cleanup") so that its clean-up can also be finished on its own."""
    _require_region(region)
    _require(isinstance(review_token, str) and _DIGEST.fullmatch(review_token), STALE)
    root = Path(root).resolve(strict=True)
    directories = _default_pack_dirs(root) if pack_dirs is None else pack_dirs
    with database_maintenance.guard(root):
        _require_server_stopped()
        with _friendly():
            _settle(root)
            with _open(root, write=False) as db:
                cleanup = _plan_cleanup(db, root, live_id) if (
                    not _installed_any(db, live_id) and live_id in _cleanups(db)) else None
        if cleanup is not None:
            with _friendly():
                return _remove_cleanup(root, live_id, review_token, cleanup, log)
        staged, name = None, None
        try:
            with _friendly():
                recover_interrupted(root, log=log)
            with _friendly(), _open(root, write=True) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    review, details = _plan(db, root, live_id, directories)
                    _require(review["review_token"] == review_token, STALE)
                    if review["blocked"]:
                        raise ValueError(review["blocked"][0])
                    files = review["summary"]["files"]
                    moving = [path for pack, path in details["present"].items()
                              if pack in review["summary"]["packs"]["move"]]
                    _free_space(root, manage._backup_root(root), files, moving)
                    name = manage._operation_name(root, OPERATION, live_id)
                    _say(log, "Backing up the game databases")
                    # Kept hidden until the removal commits: a removal that never happened leaves no backup.
                    staged = manage._backup(root, name, REGION, db, userdata=True,
                                            extra=[root / entry["path"] for entry in files], staged=True)
                    _say(log, "Removing the MV from the game catalogs and player data")
                    _apply(db, details)
                    _pending_add(db, name, live_id, files, details["packs"], review["summary"]["title"])
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except BaseException:
            if staged is not None and not _committed(root, name):
                shutil.rmtree(staged, ignore_errors=True)
            raise
        folder = _publish_backup(root, name)
        _say(log, "Removing the MV's files")
        entry = {"name": name, "liveId": live_id, "files": files, "packs": details["packs"]}
        freed, moved, warnings, complete = _finish(root, entry)
        if folder is None and CLEANUP_PENDING not in warnings:
            warnings.append(CLEANUP_PENDING)
        if complete and folder is not None:
            try:
                _pending_done(root, name)
            except (OSError, ValueError, sqlite3.Error):
                pass  # Finished files are skipped next time; the entry is forgotten then.
    return {"liveId": live_id, "title": review["summary"]["title"], "removed": True,
            "backup": str(folder or manage._backup_root(root) / name), "movedPacks": moved, "freedBytes": freed,
            "warnings": list(dict.fromkeys(warnings)), "restartRequired": True}


def _remove_cleanup(root, live_id, review_token, cleanup, log):
    """Finish the clean-up of a song that was removed before (the caller holds the guard, server stopped)."""
    review, entries = cleanup
    _require(review["review_token"] == review_token, STALE)
    _say(log, "Removing the MV's files")
    freed, moved, warnings, folder = 0, [], [], None
    for entry in entries:
        folder = _publish_backup(root, entry["name"]) or folder
        more, packs, notes, complete = _finish(root, entry)
        freed, moved, warnings = freed + more, moved + packs, warnings + notes
        if complete:
            try:
                _pending_done(root, entry["name"])
            except (OSError, ValueError, sqlite3.Error):
                warnings.append(CLEANUP_PENDING)  # Its files are done; the entry is forgotten next time.
    return {"liveId": live_id, "title": review["summary"]["title"], "removed": True, "cleanup": True,
            "backup": str(folder) if folder is not None else None, "movedPacks": moved, "freedBytes": freed,
            "warnings": list(dict.fromkeys(warnings)), "restartRequired": False}


def _committed(root, name):
    """Whether a removal's transaction committed (its pending row is in masterdata). True when that cannot
    be read: the hidden backup then stays for recover_interrupted to decide."""
    try:
        return any(entry["name"] == name for entry in _pending(root))
    except (OSError, sqlite3.Error):
        return True


_STAGED_NAME = re.compile(r"\.([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}_mv-studio-" + OPERATION
                          + r"-[0-9]{1,9}(?:-[0-9]+)?)\.([0-9a-f]{12})\.staged\Z")


def _publish_backup(root, name):
    """Give a committed removal's backup its name. Returns the backup folder, or None when it has none."""
    folder = manage._backup_root(root) / name
    staged = manage._staged_backup(root, name)
    try:
        if staged.is_dir() and not staged.is_symlink() and not folder.exists():
            os.rename(staged, folder)
            manage._fsync_tree(folder.parent, files=False)
    except OSError:
        pass
    return folder if folder.is_dir() and not folder.is_symlink() else None


def _clean_staged(root, keep):
    """Delete this runtime's hidden backups of removals that never committed (``keep``: committed names)."""
    folder = manage._backup_root(root)
    if not folder.is_dir():
        return
    tag = manage._runtime_tag(root)
    for entry in folder.iterdir():
        match = _STAGED_NAME.fullmatch(entry.name)
        if match is None or match[2] != tag or match[1] in keep or entry.is_symlink() or not entry.is_dir():
            continue
        shutil.rmtree(entry, ignore_errors=True)


def _still_installed(root, live_id):
    with _open(root, write=False) as db:
        return _installed_any(db, live_id)


def recover_interrupted(root, log=print):
    """Finish the clean-up of removals that committed but did not delete or move all their files.

    Only this runtime's own pending removals (kept in its masterdata) are finished. A song that was
    installed again since keeps its files. The caller holds the maintenance guard. Returns the song
    IDs whose clean-up finished.
    """
    root = Path(root).resolve()
    finished = []
    _settle(root)
    manage._clean_partial_backups(root)
    pending = _pending(root)
    committed = {entry["name"] for entry in pending if entry["valid"]}
    for name in sorted(committed):
        _publish_backup(root, name)
    _clean_staged(root, committed)
    for entry in pending:
        if not entry["valid"]:
            _pending_done(root, entry["name"])  # nothing a removal wrote: never acted on
            continue
        installed = _still_installed(root, entry["liveId"])
        _, _, _, complete = _finish(root, entry, delete_files=not installed)
        if complete:
            _pending_done(root, entry["name"])
            finished.append(entry["liveId"])
            _say(log, FINISHED)
    return finished


# ---------------------------------------------------------------- command line

def _print_review(review):
    summary = review["summary"]
    print(f"MV {summary['liveId']}: {summary['title']}")
    if summary["kind"] == "cleanup":
        print("  Removed before. Finishing deletes the files below and moves its MV files into its backup.")
    print(f"  Found by: {summary['source']}" + (f" ({summary['packFile']})" if summary["packFile"] else ""))
    keys = summary.get("rowKeys") or {}
    for label, tables in summary["rows"].items():
        print(f"  {label}: " + ", ".join(f"{table} {count}" for table, count in tables.items()))
        for table in tables:
            listed = (keys.get(label) or {}).get(table) or []
            if listed:
                print(f"    {table}: " + ", ".join(listed[:8]) + (f", … (+{len(listed) - 8})" if len(listed) > 8 else ""))
    for entry in summary["files"]:
        print(f"  file: {entry['path']}")
    for pack in summary["packs"]["move"]:
        print(f"  moved to the backup: static/{pack}")
    for pack in summary["packs"]["kept"]:
        print(f"  kept, another MV uses it: static/{pack}")
    for pack in summary["packs"].get("unclaimed", ()):
        print(f"  left alone, no installed MV claims it: static/{pack}")
    for item in summary["kept"]:
        print(f"  kept: {item}")
    for table, count in summary["users"].items():
        print(f"  player rows: {table} {count}")
    for change in summary["costumes"]:
        print(f"  costume {change['from']} -> {change['to']} in {change['table']} ({change['count']})")
    for reason in review["blocked"]:
        print(f"  BLOCKED: {reason}")


def _ask(prompt):
    """An answer typed at the prompt; a closed input or Ctrl+C is an empty answer, which cancels."""
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


_KINDS = {"incomplete": "  (incomplete install)", "cleanup": "  (removed; its files are not all cleaned up yet)"}


def _done(result):
    print("Finished the clean-up." if result.get("cleanup") else "Removed. Backup: " + str(result["backup"]))
    for warning in result["warnings"]:
        print(f"Warning: {warning}")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            # A console that cannot show a character (a Japanese Windows code page) shows "?" instead of stopping.
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    parser = argparse.ArgumentParser(description="Remove an MV installed from an MV file (.sifasmv).")
    parser.add_argument("--root", default=".", help="Elichika folder (default: current folder)")
    parser.add_argument("--list", action="store_true", help="list installed MVs")
    parser.add_argument("--review", type=int, metavar="LIVE_ID", help="show what removing an MV changes")
    parser.add_argument("--remove", type=int, metavar="LIVE_ID", help="remove an MV (needs --token from --review)")
    parser.add_argument("--token", help="review token printed by --review")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.list:
            songs = list_installed(root)
            if args.json:
                print(json.dumps(songs, ensure_ascii=False))
            for song in [] if args.json else songs:
                print(f"{song['liveId']}  {song['title']}" + _KINDS.get(song["kind"], ""))
            return 0
        if args.review is not None:
            review = plan(root, args.review)
            if args.json:
                print(json.dumps(review, ensure_ascii=False))
            else:
                _print_review(review)
                print(f"  token: {review['review_token']}")
            return 0
        if args.remove is not None:
            if not args.token:
                parser.error("--remove needs --token from --review")
            # With --json, progress goes to stderr so stdout holds only the result.
            log = (lambda message: print(message, file=sys.stderr)) if args.json else print
            result = remove(root, args.remove, review_token=args.token, log=log)
            if args.json:
                print(json.dumps(result, ensure_ascii=False))
                for warning in result["warnings"]:
                    print(f"Warning: {warning}")
            else:
                _done(result)
            return 0
        songs = list_installed(root)
        if not songs:
            print("No MV installed from an MV file was found.")
            return 0
        for index, song in enumerate(songs, 1):
            print(f"{index}) {song['liveId']}  {song['title']}" + _KINDS.get(song["kind"], ""))
        choice = _ask("Number of the MV to remove (Enter to cancel): ")
        if not choice.isdigit() or not 1 <= int(choice) <= len(songs):
            print("Cancelled.")
            return 0
        live_id = songs[int(choice) - 1]["liveId"]
        review = plan(root, live_id)
        _print_review(review)
        if review["blocked"]:
            return 1
        cleanup = review["summary"]["kind"] == "cleanup"
        prompt = (f"Type {live_id} to delete the files this removed MV left (Enter to cancel): " if cleanup else
                  f"A backup is made first. Type {live_id} to remove this MV (Enter to cancel): ")
        if _ask(prompt) != str(live_id):
            print("Cancelled.")
            return 0
        result = remove(root, live_id, review_token=review["review_token"])
        _done(result)
        if not cleanup:
            print("Start the server again to use the change.")
        return 0
    except KeyboardInterrupt:
        # Ctrl+C: an unfinished removal was rolled back; one that had committed finishes its clean-up later.
        print("\nStopped. If the MV was already removed, its files are cleaned up the next time you remove or "
              "install an MV.", file=sys.stderr)
        return 130
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
