#!/usr/bin/env python3
"""The iOS client's SIFAC runtime sets.

SIFAC_INPUTS=<sifac-runtime.zip of ci/prepare_sifac.py or its folder> also publishes the real files.
"""
from contextlib import closing
import errno
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sifac_runtime_data as data  # noqa: E402

ST003, ST011 = 'sfbody_st003_7bbd07d01a794a44', 'sfbody_st011_9aee0d7ba3c23526'
BASE = [(93220, 9322001, 11), (93220, 9322002, 3), (93220, 9322003, 11)]


def masterdata(root, songs=BASE, region='gl'):
    """The four tables the stage table comes from: 0220 and one stock song."""
    path = root / 'assets/db' / region / 'masterdata.db'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
            CREATE TABLE m_live_mv(live_id, live_stage_master_id, position, live_3d_asset_master_id);
            CREATE TABLE m_live_difficulty(live_difficulty_id, live_id, live_3d_asset_master_id);
            CREATE TABLE m_live_3d_asset(id INTEGER PRIMARY KEY, timeline, live_stage_master_id);
            CREATE TABLE m_live_stage(id INTEGER PRIMARY KEY, stage_model_asset_path, scene_name);
            INSERT INTO m_live_mv VALUES(10012, 1000601, 1, 1001201);
            INSERT INTO m_live_difficulty VALUES(10012301, 10012, 1001201);
            INSERT INTO m_live_3d_asset VALUES(1001201, 't', 1000601);
            INSERT INTO m_live_stage VALUES(1000601, 'b1', 'bg0006_01_s1');''')
        db.executemany('INSERT INTO m_live_stage VALUES(?,?,?)',
                       [(3, ST003, 'bg0006_01_s1'), (11, ST011, 'bg0006_01_s1')])
        for position, (live, asset, stage) in enumerate(songs):
            db.execute('INSERT INTO m_live_mv VALUES(?,?,?,?)', (live, stage, position, asset))
            db.execute('INSERT INTO m_live_3d_asset VALUES(?,?,?)', (asset, 't', stage))
        if songs:  # the difficulty row repeats the first pair
            db.execute('INSERT INTO m_live_difficulty VALUES(?,?,?)', (songs[0][0] * 1000, *songs[0][:2]))
    return path


def table(songs):
    return ('# live_id\tlive_3d_asset_id\tstage_model\tscene_name\n' + ''.join(
        f'{live}\t{asset}\t{ST003 if stage == 3 else ST011}\tbg0006_01_s1\n' for live, asset, stage in songs)).encode()


class SetTests(unittest.TestCase):
    """A small bank with the real layout; its index hash takes the pinned one's place."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.bank, self.root = self.work / 'bank', self.work / 'server'
        self.root.mkdir()
        files = {'inputs/0220.bin': b'a' * 5000, 'axes/index.json': b'{}', 'effects/one.rgb': bytes(range(256)) * 9000,
                 'effects/two.rgb': b'two' * 777, 'client.idx': b'SFMI'}
        rows = []
        for key, content in files.items():
            (self.bank / key).parent.mkdir(parents=True, exist_ok=True)
            (self.bank / key).write_bytes(content)
            rows.append(f'{key} {len(content)} {hashlib.sha256(content).hexdigest()}\n')
        self.index = ''.join(rows).encode()
        (self.bank / 'index').write_bytes(self.index)
        self.files = files
        pin = mock.patch.object(data, 'INDEX_SHA256', hashlib.sha256(self.index).hexdigest())
        pin.start()
        self.addCleanup(pin.stop)
        self.addCleanup(data.configure, None)
        masterdata(self.root)
        self.home = self.root / 'sifac-runtime'

    def zip(self, prefix='', name='inputs.zip', skip=(), change=None):
        path = self.work / name
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            for key, content in {**self.files, **(change or {}), 'index': self.index}.items():
                if key not in skip:
                    archive.writestr(prefix + key, content)
        return path

    def check(self, songs=BASE, name=None):
        """'current' names a complete verified set holding this stage table."""
        folder = data.current(self.root)
        self.assertIsNotNone(folder)
        self.assertEqual((folder / 'index').read_bytes(), self.index)
        self.assertEqual((folder / 'stage-links.tsv').read_bytes(), table(songs) if songs else b'')
        for key, content in self.files.items():
            self.assertFalse((folder / key).is_symlink())
            self.assertEqual((folder / key).read_bytes(), content)
        digest = hashlib.sha256(self.index + (folder / 'stage-links.tsv').read_bytes()).hexdigest()[:16]
        self.assertEqual(folder.name, 'set-' + digest)
        self.assertEqual((self.home / 'current').read_text(), folder.name + '\n')
        if name:
            self.assertEqual(folder.name, name)
        return folder

    def test_sources(self):
        for source in (self.bank, self.zip(), self.zip('sifac-runtime/', 'b.zip'), self.zip('assets/sifac-runtime/', 'c.apk')):
            with self.subTest(source=source.name):
                shutil.rmtree(self.home, ignore_errors=True)
                self.check(name=data.publish(self.root, source=source))
        self.assertEqual(data.verify(self.bank), (5, sum(map(len, self.files.values()))))

    def test_nothing_is_written_without_a_sifac_song(self):
        masterdata(self.root, [])
        self.assertIsNone(data.publish(self.root, source=self.zip()))
        self.assertFalse(self.home.exists())
        data.publish(masterdata(self.root).parents[3], source=self.zip())
        masterdata(self.root, [])  # the last song was removed
        self.assertIsNone(data.publish(self.root, source=self.zip()))
        self.assertFalse((self.home / 'current').exists())
        self.assertFalse((self.home / 'sets').exists())

    def test_stage_change_makes_a_new_set_and_needs_no_source(self):
        first = data.publish(self.root, source=self.zip())
        inode = (self.check() / 'effects/one.rgb').stat().st_ino
        self.assertEqual(data.publish(self.root), first)
        changed = [(93220, 9322001, 3), (93220, 9322002, 3), (93220, 9322003, 11)]
        masterdata(self.root, changed)
        second = data.publish(self.root)
        self.assertNotEqual(first, second)
        folder = self.check(changed, second)
        self.assertEqual((folder / 'effects/one.rgb').stat().st_ino, inode)
        self.assertEqual([p.name for p in (self.home / 'sets').iterdir()], [second])
        masterdata(self.root)  # and back
        self.assertEqual(data.publish(self.root), first)
        self.check()

    def test_each_region_has_its_own_stages_and_the_same_files(self):
        japanese = [(93220, 9322001, 11), (93220, 9322002, 11), (93220, 9322003, 11)]
        self.assertIsNone(data.publish(self.root, region='jp', source=self.zip()))  # no Japanese game data
        masterdata(self.root, [], 'jp')
        data.configure(self.zip())
        lines = []
        data.refresh(self.root, lines.append)
        self.assertEqual((len(lines), data.current(self.root, 'jp')), (1, None))
        first = self.check()
        masterdata(self.root, japanese, 'jp')
        data.configure(None)  # The other set is source enough.
        data.refresh(self.root, lines.append)
        self.assertTrue(lines[1].endswith('(JP)') and len(lines) == 2)
        folder = data.current(self.root, 'jp')
        self.assertEqual(folder.parent, self.home / 'jp/sets')
        self.assertEqual((folder / 'stage-links.tsv').read_bytes(), table(japanese))
        self.assertEqual((folder / 'effects/one.rgb').stat().st_ino, (first / 'effects/one.rgb').stat().st_ino)
        self.assertEqual(self.check(), first)
        masterdata(self.root, [])  # The Global songs go; the Japanese ones stay.
        data.configure(self.zip())
        data.refresh(self.root, lines.append)
        self.assertEqual((data.current(self.root), data.current(self.root, 'jp')), (None, folder))
        for key, content in self.files.items():
            self.assertEqual((folder / key).read_bytes(), content)

    def test_bad_sources_change_nothing(self):
        first = data.publish(self.root, source=self.zip())
        changed = BASE + [(93230, 9323001, 11)]
        masterdata(self.root, changed)
        (data.current(self.root) / 'client.idx').unlink()  # so the source is needed
        wrong_index = self.zip(name='index.zip')
        with zipfile.ZipFile(wrong_index, 'w') as archive:
            archive.writestr('index', self.index + b'x 1 2\n')
        cases = {'damaged': self.zip(name='bad.zip', change={'client.idx': b'SFMX'}),
                 'short': self.zip(name='short.zip', change={'client.idx': b'SF'}),
                 'missing': self.zip(name='missing.zip', skip=('client.idx',))}
        for name, source in cases.items():
            with self.subTest(name), self.assertRaises((ValueError, KeyError)):
                data.publish(self.root, source=source)
            self.assertEqual((self.home / 'current').read_text().strip(), first)
            self.assertEqual([p.name for p in (self.home / 'sets').iterdir()], [first])
        with self.assertRaisesRegex(ValueError, 'no SIFAC runtime index|not the pinned'):
            data.Inputs(wrong_index)
        with mock.patch.object(data, 'SERVER_1739_INDEX_SHA256', data.INDEX_SHA256), \
                self.assertRaisesRegex(ValueError, 'ci/prepare_sifac.py'):
            data.Inputs(self.bank)
        self.check(changed, data.publish(self.root, source=self.zip()))

    def test_repair_notifies_playback_once_without_changing_the_set(self):
        name = data.publish(self.root, source=self.bank)
        folder = self.check()
        pointer = self.home / 'current'
        for key in ('stage-links.tsv', 'client.idx', 'effects/one.rgb', 'index'):
            with self.subTest(key=key):
                old = pointer.stat()
                path = folder / key
                path.write_bytes(b'?' + path.read_bytes()[1:])
                self.assertEqual(data.publish(self.root, source=self.bank, full=key.startswith('effects/')), name)
                self.assertFalse(os.path.samestat(old, pointer.stat()))
                self.check(name=name)
                current = pointer.stat()
                self.assertEqual(data.publish(self.root, source=self.bank, full=True), name)
                self.assertTrue(os.path.samestat(current, pointer.stat()))

    def test_interrupted_notification_after_repair_is_retried(self):
        name = data.publish(self.root, source=self.bank)
        folder = self.check()
        pointer = self.home / 'current'
        before = pointer.stat()
        (folder / 'client.idx').unlink()
        write = data._write

        def interrupted(path, chunks):
            if path == pointer:
                raise OSError(errno.ENOSPC, 'Cannot replace current')
            write(path, chunks)

        with mock.patch.object(data, '_write', interrupted), self.assertRaises(OSError):
            data.publish(self.root, source=self.bank)
        self.check(name=name)  # repaired, but the renderer still has the old stamp
        self.assertTrue(os.path.samestat(before, pointer.stat()))
        self.assertTrue((folder / '.repair').exists())
        data.publish(self.root, source=self.bank)
        self.assertFalse(os.path.samestat(before, pointer.stat()))
        self.assertFalse((folder / '.repair').exists())
        self.check(name=name)

    def test_repair_can_reuse_the_other_regions_verified_file(self):
        masterdata(self.root, BASE[:1], 'jp')
        name = data.publish(self.root, source=self.bank)
        data.publish(self.root, region='jp')
        other = data.current(self.root, 'jp')
        links = (other / data.LINKS).read_bytes()
        (self.check() / 'effects/one.rgb').unlink()
        self.assertEqual(data.publish(self.root), name)
        (self.check(name=name) / 'client.idx').unlink()
        with mock.patch.object(data.os, 'link', side_effect=OSError(errno.EPERM, 'no links')):
            self.assertEqual(data.publish(self.root), name)
        self.check(name=name)
        self.assertEqual((other / data.LINKS).read_bytes(), links)

    def test_missing_index_and_failed_repair_keep_the_live_files(self):
        name = data.publish(self.root, source=self.bank)
        folder = self.check()
        (folder / 'index').unlink()
        (folder / 'client.idx').unlink()
        (self.bank / 'client.idx').write_bytes(b'bad')
        with self.assertRaises(ValueError):
            data.publish(self.root, source=self.bank)
        self.assertEqual((self.home / 'current').read_text().strip(), name)
        self.assertEqual((folder / 'effects/one.rgb').read_bytes(), self.files['effects/one.rgb'])
        self.assertEqual((folder / data.LINKS).read_bytes(), table(BASE))
        (self.bank / 'client.idx').write_bytes(self.files['client.idx'])
        data.publish(self.root, source=self.bank)
        self.check(name=name)

    def test_repairs_the_active_set_in_place(self):
        name = data.publish(self.root, source=self.zip())
        folder = data.current(self.root)
        (folder / 'inputs/0220.bin').unlink()
        (folder / 'stage-links.tsv').write_bytes(b'')
        self.assertEqual(data.publish(self.root, source=self.zip()), name)
        self.check()
        (folder / 'inputs/0220.bin').write_bytes(b'b' * 5000)  # same size: only full reads it
        data.publish(self.root, source=self.zip(), full=True)
        self.check()
        (folder / 'index').write_bytes(b'')
        data.publish(self.root, source=self.zip())
        self.check()

    def test_not_enough_space(self):
        first = data.publish(self.root, source=self.zip())
        masterdata(self.root, BASE[:1])
        full = mock.Mock(return_value=mock.Mock(free=10))
        with mock.patch.object(data.os, 'link', side_effect=OSError(errno.EPERM, 'no links')), \
                mock.patch.object(data.shutil, 'disk_usage', full), self.assertRaisesRegex(OSError, 'free space'):
            data.publish(self.root, source=self.zip())
        self.check(name=first)
        self.assertEqual([p.name for p in (self.home / 'sets').iterdir()], [first])

    STEPS = ('fsync', 'replace', 'rename', 'link', 'mkdir', 'unlink', 'rmdir')

    def failing(self, step, action):
        """Patch every operation that changes the disk; the given one (from 1) acts instead."""
        count = [0]

        def wrap(original):
            def call(*args, **kwargs):
                count[0] += 1
                if count[0] == step:
                    action()
                return original(*args, **kwargs)
            return call
        patches = [mock.patch.object(os, name, wrap(getattr(os, name))) for name in self.STEPS]
        return patches, count

    def scenario(self, hard_links):
        """State before the interrupted run: set A active, the masterdata already asks for B."""
        shutil.rmtree(self.home, ignore_errors=True)
        masterdata(self.root)
        first = data.publish(self.root, source=self.source)
        if not hard_links:
            (data.current(self.root) / 'effects/one.rgb').unlink()  # B has to read the source
        masterdata(self.root, BASE[:2])
        return first

    def settle(self, first, hard_links):
        """After an interruption: A or B complete; the next run always ends in B alone."""
        name = (self.home / 'current').read_text().strip()
        if name == first:
            if hard_links:
                self.check(name=first)
        else:
            self.check(BASE[:2])
        second = data.publish(self.root, source=self.source)
        self.check(BASE[:2], second)
        self.assertEqual([p.name for p in (self.home / 'sets').iterdir()], [second])
        self.assertFalse(list(self.home.rglob('*.part')))
        return name != first

    def test_failure_at_every_step(self):
        self.source = self.zip()
        for hard_links in (True, False):
            step, switched = 0, []
            while True:
                step += 1
                first = self.scenario(hard_links)

                def fail():
                    raise OSError(errno.ENOSPC, 'No space left on device')
                patches, count = self.failing(step, fail)
                for patch in patches:
                    patch.start()
                try:
                    data.publish(self.root, source=self.source)
                except OSError as error:
                    self.assertEqual(error.errno, errno.ENOSPC)
                finally:
                    for patch in patches:
                        patch.stop()
                if count[0] < step:
                    break
                switched.append(self.settle(first, hard_links))
            self.assertGreater(step, 15)
            self.assertIn(False, switched)  # a refused hard link or cleanup is not fatal
            self.assertIn(True, switched)

    @unittest.skipUnless(hasattr(os, 'fork'), 'needs fork')
    def test_killed_at_every_step(self):
        self.source = self.zip()
        for hard_links in (True, False):
            step, switched = 0, []
            while True:
                step += 1
                first = self.scenario(hard_links)
                child = os.fork()
                if not child:
                    patches, count = self.failing(step, lambda: os._exit(9))
                    for patch in patches:
                        patch.start()
                    data.publish(self.root, source=self.source)
                    os._exit(0)
                if os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 0:
                    break
                switched.append(self.settle(first, hard_links))
            self.assertGreater(step, 15)
            self.assertEqual(switched, sorted(switched))  # old, old, ..., new, new

    def test_refresh_reports_and_never_raises(self):
        lines = []
        data.refresh(self.root, lines.append)
        self.assertEqual(lines, [])  # not a server for the iOS files
        self.assertFalse(self.home.exists())
        data.configure(self.zip())
        data.refresh(self.root, lines.append)
        data.refresh(self.root, lines.append)
        self.assertEqual(len(lines), 1)
        self.check()
        data.configure(self.work / 'gone.zip')
        masterdata(self.root).write_bytes(b'not a database')
        data.refresh(self.root, lines.append)
        self.assertIn('not updated', lines[-1])
        self.check()

    def test_a_finished_tool_job_republishes(self):
        from adminui.jobs import JobManager
        first = data.publish(self.root, source=self.zip())
        manager = JobManager(self.root)
        job = manager.create('stages')
        manager.run_async(job, lambda job: masterdata(self.root, BASE[:2]) and 'changed').join(20)
        self.assertEqual(job.status, 'done')
        self.assertNotEqual(self.check(BASE[:2]).name, first)
        self.assertTrue(any('SIFAC runtime data updated' in event.get('line', '') for event in job._events))
        plain = self.work / 'plain'  # a server that never had these files
        masterdata(plain)
        job = JobManager(plain).create('stages')
        manager.run_async(job, lambda job: 'ok').join(20)
        self.assertFalse((plain / 'sifac-runtime').exists())

    def test_stage_table_matches_the_client_side_copy(self):
        spec = importlib.util.spec_from_file_location(
            'stage_links', ROOT / 'sifas-client/ci/sifas_mv_export/sifac/stage_links.py')
        copy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(copy)
        path = masterdata(self.root)
        self.assertEqual(data.QUERY.split(), copy.QUERY.split())
        self.assertEqual(data.stage_links(path), table(BASE))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE m_live_stage SET scene_name = 'a\tb' WHERE id = 3")
        with self.assertRaisesRegex(ValueError, 'unusable stage name'):
            data.stage_links(path)


@unittest.skipUnless(os.environ.get('SIFAC_INPUTS'), 'SIFAC_INPUTS is not set (sifac-runtime.zip)')
class RealInputs(unittest.TestCase):
    def test_0220_and_a_stage_reassignment(self):
        source = Path(os.environ['SIFAC_INPUTS'])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            masterdata(root)
            data.publish(root, source=source)
            first = data.current(root)
            self.assertEqual((first / 'stage-links.tsv').read_bytes(), table(BASE))
            swapped = [(93220, 9322001, 3), (93220, 9322002, 11), (93220, 9322003, 3)]
            masterdata(root, swapped)
            data.publish(root)
            second = data.current(root)
            self.assertNotEqual(first, second)
            self.assertFalse(first.exists())
            self.assertEqual((second / 'stage-links.tsv').read_bytes(), table(swapped))
            files, size = data.verify(second)
            self.assertEqual(files, 248)
            print(f'\n{files} files, {size} bytes in {second.name}')


if __name__ == '__main__':
    unittest.main()
