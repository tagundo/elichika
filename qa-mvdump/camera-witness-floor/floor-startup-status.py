"""Add only fixed Floor settings-caption diagnostics to the common status."""
import argparse
import json
from pathlib import Path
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


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for field in ('evidence', 'log', 'out'):
        cli.add_argument('--'+field, required=True, type=Path)
    args = cli.parse_args()
    old = runpy.run_path(str(COMMON))
    report = old['load_report'](args.evidence/'native-only-control-report.json')
    summary = add_caption_status(old['summarize'](args.evidence, args.log), report)
    summary = add_network_status(summary, report, args.evidence)
    with args.out.open('x') as out:
        out.write(json.dumps(summary, indent=2) + '\n')
