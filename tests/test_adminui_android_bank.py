"""Dedicated Android slots, with optional 17.45 private catalog tests."""
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

from adminui.tools import sifac_android_data as data, sifac_common as bank, sifac_units as units


class AndroidBank(unittest.TestCase):
    def test_missing_or_truncated_bank(self):
        with tempfile.TemporaryDirectory() as tmp:
            apk = Path(tmp) / "base.apk"
            with patch.object(data, "installed_apk", return_value=apk):
                self.assertFalse(data.available())
                with zipfile.ZipFile(apk, "w") as z:
                    z.writestr("assets/sifac-android.json", "{}")
                with self.assertRaises(ValueError):
                    bank.metadata()

    def test_read_slots_by_stage_master(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE m_live_mv(live_id,live_stage_master_id,position,live_3d_asset_master_id);
            CREATE TABLE m_live_3d_asset(id,live_stage_master_id);
            CREATE TABLE m_live_stage(id,stage_model_asset_path);
            INSERT INTO m_live_stage VALUES (1900000001,'sfbody_st001_a'),(1900000002,'sfbody_st002_b'),
                                            (1900000003,'sfbody_st003_c');
            INSERT INTO m_live_3d_asset VALUES (101,1900000001),(102,1900000002),(103,1900000003);
            INSERT INTO m_live_mv VALUES (1,1000601,3,103),(1,1000702,1,102),(1,1000801,2,101);
        """)
        with patch.object(bank, "groups", return_value={1: 1}), patch.object(bank, "stage_numbers", return_value=[1, 2, 3]):
            self.assertEqual(bank.read_slots(db, {}, 1), (2, 1, 3))
            db.execute('UPDATE m_live_mv SET live_3d_asset_master_id=101 WHERE position=1')
            with self.assertRaises(ValueError):
                bank.read_slots(db, {}, 1)

    @unittest.skipUnless(os.environ.get("ANDROID_BANK_APK"), "private Android bank not supplied")
    def test_private_bank(self):
        with patch.object(data, "installed_apk", return_value=Path(os.environ["ANDROID_BANK_APK"])):
            info = bank.metadata()
            self.assertEqual(bank.revision(info), bank.HASH)
            self.assertEqual(len(bank.groups(info)), 65)
            self.assertEqual(len(bank.stage_numbers(info)), 30)
            install, select = bank.tools()
            self.assertEqual(install["id"], "sifac_common_install")
            self.assertEqual(len(select["fields"][0]["options"]), 65)
            with tempfile.TemporaryDirectory() as work:
                root = Path(work)
                path = root / "assets/db/gl/masterdata.db"
                path.parent.mkdir(parents=True)
                db = sqlite3.connect(path)
                self.addCleanup(db.close)
                tables = info['tables']['masterdata.db']
                for table in ('m_live', 'm_live_mv', 'm_live_3d_asset', 'm_live_stage',
                              'm_live_difficulty', '_elichika_sifac_song'):
                    cols, rows = tables[table]
                    db.execute('CREATE TABLE '+table+'('+','.join('"'+c+'"' for c in cols)+')')
                    db.executemany('INSERT INTO '+table+' VALUES ('+','.join('?'*len(cols))+')',rows)
                db.execute('CREATE TABLE _elichika_sifac_bank(id TEXT PRIMARY KEY,snapshot BLOB NOT NULL)')
                db.execute('INSERT INTO _elichika_sifac_bank VALUES (?,?)',(bank.HASH,zlib.compress(units.encode(info))))
                db.commit()
                for live, group in bank.groups(info).items():
                    old = bank.read_slots(db, info, live)
                    new = (101, 102, 103) if group >= 100 else (1, 2, 3)
                    bank.choose_slots(root, info, live, new, old)
                    self.assertEqual(bank.read_slots(db, info, live), new)
                    with self.assertRaises(ValueError):
                        bank.choose_slots(root, info, live, old, old)
                    bank.choose_slots(root, info, live, old, new)
                    self.assertEqual(bank.read_slots(db, info, live), old)
