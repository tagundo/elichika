# Registered MV playback on disposable ARM64 Android

Use the existing ARM64 Android job and its Redroid image, debug APK composition, and original-worker bridge. Reuse the app APK only when the workflow's existing host-build check verifies matching app inputs. Enable the private profile, direct boot, and loaded-content witness in the bridge. Enable the live Camera1 readback when requesting the optional camera witness.

The verifier takes local files. The runner fetches source links separately using the authorized job-local handoff. For the 0540 test, the source preparation stage validates the supplied archives and provides the camera, stage, motion, score, and audio inputs to the registration builder. Keep the sources, tool output, generated packs, catalogs, and APK under the runner's private temporary directory. Use the existing pinned stock donor preparation for Unity ABI donor sections. Do not place user links in dispatch inputs or write the private working tree to a CI cache.

With a new ARM64 Redroid data directory and one freshly installed debug APK, run the following from the repository root. The Android process must be stopped before initial capture. The APK digest comes from the compose-and-sign step. The verifier checks the installed candidate checksum and signed payload manifest.

```sh
python -B qa/native-mv/local-app/replay_registered_mv_qa.py capture \
  --serial "$device" --apk "$apk" --apk-sha256 "$apk_sha" \
  --output "$private/initialized"

# Build the registration locally using "$private/initialized" as the source.
# The builder writes "$private/fixture/registration.json" and its app-owned inputs.

python -B qa/native-mv/local-app/replay_registered_mv_qa.py verify \
  --serial "$device" --apk "$apk" --apk-sha256 "$apk_sha" \
  --fixture "$private/fixture" \
  --metrics "$public/registered-mv.json"
```

Use an interpreter with the same WebSocket client as the existing Android editor QA. The receiver requires root ADB on a disposable ARM64 device and the isolated original worker. The initializer captures the installed GL SQLite files and the signed donor stage preset. Generate the registration from that capture, since unpacking an APK directly does not reproduce the initialized SQLite bytes.

The fixture directory contains:

- `registration.json` emitted by the registered MV builder, including selection, source catalog digests, managed pack digests, and duration.
- `assets/db/gl/` with the complete captured catalog inventory and the intended registration changes.
- `assets/stages/<nativeDifficultyId>.json` for the new registration.
- `static/mvstudio_*` packs named in the receipt, and the `native-stage-motion/<assetId>.bin` sidecar if specified.

The verify step compares the captured baseline to the actual device, stages the declared files while the app is stopped, and imports the registered song through the real editor controls. It checks the original surface's first frame, Unity's loaded timeline and stage, the selected costume, and the installed and cached managed packs. It matches the director and audio clocks near the beginning, then resumes and measures both clocks advancing in the final seconds. If present, the stage-motion sidecar must hash correctly and bind in Unity.

Use `--witnesses "$private/witnesses.json"` to require extra assertions. The optional fields are an expected positive `meshVertices` count, the exact ordered `materialTextureWidths` array, and `"camera": true` for two passive Game camera pose samples against the imported camera track. Enable the corresponding native bridge observations before requesting them.

Upload only `registered-mv.json` as the workflow artifact. It contains metrics and fixed failure phases. It contains no footage, raw log output, file hashes, or source references. Keep the normal raw-evidence upload disabled for this mode and clear the temporary input directory when the job exits. A retry uses a new Redroid data directory and captures a fresh baseline.
