"""Publish the approved four client assets to the exact existing draft."""

from dataclasses import asdict, dataclass
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile


REPO = "tagundo/elichika"
REPO_ID = 1265017321
BRANCH = "codex/sifas-client-publish-20261203.2"
TAG = "sifas-client-v2026.12.03.2"
TARGET = "a6723c5335a736965b0bd992c4a7b6a2d5b887ea"
DRAFT_ID = 467621731
TITLE = "SIFAS Client Update 2026.12.03.2 — GL and JP"
NOTE_SHA256 = "3bf00fbfdb57b7f3ca4f0b12cef26c2ae0a875d4105ff2c698172709bd464cae"
SUMS_SHA256 = "7ba21752383ad1cca5301cf49db137d2391a2c364f8ebc7eff9a8925020f64bf"
SUMS_NAME = "SHA256SUMS"
API_BASE = f"https://api.github.com/repos/{REPO}/"
UPLOAD_BASE = f"https://uploads.github.com/repos/{REPO}/releases/{DRAFT_ID}/assets"
AUTOMATION_FILES = {
    ".github/workflows/publish-sifas-client-20261203.2.yml",
    ".github/scripts/publish_sifas_client_20261203_2.py",
}


@dataclass(frozen=True)
class Run:
    id: int
    sha: str
    branch: str
    workflow: str
    event: str


@dataclass(frozen=True)
class Artifact:
    run: Run
    id: int
    name: str
    size: int
    digest: str
    file_name: str
    file_size: int
    file_digest: str


GL = Run(47079474135, "65ef154e575c133ada689c5e6c38f1237d54d83f",
         "codex/mv-timeline-events-20261201", ".github/workflows/sifas-client-build.yml", "workflow_dispatch")
JP_ANDROID_RUN = Run(47091941367, "62aed541d3e2cda36145f8817ae142128502f54d",
                     "codex/sifas-client-jp-android-20261203.2", ".github/workflows/sifas-client-build.yml",
                     "workflow_dispatch")
