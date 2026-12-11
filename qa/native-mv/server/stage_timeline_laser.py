"""Prepare source beams for the stock stage Timeline."""

from bisect import bisect_right
from math import cos, floor, radians, sin
from struct import Struct

import numpy as np
import UnityPy
from UnityPy.classes import ChannelInfo
from UnityPy.helpers.MeshHelper import MeshHandler

from member_prop_skin import _channel, install_renderer, renderer_type, verify_renderer
from stage_laser_emitters import MAX_EMITTERS
from stage_scene_fixture import parsed_scene_identity, require
from stage_scene_hierarchy import _transform
from stage_scene_mesh import _append_object
from stage_scene_motion import _encode_laser, _number
from stage_shader_emission import _current_tree
import stage_timeline_transforms as timeline_transforms
from stage_timeline_transforms import f32, pptr, transform_tree


RATE = 60
TICK_EPSILON = 1e-8
SKIN = Struct("<4f4I")
IDENTITY = {f"e{row}{col}": float(row == col) for row in range(4) for col in range(4)}


def next_stamp(time):
    """First Unity float timestamp at or after a source double timestamp."""
    rounded = np.float32(time)
    return float(np.nextafter(rounded, np.float32(np.inf)) if float(rounded) < time else rounded)


def source_keys(spans, interval, duration):
    starts = [span["start"] for span in spans]

    def visible_tick(time):
        index = bisect_right(starts, time) - 1
        if index < 0 or time >= spans[index]["end"]:
            return None
        span = spans[index]
        tick = floor((time - span["start"] + span["phase"]) * RATE + TICK_EPSILON)
        return tick if not interval or tick % (2 * interval) < interval else None

    times = {0.0}
    for span in spans:
        start, stop, phase = (span[field] for field in ("start", "end", "phase"))
        times.update((next_stamp(start), next_stamp(stop)))
        first = floor(phase * RATE + TICK_EPSILON)
        last = floor((stop - start + phase) * RATE + TICK_EPSILON)
        for tick in range(first + 1, last + 1):
            times.add(next_stamp(start - phase + (tick - TICK_EPSILON) / RATE))

    activation, poses = [], []
    for stamp in sorted(times):
        if stamp > f32(duration):
            break
        tick = visible_tick(stamp)
        visible = int(tick is not None)
        if not activation or activation[-1][1] != visible:
            activation.append((stamp, visible))
        if visible and (not poses or poses[-1][1] != tick):
            poses.append((stamp, tick))
    return activation, poses


def beam_endpoint(preset):
    rays = preset["rayCount"]
    radius = f32(sin(radians(preset["tilt"])) * preset["length"])
    rotation, spread = (f32(preset[name]) for name in ("rotation", "spread"))

    def end(ray, tick):
        angle = (135.0 + tick * rotation + ray * spread / rays) * 0.017453292519943295
        return radius * cos(angle), radius * sin(angle)

    return radius, end


def bone_geometry(preset, poses, parent, duration):
    rays, midpoint = preset["rayCount"], f32(preset["midpoint"])
    radius, end = beam_endpoint(preset)
    names, curves = [], []
    joints = np.zeros((rays * 18, 4), dtype=np.uint32)
    weights = np.zeros((rays * 18, 4), dtype=np.float32)
    weights[:, 0] = 1.0
    for ray in range(rays):
        baseline = end(ray, 0)
        for row, fraction in ((1, midpoint), (2, 1.0)):
            names.append(f"BeamRay{ray:02d}Row{row}")
            for grid in range(2):
                first = ray * 18 + grid * 9 + row * 3
                joints[first:first + 3, 0] = len(names)
            for axis, label in enumerate("xy"):
                keys = [[0.0, 0.0, 0, 0, True]]
                for stamp, tick in poses:
                    value = f32((end(ray, tick)[axis] - baseline[axis]) * fraction)
                    if value == keys[-1][1]:
                        continue
                    # Preserve the Unity timestamp when duration rounds up on the final key.
                    time = min(stamp, duration)
                    key = [time, value, 0, 0, True]
                    if not time:
                        keys[0] = key
                    else:
                        keys.append(key)
                curves.append({"path": f"{parent}/{names[-1]}", "property": f"localPosition.{label}", "keys": keys})
    return radius, names, curves, joints, weights


