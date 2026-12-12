"""sifac_mv_catalog_check on a small synthetic GL root: one stock MV live (the conventions) and one MV-only song.

The real proof (every one of the 112 stock GL MV lives passes; the bulk 0690 B1 pack fails on its one-row deck and its
template unit) was run on the stock catalogs; see the module docstring.
"""

from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import sifac_mv_catalog_check as check  # noqa: E402
import sifac_port_gates as gates  # noqa: E402

STOCK, SONG, SONG_ASSET = 10004, 93690, 9369001

MASTER = """
CREATE TABLE m_live (live_id INTEGER PRIMARY KEY, is_2d_live INTEGER, music_id INTEGER, bgm_path TEXT,
 chorus_bgm_path TEXT, live_member_mapping_id INTEGER, name TEXT, pronunciation TEXT, member_group INTEGER,
 member_unit INTEGER, original_deck_name TEXT, copyright TEXT, source TEXT, jacket_asset_path TEXT,
 background_asset_path TEXT, display_order INTEGER);
CREATE TABLE m_live_mv (live_id INTEGER, live_stage_master_id INTEGER, position INTEGER,
 live_3d_asset_master_id INTEGER, PRIMARY KEY (live_id, live_stage_master_id));
CREATE TABLE m_live_stage (id INTEGER PRIMARY KEY, stage_model_asset_path TEXT);
CREATE TABLE m_live_3d_asset (id INTEGER PRIMARY KEY, timeline TEXT, live_stage_master_id INTEGER,
 stage_effect_asset_path TEXT, live_prop_skeleton_asset_path TEXT, quality_setitng_set_id INTEGER,
 shader_variant_asset_path TEXT);
CREATE TABLE m_live_difficulty (live_difficulty_id INTEGER PRIMARY KEY, live_id INTEGER, live_3d_asset_master_id INTEGER);
CREATE TABLE m_live_member_mapping (mapping_id INTEGER, position INTEGER, member_master_id INTEGER,
 suit_master_id INTEGER);
CREATE TABLE m_suit (id INTEGER PRIMARY KEY, member_m_id INTEGER, model_asset_path TEXT);
CREATE TABLE m_member_unit_detail (id INTEGER PRIMARY KEY, member_m_id INTEGER, member_unit INTEGER);
CREATE TABLE _elichika_mv_studio_song (live_id INTEGER PRIMARY KEY);
INSERT INTO m_live_stage VALUES (1000601,'s61'),(1000702,'s72'),(1000801,'s81'),(1000401,'s41'),(1900093690,'song_stage');
INSERT INTO m_live VALUES (10004,0,4,'music_0004','music_0004_SABI',10004,'k.song_name_so0004',NULL,1,3,
 'k.m_dic_group_name_lily_white','k.song_copyright_so0004',NULL,'jk4','SI',1);
INSERT INTO m_live_mv VALUES (10004,1000702,1,1000401),(10004,1000801,2,1000402),(10004,1000401,3,1000403);
INSERT INTO m_live_3d_asset VALUES (1000401,'t1',1000702,'fx',NULL,1,NULL),(1000402,'t2',1000801,'fx',NULL,1,NULL),
 (1000403,'t3',1000401,'fx',NULL,3,NULL);
INSERT INTO m_live_difficulty VALUES (10004301,10004,1000403);
INSERT INTO m_live_member_mapping VALUES (10004,1,4,NULL),(10004,2,5,100051001),(10004,3,7,NULL);
INSERT INTO m_suit VALUES (100041001,4,'m4'),(100051001,5,'m5'),(100071001,7,'m7'),(100011001,1,'m1');
INSERT INTO m_member_unit_detail VALUES (1,1,1),(2,3,1),(3,8,1),(4,4,3),(5,5,3),(6,7,3);
"""

