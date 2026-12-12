#!/usr/bin/env python3
"""Build the song x stage links of one SIFAC library stage from gate-passing port_song pair builds.

A SIFAC MV is installed with its own ported stage (the song's .sifasmv). port_song can build the same
song on another library stage (config stage.id = that stage). When that pair build passed every gate,
this tool turns it into a link: the rows of the installed song that differ in the pair build (its stage
bundle, its Timeline and any other Timeline the stage changed), each with the pair build's pack as a
link file. Elichika then lets the player pick that stage for the song in the server admin page
(SIFAC stages) and swaps the rows at server start (clientdb/upgrades/sifac_stage_links.go).

  python3 -I -B qa/native-mv/server/sifac_stage_link_build.py --manifest assetdata/sifac_stage_library.json \\
      --stage st004 --song SONG.sifasmv PAIR_WORK [--song SONG.sifasmv PAIR_WORK ...] --out NEW_DIR

SONG.sifasmv is the song's own-stage MV file as players install it (its standalone catalog digest is the
install receipt the link is for). PAIR_WORK is the port_song WORK folder of the pair build: config.json,
gates.json and the pack it names. Refused unless, for every song:

  - gates.json passed: "pass" is true and each of G-NS, G-SM, G-LIGHT, G-LEDGER, G-SIZE and G-INSTALL is
    listed once and passed; its packSha256 is the pair pack's SHA-256;
  - the pair was built for --stage, with the song's live and 3D asset ids and its picker stage;
  - the pair catalog equals the song's catalog except for the stage model key (renamed back), the MV
    Studio bookkeeping of the changed packs, and the GL Android rows of whole-file stage and Timeline
    packs; and applying the server's swap to the song's Android rows gives exactly the pair's rows.

Writes NEW_DIR (files/ with the link files, SHA256SUMS, entries.json) and then the manifest: the stage
entry's link gains or replaces these songs. Nothing is uploaded; the printed steps say how. Any refusal
leaves the manifest byte-identical and NEW_DIR absent. Values come only from the two builds.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile

REPOSITORY = Path(__file__).resolve().parents[3]
if str(REPOSITORY) not in sys.path:
    sys.path.append(str(REPOSITORY))

import mv_song_pack  # noqa: E402
import sifac_stage_library as library  # noqa: E402
import sifac_stage_links as links  # noqa: E402

GATES_SCHEMA = "sifac-port-gates/1"
CONFIG_SCHEMA = "sifac-port-config/1"
REQUIRED_GATES = ("G-NS", "G-SM", "G-LIGHT", "G-LEDGER", "G-SIZE", "G-INSTALL")
DELTA_FORMAT = "elichika.gl-mv-catalog-row-delta/1"
TARGET = "standalone"
ANDROID = ("asset_a_en.db", "asset_a_ko.db", "asset_a_zh.db")
ROW_TABLES = ("live_timeline", "stage")
SWAP_TABLES = ("live_timeline", "live_timeline_dependency", "m_asset_pack", "m_asset_package",
               "m_asset_package_mapping", "stage", "stage_dependency")
MASTER = "masterdata.db"
SONGS = "_elichika_mv_studio_song"
STAGE_KEY = re.compile(r"mvstage_[0-9a-f]{16}")


class LinkBuildError(ValueError):
    """The pair build cannot be linked; the message says why."""


def check(condition, message):
    if not condition:
        raise LinkBuildError(message)


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------ inputs


class SongPack:
    """One .sifasmv: identity, standalone catalog and payload descriptors (checked by mv_song_pack)."""

    def __init__(self, path):
        self.path = Path(path)
        with mv_song_pack._archive(self.path) as archive:
            package = mv_song_pack._read_package(archive)
            check(TARGET in package.profiles, f"{self.path.name}: the MV file has no {TARGET} target")
            profile = package.profiles[TARGET]
            raw = mv_song_pack._raw_catalog(archive, f"catalog/{TARGET}.json", profile.catalog)
        self.live_id, self.asset_id = package.live_id, package.asset_id
        self.catalog_sha256 = profile.catalog.sha256
        self.files = profile.files
        self.catalog = _tables(json.loads(raw), self.path.name)
        self.sha256 = library.sha256_file(self.path)[1]

    def payload(self, pack):
        """(bytes, sha256) of static/<pack> as the install publishes it."""
        content = self.files.get(f"static/{pack}")
        check(content is not None, f"{self.path.name}: the catalog names {pack}, which the MV file does not carry")
        return content.bytes, content.sha256

    def extract(self, pack, destination):
        content = self.files[f"static/{pack}"]
        with mv_song_pack._archive(self.path) as archive, Path(destination).open("xb") as out:
            mv_song_pack._copy_verified(archive, f"payload/{content.sha256}", content, out.write)


def _tables(catalog, label):
    check(isinstance(catalog, dict) and set(catalog) == {"format", "catalogs"} and catalog["format"] == DELTA_FORMAT
          and isinstance(catalog["catalogs"], dict), f"{label}: the catalog is not a {DELTA_FORMAT} catalog")
    tables = {}
    for database, block in catalog["catalogs"].items():
        check(isinstance(block, dict), f"{label}: {database} is not a table map")
        for table, spec in block.items():
            check(isinstance(spec, dict) and isinstance(spec.get("columns"), list) and isinstance(spec.get("rows"), list)
                  and set(spec) <= {"columns", "primaryKey", "rows"}, f"{label}: {database} {table} is malformed")
            columns = spec["columns"]
            check(len(set(columns)) == len(columns) and all(isinstance(c, str) for c in columns),
                  f"{label}: {database} {table} repeats a column")
            rows = []
            for row in spec["rows"]:
                check(isinstance(row, list) and len(row) == 2, f"{label}: {database} {table} has a malformed row")
                for image in row:
                    check(image is None or isinstance(image, list) and len(image) == len(columns),
                          f"{label}: {database} {table} has a row of another width")
                rows.append((row[0], row[1]))
            tables[(database, table)] = {"columns": columns, "primaryKey": spec.get("primaryKey"), "rows": rows}
    return tables


def _after(tables, database, table):
    spec = tables.get((database, table))
    if spec is None:
        return []
    return [dict(zip(spec["columns"], after)) for _, after in spec["rows"] if after is not None]


def _one(rows, message):
    check(len(rows) == 1, message)
    return rows[0]


def _song_keys(pack, label):
    """(timeline key, scene stage id, stage model key, picker stage) of the song in its catalog."""
    asset = _one([row for row in _after(pack.catalog, MASTER, "m_live_3d_asset") if row.get("id") == pack.asset_id],
                 f"{label}: the catalog does not hold exactly one m_live_3d_asset row {pack.asset_id}")
    scene = asset.get("live_stage_master_id")
    stage = _one([row for row in _after(pack.catalog, MASTER, "m_live_stage") if row.get("id") == scene],
                 f"{label}: the catalog does not hold the song's scene stage {scene}")
    # The MV deck (sifac_port_register.DECK_RULE): position 1 names the picker stage; older packs hold that row only.
    deck = sorted((row for row in _after(pack.catalog, MASTER, "m_live_mv") if row.get("live_id") == pack.live_id),
                  key=lambda row: row.get("position") if type(row.get("position")) is int else -1)
    check(deck and [row.get("position") for row in deck] == list(range(1, len(deck) + 1))
          and all(row.get("live_3d_asset_master_id") == pack.asset_id for row in deck),
          f"{label}: the catalog's m_live_mv rows for {pack.live_id} are not one deck (positions 1..n) on asset "
          f"{pack.asset_id}")
    menu = deck[0]
    model = stage.get("stage_model_asset_path")
    check(isinstance(model, str) and STAGE_KEY.fullmatch(model), f"{label}: the scene stage model {model!r} is not a port's")
    return asset.get("timeline"), scene, model, menu.get("live_stage_master_id")


def _json_file(path, label):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LinkBuildError(f"{label}: {error}") from None


def read_pair(work, stage_id):
    """The pair build of a port_song WORK folder: (config, gates bytes, pack). Refuses a build without a
    complete gate pass."""
    work = Path(work)
    config = _json_file(work / "config.json", f"{work}/config.json")
    check(isinstance(config, dict) and config.get("schema") == CONFIG_SCHEMA and isinstance(config.get("stage"), dict),
          f"{work}: config.json is not a port_song config")
    check(config["stage"].get("id") == stage_id,
          f"{work}: the pair was built for stage {config['stage'].get('id')!r}, not {stage_id}")
    path = work / "gates.json"
    check(path.is_file(), f"{work}: no gates.json; run the pair build through its gates (P11) first")
    gates_bytes = path.read_bytes()
    gates = _json_file(path, f"{work}/gates.json")
    check(isinstance(gates, dict) and gates.get("schema") == GATES_SCHEMA and isinstance(gates.get("gates"), list),
          f"{work}: gates.json is not a {GATES_SCHEMA} document")
    check(gates.get("song") == config.get("song"), f"{work}: gates.json is for song {gates.get('song')!r}")
    results = {}
    for item in gates["gates"]:
        check(isinstance(item, dict) and isinstance(item.get("gate"), str), f"{work}: gates.json has a malformed gate")
        check(item["gate"] not in results, f"{work}: gates.json lists {item['gate']} twice")
        results[item["gate"]] = item.get("pass") is True
    missing = [gate for gate in REQUIRED_GATES if gate not in results]
    check(not missing, f"{work}: the pair build has no gate pass: {' '.join(missing)} did not run")
    failed = [gate for gate in REQUIRED_GATES if not results[gate]]
    check(not failed, f"{work}: the pair build has no gate pass: {' '.join(failed)} failed")
    check(gates.get("pass") is True and all(results.values()), f"{work}: the pair build has no gate pass")
    relative = gates.get("pack")
    check(isinstance(relative, str) and relative.startswith("pack/") and "/" not in relative[5:] and relative.endswith(".sifasmv"),
          f"{work}: gates.json names no pack under pack/")
    pack = SongPack(work / relative)
    check(pack.sha256 == gates.get("packSha256"), f"{work}: {relative} is not the pack the gates passed")
    return config, gates_bytes, pack


# ------------------------------------------------------------------ comparison


def _rename_stage_key(tables, old, new):
    """The pair catalog with its stage model key renamed to the song's own."""
    renamed = {}
    for (database, table), spec in tables.items():
        columns = spec["columns"]
        if database.startswith("asset_") and table in ("stage", "stage_dependency"):
            index = columns.index("asset_path")
        elif database == MASTER and table == "m_live_stage":
            index = columns.index("stage_model_asset_path")
        else:
            renamed[(database, table)] = spec
            continue

        def fix(image):
            if image is None or image[index] != old:
                return image
            image = list(image)
            image[index] = new
            return image

        renamed[(database, table)] = dict(spec, rows=[(fix(before), fix(after)) for before, after in spec["rows"]])
    return renamed


