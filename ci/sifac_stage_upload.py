#!/usr/bin/env python3
"""Copy the SIFAC stage library from the GitHub release to the archive.org item.

Run by .github/workflows/sifac-stage-library-upload.yml (docs/sifac_stage_library.ko.md section 6).
The maintainer has already put every current stage file on the GitHub release (the second host).
The job reads assetdata/sifac_stage_library.json at the dispatched commit, downloads those exact
files from the public release, checks each against the pinned size and SHA-256, compares them with
the archive.org item, uploads only the files the item lacks with `ia`, then downloads every file
back from archive.org and checks it again.

  python3 -I ci/sifac_stage_upload.py environment --name ENVIRONMENT
  python3 -I ci/sifac_stage_upload.py preflight --manifest PATH --plan PLAN.json
  python3 -I ci/sifac_stage_upload.py fetch --plan PLAN.json --dir NEW_DIR
  python3 -I ci/sifac_stage_upload.py reconcile --plan PLAN.json --dir DIR --out UPLOAD.json
  python3 -I ci/sifac_stage_upload.py upload --plan PLAN.json --dir DIR --upload UPLOAD.json --ia PATH --account-out ACCOUNT.json
  python3 -I ci/sifac_stage_upload.py confirm --plan PLAN.json --dir DIR --account ACCOUNT.json

Standard library only. preflight reads the dispatch from GITHUB_EVENT_NAME, GITHUB_REF_TYPE,
GITHUB_REF_NAME, GITHUB_SHA, DISPATCH_BRANCH and REVIEWED_MANIFEST_SHA256. Only `upload` needs the
archive.org keys (IA_ACCESS_KEY_ID, IA_SECRET_ACCESS_KEY): it checks that both are set, never
prints them and never puts them in a command line; `ia` reads them from its environment.
`upload` also asks archive.org which account the keys belong to, and refuses an existing item that
another account created, even when there is nothing to upload: the ownership markers are public
values, so anyone can copy them into an item of their own. It keeps only a SHA-256 of that
account's login email (ACCOUNT.json), which `confirm` checks against the item's uploader.
The email itself is never printed or written.
`environment` (first step of the upload job) reads GITHUB_REPOSITORY and GITHUB_TOKEN and refuses
unless the GitHub environment that holds the keys needs a reviewer's approval and lets only chosen
branches use it: GitHub creates a missing environment without any rule when a job names it.
It never overwrites or deletes a file on archive.org or GitHub.

`--library songs` (before the command) does the same for the SIFAC MV song library
(assetdata/sifac_song_packs.json, sifac_song_packs.py; .github/workflows/sifac-song-library-upload.yml,
docs/sifac_song_library.ko.md). Three commands exist for it, so a song pack built in another workflow
run reaches both hosts without a person handling files, and a run handles only the files a host lacks:

  python3 -I ci/sifac_stage_upload.py --library songs survey --plan PLAN.json --out WORK.json
  python3 -I ci/sifac_stage_upload.py --library songs collect --plan WORK.json --source DIR --dir NEW_DIR
  python3 -I ci/sifac_stage_upload.py --library songs publish-github --plan WORK.json --dir DIR

`survey` (GITHUB_TOKEN, GITHUB_REPOSITORY) reads the GitHub release's file list and the archive.org
item's file list, downloads nothing, and writes the work plan: the plan's files that a host lacks, each
marked with the hosts that have it. A file both hosts list is checked from the lists only: the pinned
size on the release (and the pinned SHA-256 when GitHub lists a digest), the pinned size and md5 on
archive.org (the song manifest pins md5 for this); a listed file with other values is refused. The
other commands then take the work plan: `collect` takes its files from DIR (a downloaded workflow
artifact; every file is checked against its pin) and downloads the rest from the public GitHub
release; `publish-github` creates the release when it is missing (never the latest release) and
uploads only the files it lacks (the same listing check; never replaced); `fetch` downloads back only
the files the release lacked at the survey; `confirm` downloads back only the files archive.org lacked.
"""

import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

REPOSITORY = Path(__file__).resolve().parents[1]
# Under `python3 -I` the script's folder is not on sys.path. The repository root goes last, so it
# can never hide a standard library module.
if str(REPOSITORY) not in sys.path:
    sys.path.append(str(REPOSITORY))

import sifac_stage_library as library  # noqa: E402
import sifac_stage_links  # noqa: E402

MANIFEST_PATH = "assetdata/sifac_stage_library.json"
ENTRIES, NOUN = "stages", "stage"
# The manifests this job copies to archive.org. Both use the archive.org keys of the GitHub
# environment sifac-stage-archive (the same account owns both items).
LIBRARIES = {"stages": ("sifac_stage_library", "assetdata/sifac_stage_library.json", "stages", "stage"),
             "songs": ("sifac_song_packs", "assetdata/sifac_song_packs.json", "songs", "song")}
