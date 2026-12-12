#!/usr/bin/env python3
"""SIFAC song x stage links: the "link" object of a stage entry in assetdata/sifac_stage_library.json.

A SIFAC MV is installed with its own ported stage. The same song built on another library stage
(port_song --stage, every gate passed) gives that stage's bundle and Timeline; a stage entry's link
lists those builds, one entry per song:

  {"format": "elichika.sifac-stage-link/1",
   "stage_sha256": the sha256 of the stage entry the songs were built for,
   "songs": [{"live_id": 93580,
              "base": sha256 of the song's own-stage install catalog (the MV install receipt digest),
              "gates": sha256 of the pair build's gates.json,
              "assets": [[table, asset_path, from_pack, from_size, sha256, size, [dependencies]], ...]}]}

qa/native-mv/server/sifac_stage_link_build.py writes links and the link files. Elichika serves a
link file like a stage file (handler/asset/sifac_stages.go), swaps the song's GL Android rows at
server start when the player chose the stage in the server admin page (SIFAC stages) and swaps them
back for the song's own stage (clientdb/upgrades/sifac_stage_links.go). The rules match
assetdata/sifac_stage_links.go; tests/fixtures/sifac_stage_link_cases.json keeps them identical.

  python3 -I sifac_stage_links.py check [--manifest PATH] [--files DIR [--only-present]]

Standard library only; no network access.
"""

import argparse
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import sys

# Under `python3 -I` the script's folder is not on sys.path. The repository root goes last, so it can
# never hide a standard library module.
REPOSITORY = Path(__file__).resolve().parent
if str(REPOSITORY) not in sys.path:
    sys.path.append(str(REPOSITORY))

import sifac_stage_library as library  # noqa: E402

FORMAT = "elichika.sifac-stage-link/1"
MAX_SONGS = 512
MAX_ASSETS = 8
MAX_DEPENDENCIES = 64
MAX_KEY_BYTES = 128
LIVES = (93_000, 200_000)  # the song slots an MV file can install (mv_song_remove._LIVES)
LINK_KEYS = ("format", "stage_sha256", "songs")
SONG_KEYS = ("live_id", "base", "gates", "assets")
# The keys port_song gives a song's own rows (sifac_port_register); stock keys never match.
ASSET_KEYS = {"stage": re.compile(r"mvstage_[0-9a-f]{16}"), "live_timeline": re.compile(r"[0-9a-f]{8}")}
MANAGED_PACK = re.compile(r"mvstudio_[0-9a-f]{16}_[0-9a-f]{12}")
SHA256 = library.SHA256
# What the server keeps in GL masterdata.db while a song plays another stage (Go writes it).
APPLIED_TABLE = "_elichika_sifac_stage_applied"
OWN_STAGE_FIRST = ("This MV plays a SIFAC stage chosen in the server admin page (SIFAC stages). Choose its own "
                   "stage there and restart the server once, then try again.")


def pack_name(stage_id, live_id, sha):
    """A link file's pack name: a digit after the stage id, where a stage file has a "v"."""
    return f"sifacstage_{stage_id}_{live_id}_{sha[:16]}"


def _keys(value, keys, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    missing = [key for key in keys if key not in value]
    if missing:
        raise ValueError(f"{label}: missing field {missing[0]!r}")
    extra = sorted(set(value) - set(keys))
    if extra:
        raise ValueError(f"{label}: unknown field {extra[0]!r}")


def _string(value, name):
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string")
    return value


def _integer(value, name):
    if type(value) is not int:
        raise ValueError(f"{name} must be an integer")
    return value


def _sha(value, name):
    if not SHA256.fullmatch(_string(value, name)):
        raise ValueError(f"{name} must be 64 lowercase hex digits")
    return value


def _valid_key(key):
    try:
        size = len(key.encode("utf-8"))
    except UnicodeEncodeError:
        return False
    return 0 < size <= MAX_KEY_BYTES and not any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in key)


