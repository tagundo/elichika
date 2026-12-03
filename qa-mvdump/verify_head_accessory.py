"""Verify a stock/graft A/B using the native game's read-only MV captures."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re

import rtdump_codec


class EvidenceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def quaternion(value):
    require(isinstance(value, list) and len(value) == 4 and all(number(x) for x in value),
            'A playing frame has no valid native quaternion.')
    length = math.hypot(*value)
    require(abs(length - 1) <= 0.001, 'A native rotation is not normalized.')
    return tuple(value / length for value in value)


def relative_rotation(head, bone):
    x, y, z, w = quaternion(head)
    a, b, c, d = quaternion(bone)
    return (w*a - x*d - y*c + z*b, w*b + x*c - y*d - z*a,
            w*c - x*b + y*a - z*d, w*d + x*a + y*b + z*c)


def angle_between(a, b):
    dot = abs(sum(left * right for left, right in zip(a, b)))
    return math.degrees(2 * math.acos(min(dot, 1.0)))


def inspect(doc, label, args):
    rtdump_codec.check(doc)
    header = doc['header']
    source, client = header.get('source') or {}, header.get('client') or {}
    require(doc['side'] == 'game' and source.get('region') == 'gl' and source.get('platform') == 'android',
            f'{label}: expected a real Android GL game dump.')
    require(str(source.get('liveId')) == str(args.live), f'{label}: expected the selected live {args.live}.')
    require(client.get('package') == 'com.klab.lovelive.allstars.global' and client.get('apkSha256') == args.apk_sha256,
            f'{label}: APK is outside the pinned Android GL build.')
    if source.get('deckLiveMasterId') is not None:
        require(str(source['deckLiveMasterId']) == str(args.live), f'{label}: the native deck is for a different live.')
    if args.quality is not None:
        quality = ((header.get('quality') or {}).get('values') or {}).get('Quality')
        if isinstance(quality, dict):
            quality = quality.get('v')
        require(type(quality) is int and quality == args.quality,
                f'{label}: native live quality {args.quality} is not verified.')
    samples = []
    for record in doc['records']:
        if record.get('kind') != 'frame' or (record.get('scene') or {}).get('name') not in ('LiveMv', 'LiveMvCore'):
            continue
        if not any(director.get('main') and (director.get('state') or {}).get('v') == 1
                   for director in record.get('directors') or []):
            continue
        seconds = (record.get('clock') or {}).get('directorTime')
        sample = record.get('headAccessory') or {}
        if not number(seconds) or seconds <= 0 or sample.get('status') != 'sampled':
            continue
        matches = [member for member in record.get('members') or [] if member.get('active') is True and
                   member.get('memberId') == args.member and member.get('suitId') == args.suit]
        require(len(matches) == 1 and sample.get('memberId') == args.member and sample.get('suitId') == args.suit
                and matches[0].get('path') == sample.get('memberPath'),
                f'{label}: the probe is outside the active wearer and suit.')
        root, member_path, renderer_path = sample.get('memberRoot'), sample.get('memberPath'), sample.get('rendererPath')
        require(all(isinstance(path, str) and path.startswith('/') for path in (root, member_path, renderer_path)) and
                (member_path == root or member_path.startswith(root + '/')) and renderer_path.startswith(root + '/'),
                f'{label}: the native Hair renderer is outside the selected performer.')
        samples.append((seconds, sample))
    require(len({seconds for seconds, _ in samples}) >= 3, f'{label}: fewer than three playing native frames sampled.')
    visible = sum(row.get('enabled') is True and row.get('visible') is True for _, row in samples)
    require(visible > 0, f'{label}: the native Hair renderer was never enabled and visible.')
    geometry, facial_geometry, stages, stage_assets = set(), set(), set(), set()
    faces_visible = 0
    for _, row in samples:
        palette = row.get('bonePalette') or {}
        shape = (row.get('vertexCount'), row.get('submeshCount'), row.get('firstSubmeshIndexCount'),
                 row.get('materialCount'), palette.get('count'), palette.get('ribbonCount'))
        require(all(type(x) is int for x in shape) and shape[0] > 0 and shape[1] == shape[3] == 1 and
                shape[2] > 0 and shape[2] % 3 == 0 and 0 < shape[4] <= 256,
                f'{label}: native renderer, mesh, material or bone-palette values are incomplete or invalid.')
        geometry.add(shape)
        face = row.get('face') or {}
        face_path, blend_shapes = face.get('path'), face.get('blendShapes')
        if isinstance(face_path, str) and face_path.startswith(row['memberRoot'] + '/') and type(blend_shapes) is int and blend_shapes > 0:
            facial_geometry.add((face_path, blend_shapes))
            if face.get('enabled') is True and face.get('visible') is True:
                faces_visible += 1
        stages.update(path for path in (row.get('stageModels') or []) if isinstance(path, str))
        native_stage = row.get('nativeStage') or {}
        asset, scene = native_stage.get('asset'), native_stage.get('scene')
        if type(asset) is int and isinstance(scene, str):
            stage_assets.add((asset, scene))
    require(len(geometry) == 1, f'{label}: Hair geometry or palette changed between native samples.')
    require(len(facial_geometry) == 1 and faces_visible > 0, f'{label}: the original face was never seen active with facial blend shapes.')
    if args.stage_model:
        require(any(path.rsplit('/', 1)[-1] == args.stage_model for path in stages),
                f'{label}: the expected stage model {args.stage_model} was never active.')
    names = ('vertexCount', 'submeshCount', 'firstSubmeshIndexCount', 'materialCount', 'boneCount', 'ribbonBoneCount')
    face_path, blend_shapes = next(iter(facial_geometry))
    return {'drawnSamples': visible, 'samples': len(samples), 'native': dict(zip(names, next(iter(geometry)))),
            'face': {'path': face_path, 'blendShapes': blend_shapes, 'drawnSamples': faces_visible},
            'stageModels': sorted(stages),
            'stageAssets': [{'asset': asset, 'scene': scene} for asset, scene in sorted(stage_assets)]}, samples


def verify(stock, graft, args):
    stock_info, stock_samples = inspect(stock, 'stock', args)
    graft_info, graft_samples = inspect(graft, 'graft', args)
    require(stock_info['face']['path'] == graft_info['face']['path'] and
            stock_info['face']['blendShapes'] == graft_info['face']['blendShapes'],
            'The original face renderer or its blend shape count changed between stock and graft.')
    stage_equivalence = 'unverified'
    for evidence in ('stageAssets', 'stageModels'):
        stock_stage, graft_stage = stock_info[evidence], graft_info[evidence]
        if stock_stage and graft_stage:
            require(stock_stage == graft_stage, 'The native stage differs between stock and graft.')
            stage_equivalence = 'verified'
    a, b = stock_info['native'], graft_info['native']
    index_delta = b['firstSubmeshIndexCount'] - a['firstSubmeshIndexCount']
    vertex_delta = b['vertexCount'] - a['vertexCount']
    require(index_delta == 3 * args.triangles, 'Native Hair first-submesh triangle delta differs from the graft.')
    require(vertex_delta == args.vertices, 'Native Hair vertex delta differs from the graft.')
    require(a['ribbonBoneCount'] == 0 and all(row.get('ribbonPresent') is False for _, row in stock_samples),
            'Stock Hair already contains the test Ribbon transform or bone.')
    require(b['ribbonBoneCount'] == 1 and b['boneCount'] > a['boneCount'] and
            all(row.get('ribbonPresent') is True for _, row in graft_samples),
            'Grafted Hair does not reference the unique Ribbon transform in its native bone palette.')
    weights = {row['ribbonWeightedVertices'] for _, row in graft_samples if row.get('ribbonWeightedVertices') is not None}
    require(not weights or weights == {args.vertices}, 'Native Hair’s positively weighted Ribbon vertex count differs from the graft.')
    graft_samples.sort(key=lambda item: item[0])
    baseline_time, first = graft_samples[0]
    first_head_relative = relative_rotation(first['headRotation'], first['ribbonRotation'])
    first_local = quaternion(first['ribbonLocalRotation'])
    max_relative, max_local = 0., 0.
    for seconds, row in graft_samples:
        if seconds <= baseline_time:
            continue
        max_relative = max(max_relative, angle_between(first_head_relative, relative_rotation(row['headRotation'], row['ribbonRotation'])))
        max_local = max(max_local, angle_between(first_local, quaternion(row['ribbonLocalRotation'])))
    require(max_relative >= 0.25 and max_local >= 0.25,
            'The Ribbon’s native joint did not measurably rotate relative to the Head during playback.')
    return {'status': 'PASS', 'liveId': args.live, 'memberId': args.member, 'suitId': args.suit,
            'apkSha256': args.apk_sha256, 'stock': stock_info, 'graft': graft_info,
            'nativeTrianglesAdded': index_delta // 3, 'nativeVerticesAdded': vertex_delta, 'stageEquivalence': stage_equivalence,
            'nativeRibbonWeightedVertices': next(iter(weights), None),
            'headRelativeRotationDegrees': max_relative, 'ribbonLocalRotationDegrees': max_local}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--stock', required=True, type=Path)
    cli.add_argument('--graft', required=True, type=Path)
    cli.add_argument('--live', required=True, type=int)
    cli.add_argument('--apk-sha256', required=True)
    cli.add_argument('--member', type=int, default=205)
    cli.add_argument('--suit', type=int, default=402052007)
    cli.add_argument('--triangles', type=int, default=84)
    cli.add_argument('--vertices', type=int, default=78)
    cli.add_argument('--quality', type=int)
    cli.add_argument('--stage-model', help='require this active prefab name on both sides')
    cli.add_argument('--output', type=Path)
    args = cli.parse_args()
    if not re.fullmatch('[0-9a-f]{64}', args.apk_sha256):
        cli.error('the APK SHA-256 is not a lowercase digest')
    try:
        result = verify(rtdump_codec.load(args.stock), rtdump_codec.load(args.graft), args)
        result['inputDigests'] = {label: sha256(file.read_bytes()).hexdigest() for label, file in
                                  (('stock', args.stock), ('graft', args.graft))}
    except (OSError, KeyError, TypeError, ValueError) as error:
        result = {'status': 'UNVERIFIED', 'error': str(error)}
    data = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.write_text(data)
    print(data, end='')
    return 0 if result['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
