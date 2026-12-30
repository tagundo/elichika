"""Register SIFAC songs and stages for Android and iOS clients, and take them out again.

masterdata, dictionaries and asset_a rows are the ones of the pinned catalog; sifac_region fits it to the
Japanese databases. The iOS rows are made from them: a converted pack is <Android pack>_i, a pack of the
game itself is the one its iOS catalog has for the same asset, and package sizes and versions are counted
again. What is installed is kept in masterdata: the catalog part (the table Elichika 17.39 uses too) and
the iOS side beside it.

Each region (Global, Japanese) has its own installation. Its databases commit in one transaction. The
files around it are noted first in a journal, so an installation that was cut off anywhere ends as it was
before or as it should be; see ``recover``. Packs, charts and the players' data are shared by the regions
and stay while the other one still uses them.
"""
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import zlib

from database_maintenance import guard
import mv_studio_manage as manage
from sifac_catalog import OWN, Bank, code_of, live_id, need, records
from sifac_region import LAYOUT, asset_tables, check as check_references, counterparts, stock_packs
from sifac_units import KEPT, NO_SPACE, SPACE_RESERVE, Converter, discard, incoming, ios_name, places, present, verified

BANK, MEMBERS, RECORD = "_elichika_sifac_bank", "_elichika_sifac_song", "_elichika_sifac_ios"
CHARTS = "_elichika_sifac_chart"  # sifac_charts: the converted arcade charts of a region, one row for each
TABLES = {
    manage.SONGS: "live_id INTEGER PRIMARY KEY,source_live_id INTEGER NOT NULL,asset_3d_id INTEGER NOT NULL,"
                  "title TEXT NOT NULL",
    MEMBERS: "live_id INTEGER PRIMARY KEY,build INTEGER NOT NULL,source_digest TEXT NOT NULL,program_digest TEXT NOT NULL",
    BANK: "id TEXT PRIMARY KEY,snapshot BLOB NOT NULL",
    RECORD: "token TEXT PRIMARY KEY,record BLOB NOT NULL",
}
JOURNAL, PREVIOUS = ".sifac-journal.json", ".sifac-previous"
# The MV menu shows three stage slots, and names each after the game's own stage in its m_live_mv row. The
# song plays on the outdoor slot's 3D asset. While all three have the same stage they share it; otherwise
# each has its own, because the client looks a saved slot up by these numbers and needs all of them.
HALL, OUTDOOR, SPECIAL = 1, 2, 3
SLOT_ROWS = {HALL: 1000702, OUTDOOR: 1000801, SPECIAL: 1000601}
SLOT_ASSETS = {HALL: 2, OUTDOOR: 1, SPECIAL: 3}

CONFLICT = "Another MV already uses these SIFAC song numbers. Nothing was changed."
DAMAGED = "The record of the installed SIFAC songs is damaged. Nothing was changed."
CHANGED = "A SIFAC row was changed by another tool. Nothing was changed."
STALE = "The installed SIFAC songs changed. Start again."
INCOMPLETE = "The SIFAC songs would not be complete in the game database. Nothing was changed."
UNREADY = "A prepared SIFAC file is missing or changed. Start again."
ANDROID_ONLY = "These SIFAC songs are installed for Android only. Install them once more first."
CHART = "Remove the chart that was added to this SIFAC song first."
BUSY_FILE = "A file with a SIFAC chart's name belongs to another song. Nothing was changed."
OTHER_FORM = "The other region has an older form of these SIFAC files. Remove its SIFAC songs, then try again."
NOT_INSTALLED = "Install the SIFAC song first."
NO_STAGE = "This stage is not installed, or belongs to the other group."


def _pack(value):
    return zlib.compress(value if isinstance(value, bytes) else _json(value))


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def installed(db):
    """(the installed part of the catalog or None, the record of its iOS side or {})."""
    if not manage._table_exists(db, "main", BANK):
        return None, {}
    rows = db.execute(f"SELECT id,snapshot FROM {BANK}").fetchall()
    need(len(rows) == 1, DAMAGED)
    raw = zlib.decompress(rows[0]["snapshot"])
    need(hashlib.sha256(raw).hexdigest() == rows[0]["id"], DAMAGED)
    record = {}
    if manage._table_exists(db, "main", RECORD):
        rows = db.execute(f"SELECT token,record FROM {RECORD}").fetchall()
        need(len(rows) == 1, DAMAGED)
        record = {**json.loads(zlib.decompress(rows[0]["record"])), "token": rows[0]["token"]}
    return Bank(json.loads(raw)), record


def _token(db):
    """What a journal compares: None without SIFAC songs, "" for an installation of Elichika 17.39."""
    if manage._table_exists(db, "main", RECORD):
        row = db.execute(f"SELECT token FROM {RECORD}").fetchone()
        return row and row[0]
    return "" if manage._table_exists(db, "main", BANK) else None


