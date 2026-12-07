"""Attach shaft mesh inputs to source stage joints for the registered billboard pass."""

from math import cos, isclose, isfinite, tan

from stage_scene_fixture import require
from stage_scene_motion import SHAFT_ALPHA_PROPERTY
from stage_shader_emission import _append, _current_tree


MATERIAL = "SIFACStageShaft"
NODE = "ShaftMesh"


def add_shaft_meshes(stage, shaft_windows):
    """Add four shader input vertices per emitter and return its score gate.

    The shader expands POSITION0.xy against the view-space shaft direction.
    POSITION0.z is the signed axial displacement from the emitter.
    """
    hierarchy = stage["hierarchy"]
    nodes = hierarchy["nodes"].copy()
    materials = hierarchy["materials"].copy()
    paths = []
    for node in nodes:
        parent, name = node["parent"], node["name"]
        paths.append(name if parent is None else paths[parent] + "/" + name)
    parents = {path: index for index, path in enumerate(paths)}
    if len(parents) != len(paths):
        raise ValueError("The stage contains ambiguous shaft anchors.")

    ranges = {}
    for window in sorted(shaft_windows, key=lambda row: row["start"]):
        start, end = window["start"], window["end"]
        if not all(map(isfinite, (start, end))) or not 0 <= start < end:
            raise ValueError("A stage shaft has an invalid score interval.")
        settings = {key: window[key] for key in ("shaft", "baseLightRgba", "baseLightIntensity")}
        for anchor in window["targets"]:
            if anchor not in parents:
                raise ValueError(f"Stage shaft anchor is missing: '{anchor}'.")
            prior, intervals = ranges.setdefault(anchor, (settings, []))
            if prior != settings:
                raise ValueError(f"Stage shaft anchor '{anchor}' has changing render settings.")
            if intervals and start <= intervals[-1][1]:
                intervals[-1][1] = max(end, intervals[-1][1])
            else:
                intervals.append([start, end])

    emitters, gates = [], []
    material_names = {row["name"] for row in materials}
    for anchor, (settings, intervals) in ranges.items():
        path = anchor + "/" + NODE
        if path in parents:
            raise ValueError(f"Stage shaft mesh already exists: '{path}'.")
        shaft = settings["shaft"]
        length, width = shaft["length"], shaft["halfWidth"]
        if (shaft["axis"] != [0., 0., -1.] or not all(map(isfinite, (length, width)))
                or not (0 < length <= 10_000 and 0 < width <= 10_000)):
            raise ValueError(f"Stage shaft anchor '{anchor}' has an invalid quad size or axis.")

        group = {**settings, "alphaIntervals": intervals}
        material = next((gate["materialIndex"] for gate in gates if gate["settings"] == group), None)
        if material is None:
            name = MATERIAL if not gates else f"{MATERIAL}_{len(gates) + 1}"
            if name in material_names:
                raise ValueError(f"Stage shaft material already exists: '{name}'.")
            material = len(materials)
            materials.append({"name": name, "texture": None, "color": [*settings["baseLightRgba"][:3], 0.]})
            gates.append({"material": name, "materialIndex": material, "settings": group})

        positions = [[side * width, -side * width, z] for z in (0., -length) for side in (-1., 1.)]
        draw = {"positions": positions, "triangles": [[0, 2, 1], [1, 2, 3]],
                "colors": [[1., 1., 1., 1.] for _ in positions], "material": material}
        nodes.append({"name": NODE, "parent": parents[anchor], "submeshes": [draw]})
        # The GPU lateral displacement can include local Z as the camera orbits.
        bounds = {"center": [0., 0., -length / 2], "extents": [width, width, length / 2 + width]}
        emitters.append({"path": path, "materialIndex": material, "localBounds": bounds})

    result = {**stage, "hierarchy": {**hierarchy, "nodes": nodes, "materials": materials}}
    return result, {"emitters": emitters, "materialGates": gates}


def shaft_alpha_curves(gates, duration):
    curves = []
    for gate in gates:
        keys = {0.: 0.}
        for start, stop in gate["settings"]["alphaIntervals"]:
            keys[start] = 1.
            if stop < duration:
                keys[stop] = 0.
        curves.append({"material": gate["material"], "property": SHAFT_ALPHA_PROPERTY,
                       "keys": [[time, value, 0., 0., True] for time, value in sorted(keys.items())]})
    return curves


