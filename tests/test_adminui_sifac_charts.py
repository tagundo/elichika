"""The admin tools for the converted arcade charts of SIFAC songs, on the synthetic servers of the SIFAC tests.

The chart packages are made here in the layout the converter writes (tests.test_sifac_charts.make_package); no
converter and no game data is used.
"""
import os
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

from adminui import i18n
from adminui.jobs import JobManager
from adminui.tools import registry, sifac
import mv_studio_manage as manage
import sifac_charts
import sifac_install
from tests import test_adminui_sifac as panel
from tests import test_sifac_charts as packages
from tests.test_sifac_charts import setUpModule, tearDownModule  # noqa: F401
from tests.test_mv_studio_manage import closing_db
from tests.test_sifac_install import tree

REPO = panel.REPO
TOOLS = ("install_sifac_charts", "remove_sifac_charts")
INSTALLED = "SIFAC 변환 채보를 설치했습니다. 게임 타이틀 화면에서 다시 접속하세요."
CHARTS = [93001101, 93001201, 93001301, 93001351, 93001371]


class ChartToolTests(unittest.TestCase):
    locate, run_tool, options, lines, add = (vars(panel.ToolTests)[name] for name in (
        "locate", "run_tool", "options", "lines", "add"))

    def setUp(self):
        panel.ToolTests.setUp(self)
        for region in manage.REGIONS:  # Open rows of every difficulty to copy the play settings from.
            with closing_db(self.root / "assets/db" / region / "masterdata.db") as db:
                db.executescript(packages.TEMPLATES)
        self.add("0001", "st001", "0101", "st101")
        self.package = packages.make_package(self.drop / "charts.zip", ["0001", "0101"], archive=True)

    def song(self, *codes, region="gl"):
        self.run_tool("install_sifac", region=region, units=list(codes), download=False, android=False)

    def charts(self, region="gl"):
        """{song: the ids of its converted charts} of a region."""
        return {code: sorted(chart["live_difficulty_id"] for chart in song["charts"].values())
                for code, song in sifac_charts.status(self.root)["regions"][region].items()}

    def notes(self, tool):
        return {entry["value"]: entry.get("note") for entry in registry.get_tool(tool)["options"]({"lang": "ko"})}

    def test_the_charts_are_installed_listed_and_removed(self):
        self.assertEqual((self.options(TOOLS[0]), self.options(TOOLS[1])), ({}, {}))
        self.song("0001")
        with_song, stops = tree(self.root), self.stops
        self.assertEqual(self.options(TOOLS[0]), {"all": "채보 패키지에 있는 설치된 곡 전부 (1)", "0001": "0001 · First"})
        self.assertEqual(self.notes(TOOLS[0]), {"all": "변환 채보가 있는 곡: GL 0/1", "0001": ""})
        self.assertEqual(self.options(TOOLS[1]), {})

        self.assertEqual(self.run_tool(TOOLS[0], units=["all"], addon="charts.zip"), INSTALLED)
        self.assertEqual(self.stops, stops + 1)
        self.assertEqual(self.charts(), {"0001": CHARTS})
        self.assertIn("채보 패키지 확인", self.lines())
        self.assertIn("GL · 변환 채보 설치: 0001", self.lines())
        self.assertIn("GL · 채보 패키지에는 있지만 SIFAC 곡이 설치되지 않음: 0101", self.lines())
        self.assertIn("변환 채보가 있는 곡: GL 1/1", self.lines())
        self.assertNotIn("JP", self.lines())  # The Japanese game has no SIFAC song: nothing is said about it.
        self.assertEqual(self.notes(TOOLS[0]), {"all": "변환 채보가 있는 곡: GL 1/1", "0001": "변환 채보 있음"})
        self.assertEqual(self.options(TOOLS[1]), {"all": "모든 변환 채보 (1)", "0001": "0001 · First · 변환 채보 있음"})
        with manage._read_master(self.root, "gl") as db:  # still a complete SIFAC song
            sifac_install.check(db, sifac_install.installed(db)[0])

        # The same package once more: nothing to do, and the server keeps running.
        self.assertEqual(self.run_tool(TOOLS[0], units=["0001"], addon=["charts.zip"]), "변환 채보가 이미 설치되어 있습니다.")
        self.assertEqual(self.stops, stops + 1)

        self.assertEqual(self.run_tool(TOOLS[1], units=["all"]), "SIFAC 변환 채보를 삭제했습니다. 게임 타이틀 화면에서 다시 접속하세요. 채보를 다시 쓰려면 \"SIFAC 변환 채보 설치\"에서 다시 설치하세요.")
        self.assertIn("GL · 변환 채보 삭제: 0001", self.lines())
        self.assertEqual((self.charts(), self.options(TOOLS[1]), tree(self.root)), ({}, {}, with_song))
        self.assertEqual(self.stops, stops + 2)

    def test_charts_that_a_restored_backup_does_not_know_are_listed_and_removed(self):
        self.song("0001")
        with_song = tree(self.root)
        saved = {path: path.read_bytes() for path in (self.root / "assets/db").rglob("*.db")}
        self.run_tool(TOOLS[0], units=["all"], addon="charts.zip")
        for path, data in saved.items():  # The backup has the databases only: the game plays the converted chart.
            path.write_bytes(data)
        self.assertEqual(self.charts(), {})
        self.assertEqual(self.options(TOOLS[1])["0001"], "0001 · First · 복원한 데이터베이스에는 없는 변환 채보의 파일이 남아 있음")
        self.assertEqual(self.run_tool(TOOLS[1], units=["all"]), "SIFAC 변환 채보를 삭제했습니다. 게임 타이틀 화면에서 다시 접속하세요. 채보를 다시 쓰려면 \"SIFAC 변환 채보 설치\"에서 다시 설치하세요.")
        self.assertIn("변환 채보 삭제: 0001", self.lines())
        self.assertEqual((tree(self.root), self.options(TOOLS[1])), (with_song, {}))

    def test_the_removal_of_a_song_takes_its_converted_charts_first(self):
        stock = tree(self.root)
        self.song("0001", "0101")
        self.run_tool(TOOLS[0], units=["all"], addon="charts.zip")
        self.assertEqual(sorted(self.charts()), ["0001", "0101"])
        with self.assertRaisesRegex(ValueError, sifac_install.CHART):  # what the installer alone answers
            sifac_install.remove(self.root, ["0101"])
        self.run_tool("remove_sifac", units=["0101"])
        self.assertIn("GL · 변환 채보 삭제: 0101", self.lines())
        self.assertEqual(sorted(self.charts()), ["0001"])
        self.assertEqual(list(sifac_install.state(self.root)["bank"].songs), ["0001"])
        # A stage alone takes no charts with it, and an unknown unit is refused before anything is touched.
        self.run_tool("remove_sifac", units=["st101"])
        with self.assertRaises(ValueError):
            self.run_tool("remove_sifac", units=["0001", "0002"])
        self.assertEqual(sorted(self.charts()), ["0001"])
        self.run_tool("remove_sifac", units=["all"])
        self.assertNotIn("0101", self.lines().split("변환 채보 삭제: ")[1].splitlines()[0])
        self.assertIsNone(sifac_install.state(self.root))
        self.assertEqual((self.charts(), tree(self.root)), ({}, stock))

    def test_refused_partial_removal_keeps_android_charts_and_player(self):
        self.song("0001", "0101")
        self.run_tool(TOOLS[0], units=["all"], addon="charts.zip")
        with closing_db(self.root / "assets/db/gl/masterdata.db") as db:
            # Older Android installations have the catalog but no iOS receipt.
            db.execute(f"DROP TABLE {sifac_install.RECORD}")
        with closing_db(self.root / "userdata.db") as db:
            db.execute("INSERT INTO u_start_live_request VALUES (1,93001101)")
            db.execute("INSERT INTO u_live VALUES (1,93001,1,'{}')")
        before = self.charts(), tree(self.root)
        with self.assertRaisesRegex(ValueError, i18n.tr(sifac_install.ANDROID_ONLY, "ko")):
            self.run_tool("remove_sifac", units=["0001"])
        self.assertEqual(self.charts(), before[0])
        self.assertEqual(tree(self.root), before[1])
        with closing_db(self.root / "userdata.db") as db:
            self.assertEqual(db.execute("SELECT * FROM u_start_live_request").fetchall(), [(1, 93001101)])
            self.assertEqual(db.execute("SELECT user_id FROM u_live").fetchall(), [(1,)])

    def test_changed_catalog_refuses_song_before_removing_charts(self):
        self.song("0001", "0101")
        self.run_tool(TOOLS[0], units=["all"], addon="charts.zip")
        with closing_db(self.root / "assets/db/gl/asset_i_ko.db") as db:
            self.assertEqual(db.execute("UPDATE live_timeline SET size=1 WHERE asset_path='T0001'").rowcount, 1)
        before = self.charts(), tree(self.root)
        with self.assertRaisesRegex(ValueError, i18n.tr(sifac_install.CHANGED, "ko")):
            self.run_tool("remove_sifac", units=["0001"])
        self.assertEqual(self.charts(), before[0])
        self.assertEqual(tree(self.root), before[1])

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_song_and_charts_recover_together_after_interruption(self):
        self.song("0001", "0101")
        self.run_tool(TOOLS[0], units=["all"], addon="charts.zip")
        with closing_db(self.root / "userdata.db") as db:
            db.execute("INSERT INTO u_start_live_request VALUES (1,93001101)")
            db.execute("INSERT INTO u_live VALUES (1,93001,1,'{}')")
        before = self.charts(), tree(self.root)
        for stop in ("journal", "saved", "file", "rows", "commit", "committed"):
            with self.subTest(stop=stop):
                def step(name):
                    if name == stop:
                        os._exit(9)
                pid = os.fork()
                if not pid:
                    try:
                        sifac_install.remove_with_charts(self.root, ["0001"], step=step)
                    finally:
                        os._exit(1)
                self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 9)
                with sifac_install.guard(self.root):
                    sifac_charts.recover(self.root)
                self.assertFalse((self.root / sifac_install.JOURNAL).exists())
                self.assertFalse((self.root / sifac_charts.JOURNAL).exists())
                done = stop == "committed"
                songs = ["0101"] if done else ["0001", "0101"]
                self.assertEqual(sifac_install.state(self.root)["bank"].songs, songs)
                self.assertEqual(self.charts(), {song: before[0][song] for song in songs})
                if not done:
                    self.assertEqual(tree(self.root), before[1])
                with closing_db(self.root / "userdata.db") as db:
                    for table in ("u_live", "u_start_live_request"):
                        self.assertEqual(db.execute(f"SELECT user_id FROM {table}").fetchall(), [] if done else [(1,)])

    def test_one_run_serves_both_regions_and_a_song_leaves_one_region_alone(self):
        self.song("0001")
        self.song("0001", region="jp")
        self.assertEqual(self.run_tool(TOOLS[0], units=["0001"], addon="charts.zip"), INSTALLED)
        self.assertEqual((self.charts("gl"), self.charts("jp")), ({"0001": CHARTS}, {"0001": CHARTS}))
        self.assertIn("변환 채보가 있는 곡: GL 1/1 · JP 1/1", self.lines())
        # Other charts for a song of both regions must go to both at once (sifac_charts.OTHER_REGION): they do.
        other = packages.make_package(self.drop / "other.zip", ["0001"], revision=1, archive=True)
        before = (self.root / "assets/stages/93001351.json").read_bytes()
        self.assertEqual(self.run_tool(TOOLS[0], units=["all"], addon=other.name), INSTALLED)
        self.assertNotEqual((self.root / "assets/stages/93001351.json").read_bytes(), before)
        self.assertEqual(self.options(TOOLS[1])["0001"], "0001 · First · 변환 채보 있음")
        # Charts that only one of the song's regions has are named with the region, and the next run completes them.
        sifac_charts.remove(self.root, ["0001"], ["jp"])
        self.assertEqual(self.notes(TOOLS[0]), {"all": "변환 채보가 있는 곡: GL 1/1 · JP 0/1", "0001": "변환 채보 있음: GL"})
        self.assertEqual(self.run_tool(TOOLS[0], units=["all"], addon=other.name), INSTALLED)
        self.assertIn("JP · 변환 채보 설치: 0001", self.lines())
        self.assertNotIn("GL · 변환 채보 설치", self.lines())
        self.assertEqual(self.notes(TOOLS[0])["0001"], "변환 채보 있음")

        self.run_tool("remove_sifac", region="jp", units=["all"])
        self.assertIn("JP · 변환 채보 삭제: 0001", self.lines())
        self.assertIsNone(sifac_install.state(self.root, "jp"))
        self.assertEqual((self.charts("gl"), self.charts("jp")), ({"0001": CHARTS}, {}))
        self.assertTrue((self.root / "assets/stages/93001351.json").is_file())
        self.assertEqual(self.notes(TOOLS[1]), {"all": "변환 채보가 있는 곡: GL 1/1", "0001": "변환 채보 있음"})

    def test_a_damaged_chart_file_is_named_and_installing_again_repairs_it(self):
        self.song("0001")
        self.run_tool(TOOLS[0], units=["all"], addon="charts.zip")
        good = (self.root / "assets/stages/93001371.json").read_bytes()
        (self.root / "assets/stages/93001371.json").write_bytes(b"{}")
        self.assertEqual(self.notes(TOOLS[0])["0001"], "변환 채보 있음 · 채보 파일이 없거나 바뀌었습니다. 채보를 다시 설치하세요")
        self.assertEqual(self.run_tool(TOOLS[0], units=["all"], addon="charts.zip"), INSTALLED)
        self.assertEqual((self.root / "assets/stages/93001371.json").read_bytes(), good)
        self.assertEqual(self.notes(TOOLS[0])["0001"], "변환 채보 있음")

    def test_what_cannot_be_installed_is_refused_while_the_server_runs(self):
        self.song("0001")
        before, stops = tree(self.root), self.stops

        def cut(manifest, members):
            members["0001/03.json"] = members["0001/03.json"].replace(b'"note_type":1', b'"note_type":4', 1)
        packages.make_package(self.drop / "bad.zip", ["0001"], tamper=cut, archive=True)
        (self.drop / "song.zip").write_bytes((self.drop / "song_0001.zip").read_bytes())
        for params, message in (
                ({"units": ["all"], "addon": "bad.zip"}, sifac_charts.BAD_CHART), ({"units": ["all"]}, sifac_charts.NO_PACKAGE),
                ({"units": ["all"], "addon": "absent.zip"}, sifac_charts.NO_PACKAGE),
                ({"units": ["all"], "addon": ["charts.zip", "bad.zip"]}, sifac_charts.NO_PACKAGE),
                ({"units": ["all"], "addon": "song.zip"}, sifac_charts.BAD_PACKAGE),
                ({"units": ["st001"], "addon": "charts.zip"}, sifac_charts.NO_SONG),
                ({"units": [], "addon": "charts.zip"}, sifac.SELECT)):
            with self.assertRaises(ValueError, msg=params) as refused:
                self.run_tool(TOOLS[0], **params)
            self.assertEqual(str(refused.exception).split("\n")[0], i18n.tr(message, "ko"), params)
            self.assertNotEqual(i18n.tr(message, "ko"), message)
        with self.assertRaises(ValueError):
            self.run_tool(TOOLS[0], units=["all"], addon="../charts.zip")
        packages.make_package(self.drop / "others.zip", ["0101"], archive=True)
        self.assertEqual(self.run_tool(TOOLS[0], units=["all"], addon="others.zip"),
                         "설치된 SIFAC 곡 가운데 이 채보 패키지에 들어 있는 곡이 없습니다.")
        for params in ({"units": ["all"]}, {"units": ["0001"]}, {"units": []}):
            with self.assertRaises(ValueError, msg=params) as refused:
                self.run_tool(TOOLS[1], **params)
            self.assertIn(str(refused.exception), (i18n.tr(sifac.NO_CHARTS, "ko"), i18n.tr(sifac.SELECT, "ko")))
        self.assertEqual((tree(self.root), self.stops, self.charts()), (before, stops, {}))

    def test_only_chart_packages_are_offered_once_songs_are_chosen(self):
        (self.drop / "notes.zip").write_bytes(b"not a ZIP file")
        (self.drop / "charts.json").write_bytes(b"{}")
        (self.drop / "folder.zip").mkdir()
        packages.make_package(self.drop / "Second.ZIP", ["0001"], archive=True)
        self.assertEqual(list(self.options(TOOLS[0], units="all")), ["Second.ZIP", "charts.zip"])
        self.assertEqual(list(self.options(TOOLS[0], units="")), ["Second.ZIP", "charts.zip"])
        # A name is the file of the first folder that has it, which is the one the job would open.
        first = self.root.parent / "first"
        first.mkdir()
        (first / "charts.zip").write_bytes((self.drop / "song_0001.zip").read_bytes())
        with patch.object(sifac, "_candidate_dirs", lambda key: [str(first), str(self.root.parent / "absent"), str(self.drop)]):
            self.assertEqual(list(self.options(TOOLS[0], units="all")), ["Second.ZIP"])

    def test_work_that_was_cut_off_is_settled_before_the_lists_are_shown(self):
        self.song("0001")
        (self.root / sifac_charts.KEPT).mkdir()
        (self.root / sifac_charts.JOURNAL).write_text('{"schema":1,"after":{"gl":"never written"},"files":[],"clean":[]}')
        self.options(TOOLS[1])
        self.assertFalse((self.root / sifac_charts.KEPT).exists())

    def test_the_job_manager_runs_it_under_the_database_guard(self):
        self.song("0001")
        manager = JobManager(self.root)
        for tool, run, params in ((TOOLS[0], sifac.run_charts, {"units": ["all"], "addon": "charts.zip"}),
                                  (TOOLS[1], sifac.run_chart_remove, {"units": ["0001"]})):
            job = manager.create(tool, "ko")
            manager.run_async(job, lambda job: run(job, {**params, "lang": "ko"})).join()
            self.assertEqual(job.status, "done", job._events[-1])
        self.assertEqual(self.charts(), {})