def _other(root, region):
    """What ``installed`` gives for the other region. Both use the same packs, charts and players' data."""
    other, = (name for name in manage.REGIONS if name != region)
    if not (manage._regional_root(root, other) / "masterdata.db").is_file():
        return None, {}
    with manage._read_master(root, other, catalogs=False) as db:
        return installed(db)


def _schema(name):
    """masterdata.db -> main, asset_a_ko.db -> asset_a_ko, dictionary_ko_k.db -> dictionary_ko"""
    return "main" if name == "masterdata.db" else name.removesuffix(".db").removesuffix("_k")


# ---------------------------------------------------------------- rows

def _change(db, schema, table, columns, old, new):
    """Replace exactly the rows that differ. A row someone else changed stops everything."""
    if old == new:
        return False
    before, after = Counter(map(tuple, old)), Counter(map(tuple, new))
    need(set(columns) <= set(manage._columns(db, schema, table)), LAYOUT)
    where = " AND ".join(f"{manage._quote(column)} IS ?" for column in columns)
    for row in (before - after).elements():
        need(db.execute(f"DELETE FROM {schema}.{table} WHERE {where}", row).rowcount == 1, CHANGED)
    fields = ",".join(map(manage._quote, columns))
    try:
        db.executemany(f"INSERT INTO {schema}.{table} ({fields}) VALUES ({manage._marks(columns)})",
                       list((after - before).elements()))
    except sqlite3.IntegrityError as error:  # A row of the game or of another MV is there. It stays.
        raise ValueError(f"{CONFLICT}\n{table}") from error
    return True


def ios_tables(db, language, tables, packs, android=None, ios=None):
    """The asset_i rows for the asset_a rows of one language. ``packs``: Android pack -> [iOS pack, SHA-256, size].

    ``android`` and ``ios`` are the rows of the installation before this one, if there is one.
    """
    known = {}
    if ios:
        fields = ("pack_name", "file_size", "metapack_name", "metapack_offset")
        known = {here["pack_name"]: [there[field] for field in fields] for here, there in zip(
            *(records(rows["m_asset_package_mapping"]) for rows in (android, ios)), strict=True)}
    stock = counterparts(db, f"asset_a_{language}", f"asset_i_{language}", stock_packs(tables), known)
    return asset_tables(tables, packs, stock)


def _main_version(db, schema):
    row = db.execute(f"SELECT version,pack_num FROM {schema}.m_asset_package WHERE package_key='main'").fetchone()
    need(row, LAYOUT)
    return list(row)


# ---------------------------------------------------------------- stage slots

def _slots(db, song):
    """{slot: stage unit} of an installed song."""
    stages = dict(db.execute(
        "SELECT mv.live_stage_master_id,asset.live_stage_master_id FROM m_live_mv mv JOIN m_live_3d_asset asset "
        "ON asset.id=mv.live_3d_asset_master_id WHERE mv.live_id=?", (live_id(song),)).fetchall())
    return {slot: code_of(stages[row]) for slot, row in SLOT_ROWS.items() if row in stages}


def _assets(song):
    base = live_id(song) * 100
    return {slot: base + number for slot, number in SLOT_ASSETS.items()}


def _numbered(db, song):
    """Whether the slots share the song's 3D asset or each has its own. Earlier versions did it otherwise."""
    used = dict(db.execute("SELECT live_stage_master_id,live_3d_asset_master_id FROM m_live_mv WHERE live_id=?",
                           (live_id(song),)).fetchall())
    assets = _assets(song)
    return {slot: used.get(row) for slot, row in SLOT_ROWS.items()} in (assets, dict.fromkeys(assets, assets[OUTDOOR]))


def _join_slots(db, bank, songs):
    """Restore catalog stages and remove only the slots cloned by this installer."""
    for song in songs:
        assets, live = _assets(song), live_id(song)
        original = bank.assets_by_song[song]
        if len(original) > 1:
            # Android 17.45 owns three assets and their packages. Leave all
            # three for _change to compare against the recorded rows.
            need(set(original) == set(assets.values()), LAYOUT)
            for asset, row in original.items():
                db.execute("UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=?",
                           (row["live_stage_master_id"], asset))
            continue
        base = assets.pop(OUTDOOR)
        db.execute("UPDATE m_live_mv SET live_3d_asset_master_id=? WHERE live_id=? AND live_3d_asset_master_id IN (?,?)",
                   (base, live, *assets.values()))
        db.execute("DELETE FROM m_live_3d_asset WHERE id IN (?,?)", tuple(assets.values()))
        for schema in manage._asset_schemas(bank.region):
            for table in ("m_asset_package", "m_asset_package_mapping"):
                db.execute(f"DELETE FROM {schema}.{table} WHERE package_key IN (?,?)",
                           [f"live:{asset}" for asset in assets.values()])
        db.execute("UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=?",
                   (live_id(bank.default_stage(song)), base))


