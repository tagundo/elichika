"""Observe bootstrap costs without exposing paths or changing installer semantics."""
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import elichika_ios_runtime as runtime


class PreparationTimingTests(unittest.TestCase):
    def test_observer_records_stages_without_source_paths_or_current_file_names(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            data, seed = base / 'data', base / 'resources/payload'
            seed.mkdir(parents=True)
            (seed / 'publickey.pem').write_bytes(b'fixture-public-key')
            calls = []
            clock = [0.0]
            checkpoints, display = [], []
            def install(resources, target, **kwargs):
                calls.append('payload')
                progress = kwargs['progress']
                progress('copying_data', 0, 10000)
                for completed in range(1, 9000):
                    clock[0] = .10
                    progress('copying_data', completed, 10000, 'private-file-name')
                clock[0] = .20
                progress('copying_data', 9000, 10000)
                progress('copying_data', 10000, 10000)
                for name in ('config.json', 'assets/db/gl/masterdata.db', 'assets/db/jp/masterdata.db', 'privatekey.pem'):
                    p = target / name
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text('{}')
                (target / 'publickey.pem').write_bytes(b'fixture-public-key')
                clock[0] = .25
                progress('verifying', 2, 2, str(base))
            payload = types.SimpleNamespace(install_payload=install,
                install_tool_data=lambda *a: calls.append('tool-data'),
                ensure_config=lambda *a: calls.append('config'))
            native = types.SimpleNamespace(probe_stage=checkpoints.append,
                report_event=lambda value: display.append(json.loads(value)))
            with patch.dict('sys.modules', {'elichika_ios.payload': payload}), \
                    patch.object(runtime, '_native', native), patch.object(runtime, '_state', {'simulator_probe_only': True}), \
                    patch.object(runtime, 'time', types.SimpleNamespace(monotonic=lambda: clock[0])):
                self.assertEqual(runtime._prepare_data({'data_root': str(data), 'seed_root': str(seed),
                    'payload_root': str(base / 'python-app'), 'packs_root': str(base / 'library/packs')}), data)
                timings = runtime._state['preparation_timings']
                self.assertEqual(calls, ['payload', 'tool-data', 'config'])
                self.assertEqual(checkpoints, ['payload_copy', 'payload_verify'])
                self.assertEqual([(row['stage'], row['completed']) for row in display],
                                 [('copying_data', 0), ('copying_data', 9000),
                                  ('copying_data', 10000), ('verifying', 2)])
                self.assertEqual(set(timings['payload_stages_seconds']), {'copying_data', 'verifying'})
                for key in ('payload_seconds', 'tool_data_seconds', 'configuration_seconds', 'total_seconds'):
                    self.assertGreaterEqual(timings[key], 0)
                self.assertGreaterEqual(timings['total_seconds'], timings['payload_seconds'])
                text = json.dumps(timings)
                self.assertNotIn(str(base), text)
                self.assertNotIn('private-file-name', text)


if __name__ == '__main__':
    unittest.main()
