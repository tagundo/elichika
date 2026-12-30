# elichika standalone Android app

A single installable APK that runs the elichika server (and its dev/modding
tools) on a phone, replacing the Termux + `bin/install.sh` flow. The actual
SIFAS game (a separate APK) connects to this app's local server at
`127.0.0.1:8080`.

This module lives **inside the elichika repo on purpose**: the app is versioned
with the server, so a server change and the app that ships it land together.

## What runs inside the app

| Service | What | Port | How |
|---------|------|------|-----|
| elichika server | the Go binary `libelichika.so` | 8080 | subprocess (`ServerProcess`) under a foreground `ServerService` |
| adminui | elichika dev tools web UI (stdlib `http.server`) | 8772 | embedded Python (Chaquopy), `elichika_launch.py` |
| webtools | SIFAS modding tools web UI (stdlib `http.server`) | 8770 | embedded Python (Chaquopy), `elichika_launch.py` |

The UI (`MainActivity`) is a thin shell: a Start/Stop button, a Console tab with
buttons generated from `assets/actions.json`, and three WebView tabs for the
server WebUI and the two tool web UIs.

The Console groups full-width action buttons in a vertically scrolling menu.
Advanced actions and diagnostic logs start collapsed; expand them when needed.
Expanded logs have their own bounded scroll area, with Share and Clear controls,
and incoming log lines do not move the action menu.

The shared asset editor separates expressions from pose/body controls and uses
a selection list for common body parts. Wide tool pages place files, options and
results together. Phone layouts retain their touch controls; wider Fold/tablet
windows can resize the model's adjustment pane. At 1080 CSS pixels wide and 480
pixels tall, file selection also becomes a resizable sidebar. **Default layout**
in the file area restores both widths. These choices use the WebView's persistent
local storage at its fixed tools address; Mac-only compact button styling and
native preferences are kept separate.

## Maintainability: how to add features without touching Kotlin

- **New dev/mod tool** → add an entry to `adminui/tools/registry.py` (this repo)
  or `webtools/tools/registry.py` (SIFAS-MODDING-HELPING-TOOLS). It appears in
  the corresponding WebView tab automatically.
- **New server page / endpoint** → add it in Go (`handler/`, `webui/`); it shows
  up under the Server WebUI tab automatically.
- **New menu action** (run a CLI verb, open a URL) → add one object to
  `app/src/main/assets/actions.json`. No Kotlin change.

The Kotlin layer only knows how to: run the binary, host WebViews, and dispatch
`actions.json`. It contains no server or tool logic.

## Costume preview in the running game

Settings has a switch, off by default, that lets the running Android GL game show
one edited test costume without installing it. The game asks `LiveCostumeProvider`
what to show and reads that one file; it replaces the bytes in its own memory only.

- `LiveCostumeRules.kt` holds every decision and no Android class.
  `LiveCostume.kt` is the bridge the Python tools call through `jclass`,
  `LiveCostumeSetting.kt` the dialog and the only caller of `switchOn`.
- The switch ends after 2 hours, extended by each costume sent, and after a
  reboot or a reinstall. Switching off deletes the private copy of the costume.
- The provider is not exported. The game gets a URI grant while the switch is on,
  and every call must come from the installed GL client signed with the release
  key. The game checks Elichika's certificate too, so a build signed with the
  committed debug key cannot switch the preview on.
- After the game reports a crash the switch goes off and the same file is refused.
  A crash is told at the next start of the game, when a newer costume may already
  be waiting; the report then says `other_file`, and the texts do not blame that one.

`tests/test_android_live_costume.py` runs the rules and the provider on a PC with
the Kotlin compiler directory described in that file.

## Logs are made to be shared

The console, `Download/sukusta/logs/elichika.log` and **Share log** must not contain a
password or an account number. The server leaves them out at the source: `requestlog`
(request lines and error reports), `config` (`of_type:"password"` settings print as
`[set]`), and `log.Panic` (no raw call arguments). `LogPrivacy` in `Bus.kt` filters every
console line once more and cleans a log file that an older version wrote.

## Connection help

**Find connection problems** and **First-time setup steps** (top of the Console)
explain why the game cannot connect: one sentence and one button that fixes it.

- `gamecontact/` (Go) notes when the game last spoke to the server and which
  requests failed, in `game_contact.json`. It runs only when `ServerProcess` sets
  `ELICHIKA_GAME_CONTACT_FILE`, and keeps no account number, query, body or address.
- `ConnectionMemory` remembers why the server stopped, across app restarts.
- `ConnectionProbe` collects the current facts, `ConnectionCheck` (pure Kotlin)
  chooses the cause, and `ConnectionHelp` shows it. Texts are in
  `strings_connection.xml`; technical words are allowed only in `conn_d_*`.

