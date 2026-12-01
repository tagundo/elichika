"""Host orchestration for one exact native QA graph and one Camera1 witness."""
import hashlib
import json
import math
import os
from pathlib import Path
import time
from uuid import uuid4

FIXTURE_SHA = 'f7afa9539690f93f38c63b80ae31ae6019358bb202112dcddb55b5d7dc61eecb'
CASES = {
    'display02': {'live': 10016, 'chart': 1001603, 'stage': 1000501, 'window': 'display02-5182'},
    'floorOnset': {'live': 10006, 'chart': 1000603, 'stage': 1000401, 'window': 'floor-start-3940'},
    'floor4774': {'live': 10006, 'chart': 1000603, 'stage': 1000401, 'window': 'floor-bounds-4774'},
}
PREPARING = (
    'ambiguous stock held Director', 'ambiguous stock music synchronizer',
    'Camera1 hierarchy missing or ambiguous', 'Camera1 corrector or activation mismatch',
)
FLOOR_STAGE_BUTTON = 'EntryPoint/Canvas/SafeArea/Root/Header/StageSelectToggleButtonGroup/LayoutGroup/RightToggleButton'
FLOOR_STAGE_CAPTION = FLOOR_STAGE_BUTTON + '/Deselect/StageNameTextView'
PRODUCT_BUTTON = 'LLAS.Components.UI.ProductButton'
PRODUCT_TEXT = 'LLAS.Components.UI.ProductTextView'
FIELD_PINS = {'Timeline.unity': 'timelineSHA256', 'StageModel.unity': 'stageModelSHA256',
              'StageEffect.unity': 'stageEffectSHA256'}


class EarlyCaptureError(RuntimeError):
    pass


def need(condition, reason):
    if not condition:
        raise EarlyCaptureError(reason)


def load_case(case_key, live, window_id, fixture_bytes):
    need(hashlib.sha256(fixture_bytes).hexdigest() == FIXTURE_SHA, 'early fixture SHA differs')
    case = CASES.get(case_key)
    need(case is not None and live == case['live'], 'target live and early case differ')
    fixture = json.loads(fixture_bytes)
    source = fixture['passes'][case_key]
    cue = source['cue']
    need(source['targetLive'] == str(live) and source['chartId'] == case['chart'] and
         source['stageModelId'] == case['stage'], 'early source chart or model differs')
    available = list(source['primaryWindows'])
    if case_key == 'floor4774':
        available.extend(source[name] for name in ('rangeWindow','sortWindow') if name in source)
    selected = [row for row in available if row['id'] == (window_id or case['window'])]
    need(len(selected) == 1, 'unknown exact positive window for target case')
    options = {'caseKey': case_key, 'platform': 'android', 'chartId': case['chart'],
               'unitySha256': fixture['engineSHA256'], 'eventId': cue['eventId'], 'anchorKey': cue['anchorKey']}
    options.update({field: source['sourcePins']['android'][asset]['sha256'] for asset, field in FIELD_PINS.items()})
    return case, selected[0], options


