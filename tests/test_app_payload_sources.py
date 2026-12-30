"""The Mac and iPhone app payloads carry every shared root module and admin tool."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    # Both build folders have their own module named common.
    shared = sys.modules.pop("common", None)
    sys.path.insert(0, str(path.parent))
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(path.parent))
        sys.modules.pop("common", None)
        if shared is not None:
            sys.modules["common"] = shared


@unittest.skipUnless((ROOT / "modtools/webtools").is_dir(), "The modtools submodule is not checked out.")
class AppPayloadSourcesTest(unittest.TestCase):
    def setUp(self):
        self.target = Path(self.enterContext(tempfile.TemporaryDirectory())) / "app"

    def check(self, tools):
        for source in sorted(ROOT.glob("*.py")):
            if (tools / source.name).is_file():
                continue  # The tools repository keeps its own version of this script.
            self.assertEqual((self.target / source.name).read_bytes(), source.read_bytes(), source.name)
        for source in sorted((ROOT / "adminui").rglob("*")):
            if source.is_file() and "__pycache__" not in source.parts:
                self.assertEqual((self.target / source.relative_to(ROOT)).read_bytes(), source.read_bytes(), source)

    def test_mac(self):
        load("macos_build_app", ROOT / "macos/build/build_app.py").copy_python_sources(ROOT, self.target)
        self.check(ROOT / "modtools")

    def test_iphone(self):
        load("ios_provision", ROOT / "ios/runtime/provision.py").copy_app(
            ROOT, self.target, target="simulator", simulator_probe_only=True)
        self.check(self.target / "none")

    def test_the_tools_repository_never_replaces_a_sifac_module(self):
        names = {path.name for path in (ROOT / "modtools").glob("*.py")}
        self.assertEqual({path.name for path in ROOT.glob("sifac_*.py")} & names, set())


if __name__ == "__main__":
    unittest.main()
