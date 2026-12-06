"""Compare the face and performer material in a same-user signed Original Stage update."""

import argparse
import json
from pathlib import Path
import re
from zipfile import ZipFile

from editor_transport_qa import APP, Device, ensure, wait_for
from fur_brightness_qa import compare_front_fur
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, ready_tool, verify_catalog
from signed_original_post_observer import observe as observe_native
from verify_signed_0540_costume_selection import CLONE, costume_capability, save, select_costume, stage_webview
from verify_signed_0540_shader_pair import BELL_LIPS, DONOR, FUR_CROPS, matrix_delta, native_materials, paused_capture, worker_ready
from verify_signed_0540_shared_lighting import package_files
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import (
    PREVIOUS_FILE, UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker, observe, registry, seed_document,
    select, tap, tree,
)


VIEWPORT = [6, 172, 1216, 532]
CUES = (15.550, 46.100, 90.075)
MOUTH_SLOTS = (4, 0, 1)
BELL_CUES = (88.850, 90.075)
BELL_MOUTH_SLOTS = (3, 1)
PROP_MATERIALS = ('nicomic_mt', 'nicomic_fur_mt')
PROP_RENDERERS = {
    'nicomic_fur_mt_Bone1': ('nicomic_fur_mt', 9471),
    'nicomic_mt_Bone1': ('nicomic_mt', 1193),
    'nicomic_mt_Bone2': ('nicomic_mt', 366),
}
NATIVE_ACTION = ('Open native MV', 'Reopen native preview', 'Reload native MV')
NATIVE_EVENT = re.compile(r'MV_(?:EDITOR|WORKER)|original MV stage|AssetBundle|Shader|Vulkan|GfxDevice', re.I)


def changed_payloads(path, *, with_ambient_timeline, held_prop=False):
    with ZipFile(path) as archive:
        catalogs = json.loads(archive.read('catalog/editor.json'))['catalogs']

    def inserted(db, table):
        data = catalogs[db][table]
        return [dict(zip(data['columns'], after, strict=True)) for before, after in data['rows'] if before is None]

    if held_prop:
        song = inserted('masterdata.db', 'm_live_3d_asset')
        ensure(len(song) == 1 and song[0]['id'] == 9300001, 'Expected one 0540 prop registration')
        key = song[0]['live_prop_skeleton_asset_path']
        props = [row for row in inserted('asset_a_en.db', 'live_prop_skeleton') if row['asset_path'] == key]
        ensure(len(props) == 1 and isinstance(props[0]['pack_name'], str), 'Expected the bound Android 0540 prop payload')
        return {'prop':f"static/{props[0]['pack_name']}"}

    stage = inserted('asset_a_en.db', 'stage')
    ensure(len(stage) == 1 and isinstance(stage[0].get('pack_name'), str), 'Expected one registered Android stage payload')
    payloads = {'stage':f"static/{stage[0]['pack_name']}"}
    if with_ambient_timeline:
        song = inserted('masterdata.db', 'm_live_3d_asset')
        ensure(len(song) == 1 and song[0]['id'] == 9300001, 'Expected one 0540 timeline registration')
        track = [row for row in inserted('asset_a_en.db','live_timeline') if row['asset_path'] == song[0]['timeline']]
        ensure(len(track) == 1 and isinstance(track[0].get('pack_name'), str), 'Expected the active Android 0540 timeline payload')
        payloads['timeline'] = f"static/{track[0]['pack_name']}"
    return payloads


