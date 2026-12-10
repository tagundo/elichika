"""Read LiveCoreMemberNodeScaling and the Move node at held cues on the exact signed Android Original engine.

One or two exact packs of the same song are opened in one Android user and one editor process through the
normal Stage File Open route (the Daring review installer). At every profile cue the Stage is paused, seeked
with the real #mv-seek control, the native seek acknowledgement is required, and the read-only witness
(nodescale_readback) is read before and after one Android compositor capture. nodescale_compare decides.

Edited profiles (mode "edited") first give the fresh guest its game userdata.db with the app's own Start server and
Stop server, install the profile's edited costume Mod ZIPs with the app's own Install
Costume (zip) tool (ZIPs in Download/sukusta/suit, picked from the tool's file list), read the stock lineup, then
switch every performer to its edited costume with the Stage's performer and Game costume selects and read the same
cues again (plus read-only sweep seeks).
"""

import argparse
from functools import partial
from importlib import import_module
import json
from pathlib import Path
import time
from zipfile import ZipFile

from capture_signed_original_stage import SEEK_ACK, visible_picture
from checklist_walkthrough import acknowledge, authored_camera, save_frame
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import device_hashes, forwarded, ready_tool
from nodescale_compare import compare, compare_edited
import nodescale_costumes as costumes
from nodescale_readback import observe as observe_native
from verify_signed_0540_material_upgrade import startup_diagnostics
from verify_signed_0540_shader_pair import precise_seek
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, package_uid
import verify_signed_stage_document_picker as picker


daring = import_module('verify-signed-daring-review')
read_pins = import_module('native-song-pins').read_pins
PROFILES = Path(__file__).with_name('nodescale-profiles.json')


def standalone_ancestors(path):
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read('manifest.json'))
    return manifest['targets']['standalone'].get('replaces') or []


def held_read(device, editor, worker, read_native, target, viewport, directory, label, capture=True):
    before_tokens = {int(row[1]) for row in SEEK_ACK.finditer(device.native_mv_log(worker))}
    actual = precise_seek(device, editor, target)
    ack = wait_for(f'a fresh native seek acknowledgement at {target:.3f} s',
                   lambda: acknowledge(device.native_mv_log(worker), before_tokens, actual), 18)

    def at_target():
        observed = read_native()
        clock = observed['clock']
        if isinstance(clock['directorTime'], (int, float)) and abs(clock['directorTime'] - actual) <= .006:
            return observed
        return None

    first = wait_for(f'the paused Original director at {target:.3f} s', at_target, 15)
    picture = visible_picture(device, editor, worker, viewport, directory) if capture else None
    second = at_target()
    ensure(second is not None and device.renderer_pid(editor) == worker, 'The director left the held cue during capture')
    sample = {'requestedSeconds': target, 'seekSeconds': actual, 'ack': ack,
              'clock': [first['clock'], second['clock']],
              'camera': [authored_camera(first), authored_camera(second)],
              'nodeScale': [first['nodeScale'], second['nodeScale']]}
    if capture:
        sample['frame'] = save_frame(directory, picture, f'{label}-{round(target * 1000):06d}.png')
    return sample


def settled_viewport(device, editor, worker):
    def settled():
        first = device.worker_viewport(editor)
        time.sleep(2)
        second = device.worker_viewport(editor)
        return first if first and first == second and device.renderer_pid(editor) == worker else None
    return wait_for('a settled Original worker viewport', settled, 40, interval=1)


def lineup_witness(device, worker, members):
    want = sorted([member, suit] for member, suit in members.items())
    return wait_for(f'the Original worker cast {want}',
                    lambda: (lambda seen: seen if seen and seen['members'] == want else None)(costumes.witness(device, worker)),
                    60, interval=1)


