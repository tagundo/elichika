"""Words of the Mac app that a person without technical knowledge has to understand.

The Swift sources cannot be built here, so their texts are read as text: every
``model.text(en, ko, ja)`` has all three languages, the names shared with the Android
and iOS apps are the agreed ones, and the runtime puts its own failures and console
lines into Korean and Japanese on the way out while English stays as it was.
"""
import http.client
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "macos/runtime"), str(ROOT / "tests")]
import test_macos_runtime as base
from elichika_macos import LogBuffer, localize_error, localize_log_line

APP = ROOT / "macos/App"
# The smoke test is a program of its own, not a screen of the app.
SOURCES = sorted(path for path in APP.glob("*.swift") if path.name != "NativeSmokeTest.swift")
LITERAL = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
HANGUL = re.compile(r"[\uac00-\ud7a3]")


def literals():
    for path in SOURCES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("//"):
                continue
            for match in LITERAL.finditer(line):
                yield path.name, number, match.group(1)


def text_calls(source):
    """The three arguments of every model.text( call (text( inside the model itself), or None where
    they are not three literals."""
    for start in re.finditer(r"(?<![A-Za-z_])(?:model\.)?text\(", source):
        if source[:start.start()].endswith("func "):
            continue  # the helper's own definition
        position, found = start.end(), []
        for index in range(3):
            match = re.compile(r'\s*"((?:[^"\\\n]|\\.)*)"\s*' + ("," if index < 2 else r"\)")).match(source, position)
            if not match:
                found = None
                break
            found.append(match.group(1))
            position = match.end()
        yield source.count("\n", 0, start.start()) + 1, found


class SwiftTextTests(unittest.TestCase):
    def test_every_text_call_has_english_korean_and_japanese(self):
        seen = 0
        for path in SOURCES:
            for line, values in text_calls(path.read_text(encoding="utf-8")):
                where = f"{path.name}:{line}"
                self.assertIsNotNone(values, where + ": model.text( needs three string literals")
                for value in values:
                    self.assertTrue(value.strip(), where + ": empty text")
                if len(set(values)) > 1:  # a name that is the same everywhere needs no Korean
                    self.assertTrue(HANGUL.search(values[1]), where + ": the second text is the Korean one")
                self.assertFalse(HANGUL.search(values[0] + values[2]), where + ": Korean in the English or Japanese text")
                seen += 1
        self.assertGreater(seen, 100)

    def test_korean_texts_use_the_shared_words(self):
        for name, line, value in literals():
            if not HANGUL.search(value):
                continue
            for word in ("유저 관리", "누락분", "코스튬", "클론"):
                self.assertNotIn(word, value, f"{name}:{line}")

    def test_names_shared_with_the_other_apps(self):
        every = {value for _name, _line, value in literals()}
        for name in (
                "서버 콘텐츠", "서버 설정", "계정", "에셋 편집 도구", "앱 설정", "사용 안내", "설정 및 도움말",
                "서버 시작", "서버 중지", "서버·계정 초기화…", "전부 초기화",
                "누락 게임 파일 받기 (archive.org)…", "누락 게임 파일 받기 (출처 선택)…",
                "Reset server and accounts…", "Download missing game files (archive.org)…",
                "Download missing game files (choose source)…",
                "サーバー開始", "サーバー停止", "サーバーとアカウントを初期化…", "すべて初期化",
                "不足ゲームファイルを取得 (archive.org)…", "不足ゲームファイルを取得（取得元を選択）…"):
            self.assertIn(name, every)
        joined = "\n".join(every)
        for old in ("サーバー起動", "Archive 받기 범위", "GL APK", "JP APK", "서버 초기화 (모드 제거)"):
            self.assertNotIn(old, joined)

    def test_the_playcover_item_says_that_it_pairs_the_mv_editor(self):
        every = {value for _name, _line, value in literals()}
        self.assertIn("PlayCover의 3D MV 편집기 연결…", every)
        self.assertIn("PlayCover의 3D MV 편집기 연결", every)
        self.assertNotIn("PlayCover 연결…", every)
        self.assertNotIn("PlayCover 연결", every)

    def test_the_guide_is_a_numbered_first_time_order_in_each_language(self):
        source = (APP / "ElichikaApp.swift").read_text(encoding="utf-8")
        body = source[source.index("private var guideText"):]
        body = body[:body.index("\n    }\n")]
        guides = [value for value in LITERAL.findall(body) if value.startswith("1. ")]
        self.assertEqual(len(guides), 3)
        for guide in guides:
            for step in ("1. ", "\\n2. ", "\\n3. ", "\\n4. "):
                self.assertIn(step, guide)
            self.assertIn("\\(address)", guide)
            self.assertIn("\\(model.libraryDirectory)", guide)
            self.assertNotIn("0.0.0.0", guide)  # the plain choice in App settings does this


