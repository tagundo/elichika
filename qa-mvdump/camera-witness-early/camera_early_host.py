"""Host orchestration for one exact native QA graph and one Camera1 witness."""
import hashlib
import json
import math
import os
from pathlib import Path
import time
from uuid import uuid4

FIXTURE_SHA = '921e372eb6a50f0500cfda2f0d0091a9923fd175d6455a7eda3afc06657a6354'
CASES = {
    'display02': {'live': 10016, 'chart': 1001603, 'stage': 1000501, 'window': 'display02-5182'},
    'floorOnset': {'live': 10006, 'chart': 1000603, 'stage': 1000401, 'window': 'floor-start-3940'},
}
PREPARING = (
    'ambiguous stock held Director', 'ambiguous stock music synchronizer',
    'Camera1 hierarchy missing or ambiguous', 'Camera1 corrector or activation mismatch',
)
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
    selected = [row for row in source['primaryWindows'] if row['id'] == (window_id or case['window'])]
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

    def deck(self, agent, deck_live, music):
        need(not self.play_committed, 'Play was already committed for this early episode')
        need(deck_live == self.case['live'] and isinstance(music, dict) and music.get('verified') is True and
             music.get('current') == self.case['live'], 'original music and deck must identify the exact live')
        self._ready(agent, 'early-pre-play')
        row = self._rpc(agent, 'deck')
        need(isinstance(row, dict) and row.get('liveId') == self.case['live'] and
             row.get('stageId') == self.case['stage'] and row.get('isLocked') is False and
             row.get('isMovieLive') is False and row.get('is2dOnly') is False,
             'unknown, locked, wrong, or non-3D live stage')
        for field in ('rootInstanceId', 'playButtonInstanceId'):
            need(type(row.get(field)) is int and -(2**31) <= row[field] < 2**31 and row[field] != 0,
                 'native deck or Play button identity missing')
        return row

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
                           'capture': self.packet['captures'][0], 'observation': self.packet['observation']})
        need(isinstance(self.bound, dict) and self.bound.get('schema') == 'unity-camera-order-comparator-projection/1',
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
