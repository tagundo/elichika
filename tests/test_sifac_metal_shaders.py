#!/usr/bin/env python3
"""Metal shader conversion: container, tables, text and the values it computes.

The small programs here are written for the test. The game's own shaders are
private: set SIFAC_METAL_BANK to the plain SF59 bundle and SIFAC_METAL_STOCK to
a folder of stock pairs (a_*.unity, i_*.unity) to run those parts too.
"""
import copy
import os
import re
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
import metal_compare  # noqa: E402
import sifac_metal_shaders as metal  # noqa: E402

VERTEX, FRAGMENT = metal.VERTEX, metal.FRAGMENT
TOOLS = metal_compare.missing_tools()
BANK, STOCK = os.environ.get('SIFAC_METAL_BANK'), os.environ.get('SIFAC_METAL_STOCK')
# Numbers of two routes agree to this part of the larger one (or of 1).
TOLERANCE = 1e-4

PLAIN = '''#ifdef VERTEX
#version 300 es

uniform 	vec4 hlslcc_mtx4x4unity_ObjectToWorld[4];
uniform 	vec4 hlslcc_mtx4x4unity_MatrixVP[4];
uniform 	vec4 _MainTex_ST;
in highp vec4 in_POSITION0;
in highp vec2 in_TEXCOORD0;
in mediump vec4 in_COLOR0;
out highp vec2 vs_TEXCOORD0;
out mediump vec4 vs_COLOR0;
vec4 u_xlat0;
vec4 u_xlat1;
void main()
{
    u_xlat0 = in_POSITION0.yyyy * hlslcc_mtx4x4unity_ObjectToWorld[1];
    u_xlat0 = hlslcc_mtx4x4unity_ObjectToWorld[0] * in_POSITION0.xxxx + u_xlat0;
    u_xlat0 = u_xlat0 + hlslcc_mtx4x4unity_ObjectToWorld[3];
    u_xlat1 = u_xlat0.yyyy * hlslcc_mtx4x4unity_MatrixVP[1];
    gl_Position = hlslcc_mtx4x4unity_MatrixVP[3] * u_xlat0.wwww + u_xlat1;
    vs_TEXCOORD0.xy = in_TEXCOORD0.xy * _MainTex_ST.xy + _MainTex_ST.zw;
    vs_COLOR0 = in_COLOR0;
    return;
}

#endif
#ifdef FRAGMENT
#version 300 es

precision highp float;
precision highp int;
uniform 	mediump vec4 _TintColor;
uniform 	vec3 _Place;
uniform 	mediump float _Cutoff;
uniform mediump sampler2D _MainTex;
uniform mediump sampler2D unity_Lightmap;
in highp vec2 vs_TEXCOORD0;
in mediump vec4 vs_COLOR0;
layout(location = 0) out mediump vec4 SV_Target0;
mediump vec4 u_xlat16_0;
bool u_xlatb1;
mediump float u_xlat16_2;
void main()
{
    u_xlat16_0 = texture(_MainTex, vs_TEXCOORD0.xy, _Place.x);
    u_xlat16_2 = u_xlat16_0.w * _TintColor.w + (-_Cutoff);
#ifdef UNITY_ADRENO_ES3
    u_xlatb1 = !!(u_xlat16_2<0.0);
#else
    u_xlatb1 = u_xlat16_2<0.0;
#endif
    if(u_xlatb1){discard;}
    u_xlat16_0 = u_xlat16_0 * vs_COLOR0 + vec4(_Place.y);
    SV_Target0 = u_xlat16_0 * texture(unity_Lightmap, vs_TEXCOORD0.xy);
    return;
}

#endif
'''

