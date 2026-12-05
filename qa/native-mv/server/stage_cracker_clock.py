"""Share the source cracker tick through the original Unity stage clock."""

from stage_scene_fixture import require
from stage_scene_motion import _number


CLOCK_NODE = "ElichikaCrackerClock"
ROW_SCALE = 8192
MAX_ROWS = ROW_SCALE - 1
RATE = 60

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
