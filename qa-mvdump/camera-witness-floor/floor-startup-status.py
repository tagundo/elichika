"""Add fixed Floor diagnostics to the common status."""
import argparse
import json
from pathlib import Path
import re
import runpy

from floor_asset_routes import ARTIFACT, read_counts

COMMON = Path(__file__).resolve().parents[1] / 'camera-witness/early-runtime-status.py'
CAPTIONS = {'fullCaption': ('full_caption', 'full download'),
            'regularLightCaption': ('light_caption', 'light download'),
            'cancelCaption': ('cancel_caption', 'cancel'), 'okCaption': ('ok_caption', 'ok')}


def add_caption_status(summary, report):
    download = summary.get('nativeDownload')
    if not isinstance(download, dict) or download.get('phase') != 'settings' or download.get('state') not in (
            'blocked-settings-caption-context', 'blocked-settings-regular-light-identity'):
        return summary
    if not isinstance(report, dict):
        return summary
    progress = report.get('native_download_progress')
    if (not isinstance(progress, dict) or progress.get('phase') != 'settings' or
            progress.get('state') != download['state'] or not isinstance(progress.get('observations'), dict)):
        return summary
    observed = progress['observations']
    captions = {}
    for public, (field, expected) in CAPTIONS.items():
        item = observed.get(field)
        value = item.get('text') if isinstance(item, dict) else None
        captions[public] = isinstance(value, str) and value.casefold() == expected
    return {**summary, 'nativeDownload': {**download, 'settingsCaptionsPresent': captions}}


def add_network_status(summary, report, evidence):
    download = summary.get('nativeDownload') or {}
    if (download.get('phase'), download.get('state'), download.get('lightConfirmed')) != (
            'download_wait', 'native-game-download-error', True):
        return summary
    counts = read_counts(report, evidence / ARTIFACT)
    return {**summary, 'networkResponses': counts if counts is not None else {'available': False}}


MUSIC_INPUT = {
    'typed-music-hit-unavailable', 'typed-music-scene-changed', 'typed-music-surface-unverified',
    'typed-music-hit-unstable', 'typed-music-target-unavailable', 'typed-music-hit-confirmed',
    'typed-music-probe-failed',
}
MUSIC_HIT_REASONS = {
    'native-bounds-unavailable',
    'native-containing-cell-mismatch',
    'native-cross-pick-unstable',
    'native-drag-plane-unavailable',
    'native-event-camera-unavailable',
    'native-input-proxy-hit-mismatch',
    'native-managed-list-unavailable',
    'native-managed-list-entry-active-state-missing',
    'native-managed-list-entry-active-vo-missing',
    'native-managed-list-entry-bounds-unreadable',
    'native-managed-list-entry-cell-outside',
    'native-managed-list-entry-geometry-unreadable',
    'native-managed-list-entry-index-missing',
    'native-managed-list-entry-null',
    'native-managed-list-entry-rect-duplicate',
    'native-managed-list-entry-rect-missing',
    'native-managed-list-entry-rect-outside',
    'native-managed-list-entry-unreadable',
    'native-managed-list-layout-unproved',
    'native-managed-list-missing',
    'native-managed-list-scan-incomplete',
    'native-managed-list-storage-incomplete',
    'native-model-or-proxy-unavailable',
    'native-music-probe-error',
    'native-point-conversion-failed',
    'native-point-outside-viewport',
    'native-proof-host-refused',
    'native-proof-missing',
    'native-proxy-inactive',
    'native-raycast-unavailable',
    'native-reason-unclassified',
    'native-row-unbound',
    'native-scene-unavailable',
    'native-scroll-owner-unavailable',
    'native-seed-point-outside-viewport',
    'native-seed-proxy-unavailable',
    'native-viewport-unavailable',
    'native-viewport-camera-unavailable',
    'native-xy-boundary',
}
MUSIC_ROW = {'missing', 'ambiguous', 'unplayable', 'hidden', 'eligible'}
MUSIC_CENTER = {
    'floor-center-owner-unverified', 'floor-center-surface-unverified', 'floor-center-view-unverified',
    'floor-center-view-unstable', 'floor-center-already-centered', 'floor-center-scroll-issued',
    'floor-center-clipped-scroll-issued', 'floor-center-deadline-expired', 'floor-center-probe-or-scroll-failed',
}
CAPTURE_REASONS = {
    'floor-music-row-ambiguous', 'floor-music-adjustment-unresolved',
    'floor-music-selection-unconfirmed', 'floor-music-search-expired',
    'original target Live scene was not reached',
}
BLOCKERS = (
    (r'Song 10006 is listed but not playable \(IsPlayable=(False|None)\)', 'song-not-playable'),
    (r'Song 10006 not in the song list after \d{1,4} search steps \(\d{1,4} songs seen, \d{1,4} steps without a new one\)',
     'song-not-found'),
    (r'Song 10006: the MV Download label did not respond to 3 taps', 'mv-download-unresponsive'),
    (r'Song 10006 selected but no hittable MV or download control \(\d{1,4} loops\)', 'mv-control-unavailable'),
    (r'MV deck LiveMasterId \d{1,6} differs from MV_EXPORT_LIVE 10006', 'wrong-mv-deck'),
)


