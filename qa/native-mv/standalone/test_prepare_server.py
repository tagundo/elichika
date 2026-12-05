import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from prepare_server import verify_native_picker_layout


class StandalonePickerLayoutTest(unittest.TestCase):
    def test_rejects_a_single_slot_and_accepts_the_three_packaged_native_slots_without_writes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "assets/db/gl/masterdata.db"
            catalog.parent.mkdir(parents=True)
            stock = [(12035, 1000702, 1, 1203501), (12035, 1000801, 2, 1203502), (12035, 1000601, 3, 1203503)]
            original = (93000, 1000601, 1, 9300001)
            with sqlite3.connect(catalog) as db:
                db.execute("CREATE TABLE m_live_mv (live_id,live_stage_master_id,position,live_3d_asset_master_id, "
                           "PRIMARY KEY (live_id,live_stage_master_id))")
                db.executemany("INSERT INTO m_live_mv VALUES (?,?,?,?)", [*stock, original])
            installed = {"liveId": 93000, "assetId": 9300001, "pickerStageId": 1000601}
            with self.assertRaisesRegex(ValueError, "must install three native picker slots"):
                verify_native_picker_layout(root, installed)
            packaged = (original, (93000, 1000702, 2, 9300001), (93000, 1000801, 3, 9300001))
            with sqlite3.connect(catalog) as db:
                db.executemany("INSERT INTO m_live_mv VALUES (?,?,?,?)", packaged[1:])
            before = catalog.read_bytes()
            verify_native_picker_layout(root, installed)
            self.assertEqual(catalog.read_bytes(), before)
            with sqlite3.connect(catalog) as db:
                read = "SELECT * FROM m_live_mv WHERE live_id=? ORDER BY position"
                self.assertEqual(db.execute(read, (12035,)).fetchall(), stock)
                self.assertEqual(db.execute(read, (93000,)).fetchall(), list(packaged))


if __name__ == "__main__":
    unittest.main()
