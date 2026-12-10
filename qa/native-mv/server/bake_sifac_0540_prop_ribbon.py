"""Bake 0540 ribbon motion onto the mounted SIFAS member's native body clip."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np

import member_prop_hierarchy as prefab
from member_prop_motion import append_prop_rotations
from original_before_mod_fixture import require
from prepare_sifac_0540_body_audio import BODY_CAB, BODY_CLIP, NICO_AVATAR, NICO_CAB, SOURCE_DIGESTS, digest, verified_asset


_REFLECT = np.diag([1., 1., -1., 1.])
_WIDTHS = {1: 3, 2: 4, 3: 3}
_FIRST_SOURCE_FRAME = 749


def _resolve(root, path):
    for part in path.split("/"):
        root = prefab._children(root).get(part)
        require(root is not None, "A source spring joint is missing from the mounted Unity prop.")
    return root


def _values(row, names):
    return [row[name] for name in names]


def _local(position, rotation, scale):
    from webtools.core import sifac_actor_motion as actor

    basis = actor._basis(rotation)
    position, scale = np.asarray(position), np.asarray(scale)
    batch = np.broadcast_shapes(basis.shape[:-2], position.shape[:-1], scale.shape[:-1])
    result = np.broadcast_to(np.eye(4), (*batch, 4, 4)).copy()
    result[..., :3, :3] = basis * np.expand_dims(scale, axis=-2)
    result[..., :3, 3] = position
    return result


def native_socket(clip, avatar, path):
    """Sample the exact same dense clip used by the native member Animator."""
    from webtools.core import sifac_actor_motion as actor

    data = clip["m_MuscleClip"]["m_Clip"]["data"]["m_DenseClip"]
    frames, curves = data["m_FrameCount"], data["m_CurveCount"]
    tracks = np.asarray(data["m_SampleArray"], dtype=np.float32).reshape(frames, curves)
    names = dict(avatar["m_TOS"])
    rig = avatar["m_Avatar"]
    rest = {names[index]: pose for index, pose in zip(rig["m_AvatarSkeleton"]["data"]["m_ID"],
                                                       rig["m_AvatarSkeletonPose"]["data"]["m_X"], strict=True)}
    names = {index & 0xFFFFFFFF: name for index, name in names.items()}
    ancestors = [""]
    for part in path.split("/"):
        ancestors.append(f"{ancestors[-1]}/{part}".lstrip("/"))
    width, channels = 0, {name: {} for name in ancestors}
    for binding in clip["m_ClipBindingConstant"]["genericBindings"]:
        attribute, name = binding["attribute"], names.get(binding["path"] & 0xFFFFFFFF)
        require(attribute in _WIDTHS and binding["typeID"] == 4, "The member body contains unsupported dense curve types.")
        end = width + _WIDTHS[attribute]
        if name in channels:
            require(attribute not in channels[name], "A body socket track is duplicated.")
            channels[name][attribute] = tracks[:, width:end]
        width = end
    require(width == curves and all(name in rest for name in ancestors), "The member body does not resolve the native socket.")
    world = np.eye(4)
    for name in ancestors:
        baseline, values = rest[name], channels[name]
        world = world @ _local(values.get(1, _values(baseline["t"], "xyz")),
                               values.get(2, _values(baseline["q"], "xyzw")),
                               values.get(3, _values(baseline["s"], "xyz")))
    world[:, :3, :3] = actor._rotation(world[:, :3, :3])
    return world


def solve_ribbon(clip, avatar, prop, preroll, source_prop, dynamics, socket):
    """Solve prop-local poses from its actual mounted Animator trajectory."""
    from webtools.core import sifac_prop_dynamics as physics

    grip = prefab._tree(prop)
    mount = _local(_values(grip["m_LocalPosition"], "xyz"), _values(grip["m_LocalRotation"], "xyzw"),
                   _values(grip["m_LocalScale"], "xyz"))
    require(np.allclose(mount[:3, :3].T @ mount[:3, :3], np.eye(3), atol=1e-5),
            "The mounted prop must keep its original scale for the ribbon bake.")
    target = native_socket(clip, avatar, socket)
    mounted = _REFLECT @ (target @ mount) @ _REFLECT
    require(np.isfinite(mounted).all(), "The mounted prop driver has non-finite samples.")
    # Continue from the original performance's preroll, registered so its
    # final socket aligns with the fitted SIFAS mount at edit frame zero.
    require(preroll.shape == (_FIRST_SOURCE_FRAME + 1, 4, 4), "The original ribbon preroll has a different grid.")
    driver = np.concatenate((mounted[0] @ np.linalg.inv(preroll[-1]) @ preroll[:-1], mounted))
    baked = physics.bake_ribbon_motion(source_prop, dynamics, driver, first_frame=_FIRST_SOURCE_FRAME)
    rotations = baked.pop("rotationTracks")
    for path in rotations:
        _resolve(prop, path)
    return rotations, baked


def bake(body, avatar, mounted_prop, source_model, source_clip, source_prop, dynamics, profile):
    import UnityPy
    from webtools.core import sifac_prop_dynamics as physics

    asset = verified_asset(body, BODY_CAB)
    native_clip = asset.objects[BODY_CLIP]
    clip = native_clip.read_typetree(check_read=True)
    socket = profile["socket"]
    root_path = socket + "/ElichikaHandProp"
    _, _, _, _, prop_model = prefab._prefab(UnityPy.load(mounted_prop), profile["member"])
    prop = _resolve(prop_model, root_path)
    preroll = physics.sample_socket(source_model, source_clip, socket.rsplit("/", 1)[-1], _FIRST_SOURCE_FRAME + 1)
    rotations, baked = solve_ribbon(clip, avatar, prop, preroll, source_prop, dynamics, socket)
    counts = append_prop_rotations(clip, root_path, rotations, sample_rate=physics.SAMPLE_RATE)
    native_clip.save_typetree(clip)
    saved = asset.parent.save(packer="lz4")
    readback = verified_asset(saved, BODY_CAB).objects[BODY_CLIP].read_typetree(check_read=True)
    require(clip["m_ClipBindingConstant"] == readback["m_ClipBindingConstant"]
            and clip["m_MuscleClip"]["m_Clip"]["data"] == readback["m_MuscleClip"]["m_Clip"]["data"],
            "The rebuilt native body did not preserve the baked prop clip.")
    return saved, rotations, {**baked, **counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("body", "stock-model", "mounted-prop", "motion", "rest", "prop-source", "dynamics", "modtools",
                 "noesis-tools", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--tracks", type=Path, help="Also write private NPZ local rotation rows.")
    args = parser.parse_args()
    require(not args.output.exists() and not args.output.is_symlink()
            and (args.tracks is None or (args.output.resolve() != args.tracks.resolve()
                                        and not args.tracks.exists() and not args.tracks.is_symlink())),
            "Choose fresh private output paths.")
    sys.path[:0] = [str(args.modtools.resolve(strict=True)), str(args.noesis_tools.resolve(strict=True))]
    from sifac_bmarc import parse_bmarc

    profile_path = Path(__file__).resolve().parents[1] / "inputs/fixtures/sifac-0540-prop-input.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    for path, expected in ((args.rest, SOURCE_DIGESTS["rest"]), (args.motion, SOURCE_DIGESTS["motion"]),
                           (args.prop_source, profile["sourceSha256"]), (args.dynamics, profile["dynamicsSha256"]),
                           (args.stock_model, profile["stockMemberSha256"])):
        require(digest(path) == expected, "An original 0540 input does not match its recorded source digest.")
    original = parse_bmarc(args.rest.read_bytes(), args.rest.stem).model
    source_prop = parse_bmarc(args.prop_source.read_bytes(), args.prop_source.stem).model
    source_clip, = parse_bmarc(args.motion.read_bytes(), args.motion.stem).animations
    avatar = verified_asset(args.stock_model.read_bytes(), NICO_CAB).objects[NICO_AVATAR].read_typetree(check_read=True)
    saved, rotations, report = bake(args.body.read_bytes(), avatar, args.mounted_prop.read_bytes(), original, source_clip,
                                    source_prop, args.dynamics.read_bytes(), profile)
    if args.tracks:
        rows = BytesIO()
        np.savez_compressed(rows, paths=np.array(tuple(rotations)), xyzw=np.stack(tuple(rotations.values())),
                            sample_rate=report["sampleRate"])
        with args.tracks.open("xb") as output:
            output.write(rows.getbuffer())
    with args.output.open("xb") as output:
        output.write(saved)
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
