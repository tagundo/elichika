#!/usr/bin/env python3
"""Install, retry, and optionally update the 0540 package through the real Android app.

Run on a clean disposable device after launching the production APK. This
exercises the HTTP requests the app makes after a native file choice. It does
not simulate a SAF picker selection, rewrite files through ADB, or play Unity.
"""
import argparse
from contextlib import contextmanager
import hashlib
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode
import zipfile

from editor_transport_qa import APP, Device, ensure, wait_for

TOOL = 'install_mv_song_pack'
PACKAGE_SHA = '1d7fdb8bfa2fab89e87fecb968de02f220e7d7a2f31ba39072a172cdd0cb01f5'
LIVE, ASSET, STAGE, DIFFICULTY = 93000, 9300001, 1000601, 93000301
SHA256 = re.compile(r'[a-f0-9]{64}')
MAX_REPLY = 1024 * 1024
CATALOG_QUERY = '/api/mv-studio/catalog?' + urlencode(dict(region='gl', platform='android', native=1, search=LIVE))
SUCCESS = 'MV installed. Open 3D MV and choose Load MV from game.'
EDITOR_HEADERS = {'Host': '127.0.0.1:8770', 'Origin': 'http://127.0.0.1:8770'}
REVISION_TITLE = '0540 installation revision QA'


@contextmanager
def forwarded(device, android_port):
    raw = device.run('forward', 'tcp:0', f'tcp:{android_port}').strip()
    ensure(raw.isdecimal() and 0 < int(raw) < 65536, f'Invalid ADB forward for Android port {android_port}')
    try:
        yield int(raw)
    finally:
        device.run('forward', '--remove', 'tcp:' + raw, required=False)


@contextmanager
def request(port, path, *, data=None, headers=None, timeout=8):
    connection = HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        options = {'Origin': f'http://127.0.0.1:{port}', **(headers or {})}
        connection.request('GET' if data is None else 'POST', path, body=data, headers=options)
        yield connection.getresponse()
    finally:
        connection.close()


def json_request(port, path, body=None, *, data=None, headers=None, timeout=8):
    if body is not None:
        data = json.dumps(body).encode()
        headers = {'Content-Type': 'application/json', **(headers or {})}
    with request(port, path, data=data, headers=headers, timeout=timeout) as reply:
        raw = reply.read(MAX_REPLY + 1)
        ensure(len(raw) <= MAX_REPLY, f'Android response is oversized: {path}')
        value = json.loads(raw)
        ensure(reply.status == 200 and 'error' not in value,
               f'Android HTTP {reply.status} at {path.split("?")[0]}: {str(value.get("error", ""))[:500]}')
        return value


def pack_identity(path, expected):
    ensure(path.is_file() and 0 < path.stat().st_size <= 512 * 1024 * 1024, 'The selected release package is missing or oversized')
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    ensure(digest == expected, 'The supplied package bytes differ from the pinned release')
    with zipfile.ZipFile(path) as archive:
        metadata = archive.getinfo('manifest.json')
        ensure(metadata.file_size <= MAX_REPLY, 'Package manifest is oversized')
        manifest = json.loads(archive.read(metadata))
        ensure(manifest['schema'] == 'elichika.mv-song-pack/1' and manifest['liveId'] == LIVE and manifest['assetId'] == ASSET
               and manifest['region'] == 'gl' and manifest['nativeAssetPlatform'] == 'android', 'The archive is not the 0540 GL Android song')
        profile = manifest['targets']['editor']
        entry = archive.getinfo('catalog/editor.json')
        ensure(entry.file_size <= 8 * MAX_REPLY, 'Editor catalog delta is oversized')
        catalogs = json.loads(archive.read(entry))['catalogs']
    return {'sha256': digest, 'bytes': path.stat().st_size, 'name': path.with_suffix('.sifasmv').name,
            'catalogs': tuple(sorted(catalogs)), 'files': profile['files']}