def startup_diagnostics(device, pid):
    result = {'expectedEditorPid': pid}
    try:
        result.update(editorPid=device.pid(), workerPid=device.renderer_pid(pid))
        result['recentNativeEvents'] = [
            re.sub(r'https?://\S+', '[URL]', line)[:280]
            for line in device.run('logcat', '-d', '-b', 'main', '-t', '1800', '-v', 'brief', '-s',
                                   'ElichikaNativeMV:I', 'Unity:W', timeout=12, required=False).splitlines()
            if NATIVE_EVENT.search(line)
        ][-60:]
        result['shaderDiagnostics'] = [
            re.sub(r'https?://\S+', '[URL]', line)[:280]
            for line in device.run('logcat', '-d', '-b', 'main', '-t', '2500', '-v', 'brief', '-s',
                                   'Unity:D', 'libEGL:W', 'Mesa:W', 'ANGLE:W',
                                   timeout=12, required=False).splitlines()
            if re.search(r'shader|GL_INVALID|compile|linker|GLSL|UsePass', line, re.I)
        ][-30:]
        if result['editorPid'] == pid:
            result['stageControls'] = stage_webview(device, pid, r"""
              (() => Object.fromEntries(['mv-native-toggle','mv-native-open','mv-native-status','mv-play'].map(id => {
                const el = document.getElementById(id);
                return [id, el && {text: (el.textContent || el.title || '').trim().slice(0, 180),
                                   disabled: !!el.disabled, visible: !!el.getClientRects().length}];
              })))()
            """)
    except Exception as issue:
        result['diagnosticError'] = type(issue).__name__
    return result


def capture(device, pid, args, report, frames, tag, suit, shader, times):
    try:
        worker, _ = wait_for('the actual Original Stage worker', lambda: worker_ready(device, pid), 150)
    except RuntimeError:
        attempts = report.setdefault('nativeStartupAttempts', {}).setdefault(tag, [])
        attempts.append(startup_diagnostics(device, pid))
        if tag != 'candidate' or not args.fresh_candidate or device.pid() != pid:
            raise
        action = select(tree(device), identity='mv-native-open', label=NATIVE_ACTION, enabled=True)
        if action is None:
            raise
        attempts[-1]['retriedNativeOpenControl'] = True
        save(args.report, report)
        tap(device, action)
        try:
            worker, _ = wait_for('Original Stage after its visible Open native MV action',
                                 lambda: worker_ready(device, pid), 150)
        except RuntimeError:
            attempts.append(startup_diagnostics(device, pid))
            raise
    device.require_same_apk_uid(pid, worker)
    args.frames.mkdir(mode=0o700, exist_ok=True)

    def stable_viewport():
        previous = None

        def current():
            nonlocal previous
            ensure(device.renderer_pid(pid) == worker, 'Original Stage worker changed during the held render')
            viewport = device.worker_viewport(pid)
            settled = viewport and viewport == previous and any(APP in window for window in device.window_focus())
            previous = viewport
            return viewport if settled else None

        return wait_for('a stable foreground Original Stage viewport', current, 15, interval=.2)

    with observe_native(device, worker, args.apk, args.post_observer_toolkit, args.post_observer_server,
                        held_face=True) as native:
        for seconds in times:
            probe = args.visual_fur and (tag == 'candidate' or args.bell_circumference) and seconds in FUR_CROPS
            frame = paused_capture(device,pid,args,tag,suit,shader,seconds,worker,stable_viewport,native,probe_fur=probe)
            frames[f'{seconds:.3f}'] = frame
            save(args.report,report)
    return worker


def compare(report, baseline_shader, candidate_shader, *, neutral_default, cues=CUES, mouth_slots=MOUTH_SLOTS):
    comparison = report['comparisons'] = {}
    for seconds, slot in zip(cues, mouth_slots, strict=True):
        key = f'{seconds:.3f}'
        before, after = (report['samples'][trial][key] for trial in ('baseline','candidate'))
        delta = matrix_delta(before['camera'], after['camera'])
        matched = (before['viewport'] == after['viewport'] == VIEWPORT and before['actorIdentity'] == after['actorIdentity']
                   and before['clock']['audioMs'] == after['clock']['audioMs'] == round(seconds*1000)
                   and abs(before['renderedSeconds']-seconds) <= .002 and abs(after['renderedSeconds']-seconds) <= .002
                   and max(delta.values()) <= .004)
        before_native = native_materials({'frames':[before]}, CLONE, baseline_shader)
        after_native = native_materials({'frames':[after]}, CLONE, candidate_shader)
        ensure(not neutral_default or all(material['properties'].get('_TintColor') == [1, 1, 1, 1]
                                          for material in after_native.values()),
               f'{key} did not render with the authored neutral default tint')
        geometry = {part: [mats[part]['mesh']['vertexCount'] for mats in (before_native,after_native)] for part in ('Body','Head')}
        texture_sizes = {}
        for part in ('Body','Head'):
            texture_sizes[part] = [{name:(row['width'],row['height']) for name,row in mats[part]['textures'].items()
                                   if row is not None} for mats in (before_native,after_native)]
        shape_a, shape_b = (frame['face']['weights'][slot] for frame in (before,after))
        mouth_match = shape_a is not None and shape_b is not None and abs(shape_a-shape_b) <= .02
        row = {'matchedCameraAndClock':matched,'cameraDelta':delta,'mouthSlot':slot,'mouthWeights':[shape_a,shape_b],
               'matchedMouth':mouth_match, 'vertexCounts':geometry,'textureSizes':texture_sizes}
        comparison[key] = row
        ensure(matched, f'{key} camera, clock, costume or viewport differed between the samples')
        ensure(mouth_match, f'{key} changed the active mouth pose')
        ensure(all(before == after and before > 0 for before,after in geometry.values())
               and all(before == after and '_MainTex' in before for before,after in texture_sizes.values()),
               f'{key} did not render the same head and body geometry and texture sizes')


