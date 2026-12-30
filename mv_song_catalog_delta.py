"""Export and apply a scoped GL MV registration as atomic SQLite row changes."""

from base64 import b64decode, b64encode
from collections import Counter
from contextlib import closing
from hashlib import file_digest
import json
from math import isfinite
from pathlib import Path
import re
import sqlite3

import mv_song_ledger
import mv_studio_manage
from mv_studio_native_assets import MAX_JACKET_BYTES


SCHEMA = "elichika.gl-mv-catalog-row-delta/1"
MAX_PREDECESSORS = 12
_MASTER = "masterdata.db"
_SONGS = "_elichika_mv_studio_song"
_NEW_TABLE = (
    f"CREATE TABLE main.{_SONGS} (live_id INTEGER PRIMARY KEY, source_live_id INTEGER NOT NULL, "
    "asset_3d_id INTEGER NOT NULL, title TEXT NOT NULL, schema_version INTEGER, template_asset_id INTEGER, "
    "credit TEXT, revision INTEGER, updated_at INTEGER, owned TEXT, fingerprints TEXT)"
)
_MASTER_TABLES = frozenset({
    _SONGS, "m_live", "m_live_3d_asset", "m_live_stage", "m_live_mv", "m_live_member_mapping", "m_suit",
    "m_live_visible_definition",
    "m_live_difficulty", "m_live_difficulty_const", "m_live_difficulty_gimmick", "m_live_difficulty_mission",
    "m_live_difficulty_note_gimmick", "m_live_note_wave_gimmick_group", "m_live_evaluation_drop",
    "m_live_difficulty_illust", "m_live_difficulty_override_member_mapping", "m_live_playable_setting",
})
_ASSET_TABLES = frozenset({
    "live_timeline", "live_timeline_dependency", "live_prop_skeleton", "live_prop_skeleton_dependency",
    "m_asset_pack", "m_asset_package", "m_asset_package_mapping", "m_asset_sound", "stage", "stage_dependency",
    "member_model", "member_model_dependency", "stage_effect", "texture",
})
_SUPPORTED = {_MASTER: _MASTER_TABLES}
for _language in ("en", "ko", "zh"):
    _SUPPORTED[f"dictionary_{_language}_k.db"] = frozenset({"m_dictionary"})
    for _platform in ("a", "i"):
        _SUPPORTED[f"asset_{_platform}_{_language}.db"] = _ASSET_TABLES
