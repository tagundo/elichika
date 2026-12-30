"""Wording of the admin panel in Korean and Japanese: nothing left in English, one word per thing.

Runs with the standard library only, with modtools/ present or absent.
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import character_names  # noqa: E402
from adminui import i18n  # noqa: E402
from adminui.tools import registry  # noqa: E402
from adminui.tools.costume_clone import character_choices  # noqa: E402

# Names that are the same in every language: platforms, game regions, the language codes of the dictionary tool
# and the languages it offers, each written in its own language.
SAME_IN_EVERY_LANGUAGE = {"Android", "iOS", "GL", "JP", "en", "ko", "ja", "th", "zh", "English", "한국어", "ไทย", "中文", "日本語"}
TOOL_KEYS = ("label", "description", "run_label")
FIELD_KEYS = ("label", "help", "search", "empty", "advanced")


def tool_texts(tools):
    """[(where, text)] of every tool name, description, button, field label, help and option label, in a fixed order."""
    found = []
    for tool in tools:
        for key in TOOL_KEYS:
            if tool.get(key):
                found.append((tool["id"] + "." + key, tool[key]))
        for field in tool.get("fields", []):
            where = tool["id"] + "." + field["name"]
            for key in FIELD_KEYS:
                if field.get(key):
                    found.append((where + "." + key, field[key]))
            for option in field.get("options") or []:
                label = option.get("label", "") if isinstance(option, dict) else option
                if label:
                    found.append((where + ".option", label))
    return found


class ToolTextsAreTranslated(unittest.TestCase):
    def test_every_tool_text_has_korean_and_japanese(self):
        english = tool_texts(registry.public_tools("en"))
        self.assertGreater(len(english), 100)
        for lang in ("ko", "ja"):
            translated = tool_texts(registry.public_tools(lang))
            self.assertEqual([where for where, _ in translated], [where for where, _ in english])
            left = sorted({(where, text) for (where, text), (_, shown) in zip(english, translated)
                           if shown == text and text not in SAME_IN_EVERY_LANGUAGE})
            self.assertEqual(left, [], f"shown in English in the {lang} panel")

    def test_character_pickers_show_the_names_of_the_language(self):
        labels = [choice["label"] for choice in character_choices()]
        self.assertEqual(len(labels), len(character_names.CHARACTERS))
        for label in labels:
            number = label.split(" — ")[0]
            for lang in ("ko", "ja"):
                shown = i18n.tr(label, lang)
                self.assertNotEqual(shown, label, lang)
                self.assertTrue(shown.startswith(number + " — "), shown)
        self.assertEqual(i18n.tr("1 — Honoka Kousaka", "ko"), "1 — 코사카 호노카")
        self.assertEqual(i18n.tr("209 — Rina Tennoji", "ja"), "209 — 天王寺璃奈")
        self.assertEqual(i18n.tr("1 — Honoka Kousaka", "en"), "1 — Honoka Kousaka")

    def test_rina_face_options_keep_the_number_the_tool_reads(self):
        for source in ("1 (with mask)", "2 (no mask)"):
            for lang in ("ko", "ja"):
                self.assertEqual(i18n.tr(source, lang)[:1], source[:1])  # costume_clone reads the first character


class OneWordPerThing(unittest.TestCase):
    def test_the_timeline_note_names_the_tool_that_puts_the_original_back(self):
        note = ("This timeline was not made with MV Studio, so only its structure was checked, not its values. "
                "Restore MV timeline puts the original back.")
        for language in ("en", "ko", "ja"):
            self.assertIn(i18n.tr(registry.get_tool("restore_mv_timeline")["label"], language), i18n.tr(note, language))

    def test_korean_uses_one_word_for_costume_clone_and_user(self):
        for source, text in i18n.all_strings("ko").items():
            for word in ("코스튬", "클론", "유저"):
                self.assertNotIn(word, text, source)

    def test_removing_is_one_word_in_korean(self):
        self.assertEqual(i18n.tr("Remove", "ko"), "삭제")
        for source, text in i18n.all_strings("ko").items():
            self.assertNotIn("제거", text, source)

    def test_a_sifac_stage_is_one_word_in_korean(self):
        for source, text in i18n.all_strings("ko").items():
            self.assertNotIn("SIFAC 스테이지", text, source)

    def test_tool_names_are_one_word_per_thing(self):
        names = {tool["id"]: tool["label"] for tool in registry.public_tools("ko")}
        self.assertEqual(names["install_costume"], "의상 설치 (zip)")
        self.assertEqual(names["costume_clone"], "의상 복제")
        self.assertEqual(names["clone_delete"], "복제 의상 삭제")
        self.assertEqual(names["costume_delete"], "의상 삭제")

    def test_tool_names_have_no_technical_words(self):
        for lang, words in (("ko", ("CDN", "DB", "임포트", "복호화", "캐시", "클라이언트")),
                            ("ja", ("CDN", "DB", "インポート", "復号", "キャッシュ", "クライアント"))):
            for tool in registry.public_tools(lang):
                for word in words:
                    self.assertNotIn(word, tool["label"], tool["id"])

    def test_the_asset_tools_and_this_page_have_one_name(self):
        for text in i18n.all_strings("ko").values():
            self.assertNotIn("에셋 편집툴", text)
            self.assertNotIn("데이터베이스 관리", text)
        for text in i18n.all_strings("ja").values():
            self.assertNotIn("データベース管理", text)
        self.assertNotIn("reimport", i18n.tr(
            "After restoring, load the costume again through 3D Model → Game assets. Reimporting an already extracted "
            "file only reopens that copy. Restart the game/server to refresh its cache.", "ko"))


    def test_official_costume_download_does_not_say_cdn_or_db(self):
        sources = [source for source in i18n._COSTUME_CDN_STRINGS if "CDN" in source or "database mapping" in source]
        sources += ["Download missing packs from CDN", "Clear Pack Cache", "Database rows: "]
        self.assertGreater(len(sources), 8)
        for source in sources:
            for lang in ("ko", "ja"):
                shown = i18n.tr(source, lang)
                self.assertNotIn("CDN", shown, source)
                self.assertNotIn("DB", shown, source)


class PlainHelpForBackupAndServer(unittest.TestCase):
    def test_checkboxes_say_what_happens_to_the_game(self):
        stop = i18n.tr("Stop the elichika server first", "ko")
        self.assertIn("서버 중지", stop)
        self.assertIn("게임에 접속할 수 없습니다", i18n.tr(
            "Recommended: these tools modify the server's database files.", "ko"))
        self.assertIn("ゲームに接続できません", i18n.tr(
            "Recommended: these tools modify the server's database files.", "ja"))
        for source in ("Back up the database first", "Back up databases first"):
            self.assertNotIn("DB", i18n.tr(source, "ko"))
            self.assertNotIn("DB", i18n.tr(source, "ja"))

    def test_result_line_says_to_start_the_server_and_the_game_again(self):
        for source in ("restart the server to apply.", "server restarted."):
            self.assertIn("게임을 다시 실행하면", i18n.tr(source, "ko"))
            self.assertIn("ゲームを起動し直すと", i18n.tr(source, "ja"))
        self.assertIn("서버를 다시 시작해 주세요", i18n.tr("server remains stopped.", "ko"))
        self.assertEqual(i18n.tr("server remains stopped.", "en"), "server remains stopped.")


if __name__ == "__main__":
    unittest.main()
