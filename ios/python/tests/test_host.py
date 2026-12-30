import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import types
import unittest

from elichika_ios.scoped_imports import ScopedImports
from elichika_ios.security import authenticated_handler
from elichika_ios.controller import GoController


class ScopeTests(unittest.TestCase):
    def test_costume_zip_workspace_is_relative_to_runtime_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            for region in ("gl", "jp"):
                data = base / region
                data.mkdir()
                scope = ScopedImports(base, data, base, region=region)
                local = scope.facades["tempfile"]
                work = "assets/package/.versions/"
                scope.facades["os"].makedirs(work, exist_ok=True)
                with local.TemporaryDirectory(prefix="zip-", dir=work) as folder:
                    self.assertEqual(Path(folder).parent, data / work)
                    self.assertTrue(Path(folder).name.startswith("zip-"))
                    with local.NamedTemporaryFile(dir=Path(work)) as f:
                        self.assertEqual(Path(f.name).parent, data / work)
                    with local.TemporaryFile(dir=work) as f:
                        f.write(b"test")
                    fd, name = local.mkstemp(".zip", "mod-", work)
                    os.close(fd)
                    self.assertEqual(Path(name).parent, data / work)
                    os.unlink(name)
                self.assertEqual(list((data / work).iterdir()), [])

    def test_temporary_directory_defaults_and_explicit_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            data = base / "data"
            data.mkdir()
            scope = ScopedImports(base, data, base)
            scope.install()
            self.addCleanup(scope.uninstall)
            local = scope.facades["tempfile"]
            with local.TemporaryDirectory(dir=None) as folder:
                self.assertEqual(Path(folder).parent, data / ".tmp")
            with local.TemporaryDirectory(dir=base) as folder:
                self.assertEqual(Path(folder).parent, base)
            name = local.mkdtemp(prefix=b"mod-", dir=b".tmp")
            self.assertEqual(os.path.dirname(name), os.fsencode(data / ".tmp"))
            os.rmdir(name)
            with self.assertRaises(FileNotFoundError):
                local.mkdtemp(dir="missing")

    def test_directory_fd_operations_keep_the_callers_anchor(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            data, library, destination = base / "data", base / "library", base / "selected"
            for path in (data, library, destination):
                path.mkdir()
            scope = ScopedImports(base, data, library)
            local_os = scope.facades["os"]
            root_fd = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fd = local_os.open("part", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=root_fd)
                os.write(fd, b"verified bytes")
                os.close(fd)
                self.assertEqual(local_os.stat("part", dir_fd=root_fd).st_size, 14)
                self.assertFalse((data / "part").exists())
                local_os.replace("part", "complete", src_dir_fd=root_fd, dst_dir_fd=root_fd)
                self.assertEqual((destination / "complete").read_bytes(), b"verified bytes")
                local_os.unlink("complete", dir_fd=root_fd)
                self.assertFalse((destination / "complete").exists())
            finally:
                os.close(root_fd)

    def test_archive_publication_roots_only_the_unanchored_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary).resolve()
            data, library, packs = base / "data", base / "library", base / "packs"
            for path in (data, library, packs):
                path.mkdir()
            (data / "download.part").write_bytes(b"verified asset")
            (data / "asset").write_bytes(b"unrelated file")
            scope = ScopedImports(base, data, library)
            root_fd = os.open(packs, os.O_RDONLY | os.O_DIRECTORY)
            try:
                scope.facades["os"].replace("download.part", "asset", dst_dir_fd=root_fd)
                self.assertEqual((packs / "asset").read_bytes(), b"verified asset")
                self.assertEqual((data / "asset").read_bytes(), b"unrelated file")
                self.assertFalse((data / "download.part").exists())
            finally:
                os.close(root_fd)

    def test_legacy_files_and_database_do_not_change_process(self):
        old_cwd, old_environment = os.getcwd(), dict(os.environ)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, data, library = (root / name for name in ("source", "data", "library"))
            for path in (source, data, library):
                path.mkdir()
            (source / "ios_test_tool.py").write_text('''import os,sqlite3,sys,builtins
from pathlib import Path
os.environ["SUKUSTA_DIR"] = "local-only"
with open("a.txt","w") as stream: stream.write("one")
Path("b.txt").write_text("two")
with sqlite3.connect("database.db") as database: database.execute("create table example (id integer)")
cwd = os.getcwd()
def forbidden(): os.chdir("/")
''')
            scope = ScopedImports(source, data, library)
            scope.install()
            sys.path.insert(0, str(source))
            try:
                module = importlib.import_module("ios_test_tool")
                self.assertEqual(module.cwd, str(data.resolve()))
                self.assertEqual((data / "a.txt").read_text(), "one")
                self.assertEqual((data / "b.txt").read_text(), "two")
                self.assertTrue((data / "database.db").is_file())
                with self.assertRaises(RuntimeError):
                    module.forbidden()
            finally:
                scope.uninstall()
                sys.path.remove(str(source))
                sys.modules.pop("ios_test_tool", None)
        self.assertEqual(os.getcwd(), old_cwd)
        self.assertEqual(dict(os.environ), old_environment)

    def test_input_and_stdout_capture_are_module_local(self):
        import builtins
        import io
        with tempfile.TemporaryDirectory() as directory:
            scope = ScopedImports(directory, directory, directory)
            original_input, original_stdout = builtins.input, sys.stdout
            stream = io.StringIO()
            scope.facades["builtins"].input = lambda prompt: "yes"
            scope.facades["sys"].stdout = stream
            namespace = {"__builtins__": scope.application_builtins()}
            exec('print(input("answer"))', namespace)
            self.assertEqual(stream.getvalue(), "yes\n")
            self.assertIs(builtins.input, original_input)
            self.assertIs(sys.stdout, original_stdout)

    def test_path_composition_preserves_relative_semantics(self):
        with tempfile.TemporaryDirectory() as directory:
            scope = ScopedImports(directory, directory, directory)
            path = scope.facades["pathlib"].Path
            self.assertEqual(str(path("nested/file").relative_to("nested")), "file")
            self.assertEqual(str(path("output") / path("nested/file")), "output/nested/file")
            self.assertEqual(path("nested/file").absolute(), Path(directory).resolve() / "nested/file")


