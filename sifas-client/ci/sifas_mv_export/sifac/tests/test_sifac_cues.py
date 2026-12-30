"""Shared SIFAC cue evaluator: build inputs, evaluator, and both products' hooks.

    python3 -B -m unittest discover -s sifas-client/ci/sifas_mv_export/sifac/tests -p 'test_*.py' -v

SIFAC_RUNTIME=<sifac-runtime directory> also runs every installed pair.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SIFAC = HERE.parent
CLIENT = SIFAC.parents[2]
UNIFIED = CLIENT.parent if (CLIENT.parent / 'ios/build/build_native.py').is_file() else None
PRODUCTS = {'playcover': CLIENT, **({'unified': UNIFIED} if UNIFIED else {})}
CXX = os.environ.get('CXX') or shutil.which('clang++') or shutil.which('c++')
SOURCES = [SIFAC / name for name in json.loads((SIFAC / 'manifest.json').read_text())['sources']]


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def in_build(repo, code):
    # Each tree has its own common.py, so read each in its own process.
    script = f'import sys; sys.path.insert(0, {str(repo / "ios/build")!r})\nfrom pathlib import Path\nrepo = Path({str(repo)!r})\n'
    return subprocess.run([sys.executable, '-B', '-c', script + code], text=True, capture_output=True)


def evaluator_inputs():
    manifest = json.loads((SIFAC / 'manifest.json').read_text())
    # The renderer's tables are pinned like the sources once build_data.py has written them.
    tables = manifest['render_data'] if (SIFAC / 'render/data').is_dir() else ()
    return {'manifest.json', *manifest['files'], *('render/data/' + name for name in tables)}


class BuildInputs(unittest.TestCase):
    def listed(self, repo, code):
        result = in_build(repo, code + '\nprint(*map(str, paths), sep="\\n")')
        self.assertEqual(result.returncode, 0, result.stderr)
        inside = [Path(line).resolve() for line in result.stdout.splitlines()]
        return {path.relative_to(SIFAC).as_posix() for path in inside if SIFAC in path.parents}

    def test_standalone_builds_compile_and_pin_the_evaluator(self):
        for name, repo in PRODUCTS.items():
            with self.subTest(name):
                self.assertEqual(self.listed(repo, 'import build_standalone_mv as b\npaths = b.source_inputs(repo)[2]'),
                                 evaluator_inputs())
                self.assertEqual(self.listed(repo, 'import build_standalone_mv as b\npaths = b.source_inputs(repo)[0]'),
                                 {path.relative_to(SIFAC).as_posix() for path in SOURCES})

    @unittest.skipUnless(UNIFIED, 'client-only tree')
    def test_unified_host_pins_the_evaluator(self):
        self.assertEqual(self.listed(UNIFIED, 'import build_native as b\npaths = b.host_input_paths(repo)'),
                         evaluator_inputs())

    def test_every_link_has_zlib(self):
        for repo in PRODUCTS.values():
            for name in ('build_native.py', 'build_standalone_mv.py', 'linux/compile_standalone.py'):
                self.assertIn("'-lz'", (repo / 'ios/build' / name).read_text(), name)

    def test_a_changed_or_missing_file_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            copy = Path(temporary) / 'ci/sifas_mv_export/sifac'
            shutil.copytree(SIFAC, copy)
            check = 'from common import sifac_evaluator\nsifac_evaluator(Path(%r))' % temporary
            self.assertEqual(in_build(CLIENT, check).returncode, 0)
            with (copy / 'd88/fx6_table.inc').open('a') as changed:
                changed.write('\n')
            self.assertIn('fx6_table.inc', in_build(CLIENT, check).stderr)
            (copy / 'd88/fx6_table.inc').unlink()
            self.assertNotEqual(in_build(CLIENT, check).returncode, 0)

    def test_contact_pair_is_atomic(self):
        # Test both build trees without requiring game data on the test host.
        for name, repo in PRODUCTS.items():
            with self.subTest(name):
                result = in_build(repo, """
import common, json
pins, *paths = common.sifac_inputs(repo)
table = json.loads(pins.read_text())
data = pins.parent / "render/data"
expected = {data / k: v['sha256'] for k, v in table['render_data'].items()}
import tempfile
from unittest.mock import patch
def digest(p):
    return expected[p] if p in expected else original(p)
