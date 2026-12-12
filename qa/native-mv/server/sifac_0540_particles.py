"""Turn the original stage particle cues into fixed-tick trajectory rows on the StageCracker carrier.

``prepare_cracker_stage`` is the registered 0540 fixture route (two (3, 1) 'fireFlowerF' cues on st001, the old
particle model of its own ModTools checkout). ``prepare_engine_particles`` is the engine-song route: the kind-4 cues
of the compiled success-ending lanes, simulated by ``webtools.core.sifac_efx_sim`` (``ENGINE_PARTICLE_RULE``).
"""

import math
from hashlib import sha256
from pathlib import Path

import numpy as np

from stage_cracker_clock import MAX_ROWS, RATE
from stage_cracker_scene import _HALF_SIZE, MAX_SLOTS, SLOTS, add_cracker_geometry
from stage_scene_fixture import require


_REFLECT_Z = np.diag([1., 1., -1., 1.])
_ANCHORS = ("locate_ef_Fireflower013", "locate_ef_Fireflower014")

# The engine-song songs whose particle cues this route builds (user decision 2026-12-11; the other rebuild songs keep
# the engine particle refusal).
ENGINE_PARTICLE_SONGS = ("0540", "0550")
SEED_BASE = 540
SEED_INDEX_STRIDE = 65536
ENGINE_PARTICLE_RULE = (
    "Engine-song particles (user decision 2026-12-11: eboot-exact positions and rotation from sifac_efx_sim; D01 "
    "success ending; D06 seeds). Every kind-4 cue of the compiled lanes (the success-ending compile_cues call of the "
    "build) is matched to its gimmick_data.gmk row by gimmick id and name; the row's effect number (+0x58 & 0xffff) "
    "selects the .efx in ef.pac, then ef2.pac (0x6eff0, sifac_efx_v0805.EffectPacs). An effect that sifac_efx_sim "
    "refuses (Unsupported, with the deciding eboot branch) is listed under 'refused' and not drawn. A supported effect "
    "is spawned once per stage node whose name starts with the row's attachment, in BML NODE order (0x22e710: strncmp "
    "over every model node, no break; r12); a row without an attachment, or a prefix no node has, spawns nothing here. "
    "Each spawn is simulated with render=True from emitter matrix = that node's source-space world matrix (rows: the "
    "basis images, then the translation; source space = Unity with z negated), every emitter of the effect alike. "
    "Seed = 540 + (firing ordinal of the gmk row in the lanes) * 65536 + (node position in the match set) (D06). Row k "
    "of a cue is the particle state after the effect's (k + 1)-th update, drawn from cue start + k / 60 s; a cue "
    "needs its last live row before its window end (the window-end stop and its 30-frame fade are not drawn) and an "
    "empty carrier clock (no overlap with another particle cue, which the respawn guard 0x22e007 would also skip). "
    "Carrier rows (StageCracker): (x, y, -z, alpha) and (cos angle.z, sin angle.z, atlas cell, 1) per particle; "
    "slot tint = the particle colour rgb (sifac_efx_sim +0x2fc, constant per particle) with alpha 1; alpha = curve "
    "0x300 (+0x2d0, equal to colour a); size: the carrier's fixed half size (0.02, 0.03) against the sim size "
    "+0x150 / 2 (ledgered, not used); atlas cell = int(f32(f32(rate * f32(row)) * f32(1/60))) mod (columns * rows) "
    "of the emitter's single texture slot (the registered cracker's existing path, not traced in the sim); atlas = "
    "the slot's resource name in ef_common.pac.")
