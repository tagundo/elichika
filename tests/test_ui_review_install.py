"""Interface review of the install tools: a wrong file gives one translated sentence that names the file the
user picked, says what to do and says whether the server was stopped. No game data is needed."""
import os
import re
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from adminui import i18n, serverctl
from adminui.tools import assets_extract, installers, registry

HANGUL = re.compile(r"[\uac00-\ud7a3]")
KANA = re.compile(r"[\u3040-\u30ff]")
HEX32 = re.compile(r"[0-9a-f]{32}")
UPLOAD = "0123456789abcdef" * 2  # what Add files puts on a second upload of the same name


class Controller:
    """The server control of the apps: it records what the installer asks of it."""

    def __init__(self):
        self.running, self.events = True, []

    def is_running(self):
        return self.running

    def stop(self):
        self.events.append("stop")
        self.running = False
        return True

    def was_running_before_stop(self):
        return True

    def start(self):
        self.events.append("start")
        self.running = True
        return True

    def finish(self):
        self.events.append("finish")


class Job:
    def __init__(self, lang="ko"):
        self.lang, self.logs, self.cancel_event = lang, [], threading.Event()

    def log(self, line):
        self.logs.append(line)

    def progress(self, done, total):
        pass

    def should_stop(self):
        return self.cancel_event.is_set()


class WrongFileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ui-review-install-")
        self.addCleanup(temporary.cleanup)
        self.library = Path(temporary.name).resolve() / "library"
        self.addons = self.library / "addons"
        self.addons.mkdir(parents=True)
        previous_folder = os.getcwd()  # the installers also look in assets/package/... under the current folder
        os.chdir(temporary.name); self.addCleanup(os.chdir, previous_folder)
        environment = patch.dict(os.environ, {"SUKUSTA_DIR": str(self.library)})
        environment.start(); self.addCleanup(environment.stop)
        os.environ.pop("SIFAS_LANG", None)
        self.controller = Controller()
        previous = serverctl._controller
        serverctl.register_controller(self.controller)
        self.addCleanup(serverctl.register_controller, previous)
        self.text = f"text-{UPLOAD}.zip"
        (self.addons / self.text).write_text("a text file that was renamed to .zip", encoding="utf-8")

    def test_each_installer_lists_only_its_own_kind_of_file(self):
        with zipfile.ZipFile(self.addons / "a.zip", "w"):
            pass
        (self.addons / "b.sql").write_text("SELECT 1;", encoding="utf-8")
        zips = [option["value"] for option in installers.options_for("costume")({})]
        self.assertEqual(zips, ["a.zip", self.text])  # the stored name stays, so that two uploads can be told apart
        self.assertEqual(zips, [option["value"] for option in installers.options_for("live")({})])
        self.assertEqual([option["value"] for option in installers.options_for("db")({})], ["b.sql"])

    def test_a_file_that_is_no_zip_is_refused_before_the_server_is_stopped(self):
        for run, lang, script, kept in ((installers.run_live, "ko", HANGUL, "서버는 중지하지 않았습니다."),
                                        (installers.run_card, "ja", KANA, "サーバーは停止していません。"),
                                        (installers.run_tower, "en", re.compile("cannot be opened"), "The server was not stopped.")):
            job = Job(lang)
            with self.subTest(run=run.__name__, lang=lang), self.assertRaises(ValueError) as refused:
                run(job, {"addon": self.text, "backup": False})
            message = str(refused.exception)
            self.assertTrue(message.startswith("text.zip: "), message)  # the name the user picked
            self.assertRegex(message, script)
            self.assertNotRegex(message, HEX32)
            self.assertTrue(message.endswith(kept), message)
            self.assertEqual(self.controller.events, [])
            self.assertTrue(self.controller.running)

    def test_a_failure_after_the_stop_says_that_the_server_is_stopped_and_how_to_start_it(self):
        def failed(*args, **kwargs):
            raise RuntimeError("bad archive")

        for lang, words in (("ko", "지금 서버가 꺼져 있습니다. ‘서버 시작’으로 다시 켜 주세요."),
                            ("ja", "サーバーは停止しています。「サーバー開始」でもう一度起動してください。"),
                            ("en", "The server is stopped now. Start it again with “Start server”.")):
            self.controller.running, self.controller.events = True, []
            job = Job(lang)
            with self.subTest(lang=lang), patch.object(installers, "_locate", return_value="/fake/file.zip"), \
                    patch.object(installers, "ensure_repo_on_path"), \
                    patch.object(installers, "_install_one", side_effect=failed), \
                    self.assertRaises(RuntimeError) as error:
                installers.run_costume(job, {"addon": ["one.zip"]})
            self.assertEqual(str(error.exception), installers.joined("bad archive", words))
            self.assertEqual(self.controller.events, ["stop", "finish"])
            self.assertTrue(any("kept stopped" in line for line in job.logs))
        self.assertEqual(installers.joined("一つ目です。", "", "二つ目です。"), "一つ目です。二つ目です。")
        self.assertEqual(installers.joined("First.", "Second."), "First. Second.")

    def test_a_failure_with_the_stop_turned_off_says_that_the_server_was_left_alone(self):
        serverctl.register_controller(None)
        with patch.object(installers, "_locate", return_value="/fake/file.zip"), \
                patch.object(installers, "ensure_repo_on_path"), \
                patch.object(installers, "_install_one", side_effect=RuntimeError("bad archive")), \
                self.assertRaisesRegex(RuntimeError, "^bad archive 서버는 중지하지 않았습니다.$"):
            installers.run_costume(Job("ko"), {"addon": ["one.zip"], "stop_server": False})

    def test_nothing_is_claimed_about_the_server_for_an_error_after_the_installation(self):
        with patch.object(installers, "_locate", return_value="/fake/file.zip"), \
                patch.object(installers, "ensure_repo_on_path"), \
                patch.object(installers, "_complete_costumes", return_value=True), \
                patch.object(installers, "_install_one", return_value=True), \
                patch.object(installers, "_costume_notes", side_effect=ValueError("late")), \
                self.assertRaisesRegex(ValueError, "^late$"):
            installers.run_costume(Job("ko"), {"addon": ["one.zip"]})
        self.assertEqual(self.controller.events, ["stop", "finish"])

    def test_a_server_that_does_not_stop_is_reported_once_and_translated(self):
        with patch.object(installers, "_locate", return_value="/fake/file.zip"), \
                patch.object(installers, "ensure_repo_on_path"), \
                patch.object(self.controller, "stop", return_value=False), \
                self.assertRaises(RuntimeError) as error:
            installers.run_costume(Job("ko"), {"addon": ["one.zip"]})
        message = str(error.exception)
        self.assertRegex(message, HANGUL)
        self.assertNotIn("지금 서버가 꺼져 있습니다", message)  # it did not stop

    def test_nothing_chosen_and_a_file_that_is_gone_say_what_to_do(self):
        with self.assertRaises(ValueError) as nothing:
            installers.run_live(Job("ko"), {"addon": ""})
        self.assertIn("‘파일 추가’", str(nothing.exception))
        with self.assertRaises(FileNotFoundError) as gone:
            installers.run_live(Job("ko"), {"addon": f"gone-{UPLOAD}.zip"})
        message = str(gone.exception)
        self.assertTrue(message.startswith("gone.zip "), message)
        self.assertIn("‘파일 추가’", message)
        self.assertTrue(message.endswith("서버는 중지하지 않았습니다."), message)
        self.assertEqual(self.controller.events, [])

    def test_an_installer_that_exits_with_an_error_names_the_picked_file_in_the_language_of_the_page(self):
        for lang, script in (("ko", HANGUL), ("ja", KANA), ("en", re.compile("installer failed"))):
            with self.subTest(lang=lang), patch.object(installers, "_locate", return_value="/fake/file.zip"), \
                    patch.object(installers, "_dirs", return_value=[]), \
                    patch.object(installers, "_reload", side_effect=SystemExit(1)), \
                    self.assertRaises(RuntimeError) as error:
                installers._install_one(Job(lang), "card", installers.INSTALLERS["card"], self.text, False)
            message = str(error.exception)
            self.assertRegex(message, script)
            self.assertIn("text.zip", message)
            self.assertNotRegex(message, HEX32)

    def test_the_log_of_a_legacy_script_has_the_picked_name_and_no_note_to_developers(self):
        def script(module):
            print("This script sucks.")
            print("If you could make it suck less, that would be awesome.")
            print("Specifically: outdated code, method creating dlp is copy paste not custom beatmap")
            print("You chose: assets/data/" + self.text)
            raise SystemExit(0)

        job = Job("ko")
        with patch.object(installers, "_locate", return_value="/fake/file.zip"), patch.object(installers, "_dirs", return_value=[]), \
                patch.object(installers, "_reload", side_effect=script):
            self.assertTrue(installers._install_one(job, "tower", installers.INSTALLERS["tower"], self.text, False))
        log = "\n".join(job.logs)
        self.assertIn("You chose: assets/data/text.zip", log)
        self.assertIn("[tower] installing text.zip", log)
        self.assertNotIn("sucks", log)
        self.assertNotIn("Specifically", log)
        self.assertNotRegex(log, HEX32)

    def test_a_song_zip_that_cannot_be_read_is_explained_in_the_language_of_the_page(self):
        with self.assertRaises(ValueError) as error:
            installers._install_one(Job("ko"), "live", installers.INSTALLERS["live"], self.text, False)
        self.assertTrue(str(error.exception).startswith("text.zip: "), str(error.exception))
        self.assertRegex(str(error.exception), HANGUL)
        self.assertEqual(i18n.tr("Choose a readable Live Addon ZIP.", "en"), "Choose a readable Live Addon ZIP.")


