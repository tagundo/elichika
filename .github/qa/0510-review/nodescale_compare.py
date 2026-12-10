"""Decide node-scaling QA from the device's own LiveCoreMemberNodeScaling readback (no fitted constants).

Gates are exact float32 equalities between values the device reports:
  * held reads are stable (the two reads around the compositor capture are identical);
  * the Move entry is at its origin in the baseline and at its scaled value in the candidate (pair mode), or at
    its scaled value (single mode, a song without a MemberScale track);
  * every other NodeScaling entry and the authored camera are bit-identical between baseline and candidate;
  * the device-reported Move scaled value equals the suit bundle value pinned in the profile (when pinned).
Hips/Head geometry is reported as a diagnostic only.

Edited profiles (compare_edited) read the stock lineup and the installed edited costumes in one process:
  E1 every held and sweep read is identical across its capture (or its second read);
  E2 the baseline roster is the stock roster, the edited roster is the installed new suits (not the stock ones), the
     worker's own cast line agrees, and every installed pack decrypted to the pinned edited bundle;
  E3 in every edited held and sweep read, each edited node has scaledValue == the requested float32, originValue
     (1, 1, 1) and its Transform at the scaled value. A missing entry or a stock value fails;
  E4 every other NodeScaling entry keeps its stock origin/scaled values and heightScale is unchanged;
  E5 every read is at its requested director time (the 6 ms hold).
With rootTravelCheck (profiles whose member has a stock Move entry):
  E6 every edited Move value differs from the profile's old divisor (oldMoveDivisor); at every held cue each edited
     performer's Move Transform (Reference/Move) has the same world position and localPosition as the stock lineup,
     and its Hips_Position the same localPosition (root travel is on Move and does not depend on any suit value);
     Hips_Position X/Z stay at one value through every edited held and sweep read (held at rest).
With predecessorPackage (upgrade profiles):
  E7 nodescale_upgrade.check passes on the report's saved-costume rows (recomputed here, not trusted).
"""

import argparse
import importlib.util
import json
import math
from pathlib import Path
import struct

TRAVEL_METRES = 1e-6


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


ONE = (1.0, 1.0, 1.0)


def _distance(a, b):
    return math.dist(a, b) if a and b else None


def _move(found):
    scaled = vec32(found[2].get('scaled')) if found else None
    return scaled[0] if scaled else 1.0


