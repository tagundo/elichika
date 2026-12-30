#!/usr/bin/env python3
"""Cross-build Elichika.app on Linux x86-64 with the official packaging code.

The Go server, the Swift app, the Python sources, the tools and the server data come from the checkout.
The private Python and the native helpers, which only Xcode can build, are taken from the released app,
after git has shown that nothing they are built from has changed since that release.

Nothing is run on a Mac here. The report says so, and the finished app still needs the checks listed in
README.md.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import sys
import tarfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "ci"), str(HERE)]

import audit_bundle
import build_app
from common import copy_tree, is_macho, require, run, sha256, source_identity, verified_download, write_json
import native_macho
import swift_app

LOCK = HERE / "toolchain.lock.json"
RUNTIME = "Contents/Resources/runtime/arm64"
# Everything the parts taken from the release are built from, as git objects of this repository and of modtools.
NATIVE_FILES = ("macos/build/dependencies.lock.json", "macos/build/requirements-macos.txt", "macos/build/common.py",
                "macos/build/native_macho.py", "android/ci/patch_unitypy.py")
NATIVE_TOOLS = ("webtools/core/resources/cri_hca", "webtools/core/resources/texture65_decoder")
NATIVE_FUNCTIONS = ("vendor_python", "build_astc", "build_hca", "build_texture65")


def git(repo, *arguments):
    return run(["git", "-C", repo, *arguments], capture=True)


def native_inputs(repo, commit, modtools_commit):
    """What the native parts of the app are built from at one commit."""
    found = {name: git(repo, "rev-parse", f"{commit}:{name}").strip() for name in NATIVE_FILES}
    found.update({"modtools/" + name: git(Path(repo) / "modtools", "rev-parse", f"{modtools_commit}:{name}").strip()
                  for name in NATIVE_TOOLS})
    source = git(repo, "show", f"{commit}:macos/build/build_app.py")
    functions = {node.name: ast.get_source_segment(source, node) for node in ast.parse(source).body
                 if isinstance(node, ast.FunctionDef)}
    for name in NATIVE_FUNCTIONS:
        require(name in functions, f"macos/build/build_app.py has no {name} at {commit}")
        found["macos/build/build_app.py:" + name] = hashlib.sha256(functions[name].encode()).hexdigest()
    return found


def prove_native_inputs(repo, release_source):
    """The release's native parts equal what a build of this commit would make from the same pinned inputs."""
    head = source_identity(repo)
    for folder in (Path(repo), Path(repo) / "modtools", Path(repo) / "assets"):
        require(not git(folder, "status", "--porcelain", "--untracked-files=no").strip(),
                f"Commit the changes in {folder} first: the app records the commit it is built from")
    require(git(repo, "rev-parse", release_source["parent_commit"] + "^{tree}").strip() == release_source["parent_tree"],
            "The release's source commit has another tree")
    require(git(repo, "rev-parse", release_source["parent_commit"] + ":modtools").strip() == release_source["modtools_commit"],
            "The release's source commit has another modtools commit")
    before = native_inputs(repo, release_source["parent_commit"], release_source["modtools_commit"])
    now = native_inputs(repo, head["parent_commit"], head["modtools_commit"])
    changed = sorted(name for name in now if now[name] != before[name])
    require(not changed, "Changed since the release, so these parts must be rebuilt on a Mac: " + ", ".join(changed))
    return now


def extract_app(archive, folder):
    """Unpack the released app with its modes and relative links."""
    folder.mkdir(parents=True)
    with zipfile.ZipFile(archive) as source:
        for row in source.infolist():
            path = folder / row.filename
            require(row.filename.startswith("Elichika.app/") and ".." not in Path(row.filename).parts, "Unsafe app archive path")
            mode = row.external_attr >> 16
            if row.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            elif stat.S_ISLNK(mode):
                target = source.read(row).decode()
                require(not os.path.isabs(target) and (path.parent / target).resolve().is_relative_to(folder.resolve()),
                        "The released app has an escaping link")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to(target)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with source.open(row) as data, path.open("wb") as output:
                    shutil.copyfileobj(data, output, 1 << 20)
                path.chmod(stat.S_IMODE(mode))
    return folder / "Elichika.app"


