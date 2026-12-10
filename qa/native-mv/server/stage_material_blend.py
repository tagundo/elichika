"""Bind program-less SIFAC stage materials to their decoded source blend preset (adapter A6, default off).

A MAD material row whose shader program range is empty binds no stage program. Its draw descriptor
(MAD w7) byte 1 selects a row of the renderer's blend table. Only rows 0 and 2 of that table are decoded:

    preset 0: colour (SrcAlpha, OneMinusSrcAlpha), alpha (OneMinusDstAlpha, One)
    preset 2: colour (SrcAlpha, One),              alpha (OneMinusDstAlpha, One)

Those materials receive the same generic SIFAC material emulation as every programmed material
(``Elichika/StageEmission``: property set, equation and the source emission colour), on a local copy of
that shader named ``Elichika/StageAdditive``. The copy reads the colour factors from the material's
``_SrcBlend``/``_DstBlend``/``_ZWrite`` floats (the StageEmission property set) and fixes the alpha factors
to the source table, the way ``stage_laser_scene.bind_laser_shader`` fixes the laser clone's state. The
material is drawn in the transparent queue 3000 without depth writes.

Every other preset is left exactly as it was and reported as ``missing`` (gap C2). Culling is not changed:
the MAD render bit that would select it is not decoded (gap C4), so the copy keeps the stage shader's state.
"""

from hashlib import sha256
import math

import UnityPy

from stage_scene_fixture import require, scene_identity
from stage_shader_emission import _append, _current_tree


SHADER = "Elichika/StageAdditive"
SOURCE_SHADER = "Elichika/StageEmission"
NEUTRAL_TEXTURE = "StageSurfaceNeutral"
QUEUE = 3000
# Unity BlendMode: 1 One, 5 SrcAlpha, 8 OneMinusDstAlpha, 10 OneMinusSrcAlpha.
PRESETS = {0: (5., 10.), 2: (5., 1.)}
SOURCE_ALPHA = (8., 1.)
DEFAULTS = {"_SrcBlend": 5., "_DstBlend": 1., "_ZWrite": 0.}
_EMISSION_KEYWORD = "_THIRD_TEX_MODE_EMISSIVE"
_REFLECTION_KEYWORDS = ("_CUBEMAP_BLEND_OP_ADD", "_CUBEMAP_MODE_FRAGMENT", "_CUBEMAP_REFLECTIVITY_VERTEX_ALPHA")
CULL_NOTE = "unchanged (stage shader Back culling); the MAD render bit for culling is not decoded (C4)"


def plan_program_less_blend(render_states, material_names):
    """Split the program-less source materials into decoded bindings and unchanged ledger rows."""
    names = set(material_names)
    bound, unresolved = {}, {}
    for name, state in sorted(render_states.items()):
        if state["programs"]:
            continue
        preset = state["blendPreset"]
        if name not in names:
            unresolved[name] = {"blendPreset": preset, "status": "absent",
                                "reason": "no stage draw uses this source material"}
        elif preset in PRESETS:
            source, destination = PRESETS[preset]
            bound[name] = {"blendPreset": preset, "_SrcBlend": source, "_DstBlend": destination, "_ZWrite": 0.,
                           "queue": QUEUE}
        else:
            unresolved[name] = {"blendPreset": preset, "status": "missing", "gap": "C2",
                                "reason": "undecoded source blend preset; the binding is unchanged"}
    return bound, unresolved


def _fingerprint(env, excluded):
    objects = {(asset.name, obj.path_id): sha256(obj.get_raw_data()).digest()
               for asset in env.assets for obj in asset.objects.values() if (asset.name, obj.path_id) not in excluded}
    streams = {name: sha256(stream.bytes).digest() for name, stream in env.file.files.items()
               if not hasattr(stream, "objects")}
    return objects, streams


def _tags(rows):
    tags = dict(rows)
    for key in ("QUEUE", "RenderType"):
        if key in tags:
            tags[key] = "Transparent"
    return list(tags.items())


def additive_shader_tree(source):
    """Return a renamed StageEmission tree whose forward pass uses the source blend-table state."""
    tree = _current_tree(source)
    parsed = tree["m_ParsedForm"]
    require(parsed["m_Name"] == SOURCE_SHADER, "Choose the stage's local StageEmission shader.")
    passes = [item for group in parsed["m_SubShaders"] for item in group["m_Passes"]]
    forward = [item["m_State"] for item in passes if item["m_State"]["rtBlend0"]["srcBlend"]["name"] == "_SrcBlend"]
    require(len(forward) == 1, "The stage shader needs one property-blended forward pass.")
    state, = forward
    require(state["rtBlend0"]["destBlend"]["name"] == "_DstBlend" and state["zWrite"]["name"] == "_ZWrite",
            "The stage shader forward pass has an incompatible blend state.")
    for field, value in zip(("srcBlendAlpha", "destBlendAlpha"), SOURCE_ALPHA):
        state["rtBlend0"][field] = {"val": value, "name": "<noninit>"}
    for group in parsed["m_SubShaders"]:
        group["m_Tags"]["tags"] = _tags(group["m_Tags"]["tags"])
        for item in group["m_Passes"]:
            item["m_State"]["m_Tags"]["tags"] = _tags(item["m_State"]["m_Tags"]["tags"])
    props = {prop["m_Name"]: prop for prop in parsed["m_PropInfo"]["m_Props"]}
    require(DEFAULTS.keys() <= props.keys(), "The stage shader lacks its blend properties.")
    for name, value in DEFAULTS.items():
        props[name]["m_DefValue[0]"] = value
    tree["m_Name"] = SHADER
    parsed["m_Name"] = SHADER
    return tree


