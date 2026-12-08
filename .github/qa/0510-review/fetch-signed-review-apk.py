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
SIGNER = "fed020601692d2e759286831ad229f0c8e4562a8e90f9067d7472fa5fc99f930"
APK = "elichika-original-mv-release-apk"
EVIDENCE = "native-arm64-original-mv-evidence"
STARTUP = "original-mv-release-candidate / native-startup"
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
    run = api(f"runs/{args.id}")
    require(
        run["id"] == args.id and run["head_sha"] == args.sha and run["head_branch"] == BRANCH
        and run["workflow_id"] == 304034635 and run["path"] == ".github/workflows/android.yml"
        and run["event"] == "workflow_dispatch"
        and (run["status"] == "in_progress" or (run["status"], run["conclusion"]) == ("completed", "success"))
        and all(run[key]["full_name"] == REPO and run[key]["private"] is False
                for key in ("repository", "head_repository")),
        "Exact official signing run has not succeeded",
    )
    jobs = api(f"runs/{args.id}/jobs?per_page=100")["jobs"]
    successful = {job["name"] for job in jobs if job["conclusion"] == "success"}
    require({"build", "apk-audit / audit"} <= successful, "Host APK build or audit did not succeed")
    signed = [job for job in jobs if job["name"] == STARTUP]
    require(
        len(signed) == 1 and signed[0]["conclusion"] == "success"
        and STEPS <= {step["name"] for step in signed[0]["steps"] if step["conclusion"] == "success"},
        "Official signing, native smoke or exact artifact step did not succeed",
    )
    artifacts = api(f"runs/{args.id}/artifacts?per_page=100")
    evidence = args.output / "signing-evidence.zip"
    apk_zip = args.output / "signed-apk.zip"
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