def _split_slots(db, bank, song, slots):
    """Set the three stages. Clone assets only for catalogs that share one."""
    live, assets = live_id(song), _assets(song)
    if len(bank.assets_by_song[song]) > 1:
        need(set(bank.assets_by_song[song]) == set(assets.values()), LAYOUT)
        for slot, asset in assets.items():
            need(db.execute("UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=?",
                            (live_id(slots[slot]), asset)).rowcount == 1, LAYOUT)
        return
    region = bank.region
    base = assets[OUTDOOR]
    db.execute("UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=?", (live_id(slots[OUTDOOR]), base))
    if len(set(slots.values())) == 1:
        return
    row = db.execute("SELECT * FROM m_live_3d_asset WHERE id=?", (base,)).fetchone()
    for slot in (HALL, SPECIAL):
        asset = assets[slot]
        manage._insert(db, "m_live_3d_asset", row, id=asset, live_stage_master_id=live_id(slots[slot]))
        need(db.execute("UPDATE m_live_mv SET live_3d_asset_master_id=? WHERE live_id=? AND live_stage_master_id=?",
                        (asset, live, SLOT_ROWS[slot])).rowcount == 1, LAYOUT)
        for schema in manage._asset_schemas(region):
            for table in ("m_asset_package", "m_asset_package_mapping"):
                for entry in db.execute(f"SELECT * FROM {schema}.{table} WHERE package_key=?", (f"live:{base}",)).fetchall():
                    manage._insert(db, f"{schema}.{table}", entry, package_key=f"live:{asset}")


def _converted(root, region, songs):
    """The Beginner and Intermediate ids of ``songs`` whose chart files are those of sifac_charts, not of this region.

    The other region lists the converted charts of the song, or the song's catalog chart is kept aside though no
    region lists one any more (the databases were put back to an earlier state). Such a file says nothing about
    this region: the song gets its chartless rows here, and sifac_charts turns them into charts or tidies the files.
    """
    kept, listed = Path(root).resolve() / KEPT / "assets/stages", set()
    other, = (name for name in manage.REGIONS if name != region)
    if (manage._regional_root(root, other) / "masterdata.db").is_file():
        with manage._read_master(root, other, catalogs=False) as there:
            if manage._table_exists(there, "main", CHARTS):
                listed = {live for live, in there.execute(f"SELECT live_id FROM {CHARTS}")}
    return {ident for live in map(live_id, songs) if live in listed or (kept / f"{manage._difficulty_id(live)}.json").is_file()
            for ident in manage.difficulty_alias_ids(live)}


def _charts_wait(db, root, region, live):
    """Whether sifac_charts has work to do before a song may go.

    It has while the region lists a converted chart of the song, while a change of the charts that was cut
    off waits to be finished or taken back, and while the song's catalog chart is kept aside though no region
    lists a converted one any more (the databases were put back to an earlier state). The song's removal would
    delete the kept chart and leave the converted files where no tool finds them; the removal of the charts
    puts everything back.
    """
    def listed(master):
        return manage._table_exists(master, "main", CHARTS) and master.execute(
            f"SELECT 1 FROM {CHARTS} WHERE live_id=?", (live,)).fetchone() is not None

    kept = Path(root).resolve() / KEPT
    if listed(db) or os.path.lexists(kept / "journal.json"):
        return True
    if not os.path.lexists(kept / f"assets/stages/{manage._difficulty_id(live)}.json"):
        return False
    other, = (name for name in manage.REGIONS if name != region)
    if not (manage._regional_root(root, other) / "masterdata.db").is_file():
        return True
    with manage._read_master(root, other, catalogs=False) as there:  # The chart is kept for the other region.
        return not listed(there)


# ---------------------------------------------------------------- the transaction

