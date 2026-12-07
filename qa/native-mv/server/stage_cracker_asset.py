"""Compile one registered source cracker asset at its authored stage attachments."""

from hashlib import sha256
import math
from struct import unpack_from

import numpy as np

from stage_cracker_clock import RATE
from stage_cracker_scene import add_cracker_geometry
from stage_scene_fixture import require


_REFLECT_Z = np.diag([1., 1., -1., 1.])
CRACKER_RESOURCE_INDEX = 5
_CRACKER_EFFECT = "ef_005_cracker"
_PALETTE_SECTION = "s_imageColorParticleEmission"
_MAX_EFFECT_BYTES = 1024 * 1024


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


def _source_anchors(stage, prefix):
    from webtools.core.sifac_stage_particle_motion import CrackerAnchor

    require(isinstance(prefix, str) and prefix, "The source cracker descriptor has no attachment prefix.")
    matrices, paths, anchors = [], [], {}
    for node in stage["hierarchy"]["nodes"]:
        parent, name = node["parent"], node["name"]
        local = _basis(node)
        parent_matrix = np.eye(4) if parent is None else matrices[parent]
        matrices.append(parent_matrix @ local)
        paths.append(name if parent is None else paths[parent] + "/" + name)
        if name.startswith(prefix):
            require(name not in anchors, "The source cracker attachment identity is ambiguous.")
            source = _REFLECT_Z @ matrices[-1] @ _REFLECT_Z
            basis = source[:3, :3]
            require(np.allclose(basis.T @ basis, np.eye(3), atol=1e-5, rtol=0)
                    and np.linalg.det(basis) > 0 and np.isfinite(source).all(),
                    "The source cracker attachment must have a rigid frame.")
            anchors[name] = (paths[-1], CrackerAnchor(tuple(source[:3, 3]), *map(tuple, basis.T)))
    source_nodes = [name for name in stage["sourceNodeOrder"] if name.startswith(prefix)]
    require(source_nodes and len(source_nodes) == len(anchors) and set(source_nodes) == anchors.keys(),
            "The cracker attachments do not resolve in the original model node table.")
    return [anchors[name] for name in source_nodes]


def _rows(emitters, slots, palette):
    particles = [(particle, emitter) for emitter in emitters for particle in emitter.particles]
    require(len(particles) == slots, "The source cracker anchors have an unexpected particle count.")
    count = max(len(particle.samples) for particle, _ in particles)
    rows = np.zeros((count, slots * 2, 4), dtype=np.float32)
    for slot, (particle, emitter) in enumerate(particles):
        for tick, sample in enumerate(particle.samples):
            x, y, z = sample.position
            rows[tick, slot * 2] = (x, y, -z, sample.alpha)
            rows[tick, slot * 2 + 1] = (math.cos(sample.roll_radians), math.sin(sample.roll_radians),
                                        emitter.atlas_frames[tick], 1.)
    return rows, [tuple(channel * multiplier for channel, multiplier in zip(emitter.tint, palette))
                  for _, emitter in particles]


def _asset(efx, read_texture):
    from webtools.core import sifac_stage_efx, sifac_stage_source

    definition = sifac_stage_efx.read_registered_cracker(efx)
    active_textures = {definition["textures"][row["textureIndex"]] for row in definition["emitters"]}
    require(len(active_textures) == 1 and definition["ticksPerSecond"] == RATE,
            "The registered cracker renderer needs a single atlas and a 60 Hz effect.")
    require(all(math.isclose(size[0], .04, abs_tol=1e-8) and math.isclose(size[1], .06, abs_tol=1e-8)
                for size in (row["billboard"]["size"] for row in definition["emitters"])),
            "The source cracker has unsupported billboard dimensions.")
    name, = active_textures
    atlas_btx = read_texture(name)
    require(atlas_btx.startswith(b"btx\0") and atlas_btx[0x10:0x11] == b"\x0d",
            "The source cracker requires its BC7 BTX atlas.")
    _, _, decoder, _ = sifac_stage_source.decoder_modules()
    atlas = decoder.decode_btx(atlas_btx)
    require(atlas.name == name and not atlas.cube and atlas.width == atlas.height == 256,
            "The decoded BTX does not match the texture referenced by the source cracker.")
    return definition, atlas, {
        "effectIndex": CRACKER_RESOURCE_INDEX,
        "effectSha256": sha256(efx).hexdigest(),
        "texture": name,
        "atlasSha256": sha256(atlas_btx).hexdigest(),
        "particlesPerAnchor": sum(row["count"] for row in definition["emitters"]),
    }


def _palette(selector, character_params):
    from webtools.core.sifac_stage_lighting import _sections

    if selector == 0:
        return (1., 1., 1., 1.)
    require(selector == 1, "The source cracker requests an unsupported particle palette selector.")
    require(isinstance(character_params, bytes), "The source particle color table is required.")
    section = _sections(character_params, (_PALETTE_SECTION,)).get(_PALETTE_SECTION)
    require(section is not None and len(section) == 23 * 16, "The source particle color table is invalid.")
    # The ordinary show initializes its particle color controller at index zero.
    return unpack_from("<4f", section)


