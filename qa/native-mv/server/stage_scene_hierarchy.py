"""Author a rigid stage hierarchy in a compatible Unity 2018 Android scene."""

import argparse
from collections import defaultdict
from contextlib import ExitStack
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path

from PIL import Image
import UnityPy

from stage_cubemap import clone_rgba_cube, verify_rgba_cube
from stage_laser_scene import bind_laser_shader
from stage_scene_fixture import read_stock_stage, require, scene_identity
from stage_scene_mesh import (
    MAX_MATERIALS, MAX_TRIANGLES, MAX_VERTICES, _append_object, _load_pngs, _local_materials, _write_geometry,
    texture_edge_device_check,
)
from stage_shaft_scene import bind_shaft_shader, serialized_bounds, verify_shaft_mesh, verify_shaft_shader
from stage_shader_emission import (
    FOG_RULE, POINT_LIGHT_RULE, POINT_LIGHTS_PROPERTY, bind_stage_emission, prepass_point_lights, program_fog,
    source_emission_rgba,
)
import mv_studio_native_assets as native
from stage_lightmap import add_neutral_dldr, renderer_binding, verify_neutral_dldr


RIG_ROOT = "ElichikaStageRig"
MAX_JOINTS = 512
MAX_DRAWS = 256


def _pointer(path, file=0):
    return {"m_FileID": file, "m_PathID": path}


def _vector(node, field, default):
    value = node.get(field, list(default))
    require(isinstance(value, list) and len(value) == len(default)
            and all(type(item) in (int, float) and math.isfinite(item) and abs(item) <= 10_000 for item in value),
            f"Stage joint has an invalid {field}.")
    return value


def _joints(document, count):
    nodes = document.get("nodes") if isinstance(document, dict) else None
    require(isinstance(nodes, list) and 0 < len(nodes) <= MAX_JOINTS, "The stage needs a bounded list of joints.")
    known, paths, draws = set(), [], 0
    for index, node in enumerate(nodes):
        require(isinstance(node, dict) and not node.keys() - {"name", "parent", "translation", "rotation", "scale", "submeshes", "readable"},
                "A stage joint has unsupported attributes.")
        name, parent = node.get("name"), node.get("parent")
        require(isinstance(name, str) and 0 < len(name) <= 64 and name.isprintable()
                and "/" not in name and "\\" not in name and name not in {".", ".."}, "A stage joint name is invalid.")
        require(parent is None or type(parent) is int and 0 <= parent < index, "Each stage joint needs an earlier parent.")
        require((parent, name) not in known, "Stage siblings must have unique names.")
        known.add((parent, name))
        paths.append(name if parent is None else paths[parent] + "/" + name)
        require(len(paths[-1].encode("utf-8")) <= 512, "A stage joint path is too long.")
        parts = node.get("submeshes", [])
        require(isinstance(parts, list) and len(parts) <= MAX_MATERIALS
                and all(isinstance(part, dict) and type(part.get("material")) is int and 0 <= part["material"] < count
                        for part in parts), "Each rigid draw needs a valid stage material slot.")
        readable = node.get("readable", False)
        require(type(readable) is bool and (not readable or name == "BeamMesh" and len(parts) == 1),
                "Only a dedicated single-draw BeamMesh can request readable geometry.")
        draws += len(parts)
    require(0 < draws <= MAX_DRAWS, "The stage must have a bounded number of rigid draws.")
    return nodes, paths


def _palette(document, textures):
    materials = document.get("materials") if isinstance(document, dict) else None
    if materials is None:
        return textures, None, None
    require(isinstance(materials, list) and 0 < len(materials) <= MAX_MATERIALS,
            "The hierarchy material palette has an unsupported size.")
    white = Image.new("RGBA", (1, 1), (255, 255, 255, 255))
    images, names, tints = [], [], []
    for material in materials:
        require(isinstance(material, dict) and not material.keys() - {"name", "texture", "color"},
                "A stage material has unsupported attributes.")
        name, index = material.get("name"), material.get("texture")
        require(isinstance(name, str) and 0 < len(name) <= 128 and name.isprintable(), "Invalid stage material name.")
        require(index is None or type(index) is int and 0 <= index < len(textures), "Invalid stage texture index.")
        tint = _vector(material, "color", (1, 1, 1, 1))
        require(all(0 <= lane <= 1 for lane in tint), "Stage material tint must be between zero and one.")
        names.append(name)
        images.append(white if index is None else textures[index])
        tints.append(tint)
    return images, names, tints


