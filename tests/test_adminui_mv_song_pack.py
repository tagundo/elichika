"""The MV ZIP uses the normal add-on picker and one managed AdminUI job."""
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from adminui import addon_files, serverctl
from adminui.jobs import JobManager
from adminui.server import Handler, ThreadingHTTPServer
from adminui.tools import installers, mv_timeline

TOOL = "install_mv_song_pack"
NAME = "0540.sifasmv"
ZIP_BYTES = b"picked MV ZIP fixture"


class Controller:
    def __init__(self, operations):
        self.running = True
        self.pending = False
        self.operations = operations

    def begin_job(self):
        self.operations.append("reserve")
        return True

    def is_running(self):
        return self.running

    def stop(self):
        self.operations.append("stop")
        self.running = False
        return True

    def start(self):
        self.operations.append("request restart")
        self.pending = True
        return True

    def restart_is_pending(self):
        return self.pending

    def finish_job(self, succeeded):
        if self.pending and succeeded:
            self.operations.append("restart")
            self.running = True
        return self.running


class MVSongPackRouteTests(unittest.TestCase):
    def test_android_upload_uses_the_private_runtime_and_finds_previous_downloads(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary) / "runtime"
            root.mkdir()
            library = Path(temporary) / "library"
            old = library / "addons" / "previous.sifasmv"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"Previously selected")
            manager = JobManager(root)
            with (patch.dict(os.environ, {"SUKUSTA_DIR": str(library)}),
                  patch("adminui.jobs.MANAGER", manager),
                  patch.object(installers.sys, "getandroidapilevel", lambda: 34, create=True)):
                receipt = addon_files.store_upload("mvsong", NAME, io.BytesIO(ZIP_BYTES), len(ZIP_BYTES))
                installed = root / "assets/package/mvsong" / NAME
                self.assertEqual(receipt["file"]["value"], NAME)
                self.assertEqual(installed.read_bytes(), ZIP_BYTES)
                self.assertFalse((old.parent / NAME).exists())
                self.assertEqual(installers._locate("mvsong", old.name), str(old))

    def test_uploaded_zip_runs_one_managed_install_on_the_active_data_root(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "runtime"
            root.mkdir()
            library = Path(temp) / "library"
            operations = []
            controller = Controller(operations)
            manager = JobManager(root)
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            expected = library / "addons" / NAME

            def describe(path):
                self.assertEqual(Path(path), expected)
                self.assertEqual(Path(path).read_bytes(), ZIP_BYTES)
                operations.append("describe")
                return {"name": "Nico solo", "liveId": 540, "region": "gl"}

            def install(data_root, path, *, target=None):
                self.assertFalse(controller.is_running())
                self.assertEqual(data_root, root)
                self.assertEqual(Path(path), expected)
                self.assertIsNone(target)  # Runtime capability chooses the profile.
                operations.append("install")
                return {"target": "editor"}

            backend = SimpleNamespace(describe=describe, install_package=install,
                                      is_song_pack=lambda path: Path(path).read_bytes() == ZIP_BYTES)

            def request(path, data=None, content_type="application/json"):
                if isinstance(data, dict):
                    data = json.dumps(data).encode()
                base = f"http://127.0.0.1:{server.server_port}"
                headers = {"Content-Type": content_type} if data is not None else {}
                with urlopen(Request(base + path, data, headers), timeout=5) as response:
                    return response.read()

            try:
                with (patch.dict(os.environ, {"SUKUSTA_DIR": str(library)}),
                      patch("adminui.server.MANAGER", manager), patch("adminui.jobs.MANAGER", manager),
                      patch.object(serverctl, "_controller", controller),
                      patch.object(mv_timeline, "_song_pack_module", return_value=backend)):
                    thread.start()
                    tools = json.loads(request("/api/tools?lang=ko"))["tools"]
                    tool = next(row for row in tools if row["id"] == TOOL)
                    self.assertEqual((tool["label"], tool["run_label"]), ("MV 설치", "설치"))
                    self.assertEqual([field["name"] for field in tool["fields"]], ["addon"])
                    self.assertEqual(tool["fields"][0]["file_add"]["max_files"], 1)
                    self.assertEqual(tool["fields"][0]["file_add"]["extensions"], ["sifasmv", "zip"])
                    self.assertTrue(any(row["id"] == "install_mv_timeline_pack" for row in tools))
                    batch = json.loads(request(f"/api/addon-files/{TOOL}/batch",
                                               {"files": [{"name": NAME, "size": len(ZIP_BYTES)}]}))
                    query = urlencode({"name": NAME, "batch": batch["token"], "index": 0})
                    uploaded = json.loads(request(f"/api/addon-files/{TOOL}?{query}", ZIP_BYTES, "application/octet-stream"))
                    (expected.parent / "0540.zip").write_bytes(ZIP_BYTES)
                    (expected.parent / "older.sifasmv").write_bytes(b"an older or damaged timeline-only suffix")
                    with zipfile.ZipFile(expected.parent / "camera.zip", "w") as legacy:
                        legacy.writestr("target.txt", "1012001")
                        legacy.writestr("timeline.unity", b"old timeline bundle")
                    choices = json.loads(request(f"/api/options/{TOOL}"))["options"]
                    self.assertEqual({choice["value"] for choice in choices}, {NAME, "0540.zip"})
                    old_choices = json.loads(request("/api/options/install_mv_timeline_pack"))["options"]
                    self.assertEqual({choice["value"] for choice in old_choices}, {"older.sifasmv", "camera.zip"})
                    legacy_options = json.loads(request(f"/api/options/install_mv_timeline_pack?addon={NAME}"))
                    self.assertEqual(legacy_options["error"], "Use Install MV for a full MV song package.")
                    self.assertEqual(operations, [])  # Uploading and listing never runs installation.
                    run = json.loads(request(f"/api/run/{TOOL}?lang=ko", {"addon": [uploaded["file"]["value"]]}))
                    stream = request(f"/api/jobs/{run['job_id']}/events").decode()
                    finish = [json.loads(row[6:]) for row in stream.splitlines() if row.startswith("data: ")][-1]
                    self.assertEqual((finish["type"], finish["status"]), ("done", "done"))
                    self.assertIn("게임에서 MV 불러오기", finish["summary"])
                    self.assertEqual(operations, ["reserve", "describe", "stop", "install", "request restart", "restart"])
                    self.assertTrue(controller.is_running())
            finally:
                if thread.is_alive():
                    server.shutdown()
                    thread.join(timeout=3)
                server.server_close()
