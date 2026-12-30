"""The Mac app's request sizes must match the shared endpoints behind it."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
from pathlib import Path
import re
import sys
import threading
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "modtools"))
sys.path.insert(0, str(ROOT / "macos/runtime"))
from adminui import addon_files
from elichika_macos import MIB, REQUEST_LIMITS, secure_ui_handler
WEBTOOLS = importlib.util.find_spec("webtools") is not None


class Accepted(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        self.send_response(204)
        self.end_headers()


class RequestLimitTests(unittest.TestCase):
    def setUp(self):
        runtime = SimpleNamespace(ui_token="session", _lock=threading.RLock(), _console_job=None)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), secure_ui_handler(Accepted, runtime))
        self.server.daemon_threads = True
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self, path, declared):
        port = self.server.server_port
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.putrequest("POST", path)
            for name, value in (("Origin", f"http://127.0.0.1:{port}"), ("X-Elichika-Session", "session"),
                                ("Content-Length", str(declared))):
                connection.putheader(name, value)
            connection.endheaders()
            return connection.getresponse().status
        finally:
            connection.close()

    def test_each_limit_is_admitted_and_one_byte_more_is_not(self):
        for path, limit in {**REQUEST_LIMITS, "/api/jobs/run": MIB, "/api/mv-studio/open": MIB}.items():
            with self.subTest(path=path):
                self.assertEqual(self.post(path, limit), 204)
                self.assertEqual(self.post(path, limit + 1), 413)

    def test_limits_match_adminui(self):
        # The shared upload map also serves Android's song installer. Only
        # desktop routes may receive the large upload allowance on this host.
        from adminui.tools.registry import get_tool
        self.assertIsNone(get_tool("sifac_common_install"))
        tools = set(addon_files.TOOL_KEYS) - {"sifac_common_install"}
        self.assertEqual({path for path in REQUEST_LIMITS if path.startswith("/api/addon-files/")},
                         {"/api/addon-files/" + name + suffix for name in tools for suffix in ("", "/batch")})
        for name in tools:
            self.assertEqual(REQUEST_LIMITS["/api/addon-files/" + name], addon_files.MAX_UPLOAD)
            self.assertEqual(REQUEST_LIMITS["/api/addon-files/" + name + "/batch"], addon_files.MAX_BATCH_BODY)

    @unittest.skipUnless(WEBTOOLS, "modtools submodule is not checked out")
    def test_limits_match_webtools(self):
        from webtools import filebrowser
        from webtools.core import mv_studio, mv_studio_camera_import, mv_studio_register, texture_project_io, texture_resize
        project = mv_studio.PROJECT_BYTES
        for path, limit in {
                "/api/fs/import-file": filebrowser.MAX_DEVICE_FILE_BYTES,
                "/api/texture/editor/resize": texture_resize.MAX_BYTES,
                "/api/texture/editor/project/save": texture_project_io.MAX_BYTES + 64 * 1024,
                "/api/mv-studio/pcm": mv_studio_register.PCM_BYTES,
                "/api/mv-studio/camera-track": mv_studio_camera_import.MAX_FILE_BYTES,
                "/api/mv-studio/save": project + 4096, "/api/mv-studio/export-timeline": project + 4096,
                **{"/api/mv-studio/" + name: project + 65536 for name in (
                    "registration-plan", "register-job", "apply-plan", "apply-job", "pack-export")}}.items():
            with self.subTest(path=path):
                self.assertEqual(REQUEST_LIMITS[path], limit)

    @unittest.skipUnless(WEBTOOLS, "modtools submodule is not checked out")
    def test_every_route_that_takes_a_whole_project_is_listed(self):
        # A new route with the project limit would otherwise fail only on the Mac, at 1 MiB.
        source = (ROOT / "modtools/webtools/server.py").read_text(encoding="utf-8")
        listed = [path for path, limit in REQUEST_LIMITS.items()
                  if path.startswith("/api/mv-studio/") and 16 * MIB < limit < 17 * MIB]
        # save and export-timeline share one call.
        self.assertEqual(len(re.findall(r"max_bytes=mv_studio\.PROJECT_BYTES", source)), len(listed) - 1)


if __name__ == "__main__":
    unittest.main()
