#!/usr/bin/env python3
"""Import a sealed unified IPA using real PlayCover and probe its MV UI on an ARM Mac."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import subprocess
import time
import urllib.request
import zipfile

from playcover_mv_startup_evidence import capture_startup

PLAYCOVER = 'io.playcover.PlayCover'
PLAYCOVER_DMG = 'https://github.com/PlayCover/PlayCover/releases/download/4.0.0-prerelease/PlayCover_4.0.0-prerelease.dmg'
PLAYCOVER_SHA = '54e01381205ed7de05f8316ca229eab39ab8f6202b0dda4de07e98396e64d79e'
GAME = 'com.klab.lovelive.allstars.global'
EDITOR_FILES = ('web/index.html', 'web/static/mv-studio.js', 'web/static/mv-studio-native.js', 'web/static/mv-studio.css')
MANAGEMENT = ('Server and game settings', '서버·게임 설정', 'サーバー・ゲーム設定')
PICKER = ('Load MV from game', '게임에서 MV 불러오기', 'ゲームからMVを読み込む')
FOLLOW = ('Follow playhead', '재생 위치 따라가기', '再生位置に追従')
HIDE = ('Hide entries not in the MV list', 'MV 목록에 없는 항목 숨기기', 'MV一覧にない項目を非表示')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def candidate(directory, source):
    require(re.fullmatch('[a-f0-9]{40}', source), 'Use the complete IPA producer source commit')
    manifest = directory / 'candidate-manifest.json'
    require(manifest.is_file() and manifest.stat().st_size < 1024 * 1024, 'Candidate manifest is missing or oversized')
    metadata = json.loads(manifest.read_text())
    require(metadata['source']['source_sha'] == source, 'Candidate manifest source differs from the producer commit')
    require(metadata['actual_Mac_native_imports_verified'] is True, 'Producer did not finish normal IPA gates')
    receipt = metadata['IPA']
    name = receipt['name']
    require(Path(name).name == name and name.endswith('-UNTESTED-iPhone-iPad.ipa'), 'Candidate is not the normal integrated IPA')
    ipa = directory / name
    require(ipa.is_file() and not ipa.is_symlink() and ipa.stat().st_size == receipt['bytes'] and
            digest(ipa) == receipt['sha256'], 'Exact IPA bytes differ from the sealed delivery manifest')
    with zipfile.ZipFile(ipa) as archive:
        infos = [entry for entry in archive.namelist() if re.fullmatch(r'Payload/[^/]+\.app/Info\.plist', entry)]
        require(len(infos) == 1, 'IPA must contain one normal root app')
        info = plistlib.loads(archive.read(infos[0]))
        require(info['CFBundleIdentifier'] == GAME, 'Unexpected integrated IPA bundle identity')
        root = infos[0].removesuffix('Info.plist')
        names = archive.namelist()
        hashes = {}
        for editor in EDITOR_FILES:
            relative = 'ElichikaResources/python-app/modtools/webtools/' + editor
            member = root + relative
            require(names.count(member) == 1, f'Expected one bundled editor asset for {editor}')
            hashes[relative] = hashlib.sha256(archive.read(member)).hexdigest()
    return ipa, info, hashes, receipt['sha256']


def command(*argv, timeout=90):
    return subprocess.run([str(value) for value in argv], check=True, capture_output=True, timeout=timeout).stdout


def wait_for(check, seconds, message, interval=.8):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        observation = check()
        if observation:
            return observation
        time.sleep(interval)
    raise RuntimeError(message)


def validate_install(app, expected, hashes):
    info = plistlib.loads((app / 'Info.plist').read_bytes())
    executable = info['CFBundleExecutable']
    require(info['CFBundleIdentifier'] == GAME and executable == expected['CFBundleExecutable'] and
            Path(executable).name == executable and (app / executable).is_file(), 'Imported app identity differs')
    for relative, expected_hash in hashes.items():
        path = app / relative
        require(path.is_file() and path.resolve().is_relative_to(app.resolve()) and digest(path) == expected_hash,
                f'Imported app does not carry the exact IPA asset {relative}')
    return info


def run(args, report, save):
    def start(stage):
        report['stage'] = stage
        save()
        print(stage, flush=True)

    start('sealed-ipa')
    ipa, original_info, hashes, ipa_hash = candidate(args.candidate, args.source)
    report.update(ipa=ipa.name, ipa_sha256=ipa_hash, bundled_editor_sha256=hashes)
    save()
    start('apple-silicon-gui-host')
    require(platform.system() == 'Darwin' and platform.machine() == 'arm64' and
            command('sysctl', '-n', 'hw.optional.arm64').strip() == b'1', 'Actual Apple Silicon macOS required')
    command('pgrep', '-x', 'WindowServer')
    require(os.environ.get('GITHUB_ACTIONS') == 'true', 'Use a disposable GitHub-hosted Mac for the import smoke')
    helper = args.work / 'observe-mv'
    command('xcrun', 'swiftc', '-swift-version', '5', Path(__file__).with_name('PlayCoverMVRuntimeSmoke.swift'),
            '-o', helper, timeout=120)

    def observe(bundle, action='observe', *values):
        return json.loads(command(helper, bundle, action, *values, timeout=12))

    require(all(observe(bundle, 'process')['applications'] == 0 for bundle in (PLAYCOVER, GAME)), 'Existing PlayCover/game process')
    installed = Path.home() / 'Library/Containers/io.playcover.PlayCover/Applications' / (GAME + '.app')
    require(not installed.exists(), 'Existing PlayCover import would invalidate a cold-file proof')
    start('real-playcover-app')
    dmg = args.work / 'PlayCover.dmg'
    with urllib.request.urlopen(PLAYCOVER_DMG, timeout=90) as response, dmg.open('xb') as file:
        while chunk := response.read(1024 * 1024):
            file.write(chunk)
    require(digest(dmg) == PLAYCOVER_SHA, 'Pinned PlayCover image hash differs')
    mounted = plistlib.loads(command('hdiutil', 'attach', '-nobrowse', '-readonly', '-plist', dmg, timeout=120))
    volume = next(Path(row['mount-point']) for row in mounted['system-entities'] if 'mount-point' in row)
    playcover_app = Path('/Applications/PlayCover.app')
    try:
        require(not playcover_app.exists(), 'Existing PlayCover installation on this runner')
        try:
            command('ditto', volume / 'PlayCover.app', playcover_app)
        except subprocess.CalledProcessError:
            command('sudo', '-n', 'ditto', volume / 'PlayCover.app', playcover_app)
    finally:
        command('hdiutil', 'detach', volume)
    command('codesign', '--verify', '--deep', '--strict', playcover_app)
    for key, enabled in [('AlwaysInstallPlayTools', 'true'), ('ShowInstallPopup', 'false'), ('ShowAppStorePopup', 'false')]:
        command('defaults', 'write', PLAYCOVER, key, '-bool', enabled)
    command('open', '-a', playcover_app)
    playcover = wait_for(lambda: (row if (row := observe(PLAYCOVER, 'process'))['applications'] == 1 else None),
                         30, 'Pinned PlayCover failed to launch')
    require(Path(playcover['bundle_path']).resolve() == playcover_app.resolve(), 'Unexpected PlayCover executable')
    report['playcover'] = {'dmg_sha256': PLAYCOVER_SHA, 'pid': playcover['pid']}
    start('real-playcover-ipa-import')
    command('open', '-a', playcover_app, ipa)

    def imported():
        if not (installed / 'Info.plist').is_file() or not all((installed / entry).is_file() for entry in hashes):
            pc = observe(PLAYCOVER)
            prompt = next((label for label in ('Don’t Check', "Don't Check") if label in pc.get('labels', [])), None)
            if prompt and 'Check for updates automatically?' in pc.get('labels', []):
                observe(PLAYCOVER, 'activate')
                require(observe(PLAYCOVER, 'press', prompt).get('pressed') is True, 'Observed PlayCover update prompt could not be closed')
                if observe(PLAYCOVER, 'process')['applications'] == 0:
                    command('open', '-a', playcover_app, ipa)
            return None
        try:
            return validate_install(installed, original_info, hashes)
        except (OSError, KeyError, ValueError, RuntimeError):
            return None

    info = wait_for(imported, 240, 'No PlayCover-imported app with the exact IPA editor bytes was observed')
    report['actual_playcover_import'] = True
    start('playcover-import-signature')
    signatures = report['playcover_signature_checks'] = []

    def signature(label):
        args = ['/usr/bin/codesign', '--verify', '--deep', '--strict', str(installed)]
        check = subprocess.run(args, capture_output=True, text=True, timeout=30)
        row = {'phase': label, 'exit_code': check.returncode, 'stderr': check.stderr[-4096:]}
        if not signatures or signatures[-1] != row:
            signatures.append(row)
            save()
        return check.returncode == 0

    # PlayCover moves the app into place before it invokes its own final sign.
    # Keep the ordinary PlayCover launch available to apply its built-in repairs.
    try:
        wait_for(lambda: signature('before-launch'), 90, 'PlayCover did not seal the imported app before launch', interval=2)
        report['signature_verified_before_launch'] = True
    except RuntimeError:
        report['signature_verified_before_launch'] = False
    display = info.get('CFBundleDisplayName') or info['CFBundleName']
    require(Path(display).name == display and display not in ('.', '..'), 'Invalid PlayCover alias name')
    alias = Path.home() / 'Applications/PlayCover' / (display + '.app')
    start('normal-playcover-library-launch')
    wait_for(lambda: (alias / 'Info.plist').is_file() and (alias / info['CFBundleExecutable']).is_file(),
             30, 'PlayCover did not prepare its normal LaunchServices alias')
    require(plistlib.loads((alias / 'Info.plist').read_bytes()) == info and
            (alias / info['CFBundleExecutable']).resolve() == (installed / info['CFBundleExecutable']).resolve(),
            'The normal PlayCover alias targets a different executable')
    observe(PLAYCOVER, 'activate')
    launched_at = time.time()

    def select_library_tile():
        row = observe(PLAYCOVER, 'launch-tile', display)
        require(row.get('accessibility') and row.get('screen_capture_available'), 'Hosted Mac cannot operate PlayCover’s library window')
        report['last_playcover_library_observation'] = row
        save()
        return row['double_clicked']

    wait_for(select_library_tile, 30, 'No unique foreground PlayCover library tile accepted a double click', interval=1)
    report['actual_playcover_library_double_click'] = True
    save()
    process = wait_for(lambda: (row if (row := observe(GAME, 'process'))['applications'] == 1 else None),
                       45, 'No game process survived PlayCover’s ordinary library launch')
    expected_executable = (installed / info['CFBundleExecutable']).resolve()
    require(Path(process['executable_path']).resolve() == expected_executable and
            process.get('launched_at', 0) >= launched_at - 2, 'Game process did not come from this exact import and launch')
    report.update(process=process, actual_app_launch_observed=True)
    start('playcover-launch-signature')
    require(signature('after-launch'), 'PlayCover’s ordinary launch left the imported signature invalid')
    report['signature_verified_after_launch'] = True
    start('actual-management-mv-webview')

    def observed(action='observe', *values):
        row = observe(GAME, action, *values)
        report['last_observed_ui'] = row
        save()
        same_process = row['applications'] == 1 and all(row.get(field) == process[field] for field in ('pid', 'launched_at'))
        same_executable = Path(row.get('executable_path', '/')).resolve() == expected_executable
        if not same_process or not same_executable:
            report['startup_diagnostics'] = capture_startup(expected_executable, process['pid'], GAME, launched_at)
            raise RuntimeError('The exact launched application exited or changed identity')
        require(row['accessibility'] is True, 'Hosted macOS Accessibility permission is unavailable')
        return row

    last_press = {}

    def show_mv():
        ui = observed()
        labels = ui.get('labels', [])
        if any(label in labels for label in PICKER) and any(label in labels for label in FOLLOW):
            return ui
        buttons = ui.get('enabled_buttons', [])
        for label in ('3D MV', *MANAGEMENT):
            if label in buttons and time.monotonic() - last_press.get(label, -15) >= 10:
                observed('activate')
                if observed('press', label).get('pressed'):
                    last_press[label] = time.monotonic()
                break
        return None

    ready = wait_for(show_mv, 420, 'Management startup did not expose the actual MV editor and current playhead control', interval=2)
    start('actual-mv-picker')
    picker_label = next(label for label in PICKER if label in ready['labels'])
    observed('activate')
    require(observed('press', picker_label).get('pressed') is True, 'Actual game MV picker button did not accept a press')
    def picker_open():
        row = observed()
        return row if any(label in row.get('labels', []) for label in HIDE) else None

    opened = wait_for(picker_open, 20, 'Game MV picker did not expose the new list filter')
    report.update(actual_mv_editor_served=True, actual_mv_picker_observed=True, picker_ax=opened)
    start('game-process-survival')
    for _ in range(5):
        time.sleep(1)
        observed('process')
    validate_install(installed, original_info, hashes)
    report.update(status='PASS_EXACT_IPA_PLAYCOVER_MV_UI', survived_after_picker=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True)
    for folder in ('candidate', 'work', 'evidence'):
        parser.add_argument('--' + folder, type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    args.evidence.mkdir(parents=True)
    report = {'status': 'IN_PROGRESS', 'producer_source_sha': args.source, 'actual_playcover_import': False,
              'actual_app_launch_observed': False, 'actual_mv_editor_served': False, 'actual_mv_picker_observed': False,
              'native_mv_playback': 'NOT_RUN_NO_GAME_DATA_FIXTURE', 'physical_ios_validated': False}
    receipt = args.evidence / 'result.json'

    def save():
        receipt.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')

    try:
        run(args, report, save)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, zipfile.BadZipFile, subprocess.SubprocessError) as error:
        report.update(status='FAIL_EXACT_IPA_PLAYCOVER_MV_UI', error=str(error))
        if isinstance(error, subprocess.CalledProcessError):
            report['command_stderr'] = error.stderr.decode(errors='replace')[-4096:]
        raise
    finally:
        save()


if __name__ == '__main__':
    main()
