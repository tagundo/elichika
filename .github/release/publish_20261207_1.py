"""Publish the exact platform artifacts built for the 2026.12.07.1 release."""

from hashlib import file_digest
import json
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
from zipfile import ZipFile


REPO = "tagundo/elichika"
VERSION = "2026.12.07.1"
TAG = f"v{VERSION}"
SOURCE = "9fa573962d7fc1169c85823e31364e9e0679c1f6"
SIGNER = "fed020601692d2e759286831ad229f0c8e4562a8e90f9067d7472fa5fc99f930"
MODULES = ("live_addon_clone", "live_addon_clone_inputs", "live_addon_installer")
FILES = {
    "android": f"elichika-{VERSION}.apk",
    "macos": f"Elichika-{VERSION}-AppleSilicon.app.zip",
    "ios": f"Elichika-SIFAS-GL-{VERSION}-UNTESTED-iPhone-iPad.ipa",
}
BRANCHES = {"android": "codex/release-20261207.1-verified", "macos": "codex/release-20261207.1-verified",
            "ios": "codex/ios-unified-release-20261207.1-verified"}
WORKFLOWS = {"android": "android.yml", "macos": "macos.yml", "ios": "ios-unified-exact-release.yml"}
REQUIRED_JOBS = {
    "android": {"build", "android-upgrade / android", "native-compatibility / native-16k",
                "original-mv-release-candidate / native-startup"},
    "macos": {"apple-silicon"},
    "ios": {"candidate / apple-sdk"},
}
CHECKOUT = Path(__file__).resolve().parents[2]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def gh(*args, **kwargs):
    return subprocess.run(["gh", *args], check=True, **kwargs)


def api(endpoint):
    path = f"repos/{REPO}/{endpoint}"
    return json.loads(gh("api", path, capture_output=True).stdout)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def download(endpoint, destination, record):
    with destination.open("xb") as stream:
        gh("api", "-H", "Accept: application/vnd.github+json", f"repos/{REPO}/{endpoint}", stdout=stream)
    require(destination.stat().st_size == record["size_in_bytes"] and
            f"sha256:{digest(destination)}" == record["digest"], f"GitHub download does not match {record['name']}.")


def artifact(run_id, head, name, work):
    entries = api(f"actions/runs/{run_id}/artifacts?per_page=100")["artifacts"]
    matches = [item for item in entries if item["name"] == name and not item["expired"]]
    require(len(matches) == 1, f"Run {run_id} must expose one current artifact named {name}.")
    item = matches[0]
    require(item["workflow_run"]["id"] == run_id and item["workflow_run"]["head_sha"] == head
            and 0 < item["size_in_bytes"] < 2**30 and re.fullmatch(r"sha256:[0-9a-f]{64}", item["digest"]),
            f"Artifact {name} has the wrong producer or invalid metadata.")
    destination = work / f"artifact-{item['id']}.zip"
    download(f"actions/artifacts/{item['id']}/zip", destination, item)
    return destination


