"""Exercise the 0540 ZIP on public .2 and the exact signed update in one disposable Android user."""

import argparse
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryFile
from zipfile import ZipFile

from editor_transport_qa import APP, EDITOR, Device, ensure, wait_for
from install_mv_song_pack_qa import catalog, device_hashes, forwarded, pack_identity, ready_tool, start_install, upload, verify_catalog
from verify_signed_0540_costume_selection import save
from verify_signed_0540_shader_pair import worker_ready
from verify_signed_owned_motion_upgrade import MOTION, android_user, launch_stage, legacy_motion_digest, package_uid, stage_motion_receipt
from verify_signed_stage_document_picker import (
    BROWSE, DOCUMENTS, OPEN, WEB_PREVIEW, declared_profile, download_document, install_through_picker, observe, registry, tap, tree,
)


LEGACY_DOCUMENT = 'SIFAC-0540-Legacy.sifasmv'
UPDATE_DOCUMENT = 'SIFAC-0540-Lip-Continuity.zip'
LEGACY_REJECTION = 'Invalid number of previous MV catalogs.'
SERVER_CONTENT = ('Server content', 'Server Content', '서버 콘텐츠', 'サーバーコンテンツ')


class ProfileDevice(Device):
    user = None

    def launch_editor(self):
        launched = self.run('shell', 'am', 'start', '--user', self.user, '-W', '-a', 'android.intent.action.MAIN',
                            '-c', 'android.intent.category.LAUNCHER', '-f', '0x10200000', '-n', EDITOR, timeout=60)
        ensure('Status: ok' in launched, 'Android did not open the normal Elichika task in the test user')

    def install(self, apk, expected, *, upgrade=False):
        flags = ('-r',) if upgrade else ()
        self.run('install', *flags, '--user', self.user, '--abi', 'arm64-v8a', '--no-streaming', str(apk), timeout=180)
        line = self.run('shell', 'pm', 'path', '--user', self.user, APP).strip()
        ensure(re.fullmatch(r'package:/data/app/[A-Za-z0-9+=_.~/-]+/base\.apk', line), 'Expected the signed APK in the test user')
        path = line.removeprefix('package:')
        ensure(self.run('shell', 'sha256sum', path, timeout=90).split() == [expected, path],
               'Android installed different APK bytes in the test user')
        return expected

    def seed_document(self, path, filename, digest):
        folder = f'/data/media/{self.user}/Download'
        destination = f'{folder}/{filename}'
        self.run('shell', 'mkdir', '-p', folder)
        owner = self.run('shell', 'stat', '-c', '%u:%g', f'/data/media/{self.user}').strip()
        ensure(re.fullmatch(r'\d+:\d+', owner), 'The Android secondary storage owner could not be verified')
        self.run('push', str(path), destination, timeout=90)
        self.run('shell', 'chown', owner, folder, destination)
        self.run('shell', 'chmod', '0755', folder)
        self.run('shell', 'chmod', '0644', destination)
        ensure(self.run('shell', 'sha256sum', destination, timeout=35).split() == [digest, destination],
               'The bytes available to the secondary Android DocumentsUI differ')
        self.run('shell', 'am', 'broadcast', '--user', self.user, '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE',
                 '-d', f'file:///storage/emulated/{self.user}/Download/{filename}', required=False)

    def start_secondary(self):
        ensure(android_user(self) == '0', 'Expected the initial disposable Android user to be owner')
        created = self.run('shell', 'pm', 'create-user', 'Isolated MV QA', required=False)
        if 'Success: created user id ' not in created:
            # Redroid can default to one foreground user. This test needs a real per-user data root.
            self.run('shell', 'setprop', 'fw.max_users', '4')
            created = self.run('shell', 'pm', 'create-user', 'Isolated MV QA')
        match = re.search(r'Success: created user id ([1-9][0-9]*)\b', created)
        ensure(match is not None, 'Disposable Android did not create a non-owner user')
        self.user = match.group(1)
        self.run('shell', 'am', 'start-user', '-w', self.user, timeout=65)
        self.run('shell', 'settings', '--user', self.user, 'put', 'secure', 'user_setup_complete', '1')
        self.run('shell', 'am', 'switch-user', self.user)
        wait_for('the Android secondary user in the foreground', lambda: android_user(self) == self.user, 60)
        self.run('shell', 'wm', 'dismiss-keyguard', required=False)
        return self.user


def motion_header(path, identity, expected_version, expected_motion):
    item = identity['files'][MOTION]
    ensure(item['sha256'] == expected_motion, 'The native motion digest differs from the exact expected revision')
    with ZipFile(path) as archive, archive.open(f"payload/{item['sha256']}") as file:
        header = file.read(12)
    ensure(header == f'MVSTG{expected_version:02}\0'.encode('ascii') + (9300001).to_bytes(4, 'little'),
           'The archive motion header does not match the exact supported Stage packet')
    return {'version':expected_version, 'assetId':9300001, 'sha256':item['sha256']}


