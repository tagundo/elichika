"""The pinned SIFAC catalog for the databases of the Japanese game.

The catalog holds the rows of the Global game. Both games have the same tables, ids and asset keys, and
the client works out every SIFAC id from the song and stage numbers, so the ids stay. The Japanese game
has one language, and most of its own packs have other names there.
"""
from collections import defaultdict
import copy

import mv_studio_manage as manage
from sifac_catalog import LANGUAGES, OWN, SONGS, Bank, code_of, need, records

# The packs of the game in the catalog's packages that have another name in Japan. The assets in them and
# the sizes are the same; tests/test_sifac_install.py checks that with the real databases.
JAPANESE_PACKS = {
    "20xv34": "hichmi", "2l3f4e": "n3wey8", "6k2hzr": "yyorw5", "b7voav": "gnmkdh", "cpt6zd": "p67whn",
    "delkx5": "io99zu", "fcr4ul": "bjj919", "mds21h": "826q9i", "mk3epe": "uimuov", "ms7urk": "ner6a7",
    "wr985y": "xeqpd7", "yzw2wq": "ruqq4f", "zkqh7p": "0lw4wh",
}
LAYOUT = "This game database does not fit the SIFAC catalog."
REPLACED = ("A mod or newer game data replaced a pack of the game these SIFAC songs use. Nothing was changed. "
            "Installed SIFAC songs can still be removed.")
LACKING = "The game database of this region lacks something these SIFAC songs use. Nothing was changed."
NEW_DATA = "Start the Elichika server once, so it can prepare the game databases of this region."
FIRST_ADDED = 42030  # The first song the server adds to a new Japanese masterdata (assets/sql/jp), in every version.
# What the rows of a song name in the game's own tables.
REFERENCES = {
    "m_live_member_mapping": {"member_master_id": ("m_member", "id"), "suit_master_id": ("m_suit", "id")},
    "m_live_mv": {"live_stage_master_id": ("m_live_stage", "id")},
    "m_live_3d_asset": {"live_stage_master_id": ("m_live_stage", "id"),
                        "quality_setitng_set_id": ("m_live_quality_setting", "set_id")},
    "m_live_difficulty": {"judge_id": ("m_live_judge_range", "judge_id"),
                          "note_drop_group_id": ("m_live_drop_group", "group_id"),
                          "drop_content_group_id": ("m_live_drop_content", "drop_content_group_id"),
                          "rare_drop_content_group_id": ("m_live_drop_content", "drop_content_group_id"),
                          "additional_drop_content_group_id": ("m_live_drop_content", "drop_content_group_id"),
                          "additional_rare_drop_content_group_id": ("m_live_drop_content", "drop_content_group_id"),
                          "skip_master_id": ("m_live_skip_requirement", "id")},
    "m_live_difficulty_gimmick": {"skill_master_id": ("m_skill", "id")},
    "m_live_difficulty_note_gimmick": {"skill_master_id": ("m_skill", "id")},
    "m_live_note_wave_gimmick_group": {"skill_id": ("m_skill", "id")},
}


def _asset_tables(db, schema):
    """The tables that lead from an asset key to a pack."""
    names = db.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type='table'").fetchall()
    return [name for name, in names if {"asset_path", "pack_name"} <= set(manage._columns(db, schema, name))]


def counterparts(db, source, target, names, known):
    """{pack of the game in the catalog ``source``: [pack, size, metapack, offset] of the same assets in ``target``}.

    ``known`` is what an installation found before. It stands in where a mod gave the assets other packs.
    """
    names, marks, found = sorted(names), manage._marks(names), defaultdict(set)
    lookups = [(table, "asset_path", "pack_name") for table in _asset_tables(db, source)]
    lookups += [("m_asset_sound", "sheet_name", column) for column in ("acb_pack_name", "awb_pack_name")]
    for table, key, column in lookups:
        for old, new in db.execute(f"SELECT DISTINCT a.{column},b.{column} FROM {source}.{table} a JOIN "
                                   f"{target}.{table} b ON b.{key}=a.{key} WHERE a.{column} IN ({marks})", names):
            found[old].add(new)
    result = {}
    for name in names:
        rows = _mapped(db, target, *found[name]) if len(found[name]) == 1 else []
        need(len(rows) == 1 or name in known, REPLACED, name)
        result[name] = rows[0] if len(rows) == 1 else known[name]
    return result


