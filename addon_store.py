"""Install an add-on completely or not at all: one pack folder and one transaction for all installers.

The installers write to up to 20 databases and a few pack files. They used to commit one database after
the other, so an error in the middle left half an add-on behind, and the corrected ZIP was then refused
because its names were taken. Now every change waits for commit(). undo() takes everything back; the
admin page calls it after each add-on, and it runs at the end of the process.

SQLite cannot commit several files at once. So a database is locked for everybody else from its first use,
and a busy one is noticed while nothing is written. For a process that ends between two commits, or a disk
that is full by then, JOURNAL keeps what was to be written, and recover() writes the rest of it: every
installer calls that before it looks at the databases.
"""
import atexit
import base64
from contextlib import nullcontext
from contextvars import ContextVar
import glob
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3

from addon_zip import BUSY, UNFINISHED, AddonError
from sukusta_paths import configured_root, is_termux, library_path

# Packs that came with an .sql file. Its rows can look exactly like the game's, so Clear Pack Cache asks here.
IMPORTED_PACKS = "imported_packs.json"
WORK = "assets/package/.versions/"  # files on their way into the pack folder
JOURNAL = "unfinished_addon.json"  # there while an add-on is being committed

WAIT = 5.0  # seconds for somebody else who uses a database

_databases = {}  # path -> connection with the changes of this add-on
_new_files = []  # files this add-on brought


# Only the thread rebuilding an old receipt may use the private backup copies.
verification = ContextVar("addon_verification", default=None)
_recording = False
_INSERT = re.compile(r"INSERT (?:OR IGNORE )?INTO main\.(\w+)\s*\(", re.I)


def record_inserts():
    """Record only successful inserts by the normal live and card installers."""
    global _recording
    _recording = True


def alone():
    """Call this before an installer uses its work folder. The menus and the page share these folders and the databases, so
    only one of them installs at a time. The page holds this lock for its whole job; a menu keeps it until it ends."""
    import database_maintenance as maintenance
    root = maintenance._canonical(".")
    holder = maintenance._held.get(root)
    if holder and holder[0] == maintenance._owner():
        return
    try:
        maintenance._acquire(root)
    except maintenance.BusyError:
        from costume_prepare import language
        from unity_platforms import text
        print(text("busy", language()))
        raise SystemExit(1) from None


def pack_folder():
    """The folder where the server looks for packs first, with a slash at its end.

    Termux and the apps: the pack folder of the server (cdn_cache_dir of config.json, or its default). The
    server serves /static/<name> from there directly, without the slow scan of the large shared folder.
    A PC without a library of its own: static/ next to the server, easy to find and to manage.
    """
    if not is_termux() and configured_root() is None:
        return "static/"
    return _configured() or library_path("packs") + "/"  # empty or missing: the default, as in the server


def _configured():
    """cdn_cache_dir of config.json with a slash at its end, or "" when it is empty."""
    try:
        with open("config.json", encoding="utf-8") as source:
            value = json.load(source).get("cdn_cache_dir", "")
    except Exception:
        return ""
    if not isinstance(value, str) or not value.strip():
        return ""
    return os.path.join(os.path.expanduser(value), "")


def pack_folders():
    """Where the server finds an installed pack: pack_folder(), the folder that other installers and the server itself use on
    a PC with a cdn_cache_dir, and static/ with the files of earlier installers."""
    return list(dict.fromkeys(filter(None, (pack_folder(), _configured(), "static/", "static/assets/"))))


def files_below(folder, folders=None):
    """The path of every file the server finds there: it follows links and visits each real folder once. The folders it
    looked into are added to `folders`."""
    seen = set()
    for parent, below, names in os.walk(folder, followlinks=True):
        real = os.path.realpath(parent)
        if real in seen:
            below.clear()
            continue
        seen.add(real)
        if folders is not None:
            folders.append(parent)
        for name in names:
            path = os.path.join(parent, name)
            if os.path.isfile(path):
                yield path


_index = None, {}, {}  # the folder, {name: path} of its files, and {folder: when it changed} of those it looked into


def _changed(folder):
    try:
        return os.stat(folder).st_mtime_ns
    except OSError:
        return None