class ServerOfTheIosAppTests(unittest.TestCase):
    """The iOS app stops its server for every job and leaves it stopped after one that failed."""

    def test_a_wrong_file_does_not_say_that_the_server_was_not_stopped(self):
        sys.path.insert(0, str(ROOT / "ios/python"))
        self.addCleanup(sys.path.remove, str(ROOT / "ios/python"))
        from adminui.jobs import JobManager
        from elichika_ios.controller import GoController

        class Native:
            generation, phase = 1, "running"

            def go_status(self):
                return {"phase": self.phase, "ready": self.phase == "running", "generation": self.generation}

            def go_stop(self):
                self.generation, self.phase = self.generation + 1, "stopped"
                return self.go_status()

            def go_start(self, options):
                self.generation, self.phase = self.generation + 1, "running"
                return self.go_status()
        with tempfile.TemporaryDirectory() as folder, patch("adminui.jobs.sifac_runtime_data.refresh"), \
                patch("adminui.jobs.sys.stderr"):
            wrong = Path(folder) / "wrong.zip"
            wrong.write_text("not a ZIP")
            for tool in ("install_costume", "install_live", "install_mv_song_pack"):
                for language in ("ko", "ja", "en"):
                    native = Native()
                    with patch.object(serverctl, "_controller", GoController(native, {})), \
                            patch.object(installers, "_locate", return_value=str(wrong)), \
                            patch("adminui.tools.mv_timeline._locate", return_value=str(wrong), create=True):
                        manager = JobManager(folder)
                        job = manager.create(tool, language)
                        params = {"addon": ["wrong.zip"], "lang": language, "auto_thumbnail": False}
                        manager.run_async(job, lambda job: registry.get_tool(tool)["run"](job, params)).join(20)
                    summary = job._events[-1]["summary"]
                    self.assertEqual((job.status, native.phase), ("error", "stopped"))
                    self.assertIn(i18n.tr(installers.SERVER_STOPPED, language), summary)
                    self.assertNotIn(i18n.tr(installers.SERVER_NOT_STOPPED, language), summary)


