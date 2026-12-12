"""Tests of sifac_port_effects (donor effects, Timeline length, stage-effect shell, G-FX), the D16 folder-timeline rule
(sifac_port_source.folder_timelines) and the detached donor rows (sifac_port_rows.donor_rows).

Optional real-data classes (originals read in place, never committed):
  SIFAC_TEST_TEMPLATE_12035   the plaintext stock 12035 Timeline (so2035_expert, the solo template)
  SIFAC_TEST_TEMPLATE_10015   the plaintext stock 10015 Timeline (so0015_expert, a group template; its stage slot is
                              made by sifac_port_template_pick.ready_template first, decision D13)
  SIFAC_TEST_STOCK_ROOT       a GL stock data root whose packs hold (or can download) the stock '`fg' stage effect
"""
from hashlib import sha256
import os
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for path in (HERE, ROOT, ROOT / "modtools"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import sifac_port_effects as effects  # noqa: E402
import sifac_port_source as source  # noqa: E402
from sifac_port_rows import donor_rows  # noqa: E402

TEMPLATE_12035 = os.environ.get("SIFAC_TEST_TEMPLATE_12035")
TEMPLATE_10015 = os.environ.get("SIFAC_TEST_TEMPLATE_10015")
STOCK_ROOT = os.environ.get("SIFAC_TEST_STOCK_ROOT")
# The decrypted shell payloads of the hand-made packs R18c, R29, R6 and R19 (all four ship the same bytes).
HAND_MADE_SHELL = {"android": "ad94df89c66d7a8386809d9cb5a38ab338568c9cf36c4e4a66d895f65d5e3f2f",
                   "ios": "fdfb6a68fbe3434aeffc8693bccc1707d97d790dc208fb2e967277c137ed9760"}
ROW = {"slots": [11], "group": 1}  # a music row whose slot has a SIFAS member


class FolderTimelines(unittest.TestCase):
    """D16: 1370's stage timeline is named after 1360 but embeds 1370's own source path."""

    RECORD = {"uses_other_song_timelines": ["1360"], "timelines": {
        "camera": [{"file": "timeline.pac/scene_1370_000_default.btlb",
                    "source_path": "data\\live\\1370\\timeline\\camera\\scene_1370_000_default.btl"}],
        "stage": [{"file": "timeline.pac/scene_stage_1360_00.btlb",
                   "source_path": "data\\live\\1370\\timeline\\stage\\scene_stage_1360_00.btl"}]}}

    def test_a_file_in_the_songs_own_folder_is_accepted_and_recorded(self):
        accepted, refused = source.folder_timelines("1370", self.RECORD)
        self.assertEqual(refused, [])
        self.assertEqual(accepted, [{"file": "timeline.pac/scene_stage_1360_00.btlb", "kind": "stage",
                                     "namedAfter": "1360",
                                     "sourcePath": "data\\live\\1370\\timeline\\stage\\scene_stage_1360_00.btl"}])
        self.assertEqual(source.refusals("1370", ROW, self.RECORD), [])

    def test_a_file_from_another_folder_or_a_missing_file_is_refused(self):
        other = {**self.RECORD, "timelines": {"stage": [{"file": "timeline.pac/scene_stage_1360_00.btlb",
                                                         "source_path": "data\\live\\1360\\timeline\\stage\\x.btl"}]}}
        reasons = source.refusals("1370", ROW, other)
        self.assertEqual(len(reasons), 1)
        self.assertIn("FOLDER_TIMELINE_RULE", reasons[0])
        self.assertEqual(len(source.refusals("0580", ROW, {"uses_other_song_timelines": ["0570"]})), 1)
        self.assertEqual(source.refusals("0580", ROW, {}), [])

    def test_source_folder(self):
        self.assertEqual(source.source_folder("data\\live\\1370\\timeline\\stage\\a.btl"), "1370")
        self.assertEqual(source.source_folder("data/live/0690/timeline/x.btl"), "0690")
        self.assertIsNone(source.source_folder(None))
        self.assertIsNone(source.source_folder("data\\stage\\x.btl"))


class Synthetic(unittest.TestCase):
    def test_the_stage_effect_key_is_per_song(self):
        shells = {"android": b"a", "ios": b"i"}
        key = effects.stage_effect_key(shells, 93690)
        self.assertEqual(key, "mvstagefx_" + sha256(b"ai/live/93690").hexdigest()[:16])
        self.assertNotEqual(key, effects.stage_effect_key(shells, 93200))
        with self.assertRaises(effects.EffectsError):
            effects.stage_effect_key({"android": b"a"}, 93690)

    def test_detached_tracks_are_stripped_donors(self):
        tracks = [("/StageEffect/Expert/Post", "GroupTrack", 0, 0),
                  ("/StageEffect/Expert/Post/Bloom", "LiveBloomTrack", 0, 44),
                  ("/StageEffect/Expert/Coloring/LED/inner", "LiveColoringTrack", 1, 3),
                  ("/StageEffect/Expert/Control/slot", "AnimationTrack", 0, 1)]
        rows = donor_rows(tracks, detached=("/StageEffect/Expert/Post/Bloom", "/StageEffect/Expert/Coloring/LED"))
        by_track = {row["track"]: row for row in rows}
        self.assertEqual(by_track["/StageEffect/Expert/Post/Bloom"]["decision"], "strip")
        self.assertIn("detached", by_track["/StageEffect/Expert/Post/Bloom"]["reason"])
        self.assertIn("detached", by_track["/StageEffect/Expert/Coloring/LED/inner"]["reason"])
        self.assertEqual(by_track["/StageEffect/Expert/Control/slot"]["decision"], "keep")
        self.assertEqual(donor_rows(tracks)[0]["decision"], "undecided")  # without the rule: an unmuted donor

    def test_detached_subtree_and_muted_face_lanes(self):
        root = "/MemberEffect/Expert/Post"
        tracks = [(root + "/Eye", "MemberEyeTrack", 1, 1),
                  (root + "2/Eye", "MemberEyeTrack", 1, 1),
                  ("/Member1/Eye", "MemberEyeTrack", 1, 0),
                  ("/Member1/Lip", "MemberLipSyncTrack", 1, 4)]
        rows = donor_rows(tracks, detached=[root])
        self.assertEqual([row["decision"] for row in rows], ["strip", "undecided", "strip", "undecided"])

    def test_local_shells_require_both_pinned_files(self):
        self.assertEqual(effects.SHELL_SHA256, HAND_MADE_SHELL)
        self.assertEqual(effects.shell_inputs({}), {})
        with self.assertRaisesRegex(effects.EffectsError, "both"):
            effects.local_shells({"stageEffectShells": {"ios": "only"}})
        with TemporaryDirectory() as folder:
            path = Path(folder) / "wrong"
            path.write_bytes(b"wrong")
            config = {"stageEffectShells": {platform: str(path) for platform in HAND_MADE_SHELL}}
            self.assertEqual(effects.shell_inputs(config), {"shell_ios": path, "shell_android": path})
            with self.assertRaisesRegex(effects.EffectsError, "differs"):
                effects.local_shells(config)

    def test_the_duration_must_be_a_song_length(self):
        for bad in (0, -1, float("nan"), 4000):
            with self.assertRaises(effects.EffectsError):
                effects.apply_timeline_rules(b"", duration=bad)


def shell_catalog(key, packs, *, bound=None):
    rows = {"columns": ["asset_path", "pack_name", "head", "size", "key1", "key2"]}
    catalogs = {"masterdata.db": {"m_live_3d_asset": {"columns": ["id", "stage_effect_asset_path"],
                                                      "rows": [[None, [1, bound or key]]]}}}
    for name, platform in (("asset_a_en.db", "android"), ("asset_i_en.db", "ios")):
        catalogs[name] = {"stage_effect": {**rows, "rows": [[None, [key, packs[platform], 0, 3069, 0, 0]]]}}
    return {"catalogs": catalogs}


class TemplateRules(unittest.TestCase):
    """apply_timeline_rules and G-FX on a stock template: only the stage slot and the member ambient stay in the
    quality category groups, the root gets FixedLength, a second pass changes nothing."""

    def check_template(self, raw, slot, ambient):
        out, receipt = effects.apply_timeline_rules(raw, duration=97.5)
        self.assertEqual(receipt["stageSlot"], slot)
        self.assertEqual(sorted(item["track"] for item in receipt["kept"]), sorted([slot, *ambient]))
        self.assertTrue(receipt["detached"])
        self.assertTrue(all(item["track"].split("/")[1] in effects.EFFECT_ROOTS for item in receipt["detached"]))
        self.assertEqual(receipt["duration"]["before"], {"mode": 0, "fixed": 0.0})
        again, second = effects.apply_timeline_rules(out, duration=97.5)
        self.assertEqual(second["detached"], [])
        self.assertEqual(again, out)
        from sifac_port_donor import strip, findings
        from sifac_port_group_timeline import _graph
        clean, stats = strip(out, slot)
        self.assertGreater(stats["neutralRim"], 0)
        self.assertGreater(stats["removedClips"]["LiveRimlightTrack"], 0)
        self.assertGreater(stats["removedBindings"], 0)
        self.assertEqual(stats["neutralRim"], sum(stats["removedClips"].get(k, 0)
                                                 for k in ("LiveRimlightTrack", "LivePropRimlightTrack")))
        _, _, names, trees, tracks, reachable, paths = _graph(clean)
        self.assertEqual(list(findings(names, trees, tracks, reachable, paths, slot)), [])
        rim = next(pid for pid, kind in names.items() if kind == "LiveRimlightClip")
        trees[rim]["intensity"] = 1.0
        self.assertIn("intensity", next(findings(names, trees, tracks, reachable, paths, slot)))
        # G-FX on the Timeline alone: the length passes; the member ambient still holds the donor clip until the
        # pack-time performer lighting rewrites it, so the gate names it; the shell checks need the P9 receipt.
        shells = {"android": b"a", "ios": b"i"}
        p9 = {"stageEffect": {"key": "mvstagefx_0123456789abcdef", "packs": {"android": "pa", "ios": "pi"},
                              "shells": {p: {"sha256": sha256(data).hexdigest()} for p, data in shells.items()}}}
        payloads = {"static/pa": b"a", "static/pi": b"i"}
        p7 = {"effects": {"stageSlot": receipt["stageSlot"]}}
        catalog = shell_catalog("mvstagefx_0123456789abcdef", {"android": "pa", "ios": "pi"})
        # Receipt and payload agree, but neither is the pinned shell. A missing platform must also be reported.
        missing = shell_catalog("mvstagefx_0123456789abcdef", {"android": "pa", "ios": "pi"})
        del missing["catalogs"]["asset_i_en.db"]
        invalid = effects.gate_effects(out, missing, payloads, duration=97.5, p7=p7, p9=p9)
        self.assertIn("no ios stage-effect catalog", invalid["findings"])
        self.assertEqual(sum("not the neutral shell" in issue for issue in invalid["findings"]), 2)
        pins = {p: sha256(data).hexdigest() for p, data in shells.items()}
        with mock.patch.object(effects, "SHELL_SHA256", pins):
            result = effects.gate_effects(out, catalog, payloads, duration=97.5, p7=p7, p9=p9)
        self.assertEqual(result["durationMode"], 1)
        self.assertEqual(result["findings"], [f"donor clips remain under the quality categories: {sorted(ambient)}"])
        wrong = effects.gate_effects(raw, shell_catalog("x", {"android": "pa", "ios": "pb"}, bound="`fg"),
                                     {"static/pa": b"z"}, duration=97.5, p7=p7, p9=p9)
        self.assertFalse(wrong["pass"])
        self.assertEqual(len(wrong["findings"]), 7)  # length, donors, binding, two rows, two payloads
        # A stored-take Timeline: P1 adds child tracks under the slot (stage_clip_slot then finds no slot); the gate
        # takes the slot from the P7 receipt, so the takes under it are the port's own.
        unknown = effects.gate_effects(out, shell_catalog("mvstagefx_0123456789abcdef", {"android": "pa", "ios": "pi"}),
                                       payloads, duration=97.5, p7={}, p9=p9)
        self.assertIn("the P7 receipt names no stage slot (it predates the donor-effect rule)", unknown["findings"])
        return receipt

    @unittest.skipUnless(TEMPLATE_12035, "Set SIFAC_TEST_TEMPLATE_12035.")
    def test_12035(self):
        receipt = self.check_template(Path(TEMPLATE_12035).read_bytes(),
                                      "/StageEffect/Expert/Control/fx_stg_so2035_02_root",
                                      ["/MemberEffect/Expert/MemberAmbient/Member1 (1)"])
        detached = {item["track"] for item in receipt["detached"]}
        self.assertIn("/StageEffect/Expert/Post/Flare1", detached)
        self.assertIn("/StageEffect/Expert/Display/main_01", detached)
        self.assertIn("/PropEffect/Expert/PropAmbient/Live Prop Ambient Track", detached)
        self.assertEqual(len(detached), 33)

    @unittest.skipUnless(TEMPLATE_10015, "Set SIFAC_TEST_TEMPLATE_10015.")
    def test_10015_after_its_stage_slot(self):
        import sifac_port_template_pick as pick

        raw, _ = pick.ready_template(Path(TEMPLATE_10015).read_bytes(), 10015)
        out, receipt = effects.apply_timeline_rules(raw, duration=120.0)
        kept = sorted(item["track"] for item in receipt["kept"])
        self.assertEqual(sum("/MemberAmbient/" in track for track in kept), 3)
        self.assertEqual(sum(track.startswith("/StageEffect/") for track in kept), 1)


@unittest.skipUnless(STOCK_ROOT, "Set SIFAC_TEST_STOCK_ROOT.")
class StockShell(unittest.TestCase):
    def test_the_shell_is_the_hand_made_packs_shell(self):
        shells, receipt = effects.stage_effect_shells(STOCK_ROOT)
        self.assertEqual({platform: sha256(data).hexdigest() for platform, data in shells.items()}, HAND_MADE_SHELL)
        self.assertEqual({platform: receipt[platform]["bytes"] for platform in shells}, {"android": 3069, "ios": 3069})


if __name__ == "__main__":
    unittest.main()
