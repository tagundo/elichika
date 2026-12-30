"""Static public-storage wiring contract; real paths are checked by SimulatorProbe."""
from pathlib import Path
import re
import unittest


class StorageContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = (Path(__file__).resolve().parents[1] / "ElichikaHost.mm").read_text()

    def test_provider_failures_are_distinct_from_cancellation(self):
        source = self.source
        offer = source[source.index('- (void)offerDownload:'):source.index('- (void)download:(WKDownload *)')]
        self.assertIn('error.code==2 && [error.domain isEqual:@"ElichikaDocument"]', offer)
        picker = source[source.index('@implementation ELDocumentTransaction'):]
        self.assertNotIn('documentPickerWasCancelled:nil', picker)
        self.assertEqual(picker.count('if (_completed || _copying) return;'), 2)
        self.assertIn('paths.count!=i+1', picker)
        self.assertIn('error:&coordinationError byAccessor:', picker)
        self.assertIn('replaced=[NSFileManager.defaultManager replaceItemAtURL:', picker)
        self.assertIn('writeError ?: coordinationError', picker)
        self.assertIn('return replaced && !failure;', picker)

    def test_document_errors_use_existing_language_selection(self):
        messages = re.findall(r'errorWithDomain:@"ElichikaDocument" code:\d+ userInfo:@\{NSLocalizedDescriptionKey:([^}]+)', self.source)
        self.assertGreaterEqual(len(messages), 13)
        for message in messages:
            self.assertTrue(message.startswith("ELButtonText("), message)
            self.assertEqual(len(re.findall(r'@"[^"]+"', message)), 4, message)

    def test_packs_and_imports_are_explicit_documents_configuration(self):
        self.assertRegex(self.source, r'NSString \*library=\[documentsRoot stringByAppendingPathComponent:@"Elichika"\]')
        for variable, component, key in (("packs", "packs", "packs_root"), ("imports", "imports", "imports_root")):
            self.assertRegex(self.source, rf'NSString \*{variable}=\[library stringByAppendingPathComponent:@"{component}"\]')
            self.assertRegex(self.source, rf'@"{key}"\s*:\s*{variable}\b')

    def test_server_data_stays_in_application_support(self):
        self.assertIn('URLsForDirectory:NSApplicationSupportDirectory', self.source)
        self.assertIn('[[support.path stringByAppendingPathComponent:@"Elichika"] stringByAppendingPathComponent:@"data"]', self.source)
        self.assertRegex(self.source, r'@"data_root"\s*:\s*root\b')

    def test_maintenance_probe_capability_is_simulator_compile_only(self):
        blocks = re.findall(r'#if ELICHIKA_SIMULATOR_PROBE\n(.*?)#endif', self.source, re.DOTALL)
        assignment = 'configuration[@"simulator_probe_only"]=@YES;'
        self.assertEqual(self.source.count(assignment), 1)
        self.assertTrue(any(assignment in block for block in blocks))

    def test_management_webview_uses_persistent_store_and_guarded_real_view_probe(self):
        self.assertIn('configuration.websiteDataStore=WKWebsiteDataStore.defaultDataStore;', self.source)
        self.assertNotIn('nonPersistentDataStore', self.source)
        blocks = re.findall(r'#if ELICHIKA_SIMULATOR_PROBE\n(.*?)#(?:else|endif)', self.source, re.DOTALL)
        self.assertTrue(any('void ElichikaHostProbeWebStorage(' in block and
                            '[ELPanel probeStorageService:@"admin" port:8772' in block and
                            '[ELPanel probeStorageService:@"tools" port:8770' in block for block in blocks))


if __name__ == "__main__":
    unittest.main()
