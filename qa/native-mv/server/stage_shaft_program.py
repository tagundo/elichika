"""Opt-in GLES3 source shaft program with explicit view and camera inputs."""

from math import cos, radians
from struct import Struct

from UnityPy.enums import ShaderGpuProgramType
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_shader_emission import _replace_program_code


# Unity BlendMode and CompareFunction values for the source billboard pass.
SOURCE_PASS = {
    "srcBlend": 5, "destBlend": 1, "srcBlendAlpha": 8, "destBlendAlpha": 1,
    "blendOp": 0, "blendOpAlpha": 0, "zTest": 4, "zWrite": 0, "culling": 0,
    "stencilEnabled": False,
}
SHAFT_SHADER = "Elichika/StageShaft"
SHAFT_FLOATS = {"_ShaftLength": 10., "_ShaftAngularPower": 1., "_ShaftLightIntensity": 1.,
                "_ShaftAlphaMultiplier": 1., "_ShaftDepthFadeDistance": 1.}
SHAFT_VECTORS = {"_ShaftConeCos": (1., cos(radians(7.5)), 0., 0.),
                 "_ShaftRadialFalloff": (1., -1., 11., 0.),
                 "_ShaftLightColor": (1., 1., 1., 1.)}
_WORD = Struct("<I")
_ENTRY = Struct("<II")
_KEYWORDS = ["_VERTEX_COLOR_ON"]

# Positions are already in camera view space and the direction is a unit vector
# in that same space. The caller supplies the GPU projection and its inverse.
# UV scale/bias maps NDC XY to the actual depth target. Depth scale/bias maps
# its sampled device depth to NDC Z. The program does not own either camera.
VERTEX = b"""#version 300 es
precision highp float;
in highp vec4 in_POSITION0;
in mediump vec4 in_COLOR0;
uniform highp mat4 _ShaftProjection;
out highp vec3 v_ShaftViewPosition;
out highp vec4 v_ShaftClipPosition;
out mediump vec4 v_ShaftVertexColor;

void main() {
    v_ShaftViewPosition = in_POSITION0.xyz;
    v_ShaftVertexColor = in_COLOR0;
    v_ShaftClipPosition = _ShaftProjection * vec4(v_ShaftViewPosition, 1.0);
    gl_Position = v_ShaftClipPosition;
}
"""

_FRAGMENT_INPUTS = b"""#version 300 es
precision highp float;
in highp vec3 v_ShaftViewPosition;
in highp vec4 v_ShaftClipPosition;
in mediump vec4 v_ShaftVertexColor;
uniform highp sampler2D _CameraDepthTexture;
uniform highp vec4 _ShaftConeCos;
uniform highp vec4 _ShaftRadialFalloff;
uniform highp float _ShaftAngularPower;
uniform highp vec4 _ShaftLightColor;
uniform highp float _ShaftLightIntensity;
uniform highp float _ShaftAlphaMultiplier;
uniform highp float _ShaftDepthFadeDistance;
layout(location = 0) out highp vec4 SV_Target0;
"""

_SHAFT_COLOR = b"""
float saturate(float value) {
    return clamp(value, 0.0, 1.0);
}

vec4 shadeShaft(vec3 originView, vec3 directionView, float coneApexOffset, float sceneZ) {
    vec3 view = v_ShaftViewPosition;
    vec3 ray = view - originView;
    // The source samples radial power, gain, and bias independently of
    // the billboard length. The last lane is the light's origin radius.
    float radialDistance = max(0.0001, length(ray) - _ShaftRadialFalloff.w);
    float radial = saturate(pow(radialDistance, _ShaftRadialFalloff.x)
        * _ShaftRadialFalloff.y + _ShaftRadialFalloff.z);
    float angular = 1.0;
    float coneRange = _ShaftConeCos.x - _ShaftConeCos.y;
    vec3 coneRay = ray + coneApexOffset * directionView;
    float coneDistance = length(coneRay);
    if (coneDistance > 0.0 && coneRange > 0.0) {
        float cone = (dot(directionView, coneRay) / coneDistance - _ShaftConeCos.y) / coneRange;
        angular = pow(saturate(cone), _ShaftAngularPower);
    }
    float viewLength = length(view);
    float facing = viewLength > 0.0
        ? saturate(4.0 - 4.0 * abs(dot(directionView, view) / viewLength))
        : 0.0;
    float z = view.z;
    float alpha = v_ShaftVertexColor.a * _ShaftLightColor.a * _ShaftAlphaMultiplier
        * saturate(-z / _ShaftDepthFadeDistance)
        * saturate((z - sceneZ) / _ShaftDepthFadeDistance);
    vec3 rgb = v_ShaftVertexColor.rgb * _ShaftLightColor.rgb
        * (min(1.0, _ShaftLightIntensity) * radial * angular * facing);
    return vec4(rgb, alpha);
}
"""

