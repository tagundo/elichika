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
from sifac_shared_diffusion import _carrier, _local, _material_tree, _resource_target, _shader_pass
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


def shader_tree(donor, name, fragment, properties, prefix=_SHADER):
    assembled = assemble_transparent_program(donor, VERTEX, fragment)
    tree = make_transparent_stage_shader(donor, assembled, prefix + name, _PASS_STATE, properties)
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


def _check_carrier(environment, expected, resource_name, external_index, marker_name, prefix):
    _, draw, _ = _carrier(environment, marker_name)
    renderer = draw.read()
    resource = environment.file.files[resource_name]
    for (name, saved), pointer in zip(expected, renderer.m_Materials, strict=True):
        require(pointer.m_FileID == external_index, "The diffusion marker lost its existing sharedAssets route.")
        bound = _local(resource, _pointer(pointer.m_PathID), "Material")
        material = _material_tree(bound, name, marker_name)
        require(pointer.deref() is bound and material["m_SavedProperties"] == saved,
                "The diffusion marker's material parameters changed during serialization.")
        _shader_pass(_local(resource, material["m_Shader"], "Shader"), name, prefix)


def apply_stage_overlay(stage, shader_donor, light_data, *, flares=(), depth=False, focus=None):
    """Add four native camera passes using an already bound stage sharedAssets CAB."""
    source = read_diffusion(light_data)
    require(source["mix"] > 0, "The source stage does not enable diffusion.")
    fragments = FRAGMENTS
    if flares:
        fragments = (*FRAGMENTS[:3], flare_fragment(flares))
        source["flares"] = list(flares)
    stage, report = _embed(stage, shader_donor, source, MARKER, _SHADER, fragments, pass_properties(source))
    if depth:
        params = depth_ranges(light_data)
        if params:
            if focus:
                params.update(animated=focus, source=focus["source"])
            stage, report["depth"] = _embed(stage, shader_donor, params, DEPTH_MARKER, DEPTH_PREFIX,
                                             depth_fragments(), depth_properties(params))
    return stage, report


def _embed(stage, shader_donor, source, marker_name, prefix, fragments, properties_by_pass):
    environment = UnityPy.load(stage)
    baseline = parsed_scene_identity(environment)
    require(not any(obj.type.name == "GameObject" and obj.peek_name() == marker_name for obj in environment.objects),
            "The stage already contains a diffusion marker.")
    donor, = [obj for obj in UnityPy.load(shader_donor).objects
              if obj.type.name == "Shader" and obj.read().m_ParsedForm.m_Name == "AS/General/Transparent"]
    rig, game, parent = _rig(environment)
    file = rig.assets_file
    renderer = next(obj for obj in file.objects.values() if obj.type.name == "MeshRenderer")
    resource, external_index, material_template, shader_template = _resource_target(environment, file, donor)
    resource_name = resource.name
    material_tree = material_template.read_typetree(check_read=True)

    expected, material_refs = [], []
    next_id = max((0, *resource.objects)) + 1
    require(next_id + 2 * len(PASSES) <= 2**63, "The stage resource CAB has no free camera-pass PathIDs.")
    for name, fragment, properties in zip(PASSES, fragments, properties_by_pass, strict=True):
        shader_id, material_id = next_id, next_id + 1
        _append(resource, shader_template, shader_id, shader_tree(donor, name, fragment, properties, prefix),
                shader_template.type_id)
        saved = _saved(properties)
        material = {**material_tree, "m_Name": marker_name + "_" + name, "m_Shader": _pointer(shader_id),
                    "m_ShaderKeywords": _KEYWORD, "m_CustomRenderQueue": -1, "m_SavedProperties": saved,
                    "stringTagMap": [], "disabledShaderPasses": []}
        _append(resource, material_template, material_id, material, material_template.type_id)
        expected.append((name, saved))
        material_refs.append({"m_FileID": external_index, "m_PathID": material_id})
        next_id += 2

    scene_start = max((0, *file.objects)) + 1
    animated = source.get("animated")
    require(scene_start + (7 if animated else 3) <= 2**63, "The stage scene CAB has no free carrier PathIDs.")
    game_id, transform_id, renderer_id = range(scene_start, scene_start + 3)
    parent_data = parent.read_typetree(check_read=True)
    parent_data["m_Children"].append(_pointer(transform_id))
    parent.save_typetree(parent_data)
    marker = {**game, "m_Name": marker_name, "m_IsActive": True, "m_StaticEditorFlags": 0,
              "m_Component": [{"component": _pointer(pid)} for pid in (transform_id, renderer_id)]}
    _append_object(rig, game_id, marker)
    children = []
    if animated:
        for i, name in enumerate(("Near", "Far")):
            child = scene_start + 3 + i * 2
            children.append(child + 1)
            _append_object(rig, child, {**marker, "m_Name": name, "m_Component": [{"component": _pointer(child + 1)}]})
            rest = {"translation": animated["initial"][3*i:3*i+3]}
            _append_object(parent, child + 1, _transform(parent, rest, child, transform_id, []))
    _append_object(parent, transform_id, _transform(parent, {}, game_id, parent.path_id, children))
    renderer_tree = renderer.read_typetree(check_read=True)
    renderer_tree.update(m_GameObject=_pointer(game_id), m_Enabled=False, m_Materials=material_refs,
                         m_StaticBatchInfo={"firstSubMesh": 0, "subMeshCount": 0}, m_StaticBatchRoot=_pointer(0))
    _append_object(renderer, renderer_id, renderer_tree)

    serialized = environment.file.save(packer="lz4")
    del environment
    reopened = UnityPy.load(serialized)
    require(parsed_scene_identity(reopened) == baseline, "The camera carrier changed the original stage scene identity.")
    _check_carrier(reopened, expected, resource_name, external_index, marker_name, prefix)
    return serialized, {"marker": f"{RIG_ROOT}/{marker_name}", "passes": list(PASSES),
                        "sourceResourceCAB": resource_name, "sceneExternalFileId": external_index, **source}