def switch_costumes(device, pid, live, worker, installed, stock, receipt):
    """Choose each edited costume with the Stage's performer and Game costume selects, one performer at a time.

    Every change re-imports the game MV with the pinned costumes and reopens the Original worker; the new worker's
    own cast line must list the costumes chosen so far.
    """
    cast = {member: suit for _, member, suit in stock}
    receipt['panelBefore'] = costumes.stage_costume(device, pid, reveal=True)['panel']
    for index, row in enumerate(installed):
        step = {'position': row['position'], 'suitId': row['suitId']}
        receipt['steps'].append(step)
        step['control'] = costumes.stage_costume(device, pid, position=row['position'], reveal=True)
        field = step['control'].get('field') or {}
        ensure((step['control'].get('performer') or {}).get('position') == row['position']
               and row['suitId'] in field.get('available', []),
               f'The Stage performer {row["position"]} has no option for the installed suit {row["suitId"]}')
        step['change'] = costumes.stage_costume(device, pid, position=row['position'], suit=row['suitId'], reveal=True)
        ensure(not step['change'].get('refused'), 'The Stage refused the costume change on this device')
        chosen = step['change'].get('field') or {}
        ensure(step['change'].get('changed') and chosen.get('targetFound'),
               'The Stage Game costume select did not send its normal change event')
        step['targetLabel'] = chosen.get('targetLabel')

        def accepted():
            report = costumes.stage_costume(device, pid)
            actor = next((item for item in report.get('actors', []) if item['position'] == row['position']), None)
            field = report.get('field') or {}
            if report.get('imported') and actor and actor['suit'] == row['suitId'] and actor['suitSource'] == 'pinned' \
                    and not field.get('disabled', True):
                return report
            return None

        step['imported'] = wait_for(f'the Stage import with suit {row["suitId"]} at position {row["position"]}',
                                    accepted, 135, interval=1)
        if index == len(installed) - 1:
            step['restore'] = costumes.stage_costume(device, pid, restore=receipt['panelBefore'])['panel']
        old = worker
        worker, _ = wait_for('the automatically reopened Original worker',
                             lambda: daring.worker_ready(device, pid, live) if device.renderer_pid(pid) not in (None, old) else None,
                             185, interval=1)
        device.require_same_apk_uid(pid, worker)
        cast[row['memberId']] = row['suitId']
        step.update(workerPid=worker, witness=lineup_witness(device, worker, cast))
    receipt['panelAfter'] = costumes.stage_costume(device, pid)['panel']
    return worker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('apk', 'pack', 'pins', 'report', 'capture', 'frames', 'post-observer-server',
                 'post-observer-toolkit', 'signed-input'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    for name in ('apk-sha256', 'pack-sha256', 'song', 'serial'):
        parser.add_argument(f'--{name}', required=True)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--candidate-sha256')
    parser.add_argument('--candidate-pins', type=Path)
    parser.add_argument('--suits', type=Path)
    parser.add_argument('--suits-sha256')
    args = parser.parse_args()
    report = {'status': 'IN_PROGRESS', 'phase': 'pins', 'apkSha256': args.apk_sha256, 'song': args.song,
              'trials': {}, 'samples': {}}
    device = pid = None
    try:
        profile = json.loads(PROFILES.read_text())['songs'][args.song]
        signed = json.loads(args.signed_input.read_text())
        ensure(args.apk_sha256 == signed['apkSha256'] == daring.APK_SHA256 and signed['run'] == 48078307559,
               'The APK differs from the pinned signed candidate')
        report['signedCandidate'] = signed
        variants = [('baseline', args.pack, args.pack_sha256, args.pins)]
        edited = profile['mode'] == 'edited'
        mods = None
        if edited:
            ensure(args.suits and args.suits_sha256 and not args.candidate, 'The edited profile needs the suit archive only')
            pinned = profile['baselinePackage']
            ensure(args.pack_sha256 == pinned['sha256'] and args.pack.stat().st_size == pinned['bytes'],
                   'The edited profile reads its pinned baseline pack only')
            mods = costumes.read_archive(args.suits, args.suits_sha256, profile)
            report['costumes'] = {'archiveSha256': args.suits_sha256, 'modZips': [[m['name'], len(m['data'])] for m in mods]}
        elif args.candidate:
            ensure(profile['mode'] == 'pair' and args.candidate_sha256 and args.candidate_pins and not args.suits,
                   'This profile reads one pack')
            variants.append(('candidate', args.candidate, args.candidate_sha256, args.candidate_pins))
        else:
            ensure(profile['mode'] == 'single' and not args.suits, 'This profile needs the baseline and the candidate')
        pins = {}
        for tag, path, digest, pin_file in variants:
            observed = json.loads(pin_file.read_text())
            pins[tag] = read_pins(path, digest, profile['sourceSong'], 'standalone',
                                  duration_seconds=profile['durationSeconds'], expected_members=profile['members'])
            ensure(pins[tag] == observed and pins[tag]['profiles'] == ['standalone'],
                   'The native pins differ from the exact single-profile archive')
        route = ('liveId', 'assetId', 'nativeDifficultyId', 'pickerStageId', 'originalRoster', 'timelineKey')
        ensure(all(pins[tag][key] == pins['baseline'][key] for tag in pins for key in route[:5]),
               'The candidate does not replace the same native song route')
        ensure(all(0 < t < pins['baseline']['durationSeconds'] for t in profile['heldSeconds']),
               'A held cue is outside the soundtrack')
        if 'candidate' in pins:
            ensure(any(row['sha256'] == pins['baseline']['catalogSha256'] for row in standalone_ancestors(args.candidate)),
                   'The candidate does not upgrade the exact baseline catalog')
        report['target'] = {tag: {key: value[key] for key in ('liveId', 'assetId', 'nativeDifficultyId', 'originalRoster',
                            'durationSeconds', 'catalogSha256', 'packageSha256', 'timelineKey')} for tag, value in pins.items()}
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
        # The seeded document keeps the source song's name (the edited profile opens the stock run's exact file name).
        document = {tag: f'sifac-{profile["sourceSong"]}-{tag}.sifasmv' for tag, *_ in variants}
        for tag, path, digest, _ in variants:
            picker.seed_document(device, path, document[tag], digest)
        device.run('shell', 'pm', 'grant', APP, 'android.permission.POST_NOTIFICATIONS')
        device.run('shell', 'appops', 'set', '--uid', APP, 'MANAGE_EXTERNAL_STORAGE', 'allow')
        device.run('shell', 'settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
        pid = launch_stage(device)
        picker.LIVE = pins['baseline']['liveId']
        args.frames.mkdir(mode=0o700)
        registered, jobs = None, set()
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed Stage entry point', lambda: ready_tool(admin), 105)
            if edited:
                report['phase'] = 'install-costumes'
                install = report['costumes']['install'] = {'params': profile['install']['params']}
                # A fresh guest has no game userdata.db until the game server first runs; the installer needs u_status.
                install['userdata'] = costumes.prepare_game_userdata(device, root, user)
                if install['userdata']['started']:
                    wait_for('the Stage entry point after the game server start and stop', lambda: ready_tool(admin), 105)
                before = costumes.game_suits(device, root)
                install['route'] = 'Download/sukusta/suit + Install Costume (zip) file list + Run'
                install['picked'] = costumes.drop_and_pick(device, admin, mods)
                costumes.run_install(admin, install['picked'], profile['install']['params'], install)
                wait_for('the Stage entry point after the costume install', lambda: ready_tool(admin), 105)
                report['costumes']['installed'] = costumes.installed_costumes(device, root, before, profile)
                # Reported only: the app's "Add files" answer on this guest (b93556c0 app bug, see nodescale_costumes).
                report['costumes']['addFilesProbe'] = costumes.add_files_probe(admin, mods[0])
                args.report.write_text(json.dumps(report, allow_nan=False))
            for tag, path, digest, _ in variants:
                report['phase'] = f'install-{tag}'
                trial = report['trials'][tag] = {'packageSha256': digest}
                picker.finish_install = partial(daring.finish_install, pins=pins[tag])
                jobs.add(picker.install_through_picker(device, editor, root, args.capture, document[tag],
                                                       registered, trial, jobs))
                ensure(picker.registry(device, root) == pins[tag]['catalogSha256'],
                       'Android did not install the exact native catalog')
                registered = pins[tag]['catalogSha256']
                daring.catalog_selection(editor, pins[tag])
                trial['verifiedFiles'] = device_hashes(device, root, pins[tag])
                report['phase'] = f'native-{tag}'
                picker.observe(device, 'the actual Original engine mode', label=picker.WEB_PREVIEW, seconds=210, enabled=True)
                worker, viewport = wait_for('the song in the signed Unity worker',
                                            lambda: daring.worker_ready(device, pid, pins[tag]['liveId']), 175)
                device.require_same_apk_uid(pid, worker)
                trial['workerPid'] = worker
                samples = report['samples'][tag] = {}
                with observe_native(device, worker, args.apk, args.post_observer_toolkit,
                                    args.post_observer_server) as read_native:
                    for target in profile['heldSeconds']:
                        samples[f'{target:.3f}'] = held_read(device, pid, worker, read_native, target, viewport,
                                                             args.frames, f'{args.song}-{tag}')
                        args.report.write_text(json.dumps(report, allow_nan=False))
            if edited:
                live = pins['baseline']['liveId']
                stock = pins['baseline']['originalRoster']
                ensure(sorted(stock) == sorted(profile['roster']), 'The pack roster is not the profile stock roster')
                selection = report['costumes']['selection'] = {'steps': []}
                selection['baselineWitness'] = lineup_witness(device, worker, {member: suit for _, member, suit in stock})
                selection['baselineViewport'] = list(viewport)
                report['phase'] = 'choose-edited-costumes'
                installed = sorted(report['costumes']['installed'], key=lambda row: row['position'])
                worker = switch_costumes(device, pid, live, worker, installed, stock, selection)
                ensure(picker.registry(device, root) == pins['baseline']['catalogSha256'],
                       'Choosing a preview costume changed the installed native catalog')
                viewport = settled_viewport(device, pid, worker)
                selection.update(editedViewport=list(viewport), sameViewport=list(viewport) == selection['baselineViewport'],
                                 editedWitness=lineup_witness(device, worker, {row['memberId']: row['suitId'] for row in installed}))
                report['costumes']['witness'] = {'baseline': selection['baselineWitness'],
                                                 'edited': selection['editedWitness']}
                report['trials']['edited'] = {'workerPid': worker}
                report['phase'] = 'native-edited'
                held = report['samples']['edited'] = {}
                sweep = report['samples']['sweep'] = {}
                with observe_native(device, worker, args.apk, args.post_observer_toolkit,
                                    args.post_observer_server) as read_native:
                    for target in profile['heldSeconds']:
                        held[f'{target:.3f}'] = held_read(device, pid, worker, read_native, target, viewport,
                                                          args.frames, f'{args.song}-edited')
                        args.report.write_text(json.dumps(report, allow_nan=False))
                    report['phase'] = 'native-edited-sweep'
                    for target in profile['sweepSeconds']:
                        sweep[f'{target:.3f}'] = held_read(device, pid, worker, read_native, target, viewport,
                                                           args.frames, f'{args.song}-sweep', capture=False)
                    args.report.write_text(json.dumps(report, allow_nan=False))
                ensure(costumes.witness(device, worker) == selection['editedWitness'] and device.renderer_pid(pid) == worker,
                       'The edited Original worker changed during the reads')
        ensure(package_uid(device, user) == uid and android_user(device) == user and device.pid() == pid,
               'The signed Android owner or editor process changed')
        report.update(sameAndroidUser=True, sameEditorProcess=True, phase='compare')
        report['nodeScaleCheck'] = compare_edited(report, profile) if edited else compare(report, profile)
        ensure(report['nodeScaleCheck']['pass'], '; '.join(report['nodeScaleCheck']['issues'])[:300])
        report.update(status=f'PASS_SIGNED_NODESCALE_{args.song}', phase='finished')
    except Exception as error:
        report.update(status=f'FAIL_SIGNED_NODESCALE_{args.song}', failureType=type(error).__name__, issue=str(error)[:300])
        if device and pid:
            report['lastNativeState'] = startup_diagnostics(device, pid)
        raise
    finally:
        args.report.write_text(json.dumps(report, allow_nan=False))


if __name__ == '__main__':
    main()
