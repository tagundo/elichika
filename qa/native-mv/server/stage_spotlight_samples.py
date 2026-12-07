"""Sample source spotlight poses for stage-surface illumination."""

from math import cos, isfinite

import numpy as np

from stage_scene_fixture import require
from stage_timeline_transforms import scalar_segments


_TRANSFORM_FIELDS = (
    ("localPosition", "translation", (0., 0., 0.)),
    ("localRotation", "rotation", (0., 0., 0., 1.)),
    ("localScale", "scale", (1., 1., 1.)),
)


def _sample_curve(keys, times):
    segments = np.asarray([(stamp, *coefficients) for stamp, coefficients in scalar_segments(keys)], dtype=np.float32)
    indices = np.maximum(0, np.searchsorted(segments[:, 0], times, side="right") - 1)
    starts, a, b, c, d = segments[indices].T
    elapsed = np.maximum(0., times - starts)
    return ((a * elapsed + b) * elapsed + c) * elapsed + d


def sample_stage_transforms(nodes, curves, paths, times):
    """Read world matrices relative to the rigid SIFAC stage root."""
    paths = tuple(paths)
    times = np.asarray(times, dtype=np.float32)
    require(times.ndim == 1 and times.size > 0 and np.isfinite(times).all(),
            "Choose finite native stage sample times.")
    lookup, by_index = {}, []
    for index, node in enumerate(nodes):
        parent = node["parent"]
        require(parent is None or 0 <= parent < index, "Stage joints must follow their parents.")
        path = node["name"] if parent is None else by_index[parent] + "/" + node["name"]
        require(path not in lookup, "The spotlight motion has an ambiguous attachment.")
        by_index.append(path)
        lookup[path] = index
    needed = set(paths)
    require(needed <= lookup.keys(), "A spotlight attachment is missing from the stage.")
    for path in paths:
        while "/" in path:
            path = path.rsplit("/", 1)[0]
            needed.add(path)

    keys = {(curve["path"], curve["property"]): curve["keys"] for curve in curves if curve["path"] in needed}
    world = {}
    for path in by_index:
        if path not in needed:
            continue
        node = nodes[lookup[path]]
        translation, rotation, scale = (
            np.column_stack([_sample_curve(keys[path, field + "." + axis], times)
                             if (path, field + "." + axis) in keys else np.full(times.size, value, dtype=np.float32)
                             for axis, value in zip("xyzw", node.get(name, rest))])
            for field, name, rest in _TRANSFORM_FIELDS
        )
        rotation_length = np.linalg.norm(rotation, axis=1, keepdims=True)
        require((rotation_length > 0).all(), "A spotlight attachment has an invalid sampled rotation.")
        rotation /= rotation_length
        basis = np.eye(3, dtype=np.float32)
        doubled_cross = 2. * np.cross(rotation[:, None, :3], basis)
        rotated = basis + rotation[:, None, 3:] * doubled_cross + np.cross(rotation[:, None, :3], doubled_cross)
        local = np.broadcast_to(np.eye(4, dtype=np.float32), (times.size, 4, 4)).copy()
        local[:, :3, :3] = (rotated * scale[:, :, None]).transpose(0, 2, 1)
        local[:, :3, 3] = translation
        parent = node["parent"]
        world[path] = local if parent is None else world[by_index[parent]] @ local
    return {path: world[path] for path in paths}


def sample_spotlight_rows(nodes, curves, shaft_inputs, times, duration):
    """Return source light profiles and a float32 RGBA row per playback time.

    Each emitter occupies two adjacent RGBA texels. The first stores origin
    XYZ and active state. The second stores its unit forward XYZ and radius.
    """
    from stage_timeline_shafts import activation_windows

    times = np.asarray(times, dtype=np.float32)
    require(isfinite(duration) and duration > 0 and (times >= 0).all() and (times <= np.float32(duration)).all(),
            "Spotlight sample times must be inside playback duration.")
    emitters = shaft_inputs["emitters"]
    gates = {gate["materialIndex"]: gate["settings"] for gate in shaft_inputs["materialGates"]}
    paths = [row["path"].rsplit("/", 1)[0] for row in emitters]
    require(len(paths) == len(set(paths)) and paths, "Choose distinct source spotlight emitters.")
    matrices = sample_stage_transforms(nodes, curves, paths, times)
    samples = np.zeros((times.size, len(paths) * 2, 4), dtype=np.float32)
    profiles = []
    for index, (emitter, path) in enumerate(zip(emitters, paths)):
        settings = gates[emitter["materialIndex"]]
        shaft = settings["shaft"]
        world = matrices[path]
        axis = world[:, :3, :3] @ np.asarray(shaft["axis"], dtype=np.float32)
        length = np.linalg.norm(axis, axis=1, keepdims=True)
        require((length > 0).all(), "A spotlight attachment has an invalid sampled direction.")
        changes = activation_windows(settings["alphaIntervals"], duration)
        stamps, values = map(np.asarray, zip(*changes))
        active = values[np.maximum(0, np.searchsorted(stamps, times, side="right") - 1)]
        radius = shaft.get("lightRadius", 0.)
        samples[:, index * 2, :3] = world[:, :3, 3]
        samples[:, index * 2, 3] = active
        samples[:, index * 2 + 1, :3] = axis / length
        samples[:, index * 2 + 1, 3] = radius
        profiles.append({"path": path, "rgb": list(settings["baseLightRgba"][:3]),
                         "intensity": settings["baseLightIntensity"],
                         "coneCos": [cos(angle) for angle in (shaft["innerHalfAngle"], shaft["outerHalfAngle"])],
                         "radialCoefficients": list(shaft["radialCoefficients"])})
    return profiles, samples


def spotlight_clock_times(shaft_inputs, duration, *, rate=60):
    """Use a fixed sample grid and retain every source activation boundary."""
    from stage_timeline_shafts import activation_windows

    require(type(rate) is int and rate > 0 and isfinite(duration) and duration > 0,
            "Choose a finite spotlight clock and positive sample rate.")
    timestamps = np.arange(int(duration * rate) + 1, dtype=np.float64) / rate
    boundaries = [stamp for gate in shaft_inputs["materialGates"]
                  for stamp, _ in activation_windows(gate["settings"]["alphaIntervals"], duration)]
    return np.unique(np.concatenate((timestamps, boundaries, [duration])).astype(np.float32))


def spotlight_diffuse(profile, row, positions, normals):
    """Evaluate the source deferred Lambert term before applying surface albedo."""
    origin, axis = row
    points, normals = np.asarray(positions), np.asarray(normals)
    delta = origin[:3] - points
    distance = np.linalg.norm(delta, axis=-1)
    to_light = delta / np.maximum(distance[..., None], .0001)
    inner, outer = profile["coneCos"]
    cone = np.clip((-to_light @ axis[:3] - outer) / (inner - outer), 0., 1.) if inner > outer else 1.
    power, gain, bias = profile["radialCoefficients"]
    radial = np.clip(np.maximum(distance, .0001) ** power * gain + bias, 0., 1.)
    incidence = np.maximum(0., np.sum(normals * to_light, axis=-1))
    weight = origin[3] * profile["intensity"] * incidence * cone * radial
    return weight[..., None] * np.asarray(profile["rgb"])