DEPTH_MARKER = "ElichikaSifacDepthOfField"
DEPTH_PREFIX = "Hidden/Elichika/SifacDepthOfField/"
# resolve_flare_colors(stage id, [0, 1]) from stage_datas.bin (0b6fc57d849491e4)
# and camera_env_datas.bin (901227e649a77ed2). The second key is black in both environments.
FLARE_COLORS = {"st011": ((255, 232, 145, 255), (0, 0, 0, 255)), "st101": ((255, 214, 232, 255), (0, 0, 0, 255))}


def scene_flares(path, stage, *, score=None):
    """Read the kind-0 listener on the default scene, distinct from scene_stage."""
    from pathlib import Path
    import re
    from webtools.core.sifac_stage_flare import parse_flare_events, SHIPPED_FLARE_PARAMETERS, listener_events

    path = Path(path)
    match = re.fullmatch(r"scene_stage_([0-9]{4})_00\.btlb", path.name)
    if not match or stage not in FLARE_COLORS:
        return []
    # The daydream score and default scene belong to 1370 even though its stage file says 1360.
    chart = re.match(r"score_([0-9]{4})_00_", Path(score).name) if score else None
    song = chart[1] if chart else match[1]
    scene = path.with_name(f"scene_{song}_000_default.btlb")
    if not scene.is_file():
        return []
    raw = scene.read_bytes()
    events = parse_flare_events(raw)
    require(not listener_events(raw, (101,)), "Animated flare shutdown needs its own envelope.")
    for event in events:
        key = event["key"]
        require(
            event["action"] == "create"
            and event["sourceFrame"] == 0
            and SHIPPED_FLARE_PARAMETERS.get(key) == event["fields"],
            "Unknown flare settings.",
        )
        event.update(
            rgba=list(FLARE_COLORS[stage][key]),
            source=scene.name,
            sourceSha256=sha256(raw).hexdigest(),
            texture="analytic soft edge approximation",
        )
    return events


