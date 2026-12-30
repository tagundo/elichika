"""The database admin panel answers only itself.

Its tools restore, delete and overwrite the server's databases, and any page open in a browser on the same device can
send a request to 127.0.0.1. These checks use the real handler over HTTP; no tool runs.
"""
import http.client
from http.server import ThreadingHTTPServer
import json
import threading
import unittest
from unittest.mock import patch

from adminui import i18n, run, server
from adminui.jobs import JobManager

BY_ADDRESS = "Open the database admin page by IP address, for example http://127.0.0.1:8772/."
OTHER_PAGE = "This request came from another page. Open the database admin page itself and try again."
READS = ("/", "/index.html", "/ui/app.js", "/static/platform.js", "/api/tools", "/api/i18n", "/api/game-quality?region=gl",
         "/api/options/restore", "/api/jobs/000000000000/events", "/api/viewer/model/" + "0" * 32 + ".glb", "/missing")
WRITES = ("/api/run/touch", "/api/run/touch?lang=ko", "/api/jobs/000000000000/cancel", "/api/addon-files/install_db",
          "/api/addon-files/install_db/batch", "/api/costume-thumbnail/plan", "/api/viewer/thumbnail/model",
          "/api/viewer/thumbnail/render", "/missing")


class PanelRequestTests(unittest.TestCase):
    address = "127.0.0.1"

    def setUp(self):
        self.runs = []
        tool = {"id": "touch", "fields": [], "run": lambda job, params: self.runs.append(params) or "done"}
        manager = JobManager()
        manager.run_async = lambda job, work: work(job)
        get_tool = server.registry.get_tool
        for patcher in (patch.object(server, "MANAGER", manager),
                        patch.object(server.registry, "get_tool", lambda name: tool if name == "touch" else get_tool(name))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = ThreadingHTTPServer((self.address, 0), server.Handler)
        self.port = self.server.server_port
        thread = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), thread.join(3), self.server.server_close()))

    def send(self, method, path, *headers, host=None, body=b"{}"):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        hosts = [f"127.0.0.1:{self.port}"] if host is None else [host] if isinstance(host, str) else host
        for name, value in [*(("Host", value) for value in hosts), *headers]:
            connection.putheader(name, value)
        if method == "POST":
            connection.putheader("Content-Type", "text/plain")
            connection.putheader("Content-Length", str(len(body)))
        connection.endheaders(body if method == "POST" else None)
        response = connection.getresponse()
        return response.status, response.read()

    def assert_refused(self, answer, message, language="en"):
        self.assertEqual((answer[0], json.loads(answer[1])), (403, {"error": i18n.tr(message, language)}))

    def test_the_panel_itself_works(self):
        origin = f"http://127.0.0.1:{self.port}"
        self.assertIn(b"<html", self.send("GET", "/")[1])
        for path in ("/ui/app.js", "/api/tools", "/api/i18n?lang=ko"):
            self.assertEqual(self.send("GET", path)[0], 200, path)
        # A link on another site may open the page; only what the page does then counts.
        self.assertEqual(self.send("GET", "/", ("Sec-Fetch-Site", "cross-site"))[0], 200)
        for headers in ((("Origin", origin), ("Sec-Fetch-Site", "same-origin")), (("Origin", origin.upper()),), ()):
            self.assertEqual(self.send("POST", "/api/run/touch", *headers, body=b'{"a": 1}')[0], 200)
        self.assertEqual(self.runs, [{"a": 1, "lang": "en"}] * 3)

    def test_every_route_refuses_a_foreign_name(self):
        for host in ("evil.example", f"evil.example:{self.port}", f"127.0.0.1.nip.io:{self.port}", f"localhost.evil:{self.port}"):
            for method, paths in (("GET", READS), ("POST", WRITES)):
                for path in paths:
                    with self.subTest(host=host, path=path):
                        self.assert_refused(self.send(method, path, ("Origin", "http://" + host), host=host), BY_ADDRESS,
                                            "ko" if "lang=ko" in path else "en")
        self.assertEqual(self.runs, [])

    def test_a_host_that_is_not_one_plain_address_is_refused(self):
        port = self.port
        for host in ((), "", ":", f":{port}", (f"127.0.0.1:{port}", "evil.example"), (f"127.0.0.1:{port}",) * 2,
                     f"evil.example@127.0.0.1:{port}", f"@127.0.0.1:{port}", f"127.0.0.1:{port}/x", f"127.0.0.1:{port}?x",
                     f"127.0.0.1:{port}#x", "127.0.0.1:0", "127.0.0.1:99999", "127.0.0.1:x", "2130706433", "0x7f000001", "127.1",
                     "127.0.0.1.", "[::1", "192.168.0.10"):
            with self.subTest(host=host):
                self.assert_refused(self.send("GET", "/api/tools", host=host), BY_ADDRESS)

    def test_the_forwarded_and_the_loopback_spellings_work(self):
        # adb forward and SSH give the panel another port number; tests/android_release_smoke.py opens it that way.
        for host in ("127.0.0.1", "127.0.0.1:18772", "localhost:8772", "LOCALHOST", "127.0.0.2:8772", "[::1]:8772"):
            with self.subTest(host=host):
                self.assertEqual(self.send("GET", "/api/tools", host=host)[0], 200)
                self.assertEqual(self.send("POST", "/api/run/touch", ("Origin", "http://" + host), host=host)[0], 200)

    def test_every_write_refuses_another_page(self):
        own = f"http://127.0.0.1:{self.port}"
        for headers in ((("Origin", "https://evil.example"),), (("Origin", "null"),), (("Origin", ""),),
                        (("Origin", "http://127.0.0.1:8770"),), (("Origin", f"http://localhost:{self.port}"),),
                        (("Origin", own + ".evil.example"),), (("Origin", own + "/"),), (("Origin", own), ("Origin", own)),
                        (("Origin", own), ("Sec-Fetch-Site", "cross-site")), (("Sec-Fetch-Site", "cross-site"),)):
            for path in WRITES:
                with self.subTest(headers=headers, path=path):
                    self.assert_refused(self.send("POST", path, *headers), OTHER_PAGE, "ko" if "lang=ko" in path else "en")
        self.assertEqual(self.runs, [])

    def test_the_answer_is_readable_in_the_chosen_language(self):
        for language in ("ko", "ja"):
            for message, answer in ((BY_ADDRESS, self.send("GET", "/?lang=" + language, host="my-pc.local:8772")),
                                    (OTHER_PAGE, self.send("POST", "/?lang=" + language, ("Origin", "null")))):
                translated = i18n.tr(message, language)
                self.assertNotEqual(translated, message)
                self.assertIn(translated.encode("utf-8"), answer[1])

    def test_static_names_stay_inside_their_folder(self):
        folders = ["/ui/"]
        if (server.WEB_DIR.parents[1] / "modtools/webtools/server.py").is_file():  # the shared scripts of the submodule
            folders += ["/static/", "/static/thumbnail-sdk/"]
        for name in ("../server.py", "..%2fserver.py", "%2e%2e/%2e%2e/server.py", "/etc/passwd", "ui/../../../run.py",
                     "..%5c..%5cserver.py", "C:%5cWindows%5cwin.ini"):
            for folder in folders:
                with self.subTest(folder=folder, name=name):
                    self.assertIn(self.send("GET", folder + name)[0], (403, 404))
        # On Windows these name another drive or computer, so they are refused before any file is looked up.
        for name in ("%5C%5Cevil.example%5Cs%5Cx.png", "%5C/evil.example/s/x.png", "D:x.png", "%5C%5C.%5Cpipe%5Cx.png", "x%00.png"):
            for folder in (folder for folder in folders if folder != "/static/"):
                with self.subTest(folder=folder, name=name), patch.object(server.Path, "is_file", side_effect=AssertionError(name)):
                    self.assertIn(self.send("GET", folder + name)[0], (403, 404) if "/" in name else (403,))


