"""Backup, restore and the other risky tools tell the truth and ask first (interface review, safety part)."""
from contextlib import nullcontext
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adminui import i18n  # noqa: E402
from adminui.tools import backup, registry, restore  # noqa: E402


def _job(lang=None):
    lines = []
    job = SimpleNamespace(log=lines.append, progress=lambda done, total: None, lines=lines)
    if lang:
        job.lang = lang
    return job


def _tool(tool_id, lang="en"):
    return next(tool for tool in registry.public_tools(lang) if tool["id"] == tool_id)


class BackupResultTests(unittest.TestCase):
    def run_backup(self, targets, existing, *, ok=True, lang=None):
        events = []
        module = SimpleNamespace(backup_targets=lambda: list(targets),
                                 backup_database_files=lambda: events.append("copy") or ok)
        with patch.dict(sys.modules, {"database_backup": module}), \
                patch.object(backup, "ensure_repo_on_path", lambda: None), \
                patch.object(backup, "stop_server", side_effect=lambda log: events.append("stop server")), \
                patch.object(backup, "capture_stdout", return_value=nullcontext()), \
                patch.object(backup.os.path, "exists", side_effect=lambda path: path in existing):
            return events, backup.run_backup(_job(lang), {})

    def test_nothing_to_back_up_is_an_error_and_touches_nothing(self):
        events = []
        module = SimpleNamespace(backup_targets=lambda: ["serverdata.db", "userdata.db"],
                                 backup_database_files=lambda: events.append("copy") or True)
        with patch.dict(sys.modules, {"database_backup": module}), \
                patch.object(backup, "ensure_repo_on_path", lambda: None), \
                patch.object(backup, "stop_server", side_effect=lambda log: events.append("stop server")), \
                patch.object(backup.os.path, "exists", return_value=False):
            with self.assertRaises(RuntimeError) as raised:
                backup.run_backup(_job("ko"), {})
        self.assertEqual(events, [])  # no server stop, no empty dated folder
        self.assertIn("아무것도 백업되지 않았습니다", str(raised.exception))

    def test_complete_backup_names_the_next_step(self):
        events, result = self.run_backup(["a.db", "b.db"], {"a.db", "b.db"})
        self.assertEqual(events, ["stop server", "copy"])
        self.assertEqual(result, backup.BACKUP_DONE)
        self.assertIn("start it again", result)

    def test_partial_backup_says_how_many_files_are_missing(self):
        _, result = self.run_backup(["a.db", "b.db", "c.db"], {"a.db"}, lang="ko")
        self.assertIn("2개", result)
        self.assertIn("백업에 들어가지 않았습니다", result)

    def test_failed_backup_is_translated(self):
        with self.assertRaises(RuntimeError) as raised:
            self.run_backup(["a.db"], {"a.db"}, ok=False, lang="ja")
        self.assertIn("バックアップできませんでした", str(raised.exception))

    def test_summary_says_where_the_backup_was_saved(self):
        lines = []
        job = SimpleNamespace(log=lines.append, progress=lambda done, total: None, lang="ko")

        def copy():
            print("Files backed up: 1")
            print("Backup location: backup_db/2026-12-23_02-07-28")
            return True
        module = SimpleNamespace(backup_targets=lambda: ["a.db"], backup_database_files=copy)
        with patch.dict(sys.modules, {"database_backup": module}), \
                patch.object(backup, "ensure_repo_on_path", lambda: None), \
                patch.object(backup, "stop_server", lambda log: None), \
                patch.object(backup.os.path, "exists", return_value=True):
            result = backup.run_backup(job, {})
        self.assertEqual(result, "저장한 곳: backup_db/2026-12-23_02-07-28. "
                                 "백업을 마쳤습니다. 서버가 멈춰 있으면 다시 시작해 주세요.")
        self.assertEqual(lines, ["Files backed up: 1", "Backup location: backup_db/2026-12-23_02-07-28"])
        self.assertIn('print(f"Backup location: {backup_folder}")',
                      (ROOT / "database_backup.py").read_text(encoding="utf-8"))

    def test_log_lines_carry_no_korean_counter(self):
        source = (ROOT / "database_backup.py").read_text(encoding="utf-8")
        self.assertIn('print(f"Files backed up: {len(backed_up_files)}")', source)
        self.assertIn('print(f"Files missing: {len(missing_files)}")', source)


