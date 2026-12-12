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

Pre-roll (``compile_near_fades`` here, ``PREROLL_RULE``): ModTools refuses a song whose MV camera is inside a near
distance on a camera frame before song frame 0, because the alpha entering song frame 0 then depends on what the engine
rendered before the song. The port decides that alpha by the documented rule instead of refusing, and records both
readings and the song frames where they differ (receipt ``preroll``, one P12 ledger row per node).
"""

from collections import Counter
from hashlib import sha256
import struct
from zlib import crc32

import numpy as np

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


PREROLL_REFUSAL = "The MV camera is inside the near distance of "
PREROLL_RULE = (
    "near-fade pre-roll (port rule 2026-12-12): ModTools refuses a song whose MV camera is inside a node's near "
    "distance on a camera frame before song frame 0 (the alpha entering song frame 0 depends on what the engine "
    "rendered before the song, not traced). The port decides it with the same eboot step rule run from the load "
    "alpha 255 at camera frame 0 through every camera frame before the song (sifac_stage_node_fade."
    "compile_near_fades with camera_start_frame 0 over cameraStartFrame + song frames), one step per frame: it reads "
    "the scene timeline as rendered from its frame 0, the audio starting at cameraStartFrame (the music row's "
    "sourceFrameAtAudioZero). Song frame n takes the alpha of camera frame cameraStartFrame + n. The centre "
    "tolerance check covers the pre-roll frames too (a decision closer than it is still refused). Recorded per node "
    "with a pre-roll frame inside its near distance: the alpha at song frame 0 by this rule and by the other "
    "reading (no frame rendered before the song: 255 entering song frame 0), and the song frames where the two "
    "readings differ (they meet once both reach 0 or 255; at most 16 frames per inside/outside run)")


def compile_near_fades(bml, mad, camera, *, motions, camera_start_frame, frames):
    """``sifac_stage_node_fade.compile_near_fades``, with PREROLL_RULE where ModTools refuses a pre-roll frame.

    Returns the ModTools document unchanged when it is not refused; otherwise the same document for the song frames
    (``cameraStartFrame``, ``frames`` and every node field as ModTools defines them over the song frames;
    ``minimumDistanceMargin`` over pre-roll and song frames, as ModTools checks it) plus ``preroll``: the rule, the
    refusal it answered and one row per node whose pre-roll frames enter its near distance.
    """
    from webtools.core import sifac_stage_node_fade as fade

    try:
        return fade.compile_near_fades(bml, mad, camera, motions=motions, camera_start_frame=camera_start_frame,
                                       frames=frames)
    except ValueError as error:
        if not (str(error).startswith(PREROLL_REFUSAL) and "before song frame 0" in str(error)):
            raise
        refused = str(error)
    start = camera_start_frame
    try:
        whole = fade.compile_near_fades(bml, mad, camera, motions=motions, camera_start_frame=0, frames=start + frames)
    except ValueError as error:
        raise ValueError(f"{error} (near-fade pre-roll rule: its frames count camera frames from 0; song frame 0 is "
                         f"camera frame {start})") from error
    keys = fade.read_bscm_positions(camera)
    song = [fade.sample_position(keys, start + n) for n in range(frames)]
    preroll = [fade.sample_position(keys, frame) for frame in range(start)]
    nodes, decided = [], []
    for row in whole["nodes"]:
        near2 = fade._F32(fade._F32(row["near"]) * fade._F32(row["near"]))
        distances = fade.squared_distances(row["centre"], song)
        early = fade.squared_distances(row["centre"], preroll)
        alpha = list(row["alpha"][start:])
        require(len(alpha) == frames, "The pre-roll near-fade simulation does not cover every song frame.")
        nodes.append({**row, "alpha": alpha, "linearKeys": fade.linear_keys(alpha),
                      "framesBelow255": sum(value < 255 for value in alpha),
                      "framesZero": sum(value == 0 for value in alpha),
                      "framesInside": int((near2 > distances).sum()),
                      "minimumDistance": float(np.sqrt(distances.astype(np.float64).min())),
                      "minimumDistanceFrame": int(np.argmin(distances)),
                      "minimumMargin": float(np.abs(distances.astype(np.float64) - float(near2)).min()),
                      "prerollMinimumDistance": float(np.sqrt(early.astype(np.float64).min()))})
        inside = int((near2 > early).sum())
        if not inside:
            continue  # alpha 255 through the pre-roll: both readings agree on every song frame
        other = fade.simulate(row["near"], distances)
        differ = [frame for frame, (a, b) in enumerate(zip(alpha, other)) if a != b]
        decided.append({"node": row["node"], "near": row["near"], "prerollFrames": start,
                        "prerollFramesInside": inside, "songFrame0Inside": bool(near2 > distances[0]),
                        "alphaAtSongFrame0": alpha[0], "alphaAtSongFrame0WithoutPreroll": other[0],
                        "differingSongFrames": len(differ), "firstDifferingSongFrame": differ[0] if differ else None,
                        "lastDifferingSongFrame": differ[-1] if differ else None})
    require(decided, "The pre-roll refusal named no near-fade node inside its near distance before song frame 0.")
    return {**whole, "cameraStartFrame": start, "frames": frames, "nodes": nodes,
            "preroll": {"rule": PREROLL_RULE, "refused": refused, "nodes": decided}}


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
