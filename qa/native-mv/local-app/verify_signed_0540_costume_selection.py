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

from capture_signed_original_stage import BOUNDS, PAUSE, PLAY, SIDE_PANEL, live_clock, seek, visible_picture, worker_ready
from editor_transport_qa import APP, Device, ensure, position, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, pack_identity, ready_tool, verify_catalog
from verify_signed_owned_motion_upgrade import MOTION, android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import UPDATE_FILE, WEB_PREVIEW, declared_profile, install_through_picker, observe, registry, seed_document, select, tap, tree, visible_controls
from signed_original_post_observer import bounded, observe as observe_original

CLONE = 1000930001
SNOW = 400092001
SCOPED_SHADER = 'Elichika/Member/elichika_mv_suit_93000_1_0ee810d2111877bc'
PERFORMERS = ('Performers', '출연자', '出演者', 'パフォーマー')
OPTION_PACKAGES = (APP, 'android', 'com.android.webview', 'com.google.android.webview')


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


def text_of(node):
    return ' '.join([node.get('text', ''), node.get('content-desc', '')]).strip()


def marks_suit(node, suit):
    return re.search(rf'\({suit}(?:\s*·\s*[^0-9()]+)?\)', text_of(node)) is not None


def stage_costume_field(device, *, enabled=True):
    return select(tree(device), identity='mv-performer-costume', enabled=enabled)


def show_costume_field(device, pid):
    nodes = tree(device)
    control = select(nodes, identity='mv-performer-costume', enabled=True)
    if control is not None:
        return control
    details = select(nodes, label=PERFORMERS)
    if details is None:
        details = select(nodes, identity='mv-performers')
    if details is None:
        # A hidden inspector widens the Original preview. Reveal it only when needed;
        # otherwise scroll its existing right-hand panel, preserving the Stage layout.
        viewport = device.worker_viewport(pid)
        if viewport is None or viewport[2] >= 1450:
            side = select(nodes, identity='mv-inspector-toggle', label=SIDE_PANEL, enabled=True)
            if side is not None:
                tap(device, side)
                nodes = tree(device)
                details = select(nodes, identity='mv-performers', label=PERFORMERS)
    if details is None:
        for _ in range(4):
            device.run('shell','input','swipe','1460','706','1460','345','450')
            nodes = tree(device)
            details = select(nodes, identity='mv-performers', label=PERFORMERS)
            control = select(nodes, identity='mv-performer-costume', enabled=True)
            if details is not None or control is not None:
                break
    if control is not None:
        return control
    ensure(details is not None, 'The actual Stage Performers panel was unavailable')
    tap(device, details)
    return wait_for('the Stage Game costume field', lambda:stage_costume_field(device), 25, lambda value:value is not None)


def select_costume(device, pid, want, choice):
    control = show_costume_field(device, pid)
    tap(device, control)
    choice['menu'] = []

    def popup():
        nodes = tree(device)
        options = [node for node in nodes if position(node) and node.get('enabled') == 'true'
                   and (node.get('package') in OPTION_PACKAGES or node.get('class') == 'android.widget.CheckedTextView')
                   and re.search(r'\([0-9]{5,10}(?:\s*·|\))', text_of(node))
                   and node.get('resource-id','').rsplit('/', 1)[-1] != 'mv-performer-costume']
        box = next((node.get('bounds') for node in nodes if node.get('scrollable') == 'true'
                    and any(option in tuple(node.iter('node')) for option in options)), None)
        if not box and options:
            bounds = [tuple(map(int, BOUNDS.fullmatch(node.get('bounds')).groups())) for node in options if BOUNDS.fullmatch(node.get('bounds', ''))]
            if bounds:
                box = f'[{min(r[0] for r in bounds)},{min(r[1] for r in bounds)}][{max(r[2] for r in bounds)},{max(r[3] for r in bounds)}]'
        visible = [re.search(r'\(([0-9]{5,10})(?:\s*·|\))', text_of(option))[1] for option in options]
        if len(choice['menu']) < 22:
            diagnostics = {'bounds':box,'optionIds':visible[:26]}
            if not visible:
                diagnostics['dialogWidgets'] = [
                    [node.get('package'), node.get('class'), node.get('bounds')]
                    for node in nodes if node.get('scrollable') == 'true' or node.get('class') in
                    ('android.widget.CheckedTextView', 'android.widget.ListView', 'android.widget.Spinner')
                ][:12]
            choice['menu'].append(diagnostics)
        return next((node for node in options if marks_suit(node, want)), None), box, visible

    row, box, visible = wait_for('the real Android costume option popup', popup, 12, lambda result:bool(result[2]))
    for direction in (1, -1):
        for _ in range(9):
            if row is not None or not box:
                break
            left, top, right, bottom = map(int, BOUNDS.fullmatch(box).groups())
            if bottom - top < 100:
                break
            x = (left + right) // 2
            start, end = (top+30, bottom-30) if direction > 0 else (bottom-30, top+30)
            device.run('shell','input','swipe',str(x),str(start),str(x),str(end),'485')
            row, box, scrolled = popup()
            if scrolled == visible:
                break
            visible = scrolled
    ensure(row is not None, 'The exact Nico costume option was unavailable in the actual popup')
    tap(device, row)

    def accepted():
        rows = tree(device)
        if select(rows, identity='mv-open', enabled=True) is None:
            return None
        field = select(rows, identity='mv-performer-costume', enabled=True)
        return field if field is not None and marks_suit(field, want) else None

    field = wait_for('the imported project to present the selected costume ID', accepted, 140, lambda value:value is not None)
    choice.update(selectedSuit=want, selectedText=text_of(field))


def sample(device, pid, args, apk, prefix, suit):
    shader = SCOPED_SHADER if suit == CLONE else 'AS/Member'
    worker, viewport = wait_for('the actual visible Original worker', lambda:worker_ready(device,pid), 185)
    device.require_same_apk_uid(pid, worker)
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
    return {'scene':93000,'nativeWorker':True,'viewport':list(viewport),'frames':[frame]}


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
            report['phase']='legacy-costume-reproducer'
            legacy = report['legacyCostume'] = {}
            try:
                _, _ = wait_for('the old D Original worker',lambda:worker_ready(device,pid),185,interval=1)
                old_worker=device.renderer_pid(pid)
                select_costume(device,pid,SNOW,legacy)
                if device.renderer_pid(pid)==old_worker:
                    try:
                        wait_for('the old worker to retire after costume reimport',lambda:device.renderer_pid(pid)!=old_worker,20)
                    except RuntimeError:
                        pass
                native_button = observe(device,'the post-import Original open control',identity='mv-native-open',seconds=55,enabled=True)
                tap(device,native_button)
                legacy['manualOriginalReopen'] = True
                legacy['native'] = sample(device,pid,args,args.base_apk,'legacy-snow-request',SNOW)
                legacy['actualSuit'] = legacy['native']['frames'][0]['actorIdentity']['suitId']
                legacy['reproduced'] = legacy['actualSuit']==CLONE
            except (RuntimeError,subprocess.SubprocessError) as error:
                legacy.update(probeError=type(error).__name__,probeIssue=str(error)[:200])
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