def _transform(template, node, game, parent, children):
    tree = template.read_typetree()
    rotation = _vector(node, "rotation", (0, 0, 0, 1))
    require(abs(sum(value * value for value in rotation) - 1) <= 0.001, "Stage joint rotation must be a unit quaternion.")
    scale = _vector(node, "scale", (1, 1, 1))
    require(all(abs(value) > 0.00001 for value in scale), "Stage joint scale cannot be singular.")
    tree.update(m_GameObject=_pointer(game), m_Father=_pointer(parent),
                m_Children=[_pointer(child) for child in children],
                m_LocalPosition=dict(zip("xyz", _vector(node, "translation", (0, 0, 0)))),
                m_LocalRotation=dict(zip("xyzw", rotation)), m_LocalScale=dict(zip("xyz", scale)))
    return tree


def _component_paths(env, root_id, expected, shaft_paths=None):
    root = next(obj for obj in env.objects if obj.type.name == "GameObject" and obj.path_id == root_id)
    objects = root.assets_file.objects
    transform = next(objects[ref.component.m_PathID] for ref in root.read().m_Component
                     if objects[ref.component.m_PathID].type.name == "Transform")
    found = {}

    def visit(node, prefix):
        for ref in node.read().m_Children:
            child = ref.deref()
            child_ref = child.read()
            game = child_ref.m_GameObject.read()
            path = prefix + game.m_Name
            parts = {item.component.deref().type.name: item.component.deref() for item in game.m_Component}
            require(child_ref.m_Father.m_PathID == node.path_id, "A serialized stage child cannot resolve its parent.")
            found[path] = 0
            if "MeshFilter" in parts:
                mesh_object = parts["MeshFilter"].read().m_Mesh.deref()
                mesh = mesh_object.read()
                renderer = parts["MeshRenderer"].read()
                materials = renderer.m_Materials
                require(len(mesh.m_SubMeshes) == len(materials) and all(item.read() is not None for item in materials),
                        "A serialized rigid draw has incomplete mesh or material bindings.")
                found[path] = len(materials)
                if shaft_paths and path in shaft_paths:
                    require(len(materials) == 1 and renderer.m_Enabled and not renderer.m_CastShadows
                            and renderer.m_LightmapIndex == 65535, "The source shaft has an invalid renderer binding.")
                    verify_shaft_mesh(mesh_object, shaft_paths[path])
            visit(child, path + "/")

    visit(transform, "")
    require(found == expected, "The written rigid stage hierarchy did not round-trip.")


