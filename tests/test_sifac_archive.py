"""Archive tests use synthetic MV bytes, GL fixtures and no external access."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from adminui.jobs import Job
from adminui.tools import sifac_archive as archive, sifac_github as trial
from mv_pack_fixture import write_pack, Song, make_stock, install, dump


class ArchiveTrialTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"SUKUSTA_BACKUP_ROOT": str(self.tmp / "backup")}))
        self.root = self.tmp / "root"
        make_stock(self.root)
        self.old = Song(93004)
        self.new = Song(93004, revision=2, variants={"stage": "verified"})
        self.oldfile = write_pack(self.tmp / "old.sifasmv", self.old)
        self.file = write_pack(self.tmp / "new.sifasmv", self.new, predecessors=[self.old])
        self.row = trial.describe(self.file, "", False)
        del self.row["path"]
        self.doc = dict(schema="elichika.archive-trial/1", songs=[self.row], stages=[])
        self.parsed = archive.parse(json.dumps(self.doc).encode())
        self.key = self.row["song"]["sha256"]
        self.params = dict(archive=True, revision=self.parsed[0], pack=self.key)
        self.enterContext(patch.object(archive.mv, "_root", return_value=self.root))
        self.stop = self.enterContext(patch.object(archive.serverctl, "installation_server"))
        self.job = Job("fake", trial.TOOL)

    def test_cannot_install_update_alone(self):
        with patch.object(archive, "read", return_value=self.parsed), patch.object(archive, "fetch") as fetch:
            self.assertEqual(archive.options(False, "en")["choices"][0]["state"], "incompatible")
            with self.assertRaises(ValueError):
                trial.run(self.job, self.params)
        self.stop.assert_not_called()
        fetch.assert_not_called()

    def test_list_changes_during_download(self):
        install(self.root, self.oldfile)
        before = dump(self.root)
        with patch.object(archive, "read", side_effect=[self.parsed, ("changed", {}, {})]), \
                patch.object(archive, "fetch", return_value={self.key: self.file}):
            with self.assertRaises(ValueError):
                trial.run(self.job, self.params)
        self.stop.assert_not_called()
        self.assertEqual(dump(self.root), before)

    def test_verified_upgrade(self):
        install(self.root, self.oldfile)
        with patch.object(archive, "read", return_value=self.parsed), \
                patch.object(archive, "fetch", return_value={self.key: self.file}), \
                patch.object(trial, "Reader") as github:
            self.assertEqual(archive.options(False, "en")["choices"][0]["state"], "update")
            trial.run(self.job, self.params)
            self.assertEqual(archive.options(False, "en")["choices"][0]["state"], "installed")
            github.assert_not_called()

    def test_ambiguous_or_untrusted_list(self):
        for bad in [dict(self.doc, url="https://example.org"), dict(self.doc, songs=[self.row, self.row]),
                    dict(self.doc, songs=[dict(self.row, replaces=[])]),
                    dict(self.doc, songs=[dict(self.row, song=dict(self.row["song"], file="../path"))])]:
            with self.assertRaises(ValueError):
                archive.parse(json.dumps(bad).encode())

    def test_stage_needs_verified_base_and_asset(self):
        cases = json.loads((Path(__file__).parent / 'fixtures/sifac_stage_link_cases.json').read_bytes())
        stage = next(x['stage'] for x in cases if x['name'] == 'one_song_stage_and_two_timelines')
        self.doc["stages"].append(stage)
        link, = stage["link"]["songs"]
        link.update(live_id=93004, base=self.new.digest)
        link["assets"][-1][4:6] = [stage["sha256"], stage["size"]]
        self.assertEqual(len(archive.parse(json.dumps(self.doc).encode())[2]), 1)
        link["assets"][-1][5] += 1
        with self.assertRaises(ValueError):
            archive.parse(json.dumps(self.doc).encode())
