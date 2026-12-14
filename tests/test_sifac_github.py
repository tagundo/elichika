"""Private GitHub channel tests. All remote responses are simulated."""
from contextlib import closing
from hashlib import sha256
import sqlite3
import mv_song_ledger
import mv_song_cleanup
import os
import mv_song_pack
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from adminui.jobs import Job
from adminui.server import Handler
from adminui.tools import sifac_github as trial
from adminui.tools import sifac_stage_download as stages
from mv_pack_fixture import write_pack, Song, make_stock, GL, install, dump
import sifac_song_packs as public


class Reply(io.BytesIO):
    def __init__(self, url, data):
        super().__init__(data)
        self.url, self.status, self.headers = url, 200, {"Content-Length": str(len(data))}

    def geturl(self):
        return self.url


class GitHubTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        old = Song(93004)
        new = Song(93004, revision=2)
        name = "0004/SIFAC-0004-B2-st005.sifasmv"
        self.pack = write_pack(self.root/name, new, predecessors=[old])
        self.item = trial.describe(self.pack, name, False)
        self.doc = dict(schema="sifac-github/1", commit="1"*40, packs=[self.item])
        self.old = old.digest
        self.new = new.digest
        self.secret = "github_pat_" + "example_"*5

    def test_offer_only_the_verified_update(self):
        self.assertEqual(trial.status(self.item, None), "incompatible")
        self.assertEqual(trial.status(dict(self.item, fresh=True), None), "new")
        self.assertEqual(trial.status(self.item, self.old), "update")
        self.assertEqual(trial.status(self.item, self.new), "installed")
        self.assertEqual(trial.status(self.item, "a"*64), "incompatible")

    def test_reject_bad_manifests(self):
        bad = [dict(self.doc, commit="main"), dict(self.doc, packs=[self.item]*2)]
        for values in (dict(path="../elsewhere"),dict(path="https://github.com/path"),
                       dict(path="0005/SIFAC-0005-B2-st005.sifasmv"),dict(replaces=[self.new]),
                       dict(fresh="yes"),dict(replaces=[]),dict(song=dict(self.item["song"], size=101 << 20))):
            bad.append(dict(self.doc, packs=[dict(self.item, **values)]))
        for case in bad:
            with self.assertRaises(ValueError):
                trial.parse(json.dumps(case).encode())
        with self.assertRaises(ValueError):
            trial.parse(b'{"schema":"a","schema":"b"}')

    def test_credential_restricted_to_api(self):
        reader = trial.Reader(self.secret)
        request = Request(trial._url(trial.INDEX,trial.BRANCH))
        with patch.object(reader._opener, 'open', return_value=Reply(request.full_url,b'ok')):
            reader.open(request, 30)
        self.assertEqual(request.get_header('Authorization'), 'Bearer '+self.secret)
        self.assertNotIn('Authorization', request.headers)
        self.assertNotIn(self.secret, request.full_url)
        with self.assertRaises(ValueError):
            reader.open(Request('https://example.com/'),30)
        with self.assertRaises(ValueError):
            trial._NoRedirect().redirect_request(request,None,302,'',{},'https://example.com/')
        with self.assertRaises(ValueError):
            trial.Reader('invalid\nheader')

    def test_no_credential_in_errors(self):
        reader = trial.Reader(self.secret)
        with patch.object(reader._opener,'open',side_effect=OSError(self.secret)):
            with self.assertRaises(ValueError) as got:
                reader.index()
        self.assertNotIn(self.secret,str(got.exception))

    def test_retry_temporary_error_but_never_retry_access_denied(self):
        reader = trial.Reader(self.secret)
        url = trial._url(trial.INDEX, trial.BRANCH)
        with patch.object(trial.time, "sleep"), patch.object(reader._opener, "open", side_effect=[
            HTTPError(url, 503, "", {}, None), Reply(url, json.dumps(self.doc).encode()),
            HTTPError(url, 403, "", {}, None)
        ]) as get:
            self.assertEqual(reader.index()[1], self.doc)
            with self.assertRaises(ValueError):
                reader.index()
            self.assertEqual(get.call_count, 3)

    def test_official_host_list_unchanged(self):
        self.assertTrue(public.url_refusal(trial.BASE))
        self.assertTrue(public.url_refusal("https://other.example/"))

    def test_ignore_range_and_keep_public_cache_separate(self):
        reader = trial.Reader('')
        folder = self.root/'sifac-github-test'
        folder.mkdir()
        (folder/(self.item['song']['file']+'.part')).write_bytes(b'incorrect')
        api=trial._url(self.item['path'],self.doc['commit'])
        with patch.object(reader._opener,'open',return_value=Reply(api,self.pack.read_bytes())) as get:
            path,fetched=trial.transfer(reader,self.doc,self.item,folder,Job('fake',trial.TOOL))
            self.assertTrue(fetched)
            request=get.call_args.args[0]
            self.assertEqual(request.full_url,api)
            self.assertFalse(request.has_header("Authorization"))
            self.assertEqual(request.get_header("Range"),"bytes=9-")
            self.assertEqual(path.read_bytes(),self.pack.read_bytes())
            self.assertFalse(trial.transfer(reader,self.doc,self.item,folder,Job('fake',trial.TOOL))[1])
            self.assertEqual(get.call_count,1)

    def test_abort_when_list_changed(self):
        params=dict(token=self.secret, revision="wrong",pack=self.item['song']['sha256'])
        with patch.object(trial.Reader,'index',return_value=('revision',self.doc)), patch.object(trial,'transfer') as download:
            with self.assertRaisesRegex(ValueError,'test list changed'):
                trial.run(Job('fake',trial.TOOL),params)
        self.assertNotIn('token',params)
        download.assert_not_called()

    def test_wrong_version_never_stops_server(self):
        params=dict(token='',revision='revision',pack=self.item['song']['sha256'])
        with patch.object(trial.Reader,'index',return_value=('revision',self.doc)), \
                patch.object(trial.mv_download,'_root',return_value=self.root), \
                patch.object(trial.serverctl,'installation_server') as server,patch.object(trial,'transfer') as download:
            with self.assertRaisesRegex(ValueError,'Incompatible'):
                trial.run(Job('fake',trial.TOOL),params)
        server.assert_not_called()
        download.assert_not_called()

    def test_cancel_does_not_install(self):
        params=dict(token='',revision='revision',pack=self.item['song']['sha256'])
        with patch.object(trial.Reader,'index',return_value=('revision',self.doc)), \
                patch.object(trial.mv_download,'_root',return_value=self.root), \
                patch.object(trial,'_current',return_value=self.old), \
                patch.object(trial.serverctl,'installation_server') as server:
            job=Job('fake',trial.TOOL)
            job.cancel_event.set()
            self.assertIn('Cancelled',trial.run(job,params))
        server.assert_not_called()

    def test_both_routes_require_same_origin_and_json(self):
        httpd = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=httpd.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(lambda:(httpd.shutdown(),thread.join(3),httpd.server_close()))
        host=f'http://127.0.0.1:{httpd.server_port}'
        for path in ['/api/sifac-test-list','/api/run/'+trial.TOOL]:
            for origin,mime in [('http://elsewhere.invalid','application/json'),(host,'text/plain')]:
                headers={'Origin':origin,'Content-Type':mime}
                with self.assertRaises(HTTPError) as got:
                    urlopen(Request(host+path,b'{}',headers),timeout=10)
                self.assertEqual(got.exception.code,403)
                got.exception.close()


class PrivateStageTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cases = json.loads((Path(__file__).parent/'fixtures/sifac_stage_link_cases.json').read_bytes())
        self.stage = next(x['stage'] for x in cases if x['name']=='one_song_stage_and_two_timelines')
        self.link, = self.stage['link']['songs']
        self.link['live_id'] = 93004
        # This variant stores the common stage file only once, shared by the library and the song row.
        self.link['assets'][-1][4:6] = [self.stage['sha256'],self.stage['size']]
        path = '0004/SIFAC-0004-B1-st004.sifasmv'
        self.pack = write_pack(self.folder/path,Song(93004))
        self.item = trial.describe(self.pack,path,True)
        self.doc = dict(schema='sifac-github/1',commit='1'*40,packs=[self.item])
        self.row = dict(stage=self.stage,pack=self.item['song']['sha256'])
        self.data = dict(schema='sifac-github-stages/1',offers=[self.row])

    def test_reject_stale_wrong_or_unlisted_sources(self):
        def parse():
            return stages.parse(json.dumps(self.data).encode(),self.doc)
        self.assertEqual(list(parse()),[self.row['pack']])
        for obj,changes in [(self.data,dict(offers=[self.row]*2)),(self.row,dict(pack='0'*64)),
                            (self.row,dict(url='https://example.org/')), (self.link,dict(live_id=93005)),
                            (self.stage['link'],dict(stage_sha256='a'*64)),(self.stage,dict(file='../bad')),
                            (self.link,dict(base=self.item['song']['catalogs'][0]))]:
            with patch.dict(obj,changes), self.assertRaises(ValueError):
                parse()

    def test_merge_preserves_other_songs_and_refuses_conflicting_stage(self):
        old = stages.merged([], self.stage)
        other = json.loads(json.dumps(self.stage))
        other['link']['songs'][0]['live_id'] += 1
        merged = stages.merged(old['stages'],other)
        self.assertEqual([r['live_id'] for r in stages.checked(merged)['st004']], [93004,93005])
        with self.assertRaises(ValueError):
            stages.merged(merged['stages'],dict(other,version=2))
        with self.assertRaises(ValueError):
            stages.checked(dict(merged,github_release_tag='different'))

    def test_single_song_stage_upgrade_cannot_displace_shared_version(self):
        import sifac_stage_library as library
        new = json.loads(json.dumps(self.stage))
        new['version'] += 1
        new['pack_name'] = library.pack_name(new['id'], new['version'], new['sha256'])
        new['file'] = library.file_name(new['pack_name'])
        upgraded = stages.merged([self.stage],new)
        self.assertEqual(upgraded['stages'], [new])
        with self.assertRaises(ValueError):
            stages.merged([new],self.stage)
        other=json.loads(json.dumps(self.stage))
        other['link']['songs'][0]['live_id'] += 1
        shared=stages.merged([self.stage],other)
        with self.assertRaises(ValueError):
            stages.merged(shared['stages'],new)

    def test_wrong_payload_does_not_publish_stage_or_replace_song(self):
        item,stage,link = stages.parse(json.dumps(self.data).encode(),self.doc)[self.row['pack']]
        make_stock(self.folder)
        before=dump(self.folder)
        with patch.object(stages,'state',return_value='new'), self.assertRaises(ValueError):
            stages.install(self.folder,self.pack,item,stage,link,Job('fake',trial.TOOL))
        self.assertEqual(before,dump(self.folder))
        self.assertEqual(stages.current(self.folder),[])

    def test_modified_or_linked_installation_record_is_rejected(self):
        folder=self.folder/stages.FOLDER
        folder.mkdir()
        path=folder/'installed'
        data=json.dumps(stages.library([self.stage])).encode()
        path.write_bytes(sha256(data).hexdigest().encode()+b'\n'+data)
        self.assertEqual(stages.current(self.folder),[self.stage])
        path.write_bytes(path.read_bytes()+b' ')
        with self.assertRaises(ValueError):
            stages.current(self.folder)
        path.unlink()
        path.symlink_to(self.pack)
        with self.assertRaises(ValueError):
            stages.current(self.folder)

    def test_stale_stage_list_cannot_install_song_instead(self):
        params=dict(stages=True,token='',revision='stale',pack=self.row['pack'])
        with patch.object(stages,'read',return_value=('new',self.doc,{})), \
                patch.object(trial.mv_download,'_root',return_value=self.folder), \
                patch.object(trial,'transfer') as transfer, patch.object(trial.serverctl,'installation_server') as stop:
            with self.assertRaisesRegex(ValueError,'test list changed'):
                trial.run(Job('fake',trial.TOOL),params)
        transfer.assert_not_called()
        stop.assert_not_called()
        self.assertNotIn('token',params)


class LocalUpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder/'runtime'
        make_stock(self.root)
        self.old = Song(93004)
        self.new = Song(93004, revision=3, variants={"stage":"replacement"})
        self.path = "0004/SIFAC-0004-B3-st005.sifasmv"
        self.file = write_pack(self.folder/self.path, self.new)
        self.item = dict(trial.describe(self.file, self.path, True), local_bases=[self.old.digest])
        self.doc = dict(schema="sifac-github/1", commit="1"*40, packs=[self.item])
        install(self.root, write_pack(self.folder/"old.sifasmv", self.old))

        self.backups = self.folder / "backups"
        self.enterContext(patch.dict(os.environ, {"SUKUSTA_BACKUP_ROOT": str(self.backups)}))
        self.retired, = self.old.files.keys() - self.new.files.keys()

    def upgrade(self, **options):
        return trial.mv_download.install_verified(self.root, self.file, self.item["song"],
                                                  local_base_sha256=self.old.digest, **options)

    def prune(self):
        return mv_song_cleanup.prune(self.root, 93004, self.new.digest)

    def test_optional_cleanup_reclaims_only_old_stage(self):
        logs = []
        result = self.upgrade(clean=True, log=logs.append)
        self.assertTrue(logs)
        self.assertEqual(result["retiredBytes"], len(self.old.files[self.retired]))
        self.assertFalse((self.root/self.retired).exists())
        self.assertEqual(self.prune(), 0)
        for path, data in self.new.files.items():
            self.assertEqual((self.root/path).read_bytes(), data)

    def test_cleanup_default_off_and_protect_unknown_backup_or_symlink(self):
        self.upgrade()
        path = self.root / self.retired
        self.assertTrue(path.is_file())
        incomplete = self.backups / "incomplete"
        incomplete.mkdir(parents=True)
        self.assertEqual(self.prune(), 0)
        incomplete.rmdir()
        incomplete.symlink_to(self.folder)
        self.assertEqual(self.prune(), 0)
        self.assertEqual(path.read_bytes(), self.old.files[self.retired])

    def test_cleanup_keeps_shared_pack_in_other_catalog(self):
        self.upgrade()
        path = self.root / self.retired
        with closing(sqlite3.connect(self.root/GL/"asset_a_ko.db")) as db, db:
            db.execute("INSERT INTO m_asset_sound VALUES('protector',?,NULL)", (path.name,))
        self.assertEqual(self.prune(), 0)
        self.assertTrue(path.is_file())

    def test_cleanup_skips_unreadable_ledger_or_compressed_backup(self):
        self.upgrade()
        self.backups.mkdir()
        saved=self.backups / 'saved.zip'
        saved.write_bytes(b"unknown")
        self.assertEqual(self.prune(), 0)
        saved.unlink()
        with closing(sqlite3.connect(self.root/GL/"masterdata.db")) as db, db:
            db.execute(f"UPDATE {mv_song_ledger.INSTALLS} SET files='bad' WHERE state='installed'")
        self.assertEqual(self.prune(), 0)
        self.assertEqual((self.root/self.retired).read_bytes(), self.old.files[self.retired])

    def test_cleanup_keeps_changed_and_linked_files(self):
        self.upgrade()
        path = self.root / self.retired
        path.write_bytes(b"changed")
        self.assertEqual(self.prune(), 0)
        self.assertEqual(path.read_bytes(), b"changed")
        path.write_bytes(self.old.files[self.retired])
        saved = self.folder / "saved"
        path.rename(saved)
        path.symlink_to(saved)
        self.assertEqual(self.prune(), 0)
        self.assertTrue(path.is_symlink())
        self.assertEqual(saved.read_bytes(), self.old.files[self.retired])

    def test_cleanup_error_preserves_successful_upgrade(self):
        with patch.object(mv_song_cleanup, "prune", side_effect=OSError("locked")):
            self.upgrade(clean=True, log=Job("fake", trial.TOOL).log)
        self.assertEqual(trial._current(self.root, self.item), self.new.digest)

    def test_verified_local_base_without_embedded_history(self):
        revision, doc = trial.parse(json.dumps(self.doc).encode())
        self.assertFalse(self.item["replaces"])
        self.assertEqual(trial.status(self.item, self.old.digest), "incompatible")
        self.assertEqual(trial.status(self.item, self.old.digest, self.root), "update")
        with self.assertRaises(ValueError):
            install(self.root, self.file)
        params = dict(token="", revision=revision, pack=self.item["song"]["sha256"])
        with patch.object(trial.Reader, "index", return_value=(revision, doc)), \
                patch.object(trial.mv_download, "_root", return_value=self.root), \
                patch.object(trial.serverctl, "installation_server"), \
                patch.object(trial, "transfer", return_value=(self.file, True)):
            self.assertEqual(trial.options("", "en")["choices"][0]["state"], "update")
            trial.run(Job("fake", trial.TOOL), params)
            self.assertEqual(trial.options("", "en")["choices"][0]["state"], "installed")
        self.assertEqual(trial._current(self.root, self.item), self.new.digest)

    def test_no_fallback_for_damaged_or_missing_install_record(self):
        for edit in ["UPDATE %s SET catalog=x'00'", "UPDATE %s SET state='pending'", "DROP TABLE %s"]:
            with closing(sqlite3.connect(self.root/GL/"masterdata.db")) as db, db:
                db.execute(edit % mv_song_ledger.INSTALLS)
            self.assertEqual(trial.status(self.item, self.old.digest, self.root), "incompatible")
            before = dump(self.root)
            with self.assertRaisesRegex(ValueError, "cannot be verified"):
                mv_song_pack.install_package(self.root, self.file, expected_sha256=self.item["song"]["sha256"],
                                             local_base_sha256=self.old.digest)
            self.assertEqual(dump(self.root), before)

    def test_earlier_or_equal_revision_and_wrong_digest_rejected(self):
        before = dump(self.root)
        for base, song in [(self.old.digest, Song(93004, revision=1, title="changed")),
                           ("f"*64, self.new), (self.old.digest, Song(93005, revision=2))]:
            file = write_pack(self.folder/"attempt.sifasmv", song)
            with self.assertRaises(ValueError):
                mv_song_pack.install_package(self.root, file, expected_sha256=sha256(file.read_bytes()).hexdigest(),
                                             local_base_sha256=base)
            self.assertEqual(dump(self.root), before)

    def test_bad_local_lists_and_self_updates(self):
        for bases in [[self.new.digest], [self.old.digest]*2, [None], ["xxx"], "not-a-list"]:
            data = dict(self.doc, packs=[dict(self.item, local_bases=bases)])
            with self.assertRaises(ValueError):
                trial.parse(json.dumps(data).encode())

    def test_more_than_twelve_known_bases_and_skip_versions(self):
        hashes = sorted(Song(93004, revision=i).digest for i in range(1, 16))
        target = Song(93004, revision=16)
        path = "0004/SIFAC-0004-B16-st005.sifasmv"
        file = write_pack(self.folder/path, target)
        item = dict(trial.describe(file, path, True), local_bases=hashes)
        trial.parse(json.dumps(dict(self.doc, packs=[item])).encode())
        self.assertEqual(trial.status(item, self.old.digest, self.root), "update")
        mv_song_pack.install_package(self.root, file, expected_sha256=item["song"]["sha256"],
                                     local_base_sha256=self.old.digest)
        self.assertEqual(trial._current(self.root, item), target.digest)

    def test_changed_base_aborts_before_writes(self):
        params = dict(token="", revision="r", pack=self.item["song"]["sha256"])
        with patch.object(trial.Reader, "index", return_value=("r", self.doc)), \
                patch.object(trial.mv_download, "_root", return_value=self.root), \
                patch.object(trial, "_current", side_effect=[self.old.digest,"1"*64]), \
                patch.object(trial.serverctl, "installation_server"), \
                patch.object(trial, "transfer", return_value=(self.file, True)), \
                patch.object(mv_song_pack, "install_package") as apply:
            with self.assertRaisesRegex(ValueError,"test list changed"):
                trial.run(Job("fake", trial.TOOL), params)
            apply.assert_not_called()

    def test_carry_history_and_reject_missing_stage(self):
        from ci import sifac_test_catalog as publisher
        prior = "0004/SIFAC-0004-B1-st005.sifasmv"
        source = write_pack(self.folder/prior, self.old)
        old = dict(trial.describe(source, prior, True), local_bases=["e"*64])
        for rows in [[], [dict(self.item, path=self.path.replace("st005","st006"))], [dict(self.item, fresh=False)]]:
            with self.assertRaises(ValueError):
                publisher._carry(self.folder, [old], rows)
        rows = [trial.describe(self.file, self.path, True)]
        publisher._carry(self.folder, [old], rows)
        self.assertEqual(rows[0]["local_bases"], sorted([self.old.digest, "e"*64]))
        with self.assertRaises(ValueError):
            publisher._carry(self.folder, [old], [dict(old, fresh=False)])

    def test_receipt_only_download_uses_one_digest_and_saves_it(self):
        with closing(sqlite3.connect(self.root/GL/"masterdata.db")) as db, db:
            db.execute(f"DROP TABLE {mv_song_ledger.INSTALLS}")
        item = dict(self.item, archived=True)
        revision, doc = trial.parse(json.dumps(dict(self.doc, packs=[item])).encode())
        self.assertEqual(trial.status(item, self.old.digest, self.root), "update")
        params = dict(token="", revision=revision, pack=item["song"]["sha256"])
        with patch.object(trial.Reader, "index", return_value=(revision, doc)), \
                patch.object(trial.mv_download, "_root", return_value=self.root), \
                patch.object(trial.serverctl, "installation_server"), \
                patch.object(trial.Reader, "catalog", return_value=self.old.catalog) as read, \
                patch.object(trial, "transfer", return_value=(self.file, True)):
            trial.run(Job("fake", trial.TOOL), params)
            read.assert_called_once_with(doc["commit"], self.old.digest)
        with closing(sqlite3.connect(self.root/GL/"masterdata.db")) as db:
            states = {r["digest"]:r["state"] for r in mv_song_ledger.entries(db)}
        self.assertEqual(states, {self.new.digest:"installed", self.old.digest:"predecessor"})

    def test_archive_cannot_override_corruption_or_editor_install(self):
        item = dict(self.item, archived=True)
        for edit in [f"UPDATE {mv_song_ledger.INSTALLS} SET catalog=x'00'",
                     f"UPDATE {mv_song_ledger.INSTALLS} SET target='editor'"]:
            with closing(sqlite3.connect(self.root/GL/"masterdata.db")) as db, db:
                db.execute(edit)
            self.assertEqual(trial.status(item, self.old.digest, self.root), "incompatible")
            with self.assertRaisesRegex(ValueError, "cannot be verified"):
                mv_song_pack.install_package(self.root, self.file, expected_sha256=item["song"]["sha256"],
                                             local_base_sha256=self.old.digest, archived_base=self.old.catalog)

    def test_catalog_read_pinned_and_checked(self):
        reader = trial.Reader("")
        commit, digest = self.doc["commit"], self.old.digest
        url = trial._url("catalogs/" + digest + ".json", commit)
        with patch.object(reader._opener, "open", return_value=Reply(url, self.old.catalog)) as get:
            self.assertEqual(reader.catalog(commit, digest), self.old.catalog)
            self.assertEqual(get.call_args.args[0].full_url, url)
        with patch.object(reader._opener, "open", return_value=Reply(url, self.new.catalog)):
            with self.assertRaises(ValueError):
                reader.catalog(commit, digest)

    def test_publish_without_previous_snapshot_in_new_pack(self):
        import subprocess
        from ci import sifac_test_catalog as publisher
        def git(*args):
            subprocess.run(["git", "-C", self.folder, "-c", "user.name=Tests",
                            "-c", "user.email=test@example.invalid", *args], check=True)
        git("init", "-q")
        old_path = "0004/SIFAC-0004-B1-st005.sifasmv"
        write_pack(self.folder/old_path, self.old)
        publisher.archive(self.folder, [old_path])
        git("add", old_path, "catalogs")
        git("commit", "-qm", "first")
        index = self.folder/trial.INDEX
        index.write_bytes(publisher.build(self.folder, [old_path], []))
        publisher.archive(self.folder, [self.path])
        git("add", trial.INDEX, self.path, "catalogs")
        git("commit", "-qm", "new pack, original list")
        index.write_bytes(publisher.build(self.folder, [self.path], []))
        _, doc = trial.parse(index.read_bytes())
        self.assertEqual(doc["packs"], [dict(self.item, archived=True)])
        git("add", trial.INDEX)
        git("commit", "-qm", "updated list")
        self.assertEqual(trial.parse(publisher.build(self.folder, [self.path], []))[1]["packs"], doc["packs"])

    def test_active_stage_and_edited_song_block_before_download(self):
        import sifac_stage_links as links
        with closing(sqlite3.connect(self.root/GL/"masterdata.db")) as db, db:
            db.execute(f"CREATE TABLE {links.APPLIED_TABLE} (live_id PRIMARY KEY, stage_id)")
            db.execute(f"INSERT INTO {links.APPLIED_TABLE} VALUES (93004, 'st011')")
        with patch.object(trial.Reader, 'index', return_value=('r', self.doc)), \
                patch.object(trial.mv_download, '_root', return_value=self.root), \
                patch.object(trial.serverctl, 'installation_server') as stop, patch.object(trial,'transfer') as get:
            for reason in ('stage', 'edited'):
                self.assertEqual(trial.options('', 'en')['choices'][0]['state'], reason)
                with self.assertRaises(ValueError) as error:
                    trial.run(Job('id',trial.TOOL),dict(token='', revision='r', pack=self.item['song']['sha256']))
                self.assertEqual(str(error.exception), trial.BLOCKS[reason])
                with closing(sqlite3.connect(self.root/GL/"masterdata.db")) as db, db:
                    db.execute(f"DELETE FROM {links.APPLIED_TABLE}")
                    db.execute("UPDATE _elichika_mv_studio_song SET title='edited' WHERE live_id=93004")
            stop.assert_not_called()
            get.assert_not_called()

    def test_legacy_retry_requires_matching_pending_pack_and_catalog(self):
        with closing(sqlite3.connect(self.root/GL/"masterdata.db")) as db, db:
            db.execute(f"DROP TABLE {mv_song_ledger.INSTALLS}")
        item = dict(self.item, archived=True)
        with patch.object(mv_song_pack, '_publish', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                trial.mv_download.install_verified(self.root,self.file,item['song'],local_base_sha256=self.old.digest,
                                                    archived_base=self.old.catalog)
        self.assertEqual(trial.status(item,self.old.digest,self.root), "update")
        for key, value in [('sha256','0'*64), ('catalogs',['1'*64])]:
            other = dict(item, song=dict(item['song'], **{key:value}))
            self.assertEqual(trial.status(other,self.old.digest,self.root), "incompatible")
        trial.mv_download.install_verified(self.root,self.file,item['song'],local_base_sha256=self.old.digest,
                                            archived_base=self.old.catalog)
        self.assertEqual(trial._current(self.root,item),self.new.digest)

    def test_exception_after_publish_restores_catalog_and_files(self):
        before = dump(self.root)
        hashes = {p:sha256(p.read_bytes()).hexdigest() for p in (self.root/'static').iterdir()}
        with patch.object(mv_song_ledger,'record_installed',side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                trial.mv_download.install_verified(self.root,self.file,self.item['song'],local_base_sha256=self.old.digest)
        self.assertEqual(before,dump(self.root))
        self.assertEqual(hashes,{p:sha256(p.read_bytes()).hexdigest() for p in (self.root/'static').iterdir()})

    def test_last_list_display_only_when_offline(self):
        data=json.dumps(self.doc).encode()
        with patch.object(trial.mv_download,'_root',return_value=self.root), patch.object(
                trial.Reader,'open',return_value=io.BytesIO(data)):
            online = trial.options('', 'en')
        with patch.object(trial.mv_download,'_root',return_value=self.root), patch.object(
                trial.Reader,'open',side_effect=ValueError('offline')), patch.object(trial,'transfer') as get:
            offline=trial.options('', 'en')
            self.assertTrue(offline['offline'])
            self.assertIsNone(offline['revision'])
            self.assertEqual(online['choices'],offline['choices'])
            with self.assertRaises(ValueError):
                trial.run(Job('id',trial.TOOL),dict(token='',revision=online['revision'],pack=self.item['song']['sha256']))
            get.assert_not_called()
            (self.root/'.sifac-github-list/last-list.json').write_bytes(b'broken')
            with self.assertRaises(ValueError):
                trial.options('', 'en')

    def test_split_download_checks_part_and_final_digests(self):
        data=self.file.read_bytes()
        size=(len(data)+2)//3
        chunks=[data[i:i+size] for i in range(0,len(data),size)]
        parts=[sha256(b).hexdigest() for b in chunks]
        item=dict(self.item,parts=parts)
        reader=trial.Reader('')
        def fetch(request,timeout):
            n=int(request.full_url.split('/')[-1].split('.')[0])
            return Reply(request.full_url,chunks[n])
        def run(i):
            return trial.transfer(reader,self.doc,i,self.folder/'cache',Job('id',trial.TOOL))
        with patch.object(trial,'PART_SIZE',size), patch.object(trial,'SINGLE_LIMIT',size), \
                patch.object(reader._opener,'open',side_effect=fetch):
            trial.parse(json.dumps(dict(self.doc,packs=[item])).encode())
            with self.assertRaises(public.DownloadError):
                run(dict(item,parts=[parts[0],"0"*64,parts[2]]))
            with self.assertRaises(public.DownloadError):
                run(dict(item,song=dict(item['song'],sha256='0'*64)))
            file, fetched=run(item)
            self.assertTrue(fetched)
            self.assertEqual(file.read_bytes(),data)
            self.assertFalse(run(item)[1])