def _canonical_rows(rows):
    return sorted(json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":")) for row in rows)


def _song_row(row, columns, rename, swapped):
    """An MV Studio bookkeeping row without what a stage change rewrites: the names of the packs it owns
    (pair names mapped to the song's), the sizes of the swapped ones, the Android content digest and the
    editor fingerprints."""
    if row is None:
        return None
    value = dict(zip(columns, row))
    value.pop("fingerprints", None)
    owned = value.get("owned")
    if isinstance(owned, str):
        try:
            owned = json.loads(owned)
        except ValueError:
            raise LinkBuildError("the MV Studio bookkeeping row holds invalid JSON") from None
        if isinstance(owned, dict):
            packs = owned.get("packs")
            if isinstance(packs, dict):
                packs = {rename.get(name, name): size for name, size in packs.items()}
                owned["packs"] = {name: None if name in swapped else size for name, size in packs.items()}
            content = owned.get("content")
            if isinstance(content, dict):
                content.pop("android", None)
        value["owned"] = owned
    return value


def _compare_unchanged(base, pair, rename, label):
    """Every table but the Android swap tables must be equal (the pair's stage key already renamed)."""
    check(set(base) == set(pair), f"{label}: the pair catalog has other tables than the song's")
    for key in sorted(base):
        database, table = key
        if database in ANDROID and table in SWAP_TABLES:
            continue
        b, p = base[key], pair[key]
        check(b["columns"] == p["columns"] and b["primaryKey"] == p["primaryKey"],
              f"{label}: {database} {table} has other columns in the pair build")
        if database == MASTER and table == SONGS:
            swapped = set(rename.values())
            same = _canonical_rows([[_song_row(x, b["columns"], {}, swapped) for x in row] for row in b["rows"]]) == \
                _canonical_rows([[_song_row(x, p["columns"], rename, swapped) for x in row] for row in p["rows"]])
        else:
            same = _canonical_rows(b["rows"]) == _canonical_rows(p["rows"])
        check(same, f"{label}: {database} {table} differs between the song and the pair build; only the stage "
                    "bundle and Timeline rows may change")


