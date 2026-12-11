"""Apply the decoded SIFAC renderer state of each source material (adapter A6 v2, default off).

Every MAD material row carries the renderer's fixed-function state (``decode_mad_render_state``, R18 D1
DECISIONS section 1.3): the blend preset (MAD w7 byte 1, only when w2 & 2; otherwise preset 1 = blending
off), the depth test and write flags, the alpha test (w3 & 8 && w4 & 8) with its compare code and reference,
and the lighting flag. This adapter realizes that state, generically and exactly, where the build can express
it, and leaves every other binding as it was with a reason in the receipt:

- ``builtinUnlit`` / ``builtinUnlitCutout``: a source material with no MAD shader program (shader count 0)
  is drawn by the renderer's builtin unlit program (fsh 0x1 / 0x800001, and 0x101 with the alpha test).
  Its colour equation (section 1.2) is::

      rgb = (sat(T.rgb * C.rgb) + E.rgb) * E.a        a = sat(T.a * C.a)        C = vertex colour * Mod

  The stock transparent template (AS/General/Transparent) computes ``T * _TintColor * vc`` without the clamp
  or E, so it cannot express this. The adapter therefore compiles a small generic program,
  ``Elichika/SIFACBuiltinUnlit`` (and ``...Cutout`` with the alpha test and alpha-to-mask), into a copy of that
  template through the stage_shader_emission GLSL path: one texture, the vertex colour, ``_TintColor`` (Mod,
  animated by codes 6/9), ``_EmissiveColor`` (E = BML vEmissionRgba, code 10 animates RGB), the
  ``_MainTex_ST`` UV transform (codes 4/5), the exact alpha test, and blend, depth and cull as material
  properties. Lit or fogged program-less rows are not emulated (unresolved).
- ``emissionCutout``: a programmed material with the alpha test keeps the generic SIFAC material emulation
  (``Elichika/StageEmission``) on a copy, ``Elichika/StageEmissionCutout``, whose ``_ALPHATEST_ON`` variants
  clip with the exact source rule instead of ``_Cutoff`` and whose forward pass sets alpha-to-mask.
- ``emission``: every other programmed material keeps its binding. Notes record what the receipt cannot
  realize: the unlit flag on an ll3model program (its variants read vAmbientColor only: the port withholds the point
  lights but keeps the directional terms, ``_UNLIT_NOTE``), and a blend preset
  on a programmed material (section 1.5f: ``realized (equivalent)`` only when the alpha that reaches the blend
  is provably 1).

The alpha test keeps a fragment when ``floor(sat(a) * 255.5) CMP ref`` with the compare codes
0 never, 1 always, 2 ==, 3 !=, 4 <, 5 <=, 6 >, 7 >= (DECISIONS 1.3/1.5d). Cutout materials write depth and
draw in queue 2000 (not AlphaTest 2450). Render queues follow DECISIONS section 5: list 1 is
``2000 + (w7 byte 0 - 128)`` when w2 & 0x20, else 2000; list 2 is 3000. Culling is the generic default
(Back, the stage shader's), C16: no MAD bit selects it.

``node_alpha`` (default empty = the previous behaviour; adapter A11, gap C14): the materials whose renderers carry
a SIFAC near-camera node alpha curve. The builtin unlit program then declares a float ``_NodeAlpha`` (default 1)
and multiplies it into the fragment alpha, ``a = sat(T.a * C.a * _NodeAlpha)`` (R18 D1c c14: Mod = pass x node x
material, the node byte +0x47 enters Mod.a), and every material bound to it saves ``_NodeAlpha = 1``; the cue-fade
``_TintColor`` stays as it is. Only a blended, non-depth-writing, non-alpha-tested builtin unlit material can take
it, with a blend that leaves the target unchanged at alpha 0 (where the source skips the draw).

``cull_rule`` (default ``"generic"`` = the previous behaviour: every material keeps the generic Back culling, C16;
adapter A12a): ``"mesh_5e"`` takes the source per-draw cull (R18 D1c uv C16; ``webtools.core.sifac_stage_cull``):
a draw is culled Back when its BML MESH payload byte +0x5e is 0 and drawn without culling otherwise, and every draw
of one material must agree. The plan then records each material's ``cull`` and ``cullSource``. A builtin unlit
material that the source does not cull saves ``_Cull = 0`` (Off); a StageEmission material that the source does not
cull is bound to ``Elichika/StageEmissionTwoSided``, a copy of the local StageEmission with the same programs and
ParsedForm whose passes cull nothing (``emission_two_sided_tree``). Any other material the source does not cull
(a programmed cutout, a material off the stage emission shader, an unresolved row) is refused.

For an alpha-tested program-less material the plan also records ``alphaTestCoverage``: whether the source test
can keep any fragment at all (``program_less_alpha_coverage``). The builtin program tests ``a = sat(T.a * C.a)``
with every factor of C.a at most 1, so when no level up to that of the texture's largest alpha passes, the source
draws nothing (fsh 0x101 kills every fragment; R18 D1b). The material keeps its exact source clip and the receipt
notes that it is discarded as in source; nothing is dropped, lowered or re-blended.
"""

from hashlib import sha256
from io import BytesIO
import math
import operator
import re
import struct

from PIL import Image
import UnityPy
from UnityPy.enums import ShaderGpuProgramType
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_scene_fixture import require, scene_identity
from stage_shader_emission import _DWORD, _ENTRY, _MAX_BLOB_BYTES, _append, _current_tree, _replace_program_code