def find_pack(name):
    """The stored file of a pack where the server finds it, or None. It looks into the pack folder, then at the files in
    the folders below it, which some people sort, and at last where earlier installers wrote."""
    global _index
    folders = pack_folders()
    if os.path.isfile(folders[0] + name):
        return folders[0] + name
    root = os.path.abspath(_configured() or pack_folder())  # the folder that the server searches
    if _index[0] != root or any(_changed(folder) != state for folder, state in _index[2].items()):
        looked = []
        files = {os.path.basename(path): path for path in files_below(root, looked)}
        _index = root, files, {folder: _changed(folder) for folder in looked}
    if os.path.isfile(_index[1].get(name, "")):
        return _index[1][name]
    return next((folder + name for folder in (*folders[1:], "encrypted_data/files/files/pkg0/") if os.path.isfile(folder + name)), None)


def imported_packs():
    """The names in IMPORTED_PACKS. Raises OSError or ValueError when the file is there but cannot be read."""
    try:
        with open(IMPORTED_PACKS, encoding="utf-8") as source:
            names = json.load(source)
    except FileNotFoundError:
        return set()
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError(IMPORTED_PACKS)
    return set(names)


def remember_packs(names):
    names = sorted(imported_packs() | set(names))
    with open(IMPORTED_PACKS + ".tmp", "w", encoding="utf-8") as out:
        json.dump(names, out)
    os.replace(IMPORTED_PACKS + ".tmp", IMPORTED_PACKS)


class _Cursor(sqlite3.Cursor):
    def execute(self, sql, values=()):
        before = self.connection.total_changes
        result = super().execute(sql, values)
        if self.connection.total_changes != before:
            self.connection.written.append((sql, values))
            if (_recording or self.connection.verifying) and (match := _INSERT.match(sql.lstrip())):
                if self.rowcount != 1:
                    raise ValueError("Expected a single add-on row.")
                self.connection.added.setdefault(match[1], []).append(self.lastrowid)
        return result

    def executemany(self, sql, rows):
        for values in rows:
            self.execute(sql, values)
        return self


class _Database(sqlite3.Connection):
    """A connection that knows the statements that changed something."""

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.written = []
        self.added = {}
        self.verifying = False

    def cursor(self, factory=_Cursor):
        return super().cursor(factory)

    def execute(self, sql, values=()):  # Python's own does not ask cursor()
        return self.cursor().execute(sql, values)

    def executemany(self, sql, rows):
        return self.cursor().executemany(sql, rows)

    def executescript(self, script):
        raise NotImplementedError("One statement at a time, so that recover() can write it again")


def _allow_write():
    if verification.get() is not None:
        raise RuntimeError("Installation history verification cannot write to the server.")


