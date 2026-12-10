#!/usr/bin/env python3
"""Install delivered MV files into copies of a stock GL runtime, remove them with Remove MV, compare.

Each scenario runs in its own new folder under --work, which is deleted afterwards unless --keep
is given. Packs are read only through the hardened installer readers. Run with ``python3 -I -B``.

  python3 -I -B qa/native-mv/server/mv_remove_scenarios.py --stock STOCK_GL_DIR --work NEW_DIR \\
      --daring-r2 R2.sifasmv --daring-r16 R16.sifasmv --daring-r17 R17.sifasmv \\
      --s0540-r27 R27.sifasmv --s0540-r28 R28.sifasmv [--only S1,S3] [--out result.json]

Scenarios (each needs the packs it names; one without them is reported as skipped):

  S1 Daring R17 fresh install, remove: every GL catalog equals stock row for row, the main package
     header is the original one, no song file is left; restoring the backup brings the install back.
  S2 Daring R16 then R17 (update), remove: equals stock.
  S3 Daring R2 (own costume, in an MV deck, another song's deck and the home screen) then R17,
     remove: equals stock; the player's costumes go back to owned original costumes.
  S4 0540 R27 then R28 (own costume, chartless difficulty aliases), remove: equals stock.
  S5 Daring R17 and 0540 R28 together: removing Daring leaves exactly the 0540-only install;
     removing 0540 then equals stock with the original main header.
  S6 Daring R17 installed by an Elichika without install records, R17 file in the MV folder:
     found through the file; equals stock except the recounted main header.
  S7 The same without the file: only the song's rows and MV files go; reports what is left.
  S8 An install that stopped before its catalog commit: Remove MV lists and removes it.
  S9 Remove twice: the second review is refused as not installed and changes nothing.
  S10 Remove, then install again: R17 after removal, then the older R16 fresh, then R17 over it.
  S11 0540 R27, remove, then R28 fresh (the "remove the old 0540, install the new one" route).
  S12 Refusals that change nothing: an original song, JP, a running server, an out-of-date review.
  S13 0540 R28 next to Daring R17, with 0540's costume in Daring's MV deck and on the home screen:
      removing 0540 leaves Daring's catalogs exactly as before, gives the slots an original costume
      and takes back 0540's costume; Daring reinstalls unchanged and is then removed to stock.
  S14 S3's Daring R2 then R17 with the saved costumes, installed without install records: once with
      R17's MV file in the MV folder, once without it (what is left is reported, never a stock row).
  PACK:<file> Every --pack given (for example 0550, Susume or 0540 R29 builds): fresh install, remove,
      equals stock with no file left.
"""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

import mv_song_ledger as ledger  # noqa: E402
import mv_song_pack  # noqa: E402
import mv_song_remove as remover  # noqa: E402

GL = Path("assets/db/gl")
SKIP_TABLES = {"sqlite_sequence", "sqlite_stat1"}


def _connect(path):
    return closing(sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True))


def tables(path):
    with _connect(path) as db:
        return {name: sql for name, sql in db.execute("SELECT name, sql FROM sqlite_master WHERE type='table'")
                if name not in SKIP_TABLES}