SCHEMA = "sifac-source-render-state/2"
BUILTIN = "Elichika/SIFACBuiltinUnlit"
BUILTIN_CUTOUT = "Elichika/SIFACBuiltinUnlitCutout"
EMISSION = "Elichika/StageEmission"
EMISSION_CUTOUT = "Elichika/StageEmissionCutout"
EMISSION_TWO_SIDED = "Elichika/StageEmissionTwoSided"
TEMPLATE = "AS/General/Transparent"
BOUND = {"builtinUnlit": BUILTIN, "builtinUnlitCutout": BUILTIN_CUTOUT, "emissionCutout": EMISSION_CUTOUT}
BASE_QUEUE, TRANSPARENT_QUEUE, DEFAULT_PRIORITY = 2000, 3000, 128
LEQUAL, ALWAYS, CULL_BACK = 4., 8., 2.
CULL_OFF = 0.
CULL_RULES = ("generic", "mesh_5e")
VERTEX_COLOR_KEYWORD = "_VERTEX_COLOR_ON"
ALPHA_TEST_KEYWORD = "_ALPHATEST_ON"
# GCN blend factor and combine names (ModTools MAD_BLEND_FACTOR / MAD_BLEND_COMBINE) -> Unity BlendMode / BlendOp.
UNITY_BLEND_MODE = {"zero": 0, "one": 1, "dstColor": 2, "srcColor": 3, "oneMinusDstColor": 4, "srcAlpha": 5,
                    "oneMinusSrcColor": 6, "dstAlpha": 7, "oneMinusDstAlpha": 8, "oneMinusSrcAlpha": 10}
UNITY_BLEND_OP = {"add": 0, "subtract": 1, "reverseSubtract": 2, "min": 3, "max": 4}
STATE_PROPERTIES = ("_SrcBlend", "_DstBlend", "_SrcBlendAlpha", "_DstBlendAlpha", "_BlendOp", "_BlendOpAlpha",
                    "_ZTest", "_ZWrite", "_Cull")
ALPHA_TEST_PROPERTIES = ("_AlphaTestCompare", "_AlphaTestReference")
NODE_ALPHA = "_NodeAlpha"
NODE_ALPHA_RULE = ("SIFAC node alpha (R18 D1c c14, eboot 0x46c7eb): Mod = pass x node(+0x44) x material(+0x58); the "
                   "near-camera fade steps the node byte +0x47, so the builtin unlit alpha is sat(T.a * C.a * "
                   "_NodeAlpha) with C = vertex colour * _TintColor; _NodeAlpha = node alpha / 255, 1 when unfaded")
CULL_NOTE = "generic default (Back, the stage shader's culling); no MAD render bit selects culling (C16)"
CULL_MESH_NOTE = ("source per-draw cull (R18 D1c uv C16, eboot 0x4700f0 / 0x47b380): BML MESH payload byte +0x5e == 0 "
                  "-> Back, otherwise no culling, one value per material; builtin unlit materials take _Cull, "
                  "StageEmission materials drawn without culling use " + EMISSION_TWO_SIDED)
RULE = ("MAD render state (R18 D1 DECISIONS 1.3/1.5): preset = w7 byte 1 only when w2 & 2 (else 1 = off); "
        "program-less rows -> builtin unlit program rgb = (sat(T*C) + E.rgb) * E.a, a = sat(T.a*C.a); "
        "alpha test (w3 & 8 && w4 & 8) keeps floor(sat(a)*255.5) CMP ref, ZWrite On, alpha-to-mask; "
        "queue list 1 = 2000 + (w7 byte 0 - 128) when w2 & 0x20 else 2000, list 2 = 3000; cull = generic default")
# The unlit fact is ModTools 6697dcb (sifac_stage_lighting.POINT_LIGHT_RULE, unlit route; checked against sh_custom.pac
# d96d2034 by ModTools test_sifac_shader_table), not an r21 verdict.
_UNLIT_NOTE = ("unlit render flag (F & 2 = 0) on an ll3model program: it clears variant key bit 4 (key builder "
               "0x4eef60), and every ll3model variant with bit 4 clear reads vAmbientColor and no directional, point "
               "or prepass light (sh_custom.pac d96d2034, ModTools POINT_LIGHT_RULE unlit route). The port withholds "
               "the point lights (stage_shader_emission.POINT_LIGHT_RULE) but keeps the StageEmission mapping with "
               "its directional diffuse and specular terms: how the unlit variant applies vAmbientColor is not "
               "traced (ledgered, approximate)")
_VERTEX_ALPHA_CAVEAT = "vertex alpha = 1 is not verified (DECISIONS 1.5f)"
# The alpha test compare codes (DECISIONS 1.3): keep the fragment when ``compare(level, reference)``.
ALPHA_TEST_COMPARE = {0: lambda level, reference: False, 1: lambda level, reference: True, 2: operator.eq,
                      3: operator.ne, 4: operator.lt, 5: operator.le, 6: operator.gt, 7: operator.ge}
_ALPHA_TEST_SYMBOL = {0: "never", 1: "always", 2: "==", 3: "!=", 4: "<", 5: "<=", 6: ">", 7: ">="}

_FRAGMENT = b"#ifdef FRAGMENT"
_VERSION = re.compile(rb"\A\n(#version 3[01]0 es)\n")
_INPUT = re.compile(rb"^((?:layout\(location = \d+\) )?in (?:highp|mediump) (?:vec2|vec4) (vs_TEXCOORD0|vs_COLOR0);)$",
                    re.MULTILINE)
_CUTOFF_DECLARATION = b"uniform \tfloat _Cutoff;\n"
_CUTOFF_USE = re.compile(rb"\n    (\w+(?:\.[xyzw])?) = ([^\n;]+) \+ \(-_Cutoff\);\n")
_TINT_DECLARATION = b"uniform \tmediump vec4 _TintColor;\n"
ALPHA_TEST_SOURCE = b"""uniform \tfloat _AlphaTestCompare;
uniform \tfloat _AlphaTestReference;
bool sifacAlphaTest(highp float alpha)
{
    highp float level = floor(clamp(alpha, 0.0, 1.0) * 255.5);
    highp float reference = _AlphaTestReference;
    int compare = int(_AlphaTestCompare + 0.5);
    return compare == 1 || (compare == 2 && level == reference) || (compare == 3 && level != reference)
        || (compare == 4 && level < reference) || (compare == 5 && level <= reference)
        || (compare == 6 && level > reference) || (compare == 7 && level >= reference);
}
"""


