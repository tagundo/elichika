## SIFAC stage effects in the GL Android client

- MVs whose stage carries SIFAC performer lighting now light the performers with it, as the MV editor preview does.
- SIFAC diffusion (bloom) and depth of field now render in the MVs that include them, as the MV editor preview does.
- Compared with FOVMOD 2026.11.27.1, only the native helper `libfovmod.so` and the version number changed. Every other file in the APK is byte-identical.

## Download

| Edition | Android | Apple Silicon PlayCover |
| --- | --- | --- |
| GL | FOVMOD 2026.12.08.2 | GL Local 2026.11.27.1 (unchanged) |
| JP | FOVMOD 2026.12.03.2 (unchanged) | JP 2026.12.03.2 (unchanged) |

The unchanged packages stay available in [SIFAS Client Update 2026.12.03.2](https://github.com/tagundo/elichika/releases/tag/sifas-client-v2026.12.03.2).

This APK is signed with the same certificate as FOVMOD 2026.11.27.1, so it installs as an update over it and keeps the installed data. The public b25 APKs use a different certificate: if you still use b25, confirm your Elichika login details and back up any local data you need before reinstalling.

## Verification

Use `SHA256SUMS` to verify your download. The APK signature (schemes v1, v2 and v3), the signing certificate and the changed files were checked against FOVMOD 2026.11.27.1.

On a disposable ARM64 Android device, the APK installed as an update over 2026.11.27.1 and as a fresh install. Its FoV settings screen opened, and the game process started with the new `libfovmod.so` loaded and kept running for 90 seconds without a crash, as 2026.11.27.1 does on the same device. That device has no Google Play services, so the game stops at its Google Play services notice there; gameplay and MV playback were outside this verification run.
