"""Install the 0540 lighting revision over D and capture matched Original Stage faces."""
import argparse
from pathlib import Path

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, installed_apk, pack_identity, ready_tool, verify_catalog
from verify_signed_0540_costume_selection import CLONE, save
from verify_signed_0540_shader_pair import capture_held_arm, matrix_delta
from verify_signed_owned_motion_upgrade import MOTION, android_user, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import PREVIOUS_FILE, UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker
from verify_signed_stage_document_picker import observe, registry, seed_document

CUES = (5.917, 15.550)
MOTION_SHA = '17305f9a1641ce6d63b036835855bed3352c33163d805b6709c7676e315b921a'
PRESERVED_FILES = {
    'assets/stages/93000301.json',
    f'native-stage-motion/9300001/{MOTION_SHA}.bin',
    'static/mvstudio_5ee2a53e0365a3e1_bed5b75e549d',
    'static/mvstudio_78209fb6e16e9ce7_01c734b8a330',
    'static/mvstudio_b91547fca9e9ea0a_46db1e9d0e9c',
    'static/mvstudio_e258bde230c1cdc5_e4f9dc2376ad',
    'static/mvstudio_e360e1a001071a39_e2160d496f59',
    'static/mvstudio_f31307bf8daebe15_184ac7bdf4a2',
    'static/mvstudio_f84cb395242d48d2_fcdc547c5ec2',
}


def declared_pack(path,digest,expected_catalog):
    package=pack_identity(path,digest)
    actual_catalog,_=declared_profile(path)
    ensure(actual_catalog==expected_catalog,'The declared Android editor catalog does not match the pinned revision')
    files=dict(package['files'])
    motion=files.pop(MOTION)
    ensure(motion['sha256']==MOTION_SHA,'The revised MV must retain the existing native stage motion')
    files[f'native-stage-motion/9300001/{MOTION_SHA}.bin']=motion
    return {**package,'files':files}


def light_state(frame):
    materials={material['part']:material for material in frame['actorLighting']['visibleMaterials']}
    state={}
    for part in ('Body','Head'):
        props=materials[part]['properties']
        rim=props.get('_RimlightColor')
        intensity=props.get('_RimglightIntensity')
        state[part]={'shader':materials[part]['shader'],'ambient':props.get('_AmbientColor'),'tint':props.get('_TintColor'),
                     'rimColor':rim,'rimIntensity':intensity,'rimDirection':props.get('_RimlightDirection'),
                     'passes':materials[part]['passes'],
                     'rimInactive':None if rim is None or intensity is None else abs(rim[3]*intensity)<=.0001}
    state['memberSpots']=frame.get('memberSpots')
    return state