class NetworkPanelTests(PanelRequestTests):
    """python -m adminui --host 0.0.0.0: other devices open it by IP address."""
    address = "0.0.0.0"

    def test_a_host_that_is_not_one_plain_address_is_refused(self):
        for host in ("192.168.0.10:8772", "10.0.0.2", "[fe80::1]:8772"):
            self.assertEqual(self.send("GET", "/api/tools", host=host)[0], 200, host)
        self.assert_refused(self.send("GET", "/api/tools", host="my-pc.local:8772"), BY_ADDRESS)


class StartTests(unittest.TestCase):
    def test_a_computer_name_is_served_and_shown_as_its_address(self):
        for host, bound, shown in (("my-pc", "192.168.0.10", "192.168.0.10"), ("0.0.0.0", "0.0.0.0", "127.0.0.1"),
                                   ("127.0.0.1", "127.0.0.1", "127.0.0.1")):
            with (self.subTest(host=host), patch.object(run.os, "chdir"), patch.object(run, "print", create=True) as output,
                  patch.object(run.socket, "gethostbyname", side_effect=lambda name: {"my-pc": "192.168.0.10"}.get(name, name)),
                  patch.object(server, "serve") as serve):
                run.main(["--host", host, "--port", "18772", "--no-browser"])
                serve.assert_called_once_with(bound, 18772)
                self.assertIn(f"http://{shown}:18772/", "".join(str(call.args) for call in output.call_args_list))


if __name__ == "__main__":
    unittest.main()
