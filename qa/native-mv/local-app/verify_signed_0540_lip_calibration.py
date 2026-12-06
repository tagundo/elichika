"""Observe 0540 same-vowel Timeline joins in the actual signed Android Original Stage."""

import argparse
from pathlib import Path

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, ready_tool, verify_catalog
from signed_original_post_observer import observe as observe_native
from verify_signed_0540_costume_selection import CLONE, save
from verify_signed_0540_shader_pair import matrix_delta, paused_capture, worker_ready
from verify_signed_0540_shared_lighting import package_files
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import (
    PREVIOUS_FILE, UPDATE_FILE, WEB_PREVIEW, install_through_picker, observe, registry, seed_document,
)


VIEWPORT = [6, 172, 1216, 532]
# Time, interval start and length, native vowel index, clip strength, fade length, seam-side endpoints.
STILLS = {
    'a-before-seam': (46.000, 45.600, .450, 1, 1., .100, (0., 1.)),
    'a-at-seam': (46.050, 46.050, .450, 1, 1., .100, (1., 0.)),
    'a-after-seam': (46.100, 46.050, .450, 1, 1., .100, (1., 0.)),
    'o-at-seam': (39.000, 39.000, .600, 5, 1., .100, (1., 0.)),
    'isolated-o': (15.350, 15.300, .300, 5, 1., .100, (0., 0.)),
    'short-e': (88.850, 88.800, .150, 4, 1., .075, (0., 0.)),
    'i-small': (90.075, 90.000, .150, 2, .4803529943, .075, (0., 0.)),
}


def capture_lips(device, pid, args, samples, report, trial_name):
    worker, _ = wait_for('the signed Original Stage worker', lambda: worker_ready(device, pid), 150)
    device.require_same_apk_uid(pid, worker)
    args.frames.mkdir(mode=0o700, exist_ok=True)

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

        for name, (seconds, *_) in STILLS.items():
            frame = paused_capture(device, pid, args, f'{trial_name}-{name}', CLONE, args.pack_shader, seconds,
                                   worker, stable_viewport, controlled)
            samples[name] = frame
            save(args.report, report)


def mix(first, last, position):
    x = max(0., min(1., position))
    return first + (last - first) * x * x * (3 - 2 * x)


