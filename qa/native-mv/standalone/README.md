# Standalone GL Android registered MV verification

Enable `original_mv_sifac_qa` and `original_mv_sifac_standalone_qa` on the
Android Actions dispatch to run both checks. The original-engine editor
and standalone playback each have their own metrics artifact. The
standalone check runs with the same private registration on a second
Redroid device and does not upload the client, source media, or tool logs.

The separate **Standalone GL native startup probe** workflow uses the same
public client and disposable Redroid with stock server data. It verifies
native login and the regular Light download. With `settle_home` enabled it
waits for the native Home candidate after the download closes, then exits
before observer attachment or MV navigation. The metrics record startup
milestones and, on failure, the allowed exception class and source frame
line numbers. Screenshots and raw reports stay on the runner.

## Runner setup

Run after the app-owned editor proof in the same private ARM64 job while the
registration tree still exists. Use a second, empty Redroid data volume and
publish its ADB endpoint only on host loopback, for example 127.0.0.1:5556.
The standalone package is com.klab.lovelive.allstars.global. Use the public
GL APK from release sifas-client-v2026.12.08.2
(LLAS_GL_FOVMOD_2026.12.08.2.apk, SHA-256 abe3b771…6e6). The editor job keeps
its own pinned GL 2026.11.27.1 runtime input for composing the editor; the
standalone client is downloaded separately. Keep the exact release digest,
signer and installed APK checks. Install only that APK.

Reuse the ARM setup and initial native login from the workflow
.github/workflows/mv-game-export.yml. The registered mode uses its existing
qa/native_ocr_control.py and the real Home → Live → MV picker to select the
registered song and Original deck.

1. Check out tagundo/elichika at c04501f6ad25184dd63deadd9e976e835756ad2c into
   a disposable toolkit path. Build the normal host Go server and its
   synthetic account with toolkit/qa/build_host_go_fixture.py, from a
   separate complete checkout of the exact Elichika source including the
   assets and ModTools submodules. Update the job-local toolkit fixture
   manifest's server source SHA and GL APK fields to the exact values.
2. After initializing the server and its synthetic account, use
   `prepare_server.py` to overlay receipt-verified changed GL databases,
   chart and managed packs before starting it. Normal startup publishes
   the registered client manifest and serves packs through standard
   endpoints. The r8 host fixture uses port 8080 and installs ADB reverse
   for the second device. Keep its credential, server runtime, packs and
   logs private.
3. Reuse the r8 Redroid initialization marker, OCR models and pinned
   Frida 16.6.6 observer. Prepare the check in the disposable copy.

Set `REGISTERED_STANDALONE_OBSERVE_DEPTH=1` to add a bounded camera-depth receipt
without changing playback or quality. The receipts identify the actual main MV
camera, its depth mode, the effective LiveQuality mode and both the manager's
depth attachment and `_CameraDepthTexture` lookup. The GL quality modes are 10
for 3D Maximum, 20 for 3D High and 30 for the middle 3D mode. The Unity-thread
RPC reads metadata between frames. An absent global texture in this sample
does not establish what was bound during the transparent render pass.

~~~sh
python3 -B qa/native-mv/standalone/prepare_toolkit.py --toolkit "$toolkit"
export REGISTERED_STANDALONE_FIXTURE="$private/fixture"
export REGISTERED_STANDALONE_METRICS="$metrics"
export MV_EXPORT_FALLBACK_LIVE=
export MV_EXPORT_LIVE="$(jq -er '.liveId' "$private/fixture/registration.json")"

"$qa_python" -B "$toolkit/qa/native_ocr_control.py" \
  --serial 127.0.0.1:5556 --fixtures "$toolkit/qa/frozen-fixtures.json" \
  --host-server-root "$server_source" --host-server-receipt "$server_receipt" \
  --server-source "$server_source" --client-apk "$verified_gl_apk" \
  --evidence "$private/standalone-evidence" --mv-focus \
  --unity-agent "$toolkit/qa/unity_ui.registered.bundle.js" \
  --frida-server "$pinned_frida_server" --max-seconds 2400 \
  --one-native-download-retry > "$private/standalone-session.log" 2>&1
jq -e '.status == "verified" and .naturalFinish == true' "$metrics"
~~~

The gate uses ordinary UI input up to the native Play button. It verifies
the Original deck and exact live selected by the game, then checks that the
loaded timeline key identifies the registered asset in the server catalog.
It reads the actual Unity stage and model, performer and costume, Unity and
CRI clocks, and return to the native picker. It checks that Unity and IL2CPP
belong to the standalone PID on the dedicated device. Upload only the metrics
JSON. The toolkit's local evidence can contain game images.

The Android editor's native-stage-motion/*.bin is a bridge-specific input.
Stage transforms, material parameters and laser motion need native Timeline
assets or equivalent standalone support. This check measures identity,
clocks and natural completion. Stage visual parity needs its own witness.

The standalone stage preparer accepts `--standalone-spotlight-shafts` alongside
`--standalone-output`. Register that output's stage, motion and material-target
descriptor together. Its stock stage Animator applies the source spotlight
rotations and shaft windows alongside the laser and material bindings. The
shaft shader uses camera depth from the stock render pass. The candidate's
standalone playback check observes the same nine source renderers inactive
before the cue and active afterward, with at least one reporting visible.
Shaft pixels and occlusion still need separate device verification.

A stage imported with `--include-cracker-particles` includes a receipt for its
held 60 Hz trajectory rows. The read-only standalone check reports the bound
cracker shader, carrier and textures and compares the clock row on both sides
of the 48.0 s and 79.2 s source cues.

## Standalone native transform candidate

For a separate standalone fixture, supply the normal 0540 registration
inputs plus --standalone-transform-animator pointing to the Android body
CAB that provides the stock Animator schema. Also supply --stage-motion
with the original typed source curves. The fixture writer attaches an
Animator to the existing authored additive-stage root and repurposes the
donor's native stage AnimationTrack after camera and lip preparation. It
uses the path format accepted by the game's ordinary additive scene binder
and writes held source keys as constant Unity StreamedClip segments.

The standalone candidate includes transforms only from the motion document.
Material and beam schedule playback remains separate. Keep the ordinary
editor fixture as a separate registration so it can use its full sidecar.
Static serialization checks do not establish a live standalone binding.

For the 0540 fixture with a native stage Timeline receipt, the check also
samples `Glow_Floor_A` in the loaded additive scene. It compares its local
position on both sides of the authored changes near 2.433 and 48 seconds.
The separate `nativeStageTransform` metric reports the sampled times and
maximum error. Other replay fixtures keep the original playback check.
