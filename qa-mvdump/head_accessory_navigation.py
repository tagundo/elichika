"""Project diagnostics for the disposable native song navigator onto safe fields."""
import argparse
import json
from pathlib import Path
import re
import sys


TARGET = 12006
SCENES = {'Home', 'LiveMusicSelect', 'LiveMvDeckSelect', 'LiveMv', 'LiveMvCore', 'Title', 'Loading'}
TAPS = {'home-basic-live', 'home-live', 'generic-confirm', 'download-song-assets',
        'download-music-video', 'select-target-song', 'start-mv', 'open-music-video'}
SONG_STEPS = {'no-mv-control', 'song-download-control-missing', 'mv-download-label-unresponsive', 'wait-capped'}
DECK_CONTROLS = {'PlayButton', 'ButtonPlay', 'PlayMvButton', 'StageButton', 'ButtonStage', 'OriginalTab', 'CustomTab'}
STARTUP_ACTIONS = {'title-start', 'terms-agree', 'language-English', 'language-confirm',
                   'download-settings-observed', 'blocked'}
TRACE_FILES = {'native_ocr_control.py', 'native_download_driver.py', 'native_download_flow.py',
               'native_download_guard.py', 'native_download_errors.py', 'native_home_profile.py',
               'native_mv_focus.py', 'native_network_diagnostics.py', 'host_go_fixture.py',
               'resource_phases.py', 'mv_export_focus.py', 'mvdump_sampler.py', 'android_release_smoke.py'}
STARTUP_REASONS = (
    ('native settings navigation exhausted', 'settings-navigation-exhausted'),
    ('game process exited', 'game-process-exited'),
    ('fresh pairs did not agree', 'unstable-ocr'),
    ('lifetime changed', 'game-lifetime-changed'),
    ('fresh ocr action expired', 'ocr-action-expired'),
    ('without genuine login', 'login-not-observed'),
    ('lacked recent authenticated account', 'login-not-observed'),
    ('nativerundeadline', 'startup-deadline'),
    ('failed to become ready', 'fixture-readiness-timeout'),
    ('timed out', 'command-timeout'),
)
REASONS = (
    ('is listed but not playable', 'target-locked'),
    ('not in the song list', 'target-not-found'),
    ('was not the selected song', 'target-not-selected'),
    ('no hittable MV or download control', 'mv-control-unavailable'),
    ('MV Download label did not respond', 'mv-download-no-response'),
    ('differs from MV_EXPORT_LIVE', 'wrong-deck'),
)


def live_id(value):
    return value if type(value) is int and 10000 <= value < 20000 else None


def reason(value):
    return next((code for text, code in REASONS if text in str(value or '')), 'unclassified')


def scene(value):
    return value if value in SCENES else 'other'


def startup(data):
    event = data.get('event')
    if event == 'native-only-state':
        action = (data.get('action') or {}).get('kind')
        if action not in STARTUP_ACTIONS:
            return None
        login = (data.get('requests') or {}).get('/login/login')
        return {'startupAction': action, 'loginSeen': type(login) is int and login > 0}
    if event in ('qa-primary-failure', 'qa-secondary-failure'):
        kind = data.get('exception_class')
        frames = [{'file': frame['filename'], 'line': frame['line']} for frame in data.get('trace_frames') or []
                  if frame.get('filename') in TRACE_FILES and type(frame.get('line')) is int
                  and 0 < frame['line'] <= 10000]
        return {'startupFailure': event, 'exceptionClass': kind if isinstance(kind, str)
                and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', kind) else None,
                'traceFrames': frames}


def record(tag, data):
    if tag == 'UI':
        rows = [row for row in data.get('rows') or [] if isinstance(row, list) and len(row) == 3]
        target = next((row for row in rows if row[0] == TARGET), None)
        result = {'scene': scene(data.get('scene')), 'targetRow': None if target is None else
                  {'playable': target[1] is True, 'visible': target[2] is True}}
        if result['scene'] == 'LiveMvDeckSelect':
            result['controls'] = sorted(DECK_CONTROLS.intersection(data.get('buttons') or []))
        return result
    if tag == 'SONG':
        step = data.get('step')
        return {'selectedLive': live_id(data.get('current')), 'selectionBlocked': data.get('blocker') is True,
                'songStep': step if step in SONG_STEPS else None}
    if tag == 'MVSTATE':
        return {'scene': scene(data.get('scene')), 'nativeMvSceneSeen': True}
    if tag == 'DECK':
        mv = data.get('mv') or {}
        standing = mv.get('standingMemberNum')
        return {'deckLive': live_id(data.get('liveMasterId')), 'visibleStages': len(data.get('stage_texts') or []),
                'deckRoots': len(mv.get('deckRoots') or []), 'tabs': len(mv.get('deckTabGroups') or []),
                'standingMembers': standing if type(standing) is int and 0 <= standing <= 12 else None}
    if tag == 'TAP':
        route = str(data.get('reason') or '').split(':', 1)[0]
        return {'tap': route} if route in TAPS else None
    if tag == 'RESULT':
        selection = data.get('mv_selection') or {}
        music, deck = selection.get('music') or {}, selection.get('deck') or {}
        return {'reason': reason(data.get('blocked_reason')),
                'scenes': [scene(row.get('scene')) for row in (data.get('scenes') or [])[-12:]],
                'selectedLive': live_id(music.get('current')), 'deckLive': live_id(deck.get('liveMasterId'))}


def report(path):
    if path.is_file():
        document = json.loads(path.read_text())
        if document.get('status') == 'FAIL':
            error = str(document.get('error') or '').lower()
            login = (document.get('actual_client_authentication') or {}).get('successful_recent_accounts')
            yield {'startupFailureReason': next((code for term, code in STARTUP_REASONS if term in error), 'unclassified'),
                   'loginSeen': type(login) is int and login > 0,
                   'observerAttached': document.get('observer_attached') is True}
        for name in ('mv_focus', 'mv_export'):
            data = document.get(name)
            if isinstance(data, dict):
                yield record('RESULT', data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('private_log', type=Path)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    previous = {}
    with args.private_log.open('x') as private:
        for line in sys.stdin:
            private.write(line)
            tag, sep, raw = line.partition(' ')
            try:
                if sep and tag in ('@@UI', '@@SONG', '@@DECK', '@@MVSTATE', '@@TAP', '@@RESULT'):
                    parsed = record(tag[2:], json.loads(raw))
                elif line.startswith('{'):
                    tag = 'startup'
                    parsed = startup(json.loads(line))
                else:
                    continue
            except (AttributeError, TypeError, ValueError):
                continue
            if parsed and parsed != previous.get(tag):
                print('Native navigation', json.dumps(parsed), flush=True)
                previous[tag] = parsed
    for item in report(args.report):
        print('Native navigation summary', json.dumps(item), flush=True)


if __name__ == '__main__':
    main()
