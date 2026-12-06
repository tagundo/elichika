"""Verify the signed Android 0540 stage renders without the stock donor effects."""

import argparse
import json
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageChops

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, ready_tool, verify_catalog
from signed_original_post_observer import observe as observe_native
from verify_signed_0540_costume_selection import CLONE, save
from verify_signed_0540_material_upgrade import changed_payloads, startup_diagnostics
from verify_signed_0540_shader_pair import matrix_delta, native_materials, paused_capture, worker_ready
from verify_signed_0540_shared_lighting import package_files
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import (
    PREVIOUS_FILE, UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker, observe, registry, seed_document,
)


STILLS = (55.000, 57.300, 79.200)
CLOUD_NODES = {'cloud', 'soft_fog'}
STOCK_EFFECT_PACKS = {'delkx5', '4xjg4s'}

def capture(device, pid, args, report, tag, *, stills=STILLS):
    worker, _ = wait_for('the signed Original Stage worker', lambda: worker_ready(device, pid), 150)
    device.require_same_apk_uid(pid, worker)
    args.frames.mkdir(mode=0o700, exist_ok=True)

    def stable_viewport():
        previous = None

        def current():
            nonlocal previous
            ensure(device.renderer_pid(pid) == worker, 'The Original worker changed during a held stage pose')
            viewport = device.worker_viewport(pid)
            settled = viewport and viewport == previous and any(APP in window for window in device.window_focus())
            previous = viewport
            return viewport if settled else None

        return wait_for('the same visible native Stage viewport', current, 15, interval=.2)

    with observe_native(device, worker, args.apk, args.post_observer_toolkit, args.post_observer_server,
                        held_face=True) as native:
        def controlled(operation, *values):
            return native(operation, *values, 'donor-effects') if operation == 'arm' else native(operation, *values)

        for seconds in stills:
            name = f'{seconds:.3f}'
            frame = paused_capture(device, pid, args, f'{tag}-{name}', CLONE, args.pack_shader, seconds,
                                   worker, stable_viewport, controlled, require_actor_materials=False)
            report['samples'][tag][name] = frame
            save(args.report, report)
    return worker


def registered_effects(path):
    profiles = {}
    with ZipFile(path) as bundle:
        for profile in ('editor', 'standalone'):
            catalogs = json.loads(bundle.read(f'catalog/{profile}.json'))['catalogs']
            entries = catalogs['masterdata.db']['m_live_3d_asset']
            song = [dict(zip(entries['columns'], row, strict=True)) for before, row in entries['rows']
                    if before is None and row[entries['columns'].index('id')] == 9300001]
            ensure(len(song) == 1, 'Expected one installed 0540 native stage registration')
            packs = set()
            for catalog in catalogs.values():
                entries = catalog.get('m_asset_package_mapping')
                if entries:
                    columns = entries['columns']
                    key, pack = columns.index('package_key'), columns.index('pack_name')
                    packs.update(row[pack] for before, row in entries['rows']
                                 if before is None and row[key] == 'live:9300001' and row[pack] in STOCK_EFFECT_PACKS)
            profiles[profile] = {'effectKey':song[0]['stage_effect_asset_path'], 'stockEffectPacks':sorted(packs)}
    return profiles


def neutral_effect_pack(path, key):
    with ZipFile(path) as bundle:
        catalog = json.loads(bundle.read('catalog/editor.json'))['catalogs']['asset_a_en.db']
    table = catalog['stage_effect']
    path_index, pack_index = (table['columns'].index(column) for column in ('asset_path', 'pack_name'))
    packs = [row[pack_index] for before, row in table['rows'] if before is None and row[path_index] == key]
    ensure(len(packs) == 1 and isinstance(packs[0], str), 'No unique registered Android neutral effect bundle')
    return f'static/{packs[0]}'


def changed_pixels(first, second):
    with Image.open(first) as before, Image.open(second) as after:
        differences = ImageChops.difference(before.convert('RGB'), after.convert('RGB')).split()
        maximum = ImageChops.lighter(ImageChops.lighter(*differences[:2]), differences[2])
        return sum(maximum.histogram()[8:])