def _queue(decoded):
    if decoded["list"] == 1:
        return BASE_QUEUE + decoded["priority"] - DEFAULT_PRIORITY
    return TRANSPARENT_QUEUE if decoded["list"] == 2 else None


def source_queue(state):
    """Return the DECISIONS section 5 render queue of a MAD row (None for the undecoded list 3)."""
    from webtools.core.sifac_stage_emission import decode_mad_render_state

    return _queue(decode_mad_render_state(state))


def unity_blend_state(blend):
    """Return the Unity blend properties of a decoded preset row (disabled = One/Zero, the equivalent of Off)."""
    if not blend["enabled"]:
        return {"_SrcBlend": 1., "_DstBlend": 0., "_SrcBlendAlpha": 1., "_DstBlendAlpha": 0., "_BlendOp": 0.,
                "_BlendOpAlpha": 0.}
    (op, src, dst), (op_alpha, src_alpha, dst_alpha) = blend["colour"], blend["alpha"]
    return {"_SrcBlend": float(UNITY_BLEND_MODE[src]), "_DstBlend": float(UNITY_BLEND_MODE[dst]),
            "_SrcBlendAlpha": float(UNITY_BLEND_MODE[src_alpha]), "_DstBlendAlpha": float(UNITY_BLEND_MODE[dst_alpha]),
            "_BlendOp": float(UNITY_BLEND_OP[op]), "_BlendOpAlpha": float(UNITY_BLEND_OP[op_alpha])}


def emission_material_names(emission_sources):
    """The materials replace_sifac_stage binds to the local StageEmission (exactly one ll3model emission uniform)."""
    names = set()
    for name, source in emission_sources.items():
        uniforms = source.get("gEmissionByShader", ())
        if len(uniforms) == 1 and uniforms[0]["shader"].startswith("ll3model-"):
            names.add(name)
    return names


def _alpha_facts(stage, curves, name):
    rows = [row for row in stage["hierarchy"]["materials"] if row["name"] == name]
    require(len(rows) == 1, "A blended source material has no unique stage material row.")
    texture = rows[0].get("texture")
    minimum = None
    if texture is not None:
        with Image.open(BytesIO(stage["textures"][texture]), formats=["PNG"]) as image:
            minimum = image.getchannel("A").getextrema()[0] if "A" in image.getbands() else 255
    modifier = stage["sourceMaterialEmission"].get(name, {}).get("vModifierRgba", (1., 1., 1., 1.))[3]
    animated = any(curve["material"] == name and curve["property"] == "_TintColor.a" for curve in curves)
    return {"textureAlphaMin": minimum, "modifierAlpha": modifier, "animatedAlpha": animated}


def _float32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def alpha_test_level(alpha_byte):
    """The tested level ``floor(sat(a) * 255.5)`` of a = alpha_byte / 255, in float32 as the programs compute it."""
    return math.floor(_float32(_float32(alpha_byte / 255) * 255.5))


def program_less_alpha_coverage(stage, name, alpha_test):
    """Return whether the source alpha test of a program-less material can keep any fragment.

    None (no claim) when the material has no texture or the compare code is outside 0-7.

    The builtin program (fsh 0x101, R18 D1b) tests ``a = sat(T.a * C.a)``. Every factor of C.a is at most 1: the
    vertex colour is UNORM, Mod is a product of bytes / 255 (pass, node, material) and vDiffuseColor comes from an
    i / 255 table. So ``a <= T.a``, the tested level never exceeds that of the texture's largest alpha, and every
    level from 0 up to that bound is reached by some C.a. The source therefore keeps no fragment, for any colour or
    animation, exactly when none of those levels passes the compare code and reference.
    """
    rows = [row for row in stage["hierarchy"]["materials"] if row["name"] == name]
    require(len(rows) == 1, "An alpha-tested source material has no unique stage material row.")
    texture = rows[0].get("texture")
    if texture is None or alpha_test["compare"] not in ALPHA_TEST_COMPARE:
        return None
    with Image.open(BytesIO(stage["textures"][texture]), formats=["PNG"]) as image:
        maximum = image.getchannel("A").getextrema()[1] if "A" in image.getbands() else 255
    bound = alpha_test_level(maximum)
    compare, reference = ALPHA_TEST_COMPARE[alpha_test["compare"]], alpha_test["reference"]
    return {"textureAlphaMax": maximum, "levelBound": bound,
            "discardsEveryFragment": not any(compare(level, reference) for level in range(bound + 1))}


def _discarded_note(coverage, alpha_test):
    return (f"discarded as in source: the source alpha test keeps floor(sat(T.a*C.a)*255.5) "
            f"{_ALPHA_TEST_SYMBOL[alpha_test['compare']]} {alpha_test['reference']} with C.a <= 1, so the tested level is "
            f"at most {coverage['levelBound']} (texture alpha max {coverage['textureAlphaMax']}/255) and no fragment "
            "passes for any colour; the source draws nothing (fsh 0x101 kills every fragment) and the realized "
            "material, which keeps the exact source clip (DECISIONS 1.5d), draws 0 px (R18 D1b)")


