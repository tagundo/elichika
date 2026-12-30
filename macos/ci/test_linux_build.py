"""The Linux cross-build: what it takes from a release, how it links, signs and archives (no download, no Mach-O run)."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

MACOS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(MACOS / "build"), str(MACOS / "build/linux")]
import audit_bundle
import build_app
import build_linux
import swift_app


def git(folder, *arguments):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "protocol.file.allow=always",
                           "-c", "commit.gpgsign=false", *arguments],
                          check=True, capture_output=True, text=True).stdout.strip()


class NativeInputs(unittest.TestCase):
    """Parts of the release are only taken while git shows the same inputs."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name) / "repo"
        for name in ("modtools", "assets"):
            self.make(self.repo / name, {"kept": "1"})
        for name in build_linux.NATIVE_TOOLS:
            (self.repo / "modtools" / name).mkdir(parents=True)
            (self.repo / "modtools" / name / "source.c").write_text("int a;\n")
        git(self.repo / "modtools", "add", "-A")
        git(self.repo / "modtools", "commit", "-qm", "tools")
        functions = "\n\n".join(f"def {name}():\n    return 1" for name in (*build_linux.NATIVE_FUNCTIONS, "build")) + "\n"
        self.make(self.repo, {**{name: name for name in build_linux.NATIVE_FILES}, "macos/build/build_app.py": functions})
        self.release = build_linux.source_identity(self.repo)

    def make(self, folder, files):
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text)
        git(folder.parent if not folder.exists() else folder, "init", "-q", str(folder))
        self.commit(folder)

    def commit(self, folder):
        git(folder, "add", "-A")
        git(folder, "commit", "-qm", "change")

    def edit(self, name, old, new):
        path = self.repo / name
        path.write_text(path.read_text().replace(old, new))

    def test_other_changes_keep_the_released_parts(self):
        self.edit("macos/build/build_app.py", "def build():\n    return 1", "def build():\n    return 2")
        (self.repo / "main.go").write_text("package main\n")
        self.commit(self.repo)
        self.assertEqual(len(build_linux.prove_native_inputs(self.repo, self.release)),
                         len(build_linux.NATIVE_FILES + build_linux.NATIVE_TOOLS + build_linux.NATIVE_FUNCTIONS))

    def test_a_changed_input_is_named_and_refused(self):
        self.edit("macos/build/build_app.py", "def build_hca():\n    return 1", "def build_hca():\n    return 2")
        self.edit("macos/build/dependencies.lock.json", "macos", "other")
        self.commit(self.repo)
        with self.assertRaisesRegex(RuntimeError, "must be rebuilt on a Mac: macos/build/build_app.py:build_hca, macos/build/dependencies.lock.json"):
            build_linux.prove_native_inputs(self.repo, self.release)

    def test_a_changed_decoder_in_modtools_is_refused(self):
        self.edit("modtools/" + build_linux.NATIVE_TOOLS[0] + "/source.c", "a", "b")
        self.commit(self.repo / "modtools")
        self.commit(self.repo)
        with self.assertRaisesRegex(RuntimeError, "modtools/webtools/core/resources/cri_hca"):
            build_linux.prove_native_inputs(self.repo, self.release)

    def test_the_asset_packages_must_be_checked_out(self):
        build_linux.check_packages(self.repo)
        package = self.repo / "assets/package/suit/one"
        self.make(package, {"suit.txt": "1"})
        self.commit(self.repo / "assets")
        build_linux.check_packages(self.repo)
        (package / ".git").rename(self.repo / "elsewhere")
        with self.assertRaisesRegex(RuntimeError, "assets/package/suit/one must be checked out"):
            build_linux.check_packages(self.repo)

    def test_the_server_must_name_its_commit(self):
        build_linux.check_clone(self.repo)
        git(self.repo, "worktree", "add", "-q", "--detach", str(self.repo.parent / "linked"))
        with self.assertRaisesRegex(RuntimeError, "ordinary clone"):
            build_linux.check_clone(self.repo.parent / "linked")
        server = self.repo.parent / "elichika"
        for commit, modified, named in (("a", "false", True), ("b", "false", False), ("a", "true", False)):
            server.write_bytes(f"build\tvcs.revision={commit * 40}\nbuild\tvcs.modified={modified}\n".encode())
            if named:
                build_linux.check_server(server, "a" * 40)
            else:
                with self.assertRaisesRegex(RuntimeError, "does not name this clean commit"):
                    build_linux.check_server(server, "a" * 40)

    def test_uncommitted_changes_and_a_wrong_release_record_are_refused(self):
        with self.assertRaisesRegex(RuntimeError, "another tree"):
            build_linux.prove_native_inputs(self.repo, {**self.release, "parent_tree": "0" * 40})
        with self.assertRaisesRegex(RuntimeError, "another modtools commit"):
            build_linux.prove_native_inputs(self.repo, {**self.release, "modtools_commit": "0" * 40})
        self.edit("macos/build/common.py", "macos", "other")
        with self.assertRaisesRegex(RuntimeError, "Commit the changes"):
            build_linux.prove_native_inputs(self.repo, self.release)


