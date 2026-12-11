"""Bake the SIFAC near-camera node fade into per-renderer ``_NodeAlpha`` material curves (adapter A11, gap C14).

``webtools.core.sifac_stage_node_fade`` simulates the eboot rule (R18 D1c c14) for every node whose MAD row sets
the near distance (w2 & 4, node flag 0x800) on the MV camera, one step per 60 Hz song frame, measured from the draw's
bounding-sphere centre in stage space (``centre``; ANALYSIS2 2026-12-11 A1: entry+0x80 = sphere centre x node world
matrix, 0x46d910). This module turns each node's alpha bytes into one Unity float material curve on that node's
renderer:

- keys at the frames where the alpha's slope changes (``linear_keys``), time ``n / 60`` and value ``alpha / 255``,
  with linear tangents, so the curve equals the simulated byte at every song frame (``round(v * 255)``);
- the binding is the MeshRenderer float lane, ``(crc32("_NodeAlpha") & 0x0FFFFFFF) | 8 << 28`` (family 2,
  channel 0; ModTools ``mv_studio_stage_overlay`` decodes stock float bindings such as 10120 sky_01
  ``_BlendRate`` this way);
- the property is separate from the cue-fade ``_TintColor`` curves, which stay as they are; the builtin unlit
  program multiplies it into the fragment alpha (``stage_material_blend.NODE_ALPHA_RULE``).

Refused rather than guessed: a node whose renderer is not one plain draw of its source material, and a node whose
NODE chain the port animates (its sphere centre would move; the simulation assumes the static centre).
"""

from collections import Counter
from hashlib import sha256
import struct
from zlib import crc32

from stage_scene_fixture import require
from stage_scene_hierarchy import _joints
from stage_scene_motion import MAX_KEYS, _encode_curves, _number
from stage_timeline_transforms import pptr


NODE_ALPHA = "_NodeAlpha"
FLOAT_LANE = 8
SCHEMA = "sifac-node-near-fade/1"
NOT_MODELLED = (
    "frustum cull of the draw's bounding box (0x46bd50 sets entry+0xac = 1 when the box around the same sphere "
    "centre, radius NODE+0x58 x the largest world row length (0x46da0b, 0x46da1e), is outside the view; the draw "
    "then vanishes in the source): needs the camera frustum, not traced (C14 side finding, ANALYSIS2 6.1)",
    "8-bit Mod product: the engine multiplies node and material alpha bytes as (a*b)>>8 (0x46c7eb, LUT 0xe8c0b4); "
    "Unity multiplies floats, which differs by at most 2/255 on the partial-alpha frames only",
    "far fade (MAD w2 & 8): refused by the reader, not traced")


def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def node_alpha_binding(path):
    """The MeshRenderer float material binding of ``_NodeAlpha`` on the renderer at ``path``."""
    return {"path": crc32(path.encode("utf-8")), "attribute": (crc32(NODE_ALPHA.encode("ascii")) & 0x0FFFFFFF)
            | FLOAT_LANE << 28, "script": pptr(), "typeID": 23, "customType": 22, "isPPtrCurve": 0}


def alpha_keys(linear_keys):
    """[time, value, in, out] keys from (frame, alpha byte) keys: time n/60, value a/255, linear tangents.

    The slopes use the float32 times and values the clip stores, so each Hermite segment is the straight line.
    """
    stamps = [(_f32(frame / 60), _f32(alpha / 255)) for frame, alpha in linear_keys]
    slopes = [(right[1] - left[1]) / (right[0] - left[0]) for left, right in zip(stamps, stamps[1:])]
    require(all(right[0] > left[0] for left, right in zip(stamps, stamps[1:])),
            "Two node alpha keys share one Unity float timestamp.")
    return [[frame / 60, alpha / 255, slopes[index - 1] if index else 0., slopes[index] if index < len(slopes) else 0.]
            for index, (frame, alpha) in enumerate(linear_keys)]