def _mapped(db, schema, pack):
    return [list(row) for row in db.execute(f"SELECT DISTINCT pack_name,file_size,metapack_name,metapack_offset FROM "
                                            f"{schema}.m_asset_package_mapping WHERE pack_name=?", (pack,))]


def stock_packs(tables):
    """{pack of the game: size} in the packages of an asset catalog's rows."""
    return {row["pack_name"]: row["file_size"] for row in records(tables["m_asset_package_mapping"])
            if not row["pack_name"].startswith(OWN)}


def asset_tables(tables, packs, stock):
    """The rows of one asset catalog made from the ones of another.

    ``packs``: own pack -> [its name there, SHA-256, size]; ``stock``: pack of the game -> as in ``counterparts``.
    """
    result, contents = {}, defaultdict(list)
    for table, (columns, rows) in tables.items():
        new = []
        for row in rows:
            row = dict(zip(columns, row))
            if table == "m_asset_sound":
                row.update({name: packs[row[name]][0] for name in ("acb_pack_name", "awb_pack_name") if row[name]})
            elif table == "m_asset_package_mapping":
                name = row["pack_name"]
                size = {"file_size": packs[name][2]} if name in packs else dict(
                    zip(("file_size", "metapack_name", "metapack_offset"), stock[name][1:]))
                row.update(size, pack_name=packs[name][0] if name in packs else stock[name][0])
                contents[row["package_key"]].append(row)
            elif "size" in row:
                need(row["head"] == 0, LAYOUT)
                name, _, size = packs[row["pack_name"]]
                row.update(pack_name=name, size=size)
            elif "pack_name" in row:
                row["pack_name"] = packs[row["pack_name"]][0]
            new.append(row)
        result[table] = new
    for row in result["m_asset_package"]:
        rows = contents[row["package_key"]]
        row.update(version=manage._package_version(rows), pack_num=len(rows))
    return {table: [columns, [[row[column] for column in columns] for row in result[table]]]
            for table, (columns, _) in tables.items()}


def _suit(db, member, suit):
    """The number a member's costume has in this region: the one with the same model."""
    model = db.execute("SELECT model_asset_path FROM source_master.m_suit WHERE member_m_id=? AND id=?", (member, suit)).fetchone()
    here = dict(db.execute("SELECT id,model_asset_path FROM m_suit WHERE member_m_id=? ORDER BY id", (member,)).fetchall())
    same = [number for number, path in here.items() if model and path == model[0]]
    need(same or suit in here, LACKING, f"m_suit {suit}")
    return suit if suit in same or not same else same[0]


def _members(db, table):
    """The member rows with the costume numbers of this region."""
    columns, rows = table
    numbers = {}
    for row in records(table):
        key = row["member_master_id"], row["suit_master_id"]
        if key not in numbers:
            numbers[key] = _suit(db, *key)
    member, suit = columns.index("member_master_id"), columns.index("suit_master_id")
    return [columns, [[numbers[row[member], row[suit]] if index == suit else value for index, value in enumerate(row)]
                      for row in rows]]


def _texts(db, schema, lives, dictionary):
    """A song the game of this region has too, known by its jacket, gets the title, reading and credits it has there."""
    columns, rows = lives
    messages, lives = dict(map(tuple, dictionary[1])), []
    for row in rows:
        row = dict(zip(columns, row))
        stock = db.execute("SELECT name,pronunciation,copyright FROM m_live WHERE jacket_asset_path=? AND live_id<=? "
                           "ORDER BY live_id", (row["jacket_asset_path"], SONGS)).fetchone()
        title = stock and db.execute(f"SELECT message FROM {schema}.m_dictionary WHERE id=?",
                                     (stock["name"].removeprefix("k."),)).fetchone()
        if title:
            messages[row["name"].removeprefix("k.")] = f"{title[0]} (SIFAC {code_of(row['live_id'])})"
            row.update(pronunciation=stock["pronunciation"], copyright=stock["copyright"])
        lives.append([row[column] for column in columns])
    return [columns, lives], [dictionary[0], [list(entry) for entry in messages.items()]]