def table_sentences():
    """The sentences the app itself translates by exact match (NativeText.serviceMessage)."""
    source = (APP / "RuntimeContract.swift").read_text(encoding="utf-8")
    table = source[source.index("static func serviceMessage"):]
    return [value for line in table.splitlines() if line.strip().startswith("case ")
            for value in LITERAL.findall(line)]


class RuntimeWordsTests(unittest.TestCase):
    FAILURES = (
        "Port 8080 is already in use. The other process was left running.",
        "Server exited with code 2. Check the console.",
        "Console action exited with code 7. Check the console.",
        "Offline management exited with code 1. Retry opening the panel.",
        "Offline management preparation timed out. Retry opening the panel.",
        "Database maintenance is busy. Retry after the current operation finishes.",
    )

    def test_common_failures_are_korean_and_japanese(self):
        for failure in self.FAILURES:
            self.assertEqual(localize_error(failure, "en"), failure)
            self.assertEqual(localize_error(failure, "zh"), failure)
            korean, japanese = localize_error(failure, "ko"), localize_error(failure, "ja")
            self.assertTrue(HANGUL.search(korean), korean)
            self.assertFalse(re.search(r"[A-Za-z]{4,}", korean), korean)
            self.assertTrue(re.search(r"[\u3040-\u30ff]", japanese), japanese)
            self.assertFalse(re.search(r"[A-Za-z]{4,}", japanese), japanese)
        self.assertIn("8080", localize_error(self.FAILURES[0], "ko"))
        self.assertIn("서버 수신 주소", localize_error(self.FAILURES[0], "ko"))
        self.assertIn("待ち受けアドレス", localize_error(self.FAILURES[0], "ja"))
        self.assertIn("7", localize_error(self.FAILURES[2], "ja"))

    def test_other_texts_pass_unchanged(self):
        for language in ("en", "ko", "ja", "zh"):
            self.assertIsNone(localize_error(None, language))
            for text in ("PAYLOAD_FIXTURE_REFUSED", "COSTUME_RECOVERY_REQUIRED",
                         "x Port 8080 is already in use. The other process was left running.",
                         "Server exited with code 2. Check the console. More."):
                self.assertEqual(localize_error(text, language), text)

    def test_sentences_the_app_translates_itself_are_left_alone(self):
        sentences = table_sentences()
        self.assertIn("A Console operation is running. Retry after it finishes.", sentences)
        self.assertGreaterEqual(len(sentences), 12)
        codes = {"SERVER_ADDRESS_INVALID", "CDN_URL_INVALID", "CONFIG_INVALID", "CONFIG_SYMLINK"}
        for sentence in sentences:
            for language in ("ko", "ja"):
                self.assertEqual(localize_error(sentence, language), sentence)
            if sentence in codes:
                # English had no words for these: the bare code was shown.
                shown = localize_error(sentence, "en")
                self.assertNotEqual(shown, sentence)
                self.assertFalse(re.search(r"[A-Z]{3,}_[A-Z]", shown), shown)
            else:
                self.assertEqual(localize_error(sentence, "en"), sentence)

    def test_own_console_lines_are_translated_and_passed_on_lines_are_not(self):
        own = ("[setup] Ready. The game server is stopped.", "[server] Starting…", "[server] Stopped.",
               "[server] automatic stop timer expired.",
               "[console] Restoring bundled vanilla game data; installed mods will be removed.",
               "[console] Resetting all account progress while retaining logins.",
               "[console] Complete. The game server remains stopped. (exit 0)",
               "[console] Cancelled. The game server remains stopped. (exit 130)",
               "[console] Complete. The game server remains stopped.",
               "[console] Archive complete: 120 verified files; 7 downloaded, 113 reused.",
               "[console] Retained 3 local files outside Archive.",
               "[setup] Repairing the installed SIFAC stages: 2/5")
        for line in own:
            self.assertEqual(localize_log_line(line, "en"), line)
            korean, japanese = localize_log_line(line, "ko"), localize_log_line(line, "ja")
            self.assertTrue(HANGUL.search(korean), korean)
            self.assertTrue(re.search(r"[\u3040-\u30ff]", japanese), japanese)
            self.assertEqual(korean.split("]")[0], line.split("]")[0])  # the tag stays
        done = localize_log_line(own[6], "ko")
        self.assertIn("‘서버 시작’", done)  # what to do next
        self.assertIn("0", done)
        self.assertIn("「サーバー開始」", localize_log_line(own[6], "ja"))
        self.assertIn("130", localize_log_line(own[7], "ja"))
        self.assertIn("SIFAC 무대", localize_log_line(own[11], "ko"))
        self.assertIn("2/5", localize_log_line(own[11], "ja"))
        for number in ("120", "7", "113"):
            self.assertIn(number, localize_log_line(own[9], "ko"))
            self.assertIn(number, localize_log_line(own[9], "ja"))
        for passed_on in ("[server] Stopped. listening again", "[server] Starting… 127.0.0.1",
                          "[console] Running download", "[console] Complete. The game server remains stopped. (exit x)"):
            for language in ("ko", "ja"):
                self.assertEqual(localize_log_line(passed_on, language), passed_on)

    def test_a_failure_written_to_the_console_is_in_the_same_words_as_the_banner(self):
        # A failed task writes its failure twice, the second time with the exit code; a refused
        # start writes "[action] …". Neither may stay English next to a Korean banner.
        failed = "Console action exited with code 3. Check the console."
        in_use = "Port 8080 is already in use. The other process was left running."
        for language in ("ko", "ja"):
            for line in ("[console] " + failed, "[console] " + failed + " (exit 3)"):
                self.assertEqual(localize_log_line(line, language), "[console] " + localize_error(failed, language))
            self.assertEqual(localize_log_line("[action] " + in_use, language),
                             "[action] " + localize_error(in_use, language))
        self.assertNotIn("Complete", localize_log_line("[console] " + failed + " (exit 3)", "ko"))
        self.assertNotIn("완료", localize_log_line("[console] " + failed + " (exit 3)", "ko"))
        for line in ("[console] " + failed + " (exit 3)", "[action] " + in_use):
            self.assertEqual(localize_log_line(line, "en"), line)
        # Not the runtime's own failure: a line of the game server or a tool, or an unknown text.
        for other in ("[server] " + failed, "[console] something else (exit 2)",
                      "[console] CDN cache change was not saved to config.json. Check the console. (exit 0)"):
            for language in ("ko", "ja"):
                self.assertEqual(localize_log_line(other, language), other)

    def test_log_buffer_translates_only_when_asked(self):
        plain, korean = LogBuffer(), LogBuffer(translate=lambda line: localize_log_line(line, "ko"))
        for logs in (plain, korean):
            logs.write("[server] Stopped.")
            logs.write("[server] line of the game server")
        self.assertEqual([row["line"] for row in plain.after(0)["entries"]],
                         ["[server] Stopped.", "[server] line of the game server"])
        self.assertEqual([row["line"] for row in korean.after(0)["entries"]],
                         ["[server] 중지됨.", "[server] line of the game server"])