GITHUB_UPLOADS = "https://uploads.github.com"
TIP_REF = "refs/sifac-stage-upload/tip"
METADATA_BASE = "https://archive.org/metadata/"
# What `ia configure --check` asks (internetarchive 5.13.0 ArchiveSession.whoami): the login email
# of the account that owns the S3 keys, sent as "Authorization: LOW access:secret".
WHOAMI_URL = "https://archive.org/services/user.php?op=whoami"
ANSWER_LIMIT = 1 << 20  # the account check and the environment check answer small JSON objects
GITHUB_API = "https://api.github.com"
REPOSITORY_NAME = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
# Taken from the command `add` prints (--checksum --no-derive and the archive_metadata pairs), plus
# --verify (Content-MD5, so archive.org rejects a damaged body) and retries for 503 SlowDown.
IA_FLAGS = ("--checksum", "--no-derive", "--verify", "--retries", "5", "--sleep", "60")
KEY_VARIABLES = ("IA_ACCESS_KEY_ID", "IA_SECRET_ACCESS_KEY")
TIMEOUT = 120
METADATA_LIMIT = 64 << 20
CONFIRM_INTERVAL = 30
CONFIRM_TIMEOUT = 60 * 60


class Refused(Exception):
    """The job stops here; the message names the reason and never holds a secret."""


def select(kind):
    """Point the job at one library (stages by default)."""
    global library, MANIFEST_PATH, ENTRIES, NOUN
    module, MANIFEST_PATH, ENTRIES, NOUN = LIBRARIES[kind]
    library = importlib.import_module(module)


def _sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def hash_file(path):
    """Return (size, sha256, md5) of a file, streamed in 1 MiB chunks."""
    sha, md5, size = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
    with open(path, "rb") as source:
        while chunk := source.read(library.CHUNK):
            sha.update(chunk)
            md5.update(chunk)
            size += len(chunk)
    return size, sha.hexdigest(), md5.hexdigest()


def url_refusal(url):
    """The part of a URL that the stage-host allowlist refuses, or "" for an allowed URL. The same
    hosts as handler/asset/sifac_stages.go (defaultSIFACStageURLRefusal)."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "URL"
    if parts.scheme != "https":
        return "scheme"
    if parts.username is not None or parts.password is not None:
        return "userinfo"
    if port not in (None, 443):
        return "port"
    host = parts.hostname or ""
    if not host.isascii():
        return "host"
    host = host.lower()
    if host in ("archive.org", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com") \
            or host.endswith(".archive.org"):
        return ""
    return "host"


class _StageRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        refusal = url_refusal(newurl)
        if refusal:
            raise Refused(f"{req.full_url}: redirect to a refused {refusal}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def default_opener():
    return urllib.request.build_opener(_StageRedirects)


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """For requests that carry a key: urllib would copy the Authorization header to the new URL."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Refused(f"{urlsplit(req.full_url).hostname} answered with a redirect; the request is not sent on")


def no_redirect_opener():
    return urllib.request.build_opener(_NoRedirects)


def _status(response):
    status = getattr(response, "status", None)
    return response.getcode() if status is None else status


def _open(opener, url):
    refusal = url_refusal(url)
    if refusal:
        raise Refused(f"{url}: refused {refusal}")
    response = opener.open(urllib.request.Request(url), timeout=TIMEOUT)
    final = response.geturl()
    if url_refusal(final):
        response.close()
        raise Refused(f"{url}: answered from a refused URL")
    return response


def get_json(opener, url):
    try:
        with _open(opener, url) as response:
            if _status(response) != 200:
                raise Refused(f"{url}: HTTP {_status(response)}")
            data = response.read(METADATA_LIMIT + 1)
    except urllib.error.HTTPError as error:
        raise Refused(f"{url}: HTTP {error.code}") from None
    except (urllib.error.URLError, OSError) as error:
        raise Refused(f"{url}: {getattr(error, 'reason', error)}") from None
    if len(data) > METADATA_LIMIT:
        raise Refused(f"{url}: answer is larger than {METADATA_LIMIT} bytes")
    try:
        return json.loads(data)
    except ValueError:
        raise Refused(f"{url}: answer is not JSON") from None


