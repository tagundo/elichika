import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from prepare_server import verify_chartless_normal_difficulties, verify_native_picker_layout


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


class StandaloneDifficultyTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.catalog = self.root / "assets/db/gl/masterdata.db"
        self.catalog.parent.mkdir(parents=True)
        stages = self.root / "assets/stages"
        stages.mkdir()
        (stages / "93000301.json").write_text("{}", encoding="utf-8")
        self.installed = {"liveId": 93000, "assetId": 9300001}
        self.advanced = (93000301, 93000, 9300001, 30, 93000301, 1, 2, 1, 200)
        self.stock = (12035101, 12035, 1203501, 10, 12035101, 4, 5, 1, 50)
        self.aliases = [(93000101, 93000, 9300001, 10, 93000301, None, None, 0, 200),
                        (93000201, 93000, 9300001, 20, 93000301, None, None, 0, 200)]
        with sqlite3.connect(self.catalog) as db:
            db.execute("CREATE TABLE m_live_difficulty (live_difficulty_id INTEGER PRIMARY KEY,live_id,"
                       "live_3d_asset_master_id,live_difficulty_type,difficulty_const_master_id,"
                       "autoplay_requirement_id,skip_master_id,is_count_target,reward_user_exp)")
            db.executemany("INSERT INTO m_live_difficulty VALUES (?,?,?,?,?,?,?,?,?)", (self.stock, self.advanced))

    def rows(self):
        with sqlite3.connect(self.catalog) as db:
            return db.execute("SELECT * FROM m_live_difficulty ORDER BY live_difficulty_id").fetchall()

    def test_requires_packaged_normal_metadata_and_never_writes_the_database(self):
        before = self.catalog.read_bytes()
        with self.assertRaisesRegex(ValueError, "must supply both 0540 difficulty aliases"):
            verify_chartless_normal_difficulties(self.root, self.installed)
        self.assertEqual(self.catalog.read_bytes(), before)
        with sqlite3.connect(self.catalog) as db:
            db.executemany("INSERT INTO m_live_difficulty VALUES (?,?,?,?,?,?,?,?,?)", self.aliases)
        before = self.catalog.read_bytes()
        self.assertEqual(verify_chartless_normal_difficulties(self.root, self.installed), [93000101, 93000201])
        self.assertEqual(self.catalog.read_bytes(), before)
        self.assertEqual(self.rows(), [self.stock, *self.aliases, self.advanced])

    def test_leaves_catalog_untouched_if_an_alias_has_a_chart_or_a_conflicting_row(self):
        chart = self.root / "assets/stages/93000101.json"
        chart.touch()
        with self.assertRaisesRegex(ValueError, "must have no rhythm chart"):
            verify_chartless_normal_difficulties(self.root, self.installed)
        self.assertEqual(self.rows(), [self.stock, self.advanced])
        chart.unlink()
        conflicting = (93000201, 12035, 1203501, 20, 12035201, 4, 5, 1, 50)
        with sqlite3.connect(self.catalog) as db:
            db.execute("INSERT INTO m_live_difficulty VALUES (?,?,?,?,?,?,?,?,?)", conflicting)
        with self.assertRaisesRegex(ValueError, "must supply both 0540 difficulty aliases"):
            verify_chartless_normal_difficulties(self.root, self.installed)
        self.assertEqual(self.rows(), [self.stock, conflicting, self.advanced])


if __name__ == "__main__":
    unittest.main()