def _rewrite(db, root, region, bank, packs, files, *, android, token):
    """Turn the installed state into ``bank`` (None: nothing) with its iOS rows, keeping the user's stages."""
    old, record = installed(db)
    before = old.songs if old else []
    songs = bank.songs if bank else []
    slots = {song: _slots(db, song) for song in before}
    if old:
        _join_slots(db, old, before)
    mains = {}
    for schema in manage._asset_schemas(region):
        now, entry = _main_version(db, schema), record.get("main", {}).get(schema)
        # The game's own version can come back only while nobody else changed the package.
        mains[schema] = now if not old else entry["before"] if entry and entry["after"] == now else None
    created = record.get("created", [BANK, MEMBERS] if old else [])  # Elichika 17.39 made these two itself.
    if bank:
        for table, layout in TABLES.items():
            if not manage._table_exists(db, "main", table):
                db.execute(f"CREATE TABLE {table} ({layout})")
                created = created + [table]
    gone = [song for song in before if song not in songs]
    for song in gone:
        # Converted charts have rows, files and players' records of their own. sifac_charts takes them out first.
        need(not _charts_wait(db, root, region, live_id(song)), CHART)
        aliases = list(manage.difficulty_alias_ids(live_id(song)))
        db.execute(f"DELETE FROM m_live_difficulty WHERE live_id=? AND live_difficulty_id IN ({manage._marks(aliases)})",
                   (live_id(song), *aliases))
    was, now = old.tables if old else {}, bank.tables if bank else {}
    ios = {}
    if bank:
        for language in manage.REGIONS[region]:
            ios[f"asset_i_{language}.db"] = ios_tables(db, language, now[f"asset_a_{language}.db"], packs, was.get(
                f"asset_a_{language}.db"), record.get("ios", {}).get(f"asset_i_{language}.db"))
    recount = set()
    for was, now in ((was, now), (record.get("ios", {}), ios)):
        for name in dict.fromkeys([*was, *now]):
            tables = {**was.get(name, {}), **now.get(name, {})}
            for table, (columns, _) in tables.items():
                changed = _change(db, _schema(name), table, columns,
                                  was.get(name, {}).get(table, [columns, []])[1], now.get(name, {}).get(table, [columns, []])[1])
                if changed and table == "m_asset_package_mapping":
                    recount.add(_schema(name))
    for schema in recount:
        manage._recount_main(db, schema)
    for song in gone:
        need(not db.execute("SELECT 1 FROM m_live_difficulty WHERE live_id=?", (live_id(song),)).fetchone(), CHART)
    if not bank:
        for schema, version in mains.items():
            if version:
                db.execute(f"UPDATE {schema}.m_asset_package SET version=?,pack_num=? WHERE package_key='main'", version)
        for table in created or (BANK, MEMBERS, RECORD):
            if table in (BANK, RECORD) or not db.execute(f"SELECT 1 FROM {table}").fetchone():
                db.execute(f"DROP TABLE IF EXISTS {table}")
        return
    manage.sync_difficulty_aliases(db, root, {live_id(song) for song in songs}, converted=_converted(root, region, songs))
    for song, chosen in slots.items():
        if song in songs:
            _split_slots(db, bank, song, {slot: chosen.get(slot) if chosen.get(slot) in bank.units
                                            else bank.default_stage(song) for slot in SLOT_ASSETS})
    raw = _json(bank.info)
    db.execute(f"DELETE FROM {BANK}")
    db.execute(f"INSERT INTO {BANK} VALUES (?,?)", (hashlib.sha256(raw).hexdigest(), _pack(raw)))
    record = {"packs": packs, "files": files, "android": android, "ios": ios, "created": created,
              "main": {schema: {"before": version, "after": _main_version(db, schema)} for schema, version in mains.items()}}
    db.execute(f"DELETE FROM {RECORD}")
    db.execute(f"INSERT INTO {RECORD} VALUES (?,?)", (token, _pack(record)))
    check(db, bank)


def check(db, bank):
    """Every row a client follows for these units must lead to a pack of the right size, on both platforms."""
    def one(query, *values):
        rows = db.execute(query, values).fetchall()
        need(len(rows) == 1, INCOMPLETE, str(values[0]))
        return rows[0]

    models = {}
    for stage in bank.stages:
        models[stage] = one("SELECT stage_model_asset_path FROM m_live_stage WHERE id=?", live_id(stage))[0]
    plays = {}
    for song in bank.songs:
        live, base = live_id(song), _assets(song)[OUTDOOR]
        slots = {row["live_stage_master_id"]: row for row in db.execute("SELECT * FROM m_live_mv WHERE live_id=?", (live,))}
        need(slots.keys() == set(SLOT_ROWS.values()), INCOMPLETE, str(live))
        assets = {base, *(row["live_3d_asset_master_id"] for row in slots.values())}
        plays[song] = [one("SELECT * FROM m_live_3d_asset WHERE id=?", asset) for asset in sorted(assets)]
        need(all(code_of(row["live_stage_master_id"]) in models for row in plays[song]), NO_STAGE)
        kinds = {row[0] for row in db.execute("SELECT live_difficulty_type FROM m_live_difficulty WHERE live_id=?", (live,))}
        need({10, 20, 30} <= kinds, INCOMPLETE, str(live))
    if bank.region != "gl":  # The catalog was made from the Global databases.
        check_references(db, bank)
    for schema in manage._asset_schemas(bank.region):
        def package(key, wanted):
            rows = db.execute(f"SELECT pack_name,file_size FROM {schema}.m_asset_package_mapping WHERE package_key=?",
                              (key,)).fetchall()
            head = one(f"SELECT version,pack_num FROM {schema}.m_asset_package WHERE package_key=?", key)
            need(tuple(head) == (manage._package_version(rows), len(rows)), INCOMPLETE, f"{schema} {key}")
            sizes = {row["pack_name"]: row["file_size"] for row in rows}
            for pack, size in wanted.items():
                need(pack in sizes and size in (None, sizes[pack]), INCOMPLETE, f"{schema} {key} {pack}")
                need(one(f"SELECT count(*) FROM {schema}.m_asset_pack WHERE pack_name=?", pack)[0] == 1,
                     INCOMPLETE, f"{schema} {pack}")

        def asset(table, key):
            row = one(f"SELECT pack_name,size FROM {schema}.{table} WHERE asset_path=?", key)
            return {row["pack_name"]: row["size"]}

        def sheet(name):
            row = one(f"SELECT acb_pack_name,awb_pack_name FROM {schema}.m_asset_sound WHERE sheet_name=?", name)
            return {pack: None for pack in row if pack}

        for stage, model in models.items():
            package(f"live:{live_id(stage)}", asset("stage", model))
        for song in bank.songs:
            live = one("SELECT * FROM m_live WHERE live_id=?", live_id(song))
            for row in plays[song]:
                packs, todo, seen = asset("stage_effect", row["stage_effect_asset_path"]), [row["timeline"]], set()
                while todo:
                    key = todo.pop()
                    if key in seen:
                        continue
                    seen.add(key)
                    if key == row["timeline"] or db.execute(
                            f"SELECT 1 FROM {schema}.live_timeline WHERE asset_path=?", (key,)).fetchone():
                        packs.update(asset("live_timeline", key))
                    todo += [entry[0] for entry in db.execute(
                        f"SELECT dependency FROM {schema}.live_timeline_dependency WHERE asset_path=?", (key,))]
                package(f"live:{row['id']}", {pack: size for pack, size in packs.items() if pack.startswith(OWN)})
            package(f"music:{live['live_id']}", sheet(live["bgm_path"]))
            for pack in {**sheet(live["chorus_bgm_path"]), **asset("texture", live["jacket_asset_path"])}:
                need(not pack.startswith(OWN) or db.execute(
                    f"SELECT 1 FROM {schema}.m_asset_package_mapping WHERE package_key='main' AND pack_name=?",
                    (pack,)).fetchone(), INCOMPLETE, f"{schema} main {pack}")


