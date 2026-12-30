"""The D88 stage renderer on its pinned iOS calls, driven on Linux without the game.

    python3 -B -m unittest discover -s sifas-client/ci/sifas_mv_export/sifac/tests -p 'test_*.py' -v

render/data comes from render/build_data.py. For the rest name the private inputs:

    SIFAC_IPA=<GL 3.12.0 IPA>              reads the pinned calls from the image again
    SIFAC_RUNTIME=<sifac-runtime folder>   the installed D88 data and
    SIFAC_SCENES=<folder of stage_dump.py> the stage bodies: every stage and every song
    SIFAC_D88=<android folder of the D88 archive> its own renderer, compiled for this machine
                                           and compared with ours frame by frame. SIFAC_RUNTIME
                                           then needs sf59-ios.unity and its row in the index
    SIFAC_D88_ALL=1                        that comparison for every stage, not only st003
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = Path(__file__).resolve().parent
SIFAC = HERE.parent
RENDER = SIFAC / 'render'
CXX = os.environ.get('CXX') or shutil.which('clang++') or shutil.which('clang++-18')
DATA = (RENDER / 'data').is_dir()
RUNTIME, SCENES, D88 = (os.environ.get(name) for name in ('SIFAC_RUNTIME', 'SIFAC_SCENES', 'SIFAC_D88'))
# Only Linux needs the stand-ins for system headers.
SYSTEM = [] if sys.platform == 'darwin' else ['-I', HERE / 'include']
FLAGS = ['-std=c++17', '-Wall', '-Wextra', '-Werror', f'-DSIFAC_RENDER_DIR="{RENDER}/"', *SYSTEM]


def build(program, sifac=SIFAC, *flags):
    sources = [sifac / name for name in ('d88/sifac_session.cpp', 'd88/sifac_cue_clock.cpp', 'sifac_cue_player.cpp')]
    subprocess.run([CXX, '-std=c++17', '-O1', *(flags or ('-Wall', '-Wextra', '-Werror')), f'-DSIFAC_RENDER_DIR="{sifac}/render/"',
                    *SYSTEM, sifac / 'tests/render_test.cpp', *sources, '-lz', '-o', program], check=True)


class Bindings(unittest.TestCase):
    def test_formation_background_bindings(self):
        import runpy
        methods, fields, _, _ = runpy.run_path(str(RENDER / 'build_bindings.py'))['requests']()
        owner = 'LLAS.Scene.EntryPoint.BackgroundScene'
        for suffix in ('', '_jp'):
            profile = json.loads((RENDER / f'sifac_ios_profile{suffix}.json').read_text())
            for name, t, offset in [('backgroundObject', 'UnityEngine.GameObject', 88),
                                    ('backgroundTexture', 'UnityEngine.Texture2D', 104)]:
                self.assertIn('sifac_stage_choice.h', fields[(owner, name, t, 8)])
                row, = [v for v in profile['fields'] if v['owner'] == owner and v['name'] == name]
                self.assertEqual((row['actual_type'], row['offset'], row['size']), (t, offset, 8))
            self.assertTrue(any(v['owner'] == 'UnityEngine.GameObject' and v['name'] == 'GetComponentsInChildren'
                                and v['parameter_types'] == ['System.Type', 'System.Boolean'] for v in profile['methods']))

    def test_table_is_the_profile(self):
        """Every row of the compiled table has the metadata's owner, signature, address and code."""
        for suffix in ('', '_jp'):
            with self.subTest(suffix or 'gl'):
                self.check_table(json.loads((RENDER / f'sifac_ios_profile{suffix}.json').read_text()),
                                 (RENDER / f'sifac_ios_bindings{suffix}.inc').read_text())

    def test_both_games_give_the_same_calls(self):
        """The Japanese table may differ in addresses and code only. region_pins.py compares the code itself."""
        gl, jp = [json.loads((RENDER / f'sifac_ios_profile{suffix}.json').read_text()) for suffix in ('', '_jp')]
        self.assertNotEqual(gl['image_sha256'], jp['image_sha256'])
        plain = [[{k: v for k, v in row.items() if k not in ('va', 'first32hex', 'metadata_index')} for row in p['methods']] for p in (gl, jp)]
        self.assertEqual(*plain)
        self.assertEqual([gl[k] for k in ('fields', 'list', 'missing')], [jp[k] for k in ('fields', 'list', 'missing')])
        self.assertFalse([a['name'] for a, b in zip(gl['methods'], jp['methods']) if a['va'] == b['va']])

    def test_native_sampler_matches_both_games(self):
        gl, jp = [json.loads((RENDER / f'sifac_ios_profile{suffix}.json').read_text())['sampler']
                  for suffix in ('', '_jp')]
        self.assertNotEqual(gl['va'], jp['va'])
        self.assertEqual({**gl, 'va': jp['va']}, jp)
        self.assertEqual([gl[key] for key in ('cached_ptr', 'filter_offset', 'aniso_offset',
                                               'bias_offset', 'wrap_offset')], [16, 56, 60, 64, 68])
        for suffix, profile in (('', gl), ('_jp', jp)):
            text = (RENDER / f'sifac_ios_bindings{suffix}.inc').read_text()
            self.assertIn('set_aniso=' + profile['va'] + 'ULL;', text)
            head = ','.join(f'0x{x:02x}' for x in bytes.fromhex(profile['first32hex']))
            self.assertIn('aniso_head[32]={' + head + '};', text)

    def check_table(self, profile, text):
        owners = re.findall(r'^    \{\{"([^"]+)",(0x[0-9a-f]+)ULL,\w+\},\d+\},$', text, re.M)
        self.assertEqual(owners, [(name, row['raw_type_va']) for name, row in profile['classes'].items()])
        rows = re.findall(r'^    \{&classes\[(\d+)\],"([^"]+)","([^"]+)","([^"]*)",(\w+),(\w+),(\d+),(0x[0-9a-f]+)ULL,call(\d+),\{([^}]+)\}\},$', text, re.M)
        self.assertEqual(len(rows), len(profile['methods']))
        casts = dict(re.findall(r'^static void call(\d+)\(.*native<(.+?)>\((?:0x[0-9a-f]+)ULL\)', text, re.M))
        for i, (row, want) in enumerate(zip(rows, profile['methods'])):
            owner, name, result, parameters, static, _reference, _size, address, thunk, head = row
            with self.subTest(want['name']):
                self.assertEqual((owners[int(owner)][0], name, result, parameters, static == 'true', int(address, 16), int(thunk)),
                                 (want['owner'], want['name'], want['return_type'], ','.join(want['parameter_types']),
                                  want['is_static'], int(str(want['va']), 0), i))
                self.assertEqual(len(head.split(',')), 32)
                # self unless static, the declared parameters, and the MethodInfo.
                arguments = re.search(r'\(\*\)\((.*)\)$', casts[thunk])[1].split(',')
                self.assertEqual(len(arguments), len(want['parameter_types']) + (not want['is_static']) + 1)
                self.assertEqual(arguments[-1], 'const void *')

    @unittest.skipUnless(os.environ.get('SIFAC_IPA'), 'SIFAC_IPA is not set')
    def test_the_image_gives_the_same_table(self):
        result = subprocess.run([sys.executable, '-I', RENDER / 'build_bindings.py', '--ipa', os.environ['SIFAC_IPA'], '--check'],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    @unittest.skipUnless(os.environ.get('SIFAC_IPA_JP'), 'SIFAC_IPA_JP is not set')
    def test_the_japanese_image_gives_the_same_table(self):
        result = subprocess.run([sys.executable, '-I', RENDER / 'build_bindings.py', '--ipa', os.environ['SIFAC_IPA_JP'],
                                 '--region', 'JP', '--check'], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(CXX, 'no C++ compiler')
@unittest.skipUnless(DATA, 'render/data is missing: run render/build_data.py')
class Frames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.program = Path(cls.folder.name) / 'render_test'
        build(cls.program)

    def play(self, *arguments):
        result = subprocess.run([self.program, *map(str, arguments)], text=True, errors='replace', capture_output=True, timeout=600)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_performer_rows(self):
        program = Path(self.folder.name) / 'performer_rows'
        subprocess.run([CXX, *FLAGS, '-O2', HERE / 'PerformerRowsTests.cpp', '-lz', '-o', program], check=True)
        subprocess.run([program], check=True)

    def test_display_pages(self):
        self.assertIn('shared display pages', self.play('displays', self.folder.name))

    def test_gaze(self):
        self.assertIn('184 hand gaze submissions', self.play('gaze', self.folder.name))

    def test_home_and_mv_costume(self):
        result = self.play('costume', self.folder.name)
        self.assertIn('home costume', result)
        self.assertIn('MV costume', result)

    def test_stage_choice(self):
        result = self.play('choice', self.folder.name)
        self.assertIn('local stage selection', result)
        self.assertIn('per-song stage', result)

    def test_split_samples(self):
        self.assertIn('split MSAA: 112 settings', self.play('panels', self.folder.name))

    def test_msaa(self):
        self.assertIn('MSAA color and depth', self.play('msaa', self.folder.name))

    def test_costume_filter(self):
        self.assertIn('costume filter, shared textures', self.play('fabric', self.folder.name))

    def test_prop_outlines(self):
        self.assertIn('shared and late props', self.play('props', self.folder.name))

    def test_outlines(self):
        self.assertIn('shared outlines', self.play('outlines', self.folder.name))

    def test_face_preparation(self):
        self.assertIn('nine simultaneous winks', self.play('faces', self.folder.name))

    def test_signatures(self):
        methods = json.loads((RENDER / 'sifac_ios_profile.json').read_text())['methods']
        self.assertIn(f'{len(methods)} thunks match their metadata', self.play('bindings'))

    def test_the_japanese_build(self):
        """The same sources with the Japanese table: signatures, song list, a stage and stock songs."""
        program = Path(self.folder.name) / 'render_test_jp'
        build(program, SIFAC, '-Wall', '-Wextra', '-Werror', '-DSIFAS_MV_JP=1')
        runs = [['bindings'], ['costume', self.folder.name], ['choice', self.folder.name], ['panels', self.folder.name], ['gaze', self.folder.name], ['msaa', self.folder.name], ['menu'], ['displays', self.folder.name], ['fabric', self.folder.name], ['props', self.folder.name], ['outlines', self.folder.name], ['faces', self.folder.name], ['rules', tempfile.mkdtemp(dir=self.folder.name)]]
        if RUNTIME and SCENES:
            runs.append(['stage', RUNTIME, Path(SCENES) / 'st003.scene', 220])
        for run in runs:
            with self.subTest(run[0]):
                result = subprocess.run([program, *map(str, run)], text=True, errors='replace', capture_output=True, timeout=600)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_song_list(self):
        """Start, songs, moved stages, late loads, leaving, faults and thousands of songs without a leak."""
        print(self.play('menu').strip(), file=sys.stderr)

    def test_stage_pictures(self):
        """Every offset of the index is one whole PNG, and together they are the rest of the file."""
        index = (RENDER / 'data/mv_contact_index.inc').read_text()
        rows = [tuple(map(int, row)) for row in re.findall(r'^    \{(19\d{8}),(\d+),(\d+)\},$', index, re.M)]
        data, end = (RENDER / 'data/mv_contact.bin').read_bytes(), int(re.search(r'byte_count = (\d+);', index)[1])
        self.assertEqual(len({row[0] for row in rows}), 30)
        for stage, start, size in rows:
            self.assertEqual(start, end, stage)
            end, at = start + size, start + 8
            self.assertEqual(data[start:at], b'\x89PNG\r\n\x1a\n')
            kinds, pixels = [], b''
            while at < end:
                length, kind = struct.unpack_from('>I4s', data, at)
                body = data[at + 4:at + 8 + length]
                self.assertEqual(zlib.crc32(body), struct.unpack_from('>I', data, at + 8 + length)[0], stage)
                kinds.append(kind)
                pixels += body[4:] if kind == b'IDAT' else b''
                at += 12 + length
            self.assertEqual((at, kinds[0], kinds[-1]), (end, b'IHDR', b'IEND'), stage)
            self.assertEqual(struct.unpack_from('>IIBB', data, start + 16), (480, 270, 8, 2), stage)
            self.assertEqual(len(zlib.decompress(pixels)), 270 * (1 + 3 * 480), stage)
        self.assertEqual(end, len(data))

    def test_stock_songs_and_failures(self):
        with tempfile.TemporaryDirectory() as empty:
            self.play('rules', empty)

    def scenes(self):
        if not RUNTIME or not SCENES:
            self.skipTest('SIFAC_RUNTIME and SIFAC_SCENES are not set')
        found = sorted(Path(SCENES).glob('st[0-9][0-9][0-9].scene'))
        self.assertTrue(found, 'no st*.scene in SIFAC_SCENES')
        return found

    def test_every_stage_and_song(self):
        scenes = self.scenes()
        data = (Path(RUNTIME) / 'client.idx').read_bytes()
        songs = [struct.unpack_from('<2I', data, at)[1] for at in range(16, len(data), 272) if struct.unpack_from('<I', data, at)[0] == 1]
        runs = []
        for newer in (False, True):    # the PS4 generation of a stage plays only its own songs
            stages = [path for path in scenes if (path.stem >= 'st100') == newer]
            tracks = sorted(song for song in songs if (song >= 1000) == newer)
            if stages:
                runs += [(stages[i % len(stages)], tracks[i % len(tracks)]) for i in range(max(len(stages), len(tracks)))]
        with ThreadPoolExecutor(2) as pool:
            for (scene, song), result in zip(runs, pool.map(lambda run: subprocess.run(
                    [self.program, 'stage', RUNTIME, *map(str, run)], text=True, errors='replace', capture_output=True), runs)):
                with self.subTest(scene=scene.stem, song=song):
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        print(f'{len(runs)} runs, {len({run[0] for run in runs})} stages, {len({run[1] for run in runs})} songs', file=sys.stderr)

    def test_every_call_may_fail(self):
        scene = self.scenes()[0]
        self.play('faults', RUNTIME, scene, 150 if scene.stem < 'st100' else 1210)


@unittest.skipUnless(CXX, 'no C++ compiler')
@unittest.skipUnless(DATA, 'render/data is missing: run render/build_data.py')
class SideBySide(unittest.TestCase):
    """The same frames through this renderer and through D88's Android sources."""
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.program = cls.folder / 'compare_test'
        sources = [SIFAC / name for name in json.loads((SIFAC / 'manifest.json').read_text())['sources']]
        subprocess.run([CXX, *FLAGS, '-O2', HERE / 'compare_test.cpp', *sources, '-lz', '-ldl', '-o', cls.program], check=True)

    def run_it(self, *arguments):
        result = subprocess.run([self.program, *map(str, arguments)], text=True, errors='replace', capture_output=True, timeout=1200)
        self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr)
        return result.stdout.strip().split('\n')[-1]

    def inputs(self):
        if not RUNTIME or not SCENES:
            self.skipTest('SIFAC_RUNTIME and SIFAC_SCENES are not set')
        bank = Path(RUNTIME) / 'sf59-ios.unity'
        if not bank.is_file():
            self.skipTest('SIFAC_RUNTIME has no sf59-ios.unity: build_data.py --converter --bank')
        shaders = self.folder / 'sf59.shaders'
        if not shaders.is_file():
            subprocess.run([sys.executable, '-I', HERE / 'stage_dump.py', bank, shaders], check=True)
        return shaders

    def library(self):
        if not D88:
            self.skipTest('SIFAC_D88 is not set')
        library, source = self.folder / 'd88_reference.so', Path(D88)
        if not library.is_file():
            subprocess.run([CXX, '-shared', '-fPIC', '-std=c++17', '-O1', '-w', '-fno-exceptions', '-fno-rtti',
                            '-fvisibility=hidden', '-ffunction-sections', '-fdata-sections', '-Wl,-Bsymbolic', '-Wl,--gc-sections',
                            f'-DMV_CONTACT_BLOB="{RENDER / "data/mv_contact.bin"}"', '-I', HERE / 'include', '-I', source,
                            '-I', source / 'native', HERE / 'd88_reference.cpp', source / 'sifac_session.cpp',
                            source / 'sifac_cue_clock.cpp', '-lz', '-o', library], check=True)
        return library

    def reference(self):
        shaders = self.inputs()
        return self.library(), RUNTIME, shaders

    def test_song_list_equals_d88(self):
        """Pictures, writes, handles and counters after every frame of a random walk through the menu."""
        print(self.run_it('menu', self.library()), file=sys.stderr)

    def test_only_the_pinned_bank_file(self):
        with tempfile.TemporaryDirectory() as empty:
            self.run_it('bank', empty)

    def test_an_incomplete_bank(self):
        shaders = self.inputs()
        self.run_it('spoiled', RUNTIME, shaders, Path(SCENES) / 'st003.scene')

    def test_songs_equal_d88(self):
        """0220 on st003 at every frame rate, and op210 laser fans, which only the PS4 songs have."""
        inputs = self.reference()
        runs = [('st003', 220, fps) for fps in (30, 60, 120)] + [('st101', 1210, 60)]
        if os.environ.get('SIFAC_D88_ALL'):
            runs += [(path.stem, 220 if path.stem < 'st100' else 1210, 60) for path in sorted(Path(SCENES).glob('st[0-9]*.scene'))
                     if path.stem not in ('st003', 'st101')]
        with ThreadPoolExecutor(2) as pool:
            jobs = [(run, pool.submit(self.run_it, 'song', *inputs, Path(SCENES) / f'{run[0]}.scene', *run[1:])) for run in runs]
            for run, job in jobs:
                with self.subTest(run):
                    line = job.result()
                    print(line, file=sys.stderr)
                    if run[1] == 1210:
                        self.assertNotIn(' 0 op210 windows', line)

    def test_one_stage_after_another(self):
        inputs = self.reference()
        with tempfile.TemporaryDirectory() as empty:
            print(self.run_it('life', *inputs, *(Path(SCENES) / f'{name}.scene' for name in ('st003', 'st001')), empty), file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
