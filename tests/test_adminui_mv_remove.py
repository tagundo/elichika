"""Remove MV in the Server content tab: options, review record, confirmed removal, server lifecycle, texts."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

import costume_management
from adminui import i18n, serverctl
from adminui.jobs import JobManager
from adminui.server import Handler, ThreadingHTTPServer
from adminui.tools import mv_remove, registry
import mv_song_remove
import mv_studio_manage

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mv_pack_fixture import GL, Song, install, make_stock, make_userdata, write_pack

TOOL = "remove_mv_song"
REPO = Path(__file__).resolve().parents[1]


class Controller:
    def __init__(self, operations):
        self.running = True
        self.pending = False
        self.operations = operations

    def begin_job(self):
        self.operations.append("reserve")
        return True

    def is_running(self):
        return self.running

    def stop(self):
        self.operations.append("stop")
        self.running = False
        return True

    def start(self):
        self.operations.append("request restart")
        self.pending = True
        return True

    def restart_is_pending(self):
        return self.pending

    def finish_job(self, succeeded):
        if self.pending and succeeded:
            self.operations.append("restart")
            self.running = True
        return self.running


def _studio_song(live_id, source="studio"):
    return {"liveId": live_id, "title": "My MV", "source": source, "actions": ["open", "remove"]}


class RemoveMvToolTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "runtime"
        self.root.mkdir()
        make_stock(self.root)
        make_userdata(self.root)
        self.manager = JobManager(self.root)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        for patcher in (patch.dict(os.environ, {"SUKUSTA_BACKUP_ROOT": str(self.base / "backups"),
                                                "SUKUSTA_DIR": str(self.base / "library")}),
                        patch("adminui.server.MANAGER", self.manager), patch("adminui.jobs.MANAGER", self.manager),
                        patch.object(costume_management, "assert_server_stopped", lambda: None),
                        patch.object(serverctl, "stop_server", lambda log=print: None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self):
        self.server.shutdown()
        self.thread.join(timeout=3)
        self.server.server_close()

    def request(self, path, data=None):
        base = f"http://127.0.0.1:{self.server.server_port}"
        body = json.dumps(data).encode() if data is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        with urlopen(Request(base + path, body, headers), timeout=30) as response:
            return response.read()

    def run_job(self, params, lang="ko"):
        started = json.loads(self.request(f"/api/run/{TOOL}?lang={lang}", params))
        stream = self.request(f"/api/jobs/{started['job_id']}/events").decode()
        events = [json.loads(row[6:]) for row in stream.splitlines() if row.startswith("data: ")]
        records = []
        for event in events:
            if event["type"] == "log":
                try:
                    value = json.loads(re.sub(r"^\[\+\s*\d+(?:\.\d+)?s\]\s*", "", event["line"]))
                except ValueError:
                    continue
                if isinstance(value, dict):
                    records.append(value)
        return events[-1], records

    def databases(self):
        return {path.name: path.read_bytes() for path in [*sorted((self.root / GL).glob("*.db")), self.root / "userdata.db"]}

    def test_tool_is_listed_after_install_mv_with_its_translated_texts(self):
        tools = json.loads(self.request("/api/tools?lang=ko"))["tools"]
        ids = [tool["id"] for tool in tools]
        self.assertEqual(ids.index(TOOL), ids.index("install_mv_song_pack") + 1)
        tool = tools[ids.index(TOOL)]
        self.assertEqual((tool["label"], tool["run_label"]), ("MV 삭제", "삭제 내용 확인"))
        self.assertEqual([(field["name"], field["type"], field["label"]) for field in tool["fields"]],
                         [("installation", "dynamic_select", "설치된 MV")])
        ja = next(tool for tool in json.loads(self.request("/api/tools?lang=ja"))["tools"] if tool["id"] == TOOL)
        self.assertEqual(ja["label"], "MVを削除")

    def test_options_list_installed_mvs_and_never_original_songs(self):
        song = Song(93004, suit=True)
        install(self.root, write_pack(self.base / "packs/Daring-R17.sifasmv", song))
        studio = [_studio_song(93010), _studio_song(93004, source="pack")]
        with patch.object(mv_studio_manage, "list_mv_songs", side_effect=lambda root, region: studio if region == "gl" else []):
            options = json.loads(self.request(f"/api/options/{TOOL}?lang=ko"))["options"]
        self.assertEqual([(option["value"], option["kind"]) for option in options],
                         [("pack:93004", "pack"), ("studio:gl:93010", "studio")])
        self.assertEqual(options[0]["label"], "Test MV · 93004 · Daring-R17.sifasmv · MV 파일로 설치")
        self.assertEqual(options[1]["label"], "My MV · GL 93010 · MV Studio에서 만듦")
        self.assertFalse(any(option["value"].endswith(":1001") for option in options))

    def test_review_then_confirmed_removal_with_an_app_controlled_server(self):
        song = Song(93004, suit=True)
        install(self.root, write_pack(self.base / "packs/Daring.sifasmv", song, review=True))
        before = self.databases()
        operations = []
        controller = Controller(operations)
        with patch.object(serverctl, "_controller", controller):
            done, records = self.run_job({"installation": "pack:93004", "action": "preview"})
            # The job manager's own suffix is in the job's language too.
            self.assertEqual(done["status"], "done")
            self.assertRegex(done["summary"], r"\A확인을 마쳤습니다\. 아직 아무것도 삭제하지 않았습니다\. \([0-9.]+초 걸림\)\Z")
            review, = [value for value in records if value.get("event") == "mv-remove-review"]
            self.assertEqual({key: review[key] for key in ("action_performed", "installation", "kind", "region",
                                                          "live_id", "blocked")},
                             {"action_performed": False, "installation": "pack:93004", "kind": "pack", "region": "gl",
                              "live_id": 93004, "blocked": []})
            self.assertRegex(review["review_token"], r"\A[0-9a-f]{64}\Z")
            self.assertEqual(set(review["summary"]), {"title", "liveId", "region", "kind", "source", "packFile", "rows",
                                                      "files", "packs", "users", "costumes", "kept", "library",
                                                      "versions", "rowKeys"})
            self.assertIn("93004", review["summary"]["rowKeys"]["masterdata"]["m_live"])
            self.assertEqual(review["summary"]["source"], "record")
            self.assertIn(f"native-stage-review/{song.asset}/{song.digest}.json", review["summary"]["files"])
            self.assertEqual(self.databases(), before, "a review changes nothing")
            self.assertEqual(operations, ["reserve"], "a review leaves the server running")

            done, _ = self.run_job({"installation": "pack:93004", "action": "remove"})
            self.assertEqual(done["status"], "error")
            self.assertIn("먼저 삭제 내용을 확인하세요.", done["summary"])
            done, _ = self.run_job({"installation": "pack:93004", "action": "remove", "review_token": "0" * 64})
            self.assertEqual(done["status"], "error")
            self.assertIn("삭제 내용을 확인한 뒤에 데이터가 바뀌었습니다", done["summary"])
            self.assertEqual(self.databases(), before)
            self.assertEqual(operations, ["reserve"] * 3, "a refused removal never stops the server")
            del operations[:]

            done, records = self.run_job({"installation": "pack:93004", "action": "remove",
                                          "review_token": review["review_token"]})
        self.assertEqual(done["status"], "done", done)
        self.assertRegex(done["summary"], r"\AMV를 삭제했습니다\. 게임 타이틀 화면에서 다시 접속하세요\. "
                                          r"서버를 다시 시작했습니다\. \([0-9.]+초 걸림\)\Z")
        complete, = [value for value in records if value.get("event") == "mv-remove-complete"]
        self.assertEqual({key: complete[key] for key in ("status", "action_performed", "installation", "warnings")},
                         {"status": "removed", "action_performed": True, "installation": "pack:93004",
                          "warnings": []})
        self.assertTrue(Path(complete["backup"]).is_dir())
        self.assertGreater(complete["freed_bytes"], 0)
        self.assertEqual(operations, ["reserve", "stop", "request restart", "restart"])
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM m_live WHERE live_id=93004").fetchone())
        options = json.loads(self.request(f"/api/options/{TOOL}"))["options"]
        self.assertEqual(options, [])
        done, _ = self.run_job({"installation": "pack:93004", "action": "preview"})
        self.assertEqual(done["status"], "error")
        self.assertIn("설치되어 있지 않은 MV입니다.", done["summary"])

    def test_an_app_server_that_was_stopped_stays_stopped_and_the_result_says_so(self):
        install(self.root, write_pack(self.base / "packs/Daring.sifasmv", Song(93004)))
        operations = []
        controller = Controller(operations)
        controller.running = False
        with patch.object(serverctl, "_controller", controller):
            _, records = self.run_job({"installation": "pack:93004", "action": "preview"})
            token = next(value for value in records if value.get("event") == "mv-remove-review")["review_token"]
            done, _ = self.run_job({"installation": "pack:93004", "action": "remove", "review_token": token})
        self.assertEqual(done["status"], "done", done)
        self.assertTrue(done["summary"].startswith("MV를 삭제했습니다. 서버를 시작한 뒤 게임에 접속하세요."), done)
        self.assertNotIn("request restart", operations)
        self.assertFalse(controller.running)

    def test_options_still_list_mv_studio_songs_when_the_gl_data_cannot_be_read(self):
        studio = [_studio_song(96000)]
        for failure in (mv_song_remove.INCOMPLETE, sqlite3.DatabaseError("file is not a database"),
                        OSError("I/O error")):
            with self.subTest(failure=str(failure)):
                error = ValueError(failure) if isinstance(failure, str) else failure
                with patch.object(mv_song_remove, "list_installed", side_effect=error), \
                        patch.object(mv_studio_manage, "list_mv_songs",
                                     side_effect=lambda root, region: studio if region == "jp" else []):
                    response = json.loads(self.request(f"/api/options/{TOOL}?lang=ko"))
                self.assertEqual(([option["value"] for option in response["options"]], response.get("error")),
                                 (["studio:jp:96000"], None))
        with patch.object(mv_song_remove, "list_installed", side_effect=ValueError(mv_song_remove.INCOMPLETE)), \
                patch.object(mv_studio_manage, "list_mv_songs", return_value=[]):
            response = json.loads(self.request(f"/api/options/{TOOL}?lang=ko"))
        self.assertEqual((response["options"], response.get("error")), ([], None))
        with patch.object(mv_song_remove, "list_installed", side_effect=ValueError(mv_song_remove.LOCKED)), \
                patch.object(mv_studio_manage, "list_mv_songs", return_value=[]):
            response = json.loads(self.request(f"/api/options/{TOOL}?lang=ko"))
        self.assertEqual(response["error"], i18n.tr(mv_song_remove.LOCKED, "ko"))
        self.assertNotEqual(response["error"], mv_song_remove.LOCKED)

    def test_options_list_a_region_whose_songs_can_be_read(self):
        def songs(root, region):
            if region == "gl":
                raise sqlite3.OperationalError("attempt to write a readonly database")
            return [_studio_song(96000)]

        with patch.object(mv_song_remove, "list_installed", return_value=[]), \
                patch.object(mv_studio_manage, "list_mv_songs", side_effect=songs):
            response = json.loads(self.request(f"/api/options/{TOOL}?lang=ko"))
        self.assertEqual(([option["value"] for option in response["options"]], response.get("error")),
                         (["studio:jp:96000"], None))

    def test_a_removal_stopped_after_its_commit_is_offered_and_finished(self):
        install(self.root, write_pack(self.base / "packs/Daring.sifasmv", Song(93004, jacket=True), review=True))
        review = mv_song_remove.plan(self.root, 93004, pack_dirs=[])
        with patch.object(mv_song_remove, "_finish", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            mv_song_remove.remove(self.root, 93004, review_token=review["review_token"], pack_dirs=[], log=None)
        with patch.object(mv_studio_manage, "list_mv_songs", return_value=[]):
            options = json.loads(self.request(f"/api/options/{TOOL}?lang=ko"))["options"]
        self.assertEqual(options, [{"value": "cleanup:93004", "kind": "cleanup",
                                    "label": "Test MV · 93004 · 삭제됨, 파일 정리가 남음"}])
        with patch.object(serverctl, "_controller", None):
            done, records = self.run_job({"installation": "cleanup:93004", "action": "preview"})
            view = next(value for value in records if value.get("event") == "mv-remove-review")
            self.assertEqual((done["status"], view["summary"]["kind"], view["blocked"]), ("done", "cleanup", []))
            self.assertTrue(view["summary"]["files"])
            done, records = self.run_job({"installation": "cleanup:93004", "action": "remove",
                                          "review_token": view["review_token"]})
        self.assertEqual(done["status"], "done", done)
        self.assertTrue(done["summary"].startswith("삭제한 MV의 남은 파일을 정리했습니다."), done)
        complete = next(value for value in records if value.get("event") == "mv-remove-complete")
        self.assertEqual((complete["restart_required"], complete["warnings"]), (False, []))
        with patch.object(mv_studio_manage, "list_mv_songs", return_value=[]):
            self.assertEqual(json.loads(self.request(f"/api/options/{TOOL}?lang=ko"))["options"], [])

    def test_costume_changes_name_the_costumes_in_the_panel_language(self):
        song = Song(93004, suit=True)
        install(self.root, write_pack(self.base / "packs/Daring.sifasmv", song))
        with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
            db.execute("UPDATE m_suit SET name='k.suit_name_100061001' WHERE id=100061001")
        for name, text in (("dictionary_en_k.db", "Uniform"), ("dictionary_ko_k.db", "교복")):
            with closing(sqlite3.connect(self.root / GL / name)) as db, db:
                db.execute("INSERT INTO m_dictionary VALUES ('suit_name_100061001', ?)", (text,))
        with closing(sqlite3.connect(self.root / "userdata.db")) as db, db:
            db.execute("UPDATE u_member SET suit_master_id=? WHERE member_master_id=6", (song.suit,))
        with patch.object(serverctl, "_controller", None):
            for lang, name in (("ko", "교복"), ("ja", "Uniform"), ("en", "Uniform")):
                _, records = self.run_job({"installation": "pack:93004", "action": "preview"}, lang=lang)
                view = next(value for value in records if value.get("event") == "mv-remove-review")
                self.assertEqual(view["summary"]["costumes"], [
                    {"table": "u_member", "from": song.suit, "to": 100061001, "count": 1,
                     "fromName": str(song.suit), "toName": name}])

    def test_a_standalone_server_is_not_restarted(self):
        song = Song(93004)
        install(self.root, write_pack(self.base / "packs/Daring.sifasmv", song))
        with patch.object(serverctl, "_controller", None):
            _, records = self.run_job({"installation": "pack:93004", "action": "preview"}, lang="en")
            token = next(value for value in records if value.get("event") == "mv-remove-review")["review_token"]
            done, _ = self.run_job({"installation": "pack:93004", "action": "remove", "review_token": token}, lang="en")
        self.assertEqual(done["status"], "done", done)
        self.assertTrue(done["summary"].startswith("MV removed. Restart the server, then reconnect the game."))

    def test_mv_studio_songs_use_mv_studio_removal(self):
        calls = []

        def plan(root, *, region, live_id):
            calls.append(("plan", region, live_id))
            return {"review_token": "a" * 64, "blocked": [],
                    "summary": {"liveId": live_id, "region": region, "title": "My MV", "rows": {"masterdata": {"m_live": 1}},
                                "stageFiles": ["96000301.json"], "packs": {"quarantine": ["p1"], "kept": []},
                                "users": {"u_live_difficulty": 2}, "kept": []}}

        def remove(root, *, region, live_id, review_token, log):
            calls.append(("remove", region, live_id, review_token))
            return {"removed": True, "backup": str(self.base / "backup"), "quarantined": ["p1"], "warnings": []}

        with (patch.object(mv_studio_manage, "plan_remove_mv_song", side_effect=plan),
              patch.object(mv_studio_manage, "remove_mv_song", side_effect=remove),
              patch.object(serverctl, "_controller", None)):
            _, records = self.run_job({"installation": "studio:jp:96000", "action": "preview"}, lang="en")
            review = next(value for value in records if value.get("event") == "mv-remove-review")
            self.assertEqual((review["kind"], review["region"], review["summary"]["files"], review["summary"]["packs"]),
                             ("studio", "jp", ["assets/stages/96000301.json"],
                              {"move": ["p1"], "kept": [], "unclaimed": []}))
            done, records = self.run_job({"installation": "studio:jp:96000", "action": "remove",
                                          "review_token": review["review_token"]}, lang="en")
        self.assertEqual(done["status"], "done", done)
        # The removal checks the review again before it stops the server.
        self.assertEqual(calls, [("plan", "jp", 96000), ("plan", "jp", 96000), ("remove", "jp", 96000, "a" * 64)])

    def test_invalid_selections_are_refused_before_anything_runs(self):
        for value in ("", "pack:abc", "studio:xx:93000", "pack:93004:extra", ["pack:93004", "pack:93005"]):
            done, records = self.run_job({"installation": value, "action": "preview"}, lang="ja")
            self.assertEqual(done["status"], "error")
            self.assertIn("インストール済みのMVを選んでください。", done["summary"])
            self.assertEqual(records, [])


class TextTests(unittest.TestCase):
    def test_every_remove_mv_text_has_korean_and_japanese(self):
        import database_maintenance

        texts = set(mv_song_remove.MESSAGES) | {mv_remove.SELECT, mv_remove.NOT_INSTALLED, mv_remove.REVIEW_FIRST,
                                                 mv_studio_manage.PACK_SONG, mv_studio_manage.SIFAC_SONG, str(database_maintenance.BusyError()),
                                                 str(database_maintenance.LockError())}
        tool = registry.get_tool(TOOL)
        texts |= {tool["label"], tool["description"], tool["run_label"], tool["fields"][0]["label"]}
        source = (REPO / "adminui/tools/mv_remove.py").read_text(encoding="utf-8")
        texts |= set(re.findall(r'i18n\.tr\("([^"]+)"', source))
        texts |= set(re.findall(r'"[a-z]+": "([^"]+)"', source[source.index("notes = {"):].split("\n", 1)[0]))
        texts |= {"; server restarted", "; server restart cancelled", "(took {seconds}s)"}
        script = (REPO / "adminui/web/ui/mv-remove.js").read_text(encoding="utf-8")
        found = set(re.findall(r'\bT\("([^"]+)"\)', script))
        self.assertGreater(len(found), 25)
        texts |= found
        missing = {lang: sorted(text for text in texts if text not in i18n._TABLES[lang]) for lang in ("ko", "ja")}
        self.assertEqual(missing, {"ko": [], "ja": []})
        self.assertTrue(all("{" not in i18n.tr(text, lang) or "{" in text for text in texts for lang in ("ko", "ja")))


if __name__ == "__main__":
    unittest.main()