original = common.sha256
with patch.object(common, 'sifac_inputs', return_value=[pins, *(p for p in paths if p.parent != data), *expected]), \
     patch.object(common, 'sha256', digest), patch.object(Path, 'is_dir', lambda p: p == data):
    common.sifac_evaluator(repo)
    expected[data/'mv_contact.bin'] = table['client_contact']['mv_contact.bin']['sha256']
    try:
        common.sifac_evaluator(repo)
    except (SystemExit, RuntimeError, ValueError) as exc:
        assert 'mv_contact.bin' in str(exc), exc
    else:
        raise AssertionError('accepted a mixed contact table')
    expected[data/'mv_contact_index.inc'] = table['client_contact']['mv_contact_index.inc']['sha256']
    common.sifac_evaluator(repo)
""")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_stage_links_come_from_the_masterdata(self):
        links = module(SIFAC / 'stage_links.py', 'stage_links')
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'masterdata.db'
            database = sqlite3.connect(path)
            database.executescript('''
                CREATE TABLE m_live_mv (live_id, live_3d_asset_master_id);
                CREATE TABLE m_live_difficulty (live_id, live_3d_asset_master_id);
                CREATE TABLE m_live_3d_asset (id, live_stage_master_id);
                CREATE TABLE m_live_stage (id, stage_model_asset_path, scene_name);
                INSERT INTO m_live_mv VALUES (93220, 9322002), (93220, 9322001), (10001, 5);
                INSERT INTO m_live_difficulty VALUES (93220, 9322002), (10001, NULL);
                INSERT INTO m_live_3d_asset VALUES (9322002, 1900000003), (9322001, 1900000011), (5, 1);
                INSERT INTO m_live_stage VALUES (1900000003, 'sfbody_st003_0123456789abcdef', 'bg0006_01_s1'),
                    (1900000011, 'sfbody_st011_fedcba9876543210', 'bg0006_01_s1'), (1, 'abc', 'bg0006_01_s1');''')
            database.commit()
            database.close()
            self.assertEqual(links.links(path), [
                (93220, 9322001, 'sfbody_st011_fedcba9876543210', 'bg0006_01_s1'),
                (93220, 9322002, 'sfbody_st003_0123456789abcdef', 'bg0006_01_s1')])
            with self.assertRaises(SystemExit):
                links.links(path, [93221])


@unittest.skipUnless(CXX, 'no C++ compiler')
class Evaluator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.temporary.name)
        jobs = [(source, cls.folder / (source.stem + '.o')) for source in SOURCES]
        running = [subprocess.Popen([CXX, *cls.flags(), '-c', source, '-o', output], stderr=subprocess.PIPE, text=True)
                   for source, output in jobs]
        errors = [process.communicate()[1] for process in running]
        if any(process.returncode for process in running):
            raise AssertionError('\n'.join(errors))
        cls.objects = [output for _source, output in jobs]

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    @staticmethod
    def flags():
        return ['-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', *([] if sys.platform == 'darwin' else ['-I', HERE / 'include'])]

    def program(self, source, *flags):
        output = Path(tempfile.mkdtemp(dir=self.folder)) / source.stem
        built = subprocess.run([CXX, *self.flags(), *flags, source, *self.objects, '-lz', '-o', output],
                               capture_output=True, text=True)
        self.assertEqual(built.returncode, 0, built.stderr)
        return output

    def run_program(self, *command):
        result = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout[-2000:] + result.stderr)
        return result.stdout

    def test_effect_lifetime_and_repair(self):
        program = self.program(HERE / 'effect_pool_test.cpp')
        self.run_program(program, program.parent)

    def test_cue_player(self):
        program = self.program(HERE / 'cue_player_test.cpp')
        self.run_program(program, program.parent)

    def test_each_product_hook_in_normal_and_mp4_playback(self):
        for name, repo in PRODUCTS.items():
            with self.subTest(name):
                text = (repo / 'ios/native/SIFASMVExportBindings.mm').read_text()
                hook = re.search(r'(?ms)^extern "C" void SIFASMVMemberLateUpdate\(.*?^}\n', text)
                include = self.folder / name
                include.mkdir()
                (include / 'late_hook.inc').write_text(hook.group())
                for region in ([], ['-DSIFAS_MV_JP=1']):
                    program = self.program(HERE / 'hook_test.cpp', '-DSIFAC_CUES_HOST_TEST', *region, '-I', include)
                    result = self.run_program(program, program.parent)
                    if os.environ.get('SIFAC_RUNTIME'):
                        print(name, 'JP' if region else 'GL', result.splitlines()[0])

    def test_each_product_reports_its_scene_changes(self):
        # Where the hooks sit; the calls themselves are run above.
        for name, repo in PRODUCTS.items():
            with self.subTest(name):
                text = (repo / 'ios/native/SIFASMVExportBindings.mm').read_text()

                def body(start):
                    return text[(at := text.index(start)):text.index('\n}\n', at)]
                self.assertIn('sifacCues::forget("director-replaced");', body('\nvoid observe(void *value) {'))
                self.assertIn('sifacCues::exportEnded(safe);', body('\nbool restore_scene() {'))
                self.assertTrue(body('\nbool begin(const Request &begin_request,bool &refused) {').rstrip().endswith(
                    'sifacCues::exportStarted();\n    phase("rendering independent MV targets"); publish(); return true;'))
                self.assertIn('if(!active){sifacCues::sweep();fallback(manager);return;}',
                              body('\nextern "C" void SIFASMVTimeUpdate('))
                update = body('\nextern "C" void SIFASMVTimeUpdate(')
                self.assertLess(update.index('sifacRender::time();'), update.index('if(!active)'))
                self.assertLess(update.index('capture_frame(rt)'), update.index('sifacRender::step();'))
                self.assertLess(update.index('sifacRender::step();'), update.index('fallback(manager);tick=next;'))
                self.assertIn('fallback(self,mi);sifacRender::live(self);\n        editorPlayback::lens::tick();\n        return;', body('\nextern "C" void SIFASMVLiveUpdate('))
                self.assertIn('sifacRender::forget("director-replaced");', body('\nvoid observe(void *value) {'))
                self.assertIn('sifacRender::offline(false);', body('\nbool restore_scene() {'))
                begin = body('\nbool begin(const Request &begin_request,bool &refused) {')
                self.assertLess(begin.index('sifacRender::offline(true);'), begin.index('snapshot_render_state()'))
                self.assertLess(begin.index('create_render_targets(refused,begin_request.samples)'), begin.index('sifacRender::prepare(rt,'))
                camera = body('\nextern "C" void SIFASMVCameraPostRender(')
                self.assertIn('||sifacRender::drawing(camera)){fallback(camera,mi);return;}', camera)
                # The song list waits for this managed call. Its frames come from the clock hook, in every scene.
                self.assertLess(camera.index('if(!own_thread())'), camera.index('sifacRender::attached();'))
                self.assertLess(camera.index('sifacRender::attached();'), camera.index('if(!active)'))
                self.assertLess(text.index('#include "SIFASMVQueueBindings.inc"'), text.index('render/sifac_render.inc"'))
                self.assertIn('target=sifacRender::compose(target,frameCameras::coreOutput());\n    if(!render_final_overlay(target)){',
                              body('\nvoid capture_frame(void *target) {'))
                # A frame waiting for a pixel buffer is composed later, which needs an active camera.
                self.assertNotIn('suspend_rendering(', body('\nvoid capture_frame(void *target) {'))
                self.assertIn('return liveVO;\n    sifacCues::observeLoad(liveVO);',
                              body('\nextern "C" void *SIFASMVQueueLiveVO('))

    def test_runtime_check_rejects_partial_install(self):
        program = self.program(HERE / 'runtime_check.cpp', '-DSIFAC_CHECK_FIXTURE')
        result = subprocess.run([program, program.parent], text=True, capture_output=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('live 93222 asset 9322201 rejected: runtime-data', result.stdout)
        self.assertRegex(result.stdout, r'[1-9]\d* pair\(s\) evaluated, [1-9]\d* rejected')

    @unittest.skipUnless(os.environ.get('SIFAC_RUNTIME'), 'SIFAC_RUNTIME is not set')
    def test_installed_runtime(self):
        program = self.program(HERE / 'runtime_check.cpp')
        print(self.run_program(program, os.environ['SIFAC_RUNTIME']).strip())


if __name__ == '__main__':
    unittest.main()
