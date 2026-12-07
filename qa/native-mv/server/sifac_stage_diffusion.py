"""Embed original SIFAC diffusion stages as drawless Android Unity materials."""

from hashlib import sha256
from math import isfinite
from struct import unpack

import UnityPy

from stage_scene_fixture import parsed_scene_identity, require
from stage_scene_hierarchy import RIG_ROOT, _pointer, _transform
from stage_scene_mesh import _append_object
from stage_shader_emission import _append
from stage_shaft_program import SOURCE_PASS, assemble_transparent_program, make_transparent_stage_shader
from webtools.core.sifac_stage_lighting import parse_stage_light_data


MARKER = "ElichikaSifacDiffusion"
PASSES = ("Downsample", "FilterX", "FilterY", "Composite")
_SHADER = "Hidden/Elichika/SifacDiffusion/"
_MAIN_TEXTURE = "_MainTex"
_BLURRED = "_SifacBlurred"
_DOWNSAMPLE_STEP = "_SifacDownsampleStep"
_FILTER_STEP = "_SifacDiffusionStep"
_STEP_SCALE = "_SifacDiffusionStepScale"
_TONE = "_SifacDiffusionTone"
_EXPONENT = "_SifacDiffusionExponent"
_SAMPLER = (4, (0., 0., 0., 0.))
_ZERO_VECTOR = (1, (0., 0., 0., 0.))
_KEYWORD = "_VERTEX_COLOR_ON"
_PASS_STATE = {
    **SOURCE_PASS, "srcBlend": 1, "destBlend": 0, "srcBlendAlpha": 1, "destBlendAlpha": 0,
    "zTest": 8,
}

VERTEX = b"""#version 300 es
precision highp float;
in highp vec4 in_POSITION0;
in highp vec2 in_TEXCOORD0;
uniform highp vec4 hlslcc_mtx4x4unity_ObjectToWorld[4];
uniform highp vec4 hlslcc_mtx4x4unity_MatrixVP[4];
out highp vec2 uv;

void main() {
    mat4 world = mat4(hlslcc_mtx4x4unity_ObjectToWorld[0], hlslcc_mtx4x4unity_ObjectToWorld[1],
                      hlslcc_mtx4x4unity_ObjectToWorld[2], hlslcc_mtx4x4unity_ObjectToWorld[3]);
    mat4 viewProjection = mat4(hlslcc_mtx4x4unity_MatrixVP[0], hlslcc_mtx4x4unity_MatrixVP[1],
                               hlslcc_mtx4x4unity_MatrixVP[2], hlslcc_mtx4x4unity_MatrixVP[3]);
    gl_Position = viewProjection * world * in_POSITION0;
    uv = in_TEXCOORD0;
}
"""

_HEADER = b"""#version 300 es
precision highp float;
in highp vec2 uv;
uniform highp sampler2D _MainTex;
layout(location = 0) out highp vec4 SV_Target0;
"""

_DOWNSAMPLE = _HEADER + b"""
uniform highp vec4 _SifacDownsampleStep;

void main() {
    vec2 stepUV = _SifacDownsampleStep.xy;
    vec4 a = texture(_MainTex, uv + vec2(stepUV.x, -stepUV.y));
    vec4 b = texture(_MainTex, uv - stepUV);
    vec4 c = texture(_MainTex, uv + vec2(-stepUV.x, stepUV.y));
    vec4 d = texture(_MainTex, uv + stepUV);
    SV_Target0 = ((a + b) + c + d) * 0.25;
}
"""

_FILTER = _HEADER + b"""
uniform highp vec4 _SifacDiffusionStep;
const float weights[8] = float[8](
    1.0, 0.9600054621696472, 0.8493658304214478, 0.6925693154335022,
    0.5204501152038574, 0.36044779419898987, 0.23006629943847656, 0.1353352814912796
);

void main() {
    vec2 stepUV = DIRECTION;
    vec4 filtered = texture(_MainTex, uv);
    float total = 1.0;
    for (int index = 1; index < 8; ++index) {
        vec2 offset = float(index) * stepUV;
        filtered += weights[index] * (texture(_MainTex, uv - offset) + texture(_MainTex, uv + offset));
        total += 2.0 * weights[index];
    }
    SV_Target0 = filtered / total;
}
"""

