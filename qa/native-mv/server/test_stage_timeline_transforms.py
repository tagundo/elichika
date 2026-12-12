import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from zlib import crc32

from stage_timeline_materials import material_binding
from stage_timeline_transforms import f32, stream_motion
from webtools.core.model_animation import _evaluate, _streamed


def transforms():
    return {"Floor": {"m_LocalPosition": {"x": 1, "y": 2, "z": 3}}}


def motion(keys, path="Floor"):
    return {"duration": 8, "curves": [{"path": path, "property": "localPosition.z", "keys": keys}]}


class NativeStageTimelineTest(unittest.TestCase):
    def unpack(self, rows):
        _, bindings, endpoints, words = stream_motion(motion(rows), transforms())
        self.assertEqual(bindings[0]["path"], crc32(b"Floor"))
        self.assertEqual(bindings[0]["attribute"], 1)
        return _streamed({"curveCount": len(endpoints), "data": words}, None)

    def test_exact_held_float32_times_and_unaffected_axes(self):
        channels = self.unpack([[0, 3, 0, 0, True], [2.433333333333, 7, 0, 0, True],
                                [4.034, 0, 0, 0, True]])
        self.assertEqual(_evaluate(channels[0], 6), 1)
        self.assertEqual(_evaluate(channels[1], 6), 2)
        self.assertEqual(_evaluate(channels[2], f32(2.433333333333) - .000001), 3)
        self.assertEqual(_evaluate(channels[2], f32(2.433333333333)), 7)
        self.assertEqual(_evaluate(channels[2], f32(4.034)), 0)
        self.assertEqual(_evaluate(channels[2], 8), 0)

    def test_uses_source_hermite_tangents_between_continuous_keys(self):
        channels = self.unpack([[0, 3, 0, 0], [2, 7, 4, 0]])
        self.assertAlmostEqual(_evaluate(channels[2], 1), 4)
        self.assertEqual(_evaluate(channels[2], 2), 7)

    def test_missing_transform_target_fails(self):
        with self.assertRaisesRegex(ValueError, "does not exist"):
            stream_motion(motion([[0, 3, 0, 0, True]], "Other"), transforms())

    def test_generated_emitters_keep_distinct_properties_and_activation(self):
        tree = transforms()
        tree.update({"A/Row": tree["Floor"], "D/Row": tree["Floor"], "A/BeamMesh": {}, "D/BeamMesh": {}})
        doc = motion([[0, 3, 0, 0, True]])
        generated = [motion([[0, n, 0, 0, True]], path)["curves"] for path, n in (("A/Row", 6), ("D/Row", 9))]
        activation = {"A/BeamMesh": [(0, 0), (2, 1)], "D/BeamMesh": [(0, 0), (6, 1)]}
        material = material_binding("Floor", "_TintColor", 2)
        material_channels = [(material, [[0, .25, 0, 0, True], [3, .75, 0, 0, True]])]
        _, bindings, endpoints, words = stream_motion(doc, tree, material_channels,
                                                       generated_curves=generated, activation=activation)
        curves = _streamed({"curveCount": len(endpoints), "data": words}, None)
        self.assertEqual([(row["path"], row["typeID"]) for row in bindings], [
            (crc32(path.encode()), typ) for path, typ in (("A/Row", 4), ("D/Row", 4), ("Floor", 4),
                                                        ("A/BeamMesh", 1), ("D/BeamMesh", 1), ("Floor", 23))])
        self.assertEqual(bindings[-1], material)
        self.assertEqual([_evaluate(curves[i], 4) for i in (2, 5, 8, 9, 10, 11)], [6, 9, 3, 1, 0, .75])
        with self.assertRaisesRegex(ValueError, "same curve"):
            stream_motion(doc, tree, generated_curves=[doc["curves"]], activation=activation)

    def test_eight_laser_emitter_groups_and_the_stored_rest_group_fit(self):
        """install() streams the document curves, one group per laser emitter (at most 8 in the stage motion) and,
        with stored takes, one more group of rest curves: ten groups."""
        tree = {f"E{index}/Row": transforms()["Floor"] for index in range(10)}
        tree.update(transforms())
        doc = motion([[0, 3, 0, 0, True]])
        generated = [motion([[0, index, 0, 0, True]], f"E{index}/Row")["curves"] for index in range(10)]
        _, bindings, _, _ = stream_motion(doc, tree, generated_curves=generated[:9])
        self.assertEqual(len(bindings), 10)
        with self.assertRaisesRegex(ValueError, "Choose the typed source and generated transform curves"):
            stream_motion(doc, tree, generated_curves=generated)


