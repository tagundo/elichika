"""Build the committed context-aware lip calibration (data/sifac_lip_context.json + data/sifac_lip_context_pairs.json).

usage: python3 -I -B build_sifac_lip_context.py --stock STOCK_ROOT --lyrics-root BTLB_ROOT --inventory INVENTORY.json
                                                  --modtools MODTOOLS --noesis-tools NOESIS/tools [--pairs-dir DIR]
                                                  [--out-dir qa/native-mv/server/data]

Run once (not per song). For each of the SIFAC songs that also have a SIFAS 3D MV (inventory sifas.has_3d_mv; the SIFAS
music id below): the song's SIFAC lyrics BTLB (BTLB_ROOT/<id>/score_<id>_lyrics_*.btlb) and the official SIFAS stock
Timeline of that music (sifac_port_stock.fetch from the GL catalog, the 3D live with the highest m_live_mv position)
are paired with noesis sifac_lip_pairs.compare_stock (same vowel, >= 50 % source coverage, IoU >= 0.25, the clock
offset found in the cue domain). --pairs-dir reuses earlier compare_stock documents (pairs-<id>.json) when their
source and stock sha256 equal the bytes read here; any other song is paired again. For every pair the stock clip's
timing, eases, blends and weight and the source cue's neighbours give one row (sifac_lip_context), and fit() learns the
context profile. Both outputs carry the input hashes (lyrics, stock Timeline, catalog, tool commits).
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

# The SIFAS music of each shared song (inventory sifas.matched_music_ids; 0110 has a 2D (87) and a 3D (122) match and
# uses the 3D one).
SONG_MUSIC = {
    "0010": 8, "0020": 11, "0030": 3, "0040": 21, "0050": 12, "0060": 13, "0070": 16, "0080": 32, "0090": 89,
    "0100": 9, "0110": 122, "0120": 1, "0130": 60, "0140": 10, "0180": 46, "0210": 25, "0260": 62, "0270": 6,
    "0300": 4, "0310": 5, "0320": 37, "0350": 17, "0370": 100, "0420": 49, "0430": 43, "0440": 23, "0460": 2,
    "0610": 14, "0650": 36, "0660": 68, "0670": 7, "0710": 71, "1010": 1001, "1020": 1002, "1030": 1003,
    "1040": 1009, "1050": 1017, "1060": 1036, "1070": 1004, "1080": 1005, "1090": 1006, "1100": 1030, "1110": 1008,
    "1120": 1007, "1150": 1042, "1160": 1044, "1170": 1046, "1180": 1011, "1190": 1013, "1200": 1049, "1250": 1022,
    "1260": 1072, "1270": 1054, "1280": 1025, "1290": 1057, "1330": 1060, "1350": 1010, "1360": 1015, "1440": 1083,
    "1450": 1079}
FPS = 60


def sha(raw):
    return sha256(raw).hexdigest()


def git_head(path):
    done = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def stock_live(db, music):
    return db.execute(
        "SELECT l.live_id, l.live_member_mapping_id, a.timeline FROM m_live l JOIN m_live_mv mv ON mv.live_id=l.live_id "
        "JOIN m_live_3d_asset a ON a.id=mv.live_3d_asset_master_id WHERE l.music_id=? AND l.is_2d_live=0 "
        "AND l.live_id<20000 ORDER BY mv.position DESC LIMIT 1", (music,)).fetchone()


def song_rows(song, lyrics, stock_raw, document):
    """Pair rows of one song (sifac_lip_context.fit rows)."""
    import sifac_lip_context as context
    from sifac_lip_pairs import _source_tracks
    from webtools.core.mv_studio_timeline import parse_timeline

    events = {}
    for track in parse_timeline(stock_raw, "stock")["tracks"]:
        if track["nativeClass"] == "MemberLipSyncTrack":
            for event in track["events"]:
                events[event["id"]] = event
    lag = document["offset_frames"]
    rows = []
    for member_key, lane in sorted(document["lyrics_lanes"].items()):
        member = int(member_key)
        cues = _source_tracks(lyrics, {member: lane})[member]
        ctx = context.contexts([(cue.start, cue.stop, cue.shape) for cue in cues])
        where = {(cue.lane, cue.event): position for position, cue in enumerate(cues)}
        pool, _ = context.pool_of(member)
        for pair in document["pairs"]:
            if pair["member_id"] != member:
                continue
            position = where[(pair["source_lane"], pair["source_event"])]
            cue, event = cues[position], events[pair["target_clip"]]
            values = event["values"]
            start, stop = event["start"] * FPS, (event["start"] + event["duration"]) * FPS
            blend_in, blend_out = values.get("blendIn", -1.), values.get("blendOut", -1.)
            rows.append({"song": song, "member": member, "pool": pool, **ctx[position],
                         "start": start - (cue.start + lag), "end": stop - (cue.stop + lag),
                         "easeIn": blend_in if blend_in > 0 else values.get("easeIn", 0.),
                         "easeOut": blend_out if blend_out > 0 else values.get("easeOut", 0.),
                         "weight": pair["weight"], "stable": pair.get("reference_weight_stable", True)})
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("stock", "lyrics-root", "inventory", "modtools", "noesis-tools"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--pairs-dir", type=Path)
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "data")
    args = parser.parse_args(argv)
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[3]),
                    str(args.modtools.resolve()), str(args.noesis_tools.resolve())]
    import sifac_lip_context as context
    import sifac_port_stock as stock
    from sifac_lip_pairs import compare_stock

    inventory = json.loads(args.inventory.read_text())
    shared = {item["id"]: item for item in inventory["songs"] if (item.get("sifas") or {}).get("has_3d_mv")}
    if set(shared) != set(SONG_MUSIC):
        raise SystemExit(f"the inventory's shared songs differ from SONG_MUSIC: {sorted(set(shared) ^ set(SONG_MUSIC))}")
    gl = Path(args.stock) / "assets/db/gl"
    db = sqlite3.connect(f"file:{gl / 'masterdata.db'}?mode=ro", uri=True)
    summary, rows = [], []
    for song in sorted(SONG_MUSIC):
        music = SONG_MUSIC[song]
        if music not in shared[song]["sifas"]["matched_music_ids"]:
            raise SystemExit(f"{song}: SIFAS music {music} is not an inventory match")
        lyric_paths = sorted((args.lyrics_root / song).glob(f"score_{song}_lyrics_*.btlb"))
        if len(lyric_paths) != 1:
            raise SystemExit(f"{song}: {len(lyric_paths)} lyrics BTLBs under {args.lyrics_root / song}")
        lyrics = lyric_paths[0].read_bytes()
        live, mapping, timeline_key = stock_live(db, music)
        stock_raw, info = stock.fetch(args.stock, "live_timeline", timeline_key, "timeline")
        positions = {member: position for position, member in db.execute(
            "SELECT position, member_master_id FROM m_live_member_mapping WHERE mapping_id=?", (mapping,))}
        charas = [slot["chara_id"] for slot in shared[song]["members"]["slots"]]
        slots = {chara: positions[chara if chara < 10 else chara + 90] for chara in charas
                 if (chara if chara < 10 else chara + 90) in positions}
        document, reused = None, False
        cached = args.pairs_dir / f"pairs-{song}.json" if args.pairs_dir else None
        if cached is not None and cached.is_file():
            document = json.loads(cached.read_text())
            reused = (document.get("source_sha256") == sha(lyrics) and document.get("stock_sha256") == sha(stock_raw)
                      and {int(k): v for k, v in document["member_slots"].items()} == slots)
            if not reused:
                document = None
        if document is None:
            document = compare_stock(lyrics, stock_raw, slots, song_id=song)
            document = json.loads(json.dumps(document))
        song_level = song_rows(song, lyrics, stock_raw, document)
        rows += song_level
        members = {}
        for row in song_level:
            members[str(row["member"])] = members.get(str(row["member"]), 0) + 1
        summary.append({"song": song, "sifasMusic": music, "sifasLive": live, "timelineKey": timeline_key,
                        "stockSha256": sha(stock_raw), "lyrics": lyric_paths[0].name, "lyricsSha256": sha(lyrics),
                        "memberSlots": {str(k): v for k, v in sorted(slots.items())},
                        "offsetFrames": document["offset_frames"], "alignment": document["alignment"]["method"],
                        "pairs": len(document["pairs"]),
                        "stablePairs": sum(p.get("reference_weight_stable", True) for p in document["pairs"]),
                        "pairsPerMember": dict(sorted(members.items())), "reusedPairsDocument": reused})
        print(json.dumps({"song": song, "pairs": len(document["pairs"]), "rows": len(song_level), "reused": reused}),
              flush=True)
    pairs_document = {
        "schema": "sifac-lip-context-pairs/1", "songs": summary,
        "inputs": {"masterdataSha256": sha((gl / "masterdata.db").read_bytes()),
                   "assetCatalogSha256": sha((gl / "asset_a_en.db").read_bytes()),
                   "inventorySha256": sha(args.inventory.read_bytes()),
                   "noesis": {"head": git_head(args.noesis_tools.parent),
                              "sifacLipPairsSha256": sha((args.noesis_tools / "sifac_lip_pairs.py").read_bytes())},
                   "modtools": git_head(args.modtools), "elichika": git_head(Path(__file__).resolve().parents[3]),
                   "pairRule": "noesis sifac_lip_pairs.compare_stock (same vowel, >= 50 % coverage, IoU >= .25)"},
        "rows": len(rows)}
    pairs_text = json.dumps(pairs_document, indent=1, ensure_ascii=False) + "\n"
    targets = context.fit(rows)
    profile = context.profile_document(targets, {"pairsSummarySha256": sha(pairs_text.encode()),
                                                 "songs": len(summary), "rows": len(rows)})
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "sifac_lip_context_pairs.json").write_text(pairs_text)
    (args.out_dir / "sifac_lip_context.json").write_text(json.dumps(profile, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({target: entry.get("selected") or entry["selectedByShape"] for target, entry in targets.items()}))


if __name__ == "__main__":
    main()
