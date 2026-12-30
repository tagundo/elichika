"""The admin tools for SIFAC songs and stages on the synthetic catalog of sifac_fixture."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from adminui import i18n
from adminui.jobs import Job, JobManager
from adminui.tools import installers, registry, sifac
import sifac_catalog
import sifac_install
import sifac_region
import sifac_units
from tests.sifac_fixture import JAPANESE_PACKS, FakeConverter, FakeKit, make_root

REPO = Path(__file__).resolve().parents[1]
TOOLS = ("install_sifac", "sifac_stage", "remove_sifac")


class ToolTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = make_root(Path(temporary.name).resolve() / "server")
        self.kit, self.drop = FakeKit(self.root.parent / "hosted"), self.root.parent / "drop"
        self.drop.mkdir()
        self.stops, self.restarted = 0, True

        @contextmanager
        def server(log, *, stop, restart):
            self.stops += 1
            yield SimpleNamespace(restarted=self.restarted, restart_pending=False)
        for target, name, value in ((sifac, "_root", lambda: self.root), (sifac, "_kit", lambda root: self.kit),
                                    (sifac, "_candidate_dirs", lambda key: [str(self.drop)]),
                                    (sifac, "installation_server", server), (sifac, "_require_server_stopped", lambda: None),
                                    (sifac, "_connections", lambda root: 2), (sifac, "_locate", self.locate),
                                    (sifac_units, "Converter", FakeConverter)):
            replaced = patch.object(target, name, value)
            replaced.start()
            self.addCleanup(replaced.stop)
        pinned = patch.dict(sifac_region.JAPANESE_PACKS, JAPANESE_PACKS)
        pinned.start()
        self.addCleanup(pinned.stop)

    def locate(self, key, name):
        path = self.drop / name
        return str(path) if path.is_file() else None

    def run_tool(self, tool, **params):
        self.job = Job("id", tool)
        return registry.get_tool(tool)["run"](self.job, {"lang": "ko", **params})

    def options(self, tool, **params):
        return {entry["value"]: entry["label"] for entry in registry.get_tool(tool)["options"]({"lang": "ko", **params})}

    def lines(self):
        return "\n".join(event["line"] for event in self.job._events if event["type"] == "log")

    def add(self, *codes):
        for code in codes:
            unit = self.kit.catalog.units[code]
            (self.drop / unit["file"]).write_bytes((self.kit.folder / unit["file"]).read_bytes())

    def test_a_song_is_installed_moved_to_another_stage_and_removed(self):
        choices = self.options("install_sifac")
        self.assertEqual(list(choices), ["all", "0001", "0101", "st001", "st002", "st101"])
        self.assertEqual(choices["0001"], "0001 · First · μ's · st001 · 스테이지 오브 라이브")
        self.assertEqual(self.options("install_sifac", units="0001"), {})
        self.add("0001", "st001", "st002")
        self.assertEqual(list(self.options("install_sifac", units="0001,st001")), ["song_0001.zip", "stage_st001.bin"])
        self.assertEqual(self.options("sifac_stage"), {})
        summary = self.run_tool("install_sifac", units=["0001", "st002"], download=False, android=False)
        self.assertEqual(summary, "SIFAC 곡·무대를 설치했습니다. 게임 타이틀 화면에서 다시 접속하세요. 이제 \"SIFAC 무대 선택\"에서 무대를 바꾸고, \"SIFAC 변환 채보 설치\"에서 아케이드 채보를 넣을 수 있습니다.")
        self.assertIn("iOS용으로 변환 · st002 · 학원 체육관", self.lines())
        progress = [event for event in self.job._events if event["type"] == "progress"]
        self.assertEqual(progress[-1]["done"], progress[-1]["total"])
        self.assertIn("설치됨", self.options("install_sifac")["0001"])

        self.assertEqual(self.options("sifac_stage"), {"0001": "0001 · First"})
        self.assertEqual(self.options("sifac_stage", song="0001"), {
            "st001": "st001 · 스테이지 오브 라이브 · 이 곡의 원래 무대 · 강당 · 야외 · 특별", "st002": "st002 · 학원 체육관"})
        self.assertIn("무대를 적용했습니다.", self.run_tool("sifac_stage", song="0001", slot="hall", stage="st002"))
        self.assertEqual(self.options("sifac_stage", song="0001")["st002"], "st002 · 학원 체육관 · 강당")

        self.restarted = False
        with patch.object(sifac.serverctl, "_controller", SimpleNamespace(restart_is_pending=lambda: True)):
            self.assertIn("이미 이 무대를 쓰고 있습니다. 게임 타이틀", self.run_tool("sifac_stage", song="0001", slot="hall", stage="st002"))
        self.assertEqual(self.run_tool("remove_sifac", units=["st001"]),
                         "삭제한 것이 없습니다. 서버를 시작한 뒤 게임에 접속하세요. 설치된 곡이 쓰고 있어 남김: st001")
        self.assertIn("설치된 곡이 쓰고 있어 남김: st001", self.lines())
        self.run_tool("remove_sifac", units=["all"])
        self.assertEqual(self.options("remove_sifac"), {})
        self.assertIsNone(sifac_install.state(self.root))

    def test_three_assignments_share_one_stop_and_are_region_specific(self):
        self.add("0001", "st001", "st002")
        for region in ("gl", "jp"):
            self.run_tool("install_sifac", region=region, units=["0001", "st002"], download=False, android=False)

        def read(region):
            stages = sifac.stage_options({"song": "0001", "region": region})
            return {slot: item["value"] for item in stages for slot in item["slots"]}

        initial = dict.fromkeys(("hall", "outdoor", "special"), "st001")
        self.assertEqual(read("jp"), initial)
        changed = dict(initial, hall="st002", special="st002")
        args = dict(region="jp", song="0001", assignments=changed, previous_slots=initial)
        count = self.stops
        self.run_tool("sifac_stage", **args)
        self.assertEqual(read("jp"), changed)
        self.assertEqual(read("gl"), initial)
        self.assertEqual(self.stops, count + 1)
        with self.assertRaisesRegex(ValueError, "무대 배정"):
            self.run_tool("sifac_stage", **dict(args, assignments=initial))
        for bad in ({"previous_slots": None}, {"assignments": []}, {"assignments": {"hall": "st001"}},
                    {"assignments": dict(initial, special="st101")}):
            with self.assertRaises(ValueError):
                self.run_tool("sifac_stage", **dict(args, **bad))
        self.assertEqual(self.stops, count + 1)
        self.assertEqual(read("jp"), changed)

    def test_the_japanese_game_is_installed_on_its_own(self):
        self.add("0001", "st001", "st002")
        done = "SIFAC 곡·무대를 설치했습니다. 게임 타이틀 화면에서 다시 접속하세요. 이제 \"SIFAC 무대 선택\"에서 무대를 바꾸고, \"SIFAC 변환 채보 설치\"에서 아케이드 채보를 넣을 수 있습니다."
        self.assertEqual(self.run_tool("install_sifac", region="jp", units=["0001", "st002"], download=False), done)
        self.assertNotIn("설치됨", self.options("install_sifac")["0001"])
        self.assertIn("설치됨", self.options("install_sifac", region="jp")["0001"])
        self.assertEqual((self.options("sifac_stage"), self.options("remove_sifac")), ({}, {}))
        self.run_tool("sifac_stage", region="jp", song="0001", slot="hall", stage="st002")
        self.assertEqual(self.options("sifac_stage", region="jp", song="0001")["st002"], "st002 · 학원 체육관 · 강당")
        # The Global game uses the files that are here; nothing is converted again.
        self.assertEqual(self.run_tool("install_sifac", units=["0001"], download=False), done)
        self.assertNotIn("iOS용으로 변환", self.lines())
        self.run_tool("remove_sifac", region="jp", units=["all"])
        self.assertIsNone(sifac_install.state(self.root, "jp"))
        self.assertEqual(sifac_install.state(self.root)["slots"], {"0001": {1: "st001", 2: "st001", 3: "st001"}})
        with self.assertRaisesRegex(ValueError, "GL 또는 JP"):
            self.run_tool("install_sifac", region="xx", units=["0001"])

    def test_the_lists_load_with_the_region_and_it_follows_the_language(self):
        for language, region in (("en", "gl"), ("ko", "gl"), ("ja", "jp")):
            tools = {tool["id"]: tool for tool in registry.public_tools(language)}
            self.assertEqual([tools[name]["fields"][0]["default"] for name in TOOLS], [region] * 3)
        for tool in map(registry.get_tool, TOOLS):
            first = next(field for field in tool["fields"] if field["type"] == "dynamic_select")
            self.assertEqual(first["depends_on"], "region")  # app.js loads such a list at once

    def test_an_app_with_the_japanese_game_starts_with_its_region(self):
        """Every tool that asks for a region, in every language; without the app's word nothing changes ("auto" asks the song)."""
        def regions(language):
            return {tool["id"]: field["default"] for tool in registry.public_tools(language) for field in tool["fields"] if field["name"] == "region"}
        self.assertIsNone(registry.own_region())
        self.assertEqual(set(regions("ko").values()), {"gl", "auto"})
        with patch.dict(registry.os.environ, ELICHIKA_GAME_REGION="jp"):
            for language in ("en", "ko", "ja"):
                self.assertEqual(set(regions(language).values()), {"jp"})
        self.assertGreater(len(regions("ko")), 4)
        self.assertEqual(set(regions("ko").values()), {"gl", "auto"})

    def test_the_job_manager_runs_it_under_the_database_guard(self):
        self.add("0001", "st001")
        manager = JobManager(self.root)
        job = manager.create("install_sifac", "ko")
        manager.run_async(job, lambda job: sifac.run_install(job, {"units": ["0001"], "download": False, "lang": "ko"})).join()
        self.assertEqual(job.status, "done", job._events[-1])
        self.assertEqual(list(sifac_install.state(self.root)["bank"].units), ["0001", "st001"])

    def test_a_repair_with_nothing_to_do_leaves_the_server_running(self):
        self.add("0001", "st001")
        self.run_tool("install_sifac", units=["0001"], download=False)
        self.assertEqual(self.stops, 1)
        self.assertEqual(self.run_tool("install_sifac", units=["installed"], download=False), "이미 모두 설치되어 있습니다.")
        self.assertEqual(self.stops, 1)

    def test_update_or_repair_runs_the_first_two_rows_of_the_install_list(self):
        with self.assertRaisesRegex(ValueError, "아직 설치한 SIFAC 곡이 없습니다."):
            self.run_tool("repair_sifac")  # nothing is registered for an installation that is not there
        self.assertEqual((self.stops, sifac_install.state(self.root)), (0, None))
        with patch.object(sifac, "run_install", return_value="done") as install:
            self.assertEqual(self.run_tool("repair_sifac", what="all"), "done")
            # A first installation gets what the install form sends by itself.
            self.assertEqual(install.call_args.args, (self.job, {
                "lang": "ko", "region": None, "units": ["all"], "download": None, "android": sys.platform != "ios"}))
        self.add("0001", "st001")
        self.run_tool("install_sifac", units=["0001"], download=False, android=False)
        with patch.object(sifac, "run_install", return_value="done") as install:
            for what, units in (({}, ["installed"]), ({"what": "installed"}, ["installed"]), ({"what": "all"}, ["all"])):
                self.assertEqual(self.run_tool("repair_sifac", region="gl", download=False, **what), "done")
                # The installation keeps its own choice about the files for Android.
                self.assertEqual(install.call_args.args, (self.job, {
                    "lang": "ko", "region": "gl", "units": units, "download": False, "android": False}))
            for what in ("0001", ["installed"], "x"):
                with self.assertRaisesRegex(ValueError, "곡이나 무대를 고르세요."):
                    self.run_tool("repair_sifac", what=what)
            with self.assertRaisesRegex(ValueError, "GL 또는 JP"):
                self.run_tool("repair_sifac", region="xx")
            with self.assertRaisesRegex(ValueError, "아직 설치한 SIFAC 곡이 없습니다."):
                self.run_tool("repair_sifac", region="jp")
            self.assertEqual(install.call_count, 3)
        self.assertEqual(self.run_tool("repair_sifac", download=False), "이미 모두 설치되어 있습니다.")
        self.assertEqual((self.stops, sifac_install.state(self.root)["android"]), (1, False))
        self.add("0101", "st002", "st101")
        self.assertTrue(self.run_tool("repair_sifac", what="all", download=False).startswith(
                "SIFAC 곡·무대를 설치했습니다. 게임 타이틀 화면에서 다시 접속하세요."))
        state = sifac_install.state(self.root)
        self.assertEqual((sorted(state["bank"].units), state["android"]), (sorted(self.kit.catalog.units), False))

    def test_a_restore_says_when_songs_of_the_backup_have_lost_their_files(self):
        """A backup holds databases only: a song that was removed after it is listed again without its files."""
        def restored(_folder):
            """The databases of the backup are back, the files are as the removal left them."""
            for name, data in saved.items():
                (self.root / name).write_bytes(data)
            return {"restored": ["masterdata.db"], "skipped": [], "failed": [], "pre_backup_path": "x_pre_restore"}

        def restore():
            module = SimpleNamespace(list_backup_folders=lambda: ["/backup"], restore_from_backup=restored)
            with patch("adminui.tools.restore._module", return_value=module), patch("adminui.tools.restore.stop_server"), \
                    patch("payload_db_upgrade.request_rebase"), patch("os.getcwd", return_value=str(self.root)):
                return registry.get_tool("restore")["run"](Job("id", "restore", "ko"), {"backup": "/backup"})
        self.add("0001", "st001")
        cache = self.root.parent / "packs"  # what the apps and Termux have, unlike a PC
        cache.mkdir()
        (self.root / "config.json").write_text(json.dumps({"cdn_cache_dir": str(cache)}))
        for android in (True, False):
            self.run_tool("install_sifac", units=["0001"], download=False, android=android)
            saved = {path.relative_to(self.root): path.read_bytes() for path in (self.root / "assets/db").rglob("*.db")}
            self.assertNotIn("SIFAC", restore())
            moved = [pack.rename(cache / pack.name) for pack in (self.root / "static").glob("mvstudio_*")]
            self.assertTrue(moved, "the packs that the server moved when a game asked for them")
            self.assertNotIn("SIFAC", restore())
            self.run_tool("remove_sifac", units=["all"])
            self.assertIn("\"SIFAC 곡·무대 업데이트·복구\"", restore())
            self.run_tool("repair_sifac", download=False)
            self.assertNotIn("SIFAC", restore())
            self.run_tool("remove_sifac", units=["all"])

    def test_a_stop_and_missing_files_leave_the_server_running(self):
        with self.assertRaises(ValueError) as refused:
            self.run_tool("install_sifac", units=["0001"], download=False)
        self.assertEqual(str(refused.exception), i18n.tr(sifac_units.NO_FILE, "ko") + "\nsong_0001.zip, stage_st001.bin")
        self.add("0001", "st001")
        job = Job("id", "install_sifac")
        job.cancel_event.set()
        self.assertEqual(sifac.run_install(job, {"units": ["0001"], "lang": "en"}), sifac.CANCELLED)
        self.assertEqual(self.stops, 0)

    def test_a_cancel_that_comes_too_late_does_not_call_a_finished_job_cancelled(self):
        """The songs are installed or removed all the same, and the server that is to start again does so."""
        manager, finished = JobManager(self.root), []
        controller = SimpleNamespace(begin_job=lambda: True, restart_is_pending=lambda: True,
                                     finish_job=lambda successful: finished.append(successful) or successful)

        def late(function):
            def run(*args, **options):
                self.assertTrue(manager.cancel(self.job.id))
                return function(*args, **options)
            return run
        self.add("0001", "st001")
        for name in ("install", "remove"):
            replaced = patch.object(sifac_install, name, late(getattr(sifac_install, name)))
            replaced.start()
            self.addCleanup(replaced.stop)
        with patch("adminui.jobs.sifac_runtime_data.refresh"), patch("adminui.serverctl._controller", controller):
            for tool, words in (("install_sifac", "설치했습니다"), ("remove_sifac", "삭제했습니다")):
                self.job = manager.create(tool, "ko")
                manager.run_async(self.job, lambda job: registry.get_tool(tool)["run"](
                    job, {"lang": "ko", "units": ["0001"], "download": False})).join(20)
                self.assertEqual(self.job.status, "done", self.job._events[-1])
                self.assertIn(words, self.job._events[-1]["summary"])
            self.assertEqual(finished, [True, True])
            self.job = manager.create("install_sifac", "ko")  # In time, a cancel counts as before.
            manager.cancel(self.job.id)
            manager.run_async(self.job, lambda job: sifac.run_install(job, {"units": ["0001"], "download": False})).join(20)
        self.assertEqual((self.job.status, finished[2:]), ("cancelled", [False]))

    def test_an_interrupted_installation_is_taken_back_before_the_list_is_shown(self):
        (self.root / sifac_install.JOURNAL).write_text(json.dumps(
            {"schema": 1, "after": "never written", "files": [], "damaged": [], "lives": [], "drop": []}))
        self.options("remove_sifac")
        self.assertFalse((self.root / sifac_install.JOURNAL).exists())

    def test_the_repair_tool_sends_to_the_installer_for_the_song_list(self):
        """The repair tool has no field for files, so it does not speak of buttons "below"."""
        self.assertFalse([field for field in registry.get_tool("repair_sifac")["fields"] if "file_add" in field])
        with patch.object(sifac, "_kit", side_effect=ValueError(sifac.KIT_MISSING)):
            for language in ("en", "ko", "ja"):
                with self.assertRaises(ValueError) as refused:
                    self.run_tool("repair_sifac", what="all", lang=language)
                self.assertEqual(str(refused.exception), i18n.tr(sifac.KIT_MISSING_REPAIR, language))
                for name in (registry.get_tool("install_sifac")["label"], "Add files"):
                    self.assertIn(i18n.tr(name, language), str(refused.exception))
                self.assertNotIn(i18n.tr("Try again", language), str(refused.exception))
            with self.assertRaises(ValueError) as refused:  # The installer has the button.
                self.run_tool("install_sifac", units=["0001"])
        self.assertIn(i18n.tr("Try again", "ko"), str(refused.exception))

    def test_wrong_requests_are_refused(self):
        for tool, params in (("install_sifac", {"units": []}), ("install_sifac", {"units": ["0002"]}),
                             ("install_sifac", {"units": ["0001"], "addon": ["../x"]}),
                             ("sifac_stage", {"song": "0001"}), ("sifac_stage", {"song": "0001", "stage": "st001", "slot": "x"}),
                             ("sifac_stage", {"song": "0001", "stage": "st001"}), ("remove_sifac", {"units": ["all"]})):
            with self.assertRaises(ValueError, msg=(tool, params)):
                self.run_tool(tool, **params)