FRAGMENT = _FRAGMENT_INPUTS + b"""
uniform highp mat4 _ShaftInverseProjection;
uniform highp vec4 _ShaftDepthUvTransform;
uniform highp vec2 _ShaftDepthToNdc;
uniform highp vec3 _ShaftOriginView;
uniform highp vec3 _ShaftDirectionView;
uniform highp float _ShaftConeApexOffset;
""" + _SHAFT_COLOR + b"""

void main() {
    vec2 ndc = v_ShaftClipPosition.xy / v_ShaftClipPosition.w;
    vec2 sampleUv = ndc * _ShaftDepthUvTransform.xy + _ShaftDepthUvTransform.zw;
    float deviceDepth = texture(_CameraDepthTexture, sampleUv).r;
    float ndcDepth = deviceDepth * _ShaftDepthToNdc.x + _ShaftDepthToNdc.y;
    vec4 sceneView = _ShaftInverseProjection * vec4(ndc, ndcDepth, 1.0);
    SV_Target0 = shadeShaft(_ShaftOriginView, _ShaftDirectionView, _ShaftConeApexOffset, sceneView.z / sceneView.w);
}
"""

# The authored quad stores opposite signed half-widths in XY and axial
# positions 0 and -length in Z. GPU width is extruded in the view XY plane.
# The mesh bounds must include that width also along the local shaft axis.
WORLD_VERTEX = b"""#version 300 es
precision highp float;
in highp vec4 in_POSITION0;
in mediump vec4 in_COLOR0;
uniform highp vec4 hlslcc_mtx4x4unity_ObjectToWorld[4];
uniform highp vec4 hlslcc_mtx4x4unity_MatrixV[4];
uniform highp vec4 hlslcc_mtx4x4unity_MatrixVP[4];
uniform highp vec4 _ProjectionParams;
uniform highp float _ShaftLength;
out highp vec3 v_ShaftViewPosition;
out highp vec4 v_ShaftClipPosition;
out mediump vec4 v_ShaftVertexColor;
flat out highp vec3 v_ShaftOriginView;
flat out highp vec3 v_ShaftDirectionView;

void main() {
    mat4 view = mat4(hlslcc_mtx4x4unity_MatrixV[0], hlslcc_mtx4x4unity_MatrixV[1],
                     hlslcc_mtx4x4unity_MatrixV[2], hlslcc_mtx4x4unity_MatrixV[3]);
    mat4 viewProjection = mat4(hlslcc_mtx4x4unity_MatrixVP[0], hlslcc_mtx4x4unity_MatrixVP[1],
                               hlslcc_mtx4x4unity_MatrixVP[2], hlslcc_mtx4x4unity_MatrixVP[3]);
    vec3 origin = hlslcc_mtx4x4unity_ObjectToWorld[3].xyz;
    vec3 axis = normalize(-hlslcc_mtx4x4unity_ObjectToWorld[2].xyz);
    vec3 originView = (view * vec4(origin, 1.0)).xyz;
    vec3 farView = (view * vec4(origin + axis * _ShaftLength, 1.0)).xyz;
    vec2 span = farView.xy - originView.xy;
    float projectedLength = length(span);
    vec2 lateral = projectedLength > 0.0 ? in_POSITION0.yx * span.yx / projectedLength : vec2(0.0);
    vec3 world = origin - axis * in_POSITION0.z + inverse(mat3(view)) * vec3(lateral, 0.0);
    v_ShaftViewPosition = (view * vec4(world, 1.0)).xyz;
    v_ShaftOriginView = originView;
    v_ShaftDirectionView = normalize(mat3(view) * axis);
    v_ShaftVertexColor = in_COLOR0;
    gl_Position = viewProjection * vec4(world, 1.0);
    v_ShaftClipPosition = gl_Position;
    v_ShaftClipPosition.y *= _ProjectionParams.x;
}
"""

