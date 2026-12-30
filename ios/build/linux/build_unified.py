#!/usr/bin/env python3
"""Cross-build the unified iPhone/iPad IPA on Linux.

The official scripts do the work: build_native.py, build_payload.py and package_ipa.py run unchanged with LLVM,
the Theos SDK and rcodesign in place of Xcode's tools. CPython, its wheels and the codecs need Xcode, so their exact
bytes and signatures come from the pinned release after proving that nothing they are built from has changed since.

No simulator gate and no device run here. The IPA says so in its provenance and is no full-candidate of run_build.py.
"""
from __future__ import annotations
import argparse
import contextlib
from datetime import datetime, timezone
import functools
import hashlib
import json
import os
from pathlib import Path
import plistlib
import posixpath
import re
import shutil
import sys
import types
from unittest import mock
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parents[1] / 'runtime')]
import build_native
import build_payload
import package_ipa
import provision
from build_codecs import verify_sources
from common import (REGIONS, ROOT, inventory, macho_bytes, region_lock, require, run, safe_name, sha256, source_identity, stream_copy,
                    verify_file, write_json)
from compile_standalone import SDK_COMMIT, SDK_TREE
from package_standalone import SIGNER_SHA256, preserve_single_fat_wrappers, verify_signed_app
from signature_proof import is_macho, slices

LOCK = HERE / 'unified.lock.json'
TRIPLE = 'arm64-apple-ios13.0'
APP = 'ElichikaResources/python-app/'
HOST = 'Frameworks/ElichikaHost.framework/ElichikaHost'
HELPER = 'Frameworks/CydiaSubstrate.framework/Commands/cynject'
SCOPE = 'Linux cross build with LLVM and the Theos SDK: no Xcode, no simulator gate and no device ran'


