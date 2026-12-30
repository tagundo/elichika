"""The device check: its decisions, the report it leaves, and what it must not touch."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'native'
CXX = shutil.which('clang++') or shutil.which('g++')
LITERAL = r'@"((?:[^"\\]|\\.)*)"'
LANGUAGES = ('en', 'ko', 'ja', 'zh')
OWN = ('SIFASMVDeviceCheck.mm', 'SIFASMVDeviceCheckFiles.hpp', 'SIFASMVDeviceCheckBindings.hpp',
       'SIFASMVDeviceCheckPolicy.hpp', 'SIFASMVDeviceCheckReport.hpp', 'SIFASMVLogKeeper.hpp', 'SIFASMVExportLog.h')


def read(name):
    return (NATIVE / name).read_text()


def texts():
    """Every text of the check by name: English, Korean, Japanese, Chinese."""
    chinese = dict(re.findall(LITERAL + ':' + LITERAL + ',\n', read('SIFASMVExportChinese.hpp')))
    rows = re.findall(r'case Say::(\w+): return ELMVText\(' + ','.join([LITERAL] * 3) + r'\);', read('SIFASMVDeviceCheck.mm'))
    return {name: (*row, chinese[row[0]]) for name, *row in rows}


class DeviceCheckTests(unittest.TestCase):
    def test_every_text_exists(self):
        listed = read('SIFASMVDeviceCheckPolicy.hpp').split('#define SIFAS_CHECK_TEXTS(X)', 1)[1].split('enum class Say', 1)[0]
        self.assertEqual(sorted(texts()), sorted(set(re.findall(r'X\((\w+)\)', listed)) - {'None'}))

    @unittest.skipUnless(CXX, 'no C++ compiler')
    def test_decisions_and_reports(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            subprocess.run([CXX, '-std=c++17', '-Wall', '-Wextra', '-Werror', '-pedantic', NATIVE / 'tests/DeviceCheckTests.cpp',
                            '-o', folder / 'check'], check=True)
            (folder / 'texts').write_text(''.join(f'{language} {name} {row[index]}\n' for name, row in texts().items()
                                                  for index, language in enumerate(LANGUAGES)))
            run = subprocess.run([folder / 'check', folder / 'texts', folder], capture_output=True, text=True)
            self.assertEqual((run.returncode, run.stdout), (0, 'device check: passed\n'), run.stderr)
            for index, language in enumerate(LANGUAGES):
                say = {name: row[index] for name, row in texts().items()}
                for kind in ('finished', 'mac', 'stopped', 'partly'):
                    with self.subTest(language=language, kind=kind), zipfile.ZipFile(folder / f'{language}-{kind}.zip') as archive:
                        self.check_report(archive, kind, say)

    def check_report(self, archive, kind, say):
        self.assertIsNone(archive.testzip())
        self.assertEqual(archive.namelist(), ['report.txt', 'report.json', 'log.txt'] + ['mp4-1.jpg'] * (kind != 'partly'))
        self.assertEqual(archive.getinfo('report.txt').date_time, (2023, 11, 14, 22, 13, 20))
        text, report = archive.read('report.txt').decode(), json.loads(archive.read('report.json'))
        everything = text + archive.read('report.json').decode() + archive.read('log.txt').decode()
        for private in ('hanako', 'Hanako', '/Users/', 'play.example.net', '%@'):
            self.assertNotIn(private, everything)
        steps = {row['step']: row for row in report['steps']}
        self.assertEqual(list(steps), ['information', 'loaded-mv', 'playback', 'mp4', 'app-switch', 'stock-mv', 'repeat'])
        # The text shows the player's own clock, the JSON file and the log use UTC.
        ahead = kind in ('finished', 'stopped')
        self.assertTrue(text.startswith(say['Title'] + (' · 2023-11-15 07:13:20 (UTC+09:00)\n' if ahead else ' · 2023-11-14 22:13:20 (UTC+00:00)\n')), text)
        self.assertEqual((report['started'], report['utc_offset_minutes']), ('2023-11-14T22:13:20Z', 540 * ahead))
        for number, title in enumerate(('StepInformation', 'StepLoadedMV', 'StepPlayback', 'StepMP4', 'StepSwitch', 'StepStock', 'StepRepeat'), 1):
            self.assertRegex(text, rf'\n{number}\. {re.escape(say[title])}: .+\n')
        self.assertEqual(report['finished'], kind != 'stopped')
        if kind == 'finished':
            self.assertIn('\n' + say['InstalledLiveContainer'] + '\niPhone15,2\n', text)
            self.assertGreater(steps['app-switch']['peak_bytes'], 0)
            self.assertIn(say['SomeFailed'], text)
            self.assertIn(say['PlaybackNumbers'].replace('%@', '58.9', 1).replace('%@', '120'), text)
            self.assertEqual((steps['mp4']['result'], steps['mp4']['reason']), ('failed', 'ExportFailed'))
            self.assertEqual(steps['mp4']['detail'], '"HEVC" <path> at <server>\n')
            self.assertIn('("HEVC" <path> at <server> )\n', text)
            self.assertEqual(steps['app-switch']['reason'], 'SwitchDidNotContinue')
            self.assertEqual(report['facts']['mp4.place'], 'exports/Device-check-20261222-053012/MV.mp4')
            self.assertEqual(len(report['memory']['rounds']), 6)
            self.assertTrue(report['memory']['limit_known'] and report['memory']['least_left_bytes'])
            for step in steps.values():
                self.assertLessEqual(step['start'], step['end'])
            self.assertEqual(max(row[1] for row in report['memory']['samples']), report['memory']['peak_bytes'])
        elif kind == 'mac':
            self.assertIn(say['AllPassed'], text)
            self.assertIn('\n' + say['InstalledOrdinary'] + '\n', text)
            self.assertIn(say['SwitchOnMac'], text)
            self.assertEqual((report['memory']['limit_known'], report['memory']['least_left_bytes']), (False, None))
        elif kind == 'partly':          # nobody opened an ordinary MV
            self.assertIn(say['SomeOpen'], text)
            self.assertNotIn(say['AllPassed'], text)
            self.assertEqual([steps[name]['result'] for name in ('stock-mv', 'repeat')], ['not-checked'] * 2)
        else:
            self.assertEqual(report['memory']['system_peak_bytes'], {'start': 4000 << 20, 'end': 4000 << 20})
            self.assertIn(say['Stopped'].replace('%@', '4', 1).replace('%@', '7', 1).replace('%@', say['StepMP4']), text)
            self.assertIn(say['StoppedMemory'].replace('%@', '2880', 1).replace('%@', '20'), text)
            self.assertIn(say['StoppedUnknown'], text)
            self.assertEqual(report['last_step'], 'mp4')
            self.assertEqual((steps['mp4']['result'], steps['mp4']['reason']), ('not-checked', 'AppEnded'))
            self.assertEqual(steps['repeat']['reason'], 'NotReached')
            self.assertEqual(report['memory']['last']['left_bytes'], 20 << 20)

    def test_nothing_personal_and_no_network(self):
        source = ''.join(map(read, OWN))
        for word in ('identifierForVendor', 'advertisingIdentifier', 'ASIdentifier', 'NSURLSession', 'NSURLRequest', 'NSURLConnection',
                     'hostName', 'user_id', 'UserId'):
            self.assertNotIn(word, source)
        # The names of the device and its owner are read once, to take them out.
        names = source[source.index('ELMVPrivateNames(void) {'):]
        names = names[:names.index('\n}\n')]
        for word in ('UIDevice.currentDevice.name)', 'NSUserName()', 'NSFullUserName()', 'NSHomeDirectory()', 'gethostname('):
            self.assertEqual((source.count(word), names.count(word)), (1, 1), word)
        files = source[source.index('> reportFiles('):]
        self.assertIn('{{"report.txt", textReport(report, say, names)}, {"report.json", jsonReport(report, names)}, {"log.txt", publicText(log, names)}}',
                      files[:files.index('\n}\n')])
        self.assertIn('files=reportFiles(report,say,names,', source)

    def test_the_check_asks_again_and_stops_only_its_own_work(self):
        source = read('SIFASMVDeviceCheck.mm')
        start = source[source.index('- (void)start {'):source.index('- (void)cancel {')]
        # Before anything is touched, with the same question as the form.
        self.assertLess(start.index('[self refusal]'), start.index('removeItemAtURL'))
        self.assertLess(start.index('[self refusal]'), start.index('SIFASMVExportReserveForCheck(YES)'))
        self.assertEqual(source.count('[self refusal]'), 2)
        self.assertEqual(source.count('SIFASMVExportCheckObstacle()'), 1)
        # The machine orders Stop only for its own export; an MV that is opening is left to open.
        self.assertEqual(source.count('SIFASMVCancelExport()'), 1)
        self.assertIn('case Order::Stop: SIFASMVCancelExport(); break;', source)
        self.assertNotIn('CancelNavigation', source)

    def test_facts_behind_the_report(self):
        files = read('SIFASMVDeviceCheckFiles.hpp')
        # Whether LiveContainer runs the app, without the path that says so.
        self.assertEqual(''.join(map(read, OWN)).count('getenv('), 1)
        self.assertIn('report.fact("app.install",elichika::check::installedAs(getenv("LC_HOME_PATH")));', files)
        self.assertIn('info.ledger_phys_footprint_peak', files)
        self.assertIn('requestedTimeToleranceBefore=generator.requestedTimeToleranceAfter=kCMTimeZero;', files)
        self.assertNotIn('actualTime:NULL', files)
        # A finished check is never taken for one that was cut off.
        write = files[files.index('ELMVWriteCheckReport('):]
        self.assertLess(write.index('writeToURL:file'), write.index('ELMVRemoveCheckFile(ELMVCheckState)'))
        self.assertLess(write.index('ELMVRemoveCheckFile(ELMVCheckState)'), write.index('removeItemAtURL:ELMVCheckFolder()'))
        self.assertIn('if (!ELMVSaveCheck(state)) ELMVRemoveCheckFile(ELMVCheckState);', files)
        check = read('SIFASMVDeviceCheck.mm')
        self.assertIn('ELMVSaveFinishedCheck(state(report));', check)
        self.assertIn('showResult:ELMVCheckText(Say::StoppedUnreadable) file:nil', check)
        # The renderer's word about the finished MP4 reaches the decision.
        self.assertIn('_world.mp4Problem=sifac.count ? ELMVBytes(sifac[@"mp4"])', check)
        self.assertIn('@"mp4":@(stage.mp4.c_str())', read('SIFASMVDeviceCheckBindings.hpp'))

    def test_settings_queue_and_addresses_stay_alone(self):
        source = ''.join(map(read, OWN))
        for word in ('setObject:', 'setBool:', 'setInteger:', 'setDouble:', 'removeObjectForKey:', 'writeQueue', 'addToQueue', 'startQueue',
                     'SIFASMVExportApplyFOV', 'reinterpret_cast<void (*)(void *', 'native<', 'put<'):
            self.assertNotIn(word, source)
        self.assertEqual(re.findall(r'\b0x1[0-9a-fA-F]{8}\b', source), [])

    def test_only_the_check_shortens_an_export(self):
        session = read('SIFASMVExportSession.mm')
        self.assertEqual(session.count('mvExportLength('), 1)
        self.assertIn('milliseconds=elichika::mvExportLength(milliseconds,check ? unsigned(check->seconds) : 0);', session)
        # The queue, combined clips and the form all come through the call without a check.
        starts = re.findall(r'\[self startWidth:[^;]*?(queueEntry:\w+ check:\w+|queueEntry:\w+|bitrate:base\*\(fps/30\))\];', session)
        self.assertEqual(sorted(starts), ['bitrate:base*(fps/30)', 'queueEntry:entry check:nil', 'queueEntry:next', 'queueEntry:nil', 'queueEntry:nil check:check'])
        self.assertEqual(session.count('[ELMVCheckExport new]'), 1)
        self.assertEqual(session.count('mvExportLength') + session.count('->seconds'), 3)
        callers = [path.name for path in sorted(NATIVE.glob('*')) if path.is_file() and 'SIFASMVExportForCheck(' in path.read_text()]
        self.assertEqual(callers, ['SIFASMVDeviceCheck.mm', 'SIFASMVExportSession.h', 'SIFASMVExportSession.mm'])

    def test_builds_compile_the_check(self):
        sys.path.insert(0, str(ROOT / 'build'))
        self.addCleanup(sys.path.remove, str(ROOT / 'build'))
        import build_standalone_mv
        self.assertIn('SIFASMVDeviceCheck.mm', build_standalone_mv.SOURCES)
        # Only the unified host in the Elichika tree has the exporter that the check drives.
        import build_native
        self.assertEqual('SIFASMVDeviceCheck.mm' in build_native.SOURCES, 'SIFASMVStandaloneAdapter.mm' in build_native.SOURCES)

    def test_integrated_game_settings_chinese(self):
        host = read('ElichikaHost.mm')
        menu = host.split('- (void)showCornerHoldChoice:(BOOL)area {', 1)[1].split('- (void)dealloc', 1)[0]
        self.assertIn('ELMVChineseScript(@"遊戲設定")', menu)
        self.assertIn('traditional && ELMVLanguageIndex()==3', host)
        labels = re.findall(r'ELButtonText\(' + r',\s*'.join([LITERAL] * 4) + r'\)', menu)
        self.assertGreaterEqual(len(labels), 16)
        self.assertEqual(len(labels), menu.count('ELButtonText('))
        for english, _, _, chinese in labels:
            self.assertRegex(chinese, r'[一-鿿]')
            self.assertEqual(english.count('%@'), chinese.count('%@'))

    def test_menus_offer_it_beside_the_export(self):
        menu = read('SIFASMVStandaloneMenu.mm')
        self.assertLess(menu.index('ELMVText(@"MP4 export"'), menu.index('SIFASMVDeviceCheckMenuProvider()'))
        host = read('ElichikaHost.mm')
        if 'ELICHIKA_UNIFIED_MV_EXPORT' in host:
            after = host[host.index('add(ELButtonText(@"Export MV as MP4"'):]
            self.assertLess(after.index('SIFASMVDeviceCheckMenuProvider()'), after.index('Corner hold area'))


if __name__ == '__main__':
    unittest.main()
