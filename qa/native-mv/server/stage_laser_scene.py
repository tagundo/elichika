"""Attach the decoded crossed-ray meshes and their original additive blend state."""

from io import BytesIO

from PIL import Image

from stage_laser_emitters import BEAM, place
from stage_shader_emission import _append, _current_tree


MATERIAL = "SIFACStageBeam"


def add_laser_meshes(stage, schedule, texture):
    from webtools.core.sifac_native_laser import sample_preset

    hierarchy = stage["hierarchy"]
    nodes = hierarchy["nodes"].copy()
    materials = hierarchy["materials"].copy()
    if any(row["name"] == MATERIAL for row in materials):
        raise ValueError("The stage already contains its imported laser material.")
    material = len(materials)
    materials.append({"name": MATERIAL, "texture": len(stage["textures"]), "color": [1., 1., 1., 1.]})
    paths = []
    for node in nodes:
        parent, name = node["parent"], node["name"]
        paths.append(name if parent is None else paths[parent] + "/" + name)
    emitters = []
    # One draw, path and name per emitter; several emitters on one joint get identity carriers (stage_laser_emitters).
    for emitter, (parent, carrier, beam, name) in zip(schedule["emitters"], place(paths, schedule["emitters"])):
        preset = schedule["presets"][emitter["preset"]]
        rays = sample_preset(preset, 0)
        if not rays:
            raise ValueError("The source beam preset has no initial visible geometry.")
        positions, uv, colors, triangles = [], [], [], []
        for row in rays:
            start = len(positions)
            positions.extend([x, y, -z] for x, y, z in row["positions"])
            uv.extend([u, 1. - v] for u, v in row["uv0"])
            colors.extend([value / 255 for value in rgba] for rgba in row["colors"])
            indices = row["indices"]
            for offset in range(0, len(indices), 3):
                a, b, c = indices[offset:offset + 3]
                triangles.append([start + a, start + c, start + b])
        draw = {"positions": positions, "triangles": triangles, "colors": colors, "uv0": uv, "material": material}
        if carrier is not None:
            nodes.append({"name": carrier, "parent": parent})
            parent = len(nodes) - 1
        nodes.append({"name": BEAM, "parent": parent, "readable": True, "submeshes": [draw]})
        emitters.append({**emitter, "path": beam, "name": name})
    png = BytesIO()
    with Image.frombytes("RGBA", (texture["width"], texture["height"]), texture["rgba"]) as image:
        image.save(png, format="PNG", compress_level=1)
    return {**stage, "hierarchy": {"nodes": nodes, "materials": materials},
            "textures": [*stage["textures"], png.getvalue()]}, {**schedule, "emitters": emitters}


def bind_laser_shader(file, family, material_ids):
    selected = [(file.objects[path], _current_tree(file.objects[path])) for path in material_ids]
    layouts = [(obj, tree) for obj, tree in selected if tree["m_Name"] == MATERIAL]
    if len(layouts) != 1:
        raise ValueError("The native source laser needs one unique shared Beam material.")
    material, mat = layouts[0]
    shader = family.read_typetree(check_read=True)
    parsed = shader["m_ParsedForm"]
    if (parsed["m_Name"] != "AS/General/Transparent" or shader["platforms"] != [9]
            or shader["m_NonModifiableTextures"] or int(family.assets_file.target_platform) != 13):
        raise ValueError("Choose the compatible Android transparent source shader template.")
    states = [item["m_State"] for group in parsed["m_SubShaders"] for item in group["m_Passes"]]
    if len(states) != 1 or states[0]["rtBlend0"]["srcBlend"]["name"] != "_BlendSrc":
        raise ValueError("The native Beam shader has an incompatible render pass.")
    state, = states
    for field, value in (("srcBlend", 5.), ("destBlend", 1.), ("srcBlendAlpha", 8.), ("destBlendAlpha", 1.),
                         ("blendOp", 0.), ("blendOpAlpha", 0.)):
        state["rtBlend0"][field] = {"val": value, "name": "<noninit>"}
    for field, value in (("zTest", 4.), ("zWrite", 0.), ("culling", 0.)):
        state[field] = {"val": value, "name": "<noninit>"}
    shader.update(m_Name="Elichika/StageLaser", m_Dependencies=[])
    parsed.update(m_Name="Elichika/StageLaser", m_FallbackName="")
    shader_id = max(file.objects) + 1
    file.types.append(family.serialized_type)
    _append(file, family, shader_id, shader, len(file.types) - 1)
    mat.update(m_Shader={"m_FileID": 0, "m_PathID": shader_id}, m_ShaderKeywords="_VERTEX_COLOR_ON", m_CustomRenderQueue=3000)
    material.save_typetree(mat)
