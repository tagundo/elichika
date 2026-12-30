"""Android app texts and small behaviours fixed in the interface review.

Reads the resource files and Kotlin sources only: nothing here needs a phone or a compiler.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / 'android/app/src/main'
KOTLIN = APP / 'java/com/tagundo/elichika'
LANGUAGES = ('values', 'values-ko', 'values-ja')
FILES = ('strings.xml', 'strings_connection.xml')


def texts(folder, file):
    return {item.get('name'): item.text or '' for item in ET.parse(APP / 'res' / folder / file).getroot()
            if item.tag == 'string'}


def all_texts(folder):
    merged = {}
    for file in FILES:
        merged.update(texts(folder, file))
    return merged


def untranslated():
    names = set()
    for file in FILES:
        for item in ET.parse(APP / 'res' / 'values' / file).getroot():
            if item.get('translatable') == 'false':
                names.add(item.get('name'))
    return names


def source(name):
    return (KOTLIN / name).read_text(encoding='utf-8')


def actions():
    return json.loads((APP / 'assets/actions.json').read_text(encoding='utf-8'))['actions']


class Texts(unittest.TestCase):
    def test_every_language_has_every_text_with_the_same_placeholders(self):
        fixed = untranslated()
        for file in FILES:
            english = texts('values', file)
            for folder in LANGUAGES[1:]:
                translated = texts(folder, file)
                # app_name is the same word everywhere and lives only in the default file.
                self.assertEqual(set(english) - fixed - {'app_name'}, set(translated), f'{folder}/{file}')
                for name, text in translated.items():
                    self.assertTrue(text.strip(), f'{folder}/{name}')
                    self.assertEqual(sorted(re.findall(r'%\d\$[sd]', english[name])),
                                     sorted(re.findall(r'%\d\$[sd]', text)), f'{folder}/{name}')

    def test_every_console_button_has_its_label_in_every_language(self):
        for folder in LANGUAGES:
            names = all_texts(folder)
            for action in actions():
                self.assertTrue(action.get('label'), action['id'])
                label = action['label_id']
                if folder != 'values' and label in untranslated():
                    continue
                self.assertTrue(names.get(label, '').strip(), f'{folder}: {label}')
            for group in {a['group'] for a in actions() if a.get('group')}:
                self.assertTrue(names.get(group, '').strip(), f'{folder}: {group}')

    def test_the_names_are_the_shared_ones(self):
        expected = {
            'tab_user': ('Accounts', '계정', 'アカウント'),
            'tab_webui': ('Server settings', '서버 설정', 'サーバー設定'),
            'tab_dev': ('Server content', '서버 콘텐츠', 'サーバーコンテンツ'),
            'tab_mod': ('Asset editing tools', '에셋 편집 도구', 'アセット編集ツール'),
            'settings_title': ('App settings', '앱 설정', 'アプリ設定'),
            'act_settings': ('App settings ⚙', '앱 설정 ⚙', 'アプリ設定 ⚙'),
            'act_guide': ('Guide ❓', '사용 안내 ❓', 'ガイド ❓'),
            'grp_general': ('Settings & Help', '설정 및 도움말', '設定とヘルプ'),
            'start_server': ('Start server', '서버 시작', 'サーバー開始'),
            'stop_server': ('Stop server', '서버 중지', 'サーバー停止'),
            'reset_server_title': ('Reset server and accounts', '서버·계정 초기화', 'サーバーとアカウントを初期化'),
            'act_reset_server': ('Reset server and accounts ⚠', '서버·계정 초기화 ⚠', 'サーバーとアカウントを初期化 ⚠'),
            'reset_server_go': ('Reset everything', '전부 초기화', 'すべて初期化'),
            'act_download_archive': ('Download missing game files (archive.org)', '누락 게임 파일 받기 (archive.org)',
                                     '不足ゲームファイルを取得 (archive.org)'),
            'act_download_packs': ('Download missing game files (choose source)…', '누락 게임 파일 받기 (출처 선택)…',
                                   '不足ゲームファイルを取得（取得元を選択）…'),
            'act_setup_steps': ('First-time setup steps', '처음 설치 순서', 'はじめての設定手順'),
        }
        for index, folder in enumerate(LANGUAGES):
            names = all_texts(folder)
            for name, values in expected.items():
                self.assertEqual(names[name], values[index], f'{folder}/{name}')
            # The button in the connection window and the console button it presses share the name.
            self.assertTrue(names['act_download_packs'].startswith(names['conn_fix_get_files']), folder)
            self.assertTrue(names['act_download_archive'].startswith(names['conn_fix_get_files']), folder)
        korean = all_texts('values-ko')
        self.assertIn('SIFAC 무대', korean['act_download_sifac_stages'])
        self.assertTrue(korean['act_connection_help'].startswith('연결 문제 찾기'))
        by_id = {a['id']: a['label'] for a in actions()}
        english = all_texts('values')
        for action, name in (('download_archive', 'act_download_archive'), ('download_packs', 'act_download_packs')):
            self.assertEqual(by_id[action], english[name])
        self.assertEqual(by_id['reset_server'], english['reset_server_title'])

    def test_korean_has_no_second_name_for_the_same_thing(self):
        for file in FILES:
            for name, text in texts('values-ko', file).items():
                for word in ('코스튬', '유저 관리', '유저', '스테이지', '에셋 편집툴', '클론'):
                    self.assertNotIn(word, text, f'values-ko/{file}/{name}')
        # The reset button names the bigger loss, in every language.
        for folder, word in zip(LANGUAGES, ('accounts', '계정', 'アカウント')):
            self.assertIn(word, all_texts(folder)['act_reset_server'], folder)

    def test_the_running_state_does_not_send_the_user_to_an_address(self):
        for folder in LANGUAGES:
            names = all_texts(folder)
            for name in ('status_running', 'notif_text', 'status_server_start_failed', 'status_preparation_failed'):
                self.assertNotRegex(names[name], r'\d+\.\d+\.\d+\.\d+', f'{folder}/{name}')
            # The two failure texts name the button that explains the failure, and where it is.
            button = names['act_connection_help'].split(' (')[0].split('（')[0]
            for name in ('status_server_start_failed', 'status_preparation_failed'):
                self.assertIn(button, names[name], f'{folder}/{name}')
                self.assertIn(names['tab_console'], names[name], f'{folder}/{name}')

    def test_the_guide_quotes_names_that_exist(self):
        for folder in LANGUAGES:
            names = all_texts(folder)
            names.setdefault('tab_mv', all_texts('values')['tab_mv'])
            guide = names['guide_body']
            self.assertNotRegex(guide, r'\d+\.\d+\.\d+\.\d+', folder)
            for name in ('act_setup_steps', 'start_server', 'grp_downloads', 'act_download_archive', 'tab_user',
                         'tab_webui', 'tab_dev', 'tab_mod', 'tab_model', 'tab_mv'):
                self.assertIn(names[name], guide, f'{folder}: {name}')
            self.assertIn(names['act_download_packs'].rstrip('…'), guide, folder)
            self.assertIn(names['act_connection_help'].split(' (')[0].split('（')[0], guide, folder)
            # The word the header shows when the server is on.
            on = re.match(r'● (\S+)', names['status_running']).group(1)
            self.assertIn(on, guide, folder)


class Order(unittest.TestCase):
    def test_tabs_and_mod_pages_follow_the_other_apps(self):
        activity = source('MainActivity.kt')
        tabs = re.findall(r'^\s+Tab\(("[\w-]+"|TAB_\w+),', activity, re.M)
        self.assertEqual(tabs[:4], ['TAB_CONSOLE', '"account"', '"server"', '"server-content"'])
        ids = [a['id'] for a in actions()]
        self.assertLess(ids.index('ayakamods'), ids.index('gamebanana'))
        device_test = (ROOT / 'android/app/src/androidTest/java/com/tagundo/elichika/HeaderLayoutNativeQa.kt').read_text(
            encoding='utf-8')
        self.assertIn('listOf(R.string.tab_console, R.string.tab_user, R.string.tab_webui,', device_test)


class Jobs(unittest.TestCase):
    def test_progress_only_has_its_own_two_confirmations_and_command(self):
        action, = [item for item in actions() if item['id'] == 'reset_progress']
        self.assertEqual(action['type'], 'reset_progress')
        self.assertTrue(action['advanced'])
        activity = source('MainActivity.kt')
        self.assertIn('"reset_progress" -> if (!busyNotice()) confirmResetProgress()', activity)
        body = activity.split('private fun confirmResetProgress() {', 1)[1].split('\n    }', 1)[0]
        self.assertEqual(body.count('.setNegativeButton(R.string.cancel, null)'), 2)
        self.assertEqual(body.count('.setPositiveButton('), 2)
        self.assertEqual(body.count('ServerService.'), 1)
        first, final = body.split('.setPositiveButton(R.string.act_reset_progress)')
        self.assertIn('R.string.reset_progress_warning', first)
        self.assertIn('R.string.reset_progress_final', first)
        self.assertIn('if (!busyNotice()) ServerService.runAction(this, listOf("reset_accounts"), true)', final)
        for folder in LANGUAGES:
            names = all_texts(folder)
            self.assertNotEqual(names['act_reset_progress'], names['act_reset_server'])
            self.assertNotEqual(names['reset_progress_warning'], names['reset_progress_final'])

    def test_a_failed_or_stopped_job_is_not_reported_as_done(self):
        service = source('ServerService.kt')
        # The two "finished" lines are written only by the function that looks at the exit code.
        self.assertEqual(service.count('R.string.log_action_done'), 1)
        self.assertEqual(service.count('R.string.log_reset_done'), 1)
        self.assertIn('reportJobEnd(code, R.string.log_action_done, R.string.log_action_failed)', service)
        self.assertIn('reportJobEnd(code, R.string.log_reset_done, R.string.log_reset_failed_code)', service)
        body = service.split('private fun reportJobEnd(', 1)[1].split('\n    }\n', 1)[0]
        self.assertIn('when (JobEnd.of(stopAfterMaintenance, code)) {', body)
        self.assertRegex(body, r'JobEnd\.STOPPED -> Bus\.log\(getString\(R\.string\.log_action_stopped\)\)')
        self.assertRegex(body, r'JobEnd\.DONE -> \{ Bus\.log\(getString\(done, code\)\); [^\n]*R\.string\.toast_action_done')
        self.assertRegex(body, r'JobEnd\.FAILED -> \{ Bus\.log\(getString\(failed, code\)\); [^\n]*R\.string\.toast_action_failed')
        for folder in LANGUAGES:
            names = all_texts(folder)
            for name in ('log_action_done', 'log_action_failed', 'log_action_stopped'):
                self.assertTrue(names[name].startswith('[action] '), f'{folder}/{name}')
            for name in ('log_reset_done', 'log_reset_failed_code'):
                self.assertTrue(names[name].startswith('[reset] '), f'{folder}/{name}')
        for name in ('log_action_done', 'log_reset_done', 'toast_action_done'):
            self.assertNotIn('완료', all_texts('values-ko')[name], name)
            self.assertNotIn('完了', all_texts('values-ja')[name], name)
            self.assertNotRegex(all_texts('values')[name], r'\bdone\b', name)

    def test_job_end_decisions(self):
        configured = os.environ.get('KOTLIN_UPGRADE_QA_TOOLS')
        if not configured:
            self.skipTest('Kotlin host compiler not configured; Android build compiles these sources in CI')
        java = os.environ.get('KOTLIN_UPGRADE_QA_JAVA', 'java')
        jars = list(Path(configured).glob('*.jar'))
        compiler = os.pathsep.join(map(str, jars))
        runtime = os.pathsep.join(str(p) for p in jars if p.name.startswith(('kotlin-stdlib-', 'annotations-')))
        sources = [KOTLIN / 'JobEnd.kt', ROOT / 'tests/kotlin_ui_review/JobEndChecks.kt']
        with tempfile.TemporaryDirectory(prefix='kotlin-job-end-', dir=os.environ.get('KOTLIN_UPGRADE_QA_TMP')) as directory:
            output = Path(directory) / 'checks.jar'
            compiled = subprocess.run([java, '-cp', compiler, 'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler', '-no-stdlib', '-no-reflect',
                '-jvm-target', '17', '-classpath', runtime, '-d', str(output), *map(str, sources)],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
            self.assertEqual(compiled.returncode, 0, compiled.stdout)
            checked = subprocess.run([java, '-cp', str(output) + os.pathsep + runtime, 'com.tagundo.elichika.JobEndChecksKt'],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
            self.assertEqual(checked.returncode, 0, checked.stdout)
            self.assertIn('ANDROID_JOB_END_CHECKS_PASS', checked.stdout)

    def test_a_running_job_shows_in_the_header_and_the_notification(self):
        service = source('ServerService.kt')
        self.assertEqual(service.count('maintenance = true\n        Bus.setRunning(Bus.serverRunning)'), 2)
        notification = service.split('private fun buildNotification(): Notification {', 1)[1].split('override fun onDestroy()', 1)[0]
        self.assertIn('maintenance -> getString(R.string.notif_working_text)', notification)
        self.assertIn('maintenance -> R.string.notif_working', notification)
        self.assertLess(notification.index('maintenance -> R.string.notif_working'),
                        notification.index('else -> R.string.notif_running'))
        activity = source('MainActivity.kt')
        update = activity.split('private fun updateRunning(running: Boolean) {', 1)[1].split('scheduleHeaderReflow()', 1)[0]
        self.assertIn('val working = archive == null && !running && ServerService.isBusy()', update)
        self.assertLess(update.index('working -> getString(R.string.status_working)'),
                        update.index('else -> getString(R.string.status_stopped)'))
        self.assertRegex(update, r'preparationProgress\.visibility = if \([^\n]*\bworking\b')

    def test_a_press_during_a_job_says_why_nothing_happens(self):
        activity = source('MainActivity.kt')
        notice = activity.split('private fun busyNotice(): Boolean {', 1)[1].split('\n    }\n', 1)[0]
        self.assertIn('R.string.toast_busy', notice)
        start = activity.split('private fun startServerUi() {', 1)[1].split('\n    }\n', 1)[0]
        self.assertLess(start.index('if (busyNotice()) return'), start.index('Bus.setStarting(true)'))
        self.assertIn('"binary" -> if (!busyNotice()) confirmAndRunBinary(a)', activity)
        self.assertIn('"reset_server" -> if (!busyNotice()) confirmResetServer()', activity)

    def test_the_cache_switch_and_the_advanced_jobs_ask_first(self):
        activity = source('MainActivity.kt')
        body = activity.split('private fun confirmAndRunBinary(a: JSONObject) {', 1)[1].split('\n    }\n', 1)[0]
        for name in ('confirm_cdn_off', 'confirm_cdn_on', 'confirm_rebuild_assets', 'confirm_fix_training',
                     'confirm_stops_server'):
            self.assertIn('R.string.' + name, body)
        self.assertIn('.setTitle(actionLabel(a))', body)
        self.assertNotIn('R.string.confirm_title', body)
        ids = {a['id'] for a in actions()}
        for job in re.findall(r'^\s+"(\w+)" -> (?:when|R\.string)', body, re.M):
            self.assertIn(job, ids)
        # Download dialogs keep their own questions.
        self.assertIn('if (id == "download_sifac_stages") { confirmSifacStages(a); return }', body)

    def test_small_hints(self):
        activity = source('MainActivity.kt')
        self.assertNotIn('arrayOf("CDN", "archive.org")', activity)
        self.assertIn('getString(R.string.download_source_cdn), getString(R.string.download_source_archive)', activity)
        language = activity.split('private fun showGamedataLanguageSetting() {', 1)[1].split('\n    }\n', 1)[0]
        self.assertIn('Toast.makeText(this, R.string.gamedata_saved, Toast.LENGTH_LONG).show()', language)
        # The interface-language line still ends with the web UI hint.
        self.assertIn('restart_hint', language)
        overlay = activity.split('private fun updateOfflineOverlay(forTools: Boolean) {', 1)[1].split('\n    }\n', 1)[0]
        self.assertIn('offlineProgress.visibility = if (preparing) View.VISIBLE else View.GONE', overlay)
        self.assertIn('offlineAction.visibility = View.VISIBLE', overlay)
        help_window = source('ConnectionHelp.kt')
        self.assertIn('if (setup) dialog.setCanceledOnTouchOutside(false)', help_window)
        self.assertIn('dialog.setCanceledOnTouchOutside(!setup)', help_window)
        for folder, tab in zip(LANGUAGES, ('Server content', '서버 콘텐츠', 'サーバーコンテンツ')):
            self.assertIn(tab, all_texts(folder)['setup_all_done'], folder)


if __name__ == '__main__':
    unittest.main()