WRITTEN = '''#ifdef VERTEX
#version 300 es
precision highp float;
in highp vec4 in_POSITION0;
in mediump vec4 in_COLOR0;
in highp vec2 in_TEXCOORD0;
uniform highp vec4 hlslcc_mtx4x4unity_ObjectToWorld[4];
uniform highp vec4 hlslcc_mtx4x4unity_MatrixVP[4];
out highp vec2 corner;
flat out highp float height;
const highp vec3 tones[3]=vec3[3](vec3(1.,.5,.25),vec3(0.2),vec3(.1,.7,1e-1));
highp float next(inout highp uint state) {
    state = state * 1664525u + 1013904223u;
    return float(state >> 8) * (1. / 16777216.);
}
mediump vec4 seen;
void half_step(inout vec2 at, float by) { at += by; seen.xy = at; }
void main() {
    mat4 vp = mat4(hlslcc_mtx4x4unity_MatrixVP[0], hlslcc_mtx4x4unity_MatrixVP[1],
                   hlslcc_mtx4x4unity_MatrixVP[2], hlslcc_mtx4x4unity_MatrixVP[3]);
    corner = in_TEXCOORD0 * 2.0 - 1.0;
    height = 0.;
    int kind = int(floor(in_COLOR0.a * 255.0 + 0.5));
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    if (kind == 7) return;
    uint state = uint(kind) * 2654435761u ^ 77u;
    vec3 sum = vec3(0.0);
    for (int i = 0; i < 6; i++) {
        if (i == kind) continue;
        if (next(state) > 0.9) break;
        sum += tones[i % 3] * next(state);
    }
    mat3 turn = transpose(mat3(vp));
    vec3 side = cross(turn * sum, vec3(0, 1, 0));
    height = kind > 3 ? length(side) : mod(sum.x * 9.0, 0.7);
    half_step(corner, mix(0.2, 0.4, step(0.5, sum.y)));
    float thread = smoothstep(vec2(0.1), vec2(0.9), corner).x;
    corner.x += thread + seen.y;
    vec3 world = hlslcc_mtx4x4unity_ObjectToWorld[3].xyz + in_POSITION0.xyz * (1.0 + sum);
    gl_Position = vp * vec4(world, 1.0);
}
#endif
#ifdef FRAGMENT
#version 300 es
precision highp float;
in highp vec2 corner;
flat in highp float height;
uniform mediump vec4 _Tint;
uniform highp vec4 _Lamp[12];
uniform highp float _Count;
uniform highp sampler2D _MainTex;
uniform mediump samplerCube _Cube;
layout(location = 0) out highp vec4 SV_Target0;
bool keep(highp float alpha) { return _Tint.a < 0.5 || alpha > _Tint.a - 0.5; }
void light(vec3 at, inout vec3 sum, inout float red) {
    int n = clamp(int(_Count), 0, 12);
    for (int i = 0; i < n; i++) {
        vec4 lamp = _Lamp[i];
        vec3 way = lamp.xyz - at;
        float far = dot(way, way);
        if (far <= 1e-12 || far >= lamp.w * lamp.w) continue;
        sum += normalize(way) * clamp(lamp.w - sqrt(far), 0.0, 1.0);
        red += lamp.x;
    }
}
void main() {
    ivec2 size = textureSize(_MainTex, 0);
    vec4 texel = texelFetch(_MainTex, ivec2(corner * vec2(size)) & (size - 1), 0);
    if (!keep(texel.a)) discard;
    vec3 sum = vec3(0.1);
    light(vec3(corner, height), sum, texel.r);
    vec2 dx = dFdx(corner), dy = dFdy(corner);
    float shade = pow(max(0.0001, dot(dx, dx) - dot(dy, dy)), 0.4);
    SV_Target0 = vec4(sum * shade, texel.a);
    SV_Target0.rgb *= texture(_Cube, vec3(corner, 1.0)).rgb * _Tint.rgb;
    if (all(lessThan(abs(corner), vec2(0.5)))) SV_Target0.rgb = mix(SV_Target0.rgb, texel.rgb, 0.25);
}
#endif
'''