class EarlyCapture:
    def __init__(self, case_key, live, window_id, fixture_bytes, call, lifetime,
                 clock=time.monotonic, sleep=time.sleep, token=lambda: uuid4().hex):
        self.case, self.window, self.options = load_case(case_key, live, window_id, fixture_bytes)
        self.call, self.lifetime, self.clock, self.sleep, self.token = call, lifetime, clock, sleep, token
        self.session = token()
        self.agent = self.epoch = None
        self.play_at = None
        self.floor_stage_attempted = False
        self.observation = None
        self.last_status = self.discovery = self.packet = self.bound = None

    @property
    def play_committed(self):
        return self.play_at is not None

    def _rpc(self, agent, suffix, options=None):
        return self.call(agent, 'mvruntimeorderearly' + suffix, options)

    def _ready(self, agent, where):
        need(agent is self.agent and self.epoch is not None, 'early capture observer was replaced')
        self.lifetime(where)
        status = self._rpc(agent, 'status')
        clone = status.get('clone') if isinstance(status, dict) else None
        need(isinstance(clone, dict) and clone.get('armed') is True and clone.get('failure') is None and
             status.get('camera') is None, 'early clone epoch is missing or busy')

    def attach(self, agent, label, scene):
        need(not self.play_committed, 'observer replacement after Play requires a fresh Live graph')
        need(scene in ({'Home'} if label == 'home' else {'Home', 'LiveMusicSelect', 'LiveMvDeckSelect'}),
             'original UI does not identify a pre-graph scene')
        self.lifetime('early-epoch-' + label)
        if self.agent is not None:
            need(agent is not self.agent, 'early epoch cannot be replaced on the same observer')
            need(self._rpc(self.agent, 'cancel') is True, 'old observer did not release early hooks')
            self.agent = self.epoch = None
        epoch = self.token()
        args = dict(self.options, sessionId=self.session, loadEpoch=epoch)
        answer = self._rpc(agent, 'epoch', args)
        need(isinstance(answer, dict) and answer.get('armed') is True, 'early clone epoch was not armed')
        self.agent, self.epoch = agent, epoch

    def _deck(self, agent, deck_live, music, require_target_stage):
        need(not self.play_committed, 'Play was already committed for this early episode')
        need(deck_live == self.case['live'] and isinstance(music, dict) and music.get('verified') is True and
             music.get('current') == self.case['live'], 'original music and deck must identify the exact live')
        self._ready(agent, 'early-pre-play')
        row = self._rpc(agent, 'deck')
        need(isinstance(row, dict) and row.get('liveId') == self.case['live'] and
             type(row.get('stageId')) is int and row['stageId'] > 0 and
             (not require_target_stage or row['stageId'] == self.case['stage']) and row.get('isLocked') is False and
             row.get('isMovieLive') is False and row.get('is2dOnly') is False,
             'unknown, locked, wrong, or non-3D live stage')
        for field in ('rootInstanceId', 'playButtonInstanceId'):
            need(type(row.get(field)) is int and -(2**31) <= row[field] < 2**31 and row[field] != 0,
                 'native deck or Play button identity missing')
        return row

    def deck(self, agent, deck_live, music):
        return self._deck(agent, deck_live, music, require_target_stage=True)

    @staticmethod
    def _floor_toggle_target(button):
        hit = button.get('hit') or {}
        return (button.get('type') == PRODUCT_BUTTON and button.get('kind') == 'button' and
                button.get('name') == 'RightToggleButton' and button.get('path') == FLOOR_STAGE_BUTTON and
                all(button.get(key) is True for key in
                    ('active', 'enabled', 'visible', 'groupsInteractable', 'blocksRaycasts')) and
                button.get('interactable') is not False and hit.get('available') is True and hit.get('hittable') is True and
                hit.get('firstPath') == FLOOR_STAGE_BUTTON and hit.get('firstName') == 'RightToggleButton')

    def floor_stage_action(self, agent, deck_live, music, tree):
        need(self.options['caseKey'] == 'floor4774', 'stage selector is only pinned for the floor witness')
        row = self._deck(agent, deck_live, music, require_target_stage=False)
        if row['stageId'] == self.case['stage']:
            return None
        need(row['stageId'] in (1000702, 1000801), 'unexpected stock predecessor stage for chart 1000603')
        need(not self.floor_stage_attempted, 'the exact third stage was not selected after one verified input')
        need(isinstance(tree, dict) and (tree.get('screen') or {}).get('scene') == 'LiveMvDeckSelect' and
             tree.get('truncated') is False and (tree.get('hitTest') or {}).get('available') is True and
             isinstance(tree.get('nodes'), list), 'the third stage selector is outside a complete native deck snapshot')
        mv = (tree.get('features') or {}).get('mv') or {}
        roots = mv.get('deckRoots')
        need(mv.get('liveMasterId') == deck_live and isinstance(roots, list) and len(roots) == 1 and
             roots[0].get('active') is True and roots[0].get('path') == 'EntryPoint/Canvas/SafeArea/Root' and
             roots[0].get('liveMasterId') == deck_live and roots[0].get('id') == str(row['rootInstanceId']) and
             roots[0].get('voClass') == 'LiveMvDeckSelectVO', 'the stage control belongs to a different native deck owner')
        nodes = tree['nodes']
        captions = [node for node in nodes if node.get('path') == FLOOR_STAGE_CAPTION and node.get('type') == PRODUCT_TEXT]
        need(len(captions) == 1 and captions[0].get('name') == 'StageNameTextView' and
             all(captions[0].get(key) is True for key in ('active', 'enabled', 'visible')) and
             captions[0].get('text') == captions[0].get('label') == 'Special Stage', 'the third stage caption is unverified')
        buttons = [node for node in nodes if node.get('path') == FLOOR_STAGE_BUTTON and node.get('type') == PRODUCT_BUTTON]
        need(len(buttons) == 1 and self._floor_toggle_target(buttons[0]), 'the third stage button has no exact native hit')
        button = buttons[0]
        iid, caption_iid = button.get('id'), captions[0].get('id')
        def usable_iid(value):
            return (isinstance(value, str) and value.isascii() and value.removeprefix('-').isdecimal() and
                    len(value) <= 11 and -(2**31) <= int(value) < 2**31 and str(int(value)) == value and value != '0')
        need(usable_iid(iid) and usable_iid(caption_iid) and
             len({iid, caption_iid, str(row['rootInstanceId']), str(row['playButtonInstanceId'])}) == 4,
             'the third stage caption or button IID is unavailable')
        return {'case': self.options['caseKey'], 'rootInstanceId': row['rootInstanceId'],
                'playButtonInstanceId': row['playButtonInstanceId'], 'currentStageId': row['stageId'],
                'captionId': caption_iid, 'buttonId': iid,
                'query': {'id': iid, 'kind': 'button', 'path': FLOOR_STAGE_BUTTON, 'requireHitTest': True,
                          'extraTypes': [PRODUCT_BUTTON]}}

    def commit_floor_stage(self, agent, deck_live, music, expected, picked, fresh_tree):
        current = self.floor_stage_action(agent, deck_live, music, fresh_tree)
        need(expected == current and picked.get('id') == expected['buttonId'] and self._floor_toggle_target(picked),
             'the third stage owner, caption or hit changed before input')
        self.floor_stage_attempted = True

    def wait_floor_stage(self, agent, deck_live, music, expected):
        need(self.floor_stage_attempted, 'the third stage input was not committed')
        deadline = self.clock() + 4
        while True:
            row = self._deck(agent, deck_live, music, require_target_stage=False)
            need(all(row[field] == expected[field] for field in ('rootInstanceId', 'playButtonInstanceId')),
                 'the native deck owner changed after the third stage input')
            if row['stageId'] == self.case['stage']:
                return
            need(self.clock() < deadline, 'the exact third stage was not selected after one verified input')
            self.sleep(.35)

    def commit_play(self, agent, deck_live, music, expected, picked):
        deck = self.deck(agent, deck_live, music)
        fields = ('liveId', 'stageId', 'rootInstanceId', 'playButtonInstanceId')
        need(all(deck[field] == expected[field] for field in fields), 'typed deck changed before the Play input')
        need(str(picked.get('id')) == str(deck['playButtonInstanceId']) and
             (picked.get('hit') or {}).get('hittable') is True, 'typed Play button is not the current native hit')
        # Mark first because the tap can reach the game even if its host acknowledgement is lost.
        self.play_at = self.clock()

    def capture(self, agent, bind):
        need(self.play_committed, 'target Live graph was not reached through the verified Play gate')
        self._ready(agent, 'early-live-graph')
        self.observation = self.token()
        episode = {'sessionId': self.session, 'loadEpoch': self.epoch, 'observationId': self.observation}
        args = dict(self.options, **episode, windowId=self.window['id'])
        limit = self.clock() + 12
        while self.discovery is None:
            try:
                self.discovery = self._rpc(agent, 'arm', args)
            except Exception as error:
                reason = str(error)
                if not any('MVDUMP_EARLY_CAMERA:' + value in reason for value in PREPARING) or self.clock() >= limit:
                    raise
                self.sleep(.3)
            else:
                need(isinstance(self.discovery, dict), 'managed arm returned no exact Camera1 ownership')
        source = self.discovery.get('source') or {}
        expected = {k: v for k, v in self.options.items() if k not in ('caseKey', 'eventId', 'anchorKey')}
        need(all(source.get(key) == value for key, value in (expected | episode).items()) and
             self.discovery.get('windowId') == self.window['id'], 'managed arm provenance differs')
        lead = (self.discovery.get('discoveryClock') or {}).get('time')
        need(type(lead) in (int, float) and math.isfinite(lead) and 0 <= lead < self.window['first'],
             'managed arm clock is outside the exact lead window')
        deadline = self.clock() + self.window['first'] - lead + 45
        while True:
            self.last_status = self._rpc(agent, 'status')
            camera = self.last_status.get('camera') if isinstance(self.last_status, dict) else None
            need(isinstance(camera, dict), 'early Camera1 observation disappeared')
            state = camera.get('state')
            need(state in ('armed', 'managed-pending', 'ready', 'rejected'), 'unknown early observation state')
            if state in ('ready', 'rejected'):
                break
            if self.clock() >= deadline:
                need(state != 'managed-pending', 'early managed role snapshot timed out')
                break
            self.sleep(.35)
        self.packet = self._rpc(agent, 'finish')
        need(state == 'ready' and isinstance(self.packet, dict) and not self.packet.get('roleFailure') and
             isinstance(self.packet.get('observation'), dict) and isinstance(self.packet.get('captures'), list) and
             len(self.packet['captures']) == 1, 'no complete same-submission early witness')
        self.bound = bind({'caseKey': self.options['caseKey'], 'episode': episode,
                           'capture': self.packet['captures'][0], 'observation': self.packet['observation'],
                           **({'nearbyClock': self.packet['status']['nearbyClock']} if self.options['caseKey'] == 'floor4774' else {})})
        expected_schema = ('floor-camera1-renderer-census-range/1' if self.window.get('mode') == 'actual-submission-range'
                           else 'floor-camera1-renderer-census/1' if self.options['caseKey'] == 'floor4774'
                           else 'unity-camera-order-comparator-projection/1')
        need(isinstance(self.bound, dict) and self.bound.get('schema') == expected_schema and
             self.bound.get('captureScope') == self.window.get('scope'),
             'exact post-capture binder did not accept the witness')
        return self.bound

    def close(self):
        if self.agent is not None:
            need(self._rpc(self.agent, 'cancel') is True, 'early native hook cancellation was not acknowledged')
            self.agent = self.epoch = None


def from_environment(live, call, lifetime):
    case = os.environ.get('MV_CAMERA_EARLY_CASE')
    if not case:
        return None
    need(not os.environ.get('MV_EXPORT_FALLBACK_LIVE'), 'early native QA requires one exact live per episode')
    return EarlyCapture(case, live, os.environ.get('MV_CAMERA_EARLY_WINDOW'),
                        Path(__file__).with_name('camera1-floor-onset.json').read_bytes(), call, lifetime)
