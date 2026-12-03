"""Prepare only the disposable GL Android Ai head-accessory playback fixture."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import sqlite3
import tempfile

from archive_profile_download import PublicHTTP
from sifas_asset_crypto import crypt_section


SERVER_SHA = '51727bae11df587bb49bb0a0fd69a270018c380b'
CLIENT_SHA = 'cbb589db6c0cad6680c7c1b86d4d423ffa12218a625be480bbcced5d832f0924'
CERT_SHA = 'fed020601692d2e759286831ad229f0c8e4562a8e90f9067d7472fa5fc99f930'
ARCHIVE = 'https://archive.org/download/elichika-assets-20261115-e316340d-fa6f6031-'
MEMBER, SUIT, LIVE, ASSET = 205, 402052007, 12006, 1200601
FIXTURE_USER = 123456789
STOCK_DEFAULT_SUIT = 102051001
SUIT_PATH, SUIT_PACKAGE = '!eH', 'suit:402052007'
RIBBON_ROOT, RIBBON_BONE = 'RibbonA_Root_Dyna', 'RibbonA1_Dyna'
LIVE_DISPLAY_ORDER = 33205001

# Individually addressed packs from the signed-off GL Android EN profile.
PACKS = {
    'a5zbqy': ('b02', 1000121, 'b43f21b858a80a2246a4a0cb44d3dd83a325635554baf1dcc1447b1840bc57f2'),
    'olvjah': ('b01', 826790, 'd33fc2df9c566a0b7286747b40cb5647c0cc8944752a5d75a789c537f16d0b2e'),
    'rmptql': ('b04', 415327, '847d406f4b78c659d0af632ff9f0de70c38ba996aebccdaf7868c85fee6eeb47'),
}
SECTIONS = {
    'donor': ('OU', 'a5zbqy', 0, 1000121, 377408237, 1990097614,
              '3d636005c03755cf84a4468077aa1bf9b679ea690dbbee699e3b994446ebaedb'),
    'wearer': (SUIT_PATH, 'olvjah', 0, 826790, 1454449921, 442570088,
               'b113d2c4718030b54c428af252ba2d79b5e8b62b798dfd5af8ba93a2570d0d69'),
    'face': ('("', 'rmptql', 0, 410119, -1471387997, -960954844,
             '51d1977a7fe3dd15963acd858df8781888504df92bc5bbabe341b0342ad62bb0'),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fetch_sections(folder):
    network = PublicHTTP()
    bundles, packs = {}, {}
    for label, (_, name, start, length, key1, key2, expected) in SECTIONS.items():
        item, size, pack_sha = PACKS[name]
        with network.open(f'{ARCHIVE}{item}/packs/{name}') as response:
            intact = response.read(size + 1)
        require(len(intact) == size and sha(intact) == pack_sha, f'{name}: Archive pack differs')
        packs[name] = intact
        plain = bytearray(intact[start:start + length])
        crypt_section(plain, 12345, key1, key2)
        require(sha(plain) == expected, f'{label}: original Unity bundle differs')
        bundles[label] = folder / f'{label}.unity'
        bundles[label].write_bytes(plain)
    return bundles, packs


def graft_ribbon(bundles, staged):
    import numpy as np
    import UnityPy
    import costume_part_transplant as transplant
    from lower_body_swap import BodyMesh

    def hair(path):
        env = UnityPy.load(str(path))
        _, index = transplant._index(env)
        candidates = [obj.path_id for obj in env.objects if obj.type.name == 'SkinnedMeshRenderer'
                      and transplant._go_name(index, obj.read_typetree()['m_GameObject']['m_PathID']) == 'Hair']
        require(len(candidates) == 1, 'Expected exactly one skinned Hair renderer')
        return env, candidates[0]

    _, donor_id = hair(bundles['donor'])
    original, target_id = hair(bundles['wearer'])
    output = staged / 'hair-graft.unity'
    before = BodyMesh(original, str(bundles['wearer']), target_id)
    transplant.transplant_part(str(bundles['donor']), str(bundles['wearer']), str(output),
                               part_root=RIBBON_ROOT, donor_renderer=donor_id, target_renderer=target_id,
                               uv_placement='same_position_keep_receiver',
                               face_companions=[str(bundles['face'])], verbose=False)
    require(transplant.validate(str(output), verbose=False), 'The saved ribbon graft has invalid Unity references')
    env = UnityPy.load(str(output))
    after = BodyMesh(env, str(output), target_id)
    added = after.n - before.n
    triangles = len(after.tris()) - len(before.tris())
    require((added, triangles) == (78, 84), 'The saved graft differs from the verified ribbon geometry counts')
    require(len(after.tt['m_SubMeshes']) == len(after.smr['m_Materials']) == 1,
            'The ribbon is outside the first and only original draw slot')
    bone = after.bones.index(RIBBON_BONE)
    influence = np.any((after.bi[-added:] == bone) & (after.bw[-added:] > 0), axis=1)
    require(influence.all(), 'Some ribbon vertices do not use the animated ribbon bone')
    untouched = transplant._index(original)[1]
    known = transplant._index(env)[1]
    scripts = transplant._scriptname_map(list(known.values()))
    swings = []
    managers = []
    for obj in known.values():
        if obj.type.name != 'MonoBehaviour':
            continue
        data = transplant._safe_tt(obj) or {}
        kind = scripts.get(data.get('m_Script', {}).get('m_PathID'))
        if kind == 'SwingBoneManager':
            managers.append(data)
        elif kind == 'SwingBone' and obj.path_id not in untouched and data.get('m_Enabled') == 1:
            name = transplant._go_name(known, data.get('m_GameObject', {}).get('m_PathID'))
            if name == RIBBON_BONE:
                swings.append(obj.path_id)
    require(len(swings) == 1 and any(any(ref.get('m_PathID') == swings[0]
            for ref in row.get('lodBones', [])) for row in managers),
            'The saved ribbon bone is not in the native swing manager')
    return output.read_bytes(), {'sourceTriangles': len(before.tris()), 'sourceVertices': before.n,
                                 'graftTriangles': len(after.tris()), 'graftVertices': after.n,
                                 'addedTriangles': triangles, 'addedVertices': added,
                                 'weightedVertices': int(influence.sum()), 'bone': RIBBON_BONE}


def configure_fixture(asset_db, master_db, cache, packs, edited):
    with sqlite3.connect(asset_db) as assets:
        assets.execute('ATTACH DATABASE ? AS master', (str(master_db),))
        with assets:
            for asset, pack, offset, size, key1, key2, _ in SECTIONS.values():
                assert_row(assets, 'SELECT pack_name,head,size,key1,key2 FROM member_model WHERE asset_path=?',
                           (asset,), (pack, offset, size, key1, key2))
            assert_row(assets, 'SELECT member_m_id,model_asset_path FROM master.m_suit WHERE id=?',
                       (SUIT,), (MEMBER, SUIT_PATH))
            assert_row(assets, 'SELECT member_m_id,model_asset_path FROM master.m_suit WHERE id=?',
                       (STOCK_DEFAULT_SUIT,), (MEMBER, '.y'))
            assert_row(assets, 'SELECT suit_m_id FROM master.m_member_init WHERE member_m_id=?',
                       (MEMBER,), (STOCK_DEFAULT_SUIT,))
            # The game's observed Original MV resolves the wearer's default outfit.
            # Point only the disposable Ai wardrobe at an outfit she already owns.
            assets.execute('UPDATE master.m_member_init SET suit_m_id=? WHERE member_m_id=? AND suit_m_id=?',
                           (SUIT, MEMBER, STOCK_DEFAULT_SUIT))
            assert_row(assets, 'SELECT suit_m_id FROM master.m_member_init WHERE member_m_id=?', (MEMBER,), (SUIT,))
            assert_row(assets, 'SELECT live_member_mapping_id FROM master.m_live WHERE live_id=?', (LIVE,), (LIVE,))
            assert_row(assets, 'SELECT display_order FROM master.m_live WHERE live_id=?', (LIVE,), (LIVE_DISPLAY_ORDER,))
            # Keep the exact song and its group. The two isolated accounts see it at the
            # start of the ordinary carousel, without a circular search from another group.
            first_order, = assets.execute('SELECT MIN(l.display_order) FROM master.m_live l '
                                          'JOIN master.m_live_mv v USING(live_id)').fetchone()
            display_order = first_order - 1
            assert_row(assets, 'SELECT count(*) FROM master.m_live WHERE display_order=?', (display_order,), (0,))
            assets.execute('UPDATE master.m_live SET display_order=? WHERE live_id=?', (display_order, LIVE))
            assert_row(assets, 'SELECT l.live_id FROM master.m_live l JOIN master.m_live_mv v USING(live_id) '
                       'ORDER BY l.display_order LIMIT 1', (), (LIVE,))
            assert_row(assets, 'SELECT member_master_id,suit_master_id FROM master.m_live_member_mapping WHERE mapping_id=?',
                       (LIVE,), (MEMBER, 102052001))
            stages = assets.execute('SELECT live_stage_master_id,position,live_3d_asset_master_id '
                                    'FROM master.m_live_mv WHERE live_id=? ORDER BY position', (LIVE,)).fetchall()
            require(stages == [(1000702, 1, ASSET), (1000801, 2, 1200602), (1000601, 3, 1200603)],
                    'The selected solo stage rows differ from the pinned stock catalog')
            assert_row(assets, 'SELECT live_stage_master_id FROM master.m_live_3d_asset WHERE id=?',
                       (ASSET,), (1000702,))
            assert_row(assets, 'SELECT scene_name,stage_model_asset_path FROM master.m_live_stage WHERE id=?',
                       (1000702,), ('bg0007_02_s1', 'Eo'))
            assets.execute('UPDATE master.m_live_member_mapping SET suit_master_id=? WHERE mapping_id=? AND member_master_id=?',
                           (SUIT, LIVE, MEMBER))
            assert_row(assets, 'SELECT member_master_id,suit_master_id FROM master.m_live_member_mapping WHERE mapping_id=?',
                       (LIVE,), (MEMBER, SUIT))
            pack = 'olvjah'
            if edited is not None:
                raw = bytearray(edited)
                crypt_section(raw, 12345, SECTIONS['wearer'][4], SECTIONS['wearer'][5])
                pack = sha(raw)[:6]
                for table in ('m_asset_pack', 'm_asset_package_mapping', 'member_model'):
                    assert_row(assets, f'SELECT count(*) FROM {table} WHERE pack_name=?', (pack,), (0,))
                assert_row(assets, 'SELECT count(*) FROM member_model WHERE pack_name=?', ('olvjah',), (1,))
                assert_row(assets, 'SELECT package_key,file_size,metapack_name,metapack_offset,category '
                                   'FROM m_asset_package_mapping WHERE pack_name=?',
                           ('olvjah',), (SUIT_PACKAGE, PACKS['olvjah'][1], None, 0, 3))
                assets.execute('INSERT INTO m_asset_pack(pack_name,auto_delete) '
                               'SELECT ?,auto_delete FROM m_asset_pack WHERE pack_name=?', (pack, 'olvjah'))
                assets.execute('UPDATE member_model SET pack_name=?,size=? WHERE asset_path=? AND pack_name=?',
                               (pack, len(raw), SUIT_PATH, 'olvjah'))
                assets.execute('UPDATE m_asset_package_mapping SET pack_name=?,file_size=? WHERE package_key=? AND pack_name=?',
                               (pack, len(raw), SUIT_PACKAGE, 'olvjah'))
                version, = assets.execute('SELECT version FROM m_asset_package WHERE package_key=?',
                                          (SUIT_PACKAGE,)).fetchone()
                new_version = hashlib.sha1((str(version) + sha(raw)).encode()).hexdigest()
                assets.execute('UPDATE m_asset_package SET version=? WHERE package_key=?', (new_version, SUIT_PACKAGE))
                assert_row(assets, 'SELECT package_key,file_size FROM m_asset_package_mapping WHERE pack_name=?',
                           (pack,), (SUIT_PACKAGE, len(raw)))
                payload = bytes(raw)
            else:
                payload = packs[pack]
            with (cache / pack).open('xb') as handle:
                handle.write(payload)
        assets.execute('DETACH DATABASE master')
    with sqlite3.connect(asset_db) as rebuilt:
        served_pack, offset, size, key1, key2 = rebuilt.execute(
            'SELECT pack_name,head,size,key1,key2 FROM member_model WHERE asset_path=?', (SUIT_PATH,)).fetchone()
        require(served_pack == pack, 'The committed asset row selected another pack')
        cached = (cache / served_pack).read_bytes()
        reopened = bytearray(cached[offset:offset + size])
        crypt_section(reopened, 12345, key1, key2)
        wanted = sha(edited) if edited is not None else SECTIONS['wearer'][-1]
        require(len(reopened) == size and sha(reopened) == wanted, 'The committed model cannot be read from its served pack')
    return {'pack': pack, 'packBytes': len(cached), 'packSha256': sha(cached),
            'unitySha256': wanted, 'reextractedUnitySha256': sha(reopened),
            'member': MEMBER, 'suit': SUIT, 'stockDefaultSuit': STOCK_DEFAULT_SUIT,
            'live': LIVE, 'asset': ASSET, 'displayOrder': display_order}


def assert_row(database, query, args, expected):
    require(database.execute(query, args).fetchall() == [expected], f'Pinned fixture database row differs: {query}')


def seed_native_decks(user_db):
    # Both native tabs and the account's worn outfit select the same owned Ai suit. The
    # live probe still records the deck actually resolved by the game client.
    columns = [f'{field}_{i}' for field in ('member_master_id', 'suit_master_id') for i in range(1, 13)]
    values = [str(MEMBER), *(['null'] * 11), str(SUIT), *(['null'] * 11)]
    with sqlite3.connect(user_db) as db:
        assert_row(db, 'SELECT user_id FROM u_status', (), (FIXTURE_USER,))
        assert_row(db, 'SELECT count(*) FROM u_suit WHERE user_id=? AND suit_master_id=?',
                   (FIXTURE_USER, SUIT), (1,))
        assert_row(db, 'SELECT count(*) FROM u_member WHERE user_id=? AND member_master_id=? '
                   'AND suit_master_id IN (?,?)', (FIXTURE_USER, MEMBER, STOCK_DEFAULT_SUIT, SUIT), (1,))
        db.execute('UPDATE u_member SET suit_master_id=? WHERE user_id=? AND member_master_id=? AND suit_master_id=?',
                   (SUIT, FIXTURE_USER, MEMBER, STOCK_DEFAULT_SUIT))
        assert_row(db, 'SELECT suit_master_id FROM u_member WHERE user_id=? AND member_master_id=?',
                   (FIXTURE_USER, MEMBER), (SUIT,))
        marks = ', '.join('?' for _ in range(len(columns) + 2))
        updates = ', '.join(f'{name}=excluded.{name}' for name in columns)
        for table in ('u_live_mv_deck', 'u_live_mv_deck_custom'):
            db.execute(f'INSERT INTO {table}(user_id,live_master_id,{",".join(columns)}) VALUES ({marks}) '
                       f'ON CONFLICT(user_id,live_master_id) DO UPDATE SET {updates}', (FIXTURE_USER, LIVE, *values))
            assert_row(db, f'SELECT member_master_id_1,suit_master_id_1 FROM {table} WHERE user_id=? AND live_master_id=?',
                       (FIXTURE_USER, LIVE), (str(MEMBER), str(SUIT)))


def prepare(server, receipt_file, variant, evidence):
    temp = Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
    workspace = Path(os.environ['GITHUB_WORKSPACE']).resolve(strict=True)
    require(os.environ.get('GITHUB_ACTIONS') == 'true', 'Only a disposable Actions runner may prepare this fixture')
    require(server.is_relative_to(workspace) and server != workspace
            and receipt_file.is_relative_to(temp) and evidence.is_relative_to(workspace), 'Unsafe fixture paths')
    receipt = json.loads(receipt_file.read_text())
    require(receipt.get('runtime_root') == str(server) and receipt.get('synthetic_accounts') == 1
            and receipt['server_fixture']['source_sha'] == SERVER_SHA, 'The isolated synthetic fixture receipt differs')
    config = server / 'config.json'
    require(not config.is_symlink() and sha(config.read_bytes()) == receipt['config_sha256'],
            'Synthetic fixture configuration differs')
    cache = Path(json.loads(config.read_text())['cdn_cache_dir']).resolve()
    require(cache.is_relative_to(temp) and cache.parent == receipt_file.parent, 'Unsafe synthetic CDN cache')
    cache.mkdir(mode=0o700, exist_ok=True)
    asset_db, master_db = (server / 'assets/db/gl' / name for name in ('asset_a_en.db', 'masterdata.db'))
    user_db = server / 'userdata.db'
    require(all(p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(server) for p in (asset_db, master_db, user_db)),
            'The isolated GL databases are unavailable')
    with tempfile.TemporaryDirectory(prefix='head-accessory-', dir=temp) as scratch:
        staged = Path(scratch)
        bundles, packs = fetch_sections(staged)
        edited, geometry = graft_ribbon(bundles, staged) if variant == 'graft' else (None, {})
        applied = configure_fixture(asset_db, master_db, cache, packs, edited)
    seed_native_decks(user_db)
    report = {'variant': variant, 'apkSha256': CLIENT_SHA, 'graft': geometry,
              'sourceBundleSha256': {label: section[-1] for label, section in SECTIONS.items()},
              'deckPositions': [[MEMBER, 1, SUIT]], **applied}
    evidence.write_text(json.dumps(report, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', type=Path, required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--variant', choices=('stock', 'graft'), required=True)
    args = parser.parse_args()
    prepare(args.server.resolve(strict=True), args.receipt.resolve(strict=True), args.variant, args.evidence.resolve())


if __name__ == '__main__':
    main()
