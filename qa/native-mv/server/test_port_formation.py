"""Tests of the SIFAC port member formation (sifac_port_formation) and the pack revision that applies it.

Synthetic tests always run; their template shapes are made up (no stock masterdata row is copied here), only the
member and live ids keep their meaning. Optional real-data checks read originals in place (never committed):
  SIFAC_TEST_LIVE_DATAS        PS4 live_datas.bin (s_music_datas)
  SIFAC_TEST_LIVE_ZIP          PS4 live.zip (song and motion PACs), with SIFAC_TOOLS_DIR
  SIFAC_TEST_STOCK_MASTERDATA  stock GL masterdata.db
  SIFAC_TEST_SUSUME_PACK       a Susume 0340 .sifasmv (93002, template 10015) whose rows were copied from 10015
  SIFAC_TEST_SOLO_PACKS        "0540=PACK,0550=PACK,0510=PACK": delivered solo packs whose rows must stay unchanged
"""
import copy
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import sifac_port_formation as formation  # noqa: E402

LIVE_DATAS = os.environ.get("SIFAC_TEST_LIVE_DATAS")
LIVE_ZIP = os.environ.get("SIFAC_TEST_LIVE_ZIP")
MASTERDATA = os.environ.get("SIFAC_TEST_STOCK_MASTERDATA")
SUSUME = os.environ.get("SIFAC_TEST_SUSUME_PACK")
SOLO = os.environ.get("SIFAC_TEST_SOLO_PACKS")

COLUMNS = ("mapping_id", "position", "member_master_id", "is_center", "card_position", "suit_master_id", "x_2d",
           "y_2d", "z_2d")