def replace_hierarchy(raw, document, textures, *, neutral_lightmap=False, emission_shader=None, emission_colors=None,
                      cube_template=None, cube_bindings=None, lights=None, specular=None, specular_textures=None,
                      laser_shader=None, shafts=None, cracker=None, no_point_lights=frozenset(), fog=None, surface=None):
    """Return UnityFS with joint-local rigid geometry and a stable stage scene identity.

    ``no_point_lights`` (default empty): {emission material: its point-light route ("forward" or "unlit")} of the
    emission materials that receive no source point light (``stage_shader_emission.POINT_LIGHT_RULE``); a set of
    names is also accepted.
    ``fog`` (default None = no fog): ``source_fog_plan``; every emission material takes the source fog
    (``stage_shader_emission.FOG_RULE``) and the receipt gains ``sourceFog``.
    """
    images, names, tints = _palette(document, textures)
    nodes, paths = _joints(document, len(images))
    expected_scene = scene_identity(raw)
    env = UnityPy.load(raw)
    objects = env.objects
    renderers = [obj for obj in objects if obj.type.name == "MeshRenderer"]
    filters = [obj for obj in objects if obj.type.name == "MeshFilter"]
    require(len(renderers) == len(filters) == 1 and not any(obj.type.name == "SkinnedMeshRenderer" for obj in objects),
            "Use a scene template with one static renderer and filter.")
    renderer, filter_ = renderers[0], filters[0]
    scene = renderer.assets_file
    filter_tree = filter_.read_typetree()
    renderer_tree = renderer.read_typetree()
    require(filter_.assets_file is scene and filter_tree["m_GameObject"] == renderer_tree["m_GameObject"]
            and not renderer_tree["m_StaticBatchInfo"]["subMeshCount"], "The stage template renderer cannot be replaced.")
    game = scene.objects[filter_tree["m_GameObject"]["m_PathID"]]
    ground = game.read_typetree()
    mesh = filter_.read().m_Mesh.deref()
    roots = [obj for obj in scene.objects.values() if obj.type.name == "Transform"
             and not obj.read().m_Father.m_PathID]
    require(len(roots) == 1 and not any(obj.type.name == "GameObject" and obj.read().m_Name == RIG_ROOT
                                        for obj in scene.objects.values()), "The stage template root is ambiguous.")
    original_root = roots[0]
    materials = _local_materials(renderer, mesh.assets_file, images, names=names, tints=tints)
    material_ids = [row["m_PathID"] for row in materials]
    programs = 0
    cubes, reflections = {}, {}
    if cube_template is not None and cube_bindings:
        for material, (source, color) in cube_bindings.items():
            if source.name not in cubes:
                side, rgba = source.rgba()
                cube = clone_rgba_cube(cube_template, side, rgba, name=source.name, target=mesh.assets_file)
                cubes[source.name] = cube.path_id, side, rgba
            reflections[material] = cubes[source.name][0], color
    require(not fog or emission_shader is not None and set(fog["materials"]) == set(emission_colors or ()),
            "The source fog covers every stage emission material (an ll3model draw fogs whatever its MAD flag).")
    if emission_shader is not None and emission_colors:
        programs = bind_stage_emission(mesh.assets_file, material_ids,
                                       emission_shader, emission_colors, reflections=reflections,
                                       lights=lights, specular=specular, specular_textures=specular_textures,
                                       no_point_lights=no_point_lights, surface=surface, fog=fog["section"] if fog else None)
        neutral_lightmap = neutral_lightmap or bool(programs)
    if laser_shader is not None:
        bind_laser_shader(mesh.assets_file, laser_shader, material_ids)
    shaft_paths, shaft_id = {}, None
    if shafts is not None:
        shaft_paths = {entry["path"]: entry for entry in shafts["emitters"]}
        require(shaft_paths and shaft_paths.keys() <= set(paths) and laser_shader is not None,
                "Source shafts need registered rig paths and the Android transparent shader template.")
        shaft_id = bind_shaft_shader(mesh.assets_file, laser_shader, material_ids, shafts["materialGates"])
    cracker_shader_id = None
    if cracker is not None:
        from stage_cracker_scene import bind_cracker_shader

        require(cracker["path"] in paths and laser_shader is not None,
                "Source particles need a stage carrier and the Android transparent shader template.")
        cracker_shader_id = bind_cracker_shader(mesh.assets_file, laser_shader, material_ids, cracker)
    lightmap = add_neutral_dldr(scene) if neutral_lightmap else None
    baked = renderer_binding(lightmap) if lightmap is not None else {"m_LightmapIndex": 65535}
    mesh_file_id = filter_tree["m_Mesh"]["m_FileID"]
    mesh_id = max(mesh.assets_file.objects) + 1
    root_id = max(scene.objects) + 1
    root_transform_id = root_id + 1
    game_ids = [root_id + 2 + 4 * index for index in range(len(nodes))]
    children = defaultdict(list)
    for index, node in enumerate(nodes):
        parent = node.get("parent")
        children[root_transform_id if parent is None else game_ids[parent] + 1].append(game_ids[index] + 1)

    parent_tree = original_root.read_typetree()
    parent_tree["m_Children"].append(_pointer(root_transform_id))
    original_root.save_typetree(parent_tree)
    _append_object(game, root_id, {**ground, "m_Name": RIG_ROOT, "m_Component": [{"component": _pointer(root_transform_id)}]})
    _append_object(original_root, root_transform_id, _transform(original_root, {}, root_id, original_root.path_id,
                                                                children[root_transform_id]))
    game.save_typetree({**ground, "m_IsActive": False})

    vertices = triangles = draws = 0
    expected, imported_renderers = {}, []
    for node, path, game_id in zip(nodes, paths, game_ids):
        transform_id, filter_id, renderer_id = range(game_id + 1, game_id + 4)
        parent = node.get("parent")
        parent_id = root_transform_id if parent is None else game_ids[parent] + 1
        _append_object(original_root, transform_id, _transform(original_root, node, game_id, parent_id, children[transform_id]))
        components = [transform_id]
        parts = node.get("submeshes", [])
        expected[path] = len(parts)
        if parts:
            indexes = [part["material"] for part in parts]
            geometry = {"submeshes": [{key: value for key, value in part.items() if key != "material"} for part in parts]}
            new_mesh = _append_object(mesh, mesh_id)
            readable = node.get("readable", False)
            bounds = serialized_bounds(shaft_paths[path]) if path in shaft_paths else None
            if cracker is not None and path == cracker["path"]:
                bounds = cracker["bounds"]
            counts = _write_geometry(new_mesh, geometry, len(parts), name=node["name"], readable=readable,
                                     local_bounds=bounds, uv_float32=True)
            vertices += counts[0]
            triangles += counts[1]
            draws += len(parts)
            require(vertices <= MAX_VERTICES and triangles <= MAX_TRIANGLES, "The rigid stage exceeds the supported geometry size.")
            _append_object(filter_, filter_id, {**filter_tree, "m_GameObject": _pointer(game_id),
                                                "m_Mesh": _pointer(mesh_id, mesh_file_id)})
            if bounds is not None:
                draw_binding = {"m_LightmapIndex": 65535, "m_Enabled": True, "m_CastShadows": 0, "m_ReceiveShadows": 0}
            elif readable and laser_shader is not None:
                draw_binding = {"m_LightmapIndex": 65535, "m_Enabled": False}
            else:
                draw_binding = baked
            _append_object(renderer, renderer_id, {**renderer_tree, "m_GameObject": _pointer(game_id),
                                                   "m_Materials": [materials[index] for index in indexes],
                                                   **draw_binding})
            if bounds is None and (not readable or laser_shader is None):
                imported_renderers.append(renderer_id)
            mesh_id += 1
            components += [filter_id, renderer_id]
        _append_object(game, game_id, {**ground, "m_Name": node["name"],
                                      "m_Component": [{"component": _pointer(path)} for path in components]})

    written = env.file.save(packer="lz4")
    require(scene_identity(written) == expected_scene, "The written rig changed the original stage scene identity.")
    reopened = UnityPy.load(written)
    _component_paths(reopened, root_id, expected, shaft_paths)
    receipt = {"root": RIG_ROOT, "joints": len(nodes), "draws": draws, "vertices": vertices, "triangles": triangles}
    sizes = [image.size for image in images]
    bound_specular = {texture for _, texture in (specular or {}).values() if texture is not None} if programs else ()
    for key in sorted(bound_specular):
        with Image.open(BytesIO(specular_textures[key]), formats=["PNG"]) as image:
            sizes.append(image.size)
    device_check = texture_edge_device_check(sizes)
    if device_check is not None:
        receipt["deviceChecks"] = [device_check]
    if lightmap is not None:
        scene_file = next(file for file in reopened.assets if file.name == scene.name)
        verify_neutral_dldr(scene_file, lightmap, imported_renderers)
        receipt["neutralLightmap"] = lightmap
    if programs:
        receipt["emissionPrograms"] = programs
        receipt["emissionMaterials"] = len(emission_colors)
        if lights is not None:
            receipt["sourceStageLights"] = sum(bool(row.get("light", {}).get("groupMask", 0) & 1) for row in lights)
            receipt["specularMaterials"] = len(specular or {})
            prepass = prepass_point_lights(lights)
            skipped = sum(row.get("light", {}).get("kind") == "point" for row in lights) - len(prepass)
            withheld = sorted(no_point_lights) if prepass else []
            routes = no_point_lights if isinstance(no_point_lights, dict) else {}
            if skipped or withheld or len(prepass) > 2:
                receipt["sourcePointLights"] = {
                    "rule": POINT_LIGHT_RULE, "prepass": len(prepass), "skipped": skipped,
                    "withheldMaterials": withheld,
                    **({"withheldRoutes": {name: routes[name] for name in withheld}} if routes and withheld else {}),
                    **({"property": POINT_LIGHTS_PROPERTY} if withheld else {})}
    if fog:
        require(programs, "The source fog needs the stage emission shader.")
        section = fog["section"]
        receipt["sourceFog"] = {
            "rule": FOG_RULE, **{key: section[key] for key in ("nearColor", "farColor", "near", "far", "intensity")},
            "materials": sorted(fog["materials"]), "unrealized": dict(sorted(fog["unrealized"].items())),
            "unfogged": dict(sorted(fog["unfogged"].items())),
            **({"portMaterials": dict(sorted(fog["portMaterials"].items()))} if fog.get("portMaterials") else {})}
    if cubes or shaft_id is not None or cracker_shader_id is not None:
        assets_file = next(file for file in reopened.assets if file.name == mesh.assets_file.name)
    if cubes:
        for path_id, side, rgba in cubes.values():
            verify_rgba_cube(assets_file.objects[path_id], side, rgba)
        receipt.update(cubeTextures=len(cubes), cubeMaterials=len(reflections))
    if shaft_id is not None:
        verify_shaft_shader(assets_file, shaft_id, material_ids, shafts["materialGates"])
        receipt.update(shaftMeshes=len(shaft_paths), shaftMaterials=len(shafts["materialGates"]))
    if cracker_shader_id is not None:
        from stage_cracker_clock import cracker_clock_curve
        from stage_cracker_scene import verify_cracker_binding
        from stage_timeline_transforms import transform_tree

        verify_cracker_binding(assets_file, material_ids, cracker_shader_id, cracker)
        rig, _, transforms, _ = transform_tree(reopened)
        receipt["crackerClock"] = cracker_clock_curve(
            rig.assets_file, transforms, cracker["existingCurves"], cracker["anchors"], cracker["windows"],
            cracker["duration"], table_rows=len(cracker["trajectories"]))
        receipt["crackerCueSeconds"] = [window["start"] for window in cracker["windows"]]
    return written, receipt


