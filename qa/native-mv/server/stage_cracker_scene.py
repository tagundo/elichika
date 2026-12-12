"""Author the mesh inputs for the original 0540 source particle samples."""

from io import BytesIO
from math import hypot

import numpy as np
from PIL import Image

from stage_cracker_clock import CLOCK_NODE
from stage_scene_fixture import require


CRACKER_MATERIAL = "SIFAC0540Cracker"
SLOTS = 80                  # the registered 0540 fixture: 2 cues x 2 anchors x 40 particles
MAX_SLOTS = 1024            # the shader reads the slot count from the trajectory texture width (2 texels a slot)
_ATLAS_EDGE = 256
_HALF_SIZE = (.02, .03)
_CORNERS = ((-1., -1.), (1., -1.), (-1., 1.), (1., 1.))


def _carrier(material, tint_by_slot):
    positions, uv, colors, triangles = [], [], [], []
    for slot, tint in enumerate(tint_by_slot):
        vertex = len(positions)
        for x, y in _CORNERS:
            positions.append([x, y, float(slot)])
            uv.append([(x + 1.) / 2., (y + 1.) / 2.])
            colors.append(list(tint))
        triangles.extend([[vertex, vertex + 1, vertex + 2], [vertex + 1, vertex + 3, vertex + 2]])
    return {"positions": positions, "uv0": uv, "colors": colors, "triangles": triangles,
            "material": material}


def add_cracker_geometry(stage, trajectories, atlas_rgba, tint_by_slot):
    """Mount one camera-facing carrier under the stage's verified rigid basis.

    ``trajectories`` holds two texels per particle slot (the registered fixture has ``SLOTS``; an engine-song build
    has as many as its cues spawn, up to ``MAX_SLOTS``) and ``tint_by_slot`` one RGBA tint per slot."""
    require(isinstance(trajectories, np.ndarray) and trajectories.dtype == np.float32
            and trajectories.ndim == 3 and trajectories.shape[2] == 4 and trajectories.shape[1] % 2 == 0
            and 2 <= trajectories.shape[1] <= 2 * MAX_SLOTS
            and 1 <= len(trajectories) < 8192 and np.isfinite(trajectories).all(),
            "The cracker trajectory table has an invalid native texture shape.")
    slots = trajectories.shape[1] // 2
    require(isinstance(atlas_rgba, bytes) and len(atlas_rgba) == _ATLAS_EDGE * _ATLAS_EDGE * 4,
            "The source cracker atlas lacks its exact RGBA pixels.")
    tints = np.asarray(tint_by_slot, dtype=np.float64)
    require(tints.shape == (slots, 4) and np.isfinite(tints).all()
            and tints.min() >= 0 and tints.max() <= 1 and (tints[:, 3] == 1).all(),
            "Each cracker slot needs its original primary tint.")

    center_and_alpha, orientation = trajectories[:, ::2], trajectories[:, 1::2]
    flags = orientation[..., 3]
    live = flags == 1
    alpha = center_and_alpha[..., 3]
    tiles = orientation[..., 2][live]
    require(live.any() and np.isin(flags, [0, 1]).all() and (alpha[~live] == 0).all()
            and (0 <= alpha).all() and (alpha <= 1).all() and (0 <= tiles).all()
            and (tiles <= 15).all() and (np.floor(tiles) == tiles).all(),
            "The cracker samples have an invalid activity, alpha, or atlas state.")

    # The carrier's X scale encodes the native sample row. A symmetric bound
    # grows on that axis as the shader removes the clock scale from its centers.
    extent = np.max(np.abs(center_and_alpha[..., :3][live]), axis=0) + hypot(*_HALF_SIZE)
    require((extent <= 1000).all(), "The cracker trajectories exceed the supported stage bounds.")
    document = stage["hierarchy"]
    require(all(row["name"] != CLOCK_NODE for row in document["nodes"])
            and all(row["name"] != CRACKER_MATERIAL for row in document["materials"]),
            "The stage already has a cracker carrier.")
    draw = _carrier(len(document["materials"]), tints)
    node = {"name": CLOCK_NODE, "parent": None, "submeshes": [draw]}
    material = {"name": CRACKER_MATERIAL, "texture": len(stage["textures"]), "color": [1., 1., 1., 1.]}
    png = BytesIO()
    Image.frombytes("RGBA", (_ATLAS_EDGE, _ATLAS_EDGE), atlas_rgba).save(png, format="PNG")
    expanded = {**document, "nodes": [*document["nodes"], node],
                "materials": [*document["materials"], material]}
    payload = {"path": CLOCK_NODE, "materialIndex": draw["material"], "trajectories": trajectories,
               "bounds": {"m_Center": dict.fromkeys("xyz", 0.), "m_Extent": dict(zip("xyz", map(float, extent)))}}
    return {**stage, "hierarchy": expanded, "textures": [*stage["textures"], png.getvalue()]}, payload