# Synthetic template shapes (position, member, is_center, card_position, x_2d, y_2d): the patterns the rule meets in
# the stock (a centre row at position 1 with the others alternating outward, a reversed card order, a 2-member mapping
# whose rows are both centre rows), with made-up members and values.
T3 = [(1, 801, 1, 3, 0, -4000), (2, 802, 0, 2, -21000, -8000), (3, 803, 0, 1, 21000, -8000)]
T2 = [(1, 811, 1, 1, 17000, -8000), (2, 812, 1, 2, -17000, -8000)]
T1 = [(1, 821, 1, 1, 0, -4000)]
T9 = [(1, 831, 1, 1, 0, -4000)] + [(k, 830 + k, 0, k, (-1) ** (k + 1) * 11000 * (k // 2), -4000 - 1500 * (k // 2))
                                   for k in range(2, 10)]


def template(shape, mapping_id=1):
    return [dict(zip(COLUMNS, (mapping_id, position, member, centre, card, None, x, y, y)))
            for position, member, centre, card, x, y in shape]


def summary(found):
    return [(row["position"], row["formationPosition"], row["is_center"], row["card_position"], row["x_2d"])
            for row in found["rows"]]


class FormationRule(unittest.TestCase):
    def test_susume_middle_slot_is_the_centre_and_the_sides_follow_the_source(self):
        # 0340: slots [Umi, Honoka, Kotori], source X -0.56 / -0.01 / +0.50 (motion _xrot medians).
        found = formation.formation_rows([4, 1, 3], template(T3), [-0.5618, -0.0111, 0.5014])
        self.assertEqual(summary(found), [(1, 2, 0, 1, -21000), (2, 1, 1, 2, 0), (3, 3, 0, 3, 21000)])
        self.assertEqual(found["centreSlot"], 2)
        self.assertEqual(found["warnings"], [])

    def test_the_receipt_names_the_device_checks(self):
        found = formation.formation_rows([4, 1, 3], template(T3), [-0.5, 0.0, 0.5])
        self.assertEqual(found["deviceCheck"], list(formation.DEVICE_CHECK))
        self.assertTrue(any(item.startswith("x_2d sign") for item in found["deviceCheck"]))

    def test_the_sides_come_from_the_source_x_not_the_slot_order(self):
        found = formation.formation_rows([4, 1, 3], template(T3), [0.6, 0.0, -0.5])
        self.assertEqual(summary(found), [(1, 3, 0, 1, 21000), (2, 1, 1, 2, 0), (3, 2, 0, 3, -21000)])

    def test_two_members_have_no_centre_and_pair_by_x(self):
        # 0220: Honoka stands left (-0.74), Rin right (+0.85), on a 2-member template whose rows are both centre rows.
        found = formation.formation_rows([1, 5], template(T2), [-0.738, 0.853])
        self.assertEqual(summary(found), [(1, 2, 1, 1, -17000), (2, 1, 1, 2, 17000)])
        self.assertIsNone(found["centreSlot"])
        self.assertEqual(found["warnings"], [])

    def test_a_solo_keeps_the_template_row(self):
        rows = template(T1)
        found = formation.formation_rows([9], rows, [0.3])
        self.assertEqual(found["rows"], [{"position": 1, "formationPosition": 1, "card_position": 1,
                                          **{key: rows[0][key] for key in formation.FORMATION}}])
        self.assertEqual(found["warnings"], [])

    def test_nine_members_alternate_outward_and_warn_when_the_middle_is_not_nearest(self):
        x = [-3.3, -2.0, -1.0, 0.1, 0.4, 0.6, 1.0, 2.0, 3.3]  # slot 4 is nearer x=0 than the middle slot 5
        found = formation.formation_rows(list(range(1, 10)), template(T9), x)
        self.assertEqual(found["centreSlot"], 5)
        self.assertEqual([row["x_2d"] for row in found["rows"]],
                         [-44000, -33000, -22000, -11000, 0, 11000, 22000, 33000, 44000])
        self.assertTrue(all(row["card_position"] == row["position"] for row in found["rows"]))
        self.assertEqual(len(found["warnings"]), 2)
        self.assertIn("middle slot 5", found["warnings"][0])
        self.assertIn("Slot 4", found["warnings"][1])  # stands right of 0 but takes the inner left row

    def test_a_template_with_two_centre_rows_is_warned(self):
        shape = [(1, 841, 1, 1, 0, -4000), (2, 842, 1, 2, -12000, -6000), (3, 843, 0, 8, 12000, -6000)]
        found = formation.formation_rows([11, 12, 18], template(shape), [-0.5, 0.0, 0.5])
        self.assertEqual(len(found["warnings"]), 1)
        self.assertIn("[1, 2]", found["warnings"][0])

    def test_inputs_must_match(self):
        with self.assertRaises(formation.FormationError):
            formation.formation_rows([1, 2], template(T2), [0.0])
        with self.assertRaises(formation.FormationError):
            formation.formation_rows([1, 2, 3], template(T2), [0.0, 0.0, 0.0])

    def test_median_x(self):
        self.assertEqual(formation.median_x([[0.5, 0, 0], [-1, 0, 0], [0.2, 9, 9]]), 0.2)


def masterdata(path, lives):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE m_live(live_id INTEGER PRIMARY KEY, live_member_mapping_id INTEGER)")
        db.execute(f"CREATE TABLE m_live_member_mapping({','.join(COLUMNS)})")
        for live, mapping, shape in lives:
            db.execute("INSERT INTO m_live VALUES (?, ?)", (live, mapping))
            if shape is None:  # another live sharing a mapping already inserted
                continue
            db.executemany(f"INSERT INTO m_live_member_mapping VALUES ({','.join('?' for _ in COLUMNS)})",
                           [tuple(row[column] for column in COLUMNS) for row in template(shape, mapping)])


class TemplateMapping(unittest.TestCase):
    def test_rows_are_keyed_by_the_live_member_mapping_id(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "masterdata.db"
            masterdata(path, [(9999, 10001, None), (10001, 10001, T9), (10015, 10015, T3)])
            with sqlite3.connect(path) as db:
                mapping_id, rows = formation.template_mapping(db, 9999)
                self.assertEqual((mapping_id, len(rows)), (10001, 9))  # not the 0 rows of mapping id 9999
                self.assertEqual([row["position"] for row in rows], list(range(1, 10)))
                with self.assertRaises(formation.FormationError):
                    formation.template_mapping(db, 12345)


def catalog(rows, revision=5, live=93002, template_live=10015):
    def table(columns, values, pk):
        return {"columns": list(columns), "primaryKey": pk, "rows": [[None, list(value)] for value in values]}

    return {"catalogs": {"masterdata.db": {
        "m_live": table(("live_id", "live_member_mapping_id"), [(live, live)], ["live_id"]),
        "m_live_member_mapping": table(COLUMNS, rows, ["mapping_id", "member_master_id"]),
        "_elichika_mv_studio_song": table(("live_id", "source_live_id", "revision"), [(live, template_live, revision)],
                                          ["live_id"])}}}


class CatalogRevision(unittest.TestCase):
    def setUp(self):
        import tempfile

        self.folder = tempfile.TemporaryDirectory()
        self.master = Path(self.folder.name) / "masterdata.db"
        masterdata(self.master, [(10015, 10015, T3), (12035, 12035, T1)])

    def tearDown(self):
        self.folder.cleanup()

    def test_susume_rows_take_the_source_formation_and_keep_member_suit_and_card(self):
        import revise_sifac_member_formation as revise

        delivered = [(93002, 1, 4, 1, 1, 9004001, 0, -4000, -4000),  # template row k copied onto slot k
                     (93002, 2, 1, 0, 2, 9001001, -21000, -8000, -8000),
                     (93002, 3, 3, 0, 3, 9003001, 21000, -8000, -8000)]
        snapshot = catalog(delivered)
        receipt = revise.revise_catalog(snapshot, live_id=93002, slots=[4, 1, 3], source_x=[-0.56, -0.01, 0.5],
                                        masterdata=self.master)
        master = snapshot["catalogs"]["masterdata.db"]
        after = [pair[1] for pair in master["m_live_member_mapping"]["rows"]]
        self.assertEqual(after, [[93002, 1, 4, 0, 1, 9004001, -21000, -8000, -8000],
                                 [93002, 2, 1, 1, 2, 9001001, 0, -4000, -4000],
                                 [93002, 3, 3, 0, 3, 9003001, 21000, -8000, -8000]])
        self.assertEqual(master["_elichika_mv_studio_song"]["rows"][0][1][2], 6)
        self.assertEqual(receipt["templateMappingId"], 10015)
        again = copy.deepcopy(snapshot)  # idempotent on rows (the template rows come from the stock, not the pack)
        revise.revise_catalog(again, live_id=93002, slots=[4, 1, 3], source_x=[-0.56, -0.01, 0.5],
                              masterdata=self.master)
        self.assertEqual([pair[1] for pair in again["catalogs"]["masterdata.db"]["m_live_member_mapping"]["rows"]],
                         after)

    def test_a_solo_row_is_unchanged(self):
        import revise_sifac_member_formation as revise

        row = (93000, 1, 9, 1, 1, 9009001, 0, -4000, -4000)
        snapshot = catalog([row], live=93000, template_live=12035)
        receipt = revise.revise_catalog(snapshot, live_id=93000, slots=[9], source_x=[0.0], masterdata=self.master)
        self.assertEqual(receipt["before"], receipt["after"])

    def test_rows_that_are_not_the_slot_list_are_refused(self):
        import revise_sifac_member_formation as revise

        snapshot = catalog([(93002, 1, 1, 1, 1, 9001001, 0, -4000, -4000),
                            (93002, 2, 4, 0, 2, 9004001, -21000, -8000, -8000),
                            (93002, 3, 3, 0, 3, 9003001, 21000, -8000, -8000)])
        with self.assertRaises(ValueError):
            revise.revise_catalog(snapshot, live_id=93002, slots=[4, 1, 3], source_x=[-0.5, 0, 0.5],
                                  masterdata=self.master)


@unittest.skipUnless(LIVE_DATAS and LIVE_ZIP and MASTERDATA and SUSUME and os.environ.get("SIFAC_TOOLS_DIR"),
                     "Set SIFAC_TEST_LIVE_DATAS, SIFAC_TEST_LIVE_ZIP, SIFAC_TEST_STOCK_MASTERDATA, "
                     "SIFAC_TEST_SUSUME_PACK and SIFAC_TOOLS_DIR.")
class SusumeFromSource(unittest.TestCase):
    def test_honoka_centre_umi_left_kotori_right(self):
        import revise_sifac_member_formation as revise
        from webtools.core import sifac_stage_source

        native, bmarc = sifac_stage_source.decoder_modules()[:2]
        slots, xs = revise.song_formation("0340", live_datas=LIVE_DATAS, live_zip=LIVE_ZIP, bmarc=bmarc,
                                          native=native, arc=sifac_stage_source._arc)
        self.assertEqual(slots, [4, 1, 3])
        self.assertTrue(xs[0] < -0.25 and abs(xs[1]) < 0.25 and xs[2] > 0.25, xs)
        with zipfile.ZipFile(SUSUME) as archive:
            snapshot = json.loads(archive.read("catalog/standalone.json"))
        receipt = revise.revise_catalog(snapshot, live_id=93002, slots=slots, source_x=xs, masterdata=MASTERDATA)
        with sqlite3.connect(f"file:{MASTERDATA}?mode=ro", uri=True) as db:  # the stock rows, read, not copied here
            _, rows = formation.template_mapping(db, receipt["templateLive"])
        centre, = [row for row in rows if row["position"] == 1]
        left, right = sorted((row for row in rows if row["position"] != 1), key=lambda row: row["x_2d"])
        expect = lambda position, row: (position, row["is_center"], position, row["x_2d"])  # noqa: E731
        placed = {row["member_master_id"]: (row["position"], row["is_center"], row["card_position"], row["x_2d"])
                  for row in receipt["after"]}
        # Umi (stands left) takes the row with the lower x_2d, Honoka the centre row, Kotori the higher x_2d.
        self.assertEqual(placed, {4: expect(1, left), 1: expect(2, centre), 3: expect(3, right)})
        self.assertTrue(left["x_2d"] < 0 < right["x_2d"] and centre["is_center"] == 1)
        self.assertEqual(receipt["warnings"], [])


@unittest.skipUnless(LIVE_DATAS and MASTERDATA and SOLO, "Set SIFAC_TEST_SOLO_PACKS, SIFAC_TEST_LIVE_DATAS and "
                                                         "SIFAC_TEST_STOCK_MASTERDATA.")
class SoloPacksUnchanged(unittest.TestCase):
    def test_delivered_solo_rows_are_already_the_rule(self):
        import revise_sifac_member_formation as revise
        import sifac_port_source as source

        for item in SOLO.split(","):
            song, path = item.split("=", 1)
            slots = source.music_row(Path(LIVE_DATAS).read_bytes(), int(song))["slots"]
            with zipfile.ZipFile(path) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                for target in manifest["targets"]:
                    snapshot = json.loads(archive.read(f"catalog/{target}.json"))
                    receipt = revise.revise_catalog(snapshot, live_id=manifest["liveId"], slots=slots,
                                                    source_x=[0.0], masterdata=MASTERDATA)
                    with self.subTest(song=song, target=target):
                        self.assertEqual(len(slots), 1)
                        self.assertEqual(receipt["before"], receipt["after"])


if __name__ == "__main__":
    unittest.main()