def compare_held_prop(report, expected, *, cues=CUES, bell_circumference=False, brighter_fur=False):
    def same_color(actual, reference):
        return (isinstance(actual, list) and len(actual) == len(reference)
                and all(isinstance(value, (int, float)) and abs(value-target) <= .00001
                        for value, target in zip(actual, reference, strict=True)))

    comparison = report['propComparisons'] = {}
    issues = report['propIssues'] = []
    for seconds in cues:
        key = f'{seconds:.3f}'
        arms = comparison[key] = {}
        for trial in ('baseline', 'candidate'):
            frame = report['samples'][trial][key]
            draws = [draw for draw in frame['props'] if draw.get('underHandProp') and draw.get('active')
                     and draw.get('enabled') and draw.get('visible') and draw.get('includedInMainCamera')]
            renderers = arms[trial] = {draw['rendererAsset']: draw for draw in draws}
            geometry = {name: (draw['materialAsset'], draw['vertexCount']) for name, draw in renderers.items()}
            if len(draws) != len(renderers) or geometry != PROP_RENDERERS:
                issues.append(f'{key} {trial} did not draw the three original mounted prop meshes')
                continue
            if renderers['nicomic_mt_Bone1']['materialId'] != renderers['nicomic_mt_Bone2']['materialId']:
                issues.append(f'{key} {trial} solid prop meshes did not share the original material')
        for name, (material, _) in PROP_RENDERERS.items():
            before, after = (arms[trial].get(name) for trial in ('baseline', 'candidate'))
            if not before or not after:
                continue
            previous_shader = expected[material]['shader'] if bell_circumference else 'AS/MemberProp'
            if brighter_fur:
                kind = 'fur' if material == 'nicomic_fur_mt' else 'solid'
                previous_shader = f'Elichika/MemberProp/9300001_0ee810d2111877bc_{kind}'
            if not (before['shaderSupported'] and before['shader'] == previous_shader
                    and same_color(before['tint'], [.82352942,.78431374,.78431374,1])
                    and before['rimIntensity'] == 0 and before['texture']):
                issues.append(f'{key} baseline {name} did not match its original lighting')
            previous_cull = 0 if brighter_fur and material == 'nicomic_fur_mt' else 2
            if bell_circumference and before.get('cullMode') != previous_cull:
                issues.append(f'{key} baseline {name} used unexpected native culling')
            if not after['shaderSupported']:
                issues.append(f'{key} candidate {name} shader was unsupported')
                continue
            if before['texture'] != after['texture']:
                issues.append(f'{key} candidate {name} changed the original main texture binding')
            if brighter_fur and material == 'nicomic_mt' and any(
                before[field] != after[field]
                for field in ('shader','queue','cullMode','ambient','tint','rimColor','rimIntensity','vertexCount')
            ):
                issues.append(f'{key} candidate changed the solid {name} geometry or native material')
            for field, value in expected[material].items():
                actual = after.get(field)
                if isinstance(value, dict):
                    matches = isinstance(actual, dict) and all(actual.get(key) == item for key, item in value.items())
                else:
                    matches = same_color(actual, value) if isinstance(value, list) else actual == value
                if not matches:
                    issues.append(f'{key} candidate {name} had unexpected {field}')
    ensure(not issues, ' | '.join(issues))


