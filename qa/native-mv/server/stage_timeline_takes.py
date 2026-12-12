"""Install stored SIFAC stage takes (motion ``storedTakes``) as Unity Timeline override tracks.

``stage_stored_takes`` keeps every time-varying take once, on its own clock, with a lane table. The standalone
(client) route plays that table with the Timeline that already drives the stage rig: under the stock stage track
(``stage_timeline_transforms.TRACK``, bound to the rig Animator by the KLab binder) each stored group gets one child
AnimationTrack (an override layer of the same Animator output; no new Animator and no new binding row). The child
track holds:

- one non-looping AnimationClip per referenced take (``take_clip_curves``: every stored key once, on take seconds
  [0, L]) and, when needed, one rest clip (the group's rest pose, one key per axis);
- one TimelineClip per ``_windows`` window: m_Start = window start, m_ClipIn = the window's take time, m_TimeScale =
  rate (1.0), and explicit rest clips before the first segment and after a segment that restores rest
  (``stage_stored_takes.timeline_plan``); every clip holds with Hold pre/post extrapolation, with the
  ``CalculateExtrapolationTimes`` times serialized;
- one AnimationPlayableAsset per TimelineClip, pointing at the shared take or rest clip.

The main clip binds every stored property to its rest value (``rest_curves``): if a player ignored the child tracks
the stored joints would show rest, never another pose. New objects get fresh path ids after the largest one and are
appended to the bundle's preload table (the container's preload range grows with it). The rest of the Timeline is
what ``write_timeline`` wrote. Unproven Unity behaviour (override layer scope, binder, clip time, Hold across long
gaps, load) is the G6 device check.
"""

from copy import deepcopy

import UnityPy
from UnityPy.files.ObjectReader import ObjectReader

from stage_scene_fixture import require
from stage_scene_motion import MAX_BYTES
from stage_stored_takes import AXES, FIELDS, SCHEMA, rest_curves, take_clip_curves, timeline_plan
from stage_timeline_transforms import RATE, TIMELINE_CAB, TRACK, f32, muscle_size, pptr, stream_motion


RULE = ("storedTakes -> one override AnimationTrack per stored group under the stock stage track (no binding row, "
        "no Animator); one non-looping AnimationClip per used take and a rest clip only when referenced; "
        "one TimelineClip per lane window (m_Start = window start, m_ClipIn = take time, m_TimeScale = rate) and "
        "explicit rest clips, all Hold pre/post extrapolation with CalculateExtrapolationTimes times; the main clip "
        "binds every stored property to its rest value")
PLAYABLE_NAME = "AnimationPlayableAsset(Clone)"


def stored_properties(document):
    return {(target["path"], target["property"]) for group in document["storedTakes"]["groups"]
            for target in group["targets"]}


def prepare_take_tracks(document, transforms, curve_groups):
    """Check a motion document's ``storedTakes`` against the stage rig and plan its child tracks.

    ``curve_groups`` are every transform curve group the main clip streams (document curves, generated curves):
    a stored property may not appear there, not even on another axis (stored takes D8). Returns (the rest curve group
    for the main clip, the track plans with their ``stream_motion`` streams)."""
    stored = document["storedTakes"]
    duration = document["duration"]
    require(isinstance(stored, dict) and stored.get("schema") == SCHEMA and stored.get("duration") == duration
            and isinstance(stored.get("groups"), list) and stored["groups"], "Invalid stored stage takes.")
    main = {(curve["path"], curve["property"].split(".")[0]) for group in curve_groups for curve in group}
    seen = set()
    for group in stored["groups"]:
        for target in group["targets"]:
            path, prop, rest = target["path"], target["property"], target["rest"]
            require(path in transforms, "A stored take path does not exist in the additive stage.")
            require((path, prop) not in seen and (path, prop) not in main,
                    f"Stored take property {path} {prop} is bound twice; a Timeline binding covers the whole property "
                    "(stored takes D8).")
            seen.add((path, prop))
            field = transforms[path][FIELDS[prop]]
            require(all(f32(field[axis]) == f32(rest[index]) for index, axis in enumerate(AXES[prop])),
                    f"The stored take rest pose of {path} {prop} differs from the stage rig.")
    tracks = []
    for group in stored["groups"]:
        clips = []
        for index, clip in enumerate(group["clips"]):
            curves = take_clip_curves(group, index)
            last = max(key[0] for curve in curves for key in curve["keys"])
            clips.append({"name": f"{group['name']}/{clip['take']}",
                          "motion": stream_motion({"duration": max(clip["length"], last), "curves": curves},
                                                  transforms)})
        rest = {"name": f"{group['name']}/rest",
                "motion": stream_motion({"duration": duration, "curves": rest_curves([group], transforms)},
                                        transforms)}
        tracks.append({"name": group["name"], "rows": timeline_plan(group, duration), "clips": clips, "rest": rest,
                       "takes": [clip["take"] for clip in group["clips"]]})
    return rest_curves(stored["groups"], transforms), tracks


