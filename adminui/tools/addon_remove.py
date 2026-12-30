"""Remove one recorded ZIP installation, never infer ownership from an ID range."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets

import addon_store as store
from adminui import i18n
from adminui.serverctl import installation_server
from adminui.tools.backup import run_backup
from database_maintenance import guard

HISTORY = Path("addon-receipts")
SELECT = "Choose a recorded installation."
CHANGED = "The installation has changed. Check the game data and the latest backup."
USED = "An account or another installation still uses this add-on."
CANCELLED = "Removal cancelled."
DONE = "Add-on removed. Start the server and reconnect the game."
KINDS = {"clone": "Live", "live": "Live", "card": "Card"}
DB_NAME = re.compile(r"assets/db/(gl|jp)/(masterdata|asset_[ai]_(en|ko|zh|ja)|dictionary_(en|ko|zh|ja)_[km])\.db")
MASTER = set("""
m_active_skill m_card m_card_active_skill m_card_appearance m_card_awaken_parameter m_card_grade_up_item
m_card_parameter m_card_passive_skill_original m_card_trimming_live_cutin m_card_trimming_live_deck
m_card_trimming_profile m_gacha_card_performance m_passive_skill m_skill m_skill_effect m_skill_effect_value_count
m_story_side m_suit m_suit_view m_training_tree m_training_tree_card_param m_training_tree_card_story_side
m_training_tree_card_suit m_training_tree_card_voice m_training_tree_progress_reward m_emblem m_live
m_live_difficulty m_live_difficulty_const m_live_difficulty_gimmick m_live_difficulty_mission
m_live_difficulty_note_gimmick m_live_evaluation_drop m_live_movie m_live_note_wave_gimmick_group
m_mission m_mission_reward
m_live_mv m_live_visible_definition m_live_daily m_live_daily_difficulty
m_live_difficulty_illust m_live_difficulty_override_member_mapping m_live_playable_setting
""".split())
ASSET = set("m_asset_pack m_asset_package m_asset_package_mapping m_asset_sound m_movie texture member_model member_model_dependency".split())


def _tables(path):
    if path == "serverdata.db":
        return {"s_gacha_card"}
    if not DB_NAME.fullmatch(path):
        raise ValueError(CHANGED)
    name = Path(path).name
    if name.startswith("dictionary"):
        return {"m_dictionary"}
    return MASTER if name == "masterdata.db" else ASSET


def _path(token):
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{64}", token) or HISTORY.is_symlink():
        raise ValueError(SELECT)
    return HISTORY / (token + ".json")


def _read(token):
    path = _path(token)
    if path.is_symlink() or not path.is_file():
        raise ValueError(SELECT)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != token:
        raise ValueError(CHANGED)
    return json.loads(data)


def options(params=None):
    result = []
    for path in sorted(HISTORY.glob("*.json")):
        try:
            record = _read(path.stem)
            kind = i18n.tr(KINDS[record["kind"]], (params or {}).get("lang"))
            label = f'{kind} · {record["title"]} ({record["id"]})'
            if "preserved" in record:
                label += " · " + i18n.tr("Keep files", (params or {}).get("lang"))
        except (OSError, KeyError, TypeError, ValueError):
            continue
        result.append({"label": label, "value": path.stem})
    return sorted(result, key=lambda item: item["label"])


def receipt(kind, title, item_id, source, connections, created, gacha):
    # rowid alone is unsafe after a restore or VACUUM. Keep the column order
    # and exact values too. Don't claim ignored inserts or pre-existing files.
    databases = {}
    for path, db in connections.items():
        if not db.added:
            continue
        tables = databases[path] = {}
        for table, ids in db.added.items():
            if table not in _tables(path):
                raise ValueError(CHANGED)
            rows = []
            for rowid in ids:
                cursor = db.execute(f'SELECT * FROM "{table}" WHERE rowid=?', (rowid,))
                rows.append([rowid, *cursor.fetchone()])
            tables[table] = [[col[0] for col in cursor.description], rows]
    files = []
    for name in created:
        path = Path(name)
        stage = path.parent == Path("assets/stages")
        if not stage and path.parent != Path(store.pack_folder()):
            raise ValueError(CHANGED)
        files.append([stage, path.name, store.digest(path)])
    data = json.dumps(dict(kind=kind, title=str(title)[:160], id=int(item_id), source=source,
                           databases=databases, files=files, gacha=gacha, generation=secrets.token_hex(16)),
                      ensure_ascii=False, allow_nan=False).encode()
    return str(_path(hashlib.sha256(data).hexdigest())), data


def track_clone(db, root):
    """Observe actual inserts inside the attached master/catalog transaction."""
    db.execute("CREATE TEMP TABLE clone_rows (catalog TEXT, name TEXT, rid INTEGER)")
    trigger = 0
    for _, schema, filename in db.execute("PRAGMA database_list").fetchall():
        if schema == "temp":
            continue
        path = Path(filename).relative_to(root).as_posix()
        allowed = _tables(path)
        if not re.fullmatch(r"main|(?:asset_[ai]|dictionary)_(?:en|ja|ko|zh)", schema):
            raise ValueError(CHANGED)
        for table, in db.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type='table'").fetchall():
            if table in allowed:
                trigger += 1
                db.execute(f"""CREATE TEMP TRIGGER record_clone_{trigger} AFTER INSERT ON {schema}."{table}"
                    BEGIN INSERT INTO clone_rows VALUES ('{schema}', '{table}', NEW.rowid); END""")


def save_clone(db, root, live_id, base_id, source, stages, packs, overrides):
    # An inherited music ID, sheet or jacket belongs to the original live.
    # Only record overrides and new pack files created by this transaction.
    databases = {}
    paths = {name: Path(filename).relative_to(root).as_posix()
             for _, name, filename in db.execute("PRAGMA database_list") if name != "temp"}
    for schema, table, rid in db.execute("SELECT catalog,name,rid FROM temp.clone_rows"):
        path = paths[schema]
        if table not in _tables(path):
            raise ValueError(CHANGED)
        cursor = db.execute(f'SELECT * FROM {schema}."{table}" WHERE rowid=?', (rid,))
        columns = [field[0] for field in cursor.description]
        entry = databases.setdefault(path, {}).setdefault(table, [columns, []])
        entry[1].append([rid, *cursor.fetchone()])
    files = [[True, path.name, store.digest(path)] for path in stages]
    files.extend([False, name, store.digest(root / "static" / name)] for name in packs)
    data = json.dumps(dict(kind="clone", title=f"{base_id} → {live_id}", id=live_id,
                           source=store.digest(source), databases=databases, files=files,
                           gacha=None, overrides=sorted(overrides), generation=secrets.token_hex(16)),
                      ensure_ascii=False, allow_nan=False).encode()
    folder = root / HISTORY
    if folder.is_symlink():
        raise ValueError(CHANGED)
    folder.mkdir(exist_ok=True)
    path = folder / (hashlib.sha256(data).hexdigest() + ".json")
    with path.open("xb") as out:
        stages.append(path)  # The installer's rollback removes it on failure.
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _values(tables, table, key):
    if table not in tables:
        return set()
    columns, rows = tables[table]
    index = columns.index(key) + 1
    return {row[index] for row in rows if row[index] is not None}


def _check_rows(db, path, tables, retry):
    # On recovery each file has either committed in full or rolled back.
    present = set()
    for table, (columns, rows) in tables.items():
        if table not in _tables(path):
            raise ValueError(CHANGED)
        for rowid, *values in rows:
            cursor = db.execute(f'SELECT * FROM "{table}" WHERE rowid=?', (rowid,))
            current = cursor.fetchone()
            if columns != [field[0] for field in cursor.description]:
                raise ValueError(CHANGED)
            present.add(current is not None)
            if current is None and retry:
                continue
            if current != tuple(values):
                raise ValueError(CHANGED)
    if len(present) != 1:
        raise ValueError(CHANGED)
    return True in present


def _delete_rows(db, path, tables, retry):
    if not _check_rows(db, path, tables, retry):
        return False
    for table, (_, rows) in tables.items():
        for row in rows:
            if db.execute(f'DELETE FROM "{table}" WHERE rowid=?', (row[0],)).rowcount != 1:
                raise ValueError(CHANGED)
    if "main" in _values(tables, "m_asset_package_mapping", "package_key"):
        db.execute("UPDATE m_asset_package SET version=?,pack_num="
                   "(SELECT COUNT(*) FROM m_asset_package_mapping WHERE package_key='main') WHERE package_key='main'",
                   (secrets.token_hex(20),))
    return True


def _references(db, refs):
    # Check remaining records, including numbered deck slots and tower stages.
    for table, in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        quoted = '"' + table.replace('"', '""') + '"'
        for _, column, *_ in db.execute(f"PRAGMA table_info({quoted})"):
            for pattern, values in refs.items():
                if not values or not re.fullmatch(pattern, column):
                    continue
                marks = ",".join("?" * len(values))
                if db.execute(f'SELECT 1 FROM {quoted} WHERE "{column}" IN ({marks}) LIMIT 1', tuple(values)).fetchone():
                    raise ValueError(USED)


def _check_files(record, retry):
    owned = set()
    charts = set()
    for tables in record["databases"].values():
        owned.update(_values(tables, "m_asset_pack", "pack_name"))
        charts.update(str(i) + ".json" for i in _values(tables, "m_live_difficulty", "live_difficulty_id"))
    if owned & store.imported_packs():
        raise ValueError(USED)
    # A JP-only card can share a physical pack with a later GL install.
    for catalog in Path("assets/db").glob("*/asset_?_*.db"):
        if str(catalog) not in record["databases"] and owned:
            with store.database(str(catalog)) as db:
                marks = ",".join("?" * len(owned))
                if db.execute(f"SELECT 1 FROM m_asset_pack WHERE pack_name IN ({marks}) LIMIT 1", tuple(owned)).fetchone():
                    raise ValueError(USED)
    paths = []
    # Legacy DB backups do not establish who created the loose files.
    # Validate their contents on removal too, without scheduling deletion.
    if "preserved" in record:
        if record["files"] or not record["preserved"] or record["kind"] not in ("card", "live"):
            raise ValueError(CHANGED)
        for stage, name, digest in record["preserved"]:
            if not re.fullmatch(r"[0-9]+\.json" if stage else r"[a-zA-Z0-9_-]+", name):
                raise ValueError(CHANGED)
            folder = Path("assets/stages" if stage else store.pack_folder())
            path = folder / name
            if folder.is_symlink() or path.is_symlink() or not path.is_file() or store.digest(path) != digest:
                raise ValueError(CHANGED)
    for stage, name, digest in record["files"]:
        if name not in (charts if stage else owned) or not re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.json)?", name):
            raise ValueError(CHANGED)
        folder = Path("assets/stages" if stage else store.pack_folder())
        if not stage and record["kind"] == "clone":
            if not re.fullmatch(r"mvstudio_[a-f0-9]{16}_[a-f0-9]{12}", name):
                raise ValueError(CHANGED)
            folder = Path("static")
        path = folder / name
        if path.is_symlink() or folder.is_symlink():
            raise ValueError(CHANGED)
        if retry and not path.exists():
            continue
        if not path.is_file() or store.digest(path) != digest:
            raise ValueError(CHANGED)
        paths.append((path, digest))
    return paths


def check_previous_banner(db, record):
    """A recovered receipt must never restore a reference to a missing card."""
    if record["gacha"]:
        _, before, _ = record["gacha"]
        for appeal in json.loads(before)["gacha_appeals"]:
            prior = appeal["card_master_id"]
            if (type(prior) is not int or prior == record["id"] or
                    not db.execute("SELECT 1 FROM m_card WHERE id=?", (prior,)).fetchone()):
                raise ValueError(CHANGED)


def _prepare(record, retry):
    refs = {}
    for path, tables in record["databases"].items():
        _tables(path)
        with store.database(path) as db:
            changed = _delete_rows(db, path, tables, retry)
            if "preserved" in record and path == "assets/db/jp/masterdata.db":
                check_previous_banner(db, record)
            if path == "serverdata.db" and record["gacha"]:
                key, before, after = record["gacha"]
                row = db.execute("SELECT client_gacha FROM s_gacha WHERE gacha_master_id=?", (key,)).fetchone()
                if row != (after if changed else before,):
                    raise ValueError(CHANGED)
                if changed:
                    db.execute("UPDATE s_gacha SET client_gacha=? WHERE gacha_master_id=?", (before, key))
        if path.endswith("/masterdata.db"):
            for name, column in (("live", "live_id"), ("live_difficulty", "live_difficulty_id"),
                                 ("mission", "id"), ("emblem", "id"), ("card", "id"),
                                 ("suit", "id"), ("story_side", "id")):
                pattern = rf"(?:\w+_)?{name}_(?:(?:m|master)_)?id(?:_\d+)?"
                refs.setdefault(pattern, set()).update(_values(tables, "m_" + name, column))
            if record["kind"] == "clone":
                changes = record["overrides"]
                sheets = set()
                for key in ("bgm_path", "chorus_bgm_path"):
                    if key in changes:
                        sheets.update(_values(tables, "m_live", key))
                refs[r"(?:chorus_)?bgm_path"] = sheets
                for key in ("music_id", "jacket_asset_path"):
                    if key in changes:
                        refs[key] = _values(tables, "m_live", key)
                refs[r"(?:name|copyright)"] = {value for key in ("name", "copyright") if key in changes
                                                for value in _values(tables, "m_live", key)}
                refs["live_daily_id"] = _values(tables, "m_live_daily", "id")
                refs["difficulty_const_master_id"] = _values(tables, "m_live_difficulty_const", "id")
                refs["difficulty_id"] = _values(tables, "m_live_difficulty", "live_difficulty_id")
            else:
                for column in ("music_id", "bgm_path", "chorus_bgm_path", "jacket_asset_path"):
                    refs.setdefault(column, set()).update(_values(tables, "m_live", column))
            refs.setdefault("model_asset_path", set()).update(_values(tables, "m_suit", "model_asset_path"))
    if record["kind"] == "clone":
        # The two regions share one directory of stage files.
        for other in Path("assets/db").glob("*/masterdata.db"):
            if other.as_posix() not in record["databases"]:
                with store.database(str(other)) as db:
                    for stage, name, _ in record["files"]:
                        if stage and db.execute("SELECT 1 FROM m_live_difficulty WHERE live_difficulty_id=?",
                                                (Path(name).stem,)).fetchone():
                            raise ValueError(USED)
    with store.database("userdata.db") as db:
        _references(db, refs)
    for path, tables in record["databases"].items():
        with store.database(path) as db:
            if record["kind"] == "clone" and "m_asset_package" in tables:
                _references(db, {"package_key": _values(tables, "m_asset_package", "package_key")})
            if "m_asset_pack" in tables:
                _references(db, {r"(?:\w+_)?pack_name": _values(tables, "m_asset_pack", "pack_name")})
            if path.endswith("/masterdata.db") or path == "serverdata.db":
                _references(db, refs)
    return _check_files(record, retry)


def _remove(token, retry=False, cancelled=lambda: False):
    try:
        files = _prepare(_read(token), retry)
        if cancelled():
            return CANCELLED
        store.commit_removal(token)
        for path, digest in files:
            if path.is_symlink() or store.digest(path) != digest:
                raise ValueError(CHANGED)
            path.unlink()
        store._forget()
        _path(token).unlink()
        return DONE
    finally:
        store.undo()


def resume(token):
    _remove(token, retry=True)


def run(job, params):
    lang = getattr(job, "lang", None)
    token = params.get("installation")
    try:
        _read(token)
        if job.should_stop():
            return i18n.tr(CANCELLED, lang)
        with installation_server(job.log, stop=True, restart=False), guard("."):
            if store.recover() == "remove:" + token:
                return i18n.tr(DONE, lang)
            if params.get("backup") is not False:
                job.log(run_backup(job, {"stop_server": False}))
            return i18n.tr(_remove(token, cancelled=job.should_stop), lang)
    except ValueError as error:
        raise ValueError(i18n.tr(str(error), lang)) from error