def measure_bell_circumference(report, *, preserve=False):
    coverage = report['bellCoverage'] = {}
    for seconds in BELL_CUES:
        key = f'{seconds:.3f}'
        arms = {trial:report['samples'][trial][key]['furVisibility'] for trial in ('baseline','candidate')}
        occupied = {}
        for trial, witness in arms.items():
            ensure(witness['stablePixels'] >= witness['cropPixels'] * .9,
                   f'{key} {trial} had excessive motion across the three fur captures')
            occupied[trial] = {sector['degreesClockwiseFromRight'] for sector in witness['bellSectors']
                               if sector['furPixels'] >= 24}
        gained = occupied['candidate'] - occupied['baseline']
        lost = occupied['baseline'] - occupied['candidate']
        coverage[key] = {'baseline':arms['baseline']['bellSectors'],
                         'candidate':arms['candidate']['bellSectors'],
                         'newlyCoveredDegrees':sorted(gained),'lostDegrees':sorted(lost)}
    if preserve:
        ensure(all(all(sector['furPixels'] >= 24 for arm in ('baseline','candidate') for sector in row[arm])
                   for row in coverage.values()), 'Both brightness arms must preserve all twelve visible fur sectors')
    else:
        ensure(all(row['newlyCoveredDegrees'] and not row['lostDegrees'] for row in coverage.values()),
               'The corrected front bell rim did not cover an additional sector without losing an old one in both views')


