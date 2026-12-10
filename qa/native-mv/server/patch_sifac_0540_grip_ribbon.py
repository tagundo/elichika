"""Recalibrate an installed 0540 megaphone and regenerate its existing ribbon animation."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from zlib import crc32

import numpy as np

import member_prop_hierarchy as prefab
from bake_sifac_0540_prop_ribbon import _FIRST_SOURCE_FRAME, _REFLECT, _resolve, native_socket, solve_ribbon
from member_prop_motion import continuous_prop_rotations, dense_endpoint_values, dense_transform_grid
from original_before_mod_fixture import require
from prepare_sifac_0540_body_audio import (
    BODY_CAB, BODY_CLIP, NICO_AVATAR, NICO_CAB, NOESIS_REVISION, SOURCE_DIGESTS, run, verified_asset,
)


PROFILE = Path(__file__).resolve().parents[1] / "inputs/fixtures/sifac-0540-prop-input.json"


def calibrate_grip(target, source):
    """Find the constant hand-local rotation that reproduces the original accessory direction."""
    from webtools.core import sifac_actor_motion as actor

    reflect = _REFLECT[:3, :3]
    requested = target[:, :3, :3].transpose(0, 2, 1) @ reflect @ source[:, :3, :3] @ reflect
    rotation = actor._rotation(requested.mean(axis=0))
    errors = np.trace(requested.transpose(0, 2, 1) @ rotation, axis1=1, axis2=2)
    max_error = np.degrees(np.arccos(np.clip((errors.min() - 1) / 2, -1., 1.)))
    require(max_error < 0.25, "The original socket needs more than one hand-local grip rotation.")
    return actor._quaternions(rotation[None])[0].astype(np.float32), float(max_error)


def reorient_prop(body_prop, profile, rotation, translation):
    import UnityPy

    bundle = UnityPy.load(body_prop)
    _, _, _, _, member = prefab._prefab(bundle, profile["member"])
    mount = _resolve(member, profile["socket"] + "/ElichikaHandProp")
    tree = prefab._tree(mount)
    tree["m_LocalPosition"] = dict(zip("xyz", translation.tolist(), strict=True))
    tree["m_LocalRotation"] = dict(zip("xyzw", rotation.tolist(), strict=True))
    mount.save_typetree(tree)
    saved = bundle.file.save(packer="lz4")
    prior = UnityPy.load(body_prop).assets[0].objects
    reopened = UnityPy.load(saved).assets[0].objects
    require(prior.keys() == reopened.keys(), "The recalibrated prop changed the bundle object table.")
    for path, original in prior.items():
        fresh = reopened[path]
        if path == mount.path_id:
            previous = original.read_typetree(check_read=True)
            expected = {**previous, "m_LocalPosition": tree["m_LocalPosition"], "m_LocalRotation": tree["m_LocalRotation"]}
            require(fresh.read_typetree(check_read=True) == expected, "Only the megaphone grip may change.")
        else:
            require(fresh.get_raw_data() == original.get_raw_data(), "An unrelated megaphone object changed.")
    return saved, reopened[mount.path_id]


def replace_ribbon_tracks(clip, rotations, root_path):
    dense, bindings, samples = dense_transform_grid(clip, sample_rate=60)
    require(len(rotations) == 19, "The ribbon joint count does not match installed 0540.")
    updated = set()
    for path, quaternions in rotations.items():
        binding = crc32((root_path + "/" + path).encode("utf-8")), 2
        require(binding in bindings and binding not in updated, "An existing ribbon joint binding did not resolve.")
        samples[:, bindings[binding]] = continuous_prop_rotations(quaternions, len(samples))
        updated.add(binding)
    dense["m_SampleArray"] = samples.ravel().tolist()
    clip["m_MuscleClip"]["m_ValueArrayDelta"] = dense_endpoint_values(samples)
    return samples


def recalibrate(body, prop, avatar, source_model, source_motion, source_prop, dynamics, profile, translation):
    from webtools.core import sifac_prop_dynamics as physics

    asset = verified_asset(body, BODY_CAB)
    reader = asset.objects[BODY_CLIP]
    clip = reader.read_typetree(check_read=True)
    binding_table = clip["m_ClipBindingConstant"]
    socket = profile["socket"]
    target = native_socket(clip, avatar, socket)
    source = physics.sample_socket(source_model, source_motion, socket.rsplit("/", 1)[-1],
                                   _FIRST_SOURCE_FRAME + len(target))
    rotation, max_error = calibrate_grip(target, source[_FIRST_SOURCE_FRAME:])
    mounted_prop, mount = reorient_prop(prop, profile, rotation, translation)
    rotations, receipt = solve_ribbon(clip, avatar, mount, source[:_FIRST_SOURCE_FRAME + 1], source_prop, dynamics, socket)
    samples = replace_ribbon_tracks(clip, rotations, socket + "/ElichikaHandProp")
    reader.save_typetree(clip)
    del clip
    body_out = asset.parent.save(packer="lz4")
    reopened = verified_asset(body_out, BODY_CAB)
    require(asset.objects.keys() == reopened.objects.keys()
            and all(obj.get_raw_data() == reopened.objects[key].get_raw_data()
                    for key, obj in asset.objects.items() if key != BODY_CLIP),
            "Unrelated body bundle objects changed.")
    readback = reopened.objects[BODY_CLIP].read_typetree(check_read=True)
    muscle = readback["m_MuscleClip"]
    dense = muscle["m_Clip"]["data"]["m_DenseClip"]
    require(readback["m_ClipBindingConstant"] == binding_table
            and np.array_equal(np.asarray(dense["m_SampleArray"], dtype=np.float32), samples.ravel())
            and muscle["m_ValueArrayDelta"] == dense_endpoint_values(samples), "The body clip did not round trip.")
    receipt.update({"mountRotation": rotation.tolist(), "mountPositionMeters": translation.tolist(),
                    "maxSourceGripAngleErrorDegrees": max_error, "ribbonBindings": len(rotations),
                    "denseCurves": samples.shape[1], "endpointMetadataCurves": samples.shape[1],
                    "inputBodySha256": sha256(body).hexdigest(), "inputPropSha256": sha256(prop).hexdigest(),
                    "outputBodySha256": sha256(body_out).hexdigest(), "outputPropSha256": sha256(mounted_prop).hexdigest()})
    return body_out, mounted_prop, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("body", "stock-model", "mounted-prop", "motion", "rest", "prop-source", "dynamics", "modtools",
                 "noesis-tools", "body-output", "prop-output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--offset-mm", type=float, nargs=3, required=True, help="Mesh-fitted wrist-local translation.")
    args = parser.parse_args()
    os.umask(0o077)
    outputs = (args.body_output, args.prop_output)
    require(outputs[0].resolve() != outputs[1].resolve()
            and all(not path.exists() and not path.is_symlink() for path in outputs), "Choose two new private output files.")
    offset = (np.asarray(args.offset_mm) / 1000).astype(np.float32)
    require(np.isfinite(offset).all(), "Choose finite wrist-local offset coordinates.")
    require(run("Noesis source revision check", ["git", "-C", args.noesis_tools, "rev-parse", "HEAD"], 20)
            == NOESIS_REVISION, "Use the verified Noesis 0540 decoder revision.")
    sys.path[:0] = [str(args.modtools.resolve(strict=True)), str(args.noesis_tools.resolve(strict=True))]
    from sifac_bmarc import parse_bmarc

    profile = json.loads(PROFILE.read_text(encoding="utf-8"))
    pins = ((args.stock_model, profile["stockMemberSha256"]), (args.rest, SOURCE_DIGESTS["rest"]),
            (args.motion, SOURCE_DIGESTS["motion"]), (args.prop_source, profile["sourceSha256"]),
            (args.dynamics, profile["dynamicsSha256"]))
    inputs = [path.read_bytes() for path, _ in pins]
    require(all(sha256(raw).hexdigest() == digest for raw, (_, digest) in zip(inputs, pins, strict=True)),
            "A 0540 model or motion does not match its verified source digest.")
    stock, rest, motion, source_prop, dynamics = inputs
    avatar = verified_asset(stock, NICO_CAB).objects[NICO_AVATAR].read_typetree(check_read=True)
    performer = parse_bmarc(rest, args.rest.stem).model
    dance, = parse_bmarc(motion, args.motion.stem).animations
    accessory = parse_bmarc(source_prop, args.prop_source.stem).model
    body, prop, receipt = recalibrate(args.body.read_bytes(), args.mounted_prop.read_bytes(), avatar, performer, dance,
                                      accessory, dynamics, profile, offset)
    for path, data in zip(outputs, (body, prop), strict=True):
        with path.open("xb") as destination:
            destination.write(data)
    print(json.dumps(receipt, allow_nan=False))


if __name__ == "__main__":
    main()