ENGINE_PARTICLE_DOUBTS = (
    "the node to emitter matrix chain is read, not emulated: 0x41d2a0 copies the node matrix into the effect root "
    "(+0x250 / +0x290, column norms to +0x2d0), the effect tick 0x41d8f0 decomposes it into position (row 3), angles "
    "(0x26040 on the orthonormalized basis) and scale, and the emitter compose 0x4d2920 (rec 0x37c = 1) rebuilds the "
    "emitter matrix +0x100 from them; unicorn ran only the last step (a given position / angles / scale gives "
    "rows = basis images of Rz Ry Rx, and sifac_efx_sim with that matrix matched the eboot bit for bit); the anchor "
    "matrix here is the float64 hierarchy product rounded to f32, so it can differ from the eboot's f32 chain in the "
    "last bits",
    "the anchor frame must be rigid (unit scale): the effect scale path (+0x2dc = column norms x root +0x1c8) is "
    "not used",
    "the effect's first update is taken in the cue's dispatch frame (row 0 at cue start); the order of the effect "
    "update and the gimmick dispatch inside one frame is not traced (one frame)",
    "the shared generator: the seed is a conversion choice (D06); the eboot's shared stream differs per play",
    "the draw: the billboard (draw mode 3, view-plane corners, roll angle.z +0x204) follows the existing carrier "
    "(its roll sign under the z reflection, its fixed half size and centred pivot are not traced); the effect colour "
    "+0x68 (ParticleEmission member colour 0x41fd60, D07), the effect alpha byte +0x6f, blend and pixel shader are "
    "not applied beyond the existing carrier",
    "the atlas cell clock is the emitter tick from row 0 (the registered cracker's existing rule), not a traced "
    "sifac_efx_sim value",
)


def _bml_node_order(stage, bml):
    """Hierarchy index of every BML NODE, in NODE order. ``sifac_native_stage._joints`` lists the joints breadth-first
    (roots, then children, each in NODE order); this replays that order on the stored NODE table and checks it. Nodes
    a build appends after the source joints (the laser BeamMesh nodes) are not BML NODEs and are ignored."""
    from collections import deque

    from webtools.core.sifac_stage_node_fade import read_bml_nodes

    records = read_bml_nodes(bml)["nodes"]
    nodes = stage["hierarchy"]["nodes"]
    require(len(records) <= len(nodes), "The stage hierarchy has fewer joints than its BML NODE table.")
    roots, children = [], [[] for _ in records]
    for index, record in enumerate(records):
        parent = record["parentIndex"]
        if parent == 0xFFFF:
            roots.append(index)
        else:
            require(parent < len(records), "A BML NODE has a missing parent.")
            children[parent].append(index)
    order, queue = [], deque(roots)
    while queue:
        index = queue.popleft()
        order.append(index)
        queue.extend(children[index])
    require(len(order) == len(records), "The BML NODE table is not a tree.")
    hierarchy = [None] * len(records)
    for position, index in enumerate(order):
        hierarchy[index] = position
    for index, record in enumerate(records):
        node = nodes[hierarchy[index]]
        parent = record["parentIndex"]
        require(node["parent"] == (None if parent == 0xFFFF else hierarchy[parent])
                and (node["name"] == record["name"] or node["name"].startswith(record["name"] + "_dup")
                     or node["name"].startswith("Bip001_")),
                "The stage hierarchy does not follow its BML NODE table.")
    return records, hierarchy


def _world_matrices(stage):
    matrices, paths = [], []
    for node in stage["hierarchy"]["nodes"]:
        parent, name = node["parent"], node["name"]
        local = _basis(node)
        matrices.append(local if parent is None else matrices[parent] @ local)
        paths.append(name if parent is None else paths[parent] + "/" + name)
    return matrices, paths


def _emitter_matrix(unity_world):
    """The sifac_efx_sim emitter matrix (rows: basis images, translation) of a rigid Unity-space world matrix."""
    source = _REFLECT_Z @ unity_world @ _REFLECT_Z
    basis = source[:3, :3]
    require(np.allclose(basis.T @ basis, np.eye(3), atol=1e-5, rtol=0) and np.linalg.det(basis) > 0
            and np.isfinite(source).all(), "A particle attachment node needs a rigid frame (unit scale).")
    rows = np.zeros((4, 4))
    rows[:3, :3] = basis.T
    rows[3, :3] = source[:3, 3]
    rows[3, 3] = 1.
    return [[float(np.float32(value)) for value in row] for row in rows]