_COMPOSITE = _HEADER + b"""
uniform highp sampler2D _SifacBlurred;
uniform highp vec4 _SifacDiffusionTone;
uniform highp float _SifacDiffusionExponent;

void main() {
    vec4 base = texture(_MainTex, uv);
    vec4 filtered = texture(_SifacBlurred, uv);
    vec3 shaped = pow(max(base.rgb, vec3(0.0)), vec3(_SifacDiffusionExponent));
    vec3 screened = filtered.rgb + shaped - filtered.rgb * shaped;
    vec3 tinted = mix(screened * screened, screened, _SifacDiffusionTone.rgb);
    float alpha = filtered.a + base.a - filtered.a * base.a;
    SV_Target0 = mix(base, max(base, vec4(tinted, alpha)), _SifacDiffusionTone.a);
}
"""

FRAGMENTS = (
    _DOWNSAMPLE,
    _FILTER.replace(b"DIRECTION", b"vec2(_SifacDiffusionStep.x, 0.0)"),
    _FILTER.replace(b"DIRECTION", b"vec2(0.0, _SifacDiffusionStep.y)"),
    _COMPOSITE,
)


def read_diffusion(lgt):
    words = parse_stage_light_data(lgt)["sections"].get("diffusionData", {}).get("words")
    require(words is not None and len(words) == 4, "The SIFAC LGT has no verified diffusion record.")
    raw = b"".join(word.to_bytes(4, "little") for word in words)
    step, mix, exponent = unpack("<3f", raw[:12])
    require(all(map(isfinite, (step, mix, exponent))) and 0 < step <= 64
            and 0 <= mix <= 1 and 0 < exponent <= 16, "The SIFAC LGT diffusion values are outside the supported range.")
    return {
        "textureStepScale": step,
        "mix": mix,
        "exponent": exponent,
        "color": [channel / 255. for channel in raw[12:15]],
        "lgtSha256": sha256(lgt).hexdigest(),
    }


def _float(value):
    return (2, (value, 0., 0., 0.))


def pass_properties(source):
    source_texture = {_MAIN_TEXTURE: _SAMPLER}
    filter_uniforms = {
        **source_texture, _FILTER_STEP: _ZERO_VECTOR, _STEP_SCALE: _float(source["textureStepScale"]),
    }
    return (
        {**source_texture, _DOWNSAMPLE_STEP: _ZERO_VECTOR},
        filter_uniforms,
        filter_uniforms,
        {**source_texture, _BLURRED: _SAMPLER, _TONE: (1, (*source["color"], source["mix"])),
         _EXPONENT: _float(source["exponent"])},
    )


def shader_tree(donor, name, fragment, properties):
    assembled = assemble_transparent_program(donor, VERTEX, fragment)
    tree = make_transparent_stage_shader(donor, assembled, _SHADER + name, _PASS_STATE, properties)
    subshader, = tree["m_ParsedForm"]["m_SubShaders"]
    render_pass, = subshader["m_Passes"]
    render_pass["m_State"]["m_Name"] = name
    return tree


def _saved(properties):
    return {
        "m_TexEnvs": [(key, {"m_Texture": _pointer(0), "m_Scale": {"x": 1., "y": 1.},
                            "m_Offset": {"x": 0., "y": 0.}})
                      for key, (kind, _) in properties.items() if kind == 4],
        "m_Floats": [(key, value[0]) for key, (kind, value) in properties.items() if kind == 2],
        "m_Colors": [(key, dict(zip("rgba", value, strict=True)))
                     for key, (kind, value) in properties.items() if kind == 1],
    }


def _rig(environment):
    rig, = [obj for obj in environment.objects if obj.type.name == "GameObject" and obj.peek_name() == RIG_ROOT]
    game = rig.read_typetree(check_read=True)
    parent, = (rig.assets_file.objects[entry["component"]["m_PathID"]] for entry in game["m_Component"]
               if rig.assets_file.objects[entry["component"]["m_PathID"]].type.name == "Transform")
    return rig, game, parent


