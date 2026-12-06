"""Verify corrected 0540 gaze targets in the signed Android Original Stage."""

import argparse
import math
from pathlib import Path

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, ready_tool, verify_catalog
from signed_original_post_observer import observe as observe_native
from verify_signed_0540_costume_selection import CLONE, save
from verify_signed_0540_material_upgrade import changed_payloads, startup_diagnostics
from verify_signed_0540_shader_pair import matrix_delta, paused_capture, project_face, worker_ready
from verify_signed_0540_shared_lighting import package_files
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import (
    PREVIOUS_FILE, UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker, observe, registry, seed_document,
)


# Each row pins one exact pause point, both targets, and the source interval.
# The camera control has its exact registered timing compared between both arms.
STILLS = {
    'upper-right': (18.950, None, 36, 18.7833333333, 19.8666666667),
    'up': (42.150, None, 31, 40.900, 43.400),
    'left': (76.100, 34, 33, 75.600, 76.650),
    'camera-control': (90.075, 21, 21, None, None),
}


def capture(device, pid, args, report, tag):
    worker, _ = wait_for('the signed Original Stage worker', lambda: worker_ready(device, pid), 150)
    device.require_same_apk_uid(pid, worker)
    args.frames.mkdir(mode=0o700, exist_ok=True)

    def stable_viewport():
        previous = None

        def current():
            nonlocal previous
            ensure(device.renderer_pid(pid) == worker, 'The Original worker changed during a held gaze pose')
            viewport = device.worker_viewport(pid)
            settled = viewport and viewport == previous and any(APP in window for window in device.window_focus())
            previous = viewport
            return viewport if settled else None

        return wait_for('the same visible native Stage viewport', current, 15, interval=.2)

    with observe_native(device, worker, args.apk, args.post_observer_toolkit, args.post_observer_server,
                        held_face=True) as native:
        def controlled(operation, *values):
            return native(operation, *values, None, False, True) if operation == 'arm' else native(operation, *values)

        for name, (seconds, *_) in STILLS.items():
            frame = paused_capture(device, pid, args, f'{tag}-{name}', CLONE, args.pack_shader, seconds,
                                   worker, stable_viewport, controlled)
            report['samples'][tag][name] = frame
            save(args.report, report)
    return worker


def quaternion_delta(first, second):
    if not first or not second or len(first) != 4 or len(second) != 4:
        return None
    magnitude = math.hypot(*first) * math.hypot(*second)
    if magnitude == 0:
        return None
    cosine = abs(sum(a * b for a, b in zip(first, second, strict=True))) / magnitude
    return math.degrees(2 * math.acos(min(cosine, 1.)))


def pose_delta(first, second):
    pairs = {}
    for name in ('leftEye', 'rightEye', 'eyeRoot'):
        a, b = first.get(name), second.get(name)
        if not a or not b:
            continue
        p, q = a.get('localPosition'), b.get('localPosition')
        pairs[name] = {'localRotationDegrees': quaternion_delta(a.get('localRotation'), b.get('localRotation')),
                       'localPositionDelta': math.dist(p, q) if p and q else None}
    return pairs


