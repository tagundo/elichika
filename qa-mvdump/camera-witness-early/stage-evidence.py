"""Publish only a checked Camera1 projection and compact hosted status."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess

from camera_early_host import load_case

HERE = Path(__file__).resolve().parent
MAX_ITEMS = 2048
MAX_ROWS = 32768
BUILD = 'e8c9d46cd7c5a461c723007e4714c3318ed9553c'
CAMERA = '/EntryPoint/Live/Cameras/MainCamera/Offset/Camera'


def need(ok, message):
    if not ok:
        raise ValueError(message)


def read_json(path, limit, secrets=()):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit, 'bounded local diagnostic required')
    data = path.read_bytes()
    need(len(data) <= limit and not any(secret in data for secret in secrets), 'diagnostic exceeds allowlist')
    def invalid(value):
        raise ValueError('non-finite JSON')
    return data, json.loads(data, parse_constant=invalid)


def keys(row, names):
    need(isinstance(row, dict) and set(row) == set(names.split()), 'unexpected projected properties')


def number(value, low, high):
    return type(value) is int and low <= value <= high


def iid(value):
    return number(value, -2**31, 2**31 - 1) and value != 0


def hex_bytes(value, size):
    need(isinstance(value, str) and len(value) == 2 * size and re.fullmatch('[0-9a-f]+', value), 'unexpected projected bytes')
    return bytes.fromhex(value)


def vector(row, width):
    keys(row, 'values rawLE')
    actual = struct.unpack('<' + 'f'*width, hex_bytes(row['rawLE'], 4*width))
    need(all(math.isfinite(value) for value in actual) and
         isinstance(row['values'], list) and all(type(value) in (int, float) for value in row['values']) and
         tuple(row['values']) == actual, 'native numeric encoding differs')
    return row['values']


def zero_outside(data, spans):
    fields = {at for first, size in spans for at in range(first, first + size)}
    need(not any(byte for at, byte in enumerate(data) if at not in fields), 'unredacted native bytes')


def indexed(data, size, spans):
    need(isinstance(data, dict) and 0 < len(data) <= MAX_ITEMS, 'native row count out of bounds')
    out = {}
    for index, value in data.items():
        need(re.fullmatch('0|[1-9][0-9]{0,4}', index) and int(index) < MAX_ROWS, 'invalid native row index')
        raw = hex_bytes(value, size)
        zero_outside(raw, spans)
        out[int(index)] = raw
    return out


def validate_batch(batch):
    keys(batch, 'beforeSortHex afterSortHex drawEntriesHex renderNodesHex shaderInstanceId comparatorContextByte8 '
                'targetDrawEntryIndices targetOccurrences')
    before, after = batch['beforeSortHex'], batch['afterSortHex']
    need(isinstance(before, list) and isinstance(after, list) and 2 <= len(before) == len(after) <= MAX_ITEMS,
         'invalid comparator item count')
    items = [struct.unpack('<QiI', hex_bytes(value, 16)) for value in before]
    need(all(pass_alias <= MAX_ITEMS for pass_alias, _, _ in items), 'unredacted pass pointer')
    need(all(isinstance(value, str) for value in after) and len(set(before)) == len(before) and
         set(after) == set(before) and number(batch['comparatorContextByte8'], 0, 255), 'invalid original permutation')
    entries = indexed(batch['drawEntriesHex'], 0x38, ((0, 8), (8, 8), (0x10, 2), (0x1c, 2), (0x20, 4), (0x2c, 8)))
    nodes = indexed(batch['renderNodesHex'], 0x1a0, ((0xb8, 4), (0xe4, 4), (0x100, 4), (0x122, 2), (0x190, 4)))
    by_entry = Counter(index for _, index, _ in items)
    need(set(entries) == set(by_entry), 'incomplete comparator rows')
    entry_nodes = {index: struct.unpack_from('<I', row, 0xc)[0] for index, row in entries.items()}
    need(set(entry_nodes.values()) == set(nodes), 'incomplete native render nodes')
    shaders = {struct.unpack_from('<Q', row)[0] for row in entries.values()} - {0}
    shader_ids = batch['shaderInstanceId']
    need(isinstance(shader_ids, dict) and all(alias <= MAX_ITEMS for alias in shaders) and
         set(shader_ids) == {hex(alias) for alias in shaders} and
         all(number(value, -2**31, 2**31 - 1) for value in shader_ids.values()), 'unredacted shader pointer')
    targets, roles = batch['targetDrawEntryIndices'], batch['targetOccurrences']
    need(isinstance(targets, list) and 2 <= len(targets) <= 32 and all(type(index) is int for index in targets) and
         len(set(targets)) == len(targets) and all(by_entry[index] == 1 for index in targets) and
         isinstance(roles, list) and len(roles) == 2, 'incomplete source targets')
    wanted = {}
    for role in roles:
        keys(role, 'rendererInstanceId queue count')
        native_id = role['rendererInstanceId']
        need(iid(native_id) and native_id not in wanted and role['queue'] == 2900 and
             number(role['count'], 1, 32), 'invalid Display02 renderer occurrence')
        wanted[native_id] = role['count']
    observed = Counter()
    for index in targets:
        renderer = struct.unpack_from('<i', nodes[entry_nodes[index]], 0x190)[0]
        need(struct.unpack_from('<H', entries[index], 0x10)[0] == 2900 and renderer in wanted,
             'source renderer is absent from native draw')
        observed[renderer] += 1
    need(observed == wanted, 'source renderer occurrence count differs')


def validate_projection(receipt, options, window):
    keys(receipt, 'schema platform unitySha256 unityBuildId loadEpoch cameraInstanceId cameraOwnerPath timelineSHA256 '
                  'stageModelSHA256 stageEffectSHA256 sessionId observationId frames witness postCaptureRoleBinding')
    need(receipt['schema'] == 'unity-camera-order-comparator-projection/1' and receipt['unityBuildId'] == BUILD and
         receipt['cameraOwnerPath'] == CAMERA and iid(receipt['cameraInstanceId']), 'unexpected original camera projection')
    for key in ('platform', 'unitySha256', 'timelineSHA256', 'stageModelSHA256', 'stageEffectSHA256'):
        need(receipt[key] == options[key], 'native source hash differs')
    for key in ('sessionId', 'loadEpoch', 'observationId'):
        need(isinstance(receipt[key], str) and re.fullmatch('[0-9a-f]{32}', receipt[key]), 'invalid capture episode ID')
    frame, = receipt['frames']
    keys(frame, 'tick fps nativeFrameCount renderTag directorTimeLE worldToCamera projection directorInstanceId '
                'cameraSortView transparentCpuProjection transparentMainCameraBatch')
    when, = struct.unpack('<d', hex_bytes(frame['directorTimeLE'], 8))
    witness = receipt['witness']
    keys(witness, 'id first last nominalTick actualDirectorTime referenceTickRule')
    need(all(witness[key] == window[key] for key in ('id', 'first', 'last', 'nominalTick')) and
         witness['referenceTickRule'] == 'floor-actual-director-time-times-reference-fps' and
         witness['actualDirectorTime'] == when and window['first'] <= when < window['last'] and
         frame['tick'] == window['nominalTick'] == math.floor(when * window['fps']) and frame['fps'] == window['fps'] and
         number(frame['nativeFrameCount'], 0, 2**31 - 1) and number(frame['renderTag'], 0, 2**32 - 1) and
         iid(frame['directorInstanceId']), 'native exact tick differs')
    binding = receipt['postCaptureRoleBinding']
    keys(binding, 'chartId eventId cloneInstanceId nativeFrameCount directorTime')
    need(binding['chartId'] == options['chartId'] and binding['eventId'] == options['eventId'] and
         iid(binding['cloneInstanceId']) and number(binding['nativeFrameCount'], frame['nativeFrameCount'], frame['nativeFrameCount']+16) and
         type(binding['directorTime']) in (int, float) and when <= binding['directorTime'] <= when+.25,
         'native role ownership differs')
    camera = frame['cameraSortView']
    keys(camera, 'sortMode worldToCamera eye sortAxis')
    need(camera['sortMode'] in (1, 2, 3), 'unexpected native sort mode')
    vector(camera['worldToCamera'], 16)
    vector(camera['eye'], 3)
    if camera['sortMode'] == 3:
        vector(camera['sortAxis'], 3)
    else:
        need(camera['sortAxis'] is None, 'unexpected native sort axis')
    projection = frame['transparentCpuProjection']
    keys(projection, 'variant selector storedNonJittered worldToCamera projection')
    selector, stored = projection['selector'], projection['storedNonJittered']
    need(number(selector, 0, 1) and number(stored, 0, 1) and projection['variant'] ==
         ('jittered-standard' if selector else 'stored-non-jittered' if stored else 'standard-fallback'), 'unexpected projection variant')
    for key in ('worldToCamera', 'projection'):
        need(frame[key] == vector(projection[key], 16), 'native submitted matrix changed')
    validate_batch(frame['transparentMainCameraBatch'])


def stage(args):
    # The archive stays restricted to the configured first Display02 hosted case.
    need(args.case == 'display02', 'unapproved hosted capture case')
    _, window, options = load_case(args.case, args.live, args.window, (HERE / 'camera1-floor-onset.json').read_bytes())
    status = {'schema': 'elichika-display02-capture-status/1', 'case': args.case, 'window': window['id'],
              'status': 'upstream-incomplete', 'fixtureVerified': False}
    args.out.mkdir(exist_ok=True)
    targets = ('camera1-fixture.json', 'camera1-order-1001603.json', 'capture-status.json')
    need(not any((args.out/name).exists() or (args.out/name).is_symlink() for name in targets),
         'previous capture output is still present')
    exit_code = os.environ.get('CLIENT_EXIT', '')
    if exit_code.isascii() and exit_code.isdecimal() and len(exit_code) <= 3:
        status['captureProcessExit'] = int(exit_code)
    original = runpy.run_path(str(HERE.parent / 'camera-witness' / 'verify-ci-fixture.py'))
    try:
        _, fixture = read_json(args.evidence/'camera1-fixture.json', 4096)
        expected = {'schema': 'elichika-display01-fixture/1', 'clientAssetId': 760565296,
                    'clientAPK': 'LLAS_GL_FOVMOD_2026.11.18.7.apk', 'clientSHA256': original['CLIENT'],
                    'unitySHA256': original['UNITY'], 'fridaServerSHA256': original['FRIDA'],
                    'toolkitSHA': original['TOOLKIT'], 'serverSHA': original['SERVER'], 'baseAgentSHA256': original['BASE']}
        need(fixture == expected and fixture['toolkitSHA'] == args.toolkit and fixture['baseAgentSHA256'] == args.base_agent,
             'incorrect original hosted fixture')
        (args.out/'camera1-fixture.json').write_text(json.dumps(fixture, indent=2) + '\n')
        status['fixtureVerified'] = True
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        fixture = None
    path = args.evidence/'camera1-early-display02.json'
    if fixture and path.exists():
        status['status'] = 'diagnostic-withheld'
        try:
            _, account = read_json(args.credential, 32768)
            password = account['password']
            need(isinstance(password, str) and bool(password), 'original account receipt unavailable')
            secrets = (password.encode(), json.dumps(password)[1:-1].encode())
            _, host = read_json(path, 8*1024*1024, secrets)
            keys(host, 'schema case window status reason discovery observer pending receipt')
            need(host['schema'] == 'android-early-camera1-run/1' and host['case'] == args.case and
                 host['window'] == window['id'], 'invalid host source case')
            if host['status'] == 'unavailable' and host['receipt'] is None:
                status['status'] = 'no-verified-camera-submission'
            else:
                need(host['status'] == 'captured' and host['reason'] is None and exit_code == '0', 'host capture incomplete')
                validate_projection(host['receipt'], options, window)
                pending = host['pending']
                capture, = pending['captures']
                episode = {key: host['receipt'][key] for key in ('sessionId', 'loadEpoch', 'observationId')}
                value = {'caseKey': args.case, 'episode': episode, 'capture': capture, 'observation': pending['observation']}
                binder = args.qa / 'camera-early-binding' / 'bind-early-cli.cjs'
                rebound = subprocess.run(['node', str(binder)], input=json.dumps(value, allow_nan=False), capture_output=True,
                                         text=True, check=False, timeout=15)
                need(rebound.returncode == 0 and json.loads(rebound.stdout) == host['receipt'], 'binder receipt differs')
                output = (json.dumps(host['receipt'], indent=2, allow_nan=False) + '\n').encode()
                need(len(output) <= 4*1024*1024 and not any(secret in output for secret in secrets),
                     'final projection outside publish allowlist')
                (args.out/'camera1-order-1001603.json').write_bytes(output)
                status.update(status='captured', captureSHA256=hashlib.sha256(output).hexdigest())
        except (OSError, TypeError, ValueError, KeyError, AttributeError, RecursionError, subprocess.TimeoutExpired, struct.error):
            pass
    (args.out/'capture-status.json').write_text(json.dumps(status, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('evidence', 'out', 'credential', 'qa'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--case', required=True)
    parser.add_argument('--live', required=True, type=int)
    parser.add_argument('--window')
    parser.add_argument('--toolkit', required=True)
    parser.add_argument('--base-agent', required=True)
    stage(parser.parse_args())
