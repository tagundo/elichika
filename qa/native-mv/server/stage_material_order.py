"""Draw the SIFAC list-1 materials in their source priority order (adapter A7 v2, default off).

The renderer draws its opaque list (list 1) in ascending order of the key ``(material+0x85 << 8) | node+0xed``
(R18 D1 DECISIONS section 5). material+0x85 is MAD w7 byte 0 only when w2 & 0x20, else the default 0x80;
node+0xed is 0x80 for every SIFAC stage node row seen. Lists 2 and 3 come from w2 & 1 with the row's group
byte 2 or 3 and are drawn after list 1.

This adapter keeps the geometry, the depth state and the shaders exactly as they are and gives every list-1
material the render queue ``2000 + (w7 byte 0 - 128)`` when w2 & 0x20, else 2000. Unity draws lower queues
first, and equal queues keep the stable draw order, so the source order is reproduced. Lists 2 and 3 are
left as they are (A6 puts list 2 in queue 3000; list 3 is not decoded). No depth offset is added and no vertex
moves: a list-1 material whose local shader has a depth offset, or a depth test other than LEqual, is refused.
"""

from hashlib import sha256

import UnityPy

from stage_scene_fixture import require, scene_identity
from stage_shader_emission import _current_tree


BASE_QUEUE = 2000
DEFAULT_PRIORITY = 128
PRIORITY_BIT = 0x20
_LEQUAL = 4.
RULE = ("render queue 2000 + (MAD w7 byte 0 - 128) when w2 & 0x20, else 2000, for every list-1 material "
        "(DECISIONS section 5); lists 2/3 unchanged; no depth offset, no geometry change")


def plan_source_draw_order(render_states, material_names):
    """Return the plan: the queue of every list-1 stage material, the other lists and the absent rows."""
    from webtools.core.sifac_stage_emission import decode_mad_render_state

    names = set(material_names)
    materials, other, absent = {}, {}, []
    for name, state in sorted(render_states.items()):
        decoded = decode_mad_render_state(state)
        if name not in names:
            absent.append(name)
        elif decoded["list"] != 1:
            other[name] = decoded["list"]
        else:
            materials[name] = {"priority": decoded["priority"], "w2": state["flags"],
                               "queue": BASE_QUEUE + decoded["priority"] - DEFAULT_PRIORITY}
    return {"rule": RULE, "materials": materials, "otherLists": other, "absent": absent}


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
            require(obj.peek_name() not in found, "A list-1 stage material name is ambiguous.")
            found[obj.peek_name()] = obj
    require(found.keys() == set(names), "A list-1 source material has no imported stage material.")
    return found


def _resolve(value, floats, default):
    """Resolve a SerializedShaderFloatValue: fixed, or the material float (else the shader property default)."""
    if value["name"] == "<noninit>":
        return value["val"]
    return floats.get(value["name"], default.get(value["name"], value["val"]))


def depth_state(material, tree):
    """Return the realized depth state of a material's local shader, or None when the shader is in another CAB."""
    reference = tree["m_Shader"]
    if reference["m_FileID"]:
        return None
    shader = material.assets_file.objects.get(reference["m_PathID"])
    require(shader is not None and shader.type.name == "Shader", "A list-1 stage material has no shader.")
    parsed = _current_tree(shader)["m_ParsedForm"]
    floats = dict(tree["m_SavedProperties"]["m_Floats"])
    default = {prop["m_Name"]: prop["m_DefValue[0]"] for prop in parsed["m_PropInfo"]["m_Props"]}
    states = [item["m_State"] for group in parsed["m_SubShaders"] for item in group["m_Passes"]]
    require(states and all(_resolve(state["zTest"], floats, default) == _LEQUAL
                           and _resolve(state["offsetFactor"], floats, default) == 0
                           and _resolve(state["offsetUnits"], floats, default) == 0 for state in states),
            "A list-1 stage material's shader is not ZTest LEqual without depth offset.")
    writes = sorted({_resolve(state["zWrite"], floats, default) for state in states})
    return {"shader": parsed["m_Name"], "zTest": "LEqual", "zWrite": writes, "offset": 0}


def bind_source_draw_order(raw, plan):
    """Return the stage bytes and a receipt; the bytes are ``raw`` itself when no list-1 material exists."""
    rows = plan["materials"]
    receipt = {key: plan[key] for key in ("rule", "materials", "otherLists", "absent")}
    if not rows:
        return raw, receipt
    expected_scene = scene_identity(raw)
    env = UnityPy.load(raw)
    materials = _materials(env, rows)
    keys = {(obj.assets_file.name, obj.path_id) for obj in materials.values()}
    original = _fingerprint(env, keys)
    expected, depth = {}, {}
    for name, obj in sorted(materials.items()):
        tree = _current_tree(obj)
        queue = rows[name]["queue"]
        require(tree["m_CustomRenderQueue"] in (-1, queue),
                f"The list-1 stage material {name} already has another render queue.")
        state = depth_state(obj, tree)
        depth[name] = "external shader (not read)" if state is None else state
        tree["m_CustomRenderQueue"] = queue
        obj.save_typetree(tree)
        expected[name] = tree
    written = env.file.save(packer="lz4")
    del env, materials

    reopened = UnityPy.load(written)
    require(scene_identity(written) == expected_scene, "The draw order changed the stage scene identity.")
    require(_fingerprint(reopened, keys) == original, "A stage object other than the list-1 materials changed.")
    found = _materials(reopened, rows)
    require({(obj.assets_file.name, obj.path_id) for obj in found.values()} == keys
            and {name: _current_tree(obj) for name, obj in found.items()} == expected,
            "The list-1 draw order did not round-trip.")
    receipt.update(depthState=depth, unchangedObjects=len(original[0]))
    return written, receipt
