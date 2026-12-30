"""Private native Mac controls, ephemeral loopback sockets, no installed game."""
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / d) for d in ("macos/runtime", "modtools", "modtools/tests", ".")]
import elichika_macos as mac


class HomePreview(unittest.TestCase):
    def setUp(self):
        self.runtime = runtime = mac.Runtime.__new__(mac.Runtime)
        runtime._manager = SimpleNamespace(apple_costume_region="both")
        runtime._lock = threading.RLock()
        runtime.token = "native-test"
        runtime.language = "en"
        runtime._prepared, runtime._phase = True, "ready"
        runtime.stop_event = threading.Event()
        self.server = server = ThreadingHTTPServer(("127.0.0.1", 0), mac.ControlHandler)
        server.runtime = runtime
        threading.Thread(target=server.serve_forever, daemon=True, kwargs={"poll_interval": .05}).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def call(self, action, expected=200, method="POST", auth=True, **extra):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=4)
        try:
            headers = {"Content-Type": "application/json", **extra}
            if auth:
                headers["Authorization"] = "Bearer native-test"
            conn.request(method, "/v1/home-preview/" + action, "{}", headers)
            reply = conn.getresponse()
            self.assertEqual(reply.status, expected)
            self.assertEqual(reply.getheader("Cache-Control"), "no-store")
            return json.loads(reply.read())
        finally:
            conn.close()

    def test_only_native_post(self):
        self.call("gl", 401, auth=False)
        self.call("jp", 403, Origin="http://127.0.0.1")
        self.call("jp", 404, method="GET")
        self.call("other", 404)
        self.call("gl?query=1", 400)
        self.assertEqual(self.runtime.home_preview_state(), "idle")

    @unittest.skipUnless((ROOT / "modtools/webtools/core/apple_costume_channel.py").is_file(), "requires ModTools")
    def test_expire_cancel_and_shutdown(self):
        from webtools.core import apple_costume_channel as channel
        runtime = self.runtime
        self.addCleanup(channel.stop, runtime._manager)
        self.call("gl")
        current = runtime._manager.apple_costume_channel
        self.assertEqual(current.listener.getsockname()[0], "127.0.0.1")
        self.call("jp", 409)
        self.assertEqual(runtime.home_preview_state(), "waiting")
        current.deadline = time.monotonic() - 1
        current.worker.join(2)
        self.assertEqual(runtime.home_preview_state(), "idle")
        self.call("jp")
        self.call("stop")
        self.assertEqual(runtime.home_preview_state(), "idle")
        runtime.stop_event.set()
        self.call("gl", 409)

    @unittest.skipUnless(os.environ.get("COSTUME_PROBES"), "requires standalone GL and JP receiver probes")
    def test_gl_and_jp_native(self):
        import test_apple_costume_channel as fixture
        from webtools.core import live_costume as live
        fixture.PreviewTest.setUp(self)
        self.runtime._manager = self.manager
        state = self.runtime.home_preview_state
        with patch.object(live, "time", time):
            for region, other in (("gl", "jp"), ("jp", "gl")):
                prefix, port, secret = self.call(region)["code"].split("-")
                self.assertEqual(prefix, region.upper())
                ticket = int(port), -1, bytes.fromhex(secret)
                wrong = fixture.NativeTest.start(self, "standalone", other, ticket)
                wrong.wait(timeout=5)
                self.assertEqual(state(), "waiting")
                child = fixture.NativeTest.start(self, "standalone", region, ticket)
                fixture.until(lambda: state() == region)
                self.call(other, 409)
                form = self.f.form()
                self.assertTrue(form["form"]["homePreview"])
                self.assertNotIn(secret, json.dumps(form))
                self.assertNotIn("region", [field["name"] for field in form["fields"]])
                slot = dict(action="set_slot", member="101", suit="1")
                self.assertNotEqual(self.f.run_tool(**slot, region=other)[0], "done")
                self.assertEqual(self.f.run_tool(**slot, region=region)[0], "done")
                for action in ("send", "restore", "send"):
                    result, _, message = self.f.run_tool(action=action, file=str(self.f.apple), language="en")
                    self.assertEqual(result, "done", message)
                    self.assertEqual(message, live.REPORTS["restored" if action == "restore" else "shown"][1])
                self.call("stop")
                out, _ = child.communicate(timeout=6)
                self.assertEqual(child.returncode, 0)
                self.assertTrue(out.endswith(b"restore\nend 2\n"), out)
                self.assertEqual(state(), "idle")
                self.assertNotIn("homePreview", self.f.form()["form"])