def stored_document(swing_start=.5):
    """A synthetic stage with two stored groups (a repeat take with a 34 ms window, a clip_end one-shot that
    restores rest) and one main curve that is not stored."""
    from stage_scene_takes import compile_takes
    from test_stage_scene_takes import NODES, RAY, SWING, clip_end, event, stage_of

    lanes = [{"id": "swing", "events": [event("swing", swing_start, 2.2, order=1, mode=1),
                                        event("swing", 3.2, .034, order=2, mode=1, clip_in=2.2)]},
             {"id": "ray", "events": [clip_end(event("ray", 1., 3.5, order=3), 4.5)]}]
    main = [{"path": "root", "property": "localScale.y", "keys": [[0., 1., 0., 0., True], [2., 2., 0., 0., True]]}]
    curves, _, stored = compile_takes(stage_of(NODES, [SWING, RAY]), lanes, 8., sources={"swing": SWING[1],
                                                                                         "ray": RAY[1]},
                                      base=lambda *_: main, take_storage="stored", l0_lane_ends=True)
    return {"duration": 8., "curves": curves, "storedTakes": stored}


class StoredTakeTrackPlanTest(unittest.TestCase):
    def test_plan_streams_every_take_clip_and_the_rest_pose(self):
        from stage_stored_takes import rest_curves, take_clip_curves, timeline_plan
        from stage_timeline_takes import prepare_take_tracks
        from test_stage_scene_takes import NODES, transforms_of

        document = stored_document()
        rigs = transforms_of(NODES)
        rest, tracks = prepare_take_tracks(document, rigs, (document["curves"],))
        groups = document["storedTakes"]["groups"]
        self.assertEqual(rest, rest_curves(groups, rigs))
        self.assertEqual([track["name"] for track in tracks], ["ElichikaTake/swing#0", "ElichikaTake/ray#0"])
        for track, group in zip(tracks, groups):
            self.assertEqual(track["rows"], timeline_plan(group, 8.))
            for index, clip in enumerate(track["clips"]):
                duration, bindings, endpoints, words = clip["motion"]
                self.assertEqual(duration, group["clips"][index]["length"])
                decoded = _streamed({"curveCount": len(endpoints), "data": words}, None)
                curves = {(row["path"], row["property"]): row["keys"] for row in take_clip_curves(group, index)}
                column = 0
                for binding, target in zip(bindings, group["targets"]):
                    self.assertEqual(binding["path"], crc32(target["path"].encode()))
                    for axis in {"localPosition": "xyz", "localRotation": "xyzw"}[target["property"]]:
                        keys = curves.get((target["path"], f"{target['property']}.{axis}"))
                        for key in keys or ():
                            self.assertAlmostEqual(_evaluate(decoded[column], f32(key[0])), key[1], places=5)
                        if keys is None:  # not emitted: the rig rest
                            self.assertEqual(_evaluate(decoded[column], 1.), f32(target["rest"]["xyzw".index(axis)]))
                        column += 1
                self.assertEqual(column, len(endpoints))
            self.assertEqual(track["rest"]["motion"][0], 8.)
        document["curves"].append({"path": "root/bone", "property": "localRotation.x", "keys": [[0., 0., 0., 0.]]})
        with self.assertRaisesRegex(ValueError, "root/bone localRotation is bound twice"):
            prepare_take_tracks(document, rigs, (document["curves"],))
        document["curves"].pop()
        rigs["root/ray"]["m_LocalPosition"]["z"] += .5
        with self.assertRaisesRegex(ValueError, "rest pose of root/ray localPosition differs"):
            prepare_take_tracks(document, rigs, (document["curves"],))