def compare_gaze(report):
    comparisons, issues = {}, []
    for name, (seconds, old_target, new_target, start, stop) in STILLS.items():
        before, after = (report['samples'][tag][name] for tag in ('baseline', 'candidate'))
        delta = matrix_delta(before['camera'], after['camera'])
        matched = (before['viewport'] == after['viewport']
                   and before['clock']['audioMs'] == after['clock']['audioMs'] == round(seconds * 1000)
                   and all(abs(frame['renderedSeconds'] - seconds) <= .002 for frame in (before, after))
                   and max(delta.values()) <= .004)
        observed = []
        for tag, frame, target in (('baseline', before, old_target), ('candidate', after, new_target)):
            lane = frame.get('gaze') or {}
            active = lane.get('active')
            observed.append(active)
            if not lane.get('trackEnabled') or (active is None) != (target is None):
                issues.append(f'{name} {tag}: active gaze lane differs from the native expectation')
                continue
            if active is not None:
                if active.get('target') != target or active.get('weight') != 1.:
                    issues.append(f'{name} {tag}: native gaze target or weight differs')
                if start is not None and (abs(active['start'] - start) > .000002
                                         or abs(active['start'] + active['duration'] - stop) > .000002):
                    issues.append(f'{name} {tag}: loaded gaze interval differs from SIFAC')
        if not matched:
            issues.append(f'{name}: signed Original Stage camera, clock, or viewport differs')
        if name == 'camera-control' and observed[0] != observed[1]:
            issues.append('The shared native camera gaze clip changed')
        comparisons[name] = {'matchedCameraAndClock': matched, 'cameraDelta': delta,
                             'baselineTarget': observed[0]['target'] if observed[0] else None,
                             'candidateTarget': observed[1]['target'] if observed[1] else None,
                             'eyePoseDelta': pose_delta(before.get('eyePose') or {}, after.get('eyePose') or {}),
                             'faceRoi': project_face(after, after['viewport'])}
    return comparisons, issues


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('apk', 'previous', 'pack', 'capture', 'report', 'frames', 'post-observer-server', 'post-observer-toolkit'):
        cli.add_argument(f'--{name}', required=True, type=Path)
    for name in ('serial', 'apk-sha256', 'previous-sha256', 'previous-catalog-sha256', 'pack-sha256',
                 'pack-catalog-sha256', 'pack-shader', 'motion-sha256'):
        cli.add_argument(f'--{name}', required=True)
    args = cli.parse_args()
    report = {'status': 'IN_PROGRESS', 'phase': 'pins', 'apkSha256': args.apk_sha256,
              'samples': {'baseline': {}, 'candidate': {}}, 'trials': {}}
    device = pid = None
    try:
        previous, old_motion = package_files(args.previous, args.previous_sha256, args.previous_catalog_sha256)
        revision, new_motion = package_files(args.pack, args.pack_sha256, args.pack_catalog_sha256)
        _, ancestors = declared_profile(args.pack)
        old, new = previous['files'], revision['files']
        shared = old.keys() & new.keys()
        old_timeline, new_timeline = (changed_payloads(path, with_ambient_timeline=True)['timeline']
                                      for path in (args.previous, args.pack))
        ensure(old_motion == new_motion == args.motion_sha256
               and any(row['sha256'] == args.previous_catalog_sha256 for row in ancestors)
               and old.keys() - new.keys() == {old_timeline} and new.keys() - old.keys() == {new_timeline}
               and all(old[key] == new[key] for key in shared), 'Expected only the active 0540 Android editor Timeline to change')
        report['timelinePayload'] = {'baseline': old[old_timeline]['sha256'], 'candidate': new[new_timeline]['sha256']}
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
        jobs, registered = set(), None
        variants = (('baseline', PREVIOUS_FILE, previous, args.previous_sha256, args.previous_catalog_sha256),
                    ('candidate', UPDATE_FILE, revision, args.pack_sha256, args.pack_catalog_sha256))
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed Stage tools', lambda: ready_tool(admin), 105)
            for tag, filename, package, digest, expected_catalog in variants:
                report['phase'] = f'install-{tag}'
                trial = report['trials'][tag] = {'packageSha256': digest, 'editorPid': pid}
                jobs.add(install_through_picker(device, editor, root, args.capture, filename, registered, trial, jobs))
                verify_catalog(catalog(editor))
                ensure(registry(device, root) == expected_catalog and stage_motion_receipt(device, root) == new_motion,
                       'The installed catalog and native stage motion differ from the exact pins')
                trial.update(catalogSha256=expected_catalog, motionSha256=new_motion, files=device_hashes(device, root, package))
                registered = expected_catalog
                report['phase'] = f'sample-{tag}'
                save(args.report, report)
                observe(device, 'the original 3D Stage', label=WEB_PREVIEW, seconds=210, enabled=True)
                trial['originalWorkerPid'] = capture(device, pid, args, report, tag)
            ensure(package_uid(device, user) == uid and android_user(device) == user and device.pid() == pid,
                   'The gaze update changed Android user or editor process')
            ensure(all(report['trials']['baseline']['files'][key] == report['trials']['candidate']['files'][key]
                       for key in shared), 'The gaze update changed a shared installed payload')
        report.update(sameAndroidUser=True, sameEditorProcess=True, preservedFiles=len(shared), phase='compare')
        report['comparisons'], report['issues'] = compare_gaze(report)
        ensure(not report['issues'], ', '.join(report['issues']))
        report.update(status='PASS_SIGNED_0540_SOURCE_GAZE', phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_SOURCE_GAZE', failureType=type(error).__name__, issue=str(error)[:300])
        if device is not None and pid is not None:
            report['lastNativeState'] = startup_diagnostics(device, pid)
        raise
    finally:
        save(args.report, report)


if __name__ == '__main__':
    main()
