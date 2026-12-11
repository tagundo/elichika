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

Upgrade profiles (an edited profile with predecessorPackage: 0540-edited, 0550-edited) run on the profile's own exact
signed APK (signedApk). After the costume install the predecessor pack (lane 03) is installed through the same Stage
File Open route and played, a player who saved the predecessor's retired slot costume everywhere a costume is saved is
written into the stopped game server's userdata.db (nodescale_upgrade), and the profile's pack is installed over it as
an upgrade. Its installer must give that player the stock costume back in every saved slot before the reads.

Each worker's Original performer lighting summary (original_lighting) is reported per trial; it does not gate.

Batch mode (--batch-pins, song=batch): the baseline pack, edited-suit archive, predecessor pack and signed APK pins come
from the batch manifest and .github/qa/batch/batch.json instead of the profile (the profile keeps every expected value).
After the edited reads the profile's stageCues are captured (report stageSamples): a cue serves one check; cues of a check
whose hook is not ready are reported as skipped, and a ready check with a null cue fails closed. A profile with pending
items is refused in every mode.
"""

import argparse
from functools import partial
from importlib import import_module
import json
import re
from pathlib import Path
import time
from zipfile import ZipFile

from capture_signed_original_stage import SEEK_ACK, visible_picture
from checklist_walkthrough import acknowledge, authored_camera, save_frame
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import device_hashes, forwarded, ready_tool
from nodescale_compare import compare, compare_edited
import nodescale_costumes as costumes
import nodescale_upgrade as upgrade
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
    replaces = manifest['targets']['standalone'].get('replaces') or []
    # One predecessor is stored as a single descriptor (0540 R29), several as a list.
    return [replaces] if isinstance(replaces, dict) else replaces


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

    # The camera can take the seek a frame after the director clock (run 48472647058, sweep 12 s: same clock and node
    # reads, projection 2.3077 then 1.7900), so the first read is one that the next read at the cue repeats exactly.
    last = []

    def camera(observed):
        try:
            return authored_camera(observed)
        except RuntimeError:  # not a single enabled authored camera yet: not settled
            return None

    def settled_at_target():
        observed = at_target()
        view = camera(observed) if observed is not None else None
        same = (view is not None and bool(last) and last[-1][0]['nodeScale'] == observed['nodeScale']
                and last[-1][1] == view)
        last[:] = [(observed, view)] if view is not None else []
        return observed if same else None

    first = wait_for(f'the paused Original director settled at {target:.3f} s', settled_at_target, 20)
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


def performer_lighting(device):
    """Reported only: the SIFAS-MV performer lighting lines (android_mv_member_lighting.h) in the device log. The editor
    binds libfovmod diffusion-only (android_mv_game_bindings.cpp bind_loaded), so this route is expected to have none."""
    lines = [line.strip() for line in device.run('logcat', '-d', '-v', 'brief', '-s', 'SIFAS-MV:*', timeout=60,
                                                 required=False).splitlines() if 'performer lighting' in line]
    bound = [int(match.group(1)) for match in map(re.compile(r'bound to (\d+) materials').search, lines) if match]
    return {'lines': lines[-12:], 'boundMaterials': bound, 'couldNotBind': sum('could not bind' in line for line in lines)}


ORIGINAL_LIGHTING = re.compile(r'Original performer lighting materials=(\d+) members=([0-9:,]*)')
ORIGINAL_COSTUMES = re.compile(r'Original MV costumes deck=(\d+) members=([0-9:,]*)')


def original_lighting(device, worker, seconds=20):
    """Reported only: the Original route's own performer lighting (runtime-adapter mv_performer_lighting.inc). This
    worker's "original MV stage 3 ... advanced while playing" line carries "Original performer lighting materials=N
    members=M:K,..." when the pack's stage lighting carrier rebound N performer materials (K per member); an empty bind or
    any bind error fails the whole bootstrap instead (mv_bootstrap.cpp), and no such text means the stage has no carrier."""
    deadline, line = time.monotonic() + seconds, None
    while line is None and time.monotonic() < deadline:
        lines = [row.strip() for row in device.run('logcat', '-d', '-b', 'main', f'--pid={worker}', '-v', 'brief', '-s',
                                                   'ElichikaNativeMV:I', timeout=12, required=False).splitlines()
                 if 'original MV stage 3 ' in row and 'advanced while playing' in row]
        line = lines[-1] if lines else None
        if line is None:
            time.sleep(1)
    lighting = ORIGINAL_LIGHTING.search(line or '')
    cast = ORIGINAL_COSTUMES.search(line or '')
    pairs = lambda text: [[int(value) for value in pair.split(':')] for pair in text.split(',') if pair]
    return {'workerPid': worker, 'stageLine': (line or '')[:400] or None,
            'materials': int(lighting.group(1)) if lighting else None,
            'members': pairs(lighting.group(2)) if lighting else None,
            'costumes': {'deck': int(cast.group(1)), 'members': pairs(cast.group(2))} if cast else None}


def apply_batch_pins(profile, pins):
    """The profile with the batch's file pins, and its stage cues with a read/skipped status (pure)."""
    ensure(pins.get('schema') == 'elichika.batch-nodescale-pins/1' and profile['mode'] == 'edited',
           'Batch pins are for edited profiles only')
    profile = json.loads(json.dumps(profile))
    for key in ('baselinePackage', 'suitsArchive', 'predecessorPackage'):
        if key not in pins:
            ensure(key not in profile, f'The batch pins lack {key}')
            continue
        ensure(key != 'predecessorPackage' or key in profile, 'This profile installs no predecessor')
        row = pins[key]
        ensure(set(row) == {'sha256', 'bytes'} and re.fullmatch(r'[0-9a-f]{64}', str(row['sha256']))
               and type(row['bytes']) is int and row['bytes'] > 0, f'Batch {key} pin')
        profile[key] = dict(profile.get(key) or {}, sha256=row['sha256'], bytes=row['bytes'], source='batch manifest')
    apk = pins.get('signedApk')
    ensure(isinstance(apk, dict) and apk.get('head') == pins.get('head') and type(apk.get('run')) is int
           and re.fullmatch(r'[0-9a-f]{64}', str(apk.get('sha256'))), 'The batch signed APK is not the one built at H')
    profile['signedApk'] = apk
    ready = set(pins.get('stageChecks') or ())
    cues = []
    for row in profile.get('stageCues') or ():
        if row['check'] not in ready:
            cues.append(dict(row, status='skipped'))
            continue
        seconds = row['seconds']
        ensure(isinstance(seconds, (int, float)) and 0 < seconds < profile['durationSeconds'],
               f'Stage cue for ready check {row["check"]} has no time inside the soundtrack ({row["source"][:80]})')
        cues.append(dict(row, status='read'))
    return profile, cues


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
    parser.add_argument('--predecessor', type=Path)
    parser.add_argument('--predecessor-sha256')
    parser.add_argument('--predecessor-pins', type=Path)
    parser.add_argument('--batch-pins', type=Path, help='batch mode: batch_lanes.py pins output for this job')
    args = parser.parse_args()
    report = {'status': 'IN_PROGRESS', 'phase': 'pins', 'apkSha256': args.apk_sha256, 'song': args.song,
              'trials': {}, 'samples': {}}
    device = pid = None
    try:
        profile = json.loads(PROFILES.read_text())['songs'][args.song]
        ensure(not profile.get('pending'), f'Profile {args.song} has pending pins: {profile.get("pending")}')
        stage_cues = []
        if args.batch_pins:
            profile, stage_cues = apply_batch_pins(profile, json.loads(args.batch_pins.read_text()))
            report['batch'] = {'stageCues': stage_cues}
        signed = json.loads(args.signed_input.read_text())
        pinned_apk = profile.get('signedApk') or {'sha256': daring.APK_SHA256, 'run': 48078307559}
        ensure(args.apk_sha256 == signed['apkSha256'] == pinned_apk['sha256'] and signed['run'] == pinned_apk['run']
               and signed['head'] == pinned_apk.get('head', signed['head']),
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
            if profile.get('predecessorPackage'):
                spec = profile['predecessorPackage']
                ensure(args.predecessor and args.predecessor_pins and args.predecessor_sha256 == spec['sha256']
                       and args.predecessor.stat().st_size == spec['bytes'],
                       'The upgrade profile needs its pinned predecessor pack')
                variants.insert(0, ('predecessor', args.predecessor, args.predecessor_sha256, args.predecessor_pins))
            else:
                ensure(not args.predecessor, 'This profile installs no predecessor')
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
                                  duration_seconds=profile['durationSeconds'], expected_members=profile['members'],
                                  stale_manifest_costume=profile.get('manifestNicoCostumeId') if tag == 'baseline' else None)
            ensure(pins[tag] == observed and pins[tag]['profiles'] == ['standalone'],
                   'The native pins differ from the exact single-profile archive')
        route = ('liveId', 'assetId', 'nativeDifficultyId', 'pickerStageId', 'originalRoster', 'timelineKey')
        # The predecessor maps the same slots to its slot costume clone, which the baseline retires.
        ensure(all(pins[tag][key] == pins['baseline'][key] for tag in pins
                   for key in (route[:4] if tag == 'predecessor' else route[:5])),
               'The candidate does not replace the same native song route')
        if 'predecessor' in pins:
            retired = profile['predecessorPackage']['retiredSuit']
            ensure(sorted(pins['predecessor']['originalRoster']) == sorted([p, m, retired] for p, m, _ in profile['roster'])
                   and sorted(pins['baseline']['originalRoster']) == sorted(profile['roster']),
                   'The predecessor does not map the retired slot costume where the baseline maps the stock roster')
        ensure(all(0 < t < pins['baseline']['durationSeconds'] for t in profile['heldSeconds']),
               'A held cue is outside the soundtrack')
        if 'candidate' in pins:
            ensure(any(row['sha256'] == pins['baseline']['catalogSha256'] for row in standalone_ancestors(args.candidate)),
                   'The candidate does not upgrade the exact baseline catalog')
        if 'predecessor' in pins:
            ensure(pins['predecessor']['catalogSha256'] == profile['predecessorPackage']['catalogSha256']
                   and any(row['sha256'] == pins['predecessor']['catalogSha256'] for row in standalone_ancestors(args.pack)),
                   'The pack does not upgrade the exact predecessor catalog')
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
                trial['performerLighting'] = original_lighting(device, worker)
                if tag == 'predecessor':
                    # The predecessor plays with its own slot costume; then a player who saved that costume is written
                    # into the stopped game server's data, and the profile's pack is installed over it as an upgrade.
                    trial['witness'] = lineup_witness(device, worker, {member: suit for _, member, suit
                                                                         in pins[tag]['originalRoster']})
                    report['phase'] = 'seed-saved-costumes'
                    report['upgrade'] = {'seeded': upgrade.seed(device, root, profile, pins[tag])}
                    args.report.write_text(json.dumps(report, allow_nan=False))
                    continue
                if 'predecessor' in pins:
                    report['phase'] = 'saved-costumes-after-upgrade'
                    report['upgrade']['after'] = upgrade.read(device, root, profile, pins[tag])
                    report['upgrade']['check'] = upgrade.check(report['upgrade'], profile)
                    ensure(report['upgrade']['check']['pass'], '; '.join(report['upgrade']['check']['issues'])[:300])
                    args.report.write_text(json.dumps(report, allow_nan=False))
                    report['phase'] = f'native-{tag}'
                # worker_ready answers at the first viewport line; the editor can still move the preview after the
                # first frame (run 48470537130: y=170 h=534, then y=212 h=492), so read the cues on a settled viewport.
                viewport = settled_viewport(device, pid, worker)
                trial['viewport'] = list(viewport)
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
                report['trials']['edited'] = {'workerPid': worker,
                                              'performerLighting': original_lighting(device, worker)}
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
                    if stage_cues:
                        report['phase'] = 'native-edited-stage-cues'
                        stage = report['stageSamples'] = {}
                        for row in stage_cues:
                            if row['status'] != 'read':
                                continue
                            stage[f'{row["seconds"]:.3f}'] = held_read(device, pid, worker, read_native, row['seconds'],
                                                                       viewport, args.frames, f'{args.song}-stage')
                            args.report.write_text(json.dumps(report, allow_nan=False))
                ensure(costumes.witness(device, worker) == selection['editedWitness'] and device.renderer_pid(pid) == worker,
                       'The edited Original worker changed during the reads')
                report['performerLighting'] = performer_lighting(device)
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
