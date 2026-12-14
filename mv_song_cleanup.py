"""Optional cleanup after verified MV updates. Only the stopped-server installer calls this."""

from hashlib import file_digest
from pathlib import Path
import os
import json

from database_maintenance import guard
import mv_song_catalog_delta as delta
import mv_song_ledger as ledger
import mv_song_remove as remove
import mv_studio_manage as studio
import sifac_stage_links


def _retired(db, live, current):
    """A managed pack of a real earlier install, with unambiguous ownership and a recorded hash."""
    # entries() normally tolerates malformed history so removal can show a plan.
    # A destructive cleanup needs every file list, including those of other songs.
    for state, raw in db.execute(f"SELECT state,files FROM {ledger.INSTALLS}"):
        if state not in ledger.STATES or not isinstance(raw, str) or len(raw) > ledger.MAX_JSON:
            return {}
        try:
            files = json.loads(raw)
            if ledger._files(files) != raw or (state != "predecessor" and not files):
                return {}
        except (ValueError, TypeError, RecursionError):
            return {}
    protected, retired = set(), {}
    for entry in ledger.entries(db):
        files = entry["files"]
        if entry["state"] != "predecessor" or entry["live_id"] != live:
            protected.update(files)
            continue
        if not files or entry["target"] != "standalone":
            protected.update(files)
            continue
        claims = ledger.read_claims(entry)
        snapshot = ledger.decode(entry["catalog"], entry["digest"])
        if claims is None or not snapshot:
            protected.update(files)
            continue
        names = delta.validate_delta(snapshot, live_id=live)["packNames"]
        for name in names:
            key = "static/" + name
            if key not in files or not studio._PACK_NAME.fullmatch(name):
                continue
            if any(
                (name,) in keys
                for kind in claims.values()
                for (_, table), keys in kind.items()
                if table == "m_asset_pack"
            ):
                protected.add(key)
            if retired.setdefault(key, files[key]) != files[key]:
                protected.add(key)
    active = db.execute(
        f"SELECT digest FROM {ledger.INSTALLS} WHERE live_id=? AND state='installed'", (live,)
    ).fetchall()
    if len(active) != 1 or active[0][0] != current or delta._installed_digest(db, live) != current:
        return {}
    return {Path(k).name: v for k, v in retired.items() if k not in protected}


def _held_by_backup(root, names):
    """A DB-only backup may still need the runtime's assets. Leave them alone if uncertain."""
    protected = set()
    for base in {studio._backup_root(root), root / "backup_db"}:
        if base.resolve() != base.absolute() or (base.exists() and not base.is_dir()):
            return names
        if not base.is_dir():
            continue
        for folder in base.iterdir():
            if folder.is_symlink() or (folder / studio._MANIFEST).is_symlink():
                return names
            if not folder.is_dir():
                return names
            recorded = studio._manifest_packs(folder)
            if recorded is None:
                # This includes compressed, partial and legacy database backups.
                return names
            protected.update(recorded & names)
    return protected


def _same_file(path, identity):
    if path.resolve() != path or not path.is_file():
        return False
    with path.open("rb") as reader:
        st = os.fstat(reader.fileno())
        return (
            st.st_nlink == 1
            and st.st_size == identity[0]
            and file_digest(reader, "sha256").hexdigest() == identity[1]
        )


def prune(root, live, current):
    """Drop only verified old static packs. Do not touch charts, the stage library, user data or history."""
    root = Path(root).resolve(strict=True)
    with guard(root):
        remove._require_server_stopped()
        sifac_stage_links.require_own_stage(root, live)
        gl = root / "assets/db/gl"
        paths = studio._paths(gl, "gl", True)
        if any(path.resolve() != path or path.stat().st_nlink != 1 for path in paths.values()):
            return 0
        if set(gl.glob("asset_*.db")) != {paths[k] for k in studio._asset_schemas("gl")}:
            return 0
        jp = gl.with_name("jp")
        if jp.exists() or jp.is_symlink():
            assets = {jp / (key + ".db") for key in studio._asset_schemas("jp")}
            if (
                jp.resolve() != jp
                or set(jp.glob("asset_*.db")) != assets
                or any(not path.is_file() or path.is_symlink() for path in assets)
            ):
                return 0
        with studio._write_master(root, "gl", catalogs=True) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            retired = _retired(db, live, current)
            if not retired:
                return 0
            names = set(retired)
            names -= _held_by_backup(root, names)
            names -= studio._packs_named_region(root, "jp", names)
            names = {name for name in names if _same_file(root / "static" / name, retired[name])}
            # Remove MV and the stage switch both keep referenced packs. Here only
            # the immutable pack declaration may remain. Never delete a binding.
            for schema in studio._asset_schemas("gl"):
                if not names:
                    return 0
                if db.execute(
                    f"SELECT 1 FROM {schema}.sqlite_master WHERE type='trigger' AND tbl_name='m_asset_pack'"
                ).fetchone():
                    return 0
                columns = studio._pack_columns(db, schema)
                if "pack_name" in studio._columns(db, schema, "pack_category"):
                    columns.append(("pack_category", "pack_name"))
                for table, column in columns:
                    if not names:
                        return 0
                    fields = studio._marks(names)
                    query = (
                        f"SELECT DISTINCT {studio._quote(column)} FROM {schema}.{studio._quote(table)} "
                        f"WHERE {studio._quote(column)} IN ({fields})"
                    )
                    names.difference_update(r[0] for r in db.execute(query, tuple(names)))
                if names:
                    names.difference_update(
                        r[0]
                        for r in db.execute(
                            f"SELECT pack_name FROM {schema}.m_asset_pack WHERE auto_delete IS NOT 0 "
                            f"AND pack_name IN ({studio._marks(names)})",
                            tuple(names),
                        )
                    )
            for schema in studio._asset_schemas("gl"):
                db.executemany(
                    f"DELETE FROM {schema}.m_asset_pack WHERE pack_name=? AND auto_delete=0",
                    [(name,) for name in names],
                )
        # Files go last. An interruption leaves surplus bytes, never a live reference to a deleted file.
        total = 0
        for name in names - studio._packs_named(root, names):
            path = root / "static" / name
            if _same_file(path, retired[name]):
                path.unlink()
                total += retired[name][0]
        return total