def _plan_cull(rows, emission, draw_cull):
    """Give every drawn material its source cull (``cull_rule="mesh_5e"``); refuse what the bind cannot realize."""
    sources = draw_cull["materials"]
    for name, row in rows.items():
        if row["realization"] == "absent":
            continue
        source = sources.get(name)
        require(source is not None and source.get("cull") in ("back", "none"),
                f"The stage material '{name}' has no source draw cull.")
        row["cull"] = source["cull"]
        row["cullSource"] = {"mesh5e": source["mesh5e"], "draws": source["draws"]}
        if source["cull"] == "none":
            realization = row["realization"]
            require(realization in ("builtinUnlit", "builtinUnlitCutout")
                    or (realization == "emission" and name in emission),
                    f"The source draws '{name}' without culling, which its realization {realization} cannot express.")


def plan_source_render_states(render_states, stage, curves=(), *, cull_rule="generic", draw_cull=None):
    """Return the realization plan of every decoded MAD row (pure; the editor and standalone stages share it).

    ``cull_rule`` / ``draw_cull`` (default ``"generic"`` / None = the previous behaviour): ``"mesh_5e"`` with the
    ``sifac_stage_cull.read_draw_cull`` result of the stage BML (module notes).
    """
    from webtools.core.sifac_stage_emission import decode_mad_render_state

    require(cull_rule in CULL_RULES and (draw_cull is None) == (cull_rule == "generic"),
            "Choose a supported cull rule; the source cull rule needs the decoded source draw cull.")

    names = {row["name"] for row in stage["hierarchy"]["materials"]}
    emission = emission_material_names(stage["sourceMaterialEmission"])
    rows = {}
    for name, state in sorted(render_states.items()):
        decoded = decode_mad_render_state(state)
        row = {key: decoded[key] for key in ("list", "programLess", "blendPreset", "blend", "depthTest",
                                             "depthWrite", "alphaTest", "alphaToMask", "lit", "fog", "priority")}
        row.update(w2=state["flags"], queue=_queue(decoded), notes=[], reasons=[])
        rows[name] = row
        if name not in names:
            row["realization"] = "absent"
            row["reasons"].append("no stage draw uses this source material")
            continue
        reasons, notes = row["reasons"], row["notes"]
        if decoded["undecodedFlags"]:
            reasons.append(f"MAD w2 bits {decoded['undecodedFlags']:#x} are not decoded")
        if decoded["blend"] is None:
            reasons.append(f"blend preset {decoded['blendPreset']} is outside the 14-row table")
        if row["queue"] is None:
            reasons.append(f"draw list {decoded['list']} is not decoded")
        clip = decoded["alphaTest"]["enabled"]
        if decoded["programLess"]:
            if decoded["lit"]:
                reasons.append("the lit builtin variant (F & 2) is not emulated")
            if decoded["fog"]:
                reasons.append("fog (F & 4) is not emulated by the builtin program")
            realization = "builtinUnlitCutout" if clip else "builtinUnlit"
            if clip:
                coverage = program_less_alpha_coverage(stage, name, decoded["alphaTest"])
                row["alphaTestCoverage"] = coverage
                if coverage is not None and coverage["discardsEveryFragment"]:
                    notes.append(_discarded_note(coverage, decoded["alphaTest"]))
        elif name not in emission:
            realization = "emission"
            if clip:
                reasons.append("an alpha-tested programmed material is not on the stage emission shader")
            notes.append("not on the stage emission shader; its binding is unchanged")
        else:
            realization = "emissionCutout" if clip else "emission"
            if not (decoded["depthTest"] and decoded["depthWrite"]):
                reasons.append("a depth state other than test + write is not applied to the stage emission shader")
            if not decoded["lit"]:
                notes.append(_UNLIT_NOTE)
            blend = decoded["blend"]
            if blend is not None and blend["enabled"]:
                facts = _alpha_facts(stage, curves, name)
                row["alphaFacts"] = facts
                if clip:
                    reasons.append("a blended alpha-tested programmed material is not emulated")
                elif (blend["colour"] == ["add", "srcAlpha", "oneMinusSrcAlpha"] and facts["textureAlphaMin"] == 255
                      and facts["modifierAlpha"] == 1 and not facts["animatedAlpha"]):
                    # a = T.a * Mod.a = 1 everywhere: SrcAlpha/InvSrcAlpha gives src, (1 - dst.a) + dst.a = 1.
                    notes.append("blend preset realized (equivalent): the blended alpha is 1, so the result equals "
                                 "the opaque binding; " + _VERTEX_ALPHA_CAVEAT)
                else:
                    reasons.append("a blend preset on a programmed material is not applied")
        row["realization"] = "unresolved" if reasons else realization
    if cull_rule == "mesh_5e":
        _plan_cull(rows, emission, draw_cull)
        return {"schema": SCHEMA, "rule": RULE.replace("cull = generic default", "cull = BML MESH +0x5e per draw"),
                "cull": CULL_MESH_NOTE, "cullRule": cull_rule, "materials": rows}
    return {"schema": SCHEMA, "rule": RULE, "cull": CULL_NOTE, "materials": rows}


def _fingerprint(env, excluded):
    objects = {(asset.name, obj.path_id): sha256(obj.get_raw_data()).digest()
               for asset in env.assets for obj in asset.objects.values() if (asset.name, obj.path_id) not in excluded}
    streams = {name: sha256(stream.bytes).digest() for name, stream in env.file.files.items()
               if not hasattr(stream, "objects")}
    return objects, streams


def _float_value(value):
    return {"val": float(value), "name": "<noninit>"}


def _named(name, default):
    return {"val": float(default), "name": name}


def _directory(raw):
    require(len(raw) >= _DWORD.size, "The shader program directory is truncated.")
    count, = _DWORD.unpack_from(raw)
    data_start = _DWORD.size + count * _ENTRY.size
    require(0 < count <= 4096 and data_start <= len(raw), "The shader has an invalid program directory.")
    return data_start, list(_ENTRY.iter_unpack(raw[_DWORD.size:data_start]))


