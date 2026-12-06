#!/usr/bin/env python3
"""Verify the MV stage-motion upgrade across two exact, signed Android APKs."""
import argparse
import json
from pathlib import Path
import re

from capture_signed_original_stage import capture_original, worker_ready
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, installed_apk, pack_identity, ready_tool, verify_catalog
from verify_signed_stage_document_picker import (PREVIOUS_FILE, UPDATE_FILE, WEB_PREVIEW, declared_profile,
    install_through_picker, observe, registry, seed_document, select, tap, tree, visible_controls)

MOTION = 'native-stage-motion/9300001.bin'
OLD_MOTION = '8cce03b0ee2bbb782c6d1608fc5a3327228025c9e59cb6e7ed03a2e73b2d2058'


def android_user(device):
    user = device.run('shell', 'cmd', 'activity', 'get-current-user').strip()
    ensure(user.isdecimal(), 'Android did not report the current user')
    return user


def package_uid(device, user):
    raw = device.run('shell', 'cmd', 'package', 'list', 'packages', '-U', '--user', user, APP)
    matches = re.findall(rf'^package:{re.escape(APP)} uid:(\d+)$', raw, re.MULTILINE)
    ensure(len(matches) == 1, 'Android did not report the signed app UID')
    return int(matches[0])


def launch_stage(device):
    device.launch_editor()
    pid = wait_for('the production Elichika activity', device.pid, 80)
    point = wait_for('the Android 3D MV tab', device.tab_position, 120)
    device.run('shell', 'input', 'tap', *map(str, point))
    return pid


def install_signed(device, args, *, upgrade=False):
    apk, digest = (args.apk, args.apk_sha256) if upgrade else (args.base_apk, args.base_apk_sha256)
    flags = ('-r',) if upgrade else ()
    device.run('install', *flags, '--abi', 'arm64-v8a', '--no-streaming', str(apk), timeout=180)
    installed_apk(device, digest)


