"""The MV install check's face clip copy rule (mv_studio_native_assets._face_copies) and its writer
(sifac_port_face.grow_lanes): copies of a /Member<k>/Eye or /Member<k>/Gaze lane's own clip are accepted exactly as the
writer makes them, against the stock template, and every near miss is refused.

Real data, read in place (the same variables as test_stage_timeline_transforms):
  ELICHIKA_TEST_TIMELINE_DONOR  the stock Android so2035 expert bindings Timeline (Member1 Eye 59 clips, Gaze 34)
  SIFAC_TEST_GROUP_0220_RUN     a port_song WORK of song 0220 that finished P7 (group Timeline with camera copies)
"""
import math
import os
from pathlib import Path
import time
import unittest
from unittest import mock

from test_stage_timeline_transforms import _DONOR, _GROUP_RUN, _clone, _edit, _preload, _ptr, _save, _tree

COPIES = "The independent camera objects do not match the selected stage template."
FOREIGN = "The timeline introduces a reference outside the selected stage template."


def _lanes(raw, slot=1):
    import sifac_port_face as face

    return {kind: face._path_id(lane["id"]) for kind, lane in face._lanes(raw, "test", slot).items()}


def _bundle(asset):
    bundle, = [obj for obj in asset.objects.values() if obj.type.name == "AssetBundle"]
    return bundle


def _share(asset, orphan):
    """Delete the new object ``orphan`` and its preload entry (a test shares another copy's playable in its place)."""
    del asset.objects[orphan]
    bundle = _bundle(asset)
    tree = bundle.read_typetree(check_read=True)
    tree["m_PreloadTable"] = [pointer for pointer in tree["m_PreloadTable"] if pointer["m_PathID"] != orphan]
    tree["m_Container"][0][1]["preloadSize"] = len(tree["m_PreloadTable"])
    bundle.save_typetree(tree)


@unittest.skipUnless(_DONOR, "Set ELICHIKA_TEST_TIMELINE_DONOR to the stock Android so2035 expert bindings Timeline "
                             "(CAB-2b0f3449..., sha256 b2ccaeed...).")
class FaceCopyRegistrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sifac_port_face as face

        cls.donor = Path(_DONOR).read_bytes()
        cls.lanes = _lanes(cls.donor)
        cls.eye, cls.gaze = cls.lanes["eyes"], cls.lanes["gaze"]
        cls.timeline, cls.added = face.grow_lanes(cls.donor, {cls.eye: 40, cls.gaze: 21})

    def validate(self, raw, stock=None):
        import mv_studio_native_assets as native

        return native._validate_timeline(raw, self.donor if stock is None else stock, 13, time.monotonic() + 300)

    def refused(self, change, message=COPIES, raw=None):
        edited = _edit(self.timeline if raw is None else raw, change)
        with self.assertRaises(ValueError) as caught:
            self.validate(edited)
        self.assertEqual(str(caught.exception), message)

    def copy_rows(self, asset, lane):
        return _tree(asset, lane)["m_Clips"]

    def edit_copy_row(self, **values):
        def change(asset):
            tree = _tree(asset, self.eye)
            tree["m_Clips"][-1].update(values)
            _save(asset, self.eye, tree)
        change.__name__ = ",".join(values)
        return change

    def edit_copy_playable(self, lane=None, **values):
        def change(asset):
            path = self.added[lane or self.eye][-1]
            _save(asset, path, {**_tree(asset, path), **values})
        change.__name__ = ",".join(values)
        return change

    def test_writer_appends_copies_of_the_lanes_own_clip(self):
        import UnityPy

        before, = UnityPy.load(self.donor).assets
        after, = UnityPy.load(self.timeline).assets
        start = max(before.objects) + 1
        self.assertEqual(sorted(self.added), sorted((self.eye, self.gaze)))
        self.assertEqual([path for lane in sorted(self.added) for path in self.added[lane]],
                         list(range(start, start + 61)))
        self.assertEqual(set(after.objects) - set(before.objects), {path for ids in self.added.values() for path in ids})
        for lane, count in ((self.eye, 40), (self.gaze, 21)):
            stock, grown = _tree(before, lane)["m_Clips"], _tree(after, lane)["m_Clips"]
            self.assertEqual(grown[:len(stock)], stock)
            self.assertEqual([row["m_Asset"]["m_PathID"] for row in grown[len(stock):]], self.added[lane])
            self.assertEqual(len(grown), len(stock) + count)
            template = _tree(before, stock[0]["m_Asset"]["m_PathID"])
            weight = "weight" if lane == self.eye else "weightForDirection"
            for row, path in zip(grown[len(stock):], self.added[lane]):
                self.assertEqual(row, {**stock[0], "m_Asset": _ptr(path), "m_Start": 0., "m_Duration": 0.})
                self.assertEqual(_tree(after, path), {**template, weight: 0.})
        table = _tree(after, _bundle(after).path_id)
        self.assertEqual(table["m_PreloadTable"][-61:], [_ptr(path) for lane in sorted(self.added)
                                                          for path in self.added[lane]])
        self.assertEqual(table["m_Container"][0][1]["preloadSize"], len(table["m_PreloadTable"]))

    def test_writer_refuses_a_lane_it_cannot_grow(self):
        import mv_studio_native_assets as native
        import sifac_port_face as face

        def empty(asset):
            _save(asset, self.gaze, {**_tree(asset, self.gaze), "m_Clips": []})

        with self.assertRaisesRegex(face.FaceError, "nothing to copy"):
            face.grow_lanes(_edit(self.donor, empty), {self.gaze: 1})
        with mock.patch.object(native, "_FACE_MAX_CLIPS", 60), self.assertRaisesRegex(face.FaceError, "at most 60"):
            face.grow_lanes(self.donor, {self.eye: 2})
        self.assertEqual(face.grow_lanes(self.donor, {self.eye: 0}), (self.donor, {}))

    def test_accepts_the_copies_and_the_patched_lanes(self):
        from webtools.core import sifac_native_eye_binding as eyes
        import sifac_port_face as face

        self.assertEqual(self.validate(self.timeline), {"faces": dict(sorted(self.added.items())), "takes": 0,
                                                        "cameras": 0})
        self.assertEqual(self.validate(self.donor), {"faces": {}, "takes": 0, "cameras": 0})
        blinks = [{"start": 1 + .5 * i, "stop": 1.2 + .5 * i, "weight": .8, "index": 12 if i % 3 else 1,
                   "curve": [(0., 0.), (.5, 1.), (1., 0.)]} for i in range(99)]
        gaze = [{"start": 1 + .7 * i, "stop": 1.5 + .7 * i, "target": 31 + i % 6, "weightForDirection": .5,
                 "timing": {"easeIn": .1, "blendOut": .05}, "mixInCurve": [(0., 0.), (.4, .9), (1., 1.)],
                 "mixOutCurve": [(0., 1.), (1., 0.)]} for i in range(55)]
        patched = eyes.patch_timeline(face.unmute_lanes(self.timeline, {self.eye, self.gaze}), "test", blinks=blinks,
                                      gaze=gaze, member_slot=1)
        self.assertEqual(self.validate(patched)["faces"], dict(sorted(self.added.items())))
        lanes = {kind: {"label": label, "pathId": lane, "clips": clips, "copies": len(self.added[lane]),
                        "copyIds": self.added[lane]}
                 for kind, label, lane, clips in (("eyes", "Member1/Eye", self.eye, 59),
                                                  ("gaze", "Member1/Gaze", self.gaze, 34))}
        import json

        entry = {"slot": 1, "blinks": json.loads(json.dumps(blinks)), "gaze": json.loads(json.dumps(gaze)),
                 "lanes": lanes}
        self.assertEqual(face.readback(patched, [entry]), [])
        wrong = {**entry, "lanes": {**lanes, "gaze": {**lanes["gaze"], "copyIds": self.added[self.gaze][::-1]}}}
        self.assertEqual(face.readback(patched, [wrong]),
                         ["Member1 gaze: the lane's tail clips are not its recorded copies of its own clip"])

    def test_refuses_copies_on_another_track(self):
        def lip_lane(asset):
            lanes = [path for path, obj in asset.objects.items() if obj.type.name == "MonoBehaviour"
                     and _tree(asset, path).get("m_Name") == "LipSync"]
            lane, = lanes
            tree = _tree(asset, lane)
            row = tree["m_Clips"][0]
            copy = _clone(asset, row["m_Asset"]["m_PathID"], _tree(asset, row["m_Asset"]["m_PathID"]))
            tree["m_Clips"].append({**row, "m_Asset": _ptr(copy)})
            _save(asset, lane, tree)
            _preload(asset, [_ptr(copy)])

        def renamed_lane(asset):
            _save(asset, self.eye, {**_tree(asset, self.eye), "m_Name": "Eye2"})

        def eye_copy_on_the_gaze_lane(asset):
            tree = _tree(asset, self.gaze)
            tree["m_Clips"][-1]["m_Asset"] = _ptr(self.added[self.eye][-1])
            _save(asset, self.gaze, tree)
            eye = _tree(asset, self.eye)
            eye["m_Clips"].pop()
            _save(asset, self.eye, eye)

        for change in (lip_lane, renamed_lane, eye_copy_on_the_gaze_lane):
            with self.subTest(change.__name__):
                self.refused(change)

        def renamed_stock_member(asset):  # the stock parent of the lane is not a Member<k> group
            parent = _tree(asset, self.eye)["m_Parent"]["m_PathID"]
            _save(asset, parent, {**_tree(asset, parent), "m_Name": "Rina"})

        with self.subTest("renamed member group"), self.assertRaises(ValueError) as caught:
            self.validate(self.timeline, _edit(self.donor, renamed_stock_member))
        self.assertEqual(str(caught.exception), COPIES)

    def test_refuses_foreign_and_changed_references(self):
        import UnityPy

        asset, = UnityPy.load(self.donor).assets
        gaze_script = _tree(asset, _tree(asset, self.gaze)["m_Clips"][0]["m_Asset"]["m_PathID"])["m_Script"]
        other_lane = {"m_FileID": 0, "m_PathID": self.gaze}
        for change in (self.edit_copy_playable(m_Script=gaze_script),
                       self.edit_copy_playable(m_GameObject=other_lane),
                       self.edit_copy_playable(m_GameObject={"m_FileID": 1, "m_PathID": 5}),
                       self.edit_copy_row(m_ParentTrack=other_lane)):
            with self.subTest(change.__name__):
                self.refused(change)

        def lane_script(asset):  # the lane itself becomes another (stock) track class
            _save(asset, self.eye, {**_tree(asset, self.eye), "m_Script": _tree(asset, self.gaze)["m_Script"]})

        self.refused(lane_script)

    def test_refuses_shared_playables(self):
        def twice(asset):
            tree = _tree(asset, self.eye)
            tree["m_Clips"][-2]["m_Asset"] = tree["m_Clips"][-1]["m_Asset"]
            _save(asset, self.eye, tree)

        def across_lanes(asset):
            tree = _tree(asset, self.gaze)
            tree["m_Clips"].append({**tree["m_Clips"][-1], "m_Asset": _ptr(self.added[self.eye][0])})
            _save(asset, self.gaze, tree)

        def stock_playable_held_by_a_copy_row(asset):  # the copy's own playable is then an unreferenced addition
            tree = _tree(asset, self.eye)
            tree["m_Clips"][-1]["m_Asset"] = tree["m_Clips"][0]["m_Asset"]
            _save(asset, self.eye, tree)

        def twice_without_an_orphan(asset):  # every new object is held, one of them by two copy rows
            tree = _tree(asset, self.eye)
            _share(asset, tree["m_Clips"][-1]["m_Asset"]["m_PathID"])
            tree["m_Clips"][-1]["m_Asset"] = tree["m_Clips"][-2]["m_Asset"]
            _save(asset, self.eye, tree)

        for change in (twice, across_lanes, stock_playable_held_by_a_copy_row, twice_without_an_orphan):
            with self.subTest(change.__name__):
                self.refused(change)

    def test_refuses_more_than_the_bound(self):
        import mv_studio_native_assets as native

        with mock.patch.object(native, "_FACE_MAX_CLIPS", 59 + 40):
            self.validate(self.timeline)
        with mock.patch.object(native, "_FACE_MAX_CLIPS", 59 + 39), self.assertRaises(ValueError) as caught:
            self.validate(self.timeline)
        self.assertEqual(str(caught.exception), COPIES)

    def test_refuses_extra_field_differences(self):
        def curve(**values):
            def change(asset):
                tree = _tree(asset, self.eye)
                tree["m_Clips"][-1]["m_MixInCurve"].update(values)
                _save(asset, self.eye, tree)
            change.__name__ = "curve " + ",".join(values)
            return change

        def keys(count, value=0.):
            def change(asset):
                tree = _tree(asset, self.eye)
                key = {"time": 0., "value": value, "inSlope": 0., "outSlope": 0., "weightedMode": 0, "inWeight": 1 / 3,
                       "outWeight": 1 / 3}
                tree["m_Clips"][-1]["m_MixInCurve"]["m_Curve"] = [dict(key) for _ in range(count)]
                _save(asset, self.eye, tree)
            change.__name__ = f"{count} keys {value}"
            return change

        rows = [self.edit_copy_row(**{key: value}) for key, value in (
            ("m_ClipIn", .5), ("m_TimeScale", 2.), ("m_PreExtrapolationMode", 1), ("m_PostExtrapolationMode", 2),
            ("m_PostExtrapolationTime", 1.), ("m_Recordable", 1), ("m_Version", 2), ("m_Start", math.nan),
            ("m_Duration", -1.), ("m_EaseInDuration", math.inf), ("m_BlendInDuration", -2.),
            ("m_BlendOutCurveMode", 2), ("m_DisplayName", "x" * 241))]
        playables = [self.edit_copy_playable(**{key: value}) for key, value in (
            ("m_Name", "Other"), ("m_Enabled", 0), ("weight", 1.5), ("weight", math.nan), ("index", -1),
            ("splitScreenSetting", {"UseSetting": 1, "Index": 1, "Weight": 1.}))]
        playables.append(self.edit_copy_playable(self.gaze, weightForDirection=-.25))
        for change in (*rows, *playables, curve(m_PreInfinity=0), curve(m_RotationOrder=0), keys(1025),
                       keys(1, math.nan)):
            with self.subTest(change.__name__):
                self.refused(change)
        self.validate(_edit(self.timeline, keys(1024)))  # the bound itself is accepted

    def test_refuses_a_copy_that_is_not_at_the_tail(self):
        def swapped(asset):
            tree = _tree(asset, self.eye)
            clips = tree["m_Clips"]
            clips[3], clips[-1] = clips[-1], clips[3]
            _save(asset, self.eye, tree)

        def stock_clip_dropped(asset):
            tree = _tree(asset, self.eye)
            tree["m_Clips"].pop(0)
            _save(asset, self.eye, tree)

        for change in (swapped, stock_clip_dropped):
            with self.subTest(change.__name__):
                self.refused(change)

    def test_refuses_preload_mismatches(self):
        def missing(asset):
            bundle = _bundle(asset)
            tree = bundle.read_typetree(check_read=True)
            tree["m_PreloadTable"].pop()
            tree["m_Container"][0][1]["preloadSize"] -= 1
            bundle.save_typetree(tree)

        def range_not_grown(asset):
            bundle = _bundle(asset)
            tree = bundle.read_typetree(check_read=True)
            tree["m_Container"][0][1]["preloadSize"] -= 1
            bundle.save_typetree(tree)

        def stray(asset):
            _preload(asset, [_ptr(self.eye)])

        def duplicate(asset):
            _preload(asset, [_ptr(self.added[self.eye][0])])

        def unreferenced_copy(asset):  # a preloaded playable no lane holds is left to the camera rule
            path = self.added[self.eye][0]
            _preload(asset, [_ptr(_clone(asset, path, _tree(asset, path)))])

        for change in (missing, range_not_grown, stray, duplicate):
            with self.subTest(change.__name__):
                self.refused(change)
        with self.subTest("unreferenced copy"), self.assertRaises(ValueError):
            self.validate(_edit(self.timeline, unreferenced_copy))

    def test_refuses_a_lane_that_had_no_clip(self):
        def empty(asset):
            _save(asset, self.gaze, {**_tree(asset, self.gaze), "m_Clips": []})

        def one_copy(asset):
            tree = _tree(asset, self.gaze)
            row = tree["m_Clips"][0]
            path = row["m_Asset"]["m_PathID"]
            copy = _clone(asset, path, {**_tree(asset, path), "weightForDirection": 0.})
            _save(asset, self.gaze, {**tree, "m_Clips": [{**row, "m_Asset": _ptr(copy)}]})
            _preload(asset, [_ptr(copy)])

        stock = _edit(self.donor, empty)
        with self.assertRaises(ValueError) as caught:
            self.validate(_edit(self.donor, one_copy), stock)
        self.assertEqual(str(caught.exception), COPIES)