def _rewrite_programs(raw, rewrite):
    """Apply ``rewrite(program bytes) -> bytes`` to every program; return the blob and the changed count."""
    data_start, entries = _directory(raw)
    output = bytearray(raw[:data_start])
    changed, cursor = 0, data_start
    for index, (offset, length) in sorted(enumerate(entries), key=lambda item: item[1][0]):
        require(offset >= cursor and length > 0 and offset + length <= len(raw) and not offset % 4 and not length % 4,
                "The shader has invalid program bounds.")
        output.extend(raw[cursor:offset])
        original = raw[offset:offset + length]
        program = rewrite(original)
        _ENTRY.pack_into(output, _DWORD.size + index * _ENTRY.size, len(output), len(program))
        output.extend(program)
        changed += program != original
        cursor = offset + length
    output.extend(raw[cursor:])
    require(changed and len(output) <= _MAX_BLOB_BYTES, "The shader has no compatible programs to rewrite.")
    return bytes(output), changed


def builtin_fragment(version, inputs, *, vertex_color, alpha_test, node_alpha=False):
    """Return the FRAGMENT section of the SIFAC builtin unlit program (DECISIONS 1.2, fsh 0x1/0x101/0x800001).

    Everything is highp (the source evaluates in float32); ``inputs`` are the template's varying declarations.
    ``node_alpha`` (default off) multiplies the fragment alpha by the float ``_NodeAlpha`` (``NODE_ALPHA_RULE``).
    """
    color = "vs_COLOR0 * _TintColor" if vertex_color else "_TintColor"
    lines = [b"", version, b"", b"precision highp float;", b"precision highp int;",
             b"uniform \thighp vec4 _TintColor;", b"uniform \thighp vec4 _EmissiveColor;"]
    if node_alpha:
        lines.append(b"uniform \thighp float " + NODE_ALPHA.encode("ascii") + b";")
    if alpha_test:
        lines.append(ALPHA_TEST_SOURCE.rstrip(b"\n"))
    lines += [b"uniform highp sampler2D _MainTex;", *(line.replace(b" mediump ", b" highp ") for line in inputs),
              b"layout(location = 0) out highp vec4 SV_Target0;",
              b"void main()", b"{",
              b"    highp vec4 sifacTexel = texture(_MainTex, vs_TEXCOORD0.xy);",
              b"    highp vec4 sifacColor = " + color.encode("ascii") + b";",
              b"    highp float sifacAlpha = clamp(sifacTexel.w * sifacColor.w"
              + (b" * " + NODE_ALPHA.encode("ascii") if node_alpha else b"") + b", 0.0, 1.0);"]
    if alpha_test:
        lines.append(b"    if (!sifacAlphaTest(sifacAlpha)) {discard;}")
    lines += [b"    SV_Target0.xyz = (clamp(sifacTexel.xyz * sifacColor.xyz, 0.0, 1.0) + _EmissiveColor.xyz)"
              b" * _EmissiveColor.w;",
              b"    SV_Target0.w = sifacAlpha;", b"    return;", b"}", b"", b"#endif", b""]
    return b"\n".join(lines)


def _builtin_program(raw, alpha_test, node_alpha=False):
    reader = EndianBinaryReader(raw, endian="<")
    variant = ShaderSubProgram(reader)
    code = variant.m_ProgramCode
    if not code:
        return raw
    vertex, found, fragment = code.partition(_FRAGMENT)
    vertex_color = VERTEX_COLOR_KEYWORD in variant.m_Keywords
    version = _VERSION.match(fragment)
    inputs = _INPUT.findall(fragment)
    require(variant.m_ProgramType in (ShaderGpuProgramType.kShaderGpuProgramGLES3,
                                      ShaderGpuProgramType.kShaderGpuProgramGLES31)
            and found and fragment.count(_FRAGMENT) == 0 and version is not None
            and sorted(name for _, name in inputs) == ([b"vs_COLOR0", b"vs_TEXCOORD0"] if vertex_color else [b"vs_TEXCOORD0"])
            and fragment.count(b"\nin ") + fragment.count(b") in ") == len(inputs)
            and vertex.count(b"out mediump vec4 vs_COLOR0;") == vertex.count(b"in mediump vec4 in_COLOR0;") == vertex_color
            and b"vs_TEXCOORD0.xy = in_TEXCOORD0.xy * _MainTex_ST.xy + _MainTex_ST.zw;" in vertex,
            "The transparent template has an incompatible GLES program.")
    # The vertex colour reaches the fragment at float32, as in the source (the template passes it at mediump).
    vertex = vertex.replace(b"in mediump vec4 in_COLOR0;", b"in highp vec4 in_COLOR0;").replace(
        b"out mediump vec4 vs_COLOR0;", b"out highp vec4 vs_COLOR0;")
    rewritten = vertex + found + builtin_fragment(version.group(1), [line for line, _ in inputs],
                                                  vertex_color=vertex_color, alpha_test=alpha_test,
                                                  **({"node_alpha": True} if node_alpha else {}))
    return _replace_program_code(raw, reader, variant, rewritten)


def _property(template, name, description, type_, default):
    prop = {**template, "m_Name": name, "m_Description": description, "m_Attributes": [], "m_Type": type_, "m_Flags": 0}
    values = default if isinstance(default, tuple) else (default, 0., 0., 0.)
    prop.update({f"m_DefValue[{axis}]": float(value) for axis, value in enumerate(values)})
    return prop


