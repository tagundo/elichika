"""Check that reusable performer costumes own only their requested lineup slots."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from sifasmv_member_costume import CATALOGS, MemberCostume, MemberSlot
from revise_sifac_0540_pack import _rows


class MemberCostumeSlotsTest(unittest.TestCase):
    def test_two_slots_keep_cast_and_ios_stock_assets(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            catalogs = root / "assets/db/gl"
            catalogs.mkdir(parents=True)
            with closing(sqlite3.connect(catalogs / "masterdata.db")) as database:
                database.executescript("CREATE TABLE m_suit (id INTEGER PRIMARY KEY, member_m_id INTEGER, "
                                       "model_asset_path TEXT, display_order INTEGER, suit_release_route INTEGER, "
                                       "suit_release_value INTEGER);"
                                       "CREATE TABLE m_suit_view (suit_master_id INTEGER PRIMARY KEY);"
                                       "CREATE TABLE m_suit_attach (suit_master_id INTEGER PRIMARY KEY);"
                                       "INSERT INTO m_suit VALUES (400012002,1,'honoka',10,1,400012002);"
                                       "INSERT INTO m_suit VALUES (400092002,9,'nico',20,1,400092002);")
            for filename in CATALOGS:
                with closing(sqlite3.connect(catalogs / filename)) as database:
                    database.executescript("CREATE TABLE member_model (asset_path TEXT PRIMARY KEY, pack_name TEXT, "
                                           "head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER);"
                                           "CREATE TABLE member_model_dependency (asset_path TEXT, dependency TEXT, "
                                           "PRIMARY KEY(asset_path,dependency));"
                                           "CREATE TABLE m_asset_pack (pack_name TEXT PRIMARY KEY, auto_delete INTEGER);"
                                           "CREATE TABLE m_asset_package (package_key TEXT PRIMARY KEY, version TEXT, pack_num INTEGER);"
                                           "CREATE TABLE m_asset_package_mapping (package_key TEXT, pack_name TEXT, file_size INTEGER, "
                                           "metapack_name TEXT, metapack_offset INTEGER, category INTEGER, "
                                           "PRIMARY KEY(package_key,pack_name));"
                                           "INSERT INTO member_model VALUES ('honoka','hc3200',0,8,1,2);"
                                           "INSERT INTO member_model VALUES ('nico','ni3200',2,8,3,4);"
                                           "INSERT INTO member_model_dependency VALUES ('honoka','shared'),('nico','shared');"
                                           "INSERT INTO m_asset_package VALUES ('suit:400012002','version',1),"
                                           "('suit:400092002','version',1);"
                                           "INSERT INTO m_asset_package_mapping VALUES ('suit:400012002','hc3200',8,NULL,0,3),"
                                           "('suit:400092002','ni3200',16,NULL,0,3);")
            slots = (MemberSlot(93121, 2, 1, 400012002), MemberSlot(93121, 3, 9, 400092002))
            costumes = [MemberCostume.from_stock(root, slot, b"UnityFS\0private-model") for slot in slots]

        mappings = {"columns": ["mapping_id", "position", "member_master_id", "suit_master_id"],
                    "rows": [[None, [93121, 1, 2, 400022002]], [None, [93121, 2, 1, 400012002]],
                             [None, [93121, 3, 9, 400092002]]]}
        master = {"m_live_member_mapping": mappings, "_elichika_mv_studio_song": {
            "columns": ["owned"], "rows": [[None, ['{"packs":{},"packages":[]}']]]}}
        snapshot = {"catalogs": {"masterdata.db": master, **{name: {} for name in CATALOGS}}}
        for costume in costumes:
            costume.apply(snapshot)
        self.assertEqual([row["suit_master_id"] for row in _rows(master, "m_live_member_mapping")],
                         [400022002, 1000931212, 1000931213])
        self.assertEqual([row["member_m_id"] for row in _rows(master, "m_suit")], [1, 9])
        owned = json.loads(_rows(master, "_elichika_mv_studio_song")[0]["owned"])
        self.assertEqual(owned["suits"], [1000931212, 1000931213])
        self.assertEqual(set(owned["packs"]), {costume.pack_name for costume in costumes})
        android, ios = (snapshot["catalogs"][name] for name in ("asset_a_en.db", "asset_i_en.db"))
        self.assertEqual([row["pack_name"] for row in _rows(android, "member_model")],
                         [costume.pack_name for costume in costumes])
        self.assertEqual([row["pack_name"] for row in _rows(ios, "member_model")], ["hc3200", "ni3200"])
        self.assertEqual([row["pack_name"] for row in _rows(android, "m_asset_package_mapping")],
                         [costumes[0].pack_name, "ni3200", costumes[1].pack_name])


if __name__ == "__main__":
    unittest.main()