def _check_carrier(environment, expected):
    rig, _, parent = _rig(environment)
    file = rig.assets_file
    marker, = [obj for obj in file.objects.values() if obj.type.name == "GameObject" and obj.peek_name() == MARKER]
    game = marker.read_typetree(check_read=True)
    ids = [entry["component"]["m_PathID"] for entry in game["m_Component"]]
    require(game["m_IsActive"] and [file.objects[pid].type.name for pid in ids] == ["Transform", "MeshRenderer"],
            "The diffusion marker must be an active lookup object without geometry.")
    node, draw = [file.objects[pid].read_typetree(check_read=True) for pid in ids]
    parent_data = parent.read_typetree(check_read=True)
    require(node["m_Father"] == _pointer(parent.path_id) and _pointer(ids[0]) in parent_data["m_Children"]
            and not draw["m_Enabled"], "The diffusion marker must be a drawless child of the live stage rig.")
    require(len(draw["m_Materials"]) == len(expected), "The marker lost a diffusion pass.")
    for (name, saved), pointer in zip(expected, draw["m_Materials"], strict=True):
        require(pointer["m_FileID"] == 0, "The diffusion marker acquired an external material.")
        material = file.objects[pointer["m_PathID"]].read_typetree(check_read=True)
        shader = material["m_Shader"]
        require(shader["m_FileID"] == 0 and material["m_Name"] == MARKER + "_" + name
                and material["m_SavedProperties"] == saved and material["m_ShaderKeywords"] == _KEYWORD,
                "The diffusion marker's material parameters changed during serialization.")
        parsed = file.objects[shader["m_PathID"]].read_typetree(check_read=True)
        subshader, = parsed["m_ParsedForm"]["m_SubShaders"]
        render_pass, = subshader["m_Passes"]
        require(parsed["m_ParsedForm"]["m_Name"] == _SHADER + name and parsed["platforms"] == [9]
                and render_pass["m_State"]["m_Name"] == name,
                "The original camera pass lost its Android program.")


def apply_stage_overlay(stage, shader_donor, light_data):
    """Add four materials for the native final camera. Authored mesh draws stay intact."""
    source = read_diffusion(light_data)
    require(source["mix"] > 0, "The source stage does not enable diffusion.")
    environment = UnityPy.load(stage)
    baseline = parsed_scene_identity(environment)
    require(not any(obj.type.name == "GameObject" and obj.peek_name() == MARKER for obj in environment.objects),
            "The stage already contains a diffusion marker.")
    donor, = [obj for obj in UnityPy.load(shader_donor).objects
              if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
    rig, game, parent = _rig(environment)
    file = rig.assets_file
    renderer = next(obj for obj in file.objects.values() if obj.type.name == "MeshRenderer")
    # Reuse the local Material type if present. The scene renderer may use
    # materials stored in another CAB in the same streamed bundle.
    material_template = next(obj for obj in environment.objects if obj.type.name == "Material")
    material_type = material_template.type_id if material_template.assets_file is file else len(file.types)
    if material_template.assets_file is not file:
        file.types.append(material_template.serialized_type)
    shader_type = len(file.types)
    file.types.append(donor.serialized_type)
    material_tree = material_template.read_typetree(check_read=True)

    expected, material_refs = [], []
    next_id = max(file.objects) + 1
    for name, fragment, properties in zip(PASSES, FRAGMENTS, pass_properties(source), strict=True):
        shader_id, material_id = next_id, next_id + 1
        _append(file, donor, shader_id, shader_tree(donor, name, fragment, properties), shader_type)
        saved = _saved(properties)
        material = {**material_tree, "m_Name": MARKER + "_" + name, "m_Shader": _pointer(shader_id),
                    "m_ShaderKeywords": _KEYWORD, "m_CustomRenderQueue": -1, "m_SavedProperties": saved,
                    "stringTagMap": [], "disabledShaderPasses": []}
        _append(file, material_template, material_id, material, material_type)
        expected.append((name, saved))
        material_refs.append(_pointer(material_id))
        next_id += 2

    game_id, transform_id, renderer_id = range(next_id, next_id + 3)
    parent_data = parent.read_typetree(check_read=True)
    parent_data["m_Children"].append(_pointer(transform_id))
    parent.save_typetree(parent_data)
    marker = {**game, "m_Name": MARKER, "m_IsActive": True, "m_StaticEditorFlags": 0,
              "m_Component": [{"component": _pointer(pid)} for pid in (transform_id, renderer_id)]}
    _append_object(rig, game_id, marker)
    _append_object(parent, transform_id, _transform(parent, {}, game_id, parent.path_id, []))
    renderer_tree = renderer.read_typetree(check_read=True)
    renderer_tree.update(m_GameObject=_pointer(game_id), m_Enabled=False, m_Materials=material_refs,
                         m_StaticBatchInfo={"firstSubMesh": 0, "subMeshCount": 0}, m_StaticBatchRoot=_pointer(0))
    _append_object(renderer, renderer_id, renderer_tree)

    serialized = environment.file.save(packer="lz4")
    del environment
    reopened = UnityPy.load(serialized)
    require(parsed_scene_identity(reopened) == baseline, "The camera carrier changed the original stage scene identity.")
    _check_carrier(reopened, expected)
    return serialized, {"marker": f"{RIG_ROOT}/{MARKER}", "passes": list(PASSES), **source}