# The depth test of the soft fog, with the engine's own check of its constants.
CONTACT = '''#ifdef FRAGMENT
#version 300 es
precision highp float;
uniform highp sampler2D _CameraDepthTexture;
uniform highp vec4 _SifacFogCamera;
uniform highp vec4 _ZBufferParams;
flat in highp float fogViewZ;
layout(location = 0) out highp vec4 SV_Target0;
highp float contact() {
    highp vec4 c = _SifacFogCamera;
    highp vec2 inv = vec2(1./c.w - 1./c.z,1./c.z);
    if (!all(lessThanEqual(abs(_ZBufferParams.zw-inv),0.0002*abs(inv)))) return -1.;
    highp float d=texelFetch(_CameraDepthTexture,ivec2(gl_FragCoord.xy)/2*2+1,0).r;
    highp float denom = dot(inv,vec2(d,1.));
    return clamp(fogViewZ + 1./denom,0.,1.);
}
void main() { SV_Target0 = vec4(contact()); }
#endif
'''
# One scene as each API sees it: depth from 0 to 1 for GLES, from 1 to 0 for Metal.
SCENE = r'''
static float scene_near() { return 0.1f + (shim.trial % 5) * 0.1f; }
static float scene_far() { return 60.f + (shim.trial % 7) * 20.f; }
static float scene_eye() { return 1.f + (shim.trial % 97) * 0.21f; }
bool scene_depth(int, float, float, float *out) {
    float n = 1 / scene_near(), f = 1 / scene_far(), e = 1 / scene_eye();
    out[0] = shim.second ? (e - n) / (f - n) : (e - f) / (n - f);
    return true;
}
bool shim_special(const char *name, int, int part, uint32_t h, float *v) {
    float n = scene_near(), f = scene_far();
    shim_texel = scene_depth;
    if (!strcmp(name, "_SifacFogCamera")) *v = part == 0 ? 1280 : part == 1 ? 720 : part == 2 ? n : f;
    else if (!strcmp(name, "_ZBufferParams"))
        *v = part < 2 ? 0 : shim.second ? (part == 2 ? 1 / f - 1 / n : 1 / n) : (part == 2 ? 1 / n - 1 / f : 1 / f);
    else if (!strcmp(name, "fogViewZ")) *v = -scene_eye() + unit(shim_hash(h)) * 1.2f - .1f;
    else if (!strcmp(name, "gl_FragCoord")) *v = unit(shim_hash(h)) * 700;
    else return false;
    return true;
}
'''


def shader_tree(source, name='Test/Plain', keywords=((), ('LAMP_ON',))):
    """A GLES3 Shader typetree around program text, as Unity 2018.4 stores it."""
    import lz4.block
    words = sorted({k for row in keywords for k in row})
    programs, stages = [], {stage: {'m_SubPrograms': []} for stage in metal.STAGES}
    for stage, code in (('progVertex', source.encode()), ('progFragment', b'')):
        for row in keywords:
            stages[stage]['m_SubPrograms'].append({
                'm_BlobIndex': len(programs), 'm_Channels': {'m_Channels': [], 'm_SourceMap': 25 if code else 0},
                'm_KeywordIndices': [words.index(k) for k in row], 'm_ShaderHardwareTier': 3, 'm_GpuProgramType': 4,
                'm_VectorParams': [], 'm_MatrixParams': [], 'm_TextureParams': [], 'm_BufferParams': [],
                'm_ConstantBuffers': [], 'm_ConstantBufferBindings': [], 'm_UAVParams': [], 'm_Samplers': [],
                'm_ShaderRequirements': 1})
            programs.append(metal.Program(4, code, row, (), 25 if code else 0, [('', 0, [])]))
    raw = metal.pack_blob(programs)
    packed = lz4.block.compress(raw, store_size=False)
    return {'m_Name': '', 'platforms': [metal.GLES3], 'offsets': [0], 'compressedLengths': [len(packed)],
            'decompressedLengths': [len(raw)], 'compressedBlob': packed, 'm_ShaderIsBaked': True,
            'm_ParsedForm': {'m_Name': name, 'm_SubShaders': [{'m_LOD': 100, 'm_Passes': [
                {'m_NameIndices': [(w, i) for i, w in enumerate(words)], 'm_State': {'culling': 2.0}, **stages}]}]}}


