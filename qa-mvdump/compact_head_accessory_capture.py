"""Keep only the runtime observations needed to verify the isolated A/B."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

import rtdump_codec


def fields(value, *names):
    return {name: value[name] for name in names if name in value}


PROBE_STATUSES = {'sampled', 'matched-wearer-not-unique', 'head-missing', 'hair-missing'}
RELEVANT_CUTS = {'headAccessory', 'members', 'globals', 'cameraWork', 'clock'}
ERROR_CODES = (('MVDUMP_POLICY_NOT_ALLOWED', 'read-policy-blocked'), ('invalid head accessory probe', 'invalid-probe'),
               ('could not find', 'binding-missing'), ('not a function', 'method-missing'),
               ('access violation', 'runtime-read-failed'))


def safe_id(value):
    if isinstance(value, str) and re.fullmatch(r'[0-9]{1,9}', value):
        value = int(value)
    return value if type(value) is int and 0 < value < 1_000_000_000 else None


def probe_diagnostics(doc):
    header = doc['header']
    source, keys = header.get('source') or {}, header.get('keys') or {}
    sample_counts, identities, cuts, errors = Counter(), Counter(), Counter(), Counter()
    frame_count, playing_count = 0, 0
    stage_names, stage_assets = set(), set()
    for frame in doc['records']:
        if frame.get('kind') != 'frame':
            continue
        frame_count += 1
        scene = (frame.get('scene') or {}).get('name')
        clock = (frame.get('clock') or {}).get('directorTime')
        if scene not in ('LiveMv', 'LiveMvCore') or type(clock) not in (int, float) or clock <= 0:
            continue
        if not any(row.get('main') and (row.get('state') or {}).get('v') == 1 for row in frame.get('directors') or []):
            continue
        playing_count += 1
        probe = frame.get('headAccessory')
        if isinstance(probe, dict):
            status = probe.get('status')
            sample_counts[status if status in PROBE_STATUSES else 'other-status'] += 1
            stage = probe.get('nativeStage') or {}
            if safe_id(stage.get('asset')):
                stage_assets.add(stage['asset'])
            for path in probe.get('stageModels') or []:
                if not isinstance(path, str):
                    continue
                name = path.rsplit('/', 1)[-1]
                if re.fullmatch(r'bg[0-9]{4}_[0-9]{2}_mdl', name):
                    stage_names.add(name)
        else:
            sample_counts['probe-error' if 'headAccessory' in frame else 'probe-not-emitted'] += 1
        for row in frame.get('members') or []:
            if row.get('active') is True:
                identities[(safe_id(row.get('slot')), safe_id(row.get('memberId')), safe_id(row.get('suitId')))] += 1
        cuts.update(section for section in (frame.get('cost') or {}).get('truncatedSections') or [] if section in RELEVANT_CUTS)
        for item in frame.get('errors') or []:
            area = item.get('at')
            if area not in ('headAccessory', 'members', 'clock'):
                continue
            message = str(item.get('error') or '').lower()
            code = next((label for fragment, label in ERROR_CODES if fragment.lower() in message), 'unclassified-read')
            errors[(area, code)] += 1
    return {
        'live': safe_id(source.get('liveId')), 'deckLive': safe_id(source.get('deckLiveMasterId')),
        'nativeAsset': safe_id(source.get('live3dAssetId')), 'keysLive': safe_id(keys.get('song')),
        'keysMismatch': bool(keys.get('mismatch')), 'frameRecords': frame_count, 'playingFrames': playing_count,
        'sampleCounts': dict(sample_counts), 'cuts': dict(cuts), 'observedModels': sorted(stage_names)[:8],
        'observedStageAssets': sorted(stage_assets)[:8],
        'activeMembers': [{'slot': slot, 'member': member, 'suit': suit, 'frames': count}
                          for (slot, member, suit), count in identities.most_common(12)],
        'readErrors': [{'area': area, 'code': code, 'frames': count}
                       for (area, code), count in errors.most_common(12)],
    }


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
        if isinstance(probe.get('nativeStage'), dict):
            sample['nativeStage'] = fields(probe['nativeStage'], 'asset', 'scene')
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
    parser.add_argument('--diagnostics', type=Path)
    args = parser.parse_args()
    original = rtdump_codec.load(args.capture)
    if args.diagnostics:
        summary = json.dumps(probe_diagnostics(original), indent=2) + '\n'
        args.diagnostics.write_text(summary)
        print(summary, end='')
    captured = rtdump_codec.check(compact(original))
    data = rtdump_codec.encode_doc(captured)
    if len(data) > 128 * 1024:
        raise ValueError('The compact native capture is larger than its expected evidence budget')
    args.output.write_bytes(data)
    if args.screenshot:
        keep_screenshot(args.capture.parent, captured, args.screenshot)


if __name__ == '__main__':
    main()
