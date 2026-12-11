"""Install one pinned .sifasmv into the disposable standalone QA server with the server's own installer.

The server checkout's mv_song_pack.install_package (the code the Elichika tools use) installs the
pack's standalone target while the server is stopped. The receipt lists the rows the GL client
will read for this song: member mapping (and its formation fields: is_center, card_position,
x_2d/y_2d/z_2d), MV picker rows and the 3D asset.
"""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

FORMATION = ("position", "member_master_id", "suit_master_id", "is_center", "card_position", "x_2d", "y_2d",
             "z_2d")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, type=Path)
    parser.add_argument("--pack", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--live", required=True, type=int)
    parser.add_argument("--asset", required=True, type=int)
    args = parser.parse_args()
    root = args.server.resolve(strict=True)
    sys.path.insert(0, str(root))
    from mv_song_pack import install_package

    installed = install_package(root, args.pack.resolve(strict=True), target="standalone",
                                expected_sha256=args.sha256)
    if (installed.get("target"), installed.get("region"), installed.get("liveId"), installed.get("assetId")) != (
            "standalone", "gl", args.live, args.asset):
        raise SystemExit("The pack did not install the pinned Global standalone MV.")
    catalog = root / "assets/db/gl/masterdata.db"
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
        mapping = db.execute("SELECT m.position, m.member_master_id, m.suit_master_id FROM m_live l "
                             "JOIN m_live_member_mapping m ON m.mapping_id = l.live_member_mapping_id "
                             "WHERE l.live_id = ? ORDER BY m.position", (args.live,)).fetchall()
        # Centre receipt: the formation fields the client reads for this song's Original deck.
        formation = [dict(zip(FORMATION, row)) for row in db.execute(
            "SELECT " + ", ".join("m." + column for column in FORMATION) + " FROM m_live l "
            "JOIN m_live_member_mapping m ON m.mapping_id = l.live_member_mapping_id "
            "WHERE l.live_id = ? ORDER BY m.position", (args.live,))]
        picker = db.execute("SELECT live_stage_master_id, position, live_3d_asset_master_id FROM m_live_mv "
                            "WHERE live_id = ? ORDER BY position", (args.live,)).fetchall()
        asset = db.execute("SELECT timeline, live_stage_master_id, stage_effect_asset_path, "
                           "live_prop_skeleton_asset_path FROM m_live_3d_asset WHERE id = ?", (args.asset,)).fetchone()
    if not mapping or not picker or asset is None:
        raise SystemExit("The installed song is missing its mapping, picker or 3D asset rows.")
    print(json.dumps({"installed": installed, "memberMapping": mapping, "formation": formation,
                      "pickerSlots": picker,
                      "asset": {"timeline": asset[0], "stageMasterId": asset[1], "stageEffect": asset[2],
                                "propSkeleton": asset[3]}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