class Container(unittest.TestCase):
    def test_program_round_trip(self):
        program = metal.Program(
            FRAGMENT, metal.METAL_HEADER + b'text\n}\n', ['A', 'LONGER_WORD'], [(0, 13), (4, 14)], 17,
            [('', 0, []), ('FGlobals', 80, [('_Tint', 3, 1, 4, 0, 0, 0), ('unity_MatrixVP', 0, 4, 4, 1, 0, 16)])],
            [('_MainTex', 0, 0, 0, 4), ('FGlobals', 1, 0, 0)])
        raw = metal.pack_blob([program, program], [1, 0])
        programs, order = metal.parse_blob(raw)
        self.assertEqual(order, [1, 0])
        self.assertEqual(metal.pack_blob(programs, order), raw)
        self.assertEqual(programs[0].binds, program.binds)
        self.assertEqual(metal.metal_source(programs[1].code), 'text\n}\n')

    def test_damaged_blob_is_refused(self):
        raw = metal.pack_blob([metal.Program(4, b'x')])
        for broken in (raw + b'\0' * 4, raw[:-4], raw[:12] + b'\1' + raw[13:]):
            with self.assertRaises((metal.ShaderError, Exception)):
                metal.parse_blob(broken)


class Text(unittest.TestCase):
    def test_vertex_program(self):
        stage = metal.translate(PLAIN, VERTEX)
        self.assertEqual(stage.channels, [(0, 13), (4, 14), (3, 15)])
        self.assertEqual(stage.groups, [('VGlobals', 144, [
            ('_MainTex_ST', 0, 1, 4, 0, 0, 128), ('unity_ObjectToWorld', 0, 4, 4, 1, 0, 0),
            ('unity_MatrixVP', 0, 4, 4, 1, 0, 64)])])
        self.assertEqual(stage.binds, [('VGlobals', 1, 0, 0)])
        self.assertIn('struct Mtl_VertexIn\n{\n    float4 POSITION0 [[ attribute(0) ]] ;\n'
                      '    float2 TEXCOORD0 [[ attribute(1) ]] ;\n    half4 COLOR0 [[ attribute(2) ]] ;\n};\n', stage.text)
        self.assertIn('struct Mtl_VertexOut\n{\n    float4 mtl_Position [[ position ]];\n'
                      '    float2 TEXCOORD0 [[ user(TEXCOORD0) ]];\n    half4 COLOR0 [[ user(COLOR0) ]];\n};\n', stage.text)
        self.assertIn('    u_xlat0 = fma(VGlobals.hlslcc_mtx4x4unity_ObjectToWorld[0], input.POSITION0.xxxx, u_xlat0);\n',
                      stage.text)
        self.assertTrue(stage.text.endswith('    output.COLOR0 = input.COLOR0;\n    return output;\n}\n'))

    def test_fragment_program(self):
        stage = metal.translate(PLAIN, FRAGMENT)
        # half4, then float3 on 16 bytes with its own size of 16, then half
        self.assertEqual(stage.groups, [('FGlobals', 34, [
            ('_TintColor', 3, 1, 4, 0, 0, 0), ('_Place', 0, 1, 3, 0, 0, 16), ('_Cutoff', 3, 1, 1, 0, 0, 32)])])
        self.assertEqual(stage.binds, [('_MainTex', 0, 0, 1, 4), ('unity_Lightmap', 0, 1, 0, 4), ('FGlobals', 1, 0, 0)])
        for line in ('    sampler samplerunity_Lightmap [[ sampler (0) ]],', '    sampler sampler_MainTex [[ sampler (1) ]],',
                     '    texture2d<half, access::sample > _MainTex [[ texture(0) ]] ,',
                     '    half4 SV_Target0 [[ color(xlt_remap_o[0]) ]];',
                     '    u_xlat16_0 = _MainTex.sample(sampler_MainTex, input.TEXCOORD0.xy, bias(FGlobals._Place.x));',
                     '    u_xlat16_2 = fma(u_xlat16_0.w, FGlobals._TintColor.w, (-FGlobals._Cutoff));',
                     '    u_xlatb1 = u_xlat16_2<half(0.0);',
                     '        discard_fragment();',
                     '    u_xlat16_0 = half4(fma(float4(u_xlat16_0), float4(input.COLOR0), float4(FGlobals._Place.y)));'):
            self.assertIn(line + '\n', stage.text)

    def test_constant_layout(self):
        rows, size = metal.layout([
            ('a', ('f', 1), 'm'), ('b', ('f', 3), 'm'), ('c', ('f', 1), 'h'), ('d', ('a', (('f', 4), 144)), 'h'),
            ('hlslcc_mtx4x4_World', ('a', (('f', 4), 4)), 'h'), ('e', ('i', 1), None)])
        self.assertEqual({r[0]: r[-1] for r in rows}, {'a': 0, 'b': 8, 'c': 16, 'd': 32, '_World': 2336, 'e': 2400})
        self.assertEqual(size, 2404)
        self.assertEqual(next(r for r in rows if r[0] == 'd'), ('d', 0, 1, 4, 0, 144, 32))

    def test_functions_receive_what_they_use(self):
        text = metal.translate(WRITTEN, FRAGMENT).text
        self.assertIn('bool keep(float alpha, constant FGlobals_Type& FGlobals)\n', text)
        self.assertIn('void light(float3 at, thread float3& sum, thread float& red, constant FGlobals_Type& FGlobals)\n', text)
        # A component has no reference in MSL.
        self.assertIn('    float glslHold1 = texel.x;\n    light(float3(input.corner, input.height), sum, glslHold1, FGlobals);\n'
                      '    texel.x = glslHold1;\n', text)
        text = metal.translate(WRITTEN, VERTEX).text
        self.assertIn('thread half4& seen)', text)
        self.assertIn('float height [[ user(height) ]] [[ flat ]];', text.replace('height_1', 'height'))
        self.assertNotIn('float thread =', text)

    def test_clip_space(self):
        def program(line, extra=''):
            return ('#ifdef VERTEX\n#version 300 es\nin highp vec4 in_POSITION0;\nuniform highp vec4 hlslcc_mtx4x4unity_MatrixVP[4];\n'
                    'vec4 u_xlat0;\nvec4 u_xlat1;\nvoid main()\n{\n' + extra + line + '\n}\n#endif\n')
        text = metal.translate(program('gl_Position.z = u_xlat0.x * 0.000699999975 + u_xlat1.z;'), VERTEX).text
        self.assertIn('output.mtl_Position.z = fma((-u_xlat0.x), 0.000699999975, u_xlat1.z);', text)
        text = metal.translate(program('gl_Position = vec4(floorXZ/1.200000000e+01, 0.0, 1.0);',
                                       'vec2 floorXZ = in_POSITION0.xz;\n'), VERTEX).text
        self.assertIn('floorXZ / float2(1.200000000e+01, -1.200000000e+01)', text)
        with self.assertRaisesRegex(metal.ShaderError, 'without a camera matrix'):
            metal.translate(program('gl_Position = vec4(in_POSITION0.xy, 0.0, 1.0);'), VERTEX)

    def test_unknown_input_is_refused(self):
        for line in ('gl_Position = vec4(noise(1.0));', 'gl_Position = missing;', 'gl_Position = vec3(1.0);',
                     'gl_Position.q9 = 1.0;'):
            with self.assertRaises(metal.ShaderError):
                metal.translate('#version 300 es\nvoid main() { %s }' % line, VERTEX)


