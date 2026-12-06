"""Verify song-owned performer lighting across a signed APK and outfit upgrade."""

import argparse
from pathlib import Path
import re
import subprocess

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, pack_identity, ready_tool, verify_catalog
from verify_signed_0540_costume_selection import CLONE, costume_capability, save, select_costume
from verify_signed_0540_light_trial import CUES, pair_captures
from verify_signed_0540_shader_pair import DONOR, SNOW, capture_held_arm
from verify_signed_owned_motion_upgrade import MOTION, android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import (
    PREVIOUS_FILE, UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker, observe, registry, seed_document,
)


def package_files(path, digest, expected_catalog):
    identity = pack_identity(path, digest)
    actual, _ = declared_profile(path)
    ensure(actual == expected_catalog, 'The Android editor catalog does not match the pinned revision')
    files = dict(identity['files'])
    motion = files.pop(MOTION)
    files[f"native-stage-motion/9300001/{motion['sha256']}.bin"] = motion
    return {**identity, 'files': files}, motion['sha256']


def capture(device, pid, args, report, tag, suit, shader, cues=CUES):
    capture_held_arm(device, pid, args, report, tag, suit, shader, cues=cues)
    stage = report[tag]
    ensure(len(stage['frames']) == len(cues), f'Original Stage capture failed for {tag}: {stage["issues"]}')
    return stage


def prop_lighting(report, tag):
    matching = next(row for row in report[tag]['frames'] if row['requestedSeconds'] == 15.550)
    materials = {row['materialAsset']: row for row in matching['props']}
    ensure('nicomic_mt' in materials, 'The mounted megaphone material was absent from the original render')
    return materials