def _fragment_program(name, source):
    """The MAD pixel program of a stage material: its one fragment ``madPrograms`` row, else (a source read without
    them) its one ``gEmissionByShader`` program; None for a program-less row."""
    rows = source.get("madPrograms")
    if rows is not None:
        programs = [row["shader"] for row in rows if row["kind"] == "fragment"]
    else:
        programs = [row["shader"] for row in source.get("gEmissionByShader", ())]
    require(len(programs) <= 1, f"{name} binds more than one MAD pixel program.")
    return programs[0] if programs else None


def point_light_routes(render_states, sources, names):
    """{material: point-light route} of ``names`` (ModTools ``point_light_route``, ``POINT_LIGHT_RULE``): "prepass"
    (every prepass point light), "forward" (a blended lit ll3model or water draw: none), "unlit" (lighting flag off,
    ll3monitor: none) or None (not decoded)."""
    from webtools.core.sifac_stage_emission import decode_mad_render_state
    from webtools.core.sifac_stage_lighting import point_light_route

    require(set(names) <= render_states.keys(), "A stage emission material has no MAD render state.")
    return {name: point_light_route(_fragment_program(name, (sources or {}).get(name) or {}),
                                    decode_mad_render_state(render_states[name])) for name in names}


def withheld_point_light_materials(render_states, sources, names):
    """{material: route} of the materials of ``names`` that receive no source point light (``POINT_LIGHT_RULE``: a
    forward or unlit route). A material whose route is not decoded is refused."""
    routes = point_light_routes(render_states, sources, names)
    unknown = sorted(name for name, route in routes.items() if route is None)
    require(not unknown, f"The point-light path of {', '.join(unknown)} is not decoded (POINT_LIGHT_RULE), and the "
                         "stage has point lights.")
    return {name: route for name, route in sorted(routes.items()) if route != "prepass"}


