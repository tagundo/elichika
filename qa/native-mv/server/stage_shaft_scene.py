"""Attach shaft mesh inputs to source stage joints for the registered billboard pass."""

from math import isfinite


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