# ---------------------------------------------------------------- files

def _write_json(path, value):
    part = path.with_name(path.name + ".part")
    with open(part, "wb") as out:
        out.write(json.dumps(value).encode())
        out.flush()
        os.fsync(out.fileno())
    os.replace(part, path)
    manage._fsync_dir(path.parent)


def _sync(path):
    with open(path, "rb+") as stream:
        os.fsync(stream.fileno())


def _undo(root, steps):
    """Put every file back. A prepared file returns to its folder, so the next run need not make it again."""
    for step in reversed(steps):
        staged, target, saved = (root / step[name] for name in ("staged", "target", "saved"))
        if not staged.exists() and target.exists() and (saved.exists() or not step["existed"]):
            staged.parent.mkdir(parents=True, exist_ok=True)
            os.replace(target, staged)
        if saved.exists():
            os.replace(saved, target)


def _finish(root, journal):
    """After the commit: remove the files no catalog names any more, and what was kept for going back."""
    packs = {name.removeprefix("static/") for name in journal["drop"] if name.startswith("static/")}
    named = manage._packs_named(root, packs) if packs else set()
    bank, record = _other(root, journal.get("region", "gl"))
    used = {name for name in (*(bank.files if bank else ()), *record.get("files", ())) if not name.startswith("static/")}
    gone = [path for name in journal["drop"] if name.removeprefix("static/") not in named and name not in used
            for path in places(root, name)]
    for path in [*gone, *(root / name for name in journal["damaged"])]:
        if path.is_file() and not path.is_symlink():
            path.unlink()
    for live in journal["lives"]:
        if bank and code_of(live) in bank.songs:
            continue
        charts = [manage._difficulty_id(live), *manage.difficulty_alias_ids(live)]
        manage._clean_userdata(root, live, charts, ())
        _end_lives(root, charts)
    if "charts" in journal:
        import sifac_charts
        sifac_charts._finish(root, journal["charts"])
    if journal["files"] and not journal.get("keep"):
        discard(root)
    _forget(root)


def _end_lives(root, charts):
    """Give up the lives players began with these charts and did not finish. They cannot go on without the song."""
    if not (root / "userdata.db").is_file():
        return
    with closing(manage._connect(root / "userdata.db", "rw")) as db, db:
        tables = manage._user_tables(db)
        if "user_id" in tables.get("u_live", ()) and "live_difficulty_id" in tables.get("u_start_live_request", ()):
            begun = f"u_start_live_request WHERE live_difficulty_id IN ({manage._marks(charts)})"
            db.execute(f"DELETE FROM u_live WHERE user_id IN (SELECT user_id FROM {begun})", charts)
            db.execute(f"DELETE FROM {begun}", charts)


def _forget(root):
    shutil.rmtree(root / PREVIOUS, ignore_errors=True)
    (root / JOURNAL).unlink(missing_ok=True)
    manage._fsync_dir(root)


def _unfinished(database):
    """Whether SQLite still has to take back a transaction. A journal it never needed begins with zeros."""
    try:
        with open(str(database) + "-journal", "rb") as journal:
            return journal.read(1) not in (b"", b"\0")
    except FileNotFoundError:
        return False