def producer(kind, plan):
    run_id = plan["id"]
    run = api(f"actions/runs/{run_id}")
    expected_event = "push" if kind == "ios" else "workflow_dispatch"
    require(all(run[field]["full_name"] == REPO for field in ("repository", "head_repository"))
            and run["head_branch"] == BRANCHES[kind] and run["head_sha"] == plan["head"]
            and run["path"] == f".github/workflows/{WORKFLOWS[kind]}" and run["event"] == expected_event
            and run["status"] == "completed" and run["conclusion"] == "success", f"The exact {kind} build did not pass.")
    if kind in ("android", "macos"):
        require(plan["head"] == SOURCE, f"The {kind} producer checkout differs from the release source.")
    else:
        difference = api(f"compare/{SOURCE}...{plan['head']}")
        require(difference["status"] == "ahead"
                and {entry["filename"] for entry in difference["files"]} == {
                    ".github/workflows/ios-unified-exact-release.yml", ".github/workflows/ios-unified.yml"},
                "The iOS dispatcher changes more than workflow code.")
    attempt = run["run_attempt"]
    jobs = api(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")["jobs"]
    passed = {job["name"] for job in jobs if job["conclusion"] == "success"}
    require(REQUIRED_JOBS[kind] <= passed, f"{kind} verification jobs are missing or failed.")
    return attempt


def small_file(archive, name, *, basename=False):
    items = [item for item in archive.infolist()
             if (Path(item.filename).name if basename else item.filename) == name]
    require(len(items) == 1 and 0 < items[0].file_size < 2**20, f"Missing or invalid receipt file {name}.")
    return archive.read(items[0])


def extract_installable(archive, target):
    items = [item for item in archive.infolist() if item.filename == target.name]
    require(len(items) == 1 and 0 < items[0].file_size < 2**30, f"Artifact lacks the expected {target.name}.")
    with archive.open(items[0]) as source, target.open("xb") as output:
        shutil.copyfileobj(source, output, length=256 << 10)
    require(target.stat().st_size == items[0].file_size, "Truncated platform package.")
    return {"name": target.name, "bytes": target.stat().st_size, "sha256": digest(target)}


def validate_android(target, binary, evidence):
    cert = subprocess.check_output(["apksigner", "verify", "--print-certs", target], text=True)
    require(re.findall(r"^Signer #\d+ certificate SHA-256 digest: ([0-9a-f]+)$", cert, re.M) == [SIGNER],
            "The Android APK is missing its official update signature.")
    badging = subprocess.check_output(["aapt", "dump", "badging", target], text=True)
    require(badging.startswith(f"package: name='com.tagundo.elichika' versionCode='2026120701' versionName='{VERSION}'")
            and "\napplication-debuggable" not in badging, "Wrong Android application, version or debug status.")
    smoke = json.loads(small_file(evidence, "production-release-smoke.json", basename=True))
    flags = ("installedBytesMatch", "nondebuggableManifest", "privateWorkerOnly", "editorAssetsServed",
             "singleFileMVInstallerServed")
    require(smoke["source"] == SOURCE and smoke["apkSha256"] == binary["sha256"]
            and smoke["certificateSha256"] == SIGNER and smoke["devicePlatform"]["abi"] == "arm64-v8a"
            and all(smoke.get(flag) is True for flag in flags), "The exact signed Android smoke verification did not pass.")
    payload = json.loads(small_file(evidence, "production-signed-payload.json", basename=True))
    require(payload["status"] == "VERIFIED", "The signed Android payload check did not pass.")
    with ZipFile(target) as apk, apk.open("assets/chaquopy/app.imy") as files, ZipFile(files) as python:
        members = set(python.namelist())
        require(all(any(name + suffix in members for suffix in (".py", ".pyc")) for name in MODULES),
                "The signed APK is missing a Live Addon module.")


def validate_python(archive, path):
    for name in (*(f"{name}.py" for name in MODULES), "adminui/tools/installers.py", "adminui/tools/registry.py"):
        require(small_file(archive, f"{path}/{name}") == (CHECKOUT / name).read_bytes(),
                f"Packaged Live Addon source differs at {name}.")


def validate_mac(target, binary, evidence):
    bundle = json.loads(small_file(evidence, "bundle-after-relaunch.json", basename=True))
    package = json.loads(small_file(evidence, "app-archive.json", basename=True))
    smoke = json.loads(small_file(evidence, "host-diagnostic-summary.json", basename=True))
    require(package == binary and bundle["version"] == VERSION and bundle["architectures"] == ["arm64"]
            and bundle["status"] == "PASS_SELF_CONTAINED_SIGNED_BUNDLE" and bundle["signature"] == "ad-hoc"
            and bundle["notarized"] is False and bundle["source"]["parent_commit"] == SOURCE,
            "The Mac archive does not match the validated relaunched app.")
    require(smoke["status"] == "ORIGINAL_GATE_RESULT_UNCHANGED" and smoke["original_exit_code"] == 0
            and smoke["same_gate_bytes_after"] is True, "The Mac relocation and relaunch gate did not pass.")
    with ZipFile(target) as archive:
        plist = plistlib.loads(small_file(archive, "Elichika.app/Contents/Info.plist"))
        require(plist["ElichikaReleaseVersion"] == VERSION and plist["CFBundleVersion"] == "2612.7.1",
                "The Mac app version differs from this release.")
        validate_python(archive, "Elichika.app/Contents/Resources/python-app")


def validate_ios(target, binary, evidence, package):
    receipt = json.loads(small_file(package, "candidate-manifest.json"))
    proof = json.loads(small_file(evidence, "result.json"))
    require(receipt["IPA"] == binary == proof["IPA"] and receipt["source"]["source_sha"] == SOURCE
            and receipt["version"]["canonical"] == VERSION and receipt["codesign_strict_deep_verified"] is True
            and receipt["SideStore_user_resigning_required"] is True
            and receipt["physical_iPhone_iPad_gameplay_tested"] is False and proof["actual_phone_gameplay_verified"] is False
            and proof["status"] == "PASS_FRESH_PARITY_SIMULATOR_DEVICE_PACKAGE_AND_BOTH_MAC_NATIVE_PROFILES",
            "The IPA does not match the exact-source package and Simulator verification.")
    with ZipFile(target) as archive:
        plist = plistlib.loads(small_file(archive, "Payload/global.app/Info.plist"))
        require(plist["ElichikaUnifiedBuildVersion"] == VERSION and plist["CFBundleVersion"] == "2612.07.1",
                "The IPA app version differs from this release.")
        validate_python(archive, "Payload/global.app/ElichikaResources/python-app")


def verify_platform(kind, plan, work):
    attempt = producer(kind, plan)
    definitions = {
        "android": ("elichika-original-mv-release-apk", "native-arm64-original-mv-evidence"),
        "macos": ("elichika-macos-apple-silicon", "elichika-macos-evidence"),
        "ios": (f"elichika-sifas-ios-UNTESTED-{SOURCE}", f"elichika-ios-full-candidate-evidence-{SOURCE}-{attempt}"),
    }
    package_name, evidence_name = definitions[kind]
    package_path = artifact(plan["id"], plan["head"], package_name, work)
    evidence_path = artifact(plan["id"], plan["head"], evidence_name, work)
    target = work / FILES[kind]
    with ZipFile(package_path) as package, ZipFile(evidence_path) as evidence:
        binary = extract_installable(package, target)
        if kind in {"macos", "ios"}:
            require(small_file(package, "SHA256SUMS").split() == [binary["sha256"].encode(), target.name.encode()],
                    f"The {kind} package SHA256SUMS does not match the installable.")
        if kind == "android":
            validate_android(target, binary, evidence)
        elif kind == "macos":
            validate_mac(target, binary, evidence)
        else:
            validate_ios(target, binary, evidence, package)
    for archive_path in (package_path, evidence_path):
        archive_path.unlink()
    print(f"Verified {kind}: {binary['sha256']}", flush=True)
    return binary


def verify_assets(release, files):
    expected = {item["name"]: (item["bytes"], f"sha256:{item['sha256']}") for item in files}
    actual = {item["name"]: (item["size"], item["digest"]) for item in release["assets"] if item["state"] == "uploaded"}
    require(len(release["assets"]) == len(expected) and actual == expected, "Published assets differ from verified files.")


def publish(work, notes, files):
    existing = [release for release in api("releases?per_page=100") if release["tag_name"] == TAG]
    ref = subprocess.run(["gh", "api", f"repos/{REPO}/git/ref/tags/{TAG}"], capture_output=True, text=True)
    if ref.returncode == 0:
        require(json.loads(ref.stdout)["object"]["sha"] == SOURCE, "The existing release tag points to another commit.")
    else:
        require("HTTP 404" in ref.stderr, "Could not verify whether the release tag already exists.")
    if not existing:
        gh("release", "create", TAG, "--repo", REPO, "--target", SOURCE, "--draft", "--title", f"Elichika {VERSION}",
           "--notes-file", str(notes))
    draft = next(release for release in api("releases?per_page=100") if release["tag_name"] == TAG)
    require(draft["target_commitish"] == SOURCE and draft["body"].strip() == notes.read_text().strip(),
            "Unexpected release source or notes.")
    if not draft["draft"]:
        require(ref.returncode == 0 and not draft["prerelease"], "Unexpected published release state.")
        verify_assets(draft, files)
        return draft["html_url"]
    by_name = {item["name"]: item for item in files}
    existing_names = set()
    for item in draft["assets"]:
        name = item["name"]
        require(name in by_name and item["state"] == "uploaded" and item["size"] == by_name[name]["bytes"]
                and item["digest"] == f"sha256:{by_name[name]['sha256']}", "An existing draft asset differs.")
        existing_names.add(name)
    missing = [str(work / name) for name in by_name if name not in existing_names]
    if missing:
        gh("release", "upload", TAG, *missing, "--repo", REPO)
        draft = api(f"releases/{draft['id']}")
    verify_assets(draft, files)
    gh("release", "edit", TAG, "--repo", REPO, "--draft=false", "--latest")
    release = api(f"releases/tags/{TAG}")
    require(release["id"] == draft["id"] and release["draft"] is False and release["prerelease"] is False
            and api(f"git/ref/tags/{TAG}")["object"]["sha"] == SOURCE, "Published release tag differs from the app source.")
    verify_assets(release, files)
    return release["html_url"]


def main(manifest, work):
    release = json.loads(manifest.read_text())
    require(set(release) == set(FILES), "All three platform builds are required.")
    work.mkdir()
    files = [verify_platform(kind, release[kind], work) for kind in FILES]
    sums = work / "SHA256SUMS"
    sums.write_text("".join(f"{item['sha256']}  {item['name']}\n" for item in files))
    files.append({"name": sums.name, "bytes": sums.stat().st_size, "sha256": digest(sums)})
    receipt = {"release": TAG, "source": SOURCE, "producers": release, "assets": files}
    result = work / "receipt.json"
    result.write_text(json.dumps(receipt, indent=2) + "\n")
    receipt["url"] = publish(work, manifest.with_suffix(".md"), files)
    result.write_text(json.dumps(receipt, indent=2) + "\n")
    print(receipt["url"], flush=True)


if __name__ == "__main__":
    main(*(Path(argument) for argument in sys.argv[1:]))