def stage_fog_section(stage):
    """The stage's LGT fogData section when it fogs (intensity > 0), else None."""
    section = stage.get("sourceLighting", {}).get("light", {}).get("sections", {}).get("fogData")
    if section is None or "intensity" not in section:
        return None
    return section if section["intensity"] != 0 else None


def _port_materials():
    """The materials the port adds to a SIFAC stage, which have no MAD row."""
    from stage_cracker_scene import CRACKER_MATERIAL
    from stage_laser_scene import MATERIAL as LASER_MATERIAL
    from stage_shaft_scene import MATERIAL as SHAFT_MATERIAL

    return {LASER_MATERIAL: "laser beam", SHAFT_MATERIAL: "spotlight shaft", CRACKER_MATERIAL: "cracker particles"}


# The program-less builtin fsh (SARC mask 0x84031f) keeps variant key bit 2: key 0x5 fogs (vFogParam, distance and
# the row-3 height term), key 0x1 does not.
PROGRAM_LESS_FOGGED = ("program-less with F & 4 set: the builtin fsh program fogs it (key bit 2, fsh key 0x5); the "
                       "port's builtin path draws no fog")
PROGRAM_LESS_UNFOGGED = "program-less with F & 4 clear: the builtin fsh program draws it unfogged (key 0x1)"
_PROGRAM_ROWS = ("gEmissionByShader", "gEnvironmentByShader", "madSpecularByShader")


