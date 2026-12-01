"""Host-only tests for the pinned Floor route-count projection."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(sys.argv.pop(1)).resolve()))
from native_network_diagnostics import NativeNetworkDiagnostics, _FLOOR_ASSET_GIN, HTTP_LINE, asset_http_metadata
from floor_asset_routes import ARTIFACT, INPUT_COUNTERS, completion, project, read_counts


def line(path, status=200, method='GET', host='127.0.0.1'):
    return f'[GIN] 2026/11/30 - 22:01:30 | {status} | 130ms | {host} | {method} "{path}"'


def row(path, status, method='GET'):
    return {'kind': 'server-asset-completion', 'monotonic': 3.0, 'wall_epoch': 4.0,
            **completion(line(path, status, method), _FLOOR_ASSET_GIN, HTTP_LINE)}


def test_metadata():
    host = {'pid': 77, 'start_ticks': '85'}
    game = {'pid': 93, 'start_ticks': '111'}
    entries = [row('/static/flatPack', 200), row('/static/someVersion/masterdata_a_en', 503, 'HEAD'),
               row('/static_map/mappedPack', 502), row('/static_virtual/partPack', 206),
               row('/static/floating', 599),
               {'kind': 'owned-go-tcp', 'monotonic': 5.0, 'wall_epoch': 6.0, 'reason': 'download-error',
                'host_identity': host, 'rows': []}]
    counters = dict.fromkeys(INPUT_COUNTERS, 0)
    counters['metadata_events'] = len(entries)
    summary = {'path': ARTIFACT, 'game_identity': game, 'host_identity': host, 'counters': counters,
               'reader': {'started': True, 'exit_proved': True, 'writer_stopped': True}, 'cause': 'UNKNOWN'}
    artifact = {'summary': summary, 'prefix': entries[:3], 'tail': entries[3:],
                'raw_logcat_bytes_retained': 0, 'headers_or_payloads_retained': False}
    return {'early_network_diagnostics': deepcopy(summary)}, artifact


class FloorRouteCounts(unittest.TestCase):
    def test_allowlist_and_masks(self):
        for path, status, expected in [('/static/original-Token', 200, 0), ('/static/rev/masterdata_a_en', 404, 1),
                                       ('/static_map/mapObject', 502, 2), ('/static_virtual/virtualPack', 206, 3)]:
            self.assertEqual(completion(line(path,status), _FLOOR_ASSET_GIN, HTTP_LINE),
                             {'routeCode': expected, 'status': status, 'methodCode': 0})
            self.assertEqual(completion(line(path,status,'HEAD','::1'), _FLOOR_ASSET_GIN, HTTP_LINE)['methodCode'], 1)
        # Public stock parser remains identical and only knows the original flat scope.
        self.assertEqual(asset_http_metadata(line('/static/example'))['asset_path'], '/static/example')
        self.assertIsNone(asset_http_metadata(line('/static_map/example')))
        for sample in (line('/login/login'), line('/static/obj?key=credential-secret'),
                       line('/static/public/../private'), line('/static/public/.'),
                       line('/static_map/a%2fb'), line('/static_map/y',host='203.0.113.1'),
                       line('/static/example',method='POST'), line('/static/x')+'forged suffix',
                       line('/static/'+'a'*161), line('/STATIC/obj'), line('/static/example',status=600)):
            self.assertIsNone(completion(sample, _FLOOR_ASSET_GIN, HTTP_LINE))

    def test_exact_runtime_parser_and_closed_projection(self):
        with tempfile.TemporaryDirectory() as folder:
            where = Path(folder)
            log = where/'synthetic-owned-go.log'
            log.write_text(line('/static_map/mappedPack', 404)+'\n'+line('/static/forged?q=secret')+'\n')
            host = {'pid': 77, 'start_ticks': '85'}; game = {'pid': 93, 'start_ticks': '111'}
            runtime = NativeNetworkDiagnostics(serial='mock', evidence=where, game_identity=game, game_lifetime=lambda: game,
                host_log_path=log, host_identity=host, host_lifetime_reader=lambda _:host, clock=lambda: 2.0, wall_clock=lambda:3.0,
                tcp_reader=lambda h:{'identity_before':h,'identity_after':h,'rows':[]})
            details=log.stat(); runtime._http_identity=(details.st_dev, details.st_ino)
            runtime.reader_proof['started']=True  # No ADB child is started in this mock.
            runtime.sample(force=True, reason='download-error')
            report={'early_network_diagnostics':runtime.stop()}
            output=read_counts(report, where/ARTIFACT)
            self.assertEqual(output['completedResponses']['staticMapped']['get']['missing404'],1)
            self.assertEqual(output['downloadErrorSamplesWithTcp'],1)
            self.assertFalse(output['causeProven'])
            self.assertNotIn('mappedPack',(where/ARTIFACT).read_text())
            self.assertNotIn('secret',(where/ARTIFACT).read_text())
            self.assertNotIn('identity',json.dumps(output).casefold())
            self.assertTrue(all(not isinstance(item,str) for route in output['completedResponses'].values()
                                for method in route.values() for item in method.values()))

    def test_original_privacy_and_corruption_checks(self):
        report, artifact = test_metadata()
        output = project(report, artifact)
        matrix=output['completedResponses']
        self.assertEqual(matrix['staticFlat']['get']['ok200'],1)
        self.assertEqual(matrix['staticFlat']['get']['other5xx'],1)
        self.assertEqual(matrix['staticNested']['head']['unavailable503'],1)
        self.assertEqual(matrix['staticMapped']['get']['gateway502'],1)
        self.assertEqual(matrix['staticVirtual']['get']['partial206'],1)
        for change in ('differentLife','rawLog','rawField','badRoute','truncated','readerOpen','wrongSampleOwner'):
            with self.subTest(change=change):
                r,a=deepcopy((report,artifact))
                if change=='differentLife': r['early_network_diagnostics']['host_identity']['pid']+=1
                elif change=='rawLog': a['raw_logcat_bytes_retained']=1
                elif change=='rawField': a['prefix'][0]['asset_path']='/static/private-token'
                elif change=='badRoute': a['prefix'][0]['routeCode']=999
                elif change=='truncated': a['tail'].pop()
                elif change=='readerOpen':
                    a['summary']['reader']['writer_stopped']=False
                    r['early_network_diagnostics']=deepcopy(a['summary'])
                else: a['tail'][-1]['host_identity']={'pid':22,'start_ticks':'3'}
                self.assertIsNone(project(r,a))
        startup=runpy.run_path(str(Path(__file__).with_name('floor-startup-status.py')))
        off={'nativeDownload':{'phase':'settings','state':'blocked-settings-caption-context','lightConfirmed':False}}
        self.assertIs(startup['add_network_status'](off,report,Path('/missing')),off)
        fail={'nativeDownload':{'phase':'download_wait','state':'native-game-download-error','lightConfirmed':True}}
        self.assertEqual(startup['add_network_status'](fail,report,Path('/missing'))['networkResponses'],{'available':False})


if __name__ == '__main__':
    unittest.main()