def download(opener, url, stage, destination=None, missing_hint=""):
    """GET url and require HTTP 200, the pinned size (Content-Length when given, and the body) and
    the pinned SHA-256, reading at most size + 1 bytes, as Elichika does. With destination, the
    bytes go to a temp file next to it, renamed into place only when they match.
    Returns the md5 of the body (archive.org lists md5, not SHA-256)."""
    name, size = stage["file"], stage["size"]
    sha, md5, count = hashlib.sha256(), hashlib.md5(usedforsecurity=False), 0
    temporary = output = None
    try:
        try:
            with _open(opener, url) as response:
                if _status(response) != 200:
                    raise Refused(f"{name}: HTTP {_status(response)} from {url}")
                length = response.headers.get("Content-Length")
                if length is not None and length.strip() != str(size):
                    raise Refused(f"{name}: {url} announces {length.strip()} bytes, pinned {size}")
                if destination is not None:
                    descriptor, temporary = tempfile.mkstemp(prefix="." + name + ".", suffix=".tmp",
                                                             dir=Path(destination).parent)
                    output = os.fdopen(descriptor, "wb")
                while count <= size:
                    chunk = response.read(min(library.CHUNK, size + 1 - count))
                    if not chunk:
                        break
                    count += len(chunk)
                    sha.update(chunk)
                    md5.update(chunk)
                    if output is not None:
                        output.write(chunk)
        except urllib.error.HTTPError as error:
            hint = missing_hint if error.code == 404 else ""
            raise Refused(f"{name}: HTTP {error.code} from {url}{hint}") from None
        except (urllib.error.URLError, OSError) as error:
            raise Refused(f"{name}: {url}: {getattr(error, 'reason', error)}") from None
        finally:
            if output is not None:
                output.close()
        if count > size:
            raise Refused(f"{name}: {url} sends more than the pinned {size} bytes")
        if count < size:
            raise Refused(f"{name}: short body from {url}: {count} of {size} bytes")
        if sha.hexdigest() != stage["sha256"]:
            raise Refused(f"{name}: {url} does not send the pinned SHA-256")
        if temporary is not None:
            os.replace(temporary, destination)
            temporary = None
        return md5.hexdigest()
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def check_environment(repository, name, token, opener):
    """Refuse unless GitHub environment `name` needs a reviewer's approval (a required_reviewers
    rule) and lets only chosen branches deploy (a deployment branch policy). The job that names the
    environment starts only after that approval, so a dispatch alone, by a person or by a token
    that can run workflows, cannot use the keys. The token goes to api.github.com only."""
    if not REPOSITORY_NAME.fullmatch(repository or ""):
        raise Refused(f"GITHUB_REPOSITORY {repository!r} is not owner/name")
    if not token:
        raise Refused("GITHUB_TOKEN is empty: the step must pass github.token")
    url = f"{GITHUB_API}/repos/{repository}/environments/{quote(name, safe='')}"
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "sifac-stage-upload"})
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            if _status(response) != 200:
                raise Refused(f"GitHub environment {name}: HTTP {_status(response)}")
            data = response.read(ANSWER_LIMIT + 1)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise Refused(f"GitHub environment {name} does not exist (docs/sifac_stage_library.ko.md section 6)") from None
        raise Refused(f"GitHub environment {name}: HTTP {error.code} (the job needs permission actions: read)") from None
    except (urllib.error.URLError, OSError) as error:
        raise Refused(f"GitHub environment {name}: {getattr(error, 'reason', error)}") from None
    try:
        answer = json.loads(data) if len(data) <= ANSWER_LIMIT else None
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise Refused(f"GitHub environment {name}: the answer is not an object")
    rules = answer.get("protection_rules")
    rules = rules if isinstance(rules, list) else []
    if not any(isinstance(rule, dict) and rule.get("type") == "required_reviewers" for rule in rules):
        raise Refused(f"GitHub environment {name} does not need a reviewer's approval; add a required reviewer "
                      "(docs/sifac_stage_library.ko.md section 6). Nothing was uploaded and the keys were not used")
    policy = answer.get("deployment_branch_policy")
    if not isinstance(policy, dict) or not (policy.get("protected_branches") is True or policy.get("custom_branch_policies") is True):
        raise Refused(f"GitHub environment {name} lets every branch use it; choose the branches "
                      "(docs/sifac_stage_library.ko.md section 6). Nothing was uploaded and the keys were not used")
    print(f"GitHub environment {name}: needs a reviewer's approval and allows only chosen branches")


