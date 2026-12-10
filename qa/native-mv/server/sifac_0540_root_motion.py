"""Place the imported Nico clip's travel in the original stage coordinates.

The travel goes on Reference/Move localPosition, as in stock SIFAS clips (the Susume form):
Hips_Position X/Z stay at the Nico rig rest and only its Y moves. Hips_Position is a child of
Move, so travel left on it would be multiplied by the costume's Move node scaling. On Move it
is not, and any costume's node scaling shows for the whole MV. No value of one costume is used.
The vendored node-scaling gate (nodescale_safe) checks every written clip against the source
root motion it was baked from.
"""

import numpy as np

from stage_scene_fixture import require


ROOT_PATH = "Reference/Move/Hips_Position"
HIPS_PATH = ROOT_PATH + "/Hips"
MOVE_PATH = "Reference/Move"
_PARENTS = ("", "Reference", MOVE_PATH)
_BATCH = 256


def source_pelvis_positions(model, clip, first_frame, frames):
    """Sample source-world Hips positions on the same grid as the native body clip."""
    from webtools.core import sifac_actor_motion as actor

    require(type(first_frame) is int and type(frames) is int and first_frame >= 0
            and 1 <= frames <= 60 * 120 and first_frame + frames - 1 <= clip.end_frame,
            "Invalid source 0540 pelvis frame range.")
    lookup = {bone.index: bone for bone in model.bones}
    hips = [bone for bone in model.bones if bone.name == "Hips"]
    require(len(lookup) == len(model.bones) and len(hips) == 1,
            "The source 0540 pelvis is missing or ambiguous.")
    chain = []
    node = hips[0]
    while node is not None:
        require(node.index not in chain and (node.parent_index == -1 or node.parent_index in lookup),
                "The source 0540 pelvis hierarchy is invalid.")
        chain.append(node.index)
        node = lookup.get(node.parent_index)
    parents = {index: lookup[index].parent_index if lookup[index].parent_index != -1 else None for index in chain}
    names = {lookup[index].name: index for index in chain}
    require(len(names) == len(chain), "The source 0540 pelvis hierarchy has ambiguous track names.")
    locals_ = {index: actor._affine(np.asarray(lookup[index].local_matrix.m, dtype=float).T) for index in chain}
    tracks, _ = actor._tracks(clip, names)
    require(any("translation" in track for track in tracks.values()),
            "The source 0540 pelvis has no authored translation.")
    positions = np.empty((frames, 3), dtype=np.float64)
    for start in range(0, frames, _BATCH):
        end = min(start + _BATCH, frames)
        ticks = np.arange(first_frame + start, first_frame + end)
        pose = actor._source_batch(ticks, locals_, parents, list(reversed(chain)), tracks)[hips[0].index]
        positions[start:end] = pose[:, :3, 3]
    return positions


def _neutral_axes(pose):
    return (tuple(pose["q"][axis] for axis in "xyz") == (0., 0., 0.)
            and abs(pose["q"]["w"]) == 1.
            and tuple(pose["s"][axis] for axis in "xyz") == (1., 1., 1.))


def _root_lanes(bindings, paths, curves):
    by_hash = {key & 0xFFFFFFFF: path for key, path in paths}
    offset, root, hips = 0, None, None
    for binding in bindings:
        attribute = binding["attribute"]
        require(binding["typeID"] == 4 and attribute in (1, 2),
                "The registered 0540 body contains an unsupported dense binding.")
        path = by_hash.get(binding["path"] & 0xFFFFFFFF)
        require(path is not None and path not in _PARENTS,
                "The registered 0540 body animates its stage-relative parent basis.")
        if path == ROOT_PATH:
            require(root is None and attribute == 1,
                    "The registered 0540 body needs an unrotated root position binding.")
            root = offset
        if path == HIPS_PATH:
            require(hips is None and attribute == 2,
                    "The registered 0540 body needs a centered hips rotation binding.")
            hips = offset
        offset += 3 if attribute == 1 else 4
    require(root is not None and hips is not None and offset == curves,
            "The registered 0540 body is missing a typed pelvis translation or rotation.")
    return root, hips


def _endpoint_values(samples, frames, curves):
    """Unity's m_ValueArrayDelta: each dense curve's first and last samples, in binding order."""
    first, last = samples[:curves], samples[(frames - 1) * curves:frames * curves]
    return [{"m_Start": float(start), "m_Stop": float(stop)} for start, stop in zip(first, last, strict=True)]


