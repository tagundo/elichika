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
from camera_witness_role_presence import (
    CAPTURE_FILE, CAPTURE_SCHEMA, OUTCOME_FILE, OUTCOME_SCHEMA, PLAN_FILE,
    check_companion, check_outcomes, failure_code, load_plan, validate_outcome_window, window_outcomes,
)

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
    if optional:
        for index in (0, 2):
            window, row = statuses[index], windows[index]
            clock = {'directorTimeLE':pack('<d', (window['first']+window['last'])/2).hex(), 'nativeFrameCount':54}
            row.update(tries=int(row['captured']), attemptClocks=[clock] if row['captured'] else [],
                       nearestPreparation={'before':None,'after':None}, failures=[])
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

    def stop(self, reason):
        self.stop_reason = reason

    def finish(self):
        return None


class RolePresenceTests(unittest.TestCase):
    def test_frame_only_stops_after_last_optional_window_closes(self):
        from types import SimpleNamespace
        with TemporaryDirectory() as folder, patch.dict(os.environ, {'MV_CAMERA_ROLE_PRESENCE': '1'}):
            host = build_dumper(Stub, SOURCE_PLAN)(Path(folder), False)
            host.cfg = SimpleNamespace(parts_per_interval=0, shot_max=0)
            for ordinal, schedule in SCHEDULES.items():
                host.last_time = schedule['discoveryLead'][0] + .2
                host.after_frame(None)
                self.assertEqual(host.camera_inflight['clipOrdinal'], ordinal)
                host.last_time = schedule['closeAfterCameraClock']
                host.after_frame(None)
                self.assertIsNone(host.stop_reason)
                self.assertIsNotNone(host.camera_inflight)
                host.last_time += .1
                host.after_frame(None)
                self.assertIsNone(host.camera_inflight)
            self.assertEqual(host.stop_reason, 'camera-windows-closed')
            self.assertEqual(len(host.role_presence_outcomes), len(SCHEDULES))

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
            self.assertFalse((root/'ordinary'/OUTCOME_FILE).exists())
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
                outcomes = json.loads((root/path/OUTCOME_FILE).read_bytes())
                check_outcomes(outcomes,PINS,SCHEDULES)
                self.assertEqual([row['tries'] for row in outcomes['outcomes'][0]['windows']], [1, 0])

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
            outcomes = json.loads((out/OUTCOME_FILE).read_bytes())
            self.assertEqual(outcomes['schema'],OUTCOME_SCHEMA)
            for i, mutate in enumerate((
                lambda row: row.update(failureCodes=['local-synthetic-secret']),
                lambda row: row.update(tries=4),
                lambda row: row['attemptClocks'][0].update(directorTimeLE=pack('<d', 42.0).hex()),
            )):
                bad = deepcopy(outcomes)
                mutate(bad['outcomes'][0]['windows'][0])
                (evidence/OUTCOME_FILE).write_text(json.dumps(bad))
                rejected = root/f'outcome-withheld-{i}'; rejected.mkdir()
                COMPANION['stage'](evidence,rejected,credential)
                self.assertFalse((rejected/OUTCOME_FILE).exists())
                self.assertEqual(json.loads((rejected/CAPTURE_FILE).read_bytes()),initial)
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

    def test_draw_entry_alias_diagnostics_are_bounded(self):
        for reason, expected in (
            ('unreadable or short native span: draw-entry (no-range, high-byte-set)', 'draw-entry.tagged-no-range'),
            ('unreadable or short native span: draw-entry-canonical (no-range)', 'draw-entry-alias'),
            ('unreadable or short native span: draw-entry-vector-capacity-canonical (not-readable)', 'draw-entry-vector'),
            ('draw-entry vector changed across native sort', 'draw-entry-vector'),
            ('unreadable or short native span: draw-shader-identity (no-range, high-byte-set)', 'shader.tagged-no-range'),
            ('unreadable or short native span: draw-shader-identity-canonical (no-range)', 'shader-alias'),
            ('draw-shader DrawEntry owner changed', 'shader-owner'),
            ('unreadable or short native span: draw-entry not safe to print', 'other'),
        ):
            self.assertEqual(failure_code(reason), expected)

    def test_role_absence_publishes_only_exact_bounded_negative_membership(self):
        schedule = SCHEDULES[1]
        before, exact, _ = schedule['windows']
        code = 'missing-target.roles-0-2'

        def clock(window, frame):
            return {'directorTimeLE':pack('<d', (window['first'] + window['last']) / 2).hex(),
                    'nativeFrameCount':frame}

        packet = make_report(schedule, {'loadEpoch':'test','sessionId':'test','rolePresence':True}, False)
        packet['captures'] = []
        optional, primary, _ = packet['status']['windows']
        optional.update(captured=False, tries=1, attemptClocks=[clock(before, 100)], failures=[code],
                        roleAbsence=[{'code':code, **clock(before, 100)}])
        primary.update(tries=1, failures=[code], roleAbsence=[{'code':code, **clock(exact, 101)}])
        outcome = window_outcomes(packet['status'], schedule)['windows'][0]
        self.assertEqual(outcome['roleAbsence'], optional['roleAbsence'])
        validate_outcome_window(outcome, before)
        for key, value in [('code', 'missing-target.roles-1-1'), ('directorTimeLE', clock(exact, 101)['directorTimeLE']),
                           ('nativeFrameCount', 101), ('opaque', 'unclassified')]:
            invalid = deepcopy(outcome)
            invalid['roleAbsence'][0][key] = value
            with self.assertRaises(ValueError):
                validate_outcome_window(invalid, before)
        for reason in ('missing-target.roles-0-33', 'missing-target.roles-01-0', 'missing-target.roles-1-1'):
            self.assertEqual(failure_code(reason), 'other')
        for reason in ('missing-target.roles-0-0', 'missing-target.roles-32-0', code):
            self.assertEqual(failure_code(reason), reason)
        packet['status']['windows'] = [primary]
        strict = {'schema':'android-display01-camera1-run/1','source':PINS,'errors':[],
                  'captures':[{'ordinal':1,'report':packet}]}
        fixture = {'unitySHA256':UNITY_SHA}
        self.assertEqual(ORIGINAL['validate_capture'](strict, fixture, SOURCE), [])
        for change in ([], [{'code':code, **clock(before, 100)}]):
            primary['roleAbsence'] = change
            with self.assertRaises(ValueError):
                ORIGINAL['validate_capture'](strict, fixture, SOURCE)

    def test_unseen_optional_result_keeps_fixed_failure_codes_only(self):
        schedule = SCHEDULES[1]
        windows = []
        for index, window in enumerate(schedule['windows']):
            time = (window['first']+window['last'])/2
            clocks = [{'directorTimeLE':pack('<d', time).hex(), 'nativeFrameCount':100+index}]
            windows.append({'id':window['id'], 'tries':1, 'captured':False, 'attemptClocks':clocks,
                            'nearestPreparation':{'before':None,'after':None},
                            'failures':['unreadable or short native span: render-node-holder (no-range, high-byte-set)'
                                        if index == 0 else 'SYNTHETIC_SENSITIVE_DYNAMIC_FAILURE']})
        status = window_outcomes({'closed':True,'windows':windows},schedule)
        self.assertEqual([row['failureCodes'] for row in status['windows']], [['node-holder.tagged-no-range'], ['other']])
        self.assertNotIn('SYNTHETIC_SENSITIVE',json.dumps(status))

        for phase in ('before','after'):
            windows[0]['failures'] = [f'unreadable or short native span: {phase}-sort-items (no-range, high-byte-set)']
            classified = window_outcomes({'closed':True,'windows':windows},schedule)
            self.assertEqual(classified['windows'][0]['failureCodes'], [f'sort-items-{phase}.tagged-no-range'])
        windows[0]['failures'] = ['unreadable native span: sort-item-vector-base-canonical (no-range, high-byte-set)']
        classified = window_outcomes({'closed':True,'windows':windows},schedule)
        self.assertEqual(classified['windows'][0]['failureCodes'], ['sort-item-vector.tagged-no-range'])



if __name__ == '__main__':
    unittest.main()
