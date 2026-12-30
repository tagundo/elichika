# PlayCover 2026.11.21.2 Linux build

The delivered GL Local build was compiled from upstream Elichika source `78ec138962a9265e6a68c311ce069654313935f1`. This folder contains the Linux build and packaging helpers used for the verified replay. Run the commands from the root of the source checkout.

Use Linux x86-64 with Python 3.11 or later, Git, Android NDK `28.2.13676358` (r28c), and the Theos `iPhoneOS16.5.sdk`. The original compile used NDK Clang and LLD 19.0.1 for `arm64-apple-ios13.0`. The compile helper checks SDK commit `0222fd5413cf4b9af096f37b4621afa2688572f7` and SDK tree `81466d46b666daa04ae3d2b0b9d5324f0f621359`.

The packaging helper checks the Linux x86-64 musl `rcodesign` 0.29.0 executable. The archive is release asset [209933462](https://github.com/indygreg/apple-platform-rs/releases/download/apple-codesign/0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl.tar.gz) with SHA-256 `dbe85cedd8ee4217b64e9a0e4c2aef92ab8bcaaa41f20bde99781ff02e600002`.

## Original input

Use the exact `SIFAS_GL_Local_3.12.0_PlayCover_2026.11.15.1_candidate.ipa` with SHA-256 `830cfccc9e5397b2c69536ff3bf6d9e1626ff5ec7c8e587b0e89d4bdb135f53e`. Source and artifact hashes are pinned in [inputs.lock.json](../inputs.lock.json). The authenticated [GitHub Actions artifact 14150829830](https://github.com/tagundo/elichika/actions/runs/43689208250/artifacts/14150829830) is scheduled to expire on November 29, 2026 at 07:16 UTC. The same IPA is available to repository members through [the pinned input fetcher](../../../scripts/fetch-build-input.sh). From the checkout root, run `scripts/fetch-build-input.sh playcover "$BASE_IPA"` with GitHub CLI authentication. The fetcher uses the existing private fixture commit and verifies the Git blob and IPA digests.

`fetch_game.py` checks the workflow provenance and both artifact and IPA bytes when `GITHUB_TOKEN` can read the source repository's Actions artifacts. It also accepts an existing IPA via `--local-ipa` and checks the same IPA digest. The packaging helper takes the verified IPA directly.

## Build and compare

Set `NDK_ROOT` to the installed r28c NDK directory, `TOOLS` to a writable tool directory, and `BASE_IPA` to the input IPA above.

```bash
git clone --filter=blob:none --no-checkout https://github.com/theos/sdks.git "$TOOLS/theos-sdks"
git -C "$TOOLS/theos-sdks" sparse-checkout set iPhoneOS16.5.sdk
git -C "$TOOLS/theos-sdks" checkout --detach 0222fd5413cf4b9af096f37b4621afa2688572f7

curl --fail --location --output "$TOOLS/apple-codesign.tar.gz" \
  https://github.com/indygreg/apple-platform-rs/releases/download/apple-codesign/0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl.tar.gz
printf '%s  %s\n' dbe85cedd8ee4217b64e9a0e4c2aef92ab8bcaaa41f20bde99781ff02e600002 \
  "$TOOLS/apple-codesign.tar.gz" | sha256sum -c -
tar -xzf "$TOOLS/apple-codesign.tar.gz" -C "$TOOLS"

build_dir=$(mktemp -d)
output="$build_dir/SIFAS_GL_Local_3.12.0_PlayCover_2026.11.21.2-test.ipa"
python3 -B ios/build/linux/compile_standalone.py \
  --repo . --out "$build_dir/compile" \
  --sdk "$TOOLS/theos-sdks/iPhoneOS16.5.sdk" \
  --toolchain "$NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin"
python3 -B ios/build/linux/package_standalone.py \
  --repo . --source "$BASE_IPA" \
  --compile-dir "$build_dir/compile" --work "$build_dir/packaging" \
  --output "$output" --version 2026.11.21.2 \
  --signer "$TOOLS/apple-codesign-0.29.0-x86_64-unknown-linux-musl/rcodesign"
python3 -B ios/build/linux/verify_playcover_21_2.py "$output"
```

The compile helper records the current Git commit for a clean checkout. If running from an archive of the source tree, pass its source commit via `--source-commit`. The verifier checks the signed main executable and the signed `SIFASMVExport.dylib` against the delivered IPA's hashes. Use `--delivered PATH` to check the original delivery file as well.

The two verified Linux rebuilds matched all 1,355 uncompressed ZIP member digests. The archive SHA-256 varies with the DOS timestamps on the added dylib and two generated signing envelopes. The package uses ad-hoc signing and targets a compatible PlayCover setup on Apple Silicon. Linux replay verifies code and resource hashes. Launch and gameplay in PlayCover require Mac testing.

Portable source and packaging tests run with the guarded input supplied externally.

```bash
for test_file in test_mv_export_patch.py test_mv_job_handle_abi.py test_packaging.py; do
  SIFAS_MV_SOURCE_IPA="$BASE_IPA" python3 -B -m unittest discover -s ios/ci -p "$test_file"
done
```

## Japanese game

The same sources build the client for the Japanese game. Take `scripts/fetch-build-input.sh playcover-jp "$BASE_IPA"` (the released `SIFAS_JP_3.12.0_PlayCover_v5.ipa`, pinned in [inputs_jp.lock.json](../inputs_jp.lock.json)) and pass `--region JP` to `compile_standalone.py` and `package_standalone.py`. The result keeps the identifier `com.klab.lovelive.allstars` and the name of the game, so it replaces the released client.

Everything that depends on the game executable is listed in `ios/native/SIFASMVRegionPins.h`, `ios/native/SIFASMVStaticProfile.json` and `ios/build/mv_export_profile.json` for the Global game. The Japanese counterparts are never written by hand. After a change there, or with another game file, derive and prove them again (about two minutes; both games are only read):

```bash
python3 -B sifas-client/ios/build/region_pins.py --gl "$GL_IPA" --jp "$JP_IPA"
python3 -I sifas-client/ci/sifas_mv_export/sifac/render/build_bindings.py --ipa "$JP_IPA" --region JP   # only when the renderer asks for other methods
python3 -B sifas-client/ios/build/region_pins.py --gl "$GL_IPA" --jp "$JP_IPA"                             # proves the line above, too
for folder in ios sifas-client/ios; do
  python3 -B $folder/build/emit_mv_static_header.py --region JP
  python3 -B $folder/build/mv_export_patch.py --region JP --generate-header $folder/native/SIFASMVExportPatchProfileJP.h
done
```

[region_pins.json](../../../sifas-client/ios/build/region_pins.json) says for every pin what it is, where it is in both games and why. The script stops when a pin has no proven counterpart. `ios/ci/test_region_pins.py` checks the files, and with `SIFAS_MV_SOURCE_IPA` and `SIFAS_MV_SOURCE_IPA_JP` the derivation as well.

# Unified IPA on Linux

`build_unified.py` cross-builds the unified iPhone/iPad IPA of `ios/build` with the tools above, Go 1.22.12 and the released unified IPA pinned in [unified.lock.json](unified.lock.json). `--sifac` takes the folder of `ci/prepare_sifac.py`. Its first form must have written the renderer tables into the checkout.

```bash
git clone --recurse-submodules . "$TOOLS/checkout"   # no linked worktree: Go would not record the commit; the payload build writes its databases there
cd "$TOOLS/checkout"
python3.13 -B ios/build/linux/build_unified.py --game "$BASE_IPA" \
  --release "$TOOLS/Elichika-SIFAS-GL-2026.12.10.1-UNTESTED-iPhone-iPad.ipa" --sifac "$SIFAC" \
  --sdk "$TOOLS/theos-sdks/iPhoneOS16.5.sdk" \
  --toolchain "$NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin" \
  --signer "$TOOLS/apple-codesign-0.29.0-x86_64-unknown-linux-musl/rcodesign" --go "$TOOLS/go" \
  --work "$build_dir/work" --evidence "$build_dir/evidence" --delivery "$build_dir/delivery"
```

`--region JP` with the pinned Japanese game (see above) makes the Japanese app. It has its own identifier `com.klab.lovelive.allstars.elichika` and its own name, so it can be installed beside the unified Global app and the Japanese standalone client. `--payload` takes the payload of a finished build of the same commit: both apps carry the same one. The apps use the same ports (8080, 8770, 8772), so only one can run at a time; the second one says so before it starts.

It needs about 4 GB of free space. `build_native.py`, `build_payload.py` and `package_ipa.py` are imported and run as they are. Only the Apple commands they call are replaced.

| Part | Origin |
|---|---|
| Go server, native host, MV export and SIFAC renderer, Python sources, server payload, patched game | built from the checkout |
| `Python.framework`, 87 wheel and standard library extensions, HCA and texture codecs, Python standard library and packages | exact bytes of the pinned release, with their signatures |

The release parts need Xcode. They are used only while every file of `ios/runtime`, `android/ci/patch_unitypy.py` and the codec sources equal the release's source commit and each file matches the release's own receipt. After a change there the build stops and the runtime must come from a Mac.

Differences from an Xcode build:

- `ElichikaHost` records SDK 16.4: that is the version in the settings file of the `iPhoneOS16.5.sdk` folder. The standalone library records 16.5, from its own linker command. `@available` uses LLVM's own `os_version_check.c`, the source of Xcode's version.
- `rcodesign` makes the ad-hoc signatures of the app, `ElichikaHost` and the game's own helpers. The release parts keep the ones Apple's `codesign` made and checked. The build checks every code page, special slot and resource hash, and the finished IPA against the receipt inside it. It does not run Apple's `codesign --verify --deep --strict`.
- The main executable and the unused helper `cynject` carry an empty entitlements list where `codesign` leaves the list out.
- `links.json` in the evidence folder lists every load command and where it resolves. Only the unchanged Substrate helpers of the game may miss a library, `libstdc++.6`, which no current SDK has. All imports of `ElichikaHost` must exist in the libraries it links.
- Instead of the first start in the simulator, the build installs the packed payload with the packed `install_payload` into a folder of its work directory, twice (`installed-payload.json`). A payload the app would refuse stops the build. The server and the game do not run.
- No simulator gate runs. `bundle-provenance.json` and the file name say that this is a Linux cross build, and `run_build.py --mode full-candidate` stays the only way to a gated candidate.

`compare_release.py` lists what differs from the released IPA:

```bash
python3 -B ios/build/linux/compare_release.py "$TOOLS/Elichika-SIFAS-GL-2026.12.10.1-UNTESTED-iPhone-iPad.ipa" \
  "$build_dir"/delivery/*.ipa --nm "$NDK_ROOT/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-nm" --report "$build_dir/compare.json"
```

Still to check on a Mac or device: `ios/build/linux/verify_on_mac.sh FILE.ipa` (Apple's strict signature and image checks, for the standalone IPA too), `ios/ci/run_build.py --mode full-candidate`, installation through SideStore or PlayCover over an existing install with its data, and gameplay.
