"""Use stock Timeline activation for the standalone source shaft windows."""

from stage_scene_fixture import require
from stage_scene_motion import SHAFT_ALPHA_PROPERTY, _number
from stage_shaft_program import SHAFT_SHADER
from stage_shaft_scene import NODE
from stage_timeline_laser import next_stamp
from stage_timeline_materials import _material_at
from stage_timeline_transforms import f32


def shaft_targets(shafts):
    gates = {row["materialIndex"]: row for row in shafts["materialGates"]}
    return {row["path"]: {"material": gates[row["materialIndex"]]["material"],
                          "intervals": gates[row["materialIndex"]]["settings"]["alphaIntervals"]}
            for row in shafts["emitters"]}


def activation_windows(intervals, duration):
    require(isinstance(intervals, list) and 0 < len(intervals) <= 256, "Choose bounded source shaft windows.")
    events = {0.: 0}
    previous = 0.
    for interval in intervals:
        require(isinstance(interval, list) and len(interval) == 2, "Invalid source shaft interval.")
        start, stop = (_number(value, 0, duration) for value in interval)
        require(previous <= start < stop, "Source shaft windows must be ordered and non-overlapping.")
        previous = stop
        events[next_stamp(start)] = 1
        if next_stamp(stop) <= f32(duration):
            events[next_stamp(stop)] = 0
    keys = []
    for stamp, value in sorted(events.items()):
        if stamp <= f32(duration) and (not keys or keys[-1][1] != value):
            keys.append((stamp, value))
    require(any(value for _, value in keys), "No source shaft window reaches a Unity timestamp.")
    return keys


def _shaft_material(scene, transform, material_name):
    material = _material_at(scene, transform)
    shader = material.read().m_Shader.read()
    tree = material.read_typetree(check_read=True)
    require(tree["m_Name"] == material_name and shader.m_ParsedForm.m_Name == SHAFT_SHADER,
            "A standalone shaft renderer has a different source material or shader.")
    floats = tree["m_SavedProperties"]["m_Floats"]
    matches = [index for index, (name, _) in enumerate(floats) if name == SHAFT_ALPHA_PROPERTY]
    require(len(matches) == 1, "The source shaft material lacks its binary alpha multiplier.")
    return material, tree, floats, matches[0]


def prepare_activation(scene, transforms, targets, duration, protected_paths):
    require(isinstance(targets, dict) and 0 < len(targets) <= 32 and not set(targets).intersection(protected_paths),
            "Standalone shaft paths must be distinct from other animated renderers.")
    activation, draws, materials = {}, {}, {}
    for path, target in targets.items():
        require(path in transforms and path.endswith("/" + NODE) and isinstance(target, dict)
                and set(target) == {"material", "intervals"}, "Invalid standalone shaft renderer target.")
        activation[path] = activation_windows(target["intervals"], duration)
        transform = transforms[path]
        require(not transform["m_Children"], "Only a shaft mesh leaf can be gated.")
        material, state, floats, index = _shaft_material(scene, transform, target["material"])
        require(floats[index][1] == 0, "The source shaft material has unexpected initial alpha.")
        game = scene.objects[transform["m_GameObject"]["m_PathID"]]
        tree = game.read_typetree(check_read=True)
        require(tree["m_IsActive"], "The source shaft draw has an unexpected initial state.")
        draws[game.path_id] = game, tree, target["material"]
        materials[material.assets_file.name, material.path_id] = material, state, floats, index
    for material, state, floats, index in materials.values():
        floats[index] = SHAFT_ALPHA_PROPERTY, 1.
        material.save_typetree(state)
    for game, tree, _ in draws.values():
        game.save_typetree({**tree, "m_IsActive": False})
    return activation, {path_id: name for path_id, (_, _, name) in draws.items()}


def verify_activation(scene, draws):
    for path_id, name in draws.items():
        obj = scene.objects[path_id]
        require(not obj.read().m_IsActive, "The standalone shaft must start inactive.")
        _, _, floats, index = _shaft_material(scene, {"m_GameObject": {"m_FileID": 0, "m_PathID": path_id}}, name)
        require(floats[index][1] == 1, "The enabled standalone shaft must have its exact original alpha.")
