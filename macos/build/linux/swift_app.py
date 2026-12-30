"""Compile and link the Swift app for Apple Silicon with a swift.org Linux toolchain, a macOS SDK and lld."""
import json
from pathlib import Path
import re
import shutil
import subprocess

from common import require, run, sha256

TARGET, MINIMUM = "arm64-apple-macosx13.0", "13.0"
MODULE = "ElichikaMac"
# The compiler, its own libraries and its headers; the rest of the archive is for Linux programs.
TOOLCHAIN_PARTS = ("usr/bin/swift-frontend", "usr/bin/swiftc", "usr/bin/swift-driver", "usr/bin/clang", "usr/bin/clang-17",
                   "usr/lib/clang", "usr/lib/swift")
# Apple's linker records the framework that owns a symbol, lld the first one that passes it on: name the owners first.
OWNERS = [word for name in ("CoreFoundation", "CFNetwork", "CoreGraphics", "Foundation") for word in ("-framework", name)]
# SwiftUICore is new in macOS 15 and only for Apple's own clients: its symbols are recorded as SwiftUI's, as Xcode does.
UMBRELLA = ("--ignore-auto-link-option=SwiftUICore", "-no_implicit_dylibs")


class Toolchain:
    def __init__(self, swift, api_notes, sdk, oldest_sdk, llvm):
        self.swift, self.sdk, self.oldest, self.llvm = Path(swift), Path(sdk), Path(oldest_sdk), Path(llvm)
        self.api_notes = [Path(path) for path in api_notes]
        # The SDK archive holds copies where Apple has links; two copies define this module twice.
        doubled = self.sdk / "usr/include/libxml"
        if doubled.is_dir() and not doubled.is_symlink():
            shutil.rmtree(doubled)
            doubled.symlink_to("libxml2/libxml")
        self.version = json.loads((self.sdk / "SDKSettings.json").read_text())["Version"]
        # The archive named 13.0 holds the SDK of 13.1, the nearest one to be had.
        self.oldest_version = json.loads((self.oldest / "SDKSettings.json").read_text())["Version"]
        require(self.oldest_version in ("13.0", "13.1"), "The symbol check needs the SDK of the oldest supported macOS")

    def resources(self, cache):
        """The compiler resources of a Mac toolchain: no Linux modules, and Apple's two API notes."""
        folder, source = cache / "swift-resources", self.swift / "usr/lib/swift"
        shutil.rmtree(folder, ignore_errors=True)
        (folder / "apinotes").mkdir(parents=True)
        for name in ("shims", "clang"):
            (folder / name).symlink_to((source / name).resolve())
        for path in [*(source / "apinotes").glob("*.apinotes"), *self.api_notes]:
            shutil.copy2(path, folder / "apinotes" / path.name)
        return folder

    def link(self, sdk, version, objects, output, *options):
        """The link of a release `swift build`, without the libraries that only serve systems before macOS 13."""
        return subprocess.run([str(value) for value in (
            self.llvm / "ld64.lld", "-arch", "arm64", "-platform_version", "macos", MINIMUM, version, "-syslibroot", sdk,
            "-L", "/usr/lib/swift", "-lSystem", "-lobjc", *OWNERS, *UMBRELLA, "-rpath", "@loader_path", "-dead_strip",
            *options, objects, "-o", output)], capture_output=True, text=True)

    def libraries(self, binary):
        """What a program loads: {install name: weak}."""
        rows = run([self.llvm / "llvm-otool", "-L", binary], capture=True).splitlines()[1:]
        return {row.split(" (")[0].strip(): row.rstrip().endswith(", weak)") for row in rows}

    def imports(self, binary):
        """Where a program looks for each symbol: {name: (library, weak)}."""
        rows = run([self.llvm / "llvm-nm", "-m", "-u", binary], capture=True).splitlines()
        found = {}
        for row in filter(str.strip, rows):
            match = re.fullmatch(r"\s*\(undefined\) (.*?)external (?:automatically hidden )?(\S+)(?: \((?:from )?(.+)\))?", row)
            require(match, f"Unexpected symbol row: {row}")
            found[match[2]] = (match[3], "weak" in match[1])
        return found

    def check_oldest(self, binary, objects, scratch):
        """Everything the program loads and imports must be in the oldest SDK, at the same place, or be weak.

        Returns the weak symbols the oldest system does not have."""
        stubs = []
        for name, weak in self.libraries(binary).items():
            require(name.startswith(("/System/Library/Frameworks/", "/usr/lib/")), f"Not a system library: {name}")
            stub = self.oldest / name.lstrip("/").removesuffix(".dylib")
            stub = stub.with_name(stub.name + ".tbd")
            require(stub.is_file() or weak, f"macOS {self.oldest_version} has no {name}")
            stubs += [stub] if stub.is_file() else []
        wanted = self.imports(binary)
        result = self.link(self.oldest, MINIMUM, objects, scratch, *stubs, "--error-limit=0")
        missing = set(re.findall(r"undefined symbol: (\S+)", result.stderr))
        strong = sorted(name for name in missing if not wanted.get(name, ("", False))[1])
        require(not strong, f"macOS {self.oldest_version} has no " + ", ".join(strong[:10]))
        result = self.link(self.oldest, MINIMUM, objects, scratch, *stubs, *(word for name in sorted(missing) for word in ("-U", name)))
        require(result.returncode == 0, f"The check against the SDK of macOS {self.oldest_version} failed:\n" + result.stderr[-4000:])
        there = self.imports(scratch)
        scratch.unlink()
        moved = sorted(name for name, (library, _) in wanted.items() if name not in missing and there.get(name, ("",))[0] != library)
        require(not moved, f"macOS {self.oldest_version} has these in another library: " + ", ".join(moved[:10]))
        return sorted(missing)

    def build(self, app, output, cache):
        cache.mkdir(parents=True, exist_ok=True)
        sources = sorted(Path(app).glob("*.swift"))
        require(sources, "The app sources are missing")
        objects = cache / "ElichikaMac.o"
        run([self.swift / "usr/bin/swiftc", "-target", TARGET, "-sdk", self.sdk, "-resource-dir", self.resources(cache),
             "-module-cache-path", cache / "swift-modules", "-swift-version", "5", "-module-name", MODULE, "-DSWIFT_PACKAGE",
             "-O", "-whole-module-optimization", "-runtime-compatibility-version", "none", "-parse-as-library",
             "-c", *sources, "-o", objects])
        result = self.link(self.sdk, self.version, objects, output)
        require(result.returncode == 0, "The Swift app does not link:\n" + result.stderr[-4000:])
        output.chmod(0o755)
        newer = self.check_oldest(output, objects, cache / "oldest-link")
        return {"target": TARGET, "sdk": self.version, "swift": run([self.swift / "usr/bin/swiftc", "--version"], capture=True).splitlines()[0],
                "linker": run([self.llvm / "ld64.lld", "--version"], capture=True).strip(),
                "sources": {path.name: sha256(path) for path in sources}, "libraries": self.libraries(output), "imported_symbols": len(self.imports(output)),
                "checked_against_sdk": self.oldest_version, "weak_and_newer": newer}