def _texture_slot(record):
    """(resource, columns, rows, rate) of the emitter's single active texture slot (record 0x598 + slot * 0x134)."""
    import struct

    raw = bytes(record.node.raw)
    slots = []
    for slot in range(10):
        offset = 0x598 + slot * 0x134
        resource, flags = struct.unpack_from("<iI", raw, offset + 4)
        if resource >= 0 and flags & 1:
            slots.append(offset)
    require(len(slots) == 1, "A particle emitter needs a single active texture slot.")
    offset = slots[0]
    resource = struct.unpack_from("<i", raw, offset + 4)[0]
    columns, rows, mode, rate = struct.unpack_from("<4I", raw, offset + 0x14)
    require(columns * rows <= 16 and columns == 4 and rows == 4 and mode == 2 and 0 < rate <= 60
            and struct.unpack_from("<I", raw, offset + 0x2C)[0] == 0,
            "The particle carrier draws only the 4 x 4 frame-rate atlas animation (mode 2).")
    return resource, columns, rows, rate


def _atlas_cell(rate, cells, row):
    f32 = np.float32
    return int(f32(f32(f32(rate) * f32(row)) * f32(1 / 60))) % cells


def _kind4_events(lanes):
    events = [event for lane in lanes for event in lane["events"] if event["stageSourceCue"].get("kind") == 4]
    return sorted(events, key=lambda event: (event["start"], event["stageSourceCue"]["id"]))


def _gmk_row(calls, cue):
    rows = [call for call in calls if call.kind == 4 and call.gimmick_id == cue["id"] and call.name == cue["name"]
            and call.attachment == cue.get("attachment")]
    require(len(rows) == 1, f"The kind-4 cue {cue['name']} has {len(rows)} gimmick_data.gmk rows.")
    return rows[0]


def simulate_spawn(data, matrix, seed, *, max_frames):
    """Run one effect from ``matrix`` (every emitter) with ``seed``; return [(state, particles, render)] per update
    until the effect finishes, or None when it has not finished after ``max_frames`` updates."""
    from webtools.core import sifac_efx_sim as sim

    effect = sim.Effect(data, seed=seed, render=True)
    for emitter in effect.emitters:
        emitter.matrix = [list(row) for row in matrix]
    effect.play()
    frames = []
    for _ in range(max_frames):
        effect.tick()
        frames.append((effect.state, sim.snapshot(effect), sim.render_snapshot(effect)))
        if effect.finished:
            return frames
    return None


def _cue_rows(effect, spawns, cue_frames):
    """Trajectory rows of one cue from its spawns [(side, frames)]: (rows, slot keys, tints, sizes)."""
    keys = sorted({(side, particle.emitter, particle.index) for side, frames in spawns
                   for _, particles, _ in frames for particle in particles})
    slots = {key: slot for slot, key in enumerate(keys)}
    rows = np.zeros((cue_frames, 2 * len(keys), 4), dtype=np.float32)
    tints, sizes = {}, set()
    for side, frames in spawns:
        for row, (_, particles, render) in enumerate(frames[:cue_frames]):
            for particle, drawn in zip(particles, render):
                require((particle.emitter, particle.index) == (drawn.emitter, drawn.index)
                        and particle.alpha is not None and particle.alpha == drawn.colour[3],
                        "A simulated particle has no alpha curve or a different colour alpha.")
                emitter = effect["emitters"][particle.emitter]
                slot = slots[(side, particle.emitter, particle.index)]
                x, y, z = particle.position
                roll = particle.angles[2]
                rows[row, 2 * slot] = (x, y, -z, particle.alpha)
                rows[row, 2 * slot + 1] = (math.cos(roll), math.sin(roll),
                                           _atlas_cell(emitter["rate"], emitter["cells"], row), 1.)
                tint = (*drawn.colour[:3], 1.)
                require(tints.setdefault(slot, tint) == tint, "A simulated particle changed its colour.")
                sizes.add(tuple(drawn.size))
    require(np.isfinite(rows).all(), "A simulated particle left the finite range.")
    return rows, keys, [tints[slot] for slot in range(len(keys))], sizes