_DONOR = os.environ.get("ELICHIKA_TEST_TIMELINE_DONOR")


def install_on_donor(document, timeline=None):
    """Run install() on the real Timeline donor (or ``timeline``, with the stage slot constants set for it) with the
    stage side (bundle, rig, Animator) stood in."""
    import UnityPy
    import stage_timeline_transforms as writer
    from test_stage_scene_takes import NODES, transforms_of

    original = UnityPy.load
    rig = MagicMock(path_id=7)
    rig.assets_file.name = "CAB-stage"
    animator = MagicMock()
    animator.type.name = "Animator"
    animator.read_typetree.return_value = {"m_GameObject": writer.pptr(7)}
    stage = MagicMock()
    stage.file.save.return_value = b"saved stage"
    reopened = MagicMock()
    reopened.assets = [SimpleNamespace(name="CAB-stage", objects={99: animator})]

    def load(raw):
        return stage if raw == b"UnityFS\0stage" else reopened if raw == b"saved stage" else original(raw)

    with patch.object(writer.UnityPy, "load", side_effect=load), \
            patch.object(writer, "parsed_scene_identity", return_value="scene"), \
            patch.object(writer, "transform_tree", return_value=(rig, {}, transforms_of(NODES), "/Target/Rig")), \
            patch.object(writer, "add_animator", return_value=99):
        return writer.install(b"UnityFS\0stage", Path(_DONOR).read_bytes() if timeline is None else timeline,
                              b"animator", document)


@unittest.skipUnless(_DONOR, "Set ELICHIKA_TEST_TIMELINE_DONOR to the stock Android so2035 expert bindings Timeline "
                             "(CAB-2b0f3449..., sha256 b2ccaeed...).")
