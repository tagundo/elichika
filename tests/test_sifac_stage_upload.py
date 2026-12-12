"""SIFAC stage library upload job: ci/sifac_stage_upload.py and its workflow.

No network: every HTTP request goes to a fake opener, `ia` is a fake script, and the branch tip is
read from a local git repository."""
import contextlib
import email.message
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "ci"))

import sifac_stage_library as library  # noqa: E402
import sifac_stage_upload as job  # noqa: E402

try:
    import yaml
except ImportError:  # PyYAML is optional; the text checks below run without it.
    yaml = None

WORKFLOW = ROOT / ".github/workflows/sifac-stage-library-upload.yml"
REQUIREMENTS = ROOT / "ci/sifac_stage_upload.requirements.txt"
EMPTY = b'{\n  "schema": 1,\n  "archive_item": "",\n  "archive_session": "",\n  "github_release_tag": "",\n  "stages": []\n}\n'
BRANCH = "codex/stage-test"
ITEM = "elichika-sifac-stages"
TAG = "sifac-stages"
ACCESS, SECRET = "test-access-value-3f9a", "test-secret-value-7c21"
EMAIL = "Maintainer@Example.invalid"  # the account of the keys; archive.org lists it as the uploader
GIT_ENV = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@invalid", "GIT_COMMITTER_NAME": "Test",
           "GIT_COMMITTER_EMAIL": "test@invalid", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


class FakeResponse:
    def __init__(self, url, body, status=200, headers=None):
        self.url, self.status, self._body = url, status, io.BytesIO(body)
        self.headers = email.message.Message()
        for key, value in (headers or {}).items():
            self.headers[key] = value

    def read(self, size=-1):
        return self._body.read(size)

    def geturl(self):
        return self.url

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class FakeOpener:
    """routes: url -> answer, or a list of answers used in turn (the last one repeats). An answer is
    an HTTP error code (int), a dict (JSON), bytes (with a matching Content-Length) or a FakeResponse."""

    def __init__(self, routes):
        self.routes, self.calls, self.requests = routes, [], []

    def open(self, request, timeout=None):
        url = request.full_url
        self.calls.append(url)
        self.requests.append(request)
        answer = self.routes[url]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(url, answer, "error", email.message.Message(), None)
        if isinstance(answer, FakeResponse):
            return answer
        if isinstance(answer, dict):
            answer = json.dumps(answer).encode()
        return FakeResponse(url, answer, headers={"Content-Length": str(len(answer))})


def md5(data):
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


class StageUploadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.manifest = self.root / "manifest.json"
        self.manifest.write_bytes(EMPTY)
        self.data = {"st011": b"castle stage bytes " * 50, "st013": b"cyber stage bytes " * 40}
        inputs = self.root / "inputs"
        inputs.mkdir()
        stages = []
        for stage_id, source in (("st011", "011_grandcastle"), ("st013", "013_cyber")):
            (inputs / stage_id).write_bytes(self.data[stage_id])
            stages.append((stage_id, source, str(inputs / stage_id)))
        self.out = self.root / "add-out"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = library.main(["add", "--out", str(self.out), "--manifest", str(self.manifest), "--archive-item", ITEM,
                                 "--github-tag", TAG] + [part for stage in stages for part in ("--stage", *stage)])
        self.assertEqual(code, 0, output.getvalue())
        self.add_output = output.getvalue()
        self.library = library.load_manifest(self.manifest)
        self.session = self.library["archive_session"]
        self.bytes_of = {stage["file"]: self.data[stage["id"]] for stage in self.library["stages"]}

    # -- helpers ---------------------------------------------------------------------------------

    def plan(self):
        stages = []
        for stage in self.library["stages"]:
            urls = dict(library.source_urls(self.library, stage))
            stages.append({"id": stage["id"], "version": stage["version"], "file": stage["file"], "size": stage["size"],
                           "sha256": stage["sha256"], "archive_url": urls["archive.org"], "github_url": urls["github"]})
        return {"commit": "0" * 40, "branch": BRANCH, "item": ITEM, "session": self.session, "tag": TAG,
                "metadata": library.archive_metadata(self.session), "stages": stages}

    def github_routes(self, plan):
        return {stage["github_url"]: self.bytes_of[stage["file"]] for stage in plan["stages"]}

    def fetched(self, plan):
        folder = self.root / "stage-files"
        with contextlib.redirect_stdout(io.StringIO()):
            job.fetch(plan, folder, FakeOpener(self.github_routes(plan)))
        return folder

    def remote(self, files=(), **markers):
        metadata = {"identifier": [ITEM], "elichikaaccount": ["tagundo"], "elichikasession": [self.session],
                    "uploader": EMAIL.lower(), "mediatype": "data"}
        metadata.update(markers)
        return {"created": 1, "is_dark": False, "metadata": metadata,
                "files": [{"name": "elichika-sifac-stages_meta.xml", "source": "metadata", "size": "900", "md5": "0" * 32},
                          {"name": "sifacstage_st011_v0_0000000000000000.bin", "source": "original", "size": "3", "md5": "1" * 32}]
                + list(files)}

    def listed(self, name, data=None):
        data = self.bytes_of[name] if data is None else data
        return {"name": name, "source": "original", "size": str(len(data)), "md5": md5(data), "sha1": "x"}

    def quiet(self, function, *args, **kwargs):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = function(*args, **kwargs)
        return result, output.getvalue()

    def git(self, cwd, *args):
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=dict(os.environ, **GIT_ENV))
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def dispatch_repo(self, manifest_bytes):
        """origin (bare) with BRANCH holding the manifest, and a checkout of its tip."""
        origin, seed, checkout = self.root / "origin.git", self.root / "seed", self.root / "checkout"
        self.git(self.root, "init", "-q", "--bare", str(origin))
        self.git(self.root, "init", "-q", str(seed))
        (seed / "assetdata").mkdir()
        (seed / "assetdata/sifac_stage_library.json").write_bytes(manifest_bytes)
        self.git(seed, "add", "-A")
        self.git(seed, "commit", "-q", "-m", "manifest")
        self.git(seed, "push", "-q", origin.as_uri(), f"HEAD:refs/heads/{BRANCH}")
        self.git(self.root, "clone", "-q", "--branch", BRANCH, origin.as_uri(), str(checkout))
        return seed, checkout, self.git(checkout, "rev-parse", "HEAD")

    def environ(self, commit, manifest_bytes, **changes):
        environ = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF_TYPE": "branch", "GITHUB_REF_NAME": BRANCH,
                   "GITHUB_SHA": commit, "DISPATCH_BRANCH": BRANCH, "REVIEWED_MANIFEST_SHA256": hashlib.sha256(manifest_bytes).hexdigest()}
        environ.update(changes)
        return environ

    def no_git(self, *args, **kwargs):
        self.fail("git must not run before the dispatch and the manifest are accepted")

    # -- preflight -------------------------------------------------------------------------------

    def test_preflight_writes_the_plan_from_the_committed_manifest(self):
        data = self.manifest.read_bytes()
        seed, checkout, commit = self.dispatch_repo(data)
        plan_path = self.root / "work/plan.json"
        plan, output = self.quiet(job.preflight, checkout / job.MANIFEST_PATH, plan_path, self.environ(commit, data), repo=checkout)
        self.assertEqual(json.loads(plan_path.read_text()), plan)
        self.assertEqual((plan["item"], plan["session"], plan["tag"], plan["commit"]), (ITEM, self.session, TAG, commit))
        self.assertEqual(plan["metadata"], library.archive_metadata(self.session))
        self.assertEqual([stage["file"] for stage in plan["stages"]], [stage["file"] for stage in self.library["stages"]])
        for planned, stage in zip(plan["stages"], self.library["stages"]):
            self.assertEqual([("archive.org", planned["archive_url"]), ("github", planned["github_url"])],
                             library.source_urls(self.library, stage))
            self.assertEqual((planned["size"], planned["sha256"]), (stage["size"], stage["sha256"]))
        self.assertIn(f"2 stage file(s); archive.org item {ITEM}, GitHub release {TAG}", output)
        # An unrelated push after the dispatch is fine: only the manifest must be unchanged.
        (seed / "README").write_text("unrelated")
        self.git(seed, "add", "-A")
        self.git(seed, "commit", "-q", "-m", "unrelated")
        self.git(seed, "push", "-q", (self.root / "origin.git").as_uri(), f"HEAD:refs/heads/{BRANCH}")
        self.quiet(job.preflight, checkout / job.MANIFEST_PATH, self.root / "plan2.json", self.environ(commit, data), repo=checkout)
        # A changed manifest at the tip is refused.
        (seed / job.MANIFEST_PATH).write_bytes(EMPTY)
        self.git(seed, "commit", "-q", "-am", "manifest changed")
        self.git(seed, "push", "-q", (self.root / "origin.git").as_uri(), f"HEAD:refs/heads/{BRANCH}")
        with self.assertRaisesRegex(job.Refused, "changed on codex/stage-test after this run was dispatched"):
            self.quiet(job.preflight, checkout / job.MANIFEST_PATH, self.root / "plan3.json", self.environ(commit, data), repo=checkout)
        self.assertFalse((self.root / "plan3.json").exists())
        # The checkout must be the dispatched commit.
        with self.assertRaisesRegex(job.Refused, "not the dispatched commit"):
            self.quiet(job.preflight, checkout / job.MANIFEST_PATH, self.root / "plan4.json",
                       self.environ("1" * 40, data), repo=checkout)

    def test_preflight_plans_song_link_files_next_to_the_stage_files(self):
        import sifac_stage_links as links

        manifest = json.loads(self.manifest.read_text())
        stage = manifest["stages"][0]
        files = [b"pair timeline", b"pair stage bundle"]
        rows = [[table, key, source, 1000, hashlib.sha256(data).hexdigest(), len(data), []] for (table, key, source), data in zip(
            (("live_timeline", "12bffe66", "mvstudio_a6cd98219c25264e_33d61e34a347"),
             ("stage", "mvstage_c3846dfc4003c049", "mvstudio_6d4e4505ec0d48f1_2b5576671960")), files)]
        stage["link"] = {"format": links.FORMAT, "stage_sha256": stage["sha256"],
                         "songs": [{"live_id": 93580, "base": "b" * 64, "gates": "c" * 64, "assets": rows}]}
        picture = hashlib.sha256(b"thumbnail").hexdigest()
        stage["thumbnail"] = {"file": library.thumbnail_file(stage["id"], picture), "size": 600, "sha256": picture}
        data = library.dump_manifest(library.parse_manifest(json.dumps(manifest).encode()))
        self.manifest.write_bytes(data)
        _, checkout, commit = self.dispatch_repo(data)
        plan, _ = self.quiet(job.preflight, checkout / job.MANIFEST_PATH, self.root / "plan.json", self.environ(commit, data),
                             repo=checkout)
        # The stage thumbnail is planned like a link file, after them.
        thumbnail = plan["stages"].pop()
        self.assertEqual((thumbnail["file"], thumbnail["size"], thumbnail["sha256"], thumbnail["github_url"]),
                         (stage["thumbnail"]["file"], 600, picture,
                          f"https://github.com/tagundo/elichika/releases/download/{TAG}/{stage['thumbnail']['file']}"))
        linked = links.link_files(library.parse_manifest(data))
        self.assertEqual([item["file"] for item in plan["stages"]],
                         [stage["file"] for stage in self.library["stages"]] + [item["file"] for item in linked])
        for planned, item in zip(plan["stages"][2:], linked):
            self.assertEqual((planned["size"], planned["sha256"], planned["archive_url"]),
                             (item["size"], item["sha256"], f"https://archive.org/download/{ITEM}/{item['file']}"))
        # A link that breaks the rules stops the job before anything is planned.
        stage["link"]["songs"][0]["assets"].reverse()
        data = library.dump_manifest(library.parse_manifest(json.dumps(manifest).encode()))
        bad = self.root / "bad-manifest.json"
        bad.write_bytes(data)
        with self.assertRaisesRegex(job.Refused, "rows must be sorted"):
            job.preflight(bad, self.root / "plan-bad.json", self.environ(commit, data), run=self.no_git)
        self.assertFalse((self.root / "plan-bad.json").exists())

    def test_preflight_refusals_happen_before_git(self):
        data = self.manifest.read_bytes()
        refusals = {
            "a tag": ({"GITHUB_REF_TYPE": "tag"}, "not a branch"),
            "another event": ({"GITHUB_EVENT_NAME": "push"}, "dispatched by hand"),
            "a branch mismatch": ({"DISPATCH_BRANCH": "main"}, "is not the branch this run was dispatched on"),
            "an empty branch input": ({"DISPATCH_BRANCH": ""}, "is not the branch"),
            "a sha mismatch": ({"REVIEWED_MANIFEST_SHA256": "0" * 64}, "not the reviewed manifest"),
            "an upper-case sha": ({"REVIEWED_MANIFEST_SHA256": hashlib.sha256(data).hexdigest().upper()}, "64 lowercase hex"),
            "a short sha": ({"REVIEWED_MANIFEST_SHA256": "abc"}, "64 lowercase hex"),
        }
        for label, (changes, message) in refusals.items():
            with self.subTest(label), self.assertRaisesRegex(job.Refused, message):
                job.preflight(self.manifest, self.root / "plan.json", self.environ("0" * 40, data, **changes), run=self.no_git)
        manifest = json.loads(data)
        for label, change, message in (
                ("no archive.org item", {"archive_item": "", "archive_session": ""}, "names no archive.org item"),
                ("no GitHub release", {"github_release_tag": ""}, "names no GitHub release"),
                ("no stage", {"stages": []}, "lists no stage")):
            path = self.root / f"{label}.json"
            path.write_bytes(library.dump_manifest(dict(manifest, **change)))
            with self.subTest(label), self.assertRaisesRegex(job.Refused, message):
                job.preflight(path, self.root / "plan.json", self.environ("0" * 40, path.read_bytes()), run=self.no_git)
        compact = self.root / "compact.json"
        compact.write_bytes(json.dumps(manifest).encode())
        with self.assertRaisesRegex(job.Refused, "canonical"):
            job.preflight(compact, self.root / "plan.json", self.environ("0" * 40, compact.read_bytes()), run=self.no_git)
        broken = self.root / "broken.json"
        broken.write_bytes(data.replace(b'"size": ', b'"size": -'))
        with self.assertRaisesRegex(job.Refused, "size"):
            job.preflight(broken, self.root / "plan.json", self.environ("0" * 40, broken.read_bytes()), run=self.no_git)
        self.assertFalse((self.root / "plan.json").exists())

    def test_cli_runs_isolated_and_refuses_without_network(self):
        env = dict(os.environ, GITHUB_EVENT_NAME="push", GITHUB_REF_TYPE="branch", GITHUB_REF_NAME=BRANCH,
                   DISPATCH_BRANCH=BRANCH, REVIEWED_MANIFEST_SHA256="0" * 64)
        done = subprocess.run([sys.executable, "-I", str(ROOT / "ci/sifac_stage_upload.py"), "preflight", "--manifest",
                               str(self.manifest), "--plan", str(self.root / "plan.json")],
                              cwd=self.root, capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("refused: this job runs only when dispatched by hand", done.stderr)
        self.assertFalse((self.root / "plan.json").exists())

    # -- fetch -----------------------------------------------------------------------------------

    def test_fetch_downloads_exactly_the_plan_files(self):
        plan = self.plan()
        folder = self.root / "stage-files"
        opener = FakeOpener(self.github_routes(plan))
        md5s, output = self.quiet(job.fetch, plan, folder, opener)
        self.assertEqual(sorted(path.name for path in folder.iterdir()), sorted(self.bytes_of))
        for name, data in self.bytes_of.items():
            self.assertEqual((folder / name).read_bytes(), data)
            self.assertEqual(md5s[name], md5(data))
        self.assertEqual(opener.calls, [stage["github_url"] for stage in plan["stages"]])
        self.assertTrue(all(url.startswith(f"https://github.com/tagundo/elichika/releases/download/{TAG}/") for url in opener.calls))
        # The folder must be new or empty.
        with self.assertRaisesRegex(job.Refused, "not an empty folder"):
            job.fetch(plan, folder, FakeOpener(self.github_routes(plan)))

    def test_fetch_refuses_wrong_answers_and_leaves_no_file(self):
        plan = self.plan()
        first = plan["stages"][0]
        good = self.bytes_of[first["file"]]
        url = first["github_url"]
        cases = {
            "missing asset": (404, "HTTP 404.*gh command"),
            "server error": (500, "HTTP 500"),
            "short body": (FakeResponse(url, good[:-1]), "short body"),
            "long body": (FakeResponse(url, good + b"x"), "more than the pinned"),
            "other bytes": (bytes(len(good)), "SHA-256"),
            "content-length": (FakeResponse(url, good, headers={"Content-Length": str(len(good) + 1)}), "announces"),
            "redirected away": (FakeResponse("http://example.invalid/x", good), "refused URL"),
        }
        for label, (answer, message) in cases.items():
            folder = self.root / label
            routes = self.github_routes(plan)
            routes[url] = answer
            with self.subTest(label), self.assertRaisesRegex(job.Refused, message):
                self.quiet(job.fetch, plan, folder, FakeOpener(routes))
            self.assertEqual(list(folder.iterdir()), [], label)
        # A body that never ends is read only up to the pinned size + 1 byte.
        endless = FakeResponse(url, good + b"x" * (8 << 20))
        routes = self.github_routes(plan)
        routes[url] = endless
        with self.assertRaisesRegex(job.Refused, "more than the pinned"):
            self.quiet(job.fetch, plan, self.root / "endless", FakeOpener(routes))
        self.assertEqual(endless._body.tell(), len(good) + 1)

    def test_folder_must_hold_exactly_the_plan_files(self):
        plan = self.plan()
        folder = self.fetched(plan)
        job.verify_folder(plan, folder)
        (folder / "extra.bin").write_bytes(b"x")
        with self.assertRaisesRegex(job.Refused, "does not list: extra.bin"):
            job.verify_folder(plan, folder)
        (folder / "extra.bin").unlink()
        name = plan["stages"][0]["file"]
        (self.root / "elsewhere").write_bytes(self.bytes_of[name])
        (folder / name).unlink()
        (folder / name).symlink_to(self.root / "elsewhere")
        with self.assertRaisesRegex(job.Refused, "not a regular file"):
            job.verify_folder(plan, folder)
        (folder / name).unlink()
        with self.assertRaisesRegex(job.Refused, "missing"):
            job.verify_folder(plan, folder)
        (folder / name).write_bytes(self.bytes_of[name][::-1])
        with self.assertRaisesRegex(job.Refused, "pinned size and SHA-256"):
            job.verify_folder(plan, folder)

    def test_redirects_stay_on_the_stage_hosts(self):
        for url in ("https://archive.org/download/x/y", "https://ia800100.us.archive.org/1/items/x/y", "https://github.com/a",
                    "https://objects.githubusercontent.com/a", "https://release-assets.githubusercontent.com/a",
                    "https://archive.org:443/x"):
            self.assertEqual(job.url_refusal(url), "", url)
        for url, part in (("http://archive.org/x", "scheme"), ("https://evil.example/x", "host"),
                          ("https://archive.org.evil.example/x", "host"), ("https://user@archive.org/x", "userinfo"),
                          ("https://archive.org:8443/x", "port"), ("https://archİve.org/x", "host")):
            self.assertEqual(job.url_refusal(url), part, url)
        handler = job._StageRedirects()
        request = urllib.request.Request("https://github.com/tagundo/elichika/releases/download/t/f")
        with self.assertRaisesRegex(job.Refused, "redirect to a refused host"):
            handler.redirect_request(request, None, 302, "Found", {}, "https://evil.example/f")
        followed = handler.redirect_request(request, None, 302, "Found", {}, "https://release-assets.githubusercontent.com/f")
        self.assertEqual(followed.full_url, "https://release-assets.githubusercontent.com/f")
        self.assertTrue(any(isinstance(h, job._StageRedirects) for h in job.default_opener().handlers))

    # -- reconcile -------------------------------------------------------------------------------

    def metadata_url(self):
        return job.METADATA_BASE + ITEM

    def test_reconcile_new_item_uploads_everything(self):
        plan = self.plan()
        folder = self.fetched(plan)
        github_output = self.root / "github-output"
        result, output = self.quiet(job.reconcile, plan, folder, self.root / "upload.json",
                                    FakeOpener({self.metadata_url(): {}}), github_output=github_output)
        self.assertEqual(result, {"item": ITEM, "item_new": True, "upload": [s["file"] for s in plan["stages"]], "skip": []})
        self.assertEqual(json.loads((self.root / "upload.json").read_text()), result)
        self.assertIn("does not exist yet; the first upload creates it", output)
        for stage in plan["stages"]:
            self.assertIn(f"  {stage['file']}  {stage['size']}  {stage['sha256']}  upload", output)
        self.assertEqual(github_output.read_text(), "upload_count=2\n")

    def test_reconcile_skips_files_the_owned_item_has(self):
        plan = self.plan()
        folder = self.fetched(plan)
        have, missing = plan["stages"][0]["file"], plan["stages"][1]["file"]
        remote = self.remote([self.listed(have)])
        github_output = self.root / "github-output"
        result, output = self.quiet(job.reconcile, plan, folder, self.root / "upload.json",
                                    FakeOpener({self.metadata_url(): remote}), github_output=github_output)
        self.assertEqual((result["item_new"], result["upload"], result["skip"]), (False, [missing], [have]))
        self.assertIn("exists, ownership markers match", output)
        self.assertIn(f"{have}  {plan['stages'][0]['size']}  {plan['stages'][0]['sha256']}  skip", output)
        self.assertNotIn("example.invalid", output)  # the uploader email is never printed
        # Plain (non-list) marker values are accepted too; everything present means nothing to upload.
        remote = self.remote([self.listed(have), self.listed(missing)], identifier=ITEM, elichikasession=self.session)
        result, output = self.quiet(job.reconcile, plan, folder, self.root / "upload2.json",
                                    FakeOpener({self.metadata_url(): remote}), github_output=github_output)
        self.assertEqual((result["upload"], len(result["skip"])), ([], 2))
        self.assertIn("nothing to upload", output)
        self.assertEqual(github_output.read_text().splitlines(), ["upload_count=1", "upload_count=0"])

    def test_reconcile_refuses_foreign_or_conflicting_items(self):
        plan = self.plan()
        folder = self.fetched(plan)
        name = plan["stages"][0]["file"]
        other = self.listed(name, self.bytes_of[name][::-1])
        cases = {
            "foreign session": (self.remote(elichikasession=["f" * 32]), "elichikasession does not match"),
            "foreign account": (self.remote(elichikaaccount="someone"), "elichikaaccount does not match"),
            "no markers": (self.remote(elichikaaccount=None), "elichikaaccount does not match"),
            "other identifier": (self.remote(identifier="elichika-sifac-stages-2"), "identifier does not match"),
            "dark": (dict(self.remote(), is_dark=True), "dark"),
            "other md5": (self.remote([other]), "already has .* with other bytes"),
            "other size": (self.remote([dict(self.listed(name), size="1")]), "already has .* with other bytes"),
            "listed twice": (self.remote([self.listed(name), self.listed(name)]), "twice"),
            "no metadata": ({"files": []}, "no metadata"),
        }
        for label, (remote, message) in cases.items():
            with self.subTest(label), self.assertRaisesRegex(job.Refused, message):
                self.quiet(job.reconcile, plan, folder, self.root / "upload.json", FakeOpener({self.metadata_url(): remote}))
            self.assertFalse((self.root / "upload.json").exists())

    # -- upload ----------------------------------------------------------------------------------

    def fake_ia(self, exit_code=0):
        record = self.root / "ia-record.json"
        script = self.root / "bin" / "ia"
        script.parent.mkdir(exist_ok=True)
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            f"with open({str(record)!r}, 'w') as output:\n"
            "    json.dump({'argv': sys.argv[1:], 'keys_set': [bool(os.environ.get(n)) for n in "
            "('IA_ACCESS_KEY_ID', 'IA_SECRET_ACCESS_KEY')]}, output)\n"
            f"sys.exit({exit_code})\n")
        script.chmod(0o755)
        return script, record

    def keys(self, **changes):
        environ = dict(os.environ, IA_ACCESS_KEY_ID=ACCESS, IA_SECRET_ACCESS_KEY=SECRET)
        environ.update(changes)
        return environ

    def reconciled(self, plan, remote=None):
        folder = self.fetched(plan)
        self.quiet(job.reconcile, plan, folder, self.root / "upload.json", FakeOpener({self.metadata_url(): remote or {}}))
        return folder

    def whoami(self, email=EMAIL):
        return {"success": True, "value": {"username": email}}

    def run_upload(self, plan, folder, ia, metadata, whoami=None, environ=None, upload_path=None):
        """upload() with a fake archive.org: metadata is the answer (or the list of answers in turn)
        of the item metadata API, whoami the answer of the account check."""
        opener = FakeOpener({self.metadata_url(): metadata})
        auth_opener = FakeOpener({job.WHOAMI_URL: self.whoami() if whoami is None else whoami})
        account_path = self.root / "account.json"
        result, output = self.quiet(job.upload, plan, folder, upload_path or self.root / "upload.json", ia,
                                    self.keys() if environ is None else environ, account_path,
                                    opener=opener, auth_opener=auth_opener)
        return result, output, opener, auth_opener, account_path

    def assert_no_secret(self, *texts):
        for text in texts:
            for value in (ACCESS, SECRET, EMAIL, EMAIL.lower()):
                self.assertNotIn(value, text)

    def test_upload_runs_ia_with_the_printed_markers_and_no_keys_in_argv(self):
        plan = self.plan()
        folder = self.reconciled(plan)
        ia, record = self.fake_ia()
        listed = [self.listed(stage["file"]) for stage in plan["stages"]]
        argv, output, opener, auth_opener, account_path = self.run_upload(plan, folder, ia, [{}, self.remote(listed)])
        recorded = json.loads(record.read_text())
        files = [str(folder.resolve() / stage["file"]) for stage in plan["stages"]]
        metadata = [f"--metadata={key}:{value}" for key, value in library.archive_metadata(self.session).items()]
        self.assertEqual(recorded["argv"], ["upload", ITEM, *files, "--checksum", "--no-derive", "--verify",
                                            "--retries", "5", "--sleep", "60", *metadata])
        self.assertEqual(argv[1:], recorded["argv"])
        self.assertEqual(recorded["keys_set"], [True, True])
        # The same item, flags and markers as the ia upload line `sifac_stage_library.py add` printed.
        printed = shlex.split(next(line for line in self.add_output.splitlines() if "ia upload " in line))
        self.assertEqual(printed[:3], ["ia", "upload", ITEM])
        self.assertEqual([a for a in printed if a.startswith("--metadata=")], metadata)
        self.assertEqual([a for a in printed if a.startswith("--") and not a.startswith("--metadata=")], ["--checksum", "--no-derive"])
        # The account check asks archive.org the way `ia configure --check` does, once, before ia.
        (request,) = auth_opener.requests
        self.assertEqual(request.full_url, "https://archive.org/services/user.php?op=whoami")
        self.assertEqual(request.get_header("Authorization"), f"LOW {ACCESS}:{SECRET}")
        # The item is read before ia (new) and after it (now ours).
        self.assertEqual(opener.calls, [self.metadata_url(), self.metadata_url()])
        self.assertTrue(all(request.get_header("Authorization") is None for request in opener.requests))
        self.assertIn("does not exist yet; this upload creates it", output)
        # Only a digest of the account email is kept for confirm.
        self.assertEqual(json.loads(account_path.read_text()), {"account_sha256": job.account_digest(EMAIL)})
        self.assertEqual(job.load_account(account_path), hashlib.sha256(EMAIL.lower().encode()).hexdigest())
        self.assert_no_secret(record.read_text(), output, " ".join(argv), account_path.read_text())

    def test_upload_refusals(self):
        plan = self.plan()
        folder = self.reconciled(plan)
        ia, record = self.fake_ia()
        for name in job.KEY_VARIABLES:
            with self.subTest(name), self.assertRaisesRegex(job.Refused, f"{name} is empty"):
                self.run_upload(plan, folder, ia, {}, environ=self.keys(**{name: ""}))
        environ = self.keys()
        del environ["IA_SECRET_ACCESS_KEY"]
        with self.assertRaisesRegex(job.Refused, "IA_SECRET_ACCESS_KEY is empty"):
            self.run_upload(plan, folder, ia, {}, environ=environ)
        self.assertFalse(record.exists())
        # A file the plan does not list, or an extra file in the folder: refused before ia runs.
        listed = json.loads((self.root / "upload.json").read_text())
        (self.root / "bad-upload.json").write_text(json.dumps(dict(listed, upload=listed["upload"] + ["other.bin"])))
        with self.assertRaisesRegex(job.Refused, "does not"):
            self.run_upload(plan, folder, ia, {}, upload_path=self.root / "bad-upload.json")
        (folder / "other.bin").write_bytes(b"x")
        with self.assertRaisesRegex(job.Refused, "does not list: other.bin"):
            self.run_upload(plan, folder, ia, {})
        (folder / "other.bin").unlink()
        self.assertFalse(record.exists())
        # ia failing fails the job.
        failing, failing_record = self.fake_ia(exit_code=1)
        with self.assertRaisesRegex(job.Refused, "ia upload exited with 1"):
            self.run_upload(plan, folder, failing, {})
        self.assertTrue(failing_record.exists())

    def test_upload_refuses_keys_archive_org_does_not_accept(self):
        plan = self.plan()
        folder = self.reconciled(plan)
        ia, record = self.fake_ia()
        answers = {
            "rejected keys": 401,
            "server error": 503,
            "success false": {"success": False, "error": "bad keys"},
            "success not true": {"success": "yes", "value": {"username": EMAIL}},
            "no username": {"success": True, "value": {}},
            "empty username": {"success": True, "value": {"username": " "}},
            "not an object": json.dumps([EMAIL]).encode(),  # bytes: a list here means answers in turn
            "not JSON": b"<html>",
        }
        for label, answer in answers.items():
            with self.subTest(label), self.assertRaisesRegex(job.Refused, "account check: HTTP|did not accept the keys"):
                self.run_upload(plan, folder, ia, {}, whoami=answer)
        self.assertFalse(record.exists())
        self.assertFalse((self.root / "account.json").exists())
        # The keys never follow a redirect.
        handler = job._NoRedirects()
        request = urllib.request.Request(job.WHOAMI_URL, headers={"Authorization": f"LOW {ACCESS}:{SECRET}"})
        with self.assertRaisesRegex(job.Refused, "answered with a redirect") as caught:
            handler.redirect_request(request, None, 302, "Found", {}, "https://ia.archive.org/whoami")
        self.assert_no_secret(str(caught.exception))
        self.assertTrue(any(isinstance(h, job._NoRedirects) for h in job.no_redirect_opener().handlers))

    def test_upload_refuses_an_item_another_account_made(self):
        """Someone copies the public markers (item ID, elichikaaccount, the committed session) into an
        item of their own, and the stage files from the public GitHub release into it. Reconcile then
        finds nothing to upload; the upload step must still fail."""
        plan = self.plan()
        listed = [self.listed(stage["file"]) for stage in plan["stages"]]
        squatted = self.remote(listed, uploader="someone@example.invalid")
        folder = self.reconciled(plan, squatted)
        self.assertEqual(json.loads((self.root / "upload.json").read_text())["upload"], [])
        ia, record = self.fake_ia()
        for label, remote in (("other uploader", squatted), ("no uploader", self.remote(listed, uploader=None)),
                              ("list uploader", self.remote(listed, uploader=["someone@example.invalid"]))):
            with self.subTest(label), self.assertRaisesRegex(job.Refused, "not created by the archive.org account of the keys") as caught:
                self.run_upload(plan, folder, ia, remote)
            self.assert_no_secret(str(caught.exception))
            self.assertNotIn("someone@", str(caught.exception))
        self.assertFalse(record.exists())
        # The same account with other letter case is the same account.
        _, output, *_ = self.run_upload(plan, folder, ia, self.remote(listed, uploader=EMAIL.upper()))
        self.assertIn("created by the account of the keys", output)
        self.assertIn("nothing to upload", output)
        self.assertFalse(record.exists())

    def test_upload_refuses_an_item_made_by_another_account_during_the_upload(self):
        """The item does not exist at the check, then another account creates it with the same files
        before ia runs: ia --checksum skips them and exits 0, so the check after ia must fail."""
        plan = self.plan()
        folder = self.reconciled(plan)
        ia, record = self.fake_ia()
        listed = [self.listed(stage["file"]) for stage in plan["stages"]]
        with self.assertRaisesRegex(job.Refused, "not created by the archive.org account of the keys"):
            self.run_upload(plan, folder, ia, [{}, self.remote(listed, uploader="someone@example.invalid")])
        self.assertTrue(record.exists())
        # Still processing after ia ({}): confirm does the check.
        record.unlink()
        argv, *_ = self.run_upload(plan, folder, ia, [{}, {}])
        self.assertIsNotNone(argv)

    def test_upload_with_nothing_missing_still_checks_the_owner_and_does_not_run_ia(self):
        plan = self.plan()
        remote = self.remote([self.listed(stage["file"]) for stage in plan["stages"]])
        folder = self.reconciled(plan, remote)
        ia, record = self.fake_ia()
        argv, output, opener, auth_opener, account_path = self.run_upload(plan, folder, ia, remote)
        self.assertIsNone(argv)
        self.assertIn("created by the account of the keys", output)
        self.assertIn("nothing to upload", output)
        self.assertEqual((len(auth_opener.calls), len(opener.calls)), (1, 1))
        self.assertEqual(job.load_account(account_path), job.account_digest(EMAIL))
        self.assertFalse(record.exists())

    # -- confirm ---------------------------------------------------------------------------------

    def archive_routes(self, plan, metadata_answers):
        routes = {self.metadata_url(): metadata_answers}
        routes.update({stage["archive_url"]: self.bytes_of[stage["file"]] for stage in plan["stages"]})
        return routes

    def test_confirm_polls_until_listed_then_downloads_back(self):
        plan = self.plan()
        folder = self.fetched(plan)
        listed = [self.listed(stage["file"]) for stage in plan["stages"]]
        answers = [{}, self.remote(listed[:1]), self.remote(listed)]
        opener = FakeOpener(self.archive_routes(plan, answers))
        sleeps = []
        _, output = self.quiet(job.confirm, plan, folder, opener, job.account_digest(EMAIL), sleep=sleeps.append, clock=lambda: 0)
        self.assertEqual(sleeps, [job.CONFIRM_INTERVAL, job.CONFIRM_INTERVAL])
        self.assertEqual(opener.calls[-2:], [stage["archive_url"] for stage in plan["stages"]])
        self.assertTrue(all(url.startswith(f"https://archive.org/download/{ITEM}/") for url in opener.calls[-2:]))
        self.assertIn("archive.org serves the pinned", output)
        self.assertNotIn("example.invalid", output)

    def test_confirm_failures(self):
        plan = self.plan()
        folder = self.fetched(plan)
        listed = [self.listed(stage["file"]) for stage in plan["stages"]]
        # Wrong bytes downloaded back.
        routes = self.archive_routes(plan, [self.remote(listed)])
        first = plan["stages"][0]
        routes[first["archive_url"]] = bytes(first["size"])
        with self.assertRaisesRegex(job.Refused, "SHA-256"):
            self.quiet(job.confirm, plan, folder, FakeOpener(routes), job.account_digest(EMAIL), sleep=lambda _: None, clock=lambda: 0)
        # Still not listed after the time limit.
        clock = iter(range(0, 10 ** 6, 600))
        with self.assertRaisesRegex(job.Refused, "still processing.*re-run the workflow later"):
            self.quiet(job.confirm, plan, folder, FakeOpener(self.archive_routes(plan, [self.remote(listed[:1])])),
                       job.account_digest(EMAIL), sleep=lambda _: None, clock=lambda: next(clock))
        # Listed with other bytes, a foreign marker or another uploader (an item someone else made
        # with copied markers and the files from the public GitHub release): fails at once.
        other = dict(listed[0], md5="f" * 32)
        for remote, message in ((self.remote([other, listed[1]]), "other bytes"),
                                (self.remote(listed, elichikasession="f" * 32), "elichikasession does not match"),
                                (self.remote(listed, uploader="someone@example.invalid"), "not created by the archive.org account"),
                                (self.remote(listed, uploader=["someone@example.invalid"]), "not created by the archive.org account")):
            with self.assertRaisesRegex(job.Refused, message):
                self.quiet(job.confirm, plan, folder, FakeOpener(self.archive_routes(plan, [remote])),
                           job.account_digest(EMAIL), sleep=lambda _: self.fail("must not wait"), clock=lambda: 0)
        # An item that lists no uploader yet is still being processed.
        sleeps = []
        answers = [self.remote(listed, uploader=None), self.remote(listed)]
        self.quiet(job.confirm, plan, folder, FakeOpener(self.archive_routes(plan, answers)), job.account_digest(EMAIL),
                   sleep=sleeps.append, clock=lambda: 0)
        self.assertEqual(sleeps, [job.CONFIRM_INTERVAL])

    def test_main_reports_a_refusal_with_exit_code_1(self):
        plan = self.plan()
        plan_path = self.root / "plan.json"
        plan_path.write_text(json.dumps(plan))
        routes = self.github_routes(plan)
        routes[plan["stages"][1]["github_url"]] = 404
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = job.main(["fetch", "--plan", str(plan_path), "--dir", str(self.root / "files")], environ={},
                            opener=FakeOpener(routes))
        self.assertEqual(code, 1)
        self.assertIn("sifac_stage_upload fetch: refused:", output.getvalue())
        self.assertIn(f"GitHub release {TAG}", output.getvalue())

    # -- environment ---------------------------------------------------------------------------

    def environment_answer(self, reviewers=True, policy="custom"):
        rules = [{"id": 1, "node_id": "x", "type": "wait_timer", "wait_timer": 0}]
        if reviewers:
            rules.append({"id": 2, "node_id": "y", "type": "required_reviewers", "prevent_self_review": False,
                          "reviewers": [{"type": "User", "reviewer": {"login": "tagundo"}}]})
        if policy:
            rules.append({"id": 3, "node_id": "z", "type": "branch_policy"})
        branch_policy = {"custom": {"protected_branches": False, "custom_branch_policies": True},
                         "protected": {"protected_branches": True, "custom_branch_policies": False},
                         "all": None, "none-set": {"protected_branches": False, "custom_branch_policies": False}}[policy or "all"]
        return {"id": 9, "name": "sifac-stage-archive", "protection_rules": rules, "deployment_branch_policy": branch_policy}

    ENVIRONMENT_URL = "https://api.github.com/repos/tagundo/elichika/environments/sifac-stage-archive"
    TOKEN = "test-github-token-91ad"

    def test_environment_needs_a_reviewer_and_chosen_branches(self):
        for policy in ("custom", "protected"):
            opener = FakeOpener({self.ENVIRONMENT_URL: self.environment_answer(policy=policy)})
            _, output = self.quiet(job.check_environment, "tagundo/elichika", "sifac-stage-archive", self.TOKEN, opener)
            self.assertIn("needs a reviewer's approval and allows only chosen branches", output)
            (request,) = opener.requests
            self.assertEqual(request.get_header("Authorization"), f"Bearer {self.TOKEN}")
            self.assertEqual(request.full_url, self.ENVIRONMENT_URL)
            self.assertNotIn(self.TOKEN, output)
        cases = {
            "no reviewer": (self.environment_answer(reviewers=False), "does not need a reviewer"),
            "every branch": (self.environment_answer(policy=None), "lets every branch"),
            "no branch flag": (self.environment_answer(policy="none-set"), "lets every branch"),
            "no rules": ({"name": "sifac-stage-archive", "protection_rules": [], "deployment_branch_policy": None},
                         "does not need a reviewer"),
            "rules not a list": ({"protection_rules": {"type": "required_reviewers"}}, "does not need a reviewer"),
            "missing (auto-created later)": (404, "does not exist"),
            "no permission": (403, "HTTP 403.*actions: read"),
            "not an object": (json.dumps([]).encode(), "not an object"),
            "not JSON": (b"<html>", "not an object"),
        }
        for label, (answer, message) in cases.items():
            with self.subTest(label), self.assertRaisesRegex(job.Refused, message) as caught:
                self.quiet(job.check_environment, "tagundo/elichika", "sifac-stage-archive", self.TOKEN,
                           FakeOpener({self.ENVIRONMENT_URL: answer}))
            self.assertNotIn(self.TOKEN, str(caught.exception))
        for repository, token, message in (("tagundo/elichika/x", self.TOKEN, "not owner/name"), ("", self.TOKEN, "not owner/name"),
                                           ("tagundo/elichika", "", "GITHUB_TOKEN is empty")):
            with self.subTest(repository=repository, token=bool(token)), self.assertRaisesRegex(job.Refused, message):
                job.check_environment(repository, "sifac-stage-archive", token, FakeOpener({}))

    def test_environment_command_reads_the_job_variables(self):
        opener = FakeOpener({self.ENVIRONMENT_URL: self.environment_answer(reviewers=False)})
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = job.main(["environment", "--name", "sifac-stage-archive"],
                            environ={"GITHUB_REPOSITORY": "tagundo/elichika", "GITHUB_TOKEN": self.TOKEN}, opener=opener)
        self.assertEqual(code, 1)
        self.assertIn("sifac_stage_upload environment: refused: GitHub environment sifac-stage-archive does not need a reviewer",
                      output.getvalue())
        self.assertNotIn(self.TOKEN, output.getvalue())

    # -- workflow and requirements ---------------------------------------------------------------

    SPARSE = ["/assetdata/sifac_stage_library.json", "/ci/sifac_stage_upload.py",
              "/ci/sifac_stage_upload.requirements.txt", "/sifac_stage_library.py"]

    def test_workflow_text(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        for line in text.splitlines():
            if re.match(r"\s*-?\s*uses:", line):
                self.assertRegex(line, r"uses:\s*[\w.-]+/[\w.-]+@[0-9a-f]{40}(\s|$)", line)
        self.assertNotIn("set -x", text)
        # Each job's sparse checkout holds exactly the job's files. Each must exist and be tracked: an
        # ignored file (.gitignore has *.txt and *.json) would be missing from the checkout.
        sparse = re.findall(r"^\s+(/[\w./-]+)$", text, re.M)
        self.assertEqual(sorted(sparse), sorted(self.SPARSE * 2))
        for path in set(sparse):
            self.assertTrue((ROOT / path[1:]).is_file(), path)
            ignored = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", path[1:]], capture_output=True)
            self.assertNotEqual(ignored.returncode, 0, f"{path} is ignored by .gitignore")
        self.assertNotIn("--debug", text)
        secret_lines = [line.strip() for line in text.splitlines() if "secrets." in line]
        self.assertEqual(secret_lines, ["IA_ACCESS_KEY_ID: ${{ secrets.ELICHIKA_ARCHIVE_ACCESS_KEY }}",
                                        "IA_SECRET_ACCESS_KEY: ${{ secrets.ELICHIKA_ARCHIVE_SECRET_KEY }}"])
        self.assertNotIn("secrets: inherit", text)
        self.assertNotIn("toJSON(secrets)", text)

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_workflow_structure(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        trigger = workflow[True]  # PyYAML reads the key `on` as True
        self.assertEqual(list(trigger), ["workflow_dispatch", "push"])
        # workflow_dispatch works only for a workflow GitHub has registered, which needs the file on
        # the default branch or a run of another event. The push trigger gives that run, only for a
        # change of this file on the dispatch branch, and every job skips on it.
        self.assertEqual(trigger["push"], {"branches": ["codex/sifac-monitor-source-sampling"],
                                           "paths": [".github/workflows/sifac-stage-library-upload.yml"]})
        self.assertEqual(sorted(trigger["push"]), ["branches", "paths"])
        inputs = trigger["workflow_dispatch"]["inputs"]
        self.assertEqual(sorted(inputs), ["branch", "dry_run", "manifest_sha256"])
        self.assertTrue(inputs["branch"]["required"] and inputs["manifest_sha256"]["required"])
        self.assertEqual((inputs["dry_run"]["type"], inputs["dry_run"]["default"]), ("boolean", True))
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertEqual(workflow["concurrency"], {"group": "sifac-stage-library-upload-${{ github.event_name }}",
                                                   "cancel-in-progress": False})
        jobs = workflow["jobs"]
        self.assertEqual(list(jobs), ["plan", "upload"])
        plan, upload = jobs["plan"], jobs["upload"]
        for name, body in jobs.items():
            with self.subTest(job=name):
                self.assertTrue(body["if"].startswith("github.repository == 'tagundo/elichika' && "
                                                      "github.event_name == 'workflow_dispatch'"), body["if"])
                self.assertNotIn("||", body["if"])
                # INPUT_* is how an action reads its own inputs; the job's variables must not look like one.
                self.assertEqual(sorted(body["env"]), ["DISPATCH_BRANCH", "REVIEWED_MANIFEST_SHA256"])
                self.assertNotIn("secrets.", json.dumps(body["env"]))
                checkout = body["steps"][0]
                self.assertTrue(checkout["uses"].startswith("actions/checkout@"))
                self.assertEqual((checkout["with"]["ref"], checkout["with"]["persist-credentials"]), ("${{ github.sha }}", False))
                self.assertEqual(sorted(checkout["with"]["sparse-checkout"].split()), self.SPARSE)
                for step in body["steps"]:
                    if "run" in step:
                        self.assertNotIn("${{", step["run"], step.get("name"))
                runs = [step.get("run", "") for step in body["steps"]]
                order = [next(i for i, run in enumerate(runs) if f"sifac_stage_upload.py {command}" in run)
                         for command in ("preflight", "fetch", "reconcile")]
                self.assertEqual(order, sorted(order))
        # The plan job: no secret, no environment, no extra permission, nothing uploaded.
        self.assertNotIn("secrets.", json.dumps(plan))
        self.assertNotIn("environment", plan)
        self.assertNotIn("permissions", plan)
        self.assertFalse(any(f"sifac_stage_upload.py {command}" in step.get("run", "") for step in plan["steps"]
                             for command in ("upload", "confirm", "environment")))
        self.assertTrue(any(step.get("if") == "${{ inputs.dry_run }}" for step in plan["steps"]))
        # The upload job: after the plan job, never on a dry run, only through the protected environment,
        # and the environment it checks is the one it names.
        self.assertEqual(upload["needs"], "plan")
        self.assertIn("!inputs.dry_run", upload["if"])
        self.assertNotIn("always()", upload["if"])
        self.assertEqual(upload["environment"], "sifac-stage-archive")
        self.assertEqual(upload["permissions"], {"contents": "read", "actions": "read"})
        steps = upload["steps"]
        runs = [step.get("run", "") for step in steps]
        guard = next(i for i, run in enumerate(runs) if "sifac_stage_upload.py environment" in run)
        self.assertIn(f"--name {upload['environment']}", runs[guard])
        self.assertEqual(steps[guard]["env"], {"GITHUB_TOKEN": "${{ github.token }}"})
        secret_steps = [step for step in steps if "secrets." in json.dumps(step)]
        (key_step,) = secret_steps
        self.assertEqual(sorted(key_step["env"]), ["IA_ACCESS_KEY_ID", "IA_SECRET_ACCESS_KEY"])
        self.assertIn("sifac_stage_upload.py upload", key_step["run"])
        self.assertIn("--account-out", key_step["run"])
        order = [next(i for i, run in enumerate(runs) if f"sifac_stage_upload.py {command}" in run)
                 for command in ("environment", "preflight", "fetch", "reconcile", "upload", "confirm")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(steps.index(key_step), order[4])
        self.assertIn("--account", runs[order[5]])
        # The guard, the key step and confirm run on every real run (nothing to upload still checks the owner).
        for index in (guard, order[4], order[5]):
            self.assertNotIn("if", steps[index], steps[index].get("name"))
        install = next(step for step in steps if "pip install" in step.get("run", ""))
        self.assertIn("--require-hashes", install["run"])
        self.assertLess(steps.index(install), order[4])

    def test_requirements_are_hash_pinned(self):
        lines = [line for line in REQUIREMENTS.read_text().splitlines() if line and not line.startswith("#")]
        names = []
        for line in lines:
            self.assertRegex(line, r"^[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]* --hash=sha256:[0-9a-f]{64}$")
            names.append(line.split("==")[0].lower())
        self.assertIn("internetarchive==5.13.0", lines[0])
        for dependency in ("requests", "urllib3", "certifi", "idna", "charset-normalizer", "jsonpatch", "jsonpointer", "tqdm"):
            self.assertIn(dependency, names)

    def test_readme_describes_the_actions_route(self):
        readme = (ROOT / "docs/sifac_stage_library.ko.md").read_text(encoding="utf-8")
        for text in ("## 6. GitHub Actions로 archive.org에 올리기", "sifac-stage-library-upload.yml", "manifest_sha256", "dry_run",
                     "gh workflow run sifac-stage-library-upload.yml", "sha256sum assetdata/sifac_stage_library.json",
                     "nothing to upload", "sifac-stage-archive", "Required reviewers", "Review deployments",
                     "uploader", "gh workflow list --repo tagundo/elichika --all"):
            self.assertIn(text, readme)
        # The doc names the same push branch as the workflow.
        branch = re.search(r"^  push:\n    branches:\n      - (\S+)$", WORKFLOW.read_text(encoding="utf-8"), re.M).group(1)
        self.assertIn(f"`{branch}`", readme)


if __name__ == "__main__":
    unittest.main()
