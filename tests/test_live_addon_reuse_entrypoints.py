"""Cover reuse dispatch through the two existing Live Addon entry points."""

import contextlib
import io
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from adminui.jobs import MANAGER
from adminui.tools import installers
import sukusta_paths


ROOT = Path(__file__).resolve().parent.parent


class LiveAddonReuseEntryPoints(unittest.TestCase):
    def test_admin_dispatches_selected_archive_and_base_without_legacy_staging(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "song.zip"
            with zipfile.ZipFile(source, "w") as archive:  # a real ZIP: a file that is none is refused before the server is stopped
                archive.writestr("a.txt", "selected archive")
            original = source.read_bytes()
            config = {"base_live_id": 12035}
            module = SimpleNamespace(read_reuse_config=Mock(return_value=config),
                                     install_reused_live=Mock(return_value={"liveId": 91000}))
            job = Mock()
            job.should_stop.return_value = False
            session = SimpleNamespace(restart_allowed=True)
            server = Mock(side_effect=lambda *args, **kwargs: contextlib.nullcontext(session))
            with patch.dict(sys.modules, {"live_addon_clone": module}), \
                 patch.object(MANAGER, "_runtime_root", str(root)), \
                 patch.object(installers, "_locate", return_value=str(source)), \
                 patch.object(installers, "installation_server", server), \
                 patch.object(installers, "_dirs", side_effect=AssertionError("legacy staging")):
                receipt = installers.run_live(job, {"addon": "song.zip", "base_live_id": " 12035 ", "backup": False})
            module.read_reuse_config.assert_called_once_with(str(source), base_live_id=12035)
            module.install_reused_live.assert_called_once_with(root, str(source), base_live_id=12035,
                                                               config=config, backup=False, log=job.log)
            server.assert_called_once_with(job.log, stop=True, restart=False)
            self.assertIn("installed 1/1", receipt)
            self.assertEqual(source.read_bytes(), original)

    def test_blank_admin_value_leaves_base_id_to_the_zip(self):
        config = {"base_live_id": 12035}
        module = SimpleNamespace(read_reuse_config=Mock(return_value=config),
                                 install_reused_live=Mock(return_value={"liveId": 91000}))
        job = Mock()
        job.should_stop.return_value = False
        with patch.dict(sys.modules, {"live_addon_clone": module}), \
             patch.object(installers, "_locate", return_value="/fixture/song.zip"), \
             patch.object(installers, "installation_server",
                          return_value=contextlib.nullcontext(SimpleNamespace(restart_allowed=True))), \
             patch.object(installers, "_dirs", side_effect=AssertionError("legacy staging")):
            installers.run_live(job, {"addon": "song.zip", "base_live_id": " "})
        module.read_reuse_config.assert_called_once_with("/fixture/song.zip", base_live_id=None)
        self.assertTrue(module.install_reused_live.call_args.kwargs["backup"])

    def test_cli_reuse_uses_confirmation_and_backup_without_extracting_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config.json").write_text("{}", encoding="utf-8")
            source = root / "song.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("modinstall.txt", "base_live_id = 12035\n")
            config = {"base_live_id": 12035}
            module = SimpleNamespace(read_reuse_config=Mock(return_value=config),
                                     install_reused_live=Mock(return_value={"liveId": 91000, "notes": [
                                         {"kind": "unread", "name": "picture", "A": "ios", "B": "android"}]}))
            output = io.StringIO()
            with patch.dict("os.environ", {"SIFAS_LANG": "en"}), contextlib.chdir(root), contextlib.redirect_stdout(output), \
                 patch.dict(sys.modules, {"live_addon_clone": module}), \
                 patch.object(sukusta_paths, "installer_dictionary_text", return_value=""), \
                 patch.object(sukusta_paths, "installer_scan_path", return_value=str(root)), \
                 patch.object(sukusta_paths, "termux_storage_missing", return_value=False), \
                 patch("os.system"), patch("builtins.input", side_effect=("1", "y", "n")) as response, \
                 patch.object(zipfile.ZipFile, "extractall", side_effect=AssertionError("legacy extraction")):
                with self.assertRaises(SystemExit) as complete:
                    runpy.run_path(str(ROOT / "live_addon_installer.py"), run_name="__main__")
            self.assertEqual(complete.exception.code, 0)
            self.assertEqual(response.call_args_list[-2].args[0], "do you want add this? (y/n): ")
            self.assertEqual(response.call_args_list[-1].args[0], "would you like backup database? (y/n): ")
            module.read_reuse_config.assert_called_once_with(str(source))
            module.install_reused_live.assert_called_once_with(str(root), str(source), config=config, backup=False)
            self.assertIn("Installed live ID: 91000\nThe jacket: Works only in the iOS game", output.getvalue())


if __name__ == "__main__":
    unittest.main()