def archive_app(app, output):
    """The archive of common.archive_app without ditto: modes and links are kept."""
    app, output = Path(app), Path(output)
    require(not output.exists(), f"Archive output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in [app, *sorted(app.rglob("*"))]:
            name = path.relative_to(app.parent).as_posix()
            info = zipfile.ZipInfo.from_file(path, name) if not path.is_symlink() else zipfile.ZipInfo(name)
            info.create_system = 3
            if path.is_symlink():
                info.external_attr = (stat.S_IFLNK | 0o755) << 16
                archive.writestr(info, os.readlink(path))
            elif path.is_dir():
                info.external_attr |= 0x10
                archive.writestr(info, b"")
            else:
                info.compress_type = zipfile.ZIP_DEFLATED
                with path.open("rb") as source, archive.open(info, "w") as target:
                    shutil.copyfileobj(source, target, 1 << 20)
    return {"name": output.name, "bytes": output.stat().st_size, "sha256": sha256(output)}


def verify_signature(app):
    """Check every code page, the sealed resources and the seal itself. Apple's codesign must still confirm it."""
    sys.path.insert(0, str(HERE.parents[2] / "ios/build/linux"))
    from verify_adhoc_pages import images, verify_image
    app = Path(app)
    contents = app / "Contents"
    main, seal = contents / "MacOS/Elichika", contents / "_CodeSignature/CodeResources"
    sealed = plistlib.loads(seal.read_bytes())
    present = {path.relative_to(contents).as_posix() for path in contents.rglob("*") if path.is_symlink() or path.is_file()}
    omitted = {"Info.plist", "PkgInfo", "MacOS/Elichika", "_CodeSignature/CodeResources"}
    require(set(sealed["files2"]) == present - omitted, "The seal does not list exactly the files of the app")
    for name, entry in sealed["files2"].items():
        path = contents / name
        if "symlink" in entry:
            require(path.is_symlink() and os.readlink(path) == entry["symlink"], f"Sealed link differs: {name}")
        else:
            require(not path.is_symlink() and path.is_file() and sha256(path) == entry["hash2"].hex(), f"Sealed file differs: {name}")
    checked = 0
    for path in app.rglob("*"):
        if is_macho(path):
            related = {1: (contents / "Info.plist").read_bytes(), 3: seal.read_bytes()} if path == main else {}
            for image in images(path.read_bytes()):
                require(verify_image(image, related, require_adhoc=True), f"Unsigned code: {path.relative_to(app)}")
            checked += 1
    return {"sealed_files": len(sealed["files2"]), "signed_images": checked, "apple_codesign": "NOT RUN"}


class Release:
    """The released app, and only as much of it as still equals what this commit would build."""

    def __init__(self, archive, pin, repo, work):
        require(Path(archive).stat().st_size == pin["bytes"] and sha256(archive) == pin["sha256"], "This is not the pinned release")
        self.pin, self.app = pin, work / "release/Elichika.app"
        if not self.app.exists():
            extract_app(archive, work / "release")
        provenance = json.loads((self.app / "Contents/Resources/bundle-provenance.json").read_text())
        require(provenance["source"] == pin["source"] and provenance["version"] == pin["version"],
                "The released app names another source commit")
        self.signature = verify_signature(self.app)
        self.inputs = prove_native_inputs(repo, pin["source"])
        self.runpaths = provenance["native_runpath_sanitization"]
        self.folder = self.app / RUNTIME
        self.dependencies = json.loads((self.folder / "dependency-inputs.json").read_text())

    def files(self):
        """Everything taken over, with the digests it has in the signed release."""
        paths = [self.folder / "texture65-build.json",
                 *(self.folder / "bin" / name for name in ("astcenc", "libelichika_hca.dylib", "texture65")),
                 *(path for path in sorted((self.folder / "python").rglob("*")) if path.is_file() and not path.is_symlink())]
        return {path.relative_to(self.app).as_posix(): sha256(path) for path in paths}


class LinuxSteps:
    """The steps of build_app that need macOS."""

    def __init__(self, release, swift, llvm, signer):
        self.release, self.swift, self.llvm, self.signer = release, swift, Path(llvm), Path(signer)
        self.host = None

    def check_host(self):
        require(sys.platform == "linux", "Use macos/build/build_app.py on a Mac")

    def vendor_python(self, spec, private, cache, repo):
        recorded = {name: self.release.dependencies[name] for name in ("python", "wheels", "pip_present", "UnityPyBoost")}
        require(recorded["python"] == spec["python"] and recorded["wheels"] == spec["wheels"], "The release has another Python")
        copy_tree(self.release.folder / "python", private / "python")
        return recorded

    def _helper(self, output):
        shutil.copy2(self.release.folder / "bin" / output.name, output)

    def build_astc(self, commit, output, cache):
        self._helper(output)

    def build_hca(self, repo, output):
        source = repo / "modtools/webtools/core/resources/cri_hca"
        recorded = self.release.dependencies["hca"]
        require(recorded["sources"] == {name: sha256(source / name) for name in recorded["sources"]}, "The HCA decoder source changed")
        self._helper(output)
        return recorded

    def build_texture65(self, repo, output):
        source = repo / "modtools/webtools/core/resources/texture65_decoder"
        recorded = self.release.dependencies["texture65"]
        sources = recorded["build"]["sources"]
        require(all(sha256(source / name) == digest for name, digest in sources["files"].items())
                and sha256(source / "texture65.cpp") == sources["wrapper_sha256"]
                and sha256(source / "build.py") == sources["build_helper_sha256"], "The format65 decoder source changed")
        self._helper(output)
        shutil.copy2(self.release.folder / "texture65-build.json", output.parent.parent / "texture65-build.json")
        return recorded

    def build_host(self, repo, contents, cache):
        self.host = self.swift.build(repo / "macos/App", contents / "MacOS/Elichika", cache)
        # Xcode's swift-stdlib-tool finds no library to embed either: the release has the same empty folder.
        embedded = self.release.app / "Contents/Frameworks"
        require(embedded.is_dir() and not any(embedded.iterdir()), "The release embeds Swift libraries; so must this build")
        (contents / "Frameworks").mkdir()

    def run_tool(self, arguments, **options):
        """Apple's Mach-O tools, answered by the LLVM ones."""
        names = {"/usr/bin/otool": "llvm-otool", "/usr/bin/lipo": "llvm-lipo", "/usr/bin/install_name_tool": "llvm-install-name-tool"}
        program, *rest = map(str, arguments)
        require(program in names, f"No Linux tool for {program}")
        return run([self.llvm / names[program], *rest], **options)

    def prune_external_runpaths(self, app):
        native_macho.run = self.run_tool
        changes = native_macho.prune_external_runpaths(app)
        require(not changes["changed_images"], "The release's native parts were already pruned, and the new ones need no pruning")
        return changes

    def sign_bundle(self, app):
        """Sign what is new and seal the app. Code taken from the release keeps Apple's own ad-hoc signature."""
        taken = self.release.files()
        for path in sorted(path for path in app.rglob("*") if is_macho(path)):
            path.chmod(path.stat().st_mode | 0o200)
            if path != app / "Contents/MacOS/Elichika" and path.relative_to(app).as_posix() not in taken:
                run([self.signer, "sign", "-C", "/dev/null", "--binary-identifier", path.name, path])
        run([self.signer, "sign", "-C", "/dev/null", "--exclude", "Contents/Resources/**", app])
        for name, digest in taken.items():
            require(sha256(app / name) == digest, f"Signing changed a file of the release: {name}")

    def build_notes(self):
        return {"build_host": "Linux cross-build, never run on a Mac",
                "cross_build": {
                    "swift_app": self.host, "signer": {"rcodesign_sha256": sha256(self.signer)},
                    "from_release": {"version": self.release.pin["version"], "archive_sha256": self.release.pin["sha256"],
                                     "source": self.release.pin["source"], "unchanged_inputs": self.release.inputs,
                                     "native_runpath_sanitization": self.release.runpaths, "files": self.release.files()},
                    "not_checked": ["Apple codesign", "launch on macOS", "the execution checks of macos/ci"]}}


def scratch_copy(repo, target):
    """Copy the checkout: preparing the server data rewrites its databases."""
    shutil.copytree(repo, target, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    for name in ("", "assets", "modtools"):
        (target / name / ".git").write_text("gitdir: " + git(repo / name, "rev-parse", "--absolute-git-dir"))


def check_clone(repo):
    """Go 1.22 sees no repository in a linked worktree; the server would not name its commit and another clone would give another file."""
    require((repo / ".git").is_dir(), "Build in an ordinary clone, not in a linked worktree")


def check_server(server, commit):
    """The packaged server says from which commit it was built."""
    raw = Path(server).read_bytes()
    require(f"vcs.revision={commit}\n".encode() in raw and b"vcs.modified=false\n" in raw, "The Go server does not name this clean commit")


def check_packages(repo):
    """The bundled mod packages are submodules of assets; without them the server data would silently lack them."""
    for row in git(repo / "assets", "ls-tree", "-r", "HEAD").splitlines():
        mode, _, commit, name = row.split(None, 3)
        if mode == "160000":
            folder = repo / "assets" / name
            present = (folder / ".git").exists() and git(folder, "rev-parse", "HEAD").strip()
            require(present == commit, f"assets/{name} must be checked out at {commit}: git submodule update --init --recursive")


def build_shared(repo, work, go):
    """The server data steps of .github/workflows/macos.yml, in a copy of the checkout."""
    check_packages(repo)
    source, server, python = work / "data-source", work / "server-data-builder", sys.executable
    run([go, "build", "-trimpath", "-o", server, "."], cwd=repo, env=dict(os.environ, CGO_ENABLED="0"))
    shutil.rmtree(source, ignore_errors=True)
    scratch_copy(repo, source)
    localization = "assets/tests/validate_localization.py"
    report = work / "deterministic-serverdata.json"
    report.unlink(missing_ok=True)
    for step in ((python, "assets/tests/validate_shooting_star.py"), (python, localization),
                 (server, "rebuild_assets"), (python, "tests/validate_runtime.py", "."), (python, localization, "--runtime", "."),
                 (python, "bin/fix_outfit_order.py"), (server, "rebuild_assets"), (python, "tests/validate_runtime.py", "."),
                 (python, "android/ci/build_deterministic_serverdata.py", "--runtime", ".", "--binary", server, "--build-only",
                  "--report", report),
                 (python, "tests/validate_runtime.py", "."), (python, localization, "--runtime", "."),
                 (python, "macos/build/build_payload.py", "--repo", ".", "--output", work / "shared")):
        run(step, cwd=source, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    shutil.rmtree(source)
    return work / "shared"


def unpack(archive, folder, wanted=lambda name: True):
    """Extract what is wanted of a pinned archive, without its top folder."""
    if folder.exists():
        return folder
    partial = folder.with_name(folder.name + ".part")
    shutil.rmtree(partial, ignore_errors=True)
    with tarfile.open(archive) as source:
        for member in source:
            top, _, name = member.name.removeprefix("./").partition("/")
            if name and wanted(name):
                member.name = name
                if member.islnk():
                    member.linkname = member.linkname.removeprefix("./").partition("/")[2]
                source.extract(member, partial, filter="tar")
    partial.rename(folder)
    return folder


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, required=True, help="a clean clone with its submodules")
    parser.add_argument("--downloads", type=Path, required=True, help="pinned inputs; what is missing is downloaded here")
    parser.add_argument("--work", type=Path, required=True, help="work folder outside the checkout, about 8 GB besides the Go cache")
    parser.add_argument("--output", type=Path, required=True, help="folder for the app archive and its report")
    parser.add_argument("--version", required=True, help="YYYY.MM.DD[.N]")
    parser.add_argument("--sifac", type=Path, help="folder written by ci/prepare_sifac.py --output")
    parser.add_argument("--shared", type=Path, help="output of macos/build/build_payload.py for this commit; default: prepare it")
    parser.add_argument("--llvm", type=Path, default=Path("/usr/lib/llvm-18/bin"), help="folder of ld64.lld and llvm-otool")
    args = parser.parse_args()
    repo, work, output = args.repo.resolve(), args.work.resolve(), args.output.resolve()
    require(not work.is_relative_to(repo) and not output.is_relative_to(repo), "Build outside the checkout")
    check_clone(repo)
    work.mkdir(parents=True, exist_ok=True)
    build_app.bundle_versions(args.version)
    lock = json.loads(LOCK.read_text())
    download = {name: verified_download(lock[name], args.downloads.resolve()) for name in ("release", "swift", "sdk", "oldest_sdk", "signer", "go")}
    notes = [verified_download(spec, args.downloads.resolve()) for spec in lock["api_notes"]]
    release = Release(download["release"], lock["release"], repo, work)
    go = unpack(download["go"], work / "go")
    os.environ.update(PATH=f"{go / 'bin'}:{os.environ['PATH']}", GOTOOLCHAIN="local")
    signer = unpack(download["signer"], work / "signer") / "rcodesign"
    require(sha256(signer) == lock["signer"]["executable_sha256"], "Unexpected Linux signer")
    swift = swift_app.Toolchain(
        unpack(download["swift"], work / "swift", lambda name: any(name == part or name.startswith(part + "/") for part in swift_app.TOOLCHAIN_PARTS)),
        notes,
        unpack(download["sdk"], work / "sdk", lambda name: "/PrivateFrameworks/" not in name),
        unpack(download["oldest_sdk"], work / "sdk-oldest", lambda name: name.endswith(".tbd") or name == "SDKSettings.json"),
        args.llvm)
    shared = args.shared.resolve() if args.shared else work / "shared"
    if not shared.exists():
        build_shared(repo, work, go / "bin/go")
    app = work / "built/Elichika.app"
    if app.exists():
        shutil.rmtree(app)
    result = build_app.build(repo, shared, app, work / "cache", args.version, args.sifac,
                             steps=LinuxSteps(release, swift, args.llvm, signer))
    check_server(app / RUNTIME / "bin/elichika", result["source"]["parent_commit"])
    audit_bundle.run = native_macho.run
    signature = {}
    audit = audit_bundle.audit(app, ["arm64"], lambda path: signature.update(verify_signature(path)))
    audit["status"] = "PASS_LINUX_BUNDLE_CHECKS_APPLE_CODESIGN_NOT_RUN"
    archive = output / f"Elichika-{args.version}-AppleSilicon-linux-cross-build.app.zip"
    receipt = archive_app(app, archive)
    write_json(output / "build-report.json", {
        "status": "LINUX_CROSS_BUILD_NOT_RUN_ON_A_MAC", "archive": receipt, "build": {**result, "app": app.name}, "signature": signature, "audit": audit,
        "cross_build": json.loads((app / "Contents/Resources/bundle-provenance.json").read_text())["cross_build"]})
    (output / "SHA256SUMS").write_text(f"{receipt['sha256']}  {receipt['name']}\n")
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