GL_ANDROID = Artifact(
    GL, 15705453464, "sifas-android-gl-fovmod-2026.11.27.1", 79072412,
    "da2838f7cb657996dbbea045aafc959d32cb1242a59a5a4eeef18ca6c1543640",
    "LLAS_GL_FOVMOD_2026.11.27.1.apk", 83715960,
    "cbb589db6c0cad6680c7c1b86d4d423ffa12218a625be480bbcced5d832f0924",
)
JP_ANDROID = Artifact(
    JP_ANDROID_RUN, 15711266860, "sifas-android-jp-fovmod-2026.12.03.2", 75238101,
    "f85f9d4c8873ce9fc3fe7753576380feae1508dea3f31e3410365a438b51c4a3",
    "LLAS_JP_FOVMOD_2026.12.03.2.apk", 79871778,
    "ed25b874a684ed3122c065b50ce972d61746632a5102cd5e9ad10ea894174770",
)
GL_PLAYCOVER = Artifact(
    GL, 15705423746, "sifas-playcover-gl-2026.11.27.1", 63342252,
    "2e48c6203d76b6af67c00d16e97cf69580e641fa4a6c272b8d03dc8b100a5106",
    "SIFAS_GL_Local_3.12.0_PlayCover_2026.11.27.1.ipa", 65158842,
    "1314f4c3b704fb00c246e94907056c970a0620f15010381afb3a32e13168939b",
)
JP_PLAYCOVER_RUN = Run(
    47093533343, "a1eb42a1a0e4a19754414cb9f4e3d5b2bf725801",
    "codex/sifas-client-jp-playcover-ci-20261203.2",
    ".github/workflows/sifas-jp-playcover-artifact-20261203-2.yml", "push",
)
JP_PLAYCOVER = Artifact(
    JP_PLAYCOVER_RUN, 15712586820, "sifas-playcover-jp-2026.12.03.2", 60392734,
    "ad9ad2634d61bd1e324340ca6f05b75e0d230c39ad9c3e7d2f9a88d732d38ffe",
    "SIFAS_JP_3.12.0_PlayCover_2026.12.03.2.ipa", 61913637,
    "33420dc319846a3de5c4ce0fbe5e4dfa4bede09d0d0718f534126437c08806da",
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


OPENER = build_opener(NoRedirect)


def send(url, method="GET", headers=None, data=None, allowed_status=()):
    """GitHub download URLs can contain credentials. Report status without URLs."""
    try:
        return OPENER.open(Request(url, data=data, headers=headers or {}, method=method), timeout=120)
    except HTTPError as exc:
        if exc.code in allowed_status:
            return exc
        code = exc.code
        exc.close()
        raise RuntimeError(f"{method} request returned HTTP {code}") from None
    except URLError as exc:
        reason = type(exc.reason).__name__
        raise RuntimeError(f"{method} request failed ({reason})") from None


def token_headers():
    return {
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def api(path, patch=None, allow_missing=False):
    headers = token_headers()
    if patch is not None:
        headers["Content-Type"] = "application/json"
    data = json.dumps(patch).encode() if patch is not None else None
    with send(API_BASE + path, "PATCH" if patch is not None else "GET", headers, data,
              allowed_status=(404,) if allow_missing else ()) as response:
        return None if response.code == 404 else json.load(response)


def verify_context():
    require(os.environ.get("GITHUB_REPOSITORY") == REPO, "Unexpected automation repository")
    require(os.environ.get("GITHUB_REF") == "refs/heads/" + BRANCH, "Unexpected automation branch")
    require(os.environ.get("GITHUB_EVENT_NAME") == "push", "Expected the reviewed branch push")
    commit = os.environ.get("GITHUB_SHA", "")
    require(re.fullmatch("[0-9a-f]{40}", commit), "Invalid automation revision")
    record = api("commits/" + commit)
    require([p["sha"] for p in record["parents"]] == [TARGET], "Automation must build on the exact release source")
    require({row["filename"] for row in record["files"]} == AUTOMATION_FILES and
            all(row["status"] == "added" for row in record["files"]), "Unexpected automation commit changes")


def verify_run(expected):
    actual = api(f"actions/runs/{expected.id}")
    match = (actual["id"], actual["head_sha"], actual["head_branch"], actual["path"], actual["event"])
    identity = (expected.id, expected.sha, expected.branch, expected.workflow, expected.event)
    require(match == identity, f"Unexpected workflow run identity for {expected.id}")
    require(actual["repository"]["id"] == actual["head_repository"]["id"] == REPO_ID and
            actual["status"] == "completed" and actual["conclusion"] == "success",
            f"Workflow run {expected.id} must finish successfully in the release repository")


def verify_artifact(expected):
    actual = api(f"actions/artifacts/{expected.id}")
    match = (actual["id"], actual["name"], actual["size_in_bytes"], actual["digest"], actual["expired"])
    require(match == (expected.id, expected.name, expected.size, "sha256:" + expected.digest, False),
            f"Unexpected artifact identity for {expected.id}")
    run = actual["workflow_run"]
    require(run["id"] == expected.run.id and run["head_sha"] == expected.run.sha and
            run["head_branch"] == expected.run.branch and run["repository_id"] == run["head_repository_id"] == REPO_ID,
            f"Unexpected artifact provenance for {expected.id}")


def staged_file(source, destination, size, digest):
    received = 0
    computed = sha256()
    with destination.open("xb") as target:
        while block := source.read(1024 * 1024):
            received += len(block)
            require(received <= size, f"Unexpected byte length for {destination.name}")
            computed.update(block)
            target.write(block)
    require(received == size and computed.hexdigest() == digest,
            f"Byte length or SHA-256 mismatch for {destination.name}")


def download(expected, directory):
    archive = directory / f"{expected.id}.zip"
    endpoint = API_BASE + f"actions/artifacts/{expected.id}/zip"
    with send(endpoint, headers=token_headers(), allowed_status=(302,)) as response:
        require(response.code == 302, "Expected an artifact storage redirect")
        location = response.headers["Location"]
    host = urlsplit(location)
    require(host.scheme == "https" and host.netloc == host.hostname and
            re.fullmatch(r"productionresultssa[0-9]+\.blob\.core\.windows\.net", host.netloc),
            "Unexpected GitHub Actions artifact storage origin")
    with send(location) as source:
        staged_file(source, archive, expected.size, expected.digest)
    destination = directory / expected.file_name
    with ZipFile(archive) as zipped:
        entries = [entry for entry in zipped.infolist() if entry.filename == expected.file_name]
        require(len(entries) == 1 and not entries[0].is_dir() and entries[0].file_size == expected.file_size,
                f"Unexpected ZIP entry for {expected.file_name}")
        with zipped.open(entries[0]) as source:
            staged_file(source, destination, expected.file_size, expected.file_digest)
    archive.unlink()
    return destination


def tag_target(allow_missing=False):
    ref = api("git/ref/tags/" + quote(TAG, safe=""), allow_missing=allow_missing)
    if ref is None:
        return None
    obj = ref["object"]
    if obj["type"] == "tag":
        obj = api("git/tags/" + obj["sha"])["object"]
    require((obj["type"], obj["sha"]) == ("commit", TARGET),
            "Tag resolves to an unexpected object")
    return obj["sha"]


def verify_release(release, still_draft):
    require((release["id"], release["tag_name"], release["target_commitish"], release["name"]) ==
            (DRAFT_ID, TAG, TARGET, TITLE), "Unexpected release identity")
    require(release["draft"] is still_draft and release["prerelease"] is False,
            "Unexpected release publication state")
    require(sha256(release["body"].encode()).hexdigest() == NOTE_SHA256, "English release notes were changed")
    require(release["upload_url"] == UPLOAD_BASE + "{?name,label}", "Unexpected upload origin or draft")


def release_assets(expected, still_draft=True, complete=False):
    release = api(f"releases/{DRAFT_ID}")
    verify_release(release, still_draft)
    listed = api(f"releases/{DRAFT_ID}/assets?per_page=100")
    require(len(listed) == len({asset["id"] for asset in listed}) == len({asset["name"] for asset in listed}),
            "Duplicate asset identities")
    present = {asset["name"]: asset for asset in listed}
    require(set(present) <= set(expected), "The release contains an unexpected existing asset")
    require(not complete or set(present) == set(expected), "Missing approved release assets")
    for name, asset in present.items():
        verify_asset(asset, name, *expected[name])
    return release, present


def verify_asset(asset, name, size, digest):
    require((asset["name"], asset["size"], asset["digest"], asset["state"]) ==
            (name, size, "sha256:" + digest, "uploaded"), f"Asset differs from the approved bytes for {name}")


def upload(path, size, digest):
    require(path.stat().st_size == size, f"Staged byte length changed for {path.name}")
    with path.open("rb") as stream:
        require(file_digest(stream, "sha256").hexdigest() == digest, f"Staged hash changed for {path.name}")
        stream.seek(0)
        headers = dict(token_headers(), **{
            "Content-Type": "text/plain" if path.name == SUMS_NAME else "application/octet-stream",
            "Content-Length": str(size),
        })
        with send(UPLOAD_BASE + "?" + urlencode({"name": path.name}), "POST", headers, stream) as response:
            require(response.code == 201, f"Unexpected upload response for {path.name}")
            verify_asset(json.load(response), path.name, size, digest)


def main():
    approved = (GL_ANDROID, JP_ANDROID, GL_PLAYCOVER, JP_PLAYCOVER)
    expected = {a.file_name: (a.file_size, a.file_digest) for a in approved}
    require(len(expected) == 4 and len({a.id for a in approved}) == 4, "Expected four distinct approved artifacts")
    sums = "".join(f"{a.file_digest}  {a.file_name}\n" for a in approved).encode()
    require(sha256(sums).hexdigest() == SUMS_SHA256, "Unexpected combined SHA256SUMS")
    expected[SUMS_NAME] = (len(sums), SUMS_SHA256)
    verify_context()
    release_assets(expected)
    tag_target(allow_missing=True)
    for run in {artifact.run for artifact in approved}:
        verify_run(run)
    for artifact in approved:
        verify_artifact(artifact)
    with TemporaryDirectory(prefix="sifas-approved-", dir=os.environ["RUNNER_TEMP"]) as temp:
        work = Path(temp)
        for artifact in approved:
            download(artifact, work)
        (work / SUMS_NAME).write_bytes(sums)
        # Complete all provenance and file checks before the first mutation.
        release_assets(expected)
        tag_target(allow_missing=True)
        for name, asset in expected.items():
            _, present = release_assets(expected)
            if name not in present:
                upload(work / name, *asset)
        release_assets(expected, complete=True)
        tag_target(allow_missing=True)
        published = api(f"releases/{DRAFT_ID}", patch={"draft": False, "prerelease": False, "make_latest": "false"})
        verify_release(published, still_draft=False)
        release, assets = release_assets(expected, still_draft=False, complete=True)
        tag_target()
    receipt = {
        "release_id": DRAFT_ID, "release_url": release["html_url"], "tag": TAG, "commit": TARGET,
        "notes_sha256": NOTE_SHA256, "make_latest": False,
        "source_artifacts": [asdict(artifact) for artifact in approved],
        "assets": [{"name": name, "id": asset["id"], "digest": asset["digest"], "bytes": asset["size"]}
                   for name, asset in assets.items()],
    }
    Path(os.environ["PUBLISH_RECEIPT"]).write_text(json.dumps(receipt, indent=2) + "\n")
    print(release["html_url"])


if __name__ == "__main__":
    main()