def _drop_unused_journal(database):
    """Delete a journal SQLite never needed. The server takes it for changes that wait to be written."""
    try:
        if not os.path.getsize(str(database) + "-journal") or _unfinished(database):
            return
    except FileNotFoundError:
        return
    with closing(manage._connect(database, "rw")) as db:
        if db.execute("PRAGMA journal_mode").fetchone()[0] == "delete":
            # Changing the mode back deletes the file, but not while a transaction of another program uses it.
            db.execute("PRAGMA journal_mode=TRUNCATE")
            db.execute("PRAGMA journal_mode=DELETE")


def recover(root):
    """Finish or take back an installation that was cut off. Call it with the maintenance guard held."""
    root, result = Path(root).resolve(), None
    journal = json.loads((root / JOURNAL).read_text()) if (root / JOURNAL).is_file() else None
    for region in manage.REGIONS:
        databases = manage._paths(manage._regional_root(root, region), region, True).values()
        own = journal and journal.get("region", "gl") == region
        if own or any(map(_unfinished, databases)):
            result = _recover(root, region, journal if own else None)
        for database in databases:
            _drop_unused_journal(database)
    return result


def _recover(root, region, journal):
    # Opening every database for writing makes SQLite take back a transaction that did not commit.
    with manage._write_master(root, region, catalogs=True) as db:
        done = journal and _token(db) == journal["after"]
    if not journal:
        return "undone"
    if done:
        _finish(root, journal)
    else:
        _undo(root, journal["files"])
        if "charts" in journal:
            import sifac_charts
            sifac_charts._undo(root, journal["charts"]["files"])
            sifac_charts._forget(root)
        _forget(root)
    return "finished" if done else "undone"


def _relative(path, root):
    """An app update may move the folder of an iOS app, so the journal has no absolute paths."""
    try:
        return os.path.relpath(path, root)
    except ValueError:  # another drive
        return str(path)


def _commit(root, region, change, *, after, staged=None, drop=(), lives=(), keep=False, step=lambda name: None,
            chart_plan=None):
    """Run ``change(db)`` in one transaction and move the prepared files with it.

    A new file goes to its place under the server folder. A damaged copy that the server moved to its
    pack folder would be found first, so it is removed once the change is certain. ``keep`` leaves the units
    that a stopped installation has prepared.
    """
    staged, steps, damaged = staged or {}, [], []
    for name, (source, entry) in staged.items():
        need(verified(source, *entry), UNREADY, name)
        _sync(source)
        target, *others = places(root, name)
        damaged += [_relative(path, root) for path in others if path.is_file()]
        steps.append({"staged": str(Path(source).relative_to(root)), "target": str(target.relative_to(root)),
                      "saved": f"{PREVIOUS}/{len(steps)}", "existed": target.exists()})
    journal = {"schema": 1, "region": region, "after": after, "files": steps, "damaged": damaged, "lives": list(lives),
               "drop": sorted(set(drop) - staged.keys()), "keep": keep}
    try:
        with manage._write_master(root, region, catalogs=True) as db:
            step("begin")
            if chart_plan is not None:
                # _rewrite checks the original chart locations. Put them back
                # under the song journal, with the same recovery token as the
                # catalog changes. Player cleanup must wait for this commit.
                import sifac_charts
                chart_plan.change(db, {region: "main"})
                journal["charts"] = {"files": chart_plan.files, "clean": chart_plan.clean}
                _write_json(root / JOURNAL, journal)
                step("journal")
                sifac_charts._move(root, chart_plan.files, step)
            change(db)
            step("rows")
            if chart_plan is None:
                _write_json(root / JOURNAL, journal)
                step("journal")
            (root / PREVIOUS).mkdir(mode=0o700, exist_ok=True)
            folders = {root / PREVIOUS}
            for entry in steps:
                source, target, saved = (root / entry[name] for name in ("staged", "target", "saved"))
                target.parent.mkdir(parents=True, exist_ok=True)
                if entry["existed"]:
                    os.replace(target, saved)
                    step("saved")
                os.replace(source, target)
                step("file")
                folders |= {target.parent, source.parent}
            for folder in folders:
                manage._fsync_dir(folder)
            step("commit")
        step("committed")
    except BaseException:
        recover(root)
        raise
    _finish(root, journal)


# ---------------------------------------------------------------- what the tools call

def state(root, region="gl"):
    """The installed part of the catalog, {song: {slot: stage}} and what a repair needs, or None."""
    with manage._read_master(root, region) as db:
        bank, record = installed(db)
        return bank and {"bank": bank, "slots": {song: _slots(db, song) for song in bank.songs}, "ios": bool(record),
                         "android": record.get("android", False), "packs": record.get("packs", {})}


def known_packs(root, region="gl"):
    """The packs of both regions' installations for sifac_units.Preparation: what is here is not made again."""
    with manage._read_master(root, region) as db:
        return {**_other(root, region)[1].get("packs", {}), **installed(db)[1].get("packs", {})}