def compare_lips(report):
    comparisons = report['comparisons'] = {}
    failures = []
    for name, (seconds, start, duration, index, strength, fade, endpoints) in STILLS.items():
        before, after = (report['samples'][version][name] for version in ('baseline', 'seam'))
        delta = matrix_delta(before['camera'], after['camera'])
        matched = (before['viewport'] == after['viewport'] == VIEWPORT
                   and before['clock']['audioMs'] == after['clock']['audioMs'] == round(seconds * 1000)
                   and abs(before['renderedSeconds'] - seconds) <= .002
                   and abs(after['renderedSeconds'] - seconds) <= .002
                   and max(delta.values()) <= .004)
        slot = index - 1
        pair = comparisons[name] = {'matchedCameraAndClock': matched, 'cameraDelta': delta, 'mouthSlot': slot}
        if not matched:
            failures.append(f'{name}: camera, viewport, or clock differs')
        for trial, frame, (in_start, out_end) in zip(('baseline', 'seam'), (before, after), ((0., 0.), endpoints), strict=True):
            face = frame['face']
            lane = face.get('cue') or {}
            cue = lane.get('active') or {}
            envelope = cue.get('envelope') or {}
            case = f'{name} {trial}'
            durations = [envelope.get(key) for key in ('mixInDuration', 'mixOutDuration')]
            if all(isinstance(value, (int, float)) and 0 < value <= fade + .000001 for value in durations):
                effective_in, effective_out = durations
            else:
                failures.append(f'{case}: native effective ease duration was not observed')
                effective_in = effective_out = fade
            # Unity can shorten the effective mix on a short cue even while both serialized eases stay intact.
            expected_in = mix(in_start, 1., (seconds - start) / effective_in)
            expected_out = mix(1., out_end, (seconds - start - duration + effective_out) / effective_out)
            target = strength * expected_in * expected_out * 100.
            drawn = face['weights'][slot]
            pair[trial] = {'drawnWeight': drawn, 'expectedWeight': target, 'expectedMixIn': expected_in,
                           'expectedMixOut': expected_out, 'nativeMixDurations': durations}
            if not lane.get('trackEnabled'):
                failures.append(f'{case}: native lip lane was not observed enabled')
            if (cue.get('index') != index or abs(cue.get('start', -1.) - start) > .000001
                    or abs(cue.get('duration', -1.) - duration) > .000001
                    or abs(cue.get('weight', -1.) - strength) > .000001):
                failures.append(f'{case}: active native cue has unexpected source time, vowel or weight')
            if (abs(envelope.get('easeIn', -1.) - fade) > .000001 or abs(envelope.get('easeOut', -1.) - fade) > .000001
                    or envelope.get('blendIn') != -1 or envelope.get('blendOut') != -1):
                failures.append(f'{case}: native ease durations differ')
            expected_in_keys = [[0, in_start, 0, 0, 0], [1, 1, 0, 0, 0]]
            expected_out_keys = [[0, 1, 0, 0, 0], [1, out_end, 0, 0, 0]]
            if envelope.get('curveIn') != expected_in_keys or envelope.get('curveOut') != expected_out_keys:
                failures.append(f'{case}: loaded native smoothstep keys differ or were unreadable')
            if abs(envelope.get('mixIn', -1.) - expected_in) > .005 or abs(envelope.get('mixOut', -1.) - expected_out) > .005:
                failures.append(f'{case}: engine ease evaluation differs')
            if drawn is None or abs(drawn - target) > .3:
                failures.append(f'{case}: actual drawn mouth differs')
        if pair['baseline']['nativeMixDurations'] != pair['seam']['nativeMixDurations']:
            failures.append(f'{name}: the update changed the native effective ease durations')
        if endpoints == (0., 0.):
            control_a, control_b = ((frame['face'].get('cue') or {}).get('active') for frame in (before, after))
            if control_a is None or control_a != control_b or pair['baseline']['drawnWeight'] != pair['seam']['drawnWeight']:
                failures.append(f'{name}: untouched native control changed')
    return failures


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('apk', 'previous', 'pack', 'capture', 'report', 'frames', 'post-observer-server', 'post-observer-toolkit'):
        cli.add_argument(f'--{name}', required=True, type=Path)
    for name in ('serial', 'apk-sha256', 'previous-sha256', 'previous-catalog-sha256', 'pack-sha256',
                 'pack-catalog-sha256', 'pack-shader', 'motion-sha256'):
        cli.add_argument(f'--{name}', required=True)
    args = cli.parse_args()
    report = {'status': 'IN_PROGRESS', 'phase': 'pins', 'apkSha256': args.apk_sha256, 'samples': {'baseline': {}, 'seam': {}}, 'trials': {}}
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
            ('baseline', PREVIOUS_FILE, previous, args.previous_sha256, args.previous_catalog_sha256),
            ('seam', UPDATE_FILE, revision, args.pack_sha256, args.pack_catalog_sha256),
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
                report['phase'] = f'sample-{trial_name}-lips'
                observe(device, 'the original 3D Stage', label=WEB_PREVIEW, seconds=210, enabled=True)
                capture_lips(device, pid, args, report['samples'][trial_name], report, trial_name)
            ensure(package_uid(device, user) == uid and android_user(device) == user,
                   'The Stage update changed the installed app identity')
            ensure(all(report['trials']['baseline']['files'][path] == report['trials']['seam']['files'][path] for path in shared),
                   'The in-place Stage update changed a shared original file')
            report.update(sameAndroidUser=True, preservedFiles=len(shared), phase='compare-lips')
            failures = compare_lips(report)
            report['sampleIssues'] = failures
            ensure(not failures, ', '.join(failures))
        report.update(status='PASS_SIGNED_0540_LIP_SEAM', phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_LIP_SEAM', failureType=type(error).__name__, issue=str(error)[:240])
        raise
    finally:
        save(args.report, report)


if __name__ == '__main__':
    main()