def _load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    library._atomic_write(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _git(repo, *args, run=subprocess.run):
    done = run(["git", *args], cwd=repo, stdin=subprocess.DEVNULL, capture_output=True)
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Refused(f"git {args[0]} failed" + (f": {detail[-1]}" if detail else ""))
    return done.stdout


def read_tip_manifest(repo, branch, run=subprocess.run):
    """The manifest at the current tip of origin's branch (fetched now, without credentials)."""
    _git(repo, "fetch", "--no-tags", "--depth=1", "origin", f"+refs/heads/{branch}:{TIP_REF}", run=run)
    return _git(repo, "cat-file", "blob", f"{TIP_REF}:{MANIFEST_PATH}", run=run)


def preflight(manifest_path, plan_path, environ, repo=".", run=subprocess.run):
    """Refuse unless the dispatch and the committed manifest are what the maintainer reviewed, then
    write the plan: item, session, tag, metadata and every current stage file with both URLs."""
    event, ref_type = environ.get("GITHUB_EVENT_NAME", ""), environ.get("GITHUB_REF_TYPE", "")
    ref_name, commit = environ.get("GITHUB_REF_NAME", ""), environ.get("GITHUB_SHA", "")
    branch, wanted = environ.get("DISPATCH_BRANCH", ""), environ.get("REVIEWED_MANIFEST_SHA256", "").strip()
    if event != "workflow_dispatch":
        raise Refused(f"this job runs only when dispatched by hand, not on {event or 'an unknown event'}")
    if ref_type != "branch":
        raise Refused(f"dispatched on a {ref_type or 'ref'}, not a branch")
    if not branch or branch != ref_name:
        raise Refused(f"the branch input {branch!r} is not the branch this run was dispatched on ({ref_name!r})")
    if not library.SHA256.fullmatch(wanted):
        raise Refused("the manifest_sha256 input must be 64 lowercase hex digits (sha256sum of the manifest)")
    data = Path(manifest_path).read_bytes()
    if _sha256_hex(data) != wanted:
        raise Refused(f"{MANIFEST_PATH} at {commit or 'this commit'} is not the reviewed manifest: its SHA-256 differs "
                      "from the manifest_sha256 input")
    problems = library.check(manifest_path) + (sifac_stage_links.check(manifest_path) if ENTRIES == "stages" else [])
    if problems:
        raise Refused("; ".join(problems))
    manifest = library.parse_manifest(data)
    item, session, tag = manifest["archive_item"], manifest["archive_session"], manifest["github_release_tag"]
    if not item or not session:
        raise Refused("the manifest names no archive.org item (archive_item and archive_session must be set)")
    if not tag:
        raise Refused("the manifest names no GitHub release (github_release_tag); this job copies the files from it")
    if not manifest[ENTRIES]:
        raise Refused(f"the manifest lists no {NOUN}")
    head = _git(repo, "rev-parse", "HEAD", run=run).decode().strip()
    if head != commit:
        raise Refused(f"the checkout is at {head}, not the dispatched commit {commit}")
    if read_tip_manifest(repo, branch, run=run) != data:
        raise Refused(f"{MANIFEST_PATH} changed on {branch} after this run was dispatched; review it and dispatch again")
    stages = []
    for stage in manifest[ENTRIES]:
        urls = dict(library.source_urls(manifest, stage))
        stages.append({"id": stage["id"] if "id" in stage else str(stage["live_id"]), "version": stage.get("version", 1),
                       "file": stage["file"], "size": stage["size"], "sha256": stage["sha256"],
                       **({"md5": stage["md5"]} if "md5" in stage else {}),
                       "archive_url": urls["archive.org"], "github_url": urls["github"]})
    # Song x stage link files and stage thumbnails live next to the stage files (stage library only).
    extra = sifac_stage_links.link_files(manifest) + library.thumbnail_files(manifest) if ENTRIES == "stages" else []
    for linked in extra:
        urls = dict(library.source_urls(manifest, linked))
        stages.append({"id": linked["id"], "version": linked["version"], "file": linked["file"], "size": linked["size"],
                       "sha256": linked["sha256"], "archive_url": urls["archive.org"], "github_url": urls["github"]})
    plan = {"commit": commit, "branch": branch, "item": item, "session": session, "tag": tag,
            "metadata": library.archive_metadata(session), "stages": stages}
    _write_json(plan_path, plan)
    print(f"manifest at {commit}: {len(stages)} {NOUN} file(s); archive.org item {item}, GitHub release {tag}")
    for stage in stages:
        print(f"  {stage['id']} v{stage['version']}  {stage['file']}  {stage['size']}  {stage['sha256']}")
    return plan


def load_plan(path):
    plan = _load_json(path)
    names = [stage["file"] for stage in plan["stages"]]
    # A work plan (survey) lists only the files a host lacks: none when both hosts have every file.
    if (not names and plan.get("survey") is not True) or len(set(names)) != len(names):
        raise Refused(f"{path}: the plan lists no file or a file twice")
    for name in names:
        if Path(name).name != name or name.startswith("."):
            raise Refused(f"{path}: {name!r} is not a plain file name")
    return plan


def verify_folder(plan, directory):
    """The folder holds exactly the plan's files, as regular files with the pinned size and SHA-256.
    Returns {name: md5}."""
    directory = Path(directory)
    if directory.is_symlink() or not directory.is_dir():
        raise Refused(f"{directory} is not a folder")
    wanted = {stage["file"]: stage for stage in plan["stages"]}
    present = {entry.name: entry for entry in os.scandir(directory)}
    extra = sorted(set(present) - set(wanted))
    if extra:
        raise Refused(f"{directory} holds files that the manifest does not list: {' '.join(extra)}")
    md5s = {}
    for name, stage in wanted.items():
        entry = present.get(name)
        if entry is None:
            raise Refused(f"{name} is missing from {directory}")
        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
            raise Refused(f"{name} in {directory} is not a regular file")
        size, sha, md5 = hash_file(entry.path)
        if (size, sha, md5) != (stage["size"], stage["sha256"], stage.get("md5", md5)):
            raise Refused(f"{name} in {directory} does not have the pinned size and SHA-256 (and md5)")
        md5s[name] = md5
    return md5s


def fetch(plan, directory, opener):
    """Download every plan file from the public GitHub release into a new, empty folder. A work plan
    (survey) skips the files the release already listed with the pinned values before this run."""
    directory = Path(directory)
    if directory.is_symlink() or (directory.exists() and (not directory.is_dir() or any(directory.iterdir()))):
        raise Refused(f"{directory} already exists and is not an empty folder")
    directory.mkdir(parents=True, exist_ok=True)
    hint = (f". Put it on the GitHub release {plan['tag']} first, with the gh command that "
            "sifac_stage_library.py add printed (docs/sifac_stage_library.ko.md section 3); a draft release is not public")
    stages = []
    for stage in plan["stages"]:
        if stage.get("on_github") is True:
            print(f"{stage['file']}: was on GitHub release {plan['tag']} before this run (listing checked); not downloaded again")
            continue
        download(opener, stage["github_url"], stage, directory / stage["file"], missing_hint=hint)
        print(f"{stage['file']}: GitHub release {plan['tag']} serves the pinned {stage['size']} bytes")
        stages.append(stage)
    return verify_folder(dict(plan, stages=stages), directory)


def scalar(value):
    """archive.org metadata values can be one-element lists (tools/archive_inventory)."""
    return value[0] if isinstance(value, list) and len(value) == 1 else value


def remote_files(remote, plan):
    """None for an item that does not exist yet ({}), else {name: file entry} of an item that carries
    this library's ownership markers. The metadata is never printed: it holds the uploader's email."""
    if remote == {}:
        return None
    if not isinstance(remote, dict):
        raise Refused("archive.org answered the metadata request with something that is not an object")
    if remote.get("is_dark"):
        raise Refused(f"archive.org item {plan['item']} is dark (taken down); nothing is uploaded")
    meta = remote.get("metadata")
    if not isinstance(meta, dict):
        raise Refused(f"archive.org gave no metadata for item {plan['item']}; try again later")
    for key, want in (("identifier", plan["item"]), ("elichikaaccount", library.ARCHIVE_ACCOUNT),
                      ("elichikasession", plan["session"])):
        if scalar(meta.get(key)) != want:
            raise Refused(f"archive.org item {plan['item']} is not this library's item: its {key} does not match "
                          "(docs/sifac_stage_library.ko.md section 5 recovers a lost archive_session)")
    files = {}
    for entry in remote.get("files") or []:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str):
            continue
        if name in files:
            raise Refused(f"archive.org lists {name} twice in item {plan['item']}")
        files[name] = entry
    return files