# The stock GL depth pass samples this projected UV and reconstructs positive
# linear eye depth from _ZBufferParams.zw. The source uses negative view Z.
WORLD_FRAGMENT = _FRAGMENT_INPUTS + b"""
flat in highp vec3 v_ShaftOriginView;
flat in highp vec3 v_ShaftDirectionView;
uniform highp vec4 _ZBufferParams;
""" + _SHAFT_COLOR + b"""

void main() {
    vec2 sampleUv = v_ShaftClipPosition.xy / v_ShaftClipPosition.w * 0.5 + 0.5;
    float deviceDepth = texture(_CameraDepthTexture, sampleUv).r;
    float sceneZ = -1.0 / (_ZBufferParams.z * deviceDepth + _ZBufferParams.w);
    SV_Target0 = shadeShaft(v_ShaftOriginView, v_ShaftDirectionView, _ShaftConeCos.z, sceneZ);
}
"""


def assemble_shaft_program(template, *, world_mesh=False):
    """Return the preserved index and framed program for a tested Unity donor."""
    vertex, fragment = (WORLD_VERTEX, WORLD_FRAGMENT) if world_mesh else (VERTEX, FRAGMENT)
    return assemble_transparent_program(template, vertex, fragment)


def assemble_transparent_program(template, vertex, fragment):
    """Frame authored GLSL in the stock Android vertex-color program."""
    tree = template.read_typetree(check_read=True)
    parsed = tree["m_ParsedForm"]
    if (parsed["m_Name"] != "AS/General/Transparent" or int(template.assets_file.target_platform) != 13
            or tuple(template.version[:2]) != (2018, 4) or tree["platforms"] != [9] or tree["offsets"] != [0]
            or tree["compressedLengths"] != [len(tree["compressedBlob"])]
            or len(tree["decompressedLengths"]) != 1 or not 0 < tree["decompressedLengths"][0] <= 1 << 20):
        raise ValueError("Choose the Android GLES3 transparent shader template.")
    blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
    count, = _WORD.unpack_from(blob)
    directory_end = _WORD.size + count * _ENTRY.size
    if not 0 < count <= 128 or directory_end > len(blob):
        raise ValueError("The shader program directory is invalid.")
    matches = []
    for index, (offset, size) in enumerate(_ENTRY.iter_unpack(blob[_WORD.size:directory_end])):
        if offset < directory_end or size <= 0 or offset + size > len(blob) or offset % 4 or size % 4:
            raise ValueError("A transparent shader program is outside its directory.")
        raw = blob[offset:offset + size]
        reader = EndianBinaryReader(raw, endian="<")
        program = ShaderSubProgram(reader)
        if program.m_Keywords != _KEYWORDS or not program.m_ProgramCode:
            continue
        code = program.m_ProgramCode
        if (program.m_ProgramType != ShaderGpuProgramType.kShaderGpuProgramGLES3
                or code.count(b"#ifdef VERTEX") != 1 or code.count(b"#ifdef FRAGMENT") != 1
                or b"in_POSITION0;" not in code or b"in_COLOR0;" not in code):
            raise ValueError("The stock transparent vertex-color program has an unexpected GLES3 ABI.")
        rebuilt = b"#ifdef VERTEX\n" + vertex + b"#endif\n#ifdef FRAGMENT\n" + fragment + b"#endif\n"
        matches.append((index, _replace_program_code(raw, reader, program, rebuilt)))
    if len(matches) != 1:
        raise ValueError("Choose a unique stock GLES3 vertex-color program.")
    return matches[0]