def schema(path):
    """Every schema entry (tables, indexes, triggers, views, with their SQL) and the user version."""
    with _connect(path) as db:
        entries = {(kind, name, table, sql) for kind, name, table, sql in db.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master") if table not in SKIP_TABLES}
        return entries, db.execute("PRAGMA user_version").fetchone()[0]


def diff_db(left, right, *, ignore=()):
    """{table: (rows only left, rows only right, samples)} plus schema differences.

    Rows are compared as multisets (each distinct row with its count), so a duplicated or missing copy
    of a row counts; the schema is compared entry by entry, index and trigger SQL included."""
    result = {}
    (a_schema, a_version), (b_schema, b_version) = schema(left), schema(right)
    for kind, name, table, sql in sorted(a_schema ^ b_schema, key=repr):
        if table in ignore:
            continue
        side = "left" if (kind, name, table, sql) in a_schema else "right"
        result.setdefault(f"{kind}:{name}", {})[side] = (sql or "")[:240]
    if a_version != b_version:
        result["user_version"] = {"left": a_version, "right": b_version}
    a, b = tables(left), tables(right)
    with closing(sqlite3.connect(Path(left).as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS other", (Path(right).as_uri() + "?mode=ro",))
        for name in sorted(set(a) & set(b)):
            if name in ignore:
                continue
            quoted = '"' + name.replace('"', '""') + '"'
            columns = [row[1] for row in db.execute(f"PRAGMA main.table_info({quoted})")]
            if columns != [row[1] for row in db.execute(f"PRAGMA other.table_info({quoted})")]:
                continue  # reported above as a schema difference
            fields = ",".join('"' + column.replace('"', '""') + '"' for column in columns)
            grouped = lambda schema: f"SELECT {fields}, count(*) FROM {schema}.{quoted} GROUP BY {fields}"
            left_only = db.execute(f"{grouped('main')} EXCEPT {grouped('other')}").fetchall()
            right_only = db.execute(f"{grouped('other')} EXCEPT {grouped('main')}").fetchall()
            if left_only or right_only:
                result[name] = {"left": len(left_only), "right": len(right_only),
                                "samples": [repr(row)[:240] for row in (left_only[:3] + right_only[:3])]}
    return result


def diff_runtime(left, right, *, ignore=()):
    found = {}
    for path in sorted((Path(left) / GL).glob("*.db")):
        changed = diff_db(path, Path(right) / GL / path.name, ignore=ignore)
        if changed:
            found[path.name] = changed
    return found


def snapshot(root, target):
    target = Path(target)
    shutil.rmtree(target, ignore_errors=True)
    (target / GL).mkdir(parents=True)
    for path in (Path(root) / GL).glob("*.db"):
        shutil.copy2(path, target / GL / path.name)
    if (Path(root) / "userdata.db").exists():
        shutil.copy2(Path(root) / "userdata.db", target / "userdata.db")
    return target


def make_runtime(stock, folder):
    root = Path(folder) / "runtime"
    (root / GL).mkdir(parents=True)
    for path in sorted(Path(stock).glob("*.db")):
        shutil.copy2(path, root / GL / path.name)
    with _connect(root / GL / "masterdata.db") as master:
        home = master.execute("SELECT member_m_id, suit_m_id FROM m_member_init ORDER BY 1").fetchall()
    with closing(sqlite3.connect(root / "userdata.db")) as db, db:
        slots = lambda kind, count: ",".join(f"{kind}_{slot} TEXT, suit_master_id_{slot} TEXT"
                                             for slot in range(1, count + 1))
        db.executescript(f"""
            CREATE TABLE u_suit(user_id INTEGER, suit_master_id INTEGER, is_new INTEGER,
              PRIMARY KEY(user_id, suit_master_id));
            CREATE TABLE u_member(user_id INTEGER, member_master_id INTEGER, suit_master_id INTEGER,
              PRIMARY KEY(user_id, member_master_id));
            CREATE TABLE u_live_deck(user_id INTEGER, user_live_deck_id INTEGER, {slots('card_master_id', 9)},
              PRIMARY KEY(user_id, user_live_deck_id));
            CREATE TABLE u_live_mv_deck(user_id INTEGER, live_master_id INTEGER, {slots('member_master_id', 12)},
              PRIMARY KEY(user_id, live_master_id));
            CREATE TABLE u_live_mv_deck_custom(user_id INTEGER, live_master_id INTEGER,
              {slots('member_master_id', 12)}, PRIMARY KEY(user_id, live_master_id));
            CREATE TABLE u_live_difficulty(user_id INTEGER, live_difficulty_id INTEGER, max_score INTEGER,
              PRIMARY KEY(user_id, live_difficulty_id));
            CREATE TABLE u_status(user_id INTEGER PRIMARY KEY, last_live_difficulty_id INTEGER,
              max_score_live_difficulty_master_id TEXT, max_combo_live_difficulty_master_id TEXT);
            CREATE TABLE u_start_live_request(user_id INTEGER PRIMARY KEY, live_difficulty_id INTEGER);
        """)
        db.execute("INSERT INTO u_status VALUES (1, 10001101, 'null', 'null')")
        db.executemany("INSERT INTO u_suit VALUES (1, ?, 0)", [(suit,) for _, suit in home] + [(400063008,)])
        db.executemany("INSERT INTO u_member VALUES (1, ?, ?)", home)
    return root


def install(root, pack):
    started = time.monotonic()
    result = mv_song_pack.install_package(root, pack)
    return {"pack": Path(pack).name, "catalog": result["catalog"], "seconds": round(time.monotonic() - started, 1)}


def remove(root, live_id, pack_dirs=()):
    started = time.monotonic()
    review = remover.plan(root, live_id, pack_dirs=list(pack_dirs))
    if review["blocked"]:
        raise AssertionError(f"blocked: {review['blocked']}")
    result = remover.remove(root, live_id, review_token=review["review_token"], pack_dirs=list(pack_dirs), log=None)
    summary = review["summary"]
    return {"liveId": live_id, "source": summary["source"], "rows": sum(sum(t.values()) for t in summary["rows"].values()),
            "mainPackage": sorted(set(summary["mainPackage"].values())), "files": len(summary["files"]),
            "packs": len(summary["packs"]["move"]), "unclaimed": summary["packs"]["unclaimed"],
            "kept": summary["kept"], "costumes": summary["costumes"],
            "users": summary["users"], "warnings": result["warnings"], "backup": Path(result["backup"]).name,
            "seconds": round(time.monotonic() - started, 1)}, result


def leftovers(root):
    skip = ("assets/db/", "userdata.db", "backup_db/", ".database-maintenance.lock")
    return sorted(str(path.relative_to(root)) for path in Path(root).rglob("*")
                  if path.is_file() and not str(path.relative_to(root)).startswith(skip))


def user(root, sql, *values):
    with closing(sqlite3.connect(Path(root) / "userdata.db")) as db, db:
        return db.execute(sql, values).fetchall()


def restore(root, backup):
    import database_restore

    cwd = os.getcwd()
    os.chdir(root)
    try:
        with patch("builtins.print"):
            outcome = database_restore.restore_from_backup(str(backup))
    finally:
        os.chdir(cwd)
    shutil.rmtree(outcome["pre_backup_path"] if os.path.isabs(outcome["pre_backup_path"])
                  else Path(root) / outcome["pre_backup_path"], ignore_errors=True)
    return outcome


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def scenario_s1(ctx):
    root, stock = ctx["root"], ctx["stock_root"]
    steps = [install(root, ctx["packs"]["daring_r17"])]
    installed = snapshot(root, ctx["folder"] / "installed")
    files = leftovers(root)
    removal, result = remove(root, 93004)
    steps.append(removal)
    differences = diff_runtime(root, stock)
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    check(removal["mainPackage"] == ["restored"], "main header not restored")
    outcome = restore(root, result["backup"])
    check(not outcome["failed"], f"restore failed: {outcome['failed']}")
    check(not diff_runtime(root, installed), "restored catalogs differ from the installed state")
    check(leftovers(root) == files, "restored files differ from the installed files")
    check([item["liveId"] for item in remover.list_installed(root)] == [93004], "restored song not listed")
    return steps


def scenario_s2(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["daring_r16"]), install(root, ctx["packs"]["daring_r17"])]
    removal, _ = remove(root, 93004)
    steps.append(removal)
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    return steps


def scenario_s3(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["daring_r2"])]
    with _connect(root / GL / "masterdata.db") as db:
        own = db.execute("SELECT suit_master_id, member_master_id FROM m_live_member_mapping WHERE mapping_id=93004 "
                         "AND suit_master_id BETWEEN 1000930040 AND 1000930049").fetchall()
    check(own, "R2 has no own costume")
    suit, member = own[0]
    user(root, "INSERT INTO u_suit VALUES (1, ?, 0)", suit)
    user(root, "UPDATE u_member SET suit_master_id=? WHERE member_master_id=?", suit, member)
    user(root, "INSERT INTO u_live_mv_deck (user_id, live_master_id, member_master_id_1, suit_master_id_1) "
               "VALUES (1, 93004, ?, ?)", str(member), str(suit))
    user(root, "INSERT INTO u_live_mv_deck (user_id, live_master_id, member_master_id_1, suit_master_id_1) "
               "VALUES (1, 1001, ?, ?)", str(member), str(suit))
    user(root, "INSERT INTO u_live_difficulty VALUES (1, 93004301, 1)")
    steps.append(install(root, ctx["packs"]["daring_r17"]))
    removal, _ = remove(root, 93004)
    steps.append(removal)
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    check(user(root, "SELECT COUNT(*) FROM u_suit WHERE suit_master_id=?", suit) == [(0,)], "own costume still owned")
    check(user(root, "SELECT COUNT(*) FROM u_live_mv_deck WHERE live_master_id=93004") == [(0,)], "MV deck left")
    back = user(root, "SELECT suit_master_id_1 FROM u_live_mv_deck WHERE live_master_id=1001")
    home = user(root, "SELECT suit_master_id FROM u_member WHERE member_master_id=?", member)
    check(back and back[0][0] != str(suit) and home and home[0][0] != suit, "costumes not returned")
    steps.append({"returnedCostumes": {"deck": back[0][0], "home": home[0][0], "removed": suit}})
    return steps


def scenario_s4(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["s0540_r27"]), install(root, ctx["packs"]["s0540_r28"])]
    with _connect(root / GL / "masterdata.db") as db:
        suit = db.execute("SELECT suit_master_id, member_master_id FROM m_live_member_mapping WHERE mapping_id=93000 "
                          "AND suit_master_id BETWEEN 1000930000 AND 1000930009").fetchall()
    if suit:
        user(root, "INSERT INTO u_suit VALUES (1, ?, 0)", suit[0][0])
        user(root, "UPDATE u_member SET suit_master_id=? WHERE member_master_id=?", suit[0][0], suit[0][1])
    removal, _ = remove(root, 93000)
    steps.append(removal)
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    if suit:
        home = user(root, "SELECT suit_master_id FROM u_member WHERE member_master_id=?", suit[0][1])
        check(home and home[0][0] != suit[0][0], "home costume not returned")
    return steps


