"""Give installed SIFAC songs their arcade charts of Beginner, Intermediate and Advanced, and take them out again.

A chart package is what sifac_chart_convert writes: ``charts.json`` and one SIFAS stage file for each arcade
chart set of a song, as a folder or as a ZIP file. Set 00 becomes Beginner (type 10), 01 Intermediate (20),
02 Advanced (30), 03 Advanced+ (35) and 04 Challenge (37). The package has no appeal chances and no effects,
and a chart that has any is refused. Of the five sets only INSTALLED goes into the game: Advanced+ and
Challenge stay out by the owner's choice, folded onto two sides they have more notes than any SIFAS chart.

A SIFAC song comes with one chart, the Advanced chart of a SIFAS song, and with chartless Beginner and
Intermediate rows (mv_studio_manage.sync_difficulty_aliases). Here it gets:

* types 10, 20, 35 and 37: a row and its constants under live*1000 + 101, 201, 351 and 371, copied from an open
  row of the same type (``template``), with the missions and the evaluation drops of that row, and the chart
  file assets/stages/<id>.json;
* type 30: the converted chart in the place of assets/stages/<live>301.json. The catalog's file is kept under
  .sifac-charts/ with the same name, where sifac_units.places finds it, so the SIFAC installer still has the
  file it checks. Row 301, its constants and its child rows stay the catalog's.

``_elichika_sifac_chart`` in the masterdata of a region lists its converted charts. Both regions use the same
chart files; a file goes when no region lists it any more. All rows of a change commit in one transaction over
the regions' masterdata, and the files are noted in a journal first, so a change that was cut off anywhere ends
as it was before or as it should be (``recover``). Until then, and while a song has converted charts, the SIFAC
installer keeps the song (sifac_install._charts_wait). Removal gives back the rows and the files of before; after
it the SIFAC removal works as usual.

The list and the files can part: databases that were put back to an earlier state list no chart, and the files
are still there. The SIFAC installer keeps such a song too while its catalog chart is kept here. ``status``
names these files and ``remove`` tidies them: the kept catalog chart returns to its place and the converted
files of the other difficulties go.

Nothing here reads the server's state: the tools stop the server first, as they do for the SIFAC songs.
"""
import argparse
from contextlib import closing, contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
from typing import NamedTuple, Callable
import sqlite3
import sys
import tempfile
import zipfile
import zlib

from database_maintenance import guard
import mv_studio_live as studio
import mv_studio_manage as manage
from sifac_catalog import SONGS, code_of, live_id, need
import sifac_install as sifac
from sifac_units import KEPT, verified

# Arcade chart set -> SIFAS difficulty type. The sets 10..13 are the home version's own charts and are not here.
TYPES = {"00": 10, "01": 20, "02": 30, "03": 35, "04": 37}
INSTALLED = ("00", "01", "02")
# Arcade note number -> SIFAS side (1 left, 2 right), as the manifest must say it: on the arcade panel the buttons
# of 63..60 are left of the middle one (59), which goes to the right with 58..55 (docs/sifac_charts.ko.md).
# A package with any other table was made by another rule and is refused.
NOTE_SIDE = {"55": 2, "56": 2, "57": 2, "58": 2, "59": 2, "60": 1, "61": 1, "62": 1, "63": 1}
ADVANCED = manage.PLACEHOLDER_TYPE
CHARTS = sifac.CHARTS
# ``sha256`` is the one of the installed file. ``saved`` is what removal needs to know, as JSON: whether a
# chartless alias had the place, the SHA-256 of the package's file and, for Advanced, the catalog's file.
# ``token`` is the mark of the last change of the region's charts, the same in every row.
LAYOUT = ("live_difficulty_id INTEGER PRIMARY KEY,live_id INTEGER NOT NULL,kind INTEGER NOT NULL,template_id INTEGER,"
          "sha256 TEXT NOT NULL,notes INTEGER NOT NULL,saved TEXT NOT NULL,token TEXT NOT NULL")