def stream_bytes(motion):
    return len(motion[3]) * 4


def clone_object(file, template, path_id, tree):
    """Add a new object to ``file`` at ``path_id``: ``template``'s serialized type holding ``tree``."""
    obj = ObjectReader(assets_file=file, reader=template.reader, path_id=path_id, type_id=template.type_id,
                       serialized_type=template.serialized_type, class_id=template.class_id, type=template.type,
                       byte_start=template.byte_start, byte_size=template.byte_size,
                       is_destroyed=template.is_destroyed, is_stripped=template.is_stripped)
    obj.save_typetree(tree)
    file.objects[path_id] = obj
    return obj


def whole_preload(bundle_tree):
    """The one container entry of a Timeline bundle, checked to preload the whole bundle."""
    (_, entry), = bundle_tree["m_Container"]
    require(entry["preloadIndex"] == 0 and entry["preloadSize"] == len(bundle_tree["m_PreloadTable"]),
            "The Timeline container does not preload the whole bundle.")
    return entry


def append_preloads(bundle_tree, path_ids):
    """Append one local preload entry per new object and grow the container's whole-bundle range with them."""
    entry = whole_preload(bundle_tree)
    preload = bundle_tree["m_PreloadTable"]
    preload.extend(pptr(path_id) for path_id in path_ids)
    entry["preloadSize"] = len(preload)


def _fill_clip(clip, tree, padding, name, motion):
    """``write_timeline``'s clip fill for a cloned AnimationClip tree."""
    duration, bindings, endpoints, words = motion
    muscle = tree["m_MuscleClip"]
    muscle["m_Clip"]["data"].update(m_StreamedClip={"curveCount": len(endpoints), "data": words},
                                     m_DenseClip={"m_FrameCount": 1, "m_CurveCount": 0, "m_SampleRate": RATE,
                                                  "m_BeginTime": 0., "m_SampleArray": []},
                                     m_ConstantClip={"data": []})
    muscle.update(m_StartTime=0., m_StopTime=duration, m_ValueArrayDelta=endpoints, m_ValueArrayReferencePose=[],
                  m_LoopTime=False, m_LoopBlend=False)
    tree["m_ClipBindingConstant"].update(genericBindings=bindings, pptrCurveMapping=[])
    tree.update(m_Name=name, m_SampleRate=RATE, m_MuscleClipSize=muscle_size(clip, muscle) + padding)
    return tree


def _used_clips(plan):
    """Keep original take indices and emit a rest clip only for an explicit rest window."""
    used = {window["clip"] for window in plan["rows"]}
    clips = {i: clip for i, clip in enumerate(plan["clips"]) if i in used}
    if None in used:
        clips[None] = plan["rest"]
    return clips


