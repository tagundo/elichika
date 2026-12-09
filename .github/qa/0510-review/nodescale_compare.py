"""Decide node-scaling QA from the device's own LiveCoreMemberNodeScaling readback (no fitted constants).

Gates are exact float32 equalities between values the device reports:
  * held reads are stable (the two reads around the compositor capture are identical);
  * the Move entry is at its origin in the baseline and at its scaled value in the candidate (pair mode), or at
    its scaled value (single mode, a song without a MemberScale track);
  * every other NodeScaling entry and the authored camera are bit-identical between baseline and candidate;
  * the device-reported Move scaled value equals the suit bundle value pinned in the profile (when pinned).
Hips/Head geometry is reported as a diagnostic only.
"""

import argparse
import json
import math
from pathlib import Path
import struct


def f32(value):
    return struct.unpack('<f', struct.pack('<f', value))[0]


def vec32(values):
    return None if values is None else tuple(f32(v) for v in values)


def lerp32(a, b, t):
    """UnityEngine.Vector3.Lerp in float32: a + (b - a) * t, per component."""
    return tuple(f32(x + f32(f32(y - x) * f32(t))) for x, y in zip(a, b))


KIND = {'moveScaleValue': ('scale', 'localScale'), 'movePositionScaleValue': ('position', 'localPosition'),
        'moveRotationScaleValue': ('rotation', 'localRotation'), 'scaleValues': ('scale', 'localScale'),
        'positionValues': ('position', 'localPosition'), 'rotationValues': ('rotation', 'localRotation')}


def euler_quaternion(degrees):
    """UnityEngine.Quaternion.Euler (z, then x, then y), float64, as (x, y, z, w)."""
    hx, hy, hz = (math.radians(v) / 2 for v in degrees)
    qx = (math.sin(hx), 0.0, 0.0, math.cos(hx))
    qy = (0.0, math.sin(hy), 0.0, math.cos(hy))
    qz = (0.0, 0.0, math.sin(hz), math.cos(hz))

    def mul(a, b):
        ax, ay, az, aw = a
        bx, by, bz, bw = b
        return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)
    return mul(mul(qy, qx), qz)


def angle_degrees(q1, q2):
    dot = abs(sum(a * b for a, b in zip(q1, q2)))
    return math.degrees(2 * math.acos(min(1.0, dot)))


def classify(kind, entry):
    now = (entry.get('now') or {}).get(KIND[kind][1])
    origin, scaled = vec32(entry.get('origin')), vec32(entry.get('scaled'))
    if now is None or origin is None or scaled is None:
        return {'state': 'unread'}
    if KIND[kind][0] == 'rotation':
        q = tuple(now)
        to_origin, to_scaled = angle_degrees(q, euler_quaternion(origin)), angle_degrees(q, euler_quaternion(scaled))
        return {'state': 'rotation', 'degreesToOrigin': to_origin, 'degreesToScaled': to_scaled, 'now': list(now)}
    value = vec32(now)
    if value == origin and value == scaled:
        state = 'origin=scaled'
    elif value == origin:
        state = 'origin'
    elif value == scaled or value == lerp32(origin, scaled, 1.0):
        state = 'scaled'
    else:
        state = 'other'
    return {'state': state, 'now': list(value), 'origin': list(origin), 'scaled': list(scaled)}


def entries(component):
    seen = {}
    for kind in KIND:
        rows = component.get(kind)
        for index, entry in enumerate(rows if isinstance(rows, list) else [rows]):
            if not entry or entry.get('node') is None:
                continue
            key = (KIND[kind][0], entry['node'])
            seen.setdefault(key, (kind, index, entry))
    return seen


def member_view(read):
    out = {}
    for row in read:
        components = [c for c in row.get('components', []) if c.get('active')]
        out[row['slot']] = {'identity': [row['slot'], row['memberId'], row['suitId']], 'components': len(components),
                            'entries': entries(components[0]) if len(components) == 1 else {},
                            'component': components[0] if len(components) == 1 else None,
                            'pivots': row.get('pivots', {})}
    return out


