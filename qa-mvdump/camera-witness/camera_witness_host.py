"""Opt-in driver around the existing disposable Android MV sampler."""
from hashlib import sha256
from json import dumps, loads
from math import isfinite
from os import environ
from pathlib import Path
from uuid import uuid4

PLAN_SHA = '00fe47550be2140001e3d158b045ff80ff16262cf21970773d76617a03d1eb69'
UNITY_SHA = 'ed307e29ccb15b857749334da2b23e04021c6299849050d9f81d0cc7af6602e4'


def build_dumper(base, source_plan):
    data = Path(source_plan).read_bytes()
    if sha256(data).hexdigest() != PLAN_SHA:
        raise ValueError('The verified Android source role plan differs')
    plan = loads(data)
    android = plan['platforms']['android']
    pins = {'platform': 'android', 'chartId': plan['chartId'], 'unitySha256': UNITY_SHA,
            'timelineSHA256': android['timelineSHA256'], 'stageModelSHA256': android['stageModel']['sha256'],
            'stageEffectSHA256': android['stageEffect']['sha256']}
    cues = tuple(android['cueAnchors'])
    optional = environ.get('MV_CAMERA_ROLE_PRESENCE', '0')
    if optional not in ('0', '1'):
        raise ValueError('MV_CAMERA_ROLE_PRESENCE must be 0 or 1')
    adjacent = None
    if optional == '1':
        from camera_witness_role_presence import (
            CAPTURE_FILE, CAPTURE_SCHEMA, OUTCOME_FILE, OUTCOME_SCHEMA, PLAN_FILE,
            load_plan, separate_report, window_outcomes,
        )
        adjacent = load_plan(Path(source_plan).with_name(PLAN_FILE), pins, cues)

    class CameraWitnessDumper(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.camera_session = uuid4().hex
            self.camera_epoch = uuid4().hex
            self.camera_agent = None
            self.camera_inflight = None
            self.camera_seen = set()
            self.camera_errors = []
            self.camera_receipts = []
            self.role_presence_receipts = []
            self.role_presence_outcomes = []
            self.camera_last_attempt = -1.0

        def report_camera_error(self, cue, phase, error):
            if len(self.camera_errors) < 32:
                self.camera_errors.append({'ordinal': cue['clipOrdinal'], 'phase': phase,
                                           'reason': f'{type(error).__name__}: {str(error)[:200]}'})

        def close_camera(self):
            cue = self.camera_inflight
            if cue is None:
                return
            self.camera_inflight = None
            try:
                packet = self.call('mvruntimeorderwindowfinish', {})
                discovery = (packet or {}).get('discovery') or {}
                if discovery.get('eventId') != cue['eventId'] or discovery.get('source', {}).get('loadEpoch') != self.camera_epoch:
                    raise ValueError('Ambiguous source or episode in the draw report')
                if adjacent:
                    status = packet['status']
                    packet, sample = separate_report(packet, adjacent[cue['clipOrdinal']])
                    if sample is not None:
                        self.role_presence_receipts.append(sample)
                    try:
                        self.role_presence_outcomes.append(window_outcomes(status, adjacent[cue['clipOrdinal']]))
                    except (KeyError, TypeError, ValueError):
                        pass
                self.camera_receipts.append({'ordinal': cue['clipOrdinal'], 'report': packet})
            except Exception as error:
                self.report_camera_error(cue, 'finish', error)
                try:
                    self.call('mvruntimeorderwindowcancel', {})
                except Exception as cancel_error:
                    self.report_camera_error(cue, 'cancel', cancel_error)

        def after_frame(self, record):
            super().after_frame(record)
            clock = self.last_time
            if str(self.result.get('target_live')) != '12022' or not self.ever_active or not isinstance(clock, (int, float)) or not isfinite(clock):
                return
            agent = self.c['agent']()
            if agent is None:
                return
            if agent is not self.camera_agent:
                if self.camera_inflight:
                    self.report_camera_error(self.camera_inflight, 'rebind', RuntimeError('The original observer was replaced'))
                    self.camera_seen.discard(self.camera_inflight['clipOrdinal'])
                    self.camera_inflight = None
                self.camera_agent = agent
                self.camera_epoch = uuid4().hex
            if self.camera_inflight:
                cue = self.camera_inflight
                close_time = adjacent[cue['clipOrdinal']]['closeAfterCameraClock'] if adjacent else cue['primaryCapture']['timeSeconds'] + 0.3
                if self.stop_reason or clock > close_time:
                    self.close_camera()
                    # A frame-only pass has no reason to play the unused MV tail once each
                    # original window has closed. Staging still verifies the captured frames.
                    if (not self.stop_reason and len(self.camera_receipts) == len(cues)
                            and self.cfg.parts_per_interval == 0 and self.cfg.shot_max == 0):
                        self.stop('camera-windows-closed')
                return
            if self.stop_reason or clock < self.camera_last_attempt + 0.3:
                return
            for cue in cues:
                witness = cue['primaryCapture']['timeSeconds']
                ordinal = cue['clipOrdinal']
                # A missed preceding optional band still permits the ordinary arm.
                first, last = max(cue['startSeconds'] + 0.1, witness - 3.0), witness - 0.13
                if ordinal in self.camera_seen or not first <= clock < last:
                    continue
                self.camera_last_attempt = clock
                options = {**pins, 'sessionId': self.camera_session, 'loadEpoch': self.camera_epoch,
                           'observationId': uuid4().hex, 'eventId': cue['eventId'], 'anchorKey': cue['anchorKey']}
                if adjacent:
                    options['rolePresence'] = True
                try:
                    discovery = self.call('mvruntimeorderarmwindow', options)
                    if (discovery or {}).get('eventId') != cue['eventId']:
                        raise ValueError('Camera observer did not bind the requested original clip')
                    self.camera_inflight = cue
                    self.camera_seen.add(ordinal)
                except Exception as error:
                    self.report_camera_error(cue, 'arm', error)
                break

        def finish(self):
            self.close_camera()
            destination = self.evidence / 'camera1-order-1202203.json'
            payload = {'schema': 'android-display01-camera1-run/1', 'source': pins,
                       'captures': self.camera_receipts, 'errors': self.camera_errors}
            with destination.open('x') as file:
                file.write(dumps(payload, indent=2, allow_nan=False) + '\n')
            if adjacent:
                with (self.evidence / CAPTURE_FILE).open('x') as file:
                    samples = {'schema': CAPTURE_SCHEMA, 'source': pins, 'samples': self.role_presence_receipts}
                    file.write(dumps(samples, indent=2, allow_nan=False) + '\n')
                try:
                    with (self.evidence / OUTCOME_FILE).open('x') as file:
                        outcomes = {'schema': OUTCOME_SCHEMA, 'source': pins, 'outcomes': self.role_presence_outcomes}
                        file.write(dumps(outcomes, indent=2, allow_nan=False) + '\n')
                except OSError:
                    pass
            return super().finish()

    return CameraWitnessDumper