def add_take_tracks(raw, tracks, main_motion):
    """Add the planned child tracks to a ``write_timeline`` output and verify the written bundle. Returns (bundle,
    receipt)."""
    total = stream_bytes(main_motion) + sum(stream_bytes(clip["motion"]) for track in tracks
                                            for clip in _used_clips(track).values())
    require(total <= MAX_BYTES * 2, f"The main and stored take streams need {total} bytes, over the packed clip "
                                    f"limit {MAX_BYTES * 2} (K4).")
    env = UnityPy.load(raw)
    file, = env.assets
    require(file.name.casefold() == TIMELINE_CAB.casefold() and int(file.target_platform) == 13,
            "Choose the verified Android stage animation Timeline donor.")
    track = file.objects[TRACK]
    track_tree = track.read_typetree(check_read=True)
    require(track_tree["m_Children"] == [] and len(track_tree["m_Clips"]) == 1,
            "The stock stage track already has child tracks.")
    item = track_tree["m_Clips"][0]
    playable = file.objects[item["m_Asset"]["m_PathID"]]
    playable_tree = playable.read_typetree(check_read=True)
    clip = file.objects[playable_tree["m_Clip"]["m_PathID"]]
    clip_tree = clip.read_typetree(check_read=True)
    require(clip_tree["m_Name"] == "ElichikaStageTransforms", "Add stored takes to a write_timeline output.")
    padding = clip_tree["m_MuscleClipSize"] - muscle_size(clip, clip_tree["m_MuscleClip"])
    bundles = [obj for obj in file.objects.values() if obj.type.name == "AssetBundle"]
    require(len(bundles) == 1, "The Timeline bundle needs one AssetBundle object.")
    bundle = bundles[0]
    bundle_tree = bundle.read_typetree(check_read=True)
    whole_preload(bundle_tree)
    next_id = max(file.objects) + 1
    require(next_id + 4096 < 1 << 63, "The Timeline bundle has no free path ids.")
    created = []

    def allocate():
        nonlocal next_id
        next_id += 1
        return next_id - 1

    def clone(template, path_id, tree):
        clone_object(file, template, path_id, tree)
        created.append(path_id)

    expected = []
    for plan in tracks:
        track_id = allocate()
        clip_ids = {}
        for index, row in _used_clips(plan).items():
            clip_id = allocate()
            clone(clip, clip_id, _fill_clip(clip, deepcopy(clip_tree), padding, row["name"], row["motion"]))
            clip_ids[index] = clip_id
        items = []
        for row in plan["rows"]:
            playable_id = allocate()
            target = clip_ids[row["clip"]]
            clone(playable, playable_id, {**deepcopy(playable_tree), "m_Clip": pptr(target), "m_Name": PLAYABLE_NAME})
            items.append({**deepcopy(item), "m_Start": row["start"], "m_ClipIn": row["clipIn"],
                          "m_Asset": pptr(playable_id), "m_Duration": row["duration"], "m_TimeScale": row["timeScale"],
                          "m_ParentTrack": pptr(track_id), "m_EaseInDuration": 0., "m_EaseOutDuration": 0.,
                          "m_BlendInDuration": -1., "m_BlendOutDuration": -1.,
                          "m_PreExtrapolationMode": row["preExtrapolationMode"],
                          "m_PostExtrapolationMode": row["postExtrapolationMode"],
                          "m_PreExtrapolationTime": row["preExtrapolationTime"],
                          "m_PostExtrapolationTime": row["postExtrapolationTime"],
                          "m_DisplayName": "rest" if row["clip"] is None else plan["takes"][row["clip"]]})
        clone(track, track_id, {**deepcopy(track_tree), "m_Name": plan["name"], "m_Parent": pptr(TRACK),
                                "m_Children": [], "m_Clips": items, "m_Muted": 0, "m_Locked": 0,
                                "m_AnimClip": pptr()})
        track_tree["m_Children"].append(pptr(track_id))
        expected.append((track_id, items, clip_ids, plan))
    track.save_typetree(track_tree)
    append_preloads(bundle_tree, created)
    bundle.save_typetree(bundle_tree)
    result = env.file.save(packer="lz4")
    written, = UnityPy.load(result).assets
    stock = written.objects[TRACK].read_typetree(check_read=True)
    require(stock["m_Children"] == [pptr(row[0]) for row in expected] and stock["m_Clips"] == track_tree["m_Clips"],
            "The stored take tracks did not attach to the stock stage track.")
    rebundle = written.objects[bundle.path_id].read_typetree(check_read=True)
    require(rebundle["m_PreloadTable"][-len(created):] == [pptr(path_id) for path_id in created]
            and rebundle["m_Container"][0][1]["preloadSize"] == len(rebundle["m_PreloadTable"]),
            "The stored take objects are not preloaded.")
    for track_id, items, clip_ids, plan in expected:
        child = written.objects[track_id].read_typetree(check_read=True)
        require(child["m_Parent"] == pptr(TRACK) and child["m_Clips"] == items and child["m_Children"] == [],
                "A stored take track did not round-trip.")
        for row, window in zip(child["m_Clips"], plan["rows"]):
            asset = written.objects[row["m_Asset"]["m_PathID"]].read_typetree(check_read=True)
            require(asset["m_Clip"] == pptr(clip_ids[window["clip"]]), "A stored take playable lost its clip.")
        for index, row in _used_clips(plan).items():
            clip_id = clip_ids[index]
            rec = written.objects[clip_id].read_typetree(check_read=True)
            require(rec["m_Name"] == row["name"]
                    and rec["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]["data"] == row["motion"][3]
                    and rec["m_ClipBindingConstant"]["genericBindings"] == row["motion"][1]
                    and rec["m_MuscleClip"]["m_StopTime"] == f32(row["motion"][0])
                    and rec["m_MuscleClip"]["m_LoopTime"] is False, "A stored take clip did not round-trip.")
    receipt = {"rule": RULE, "tracks": [{"name": plan["name"], "pathId": track_id, "timelineClips": len(items),
                                         "clips": len(clip_ids), "streamBytes": [stream_bytes(row["motion"]) for row in
                                                                                 _used_clips(plan).values()]}
                                        for track_id, items, clip_ids, plan in expected],
               "objects": len(created), "K4": {"mainStreamBytes": stream_bytes(main_motion), "totalStreamBytes": total,
                                               "maxBytes": MAX_BYTES * 2}}
    return result, receipt
