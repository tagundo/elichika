"""Compare the exact 0540 native stock donor and scoped shader in one signed app."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from capture_signed_original_stage import PAUSE, PLAY, active_frame, worker_ready
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, installed_apk, pack_identity, ready_tool, verify_catalog
from signed_original_post_observer import observe as observe_original
from verify_signed_0540_costume_selection import CLONE, SCOPED_SHADER, costume_capability, sample, save, select_costume, stage_webview
from verify_signed_owned_motion_upgrade import MOTION, android_user, launch_stage, stage_motion_receipt
from verify_signed_stage_document_picker import UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker, observe, registry, seed_document, select, tap, tree

DONOR = 400092002
CUE = 81.720


def precise_seek(device, pid, seconds):
    nodes = tree(device)
    if select(nodes,label=PLAY,enabled=True) is None:
        pause = select(nodes,label=PAUSE,enabled=True)
        ensure(pause is not None,'The native Stage must expose the normal timeline Pause action')
        tap(device,pause)
    observe(device,'the normal paused Stage play button',label=PLAY,enabled=True,seconds=12)
    expression = r"""
      (() => {
        if (!['127.0.0.1','localhost'].includes(location.hostname) || location.hash !== '#mv') return null;
        const range = document.querySelector('#mv-seek');
        if (!range || range.disabled) return {seconds:null};
        range.value = String(QA_SECONDS);
        const seconds = range.valueAsNumber;
        range.dispatchEvent(new Event('input',{bubbles:true}));
        range.dispatchEvent(new Event('change',{bubbles:true}));
        return {seconds};
      })()
    """.replace('QA_SECONDS',str(round(seconds,3)))
    reading = stage_webview(device,pid,expression)
    actual = reading.get('seconds')
    ensure(isinstance(actual,(int,float)) and abs(actual-seconds) <= .002,'The exact Stage timeline did not accept the precise seek')
    return actual


def native_materials(trial, suit, shader):
    frame, = trial['frames']
    rows = {row['part']:row for row in frame['actorLighting']['visibleMaterials']}
    ensure(frame['actorIdentity']['memberId']==9 and frame['actorIdentity']['suitId']==suit
           and all(rows[part]['shader']==shader and rows[part]['shaderSupported'] for part in ('Body','Head')),
           'Actual Original Nico body and head did not use the expected shader')
    ensure(rows['Body']['mesh']['meshAsset']=='ch0009_co0011_body_Bone1'
           and rows['Head']['materialAsset']=='ch0009_co0011_head','Expected the same original donor body and head assets')
    return rows


def capture_at(device,pid,args,tag,suit,shader,target):
    worker, viewport = wait_for('the same installed MV in actual Original Unity',lambda:worker_ready(device,pid),150)
    device.require_same_apk_uid(pid,worker)
    args.frames.mkdir(mode=0o700,parents=True,exist_ok=True)
    with observe_original(device,worker,args.apk,args.post_observer_toolkit,args.post_observer_server,playing=True) as callback:
        picture, frame = active_frame(device,pid,worker,viewport,args.frames,target,tree,select,tap,callback,suit,shader,
            seek_control=lambda seconds:precise_seek(device,pid,seconds),matched_window=.22)
    name=f'0540-Original-{tag}-Native-Face-Comparison.png'
    path=args.frames/name
    picture.save(path,format='PNG',optimize=True)
    frame.update(name=name,sha256=sha256(path.read_bytes()).hexdigest(),bytes=path.stat().st_size)
    result={'scene':93000,'nativeWorker':True,'viewport':list(viewport),'frames':[frame]}
    native_materials(result,suit,shader)
    return result


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ('apk','pack','capture','report','frames','post-observer-server','post-observer-toolkit'):
        cli.add_argument('--'+key,type=Path,required=True)
    for key in ('serial','apk-sha256','pack-sha256'):
        cli.add_argument('--'+key,required=True)
    args=cli.parse_args()
    report={'status':'IN_PROGRESS','phase':'apk','apkSha256':args.apk_sha256,'packageSha256':args.pack_sha256}
    try:
        pack=pack_identity(args.pack,args.pack_sha256)
        catalog_digest,_=declared_profile(args.pack)
        physical=dict(pack['files'])
        motion=physical.pop(MOTION)
        physical[f'native-stage-motion/9300001/{motion["sha256"]}.bin']=motion
        pack={**pack,'files':physical}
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
        seed_document(device,args.pack,UPDATE_FILE,args.pack_sha256)
        device.run('shell','pm','grant',APP,'android.permission.POST_NOTIFICATIONS')
        device.run('shell','appops','set','--uid',APP,'MANAGE_EXTERNAL_STORAGE','allow')
        device.run('shell','settings','put','secure','immersive_mode_confirmations','confirmed')
        pid=launch_stage(device)
        with forwarded(device,8772) as admin, forwarded(device,8770) as editor:
            wait_for('the signed Original Stage tools',lambda:ready_tool(admin),105)
            ensure(not catalog(editor) and registry(device,root) is None,'The guest already contains this MV')
            report['phase']='install-D'
            install=report['install']={}
            install_through_picker(device,editor,root,args.capture,UPDATE_FILE,None,install,set())
            verify_catalog(catalog(editor))
            ensure(registry(device,root)==catalog_digest and stage_motion_receipt(device,root)==motion['sha256'],'Unexpected installed D bytes')
            files=device_hashes(device,root,pack)
            observe(device,'the default Original rendering mode',label=WEB_PREVIEW,seconds=210,enabled=True)
            report['phase']='baseline-live-materials'
            report['baseline']=sample(device,pid,args,args.apk,'D-material',CLONE)
            native_materials(report['baseline'],CLONE,SCOPED_SHADER)
            report['costumeSelectionCapability']=costume_capability(device,pid)
            ensure(report['costumeSelectionCapability']=={'present':True,'supported':True},'Missing official Android costume selection')
            save(args.report,report)

            report['phase']='directional-close-camera'
            try:
                report['directional']=capture_at(device,pid,args,'Directional',CLONE,SCOPED_SHADER,CUE)
            except RuntimeError as error:
                report['directionalCaptureIssue']=str(error)[:180]
            save(args.report,report)
            measured=report.get('directional',{}).get('frames',[{'renderedSeconds':CUE}])[0]['renderedSeconds']
            compare_time=max(measured,81.690)

            report['phase']='select-same-stock-donor'
            previous=device.renderer_pid(pid)
            choice=report['choice']={}
            select_costume(device,pid,DONOR,choice)
            ensure(choice['selectedSourceSuit']==DONOR,'Stage project did not select the same stock Nico donor')
            ensure(wait_for('the new Original worker for the same donor costume',
                lambda:worker_ready(device,pid) if device.renderer_pid(pid)!=previous else None,150),'Stock donor did not reopen')
            ensure(device_hashes(device,root,pack)==files and registry(device,root)==catalog_digest,'The preview choice modified the installed D assets')
            report['phase']='same-donor-close-camera'
            try:
                report['donor']=capture_at(device,pid,args,'Stock',DONOR,'AS/Member',compare_time)
            except RuntimeError as error:
                report['donorCaptureIssue']=str(error)[:180]
                report['donor']=sample(device,pid,args,args.apk,'Stock-material',DONOR)
                native_materials(report['donor'],DONOR,'AS/Member')

        report['phase']='comparison'
        directional=report.get('directional',report['baseline'])['frames'][0]
        donor=report['donor']['frames'][0]
        if 'camera' in directional and 'camera' in donor and directional['camera'] and donor['camera']:
            deltas={name:max(abs(a-b) for a,b in zip(directional['camera'][name],donor['camera'][name]))
                    for name in ('projection','worldToCamera')}
            frame_delta=abs(directional['renderedSeconds']-donor['renderedSeconds'])
            report['alignment']={'seconds':frame_delta,'maxAbsMatrix':deltas,
                                 'sameSettledCameraWindow':frame_delta<=.075 and min(directional['renderedSeconds'],donor['renderedSeconds'])>=81.450
                                                          and deltas['worldToCamera']<=.08
                                                          and deltas['projection']<=.05}
        report['status']='PASS_EXACT_SHADER_BINDINGS'
    except Exception as error:
        report['status']='FAIL_NATIVE_SHADER_COMPARISON'
        report['failureType']=type(error).__name__
        raise
    finally:
        save(args.report,report)


if __name__=='__main__':
    main()