def regional(kit, root, region, codes=None):
    """The kit with the catalog for the databases of a region, with the given units and their stages or all."""
    if kit.catalog.region == region:
        return kit
    language, = manage.REGIONS[region]
    schema, words = f"asset_a_{language}", f"dictionary_{language}"
    source = manage._regional_root(root, "gl") / "masterdata.db"
    catalog = kit.catalog if codes is None else kit.catalog.part(kit.catalog.with_stages(codes))
    tables = catalog.tables
    assets = tables[f"asset_a_{LANGUAGES[0]}.db"]
    with manage._read_master(root, region) as db:
        # The server's own first changes come before any other: it leaves changed databases alone.
        need(db.execute("SELECT 1 FROM m_live WHERE live_id=?", (FIRST_ADDED,)).fetchone(), NEW_DATA)
        need(source.is_file(), LAYOUT, source.name)
        db.execute("ATTACH DATABASE ? AS source_master", (source.as_uri() + "?mode=ro",))
        master = dict(tables["masterdata.db"])
        if "m_live_member_mapping" in master:
            master["m_live_member_mapping"] = _members(db, master["m_live_member_mapping"])
        dictionary = dict(tables[f"dictionary_{LANGUAGES[0]}_k.db"])
        master["m_live"], dictionary["m_dictionary"] = _texts(db, words, master["m_live"], dictionary["m_dictionary"])
        stock = {}
        for name, size in stock_packs(assets).items():
            rows = [row for row in _mapped(db, schema, JAPANESE_PACKS.get(name, name)) if row[1] == size]
            need(len(rows) == 1, REPLACED, name)
            stock[name] = rows[0]
        own = {row["pack_name"]: [row["pack_name"], "", row["file_size"]]
               for row in records(assets["m_asset_package_mapping"]) if row["pack_name"].startswith(OWN)}
    result = copy.copy(kit)
    result.catalog = Bank({**catalog.info, "tables": {
        "masterdata.db": master, f"{schema}.db": asset_tables(assets, own, stock), f"{words}_k.db": dictionary}})
    return result


def check(db, bank):
    """Everything of the game that the rows of the bank name must be in the databases of its region."""
    wanted, keys = {}, {}
    dictionaries = manage._dictionary_schemas(bank.region)
    for table, contents in bank.tables["masterdata.db"].items():
        for row, code in zip(records(contents), bank.owners("masterdata.db", table)):
            for column, value in row.items():
                if value is None:
                    continue
                if column in REFERENCES.get(table, ()):
                    wanted["main", *REFERENCES[table][column], value] = code
                elif isinstance(value, str) and value.startswith("k."):
                    wanted.update({(schema, "m_dictionary", "id", value[2:]): code for schema in dictionaries})
                elif column.endswith("_asset_path"):
                    keys[value] = code
    for table in ("live_timeline_dependency", "stage_dependency"):
        for name in bank.asset_catalogs:
            keys.update({row["dependency"]: code
                         for row, code in zip(records(bank.tables[name][table]), bank.owners(name, table))})
    missing = [f"{code} {table} {value}" for (schema, table, column, value), code in wanted.items() if not db.execute(
        f"SELECT 1 FROM {schema}.{table} WHERE {column}=? LIMIT 1", (value,)).fetchone()]
    for schema in manage._asset_schemas(bank.region):
        tables = _asset_tables(db, schema)
        missing += [f"{code} {schema} {key}" for key, code in keys.items() if not any(db.execute(
            f"SELECT 1 FROM {schema}.{table} WHERE asset_path=?", (key,)).fetchone() for table in tables)]
    need(not missing, LACKING, "\n".join(missing[:20]))
