"""Render a host-installed neutral 0540 stage effect in untouched signed Android .6."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import shlex
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

import frida
import mv_song_pack
from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, ready_tool, verify_catalog
from signed_original_post_observer import bounded, start_observer_server
from verify_signed_0540_costume_selection import save, stage_webview
from verify_signed_0540_material_upgrade import startup_diagnostics
from verify_signed_0540_no_donor_clouds import capture, neutral_effect_pack, registered_effects
from verify_signed_0540_shared_lighting import package_files
from verify_signed_owned_motion_upgrade import android_user, install_signed, launch_stage, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import WEB_PREVIEW, observe, registry


CATALOG_PREFIX = 'assets/db/gl'
STILLS = (15.550, 55.000, 57.300)
SAFE_PATH = re.compile(r'[A-Za-z0-9_./-]+')


def checked_name(path):
    ensure(SAFE_PATH.fullmatch(path) and not path.startswith('/')
           and not {'.', '..', ''} & set(path.split('/')), 'Invalid disposable fixture destination')
    return path


def signed_bridge(device, pid):
    source = r'''
      rpc.exports.motion = () => new Promise((resolve, reject) => {
        Java.perform(() => {
          try {
            const bridge = Java.use('com.tagundo.elichika.mv.OriginalMvEditorBridge');
            resolve({version: bridge.stageMotionFormatVersion(), versioned: bridge.supportsVersionedStageMotion()});
          } catch (error) { reject(error); }
        });
      });
    '''
    with forwarded(device, 27042) as port:
        session = bounded(lambda: frida.get_device_manager().add_remote_device(f'127.0.0.1:{port}').attach(pid))
        script = session.create_script(source)
        try:
            bounded(script.load)
            result = bounded(script.exports_sync.motion)
        finally:
            bounded(script.unload, timeout=5)
            bounded(session.detach, timeout=5)
    ensure(type(result.get('version')) is int and result['version'] >= 4 and result.get('versioned') is True,
           'The pinned signed Android bridge does not support the required motion layout')
    return result


def sha(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def detached_catalogs(device, device_root, host, names):
    for name in names:
        relative = checked_name(f'{CATALOG_PREFIX}/{name}')
        origin = f'{device_root}/{relative}'
        checks = [f'test -f {origin}', f'test ! -L {origin}']
        checks.extend(f'test ! -e {origin}{suffix}' for suffix in ('-wal', '-shm', '-journal'))
        ensure(device.run('shell', ' && '.join([*checks, 'echo clean'])).strip() == 'clean',
               'The stopped Android catalog has no regular, settled database')
        target = host / relative
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open('xb') as output:
            subprocess.run([*device.command, 'exec-out', 'cat', origin], stdout=output, check=True, timeout=80)
        fingerprint = sha(target)
        ensure(device.run('shell', 'sha256sum', origin, timeout=35).split() == [fingerprint, origin],
               'The detached catalog differs from the stopped Android catalog')


def install_files(device, root, uid, host, files):
    ensure(type(uid) is int and 10_000 <= uid < 10_000_000, 'Invalid disposable Android owner')
    stage = device.run('shell', 'mktemp', '-d', f'{root}/.neutral-stage-qa.XXXXXX').strip()
    ensure(re.fullmatch(re.escape(root) + r'/\.neutral-stage-qa\.[A-Za-z0-9]+', stage),
           'The disposable device did not allocate a fixed transfer directory')
    for index, (relative, expected) in enumerate(sorted(files.items())):
        checked_name(relative)
        source, destination = host / relative, f'{root}/{relative}'
        temporary = f'{stage}/{index}'
        ensure(source.is_file() and not source.is_symlink() and sha(source) == expected,
               'The patched installer output differs from its verified file hash')
        device.run('push', str(source), temporary, timeout=100)
        ensure(device.run('shell', 'sha256sum', temporary, timeout=35).split() == [expected, temporary],
               'The fixture transfer changed a managed file')
        parents = Path(relative).parent.parts
        script = ['set -eu']
        folder = root
        for part in parents:
            folder += '/' + part
            script.append(f'test ! -L {folder}')
            script.append(f'if test ! -d {folder}; then mkdir {folder} && chown {uid}:{uid} {folder} && restorecon -F {folder}; fi')
        script.append(f'test ! -L {destination}')
        condition = '-f' if relative.startswith(CATALOG_PREFIX + '/') else '! -e'
        script.extend((f'test {condition} {destination}', f'chown {uid}:{uid} {temporary}',
                       f'chmod 600 {temporary}', f'mv -f {temporary} {destination}', f'restorecon -F {destination}'))
        device.run('shell', 'sh', '-c', shlex.quote('\n'.join(script)), timeout=30)
    device.run('shell', 'rmdir', stage)


def open_game_picker(device, pid):
    def change(selector, value=None):
        expression = r'''
          (() => {
            if (!['127.0.0.1', 'localhost'].includes(location.hostname) || location.hash !== '#mv') return {ok:false};
            const field = document.querySelector(FIELD);
            if (!field) return {ok:false};
            const value = VALUE;
            if (value === null) {
              if (field.disabled || !field.getClientRects().length) return {ok:false};
              field.click();
            } else if (value === true) {
              if (field.type !== 'checkbox') return {ok:false};
              if (!field.checked) {
                if (field.disabled) return {ok:false};
                field.click();
              }
              return {ok:field.checked};
            }
            else {
              if (![...field.options].some(option => option.value === value)) return {ok:false};
              if (field.value !== value) {
                if (field.disabled) return {ok:false};
                field.value = value;
                field.dispatchEvent(new Event('change', {bubbles:true}));
              }
            }
            return {ok:true};
          })()
        '''.replace('FIELD', json.dumps(selector)).replace('VALUE', json.dumps(value))
        wait_for(f'normal Original Stage game selection {selector}',
                 lambda: stage_webview(device, pid, expression).get('ok'), 55)

    change('#mv-import-game')
    change('#mv-game-region', 'gl')
    change('#mv-game-platform', 'android')
    change('#mv-game-song', '93000')
    change('#mv-game-variant', '9300001')
    change('#mv-game-deck', '1')
    change('#mv-game-download', True)
    change('#mv-game-load')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('apk', 'pack', 'report', 'frames', 'post-observer-toolkit', 'post-observer-server'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    for name in ('serial', 'apk-sha256', 'pack-sha256', 'pack-catalog-sha256', 'pack-shader',
                 'motion-sha256', 'effect-key', 'effect-sha256'):
        parser.add_argument(f'--{name}', required=True)
    args = parser.parse_args()
    report = {'status':'IN_PROGRESS', 'phase':'pins', 'apkSha256':args.apk_sha256,
              'archiveSha256':args.pack_sha256, 'samples':{'neutral':{}},
              'deployment':'patched-host-installer-and-stopped-disposable-transfer', 'apkInstallerExercised':False}
    device = pid = None
    try:
        package, motion = package_files(args.pack, args.pack_sha256, args.pack_catalog_sha256)
        effect_path = neutral_effect_pack(args.pack, args.effect_key)
        ensure(motion == args.motion_sha256 and package['files'][effect_path]['sha256'] == args.effect_sha256
               and all(row == {'effectKey':args.effect_key, 'stockEffectPacks':[]}
                       for row in registered_effects(args.pack).values()), 'The neutral fixture differs from its exact pins')
        device = Device('adb', args.serial, isolated_editor=True)

        def booted():
            device.run('connect', args.serial, required=False)
            return device.run('shell', 'getprop', 'sys.boot_completed', required=False).strip() == '1'

        wait_for('the disposable ARM64 Android boot', booted, 150)
        ensure(device.platform()['abi'] == 'arm64-v8a' and device.run('shell', 'id', '-u').strip() == '0'
               and not device.run('shell', 'pm', 'path', APP, required=False).strip()
               and not device.run('reverse', '--list').strip(), 'Expected a fresh disposable ARM64 Android device')
        device.run('shell', 'wm', 'size', '1600x1200')
        device.run('shell', 'wm', 'density', '160')
        user = android_user(device)
        root = f'/data/user/{user}/{APP}/files'
        args.base_apk, args.base_apk_sha256 = args.apk, args.apk_sha256
        report['phase'] = 'installed-signed-apk'
        install_signed(device, args)
        uid = package_uid(device, user)
        device.run('shell', 'pm', 'grant', APP, 'android.permission.POST_NOTIFICATIONS')
        device.run('shell', 'appops', 'set', '--uid', APP, 'MANAGE_EXTERNAL_STORAGE', 'allow')
        device.run('shell', 'settings', 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
        pid = launch_stage(device)
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('catalogs initialized by the signed APK', lambda: ready_tool(admin), 105)
            ensure(not catalog(editor) and registry(device, root) is None, 'The disposable catalogs already contain 0540')
        start_observer_server(device, args.post_observer_server)
        bridge = signed_bridge(device, pid)
        report['signedBridge'] = bridge
        device.run('shell', 'am', 'force-stop', APP)
        wait_for('stopped disposable application and original worker',
                 lambda: not device.pid() and device.renderer_pid(pid) is None, 20)
        report['phase'] = 'host-install-stopped-fixture'
        with TemporaryDirectory(prefix='neutral-stage-host-') as name:
            host = Path(name)
            detached_catalogs(device, root, host, package['catalogs'])
            with patch.object(mv_song_pack, '_editor_version', return_value=bridge['version']), \
                 patch.object(mv_song_pack, '_supports_versioned_stage_motion', return_value=bridge['versioned']):
                install = mv_song_pack.install_package(host, args.pack, target='editor', expected_sha256=args.pack_sha256)
            files = {name:row['sha256'] for name, row in package['files'].items()}
            files.update({f'{CATALOG_PREFIX}/{name}':sha(host / CATALOG_PREFIX / name) for name in package['catalogs']})
            ensure(install['target'] == 'editor' and install['liveId'] == 93000 and install['assetId'] == 9300001,
                   'The patched host installer did not produce the exact editor registration')
            install_files(device, root, uid, host, files)
        ensure(registry(device, root) == args.pack_catalog_sha256 and stage_motion_receipt(device, root) == motion
               and device_hashes(device, root, package) == files, 'The disposable Android copy differs from host installer output')
        report['installedCatalogSha256'] = args.pack_catalog_sha256
        report['installedEffectSha256'] = files[effect_path]
        report['phase'] = 'normal-game-picker'
        save(args.report, report)
        pid = launch_stage(device)
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the restarted signed Stage', lambda: ready_tool(admin), 105)
            verify_catalog(catalog(editor))
            open_game_picker(device, pid)
            observe(device, 'the native Original Stage mode', label=WEB_PREVIEW, seconds=210, enabled=True)
            report['phase'] = 'capture-neutral-native-stage'
            worker = capture(device, pid, args, report, 'neutral', stills=STILLS)
        ensure(package_uid(device, user) == uid and android_user(device) == user and device.pid() == pid,
               'The neutral Stage is not running in the original signed app identity')
        for frame in report['samples']['neutral'].values():
            effect = frame.get('donorEffects') or {}
            ensure(not effect.get('error') and (effect.get('root') or {}).get('active') is True
                   and effect.get('transforms') == 1 and effect.get('nativeScripts') == {'effect':1,'ambient':1,'ambientLinked':True}
                   and effect.get('draws') == effect.get('particles') == effect.get('namedDonorNodes') == []
                   and (effect.get('rig') or {}).get('active') is True and len(effect.get('markers') or []) == 3
                   and all(row['present'] for row in effect['markers']),
                   'The native stage did not instantiate the exact draw-free effect shell and SIFAC source rig')
        early = report['samples']['neutral']['15.550']['donorEffects']['sourceBeams']
        ensure({row['slot'] for row in early} == {2, 4} and all(row['active'] and row['enabled'] for row in early),
               'The early original Stage did not retain both imported source laser renderers')
        report.update(status='PASS_SIGNED_0540_NEUTRAL_FIXTURE', phase='finished', originalWorkerPid=worker)
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_NEUTRAL_FIXTURE', failureType=type(error).__name__, issue=str(error)[:240])
        if device is not None and pid is not None:
            report['loader'] = startup_diagnostics(device, pid)
            try:
                lines = device.run('logcat', '-d', '-b', 'main', '-t', '1600', '-v', 'brief', '-s',
                                   'ElichikaNativeMV:I', 'Unity:W', timeout=9, required=False).splitlines()
                report['loader']['dependencyErrors'] = [
                    re.sub(r'https?://\S+|(?i:token|ticket)=[^\s&]+', '[redacted]', line)[:220]
                    for line in lines
                    if re.search(r'missing.*(?:pack|asset)|stage.?effect|mv.*(?:fail|error)|stage.*(?:fail|error)', line, re.I)
                ][-24:]
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as diagnostic:
                report['loader']['dependencyDiagnosticsError'] = type(diagnostic).__name__
        raise
    finally:
        save(args.report, report)


if __name__ == '__main__':
    main()
