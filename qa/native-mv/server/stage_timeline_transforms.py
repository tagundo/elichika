"""Bind authored stage transforms through a stock standalone Unity Timeline track."""

import argparse
from collections import Counter, defaultdict
from heapq import merge
from itertools import groupby
import json
from operator import itemgetter
from pathlib import Path
from struct import iter_unpack, pack, unpack
from zlib import crc32

import UnityPy
from UnityPy.files.ObjectReader import ObjectReader
from UnityPy.helpers.TypeTreeHelper import write_typetree
from UnityPy.streams import EndianBinaryWriter

from stage_cracker_clock import registered_cracker_clock_receipt
from stage_scene_fixture import parsed_scene_identity, require
from stage_scene_hierarchy import RIG_ROOT
from stage_scene_motion import MAX_BYTES, PROPERTIES, _encode_curves, _number


TIMELINE_CAB = "CAB-2b0f3449d98ea2679bdee5e841dc2315"
TRACK = 8837974936061373945
BINDINGS = 9076657292248758659
TRACK_PATH = "/StageEffect/Expert/Control/fx_stg_so2035_02_root"
RATE = 60
SENTINEL = -3.4028234663852886e38
CHANNELS = (("localPosition", "m_LocalPosition", "xyz", 1),
            ("localRotation", "m_LocalRotation", "xyzw", 2),
            ("localScale", "m_LocalScale", "xyz", 3))


def pptr(path=0):
    return {"m_FileID": 0, "m_PathID": path}


def f32(number):
    return unpack("<f", pack("<f", number))[0]


def transform_tree(environment):
    rigs = [obj for obj in environment.objects
            if obj.type.name == "GameObject" and obj.read_typetree()["m_Name"] == RIG_ROOT]
    require(len(rigs) == 1, "The additive stage scene needs one authored rig root.")
    rig = rigs[0]
    file = rig.assets_file
    game = rig.read_typetree(check_read=True)
    components = [file.objects[ref["component"]["m_PathID"]] for ref in game["m_Component"]]
    require(not any(item.type.name == "Animator" for item in components), "The stage rig already has an Animator.")
    root, = [obj for obj in components if obj.type.name == "Transform"]
    parent = root.read_typetree(check_read=True)["m_Father"]
    require(parent["m_FileID"] == 0 and parent["m_PathID"] != 0, "The authored rig has no local scene root.")
    parent_tree = file.objects[parent["m_PathID"]].read_typetree(check_read=True)
    require(parent_tree["m_Father"] == pptr(), "The additive stage root is not top-level.")
    parent_game = file.objects[parent_tree["m_GameObject"]["m_PathID"]].read_typetree(check_read=True)
    stage_root = parent_game["m_Name"]
    require(stage_root and "/" not in stage_root, "The additive stage root has an invalid name.")
    paths = {}

    def visit(node, path):
        require(path not in paths, "The rig has an ambiguous motion target.")
        tree = node.read_typetree(check_read=True)
        paths[path] = tree
        for pointer in tree["m_Children"]:
            require(pointer["m_FileID"] == 0, "A rig joint has an external target.")
            child = file.objects[pointer["m_PathID"]]
            child_tree = child.read_typetree(check_read=True)
            child_game = file.objects[child_tree["m_GameObject"]["m_PathID"]].read_typetree(check_read=True)
            name = child_game["m_Name"]
            require(name and "/" not in name, "A stage rig joint has an invalid name.")
            visit(child, f"{path}/{name}" if path else name)

    visit(root, "")
    # LiveStagePrefabSpawner names the mounted stage Model. The runtime
    # binder compares that live name before resolving the rig below it.
    return rig, game, paths, f"/EntryPoint/Live/Stages/MainStage/Model/{RIG_ROOT}"