class RestoreResultTests(unittest.TestCase):
    def run_restore(self, outcome, lang=None, *, state_before=True):
        with tempfile.TemporaryDirectory() as root:
            before = os.path.join(root, "2026-12-23_02-07-28_pre_restore")
            os.makedirs(before)
            if state_before:
                Path(before, "userdata.db.lz4").write_bytes(b"saved")
            module = SimpleNamespace(list_backup_folders=lambda: ["/synthetic-backup"],
                                     restore_from_backup=lambda path: dict(
                                         {"restored": [], "skipped": [], "failed": [],
                                          "pre_backup_path": before}, **outcome))
            updater = SimpleNamespace(request_rebase=lambda root, reason: None)
            with patch.object(restore, "_module", return_value=module), \
                    patch.object(restore, "stop_server", lambda log: None), \
                    patch.object(restore, "capture_stdout", return_value=nullcontext()), \
                    patch.dict(sys.modules, {"payload_db_upgrade": updater}):
                return restore.run_restore(_job(lang), {"backup": "/synthetic-backup"})

    def test_an_empty_automatic_backup_is_not_offered_as_the_way_back(self):
        with self.assertRaises(RuntimeError) as raised:
            self.run_restore({"failed": ["userdata.db (lz4 module missing)"]}, state_before=False)
        self.assertNotIn("_pre_restore", str(raised.exception))
        self.assertIn("Choose another backup", str(raised.exception))
        self.assertEqual(self.run_restore({"restored": ["userdata.db"]}, state_before=False),
                         restore.RESTORE_DONE_NO_BEFORE)

    def test_failed_file_ends_the_job_as_an_error(self):
        with self.assertRaises(RuntimeError) as raised:
            self.run_restore({"restored": ["serverdata.db"], "failed": ["userdata.db (LZ4F_decompress failed)"]}, "ko")
        message = str(raised.exception)
        self.assertIn("복원을 끝내지 못했습니다", message)
        self.assertIn("userdata.db", message)
        self.assertIn("2026-12-23_02-07-28_pre_restore", message)  # the way back

    def test_empty_backup_ends_the_job_as_an_error(self):
        with self.assertRaises(RuntimeError) as raised:
            self.run_restore({})
        self.assertEqual(str(raised.exception), restore.RESTORE_EMPTY)

    def test_identical_files_are_a_finished_restore(self):
        result = self.run_restore({"skipped": ["userdata.db"]})
        self.assertIn("Restore finished", result)

    def test_finished_restore_names_the_saved_state_and_the_next_step(self):
        result = self.run_restore({"restored": ["userdata.db"]}, "ko")
        self.assertIn("복원을 마쳤습니다", result)
        self.assertIn("2026-12-23_02-07-28_pre_restore", result)
        self.assertIn("타이틀 화면", result)


class RestoreListTests(unittest.TestCase):
    def options(self, lang):
        with tempfile.TemporaryDirectory() as root:
            folders = []
            for name, files in (("2026-12-23_02-07-28_pre_restore-2", {"userdata.db.lz4": 1048576}),
                                ("2026-12-23_01-56-25", {"userdata.db": 2097152, ".manifest": 5,
                                                         "assets/db/gl/masterdata.db.lz4": 1048576}),
                                ("2026-12-21_00-00-00", {}),
                                ("my old copy", {"serverdata.db": 10})):
                folder = os.path.join(root, name)
                os.makedirs(folder)
                folders.append(folder)
                for relative, size in files.items():
                    path = os.path.join(folder, relative)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "wb") as handle:
                        handle.write(b"\0" * size)
            module = SimpleNamespace(list_backup_folders=lambda: list(folders))
            with patch.object(restore, "_module", return_value=module):
                return folders, restore.restore_options({"lang": lang})

    def test_labels_say_when_how_much_and_which_are_automatic(self):
        folders, options = self.options("ko")
        self.assertEqual([option["value"] for option in options], [folders[0], folders[1], folders[3]])
        self.assertEqual(options[0]["label"], "2026-12-23 02:07:28 · 복원 직전 자동 저장 · 파일 1개 · 1.0 MB")
        self.assertEqual(options[1]["label"], "2026-12-23 01:56:25 · 파일 2개 · 3.0 MB")
        self.assertTrue(options[2]["label"].startswith("my old copy · "))
        for option in options:
            self.assertNotIn("termux", option["label"])

    def test_labels_in_english_and_japanese(self):
        _, english = self.options("en")
        _, japanese = self.options("ja")
        self.assertEqual(english[0]["label"],
                         "2026-12-23 02:07:28 · saved automatically just before a restore · 1 files · 1.0 MB")
        self.assertIn("復元の直前に自動保存", japanese[0]["label"])