def add_navigation_status(summary, report):
    focus = report.get('mv_export') if isinstance(report, dict) else None
    if not isinstance(focus, dict) or type(focus.get('target_live')) is not int or focus['target_live'] != 10006:
        return summary
    public = {}
    selection = focus.get('mv_selection')
    if isinstance(selection, dict):
        for key in ('music', 'deck'):
            result = selection.get(key)
            if isinstance(result, dict) and type(result.get('verified')) is bool:
                public[key+'Verified'] = result['verified']
        state, status = selection.get('floorNavigation'), selection.get('musicInputStatus')
        if isinstance(state, dict):
            row = state.get('targetRow')
            if isinstance(row, str) and row in MUSIC_ROW:
                public['targetRow'] = row
            for key in ('targetSelected', 'controllerPresent', 'blockerClear', 'searchMoved'):
                if type(state.get(key)) is bool:
                    public[key] = state[key]
        if isinstance(status, str) and status in MUSIC_INPUT:
            public['musicInputStatus'] = status
        reasons = selection.get('musicHitReasons')
        if isinstance(reasons, list) and 1 <= len(reasons) <= 3 and all(
                isinstance(reason, str) and reason in MUSIC_HIT_REASONS for reason in reasons):
            public['musicHitReasons'] = reasons
        center = selection.get('musicCenterStatus')
        if isinstance(center, str) and center in MUSIC_CENTER:
            public['musicCenterStatus'] = center
    blocker = focus.get('blocked_reason')
    if isinstance(blocker, str) and len(blocker) <= 200:
        for pattern, reason in BLOCKERS:
            if re.fullmatch(pattern, blocker):
                public['blocker'] = reason
                break
    capture = focus.get('early_camera_capture')
    if (isinstance(capture, dict) and capture.get('case') == 'floor4774' and capture.get('status') == 'unavailable'
            and capture.get('window') in ('floor-bounds-4774', 'floor-shot46-range', 'floor-shot46-sort-only')):
        reason = capture.get('reason')
        if isinstance(reason, str) and reason in CAPTURE_REASONS:
            public['captureStop'] = ('target-mv-not-reached' if reason == 'original target Live scene was not reached'
                                     else reason)
        if focus.get('status') == 'EARLY_CAPTURE_FAILED':
            summary = {**summary, 'mvStatus': 'early-capture-failed'}
            if report.get('status') == 'EARLY_CAPTURE_FAILED':
                summary['nativeStatus'] = 'early-capture-failed'
    return {**summary, 'floorNavigation': public} if public else summary


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for field in ('evidence', 'log', 'out'):
        cli.add_argument('--'+field, required=True, type=Path)
    args = cli.parse_args()
    old = runpy.run_path(str(COMMON))
    report = old['load_report'](args.evidence/'native-only-control-report.json')
    summary = add_caption_status(old['summarize'](args.evidence, args.log), report)
    summary = add_network_status(summary, report, args.evidence)
    summary = add_navigation_status(summary, report)
    with args.out.open('x') as out:
        out.write(json.dumps(summary, indent=2) + '\n')