class RuntimeStateWordsTests(unittest.TestCase):
    def runtime(self, language):
        temporary = tempfile.TemporaryDirectory(prefix="elichika-mac-words-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        resources = root / "Example.app/Contents/Resources"
        resources.mkdir(parents=True)
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        runtime = base.StubRuntime(resources, root / "data", root / "data/sukusta", language)
        self.addCleanup(runtime.close)
        return runtime

    def fail_everything(self, runtime):
        runtime.controller._error = "Server exited with code 2. Check the console."
        runtime.controller._management_error = "Offline management preparation timed out. Retry opening the panel."
        runtime._error = "CONFIG_INVALID"
        runtime._console_job = {"status": "error", "running": False, "progress": None,
                                "error": "Console action exited with code 7. Check the console."}

    def test_state_sent_to_the_app_is_in_its_language(self):
        runtime = self.runtime("ko")
        self.fail_everything(runtime)
        state = runtime.state()
        self.assertIn("서버가 갑자기 멈췄습니다", state["server"]["error"])
        self.assertIn("다시 시도", state["management"]["error"])
        self.assertIn("작업이 실패했습니다", state["console"]["job"]["error"])
        self.assertEqual(state["error"], "CONFIG_INVALID")  # the app has Korean for this code
        # What is kept inside stays English.
        self.assertEqual(runtime.controller.state()["error"], "Server exited with code 2. Check the console.")
        self.assertEqual(runtime._console_job["error"], "Console action exited with code 7. Check the console.")
        runtime.logs.write("[server] Starting…")
        self.assertEqual(runtime.logs.after(0)["entries"][-1]["line"], "[server] 시작 중…")
        runtime.language = "ja"  # the language can change while the app runs
        runtime.logs.write("[server] Starting…")
        self.assertEqual(runtime.logs.after(0)["entries"][-1]["line"], "[server] 開始しています…")

    def test_english_state_is_unchanged_except_for_bare_codes(self):
        runtime = self.runtime("en")
        self.fail_everything(runtime)
        state = runtime.state()
        self.assertEqual(state["server"]["error"], "Server exited with code 2. Check the console.")
        self.assertEqual(state["management"]["error"], "Offline management preparation timed out. Retry opening the panel.")
        self.assertEqual(state["console"]["job"]["error"], "Console action exited with code 7. Check the console.")
        self.assertEqual(state["error"], "The settings file cannot be used. Check config.json.")
        runtime.logs.write("[server] Starting…")
        self.assertEqual(runtime.logs.after(0)["entries"][-1]["line"], "[server] Starting…")


class ControlReplyWordsTests(unittest.TestCase):
    """The replies the app turns into its orange banner, asked for the way the app asks."""

    def start(self, language):
        temporary = tempfile.TemporaryDirectory(prefix="elichika-mac-replies-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        resources = root / "Example.app/Contents/Resources"
        resources.mkdir(parents=True)
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        runtime = base.StubRuntime(resources, root / "data", root / "data/sukusta", language)
        self.addCleanup(runtime.close)
        ready = runtime.start()
        deadline = time.monotonic() + 10
        while not runtime.state()["prepared"] and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(runtime.state()["prepared"], runtime.state())
        runtime.binary.parent.mkdir(parents=True, exist_ok=True)
        runtime.binary.write_text("#!/bin/sh\nexit 0\n")
        runtime.binary.chmod(0o755)
        return runtime, ready

    def post(self, ready, path, value=None):
        connection = http.client.HTTPConnection(urlsplit(ready["control_url"]).netloc, timeout=5)
        try:
            connection.request("POST", path, body=json.dumps(value or {}),
                               headers={"Authorization": "Bearer " + ready["token"], "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def replies(self, language):
        runtime, ready = self.start(language)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            config = runtime.data / "config.json"
            value = json.loads(config.read_text())
            value["server_address"] = f"127.0.0.1:{port}"
            config.write_text(json.dumps(value))
            in_use = self.post(ready, "/v1/server/start")
        bad_address = self.post(ready, "/v1/server/config", {"server_address": "no address", "cdn_server": "https://example.com/"})
        self.assertEqual((in_use[0], bad_address[0]), (400, 400))
        self.console = [row["line"] for row in runtime.logs.after(0)["entries"]]
        return port, in_use[1]["error"], bad_address[1]["error"]

    def test_korean_app_gets_korean_sentences_and_the_codes_it_knows(self):
        port, in_use, bad_address = self.replies("ko")
        self.assertIn(f"포트 {port}번을 다른 프로그램이 이미 쓰고 있어", in_use)
        self.assertIn("[action] " + in_use, self.console)  # the console says it in the same words
        self.assertEqual(bad_address, "SERVER_ADDRESS_INVALID")  # NativeText.serviceMessage has Korean for it

    def test_english_app_gets_the_same_sentence_as_before_and_no_bare_code(self):
        port, in_use, bad_address = self.replies("en")
        self.assertEqual(in_use, f"Port {port} is already in use. The other process was left running.")
        self.assertIn("[action] " + in_use, self.console)
        self.assertEqual(bad_address, "Enter a valid server address, for example 127.0.0.1:8080.")


if __name__ == "__main__":
    unittest.main()