class AuthenticationTests(unittest.TestCase):
    def test_only_experimental_runtime_injects_archive_pending_capability(self):
        class Receiver:
            def _send_bytes(self, data, content_type):
                self.data = data
        with tempfile.TemporaryDirectory() as directory:
            index = Path(directory) / "index.html"
            index.write_text("<html><body>Original tools</body></html>")
            for experimental in (False, True):
                handler = authenticated_handler(Receiver, "a" * 64, experimental_device=experimental)()
                handler._serve_file(index)
                self.assertIn(b"Original tools", handler.data)
                self.assertEqual(b"archive_pending:true" in handler.data, experimental)
                self.assertNotIn(b"archive_ready:true", handler.data)

    def test_the_viewer_asset_pickers_start_with_ios_assets(self):
        static = Path(__file__).resolve().parents[3] / "modtools/webtools/web/static"
        if not static.is_dir():
            self.skipTest("The modtools submodule is not checked out.")

        class Receiver:
            def _send_bytes(self, data, content_type):
                self.data = data
        for name in ("viewer-game-assets.js", "viewer-game-motions.js"):
            handler = authenticated_handler(Receiver, "a" * 64)()
            handler._serve_file(static / name)
            # Newer pickers take whatever files the device has and ask for no platform.
            if b"host.platform" in (static / name).read_bytes():
                self.assertIn(b'host.platform === "ios"', handler.data, name)
            else:
                self.assertEqual(handler.data, (static / name).read_bytes(), name)

    def test_the_model_tools_of_the_japanese_app_start_with_its_game(self):
        tools = Path(__file__).resolve().parents[3] / "modtools"
        if not (tools / "webtools").is_dir():
            self.skipTest("The modtools submodule is not checked out.")

        class Receiver:
            data = None
            def _send_bytes(self, data, content_type):
                self.data = data
            def _serve_file(self, path, content_type=None):
                self.data = Path(path).read_bytes()
        fallback = re.compile(rb"""\? ?["']jp["'] ?: ?["']gl["']|(?:\|\||\?\?) ?["']gl["']|region\.value \|\| ["']["']""")
        changed = set()
        for path in sorted((tools / "webtools/web/static").rglob("*.js")):
            served = {}
            for region in (None, "gl", "jp"):
                handler = authenticated_handler(Receiver, "a" * 64, region=region)()
                handler._serve_file(path)
                served[region] = handler.data
            self.assertEqual(served[None], served["gl"], path.name)
            self.assertIsNone(fallback.search(served["jp"]), path.name)
            if served["jp"] != served[None]:
                changed.add(path.name)
                self.assertIsNotNone(fallback.search(served[None]), path.name)
        self.assertEqual(changed, {"tool-game-costumes.js", "viewer-game-assets.js", "viewer-game-motions.js", "mv-studio.js",
                                   "mv-studio-register.js", "mv-studio-apply.js"})
        code = ("import json, sys; sys.path[:0] = sys.argv[1:]\n"
                "from elichika_ios import own_region; from webtools.tools import registry\n"
                "read = lambda: [f['default'] for t in registry.public_tools('ko') for f in t.get('fields', ()) if f.get('name') == 'region']\n"
                "before = read(); own_region.forms(registry.TOOLS); print(json.dumps([before, read()]))")
        output = subprocess.run([sys.executable, "-B", "-c", code, str(Path(__file__).resolve().parents[1]), str(tools), str(tools.parent)],
                                check=True, capture_output=True, text=True).stdout
        before, after = json.loads(output.splitlines()[-1])
        # "lower" is a region of a body. Newer forms ask for no game any more.
        self.assertIn("lower", before)
        self.assertEqual(after, [value if value == "lower" else "jp" for value in before])

    def setUp(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")
            do_POST = do_GET
            def log_message(self, *args):
                pass
        self.token = "1" * 64
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), authenticated_handler(Handler, self.token))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def request(self, path="/", method="GET", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port)
        connection.request(method, path, headers=headers or {})
        result = connection.getresponse()
        body = result.read()
        answer = (result.status, dict(result.getheaders()), body)
        connection.close()
        return answer

    def test_session_redirect_and_subresource_cookie(self):
        self.assertEqual(self.request()[0], 403)
        status, headers, body = self.request("/?session=" + self.token)
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/")
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual(self.request(headers={"Cookie": headers["Set-Cookie"].split(";")[0]})[0], 200)

    def test_host_origin_and_mutation_restrictions(self):
        bearer = {"Authorization": "Bearer " + self.token}
        self.assertEqual(self.request(headers={**bearer, "Host": "attacker.example"})[0], 403)
        self.assertEqual(self.request(method="POST", headers={**bearer, "Origin": "http://attacker.example"})[0], 403)
        self.assertEqual(self.request("/?session=" + self.token, method="POST")[0], 403)