def prepare_engine_particles(stage, lanes, gmk, effect_pacs, duration, *, bml):
    """(stage with the carrier, carrier payload, receipt) of ``ENGINE_PARTICLE_RULE``, or (stage, None, receipt) when
    no supported cue draws a particle. ``effect_pacs`` is the folder of ef.pac, ef2.pac and ef_common.pac."""
    from webtools.core import sifac_efx_sim as sim
    from webtools.core import sifac_efx_v0805 as efx
    from webtools.core import sifac_stage_source

    folder = Path(effect_pacs)
    pacs = efx.EffectPacs(*((folder / name).read_bytes() for name in efx.EffectPacs.NAMES))
    calls = efx.gimmick_effect_calls(gmk)
    records, hierarchy = _bml_node_order(stage, bml)
    worlds, paths = _world_matrices(stage)
    events = _kind4_events(lanes)
    firings, cues, refused, empty = {}, [], [], []
    for event in events:
        cue = event["stageSourceCue"]
        row = _gmk_row(calls, cue)
        index = firings.setdefault(row.ordinal, 0)
        firings[row.ordinal] += 1
        found = pacs.find(row.effect)
        label = {"cue": cue["name"], "gimmickId": row.gimmick_id, "gmkRow": row.ordinal,
                 "sourceTrack": event["values"].get("sourceTrack"), "start": event["start"],
                 "duration": event["duration"], "attachment": row.attachment, "effectNumber": row.effect & 0xFFFF,
                 "firing": index}
        require(found is not None, f"The effect {row.effect & 0xFFFF} of the kind-4 cue {cue['name']} is in neither "
                                   "ef.pac nor ef2.pac.")
        label["effect"] = f"{found.pac}/{found.archive.name}"
        label["effectSha256"] = sha256(found.data).hexdigest()
        try:
            sim.Effect(found.data, seed=0, render=True)
        except sim.Unsupported as error:
            refused.append({**label, "reason": str(error)})
            continue
        matches = [index_ for index_, record in enumerate(records)
                   if row.attachment and record["name"].startswith(row.attachment)]
        if not matches:
            empty.append({**label, "reason": "no stage node name starts with the attachment" if row.attachment
                          else "the row has no attachment (node 0xffff); not carried"})
            continue
        require(event["duration"] > 0 and event["start"] >= 0, "A particle cue needs a positive window.")
        decoded = found.decode()
        emitters = []
        for node in decoded.root.children:
            resource, columns, rows_, rate = _texture_slot(sim.Record(node))
            texture = decoded.resources[resource]
            require(texture.kind == "texture", "A particle texture slot names a model resource.")
            emitters.append({"name": node.name, "texture": texture.name, "rate": rate, "cells": columns * rows_})
        window = int(math.floor(min(event["duration"], duration - event["start"]) * RATE + 1e-9))
        spawns, anchors = [], []
        for side, record_index in enumerate(matches):
            node_index = hierarchy[record_index]
            seed = SEED_BASE + index * SEED_INDEX_STRIDE + side
            matrix = _emitter_matrix(worlds[node_index])
            frames = simulate_spawn(found.data, matrix, seed, max_frames=min(window, MAX_ROWS))
            require(frames is not None, f"The {cue['name']} effect at {event['start']:.3f} s is still running at its "
                                        "window end; the window-end stop and fade are not drawn.")
            spawns.append((side, frames))
            anchors.append({"node": records[record_index]["name"], "nodeOrdinal": record_index,
                            "path": paths[node_index], "side": side, "seed": seed,
                            "emitterMatrix": matrix, "updates": len(frames)})
        live = [row_ for _, frames in spawns for row_, (_, particles, _) in enumerate(frames) if particles]
        if not live:
            empty.append({**label, "reason": "the simulated effect draws no particle"})
            continue
        count = max(live) + 1
        rows, keys, tints, sizes = _cue_rows({"emitters": emitters}, spawns, count)
        cues.append({"label": label, "rows": rows, "keys": keys, "tints": tints, "sizes": sizes,
                     "anchors": anchors, "emitters": emitters})
    receipt = {"rule": ENGINE_PARTICLE_RULE, "doubts": list(ENGINE_PARTICLE_DOUBTS), "kind4Cues": len(events),
               "effects": [], "refused": refused, "notDrawn": empty}
    if not cues:
        return stage, None, receipt
    textures = {emitter["texture"] for cue in cues for emitter in cue["emitters"]}
    require(len(textures) == 1, "The particle carrier binds one atlas; the supported cues use several.")
    texture, = textures
    tints = cues[0]["tints"]
    require(all(cue["tints"] == tints for cue in cues),
            "The particle cues need the same slots and tints (the carrier has one tint per slot).")
    require(len(tints) <= MAX_SLOTS, "The particle cues exceed the carrier's slot limit.")
    sizes = {size for cue in cues for size in cue["sizes"]}
    require(len(sizes) == 1, "The simulated particles have more than one size; the carrier draws one fixed size.")
    size, = sizes
    half = (size[0] / 2, size[1] / 2)
    require(all(abs(a - b) <= 1e-6 * b for a, b in zip(half, _HALF_SIZE)),
            "The simulated particle size is not the carrier's fixed billboard size.")
    windows, tables, offset = [], [], 0
    last_end = 0.
    for cue in cues:
        start, count = cue["label"]["start"], len(cue["rows"])
        end = start + count / RATE
        require(start >= last_end, "Two particle cues overlap; the carrier has one clock.")
        windows.append({"start": start, "end": end, "firstRow": offset, "rowCount": count})
        tables.append(cue["rows"])
        receipt["effects"].append({**cue["label"], "anchors": cue["anchors"],
                                   "emitters": [{key: emitter[key] for key in ("name", "texture", "rate")}
                                                for emitter in cue["emitters"]],
                                   "particles": len(cue["keys"]), "firstRow": offset, "rowCount": count,
                                   "end": end})
        offset += count
        last_end = end
    require(offset <= MAX_ROWS, "The particle rows exceed the carrier clock.")
    common = efx.read_arc((folder / "ef_common.pac").read_bytes())
    entries = [entry for entry in common if entry.type == "tex" and entry.name == texture + ".btx"]
    require(len(entries) == 1, f"ef_common.pac does not hold exactly one {texture}.btx.")
    btx = (folder / "ef_common.pac").read_bytes()[entries[0].offset:entries[0].offset + entries[0].size]
    _, _, decoder, _ = sifac_stage_source.decoder_modules()
    atlas = decoder.decode_btx(btx)
    require(atlas.name == texture and atlas.width == atlas.height == 256,
            "The particle atlas is not the 256 x 256 source texture.")
    table = np.concatenate(tables)
    expanded, payload = add_cracker_geometry(stage, table, atlas.rgba, tints)
    receipt.update({"slots": len(tints), "trajectoryRows": len(table), "atlas": texture,
                    "atlasSha256": sha256(btx).hexdigest(),
                    "size": {"simulated": list(size), "carrierHalfSize": list(_HALF_SIZE)},
                    "tints": sorted({tuple(tint) for tint in tints}),
                    "trajectorySha256": sha256(table.tobytes()).hexdigest()})
    # The retail BTX uploader sets numeric type UNORM for this source BC7 atlas (as the registered route).
    return expanded, {**payload, "anchors": sorted({anchor["path"] for cue in cues for anchor in cue["anchors"]}),
                      "windows": windows, "atlasColorSpace": 0}, receipt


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


def prepare_cracker_stage(stage, cue_lanes, efx, atlas_btx, duration):
    from webtools.core import sifac_stage_source
    from webtools.core.sifac_stage_particle_motion import compile_registered_cracker_motion

    cues = [event for lane in cue_lanes if lane["label"] == "fireFlowerF" for event in lane["events"]
            if event["values"]["gimmickGroup"] == 5 and event["values"]["sourceCueKind"] == 4]
    require(len(cues) == 2 and all(event["stageSourceCue"]["attachment"] == "locate_ef_Fireflower01" for event in cues),
            "The original 0540 stage does not contain its two ordinary cracker cues.")
    anchors = _source_anchors(stage)
    windows, tables, tints, offset = [], [], None, 0
    for index, cue in enumerate(cues):
        emitters = [emitter for side, (_, anchor) in enumerate(anchors)
                    for emitter in compile_registered_cracker_motion(efx, anchor, seed=540 + index * 65536 + side)]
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
