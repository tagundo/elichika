"""Retarget the original 0540 body through the source and destination bind poses."""

from dataclasses import dataclass
from hashlib import sha256
from zlib import crc32

import numpy as np

from member_prop_motion import dense_endpoint_values, dense_transform_grid
from original_before_mod_fixture import require
from prepare_sifac_0540_body_audio import BODY_CAB, BODY_CLIP, NICO_AVATAR, NICO_CAB, SAMPLE_RATE, SOURCE_FRAME, verified_asset


SIDES = ("Left", "Right")
LEG = ("UpLeg", "Leg", "Foot", "ToeBase", "ToeBase_End")
ARM = ("Arm", "ForeArm", "Hand")
SPINE = ("Spine", "Spine1", "Neck", "Head", "Head_End")
ROOT = "Hips_Position"
SOURCE_ALIASES = {"Head_End": "HeadNub", "LeftToeBase": "LeftToebase_",
                  "LeftToeBase_End": "L_Toe0Nub", "RightToeBase_End": "R_Toe0Nub"}
PALM = ("HandIndex1", "HandMiddle1", "HandPinky1")
ROLLS = (("ArmRoll", "Arm", -.5), ("ForeArmRoll", "Hand", .5))
ANATOMY = {"Hips", *SPINE}
ANATOMY.update(side + bone for side in SIDES for bone in (*LEG, *ARM, *PALM, "Shoulder"))
ANIMATED = ((ANATOMY - {"Head_End"}) -
            {side + bone for side in SIDES for bone in (*PALM, "ToeBase_End")})
STAGE = np.diag([1., 1., -1.])
UP = np.array([0., 1., 0.])
_BATCH = 256


@dataclass(frozen=True)
class Rig:
    names: dict
    local: dict
    parents: dict
    order: list
    rest: dict


def _rig(names, local, parents, selected, actor):
    joints = {names[name] for name in selected}
    for joint in list(joints):
        while parents[joint] is not None:
            joint = parents[joint]
            joints.add(joint)
    parents = {joint: parents[joint] for joint in joints}
    local = {joint: local[joint] for joint in joints}
    order = actor._order(parents)
    return Rig({name: joint for name, joint in names.items() if joint in joints}, local, parents, order,
               actor._world(local, order, parents))


def _source(model, animation, frame_count, actor):
    local = {bone.index: actor._affine(np.asarray(bone.local_matrix.m, dtype=float).T) for bone in model.bones}
    parents = {bone.index: None if bone.parent_index == -1 else bone.parent_index for bone in model.bones}
    names = actor._names([(bone.name, bone.index) for bone in model.bones])
    rig = _rig(names, local, parents, {SOURCE_ALIASES.get(name, name) for name in ANATOMY}, actor)
    tracks, _ = actor._tracks(animation, rig.names)
    wanted = {name: rig.names[SOURCE_ALIASES.get(name, name)] for name in ANATOMY}
    require(animation.fps == SAMPLE_RATE and animation.end_frame >= SOURCE_FRAME + frame_count - 1,
            "The original body does not cover the native sample grid.")
    poses = {name: np.empty((frame_count, 4, 4)) for name in wanted}
    for start in range(0, frame_count, _BATCH):
        end = min(start + _BATCH, frame_count)
        batch = actor._source_batch(np.arange(start + SOURCE_FRAME, end + SOURCE_FRAME), rig.local,
                                    rig.parents, rig.order, tracks)
        for name, joint in wanted.items():
            poses[name][start:end] = batch[joint]
    return {name: rig.rest[joint] for name, joint in wanted.items()}, poses


def _avatar(avatar, actor):
    data = avatar["m_Avatar"]
    skeleton = data["m_AvatarSkeleton"]["data"]
    paths = dict(avatar["m_TOS"])
    by_path = {i: paths[key] for i, key in enumerate(skeleton["m_ID"])}
    names = actor._names([(path.rsplit("/", 1)[-1], joint) for joint, path in by_path.items()])
    parents = {i: None if node["m_ParentId"] == -1 else node["m_ParentId"]
               for i, node in enumerate(skeleton["m_Node"])}
    local = {}
    for joint, pose in enumerate(data["m_AvatarSkeletonPose"]["data"]["m_X"]):
        matrix = np.eye(4)
        matrix[:3, :3] = actor._basis([pose["q"][axis] for axis in "xyzw"]) * [pose["s"][axis] for axis in "xyz"]
        matrix[:3, 3] = [pose["t"][axis] for axis in "xyz"]
        local[joint] = matrix
    selected = ANATOMY | {ROOT, *(side + roll for side in SIDES for roll, _, _ in ROLLS)}
    rig = _rig(names, local, parents, selected, actor)
    for matrix in rig.local.values():
        require(np.allclose(matrix[:3, :3].T @ matrix[:3, :3], np.eye(3), atol=1e-5),
                "The selected target rig needs rigid bind transforms.")
    return rig, by_path


