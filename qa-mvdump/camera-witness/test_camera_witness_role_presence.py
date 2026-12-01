"""Test opted-in synthetic host/staging and the existing independent classifier."""
from copy import deepcopy
import json
import os
from pathlib import Path
from runpy import run_path
from struct import pack
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from camera_witness_host import UNITY_SHA, build_dumper
from camera_witness_role_presence import CAPTURE_FILE, CAPTURE_SCHEMA, PLAN_FILE, check_companion, load_plan

HERE = Path(__file__).resolve().parent
SOURCE_PLAN = HERE / 'display01-role-plan.json'
SOURCE = json.loads(SOURCE_PLAN.read_bytes())
A = SOURCE['platforms']['android']
PINS = {key: A[key] for key in ('timelineSHA256',)}
PINS.update(platform='android', chartId=1202203, unitySha256=UNITY_SHA,
            stageModelSHA256=A['stageModel']['sha256'], stageEffectSHA256=A['stageEffect']['sha256'])
SCHEDULES = load_plan(HERE / PLAN_FILE, PINS, A['cueAnchors'])
ORIGINAL = run_path(str(HERE / 'stage-ci-evidence.py'))
COMPANION = run_path(str(HERE / 'stage-role-presence-evidence.py'))


def make_report(schedule, options, exact_captured):
    ordinal = schedule['clipOrdinal']
    before, exact, after = schedule['windows']
    roles = [dict(row, rendererInstanceId=i+100) for i, row in enumerate(A['sourceRoles'])]
    source = dict(PINS, loadEpoch=options['loadEpoch'], sessionId=options['sessionId'],
                  cameraOwnerPath='/EntryPoint/Live/Cameras/MainCamera/Offset/Camera', cameraInstanceId=21)
    discovery = {'eventId': schedule['eventId'], 'anchorKey': schedule['anchorKey'], 'clipOrdinal': ordinal,
                 'source': source, 'director': {'instanceId': 11}, 'observedRoles': roles}
    tracked = [role for role in roles if role['key'] in {row['key'] for row in schedule['targetRoles']}]
    before_sort = ['00'*16, '01'*16]
    batch = dict(beforeSortHex=before_sort, afterSortHex=list(reversed(before_sort)), drawEntriesHex={},
                 renderNodesHex={}, shaderInstanceId={}, comparatorContextByte8=0, targetDrawEntryIndices=[0,1],
                 targetOccurrences=[dict(rendererInstanceId=role['rendererInstanceId'], queue=role['queue'], count=1)
                                    for role in tracked])

    def capture(window):
        time = window['nominalTick']/window['fps']
        frame = dict(tick=int(time*window['fps']), fps=window['fps'], nativeFrameCount=54, renderTag=63,
                     directorTimeLE=pack('<d', time).hex(), worldToCamera=[0]*16, projection=[0]*16,
                     transparentMainCameraBatch=batch, directorInstanceId=11, cameraSortView={}, transparentCpuProjection={})
        witness = {key: window[key] for key in ('id', 'first', 'last', 'nominalTick')}
        witness.update(actualDirectorTime=time, referenceTickRule='floor-actual-director-time-times-reference-fps')
        receipt = {key: value for key, value in source.items() if key not in ('chartId','sessionId')}
        return dict(receipt, schema='unity-camera-order-comparator-projection/1', unityBuildId='example', frames=[frame], witness=witness)

    optional = options.get('rolePresence') is True
    captures = [capture(before)] if optional else []
    if exact_captured:
        captures.append(capture(exact))
    statuses = [before, exact, after] if optional else [exact]
    windows = [{'id': w['id'], 'captured': any(c['witness']['id']==w['id'] for c in captures)} for w in statuses]
    return {'discovery': discovery, 'captures': captures, 'status': {'closed': True, 'windows': windows}}


class Stub:
    def __init__(self, evidence, exact_captured):
        self.evidence = evidence
        self.exact_captured = exact_captured
        self.agent = object()
        self.c = {'agent': lambda: self.agent}
        self.result = {'target_live': '12022'}
        self.ever_active = True
        self.stop_reason = None
        self.options = None

    def call(self, name, options):
        if name.endswith('armwindow'):
            self.options = options
            self.schedule = next(row for row in SCHEDULES.values() if row['eventId'] == options['eventId'])
            return {'eventId': options['eventId']}
        if name.endswith('windowfinish'):
            return make_report(self.schedule, self.options, self.exact_captured)
        raise ValueError('Unexpected test input')

    def after_frame(self, _):
        return None

    def finish(self):
        return None


