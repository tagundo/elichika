"""Tests of the group template pick (rule A-2, decisions D12 (가) and D13 (나)): sifac_port_template_pick, the debug
live exclusion in sifac_port_stock and sifac_port_config, and the port_song P2/P7 hooks.

The synthetic tests always run. Optional real-data checks read originals in place (never committed):
  SIFAC_TEST_TEMPLATE_10015      the plaintext stock 10015 Timeline (GL asset 1001503, sha256 906c2e67...), as
                                 sifac_port_stock.fetch returns it: the slot move is pinned byte for byte
  SIFAC_TEST_STOCK_MASTERDATA    the stock GL masterdata.db: the debug live 9999 and the candidate rows
  SIFAC_TEST_GROUP_0220_RUN      (as test_port_group) the 0220 WORK: its stock 12085 Timeline stays byte-identical and
                                 rule A-2 still picks 12085 for its cues
  SIFAC_TEST_GROUP_0220_CONFIG   that WORK's config.json (the inventory it names gives the source duration)
"""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import port_song  # noqa: E402
import sifac_port_config as config  # noqa: E402
import sifac_port_stock as stock  # noqa: E402
import sifac_port_template_pick as pick  # noqa: E402

TEMPLATE_10015 = os.environ.get("SIFAC_TEST_TEMPLATE_10015")
MASTERDATA = os.environ.get("SIFAC_TEST_STOCK_MASTERDATA")
GROUP_RUN = os.environ.get("SIFAC_TEST_GROUP_0220_RUN")
GROUP_CONFIG = os.environ.get("SIFAC_TEST_GROUP_0220_CONFIG")

# The slot-ready 10015 Timeline (ready_template on the pinned stock bytes, UnityPy lz4 save) and the four objects the
# move edits: Control GroupTrack, the binding MonoBehaviour, the moved AnimationTrack, the Animation GroupTrack.
READY_10015_SHA = "38cd46f43137d08f36184e26f91fa9caa4385f0cf02b9e43687f967fa6bebe9e"
READY_10015_CHANGED = [-7253307501032746202, -6998865589690886207, -6640377386809749733, 2201746041361174992]
SLOT_10015 = "/StageEffect/Expert/Control/Animation Track"

# (live, members, group, asset, timeline key) as template_candidates returns them.
NINE = [(9999, 9, 1, 1000101, "dbg"), (10001, 9, 1, 1000103, "t01"), (10012, 9, 1, 1001203, "t12"),
        (11001, 9, 2, 1100103, "a01")]
THREE = [(10015, 3, 1, 1001503, "t15"), (12056, 3, 3, 1205603, "n56"), (12086, 3, 3, 1208603, "n86"),
         (11021, 3, 2, 1102103, "a21")]


