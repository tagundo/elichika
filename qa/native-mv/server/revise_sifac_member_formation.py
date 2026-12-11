"""Revise the member formation rows of an existing SIFAC .sifasmv to the source rule, without changing its assets.

usage: python3 -I -B revise_sifac_member_formation.py SOURCE.sifasmv OUTPUT.sifasmv --song 0340 \
           --live-datas live_datas.bin --live-zip live.zip --masterdata stock/masterdata.db [--sha256 SOURCE_SHA256]

The rows are the ones sifac_port_register writes for a new port (sifac_port_formation.formation_rows):
  - slots: the song's s_music_datas slot list (live_datas.bin); position k of the pack must hold slot k's member;
  - source X of each slot: the median X of its <Name>_xrot translation in the song's own motion PAC
    (live/<id>/cNN_<id>.pac in the PS4 live.zip; exactly one motion per chara is required);
  - template rows: the stock m_live_member_mapping rows of the pack's template live (_elichika_mv_studio_song
    source_live_id), read from the stock masterdata.db by the live's live_member_mapping_id.
Every row keeps its position, member and suit; card_position = position; is_center / x_2d / y_2d / z_2d come from the
template row the slot's place matches. Each revised catalog gets revision + 1 and keeps the catalogs it replaces
(the current one is added to "replaces"), so an installed older revision updates in place. Payloads, the stage review
and every other archive entry are copied unchanged; the written pack must pass the song pack gate against SOURCE.
DEVICE CHECK before delivery: which screen side a negative x_2d draws on is not proven on a device (the rule takes it
to be the left, sifac_port_formation.DEVICE_CHECK). The receipt of every target repeats it as "deviceCheck"; a
revised pack stays a candidate until a device run shows the centre and both sides where the source has them.
Built for the Susume 0340 pack (93002, template 10015), whose rows came from SIFAS-Client
.github/qa/susume-0340-compose/compile_susume_pack.py (template row k copied onto ARTISTS k) and were carried
unchanged by every later round.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfileobj
import sqlite3
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_mv_song_pack import _encode, _entry, _verify_written, pack
from mv_song_catalog_delta import MAX_PREDECESSORS, validate_delta
from sifac_pack_gate import require_song_pack_gate
import sifac_port_formation as formation_rule
import sifac_port_source as source

MAPPING, SONGS = "m_live_member_mapping", "_elichika_mv_studio_song"


def _descriptor(raw):
    return {"sha256": sha256(raw).hexdigest(), "bytes": len(raw)}


def _rows(tables, table):
    entry = tables[table]
    return [dict(zip(entry["columns"], after)) for before, after in entry["rows"] if before is None]


def _replace_rows(tables, table, update):
    entry = tables[table]
    for pair in entry["rows"]:
        if pair[0] is None:
            row = dict(zip(entry["columns"], pair[1]))
            update(row)
            pair[1] = [row[column] for column in entry["columns"]]


def song_formation(song, *, live_datas, live_zip, bmarc, native, arc):
    """(slots, source X per slot) of a SIFAC song from live_datas.bin and its motion PACs in live.zip."""
    slots = source.music_row(Path(live_datas).read_bytes(), int(song))["slots"]
    xs = []
    with ZipFile(live_zip) as archive:
        for chara in slots:
            entries = source.pac_entries(archive.read(f"live/{song}/c{chara:02d}_{song}.pac"), native, arc)
            motions = [(name, value) for name, value in entries
                       if name.rsplit("/", 1)[-1].startswith(f"mot_{chara:02d}_") and name.endswith(".bmarc")]
            if len(motions) != 1:
                raise ValueError(f"c{chara:02d}_{song}.pac holds {len(motions)} motions; the formation needs one.")
            name, value = motions[0]
            if value.startswith(b"cmp\0"):
                from webtools.core import sifac_stage_source

                value = sifac_stage_source._decompress(value, native)
            xs.append(formation_rule.motion_median_x(value, name.rsplit("/", 1)[-1], bmarc))
    return slots, xs


def revise_catalog(snapshot, *, live_id, slots, source_x, masterdata):
    """Apply the formation to one catalog snapshot in place; returns the formation receipt."""
    master = snapshot["catalogs"]["masterdata.db"]
    song, = _rows(master, SONGS)
    live, = (row for row in _rows(master, "m_live") if row["live_id"] == live_id)
    mapping_id = live["live_member_mapping_id"]
    rows = sorted((row for row in _rows(master, MAPPING) if row["mapping_id"] == mapping_id),
                  key=lambda row: row["position"])
    members = [source.sifas_member(chara) for chara in slots]
    if [row["position"] for row in rows] != list(range(1, len(slots) + 1)) or \
            [row["member_master_id"] for row in rows] != members:
        raise ValueError(f"The pack's member rows {[(r['position'], r['member_master_id']) for r in rows]} are not "
                         f"the slot list {slots} (SIFAS members {members}) in position order.")
    with sqlite3.connect(f"file:{Path(masterdata).resolve()}?mode=ro", uri=True) as db:
        template_mapping, template_rows = formation_rule.template_mapping(db, song["source_live_id"])
    placed = formation_rule.formation_rows(slots, template_rows, source_x)
    by_position = {row["position"]: row for row in placed["rows"]}
    before = [dict(row) for row in rows]

    def update(row):
        if row["mapping_id"] == mapping_id:
            target = by_position[row["position"]]
            row.update({key: target[key] for key in ("card_position", *formation_rule.FORMATION)})

    _replace_rows(master, MAPPING, update)
    _replace_rows(master, SONGS, lambda row: row.update(revision=row["revision"] + 1))
    after = sorted((row for row in _rows(master, MAPPING) if row["mapping_id"] == mapping_id),
                   key=lambda row: row["position"])
    return {**placed, "templateLive": song["source_live_id"], "templateMappingId": template_mapping,
            "before": before, "after": after}


def revise(source_pack, output, *, song, live_datas, live_zip, masterdata, expected_sha256=None):
    from webtools.core import sifac_stage_source

    native, bmarc = sifac_stage_source.decoder_modules()[:2]
    slots, xs = song_formation(song, live_datas=live_datas, live_zip=live_zip, bmarc=bmarc, native=native,
                               arc=sifac_stage_source._arc)
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    receipts = {}
    with pack._archive(source_pack, expected_sha256) as original, \
            TemporaryDirectory(prefix=".sifac-formation-", dir=output.parent) as directory:
        package = pack._read_package(original)
        manifest = pack._manifest(original)
        live_id, asset_id = manifest["liveId"], manifest["assetId"]
        staged = Path(directory) / "formation.sifasmv"
        rewritten = set()
        with ZipFile(staged, "x") as revised:
            for target, profile in manifest["targets"].items():
                name = f"catalog/{target}.json"
                current = original.read(name)
                if _descriptor(current) != profile["catalog"]:
                    raise ValueError("The catalog differs from its manifest.")
                snapshot = pack._json(current)
                receipts[target] = revise_catalog(snapshot, live_id=live_id, slots=slots, source_x=xs,
                                                  masterdata=masterdata)
                validate_delta(snapshot, live_id=live_id, asset_id=asset_id,
                               pack_names={Path(path).name for path in profile["files"] if path.startswith("static/")})
                catalog = _encode(snapshot)
                previous = [current]
                for entry_name, descriptor in pack._previous_entries(target, package.profiles[target].replaces):
                    raw = original.read(entry_name)
                    if _descriptor(raw) != {"sha256": descriptor.sha256, "bytes": descriptor.bytes}:
                        raise ValueError("A previous catalog differs from its manifest.")
                    previous.append(raw)
                    rewritten.add(entry_name)
                unique = {_descriptor(raw)["sha256"]: raw for raw in previous}
                if len(unique) > MAX_PREDECESSORS:
                    raise ValueError("The revision exceeds the supported predecessor limit.")
                descriptors = [_descriptor(raw) for raw in unique.values()]
                profile["replaces"] = descriptors[0] if len(unique) == 1 else descriptors
                for digest, raw in unique.items():
                    suffix = f".{digest}" if len(unique) > 1 else ""
                    revised.writestr(_entry(f"catalog/{target}.previous{suffix}.json"), raw)
                revised.writestr(_entry(name), catalog)
                profile["catalog"] = _descriptor(catalog)
                rewritten.add(name)
            revised.writestr(_entry("manifest.json"), _encode(manifest))
            for entry in original.infolist():
                if entry.filename == "manifest.json" or entry.filename in rewritten:
                    continue
                with original.open(entry) as body, revised.open(_entry(entry.filename), "w") as destination:
                    copyfileobj(body, destination, pack.CHUNK)
        _verify_written(staged)
        require_song_pack_gate(staged, reference=source_pack)
        staged.chmod(0o600)
        if os.name == "nt":
            os.rename(staged, output)
        else:
            os.link(staged, output)
    return {"pack": pack.describe(output, include_sha256=True), "slots": slots, "sourceX": xs,
            "formation": receipts}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--song", required=True, help="SIFAC music id, e.g. 0340")
    parser.add_argument("--live-datas", type=Path, required=True)
    parser.add_argument("--live-zip", type=Path, required=True)
    parser.add_argument("--masterdata", type=Path, required=True, help="stock GL masterdata.db (template rows)")
    parser.add_argument("--sha256")
    args = parser.parse_args()
    try:
        result = revise(args.source, args.output, song=args.song, live_datas=args.live_datas, live_zip=args.live_zip,
                        masterdata=args.masterdata, expected_sha256=args.sha256)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
