# Batched device check (song=batch)

One dispatch of `.github/workflows/verify-signed10-stage-picker.yml` checks every pack of the batch head H.

## Inputs

- `song=batch`.
- `batch_manifest`: compact JSON written by the owner's `batch_preflight.py`. Schema `elichika.batch-device-qa/1`:
  `{schema, head, lanes{NN:{job,role,sha256,bytes}}, jobs{job:[NN]}}`.
  Steps read it only from the `BATCH_MANIFEST` environment variable, never from a `run:` line.
- `jobs` (optional): a comma list of job keys, so a fix run re-runs only the failed jobs.

The single-song inputs (`package_sha256`, `package_bytes`) must stay empty in batch mode.

Pack, suits-archive and predecessor pins are not committed: they arrive in the manifest. The pins that change
once per batch are in `batch.json`:

- `lineageBase`;
- `signedApk` (the APK built at H);
- `standalone`;
- `client` (base commit, allow-list, depth);
- one hook per check.

## Jobs

| Workflow job | Runner | What it does |
|---|---|---|
| `batch-plan` | x86 | `batch_lanes.py self-test`, then `plan`: whole-manifest check, the job subset, fail-closed hooks, pending profile pins, and that the `signedApk` head equals the manifest head. |
| `batch-client` | x86 | Checks out H (fetch-depth 60) and runs the libfovmod host tests. Then `build_clients.py` in batch mode: the base is `e7351c18`, only `sifas-client/ci/sifas_mv_export/android/` and `source-lock-MV.json` may differ from it, and the base must be at most 59 commits below H. The result is one batch client with a one-run key. |
| `batch-original` | ARM64 matrix | Route O: the signed Elichika APK on Redroid. Runs `verify-signed-nodescale.py --batch-pins`. |
| `batch-gl` | ARM64 matrix | Route G: the GL client, the Go server at H, and standalone `c6b459dd`. Runs `run_same_member.sh` or `run_member_lighting.sh` with `QA_BATCH=1`. |
| `batch-stored` | x86 | G6, route R. A TODO stub that fails closed. |

Every job writes `batch-result.json` with `batch_result.py write`, seals its evidence to
`0510-review/recipient.pem`, and uploads `sealed-batch-<job>-attempt<N>` with 3-day retention.
The owner opens the sealed artifacts and prints one table with `batch_result.py table`.

`batch-client` uploads `batch-client-attempt<N>` and exports N as its `attempt` output. `batch-gl` downloads the
artifact by that output, not by its own attempt: "Re-run failed jobs" does not re-run a successful `batch-client`,
so the client comes from the attempt that built it. A fresh dispatch with `jobs=<failed>` also works.

The job, lane and role table is `JOBS` in `batch_lanes.py`:

- 15 jobs and 22 lanes;
- lane 03 (the R17 predecessor for 0510) is reserved and unused, because check C1u is deferred;
- G7a, G7b and G7c are the same-member jobs for the solo songs 0510, 0540 and 0550. They follow the standing rule
  that the same character in the same costume in two slots must load and play.

## Per-check statuses

`batch_result.py` gives each check of a job one status:

- **PASS**: an automated gate passed.
- **RECORDED**: the evidence for owner review was captured, for example frames at the check's stage cues.
- **FAIL**: the gate or its evidence says no.
- **INCONCLUSIVE**: the data the gate needs was not recorded.
- **SKIPPED**: the hook is deferred, or route G cannot observe the check.

A job passes only when none of its checks is FAIL or INCONCLUSIVE.

Route G gates:

- **C11** (same member in two slots) needs all of these:
  - the run is LOADED_AND_PLAYING;
  - the watcher's `directorMatchesExpected` is true;
  - the expected deck has one member and suit in two or more positions;
  - while playing, each of those positions has its own member root with renderers (`materialsPlaying`).

  A false comparison or a missing, extra or shared root is FAIL. A missing comparison or snapshot is INCONCLUSIVE.
- **C4** (Susume centre) needs `directorMatchesExpected` and the install receipt's formation
  (`install-pack.json`):
  - exactly one `is_center` row, at `x_2d` 0;
  - the other positions' `x_2d` symmetric about 0;
  - the same positions as the deck.

  Which side is +`x_2d` stays an owner-review item in the frames.
- **Stage checks** (C1, C3a, C3b, C3c, C3e) on a G job are SKIPPED as "not observable on route G". The GL
  watcher plays about 30 s after load and takes no frame at a stage cue. Route O reads those frames.

## Fail-closed hooks

A required check whose hook is not `ready` stops `batch-plan`. The open hooks are:

- **C3a**: E3, Elichika engine-option consumption.
- **C3b**: ModTools kind-3 fade-tail sampling.
- **C3c**: the ModTools frame-0 window end.
- **C3f and C8**: the G6 route-R job, its fixture, and the QA-only opt-in for stored takes.

`batch-plan` also stops on route-O stage cues:

- a ready check with a null cue in a selected O job's profile (the verifier refuses the same case on the device);
- a ready stage check that no cue serves.

The C3a cues:

- **0540-edited**: C3a is served by the held cue 79.2, listed again as a stage cue.
- **0340-edited**: an explicit null C3a cue. It stays null until a cue is derived from the pack rebuilt at H, or
  the maintainer drops C3a from O4.

The `0510-edited` profile is `pending` until the Maki 400063008 edited Mod ZIP is made and pinned.

Setting a check to `required: false` defers it. That is a maintainer decision.

## Local checks

```
python3 -I -B .github/qa/batch/batch_lanes.py self-test
python3 -I -B -m unittest discover -s .github/qa/batch -p 'test_batch.py'
actionlint -shellcheck= .github/workflows/verify-signed10-stage-picker.yml
```
