import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import archive_profile_download_bridge as bridge
from archive_profile_download import Cancelled, DownloadError


class Observer:
    def __init__(self):
        self.packets = []
    def onProgress(self, value):
        self.packets.append(json.loads(value))
    def isCancelled(self):
        return False


class BridgeTests(unittest.TestCase):
    def config(self):
        return json.dumps({"schema": 1, "status": "COMPLETE", "requested_total": 42830,
                           "catalog_url": "https://archive.org/download/elichika-test-index/catalog.json",
                           "catalog_sha256": "1" * 64, "target_manifest_sha256": "2" * 64})

    def test_unconfigured_source_refuses_before_download_and_complete_source_passes_pins(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root, "archive-hosted-catalog.json")
            config.write_text(json.dumps({"schema": 1, "status": "INCOMPLETE", "requested_total": 42830}))
            with patch.object(bridge, "download") as implementation:
                with self.assertRaisesRegex(DownloadError, "Choose CDN under Download missing"):
                    bridge.run_from_config(config, Path(root, "packs"), "gl", "ios", "all")
                implementation.assert_not_called()
                config.write_text(self.config())
                bridge.run_from_config(config, Path(root, "packs"), "gl", "ios", "ko",
                                       static_packs=Path(root, "static"), workers=3)
                args, kwargs = implementation.call_args
                self.assertEqual(args[0].catalog_sha256, "1" * 64)
                self.assertEqual(args[0].target_manifest_sha256, "2" * 64)
                self.assertEqual((kwargs["region"], kwargs["platform"], kwargs["language"]), ("gl", "ios", "ko"))
                self.assertEqual(kwargs["static_packs"], Path(root, "static"))
                self.assertEqual(kwargs["workers"], 3)

    def test_packaging_accepts_only_valid_complete_or_incomplete_configs(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root, "archive-hosted-catalog.json")
            complete = json.loads(self.config())
            pending = dict(complete, status="INCOMPLETE", catalog_url=None, catalog_sha256=None)
            config.write_text(json.dumps(pending))
            self.assertIsNone(bridge.load_source_config(config, allow_incomplete=True))
            with self.assertRaisesRegex(DownloadError, "Choose CDN"):
                bridge.load_source_config(config)
            config.write_text(json.dumps(complete))
            self.assertEqual(bridge.load_source_config(config, allow_incomplete=True).catalog_sha256, "1" * 64)
            for bad in (dict(pending, status="PARTIAL"), dict(pending, catalog_sha256="1" * 64),
                        dict(pending, catalog_url=complete["catalog_url"]), dict(pending, target_manifest_sha256=None),
                        dict(pending, requested_total=42830.0), dict(complete, catalog_url=None)):
                with self.subTest(bad=bad):
                    config.write_text(json.dumps(bad))
                    with self.assertRaises(DownloadError):
                        bridge.load_source_config(config, allow_incomplete=True)

    def test_destination_uses_configured_external_cache_and_managed_alias(self):
        with tempfile.TemporaryDirectory() as root:
            data, library = Path(root, "data"), Path(root, "external library")
            data.mkdir()
            config = data / "config.json"
            self.assertEqual(bridge.resolve_download_settings(data, library), (data / "static", 8))
            for mapping in ({}, {"cdn_cache_dir": ""}, {"cdn_cache_dir": None}):
                with self.subTest(mapping=mapping):
                    config.write_text(json.dumps(mapping))
                    self.assertEqual(bridge.resolve_download_settings(data, library), (data / "static", 8))
            for value, expected in [(str(library / "packs"), library / "packs"),
                                    (str(library / "custom-packs"), library / "custom-packs"),
                                    ("~/storage/downloads/sukusta/packs", library / "packs"),
                                    ("relative-packs", data / "relative-packs")]:
                config.write_text(json.dumps({"cdn_cache_dir": value}))
                self.assertEqual(bridge.resolve_download_settings(data, library), (expected, 8))
            for raw, expected in ((64, 32), (32, 32), (8, 8), (3, 3), (1, 1), (0, 1), (True, 8), (None, 8)):
                with self.subTest(connections=raw):
                    config.write_text(json.dumps({"archive_connections": raw}))
                    self.assertEqual(bridge.resolve_download_settings(data, library), (data / "static", expected))
            for raw, expected in [("{invalid", "invalid JSON at line 1, column 2"), ("[]", "must contain a JSON object"),
                                  (json.dumps({"cdn_cache_dir": []}), "must be a filesystem path string or null"),
                                  (json.dumps({"cdn_cache_dir": True}), "must be a filesystem path string or null")]:
                with self.subTest(raw=raw):
                    config.write_text(raw)
                    with self.assertRaisesRegex(DownloadError, expected):
                        bridge.resolve_download_settings(data, library)
            config.write_bytes(b"\xff")
            with self.assertRaisesRegex(DownloadError, "not valid UTF-8"):
                bridge.resolve_download_settings(data, library)

    def test_android_bridge_keeps_guard_and_reports_done_cancel_specific_error(self):
        from database_maintenance import guard, BusyError
        import threading
        with tempfile.TemporaryDirectory() as root:
            data, library = Path(root, "data"), Path(root, "library")
            data.mkdir()
            (data / "config.json").write_text('{"archive_connections": 3}')
            observer = Observer()
            def implementation(source, packs, **callbacks):
                self.assertEqual(packs, data / "static")
                self.assertEqual(callbacks["static_packs"], data / "static")
                self.assertEqual(callbacks["workers"], 3)
                refused = []
                def other_writer():
                    try:
                        with guard(data):
                            refused.append(False)
                    except BusyError:
                        refused.append(True)
                thread = threading.Thread(target=other_writer)
                thread.start(); thread.join(1)
                self.assertEqual(refused, [True])
                callbacks["progress"]({"percent": 50, "completed_files": 1})
                return {"total_files": 2}
            with patch("costume_management.assert_safe_to_start") as startup, patch.object(bridge, "download", side_effect=implementation):
                result = json.loads(bridge.run_android(str(data), str(library), self.config(), "gl", "android", "all", observer))
                self.assertEqual(result["status"], "done")
                self.assertEqual(observer.packets, [{"percent": 50, "completed_files": 1}])
                startup.assert_called_once_with(str(data))
            for error, expected in [(Cancelled(), "cancelled"), (DownloadError("fixture: archive.org returned HTTP 404."), "error")]:
                with patch("costume_management.assert_safe_to_start"), patch.object(bridge, "download", side_effect=error):
                    result = json.loads(bridge.run_android(str(data), str(library), self.config(), "jp", "ios", "ja", observer))
                    self.assertEqual(result["status"], expected)
                    if expected == "error":
                        self.assertIn("HTTP 404", result["error"])

    def test_required_file_selection_uses_fixed_argv_and_drops_nonprotocol_output(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            binary = data / "fake server"
            binary.write_text('''#!/bin/sh
[ "$*" = "archive_required jp ios ja" ] && [ "$PWD" = "$HOME" ] || exit 8
printf '%s\n' 'private config detail' 'ELICHIKA_ARCHIVE_REQUIRED=["japanese","xyz123"]' 'additional message'
printf '%s\n' 'private config error' >&2
''')
            binary.chmod(0o700)
            self.assertEqual(bridge.required_from_server(binary, data, "jp", "ios", "ja", home=data), {"japanese", "xyz123"})
            binary.write_text("#!/bin/sh\nprintf '%s\\n' 'private config detail'\nexit 7\n")
            with self.assertRaisesRegex(DownloadError, "exit 7") as raised:
                bridge.required_from_server(binary, data, "jp", "ios", "ja")
            self.assertNotIn("private config", str(raised.exception))

    def test_required_file_selection_rejects_invalid_output_and_cancels_or_times_out(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            binary = data / "fake-server"
            for records in ("ELICHIKA_ARCHIVE_REQUIRED=[1]", "ELICHIKA_ARCHIVE_REQUIRED={}",
                            "ELICHIKA_ARCHIVE_REQUIRED=[]\nELICHIKA_ARCHIVE_REQUIRED=[]"):
                binary.write_text("#!/bin/sh\ncat <<'END'\n" + records + "\nEND\n")
                binary.chmod(0o700)
                with self.subTest(records=records), self.assertRaises(DownloadError):
                    bridge.required_from_server(binary, data, "gl", "android", "en")
            with patch.object(bridge, "MAX_REQUIRED_OUTPUT", 8), self.assertRaisesRegex(DownloadError, "size limit"):
                bridge.required_from_server(binary, data, "gl", "android", "en")
            binary.write_text("#!/bin/sh\nexec sleep 10\n")
            with self.assertRaises(Cancelled):
                bridge.required_from_server(binary, data, "gl", "android", "en", cancelled=lambda: True)
            with patch.object(bridge, "REQUIRED_TIMEOUT", .01), self.assertRaisesRegex(DownloadError, "timed out"):
                bridge.required_from_server(binary, data, "gl", "android", "en")

    def test_required_file_selection_prefers_the_optional_compact_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            binary = data / "fake-server"
            plan = dict(names=["existing"], compact=[dict(name="gl-preview", metapack="original", offset=6,
                                                         size=20, metapack_size=60, sha256="1" * 64)])
            command = "#!/bin/sh\ncat <<'END'\nELICHIKA_ARCHIVE_REQUIRED=%s\nELICHIKA_ARCHIVE_COMPACT_REQUIRED=" + json.dumps(plan) + "\nEND\n"
            binary.write_text(command % '["existing","original"]')
            binary.chmod(0o700)
            result = bridge.required_from_server(binary, data, "gl", "ios", "ko")
            self.assertEqual(result.names, {"existing"})
            self.assertEqual((result.compact[0].name, result.compact[0].offset), ("gl-preview", 6))
            binary.write_text(command % '["existing","wrong"]')
            with self.assertRaisesRegex(DownloadError, "lists disagree"):
                bridge.required_from_server(binary, data, "gl", "ios", "ko")

    def test_android_only_requests_filtered_plan_when_executable_is_present(self):
        with tempfile.TemporaryDirectory() as directory:
            data, library = Path(directory, "data"), Path(directory, "library")
            data.mkdir()
            with (patch("costume_management.assert_safe_to_start"),
                  patch.object(bridge, "required_from_server", return_value={"english"}) as required,
                  patch.object(bridge, "download", return_value={}) as download):
                bridge.run_android(str(data), str(library), self.config(), "gl", "android", "en", Observer())
                required.assert_not_called()
                self.assertIsNone(download.call_args.kwargs["required_names"])
                bridge.run_android(str(data), str(library), self.config(), "gl", "android", "en", Observer(), "server")
                required.assert_called_once_with("server", str(data), "gl", "android", "en",
                                                 cancelled=download.call_args.kwargs["cancelled"], home=str(data))
                self.assertEqual(download.call_args.kwargs["required_names"], {"english"})


if __name__ == "__main__":
    unittest.main()