class RegistryTests(unittest.TestCase):
    def test_the_tools_follow_the_sifac_tools_and_are_absent_in_the_android_app(self):
        names = [tool["id"] for tool in registry.TOOLS]
        at = names.index("remove_sifac") + 1
        self.assertEqual(tuple(names[at:at + 2]), TOOLS)
        code = ("import sys; sys.getandroidapilevel = lambda: 34\nfrom adminui.tools import registry\n"
                "print(sum('chart' in tool['id'] for tool in registry.TOOLS))")
        self.assertEqual(subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True,
                                        check=True).stdout, "0\n")

    def test_the_forms_load_the_songs_at_once_and_the_packages_after_a_choice(self):
        for language in ("en", "ko", "ja"):
            tools = {tool["id"]: tool for tool in registry.public_tools(language)}
            install, remove = (tools[name]["fields"] for name in TOOLS)
            self.assertEqual([(field["name"], field.get("depends_on")) for field in install], [("units", None), ("addon", "units")])
            self.assertEqual([(field["name"], field.get("depends_on")) for field in remove], [("units", None)])
            self.assertTrue(all(field["required"] and field["type"] == "dynamic_select" for field in install + remove))
            self.assertIn("sukusta/sifac", install[1]["help"])
            # The package is one ZIP file: it can be added from the page, into the folder of the SIFAC add-on files.
            self.assertEqual((install[1]["file_add"]["extensions"], install[1]["file_add"]["max_files"]), (["zip"], 1))

    def test_every_text_has_korean_and_japanese(self):
        texts = set(sifac_charts.MESSAGES)
        for tool in map(registry.get_tool, TOOLS):
            texts |= {tool["label"], tool["description"], tool["run_label"]}
            for field in tool["fields"]:
                texts |= {field[key] for key in ("label", "help", "search", "empty") if key in field}
        source = (REPO / "adminui/tools/sifac.py").read_text(encoding="utf-8")
        used = {text for mark in "\"'" for text in re.findall(rf"(?:i18n\.tr|_finished)\({mark}([^{mark}]+){mark}", source)}
        self.assertLessEqual({"converted charts", "All converted charts", "Checking the chart package",
                              "The converted SIFAC charts are removed."}, used)
        texts |= used | {value for name, value in vars(sifac).items() if name.isupper() and isinstance(value, str) and " " in value}
        self.assertGreater(len(texts), 50)
        missing = {lang: sorted(text for text in texts if text not in i18n._TABLES[lang]) for lang in ("ko", "ja")}
        self.assertEqual(missing, {"ko": [], "ja": []})
        for lang in ("ko", "ja"):  # A placeholder survives the translation.
            for text in texts:
                self.assertEqual("{folder}" in text, "{folder}" in i18n.tr(text, lang), text)


if __name__ == "__main__":
    unittest.main()
