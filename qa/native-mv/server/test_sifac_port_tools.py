"""Tests of sifac_port_tools: port_song runs only on this checkout, its gitlinked ModTools and the pinned noesis tools.

Temp git repositories stand in for the three trees (an Elichika checkout whose HEAD records a modtools gitlink, a
ModTools repository, a noesis repository with tools/). Needs git.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import sifac_port_tools as tools  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "init.defaultBranch=main"]


def git(path, *args):
    return subprocess.run([*GIT, "-C", str(path), *args], check=True, stdout=subprocess.PIPE, text=True,
                          env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"}).stdout.strip()


def repo(path, files):
    path.mkdir(parents=True)
    git(path, "init", "-q")
    for name, text in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "c")
    return git(path, "rev-parse", "HEAD")


@unittest.skipUnless(shutil.which("git"), "needs git")
class ToolPins(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.modtools = base / "modtools"
        self.pin = repo(self.modtools, {"webtools/x.py": "a"})
        self.noesis = base / "noesis"
        self.noesis_pin = repo(self.noesis, {"tools/data/sifas_core_skeleton.json": "{}"})
        self.checkout = base / "elichika"
        repo(self.checkout, {"qa/native-mv/server/nodescale_safe.py": ""})
        git(self.checkout, "update-index", "--add", "--cacheinfo", f"160000,{self.pin},modtools")
        git(self.checkout, "commit", "-q", "-m", "gitlink")
        (self.checkout / "modtools").mkdir()  # an uninitialised submodule, as in a fresh worktree
        self.host = {"modtools": str(self.modtools), "noesisTools": str(self.noesis / "tools")}

    def tearDown(self):
        self.temp.cleanup()

    def resolve(self, host=None):
        return tools.resolve(self.host if host is None else host, checkout=self.checkout, noesis_pin=self.noesis_pin)

    def test_pinned_trees_resolve(self):
        found = self.resolve()
        self.assertEqual(found["modtools"], str(self.modtools.resolve()))
        self.assertEqual(found["noesisTools"], str((self.noesis / "tools").resolve()))
        self.assertEqual(found["elichika"], str(self.checkout.resolve()))
        self.assertEqual(found["elichikaServer"], str(self.checkout.resolve() / "qa/native-mv/server"))
        self.assertEqual(found["coreSkeleton"], str((self.noesis / "tools/data/sifas_core_skeleton.json").resolve()))
        self.assertEqual(found["pins"]["modtools"], self.pin)
        self.assertEqual(found["pins"]["noesis"], self.noesis_pin)
        self.assertFalse(found["pins"]["elichikaModified"])
        self.assertEqual(tools.modtools_pin(self.checkout), self.pin)

    def test_modtools_off_the_gitlink_is_refused(self):
        (self.modtools / "webtools/x.py").write_text("b")
        with self.assertRaisesRegex(tools.ToolPinError, "modified tracked files"):
            self.resolve()
        git(self.modtools, "commit", "-q", "-am", "newer")
        with self.assertRaisesRegex(tools.ToolPinError, "not the gitlink"):
            self.resolve()

    def test_noesis_off_the_pin_is_refused(self):
        (self.noesis / "tools/data/sifas_core_skeleton.json").write_text("[]")
        with self.assertRaisesRegex(tools.ToolPinError, "noesis checkout .* modified tracked files"):
            self.resolve()
        git(self.noesis, "commit", "-q", "-am", "newer")
        with self.assertRaisesRegex(tools.ToolPinError, "not the pin"):
            self.resolve()
        with self.assertRaisesRegex(tools.ToolPinError, "not the tools/ directory"):
            self.resolve({**self.host, "noesisTools": str(self.noesis / "tools/data")})
        with self.assertRaisesRegex(tools.ToolPinError, "need noesisTools"):
            self.resolve({"modtools": str(self.modtools)})

    def test_another_elichika_tree_is_refused(self):
        with self.assertRaisesRegex(tools.ToolPinError, "names the Elichika tree"):
            self.resolve({**self.host, "elichika": str(self.noesis)})
        with self.assertRaisesRegex(tools.ToolPinError, "names the Elichika tree"):
            self.resolve({**self.host, "elichikaServer": str(self.checkout)})
        self.resolve({**self.host, "elichika": str(self.checkout)})  # its own checkout may be named

    def test_a_tree_must_be_a_checkout_top(self):
        with self.assertRaisesRegex(tools.ToolPinError, "not the top of a git checkout"):
            self.resolve({**self.host, "modtools": str(self.modtools / "webtools")})

    def test_the_modtools_submodule_is_the_default(self):
        with self.assertRaisesRegex(tools.ToolPinError, "not the top of a git checkout|not a directory"):
            self.resolve({"noesisTools": self.host["noesisTools"]})  # no checkout/modtools work tree here

    def test_a_checkout_without_a_gitlink_is_refused(self):
        bare = Path(self.temp.name) / "bare"
        repo(bare, {"a": "b"})
        with self.assertRaisesRegex(tools.ToolPinError, "records no modtools gitlink"):
            tools.resolve(self.host, checkout=bare, noesis_pin=self.noesis_pin)


@unittest.skipUnless(shutil.which("git") and (tools.CHECKOUT / ".git").exists(), "needs a git checkout of Elichika")
class ThisCheckout(unittest.TestCase):
    def test_the_gitlink_is_read_from_head(self):
        self.assertRegex(tools.modtools_pin(), r"\A[0-9a-f]{40}\Z")
        self.assertEqual(tools.CHECKOUT, HERE.parents[2])
        self.assertRegex(tools.NOESIS_TOOLS_PIN, r"\A[0-9a-f]{40}\Z")


if __name__ == "__main__":
    unittest.main()