To add a cause: a `Reason` in `gamecontact.go` if the server sees it, a
`ConnectionCause` with its fix, one sentence in all three languages, and a case in
`tests/kotlin_connection_check/ConnectionChecks.kt`. The cause table is in
[`docs/android_connection_help.md`](../docs/android_connection_help.md) (Korean).

## Updating an installation with mods

`AssetInstaller` runs the shared `PayloadPreparation` path under maintenance.
Recovery completes before the signed `payload_revision.json` is read or any
staging is removed. APK versions are informational; `installed_version`, the
committed receipt and the stock baseline carry the official data revision.
The first update from an APK-version marker performs one ordinary merge.
Later APK-only updates with identical official data and compatibility epoch
skip extraction, new backups and merging. This admission checks bounded
receipts and required file names without hashing modded live game databases.
Settings, language and cache helpers still run. A real data/epoch change,
missing required file, restore rebase or explicit reset takes the update path;
incomplete provenance refuses preparation rather than discarding mods.

The revision hashes every final managed payload file and an explicit consumer
compatibility epoch. CI regenerates `serverdata.db` twice from empty files after
the final client migrations and outfit ordering, requiring identical raw bytes
and unchanged inputs. Table and keyed insertion order are deterministic.
The manifest lives outside `payload/`, is verified against the finished APK,
and is bound again to the updater's actual staged hashes and sizes before any
backup or prepared-transaction reuse. Bump `COMPATIBILITY_EPOCH` in
`payload_revision.py` whenever a new installer/consumer contract requires a
merge despite unchanged official bytes; performance-only or UI changes do not.

When an update is required, `AssetInstaller` stages the incoming payload without overwriting live databases.
The canonical `payload_db_upgrade.py` then snapshots the coupled game databases,
merges the initialized APK data into copies, validates them, and publishes a
recoverable transaction. `installed_version` is published last. Account data,
configuration, server state and the shared pack cache are not replaced during a
normal update. `serverdata.db` is merged too: it can contain owner gacha and other
mod settings, so calling `rebuild_assets` would discard part of the mod state.

Pre-merge backups use at most two independent SQLite workers with at most two
submitted jobs. Each worker opens its own connections and performs the full
backup and integrity check. All active jobs finish before error cleanup, and
snapshot certificates publish only after the complete batch succeeds. Baseline
writes, merging and publication remain on the maintenance owner thread; late
hash, sidecar, durability and rollback checks are retained.

The first upgrade from an older APK has no trusted stock baseline. Existing rows
therefore win and missing stock rows are added. Later upgrades compare against
compressed stock DB snapshots: untouched official rows may advance, while owner
overrides, additions and deletions remain. Unsupported schema changes, conflicting
new IDs and constraint failures stop preparation instead of guessing. This is a
conservative merge policy, not a general migration for every future schema change.

The transaction retains a private pre-upgrade backup under
`.payload-upgrade/transactions/`. Its compact `baseline.sqlite`, compressed
baseline files and committed `current.json` are installer state. The Go startup
validates this contract before historical SQL or JP-to-GL import; it must not
reimport a retained JP-only mod into GL. Changed package mappings receive coherent
counts and version tokens, and client transfer databases are checked against the
merged plaintext before reuse.

The updater and supported tool jobs share a nonblocking maintenance barrier. A
busy operation fails before database replacement and can be retried after the
other job finishes. Legacy external scripts that bypass this barrier are outside
that guarantee. The supported backup-restore adapter requests a rebase before
replacing data, so restoring an older snapshot cannot leave it falsely marked as
current. An explicit Reset Server uses a vanilla transaction and then the separate
account-reset action; it does not use the mod-preserving merge.

Host regressions use synthetic databases and cover retained mods, subsequent
updates, interrupted commit/recovery and tool exclusion. Kotlin host checks also
compile the actual installer against small platform doubles. A signed Android
upgrade with a genuine custom costume selection is required in addition to those
checks; a vanilla HOME render alone cannot establish mod preservation.

The running-server notification includes a Stop action. Settings also offers an
automatic stop timer in minutes (0 disables it); the service owns the timer, so
resizing the app or entering split screen does not reset it. Changing the timer
while running starts a new countdown.

Split screen keeps the selected tab and WebView form state while the window
resizes. Developer and modding tools remain available during a costume install
while the game server is stopped. In Install Costume, enable automatic restart
to stop the server before the batch and restart it after successful completion.
An initially stopped server stays stopped. A failed installation or a manual
Stop leaves it stopped so you can inspect the log before continuing.

## What CI assembles before `gradle assembleDebug`

