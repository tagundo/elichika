"""Host-side assert after a pack install (batch check C5): the MV-only song has chartless Beginner/Intermediate aliases.

A new account's last difficulty is Beginner (10001101); an MV-only song without a type-10/20 row hangs on
"Now Loading" after the MV Play tap (KeyNotFoundException in LiveMusicSelectController.get_DecidedDifficultyId).
Elichika 679a5794 writes the aliases in the install transaction (mv_song_catalog_delta.apply_delta) and again at
every server start (clientdb/upgrades MVOnlyDifficultyAliases). This reads the server's GL masterdata read-only:

  * rows live*1000+101 (type 10) and live*1000+201 (type 20) exist for the live and equal its Advanced row
    live*1000+301 (type 30) except id, type, skip_master_id/autoplay_requirement_id (NULL) and is_count_target (0);
  * neither alias has a chart file (assets/stages/<id>.json) or a chart constant (m_live_difficulty_const);
  * the server's own rule (mv_studio_manage.difficulty_alias_rows) reports both aliases, when the checkout has it.

usage: assert_aliases.py --server CHECKOUT --live LIVE_ID [--region gl]
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

OVERRIDES = {"skip_master_id": None, "autoplay_requirement_id": None, "is_count_target": 0}


def check(server, live, region="gl"):
    issues = []
    path = Path(server) / "assets" / "db" / region / "masterdata.db"
    advanced = live * 1000 + 301
    aliases = {live * 1000 + 101: 10, live * 1000 + 201: 20}
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        base = db.execute("SELECT * FROM m_live_difficulty WHERE live_difficulty_id=?", (advanced,)).fetchone()
        if base is None or base["live_id"] != live or base["live_difficulty_type"] != 30:
            return [f"live {live}: no Advanced row {advanced} of type 30"], {}
        constants = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='m_live_difficulty_const'"
                               ).fetchone() is not None
        rows = {}
        for identifier, kind in aliases.items():
            row = db.execute("SELECT * FROM m_live_difficulty WHERE live_difficulty_id=?", (identifier,)).fetchone()
            if row is None:
                issues.append(f"live {live}: alias {identifier} (type {kind}) is missing")
                continue
            want = {**dict(base), "live_difficulty_id": identifier, "live_difficulty_type": kind, **OVERRIDES}
            have = dict(row)
            if have != want:
                diff = sorted(key for key in want if have.get(key) != want[key])
                issues.append(f"live {live}: alias {identifier} differs from the Advanced row rule in {diff}")
            if constants and db.execute("SELECT 1 FROM m_live_difficulty_const WHERE id=?", (identifier,)).fetchone():
                issues.append(f"live {live}: alias {identifier} has a chart constant")
            chart = Path(server) / "assets" / "stages" / f"{identifier}.json"
            if chart.exists() or chart.is_symlink():
                issues.append(f"live {live}: alias {identifier} has a chart file")
            rows[str(identifier)] = kind
        others = db.execute("SELECT live_difficulty_id, live_difficulty_type FROM m_live_difficulty WHERE live_id=? "
                            "AND live_difficulty_type IN (10, 20) AND live_difficulty_id NOT IN (?, ?)",
                            (live, *aliases)).fetchall()
        if others:
            issues.append(f"live {live}: other type 10/20 rows {[tuple(r) for r in others]}")
        server_rule = None
        if (Path(server) / "mv_studio_manage.py").is_file():
            sys.path.insert(0, str(Path(server).resolve()))
            try:
                from mv_studio_manage import difficulty_alias_rows
                server_rule = {str(k): v for k, v in difficulty_alias_rows(db, Path(server).resolve(), live).items()}
            finally:
                sys.path.pop(0)
            if server_rule != {str(k): v for k, v in aliases.items()}:
                issues.append(f"live {live}: the server rule reports {server_rule}")
    return issues, {"aliases": rows, "serverRule": server_rule}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True, type=Path)
    parser.add_argument("--live", required=True, type=int)
    parser.add_argument("--region", default="gl", choices=("gl", "jp"))
    args = parser.parse_args()
    issues, found = check(args.server, args.live, args.region)
    print(json.dumps({"live": args.live, "pass": not issues, "issues": issues, **found}, sort_keys=True))
    return 1 if issues else 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main())
