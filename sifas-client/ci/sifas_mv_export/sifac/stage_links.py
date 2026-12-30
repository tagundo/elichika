#!/usr/bin/env python3
"""Write sifac-runtime/stage-links.tsv from the masterdata the game will use.

    python3 -I stage_links.py --masterdata masterdata.db --output stage-links.tsv [--live 93220 ...]

One row per MV that runs on a SIFAC stage: live id, 3D asset id, stage model
label, scene name. No id is built in. Run it again whenever a song or a stage is
installed or removed; the evaluator stays off for a pair that has no row.
"""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

QUERY = '''
SELECT DISTINCT pair.live_id, asset.id, stage.stage_model_asset_path, stage.scene_name
FROM (SELECT live_id, live_3d_asset_master_id AS asset FROM m_live_mv
      UNION SELECT live_id, live_3d_asset_master_id FROM m_live_difficulty) pair
JOIN m_live_3d_asset asset ON asset.id = pair.asset
JOIN m_live_stage stage ON stage.id = asset.live_stage_master_id
WHERE stage.stage_model_asset_path LIKE 'sfbody\\_%' ESCAPE '\\'
ORDER BY pair.live_id, asset.id'''


def links(masterdata, lives=()):
    with closing(sqlite3.connect(Path(masterdata).resolve().as_uri() + '?mode=ro', uri=True)) as database:
        rows = database.execute(QUERY).fetchall()
    if lives:
        rows = [row for row in rows if row[0] in lives]
        absent = sorted(set(lives) - {row[0] for row in rows})
        if absent:
            raise SystemExit('No SIFAC stage in the masterdata for live ' + ', '.join(map(str, absent)))
    seen = set()
    for live, asset, model, scene in rows:
        if (live, asset) in seen:
            raise SystemExit(f'Live {live} / 3D asset {asset} has more than one stage')
        seen.add((live, asset))
        if any(not isinstance(text, str) or len(text) > 63 or set(text) & set('\t\r\n') or not text
               for text in (model, scene)):
            raise SystemExit(f'Live {live} / 3D asset {asset} has an unusable stage name')
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--masterdata', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--live', type=int, action='append', default=[])
    args = parser.parse_args()
    rows = links(args.masterdata, args.live)
    args.output.write_text('# live_id\tlive_3d_asset_id\tstage_model\tscene_name\n' +
                           ''.join('\t'.join(map(str, row)) + '\n' for row in rows))
    print(f'{len(rows)} SIFAC stage link(s)')


if __name__ == '__main__':
    main()
