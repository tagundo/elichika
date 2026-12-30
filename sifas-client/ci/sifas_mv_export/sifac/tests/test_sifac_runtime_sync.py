"""The standalone app's SIFAC download, run on Linux against a small HTTP server.

SIFAC_SERVER=http://host:port also downloads the active set of a real Elichika
server, and SIFAC_RUNTIME=<sifac-runtime directory> compares the files with it.
"""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

HERE = Path(__file__).resolve().parent
CXX = os.environ.get('CXX') or shutil.which('clang++') or shutil.which('c++')
LINKS = [b'93220\t9322002\tsfbody_st003\tbg0006_01_s1\n', b'93220\t9322002\tsfbody_st011\tbg0006_01_s1\n']


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.0'

    def log_message(self, *_):
        pass

    def do_GET(self):
        server, path = self.server, self.path.removeprefix(self.server.prefix + self.server.place)
        server.requests.append((path, self.headers.get('Range')))
        names = server.answers()
        if path not in names:
            return self.send_error(404)
        data, start = names[path], 0
        if self.headers.get('Range') and not server.ignores_range:
            start = int(self.headers['Range'].removeprefix('bytes=').rstrip('-'))
        self.send_response(206 if start else 200)
        self.send_header('Content-Length', str(len(data) - start))
        self.end_headers()
        data = data[start:]
        if path in server.cut:  # the connection drops once
            data = data[:server.cut.pop(path)]
        self.wfile.write(data)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, files):
        super().__init__(('127.0.0.1', 0), Handler)
        self.index = ''.join(f'{key} {len(data)} {sha(data)}\n' for key, data in files.items()).encode()
        self.files, self.links = dict(files), LINKS[0]
        self.published, self.ignores_range, self.cut, self.requests = True, False, {}, []
        self.prefix, self.place = '', '/sifac/runtime/'

    def set(self):
        return 'set-' + sha(self.index + self.links)[:16]

    def answers(self):
        if not self.published:
            return {}
        current = {'index': sha(self.index), 'links': sha(self.links), 'set': self.set()}
        return {'current': json.dumps(current, separators=(',', ':')).encode(), 'index': self.index,
                'stage-links.tsv': self.links, **{'files/' + key: data for key, data in self.files.items()}}


def build(folder, *flags):
    tool = Path(folder) / ('runtime_sync_tool' + ''.join(flags))
    built = subprocess.run([CXX, '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', *flags, '-I', HERE / 'include',
                            HERE / 'runtime_sync_tool.cpp', '-o', tool], capture_output=True, text=True)
    if built.returncode:
        raise AssertionError(built.stderr)
    return tool