def _params(gate):
    settings = gate["settings"]
    shaft = settings["shaft"]
    inner, outer = shaft["innerHalfAngle"], shaft["outerHalfAngle"]
    radius = shaft.get("lightRadius", 0.)
    mean_angle = (inner + outer) / 2.
    apex = radius / tan(mean_angle) if mean_angle else 0.
    floats = {"_ShaftLength": shaft["length"], "_ShaftAngularPower": shaft["angularExponent"],
              "_ShaftLightIntensity": settings["baseLightIntensity"], SHAFT_ALPHA_PROPERTY: 0.,
              "_ShaftDepthFadeDistance": shaft["depthFadeDistance"]}
    colors = {"_ShaftConeCos": (cos(inner), cos(outer), apex, 0.),
              "_ShaftRadialFalloff": (*shaft["radialCoefficients"], radius),
              "_ShaftLightColor": settings["baseLightRgba"]}
    return floats, {name: dict(zip("rgba", rgba)) for name, rgba in colors.items()}


def bind_shaft_shader(file, family, material_ids, gates):
    from stage_shaft_program import make_shaft_shader

    shader = make_shaft_shader(family)
    shader_id = max(file.objects) + 1
    file.types.append(family.serialized_type)
    _append(file, family, shader_id, shader, len(file.types) - 1)
    for gate in gates:
        material = file.objects[material_ids[gate["materialIndex"]]]
        tree = _current_tree(material)
        require(tree["m_Name"] == gate["material"], "A source shaft references the wrong material slot.")
        floats, colors = _params(gate)
        tree["m_SavedProperties"].update(m_TexEnvs=[], m_Floats=list(floats.items()), m_Colors=list(colors.items()))
        tree.update(m_Shader={"m_FileID": 0, "m_PathID": shader_id}, m_ShaderKeywords="_VERTEX_COLOR_ON",
                    m_CustomRenderQueue=3000)
        material.save_typetree(tree)
    return shader_id


def verify_shaft_shader(file, shader_id, material_ids, gates):
    from stage_shaft_program import SHAFT_SHADER, SOURCE_PASS

    shader = file.objects[shader_id].read_typetree(check_read=True)
    parsed = shader["m_ParsedForm"]
    subshader, = parsed["m_SubShaders"]
    draw, = subshader["m_Passes"]
    state = draw["m_State"]
    blend = state["rtBlend0"]
    require(parsed["m_Name"] == SHAFT_SHADER and shader["platforms"] == [9]
            and all(blend[name] == {"val": SOURCE_PASS[name], "name": "<noninit>"}
                    for name in ("srcBlend", "destBlend", "srcBlendAlpha", "destBlendAlpha", "blendOp", "blendOpAlpha"))
            and all(state[name] == {"val": SOURCE_PASS[name], "name": "<noninit>"}
                    for name in ("zTest", "zWrite", "culling"))
            and all(state[name]["comp"]["val"] == 8 for name in ("stencilOp", "stencilOpFront", "stencilOpBack")),
            "The serialized shaft shader does not retain the original billboard pass state.")
    for gate in gates:
        tree = file.objects[material_ids[gate["materialIndex"]]].read_typetree(check_read=True)
        floats, colors = _params(gate)
        props = tree["m_SavedProperties"]
        actual_floats, actual_colors = dict(props["m_Floats"]), dict(props["m_Colors"])
        require(tree["m_Name"] == gate["material"] and tree["m_Shader"] == {"m_FileID": 0, "m_PathID": shader_id}
                and tree["m_ShaderKeywords"] == "_VERTEX_COLOR_ON" and tree["m_CustomRenderQueue"] == 3000
                and not props["m_TexEnvs"] and floats.keys() == actual_floats.keys()
                and colors.keys() == actual_colors.keys()
                and all(isclose(value, actual_floats[name], abs_tol=1e-6) for name, value in floats.items())
                and all(isclose(value, actual_colors[name][lane], abs_tol=1e-6)
                        for name, rgba in colors.items() for lane, value in rgba.items()),
                "The serialized shaft material lost an original billboard uniform.")


def serialized_bounds(emitter):
    bounds = emitter["localBounds"]
    return {"m_Center": dict(zip("xyz", bounds["center"])), "m_Extent": dict(zip("xyz", bounds["extents"]))}


def verify_shaft_mesh(obj, emitter):
    from UnityPy.helpers.MeshHelper import MeshHandler

    tree = obj.read_typetree(check_read=True)
    slot, = tree["m_SubMeshes"]
    bounds = serialized_bounds(emitter)
    require(slot["vertexCount"] == 4 and slot["indexCount"] == 6
            and all(isclose(actual[key][axis], bounds[key][axis], abs_tol=1e-5)
                    for actual in (tree["m_LocalAABB"], slot["localAABB"]) for key in bounds for axis in "xyz"),
            "The source shaft quad lost its conservative shader-expanded bounds.")
    authored = obj.read()
    white = 255 if authored.m_VertexData.m_Channels[3].format == 2 else 1.
    mesh = MeshHandler(authored)
    mesh.process()
    require(mesh.m_Colors is not None and len(mesh.m_Colors) == 4 and
            all(tuple(color) == (white,) * 4 for color in mesh.m_Colors),
            "The source shaft quad must retain white vertex color.")
