"""Mock the native RPC transport and check the installed host source anchors."""
import ast
import json
import os
from pathlib import Path
import unittest

from camera_early_host import EarlyCapture, EarlyCaptureError, load_case

HERE = Path(__file__).resolve().parent
INSTALLED = Path(os.environ['EARLY_QA_INSTALLED'])
FIXTURE = (INSTALLED / 'camera1-floor-onset.json').read_bytes()


class Fake:
    def __init__(self, case_key='display02', live=10016):
        self.case, self.window, _ = load_case(case_key, live, None, FIXTURE)
        self.agent = object()
        self.now = 0.0
        self.call_log = []
        self.armed = {}
        self.states = ['armed', 'managed-pending', 'ready']
        self.arm_error = None
        self.next = 0
        self.stage = {'liveId': live, 'stageId': self.case['stage'], 'isLocked': False,
                      'isMovieLive': False, 'is2dOnly': False, 'rootInstanceId': 1254,
                      'playButtonInstanceId': -510, 'buttonType': 'LLAS.Components.UI.ProductButton'}
        self.music = {'current': live, 'verified': True}
        self.target = {'id': '-510', 'hit': {'hittable': True, 'available': True}}
        self.host = EarlyCapture(case_key, live, None, FIXTURE, self.rpc, self.lifetime,
                                 lambda: self.now, self.advance, self.token)

    def advance(self, duration):
        self.now += duration

    def token(self):
        self.next += 1
        return f'local-{self.next}'

    def lifetime(self, where):
        self.call_log.append(('lifetime', where))

    def rpc(self, script, name, args):
        op = name.removeprefix('mvruntimeorderearly')
        self.call_log.append((script, op, args))
        if op == 'epoch':
            self.armed[script] = {'epoch': args, 'window': False}
            return {'armed': True}
        if op == 'cancel':
            self.armed.pop(script)
            return True
        if op == 'status':
            value = self.armed[script]
            camera = {'state': self.states.pop(0)} if value['window'] else None
            return {'clone': {'armed': True, 'failure': None}, 'camera': camera}
        if op == 'arm':
            if self.arm_error:
                message, self.arm_error = self.arm_error, None
                raise RuntimeError(message)
            self.armed[script]['window'] = True
            return {'source': {key: value for key, value in args.items()
                               if key not in ('caseKey', 'eventId', 'anchorKey', 'windowId')},
                    'windowId': args['windowId'], 'discoveryClock': {'time': 9.0}}
        if op == 'deck':
            return dict(self.stage)
        if op == 'finish':
            self.armed[script]['window'] = False
            return {'captures': [{'native fixture': True}], 'observation': {'roles': True}, 'roleFailure': None}
        raise AssertionError(op)

    def attach(self):
        self.host.attach(self.agent, 'home', 'Home')

    def deck(self):
        return self.host.deck(self.agent, self.case['live'], self.music)

    def play(self, previous=None):
        self.host.commit_play(self.agent, self.case['live'], self.music, previous or self.deck(), self.target)