def _free(db, bank, old):
    """No other song may have the numbers or names of the units that are new."""
    new = [code for code in bank.units if not old or code not in old.units]
    songs = [live_id(code) for code in new if code in bank.songs]
    stages = [live_id(code) for code in new if code in bank.stages]
    for table, column, values in (("m_live", "live_id", songs), ("m_live_stage", "id", stages),
                                  ("m_live_3d_asset", "id", [live * 100 + number for live in songs for number in (1, 2, 3)])):
        need(not values or not db.execute(f"SELECT 1 FROM {table} WHERE {column} IN ({manage._marks(values)})",
                                          values).fetchone(), CONFLICT)


class _Trial(Exception):
    pass


def preflight(root, kit, codes):
    """Try the registration with the Android sizes and take it back, before anything is downloaded."""
    with guard(root):
        try:
            with manage._write_master(root, kit.catalog.region, catalogs=True) as db:
                db.execute("PRAGMA cache_spill=OFF")  # Nothing reaches the files, so a running server can read on.
                old, _ = installed(db)
                bank = kit.catalog.part(kit.catalog.with_stages([*codes, *(old.units if old else ())]))
                _free(db, bank, old)
                stages = bank.stage_packs()
                packs = {pack: [ios_name(pack, pack in stages), "", size] for name, tables in bank.tables.items()
                         if name.startswith("asset_a_")
                         for _, pack, size, *_ in tables["m_asset_package_mapping"][1] if pack.startswith(OWN)}
                _rewrite(db, root, bank.region, bank, packs, {}, android=False, token="")
                raise _Trial()
        except _Trial:
            return list(bank.units)


def _settled(db, work):
    """Whether the installation has exactly the units and files of ``work``."""
    old, record = installed(db)
    return bool(record) and not work.staged and _json(old.info) == _json(work.bank.info) and (
        record["packs"], record["files"], record["android"]) == (work.packs, work.files, work.android) and (
        all(_numbered(db, song) for song in old.songs))


def current(root, work):
    """Whether there is nothing to install or repair, so the server need not stop."""
    with manage._read_master(root, work.bank.region) as db:
        return _settled(db, work)


def _files(bank, record):
    """{file: [SHA-256, size]} of an installation."""
    return {**{name: entry[2:] for name, entry in (bank.files if bank else {}).items()}, **record.get("files", {})}


def install(root, work, *, step=lambda name: None):
    """Publish prepared units (sifac_units.Preparation) with their rows. Returns whether anything changed."""
    root, region = Path(root).resolve(), work.bank.region
    with guard(root):
        recover(root)
        need(not work.missing, UNREADY)
        with manage._read_master(root, region) as db:
            if _settled(db, work):
                return False
            old, record = installed(db)
        need((not old or old.units.keys() <= work.bank.units.keys()) and (work.android or not record.get("android")), STALE)
        previous, shared = _files(old, record), _files(*_other(root, region))
        for name, entry in work.files.items():
            path = places(root, name)[0]
            need(name.startswith("static/") or not path.exists() or any(
                verified(path, *files[name]) for files in (work.files, previous, shared) if name in files), BUSY_FILE)
            # One pack name with two sizes stops the server. Converted packs are named after their source.
            need(not name.startswith("static/") or shared.get(name, entry) == entry, OTHER_FORM)

        def change(db):
            _free(db, work.bank, old)
            _rewrite(db, root, region, work.bank, work.packs, work.files, android=work.android, token=token)

        token = secrets.token_hex(16)
        _commit(root, region, change, after=token, staged={name: (path, work.files[name]) for name, path in work.staged.items()},
                drop=previous.keys() - work.files.keys(), step=step)
        return True


def unmended(root, region="gl"):
    """{Android pack: [iOS pack, SHA-256, size]} of the installed stages in the form that ends the game on Metal."""
    if not (manage._regional_root(root, region) / "masterdata.db").is_file():
        return {}
    with manage._read_master(root, region, catalogs=False) as db:
        bank, record = installed(db)
    packs = record.get("packs", {})
    return {pack: packs[pack] for pack in sorted(bank.stage_packs() if record else ())
            if packs[pack][0] == ios_name(pack)}


def mend(root, report=lambda number, count: None, *, converter=None, step=lambda name: None):
    """Give installed stages their second iOS form, from the files that are here. Returns how many changed.

    Nothing is downloaded. A stage without its file stays as it is until the installer makes it again.
    """
    root, changed = Path(root).resolve(), 0
    if not any(unmended(root, region) for region in manage.REGIONS):
        return 0
    with guard(root):
        recover(root)
        for region in manage.REGIONS:
            folder = incoming(root) / "mend"
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(mode=0o700)
            try:
                changed += _mend(root, region, folder, report, converter or Converter(), step)
            finally:
                shutil.rmtree(folder, ignore_errors=True)
    return changed