def flare_fragment(flares):
    """Apply the two fixed, camera-locked quads at the end of the diffusion composite."""
    code = []
    for index, event in enumerate(flares):
        f = event["fields"]
        x, y, w, h = (f[k] for k in ("posX", "posY", "sizeW", "sizeH"))
        rgba = [c / 255 for c in event["rgba"]]
        color = "vec3(" + ",".join(str(v) for v in rgba[:3]) + ")"
        code.append(f"vec2 q{index} = (uv*2.0-1.0-vec2({x},{y}))/vec2({w},{h});")
        code.append(
            f"float a{index} = {f['intensity'] * rgba[3]}*(1.0-smoothstep(0.0,1.0,abs(q{index}.y)))"
            f"*(1.0-smoothstep(0.8,1.0,abs(q{index}.x)));"
        )
        if f["blend"] == 2:
            code.append(f"SV_Target0.rgb += {color}*a{index};")
        else:
            require(f["blend"] == 0, "Unsupported flare blend.")
            code.append(f"SV_Target0.rgb = mix(SV_Target0.rgb,{color},a{index});")
    return _COMPOSITE.rsplit(b"}", 1)[0] + ("\n".join(code) + "\n}\n").encode("ascii")


def depth_ranges(light_data):
    data = parse_stage_light_data(light_data)["sections"].get("dofData")
    if not data:
        return None
    result = {}
    for side in ("near", "far"):
        a, b, r = [data[side + suffix] for suffix in ("Start", "End", "Rate")]
        require(0 <= a <= b <= 100000 and 0 <= r <= 1 and (r == 0 or b - a >= 0.0001), "Invalid focus range.")
        result[side] = [a, b, r, 0.0]
    near, far = result["near"], result["far"]
    if not (near[2] or far[2]):
        return None
    require(not near[2] or not far[2] or near[1] <= far[0], "Overlapping focus ranges.")
    return {**result, "source": "stage LGT, fixed ranges, no member autofocus"}


def depth_properties(params):
    first = {_MAIN_TEXTURE: _SAMPLER, "_SifacDofStep": _ZERO_VECTOR}
    return (
        first,
        first,
        first,
        {
            _MAIN_TEXTURE: _SAMPLER,
            "_SifacDofBlurred": _SAMPLER,
            "_SifacDofDepth": _SAMPLER,
            "_SifacDofCamera": _ZERO_VECTOR,
            "_SifacDofNear": (1, tuple(params["near"])),
            "_SifacDofFar": (1, tuple(params["far"])),
        },
    )


def depth_fragments():
    # android_mv_source_dof.h: 0 = bypass, 1 = live depth, 2 = capture snapshot,
    # 3 = copy the raw device depth to an RFloat render texture before the overlay.
    composite = (
        _HEADER
        + b"""
uniform highp sampler2D _CameraDepthTexture;
uniform highp sampler2D _SifacDofDepth;
uniform highp sampler2D _SifacDofBlurred;
uniform highp vec4 _SifacDofCamera;
uniform highp vec4 _SifacDofNear;
uniform highp vec4 _SifacDofFar;
float ramp(float z, vec4 control) {
    return clamp((z-control.x)/max(control.y-control.x,0.0001),0.0,1.0);
}
void main() {
    vec4 base=texture(_MainTex,uv);
    vec4 c=_SifacDofCamera;
    if (c.w>2.5) { SV_Target0=vec4(base.rrr,1.0); return; }
    if (c.w<0.5) { SV_Target0=base; return; }
    float sampleZ=c.w>1.5 ? texture(_SifacDofDepth,uv).r : texture(_CameraDepthTexture,uv).r;
    float z=c.z>0.5 ? 1.0-sampleZ : sampleZ;
    float distanceZ=c.x*c.y/max(c.y-z*(c.y-c.x),0.000001);
    float blur=max((1.0-ramp(distanceZ,_SifacDofNear))*_SifacDofNear.z,
                   ramp(distanceZ,_SifacDofFar)*_SifacDofFar.z);
    SV_Target0=vec4(mix(base.rgb,texture(_SifacDofBlurred,uv).rgb,blur),base.a);
}
"""
    )
    steps = tuple(
        f.replace(b"_SifacDownsampleStep", b"_SifacDofStep")
        .replace(b"_SifacDiffusionStep", b"_SifacDofStep")
        .replace(b"vec2 stepUV = ", b"vec2 stepUV = 0.25 * ")
        for f in FRAGMENTS[:3]
    )
    return (*steps, composite)