class TextTests(unittest.TestCase):
    def test_the_sentences_of_a_wrong_mv_file_are_translated(self):
        import mv_song_pack
        source = Path(mv_song_pack.__file__).read_text(encoding="utf-8")
        for sentence in ("The MV ZIP directory is invalid.", "The MV ZIP is damaged or uses an unsupported compression method.",
                         "The MV archive is missing manifest.json.", "The MV archive contains invalid JSON."):
            with self.subTest(sentence=sentence):
                self.assertTrue(sentence in source or sentence.replace("manifest.json", "{name}") in source, "the sentence changed")
                self.assertRegex(i18n.tr(sentence, "ko"), HANGUL)
                self.assertRegex(i18n.tr(sentence, "ja"), KANA)

    def test_mv_install_passes_a_pack_error_through_the_translation(self):
        import mv_song_pack
        from adminui.tools import mv_timeline

        @mv_timeline._translated
        def refused(job, params):
            raise mv_song_pack.PackError("The MV archive is missing manifest.json.")

        with self.assertRaises(ValueError) as error:
            refused(Job("ko"), {"lang": "ko"})
        self.assertRegex(str(error.exception), HANGUL)

    def test_a_refused_mv_says_that_the_server_was_left_alone_and_a_failed_one_that_it_is_stopped(self):
        from adminui.tools import mv_timeline
        temporary = tempfile.TemporaryDirectory(prefix="ui-review-mv-")
        self.addCleanup(temporary.cleanup)
        wrong = Path(temporary.name) / "text.sifasmv"
        wrong.write_text("a text file", encoding="utf-8")
        previous = serverctl._controller
        controller = Controller()
        serverctl.register_controller(controller)
        self.addCleanup(serverctl.register_controller, previous)
        with patch.object(mv_timeline, "_locate", return_value=str(wrong)), self.assertRaises(ValueError) as refused:
            mv_timeline.run_install_song(Job("ko"), {"addon": "text.sifasmv", "lang": "ko"})
        self.assertRegex(str(refused.exception), HANGUL)
        self.assertTrue(str(refused.exception).endswith("서버는 중지하지 않았습니다."), str(refused.exception))
        self.assertEqual(controller.events, [])

        package = mv_timeline._song_pack_module()
        described = {"name": "Song", "region": "gl", "liveId": 1}
        with patch.object(mv_timeline, "_locate", return_value=str(wrong)), patch.object(package, "describe", return_value=described), \
                patch.object(package, "install_package", side_effect=package.PackError("The MV archive contains invalid JSON.")), \
                self.assertRaises(ValueError) as failed:
            mv_timeline.run_install_song(Job("ja"), {"addon": "text.sifasmv", "lang": "ja"})
        self.assertRegex(str(failed.exception), KANA)
        self.assertTrue(str(failed.exception).endswith("「サーバー開始」でもう一度起動してください。"), str(failed.exception))
        self.assertEqual(controller.events, ["stop", "finish"])

    def test_every_new_text_has_korean_and_japanese_with_the_same_placeholders(self):
        self.assertGreater(len(i18n._UI_INSTALL_STRINGS), 20)
        for source, (korean, japanese) in i18n._UI_INSTALL_STRINGS.items():
            with self.subTest(source=source[:50]):
                fields = sorted(re.findall(r"\{\w+\}", source))
                self.assertEqual(sorted(re.findall(r"\{\w+\}", korean)), fields)
                self.assertEqual(sorted(re.findall(r"\{\w+\}", japanese)), fields)
                self.assertRegex(korean, HANGUL)
                self.assertRegex(japanese, r"[\u3040-\u30ff\u4e00-\u9fff]")
                self.assertEqual(i18n.tr(source, "ko"), korean)  # no older entry with the same English hides it
                self.assertEqual(i18n.tr(source, "ja"), japanese)

    def test_the_messages_of_the_installers_are_all_translated(self):
        for words in (installers.SERVER_STOPPED, installers.SERVER_NOT_STOPPED, installers.CHOOSE_FIRST, installers.NOT_FOUND,
                      installers.NOT_ALL_FOUND, installers.INSTALLER_FAILED, installers.CANCELLED_AFTER,
                      assets_extract.NO_MATCH, assets_extract.PICK_FIRST, assets_extract.EXTRACTED, assets_extract.EXTRACTED_SOME,
                      assets_extract.EXTRACTED_NONE, assets_extract.NOTHING_CDN_ON, assets_extract.NOTHING_CDN_OFF):
            with self.subTest(words=words[:40]):
                self.assertRegex(i18n.tr(words, "ko"), HANGUL)
                self.assertNotEqual(i18n.tr(words, "ja"), words)
        self.assertIn("installer failed", installers.INSTALLER_FAILED)

    def test_the_forms_name_the_add_files_button_and_no_key_a_phone_lacks(self):
        button = {"ko": "‘" + i18n.tr("Add files", "ko") + "’", "ja": "「" + i18n.tr("Add files", "ja") + "」", "en": "“Add files”"}
        for lang in ("ko", "ja", "en"):
            tools = {tool["id"]: tool for tool in registry.public_tools(lang)}
            for name in ("install_costume", "install_live", "install_card", "install_tower", "install_db", "install_mv_timeline_pack"):
                tool = tools[name]
                files = next(field for field in tool["fields"] if field["name"] == "addon")
                with self.subTest(lang=lang, tool=name):
                    self.assertIn(button[lang], tool["description"])
                    self.assertIn(button[lang], files["help"])
                    self.assertNotIn("{folder}", files["help"])
                    self.assertNotIn("…/addons", files["help"])
                    if lang != "en":
                        self.assertNotEqual(tool["description"], registry.get_tool(name)["description"])
                    if files.get("multi"):
                        self.assertNotIn("drag", files["help"])
                        self.assertNotIn("드래그", files["help"])
                    else:
                        self.assertNotIn("Ctrl", files["help"])
            picker = next(field for field in tools["extract_assets"]["fields"] if field["name"] == "costume")
            self.assertNotIn("드래그", picker["help"])
            self.assertNotIn("(or drag)", picker["help"])

    def test_the_region_of_an_mv_timeline_pack_is_named_as_in_the_other_tools(self):
        tools = {tool["id"]: tool for tool in registry.public_tools("ko")}
        region = next(field for field in tools["install_mv_timeline_pack"]["fields"] if field["name"] == "region")
        self.assertEqual([option["value"] for option in region["options"]], ["auto", "gl", "jp", "both"])
        self.assertEqual([option["label"] for option in region["options"]][1:], ["글로벌 (GL)", "일본 (JP)", "글로벌과 일본 모두"])

    def test_the_extract_tool_says_in_korean_what_to_pick(self):
        job = Job("ko")
        self.assertRegex(assets_extract._say(job, assets_extract.PICK_FIRST), HANGUL)
        self.assertEqual(assets_extract._say(Job(None), assets_extract.EXTRACTED, folder="extracted/a"),
                         "Extracted to extracted/a. Open it in the asset editing tools.")
        self.assertIn("extracted/a", assets_extract._say(job, assets_extract.EXTRACTED_SOME, done=1, total=2, folder="extracted/a"))