def compare_edited(report, profile):
    issues, cues, diagnostics = [], {}, {}
    stock = sorted(list(r) for r in profile['roster'])
    costumes = {c['position']: c for c in profile['costumes']}
    receipt = report.get('costumes') or {}
    installed = {row.get('position'): row for row in receipt.get('installed') or []}
    if receipt.get('archiveSha256') != profile['suitsArchive']['sha256']:
        issues.append('E2: the report is not for the pinned edited-suit archive')
    edited_roster = []
    for position, costume in sorted(costumes.items()):
        row = installed.get(position) or {}
        suit = row.get('suitId')
        if type(suit) is not int or suit <= 0 or suit in {s for _, _, s in stock}:
            issues.append(f'E2 position {position}: installed suit {suit} is not a new suit')
        if row.get('memberId') != costume['memberId'] or row.get('stockSuitId') != costume['stockSuitId']:
            issues.append(f'E2 position {position}: installed member {row.get("memberId")} differs from the profile')
        if row.get('decryptedSha256') != costume['costumeFile']['sha256'] or row.get('modZipSha256') != costume['modZip']['sha256']:
            issues.append(f'E2 position {position}: the installed pack is not the pinned edited bundle')
        edited_roster.append([position, costume['memberId'], suit])
    if len({row[2] for row in edited_roster}) != len(edited_roster):
        issues.append('E2: the edited positions do not have distinct installed suits')
    witness = receipt.get('witness') or {}
    for tag, roster in (('baseline', stock), ('edited', edited_roster)):
        seen = witness.get(tag) or {}
        if seen.get('members') != sorted([member, suit] for _, member, suit in roster):
            issues.append(f'E2 {tag}: the Original worker cast {seen.get("members")} differs from {roster}')
    if (witness.get('baseline') or {}).get('deck') != (witness.get('edited') or {}).get('deck'):
        issues.append('E2: the Original deck type changed between lineups')

    held = {f'{t:.3f}' for t in profile['heldSeconds']}
    expected = {'baseline': held, 'edited': held, 'sweep': {f'{t:.3f}' for t in profile.get('sweepSeconds', [])}}
    rosters = {'baseline': stock, 'edited': edited_roster, 'sweep': edited_roster}
    samples = report.get('samples') or {}
    if set(samples) - set(expected):
        issues.append(f'unexpected sample sets {sorted(set(samples) - set(expected))}')
    views = {}
    for tag, want in expected.items():
        have = set(samples.get(tag) or {})
        if have != want:
            issues.append(f'{tag}: cues missing {sorted(want - have)} or unexpected {sorted(have - want)}')
        for name in sorted(have & want):
            sample = samples[tag][name]
            reads, cameras, clocks = sample.get('nodeScale') or [], sample.get('camera') or [], sample.get('clock') or []
            if len(reads) != 2 or reads[0] != reads[1] or len(cameras) != 2 or cameras[0] != cameras[1]:
                issues.append(f'E1 {tag} {name}: the held read changed across the capture')
            if len(clocks) != 2 or any(not isinstance(c.get('directorTime'), (int, float)) or isinstance(c.get('directorTime'), bool)
                                       or abs(c['directorTime'] - float(name)) > .006 for c in clocks):
                issues.append(f'E5 {tag} {name}: the director is not at the requested time')
            if not reads:
                continue
            view = views[(tag, name)] = member_view(reads[0])
            identities = sorted(v['identity'] for v in view.values())
            if identities != sorted(rosters[tag]):
                issues.append(f'E2 {tag} {name}: roster {identities} differs from {sorted(rosters[tag])}')
            for slot, member in view.items():
                if member['components'] != 1:
                    issues.append(f'{tag} {name} slot {slot}: {member["components"]} active NodeScaling components')

    first_base = next((views[('baseline', n)] for n in sorted(held) if ('baseline', n) in views), {})
    for position, costume in sorted(costumes.items()):
        base = first_base.get(position)
        for node, requested in costume['nodeScale'].items():
            found = base['entries'].get(('scale', node)) if base else None
            if found and vec32(found[2].get('scaled')) == vec32(requested):
                issues.append(f'profile position {position} {node}: the requested value equals the stock value, so the '
                              'test cannot tell them apart')

    for (tag, name), view in sorted(views.items()):
        if tag == 'baseline':
            continue
        cue = cues.setdefault(tag, {}).setdefault(name, {})
        stock_view = views.get(('baseline', name)) or first_base
        for position, costume in sorted(costumes.items()):
            member = view.get(position)
            if not member or member['components'] != 1:
                issues.append(f'E3 {tag} {name} position {position}: no single NodeScaling component')
                continue
            stock_member = stock_view.get(position)
            states = cue[position] = {}
            for node, requested in costume['nodeScale'].items():
                want = vec32(requested)
                found = member['entries'].get(('scale', node))
                stock_entry = stock_member['entries'].get(('scale', node)) if stock_member and stock_member['components'] == 1 else None
                stock_scaled = vec32(stock_entry[2].get('scaled')) if stock_entry else None
                if not found:
                    issues.append(f'E3 {tag} {name} position {position} {node}: no entry on the device'
                                  + (' (the stock costume shows)' if stock_entry is None else ''))
                    continue
                raw_kind, _, entry = found
                state = classify(raw_kind, entry)
                scaled, origin = vec32(entry.get('scaled')), vec32(entry.get('origin'))
                states[node] = {**state, 'requested': list(want)}
                if scaled != want:
                    issues.append(f'E3 {tag} {name} position {position} {node}: scaled {scaled} != requested {want}'
                                  + (' (the stock value shows)' if scaled == stock_scaled else ''))
                if origin != ONE:
                    issues.append(f'E3 {tag} {name} position {position} {node}: origin {origin} is not (1, 1, 1)')
                if state['state'] != 'scaled':
                    issues.append(f'E3 {tag} {name} position {position} {node}: the Transform is {state["state"]}'
                                  f' {state.get("now")}, not the scaled value')

    for name in sorted(held):
        base, edit = views.get(('baseline', name)), views.get(('edited', name))
        if not base or not edit:
            continue
        rows = diagnostics[name] = {}
        for position, stock_member in sorted(base.items()):
            member = edit.get(position)
            if not member or member['components'] != 1 or stock_member['components'] != 1:
                continue
            edited_keys = {('scale', node) for node in costumes.get(position, {}).get('nodeScale', {})}
            before = {k: v for k, v in stock_member['entries'].items() if k not in edited_keys}
            after = {k: v for k, v in member['entries'].items() if k not in edited_keys}
            if set(before) != set(after):
                issues.append(f'E4 {name} position {position}: non-edited entries {sorted(set(before) ^ set(after))} changed')
            for key in sorted(set(before) & set(after)):
                b, a = before[key][2], after[key][2]
                if (vec32(b.get('origin')), vec32(b.get('scaled'))) != (vec32(a.get('origin')), vec32(a.get('scaled'))):
                    issues.append(f'E4 {name} position {position}: {key[0]}:{key[1]} origin/scaled changed')
            hb, he = stock_member['component'].get('heightScale'), member['component'].get('heightScale')
            pinned = costumes.get(position, {}).get('heightScale')
            if not isinstance(hb, (int, float)) or not isinstance(he, (int, float)) or f32(hb) != f32(he) \
                    or (pinned is not None and f32(he) != f32(pinned)):
                issues.append(f'E4 {name} position {position}: heightScale {hb} -> {he} (profile {pinned})')
            move_before = stock_member['entries'].get(('scale', 'Move'))
            move_after = member['entries'].get(('scale', 'Move'))
            factor = _move(move_after) / _move(move_before)
            spans = [_distance((m['pivots'].get('Head') or {}).get('position'), (m['pivots'].get('Hips') or {}).get('position'))
                     for m in (stock_member, member)]
            rows[position] = {
                'expectedHeadHipsFactor': factor,
                'headHipsMetres': spans,
                'headHipsFactor': spans[1] / spans[0] if spans[0] and spans[1] else None,
                'headLossyScale': [(m['pivots'].get('Head') or {}).get('lossyScale') for m in (stock_member, member)],
                'moveScaleValuePresent': [m['component'].get('moveScaleValue') is not None for m in (stock_member, member)],
                'cameraSame': (samples['baseline'][name].get('camera') or [None])[0]
                              == (samples['edited'][name].get('camera') or [None])[0],
                'frames': [(samples[tag][name].get('frame') or {}).get('name') for tag in ('baseline', 'edited')]}
    travel = {}
    if profile.get('rootTravelCheck'):
        travel = root_travel(profile, costumes, held, views, issues)
    upgrade = None
    if profile.get('predecessorPackage'):
        upgrade = _upgrade_module().check(report.get('upgrade') or {}, profile)
        issues += [f'E7 {issue}' for issue in upgrade['issues']]
    return {'pass': not issues, 'issues': issues, 'cues': cues, 'diagnostics': diagnostics,
            'editedRoster': edited_roster, 'rootTravel': travel, 'upgrade': upgrade}


