# Same-member MV QA (GL client, QA branch only)

Reproduces the report "Susume (0340, live 93002) loads forever when the same member in the
same costume is in two Custom MV slots" in the client the user plays, and runs controls.

Route: workflow `verify-signed10-stage-picker.yml`, input `song=0340-same-member`, job
`same-member`. It is the standalone GL route of elichika c6b459dd (Redroid ARM64, host Go
Elichika, OCR + Frida navigation with ordinary taps) with these changes:

- client: LLAS_GL_FOVMOD_2026.12.08.2.apk (release sifas-client-v2026.12.08.2), pinned by
  sha256 and signer in `scenarios.json`;
- server: Elichika b93556c0 (2026.12.08.3 source). a31ca699 and 9fa57396 refuse the R18
  pack ("Unexpected GL table in asset_a_en.db": the jacket `texture` table);
- `install_pack.py` installs the pinned pack with the server's own `mv_song_pack.install_package`;
- `seed_custom_mv_deck.go` stores the Custom deck with the server's own
  `user_live_mv.SetLiveMvDeck` (the /liveMv/saveDeck path) before the server starts;
- `prepare_same_member.py` lets the deck gate select the Custom tab, arms a managed-exception
  counter before Play, and replaces the 0540 playback checks with `same_member_watch.py`.

Scenarios (one runner each, `fail-fast: false`):

| scenario | live | deck | slots (position, member, suit) |
|---|---|---|---|
| susume-dup (report) | 93002 | Custom | (1, Honoka, 100011001) (2, Honoka, 100011001) (3, Kotori, 100031001) |
| stock-dup (control A) | 10015 | Custom | same as susume-dup |
| susume-custom (control B) | 93002 | Custom | (1, Umi, 100041001) (2, Honoka, 100011001) (3, Kotori, 100031001) |
| susume-original (control B2) | 93002 | Original | not seeded |

The watcher only observes after the ordinary Play tap. Loaded = LiveMv scene, director time
advanced 2 s and music playing; the load limit is 180 s, then 30 s of playback. It records
screenshots, loading flags, the director's bound members, per-member material instance IDs,
managed exception constructors (type, message, libil2cpp offsets), the logcat ring and the
server requests after Play. The whole-run device log (`logcat -v epoch`) and
`fovmod_status.txt` are collected by `run_same_member.sh`.

Evidence is sealed with CMS to `.github/qa/0510-review/recipient.pem` as artifact
`sealed-same-member-<scenario>`. The synthetic account password is never collected.
Packs arrive through the f6d6c08b single-use relay: lanes `<attempt>01` (susume-dup),
`<attempt>02` (susume-custom), `<attempt>03` (susume-original).

Offline check: `python3 -B test_same_member_watch.py`.
