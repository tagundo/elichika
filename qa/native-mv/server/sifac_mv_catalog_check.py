"""Does an installed MV song carry every catalog row the stock client's MV mode reads, the way stock MV lives do?

findings(root, live_id) reads an installed GL root (the song installed by mv_song_pack) and returns
{"rule", "failures": [...], "notes": [...], "deck": [...]}: a failure is a structure every stock MV live has and the song
lacks; a note is a difference from the stock convention that the MV mode is not known to need. G-INSTALL
(sifac_port_gates) fails a pack with any failure. The stock MV lives are the m_live rows with m_live_mv rows that are no
MV-only song (_elichika_mv_studio_song); `python3 sifac_mv_catalog_check.py --stock ROOT` runs the same checks on every
one of them (the 2026-12-12 GL stock: 112 lives, no failure), so each check is a convention of the stock data, not a
guess.

Checks (all against the installed catalogs):
  deck        m_live_mv: the positions are a stock deck's (every stock MV live: 1, 2, 3; a one-row deck is the bulk
              0690 B1 pack that loaded forever), distinct stages, each in m_live_stage, each row's 3D asset in
              m_live_3d_asset with a timeline and a known stage; one difficulty row of the live uses a deck asset
  live        m_live is 3D (is_2d_live 0) and names a member mapping with positions 1..n; a slot's suit is NULL (43
              stock lives) or a suit of that member that has a model
  unit        member_unit is NULL, 99 (stock "other") or a unit whose m_member_unit_detail members are the cast
  text        every dictionary key of m_live (name, pronunciation, original_deck_name, copyright, source) resolves in
              each supported language's dictionary of that prefix
  assets      in every Android asset catalog: the timeline, its dependencies, the stage model and its dependencies,
              the stage effect and the prop skeleton (when named) resolve, and their packs are in live:<asset> or main;
              the bgm and chorus cue sheets resolve with their packs in music:<live> or main; the jacket resolves with
              its pack in main; every package named holds pack_num mapping rows and every pack is in m_asset_pack
  chorus      chorus_bgm_path is a sheet of its own (not bgm_path) whose packs are in main: every stock MV live has a
              separate _SABI sheet there, and so does every device-proven pack (0540 R29, 0550 R6, Susume R19, Daring
              R18c, R14, R5); the MV screen plays it before the song's packages are downloaded. The first port_song
              packs (chorus = the full song sheet, packs only in music:<live>) included the 0690 B1 pack that loaded
              forever, so this is a failure, not a note.
Notes: none are produced by the checks above today (the field stays for differences the MV mode is not known to need).
"""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

RULE = "sifac-mv-catalog/1"
OTHER_UNIT = 99  # stock "other" cast (11021: three Aqours members that are no unit)
TEXT_COLUMNS = ("name", "pronunciation", "original_deck_name", "copyright", "source")
MV_SONGS = "_elichika_mv_studio_song"