def apply_source_stage_alignment(tree, avatar, source_pelvis, *, legacy_hips_position_travel=False):
    """Align travel and facing through separate verified pelvis bindings.

    Retain the costume's first-frame placement, vertical motion and local joint
    articulation. The hips turn in the same stage basis as horizontal travel.
    The horizontal travel is written on Reference/Move (stock form) and the clip
    must pass the node-scaling gate against the source root motion.

    legacy_hips_position_travel=True only reproduces the historical Android clip
    (travel on Hips_Position, which scales with the costume's Move node). Packs
    built from it fail the node-scaling gate.
    """
    from webtools.core.sifac_native_stage import _TO_UNITY

    rig = avatar["m_Avatar"]
    paths = dict(avatar["m_TOS"])
    indices = rig["m_AvatarSkeleton"]["data"]["m_ID"]
    poses = rig["m_AvatarSkeletonPose"]["data"]["m_X"]
    rest = {paths[index]: pose for index, pose in zip(indices, poses, strict=True)}
    require(ROOT_PATH in rest and HIPS_PATH in rest and _neutral_axes(rest[ROOT_PATH])
            and all(path in rest and _neutral_axes(rest[path])
                    and tuple(rest[path]["t"][axis] for axis in "xyz") == (0., 0., 0.) for path in _PARENTS),
            "The stock Nico pelvis needs a neutral stage-relative parent chain.")
    require(np.allclose([rest[HIPS_PATH]["t"][axis] for axis in "xz"], 0., atol=1e-6, rtol=0),
            "The stock Nico hips need a centered stage-space yaw pivot.")
    packed = tree["m_MuscleClip"]["m_Clip"]["data"]
    dense = packed["m_DenseClip"]
    frames, curves = dense["m_FrameCount"], dense["m_CurveCount"]
    require(packed["m_StreamedClip"]["curveCount"] == 0 and not packed["m_ConstantClip"]["data"]
            and dense["m_BeginTime"] == 0 and dense["m_SampleRate"] == 60
            and source_pelvis.shape == (frames, 3) and np.isfinite(source_pelvis).all()
            and len(dense["m_SampleArray"]) == frames * curves,
            "The registered 0540 body does not have exact dense source samples.")
    position, rotation = _root_lanes(tree["m_ClipBindingConstant"]["genericBindings"], avatar["m_TOS"], curves)
    source_stage_delta = (source_pelvis - source_pelvis[0]) @ _TO_UNITY[:3, :3].T
    samples = dense["m_SampleArray"]
    base = samples[position], samples[position + 2]
    require(np.allclose(base, [rest[ROOT_PATH]["t"][axis] for axis in "xz"], atol=1e-6, rtol=0),
            "The 0540 clip's first frame does not match the installed Nico pelvis.")
    for frame, (x, _, z) in enumerate(source_stage_delta):
        start = frame * curves
        samples[start + position] = float(np.float32(base[0] + x))
        samples[start + position + 2] = float(np.float32(base[1] + z))
        turn = start + rotation
        qx, qy, qz, qw = samples[turn:turn + 4]
        # The retargeter's X reflection and the stage's Z reflection differ
        # by a 180° rotation around the neutral parent's Y.
        samples[turn:turn + 4] = [qz, qw, -qx, -qy]
    report = {"binding": ROOT_PATH, "facingBinding": HIPS_PATH, "yawDegrees": 180,
              "sourceBasis": [1, 1, -1], "horizontalScale": 1., "samples": frames}
    if legacy_hips_position_travel:
        return report
    source_xz = np.asarray(base, dtype=np.float64) + source_stage_delta[:, [0, 2]]
    return {**report, **_travel_on_move(tree, rest[ROOT_PATH], samples, frames, curves, position, source_xz)}


def _travel_on_move(tree, rest, samples, frames, curves, position, source_xz):
    """Move the aligned travel onto Reference/Move and gate the clip against the source travel."""
    from nodescale_safe import Stop, clip_violations, load_data_targets, travel_on_move

    grid = np.asarray(samples, dtype=np.float64).reshape(frames, curves)
    # The pelvis position relative to the member root at Move scale 1: the source stage travel in
    # float64 (not the float32 samples) and the converter's pelvis height.
    source_root = grid[:, position:position + 3].copy()
    source_root[:, [0, 2]] = source_xz
    # The pinned converter writes per-curve min/max here; Unity stores first/last samples.
    tree["m_MuscleClip"]["m_ValueArrayDelta"] = _endpoint_values(samples, frames, curves)
    try:
        receipt = travel_on_move(tree, rest=(rest["t"]["x"], rest["t"]["z"]))
        violations = clip_violations(tree, f"0540 body clip {tree.get('m_Name')!r}", load_data_targets(None),
                                     source_travel=source_root, require_proof=True)
    except Stop as error:
        raise ValueError(f"The 0540 body clip cannot carry its travel on Reference/Move: {error}") from None
    require(not violations, f"The 0540 body clip breaks costume node scaling: {violations}")
    return {"travelBinding": MOVE_PATH, "travelForm": "Reference/Move position, Hips_Position X/Z at the rig rest",
            "moveLane": receipt["moveLane"], "curves": receipt["curvesAfter"],
            "worldResidualM": receipt["worldResidualM"], "nodeScalingGate": "pass (source root motion)"}