class SwiftLink(unittest.TestCase):
    LIBRARIES = """app:
\t/usr/lib/swift/libswiftCore.dylib (compatibility version 1.0.0, current version 0.0.0)
\t/System/Library/Frameworks/SwiftUI.framework/Versions/A/SwiftUI (compatibility version 1.0.0, current version 6.5.4)
\t/usr/lib/swift/libswiftLater.dylib (compatibility version 1.0.0, current version 1.0.0, weak)
"""
    IMPORTS = """
                 (undefined) external _$sSSN (from libswiftCore)
                 (undefined) weak external _$s7SwiftUI5laterV (from SwiftUI)
                 (undefined) weak external automatically hidden __swift_FORCE_LOAD_$_swiftLater (from libswiftLater)
"""
    MISSING = "ld64.lld: error: undefined symbol: {}\n>>> referenced by ElichikaMac.o\n"

    def toolchain(self, folder):
        for name, version in (("sdk", "15.5"), ("oldest", "13.1")):
            (folder / name / "usr/include/libxml").mkdir(parents=True)
            (folder / name / "SDKSettings.json").write_text(json.dumps({"Version": version}))
        for name in ("shims", "clang", "linux", "dispatch", "apinotes"):
            (folder / "swift/usr/lib/swift" / name).mkdir(parents=True)
        (folder / "swift/usr/lib/swift/apinotes/std.apinotes").write_text("Name: std\n")
        (folder / "os.apinotes").write_text("Name: os\n")
        return swift_app.Toolchain(folder / "swift", [folder / "os.apinotes"], folder / "sdk", folder / "oldest", folder / "llvm")

    def test_the_resources_have_no_linux_modules(self):
        with tempfile.TemporaryDirectory() as temporary:
            toolchain = self.toolchain(Path(temporary))
            folder = toolchain.resources(Path(temporary) / "cache")
            self.assertEqual({path.name for path in folder.iterdir()}, {"shims", "clang", "apinotes"})
            self.assertEqual({path.name for path in (folder / "apinotes").iterdir()}, {"std.apinotes", "os.apinotes"})
            self.assertEqual(os.readlink(Path(temporary) / "sdk/usr/include/libxml"), "libxml2/libxml")

    def check(self, missing=(), *, libraries=LIBRARIES, imports=IMPORTS, there=IMPORTS, errors=None):
        """check_oldest with the answers of the linker and of LLVM's tools for one program."""
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            toolchain, links = self.toolchain(folder), []
            for name in ("usr/lib/swift/libswiftCore.tbd", "System/Library/Frameworks/SwiftUI.framework/Versions/A/SwiftUI.tbd"):
                (folder / "oldest" / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / "oldest" / name).write_text("stub")

            def link(sdk, version, objects, output, *options):
                links.append((sdk, version, options))
                output.write_bytes(b"")
                text = errors if errors is not None else "".join(map(self.MISSING.format, missing)) if len(links) == 1 else ""
                return subprocess.CompletedProcess([], int(bool(text)), "", text)

            def tool(arguments, capture=False):
                if arguments[0].name == "llvm-otool":
                    return libraries
                return imports if arguments[-1].name == "app" else there

            with patch.object(toolchain, "link", side_effect=link), patch.object(swift_app, "run", side_effect=tool):
                result = toolchain.check_oldest(folder / "app", folder / "app.o", folder / "scratch")
            self.assertEqual([(sdk.name, version) for sdk, version, _ in links], [("oldest", "13.0")] * 2)
            self.assertEqual([option.name for option in links[0][2][:2]], ["libswiftCore.tbd", "SwiftUI.tbd"])
            return result

    def test_newer_symbols_and_libraries_must_be_weak(self):
        newer = ["_$s7SwiftUI5laterV", "__swift_FORCE_LOAD_$_swiftLater"]
        self.assertEqual(self.check(newer), newer)
        with self.assertRaisesRegex(RuntimeError, r"macOS 13\.1 has no _\$sSSN"):
            self.check(["_$sSSN"])
        with self.assertRaisesRegex(RuntimeError, r"macOS 13\.1 has no /usr/lib/swift/libswiftLater.dylib"):
            self.check(libraries=self.LIBRARIES.replace(", weak", ""))
        with self.assertRaisesRegex(RuntimeError, "Not a system library: @rpath/libswiftLater.dylib"):
            self.check(libraries=self.LIBRARIES.replace("/usr/lib/swift/libswiftLater", "@rpath/libswiftLater"))

    def test_a_symbol_must_stay_in_its_library(self):
        with self.assertRaisesRegex(RuntimeError, r"in another library: _\$sSSN"):
            self.check(there=self.IMPORTS.replace("(from libswiftCore)", "(from Foundation)"))

    def test_another_link_error_is_not_taken_for_a_missing_symbol(self):
        with self.assertRaisesRegex(RuntimeError, "library not found"):
            self.check(errors="ld64.lld: error: library not found for -lobjc\n")