def _transpose(values):
    return np.swapaxes(values, -1, -2)


def _unit(vectors):
    lengths = np.linalg.norm(vectors, axis=-1, keepdims=True)
    require(np.isfinite(lengths).all() and (lengths > 1e-8).all(), "A limb or roll guide is degenerate.")
    return vectors / lengths


def _frame(forward, guide):
    """Use joint positions for aim and a second physical axis for roll."""
    aim = _unit(forward)
    side = _unit(guide - aim * np.sum(guide * aim, axis=-1, keepdims=True))
    return np.stack((aim, side, np.cross(aim, side)), axis=-1)


def _positions(values, names):
    return np.stack([values[name][..., :3, 3] for name in names], axis=-2)


def _segment_rotations(source_rest, poses, target_rest, delta, chain, source_guides, target_guides, actor):
    source_rays = np.diff(_positions(source_rest, chain), axis=-2) @ STAGE
    target_rays = np.diff(_positions(target_rest, chain), axis=-2)
    source_neutral = _frame(source_rays, source_guides)
    target_neutral = _frame(target_rays, target_guides)
    dynamic_roll = np.stack([delta[name] for name in chain[:-1]], axis=-3) @ source_neutral[..., :, 1, None]
    rays = np.diff(_positions(poses, chain), axis=-2) @ STAGE
    observed = _frame(rays, dynamic_roll[..., 0])
    target_base = actor._rotation(np.stack([target_rest[name][:3, :3] for name in chain[:-1]]))
    rotation = observed @ _transpose(target_neutral) @ target_base
    return {name: rotation[:, i] for i, name in enumerate(chain[:-1])}


def _palm(values, side, basis):
    palm = _positions(values, (side + "Hand", *(side + name for name in PALM)))
    hand, index, middle, pinky = np.moveaxis(palm, -2, 0)
    return _frame((middle - hand) @ basis, (index - pinky) @ basis)


def _pelvis(values, basis):
    hips, spine, left, right = np.moveaxis(_positions(values, ("Hips", "Spine", "LeftUpLeg", "RightUpLeg")), -2, 0)
    return _frame((left - right) @ basis, (spine - hips) @ basis)


def _heading(lateral):
    return _frame(lateral - UP * np.dot(lateral, UP), UP)


def _target_world(source_rest, poses, target_rest, actor):
    source_sockets = _positions(source_rest, ("RightUpLeg", "LeftUpLeg")) @ STAGE
    target_sockets = _positions(target_rest, ("RightUpLeg", "LeftUpLeg"))
    source_lateral = source_sockets[1] - source_sockets[0]
    target_lateral = target_sockets[1] - target_sockets[0]
    delta = {name: STAGE @ actor._rotation(poses[name][:, :3, :3]) @
             actor._rotation(source_rest[name][:3, :3]).T @ STAGE for name in ANIMATED}
    hips = (_pelvis(poses, STAGE) @ _pelvis(target_rest, np.eye(3)).T @
            actor._rotation(target_rest["Hips"][:3, :3]))
    source_side, target_side = _unit(source_lateral), _unit(target_lateral)
    target_heading = _heading(source_lateral) @ _heading(target_lateral).T
    desired = _segment_rotations(source_rest, poses, target_rest, delta, SPINE, source_side, target_side, actor)
    desired["Hips"] = hips
    for side in SIDES:
        legs = tuple(side + name for name in LEG)
        desired.update(_segment_rotations(source_rest, poses, target_rest, delta, legs,
                                          np.stack((source_side, source_side, UP, UP)),
                                          np.stack((target_side, target_side, UP, UP)), actor))
        shoulder = side + "Shoulder"
        # Transfer clavicle motion around the target bind. A raw source ray
        # would also copy the source rig's raised neutral clavicle angle.
        desired[shoulder] = delta[shoulder] @ target_heading @ actor._rotation(target_rest[shoulder][:3, :3])
        arm = tuple(side + name for name in ARM)
        source_palm = _palm(source_rest, side, STAGE)[:, 1]
        target_palm = _palm(target_rest, side, np.eye(3))[:, 1]
        desired.update(_segment_rotations(source_rest, poses, target_rest, delta, arm,
                                          np.stack((UP, source_palm)),
                                          np.stack((UP, target_palm)), actor))
        hand = side + "Hand"
        desired[hand] = (_palm(poses, side, STAGE) @ _transpose(_palm(target_rest, side, np.eye(3))) @
                         actor._rotation(target_rest[hand][:3, :3]))
    return desired