def builtin_shader_tree(template, *, alpha_test, node_alpha=False):
    """Return the local SIFAC builtin unlit Shader tree compiled into a copy of the AS/General/Transparent template.

    ``node_alpha`` (default off; not with ``alpha_test``) adds the float property ``_NodeAlpha`` (default 1) that
    multiplies the fragment alpha.
    """
    require(not (alpha_test and node_alpha), "The node alpha applies only to the blended builtin unlit program.")
    shader = template.read_typetree(check_read=True)
    parsed = shader["m_ParsedForm"]
    require(parsed["m_Name"] == TEMPLATE and shader["platforms"] == [9] and shader["offsets"] == [0]
            and shader["compressedLengths"] == [len(shader["compressedBlob"])]
            and len(shader["decompressedLengths"]) == 1 and 0 < shader["decompressedLengths"][0] <= _MAX_BLOB_BYTES
            and not shader["m_NonModifiableTextures"] and int(template.assets_file.target_platform) == 13
            and tuple(template.version[:2]) == (2018, 4),
            "Choose the compatible Unity 2018.4 Android transparent shader template.")
    passes = [item for group in parsed["m_SubShaders"] for item in group["m_Passes"]]
    require(len(parsed["m_SubShaders"]) == 1 and len(passes) == 1
            and passes[0]["m_State"]["rtBlend0"]["srcBlend"]["name"] == "_BlendSrc",
            "The transparent template has an incompatible render pass.")
    blob = CompressionHelper.decompress_lz4(bytes(shader["compressedBlob"]), shader["decompressedLengths"][0])
    updated, programs = _rewrite_programs(blob, (lambda raw: _builtin_program(raw, alpha_test, True)) if node_alpha
                                          else (lambda raw: _builtin_program(raw, alpha_test)))
    packed = CompressionHelper.compress_lz4(updated)
    name = BUILTIN_CUTOUT if alpha_test else BUILTIN
    shader.update(m_Name=name, m_Dependencies=[], compressedBlob=list(packed), compressedLengths=[len(packed)],
                  decompressedLengths=[len(updated)])
    parsed.update(m_Name=name, m_FallbackName="")

    state = passes[0]["m_State"]
    blend = state["rtBlend0"]
    for field, prop in zip(("srcBlend", "destBlend", "srcBlendAlpha", "destBlendAlpha", "blendOp", "blendOpAlpha"),
                           STATE_PROPERTIES):
        blend[field] = _named(prop, unity_blend_state({"enabled": False})[prop])
    state.update(zTest=_named("_ZTest", LEQUAL), zWrite=_named("_ZWrite", 1.), culling=_named("_Cull", CULL_BACK),
                 alphaToMask=_float_value(1. if alpha_test else 0.))
    tags = {"QUEUE": "Geometry", "RenderType": "TransparentCutout"} if alpha_test else {}
    for owner in (parsed["m_SubShaders"][0]["m_Tags"], state["m_Tags"]):
        owner["tags"] = [(key, tags.get(key, value)) for key, value in owner["tags"]]

    props = {prop["m_Name"]: prop for prop in parsed["m_PropInfo"]["m_Props"]}
    require({"_MainTex", "_TintColor", "_BlendSrc"} <= props.keys(), "The transparent template lacks its properties.")
    floats = [_property(props["_BlendSrc"], prop, prop.strip("_"), 2, default) for prop, default in zip(
        STATE_PROPERTIES, (*unity_blend_state({"enabled": False}).values(), LEQUAL, 1., CULL_BACK))]
    if alpha_test:
        floats += [_property(props["_BlendSrc"], "_AlphaTestCompare", "AlphaTestCompare", 2, 6.),
                   _property(props["_BlendSrc"], "_AlphaTestReference", "AlphaTestReference", 2, 127.)]
    if node_alpha:
        floats.append(_property(props["_BlendSrc"], NODE_ALPHA, "NodeAlpha", 2, 1.))
    emission = _property(props["_TintColor"], "_EmissiveColor", "Emission Color", 0, (0., 0., 0., 1.))
    stencil = [prop for key, prop in props.items() if key.startswith("_Stencil")]
    parsed["m_PropInfo"]["m_Props"] = [props["_MainTex"], props["_TintColor"], emission, *floats, *stencil]
    return shader, programs


def _cutout_program(raw):
    reader = EndianBinaryReader(raw, endian="<")
    variant = ShaderSubProgram(reader)
    code = variant.m_ProgramCode
    if b"_Cutoff" not in code:
        return raw
    vertex, found, fragment = code.partition(_FRAGMENT)
    uses = _CUTOFF_USE.findall(fragment)
    require(variant.m_ProgramType == ShaderGpuProgramType.kShaderGpuProgramGLES3 and found
            and ALPHA_TEST_KEYWORD in variant.m_Keywords and b"_Cutoff" not in vertex
            and fragment.count(_CUTOFF_DECLARATION) == 1 and len(uses) == 1 and fragment.count(b"_Cutoff") == 2,
            "The stage shader has an incompatible alpha-test variant.")
    (target, alpha), = uses
    declarations = (b"" if _TINT_DECLARATION in fragment else _TINT_DECLARATION) + ALPHA_TEST_SOURCE
    fragment = fragment.replace(_CUTOFF_DECLARATION, declarations).replace(
        b"\n    " + target + b" = " + alpha + b" + (-_Cutoff);\n",
        b"\n    " + target + b" = sifacAlphaTest((" + alpha + b") * _TintColor.w) ? 0.0 : -1.0;\n")
    return _replace_program_code(raw, reader, variant, vertex + found + fragment)