def compare_effects(report, directory, shader):
    comparisons, issues, baseline_cloud_nodes = {}, [], set()
    for seconds in STILLS:
        name = f'{seconds:.3f}'
        before, after = (report['samples'][tag][name] for tag in ('baseline', 'candidate'))
        delta = matrix_delta(before['camera'], after['camera'])
        matched = (before['viewport'] == after['viewport'] and before['actorIdentity'] == after['actorIdentity']
                   and before['clock']['audioMs'] == after['clock']['audioMs'] == round(seconds * 1000)
                   and all(abs(frame['renderedSeconds'] - seconds) <= .002 for frame in (before, after))
                   and max(delta.values()) <= .004)
        original, revised = (frame.get('donorEffects') or {} for frame in (before, after))
        if not original.get('root') or any(not effect.get('stage') or not effect.get('rig') or effect.get('error')
                                          for effect in (original, revised)):
            issues.append(f'{name}: native stage root or donor inventory could not be observed')
            continue
        baseline_cloud_nodes.update(row['path'].split('/')[-1].lower() for row in original['namedDonorNodes'])
        cloud_states = [row for row in original['namedDonorNodes'] if row['path'].split('/')[-1].lower() in CLOUD_NODES]
        cloud_paths = {row['path'] for row in cloud_states}
        candidate_active = [row['path'] for row in revised['draws'] if row['active'] and row['enabled']]
        candidate_nodes = [row['path'] for row in revised['namedDonorNodes'] if row['active']]
        candidate_particles = [row['path'] for row in revised['particles'] if row['active']]
        stage_markers = (original['markers'] == revised['markers'] and len(revised['markers']) == 3
                         and all(row['present'] for row in revised['markers']) and revised['rig']['active'])
        actor_materials = all({row['part'] for row in frame['actorLighting']['visibleMaterials']} == {'Body', 'Head'}
                              for frame in (before, after))
        if actor_materials:
            for frame in (before, after):
                native_materials({'frames':[frame]}, CLONE, shader)
        if not matched or not stage_markers:
            issues.append(f'{name}: the camera, performer or imported stage markers changed')
        if candidate_active or candidate_nodes or candidate_particles:
            issues.append(f'{name}: the revised stage still has an active donor renderer or emitter')
        comparisons[name] = {
            'matchedCameraAndClock': matched, 'matchedSourceStageMarkers': stage_markers, 'cameraDelta': delta,
            'matchedVisibleNicoMaterials': actor_materials,
            'candidateEffectRootPresent': revised.get('root') is not None,
            'oldVisibleEffectRenderers': sum(row['active'] and row['enabled'] and row['visible'] for row in original['draws']),
            'oldCloudGameObjects': cloud_states,
            'oldCloudRenderers': [row for row in original['draws'] if any(
                row['path'] == path or row['path'].startswith(path + '/') for path in cloud_paths)],
            'candidateActiveEffectRenderers': candidate_active, 'candidateActiveDonorNodes': candidate_nodes,
            'candidateActiveEffectParticleSystems': candidate_particles,
            'pixelsWithAnyChannelDeltaAtLeast8': changed_pixels(directory / before['name'], directory / after['name']),
        }
    if not CLOUD_NODES <= baseline_cloud_nodes:
        issues.append('The baseline worker did not expose the stock Cloud and soft_fog object names')
    if not any(row['matchedVisibleNicoMaterials'] for row in comparisons.values()):
        issues.append('None of the matched stage views exposed both native Nico materials')
    return comparisons, issues, sorted(CLOUD_NODES & baseline_cloud_nodes)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('apk', 'previous', 'pack', 'capture', 'report', 'frames', 'post-observer-server', 'post-observer-toolkit'):
        cli.add_argument(f'--{name}', required=True, type=Path)
    for name in ('serial', 'apk-sha256', 'previous-sha256', 'previous-catalog-sha256', 'pack-sha256',
                 'pack-catalog-sha256', 'pack-shader', 'motion-sha256'):
        cli.add_argument(f'--{name}', required=True)
    cli.add_argument('--effect-mode', required=True, choices=('deactivated', 'neutral'))
    cli.add_argument('--effect-key', help='Expected registered asset key for the neutral effect prefab')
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
        expected_added = {new_timeline}
        stock = {'effectKey':'`fg', 'stockEffectPacks':sorted(STOCK_EFFECT_PACKS)}
        if args.effect_mode == 'neutral':
            ensure(args.effect_key and args.effect_key != stock['effectKey'], 'Pin the neutral effect prefab registration')
            neutral_pack = neutral_effect_pack(args.pack, args.effect_key)
            expected_added.add(neutral_pack)
            expected_registration = {'effectKey':args.effect_key, 'stockEffectPacks':[]}
            report['neutralEffectPayload'] = new[neutral_pack]['sha256']
        else:
            ensure(not args.effect_key, 'The deactivation variant retains the stock effect registration')
            expected_registration = stock
        ensure(old_motion == new_motion == args.motion_sha256
               and any(row['sha256'] == args.previous_catalog_sha256 for row in ancestors)
               and old.keys() - new.keys() == {old_timeline} and new.keys() - old.keys() == expected_added
               and all(old[key] == new[key] for key in shared), 'Unexpected changes to the 0540 Android editor payloads')
        baseline_effects = registered_effects(args.previous)
        candidate_effects = registered_effects(args.pack)
        ensure(all(row == stock for row in baseline_effects.values()) and
               all(row == expected_registration for row in candidate_effects.values()),
               'Stock effect registration or packs differ from the pinned before/after expectation')
        report['effectMode'] = args.effect_mode
        report['stageEffectRegistration'] = {'baseline':baseline_effects, 'candidate':candidate_effects}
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
                   'The stage effect update changed Android user or editor process')
            ensure(all(report['trials']['baseline']['files'][key] == report['trials']['candidate']['files'][key]
                       for key in shared), 'The stage effect update changed a shared installed payload')
        report.update(sameAndroidUser=True, sameEditorProcess=True, preservedFiles=len(shared), phase='compare')
        report['comparisons'], report['issues'], report['baselineCloudNodes'] = compare_effects(
            report, args.frames, args.pack_shader)
        ensure(not report['issues'], ', '.join(report['issues']))
        report.update(status='PASS_SIGNED_0540_NO_DONOR_CLOUDS', phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_NO_DONOR_CLOUDS', failureType=type(error).__name__, issue=str(error)[:300])
        if device is not None and pid is not None:
            report['lastNativeState'] = startup_diagnostics(device, pid)
        raise
    finally:
        save(args.report, report)


if __name__ == '__main__':
    main()
