"""Keep only the runtime observations needed to verify the isolated A/B."""
import argparse
import hashlib
import json
from pathlib import Path

import rtdump_codec


def fields(value, *names):
    return {name: value[name] for name in names if name in value}


def compact(doc):
    header = doc['header']
    samples = []
    for frame in doc['records']:
        probe = frame.get('headAccessory') or {}
        if frame.get('kind') != 'frame' or probe.get('status') != 'sampled':
            continue
        sample = fields(probe, 'status', 'memberId', 'suitId', 'memberPath', 'memberRoot', 'rendererPath',
                        'enabled', 'visible', 'vertexCount', 'submeshCount', 'firstSubmeshIndexCount',
                        'materialCount', 'ribbonPresent', 'ribbonWeightedVertices', 'headRotation',
                        'ribbonRotation', 'ribbonLocalRotation', 'stageModels')
        sample['bonePalette'] = fields(probe.get('bonePalette') or {}, 'count', 'ribbonCount')
        sample['face'] = fields(probe.get('face') or {}, 'path', 'enabled', 'visible', 'blendShapes')
        samples.append({
            **fields(frame, 'id', 'kind'),
            'headAccessory': sample,
            'scene': fields(frame.get('scene') or {}, 'name'),
            'clock': fields(frame['clock'], 'directorTime'),
            'directors': [{**fields(director, 'main'), 'state': fields(director.get('state') or {}, 'v')}
                          for director in frame.get('directors') or []],
            'members': [fields(member, 'active', 'memberId', 'suitId', 'path') for member in frame.get('members') or []
                        if member.get('memberId') == probe.get('memberId')],
        })
    if len(samples) < 3:
        raise ValueError('The real native capture has fewer than three sampled accessory frames')
    return {
        **fields(doc, 'schema', 'side'),
        'header': {
            **fields(header, 'createdAt', 'conventions'),
            'producer': fields(header['producer'], 'name', 'samplerVersion', 'agentBundleSha256',
                               'elichikaCommit', 'toolkitRef', 'runUrl'),
            'source': fields(header['source'], 'region', 'platform', 'liveId', 'deckLiveMasterId'),
            'client': fields(header['client'], 'package', 'apkSha256', 'libunityBuildId'),
            'quality': {'values': fields((header.get('quality') or {}).get('values') or {}, 'Quality')},
        },
        'records': samples,
        'trailer': {},
    }


def keep_screenshot(evidence, captured, output):
    metadata = evidence / 'mv-runtime-shots.json'
    png = evidence / 'rtshots/shot-001.png'
    if not metadata.is_file() or not png.is_file():
        return
    shots = json.loads(metadata.read_text())
    if len(shots) != 1 or shots[0].get('file') != 'rtshots/shot-001.png':
        return
    playing = {frame['id'] for frame in captured['records']
               if frame['scene'].get('name') in ('LiveMv', 'LiveMvCore')
               and frame['clock'].get('directorTime', 0) and frame['clock']['directorTime'] > 0
               and frame['headAccessory'].get('visible') is True
               and any(row.get('main') and row['state'].get('v') == 1 for row in frame['directors'])}
    if not all(shots[0].get(edge, {}).get('id') in playing for edge in ('before', 'after')):
        return
    data = png.read_bytes()
    if data.startswith(b'\x89PNG') and hashlib.sha256(data).hexdigest() == shots[0].get('sha256'):
        output.write_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--screenshot', type=Path)
    args = parser.parse_args()
    captured = rtdump_codec.check(compact(rtdump_codec.load(args.capture)))
    data = rtdump_codec.encode_doc(captured)
    if len(data) > 128 * 1024:
        raise ValueError('The compact native capture is larger than its expected evidence budget')
    args.output.write_bytes(data)
    if args.screenshot:
        keep_screenshot(args.capture.parent, captured, args.screenshot)


if __name__ == '__main__':
    main()