class KitTests(unittest.TestCase):
    def test_the_kit_is_looked_for_beside_the_add_ons_and_the_app(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(sifac, "_candidate_dirs", lambda key: [folder]), \
                patch.object(sifac, "repo_root", lambda: Path(folder) / "app"):
            with self.assertRaisesRegex(ValueError, r"sifac-kit\.zip\) is missing"):
                sifac._kit(Path(folder))
            seen = []
            with patch.object(sifac_catalog, "find_kit", lambda folders: seen.extend(folders) or "kit"):
                self.assertEqual(sifac._kit(Path(folder) / "root"), "kit")
            self.assertEqual(seen, [Path(folder) / "root", folder, Path(folder) / "app", Path(folder)])


class RegistryTests(unittest.TestCase):
    def test_the_tools_follow_remove_mv_and_are_absent_in_the_android_app(self):
        names = [tool["id"] for tool in registry.TOOLS]
        at = names.index("remove_mv_song") + 1
        self.assertEqual(tuple(names[at:at + 4]), (TOOLS[0], "repair_sifac", *TOOLS[1:]))
        self.assertIn(".bin", installers.INSTALLERS["sifac"]["ext"])
        code = ("import sys; sys.getandroidapilevel = lambda: 34\nfrom adminui.tools import registry\n"
                "print(sum('sifac' in tool['id'] for tool in registry.TOOLS))")
        self.assertEqual(subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True,
                                        check=True).stdout, "0\n")

    def test_update_or_repair_asks_without_a_list_in_every_language(self):
        tool = registry.get_tool("repair_sifac")
        self.assertNotIn("options", tool)
        self.assertEqual([(field["name"], field["type"], field["default"]) for field in tool["fields"]],
                         [("region", "select", "gl"), ("what", "select", "installed"), ("download", "checkbox", True),
                          ("charts", "checkbox", True)])
        self.assertEqual([option["value"] for option in tool["fields"][1]["options"]], ["installed", "all"])
        install = {field["name"]: field for field in registry.get_tool(TOOLS[0])["fields"]}
        self.assertEqual(tool["fields"][2], install["download"])
        self.assertEqual(tool["fields"][3], install["charts"])
        texts = {tool["label"], tool["description"], tool["run_label"]}
        for field in tool["fields"]:
            texts |= {field["label"], field.get("help", field["label"]), *(option["label"] for option in field.get("options", ()))}
        self.assertEqual({lang: sorted(text for text in texts if text not in i18n._TABLES[lang]) for lang in ("ko", "ja")},
                         {"ko": [], "ja": []})
        for language, region in (("en", "gl"), ("ko", "gl"), ("ja", "jp")):
            shown = next(item for item in registry.public_tools(language) if item["id"] == "repair_sifac")
            self.assertEqual(shown["fields"][0]["default"], region)
            self.assertEqual(shown["label"] == tool["label"], language == "en")

    def test_every_text_has_korean_and_japanese(self):
        texts = {value for tool in map(registry.get_tool, TOOLS) for value in (tool["label"], tool["description"], tool["run_label"])}
        for tool in map(registry.get_tool, TOOLS):
            for field in tool["fields"]:
                texts |= {field["label"], field.get("help", field["label"]), *(option["label"] for option in field.get("options", ()))}
        texts |= set(sifac.STAGE_NAMES.values())
        source = (REPO / "adminui/tools/sifac.py").read_text(encoding="utf-8")
        texts |= set(re.findall(r'(?:i18n\.tr|self\._log|_finished)\("([^"]+)"', source))
        texts |= {"The song already plays on this stage.", "Reading the file", "Continuing the download", "Downloading"}
        for module in (sifac, sifac_catalog, sifac_region, sifac_units, sifac_install):
            texts |= {value for name, value in vars(module).items() if name.isupper() and isinstance(value, str) and " " in value}
        self.assertGreater(len(texts), 80)
        missing = {lang: sorted(text for text in texts if text not in i18n._TABLES[lang]) for lang in ("ko", "ja")}
        self.assertEqual(missing, {"ko": [], "ja": []})


if __name__ == "__main__":
    unittest.main()
