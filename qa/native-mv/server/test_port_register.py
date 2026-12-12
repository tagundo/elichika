"""Tests of sifac_port_register.link_parts and of the port_song P9 / P12 member formation glue.

The synthetic class registers a song on the MV Studio synthetic GL/JP databases (tests/test_mv_studio_manage.py, no
game data) extended with what link_parts reads: a template live whose m_live.live_member_mapping_id differs from its
live id, made-up member mapping rows under both ids, suits, a picker stage with its stage rows and package, and three
template body dependencies. The P12 class runs p12_ledger on a synthetic WORK with the stage readers stubbed.

One optional class registers the real 0220 group port into a copy of the stock catalogs (originals read in place,
never committed):
  SIFAC_TEST_GROUP_0220_RUN     a port_song WORK of 0220 that has finished P1 (the 12-10 pilot run1)
  SIFAC_TEST_GROUP_0220_CONFIG  its config (stock root, stage registry entry, build epoch)
  SIFAC_TEST_STOCK_MASTERDATA   the stock GL masterdata.db (expected template rows are read from it)
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools", ROOT / "tests"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import port_song  # noqa: E402
import sifac_port_formation as formation  # noqa: E402
import sifac_port_register as register  # noqa: E402
import test_mv_studio_manage as studio  # noqa: E402  (the synthetic MV Studio databases; only helpers are used)

GROUP_RUN = os.environ.get("SIFAC_TEST_GROUP_0220_RUN")
GROUP_CONFIG = os.environ.get("SIFAC_TEST_GROUP_0220_CONFIG")
MASTERDATA = os.environ.get("SIFAC_TEST_STOCK_MASTERDATA")

TEMPLATE = {"liveId": 21, "assetId": 2102}  # m_live 21 maps its members through live_member_mapping_id 11
PICKER = 103  # the scene the song stage keeps; the template asset's own menu row names stage 102
BODY_KEYS = ["dance02", "dance02b", "dance02c"]
MAPPING_COLUMNS = ("mapping_id", "position", "member_master_id", "is_center", "card_position", "suit_master_id",
                   "x_2d", "y_2d", "z_2d")
# Made-up template rows of mapping 11 (position, member, is_center, card_position, x_2d, y_2d): a centre row at
# position 1 and a reversed card order. Mapping 21 (the live id) holds decoy rows: reading the template rows by the
# live id instead of live_member_mapping_id would give their values.
TEMPLATE_ROWS = [(1, 701, 1, 3, 0, -4000), (2, 702, 0, 2, -21000, -8000), (3, 703, 0, 1, 21000, -8000)]
DECOY_ROWS = [(1, 711, 0, 1, 5555, -1111), (2, 712, 1, 2, 6666, -2222), (3, 713, 0, 3, 7777, -3333)]
ROSTER = [(1, 4, 400401), (2, 1, 400101), (3, 3, 400301)]  # slot k: SIFAS member, its suit
SLOTS = [4, 1, 3]
SOURCE_X = [-0.56, -0.01, 0.50]


def extend_root(root):
    """The tables and rows link_parts reads that the MV Studio synthetic databases do not have."""
    gl = Path(root) / "assets/db/gl"
    with studio.closing_db(gl / "masterdata.db") as db:
        db.execute("ALTER TABLE m_live_stage ADD COLUMN scene_name TEXT")
        db.executemany("UPDATE m_live_stage SET scene_name=? WHERE id=?",
                       [("scene_a", 101), ("scene_b", 102), ("scene_shell", PICKER)])
        db.execute(f"CREATE TABLE m_live_member_mapping ({','.join(MAPPING_COLUMNS)})")
        for mapping, rows in ((11, TEMPLATE_ROWS), (21, DECOY_ROWS)):
            db.executemany(f"INSERT INTO m_live_member_mapping VALUES ({','.join('?' * len(MAPPING_COLUMNS))})",
                           [(mapping, p, m, c, k, 0, x, y, y) for p, m, c, k, x, y in rows])
        db.execute("CREATE TABLE m_suit (id INTEGER PRIMARY KEY, member_m_id INTEGER, model_asset_path TEXT)")
        db.executemany("INSERT INTO m_suit VALUES (?,?,?)", [(suit, member, f"m{suit}") for _, member, suit in ROSTER])
        # The member tables the profile rule reads, with GL's ids: mu's 1-9 (Printemps 1/3/8, lily white 4/5/7),
        # Aqours 101-109, two Nijigasaki stand-ins; stock lives 22 / 23 carry the lily white / Printemps deck names.
        db.execute("CREATE TABLE m_member (id INTEGER PRIMARY KEY, member_group INTEGER)")
        db.executemany("INSERT INTO m_member VALUES (?,?)", [(member, 1) for member in range(1, 10)] +
                       [(member, 2) for member in range(101, 110)] + [(204, 3), (207, 3)])
        db.execute("CREATE TABLE m_member_group (member_group INTEGER PRIMARY KEY, group_name TEXT)")
        db.executemany("INSERT INTO m_member_group VALUES (?,?)", [(1, "k.m_dic_group_name_muse"),
                                                                   (2, "k.m_dic_group_name_aqours")])
        db.execute("CREATE TABLE m_member_unit_detail (id INTEGER PRIMARY KEY, member_m_id INTEGER, member_unit INTEGER)")
        db.executemany("INSERT INTO m_member_unit_detail (member_m_id, member_unit) VALUES (?,?)",
                       [(1, 1), (3, 1), (8, 1), (4, 3), (5, 3), (7, 3)])
        db.execute("UPDATE m_live SET member_unit=3, original_deck_name='k.m_dic_group_name_lily_white' WHERE live_id=22")
        db.execute("UPDATE m_live SET member_unit=1, original_deck_name='k.m_dic_group_name_printemps' WHERE live_id=23")
        db.execute("UPDATE m_live SET member_unit=1, original_deck_name='k.m_dic_group_name_printemps' WHERE live_id=21")
    for catalog in sorted(gl.glob("asset_*_*.db")):
        sfx = "i" if catalog.name.startswith("asset_i_") else ""
        bodies = [(key, f"bd_{key}{sfx}") for key in BODY_KEYS]
        with studio.closing_db(catalog) as db:
            db.executemany("INSERT INTO live_timeline VALUES (?,?,0,100,1,1)", bodies)
            db.executemany("INSERT OR IGNORE INTO live_timeline_dependency VALUES ('A2102',?)",
                           [(key,) for key in BODY_KEYS])
            db.executemany("INSERT INTO m_asset_package_mapping VALUES ('live:2102',?,100,NULL,0,0)",
                           [(pack,) for _, pack in bodies])
            db.execute("UPDATE m_asset_package SET pack_num=pack_num+? WHERE package_key='live:2102'", (len(bodies),))
            db.execute("CREATE TABLE stage (asset_path TEXT NOT NULL PRIMARY KEY, pack_name TEXT NOT NULL, "
                       "head INTEGER NOT NULL, size INTEGER NOT NULL, key1 INTEGER NOT NULL, key2 INTEGER NOT NULL)")
            db.execute("CREATE TABLE stage_dependency (asset_path TEXT NOT NULL, dependency TEXT NOT NULL)")
            db.execute("INSERT INTO stage VALUES ('s103',?,0,500,1,1)", (f"st103{sfx}",))
            db.execute("INSERT INTO stage_dependency VALUES ('s103','shared_shader')")
            db.execute("INSERT INTO m_asset_package VALUES ('live:103','v103',1)")
            db.execute("INSERT INTO m_asset_package_mapping VALUES ('live:103',?,500,NULL,0,5)", (f"st103{sfx}",))
            db.executemany("INSERT INTO m_asset_pack VALUES (?,0)",
                           [(pack,) for _, pack in bodies] + [(f"st103{sfx}",)])


def fake_scene_identity(raw):
    """(scene, ..., dependency counts) as stage_scene_fixture.scene_identity reports them, for the made-up stages."""
    return ("scene_shell", "cab", "bundle", 1, 1)


class LinkParts(studio.StudioCase):
    def setUp(self):
        super().setUp()
        extend_root(self.root)
        patcher = mock.patch.object(register, "scene_identity", side_effect=fake_scene_identity)
        patcher.start()
        self.addCleanup(patcher.stop)
        song = self.register(template=(TEMPLATE["liveId"], TEMPLATE["assetId"]),
                             timelines={"android": studio.timeline("song")})["song"]
        self.live_id = song["liveId"]
        self.master = self.gl / "masterdata.db"

    def link(self, **kwargs):
        arguments = dict(template=TEMPLATE, roster=ROSTER, bodies=[b"UnityFS\0body%d" % k for k in (1, 2, 3)],
                         body_keys=BODY_KEYS, stage=b"UnityFS\0song stage", stage_stock=b"UnityFS\0stock stage",
                         picker_stage=PICKER, updated_at=1, slots=SLOTS, source_x=SOURCE_X)
        arguments.update(kwargs)
        with self.guard():
            return register.link_parts(self.root, self.live_id, **arguments)

    def rows(self):
        return [dict(zip(MAPPING_COLUMNS, row)) for row in studio.query(
            self.master, f"SELECT {','.join(MAPPING_COLUMNS)} FROM m_live_member_mapping WHERE mapping_id=? "
                         "ORDER BY position", (self.live_id,))]

    def test_shared_pack_survives_when_a_section_is_still_preloaded(self):
        for catalog in self.gl.glob("asset_a_*.db"):
            with studio.closing_db(catalog) as db:
                db.execute("INSERT INTO live_timeline VALUES ('spare','bd_dance02',100,100,1,1)")
                db.execute("INSERT INTO live_timeline_dependency VALUES ('A2102','spare')")
        receipt = self.link(template={**TEMPLATE, "preloadOnly": ["spare"]})
        package = f"live:{receipt['assetId']}"
        packs = studio.query(self.gl / "asset_a_en.db",
                             "SELECT pack_name FROM m_asset_package_mapping WHERE package_key=?", (package,))
        self.assertIn(("bd_dance02",), packs)
        self.assertNotIn(("bd_dance02b",), packs)
        self.assertEqual(len(receipt["bodyKeys"]), len(ROSTER))

    def test_template_rows_come_from_the_live_member_mapping_id(self):
        receipt = self.link(slots=None, source_x=None)
        self.assertEqual(receipt["templateMappingId"], 11)
        self.assertIsNone(receipt["formation"])
        # Without the formation each slot keeps its template row (the mapping 11 values, not the decoys of 21).
        got = [(row["position"], row["member_master_id"], row["suit_master_id"], row["is_center"],
                row["card_position"], row["x_2d"], row["y_2d"]) for row in self.rows()]
        self.assertEqual(got, [(p, member, suit, c, k, x, y) for (p, member, suit), (_, _, c, k, x, y)
                               in zip(ROSTER, TEMPLATE_ROWS)])
        self.assertEqual(receipt["memberMapping"], self.rows())

    def test_the_formation_fields_are_written_into_the_member_mapping(self):
        receipt = self.link()
        expected = formation.formation_rows(SLOTS, [dict(zip(("position", "member_master_id", "is_center",
                                                              "card_position", "x_2d", "y_2d"), row), z_2d=row[5])
                                                    for row in TEMPLATE_ROWS], SOURCE_X)
        self.assertEqual(receipt["formation"]["rows"], expected["rows"])
        got = [(row["position"], row["member_master_id"], row["suit_master_id"], row["is_center"],
                row["card_position"], row["x_2d"], row["y_2d"], row["z_2d"]) for row in self.rows()]
        # Slot 2 (the middle slot) takes the centre row; slot 1 (source X < 0) the lower x_2d row, slot 3 the higher.
        self.assertEqual(got, [(1, 4, 400401, 0, 1, -21000, -8000, -8000),
                               (2, 1, 400101, 1, 2, 0, -4000, -4000),
                               (3, 3, 400301, 0, 3, 21000, -8000, -8000)])
        self.assertEqual(receipt["memberMapping"], self.rows())
        self.assertEqual(studio.query(self.master, "SELECT live_member_mapping_id FROM m_live WHERE live_id=?",
                                      (self.live_id,)), [(self.live_id,)])

    def test_the_menu_row_names_the_picker_stage(self):
        asset = studio.query(self.master, "SELECT live_3d_asset_master_id FROM m_live_mv WHERE live_id=?",
                             (self.live_id,))
        self.assertEqual(studio.query(self.master, "SELECT live_stage_master_id FROM m_live_mv WHERE live_id=?",
                                      (self.live_id,)), [(102,)])  # registration copied the template's own row
        receipt = self.link()
        self.assertEqual(receipt["menuStage"], {"template": 102, "song": PICKER})
        # DECK_RULE: the picker first, then the template's other stock deck stages (21: 101 at 1, 102 at 2), as many
        # rows as the template's deck, all on the song's asset.
        self.assertEqual(studio.query(self.master, "SELECT live_stage_master_id, position, live_3d_asset_master_id "
                                                   "FROM m_live_mv WHERE live_id=? ORDER BY position", (self.live_id,)),
                         [(PICKER, 1, asset[0][0]), (101, 2, asset[0][0])])
        self.assertEqual(receipt["deck"], {"rule": register.DECK_RULE, "templateDeck": [101, 102],
                                           "stages": [PICKER, 101]})
        self.assertEqual(studio.query(self.master, "SELECT live_stage_master_id FROM m_live_3d_asset WHERE id=?",
                                      (receipt["assetId"],)), [(receipt["sceneStageId"],)])

    def test_a_menu_row_already_on_the_picker_stage_is_kept(self):
        with studio.closing_db(self.master) as db:
            db.execute("UPDATE m_live_mv SET live_stage_master_id=? WHERE live_id=?", (PICKER, self.live_id))
        receipt = self.link()
        self.assertEqual(receipt["menuStage"], {"template": PICKER, "song": PICKER})
        self.assertEqual(studio.query(self.master, "SELECT live_stage_master_id FROM m_live_mv WHERE live_id=? "
                                                   "ORDER BY position", (self.live_id,)), [(PICKER,), (101,)])

    def test_the_stage_model_key_is_per_song(self):
        """STAGE_KEY_RULE: the same stage bytes give each song its own key (bulk 1212: one key from the bytes alone made
        the second mu's st011 install conflict on asset_a_*.db/stage)."""
        stage = b"UnityFS\0song stage"
        receipt = self.link(stage=stage)
        key = register.stage_model_key(stage, self.live_id)
        self.assertEqual(receipt["stageModelKey"], key)
        self.assertEqual(receipt["stageKeyRule"], register.STAGE_KEY_RULE)
        self.assertEqual(key, "mvstage_" + sha256(stage + f"/live/{self.live_id}".encode()).hexdigest()[:16])
        self.assertNotEqual(key, "mvstage_" + sha256(stage).hexdigest()[:16])
        self.assertNotEqual(key, register.stage_model_key(stage, self.live_id + 1))
        self.assertRegex(key, r"\Amvstage_[0-9a-f]{16}\Z")  # the form the link step and Remove MV recognise
        self.assertEqual(studio.query(self.master, "SELECT stage_model_asset_path FROM m_live_stage WHERE id=?",
                                      (receipt["sceneStageId"],)), [(key,)])
        with studio.closing_db(self.gl / "asset_a_en.db") as db:
            self.assertEqual(db.execute("SELECT pack_name FROM stage WHERE asset_path=?", (key,)).fetchall(),
                             [(receipt["stagePack"],)])
        with self.assertRaises(register.RegisterError):
            register.stage_model_key(stage, 0)

    def test_the_stage_effect_shell_is_bound_under_a_per_song_key(self):
        """SHELL_RULE: the asset names the shell under its own key; each GL asset catalog gets the stage_effect row
        (the template effect's row, the shell pack, head / key1 / key2 0), the pack in live:<asset> and m_asset_pack;
        the ownership record lists the key and the packs (validate_delta and Remove MV read it there)."""
        import sifac_port_effects as effects

        shells = {"android": b"UnityFS\0shell android", "ios": b"UnityFS\0shell ios"}
        receipt = self.link(stage_effect=shells)
        effect = receipt["stageEffect"]
        key = effects.stage_effect_key(shells, self.live_id)
        self.assertEqual((effect["key"], effect["template"]), (key, "E2102"))
        self.assertRegex(key, r"\Amvstagefx_[0-9a-f]{16}\Z")
        self.assertNotEqual(key, effects.stage_effect_key(shells, self.live_id + 1))
        self.assertEqual(studio.query(self.master, "SELECT stage_effect_asset_path FROM m_live_3d_asset WHERE id=?",
                                      (receipt["assetId"],)), [(key,)])
        self.assertEqual(studio.query(self.master, "SELECT stage_effect_asset_path FROM m_live_3d_asset WHERE id=?",
                                      (TEMPLATE["assetId"],)), [("E2102",)])  # the stock asset keeps its effect
        catalogs = sorted(self.gl.glob("asset_*_*.db"))
        self.assertTrue(catalogs)
        for catalog in catalogs:
            platform = "android" if catalog.name.startswith("asset_a_") else "ios"
            pack = effect["packs"][platform]
            with studio.closing_db(catalog) as db:
                row = db.execute("SELECT pack_name,head,size,key1,key2 FROM stage_effect WHERE asset_path=?",
                                 (key,)).fetchone()
                mapped = db.execute("SELECT file_size FROM m_asset_package_mapping WHERE package_key=? AND pack_name=?",
                                    (f"live:{receipt['assetId']}", pack)).fetchone()
                listed = db.execute("SELECT 1 FROM m_asset_pack WHERE pack_name=?", (pack,)).fetchone()
            self.assertEqual((row[0], row[1], row[3], row[4]), (pack, 0, 0, 0), catalog.name)
            self.assertEqual(mapped, (row[2],), catalog.name)
            self.assertIsNotNone(listed, catalog.name)
            self.assertEqual((self.root / "static" / pack).stat().st_size, row[2])
        owned, = studio.query(self.master, "SELECT owned FROM _elichika_mv_studio_song WHERE live_id=?", (self.live_id,))
        owned = json.loads(owned[0])
        self.assertEqual(owned["stageEffects"], [key])
        self.assertTrue(set(effect["packs"].values()) <= set(owned["packs"]))

    def test_without_a_shell_the_template_effect_stays(self):
        receipt = self.link()
        self.assertNotIn("stageEffect", receipt)
        self.assertEqual(studio.query(self.master, "SELECT stage_effect_asset_path FROM m_live_3d_asset WHERE id=?",
                                      (receipt["assetId"],)), [("E2102",)])

    def test_the_display_order_is_per_song(self):
        """DISPLAY_RULE: registration gave every port of one template group "the group's highest + 1" on the stock
        fixture (bulk 1212: 0690 and 0200 both 13009002), so the second could not be installed beside the first."""
        registered, = studio.query(self.master, "SELECT display_order FROM m_live WHERE live_id=?", (self.live_id,))[0]
        receipt = self.link(source_group=0, source_unit=-1)
        value = register.display_order(1, self.live_id)
        self.assertEqual(receipt["displayOrder"], {"rule": register.DISPLAY_RULE, "value": value})
        self.assertEqual(studio.query(self.master, "SELECT display_order FROM m_live WHERE live_id=?",
                                      (self.live_id,)), [(value,)])
        self.assertNotEqual(value, registered)
        self.assertEqual(register.display_order(1, 93690), 19069000)
        self.assertEqual(register.display_order(1, 93200), 19020000)
        self.assertEqual(register.display_order(2, 93690), 29069000)
        self.assertGreater(register.display_order(1, 93000), 13009001)  # after every stock mu's live
        self.assertGreater(register.display_order(2, 93000), 23109002)  # after every stock Aqours live
        self.assertLess(register.display_order(1, 95999), 20000000)
        for group, live in ((3, 93690), (1, 92999), (1, 96000)):
            with self.subTest(group=group, live=live), self.assertRaises(register.RegisterError):
                register.display_order(group, live)

    def test_a_display_order_another_live_holds_is_refused(self):
        held, = studio.query(self.master, "SELECT display_order FROM m_live WHERE live_id=?", (TEMPLATE["liveId"],))[0]
        with mock.patch.object(register, "display_order", lambda group, live: held), \
                self.assertRaisesRegex(register.RegisterError, f"is already live {TEMPLATE['liveId']}'s"):
            self.link(source_group=0, source_unit=-1)

    def test_deck_stages_follow_the_stock_layout(self):
        # The stock decks of the real templates (12035, 10015) with the st011 picker give the delivered layout.
        for template in ([1000702, 1000801, 1000601], [1000702, 1000801, 1000401]):
            self.assertEqual(register.deck_stages(template, 1000601), [1000601, 1000702, 1000801])
        # A picker the template's deck already names moves to position 1; no stage is named twice.
        self.assertEqual(register.deck_stages([1000702, 1000801, 1000401], 1000801), [1000801, 1000702, 1000401])
        with self.assertRaises(register.RegisterError):
            register.deck_stages([], 1000601)

    def profile(self):
        return dict(zip(register.PROFILE_COLUMNS, studio.query(
            self.master, f"SELECT {','.join(register.PROFILE_COLUMNS)} FROM m_live WHERE live_id=?",
            (self.live_id,))[0]))

    def test_the_profile_comes_from_the_cast_not_the_template(self):
        # Template 21 is a Printemps live (unit 1, its deck name and its own credit); the cast 4/1/3 is no unit.
        receipt = self.link(source_group=0, source_unit=-1)
        title = f"k.elichika_mv_studio_{self.live_id}"
        self.assertEqual(self.profile(), {"member_group": 1, "member_unit": 99,
                                          "original_deck_name": "k.m_dic_group_name_muse", "copyright": title,
                                          "source": None, "jacket_asset_path": "jk21", "background_asset_path": "bg21"})
        self.assertEqual(receipt["profile"]["columns"], self.profile())
        self.assertEqual(receipt["profile"]["case"], "other")
        self.assertEqual(receipt["profile"]["sourceUnit"]["agrees"], True)
        self.assertEqual(set(receipt["profile"]["approximated"]), {"copyright", "jacket_asset_path"})

    def test_unit_solo_and_whole_group_casts(self):
        lily = [(1, 7, 400701), (2, 5, 400501), (3, 4, 400401)]  # 0690: Nozomi, Rin, Umi
        with studio.closing_db(self.master) as db:
            db.executemany("INSERT INTO m_suit VALUES (?,?,?)", [(400701, 7, "m400701"), (400501, 5, "m400501")])
        receipt = self.link(roster=lily, slots=[7, 5, 4], source_group=0, source_unit=3)
        self.assertEqual((receipt["profile"]["case"], self.profile()["member_unit"],
                          self.profile()["original_deck_name"]), ("unit", 3, "k.m_dic_group_name_lily_white"))
        import sifac_port_profile as profile_rule

        with studio.closing_db(self.master) as db:
            # The cast decides; a source unit field that names another case is refused.
            with self.assertRaisesRegex(profile_rule.ProfileError, "SIFAC unit field 1 names unit 1"):
                profile_rule.cast_profile(db, live_id=self.live_id, cast=[7, 5, 4], slots=[7, 5, 4], source_group=0,
                                          source_unit=1, base={}, title_key=f"k.elichika_mv_studio_{self.live_id}")
            self.assertEqual(profile_rule.cast_case(db, [6], group=1, stand_ins=False),
                             ("solo", None, "k.m_dic_member_name_6"))
            self.assertEqual(profile_rule.cast_case(db, list(range(1, 10)), group=1, stand_ins=False),
                             ("group", None, "k.m_dic_group_name_muse"))
            self.assertEqual(profile_rule.cast_case(db, [8, 1, 3], group=1, stand_ins=False),
                             ("unit", 1, "k.m_dic_group_name_printemps"))
            self.assertEqual(profile_rule.cast_case(db, [204, 207], group=2, stand_ins=True),
                             ("saint-snow", 99, "k.m_dic_group_name_aqours"))

    def test_a_saint_snow_cast_is_other_under_the_aqours_name(self):
        import sifac_port_profile as profile_rule

        with studio.closing_db(self.master) as db:
            result = profile_rule.cast_profile(
                db, live_id=93900, cast=[204, 207], slots=[21, 22], source_group=2, source_unit=10,
                base={column: f"t_{column}" for column in profile_rule.COLUMNS}, title_key="k.elichika_mv_studio_93900")
        self.assertEqual(result["columns"]["member_group"], 2)
        self.assertEqual((result["case"], result["columns"]["member_unit"], result["columns"]["original_deck_name"]),
                         ("saint-snow", 99, "k.m_dic_group_name_aqours"))
        self.assertIn("Saint Snow has no GL deck name text", result["approximated"]["original_deck_name"])
        self.assertIsNone(result["sourceUnit"]["agrees"])
        # A member of another group without a stand-in slot is refused, as is a name key that is not the pack's.
        with studio.closing_db(self.master) as db, self.assertRaises(profile_rule.ProfileError):
            profile_rule.cast_profile(db, live_id=93900, cast=[204, 207], slots=[1, 2], source_group=2,
                                      base={}, title_key="k.elichika_mv_studio_93900")
        with studio.closing_db(self.master) as db, self.assertRaises(profile_rule.ProfileError):
            profile_rule.cast_profile(db, live_id=93900, cast=[1], base={}, title_key="k.song_name_so0001")

    def test_a_sifas_match_supplies_the_credit_and_jacket_but_not_the_unit(self):
        receipt = self.link(profile_live=22, source_group=0, source_unit=-1)
        self.assertEqual(self.profile(), {"member_group": 1, "member_unit": 99,
                                          "original_deck_name": "k.m_dic_group_name_muse",
                                          "copyright": "k.song_copyright_22", "source": "k.src",
                                          "jacket_asset_path": "jk22", "background_asset_path": "bg22"})
        self.assertEqual(receipt["profile"]["matchUnit"], {"member_group": 2, "member_unit": 3,
                                                           "original_deck_name": "k.m_dic_group_name_lily_white"})
        self.assertEqual(set(receipt["profile"]["approximated"]), {"jacket_asset_path"})

    def test_a_roster_that_is_not_the_slot_order_is_refused(self):
        with self.assertRaises(register.RegisterError):
            self.link(roster=[ROSTER[1], ROSTER[0], ROSTER[2]])
        self.assertEqual(self.rows(), [])  # nothing written: the transaction rolled back


# The P9 profile receipt of 0220 (Honoka + Rin: no unit) as sifac_port_profile.cast_profile writes it.
PROFILE = {"case": "other", "columns": {
    "member_group": 1, "member_unit": 99, "original_deck_name": "k.m_dic_group_name_muse",
    "copyright": "k.elichika_mv_studio_93220", "source": None, "jacket_asset_path": "G;", "background_asset_path": "SI"},
    "decided": {"member_group": "source group", "member_unit": "other", "original_deck_name": "other",
                "copyright": "pack title key", "source": "none", "jacket_asset_path": "template",
                "background_asset_path": "template"},
    "sourceUnit": {"field": -1, "names": ["other", None], "agrees": True},
    "approximated": {"copyright": "no credit text", "jacket_asset_path": "G8b"}}


# The P7 / P9 receipts of the donor-effect, length and stage-effect rules (sifac_port_effects) as they are written.
EFFECTS = {"rule": "r", "stageSlot": "/StageEffect/Expert/Control/slot",
           "kept": [{"track": "/StageEffect/Expert/Control/slot"}, {"track": "/MemberEffect/Expert/MemberAmbient/M1"}],
           "detached": [{"track": "/StageEffect/Expert/Post/Bloom", "clips": 44, "tracks": 1}],
           "duration": {"before": {"mode": 0, "fixed": 0.0}, "mode": 1, "fixedSeconds": 97.5}}
SHELL = {"rule": "r", "key": "mvstagefx_0123456789abcdef", "template": "`fg",
         "packs": {"android": "mvstudio_a_1", "ios": "mvstudio_i_1"},
         "shells": {"android": {"sha256": "a" * 64, "bytes": 3069}, "ios": {"sha256": "b" * 64, "bytes": 3069}}}


def ledger_run(folder, formation_receipt):
    """A WORK with just what p12_ledger reads; the stage library readers are stubbed by the caller."""
    work = Path(folder) / "work"
    stage_ledger = Path(folder) / "stage-ledger.json"
    stage_ledger.write_text(json.dumps({"records": []}))
    config = {"song": "0220", "stageBtlb": "stage.btlb", "lyrics": "lyrics.btlb", "camera": "camera.bscam",
              "stage": {"id": "st011", "ledger": str(stage_ledger),
                        "ledgerSha256": port_song.file_sha256(stage_ledger)}}
    run = port_song.Run(config, work)
    (work / "src").mkdir()
    (work / "src/stage.btlb").write_bytes(b"")
    (work / "p1/compose").mkdir(parents=True)
    (work / "p1/compose/report.json").write_text(json.dumps({"cues": {"events": [], "audioLead": 0}}))
    entries = ["0220.pac/timeline.pac/stage.btlb", "0220.pac/timeline.pac/lyrics.btlb",
               "0220.pac/scene.pac/camera.bscam", "0220.pac/score.pac/score.scd"]
    (work / "src-index.json").write_text(json.dumps({"entries": entries, "written": {}}))
    run.state.update({
        "P0": {"score": "score.scd", "inputs": {},
               "music": {"slots": [1, 5], "unit": -1, "sourceFrameAtAudioZero": 1.0, "fieldsAt0x10C": [0, 0],
                         "previewWindowCandidateUs": [0, 0]}},
        "P2": {"roster": [[1, 1, 400101], [2, 5, 400501]]},
        "P6": {"scoreLeadMs": 0},
        "P7": {"group": {"lips": [{"slot": 1, "phonemeCues": 3}, {"slot": 2, "phonemeCues": 4}],
                         "camera": {"shots": 2, "mutedOffsets": []}}, "effects": EFFECTS},
        "P9": {"formation": formation_receipt, "profile": PROFILE, "profileLive": None, "stageEffect": SHELL},
        "P3": {"bodies": []}})  # P3 always runs before P12; no dropped motion tracks here
    return run


class P12FormationRows(unittest.TestCase):
    def ledger(self, formation_receipt):
        import types

        import sifac_port_rows as rows

        btl_parse = types.SimpleNamespace(parse_btlb=lambda raw, kind: {"events": [], "tracks": []})  # noesis reader
        with tempfile.TemporaryDirectory() as folder:
            run = ledger_run(folder, formation_receipt)
            with mock.patch.dict(sys.modules, {"btl_parse": btl_parse}), \
                    mock.patch.object(rows, "stage_event_rows", return_value=[]), \
                    mock.patch.object(rows, "stage_library_rows", return_value=[]), \
                    mock.patch.object(rows, "stage_event_identities", return_value=[]), \
                    mock.patch.object(rows, "timeline_tracks", return_value=[]), \
                    mock.patch.object(port_song, "_pack_timeline", return_value=b""):
                result = port_song.p12_ledger(run)
                document = json.loads(run.path("ledger.json").read_text())
        return result, document

    def test_one_formation_row_per_slot_and_one_warning_row_per_warning(self):
        placed = formation.formation_rows([1, 5], [
            {"position": 1, "is_center": 1, "x_2d": 17000, "y_2d": -8000, "z_2d": -8000},
            {"position": 2, "is_center": 1, "x_2d": -17000, "y_2d": -8000, "z_2d": -8000}], [-0.74, 0.85])
        placed["warnings"] = ["the first made-up warning", "the second made-up warning"]
        result, document = self.ledger(placed)
        self.assertEqual(result["findings"], [])
        by_record = {row["record"]: row for row in document["rows"]}
        for slot, x_2d in ((1, -17000), (2, 17000)):
            row = by_record[f"song:0220/slot{slot}/formation"]
            self.assertEqual((row["kind"], row["state"]), ("member.formation", "converted"))
            self.assertEqual((row["target"]["position"], row["target"]["x_2d"], row["target"]["card_position"]),
                             (slot, x_2d, slot))
            self.assertEqual(row["target"]["sourceX"], round(placed["sourceX"][slot - 1], 4))
        for index, text in enumerate(placed["warnings"], 1):
            row = by_record[f"song:0220/formation/warning{index}"]
            self.assertEqual((row["kind"], row["state"]), ("member.formation", "approximated"))
            self.assertEqual(row["reason"], f"WARNING: {text}")
        self.assertNotIn("song:0220/formation/warning3", by_record)

    def test_the_profile_rows(self):
        result, document = self.ledger(None)
        self.assertEqual(result["findings"], [])
        by_record = {row["record"]: row for row in document["rows"]}
        unit = by_record["song:0220/profile/unit"]
        self.assertEqual((unit["kind"], unit["state"], unit["handler"]), ("live.unit", "converted",
                                                                         "sifac_port_profile (other)"))
        self.assertEqual(unit["target"], {"member_group": 1, "member_unit": 99,
                                          "original_deck_name": "k.m_dic_group_name_muse", "case": "other",
                                          "sourceUnit": -1})
        credit, jacket = by_record["song:0220/profile/credit"], by_record["song:0220/jacket"]
        self.assertEqual((credit["state"], credit["reason"], credit["target"]),
                         ("approximated", "no credit text", {"copyright": "k.elichika_mv_studio_93220", "source": None}))
        self.assertEqual((jacket["state"], jacket["reason"]), ("approximated", "G8b"))
        self.assertEqual(by_record["song:0220/music/+0x14"]["target"], {"unit": -1})
        with tempfile.TemporaryDirectory() as folder:
            run = ledger_run(folder, None)
            run.state["P9"]["profile"] = None  # a receipt from before the profile rule
            with self.assertRaisesRegex(port_song.PortError, "predates the profile rule"):
                port_song.profile_rows("0220", run.state["P9"])

    def test_no_formation_means_no_formation_rows(self):
        result, document = self.ledger(None)
        self.assertEqual(result["findings"], [])
        self.assertFalse([row for row in document["rows"] if row["kind"] == "member.formation"])

    def test_the_effect_rows(self):
        """sifac_port_effects.ledger_rows: detached donors and the length converted, the shell approximated with its
        key and packs, the lens flare deferred to D22; no folder-timeline row without the D16 config key."""
        import sifac_port_effects as effects

        result, document = self.ledger(None)
        self.assertEqual(result["findings"], [])
        by_record = {row["record"]: row for row in document["rows"]}
        donors = by_record["song:0220/effects/donorTracks"]
        self.assertEqual((donors["state"], donors["target"]["detached"]), ("converted", ["/StageEffect/Expert/Post/Bloom"]))
        self.assertEqual(by_record["song:0220/effects/duration"]["target"]["fixedSeconds"], 97.5)
        shell = by_record["song:0220/effects/stageEffect"]
        self.assertEqual((shell["state"], shell["target"]["key"], shell["target"]["template"]),
                         ("approximated", SHELL["key"], "`fg"))
        flare = by_record["song:0220/effects/flare"]
        self.assertEqual((flare["state"], flare["adapter"], flare["reason"]),
                         ("deferred", "D22 SIFAC lens flare", effects.FLARE_RULE))
        self.assertFalse([row for row in document["rows"] if row["kind"] == "timeline.folderName"])
        with tempfile.TemporaryDirectory() as folder:
            run = ledger_run(folder, None)
            run.state["P7"].pop("effects")  # a receipt from before the rule
            with self.assertRaisesRegex(effects.EffectsError, "predates the donor-effect rule"):
                effects.ledger_rows("0220", p7=run.state["P7"], p9=run.state["P9"], flare_events=0)

    def test_the_folder_timeline_rows(self):
        """D16: a config with folderTimelines gets one approximated row per file; the stage file the port read must
        carry a source path in the song's own folder."""
        from sifac_port_source import FOLDER_TIMELINE_RULE

        item = {"file": "timeline.pac/scene_stage_1360_00.btlb", "kind": "stage", "namedAfter": "1360",
                "sourcePath": "data\\live\\1370\\timeline\\stage\\scene_stage_1360_00.btl"}
        rows = port_song.folder_timeline_rows("1370", [item], stage_source=item["sourcePath"])
        self.assertEqual([(row["record"], row["state"], row["reason"]) for row in rows],
                         [("song:1370/folderTimeline/timeline.pac/scene_stage_1360_00.btlb", "approximated",
                           FOLDER_TIMELINE_RULE)])
        with self.assertRaisesRegex(port_song.PortError, "not one in its own folder"):
            port_song.folder_timeline_rows("1370", [item], stage_source="data\\live\\1360\\timeline\\x.btl")
        self.assertEqual(port_song.folder_timeline_rows("0220", None), [])


class FakeRun:
    """p9_register reads the WORK's step results and P1/P3/P6 files from `source` and writes p9-fixture under `out`."""

    def __init__(self, config, source, out):
        self.config, self.source, self.out = config, Path(source), Path(out)
        self.state = {name: json.loads((self.source / "steps" / f"{name}.json").read_text())["result"]
                      for name in ("P0", "P2", "P3", "P6", "P7", "P1")}
        # A source run from before PREVIEW_RULE has no _SABI sheet. This test checks the formation and the deck, not
        # the chorus audio, so it cuts a stand-in _SABI sheet (a test tone over the song's length, the run's own stock
        # audio template, the P6 beat) under `out` with the real writer; P9 then reads it like a P6 output.
        self.sheet = f"music_{90000 + int(config['song']):04d}"
        self.preview_dir = None
        if "preview" not in self.state["P6"]:
            self.preview_dir = self.out / "p6-preview"
            self.preview_dir.mkdir()
            self._stand_in_preview()
            self.state["P6"] = {**self.state["P6"], "preview": self.sheet + "_SABI"}

    def _stand_in_preview(self):
        import numpy
        from webtools.core import cri_acb_write as writer, cri_hca_encode

        p6 = self.state["P6"]
        frames = numpy.arange(int(p6["songSamples"]))
        tone = (numpy.sin(2 * numpy.pi * 440 * frames / cri_hca_encode.SAMPLE_RATE) * 8000).astype(numpy.int16)
        pcm = numpy.repeat(tone[:, None], 2, axis=1)
        cut = writer.make_preview(pcm, (self.source / "cache/audio-template.acb").read_bytes(),
                                  (self.source / "cache/audio-template.awb").read_bytes(), sheet=self.sheet + "_SABI",
                                  start_seconds=0.0, beat=p6.get("beat"), verify=False, scratch_dir=self.out)  # a test tone: no SNR check
        for kind in ("acb", "awb"):
            (self.preview_dir / f"{self.sheet}_SABI.{kind}").write_bytes(cut[kind])

    def path(self, *parts):
        if self.preview_dir is not None and parts[:1] == ("p6",) and parts[-1].startswith(self.sheet + "_SABI."):
            return self.preview_dir / parts[-1]
        return (self.out if parts[0] in ("p9-fixture", "p9-stage-effect.json") else self.source).joinpath(*parts)


@unittest.skipUnless(GROUP_RUN and GROUP_CONFIG and MASTERDATA, "Set SIFAC_TEST_GROUP_0220_RUN, "
                     "SIFAC_TEST_GROUP_0220_CONFIG and SIFAC_TEST_STOCK_MASTERDATA.")
class Group0220Register(unittest.TestCase):
    def test_p9_registers_the_source_formation_and_the_picker_menu_row(self):
        config = json.loads(Path(GROUP_CONFIG).read_text())
        with tempfile.TemporaryDirectory() as folder:
            run = FakeRun(config, GROUP_RUN, folder)
            receipt = port_song.p9_register(run)
            effect = json.loads((Path(folder) / "p9-stage-effect.json").read_text())
            for platform in ("android", "ios"):
                self.assertEqual(receipt["stageEffect"]["shells"][platform]["sha256"], effect[platform]["sha256"])
            fixture = Path(folder) / "p9-fixture"
            with sqlite3.connect(f"file:{fixture / 'assets/db/gl/masterdata.db'}?mode=ro", uri=True) as db:
                menu = db.execute("SELECT live_stage_master_id FROM m_live_mv WHERE live_id=?",
                                  (receipt["liveId"],)).fetchall()
                written = [dict(zip(MAPPING_COLUMNS, row)) for row in db.execute(
                    f"SELECT {','.join(MAPPING_COLUMNS)} FROM m_live_member_mapping WHERE mapping_id=? "
                    "ORDER BY position", (receipt["liveId"],))]
        with sqlite3.connect(f"file:{MASTERDATA}?mode=ro", uri=True) as db:
            mapping_id, template = formation.template_mapping(db, receipt["templateLive"])
        picker = config["stage"]["pickerStage"]
        self.assertEqual(receipt["templateMappingId"], mapping_id)
        self.assertEqual(menu[0], (picker,))
        self.assertEqual(len(menu), 3)  # DECK_RULE: the template's three-row stock deck
        self.assertEqual(receipt["menuStage"]["song"], picker)
        self.assertEqual(written, receipt["memberMapping"])
        self.assertEqual([row["member_master_id"] for row in written], [1, 5])  # Honoka, Rin (slot order)
        self.assertEqual([row["card_position"] for row in written], [1, 2])
        # Honoka stands left in the source (P3 X < 0) and takes the template row with the lower x_2d; Rin the other.
        left, right = sorted(template, key=lambda row: row["x_2d"])
        for row, source in zip(written, (left, right)):
            self.assertEqual({key: row[key] for key in formation.FORMATION},
                             {key: source[key] for key in formation.FORMATION})
        self.assertTrue(receipt["formation"]["sourceX"][0] < 0 < receipt["formation"]["sourceX"][1])
        self.assertEqual(receipt["formation"]["warnings"], [])
        self.assertEqual(receipt["preflight"]["performers"], [[1, written[0]["suit_master_id"]],
                                                              [5, written[1]["suit_master_id"]]])


if __name__ == "__main__":
    unittest.main()
