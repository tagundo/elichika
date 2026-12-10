"""Add already sampled prop-local rotations to a native member DenseClip."""

from collections.abc import Mapping
from zlib import crc32

import numpy as np

from original_before_mod_fixture import require


_WIDTH = {1: 3, 2: 4, 3: 3}  # Local position, quaternion, scale.
_MAX_CURVES = 1024
_MAX_FRAMES = 60 * 360
_MAX_PROP_JOINTS = 64


def _path(value):
    return (isinstance(value, str) and 0 < len(value) <= 1024 and "\x00" not in value
            and all(part not in ("", ".", "..") for part in value.split("/")))


def dense_endpoint_values(samples):
    """Build Unity's m_ValueArrayDelta in dense binding order."""
    return [{"m_Start": float(first), "m_Stop": float(last)}
            for first, last in zip(samples[0], samples[-1], strict=True)]


def dense_transform_grid(tree, *, sample_rate, added_curves=0):
    """Read the uniform sample grid and its actor-relative Transform lanes."""
    muscle = tree["m_MuscleClip"]
    packed = muscle["m_Clip"]["data"]
    dense = packed["m_DenseClip"]
    binding_table = tree["m_ClipBindingConstant"]
    bindings = binding_table["genericBindings"]
    frames, curves = dense["m_FrameCount"], dense["m_CurveCount"]
    samples, deltas = dense["m_SampleArray"], muscle["m_ValueArrayDelta"]
    require(type(frames) is int and 2 <= frames <= _MAX_FRAMES
            and type(curves) is int and 1 <= curves <= _MAX_CURVES - added_curves
            and dense["m_BeginTime"] == muscle["m_StartTime"] == 0
            and dense["m_SampleRate"] == tree["m_SampleRate"] == sample_rate
            and 1 <= sample_rate <= 120
            and not tree["m_Legacy"] and not tree["m_Compressed"]
            and not packed["m_StreamedClip"]["curveCount"] and not packed["m_StreamedClip"]["data"]
            and not packed["m_ConstantClip"]["data"] and not binding_table["pptrCurveMapping"]
            and not muscle["m_ValueArrayReferencePose"] and len(samples) == frames * curves
            and len(deltas) == curves and len(bindings) <= curves,
            "The member clip is outside the supported pure-dense sample grid.")
    lanes = {}
    offset = 0
    for binding in bindings:
        attribute = binding["attribute"]
        key = binding["path"] & 0xFFFFFFFF, attribute
        require(binding["typeID"] == 4 and attribute in _WIDTH and key not in lanes
                and not binding["customType"] and not binding["isPPtrCurve"] and not binding["script"]["m_PathID"],
                "An existing member Transform binding is duplicate or unsupported.")
        end = offset + _WIDTH[attribute]
        lanes[key] = slice(offset, end)
        offset = end
    require(offset == curves, "Existing member Transform bindings do not match the dense lanes.")
    samples = np.asarray(samples, dtype=np.float32).reshape(frames, curves)
    require(np.isfinite(samples).all(), "Existing member samples are not finite.")
    return dense, lanes, samples


def continuous_prop_rotations(values, frames):
    """Normalize the representation so adjacent XYZW samples interpolate correctly."""
    xyzw = np.array(values, dtype=np.float32, copy=True)
    require(xyzw.shape == (frames, 4) and np.isfinite(xyzw).all()
            and np.allclose(np.linalg.norm(xyzw, axis=1), 1.0, rtol=0, atol=1e-4),
            "A prop rotation track needs one finite unit quaternion per dense frame.")
    switches = (xyzw[1:] * xyzw[:-1]).sum(axis=1) < 0
    xyzw[1:] *= np.where(np.cumsum(switches) % 2, -1.0, 1.0)[:, None]
    return xyzw


def append_prop_rotations(tree, prop_root, rotations, *, sample_rate):
    """Append sampled prop-local Transform rotations below the same Animator."""
    require(_path(prop_root) and isinstance(rotations, Mapping)
            and 1 <= len(rotations) <= _MAX_PROP_JOINTS,
            "Choose a resolved prop path and one to 64 joint rotation tracks.")
    added_curves = 4 * len(rotations)
    dense, lanes, samples = dense_transform_grid(tree, sample_rate=sample_rate, added_curves=added_curves)
    frames, curves = samples.shape
    claimed = {path for path, _ in lanes}
    new_bindings, new_deltas = [], []
    all_samples = np.empty((frames, curves + added_curves), dtype=np.float32)
    all_samples[:, :curves] = samples
    for index, (joint, values) in enumerate(rotations.items()):
        require(_path(joint), "A prop rotation target has an invalid relative joint path.")
        path = crc32((prop_root + "/" + joint).encode("utf-8"))
        require(path != 0 and path not in claimed, "A prop rotation target collides with a Transform binding.")
        claimed.add(path)
        xyzw = continuous_prop_rotations(values, frames)
        start = curves + index * 4
        all_samples[:, start:start + 4] = xyzw
        new_bindings.append({"path": path, "attribute": 2, "script": {"m_FileID": 0, "m_PathID": 0},
                             "typeID": 4, "customType": 0, "isPPtrCurve": 0})
        new_deltas.extend(dense_endpoint_values(xyzw))

    dense["m_SampleArray"] = all_samples.ravel().tolist()
    dense["m_CurveCount"] = curves + added_curves
    muscle = tree["m_MuscleClip"]
    binding_table = tree["m_ClipBindingConstant"]
    muscle["m_ValueArrayDelta"] = muscle["m_ValueArrayDelta"] + new_deltas
    binding_table["genericBindings"] = binding_table["genericBindings"] + new_bindings
    tree["m_MuscleClipSize"] += added_curves * (frames * 4 + 8)
    return {"frames": frames, "sampleRate": sample_rate, "rotationBindings": len(new_bindings)}
