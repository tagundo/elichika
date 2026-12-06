"""Verify matched paused facial close-ups in the exact signed original engine."""
import argparse
from hashlib import sha256
import json
from itertools import product
import math
from pathlib import Path
import re

from capture_signed_original_stage import PAUSE, PLAY, SEEK_ACK, visible_picture, worker_ready
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, installed_apk, pack_identity, ready_tool, verify_catalog
from signed_original_post_observer import observe as observe_original
from verify_signed_0540_costume_selection import CLONE, SCOPED_SHADER, costume_capability, save, select_costume, stage_webview
from verify_signed_owned_motion_upgrade import MOTION, android_user, launch_stage, stage_motion_receipt
from verify_signed_stage_document_picker import UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker, observe, registry, seed_document, select, tap, tree

DONOR = 400092002
SNOW = 400092001
CUES = (17.470, 5.917, 15.550, 28.133)
FUR_CROPS = {46.100: (967, 0, 1216, 216), 88.850: (512, 169, 786, 443),
             90.075: (795, 147, 1084, 437)}
# Solid lip ellipse on the two known uncropped 1216x532 original-engine frames.
BELL_LIPS = {88.850: (649.5, 309.0, 103.5, 103.5), 90.075: (954.0, 306.5, 104.5, 102.5)}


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
    model = 'ch0009_co0005' if suit == SNOW else 'ch0009_co0011'
    ensure(rows['Body']['mesh']['meshAsset']==f'{model}_body_Bone1'
           and rows['Head']['materialAsset']==f'{model}_head','Expected the selected original body and head assets')
    return rows


def matrix_delta(first, second):
    return {name:max(abs(a-b) for a,b in zip(first[name],second[name],strict=True))
            for name in ('projection','worldToCamera')}