def package_version(mappings):
    """mv_studio_manage._package_version: SHA-1 of the sorted "pack_name\\0file_size\\n" lines."""
    digest = hashlib.sha1()
    for name, size in sorted((row["pack_name"], row["file_size"]) for row in mappings):
        digest.update(f"{name}\0{size}\n".encode())
    return digest.hexdigest()


def _android_rows(tables, database, label):
    rows = {}
    for table in SWAP_TABLES:
        spec = tables.get((database, table))
        check(spec is not None, f"{label}: {database} has no {table} rows")
        check(all(before is None for before, _ in spec["rows"]), f"{label}: {database} {table} replaces existing rows")
        rows[table] = [dict(zip(spec["columns"], after)) for _, after in spec["rows"]]
    return rows


def transform(rows, assets, name_of):
    """The server's swap (clientdb/upgrades/sifac_stage_links.go applySIFACStageCatalog) on one Android
    catalog's song rows: assets are link rows, name_of(asset) the pack name the rows get."""
    out = {table: [dict(row) for row in values] for table, values in rows.items()}
    by_key = {(asset["table"], asset["asset_path"]): asset for asset in assets}
    by_from = {asset["from_pack"]: asset for asset in assets}
    for table in ROW_TABLES:
        for row in out[table]:
            asset = by_key.get((table, row["asset_path"]))
            if asset is not None:
                row.update(pack_name=name_of(asset), size=asset["size"])
        dependencies = table + "_dependency"
        swapped = {asset["asset_path"] for asset in assets if asset["table"] == table}
        out[dependencies] = [row for row in out[dependencies] if row["asset_path"] not in swapped] + [
            {"asset_path": asset["asset_path"], "dependency": dependency}
            for asset in assets if asset["table"] == table for dependency in asset["dependencies"]]
    touched = set()
    for row in out["m_asset_package_mapping"]:
        asset = by_from.get(row["pack_name"])
        if asset is not None:
            row.update(pack_name=name_of(asset), file_size=asset["size"], metapack_name=None, metapack_offset=0)
            touched.add(row["package_key"])
    for row in out["m_asset_pack"]:
        asset = by_from.get(row["pack_name"])
        if asset is not None:
            row["pack_name"] = name_of(asset)
    for row in out["m_asset_package"]:
        if row["package_key"] in touched:
            mappings = [m for m in out["m_asset_package_mapping"] if m["package_key"] == row["package_key"]]
            row.update(version=package_version(mappings), pack_num=len(mappings))
    return out


