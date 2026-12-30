"""Every text of the MP4 exporter and of the client settings exists in all four languages."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile

NATIVE = Path(__file__).resolve().parents[1] / 'native'
REGION = '" @SIFASMV_REGION @"'       # GL or JP inside a text
LITERAL = r'@"((?:[^"\\]|\\.)*)"'
SPECIFIER = re.compile(r'%(?:\.\d+)?(?:l*[dug]|f|@)')


def texts(source, function='ELMVText'):
    """The number of calls and the (English, Korean, Japanese) literals of each."""
    calls = re.findall(r'(?<!NSString \*)\b' + function + r'\(', source)
    found = re.findall(r'\b' + function + r'\(\s*' + r'\s*,\s*'.join([LITERAL] * 3) + r'\s*\)', source)
    return len(calls), found


class TextTests(unittest.TestCase):
    def setUp(self):
        source = ''.join((NATIVE / name).read_text() for name in
                         ('SIFASMVExportSession.mm', 'ElichikaMVEncoder.mm', 'SIFASMVExportExtras.hpp', 'SIFASMVStandaloneMenu.mm',
                          'SIFASMVExportBootstrap.mm', 'SIFASMVDeviceCheck.mm')).replace(REGION, 'GL')
        self.calls, self.found = texts(source)
        labels = source.split('labels=@{', 1)[1].split('};', 1)[0]
        self.phases = [row[1:] for row in re.findall(LITERAL + r':@\[' + ','.join([LITERAL] * 3) + r'\]', labels)]
        corner = (NATIVE / 'SIFASMVCornerHold.mm').read_text().replace('ELMVText(english, korean, japanese)', '')
        calls, found = texts(corner, 'text')
        self.calls += calls
        self.found += found
        table = (NATIVE / 'SIFASMVExportChinese.hpp').read_text().replace(REGION, 'GL')
        self.rows = re.findall(LITERAL + ':' + LITERAL + ',\n', table)
        self.chinese = dict(self.rows)

    def test_every_call_has_literal_texts(self):
        self.assertEqual(self.calls, len(self.found))
        self.assertGreater(self.calls, 150)
        self.assertEqual(len(self.phases), 15)

    def test_chinese_table_is_complete_and_has_no_leftovers(self):
        english = {row[0] for row in self.found + self.phases}
        self.assertEqual(sorted(english - set(self.chinese)), [])
        self.assertEqual(sorted(set(self.chinese) - english), [])
        self.assertEqual(len(self.rows), len(self.chinese), 'duplicate key')

    def test_translations_keep_the_values(self):
        for english, *others in self.found + self.phases:
            wanted = SPECIFIER.findall(english)
            for text in others + [self.chinese[english]]:
                self.assertEqual(SPECIFIER.findall(text), wanted, english)
                self.assertTrue(text.strip(), english)

    def test_every_text_of_the_client_library_is_translated(self):
        compiler = shutil.which('clang++') or shutil.which('g++')
        library = NATIVE.parent / 'build/inputs/SIFASFeatures.dylib'
        if not compiler or not library.is_file():
            self.skipTest('a C++ compiler and SIFASFeatures.dylib are needed')
        self.check_client_library(compiler, library.read_bytes())

    @unittest.skipUnless(os.getenv('SIFAS_MV_SOURCE_IPA_JP'), 'optional exact JP source proof')
    def test_every_text_of_the_japanese_client_library_is_translated(self):
        with zipfile.ZipFile(os.environ['SIFAS_MV_SOURCE_IPA_JP']) as ipa:
            data = ipa.read('Payload/allstars.app/Frameworks/SIFASFeatures.dylib')
        self.check_client_library(shutil.which('clang++') or shutil.which('g++'), data, '-DSIFAS_MV_JP')

    def check_client_library(self, compiler, data, *flags):
        start, end = data.index(b'This build has no verified feature'), data.index(b'\0poll:\0')
        # Values, block signatures and preference names are not shown.
        hidden = re.compile(r'v\d+@\?|%\.4f$|https?$|http://127|\s+$')
        shown = [text for text in data[start:end].decode().split('\0') if text and not hidden.match(text)] + ['Client settings']
        self.assertGreater(len(shown), 40)
        samples = [SPECIFIER.sub('7', text) for text in shown]
        samples += [text.replace('hold the upper-right corner in game for 7 seconds', phrase) for text in samples
                    if 'hold the upper-right corner' in text for phrase in
                    ('hold the upper-right corner (88 × 88 pt) in game for 1.5 seconds', 'hold the upper-right corner in game for 1 second')]
        source = ('#include <iostream>\n#include "SIFASMVClientTexts.hpp"\nint main() { std::string text; '
                  'while (std::getline(std::cin, text, char(0))) for (size_t language = 0; language < 4; ++language) '
                  'std::cout << elichika::clienttexts::translate(text, language) << char(0); }')
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([compiler, '-std=c++17', '-Wall', '-Werror', *flags, '-I', NATIVE, '-x', 'c++', '-', '-o', directory + '/texts'],
                           input=source.encode(), check=True)
            output = subprocess.run([directory + '/texts'], input='\0'.join(samples + ['An unknown text']).encode() + b'\0',
                                    check=True, capture_output=True).stdout.decode().split('\0')[:-1]
        rows = [output[index:index + 4] for index in range(0, len(output), 4)]
        self.assertEqual(rows.pop(), ['An unknown text'] * 4)
        for text, row in zip(samples, rows, strict=True):
            self.assertEqual(row[0], text)
            for other in row[1:]:
                self.assertNotEqual(other, text)
                self.assertNotIn('%@', other)
                self.assertNotIn('hold the', other)
                for value in ('88 × 88', '1.5'):
                    self.assertEqual(value in other, value in text)
                self.assertEqual(other.count('7'), text.count('7'), other)


if __name__ == '__main__':
    unittest.main()