class Tree(unittest.TestCase):
    def test_convert(self):
        tree = shader_tree(PLAIN)
        before = copy.deepcopy(tree)
        new = metal.convert(tree)
        self.assertEqual(tree, before)
        self.assertEqual(new['platforms'], [metal.METAL])
        item = new['m_ParsedForm']['m_SubShaders'][0]['m_Passes'][0]
        self.assertEqual(item['m_State'], {'culling': 2.0})
        names = {index: name for name, index in item['m_NameIndices']}
        self.assertEqual(sorted(names), list(range(len(names))))
        programs, _ = metal.parse_blob(metal.platform_blob(new, metal.METAL))
        self.assertEqual(len(programs), 4)
        sub = item['progFragment']['m_SubPrograms'][1]
        self.assertEqual([names[k] for k in sub['m_KeywordIndices']], ['LAMP_ON'])
        self.assertEqual(programs[sub['m_BlobIndex']].keywords, ['LAMP_ON'])
        self.assertEqual(sub['m_GpuProgramType'], FRAGMENT)
        self.assertEqual([(names[t['m_NameIndex']], t['m_Index'], t['m_SamplerIndex'], t['m_Dim'])
                          for t in sub['m_TextureParams']], [('_MainTex', 0, 1, 2), ('unity_Lightmap', 1, 0, 2)])
        block, = sub['m_ConstantBuffers']
        self.assertEqual((names[block['m_NameIndex']], block['m_Size']), ('FGlobals', 34))
        self.assertEqual(metal.convert(tree), new)
        with self.assertRaisesRegex(metal.ShaderError, 'Not a GLES3 shader'):
            metal.convert(new)

    @staticmethod
    def masks(tree):
        """(mask of the program, mask of the typetree, what the channel table has) of every variant."""
        programs, _ = metal.parse_blob(metal.platform_blob(tree, metal.METAL))
        item = tree['m_ParsedForm']['m_SubShaders'][0]['m_Passes'][0]
        for stage in metal.STAGES[:2]:
            for sub in item[stage]['m_SubPrograms']:
                program = programs[sub['m_BlobIndex']]
                yield (program.source_map, sub['m_Channels']['m_SourceMap'],
                       sum(1 << channel['source'] for channel in sub['m_Channels']['m_Channels']))

    def with_unused_color(self):
        """As the screen shaders of the stages: the mask is of a program that also read the vertex colour."""
        import lz4.block
        tree = shader_tree(PLAIN)
        programs, order = metal.parse_blob(metal.platform_blob(tree, metal.GLES3))
        for sub in tree['m_ParsedForm']['m_SubShaders'][0]['m_Passes'][0]['progVertex']['m_SubPrograms']:
            programs[sub['m_BlobIndex']].source_map |= 1 << 5
            sub['m_Channels']['m_SourceMap'] |= 1 << 5
        raw = metal.pack_blob(programs, order)
        packed = lz4.block.compress(raw, store_size=False)
        return dict(tree, compressedBlob=packed, compressedLengths=[len(packed)], decompressedLengths=[len(raw)])

    def test_the_mask_names_only_values_with_a_place(self):
        # Unity hands Metal attribute -1 for the others, and Metal ends the game.
        self.assertTrue(all(len(set(row)) == 1 for row in self.masks(metal.convert(shader_tree(PLAIN)))))
        new = metal.convert(self.with_unused_color())
        self.assertTrue(all(len(set(row)) == 1 for row in self.masks(new)))
        self.assertEqual(new, metal.convert(shader_tree(PLAIN)))

    def test_a_shader_converted_with_the_old_mask_is_repaired(self):
        tree = self.with_unused_color()
        with mock.patch.object(metal, 'channel_mask', lambda channels: 25 | 1 << 5 if channels else 0):
            old = metal.convert(tree)
        self.assertFalse(all(len(set(row)) == 1 for row in self.masks(old)))
        before = copy.deepcopy(old)
        self.assertEqual(metal.repair(old), metal.convert(tree))
        self.assertEqual(old, before)
        for sound in (metal.convert(tree), tree):
            self.assertIsNone(metal.repair(sound))


