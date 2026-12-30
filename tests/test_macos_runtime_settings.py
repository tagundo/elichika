"""Automatic stop, log file and language settings of the Mac app runtime."""
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "macos/runtime"), str(ROOT / "tests")]
import test_macos_runtime as base
from elichika_macos import GAME_DATA_LOCALES, LogBuffer, LogFile, MAX_AUTO_STOP_MINUTES

SERVER = """import http.server,json,os
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({'ready':True,'token':os.environ['ELICHIKA_READY_TOKEN']}).encode())
address=json.load(open('config.json'))['server_address']
http.server.HTTPServer(('127.0.0.1',int(address.rsplit(':',1)[1])),Handler).serve_forever()
"""


def wait(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(.01)
    return condition()


class SettingsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="elichika-mac-settings-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.resources = root / "Example.app/Contents/Resources"
        self.resources.mkdir(parents=True)
        self.data = root / "data"
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)

    def start(self):
        runtime = base.StubRuntime(self.resources, self.data, self.data / "sukusta", "en")
        self.addCleanup(runtime.close)
        self.ready = runtime.start()
        self.assertTrue(wait(lambda: runtime.state()["prepared"]), runtime.state())
        runtime.binary.parent.mkdir(parents=True, exist_ok=True)
        runtime.binary.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -B -c {shlex.quote(SERVER)}\n")
        runtime.binary.chmod(0o755)
        config = json.loads((self.data / "config.json").read_text())
        config["server_address"] = f"127.0.0.1:{base.unused_port()}"
        (self.data / "config.json").write_text(json.dumps(config))
        return runtime

    def settings(self, value=None):
        connection = http.client.HTTPConnection(urlsplit(self.ready["control_url"]).netloc, timeout=5)
        try:
            connection.request("GET" if value is None else "POST", "/v1/settings",
                               body=None if value is None else json.dumps(value),
                               headers={"Authorization": "Bearer " + self.ready["token"], "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def serve(self, runtime):
        runtime.controller.manual_start()
        self.assertTrue(wait(lambda: runtime.controller.state()["http_ready"]), runtime.controller.state())

    def test_settings_are_validated_saved_and_read_back_on_the_next_start(self):
        runtime = self.start()
        self.assertEqual(self.settings(), (200, {"language": "en", "auto_stop_minutes": 0, "locales": "ja,en,zh,ko"}))
        for value in ({}, {"other": 1}, {"auto_stop_minutes": -1}, {"auto_stop_minutes": True}, {"auto_stop_minutes": "5"},
                      {"auto_stop_minutes": MAX_AUTO_STOP_MINUTES + 1}, {"language": "fr"}, {"language": ["ko"]},
                      {"locales": "fr"}, {"locales": ["ko"]}, {"locales": ""}, {"locales": None}):
            with self.subTest(value=value):
                self.assertEqual(self.settings(value)[0], 400)
        self.assertEqual(self.settings({"auto_stop_minutes": MAX_AUTO_STOP_MINUTES})[1]["auto_stop_minutes"], 10080)
        self.assertEqual(self.settings({"language": "ko"}),
                         (200, {"language": "ko", "auto_stop_minutes": 10080, "locales": "ja,en,zh,ko"}))
        self.assertEqual(json.loads((self.data / "config.json").read_text())["webui_language"], "ko")
        self.assertEqual(os.environ["SIFAS_LANG"], "ko")
        self.assertIn("lang=ko", runtime.new_playcover_pair()["url"])
        runtime.close()
        self.assertEqual(self.start().state()["server"]["auto_stop_minutes"], 10080)

    def test_game_data_languages_are_the_phone_choices_and_wait_for_the_next_start(self):
        page = (ROOT / "ios/python/elichika_ios/web/management.js").read_text()
        choices = json.loads(re.search(r"\n    locales:\{.*?choices:(\[\[.*?\]\])", page)[1])
        self.assertEqual([row[0] for row in choices], list(GAME_DATA_LOCALES))
        contract = (ROOT / "macos/App/RuntimeContract.swift").read_text()
        self.assertIn('case all = "%s", %s, %s, %s, %s\n' % GAME_DATA_LOCALES, contract)
        runtime = self.start()
        path = self.data / "config.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), owner_mod_setting="retain")))
        for value in GAME_DATA_LOCALES[1:]:
            status, settings = self.settings({"locales": value})
            self.assertEqual((status, settings["locales"], self.settings()[1]["locales"]), (200, value, value))
        config = json.loads(path.read_text())
        self.assertEqual((config["locales"], config["owner_mod_setting"]), ("zh", "retain"))
        self.serve(runtime)
        self.assertEqual(self.settings({"locales": "ko"})[0], 409)
        runtime.controller.manual_stop()
        self.assertTrue(runtime.controller.begin_job())
        self.assertEqual(self.settings({"locales": "ko"})[0], 409)
        runtime.controller.finish_job(True)
        self.assertEqual(json.loads(path.read_text())["locales"], "zh")

    def test_offline_management_restarts_with_new_game_data_languages(self):
        runtime = self.start()
        controller = runtime.controller
        events = []
        with patch.object(controller, "_stop_management_locked", lambda: events.append("stop")), \
                patch.object(controller, "_ensure_management_locked",
                             lambda: events.append(json.loads((self.data / "config.json").read_text())["locales"])):
            controller.write_locales("ja,en,zh,ko")
            self.assertEqual(events, [])
            controller.write_locales("ja")
            self.assertEqual(events, ["stop", "ja"])

    def test_a_damaged_settings_file_means_no_timer(self):
        self.data.mkdir()
        for raw in ("", "[]", "{", '{"auto_stop_minutes": "9"}', '{"auto_stop_minutes": 99999}'):
            (self.data / "app-settings.json").write_text(raw)
            runtime = self.start()
            self.assertEqual(runtime.state()["server"]["auto_stop_minutes"], 0)
            runtime.close()

    def test_timer_starts_when_the_server_is_ready_and_stops_it(self):
        runtime = self.start()
        self.assertEqual(self.settings({"auto_stop_minutes": 1})[0], 200)
        self.assertIsNone(runtime.state()["server"]["auto_stop_minutes_left"])
        self.serve(runtime)
        self.assertEqual(runtime.state()["server"]["auto_stop_minutes_left"], 1)
        # The same value must not restart the countdown; another value must.
        timer = runtime.controller._auto_stop_timer
        self.settings({"auto_stop_minutes": 1})
        self.assertIs(runtime.controller._auto_stop_timer, timer)
        runtime.controller.set_auto_stop(.2 / 60)
        self.assertTrue(wait(lambda: not runtime.controller.is_running()))
        state = runtime.controller.state()
        self.assertEqual((state["status"], state["error"], state["auto_stop_minutes_left"]), ("stopped", None, None))
        self.assertIn("[server] automatic stop timer expired.", [row["line"] for row in runtime.logs.after(0)["entries"]])

    def test_zero_and_manual_stop_cancel_and_a_new_start_counts_afresh(self):
        runtime = self.start()
        self.settings({"auto_stop_minutes": 5})
        self.serve(runtime)
        self.settings({"auto_stop_minutes": 0})
        self.assertIsNone(runtime.controller._auto_stop_timer)
        self.settings({"auto_stop_minutes": 5})
        old = runtime.controller._auto_stop_timer
        runtime.controller.manual_stop()
        self.assertIsNone(runtime.controller._auto_stop_timer)
        old.function()  # a cancelled timer that had already fired
        self.serve(runtime)
        self.assertIsNot(runtime.controller._auto_stop_timer, old)
        old.function()
        self.assertTrue(runtime.controller.is_running())

    def test_an_installation_pauses_the_timer(self):
        runtime = self.start()
        controller = runtime.controller
        self.settings({"auto_stop_minutes": 5})
        self.serve(runtime)
        self.assertTrue(controller.begin_job())
        self.assertIsNone(controller._auto_stop_timer)
        self.assertTrue(controller.finish_job(True))
        self.assertIsNotNone(controller._auto_stop_timer)
        self.assertTrue(controller.stop())
        self.assertIsNone(controller._auto_stop_timer)
        self.assertTrue(controller.start())
        self.assertTrue(wait(lambda: controller.state()["http_ready"]))
        self.assertIsNone(controller._auto_stop_timer)
        controller.finish()
        self.assertIsNotNone(controller._auto_stop_timer)

    def test_a_crash_keeps_its_error_and_ends_the_timer(self):
        runtime = self.start()
        self.settings({"auto_stop_minutes": 5})
        self.serve(runtime)
        runtime.controller._process.kill()
        self.assertTrue(wait(lambda: runtime.controller.state()["error"]))
        self.assertIsNone(runtime.controller._auto_stop_timer)

    def test_log_file_survives_the_app_and_holds_redacted_lines(self):
        runtime = self.start()
        path = Path(runtime.state()["log_file"])
        self.assertEqual(path, self.data / "logs/elichika.log")
        runtime.logs.write("secret " + self.ready["token"] + " 한글")
        runtime.close()
        first = path.read_text()
        self.assertIn("secret [redacted] 한글\n", first)
        self.assertNotIn(self.ready["token"], first)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.start().close()
        self.assertTrue(path.read_text().startswith(first))
        self.assertEqual(path.read_text().count("==== session "), 2)


class LogFileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="elichika-mac-log-")
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "logs/elichika.log"

    def test_a_large_file_is_emptied_at_the_next_start(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b"x" * (LogFile.ROTATE_BYTES + 1))
        log = LogFile(self.path, self.fail)
        log.write("new")
        log.close()
        self.assertLess(self.path.stat().st_size, 100)
        self.assertTrue(self.path.read_text().endswith("new\n"))

    def test_an_unusable_file_pauses_only_the_file(self):
        self.path.parent.mkdir()
        target = self.path.parent / "elsewhere"
        target.write_text("keep")
        self.path.symlink_to(target)
        logs = LogBuffer()
        logs.attach(self.path)
        self.assertTrue(wait(lambda: logs._counter == 1))
        logs.write("still visible")
        lines = [row["line"] for row in logs.after(0)["entries"]]
        self.assertIn("Log file paused", lines[0])
        self.assertEqual(lines[1:], ["still visible"])
        self.assertEqual(target.read_text(), "keep")

    def test_a_stalled_disk_never_grows_memory_without_bound(self):
        failures = []
        with patch.object(LogFile, "_run", lambda self: None):
            log = LogFile(self.path, lambda: failures.append(1))
        for _ in range(6):
            log.write("x" * (LogFile.PENDING_BYTES // 4))
        self.assertEqual((failures, len(log._pending)), ([1], 0))


if __name__ == "__main__":
    unittest.main()
