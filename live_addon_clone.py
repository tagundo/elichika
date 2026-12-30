"""Install a data-only Live Addon using an already installed live as its base."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3

from database_maintenance import guard
from live_addon_clone_inputs import load_reuse_payloads, read_reuse_config
from live_install_core import encrypt_bytes
import mv_studio_manage as catalogs
from mv_studio_native_assets import pack_publication, unique_key


_BASIC_CHARTS = {10: "easy", 20: "normal", 30: "hard"}
_TEXT_FIELDS = {"name": "music_name", "copyright": "music_copyright_name"}
_LIVE_CHILDREN = {"m_live_mv": "live_id", "m_live_movie": "live_id", "m_live_visible_definition": "live_m_id"}
_MAX_DIFFICULTY = 2**31 - 1


def _region(root, base_id, option):
    choices = (option,) if option else ("gl", "jp")
    for region in choices:
        master = catalogs._regional_root(root, region) / "masterdata.db"
        if master.is_file():
            with closing(catalogs._connect(master, "ro")) as db:
                if db.execute("SELECT 1 FROM m_live WHERE live_id=?", (base_id,)).fetchone():
                    return region
    scope = f"the {option.upper()} catalog" if option else "the installed game catalogs"
    raise ValueError(f"Base live {base_id} was not found in {scope}.")


def _difficulty_ids(difficulties, live_id):
    used = set()
    result = {}
    offsets = {row["live_difficulty_id"] % 1000 for row in difficulties}
    fallback = (offset for offset in range(1, 1000) if offset not in offsets)
    for row in difficulties:
        old_id = row["live_difficulty_id"]
        offset = old_id % 1000
        if offset in used:
            offset = next(fallback, 1000)
        if offset >= 1000 or live_id * 1000 + offset > _MAX_DIFFICULTY:
            raise ValueError("This live ID cannot hold all of the base song's difficulty IDs.")
        used.add(offset)
        result[old_id] = live_id * 1000 + offset
    return result


def _choose_id(db, root, region, requested, difficulties):
    other = catalogs._regional_root(root, "jp" if region == "gl" else "gl") / "masterdata.db"
    # The stage JSON directory is shared by regions. Reserve IDs already used
    # in either region so a clone cannot take ownership of another chart.
    occupied = {row[0] for row in db.execute("SELECT live_id FROM m_live UNION SELECT live_id FROM m_live_difficulty")}
    if other.is_file():
        with closing(catalogs._connect(other, "ro")) as read:
            occupied.update(row[0] for row in read.execute(
                "SELECT live_id FROM m_live UNION SELECT live_id FROM m_live_difficulty"))
    folder = catalogs._stages_dir(root)
    for live_id in (requested,) if requested is not None else range(99000, 100000):
        if live_id in occupied:
            continue
        ids = _difficulty_ids(difficulties, live_id)
        values = tuple(ids.values())
        marks = catalogs._marks(values)
        paths = (folder / f"{item}.json" for item in values)
        if not (any(path.exists() or path.is_symlink() for path in paths)
                or db.execute(f"SELECT 1 FROM m_live_difficulty WHERE live_difficulty_id IN ({marks})", values).fetchone()
                or db.execute(f"SELECT 1 FROM m_live_difficulty_const WHERE id IN ({marks})", values).fetchone()):
            return live_id, ids
    raise ValueError("The requested live ID or one of its chart files is already in use." if requested else
                     "No automatic live ID is available. Set id_live in the reuse configuration.")


def _chart_inputs(root, difficulties, overrides):
    stages = catalogs._stages_dir(root)
    charts = {}
    remaining = dict(overrides)
    for row in difficulties:
        source_id = row["live_difficulty_id"]
        exact = remaining.pop(source_id, None)
        role = _BASIC_CHARTS.get(row["live_difficulty_type"])
        named = overrides.get(role)
        if role in remaining:
            remaining.pop(role)
        if named is not None:
            matches = sum(item["live_difficulty_type"] == row["live_difficulty_type"] for item in difficulties)
            if exact is not None or matches != 1:
                raise ValueError("Choose an exact base difficulty ID for a chart override with multiple matches.")
        chart = exact if exact is not None else named
        if chart is None:
            path = stages / f"{source_id}.json"
            if path.is_file():
                try:
                    chart = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    raise ValueError(f"Cannot read the base chart for difficulty {source_id}.") from exc
        if chart is not None and (not isinstance(chart, dict) or not isinstance(chart.get("live_notes"), list)):
            raise ValueError(f"Difficulty {source_id} needs a chart with a live_notes list.")
        charts[source_id] = chart
    if remaining:
        raise ValueError("A chart override does not match a difficulty in the base live.")
    return charts


def _localized(db, region, config, source, live_id):
    changes = {}
    for column, option in _TEXT_FIELDS.items():
        values = {lang: config[f"{option}_{lang}"] for lang in catalogs.REGIONS[region] if f"{option}_{lang}" in config}
        if not values:
            continue
        key, prior = f"elichika_live_addon_{live_id}_{column}", source[column]
        for lang in catalogs.REGIONS[region]:
            schema = f"dictionary_{lang}"
            if lang in values:
                text = values[lang]
            elif isinstance(prior, str) and prior.startswith(("k.", "m.")):
                row = db.execute(f"SELECT message FROM {schema}.m_dictionary WHERE id=?", (prior[2:],)).fetchone()
                text = row[0] if row is not None else None
            else:
                text = prior
            if text is not None:
                db.execute(f"INSERT INTO {schema}.m_dictionary (id,message) VALUES (?,?)", (key, text))
        changes[column] = f"k.{key}"
    return changes


def _publish_overrides(db, region, streams, publish, source, *, jacket_key=None):
    changes, packs, assets = {}, {}, {}
    for role, column in (("music", "bgm_path"), ("preview", "chorus_bgm_path")):
        part = streams[role]
        if part is None:
            continue
        sheet = part["sheet"]
        if not catalogs._sheet_free(db, region, sheet):
            raise ValueError(f"The cue sheet {sheet} already belongs to a live. Use a new cue name for the override.")
        if role == "music":
            music = catalogs._MUSIC_SHEET.fullmatch(sheet)
            if music is None or not int(music[1]):
                raise ValueError("The replacement music ACB must use a new music_XXXX cue name.")
            music_id = int(music[1])
            if db.execute("SELECT 1 FROM m_live WHERE music_id=?", (music_id,)).fetchone():
                raise ValueError(f"Music ID {music_id} is already in use. Use a new cue name for the override.")
            changes["music_id"] = music_id
        acb = publish(part["acb"])
        awb = publish(part["awb"]) if part["awb"] is not None else None
        assets[role] = {"acb": acb, "awb": awb}
        packs.update(pair for pair in (acb, awb) if pair is not None)
        catalogs._sound_rows(db, region, sheet, assets[role])
        changes[column] = sheet
    if streams["thumbnail"] is not None:
        key = jacket_key or unique_key(db, catalogs._asset_schemas(region))
        published = {data: publish(encrypt_bytes(data)) for data in dict.fromkeys(streams["thumbnail"].values())}
        assets["thumbnail"] = {platform: published[data] for platform, data in streams["thumbnail"].items()}
        packs.update(published.values())
        for schema in catalogs._asset_schemas(region):
            jacket = assets["thumbnail"].get(catalogs._platform(schema))
            if jacket is not None:
                catalogs._jacket_rows(db, region, key, jacket, schemas=(schema,))
                continue
            # Both games share the song list, so the game without a file of its own shows the jacket of the base song.
            for row in db.execute(f"SELECT * FROM {schema}.texture WHERE asset_path=?", (source["jacket_asset_path"],)).fetchall():
                catalogs._insert(db, f"{schema}.texture", row, asset_path=key)
        changes["jacket_asset_path"] = key
    return changes, packs, assets


def _copy_package(db, schema, base_key, new_key, replaced=(), extras=()):
    if any(db.execute(f"SELECT 1 FROM {schema}.{table} WHERE package_key=? LIMIT 1", (new_key,)).fetchone()
           for table in ("m_asset_package", "m_asset_package_mapping")):
        raise ValueError(f"The package {new_key} already exists in {schema}. Choose a different id_live.")
    catalogs._rebuild_package(db, schema, base_key, new_key, replaced, extras)


def _packages(db, region, source, live_id, assets):
    old_music, new_music = f"music:{source['live_id']}", f"music:{live_id}"
    for schema in catalogs._asset_schemas(region):
        replaced, extras, main = set(), [], {}
        music = assets.get("music")
        if music is not None:
            sheet = source["bgm_path"]
            original = db.execute(f"SELECT * FROM {schema}.m_asset_sound WHERE sheet_name=?", (sheet,)).fetchone()
            if original is None:
                raise ValueError(f"The base live's audio is missing in {schema}.")
            for kind in ("acb", "awb"):
                previous = original[f"{kind}_pack_name"]
                if previous and previous != "0" and source["chorus_bgm_path"] != sheet and catalogs._stock_pack_exclusive(
                        db, schema, previous, "m_asset_sound", "sheet_name", sheet):
                    replaced.add(previous)
                if music[kind] is not None:
                    name, size = music[kind]
                    extras.append((name, size, catalogs._category(db, schema, old_music, previous, 0)))
        _copy_package(db, schema, old_music, new_music, replaced, extras)
        if "preview" in assets:
            main.update({name: (size, 6) for name, size in filter(None, assets["preview"].values())})
        jacket = assets.get("thumbnail", {}).get(catalogs._platform(schema))
        if jacket is not None:
            main[jacket[0]] = (jacket[1], 8)
        catalogs._sync_main(db, schema, main, ())
        prefix = f"live_movie:{source['live_id']}_"
        for (package,) in db.execute(f"SELECT package_key FROM {schema}.m_asset_package WHERE package_key GLOB ?",
                                     (prefix + "*",)):
            movie = f"live_movie:{live_id}_{package[len(prefix):]}"
            _copy_package(db, schema, package, movie)


def _clone_dailies(db, base_id, live_id, ids):
    if not catalogs._table_exists(db, "main", "m_live_daily"):
        return
    dailies = db.execute("SELECT * FROM m_live_daily WHERE live_id=? ORDER BY id", (base_id,)).fetchall()
    if not dailies:
        return
    next_id, = db.execute("SELECT COALESCE(MAX(id),0)+1 FROM m_live_daily").fetchone()
    for new_id, daily in enumerate(dailies, start=next_id):
        catalogs._insert(db, "m_live_daily", daily, id=new_id, live_id=live_id)
        for row in db.execute("SELECT * FROM m_live_daily_difficulty WHERE live_daily_id=?", (daily["id"],)):
            catalogs._insert(db, "m_live_daily_difficulty", row, live_daily_id=new_id,
                             live_difficulty_id=ids[row["live_difficulty_id"]])


def _clone_charts(db, root, region, live_id, source, ids, charts, config, created, log):
    stages = catalogs._stages_dir(root)
    for row in source:
        old = row["live_difficulty_id"]
        new = ids[old]
        changes = {"live_id": live_id, "live_difficulty_id": new}
        if "attribute_live" in config:
            changes["default_attribute"] = config["attribute_live"]
        const = db.execute("SELECT * FROM m_live_difficulty_const WHERE id=?", (row["difficulty_const_master_id"],)).fetchone()
        if const is not None:
            catalogs._insert(db, "m_live_difficulty_const", const, id=new)
            changes["difficulty_const_master_id"] = new
        catalogs._insert(db, "m_live_difficulty", row, **changes)
        gimmicks = catalogs._clone_children(db, old, new)
        for schema in catalogs._dictionary_schemas(region):
            prefix = f"live_detail_wave_mission_{old}_"
            for item in db.execute(f"SELECT id,message FROM {schema}.m_dictionary WHERE id GLOB ?", (prefix + "*",)):
                key = f"live_detail_wave_mission_{new}_" + item["id"][len(prefix):]
                db.execute(f"INSERT INTO {schema}.m_dictionary (id,message) VALUES (?,?)", (key, item["message"]))
        chart = charts[old]
        if chart is None:
            log(f"Difficulty {old} has no local chart. The clone has no chart for this difficulty.")
            continue
        chart["live_difficulty_id"] = new
        catalogs._renumber_stage_gimmicks(chart, gimmicks)
        catalogs._write_stage(stages, new, chart, created)
    catalogs._fsync_dir(stages)


def _write_clone(db, root, zip_path, region, parsed, source, difficulties, live_id, ids,
                 charts, streams, publish, created, log, *, jacket_key=None):
    """Use the same row and file generation for a real install and isolated receipt replay."""
    base_id = parsed["base_live_id"]
    from adminui.tools import addon_remove
    addon_remove.track_clone(db, root)
    changes, packs, overrides = _publish_overrides(db, region, streams, publish, source, jacket_key=jacket_key)
    changes.update(_localized(db, region, parsed, source, live_id))
    group = parsed.get("member_group_live", source["member_group"])
    order, = db.execute("SELECT COALESCE(MAX(display_order),0)+1 FROM m_live").fetchone()
    catalogs._insert(db, "m_live", source, live_id=live_id, member_group=group, display_order=order, **changes)
    for table, column in _LIVE_CHILDREN.items():
        if catalogs._table_exists(db, "main", table):
            rows = db.execute(f"SELECT * FROM {table} WHERE {column}=?", (base_id,)).fetchall()
            for row in rows:
                catalogs._insert(db, table, row, **{column: live_id})
    _packages(db, region, source, live_id, overrides)
    catalogs._sync_pack_rows(db, region, packs)
    _clone_charts(db, root, region, live_id, difficulties, ids, charts, parsed, created, log)
    _clone_dailies(db, base_id, live_id, ids)
    addon_remove.save_clone(db, root, live_id, base_id, zip_path, created, packs, changes)
    catalogs._fsync_dir(root / addon_remove.HISTORY)


def install_reused_live(root, zip_path, *, base_live_id=None, config=None, backup=True, log=print):
    """Create a separate live using its base's charts, MV slots and shared assets by default."""
    root = Path(root).resolve(strict=True)
    parsed = read_reuse_config(zip_path, base_live_id=base_live_id)
    if parsed is None:
        raise ValueError("Choose a base live ID for this Live Addon.")
    if config is not None and config != parsed:
        raise ValueError("The Live Addon settings changed before installation.")
    streams = load_reuse_payloads(zip_path, parsed)
    base_id = parsed["base_live_id"]
    created = []
    with guard(root):
        region = _region(root, base_id, parsed.get("region"))
        try:
            with pack_publication(root) as publish, catalogs._write_master(root, region, catalogs=True) as db:
                source = db.execute("SELECT * FROM m_live WHERE live_id=?", (base_id,)).fetchone()
                difficulties = db.execute("SELECT * FROM m_live_difficulty WHERE live_id=? ORDER BY live_difficulty_id",
                                          (base_id,)).fetchall()
                if not difficulties:
                    raise ValueError(f"Base live {base_id} has no installed difficulties in {region.upper()}.")
                live_id, ids = _choose_id(db, root, region, parsed.get("id_live"), difficulties)
                charts = _chart_inputs(root, difficulties, streams["charts"])
                log(f"Copying {region.upper()} live {base_id} to live {live_id}")
                snapshot = None
                if backup:
                    name = catalogs._operation_name(root, "reuse", live_id)
                    snapshot = catalogs._backup(root, name, region, db)
                    log(f"Backup: {snapshot}")
                _write_clone(db, root, zip_path, region, parsed, source, difficulties, live_id, ids,
                             charts, streams, publish, created, log)
        except BaseException:
            for path in created:
                path.unlink(missing_ok=True)
            raise
    log(f"Installed {region.upper()} live {live_id}")
    return {"liveId": live_id, "baseLiveId": base_id, "region": region, "difficultyIds": list(ids.values()),
            "backup": str(snapshot) if snapshot is not None else None, "notes": streams.get("notes", [])}