class ControllerTests(unittest.TestCase):
    def test_rejected_restart_reports_native_error_without_polling(self):
        native = types.SimpleNamespace(state={"phase": "stopped", "ready": False, "generation": 1})
        native.go_status = lambda: json.dumps(native.state)
        native.go_start = lambda config: json.dumps({"error": {"code": "START_BUSY", "message": "A command still owns the server"}})
        controller = GoController(native, {})
        controller._generation = 1
        controller.start()
        with self.assertRaisesRegex(RuntimeError, "START_BUSY: A command still owns the server"):
            controller.finish_job(True)
        self.assertFalse(native.state["ready"])

    def test_manual_stop_cancels_deferred_restart(self):
        native = types.SimpleNamespace(state={"phase": "running", "ready": True, "generation": 1}, starts=0)
        native.go_status = lambda: json.dumps(native.state)
        def stop():
            native.state.update(phase="stopped", ready=False, generation=native.state["generation"] + 1)
        native.go_stop = stop
        def start(config):
            native.starts += 1
            native.state.update(phase="running", ready=True)
        native.go_start = start
        controller = GoController(native, {})
        self.assertTrue(controller.begin_job())
        self.assertTrue(controller.stop())
        self.assertTrue(controller.start())
        controller.finish()
        stop()
        self.assertFalse(controller.finish_job(True))
        self.assertEqual(native.starts, 0)


if __name__ == "__main__":
    unittest.main()
