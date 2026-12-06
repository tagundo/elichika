#!/usr/bin/env python3
"""Exercise a stock and scoped Nico costume through the exact signed Stage UI."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from threading import Event
from time import sleep

from capture_signed_original_stage import PAUSE, PLAY, live_clock, seek, visible_picture, worker_ready
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, pack_identity, ready_tool, verify_catalog
from verify_signed_owned_motion_upgrade import MOTION, android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker, observe, registry, seed_document, select, tap, tree, visible_controls
from signed_original_post_observer import bounded, observe as observe_original

CLONE = 1000930001
SNOW = 400092001
SCOPED_SHADER = 'Elichika/Member/elichika_mv_suit_93000_1_0ee810d2111877bc'


def costume_capability(device, pid):
    """Observe a normal signed host's Java → WebView bridge status reply."""
    import frida

    received = Event()
    result = []
    hook = r'''
      Java.perform(function () {
        const bridge = Java.use('com.tagundo.elichika.mv.OriginalMvEditorBridge');
        const success = bridge.success.overload('androidx.webkit.JavaScriptReplyProxy', 'long', 'org.json.JSONObject');
        success.implementation = function (reply, id, data) {
          if (data !== null && String(data.optString('platform')) === 'android' && String(data.optString('region')) === 'gl') {
            send({ present: data.has('costumeSelection'), supported: data.optBoolean('costumeSelection', false) });
          }
          return success.call(this, reply, id, data);
        };
      });
    '''

    def accept(message, _):
        payload = message.get('payload') or {}
        if message.get('type') == 'send' and isinstance(payload.get('supported'), bool):
            result.append(payload)
            received.set()

    with forwarded(device, 27042) as port:
        manager = frida.get_device_manager()
        remote = bounded(lambda:manager.add_remote_device(f'127.0.0.1:{port}'))
        session = bounded(lambda:remote.attach(pid))
        script = session.create_script(hook)
        script.on('message', accept)
        try:
            bounded(script.load)
            ensure(received.wait(20), 'No production Original bridge status was observed')
        finally:
            bounded(script.unload, timeout=5)
            bounded(session.detach, timeout=5)
    return result[0]


def webview_costume(device, pid, *, suit=None, reveal=False):
    """Inspect the real Stage WebView and use its standard outfit control."""
    expression = r"""
      (() => {
        if (!['127.0.0.1', 'localhost'].includes(location.hostname) || location.hash !== '#mv') return null;
        const data = window.MVStudio?.getState?.();
        const section = document.getElementById('mv-performers');
        const inspector = document.getElementById('mv-inspector');
        const toggle = document.getElementById('mv-inspector-toggle');
        const box = node => {
          const pos = node?.getBoundingClientRect();
          return pos ? {x:pos.x,y:pos.y,w:pos.width,h:pos.height} : null;
        };
        if (STAGE_REVEAL && section) {
          if (inspector?.hidden && toggle && !toggle.hidden) toggle.click();
          const assets = document.getElementById('mv-assets');
          if (assets?.open) assets.querySelector('summary')?.click();
          if (!section.open) section.querySelector('summary')?.click();
        }
        const field = document.getElementById('mv-performer-costume');
        if (STAGE_REVEAL && field) field.scrollIntoView({block:'center', inline:'nearest'});
        const options = [...(field?.options || [])];
        const parse = label => {
          const match = String(label || '').match(/\(([0-9]{5,10})(?:\s*·\s*([^)]*))?\)\s*$/);
          return match ? {id:Number(match[1]), variant:!!match[2]?.match(/[0-9]/)} : null;
        };
        const target = options.find(option => {
          const read = parse(option.label);
          return read?.id === STAGE_WANT && !read.variant && !option.disabled;
        });
        const report = {
          panel:{open:section?.open === true,bounds:box(section),inspector:box(inspector),scroll:inspector?.scrollTop ?? null},
          field:field ? {selected:parse(options[field.selectedIndex]?.label)?.id ?? null,
                        bounds:box(field),options:options.length, disabled:field.disabled,
                        available:options.map(option=>parse(option.label)?.id ?? null), targetFound:!!target} : null,
          source:data?.project?.source ? {
            kind:data.project.source.kind,liveId:data.project.source.liveId,assetId:data.project.source.assetId,
            registered:data.project.source.registered,pickerStageId:data.project.source.pickerStageId,
            deckType:data.project.source.deck?.deckType,
          } : null,
          actors:(data?.project?.performers || []).map(actor => ({
            position:actor.position,suit:actor.costumeId,suitSource:actor.suitSource,
            optionCount:actor.costumes?.length ?? null,
          })),
          imported:document.getElementById('mv-open')?.disabled === false,
          changed:false,
        };
        if (STAGE_WANT && target && !field.disabled && field.getClientRects().length && field.value !== target.value) {
          field.value = target.value;
          field.dispatchEvent(new Event('change', {bubbles:true}));
          report.changed = true;
        }
        return report;
      })()
    """.replace('STAGE_WANT', json.dumps(suit)).replace('STAGE_REVEAL', json.dumps(reveal))
    return stage_webview(device, pid, expression)