def compare(report, profile):
    issues, cues, roster = [], {}, [list(r) for r in profile['roster']]
    tags = ['baseline', 'candidate'] if profile['mode'] == 'pair' else ['baseline']
    pinned = {int(k): v for k, v in profile.get('bundleMoveScale', {}).items()}
    for tag in tags:
        if set(report['samples'].get(tag, {})) != {f'{t:.3f}' for t in profile['heldSeconds']}:
            issues.append(f'{tag}: missing held cues')
    for name in sorted(report['samples'].get('baseline', {})):
        cue = cues[name] = {}
        views = {}
        for tag in tags:
            sample = report['samples'].get(tag, {}).get(name)
            if not sample:
                continue
            first, second = sample['nodeScale']
            if first != second or sample['camera'][0] != sample['camera'][1]:
                issues.append(f'{tag} {name}: the held read changed across the capture')
            view = views[tag] = member_view(first)
            if sorted(v['identity'] for v in view.values()) != sorted(roster):
                issues.append(f'{tag} {name}: roster {sorted(v["identity"] for v in view.values())} differs')
            rows = cue[tag] = {}
            for slot, member in view.items():
                if member['components'] != 1:
                    issues.append(f'{tag} {name} slot {slot}: {member["components"]} active NodeScaling components')
                    continue
                states = {f'{kind}:{node}': classify(raw_kind, entry)
                          for (kind, node), (raw_kind, _, entry) in member['entries'].items()}
                comp = member['component']
                move = states.get('scale:Move')
                rows[slot] = {'identity': member['identity'], 'heightScale': comp.get('heightScale'), 'states': states,
                              'moveLossyScale': (comp.get('move') or {}).get('lossyScale'),
                              'hipsPositionLocal': (comp.get('hipsPosition') or {}).get('localPosition'),
                              'hipsWorld': (member['pivots'].get('Hips') or {}).get('position'),
                              'headWorld': (member['pivots'].get('Head') or {}).get('position'),
                              'moveWorld': (comp.get('move') or {}).get('position')}
                suit = member['identity'][2]
                if move and suit in pinned and vec32(move['scaled'])[0] != f32(pinned[suit]['value']):
                    issues.append(f'{tag} {name} suit {suit}: device Move scaled {move["scaled"]} != bundle {pinned[suit]}')
                want = {'baseline': profile['expectBaselineMove'], 'candidate': 'scaled'}[tag]
                if move is None:
                    if suit in pinned:
                        issues.append(f'{tag} {name} slot {slot}: no Move entry')
                elif move['state'] not in (want, 'origin=scaled'):
                    issues.append(f'{tag} {name} slot {slot}: Move is {move["state"]}, expected {want}')
        if 'candidate' in views and 'baseline' in views:
            base, cand = cue['baseline'], cue['candidate']
            for slot in base:
                if slot not in cand:
                    continue
                for key, state in base[slot]['states'].items():
                    if key == 'scale:Move':
                        continue
                    if cand[slot]['states'].get(key) != state:
                        issues.append(f'{name} slot {slot}: {key} changed between baseline and candidate')
                b, c = base[slot], cand[slot]
                move = c['states'].get('scale:Move')
                if move and b['hipsPositionLocal'] and c['hipsPositionLocal']:
                    s = move['scaled'][0]
                    if f32(b['hipsPositionLocal'][1]) != f32(c['hipsPositionLocal'][1]):
                        issues.append(f'{name} slot {slot}: Hips_Position local Y changed')
                    c['diagnostic'] = {
                        'hipsPositionXZTimesMoveMinusBaselineM': max(abs(c['hipsPositionLocal'][i] * s - b['hipsPositionLocal'][i])
                                                                    for i in (0, 2)),
                        'hipsWorldXZShiftM': (max(abs(c['hipsWorld'][i] - b['hipsWorld'][i]) for i in (0, 2))
                                              if b['hipsWorld'] and c['hipsWorld'] else None),
                        'hipsAboveMoveRatio': ((c['hipsWorld'][1] - c['moveWorld'][1]) / (b['hipsWorld'][1] - b['moveWorld'][1])
                                               if b['hipsWorld'] and c['hipsWorld'] and b['moveWorld'] and c['moveWorld']
                                               and b['hipsWorld'][1] != b['moveWorld'][1] else None),
                        'moveScaled': s}
            sb = report['samples']['baseline'][name]['camera'][0]
            sc = report['samples']['candidate'][name]['camera'][0]
            if {k: sb[k] for k in ('projection', 'worldToCamera')} != {k: sc[k] for k in ('projection', 'worldToCamera')}:
                issues.append(f'{name}: the authored camera differs between baseline and candidate')
    return {'pass': not issues, 'issues': issues, 'cues': cues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--profiles', required=True, type=Path)
    parser.add_argument('--song', required=True)
    args = parser.parse_args()
    result = compare(json.loads(args.report.read_text()), json.loads(args.profiles.read_text())['songs'][args.song])
    print(json.dumps(result, indent=1, default=str))
    raise SystemExit(0 if result['pass'] else 1)


if __name__ == '__main__':
    main()