def _connect(path):
    database = sqlite3.connect(Path(path).resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    database.row_factory = sqlite3.Row
    return database


def _table(database, name):
    return database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def stock_lives(master):
    """Live ids of the stock MV lives: m_live_mv rows, not an MV-only song."""
    songs = {row[0] for row in master.execute(f"SELECT live_id FROM {MV_SONGS}")} if _table(master, MV_SONGS) else set()
    return sorted({row[0] for row in master.execute("SELECT DISTINCT live_id FROM m_live_mv")} - songs)


def stock_decks(master, exclude=()):
    """{position tuple} of the stock MV lives' decks."""
    return {tuple(row[0] for row in master.execute("SELECT position FROM m_live_mv WHERE live_id=? ORDER BY position",
                                                   (live,)))
            for live in stock_lives(master) if live not in exclude}


class _Catalog:
    """One asset catalog: where an asset key lives and which packages hold a pack."""

    def __init__(self, database):
        self.db = database
        self.asset_tables = [name for (name,) in database.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '%_dependency'")
            if {"asset_path", "pack_name"} <= {row[1] for row in database.execute(f'PRAGMA table_info("{name}")')}]
        self._packages = None  # {pack: {package}}, read once (m_asset_package_mapping has no pack_name index)

    def pack(self, table, key):
        row = self.db.execute(f'SELECT pack_name FROM "{table}" WHERE asset_path=?', (key,)).fetchone()
        return None if row is None else row[0]

    def anywhere(self, key):
        for table in self.asset_tables:
            pack = self.pack(table, key)
            if pack is not None:
                return table, pack
        return None, None

    def packages(self, pack):
        if self._packages is None:
            self._packages = {}
            for package, name in self.db.execute("SELECT package_key, pack_name FROM m_asset_package_mapping"):
                self._packages.setdefault(name, set()).add(package)
        return self._packages.get(pack, set())

    def dependencies(self, table, key):
        name = f"{table}_dependency"
        if not _table(self.db, name):
            return []
        return [row[0] for row in self.db.execute(f'SELECT dependency FROM "{name}" WHERE asset_path=?', (key,))]


def _asset_findings(catalog, label, live, assets, master, add, note, used_packages):
    """The asset checks of one Android asset catalog (module docstring, assets)."""
    for asset in assets:
        package = f"live:{asset['id']}"
        allowed = {package, "main"}
        used_packages.add(package)

        def held(table, key, what, where=allowed):
            pack = catalog.pack(table, key)
            if pack is None:
                add("assets", f"{label}: {what} {key!r} is not in {table}")
                return None
            if not catalog.packages(pack) & where:
                add("assets", f"{label}: {what} {key!r} is in pack {pack}, which is in none of {sorted(where)}")
            return pack

        def dependencies(table, key, what):
            for dependency in catalog.dependencies(table, key):
                found, pack = catalog.anywhere(dependency)
                if pack is None:
                    add("assets", f"{label}: {what} {key!r} depends on {dependency!r}, which no asset table holds")
                elif not catalog.packages(pack) & allowed:
                    add("assets", f"{label}: {what} {key!r} depends on {dependency!r} ({found}, pack {pack}), "
                                  f"which is in none of {sorted(allowed)}")

        held("live_timeline", asset["timeline"], "timeline")
        dependencies("live_timeline", asset["timeline"], "timeline")
        stage = master.execute("SELECT stage_model_asset_path FROM m_live_stage WHERE id=?",
                               (asset["live_stage_master_id"],)).fetchone()
        if stage is not None:
            held("stage", stage[0], "stage model")
            dependencies("stage", stage[0], "stage model")
        if asset["stage_effect_asset_path"]:
            held("stage_effect", asset["stage_effect_asset_path"], "stage effect")
            dependencies("stage_effect", asset["stage_effect_asset_path"], "stage effect")
        prop = asset["live_prop_skeleton_asset_path"] if "live_prop_skeleton_asset_path" in asset.keys() else None
        if prop:
            held("live_prop_skeleton", prop, "prop skeleton")
            dependencies("live_prop_skeleton", prop, "prop skeleton")
    music = {f"music:{live['live_id']}", "main"}
    used_packages.add(f"music:{live['live_id']}")
    for column in ("bgm_path", "chorus_bgm_path"):
        sheet = live[column]
        row = catalog.db.execute("SELECT acb_pack_name, awb_pack_name FROM m_asset_sound WHERE sheet_name=?",
                                 (sheet,)).fetchone()
        if row is None:
            add("assets", f"{label}: {column} {sheet!r} has no m_asset_sound row")
            continue
        for pack in (row[0], row[1]):
            if pack in (None, "", "0"):
                continue
            where = catalog.packages(pack)
            if not where & music:
                add("assets", f"{label}: {column} {sheet!r} pack {pack} is in none of {sorted(music)}")
            elif column == "chorus_bgm_path" and "main" not in where:
                add("chorus", f"{label}: the chorus sheet {sheet!r} pack {pack} is not in main (stock: a separate "
                              "_SABI sheet in main, played before the song's packages are downloaded)")
    if live["chorus_bgm_path"] == live["bgm_path"]:
        add("chorus", f"{label}: the chorus sheet is the song sheet (stock: a separate _SABI sheet)")
    jacket = catalog.pack("texture", live["jacket_asset_path"])
    if jacket is None:
        add("assets", f"{label}: jacket {live['jacket_asset_path']!r} is not in texture")
    elif "main" not in catalog.packages(jacket):
        add("assets", f"{label}: jacket {live['jacket_asset_path']!r} pack {jacket} is not in main")


def _package_findings(catalog, label, packages, add):
    for package in sorted(packages):
        header = catalog.db.execute("SELECT pack_num FROM m_asset_package WHERE package_key=?", (package,)).fetchone()
        packs = [row[0] for row in catalog.db.execute(
            "SELECT pack_name FROM m_asset_package_mapping WHERE package_key=?", (package,))]
        if header is None:
            add("assets", f"{label}: package {package} has no m_asset_package row")
        elif header[0] != len(packs):
            add("assets", f"{label}: package {package} says {header[0]} packs and maps {len(packs)}")
        for pack in packs:
            if catalog.db.execute("SELECT 1 FROM m_asset_pack WHERE pack_name=?", (pack,)).fetchone() is None:
                add("assets", f"{label}: pack {pack} of {package} is not in m_asset_pack")


def _catalog_findings(catalog, label, live, assets, master, add, note):
    used = {"main"}
    _asset_findings(catalog, label, live, assets.values(), master, add, note, used)
    _package_findings(catalog, label, used, add)


def findings(root, live_id, *, region="gl", decks=None, catalogs=None):
    """{"rule", "liveId", "failures", "notes", "deck"} of one installed live (module docstring). catalogs: open
    _Catalog objects by file name to reuse (stock_report), else each Android asset catalog is opened here."""
    directory = Path(root) / "assets/db" / region
    failures, notes = [], []

    def add(check, detail):
        failures.append({"check": check, "detail": detail})

    def note(check, detail):
        if {"check": check, "detail": detail} not in notes:
            notes.append({"check": check, "detail": detail})

    with closing(_connect(directory / "masterdata.db")) as master:
        live = master.execute("SELECT * FROM m_live WHERE live_id=?", (live_id,)).fetchone()
        if live is None:
            add("live", f"m_live has no row {live_id}")
            return {"rule": RULE, "liveId": live_id, "failures": failures, "notes": notes, "deck": []}
        if live["is_2d_live"] != 0:
            add("live", f"m_live {live_id} is a 2D live")
        deck = [dict(row) for row in master.execute(
            "SELECT * FROM m_live_mv WHERE live_id=? ORDER BY position", (live_id,))]
        decks = stock_decks(master, exclude={live_id}) if decks is None else decks
        positions = tuple(row["position"] for row in deck)
        if positions not in decks:
            add("deck", f"m_live_mv positions {list(positions)}; every stock MV live has one of "
                        f"{sorted(list(item) for item in decks)}")
        if len({row["live_stage_master_id"] for row in deck}) != len(deck):
            add("deck", "m_live_mv names one stage twice")
        assets = {}
        for row in deck:
            if master.execute("SELECT 1 FROM m_live_stage WHERE id=?", (row["live_stage_master_id"],)).fetchone() is None:
                add("deck", f"deck stage {row['live_stage_master_id']} has no m_live_stage row")
            asset = master.execute("SELECT * FROM m_live_3d_asset WHERE id=?",
                                   (row["live_3d_asset_master_id"],)).fetchone()
            if asset is None or not asset["timeline"]:
                add("deck", f"deck asset {row['live_3d_asset_master_id']} has no m_live_3d_asset row with a timeline")
                continue
            if master.execute("SELECT 1 FROM m_live_stage WHERE id=?", (asset["live_stage_master_id"],)).fetchone() is None:
                add("deck", f"asset {asset['id']} plays stage {asset['live_stage_master_id']}, which has no "
                            "m_live_stage row")
            assets[asset["id"]] = asset
        if assets and master.execute(
                f"SELECT 1 FROM m_live_difficulty WHERE live_id=? AND live_3d_asset_master_id IN "
                f"({','.join('?' * len(assets))}) LIMIT 1", (live_id, *assets)).fetchone() is None:
            add("deck", "no m_live_difficulty row of the live uses a deck asset")

        mapping = [dict(row) for row in master.execute(
            "SELECT position, member_master_id, suit_master_id FROM m_live_member_mapping WHERE mapping_id=? "
            "ORDER BY position", (live["live_member_mapping_id"],))]
        if [row["position"] for row in mapping] != list(range(1, len(mapping) + 1)) or not mapping:
            add("live", f"member mapping {live['live_member_mapping_id']} positions "
                        f"{[row['position'] for row in mapping]} are not 1..n")
        for row in mapping:
            if row["suit_master_id"] is None:
                continue  # 43 stock MV lives leave a slot's suit to the player's deck
            suit = master.execute("SELECT member_m_id, model_asset_path FROM m_suit WHERE id=?",
                                  (row["suit_master_id"],)).fetchone()
            if suit is None or suit[0] != row["member_master_id"] or not suit[1]:
                add("live", f"slot {row['position']}: suit {row['suit_master_id']} is no 3D suit of member "
                            f"{row['member_master_id']}")
        unit = live["member_unit"]
        if unit is not None and unit != OTHER_UNIT:
            members = {row[0] for row in master.execute(
                "SELECT member_m_id FROM m_member_unit_detail WHERE member_unit=?", (unit,))}
            if not members or members != {row["member_master_id"] for row in mapping}:
                add("unit", f"member_unit {unit} has members {sorted(members)}, the cast is "
                            f"{sorted({row['member_master_id'] for row in mapping})}")

        from mv_studio_manage import REGIONS

        for column in TEXT_COLUMNS:
            value = live[column]
            if value is None:
                continue
            prefix, _, key = value.partition(".")
            dictionaries = []
            for path in sorted(directory.glob(f"dictionary_*_{prefix}.db")):
                language = path.name.split("_")[1]
                if (region in REGIONS and language not in REGIONS[region]
                        and not (directory / f"asset_a_{language}.db").exists()
                        and not (directory / f"asset_i_{language}.db").exists()):
                    note("text", f"{path.name} has no supported MV catalog in {region}")
                    continue
                dictionaries.append(path)
            if not key or not dictionaries:
                add("text", f"m_live.{column} {value!r} names no dictionary of this region")
            for path in dictionaries:
                with closing(_connect(path)) as dictionary:
                    if dictionary.execute("SELECT 1 FROM m_dictionary WHERE id=?", (key,)).fetchone() is None:
                        add("text", f"m_live.{column} {value!r} is not in {path.name}")

        for path in sorted(directory.glob("asset_a_*.db")):
            if catalogs is not None and path.name in catalogs:
                _catalog_findings(catalogs[path.name], path.name, live, assets, master, add, note)
                continue
            with closing(_connect(path)) as database:
                _catalog_findings(_Catalog(database), path.name, live, assets, master, add, note)
    return {"rule": RULE, "liveId": live_id, "failures": failures, "notes": notes,
            "deck": [[row["live_stage_master_id"], row["position"], row["live_3d_asset_master_id"]] for row in deck]}


def stock_report(root, region="gl"):
    """findings() over every stock MV live of a root: {live id: failures} of the lives that fail, and the count."""
    with closing(_connect(Path(root) / "assets/db" / region / "masterdata.db")) as master:
        lives = stock_lives(master)
        decks = stock_decks(master)
    failed, noted = {}, 0
    paths = sorted((Path(root) / "assets/db" / region).glob("asset_a_*.db"))
    databases = [_connect(path) for path in paths]
    try:
        catalogs = {path.name: _Catalog(database) for path, database in zip(paths, databases)}
        for live in lives:
            result = findings(root, live, region=region, decks=decks, catalogs=catalogs)
            if result["failures"]:
                failed[live] = result["failures"]
            noted += bool(result["notes"])
    finally:
        for database in databases:
            database.close()
    return {"rule": RULE, "lives": len(lives), "decks": sorted(list(item) for item in decks), "failed": failed,
            "livesWithNotes": noted}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stock", type=Path, help="check every stock MV live of this root")
    parser.add_argument("--root", type=Path, help="an installed root")
    parser.add_argument("--live", type=int, help="the live id to check in --root")
    args = parser.parse_args(argv)
    if args.stock:
        report = stock_report(args.stock)
        print(json.dumps(report, indent=1))
        return 0 if not report["failed"] else 1
    if not (args.root and args.live):
        parser.error("give --stock ROOT, or --root ROOT --live ID")
    result = findings(args.root, args.live)
    print(json.dumps(result, indent=1))
    return 0 if not result["failures"] else 1


if __name__ == "__main__":
    sys.exit(main())
