"""Author the mesh inputs for the original 0540 source particle samples."""

from io import BytesIO
from math import hypot

import numpy as np
from PIL import Image

from stage_cracker_clock import CLOCK_NODE
from stage_scene_fixture import require


CRACKER_MATERIAL = "SIFAC0540Cracker"
SLOTS = 80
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
    """Mount one camera-facing carrier under the stage's verified rigid basis."""
    require(isinstance(trajectories, np.ndarray) and trajectories.dtype == np.float32
            and trajectories.ndim == 3 and trajectories.shape[1:] == (SLOTS * 2, 4)
            and 1 <= len(trajectories) < 8192 and np.isfinite(trajectories).all(),
            "The cracker trajectory table has an invalid native texture shape.")
    require(isinstance(atlas_rgba, bytes) and len(atlas_rgba) == _ATLAS_EDGE * _ATLAS_EDGE * 4,
            "The source cracker atlas lacks its exact RGBA pixels.")
    tints = np.asarray(tint_by_slot, dtype=np.float64)
    require(tints.shape == (SLOTS, 4) and np.isfinite(tints).all()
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