def account_digest(email):
    """SHA-256 of an archive.org login email, compared without letter case. Only this digest is
    kept, so the email never reaches a file or the job log."""
    return _sha256_hex(email.strip().lower().encode("utf-8"))


def archive_account(environ, opener):
    """The digest of the login email of the account that owns the keys in IA_ACCESS_KEY_ID and
    IA_SECRET_ACCESS_KEY. No redirect is followed, so the keys go to archive.org only."""
    request = urllib.request.Request(WHOAMI_URL, headers={
        "Authorization": f"LOW {environ[KEY_VARIABLES[0]]}:{environ[KEY_VARIABLES[1]]}"})
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            if _status(response) != 200:
                raise Refused(f"archive.org account check: HTTP {_status(response)}")
            data = response.read(ANSWER_LIMIT + 1)
    except urllib.error.HTTPError as error:
        raise Refused(f"archive.org account check: HTTP {error.code}") from None
    except (urllib.error.URLError, OSError) as error:
        raise Refused(f"archive.org account check: {getattr(error, 'reason', error)}") from None
    try:
        answer = json.loads(data) if len(data) <= ANSWER_LIMIT else None
    except ValueError:
        answer = None
    value = answer.get("value") if isinstance(answer, dict) and answer.get("success") is True else None
    email = value.get("username") if isinstance(value, dict) else None
    if not isinstance(email, str) or not email.strip():
        raise Refused("archive.org did not accept the keys: ELICHIKA_ARCHIVE_ACCESS_KEY and ELICHIKA_ARCHIVE_SECRET_KEY "
                      "must be the S3 keys of the tagundo archive.org account")
    return account_digest(email)


def owned_files(remote, plan, account):
    """remote_files() of an existing item that also was created by the account of the keys (its
    uploader). Markers alone are not proof: they are public, so another account can copy them."""
    files = remote_files(remote, plan)
    uploader = scalar(remote["metadata"].get("uploader"))
    if not isinstance(uploader, str) or account_digest(uploader) != account:
        raise Refused(f"archive.org item {plan['item']} was not created by the archive.org account of the keys; "
                      "nothing is uploaded (docs/sifac_stage_library.ko.md section 6)")
    return files


def _same(entry, stage, md5):
    return str(entry.get("size")) == str(stage["size"]) and entry.get("md5") == md5


def reconcile(plan, directory, upload_path, opener, github_output=None):
    """Compare the local files with the archive.org item: skip a file the item already has with the
    same size and md5, upload a missing one, and refuse a file of the same name with other bytes."""
    md5s = verify_folder(plan, directory)
    remote = remote_files(get_json(opener, METADATA_BASE + quote(plan["item"], safe="")), plan)
    upload, skip = [], []
    if remote is None:
        print(f"archive.org item {plan['item']}: does not exist yet; the first upload creates it")
    else:
        print(f"archive.org item {plan['item']}: exists, ownership markers match "
              "(the upload step also checks that the account of the keys created it)")
    for stage in plan["stages"]:
        name = stage["file"]
        entry = (remote or {}).get(name)
        if entry is None:
            upload.append(name)
            action = "upload"
        elif _same(entry, stage, md5s[name]):
            skip.append(name)
            action = "skip"
        else:
            raise Refused(f"archive.org item {plan['item']} already has {name} with other bytes; nothing is overwritten")
        print(f"  {name}  {stage['size']}  {stage['sha256']}  {action}")
    result = {"item": plan["item"], "item_new": remote is None, "upload": upload, "skip": skip}
    _write_json(upload_path, result)
    print(f"{len(upload)} file(s) to upload, {len(skip)} already on archive.org" + ("" if upload else "; nothing to upload"))
    if github_output:
        with open(github_output, "a", encoding="utf-8") as output:
            output.write(f"upload_count={len(upload)}\n")
    return result


def upload_argv(ia, plan, directory, names):
    return [str(ia), "upload", plan["item"], *[str(Path(directory) / name) for name in names], *IA_FLAGS,
            *[f"--metadata={key}:{value}" for key, value in plan["metadata"].items()]]