@unittest.skipIf(TOOLS, 'needs ' + ', '.join(TOOLS))
class Values(unittest.TestCase):
    """The converted text compiles as C++ and computes what the GLSL original does."""

    def run_pairs(self, pairs, trials=256, **more):
        with tempfile.TemporaryDirectory() as folder:
            done = metal_compare.compare(
                [(name, glsl, stage, own or metal.translate(glsl, stage).text,
                  metal_compare.reference(glsl, stage, folder, 'r%d' % i))
                 for i, (name, glsl, stage, own) in enumerate(pairs)], folder, trials=trials, tolerance=TOLERANCE, **more)
        failed = {name: row['error'][:1500] for name, row in done.items() if 'error' in row}
        self.assertFalse(failed)
        self.assertEqual(len(done), len(pairs))
        return done

    def test_same_values(self):
        for half in (False, True):
            with self.subTest(half=half):
                done = self.run_pairs([(n + s, g, st, None) for n, g in (('plain', PLAIN), ('written', WRITTEN))
                                       for s, st in ((' vertex', VERTEX), (' fragment', FRAGMENT))], half=half)
                for name, row in done.items():
                    self.assertGreater(row['changed'], 200, name)
                    # A real half rounds. The strict build shows that the types fit.
                    if not half:
                        self.assertEqual(row['wrong'], 0, (name, row))

    def test_a_wrong_program_is_noticed(self):
        text = metal.translate(WRITTEN, FRAGMENT).text
        for old, new in (('dfdy', 'dfdx'), ('0.25', '0.26'), ('far>=', 'far<='), ('.xyz *= ', '.xyz += ')):
            self.assertIn(old, text)
            row, = self.run_pairs([('changed', WRITTEN, FRAGMENT, text.replace(old, new, 1))]).values()
            self.assertGreater(row['wrong'], 0, old)

    def test_depth_direction(self):
        with tempfile.TemporaryDirectory() as folder:
            row, = metal_compare.compare(
                [('contact', CONTACT, FRAGMENT, metal.translate(CONTACT, FRAGMENT).text,
                  metal_compare.reference(CONTACT, FRAGMENT, folder, 'r', adapt=False))],
                folder, tolerance=1e-3, special=SCENE).values()
        self.assertNotIn('error', row)
        self.assertGreater(row['changed'], 200)
        self.assertEqual(row['wrong'], 0, row)

    @unittest.skipUnless(BANK, 'set SIFAC_METAL_BANK to the plain SF59 bundle')
    def test_every_sf59_program(self):
        programs = metal_compare.programs_of([BANK])
        self.assertGreater(len(programs), 0)
        done = self.run_pairs([row + (None,) for row in programs])
        self.assertEqual({n: r for n, r in done.items() if r['wrong']}, {})


