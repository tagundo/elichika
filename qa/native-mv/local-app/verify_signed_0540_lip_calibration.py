"""Verify a 0540 lip calibration in the actual signed Android Original Stage."""

import argparse
from hashlib import sha256
from pathlib import Path

from PIL import Image

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, ready_tool, verify_catalog
from signed_original_post_observer import observe as observe_native
from verify_signed_0540_costume_selection import CLONE, save
from verify_signed_0540_shader_pair import paused_capture, worker_ready
from verify_signed_0540_shared_lighting import package_files
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import (
    PREVIOUS_FILE, UPDATE_FILE, WEB_PREVIEW, install_through_picker, observe, registry, seed_document,
)


# The Stage rectangle and facial close-ups match the retained H proof.
VIEWPORT = [6, 172, 1216, 532]
H_STILLS = (
    ('o', 15.550, 5, .8825, (700, 110, 781, 189)),
    ('e', 5.917, 4, 1., (795, 53, 829, 77)),
)


def capture_lips(device, pid, args, report):
    worker, _ = wait_for('the signed Original Stage worker', lambda: worker_ready(device, pid), 150)
    device.require_same_apk_uid(pid, worker)
    args.frames.mkdir(mode=0o700)

    def stable_viewport():
        previous = None

        def current():
            nonlocal previous
            ensure(device.renderer_pid(pid) == worker, 'The Original worker changed during the held lip cue')
            viewport = device.worker_viewport(pid)
            settled = viewport and viewport == previous and any(APP in window for window in device.window_focus())
            previous = viewport
            return viewport if settled else None

        return wait_for('a stable visible Stage viewport for the same worker', current, 15, interval=.2)

    with observe_native(device, worker, args.apk, args.post_observer_toolkit, args.post_observer_server,
                        held_face=True) as native:
        def controlled(operation, *values):
            if operation == 'arm':
                return native(operation, *values, 'lip-calibrated')
            return native(operation, *values)

        failures = []
        for label, seconds, index, weight, mouth in H_STILLS:
            frame = paused_capture(device, pid, args, label, CLONE, args.pack_shader, seconds, worker,
                                   stable_viewport, controlled)
            slot = index - 1
            weights = frame['face']['weights']
            frame['mouth'] = {'rect': mouth, 'expectedIndex': index, 'expectedWeight': weight,
                              'renderedBlendShapeSlot': slot, 'renderedBlendShapeWeight': weights[slot]}
            report['samples'][label] = frame
            save(args.report, report)
            ensure(frame['viewport'] == VIEWPORT, 'The calibrated preview viewport differs from the retained original')
            with Image.open(args.frames / frame['name']) as image:
                rgb = image.crop(mouth).convert('RGB')
                frame['mouth']['rgbSha256'] = sha256(rgb.tobytes()).hexdigest()
            cue = (frame['face'].get('cue') or {}).get('active') or {}
            if cue.get('index') != index or abs(cue.get('weight', -1) - weight) > .000001:
                failures.append(f'{label.upper()} actual loaded playable does not match the expected phoneme or weight')
            elif label == 'o' and (abs(cue['start'] - 15.300) > .000001 or abs(cue['duration'] - .300) > .000001):
                failures.append('O actual loaded playable is outside its original source interval')
            if abs(weights[slot] - 100 * weight) > .01:
                failures.append(f'{label.upper()} actual drawn mouth blend shape differs from the active cue')
            save(args.report, report)
        ensure(not failures, '; '.join(failures))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('apk', 'previous', 'pack', 'capture', 'report', 'frames', 'post-observer-server', 'post-observer-toolkit'):
        cli.add_argument(f'--{name}', required=True, type=Path)
    for name in ('serial', 'apk-sha256', 'previous-sha256', 'previous-catalog-sha256', 'pack-sha256',
                 'pack-catalog-sha256', 'pack-shader', 'motion-sha256'):
        cli.add_argument(f'--{name}', required=True)
    args = cli.parse_args()
    report = {'status': 'IN_PROGRESS', 'phase': 'pins', 'apkSha256': args.apk_sha256, 'samples': {}, 'trials': {}}
    try:
        previous, old_motion = package_files(args.previous, args.previous_sha256, args.previous_catalog_sha256)
        revision, new_motion = package_files(args.pack, args.pack_sha256, args.pack_catalog_sha256)
        old, new = previous['files'], revision['files']
        shared = old.keys() & new.keys()
        removed, added = old.keys() - new.keys(), new.keys() - old.keys()
        ensure(old_motion == new_motion == args.motion_sha256 and len(removed) == len(added) == 1
               and all(path.startswith('static/mvstudio_') for path in removed | added)
               and all(old[path] == new[path] for path in shared), 'The candidate changed more than the editor Timeline')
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
        args.base_apk, args.base_apk_sha256 = args.apk, args.apk_sha256
        report['phase'] = 'install-signed-apk'
        install_signed(device, args)
        uid = package_uid(device, user)
        seed_document(device, args.previous, PREVIOUS_FILE, args.previous_sha256)
        seed_document(device, args.pack, UPDATE_FILE, args.pack_sha256)
        device.run('shell', 'pm', 'grant', APP, 'android.permission.POST_NOTIFICATIONS')
        device.run('shell', 'appops', 'set', '--uid', APP, 'MANAGE_EXTERNAL_STORAGE', 'allow')
        device.run('shell', 'settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
        pid = launch_stage(device)
        jobs = set()
        registered = None
        variants = (
            ('H', PREVIOUS_FILE, previous, args.previous_sha256, args.previous_catalog_sha256),
            ('I', UPDATE_FILE, revision, args.pack_sha256, args.pack_catalog_sha256),
        )
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed Stage tools', lambda: ready_tool(admin), 105)
            for trial_name, filename, package, digest, expected_catalog in variants:
                report['phase'] = f'install-{trial_name}'
                trial = report['trials'][trial_name] = {'packageSha256': digest}
                jobs.add(install_through_picker(device, editor, root, args.capture, filename, registered, trial, jobs))
                verify_catalog(catalog(editor))
                ensure(registry(device, root) == expected_catalog and stage_motion_receipt(device, root) == new_motion,
                       'The installed catalog and native stage motion must match the exact profile')
                trial.update(catalogSha256=expected_catalog, motionSha256=new_motion,
                             files=device_hashes(device, root, package))
                registered = expected_catalog
                save(args.report, report)
            ensure(package_uid(device, user) == uid and android_user(device) == user,
                   'The Stage update changed the installed app identity')
            ensure(all(report['trials']['H']['files'][path] == report['trials']['I']['files'][path] for path in shared),
                   'The in-place Stage update changed a shared original file')
            report.update(sameAndroidUser=True, preservedFiles=len(shared), phase='sample-lips')
            observe(device, 'the original 3D Stage', label=WEB_PREVIEW, seconds=210, enabled=True)
            capture_lips(device, pid, args, report)
        report.update(status='PASS_SIGNED_0540_LIP_CALIBRATION', phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_LIP_CALIBRATION', failureType=type(error).__name__, issue=str(error)[:240])
        raise
    finally:
        save(args.report, report)


if __name__ == '__main__':
    main()
