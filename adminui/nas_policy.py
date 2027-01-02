"""Limits used only by the optional NAS tools image."""
from pathlib import Path
import sqlite3
import stat


def check_folder(folder, library, data):
    """Installer scan and drop folders are server-selected, never client paths."""
    candidate = Path(folder).absolute()
    if (candidate.resolve() != candidate or
            not any(candidate.is_relative_to(base) for base in (Path(library), Path(data) / "assets"))):
        raise PermissionError("Invalid add-on directory")
    return folder


def regular_addon(path):
    try:
        info = Path(path).lstat()
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    except OSError:
        return False


def restrict_sql(connection):
    """The advanced importer can edit game tables but must not open other files."""
    blocked = {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA,
               sqlite3.SQLITE_CREATE_VTABLE, sqlite3.SQLITE_DROP_VTABLE}

    def authorize(action, arg1, arg2, _db, _trigger):
        if action in blocked or (action == sqlite3.SQLITE_FUNCTION and
                                 (arg2 or "").lower() in {"load_extension", "readfile", "writefile"}):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    connection.set_authorizer(authorize)