def _same_rows(left, right):
    return all(_canonical_rows(left[table]) == _canonical_rows(right[table]) for table in SWAP_TABLES)


def _check_versions(rows, label):
    for header in rows["m_asset_package"]:
        mappings = [m for m in rows["m_asset_package_mapping"] if m["package_key"] == header["package_key"]]
        check(header["version"] == package_version(mappings) and header["pack_num"] == len(mappings),
              f"{label}: package {header['package_key']} is not versioned from its mappings")


def _android_assets(base, pair, base_rows, pair_rows, database, label):
    """The link rows of one Android catalog: every stage or Timeline row whose pack differs."""
    assets = []
    for table in ROW_TABLES:
        own = {row["asset_path"]: row for row in base_rows[table]}
        built = {row["asset_path"]: row for row in pair_rows[table]}
        check(set(own) == set(built), f"{label}: {database} {table} keys differ between the song and the pair build")
        for key in sorted(own):
            a, b = own[key], built[key]
            if a["pack_name"] == b["pack_name"]:
                continue
            for row, pack in ((a, base), (b, pair)):
                check(links.MANAGED_PACK.fullmatch(row["pack_name"] or "") is not None
                      and (row["head"], row["key1"], row["key2"]) == (0, 0, 0),
                      f"{label}: {database} {table} {key} is not a whole-file MV pack")
                size, _ = pack.payload(row["pack_name"])
                check(row["size"] == size, f"{label}: {database} {table} {key} names {size} bytes, the row {row['size']}")
            mappings = [row for row in base_rows["m_asset_package_mapping"] if row["pack_name"] == a["pack_name"]]
            check(mappings and all((m["file_size"], m["metapack_name"], m["metapack_offset"]) == (a["size"], None, 0)
                                   for m in mappings)
                  and any(row["pack_name"] == a["pack_name"] for row in base_rows["m_asset_pack"]),
                  f"{label}: {database} does not map {a['pack_name']} as one whole file")
            size, sha = pair.payload(b["pack_name"])
            dependencies = sorted(row["dependency"] for row in pair_rows[table + "_dependency"] if row["asset_path"] == key)
            assets.append({"table": table, "asset_path": key, "from_pack": a["pack_name"], "from_size": a["size"],
                           "sha256": sha, "size": size, "dependencies": dependencies, "pair_pack": b["pack_name"]})
    return assets