ASSETS = """
CREATE TABLE m_asset_package (package_key TEXT PRIMARY KEY, version TEXT, pack_num INTEGER);
CREATE TABLE m_asset_package_mapping (package_key TEXT, pack_name TEXT, file_size INTEGER, metapack_name TEXT,
 metapack_offset INTEGER, category INTEGER, PRIMARY KEY (package_key, pack_name));
CREATE TABLE m_asset_pack (pack_name TEXT PRIMARY KEY, auto_delete INTEGER);
CREATE TABLE live_timeline (asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER,
 key2 INTEGER);
CREATE TABLE live_timeline_dependency (asset_path TEXT, dependency TEXT);
CREATE TABLE stage (asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER);
CREATE TABLE stage_dependency (asset_path TEXT, dependency TEXT);
CREATE TABLE stage_effect (asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER,
 key2 INTEGER);
CREATE TABLE shader (asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER);
CREATE TABLE texture (asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER);
CREATE TABLE m_asset_sound (sheet_name TEXT PRIMARY KEY, acb_pack_name TEXT, awb_pack_name TEXT);
INSERT INTO shader VALUES ('sh','p_main_shader',0,1,0,0);
INSERT INTO texture VALUES ('jk4','p_jk',0,1,0,0);
INSERT INTO m_asset_sound VALUES ('music_0004','p_m4a','p_m4b'),('music_0004_SABI','p_s4a','p_s4b');
INSERT INTO stage_effect VALUES ('fx','p_fx',0,1,0,0);
"""


def package(db, key, packs):
    db.execute("INSERT INTO m_asset_package VALUES (?,?,?)", (key, "v", len(packs)))
    for pack in packs:
        db.execute("INSERT INTO m_asset_package_mapping VALUES (?,?,1,NULL,0,0)", (key, pack))
        db.execute("INSERT OR IGNORE INTO m_asset_pack VALUES (?,0)", (pack,))


def build_stock(root):
    gl = Path(root) / "assets/db/gl"
    gl.mkdir(parents=True)
    with closing(sqlite3.connect(gl / "masterdata.db")) as db:
        db.executescript(MASTER)
        db.commit()
    for language in ("en", "ko"):
        with closing(sqlite3.connect(gl / f"dictionary_{language}_k.db")) as db:
            db.execute("CREATE TABLE m_dictionary (id TEXT PRIMARY KEY, message TEXT)")
            db.executemany("INSERT INTO m_dictionary VALUES (?,?)", [(key, key) for key in (
                "song_name_so0004", "m_dic_group_name_lily_white", "song_copyright_so0004", "elichika_mv_studio_93690",
                "m_dic_group_name_printemps")])
            db.commit()
    with closing(sqlite3.connect(gl / "asset_a_en.db")) as db:
        db.executescript(ASSETS)
        for number, stage in ((1, "s72"), (2, "s81"), (3, "s41")):
            db.execute("INSERT INTO live_timeline VALUES (?,?,0,1,0,0)", (f"t{number}", f"p_t{number}"))
            db.execute("INSERT INTO live_timeline_dependency VALUES (?,?)", (f"t{number}", "sh"))
            db.execute("INSERT INTO stage VALUES (?,?,0,1,0,0)", (stage, f"p_{stage}"))
            db.execute("INSERT INTO stage_dependency VALUES (?,?)", (stage, "sh"))
            package(db, f"live:100040{number}", [f"p_t{number}", f"p_{stage}", "p_fx"])
        package(db, "main", ["p_main_shader", "p_jk", "p_s4a", "p_s4b"])
        package(db, "music:10004", ["p_m4a", "p_m4b"])
        db.commit()
    return gl