The Go binary, the bundled data payload and the embedded Python sources are
**not committed** — `.github/workflows/android.yml` produces them:

- `app/src/main/jniLibs/arm64-v8a/libelichika.so` — the server, cross-compiled
  for `android/arm64` (NDK r28c, cgo and external linking with 16 KB alignment)
  from the normal (`!embedded`) build. ASTC uses the same NDK with flexible page sizes.
- Gradle builds `libelichika_hca.so` from the bundled ISC HCA decoder before
  packaging each selected app ABI. Its ELF segments are checked for 16 KB pages.
  The embedded interpreter receives its exact `nativeLibraryDir` path, so game
  motion voices and music decode locally without a phone FFmpeg installation.
- `app/native-wheels/` — a source-pinned FreeType 2.9.1 wheel rebuilt with 16 KB
  alignment. Pillow's published Chaquopy dependency still uses 4 KB alignment;
  the local wheel preserves its ABI, SONAME and license. OpenBLAS 0.3.33 is also
  rebuilt with C LAPACK, replacing the legacy Fortran runtime whose 4 KB RELRO
  boundary made mutable data read-only on 16 KB kernels. Both libraries retain
  the SONAMEs expected by Pillow/NumPy and bundle their licenses.
- `app/src/main/assets/payload/` — `server init jsons/`, `webui/` (`.go` stripped),
  `privatekey.pem`, `publickey.pem`, the Harasho master-data tree, and a prebuilt
  `serverdata.db` (built on the runner via `rebuild_assets`). Extracted to the
  app files dir by `AssetInstaller`. Configuration is created on the device;
  account databases and user configuration are never included in the payload.
- `app/src/main/assets/payload_revision.json` — the raw final-payload manifest
  and compatibility epoch, independent of the APK version. Its contents are
  checked again against every payload byte in the release APK.
- `app/src/main/python/` — `adminui/` and the dev installer scripts (this repo),
  plus `webtools/` and the modding scripts from the **`modtools/` git submodule**
  (SIFAS-MODDING-HELPING-TOOLS), alongside the committed `elichika_launch.py`. CI
  uses the exact submodule commit recorded in the server repository for every
  build, including artifact-only runs. It does not follow a different tools
  branch during assembly. Before publishing, commit
  and push the modding-tool changes, then commit the updated `modtools` gitlink
  in elichika so the release contains the reviewed tools.

## Building locally

You need the Android SDK, NDK `28.2.13676358`, JDK 17 and Python 3.13. Chaquopy
17 embeds Python 3.13, and its build interpreter must use the same major/minor
version. Assemble the payload/jniLibs/python the same way
CI does (see the workflow), then:

```
cd android
./gradlew :app:assembleDebug
```

To build from locally prepared Android wheels without contacting any Python
package index, pass `-PchaquopyWheelhouse=/absolute/path/to/wheels`. The wheelhouse
must contain each pinned dependency and its transitive Android dependencies.
`-PbuildPython=/path/to/python3.13` selects the matching host interpreter.
The default APK targets ARM64; `-PappAbi=x86_64` builds a native emulator variant
when the corresponding Go/ASTC binaries and local native wheels are prepared.

APK CI fetches the immutable dependency commit
`39b2279db6cf111e2c353cd4880c58e3607837da` from this repository (published on
`build/android-python-wheels`) and extracts its manifest and eight wheels into
the runner's temporary directory. `android/ci/verify_python_wheelhouse.py` checks
the manifest schema, Python/NDK/ABI, complete file set, sizes, SHA-256 hashes,
wheel tags and native ELF architecture before Gradle runs. All APK and
instrumentation builds use that verified wheelhouse with `--no-index`, so pip
does not contact Python package indexes. FreeType and OpenBLAS continue to be
rebuilt from their pinned sources by the consuming workflow.

For x86_64 QA, the pinned `modernc.org/libc` Linux implementation uses legacy
filesystem syscalls rejected by Android's app seccomp policy. Build its Go
binary with the scoped overlay helper before selecting `-PappAbi=x86_64`:

```sh
python3 android/ci/build_go_x86_qa.py --ndk "$ANDROID_NDK_ROOT" \
  --work /tmp/elichika-x86-qa \
  --output android/app/src/main/jniLibs/x86_64/libelichika.so
```

Run this command from the repository root with Go on `PATH`. It preserves the
dependency pins and module cache, replaces the relevant amd64 filesystem calls
with their equivalent `*at` calls for this build, and records the patch, hashes
and command in the work directory. The normal ARM64 build does not use it.