def source_fog_plan(section, render_states, emission_names, drawn, emission_sources=None):
    """The source fog of a stage (``stage_shader_emission.FOG_RULE``), or None when the stage does not fog
    (``section`` None): {"section", "materials" (the stage emission materials, all fogged), "unrealized" ({drawn
    material the source fogs and the port does not: reason}), "unfogged" ({drawn material the source does not fog:
    reason}), "portMaterials" ({drawn material the port adds: reason})}.

    A draw with a pixel program is fogged when the program reads vFogParam (``program_fog``: ll3model, fur_simple,
    ll3monitor, sea, water), whatever its MAD fog flag; ll3model_nofog never is. A program-less draw (the builtin fsh)
    is fogged only when F & 4 is set. A drawn material whose pixel programs are not classified or disagree, or a stage
    emission material that would not be fogged, refuses the stage. A material the port adds (laser beam, spotlight
    shaft, cracker particles) has no MAD row; whether the source fogs that draw is not traced, so it is left unfogged
    and listed."""
    from webtools.core.sifac_stage_emission import decode_mad_render_state

    if section is None:
        return None
    added = _port_materials()
    port = {name: f"the port's {added[name]} has no MAD row; whether the source fogs that draw is not traced"
            for name in drawn if name in added}
    drawn = [name for name in drawn if name not in port]
    require(set(drawn) <= render_states.keys(), "A drawn stage material has no MAD render state.")
    sources = emission_sources or {}
    materials, unrealized, unfogged = set(), {}, {}
    for name in drawn:
        row = decode_mad_render_state(render_states[name])
        source = sources.get(name) or {}
        programs = sorted({entry["shader"] for key in _PROGRAM_ROWS for entry in source.get(key, ())})
        if row["programLess"]:
            require(not programs, f"The program-less MAD row of {name} has program uniforms ({', '.join(programs)}).")
            if row["fog"]:
                unrealized[name] = PROGRAM_LESS_FOGGED
            else:
                unfogged[name] = PROGRAM_LESS_UNFOGGED
            continue
        fogs = {program_fog(program) for program in programs}
        require(programs and None not in fogs and len(fogs) == 1,
                f"The source fog of {name} is not known: its pixel programs ({', '.join(programs) or 'none'}) are not "
                "one classified kind.")
        if not fogs.pop():
            unfogged[name] = f"its program never fogs ({', '.join(programs)})"
        elif name in emission_names:
            materials.add(name)
        else:
            unrealized[name] = f"its program fogs ({', '.join(programs)}) and is not on the stage emission shader"
    missing = sorted(set(emission_names) - materials)
    require(not missing, f"The stage emission materials {', '.join(missing)} are not drawn fogged ll3model rows.")
    return {"section": section, "materials": frozenset(materials), "unrealized": unrealized, "unfogged": unfogged,
            "portMaterials": port}


