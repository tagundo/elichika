"""Resolve source GMK spotlight capabilities separately from song timing."""

from math import radians, tan
from struct import pack, unpack
import unittest

from stage_spotlight_asset import plan_spotlight_assets
from webtools.core.sifac_stage_special_controls import decode_spotlight_fields


def asset(attachment="lens_", clip="moving_lens", **fields):
    raw = bytes(0x44) + pack("<3f4BI", 8., 15., 1., 8, 0, 0, 0, 0) + bytes(0x18)
    return {"id": 4, "kind": 3, "attachment": attachment, "name": "Beam", "clip": clip,
            "loopMode": 1, "spotlight": decode_spotlight_fields(raw), **fields}


def stage(*assets):
    return {"hierarchy": {"nodes": [{"name": "Venue", "parent": None}, {"name": "Rig", "parent": 0},
                                    {"name": "lens_1", "parent": 1}, {"name": "lens_2", "parent": 1}]},
            "sourceSpotlightRotations": {"moving_lens": {}}, "sourceCues": list(assets)}


def score(*assets, entrance=2., span=8.):
    return [{"events": [{"id": f"cue-{i}", "start": entrance, "duration": span,
                         "stageSourceCue": emitter, "values": {}}
                        for i, emitter in enumerate(assets)]}]


class SpotlightAssetPlanTests(unittest.TestCase):
    def test_reuses_one_spotlight_asset_at_two_song_times(self):
        fixture = asset()
        workspace = stage(fixture, asset(id=5, name="Other available spotlight"))
        first = plan_spotlight_assets(workspace, score(fixture, entrance=4., span=20.), 14.)
        second = plan_spotlight_assets(workspace, score(fixture, entrance=8., span=2.), 30.)
        lhs, = first["windows"]
        rhs, = second["windows"]
        self.assertEqual((lhs["start"], lhs["end"], rhs["start"], rhs["end"]), (4., 14., 8., 10.))
        self.assertEqual(lhs["shaft"], rhs["shaft"])
        self.assertEqual(lhs["targets"], ["Venue/Rig/lens_1", "Venue/Rig/lens_2"])
        self.assertEqual(lhs["shaft"]["halfWidth"], 8. * tan(radians(7.5)))
        self.assertEqual(lhs["shaft"]["radialCoefficients"], [1., -1., 9.])
        self.assertEqual(first["issues"], [])
        self.assertEqual([row["id"] for row in first["unscheduled"]], [5])

    def test_reports_different_source_profiles_and_missing_bindings(self):
        fixture = asset()
        profiles = [({"rendererMode": 0}, "legacy textured spotlight renderer"),
                    ({"alternateTargetSelector": 3}, "alternate spotlight target selector"),
                    ({"projectionFlag": 1}, "spotlight projection mode"),
                    ({"angleDegrees": 0.}, "unresolved spotlight range or cone"),
                    ({"additionalWord": unpack("<I", pack("<f", 1.))[0]}, "separate registered spotlight core pass")]
        for values, reason in profiles:
            broken = {**fixture, "spotlight": {**fixture["spotlight"], **values}}
            plan = plan_spotlight_assets(stage(broken), score(broken), 5.)
            self.assertEqual(plan["windows"], [])
            self.assertEqual(plan["issues"], [{"effect": "Beam", "cue": "cue-0", "reason": reason}])
        unknown_anchor, missing_motion = asset(attachment="missing_"), asset(clip="unavailable")
        plan = plan_spotlight_assets(stage(), score(unknown_anchor, missing_motion), 5.)
        self.assertEqual([row["reason"] for row in plan["issues"]], ["missing source spotlight attachment",
                                                                     "missing source spotlight motion take"])

    def test_rejects_ambiguous_source_anchor_in_multiple_rigs(self):
        fixture = asset()
        workspace = stage(fixture)
        workspace["hierarchy"]["nodes"] += [{"name": "OtherRig", "parent": 0}, {"name": "lens_1", "parent": 4}]
        plan = plan_spotlight_assets(workspace, score(fixture), 5.)
        self.assertEqual(plan["issues"][0]["reason"], "ambiguous source spotlight attachment")