# Rows of the template that a played difficulty has in the game's own data: three missions and its drops.
COPIED = (("m_live_difficulty_mission", "live_difficulty_master_id"), ("m_live_evaluation_drop", "live_difficulty_master_id"))
MANIFEST, FORMAT = "charts.json", "elichika-sifac-charts"
JOURNAL, INCOMING, PREVIOUS = KEPT + "/journal.json", KEPT + "/incoming", KEPT + "/previous"
MAX_PACKAGE, MAX_MANIFEST, MAX_MEMBERS = 1 << 30, 4 << 20, 4096
_SONG = re.compile(r"[0-9]{4}\Z")
_MEMBER = re.compile(r"[0-9]{4}/0[0-4]\.json\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_IDENT = re.compile(r"[1-9][0-9]{7,8}\Z")

NO_PACKAGE = "Choose the folder or the ZIP file of the converted SIFAC charts."
BAD_PACKAGE = "This is not a package of converted SIFAC charts."
BAD_CHART = "A converted SIFAC chart is damaged or has notes that cannot be installed. Nothing was changed."
NO_SONG = "The chart package does not have this song."
NOT_COMPLETE = "The SIFAC song is not complete in the game database. Nothing was changed."
FOREIGN = "This SIFAC song already has a chart of that difficulty from another tool. Nothing was changed."
NO_TEMPLATE = "The game has no open song of that difficulty to copy the play settings from. Nothing was changed."
NO_ORIGINAL = "The Advanced chart of this SIFAC song is missing or changed. Install the SIFAC songs once more first."
OTHER_REGION = "The other region has other converted charts for this SIFAC song. Install them for both regions."
UNFINISHED = "An earlier change of the SIFAC songs or charts was cut off. Run it once more without --dry-run."
LOST = "The original Advanced chart was not found. Install the SIFAC songs once more to get it back."
LEFT = "Files of converted charts that are not installed any more are left. Remove the converted charts to tidy them."
UNSAFE = "The folder of the kept SIFAC charts is not safe to use."
_EDITOR = "Close the database editor so MV Studio can update all catalogs in one transaction."
_NO_DATABASES = "The region's game databases are incomplete."


# ---------------------------------------------------------------- the package

class _Package:
    """The members of a chart package. They are read into memory within a limit and never unpacked.

    Only ``charts.json`` and ``<song>/<set>.json`` are ever opened, so no name of the package leads anywhere.
    """

    def __init__(self, path):
        self.path, self.archive = Path(path), None
        if self.path.is_dir():
            self.path = self.path.resolve()  # The folder itself may be given through a link. Nothing below it may.
            return
        need(self.path.is_file(), NO_PACKAGE)
        need(self.path.stat().st_size <= MAX_PACKAGE, BAD_PACKAGE)
        try:
            self.archive = zipfile.ZipFile(self.path)
        except (zipfile.BadZipFile, OSError) as error:
            raise ValueError(BAD_PACKAGE) from error
        names = self.archive.namelist()
        if len(names) > MAX_MEMBERS or len(set(names)) != len(names):
            self.close()
            raise ValueError(BAD_PACKAGE)

    def close(self):
        if self.archive is not None:
            self.archive.close()

    def read(self, name, limit):
        need(name == MANIFEST or _MEMBER.fullmatch(name), BAD_PACKAGE, name)
        try:
            if self.archive is None:
                path = self.path / name
                # A link could lead out of the folder.
                need(not path.is_symlink() and not path.parent.is_symlink() and path.is_file(), BAD_PACKAGE, name)
                with open(path, "rb") as stream:
                    data = stream.read(limit + 1)
            else:
                entry = self.archive.getinfo(name)
                need(not entry.flag_bits & 1 and entry.file_size <= limit, BAD_PACKAGE, name)
                with self.archive.open(entry) as stream:
                    data = stream.read(limit + 1)  # The size in the directory of a ZIP file is only a claim.
        except (KeyError, OSError, EOFError, RuntimeError, NotImplementedError, zipfile.BadZipFile, zlib.error) as error:
            raise ValueError(f"{BAD_PACKAGE}\n{name}") from error
        need(len(data) <= limit, BAD_PACKAGE, name)
        return data


# Only the digest, length and location are shipped. The cache is separate from
# files added manually, the song bank and the journal used for recovery.
ARCHIVE_ITEM = "elichika-sifac-songs"
ARCHIVE_FILE = "sifac-charts.zip"
ARCHIVE_SIZE = 348200
ARCHIVE_SHA256 = "2b7265028726a7931b78a46a45c024662b1d3e0498619efded6e5eb6c2d71d6d"


def cached_charts(root):
    folder = Path(root) / ".sifac-incoming"
    path = folder / ("charts-" + ARCHIVE_SHA256 + ".zip")
    if not folder.is_symlink() and verified(path, ARCHIVE_SHA256, ARCHIVE_SIZE):
        return path
    return None


def fetch_charts(root, job, http_factory):
    """Verify a whole small optional download before publishing it to the cache."""
    import archive_profile_download as archive
    from sifac_units import incoming
    cached = cached_charts(root)
    if cached:
        return cached
    folder = incoming(root)
    path = folder / ("charts-" + ARCHIVE_SHA256 + ".zip")
    progress = archive.Progress(None, job.should_stop)
    progress.check()
    stream = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    temp = Path(stream.name)
    try:
        with stream as out:
            archive.fetch(http_factory(), archive.archive_url(ARCHIVE_ITEM, ARCHIVE_FILE), out,
                          ARCHIVE_SIZE, progress, size=ARCHIVE_SIZE, sha256=ARCHIVE_SHA256,
                          label=ARCHIVE_FILE, attempts=2)
        progress.check()
        need(verified(temp, ARCHIVE_SHA256, ARCHIVE_SIZE), BAD_PACKAGE)
        os.replace(temp, path)
        return path
    finally:
        temp.unlink(missing_ok=True)


def _manifest(raw):
    """{song: {set: entry}} of charts.json. Schema 1 carries five sets, schema 2 only the three playable sets, named <song>/<set>.json."""
    try:
        manifest = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise ValueError(BAD_PACKAGE) from error
    try:
        schema = manifest["schema"]
        need(type(schema) is int and schema in (1, 2) and manifest["format"] == FORMAT
             and isinstance(manifest["songs"], dict), BAD_PACKAGE)
        expected = TYPES.keys() if schema == 1 else {"00", "01", "02"}
        sides = manifest["note_side"]
        need(type(sides) is dict and sides == NOTE_SIDE and all(type(side) is int for side in sides.values()),
             BAD_PACKAGE, "note_side")
        songs = {}
        for code, song in manifest["songs"].items():
            need(_SONG.match(code) and song["charts"].keys() == expected, BAD_PACKAGE, code)
            for name, entry in song["charts"].items():
                need(entry["type"] == TYPES[name] and entry["file"] == f"{code}/{name}.json" and _SHA256.match(
                    entry["sha256"]) and all(type(entry[key]) is int for key in ("notes", "taps", "holds")),
                     BAD_PACKAGE, f"{code}/{name}")
            songs[code] = song["charts"]
        return songs
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(BAD_PACKAGE) from error


def _chart(package, entry, scratch):
    """One chart of the package, checked: the notes, and what the manifest says about them."""
    name = entry["file"]
    raw = package.read(name, studio._MAX_CHART_BYTES)
    need(hashlib.sha256(raw).hexdigest() == entry["sha256"], BAD_CHART, name)
    scratch.write_bytes(raw)
    try:
        data = studio._chart(scratch)
    except RecursionError as error:  # JSON that is nested too deeply
        raise ValueError(f"{BAD_CHART}\n{name}") from error
    except ValueError as error:
        raise ValueError(f"{BAD_CHART}\n{name}: {error}") from error
    notes = data["live_notes"]
    # The arcade charts have no appeal chances and no effects, and the converter makes none
    # (docs/sifac_charts.ko.md, rule 7), so the rows of the song list none either.
    need(not (data["live_wave_settings"] or data["note_gimmicks"] or data["stage_gimmick_dict"]), BAD_CHART, name)
    need(all(note["note_type"] in (1, 2, 3) and not note["wave_id"] and not note["gimmick_id"] for note in notes),
         BAD_CHART, name)
    # A hold is a start (2) and an end (3) on one side. Two holds of one side may overlap, as two lanes did.
    held = {1: 0, 2: 0}
    for note in notes:
        held[note["note_position"]] += {1: 0, 2: 1, 3: -1}[note["note_type"]]
        need(held[note["note_position"]] >= 0, BAD_CHART, name)
    need(not any(held.values()), BAD_CHART, name)
    taps, holds = (sum(note["note_type"] == kind for note in notes) for kind in (1, 2))
    need((entry["notes"], entry["taps"], entry["holds"]) == (len(notes), taps, holds), BAD_CHART, name)
    return {"kind": entry["type"], "source": entry["sha256"], "data": data, "notes": len(notes)}


def validate(path, codes=None):
    """Read a chart package (a folder or a ZIP file) and check what is installed of it: {song: {set: chart}}.

    ``codes`` narrows the songs; one the package does not have is refused. A chart must pass
    mv_studio_live._chart, have tap and hold notes only, no appeal chance, no effect and the SHA-256, the
    note, tap and hold counts of the manifest.
    """
    package = _Package(path)
    try:
        need(package.archive is not None or (package.path / MANIFEST).is_file(), NO_PACKAGE)
        songs = _manifest(package.read(MANIFEST, MAX_MANIFEST))
        wanted = sorted(songs) if codes is None else sorted(set(codes))
        need(set(wanted) <= songs.keys(), NO_SONG, ", ".join(code for code in wanted if code not in songs))
        with tempfile.TemporaryDirectory() as work:
            scratch = Path(work) / "chart.json"
            return {code: {name: _chart(package, songs[code][name], scratch) for name in INSTALLED if name in songs[code]} for code in wanted}
    finally:
        package.close()


def _stage(ident, data):
    """The bytes of an installed chart: the notes of the package under the chart's own id."""
    return json.dumps({"live_difficulty_id": ident, **data}, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode()


# ---------------------------------------------------------------- what is installed

def _regions(root, regions):
    """The regions to work on: the given ones, or every region that has its databases here."""
    if regions is None:
        return [region for region in manage.REGIONS if (manage._regional_root(root, region) / "masterdata.db").is_file()]
    return [region for region in dict.fromkeys(regions) if manage._regional_root(root, region)]


def _view(root, region):
    """(the SIFAC installation, {its file: [SHA-256, size]}, {chart id: row of its converted chart}) of a region."""
    if not (manage._regional_root(root, region) / "masterdata.db").is_file():
        return None, {}, {}
    with manage._read_master(root, region, catalogs=False) as db:
        bank, record = sifac.installed(db)
        rows = {}
        if manage._table_exists(db, "main", CHARTS):
            rows = {row["live_difficulty_id"]: dict(row) for row in db.execute(f"SELECT * FROM {CHARTS}")}
    return bank, sifac._files(bank, record), rows


def installed(db, live, *, schema="main"):
    """{chart id: difficulty type} of the converted charts of one song."""
    if not manage._table_exists(db, schema, CHARTS):
        return {}
    return dict(db.execute(f"SELECT live_difficulty_id,kind FROM {schema}.{CHARTS} WHERE live_id=? "
                           "ORDER BY live_difficulty_id", (live,)).fetchall())


def pending(root):
    """Whether a change of the SIFAC songs or of their charts was cut off and waits for ``recover``."""
    root = Path(root).resolve()
    return (root / sifac.JOURNAL).is_file() or (root / JOURNAL).is_file()


def status(root):
    """{"unfinished": bool, "regions": {region: {song: its charts}}, "leftovers": {song: files}}; nothing is changed.

    A chart's ``file`` is "ok", "changed" or "missing". ``original`` says whether the catalog's Advanced chart
    is kept, which removal puts back. ``leftovers`` are the files of charts that no region lists (``_leftovers``).
    """
    root = Path(root).resolve()
    result = {"unfinished": pending(root), "regions": {}, "leftovers": {}}
    views = {region: _view(root, region) for region in _regions(root, None)}
    for ident, kind in sorted(_leftovers(root, views).items()):
        name = f"assets/stages/{ident}.json"
        result["leftovers"].setdefault(code_of(ident), []).append(f"{KEPT}/{name}" if kind == ADVANCED else name)
    for region in views:
        songs = {}
        for ident, row in sorted(views[region][2].items()):
            name = f"assets/stages/{ident}.json"
            path = root / name
            state = "missing" if not path.is_file() else "ok" if _digest(path) == row["sha256"] else "changed"
            song = songs.setdefault(code_of(row["live_id"]), {"live_id": row["live_id"], "charts": {}, "original": True})
            song["charts"][str(row["kind"])] = {"live_difficulty_id": ident, "template_id": row["template_id"],
                                               "notes": row["notes"], "sha256": row["sha256"], "file": state}
            if row["kind"] == ADVANCED:
                song["original"] = (root / KEPT / name).is_file()
        result["regions"][region] = songs
    return result


def _digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _leftovers(root, views, going=None):
    """{chart id: difficulty type} of the files that converted charts left for songs that no region lists.

    This is what databases leave that were put back to a state from before the charts. A kept catalog chart
    stands for the Advanced chart: removal puts it back. A file under the id of another difficulty is one
    unless a region has a chart there that is not the song's chartless alias. ``going`` ({region: {chart id:
    row}}) are rows that are about to go: their songs count as listed no more.
    """
    going = going or {}
    known = {ident for region in views for ident in views[region][2]}
    listed = {row["live_id"] for region in views for ident, row in views[region][2].items()
              if ident not in going.get(region, ())}
    found = {}
    places = (root / KEPT / "assets/stages", {ADVANCED}), (root / "assets/stages", set(TYPES.values()) - {ADVANCED})
    for folder, kinds in places:
        for path in folder.glob("*.json") if folder.is_dir() else ():
            if not _IDENT.fullmatch(path.stem):
                continue
            ident = int(path.stem)
            live, kind = ident // 1000, ident % 1000 // 10
            if (SONGS <= live < SONGS + 10000 and kind in kinds and manage._difficulty_id(live, kind) == ident
                    and ident not in known and live not in listed and path.is_file() and not path.is_symlink()):
                found[ident] = kind
    for region in views:
        if not found or not (manage._regional_root(root, region) / "masterdata.db").is_file():
            continue
        with manage._read_master(root, region, catalogs=False) as db:
            for ident, kind in list(found.items()):
                if kind == ADVANCED:
                    continue
                row = db.execute("SELECT live_id,live_difficulty_type FROM m_live_difficulty WHERE live_difficulty_id=?",
                                 (ident,)).fetchone()
                alias = kind in manage.ALIAS_TYPES and row is not None and tuple(row) == (ident // 1000, kind)
                if _constants(db, "main", ident) or (row is not None and not alias):
                    del found[ident]  # a chart of another tool
    return found


# ---------------------------------------------------------------- rows

@contextmanager
def _masters(root, regions):
    """One transaction over the masterdata of the given regions: (the connection, {region: schema}).

    SQLite commits the attached databases together (journal modes that are not WAL), so both regions have
    the change or neither has.
    """
    paths = {region: manage._regional_root(root, region) / "masterdata.db" for region in regions}
    need(all(path.is_file() for path in paths.values()), _NO_DATABASES)
    first, *others = regions
    with closing(manage._connect(paths[first], "rw")) as db:
        schemas = {first: "main"}
        for region in others:
            schemas[region] = f"charts_{region}"
            db.execute(f"ATTACH DATABASE ? AS charts_{region}", (paths[region].as_uri() + "?mode=rw",))
        for schema in schemas.values():
            need(db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] in {"delete", "persist", "truncate"}, _EDITOR)
            db.execute(f"PRAGMA {schema}.synchronous=FULL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db, schemas


def _template(db, schema, source, group, kind):
    """The row whose play settings a new chart of ``kind`` copies, or None.

    The open row of that type of the song's source live, else of the lowest live of the song's member group,
    else of the lowest live there is (the order of mv_studio_manage._placeholder_template). Songs that
    MV Studio or the SIFAC installer registered are never templates, and a template has its constants.
    """
    own = ""
    if manage._table_exists(db, schema, manage.SONGS):
        own = f" AND d.live_id NOT IN (SELECT live_id FROM {schema}.{manage.SONGS})"
    rows = (f"SELECT d.* FROM {schema}.m_live_difficulty d JOIN {schema}.m_live_difficulty_const c "
            f"ON c.id=d.difficulty_const_master_id JOIN {schema}.m_live l ON l.live_id=d.live_id "
            f"WHERE d.live_difficulty_type=? AND d.unlock_pattern=1{own}")
    for where, values in ((" AND d.live_id=?", (source,)), (" AND l.member_group=?", (group,)), ("", ())):
        row = db.execute(rows + where + " ORDER BY d.live_id,d.live_difficulty_id LIMIT 1", (kind, *values)).fetchone()
        if row is not None:
            return row
    return None


def template(db, live, kind, *, schema="main"):
    """The template row of one difficulty type for an installed SIFAC song, or None."""
    return _template(db, schema, *_origin(db, schema, live), kind)


def _origin(db, schema, live):
    """(the SIFAS live a SIFAC song was made from, its member group)."""
    need(manage._table_exists(db, schema, manage.SONGS), NOT_COMPLETE, str(live))
    song = db.execute(f"SELECT source_live_id FROM {schema}.{manage.SONGS} WHERE live_id=?", (live,)).fetchone()
    group = db.execute(f"SELECT member_group FROM {schema}.m_live WHERE live_id=?", (live,)).fetchone()
    need(song and group, NOT_COMPLETE, str(live))
    return song[0], group[0]


def _put(db, schema, live, wanted, files, token):
    """Write the rows of one song's charts. ``wanted``: {chart id: chart}; ``files``: the song's catalog files."""
    table = f"{schema}.m_live_difficulty"
    advanced = db.execute(f"SELECT * FROM {table} WHERE live_difficulty_id=?", (manage._difficulty_id(live),)).fetchone()
    need(advanced is not None and (advanced["live_id"], advanced["live_difficulty_type"]) == (live, ADVANCED),
         NOT_COMPLETE, str(live))
    source, group = _origin(db, schema, live)
    if not manage._table_exists(db, schema, CHARTS):
        db.execute(f"CREATE TABLE {schema}.{CHARTS} ({LAYOUT})")
    for ident, chart in sorted(wanted.items()):
        kind, saved, base = chart["kind"], {"source": chart["source"]}, None
        if kind == ADVANCED:
            saved["file"] = files.get(f"assets/stages/{ident}.json")
        else:
            # A chartless alias gives its place to the chart. Anything else of that type is not ours to replace.
            for row in db.execute(f"SELECT live_difficulty_id FROM {table} WHERE live_id=? AND live_difficulty_type=?",
                                  (live, kind)).fetchall():
                need(row[0] == ident and not _constants(db, schema, ident), FOREIGN, str(row[0]))
                db.execute(f"DELETE FROM {table} WHERE live_difficulty_id=?", (ident,))
                saved["alias"] = True
            need(not _constants(db, schema, ident) and not db.execute(
                f"SELECT 1 FROM {table} WHERE live_difficulty_id=?", (ident,)).fetchone(), FOREIGN, str(ident))
            # The id has no chart, so missions or drops under it belong to none: they are what charts of an
            # earlier time or of the other region left (the server copies such rows from the Japanese data).
            _drop_copied(db, schema, ident)
            base = _template(db, schema, source, group, kind)
            need(base is not None, NO_TEMPLATE, str(kind))
            changes = {"live_difficulty_id": ident, "live_id": live, "difficulty_const_master_id": ident,
                       "live_3d_asset_master_id": advanced["live_3d_asset_master_id"], "unlock_pattern": 1}
            if "default_attribute" in advanced.keys():  # The song has one attribute in every difficulty.
                changes["default_attribute"] = advanced["default_attribute"]
            try:
                manage._insert(db, f"{schema}.m_live_difficulty_const", _constants(db, schema, base["difficulty_const_master_id"]),
                               id=ident)
                manage._insert(db, table, base, **changes)
                for name, column in COPIED:
                    if manage._table_exists(db, schema, name):
                        for row in db.execute(f"SELECT * FROM {schema}.{name} WHERE {column}=? ORDER BY rowid",
                                              (base["live_difficulty_id"],)).fetchall():
                            manage._insert(db, f"{schema}.{name}", row, **{column: ident})
            except sqlite3.IntegrityError as error:
                raise ValueError(f"{FOREIGN}\n{ident}") from error
        db.execute(f"INSERT INTO {schema}.{CHARTS} VALUES (?,?,?,?,?,?,?,?)", (
            ident, live, kind, base and base["live_difficulty_id"], chart["sha256"], chart["notes"],
            manage._canonical(saved), token))
    for kind in map(TYPES.get, INSTALLED):  # What the music select needs: one row of each type, with its constants.
        rows = db.execute(f"SELECT live_difficulty_id,difficulty_const_master_id FROM {table} WHERE live_id=? AND "
                          "live_difficulty_type=?", (live, kind)).fetchall()
        need(len(rows) == 1 and rows[0][0] == manage._difficulty_id(live, kind) and _constants(db, schema, rows[0][1]),
             NOT_COMPLETE, f"{live} {kind}")


def _constants(db, schema, ident):
    return db.execute(f"SELECT * FROM {schema}.m_live_difficulty_const WHERE id=?", (ident,)).fetchone()


def _drop_copied(db, schema, ident):
    """Delete the rows that a chart id has in the tables whose rows a new chart copies from its template."""
    for name, column in COPIED:
        if manage._table_exists(db, schema, name):
            db.execute(f"DELETE FROM {schema}.{name} WHERE {column}=?", (ident,))


def _take(db, schema, live):
    """Take the rows of one song's charts out: Beginner and Intermediate are chartless aliases of Advanced again."""
    if not manage._table_exists(db, schema, CHARTS):
        return
    table = f"{schema}.m_live_difficulty"
    advanced = db.execute(f"SELECT * FROM {table} WHERE live_difficulty_id=?", (manage._difficulty_id(live),)).fetchone()
    for row in db.execute(f"SELECT * FROM {schema}.{CHARTS} WHERE live_id=? ORDER BY live_difficulty_id", (live,)).fetchall():
        ident = row["live_difficulty_id"]
        if row["kind"] == ADVANCED:
            continue
        _drop_copied(db, schema, ident)
        db.execute(f"DELETE FROM {table} WHERE live_difficulty_id=? AND live_id=?", (ident, live))
        db.execute(f"DELETE FROM {schema}.m_live_difficulty_const WHERE id=?", (ident,))
        if manage._json(row["saved"], {}).get("alias") and advanced is not None:
            # The row sync_difficulty_aliases writes. It would not write it now, while the chart file is there.
            manage._insert(db, table, manage.difficulty_aliases(dict(advanced))[ident])
    db.execute(f"DELETE FROM {schema}.{CHARTS} WHERE live_id=?", (live,))


# ---------------------------------------------------------------- files and the journal

def _write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(path, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    path.chmod(0o644)


def _move(root, files, step):
    """Do the noted steps: the file that is there goes to ``saved``, the prepared one takes its place."""
    folders = set()
    for entry in files:
        staged, target, saved = (entry[name] and root / entry[name] for name in ("staged", "target", "saved"))
        target.parent.mkdir(parents=True, exist_ok=True)
        if entry["existed"]:
            saved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.replace(target, saved)
            step("saved")
            folders.add(saved.parent)
        if staged:
            os.replace(staged, target)
            step("file")
            folders.add(staged.parent)
        folders.add(target.parent)
    for folder in folders:
        manage._fsync_dir(folder)


def _undo(root, files):
    """Put every file back, wherever the steps stopped."""
    for entry in reversed(files):
        staged, target, saved = (entry[name] and root / entry[name] for name in ("staged", "target", "saved"))
        if staged and not staged.exists() and target.exists() and (not entry["existed"] or saved.exists()):
            staged.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.replace(target, staged)
        if entry["existed"] and saved.exists():
            os.replace(saved, target)


def _forget(root):
    """Drop the journal and the work files. The kept catalog charts stay; empty folders go."""
    work = root / KEPT
    if not work.is_dir() or work.is_symlink():
        return
    (root / JOURNAL).unlink(missing_ok=True)
    for name in (INCOMING, PREVIOUS):
        shutil.rmtree(root / name, ignore_errors=True)
    for folder in (work / "assets/stages", work / "assets", work):
        if folder.is_dir():
            try:
                folder.rmdir()
            except OSError:
                break
    manage._fsync_dir(root)


def _clean_players(root, charts):
    """Delete the players' records of charts that no region has any more, and the lives they began with them.

    Only what is kept for a difficulty goes. The song stays, and so do its MV decks and its place in play lists.
    """
    path = root / "userdata.db"
    if not charts or not path.is_file():
        return
    with closing(manage._connect(path, "rw")) as db:
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            tables = manage._user_tables(db)
            for table, column, scope in manage._USER_DELETES:
                if scope == "difficulty" and column in tables.get(table, ()):
                    db.execute(f"DELETE FROM {table} WHERE {column} IN ({manage._marks(charts)})", charts)
            for column, value in manage._USER_STATUS:
                if column in tables.get("u_status", ()):
                    values = manage._user_values(charts)
                    db.execute(f"UPDATE u_status SET {column}=? WHERE {column} IN ({manage._marks(values)})",
                               (value, *values))
    sifac._end_lives(root, charts)


def _token(root, region):
    """What a journal compares: the mark of the last change of a region's charts, None without charts."""
    path = manage._regional_root(root, region) / "masterdata.db"
    if not path.is_file():
        return None
    with closing(manage._connect(path, "rw")) as db:  # For writing: SQLite takes back what did not commit.
        if not manage._table_exists(db, "main", CHARTS):
            return None
        row = db.execute(f"SELECT token FROM {CHARTS} LIMIT 1").fetchone()
        return row and row[0]


def _finish(root, journal):
    """After the commit: the players' records of the charts that are gone, then the work files."""
    _clean_players(root, journal["clean"])
    _forget(root)


def recover(root):
    """Finish or take back a change that was cut off, first of the SIFAC songs, then of their charts.

    Call it with the maintenance guard held. Returns "finished", "undone" or None for the charts.
    """
    root = Path(root).resolve()
    need(not (root / KEPT).is_symlink(), UNSAFE)  # Files are moved there and back by name.
    sifac.recover(root)
    if not (root / JOURNAL).is_file():
        _forget(root)
        return None
    journal = json.loads((root / JOURNAL).read_text())
    # A change of files alone has no row to tell that it is done: its journal says so (``_commit``).
    done = (bool(journal["after"]) or journal.get("moved") is True) and all(
        _token(root, region) == token for region, token in journal["after"].items())
    if done:
        _finish(root, journal)
    else:
        _undo(root, journal["files"])
        _forget(root)
    return "finished" if done else "undone"


def _commit(root, regions, change, *, after, files, clean=(), step=lambda name: None):
    """Run ``change(db, schemas)`` in one transaction and move the files with it.

    ``after`` is {region: the mark its charts have once the change is there}; ``change`` may still fill it.
    Without regions only files change (leftovers that no region lists): then the journal is written once more
    when all of them are moved, and until then the change is one to take back.
    """
    journal = {"schema": 1, "after": after, "files": files, "clean": list(clean)}
    try:
        with _masters(root, regions) if regions else nullcontext((None, {})) as (db, schemas):
            step("begin")
            change(db, schemas)
            step("rows")
            (root / KEPT).mkdir(mode=0o700, exist_ok=True)
            sifac._write_json(root / JOURNAL, journal)
            step("journal")
            _move(root, files, step)
            step("commit")
            if not regions:
                sifac._write_json(root / JOURNAL, {**journal, "moved": True})
        step("committed")
    except BaseException:
        recover(root)
        raise
    _finish(root, journal)


class _Trial(Exception):
    pass


# ---------------------------------------------------------------- what the tools call

def install(root, charts, codes=None, regions=None, *, dry_run=False, step=lambda name: None):
    """Install the charts of a package for the SIFAC songs that are installed. Returns what was done.

    ``regions`` None is every region that is here. For each region the result lists the songs under
    "installed", "unchanged" (the same charts are there), "skipped" (in the package, but the SIFAC song is
    not installed there) and "absent" (an installed SIFAC song the package does not have). ``dry_run`` checks
    everything, tries the rows and takes them back; no file and no database is written.
    """
    root = Path(root).resolve()
    package = validate(charts, codes)
    with guard(root):
        if dry_run:
            need(not (root / KEPT).is_symlink(), UNSAFE)
            need(not pending(root), UNFINISHED)
        else:
            recover(root)
        regions = _regions(root, regions)
        views = {region: _view(root, region) for region in manage.REGIONS}
        report = {region: {"installed": [], "unchanged": [], "skipped": [], "absent": []} for region in regions}
        todo, files, bodies, repaired = {region: [] for region in regions}, [], {}, {region: set() for region in regions}
        for code, sets in package.items():
            live = live_id(code)
            homes = [region for region in regions if views[region][0] and code in views[region][0].songs]
            for region in regions:
                if region not in homes:
                    report[region]["skipped"].append(code)
            if not homes:
                continue
            wanted = {}
            for chart in sets.values():
                ident = manage._difficulty_id(live, chart["kind"])
                body = _stage(ident, chart["data"])
                wanted[ident] = {**chart, "body": body, "sha256": hashlib.sha256(body).hexdigest()}
            for region in homes:
                rows = views[region][2]
                if {ident: rows[ident]["sha256"] for ident in rows if rows[ident]["live_id"] == live} != {
                        ident: chart["sha256"] for ident, chart in wanted.items()}:
                    todo[region].append((code, wanted))
            for ident, chart in wanted.items():
                name = f"assets/stages/{ident}.json"
                target, kept = root / name, root / KEPT / name
                holders = [region for region in views if ident in views[region][2]]
                # The file is one for both regions: a region that is not changed now must have the same chart.
                need(all(region in homes or views[region][2][ident]["sha256"] == chart["sha256"] for region in holders),
                     OTHER_REGION, code)
                need(not target.is_symlink() and not target.is_dir(), FOREIGN, name)
                if target.is_file() and target.read_bytes() == chart["body"]:
                    continue
                entry = {"staged": f"{INCOMING}/{ident}.json", "target": name, "saved": f"{PREVIOUS}/{len(files)}",
                         "existed": target.exists()}
                if chart["kind"] == ADVANCED:
                    # The catalog's chart is put aside once, and only the chart that the SIFAC installer checks.
                    original = kept if kept.is_file() else target
                    catalog = any(verified(original, *views[region][1].get(name, ("", -1))) for region in homes)
                    # A region that lists the chart already has put it aside, unless its list is older than the
                    # files (databases that were put back): then the catalog's chart may be at its place again.
                    need(catalog or holders, NO_ORIGINAL, code)
                    if catalog and original is target:
                        entry["saved"] = f"{KEPT}/{name}"
                files.append(entry)
                bodies[entry["staged"]] = chart["body"]
                for region in homes:
                    repaired[region].add(code)
        for region in regions:
            bank = views[region][0]
            changed = {code for code, _ in todo[region]} | repaired[region]
            report[region]["installed"] = sorted(changed)
            report[region]["unchanged"] = sorted(code for code in package if bank and code in bank.songs and code not in changed)
            report[region]["absent"] = sorted(code for code in (bank.songs if bank and codes is None else ())
                                              if code not in package)
        active = [region for region in regions if report[region]["installed"]]
        result = {"changed": bool(active), "dry_run": dry_run, "regions": report}
        if not active:
            return result
        token = secrets.token_hex(16)

        def change(db, schemas):
            for region in active:
                for code, wanted in todo[region]:
                    _take(db, schemas[region], live_id(code))
                    _put(db, schemas[region], live_id(code), wanted, views[region][1], token)
                db.execute(f"UPDATE {schemas[region]}.{CHARTS} SET token=?", (token,))

        if dry_run:
            try:
                with _masters(root, active) as (db, schemas):
                    db.execute("PRAGMA cache_spill=OFF")  # Nothing reaches the files.
                    change(db, schemas)
                    raise _Trial()
            except _Trial:
                return result
        try:
            for name, body in bodies.items():
                _write(root / name, body)
                step("staged")
        except BaseException:
            _forget(root)
            raise
        _commit(root, active, change, after=dict.fromkeys(active, token), files=files, step=step)
        return result


def remove(root, codes=None, regions=None, *, step=lambda name: None):
    """Take converted charts out again; ``codes`` None is every song. Returns what was done.

    For each region the result lists the songs under "removed", and under "lost" those whose original Advanced
    chart was not kept any more: their Advanced chart is gone until the SIFAC installer brings it back.
    "leftovers" are the songs that no region lists and that had files of converted charts all the same
    (``_leftovers``): their kept catalog chart is put back and their converted files are deleted, whatever
    the regions asked for, because the files are the same for both. A song without converted charts is not
    an error.
    """
    root = Path(root).resolve()
    with guard(root):
        recover(root)
        regions = _regions(root, regions)
        plan = _removal_plan(root, codes, regions)
        if plan.result["changed"]:
            _commit(root, plan.active, plan.change, after=plan.after, files=plan.files, clean=plan.clean, step=step)
        return plan.result


class _RemovalPlan(NamedTuple):
    result: dict
    active: list
    change: Callable
    after: dict
    files: list
    clean: list


def _removal_plan(root, codes, regions):
    """Plan without committing. Song removal runs these changes in its own transaction and journal."""
    views = {region: _view(root, region) for region in manage.REGIONS}
    todo = {region: sorted({row["live_id"] for row in views[region][2].values()
                            if codes is None or code_of(row["live_id"]) in codes}) for region in regions}
    active = [region for region in regions if todo[region]]
    report = {region: {"removed": [code_of(live) for live in todo[region]], "lost": []} for region in regions}
    going = {region: {ident: row for ident, row in views[region][2].items() if row["live_id"] in todo.get(region, ())}
             for region in views}
    left = {ident: kind for ident, kind in _leftovers(root, views, going).items()
            if codes is None or code_of(ident) in codes}
    result = {"changed": bool(active or left), "regions": report, "leftovers": sorted({code_of(ident) for ident in left})}
    files, clean = [], []
    for ident in sorted({*left, *(ident for rows in going.values() for ident in rows)}):
        if any(ident in views[region][2] and ident not in going[region] for region in views):
            continue  # The other region still has the chart, its file and the players' records of it.
        kind, = {rows[ident]["kind"] for rows in going.values() if ident in rows} or {left[ident]}
        name = f"assets/stages/{ident}.json"
        target, kept = root / name, root / KEPT / name
        if target.is_file() and not target.is_symlink():
            files.append({"staged": None, "target": name, "saved": f"{PREVIOUS}/{len(files)}", "existed": True})
        if kind != ADVANCED:
            clean.append(ident)
        elif kept.is_file():
            files.append({"staged": f"{KEPT}/{name}", "target": name, "saved": None, "existed": False})
        else:
            for region in active:
                if ident in going[region]:
                    report[region]["lost"].append(code_of(ident))
    token, after = secrets.token_hex(16), {}

    def change(db, schemas):
        for region in active:
            schema = schemas[region]
            for live in todo[region]:
                _take(db, schema, live)
            if db.execute(f"SELECT 1 FROM {schema}.{CHARTS}").fetchone():
                db.execute(f"UPDATE {schema}.{CHARTS} SET token=?", (token,))
                after[region] = token
            else:
                db.execute(f"DROP TABLE {schema}.{CHARTS}")
                after[region] = None

    return _RemovalPlan(result, active, change, after, files, clean)



MESSAGES = (NO_PACKAGE, BAD_PACKAGE, BAD_CHART, NO_SONG, NOT_COMPLETE, FOREIGN, NO_TEMPLATE, NO_ORIGINAL, OTHER_REGION,
            UNFINISHED, LOST, UNSAFE, _EDITOR, _NO_DATABASES)


# ---------------------------------------------------------------- the command line

def _lines(result, words):
    for region, songs in result["regions"].items():
        for key, text in words.items():
            for code in songs.get(key, ()):
                yield f"{region} {code}: {text}"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Install the converted arcade charts of installed SIFAC songs, or remove them.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("install", "install the charts of a package"), ("remove", "take converted charts out again"),
                       ("status", "list the converted charts")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--root", default=".", help="Elichika folder (default: current folder)")
        if name == "status":
            command.add_argument("--json", action="store_true", help="print JSON")
            continue
        command.add_argument("--region", choices=("gl", "jp", "all"), default="all", help="default: every region that is here")
        command.add_argument("--song", nargs="+", action="extend", metavar="CODE", help="only these songs, e.g. 0220 0230")
        if name == "install":
            command.add_argument("--charts", required=True, metavar="PATH", help="folder or ZIP file of sifac_chart_convert")
            command.add_argument("--dry-run", action="store_true", help="check everything and write nothing")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        if args.command == "status":
            result = status(root)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, sort_keys=True))
                return 0
            for region, songs in result["regions"].items():
                for code, song in songs.items():
                    states = ", ".join(f"{kind} {chart['file']}" for kind, chart in song["charts"].items())
                    print(f"{region} {code}: {states}" + ("" if song["original"] else f"\n  {LOST}"))
            for code, names in result["leftovers"].items():
                print(f"{code}: {LEFT}\n  " + "\n  ".join(names))
            if result["unfinished"]:
                print("A change was cut off. The next install or remove finishes it.")
            return 0
        regions = None if args.region == "all" else [args.region]
        if args.command == "remove" or not args.dry_run:
            from mv_song_remove import _require_server_stopped
            _require_server_stopped()
        if args.command == "install":
            result = install(root, args.charts, args.song, regions, dry_run=args.dry_run)
            words = {"installed": "would be installed" if args.dry_run else "installed", "unchanged": "unchanged",
                     "skipped": "skipped, the SIFAC song is not installed", "absent": "not in the package"}
        else:
            result = remove(root, args.song, regions)
            words = {"removed": "removed", "lost": LOST}
        for line in _lines(result, words):
            print(line)
        for code in result.get("leftovers", ()):
            print(f"{code}: leftover files of converted charts tidied")
        if not result["changed"]:
            print("Nothing to change.")
        elif not (args.command == "install" and args.dry_run):
            print("Start the server, then connect the game.")
        return 0
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