def make_shaft_shader(template):
    """Return a local UnityFS shader tree for the verified rear shaft profile."""
    properties = {name: (2, (value, 0., 0., 0.)) for name, value in SHAFT_FLOATS.items()}
    properties["_ShaftConeCos"] = (1, SHAFT_VECTORS["_ShaftConeCos"])
    properties["_ShaftRadialFalloff"] = (1, SHAFT_VECTORS["_ShaftRadialFalloff"])
    properties["_ShaftLightColor"] = (0, SHAFT_VECTORS["_ShaftLightColor"])
    return make_transparent_stage_shader(template, assemble_shaft_program(template, world_mesh=True),
                                         SHAFT_SHADER, SOURCE_PASS, properties)


def make_transparent_stage_shader(template, assembled, shader_name, pass_state, properties):
    index, program = assembled
    tree = template.read_typetree(check_read=True)
    parsed = tree["m_ParsedForm"]
    subshader, = parsed["m_SubShaders"]
    pass_, = subshader["m_Passes"]
    vertex, = [row for row in pass_["progVertex"]["m_SubPrograms"] if row["m_KeywordIndices"] == [3]]
    fragment, = [row for row in pass_["progFragment"]["m_SubPrograms"] if row["m_KeywordIndices"] == [3]]
    if (index != 8 or vertex["m_BlobIndex"] != index or fragment["m_BlobIndex"] != 24
            or ("_VERTEX_COLOR_ON", 3) not in pass_["m_NameIndices"]
            or vertex["m_Channels"] != {"m_Channels": [], "m_SourceMap": 25}):
        raise ValueError("The stock Shader pass does not bind the verified vertex-color GLES3 program.")
    pass_["progVertex"]["m_SubPrograms"] = [vertex]
    pass_["progFragment"]["m_SubPrograms"] = [fragment]
    pass_.update(m_HasInstancingVariant=False, m_HasProceduralInstancingVariant=False)

    def constant(value):
        return {"val": float(value), "name": "<noninit>"}

    state = pass_["m_State"]
    for name in ("srcBlend", "destBlend", "srcBlendAlpha", "destBlendAlpha", "blendOp", "blendOpAlpha"):
        state["rtBlend0"][name] = constant(pass_state[name])
    for name in ("zTest", "zWrite", "culling"):
        state[name] = constant(pass_state[name])
    for name in ("stencilOp", "stencilOpFront", "stencilOpBack"):
        state[name] = {field: constant(value) for field, value in (("pass", 0), ("fail", 0), ("zFail", 0), ("comp", 8))}
    for name in ("stencilReadMask", "stencilWriteMask", "stencilRef"):
        state[name] = constant(0)

    stock_properties = {row["m_Name"]: row for row in parsed["m_PropInfo"]["m_Props"]}
    authored = []
    for name, (kind, lanes) in properties.items():
        shape = stock_properties["_MainTex" if kind == 4 else "_TintColor"]
        prop = {**shape, "m_Name": name, "m_Description": name, "m_Flags": 0, "m_Type": kind,
                "m_Attributes": []}
        prop.update({f"m_DefValue[{lane}]": value for lane, value in enumerate(lanes)})
        authored.append(prop)
    parsed["m_PropInfo"]["m_Props"] = authored

    blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
    count, = _WORD.unpack_from(blob)
    directory_end = _WORD.size + count * _ENTRY.size
    entries = list(_ENTRY.iter_unpack(blob[_WORD.size:directory_end]))
    updated, cursor = bytearray(blob[:directory_end]), directory_end
    for i, (offset, size) in sorted(enumerate(entries), key=lambda row: row[1][0]):
        if offset < cursor:
            raise ValueError("The stock Shader program directory overlaps.")
        updated.extend(blob[cursor:offset])
        raw = program if i == index else blob[offset:offset + size]
        _ENTRY.pack_into(updated, _WORD.size + i * _ENTRY.size, len(updated), len(raw))
        updated.extend(raw)
        cursor = offset + size
    updated.extend(blob[cursor:])
    packed = CompressionHelper.compress_lz4(bytes(updated))
    tree.update(m_Name=shader_name, m_Dependencies=[], compressedBlob=packed,
                compressedLengths=[len(packed)], decompressedLengths=[len(updated)])
    parsed.update(m_Name=shader_name, m_Dependencies=[], m_FallbackName="")
    return tree