def cracker_cues(cue_lanes):
    """Select scheduled source commands by the registry slot in the GMK."""
    cues = []
    for lane in cue_lanes:
        for event in lane["events"]:
            source = event["stageSourceCue"]
            effect = source.get("particleEffect", {})
            if source["kind"] == 4 and effect.get("resourceIndex") == CRACKER_RESOURCE_INDEX:
                cues.append(event)
    return sorted(cues, key=lambda event: (event["start"], event["values"]["sourceCueOrder"]))


def read_cracker_effect(directory):
    from webtools.core import sifac_stage_source

    efx = directory / (_CRACKER_EFFECT + ".efx")
    if efx.is_file():
        with efx.open("rb") as file:
            return file.read(_MAX_EFFECT_BYTES + 1)
    pac = directory / "ef.pac"
    if pac.is_file():
        native, *_ = sifac_stage_source.decoder_modules()
        archive, _ = sifac_stage_source._read_pac(pac, None)
        member = sifac_stage_source._arc(archive, native).get(_CRACKER_EFFECT + ".efxa")
        require(member is not None, f"The original effect archive is missing {_CRACKER_EFFECT}.efxa.")
        definition = sifac_stage_source._arc(member, native).get(efx.name)
        require(definition is not None, f"The original effect archive is missing {efx.name}.")
        return definition
    return None


def read_cracker_atlas(directory, name):
    from webtools.core import sifac_stage_source

    atlas = directory / (name + ".btx")
    if atlas.is_file():
        return atlas.read_bytes()
    default = directory / "ef_common.pac"
    require(default.is_file(), f"Supply the original texture {atlas.name} or its ef_common.pac archive.")
    native, *_ = sifac_stage_source.decoder_modules()
    archive, _ = sifac_stage_source._read_pac(default, None)
    common = sifac_stage_source._arc(archive, native)
    require(atlas.name in common, f"The original effect texture archive is missing {atlas.name}.")
    return common[atlas.name]


def prepare_cracker_stage(stage, cues, efx, read_texture, duration, *, seed, character_params=None):
    from webtools.core.sifac_stage_particle_motion import sample_registered_cracker_motion

    require(0 < len(cues) <= 64, "Choose a show with up to 64 scheduled source cracker cues.")
    definition, atlas, source = _asset(efx, read_texture)

    windows, tables, bindings, anchor_cache = [], [], {}, {}
    tints, offset = None, 0
    for index, cue in enumerate(cues):
        descriptor = cue["stageSourceCue"]
        prefix = descriptor["attachment"]
        selector = descriptor["particleEffect"]["paletteSelector"]
        if prefix not in anchor_cache:
            anchor_cache[prefix] = _source_anchors(stage, prefix)
        anchors = anchor_cache[prefix]
        palette = _palette(selector, character_params)
        binding = bindings.setdefault(cue["values"]["sourceCueOrder"][1], {
            "label": descriptor["name"], "attachmentPrefix": prefix, "paletteSelector": selector,
            "paletteColor": list(palette), "anchors": [path for path, _ in anchors], "triggers": 0,
        })
        binding["triggers"] += 1
        emitters = [emitter for side, (_, anchor) in enumerate(anchors)
                    for emitter in sample_registered_cracker_motion(definition, anchor, seed=seed + index * 65536 + side)]
        rows, colors = _rows(emitters, len(anchors) * source["particlesPerAnchor"], palette)
        require(tints is None or colors == tints,
                "The cracker's source cues need different carrier tints or slot counts.")
        tints = colors
        start = cue["start"]
        end = start + len(rows) / RATE
        require((not windows or start >= windows[-1]["end"]) and end <= min(duration, start + cue["duration"]),
                "The source cracker activity overlaps or exceeds its supported cue window.")
        windows.append({"start": start, "end": end, "firstRow": offset, "rowCount": len(rows)})
        tables.append(rows)
        offset += len(rows)

    expanded, payload = add_cracker_geometry(stage, np.concatenate(tables), atlas.rgba, tints)
    anchor_paths = list(dict.fromkeys(path for binding in bindings.values() for path in binding["anchors"]))
    source.update(anchors=anchor_paths, windows=windows, bindings=list(bindings.values()),
                  sampling="fixed 60 Hz with the source random distributions and a fixed seed", seed=seed)
    if len(bindings) == 1:
        source.update({key: value for key, value in next(iter(bindings.values())).items()
                       if key in ("label", "attachmentPrefix", "paletteSelector", "paletteColor")})
    # The retail BTX uploader binds this source atlas as UNORM.
    return expanded, {**payload, "anchors": anchor_paths, "windows": windows, "atlasColorSpace": 0,
                      "sourceEffect": source}