def write_title_revision(path, expected, destination):
    """Build an editor-only catalog revision without editing or extracting the payload files."""
    original = pack_identity(path, expected)
    with zipfile.ZipFile(path) as source:
        manifest = json.loads(source.read('manifest.json'))
        profile = manifest['targets']['editor']
        ensure('replaces' not in profile and profile['files'] == original['files'],
               'The QA revision requires the original released editor profile')
        previous = source.read('catalog/editor.json')
        previous_digest = hashlib.sha256(previous).hexdigest()
        ensure(profile['catalog'] == {'bytes': len(previous), 'sha256': previous_digest},
               'The original editor catalog differs from its manifest')
        catalog = json.loads(previous)
        tables = catalog['catalogs']
        registry = tables['masterdata.db']['_elichika_mv_studio_song']
        (_, registry_row), = registry['rows']
        revision_index = registry['columns'].index('revision')
        old_revision = registry_row[revision_index]
        ensure(type(old_revision) is int and old_revision >= 1, 'Invalid released registry revision')
        registry_row[revision_index] = old_revision + 1
        registry_row[registry['columns'].index('title')] = REVISION_TITLE
        dictionaries = [name for name in tables if name.startswith('dictionary_')]
        ensure(dictionaries, 'The release catalog has no MV title dictionary')
        for name in dictionaries:
            entry = tables[name]['m_dictionary']
            (_, row), = entry['rows']
            ensure(row[entry['columns'].index('id')] == f'elichika_mv_studio_{LIVE}',
                   'The title dictionary does not belong to the released MV')
            row[entry['columns'].index('message')] = REVISION_TITLE

        changed = json.dumps(catalog, ensure_ascii=False, separators=(',', ':')).encode()
        catalog_digest = hashlib.sha256(changed).hexdigest()
        manifest['name'] = REVISION_TITLE
        manifest['targets'] = {'editor': profile}
        profile['replaces'] = profile['catalog']
        profile['catalog'] = {'bytes': len(changed), 'sha256': catalog_digest}
        with zipfile.ZipFile(destination, 'x') as output:
            output.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, separators=(',', ':')))
            output.writestr('catalog/editor.previous.json', previous)
            output.writestr('catalog/editor.json', changed)
            for digest in sorted({item['sha256'] for item in profile['files'].values()}):
                name = f'payload/{digest}'
                with source.open(name) as reader, output.open(name, 'w') as writer:
                    shutil.copyfileobj(reader, writer, length=256 * 1024)
    with destination.open('rb') as stream:
        package_digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {'name': destination.name, 'bytes': destination.stat().st_size, 'sha256': package_digest,
            'previousCatalogSha256': previous_digest, 'catalogSha256': catalog_digest,
            'baseRevision': old_revision, 'revision': old_revision + 1,
            'changedCatalogs': sorted(('masterdata.db', *dictionaries))}


def installed_apk(device, expected_sha):
    raw = device.run('shell', 'pm', 'path', APP).strip()
    ensure(re.fullmatch(r'package:/data/app/[A-Za-z0-9+=_.~/-]+/base\.apk', raw), 'Expected a single installed Elichika base APK')
    path = raw.removeprefix('package:')
    actual = device.run('shell', 'sha256sum', path, timeout=90).split()
    ensure(actual == [expected_sha, path], 'The installed Elichika APK differs from the production candidate')
    return path


def ready_tool(port):
    try:
        tools = json_request(port, '/api/tools?lang=en', timeout=3)['tools']
    except (OSError, HTTPException, ValueError):
        return False
    tool = next((item for item in tools if item['id'] == TOOL), None)
    ensure(tool is not None, 'The installed APK does not expose Install MV')
    field, = tool['fields']
    picker = field['file_add']
    ensure(field['name'] == 'addon' and picker['max_files'] == 1 and set(picker['extensions']) == {'sifasmv', 'zip'},
           'The installed single-file picker does not accept both MV suffixes')
    return True


def upload(admin_port, path, package):
    name, size = package['name'], package['bytes']
    batch = json_request(admin_port, f'/api/addon-files/{TOOL}/batch', {'files': [{'name': name, 'size': size}]})
    ensure(re.fullmatch(r'[a-f0-9]{32}', batch['token']), 'Malformed upload ticket from the installed app')
    query = urlencode({'name': name, 'batch': batch['token'], 'index': 0})
    with path.open('rb') as stream:
        reply = json_request(admin_port, f'/api/addon-files/{TOOL}?{query}', data=stream, timeout=60,
                             headers={'Content-Type': 'application/octet-stream', 'Content-Length': str(size)})
        ensure(stream.tell() == size, 'The whole selected file was not streamed to the Android uploader')
    file = reply['file']
    selected = file['value']
    ensure(file['label'] == name and Path(selected).name == selected and '\\' not in selected and selected.endswith('.sifasmv'),
           'The app returned an invalid canonical upload selection')
    return selected


def upload_for_stage(editor_port, path, package):
    query = urlencode({'name': package['name']})
    with path.open('rb') as stream:
        reply = json_request(editor_port, '/api/fs/import-file?' + query, data=stream, timeout=60, headers={
            **EDITOR_HEADERS, 'Content-Type': 'application/octet-stream', 'Content-Length': str(package['bytes']),
        })
        ensure(stream.tell() == package['bytes'], 'The full MV pack was not sent through the editor file importer')
    selected = reply['path']
    ensure(isinstance(selected, str) and selected.startswith('/') and Path(selected).name == package['name'],
           'The editor did not return the imported file path')
    return selected