class AddFilesTests(unittest.TestCase):
    """What the page shows under the Add files button when the server refuses a file."""

    def setUp(self):
        import http.client
        import json
        from adminui.server import Handler, ThreadingHTTPServer
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)
        self.http, self.json = http.client, json
        os.environ.pop("SIFAS_LANG", None)

    def refuse(self, query):
        port = self.server.server_address[1]
        connection = self.http.HTTPConnection("127.0.0.1", port, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/api/addon-files/install_live/batch" + query,
                           body=self.json.dumps({"files": [{"name": "zero.zip", "size": 0}]}),
                           headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"})
        response = connection.getresponse()
        return response.status, self.json.loads(response.read().decode("utf-8"))["error"]

    def test_an_empty_file_is_refused_in_the_language_of_the_page(self):
        self.assertEqual(self.refuse(""), (413, "Each chosen file must be nonempty and no larger than 512 MiB."))
        status, korean = self.refuse("?lang=ko")
        self.assertEqual(status, 413)
        self.assertRegex(korean, HANGUL)
        self.assertRegex(self.refuse("?lang=ja")[1], KANA)

    def test_the_refusals_of_add_files_that_a_user_can_meet_are_translated(self):
        from adminui import addon_files
        source = Path(addon_files.__file__).read_text(encoding="utf-8")
        for sentence in ("The add-on upload timed out or disconnected; choose the file again.",
                         "There is not enough free space in the add-on drop folder.",
                         "The chosen file could not be saved in the add-on drop folder.",
                         "Choose between one and 128 files per Add files batch.",
                         "The selected files exceed the 8 GiB total limit per Add files batch.",
                         "The add-on upload exceeded five minutes; choose the file again."):
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, source)
                self.assertRegex(i18n.tr(sentence, "ko"), HANGUL)
                self.assertNotEqual(i18n.tr(sentence, "ja"), sentence)