@unittest.skipUnless(BANK, 'set SIFAC_METAL_BANK to the plain SF59 bundle')
class Bank(unittest.TestCase):
    def test_bundle(self):
        import UnityPy
        source = Path(BANK).read_bytes()
        new = metal.convert_bundle(source)
        self.assertEqual(new, metal.convert_bundle(source))
        old, ios = UnityPy.load(source), UnityPy.load(new)
        self.assertEqual({int(f.target_platform) for f in ios.file.files.values() if hasattr(f, 'target_platform')}, {9})
        pairs = list(zip(old.objects, ios.objects))
        self.assertEqual([(a.path_id, a.type) for a, _ in pairs], [(b.path_id, b.type) for _, b in pairs])
        for a, b in pairs:
            if a.type.name != 'Shader':
                self.assertEqual(a.get_raw_data(), b.get_raw_data())
                continue
            self.assertEqual(b.read_typetree()['platforms'], [metal.METAL])
            self.assertEqual(b.get_raw_data(), metal.metal_shader(a.get_raw_data(), a.serialized_type.node))


@unittest.skipUnless(STOCK, 'set SIFAC_METAL_STOCK to a folder of stock shader pairs')
class Stock(unittest.TestCase):
    def test_blobs_and_tables(self):
        report = metal_compare.stock_report(STOCK)
        self.assertGreater(report['shaders'], 0)
        for key in ('blob_round_trip', 'names_equal'):
            self.assertEqual(report[key], report['shaders'], key)
        self.assertEqual(report['tables_equal'], report['programs'])
        # Most texts are the stock ones up to notation. The rest has to compute the same.
        self.assertLess(report['text']['other'], report['text']['different'] / 20)
        if TOOLS:
            self.skipTest('values: needs ' + ', '.join(TOOLS))
        with tempfile.TemporaryDirectory() as folder:
            done = metal_compare.compare(report['other'], folder, tolerance=TOLERANCE)
        self.assertEqual(len(done), len(report['other']))
        self.assertEqual({n: r for n, r in done.items() if 'error' in r or r['wrong']}, {})


if __name__ == '__main__':
    unittest.main()
