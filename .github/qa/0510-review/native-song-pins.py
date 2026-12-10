"""Read playback pins from one exact native MV package without extracting its media."""

import argparse
from hashlib import file_digest, sha256
import json
from math import isfinite
from pathlib import Path
import re
from zipfile import ZipFile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def small_json(archive, name):
    entries = [item for item in archive.infolist() if item.filename == name]
    require(len(entries) == 1 and 0 < entries[0].file_size <= 2 * 1024 * 1024, f'Invalid {name}')
    raw = archive.read(entries[0])
    return json.loads(raw), raw


def rows(tables, table, **filters):
    entry = tables.get(table, {})
    columns = entry.get('columns', ())
    matches = []
    for _, after in entry.get('rows', ()):
        if after is None:
            continue
        row = dict(zip(columns, after, strict=True))
        if all(row.get(key) == value for key, value in filters.items()):
            matches.append(row)
    return matches


def one(tables, table, **filters):
    matches = rows(tables, table, **filters)
    require(len(matches) == 1, f'The package must declare one {table} selection')
    return matches[0]


def original_roster(master, mapping_id, expected_members=None):
    cast = rows(master, 'm_live_member_mapping', mapping_id=mapping_id)
    require(1 <= len(cast) <= 12 and all(type(row[key]) is int and row[key] > 0 for row in cast
                                       for key in ('position', 'member_master_id', 'suit_master_id')),
            'The native Original roster needs explicit playable members and costumes')
    cast.sort(key=lambda row: row['position'])
    roster = [[row['position'], row['member_master_id'], row['suit_master_id']] for row in cast]
    members = tuple(member for _, member, _ in roster)
    require([position for position, _, _ in roster] == list(range(1, len(roster) + 1))
            and len(set(members)) == len(roster), 'Original roster positions and members must be unique')
    if expected_members is not None:
        require(members == tuple(expected_members), 'The native roster differs from the measured source role order')
    for _, member, suit in roster:
        updates = rows(master, 'm_suit', id=suit)
        require(not updates or (len(updates) == 1 and updates[0]['member_m_id'] == member),
                'A managed Original costume belongs to a different performer')
    return roster


