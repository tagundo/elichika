import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from zlib import crc32

from stage_laser_emitters import MAX_EMITTERS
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

    def test_laser_emitter_groups_and_the_stored_rest_group_fit(self):
        """install() streams the document curves, one group per source laser emitter (up to
        stage_laser_emitters.MAX_EMITTERS, the u16 count; st013 schedules 14) and, with stored takes, one more group
        of rest curves."""
        tree = {f"E{index}/Row": transforms()["Floor"] for index in range(16)}
        tree.update(transforms())
        doc = motion([[0, 3, 0, 0, True]])
        generated = [motion([[0, index, 0, 0, True]], f"E{index}/Row")["curves"] for index in range(16)]
        _, bindings, _, _ = stream_motion(doc, tree, generated_curves=generated[:9])
        self.assertEqual(len(bindings), 10)
        _, bindings, _, _ = stream_motion(doc, tree, generated_curves=generated)
        self.assertEqual(len(bindings), 17)
        padded = generated + [[]] * (MAX_EMITTERS + 1 - len(generated))
        _, bindings, _, _ = stream_motion(doc, tree, generated_curves=padded)
        self.assertEqual(len(bindings), 17)
        with self.assertRaisesRegex(ValueError, "Choose the typed source and generated transform curves"):
            stream_motion(doc, tree, generated_curves=padded + [[]])


def stored_document():
    """A synthetic stage with two stored groups (a repeat take with a 34 ms window, a clip_end one-shot that
    restores rest) and one main curve that is not stored."""
    from stage_scene_takes import compile_takes
    from test_stage_scene_takes import NODES, RAY, SWING, clip_end, event, stage_of

    lanes = [{"id": "swing", "events": [event("swing", .5, 2.2, order=1, mode=1),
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


@unittest.skipUnless(_DONOR, "Set ELICHIKA_TEST_TIMELINE_DONOR to the stock Android so2035 expert bindings Timeline "
                             "(CAB-2b0f3449..., sha256 b2ccaeed...).")
class StoredTakeTimelineTest(unittest.TestCase):
    """install() with storedTakes: override tracks under the stock track, round-tripped from the written bundle."""

    def install(self, document):
        """Run install() on the real Timeline donor with the stage side (bundle, rig, Animator) stood in."""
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
            return writer.install(b"UnityFS\0stage", Path(_DONOR).read_bytes(), b"animator", document)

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


if __name__ == "__main__":
    unittest.main()