class Archive(unittest.TestCase):
    def test_a_download_is_unpacked_without_its_top_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / "sdk-1/usr/lib").mkdir(parents=True)
            (folder / "sdk-1/usr/lib/a.tbd").write_text("a")
            (folder / "sdk-1/usr/lib/a.h").write_text("h")
            (folder / "sdk-1/usr/lib/b.tbd").symlink_to("a.tbd")
            os.link(folder / "sdk-1/usr/lib/a.tbd", folder / "sdk-1/usr/lib/c.tbd")
            with tarfile.open(folder / "sdk.tar.xz", "w:xz") as archive:
                archive.add(folder / "sdk-1", "sdk-1")
            made = build_linux.unpack(folder / "sdk.tar.xz", folder / "sdk", lambda name: name.endswith(".tbd"))
            self.assertEqual({path.relative_to(made).as_posix(): path.read_text() for path in made.rglob("*.*")},
                             {"usr/lib/a.tbd": "a", "usr/lib/b.tbd": "a", "usr/lib/c.tbd": "a"})
            self.assertTrue((made / "usr/lib/b.tbd").is_symlink())
            (made / "usr/lib/a.tbd").write_text("kept")
            build_linux.unpack(folder / "sdk.tar.xz", folder / "sdk")
            self.assertEqual((made / "usr/lib/a.tbd").read_text(), "kept")

    def test_modes_and_links_survive_the_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            app = Path(temporary) / "made/Elichika.app"
            (app / "Contents/MacOS").mkdir(parents=True)
            (app / "Contents/MacOS/Elichika").write_bytes(b"program")
            (app / "Contents/MacOS/Elichika").chmod(0o555)
            (app / "Contents/한글.txt").write_text("data")
            (app / "Contents/link").symlink_to("MacOS/Elichika")
            receipt = build_linux.archive_app(app, Path(temporary) / "app.zip")
            self.assertEqual(receipt["sha256"], build_linux.sha256(Path(temporary) / "app.zip"))
            copy = build_linux.extract_app(Path(temporary) / "app.zip", Path(temporary) / "copy")
            self.assertEqual((copy / "Contents/MacOS/Elichika").read_bytes(), b"program")
            self.assertEqual(stat.S_IMODE((copy / "Contents/MacOS/Elichika").stat().st_mode), 0o555)
            self.assertEqual(os.readlink(copy / "Contents/link"), "MacOS/Elichika")
            self.assertEqual((copy / "Contents/한글.txt").read_text(), "data")

    def test_an_escaping_member_is_refused(self):
        for name, link in (("Elichika.app/../x", None), ("other/x", None), ("Elichika.app/x", "../../outside"), ("Elichika.app/x", "/etc/passwd")):
            with self.subTest(name=name, link=link), tempfile.TemporaryDirectory() as temporary:
                archive = Path(temporary) / "app.zip"
                with zipfile.ZipFile(archive, "w") as output:
                    row = zipfile.ZipInfo(name)
                    row.create_system, row.external_attr = 3, ((stat.S_IFLNK if link else stat.S_IFREG) | 0o755) << 16
                    output.writestr(row, link or "data")
                with self.assertRaises(RuntimeError):
                    build_linux.extract_app(archive, Path(temporary) / "copy")


