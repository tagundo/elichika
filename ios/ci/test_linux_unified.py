"""The Linux cross build reuses release parts only while they are provably the same, and claims no Apple gate."""
from __future__ import annotations
import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import plistlib
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'ios/build/linux'), str(Path(__file__).resolve().parent)]
import build_unified
import compare_release
from test_packaging import image, sample

APP = 'Payload/global.app/'
FEATURES = '@executable_path/Frameworks/SIFASFeatures.dylib'


def pin(raw):
    return {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}


def git(where, *command):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@localhost', *command], cwd=where, check=True,
                          capture_output=True, text=True).stdout.strip()


class ReleaseRuntimeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.repo = self.root / 'repo'
        for name in ('ios/runtime/runtime-lock.json', 'ios/runtime/README.md', 'android/ci/patch_unitypy.py'):
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(name)
        self.files = {'Frameworks/Python.framework/Python': b'CPython', 'ElichikaResources/python/lib/x.py': b'x',
                      build_unified.APP + 'server.py': b'old source'}
        self.receipt = {'target': 'device', 'toolset_complete': True, 'core_only': False,
                        'dependency_lock_sha256': build_unified.sha256(self.repo / 'ios/runtime/runtime-lock.json'),
                        'files': {name: pin(raw) for name, raw in self.files.items()}}
        for name in ('verify_sources', 'provision'):
            patcher = mock.patch.object(build_unified, name)
            value = patcher.start()
            self.addCleanup(patcher.stop)
        value.copy_app = lambda repo, app, target: (app.mkdir(parents=True), (app / 'server.py').write_bytes(b'new source'))

    def stage(self, *, source='a' * 40, files=None):
        release = self.root / 'release.ipa'
        with zipfile.ZipFile(release, 'w') as archive:
            for name, raw in (files or self.files).items():
                archive.writestr(APP + name, raw)
            archive.writestr(APP + 'ElichikaResources/bundle-provenance.json', json.dumps(
                {'source': {'source_sha': source, 'source_tree': 'b' * 40}, 'Python_runtime_receipt': self.receipt}))
        inputs = {'ios/runtime/runtime-lock.json', 'android/ci/patch_unitypy.py'}
        lock = {'release': {**pin(release.read_bytes()), 'source_sha': 'a' * 40, 'source_tree': 'b' * 40},
                'runtime_input_git_blobs': {name: hashlib.sha1(b'blob %d\0' % len(name) + name.encode()).hexdigest()
                                            for name in inputs}}
        return build_unified.stage_runtime(release, self.repo, self.root / 'runtime', lock)

    def test_native_parts_come_from_the_release_and_python_from_the_checkout(self):
        report = self.stage()
        runtime = self.root / 'runtime'
        self.assertEqual((runtime / 'Frameworks/Python.framework/Python').read_bytes(), b'CPython')
        self.assertEqual((runtime / build_unified.APP / 'server.py').read_bytes(), b'new source')
        self.assertEqual(report['files'][build_unified.APP + 'server.py'], pin(b'new source'))
        self.assertEqual(report['taken_from_release']['files'], 2)

    def test_a_changed_runtime_input_needs_xcode(self):
        for name in ('ios/runtime/runtime-lock.json', 'ios/runtime/new.py'):
            (self.repo / name).write_text('changed')
            with self.assertRaisesRegex(ValueError, 'rebuilt with Xcode.*' + name):
                self.stage()
            (self.repo / name).unlink()
            if name.endswith('lock.json'):
                (self.repo / name).write_text(name)

    def test_other_release_bytes_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'another source commit'):
            self.stage(source='c' * 40)
        with self.assertRaisesRegex(ValueError, 'SHA256 differs'):
            self.stage(files={**self.files, 'Frameworks/Python.framework/Python': b'cpython'})