def scenario_s5(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["s0540_r28"])]
    only_0540 = snapshot(root, ctx["folder"] / "only-0540")
    steps.append(install(root, ctx["packs"]["daring_r17"]))
    removal, _ = remove(root, 93004)
    steps.append(removal)
    differences = diff_runtime(root, only_0540)
    check(not differences, f"0540 install changed: {differences}")
    shutil.rmtree(only_0540)
    removal, _ = remove(root, 93000)
    steps.append(removal)
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(removal["mainPackage"] == ["restored"], "main header not restored after the last pack song")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    return steps


def _forget_records(root):
    with closing(sqlite3.connect(root / GL / "masterdata.db")) as db, db:
        db.execute(f"DROP TABLE {ledger.INSTALLS}")
        db.execute(f"DROP TABLE {ledger.ORIGINS}")


def scenario_s6(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["daring_r17"])]
    _forget_records(root)
    folder = ctx["folder"] / "mvsong"
    folder.mkdir()
    shutil.copy2(ctx["packs"]["daring_r17"], folder / Path(ctx["packs"]["daring_r17"]).name)
    removal, _ = remove(root, 93004, pack_dirs=[folder])
    steps.append(removal)
    check(removal["source"] == "pack", "the MV file was not used")
    differences = diff_runtime(root, ctx["stock_root"])
    unexpected = {name: {table: value for table, value in changed.items() if table != "m_asset_package"}
                  for name, changed in differences.items()}
    check(not any(unexpected.values()), f"catalogs differ from stock: {unexpected}")
    check(all(changed["m_asset_package"]["left"] == changed["m_asset_package"]["right"] == 1
              for changed in differences.values()), "more than the main header differs")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    steps.append({"mainHeaderRecounted": sorted(differences)})
    return steps