class HostTests(unittest.TestCase):
    def test_original_case_and_window_gate(self):
        for case, live in [('display02',10006), ('floorOnset',10016), ('unknown',10016)]:
            with self.assertRaisesRegex(EarlyCaptureError, 'target live and early case differ'):
                load_case(case, live, None, FIXTURE)
        with self.assertRaisesRegex(EarlyCaptureError, 'unknown exact positive window'):
            load_case('floorOnset', 10006, 'floor-start-3939', FIXTURE)
        for requested, last, scope in [('floor-shot46-range', 4796, None),
                                       ('floor-shot46-sort-only', 4979, 'sort-only')]:
            _, selected, _ = load_case('floor4774', 10006, requested, FIXTURE)
            self.assertEqual(selected['first'], 4774/60)
            self.assertEqual(selected['last'], last/60)
            self.assertEqual(selected.get('scope'), scope)
        with self.assertRaisesRegex(EarlyCaptureError, 'fixture SHA differs'):
            load_case('floorOnset', 10006, None, FIXTURE + b' ')

    def test_unknown_locked_or_wrong_stage_never_commits_input(self):
        for change in ({'stageId': None}, {'stageId': 1000401}, {'isLocked': True}, {'isMovieLive': True}):
            fake = Fake()
            fake.attach()
            fake.stage.update(change)
            with self.assertRaisesRegex(EarlyCaptureError, 'unknown, locked'):
                fake.play()
            self.assertFalse(fake.host.play_committed)
            self.assertFalse(any(len(call) == 3 and call[1] == 'arm' for call in fake.call_log))

    def test_requires_verified_music_deck_and_exact_hit(self):
        fake = Fake()
        fake.attach()
        for live, music in ((None, fake.music), (10006, fake.music), (10016, {})):
            with self.assertRaisesRegex(EarlyCaptureError, 'music and deck'):
                fake.host.deck(fake.agent, live, music)
        old = fake.deck()
        fake.stage['rootInstanceId'] += 1
        with self.assertRaisesRegex(EarlyCaptureError, 'typed deck changed'):
            fake.play(old)
        fake.target['id'] = '-511'
        with self.assertRaisesRegex(EarlyCaptureError, 'not the current native hit'):
            fake.play()
        self.assertFalse(fake.host.play_committed)

    def test_pre_graph_rebind_replaces_epoch_but_post_play_replacement_rejects(self):
        fake = Fake()
        fake.attach()
        previous = fake.agent
        fake.agent = object()
        with self.assertRaisesRegex(EarlyCaptureError, 'pre-graph scene'):
            fake.host.attach(fake.agent, 'rebind-01', 'LiveMv')
        self.assertIn(previous, fake.armed)
        fake.host.attach(fake.agent, 'rebind-01', 'LiveMusicSelect')
        self.assertNotIn(previous, fake.armed)
        self.assertEqual(fake.host.epoch, 'local-3')
        fake.play()
        with self.assertRaisesRegex(EarlyCaptureError, 'fresh Live graph'):
            fake.host.attach(object(), 'rebind-02', 'Home')
        with self.assertRaisesRegex(EarlyCaptureError, 'observer was replaced'):
            fake.host.capture(object(), lambda _: self.fail('unexpected binder'))
        with self.assertRaisesRegex(EarlyCaptureError, 'already committed'):
            fake.play()

    def test_exact_epoch_arm_and_finish_both_cases(self):
        for case, live, expected in [('display02',10016,'display02-5182'), ('floorOnset',10006,'floor-start-3940')]:
            fake = Fake(case, live)
            fake.attach()
            fake.play()
            fake.arm_error = 'MVDUMP_EARLY_CAMERA:Camera1 hierarchy missing or ambiguous'

            def bind(packet):
                self.assertEqual(packet['caseKey'], case)
                self.assertEqual(packet['episode'], {'sessionId':'local-1','loadEpoch':'local-2','observationId':'local-3'})
                self.assertEqual(packet['capture'], {'native fixture': True})
                return {'schema':'unity-camera-order-comparator-projection/1'}

            fake.host.capture(fake.agent, bind)
            history = [entry for entry in fake.call_log if len(entry) == 3]
            self.assertEqual([entry[1] for entry in history],
                             ['epoch','status','deck','status','deck','status','arm','arm','status','status','status','finish'])
            epoch, _, _, _, _, _, first_arm, second_arm, *_ = history
            self.assertEqual(first_arm, second_arm)
            self.assertEqual(first_arm[2]['windowId'], expected)
            self.assertEqual(first_arm[2], {**epoch[2], 'observationId':'local-3','windowId':expected})
            fake.host.close()
            self.assertEqual(fake.call_log[-1][1], 'cancel')

    def test_installed_original_focus_hit_path_checks_before_adb_tap(self):
        source = (INSTALLED / 'mv_export_focus.py').read_text()
        native = ast.parse(source)
        run = next(node for node in native.body if isinstance(node, ast.FunctionDef) and node.name == 'run_mv_focus')
        only = next(node for node in run.body if isinstance(node, ast.FunctionDef) and node.name == 'pick_tap')
        event = []
        env = {'rpc': lambda *_a, **_k: {'target': {'id': '-510', 'center': [3,4], 'hit': {'hittable': True}}},
               'semantics': type('Semantics', (), {'center':staticmethod(lambda target:target['center'])}),
               'tap': lambda *args: event.append('input')}
        exec(compile(ast.Module(body=[only], type_ignores=[]), '<stock-focus-pick>', 'exec'), env)
        self.assertTrue(env['pick_tap']({}, 'typed', before_input=lambda target: event.append('verified')))
        self.assertEqual(event, ['verified', 'input'])
        self.assertEqual(source.count("return finish_early()"), 1)
        self.assertLess(source.index("return finish_early()"), source.index("return mvdump_sampler.run_dump"))


if __name__ == '__main__':
    unittest.main()
