"""Resolve the approved Android stock templates for the private 0540 replay."""

import argparse
from hashlib import sha256
from pathlib import Path
import sqlite3
import time

from webtools.core import mv_studio_game


TEMPLATES = {
    "stage.unity3d": ("stage", "13", "80e36719b0532191c05af41e870e63c55f2f3daf5c1f9f5c3c08cdb442caa3fb"),
    "stage-cube.unity3d": ("stage", "7Wt", "bdfb8985dbbb1326c784c4633cd7bbb93a957d54105758c61d1aa5f676bcd746"),
    "stage-shader.unity3d": ("shader", "§{;", "429232faa11a605df37b1829d76158dab55a4f454956391af7e0321e02c32aa5"),
    "laser-shader.unity3d": ("shader", "§Vr", "4adae48d9063bc5f254ece2c730ac1c797895b4f98151a9252685dba0d71f13f"),
    "member-prop.unity3d": ("live_prop_skeleton", "{`F", "29e3fbc135bab905f1b72bb83d1ac4335607bf97c6f24302777c0d3bd33337f4"),
}


def prepare_stock(root, output):
    catalog = root / "assets/db/gl/asset_a_en.db"
    with sqlite3.connect(catalog.resolve(strict=True).as_uri() + "?mode=ro", uri=True) as db:
        selected = {name: mv_studio_game._resource(db, table, key, table) for name, (table, key, _) in TEMPLATES.items()}
        mv_studio_game._link_bundle_packs(db, selected.values())
    output.mkdir(mode=0o700)
    with mv_studio_game.shared_downloads():
        for name, descriptor in selected.items():
            data = mv_studio_game.load_asset(root, descriptor, download=True, deadline=time.monotonic() + 90)
            if data is None or sha256(data).hexdigest() != TEMPLATES[name][2]:
                raise ValueError(f"The stock Android template {name} did not match the verified source.")
            (output / name).write_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    prepare_stock(args.source, args.output)
    print(f"Verified {len(TEMPLATES)} Android stock templates.")


if __name__ == "__main__":
    main()
