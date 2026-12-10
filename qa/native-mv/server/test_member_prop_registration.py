"""Check the dependency and disposable-fixture admission used by native props."""

import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from member_prop_registration import _shader_packs, add_registered_prop


class MemberPropRegistrationTests(unittest.TestCase):
    def test_union_of_stock_shaders_stays_in_platform_main_package(self):
        with sqlite3.connect(":memory:") as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE live_prop_skeleton_dependency(asset_path, dependency);
                CREATE TABLE shader(asset_path, pack_name);
                CREATE TABLE m_asset_package_mapping(package_key, pack_name, category);
                INSERT INTO live_prop_skeleton_dependency VALUES ('model', 'b'), ('model', 'a'), ('model', 'c');
                INSERT INTO shader VALUES ('a', 'shared'), ('b', 'shared'), ('c', 'other');
                INSERT INTO m_asset_package_mapping VALUES ('main', 'shared', 8), ('main', 'other', 8);
            """)
            self.assertEqual(_shader_packs(db, "main", "model"), (["a", "b", "c"], ["other", "shared"]))
            db.execute("DELETE FROM m_asset_package_mapping WHERE pack_name='shared'")
            with self.assertRaisesRegex(ValueError, "main package"):
                _shader_packs(db, "main", "model")

    def test_requires_disposable_receipt_and_platform_correct_inputs(self):
        with TemporaryDirectory() as path:
            root = Path(path)
            with self.assertRaisesRegex(ValueError, "disposable"):
                add_registered_prop(root, 93000, 1202803, {}, member=1, socket="Hand")
            (root / "registration.json").write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "both Android and iOS"):
                add_registered_prop(root, 93000, 1202803, {"android": b""}, member=1, socket="Hand")
