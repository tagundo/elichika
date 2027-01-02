"""Offline tests for the catalog boundary and activation of a compatible offer."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from adminui import jobs


def descriptor(**changes):
    return dict(version=42, schema=1, minApp=2027010104, minGame=2026122426,
                songs=65, stages=30, apple=dict(bytes=128, sha256='a' * 64)) | changes


class UpdateCompatibility(unittest.TestCase):
    def test_supported_versions_keep_their_game_and_format_guards(self):
        for version in (2026122903, 2026123005, 2027010104, 2027010201):
            with self.subTest(version=version):
                self.assertTrue(jobs._compatible(descriptor(minApp=version)))
        for change in (dict(minApp=2027010202), dict(schema=2), dict(minGame=2026122427)):
            with self.subTest(change=change):
                self.assertFalse(jobs._compatible(descriptor(**change)))

    def test_offer_status_does_not_start_an_incompatible_download(self):
        # Exercise the state machine after envelope verification. No remote I/O.
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs.MANAGER, '_runtime_root', tmp):
            service = jobs.SifacUpdates()
            service.bind()
            service.data = dict(auto=False, offer={'message': 'test'})
            with patch.object(jobs.threading, 'Thread') as thread:
                for delta in (dict(minApp=2027010202), dict(minGame=2026122427), dict(schema=2), {}):
                    with self.subTest(change=delta), patch.object(jobs, '_verified', return_value=descriptor(**delta)):
                        status = service.status()
                        self.assertEqual(status['status'], 'upgrade' if delta else 'new')
                        self.assertEqual(status['ready'], not delta)
                        self.assertEqual(service.status('fetch')['busy'], not delta)
                        self.assertEqual(thread.call_count, int(not delta))

    def test_bad_envelope_is_not_persisted_as_an_offer(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs.MANAGER, '_runtime_root', tmp):
            service = jobs.SifacUpdates()
            service.bind()
            with patch.object(jobs, '_read_url', return_value=b'{"message":"e30=","signature":"AQ=="}'):
                service._run('check', service.root, None)
            self.assertEqual(service.error, 'invalid')
            self.assertNotIn('offer', service.data)
            self.assertIsNone(service.current())

    def test_automatic_recheck_waits_24_hours(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(jobs.MANAGER, '_runtime_root', tmp):
            service = jobs.SifacUpdates()
            service.bind()
            service.data = dict(attempt=10)
            with patch.object(jobs.threading, 'Thread') as thread:
                with patch.object(jobs.time, 'time', return_value=86409):
                    self.assertFalse(service.status()['busy'])
                    thread.assert_not_called()
                with patch.object(jobs.time, 'time', return_value=86410):
                    self.assertTrue(service.status()['busy'])
                    self.assertTrue(service.status()['busy'])
                    thread.assert_called_once()

    @unittest.skipUnless(os.environ.get('SIFAC_TEST_KIT'), 'needs a local SIFAC_TEST_KIT')
    def test_actual_kit_and_mismatched_metadata(self):
        path = Path(os.environ['SIFAC_TEST_KIT'])
        with path.open('rb') as stream:
            sha = hashlib.file_digest(stream, 'sha256').hexdigest()
        meta = dict(sha256=sha, bytes=path.stat().st_size)
        kit, info = jobs._load_set(path, descriptor(apple=meta), full=True)
        self.assertEqual(len(info['units']), 95)
        self.assertEqual(len(kit.index['stages']), 30)
        for bad in (dict(apple=dict(meta, bytes=meta['bytes'] + 1)),
                    dict(apple=dict(meta, sha256='0' * 64)), dict(songs=64), dict(stages=31)):
            with self.subTest(mismatch=list(bad)), self.assertRaises(ValueError):
                jobs._load_set(path, descriptor(**({'apple': meta} | bad)))