def measure_fur_brightness(report, directory):
    brightness = report['furBrightness'] = {}
    for seconds in BELL_CUES:
        key = f'{seconds:.3f}'
        frames = [report['samples'][arm][key] for arm in ('baseline','candidate')]
        row = brightness[key] = compare_front_fur(frames,directory,BELL_LIPS[seconds])
        pose_delta = {}
        for name in PROP_RENDERERS:
            old,new = (report['propComparisons'][key][arm][name]['rootBoneToWorld'] for arm in ('baseline','candidate'))
            ensure(old and new and len(old) == len(new) == 16, f'{key} could not verify the mounted {name} bone')
            pose_delta[name] = max(abs(a-b) for a,b in zip(old,new,strict=True))
        row['propBoneMatrixMaxDelta'] = pose_delta
        ensure(max(pose_delta.values()) <= .001, f'{key} did not hold the same mounted prop geometry pose')
    for key,row in brightness.items():
        ensure(row['commonFurPixels'] >= 400 and row['sharedFurFraction'] >= .85,
               f'{key} brightness comparison did not preserve a common visible front fur strip')
        ensure(row['solidControlPixels'] >= 1000 and row['solidControlMatchFraction'] >= .98,
               f'{key} the solid bell changed between the fur-hidden controls')
        ensure(row['medianLumaGain'] > 0 and row['brighterFraction'] > .5,
               f'{key} the common front-bell fur did not get brighter')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('apk','previous','pack','capture','report','frames','post-observer-server','post-observer-toolkit'):
        cli.add_argument(f'--{name}', required=True, type=Path)
    for name in ('serial','apk-sha256','previous-sha256','previous-catalog-sha256','previous-shader',
                 'pack-sha256','pack-catalog-sha256','pack-shader','motion-sha256'):
        cli.add_argument(f'--{name}', required=True)
    cli.add_argument('--alternate', action='store_true')
    cli.add_argument('--with-ambient-timeline', action='store_true')
    cli.add_argument('--fresh-candidate', action='store_true')
    cli.add_argument('--held-prop-expected', type=json.loads)
    cli.add_argument('--visual-fur', action='store_true')
    cli.add_argument('--bell-circumference', action='store_true')
    cli.add_argument('--bell-brightness', action='store_true')
    args = cli.parse_args()
    held_prop = args.held_prop_expected is not None
    ensure(not (held_prop and args.with_ambient_timeline), 'Choose the exact prop or stage payload comparison')
    ensure(not args.visual_fur or held_prop, 'The visual fur comparison requires the mounted prop verifier')
    ensure(not args.bell_circumference or args.visual_fur, 'The bell comparison requires the live fur visibility probe')
    ensure(not args.bell_brightness or args.bell_circumference, 'The brightness comparison requires full-rim witnesses')
    cues, mouth_slots = (BELL_CUES, BELL_MOUTH_SLOTS) if args.bell_circumference else (CUES, MOUTH_SLOTS)
    if held_prop:
        ensure(set(args.held_prop_expected) == set(PROP_MATERIALS)
               and all(draw.get('shader') for draw in args.held_prop_expected.values()),
               'Pin the candidate shaders for both held prop materials')
    report = {'status':'IN_PROGRESS','phase':'pins','apkSha256':args.apk_sha256,
              'samples':{'baseline':{},'candidate':{}},'trials':{}}
    device = pid = None
    try:
        before, old_motion = package_files(args.previous,args.previous_sha256,args.previous_catalog_sha256)
        after, new_motion = package_files(args.pack,args.pack_sha256,args.pack_catalog_sha256)
        _, ancestors = declared_profile(args.pack)
        ensure(old_motion==new_motion==args.motion_sha256
               and any(row['sha256']==args.previous_catalog_sha256 for row in ancestors),
               'Candidate does not preserve the exact revision and stage motion ancestry')
        old, new = before['files'],after['files']
        old_changed,new_changed = (changed_payloads(path,with_ambient_timeline=args.with_ambient_timeline,held_prop=held_prop)
                                   for path in (args.previous,args.pack))
        ensure(old.keys()-new.keys()==set(old_changed.values()) and new.keys()-old.keys()==set(new_changed.values())
               and all(old[key]==new[key] for key in old.keys() & new.keys()),
               'Expected only the declared material payloads to change')
        report['replacedEditorPayloads'] = {label:{'baseline':old[old_changed[label]]['sha256'],
                                                   'candidate':new[new_changed[label]]['sha256']} for label in old_changed}
        device = Device('adb',args.serial,isolated_editor=True)

        def booted():
            device.run('connect',args.serial,required=False)
            return device.run('shell','getprop','sys.boot_completed',required=False).strip()=='1'

        wait_for('the disposable ARM64 Android boot',booted,150)
        ensure(device.platform()['abi']=='arm64-v8a' and device.run('shell','id','-u').strip()=='0'
               and not device.run('shell','pm','path',APP,required=False).strip(), 'Expected a clean ARM64 guest')
        device.run('shell','wm','size','1600x1200')
        device.run('shell','wm','density','160')
        user = android_user(device)
        root = f'/data/user/{user}/{APP}/files'
        args.base_apk,args.base_apk_sha256 = args.apk,args.apk_sha256
        report['phase'] = 'install-signed-apk'
        install_signed(device,args)
        uid = package_uid(device,user)
        seed_document(device,args.previous,PREVIOUS_FILE,args.previous_sha256)
        seed_document(device,args.pack,UPDATE_FILE,args.pack_sha256)
        device.run('shell','pm','grant',APP,'android.permission.POST_NOTIFICATIONS')
        device.run('shell','appops','set','--uid',APP,'MANAGE_EXTERNAL_STORAGE','allow')
        device.run('shell','settings','put','secure','immersive_mode_confirmations','confirmed')
        pid = launch_stage(device)
        jobs = set()
        registered = None
        variants = (
            ('baseline',PREVIOUS_FILE,before,args.previous_sha256,args.previous_catalog_sha256,args.previous_shader),
            ('candidate',UPDATE_FILE,after,args.pack_sha256,args.pack_catalog_sha256,args.pack_shader),
        )
        with forwarded(device,8772) as admin, forwarded(device,8770) as editor:
            wait_for('the signed Stage tools',lambda:ready_tool(admin),105)
            for trial_name,filename,package,digest,expected_catalog,shader in variants:
                if trial_name == 'candidate' and args.fresh_candidate:
                    report['phase'] = 'restart-stage-before-candidate-picker'
                    previous_pid = pid
                    device.run('shell','am','force-stop',APP)
                    wait_for('retirement of the first signed Stage and original worker',
                             lambda: not device.pid() and device.renderer_pid(previous_pid) is None, 15)
                    pid = launch_stage(device)
                    wait_for('signed Stage tools in the fresh app process', lambda:ready_tool(admin),105)
                    ensure(pid != previous_pid and package_uid(device,user)==uid
                           and registry(device,root)==args.previous_catalog_sha256,
                           'Reopening 3D Stage changed the same-user v15 installation')
                    report['freshCandidateProcess'] = {'before':previous_pid,'after':pid,'sameUid':True}
                report['phase'] = f'install-{trial_name}'
                trial = report['trials'][trial_name] = {'packageSha256':digest,'editorPid':pid}
                jobs.add(install_through_picker(device,editor,root,args.capture,filename,registered,trial,jobs))
                verify_catalog(catalog(editor))
                ensure(registry(device,root)==expected_catalog and stage_motion_receipt(device,root)==new_motion,
                       'The installed catalog and native stage motion did not match their exact pins')
                trial.update(catalogSha256=expected_catalog,motionSha256=new_motion,files=device_hashes(device,root,package))
                registered = expected_catalog
                report['phase'] = f'sample-{trial_name}'
                save(args.report,report)
                observe(device,'the original 3D Stage',label=WEB_PREVIEW,seconds=210,enabled=True)
                worker = capture(device,pid,args,report,report['samples'][trial_name],trial_name,CLONE,shader,cues)
                trial['originalWorkerPid'] = worker
            ensure(package_uid(device,user)==uid and android_user(device)==user and device.pid()==pid,
                   'The material update changed the expected Android app identity or process')
            ensure(all(report['trials']['baseline']['files'][key]==report['trials']['candidate']['files'][key]
                       for key in old.keys() & new.keys()), 'The update changed a shared payload')
            same_editor = report['trials']['baseline']['editorPid'] == report['trials']['candidate']['editorPid']
            report.update(sameAndroidUser=True,sameEditorProcess=same_editor,
                          preservedFiles=len(old.keys() & new.keys()),phase='compare')
            compare(report,args.previous_shader,args.pack_shader,neutral_default=args.with_ambient_timeline or held_prop,
                    cues=cues,mouth_slots=mouth_slots)
            if held_prop:
                compare_held_prop(report,args.held_prop_expected,cues=cues,bell_circumference=args.bell_circumference,
                                  brighter_fur=args.bell_brightness)
            if args.visual_fur:
                visibility = {f'{seconds:.3f}':report['samples']['candidate'][f'{seconds:.3f}']['furVisibility']
                              for seconds in cues if seconds in FUR_CROPS}
                report['furVisibility'] = visibility
                ensure(all(row['furPixels'] >= 24 for row in visibility.values()),
                       'The supported fur draw did not contribute repeatable visible pixels in both close-ups')
            if args.bell_circumference:
                measure_bell_circumference(report,preserve=args.bell_brightness)
            if args.bell_brightness:
                measure_fur_brightness(report,args.frames)
            save(args.report,report)
            if args.alternate:
                report['phase'] = 'sample-stock-donor'
                choice = report['alternate'] = {'samples':{}}
                ensure(costume_capability(device,pid)=={'present':True,'supported':True}, 'Signed Stage lacked stock outfit selection')
                select_costume(device,pid,DONOR,choice)
                ensure(choice['selectedSourceSuit']==DONOR, 'Stage did not accept the stock Nico outfit')
                wait_for('the fresh native worker for the alternate stock outfit',lambda:device.renderer_pid(pid) not in (None,worker),150)
                capture(device,pid,args,report,choice['samples'],'stock-donor',DONOR,args.pack_shader,(90.075,))
                ensure(device_hashes(device,root,after)==report['trials']['candidate']['files'], 'Stock outfit choice changed the installed files')
        report.update(status='PASS_SIGNED_0540_MATERIAL_UPGRADE',phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_MATERIAL_UPGRADE',failureType=type(error).__name__,issue=str(error)[:300])
        if device is not None and pid is not None:
            report['lastNativeState'] = startup_diagnostics(device,pid)
        raise
    finally:
        save(args.report,report)


if __name__=='__main__':
    main()
