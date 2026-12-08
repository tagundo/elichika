"""Capture reviewed Daring!! stage cues on the exact signed Android Original engine."""

import argparse
from functools import partial
from importlib import import_module
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode

from checklist_walkthrough import TARGET, inspect_review
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import EDITOR_HEADERS, device_hashes, forwarded, json_request, ready_tool, request
from verify_signed_0540_material_upgrade import startup_diagnostics
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, package_uid
import verify_signed_stage_document_picker as picker


read_pins = import_module('native-song-pins').read_pins
APK_SHA256 = 'cf8c81d6bb0cf93341ebc7823473fbca45896373e7d92bc17c27813d9ab3a536'


def finish_install(port, job, *, stage_open, receipt, pins):
    ensure(stage_open and re.fullmatch(r'[a-f0-9]{12}', job), 'Unexpected normal Stage installer job')
    receipt.update(job=job, progress=[], logs=[])
    route = {key: pins[key] for key in ('target', 'liveId', 'assetId', 'pickerStageId', 'nativeDifficultyId')}
    route.update(region='gl', platform='android')
    deadline = time.monotonic() + 180
    with request(port, f'/api/jobs/{job}/events', timeout=12, headers=EDITOR_HEADERS) as stream:
        ensure(stream.status == 200 and stream.getheader('Content-Type', '').startswith('text/event-stream'),
               'Missing Stage installer event stream')
        while time.monotonic() < deadline:
            line = stream.readline(16385)
            ensure(line and len(line) <= 16384, 'The Stage installer event stream ended early')
            if not line.startswith(b'data: '):
                continue
            event = json.loads(line[6:])
            kind = event.get('type')
            if kind == 'progress':
                receipt['progress'].append([event['done'], event['total']])
            elif kind == 'installed-mv':
                ensure('installedMv' not in receipt, 'Stage reported multiple installed MV routes')
                receipt['installedMv'] = event['installedMv']
            elif kind == 'done':
                receipt.update(status=event['status'], summary=event['summary'])
                ensure(receipt['status'] == 'done', 'The normal Stage install did not complete')
                selection = receipt.get('installedMv') or {}
                ensure(all(selection.get(key) == value for key, value in route.items())
                       and receipt['progress'][-1:] == [[1, 1]], 'The installed Stage route differs from the exact pack')
                return
    raise RuntimeError('The normal Stage installer timed out')


def catalog_selection(editor, pins):
    query = urlencode(dict(region='gl', platform='android', native=1, search=pins['liveId']))
    data = json_request(editor, '/api/mv-studio/catalog?' + query)
    songs = [song for song in data['songs'] if song['id'] == pins['liveId']]
    ensure(data['region'] == 'gl' and data['platform'] == 'android' and len(songs) == 1 and songs[0]['inMvList'],
           'The native picker cannot find the installed song')
    identity = dict(id=pins['assetId'], nativeDifficultyId=pins['nativeDifficultyId'], source='mv')
    ensure(any(all(row.get(key) == value for key, value in identity.items()) for row in songs[0]['variants']),
           'The native picker did not resolve the exact 3D asset and difficulty')


