"""Checks the Android app's "Find connection problems" logic, texts and server contract."""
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

# The same shape gamecontact.go writes (see TestFileKeepsNoAccountDataAndSurvivesARestart).
RECORD = {'version': 1, 'started_at': 1, 'last_contact_at': 3, 'last_contact_path': '/static', 'last_success_at': 2, 'region': 'gl',
          'failures': [{'at': 2, 'path': '/login/login', 'status': 500, 'reason': 'account_missing', 'region': 'gl', 'count': 2},
                       {'at': 3, 'path': '/static', 'file': 'abc', 'status': 404, 'reason': 'file_missing', 'count': 1}]}


def texts(folder):
    return {item.get('name'): item.text or '' for item in ET.parse(APP / 'res' / folder / 'strings_connection.xml').getroot()}


def source(name):
    return (KOTLIN / name).read_text(encoding='utf-8')


class ConnectionTexts(unittest.TestCase):
    def test_every_language_has_every_text_with_the_same_values(self):
        english = texts('values')
        for folder in LANGUAGES:
            translated = texts(folder)
            self.assertEqual(set(english), set(translated), folder)
            for name, text in translated.items():
                self.assertTrue(text.strip(), f'{folder}/{name}')
                self.assertEqual(sorted(re.findall(r'%\d\$[sd]', english[name])), sorted(re.findall(r'%\d\$[sd]', text)), f'{folder}/{name}')

    def test_all_used_texts_exist_and_none_is_left_over(self):
        names = set(texts('values'))
        code = ''.join(source(name) for name in ('ConnectionHelp.kt', 'ConnectionDetails.kt', 'MainActivity.kt'))
        actions = (APP / 'assets/actions.json').read_text(encoding='utf-8')
        used = set(re.findall(r'R\.string\.((?:conn|setup|act_connection|act_setup)_\w+)', code))
        self.assertEqual(used - names, set())
        self.assertEqual({name for name in names if name not in used and f'"{name}"' not in actions}, set())

    def test_the_answer_is_one_plain_sentence(self):
        causes = re.findall(r'^    ([A-Z_]+)\(ConnectionFix\.', source('ConnectionCheck.kt'), re.M)
        self.assertGreater(len(causes), 30)
        jargon = re.compile(r'\bport\b|HTTP|\bAPI\b|\bCDN\b|JSON|localhost|\blog\b|\d{3}|포트|로그(?!인)|ポート|ログ(?!イン)', re.I)
        for folder in LANGUAGES:
            values = texts(folder)
            for cause in causes:
                text = values['conn_' + cause.lower()]
                self.assertEqual(len(re.findall(r'[.。]', text)), 1, f'{folder}: {text}')
                self.assertTrue(text.endswith(('.', '。')), text)
            for name, text in values.items():
                if not name.startswith('conn_d_'):
                    self.assertIsNone(jargon.search(text), f'{folder}/{name}: {text}')

    def test_console_opens_both_windows_first(self):
        actions = json.loads((APP / 'assets/actions.json').read_text(encoding='utf-8'))['actions']
        self.assertEqual([(a['id'], a['type'], a['group']) for a in actions[:2]],
                         [('connection_help', 'connection_help', 'grp_connection'), ('setup_steps', 'setup_steps', 'grp_connection')])
        activity = source('MainActivity.kt')
        for action in actions[:2]:
            self.assertIn(f'"{action["type"]}" ->', activity)
        for used in re.findall(r'host\.runAction\("(\w+)"\)', source('ConnectionHelp.kt')):
            self.assertIn(used, [a['id'] for a in actions])
        for used in re.findall(r'host\.openTab\("([\w-]+)"\)', source('ConnectionHelp.kt')):
            self.assertIn(f'Tab("{used}"', activity)


