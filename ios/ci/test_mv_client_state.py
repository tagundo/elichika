"""Client-side rules of the MP4 exporter that run without an Apple device."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# Both products are built from the same exporter sources.
SHARED = ('MVRenderPlan.hpp', 'SIFASMVExportSession.mm', 'SIFASMVExportExtras.hpp', 'SIFASMVExportLanguage.hpp', 'SIFASMVExportChinese.hpp',
          'SIFASMVExportPolicy.hpp', 'SIFASMVExportCapabilities.h', 'SIFASMVClientMenu.hpp', 'SIFASMVInlineAlert.hpp', 'SIFASMVClientTexts.hpp',
          'SIFASMVStandaloneMenu.mm', 'SIFASMVCornerHold.mm', 'SIFASMVFrameCameras.hpp', 'SIFASMVAppPause.hpp',
          'SIFASMVDeviceCheckPolicy.hpp', 'SIFASMVDeviceCheckReport.hpp', 'SIFASMVDeviceCheckFiles.hpp',
          'SIFASMVDeviceCheckBindings.hpp', 'SIFASMVLogKeeper.hpp', 'SIFASMVExportLog.h',
          'SIFASMVDeviceCheck.h', 'SIFASMVDeviceCheck.mm', 'SIFASMVExportSession.h', 'SIFACRuntimeSync.h', 'SIFACRuntimeSync.mm',
          'tests/MVExportPolicyTests.cpp', 'tests/DeviceCheckTests.cpp')
sys.path.insert(0, str(ROOT / 'build'))
from generate_mv_static_bindings import Registry


class ClientStateTests(unittest.TestCase):
    def run_cpp(self, source):
        compiler = shutil.which('clang++') or shutil.which('g++')
        if not compiler:
            self.skipTest('no C++ compiler')
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'test'
            subprocess.run([compiler, '-std=c++17', '-Wall', '-Wextra', '-Werror', '-I', ROOT / 'native',
                            ROOT / source, '-o', program], check=True)
            self.assertIn('passed', subprocess.run([program], check=True, capture_output=True, text=True).stdout)

    def test_frame_cameras_and_app_pause(self):
        self.run_cpp('ci/test_mv_client_state.cpp')

    def test_export_policy(self):
        self.run_cpp('native/tests/MVExportPolicyTests.cpp')

    def test_both_trees_have_the_same_exporter(self):
        repository = next((folder for folder in ROOT.parents if (folder / 'sifas-client/ios/native').is_dir()), None)
        if not repository:
            self.skipTest('only one tree is present')
        for name in SHARED:
            self.assertEqual((repository / 'ios/native' / name).read_bytes(),
                             (repository / 'sifas-client/ios/native' / name).read_bytes(), name)

    def test_combined_quality_and_report(self):
        source = (ROOT / 'native/SIFASMVExportSession.mm').read_text()
        group = source.split('- (NSString *)beginCombinedGroup:(NSArray<NSString *> *)identifiers {', 1)[1].split('\n}', 1)[0]
        self.assertNotIn('[sources.firstObject mutableCopy]', group)
        self.assertIn('entry[@"supersample"]=first[@"supersample"] ?: @NO', group)
        self.assertIn('source[@"supersample"]=_combinedEntry[@"supersample"] ?: @NO', source)
        self.assertIn('supersample ? ELMVAvailableMemory() : UINT64_MAX', source)
        self.assertIn('facts[@"renderWidth"]=@(plan.width)', source)
        self.assertIn('facts[@"renderHeight"]=@(plan.height)', source)
        bindings = (ROOT / 'native/SIFASMVExportBindings.mm').read_text()
        self.assertIn('physicalMemory,requested.availableBytes', bindings)

    def test_repeat_completed_keeps_original_receipt(self):
        source = (ROOT / 'native/SIFASMVExportSession.mm').read_text()
        candidates = source.split('- (NSArray<NSDictionary *> *)repeatCandidates:(NSSet<NSString *> *)selected {', 1)[1].split('\n}', 1)[0]
        self.assertIn('source[@"combined_sources"] || (!waiting && ![source[@"phase"] isEqual:@"completed"])', candidates)
        self.assertIn('SIFASMVBindingsQueueSelectionDefect', candidates)
        self.assertIn('NSJSONWritingSortedKeys', candidates)
        self.assertIn('elichika::mvRepeatIndices(jobs,selected ? &ids : nullptr)', candidates)
        key = candidates.split('NSArray *settings=@[', 1)[1].split('];', 1)[0]
        for field in ('selection', 'fov', 'width', 'height', 'fps', 'codec', 'bitrate', 'supersample'):
            self.assertIn(f'source[@"{field}"]', key)
        self.assertNotRegex(key, r'saved_|auto_save|save_error|detail|output|combined_sources|title')
        method = source.split('- (void)repeatCompleted:(NSSet<NSString *> *)selected {', 1)[1].split('\n}', 1)[0]
        self.assertIn('_run || _queueActive || _queueRegistration || _queueError', method)
        self.assertIn('[self repeatCandidates:selected]', method)
        self.assertLess(method.index('sources.count!=selected.count'), method.index('[_queue mutableCopy]'))
        self.assertEqual(method.count('[self writeQueue:'), 1)
        self.assertIn('[entries addObject:entry];\n    }\n    if ([self writeQueue:entries])', method)
        self.assertIn('repeatCompleted:[self.repeatSelection copy]', source)
        self.assertIn('repeatCompleted:[NSSet setWithObject:sender.accessibilityIdentifier]', source)
        inputs = method.split('NSDictionary *entry=@{', 1)[1].split('};', 1)[0]
        self.assertIn('@"id":NSUUID.UUID.UUIDString', inputs)
        self.assertIn('@"phase":@"waiting"', inputs)
        for key in ('selection', 'fov', 'title', 'width', 'height', 'fps', 'codec', 'bitrate', 'supersample'):
            self.assertIn(f'@"{key}":source[@"{key}"]', inputs)
        self.assertNotRegex(inputs, r'saved_|auto_save|save_error|detail|output|combined_sources')

    def test_bindings_use_both(self):
        source = (ROOT / 'native/SIFASMVExportBindings.mm').read_text()
        for call in ('frameCameras::begin();', 'appPause::hold();', 'appPause::restore();', 'frameCameras::ready()',
                     'frameCameras::rendered(camera);', 'frameCameras::renderOverlay()', 'frameCameras::window('):
            self.assertEqual(source.count(call), 1, call)

    @unittest.skipUnless(os.getenv('SIFAS_MV_SOURCE_IPA'), 'protected exact source IPA not supplied')
    def test_pins_come_from_the_metadata(self):
        with zipfile.ZipFile(os.environ['SIFAS_MV_SOURCE_IPA']) as archive:
            image = archive.read('Payload/global.app/global')
            registry = Registry(image, archive.read('Payload/global.app/Data/Managed/Metadata/global-metadata.dat'))
        self.check_metadata(registry, 'SIFASMVRegionPins.h')

    @unittest.skipUnless(os.getenv('SIFAS_MV_SOURCE_IPA_JP'), 'exact JP source IPA not supplied')
    def test_japanese_pins_come_from_the_metadata(self):
        # Use the same registration discovery as the renderer. The Japanese
        # method table is at a different address from the Global one.
        reader = ROOT / 'build/region_image.py'
        if not reader.exists():
            reader = ROOT.parent / 'sifas-client/ios/build/region_image.py'
        if not reader.exists():
            self.skipTest('standalone region reader is absent')
        import importlib.util
        spec = importlib.util.spec_from_file_location('region_image', reader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        image, _ = module.from_ipa(os.environ['SIFAS_MV_SOURCE_IPA_JP'])

        class JapaneseRegistry(Registry):
            METHOD_POINTERS = image.method_pointers[1]
            REGISTRATION = image.metadata_registration
            CODE_REGISTRATION = image.code_registration

        self.check_metadata(JapaneseRegistry(image.data, image.metadata), 'SIFASMVRegionPinsJP.h')

    def check_metadata(self, registry, header):
        cameras = (ROOT / 'native/SIFASMVFrameCameras.hpp').read_text()
        pause = (ROOT / 'native/SIFASMVAppPause.hpp').read_text()
        pins = (ROOT / 'native' / header).read_text()

        def address(symbol):
            values = re.findall(r'constexpr uintptr_t ' + re.escape(symbol) + r'=(0x[0-9a-fA-F]+);', pins)
            self.assertEqual(len(values), 1, symbol)
            return int(values[0], 16)

        method = registry.resolve_method('UnityEngine.Behaviour', 'get_isActiveAndEnabled', False, 'System.Boolean', [])
        self.assertIn('activeAddress=kBehaviourActive;', cameras)
        self.assertEqual(address('kBehaviourActive'), int(method['va'], 16))
        self.assertIn('activeCode[]={SIFAS_BEHAVIOUR_ACTIVE_CODE};', cameras)
        code = re.search(r'^#define SIFAS_BEHAVIOUR_ACTIVE_CODE (.+)$', pins, re.M)[1]
        self.assertEqual(bytes(int(word, 16) for word in re.findall(r'0x\w+', code)).hex(), method['first32hex'])

        def offset(owner, name):
            return registry.resolve_field(owner, name)['offset']
        self.assertEqual(int(re.search(r'splitMainOffset=(\d+)', cameras)[1]),
                         offset('LLAS.Scene.Live.Components.LiveSplitScreenEffect', 'mainCamera'))
        numbers = re.search(r'coreOffset=(\d+),managerOffset=(\d+),stateOffset=(\d+)', pause)
        self.assertEqual([int(n) for n in numbers.groups()],
                         [offset('LLAS.Scene.EntryPoint.LiveMvScene', 'mvCoreScene'),
                          offset('LLAS.Scene.Live.Mv.LiveMvCoreScene', 'liveMvManager'),
                          offset('LLAS.Scene.Live.Mv.LiveMvManager', 'state')])
        classes = re.findall(r'\{"(LLAS[\w.]+)",(kType\w+),false\}', pause)
        self.assertEqual(len(classes), 2)
        for name, symbol in classes:
            self.assertEqual(address(symbol), int(registry.class_row(registry.by_name[name])['raw_type_va'], 16), name)


if __name__ == '__main__':
    unittest.main()
