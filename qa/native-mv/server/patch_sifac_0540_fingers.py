"""Transfer the original 0540 finger gesture without changing the wrist or body."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack
import sys

import numpy as np
from UnityPy.streams import EndianBinaryReader

from patch_sifac_0540_stage_alignment import ALIGNED_BODY_SHA256, FRAMES, _source
from prepare_sifac_0540_body_audio import (
    BODY_CAB, BODY_CLIP, NICO_AVATAR, NICO_CAB, NICO_MODEL, NOESIS_REVISION, REPO, SOURCE_DIGESTS, SOURCE_FRAME,
    check, run, verified_asset,
)


SIDES = ("Left", "Right")
DIGITS = ("Thumb", "Index", "Middle", "Ring", "Pinky")
CURVES = 219
RATE = 60
_BATCH = 256
_SAMPLES = (0, 1320, 3300, 4752, 5940)


def _unit(values):
    lengths = np.linalg.norm(values, axis=-1, keepdims=True)
    check(np.isfinite(lengths).all() and (lengths > 1e-8).all(), "A palm or finger segment is degenerate.")
    return values / lengths


def _transpose(matrices):
    return np.swapaxes(matrices, -1, -2)


def _angle(a, b):
    return np.rad2deg(np.arctan2(np.linalg.norm(np.cross(a, b), axis=-1), np.sum(a * b, axis=-1)))


def _swing(a, b):
    """Shortest proper rotation from unit direction a to b, retaining twist."""
    x, y, z = np.moveaxis(np.cross(a, b), -1, 0)
    c = np.sum(a * b, axis=-1)
    check((c > -1 + 1e-7).all(), "The finger swing has an ambiguous opposite axis.")
    zero = np.zeros_like(x)
    skew = np.stack((zero, -z, y, z, zero, -x, -y, x, zero), axis=-1).reshape(*c.shape, 3, 3)
    return np.eye(3) + skew + (skew @ skew) / (1 + c)[..., None, None]


def _fingers(names, parents):
    result = {}
    for side in SIDES:
        wrist = names[side + "Hand"]
        digits = {}
        for digit in DIGITS:
            chain = tuple(names[side + "Hand" + digit + str(joint)] for joint in range(1, 5))
            check(tuple(parents[node] for node in chain) == (wrist, *chain[:-1]),
                  "The source or target finger chain does not start directly at the wrist.")
            digits[digit] = chain
        result[side] = wrist, digits
    return result


def _palm_relative(world, wrist, digits):
    inverse = np.linalg.inv(world[wrist])
    return {digit: [inverse @ world[joint] for joint in chain] for digit, chain in digits.items()}


def _palm_axes(rest):
    spread = _unit(rest["Index"][0][:3, 3] - rest["Pinky"][0][:3, 3])
    middle = rest["Middle"][0][:3, 3]
    forward = _unit(middle - spread * (middle @ spread))
    return np.column_stack((forward, spread, np.cross(forward, spread)))


def _segments(fingers):
    points = np.stack([matrix[..., :3, 3] for matrix in fingers], axis=-2)
    return _unit(points[..., 1:, :] - points[..., :-1, :])


def _calibrate(source, target, source_to_target, actor):
    source_directions = _segments(source)
    target_directions = _segments(target)
    source_rot = actor._rotation(np.stack(source)[:3, :3, :3])
    target_rot = actor._rotation(np.stack(target)[:3, :3, :3])
    aimed = _swing(source_directions @ source_to_target.T, target_directions) @ source_to_target @ source_rot
    convention = _transpose(aimed) @ target_rot
    target_child_axis = (_transpose(target_rot) @ target_directions[..., None])[..., 0]
    return convention, target_child_axis


def _digit(samples, older, convention, axes, mapping, actor):
    """Preserve the observed source directions in the wrist's anatomical frame."""
    destination = _segments(samples) @ mapping.T
    orientation = actor._rotation(np.stack(samples, axis=1)[:, :3, :3, :3])
    predicted = mapping @ orientation @ convention
    aimed = _swing((predicted @ axes[..., None])[..., 0], destination) @ predicted
    quaternions = []
    before, after = [], []
    former = actual = np.eye(3)
    for column in range(3):
        rotation = _transpose(actual) @ aimed[:, column]
        q = actor._quaternions(rotation).astype(np.float32)
        quaternions.append(q)
        actual = actual @ actor._basis(q)
        former = former @ actor._basis(older[column])
        before.append(_angle(former @ axes[column], destination[:, column]))
        after.append(_angle(actual @ axes[column], destination[:, column]))
    return quaternions, np.transpose(before), np.transpose(after)


