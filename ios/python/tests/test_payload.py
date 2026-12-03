import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from elichika_ios.payload import _available_memory_budget, ensure_config, install_tool_data


class PayloadOwnershipTests(unittest.TestCase):
    def test_process_memory_budget_is_sampled_and_never_overrides_a_lower_limit(self):
        native = SimpleNamespace(available_memory_bytes=lambda: 2 << 30)
        with patch.dict(sys.modules, {'_elichika_ios': native}):
            self.assertEqual(_available_memory_budget(None), 2 << 30)
            self.assertEqual(_available_memory_budget(1 << 30), 1 << 30)
            self.assertEqual(_available_memory_budget(3 << 30), 2 << 30)
            native.available_memory_bytes = lambda: 512 << 20
            self.assertEqual(_available_memory_budget(1 << 30), 512 << 20)

    def test_unavailable_or_invalid_memory_samples_preserve_the_conservative_policy(self):
        for native in (None, SimpleNamespace(),
                       *(SimpleNamespace(available_memory_bytes=lambda value=value: value)
                         for value in (None, 0, -1, True, 1 << 63))):
            with patch.dict(sys.modules, {'_elichika_ios': native}):
                self.assertIsNone(_available_memory_budget(None))
                self.assertIsNone(_available_memory_budget(True))
                self.assertEqual(_available_memory_budget(1 << 29), 1 << 29)

    def test_dictionary_upgrade_preserves_owner_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resources, data = root / "resources", root / "data"
            (resources / "tool-data").mkdir(parents=True)
            data.mkdir()
            incoming = resources / "tool-data/dictionary_live_en.txt"
            incoming.write_text("original\n")
            install_tool_data(resources, data)
            self.assertEqual((data / incoming.name).read_text(), "original\n")
            (data / incoming.name).write_text("owner edit\n")
            incoming.write_text("new official\n")
            install_tool_data(resources, data)
            self.assertEqual((data / incoming.name).read_text(), "owner edit\n")

    def test_existing_config_and_custom_cache_are_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            first, next_library = data / "first", data / "next"
            first.mkdir()
            next_library.mkdir()
            config = ensure_config(data, first, "en")
            self.assertEqual(config["cdn_cache_dir"], str(first.resolve() / "packs"))
            config["cdn_cache_dir"] = "/owner/custom/cache"
            config["tap_bond_gain"] = 123
            (data / "config.json").write_text(json.dumps(config))
            upgraded = ensure_config(data, next_library, "ja")
            self.assertEqual(upgraded["cdn_cache_dir"], "/owner/custom/cache")
            self.assertEqual(upgraded["tap_bond_gain"], 123)


if __name__ == "__main__":
    unittest.main()