def scenario_s7(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["daring_r17"])]
    _forget_records(root)
    removal, _ = remove(root, 93004)
    steps.append(removal)
    check(removal["source"] == "derived", "not removed from the song's own rows")
    differences = diff_runtime(root, ctx["stock_root"])
    headers = {name: changed.pop("m_asset_package", None) for name, changed in differences.items()}
    check(all(header is None or header["left"] == header["right"] == 1 for header in headers.values()),
          "more than the main header differs in the package headers")
    residue = {name: {table: value.get("left", value) for table, value in changed.items()}
               for name, changed in differences.items() if changed}
    check(not any(value.get("right") for changed in differences.values() for value in changed.values()),
          f"a stock row was removed: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    steps.append({"leftRows": residue})
    return steps


def scenario_s8(ctx):
    root = ctx["root"]
    real = mv_song_pack.apply_delta

    def stop(target, delta, **options):
        if not options.get("dry_run"):
            raise OSError("stopped before the catalog commit")
        return real(target, delta, **options)

    with patch.object(mv_song_pack, "apply_delta", side_effect=stop):
        try:
            mv_song_pack.install_package(root, ctx["packs"]["daring_r17"])
        except OSError:
            pass
    listed = remover.list_installed(root)
    check([item["kind"] for item in listed] == ["incomplete"], f"not listed as incomplete: {listed}")
    published = leftovers(root)
    removal, _ = remove(root, 93004)
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    return [{"publishedFiles": len(published)}, removal]


def _bytes(root):
    return {str(path.relative_to(root)): path.read_bytes()
            for path in [*sorted((Path(root) / GL).glob("*.db")), Path(root) / "userdata.db"]}


def _refused(call, message):
    try:
        call()
    except ValueError as error:
        check(str(error) == message, f"refused with {error!r}, expected {message!r}")
        return str(error)
    raise AssertionError(f"not refused: {message}")


def scenario_s9(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["daring_r17"])]
    removal, _ = remove(root, 93004)
    steps.append(removal)
    before = _bytes(root)
    steps.append({"secondReview": _refused(lambda: remover.plan(root, 93004, pack_dirs=[]), remover.SELECT)})
    check(_bytes(root) == before, "a refused second removal changed the databases")
    check(remover.list_installed(root) == [], "the removed song is still listed")
    return steps


