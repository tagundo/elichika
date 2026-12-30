"""Rebuild a missing clone receipt from a pre-clone backup, never from an ID alone."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory, NamedTemporaryFile

from adminui import i18n
from adminui.tools import addon_remove
import addon_store
from database_maintenance import guard

NAME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}_mv-studio-reuse-([1-9][0-9]{0,9})(?:-[0-9]+)?")
INVALID = "Select the original clone ZIP and its pre-installation backup. Nothing was recovered."
MISMATCH = "The backup, ZIP and installed copy do not match. No installation record was added."
EXISTS = "This song already has an installation record."
STOPPED = "Record recovery cancelled."
DONE = "Recovered the installation record. You can now review the copy in Remove a card or live add-on."


def _require(condition, error=MISMATCH):
    if not condition:
        raise ValueError(error)


def _regular(path):
    return not path.is_symlink() and path.is_file()


def _snapshot(root, name):
    import mv_studio_manage as catalogs

    match = isinstance(name, str) and NAME.fullmatch(name)
    _require(match, INVALID)
    folder = catalogs._backup_root(root) / name
    manifest = folder / catalogs._MANIFEST
    _require(not folder.is_symlink() and _regular(manifest) and manifest.stat().st_size <= 4 << 20, INVALID)
    doc = json.loads(manifest.read_bytes())
    _require(isinstance(doc, dict) and doc.get("format") == 1 and doc.get("region") in ("gl", "jp"), INVALID)
    return folder, doc["region"], int(match[1])


def _permitted(region):
    from adminui.tools.registry import own_region
    return own_region() in (None, region)


def options(params=None):
    from adminui.tools import installers
    import mv_studio_manage as catalogs

    if (params or {}).get("snapshot"):
        return installers.options_for("live")(params)
    root = Path.cwd()
    choices = []
    for path in sorted(catalogs._backup_root(root).glob("*_mv-studio-reuse-*"), reverse=True):
        try:
            _, region, live = _snapshot(root, path.name)
        except (OSError, ValueError, RecursionError):
            continue
        if _permitted(region):
            choices.append({"label": f"{region.upper()} · {live} · {path.name}", "value": path.name})
    return choices


def _copy_database(snapshot, current, destination):
    """Only read backup files. Write to a new private copy, never an attached backup."""
    import mv_studio_manage as catalogs

    zipped = Path(str(snapshot) + ".lz4")
    _require(_regular(current) and not snapshot.is_symlink() and not zipped.is_symlink())
    _require(_regular(snapshot) != _regular(zipped))
    limit = current.stat().st_size + (16 << 20)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if _regular(snapshot):
        stream = snapshot.open("rb")
    else:
        frame = catalogs._lz4_frame()
        _require(frame is not None, INVALID)
        stream = frame.open(zipped, "rb")
    with stream, destination.open("xb") as output:
        while block := stream.read(1 << 20):
            limit -= len(block)
            _require(limit >= 0)
            output.write(block)
    # Private copies must have the same schema as the running edition. A
    # backup with extra triggers must never be allowed to add receipt rows.
    def schema(path):
        with closing(catalogs._connect(path, "ro")) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            return [tuple(row) for row in db.execute(
                "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name")]
    _require(schema(destination) == schema(current))


def _check_absent(live):
    _require(not addon_remove.HISTORY.is_symlink() and not os.path.lexists(addon_store.JOURNAL))
    for path in addon_remove.HISTORY.glob("*.json"):
        record = addon_remove._read(path.stem)
        if record["kind"] in ("live", "clone"):
            _require(record["id"] != live, EXISTS)


def _replay(root, scratch, folder, region, live, original, base, cancelled):
    import live_addon_clone as clone
    import mv_studio_manage as catalogs

    archive = scratch / "source.zip"
    _require(_regular(original) and 0 < original.stat().st_size <= 512 << 20, INVALID)
    shutil.copyfile(original, archive)
    config = clone.read_reuse_config(archive, base_live_id=base)
    _require(config and config.get("region", region) == region and config.get("id_live", live) == live, INVALID)
    base_id = config["base_live_id"]
    streams = clone.load_reuse_payloads(archive, config)
    current = catalogs._regional_root(root, region)
    _require(current.resolve() == current and (folder / "assets/db" / region).resolve() == folder.resolve() / "assets/db" / region)
    for path in catalogs._paths(current, region, True).values():
        _require(not cancelled(), STOPPED)
        relative = path.relative_to(root)
        _copy_database(folder / relative, path, scratch / relative)

    with closing(catalogs._connect(current / "masterdata.db", "ro")) as read:
        target = read.execute("SELECT * FROM m_live WHERE live_id=?", (live,)).fetchone()
        baseline = read.execute("SELECT * FROM m_live WHERE live_id=?", (base_id,)).fetchone()
        installed = {row[0] for row in read.execute(
            "SELECT live_difficulty_id FROM m_live_difficulty WHERE live_id=?", (live,))}
    _require(target and baseline and installed and live != base_id)
    other = catalogs._regional_root(root, "jp" if region == "gl" else "gl") / "masterdata.db"
    if other.is_file():
        with closing(catalogs._connect(other, "ro")) as read:
            _require(not read.execute("SELECT 1 FROM m_live WHERE live_id=?", (live,)).fetchone())
            _require(not any(read.execute("SELECT 1 FROM m_live_difficulty WHERE live_difficulty_id=?", (i,)).fetchone()
                             for i in installed))

    with catalogs._write_master(scratch, region, catalogs=True) as db:
        source = db.execute("SELECT * FROM m_live WHERE live_id=?", (base_id,)).fetchone()
        _require(source == baseline)
        difficulties = db.execute("SELECT * FROM m_live_difficulty WHERE live_id=? ORDER BY live_difficulty_id",
                                  (base_id,)).fetchall()
        selected, ids = clone._choose_id(db, scratch, region, config.get("id_live"), difficulties)
        _require(selected == live and set(ids.values()) == installed)
        stages = catalogs._stages_dir(root)
        _require(stages.resolve() == stages)
        for old in ids:
            path = stages / f"{old}.json"
            _require(not path.is_symlink() and (not path.exists() or path.stat().st_size <= 32 << 20))
        charts = clone._chart_inputs(root, difficulties, streams["charts"])
        for old, new in ids.items():
            path = stages / f"{new}.json"
            _require(not path.is_symlink() and path.exists() == (charts[old] is not None))

        # Reuse only the random names. All bytes, mappings and hashes must
        # independently reproduce the installed rows, including each rowid.
        schemas = catalogs._asset_schemas(region)
        jacket = None
        if streams["thumbnail"] is not None:
            jacket = target["jacket_asset_path"]
            _require(isinstance(jacket, str) and re.fullmatch("[a-f0-9]{8}", jacket))
            for schema in schemas:
                for table in ("texture", "live_timeline"):
                    if catalogs._table_exists(db, schema, table):
                        _require(not db.execute(f"SELECT 1 FROM {schema}.{table} WHERE asset_path=?", (jacket,)).fetchone())

        def publish(data):
            digest = hashlib.sha256(data).hexdigest()
            directory = root / "static"
            _require(directory.resolve() == directory)
            files = [p for p in directory.glob(f"mvstudio_{digest[:16]}_*")
                     if re.fullmatch(r"mvstudio_[a-f0-9]{16}_[a-f0-9]{12}", p.name)
                     and _regular(p) and p.stat().st_size == len(data) and addon_store.digest(p) == digest]
            _require(len(files) == 1)
            name = files[0].name
            for schema in schemas:
                _require(not db.execute(f"SELECT 1 FROM {schema}.m_asset_pack WHERE pack_name=?", (name,)).fetchone())
            (scratch / "static").mkdir(exist_ok=True)
            with (scratch / "static" / name).open("xb") as out:
                out.write(data)
            return name, len(data)

        clone._write_clone(db, scratch, archive, region, config, source, difficulties, live, ids,
                           charts, streams, publish, [], lambda _: None, jacket_key=jacket)

    receipt, = (scratch / addon_remove.HISTORY).glob("*.json")
    record = json.loads(receipt.read_bytes())
    _require(_regular(original) and record["source"] == addon_store.digest(original))
    for relative, tables in record["databases"].items():
        _require(not cancelled(), STOPPED)
        with closing(sqlite3.connect((root / relative).as_uri() + "?mode=ro", uri=True)) as read:
            _require(addon_remove._check_rows(read, relative, tables, False))
    for stage, name, digest in record["files"]:
        path = (stages if stage else root / "static") / name
        _require(_regular(path) and addon_store.digest(path) == digest)
    return receipt


def publish(receipt, cancelled):
    import mv_studio_manage as catalogs

    dest = addon_remove._path(receipt.stem)
    dest.parent.mkdir(exist_ok=True)
    output = NamedTemporaryFile(dir=dest.parent, delete=False)
    temporary = Path(output.name)
    try:
        with output, receipt.open("rb") as inp:
            shutil.copyfileobj(inp, output)
            output.flush()
            os.fsync(output.fileno())
        _require(addon_store.digest(temporary) == receipt.stem and not dest.exists())
        _require(not cancelled(), STOPPED)
        os.replace(temporary, dest)
    finally:
        temporary.unlink(missing_ok=True)
    catalogs._fsync_dir(dest.parent)


def recover(job, params):
    from adminui.tools import installers

    root = Path.cwd()
    folder, region, live = _snapshot(root, params.get("snapshot"))
    _require(_permitted(region), INVALID)
    name = params.get("addon")
    # Add files sends a list even when the picker accepts just one ZIP.
    if isinstance(name, list) and len(name) == 1:
        name = name[0]
    _require(isinstance(name, str) and name.lower().endswith(".zip"), INVALID)
    source = installers._locate("live", name)
    _require(source, INVALID)
    _require(not job.should_stop(), STOPPED)
    with guard(root), TemporaryDirectory(prefix="live-receipt-") as work:
        _check_absent(live)
        receipt = _replay(root, Path(work).resolve(), folder, region, live, Path(source),
                          params.get("base_live_id"), job.should_stop)
        _check_absent(live)
        publish(receipt, job.should_stop)
    return region.upper(), live


def run(job, params):
    lang = getattr(job, "lang", None)
    try:
        region, live = recover(job, params)
    except (OSError, sqlite3.Error, ValueError, RuntimeError, RecursionError, EOFError) as exc:
        message = str(exc) if str(exc) in (INVALID, EXISTS, STOPPED) else MISMATCH
        if message == STOPPED:
            return i18n.tr(message, lang)
        raise ValueError(i18n.tr(message, lang)) from exc
    return f"{region} · {live} · {i18n.tr(DONE, lang)}"