def stage_webview(device, pid, expression):
    import frida

    hook = r"""
      Java.perform(() => {
        const Reply = Java.registerClass({
          name: 'com.tagundo.elichika.QAStageOptions' + Date.now(),
          implements: [Java.use('android.webkit.ValueCallback')],
          methods: { onReceiveValue(value) {
            const report = JSON.parse(String(value));
            if (report) send(report);
          } },
        });
        Java.choose('android.webkit.WebView', {
          onMatch(view) {
            const retained = Java.retain(view);
            Java.scheduleOnMainThread(() => {
              const url = String(retained.getUrl());
              if (url.endsWith('#mv')) retained.evaluateJavascript(STAGE_EXPRESSION, Reply.$new());
            });
          },
          onComplete() {},
        });
      });
    """.replace('STAGE_EXPRESSION', json.dumps(expression))
    done = Event()
    reports = []

    def receive(message, _):
        if message['type'] == 'send' and isinstance(message.get('payload'), dict):
            reports.append(message['payload'])
            done.set()
        elif message['type'] == 'error':
            reports.append({'scriptError': str(message.get('description',''))[:170]})
            done.set()

    with forwarded(device, 27042) as port:
        manager = frida.get_device_manager()
        remote = bounded(lambda:manager.add_remote_device(f'127.0.0.1:{port}'))
        session = bounded(lambda:remote.attach(pid))
        script = session.create_script(hook)
        script.on('message', receive)
        try:
            bounded(script.load)
            ensure(done.wait(12), 'No actual loopback Stage WebView returned costume controls')
        finally:
            bounded(script.unload, timeout=5)
            bounded(session.detach, timeout=5)
    return reports[0]


def select_costume(device, pid, want, choice):
    # Open and scroll the existing controls. A hidden native select popup exposes
    # inconsistent accessibility rows across Android versions, so use the same
    # field change event as the application's normal form handler.
    choice['controlBefore'] = webview_costume(device,pid,reveal=True)
    control = choice['controlBefore'].get('field')
    ensure(control and control['options'] and want in control['available'],
           'The actual Stage DOM did not contain the requested Nico costume option')
    choice['change'] = webview_costume(device,pid,suit=want)
    ensure(choice['change'].get('changed') and choice['change']['field']['targetFound'],
           'The actual Game costume select did not send its normal change event')

    def accepted():
        report = webview_costume(device, pid)
        choice['lastControlState'] = report
        field = report.get('field')
        if report.get('imported') and field and field['selected']==want and not field['disabled']:
            return report
        return None

    selected = wait_for('the imported project to present the selected costume ID', accepted, 135, interval=1)
    choice.update(selectedSuit=want, selectedSourceSuit=selected['actors'][0]['suit'])