def scenario_s10(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["daring_r17"])]
    steps.append(remove(root, 93004)[0])
    steps.append(install(root, ctx["packs"]["daring_r17"]))
    check(steps[-1]["catalog"]["alreadyPresent"] == 0, "the reinstall found rows of the removed install")
    steps.append(remove(root, 93004)[0])
    steps.append(install(root, ctx["packs"]["daring_r16"]))
    steps.append(install(root, ctx["packs"]["daring_r17"]))
    steps.append(remove(root, 93004)[0])
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    return steps


def scenario_s11(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["s0540_r27"])]
    steps.append(remove(root, 93000)[0])
    steps.append(install(root, ctx["packs"]["s0540_r28"]))
    check(steps[-1]["catalog"]["alreadyPresent"] == 0, "the fresh install found rows of the removed one")
    steps.append(remove(root, 93000)[0])
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    return steps


def scenario_s12(ctx):
    import costume_management

    root = ctx["root"]
    steps = [install(root, ctx["packs"]["daring_r17"])]
    before = _bytes(root)
    review = remover.plan(root, 93004, pack_dirs=[])
    refusals = {"originalSong": _refused(lambda: remover.plan(root, 10001, pack_dirs=[]), remover.SELECT),
                "jp": _refused(lambda: remover.plan(root, 93004, region="jp"), remover.GL_ONLY),
                "staleToken": _refused(lambda: remover.remove(root, 93004, review_token="0" * 64, pack_dirs=[],
                                                              log=None), remover.STALE)}

    def running():
        raise costume_management.ManagementError("The Elichika server is still running; deletion was not started")

    with patch.object(costume_management, "assert_server_stopped", running):
        refusals["serverRunning"] = _refused(lambda: remover.remove(
            root, 93004, review_token=review["review_token"], pack_dirs=[], log=None), remover.STOP_SERVER)
    check(_bytes(root) == before, "a refusal changed the databases")
    check(not (Path(os.environ["SUKUSTA_BACKUP_ROOT"])).exists() or not any(
        Path(os.environ["SUKUSTA_BACKUP_ROOT"]).rglob("*.mv-remove.json")), "a refusal left a backup")
    steps.append(refusals)
    return steps


