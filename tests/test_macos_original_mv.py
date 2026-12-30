"""Exercise both ends of the loopback bridge without launching a game."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "macos/runtime"))
import elichika_macos as mac


class PairedEditor(unittest.TestCase):
    def test_relay(self):
        state = SimpleNamespace(_lock=threading.RLock(), _console_job=None, ui_token="private",
                                mv_relay=mac.OriginalMVRelay(), _playcover_pair=("one-use", time.monotonic() + 120))
        server = ThreadingHTTPServer(("127.0.0.1", 0), mac.secure_ui_handler(BaseHTTPRequestHandler, state, playcover=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_port

        def post(body, client=False, token=None, origin=None, owner=True):
            headers = {"Origin": origin or f"http://127.0.0.1:{port}"}
            if client:
                if token:
                    headers["X-Elichika-MV"] = token
            elif owner:
                headers["Cookie"] = mac.COOKIE_NAME + "=private"
            conn = HTTPConnection("127.0.0.1", port, timeout=4)
            try:
                endpoint = "exchange" if client else "request"
                conn.request("POST", "/playcover-editor/" + endpoint, json.dumps(body), headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        status = {"version": 1, "command": "status"}
        self.assertFalse(post(status)[1]["result"]["available"])
        self.assertEqual(post(status, owner=False)[0], 401)
        self.assertEqual(post(status, origin="https://example.invalid")[0], 403)
        self.assertEqual(post({}, True, "wrong")[0], 403)
        pair = {"pair": "one-use"}
        token = post(pair, True)[1]["token"]
        self.assertEqual(post(pair, True)[0], 403)
        self.assertIn("error", post({"command": "install", "version": 1})[1])
        with ThreadPoolExecutor() as pool:
            reply = {}
            for action in ["status", "open", "pause", "seek", "previewEdits", "play", "close"]:
                request = dict(status, command=action)
                if action == "previewEdits":
                    request.update(session="paired", edits=[dict(kind=1, track=1, sourceStartSeconds=1,
                        sourceDurationSeconds=4, startSeconds=0, durationSeconds=0, value=43)])
                pending = pool.submit(post, request)
                item = post(reply, True, token)[1]
                self.assertEqual(item["request"], request)
                reply = {"reply": {"key": item["key"], "result": {"available": True, "action": action}}}
                if action == "close":
                    post(reply, True, token)
                    self.assertEqual(pending.result()[1]["result"]["action"], action)
                else:
                    if action != "status":
                        self.assertEqual(previous.result()[1]["result"]["action"], prev_action)
                    previous, prev_action = pending, action
        state.mv_relay.pair("next")
        self.assertEqual(post({}, True, token)[0], 403)
        state.mv_relay.seen -= 5
        self.assertFalse(post(status)[1]["result"]["available"])