def add_song(gl, deck=(1000601, 1000702, 1000801), unit=3, deck_name="k.m_dic_group_name_lily_white",
             copyright="k.elichika_mv_studio_93690", timeline_dependency="sh", chorus="main"):
    """The song as port_song installs it: one 3D asset on its own stage, the deck on that asset. chorus: "main" (a
    music_90690_SABI sheet with its packs in main, port_song PREVIEW_RULE), "music" (that sheet with its packs in
    music:<live>) or None (chorus_bgm_path = bgm_path, the first port_song packs)."""
    chorus_sheet = "music_90690" if chorus is None else "music_90690_SABI"
    with closing(sqlite3.connect(gl / "masterdata.db")) as db:
        db.execute("INSERT INTO _elichika_mv_studio_song VALUES (?)", (SONG,))
        db.execute("INSERT INTO m_live VALUES (?,0,90690,'music_90690',?,?,'k.elichika_mv_studio_93690',"
                   "'k.elichika_mv_studio_93690',1,?,?,?,NULL,'jk4','SI',2)",
                   (SONG, chorus_sheet, SONG, unit, deck_name, copyright))
        db.executemany("INSERT INTO m_live_mv VALUES (?,?,?,?)",
                       [(SONG, stage, position, SONG_ASSET) for position, stage in enumerate(deck, 1)])
        db.execute("INSERT INTO m_live_3d_asset VALUES (?,'song_tl',1900093690,'fx',NULL,3,NULL)", (SONG_ASSET,))
        db.execute("INSERT INTO m_live_difficulty VALUES (93690301,?,?)", (SONG, SONG_ASSET))
        db.executemany("INSERT INTO m_live_member_mapping VALUES (?,?,?,?)",
                       [(SONG, 1, 7, 100071001), (SONG, 2, 5, 100051001), (SONG, 3, 4, 100041001)])
        db.commit()
    with closing(sqlite3.connect(gl / "asset_a_en.db")) as db:
        db.execute("INSERT INTO live_timeline VALUES ('song_tl','p_song_tl',0,1,0,0)")
        db.execute("INSERT INTO live_timeline_dependency VALUES ('song_tl',?)", (timeline_dependency,))
        db.execute("INSERT INTO stage VALUES ('song_stage','p_song_stage',0,1,0,0)")
        db.execute("INSERT INTO m_asset_sound VALUES ('music_90690','p_song_a','p_song_b')")
        package(db, f"live:{SONG_ASSET}", ["p_song_tl", "p_song_stage", "p_fx"])
        package(db, f"music:{SONG}", ["p_song_a", "p_song_b", *(["p_sabi_a", "p_sabi_b"] if chorus == "music" else [])])
        if chorus is not None:
            db.execute("INSERT INTO m_asset_sound VALUES ('music_90690_SABI','p_sabi_a','p_sabi_b')")
        if chorus == "main":
            db.execute("DELETE FROM m_asset_package WHERE package_key='main'")
            db.execute("DELETE FROM m_asset_package_mapping WHERE package_key='main'")
            package(db, "main", ["p_main_shader", "p_jk", "p_s4a", "p_s4b", "p_sabi_a", "p_sabi_b"])
        db.commit()