def check_baseline(mesh, preset):
    handler = MeshHandler(mesh.read())
    handler.process()
    positions = np.asarray(handler.m_Vertices)
    _, endpoint = beam_endpoint(preset)
    depth = f32(cos(radians(preset["tilt"])) * preset["length"])
    near, far, midpoint = (f32(preset[name]) for name in ("nearWidth", "farWidth", "midpoint"))
    expected = []
    for ray in range(preset["rayCount"]):
        x, y = endpoint(ray, 0)
        for axis in (1, 0):
            for fraction in (0, midpoint, 1):
                width = near + f32(far - near) * fraction
                for offset in (0, width, -width):
                    point = [x * fraction, y * fraction, -depth * fraction]
                    point[axis] += offset
                    expected.append(point)
    require(positions.shape == (len(expected), 3) and np.allclose(positions, expected, rtol=0.00005, atol=0.001),
            "The scene mesh differs from the source tick-zero crossed grids.")


def add_skin_stream(mesh, joints, bind_count, weights=None):
    """Append the bone stream (channel 12: four float32 weights, channel 13: four uint32 joints) to a readable mesh.

    ``weights`` None (the laser rig) writes one full-weight joint per vertex, ``joints[:, 0]``. Otherwise
    ``joints`` and ``weights`` are the (vertices, 4) lanes written as given; the caller validates them.
    """
    tree = mesh.read_typetree(check_read=True)
    vertex = tree["m_VertexData"]
    original = vertex["m_DataSize"]
    require(vertex["m_VertexCount"] == len(joints) and len(vertex["m_Channels"]) == 14
            and not any(row["stream"] for row in vertex["m_Channels"])
            and not any(row["dimension"] for row in vertex["m_Channels"][12:])
            and not tree["m_BindPose"] and tree["m_IsReadable"] and not tree["m_MeshCompression"]
            and not tree["m_StreamData"]["size"], "The source beam must be a native readable, unskinned mesh.")
    vertex["m_Channels"][12:] = [_channel(0, 4, stream=1), _channel(16, 4, stream=1, format_number=11)]
    streams = MeshHandler(mesh.read()).get_streams([ChannelInfo(**row) for row in vertex["m_Channels"]], len(joints))
    require(len(streams) == 2 and streams[1].offset == len(original) and streams[1].stride == SKIN.size,
            "The new bone stream would change the source beam geometry bytes.")
    if weights is None:
        lanes = b"".join(SKIN.pack(1, 0, 0, 0, int(bone), 0, 0, 0) for bone in joints[:, 0])
    else:
        require(np.shape(joints) == np.shape(weights) == (len(joints), 4), "The bone stream needs four lanes.")
        lanes = np.empty(len(joints), dtype=[("weights", "<f4", 4), ("joints", "<u4", 4)])
        lanes["weights"], lanes["joints"] = weights, joints
        lanes = lanes.tobytes()
    vertex["m_DataSize"] = original + lanes
    tree["m_BindPose"] = [IDENTITY] * bind_count
    mesh.save_typetree(tree)
    return original, tree["m_IndexBuffer"]