class AppleTools:
    """The Apple commands the official scripts call, answered by LLVM and rcodesign."""

    def __init__(self, sdk, toolchain, signer, go, work, lock):
        self.sdk, self.toolchain, self.signer, self.go = (Path(p).resolve() for p in (sdk, toolchain, signer, go))
        commit = run(['git', 'rev-parse', 'HEAD'], cwd=self.sdk.parent, capture=True).strip()
        tree = run(['git', 'rev-parse', 'HEAD:' + self.sdk.name], cwd=self.sdk.parent, capture=True).strip()
        changed = run(['git', 'status', '--porcelain', '--', self.sdk.name], cwd=self.sdk.parent, capture=True)
        require((commit, tree, changed.strip()) == (SDK_COMMIT, SDK_TREE, ''), 'The Theos SDK is not the pinned checkout')
        require(sha256(self.signer) == SIGNER_SHA256, 'Unexpected Linux signer bytes')
        self.cxx, self.cc = str(self.toolchain / 'clang++'), str(self.toolchain / 'clang')
        # Go and the packager look these up by their plain names.
        self.work = Path(work).resolve()
        self.names = self.work / 'tools'
        self.names.mkdir(parents=True)
        for name in ('ar', 'ranlib', 'nm'):
            (self.names / name).symlink_to(self.toolchain / ('llvm-' + name))
        self.path = os.pathsep.join((str(self.names), str(self.go / 'bin'), os.environ['PATH']))
        version = self.run(['go', 'version'], capture=True).split()[2]
        require(version == lock['go_version'], f"Go {lock['go_version']} is required, not {version}")
        self.builtin = self.availability(self.work, lock['availability_builtin'])
        self.game = None

    def availability(self, work, pin):
        """@available needs __isPlatformVersionAtLeast, which Xcode links from its compiler-rt."""
        source, target = work / pin['name'], work / 'os_version_check.o'
        with urllib.request.urlopen(pin['url'], timeout=60) as incoming, source.open('xb') as output:
            stream_copy(incoming, output, size=pin['bytes'], digest=pin['sha256'])
        run([self.cc, '-target', TRIPLE, '-isysroot', self.sdk, '-std=c11', '-O2', '-fvisibility=hidden',
             '-c', source, '-o', target])
        return target

    def settings(self, sdk):
        require(sdk == 'iphoneos', 'Only the device target can be cross-built')
        return str(self.sdk), self.cxx, self.cc, TRIPLE

    def run(self, command, *, cwd=None, env=None, capture=False):
        command = [str(part) for part in command]
        if command[0] == 'codesign':
            require('--verify' in command, 'Signing goes through rcodesign')
            verify_signed_app(Path(command[-1]))
            return ''
        if command[0] == self.cxx:
            # Debug symbols name the checkout and the work folder relatively. dsymutil then reads its objects from there.
            maps = {Path(cwd): '.', self.work: 'build', self.sdk: self.sdk.name, self.toolchain.parent: 'llvm'}
            command[1:1] = ['-isystem', str(self.sdk / 'usr/include/c++/v1'), '-fuse-ld=lld', str(self.builtin),
                            *(f'-ffile-prefix-map={path}={name}' for path, name in maps.items()),
                            f'-Wl,-oso_prefix,{self.work}/']
            cwd = self.work
        result = run(command, cwd=cwd, env={**(env or os.environ), 'PATH': self.path, 'TMPDIR': str(self.work)}, capture=capture)
        if command[0] == self.cxx:
            for table in Path(command[-1]).parent.glob('*.dSYM/Contents/Resources/Relocations/*/*.yml'):
                table.write_text(table.read_text().replace(f'{self.work}/', ''))
        return result

    def rcodesign(self, path, *options):
        # Like codesign, seal the host's debug symbols as a resource and do not sign them.
        run([self.signer, 'sign', '-C', '/dev/null', '--exclude', '**/*.dSYM/**', *options, path])

    def sign(self, framework):
        self.rcodesign(framework)
        verify_signed_app(Path(framework))

    def sign_app(self, app):
        """Sign the game's own code again and seal the app. What was added to the game is signed already and stays as it is."""
        with zipfile.ZipFile(self.game) as archive:
            original = {name.split('/Frameworks/')[1].split('/')[0] for name in archive.namelist() if '/Frameworks/' in name}
        added = sorted(path.name for path in (app / 'Frameworks').glob('*.framework') if path.name not in original)
        # rcodesign would keep the debugging entitlements of this unused helper; Apple's codesign gave the release none.
        nothing = self.work / 'no-entitlements.plist'
        nothing.write_bytes(plistlib.dumps({}))
        self.rcodesign(app, '--entitlements-xml-file', f'{HELPER}:{nothing}',
                       *(option for name in added for option in ('--exclude', 'Frameworks/' + name)))
        identifier = plistlib.loads((app / 'Info.plist').read_bytes())['CFBundleIdentifier']
        preserve_single_fat_wrappers(self.game, app.parents[1], app, identifier, self.signer)
        return sorted(verify_signed_app(app)['code_directory_page_hashes'])

    @contextlib.contextmanager
    def replaced(self):
        # The payload is 860 MB: link it into the packaging folder instead of copying it once more.
        linked = types.SimpleNamespace(**vars(shutil))
        linked.copytree = functools.partial(shutil.copytree, copy_function=os.link)
        with (mock.patch.multiple(build_native, target_settings=self.settings, run=self.run, codesign=self.sign),
              mock.patch.multiple(package_ipa, run=self.run, codesign=self.sign, sign_app=self.sign_app, shutil=linked),
              mock.patch.dict(os.environ, PATH=self.path)):
            yield

    def report(self):
        return {'compiler': run([self.cxx, '--version'], capture=True).splitlines()[0],
                'linker': run([self.toolchain / 'ld64.lld', '--version'], capture=True).strip(),
                'SDK': {'name': self.sdk.name, 'commit': SDK_COMMIT, 'tree': SDK_TREE},
                'go': self.run(['go', 'version'], capture=True).strip(), 'signer_sha256': SIGNER_SHA256}


def unchanged_runtime_inputs(repo, pins):
    """The release's CPython, wheels and codecs may be reused only while everything that builds them is the same."""
    names = {p.relative_to(repo).as_posix() for p in (repo / 'ios/runtime').iterdir()
             if p.is_file() and p.suffix != '.md'} | {'android/ci/patch_unitypy.py'}
    current = {name: run(['git', 'hash-object', '--no-filters', repo / name], capture=True).strip() for name in names}
    changed = sorted(name for name in {*pins, *current} if pins.get(name) != current.get(name))
    require(not changed, 'The runtime must be rebuilt with Xcode, these inputs changed: ' + ', '.join(changed))
    verify_sources(repo)