@unittest.skipUnless((ROOT / "modtools" / "webtools").is_dir(), "the thumbnail plan needs modtools/")
class ThumbnailPlanTests(unittest.TestCase):
    """Costume install with the default options asks for this plan first."""

    def setUp(self):
        sys.path.insert(1, str(ROOT / "modtools"))
        temporary = tempfile.TemporaryDirectory(prefix="ui-review-plan-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.library = self.root / "library"
        (self.library / "addons").mkdir(parents=True)
        environment = patch.dict(os.environ, {"SUKUSTA_DIR": str(self.library)})
        environment.start(); self.addCleanup(environment.stop)
        jail = patch("webtools.filebrowser.is_within_allowed", lambda value: Path(value).resolve().is_relative_to(self.root))
        jail.start(); self.addCleanup(jail.stop)
        self.text = f"text-{UPLOAD}.zip"
        (self.library / "addons" / self.text).write_text("a text file that was renamed to .zip", encoding="utf-8")
        with zipfile.ZipFile(self.library / "addons" / "empty.zip", "w"):
            pass

    def plan(self, name, **more):
        from adminui.tools import costume_thumbnail
        with self.assertRaises(ValueError) as error:
            costume_thumbnail.plan({"addon": [name], "auto_thumbnail": True, "thumbnail_fit_full": False}, **more)
        return str(error.exception)

    def test_a_wrong_zip_is_explained_in_the_language_of_the_page(self):
        self.assertEqual(self.plan("empty.zip"), "empty.zip: No .txt in this ZIP sets costume_file.")  # as before, for other callers
        for lang, script in (("ko", HANGUL), ("ja", KANA)):
            for name, shown in ((self.text, "text.zip: "), ("empty.zip", "empty.zip: ")):
                message = self.plan(name, lang=lang, server_note=True)
                with self.subTest(lang=lang, name=name):
                    self.assertTrue(message.startswith(shown), message)
                    self.assertRegex(message, script)
                    self.assertNotRegex(message, HEX32)
                    self.assertNotIn("scene archive", message)
                    self.assertTrue(message.endswith(i18n.tr(installers.SERVER_NOT_STOPPED, lang)), message)


if __name__ == "__main__":
    unittest.main()