def install_beam(rig, paths, path, names, joints, radius, template, preset):
    file = rig.assets_file
    require(path in paths and path.rsplit("/", 1)[0] in paths, "The stage does not contain the selected beam.")
    parent_path = path.rsplit("/", 1)[0]
    beam_tree, parent_tree = (paths[name] for name in (path, parent_path))
    require(beam_tree["m_LocalPosition"] == dict.fromkeys("xyz", 0)
            and beam_tree["m_LocalRotation"] == dict(zip("xyzw", (0, 0, 0, 1)))
            and beam_tree["m_LocalScale"] == dict.fromkeys("xyz", 1), "The source beam rest transform must be identity.")
    beam, parent = (file.objects[tree["m_GameObject"]["m_PathID"]] for tree in (beam_tree, parent_tree))
    game = beam.read_typetree(check_read=True)
    components = {ref.component.deref().type.name: ref.component.deref() for ref in beam.read().m_Component}
    require(set(components) == {"MeshFilter", "MeshRenderer", "Transform"}
            and not any(f"{parent_path}/{name}" in paths for name in names), "The source beam rig is ambiguous.")
    transform, filter_, renderer = (components[name] for name in ("Transform", "MeshFilter", "MeshRenderer"))
    require(not beam_tree["m_Children"] and game["m_IsActive"], "The source beam needs an isolated active draw node.")
    parent_id = beam_tree["m_Father"]["m_PathID"]
    require(parent_id and beam_tree["m_Father"]["m_FileID"] == 0 and pptr(transform.path_id) in parent_tree["m_Children"],
            "The source beam has no local attachment.")
    parent_transform = file.objects[parent_id]
    require(parent_transform.read_typetree(check_read=True)["m_GameObject"] == pptr(parent.path_id),
            "The source beam attachment does not resolve.")
    static = renderer.read_typetree(check_read=True)
    mesh_pointer = filter_.read_typetree(check_read=True)["m_Mesh"]
    mesh = filter_.read().m_Mesh.deref()
    require(len(static["m_Materials"]) == 1 and not static["m_Enabled"] and len(mesh.read().m_SubMeshes) == 1,
            "The destination must be the dedicated disabled stock-compatible laser draw.")
    require(sum(obj.type.name == "MeshFilter" and obj.read_typetree()["m_Mesh"] == mesh_pointer
                for obj in file.objects.values()) == 1, "The source beam mesh is shared by another draw.")
    check_baseline(mesh, preset)
    original, indices = add_skin_stream(mesh, joints, len(names) + 1)
    bones = [parent_id]
    next_id = max(file.objects) + 1
    parent_layer = parent.read_typetree(check_read=True)["m_Layer"]
    for offset, name in enumerate(names):
        node, bone_id = next_id + 2 * offset, next_id + 2 * offset + 1
        new = _transform(parent_transform, {}, node, parent_id, [])
        _append_object(beam, node, {**game, "m_Name": name, "m_Layer": parent_layer,
                                    "m_Component": [{"component": pptr(bone_id)}]})
        _append_object(parent_transform, bone_id, new)
        paths[f"{parent_path}/{name}"] = new
        bones.append(bone_id)
    parent_tree["m_Children"].extend(pptr(bone) for bone in bones[1:])
    parent_transform.save_typetree(parent_tree)

    bounds = mesh.read_typetree(check_read=True)["m_LocalAABB"]
    for axis in "xy":
        bounds["m_Extent"][axis] += 2 * abs(radius)
    replace_id = next_id + 2 * len(names)
    install_renderer(template, file, renderer_type(template, file), replace_id, beam.path_id,
                     mesh.path_id, parent_id, bones, static["m_Materials"], bounds)
    skinned = file.objects[replace_id]
    draw = _current_tree(skinned)
    for name in ("m_SortingLayerID", "m_SortingLayer", "m_SortingOrder", "m_RenderingLayerMask",
                 "m_LightProbeUsage", "m_ReflectionProbeUsage", "m_MotionVectors"):
        if name in static and name in draw:
            draw[name] = static[name]
    draw["m_Mesh"] = mesh_pointer
    skinned.save_typetree(draw)
    game.update(m_Component=[{"component": pptr(path_id)} for path_id in (transform.path_id, replace_id)],
                m_IsActive=False)
    beam.save_typetree(game)
    del file.objects[renderer.path_id], file.objects[filter_.path_id]
    return replace_id, beam.path_id, mesh.path_id, bones, original, indices


def source_emitters(document):
    """Return the scheduled source laser emitters of a stage motion document; none without ``laserMotion``."""
    laser = document.get("laserMotion")
    require(laser is None or isinstance(laser, dict) and isinstance(laser.get("emitters"), list),
            "Invalid stage laser emitters or tick rate.")
    return [] if laser is None else laser["emitters"]


