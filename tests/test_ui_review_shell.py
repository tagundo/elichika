"""The page shell of the server-content panel after the interface review (2026-12-23).

What a first-time user meets around every tool: the name of the screen, a failed job without a
traceback on a phone, the question before a risky tool, touch sizes. The page itself is driven in
Chromium by tests/adminui_ui_review_shell_browser.js when node and playwright are there.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from adminui import i18n  # noqa: E402
from adminui.jobs import JobManager  # noqa: E402

WEB = ROOT / "adminui" / "web"
HEADING = "Elichika · Server content"


def _run_failing_job(error, lang="ko"):
    """A job whose tool raises *error*: (its events, what went to the server's own log)."""
    with tempfile.TemporaryDirectory() as root:
        manager = JobManager(root=root)
        job = manager.create("synthetic-tool", lang=lang)

        def tool(unused):
            raise error

        log = io.StringIO()
        with contextlib.redirect_stderr(log):
            worker = manager.run_async(job, tool)
            worker.join(10)
        if worker.is_alive():
            raise AssertionError("the job did not end")
        return [job.event_at(index, 0) for index in range(job.event_count)], log.getvalue()


class FailedJobLogTests(unittest.TestCase):
    def test_a_message_for_the_user_comes_without_a_traceback(self):
        for error in (ValueError("이 파일은 의상 파일이 아닙니다."), RuntimeError("설치하지 못했습니다.")):
            with self.subTest(error=type(error).__name__):
                events, server_log = _run_failing_job(error)
                self.assertNotIn("Traceback", json.dumps(events, ensure_ascii=False))
                lines = [event["line"] for event in events if event["type"] == "log"]
                # One plain line in the user's language, then the message with the prefix the page knows.
                self.assertEqual(lines[-2:], [i18n.tr("This did not finish. The reason is on the next line.", "ko"),
                                              f"ERROR: {error}"])
                self.assertNotEqual(lines[-2], "This did not finish. The reason is on the next line.")
                self.assertEqual(events[-1]["type"], "done")
                self.assertEqual(events[-1]["status"], "error")
                self.assertEqual(events[-1]["summary"], str(error))
                # Nothing is lost for whoever helps: the server's own log has the whole traceback.
                self.assertIn("Traceback (most recent call last):", server_log)
                self.assertIn(str(error), server_log)

    def test_an_unexpected_error_keeps_its_traceback_as_a_marked_detail(self):
        # Subclasses of ValueError / RuntimeError (a broken file, a bug) are not messages for the user.
        try:
            b"\xff".decode("utf-8")
        except UnicodeDecodeError as error:
            broken_text = error
        for error in (KeyError("suit_master_id"), broken_text, NotImplementedError("later")):
            with self.subTest(error=type(error).__name__):
                events, server_log = _run_failing_job(error)
                logs = [event for event in events if event["type"] == "log"]
                details = [event for event in logs if "Traceback (most recent call last):" in event["line"]]
                self.assertEqual(len(details), 1, logs)
                self.assertIs(details[0].get("detail"), True)
                self.assertTrue(details[0]["line"].startswith(
                    i18n.tr("Technical details (send these when you ask for help):", "ko") + "\n"), details[0]["line"])
                self.assertEqual(logs[-1], details[0])
                self.assertEqual(logs[-2]["line"], f"ERROR: {error}")
                self.assertNotIn("detail", logs[-2])
                self.assertIn("Traceback (most recent call last):", server_log)

    def test_english_stays_english(self):
        events, _ = _run_failing_job(ValueError("not a costume"), lang="en")
        lines = [event["line"] for event in events if event["type"] == "log"]
        self.assertEqual(lines[-2:], ["This did not finish. The reason is on the next line.", "ERROR: not a costume"])


class ShellTextTests(unittest.TestCase):
    def test_every_shell_string_has_korean_and_japanese(self):
        self.assertTrue(i18n._UI_SHELL_STRINGS)
        for source, values in i18n._UI_SHELL_STRINGS.items():
            with self.subTest(source=source):
                self.assertEqual(len(values), 2)
                for lang, text in zip(("ko", "ja"), values):
                    self.assertTrue(text.strip())
                    self.assertNotEqual(text, source)
                    # The block's own wording is what the user gets (no older entry with the same key).
                    self.assertEqual(i18n.tr(source, lang), text)
                    self.assertEqual(sorted(re.findall(r"\{\w+\}", text)), sorted(re.findall(r"\{\w+\}", source)))
                    # A text that ends with ": " is joined with what follows it.
                    self.assertEqual(text.endswith(": "), source.endswith(": "))

    def test_the_screen_has_the_name_the_apps_give_it(self):
        page = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>{HEADING}</title>", page)
        self.assertIn(f'<h1 data-i18n="{HEADING}">{HEADING}</h1>', page)
        for old in ("Database Admin", "DB Admin", "Pick a tool on the left."):
            self.assertNotIn(old, page)
        self.assertEqual(i18n.tr(HEADING, "ko"), "Elichika · 서버 콘텐츠")
        self.assertEqual(i18n.tr(HEADING, "ja"), "Elichika · サーバーコンテンツ")
        # The self-test that CI runs looks for the same heading.
        selftest = (ROOT / "adminui" / "selftest.py").read_text(encoding="utf-8")
        self.assertIn(f'"{HEADING}".encode("utf-8") in body', selftest)
        self.assertNotIn('b"Database Admin"', selftest)
        script = (WEB / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn(f'document.title = T("{HEADING}");', script)

    def test_every_text_of_the_page_markup_is_translated(self):
        page = (WEB / "index.html").read_text(encoding="utf-8")
        keys = re.findall(r'data-i18n(?:-label)?="([^"]+)"', page)
        self.assertIn("Close", keys)
        for lang in ("ko", "ja"):
            table = i18n.all_strings(lang)
            for key in keys:
                with self.subTest(lang=lang, key=key):
                    self.assertTrue(table.get(key) and table[key] != key)
        script = (WEB / "ui" / "app.js").read_text(encoding="utf-8")
        for key in ("Language", "Technical details", "Could not load the list: ", "Nothing matches.",
                    "Adding files… ({done}/{total}) {name}", "Game data entries to remove: ", "MV decks",
                    "Last played decks", "Show log", "Try again", "Load options", "Cancel"):
            with self.subTest(key=key):
                self.assertIn(f'"{key}"', script)
                self.assertNotEqual(i18n.tr(key, "ko"), key)
                self.assertNotEqual(i18n.tr(key, "ja"), key)
        # The raw English wrapper inside a list is gone.
        self.assertFalse("(error: " in script)


class ConfirmContractTests(unittest.TestCase):
    CONFIRM = {"title": "Restore this backup?", "text": "Every account goes back.", "button": "Restore"}

    def test_a_tool_definition_carries_confirm_to_the_page(self):
        from adminui.tools import registry
        tool = {"id": "synthetic", "label": "Synthetic", "description": "", "run": lambda job, params: "",
                "fields": [], "confirm": dict(self.CONFIRM)}
        with mock.patch.object(registry, "TOOLS", [tool]):
            for lang in (None, "ko", "ja"):
                public = registry.public_tools(lang)
                self.assertEqual(public[0]["confirm"], self.CONFIRM)
                self.assertNotIn("run", public[0])

    def test_the_page_asks_with_its_own_cancellable_box(self):
        script = (WEB / "ui" / "app.js").read_text(encoding="utf-8")
        body = script.split("function confirmToolRun(tool) {", 1)[1].split("\nfunction ", 1)[0]
        for needed in ('T("Cancel")', 'class: "danger tool-confirm-accept"', "cancel.focus()", "confirm.title",
                       "confirm.text", "confirm.button", "finish(false)"):
            self.assertIn(needed, body)
        # No native confirm(): the app web views do not all have it.
        self.assertIsNone(re.search(r"window\.confirm\(|(?<![\w.$])confirm\(", script))
        run = script.split("async function runTool(", 1)[1].split("\nfunction streamJob", 1)[0]
        # Asked after the form is complete and before anything is started or shown as running.
        self.assertLess(run.index('T("Please fill in: ")'), run.index("confirmToolRun(tool)"))
        self.assertLess(run.index("confirmToolRun(tool)"), run.index("setRunning(true)"))
        self.assertLess(run.index("confirmToolRun(tool)"), run.index('"/api/run/"'))
        # The form is compared with what it was when the question was put, not with parameters that the
        # removal tools have rewritten by then: the red button has to run those tools too.
        self.assertIn("const asked = JSON.stringify(collectParams());", run)
        self.assertIn("JSON.stringify(collectParams()) !== asked", run)
        self.assertNotIn("!== JSON.stringify(params)", run)


class TouchAndLayoutTests(unittest.TestCase):
    def setUp(self):
        self.style = (WEB / "ui" / "style.css").read_text(encoding="utf-8")

    def test_touch_targets_are_raised_only_for_touch_and_narrow_windows(self):
        block = self.style.split("@media (pointer: coarse), (max-width: 720px) {", 1)[1].split("\n}\n", 1)[0]
        for selector in (".field.checkbox label", ".addon-file-actions button", ".options-error button",
                         "button.removal-log", ".dyn-row button", "#console-close", ".multi-rm",
                         ".field-advanced summary", ".log-detail summary",
                         ".game-quality-operation-log > summary"):
            with self.subTest(selector=selector):
                self.assertIn(selector, block)
        self.assertIn("min-height: 44px", block)
        self.assertIn("min-width: 44px", block)
        # The Mac window keeps its compact buttons.
        self.assertIn(".addon-file-actions button { min-height: 36px;", self.style)

    def test_the_page_keeps_room_for_the_open_console(self):
        self.assertIn("body.console-open main { padding-bottom: calc(55vh + 14px); }", self.style)
        self.assertIn("max-height: 55vh", self.style)
        script = (WEB / "ui" / "app.js").read_text(encoding="utf-8")
        # Every place that shows or hides the console goes through the one helper.
        self.assertEqual(len(re.findall(r'\$\("#console"\)\.classList\.(?:add|remove|toggle)\(', script)), 1)
        self.assertGreaterEqual(script.count("setConsoleShown("), 6)

    def test_panel_settings_keep_their_close_button_in_view(self):
        script = (WEB / "ui" / "panel-settings.js").read_text(encoding="utf-8")
        self.assertIn("position:sticky;top:-18px;", script)
        self.assertIn("heading.after(actions)", script)
        self.assertNotIn("bottom: -18px;", self.style)
        shared = ROOT / "modtools" / "webtools" / "web" / "static" / "panel-settings.js"
        if shared.is_file():
            self.assertEqual(shared.read_bytes(), (WEB / "ui" / "panel-settings.js").read_bytes())


class ShellBrowserTests(unittest.TestCase):
    def test_the_page_in_a_phone_sized_browser(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        probe = subprocess.run([node, "-e", "const p = require('playwright'); process.stdout.write(p.chromium.executablePath())"],
                               capture_output=True, text=True, timeout=30)
        if probe.returncode != 0:
            self.skipTest("playwright is not installed")
        env = dict(os.environ, PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE="1")
        if not env.get("CHROMIUM_EXECUTABLE") and not os.path.exists("/usr/bin/chromium"):
            if not os.path.exists(probe.stdout.strip()):
                self.skipTest("no Chromium for playwright")
            env["CHROMIUM_EXECUTABLE"] = probe.stdout.strip()
        with tempfile.TemporaryDirectory() as evidence:
            env.setdefault("EVIDENCE_DIR", evidence)
            done = subprocess.run([node, str(ROOT / "tests" / "adminui_ui_review_shell_browser.js")],
                                  cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("PASS_UI_REVIEW_SHELL", done.stdout)


if __name__ == "__main__":
    unittest.main()