class SubmoduleTests(unittest.TestCase):
    def test_nested_submodules_must_be_checked_out(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('a/b', 'a', '.'):
                (root / name).mkdir(parents=True, exist_ok=True)
                git(root / name, 'init', '-q')
            for name, inner in (('a/b', None), ('a', 'b'), ('.', 'a')):
                if inner:
                    commit = git(root / name / inner, 'rev-parse', 'HEAD')
                    git(root / name, 'update-index', '--add', '--cacheinfo', f'160000,{commit},{inner}')
                git(root / name, 'commit', '-q', '--allow-empty', '-m', 'x')
            build_unified.require_submodules(root)
            (root / 'a/b/.git').rename(root / 'gone')
            with self.assertRaisesRegex(ValueError, 'Check out submodule b at'):
                build_unified.require_submodules(root)


    def test_a_linked_worktree_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            repo, linked = Path(folder) / 'repo', Path(folder) / 'linked'
            repo.mkdir()
            git(repo, 'init', '-q')
            git(repo, 'commit', '-q', '--allow-empty', '-m', 'x')
            git(repo, 'worktree', 'add', '-q', '--detach', linked)
            build_unified.require_clone(repo)
            with self.assertRaisesRegex(ValueError, 'ordinary clone'):
                build_unified.require_clone(linked)


class StandaloneSourceTests(unittest.TestCase):
    def test_the_named_commit_must_be_the_checkout_of_the_client_folder_too(self):
        """sifas-client/ has no .git of its own, but it is part of a checkout."""
        for name in ('ios/build/linux', 'sifas-client/ios/build/linux'):
            spec = importlib.util.spec_from_file_location('standalone', ROOT / name / 'compile_standalone.py')
            standalone = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(standalone)
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                client = Path(folder) / 'checkout/sifas-client'
                (client / 'ios/build/linux').mkdir(parents=True)
                (client / 'ios/build/linux/x.py').write_text('')
                git(client.parent, 'init', '-q')
                git(client.parent, 'add', '-A')
                git(client.parent, 'commit', '-q', '-m', 'x')
                head = git(client.parent, 'rev-parse', 'HEAD')
                real, sdk = standalone.run, Path(folder).resolve() / 'iPhoneOS16.5.sdk'
                sdk_answers = {'HEAD': standalone.SDK_COMMIT, 'HEAD:iPhoneOS16.5.sdk': standalone.SDK_TREE, sdk.name: ''}
                answer = lambda command, cwd=None, capture=False: (
                    sdk_answers[command[-1]] if cwd == sdk.parent else real(command, cwd, capture=capture))
                stop = RuntimeError('source accepted')
                with (mock.patch.object(standalone, 'run', answer),
                      mock.patch('build_standalone_mv.source_inputs', side_effect=stop)):
                    for commit, error in (('0' * 40, 'HEAD differs'), (head, 'source accepted'), (None, 'source accepted')):
                        with self.assertRaisesRegex((ValueError, RuntimeError), error):
                            standalone.compile(client, Path(folder) / 'out', sdk, Path('/llvm'), commit)
                    (client / 'ios/build/linux/x.py').write_text('changed')
                    with self.assertRaisesRegex(ValueError, 'clean checkout'):
                        standalone.compile(client, Path(folder) / 'out', sdk, Path('/llvm'), head)

    def test_both_copies_of_the_standalone_builder_are_the_same(self):
        for name in ('compile_standalone.py', 'package_standalone.py', 'verify_adhoc_pages.py'):
            self.assertEqual((ROOT / 'ios/build/linux' / name).read_bytes(),
                             (ROOT / 'sifas-client/ios/build/linux' / name).read_bytes(), name)


class ReceiptTests(unittest.TestCase):
    def check(self, *, library=b'signed by Apple', host=b'vcs.revision=' + b'a' * 40 + b'\nbuild\tvcs.modified=false\n'):
        with tempfile.TemporaryDirectory() as folder:
            ipa = Path(folder) / 'app.ipa'
            library_name = 'Frameworks/Python.framework/Python'
            with zipfile.ZipFile(ipa, 'w') as archive:
                archive.writestr(APP + library_name, library)
                archive.writestr(APP + build_unified.HOST, host)
                archive.writestr(APP + 'ElichikaResources/bundle-provenance.json', json.dumps({
                    'Python_runtime_receipt': {'files': {library_name: pin(b'signed by Apple')}},
                    'native_framework_sha256': pin(host)['sha256']}))
            return build_unified.check_receipts(ipa, APP, 'a' * 40)

    def test_the_finished_ipa_must_match_its_own_receipt(self):
        self.assertEqual(self.check(), 2)
        with self.assertRaisesRegex(ValueError, 'Python.framework/Python'):
            self.check(library=b'signed again')

    def test_the_server_must_name_the_clean_commit(self):
        for host in (b'', b'vcs.revision=' + b'b' * 40 + b'\nvcs.modified=false\n',
                     b'vcs.revision=' + b'a' * 40 + b'\nvcs.modified=true\n'):
            with self.assertRaisesRegex(ValueError, 'does not name this clean commit'):
                self.check(host=host)


class InstallTests(unittest.TestCase):
    def test_the_packed_payload_must_pass_the_packed_installer(self):
        spec = importlib.util.spec_from_file_location('payload_fixture', ROOT / 'android/ci/generate_server_config_payload.py')
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with tempfile.TemporaryDirectory() as folder:
            resources = Path(folder).resolve() / 'ElichikaResources'
            payload, app = resources / 'payload', resources / 'python-app'
            app.mkdir(parents=True)
            for source in (*ROOT.glob('*.py'), ROOT / 'ios/python/elichika_ios'):
                (app / source.name).symlink_to(source)

            def pack():
                (payload / 'config.json').unlink(missing_ok=True)
                (payload / fixture.MARKER).unlink(missing_ok=True)
                sys.path.insert(0, str(ROOT))
                import payload_revision
                (resources / 'payload_revision.json').write_text(payload_revision.build_manifest_json(payload))
            fixture.generate(payload)
            pack()
            first, again = build_unified.install_packed(resources, resources.parent / 'first')
            self.assertEqual((first['action'], again), ('fresh', {'action': 'skip', 'revision': first['revision']}))
            # The Japanese database changed after the Global one took its content, and only the server's note says so.
            source, target = payload / 'assets/db/jp/masterdata.db', payload / 'assets/db/gl/masterdata.db'
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            with contextlib.closing(sqlite3.connect(source)) as db, db:
                db.execute("INSERT INTO fixture_catalog VALUES(2,'later')")
            target.with_name('.jp-global-checked.json').write_text(json.dumps(
                {target.name: [before, hashlib.sha256(source.read_bytes()).hexdigest()]}))
            pack()
            with self.assertRaisesRegex(ValueError, 'INCOMING_JP_GLOBAL_COVERAGE_INVALID'):
                build_unified.install_packed(resources, resources.parent / 'second')


class AppleToolTests(unittest.TestCase):
    def tools(self):
        tools = object.__new__(build_unified.AppleTools)
        tools.__dict__.update(sdk=Path('/sdk'), cxx='/llvm/clang++', cc='/llvm/clang', path='/tools', builtin=Path('/b.o'),
                              work=Path('/work'), toolchain=Path('/llvm'))
        return tools

    def test_official_commands_keep_their_arguments(self):
        with mock.patch.object(build_unified, 'run') as run, mock.patch.object(build_unified, 'verify_signed_app') as verify:
            tools = self.tools()
            tools.run(['/llvm/clang++', '-g', '/src/a.mm'], cwd='/src', env={'CC': 'x'})
            command, options = run.call_args[0][0], run.call_args[1]
            self.assertEqual((command[0], command[-2:]), ('/llvm/clang++', ['-g', '/src/a.mm']))
            self.assertIn('-ffile-prefix-map=/src=.', command)
            self.assertIn('/b.o', command)
            self.assertEqual(options['env'], {'CC': 'x', 'PATH': '/tools', 'TMPDIR': '/work'})
            self.assertEqual(options['cwd'], Path('/work'))
            tools.run(['nm', '-gU', 'x'])
            self.assertEqual(run.call_args[0][0], ['nm', '-gU', 'x'])
            run.reset_mock()
            tools.run(['codesign', '--verify', '--strict', '/app'])
            verify.assert_called_once_with(Path('/app'))
            with self.assertRaisesRegex(ValueError, 'rcodesign'):
                tools.run(['codesign', '--force', '--sign', '-', '/app'])
            run.assert_not_called()

    def test_only_the_games_own_code_is_signed_again(self):
        with tempfile.TemporaryDirectory() as folder:
            tools, app = self.tools(), Path(folder) / 'Payload/global.app'
            tools.work, tools.game, tools.signer = Path(folder), Path(folder) / 'game.ipa', '/rcodesign'
            with zipfile.ZipFile(tools.game, 'w') as archive:
                archive.writestr(APP + 'Frameworks/CydiaSubstrate.framework/CydiaSubstrate', b'')
            for name in ('CydiaSubstrate', 'Python', 'ElichikaHost'):
                (app / f'Frameworks/{name}.framework').mkdir(parents=True)
            (app / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': 'game'}))
            with (mock.patch.object(build_unified, 'run') as run, mock.patch.object(build_unified, 'preserve_single_fat_wrappers'),
                  mock.patch.object(build_unified, 'verify_signed_app', return_value={'code_directory_page_hashes': {'global': 1}})):
                self.assertEqual(tools.sign_app(app), ['global'])
            command = [str(part) for part in run.call_args[0][0]]
            excluded = [value for option, value in zip(command, command[1:]) if option == '--exclude']
            self.assertEqual(excluded, ['**/*.dSYM/**', 'Frameworks/ElichikaHost.framework', 'Frameworks/Python.framework'])
            scope, nothing = command[command.index('--entitlements-xml-file') + 1].split(':')
            self.assertEqual((scope, plistlib.loads(Path(nothing).read_bytes())), (build_unified.HELPER, {}))
            self.assertEqual(command[-1], str(app))

    def test_only_the_device_is_built_and_the_patches_end(self):
        tools = self.tools()
        official = build_unified.build_native.target_settings, build_unified.package_ipa.shutil
        with tools.replaced():
            self.assertEqual(build_unified.build_native.target_settings('iphoneos')[3], 'arm64-apple-ios13.0')
            with self.assertRaisesRegex(ValueError, 'device'):
                build_unified.build_native.target_settings('iphonesimulator')
        self.assertEqual((build_unified.build_native.target_settings, build_unified.package_ipa.shutil), official)

    def test_the_japanese_app_stands_beside_every_other_product(self):
        import build_standalone_mv
        import package_ipa
        versions = {'canonical': '2026.12.22.1', 'CFBundleVersion': '2612.22.1'}
        names = {'global': ('com.klab.lovelive.allstars.global', 'Love Live! Local gl'), 'jp': ('com.klab.lovelive.allstars', 'スクスタ')}
        original = {key: {'MinimumOSVersion': '13.0', 'CFBundleIdentifier': a, 'CFBundleDisplayName': b} for key, (a, b) in names.items()}
        products = [package_ipa.intended_app_info(original['global'], versions), package_ipa.intended_app_info(original['jp'], versions, 'JP'),
                    build_standalone_mv.standalone_info(original['global'], '2026.12.22.1'),
                    build_standalone_mv.standalone_info(original['jp'], '2026.12.22.1', 'JP')]
        for key in ('CFBundleIdentifier', 'CFBundleDisplayName'):
            self.assertEqual(len({info[key] for info in products}), 4, key)
        # llas-patcher.dylib tells the games apart by the beginning of the identifier.
        self.assertEqual([info['CFBundleIdentifier'].startswith('com.klab.lovelive.allstars.global') for info in products], [True, False, True, False])
        self.assertEqual(products[0], {**original['global'], **{k: products[0][k] for k in products[0] if k not in names['global']},
                                       'CFBundleIdentifier': names['global'][0], 'CFBundleDisplayName': names['global'][1]})

    def test_a_cross_build_cannot_carry_a_simulator_report(self):
        with (mock.patch.multiple(build_unified.package_ipa, verify_file=mock.DEFAULT, require_full_archive=mock.DEFAULT,
                                  validate_runtime=mock.DEFAULT, bundle_versions=mock.DEFAULT, source_identity=mock.DEFAULT),
              self.assertRaisesRegex(ValueError, 'no simulator gate')):
            build_unified.package_ipa.package(*['/nonexistent'] * 7, lock={'game': {}}, simulator_report={}, cross_build={})


class LinkTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app, self.sdk = Path(folder.name) / 'global.app', Path(folder.name) / 'sdk'
        (self.app / 'Frameworks').mkdir(parents=True)
        self.sdk.mkdir()
        (self.app / 'global').write_bytes(sample())

    def test_every_load_command_must_resolve(self):
        with self.assertRaisesRegex(ValueError, 'SIFASFeatures'):
            build_unified.link_proof(self.app, 'global', self.sdk, 'nm')
        result = build_unified.link_proof(self.app, 'global', self.sdk, 'nm', original=('global',))
        self.assertEqual(result['global']['unresolved'], [FEATURES])
        (self.app / 'Frameworks/SIFASFeatures.dylib').write_bytes(b'library')
        result = build_unified.link_proof(self.app, 'global', self.sdk, 'nm')
        self.assertEqual(result['global']['loads'], {FEATURES: 'Frameworks/SIFASFeatures.dylib'})

    def test_imports_are_looked_up_in_the_linked_libraries_and_their_reexports(self):
        for name, text in (('A', "install-name: /usr/lib/A.dylib\nreexported-libraries:\n  - libraries: [ '/usr/lib/B.dylib' ]\n"
                                 "exports:\n  - symbols: [ _one ]\n    objc-classes: [ Klass ]\n...\n"),
                           ('B', "exports:\n  - symbols: [ '_two' ]\n...\n")):
            (self.sdk / 'usr/lib').mkdir(parents=True, exist_ok=True)
            (self.sdk / f'usr/lib/{name}.tbd').write_text(text)
        self.assertGreater(build_unified.tbd_names(self.sdk, '/usr/lib/A.dylib'), {'_one', '_two', 'Klass'})
        self.assertEqual(build_unified.tbd_names(self.sdk, '/usr/lib/C.dylib'), set())
        image = {'loads': ['/usr/lib/A.dylib'], 'rpaths': [], 'version': {}}
        for imports, missing in (('_one\n_two\n_OBJC_CLASS_$_Klass\n', None), ('_one\n_three\n', '_three')):
            with (mock.patch.object(build_unified, 'macho_bytes', return_value=image),
                  mock.patch.object(build_unified, 'run', return_value=imports)):
                if missing:
                    with self.assertRaisesRegex(ValueError, missing):
                        build_unified.link_proof(self.app, 'global', self.sdk, 'nm', full=('global',))
                else:
                    result = build_unified.link_proof(self.app, 'global', self.sdk, 'nm', full=('global',))
                    self.assertEqual(result['global']['imports_found_in_linked_libraries'], 3)


class CompareTests(unittest.TestCase):
    def database(self, folder, *rows):
        path = Path(folder) / 'x.db'
        path.unlink(missing_ok=True)
        with sqlite3.connect(path) as database:
            database.execute('CREATE TABLE m_live (id INTEGER)')
            database.executemany('INSERT INTO m_live VALUES (?)', [(row,) for row in rows])
        database.close()
        return path.read_bytes()

    def test_an_ipa_and_a_mac_app_are_compared_by_content(self):
        def program(entitlements):
            """sample() with a real, if incomplete, ad-hoc signature."""
            entitlement = plistlib.dumps(entitlements)
            blob = struct.pack('>2I', 0xfade7171, 8 + len(entitlement)) + entitlement
            directory = struct.pack('>9I', 0xfade0c02, 49, 0x20400, 2, 48, 44, 0, 0, 0).ljust(44, b'\0') + b'own\0\0'
            table = struct.pack('>7I', 0xfade0cc0, 28 + len(directory) + len(blob), 2, 0, 28, 5, 28 + len(directory))
            command, _data, at, _length = image(sample())['commands'][-1]
            self.assertEqual(command, 0x1d)
            raw = bytearray(sample()[:2048] + table + directory + blob)
            struct.pack_into('<I', raw, at + 12, len(raw) - 2048)
            return bytes(raw)

        for inside, root in (('Payload/global.app/', ''), ('Elichika.app/', 'Contents/')):
            with self.subTest(inside), tempfile.TemporaryDirectory() as folder:
                paths = [Path(folder) / name for name in ('old.zip', 'new.zip')]
                for path, version, entitlements, extra, rows in (
                        (paths[0], '1', {'get-task-allow': True}, 'gone.py', (1, 2)), (paths[1], '2', {}, 'came.py', (2, 3, 4))):
                    with zipfile.ZipFile(path, 'w') as archive:
                        archive.writestr(inside + root + 'Info.plist', plistlib.dumps({'CFBundleVersion': version, 'same': 1}))
                        archive.writestr(inside + 'program', program(entitlements))
                        archive.writestr(inside + extra, b'x')
                        archive.writestr(inside + 'kept.py', b'x')
                        archive.writestr(inside + 'x.db', self.database(folder, *rows))
                with mock.patch.object(compare_release, 'run', return_value='_one\n'):
                    result = compare_release.compare(*paths, 'nm')
                self.assertEqual((result['removed'], result['added']), (['gone.py'], ['came.py']))
                self.assertEqual(result['changed'], sorted([root + 'Info.plist', 'program', 'x.db']))
                self.assertEqual(result['info'], {root + 'Info.plist': {'CFBundleVersion': ['1', '2']}})
                self.assertEqual(result['databases']['x.db'], {'same_schema': True, 'tables': 1, 'changed_tables': {
                    'm_live': {'removed_rows': 1, 'added_rows': 2}}})
                changed = result['programs']['program']
                self.assertTrue(changed['only_the_signature_differs'])
                self.assertEqual({side: row['entitlements'] for side, row in changed['changes']['signature'].items()},
                                 {'before': {'get-task-allow': True}, 'after': {}})


if __name__ == '__main__':
    unittest.main()