def bind_program_less_blend(raw, render_states, emission_sources, material_names, stage_shader, *,
                            source_lighting=True):
    """Return the stage bytes and a receipt; the bytes are ``raw`` itself when no material qualifies."""
    bound, unresolved = plan_program_less_blend(render_states, material_names)
    receipt = {"shader": SHADER, "bound": bound, "unresolved": unresolved, "cull": CULL_NOTE}
    if not bound:
        return raw, receipt
    expected_scene = scene_identity(raw)
    env = UnityPy.load(raw)
    materials = {}
    for obj in env.objects:
        if obj.type.name == "Material" and obj.peek_name() in bound:
            require(obj.peek_name() not in materials, "A program-less stage material name is ambiguous.")
            materials[obj.peek_name()] = obj
    require(materials.keys() == bound.keys(), "A program-less source material has no imported stage material.")
    files = {obj.assets_file.name for obj in materials.values()}
    require(len(files) == 1, "The program-less stage materials are not in one shared stage file.")
    shared = next(iter(materials.values())).assets_file
    sources = [obj for obj in shared.objects.values() if obj.type.name == "Shader" and obj.peek_name() == SOURCE_SHADER]
    require(len(sources) == 1, "Program-less blend bindings need the stage's one local StageEmission shader.")
    neutral = [obj for obj in shared.objects.values() if obj.type.name == "Texture2D" and obj.peek_name() == NEUTRAL_TEXTURE]
    require(len(neutral) == 1, "Program-less blend bindings need the stage's neutral emission texture.")
    external = [index for index, item in enumerate(shared.externals, 1)
                if item.name.casefold() == stage_shader.assets_file.name.casefold()]
    require(len(external) == 1, "The native stage does not reference the stage shader CAB.")
    template = {"m_FileID": external[0], "m_PathID": stage_shader.path_id}

    source, = sources
    shader_id = max(shared.objects) + 1
    keys = {(shared.name, obj.path_id) for obj in materials.values()}
    original = _fingerprint(env, keys)
    expected = {}
    for name, obj in sorted(materials.items()):
        tree = _current_tree(obj)
        require(tree["m_Shader"] == template, "A program-less stage material no longer uses the stock stage shader.")
        rgba = emission_sources.get(name, {}).get("vEmissionRgba")
        require(isinstance(rgba, (list, tuple)) and len(rgba) == 4
                and all(type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 100 for value in rgba),
                "A program-less stage material has no valid source emission colour.")
        # The same per-material emulation bind_stage_emission applies to programmed materials
        # (no shader uniform, no specular map, no reflection cube).
        keywords = [word for word in tree["m_ShaderKeywords"].split() if not word.startswith("_THIRD_TEX_MODE_")]
        saved = tree["m_SavedProperties"]
        envs, colors, floats = dict(saved["m_TexEnvs"]), dict(saved["m_Colors"]), dict(saved["m_Floats"])
        tree["m_ShaderKeywords"] = " ".join([*keywords, _EMISSION_KEYWORD])
        colors["_EmissiveColor"] = dict(zip("rgba", rgba))
        envs["_EmissiveTex"]["m_Texture"] = {"m_FileID": 0, "m_PathID": neutral[0].path_id}
        if source_lighting:
            colors["_AmbientColor"] = dict(zip("rgba", (0., 0., 0., 1.)))
        floats.update(_THIRD_TEX_MODE=2., _EmissiveIntensity=10.)
        if source_lighting:
            keywords = [word for word in keywords if not word.startswith("_CUBEMAP_")
                        and word not in {"_FRESNEL_ON", "_PARALLAX_CORRECTED_CUBEMAP_ON"}]
            tree["m_ShaderKeywords"] = " ".join([*keywords, _EMISSION_KEYWORD, *_REFLECTION_KEYWORDS])
            colors["_BlendColor"] = dict(zip("rgba", (0., 0., 0., 0.)))
            floats.update(_CUBEMAP_MODE=2., _CUBEMAP_BLEND_OP=0., _CUBEMAP_REFLECTIVITY=0.,
                          _FRESNEL=0., _PARALLAX_CORRECTED_CUBEMAP=0.)
        row = bound[name]
        floats.update({field: row[field] for field in DEFAULTS})
        saved.update(m_TexEnvs=list(envs.items()), m_Colors=list(colors.items()), m_Floats=list(floats.items()))
        tree["m_Shader"] = {"m_FileID": 0, "m_PathID": shader_id}
        tree["m_CustomRenderQueue"] = row["queue"]
        tree["stringTagMap"] = list({**dict(tree["stringTagMap"]), "RenderType": "Transparent"}.items())
        obj.save_typetree(tree)
        expected[name] = tree
    shader = additive_shader_tree(source)
    _append(shared, source, shader_id, shader, source.type_id)
    written = env.file.save(packer="lz4")
    del env, materials, shared, source, neutral

    reopened = UnityPy.load(written)
    require(scene_identity(written) == expected_scene, "The blend bindings changed the stage scene identity.")
    objects, streams = _fingerprint(reopened, keys | {(name, shader_id) for name in files})
    require(objects == original[0] and streams == original[1],
            "A stage object other than the program-less materials changed.")
    file = next(asset for asset in reopened.assets if asset.name in files)
    require(file.objects[shader_id].peek_name() == SHADER
            and _current_tree(file.objects[shader_id]) == shader, "The additive stage shader did not round-trip.")
    written_materials = {obj.peek_name(): _current_tree(obj) for obj in file.objects.values()
                         if obj.type.name == "Material" and obj.peek_name() in bound}
    require(written_materials == expected, "The program-less material bindings did not round-trip.")
    receipt.update(shaderPathId=shader_id, unchangedObjects=len(objects))
    return written, receipt
