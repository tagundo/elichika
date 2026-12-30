"""Integrated host and private socketpair. No server, device or user data."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import elichika_ios_runtime as runtime


class HomeCostume(unittest.TestCase):
    def setUp(self):
        self.manager = SimpleNamespace(apple_costume_region="gl")
        self.host = SimpleNamespace(manager=self.manager, config={"region": "gl"})
        for name, value in (("_management", self.host), ("_native", None),
                            ("_cancel", threading.Event()), ("_costume_suspended", threading.Event()),
                            ("_state", {"phase": "ready", "ready": True})):
            mock = patch.object(runtime, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.addCleanup(runtime._disconnect_home_costume)

    def test_approval_is_scoped_to_the_foreground_host_and_region(self):
        self.assertTrue(runtime._home_allowed(self.host, "gl"))
        self.assertFalse(runtime._home_allowed(self.host, "jp"))
        self.assertFalse(runtime._home_allowed(SimpleNamespace(), "gl"))
        runtime.lifecycle("background")
        self.assertFalse(runtime._home_allowed(self.host, "gl"))
        runtime.lifecycle("foreground")
        self.assertTrue(runtime._home_allowed(self.host, "gl"))
        self.manager.apple_costume_region = "both"
        self.assertFalse(runtime._home_allowed(self.host, "gl"))
        self.manager.apple_costume_region = "gl"
        runtime._cancel.set()
        self.assertFalse(runtime._home_allowed(self.host, "gl"))
        self.assertEqual(runtime._home_costume_status(), {"connected": False})

    def test_cancel_before_handshake_releases_peer_and_never_reconnects(self):
        import sys
        tools = Path(__file__).resolve().parents[3] / "modtools"
        with patch.object(sys, "path", [str(tools), *sys.path]):
            peer, key = runtime._offer_home_costume("gl")
            with peer:
                self.assertFalse(peer.get_inheritable())
                self.assertEqual(len(key), 32)
                channel = self.manager.apple_costume_channel
                runtime.lifecycle("background")
                channel.worker.join(3)
                self.assertFalse(channel.worker.is_alive())
                self.assertIsNone(self.manager.apple_costume_channel)
                self.assertFalse(runtime._home_costume_status()["connected"])
                self.assertIsNone(runtime._offer_home_costume("gl"))
            runtime.lifecycle("foreground")
            self.assertFalse(runtime._home_costume_status()["connected"])
            self.assertIsNone(self.manager.apple_costume_channel)

    @unittest.skipUnless(os.environ.get("COSTUME_PROBES"), "requires ModTools fixtures and native receiver probes")
    def test_live_receiver_and_revocation(self):
        import test_apple_live_costume as fixtures
        from webtools.core import live_costume as live
        case = fixtures.AppleFiles()
        case.setUpClass()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.host.manager = manager = case.manager
        self.addCleanup(runtime._disconnect_home_costume)
        with patch.object(live, "time", time):
            for region, event in (("gl", "background"), ("jp", "terminate")):
                with self.subTest(region=region):
                    runtime.lifecycle("foreground")
                    self.host.config["region"] = manager.apple_costume_region = region
                    self.assertIsNone(runtime._offer_home_costume("gl" if region == "jp" else "jp"))
                    self.assertNotIn("homePreview", case.form()["form"])
                    peer, key = runtime._offer_home_costume(region)
                    with peer:
                        self.assertIsNone(runtime._offer_home_costume(region))
                        self.assertEqual(runtime._home_costume_status(), {"connected": False})
                        fd = peer.detach()
                        program = Path(os.environ["COSTUME_PROBES"]) / ("integrated-" + region)
                        try:
                            child = subprocess.Popen([program, str(fd), "0"], stdin=subprocess.PIPE,
                                                     stdout=subprocess.PIPE, pass_fds=(fd,))
                        finally:
                            os.close(fd)
                    try:
                        child.stdin.write(key)
                        child.stdin.flush()
                        until = time.monotonic() + 5
                        while time.monotonic() < until and not runtime._home_costume_status()["connected"]:
                            time.sleep(.02)
                        self.assertEqual(runtime._home_costume_status(), {"connected": True})
                        self.assertEqual(json.loads(runtime.status()), {"phase": "ready", "ready": True})
                        form = case.form("ko")
                        self.assertTrue(form["form"]["homePreview"])
                        self.assertEqual(form["form"]["name"], "홈·MV 의상 미리보기")
                        action = next(f for f in form["fields"] if f["name"] == "action")
                        self.assertEqual(action["default"], "set_slot")
                        state, lines, _ = case.run_tool(action="set_slot", member="101", suit="1", language="ko")
                        self.assertEqual(state, "done")
                        self.assertTrue(any(region.upper() in line for line in lines))
                        self.assertNotIn(key.hex(), json.dumps(form))
                        for action in ("send", "restore", "send"):
                            result, _, message = case.run_tool(action=action, file=str(case.apple), language="en")
                            self.assertEqual(result, "done", message)
                            self.assertEqual(message, live.REPORTS["restored" if action == "restore" else "shown"][1])
                        runtime.lifecycle(event)
                        out, _ = child.communicate(timeout=6)
                        self.assertEqual(child.returncode, 0)
                        self.assertTrue(out.endswith(b"restore\nend 2\n"), out)
                        self.assertIsNone(manager.apple_costume_session)
                        self.assertIsNone(manager.apple_costume_channel)
                        self.assertIsNone(runtime._offer_home_costume(region))
                        runtime.lifecycle("foreground")
                        self.assertFalse(runtime._home_costume_status()["connected"])
                        self.assertEqual(case.form("ko")["form"]["name"], "iOS 의상 검사")
                    finally:
                        if child.poll() is None:
                            child.kill()
                            child.wait()
                        child.stdin.close()
                        child.stdout.close()