def song_link(base, pair, config, gates_bytes, stage_id, label):
    """The link entry of one song (sifac_stage_links format) and its files [(asset, pair pack)]."""
    check((base.live_id, base.asset_id) == (pair.live_id, pair.asset_id),
          f"{label}: the pair build is song {pair.live_id}/{pair.asset_id}, the MV file {base.live_id}/{base.asset_id}")
    check(links.LIVES[0] <= base.live_id <= links.LIVES[1], f"{label}: live {base.live_id} is not an MV file slot")
    timeline, scene, own_model, picker = _song_keys(base, f"{label} (song)")
    pair_timeline, pair_scene, pair_model, pair_picker = _song_keys(pair, f"{label} (pair)")
    check((timeline, scene) == (pair_timeline, pair_scene),
          f"{label}: the pair build has another Timeline key or scene stage than the installed song")
    check(picker == pair_picker == config["stage"].get("pickerStage"),
          f"{label}: the pair build uses picker stage {pair_picker}, the song {picker}")
    renamed = _rename_stage_key(pair.catalog, pair_model, own_model)

    per_database = []
    for database in ANDROID:
        present = [(database, table) in base.catalog for table in SWAP_TABLES]
        if not any(present):
            continue
        base_rows = _android_rows(base.catalog, database, f"{label} (song)")
        pair_rows = _android_rows(renamed, database, f"{label} (pair)")
        _check_versions(base_rows, f"{label} (song) {database}")
        _check_versions(pair_rows, f"{label} (pair) {database}")
        assets = _android_assets(base, pair, base_rows, pair_rows, database, label)
        check(sum(asset["table"] == "stage" for asset in assets) == 1,
              f"{label}: {database}: the pair build's stage bundle is the song's own; there is nothing to link")
        check(_same_rows(transform(base_rows, assets, lambda asset: asset["pair_pack"]), pair_rows),
              f"{label}: {database}: the server's swap of the song's rows does not give the pair build's rows")
        per_database.append(assets)
    check(per_database, f"{label}: the catalog has no GL Android rows")
    first = per_database[0]
    check(all(assets == first for assets in per_database), f"{label}: the Android catalogs differ in what the pair changes")
    rename = {asset["pair_pack"]: asset["from_pack"] for asset in first}
    _compare_unchanged(base.catalog, renamed, rename, label)
    entry = {"live_id": base.live_id, "base": base.catalog_sha256, "gates": _sha256_bytes(gates_bytes),
             "assets": [[a["table"], a["asset_path"], a["from_pack"], a["from_size"], a["sha256"], a["size"],
                         a["dependencies"]] for a in sorted(first, key=lambda a: (a["table"], a["asset_path"]))]}
    return entry, [(asset, pair) for asset in first]


def expected_rows(base_rows, assets, stage_id, live_id):
    """What the server makes of one Android catalog's song rows when the stage is chosen (link names)."""
    return transform(base_rows, assets, lambda asset: links.pack_name(stage_id, live_id, asset["sha256"]))


# ------------------------------------------------------------------ manifest and output


