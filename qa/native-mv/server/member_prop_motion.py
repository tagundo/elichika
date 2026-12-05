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


def append_prop_rotations(tree, prop_root, rotations, *, sample_rate):
    """Append actor-relative Transform bindings to a pure dense Unity clip.

    The resolved prop hierarchy must be present below the same Animator during
    native playback. The caller supplies local XYZW pose for every frame of
    each prop joint, as measured or solved before serialization.
    """
    require(_path(prop_root) and isinstance(rotations, Mapping)
            and 1 <= len(rotations) <= _MAX_PROP_JOINTS,
            "Choose a resolved prop path and one to 64 joint rotation tracks.")
    muscle = tree["m_MuscleClip"]
    packed = muscle["m_Clip"]["data"]
    dense = packed["m_DenseClip"]
    binding_table = tree["m_ClipBindingConstant"]
    bindings = binding_table["genericBindings"]
    frames, curves = dense["m_FrameCount"], dense["m_CurveCount"]
    samples, deltas = dense["m_SampleArray"], muscle["m_ValueArrayDelta"]
    added_curves = 4 * len(rotations)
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
    require(all(b["typeID"] == 4 and b["attribute"] in _WIDTH and not b["customType"]
                and not b["isPPtrCurve"] and not b["script"]["m_PathID"] for b in bindings)
            and sum(_WIDTH[b["attribute"]] for b in bindings) == curves
            and len({(b["path"] & 0xFFFFFFFF, b["attribute"]) for b in bindings}) == len(bindings),
            "Existing member Transform bindings do not match the dense lanes.")

    claimed = {binding["path"] & 0xFFFFFFFF for binding in bindings}
    new_bindings, new_deltas = [], []
    all_samples = np.empty((frames, curves + added_curves), dtype=np.float32)
    all_samples[:, :curves] = np.asarray(samples, dtype=np.float32).reshape(frames, curves)
    require(np.isfinite(all_samples[:, :curves]).all(), "Existing member samples are not finite.")
    for index, (joint, values) in enumerate(rotations.items()):
        require(_path(joint), "A prop rotation target has an invalid relative joint path.")
        path = crc32((prop_root + "/" + joint).encode("utf-8"))
        require(path != 0 and path not in claimed, "A prop rotation target collides with a Transform binding.")
        claimed.add(path)
        xyzw = np.array(values, dtype=np.float32, copy=True)
        require(xyzw.shape == (frames, 4) and np.isfinite(xyzw).all()
                and np.allclose(np.linalg.norm(xyzw, axis=1), 1.0, rtol=0, atol=1e-4),
                "A prop rotation track needs one finite unit quaternion per dense frame.")
        # q and -q encode the same orientation, but consecutive DenseClip
        # samples must use the same hemisphere to interpolate through it.
        switches = (xyzw[1:] * xyzw[:-1]).sum(axis=1) < 0
        xyzw[1:] *= np.where(np.cumsum(switches) % 2, -1.0, 1.0)[:, None]
        start = curves + index * 4
        all_samples[:, start:start + 4] = xyzw
        new_bindings.append({"path": path, "attribute": 2, "script": {"m_FileID": 0, "m_PathID": 0},
                             "typeID": 4, "customType": 0, "isPPtrCurve": 0})
        new_deltas.extend({"m_Start": float(low), "m_Stop": float(high)}
                          for low, high in zip(xyzw.min(axis=0), xyzw.max(axis=0), strict=True))

    dense["m_SampleArray"] = all_samples.ravel().tolist()
    dense["m_CurveCount"] = curves + added_curves
    muscle["m_ValueArrayDelta"] = deltas + new_deltas
    binding_table["genericBindings"] = bindings + new_bindings
    tree["m_MuscleClipSize"] += added_curves * (frames * 4 + 8)
    return {"frames": frames, "sampleRate": sample_rate, "rotationBindings": len(new_bindings)}
