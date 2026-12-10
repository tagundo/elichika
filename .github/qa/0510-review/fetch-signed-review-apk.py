"""Verify and read an exact official Android build from the trusted signer."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import shutil
import subprocess
from zipfile import ZipFile


REPO = "tagundo/elichika"
BRANCH = "codex/sifac-conversion-review-android"
# Exact official builds this QA may read, each with the branch its run was dispatched on. The second is the
# lineage test APK 2026.12.10.2 (codex/sifac-monitor-source-sampling ec7e4a3d, retired-costume deck repair
# 39ef6a80), the first installer that accepts 0540 R29 and 0550 R6.
BUILDS = {(48078307559, "b93556c0c63979b7af59994804dedb73bcda3b49"): BRANCH,
          (48464254530, "ec7e4a3d9d239010dccacd81bab5f815e8a31fa3"): "codex/sifac-monitor-source-sampling"}
SIGNER = "fed020601692d2e759286831ad229f0c8e4562a8e90f9067d7472fa5fc99f930"
APK = "elichika-original-mv-release-apk"
EVIDENCE = "native-arm64-original-mv-evidence"
STARTUP = "original-mv-release-candidate / native-startup"
PREVIOUS_INPUT_STEP = "Verify that the previous editor APK used the same app inputs"
REUSED_CANDIDATE = (48078307559, "b93556c0c63979b7af59994804dedb73bcda3b49")
HOST_RUN = 48070870067
HOST_HEAD = "ec62767d6a098232dc564a9125b80571aeb51ead"
HOST_NAME = "elichika-release-apk"
HOST_ARTIFACT = 16174042552
HOST_BYTES = 283058292
HOST_DIGEST = "sha256:4ff08dc168a7dddcba368d52e8599de609fae9ce2fdff6d7195a17cd3f319a99"
# Byte-identical copy of the 7-day signing evidence (expires 2026-12-15T14:14:32Z),
# archived in SIFAS-Client codex/handoff-2026-12-08-backup @ d125768.
ARCHIVED_EVIDENCE = {REUSED_CANDIDATE: (16176601409, 24305,
                     "sha256:fcf855897d82b37058df8760fb39101b8453d33277fcc2978ce773df088a87d4")}
ARCHIVE_DIR = Path(__file__).resolve().with_name("archived-evidence")
STEPS = {
    "Compose and sign the original MV runtime candidate",
    "Verify and launch the exact nondebuggable Android release candidate",
    "Retain only the tested exact Android production candidate",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def api(endpoint):
    return json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/actions/{endpoint}"], timeout=30,
        stderr=subprocess.DEVNULL,
    ))


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def receipt(archive, member):
    info = archive.getinfo(member)
    require(0 < info.file_size <= 1 << 20, "Invalid signed build receipt size")
    return json.loads(archive.read(info))


def official_run(run, run_id, head, branch=BRANCH):
    return (run["id"] == run_id and run["head_sha"] == head and run["head_branch"] == branch
            and run["workflow_id"] == 304034635 and run["path"] == ".github/workflows/android.yml"
            and run["event"] == "workflow_dispatch"
            and all(run[key]["full_name"] == REPO and run[key]["private"] is False
                    for key in ("repository", "head_repository")))


def completed_job(jobs, name, head):
    matches = [job for job in jobs if job["name"] == name]
    require(len(matches) == 1 and matches[0]["head_sha"] == head and matches[0]["conclusion"] == "success",
            f"Required build provenance job did not succeed: {name}")
    return matches[0]


def successful_steps(job):
    return {step["name"] for step in job["steps"] if step["conclusion"] == "success"}


def verify_host_reuse(jobs, startup):
    statuses = {job["name"]: job["conclusion"] for job in jobs}
    require(statuses.get("build") == statuses.get("apk-audit") == "skipped"
            and PREVIOUS_INPUT_STEP in successful_steps(startup),
            "The signer did not successfully validate reuse of the existing editor host")

    host_run = api(f"runs/{HOST_RUN}")
    require(official_run(host_run, HOST_RUN, HOST_HEAD)
            and (host_run["status"] == "in_progress"
                 or (host_run["status"], host_run["conclusion"]) == ("completed", "success")),
            "The exact previous official host source is unavailable or its workflow failed")
    host_jobs = api(f"runs/{HOST_RUN}/jobs?per_page=100")["jobs"]
    host_build = completed_job(host_jobs, "build", HOST_HEAD)
    host_audit = completed_job(host_jobs, "apk-audit / audit", HOST_HEAD)
    require("Upload release APK" in successful_steps(host_build)
            and "Upload compact audit evidence" in successful_steps(host_audit),
            "The previous official release APK or its independent audit was not retained")

    artifact = api(f"artifacts/{HOST_ARTIFACT}")
    upstream = artifact["workflow_run"]
    require(artifact["id"] == HOST_ARTIFACT and artifact["name"] == HOST_NAME and artifact["expired"] is False
            and artifact["digest"] == HOST_DIGEST and artifact["size_in_bytes"] == HOST_BYTES
            and upstream["id"] == HOST_RUN and upstream["head_sha"] == HOST_HEAD,
            "The existing host APK artifact does not match the pinned producer, size and digest")
    return {"run": HOST_RUN, "head": HOST_HEAD, "name": HOST_NAME, "id": HOST_ARTIFACT,
            "digest": HOST_DIGEST, "sizeInBytes": HOST_BYTES, "auditJob": host_audit["id"],
            "currentCompatibilityStep": PREVIOUS_INPUT_STEP, "currentStartupJob": startup["id"]}


def fetch_artifact(run, head, name, destination, limit):
    matches = [item for item in run["artifacts"] if item["name"] == name and item["expired"] is False]
    require(len(matches) == 1, "Missing or duplicate producer artifact")
    item = matches[0]
    artifact = api(f'artifacts/{item["id"]}')
    subject = artifact["workflow_run"]
    require(
        subject["id"] == head.id and subject["head_sha"] == head.sha
        and all(artifact[key] == item[key] for key in ("name", "digest", "size_in_bytes", "expired"))
        and type(item["size_in_bytes"]) is int and 0 < item["size_in_bytes"] <= limit
        and isinstance(item["digest"], str) and re.fullmatch(r"sha256:[0-9a-f]{64}", item["digest"]),
        "Artifact metadata differs from the exact producer",
    )
    with destination.open("xb") as output:
        subprocess.run(
            ["gh", "api", f'repos/{REPO}/actions/artifacts/{item["id"]}/zip'],
            stdout=output, stderr=subprocess.DEVNULL, check=True, timeout=180,
        )
    require(destination.stat().st_size == item["size_in_bytes"]
            and sha256(destination) == item["digest"][7:], "Artifact length or digest differs")
    return {"id": item["id"], "digest": item["digest"]}


def verify(args):
    require(args.id > 0 and re.fullmatch(r"[0-9a-f]{40}", args.sha), "Invalid producer run or source")
    branch = BUILDS.get((args.id, args.sha))
    require(branch is not None, "The producer run and source are not a pinned official build")
    run = api(f"runs/{args.id}")
    require(
        official_run(run, args.id, args.sha, branch)
        and (run["status"] == "in_progress" or (run["status"], run["conclusion"]) == ("completed", "success")),
        "Exact official signing run has not succeeded",
    )
    jobs = api(f"runs/{args.id}/jobs?per_page=100")["jobs"]
    startup = completed_job(jobs, STARTUP, args.sha)
    require(STEPS <= successful_steps(startup), "Official signing, native smoke or exact artifact step did not succeed")
    reused_host = None
    if (args.id, args.sha) == REUSED_CANDIDATE:
        reused_host = verify_host_reuse(jobs, startup)
    else:
        completed_job(jobs, "build", args.sha)
        completed_job(jobs, "apk-audit / audit", args.sha)
    artifacts = api(f"runs/{args.id}/artifacts?per_page=100")
    evidence = args.output / "signing-evidence.zip"
    apk_zip = args.output / "signed-apk.zip"
    live = [item for item in artifacts["artifacts"] if item["name"] == EVIDENCE and item["expired"] is False]
    pinned = ARCHIVED_EVIDENCE.get((args.id, args.sha))
    if not live and pinned:
        ident, size, digest = pinned
        listed = [item for item in artifacts["artifacts"] if item["name"] == EVIDENCE]
        require(all(item["id"] == ident and item["size_in_bytes"] == size and item["digest"] == digest
                    for item in listed), "The expired signing evidence differs from the archived pin")
        with (ARCHIVE_DIR / f"{ident}-{EVIDENCE}.zip").open("rb") as source, evidence.open("xb") as output:
            shutil.copyfileobj(source, output)
        require(evidence.stat().st_size == size and sha256(evidence) == digest[7:],
                "Archived signing evidence length or digest differs")
        evidence_artifact = {"id": ident, "digest": digest, "archived": True}
    else:
        evidence_artifact = fetch_artifact(artifacts, args, EVIDENCE, evidence, 32 << 20)
    with ZipFile(evidence) as archive:
        smoke = receipt(archive, "production-release-smoke.json")
        helper = receipt(archive, "source-diffusion-helper.json")
    apk_hash, helper_hash = smoke["apkSha256"], helper["sha256"]
    require(
        smoke["source"] == args.sha and smoke["certificateSha256"] == SIGNER
        and all(smoke[key] is True for key in ("installedBytesMatch", "nondebuggableManifest",
                                              "privateWorkerOnly", "editorAssetsServed",
                                              "singleFileMVInstallerServed"))
        and smoke["devicePlatform"]["abi"] == "arm64-v8a"
        and all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
                for value in (apk_hash, helper_hash)),
        "Native smoke and diffusion receipts do not identify the exact signed APK",
    )
    apk_artifact = fetch_artifact(artifacts, args, APK, apk_zip, 512 << 20)
    filename = f"elichika-{args.version}.apk"
    apk = args.output / "release.apk"
    with ZipFile(apk_zip) as archive:
        require(archive.namelist() == [filename] and 0 < archive.getinfo(filename).file_size <= 512 << 20,
                "Unexpected candidate APK member")
        with archive.open(filename) as source, apk.open("xb") as output:
            shutil.copyfileobj(source, output, 1 << 20)
    require(sha256(apk) == apk_hash, "Candidate APK differs from native smoke")
    with ZipFile(apk) as archive:
        helper_info = archive.getinfo("lib/arm64-v8a/libfovmod.so")
        require(0 < helper_info.file_size <= 32 << 20, "Unexpected ARM64 helper size")
        with archive.open(helper_info) as source:
            require(file_digest(source, "sha256").hexdigest() == helper_hash,
                    "Candidate APK differs from the compiled diffusion helper")
    (args.output / "apk.sha").write_text(apk_hash + "\n")
    (args.output / "signed-input.json").write_text(json.dumps({
        "run": args.id, "head": args.sha, "apkSha256": apk_hash, "helperSha256": helper_hash,
        "certificateSha256": SIGNER, "artifacts": {APK: apk_artifact, EVIDENCE: evidence_artifact},
        **({"reusedHost": reused_host} if reused_host else {}),
    }, indent=2) + "\n")
    evidence.unlink()
    apk_zip.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--id", type=int, required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, required=True)
    verify(parser.parse_args())