def stage_runtime(release, repo, output, lock):
    release, repo, output = Path(release), Path(repo).resolve(), Path(output)
    require(not output.exists(), 'Use a fresh runtime output directory')
    pin = lock['release']
    verify_file(release, pin)
    unchanged_runtime_inputs(repo, lock['runtime_input_git_blobs'])
    with zipfile.ZipFile(release) as archive:
        app = 'Payload/global.app/'
        provenance = json.loads(archive.read(app + 'ElichikaResources/bundle-provenance.json'))
        source, receipt = provenance['source'], provenance['Python_runtime_receipt']
        require((source['source_sha'], source['source_tree']) == (pin['source_sha'], pin['source_tree']),
                'The release was built from another source commit')
        require(receipt['target'] == 'device' and receipt['toolset_complete'] is True and receipt['core_only'] is False
                and receipt['dependency_lock_sha256'] == sha256(repo / 'ios/runtime/runtime-lock.json'),
                'The release does not carry the complete device runtime of this checkout')
        kept = {name: row for name, row in receipt['files'].items() if not name.startswith(APP)}
        for name, row in kept.items():
            safe_name(name)
            require(name.startswith(('Frameworks/', 'ElichikaResources/python/')), 'Unexpected runtime file: ' + name)
            member, target = archive.getinfo(app + name), output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as incoming, target.open('xb') as copy:
                stream_copy(incoming, copy, size=row['bytes'], digest=row['sha256'])
            target.chmod(0o755 if (member.external_attr >> 16) & 0o111 else 0o644)
    provision.copy_app(repo, output / APP, target='device')
    report = {**receipt, 'files': inventory(output),
              'taken_from_release': {**pin, 'files': len(kept), 'python_app_rebuilt_from_checkout': True}}
    write_json(output / 'runtime-report.json', report)
    return report


def require_submodules(repo):
    """assets has submodules of its own; without them the payload would silently miss files."""
    for row in run(['git', 'ls-files', '--stage'], cwd=repo, capture=True).splitlines():
        mode, commit, _stage, name = re.split(r'[ \t]', row, maxsplit=3)
        if mode == '160000':
            folder = Path(repo) / name
            require((folder / '.git').exists() and
                    run(['git', 'rev-parse', 'HEAD'], cwd=folder, capture=True).strip() == commit,
                    f'Check out submodule {name} at {commit}')
            require_submodules(folder)


def require_clone(repo):
    """Go 1.22 sees no repository in a linked worktree, and the server would then not name its commit."""
    require((Path(repo) / '.git').is_dir(), 'Build in an ordinary clone, not in a linked worktree')


def check_receipts(ipa, app, commit):
    """What the finished IPA says about its own files must be true of the bytes in it."""
    with zipfile.ZipFile(ipa) as archive:
        provenance = json.loads(archive.read(app + 'ElichikaResources/bundle-provenance.json'))
        expected = {name: row['sha256'] for name, row in provenance['Python_runtime_receipt']['files'].items()}
        expected[HOST] = provenance['native_framework_sha256']
        changed = [name for name, digest in expected.items()
                   if hashlib.sha256(archive.read(app + name)).hexdigest() != digest]
        host = archive.read(app + HOST)
    require(not changed, f'{len(changed)} files differ from the receipt inside the IPA: ' + ', '.join(changed[:5]))
    require(f'vcs.revision={commit}\n'.encode() in host and b'vcs.modified=false\n' in host,
            'The Go server does not name this clean commit')
    return len(expected)


INSTALL = """import json, pathlib, sys
from elichika_ios.payload import install_payload
try:
    done = install_payload(*map(pathlib.Path, sys.argv[1:]))
except ValueError as error:
    done = {'action': 'refused', 'reason': str(error)}
print(json.dumps(done))
"""


def install_packed(resources, data):
    """Install the packed payload with the packed installer, like the first start of the app and the one after it.

    The app opens the game only when its installer took the payload, and nothing else in this build runs that code.
    """
    data.mkdir()
    done = [json.loads(run([sys.executable, '-B', '-c', INSTALL, resources, data], cwd=data, capture=True,
                           env={**os.environ, 'PYTHONPATH': str(resources / 'python-app')})) for _ in range(2)]
    require([row['action'] for row in done] == ['fresh', 'skip'], f'The app would not install its payload: {done}')
    return done