def _local_rotations(rig, by_path, lanes, samples, desired, actor):
    target_names = {joint: name for name, joint in rig.names.items()}
    world, rotations = {}, {}
    for joint in rig.order:
        name = target_names.get(joint)
        parent = world.get(rig.parents[joint], np.eye(3))
        known = lanes.get((crc32(by_path[joint].encode()), 2))
        rest = rig.local[joint][:3, :3]
        if name in desired:
            world[joint] = desired[name]
            rotations[name] = actor._continuous(actor._quaternions(_transpose(parent) @ world[joint]))
        else:
            local = rest if known is None else actor._basis(samples[:, known])
            world[joint] = parent @ local
    for side in SIDES:
        for roll, driver, factor in ROLLS:
            name = side + roll
            local = rig.local[rig.names[side + driver]][:3, :3]
            delta = actor._quaternions(local.T @ actor._basis(rotations[side + driver]))
            twist = np.unwrap(2 * np.arctan2(delta[:, 0], delta[:, 3])) * factor / 2
            q = np.column_stack((np.sin(twist), np.zeros((len(twist), 2)), np.cos(twist)))
            bind = rig.local[rig.names[name]][:3, :3]
            rotations[name] = actor._continuous(actor._quaternions(bind @ actor._basis(q)))
    return rotations


def _write_grid(tree, dense, prior, lanes, paths, rig, rotations):
    known, missing = {}, {}
    for name, values in rotations.items():
        path = crc32(paths[rig.names[name]].encode())
        lane = lanes.get((path, 2))
        if lane is None:
            missing[path] = values
        else:
            known[lane.start] = (lane, values)
    require(set(missing) <= {crc32(paths[rig.names["LeftToeBase"]].encode())},
            "Unexpected missing target body bindings.")
    frames, curves = prior.shape
    output = np.empty((frames, curves + 4 * len(missing)), dtype=np.float32)
    output[:, :curves] = prior
    muscle = tree["m_MuscleClip"]
    binding_table = tree["m_ClipBindingConstant"]["genericBindings"]
    for index, (path, values) in enumerate(missing.items()):
        start = curves + index * 4
        known[start] = slice(start, start + 4), values
        binding_table.append({"path": path, "attribute": 2, "script": {"m_FileID": 0, "m_PathID": 0},
                              "typeID": 4, "customType": 0, "isPPtrCurve": 0})
    for lane, values in known.values():
        require(values.shape == (frames, 4) and np.isfinite(values).all()
                and np.allclose(np.linalg.norm(values, axis=1), 1., atol=1e-6),
                "A retargeted rotation does not have one unit quaternion per frame.")
        output[:, lane] = values
    muscle["m_ValueArrayDelta"] = dense_endpoint_values(output)
    dense["m_CurveCount"] = output.shape[1]
    dense["m_SampleArray"] = output.ravel().tolist()
    tree["m_MuscleClipSize"] += 4 * len(missing) * (frames * 4 + 8)
    return output


def _position_witness(rig, paths, lanes, samples, actor):
    world = {}
    for joint in rig.order:
        path = crc32(paths[joint].encode())
        rest = rig.local[joint]
        local = np.broadcast_to(rest, (len(samples), 4, 4)).copy()
        if (path, 1) in lanes:
            local[:, :3, 3] = samples[:, lanes[path, 1]]
        if (path, 2) in lanes:
            local[:, :3, :3] = actor._basis(samples[:, lanes[path, 2]])
        world[joint] = world[rig.parents[joint]] @ local if rig.parents[joint] is not None else local
    return {name: world[joint] for name, joint in rig.names.items()}


def _direction_error(actual, expected):
    a, b = _unit(actual), _unit(expected)
    return np.rad2deg(np.arctan2(np.linalg.norm(np.cross(a, b), axis=-1), np.sum(a * b, axis=-1)))