def _mend(root, region, folder, report, converter, step):
    todo = unmended(root, region)
    if not todo:
        return 0
    with manage._read_master(root, region) as db:
        bank, record = installed(db)
    packs, files, staged, drop = dict(record["packs"]), dict(record["files"]), {}, []
    shared = _other(root, region)[1].get("packs", {})
    for number, (pack, (old, *entry)) in enumerate(todo.items(), 1):
        new = ios_name(pack, stage=True)
        if shared.get(pack, [""])[0] == new and present(root, "static/" + new, *shared[pack][1:]):
            made = shared[pack][1:]
        else:
            if not present(root, "static/" + old, *entry):
                continue
            need(shutil.disk_usage(folder).free >= entry[1] + SPACE_RESERVE, NO_SPACE)
            report(number, len(todo))
            source, target = [path for path in places(root, "static/" + old) if path.is_file()][-1], folder / new
            made = converter.repair(source, target)
            if not made:
                shutil.copyfile(source, target)
            target.chmod(0o644)
            made = list(made or entry)
            staged["static/" + new] = target, made
        packs[pack] = [new, *made]
        files["static/" + new] = made
        if files.pop("static/" + old, None):
            drop.append("static/" + old)
    if packs == record["packs"]:
        return 0
    token = secrets.token_hex(16)
    _commit(root, region, lambda db: _rewrite(db, root, region, bank, packs, files, android=record["android"], token=token),
            after=token, staged=staged, drop=drop, keep=True, step=step)
    return sum(entry != packs[pack] for pack, entry in todo.items())


def remove(root, codes=None, *, region="gl", step=lambda name: None):
    """Take songs and stages out again; None is everything. Returns the units that are left."""
    left, _ = _remove(root, codes, region, step, with_charts=False)
    return left


def remove_with_charts(root, codes=None, *, region="gl", step=lambda name: None):
    """Remove songs and their converted charts together. Return remaining units and the chart report."""
    return _remove(root, codes, region, step, with_charts=True)


def _remove(root, codes, region, step, *, with_charts):
    root = Path(root).resolve()
    with guard(root):
        if with_charts:
            import sifac_charts
            sifac_charts.recover(root)  # settles both journals before planning
        else:
            recover(root)
        with manage._read_master(root, region) as db:
            old, record = installed(db)
        need(old, NOT_INSTALLED)
        codes = set(old.units if codes is None else codes)
        need(codes <= old.units.keys(), NOT_INSTALLED)
        left = set(old.units) - codes
        left = old.with_stages(left) if left & set(old.songs) else [code for code in old.units if code in left]
        bank, token = old.part(left) if left else None, secrets.token_hex(16) if left else None
        packs = {pack: entry for pack, entry in record.get("packs", {}).items()
                 if bank and any(pack in bank.packs[code] for code in left)}
        need(not bank or record, ANDROID_ONLY)
        # Elichika 17.39 also made packs that are in neither list; only their rows name them.
        previous = {*old.files, *record.get("files", {}), *("static/" + pack for code in old.units for pack in old.packs[code])}
        kept = {"static/" + name for pack, entry in packs.items() for name in (pack, entry[0])} | (
            bank.files.keys() if bank else set())
        files = {name: entry for name, entry in record.get("files", {}).items() if name in kept}

        def change(db):
            _rewrite(db, root, region, bank, packs, files, android=record.get("android", False), token=token)

        gone = [song for song in old.songs if song not in left]
        plan = sifac_charts._removal_plan(root, gone, [region]) if with_charts and gone else None
        _commit(root, region, change, after=token, drop=previous - files.keys(), lives=map(live_id, gone), step=step,
                chart_plan=plan if plan and plan.result["changed"] else None)
        return left, plan.result if plan else None


def choose(root, song, stage, slot=None, *, region="gl"):
    """Play an installed song on another installed stage of its group, in one slot or in all three."""
    need(slot is None or slot in SLOT_ASSETS, LAYOUT)
    changes = dict.fromkeys(SLOT_ASSETS, stage) if slot is None else {slot: stage}
    return _set_stages(root, song, changes, region)


STAGES_CHANGED = "The stage assignments changed. Select the song again."


def choose_slots(root, song, stages, expected, *, region="gl"):
    """Update the complete assignment only if the same song still has the displayed stages."""
    for values in (stages, expected):
        need(isinstance(values, dict) and values.keys() == SLOT_ROWS.keys() and
             all(isinstance(value, str) and value for value in values.values()), LAYOUT)
    return _set_stages(root, song, stages, region, expected=expected)


def _set_stages(root, song, changes, region, *, expected=None):
    root = Path(root).resolve()
    with guard(root):
        recover(root)
        with manage._write_master(root, region, catalogs=True) as db:
            bank, record = installed(db)
            need(bank and song in bank.songs, NOT_INSTALLED)
            need(all(stage in bank.stages and bank.group(stage) == bank.group(song)
                     for stage in changes.values()), NO_STAGE)
            need(record, ANDROID_ONLY)
            slots = _slots(db, song)
            need(slots.keys() == SLOT_ROWS.keys(), INCOMPLETE)
            wanted = {**slots, **changes}
            need(expected is None or expected == slots or wanted == slots, STAGES_CHANGED)
            if wanted == slots and _numbered(db, song):
                return False
            _join_slots(db, bank, [song])
            _split_slots(db, bank, song, wanted)
            check(db, bank.part([song, *bank.stages]))
            return True