def sample(device, pid, args, apk, prefix, suit):
    shader = SCOPED_SHADER if suit == CLONE else 'AS/Member'
    worker, viewport = wait_for('the actual visible Original worker', lambda:worker_ready(device,pid), 185)
    device.require_same_apk_uid(pid, worker)
    witness = re.findall(r'Original MV costumes deck=1 members=9:(\d+)\b', device.native_mv_log(worker))
    ensure(witness and int(witness[-1]) == suit, f'Fresh Original worker did not initialize the expected Nico suit {suit}')
    with observe_original(device, worker, apk, args.post_observer_toolkit, args.post_observer_server, playing=True) as observe_frame:
        arm = observe_frame('arm', 1.938, suit, shader, True)
        ensure(arm['nativeCamera'] and arm['actorIdentity']['memberId']==9, 'Expected Nico in the visible Original worker')
        controls = tree(device)
        play = select(controls, label=PLAY, enabled=True)
        if play is not None:
            tap(device, play)
        else:
            ensure(select(controls,label=PAUSE,enabled=True) is not None,'The actual Original worker was not ready to play')
        sleep(1.45)
        readings = observe_frame('finish')
    frame = next((row for row in readings if (row['actorLighting'] or {}).get('visibleMaterials')), None)
    ensure(frame is not None and device.renderer_pid(pid)==worker, 'No playing Original Camera frame reported actual actor materials')
    frame = {**frame, 'actorIdentity':arm['actorIdentity'], 'renderedSeconds':frame['seconds'], 'nativeFramesObserved':len(readings)}
    args.frames.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        picture = visible_picture(device,pid,worker,viewport,args.frames)
        name = f'0540-Pedestrian-Mall-Original-{prefix}-Opening.png'
        path = args.frames/name
        picture.save(path, format='PNG', optimize=True)
        clock = live_clock(tree(device))
        frame.update(name=name,bytes=path.stat().st_size,sha256=sha256(path.read_bytes()).hexdigest(),
                     screenshotSeconds=clock[0] if clock else None)
    except (RuntimeError, subprocess.SubprocessError, OSError) as error:
        frame['optionalScreenshotError']=str(error)[:160]
    return {'scene':93000,'nativeWorker':True,'loadedCostumeSuitId':int(witness[-1]),'viewport':list(viewport),'frames':[frame]}


def require_suit(shot, suit):
    frame, = shot['frames']
    account = frame.get('actorLighting') or {}
    expected_shader = SCOPED_SHADER if suit==CLONE else 'AS/Member'
    body = next((row for row in account.get('visibleMaterials',[]) if row.get('part')=='Body'),None)
    ensure(frame['actorIdentity']['suitId']==suit and account.get('suitId')==suit and body
           and body['shader']==expected_shader and body['shaderSupported'],
           f'Original did not render the selected costume {suit}; observed {frame["actorIdentity"]["suitId"]}')
    if suit==CLONE:
        ensure(body['passes']['mainPassIndex']==0 and body['passes']['namedMainPass'] is True,
               'The restored lighting costume must use its scoped native MAIN pass')


