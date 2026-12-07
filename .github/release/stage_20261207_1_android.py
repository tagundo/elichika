"""Attach the validated Android build without publishing the combined release."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import publish_20261207_1 as release


RUN = 47730278582
APK_SHA = "063d07c13a13f05bb34b1e4ca457bb071ec23fecf76873688352c5f7cae63e89"


def main(parent):
    run = release.api(f"actions/runs/{RUN}")
    release.require(run["head_sha"] == release.SOURCE and run["event"] == "workflow_dispatch"
                    and run["path"] == ".github/workflows/android.yml", "Unexpected Android build source.")
    jobs = release.api(f"actions/runs/{RUN}/attempts/{run['run_attempt']}/jobs?per_page=100")["jobs"]
    passed = {job["name"] for job in jobs if job["conclusion"] == "success"}
    release.require({"build", "android-upgrade / android", "apk-audit / audit",
                     "original-mv-release-candidate / native-startup"} <= passed,
                    "Android build, upgrade, audit and native smoke must pass before staging.")
    draft, = [entry for entry in release.api("releases?per_page=100") if entry["tag_name"] == release.TAG]
    notes = Path(__file__).with_name("20261207-1.md").read_text()
    release.require(draft["draft"] and draft["target_commitish"] == release.SOURCE
                    and draft["body"].strip() == notes.strip(), "Unexpected release draft.")
    with TemporaryDirectory(dir=parent) as folder:
        work = Path(folder)
        signed = release.artifact(RUN, release.SOURCE, "elichika-original-mv-release-apk", work)
        smoke = release.artifact(RUN, release.SOURCE, "native-arm64-original-mv-evidence", work)
        target = work / release.FILES["android"]
        with ZipFile(signed) as package, ZipFile(smoke) as evidence:
            binary = release.extract_installable(package, target)
            release.require(binary["sha256"] == APK_SHA, "Unexpected signed APK checksum.")
            release.validate_android(target, binary, evidence)
        if not any(asset["name"] == target.name for asset in draft["assets"]):
            release.gh("release", "upload", release.TAG, str(target), "--repo", release.REPO)
        draft = release.api(f"releases/{draft['id']}")
        uploaded, = [asset for asset in draft["assets"] if asset["name"] == target.name]
        release.require(draft["draft"] and uploaded["state"] == "uploaded" and uploaded["size"] == binary["bytes"]
                        and uploaded["digest"] == f"sha256:{APK_SHA}", "Uploaded APK differs from the verified source.")
        print(json.dumps({"draft": draft["html_url"], "asset": uploaded["browser_download_url"],
                          "assetId": uploaded["id"], "sha256": APK_SHA}))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