class ConnectionContract(unittest.TestCase):
    def test_app_and_server_agree_on_the_record(self):
        server = (ROOT / 'gamecontact/gamecontact.go').read_text(encoding='utf-8')
        reasons = set(re.findall(r'Reason = "(\w+)"', server))
        self.assertGreater(len(reasons), 15)
        # A server that was shutting down needs no answer of its own.
        self.assertEqual({r for r in reasons if f'"{r}"' not in source('ConnectionCheck.kt')}, {'stopping'})
        fields = set(re.findall(r'json:"(\w+)', server))
        self.assertEqual(fields, set(RECORD) | {key for row in RECORD['failures'] for key in row} | {'resolved'})
        self.assertEqual({f for f in fields if f'"{f}"' not in source('GameContact.kt')}, set())
        process = source('ServerProcess.kt')
        environment = re.search(r'Environment = "(\w+)"', server).group(1)
        self.assertIn(f'if (args.isEmpty()) pb.environment()["{environment}"]', process)
        self.assertIn(f'pb.environment().remove("{environment}")', process)

    def test_account_data_cannot_reach_the_window(self):
        details = source('ConnectionDetails.kt')
        # The only settings shown are the address and the cache switch.
        self.assertEqual(set(re.findall(r'config\?\.opt(?:String)?\("(\w+)"', details)), {'server_address', 'cdn_cache'})
        # Console text is shown only when it starts with one of the app's own tags.
        self.assertEqual(details.count('Bus.'), 1)
        self.assertIn('Bus.snapshot().lineSequence().filter { line -> own.any { line.startsWith(it) } }', details)
        for folder in ('values', 'values-ko', 'values-ja'):
            strings = {e.get('name'): e.text for e in ET.parse(APP / 'res' / folder / 'strings.xml').getroot()}
            for name in re.findall(r'R\.string\.((?:log|archive)_\w+)', details):
                tag = strings[name].split(']')[0] + ']'
                self.assertRegex(tag, r'^\[(?!GIN)[^\]]+\]$', f'{folder}/{name}')
        for name in ('ConnectionHelp.kt', 'ConnectionMemory.kt', 'ConnectionProbe.kt', 'GameContact.kt'):
            self.assertNotRegex(source(name), r'Bus\.log\((?!"\[error\] " \+ it\.javaClass)', name)

    def test_game_clients_are_visible_to_the_app(self):
        manifest = ET.parse(APP / 'AndroidManifest.xml').getroot()
        visible = {e.get('{http://schemas.android.com/apk/res/android}name') for e in manifest.findall('queries/package')}
        wanted = set(re.findall(r'"(com\.(?:klab|termux)[\w.]*)"', source('GameApps.kt')))
        self.assertEqual(visible, wanted)
        self.assertEqual(len(wanted), 3)

    def test_decisions(self):
        configured = os.environ.get('KOTLIN_UPGRADE_QA_TOOLS')
        if not configured:
            self.skipTest('Kotlin host compiler not configured; Android build compiles these sources in CI')
        java = os.environ.get('KOTLIN_UPGRADE_QA_JAVA', 'java')
        jars = list(Path(configured).glob('*.jar'))
        compiler = os.pathsep.join(map(str, jars))
        runtime = os.pathsep.join(str(p) for p in jars if p.name.startswith(('kotlin-stdlib-', 'annotations-', 'json-')))
        sources = [KOTLIN / 'ConnectionCheck.kt', KOTLIN / 'GameContact.kt', ROOT / 'tests/kotlin_connection_check/ConnectionChecks.kt']
        with tempfile.TemporaryDirectory(prefix='kotlin-connection-', dir=os.environ.get('KOTLIN_UPGRADE_QA_TMP')) as directory:
            output = Path(directory) / 'checks.jar'
            (Path(directory) / 'game_contact.json').write_text(json.dumps(RECORD))
            compiled = subprocess.run([java, '-cp', compiler, 'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler', '-no-stdlib', '-no-reflect',
                '-jvm-target', '17', '-classpath', runtime, '-d', str(output), *map(str, sources)],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
            self.assertEqual(compiled.returncode, 0, compiled.stdout)
            checked = subprocess.run([java, '-cp', str(output) + os.pathsep + runtime, 'com.tagundo.elichika.ConnectionChecksKt', directory],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
            self.assertEqual(checked.returncode, 0, checked.stdout)
            self.assertIn('ANDROID_CONNECTION_CHECKS_PASS', checked.stdout)
            print(checked.stdout.strip().splitlines()[-1])


if __name__ == '__main__':
    unittest.main()