IOS_CATALOGS = frozenset(name for name in _SUPPORTED if name.startswith("asset_i_"))
UNITY_TABLES = frozenset({"live_timeline", "stage", "stage_effect", "live_prop_skeleton", "member_model"})
_ROLLBACK_JOURNALS = {"delete", "truncate", "persist"}
_MAX_ROWS = 512
_MAX_MEMBER_SLOTS = 10
# Stock GL models have at most 11 direct dependencies and their suit packages
# have at most 10 mappings. Allow the private model as an additional mapping.
_MAX_COSTUME_DEPENDENCIES = 16
_MAX_COSTUME_PACKAGE_MAPPINGS = 16
_MAX_COSTUME_CATALOG_ROWS = 3 + _MAX_COSTUME_DEPENDENCIES + _MAX_COSTUME_PACKAGE_MAPPINGS
_PACK_NAME = re.compile(r"mvstudio_[0-9a-f]{16}_[0-9a-f]{12}\Z")
_STAGE_EFFECT_KEY = re.compile(r"mvstagefx_[0-9a-f]{16}\Z")
_JACKET_KEY = re.compile(r"[0-9a-f]{8}\Z")
_STOCK_NAME = re.compile(r"[0-9a-z]{6}\Z")
_PACKAGE_VERSION = re.compile(r"[0-9a-f]{40}\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_RECEIPTS = "_elichika_mv_song_pack_receipt"
_MV_DECK_TABLES = ("u_live_mv_deck", "u_live_mv_deck_custom")
# Every player table that saves a costume ID (userdata/database/init.go): MV decks of all songs,
# live decks, HOME costumes, last-play decks ([card, costume, ...] JSON) and ownership.
_PLAYER_COSTUME_TABLES = (*_MV_DECK_TABLES, "u_live_deck", "u_member", "u_last_play_live_difficulty_deck", "u_suit")
_RETIRED_COSTUME_NOT_OWNED = ("A player owns neither the original costume nor the member's first costume, so a costume "
                              "this MV update retires cannot be replaced.")
_MV_DECK_SCHEMA = "mv_userdata"
_LEGACY_RECEIPTS = {93000: {
    "96720cc24cffaa61cdcfec175583d6968fac2999f317b79a714b862a1913dda6",
    "09a18479aa94417f268a76e1d56c44cf9686366a38377bc1f9ef898fb30898f0",
}}
_MAIN_COLUMNS = ["package_key", "version", "pack_num"]
_PACK_FIELDS = ("pack_name", "acb_pack_name", "awb_pack_name", "metapack_name")
_PACK_TABLES = ("live_timeline", "stage", "stage_effect", "live_prop_skeleton", "m_asset_sound", "m_asset_package_mapping",
                "member_model", "texture")
_CHARTLESS_MV = (93000, 9300001)
_CHARTLESS_ADVANCED = 93000301
# Only the 0540 package may carry its aliases. Every other MV-only song gets them from
# mv_studio_manage.sync_difficulty_aliases when it is installed and at each server start.
_CHARTLESS_TYPES = mv_studio_manage.difficulty_alias_ids(_CHARTLESS_MV[0])


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _quote(identifier):
    _require(isinstance(identifier, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", identifier),
             "Invalid SQLite catalog identifier.")
    return '"' + identifier + '"'


def _catalog(root, filename):
    path = Path(root).resolve(strict=True) / "assets/db/gl" / filename
    _require(path.is_file() and path.resolve() == path,
             f"Missing or linked GL catalog: {filename}")
    return path


def _digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _connect(path, mode):
    return sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True, isolation_level=None, timeout=15)


def _table_definitions(connection, schema):
    query = (f"SELECT name,sql FROM {_quote(schema)}.sqlite_schema "
             "WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    return dict(connection.execute(query))


def _columns(connection, schema, table):
    pragma = f"PRAGMA {_quote(schema)}.table_info({_quote(table)})"
    info = list(connection.execute(pragma))
    names = [row[1] for row in info]
    key = [row[1] for row in sorted((row for row in info if row[5]), key=lambda row: row[5])]
    _require(names and key, f"The GL table has no explicit primary key: {table}")
    return names, key


def _encoded(row):
    if row is None:
        return None
    return [{"blob": b64encode(value).decode("ascii")} if isinstance(value, bytes) else value for value in row]


def _decoded(row, width):
    if row is None:
        return None
    _require(isinstance(row, list) and len(row) == width, "Invalid row delta width.")
    result = []
    for value in row:
        if isinstance(value, dict) and set(value) == {"blob"} and isinstance(value["blob"], str):
            value = b64decode(value["blob"], validate=True)
        _require(value is None or type(value) in (int, float, str, bytes)
                 and (type(value) is not float or isfinite(value))
                 and (type(value) is not int or -2**63 <= value < 2**63), "Invalid SQLite value in a row delta.")
        result.append(value)
    return tuple(result)


def _key(row, indexes):
    key = tuple(row[index] for index in indexes)
    _require(None not in key, "A row delta has a NULL primary key.")
    return key


def _by_key(result, indexes, table):
    keyed = {}
    for row in result:
        key = _key(row, indexes)
        _require(key not in keyed, f"Ambiguous change for one primary key in {table}.")
        keyed[key] = row
        _require(len(keyed) <= _MAX_ROWS, f"The {table} changes exceed the scoped MV size.")
    return keyed


def _read_changes(connection, filename):
    before = _table_definitions(connection, "main")
    after = _table_definitions(connection, "changed")
    new_tables = after.keys() - before.keys()
    _require(not (before.keys() - after.keys()) and
             (not new_tables or filename == _MASTER and new_tables == {_SONGS}),
             f"Unexpected schema changes in {filename}.")
    tables = {}
    for table, definition in sorted(after.items()):
        created = table in new_tables
        target = f"changed.{_quote(table)}"
        if created:
            removed = []
            added = list(connection.execute(f"SELECT * FROM {target} LIMIT ?", (_MAX_ROWS + 1,)))
        else:
            _require(definition == before[table], f"Unexpected schema change in {filename}/{table}.")
            source = f"main.{_quote(table)}"
            removed = list(connection.execute(
                f"SELECT * FROM {source} EXCEPT SELECT * FROM {target} LIMIT ?", (_MAX_ROWS + 1,)))
            added = list(connection.execute(
                f"SELECT * FROM {target} EXCEPT SELECT * FROM {source} LIMIT ?", (_MAX_ROWS + 1,)))
        if not (removed or added):
            continue
        _require(table in _SUPPORTED[filename], f"Unrelated changed table in {filename}: {table}")
        names, pk = _columns(connection, "changed", table)
        if not created:
            _require((names, pk) == _columns(connection, "main", table),
                     f"Changed GL column or primary key layout: {filename}/{table}")
        indexes = [names.index(column) for column in pk]
        old, new = (_by_key(rows, indexes, table) for rows in (removed, added))
        rows = [[_encoded(old.get(key)), _encoded(new.get(key))] for key in sorted(old.keys() | new.keys(), key=repr)]
        tables[table] = {"columns": names, "primaryKey": pk, "rows": rows}
    return tables


def export_delta(base: Path, modified: Path) -> dict:
    """Read a pinned baseline and a prepared MV fixture without changing either."""
    base, modified = Path(base), Path(modified)
    receipt = modified / "registration.json"
    hashes = json.loads(receipt.read_text())["sourceCatalogSha256"] if receipt.is_file() else None
    catalogs = {}
    for filename in _SUPPORTED:
        old, new = _catalog(base, filename), _catalog(modified, filename)
        fingerprint = _digest(old)
        _require(hashes is None or hashes.get(filename) == fingerprint, f"Baseline does not match {filename}.")
        if fingerprint == _digest(new):
            continue
        with closing(_connect(old, "ro")) as connection:
            connection.execute("ATTACH DATABASE ? AS changed", (new.as_uri() + "?mode=ro",))
            tables = _read_changes(connection, filename)
        if tables:
            catalogs[filename] = tables
    _require(_MASTER in catalogs, "The fixture has no GL song registration delta.")
    result = {"format": SCHEMA, "catalogs": catalogs}
    validate_delta(result)
    return result


def _structure(delta):
    _require(isinstance(delta, dict) and set(delta) == {"format", "catalogs"} and delta["format"] == SCHEMA
             and isinstance(delta["catalogs"], dict), "Invalid GL MV catalog delta.")
    catalogs = delta["catalogs"]
    _require(_MASTER in catalogs and not catalogs.keys() - _SUPPORTED.keys(), "Unexpected GL catalog in MV delta.")
    count = 0
    for filename, tables in catalogs.items():
        _require(isinstance(tables, dict) and tables and not tables.keys() - _SUPPORTED[filename],
                 f"Unexpected GL table in {filename}.")
        for table, entry in tables.items():
            _require(isinstance(entry, dict) and set(entry) == {"columns", "primaryKey", "rows"},
                     f"Invalid row delta for {filename}/{table}.")
            columns, pk, rows = (entry[key] for key in ("columns", "primaryKey", "rows"))
            _require(isinstance(columns, list) and columns and isinstance(pk, list) and pk
                     and isinstance(rows, list) and rows and len(rows) <= _MAX_ROWS,
                     f"Invalid schema or row count for {filename}/{table}.")
            for column in (*columns, *pk):
                _quote(column)
            _require(len(set(columns)) == len(columns) and len(set(pk)) == len(pk)
                     and not (set(pk) - set(columns)), f"Invalid primary key layout for {filename}/{table}.")
            count += len(rows)
    declared_suits = len(catalogs[_MASTER].get("m_suit", {}).get("rows", ()))
    asset_catalogs = sum(filename.startswith("asset_") for filename in catalogs)
    # Bound work before decoding rows. Only structurally valid, owned costume
    # rows will actually be deducted from the original limit in _validated.
    _require(declared_suits <= _MAX_MEMBER_SLOTS
             and count <= _MAX_ROWS + declared_suits * (1 + asset_catalogs * _MAX_COSTUME_CATALOG_ROWS),
             "The MV catalog delta exceeds its row limit.")
    return catalogs, count


def _fresh_rows(catalogs):
    """Reject edits to existing game rows except the derived main summary."""
    files, main_headers = {}, {}
    for filename, tables in catalogs.items():
        records = {}
        for table, entry in tables.items():
            columns = entry["columns"]
            indexes = [columns.index(column) for column in entry["primaryKey"]]
            rows, seen = [], set()
            for pair in entry["rows"]:
                _require(isinstance(pair, list) and len(pair) == 2, f"Invalid old/new row in {filename}/{table}.")
                old, new = (_decoded(row, len(columns)) for row in pair)
                _require(new is not None, f"Fresh MV packages cannot delete a row from {filename}/{table}.")
                key = _key(new, indexes)
                _require(key not in seen, f"Duplicate row identity in {filename}/{table}.")
                seen.add(key)
                if old is not None:
                    _require(filename.startswith("asset_") and table == "m_asset_package"
                             and columns == _MAIN_COLUMNS and old[0] == new[0] == "main"
                             and all(isinstance(row[1], str) and _PACKAGE_VERSION.fullmatch(row[1])
                                     and type(row[2]) is int and row[2] >= 0 for row in (old, new)),
                             f"Fresh MV packages cannot update an existing row in {filename}/{table}.")
                    main_headers[filename] = new[2] - old[2]
                else:
                    rows.append(dict(zip(columns, new)))
            records[table] = rows
        files[filename] = records
    return files, main_headers


def _one(tables, table):
    values = tables.get(table, ())
    _require(len(values) == 1, f"The catalog delta needs exactly one registered {table} row.")
    return values[0]


def _positive(value):
    return type(value) is int and 0 < value < 2**31


def _managed(value):
    return isinstance(value, str) and _PACK_NAME.fullmatch(value) is not None


def _stock(value):
    return isinstance(value, str) and _STOCK_NAME.fullmatch(value) is not None


def _pack_references(tables):
    for table in _PACK_TABLES:
        for row in tables.get(table, ()):
            for field in _PACK_FIELDS:
                if row.get(field) not in (None, "", "0"):
                    yield table, row[field]


def standalone_difficulty_aliases(advanced):
    """Clone the Advanced row for the two stock 0540 MV selector slots (mv_studio_manage.difficulty_aliases)."""
    expected = {"live_id": _CHARTLESS_MV[0], "live_3d_asset_master_id": _CHARTLESS_MV[1],
                "live_difficulty_id": _CHARTLESS_ADVANCED, "live_difficulty_type": 30,
                "difficulty_const_master_id": _CHARTLESS_ADVANCED}
    _require(all(advanced.get(key) == value for key, value in expected.items()) and
             {"skip_master_id", "autoplay_requirement_id", "is_count_target"} <= advanced.keys(),
             "The standalone 0540 difficulty aliases require the original Advanced chart.")
    return mv_studio_manage.difficulty_aliases(advanced)


def _chartless_difficulties(song_id, asset_id, difficulties):
    if (song_id, asset_id) != _CHARTLESS_MV:
        return set()
    rows = {row["live_difficulty_id"]: row for row in difficulties}
    aliases = rows.keys() & _CHARTLESS_TYPES.keys()
    if not aliases:
        return aliases
    _require(len(difficulties) == 3 and rows.keys() == {_CHARTLESS_ADVANCED, *_CHARTLESS_TYPES},
             "The standalone 0540 catalog must include the exact two difficulty aliases and original chart.")
    expected = standalone_difficulty_aliases(rows[_CHARTLESS_ADVANCED])
    _require(all(_same(tuple(rows[key].values()), tuple(expected[key].values())) for key in aliases),
             "A standalone 0540 difficulty alias differs from its original Advanced chart.")
    return aliases


def _member_suits(master, song_id):
    """Only allow a cloned costume assigned to a member slot of this MV."""
    mappings = master.get("m_live_member_mapping", ())
    result = {}
    for suit in master.get("m_suit", ()):
        suit_id = suit.get("id")
        matching = [row for row in mappings if row.get("suit_master_id") == suit_id]
        _require(len(matching) == 1, "A packaged costume must belong to exactly one MV member slot.")
        mapping = matching[0]
        position = mapping.get("position")
        path = f"elichika_mv_suit_{song_id}_{position}"
        _require(type(position) is int and 0 <= position < _MAX_MEMBER_SLOTS
                 and _positive(suit_id) and suit_id == 1_000_000_000 + song_id * 10 + position
                 and _positive(suit.get("member_m_id")) and suit["member_m_id"] == mapping.get("member_master_id")
                 and (suit.get("suit_release_route"), suit.get("suit_release_value")) == (2, 0)
                 and suit.get("model_asset_path") == path and path not in result,
                 "A packaged costume does not match its MV member slot.")
        result[path] = f"suit:{suit_id}"
    return result


def _member_model_packs(filename, tables, suits, mappings, local_packs):
    """Validate each model's scoped download graph and count its own added rows."""
    rows = tables.get("member_model", ())
    models = {row.get("asset_path"): row for row in rows}
    _require(len(models) == len(rows) and models.keys() == suits.keys(),
             f"The costume models do not match the packaged member slots in {filename}.")
    dependencies = tables.get("member_model_dependency", ())
    _require(all(row.get("asset_path") in models and isinstance(row.get("dependency"), str)
                 and row["dependency"] and row["dependency"] not in models
                 for row in dependencies), f"Unrelated costume model dependencies in {filename}.")
    dependency_counts = Counter(row["asset_path"] for row in dependencies)
    _require(all(count <= _MAX_COSTUME_DEPENDENCIES for count in dependency_counts.values()),
             f"A costume model exceeds its dependency row limit in {filename}.")
    scoped_packages = set(suits.values())
    headers = [row for row in tables.get("m_asset_package", ()) if row["package_key"] in scoped_packages]
    _require(len(headers) == len(scoped_packages), f"The costume package headers do not match the slots in {filename}.")
    scoped_packs, mapping_count = set(), 0
    for path, model in models.items():
        pack = model.get("pack_name")
        size, head, key1, key2 = (model.get(field) for field in ("size", "head", "key1", "key2"))
        package = suits[path]
        package_rows = [row for row in mappings if row.get("package_key") == package]
        _require(len(package_rows) <= _MAX_COSTUME_PACKAGE_MAPPINGS,
                 f"A costume package exceeds its mapping row limit in {filename}.")
        _require(_positive(size) and all(type(value) is int for value in (head, key1, key2)) and head >= 0
                 and (_stock(pack) or pack in local_packs and (head, key1, key2) == (0, 0, 0))
                 and all(row.get("category") == 3 and (_stock(row.get("pack_name")) or row.get("pack_name") == pack)
                         for row in package_rows)
                 and any(row["pack_name"] == pack and row["file_size"] >= head + size for row in package_rows)
                 and (not _managed(pack) or all(row["package_key"] == package for row in mappings
                                                if row.get("pack_name") == pack)),
                 f"The member model is outside its costume package in {filename}.")
        if _managed(pack):
            scoped_packs.add(pack)
        mapping_count += len(package_rows)
    return len(models) + len(dependencies) + len(headers) + mapping_count + len(scoped_packs)


def _validated(delta, *, live_id=None, asset_id=None, pack_names=None):
    catalogs, row_count = _structure(delta)
    files, main_headers = _fresh_rows(catalogs)
    master = files[_MASTER]
    registered = _one(master, _SONGS)
    live = _one(master, "m_live")
    asset = _one(master, "m_live_3d_asset")
    song_id, asset_key, music = (live.get("live_id"), asset.get("id"), live.get("music_id"))
    _require(all(_positive(value) for value in (song_id, asset_key, music)) and asset_key == song_id * 100 + 1
             and registered.get("live_id") == live.get("live_member_mapping_id") == song_id
             and registered.get("asset_3d_id") == asset_key and isinstance(asset.get("timeline"), str)
             and (live_id is None or live_id == song_id) and (asset_id is None or asset_id == asset_key),
             "The row delta does not describe the requested new MV song.")

    visible = master.get("m_live_visible_definition", ())
    visible_modes = {"safe_swing_bone": (0, 1), "live_enable_skin_merge": (0, 1), "live_mixer_base_mode": (1, 2)}
    _require(len(visible) <= 1 and all(row.keys() == {"live_m_id", *visible_modes}
             and type(row["live_m_id"]) is int and row["live_m_id"] == song_id
             and all(row[name] is None or type(row[name]) is int and row[name] in modes
                     for name, modes in visible_modes.items()) for row in visible),
             "The native visibility settings are invalid or belong to another MV.")

    stage_id = asset.get("live_stage_master_id")
    stage_rows = master.get("m_live_stage", ())
    _require(_positive(stage_id) and len(stage_rows) <= 1
             and all(row.get("id") == stage_id and isinstance(row.get("stage_model_asset_path"), str)
                     for row in stage_rows), "The registered stage does not match its new asset.")
    stage_keys = {row["stage_model_asset_path"] for row in stage_rows}
    effect_key = asset.get("stage_effect_asset_path")
    managed_effect = isinstance(effect_key, str) and _STAGE_EFFECT_KEY.fullmatch(effect_key) is not None
    _require(not managed_effect or all(filename in files for filename in _SUPPORTED if filename.startswith("asset_")),
             "A packaged stage effect needs a prefab in each GL asset catalog.")
    if managed_effect:
        ownership = json.loads(registered.get("owned") or "{}")
        _require(isinstance(ownership, dict) and ownership.get("stageEffects") == [effect_key],
                 "The stage effect is missing from the MV ownership record.")
    prop_key = asset.get("live_prop_skeleton_asset_path")
    difficulties = master.get("m_live_difficulty", ())
    _require(difficulties and all(row.get("live_id") == song_id and row.get("live_3d_asset_master_id") == asset_key
                                  and _positive(row.get("live_difficulty_id")) and row["live_difficulty_id"] // 1000 == song_id
                                  for row in difficulties), "A difficulty belongs to another song.")
    difficulty_ids = {row["live_difficulty_id"] for row in difficulties}
    chartless = _chartless_difficulties(song_id, asset_key, difficulties)
    if chartless:
        _require(any(row.get("id") == _CHARTLESS_ADVANCED for row in master.get("m_live_difficulty_const", ())),
                 "The standalone 0540 difficulty aliases require the original chart constant.")
    difficulty_fields = {table: "live_difficulty_id" for table in (
        "m_live_difficulty_note_gimmick", "m_live_note_wave_gimmick_group", "m_live_playable_setting")}
    difficulty_fields.update({table: "live_difficulty_master_id" for table in (
        "m_live_difficulty_gimmick", "m_live_difficulty_mission", "m_live_evaluation_drop")})
    difficulty_fields.update({"m_live_difficulty_const": "id", "m_live_difficulty_illust": "live_difficulty_m_id",
                              "m_live_difficulty_override_member_mapping": "difficulty_id"})
    for table, column in difficulty_fields.items():
        _require(all(row.get(column) in difficulty_ids and row.get(column) not in chartless
                     for row in master.get(table, ())),
                 f"An unrelated difficulty row is present in {table}.")
    picker_rows = master.get("m_live_mv", ())
    _require(all(row.get("mapping_id") == song_id for row in master.get("m_live_member_mapping", ()))
             and picker_rows and all(
                 row.get("live_id") == song_id and row.get("live_3d_asset_master_id") == asset_key
                 and type(row.get("position")) is int and 0 <= row["position"] <= 2 ** 31 - 1
                 and type(row.get("live_stage_master_id")) is int and 0 <= row["live_stage_master_id"] <= 2 ** 31 - 1
                 for row in picker_rows), "An MV picker or member mapping belongs to another song.")
    picker_stage = min(picker_rows, key=lambda row: (row["position"], row["live_stage_master_id"]))["live_stage_master_id"]

    suits = _member_suits(master, song_id)
    costume_rows = len(suits)
    _require(not suits or all(filename in files for filename in _SUPPORTED if filename.startswith("asset_")),
             "A packaged costume needs a model in each GL asset catalog.")
    jacket_key = live.get("jacket_asset_path")
    has_jacket = any("texture" in tables for tables in files.values())
    jacket = None
    if has_jacket:
        ownership = json.loads(registered.get("owned") or "{}")
        _require(isinstance(jacket_key, str) and _JACKET_KEY.fullmatch(jacket_key)
                 and isinstance(ownership, dict) and ownership.get("textures") == [jacket_key]
                 and all(filename in files for filename in _SUPPORTED if filename.startswith("asset_")),
                 "The packaged jacket does not belong to this MV in every GL asset catalog.")
    sheets = {live.get("bgm_path"), live.get("chorus_bgm_path")}
    owned, packages = set(), {f"live:{asset_key}", f"music:{song_id}", *(f"live:{row['id']}" for row in stage_rows)}
    packages.update(suits.values())
    used_managed = set()
    android_review_packs = set()
    for filename, tables in files.items():
        if filename == _MASTER:
            continue
        if filename.startswith("dictionary_"):
            name = f"elichika_mv_studio_{song_id}"
            _require(live.get("name") == f"k.{name}" and all(row.get("id") == name for row in tables["m_dictionary"]),
                     f"Unrelated dictionary rows in {filename}.")
            continue
        pack_rows = tables.get("m_asset_pack", ())
        local_packs = {row.get("pack_name") for row in pack_rows}
        _require(all(_managed(name) for name in local_packs), f"Unmanaged payload added in {filename}.")
        owned.update(local_packs)
        package_rows = tables.get("m_asset_package", ())
        _require(all(row.get("package_key") in packages for row in package_rows),
                 f"Unrelated package headers in {filename}.")
        local_packages = {row["package_key"] for row in package_rows}
        mappings = tables.get("m_asset_package_mapping", ())
        main_rows = [row for row in mappings if row.get("package_key") == "main"]
        _require(all(row.get("package_key") in local_packages or row.get("package_key") == "main"
                     for row in mappings) and len(main_rows) == main_headers.get(filename, 0)
                 and all(row.get("pack_name") in local_packs and row.get("category") in (6, 8) for row in main_rows),
                 f"Unrelated or unaccounted package mappings in {filename}.")
        _require(all(_positive(row.get("file_size")) and
                     (_managed(row.get("pack_name")) or _stock(row.get("pack_name"))) for row in mappings),
                 f"Invalid asset package mapping in {filename}.")
        if has_jacket:
            row = _one(tables, "texture")
            pack, size = row.get("pack_name"), row.get("size")
            jacket_mappings = [mapping for mapping in mappings if mapping.get("pack_name") == pack]
            _require(set(row) == {"asset_path", "pack_name", "head", "size", "key1", "key2"}
                     and row["asset_path"] == jacket_key and pack in local_packs
                     and _positive(size) and size <= MAX_JACKET_BYTES
                     and all(type(row[field]) is int and row[field] == 0 for field in ("head", "key1", "key2"))
                     and len(jacket_mappings) == 1
                     and tuple(jacket_mappings[0].get(field) for field in ("package_key", "category", "file_size"))
                     == ("main", 8, size) and (jacket is None or jacket == (pack, size)),
                     f"The jacket in {filename} must be this MV's exact main-package image.")
            jacket = (pack, size)
        for header in package_rows:
            rows = [row for row in mappings if row["package_key"] == header["package_key"]]
            _require(rows and header.get("pack_num") == len(rows)
                     and header.get("version") == mv_studio_manage._package_version(rows),
                     f"The package header disagrees with its declared mappings in {filename}.")
        costume_rows += _member_model_packs(filename, tables, suits, mappings, local_packs)
        timelines = {row.get("asset_path") for row in tables.get("live_timeline", ())}
        dependencies = tables.get("live_timeline_dependency", ())
        _require(asset["timeline"] in timelines and all(row.get("asset_path") in timelines for row in dependencies)
                 and timelines <= {asset["timeline"], *(row.get("dependency") for row in dependencies
                                                        if row.get("asset_path") == asset["timeline"])},
                 f"Timeline rows are outside the registered asset in {filename}.")
        for table, keys in (("stage", stage_keys), ("live_prop_skeleton", {prop_key})):
            _require(all(row.get("asset_path") in keys and row.get("asset_path") is not None
                         for suffix in ("", "_dependency") for row in tables.get(table + suffix, ())),
                     f"Unrelated {table} rows in {filename}.")
        if filename.startswith("asset_a_"):
            stages = [row.get("pack_name") for row in tables.get("stage", ())
                      if row["asset_path"] in stage_keys]
            primary = [row.get("pack_name") for row in tables.get("live_timeline", ())
                       if row["asset_path"] == asset["timeline"]]
            pair = (*stages, *primary)
            android_review_packs.add(pair if len(stages) == len(primary) == 1 and all(map(_managed, pair)) else None)
        effects = tables.get("stage_effect", ())
        _require(len(effects) == int(managed_effect) and all(
            set(row) == {"asset_path", "pack_name", "head", "size", "key1", "key2"}
            and row["asset_path"] == effect_key and row["pack_name"] in local_packs and _positive(row["size"])
            and all(type(row[field]) is int and row[field] == 0 for field in ("head", "key1", "key2"))
            and any(mapping["package_key"] == f"live:{asset_key}" and mapping["pack_name"] == row["pack_name"]
                    and mapping["file_size"] == row["size"] for mapping in mappings) for row in effects),
                 f"The stage effect in {filename} must be owned by this MV's native live package.")
        _require(all(row.get("sheet_name") in sheets and row.get("sheet_name")
                     for row in tables.get("m_asset_sound", ())), f"Unrelated audio rows in {filename}.")
        for table, name in _pack_references(tables):
            _require(_stock(name) or _managed(name) and name in local_packs,
                     f"Undeclared payload reference in {filename}/{table}.")
            if _managed(name):
                used_managed.add(name)
    _require(row_count - costume_rows <= _MAX_ROWS, "The MV catalog delta exceeds its row limit.")
    _require(owned and owned == used_managed and (pack_names is None or set(pack_names) == owned),
             "The catalog does not bind exactly the managed files in the package.")
    identity = {"liveId": song_id, "assetId": asset_key, "musicId": music, "difficultyIds": sorted(difficulty_ids),
                "pickerStageId": picker_stage, "packNames": sorted(owned), "catalogs": len(catalogs)}
    if len(android_review_packs) == 1 and None not in android_review_packs:
        (stage_pack, timeline_pack), = android_review_packs
        identity["stageReviewPacks"] = {"stagePack": stage_pack, "timelinePack": timeline_pack}
    if chartless:
        identity["chartlessDifficultyIds"] = sorted(chartless)
    if jacket:
        identity["jacket"] = {"pack": jacket[0], "size": jacket[1]}
    return identity, files, main_headers


def validate_delta(delta, *, live_id=None, asset_id=None, pack_names=None):
    """Check wire shape, row ownership, and the manifest's exact payload identities."""
    identity, _, _ = _validated(delta, live_id=live_id, asset_id=asset_id, pack_names=pack_names)
    return identity


def _same(left, right):
    if left is None or right is None:
        return left is right
    return len(left) == len(right) and all(type(a) is type(b) and a == b for a, b in zip(left, right))


def _no_pack_song_yet(connection):
    """No song installed from an MV file, by receipt or (older installs) by its own stage."""
    if connection.execute(f"SELECT 1 FROM {_RECEIPTS} LIMIT 1").fetchone() is not None:
        return False
    if _SONGS not in _table_definitions(connection, "main"):
        return True
    return not any(mv_studio_manage.pack_installed(connection, live)
                   for (live,) in connection.execute(f"SELECT live_id FROM {_SONGS}"))


# ---------------------------------------------------------------- iOS files

def ios_name(pack):
    """The iOS file made from an MV file's Android pack, named as the SIFAC songs name theirs."""
    return pack + "_i"


def _android_name(name):
    """An MV file's Android name for either of its names; any other value as it is."""
    plain = name.removesuffix("_i") if isinstance(name, str) else name
    return plain if _managed(plain) else name


def _ios_key(key):
    """A row key with the iOS file of the MV file it names."""
    return tuple(ios_name(value) if _managed(value) else value for value in key)


def _new_rows(tables, table):
    entry = tables.get(table)
    return [dict(zip(entry["columns"], new)) for old, new in entry["rows"] if old is None] if entry else []


def ios_references(delta):
    """{MV file: [(table, row)]} of the rows that name it in the iOS catalogs."""
    result = {}
    for filename, tables in delta.get("catalogs", {}).items():
        for table in _PACK_TABLES if filename in IOS_CATALOGS else ():
            for row in _new_rows(tables, table):
                for name in {row.get(field) for field in _PACK_FIELDS} - {None}:
                    if _managed(name):
                        result.setdefault(name, []).append((table, row))
    return result


def _with_ios_files(tables, sizes):
    """An iOS catalog's rows with the iOS files. ``sizes``: {Android pack: bytes of its iOS file}."""
    mapped = {}

    def changed(table, row):
        for field in _PACK_FIELDS:
            if row.get(field) in sizes:
                row.update({name: sizes[row[field]] for name in ("size", "file_size") if name in row})
                row[field] = ios_name(row[field])
        if table == "m_asset_package_mapping":
            mapped.setdefault(row["package_key"], []).append(row)
        elif table == "m_asset_package" and row["package_key"] in mapped:
            row["version"] = mv_studio_manage._package_version(mapped[row["package_key"]])
        return list(row.values())

    result = {}
    for table in sorted(tables, reverse=True):  # m_asset_package needs its mappings first
        entry = tables[table]
        result[table] = {**entry, "rows": [[old, changed(table, dict(zip(entry["columns"], new))) if old is None else new]
                                           for old, new in entry["rows"]]}
    return result


def _ios_rows_in_game(connection, schema, tables, previous):
    """{table: {key: row or None}}: how an iOS catalog holds these rows now.

    An MV installed before iOS files were made has the Android files there, and another MV that uses
    the same stage may since have brought the iOS ones. A row counts as the same with either file.
    None: the game has the previous version's row under the key of its iOS file.
    """
    def same(current, row):
        plain = {name: _android_name(value) if name in _PACK_FIELDS else value for name, value in current.items()}
        if plain != current:
            plain.update({name: row[name] for name in ("size", "file_size") if name in row})
        return plain == row

    def same_package(current, packs):
        rows = [{"pack_name": name, "file_size": size} for name, size in connection.execute(
            f"SELECT pack_name,file_size FROM {schema}.m_asset_package_mapping WHERE package_key=?",
            (current["package_key"],))]
        return ({_android_name(row["pack_name"]) for row in rows} == packs and current["pack_num"] == len(rows)
                and current["version"] == mv_studio_manage._package_version(rows))

    result, definitions = {}, _table_definitions(connection, schema)
    for snapshot in (previous, tables):
        packages = {}
        for row in _new_rows(snapshot, "m_asset_package_mapping"):
            packages.setdefault(row["package_key"], set()).add(row["pack_name"])
        for table, entry in snapshot.items():
            columns, pk = entry["columns"], entry["primaryKey"]
            if table == "m_asset_pack" or table not in definitions or _columns(connection, schema, table) != (columns, pk):
                continue
            query = (f"SELECT {','.join(map(_quote, columns))} FROM {schema}.{_quote(table)} WHERE "
                     + " AND ".join(f"{_quote(name)} IS ?" for name in pk))
            found = result.setdefault(table, {})
            for row in _new_rows(snapshot, table):
                key = tuple(row[name] for name in pk)
                for name in dict.fromkeys((key, _ios_key(key))):
                    current = connection.execute(query, name).fetchone()
                    if current is None:
                        continue
                    values = dict(zip(columns, current))
                    if same_package(values, packages.get(key[0])) if table == "m_asset_package" else same(values, row):
                        found[name] = current
                        if name != key and snapshot is previous:
                            found.setdefault(key, None)
    return result


# ---------------------------------------------------------------- applying the rows

def _apply_table(connection, schema, filename, table, entry, proof, previous=None, found=None, installed=None):
    """Apply one table's rows. ``found`` collects the keys of wanted rows that were already present
    (``present``) or that replaced a previous version's row (``updated``). ``installed`` are rows that
    may be replaced as they are in the game (see _ios_rows_in_game)."""
    definitions = _table_definitions(connection, schema)
    if filename == _MASTER and table == _SONGS and table not in definitions:
        connection.execute(_NEW_TABLE)
        definitions = _table_definitions(connection, schema)
    columns, pk = entry["columns"], entry["primaryKey"]
    _require(table in definitions and _columns(connection, schema, table) == (columns, pk),
             f"Installed SQLite schema differs at {filename}/{table}.")
    trigger = connection.execute(f"SELECT 1 FROM {_quote(schema)}.sqlite_schema "
                                 "WHERE type='trigger' AND tbl_name=? LIMIT 1", (table,)).fetchone()
    _require(trigger is None, f"Installed SQLite triggers would affect {filename}/{table}.")
    target = f"{_quote(schema)}.{_quote(table)}"
    fields = ",".join(map(_quote, columns))
    where = " AND ".join(f"{_quote(column)} IS ?" for column in pk)
    marks = ",".join("?" for column in columns)
    indexes = [columns.index(column) for column in pk]
    assignments = ",".join(f"{_quote(column)}=?" for column in columns)

    def rows(snapshot):
        return _by_key((_decoded(after, len(columns)) for before, after in snapshot["rows"]
                        if before is None), indexes, table)

    if previous is not None:
        _require(previous["columns"] == columns and previous["primaryKey"] == pk,
                 f"Previous MV schema differs at {filename}/{table}.")
    # Packs can still be referenced by other catalogs. Keep their immutable rows.
    old = {**(rows(previous) if previous is not None and table != "m_asset_pack" else {}), **(installed or {})}
    wanted = rows(entry)
    for key in sorted(wanted.keys() | old.keys(), key=repr):
        new = wanted.get(key)
        actual = connection.execute(f"SELECT {fields} FROM {target} WHERE {where} LIMIT 2", key).fetchall()
        _require(len(actual) <= 1, f"Ambiguous installed primary key in {filename}/{table}.")
        current = actual[0] if actual else None
        if _same(current, new):
            proof["alreadyPresent"] += 1
            if found is not None and new is not None:
                found.setdefault("present", set()).add(key)
            continue
        _require(_same(current, old.get(key)), f"Conflicting installed row in {filename}/{table} at {key!r}.")
        if new is None:
            connection.execute(f"DELETE FROM {target} WHERE {where}", key)
            proof["deleted"] += 1
        elif current is None:
            connection.execute(f"INSERT INTO {target} ({fields}) VALUES ({marks})", new)
            proof["inserted"] += 1
        else:
            connection.execute(f"UPDATE {target} SET {assignments} WHERE {where}", (*new, *key))
            proof["updated"] += 1
            if found is not None:
                found.setdefault("updated", set()).add(key)
        actual = connection.execute(f"SELECT {fields} FROM {target} WHERE {where} LIMIT 2", key).fetchall()
        _require(not actual if new is None else len(actual) == 1 and _same(actual[0], new),
                 f"SQLite did not retain the exact MV row in {table}.")


def _refresh_main(connection, schema, proof):
    query = f"SELECT version, pack_num FROM {schema}.m_asset_package WHERE package_key='main'"
    before = connection.execute(query).fetchone()
    _require(before is not None, "The installed asset catalog is missing its main package.")
    connection.row_factory = sqlite3.Row
    try:
        mv_studio_manage._recount_main(connection, schema)
    finally:
        connection.row_factory = None
    after = connection.execute(query).fetchone()
    proof["alreadyPresent" if before == after else "updated"] += 1


def _installed_stock(connection, schema, filename, tables):
    stock = {name for _, name in _pack_references(tables) if _stock(name)}
    for name in sorted(stock):
        row = connection.execute(f"SELECT 1 FROM {_quote(schema)}.m_asset_pack WHERE pack_name=?",
                                 (name,)).fetchone()
        _require(row is not None, f"A required stock pack is missing from {filename}: {name}")
    for model in tables.get("member_model", ()):
        if _stock(model["pack_name"]):
            fields = ("pack_name", "head", "size", "key1", "key2")
            where = " AND ".join(f"{field}=?" for field in fields)
            row = connection.execute(f"SELECT 1 FROM {schema}.member_model WHERE {where} AND asset_path<>?",
                                     (*[model[field] for field in fields], model["asset_path"])).fetchone()
            _require(row is not None, f"The fallback costume model does not match a stock model in {filename}.")
    dependencies = {row["dependency"] for row in tables.get("member_model_dependency", ())}
    for dependency in sorted(dependencies):
        row = connection.execute(f"SELECT 1 FROM {schema}.member_model WHERE asset_path=? UNION ALL "
                                 f"SELECT 1 FROM {schema}.shader WHERE asset_path=? LIMIT 1",
                                 (dependency, dependency)).fetchone()
        _require(row is not None, f"A required costume dependency is missing from {filename}: {dependency}")


def _installed_digest(connection, song):
    if _RECEIPTS not in _table_definitions(connection, "main"):
        return None
    row = connection.execute(f"SELECT digest FROM {_RECEIPTS} WHERE live_id=?", (song,)).fetchone()
    _require(row is None or isinstance(row[0], str) and _SHA256.fullmatch(row[0]),
             "The installed MV receipt has an invalid digest.")
    return row[0] if row is not None else None


def installed_catalog_digest(root, live_id):
    """Hint for selecting a playback profile. The write transaction checks it again."""
    if not (Path(root) / "assets/db/gl" / _MASTER).exists():
        return None
    with closing(_connect(_catalog(root, _MASTER), "ro")) as connection:
        return _installed_digest(connection, live_id)


def _save_receipt(connection, song, digest, stage_motion_sha256):
    columns, _ = _columns(connection, "main", _RECEIPTS)
    if stage_motion_sha256 is not None and "stage_motion_sha256" not in columns:
        connection.execute(f"ALTER TABLE {_RECEIPTS} ADD COLUMN stage_motion_sha256 TEXT")
    if stage_motion_sha256 is not None:
        connection.execute(f"INSERT INTO {_RECEIPTS} (live_id, digest, stage_motion_sha256) "
                           "VALUES (?, ?, ?) ON CONFLICT(live_id) DO UPDATE SET digest=excluded.digest, "
                           "stage_motion_sha256=excluded.stage_motion_sha256 "
                           "WHERE digest<>excluded.digest OR stage_motion_sha256 IS NOT excluded.stage_motion_sha256",
                           (song, digest, stage_motion_sha256))
        return
    if "stage_motion_sha256" in columns:
        connection.execute(f"UPDATE {_RECEIPTS} SET stage_motion_sha256=NULL WHERE live_id=? AND digest<>?",
                           (song, digest))
    connection.execute(f"INSERT INTO {_RECEIPTS} (live_id, digest) VALUES (?,?) ON CONFLICT(live_id) "
                       "DO UPDATE SET digest=excluded.digest WHERE digest<>excluded.digest", (song, digest))


def _replacement(connection, identity, catalogs, records, candidates, installed_digest):
    song, asset = identity["liveId"], identity["assetId"]
    if _SONGS not in _table_definitions(connection, "main"):
        return {}, {}
    entry = catalogs[_MASTER][_SONGS]
    fields = ",".join(map(_quote, entry["columns"]))
    installed = connection.execute(f"SELECT {fields} FROM {_SONGS} WHERE live_id=?", (song,)).fetchone()
    if installed is None:
        return {}, {}
    allowed = _LEGACY_RECEIPTS.get(song, ()) if installed_digest is None else (installed_digest,)
    eligible = [candidate for digest, candidate in candidates.items() if digest in allowed]
    _require(eligible, "This MV update is for a different installed version.")
    exact = []
    for candidate in eligible:
        before = _one(candidate[1][_MASTER], _SONGS)
        if _same(installed, tuple(before[column] for column in entry["columns"])):
            exact.append(candidate)
    _require(len(exact) == 1, "The installed MV song has changed since this update's base version.")
    previous, previous_records, previous_headers = exact[0]
    before, after = (_one(snapshot[_MASTER], _SONGS).get("revision") for snapshot in (previous_records, records))
    _require(type(before) is int and type(after) is int and after > before,
             "The installed MV song has changed since this update's base version.")

    # Stable member and chart identities preserve the player's saved MV decks and results.
    old_master, new_master = previous_records[_MASTER], records[_MASTER]
    for suit in old_master.get("m_suit", ()):
        _require(connection.execute("SELECT 1 FROM m_live_member_mapping WHERE suit_master_id=? AND mapping_id<>?",
                                    (suit["id"], song)).fetchone() is None,
                 "Another MV uses the installed costume.")
    old_difficulties = {row["live_difficulty_id"]: row for row in old_master["m_live_difficulty"]}
    new_difficulties = {row["live_difficulty_id"]: row for row in new_master["m_live_difficulty"]}
    added = new_difficulties.keys() - old_difficulties.keys()
    _require(old_difficulties.keys() <= new_difficulties.keys() and
             (not added or added == set(identity.get("chartlessDifficultyIds", ())) and
              old_difficulties == {key: new_difficulties[key] for key in old_difficulties}) and
             {row["id"] for row in old_master.get("m_live_difficulty_const", ())} ==
             {row["id"] for row in new_master.get("m_live_difficulty_const", ())},
             "An MV update must preserve existing chart IDs and only add exact chartless aliases.")
    for table in ("m_live_mv", "m_live_difficulty"):
        _require(connection.execute(f"SELECT 1 FROM {table} WHERE live_3d_asset_master_id=? AND live_id<>?",
                                    (asset, song)).fetchone() is None,
                 "Another song uses the installed MV asset.")
    old_asset = _one(previous_records[_MASTER], "m_live_3d_asset")
    old_song = _one(previous_records[_MASTER], "m_live")
    if any("texture" in tables for tables in previous_records.values()):
        jacket = old_song["jacket_asset_path"]
        _require(connection.execute("SELECT 1 FROM m_live WHERE live_id<>? "
                                    "AND ? IN (jacket_asset_path,background_asset_path)",
                                    (song, jacket)).fetchone() is None,
                 "Another song uses the installed jacket.")
        if "m_jacket" in _table_definitions(connection, "main"):
            _require(connection.execute("SELECT 1 FROM m_jacket WHERE jacket_asset_path=?", (jacket,)).fetchone() is None,
                     "Another game entry uses the installed jacket.")
    for column in ("timeline", "live_prop_skeleton_asset_path"):
        _require(connection.execute(f"SELECT 1 FROM m_live_3d_asset WHERE {_quote(column)}=? AND id<>?",
                                    (old_asset.get(column), asset)).fetchone() is None,
                 "Another MV asset uses the installed timeline or prop.")
    effect = old_asset.get("stage_effect_asset_path")
    if isinstance(effect, str) and _STAGE_EFFECT_KEY.fullmatch(effect):
        _require(connection.execute("SELECT 1 FROM m_live_3d_asset WHERE stage_effect_asset_path=? AND id<>?",
                                    (effect, asset)).fetchone() is None, "Another MV asset uses the installed stage effect.")
    if previous_records[_MASTER].get("m_live_stage") != records[_MASTER].get("m_live_stage"):
        stage = old_asset["live_stage_master_id"]
        _require(connection.execute("SELECT 1 FROM m_live_3d_asset WHERE live_stage_master_id=? AND id<>?",
                                    (stage, asset)).fetchone() is None,
                 "Another MV asset uses the installed stage.")
    tracks = (old_song.get("bgm_path"), old_song.get("chorus_bgm_path"))
    _require(connection.execute("SELECT 1 FROM m_live WHERE live_id<>? AND "
                                "(bgm_path IN (?,?) OR chorus_bgm_path IN (?,?))",
                                (song, *tracks, *tracks)).fetchone() is None,
             "Another song uses the installed soundtrack.")
    return previous, previous_headers


def _retired_deck_costumes(master, predecessors):
    """Find same-slot, same-performer replacements for owned predecessor costumes."""
    if not predecessors:
        return []
    active_suits = {row["id"] for row in master.get("m_suit", ())}
    active_slots = {(row["position"], row["member_master_id"]): row.get("suit_master_id")
                    for row in master.get("m_live_member_mapping", ())}
    replacements = {}
    for _, records, _ in predecessors.values():
        previous = records[_MASTER]
        retired = {row["id"] for row in previous.get("m_suit", ())} - active_suits
        for row in previous.get("m_live_member_mapping", ()):
            old, member = row.get("suit_master_id"), row["member_master_id"]
            replacement = active_slots.get((row["position"], member))
            if old in retired and _positive(replacement) and replacement != old:
                replacements.setdefault((old, member), set()).add(replacement)
    return [(old, member, next(iter(targets))) for (old, member), targets in sorted(replacements.items())
            if len(targets) == 1]


def _attach_mv_decks(connection, root):
    """Attach the player database; return {table: columns} of its tables that save costume IDs."""
    userdata = Path(root).resolve(strict=True) / "userdata.db"
    if not userdata.exists():
        return {}
    _require(userdata.is_file() and not userdata.is_symlink() and userdata.stat().st_nlink == 1,
             "The writable MV player database is linked or invalid.")
    connection.execute(f"ATTACH DATABASE ? AS {_MV_DECK_SCHEMA}", (userdata.as_uri() + "?mode=rw",))
    mode, = connection.execute(f"PRAGMA {_MV_DECK_SCHEMA}.journal_mode").fetchone()
    _require(mode in _ROLLBACK_JOURNALS, "Rollback journal required for the MV player database; close the server first.")
    connection.execute(f"PRAGMA {_MV_DECK_SCHEMA}.synchronous=FULL")
    definitions = _table_definitions(connection, _MV_DECK_SCHEMA)
    return {table: _columns(connection, _MV_DECK_SCHEMA, table)[0]
            for table in _PLAYER_COSTUME_TABLES if table in definitions}


def _deck_id_values(identifier):
    # Elichika's Go runtime stores nullable integers as JSON. Existing imported
    # databases may hold the same JSON number as text or as a byte sequence.
    text = str(identifier)
    return identifier, text, text.encode("ascii")


def _deck_number(value):
    """A saved ID (integer, JSON text or bytes) as an integer, or None."""
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    if isinstance(value, str):
        value = value.strip()
        return int(value) if re.fullmatch(r"-?[0-9]{1,10}", value) else None
    return value if type(value) is int else None


def _repair_mv_deck_costumes(connection, song, tables, replacements):
    """Give every saved use of a costume this update retires the original costume back.

    ``replacements`` holds (retired costume, its member, the costume the new mapping puts in the same
    slot) from _retired_deck_costumes. Once the catalog no longer has the retired costume, MV decks of
    every song (not only ``song``), live decks, HOME costumes and last-play decks that save it for its
    member get, per player, that original costume when the player owns it, else the member's first
    costume when owned; the install stops when a player owns neither. The retired costume's ownership
    rows go last. Returns the number of changed values and removed ownership rows.
    """
    retired = {old: (member, replacement) for old, member, replacement in replacements
               if connection.execute("SELECT 1 FROM main.m_suit WHERE id=?", (old,)).fetchone() is None}
    if not retired or not tables:
        return 0
    master = _table_definitions(connection, "main")
    owned = None
    if "user_id" in tables.get("u_suit", ()):
        owned = f"SELECT 1 FROM {_MV_DECK_SCHEMA}.u_suit WHERE user_id IS ? AND suit_master_id IN (?,?,?) LIMIT 1"
    chosen, cards = {}, {}

    def replacement_for(user, old):
        if (user, old) not in chosen:
            member, original = retired[old]
            options = [original]
            if "m_member_init" in master:
                first = connection.execute("SELECT suit_m_id FROM main.m_member_init WHERE member_m_id=?",
                                           (member,)).fetchone()
                options += list(first or ())
            choice = next((option for option in options if type(option) is int and option > 0
                           and option not in retired
                           and connection.execute("SELECT 1 FROM main.m_suit WHERE id=? AND member_m_id=?",
                                                  (option, member)).fetchone() is not None
                           and (owned is None or user is None
                                or connection.execute(owned, (user, *_deck_id_values(option))).fetchone())), None)
            _require(choice is not None, _RETIRED_COSTUME_NOT_OWNED)
            chosen[(user, old)] = choice
        return chosen[(user, old)]

    def card_member(card):
        if card not in cards:
            found = connection.execute("SELECT member_m_id FROM main.m_card WHERE id=?", (card,)).fetchone() \
                if card is not None and "m_card" in master else None
            cards[card] = found[0] if found else None
        return cards[card]

    def writable(table):
        trigger = connection.execute(f"SELECT 1 FROM {_MV_DECK_SCHEMA}.sqlite_schema "
                                     "WHERE type='trigger' AND tbl_name=? LIMIT 1", (table,)).fetchone()
        _require(trigger is None, f"Installed SQLite triggers would affect saved MV costumes in {table}.")
        return f"{_MV_DECK_SCHEMA}.{_quote(table)}"

    stored = [value for old in sorted(retired) for value in _deck_id_values(old)]
    marks = ",".join("?" * len(stored))
    # (table, costume column, owner column, owner kind) for each saved costume slot.
    slots = [(table, f"suit_master_id_{slot}", f"member_master_id_{slot}", "member")
             for table in _MV_DECK_TABLES for slot in range(1, 13)]
    slots += [("u_live_deck", f"suit_master_id_{slot}", f"card_master_id_{slot}", "card") for slot in range(1, 10)]
    slots.append(("u_member", "suit_master_id", "member_master_id", "member"))
    repaired = 0
    for table, costume, owner, kind in slots:
        columns = tables.get(table, ())
        if costume not in columns or owner not in columns:
            continue
        user = "user_id" if "user_id" in columns else "NULL"
        costume, owner = _quote(costume), _quote(owner)
        found = connection.execute(f"SELECT DISTINCT {user}, {owner}, {costume} FROM {_MV_DECK_SCHEMA}.{_quote(table)} "
                                   f"WHERE {costume} IN ({marks})", stored).fetchall()
        for player, saved_owner, saved in found:
            old, holder = _deck_number(saved), _deck_number(saved_owner)
            member = card_member(holder) if kind == "card" else holder
            if old not in retired or member != retired[old][0]:
                continue  # another member's slot cannot hold this costume in the game; left as saved
            replacement = replacement_for(player, old)
            replaced = (f"CASE typeof({costume}) WHEN 'blob' THEN CAST(? AS BLOB) "
                        "WHEN 'text' THEN CAST(? AS TEXT) ELSE ? END")
            scope = "user_id IS ? AND " if user == "user_id" else ""
            repaired += connection.execute(
                f"UPDATE {writable(table)} SET {costume}={replaced} WHERE {scope}{owner} IS ? AND {costume} IS ?",
                (replacement, replacement, replacement, *((player,) if scope else ()), saved_owner, saved)).rowcount
    pairs = "card_with_suit_dict"
    if pairs in tables.get("u_last_play_live_difficulty_deck", ()):
        user = "user_id" if "user_id" in tables["u_last_play_live_difficulty_deck"] else "NULL"
        for old in sorted(retired):
            found = connection.execute(
                f"SELECT DISTINCT {user}, {pairs} FROM {_MV_DECK_SCHEMA}.u_last_play_live_difficulty_deck "
                f"WHERE typeof({pairs}) IN ('text','blob') AND instr(CAST({pairs} AS TEXT), ?) > 0",
                (str(old),)).fetchall()
            for player, raw in found:
                try:
                    value = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
                except ValueError:
                    continue
                if not isinstance(value, list) or len(value) % 2:
                    continue
                changed = 0
                for index in range(1, len(value), 2):
                    if value[index] == old and type(value[index]) is int \
                            and card_member(_deck_number(value[index - 1])) == retired[old][0]:
                        value[index] = replacement_for(player, old)
                        changed += 1
                if not changed:
                    continue
                text = json.dumps(value, separators=(",", ":"))
                scope = "user_id IS ? AND " if user == "user_id" else ""
                written = connection.execute(
                    f"UPDATE {writable('u_last_play_live_difficulty_deck')} SET {pairs}=? WHERE {scope}{pairs} IS ?",
                    (text.encode("utf-8") if isinstance(raw, bytes) else text, *((player,) if scope else ()), raw))
                repaired += changed * written.rowcount
    ownership = f"FROM {_MV_DECK_SCHEMA}.u_suit WHERE suit_master_id IN ({marks})"
    if "suit_master_id" in tables.get("u_suit", ()) and connection.execute(f"SELECT 1 {ownership} LIMIT 1",
                                                                          stored).fetchone():
        writable("u_suit")
        repaired += connection.execute(f"DELETE {ownership}", stored).rowcount
    return repaired


def _added_keys(catalogs):
    """{(filename, table): {key}} of the rows a catalog adds, in an iOS catalog with either file of a pack."""
    result = {}
    for filename, tables in catalogs.items():
        for table, entry in tables.items():
            indexes = [entry["columns"].index(column) for column in entry["primaryKey"]]
            keys = {tuple(_decoded(new, len(entry["columns"]))[index] for index in indexes)
                    for old, new in entry["rows"] if old is None and new is not None}
            result[(filename, table)] = keys | (set(map(_ios_key, keys)) if filename in IOS_CATALOGS else set())
    return result


def _install_claims(connection, song, digest, installed, prior_digest, prior, found):
    """Which rows an install found already present without adding them (see mv_song_ledger).

    A row the previous version of this song held keeps that version's claim (unverified when that
    version has no install record). A row another recorded pack song added counts as shared, so it
    goes with the last song that uses it. Any other row was there before: ``foreign`` when every
    installed pack song is recorded, ``unverified`` when an MV file installed before install records
    may have added it.
    """
    entries = mv_song_ledger.entries(connection)
    if installed == digest:
        # A reinstall of the same catalog: what it found was decided when it was first installed.
        same = next((entry for entry in entries if entry["live_id"] == song and entry["digest"] == digest
                     and entry["state"] == "installed"), None)
        if same is not None:
            return json.loads(same["claims"]) if same["claims"] else None
    by_digest = {(entry["live_id"], entry["digest"]): entry for entry in entries}

    def claims_of(entry):
        claims = mv_song_ledger.read_claims(entry)
        return claims if claims is not None else {"foreign": {}, "unverified": None}  # None: every row

    def kind(claims, place, key):
        for name in mv_song_ledger.CLAIMS:
            keys = claims[name]
            if keys is None or key in keys.get(place, ()):
                return name
        return None

    others = []
    for entry in entries:
        if entry["state"] == "installed" and entry["live_id"] != song:
            catalog = mv_song_ledger.decode(entry["catalog"], entry["digest"])
            if catalog is not None:
                try:
                    others.append((_added_keys(catalog["catalogs"]), claims_of(entry)))
                except (KeyError, TypeError, ValueError):
                    pass
    recorded = {(entry["live_id"], entry["digest"]) for entry in entries if entry["state"] == "installed"}
    # Pack songs installed before install records: a receipt without a record, or (before receipts)
    # a registered song with its own stage. Their rows cannot be told apart from older data.
    definitions = _table_definitions(connection, "main")
    unrecorded = set()
    if _RECEIPTS in definitions:
        unrecorded |= {(live, digest) for live, digest in connection.execute(
            f"SELECT live_id, digest FROM {_RECEIPTS} WHERE live_id<>?", (song,))} - recorded
    if _SONGS in definitions:
        known = {live for live, _ in recorded} | {live for live, _ in unrecorded}
        unrecorded |= {(live, None) for (live,) in connection.execute(f"SELECT live_id FROM {_SONGS} WHERE live_id<>?",
                                                                     (song,))
                       if live not in known and mv_studio_manage.pack_installed(connection, live)}
    if installed is not None and (song, installed) not in recorded:
        unrecorded.add((song, installed))
    previous = _added_keys(prior) if prior else {}
    previous_entry = by_digest.get((song, prior_digest)) if prior_digest else None
    previous_claims = claims_of(previous_entry) if previous_entry is not None else None
    result = {name: {} for name in mv_song_ledger.CLAIMS}
    for (filename, table), keys in sorted(found.items()):
        place = (filename, table)
        for key in sorted(keys.get("present", set()) | keys.get("updated", set()), key=repr):
            if not all(type(value) is int or isinstance(value, str) for value in key):
                continue
            if key in previous.get(place, ()):
                name = kind(previous_claims, place, key) if previous_claims is not None else "unverified"
            else:
                shared = [kind(claims, place, key) for added, claims in others if key in added.get(place, ())]
                if None in shared:
                    name = None
                elif "unverified" in shared or unrecorded or installed is None and _LEGACY_RECEIPTS.get(song):
                    name = "unverified"
                else:
                    name = "foreign"
            if name is not None:
                result[name].setdefault(filename, {}).setdefault(table, []).append(list(key))
    return {name: value for name, value in result.items() if value} or None


def apply_delta(root: Path, delta: dict, *, dry_run=False, live_id=None, asset_id=None, pack_names=None,
                catalog_sha256=None, previous=None, previous_sha256=None, predecessors=None,
                stage_motion_sha256=None, install_record=None, ios_packs=None) -> dict:
    """Check and apply touched rows under the caller's stopped-server maintenance lock.

    ``install_record`` (from mv_song_pack) is kept with the receipt in the same transaction: the
    exact catalog bytes, the versions it replaces and the files the install published, so
    Remove MV can later take out exactly this song. ``ios_packs`` {Android pack: bytes of its iOS file}
    puts these iOS files into the rows of the iOS catalogs; a pack that is not in it keeps its own name there.
    """
    _require(type(dry_run) is bool, "Choose a boolean SQLite dry-run mode.")
    _require(install_record is None or catalog_sha256 is not None and isinstance(install_record, dict),
             "Invalid MV install record.")
    identity, records, main_headers = _validated(delta, live_id=live_id, asset_id=asset_id, pack_names=pack_names)
    _require(catalog_sha256 is None or isinstance(catalog_sha256, str) and _SHA256.fullmatch(catalog_sha256),
             "Invalid MV catalog digest.")
    # NULL preserves legacy path lookup. An empty string identifies a catalog
    # that uses its native Unity timeline without an external packet.
    _require(stage_motion_sha256 is None or catalog_sha256 is not None and isinstance(stage_motion_sha256, str)
             and (not stage_motion_sha256 or _SHA256.fullmatch(stage_motion_sha256)),
             "Invalid MV stage motion digest.")
    ios_packs = ios_packs or {}
    _require(ios_packs.keys() <= set(identity["packNames"]) and all(map(_positive, ios_packs.values())),
             "Invalid iOS files for this MV.")
    _require((previous is None) == (previous_sha256 is None), "Invalid previous MV catalog digest.")
    _require(predecessors is None or (previous is None and isinstance(predecessors, dict)
             and 2 <= len(predecessors) <= MAX_PREDECESSORS), "Invalid alternate MV catalog predecessors.")
    options = predecessors or {}
    if previous is not None:
        options = {previous_sha256: previous}
    catalogs = delta["catalogs"]
    candidates = {}
    for digest, snapshot in options.items():
        _require(catalog_sha256 is not None and isinstance(digest, str) and _SHA256.fullmatch(digest)
                 and digest != catalog_sha256, "Invalid previous MV catalog digest.")
        _, old_records, old_headers = _validated(snapshot, live_id=identity["liveId"], asset_id=identity["assetId"])
        old_catalogs = snapshot["catalogs"]
        _require(old_catalogs.keys() == catalogs.keys(), "An MV update must cover the same game catalogs as its base.")
        before, after = (value[_MASTER][_SONGS] for value in (old_catalogs, catalogs))
        _require(all(before[field] == after[field] for field in ("columns", "primaryKey")),
                 "The previous MV registration schema differs.")
        candidates[digest] = old_catalogs, old_records, old_headers
    mv_studio_manage._require_guard(root)
    aliases = identity.get("chartlessDifficultyIds", ())
    for identifier in aliases:
        chart = Path(root) / "assets/stages" / f"{identifier}.json"
        _require(not chart.exists() and not chart.is_symlink(),
                 f"A chart already exists for standalone MV difficulty {identifier}.")
    replacements = _retired_deck_costumes(records[_MASTER], candidates)
    paths = {file: _catalog(root, file) for file in catalogs}
    _require(all(path.stat().st_nlink == 1 for path in paths.values()), "A writable GL catalog is hard-linked.")
    proof = {"catalogs": len(catalogs), "inserted": 0, "updated": 0, "deleted": 0,
             "alreadyPresent": 0, "dryRun": dry_run}
    with closing(_connect(paths[_MASTER], "rw")) as connection:
        schemas = {_MASTER: "main"}
        for index, (filename, path) in enumerate(paths.items()):
            if filename != _MASTER:
                schemas[filename] = f"catalog_{index}"
                connection.execute(f"ATTACH DATABASE ? AS {schemas[filename]}", (path.as_uri() + "?mode=rw",))
            schema = schemas[filename]
            mode, = connection.execute(f"PRAGMA {schema}.journal_mode").fetchone()
            _require(mode in _ROLLBACK_JOURNALS, f"Rollback journal required for {filename}; close the server first.")
            connection.execute(f"PRAGMA {schema}.synchronous=FULL")
        deck_tables = _attach_mv_decks(connection, root) if replacements else ()
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("BEGIN IMMEDIATE")
        try:
            if aliases and "m_live_difficulty_const" in _table_definitions(connection, "main"):
                existing = connection.execute("SELECT 1 FROM m_live_difficulty_const WHERE id IN (?, ?)", aliases)
                _require(existing.fetchone() is None, "A chart constant already exists for a standalone MV difficulty.")
            song, music = identity["liveId"], identity["musicId"]
            current = connection.execute("SELECT 1 FROM m_live WHERE music_id=? AND live_id<>?", (music, song)).fetchone()
            _require(current is None, "The imported MV soundtrack ID is already used by another song.")
            prior, prior_headers = {}, {}
            installed = None
            found = {}
            if catalog_sha256 is not None:
                connection.execute(f"CREATE TABLE IF NOT EXISTS {_RECEIPTS} (live_id INTEGER PRIMARY KEY, digest TEXT NOT NULL)")
                if install_record is not None and _no_pack_song_yet(connection):
                    # A song table that exists before the first pack song is MV Studio's: kept when the last goes.
                    mv_song_ledger.capture_songs_table(connection)
                installed = _installed_digest(connection, song)
                if candidates and installed != catalog_sha256:
                    prior, prior_headers = _replacement(connection, identity, catalogs, records, candidates, installed)
            for filename, tables in catalogs.items():
                if filename.startswith("asset_"):
                    _installed_stock(connection, schemas[filename], filename, records[filename])
                if install_record is not None and (filename in main_headers or filename in prior_headers):
                    # The header before the first pack song changed it, to restore it on removal.
                    mv_song_ledger.capture_main_origin(connection, schemas[filename], filename)
                prior_tables, installed_rows = prior.get(filename, {}), {}
                if filename in IOS_CATALOGS:
                    installed_rows = _ios_rows_in_game(connection, schemas[filename], tables, prior_tables)
                    tables = _with_ios_files(tables, ios_packs)
                for table in sorted(tables.keys() | prior_tables.keys()):
                    old = prior_tables.get(table)
                    entry = tables.get(table) or {**old, "rows": []}
                    _apply_table(connection, schemas[filename], filename, table, entry, proof, old,
                                 found.setdefault((filename, table), {}), installed_rows.get(table))
                if filename in main_headers or filename in prior_headers:
                    _refresh_main(connection, schemas[filename], proof)
            # Old packages carry no Beginner and Intermediate aliases; an update can change the Advanced row.
            aliases_written = mv_studio_manage.sync_difficulty_aliases(connection, root, (song,))
            if aliases_written:
                proof["difficultyAliases"] = aliases_written
            if deck_tables and (prior or installed == catalog_sha256):
                repaired = _repair_mv_deck_costumes(connection, song, deck_tables, replacements)
                if repaired:
                    proof["repairedDeckCostumes"] = repaired
            if catalog_sha256 is not None:
                _save_receipt(connection, song, catalog_sha256, stage_motion_sha256)
            if install_record is not None:
                claims = _install_claims(connection, song, catalog_sha256, installed,
                                         installed if prior else None, prior, found)
                mv_song_ledger.record_installed(connection, song, catalog_sha256, install_record, claims=claims)
            if dry_run:
                connection.rollback()
            else:
                connection.commit()
        except BaseException:
            connection.rollback()
            raise
    return proof
