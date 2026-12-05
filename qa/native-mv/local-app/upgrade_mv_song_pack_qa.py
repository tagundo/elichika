#!/usr/bin/env python3
"""Verify an installed legacy 0540 survives the real .7 → .8 Android APK upgrade."""

import argparse
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from editor_transport_qa import APP, Device, ensure, wait_for
from install_mv_song_pack_qa import (
    LIVE, PACKAGE_SHA, REVISION_TITLE, SHA256, catalog, device_hashes, forwarded,
    installed_apk, pack_identity, ready_tool, start_install, upload_for_stage,
    verify_catalog, verify_revision,
)


@contextmanager
def editor_ports(device):
    device.run('shell', 'pm', 'grant', APP, 'android.permission.POST_NOTIFICATIONS')
    device.run('shell', 'appops', 'set', '--uid', APP, 'MANAGE_EXTERNAL_STORAGE', 'allow')
    device.launch_editor()
    pid = wait_for('the Elichika Android process', device.pid, 60)
    position = wait_for('the 3D MV editor tab', device.tab_position, 90)
    device.run('shell', 'input', 'tap', *map(str, position))
    with forwarded(device, 8772) as admin_port, forwarded(device, 8770) as editor_port:
        wait_for('the Android MV installer', lambda: ready_tool(admin_port), 120, interval=.5)
        device.require_pid(pid)
        yield pid, admin_port, editor_port


def registry_snapshot(device, root):
    """Read just the deployed registry and receipt on the disposable rooted guest."""
    with TemporaryDirectory(prefix='qa-android-registry-') as temporary:
        snapshot = Path(temporary) / 'masterdata.db'
        with snapshot.open('xb') as output:
            subprocess.run([*device.command, 'exec-out', 'cat', f'{root}/assets/db/gl/masterdata.db'],
                           stdout=output, stderr=subprocess.PIPE, check=True, timeout=90)
        with closing(sqlite3.connect(snapshot.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            title, revision = db.execute('SELECT title,revision FROM _elichika_mv_studio_song WHERE live_id=?', (LIVE,)).fetchone()
            table = db.execute('SELECT 1 FROM sqlite_schema WHERE name=?', ('_elichika_mv_song_pack_receipt',)).fetchone()
            receipt = db.execute('SELECT digest FROM _elichika_mv_song_pack_receipt WHERE live_id=?', (LIVE,)).fetchone() if table else None
            return {'title': title, 'revision': revision, 'catalogSha256': receipt[0] if receipt else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', default='adb')
    parser.add_argument('--serial', required=True)
    parser.add_argument('--old-apk', type=Path, required=True)
    parser.add_argument('--old-apk-sha256', required=True)
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--apk-sha256', required=True)
    parser.add_argument('--pack', type=Path, required=True)
    parser.add_argument('--pack-sha256', default=PACKAGE_SHA)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    ensure(all(SHA256.fullmatch(value) for value in (args.old_apk_sha256, args.apk_sha256, args.pack_sha256))
           and args.old_apk_sha256 != args.apk_sha256, 'Pin both distinct signed Android APKs and the released 0540 pack')
    report = {'status': 'IN_PROGRESS', 'stage': 'identify', 'oldApkSha256': args.old_apk_sha256,
              'apkSha256': args.apk_sha256, 'scope': 'signed Android package-manager upgrade and Stage revision'}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    try:
        package = pack_identity(args.pack, args.pack_sha256)
        device = Device(args.adb, args.serial)

        def booted():
            device.run('connect', args.serial, required=False)
            return device.run('shell', 'getprop', 'sys.boot_completed', required=False).strip() == '1'

        wait_for('the clean ARM64 Android guest', booted, 180)
        ensure(device.platform()['abi'] == 'arm64-v8a', 'The APK upgrade needs the disposable ARM64 guest')
        ensure(not device.run('shell', 'pm', 'path', APP, required=False).strip(), 'Elichika is already installed on the QA guest')
        ensure(not device.run('reverse', '--list').strip(), 'The QA guest is connected to an external test server')
        user = device.run('shell', 'cmd', 'activity', 'get-current-user').strip()
        ensure(user.isdecimal() and device.run('shell', 'id', '-u').strip() == '0',
               'The APK upgrade receipt needs read-only access to the disposable Android data directory')
        args.runtime_root = f'/data/user/{user}/com.tagundo.elichika/files'

        report['stage'] = 'old-apk-install'
        device.run('install', '--abi', 'arm64-v8a', '--no-streaming', str(args.old_apk), timeout=150)
        installed_apk(device, args.old_apk_sha256)
        with editor_ports(device) as (pid, admin_port, editor_port):
            ensure(not catalog(editor_port), 'The old signed APK already knows the 0540 MV')
            report['stage'] = 'old-stage-install'
            selection = upload_for_stage(editor_port, args.pack, package)
            report['oldStageInstall'] = old_install = {}
            start_install(admin_port, editor_port, selection, stage_open=True, receipt=old_install)
            device.require_pid(pid)
            old = verify_catalog(catalog(editor_port), require_original=False)
            old_registry = registry_snapshot(device, args.runtime_root)
            ensure(old_registry['title'] == old['title'] and old_registry['catalogSha256'] is None,
                   'The .7 Stage install did not produce the legacy MV registration without a receipt')
            report['legacyRegistry'] = old_registry
            device_hashes(device, args.runtime_root, package)

        report['stage'] = 'apk-update'
        device.run('install', '-r', '--abi', 'arm64-v8a', '--no-streaming', str(args.apk), timeout=150)
        installed_apk(device, args.apk_sha256)
        with editor_ports(device) as (pid, admin_port, editor_port):
            report['stage'] = 'retained-slot'
            retained = verify_catalog(catalog(editor_port))
            ensure(retained == {**old, 'preferredDeckType': 1},
                   'The APK update did not retain the existing 0540 native picker entry')
            installed_registry = registry_snapshot(device, args.runtime_root)
            ensure(installed_registry == old_registry, 'The APK update changed the legacy song before Stage confirmation')
            report['dataRetainedOnApkUpdate'] = True
            retained_files = device_hashes(device, args.runtime_root, package)

            verify_revision(device, pid, admin_port, editor_port, args, package, retained, retained_files, report)
            deployed = registry_snapshot(device, args.runtime_root)
            ensure(deployed == {'title': REVISION_TITLE, 'revision': old_registry['revision'] + 1,
                                'catalogSha256': report['revision']['package']['catalogSha256']},
                   'The upgraded APK did not persist the exact higher revision and new catalog digest')
            report['updatedRegistry'] = deployed
        report.update(status='PASS_EXACT_ANDROID_MV_SONG_PACK_UPGRADE', stage='finished')
    except Exception as error:
        report.update(status='FAIL_EXACT_ANDROID_MV_SONG_PACK_UPGRADE', error=str(error))
        raise
    finally:
        args.report.write_text(json.dumps(report, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
