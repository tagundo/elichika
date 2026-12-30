"""The SIFAC tools as a person without a manual meets them: questions before a removal, next steps, plain words."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from adminui import addon_files, i18n, serverctl
from adminui.jobs import JobManager
from adminui.tools import registry, sifac

REPO = Path(__file__).resolve().parents[1]
LANGUAGES = ("en", "ko", "ja")
SERVER = SimpleNamespace(restarted=False, restart_pending=False)


def tools(language):
    return {tool["id"]: tool for tool in registry.public_tools(language)}


def field(tool, name):
    return next(item for item in tool["fields"] if item["name"] == name)


class ConfirmTests(unittest.TestCase):
    def test_the_removals_ask_first_and_the_question_reaches_the_page(self):
        for name in ("remove_sifac", "remove_sifac_charts"):
            confirm = tools("ko")[name]["confirm"]
            self.assertEqual(set(confirm), {"title", "text", "button"})
            for text in confirm.values():  # The page translates the English source strings.
                for language in ("ko", "ja"):
                    self.assertIn(text, i18n._TABLES[language], text)
            self.assertTrue(confirm["title"].endswith("?"))
        self.assertNotIn("confirm", tools("ko")["install_sifac"])
        self.assertNotIn("confirm", tools("ko")["sifac_stage"])

    def test_removing_a_song_says_that_its_converted_charts_go_too(self):
        tool = registry.get_tool("remove_sifac")
        for text in (tool["description"], tool["confirm"]["text"]):
            self.assertIn("converted charts", text)
            self.assertIn("변환 채보", i18n.tr(text, "ko"))
            self.assertIn("変換譜面", i18n.tr(text, "ja"))
        self.assertIn("install (download) them again", tool["confirm"]["text"])
        self.assertIn("The songs stay", registry.get_tool("remove_sifac_charts")["confirm"]["text"])


class ServerLineTests(unittest.TestCase):
    def test_the_lines_about_the_server_of_a_whole_job_are_in_the_language_of_the_page(self):
        """An app (Mac, iOS) starts the server again, or leaves it stopped, after the tool: that line is not English."""
        controller = SimpleNamespace(begin_job=lambda: True, restart_is_pending=lambda: True, finish_job=lambda successful: successful)

        def fail(job):
            raise ValueError("x")
        with tempfile.TemporaryDirectory() as folder, patch.object(serverctl, "_controller", controller), \
                patch("adminui.jobs.sifac_runtime_data.refresh"), patch("adminui.jobs.sys.stderr"):
            manager = JobManager(folder)
            for work, line in ((lambda job: "", "restarted the elichika server"),
                               (fail, "tool failed or was cancelled; server kept stopped")):
                for language in ("ko", "ja", "en"):
                    job = manager.create("x", language)
                    manager.run_async(job, work).join(20)
                    log = "\n".join(event.get("line", "") for event in job._events)
                    self.assertIn("  " + i18n.tr(line, language), log)
                    self.assertEqual(line in log, language == "en", log)


class ChartFileTests(unittest.TestCase):
    def test_the_chart_file_can_be_added_from_the_page(self):
        self.assertEqual(addon_files.TOOL_KEYS["install_sifac_charts"], addon_files.TOOL_KEYS["install_sifac"])
        for language in LANGUAGES:
            addon = field(tools(language)["install_sifac_charts"], "addon")
            self.assertEqual((addon["file_add"]["extensions"], addon["file_add"]["max_files"]), (["zip"], 1))
            self.assertLessEqual(addon["file_add"]["max_bytes"], addon_files.MAX_UPLOAD)
            # The help names the button as the page shows it, and the folder for those who copy the file by hand.
            self.assertIn(i18n.tr("Add files", language), addon["help"])
            self.assertIn("sukusta/sifac", addon["help"])
            self.assertIn("sifac-charts.zip", addon["empty"])

    def test_the_description_says_that_the_chart_file_is_the_users_own(self):
        description = registry.get_tool("install_sifac_charts")["description"]
        self.assertIn("The charts are not downloaded", description)
        self.assertIn("sifac-charts.zip", description)
        for language in LANGUAGES:
            text = tools(language)["install_sifac_charts"]["description"]
            self.assertNotIn("docs/", text)  # A person with the app has no docs folder.
            self.assertIn("sifac-charts.zip", text)
        self.assertIn("자동으로 받아지지 않습니다", tools("ko")["install_sifac_charts"]["description"])


class NextStepTests(unittest.TestCase):
    def test_the_installer_names_the_tools_that_come_next_by_their_labels(self):
        for language in LANGUAGES:
            listed = tools(language)
            for text in (listed["install_sifac"]["description"],
                         sifac._finished("The SIFAC songs and stages are installed.", SERVER, language, sifac.NEXT_INSTALLED)):
                self.assertIn(f'"{listed["sifac_stage"]["label"]}"' if language != "ja" else f'「{listed["sifac_stage"]["label"]}」', text)
                self.assertIn(listed["install_sifac_charts"]["label"], text)

    def test_a_removal_says_where_to_install_again(self):
        for language in LANGUAGES:
            listed = tools(language)
            self.assertIn(listed["install_sifac"]["label"], i18n.tr(sifac.NEXT_REMOVED, language))
            self.assertIn(listed["install_sifac_charts"]["label"], i18n.tr(sifac.NEXT_CHARTS_REMOVED, language))
        plain = sifac._finished("The stage is set.", SERVER, "en")
        self.assertEqual(plain, "The stage is set. Start the server, then connect the game.")

    def test_the_missing_kit_names_the_buttons_of_the_page(self):
        self.assertIn("sifac-kit.zip", sifac.KIT_MISSING)
        for language in LANGUAGES:
            text = i18n.tr(sifac.KIT_MISSING, language)
            self.assertIn(i18n.tr("Add files", language), text)
            self.assertIn(i18n.tr("Try again", language), text)


class WordingTests(unittest.TestCase):
    def test_the_counts_of_all_songs_and_stages_are_words(self):
        bank = SimpleNamespace(songs=["0001", "0002"], stages=["st001", "st002", "st003"])
        self.assertEqual(sifac._counts(bank, "en"), "2 songs · 3 stages")
        self.assertEqual(sifac._counts(bank, "ko"), "곡 2개 · 무대 3개")
        self.assertEqual(sifac._counts(bank, "ja"), "2曲・ステージ3個")

    def test_the_region_has_a_hint_in_the_three_tools(self):
        for name in ("install_sifac", "sifac_stage", "remove_sifac"):
            self.assertIn("installed separately", field(tools("en")[name], "region")["help"])
            self.assertIn("따로 설치됩니다", field(tools("ko")[name], "region")["help"])
            self.assertIn("別々にインストール", field(tools("ja")[name], "region")["help"])

    def test_the_lines_of_stopping_the_server_are_in_the_language_of_the_job(self):
        def lines(language):
            job, seen = SimpleNamespace(lang=language, log=lambda text: seen.append(text)), []
            with patch.object(sifac, "installation_server", lambda log, **_: log) as _:
                log = sifac._stopped_server(job)
            for text in ("  sent stop signal to any running elichika server", "  stopped the elichika server",
                         "  no running elichika server found (nothing to stop)", "  stopped 2 elichika server process(es)", ""):
                log(text)
            return seen
        self.assertEqual(lines("ko"), ["  실행 중인 서버에 중지 신호를 보냈습니다", "  서버를 중지했습니다",
                                       "  실행 중인 서버가 없습니다 (중지할 것 없음)", "  stopped 2 elichika server process(es)", ""])
        self.assertEqual(lines("ja")[1], "  サーバーを停止しました")
        self.assertEqual(lines(None)[0], "  sent stop signal to any running elichika server")

    def test_every_new_text_has_korean_and_japanese_and_keeps_its_placeholders(self):
        self.assertGreater(len(i18n._UI_SIFAC_STRINGS), 20)
        for source, (korean, japanese) in i18n._UI_SIFAC_STRINGS.items():
            for language, text in (("ko", korean), ("ja", japanese)):
                self.assertTrue(text.strip() and text != source, source)
                self.assertEqual(i18n.tr(source, language), text, source)
                for mark in ("{folder}", "{songs}", "{stages}", "sifac-charts.zip", "sifac-kit.zip", "↻"):
                    self.assertEqual(mark in source, mark in text, (source, mark))


class BrowserTests(unittest.TestCase):
    def test_the_tools_on_a_korean_phone(self):
        """tests/ui_review_sifac_browser.js: the chart file is added from the page and installed, in real Chromium."""
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        env = dict(os.environ, PYTHON=sys.executable)
        npm = shutil.which("npm")
        if "NODE_PATH" not in env and npm:
            env["NODE_PATH"] = subprocess.run([npm, "root", "-g"], capture_output=True, text=True).stdout.strip()
        if subprocess.run([node, "-e", "require.resolve('playwright')"], env=env, cwd=REPO, capture_output=True).returncode:
            self.skipTest("playwright is not installed")
        done = subprocess.run([node, str(REPO / "tests/ui_review_sifac_browser.js")], env=env, cwd=REPO, capture_output=True,
                              text=True, timeout=120)
        if done.returncode and "Executable doesn't exist" in done.stdout + done.stderr:
            self.skipTest("Chromium is not installed")
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-3000:])
        report = json.loads(done.stdout[done.stdout.index("{"):])
        self.assertEqual((report["status"], len(report["cases"]), report["errors"]), ("PASS", 6, []))


if __name__ == "__main__":
    unittest.main()