class DebugLive(unittest.TestCase):
    def test_template_for_never_picks_the_debug_live(self):
        self.assertEqual(stock.template_for(NINE, 9, 1)["liveId"], 10001)
        with self.assertRaises(stock.StockError) as caught:  # 9999 alone does not make a 9-member template
            stock.template_for(NINE[:1], 9, 1)
        self.assertIn("gap G3", str(caught.exception))

    def test_template_candidates_skip_the_debug_live(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "masterdata.db"
            with sqlite3.connect(path) as db:
                db.executescript(
                    "CREATE TABLE m_live (live_id INTEGER, live_member_mapping_id INTEGER, member_group INTEGER, "
                    "is_2d_live INTEGER);"
                    "CREATE TABLE m_live_member_mapping (mapping_id INTEGER, position INTEGER);"
                    "CREATE TABLE m_live_mv (live_id INTEGER, position INTEGER, live_3d_asset_master_id INTEGER);"
                    "CREATE TABLE m_live_3d_asset (id INTEGER, timeline TEXT);")
                db.executemany("INSERT INTO m_live VALUES (?,?,?,?)", [(9999, 10001, 1, 0), (10001, 10001, 1, 0)])
                db.executemany("INSERT INTO m_live_member_mapping VALUES (?,?)", [(10001, k) for k in range(1, 10)])
                db.executemany("INSERT INTO m_live_mv VALUES (?,?,?)", [(9999, 1, 1000101), (10001, 1, 1000101),
                                                                        (10001, 3, 1000103)])
                db.executemany("INSERT INTO m_live_3d_asset VALUES (?,?)", [(1000101, "a"), (1000103, "c")])
            self.assertEqual(stock.template_candidates(path), [(10001, 9, 1, 1000103, "c")])

    def test_a_match_naming_only_the_debug_live_is_dropped(self):
        record = {"id": "0120", "sifas": {"matches": [
            {"music_id": 9999, "lives": [{"live_id": 9999, "regions": ["gl"]}]},
            {"music_id": 1, "lives": [{"live_id": 10001, "regions": ["gl"]}, {"live_id": 20001, "regions": ["gl"]}]}]}}
        self.assertEqual(config.sifas_match_live(record), 10001)
        record["sifas"]["matches"] = record["sifas"]["matches"][:1]
        self.assertIsNone(config.sifas_match_live(record))

    def test_two_real_matches_are_still_refused(self):  # 0110 (music 87 and 122) stays D21
        record = {"id": "0110", "sifas": {"matches": [{"music_id": 87, "lives": [{"live_id": 10087}]},
                                                      {"music_id": 122, "lives": [{"live_id": 10122}]}]}}
        with self.assertRaises(config.ConfigError):
            config.sifas_match_live(record)


class CandidateOrder(unittest.TestCase):
    def test_validated_then_same_group_then_any_group(self):
        order = pick.candidate_order(THREE, 3, 2)
        self.assertEqual([(row[0], rule) for row, rule in order],
                         [(10015, "validated"), (11021, "same-group-lowest-id"), (12056, "any-group-lowest-id"),
                          (12086, "any-group-lowest-id")])

    def test_the_debug_live_is_never_a_candidate(self):
        order = pick.candidate_order(NINE, 9, 1)
        self.assertEqual([row[0] for row, _ in order], [10001, 10012, 11001])


def fake_template(slots, lips):
    """Patches for pick_template on fake Timelines named by live id: slots {live: has one stage slot},
    lips {live: {slot: lip clips}}."""
    import sifac_port_group_timeline as group

    def slot(raw):
        live = int(raw)
        if not slots[live]:
            raise group.NoStageSlotError(f"{live} has no slot")
        return {"trackPath": f"{group.STAGE_CONTROL}fx_{live}"}

    return (mock.patch.object(group, "stage_clip_slot", slot),
            mock.patch.object(pick, "lip_capacity", lambda raw, name="t": lips[int(raw)]))


class PickTemplate(unittest.TestCase):
    def pick(self, candidates, members, group, cues, slots, lips, pinned=False):
        """pinned=False: no slot source, so the fake 10015 bytes are read like any other template."""
        fetched = []

        def timeline(row):
            fetched.append(row[0])
            return str(row[0]).encode()

        patches = fake_template(slots, lips)
        sources = {} if pinned else {"clear": True}
        with patches[0], patches[1], mock.patch.dict(pick.SLOT_SOURCES, **sources):
            result = pick.pick_template(candidates, members, group, cues, timeline)
        return result, fetched

    def test_first_fit_wins_and_the_search_stops(self):
        (template, receipt), fetched = self.pick(
            NINE, 9, 1, {k: 100 for k in range(1, 10)}, {10001: False, 10012: True, 11001: True},
            {10001: {k: 500 for k in range(1, 10)}, 10012: {k: 282 for k in range(1, 10)}, 11001: {}})
        self.assertEqual(fetched, [10001, 10012])  # 9999 never read; 11001 never read
        self.assertEqual(template, {"liveId": 10012, "members": 9, "group": 1, "assetId": 1001203, "timeline": "t12",
                                    "rule": "a2-same-group-lowest-id"})
        self.assertEqual(receipt["schema"], pick.SCHEMA)
        self.assertEqual([item["liveId"] for item in receipt["tried"]], [10001, 10012])
        self.assertIsNone(receipt["tried"][0]["stageSlot"])

    def test_lip_capacity_is_checked_per_member_slot(self):
        cues = {1: 250, 2: 280, 3: 200}
        (template, receipt), _ = self.pick(
            THREE, 3, 1, cues, {10015: True, 11021: True, 12056: True, 12086: True},
            {10015: {1: 290, 2: 279, 3: 281}, 11021: {1: 300, 2: 300}, 12056: {1: 188, 2: 204, 3: 207},
             12086: {1: 250, 2: 280, 3: 200}})
        self.assertEqual(template["liveId"], 12086)  # exactly enough on every slot
        self.assertEqual(receipt["tried"][0]["lipShort"], {"2": {"cues": 280, "clips": 279}})
        self.assertEqual(receipt["tried"][1]["lipShort"], {"3": {"cues": 200, "clips": 0}})

    def test_no_fit_names_every_shortfall(self):
        with self.assertRaises(stock.StockError) as caught:
            self.pick(THREE[:2], 3, 1, {1: 291, 2: 10, 3: 10}, {10015: True, 12056: False},
                      {10015: {1: 290, 2: 293, 3: 281}, 12056: {1: 188, 2: 204, 3: 207}})
        message = str(caught.exception)
        self.assertIn("gap A-2", message)
        self.assertIn("10015: slot 1 has 290 lip clips for 291 cues", message)
        self.assertIn("12056: no single stage slot", message)

    def test_no_live_with_the_member_count_is_the_g3_refusal(self):
        with self.assertRaises(stock.StockError) as caught:
            self.pick(NINE + THREE, 6, 1, {k: 1 for k in range(1, 7)}, {}, {})
        self.assertIn("gap G3", str(caught.exception))

    def test_cues_must_name_every_member_slot(self):
        with self.assertRaises(stock.StockError):
            self.pick(THREE, 3, 1, {1: 1, 2: 1}, {10015: True}, {10015: {1: 9, 2: 9, 3: 9}})

    def test_a_slot_source_with_other_bytes_is_refused_and_skipped(self):
        # 10015 is pinned (SLOT_SOURCES): bytes other than the stock Timeline are refused, the next candidate is tried
        (template, receipt), _ = self.pick(
            THREE, 3, 1, {1: 1, 2: 1, 3: 1}, {11021: False, 12056: True},
            {12056: {1: 188, 2: 204, 3: 207}, 11021: {}}, pinned=True)
        self.assertEqual(template["liveId"], 12056)
        self.assertIn("pinned", receipt["tried"][0]["refused"])


class ReadyTemplate(unittest.TestCase):
    def test_other_templates_come_back_unchanged(self):
        raw = b"any timeline bytes"
        self.assertEqual(pick.ready_template(raw, 12085), (raw, None))

    def test_the_slot_source_is_pinned_to_the_stock_bytes(self):
        with self.assertRaises(pick.SlotSourceError):
            pick.ready_template(b"not the stock 10015", 10015)


def make_run(folder, slots, template=12085, roster=None):
    run = port_song.Run({"song": "0999", "stock": str(folder), "camera": "cam.bscam", "lyrics": "ly.btlb",
                         "inputs": {"songsJson": str(Path(folder) / "songs.json"), "p0": str(folder),
                                    "intake": {"researchZip": str(Path(folder) / "research.zip")}}},
                        Path(folder) / "work")
    run.state["P0"] = {"music": {"slots": slots, "group": 0, "sourceFrameAtAudioZero": 0.0}, "score": "s.scd"}
    run.state["P2"] = {"template": {"liveId": template}, "roster": roster or [[k, k, 1] for k in
                                                                            range(1, len(slots) + 1)]}
    run.state["P3"], run.state["P6"] = {"bodies": []}, {"durationSeconds": 1.0}
    return run


class Hooks(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        gl = Path(self.folder.name) / "assets/db/gl"
        gl.mkdir(parents=True)
        (gl / "masterdata.db").write_bytes(b"db")

    def tearDown(self):
        self.folder.cleanup()

    def inputs(self, run, step):
        return next(entry for entry in port_song.step_plan(run) if entry[0] == step)[1]()

    def test_the_p2_rule_version_is_in_group_inputs_only(self):
        solo = self.inputs(make_run(self.folder.name, [5]), "P2")
        group = self.inputs(make_run(self.folder.name, [5, 7, 4]), "P2")
        self.assertNotIn("rule", solo)  # a solo WORK keeps its P2 digest and resumes
        self.assertEqual(group["rule"], port_song.P2_RULE)
        self.assertEqual(group["lyrics"], Path(self.folder.name) / "work/src/ly.btlb")
        self.assertEqual({key: value for key, value in group.items() if key not in ("rule", "lyrics")}, {
            "stock": solo["stock"], "P0": port_song.canonical({"slots": [5, 7, 4], "group": 0,
                                                               "sourceFrameAtAudioZero": 0.0})})

    def test_the_slot_rule_is_in_p7_inputs_of_a_slot_source_only(self):
        self.assertNotIn("slotRule", self.inputs(make_run(self.folder.name, [1, 5]), "P7"))  # 0220 on 12085
        self.assertNotIn("slotRule", self.inputs(make_run(self.folder.name, [5], template=12035), "P7"))
        found = self.inputs(make_run(self.folder.name, [5, 7, 4], template=10015), "P7")
        self.assertEqual(found["slotRule"], pick.RULE)

    def test_group_template_refusals_are_port_errors(self):
        run = make_run(self.folder.name, [5, 7, 4], template=None)
        (Path(self.folder.name) / "songs.json").write_text(json.dumps({"songs": [{"id": "0999"}]}))
        with mock.patch.object(pick, "song_cues", return_value={1: 1, 2: 1, 3: 1}), \
                mock.patch.object(pick, "source_duration", return_value=1.0), \
                mock.patch.object(pick, "pick_template", side_effect=stock.StockError("gap A-2: x")):
            with self.assertRaises(port_song.PortError) as caught:
                port_song.group_template(run, stock, [], 3, 1)
        self.assertIn("0999: no group template: gap A-2: x", str(caught.exception))

    def test_ready_group_template_reads_the_p2_cache(self):
        run = make_run(self.folder.name, [1, 5])
        (run.path("cache")).mkdir(parents=True)
        run.path("cache/timeline.unity3d").write_bytes(b"stock 12085")
        self.assertEqual(port_song.ready_group_template(run), (b"stock 12085", None))
        run.state["P2"]["template"]["liveId"] = 10015
        with self.assertRaises(port_song.PortError) as caught:
            port_song.ready_group_template(run)
        self.assertIn("template live 10015", str(caught.exception))

    def test_p2_takes_rule_a2_for_a_group_and_template_for_for_a_solo(self):
        calls = []
        template = {"liveId": 1, "members": 1, "group": 1, "assetId": 1, "timeline": "k", "rule": "validated"}

        def group_template(run, module, candidates, members, sifas_group):
            calls.append(("a2", members))
            return {**template, "members": members}, {"schema": pick.SCHEMA}

        def template_for(candidates, members, sifas_group):
            calls.append(("for", members))
            return template

        patches = dict(gl_root=lambda root: Path(root), template_candidates=lambda db: [],
                       template_for=template_for, template_body=lambda m, a, t: ["b"] * t["members"],
                       fetch=lambda *a, **k: (b"x", {"sha256": "0"}), body_clip=lambda raw: (1, "c", set(), "cab"),
                       default_suit=lambda db, member: {"suit": member, "model": "m"},
                       member_skeleton=lambda raw, core: ({"bones": []}, set(), "avatar"),
                       live_sounds=lambda db, live: ("sheet", "sheet_SABI"),
                       fetch_sound=lambda stock_root, sheet, **k: ((b"acb " + sheet.encode(), b"awb"),
                                                                   {"sheet": sheet}))
        with mock.patch.multiple(stock, **patches), mock.patch.object(port_song, "group_template", group_template):
            solo = make_run(self.folder.name, [5])
            solo.config["tools"] = {"coreSkeleton": "core"}
            solo.path("cache").mkdir(parents=True, exist_ok=True)
            solo_result = port_song.p2_stock(solo)
            group = make_run(self.folder.name, [5, 7, 4])
            group.config["tools"] = {"coreSkeleton": "core"}
            group_result = port_song.p2_stock(group)
        self.assertEqual(calls, [("for", 1), ("a2", 3)])
        self.assertNotIn("templatePick", solo_result)  # the solo P2 receipt has the keys it always had
        self.assertEqual(group_result["templatePick"], {"schema": pick.SCHEMA})
        # PREVIEW_RULE: the same live's stock chorus sheet is P6's _SABI format and length template.
        self.assertEqual(solo_result["audioTemplate"], {"live": 1, "sheet": "sheet"})
        self.assertEqual(solo_result["previewTemplate"], {"live": 1, "sheet": "sheet_SABI"})
        self.assertEqual(solo.path("cache/preview-template.acb").read_bytes(), b"acb sheet_SABI")
        self.assertEqual(solo.path("cache/audio-template.acb").read_bytes(), b"acb sheet")
        patches["live_sounds"] = lambda db, live: ("sheet", "sheet")  # a live without a chorus sheet of its own
        with mock.patch.multiple(stock, **patches), self.assertRaisesRegex(port_song.PortError, "no chorus sheet"):
            port_song.p2_stock(solo)


@unittest.skipUnless(TEMPLATE_10015, "set SIFAC_TEST_TEMPLATE_10015 to the stock 10015 Timeline (asset 1001503)")
class Ready10015(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = Path(TEMPLATE_10015).read_bytes()
        cls.ready, cls.receipt = pick.ready_template(cls.stock, 10015)

    def test_the_stock_has_no_stage_slot(self):
        import sifac_port_group_timeline as group

        with self.assertRaises(group.NoStageSlotError):
            group.stage_clip_slot(self.stock)

    def test_the_move_is_pinned_byte_for_byte(self):
        from hashlib import sha256

        self.assertEqual(sha256(self.ready).hexdigest(), READY_10015_SHA)
        self.assertEqual(self.receipt["sha256"], READY_10015_SHA)
        self.assertEqual(self.receipt["changedObjects"], sorted(READY_10015_CHANGED))
        self.assertEqual(self.receipt["droppedClips"], 2)
        self.assertEqual(self.receipt["slot"]["trackPath"], SLOT_10015)
        self.assertEqual(self.receipt["slot"]["track"], -6640377386809749733)  # Susume R19's stage clip track
        self.assertEqual(pick.ready_template(self.stock, 10015)[0], self.ready)  # deterministic

    def test_lip_clips_per_member_slot(self):
        self.assertEqual(pick.lip_capacity(self.ready), {1: 290, 2: 293, 3: 281})
        self.assertEqual(pick.lip_capacity(self.stock), {1: 290, 2: 293, 3: 281})

    def test_registration_accepts_it_and_the_stage_compose_installs_into_it(self):
        import mv_studio_native_assets as native
        import sifac_port_group_timeline as group
        import stage_timeline_transforms as transforms

        native._validate_timeline(self.ready, self.stock, 13, time.monotonic() + 300)
        slot = group.stage_clip_slot(self.ready)
        with mock.patch.multiple(transforms, TIMELINE_CAB=slot["cab"], TRACK=slot["track"],
                                 BINDINGS=slot["bindings"], TRACK_PATH=slot["trackPath"]):
            written, _ = transforms.write_timeline(self.ready, (12.5, [], [], [0, 0, 0x7F800000, 0]),
                                                   "/EntryPoint/Live/Stages/MainStage/Model/ElichikaStageRig")
        native._validate_timeline(written, self.stock, 13, time.monotonic() + 300)
        self.assertEqual(group.stage_clip_slot(written)["trackPath"], SLOT_10015)

    def test_rule_a2_keeps_three_member_songs_on_10015(self):
        rows = [(10015, 3, 1, 1001503, "t15")]
        template, receipt = pick.pick_template(rows, 3, 1, {1: 290, 2: 293, 3: 281}, lambda row: self.stock)
        self.assertEqual((template["liveId"], template["rule"]), (10015, "a2-validated"))
        self.assertTrue(receipt["tried"][0]["slotSynthesized"])
        with self.assertRaises(stock.StockError) as caught:
            pick.pick_template(rows, 3, 1, {1: 1, 2: 294, 3: 1}, lambda row: self.stock)
        self.assertIn("slot 2 has 293 lip clips for 294 cues", str(caught.exception))


@unittest.skipUnless(MASTERDATA, "set SIFAC_TEST_STOCK_MASTERDATA to the stock GL masterdata.db")
class DebugLiveCatalog(unittest.TestCase):
    def test_the_debug_live_signature_and_exclusion(self):
        with sqlite3.connect(f"file:{MASTERDATA}?mode=ro", uri=True) as db:
            live = db.execute("SELECT music_id, live_member_mapping_id, display_order, name FROM m_live "
                              "WHERE live_id = 9999").fetchone()
            first = db.execute("SELECT name FROM m_live WHERE live_id = 10001").fetchone()
            difficulties = db.execute("SELECT is_count_target, consumed_lp FROM m_live_difficulty "
                                      "WHERE live_id = 9999").fetchall()
            assets = {row[0] for row in db.execute("SELECT live_3d_asset_master_id FROM m_live_mv "
                                                   "WHERE live_id = 9999")}
        self.assertEqual(live, (9999, 10001, 9999, first[0]))  # music 1's title key, live 10001's mapping
        self.assertEqual(difficulties, [(0, 0)])
        self.assertEqual(assets, {1000101})
        candidates = stock.template_candidates(MASTERDATA)
        self.assertNotIn(9999, [row[0] for row in candidates])
        self.assertIn(10001, [row[0] for row in candidates])
        counts = {row[1] for row in candidates}
        self.assertEqual(counts, {1, 2, 3, 4, 9, 10, 12})  # D19: none with 6 (0280), 7 (0330) or 11 (1380)
        with self.assertRaises(stock.StockError) as caught:
            stock.template_for(candidates, 6, 1)
        self.assertIn("D19 (나)", str(caught.exception))


@unittest.skipUnless(GROUP_RUN and GROUP_CONFIG, "set SIFAC_TEST_GROUP_0220_RUN and SIFAC_TEST_GROUP_0220_CONFIG")
class Group0220Unchanged(unittest.TestCase):
    def test_12085_is_still_picked_and_used_as_stored(self):
        work = Path(GROUP_RUN)
        raw = (work / "cache/timeline.unity3d").read_bytes()
        self.assertEqual(pick.ready_template(raw, 12085), (raw, None))
        cfg = json.loads(Path(GROUP_CONFIG).read_text())
        p0 = json.loads((work / "steps/P0.json").read_text())["result"]
        record = config.song_record(json.loads(Path(cfg["inputs"]["songsJson"]).read_text()), "0220")
        cues = pick.song_cues(work / "src" / cfg["lyrics"], work / "src" / (p0.get("score") or cfg["score"]),
                              list(enumerate(p0["music"]["slots"], 1)), pick.source_duration(record))
        p2 = json.loads((work / "steps/P2.json").read_text())["result"]
        row = tuple(p2["template"][key] for key in ("liveId", "members", "group", "assetId", "timeline"))
        template, receipt = pick.pick_template([row], 2, 1, cues, lambda found: raw)
        self.assertEqual({key: template[key] for key in ("liveId", "assetId", "timeline")},
                         {key: p2["template"][key] for key in ("liveId", "assetId", "timeline")})
        self.assertNotIn("lipShort", receipt["tried"][0])


if __name__ == "__main__":
    unittest.main()