def emission_cutout_tree(source):
    """Return a copy of the local StageEmission whose alpha-test variants clip with the exact source rule."""
    tree = _current_tree(source)
    parsed = tree["m_ParsedForm"]
    require(parsed["m_Name"] == EMISSION and tree["platforms"] == [9] and tree["offsets"] == [0]
            and tree["compressedLengths"] == [len(tree["compressedBlob"])] and len(tree["decompressedLengths"]) == 1,
            "Choose the stage's local StageEmission shader.")
    blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
    updated, programs = _rewrite_programs(blob, _cutout_program)
    packed = CompressionHelper.compress_lz4(updated)
    tree.update(m_Name=EMISSION_CUTOUT, compressedBlob=list(packed), compressedLengths=[len(packed)],
                decompressedLengths=[len(updated)])
    parsed["m_Name"] = EMISSION_CUTOUT
    passes = [item for group in parsed["m_SubShaders"] for item in group["m_Passes"]]
    forward = [item["m_State"] for item in passes if item["m_State"]["rtBlend0"]["srcBlend"]["name"] == "_SrcBlend"]
    require(len(forward) == 1 and all(item["m_State"]["alphaToMask"] == _float_value(0.) for item in passes),
            "The stage shader needs one property-blended forward pass without alpha-to-mask.")
    forward[0]["alphaToMask"] = _float_value(1.)
    for group in parsed["m_SubShaders"]:
        for owner in (group["m_Tags"], *(item["m_State"]["m_Tags"] for item in group["m_Passes"])):
            owner["tags"] = [(key, "TransparentCutout" if key == "RenderType" else value) for key, value in owner["tags"]]
    props = parsed["m_PropInfo"]["m_Props"]
    template, = [prop for prop in props if prop["m_Name"] == "_ZWrite"]
    props += [_property(template, "_AlphaTestCompare", "AlphaTestCompare", 2, 6.),
              _property(template, "_AlphaTestReference", "AlphaTestReference", 2, 127.)]
    return tree, programs


def emission_two_sided_tree(source):
    """Return a copy of the local StageEmission that culls nothing: the same program blob and ParsedForm, with every
    pass culling Off (fixed value 0) instead of Back, under the name ``EMISSION_TWO_SIDED``."""
    tree = _current_tree(source)
    parsed = tree["m_ParsedForm"]
    require(parsed["m_Name"] == EMISSION and tree["platforms"] == [9] and tree["offsets"] == [0]
            and tree["compressedLengths"] == [len(tree["compressedBlob"])] and len(tree["decompressedLengths"]) == 1,
            "Choose the stage's local StageEmission shader.")
    passes = [item for group in parsed["m_SubShaders"] for item in group["m_Passes"]]
    require(passes and all(item["m_State"]["culling"] == _float_value(CULL_BACK) for item in passes),
            "The stage shader needs fixed Back culling on every pass.")
    for item in passes:
        item["m_State"]["culling"] = _float_value(CULL_OFF)
    tree["m_Name"] = EMISSION_TWO_SIDED
    parsed["m_Name"] = EMISSION_TWO_SIDED
    return tree, 0


def _color(values, label):
    require(isinstance(values, (list, tuple)) and len(values) == 4
            and all(type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1 for value in values),
            f"A source material has no valid {label}.")
    return dict(zip("rgba", (float(value) for value in values)))


def _material_floats(row):
    floats = unity_blend_state(row["blend"])
    floats.update(_ZTest=LEQUAL if row["depthTest"] else ALWAYS, _ZWrite=1. if row["depthWrite"] else 0.,
                  _Cull=CULL_OFF if row.get("cull") == "none" else CULL_BACK)
    return floats


def _kind(row):
    """The binding kind of a plan row: its realization, or ``emissionTwoSided`` for a StageEmission material that the
    source draws without culling (``cull_rule="mesh_5e"``)."""
    if row["realization"] == "emission" and row.get("cull") == "none":
        return "emissionTwoSided"
    return row["realization"]


def _render_type(row):
    if row["alphaTest"]["enabled"]:
        return "TransparentCutout"
    return "Transparent" if row["blend"]["enabled"] else "Opaque"


def node_alpha_refusal(row):
    """Why a planned material cannot take the node alpha (None when it can).

    At node alpha 0 the source skips the draw (entry+0xac bit 2, eboot 0x46c0a9 / 0x45c850); a fragment with alpha 0
    leaves the target unchanged only with an additive colour blend whose source factor is SrcAlpha and whose
    destination factors keep the target, no depth write and no alpha test.
    """
    blend = row.get("blend") or {}
    if row.get("realization") != "builtinUnlit":
        return f"realization {row.get('realization')} is not the blended builtin unlit program"
    if not blend.get("enabled"):
        return "blending is off"
    (op, src, dst), (op_alpha, _, dst_alpha) = blend["colour"], blend["alpha"]
    if (op, op_alpha) != ("add", "add") or src != "srcAlpha" or {dst, dst_alpha} - {"one", "oneMinusSrcAlpha"}:
        return f"blend {blend['colour']} / {blend['alpha']} does not keep the target at alpha 0"
    if row["depthWrite"] or row["alphaTest"]["enabled"]:
        return "a depth-writing or alpha-tested draw differs from a skipped draw at alpha 0"
    return None