The debug-signed APK at `app/build/outputs/apk/debug/app-debug.apk` is installable
for personal sideloading. Every build shares one committed debug key
(`app/elichika-debug.keystore`, password `android`) so updates install over each
other without an uninstall. That key is public — fine for sideloading, but do NOT
use it for public distribution (anyone could sign a same-identity "update").

## Native page-size verification

APK CI runs `android/ci/audit_native.py` on the finished release APK. It checks
every ARM64 ELF load segment, including Python extensions and dependent libraries
inside Chaquopy's `.imy` ZIP assets. A 4 KB-only file, incompatible segment
mapping, or RELRO boundary which protects adjacent mutable data blocks the build. Keep legacy native-library extraction enabled: the Go
server and ASTC binaries execute from `nativeLibraryDir`.

The same signed APK then undergoes signer/payload verification, an Android 14
in-place upgrade and native-package instrumentation, and native execution on
official 4 KB/16 KB ARM kernels. The latter runs the original Go server, CPython,
Python compression/image/numerical modules and ASTC; game API checks use synthetic
accounts. The kernel VM has no Android framework or Chaquopy Java bridge. Android
instrumentation covers the real Java bridge separately on the 4 KB Android host.
Physical-device and original-game-client behavior require further device checks.

Run **Build Android APK** with an empty `release_tag` to generate APKs and all
verification artifacts without publication. Inspect the native layout, runtime,
instrumentation and signed-APK audit artifacts for the exact APK digest tested.
The build also produces a separately named QA-only companion APK with the same
payload, Python and native files and a different APK version. The Android gate
installs it over the candidate and checks retained mods, accounts, receipts and
backups with no new staging or transaction, then reinstalls the original for
instrumentation. Only the original release artifact is published.

## Publishing a public release (GitHub Releases)

For public distribution, sign with a PRIVATE key that only you hold, so only you
can issue updates. One-time setup:

1. Create a release keystore locally (keep the file + passwords safe, back them
   up — losing them means you can never update the app again):
   ```
   keytool -genkeypair -v -keystore elichika-release.keystore \
     -alias elichika -keyalg RSA -keysize 2048 -validity 10000 \
     -storepass '<STORE_PW>' -keypass '<KEY_PW>' \
     -dname "CN=elichika, O=elichika, C=US"
   ```
2. Add four repository secrets (Settings → Secrets and variables → Actions):
   - `RELEASE_KEYSTORE_BASE64` — `base64 -w0 elichika-release.keystore`
   - `RELEASE_STORE_PASSWORD`, `RELEASE_KEY_ALIAS` (=`elichika`), `RELEASE_KEY_PASSWORD`
3. Choose a CalVer tag, such as `v2026.10.01.1`. CI derives `versionName` and a
   strictly increasing `versionCode` from it.
4. Run **Build Android APK** manually on the intended branch and enter a new
   `release_tag`. Leave it empty for an artifact-only build. The publisher refuses
   existing tags, published releases and drafts, including withdrawn versions.

Branch pushes only produce artifacts. Tag pushes do not trigger this workflow.
For a release assembled separately from verified packages, leave `release_tag`
empty and use the separate release process. Avoid rerunning older tag workflows
that still contain the automatic publisher.

CI builds `assembleRelease` signed with your private key and publishes it only
after the APK audit, Android upgrade and 4 KB/16 KB native execution checks pass.
Without the secrets, local builds fall back to the debug key; the official-signer
continuity check prevents that key from passing the publication gate. Users who had a debug-signed build installed must uninstall once when
switching to the release-signed APK (different signature); after that, tagged
releases update in place.

## Pointing the game at the server

Out of scope for this app — patch/redirect the SIFAS client to `127.0.0.1:8080`
the same way the Termux/embedded flows do (see the LL-hax wiki).

### Optional GL SIFAC installer on Android

The Android installer uses the original GL three-slot catalog (65 songs and 30
stages), including its update and repair path. The shared Apple installer and
its iOS conversion step stay disabled on Android. To prepare a local build,
use the signed 2026.12.17.45 base APK. The script verifies the APK and reads
its constants without running its code. Keep the destination outside the repo.

```sh
python3.13 -I android/ci/prepare_android_sifac.py --apk "$PRIVATE_BASE_APK" --output "$PRIVATE_BANK"
```

Use an absolute, new directory for PRIVATE_BANK. After the normal Python source
sync, add `-PsifacAndroidAssets="$PRIVATE_BANK"` to the local Gradle command.
Without this input the two dedicated tools stay hidden. Never publish the
prepared directory. To check all 65 songs against a copy of the catalog,
set ANDROID_BANK_APK to the built APK and run
`python3 -m unittest tests.test_adminui_android_bank` from the repository root.
The test uses an isolated database. On Android, check the previous assignments
before and after an update and confirm that GL can play each of the three slots.