class OfficialBuilder(unittest.TestCase):
    def test_the_mac_build_keeps_its_own_steps_and_its_host_check(self):
        for name in ("check_host", "vendor_python", "build_astc", "build_hca", "build_texture65", "build_host",
                     "prune_external_runpaths", "sign_bundle", "build_notes"):
            self.assertTrue(callable(getattr(build_app, name)), name)
            self.assertTrue(callable(getattr(build_linux.LinuxSteps, name)), name)
        self.assertEqual(build_app.build_notes(), {})
        with patch.object(build_app.sys, "platform", "linux"), self.assertRaisesRegex(RuntimeError, "Apple Silicon macOS runner"):
            build_app.build(Path("/r"), Path("/s"), Path("/o"), Path("/c"), "2026.12.22.1")
        with patch.object(audit_bundle.sys, "platform", "linux"), self.assertRaisesRegex(RuntimeError, "must run on macOS"):
            audit_bundle.audit(Path("/none.app"), ["arm64"])

    def test_the_check_on_a_mac_covers_the_workflow(self):
        """Every test and check of the workflow's Mac job is in check_on_mac.sh too."""
        job = (MACOS.parent / ".github/workflows/macos.yml").read_text().split("publish-validated-apps:")[0]
        script = (MACOS / "build/linux/check_on_mac.sh").read_text()
        steps = set(re.findall(r"macos/ci/\w+\.py|swift test --package-path macos|-s [\w/]+ -p '?test_[\w*]+\.py'?|\btest_(?:large|texture)_\w+", job))
        self.assertGreater(len(steps), 9)
        self.assertEqual({step for step in steps if step not in script}, set())

    def test_every_download_is_pinned(self):
        lock = json.loads(build_linux.LOCK.read_text())
        rows = [value for value in lock.values() if isinstance(value, dict)] + lock["api_notes"]
        self.assertEqual(len(rows), 9)
        for row in rows:
            self.assertRegex(row["sha256"], r"\A[0-9a-f]{64}\Z")
            self.assertTrue(row["url"].startswith("https://") and row["bytes"] > 0)


if __name__ == "__main__":
    unittest.main()