def open_revision(device, editor, args, root, name, earlier, package, expected, motion, report, jobs):
    trial = report['trials'][name]
    filename = PREVIOUS_FILE if name == 'F' else UPDATE_FILE
    jobs.add(install_through_picker(device, editor, root, args.capture, filename, earlier, trial, jobs))
    verify_catalog(catalog(editor))
    ensure(registry(device, root) == expected and stage_motion_receipt(device, root) == motion,
           'Unexpected installed catalog or stage motion receipt')
    trial.update(catalogSha256=expected, motionSha256=motion, files=device_hashes(device, root, package))
    observe(device, 'the automatic Original 3D Stage mode', label=WEB_PREVIEW, seconds=210, enabled=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('base-apk', 'apk', 'fixed-apk-resolver', 'previous', 'pack', 'capture', 'report', 'frames',
                 'post-observer-server', 'post-observer-toolkit'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    for name in ('serial', 'base-apk-sha256', 'previous-sha256', 'previous-catalog-sha256', 'previous-shader',
                 'pack-sha256', 'pack-catalog-sha256', 'pack-shader'):
        parser.add_argument(f'--{name}', required=True)
    args = parser.parse_args()
    report = {'status': 'IN_PROGRESS', 'phase': 'apk', 'baseApkSha256': args.base_apk_sha256,
              'previousPackageSha256': args.previous_sha256, 'packageSha256': args.pack_sha256,
              'trials': {'F': {}, 'G': {}}}
    try:
        previous, old_motion = package_files(args.previous, args.previous_sha256, args.previous_catalog_sha256)
        pack, motion = package_files(args.pack, args.pack_sha256, args.pack_catalog_sha256)
        shared = {path for path, value in previous['files'].items() if pack['files'].get(path) == value}
        ensure(motion != old_motion and 'assets/stages/93000301.json' in shared and len(shared) >= 6,
               'Expected a new member-light packet and preserved chart, dance and audio payloads')
        device = Device('adb', args.serial, isolated_editor=True)

        def booted():
            device.run('connect', args.serial, required=False)
            return device.run('shell', 'getprop', 'sys.boot_completed', required=False).strip() == '1'

        wait_for('the disposable ARM64 Android boot', booted, 150)
        ensure(device.platform()['abi'] == 'arm64-v8a' and device.run('shell', 'id', '-u').strip() == '0'
               and not device.run('shell', 'pm', 'path', APP, required=False).strip(), 'Expected a clean ARM64 guest')
        device.run('shell', 'wm', 'size', '1600x1200')
        device.run('shell', 'wm', 'density', '160')
        user = android_user(device)
        root = f'/data/user/{user}/{APP}/files'
        install_signed(device, args)
        uid = package_uid(device, user)
        seed_document(device, args.previous, PREVIOUS_FILE, args.previous_sha256)
        seed_document(device, args.pack, UPDATE_FILE, args.pack_sha256)
        device.run('shell', 'pm', 'grant', APP, 'android.permission.POST_NOTIFICATIONS')
        device.run('shell', 'appops', 'set', '--uid', APP, 'MANAGE_EXTERNAL_STORAGE', 'allow')
        device.run('shell', 'settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
        pid = launch_stage(device)
        jobs = set()
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed .5 Stage tools', lambda: ready_tool(admin), 105)
            report['phase'] = 'install-F-in-signed-base'
            open_revision(device, editor, args, root, 'F', None, previous,
                          args.previous_catalog_sha256, old_motion, report, jobs)
            baseline = argparse.Namespace(**{**vars(args), 'apk': args.base_apk})
            capture(device, pid, baseline, report, 'old', CLONE, args.previous_shader)
        report['phase'] = 'wait-for-exact-fixed-apk'
        save(args.report, report)
        args.apk_sha256 = subprocess.check_output(['bash', str(args.fixed_apk_resolver)], text=True, timeout=3000).strip()
        ensure(bool(re.fullmatch('[0-9a-f]{64}', args.apk_sha256)), 'The fixed signed APK digest is unavailable')
        report['apkSha256'] = args.apk_sha256
        report['phase'] = 'upgrade-apk-in-place'
        install_signed(device, args, upgrade=True)
        ensure(android_user(device) == user and package_uid(device, user) == uid
               and registry(device, root) == args.previous_catalog_sha256 and stage_motion_receipt(device, root) == old_motion
               and device_hashes(device, root, previous) == report['trials']['F']['files'],
               'The signed update did not preserve the installed directional revision')
        report['preservedFOnSameUser'] = True
        pid = launch_stage(device)
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed .6 Stage tools', lambda: ready_tool(admin), 105)
            report['phase'] = 'install-G-in-signed-upgrade'
            open_revision(device, editor, args, root, 'G', args.previous_catalog_sha256, pack,
                          args.pack_catalog_sha256, motion, report, jobs)
            capture(device, pid, args, report, 'shared', CLONE, args.pack_shader)
            report['costumeSelectionCapability'] = costume_capability(device, pid)
            for name, suit in (('stock_donor', DONOR), ('stock_snow', SNOW)):
                report['phase'] = f'choose-{name}'
                previous_worker = device.renderer_pid(pid)
                choice = report.setdefault('choices', {})[name] = {}
                select_costume(device, pid, suit, choice)
                ensure(choice['selectedSourceSuit'] == suit, 'Stage did not retain the selected stock suit')
                wait_for('the original worker for the new stock suit', lambda: device.renderer_pid(pid) not in
                         (None, previous_worker), 150)
                capture(device, pid, args, report, name, suit, args.pack_shader, cues=(15.550,))
            ensure(device_hashes(device, root, pack) == report['trials']['G']['files'],
                   'A temporary costume choice modified the installed pack')
        ensure(all(report['trials']['F']['files'][key] == report['trials']['G']['files'][key] for key in shared),
               'One of the shared declared files changed during the update')
        report['preservedFiles'] = sorted(shared)
        report['pairs'] = pair_captures(report['old'], report['shared'])
        ensure(len(report['pairs']) == len(CUES) and all(row['matched'] for row in report['pairs'].values()),
               'Original Stage camera or playhead changed between the prop lighting trials')
        report['propLighting'] = {tag: prop_lighting(report, tag) for tag in ('old', 'shared', 'stock_donor', 'stock_snow')}
        before = report['propLighting']['old']['nicomic_mt']
        for tag in ('shared', 'stock_donor', 'stock_snow'):
            after = report['propLighting'][tag]['nicomic_mt']
            ensure(after['rimIntensity'] == 0 and max(after['tint'][:3]) < .9 and before['tint'] != after['tint'],
                   'The mounted megaphone retained the previous bright prop material inputs')
        report.update(status='PASS_SIGNED_0540_SHARED_LIGHTING', phase='verified', androidUser=int(user))
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_SHARED_LIGHTING', failureType=type(error).__name__, issue=str(error)[:240])
        raise
    finally:
        save(args.report, report)


if __name__ == '__main__':
    main()
