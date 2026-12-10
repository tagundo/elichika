"""Publish the built and verified Elichika 2026.12.10.1 apps as a GitHub release.

Every provenance and byte check runs before the first change to any release.
"""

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
BRANCH = "claude/elichika-publish-20261210.1"
TAG = "v2026.12.10.1"
TARGET = "e7351c18d6a7e56c861088f1551e44ff68924680"
TARGET_BRANCH = "codex/sifac-monitor-source-sampling"
IPA_SOURCE = "1aeefed75e6a895bd9f8aa48fbfe33c68247d564"
IPA_BRANCH = "codex/ios-unified-20261210"
TITLE = "Elichika 2026.12.10.1"
NOTES_PATH = ".github/scripts/elichika_20261210_1_notes.md"
NOTE_SHA256 = "64baf112ab445ed33bbd651aaf28f093cd5c207c7aa513c7055cd15f25660f51"
SUMS_NAME = "SHA256SUMS"
API_BASE = f"https://api.github.com/repos/{REPO}/"
UPLOAD_HOST = f"https://uploads.github.com/repos/{REPO}/releases/"
AUTOMATION_FILES = {
    ".github/workflows/publish-elichika-20261210.1.yml",
    ".github/scripts/publish_elichika_20261210_1.py",
    NOTES_PATH,
}
CONTENT_TYPES = {
    ".apk": "application/vnd.android.package-archive",
    ".zip": "application/zip",
    ".ipa": "application/octet-stream",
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
    embedded_sums: bool


ANDROID = Run(48503735559, TARGET, TARGET_BRANCH, ".github/workflows/android.yml", "workflow_dispatch")
MACOS = Run(48503738859, TARGET, TARGET_BRANCH, ".github/workflows/macos.yml", "workflow_dispatch")
IOS = Run(48503735633, IPA_SOURCE, IPA_BRANCH, ".github/workflows/ios-unified-followup-branch.yml", "push")

# The order matches the SHA256SUMS file already handed out with this release.
APPS = (
    Artifact(MACOS, 16390558369, "elichika-macos-apple-silicon", 312595040,
             "2f1f0232a52cf316ae1de4769faad75dc6e21aebe97388c29fd751f564e1e889",
             "Elichika-2026.12.10.1-AppleSilicon.app.zip", 312594621,
             "6f66937dbf8026740163923cfeb7717fd5ec3753eea559d67aba16738d312367", True),
    Artifact(ANDROID, 16384852132, "elichika-release-apk", 283343300,
             "88fc668427bb77e87f17b99e8f210fabb72a740d64e41ada8c56217c1b76839b",
             "elichika-2026.12.10.1.apk", 299203840,
             "154d374b023e3a1ae28b192e309e0c2c482feb0c5fba0adc5deb36f51d7453b5", False),
    Artifact(IOS, 16386117730, "elichika-sifas-ios-UNTESTED-" + IPA_SOURCE, 356351396,
             "1df440bdcc17d732cc26d744a9db102e7ad71a8739926cc89c785c349881a63d",
             "Elichika-SIFAS-GL-2026.12.10.1-UNTESTED-iPhone-iPad.ipa", 356063649,
             "957bff40242283ec559dc0f603aa21ca2893682a6dde8647cd3dc3a0bfdc6a5d", True),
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
        return OPENER.open(Request(url, data=data, headers=headers or {}, method=method), timeout=300)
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


def api(path, method="GET", body=None, allow_missing=False):
    headers = token_headers()
    if body is not None:
        headers["Content-Type"] = "application/json"
    data = json.dumps(body).encode() if body is not None else None
    with send(API_BASE + path, method, headers, data,
              allowed_status=(404,) if allow_missing else ()) as response:
        return None if response.code == 404 else json.load(response)


def notes():
    text = (Path(os.environ["GITHUB_WORKSPACE"]) / NOTES_PATH).read_text(encoding="utf-8")
    require(sha256(text.encode()).hexdigest() == NOTE_SHA256, "Release notes differ from the reviewed text")
    return text


def verify_context():
    require(os.environ.get("GITHUB_REPOSITORY") == REPO, "Unexpected automation repository")
    require(os.environ.get("GITHUB_REF") == "refs/heads/" + BRANCH, "Unexpected automation branch")
    require(os.environ.get("GITHUB_EVENT_NAME") == "push", "Expected the reviewed branch push")
    commit = os.environ.get("GITHUB_SHA", "")
    require(re.fullmatch("[0-9a-f]{40}", commit), "Invalid automation revision")
    record = api("commits/" + commit)
    require([p["sha"] for p in record["parents"]] == [TARGET], "Automation must follow the release source commit")
    require({row["filename"] for row in record["files"]} == AUTOMATION_FILES and
            all(row["status"] == "added" for row in record["files"]), "Unexpected automation commit changes")


def verify_ipa_source():
    """The IPA branch commit must merge the exact release source."""
    record = api("commits/" + IPA_SOURCE)
    require(record["sha"] == IPA_SOURCE and TARGET in [p["sha"] for p in record["parents"]],
            "The IPA source must merge the release source commit")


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
        if expected.embedded_sums:
            line = f"{expected.file_digest}  {expected.file_name}\n".encode()
            require(zipped.read(SUMS_NAME) == line, f"Embedded checksum differs for {expected.file_name}")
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
    require((obj["type"], obj["sha"]) == ("commit", TARGET), "Tag resolves to an unexpected object")
    return obj["sha"]


def find_release():
    """Return this automation's release (draft or published) or None; refuse foreign releases on the tag."""
    page, found = 1, []
    while True:
        rows = api(f"releases?per_page=100&page={page}")
        found += [row for row in rows if row["tag_name"] == TAG]
        if len(rows) < 100:
            break
        page += 1
    require(len(found) <= 1, "More than one release uses the tag")
    return found[0] if found else None


def verify_release(release, body, still_draft):
    require((release["tag_name"], release["name"]) == (TAG, TITLE), "Unexpected release identity")
    require(release["target_commitish"] in (TARGET,), "Unexpected release target")
    require(release["draft"] is still_draft and release["prerelease"] is False,
            "Unexpected release publication state")
    require(release["body"] == body, "Release notes were changed")
    require(release["upload_url"] == UPLOAD_HOST + f"{release['id']}/assets" + "{?name,label}",
            "Unexpected upload origin")


def verify_asset(asset, name, size, digest):
    require((asset["name"], asset["size"], asset["digest"], asset["state"]) ==
            (name, size, "sha256:" + digest, "uploaded"), f"Asset differs from the approved bytes for {name}")


def release_assets(release_id, expected, body, still_draft=True, complete=False):
    release = api(f"releases/{release_id}")
    verify_release(release, body, still_draft)
    listed = api(f"releases/{release_id}/assets?per_page=100")
    require(len(listed) == len({a["id"] for a in listed}) == len({a["name"] for a in listed}),
            "Duplicate asset identities")
    present = {a["name"]: a for a in listed}
    require(set(present) <= set(expected), "The release contains an unexpected asset")
    require(not complete or set(present) == set(expected), "Missing approved release assets")
    for name, asset in present.items():
        verify_asset(asset, name, *expected[name])
    return release, present


def upload(release_id, path, size, digest):
    require(path.stat().st_size == size, f"Staged byte length changed for {path.name}")
    with path.open("rb") as stream:
        require(file_digest(stream, "sha256").hexdigest() == digest, f"Staged hash changed for {path.name}")
        stream.seek(0)
        content_type = "text/plain" if path.name == SUMS_NAME else CONTENT_TYPES[path.suffix]
        headers = dict(token_headers(), **{"Content-Type": content_type, "Content-Length": str(size)})
        url = UPLOAD_HOST + f"{release_id}/assets?" + urlencode({"name": path.name})
        with send(url, "POST", headers, stream) as response:
            require(response.code == 201, f"Unexpected upload response for {path.name}")
            verify_asset(json.load(response), path.name, size, digest)


def main():
    body = notes()
    sums = "".join(f"{app.file_digest}  {app.file_name}\n" for app in APPS).encode()
    expected = {app.file_name: (app.file_size, app.file_digest) for app in APPS}
    expected[SUMS_NAME] = (len(sums), sha256(sums).hexdigest())
    verify_context()
    verify_ipa_source()
    for run in (ANDROID, MACOS, IOS):
        verify_run(run)
    for app in APPS:
        verify_artifact(app)
    tag_target(allow_missing=True)
    existing = find_release()
    if existing is not None:
        require(existing["draft"] is True, "The tag is already published")
        release_assets(existing["id"], expected, body)
    with TemporaryDirectory(prefix="elichika-approved-", dir=os.environ["RUNNER_TEMP"]) as temp:
        work = Path(temp)
        for app in APPS:
            download(app, work)
        (work / SUMS_NAME).write_bytes(sums)
        # All provenance and byte checks are complete; the first change follows.
        if existing is None:
            existing = api("releases", "POST", {
                "tag_name": TAG, "target_commitish": TARGET, "name": TITLE, "body": body,
                "draft": True, "prerelease": False, "make_latest": "true",
            })
        release_id = existing["id"]
        for name, asset in expected.items():
            _, present = release_assets(release_id, expected, body)
            if name not in present:
                upload(release_id, work / name, *asset)
        release_assets(release_id, expected, body, complete=True)
        tag_target(allow_missing=True)
        published = api(f"releases/{release_id}", "PATCH",
                        {"draft": False, "prerelease": False, "make_latest": "true"})
        verify_release(published, body, still_draft=False)
        release, assets = release_assets(release_id, expected, body, still_draft=False, complete=True)
        tag_target()
        latest = api("releases/latest")
        require(latest["id"] == release_id, "The release did not become the latest release")
    receipt = {
        "release_id": release_id, "release_url": release["html_url"], "tag": TAG, "commit": TARGET,
        "ipa_source": IPA_SOURCE, "notes_sha256": NOTE_SHA256, "make_latest": True,
        "source_artifacts": [asdict(app) for app in APPS],
        "assets": [{"name": name, "id": asset["id"], "digest": asset["digest"], "bytes": asset["size"]}
                   for name, asset in assets.items()],
    }
    Path(os.environ["PUBLISH_RECEIPT"]).write_text(json.dumps(receipt, indent=2) + "\n")
    print(release["html_url"])


if __name__ == "__main__":
    main()