def scenario_s13(ctx):
    root = ctx["root"]
    steps = [install(root, ctx["packs"]["daring_r17"])]
    only_daring = snapshot(root, ctx["folder"] / "only-daring")
    daring_files = leftovers(root)
    steps.append(install(root, ctx["packs"]["s0540_r28"]))
    with _connect(root / GL / "masterdata.db") as db:
        own = db.execute("SELECT suit_master_id, member_master_id, position FROM m_live_member_mapping "
                         "WHERE mapping_id=93000 AND suit_master_id BETWEEN 1000930000 AND 1000930009").fetchall()
    check(own, "0540 R28 has no own costume")
    suit, member, _ = own[0]
    user(root, "INSERT INTO u_suit VALUES (1, ?, 0)", suit)
    user(root, "UPDATE u_member SET suit_master_id=? WHERE member_master_id=?", suit, member)
    user(root, "INSERT INTO u_live_mv_deck (user_id, live_master_id, member_master_id_1, suit_master_id_1) "
               "VALUES (1, 93004, ?, ?)", str(member), str(suit))
    removal, _ = remove(root, 93000)
    steps.append(removal)
    differences = diff_runtime(root, only_daring)
    check(not differences, f"Daring's catalogs changed: {differences}")
    check(leftovers(root) == daring_files, "Daring's files changed")
    deck = user(root, "SELECT member_master_id_1, suit_master_id_1 FROM u_live_mv_deck WHERE live_master_id=93004")
    home = user(root, "SELECT suit_master_id FROM u_member WHERE member_master_id=?", member)
    check(deck and deck[0][0] == str(member) and deck[0][1] not in (str(suit), None), f"Daring deck slot: {deck}")
    check(home and home[0][0] != suit, "home costume not returned")
    check(user(root, "SELECT COUNT(*) FROM u_suit WHERE suit_master_id=?", suit) == [(0,)], "0540 costume still owned")
    steps.append({"daringDeck": deck[0], "home": home[0][0], "removed": suit})
    again = install(root, ctx["packs"]["daring_r17"])
    check(again["catalog"]["inserted"] == again["catalog"]["updated"] == again["catalog"]["deleted"] == 0,
          f"reinstalling Daring changed rows: {again}")
    steps.append(again)
    steps.append(remove(root, 93004)[0])
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    shutil.rmtree(only_daring)
    return steps


def scenario_s14(ctx):
    steps = []
    for variant in ("with-file", "without-file"):
        root = make_runtime(ctx["stock"], ctx["folder"] / variant)
        os.environ["SUKUSTA_BACKUP_ROOT"] = str(ctx["folder"] / variant / "backups")
        steps.append(install(root, ctx["packs"]["daring_r2"]))
        with _connect(root / GL / "masterdata.db") as db:
            suit, member = db.execute("SELECT suit_master_id, member_master_id FROM m_live_member_mapping "
                                      "WHERE mapping_id=93004 AND suit_master_id BETWEEN 1000930040 AND 1000930049"
                                      ).fetchone()
        user(root, "INSERT INTO u_suit VALUES (1, ?, 0)", suit)
        user(root, "UPDATE u_member SET suit_master_id=? WHERE member_master_id=?", suit, member)
        user(root, "INSERT INTO u_live_mv_deck (user_id, live_master_id, member_master_id_1, suit_master_id_1) "
                   "VALUES (1, 1001, ?, ?)", str(member), str(suit))
        steps.append(install(root, ctx["packs"]["daring_r17"]))
        _forget_records(root)
        folders = []
        if variant == "with-file":
            folder = ctx["folder"] / variant / "mvsong"
            folder.mkdir()
            shutil.copy2(ctx["packs"]["daring_r17"], folder / Path(ctx["packs"]["daring_r17"]).name)
            folders = [folder]
        removal, _ = remove(root, 93004, pack_dirs=folders)
        removal["variant"] = variant
        steps.append(removal)
        check(removal["source"] == ("pack" if folders else "derived"), f"found by {removal['source']}")
        differences = diff_runtime(root, ctx["stock_root"])
        # Without install records the main package header is recounted: one changed row per catalog.
        headers = {name: changed.pop("m_asset_package", None) for name, changed in differences.items()}
        check(all(header is None or header["left"] == header["right"] == 1 for header in headers.values()),
              f"more than the main header differs in the package headers: {headers}")
        check(not any(value.get("right") for changed in differences.values() for value in changed.values()),
              f"a stock row was removed: {differences}")
        if folders:
            check(not any(differences.values()), f"rows left: {differences}")
            check(leftovers(root) == [], f"files left: {leftovers(root)}")
        else:
            # Only the older version's MV files may stay: their pack rows and files, shown in the review
            # as files no installed MV claims.
            unclaimed = removal["unclaimed"]
            check(all(set(changed) <= {"m_asset_pack"} and changed["m_asset_pack"]["left"] == len(unclaimed)
                      for changed in differences.values() if changed), f"rows left: {differences}")
            check(leftovers(root) == sorted(f"static/{pack}" for pack in unclaimed),
                  f"files left that the review did not show: {leftovers(root)}")
            steps.append({"leftRows": {name: {table: value.get("left") for table, value in changed.items()}
                                       for name, changed in differences.items() if changed},
                          "unclaimedPacks": len(unclaimed)})
        check(user(root, "SELECT COUNT(*) FROM u_suit WHERE suit_master_id=?", suit) == [(0,)], "costume still owned")
        back = user(root, "SELECT suit_master_id_1 FROM u_live_mv_deck WHERE live_master_id=1001")
        check(back and back[0][0] != str(suit), "deck costume not returned")
        shutil.rmtree(ctx["folder"] / variant, ignore_errors=True)
    return steps