def prop_pixels(before, hidden, restored, target):
    roi = FUR_CROPS[target]
    on, off, back = [frame.crop(roi).convert('RGB').getdata() for frame in (before, hidden, restored)]
    repeatable = contribution = 0
    sector_totals = [0] * 12
    sector_fur = [0] * 12
    lip = BELL_LIPS.get(target)
    width = roi[2] - roi[0]
    for index,(start,removed,returned) in enumerate(zip(on, off, back, strict=True)):
        if max(abs(a-b) for a,b in zip(start,returned,strict=True)) > 3:
            continue
        repeatable += 1
        changed = all(max(abs(a-b) for a,b in zip(visible,removed,strict=True)) >= 8
                      for visible in (start,returned))
        contribution += changed
        if lip is not None:
            row, col = divmod(index,width)
            x = (roi[0] + col + .5 - lip[0]) / lip[2]
            y = (roi[1] + row + .5 - lip[1]) / lip[3]
            if .91**2 <= x*x + y*y <= 1.22**2:
                sector = int((math.degrees(math.atan2(y,x)) + 15) % 360 // 30)
                sector_totals[sector] += 1
                sector_fur[sector] += changed
    result = {'crop':list(roi),'stablePixels':repeatable,'furPixels':contribution,'cropPixels':len(on)}
    if lip is not None:
        result['bellLipEllipse'] = list(lip)
        result['bellSectors'] = [{'degreesClockwiseFromRight':i*30,'stablePixels':total,'furPixels':count}
                                 for i,(total,count) in enumerate(zip(sector_totals,sector_fur,strict=True))]
    return result


def paused_capture(device,pid,args,tag,suit,shader,target,worker,viewport,native,*,probe_fur=False,require_actor_materials=True):
    old={match[1] for match in SEEK_ACK.finditer(device.native_mv_log(worker))}
    actual=precise_seek(device,pid,target)

    def acknowledge():
        for match in reversed(list(SEEK_ACK.finditer(device.native_mv_log(worker)))):
            token,requested,director,audio=match.groups()
            if token not in old and abs(float(requested)-actual)<.003 and abs(float(director)-actual)<.006 \
                    and abs(int(audio)-round(1000*actual))<=36:
                return {'token':int(token),'requested':float(requested),'director':float(director),'audioMs':int(audio)}
        return None

    ack=wait_for('a new exact paused original timeline and audio acknowledgement',acknowledge,18)
    started=native('arm',actual,suit,shader,None,True) if probe_fur else native('arm',actual,suit,shader)
    reference=started['after']

    def settled(after, fur_enabled=None):
        rows=native('read')
        latest=[row for row in rows if row.get('clock') and row['clock']['frame'] > after]
        if not latest:
            return None
        row=latest[-1]
        clock=row['clock']
        ensure(clock['playState']==0 and clock['audioPaused'] and not row['cameraPaused']
               and clock['audioMs']==reference['audioMs'] and abs(clock['seconds']-reference['seconds'])<.001,
               'The authored live camera did not hold the acknowledged paused frame')
        if fur_enabled is not None and (row.get('heldFur') or {}).get('enabled') != fur_enabled:
            return None
        return row if row.get('actorLighting') and row.get('camera') else None

    def write_picture(image, label):
        path=args.frames/f'0540-Original-{label}-Paused-{round(target*1000):06d}.png'
        image.save(path,format='PNG',optimize=True)
        return {'name':path.name,'sha256':sha256(path.read_bytes()).hexdigest(),'bytes':path.stat().st_size}

    try:
        before=wait_for('fresh main-camera drawing of the paused face',lambda:settled(reference['frame']),15)
        # Bracket an ordinary Android compositor capture with fresh still frames.
        viewport = viewport() if callable(viewport) else viewport
        picture=visible_picture(device,pid,worker,viewport,args.frames)
        after=wait_for('fresh paused main-camera draw after capture',lambda:settled(before['clock']['frame']),15)
        delta=matrix_delta(before['camera'],after['camera'])
        ensure(max(delta.values())<.001,'Authored camera moved across the paused compositor grab')
        frame={**after,'actorIdentity':started['actorIdentity'],'requestedSeconds':target,
               'renderedSeconds':after['clock']['seconds'],'seekAck':ack,'clockBeforeCapture':before['clock'],
               'cameraDeltaDuringCapture':delta,'wokeFrozenCamera':started['wokeCamera'],'viewport':list(viewport)}
        if require_actor_materials:
            native_materials({'frames':[frame]},suit,shader)
        if probe_fur:
            initial = after['heldFur']
            ensure(initial['enabled'] and initial['visible'], 'The initial fur renderer was not visible')
            passes = []
            previous_frame = after['clock']['frame']
            for enabled in (False, True):
                change = native('fur-visibility', enabled)
                ensure(change['rendererId'] == initial['rendererId'], 'The held fur renderer changed during diagnosis')
                first = wait_for('two fresh draws for the toggled fur renderer',
                                 lambda:settled(previous_frame+2,enabled),15)
                image = visible_picture(device,pid,worker,viewport,args.frames)
                fresh = wait_for('the fur draw after its Android screenshot',
                                 lambda:settled(first['clock']['frame'],enabled),15)
                ensure(fresh['heldFur']['rendererId']==initial['rendererId']
                       and (not enabled or fresh['heldFur']['visible'])
                       and max(matrix_delta(after['camera'],fresh['camera']).values())<.001,
                       'The fur comparison did not hold the same renderer and authored camera')
                passes.append((image,fresh))
                previous_frame = fresh['clock']['frame']
            (hidden,hidden_state),(restored,restored_state) = passes
            frame['furVisibility'] = {**prop_pixels(picture, hidden, restored, target),
                'initial':initial,'hidden':{**hidden_state['heldFur'],**write_picture(hidden,f'{tag}-fur-hidden')},
                'restored':{**restored_state['heldFur'],**write_picture(restored,f'{tag}-fur-restored')},
                'clockFrames':[after['clock']['frame'],hidden_state['clock']['frame'],restored_state['clock']['frame']],
                'meshChannels':started.get('furChannels')}
        frame.update(write_picture(picture,tag))
        return frame
    finally:
        native('finish')


def capture_held_arm(device,pid,args,report,tag,suit,shader,*,cues=CUES):
    worker,viewport=wait_for('the actual Original Stage worker',lambda:worker_ready(device,pid),150)
    device.require_same_apk_uid(pid,worker)
    args.frames.mkdir(mode=0o700,parents=True,exist_ok=True)
    outcome=report[tag]={'scene':93000,'nativeWorker':True,'viewport':list(viewport),'frames':[],'issues':[]}
    with observe_original(device,worker,args.apk,args.post_observer_toolkit,args.post_observer_server,held_face=True) as native:
        for target in cues:
            try:
                outcome['frames'].append(paused_capture(device,pid,args,tag,suit,shader,target,worker,viewport,native))
            except Exception as error:
                outcome['issues'].append({'targetSeconds':target,'reason':str(error).splitlines()[0][:190]})
            save(args.report,report)


def project_face(frame, viewport):
    def mul(matrix, vector):
        return [sum(matrix[row+column*4]*vector[column] for column in range(4)) for row in range(4)]

    face=frame['face']['bounds']
    if face is None or len(face)!=6:
        return None
    width,height=viewport[2:]
    points=[]
    for signs in product((-1,1),repeat=3):
        position=[face[index]+signs[index]*face[index+3] for index in range(3)]
        eye=mul(frame['camera']['worldToCamera'],[*position,1])
        clip=mul(frame['camera']['projection'],eye)
        if clip[3]<=0:
            return None
        points.append((width*(1+clip[0]/clip[3])/2,height*(1-clip[1]/clip[3])/2))
    return [round(max(0,min(x for x,y in points))),round(max(0,min(y for x,y in points))),
            round(min(width,max(x for x,y in points))),round(min(height,max(y for x,y in points)))]


def compare_held(directional, donor):
    by_time={row['requestedSeconds']:row for row in donor['frames']}
    pairs=[]
    for main in directional['frames']:
        other=by_time.get(main['requestedSeconds'])
        if other is None:
            continue
        delta=matrix_delta(main['camera'],other['camera'])
        lenses=directional['viewport']==donor['viewport']
        times=abs(main['renderedSeconds']-other['renderedSeconds'])
        first_weights,second_weights=main['face']['weights'],other['face']['weights']
        shape_delta=max((abs(a-b) for a,b in zip(first_weights,second_weights) if a is not None and b is not None),default=None)
        first,second=project_face(main,directional['viewport']),project_face(other,donor['viewport'])
        roi=[max(first[0],second[0]),max(first[1],second[1]),min(first[2],second[2]),min(first[3],second[3])] if first and second else None
        fits=bool(roi and roi[2]-roi[0]>=45 and roi[3]-roi[1]>=35)
        pairs.append({'requestedSeconds':main['requestedSeconds'],'directorDelta':times,'cameraMaxAbsMatrixDelta':delta,
                      'sameViewport':lenses,'directional':main['name'],'donor':other['name'],'faceRoi':roi,
                      'faceBlendWeightMaxDelta':shape_delta,'sameAuthoredFrame':lenses and times<=.002 and max(delta.values())<=.004,
                      'faceVisible':fits})
    return pairs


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
            report['phase']='directional-paused-face'
            previous=device.renderer_pid(pid)
            capture_held_arm(device,pid,args,report,'directional',CLONE,SCOPED_SHADER)
            report['costumeSelectionCapability']=costume_capability(device,pid)
            ensure(report['costumeSelectionCapability']=={'present':True,'supported':True},'Missing signed costume selection capability')

            report['phase']='select-same-stock-donor'
            choice=report['choice']={}
            select_costume(device,pid,DONOR,choice)
            ensure(choice['selectedSourceSuit']==DONOR,'Stage did not select the stock Nico donor')
            wait_for('the automatically reopened original worker of the stock donor',
                lambda:worker_ready(device,pid) if device.renderer_pid(pid)!=previous else None,150)
            ensure(device_hashes(device,root,pack)==files and registry(device,root)==catalog_digest,
                   'The preview-only choice modified installed D assets')
            report['phase']='donor-paused-face'
            capture_held_arm(device,pid,args,report,'donor',DONOR,'AS/Member')

        report['phase']='comparison'
        report['pairs']=compare_held(report['directional'],report['donor'])
        ensure(any(pair['sameAuthoredFrame'] and pair['faceVisible'] for pair in report['pairs']),
               'The usable face close-ups did not meet matched exact native camera and time criteria')
        report['status']='PASS_MATCHED_PAUSED_FACE'
    except Exception as error:
        report['status']='FAIL_NATIVE_SHADER_COMPARISON'
        report['failureType']=type(error).__name__
        raise
    finally:
        save(args.report,report)


if __name__=='__main__':
    main()
