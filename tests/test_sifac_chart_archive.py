"""Offline checks of the optional SIFAC chart download. No network or production charts."""
import hashlib
import io
import json
import unittest
import zipfile
from unittest.mock import patch

import archive_profile_download as archive
import sifac_charts as charts
from adminui.tools import sifac_common
from tests import test_adminui_sifac_charts as panel


def three_sets(src):
    out = io.BytesIO()
    with zipfile.ZipFile(src) as raw, zipfile.ZipFile(out, 'w') as dest:
        manifest = json.loads(raw.read('charts.json'))
        manifest['schema'] = 2
        for song in manifest['songs'].values():
            song['charts'] = {key: song['charts'][key] for key in ('00', '01', '02')}
            for chart in song['charts'].values():
                dest.writestr(chart['file'], raw.read(chart['file']))
        dest.writestr('charts.json', json.dumps(manifest))
    return out.getvalue()


class Response(io.BytesIO):
    status = 200
    headers = {}


class LocalArchive:
    def __init__(self, data):
        self.data = data
        self.urls = []

    def open(self, url):
        self.urls.append(url)
        return Response(self.data)


class ChartDownload(unittest.TestCase):
    locate, run_tool, options, lines, add, charts, song = (
        getattr(panel.ChartToolTests, name) for name in ('locate','run_tool','options','lines','add','charts','song'))

    def setUp(self):
        panel.ChartToolTests.setUp(self)
        self.raw = three_sets(self.drop / 'charts.zip')
        self.http = LocalArchive(self.raw)
        for obj, name, value in ((charts, 'ARCHIVE_SIZE', len(self.raw)),
                                 (charts, 'ARCHIVE_SHA256', hashlib.sha256(self.raw).hexdigest()),
                                 (archive, 'public_http', lambda: self.http)):
            p = patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_cached_manual_and_removed(self):
        self.song('0001')
        self.assertIsNone(sifac_common.prepare_charts(self.root, 'off', self.job))
        self.assertEqual(self.http.urls, [])
        path = sifac_common.prepare_charts(self.root, 'auto', self.job)
        self.assertEqual(path.read_bytes(), self.raw)
        self.assertEqual(path, sifac_common.prepare_charts(self.root, None, self.job))
        self.assertEqual(self.http.urls, ['https://archive.org/download/elichika-sifac-songs/sifac-charts.zip'])
        self.assertIn('1곡 설치', sifac_common.install_local_charts(self.root, 'auto', path))
        self.assertIn('1곡 유지', sifac_common.install_local_charts(self.root, 'auto', path))
        self.assertEqual(self.charts(), {'0001': [93001101, 93001201, 93001301]})
        self.run_tool('remove_sifac_charts', units=['all'])
        self.assertEqual(self.charts(), {})
        self.assertIn('@sifac-archive', self.options('install_sifac_charts', units='all'))
        self.run_tool('install_sifac_charts', units=['all'], addon='@sifac-archive')
        self.assertEqual(self.charts(), {'0001': [93001101, 93001201, 93001301]})
        path.write_bytes(b'corrupt')
        self.assertIsNone(charts.cached_charts(self.root))
        self.assertEqual(sifac_common.prepare_charts(self.root, 'auto', self.job).read_bytes(), self.raw)
        self.assertEqual(len(self.http.urls), 2)

    def test_bad_download_does_not_block_songs(self):
        self.http.data = b'X' + self.raw[1:]
        self.song('0001')
        self.assertIsNone(sifac_common.prepare_charts(self.root, 'auto', self.job))
        self.assertIsNone(charts.cached_charts(self.root))
        self.assertIn('파일 추가', sifac_common.install_local_charts(self.root, 'auto'))
        self.assertEqual(self.charts(), {})
        self.assertFalse(list((self.root / '.sifac-incoming').glob('tmp*')))

    def test_current_songs_and_one_stop(self):
        self.song('0001')
        before = self.stops
        self.run_tool('install_sifac', units=['0001'], region='gl', android=False, charts=True)
        self.assertEqual(self.charts(), {'0001': [93001101, 93001201, 93001301]})
        self.assertEqual(self.stops, before + 1)
        self.run_tool('install_sifac', units=['0001'], region='gl', android=False, charts=True)
        self.assertEqual(self.stops, before + 1)
        self.assertEqual(len(self.http.urls), 1)

    def test_selected_only_and_offline(self):
        self.song('0001')
        self.run_tool('install_sifac', units=['0001'], region='gl', download=False, android=False, charts=True)
        self.assertFalse(self.http.urls)
        self.assertFalse(self.charts())
        self.run_tool('install_sifac', units=['0101'], region='gl', android=False, charts=True)
        self.assertEqual(self.charts(), {'0101': [93101101, 93101201, 93101301]})


    def test_update_cancellation_and_local_priority(self):
        self.song('0001')
        with patch.object(self.job, 'should_stop', return_value=True):
            with self.assertRaises(archive.Cancelled):
                sifac_common.prepare_charts(self.root, ['auto'], self.job)
        with patch.object(sifac_common, 'chart_files', return_value=[self.drop / 'charts.zip']):
            self.assertIsNone(sifac_common.prepare_charts(self.root, 'auto', self.job))
        self.assertFalse(self.http.urls)
        self.run_tool('repair_sifac', region='gl', charts=True)
        self.assertEqual(len(self.http.urls), 1)
        self.assertEqual(self.charts(), {'0001': [93001101, 93001201, 93001301]})
        self.run_tool('repair_sifac', region='gl', charts=True)
        self.assertEqual(len(self.http.urls), 1)
