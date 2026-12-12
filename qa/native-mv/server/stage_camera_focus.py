"""Bake the source camera listener into the Android Near and Far control transforms."""

from hashlib import sha256
from itertools import pairwise
from math import floor, isfinite, radians
from pathlib import Path
from struct import unpack_from

from sifac_stage_diffusion import DEPTH_MARKER

# sifac_stage_dof_schedule.read_camera_env_p(camera_env_datas.bin), GL inventory
# 901227e649a77ed269a5e83c34e9385b3415444693eae9c8eef986d5ff690d07
ENV_P = (20.0, 8.0, 0.7, 0.7, 1.0, 5.0, -1.0, 0.7, 0.7, 1.0, 5.0, -1.0)
FPS = 60


def safe_ranges(values, enabled):
    """A negative near end is wholly behind the camera. Collapse that ramp to zero strength."""
    if len(values) != 6 or not all(isfinite(x) for x in values):
        raise ValueError("Non-finite camera depth range")

    def ramp(a, b, strength):
        a, b = max(0.0, min(10000.0, float(a))), max(0.0, min(10000.0, float(b)))
        b = max(a, b)
        return [a, b, min(1.0, max(0.0, float(strength))) if enabled and b - a >= 0.0002 else 0.0]

    near, far = ramp(*values[:3]), ramp(*values[3:])
    if near[2] and far[2] and near[1] > far[0]:
        near = ramp(near[0], far[0], near[2])
    return near + far


def controls(rows, cuts, scale=1.0):
    """A shared time grid preserves the ordering of the near / far endpoints during interpolation."""
    # Intersect legal slope intervals across all six channels. Each kept sample is a source row.
    tolerances = [0.005 * scale, 0.005 * scale, 0.002 * scale] * 2
    keep = [0]
    holds = set()
    begin = 0
    while begin + 1 < len(rows):
        low, high = [-float("inf")] * 6, [float("inf")] * 6
        for k in range(begin + 1, len(rows)):
            slopes = [(x - y) / (k - begin) for x, y in zip(rows[k], rows[begin])]
            if k in cuts or any(a > b or a < c for a, b, c in zip(slopes, high, low)):
                k = max(begin + 1, k - 1)
                break
            for i, d in enumerate(slopes):
                bound = tolerances[i] / (k - begin)
                low[i] = max(low[i], d - bound)
                high[i] = min(high[i], d + bound)
        if k in cuts:
            holds.add(begin)
        keep.append(k)
        begin = k
    curves = []
    for i in range(6):
        keys = [[k / FPS, rows[k][i], 0.0, 0.0, k in holds] for k in keep]
        for a, b in pairwise(keys):
            if not a[4]:
                a[3] = b[2] = (b[1] - a[1]) / (b[0] - a[0])
        curves.append(
            {
                "path": DEPTH_MARKER + ("/Near" if i < 3 else "/Far"),
                "property": "localPosition." + "xyz"[i % 3],
                "keys": keys,
            }
        )
    return curves


def schedule(bscam, scene, start, duration, defaults):
    from webtools.core import mv_studio_sifac_camera as camera
    from webtools.core import sifac_stage_dof_schedule as listener
    from webtools.core.sifac_stage_source import decoder_modules

    bscam = Path(bscam)
    rig = bscam.with_suffix(".bmarc")
    if not rig.is_file() or not scene.is_file():
        return None
    _, archive, _, _ = decoder_modules()
    raw, source = rig.read_bytes(), bscam.read_bytes()
    cam = archive.parse_bscam(source, bscam.stem).camera
    parsed = archive.parse_bmarc(raw, bscam.stem)
    (take,) = parsed.animations
    (track,) = [t for t in take.tracks if t.bone_name == "Camera_Interest"]
    (bone,) = [b for b in parsed.model.bones if b.name == "Camera_Interest"]
    (root,) = [b for b in parsed.model.bones if b.index == bone.parent_index]
    if root.parent_index >= 0 or root.name != "bml_axisNode" or take.fps != FPS or cam.fps != FPS:
        raise ValueError("Unsupported camera interest hierarchy or clock")

    def channel(keys, base, holds, convert):
        return camera._channel(keys, base, holds, len(keys), max(cam.end_frame, take.end_frame), convert)

    pos = channel(cam.translation, cam.base_pos, cam.translation_holds, list)
    lens = channel(cam.fov, cam.base_fov, cam.fov_holds, lambda v: [radians(v)])
    orientation = channel(cam.rotation, cam.base_rot, cam.rotation_holds, list)
    target = channel(track.translation, None, (), lambda v: list(root.world_matrix.transform_point(v)))
    timeline = listener.read_timeline_player(scene.read_bytes())
    # Keep the event positions and one-shot state of untraced camera-controller calls.
    # The depth listener ignores op 100. Record each substitution in the receipt.
    unsupported = []
    for t in timeline.tracks:
        for e in t.entries:
            if e.opcode in (130, 131) and not e.end:
                unsupported.append({"opcode": e.opcode, "frame": e.frame})
                e.opcode = 100
    members = {
        unpack_from("<I", e.payload)[0] for t in timeline.tracks for e in t.entries if not e.end and e.opcode == 106
    }

    def inputs(_, time):
        interest = target.sample(time, camera._linear)
        return listener.FrameInputs(
            pos.sample(time, camera._linear),
            lens.sample(time, camera._linear)[0],
            interest,
            {member: interest for member in members},
        )

    records = listener.simulate(
        timeline,
        defaults=defaults["near"][:3] + defaults["far"][:3],
        init_time=start,
        camera_times=listener.camera_clock(floor(duration * FPS), lead=start),
        env_p=ENV_P,
        inputs=inputs,
    )
    rows = [safe_ranges(r.params, r.enable) for r in records]
    cuts = {k - start for k in pos.cut_frames() | lens.cut_frames() | orientation.cut_frames()}
    cuts.update(
        i
        for i, (a, b) in enumerate(pairwise(rows), 1)
        if max(abs(a[k] - b[k]) for k in range(6)) > 1
        or any(abs(a[k] - b[k]) > 0.2 for k in (2, 5))
        or any((a[k] > 0) != (b[k] > 0) for k in (2, 5))
    )
    meta = {
        "rig": rig.name,
        "rigSha256": sha256(raw).hexdigest(),
        "cameraSha256": sha256(source).hexdigest(),
        "scene": scene.name,
        "startFrame": start,
        "frames": len(rows),
        "source": "BTLB listener, BSCAM vertical FOV and BMARC Camera_Interest at 60 Hz",
        "clampedFrames": sum(any(x != y for x, y in zip(a.params, b)) for a, b in zip(records, rows)),
        "initial": rows[0],
        "unsupported": unsupported,
        "memberInterestProxy": sorted(members),
        "focusChanges": sum(a != b for a, b in pairwise(rows)),
    }
    return rows, cuts, meta