def upload(plan, directory, upload_path, ia, environ, account_path, run=subprocess.run, opener=None, auth_opener=None):
    """Check that an existing item was created by the account of the keys (always, even with
    nothing to upload), then run `ia upload` for the files reconcile found missing and check the
    owner again. The keys stay in the environment. Writes the account digest for `confirm`."""
    for name in KEY_VARIABLES:
        if not environ.get(name):
            raise Refused(f"{name} is empty: the secrets ELICHIKA_ARCHIVE_ACCESS_KEY and "
                          "ELICHIKA_ARCHIVE_SECRET_KEY of the sifac-stage-archive environment must both be set")
    names = _load_json(upload_path)["upload"]
    planned = [stage["file"] for stage in plan["stages"]]
    if len(set(names)) != len(names) or not set(names) <= set(planned):
        raise Refused(f"{upload_path} lists a file that the plan does not")
    verify_folder(plan, directory)
    opener = opener or default_opener()
    account = archive_account(environ, auth_opener or no_redirect_opener())
    _write_json(account_path, {"account_sha256": account})
    url = METADATA_BASE + quote(plan["item"], safe="")
    remote = get_json(opener, url)
    if remote == {}:
        print(f"archive.org item {plan['item']}: does not exist yet; this upload creates it with the account of the keys")
    else:
        owned_files(remote, plan, account)
        print(f"archive.org item {plan['item']}: created by the account of the keys")
    if not names:
        print("nothing to upload")
        return None
    argv = upload_argv(ia, plan, Path(directory).resolve(), names)
    print(f"ia upload {plan['item']}: {len(names)} file(s)")
    done = run(argv, stdin=subprocess.DEVNULL, env=dict(environ))
    if done.returncode != 0:
        raise Refused(f"ia upload exited with {done.returncode}; files already uploaded are skipped on the next run")
    # An item made by another account between the check above and ia (ia --checksum skips files
    # that it already lists with the same md5, and exits 0) is caught here or by confirm.
    remote = get_json(opener, url)
    if remote != {}:
        owned_files(remote, plan, account)
    return argv


def load_account(path):
    account = _load_json(path).get("account_sha256")
    if not isinstance(account, str) or not library.SHA256.fullmatch(account):
        raise Refused(f"{path} holds no account digest; the upload step writes it")
    return account


def listing_state(remote, plan, md5s, account):
    """("ready", "") once the item carries the markers, was created by the account of the keys and
    lists every plan file with the pinned size and the local md5, ("wait", reason) while
    archive.org is still processing."""
    if remote == {}:
        return "wait", f"item {plan['item']} is not listed yet"
    if not isinstance(remote, dict) or remote.get("is_dark"):
        raise Refused(f"archive.org item {plan['item']} is unavailable or dark")
    meta = remote.get("metadata")
    if not isinstance(meta, dict):
        return "wait", f"item {plan['item']} has no metadata yet"
    for key, want in (("identifier", plan["item"]), ("elichikaaccount", library.ARCHIVE_ACCOUNT),
                      ("elichikasession", plan["session"])):
        value = scalar(meta.get(key))
        if value is None:
            return "wait", f"item {plan['item']} does not list its {key} yet"
        if value != want:
            raise Refused(f"archive.org item {plan['item']} is not this library's item: its {key} does not match")
    if scalar(meta.get("uploader")) is None:
        return "wait", f"item {plan['item']} does not list its uploader yet"
    files = owned_files(remote, plan, account)
    for stage in plan["stages"]:
        entry = files.get(stage["file"])
        if entry is None:
            return "wait", f"{stage['file']} is not listed yet"
        if not _same(entry, stage, md5s[stage["file"]]):
            raise Refused(f"archive.org lists {stage['file']} with other bytes than the pinned file")
    return "ready", ""


def confirm(plan, directory, opener, account, sleep=time.sleep, clock=time.monotonic,
            interval=CONFIRM_INTERVAL, timeout=CONFIRM_TIMEOUT, *, readback=None):
    """Wait until archive.org lists every plan file in an item that the account of the keys
    created, then download each from the URL Elichika uses and check its size and SHA-256."""
    md5s = verify_folder(plan, directory)
    url = METADATA_BASE + quote(plan["item"], safe="")
    deadline = clock() + timeout
    while True:
        state, reason = listing_state(get_json(opener, url), plan, md5s, account)
        if state == "ready":
            break
        if clock() >= deadline:
            raise Refused(f"uploaded, but archive.org is still processing ({reason}); re-run the workflow later")
        print(f"waiting for archive.org: {reason}")
        sleep(interval)
    print(f"archive.org item {plan['item']} lists every {NOUN} file, with the ownership markers and the account of the keys")
    for stage in plan["stages"]:
        if readback is None and stage.get("on_archive") is True:
            print(f"{stage['file']}: was on archive.org before this run (listing checked); not downloaded again")
            continue
        (readback or download)(opener, stage["archive_url"], stage)
        print(f"{stage['file']}: archive.org serves the pinned {stage['size']} bytes")


def collect(plan, source, directory, opener):
    """A new folder with every plan file: from source when it holds a file with the pinned size and
    SHA-256 (a downloaded workflow artifact, under any file name; other files are ignored), else
    from the public GitHub release."""
    directory, source = Path(directory), Path(source)
    if directory.is_symlink() or (directory.exists() and (not directory.is_dir() or any(directory.iterdir()))):
        raise Refused(f"{directory} already exists and is not an empty folder")
    if source.is_symlink() or not source.is_dir():
        raise Refused(f"{source} is not a folder")
    given = {}
    for entry in sorted(os.scandir(source), key=lambda entry: entry.name):
        if entry.is_file(follow_symlinks=False):
            given.setdefault(hash_file(entry.path)[:2], Path(entry.path))
    directory.mkdir(parents=True, exist_ok=True)
    for stage in plan["stages"]:
        found = given.get((stage["size"], stage["sha256"]))
        if found is not None:
            library._durable_copy(found, directory / stage["file"])
            print(f"{stage['file']}: from {source} ({found.name})")
        else:
            download(opener, stage["github_url"], stage, directory / stage["file"],
                     missing_hint=f". It is neither in {source} nor on the GitHub release {plan['tag']}")
            print(f"{stage['file']}: GitHub release {plan['tag']} serves the pinned {stage['size']} bytes")
    return verify_folder(plan, directory)