class ToolDefinitionTests(unittest.TestCase):
    def test_risky_tools_ask_first_through_the_confirm_contract(self):
        for tool_id in ("restore", "dictionary_swap", "clear_packs"):
            with self.subTest(tool=tool_id):
                confirm = _tool(tool_id).get("confirm")
                self.assertIsInstance(confirm, dict)
                self.assertEqual(sorted(confirm), ["button", "text", "title"])
                for text in confirm.values():
                    for lang in ("ko", "ja"):
                        self.assertNotEqual(i18n.tr(text, lang), text, (tool_id, lang, text))

    def test_backup_tool_itself_does_not_ask(self):
        self.assertNotIn("confirm", _tool("backup"))

    def test_descriptions_are_translated_and_say_what_is_not_in_a_backup(self):
        for tool_id in ("backup", "restore", "dictionary_swap", "clear_packs"):
            english = _tool(tool_id)["description"]
            for lang in ("ko", "ja"):
                with self.subTest(tool=tool_id, lang=lang):
                    self.assertNotEqual(_tool(tool_id, lang)["description"], english)
        self.assertIn("game notices", _tool("backup")["description"])
        self.assertIn("게임 공지", _tool("backup", "ko")["description"])
        self.assertIn("게임 공지", _tool("restore", "ko")["description"])
        self.assertNotIn("sukusta/packs", _tool("clear_packs")["description"])

    def test_game_quality_description_has_no_database_wording(self):
        self.assertNotIn("database", _tool("game_quality")["description"])
        for lang in ("ko", "ja"):
            self.assertNotEqual(_tool("game_quality", lang)["description"], _tool("game_quality")["description"])
        page = (ROOT / "adminui/web/ui/game-quality.js").read_text(encoding="utf-8")
        self.assertIn('id = "game-quality-reset-dialog"', page)  # the reset asks first, in the page
        self.assertNotIn('" / quality_mode"', page)
        self.assertNotIn('T("Recovery record: ") + result.backup', page)

    def test_dictionary_swap_no_longer_points_to_a_ja_choice(self):
        tool = _tool("dictionary_swap", "ko")
        self.assertNotIn("ja", tool["description"])
        self.assertIn("데이터베이스 백업", tool["description"])
        language = next(field for field in tool["fields"] if field["name"] == "language")
        self.assertEqual([option["value"] for option in language["options"]], ["en", "ko", "zh", "th"])
        self.assertEqual([option["label"] for option in language["options"]], ["English", "한국어", "中文", "ไทย"])

    def test_dictionary_swap_summary_is_honest_and_translated(self):
        run = registry.get_tool("dictionary_swap")["run"]
        with patch.object(registry, "run_dictionary", return_value="(Swap back to ja to revert.)") as inner:
            result = run(_job("ko"), {"language": "ko"})
        inner.assert_called_once()
        self.assertEqual(result, "글자를 바꿨습니다. 서버가 멈춰 있으면 다시 시작해 주세요.")

    def test_costume_clone_mask_choices_are_translated(self):
        mask = next(field for field in _tool("costume_clone", "ko")["fields"] if field["name"] == "mask")
        self.assertEqual(mask["default"], "1")
        self.assertEqual(mask["options"], [{"value": "1", "label": "리나 보드를 쓴 모습"},
                                           {"value": "2", "label": "맨얼굴"}])
        japanese = next(field for field in _tool("costume_clone", "ja")["fields"] if field["name"] == "mask")
        self.assertEqual([option["label"] for option in japanese["options"]], ["璃奈ちゃんボードあり", "素顔"])


if __name__ == "__main__":
    unittest.main()
