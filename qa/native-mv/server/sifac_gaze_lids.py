"""Compose bilateral eyelid closure with the native gaze mix on the same timeline."""

from bisect import bisect_right
from struct import pack, unpack

# LiveMemberEyeContact writes iris and eyelid poses above the eye layer.
# Leave a wink and partially authored expressions alone. Do not change the
# source eyelid curves or narrow the visible eye's time to look at a target.
RULE = "gaze-lids/1: attenuate gaze during bilateral closure, retaining the target and outgoing transition"


def sample(keys, t):
    i = bisect_right(keys, t, key=lambda k: k[0])
    if i == 0 or i == len(keys):
        return keys[0 if not i else -1][1]
    a, b = keys[i - 1], keys[i]
    return a[1] + (b[1] - a[1]) * ((t - a[0]) / (b[0] - a[0]))


def _seconds(keys, start, span):
    return [(start + t * span, y) for t, y in keys]


def _combine(cue, lids):
    start, end = cue["start"], cue["stop"]
    masks = [row for row in lids if row[0][0] < end and row[-1][0] > start]
    if not masks:
        return cue
    timing = cue.get("timing", {})
    incoming = timing.get("blendIn", -1.0)
    if incoming < 0:
        incoming = timing.get("easeIn", 0.0)
    ramp = _seconds(cue["mixInCurve"], start, incoming) if incoming else []
    # Sample original breakpoints and intersections with the clip boundaries.
    # Store unique single-precision times so a near-coincident key cannot
    # turn into a zero-duration segment in the Unity curve.
    points = {start, end}
    for row in [*masks, ramp]:
        points.update(x for x, _ in row if start < x < end)
    values = {}
    for t in sorted(points):
        close = max((sample(row, t) for row in masks if row[0][0] <= t <= row[-1][0]), default=0.0)
        amount = (sample(ramp, t) if ramp else 1.0) * (1.0 - min(1.0, max(0.0, close)))
        x = unpack("<f", pack("<f", (t - start) / (end - start)))[0]
        values[x] = amount
    curve = []
    for x, y in values.items():
        if len(curve) >= 2 and curve[-1][1] == curve[-2][1] == y:
            curve.pop()
        curve.append([x, y])
    return {**cue, "timing": {**timing, "easeIn": 0.0, "blendIn": end - start}, "mixInCurve": curve}


def protect(eye, gaze):
    lids = [
        _seconds(cue["curve"], cue["start"], cue["stop"] - cue["start"])
        for cue in eye
        if cue.get("index", 1) in (1, 5, 19) and cue["weight"] == 1.0 and max(y for _, y in cue["curve"]) >= 1.0
    ]
    return [_combine(cue, lids) for cue in gaze] if lids else gaze