def _github(opener, method, url, token, data=None, content_type=None, length=None):
    """(status, decoded JSON or None) of one GitHub API call. The token goes to api.github.com and
    uploads.github.com only, and no redirect is followed."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ("api.github.com", "uploads.github.com") or parts.port:
        raise Refused(f"refused GitHub URL host {parts.hostname}")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "sifac-library-upload"}
    if content_type:
        headers["Content-Type"] = content_type
    if length is not None:
        headers["Content-Length"] = str(length)
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with opener.open(request, timeout=TIMEOUT * 10) as response:
            status, body = _status(response), response.read(METADATA_LIMIT + 1)
    except urllib.error.HTTPError as error:
        return error.code, None
    except (urllib.error.URLError, OSError) as error:
        raise Refused(f"GitHub {method} {parts.path}: {getattr(error, 'reason', error)}") from None
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        raise Refused(f"GitHub {method} {parts.path}: the answer is not JSON") from None


def _release(opener, base, tag, token):
    """The GitHub release of tag (None when it does not exist); a draft is refused (not public)."""
    status, release = _github(opener, "GET", f"{base}/tags/{quote(tag, safe='')}", token)
    if status == 404:
        return None
    if status != 200:
        raise Refused(f"GitHub release {tag}: HTTP {status}")
    if not isinstance(release, dict) or not isinstance(release.get("id"), int) or release.get("draft"):
        raise Refused(f"GitHub release {tag} is a draft or unreadable; a draft is not public")
    return release


def _release_assets(opener, base, release, tag, token):
    assets, page = {}, 1
    while True:
        status, listed = _github(opener, "GET", f"{base}/{release['id']}/assets?per_page=100&page={page}", token)
        if status != 200 or not isinstance(listed, list):
            raise Refused(f"GitHub release {tag}: cannot list its files (HTTP {status})")
        assets.update({asset.get("name"): asset for asset in listed if isinstance(asset, dict)})
        if len(listed) < 100:
            break
        page += 1
    return assets


def _on_release(asset, stage, tag):
    """True when the release lists the file with the pinned size (and the pinned SHA-256 when GitHub
    lists a digest), False when it does not list it. Another size, digest or an unfinished upload is
    refused: nothing is replaced."""
    if asset is None:
        return False
    digest = asset.get("digest")
    if (asset.get("size") != stage["size"] or asset.get("state", "uploaded") != "uploaded"
            or (digest is not None and digest != "sha256:" + stage["sha256"])):
        raise Refused(f"GitHub release {tag} already has {stage['file']} with another size or SHA-256 or an unfinished "
                      "upload; nothing is replaced")
    return True


def survey(plan, work_path, repository, token, opener, github_opener):
    """Which plan files each host already has, from the hosts' file lists only (nothing is downloaded):
    the GitHub release lists the pinned size (and the pinned SHA-256 when GitHub lists a digest), the
    archive.org item lists the pinned size and md5. A listed file with other values is refused. Writes
    the work plan: the plan with only the files some host lacks, marked on_github / on_archive."""
    if not REPOSITORY_NAME.fullmatch(repository or ""):
        raise Refused(f"GITHUB_REPOSITORY {repository!r} is not owner/name")
    if not token:
        raise Refused("GITHUB_TOKEN is empty: the step must pass github.token")
    for stage in plan["stages"]:
        if not re.fullmatch(r"[0-9a-f]{32}", str(stage.get("md5", ""))):
            raise Refused(f"the plan pins no md5 for {stage['file']}; survey needs one (the song manifest pins it)")
    base = f"{GITHUB_API}/repos/{repository}/releases"
    release = _release(github_opener, base, plan["tag"], token)
    assets = {} if release is None else _release_assets(github_opener, base, release, plan["tag"], token)
    remote = remote_files(get_json(opener, METADATA_BASE + quote(plan["item"], safe="")), plan)
    work = []
    for stage in plan["stages"]:
        name = stage["file"]
        on_github = _on_release(assets.get(name), stage, plan["tag"])
        entry = (remote or {}).get(name)
        if entry is not None and not _same(entry, stage, stage["md5"]):
            raise Refused(f"archive.org item {plan['item']} already has {name} with other bytes; nothing is overwritten")
        on_archive = entry is not None
        hosts = [host for host, has in (("GitHub release", on_github), ("archive.org", on_archive)) if has]
        print(f"  {name}  {stage['size']}  on {' and '.join(hosts) or 'no host'}" + ("" if on_github and on_archive else "  to do"))
        if not (on_github and on_archive):
            work.append(dict(stage, on_github=on_github, on_archive=on_archive))
    _write_json(work_path, dict(plan, stages=work, survey=True))
    print(f"{len(work)} of {len(plan['stages'])} {NOUN} file(s) missing from a host; the others are checked from the "
          "file lists and not downloaded")
    return work


def publish_github(plan, directory, repository, token, opener):
    """Put every plan file on the GitHub release plan['tag']: create the release when it is missing
    (published, never the latest release), then upload each file it lacks from directory. A file of
    the same name with another size (or another SHA-256, when GitHub lists a digest) is refused, never
    replaced; `fetch` then checks the SHA-256 of the files the release lacked at the public URL.
    Returns the uploaded names."""
    if not REPOSITORY_NAME.fullmatch(repository or ""):
        raise Refused(f"GITHUB_REPOSITORY {repository!r} is not owner/name")
    if not token:
        raise Refused("GITHUB_TOKEN is empty: the step must pass github.token")
    verify_folder(plan, directory)
    base = f"{GITHUB_API}/repos/{repository}/releases"
    release = _release(opener, base, plan["tag"], token)
    if release is None:
        body = json.dumps({"tag_name": plan["tag"], "target_commitish": plan["commit"], "name": library.RELEASE_TITLE,
                           "body": library.RELEASE_NOTES, "draft": False, "prerelease": False,
                           "make_latest": "false"}).encode()
        status, release = _github(opener, "POST", base, token, body, "application/json")
        if status != 201:
            raise Refused(f"GitHub could not create release {plan['tag']}: HTTP {status} (the job needs contents: write)")
        print(f"GitHub release {plan['tag']}: created (not the latest release)")
        if not isinstance(release, dict) or not isinstance(release.get("id"), int) or release.get("draft"):
            raise Refused(f"GitHub release {plan['tag']} is a draft or unreadable; a draft is not public")
    assets = _release_assets(opener, base, release, plan["tag"], token)
    uploaded = []
    for stage in plan["stages"]:
        name = stage["file"]
        if _on_release(assets.get(name), stage, plan["tag"]):
            print(f"  {name}  skip (on the release)")
            continue
        with open(Path(directory) / name, "rb") as data:
            status, _ = _github(opener, "POST", f"{GITHUB_UPLOADS}/repos/{repository}/releases/{release['id']}/assets"
                                f"?name={quote(name, safe='')}", token, data, "application/octet-stream", stage["size"])
        if status != 201:
            raise Refused(f"GitHub did not accept {name}: HTTP {status}; files already uploaded are skipped on the next run")
        print(f"  {name}  uploaded")
        uploaded.append(name)
    print(f"GitHub release {plan['tag']}: {len(uploaded)} file(s) uploaded, {len(plan['stages']) - len(uploaded)} already there")
    return uploaded


def main(argv=None, environ=None, opener=None):
    environ = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(description="Copy the SIFAC stage library from the GitHub release to archive.org.")
    parser.add_argument("--library", choices=sorted(LIBRARIES), default="stages",
                        help="stages (assetdata/sifac_stage_library.json) or songs (assetdata/sifac_song_packs.json)")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("environment")
    command.add_argument("--name", required=True)
    command = commands.add_parser("preflight")
    command.add_argument("--manifest", type=Path)
    command.add_argument("--plan", type=Path, required=True)
    command = commands.add_parser("survey")
    command.add_argument("--plan", type=Path, required=True)
    command.add_argument("--out", type=Path, required=True)
    for name in ("fetch", "collect", "publish-github", "reconcile", "upload", "confirm"):
        command = commands.add_parser(name)
        command.add_argument("--plan", type=Path, required=True)
        command.add_argument("--dir", type=Path, required=True)
        if name == "reconcile":
            command.add_argument("--out", type=Path, required=True)
        if name == "collect":
            command.add_argument("--source", type=Path, required=True)
        if name == "upload":
            command.add_argument("--upload", type=Path, required=True)
            command.add_argument("--ia", type=Path, required=True)
            command.add_argument("--account-out", type=Path, required=True)
        if name == "confirm":
            command.add_argument("--account", type=Path, required=True)
    args = parser.parse_args(argv)
    select(args.library)
    try:
        if args.command == "environment":
            check_environment(environ.get("GITHUB_REPOSITORY", ""), args.name, environ.get("GITHUB_TOKEN", ""),
                              opener or no_redirect_opener())
            return 0
        if args.command == "preflight":
            preflight(args.manifest or REPOSITORY / MANIFEST_PATH, args.plan, environ, repo=REPOSITORY)
            return 0
        plan = load_plan(args.plan)
        opener = opener or default_opener()
        if args.command == "survey":
            survey(plan, args.out, environ.get("GITHUB_REPOSITORY", ""), environ.get("GITHUB_TOKEN", ""), opener,
                   no_redirect_opener())
        elif args.command == "fetch":
            fetch(plan, args.dir, opener)
        elif args.command == "collect":
            collect(plan, args.source, args.dir, opener)
        elif args.command == "publish-github":
            publish_github(plan, args.dir, environ.get("GITHUB_REPOSITORY", ""), environ.get("GITHUB_TOKEN", ""),
                           no_redirect_opener())
        elif args.command == "reconcile":
            reconcile(plan, args.dir, args.out, opener, github_output=environ.get("GITHUB_OUTPUT"))
        elif args.command == "upload":
            upload(plan, args.dir, args.upload, args.ia, environ, args.account_out, opener=opener)
        else:
            confirm(plan, args.dir, opener, load_account(args.account))
    except (Refused, OSError, ValueError, KeyError) as error:
        print(f"sifac_stage_upload {args.command}: refused: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
