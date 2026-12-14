"""SIFAC MV song library: the pinned manifest (sifac_song_packs.py), the download from the two hosts
(served here by a local fake host), the admin job "Download SIFAC MV songs" that installs real
packs into a fixture runtime, and the song mode of the upload job (ci/sifac_stage_upload.py)."""
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "ci"))

from adminui import serverctl  # noqa: E402
from adminui.jobs import JobManager  # noqa: E402
from adminui.server import Handler  # noqa: E402
from mv_pack_fixture import Song, make_stock, make_userdata, write_pack  # noqa: E402
import mv_song_pack  # noqa: E402
import sifac_song_packs as songs  # noqa: E402
import sifac_stage_library  # noqa: E402
import sifac_stage_upload as upload_job  # noqa: E402

TOOL = "download_sifac_songs"
STAGE = "sifacstage_st011_v1_" + "ab" * 8


class FakeHost:
    """archive.org (/archive/<item>/<file>) and the GitHub release (/github/<tag>/<file>) over plain
    HTTP on 127.0.0.1, with byte ranges. ``cut`` closes the connection once after that many bytes;
    a path in ``garbage`` answers with a line that is not an HTTP status line."""

    def __init__(self, test):
        self.files, self.cut, self.requests, self.garbage = {}, {}, [], set()
        self.reject_range = set()
        host = self

        class Serve(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                host.requests.append((self.path, self.headers.get("Range")))
                if self.path in host.garbage:
                    self.wfile.write(b"NOT-HTTP garbage\r\n\r\n")
                    self.close_connection = True
                    return
                data = host.files.get(self.path)
                if data is None:
                    self.send_error(404)
                    return
                start, wanted = 0, self.headers.get("Range")
                if wanted:
                    start = int(re.fullmatch(r"bytes=(\d+)-", wanted)[1])
                    if self.path in host.reject_range or start >= len(data):
                        self.send_error(416)
                        return
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                else:
                    self.send_response(200)
                self.send_header("Content-Length", str(len(data) - start))
                self.end_headers()
                cut = host.cut.pop(self.path, None)
                self.wfile.write(data[start:] if cut is None else data[start:start + cut])
                self.close_connection = cut is not None

        class Quiet(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass  # a client that gives up on a cut transfer

        self.server = Quiet(("127.0.0.1", 0), Serve)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        test.addCleanup(lambda: (self.server.shutdown(), thread.join(3), self.server.server_close()))
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        real = songs.url_refusal
        for patcher in (patch.object(songs, "ARCHIVE_DOWNLOAD_BASE", self.base + "/archive/"),
                        patch.object(songs, "GITHUB_DOWNLOAD_BASE", self.base + "/github/"),
                        patch.object(songs, "url_refusal", lambda url: "" if url.startswith(self.base) else real(url)),
                        patch.dict(os.environ, {"no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1"})):
            patcher.start()
            test.addCleanup(patcher.stop)

    def publish(self, manifest, song, data, *, archive=True, github=True):
        if archive:
            self.files[f"/archive/{manifest['archive_item']}/{song['file']}"] = data
        if github:
            self.files[f"/github/{manifest['github_release_tag']}/{song['file']}"] = data


def _empty_manifest(path):
    path.write_bytes(songs.dump_manifest({"schema": 1, "archive_item": "elichika-sifac-songs", "archive_session": "",
                                          "github_release_tag": "sifac-songs", "songs": []}))
    return path


def _with_catalog_key(song, key, value):
    """The song's catalog gets one top-level key the install's catalog check does not know."""
    catalog = json.loads(song.catalog)
    catalog[key] = value
    song.catalog = json.dumps(catalog).encode()
    return song


def _runtime(base):
    root = base / "runtime"
    root.mkdir()
    make_stock(root)
    make_userdata(root)
    return root


class ManifestTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.manifest = _empty_manifest(self.base / "songs.json")

    def test_committed_manifest_is_valid_and_names_both_hosts(self):
        self.assertEqual(songs.check(), [])
        manifest = songs.load_manifest(songs.DEFAULT_MANIFEST)
        self.assertEqual((manifest["archive_item"], manifest["github_release_tag"]), ("elichika-sifac-songs", "sifac-songs"))
        self.assertEqual(songs.dump_manifest(manifest), songs.DEFAULT_MANIFEST.read_bytes())

    def test_add_pins_each_pack_and_builds_the_upload_folder(self):
        first = write_pack(self.base / "in/daring.sifasmv", Song(93004, title="Daring!!"))
        second = write_pack(self.base / "in/other.sifasmv", Song(93010, title="Other"))
        report = songs.add(self.manifest, [second, first], out=self.base / "out")
        self.assertEqual((report["added"], report["updated"]), ([93010, 93004], []))
        manifest = songs.load_manifest(self.manifest)
        self.assertRegex(manifest["archive_session"], r"\A[0-9a-f]{32}\Z")
        entry = manifest["songs"][0]
        size, sha = sifac_stage_library.sha256_file(first)
        md5 = hashlib.md5(first.read_bytes(), usedforsecurity=False).hexdigest()
        self.assertEqual(entry, {"live_id": 93004, "title": "Daring!!", "file": f"sifacsong_93004_{sha[:16]}.sifasmv",
                                 "size": size, "sha256": sha, "md5": md5, "catalogs": [Song(93004, title="Daring!!").digest],
                                 "stages": []})
        self.assertEqual([song["live_id"] for song in manifest["songs"]], [93004, 93010])
        self.assertEqual(sorted(path.name for path in (self.base / "out/files").iterdir()),
                         sorted(song["file"] for song in manifest["songs"]))
        self.assertEqual(songs.check(self.manifest, self.base / "out/files"), [])
        self.assertIn(f"{sha}  files/{entry['file']}", (self.base / "out/SHA256SUMS").read_text())
        # The same pack again changes nothing; a rebuilt pack gets a new file name (nothing is overwritten).
        session = manifest["archive_session"]
        self.assertEqual(songs.add(self.manifest, [first])["unchanged"], [93004])
        rebuilt = write_pack(self.base / "in/daring2.sifasmv", Song(93004, title="Daring!!", revision=2))
        report = songs.add(self.manifest, [rebuilt], out=self.base / "out2")
        self.assertEqual(report["updated"], [93004])
        manifest = songs.load_manifest(self.manifest)
        self.assertNotEqual(manifest["songs"][0]["file"], entry["file"])
        self.assertEqual(manifest["archive_session"], session)
        self.assertEqual([path.name for path in (self.base / "out2/files").iterdir()], [manifest["songs"][0]["file"]])

    def test_add_refuses_a_pack_it_cannot_read_and_changes_nothing(self):
        before = self.manifest.read_bytes()
        good = write_pack(self.base / "good.sifasmv", Song(93004))
        broken = self.base / "broken.sifasmv"
        broken.write_bytes(b"not an MV package")
        for packs in ([good, broken], [good, good]):
            with self.assertRaises(ValueError):
                songs.add(self.manifest, packs, out=self.base / "out")
            self.assertEqual(self.manifest.read_bytes(), before)
            self.assertFalse((self.base / "out").exists())
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            self.assertEqual(songs.main(["add", "--manifest", str(self.manifest), str(broken)]), 1)
        self.assertIn("cannot read this MV package", output.getvalue())

    def test_add_refuses_a_pack_whose_catalog_the_install_refuses(self):
        """add runs the install's catalog check, so it never pins a pack that every user would download
        and then fail to install."""
        with patch.dict(os.environ, {"SUKUSTA_BACKUP_ROOT": str(self.base / "backups"),
                                     "SUKUSTA_DIR": str(self.base / "library")}):
            root = _runtime(self.base)
            before = self.manifest.read_bytes()
            for name, song in (("extra-key", _with_catalog_key(Song(93010), "unexpectedTopLevel", 1)),
                               ("stage-note", _with_catalog_key(Song(93004), "stageLibraryNote", STAGE))):
                with self.subTest(name):
                    pack = write_pack(self.base / f"{name}.sifasmv", song)
                    with self.assertRaisesRegex(ValueError, "cannot read this MV package: Invalid GL MV catalog delta"):
                        songs.add(self.manifest, [pack])
                    self.assertEqual(self.manifest.read_bytes(), before)
                    with self.assertRaisesRegex(ValueError, "Invalid GL MV catalog delta"):
                        mv_song_pack.install_package(root, pack)
            good = write_pack(self.base / "good.sifasmv", Song(93020))
            songs.add(self.manifest, [good])
            mv_song_pack.install_package(root, good, expected_sha256=songs.load_manifest(self.manifest)["songs"][0]["sha256"])

    def test_packs_naming_stage_library_packs_are_refused_until_the_install_takes_them(self):
        # The catalog passes the install's check, but names a SIFAC stage library pack.
        pack = write_pack(self.base / "staged.sifasmv", Song(93004, title=STAGE))
        before = self.manifest.read_bytes()
        with self.assertRaisesRegex(ValueError, "stage library packs, which the MV install cannot use yet.*" + STAGE):
            songs.add(self.manifest, [pack])
        self.assertEqual(self.manifest.read_bytes(), before)
        # check (also the upload workflow's preflight) reports a manifest song that lists stages.
        songs.add(self.manifest, [write_pack(self.base / "plain.sifasmv", Song(93010))])
        manifest = songs.load_manifest(self.manifest)
        manifest["songs"][0]["stages"] = [STAGE]
        self.manifest.write_bytes(songs.dump_manifest(manifest))
        problems = songs.check(self.manifest)
        self.assertEqual(len(problems), 1)
        self.assertIn("93010: names SIFAC stage library packs", problems[0])
        self.assertIn(STAGE, problems[0])

    def test_manifest_rules(self):
        good = {"schema": 1, "archive_item": "elichika-sifac-songs", "archive_session": "0" * 32,
                "github_release_tag": "sifac-songs",
                "songs": [{"live_id": 93004, "title": "Daring", "file": "sifacsong_93004_" + "a" * 16 + ".sifasmv",
                           "size": 10, "sha256": "a" * 64, "md5": "c" * 32, "catalogs": ["b" * 64], "stages": []}]}
        songs.validate(good)
        for change in ({"github_release_tag": "v1"}, {"archive_session": ""}, {"schema": 2}, {"extra": 1},
                       {"songs": [dict(good["songs"][0], file="other.sifasmv")]},
                       {"songs": [dict(good["songs"][0], md5="C" * 32)]},
                       {"songs": [dict(good["songs"][0], live_id=1)]},
                       {"songs": [dict(good["songs"][0], stages=["sifacstage_x"])]},
                       {"songs": [good["songs"][0], good["songs"][0]]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                songs.validate(dict(good, **change))

    def test_url_allowlist(self):
        for url in ("https://archive.org/download/a/b", "https://ia800.us.archive.org/x", "https://github.com/x",
                    "https://objects.githubusercontent.com/x", "https://release-assets.githubusercontent.com/x"):
            self.assertEqual(songs.url_refusal(url), "", url)
        for url, part in (("http://archive.org/x", "scheme"), ("https://evil.example/x", "host"),
                          ("https://archive.org:8443/x", "port"), ("https://u:p@github.com/x", "userinfo"),
                          ("https://archive.org.evil.example/x", "host")):
            self.assertEqual(songs.url_refusal(url), part, url)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.host = FakeHost(self)
        manifest = _empty_manifest(self.base / "songs.json")
        self.pack = write_pack(self.base / "in.sifasmv", Song(93004))
        songs.add(manifest, [self.pack])
        self.manifest = songs.load_manifest(manifest)
        self.song = self.manifest["songs"][0]
        self.data = self.pack.read_bytes()
        self.folder = self.base / "downloads"

    def test_github_is_used_when_archive_org_fails(self):
        self.host.publish(self.manifest, self.song, self.data, archive=False)
        logged = []
        path, fetched = songs.download(self.manifest, self.song, self.folder, log=logged.append)
        self.assertTrue(fetched)
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual([request[0].split("/")[1] for request in self.host.requests], ["archive", "github"])
        self.assertIn("archive.org: HTTP 404", logged[0])
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [self.song["file"]])
        # A verified copy is reused without any request.
        count = len(self.host.requests)
        self.assertEqual(songs.download(self.manifest, self.song, self.folder), (path, False))
        self.assertEqual(len(self.host.requests), count)

    def test_an_answer_that_is_not_http_tries_the_next_source(self):
        # http.client raises BadStatusLine (an HTTPException, not an OSError) and urllib does not wrap it.
        self.host.publish(self.manifest, self.song, self.data)
        archive = f"/archive/{self.manifest['archive_item']}/{self.song['file']}"
        self.host.garbage.add(archive)
        logged = []
        path, fetched = songs.download(self.manifest, self.song, self.folder, log=logged.append)
        self.assertTrue(fetched)
        self.assertEqual(path.read_bytes(), self.data)
        self.assertIn("archive.org: not a valid HTTP answer (BadStatusLine)", logged[0])
        self.host.garbage.add(f"/github/{self.manifest['github_release_tag']}/{self.song['file']}")
        path.unlink()
        with self.assertRaisesRegex(songs.DownloadError, "archive.org: not a valid HTTP answer.*github: not a valid"):
            songs.download(self.manifest, self.song, self.folder, log=lambda line: None)

    def test_corrupt_archive_prefix_does_not_poison_github_fallback(self):
        self.host.publish(self.manifest, self.song, b"!" + self.data[1:], github=False)
        self.host.publish(self.manifest, self.song, self.data, archive=False)
        archive, github = self.host.files
        self.host.cut[archive] = 1000
        progress = []
        path, fetched = songs.download(self.manifest, self.song, self.folder,
                                       log=lambda line: None, progress=progress.append)
        self.assertTrue(fetched)
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual(self.host.requests, [(archive, None), (github, "bytes=1000-"), (github, None)])
        self.assertEqual(sum(progress), len(self.data))

    def test_corrupt_whole_part_restarts_on_the_first_host(self):
        self.host.publish(self.manifest, self.song, self.data, github=False)
        self.folder.mkdir()
        (self.folder / (self.song["file"] + ".part")).write_bytes(b"!" + self.data[1:])
        path, fetched = songs.download(self.manifest, self.song, self.folder, log=lambda line: None)
        self.assertTrue(fetched)
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual(self.host.requests, [(next(iter(self.host.files)), None)])

    def test_refused_range_restarts_locally_then_reuses_verified_file(self):
        self.host.publish(self.manifest, self.song, self.data)
        archive = next(iter(self.host.files))
        self.host.reject_range.add(archive)
        self.folder.mkdir()
        (self.folder / (self.song["file"] + ".part")).write_bytes(self.data[:1000])
        for expected in (True, False):
            progress = []
            path, fetched = songs.download(self.manifest, self.song, self.folder,
                                           log=lambda line: None, progress=progress.append)
            self.assertEqual(fetched, expected)
            self.assertEqual(path.read_bytes(), self.data)
            self.assertEqual(sum(progress), len(self.data))
            self.assertEqual(self.host.requests, [(archive, "bytes=1000-"), (archive, None)])

    def test_corrupt_resume_is_retried_only_once(self):
        self.host.publish(self.manifest, self.song, b"!" + self.data[1:], github=False)
        self.folder.mkdir()
        (self.folder / (self.song["file"] + ".part")).write_bytes(b"!")
        with self.assertRaisesRegex(songs.DownloadError, 'SHA-256'):
            songs.download(self.manifest, self.song, self.folder, log=lambda line: None)
        self.assertEqual([r for _, r in self.host.requests], ['bytes=1-', None, None])
        self.assertFalse(list(self.folder.iterdir()))

    def test_a_broken_transfer_resumes_with_a_byte_range(self):
        self.host.publish(self.manifest, self.song, self.data, github=False)
        archive = next(iter(self.host.files))
        self.host.cut[archive] = 1000
        with self.assertRaisesRegex(songs.DownloadError, "archive.org: stopped after 1000"):
            songs.download(self.manifest, self.song, self.folder, log=lambda line: None)
        partial = self.folder / (self.song["file"] + ".part")
        self.assertEqual(partial.read_bytes(), self.data[:1000])
        path, fetched = songs.download(self.manifest, self.song, self.folder)
        self.assertEqual(self.host.requests[-1], (archive, "bytes=1000-"))
        self.assertEqual(path.read_bytes(), self.data)
        self.assertFalse(partial.exists())

    def test_wrong_bytes_are_refused_and_not_kept(self):
        wrong = bytearray(self.data)
        wrong[-1] ^= 1
        self.host.publish(self.manifest, self.song, bytes(wrong))
        with self.assertRaisesRegex(songs.DownloadError, "SHA-256"):
            songs.download(self.manifest, self.song, self.folder, log=lambda line: None)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.host.publish(self.manifest, self.song, self.data + b"x", github=False)
        with self.assertRaisesRegex(songs.DownloadError, "announces"):
            songs.download(self.manifest, self.song, self.folder, log=lambda line: None)

    def test_cancel_keeps_the_part(self):
        self.host.publish(self.manifest, self.song, self.data)
        with self.assertRaises(songs.Cancelled):
            songs.download(self.manifest, self.song, self.folder, cancelled=lambda: True)
        self.assertFalse((self.folder / self.song["file"]).exists())


class Controller:
    def __init__(self):
        self.running, self.pending, self.operations = True, False, []

    def begin_job(self):
        return True

    def is_running(self):
        return self.running

    def stop(self):
        self.operations.append("stop")
        self.running = False
        return True

    def start(self):
        self.pending = True
        return True

    def restart_is_pending(self):
        return self.pending

    def finish_job(self, succeeded):
        if self.pending and succeeded:
            self.operations.append("restart")
            self.running = True
        return self.running


class DownloadJobTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "runtime"
        self.root.mkdir()
        make_stock(self.root)
        make_userdata(self.root)
        self.host = FakeHost(self)
        self.manifest_path = _empty_manifest(self.base / "songs.json")
        self.packs = {live: write_pack(self.base / f"in/{live}.sifasmv", Song(live, title=f"Song {live}"))
                      for live in (93004, 93010)}
        songs.add(self.manifest_path, list(self.packs.values()))
        self.manifest = songs.load_manifest(self.manifest_path)
        for song in self.manifest["songs"]:
            self.host.publish(self.manifest, song, self.packs[song["live_id"]].read_bytes())
        self.controller = Controller()
        self.manager = JobManager(self.root)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        for patcher in (patch.object(songs, "DEFAULT_MANIFEST", self.manifest_path),
                        patch.dict(os.environ, {"SUKUSTA_BACKUP_ROOT": str(self.base / "backups"),
                                                "SUKUSTA_DIR": str(self.base / "library")}),
                        patch("adminui.server.MANAGER", self.manager), patch("adminui.jobs.MANAGER", self.manager),
                        patch.object(serverctl, "_controller", self.controller)):
            patcher.start()
            self.addCleanup(patcher.stop)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), thread.join(3), self.server.server_close()))

    def request(self, path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        with urlopen(Request(f"http://127.0.0.1:{self.server.server_port}{path}", body, headers), timeout=60) as response:
            return json.loads(response.read()) if data is not None or "/events" not in path else response.read().decode()

    def run_job(self, params):
        started = self.request(f"/api/run/{TOOL}?lang=ko", params)
        stream = self.request(f"/api/jobs/{started['job_id']}/events")
        events = [json.loads(row[6:]) for row in stream.splitlines() if row.startswith("data: ")]
        return events[-1], [event["line"] for event in events if event["type"] == "log"]

    def labels(self):
        return [option["label"] for option in self.request(f"/api/options/{TOOL}?lang=ko")["options"]]

    def test_tool_lists_songs_downloads_verifies_and_installs_them(self):
        tools = self.request("/api/tools?lang=ko")["tools"]
        tool = next(tool for tool in tools if tool["id"] == TOOL)
        self.assertEqual((tool["label"], tool["run_label"]), ("SIFAC MV 곡 받기", "받아서 설치"))
        self.assertEqual([field["name"] for field in tool["fields"]], ["songs", "all", "download_help"])
        self.assertTrue(self.labels()[0].startswith("Song 93004 · MV 93004 · "))
        self.assertTrue(all(label.endswith("설치 안 됨") for label in self.labels()))

        done, lines = self.run_job({"all": True})
        self.assertEqual(done["status"], "done")
        self.assertTrue(done["summary"].startswith("설치 2곡, 이미 설치됨 0곡, 실패 0곡. 서버를 실행한 상태에서"), done["summary"])
        self.assertEqual(self.controller.operations, ["stop", "restart"])  # one server stop for the batch
        self.assertTrue(all(label.endswith("설치됨") and not label.endswith("안 됨") for label in self.labels()))
        self.assertEqual(list((self.root / "sifac-songs").iterdir()), [])  # installed packs are not kept

        # A second run skips installed songs without downloading anything.
        count = len(self.host.requests)
        done, lines = self.run_job({"songs": ["93004"]})
        self.assertEqual(done["status"], "done")
        self.assertIn("이미 설치됨 1곡", done["summary"])
        self.assertEqual(len(self.host.requests), count)

    def test_one_failed_song_does_not_stop_the_others(self):
        broken = self.manifest["songs"][1]
        self.host.publish(self.manifest, broken, b"x" * broken["size"])
        done, lines = self.run_job({"songs": ["93004", "93010"]})
        self.assertEqual(done["status"], "done")
        self.assertIn("설치 1곡, 이미 설치됨 0곡, 실패 1곡.", done["summary"])
        self.assertIn("Song 93010 (MV 93010)", done["summary"])
        self.assertTrue(any("다운로드 실패" in line and "SHA-256" in line for line in lines))
        self.assertIn("restart", self.controller.operations)
        # Only the broken song fails: nothing was installed, so the job is an error and the server stays as it was.
        done, lines = self.run_job({"songs": ["93010"]})
        self.assertEqual(done["status"], "error")
        self.assertIn("실패 1곡", done["summary"])

    def test_a_song_using_stage_library_packs_is_skipped_clearly(self):
        # add never pins such a song; a manifest that lists one anyway (edited by hand) must not make
        # users download a pack the install refuses, nor tell them that running again helps.
        pack = write_pack(self.base / "in/staged.sifasmv", Song(93020, title="Staged"))
        songs.add(self.manifest_path, [pack])
        manifest = songs.load_manifest(self.manifest_path)
        manifest["songs"][-1]["stages"] = [STAGE]
        self.manifest_path.write_bytes(songs.dump_manifest(manifest))
        self.host.publish(manifest, manifest["songs"][-1], pack.read_bytes())
        done, lines = self.run_job({"songs": ["93020"]})
        self.assertEqual(done["status"], "error")
        self.assertTrue(any("아직 설치할 수 없어 건너뜁니다" in line and STAGE in line for line in lines), lines)
        self.assertFalse(any("93020" in path for path, _ in self.host.requests))
        self.assertIn("실패 1곡", done["summary"])
        self.assertNotIn("다시 실행하면 재시도합니다", done["summary"])
        self.assertEqual(self.controller.operations, [])  # nothing to install: the server is not stopped
        # Next to a song that does install, the job succeeds and still names the skipped song.
        done, lines = self.run_job({"songs": ["93004", "93020"]})
        self.assertEqual(done["status"], "done")
        self.assertIn("설치 1곡, 이미 설치됨 0곡, 실패 1곡.", done["summary"])
        self.assertIn("Staged (MV 93020)", done["summary"])
        self.assertNotIn("다시 실행하면 재시도합니다", done["summary"])

    def test_a_build_without_the_manifest_shows_that_no_song_is_published(self):
        # The macOS and iOS builds do not package assetdata/sifac_song_packs.json.
        missing = self.base / "not-packaged.json"
        with patch.object(songs, "DEFAULT_MANIFEST", missing), patch.object(songs, "PACKAGED_MANIFEST", missing):
            answer = self.request(f"/api/options/{TOOL}?lang=ko")
            self.assertEqual(answer, {"options": [], "error": "이 Elichika 버전에는 아직 공개된 SIFAC MV 곡이 없습니다."})
            done, _ = self.run_job({"all": True})
        self.assertEqual(done["status"], "done")
        self.assertTrue(done["summary"].startswith("이 Elichika 버전에는 아직 공개된 SIFAC MV 곡이 없습니다."), done["summary"])
        self.assertEqual(self.host.requests, [])

    def test_each_run_deletes_downloads_the_manifest_no_longer_names(self):
        from adminui.tools import mv_download

        folder = self.root / "sifac-songs"
        folder.mkdir()
        listed_part = self.manifest["songs"][1]["file"] + ".part"
        stale = ["sifacsong_93004_" + "0" * 16 + ".sifasmv", "sifacsong_93004_" + "0" * 16 + ".sifasmv.part"]
        for name in [listed_part, *stale, "notes.txt"]:
            (folder / name).write_bytes(b"old")
        (folder / "subfolder").mkdir()
        (folder / "subfolder" / "old.sifasmv").write_bytes(b"old")
        outside = self.base / "outside.sifasmv"
        outside.write_bytes(b"not ours")
        (folder / "link.sifasmv").symlink_to(outside)
        done, lines = self.run_job({"songs": ["93004"]})
        self.assertEqual(done["status"], "done")
        self.assertTrue(any("곡 목록에 더 이상 없는 이전 다운로드를 지웠습니다:" in line and all(name in line for name in stale)
                            for line in lines), lines)
        # The listed song's part stays (the next run resumes it); other files, folders, symlinks and their targets stay.
        self.assertEqual(sorted(path.name for path in folder.iterdir()),
                         sorted([listed_part, "notes.txt", "link.sifasmv", "subfolder"]))
        self.assertTrue((folder / "subfolder" / "old.sifasmv").is_file())
        self.assertEqual(outside.read_bytes(), b"not ours")
        # A symlinked folder is not entered at all.
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "stray.sifasmv").write_bytes(b"x")
        linked = self.base / "linked"
        linked.symlink_to(elsewhere, target_is_directory=True)
        self.assertEqual(mv_download._remove_stale(linked, self.manifest), [])
        self.assertTrue((elsewhere / "stray.sifasmv").is_file())
        self.assertIn("/sifac-songs/", (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())

    def test_bad_selection(self):
        done, _ = self.run_job({"songs": ["1"]})
        self.assertEqual((done["status"], done["summary"]), ("error", "목록에서 곡을 고르세요."))
        done, _ = self.run_job({})
        self.assertEqual(done["status"], "error")


class Answer(io.BytesIO):
    status = 200


class Routes:
    """A fake opener: url -> an HTTP error code, JSON (dict or list) or bytes. Records every URL."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def open(self, request, timeout=None):
        url = request.full_url
        self.calls.append(url)
        answer = self.routes[url]
        if isinstance(answer, int):
            raise upload_job.urllib.error.HTTPError(url, answer, "x", {}, None)
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        response = Answer(body)
        response.headers, response.geturl = {"Content-Length": str(len(body))}, lambda: url
        return response


class UploadSongModeTests(unittest.TestCase):
    """ci/sifac_stage_upload.py --library songs: collect and publish-github (the rest is the stage job)."""

    def setUp(self):
        upload_job.select("songs")
        self.addCleanup(upload_job.select, "stages")
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        manifest = _empty_manifest(self.base / "songs.json")
        self.pack = write_pack(self.base / "in.sifasmv", Song(93004))
        songs.add(manifest, [self.pack])
        song = songs.load_manifest(manifest)["songs"][0]
        urls = dict(songs.source_urls(songs.load_manifest(manifest), song))
        self.plan = {"commit": "c" * 40, "branch": "b", "item": "elichika-sifac-songs", "session": "0" * 32,
                     "tag": "sifac-songs", "metadata": songs.archive_metadata("0" * 32),
                     "stages": [{"id": "93004", "version": 1, "file": song["file"], "size": song["size"],
                                 "sha256": song["sha256"], "md5": song["md5"], "archive_url": urls["archive.org"],
                                 "github_url": urls["github"]}]}
        self.source = self.base / "artifact"
        self.source.mkdir()
        (self.source / song["file"]).write_bytes(self.pack.read_bytes())
        (self.source / "SHA256SUMS").write_text("ignored")

    def test_collect_takes_the_artifact_by_hash_else_the_release(self):
        name = self.plan["stages"][0]["file"]
        (self.source / name).rename(self.source / "built-93004.sifasmv")  # any name: matched by size and SHA-256
        with contextlib.redirect_stdout(io.StringIO()):
            upload_job.collect(self.plan, self.source, self.base / "files", opener=None)
        self.assertEqual((self.base / "files" / name).read_bytes(), self.pack.read_bytes())
        self.assertEqual([path.name for path in (self.base / "files").iterdir()], [name])
        # Other bytes in the artifact are not used: the file must then come from the release.
        (self.source / "built-93004.sifasmv").write_bytes(b"other")
        missing = upload_job.urllib.error.HTTPError(self.plan["stages"][0]["github_url"], 404, "x", {}, None)

        class Release:
            def open(self, request, timeout=None):
                raise missing

        with self.assertRaisesRegex(upload_job.Refused, "neither in"):
            upload_job.collect(self.plan, self.source, self.base / "files2", opener=Release())

    def test_publish_github_creates_the_release_and_uploads_missing_files_only(self):
        with contextlib.redirect_stdout(io.StringIO()):
            upload_job.collect(self.plan, self.source, self.base / "files", opener=None)
        calls = []

        class Opener:
            def __init__(self, answers):
                self.answers = answers

            def open(self, request, timeout=None):
                calls.append((request.get_method(), request.full_url, request.headers.get("Authorization")))
                status, body = self.answers.pop(0)
                if status >= 400:
                    raise upload_job.urllib.error.HTTPError(request.full_url, status, "x", {}, None)
                response = Answer(json.dumps(body).encode())
                response.status = status
                return contextlib.nullcontext(response)

        name = self.plan["stages"][0]["file"]
        answers = [(404, None), (201, {"id": 7, "draft": False}), (200, []), (201, {"name": name})]
        with contextlib.redirect_stdout(io.StringIO()):
            uploaded = upload_job.publish_github(self.plan, self.base / "files", "owner/repo", "token-value",
                                                 Opener(answers))
        self.assertEqual(uploaded, [name])
        self.assertEqual([(method, url.split("?")[0]) for method, url, _ in calls], [
            ("GET", "https://api.github.com/repos/owner/repo/releases/tags/sifac-songs"),
            ("POST", "https://api.github.com/repos/owner/repo/releases"),
            ("GET", "https://api.github.com/repos/owner/repo/releases/7/assets"),
            ("POST", "https://uploads.github.com/repos/owner/repo/releases/7/assets")])
        self.assertTrue(all(auth == "Bearer token-value" for _, _, auth in calls))
        # Already there: nothing uploaded. The same name with another size: refused, never replaced.
        calls.clear()
        answers = [(200, {"id": 7, "draft": False}), (200, [{"name": name, "size": self.plan["stages"][0]["size"]}])]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(upload_job.publish_github(self.plan, self.base / "files", "owner/repo", "t",
                                                       Opener(answers)), [])
        size, sha = self.plan["stages"][0]["size"], self.plan["stages"][0]["sha256"]
        for listed in ({"name": name, "size": 1}, {"name": name, "size": size, "digest": "sha256:" + "0" * 64}):
            answers = [(200, {"id": 7, "draft": False}), (200, [listed])]
            with self.assertRaisesRegex(upload_job.Refused, "nothing is replaced"), contextlib.redirect_stdout(io.StringIO()):
                upload_job.publish_github(self.plan, self.base / "files", "owner/repo", "t", Opener(answers))
        answers = [(200, {"id": 7, "draft": False}), (200, [{"name": name, "size": size, "digest": "sha256:" + sha}])]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(upload_job.publish_github(self.plan, self.base / "files", "owner/repo", "t", Opener(answers)), [])

    def survey_setup(self):
        """Four songs: on both hosts, on the GitHub release only, on archive.org only, on neither."""
        manifest = {"archive_item": "elichika-sifac-songs", "github_release_tag": "sifac-songs"}
        self.bytes_of, stages = {}, []
        for live in (93004, 93010, 93020, 93030):
            data = f"pack {live} ".encode() * 300
            sha, md5 = hashlib.sha256(data).hexdigest(), hashlib.md5(data, usedforsecurity=False).hexdigest()
            song = {"file": songs.file_name(live, sha), "size": len(data), "sha256": sha, "md5": md5}
            urls = dict(songs.source_urls(manifest, song))
            stages.append(dict(song, id=str(live), version=1, archive_url=urls["archive.org"], github_url=urls["github"]))
            self.bytes_of[song["file"]] = data
        plan = dict(self.plan, stages=stages)
        both, github_only, archive_only, _ = stages
        assets = [{"name": stage["file"], "size": stage["size"], "state": "uploaded", "digest": "sha256:" + stage["sha256"]}
                  for stage in (both, github_only)]
        assets[1].pop("digest")  # an asset uploaded before GitHub listed digests: the size is checked
        files = [{"name": stage["file"], "size": str(stage["size"]), "md5": stage["md5"]} for stage in (both, archive_only)]
        api = "https://api.github.com/repos/owner/repo/releases"
        routes = {f"{api}/tags/sifac-songs": {"id": 7, "draft": False}, f"{api}/7/assets?per_page=100&page=1": assets,
                  upload_job.METADATA_BASE + "elichika-sifac-songs": self.remote(files)}
        return plan, routes

    def remote(self, files, uploader=None):
        meta = {"identifier": "elichika-sifac-songs", "elichikaaccount": songs.ARCHIVE_ACCOUNT, "elichikasession": "0" * 32}
        if uploader:
            meta["uploader"] = uploader
        return {"metadata": meta, "files": files}

    def test_survey_lists_the_hosts_and_the_steps_handle_only_what_a_host_lacks(self):
        plan, routes = self.survey_setup()
        opener = Routes(routes)
        with contextlib.redirect_stdout(io.StringIO()):
            work = upload_job.survey(plan, self.base / "work.json", "owner/repo", "t", opener, opener)
        self.assertEqual([(stage["id"], stage["on_github"], stage["on_archive"]) for stage in work],
                         [("93010", True, False), ("93020", False, True), ("93030", False, False)])
        self.assertEqual(set(opener.calls), set(routes))  # only the two file lists: nothing is downloaded
        work_plan = upload_job.load_plan(self.base / "work.json")
        self.assertEqual(work_plan["stages"], work)
        # collect takes only those three; fetch downloads back only the two the release lacked.
        for stage in work:
            (self.source / f"built-{stage['id']}").write_bytes(self.bytes_of[stage["file"]])
        with contextlib.redirect_stdout(io.StringIO()):
            upload_job.collect(work_plan, self.source, self.base / "files", opener=None)
        self.assertEqual(sorted(path.name for path in (self.base / "files").iterdir()), sorted(stage["file"] for stage in work))
        downloads = Routes({stage["github_url"]: self.bytes_of[stage["file"]] for stage in work[1:]})
        with contextlib.redirect_stdout(io.StringIO()):
            upload_job.fetch(work_plan, self.base / "release", downloads)
        self.assertEqual(downloads.calls, [stage["github_url"] for stage in work[1:]])
        # confirm checks every work file in the listing and downloads back only the two archive.org lacked.
        listed = [{"name": stage["file"], "size": str(stage["size"]), "md5": stage["md5"]} for stage in work]
        account = upload_job.account_digest("maintainer@example.invalid")
        confirm = Routes({upload_job.METADATA_BASE + "elichika-sifac-songs": self.remote(listed, "maintainer@example.invalid"),
                          **{stage["archive_url"]: self.bytes_of[stage["file"]] for stage in (work[0], work[2])}})
        with contextlib.redirect_stdout(io.StringIO()):
            upload_job.confirm(work_plan, self.base / "files", confirm, account, sleep=lambda _: self.fail("listed"))
        self.assertEqual(confirm.calls[1:], [work[0]["archive_url"], work[2]["archive_url"]])
        # Both hosts have every file: an empty work plan, which the later steps accept.
        routes[f"https://api.github.com/repos/owner/repo/releases/7/assets?per_page=100&page=1"] = [
            {"name": stage["file"], "size": stage["size"]} for stage in plan["stages"]]
        routes[upload_job.METADATA_BASE + "elichika-sifac-songs"] = self.remote(
            [{"name": stage["file"], "size": str(stage["size"]), "md5": stage["md5"]} for stage in plan["stages"]])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(upload_job.survey(plan, self.base / "work2.json", "owner/repo", "t", Routes(routes),
                                               Routes(routes)), [])
        self.assertEqual(upload_job.load_plan(self.base / "work2.json")["stages"], [])
        (self.base / "plain.json").write_text(json.dumps(dict(plan, stages=[])))
        with self.assertRaisesRegex(upload_job.Refused, "lists no file"):
            upload_job.load_plan(self.base / "plain.json")

    def test_survey_refuses_listed_files_with_other_values(self):
        plan, routes = self.survey_setup()
        both = plan["stages"][0]
        metadata, assets = upload_job.METADATA_BASE + "elichika-sifac-songs", next(url for url in routes if "assets" in url)
        cases = [(metadata, self.remote([{"name": both["file"], "size": str(both["size"]), "md5": "f" * 32}]), "other bytes"),
                 (metadata, self.remote([{"name": both["file"], "size": "1", "md5": both["md5"]}]), "other bytes"),
                 (assets, [{"name": both["file"], "size": both["size"], "digest": "sha256:" + "0" * 64}], "nothing is replaced"),
                 (assets, [{"name": both["file"], "size": 1}], "nothing is replaced")]
        for url, answer, message in cases:
            with self.subTest(message=message, url=url):
                changed = Routes(dict(routes, **{url: answer}))
                with self.assertRaisesRegex(upload_job.Refused, message), contextlib.redirect_stdout(io.StringIO()):
                    upload_job.survey(plan, self.base / "work.json", "owner/repo", "t", changed, changed)
                self.assertFalse((self.base / "work.json").exists())
        without = dict(plan, stages=[{key: value for key, value in both.items() if key != "md5"}])
        with self.assertRaisesRegex(upload_job.Refused, "pins no md5"):
            upload_job.survey(without, self.base / "work.json", "owner/repo", "t", Routes(routes), Routes(routes))

    def test_preflight_reads_the_song_manifest(self):
        self.assertEqual(upload_job.MANIFEST_PATH, "assetdata/sifac_song_packs.json")
        environ = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF_TYPE": "branch", "GITHUB_REF_NAME": "b",
                   "DISPATCH_BRANCH": "b", "REVIEWED_MANIFEST_SHA256": sifac_stage_library.sha256_file(songs.DEFAULT_MANIFEST)[1]}
        with self.assertRaisesRegex(upload_job.Refused, "archive_item and archive_session must be set"):
            upload_job.preflight(songs.DEFAULT_MANIFEST, self.base / "plan.json", environ)

    def test_workflow_uses_the_song_library_and_pinned_actions(self):
        text = (ROOT / ".github/workflows/sifac-song-library-upload.yml").read_text(encoding="utf-8")
        for line in text.splitlines():
            if re.match(r"\s*-?\s*uses:", line):
                self.assertRegex(line, r"uses:\s*[\w.-]+/[\w.-]+@[0-9a-f]{40}(\s|$)", line)
        commands = re.findall(r"ci/sifac_stage_upload\.py (.*?)(environment|preflight|survey|collect|publish-github|fetch|"
                              r"reconcile|upload|confirm) ", text)
        self.assertEqual(len(commands), 13)  # plan: 4 steps, upload: 9
        self.assertEqual({prefix for prefix, command in commands if command != "environment"}, {"--library songs "})
        # Every step after the survey works on the work plan (only the files a host lacks).
        plans = re.findall(r"(survey|collect|publish-github|fetch|reconcile|upload|confirm) --plan \"\$RUNNER_TEMP/(\w+)\.json\"",
                           text)
        self.assertEqual(len(plans), 10)  # plan: survey, collect, reconcile; upload: 7
        self.assertEqual({plan for command, plan in plans if command != "survey"}, {"work"})
        self.assertEqual({plan for command, plan in plans if command == "survey"}, {"plan"})
        self.assertEqual([line.strip() for line in text.splitlines() if "secrets." in line],
                         ["IA_ACCESS_KEY_ID: ${{ secrets.ELICHIKA_ARCHIVE_ACCESS_KEY }}",
                          "IA_SECRET_ACCESS_KEY: ${{ secrets.ELICHIKA_ARCHIVE_SECRET_KEY }}"])
        self.assertIn("default: true", text)  # dry run by default
        self.assertNotIn("cdn", text.lower().replace("never the game cdn", ""))


if __name__ == "__main__":
    unittest.main()