def bind_cracker_shader(file, stock_shader, material_ids, payload):
    """Attach the verified source atlas and linear trajectory table to the carrier."""
    from stage_cracker_program import ATLAS_PROPERTY, TRAJECTORY_PROPERTY, make_cracker_shader
    from stage_particle_atlas import bind_particle_atlas
    from stage_shader_emission import _append, _current_tree
    from stage_trajectory_texture import append_trajectory_texture

    material = file.objects[material_ids[payload["materialIndex"]]]
    require(_current_tree(material)["m_Name"] == CRACKER_MATERIAL, "The particle carrier has a different material.")
    atlas = bind_particle_atlas(material, filter_mode=1, wrap_u=0, wrap_v=0, color_space=payload["atlasColorSpace"])
    atlas_data = _current_tree(atlas)
    require(atlas_data["m_Width"] == atlas_data["m_Height"] == _ATLAS_EDGE,
            "The source cracker atlas changed during stage serialization.")
    tree = _current_tree(material)
    saved = tree["m_SavedProperties"]
    atlas_link = dict(saved["m_TexEnvs"])[ATLAS_PROPERTY]

    trajectory = append_trajectory_texture(atlas, payload["trajectories"], name="SIFAC0540CrackerTrajectories")
    trajectory_link = {"m_Texture": {"m_FileID": 0, "m_PathID": trajectory.path_id},
                       "m_Scale": {"x": 1., "y": 1.}, "m_Offset": {"x": 0., "y": 0.}}
    shader_id = max(file.objects) + 1
    file.types.append(stock_shader.serialized_type)
    _append(file, stock_shader, shader_id, make_cracker_shader(stock_shader), len(file.types) - 1)
    saved.update(m_TexEnvs=[(ATLAS_PROPERTY, atlas_link), (TRAJECTORY_PROPERTY, trajectory_link)], m_Floats=[], m_Colors=[])
    tree.update(m_Shader={"m_FileID": 0, "m_PathID": shader_id}, m_ShaderKeywords="_VERTEX_COLOR_ON",
                m_CustomRenderQueue=3000)
    material.save_typetree(tree)
    return shader_id


def verify_cracker_binding(file, material_ids, shader_id, payload):
    from stage_cracker_program import ATLAS_PROPERTY, CRACKER_SHADER, TRAJECTORY_PROPERTY
    from stage_trajectory_texture import _payload

    shader = file.objects[shader_id].read_typetree(check_read=True)
    require(shader["m_ParsedForm"]["m_Name"] == CRACKER_SHADER and shader["platforms"] == [9],
            "The serialized cracker shader lost its Android program.")
    material = file.objects[material_ids[payload["materialIndex"]]].read_typetree(check_read=True)
    require(material["m_Shader"] == {"m_FileID": 0, "m_PathID": shader_id},
            "The original particle carrier cannot resolve its shader.")
    textures = {name: file.objects[entry["m_Texture"]["m_PathID"]]
                for name, entry in material["m_SavedProperties"]["m_TexEnvs"]}
    require(textures.keys() == {ATLAS_PROPERTY, TRAJECTORY_PROPERTY}, "The particle shader needs both native textures.")
    width, height, pixels = _payload(payload["trajectories"])
    trajectory = textures[TRAJECTORY_PROPERTY].read_typetree(check_read=True)
    require(trajectory["m_Width"] == width and trajectory["m_Height"] == height
            and trajectory["m_TextureFormat"] == 20 and trajectory["m_ColorSpace"] == 0
            and trajectory["m_MipCount"] == 1 and trajectory["image data"] == pixels,
            "The source trajectory texture did not retain its exact float rows.")
    atlas = textures[ATLAS_PROPERTY].read_typetree(check_read=True)
    settings = atlas["m_TextureSettings"]
    require(atlas["m_MipCount"] == 1 and atlas["m_ColorSpace"] == payload["atlasColorSpace"]
            and settings["m_FilterMode"] == 1
            and settings["m_WrapU"] == settings["m_WrapV"] == 0,
            "The native source atlas lost its original base-mip sampler.")