def add_animator(rig, game, raw_template):
    templates = [obj for obj in UnityPy.load(raw_template).objects if obj.type.name == "Animator"]
    require(len(templates) == 1, "Choose a native Unity Android Animator template.")
    template = templates[0]
    source, target = template.assets_file, rig.assets_file
    require(int(source.target_platform) == int(target.target_platform) == 13
            and source.unity_version[:6] == target.unity_version[:6], "The stage and Animator Unity ABIs differ.")
    tree = template.read_typetree(check_read=True)
    require(tree.get("m_HasTransformHierarchy") is True, "The donor Animator has an unsupported transform ABI.")
    tree.update(m_GameObject=pptr(rig.path_id), m_Enabled=1, m_Avatar=pptr(), m_Controller=pptr(),
                m_CullingMode=0, m_UpdateMode=0, m_ApplyRootMotion=False)
    path_id = max(target.objects) + 1
    target.types.append(template.serialized_type)
    obj = ObjectReader(assets_file=target, reader=template.reader, path_id=path_id, type_id=len(target.types) - 1,
                       serialized_type=template.serialized_type, class_id=template.class_id, type=template.type,
                       byte_start=template.byte_start, byte_size=template.byte_size,
                       is_destroyed=template.is_destroyed, is_stripped=template.is_stripped)
    obj.save_typetree(tree)
    target.objects[path_id] = obj
    game["m_Component"].append({"component": pptr(path_id)})
    rig.save_typetree(game)
    return path_id


def scalar_segments(keys):
    rounded = ((*map(f32, row[:4]), bool(len(row) == 5 and row[4])) for row in keys)
    time, value, _, outgoing, hold = next(rounded)
    for stop, other, incoming, next_outgoing, next_hold in rounded:
        if hold:
            yield time, (0, 0, 0, value)
        else:
            span = stop - time
            require(span > 0, "Two source key times share one Unity float timestamp.")
            delta = other - value
            yield time, ((-2 * delta + (outgoing + incoming) * span) / span**3,
                         (3 * delta - (2 * outgoing + incoming) * span) / span**2, outgoing, value)
        time, value, outgoing, hold = stop, other, next_outgoing, next_hold
    yield time, (0, 0, 0, value)


def stream_motion(document, transforms, material_channels=(), *, generated_curves=(), activation=None,
                  static_stage=False):
    """``static_stage`` (default off): a static stage (``stage_static``, D02) may have no curve at all; its clip then
    binds nothing and the stage keeps its rest pose."""
    duration = _number(document["duration"], .000001, 900)
    groups = (document["curves"], *generated_curves)
    # the document curves, one group per source laser emitter (stage_scene_motion caps them at 8) and, with stored
    # takes, the main clip's rest group of the stored properties (install)
    require(len(groups) <= 10 and all(isinstance(group, list) for group in groups)
            and (any(groups) or activation or material_channels or static_stage)
            and sum(map(len, groups)) <= len(transforms) * len(PROPERTIES),
            "Choose the typed source and generated transform curves.")
    by_path = defaultdict(dict)
    key_count = 0
    for group in groups:
        key_count += _encode_curves(bytearray(), group, "path", PROPERTIES, duration, 0)
        require(key_count * 20 <= MAX_BYTES * 2, "The native transform keys exceed the packed clip size limit.")
        for curve in group:
            path, prop = curve["path"], curve["property"]
            require(path in transforms, "A source transform path does not exist in the additive stage.")
            require(prop not in by_path[path], "Source and generated transforms cannot drive the same curve.")
            by_path[path][prop] = curve["keys"]
    bindings, endpoints, channels, hashes = [], [], [], set()

    def channel_frames(channel, keys, first, final):
        yield SENTINEL, (channel, 0, 0, 0, first)
        if f32(keys[0][0]) > 0:
            yield 0., (channel, 0, 0, 0, first)
        for stamp, coefficients in scalar_segments(keys):
            yield stamp, (channel, *coefficients)
        if f32(keys[-1][0]) < f32(duration):
            yield f32(duration), (channel, 0, 0, 0, final)

    def add_channel(keys):
        channel = len(endpoints)
        first, final = f32(keys[0][1]), f32(keys[-1][1])
        endpoints.append({"m_Start": first, "m_Stop": final})
        channels.append(channel_frames(channel, keys, first, final))

    for path, columns in sorted(by_path.items()):
        path_hash = crc32(path.encode("utf-8"))
        require(path_hash not in hashes, "Two stage joints share a Unity path hash.")
        hashes.add(path_hash)
        for kind, field, axes, attribute in CHANNELS:
            if not any(f"{kind}.{axis}" in columns for axis in axes):
                continue
            bindings.append({"path": path_hash, "attribute": attribute, "script": pptr(), "typeID": 4,
                             "customType": 0, "isPPtrCurve": 0})
            for axis in axes:
                keys = columns.get(f"{kind}.{axis}", [[0, transforms[path][field][axis], 0, 0, True]])
                add_channel(keys)
    for path, keys in sorted((activation or {}).items()):
        path_hash = crc32(path.encode("utf-8"))
        require(path in transforms and path_hash not in hashes and keys and keys[0][0] == 0
                and all(type(value) is int and value in (0, 1) and 0 <= stamp <= f32(duration)
                        and (index == 0 or stamp > keys[index - 1][0])
                        for index, (stamp, value) in enumerate(keys)), "Invalid held GameObject activation curve.")
        hashes.add(path_hash)
        bindings.append({"path": path_hash, "attribute": crc32(b"m_IsActive"), "script": pptr(), "typeID": 1,
                         "customType": 0, "isPPtrCurve": 0})
        add_channel([[stamp, value, 0, 0, True] for stamp, value in keys])
    for binding, keys in material_channels:
        bindings.append(binding)
        add_channel(keys)
    raw = bytearray()
    timestamp = itemgetter(0)
    for time, rows in groupby(merge(*channels, key=timestamp), key=timestamp):
        frame = list(rows)
        raw.extend(pack("<fI", time, len(frame)))
        for _, row in frame:
            raw.extend(pack("<Iffff", *row))
        require(len(raw) <= MAX_BYTES * 2, "The packed native transform clip exceeds its size limit.")
    raw.extend(pack("<fI", float("inf"), 0))
    require(len(raw) <= MAX_BYTES * 2, "The packed native transform clip exceeds its size limit.")
    data = [item[0] for item in iter_unpack("<I", raw)]
    return duration, bindings, endpoints, data


