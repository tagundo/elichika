# Member-lighting device check (QA only)

Checks the per-member stage performer lighting skip (`android_mv_member_lighting.h`, cherry-picked from
dc0e24b9 and d4ecb9c1) in the GL client on the same-member GL route (Redroid ARM64, host Go Elichika
b93556c0, toolkit c04501f6, standalone c6b459dd, OCR + Frida navigation, ordinary taps).

Workflow `verify-signed10-stage-picker.yml`, song `0340-lighting`:

- `lighting-build` (x86-64) builds `libfovmod.so` twice with the repository's `compile_helper()`
  (NDK 28.2.13676358): once from the base commit pinned in `scenarios.json` and once from this commit.
  The base helper must equal the helper inside the published 2026.12.08.2 APK byte for byte, and this commit
  may differ from the base in `sifas-client/` only by the three lighting files. The "fixed" client is the
  published APK with only that helper replaced, aligned and signed with a one-run key. The receipt
  `clients.json` pins both helpers and the code bytes of `amv_game_get_status` and `amv_game_try_bind_loaded`.
- `lighting-device` (ARM64) runs client {release, fixed} x deck {mixed, stock} on Susume (R19 candidate):
  - `mixed`: position 2 (Honoka) wears the 0550 song-scoped clone suit 1000930011. Its shader light key
    (`0c459dbc2d3142bd`) is not Susume's (`4e0e6f2ed9d7df65`), so it cannot be lit in Susume.
    The other two slots wear stock suits. No member or suit is repeated.
  - `stock`: the pack's own stock suits.

The watcher reads, after the MV loads, the helper's status (whether the lighting hooks were already
installed), arms the bind if they were not (the same call "Export MP4" makes), then reads each member's
materials and shaders at 6 s and 26 s of playback and takes screenshots every 4 s. The device log keeps
every `SIFAS-MV` line. Evidence is sealed to `.github/qa/0510-review/recipient.pem`.

Inputs: `package_*` = Susume R19 candidate, `candidate_*` = 0550 R5. Each pack is sent on its own relay
lane (`scenarios.json` `lanes`, prefixed by the run attempt).