def _asset(stage, live_id, value):
    if not isinstance(value, list):
        raise ValueError("a row must be an array")
    if len(value) != 7:
        raise ValueError("a row must be [table, asset_path, from_pack, from_size, sha256, size, dependencies]")
    table, key, from_pack, from_size, sha, size, dependencies = value
    pattern = ASSET_KEYS.get(_string(table, "table"))
    if pattern is None:
        raise ValueError(f"table {table!r} is not stage or live_timeline")
    if not pattern.fullmatch(_string(key, "asset_path")):
        raise ValueError(f"asset_path {key!r} is not a song-owned {table} key")
    if not MANAGED_PACK.fullmatch(_string(from_pack, "from_pack")):
        raise ValueError(f"from_pack {from_pack!r} is not an installed MV pack name")
    if not 1 <= _integer(from_size, "from_size") <= library.MAX_SIZE:
        raise ValueError(f"from_size {from_size} is outside 1-{library.MAX_SIZE}")
    _sha(sha, "sha256")
    if not 1 <= _integer(size, "size") <= library.MAX_SIZE:
        raise ValueError(f"size {size} is outside 1-{library.MAX_SIZE}")
    if not isinstance(dependencies, list):
        raise ValueError("dependencies must be an array")
    if len(dependencies) > MAX_DEPENDENCIES:
        raise ValueError(f"more than {MAX_DEPENDENCIES} dependencies")
    for index, dependency in enumerate(dependencies):
        if not _valid_key(_string(dependency, "dependency")):
            raise ValueError(f"dependency {index} is empty, longer than {MAX_KEY_BYTES} bytes or holds a control character")
        # str order is code point order, which is UTF-8 byte order (Go compares bytes).
        if index and dependency <= dependencies[index - 1]:
            raise ValueError(f"dependency {index}: dependencies must be sorted, once each")
    name = pack_name(stage["id"], live_id, sha)
    return {"table": table, "asset_path": key, "from_pack": from_pack, "from_size": from_size, "sha256": sha,
            "size": size, "dependencies": list(dependencies), "pack_name": name, "file": library.file_name(name)}


def _song(stage, value):
    _keys(value, SONG_KEYS, "song")
    live_id = _integer(value["live_id"], "live_id")
    if not LIVES[0] <= live_id <= LIVES[1]:
        raise ValueError(f"live_id {live_id} is outside {LIVES[0]}-{LIVES[1]}")
    base, gates = _sha(value["base"], "base"), _sha(value["gates"], "gates")
    rows = value["assets"]
    if not isinstance(rows, list):
        raise ValueError("assets must be an array")
    if not 1 <= len(rows) <= MAX_ASSETS:
        raise ValueError(f"assets must list 1 to {MAX_ASSETS} rows")
    assets, files, froms = [], set(), set()
    for index, row in enumerate(rows):
        try:
            asset = _asset(stage, live_id, row)
        except ValueError as error:
            raise ValueError(f"asset {index}: {error}") from None
        if assets and (asset["table"], asset["asset_path"]) <= (assets[-1]["table"], assets[-1]["asset_path"]):
            raise ValueError(f"asset {index}: rows must be sorted by table and asset_path, once each")
        if asset["sha256"] in files:
            raise ValueError(f"asset {index}: two rows name the same file")
        if asset["from_pack"] in froms:
            raise ValueError(f"asset {index}: two rows name the same from_pack")
        files.add(asset["sha256"])
        froms.add(asset["from_pack"])
        assets.append(asset)
    stages = sum(asset["table"] == "stage" for asset in assets)
    if stages != 1:
        raise ValueError(f"assets must hold exactly one stage row, not {stages}")
    return {"stage": stage["id"], "live_id": live_id, "base": base, "gates": gates, "assets": assets}


def parse_link(stage):
    """(songs, ours, stale) of a validated schema-1 stage entry. ours is False when the entry has no
    song link (no link, or an object of another format); stale is True when the link was built for
    another version of the stage, and songs is then None. Raises ValueError when the link claims
    this format and breaks its rules."""
    link = stage.get("link")
    if not isinstance(link, dict) or link.get("format") != FORMAT:
        return None, False, False
    try:
        _keys(link, LINK_KEYS, "link")
        built = _sha(link["stage_sha256"], "stage_sha256")
        rows = link["songs"]
        if not isinstance(rows, list):
            raise ValueError("songs must be an array")
        if not 1 <= len(rows) <= MAX_SONGS:
            raise ValueError(f"songs must list 1 to {MAX_SONGS} songs")
        songs = []
        for index, row in enumerate(rows):
            try:
                song = _song(stage, row)
            except ValueError as error:
                raise ValueError(f"song {index}: {error}") from None
            if songs and song["live_id"] <= songs[-1]["live_id"]:
                raise ValueError(f"song {index}: live_id {song['live_id']} is not after {songs[-1]['live_id']} "
                                 "(sorted, once each)")
            songs.append(song)
    except ValueError as error:
        raise ValueError(f"link: {error}") from None
    if built != stage["sha256"]:
        return None, True, True
    return songs, True, False


