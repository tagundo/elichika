"""Draw coplanar opaque SIFAC stage layers in their source priority order (adapter A7, default off).

Several SIFAC stages lay opaque floor materials into one plane (st011: yuka_line_mt, yuka_center_ao,
yuka_side_aka and dairiseki_mt, every vertex at the same node-local height). The renderer sorts its draws in
ascending order of a key built from a per-material priority byte; MAD material row w7 byte 0 stores that
priority (128 by default). Equal depth then lets the later draw win.

This adapter keeps the geometry, the depth test and the shaders exactly as they are and only orders those
layers: for every group of opaque materials that lie on one identical plane, each material's render queue is
``2000 + rank``, where rank is the dense rank of its stored priority in ascending order. Unity draws lower
queues first and its ZTest LEqual lets the later draw win on equal depth. No depth offset is added and no
vertex moves.

Group rule (all exact, nothing fitted):
- opaque: the MAD flag word w2 with the 0x20 bit masked off is 0 (the observed opaque class; 1 is alpha,
  2 unknown, 3 additive);
- one plane: every vertex of every draw of the material has the identical float32 coordinate on one
  node-local axis, on one node (float32 is the stored Unity position channel). Materials spread over
  several nodes, tilted planes and degenerate draws are not grouped;
- a group is two or more such materials on one plane. It is ordered only when their priorities differ;
  otherwise the queues stay as they are.

Which renderer byte maps to the MAD priority is an inference (gap C3); the render check of PLAN section 8
decides it.
"""

from collections import defaultdict
from hashlib import sha256

import numpy as np
import UnityPy

from stage_scene_fixture import require, scene_identity


BASE_QUEUE = 2000
PRIORITY_BIT = 0x20
OPAQUE_CLASS = 0
AXES = "xyz"
_OPAQUE_FALLBACK = {"_SrcBlend": 1., "_DstBlend": 0., "_ZWrite": 1.}
_LEQUAL = 4.
_RULE = ("render queue 2000 + dense rank of ascending MAD w7 byte 0 within each group of opaque (w2 & ~0x20 == 0) "
         "materials on one identical node-local float32 plane; no depth offset, no geometry change")


def material_planes(hierarchy):
    """Return {material index: (node index, axis, value)} for materials that lie on exactly one plane."""
    planes = {}
    for node_index, node in enumerate(hierarchy["nodes"]):
        for part in node.get("submeshes", []):
            values = np.asarray(part["positions"], dtype=np.float64).astype(np.float32)
            require(values.ndim == 2 and values.shape[1] == 3 and len(values), "A stage draw has no positions.")
            constant = {(node_index, axis, float(values[0, axis])) for axis in range(3)
                        if (values[:, axis] == values[0, axis]).all()}
            material = part["material"]
            planes[material] = constant if material not in planes else planes[material] & constant
    return {material: next(iter(found)) for material, found in planes.items() if len(found) == 1}


def plan_coplanar_layer_order(render_states, hierarchy):
    """Return the plan: ordered groups, untouched coplanar groups and the queue of each ordered material."""
    names = [row["name"] for row in hierarchy["materials"]]
    require(len(set(names)) == len(names), "Coplanar layer order needs unique stage material names.")
    groups = defaultdict(list)
    for material, plane in sorted(material_planes(hierarchy).items()):
        state = render_states.get(names[material])
        if state is not None and state["flags"] & ~PRIORITY_BIT == OPAQUE_CLASS:
            groups[plane].append((names[material], state))
    ordered, unordered, queues = [], [], {}
    for (node, axis, value), members in sorted(groups.items(), key=lambda item: item[0]):
        if len(members) < 2:
            continue
        plane = {"node": hierarchy["nodes"][node]["name"], "axis": AXES[axis], "value": value}
        priorities = sorted({state["priority"] for _, state in members})
        rows = {}
        for name, state in sorted(members, key=lambda member: (member[1]["priority"], member[0])):
            rank = priorities.index(state["priority"])
            rows[name] = {"priority": state["priority"], "w2": state["flags"], "rank": rank}
            if len(priorities) > 1:
                rows[name]["queue"] = queues[name] = BASE_QUEUE + rank
        (ordered if len(priorities) > 1 else unordered).append({"plane": plane, "materials": rows})
    return {"rule": _RULE, "groups": ordered, "unorderedGroups": unordered, "queues": queues}