def read_pins(path, expected_sha, source_song, target, *, duration_seconds=None, expected_members=None,
              stale_manifest_costume=None):
    require(re.fullmatch(r'[0-9a-f]{64}', expected_sha) is not None, 'Use a full package SHA-256 pin')
    require(re.fullmatch(r'\d{4}', source_song) is not None, 'Use the four-digit source song ID')
    with path.open('rb') as source:
        require(file_digest(source, 'sha256').hexdigest() == expected_sha, 'The exact MV package differs')
    with ZipFile(path) as archive:
        manifest, _ = small_json(archive, 'manifest.json')
        catalog, raw = small_json(archive, f'catalog/{target}.json')
    require(manifest['schema'] in ('elichika.mv-song-pack/1', 'elichika.sifac-0540-mod/1')
            and manifest.get('sourceSongId', source_song) == source_song and manifest['region'] == 'gl'
            and manifest['nativeAssetPlatform'] == 'android', 'Unexpected source song or runtime platform')
    live, asset = manifest['liveId'], manifest['assetId']
    require(type(live) is int and 93000 <= live <= 200000 and asset == live * 100 + 1,
            'Unexpected managed song registration')
    duration = manifest.get('durationSeconds', duration_seconds)
    require(type(duration) in (int, float) and isfinite(duration) and duration > 1,
            'Expected the actual soundtrack duration')
    if duration_seconds is not None:
        require(abs(duration - duration_seconds) < .03, 'The package duration differs from the measured audio')
    profile = manifest['targets'][target]
    catalog_sha = sha256(raw).hexdigest()
    require(profile['catalog'] == {'bytes': len(raw), 'sha256': catalog_sha}, 'The profile catalog differs')
    catalogs = catalog['catalogs']
    master = catalogs['masterdata.db']
    song = one(master, 'm_live', live_id=live)
    require(song['is_2d_live'] in (0, False) and song['bgm_path'] and song['chorus_bgm_path'],
            'The profile needs 3D MV and normal song audio')
    if 'sourceSongId' not in manifest:
        source_music = 90000 + int(source_song)
        require(song['music_id'] == source_music and song['bgm_path'] == f'music_{source_music}'
                and song['chorus_bgm_path'] == f'music_{source_music}_SABI', 'The exact registered source audio differs')
    registered = one(master, 'm_live_3d_asset', id=asset)
    stage = one(master, 'm_live_stage', id=registered['live_stage_master_id'])
    roster = original_roster(master, song['live_member_mapping_id'], expected_members)
    solo_fields = {}
    if len(roster) == 1:
        _, member, suit = roster[0]
        # nicoCostumeId is informational (no installer or client reads it). A pack whose slot costume was retired may
        # still carry the old ID; it is accepted only when the caller names that exact ID, and is reported.
        stated = manifest.get('nicoCostumeId', suit)
        require(manifest.get('nicoMemberId', member) == member
                and (stated == suit or stale_manifest_costume is not None and stated == stale_manifest_costume),
                'The manifest and native Original roster disagree')
        solo_fields = {'memberId': member, 'suitId': suit}
        if stated != suit:
            solo_fields['manifestNicoCostumeId'] = stated
    mv = [(row['live_stage_master_id'], row['position'], row['live_3d_asset_master_id'])
          for row in rows(master, 'm_live_mv', live_id=live)]
    mv.sort(key=lambda row: row[1])
    require(mv and mv[0][1] == 1 and all(row[2] == asset for row in mv)
            and len({row[1] for row in mv}) == len(mv), 'Invalid native MV picker mapping')
    advanced = one(master, 'm_live_difficulty', live_id=live, live_difficulty_type=30)
    difficulty = advanced['live_difficulty_id']
    require(difficulty == live * 1000 + 301 and advanced['live_3d_asset_master_id'] == asset
            and advanced['unlock_pattern'] == 1, 'The native MV picker difficulty is not open and exact')
    difficulties = sorted((row['live_difficulty_id'], row['live_difficulty_type'], row['live_3d_asset_master_id'],
                           row['unlock_pattern']) for row in rows(master, 'm_live_difficulty', live_id=live))
    files = profile['files']
    require(f'assets/stages/{difficulty}.json' in files, 'The exact native difficulty lacks its stage document')
    stage_asset = one(catalogs['asset_a_en.db'], 'stage', asset_path=stage['stage_model_asset_path'])
    stage_path = f"static/{stage_asset['pack_name']}"
    require(stage_path in files and files[stage_path]['bytes'] == stage_asset['size'],
            'The exact native stage model is absent or differs from its managed asset row')

    return {'sourceSongId': source_song, 'target': target, 'title': manifest['name'],
            'durationSeconds': duration, 'packageSha256': expected_sha, 'catalogSha256': catalog_sha,
            'profiles': sorted(manifest['targets']), 'catalogs': sorted(catalogs), 'files': files,
            'liveId': live, 'assetId': asset, 'nativeDifficultyId': difficulty,
            'originalRoster': roster, **solo_fields, 'pickerStageId': mv[0][0], 'pickerSlots': [list(row) for row in mv],
            'difficultyRows': [list(row) for row in difficulties], 'musicId': song['music_id'],
            'musicSheet': song['bgm_path'], 'previewSheet': song['chorus_bgm_path'],
            'stageMasterId': registered['live_stage_master_id'], 'timelineKey': registered['timeline'],
            'scene': stage['scene_name'], 'stageModelKey': stage['stage_model_asset_path'], 'stagePack': stage_path}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pack', required=True, type=Path)
    parser.add_argument('--sha256', required=True)
    parser.add_argument('--source-song', required=True)
    parser.add_argument('--target', choices=('standalone', 'editor'), required=True)
    parser.add_argument('--duration-seconds', type=float)
    parser.add_argument('--members', nargs='+', type=int, help='Measured source members in native formation order')
    parser.add_argument('--stale-manifest-costume', type=int,
                        help='The retired slot costume ID the manifest nicoCostumeId may still state (reported)')
    args = parser.parse_args()
    print(json.dumps(read_pins(args.pack, args.sha256, args.source_song, args.target,
                               duration_seconds=args.duration_seconds, expected_members=args.members,
                               stale_manifest_costume=args.stale_manifest_costume), ensure_ascii=False))


if __name__ == '__main__':
    main()