# A named program texture without a file is unbound like an absent name (ModTools UNBOUND_TEXTURE_RULE, r21 M8 / M9):
# ModTools drops its specular and environment bindings, so a stage emission material samples StageSurfaceNeutral
# for that specular map; the port binds no source normal, mask or lightmap texture in any case.
UNBOUND_BINDING = ("unbound like an absent name: no specular or environment binding (a stage emission material "
                   "samples StageSurfaceNeutral for its specular map); the port binds no source normal, mask or "
                   "lightmap texture")


def replace_sifac_stage(stock, stage, *, emission_shader=None, neutral_lightmap=False, cube_template=None,
                        source_lighting=False, laser_shader=None, shafts=None, cracker=None, render_states=None):
    """Use a stage imported by the workbench directly in a Unity scene.

    ``render_states`` (``sifac_stage_source.read_material_render_states``): needed with ``source_lighting`` when the
    stage has a point light that a prepass draw receives; its emission materials on a forward or unlit route then
    receive none (``withheld_point_light_materials``). Also needed with ``source_lighting`` and emission materials when the stage fogs
    (LGT fogData intensity > 0): every emission material takes the source fog and the other drawn materials are
    listed (``source_fog_plan``: a program-less row fogs only with its MAD fog flag); the receipt then gains
    ``sourceFog``.
    """
    document = stage["hierarchy"]
    colors, cube_bindings, specular = {}, {}, {}
    lights = stage["sourceLighting"].get("light", {}).get("records", ()) if source_lighting else None
    if emission_shader is not None:
        palette = []
        for item in document["materials"]:
            name = item["name"]
            source = stage["sourceMaterialEmission"].get(name)
            palette.append({**item, "color": source["vModifierRgba"]} if source is not None else item)
            rgba = source_emission_rgba(name, source)
            if rgba is None:
                continue
            program = source["gEmissionByShader"][0]["shader"]
            colors[name] = rgba
            if cube_template is not None:
                cube_name = source.get("environmentTexture")
                env = [row["rgba"] for row in source.get("gEnvironmentByShader", ()) if row["shader"] == program]
                if cube_name in stage["cubeTextures"] and len(env) == 1:
                    cube_bindings[name] = stage["cubeTextures"][cube_name], env[0][:3]
            if source_lighting:
                gloss = [row for row in source.get("madSpecularByShader", ()) if row["shader"] == program]
                if len(gloss) == 1:
                    specular[name] = ((*gloss[0]["rgb"], gloss[0]["exponent"]), source.get("specularTexture"))
        document = {**document, "materials": palette}
    withheld = frozenset()
    if lights is not None and colors and prepass_point_lights(lights):
        require(render_states is not None, "Source point lights need the MAD render states of the stage materials: a "
                                           "forward or unlit material receives none.")
        withheld = withheld_point_light_materials(render_states, stage["sourceMaterialEmission"], colors)
    fog = None
    section = stage_fog_section(stage) if lights is not None and colors else None
    if section is not None:
        require(render_states is not None, "The source fog needs the MAD render states of the stage materials: a "
                                           "program-less row fogs only with its fog flag.")
        fog = source_fog_plan(section, render_states, colors.keys(), [row["name"] for row in document["materials"]],
                              stage["sourceMaterialEmission"])
    from stage_surface_response import resolve
    surface = resolve(stage.get("sourceSurface"), withheld, specular, colors)
    with ExitStack() as stack:
        images = [stack.enter_context(Image.open(BytesIO(png), formats=["PNG"])) for png in stage["textures"]]
        written, receipt = replace_hierarchy(stock, document, images, neutral_lightmap=neutral_lightmap,
                                             emission_shader=emission_shader, emission_colors=colors,
                                             cube_template=cube_template, cube_bindings=cube_bindings,
                                             lights=lights, specular=specular,
                                             specular_textures=stage.get("specularTextures"),
                                             laser_shader=laser_shader, shafts=shafts, cracker=cracker,
                                             no_point_lights=withheld, fog=fog, surface=surface)
    if surface:
        receipt["sourceSurface"] = surface
    drawn = {row["name"] for row in document["materials"]}
    unbound = [row for row in stage.get("unboundTextures", ()) if row["material"] in drawn]
    if unbound:
        from webtools.core.sifac_stage_source import UNBOUND_TEXTURE_RULE

        receipt["unboundTextures"] = {"rule": UNBOUND_TEXTURE_RULE, "binding": UNBOUND_BINDING, "rows": unbound}
    return written, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("stock-pack", "catalog", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--hierarchy", type=Path)
    inputs.add_argument("--sifac-stage", type=Path)
    parser.add_argument("--texture", type=Path, action="append", default=[])
    parser.add_argument("--emission-shader", type=Path)
    parser.add_argument("--cubemap-template", type=Path)
    parser.add_argument("--source-lighting", action="store_true")
    parser.add_argument("--neutral-lightmap", action="store_true", help="Bind imported AS/Stage draws to a neutral dLDR map.")
    args = parser.parse_args()
    require(len(args.texture) <= MAX_MATERIALS, "Unsupported number of stage material textures.")
    raw = read_stock_stage(args.stock_pack, args.catalog)
    if args.sifac_stage:
        from webtools.core.sifac_stage_source import load_native, read_material_render_states

        require(not args.texture, "A SIFAC stage uses the textures in its original PAC.")
        shader, cube = None, None
        if args.emission_shader:
            shader_bundle = native._read(args.emission_shader, args.emission_shader.suffix, 16 << 20)
            shaders = [obj for obj in UnityPy.load(shader_bundle).objects if obj.type.name == "Shader"
                       and obj.read().m_ParsedForm.m_Name == "AS/Stage"]
            require(len(shaders) == 1, "Choose the original Android AS/Stage shader bundle.")
            shader, = shaders
        if args.cubemap_template:
            require(shader is not None, "Cubemap material bindings need the compatible Android Stage shader.")
            template = native._read(args.cubemap_template, args.cubemap_template.suffix, 16 << 20)
            cubes = [obj for obj in UnityPy.load(template).objects if obj.type.name == "Cubemap"]
            require(len(cubes) == 1, "Choose an original Android stage bundle with one cubemap.")
            cube, = cubes
        require(not args.source_lighting or shader is not None, "Source lights need the compatible Android Stage shader.")
        written, result = replace_sifac_stage(raw, load_native(args.sifac_stage), emission_shader=shader,
                                               neutral_lightmap=args.neutral_lightmap or shader is not None,
                                               cube_template=cube, source_lighting=args.source_lighting,
                                               render_states=read_material_render_states(args.sifac_stage)
                                               if args.source_lighting else None)
    else:
        require(args.emission_shader is None and args.cubemap_template is None and not args.source_lighting,
                "Choose a SIFAC stage PAC to use its original stage material bindings.")
        document = json.loads(native._read(args.hierarchy, ".json", 32 << 20))
        written, result = replace_hierarchy(raw, document, _load_pngs(args.texture), neutral_lightmap=args.neutral_lightmap)
    with args.output.open("xb") as output:
        output.write(written)
    print(json.dumps({**result, "sha256": hashlib.sha256(written).hexdigest()}))


if __name__ == "__main__":
    main()