def _upgrade_module():
    """nodescale_upgrade from this file's own folder (python -I does not put the script folder on sys.path)."""
    spec = importlib.util.spec_from_file_location('nodescale_upgrade_check', Path(__file__).with_name('nodescale_upgrade.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _gap(a, b, axes=(0, 1, 2)):
    return max(abs(a[i] - b[i]) for i in axes)


def root_travel(profile, costumes, held, views, issues):
    """E6: root travel on Reference/Move is the same for the stock and the edited suit; Hips_Position X/Z at rest."""
    divisor, out = profile.get('oldMoveDivisor'), {'cues': {}, 'hipsXZ': {}}
    for position, costume in sorted(costumes.items()):
        move = costume['nodeScale'].get('Move')
        if not move or divisor is None or all(f32(v) == f32(divisor) for v in move):
            issues.append(f'E6 position {position}: edited Move {move} does not differ from the old divisor {divisor}')
    for name in sorted(held):
        base, edit = views.get(('baseline', name)), views.get(('edited', name))
        if not base or not edit:
            issues.append(f'E6 {name}: no baseline and edited read to compare')
            continue
        for position in sorted(costumes):
            b = (base.get(position) or {}).get('component') or {}
            e = (edit.get(position) or {}).get('component') or {}
            bm, em, bh, eh = b.get('move'), e.get('move'), b.get('hipsPosition'), e.get('hipsPosition')
            if not all(isinstance(t, dict) and t.get('position') and t.get('localPosition') for t in (bm, em))\
                    or not all(isinstance(t, dict) and t.get('localPosition') for t in (bh, eh)):
                issues.append(f'E6 {name} position {position}: the Move or Hips_Position Transform was not read')
                continue
            row = out['cues'].setdefault(name, {})[position] = {
                'moveWorld': [bm['position'], em['position']], 'moveLocal': [bm['localPosition'], em['localPosition']],
                'moveLossyScale': [bm.get('lossyScale'), em.get('lossyScale')],
                'hipsPositionLocal': [bh['localPosition'], eh['localPosition']],
                'moveWorldGapM': _gap(bm['position'], em['position']),
                'moveLocalGapM': _gap(bm['localPosition'], em['localPosition']),
                'hipsLocalGapM': _gap(bh['localPosition'], eh['localPosition'])}
            if row['moveWorldGapM'] > TRAVEL_METRES or row['moveLocalGapM'] > TRAVEL_METRES:
                issues.append(f'E6 {name} position {position}: Move travel {bm["position"]} -> {em["position"]} '
                              'changed with the suit')
            if row['hipsLocalGapM'] > TRAVEL_METRES:
                issues.append(f'E6 {name} position {position}: Hips_Position {bh["localPosition"]} -> '
                              f'{eh["localPosition"]} changed with the suit')
    for position in sorted(costumes):
        seen = []
        for (tag, name), view in sorted(views.items()):
            if tag == 'baseline':
                continue
            hips = (((view.get(position) or {}).get('component') or {}).get('hipsPosition') or {}).get('localPosition')
            if hips:
                seen.append((tag, name, hips[0], hips[2]))
        if not seen:
            issues.append(f'E6 position {position}: no edited Hips_Position read')
            continue
        spread = max(max(v[i] for v in seen) - min(v[i] for v in seen) for i in (2, 3))
        out['hipsXZ'][position] = {'reads': len(seen), 'x': sorted({v[2] for v in seen}), 'z': sorted({v[3] for v in seen}),
                                   'spreadM': spread}
        if spread > TRAVEL_METRES:
            issues.append(f'E6 position {position}: Hips_Position X/Z moved by {spread} m across the edited reads')
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--profiles', required=True, type=Path)
    parser.add_argument('--song', required=True)
    args = parser.parse_args()
    profile = json.loads(args.profiles.read_text())['songs'][args.song]
    report = json.loads(args.report.read_text())
    result = compare_edited(report, profile) if profile['mode'] == 'edited' else compare(report, profile)
    print(json.dumps(result, indent=1, default=str))
    raise SystemExit(0 if result['pass'] else 1)


if __name__ == '__main__':
    main()