class CatalogCheck(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.gl = build_stock(self.root)

    def checks(self, live=SONG):
        return [item["check"] for item in check.findings(self.root, live)["failures"]]

    def test_the_stock_live_passes_and_defines_the_deck(self):
        # One live checked alone is measured against the other stock lives' decks (there are none here), so the
        # synthetic stock is checked the way --stock checks the real one: against every stock deck.
        self.assertEqual(check.findings(self.root, STOCK, decks={(1, 2, 3)})["failures"], [])
        report = check.stock_report(self.root)
        self.assertEqual((report["lives"], report["decks"], report["failed"]), (1, [[1, 2, 3]], {}))

    def test_a_full_deck_song_with_its_sabi_chorus_in_main_passes(self):
        add_song(self.gl)
        result = check.findings(self.root, SONG)
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["deck"], [[1000601, 1, SONG_ASSET], [1000702, 2, SONG_ASSET],
                                          [1000801, 3, SONG_ASSET]])
        self.assertEqual(result["notes"], [])
        # MV-only songs never count as stock: the song's own deck does not widen the conventions.
        self.assertEqual(check.stock_lives(sqlite3.connect(self.gl / "masterdata.db")), [STOCK])

    def test_a_chorus_that_is_the_song_sheet_fails(self):
        """The first port_song packs (among them the 0690 B1 pack that loaded forever): chorus = bgm, in
        music:<live> only."""
        add_song(self.gl, chorus=None)
        failures = check.findings(self.root, SONG)["failures"]
        self.assertEqual({item["check"] for item in failures}, {"chorus"})
        details = " | ".join(item["detail"] for item in failures)
        self.assertIn("the chorus sheet is the song sheet", details)
        self.assertIn("'music_90690' pack p_song_a is not in main", details)
        with self.assertRaisesRegex(ValueError, "lacks what every stock MV live has.*chorus"):
            gates.mv_catalog(self.root, SONG)

    def test_a_sabi_chorus_outside_main_fails(self):
        add_song(self.gl, chorus="music")
        self.assertEqual(self.checks(), ["chorus", "chorus"])  # its ACB and AWB packs

    def test_a_one_row_deck_fails(self):
        add_song(self.gl, deck=(1000601,))
        self.assertEqual(self.checks(), ["deck"])
        with self.assertRaisesRegex(ValueError, "lacks what every stock MV live has.*m_live_mv positions \\[1\\]"):
            gates.mv_catalog(self.root, SONG)

    def test_a_unit_that_is_not_the_cast_fails(self):
        add_song(self.gl, unit=1, deck_name="k.m_dic_group_name_printemps")
        self.assertEqual(self.checks(), ["unit"])

    def test_other_and_no_unit_pass(self):
        for unit in (None, check.OTHER_UNIT):
            with self.subTest(unit=unit):
                with closing(sqlite3.connect(self.gl / "masterdata.db")) as db:
                    db.execute("DELETE FROM m_live WHERE live_id=?", (SONG,))
                    db.commit()
                if unit is None:
                    add_song(self.gl, unit=None)
                else:
                    with closing(sqlite3.connect(self.gl / "masterdata.db")) as db:
                        db.execute("INSERT INTO m_live SELECT ?,0,90690,'music_90690','music_90690',?,"
                                   "'k.elichika_mv_studio_93690',NULL,1,?,'k.m_dic_group_name_lily_white',"
                                   "'k.elichika_mv_studio_93690',NULL,'jk4','SI',3", (SONG, SONG, unit))
                        db.commit()
                self.assertNotIn("unit", self.checks())

    def test_unregistered_language_without_asset_catalog(self):
        add_song(self.gl)
        with closing(sqlite3.connect(self.gl / "dictionary_th_k.db")) as db:
            db.execute("CREATE TABLE m_dictionary (id TEXT PRIMARY KEY, message TEXT)")
        self.assertEqual(self.checks(), [])
        (self.gl / "asset_i_th.db").touch()
        self.assertIn("text", self.checks())

    def test_an_unknown_dictionary_key_fails(self):
        add_song(self.gl, copyright="k.song_copyright_so9999")
        self.assertEqual(self.checks(), ["text", "text"])  # en and ko

    def test_a_timeline_dependency_outside_the_downloaded_packages_fails(self):
        add_song(self.gl, timeline_dependency="t3")  # the stock body pack p_t3 is only in live:1000403
        failures = check.findings(self.root, SONG)["failures"]
        self.assertEqual([item["check"] for item in failures], ["assets"])
        self.assertIn("depends on 't3'", failures[0]["detail"])

    def test_a_package_count_that_does_not_match_its_mapping_fails(self):
        add_song(self.gl)
        with closing(sqlite3.connect(self.gl / "asset_a_en.db")) as db:
            db.execute("UPDATE m_asset_package SET pack_num=9 WHERE package_key=?", (f"live:{SONG_ASSET}",))
            db.commit()
        self.assertEqual(self.checks(), ["assets"])


if __name__ == "__main__":
    unittest.main()
