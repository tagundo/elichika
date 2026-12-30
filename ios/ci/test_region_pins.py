"""The Japanese pins belong to the Global ones, and each is proven.

SIFAS_MV_SOURCE_IPA and SIFAS_MV_SOURCE_IPA_JP (the pinned games) also derive them again."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

IOS = Path(__file__).resolve().parents[1]
CLIENT = IOS if (IOS / 'build/region_pins.py').is_file() else IOS.parent / 'sifas-client/ios'
sys.path.insert(0, str(IOS / 'build'))
import build_standalone_mv                                        # noqa: E402
import common                                                     # noqa: E402
import mv_export_patch                                            # noqa: E402

LINE = re.compile(r'^(?:constexpr \w+ (k\w+)(?:\[\])?=(.*?);|#define (\w+) (.*?))(?: *//.*)?$', re.M)
SHARED = ['build/common.py', 'build/mv_export_patch.py', 'build/build_standalone_mv.py', 'build/emit_mv_static_header.py',
          'build/inputs_jp.lock.json', 'build/mv_export_profile_JP.json', 'native/SIFASMVRegion.h', 'native/SIFASMVRegionPins.h',
          'native/SIFASMVRegionPinsJP.h', 'native/SIFASMVExportPatchProfileJP.h', 'native/SIFASMVStaticProfileJP.json',
          'native/SIFASMVStaticBindingsJP.hpp', 'native/SIFASProfile.h', 'ci/test_region_pins.py']


def pins(name):
    return {a or b: v or w for a, v, b, w in LINE.findall((IOS / 'native' / name).read_text())}


class RegionPins(unittest.TestCase):
    def setUp(self):
        self.report = json.loads((CLIENT / 'build/region_pins.json').read_text())

    def test_both_folders_have_the_same_files(self):
        for name in SHARED:
            self.assertEqual((IOS / name).read_bytes(), (CLIENT / name).read_bytes(), name)

    def test_every_pin_has_a_counterpart_and_a_proof(self):
        gl, jp = pins('SIFASMVRegionPins.h'), pins('SIFASMVRegionPinsJP.h')
        self.assertEqual(list(gl), list(jp))
        self.assertGreater(len(gl), 85)
        proofs = self.report['pins']
        for name, value in gl.items():
            if re.fullmatch(r'0x1[0-9a-f]{8}|\d{3,}', value):
                self.assertNotEqual(value, jp[name], name)
                self.assertEqual((str(proofs[name]['GL']), str(proofs[name]['JP'])), (value, jp[name]), name)

    def test_sources_use_no_address_of_their_own(self):
        listed = {'SIFASMVRegionPins.h', 'SIFASMVRegionPinsJP.h', 'SIFASMVExportPatchProfile.h', 'SIFASMVExportPatchProfileJP.h',
                  'SIFASMVStaticBindings.hpp', 'SIFASMVStaticBindingsJP.hpp'}
        sifac = CLIENT.parent / 'ci/sifas_mv_export/sifac'
        paths = [p for folder in (IOS / 'native', sifac, sifac / 'render') for p in folder.glob('*.*')
                 if p.suffix in ('.h', '.hpp', '.inc', '.mm') and p.name not in listed and not p.name.startswith('sifac_ios_bindings')]
        self.assertGreater(len(paths), 40)
        for path in paths:
            code = re.sub(r'//[^\n]*|/\*.*?\*/', '', path.read_text(), flags=re.S)
            self.assertEqual(re.findall(r'\b0x1[0-9a-f]{8}\b', code), [], path.name)

    def test_the_proofs_hold(self):
        """The same code in both games, or one of the four differences somebody has read."""
        rows = {f'{part} {name}': row for part in ('hooks', 'pins', 'static_profile', 'sifac') for name, row in self.report[part].items()}
        self.assertGreater(len(rows), 400)
        read = set()
        for name, row in rows.items():
            self.assertTrue(row['by'], name)
            if 'same_code' not in row:
                self.assertRegex(row['is'], r'^(class|usage cell of|usage list of|section) ', name)
            elif not row['same_code']:
                read.add(row['is'])
                self.assertTrue(row['difference'], name)
            elif row['is'].startswith('native function'):
                self.assertTrue(len(row['by']) > 1 or row['callers_that_agree'] > 1, name)
        self.assertEqual(read, {
            'UnityEngine.Camera LLAS.Scene.Live.Components.LiveCoreCamera::get_Camera()',
            'System.Boolean LLAS.SceneManager::get_IsTransition()',
            'System.Void LLAS.Scene.Live.Components.LiveCoreCameraManager::Update()',
            'System.Void LLAS.Scene.Live.Components.LiveCoreCamera::SetRenderTextures('
            'UnityEngine.RenderTexture, UnityEngine.RenderTexture, UnityEngine.RenderTexture)',
        })
        self.assertEqual(self.report['layouts']['classes_that_differ'], sorted(self.report['layouts']['classes_that_differ']))

    def test_generated_files_belong_together(self):
        profile = mv_export_patch.load_profile('JP')
        self.assertEqual((IOS / 'native/SIFASMVExportPatchProfileJP.h').read_text(), mv_export_patch.generated_header(profile))
        static = json.loads((IOS / 'native/SIFASMVStaticProfileJP.json').read_text())
        for region, suffix in (('GL', ''), ('JP', 'JP')):
            game = common.region_lock(IOS.parent, region)['game']
            layout = mv_export_patch.LAYOUTS[region]
            self.assertEqual((game['main_sha256'], game['main_uuid']), (layout.source_sha, layout.uuid.hex()))
            self.assertEqual(self.report[region]['main'], game['main_sha256'])
            self.assertEqual(self.report[region]['features'], game['feature_sha256'])
            bindings = IOS / f'native/SIFASMVStaticBindings{suffix}.hpp'
            self.assertIn(common.sha256(IOS / f'native/SIFASMVStaticProfile{suffix}.json'), bindings.read_text().split('\n')[0])
        self.assertEqual(static['image_sha256'], profile['source_main_sha256'])
        for hook, key in (('hook[LIVE]', 'liveUpdate'), ('hook[POST]', 'cameraPostRender')):
            self.assertEqual(int(static['methods'][hook]['va'], 16), next(h['va'] for h in profile['hooks'] if h['key'] == key))

    def test_the_japanese_client_keeps_the_games_identity(self):
        """It replaces the released one, and llas-patcher.dylib must not take it for the Global game."""
        original = {'MinimumOSVersion': '13.0', 'CFBundleIdentifier': 'com.klab.lovelive.allstars', 'CFBundleDisplayName': 'スクスタ'}
        info = build_standalone_mv.standalone_info(original, '2026.12.22.1', 'JP')
        self.assertEqual({k: info[k] for k in original}, original)
        self.assertEqual((info['SIFASBuildVersion'], info['UIFileSharingEnabled']), ('2026.12.22.1', True))

    def test_a_lock_of_the_other_game_is_refused(self):
        with self.assertRaises(ValueError):
            common.game_region(IOS.parent, {'main_uuid': '00' * 16})

    @unittest.skipUnless(os.getenv('SIFAS_MV_SOURCE_IPA') and os.getenv('SIFAS_MV_SOURCE_IPA_JP'), 'needs both pinned games')
    def test_the_games_give_the_committed_pins(self):
        result = subprocess.run([sys.executable, '-B', CLIENT / 'build/region_pins.py', '--check', '--gl', os.environ['SIFAS_MV_SOURCE_IPA'],
                                 '--jp', os.environ['SIFAS_MV_SOURCE_IPA_JP']], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