def bind_source_render_states(raw, plan, emission_sources, transparent_template, *, node_alpha=frozenset()):
    """Return the stage bytes and a receipt; the bytes are ``raw`` itself when no material is bound.

    ``node_alpha`` (default empty = the previous behaviour): the materials that take a node alpha curve; the
    builtin unlit program gains ``_NodeAlpha`` and the receipt gains ``nodeAlpha`` (see the module notes).
    """
    rows = plan["materials"]
    shader_of = {**BOUND, "emissionTwoSided": EMISSION_TWO_SIDED}
    bound = {name: row for name, row in rows.items() if _kind(row) in shader_of}
    receipt = {key: plan[key] for key in ("schema", "rule", "cull", "materials")}
    if "cullRule" in plan:
        receipt["cullRule"] = plan["cullRule"]
    node_alpha = frozenset(node_alpha)
    for name in sorted(node_alpha):
        refusal = node_alpha_refusal(rows.get(name, {}))
        require(refusal is None, f"The node alpha material '{name}' cannot be realized: {refusal}.")
    if node_alpha:
        receipt["nodeAlpha"] = {"rule": NODE_ALPHA_RULE, "property": NODE_ALPHA, "shader": BUILTIN,
                                "materials": sorted(node_alpha),
                                "savedDefault": sorted(name for name, row in bound.items()
                                                       if row["realization"] == "builtinUnlit")}
    if not bound:
        return raw, receipt
    expected_scene = scene_identity(raw)
    env = UnityPy.load(raw)
    materials = {}
    for obj in env.objects:
        if obj.type.name == "Material" and obj.peek_name() in bound:
            require(obj.peek_name() not in materials, "A source render-state material name is ambiguous.")
            materials[obj.peek_name()] = obj
    require(materials.keys() == bound.keys(), "A source render-state material has no imported stage material.")
    files = {obj.assets_file.name for obj in materials.values()}
    require(len(files) == 1, "The source render-state materials are not in one shared stage file.")
    shared = next(iter(materials.values())).assets_file
    kinds = {_kind(row) for row in bound.values()}
    next_id = max(shared.objects) + 1
    shader_ids = {shader_of[kind]: next_id + index for index, kind in enumerate(sorted(kinds))}
    keys = {(shared.name, obj.path_id) for obj in materials.values()}
    original = _fingerprint(env, keys)

    emission = None
    if kinds & {"emissionCutout", "emissionTwoSided"}:
        sources = [obj for obj in shared.objects.values() if obj.type.name == "Shader" and obj.peek_name() == EMISSION]
        require(len(sources) == 1, "Alpha-tested or two-sided programmed materials need the stage's one local "
                                   "StageEmission shader.")
        emission, = sources
    expected = {}
    for name, obj in sorted(materials.items()):
        row = bound[name]
        tree = _current_tree(obj)
        if _kind(row) == "emissionTwoSided":
            require(tree["m_Shader"] == {"m_FileID": 0, "m_PathID": emission.path_id},
                    "A two-sided programmed material is not on the stage emission shader.")
            tree["m_Shader"] = {"m_FileID": 0, "m_PathID": shader_ids[EMISSION_TWO_SIDED]}
            obj.save_typetree(tree)
            expected[name] = tree
            continue
        saved = tree["m_SavedProperties"]
        colors, floats = dict(saved["m_Colors"]), dict(saved["m_Floats"])
        if row["realization"] == "emissionCutout":
            require(tree["m_Shader"] == {"m_FileID": 0, "m_PathID": emission.path_id},
                    "An alpha-tested programmed material is not on the stage emission shader.")
            keywords = tree["m_ShaderKeywords"].split()
            tree["m_ShaderKeywords"] = " ".join([*(word for word in keywords if word != ALPHA_TEST_KEYWORD),
                                                 ALPHA_TEST_KEYWORD])
        else:
            source = emission_sources.get(name, {})
            colors["_EmissiveColor"] = _color(source.get("vEmissionRgba"), "source emission colour")
            require("_TintColor" in colors and "_MainTex" in dict(saved["m_TexEnvs"]),
                    "A program-less stage material lacks its tint colour or main texture.")
            floats.update(_material_floats(row))
            if node_alpha and row["realization"] == "builtinUnlit":
                floats[NODE_ALPHA] = 1.
            tree["m_ShaderKeywords"] = VERTEX_COLOR_KEYWORD
        if row["alphaTest"]["enabled"]:
            floats.update(_AlphaTestCompare=float(row["alphaTest"]["compare"]),
                          _AlphaTestReference=float(row["alphaTest"]["reference"]))
        saved.update(m_Colors=list(colors.items()), m_Floats=list(floats.items()))
        tree["m_Shader"] = {"m_FileID": 0, "m_PathID": shader_ids[shader_of[row["realization"]]]}
        tree["m_CustomRenderQueue"] = row["queue"]
        tree["stringTagMap"] = list({**dict(tree["stringTagMap"]), "RenderType": _render_type(row)}.items())
        obj.save_typetree(tree)
        expected[name] = tree

    shaders, programs = {}, {}
    template_type = None
    for label, path in sorted(shader_ids.items(), key=lambda item: item[1]):
        if label in (EMISSION_CUTOUT, EMISSION_TWO_SIDED):
            tree, count = (emission_cutout_tree if label == EMISSION_CUTOUT else emission_two_sided_tree)(emission)
            _append(shared, emission, path, tree, emission.type_id)
        else:
            cutout = label == BUILTIN_CUTOUT
            tree, count = builtin_shader_tree(transparent_template, alpha_test=cutout,
                                              **({"node_alpha": True} if node_alpha and not cutout else {}))
            if template_type is None:
                shared.types.append(transparent_template.serialized_type)
                template_type = len(shared.types) - 1
            _append(shared, transparent_template, path, tree, template_type)
        shaders[label], programs[label] = tree, count
    written = env.file.save(packer="lz4")
    del env, materials, shared, emission

    reopened = UnityPy.load(written)
    require(scene_identity(written) == expected_scene, "The render-state bindings changed the stage scene identity.")
    objects, streams = _fingerprint(reopened, keys | {(name, path) for name in files for path in shader_ids.values()})
    require(objects == original[0] and streams == original[1],
            "A stage object other than the bound source materials changed.")
    file = next(asset for asset in reopened.assets if asset.name in files)
    for label, path in shader_ids.items():
        require(file.objects[path].peek_name() == label and _current_tree(file.objects[path]) == shaders[label],
                "A source render-state shader did not round-trip.")
    written_materials = {obj.peek_name(): _current_tree(obj) for obj in file.objects.values()
                         if obj.type.name == "Material" and obj.peek_name() in bound}
    require(written_materials == expected, "The source render-state material bindings did not round-trip.")
    receipt.update(shaders={label: {"pathId": path, "programs": programs[label]} for label, path in shader_ids.items()},
                   unchangedObjects=len(objects))
    return written, receipt