def _witness(source, prior, revised, target_rest, desired, actor):
    paths = {"spine": SPINE, **{side + "Leg": tuple(side + name for name in LEG) for side in SIDES},
             **{side + "Arm": tuple(side + name for name in ARM) for side in SIDES}}
    result = {}
    for name, chain in paths.items():
        expected = np.diff(_positions(source, chain), axis=-2) @ STAGE
        before = _direction_error(np.diff(_positions(prior, chain), axis=-2), expected)
        after = _direction_error(np.diff(_positions(revised, chain), axis=-2), expected)
        result[name] = {"medianBeforeDegrees": np.median(before, axis=0).round(4).tolist(),
                        "maxAfterDegrees": after.max(axis=0).round(4).tolist()}
    for side in SIDES:
        shoulder = side + "Shoulder"
        chain = (shoulder, side + "Arm")
        target_ray = np.diff(_positions(target_rest, chain), axis=0)[0]
        target_local = actor._rotation(target_rest[shoulder][:3, :3]).T @ target_ray
        expected = desired[shoulder] @ target_local
        before = _direction_error(np.diff(_positions(prior, chain), axis=-2)[:, 0], expected)
        after = _direction_error(np.diff(_positions(revised, chain), axis=-2)[:, 0], expected)
        result[shoulder] = {"medianBeforeDegrees": [round(float(np.median(before)), 4)],
                            "maxAfterDegrees": [round(float(after.max()), 4)]}
    for name, frame in {"hips": _pelvis, **{side + "Palm": lambda pose, basis, side=side: _palm(pose, side, basis)
                                           for side in SIDES}}.items():
        expected = frame(source, STAGE)
        before = _direction_error(_transpose(frame(prior, np.eye(3))), _transpose(expected))
        after = _direction_error(_transpose(frame(revised, np.eye(3))), _transpose(expected))
        result[name] = {"medianBeforeDegrees": np.median(before, axis=0).round(4).tolist(),
                        "maxAfterDegrees": after.max(axis=0).round(4).tolist()}
    require(max(max(row["maxAfterDegrees"]) for row in result.values()) <= .03,
            "The decoded target does not preserve the calibrated shoulders and authored segment directions.")
    return result


def retarget_body(body, target_model, source_model, source_clip):
    """Replace the audited body rotations while retaining other timeline channels."""
    from webtools.core import sifac_actor_motion as actor

    asset = verified_asset(body, BODY_CAB)
    avatar = verified_asset(target_model, NICO_CAB).objects[NICO_AVATAR].read_typetree(check_read=True)
    clip = asset.objects[BODY_CLIP]
    other_objects = {obj.path_id: sha256(obj.get_raw_data()).digest()
                     for obj in asset.objects.values() if obj.path_id != BODY_CLIP}
    tree = clip.read_typetree(check_read=True)
    dense, old_lanes, prior = dense_transform_grid(tree, sample_rate=SAMPLE_RATE)
    rig, paths = _avatar(avatar, actor)
    source_rest, poses = _source(source_model, source_clip, len(prior), actor)
    target_rest = {name: rig.rest[joint] for name, joint in rig.names.items()}
    desired = _target_world(source_rest, poses, target_rest, actor)
    rotations = _local_rotations(rig, paths, old_lanes, prior, desired, actor)
    changed_hashes = {crc32(paths[rig.names[name]].encode()) for name in rotations}
    untouched = [i for (path, kind), lane in old_lanes.items() if kind != 2 or path not in changed_hashes
                 for i in range(lane.start, lane.stop)]
    output = _write_grid(tree, dense, prior, old_lanes, paths, rig, rotations)
    clip.save_typetree(tree)
    binary = asset.parent.save(packer="lz4")
    del tree, dense, asset, clip
    reopened = verified_asset(binary, BODY_CAB)
    require(set(reopened.objects) == {*other_objects, BODY_CLIP}
            and all(sha256(reopened.objects[joint].get_raw_data()).digest() == digest
                    for joint, digest in other_objects.items()),
            "Writing the 0540 motion changed another Unity object.")
    decoded = reopened.objects[BODY_CLIP].read_typetree(check_read=True)
    _, new_lanes, restored = dense_transform_grid(decoded, sample_rate=SAMPLE_RATE)
    require(decoded["m_MuscleClip"]["m_ValueArrayDelta"] == dense_endpoint_values(restored),
            "The native body endpoints did not round-trip.")
    require(np.array_equal(restored.view(np.uint32), output.view(np.uint32))
            and np.array_equal(restored[:, untouched].view(np.uint32), prior[:, untouched].view(np.uint32)),
            "Round-trip changed native body samples outside the retargeted lanes.")
    before = _position_witness(rig, paths, old_lanes, prior, actor)
    after = _position_witness(rig, paths, new_lanes, restored, actor)
    return binary, {"bodySha256": sha256(binary).hexdigest(), "frames": len(prior), "rotationTracks": sorted(rotations),
                    "preservedScalarChannels": len(untouched),
                    "directions": _witness(poses, before, after, target_rest, desired, actor)}