def chaquopy_source(apk):
    with ZipFile(apk) as archive, TemporaryFile() as packaged:
        digest = sha256()
        with archive.open('assets/chaquopy/app.imy') as source:
            while chunk := source.read(1 << 16):
                digest.update(chunk)
                packaged.write(chunk)
        with ZipFile(packaged) as python:
            modules = [name for name in python.namelist() if re.fullmatch(r'mv_song_pack\.pyc?', name)]
            ensure(len(modules) == 1, 'The signed Python archive has no unique MV installer module')
            module = modules[0]
            return {'app.imy':digest.hexdigest(), 'installerModule':module,
                    'installerSha256':sha256(python.read(module)).hexdigest()}


def reject_v15_review(device, report):
    report['phase'] = 'stage-open'
    tap(device, observe(device, 'public .2 Stage Open', label=OPEN, identity='mv-open', enabled=True))
    tap(device, observe(device, 'public .2 browse device files', label=BROWSE, identity='picker-device-files', enabled=True))
    wait_for('the old Android DocumentsUI', lambda: any(node.get('package') in DOCUMENTS for node in tree(device)), 40)
    report['androidDocumentsVisible'] = True
    tap(device, download_document(device, UPDATE_DOCUMENT))
    report['phase'] = 'stage-review'

    def rejected():
        return next((node.get('text') for node in tree(device)
                     if node.get('package') == APP and LEGACY_REJECTION in node.get('text', '')), None)

    evidence = wait_for('the exact public .2 archive-predecessor rejection during Stage review', rejected, 65)
    report.update(phase='verified-old-build-rejection', observedReviewError=evidence,
                  matchedExpectedFailure=True)