class StoredTakeTimelineTest(unittest.TestCase):
    """install() with storedTakes: override tracks under the stock track, round-tripped from the written bundle."""

    def install(self, document):
        return install_on_donor(document)

    def test_no_orphan_rest_clip_when_a_lane_starts_at_zero_and_holds(self):
        import UnityPy

        _, timeline, receipt = self.install(stored_document(swing_start=0.))
        written, = UnityPy.load(timeline).assets
        tracks = receipt["storedTakeTracks"]["tracks"]
        self.assertEqual(sorted(track["clips"] for track in tracks), [1, 2])
        used = set()
        for track in tracks:
            child = written.objects[track["pathId"]].read_typetree(check_read=True)
            for row in child["m_Clips"]:
                playable = written.objects[row["m_Asset"]["m_PathID"]].read_typetree(check_read=True)
                used.add(playable["m_Clip"]["m_PathID"])
        emitted = {obj.path_id for obj in written.objects.values() if obj.type.name == "AnimationClip"
                   and obj.read_typetree(check_read=True)["m_Name"].startswith("ElichikaTake/")}
        self.assertEqual(len(used), 3)
        self.assertEqual(emitted, used)

    def test_install_adds_override_tracks_without_binding_rows(self):
        import UnityPy
        import stage_timeline_transforms as writer
        from stage_stored_takes import rest_curves
        from stage_timeline_takes import RULE
        from test_stage_scene_takes import NODES, transforms_of

        original = UnityPy.load
        donor = Path(_DONOR).read_bytes()
        document = stored_document()
        _, timeline, receipt = self.install(document)
        plain_document = {"duration": 8., "curves": document["curves"]}
        _, plain, plain_receipt = self.install(plain_document)
        rest = rest_curves(document["storedTakes"]["groups"], transforms_of(NODES))
        main = stream_motion(plain_document, transforms_of(NODES), generated_curves=(rest,))
        self.assertEqual(plain, writer.write_timeline(donor, stream_motion(plain_document, transforms_of(NODES)),
                                                      "/Target/Rig")[0])  # no storedTakes: the previous bundle
        self.assertNotIn("storedTakeTracks", plain_receipt)
        takes = receipt["storedTakeTracks"]
        self.assertEqual(takes["rule"], RULE)
        written, = original(timeline).assets
        before, = original(donor).assets
        stock = written.objects[writer.TRACK].read_typetree(check_read=True)
        self.assertEqual([row["m_PathID"] for row in stock["m_Children"]], [row["pathId"] for row in takes["tracks"]])
        item, = stock["m_Clips"]
        clip = written.objects[written.objects[item["m_Asset"]["m_PathID"]].read_typetree(
            check_read=True)["m_Clip"]["m_PathID"]].read_typetree(check_read=True)
        self.assertEqual(clip["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]["data"], main[3])
        self.assertEqual(clip["m_ClipBindingConstant"]["genericBindings"], main[1])
        bindings = [obj.read_typetree(check_read=True)["bindingInfos"] for obj in (
            written.objects[writer.BINDINGS], before.objects[writer.BINDINGS])]
        self.assertEqual(len(bindings[0]), len(bindings[1]))  # no binding row for the child tracks
        self.assertEqual(len(written.objects), len(before.objects) + takes["objects"])
        from stage_stored_takes import timeline_plan

        for group, row in zip(document["storedTakes"]["groups"], takes["tracks"]):
            child = written.objects[row["pathId"]].read_typetree(check_read=True)
            self.assertEqual((child["m_Name"], child["m_Parent"]["m_PathID"], child["m_Children"]),
                             (group["name"], writer.TRACK, []))
            plan = timeline_plan(group, 8.)
            self.assertEqual([(item["m_Start"], item["m_Duration"], item["m_ClipIn"], item["m_TimeScale"],
                               item["m_PreExtrapolationMode"], item["m_PostExtrapolationMode"],
                               item["m_PreExtrapolationTime"], item["m_PostExtrapolationTime"],
                               item["m_ParentTrack"]["m_PathID"]) for item in child["m_Clips"]],
                             [(row_["start"], row_["duration"], row_["clipIn"], row_["timeScale"], 1, 1,
                               row_["preExtrapolationTime"], row_["postExtrapolationTime"], row["pathId"])
                              for row_ in plan])
            names = [written.objects[written.objects[item["m_Asset"]["m_PathID"]].read_typetree(
                check_read=True)["m_Clip"]["m_PathID"]].read_typetree(check_read=True)["m_Name"]
                for item in child["m_Clips"]]
            self.assertEqual(names, [f"{group['name']}/rest" if row_["clip"] is None
                                     else f"{group['name']}/{group['takes'][row_['clip']]}" for row_ in plan])
        bundle, = [obj for obj in written.objects.values() if obj.type.name == "AssetBundle"]
        tree = bundle.read_typetree(check_read=True)
        self.assertEqual(tree["m_Container"][0][1]["preloadSize"], len(tree["m_PreloadTable"]))
        self.assertEqual(takes["K4"]["totalStreamBytes"],
                         len(main[3]) * 4 + sum(sum(row["streamBytes"]) for row in takes["tracks"]))


class StoredTakeBudgetTest(unittest.TestCase):
    def test_registration_uses_the_stored_take_budgets(self):
        import mv_studio_native_assets as native
        from stage_scene_motion import MAX_BYTES, MAX_KEYS

        self.assertEqual((native._TAKE_MAX_KEYS, native._TAKE_MAX_STREAM_BYTES), (MAX_KEYS, 2 * MAX_BYTES))


def _edit(raw, change):
    """``change(asset)`` on a plaintext Timeline bundle; the bundle saved as stage_timeline_takes saves it."""
    import UnityPy

    env = UnityPy.load(raw)
    asset, = env.assets
    change(asset)
    return env.file.save(packer="lz4")


def _tree(asset, path):
    return asset.objects[path].read_typetree(check_read=True)


def _save(asset, path, tree):
    asset.objects[path].save_typetree(tree)


def _ptr(path):
    return {"m_FileID": 0, "m_PathID": path}


def _clone(asset, template, tree):
    """A new object of ``template``'s type with ``tree`` (not preloaded yet)."""
    from UnityPy.files.ObjectReader import ObjectReader

    source = asset.objects[template]
    path = max(asset.objects) + 1
    obj = ObjectReader(assets_file=asset, reader=source.reader, path_id=path, type_id=source.type_id,
                       serialized_type=source.serialized_type, class_id=source.class_id, type=source.type,
                       byte_start=source.byte_start, byte_size=source.byte_size, is_destroyed=source.is_destroyed,
                       is_stripped=source.is_stripped)
    obj.save_typetree(tree)
    asset.objects[path] = obj
    return path


def _preload(asset, pointers):
    """Append preload entries as stage_timeline_takes does (once per edit: a saved tree does not read back)."""
    bundle, = [obj for obj in asset.objects.values() if obj.type.name == "AssetBundle"]
    tree = bundle.read_typetree(check_read=True)
    tree["m_PreloadTable"].extend(pointers)
    tree["m_Container"][0][1]["preloadSize"] = len(tree["m_PreloadTable"])
    bundle.save_typetree(tree)


@unittest.skipUnless(_DONOR, "Set ELICHIKA_TEST_TIMELINE_DONOR to the stock Android so2035 expert bindings Timeline "
                             "(CAB-2b0f3449..., sha256 b2ccaeed...).")
class StoredTakeRegistrationTest(unittest.TestCase):
    """Registration (mv_studio_native_assets._validate_timeline) accepts the override tracks of stored takes exactly
    as install() writes them, against the stock template, and refuses every near miss."""

    @classmethod
    def setUpClass(cls):
        import stage_timeline_transforms as writer

        cls.donor = Path(_DONOR).read_bytes()
        _, cls.timeline, receipt = install_on_donor(stored_document())
        cls.receipt = receipt["storedTakeTracks"]
        cls.tracks = [row["pathId"] for row in cls.receipt["tracks"]]
        cls.slot = writer.TRACK

    def validate(self, raw):
        import time
        import mv_studio_native_assets as native

        native._validate_timeline(raw, self.donor, 13, time.monotonic() + 300)

    def refused(self, change, message="The independent camera objects do not match the selected stage template."):
        raw = _edit(self.timeline, change)
        with self.assertRaises(ValueError) as caught:
            self.validate(raw)
        self.assertEqual(str(caught.exception), message)

    def playables(self, asset, track):
        return [row["m_Asset"]["m_PathID"] for row in _tree(asset, track)["m_Clips"]]

    def test_accepts_the_stored_take_tracks_and_still_the_plain_install(self):
        import UnityPy

        self.assertEqual(len(self.tracks), 2)
        self.validate(self.timeline)
        self.validate(install_on_donor({"duration": 8., "curves": stored_document()["curves"]})[1])
        written, = UnityPy.load(self.timeline).assets
        self.assertEqual(len(written.objects) - len(UnityPy.load(self.donor).assets[0].objects),
                         self.receipt["objects"])

    def test_refuses_a_take_track_under_another_track(self):
        def member_track(asset):
            target, = [path for path, obj in asset.objects.items() if obj.type.name == "MonoBehaviour"
                       and _tree(asset, path).get("m_Name") == "Member1" and "m_Clips" in _tree(asset, path)
                       and _tree(asset, _tree(asset, path)["m_Parent"]["m_PathID"])["m_Name"] == "MemberMotion"]
            slot, member = _tree(asset, self.slot), _tree(asset, target)
            member["m_Children"], slot["m_Children"] = slot["m_Children"], []
            _save(asset, self.slot, slot)
            _save(asset, target, member)
            for track in self.tracks:
                _save(asset, track, {**_tree(asset, track), "m_Parent": _ptr(target)})

        def wrong_parent_field(asset):
            _save(asset, self.tracks[1], {**_tree(asset, self.tracks[1]), "m_Parent": _ptr(self.tracks[0])})

        def nested(asset):  # the second take track below the first one
            slot, first = _tree(asset, self.slot), _tree(asset, self.tracks[0])
            first["m_Children"] = slot["m_Children"][1:]
            slot["m_Children"] = slot["m_Children"][:1]
            _save(asset, self.slot, slot)
            _save(asset, self.tracks[0], first)
            _save(asset, self.tracks[1], {**_tree(asset, self.tracks[1]), "m_Parent": _ptr(self.tracks[0])})

        for change in (member_track, wrong_parent_field, nested):
            with self.subTest(change.__name__):
                self.refused(change)

    def test_refuses_a_stock_track_parented_to_a_new_object(self):
        """Track paths run through stock tracks only: a stock track moved below a take track or a take playable is
        refused when its path is walked (before, only the final reference check refused it)."""
        def member(asset):
            return next(path for path, obj in asset.objects.items() if obj.type.name == "MonoBehaviour"
                        and _tree(asset, path).get("m_Name") == "Member1" and "m_Clips" in _tree(asset, path))

        def below_a_take_track(asset):
            target = member(asset)
            _save(asset, target, {**_tree(asset, target), "m_Parent": _ptr(self.tracks[0])})

        def below_a_take_playable(asset):
            target = member(asset)
            _save(asset, target, {**_tree(asset, target), "m_Parent": _ptr(self.playables(asset, self.tracks[0])[0])})

        for change in (below_a_take_track, below_a_take_playable):
            with self.subTest(change.__name__):
                self.refused(change)

    def test_refuses_chained_track_objects_within_the_deadline(self):
        """As many new track-shaped objects as the object limit allows, with long names, chained by m_Parent below a
        take track and all preloaded: _stage_takes walks no new object, so the camera copy rule refuses them at once
        (walking every chain took 38 s, past this 20 s deadline, which was checked only after the walk)."""
        import time
        import mv_studio_native_assets as native

        made = []

        def chain(asset):
            template, parent = _tree(asset, self.tracks[0]), self.tracks[0]
            count = 2 * 4096 - self.receipt["objects"]
            for _ in range(count - count % 2):  # an even count: the camera copy rule itself has to refuse them
                parent = _clone(asset, self.tracks[0], {**template, "m_Name": "x" * 2000, "m_Parent": _ptr(parent),
                                                        "m_Children": [], "m_Clips": []})
                made.append(parent)
            _preload(asset, [_ptr(path) for path in made])

        raw = _edit(self.timeline, chain)
        start = time.monotonic()
        with patch.object(native, "_camera_copies", wraps=native._camera_copies) as cameras, \
                self.assertRaises(ValueError) as caught:
            native._validate_timeline(raw, self.donor, 13, start + 20)
        self.assertLess(time.monotonic() - start, 20)
        self.assertEqual(str(caught.exception), "The independent camera objects do not match the selected stage "
                                                "template.")
        (_, _, additions), _ = cameras.call_args
        self.assertEqual(additions, set(made))  # the stored takes themselves passed

    def test_refuses_a_take_track_without_the_prefix_or_with_a_binding_row(self):
        import stage_timeline_transforms as writer

        def rename(asset):
            _save(asset, self.tracks[0], {**_tree(asset, self.tracks[0]), "m_Name": "Take/swing#0"})

        def bound(asset):
            tree = _tree(asset, writer.BINDINGS)
            name = _tree(asset, self.tracks[0])["m_Name"]
            tree["bindingInfos"].append({**tree["bindingInfos"][-1],
                                         "playableAssetPath": f"{writer.TRACK_PATH}/{name}"})
            _save(asset, writer.BINDINGS, tree)

        def muted(asset):
            _save(asset, self.tracks[0], {**_tree(asset, self.tracks[0]), "m_Muted": 1})

        for change in (rename, bound, muted):
            with self.subTest(change.__name__):
                self.refused(change)

    def test_refuses_shared_clips_and_playables(self):
        def shared_across_tracks(asset):
            counts = {}
            for playable in self.playables(asset, self.tracks[1]):
                counts.setdefault(_tree(asset, playable)["m_Clip"]["m_PathID"], []).append(playable)
            playable = next(rows for rows in counts.values() if len(rows) > 1)[0]  # its clip stays in use
            other = _tree(asset, self.playables(asset, self.tracks[0])[0])["m_Clip"]
            _save(asset, playable, {**_tree(asset, playable), "m_Clip": other})

        def shared_with_a_stock_object(asset):
            clip = _tree(asset, self.playables(asset, self.tracks[0])[0])["m_Clip"]
            _save(asset, self.slot, {**_tree(asset, self.slot), "m_AnimClip": clip})

        def playable_twice(asset):
            tree = _tree(asset, self.tracks[0])
            tree["m_Clips"][1]["m_Asset"] = tree["m_Clips"][0]["m_Asset"]
            _save(asset, self.tracks[0], tree)

        def stock_playable(asset):
            tree = _tree(asset, self.tracks[0])
            tree["m_Clips"][0]["m_Asset"] = _tree(asset, self.slot)["m_Clips"][0]["m_Asset"]
            _save(asset, self.tracks[0], tree)

        self.refused(shared_across_tracks)
        self.refused(shared_with_a_stock_object, "The timeline introduces a reference outside the selected stage "
                                                 "template.")
        self.refused(playable_twice)
        self.refused(stock_playable)

    def test_refuses_unrelated_objects_and_stray_preload_entries(self):
        def extra_clip(asset):
            clip = _tree(asset, self.playables(asset, self.tracks[0])[0])["m_Clip"]["m_PathID"]
            _preload(asset, [_ptr(_clone(asset, clip, {**_tree(asset, clip), "m_Name": "extra"}))])

        def extra_pair(asset):
            playable = self.playables(asset, self.tracks[0])[0]
            clip = _clone(asset, _tree(asset, playable)["m_Clip"]["m_PathID"],
                          _tree(asset, _tree(asset, playable)["m_Clip"]["m_PathID"]))
            copy = _clone(asset, playable, {**_tree(asset, playable), "m_Clip": _ptr(clip)})
            _preload(asset, [_ptr(clip), _ptr(copy)])

        def extra_child(asset):
            track = _clone(asset, self.tracks[0], {**_tree(asset, self.tracks[0]), "m_Clips": []})
            _save(asset, self.tracks[0], {**_tree(asset, self.tracks[0]), "m_Children": [_ptr(track)]})
            _preload(asset, [_ptr(track)])

        def stray_entry(asset):
            _preload(asset, [_ptr(self.slot)])

        def duplicate_entry(asset):
            _preload(asset, [_ptr(self.tracks[0])])

        def missing_entry(asset):
            bundle, = [obj for obj in asset.objects.values() if obj.type.name == "AssetBundle"]
            tree = bundle.read_typetree(check_read=True)
            tree["m_PreloadTable"].pop()
            tree["m_Container"][0][1]["preloadSize"] -= 1
            bundle.save_typetree(tree)

        for change in (extra_clip, extra_child, stray_entry, duplicate_entry, missing_entry):
            with self.subTest(change.__name__):
                self.refused(change)
        # an unreferenced playable and clip pair is left to the camera copy rule, which refuses it as before
        self.refused(extra_pair, "These camera bindings need their original native key data.")

    def test_refuses_timeline_clips_outside_the_writer_form(self):
        def edit_row(**values):
            def change(asset):
                tree = _tree(asset, self.tracks[0])
                tree["m_Clips"][-1].update(values)
                _save(asset, self.tracks[0], tree)
            return change

        for name, values in (("past the song end", {"m_Start": 9.}), ("loop", {"m_PostExtrapolationMode": 2}),
                             ("blend", {"m_BlendInDuration": .5}), ("negative clip-in", {"m_ClipIn": -1.}),
                             ("zero time scale", {"m_TimeScale": 0.}), ("NaN start", {"m_Start": float("nan")}),
                             ("other parent", {"m_ParentTrack": _ptr(self.tracks[1])})):
            with self.subTest(name):
                self.refused(edit_row(**values))

    def test_refuses_take_clips_outside_the_writer_form(self):
        def edit_clip(change):
            def apply(asset):
                path = _tree(asset, self.playables(asset, self.tracks[0])[-1])["m_Clip"]["m_PathID"]
                tree = _tree(asset, path)
                change(tree)
                _save(asset, path, tree)
            return apply

        def binding(**values):
            return lambda tree: tree["m_ClipBindingConstant"]["genericBindings"][0].update(values)

        def events(tree):
            tree["m_Events"] = [{"time": 0., "functionName": "Quit", "data": "", "objectReferenceParameter": _ptr(0),
                                 "floatParameter": 0., "intParameter": 0, "messageOptions": 0}]

        def looping(tree):
            tree["m_MuscleClip"]["m_LoopTime"] = True

        def bad_stream(tree):
            tree["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]["data"].pop()

        def curve_count(tree):
            tree["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]["curveCount"] -= 1
            tree["m_MuscleClip"]["m_ValueArrayDelta"].pop()

        def curve_out_of_range(tree):  # the first record of the first frame (time, count, curve, 4 coefficients)
            streamed = tree["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]
            streamed["data"][2] = streamed["curveCount"]

        for change in (binding(typeID=23), binding(path=12345), binding(attribute=4), events, looping, bad_stream,
                       curve_count, curve_out_of_range):
            with self.subTest(getattr(change, "__name__", "binding")):
                self.refused(edit_clip(change))

    def test_budgets_k2_and_k4(self):
        import UnityPy
        import mv_studio_native_assets as native

        written, = UnityPy.load(self.timeline).assets
        clips = {_tree(written, playable)["m_Clip"]["m_PathID"] for track in self.tracks
                 for playable in self.playables(written, track)}
        streams = [_tree(written, clip)["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"] for clip in clips]
        keys = max(native._stream_records(stream) - 3 * stream["curveCount"] for stream in streams)
        total = self.receipt["K4"]["totalStreamBytes"]
        self.assertEqual(total, self.receipt["K4"]["mainStreamBytes"] + sum(4 * len(row["data"]) for row in streams))
        with patch.object(native, "_TAKE_MAX_KEYS", keys), patch.object(native, "_TAKE_MAX_STREAM_BYTES", total):
            self.validate(self.timeline)
        for name, value in (("_TAKE_MAX_KEYS", keys - 1), ("_TAKE_MAX_STREAM_BYTES", total - 1)):
            with self.subTest(name), patch.object(native, name, value), \
                    self.assertRaisesRegex(ValueError, r"\AThe native timeline exceeds the supported file size\.\Z"):
                self.validate(self.timeline)


_GROUP_RUN = os.environ.get("SIFAC_TEST_GROUP_0220_RUN")


@unittest.skipUnless(_GROUP_RUN and Path(_GROUP_RUN, "p7-timeline.unity3d").is_file(),
                     "Set SIFAC_TEST_GROUP_0220_RUN to a port_song WORK of song 0220 that has finished P7 "
                     "(cache/timeline.unity3d, p7-timeline.unity3d).")
class StoredTakeGroupRegistrationTest(unittest.TestCase):
    def test_camera_copies_and_stored_takes_on_the_0220_group_timeline(self):
        """The group P7 Timeline (independent camera copies) with stored take tracks under its own stage slot is
        accepted against its stock template; the take objects come on top of the camera copies."""
        import time
        from unittest import mock
        import UnityPy
        import mv_studio_native_assets as native
        from sifac_port_group_timeline import stage_clip_slot
        import stage_timeline_takes as takes
        import stage_timeline_transforms as writer

        stock, group = (Path(_GROUP_RUN, name).read_bytes() for name in ("cache/timeline.unity3d",
                                                                          "p7-timeline.unity3d"))
        slot = stage_clip_slot(group)
        with mock.patch.multiple(writer, TIMELINE_CAB=slot["cab"], TRACK=slot["track"], BINDINGS=slot["bindings"],
                                 TRACK_PATH=slot["trackPath"]), \
                mock.patch.multiple(takes, TIMELINE_CAB=slot["cab"], TRACK=slot["track"]):
            _, timeline, receipt = install_on_donor(stored_document(), group)
        cameras = len(UnityPy.load(group).assets[0].objects) - len(UnityPy.load(stock).assets[0].objects)
        self.assertGreater(cameras, 0)
        self.assertEqual(len(UnityPy.load(timeline).assets[0].objects) - len(UnityPy.load(stock).assets[0].objects),
                         cameras + receipt["storedTakeTracks"]["objects"])
        native._validate_timeline(group, stock, 13, time.monotonic() + 300)
        native._validate_timeline(timeline, stock, 13, time.monotonic() + 300)


if __name__ == "__main__":
    unittest.main()