def write_report(path, data):
    path.write_text(json.dumps(data, allow_nan=False) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    for name in ('base-apk', 'apk', 'previous', 'pack'):
        parser.add_argument(f'--{name}', required=True, type=Path)
        parser.add_argument(f'--{name}-sha256', required=True)
    for name in ('capture', 'report', 'frames', 'post-observer-server', 'post-observer-toolkit'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    parser.add_argument('--directional-shader', required=True)
    args = parser.parse_args()
    ensure(re.fullmatch(r'Elichika/Member/elichika_mv_suit_93000_1_[0-9a-f]{16}', args.directional_shader) is not None,
           'Invalid scoped D shader')
    report = {'status':'IN_PROGRESS','phase':'pins','baselineApkSha256':args.base_apk_sha256,'apkSha256':args.apk_sha256,
              'previousPackageSha256':args.previous_sha256,'packageSha256':args.pack_sha256,'trials':{}}
    device = None
    try:
        older = pack_identity(args.previous, args.previous_sha256)
        new = pack_identity(args.pack, args.pack_sha256)
        old_catalog, _ = declared_profile(args.previous)
        new_catalog, predecessors = declared_profile(args.pack)
        ensure(isinstance(predecessors, list) and old_catalog in {entry['sha256'] for entry in predecessors},
               'The current editor catalog must explicitly recognize the failing predecessor')
        old_motion, new_motion = (pack['files'][MOTION] for pack in (older, new))
        ensure(old_motion['sha256'] == OLD_MOTION and old_motion['sha256'] != new_motion['sha256'],
               'The regression must install the differing exact historical native-stage motion bytes')
        report.update(nativeMotionPath=MOTION, expectedPreviousMotion=old_motion, expectedUpdatedMotion=new_motion)

        device = Device('adb', args.serial, isolated_editor=True)
        def booted():
            device.run('connect', args.serial, required=False)
            return device.run('shell', 'getprop', 'sys.boot_completed', required=False).strip() == '1'

        wait_for('disposable ARM64 Android boot', booted, 150)
        ensure(device.platform()['abi']=='arm64-v8a' and device.run('shell','id','-u').strip()=='0'
               and not device.run('shell','pm','path',APP,required=False).strip(), 'Expected a clean disposable ARM64 guest')
        device.run('shell', 'wm', 'size', '1600x1200')
        device.run('shell', 'wm', 'density', '160')
        user = android_user(device)
        root = f'/data/user/{user}/{APP}/files'
        report['phase'] = 'baseline-apk'
        install_signed(device, args)
        original_uid = package_uid(device, user)
        seed_document(device, args.previous, PREVIOUS_FILE, args.previous_sha256)
        seed_document(device, args.pack, UPDATE_FILE, args.pack_sha256)
        device.run('shell','pm','grant',APP,'android.permission.POST_NOTIFICATIONS')
        device.run('shell','appops','set','--uid',APP,'MANAGE_EXTERNAL_STORAGE','allow')
        device.run('shell','settings','put','secure','immersive_mode_confirmations','confirmed')
        pid = launch_stage(device)
        jobs = set()
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed baseline Stage tools', lambda:ready_tool(admin), 105)
            ensure(not catalog(editor) and registry(device, root) is None, 'The baseline already has an installed 0540')
            for label, filename, before, conflict in (('predecessor', PREVIOUS_FILE, None, False),
                                                       ('legacy-conflict', UPDATE_FILE, old_catalog, True)):
                report['phase'] = label
                trial = report['trials'][label] = {}
                job = install_through_picker(device, editor, root, args.capture, filename, before, trial, jobs,
                                             expect_motion_conflict=conflict)
                jobs.add(job)
                device.require_pid(pid)
                ensure(registry(device, root)==old_catalog, 'The predecessor catalog was lost before the APK upgrade')
                verify_catalog(catalog(editor))
                files = device_hashes(device, root, older)
                ensure(files[MOTION] == old_motion['sha256'], 'The legacy path damaged the installed motion')
                trial.update(catalogSha256=old_catalog,motionSha256=files[MOTION])
                if not conflict:
                    observe(device, 'the predecessor Original toolbar', label=WEB_PREVIEW, seconds=210, enabled=True)
                    worker, _ = wait_for('the predecessor Original renderer', lambda:worker_ready(device, pid), 185, interval=1)
                    device.require_same_apk_uid(pid, worker)
                    trial['nativeOriginalOpened'] = True
                write_report(args.report, report)

        report['phase'] = 'upgrade-apk-in-place'
        install_signed(device, args, upgrade=True)
        ensure(android_user(device)==user and package_uid(device, user)==original_uid,
               'The in-place upgrade changed Android user/app identity')
        ensure(registry(device,root)==old_catalog and device_hashes(device,root,older)[MOTION]==old_motion['sha256'],
               'The in-place APK update erased the old MV revision or native motion')
        report['legacyStatePreservedAcrossApkUpgrade'] = True
        pid = launch_stage(device)
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed fixed Stage tools', lambda:ready_tool(admin), 105)
            verify_catalog(catalog(editor))
            installed_files = None
            for label, before in (('upgrade', old_catalog), ('retry', new_catalog)):
                report['phase'] = label
                trial = report['trials'][label] = {}
                job = install_through_picker(device, editor, root, args.capture, UPDATE_FILE, before, trial, jobs)
                jobs.add(job)
                device.require_pid(pid)
                ensure(registry(device,root)==new_catalog, 'The corrected pack was not registered')
                verify_catalog(catalog(editor))
                files = device_hashes(device, root, new)
                ensure(files[MOTION]==new_motion['sha256'], 'Original Stage did not replace the old signed motion bytes')
                if installed_files is not None:
                    ensure(files==installed_files, 'Unchanged retry did not preserve the installed D revision')
                    report['idempotentMotionAndFiles'] = True
                installed_files = files
                trial.update(catalogSha256=new_catalog,motionSha256=files[MOTION])
                write_report(args.report, report)
            report['phase'] = 'reopen-original-after-upgrade'
            observe(device, 'the updated original-mode Stage', label=WEB_PREVIEW, seconds=210, enabled=True)
            report['nativeOriginal'] = capture_original(device, pid, args.frames, tree, select, tap,
                post_observer=(args.apk,args.post_observer_toolkit,args.post_observer_server),
                shot_prefix='upgrade',actor_suit=1000930001,actor_shader=args.directional_shader)
        report.update(status='PASS_SIGNED_OWNED_MOTION_UPGRADE',phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_OWNED_MOTION_UPGRADE',failureType=type(error).__name__)
        if device and report['phase'] in {'predecessor','legacy-conflict','upgrade','retry','reopen-original-after-upgrade'}:
            try:
                report['visibleControls'] = visible_controls(device)
            except RuntimeError:
                pass
        raise
    finally:
        write_report(args.report, report)


if __name__ == '__main__':
    main()