def merge_link(stage, songs):
    """The stage entry's link with songs added or replaced (live_id order)."""
    current = stage.get("link")
    kept = {}
    if current is not None:
        check(isinstance(current, dict) and current.get("format") == links.FORMAT,
              f"{stage['id']} has a link object of another kind; it is left to its own tool")
        parsed, ours, stale = links.parse_link(stage)
        if not stale:
            raw = {song["live_id"]: song for song in current["songs"]}
            kept = {song["live_id"]: raw[song["live_id"]] for song in parsed}
    for song in songs:
        kept[song["live_id"]] = song
    check(len(kept) <= links.MAX_SONGS, f"{stage['id']}: more than {links.MAX_SONGS} linked songs")
    return {"format": links.FORMAT, "stage_sha256": stage["sha256"], "songs": [kept[live] for live in sorted(kept)]}


def build(manifest_path, stage_id, songs, out):
    """songs: [(SONG.sifasmv, PAIR_WORK)]. Returns entries.json."""
    manifest_path, out = Path(manifest_path), Path(out)
    check(not library._inside(out, REPOSITORY), f"--out {out} is inside the repository; choose a folder outside it")
    original = manifest_path.read_bytes()
    manifest = library.parse_manifest(original)
    stage = next((item for item in manifest["stages"] if item["id"] == stage_id), None)
    check(stage is not None, f"{stage_id} is not in {manifest_path}; add the stage with sifac_stage_library.py add first")
    check(manifest["archive_item"] or manifest["github_release_tag"],
          f"{manifest_path} names no archive.org item or GitHub release to host the link files")
    check(songs, "give at least one --song")
    entries, files, seen = [], {}, set()
    for base_path, work in songs:
        label = f"{Path(base_path).name} on {stage_id}"
        base = SongPack(base_path)
        check(base.live_id not in seen, f"live {base.live_id} is given twice")
        seen.add(base.live_id)
        config, gates_bytes, pair = read_pair(work, stage_id)
        entry, assets = song_link(base, pair, config, gates_bytes, stage_id, label)
        entries.append(entry)
        for asset, source in assets:
            name = links.pack_name(stage_id, base.live_id, asset["sha256"])
            files[library.file_name(name)] = (source, asset["pair_pack"], asset["size"], asset["sha256"])
    updated = dict(stage, link=merge_link(stage, entries))
    result = dict(manifest, stages=[updated if item["id"] == stage_id else item for item in manifest["stages"]])
    library.validate(result)
    parsed, ours, stale = links.parse_link(updated)
    check(ours and not stale and parsed, "the new link does not read back")
    library._check_new_out(out)

    upload, archive_upload, github_upload = [], [], []
    staged = {}
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".sifac-link-", dir=out.parent) as scratch:
        for name, (source, pack, size, sha) in sorted(files.items()):
            path = Path(scratch) / name
            source.extract(pack, path)
            check(library.sha256_file(path) == (size, sha), f"{name}: the extracted payload differs from its pin")
            staged[name] = (path, size, sha)
            entry = {"file": name, "folder": "files", "size": size, "sha256": sha}
            for host, address in library.source_urls(result, {"file": name}):
                entry["archive_url" if host == "archive.org" else "github_url"] = address
                (archive_upload if host == "archive.org" else github_upload).append(f"files/{name}")
            upload.append(entry)
        metadata = library.archive_metadata(result["archive_session"]) if result["archive_item"] else None
        report = {"archive_item": result["archive_item"], "github_release_tag": result["github_release_tag"],
                  "archive_item_new": False, "github_release_new": False, "added": [], "updated": [],
                  "unchanged": [], "relocated": [], "linked": {stage_id: sorted(seen)}, "upload": upload,
                  "archive_upload": archive_upload, "github_upload": github_upload, "archive_metadata": metadata}
        library._stage_upload_folder(out, {"files": staged}, report)
    data = library.dump_manifest(result)
    if data != original:
        library._atomic_write(manifest_path, data)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build SIFAC song x stage links from gate-passing pair builds.")
    parser.add_argument("--manifest", type=Path, default=library.DEFAULT_MANIFEST)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--song", nargs=2, action="append", metavar=("SONG_SIFASMV", "PAIR_WORK"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = build(args.manifest, args.stage, [(Path(a), Path(b)) for a, b in args.song], args.out)
    except (LinkBuildError, ValueError, OSError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    print(f"{args.stage}: linked {', '.join(str(live) for live in report['linked'][args.stage])}; "
          f"{len(report['upload'])} link file(s) in {args.out}/files")
    print(library.next_steps(args.out, report, args.manifest), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