def _source_rig(rest, motion, actor):
    from sifac_bmarc import parse_bmarc

    model = parse_bmarc(rest, "mod_09_nico").model
    clip, = parse_bmarc(motion, "mot_09_nico_0540_MTH").animations
    check(model is not None and clip.name == "mot_09_nico_0540_MTH" and clip.fps == RATE
          and clip.end_frame >= SOURCE_FRAME + FRAMES - 1, "The exact source does not cover the authored finger frames.")
    names = actor._names([(bone.name, bone.index) for bone in model.bones])
    local = {bone.index: actor._affine(np.asarray(bone.local_matrix.m, dtype=float).T) for bone in model.bones}
    parents = {bone.index: None if bone.parent_index == -1 else bone.parent_index for bone in model.bones}
    order = actor._order(parents)
    tracks, _ = actor._tracks(clip, names)
    fingers = _fingers(names, parents)
    check(all("rotation" in tracks[joint] for _, digits in fingers.values() for chain in digits.values()
              for joint in chain[:3]), "The source has a missing authored finger rotation.")
    return local, parents, order, tracks, fingers


def _avatar_rig(avatar, actor):
    check(avatar["m_Name"] == "ch0009_co0011_bodyAvatar", "The target is not the pinned Nico stock Avatar.")
    rig = avatar["m_Avatar"]
    skeleton = rig["m_AvatarSkeleton"]["data"]
    paths = {key & 0xffffffff: path for key, path in avatar["m_TOS"]}
    joints = {key & 0xffffffff: i for i, key in enumerate(skeleton["m_ID"])}
    names = actor._names([(paths[key].rsplit("/", 1)[-1], value) for key, value in joints.items()])
    parents = {i: None if row["m_ParentId"] == -1 else row["m_ParentId"] for i, row in enumerate(skeleton["m_Node"])}
    local = {}
    for i, pose in enumerate(rig["m_AvatarSkeletonPose"]["data"]["m_X"]):
        transform = np.eye(4)
        transform[:3, :3] = actor._basis([pose["q"][axis] for axis in "xyzw"]) * [pose["s"][axis] for axis in "xyz"]
        transform[:3, 3] = [pose["t"][axis] for axis in "xyz"]
        local[i] = transform
    fingers = _fingers(names, parents)
    check(all(np.allclose(local[joint][:3, :3].T @ local[joint][:3, :3], np.eye(3), rtol=0, atol=1e-5)
              for _, digits in fingers.values() for chain in digits.values() for joint in chain),
          "The target has an unexpected scaled finger bind pose.")
    return actor._world(local, actor._order(parents), parents), joints, fingers


def _dense_lanes(clip, joints, target_fingers):
    tree = clip.read_typetree(check_read=True)
    packed = tree["m_MuscleClip"]["m_Clip"]["data"]
    dense = packed["m_DenseClip"]
    check(dense["m_FrameCount"] == FRAMES and dense["m_CurveCount"] == CURVES and dense["m_SampleRate"] == RATE
          and dense["m_BeginTime"] == 0 and len(dense["m_SampleArray"]) == FRAMES * CURVES
          and packed["m_StreamedClip"]["curveCount"] == 0 and not packed["m_ConstantClip"]["data"],
          "The shipped body does not use its expected dense grid.")
    fingers = {joint for _, digits in target_fingers.values() for chain in digits.values() for joint in chain[:3]}
    lanes, offset = {}, 0
    for binding in tree["m_ClipBindingConstant"]["genericBindings"]:
        joint, attribute = joints[binding["path"] & 0xffffffff], binding["attribute"]
        check(binding["typeID"] == 4 and attribute in (1, 2), "A body clip binding differs.")
        if joint in fingers:
            check(attribute == 2 and joint not in lanes, "A finger has an incompatible or repeated rotation binding.")
            lanes[joint] = slice(offset, offset + 4)
        offset += 3 if attribute == 1 else 4
    check(offset == CURVES and set(lanes) == fingers and len(lanes) == 30, "The body must bind all 30 phalanx rotations.")
    raw = clip.get_raw_data()
    header = pack("<IIffI", FRAMES, CURVES, float(RATE), 0., FRAMES * CURVES)
    start = raw.find(header)
    check(start >= 0 and raw.find(header, start + 1) == -1, "The dense float array does not have a unique position.")
    start += len(header)
    physical = np.frombuffer(raw, dtype="<f4", count=FRAMES * CURVES, offset=start)
    check(np.array_equal(physical, dense["m_SampleArray"]), "The serialized samples do not match the typed DenseClip.")
    return lanes, clip.byte_start + start


