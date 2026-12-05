"""Opt-in GLES3 source shaft program with explicit view and camera inputs."""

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

FRAGMENT = b"""#version 300 es
precision highp float;
in highp vec3 v_ShaftViewPosition;
in highp vec4 v_ShaftClipPosition;
in mediump vec4 v_ShaftVertexColor;
uniform highp sampler2D _CameraDepthTexture;
uniform highp mat4 _ShaftInverseProjection;
uniform highp vec4 _ShaftDepthUvTransform;
uniform highp vec2 _ShaftDepthToNdc;
uniform highp vec3 _ShaftOriginView;
uniform highp vec3 _ShaftDirectionView;
uniform highp float _ShaftLength;
uniform highp float _ShaftConeApexOffset;
uniform highp vec2 _ShaftConeCos;
uniform highp float _ShaftAngularPower;
uniform highp vec3 _ShaftLightColor;
uniform highp float _ShaftLightIntensity;
uniform highp float _ShaftAlphaMultiplier;
uniform highp float _ShaftDepthFadeDistance;
layout(location = 0) out highp vec4 SV_Target0;

float saturate(float value) {
    return clamp(value, 0.0, 1.0);
}

void main() {
    vec3 view = v_ShaftViewPosition;
    vec3 ray = view - _ShaftOriginView;
    float distanceToOrigin = length(ray);
    float radial = saturate(_ShaftLength + 1.0 - max(0.0001, distanceToOrigin));
    float angular = 1.0;
    float coneRange = _ShaftConeCos.x - _ShaftConeCos.y;
    vec3 coneRay = ray + _ShaftConeApexOffset * _ShaftDirectionView;
    float coneDistance = length(coneRay);
    if (coneDistance > 0.0 && coneRange > 0.0) {
        float cone = (dot(_ShaftDirectionView, coneRay) / coneDistance - _ShaftConeCos.y) / coneRange;
        angular = pow(saturate(cone), _ShaftAngularPower);
    }
    float viewLength = length(view);
    float facing = viewLength > 0.0
        ? saturate(4.0 - 4.0 * abs(dot(_ShaftDirectionView, view) / viewLength))
        : 0.0;

    vec2 ndc = v_ShaftClipPosition.xy / v_ShaftClipPosition.w;
    vec2 sampleUv = ndc * _ShaftDepthUvTransform.xy + _ShaftDepthUvTransform.zw;
    float deviceDepth = texture(_CameraDepthTexture, sampleUv).r;
    float ndcDepth = deviceDepth * _ShaftDepthToNdc.x + _ShaftDepthToNdc.y;
    vec4 sceneView = _ShaftInverseProjection * vec4(ndc, ndcDepth, 1.0);
    float sceneZ = sceneView.z / sceneView.w;
    float z = view.z;
    float alpha = v_ShaftVertexColor.a * _ShaftAlphaMultiplier
        * saturate(-z / _ShaftDepthFadeDistance)
        * saturate((z - sceneZ) / _ShaftDepthFadeDistance);
    vec3 rgb = v_ShaftVertexColor.rgb * _ShaftLightColor
        * (_ShaftLightIntensity * radial * angular * facing);
    SV_Target0 = vec4(rgb, alpha);
}
"""


def assemble_shaft_program(template):
    """Return the preserved index and framed program for a tested Unity donor."""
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
        rebuilt = b"#ifdef VERTEX\n" + VERTEX + b"#endif\n#ifdef FRAGMENT\n" + FRAGMENT + b"#endif\n"
        matches.append((index, _replace_program_code(raw, reader, program, rebuilt)))
    if len(matches) != 1:
        raise ValueError("Choose a unique stock GLES3 vertex-color program.")
    return matches[0]