def stage_review(editor_port, selected, expected_title):
    reviewed = json_request(editor_port, '/api/mv-studio/open?lang=en', {'path': selected}, headers=EDITOR_HEADERS)
    identity = reviewed['songPack']
    ensure(identity['liveId'] == LIVE and identity['assetId'] == ASSET and identity['region'] == 'gl'
           and identity['platform'] == 'android', 'The Stage file-open review did not identify the 0540 package')
    if expected_title is not None:
        ensure(identity['name'] == expected_title, 'The Stage file-open review did not show the revised MV title')
    token = reviewed['reviewToken']
    ensure(isinstance(token, str) and token, 'Missing Stage file-open review token')
    return token


def start_install(admin_port, editor_port, selected, *, stage_open, receipt, previous=None, expected_title=None):
    if stage_open:
        token = stage_review(editor_port, selected, expected_title)
        ensure(catalog(editor_port) == ([] if previous is None else [previous]),
               'Review changed the actual native MV catalog before confirmation')
        response = json_request(editor_port, '/api/mv-studio/open?lang=en',
                                {'path': selected, 'installSongPack': True, 'reviewToken': token},
                                headers=EDITOR_HEADERS)
        finish_install(editor_port, response['job_id'], stage_open=True, receipt=receipt)
    else:
        response = json_request(admin_port, f'/api/run/{TOOL}?lang=en', {'addon': [selected]})
        finish_install(admin_port, response['job_id'], stage_open=False, receipt=receipt)


def finish_install(port, job_id, *, stage_open, receipt):
    ensure(re.fullmatch(r'[a-f0-9]{12}', job_id), 'Malformed Android installation job ID')
    receipt.update(job=job_id, progress=[], logs=[])
    deadline = time.monotonic() + 180
    with request(port, f'/api/jobs/{job_id}/events', timeout=12,
                 headers=EDITOR_HEADERS if stage_open else None) as stream:
        ensure(stream.status == 200 and stream.getheader('Content-Type', '').startswith('text/event-stream'),
               'No status stream from the Android installer')
        while time.monotonic() < deadline:
            line = stream.readline(16385)
            ensure(line and len(line) <= 16384, 'The Android install status stream ended early or exceeded its event limit')
            if not line.startswith(b'data: '):
                continue
            payload = json.loads(line[6:])
            if payload.get('type') == 'progress':
                receipt['progress'].append([payload['done'], payload['total']])
            elif payload.get('type') == 'log':
                receipt['logs'] = (receipt['logs'] + [str(payload.get('line', ''))[:1000]])[-16:]
            elif payload.get('type') == 'installed-mv':
                ensure(stage_open and 'installedMv' not in receipt, 'Unexpected Android file-open result')
                receipt['installedMv'] = payload['installedMv']
            elif payload.get('type') == 'done':
                receipt['status'] = payload['status']
                receipt['summary'] = payload['summary']
                ensure(payload['status'] == 'done',
                       f'The actual Android original-editor install failed: {payload["summary"]}')
                if stage_open:
                    expected = {'region': 'gl', 'platform': 'android', 'liveId': LIVE, 'assetId': ASSET,
                                'pickerStageId': STAGE, 'target': 'editor'}
                    result = receipt.get('installedMv') or {}
                    ensure(all(result.get(key) == value for key, value in expected.items()),
                           'Stage file-open did not return the exact original-engine selection')
                else:
                    ensure(SUCCESS in payload['summary'], 'Android chose a different MV install target')
                ensure(receipt['progress'][-1:] == [[1, 1]], 'The Android job reported no completed installation progress')
                return
    raise RuntimeError('Timed out waiting for the Android installation job')


def catalog(port):
    result = json_request(port, CATALOG_QUERY)
    ensure(result['region'] == 'gl' and result['platform'] == 'android', 'The real editor returned a different catalog profile')
    return [song for song in result['songs'] if song['id'] == LIVE]


def verify_catalog(rows, *, require_original=True):
    ensure(len(rows) == 1 and rows[0]['inMvList'] is True, 'The installed custom song is missing from the native-only MV list')
    song, = rows
    preferred_deck = song.get('preferredDeckType')
    ensure(not require_original or (type(preferred_deck) is int and preferred_deck == 1),
           'The registered 0540 MV does not prefer the Original deck in the Android picker')
    ensure(len(song['variants']) == 1, 'The custom song has an unexpected number of native variants')
    variant, = song['variants']
    identity = {'id': ASSET, 'pickerStageId': STAGE, 'nativeDifficultyId': DIFFICULTY, 'source': 'mv'}
    ensure(all(variant.get(key) == value for key, value in identity.items()), f'The native MV route differs: {variant}')
    return song


