import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from prepare_server import match_native_picker_layout


class StandalonePickerLayoutTest(unittest.TestCase):
    def test_keeps_the_existing_picker_and_asset_while_filling_stock_native_slots(self):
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
            match_native_picker_layout(root, installed)
            match_native_picker_layout(root, installed)
            with sqlite3.connect(catalog) as db:
                read = "SELECT * FROM m_live_mv WHERE live_id=? ORDER BY position"
                self.assertEqual(db.execute(read, (12035,)).fetchall(), stock)
                self.assertEqual(db.execute(read, (93000,)).fetchall(),
                                 [original, (93000, 1000702, 2, 9300001), (93000, 1000801, 3, 9300001)])


if __name__ == "__main__":
    unittest.main()
