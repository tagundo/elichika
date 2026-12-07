"""Turn the two original 0540 stage bursts into fixed-tick trajectory rows."""

import math

import numpy as np

from stage_cracker_clock import RATE
from stage_cracker_scene import SLOTS, add_cracker_geometry
from stage_scene_fixture import require


_REFLECT_Z = np.diag([1., 1., -1., 1.])
_ANCHORS = ("locate_ef_Fireflower013", "locate_ef_Fireflower014")


def _basis(node):
    x, y, z, w = node.get("rotation", (0., 0., 0., 1.))
    scale = node.get("scale", (1., 1., 1.))
    rotation = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ])
    matrix = np.eye(4)
    matrix[:3, :3] = rotation * scale
    matrix[:3, 3] = node.get("translation", (0., 0., 0.))
    return matrix


def _source_anchors(stage):
    from webtools.core.sifac_stage_particle_motion import CrackerAnchor

    matrices, paths, anchors = [], [], {}
    for node in stage["hierarchy"]["nodes"]:
        parent, name = node["parent"], node["name"]
        local = _basis(node)
        parent_matrix = np.eye(4) if parent is None else matrices[parent]
        matrices.append(parent_matrix @ local)
        paths.append(name if parent is None else paths[parent] + "/" + name)
        if name in _ANCHORS:
            require(name not in anchors, "The source cracker attachment identity is ambiguous.")
            source = _REFLECT_Z @ matrices[-1] @ _REFLECT_Z
            basis = source[:3, :3]
            require(np.allclose(basis.T @ basis, np.eye(3), atol=1e-5, rtol=0)
                    and np.linalg.det(basis) > 0 and np.isfinite(source).all(),
                    "The source cracker attachment must have a rigid frame.")
            anchors[name] = (paths[-1], CrackerAnchor(tuple(source[:3, 3]), *map(tuple, basis.T)))
    require(set(anchors) == set(_ANCHORS), "The stage is missing an original cracker attachment.")
    return [anchors[name] for name in _ANCHORS]


def _rows(emitters):
    particles = [(particle, emitter) for emitter in emitters for particle in emitter.particles]
    require(len(particles) == SLOTS, "The two source cracker anchors have an unexpected particle count.")
    count = max(len(particle.samples) for particle, _ in particles)
    rows = np.zeros((count, SLOTS * 2, 4), dtype=np.float32)
    for slot, (particle, emitter) in enumerate(particles):
        for tick, sample in enumerate(particle.samples):
            x, y, z = sample.position
            rows[tick, slot * 2] = (x, y, -z, sample.alpha)
            rows[tick, slot * 2 + 1] = (math.cos(sample.roll_radians), math.sin(sample.roll_radians),
                                        emitter.atlas_frames[tick], 1.)
    return rows, [emitter.tint for _, emitter in particles]


def prepare_cracker_stage(stage, cue_lanes, efx, atlas_btx, duration, *, seed=540):
    from webtools.core import sifac_stage_source
    from webtools.core.sifac_stage_particle_motion import compile_registered_cracker_motion

    cues = [event for lane in cue_lanes if lane["label"] == "fireFlowerF" for event in lane["events"]
            if event["values"]["gimmickGroup"] == 5 and event["values"]["sourceCueKind"] == 4]
    require(len(cues) == 2 and all(event["stageSourceCue"]["attachment"] == "locate_ef_Fireflower01" for event in cues),
            "The stage does not contain the two supported ordinary cracker cues.")
    anchors = _source_anchors(stage)
    windows, tables, tints, offset = [], [], None, 0
    for index, cue in enumerate(cues):
        emitters = [emitter for side, (_, anchor) in enumerate(anchors)
                    for emitter in compile_registered_cracker_motion(efx, anchor, seed=seed + index * 65536 + side)]
        rows, colors = _rows(emitters)
        require(tints is None or colors == tints, "Source cracker slot tint changed between cues.")
        tints = colors
        start = cue["start"]
        end = start + len(rows) / RATE
        require(end <= min(duration, start + cue["duration"]),
                "The source cracker particles exceed their original cue window.")
        windows.append({"start": start, "end": end, "firstRow": offset, "rowCount": len(rows)})
        tables.append(rows)
        offset += len(rows)

    _, _, decoder, _ = sifac_stage_source.decoder_modules()
    atlas = decoder.decode_btx(atlas_btx)
    require(atlas.name == "ef_00_kamihubuki01_alp" and atlas.width == atlas.height == 256,
            "The cracker atlas is different from its original stage input.")
    expanded, payload = add_cracker_geometry(stage, np.concatenate(tables), atlas.rgba, tints)
    # The retail BTX uploader sets numeric type UNORM for this source BC7 atlas.
    return expanded, {**payload, "anchors": [path for path, _ in anchors], "windows": windows, "atlasColorSpace": 0}
