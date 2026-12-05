from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from entry_diagnostics import EntryObservation, hook_exception_receipt, http_receipt, native_catalog_receipt, native_error_receipt


class StandaloneEntryDiagnosticsTest(unittest.TestCase):
    def test_http_keeps_only_method_path_and_status_categories_after_play(self):
        with TemporaryDirectory() as directory:
            log = Path(directory) / "private-server.log"
            before = b'[GIN] timestamp | 500 | time | host | POST "/liveMv/start"\n'
            log.write_bytes(before + b'[GIN] timestamp | 200 | time | host | POST "/liveMv/start?credential=xxx"\n'
                            b'[GIN] timestamp | 206 | time | host | GET "/static/private-whole-file"\n'
                            b'[GIN] timestamp | 404 | time | host | GET "/static_map/private-asset"\n'
                            b'[GIN] timestamp | 503 | time | host | POST "/asset/getPackUrl"\n'
                            b'[GIN] timestamp | 500 | time | host | GET "/unrelated-path"\n')
            result = http_receipt(log, len(before))
        self.assertEqual(result, {"counts": {"mvStart": {"2xx": 1}, "assetWhole": {"partial": 1},
                                             "assetMapped": {"4xx": 1}, "packUrl": {"5xx": 1}}, "truncated": False})

    def test_native_log_keeps_only_allowlisted_error_types_and_sites(self):
        log = ("100.900 130 142 E Unity: UnityException Old failure\n"
               "101.100 130 142 E Unity: NullReferenceException private URL LLAS.Scene.Live.LiveAssetLoader\n"
               "101.200 130 142 E Unity: at LLAS.Scene.EntryPoint.LiveMvScene+<OnEnter>d__16.MoveNext\n"
               "101.300 130 142 I Unity: NullReferenceException benign reference\n")
        self.assertEqual(native_error_receipt(log, 101), {"types": {"NullReferenceException": 1},
                                                          "sites": {"assetLoad": 1, "liveEnter": 1},
                                                          "firstKeyNotFoundFrames": []})

    def test_first_owned_exception_retains_only_its_canonical_symbols(self):
        log = ("101.000 130 142 E Unity: KeyNotFoundException private URL\n"
               "  at LLAS.AssetLoader.PackageManager.GetPackageVersion (private-argument) in /private/path\n"
               "101.020 130 142 I Unity: LLAS.SceneManager.TransitionSceneCoroutine (other private argument)\n"
               "101.700 130 142 E AndroidRuntime: KeyNotFoundException unrelated second record\n"
               "  at DotUnder.AssetMasterData.Get (private-argument)\n")
        observed = native_error_receipt(log, 100)
        self.assertEqual(observed["firstKeyNotFoundFrames"], ["LLAS.AssetLoader.PackageManager.GetPackageVersion",
                                                              "LLAS.SceneManager.TransitionSceneCoroutine"])
        self.assertEqual(observed["types"], {"KeyNotFoundException": 2})

    def test_catalog_and_backup_stack_retain_only_the_safe_receipts(self):
        catalog = {"stageRowPresent": True, "musicPackagePresent": False, "timelinePackMatches": "secret",
                   "unreviewedRuntimePath": "/private"}
        self.assertEqual(native_catalog_receipt(catalog), {"stageRowPresent": True, "musicPackagePresent": False})
        stack = {"constructorHooks": 3, "constructorSeen": True, "nativeFrames": ["<StartLiveMv>d__25.MoveNext", "/private/path"],
                 "formattedFrames": ["LLAS.AssetLoader.PackageManager.GetMusicPackageDownloader", "https://private.invalid"]}
        self.assertEqual(hook_exception_receipt(stack), {"constructorHooks": 3, "constructorSeen": True,
            "nativeFrames": ["<StartLiveMv>d__25.MoveNext"],
            "formattedFrames": ["LLAS.AssetLoader.PackageManager.GetMusicPackageDownloader"]})

    def test_scene_and_flags_discard_unlisted_values(self):
        entry = EntryObservation()
        entry.observe("private-label", {"loadingBusy": True, "secret": "hidden"})
        entry.observe("LiveMv", {"loadingBusy": False, "assetStatePresent": True})
        receipt = entry.receipt()
        self.assertEqual(receipt["sceneSamples"], {"other": 1, "LiveMv": 1})
        self.assertEqual(receipt["last"], {"scene": "LiveMv", "loadingBusy": False, "assetStatePresent": True})
        self.assertTrue(receipt["ever"]["loadingBusy"])


if __name__ == "__main__":
    unittest.main()