@unittest.skipUnless(CXX, 'no C++ compiler')
class Sync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.tool = build(cls.temporary.name)

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=self.temporary.name))
        self.server = Server({'inputs/0220.bin': b'a' * 5000, 'axes/index.json': b'{}', 'empty': b'',
                              'effects/one.rgb': bytes(range(256)) * 900, 'client.idx': b'SFMI'})
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.pin, self.url = sha(self.server.index), None

    def sync(self, *stop):
        """(outcome, number of steps, note); None when the tool ended itself at the given step."""
        result = subprocess.run([self.tool, self.root, self.url or f'http://127.0.0.1:{self.server.server_port}', self.pin,
                                 *map(str, stop)], capture_output=True, text=True, timeout=60)
        if result.returncode == 9:
            return None
        self.assertEqual(result.returncode, 0, result.stderr)
        first, self.active = result.stdout.splitlines()
        outcome, steps, note = first.split(' ', 2)
        return outcome, int(steps), note

    def test_the_japanese_client_takes_the_files_of_its_own_game(self):
        self.tool = build(self.root, '-DSIFAS_MV_JP')
        self.assertEqual(self.sync()[0], 'none')       # only the Global game has songs here
        self.server.place, self.server.links = '/sifac/runtime/jp/', LINKS[1]
        self.assertEqual(self.sync()[0], 'updated')
        self.check()

    def check(self, links=None):
        """'current' names a complete set with this stage table."""
        name = (self.root / 'current').read_text()
        folder = self.root / 'sets' / name.strip()
        self.assertEqual((folder / 'index').read_bytes(), self.server.index)
        table = (folder / 'stage-links.tsv').read_bytes()
        self.assertEqual(table, self.server.links if links is None else links)
        self.assertEqual(name, 'set-' + sha(self.server.index + table)[:16] + '\n')
        for key, data in self.server.files.items():
            self.assertEqual((folder / key).read_bytes(), data, key)
            self.assertFalse((folder / key).is_symlink())
        return folder

    def only(self, folder):
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['current', 'sets'])
        self.assertEqual(list((self.root / 'sets').iterdir()), [folder])
        self.assertFalse(list(self.root.rglob('*.part')))
        self.assertFalse(list(self.root.rglob('.repair')))

    def test_download_then_one_request_until_something_changes(self):
        self.assertEqual(self.sync()[0], 'updated')
        first = self.check()
        self.only(first)
        self.assertEqual(self.active, str(first))
        self.server.requests.clear()
        self.assertEqual(self.sync()[0], 'current')
        self.assertEqual(self.server.requests, [('current', None)])
        self.server.requests.clear()
        self.server.links = LINKS[1]  # another stage: only the table is downloaded
        self.assertEqual(self.sync()[0], 'updated')
        self.only(self.check())
        self.assertEqual([path for path, _ in self.server.requests], ['current', 'index', 'stage-links.tsv'])

    def test_no_sifac_files_on_the_server(self):
        self.server.published = False
        self.assertEqual(self.sync()[0], 'none')
        self.assertEqual(self.server.requests, [('current', None)])
        self.assertEqual(list(self.root.iterdir()), [])
        self.server.published = True
        self.sync()
        folder = self.check()
        self.server.published = False
        self.assertEqual(self.sync()[0], 'none')  # what is here stays usable
        self.assertEqual(self.active, str(folder))

    def test_a_dropped_connection_resumes(self):
        self.server.cut['files/effects/one.rgb'] = 100000
        self.assertEqual(self.sync()[0], 'failed')
        self.assertFalse((self.root / 'current').exists())
        self.assertEqual((self.root / 'incoming/effects/one.rgb.part').stat().st_size, 100000)
        self.server.requests.clear()
        self.assertEqual(self.sync()[0], 'updated')
        self.assertIn(('files/effects/one.rgb', 'bytes=100000-'), self.server.requests)
        self.assertNotIn('files/inputs/0220.bin', [path for path, _ in self.server.requests])
        self.only(self.check())
        shutil.rmtree(self.root / 'sets')
        self.server.cut['files/effects/one.rgb'] = 100000
        self.server.ignores_range = True  # a server that starts again from byte 0
        self.assertEqual(self.sync()[0], 'failed')
        self.assertEqual(self.sync()[0], 'updated')
        self.only(self.check())

    def test_server_addresses(self):
        port = self.server.server_port
        for url, reached in ((f'HTTP://localhost:{port}/', True), (f'http://127.0.0.1:{port}/behind/', True),
                             (f'http://[::1]:{port}', False), (f'https://127.0.0.1:{port}', False), ('127.0.0.1', False)):
            with self.subTest(url):
                self.server.prefix = '/behind' if 'behind' in url else ''
                self.url = url
                outcome, _steps, note = self.sync()
                self.assertEqual(outcome != 'failed', reached, note)

    def test_a_download_from_before_an_app_update_is_checked_again(self):
        self.server.cut['files/effects/one.rgb'] = 100000
        self.assertEqual(self.sync()[0], 'failed')
        self.assertTrue((self.root / 'incoming/inputs/0220.bin').is_file())
        old = self.server.files['inputs/0220.bin']
        self.server.files['inputs/0220.bin'] = old[:-1] + bytes([old[-1] ^ 1])  # the same size
        self.server.index = b''.join(b'%s %d %s\n' % (key.encode(), len(data), sha(data).encode())
                                     for key, data in self.server.files.items())
        self.pin = sha(self.server.index)
        self.assertEqual(self.sync()[0], 'updated')
        self.only(self.check())

    def test_damaged_answers_change_nothing(self):
        self.sync()
        first = self.check()
        good, table = dict(self.server.files), self.server.links
        self.server.links = LINKS[1]
        for key in ('effects/one.rgb', 'client.idx'):
            (first / key).write_bytes(b'')  # so it has to come from the server
            for data in (good[key][:-1] + b'?', good[key][:-1], good[key] + b'more'):
                self.server.files[key] = data
                outcome, _steps, note = self.sync()
                self.assertEqual(outcome, 'failed')
                self.assertIn(key, note)
                self.assertEqual((self.root / 'current').read_text().strip(), first.name)
                self.assertTrue(first.is_dir())
            del self.server.files[key]
            self.assertIn('HTTP 404', self.sync()[2])
            self.server.files[key] = good[key]
        self.assertEqual(self.sync()[0], 'updated')
        self.only(self.check())
        self.assertNotEqual(self.server.links, table)

    def test_only_the_pinned_files_are_accepted(self):
        self.pin = '0' * 64
        self.assertIn('other SIFAC files', self.sync()[2])
        self.pin = ''  # the pin the app is compiled with
        self.assertIn('other SIFAC files', self.sync()[2])
        self.assertEqual(self.server.requests, [('current', None)] * 2)
        self.pin = sha(self.server.index)
        answers = self.server.answers
        for change in ({'set': '../../outside'}, {'set': 'set-0000000000000000'}, {'links': '0' * 64}, {'links': 'x'}):
            value = {**json.loads(answers()['current']), **change}
            self.server.answers = lambda value=value: {**answers(), 'current': json.dumps(value).encode()}
            self.assertEqual(self.sync()[0], 'failed', change)
        self.server.answers = lambda: {**answers(), 'current': b'<html>'}
        self.assertEqual(self.sync()[0], 'failed')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_repairs_corrupt_local_links_and_index_even_at_the_same_size(self):
        self.sync()
        folder = self.check()
        for key in ('stage-links.tsv', 'client.idx'):
            path = folder / key
            path.write_bytes(b'?' + path.read_bytes()[1:])
            self.server.requests.clear()
            self.assertEqual(self.sync()[0], 'updated', key)
            self.only(self.check())
            files = [p for p, _ in self.server.requests if p.startswith('files/')]
            self.assertEqual(files, [] if key == 'stage-links.tsv' else ['files/client.idx'])

    def test_manual_retry_repairs_a_same_size_effect_and_resumes(self):
        self.sync()
        folder = self.check()
        key = 'effects/one.rgb'
        path = folder / key
        path.write_bytes(b'?' + path.read_bytes()[1:])
        self.server.requests.clear()
        self.assertEqual(self.sync()[0], 'current')  # no routine hash of all effects
        self.assertEqual(self.server.requests, [('current', None)])
        self.server.cut['files/' + key] = 1234
        self.assertEqual(self.sync(0, 'full')[0], 'failed')
        self.assertEqual(self.active, str(folder))
        self.server.requests.clear()
        self.assertEqual(self.sync()[0], 'updated')
        self.assertIn(('files/' + key, 'bytes=1234-'), self.server.requests)
        self.only(self.check())
        self.server.requests.clear()
        self.assertEqual(self.sync(0, 'full')[0], 'current')
        self.assertEqual(self.server.requests, [('current', None)])

    def test_retry_before_any_bytes_arrived_still_repairs_the_bad_effect(self):
        self.sync()
        folder = self.check()
        key = 'effects/one.rgb'
        path = folder / key
        path.write_bytes(b'?' + path.read_bytes()[1:])
        data = self.server.files.pop(key)
        self.assertEqual(self.sync(0, 'full')[0], 'failed')
        self.assertEqual(self.active, str(folder))
        self.server.files[key] = data
        self.assertEqual(self.sync()[0], 'updated')
        self.only(self.check())

    def test_interrupted_repair_keeps_the_active_folder(self):
        self.sync()
        folder = self.check()
        path = folder / 'effects/one.rgb'
        path.write_bytes(b'short')
        self.server.cut['files/effects/one.rgb'] = 1234
        self.assertEqual(self.sync()[0], 'failed')
        self.assertEqual(self.active, str(folder))
        self.assertEqual(path.read_bytes(), b'short')
        self.assertEqual((folder / 'stage-links.tsv').read_bytes(), self.server.links)
        self.server.requests.clear()
        self.assertEqual(self.sync()[0], 'updated')
        self.assertIn(('files/effects/one.rgb', 'bytes=1234-'), self.server.requests)
        self.only(self.check())

    def test_repairs_a_set_that_lost_files(self):
        self.sync()
        folder = self.check()
        (folder / 'inputs/0220.bin').unlink()
        (folder / 'client.idx').write_bytes(b'SFMX')
        self.server.requests.clear()
        self.assertEqual(self.sync()[0], 'updated')
        self.only(self.check())
        self.assertEqual([path for path, _ in self.server.requests],
                         ['current', 'index', 'stage-links.tsv', 'files/inputs/0220.bin', 'files/client.idx'])

    def test_the_older_flat_folder(self):
        for key, data in self.server.files.items():
            (self.root / key).parent.mkdir(parents=True, exist_ok=True)
            (self.root / key).write_bytes(data)
        self.server.published = False
        self.assertEqual(self.sync()[0], 'none')
        self.assertEqual(self.active, str(self.root))
        self.server.published = True
        self.server.requests.clear()
        self.assertEqual(self.sync()[0], 'updated')  # its files are reused
        self.assertEqual(self.active, str(self.check()))
        self.assertEqual([path for path, _ in self.server.requests], ['current', 'index', 'stage-links.tsv'])

    def test_ended_at_every_step(self):
        for update in (False, True):
            step, switched = 0, []
            while True:
                step += 1
                shutil.rmtree(self.root)
                self.root.mkdir()
                self.server.links = LINKS[0]
                if update:
                    self.sync()
                    (self.check() / 'effects/one.rgb').write_bytes(b'')
                    self.server.links = LINKS[1]
                if self.sync(step):
                    break
                current = self.root / 'current'
                name = current.read_text().strip() if current.exists() else ''
                if name == self.server.set():
                    self.check()
                elif update:  # still the first set, apart from the file emptied above
                    self.assertEqual((self.root / 'sets' / name / 'stage-links.tsv').read_bytes(), LINKS[0])
                switched.append(name == self.server.set())
                self.assertIn(self.sync()[0], ('updated', 'current'))
                self.only(self.check())
            self.assertGreater(step, 15)
            self.assertEqual(switched, sorted(switched))  # old, ..., new

    @unittest.skipUnless(os.environ.get('SIFAC_SERVER'), 'SIFAC_SERVER is not set')
    def test_real_server(self):
        command = [self.tool, self.root, os.environ['SIFAC_SERVER'], '']
        for expected in ('updated', 'current'):
            result = subprocess.run(command, capture_output=True, text=True, timeout=600)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.startswith(expected + ' '), result.stdout)
        active = Path(result.stdout.splitlines()[1])
        files = {p.relative_to(active).as_posix(): p for p in active.rglob('*') if p.is_file()}
        self.assertEqual(len(files), 250)  # 248 listed files, index, stage-links.tsv
        if os.environ.get('SIFAC_RUNTIME'):
            for name, path in files.items():
                self.assertEqual(sha(path.read_bytes()), sha((Path(os.environ['SIFAC_RUNTIME']) / name).read_bytes()), name)


if __name__ == '__main__':
    unittest.main()