def worker_ready(device, editor, live):
    worker = device.renderer_pid(editor)
    if not worker:
        return None
    log = device.run('logcat', '-d', '-b', 'main', f'--pid={worker}', '-t', '3500', '-v', 'brief', '-s',
                     'ElichikaNativeMV:I', 'Unity:W', timeout=12, required=False)
    if not re.search(rf'MV_EDITOR SCENE_READY GL live {live}\b', log + device.native_mv_log(editor)):
        return None
    if not all(device.original_engine(editor).values()):
        return None
    if set(device.original_mappings(worker)) != {'libunity.so', 'libil2cpp.so'}:
        return None
    viewport = device.worker_viewport(editor)
    return (worker, viewport) if viewport else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('apk', 'pack', 'pins', 'report', 'capture', 'frames', 'post-observer-server', 'post-observer-toolkit', 'signed-input'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    for name in ('apk-sha256', 'pack-sha256', 'source-song', 'serial'):
        parser.add_argument(f'--{name}', required=True)
    parser.add_argument('--stage-pack', required=True)
    parser.add_argument('--stage-sha256', required=True)
    parser.add_argument('--stage-bytes', type=int, required=True)
    args = parser.parse_args()
    report = {'status': 'IN_PROGRESS', 'phase': 'archive', 'apkSha256': args.apk_sha256, 'install': {}, 'playback': {}}
    device = pid = None
    try:
        signed = json.loads(args.signed_input.read_text())
        ensure(args.apk_sha256 == signed['apkSha256'] == APK_SHA256 and signed['run'] == 48078307559
               and signed['reusedHost']['run'] == 48070870067,
               'The APK or its previously audited host differs from the pinned signed candidate')
        report['signedCandidate'] = signed
        observer_pins = json.loads(args.pins.read_text())
        pins = read_pins(args.pack, args.pack_sha256, args.source_song, 'standalone',
                         duration_seconds=observer_pins['durationSeconds'])
        ensure(0 < TARGET < pins['durationSeconds'], 'The review checkpoint is outside the exact soundtrack')
        ensure(pins == observer_pins and pins['profiles'] == ['standalone'],
               'The native observer or Stage file-open target differs from the exact single-profile archive')
        stage_pack = f'static/{args.stage_pack}'
        stage = {'bytes': args.stage_bytes, 'sha256': args.stage_sha256}
        ensure(pins['stagePack'] == stage_pack and pins['files'].get(stage_pack) == stage,
               'The package catalog does not bind the exact staged native stage bundle')
        report['target'] = {key: pins[key] for key in ('sourceSongId', 'liveId', 'assetId', 'nativeDifficultyId',
                           'memberId', 'suitId', 'stageMasterId', 'durationSeconds', 'catalogSha256', 'packageSha256', 'stagePack')}
        report['target']['stageBundle'] = stage
        device = Device('adb', args.serial, isolated_editor=True)

        def booted():
            device.run('connect', args.serial, required=False)
            return device.run('shell', 'getprop', 'sys.boot_completed', required=False).strip() == '1'

        wait_for('the disposable ARM64 device', booted, 150)
        ensure(device.platform()['abi'] == 'arm64-v8a' and device.run('shell', 'id', '-u').strip() == '0'
               and not device.run('shell', 'pm', 'path', APP, required=False).strip(), 'Expected a clean rooted Android guest')
        device.run('shell', 'wm', 'size', '1600x1200')
        device.run('shell', 'wm', 'density', '160')
        user = android_user(device)
        root = f'/data/user/{user}/{APP}/files'
        args.base_apk, args.base_apk_sha256 = args.apk, args.apk_sha256
        report['phase'] = 'install-signed-apk'
        install_signed(device, args)
        uid = package_uid(device, user)
        filename = f'sifac-{args.source_song}.sifasmv'
        picker.seed_document(device, args.pack, filename, pins['packageSha256'])
        device.run('shell', 'pm', 'grant', APP, 'android.permission.POST_NOTIFICATIONS')
        device.run('shell', 'appops', 'set', '--uid', APP, 'MANAGE_EXTERNAL_STORAGE', 'allow')
        device.run('shell', 'settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
        pid = launch_stage(device)
        # The existing Stage chooser's registry probe selects a single QA song.
        picker.LIVE = pins['liveId']
        picker.finish_install = partial(finish_install, pins=pins)
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed Stage entry point', lambda: ready_tool(admin), 105)
            report['phase'] = 'normal-file-open'
            picker.install_through_picker(device, editor, root, args.capture, filename, None, report['install'], set())
            ensure(picker.registry(device, root) == pins['catalogSha256'], 'Android did not install the exact native catalog')
            catalog_selection(editor, pins)
            report['install']['verifiedFiles'] = device_hashes(device, root, pins)
            report['phase'] = 'first-native-frame'
            picker.observe(device, 'the actual Original engine mode', label=picker.WEB_PREVIEW, seconds=210, enabled=True)
            worker, viewport = wait_for('the source song in the signed Unity worker',
                                        lambda: worker_ready(device, pid, pins['liveId']), 175)
            device.require_same_apk_uid(pid, worker)
            report['phase'] = 'native-checklist-tap-and-capture'
            inspect_review(device, pid, worker, root, args, pins, report['playback'])
        ensure(package_uid(device, user) == uid and android_user(device) == user and device.pid() == pid,
               'The signed Android owner or account changed during playback')
        report.update(status='PASS_0510_SIGNED_DARING_RESTORATION_CAPTURE', phase='finished')
    except Exception as error:
        report.update(status='FAIL_0510_SIGNED_DARING_RESTORATION_CAPTURE', failureType=type(error).__name__, issue=str(error)[:300])
        if device and pid:
            report['lastNativeState'] = startup_diagnostics(device, pid)
        raise
    finally:
        args.report.write_text(json.dumps(report, allow_nan=False))


if __name__ == '__main__':
    main()