def prepare_rig(rig, paths, skin_template, document, *, emitter_names=None, protected_paths=()):
    """Prepare laser skins on a caller-owned, validated stage scene."""
    duration = _number(document["duration"], .000001, 900)
    laser = document["laserMotion"]
    _encode_laser(bytearray(), laser, duration, max_emitters=MAX_EMITTERS)  # no client decoder on this route
    emitters = {}
    for row in laser["emitters"]:
        name = row.get("name")
        require(isinstance(name, str) and name and name not in emitters, "Source emitters need unique names.")
        emitters[name] = row
    selected = tuple(emitters if emitter_names is None else emitter_names)
    require(selected and len(set(selected)) == len(selected) and all(name in emitters for name in selected),
            "Choose unique source emitters from the stage schedule.")
    require(not set(protected_paths).intersection(emitters[name]["path"] for name in selected),
            "A stage material binding targets a renderer that would be replaced by a laser skin.")

    template = next((item for item in UnityPy.load(skin_template).objects if item.class_id == 137), None)
    require(template is not None and int(template.assets_file.target_platform) == 13, "Choose an Android skin template.")
    presets = {str(key): value for key, value in laser["presets"].items()}
    groups, activation, checks, receipts = [], {}, [], []
    for name in selected:
        emitter = emitters[name]
        path = emitter["path"]
        preset = presets[str(emitter["preset"])]
        gate, poses = source_keys(emitter["spans"], preset["visibleInterval"], duration)
        require(poses, "A selected emitter has no visible source ticks.")
        radius, names, curves, joints, weights = bone_geometry(preset, poses, path.rsplit("/", 1)[0], duration)
        binding = install_beam(rig, paths, path, names, joints, radius, template, preset)
        groups.append(curves)
        activation[path] = gate
        checks.append((binding, joints, weights))
        receipts.append({"emitter": name, "vertices": len(joints), "bones": len(names) + 1,
                         "activationKeys": len(gate), "visibleTicks": len(poses)})
    return groups, activation, receipts, checks


def verify_rig(scene, checks):
    for binding, joints, weights in checks:
        render, beam, mesh, bones, geometry, indices = binding
        renderer = scene.objects[render]
        verify_renderer(renderer, beam, mesh, bones[0], bones, (bones, [IDENTITY] * len(bones), joints, weights))
        native_mesh = renderer.read().m_Mesh.deref().read_typetree(check_read=True)
        require(not renderer.read().m_GameObject.read().m_IsActive
                and native_mesh["m_VertexData"]["m_DataSize"][:len(geometry)] == geometry
                and native_mesh["m_IndexBuffer"] == indices, "The stock skin changed source geometry or initial visibility.")


def prepare(stage, skin_template, document, *, emitter_names=None):
    """Return the skinned stage, generated curve groups, activation and receipts."""
    require(stage.startswith(b"UnityFS\0"), "The stage is not a plaintext UnityFS bundle.")
    env = UnityPy.load(stage)
    scene_identity = parsed_scene_identity(env)
    rig, _, paths, _ = transform_tree(env)
    groups, activation, receipts, checks = prepare_rig(rig, paths, skin_template, document, emitter_names=emitter_names)
    stage_output = env.file.save(packer="lz4")
    reopened = UnityPy.load(stage_output)
    require(parsed_scene_identity(reopened) == scene_identity, "The stage scene identity or dependencies changed.")
    scene = next(file for file in reopened.assets if file.name == rig.assets_file.name)
    verify_rig(scene, checks)
    return stage_output, groups, activation, receipts


def install(stage, timeline, animator, skin_template, document, emitter_name):
    """Prepare and bind a single beam for an isolated proof."""
    skinned, groups, activation, receipts = prepare(stage, skin_template, document, emitter_names=(emitter_name,))
    stage_output, timeline_output, animation = timeline_transforms.install(
        skinned, timeline, animator, document, generated_curves=groups, activation=activation)
    return stage_output, timeline_output, {**receipts[0], **animation}
