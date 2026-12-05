"""Opt-in original-camera cracker shader for authored stage trajectory rows."""

from stage_cracker_clock import CLOCK_GLSL
from stage_shaft_program import SOURCE_PASS, assemble_transparent_program, make_transparent_stage_shader


CRACKER_SHADER = "Elichika/StageCracker"
ATLAS_PROPERTY = "_MainTex"
TRAJECTORY_PROPERTY = "_CrackerTrajectory"

# Vertices encode corner signs (-1 or 1) in XY and the integer particle slot
# in Z. UV0 is a bottom-origin unit corner. Trajectories are on the verified
# identity stage rig, with per-anchor transforms applied before upload.
VERTEX = b"""#version 300 es
precision highp float;
precision highp int;
in highp vec4 in_POSITION0;
in highp vec2 in_TEXCOORD0;
in highp vec4 in_COLOR0;
uniform highp vec4 hlslcc_mtx4x4unity_ObjectToWorld[4];
uniform highp vec4 hlslcc_mtx4x4unity_MatrixV[4];
uniform highp vec4 hlslcc_mtx4x4unity_MatrixVP[4];
uniform highp sampler2D _CrackerTrajectory;
out highp vec2 v_CrackerUv;
out highp vec4 v_CrackerColor;
""" + CLOCK_GLSL + b"""

void main() {
    ivec2 extent = textureSize(_CrackerTrajectory, 0);
    vec3 scaledX = hlslcc_mtx4x4unity_ObjectToWorld[0].xyz;
    int row = crackerTrajectoryRow(scaledX, extent.y);
    int slot = int(in_POSITION0.z);
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    v_CrackerUv = vec2(0.0);
    v_CrackerColor = vec4(0.0);
    if (row < 0 || slot < 0 || slot >= extent.x / 2) {
        return;
    }
    vec4 center = texelFetch(_CrackerTrajectory, ivec2(slot * 2, row), 0);
    vec4 pose = texelFetch(_CrackerTrajectory, ivec2(slot * 2 + 1, row), 0);
    if (pose.w <= 0.0 || center.w <= 0.0) {
        return;
    }

    mat3 view = mat3(hlslcc_mtx4x4unity_MatrixV[0].xyz, hlslcc_mtx4x4unity_MatrixV[1].xyz,
                     hlslcc_mtx4x4unity_MatrixV[2].xyz);
    mat4 viewProjection = mat4(hlslcc_mtx4x4unity_MatrixVP[0], hlslcc_mtx4x4unity_MatrixVP[1],
                               hlslcc_mtx4x4unity_MatrixVP[2], hlslcc_mtx4x4unity_MatrixVP[3]);
    mat3 basis = mat3(normalize(scaledX), hlslcc_mtx4x4unity_ObjectToWorld[1].xyz,
                      hlslcc_mtx4x4unity_ObjectToWorld[2].xyz);
    vec3 worldCenter = basis * center.xyz + hlslcc_mtx4x4unity_ObjectToWorld[3].xyz;
    vec2 corner = mat2(pose.x, pose.y, -pose.y, pose.x) * (in_POSITION0.xy * vec2(0.02, 0.03));
    vec3 world = worldCenter + inverse(view) * vec3(corner, 0.0);
    gl_Position = viewProjection * vec4(world, 1.0);

    int cell = int(pose.z);
    vec2 origin = vec2(float(cell % 4), float(3 - cell / 4));
    v_CrackerUv = (origin + in_TEXCOORD0) * 0.25;
    v_CrackerColor = in_COLOR0 * vec4(1.0, 1.0, 1.0, center.w);
}
"""

# The atlas is serialized from its source-image top row using the ordinary
# Unity texture row flip. Trajectory texels bypass that image conversion.
FRAGMENT = b"""#version 300 es
precision highp float;
in highp vec2 v_CrackerUv;
in highp vec4 v_CrackerColor;
uniform highp sampler2D _MainTex;
layout(location = 0) out highp vec4 SV_Target0;

void main() {
    SV_Target0 = texture(_MainTex, v_CrackerUv) * v_CrackerColor;
}
"""


def make_cracker_shader(template, *, culling=0):
    """Return the isolated Android shader tree for the verified source state."""
    if type(culling) is not int or culling != 0:
        raise ValueError("The source cracker passes have culling disabled.")
    state = {**SOURCE_PASS, "destBlend": 10, "culling": culling}
    properties = {name: (4, (0., 0., 0., 0.)) for name in (ATLAS_PROPERTY, TRAJECTORY_PROPERTY)}
    tree = make_transparent_stage_shader(template, assemble_transparent_program(template, VERTEX, FRAGMENT),
                                         CRACKER_SHADER, state, properties)
    subshader, = tree["m_ParsedForm"]["m_SubShaders"]
    subshader["m_Tags"]["tags"].append(("DisableBatching", "True"))
    return tree
