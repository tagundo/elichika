"""Share the source cracker tick through the original Unity stage clock."""

from stage_scene_fixture import require
from stage_scene_motion import _number


CLOCK_NODE = "ElichikaCrackerClock"
ROW_SCALE = 8192
MAX_ROWS = ROW_SCALE - 1
RATE = 60
REGISTERED_CUES = (48., 79.2)

_ZERO = {"x": 0., "y": 0., "z": 0.}
_UNIT = {"x": 1., "y": 1., "z": 1.}
_IDENTITY_ROTATION = {**_ZERO, "w": 1.}
_NULL = {"m_FileID": 0, "m_PathID": 0}

# The X column comes from the clock renderer's own unity_ObjectToWorld matrix.
# A unit rest basis has scale 1; positive row IDs are encoded exactly in float.
# The caller must remove the tick scale from X when transforming positions.
CLOCK_GLSL = f"""
int crackerTrajectoryRow(vec3 scaledAxisX, int rowCount) {{
    float row = floor((length(scaledAxisX) - 1.0) * {ROW_SCALE}.0 + 0.5) - 1.0;
    return row >= 0.0 && row < float(rowCount) ? int(row) : -1;
}}
""".encode("ascii")


def _identity(transform):
    return (transform["m_LocalPosition"] == _ZERO and transform["m_LocalScale"] == _UNIT
            and transform["m_LocalRotation"] in (_IDENTITY_ROTATION, {**_ZERO, "w": -1.}))


def validate_cracker_basis(scene, transforms, existing_curves, anchors):
    """Verify the top-level root and the constant source attachment matrices."""
    rig = transforms[""]
    parent = rig["m_Father"]
    require(parent["m_FileID"] == 0 and parent["m_PathID"] in scene.objects,
            "The cracker rig needs its local stage scene root.")
    root = scene.objects[parent["m_PathID"]].read_typetree(check_read=True)
    require(root["m_Father"] == _NULL and _identity(root) and _identity(rig),
            "The cracker clock needs an identity stage scene and rig basis.")

    require(anchors and all(path and path in transforms for path in anchors),
            "Every cracker attachment must resolve to a source stage joint.")
    static = {"", CLOCK_NODE}
    for path in anchors:
        while path:
            static.add(path)
            path = path.rpartition("/")[0]
    require(all(curve["path"] not in static for curve in existing_curves),
            "A cracker attachment, clock node, or their ancestor already has a transform curve.")


def cracker_clock_curve(scene, transforms, existing_curves, anchors, windows, duration, *, table_rows):
    """Encode held trajectory rows for both the editor clip and stock Timeline."""
    from stage_timeline_laser import next_stamp
    from stage_timeline_transforms import f32

    validate_cracker_basis(scene, transforms, existing_curves, anchors)
    clock = transforms.get(CLOCK_NODE)
    require(clock is not None and _identity(clock) and not clock["m_Children"]
            and clock["m_Father"]["m_FileID"] == 0 and clock["m_Father"]["m_PathID"] in scene.objects
            and scene.objects[clock["m_Father"]["m_PathID"]].read_typetree(check_read=True) == transforms[""],
            "The cracker clock renderer must be an identity leaf directly on the stage rig.")
    duration = _number(duration, .000001, 900)
    require(type(table_rows) is int and 0 < table_rows <= MAX_ROWS and isinstance(windows, list)
            and 0 < len(windows) <= 64, "Choose bounded fixed-tick cracker trajectory rows and windows.")
    last_end = 0.
    events = {0.: 1.}
    for window in windows:
        require(isinstance(window, dict) and set(window) == {"start", "end", "firstRow", "rowCount"},
                "Invalid cracker trajectory window fields.")
        start, end = (_number(window[k], 0, duration) for k in ("start", "end"))
        first, count = window["firstRow"], window["rowCount"]
        require(last_end <= start < end and type(first) is int and type(count) is int
                and 0 <= first < first + count <= table_rows,
                "Cracker trajectory windows must be ordered and reference existing rows.")
        end_stamp = next_stamp(end)
        require(next_stamp(start + (count - 1) / RATE) < end_stamp <= next_stamp(start + count / RATE),
                "Cracker trajectory rows do not cover their exact 60 Hz window.")
        for tick in range(count):
            stamp = next_stamp(start + tick / RATE)
            events[stamp] = 1. + (first + tick + 1) / ROW_SCALE
        if end_stamp <= f32(duration):
            events[end_stamp] = 1.
        last_end = end
    keys = [[stamp, value, 0., 0., True] for stamp, value in sorted(events.items())]
    return {"path": CLOCK_NODE, "property": "localScale.x", "keys": keys}


def _run_matches(keys, cursor, first, start):
    """Whether the held rows from ``keys[cursor]`` and the rest key after them are a 60 Hz run from ``start``."""
    from stage_timeline_laser import next_stamp

    rows = first
    while cursor < len(keys) and keys[cursor][1] != 1.:
        if keys[cursor] != [next_stamp(start + (rows - first) / RATE), 1. + (rows + 1) / ROW_SCALE, 0., 0., True]:
            return False
        cursor += 1
        rows += 1
    return (rows > first and cursor < len(keys)
            and keys[cursor] == [next_stamp(start + (rows - first) / RATE), 1., 0., 0., True])


def registered_cracker_clock_receipt(document):
    """Describe only the exact held rows that the registered stock clip writes.

    Each run of held rows must advance one row per 60 Hz tick from one start time and return to rest right after its
    last row. A run that starts at a registered 0540 fixture cue (``REGISTERED_CUES``) reports that time as
    ``startSeconds``; any other run (an engine-song particle cue) reports its first key time as ``startStamp``."""
    import numpy as np

    clocks = [row for row in document["curves"] if row["path"] == CLOCK_NODE]
    if not clocks:
        return None
    require(len(clocks) == 1 and clocks[0]["property"] == "localScale.x",
            "The registered cracker clock needs a single localScale.x lane.")
    keys = clocks[0]["keys"]
    require(keys and keys[0] == [0., 1., 0., 0., True], "The registered cracker clock must start at rest.")
    cursor, rows, cues = 1, 0, []
    while cursor < len(keys):
        first = rows
        while cursor + rows - first < len(keys) and keys[cursor + rows - first][1] != 1.:
            rows += 1
        count = rows - first
        require(count > 0 and cursor + count < len(keys),
                "The registered cracker clock must return to rest at the end of each source cue.")
        stamp = keys[cursor][0]
        registered = [start for start in REGISTERED_CUES if _run_matches(keys, cursor, first, start)]
        if registered:
            cue = {"startSeconds": registered[0]}
        else:
            # Stamp k (and the rest stamp, k = count) is the first float32 at or after start + k / 60, so the start
            # lies in (previous float32 of stamp k - k / 60, stamp k - k / 60] for every k; a start inside all of
            # them must reproduce the run.
            stamps = [keys[cursor + k][0] for k in range(count + 1)]
            low = max(float(np.nextafter(np.float32(value), np.float32(-np.inf))) - k / RATE
                      for k, value in enumerate(stamps))
            high = min(value - k / RATE for k, value in enumerate(stamps))
            require(low < high and _run_matches(keys, cursor, first, (low + high) / 2),
                    "The registered cracker clock must advance one exact row per source tick.")
            cue = {"startStamp": stamp}
        cues.append({**cue, "firstRow": first, "rowCount": count})
        cursor += count + 1
    require(cues and rows <= MAX_ROWS, "The registered cracker clock has unexpected trajectory rows.")
    return {"rowRate": RATE, "rowScale": ROW_SCALE, "trajectoryRows": rows, "cues": cues}