def pair_captures(before,after):
    pair={}
    prior_frames={frame['requestedSeconds']:frame for frame in before['frames']}
    for current in after['frames']:
        cue=current['requestedSeconds']
        previous=prior_frames.get(cue)
        if previous is None:
            continue
        camera=matrix_delta(previous['camera'],current['camera'])
        director_delta=abs(previous['renderedSeconds']-current['renderedSeconds'])
        pair[str(cue)]={'before':previous['name'],'after':current['name'],'secondsDelta':director_delta,
                        'cameraMatrixDelta':camera,'viewport':before['viewport'],
                        'matched':before['viewport']==after['viewport'] and director_delta<=.002 and max(camera.values())<=.004,
                        'beforeLight':light_state(previous),'afterLight':light_state(current)}
    return pair


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ('apk','previous','pack','capture','report','frames','post-observer-server','post-observer-toolkit'):
        cli.add_argument('--'+key,type=Path,required=True)
    for key in ('serial','apk-sha256','previous-sha256','previous-catalog-sha256','pack-sha256','pack-catalog-sha256','pack-shader'):
        cli.add_argument('--'+key,required=True)
    args=cli.parse_args()
    report={'status':'IN_PROGRESS','phase':'apk','apkSha256':args.apk_sha256,
            'previousPackageSha256':args.previous_sha256,'packageSha256':args.pack_sha256,
            'expectedBalancedShader':args.pack_shader,'trials':{}}
    try:
        ensure(args.pack_shader.endswith('_balanced'),'Expected the pinned scoped balanced native shader')
        previous=declared_pack(args.previous,args.previous_sha256,args.previous_catalog_sha256)
        package=declared_pack(args.pack,args.pack_sha256,args.pack_catalog_sha256)
        shared={name for name,item in previous['files'].items() if package['files'].get(name)==item}
        ensure(PRESERVED_FILES.issubset(shared),
               'The lighting trial changed a scene, dance, prop, or audio payload outside the lighting scope')
        device=Device('adb',args.serial,isolated_editor=True)

        def booted():
            device.run('connect',args.serial,required=False)
            return device.run('shell','getprop','sys.boot_completed',required=False).strip()=='1'

        wait_for('the disposable ARM64 Android boot',booted,150)
        ensure(device.platform()['abi']=='arm64-v8a' and device.run('shell','id','-u').strip()=='0'
               and not device.run('shell','pm','path',APP,required=False).strip(),'Expected a clean disposable ARM64 guest')
        device.run('shell','wm','size','1600x1200')
        device.run('shell','wm','density','160')
        user=android_user(device)
        root=f'/data/user/{user}/{APP}/files'
        device.run('install','--abi','arm64-v8a','--no-streaming',str(args.apk),timeout=180)
        installed_apk(device,args.apk_sha256)
        uid=package_uid(device,user)
        seed_document(device,args.previous,PREVIOUS_FILE,args.previous_sha256)
        seed_document(device,args.pack,UPDATE_FILE,args.pack_sha256)
        device.run('shell','pm','grant',APP,'android.permission.POST_NOTIFICATIONS')
        device.run('shell','appops','set','--uid',APP,'MANAGE_EXTERNAL_STORAGE','allow')
        device.run('shell','settings','put','secure','immersive_mode_confirmations','confirmed')
        pid=launch_stage(device)
        jobs=set()
        check={}

        with forwarded(device,8772) as admin, forwarded(device,8770) as editor:
            wait_for('the signed Original Stage tools',lambda:ready_tool(admin),105)
            ensure(not catalog(editor) and registry(device,root) is None,'The disposable guest already carries a 0540 revision')
            for tag,filename,before,declared,expected_catalog,shader in (
                ('E',PREVIOUS_FILE,None,previous,args.previous_catalog_sha256,'AS/Member'),
                ('F',UPDATE_FILE,args.previous_catalog_sha256,package,args.pack_catalog_sha256,args.pack_shader),
            ):
                report['phase']=f'install-{tag}-through-stage'
                trial=report['trials'][tag]={}
                jobs.add(install_through_picker(device,editor,root,args.capture,filename,before,trial,jobs))
                verify_catalog(catalog(editor))
                ensure(registry(device,root)==expected_catalog and stage_motion_receipt(device,root)==MOTION_SHA,
                       'Unexpected installed catalog digest or active native motion receipt')
                trial.update(catalogSha256=expected_catalog,motionSha256=MOTION_SHA)
                check[tag]=device_hashes(device,root,declared)
                trial['verifiedDeclaredFiles']={name:check[tag][name] for name in declared['files']}
                installed_apk(device,args.apk_sha256)
                ensure(android_user(device)==user and package_uid(device,user)==uid,'The original Android app UID changed during the update')
                observe(device,'the automatic Original 3D Stage mode',label=WEB_PREVIEW,seconds=210,enabled=True)
                report['phase']=f'capture-{tag}-at-held-game-camera'
                capture_held_arm(device,pid,args,report,tag,CLONE,shader,cues=CUES)

        ensure(all(check['E'][name]==check['F'][name] for name in shared),'The update altered a shared declared MV file')
        report.update(androidUser=int(user),sameAndroidUid=True,preservedFiles=sorted(shared),preservedMotionSha256=MOTION_SHA)
        report['phase']='comparison'
        report['pairs']=pair_captures(report['E'],report['F'])
        ensure(len(report['pairs'])==len(CUES) and all(row['matched'] for row in report['pairs'].values()),
               'Exact paused native camera or timestamp did not match across the lighting revisions')
        for row in report['pairs'].values():
            for part in ('Body','Head'):
                before=row['beforeLight'][part]
                after=row['afterLight'][part]
                passes=after['passes']
                ensure(before['rimInactive'] is True and after['rimInactive'] is True,
                       'The held Original render retained active borrowed rim light')
                ensure(after['shader']==args.pack_shader and passes['mainPassIndex']==0 and passes['namedMainPass'] is True,
                       'The visible Original material did not execute the pinned balanced MAIN shader')
        report['status']='PASS_SIGNED_0540_BALANCED_TRIAL'
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_BALANCED_TRIAL',failureType=type(error).__name__)
        raise
    finally:
        save(args.report,report)


if __name__=='__main__':
    main()