class RolePresenceTests(unittest.TestCase):
    def run_host(self, path, mode, exact_captured, arm_time=None):
        path.mkdir()
        with patch.dict(os.environ, {'MV_CAMERA_ROLE_PRESENCE': mode}):
            builder = build_dumper(Stub, SOURCE_PLAN)
        host = builder(path, exact_captured)
        host.last_time = SCHEDULES[1]['discoveryLead'][0] + .2 if arm_time is None else arm_time
        host.after_frame(None)
        self.assertIsNotNone(host.options)
        self.assertEqual('rolePresence' in host.options, mode=='1')
        host.last_time = SCHEDULES[1]['closeAfterCameraClock'] + .1
        host.after_frame(None)
        host.finish()
        return json.loads((path/'camera1-order-1202203.json').read_bytes())

    def test_independent_default_and_optional_classification(self):
        fixture = {'unitySHA256': UNITY_SHA}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            ordinary = self.run_host(root/'ordinary', '0', True)
            optional = self.run_host(root/'optional', '1', True)
            side_only = self.run_host(root/'side-only', '1', False)
            self.assertFalse((root/'ordinary'/CAPTURE_FILE).exists())
            self.assertEqual(ORIGINAL['validate_capture'](ordinary,fixture,SOURCE), [1])
            self.assertEqual(ORIGINAL['validate_capture'](optional,fixture,SOURCE), [1])
            self.assertEqual(ORIGINAL['validate_capture'](side_only,fixture,SOURCE), [])
            late = self.run_host(root/'missed-earlier-option', '1', True, 95.0)
            self.assertEqual(ORIGINAL['validate_capture'](late,fixture,SOURCE), [1])
            self.assertEqual(ordinary['captures'][0]['report']['captures'][0]['witness'],
                             optional['captures'][0]['report']['captures'][0]['witness'])
            for path in ('optional','side-only'):
                side = json.loads((root/path/CAPTURE_FILE).read_bytes())
                self.assertEqual(side['schema'], CAPTURE_SCHEMA)
                self.assertEqual(len(side['samples']), 1)
                check_companion(side,PINS,SCHEDULES)

    def test_optional_staging_is_bounded_and_rejects_spoofed_capture(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            evidence = root/'evidence'
            self.run_host(evidence,'1',True)
            fixture = dict.fromkeys(ORIGINAL['FIXTURE_KEYS'], 'synthetic-test')
            fixture.update(schema='elichika-display01-fixture/1', clientAssetId=760565296, unitySHA256=UNITY_SHA,
                           clientSHA256='69649940ed03730cb312644f407e802824d93f1f1f30a2c3bf3b16511605dc5b')
            (evidence/ORIGINAL['FIXTURE']).write_text(json.dumps(fixture))
            credential = root/'credential.json'
            credential.write_text(json.dumps({'password':'local-synthetic-secret'}))
            out = root/'out'; out.mkdir()
            COMPANION['stage'](evidence,out,credential)
            initial = json.loads((out/CAPTURE_FILE).read_bytes())
            self.assertEqual(len(initial['samples']),1)
            cases = [
                lambda row: row.update(camera1CutId='wrong-cut'),
                lambda row: row['receipt']['frames'][0].update(tick=144),
                lambda row: row['receipt']['frames'][0].update(cameraAddress='0xc0d3'),
                lambda row: row['receipt']['witness'].update(id='display01-1'),
                lambda row: row['receipt']['frames'][0]['transparentMainCameraBatch']['targetOccurrences'].pop(),
                lambda row: row['discovery'].update(marker='local-synthetic-secret'),
            ]
            for index, change in enumerate(cases):
                bad = deepcopy(initial)
                change(bad['samples'][0])
                (evidence/CAPTURE_FILE).write_text(json.dumps(bad))
                rejected = root/f'rejected-{index}'; rejected.mkdir()
                with self.assertRaises(ValueError):
                    COMPANION['stage'](evidence,rejected,credential)
                self.assertFalse((rejected/CAPTURE_FILE).exists())


if __name__ == '__main__':
    unittest.main()
