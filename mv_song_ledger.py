"""Install records of MV packs, kept in masterdata so Remove MV can undo an install exactly.

Each install of a .sifasmv pack writes one row per catalog version it knows about:
``installed`` for the catalog now in the game, ``predecessor`` for the earlier versions the
pack can update from, and ``pending`` while its files are being published (an install that
stopped before its catalog transaction committed stays ``pending``). A row keeps the exact
catalog bytes (zlib) and the files the install published with their sizes and SHA-256, so
removal never has to guess which rows and files a pack song owns.

A row also keeps the install's ``claims``: the catalog rows the install found already in the game
and did not add itself. ``foreign`` rows were there before any recorded pack (original game data,
or an MV Studio song); ``unverified`` rows may have come from an MV file installed before install
records existed. Remove MV never deletes a foreign row, and deletes an unverified one only when it
looks like MV-file data.

The first pack install that changes an asset catalog's ``main`` package also records that
package's header, so removing the last pack song can restore the original header exactly.

Standard library only; the caller holds ``database_maintenance.guard`` and the server is
stopped while anything here writes.
"""

from contextlib import closing
from hashlib import sha1, sha256
import json
from pathlib import Path
import re
import sqlite3
import time
import zlib


INSTALLS = "_elichika_mv_song_pack_install"
ORIGINS = "_elichika_mv_song_pack_main_origin"
STATES = ("pending", "installed", "predecessor")
CLAIMS = ("foreign", "unverified")
MAX_JSON = 2 << 20
_MASTER = "masterdata.db"
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_ROLLBACK_JOURNALS = {"delete", "truncate", "persist"}
_FIELDS = ("state", "pack_sha256", "pack_file", "pack_name", "target", "revision", "catalog", "files", "claims")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _schema(schema):
    _require(isinstance(schema, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", schema),
             "Invalid SQLite schema name.")
    return schema


def _exists(connection, schema, table):
    return connection.execute(f"SELECT 1 FROM {_schema(schema)}.sqlite_schema WHERE type='table' AND name=?",
                              (table,)).fetchone() is not None


def ensure_tables(connection, schema="main"):
    """Create the record tables when missing (a no-op that writes nothing when they exist)."""
    schema = _schema(schema)
    if not _exists(connection, schema, INSTALLS):
        connection.execute(
            f"CREATE TABLE {schema}.{INSTALLS} (live_id INTEGER NOT NULL, digest TEXT NOT NULL, "
            "state TEXT NOT NULL, pack_sha256 TEXT, pack_file TEXT, pack_name TEXT, target TEXT, revision INTEGER, "
            "catalog BLOB NOT NULL, files TEXT NOT NULL, claims TEXT, recorded_at INTEGER NOT NULL, "
            "PRIMARY KEY (live_id, digest))")
    if not _exists(connection, schema, ORIGINS):
        connection.execute(f"CREATE TABLE {schema}.{ORIGINS} (catalog TEXT PRIMARY KEY, version TEXT NOT NULL, "
                           "pack_num INTEGER NOT NULL, listing TEXT NOT NULL)")


def encode(raw):
    _require(isinstance(raw, (bytes, bytearray)) and 0 < len(raw) <= MAX_JSON, "Invalid MV catalog bytes.")
    return zlib.compress(bytes(raw), 9)


def decode(blob, digest):
    """The catalog a row keeps, or None when it is damaged or does not match its digest."""
    if not isinstance(blob, bytes) or not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        return None
    try:
        inflater = zlib.decompressobj()
        raw = inflater.decompress(blob, MAX_JSON + 1)
        if len(raw) > MAX_JSON or inflater.unconsumed_tail or not inflater.eof:
            return None
        if sha256(raw).hexdigest() != digest:
            return None
        value = json.loads(raw.decode("utf-8"))
    except (zlib.error, UnicodeError, ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _files(files):
    _require(isinstance(files, dict) and all(
        isinstance(path, str) and path and not path.startswith("/") and ".." not in Path(path).parts
        and isinstance(entry, (list, tuple)) and len(entry) == 2 and type(entry[0]) is int and entry[0] >= 0
        and isinstance(entry[1], str) and _SHA256.fullmatch(entry[1]) for path, entry in files.items()),
        "Invalid MV install file list.")
    return json.dumps({path: list(entry) for path, entry in sorted(files.items())}, separators=(",", ":"))


def _key(value):
    return isinstance(value, list) and 0 < len(value) <= 8 and all(
        type(item) is int or isinstance(item, str) and len(item) <= 400 for item in value)


def _claims(claims):
    """The canonical JSON of an install's claims, or None when it found nothing already present."""
    if claims is None:
        return None
    _require(isinstance(claims, dict) and set(claims) <= set(CLAIMS) and all(
        isinstance(catalogs, dict) and all(
            isinstance(filename, str) and len(filename) <= 64 and isinstance(tables, dict) and all(
                isinstance(table, str) and len(table) <= 64 and isinstance(keys, list) and all(map(_key, keys))
                for table, keys in tables.items())
            for filename, tables in catalogs.items())
        for catalogs in claims.values()), "Invalid MV install record.")
    cleaned = {kind: {filename: {table: sorted(keys, key=json.dumps) for table, keys in sorted(tables.items()) if keys}
                      for filename, tables in sorted(catalogs.items())}
               for kind, catalogs in sorted(claims.items())}
    cleaned = {kind: {filename: tables for filename, tables in catalogs.items() if tables}
               for kind, catalogs in cleaned.items()}
    cleaned = {kind: catalogs for kind, catalogs in cleaned.items() if catalogs}
    return json.dumps(cleaned, sort_keys=True, separators=(",", ":")) if cleaned else None


def read_claims(entry):
    """{kind: {(filename, table): {key tuple}}} of a record's claims; damaged claims count as unverified."""
    text = entry.get("claims") if isinstance(entry, dict) else None
    if text is None:
        return {kind: {} for kind in CLAIMS}
    try:
        value = json.loads(_claims(json.loads(text)) or "{}")
    except (ValueError, TypeError):
        return None
    return {kind: {(filename, table): {tuple(key) for key in keys}
                   for filename, tables in value.get(kind, {}).items() for table, keys in tables.items()}
            for kind in CLAIMS}


def _values(live_id, digest, state, record, raw, claims=None):
    _require(type(live_id) is int and 0 < live_id < 2**31 and isinstance(digest, str) and _SHA256.fullmatch(digest)
             and state in STATES, "Invalid MV install record.")
    _require(isinstance(raw, (bytes, bytearray)) and sha256(raw).hexdigest() == digest,
             "The MV install record does not match its catalog.")
    pack = record.get("pack_sha256")
    _require(pack is None or isinstance(pack, str) and _SHA256.fullmatch(pack), "Invalid MV package digest.")
    texts = [record.get(key) for key in ("pack_file", "pack_name", "target")]
    _require(all(value is None or isinstance(value, str) and len(value) <= 400 for value in texts),
             "Invalid MV install record.")
    revision = record.get("revision")
    _require(revision is None or type(revision) is int, "Invalid MV install record.")
    return {"state": state, "pack_sha256": pack, "pack_file": texts[0], "pack_name": texts[1], "target": texts[2],
            "revision": revision, "catalog": encode(raw), "files": _files(record.get("files") or {}),
            "claims": _claims(claims)}


def _current(connection, schema, live_id, digest):
    row = connection.execute(f"SELECT {','.join(_FIELDS)} FROM {schema}.{INSTALLS} WHERE live_id=? AND digest=?",
                             (live_id, digest)).fetchone()
    return dict(zip(_FIELDS, row)) if row is not None else None


def _upsert(connection, schema, live_id, digest, values):
    current = _current(connection, schema, live_id, digest)
    if current is not None and _unchanged(current, values):
        return False
    names = ("live_id", "digest", *_FIELDS, "recorded_at")
    updates = ",".join(f"{name}=excluded.{name}" for name in (*_FIELDS, "recorded_at"))
    connection.execute(f"INSERT INTO {schema}.{INSTALLS} ({','.join(names)}) VALUES ({','.join('?' for _ in names)}) "
                       f"ON CONFLICT(live_id, digest) DO UPDATE SET {updates}",
                       (live_id, digest, *(values[key] for key in _FIELDS), int(time.time())))
    return True


def _unchanged(current, values):
    for key in _FIELDS:
        if key == "catalog":
            try:
                if zlib.decompress(current[key]) != zlib.decompress(values[key]):
                    return False
            except (zlib.error, TypeError):
                return False
        elif current[key] != values[key]:
            return False
    return True


def record_installed(connection, live_id, digest, record, schema="main", claims=None):
    """Inside the install transaction: the catalog now in the game, and the versions it replaces.

    ``claims`` names the catalog rows the install found already present and did not take over from
    an earlier recorded version of this song or from another recorded pack song (see read_claims).
    """
    _require(isinstance(record, dict), "Invalid MV install record.")
    schema = _schema(schema)
    ensure_tables(connection, schema)
    values = _values(live_id, digest, "installed", record, record.get("catalog"), claims)
    connection.execute(f"UPDATE {schema}.{INSTALLS} SET state='predecessor' WHERE live_id=? AND digest<>? "
                       "AND state='installed'", (live_id, digest))
    _upsert(connection, schema, live_id, digest, values)
    predecessors = record.get("predecessors") or {}
    _require(isinstance(predecessors, dict), "Invalid MV install record.")
    for old, raw in sorted(predecessors.items()):
        _require(isinstance(old, str) and old != digest, "Invalid previous MV catalog digest.")
        if _current(connection, schema, live_id, old) is not None:
            continue
        values = _values(live_id, old, "predecessor", {"pack_sha256": record.get("pack_sha256"),
                                                       "pack_file": record.get("pack_file"),
                                                       "pack_name": record.get("pack_name"),
                                                       "target": record.get("target")}, raw)
        _upsert(connection, schema, live_id, old, values)


def _write(root, action):
    path = Path(root).resolve(strict=True) / "assets/db/gl" / _MASTER
    if not path.is_file():
        return False
    _require(not path.is_symlink() and path.resolve() == path and path.stat().st_nlink == 1,
             "The GL masterdata is linked or invalid.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=15)) as connection:
        mode, = connection.execute("PRAGMA main.journal_mode").fetchone()
        _require(mode in _ROLLBACK_JOURNALS, f"Rollback journal required for {_MASTER}; close the server first.")
        connection.execute("PRAGMA main.synchronous=FULL")
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("BEGIN IMMEDIATE")
        try:
            changed = action(connection)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    return changed


def record_pending(root, live_id, digest, record, *, attempt=None):
    """Before an install publishes its files: remember them, so an interrupted install can be removed.

    Nothing is written when the GL masterdata is absent (a test runtime without a catalog) or when
    this exact catalog is already installed (a reinstall leaves the database byte for byte unchanged).
    """
    _require(isinstance(record, dict), "Invalid MV install record.")
    values = _values(live_id, digest, "pending", record, record.get("catalog"))

    def action(connection):
        current = None
        if _exists(connection, "main", INSTALLS):
            current = _current(connection, "main", live_id, digest)
            if current is not None and current["state"] == "installed":
                return False
        if attempt is not None:
            attempt["new"] = current is None
        ensure_tables(connection)
        return _upsert(connection, "main", live_id, digest, values)

    return _write(root, action)


def cancel_new_attempt(root, live_id, digest, pack_hash, before, undo_files):
    """Only undo a still-pending attempt. A successful COMMIT always wins, even after an I/O error."""
    from mv_song_catalog_delta import _installed_digest

    def action(connection):
        current = _current(connection, "main", live_id, digest)
        if (not current or current["state"] != "pending" or current["pack_sha256"] != pack_hash
                or before == digest or _installed_digest(connection, live_id) != before):
            return False
        if not undo_files():
            return False
        connection.execute(f"DELETE FROM {INSTALLS} WHERE live_id=? AND digest=? AND state='pending'",
                           (live_id, digest))
        return True

    return _write(root, action)


def listing(rows):
    """The identity of a package's mappings, as MV Studio computes its package versions."""
    text = "".join(f"{name}\0{size}\n" for name, size in sorted((row[0], row[1]) for row in rows))
    return sha1(text.encode()).hexdigest()


def capture_main_origin(connection, asset_schema, catalog, schema="main"):
    """Remember an asset catalog's ``main`` header before the first pack song changes it."""
    schema, asset_schema = _schema(schema), _schema(asset_schema)
    ensure_tables(connection, schema)
    if connection.execute(f"SELECT 1 FROM {schema}.{ORIGINS} WHERE catalog=?", (catalog,)).fetchone():
        return False
    header = connection.execute(f"SELECT version, pack_num FROM {asset_schema}.m_asset_package "
                                "WHERE package_key='main'").fetchone()
    if header is None:
        return False
    rows = connection.execute(f"SELECT pack_name, file_size FROM {asset_schema}.m_asset_package_mapping "
                              "WHERE package_key='main'").fetchall()
    connection.execute(f"INSERT INTO {schema}.{ORIGINS} (catalog, version, pack_num, listing) VALUES (?,?,?,?)",
                       (catalog, header[0], header[1], listing(rows)))
    return True


_SONGS_TABLE = "_elichika_mv_studio_song"  # MV Studio's song table; pack installs add their songs to it


def capture_songs_table(connection, schema="main"):
    """Before the first pack song: remember that MV Studio's song table already existed, so removing the
    last pack song keeps it (MV Studio leaves it empty after removing its own last song)."""
    schema = _schema(schema)
    if not _exists(connection, schema, _SONGS_TABLE):
        return False
    if _exists(connection, schema, INSTALLS) and connection.execute(
            f"SELECT 1 FROM {schema}.{INSTALLS} WHERE state='installed' LIMIT 1").fetchone():
        return False
    ensure_tables(connection, schema)
    connection.execute(f"INSERT OR IGNORE INTO {schema}.{ORIGINS} (catalog, version, pack_num, listing) "
                       "VALUES (?, 'existed', 0, '')", (_SONGS_TABLE,))
    return True


def songs_table_existed(connection, schema="main"):
    """Whether MV Studio's song table existed before the first pack song (see capture_songs_table)."""
    return _SONGS_TABLE in origins(connection, schema)


def origins(connection, schema="main"):
    if not _exists(connection, schema, ORIGINS):
        return {}
    return {row[0]: {"version": row[1], "pack_num": row[2], "listing": row[3]} for row in connection.execute(
        f"SELECT catalog, version, pack_num, listing FROM {_schema(schema)}.{ORIGINS}")}


def entries(connection, live_id=None, schema="main"):
    """Every recorded catalog (newest revision first), without decoding the catalogs."""
    schema = _schema(schema)
    if not _exists(connection, schema, INSTALLS):
        return []
    query = (f"SELECT live_id, digest, {','.join(_FIELDS)}, recorded_at FROM {schema}.{INSTALLS}"
             + (" WHERE live_id=?" if live_id is not None else "")
             + " ORDER BY live_id, CASE state WHEN 'installed' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, "
               "revision IS NULL, revision DESC, recorded_at DESC, digest")
    result = []
    for row in connection.execute(query, (live_id,) if live_id is not None else ()):
        entry = dict(zip(("live_id", "digest", *_FIELDS, "recorded_at"), row))
        try:
            files = json.loads(entry["files"]) if isinstance(entry["files"], str) else {}
        except ValueError:
            files = {}
        entry["files"] = {path: value for path, value in files.items() if isinstance(path, str)
                          and isinstance(value, list) and len(value) == 2} if isinstance(files, dict) else {}
        result.append(entry)
    return result