def scenario_pack(ctx):
    root, pack = ctx["root"], ctx["pack"]
    steps = [install(root, pack)]
    with _connect(root / GL / "masterdata.db") as db:
        live_id, = db.execute(f"SELECT live_id FROM {remover.RECEIPTS}").fetchone()
    removal, _ = remove(root, live_id)
    steps.append(removal)
    differences = diff_runtime(root, ctx["stock_root"])
    check(not differences, f"catalogs differ from stock: {differences}")
    check(leftovers(root) == [], f"files left: {leftovers(root)}")
    return steps


SCENARIOS = {"S1": (scenario_s1, ("daring_r17",)), "S2": (scenario_s2, ("daring_r16", "daring_r17")),
             "S3": (scenario_s3, ("daring_r2", "daring_r17")), "S4": (scenario_s4, ("s0540_r27", "s0540_r28")),
             "S5": (scenario_s5, ("s0540_r28", "daring_r17")), "S6": (scenario_s6, ("daring_r17",)),
             "S7": (scenario_s7, ("daring_r17",)), "S8": (scenario_s8, ("daring_r17",)),
             "S9": (scenario_s9, ("daring_r17",)), "S10": (scenario_s10, ("daring_r16", "daring_r17")),
             "S11": (scenario_s11, ("s0540_r27", "s0540_r28")), "S12": (scenario_s12, ("daring_r17",)),
             "S13": (scenario_s13, ("daring_r17", "s0540_r28")), "S14": (scenario_s14, ("daring_r2", "daring_r17"))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stock", required=True, type=Path, help="stock assets/db/gl folder (read only)")
    parser.add_argument("--work", required=True, type=Path, help="new folder for the scenario runtimes")
    for name in ("daring-r2", "daring-r16", "daring-r17", "s0540-r27", "s0540-r28"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--pack", type=Path, action="append", default=[],
                        help="another MV file to install and remove on its own (repeatable)")
    parser.add_argument("--only", help="comma-separated scenario names")
    parser.add_argument("--out", type=Path, help="write the results as JSON")
    parser.add_argument("--keep", action="store_true", help="keep each scenario folder")
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=False)
    packs = {name: getattr(args, name) for name in ("daring_r2", "daring_r16", "daring_r17", "s0540_r27", "s0540_r28")}
    # The stock catalogs are only read (diff_runtime opens them read-only): link instead of copying.
    stock_root = args.work / "stock"
    (stock_root / GL).parent.mkdir(parents=True)
    (stock_root / GL).symlink_to(args.stock.resolve(), target_is_directory=True)
    results = {}
    extra = {f"PACK:{path.name}": path for path in args.pack}
    selected = args.only.split(",") if args.only else list(SCENARIOS) + list(extra)
    for name in selected:
        run, needs = SCENARIOS[name] if name in SCENARIOS else (scenario_pack, ())
        if not all(packs[need] for need in needs):
            results[name] = {"status": "skipped", "needs": list(needs)}
            print(f"{name}: skipped (needs {', '.join(needs)})", flush=True)
            continue
        folder = args.work / name.replace(":", "-")
        folder.mkdir()
        os.environ["SUKUSTA_BACKUP_ROOT"] = str(folder / "backups")
        started = time.monotonic()
        try:
            root = make_runtime(args.stock, folder)
            steps = run({"root": root, "folder": folder, "packs": packs, "stock_root": stock_root,
                         "stock": args.stock, "pack": extra.get(name)})
            results[name] = {"status": "passed", "steps": steps}
        except Exception as error:  # report every scenario
            results[name] = {"status": "failed", "error": f"{type(error).__name__}: {error}"[:4000]}
        results[name]["seconds"] = round(time.monotonic() - started, 1)
        print(f"{name}: {results[name]['status']} ({results[name]['seconds']} s)"
              + (f" {results[name].get('error', '')[:600]}" if results[name]["status"] == "failed" else ""),
              flush=True)
        if not args.keep:
            shutil.rmtree(folder, ignore_errors=True)
    shutil.rmtree(stock_root, ignore_errors=True)
    if args.out:
        args.out.write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str))
    return 0 if all(result["status"] != "failed" for result in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