def tbd_names(sdk, library, seen=None):
    """Every name in a system library's text stub and in the stubs it re-exports."""
    seen = set() if seen is None else seen
    stub = sdk / (library.lstrip('/').removesuffix('.dylib') + '.tbd')
    if library in seen or not stub.is_file():
        return set()
    seen.add(library)
    text = stub.read_text()
    names = set(re.findall(r"[^\s,\[\]'\"]+", text))
    for block in re.findall(r're-?exported-libraries:(.*?)(?=\n[a-z]|\n\.\.\.|\n---|\Z)', text, re.S):
        for other in re.findall(r'/[^\s,\]\'"]+', block):
            names |= tbd_names(sdk, other, seen)
    return names


def link_proof(app, main, sdk, nm, *, full=(), original=()):
    """Every load command must resolve inside the app or in the SDK, and every import of the `full` images as well.

    `original` files are the game's own helpers. What they miss is listed but was so before this build.
    """
    images = {}
    for path in sorted(p for p in app.rglob('*') if p.is_file() and not p.is_symlink() and '.dSYM' not in p.as_posix()):
        with path.open('rb') as stream:
            if not is_macho(stream.read(4)):
                continue
        raw = next((data for identity, _offset, data in slices(path.read_bytes())
                    if data[:4] == b'\xcf\xfa\xed\xfe' and data[4:8] == b'\x0c\x00\x00\x01'), None)
        if raw is not None:
            try:
                images[path.relative_to(app).as_posix()] = macho_bytes(raw)
            except ValueError as error:
                images[path.relative_to(app).as_posix()] = str(error)
    result = {}
    executable = images[main]
    for name, image in images.items():
        if isinstance(image, str):
            result[name] = {'legacy_image_not_parsed': image}
            continue
        loads = {}
        for load in image['loads']:
            here = {'@executable_path': '', '@loader_path': posixpath.dirname(name)}
            places = [load] if not load.startswith('@rpath/') else [
                rpath.rstrip('/') + load[6:] for rpath in dict.fromkeys(image['rpaths'] + executable['rpaths'])]
            inside = [posixpath.normpath(here[p.split('/')[0]] + '/' + p.split('/', 1)[1]).lstrip('/')
                      for p in places if p.split('/')[0] in here]
            found = next((p for p in inside if (app / p).is_file()), None)
            stub = sdk / (load.lstrip('/').removesuffix('.dylib') + '.tbd')
            if found is None and load.startswith(('/usr/lib/', '/System/Library/')) and stub.is_file():
                found = 'SDK'
            loads[load] = found
        result[name] = {'version': image['version'], 'loads': loads,
                        'unresolved': sorted(load for load, found in loads.items() if found is None)}
    broken = {name: row['unresolved'] for name, row in result.items() if row.get('unresolved') and name not in original}
    require(not broken, f'Unresolved load commands: {broken}')
    for name in full:
        imports = set(run([nm, '-gu', '-j', app / name], capture=True).split())
        known = set()
        for load, found in result[name]['loads'].items():
            if found == 'SDK':
                known |= tbd_names(sdk, load)
            else:
                known |= set(run([nm, '-gU', '-j', app / found], capture=True).split())
        plain = {re.sub(r'^_OBJC_(CLASS|METACLASS|EHTYPE|IVAR)_\$_', '', symbol) for symbol in imports}
        missing = sorted(symbol for symbol in plain if symbol not in known and '_' + symbol not in known)
        require(not missing, f'{name} imports unknown symbols: {missing}')
        result[name]['imports_found_in_linked_libraries'] = len(imports)
    return result


