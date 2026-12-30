# Elichika.app without a Mac

`build_linux.py` makes the Apple Silicon app on Linux x86-64 for review. The official build stays
`macos/build/build_app.py` on a Mac; this folder replaces only the steps that need Xcode.

| Part | Where it comes from |
|---|---|
| Go server, Python sources, tools, server data, SIFAC data | this checkout |
| Swift app | this checkout, compiled with the swift.org toolchain and SDK versions of Xcode 16.4 and linked with lld |
| Private Python with its packages, `astcenc`, HCA and format65 decoders | the released app named in `toolchain.lock.json` |

The released parts are used only while git shows the same inputs at the release's commit and at this one: the
dependency lock, the requirements, the UnityPy patch, both decoder sources and the build functions. They keep
the bytes and the ad-hoc signature they have in the release. When one of these inputs changes, the build stops
and names it; make a release on a Mac, then update `toolchain.lock.json`.

## Build

Python 3.12 or later, git and LLVM 18 (`ld64.lld`, `llvm-otool`, `llvm-lipo`, `llvm-install-name-tool`,
`llvm-nm`) are needed on Ubuntu 24.04. Everything else is downloaded and checked against `toolchain.lock.json`.
Use a clean ordinary clone with all submodules (`git clone --recurse-submodules`): in a linked worktree Go would
not record the commit in the server. The server data is prepared in a copy.

```sh
python3 macos/build/linux/build_linux.py --repo . --downloads ~/elichika-downloads --work ~/elichika-mac-work \
  --sifac PREPARED_SIFAC_FOLDER --version YYYY.MM.DD.N --output ~/elichika-mac
```

`--sifac` is the folder written by `ci/prepare_sifac.py --output`. The result is one `.app.zip`, `SHA256SUMS`
and `build-report.json`. The report and `bundle-provenance.json` in the app say that it is a cross-build, list
every file taken from the release and name what was not checked.

The build stops unless every library of the Swift app is a system library, every symbol it needs is in the
macOS 13 SDK or is a weak reference, every code page and sealed file matches the signature, and the audit of
`macos/ci/audit_bundle.py` passes with LLVM's tools in place of Apple's.

## Run the same files on Linux

```sh
python3 macos/build/linux/check_runtime.py --repo . --app ~/elichika-mac-work/built/Elichika.app \
  --server ~/elichika-mac-work/server-data-builder --downloads ~/elichika-downloads \
  --python ~/elichika-mac-work/linux-python --work ~/elichika-mac-work/runtime-check --report ~/elichika-mac/linux-runtime.json \
  --released ~/elichika-mac-work/release/Elichika.app --go ~/elichika-mac-work/go/bin/go
```

It starts the packaged `elichika_macos.py` like the app does, with the Linux build of the same Python and a
server compiled from the same commit: first start, start, stop, restart, a GL and a JP client over the game's
signed protocol, one game-data language only, JP catalogs that a mod has changed, every SIFAC file through the
server with a synthetic song row, relaunch with the same data, and quitting. With `--released` it also installs the
released app's data, plays with that app's server and opens the same folder with the new app. `findings` in the report names what
is not an error of the app, such as a data version that changes between two starts with the same data.

## What only a Mac can show

An ad-hoc signature written by `rcodesign` is checked here page by page, not by Apple's `codesign`. The window,
WebKit, the Mac interpreter with its codecs and the Mac server have not run. On an Apple Silicon Mac, in a
checkout of the same commit:

```sh
sh macos/build/linux/check_on_mac.sh Elichika-VERSION-AppleSilicon-linux-cross-build.app.zip ~/elichika-mac-check
```

This runs the workflow's checks: the unit tests, the Swift tests (with Xcode), the bundle audit with `codesign`, the
private runtime, the runtime tests with the app's Python, the workbench and the app itself with a clean quit and a
relocated second launch. The Swift tests have not run anywhere for an app that was only built on Linux.

## Differences from the Xcode build

`ios/build/linux/compare_release.py` lists every file, field, symbol and database row that differs from the release:

```sh
python3 ios/build/linux/compare_release.py ~/elichika-downloads/Elichika-RELEASE-AppleSilicon.app.zip \
  ~/elichika-mac/Elichika-VERSION-AppleSilicon-linux-cross-build.app.zip --nm /usr/lib/llvm-18/bin/llvm-nm \
  --report ~/elichika-mac/compare-with-release.json
```

- `Contents/MacOS/Elichika` comes from another linker, so its size, layout and UUID differ. It loads the same system
  libraries as an Xcode build and looks for every shared symbol in the same one.
- It uses the older of dyld's two fixup formats and has no `LC_SOURCE_VERSION`.
- The seal is written by `rcodesign`, with the rules and digest kinds that `codesign` writes.
- The archive is written by Python instead of `ditto`.
