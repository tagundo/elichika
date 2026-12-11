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

The job, lane and role table is `JOBS` in `batch_lanes.py`:

- 15 jobs and 22 lanes;
- lane 03 (the R17 predecessor for 0510) is reserved and unused, because check C1u is deferred;
- G7a, G7b and G7c are the same-member jobs for the solo songs 0510, 0540 and 0550. They follow the standing rule
  that the same character in the same costume in two slots must load and play.

## Fail-closed hooks

A required check whose hook is not `ready` stops `batch-plan`. The open hooks are:

- **C3a**: E3, Elichika engine-option consumption.
- **C3b**: ModTools kind-3 fade-tail sampling.
- **C3c**: the ModTools frame-0 window end. The verifier also refuses a ready check whose stage cue is still null.
- **C3f and C8**: the G6 route-R job, its fixture, and the QA-only opt-in for stored takes.

The `0510-edited` profile is `pending` until the Maki 400063008 edited Mod ZIP is made and pinned.

Setting a check to `required: false` defers it. That is a maintainer decision.

## Local checks

```
python3 -I -B .github/qa/batch/batch_lanes.py self-test
python3 -I -B -m unittest discover -s .github/qa/batch -p 'test_batch.py'
actionlint -shellcheck= .github/workflows/verify-signed10-stage-picker.yml
```