def build(args, *, lock=None):
    started = datetime.now(timezone.utc)
    lock = lock or json.loads(LOCK.read_text())
    repo, work, evidence = args.repo.resolve(), args.work.resolve(), args.evidence.resolve()
    require(not work.exists() and not work.is_relative_to(repo), 'Fresh build directory outside checkout required')
    require(not run(['git', 'status', '--porcelain'], cwd=repo, capture=True).strip(), 'A clean committed checkout is required')
    require_clone(repo)
    require_submodules(repo)
    version = package_ipa.bundle_versions(args.version, now=started)['canonical']
    game_lock = region_lock(repo, args.region)
    verify_file(args.game, game_lock['game'])
    work.mkdir(parents=True)
    evidence.mkdir(parents=True, exist_ok=True)
    args.delivery.mkdir(parents=True, exist_ok=True)
    tools = AppleTools(args.sdk, args.toolchain, args.signer, args.go, work, lock)
    tools.game = args.game.resolve()
    cross = {'fresh_simulator_execution_claimed': False, 'codesign_strict_deep_verified': False,
             'Linux_cross_build': {'scope': SCOPE, 'tools': tools.report(), 'release_parts': lock['release']}}
    with tools.replaced():
        runtime = work / 'runtime'
        write_json(evidence / 'runtime.json', stage_runtime(args.release, repo, runtime, lock))
        archive, native = work / 'libElichikaServer.a', work / 'ElichikaHost.framework'
        # Both reports come from code that only ran under Xcode until now.
        report = build_native.build_go(repo, 'iphoneos', archive, evidence / 'go.json')
        write_json(evidence / 'go.json', {**report, 'actual_Apple_SDK_compile': False, **cross})
        report = build_native.build_host(repo, 'iphoneos', runtime / 'Frameworks/Python.framework', archive, native,
                                         evidence / 'native.json', build_version=version, build_started_utc=started,
                                         region=args.region)
        write_json(evidence / 'native.json', {**report, 'actual_Apple_SDK_compile': False, **cross})
        archive.unlink()
        payload = args.payload
        if payload is None:
            payload = work / 'payload'
            build_payload.stage(repo, payload, evidence / 'payload')
        else:
            built = json.loads((payload / 'shared-payload-build.json').read_text())['source']
            identity = source_identity(repo)
            require((built['parent_commit'], built['modtools_commit']) == (identity['source_sha'], identity['modtools_sha']),
                    'The payload was built from another commit')
        output = args.delivery / f'Elichika-SIFAS-{args.region}-{version}-LINUX-CROSS-BUILD-UNTESTED-iPhone-iPad.ipa'
        result = package_ipa.package(args.game, runtime, native, payload, output, work / 'ipa-stage', evidence / 'IPA-build.json',
                                     lock=game_lock, version=version, repo=repo, build_started_utc=started,
                                     sifac=args.sifac, cross_build=cross)
    main, prefix = game_lock['game']['executable'], game_lock['game']['app']
    app = work / 'ipa-stage' / prefix
    print(check_receipts(output, prefix, source_identity(repo)['source_sha']), 'files equal the receipt inside the IPA')
    installed = install_packed(app / 'ElichikaResources', work / 'installed')
    shutil.rmtree(work / 'installed')
    write_json(evidence / 'installed-payload.json', installed)
    print('The packed payload installs:', installed[0]['revision'])
    with zipfile.ZipFile(args.game) as archive:
        original = {name.removeprefix(prefix) for name in archive.namelist()} - {main}
    links = link_proof(app, main, tools.sdk, tools.toolchain / 'llvm-nm', original=original,
                       full=(HOST,))
    write_json(evidence / 'links.json', links)
    (args.delivery / 'SHA256SUMS').write_text(result['IPA']['sha256'] + '  ' + output.name + '\n')
    print(result['IPA']['sha256'] + '  ' + str(output))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--repo', type=Path, default=ROOT, help='clean throwaway clone: the payload build writes its databases')
    parser.add_argument('--game', type=Path, required=True, help='pinned game IPA of ios/build/inputs.lock.json, or inputs_jp.lock.json')
    parser.add_argument('--region', choices=REGIONS, default='GL', help='JP: the Japanese game, with its own identifier and name')
    parser.add_argument('--release', type=Path, required=True, help='released unified IPA pinned in unified.lock.json')
    parser.add_argument('--sifac', type=Path, help='folder written by ci/prepare_sifac.py --output')
    parser.add_argument('--payload', type=Path, help='payload that build_payload.py already built from this commit')
    parser.add_argument('--sdk', type=Path, required=True, help='iPhoneOS16.5.sdk in the pinned Theos checkout')
    parser.add_argument('--toolchain', type=Path, required=True, help='NDK 28.2.13676358 host LLVM bin directory')
    parser.add_argument('--signer', type=Path, required=True, help='pinned rcodesign 0.29.0')
    parser.add_argument('--go', type=Path, required=True, help='root of the pinned Go distribution')
    parser.add_argument('--version', help='YYYY.MM.DD.N with the actual build day in Seoul')
    for name in ('work', 'evidence', 'delivery'):
        parser.add_argument('--' + name, type=Path, required=True)
    build(parser.parse_args())


if __name__ == '__main__':
    main()
