"""Text checks for the iOS management page and host (interface review).

Plain reading of the shipped files: no browser, no device, no game data.
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PYTHON = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(PYTHON))
WEB = os.path.join(PYTHON, "elichika_ios", "web")
STRING = r'"((?:[^"\\]|\\.)*)"'


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


def words():
    source = read(WEB, "management.js")
    block = source[source.index("var WORDS = {"):source.index("\n  };")]
    return {key: (en, ko, ja) for key, en, ko, ja in
            re.findall(r"(\w+):\[" + STRING + "," + STRING + "," + STRING + r"\]", block)}


def table(name):
    line = next(line for line in read(WEB, "management.js").splitlines() if line.startswith("  var " + name + " = {"))
    pairs = re.findall(r'(?:' + STRING + r'|(\w+)):"(\w+)"', line)
    return {quoted or bare: key for quoted, bare, key in pairs}


def job_sentences():
    lines = read(PYTHON, "elichika_ios", "management.py").splitlines()
    found = set()
    for index, line in enumerate(lines):
        if not re.search(r'message=|"message":|\["message"\] =', line):
            continue
        text = line + (lines[index + 1] if line.rstrip().endswith("(") else "")
        found.update(value for value in re.findall(STRING, text) if re.match(r"[A-Z].*\.$", value))
    return found


class ManagementPageText(unittest.TestCase):
    def test_touch_controls_are_at_least_44px(self):
        css = read(WEB, "management.css")
        block = css[css.index("@media(pointer:coarse){"):]
        self.assertIn("button,select,input:not([type=checkbox]){min-height:44px}", block)
        self.assertIn(".inline{min-height:44px}", block)
        self.assertIn("min-height:44px", block.split("#legacy-server-admin{", 1)[1])
        self.assertNotIn("summary{display:flex", css, "WebKit drops the disclosure triangle of a flex summary")
        self.assertIn(".advanced summary{padding-block:13px;min-height:44px;box-sizing:border-box}", block,
                      "English text is shorter than Korean: padding alone leaves the line 42px tall")
        self.assertIn(".tabs button{min-width:44px;flex-shrink:0}", block,
                      "a two-letter tab is 44px wide; without flex-shrink:0 a min-width lets the tab row squeeze its labels")

    def test_every_job_sentence_of_the_backend_is_translated(self):
        sentences, known, texts = job_sentences(), table("JOB_MESSAGES"), words()
        self.assertGreaterEqual(len(sentences), 10, "the scan of management.py found too little")
        for sentence in sorted(sentences):
            self.assertIn(sentence, known, "management.js JOB_MESSAGES has no entry for: " + sentence)
        for sentence, key in known.items():
            self.assertIn(sentence, sentences, "JOB_MESSAGES entry is no longer sent by management.py: " + sentence)
            self.assertTrue(all(texts[key]), key)
            self.assertNotEqual(texts[key][1], texts[key][0], key)
            self.assertNotEqual(texts[key][2], texts[key][0], key)
        self.assertIn('message="Running " + action + "…"', read(PYTHON, "elichika_ios", "management.py"))
        self.assertIn("/^Running .+…$/", read(WEB, "management.js"))

    def test_known_refusals_have_a_plain_sentence(self):
        codes, texts, backend = table("ERROR_CODES"), words(), read(PYTHON, "elichika_ios", "management.py")
        for code in ("BUSY", "NOT_CANCELLABLE", "NO_ACTIVE_JOB", "CLOSED"):
            self.assertIn(code, codes)
        for code, key in codes.items():
            self.assertIn('ManagementError("' + code + '"', backend, code)
            for sentence in texts[key]:
                self.assertNotIn(code, sentence, "the code must stay out of the sentence")

    def test_names_shared_with_the_other_apps(self):
        texts = words()
        self.assertEqual(texts["quickGuide"], ("Guide", "사용 안내", "ガイド"))
        self.assertEqual(texts["start"], ("Start server", "서버 시작", "サーバー開始"))
        self.assertEqual(texts["reset"][1], "서버·계정 초기화")
        self.assertEqual(texts["resetFinal"], ("Reset everything", "전부 초기화", "すべて初期化"))
        self.assertEqual(texts["downloadMissing"], ("Download missing game files", "누락 게임 파일 받기", "不足ゲームファイルを取得"))
        self.assertEqual(texts["repairTraining"][0], "Fix training trees")
        self.assertEqual(texts["firstSteps"], ("First-time setup steps", "처음 설치 순서", "はじめての設定手順"))

    def test_no_bare_db_in_page_texts(self):
        for key, (_en, ko, ja) in words().items():
            for sentence in (ko, ja):
                self.assertIsNone(re.search(r"(?<![A-Za-z.])DB(?![A-Za-z])", sentence), key + ": " + sentence)

    def test_korean_texts_use_the_shared_words(self):
        for key, (_en, ko, _ja) in words().items():
            for word in ("코스튬", "클론", "제거", "유저", "스테이지"):
                self.assertNotIn(word, ko, key)

    def test_backup_hint_names_the_real_buttons(self):
        texts = words()
        for key in ("advancedHelp", "resetWarning"):
            self.assertIn("‘서버 콘텐츠’의 ‘데이터베이스 백업’", texts[key][1])
            self.assertIn("‘계정’ 화면의 ‘계정 백업 내보내기 (.db)’", texts[key][1])
        panel, account = os.path.join(ROOT, "adminui", "i18n.py"), os.path.join(ROOT, "webui", "native_local.js")
        if os.path.isfile(panel):
            self.assertIn('"Backup Database": "데이터베이스 백업"', read(panel))
            self.assertIn('"Backup Database": "データベースのバックアップ"', read(panel))
        if os.path.isfile(account):
            self.assertIn("'계정 백업 내보내기 (.db)'", read(account))
            self.assertIn("'アカウントのバックアップを保存 (.db)'", read(account))
        for key in ("advancedHelp", "resetWarning"):
            self.assertIn("「サーバーコンテンツ」の「データベースのバックアップ」", texts[key][2])
            self.assertIn("「アカウント」画面の「アカウントのバックアップを保存 (.db)」", texts[key][2])

    def test_help_starts_with_the_first_time_steps(self):
        html = read(WEB, "management.html")
        help_view = html[html.index('<section data-view="help"'):]
        order = [help_view.index(marker) for marker in
                 ('data-t="firstSteps"', "<ol", 'data-t="step1"', 'data-t="step2"', 'data-t="step3"', 'data-t="step4"', "</ol>", 'data-t="quickGuide"')]
        self.assertEqual(order, sorted(order))
        self.assertNotRegex(words()["step4"][1], r"\d", "the hold time is a setting: do not name seconds")

    def test_job_card_offers_the_start_button(self):
        html, script = read(WEB, "management.html"), read(WEB, "management.js")
        card = html[html.index('id="job-card"'):html.index('<section data-view="home">')]
        self.assertIn('id="job-start" data-t="start" hidden', card)
        self.assertIn('id="server-error-help"', html)
        self.assertIn('"doneStartServer"].indexOf(key)', script)


class HostText(unittest.TestCase):
    def setUp(self):
        self.host = read(ROOT, "ios", "native", "ElichikaHost.mm")

    def test_retry_button_and_the_sentence_that_names_it_agree(self):
        self.assertNotIn("설정 다시 시도", self.host)
        self.assertEqual(self.host.count('@"준비 다시 시도"'), 2)
        self.assertIn("'준비 다시 시도'", read(PYTHON, "elichika_ios", "listeners.py"))

    def test_asset_folder_buttons_use_the_page_names(self):
        texts = words()
        self.assertEqual(self.host.count('@"' + texts["defaultLibrary"][1] + '"'), 2)
        self.assertEqual(self.host.count('@"' + texts["defaultLibrary"][2] + '"'), 2)
        self.assertEqual(self.host.count('@"에셋 보관 폴더 다시 선택"'), 2)

    def test_game_settings_alert_says_how_to_open_the_game(self):
        self.assertIn('ELButtonText(@"Game",@"게임으로",@"ゲームへ")', self.host)
        self.assertIn("오른쪽 위 ‘게임으로’를 눌러 게임을 연 다음 다시 시도하세요.", self.host)
        self.assertNotIn("클라이언트의 설정 초기화", self.host)


if __name__ == "__main__":
    unittest.main()
