#!/usr/bin/env python3
"""Compile and re-sign the exact public JP v5 IPA with its corner-hold UI."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_standalone_mv import add_library_load, preservation
from common import macho, require, run, sha256, verify_file, write_json
from package_ipa import archive_stage, extract_original, zip_inventory
from package_standalone import (SIGNER_SHA256, preserve_single_fat_wrappers,
                                safe_member, verify_signed_app)

PIN = {
    'name': 'SIFAS_JP_3.12.0_PlayCover_v5.ipa',
    'bytes': 63222269,
    'sha256': 'cc1e0c8d4c0d573b61351bac066832d07e4cb1aa776594a9ba525e21ccfbe6cb',
    'app': 'Payload/allstars.app/',
    'executable': 'allstars',
    'bundle_id': 'com.klab.lovelive.allstars',
    'main_sha256': '32177423acdecfa39fce1c7ed9d4f18d6ad57ed980b39d5967229a5c56221e6a',
    'main_uuid': 'a9bc7cec19e43a3e899dd2a3daa05723',
    'feature_sha256': 'bc27ed2cdab364f0fd23e6c59a0043892a3a33fb14a1c5f6f9968aad3488774e',
    'allowed_original_symlinks': {
        'Payload/allstars.app/Frameworks/CydiaSubstrate.framework/Libraries/SubstrateInjection.dylib':
            'SubstrateBootstrap.dylib',
    },
}
LIBRARY = 'SIFASCornerHold.dylib'
LOAD = '@executable_path/Frameworks/' + LIBRARY
SDK_COMMIT = '0222fd5413cf4b9af096f37b4621afa2688572f7'
SDK_TREE = '81466d46b666daa04ae3d2b0b9d5324f0f621359'
SOURCE_NAMES = ('SIFASMVCornerHold.mm', 'SIFASMVStandaloneAdapter.mm', 'SIFASMVStandaloneMenu.mm')
HEADER_NAMES = ('SIFASMVCornerHold.h', 'SIFASMVCornerHold.hpp', 'SIFASMVStandaloneAdapter.h')


def game_info(original, version):
    match = re.fullmatch(r'(20\d{2})\.(\d{2})\.(\d{2})\.([1-9]\d?)', version)
    require(match, 'Build version must be YYYY.MM.DD.N')
    year, month, day, revision = match.groups()
    datetime.date(int(year), int(month), int(day))
    require(original['CFBundleIdentifier'] == PIN['bundle_id'] and
            original['CFBundleExecutable'] == PIN['executable'] and
            original['CFBundleShortVersionString'] == '3.12.0' and
            not original.get('SIFASMVExportBuildVersion') and
            not original.get('ElichikaUnifiedHostEnabled'), 'Unexpected original game identity')
    return dict(original, CFBundleVersion=f'{year[2:]}{month}.{day}.{revision}', SIFASBuildVersion=version)


def build(source, work, output, sdk, toolchain, signer, version):
    source, work, output, sdk, toolchain, signer = [
        p.resolve() for p in (source, work, output, sdk, toolchain, signer)]
    require(not work.exists() and not output.exists(), 'Use fresh build and output paths')
    require(sha256(signer) == SIGNER_SHA256, 'Unexpected Linux signer bytes')
    require(run(['git', 'rev-parse', 'HEAD'], cwd=sdk.parent, capture=True).strip() == SDK_COMMIT,
            'SDK source commit differs')
    require(run(['git', 'rev-parse', 'HEAD:' + sdk.name], cwd=sdk.parent, capture=True).strip() == SDK_TREE,
            'SDK tree differs')
    require(not run(['git', 'status', '--porcelain', '--', sdk.name], cwd=sdk.parent, capture=True).strip(),
            'SDK contents changed')
    verify_file(source, PIN)
    native = Path(__file__).resolve().parents[2] / 'native'
    build_script = Path(__file__).resolve()
    helper_paths = [build_script.with_name('package_standalone.py'), build_script.with_name('verify_adhoc_pages.py')]
    helper_paths += [build_script.parents[1] / name for name in
                     ('build_standalone_mv.py', 'common.py', 'package_ipa.py', 'signature_proof.py')]
    source_paths = [native / name for name in SOURCE_NAMES + HEADER_NAMES] + [build_script, *helper_paths]
    pins = {p.name: sha256(p) for p in source_paths}
    source_root = build_script.parents[4]
    source_commit = None
    if (source_root / '.git').exists():
        require(not run(['git', 'status', '--porcelain', '--', *source_paths], cwd=source_root, capture=True).strip(),
                'Use committed JP client sources for a release receipt')
        source_commit = run(['git', 'rev-parse', 'HEAD'], cwd=source_root, capture=True).strip()
    app_main = PIN['app'] + PIN['executable']
    with zipfile.ZipFile(source) as original:
        zip_inventory(original, PIN)
        executable = original.read(app_main)
        require(hashlib.sha256(executable).hexdigest() == PIN['main_sha256'], 'JP executable bytes differ')
        feature = original.read(PIN['app'] + 'Frameworks/SIFASFeatures.dylib')
        require(hashlib.sha256(feature).hexdigest() == PIN['feature_sha256'], 'JP feature library bytes differ')
        require(LOAD.encode() not in executable and b'SIFASMVExport.dylib' not in executable,
                'JP original must not load the corner or MV export library')
        patched, load_bytes = add_library_load(executable, LOAD)
        info = game_info(plistlib.loads(original.read(PIN['app'] + 'Info.plist')), version)
    work.mkdir(parents=True)
    objects = []
    for name in SOURCE_NAMES:
        obj = work / f'{Path(name).stem}.o'
        command = [toolchain / 'clang++', '-target', 'arm64-apple-ios13.0', '-isysroot', sdk,
                   '-isystem', sdk / 'usr/include/c++/v1', '-std=c++17', '-fobjc-arc', '-fblocks',
                   '-fvisibility=hidden', '-O2', '-Wno-deprecated-declarations', '-Wno-nullability-completeness',
                   '-DSIFAS_STANDALONE=1', '-DSIFAS_JP_CORNER_ONLY=1', '-c', native / name, '-o', obj]
        run(command)
        objects.append(obj)
    dylib = work / LIBRARY
    link = [toolchain / 'ld64.lld', '-dylib', '-arch', 'arm64', '-platform_version', 'ios', '13.0', '16.5',
            '-syslibroot', sdk, '-install_name', LOAD, '-no_adhoc_codesign', '-o', dylib, *objects]
    for framework in ('Foundation', 'CoreFoundation', 'CoreGraphics', 'UIKit'):
        link += ['-framework', framework]
    run(link + ['-lSystem', '-lc++'])
    require(macho(dylib, platform=2, kind=6)['install_name'] == LOAD, 'Unexpected library install name')
    symbols = run([toolchain / 'llvm-nm', dylib], capture=True)
    require('installStandaloneCornerHold' in symbols and 'installStandaloneExportMenu' in symbols and
            'ElichikaPresentMVExportMenu' not in symbols and 'SIFASMVExportBootstrap' not in symbols and
            'SIFASMVStandaloneAudioCall' not in symbols, 'JP library scope changed')
    stage = work / 'stage'
    stage.mkdir()
    extract_original(source, stage, PIN)
    app = stage / PIN['app']
    (stage / app_main).write_bytes(patched)
    inserted = app / 'Frameworks' / LIBRARY
    shutil.copy2(dylib, inserted)
    (app / 'Info.plist').write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY, sort_keys=False))
    with (work / 'signer.log').open('w') as log:
        subprocess.run([signer, 'sign', '-C', '/dev/null', app], check=True, stdout=log, stderr=subprocess.STDOUT)
    wrappers = preserve_single_fat_wrappers(source, stage, app, PIN['bundle_id'], signer)
    signature = verify_signed_app(app)
    original_code = preservation(source, stage, PIN, info, patched, LIBRARY)
    require(app_main in original_code['MachO_signing_only_or_exact_main_patch_proofs'],
            'Main executable preservation proof missing')
    require(macho(stage / app_main, platform=2, kind=2)['uuid'] == PIN['main_uuid'],
            'Signed main lost its original identity')
    output.parent.mkdir(parents=True, exist_ok=True)
    archive_stage(stage, source, output)
    with zipfile.ZipFile(output) as archive:
        require(archive.testzip() is None, 'Packaged ZIP CRC differs')
        entries = archive.infolist()
        for row in entries:
            path = safe_member(stage, row.filename)
            if row.is_dir():
                require(path.is_dir(), 'Packaged directory differs: ' + row.filename)
            elif path.is_symlink():
                require(archive.read(row) == os.readlink(path).encode(), 'Packaged symlink differs: ' + row.filename)
            else:
                with archive.open(row) as stream:
                    require(hashlib.file_digest(stream, 'sha256').hexdigest() == sha256(path),
                            'Packaged file differs: ' + row.filename)
    verify_file(source, PIN)
    require(pins == {p.name: sha256(p) for p in source_paths}, 'Source files changed during the build')
    report = {'build': version, 'variant': 'JP_STANDALONE_CORNER_HOLD', 'original': PIN,
              'source_commit': source_commit, 'source_sha256': pins, 'SDK_commit': SDK_COMMIT,
              'compiler': run([toolchain / 'clang++', '--version'], capture=True).splitlines()[0],
              'native_load': LOAD, 'added_main_load_bytes': load_bytes, 'signature': signature,
              'code_and_payload_preservation': original_code, 'restored_fat_wrappers': wrappers,
              'exact_zip_members_verified': len(entries), 'PlayCover_gameplay_tested': False,
              'features': {'corner_hold_area_and_time': True, 'MP4_export': False},
              'output': {'name': output.name, 'bytes': output.stat().st_size, 'sha256': sha256(output)}}
    write_json(work / 'package-proof.json', report)
    print(f'{report["output"]["sha256"]}  {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('source', 'work', 'output', 'sdk', 'toolchain', 'signer'):
        parser.add_argument('--' + option, type=Path, required=True)
    parser.add_argument('--version', required=True)
    build(**vars(parser.parse_args()))