def patch_fingers(body, stock_model, rest, motion):
    from webtools.core import sifac_actor_motion as actor
    from webtools.core.sifac_native_stage import _TO_UNITY

    check(all(sha256(data).hexdigest() == expected for data, expected in (
        (body, ALIGNED_BODY_SHA256), (stock_model, NICO_MODEL[2]),
        (rest, SOURCE_DIGESTS["rest"]), (motion, SOURCE_DIGESTS["motion"]),
    )), "The 0540 finger patch inputs differ from the verified assets.")
    asset = verified_asset(body, BODY_CAB)
    avatar = verified_asset(stock_model, NICO_CAB).objects[NICO_AVATAR].read_typetree(check_read=True)
    target_rest, joints, target_fingers = _avatar_rig(avatar, actor)
    lanes, start = _dense_lanes(asset.objects[BODY_CLIP], joints, target_fingers)
    source_local, source_parents, source_order, source_tracks, source_fingers = _source_rig(rest, motion, actor)
    source_rest = actor._world(source_local, source_order, source_parents)
    plans = {}
    for side in SIDES:
        s_wrist, s_digits = source_fingers[side]
        t_wrist, t_digits = target_fingers[side]
        source = _palm_relative(source_rest, s_wrist, s_digits)
        target = _palm_relative(target_rest, t_wrist, t_digits)
        parity = round(np.linalg.det(_TO_UNITY[:3, :3]))
        mapping = _palm_axes(target) @ np.diag([1, 1, parity]) @ _palm_axes(source).T
        plans[side] = mapping, {name: _calibrate(source[name], target[name], mapping, actor) for name in DIGITS}

    original = asset.reader.bytes
    revised = bytearray(original)
    dense = np.frombuffer(revised, dtype="<f4", count=FRAMES * CURVES, offset=start).reshape(FRAMES, CURVES)
    quaternions = {joint: np.empty((FRAMES, 4), dtype=np.float32) for joint in lanes}
    evidence = {str(frame / RATE): {} for frame in _SAMPLES}
    maximum_before = maximum_after = 0.
    for begin in range(0, FRAMES, _BATCH):
        stop = min(begin + _BATCH, FRAMES)
        frames = np.arange(begin, stop) + SOURCE_FRAME
        source = actor._source_batch(frames, source_local, source_parents, source_order, source_tracks)
        for side in SIDES:
            wrist, digits = source_fingers[side]
            articulated = _palm_relative(source, wrist, digits)
            mapping, calibration = plans[side]
            for digit in DIGITS:
                targets = target_fingers[side][1][digit][:3]
                old = [dense[begin:stop, lanes[joint]] for joint in targets]
                convention, axes = calibration[digit]
                result, before, after = _digit(articulated[digit], old, convention, axes, mapping, actor)
                maximum_before = max(maximum_before, float(before.max()))
                maximum_after = max(maximum_after, float(after.max()))
                for joint, values in zip(targets, result, strict=True):
                    quaternions[joint][begin:stop] = values
                for frame in _SAMPLES:
                    if begin <= frame < stop:
                        evidence[str(frame / RATE)][side + digit] = {
                            "beforeDegrees": before[frame - begin].tolist(), "afterDegrees": after[frame - begin].tolist(),
                        }

    check(maximum_after < .01, "A reconstructed digit direction differs from the source gesture.")
    for joint, values in quaternions.items():
        dense[:, lanes[joint]] = actor._continuous(values)

    unchanged = np.ones(CURVES, dtype=bool)
    for lane in lanes.values():
        unchanged[lane] = False
    prior = np.frombuffer(original, dtype="<u4", count=FRAMES * CURVES, offset=start).reshape(FRAMES, CURVES)
    check(np.array_equal(dense.view("<u4")[:, unchanged], prior[:, unchanged]), "A non-finger DenseClip value changed.")
    end = start + FRAMES * CURVES * 4
    check(revised[:start] == original[:start] and revised[end:] == original[end:], "Non-dense bytes changed.")
    replacement = EndianBinaryReader(bytes(revised))
    replacement.flags = asset.flags
    bundle = asset.parent
    check(list(bundle.files) == [asset.name], "The avatar body bundle unexpectedly contains additional streams.")
    offsets = [(obj.path_id, obj.byte_start, obj.byte_size) for obj in asset.objects.values()]
    bundle.files[asset.name] = replacement
    output = bundle.save(packer="original")
    reopened = verified_asset(output, BODY_CAB)
    check(reopened.reader.bytes == revised and offsets == [(obj.path_id, obj.byte_start, obj.byte_size)
          for obj in reopened.objects.values()], "Reopening the body changed serialized bytes or offsets.")
    return output, {
        "bodySha256": sha256(output).hexdigest(), "bodyBytes": len(output), "fingerQuaternionLanes": len(lanes),
        "frames": FRAMES, "maximumBeforeDegrees": maximum_before, "maximumAfterDegrees": maximum_after,
        "sampleTimes": evidence,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("body", "stock-model", "rest", "motion", "noesis-tools", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--modtools", type=Path, required=True)
    args = parser.parse_args()
    sys.path[:0] = [str(REPO), str(args.modtools.resolve(strict=True)), str(args.noesis_tools.resolve(strict=True))]
    check(run("Noesis source revision check", ["git", "-C", args.noesis_tools, "rev-parse", "HEAD"], 20)
          == NOESIS_REVISION, "Use the verified Noesis 0540 conversion revision.")
    output, evidence = patch_fingers(
        _source(args.body, ALIGNED_BODY_SHA256, "stage-aligned 0540 body"),
        _source(args.stock_model, NICO_MODEL[2], "stock Nico Android model"),
        _source(args.rest, SOURCE_DIGESTS["rest"], "0540 rest rig"),
        _source(args.motion, SOURCE_DIGESTS["motion"], "0540 dance"),
    )
    os.umask(0o077)
    with args.output.open("xb") as target:
        target.write(output)
    print(json.dumps(evidence))


if __name__ == "__main__":
    main()