def song_links(manifest):
    """({stage id: [song]}, [problem]) for a validated manifest, like SIFACStageLibrary.SongLinks."""
    links, problems = {}, []
    for stage in manifest["stages"]:
        try:
            songs, ours, stale = parse_link(stage)
        except ValueError as error:
            problems.append(f"{stage['id']} v{stage['version']}: {error}")
            continue
        if stale:
            problems.append(f"{stage['id']} v{stage['version']}: the song links were built for another version of "
                            "the stage; build the pairs again")
        elif ours:
            links[stage["id"]] = songs
    return links, problems


def link_files(manifest):
    """Every current link file in manifest order, in the shape of a stage entry (id, source, version
    of the stage; pack_name, file, size, sha256 of the file), plus the live_id it belongs to."""
    links, _ = song_links(manifest)
    files = []
    for stage in manifest["stages"]:
        for song in links.get(stage["id"], ()):
            for asset in song["assets"]:
                files.append({"id": stage["id"], "source": stage["source"], "version": stage["version"],
                              "platform": stage["platform"], "pack_name": asset["pack_name"], "file": asset["file"],
                              "size": asset["size"], "sha256": asset["sha256"], "live_id": song["live_id"]})
    return files


def check(manifest_path, files=None, only_present=False):
    """Problems with the song links of a manifest and, if given, with the link files in a folder
    (empty when all is well). Stage files are checked by sifac_stage_library.check."""
    try:
        manifest = library.parse_manifest(Path(manifest_path).read_bytes())
    except (OSError, ValueError) as error:
        return [f"{manifest_path}: {error}"]
    _, problems = song_links(manifest)
    if files is not None:
        present = 0
        listed = link_files(manifest)
        for item in listed:
            path = Path(files) / item["file"]
            if not path.is_file():
                if not only_present:
                    problems.append(f"{item['id']} live {item['live_id']}: {path} is missing")
                continue
            present += 1
            size, sha = library.sha256_file(path)
            if size != item["size"]:
                problems.append(f"{item['id']} live {item['live_id']}: {path} has {size} bytes, pinned {item['size']}")
            elif sha != item["sha256"]:
                problems.append(f"{item['id']} live {item['live_id']}: {path} does not match the pinned SHA-256")
        if only_present and listed and not present:
            problems.append(f"{files}: holds no link file that the manifest lists")
    return problems


def applied_stage(connection, live_id, schema="main"):
    """The stage id the server has swapped in for live_id, or None (the song's own stage)."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", schema):
        raise ValueError("Invalid SQLite schema name.")
    found = connection.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=?",
                               (APPLIED_TABLE,)).fetchone()
    if found is None:
        return None
    row = connection.execute(f'SELECT stage_id FROM {schema}."{APPLIED_TABLE}" WHERE live_id=?', (live_id,)).fetchone()
    return row[0] if row is not None else None


def require_own_stage(root, live_id):
    """Refuse an MV install or removal while the server plays another stage for that song: the rows
    then name link files, which an install or removal must not take over."""
    path = Path(root) / "assets/db/gl/masterdata.db"
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        stage = applied_stage(connection, live_id)
    if stage is not None:
        raise ValueError(OWN_STAGE_FIRST)


def main(argv=None):
    parser = argparse.ArgumentParser(description="SIFAC song x stage link check (no network access).")
    commands = parser.add_subparsers(dest="command", required=True)
    check_command = commands.add_parser("check", help="validate the song links and optionally a folder of link files")
    check_command.add_argument("--manifest", type=Path, default=library.DEFAULT_MANIFEST)
    check_command.add_argument("--files", type=Path)
    check_command.add_argument("--only-present", action="store_true",
                               help="with --files: check only the listed link files the folder holds")
    args = parser.parse_args(argv)
    if args.only_present and args.files is None:
        parser.error("--only-present needs --files")
    problems = check(args.manifest, args.files, args.only_present)
    for problem in problems:
        print(problem)
    if not problems:
        print(f"{args.manifest}: song links OK")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