def muscle_size(clip, muscle):
    node = next(item for item in clip._get_typetree_node().m_Children if item.m_Name == "m_MuscleClip")
    writer = EndianBinaryWriter(endian=clip.reader.endian)
    write_typetree(muscle, node, writer, clip.assets_file)
    return len(writer.bytes)


def write_timeline(raw, motion, target_path):
    env = UnityPy.load(raw)
    file, = env.assets
    require(file.name.casefold() == TIMELINE_CAB.casefold() and int(file.target_platform) == 13,
            "Choose the verified Android stage animation Timeline donor.")
    track, binding = (file.objects[path] for path in (TRACK, BINDINGS))
    track_tree, binding_tree = (obj.read_typetree(check_read=True) for obj in (track, binding))
    slot, = [row for row in binding_tree["bindingInfos"] if row["playableAssetPath"] == TRACK_PATH]
    require(slot["bindReferenceType"] == 0 and slot["bindObjectTypeName"].startswith("UnityEngine.Animator, ")
            and slot["playableAssetTypeName"].startswith("UnityEngine.Timeline.AnimationTrack, "),
            "The stock track cannot bind a stage Animator by path.")
    slot["bindObjectPath"] = target_path
    item, = track_tree["m_Clips"]
    require(item["m_Asset"]["m_FileID"] == 0 and item["m_Start"] == item["m_ClipIn"] == 0
            and item["m_TimeScale"] == 1, "The stock stage clip has unexpected Timeline timing.")
    playable = file.objects[item["m_Asset"]["m_PathID"]]
    playable_tree = playable.read_typetree(check_read=True)
    clip = file.objects[playable_tree["m_Clip"]["m_PathID"]]
    require(playable_tree["m_Clip"]["m_FileID"] == 0 and clip.type.name == "AnimationClip",
            "The stock playable does not hold its local animation clip.")
    tree = clip.read_typetree(check_read=True)
    muscle = tree["m_MuscleClip"]
    padding = tree["m_MuscleClipSize"] - muscle_size(clip, muscle)
    require(padding >= 0 and set(muscle["m_IndexArray"]) == {-1}, "The stage clip uses an unexpected humanoid ABI.")
    duration, bindings, endpoints, words = motion
    item["m_Duration"] = duration
    track_tree.update(m_Muted=False, m_ApplyAvatarMask=0)
    playable_tree.update(m_RemoveStartOffset=0, m_ApplyFootIK=0, m_UseTrackMatchFields=0)
    muscle["m_Clip"]["data"].update(m_StreamedClip={"curveCount": len(endpoints), "data": words},
                                     m_DenseClip={"m_FrameCount": 1, "m_CurveCount": 0, "m_SampleRate": RATE,
                                                  "m_BeginTime": 0., "m_SampleArray": []},
                                     m_ConstantClip={"data": []})
    muscle.update(m_StartTime=0., m_StopTime=duration, m_ValueArrayDelta=endpoints, m_ValueArrayReferencePose=[],
                  m_LoopTime=False, m_LoopBlend=False)
    tree["m_ClipBindingConstant"].update(genericBindings=bindings, pptrCurveMapping=[])
    tree.update(m_Name="ElichikaStageTransforms", m_SampleRate=RATE, m_MuscleClipSize=muscle_size(clip, muscle) + padding)
    for key in ("m_RotationCurves", "m_CompressedRotationCurves", "m_EulerCurves", "m_PositionCurves",
                "m_ScaleCurves", "m_FloatCurves", "m_PPtrCurves", "m_Events"):
        tree[key] = []
    for obj, value in ((track, track_tree), (binding, binding_tree), (playable, playable_tree), (clip, tree)):
        obj.save_typetree(value)
    result = env.file.save(packer="lz4")
    written, = UnityPy.load(result).assets
    rec = written.objects[clip.path_id].read_typetree(check_read=True)
    rebound, = [row for row in written.objects[BINDINGS].read_typetree(check_read=True)["bindingInfos"]
                if row["playableAssetPath"] == TRACK_PATH]
    require(rec["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]["data"] == words
            and rec["m_ClipBindingConstant"]["genericBindings"] == bindings
            and not written.objects[TRACK].read_typetree(check_read=True)["m_Muted"]
            and rebound["bindObjectPath"] == target_path, "The native stage clip or binding did not round-trip.")
    return result, clip.path_id


def install(stage, timeline, animator, document, *, generated_curves=(), activation=None,
            material_targets=None, laser_skin_template=None, skip_empty_laser_rig=False, node_alpha=False):
    """Bind the stage motion document to the stage rig and the Timeline.

    ``skip_empty_laser_rig`` (default off = the previous behaviour): a supplied ``laser_skin_template`` is not
    used when the document schedules no source laser emitter, so no laser skin is prepared. Off, such a
    document is rejected as before.

    ``node_alpha`` (default off = the previous behaviour, which rejects a document with ``nodeAlphaCurves``): bind
    each ``nodeAlphaCurves`` curve (``prepare_stage(node_near_fade=...)``) as the float ``_NodeAlpha`` of its
    renderer (``stage_node_fade.node_alpha_channels``), after the transform, activation and material channels.
    The receipt gains ``nodeAlphaBindings``.

    A document with ``storedTakes`` (``prepare_stage(take_storage="stored")``) also gets one override track per
    stored group under the stock track (``stage_timeline_takes``); its main clip binds the stored properties to their
    rest values as one more generated curve group. Without ``storedTakes`` nothing changes. The receipt gains
    ``storedTakeTracks``.

    Material targets marked ``staticStage`` (``prepare_stage`` of a song that gives the stage no stage command,
    ``stage_static``, D02) may name no target and the document may have no curve: the clip then binds nothing. The
    receipt gains ``staticStage`` (the ModTools no-cue reason).
    """
    require(node_alpha or "nodeAlphaCurves" not in document,
            "The motion document has node alpha curves; install them with node_alpha=True.")
    empty_lasers = False
    if skip_empty_laser_rig and laser_skin_template is not None:
        from stage_timeline_laser import source_emitters

        empty_lasers = not source_emitters(document)
    if empty_lasers:
        laser_skin_template = None
    require(laser_skin_template is None or material_targets is not None and not (generated_curves or activation),
            "The combined stage needs standalone material targets and a single laser source.")
    require(stage.startswith(b"UnityFS\0"), "The stage is not a plaintext UnityFS bundle.")
    env = UnityPy.load(stage)
    scene_identity = parsed_scene_identity(env)
    rig, game, transforms, target_path = transform_tree(env)
    material_receipt, laser_receipt, shaft_receipt = {}, {}, {}
    if empty_lasers:
        laser_receipt = {"laserEmitters": []}
    channels, targets = (), {}
    if material_targets is not None:
        from stage_timeline_materials import material_channels, material_target_geometry

        targets, geometry = material_target_geometry(stage, rig.assets_file, transforms, material_targets)
        channels = material_channels(rig.assets_file, transforms, targets, document)
        material_receipt = {"materialBindings": len(channels), "materialDraws": sum(map(len, targets.values())),
                            "stageGeometry": geometry}
    protected = {path for paths in targets.values() for path in paths}
    if node_alpha:
        from stage_node_fade import node_alpha_channels

        node_channels = node_alpha_channels(rig.assets_file, transforms, document, channels)
        protected |= {curve["path"] for curve in document["nodeAlphaCurves"]}
        material_receipt["nodeAlphaBindings"] = len(node_channels)
        channels = [*channels, *node_channels]
    if laser_skin_template is not None:
        from stage_timeline_laser import prepare_rig, verify_rig

        generated_curves, activation, receipts, checks = prepare_rig(
            rig, transforms, laser_skin_template, document, protected_paths=protected)
        path_hashes = Counter(crc32(path.encode("utf-8")) for path in transforms)
        require(all(path_hashes[binding["path"]] == 1 for binding, _ in channels),
                "A material path changed or shares a Unity path hash with a new laser joint.")
        laser_receipt = {"laserEmitters": receipts}
    if material_targets is not None and "shaftWindows" in material_targets:
        from stage_timeline_shafts import prepare_activation, verify_activation

        shaft_activation, shaft_draws = prepare_activation(rig.assets_file, transforms, material_targets["shaftWindows"],
                                                          document["duration"], protected | set(activation or {}))
        activation = {**(activation or {}), **shaft_activation}
        shaft_receipt = {"shaftActivationBindings": len(shaft_draws)}
    take_tracks = None
    if "storedTakes" in document:
        from stage_timeline_takes import prepare_take_tracks

        rest, take_tracks = prepare_take_tracks(document, transforms, (document["curves"], *generated_curves))
        generated_curves = (*generated_curves, rest)
    static_stage = material_targets.get("staticStage") if material_targets is not None else None
    motion = stream_motion(document, transforms, channels, generated_curves=generated_curves, activation=activation,
                           static_stage=bool(static_stage))
    cracker_clock = registered_cracker_clock_receipt(document)
    animator_id = add_animator(rig, game, animator)
    stage_output = env.file.save(packer="lz4")
    reopened = UnityPy.load(stage_output)
    require(parsed_scene_identity(reopened) == scene_identity, "The supplied stage identity or dependencies changed.")
    read_back = [asset.objects[animator_id] for asset in reopened.assets
                 if asset.name == rig.assets_file.name and animator_id in asset.objects]
    require(len(read_back) == 1 and read_back[0].type.name == "Animator"
            and read_back[0].read_typetree()["m_GameObject"] == pptr(rig.path_id), "The stage Animator did not round-trip.")
    if laser_skin_template is not None:
        verify_rig(read_back[0].assets_file, checks)
    if shaft_receipt:
        verify_activation(read_back[0].assets_file, shaft_draws)
    timeline_output, clip = write_timeline(timeline, motion, target_path)
    take_receipt = {}
    if take_tracks is not None:
        from stage_timeline_takes import add_take_tracks

        timeline_output, take_receipt = add_take_tracks(timeline_output, take_tracks, motion)
        take_receipt = {"storedTakeTracks": take_receipt}
    activation_count = len(activation or {})
    cracker_receipt = {"crackerClock": cracker_clock} if cracker_clock is not None else {}
    return stage_output, timeline_output, {"target": target_path, "clipPathId": clip,
                                           "transformBindings": len(motion[1]) - activation_count - len(channels),
                                           "activationBindings": activation_count, "scalarChannels": len(motion[2]),
                                           **material_receipt, **laser_receipt, **shaft_receipt, **cracker_receipt,
                                           **take_receipt,
                                           **({"staticStage": static_stage["reason"]} if static_stage else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("stage", "timeline", "animator-template", "motion", "output"):
        parser.add_argument("--" + field, type=Path, required=True)
    args = parser.parse_args()
    with args.motion.open("rb") as file:
        data = file.read(MAX_BYTES * 8 + 1)
    require(len(data) <= MAX_BYTES * 8, "The stage motion JSON exceeds the fixture input limit.")
    stage, timeline, receipt = install(args.stage.read_bytes(), args.timeline.read_bytes(),
                                       args.animator_template.read_bytes(), json.loads(data))
    args.output.mkdir(mode=0o700)
    (args.output / "stage.unity3d").write_bytes(stage)
    (args.output / "timeline.unity3d").write_bytes(timeline)
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