def save(path, report):
    path.write_text(json.dumps(report, allow_nan=False) + '\n', encoding='utf-8')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('base-apk','pack'):
        cli.add_argument(f'--{name}', required=True, type=Path)
        cli.add_argument(f'--{name}-sha256', required=True)
    for name in ('apk','fixed-apk-resolver','capture','report','frames','post-observer-server','post-observer-toolkit'):
        cli.add_argument(f'--{name}', required=True, type=Path)
    cli.add_argument('--serial', required=True)
    args = cli.parse_args()
    report = {'status':'IN_PROGRESS','phase':'pins','baseApkSha256':args.base_apk_sha256,'apkSha256':None,
              'packageSha256':args.pack_sha256,'trials':{},'fixed':{}}
    device = None
    try:
        pack = pack_identity(args.pack,args.pack_sha256)
        catalog_digest,_ = declared_profile(args.pack)
        physical = dict(pack['files'])
        motion = physical.pop(MOTION)
        versioned = f'native-stage-motion/9300001/{motion["sha256"]}.bin'
        physical[versioned] = motion
        pack = {**pack,'files':physical}
        device = Device('adb',args.serial,isolated_editor=True)
        def booted():
            device.run('connect',args.serial,required=False)
            return device.run('shell','getprop','sys.boot_completed',required=False).strip()=='1'
        wait_for('the disposable ARM64 Android boot', booted, 150)
        ensure(device.platform()['abi']=='arm64-v8a' and device.run('shell','id','-u').strip()=='0'
               and not device.run('shell','pm','path',APP,required=False).strip(),'Expected a clean disposable ARM64 guest')
        device.run('shell','wm','size','1600x1200')
        device.run('shell','wm','density','160')
        user = android_user(device)
        root = f'/data/user/{user}/{APP}/files'
        report['androidUser'] = int(user)
        report['phase'] = 'install-legacy-apk'
        install_signed(device,args)
        uid = package_uid(device,user)
        seed_document(device,args.pack,UPDATE_FILE,args.pack_sha256)
        device.run('shell','pm','grant',APP,'android.permission.POST_NOTIFICATIONS')
        device.run('shell','appops','set','--uid',APP,'MANAGE_EXTERNAL_STORAGE','allow')
        device.run('shell','settings','put','secure','immersive_mode_confirmations','confirmed')
        pid = launch_stage(device)
        jobs = set()

        def open_d(editor, label, prior):
            trial = report['trials'][label] = {}
            jobs.add(install_through_picker(device,editor,root,args.capture,UPDATE_FILE,prior,trial,jobs))
            verify_catalog(catalog(editor))
            ensure(registry(device,root)==catalog_digest and stage_motion_receipt(device,root)==motion['sha256'],
                   'Expected the exact D receipt and active versioned stage motion')
            trial.update(catalogSha256=catalog_digest,motionSha256=motion['sha256'])
            observe(device,'the default Original Stage',label=WEB_PREVIEW,seconds=210,enabled=True)
            return device_hashes(device,root,pack)

        with forwarded(device,8772) as admin, forwarded(device,8770) as editor:
            wait_for('the signed .4 Stage tools',lambda:ready_tool(admin),105)
            ensure(not catalog(editor) and registry(device,root) is None,'The guest already contains an MV revision')
            report['phase']='install-legacy-D'
            files_before = open_d(editor,'legacy',None)
            save(args.report,report)

        report['phase']='wait-for-exact-fixed-production-apk'
        save(args.report,report)
        args.apk_sha256 = subprocess.check_output(['bash',str(args.fixed_apk_resolver)],text=True,timeout=1530).strip()
        ensure(re.fullmatch(r'[0-9a-f]{64}',args.apk_sha256) is not None,'Expected the official installed-smoke APK digest')
        report.update(phase='upgrade-apk-in-place',apkSha256=args.apk_sha256)
        install_signed(device,args,upgrade=True)
        ensure(android_user(device)==user and package_uid(device,user)==uid,'The signed upgrade must retain the same Android user and app UID')
        ensure(registry(device,root)==catalog_digest and stage_motion_receipt(device,root)==motion['sha256']
               and device_hashes(device,root,pack)==files_before, 'The signed upgrade must retain the exact installed D package')
        report['preservedDOnSameUser']=True
        pid=launch_stage(device)
        with forwarded(device,8772) as admin, forwarded(device,8770) as editor:
            wait_for('the fixed signed Stage tools',lambda:ready_tool(admin),105)
            report['phase']='fixed-D-baseline'
            open_d(editor,'fixed',catalog_digest)
            fixed=report['fixed']
            fixed['initialClone']=sample(device,pid,args,args.apk,'fixed-clone-initial',CLONE)
            require_suit(fixed['initialClone'],CLONE)
            fixed['costumeSelectionCapability']=costume_capability(device,pid)
            ensure(fixed['costumeSelectionCapability']=={'present':True,'supported':True},
                   'The production Original bridge did not advertise costumeSelection')
            save(args.report,report)
            for label,suit in (('stock',SNOW),('restoredClone',CLONE)):
                report['phase']='fixed-costume-'+label
                old_worker=device.renderer_pid(pid)
                previous_time=seek(device,1.65,tree,select,tap)
                entry=fixed[label]={}
                select_costume(device,pid,suit,entry)
                save(args.report,report)
                worker,_=wait_for('the automatically reopened Original worker',
                    lambda:worker_ready(device,pid) if device.renderer_pid(pid)!=old_worker else None,185,interval=1)
                entry['automaticallyReopened']=True
                entry['workerChanged']=worker!=old_worker
                restored=live_clock(tree(device))
                entry['playhead']={'before':previous_time,'after':restored[0] if restored else None}
                entry['native']=sample(device,pid,args,args.apk,'fixed-'+label,suit)
                save(args.report,report)
                require_suit(entry['native'],suit)
                ensure(registry(device,root)==catalog_digest and stage_motion_receipt(device,root)==motion['sha256'],
                       'Temporary preview outfit selection changed the installed D catalog')
            device.require_pid(pid)
            report.update(status='PASS_SIGNED_0540_STAGE_COSTUME',phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_STAGE_COSTUME',failureType=type(error).__name__)
        if device:
            try:
                report['visibleControls']=visible_controls(device)
            except (RuntimeError,subprocess.SubprocessError):
                pass
        raise
    finally:
        save(args.report,report)


if __name__=='__main__':
    main()