def original(device, pid, uid):
    observe(device, 'the installed 0540 Original Stage renderer', label=WEB_PREVIEW, seconds=210, enabled=True)
    worker, _ = wait_for('the actual 0540 Original Unity worker', lambda: worker_ready(device, pid), 185, interval=1)
    ensure(device.require_same_apk_uid(pid, worker) == uid, 'The Original worker escaped the scoped Android user')
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('base-apk', 'apk', 'previous', 'pack', 'capture', 'report'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    for name in ('serial', 'base-apk-sha256', 'apk-sha256', 'previous-sha256', 'pack-sha256', 'previous-catalog-sha256',
                 'pack-catalog-sha256', 'legacy-motion-sha256', 'pack-motion-sha256'):
        parser.add_argument(f'--{name}', required=True)
    args = parser.parse_args()
    report = {'status':'IN_PROGRESS', 'phase':'pins', 'trials':{}, 'baseApkSha256':args.base_apk_sha256,
              'updatedApkSha256':args.apk_sha256, 'openedZipSha256':args.pack_sha256}
    try:
        old, updated = pack_identity(args.previous, args.previous_sha256), pack_identity(args.pack, args.pack_sha256)
        old_catalog, _ = declared_profile(args.previous)
        updated_catalog, predecessors = declared_profile(args.pack)
        ensure(old_catalog == args.previous_catalog_sha256 and updated_catalog == args.pack_catalog_sha256
               and any(row['sha256'] == old_catalog for row in predecessors), 'The ZIP does not recognize the exact installed predecessor')
        report['inputHeaders'] = {
            'legacy':motion_header(args.previous, old, 4, args.legacy_motion_sha256),
            'openedZip':motion_header(args.pack, updated, 5, args.pack_motion_sha256),
        }
        source_before, source_after = (chaquopy_source(path) for path in (args.base_apk, args.apk))
        ensure(source_before['installerSha256'] != source_after['installerSha256'],
               'The pinned signed builds did not contain distinct Python installers')
        report['packagedPython'] = {'legacy':source_before,'updated':source_after}
        device = ProfileDevice('adb', args.serial, isolated_editor=True)

        def booted():
            device.run('connect', args.serial, required=False)
            return device.run('shell', 'getprop', 'sys.boot_completed', required=False).strip() == '1'

        wait_for('the clean disposable ARM64 Android boot', booted, 150)
        ensure(device.platform()['abi']=='arm64-v8a' and device.run('shell','id','-u').strip()=='0'
               and not device.run('shell','pm','path',APP,required=False).strip(), 'Expected a clean rooted ARM64 guest')
        report['phase'] = 'create-secondary-user'
        user = device.start_secondary()
        root = f'/data/user/{user}/{APP}/files'
        report['androidUser'] = int(user)
        device.run('shell', 'wm', 'size', '1600x1200')
        device.run('shell', 'wm', 'density', '160')
        report['phase'] = 'install-public-baseline-apk'
        device.install(args.base_apk,args.base_apk_sha256)
        uid = package_uid(device,user)
        ensure(uid // 100000 == int(user), 'Elichika was not installed in the requested Android user')
        device.run('shell', 'pm', 'grant', '--user', user, APP, 'android.permission.POST_NOTIFICATIONS')
        device.run('shell', 'appops', 'set', '--user', user, '--uid', APP, 'MANAGE_EXTERNAL_STORAGE', 'allow')
        device.run('shell', 'settings', '--user', user, 'put', 'secure', 'immersive_mode_confirmations', 'confirmed')
        device.seed_document(args.previous, LEGACY_DOCUMENT, args.previous_sha256)
        device.seed_document(args.pack, UPDATE_DOCUMENT, args.pack_sha256)
        jobs = set()
        pid = launch_stage(device)
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the public .2 Stage tool', lambda: ready_tool(admin), 105)
            ensure(registry(device, root) is None, 'A pre-existing catalog reached the isolated test user')
            report['phase'] = 'install-legacy-motion-in-public-apk'
            trial = report['trials']['legacy'] = {}
            jobs.add(install_through_picker(device,editor,root,args.capture,LEGACY_DOCUMENT,None,trial,jobs))
            verify_catalog(catalog(editor))
            ensure(registry(device,root) == old_catalog and legacy_motion_digest(device,root) == args.legacy_motion_sha256,
                   'Public .2 did not publish the exact legacy motion at its unversioned path')
            trial.update(catalogSha256=old_catalog, nativeOpened=original(device,pid,uid))
            old_hashes = device_hashes(device,root,old)
            save(args.report,report)
            report['phase'] = 'open-v5-zip-in-public-apk'
            trial = report['trials']['rejectOnPublicApk'] = {}
            reject_v15_review(device, trial)
            ensure(registry(device,root) == old_catalog and device_hashes(device,root,old) == old_hashes,
                   'The rejected ZIP changed the previous installed files')
            save(args.report,report)

        report['phase'] = 'update-apk-in-place'
        device.install(args.apk,args.apk_sha256,upgrade=True)
        ensure(android_user(device) == user and package_uid(device,user) == uid, 'The APK upgrade changed Android profile identity')
        ensure(registry(device,root) == old_catalog and legacy_motion_digest(device,root) == args.legacy_motion_sha256,
               'The APK upgrade lost the legacy catalog or motion before the retry')
        report['sameSecondaryUser'] = True
        device.launch_editor()
        pid = wait_for('the updated signed Elichika application', device.pid, 80)
        tap(device, observe(device, 'Server Content in the updated app', label=SERVER_CONTENT, enabled=True))
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for('the signed updated Server Content tool', lambda: ready_tool(admin), 105)
            report['phase'] = 'retry-same-v5-zip-in-server-content'
            trial = report['trials']['retryOnServerContent'] = {'entryPoint':'/api/run/install_mv_song_pack'}
            choice = upload(admin, args.pack, {**updated, 'name':UPDATE_DOCUMENT})
            path = f'{root}/assets/package/mvsong/{choice}'
            ensure(device.run('shell','sha256sum',path,timeout=45).split() == [args.pack_sha256,path],
                   'Server Content did not retain the exact selected ZIP in the secondary user')
            trial['privateZipSha256'] = args.pack_sha256
            ensure(registry(device,root) == old_catalog, 'Server Content upload changed the installed catalog before Run')
            start_install(admin,editor,choice,stage_open=False,receipt=trial)
            verify_catalog(catalog(editor))
            ensure(registry(device,root) == updated_catalog and stage_motion_receipt(device,root) == args.pack_motion_sha256
                   and legacy_motion_digest(device,root) == args.legacy_motion_sha256,
                   'Server Content did not publish versioned motion alongside the untouched legacy file')
            expected_files = dict(updated['files'])
            expected_files[f'native-stage-motion/9300001/{args.pack_motion_sha256}.bin'] = expected_files.pop(MOTION)
            installed = device_hashes(device,root,{**updated,'files':expected_files})
            trial['catalogSha256'] = updated_catalog
            save(args.report,report)

            report['phase'] = 'repeat-same-v5-zip-in-stage-file-picker'
            point = wait_for('the 3D MV tab after Server Content installed the package', device.tab_position, 80)
            device.run('shell', 'input', 'tap', *map(str, point))
            trial = report['trials']['retryOnStagePicker'] = {}
            jobs.add(install_through_picker(device,editor,root,args.capture,UPDATE_DOCUMENT,updated_catalog,trial,jobs))
            ensure(verify_catalog(catalog(editor)) and registry(device,root) == updated_catalog
                   and device_hashes(device,root,{**updated,'files':expected_files}) == installed,
                   'The ordinary Stage picker changed the exact installed revision during idempotent retry')
            trial.update(catalogSha256=updated_catalog, nativeOpened=original(device,pid,uid))
        report.update(status='PASS_SIGNED_0540_SECONDARY_UPGRADE',phase='finished')
    except Exception as error:
        report.update(status='FAIL_SIGNED_0540_SECONDARY_UPGRADE',failureType=type(error).__name__,issue=str(error)[:300])
        raise
    finally:
        save(args.report,report)


if __name__ == '__main__':
    main()