def device_hashes(device, root, package):
    names = [f'assets/db/gl/{catalog}' for catalog in package['catalogs']] + list(package['files'])
    ensure(all(re.fullmatch(r'[A-Za-z0-9_./-]+', name) and '..' not in name.split('/') and not name.startswith('/')
               for name in names), 'The pinned pack has unexpected Android paths')
    paths = [f'{root}/{name}' for name in names]
    rows = device.run('shell', 'sha256sum', *paths, timeout=90).splitlines()
    result = {}
    ensure(len(rows) == len(names), 'The rooted Android read did not return every requested file')
    for row, path, name in zip(rows, paths, names):
        digest, actual = row.split()
        ensure(SHA256.fullmatch(digest) and actual == path, f'Wrong Android file read: {name}')
        result[name] = digest
    ensure(all(result[name] == item['sha256'] for name, item in package['files'].items()),
           'Android did not publish the exact chart, motion, or asset bytes from the selected package')
    return result


def verify_revision(device, pid, admin_port, editor_port, args, package, installed, initial_files, report):
    with TemporaryDirectory(prefix='android-mv-revision-qa-') as directory:
        replacement = Path(directory) / '0540-revision-qa.sifasmv'
        revision = write_title_revision(args.pack, args.pack_sha256, replacement)
        report['revision'] = proof = {'package': revision, 'installs': []}
        report['stage'] = 'revision-open'
        selected = upload_for_stage(editor_port, replacement, revision)
        applied = {}
        proof['installs'].append(applied)
        start_install(admin_port, editor_port, selected, stage_open=True, receipt=applied,
                      previous=installed, expected_title=REVISION_TITLE)
        device.require_pid(pid)
        deployed = verify_catalog(catalog(editor_port))
        ensure(deployed == {**installed, 'title': REVISION_TITLE},
               'The Android update did not preserve the existing native MV slot with its revised title')
        proof['installed'] = deployed
        if initial_files is not None:
            changed = device_hashes(device, args.runtime_root, package)
            paths = [path for path in sorted(changed) if changed[path] != initial_files[path]]
            ensure(paths == [f'assets/db/gl/{name}' for name in revision['changedCatalogs']],
                   'The Android update changed files beyond its managed song registry and title dictionaries')
            proof['changedFiles'] = paths
        report['stage'] = 'revision-retry'
        retried = {'retry': True}
        proof['installs'].append(retried)
        start_install(admin_port, editor_port, selected, stage_open=True, receipt=retried,
                      previous=deployed, expected_title=REVISION_TITLE)
        device.require_pid(pid)
        ensure(retried['job'] != applied['job'], 'The revised MV retry did not create a second Android job')
        ensure(verify_catalog(catalog(editor_port)) == deployed, 'The revised MV retry changed the deployed native slot')
        if initial_files is not None:
            ensure(device_hashes(device, args.runtime_root, package) == changed,
                   'Reinstalling the revision changed its Android catalog or files')
            proof['androidFilesUnchangedOnRetry'] = True
        proof['retryNativeCatalogIdentical'] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--adb', default='adb')
    parser.add_argument('--serial', required=True)
    parser.add_argument('--pack', type=Path, required=True)
    parser.add_argument('--pack-sha256', default=PACKAGE_SHA)
    parser.add_argument('--apk-sha256', required=True)
    parser.add_argument('--runtime-root', help='Optional readable app-private runtime root on a disposable rooted Android')
    parser.add_argument('--entry-point', choices=('admin', 'stage-open'), default='admin')
    parser.add_argument('--also-admin', action='store_true', help='Verify Install MV uploads after installing through Stage')
    parser.add_argument('--verify-revision', action='store_true', help='Apply and retry a title-only revision through Stage')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    ensure(all(SHA256.fullmatch(hash_value) for hash_value in (args.apk_sha256, args.pack_sha256)), 'Use complete SHA-256 pins')
    if args.runtime_root:
        ensure(re.fullmatch(r'/data/(?:user/[0-9]+|data)/com\.tagundo\.elichika/files', args.runtime_root),
               'The optional Android evidence root must be Elichika’s private files directory')
    stage_open = args.entry_point == 'stage-open'
    ensure(not args.also_admin or stage_open, 'The additional Install MV check follows Stage file open')
    ensure(not args.verify_revision or stage_open, 'The MV revision check follows Stage file open')
    report = {'status': 'IN_PROGRESS', 'scope': 'actual Android upload API, install, and native catalog; no SAF interaction or playback',
              'entryPoint': args.entry_point,
              'apkSha256': args.apk_sha256, 'stage': 'identify', 'installs': []}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    try:
        package = pack_identity(args.pack, args.pack_sha256)
        report['package'] = {key: package[key] for key in ('name', 'sha256', 'bytes')}
        device = Device(args.adb, args.serial)
        apk_path = installed_apk(device, args.apk_sha256)
        device_pid = device.pid()
        ensure(device_pid is not None, 'Launch Elichika’s normal activity and open a tools tab before running the install smoke')
        shell_uid = device.run('shell', 'id', '-u').strip()
        ensure(shell_uid.isdecimal(), 'Could not read the Android ADB shell UID')
        selinux = device.run('shell', 'getenforce', required=False).strip()
        report.update(apkPath=apk_path, devicePlatform=device.platform(), pid=device_pid,
                      adbShellUid=int(shell_uid), selinux=selinux or 'unavailable')
        if args.runtime_root:
            ensure(shell_uid == '0', 'The optional direct Android file receipts need an already-rooted disposable device')
            device.run('shell', 'test', '-r', f'{args.runtime_root}/assets/db/gl/masterdata.db')
        with forwarded(device, 8772) as admin_port, forwarded(device, 8770) as editor_port:
            report['stage'] = 'before-install'
            wait_for('the installed Android MV file picker', lambda: ready_tool(admin_port), 60, interval=.5)
            device.require_pid(device_pid)
            report['before'] = catalog(editor_port)
            ensure(not report['before'], 'Use a clean Android runtime without the 0540 MV')
            report['stage'] = 'upload'
            choice = (upload_for_stage(editor_port, args.pack, package) if stage_open
                      else upload(admin_port, args.pack, package))
            report['uploadedSelection'] = Path(choice).name
            ensure(not catalog(editor_port), 'Selecting a file unexpectedly installed the MV before Run')
            report['stage'] = 'install'
            receipt = {}
            report['installs'].append(receipt)
            start_install(admin_port, editor_port, choice, stage_open=stage_open, receipt=receipt)
            device.require_pid(device_pid)
            report['installed'] = verify_catalog(catalog(editor_port))
            initial_files = device_hashes(device, args.runtime_root, package) if args.runtime_root else None
            report['stage'] = 'retry'
            retry = {'retry': True}
            report['installs'].append(retry)
            start_install(admin_port, editor_port, choice, stage_open=stage_open, receipt=retry, previous=report['installed'])
            device.require_pid(device_pid)
            ensure(retry['job'] != receipt['job'], 'Retry did not create a distinct Android job')
            report['retried'] = verify_catalog(catalog(editor_port))
            ensure(report['retried'] == report['installed'], 'Retry changed the actual native catalog entry')
            if args.runtime_root:
                report['androidFileSha256'] = device_hashes(device, args.runtime_root, package)
                ensure(report['androidFileSha256'] == initial_files, 'Retry changed the writable Android catalogs or payload bytes')
                report['androidFilesUnchangedOnRetry'] = True
            if args.also_admin:
                report['stage'] = 'admin-upload'
                choice = upload(admin_port, args.pack, package)
                if args.runtime_root:
                    saved = f'{args.runtime_root}/assets/package/mvsong/{choice}'
                    ensure(device.run('shell', 'sha256sum', saved, timeout=45).split() == [package['sha256'], saved],
                           'The Android installer did not preserve the uploaded file in private storage')
                    report['androidPrivateUploadSha256'] = package['sha256']
                admin = {}
                report['adminInstall'] = admin
                start_install(admin_port, editor_port, choice, stage_open=False, receipt=admin)
                device.require_pid(device_pid)
                ensure(verify_catalog(catalog(editor_port)) == report['installed'],
                       'Install MV after a private upload changed the native catalog entry')
                if args.runtime_root:
                    ensure(device_hashes(device, args.runtime_root, package) == initial_files,
                           'Install MV after a private upload changed the catalog or payload bytes')
            if args.verify_revision:
                verify_revision(device, device_pid, admin_port, editor_port, args, package,
                                report['installed'], initial_files, report)
            report.update(status='PASS_EXACT_ANDROID_MV_SONG_PACK', stage='finished', retryNativeCatalogIdentical=True)
    except Exception as error:
        report.update(status='FAIL_EXACT_ANDROID_MV_SONG_PACK', error=str(error))
        raise
    finally:
        args.report.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