def node_alpha_curves(compiled, hierarchy, duration, transform_curves=()):
    """Return the ``nodeAlphaCurves`` of the motion document and the receipt rows, one per near-fade node.

    ``compiled`` is ``compile_near_fades``; ``hierarchy`` the stage hierarchy document; ``transform_curves`` the
    document's transform curves (a curve on the node chain is refused).
    """
    materials = [row["name"] for row in hierarchy.get("materials", [])]
    nodes, paths = _joints(hierarchy, len(materials))
    by_path = Counter(paths)
    animated = {curve["path"] for curve in transform_curves}
    curves, rows = [], []
    last = _f32(duration)
    for fade in compiled["nodes"]:
        path = "/".join(reversed(fade["chain"]))
        require(by_path[path] == 1, f"The near-fade node '{fade['node']}' has no unique stage joint.")
        node = nodes[paths.index(path)]
        parts = node.get("submeshes", [])
        require(len(parts) == 1 and materials[parts[0]["material"]] == fade["material"],
                f"The near-fade node '{fade['node']}' is not one draw of its source material.")
        chain = {"/".join(reversed(fade["chain"][index:])) for index in range(len(fade["chain"]))}
        require(not chain & animated, f"The near-fade node chain of '{fade['node']}' is animated; its sphere centre "
                                      "would move.")
        require(len(fade["alpha"]) == compiled["frames"] and _f32((compiled["frames"] - 1) / 60) <= last,
                "The near-fade frames exceed the soundtrack duration.")
        keys = alpha_keys(fade["linearKeys"])
        curves.append({"path": path, "property": NODE_ALPHA, "keys": keys})
        rows.append({"node": fade["node"], "path": path, "material": fade["material"], "near": fade["near"],
                     "drawEntry": fade["drawEntry"], "madRow": fade["row"], "centre": fade["centre"],
                     "localCentre": fade["localCentre"],
                     "keys": len(keys), "alphaSha256": sha256(bytes(fade["alpha"])).hexdigest(),
                     **{key: fade[key] for key in ("framesBelow255", "framesZero", "framesInside", "minimumDistance",
                                                   "minimumDistanceFrame", "minimumMargin", "minimumDistanceMargin",
                                                   "centreTolerance", "prerollMinimumDistance")}})
    return curves, rows


def node_alpha_channels(scene, transforms, document, taken=()):
    """(binding, keys) rows for install: each curve's renderer must be one plain slot whose material's shader
    declares the float ``_NodeAlpha`` and saves it as 1; ``taken`` holds the bindings already in the clip."""
    from stage_timeline_materials import _material_at

    duration = _number(document["duration"], .000001, 900)
    curves = document["nodeAlphaCurves"]
    require(isinstance(curves, list), "Invalid node alpha curves.")
    _encode_curves(bytearray(), curves, "path", (NODE_ALPHA,), duration, 0)
    require(all(0 <= key[1] <= 1 for curve in curves for key in curve["keys"]), "A node alpha is outside 0..1.")
    path_hashes = Counter(crc32(path.encode("utf-8")) for path in transforms)
    seen = {(binding["path"], binding["attribute"]) for binding, _ in taken}
    rows = []
    for curve in sorted(curves, key=lambda item: item["path"]):
        path = curve["path"]
        require(path in transforms, "The node alpha renderer path does not exist.")
        require(path_hashes[crc32(path.encode("utf-8"))] == 1, "The node alpha renderer shares a Unity path hash.")
        material = _material_at(scene, transforms[path])
        shader = material.read().m_Shader.read().m_ParsedForm
        require({prop.m_Name: prop.m_Type for prop in shader.m_PropInfo.m_Props}.get(NODE_ALPHA) == 2,
                "The node alpha renderer's shader does not declare the float _NodeAlpha.")
        saved = dict(material.read_typetree(check_read=True)["m_SavedProperties"]["m_Floats"])
        require(saved.get(NODE_ALPHA) == 1, "The node alpha material does not save _NodeAlpha = 1.")
        binding = node_alpha_binding(path)
        index = binding["path"], binding["attribute"]
        require(index not in seen, "Two stage material channels share a Unity binding.")
        seen.add(index)
        rows.append((binding, curve["keys"]))
    return rows


def total_keys(document):
    """Transform, material and node alpha keys of a motion document (the clip key budget is MAX_KEYS)."""
    counts = {"transformKeys": sum(len(curve["keys"]) for curve in document["curves"]),
              "materialKeys": sum(len(curve["keys"]) for curve in document["materialCurves"]),
              "nodeAlphaKeys": sum(len(curve["keys"]) for curve in document.get("nodeAlphaCurves", ()))}
    return {**counts, "total": sum(counts.values()), "maxKeys": MAX_KEYS}
