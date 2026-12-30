"""The pinned private SIFAC inputs of the iOS and Mac builds.

SIFAC_CLIENT=<the D88 .sifasmv archive> also prepares the real files (UnityPy and lz4 needed).
"""
import contextlib
import hashlib
import io
import runpy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'ci')]
import prepare_sifac as inputs  # noqa: E402
import sifac_runtime_data  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pin(data, name, **more):
    return {'name': name, 'bytes': len(data), 'sha256': sha(data), **more}


class PrepareSifac(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        song, self.bank = b'song' * 1000, b'bank' * 100
        index = f'song.bin {len(song)} {sha(song)}\n'.encode()
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, 'w') as archive:
            archive.writestr('song.bin', song)
            archive.writestr('index', index)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            archive.writestr('sifac-inputs.zip', packed.getvalue())
        self.container = stream.getvalue()
        self.index = index + f'sf59-ios.unity {len(self.bank)} {sha(self.bank)}\n'.encode()
        self.lock = {'client': pin(self.container, 'x.sifasmv', repository='owner/repo', part_blobs=['a' * 40, 'b' * 40]),
                     'inputs': pin(packed.getvalue(), 'sifac-inputs.zip'), 'bank': pin(self.bank, 'sf59-ios.unity'),
                     'index_sha256': sha(self.index)}
        self.client = self.work / 'client.sifasmv'
        self.client.write_bytes(self.container)
        self.output = self.work / 'sifac'
        self.commands = []
        self.pictures = {f'st{stage:03}.png': b'\x89PNG\r\n\x1a\n' + bytes([stage]) * 30 + b'IEND\xaeB`\x82' for stage in (1, 112)}
        tables = self.work / 'data'
        tables.mkdir()
        (tables / 'mv_contact.bin').write_bytes(b'windows' + b''.join(self.pictures.values()))
        (tables / 'mv_contact_index.inc').write_text(
            'constexpr Window windows[] = {\n    {1, 2, 3},\n};\nstruct Preview { int id; unsigned offset, size; };\n'
            'constexpr Preview previews[]={\n{1900000001,7,46},\n{1900000112,53,46},\n};\n')

        def run(command, check):
            self.commands.append(command)
            if '--bank' in command:
                Path(command[command.index('--bank') + 1]).write_bytes(self.bank)
        for change in (mock.patch.object(inputs.subprocess, 'run', run),
                       mock.patch.object(inputs, 'DATA', tables),
                       mock.patch.object(sifac_runtime_data, 'INDEX_SHA256', self.lock['index_sha256'])):
            change.start()
            self.addCleanup(change.stop)

    def test_runtime_file_has_the_songs_the_bank_and_one_index(self):
        inputs.prepare(self.output, client=self.client, lock=self.lock)
        self.assertEqual(sorted(path.name for path in self.output.iterdir()), ['sifac-runtime.zip', 'sifac-stages.zip'])
        first = (self.output / 'sifac-runtime.zip').read_bytes()
        with zipfile.ZipFile(io.BytesIO(first)) as archive:
            self.assertEqual(archive.read('index'), self.index)
        self.assertEqual(sifac_runtime_data.verify(self.output / 'sifac-runtime.zip'), (2, 4400))
        inputs.prepare(self.work / 'again', client=self.client, lock=self.lock)
        self.assertEqual((self.work / 'again/sifac-runtime.zip').read_bytes(), first)
        added = inputs.add_to_app(self.output, self.work)
        self.assertEqual(added['runtime']['bytes'], len(first))
        self.assertEqual((self.work / 'sifac-runtime.zip').read_bytes(), first)
        self.assertEqual(added['pictures']['stages'], 2)
        with zipfile.ZipFile(self.work / 'sifac-stages.zip') as archive:
            self.assertEqual({name: archive.read(name) for name in archive.namelist()}, self.pictures)

    def test_a_table_without_a_picture_is_refused(self):
        (self.work / 'data/mv_contact.bin').write_bytes(b'windows' + bytes(92))
        with self.assertRaisesRegex(ValueError, 'Stage 1900000001 has no picture'):
            inputs.prepare(self.output, client=self.client, lock=self.lock)
        self.assertFalse(self.output.exists())

    def test_the_standalone_client_only_needs_the_tables(self):
        inputs.prepare(client=self.client, lock=self.lock)
        self.assertEqual(len(self.commands), 1)
        self.assertNotIn('--bank', self.commands[0])
        self.assertEqual(self.commands[0][-1], str(self.client))

    def test_gl_contact_keeps_the_pinned_shader_source(self):
        folder = self.work / 'data'
        inputs.prepare(self.output, client=self.client, lock=self.lock, gl_contact=folder)
        command, = self.commands
        self.assertEqual(command[command.index('--gl-contact') + 1], str(folder.resolve()))
        self.assertIn(str(self.client), command)
        self.assertIn('--converter', command)
        self.assertEqual(sifac_runtime_data.verify(self.output / 'sifac-runtime.zip'), (2, 4400))

    def test_gl_contact_rejects_partial_or_mixed_pairs(self):
        attach = runpy.run_path(str(inputs.TABLES))['with_gl_contact']
        original = {'mv_contact.bin': b'old', 'mv_contact_index.inc': b'idx', 'other': b'kept'}
        pair = {'mv_contact.bin': b'new', 'mv_contact_index.inc': b'two'}
        pins = {key: pin(value, key) for key, value in pair.items()}
        (self.work / 'mv_contact.bin').write_bytes(b'new')
        with self.assertRaises(FileNotFoundError):
            attach(original, self.work, pins)
        (self.work / 'mv_contact_index.inc').write_bytes(b'idx')
        with self.assertRaisesRegex(ValueError, 'mv_contact_index'):
            attach(original, self.work, pins)
        (self.work / 'mv_contact_index.inc').write_bytes(b'two')
        self.assertEqual(attach(original, self.work, pins), {**pair, 'other': b'kept'})
        self.assertEqual(original['mv_contact.bin'], b'old')

    def test_prefer_gl_motion_and_keep_prepared_pair(self):
        tool = runpy.run_path(str(inputs.TABLES))
        select, attach = tool['contact_directory'], tool['with_gl_contact']
        sibling, output = self.work / 'GL/android', self.work / 'cached'
        output.mkdir()
        sibling.mkdir(parents=True)
        old = {'mv_contact.bin': b'old', 'mv_contact_index.inc': b'idx'}
        pair = {'mv_contact.bin': b'new', 'mv_contact_index.inc': b'two'}
        manifest = {k: {f: pin(raw, f) for f, raw in v.items()}
                    for k, v in [('render_data', old), ('client_contact', pair)]}
        def choose(request=None):
            return select(request, sibling, output, manifest)
        with mock.patch.dict(os.environ, {'SIFAC_GL_CONTACT_DIR': ''}):
            with contextlib.redirect_stderr(io.StringIO()) as warnings:
                self.assertIsNone(choose())
                for name, data in old.items():
                    (output / name).write_bytes(data)
                self.assertIsNone(choose())
            self.assertEqual(warnings.getvalue().count('legacy D88'), 2)
            for name, data in pair.items():
                (output / name).write_bytes(data)
            self.assertEqual(choose(), output)
            (sibling / 'mv_contact.bin').write_bytes(b'new')
            self.assertEqual(choose(), sibling)
            with self.assertRaises(FileNotFoundError):
                attach(old, choose(), manifest['client_contact'])
            (sibling / 'mv_contact_index.inc').write_bytes(b'two')
            self.assertEqual(attach(old, choose(), manifest['client_contact']), pair)
            with mock.patch.dict(os.environ, {'SIFAC_GL_CONTACT_DIR': str(output)}):
                self.assertEqual(choose(), output)
                self.assertEqual(choose(sibling), sibling)
            (sibling / 'mv_contact.bin').unlink()
            (sibling / 'mv_contact.bin').symlink_to(output / 'mv_contact.bin')
            with self.assertRaisesRegex(ValueError, 'Linked GL'):
                attach(old, choose(), manifest['client_contact'])

    def test_a_wrong_or_failed_input_leaves_nothing(self):
        self.client.write_bytes(self.container[:-1] + b'?')
        with self.assertRaisesRegex(ValueError, 'not the pinned x.sifasmv'):
            inputs.prepare(self.output, client=self.client, lock=self.lock)
        self.client.write_bytes(self.container)
        self.lock['index_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'index'):
            inputs.prepare(self.output, client=self.client, lock=self.lock)
        failed = mock.Mock(side_effect=subprocess.CalledProcessError(1, 'tables'))
        with mock.patch.object(inputs.subprocess, 'run', failed), self.assertRaises(subprocess.CalledProcessError):
            inputs.prepare(self.output, client=self.client, lock=self.lock)
        self.assertFalse(self.output.exists())
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, 'exists already'):
            inputs.prepare(self.output, client=self.client, lock=self.lock)
        self.assertTrue(self.output.is_dir())

    def test_parts_need_a_token_that_redirects_never_receive(self):
        with self.assertRaisesRegex(ValueError, 'SIFAS_CLIENT_TOKEN'):
            inputs.prepare(self.output, lock=self.lock)
        half, requests = len(self.container) // 2, []

        def urlopen(request, timeout):
            requests.append(request)
            return io.BytesIO(self.container[:half] if request.full_url.endswith('a' * 40) else self.container[half:])
        with mock.patch.object(inputs.urllib.request, 'urlopen', urlopen):
            inputs.prepare(self.output, token='secret', lock=self.lock)
        self.assertTrue((self.output / 'sifac-runtime.zip').is_file())
        self.assertEqual(len(requests), 2)
        self.assertTrue(all('Authorization' not in request.headers for request in requests))
        self.assertTrue(all('Authorization' in request.unredirected_hdrs for request in requests))

    def test_an_app_without_the_inputs_is_announced(self):
        with contextlib.redirect_stdout(io.StringIO()) as text:
            self.assertEqual(inputs.add_to_app(None, self.work), {})
        self.assertEqual(text.getvalue().count('::warning::'), 2)
        self.assertFalse((self.work / 'sifac-runtime.zip').exists())


class Pins(unittest.TestCase):
    def test_server_client_and_build_name_the_same_index(self):
        lock = json.loads(inputs.LOCK.read_text())
        self.assertEqual(lock['index_sha256'], sifac_runtime_data.INDEX_SHA256)
        client = ROOT / 'sifas-client/ci/sifas_mv_export/sifac'
        self.assertIn(f'indexSha256[]="{lock["index_sha256"]}"', (client / 'sifac_runtime_sync.cpp').read_text())
        self.assertIn(lock['client']['sha256'], (client / 'render/build_data.py').read_text())
        self.assertEqual(lock['client']['name'], lock['client']['sha256'] + '.sifasmv')

    @unittest.skipUnless(os.environ.get('SIFAC_CLIENT'), 'SIFAC_CLIENT is not set (the D88 .sifasmv archive)')
    def test_real_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            inputs.prepare(Path(folder) / 'sifac', client=os.environ['SIFAC_CLIENT'])
            self.assertEqual(sifac_runtime_data.verify(Path(folder) / 'sifac/sifac-runtime.zip'), (248, 151008021))


if __name__ == '__main__':
    unittest.main()