@unittest.skipUnless(_GROUP_RUN and Path(_GROUP_RUN, "p7-timeline.unity3d").is_file(),
                     "Set SIFAC_TEST_GROUP_0220_RUN to a port_song WORK of song 0220 that has finished P7 "
                     "(cache/timeline.unity3d, p7-timeline.unity3d).")
class FaceCopyGroupRegistrationTest(unittest.TestCase):
    def test_face_copies_stored_takes_and_camera_copies_together(self):
        """The group P7 Timeline (independent camera copies), every member's Eye and Gaze lane grown, then stored take
        tracks under its stage slot (P1 after P7): one install check accepts all three, each rule its own objects."""
        import UnityPy
        import mv_studio_native_assets as native
        from sifac_port_group_timeline import stage_clip_slot
        import sifac_port_face as face
        import stage_timeline_takes as takes
        import stage_timeline_transforms as writer
        from test_stage_timeline_transforms import install_on_donor, stored_document

        stock, group = (Path(_GROUP_RUN, name).read_bytes() for name in ("cache/timeline.unity3d",
                                                                          "p7-timeline.unity3d"))
        cameras = len(UnityPy.load(group).assets[0].objects) - len(UnityPy.load(stock).assets[0].objects)
        lanes = {lane: 7 + index for index, lane in enumerate(
            lane for slot in (1, 2) for lane in _lanes(group, slot).values())}
        grown, added = face.grow_lanes(group, lanes)
        self.assertEqual({lane: len(ids) for lane, ids in added.items()}, lanes)
        slot = stage_clip_slot(grown)
        with mock.patch.multiple(writer, TIMELINE_CAB=slot["cab"], TRACK=slot["track"], BINDINGS=slot["bindings"],
                                 TRACK_PATH=slot["trackPath"]), \
                mock.patch.multiple(takes, TIMELINE_CAB=slot["cab"], TRACK=slot["track"]):
            _, timeline, receipt = install_on_donor(stored_document(), grown)
        objects = receipt["storedTakeTracks"]["objects"]
        self.assertGreater(cameras, 0)
        self.assertEqual(native._validate_timeline(grown, stock, 13, time.monotonic() + 300),
                         {"faces": dict(sorted(added.items())), "takes": 0, "cameras": cameras})
        self.assertEqual(native._validate_timeline(timeline, stock, 13, time.monotonic() + 300),
                         {"faces": dict(sorted(added.items())), "takes": objects, "cameras": cameras})
        newest = max(path for ids in added.values() for path in ids)
        self.assertGreater(min(set(UnityPy.load(timeline).assets[0].objects) - set(UnityPy.load(grown).assets[0]
                                                                                    .objects)), newest)
        first, second = (_lanes(group, slot)["eyes"] for slot in (1, 2))

        def shared_across_members(asset):  # Member2's last Eye copy holds Member1's last copy playable
            tree = _tree(asset, second)
            _share(asset, tree["m_Clips"][-1]["m_Asset"]["m_PathID"])
            tree["m_Clips"][-1]["m_Asset"] = _ptr(added[first][-1])
            _save(asset, second, tree)

        with self.assertRaises(ValueError) as caught:
            native._validate_timeline(_edit(grown, shared_across_members), stock, 13, time.monotonic() + 300)
        self.assertEqual(str(caught.exception), COPIES)


if __name__ == "__main__":
    unittest.main()