def database(path):
    """``with database(path) as conn:`` in place of sqlite3.connect: the changes wait for commit()."""
    _allow_write()
    if path not in _databases:
        if not os.path.isfile(path):  # sqlite3 would create an empty one
            raise FileNotFoundError(path)
        connection = sqlite3.connect(path, timeout=WAIT, check_same_thread=False, factory=_Database)
        try:
            # A commit fails while somebody reads the database, so nobody else may from now on.
            sqlite3.Connection.execute(connection, "BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            connection.close()
            raise AddonError(BUSY) if "locked" in str(error) else error
        _databases[path] = connection
    return nullcontext(_databases[path])


def store_file(target, data=None, source=None):
    """Write a file of the add-on (its bytes, or a file to move); never half of it, and undo() removes it again."""
    _allow_write()
    folder = os.path.dirname(target)
    os.makedirs(folder, exist_ok=True)
    temporary = os.path.join(folder, ".tmp-" + secrets.token_hex(8))
    try:
        if source is None:
            with open(temporary, "wb") as out:
                out.write(data)
        else:
            shutil.move(source, temporary)
        if _recording and os.path.lexists(target):
            if os.path.islink(target) or digest(target) != digest(temporary):
                raise ValueError("An existing add-on file would be overwritten.")
            return
        if not os.path.exists(target):
            _new_files.append(target)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def store_pack(name, data=None, source=None):
    """Put a finished pack into the pack folder."""
    store_file(pack_folder() + name, data, source)


def _strict(written):
    """Whether these statements cannot be written twice: every table of the game has a primary key."""
    return any(sql.lstrip()[:12].upper() == "INSERT INTO " for sql, _ in written)


def commit_addon(path, kind, title, item_id, gacha=None):
    """Include a new receipt in the same rollback set as the new packs."""
    _allow_write()
    from adminui.tools.addon_remove import receipt
    source = digest(path)
    target, content = receipt(kind, title, item_id, source, _databases, _new_files, gacha)
    store_file(target, content)
    commit(source)


def commit_removal(token):
    """Replay from a verified receipt, never from deletion SQL stored on disk."""
    _allow_write()
    with open(JOURNAL + ".tmp", "w", encoding="utf-8") as out:
        json.dump({"removing": token}, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(JOURNAL + ".tmp", JOURNAL)
    for connection in _databases.values():
        if connection.written:
            connection.commit()


def commit(source=""):
    """The add-on is complete: keep everything. `source` is the SHA-256 of its ZIP, for recover()."""
    _allow_write()
    written = {path: connection.written for path, connection in _databases.items() if connection.written}
    order, kept = sorted(written, key=lambda path: not _strict(written[path])), 0
    try:
        if len(order) > 1:
            _note(source, [(path, written[path]) for path in order])
        for path in order:
            _databases[path].commit()
            kept += 1
    except BaseException as error:
        if not kept:
            undo()
            _forget()
            raise
        _new_files.clear()
        undo()
        if not isinstance(error, Exception):
            raise
        try:
            recover()
        except Exception:
            raise AddonError(UNFINISHED, reason=f"{type(error).__name__}: {error}") from error
        return
    _new_files.clear()
    undo()  # nothing is left to take back; closes the databases
    _forget()


def _note(source, databases):
    def plain(value):
        return {"base64": base64.b64encode(value).decode()} if isinstance(value, (bytes, bytearray, memoryview)) else value
    noted = [(path, [(sql, {name: plain(value) for name, value in values.items()} if isinstance(values, dict) else [plain(value) for value in values])
                     for sql, values in written]) for path, written in databases]
    with open(JOURNAL + ".tmp", "w", encoding="utf-8") as out:
        json.dump({"source": source, "files": _new_files, "databases": noted}, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(JOURNAL + ".tmp", JOURNAL)


def _forget():
    for name in (JOURNAL, JOURNAL + ".tmp"):
        if os.path.exists(name):
            os.remove(name)


def recover():
    """Finish an add-on whose installation ended between two databases. Returns the SHA-256 of its ZIP, "" when that is
    not known, or None when there was nothing to finish."""
    try:
        with open(JOURNAL, encoding="utf-8") as noted:
            noted = json.load(noted, object_hook=lambda item: base64.b64decode(item["base64"]) if item.keys() == {"base64"} else item)
    except FileNotFoundError:
        return None
    except ValueError:
        _forget()
        return None
    undo()
    if "removing" in noted:
        from adminui.tools.addon_remove import resume
        resume(noted["removing"])
        return "remove:" + noted["removing"]
    try:
        missing = []
        for path, written in noted["databases"]:
            with database(path) as connection:
                try:
                    for statement in written:
                        connection.execute(*statement)
                    missing.append(path)
                except sqlite3.IntegrityError:
                    connection.rollback()  # its rows are there
        first, written = noted["databases"][0]
        kept = not (_strict(written) and first in missing)
        if kept:
            for path in missing:
                _databases[path].commit()
    except sqlite3.OperationalError as error:
        if not str(error).startswith(("no such", "table ")):
            raise
        kept = True  # another version of the game's data, for which these statements are wrong
    finally:
        undo()
    if not kept:
        # The first database has nothing of it, and so the others: that was the end of the process, or a backup was restored.
        used = _packs({os.path.basename(path) for path in noted["files"]})
        for path in noted["files"]:
            if os.path.basename(path) not in used and os.path.isfile(path):
                os.remove(path)
    _forget()
    return noted["source"] if kept else None


def digest(path):
    found = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            found.update(block)
    return found.hexdigest()


def resumed(path):
    """Call this before an add-on is looked at. True when it is the one whose installation was interrupted: it is
    finished now, and its names are taken."""
    source = recover()
    if source is None:
        return False
    print("The installation of an add-on that was interrupted is finished now.")
    return source == digest(path)


def _packs(names):
    """Those of the names that are packs of the game or of an add-on."""
    found, marks = set(), ",".join("?" * len(names))
    for catalog in glob.glob("assets/db/*/asset_?_*.db"):
        connection = sqlite3.connect(catalog)
        try:
            found.update(name for name, in connection.execute(f"SELECT pack_name FROM m_asset_pack WHERE pack_name IN ({marks})", sorted(names)))
        finally:
            connection.close()
    return found


def undo():
    """Take back what was not committed. Does nothing after commit()."""
    global _recording
    _recording = False
    while _databases:
        _, connection = _databases.popitem()
        connection.close()  # without a commit SQLite rolls back
    while _new_files:
        try:
            os.remove(_new_files.pop())
        except OSError:
            pass  # not written yet


atexit.register(undo)