def _fingerprint(env, excluded):
    objects = {(asset.name, obj.path_id): sha256(obj.get_raw_data()).digest()
               for asset in env.assets for obj in asset.objects.values() if (asset.name, obj.path_id) not in excluded}
    streams = {name: sha256(stream.bytes).digest() for name, stream in env.file.files.items()
               if not hasattr(stream, "objects")}
    return objects, streams


def _materials(env, names):
    found = {}
    for obj in env.objects:
        if obj.type.name == "Material" and obj.peek_name() in names:
            require(obj.peek_name() not in found, "A coplanar stage material name is ambiguous.")
            found[obj.peek_name()] = obj
    require(found.keys() == set(names), "A coplanar source material has no imported stage material.")
    return found


def _depth_state(material, tree):
    """Return the local shader's depth state, or None when the shader lives in another CAB."""
    reference = tree["m_Shader"]
    if reference["m_FileID"]:
        return None
    shader = material.assets_file.objects.get(reference["m_PathID"])
    require(shader is not None and shader.type.name == "Shader", "A coplanar stage material has no shader.")
    parsed = shader.read_typetree(check_read=True)["m_ParsedForm"]
    states = [item["m_State"] for group in parsed["m_SubShaders"] for item in group["m_Passes"]]
    require(states and all(state["zTest"] == {"val": _LEQUAL, "name": "<noninit>"}
                           and state["offsetFactor"]["val"] == 0 == state["offsetUnits"]["val"]
                           and state["offsetFactor"]["name"] == "<noninit>" == state["offsetUnits"]["name"]
                           for state in states),
            "A coplanar stage material's shader is not ZTest LEqual without depth offset.")
    return parsed["m_Name"]


def bind_coplanar_layer_order(raw, plan):
    """Return the stage bytes and a receipt; the bytes are ``raw`` itself when no group is ordered."""
    queues = plan["queues"]
    receipt = {key: plan[key] for key in ("rule", "groups", "unorderedGroups")}
    if not queues:
        return raw, receipt
    expected_scene = scene_identity(raw)
    env = UnityPy.load(raw)
    materials = _materials(env, queues)
    keys = {(obj.assets_file.name, obj.path_id) for obj in materials.values()}
    original = _fingerprint(env, keys)
    expected, shaders = {}, {}
    for name, obj in sorted(materials.items()):
        tree = obj.read_typetree(check_read=True)
        floats = dict(tree["m_SavedProperties"]["m_Floats"])
        require(tree["m_CustomRenderQueue"] in (-1, BASE_QUEUE)
                and all(floats.get(field, value) == value for field, value in _OPAQUE_FALLBACK.items())
                and dict(tree["stringTagMap"]).get("RenderType", "Opaque") == "Opaque",
                f"The coplanar stage material {name} is not drawn as an opaque material.")
        shaders[name] = _depth_state(obj, tree)
        tree["m_CustomRenderQueue"] = queues[name]
        obj.save_typetree(tree)
        expected[name] = tree
    written = env.file.save(packer="lz4")
    del env, materials

    reopened = UnityPy.load(written)
    require(scene_identity(written) == expected_scene, "The layer order changed the stage scene identity.")
    require(_fingerprint(reopened, keys) == original, "A stage object other than the coplanar materials changed.")
    rows = _materials(reopened, queues)
    require({(obj.assets_file.name, obj.path_id) for obj in rows.values()} == keys
            and {name: obj.read_typetree(check_read=True) for name, obj in rows.items()} == expected,
            "The coplanar layer order did not round-trip.")
    receipt.update(depthState={name: "external shader (not read)" if shader is None
                               else f"{shader}: ZTest LEqual, no offset" for name, shader in sorted(shaders.items())},
                   unchangedObjects=len(original[0]))
    return written, receipt
