"""Author independent emission using a compatible Android Unity Stage shader ABI."""

import math
from io import BytesIO
import re
from struct import Struct

from PIL import Image
from UnityPy.enums import ShaderGpuProgramType, TextureFormat
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.export.Texture2DConverter import image_to_texture2d
from UnityPy.files.ObjectReader import ObjectReader
from UnityPy.helpers import CompressionHelper, TypeTreeHelper
from UnityPy.streams import EndianBinaryReader

from stage_scene_mesh import MAX_TEXTURE_EDGE
import stage_surface_response as response


_DWORD = Struct("<I")
_ENTRY = Struct("<II")

_MAX_BLOB_BYTES = 16 << 20
_EMISSION_KEYWORD = "_THIRD_TEX_MODE_EMISSIVE"
_REFLECTION_KEYWORDS = {"_CUBEMAP_MODE_FRAGMENT", "_CUBEMAP_BLEND_OP_ADD", "_CUBEMAP_REFLECTIVITY_VERTEX_ALPHA"}
_FRAGMENT = b"#ifdef FRAGMENT"
_MAIN_EXIT = b"    return;\n}"
_ADD_EMISSION = b"    SV_Target0.xyz += _EmissiveColor.rgb * _EmissiveIntensity;\n"
_REFLECTION_COLOR = b"""    vec3 stageEye = _WorldSpaceCameraPos - vs_TEXCOORD2;
    vec3 stageNormal = vs_TEXCOORD3;
    vec3 stageReflection = normalize(2.0 * dot(stageNormal, stageEye) * stageNormal - stageEye);
    vec3 stageDiffuse = texture(_MainTex, vs_TEXCOORD0.xy, vs_TEXCOORD0.w).rgb * vs_COLOR0.rgb * _TintColor.rgb;
    vec3 stageLight = texture(unity_Lightmap, vs_TEXCOORD1.xy).rgb * unity_Lightmap_HDR.x;
    vec3 stageEnvironment = vec3(0.0);
    if (any(greaterThan(_BlendColor.rgb, vec3(0.0)))) {
        stageEnvironment = texture(_Cube, stageReflection).rgb * _BlendColor.rgb;
    }
    SV_Target0.xyz = stageLight * (stageDiffuse + stageEnvironment);
"""
_INTENSITY_DECLARATION = b"uniform \tfloat _EmissiveIntensity;\n"
# Source point lights by draw path (r21 E8-E10 for the prepass and forward paths; ModTools
# sifac_stage_lighting.POINT_LIGHT_RULE, point_light_route and draw_point_lights; the unlit route is ModTools 37b4354
# / 6697dcb, from sh_custom.pac d96d2034 and checked by ModTools test_sifac_shader_table, no r21 verdict). A forward
# draw (water-00/01/11, blended lit ll3model: MAD blend preset != 1 with the lighting flag) gets a point term of 0:
# SetLights 0x482880 zeroes record +0x48/+0x4c (0x482a06), so the spot block the 1.0472 word enables computes NaN,
# clamped to 0 (DX10_CLAMP). A light-prepass draw (opaque lit ll3model, prepass key bit 9,
# and sea-1011) receives every point light the prepass gather (0x457e00) renders: no count cap, no per-draw selection,
# every active light in a non-zero group (rangeMax > 0; a light with distance exponent a = 0 adds nothing and is
# skipped). An unlit draw (lighting flag off: ll3model / ll3model_nofog / fur_simple variants with key bit 4 clear,
# and ll3monitor) reads no point light; those variants read vAmbientColor only, but an unlit emission material keeps
# the program's directional terms (how the unlit variant applies vAmbientColor is not traced: stage_material_blend
# _UNLIT_NOTE ledgers it). The prepass per-pixel point formula is not known (its programs are not in the supplied
# archives), so a prepass draw keeps the forward point formula the port already draws.
POINT_LIGHTS_PROPERTY = "_SourcePointLights"
POINT_LIGHT_RULE = ("SIFAC stage point lights by draw path (r21 E8-E10, ModTools sifac_stage_lighting.POINT_LIGHT_RULE): "
                    "a light-prepass draw (opaque lit ll3model, sea-1011) receives every point light in a non-zero "
                    "group with rangeMax > 0 and distance exponent a != 0, with no count cap; a forward draw (blended "
                    "lit ll3model, water: spot block NaN clamped to 0, r21 E8 / E10) and an unlit draw (lighting flag "
                    "off, ll3monitor; ModTools 6697dcb: variants with key bit 4 clear read vAmbientColor only) "
                    "receive none, through " + POINT_LIGHTS_PROPERTY + " = 0; a stage emission material "
                    "whose path is not decoded is refused when the stage has such a light. The port draws a prepass "
                    "point light with the forward point formula sat((Rmax^a - d^a) / (Rmax^a - Rmin^a)): the prepass "
                    "per-pixel point formula is not known")
_POINT_LIGHTS_DECLARATION = b"uniform \tfloat " + POINT_LIGHTS_PROPERTY.encode("ascii") + b";\n"
# Source fog (ANALYSIS2 2026-12-11 sections 1.1 and 5.1; eboot trace 2026-12-11). Rows 0..2 of vFogParam are
# (nearColor / 255, farColor / 255, (near, far, intensity, 0)) from the stage LGT fogData; the ll3model pixel programs
# (e.g. key 0x10 0x81c..0x8b0) add the emission, then f = sat((d - near) * rcp(far - near)) * intensity with d the
# camera distance, colour = nearColor + (farColor - nearColor) f, out = lit + (colour - lit) f; alpha is not fogged.
# vFogParam has no per-draw input: the 'vFogParam' constant (registry 0x48ea14) is R+0x928, written only by vfunc +0xa0
# (0x4825a0), whose one renderer caller (0x486137 in 0x485f90, called once per pass at 0x4897b5) copies the scene fog
# state set from the LGT fogData. The MAD fog flag F & 4 only reaches variant key bit 2 (0x46c269 -> vfunc +0x98
# 0x482590 -> R+0x926, read only by the key builder at 0x4eefb6): no sh_custom.pac pixel program keeps bit 2 (ll3model
# 0x800318, fur_simple 0x18, ll3monitor 0x108, sea / water 0) and the ll3model / fur_simple / ll3monitor vertex variants
# that differ only in bit 2 are byte-identical. So every draw whose pixel program reads vFogParam into its colour is
# fogged, whatever its F & 4; ll3model_nofog never is. Only the program-less builtin fsh (SARC mask 0x84031f) keeps
# bit 2: its key 0x5 fogs and key 0x1 does not.
FOG_RULE = ("SIFAC stage fog (ANALYSIS2 2026-12-11 5.1; vFogParam rows 0..2 from the LGT fogData, set once per pass "
            "with no per-draw input, eboot 0x485f90 -> 0x4825a0): f = sat((d - near) / (far - near)) x intensity, d "
            "the camera distance, colour = nearColor + (farColor - nearColor) f, out = lit + (colour - lit) f after "
            "the emission, alpha unfogged. Every draw whose pixel program reads vFogParam (ll3model, fur_simple, "
            "ll3monitor, sea, water) is fogged whatever its MAD fog flag, which only sets variant key bit 2 and no "
            "such program keeps it (0x46c269 -> 0x482590 -> key builder 0x4eefb6); ll3model_nofog is never fogged; a "
            "program-less draw (builtin fsh, mask 0x84031f) is fogged only when F & 4 is set (key 0x5, not 0x1). "
            "The port draws it on every stage emission material")
# The MAD pixel program names whose every sh_custom.pac variant reads vFogParam into the colour, and those whose
# variants never do (test_stage_source_fog pins every stage-used program against the ModTools shader table).
_FOGGED_PROGRAMS = re.compile(r"ll3model-\d{8}|fur_simple-[01]{5}|ll3monitor|sea-[01]{4}|water-[01]{2}")
_UNFOGGED_PROGRAMS = re.compile(r"ll3model_nofog-\d{3}")


MONITOR_RULE = ("SIFAC stage monitors (eboot 0xbd6b0 / 0xbd1c0 / 0xbdd8f; ANALYSIS2 2026-12-11 section 3.1): an "
                "ll3monitor program scales its whole emission by gProgramEmissionParam.x, which nothing sets (0), so a "
                "material on it has no emission term and is not bound to the stage emission shader; the monitor "
                "controller collects the materials whose name starts with 'monitor_' (8-byte compare) and sets their "
                "gEmissionColor to (0, 0, 0, 1) in logo mode (opcode 114 selectors 3..9) and back to the MAD value in "
                "modes 0..2 (mode 0 at start)")


REPEATED_NAME_REFUSAL = ("ModTools REPEATED_MATE_RULE (r21 M5-M7): the first BML MATE record of a repeated name owns "
                         "the name and its MAD settings; a later record with draws keeps the constructor defaults and "
                         "draws with the program-less lit builtin shader, which is not decoded")


def refuse_repeated_name(name, source):
    """Refuse a material whose BML has a later MATE record of the same name with draws (``REPEATED_NAME_REFUSAL``):
    the port cannot draw that record. ``source`` is the material's ``sourceMaterialEmission`` row (or None)."""
    records = [row for row in ((source or {}).get("repeatedName") or {}).get("programLessRecords", ())
               if row.get("draws")]
    if records:
        detail = "; ".join(f"MATE {row['mate']} ({len(row['draws'])} draws): {row.get('reason', '')}".rstrip(": ")
                           for row in records)
        raise ValueError(f"The stage material {name} repeats its BML MATE name ({detail}). {REPEATED_NAME_REFUSAL}.")


def source_emission_rgba(name, source, *, logo=False):
    """Return the ``_EmissiveColor`` of a source material on the stage emission shader, or None for a material that
    binds no single ll3model program (``MONITOR_RULE``: an ll3monitor material has no emission term).

    A material with a later MATE record of its name that draws is refused (``refuse_repeated_name``).

    The colour is vEmission + gEmission.rgb * gEmission.a / 10 (the shader adds it times ``_EmissiveIntensity`` 10).
    gEmission and the program's emission factor come from ModTools ``sifac_stage_special_controls.monitor_emission``
    (ANALYSIS2 A5): the MAD value, or (0, 0, 0, 1) for a 'monitor_' material when ``logo`` (default off = monitor
    mode 0) is set; factor 0 for ll3monitor (gProgramEmissionParam.x), 1 for ll3model (gProgramParam.x).
    """
    from webtools.core.sifac_stage_special_controls import monitor_emission

    refuse_repeated_name(name, source)
    uniforms = source.get("gEmissionByShader", ()) if source is not None else ()
    if len(uniforms) != 1:
        return None
    program = uniforms[0]["shader"]
    emission = monitor_emission(name, program, uniforms[0]["rgba"], "logo" if logo else None)
    if emission["emissionFactor"] == 0 or not program.startswith("ll3model-"):
        return None  # ll3monitor: no emission term; other programs are not on the stage emission shader
    if emission["emissionFactor"] != 1:
        raise ValueError(f"The ll3model emission factor of '{name}' is not 1.")
    r, g, b, a = emission["gEmissionColor"]
    color = source["vEmissionRgba"]
    return tuple(v + channel * a / 10 for v, channel in zip(color, (r, g, b))) + (color[3],)


def _vector3(values):
    if len(values) != 3 or not all(math.isfinite(value) and abs(value) <= 100_000 for value in values):
        raise ValueError("A native stage light has invalid vector coordinates.")
    return "vec3(" + ", ".join(f"{float(value):.9e}" for value in values) + ")"


def _stage_lights(records):
    from sifac_member_light_source import effective_bytes  # ModTools on the path only where lights are read

    ambient, directionals, points = [], [], []
    for record in records:
        light = record.get("light")
        if not light or not light["groupMask"] & 1:
            continue
        tint = [channel / 255 for channel in effective_bytes(light)]  # EFFECTIVE_COLOR_RULE
        tag = light["kind"]
        if tag == "ambient":
            ambient.append(tint)
        elif tag == "directional":
            directionals.append((light["direction"], tint))
        elif tag == "point":
            points.append((light, tint))
        else:
            raise ValueError("A stage light uses an unsupported native lighting mode.")
    return ambient, directionals, points


def stage_point_lights(records):
    """The stage group's point lights (group mask bit 0), in source order."""
    return [light for light, _ in _stage_lights(records)[2]]


def prepass_point_lights(records):
    """The point lights a light-prepass draw receives (``POINT_LIGHT_RULE``), in source order: every point light in a
    non-zero group with rangeMax > 0 and distance exponent a != 0 (ModTools ``draw_point_lights(records,
    "prepass")``). Empty when the stage has no point light that adds light."""
    from webtools.core.sifac_stage_lighting import draw_point_lights

    return draw_point_lights(records, "prepass")


# The name before r21 (a stage point light that adds light); kept so that callers written against it, such as
# sifac_0540_stage.prepare_stage, need no change. Same lights as prepass_point_lights.
forward_point_lights = prepass_point_lights


def stage_light_source(records, *, point_gate=False, surface=False):
    """Emit the stage group's primary directional and distance-faded point terms.

    The point terms are the lights of ``prepass_point_lights``, any number of them (``POINT_LIGHT_RULE``).
    ``point_gate`` (default off = every material that binds the program takes the point terms) puts the point terms
    under the material float ``POINT_LIGHTS_PROPERTY``: a material with 0 receives none.
    """
    from sifac_member_light_source import effective_bytes  # ModTools on the path only where lights are read

    ambient, directionals, group_points = _stage_lights(records)
    if len(ambient) != 1 or len(directionals) > 3 or not (directionals or group_points):
        raise ValueError("The source needs one stage ambient and a compatible stage light group.")
    points = [(light, [channel / 255 for channel in effective_bytes(light)])  # EFFECTIVE_COLOR_RULE
              for light in prepass_point_lights(records)]

    lines = ["    vec3 stageN = normalize(stageNormal);",
             "    vec3 stageV = normalize(stageEye);",
             f"    vec3 stageDiffuseLight = {_vector3(ambient[0])};",
             "    vec3 stageSpecularLight = vec3(0.0);"]
    if surface:
        lines.append(f"    if ({response.DIRECTIONAL} > 0.5) {{")
    for (x, y, z), color in directionals:
        lines.extend(["    {", f"        vec3 L = -normalize({_vector3((x, y, -z))});",
                      f"        vec3 C = {_vector3(color)};", "        float D = max(dot(stageN, L), 0.0);",
                      "        stageDiffuseLight += C * D;",
                      "        stageSpecularLight += C * D * pow(max(0.0001, dot(stageN, normalize(stageV + L))), _AmbientColor.a);",
                      "    }"])
    if surface:
        lines.append("    }")
    point_lines = []
    for light, color in points:
        x, y, z = light["position"]
        near, far, power = light["rangeMin"], light["rangeMax"], light["attenuation"]
        if not 0 <= near < far <= 100_000 or not 0 < power <= 64:
            raise ValueError("A source stage point light has unsupported distance attenuation.")
        denominator = 1 - (near / far) ** power
        if denominator < 1e-9:
            raise ValueError("A source stage point light has an unresolved falloff range.")
        point_lines.extend(["    {", f"        vec3 delta = {_vector3((x, y, -z))} - vs_TEXCOORD2;",
                            "        float dist = length(delta);",
                            "        vec3 L = delta / max(dist, 0.0001);",
                            f"        float distancePower = pow(clamp(dist / {float(far):.9e}, 0.0, 1.0), {float(power):.9e});",
                            f"        float fade = clamp((1.0 - distancePower) / {float(denominator):.9e}, 0.0, 1.0);",
                            f"        vec3 C = {_vector3(color)} * fade;",
                            "        float D = dot(stageN, L);",
                            "        stageDiffuseLight += C * max(D, 0.0);",
                            "        stageSpecularLight += C * D * pow(max(0.0001, dot(stageN, normalize(stageV + L))), _AmbientColor.a);",
                            "    }"])
    if point_gate and point_lines:
        lines.append(f"    if ({POINT_LIGHTS_PROPERTY} > 0.5) {{")
        lines.extend("    " + line for line in point_lines)
        lines.append("    }")
    else:
        lines.extend(point_lines)
    lines.extend(["    vec3 stageSpecular = max(stageSpecularLight * _AmbientColor.rgb * texture(_EmissiveTex, vs_TEXCOORD0.xy).rgb, vec3(0.0));",
                  "    SV_Target0.xyz = SV_Target0.xyz * clamp(stageDiffuseLight, 0.0, 1.0) + stageSpecular;"])
    return ("\n".join(lines) + "\n").encode("ascii")


def stage_fog_source(fog):
    """Emit the source fog (``FOG_RULE``) of an LGT ``fogData`` section with intensity > 0, after the emission."""
    near, far, intensity = (fog.get(field) for field in ("near", "far", "intensity"))
    if not all(type(value) in (int, float) and math.isfinite(value) for value in (near, far, intensity)):
        raise ValueError("A source stage fog record has invalid distances or intensity.")
    if not 0 <= near < far <= 1_000_000 or not 0 < intensity <= 1:
        raise ValueError("A source stage fog record has an unsupported range or intensity.")
    colors = []
    for field in ("nearColor", "farColor"):
        rgba = fog.get(field)
        if (not isinstance(rgba, (list, tuple)) or len(rgba) != 4
                or any(type(channel) is not int or not 0 <= channel <= 255 for channel in rgba)):
            raise ValueError("A source stage fog record has invalid colour bytes.")
        colors.append(_vector3([channel / 255 for channel in rgba[:3]]))
    lines = [f"    highp float stageFog = clamp((length(stageEye) - {float(near):.9e}) / ({float(far):.9e} - "
             f"{float(near):.9e}), 0.0, 1.0) * {float(intensity):.9e};",
             f"    SV_Target0.xyz += ({colors[0]} + ({colors[1]} - {colors[0]}) * stageFog - SV_Target0.xyz) * stageFog;"]
    return ("\n".join(lines) + "\n").encode("ascii")


def program_fog(program):
    """Whether a MAD pixel program fogs its draw (``FOG_RULE``): True when every variant reads vFogParam into the
    colour (ll3model, fur_simple, ll3monitor, sea, water), False for ll3model_nofog, None when it is not classified."""
    if _FOGGED_PROGRAMS.fullmatch(program):
        return True
    if _UNFOGGED_PROGRAMS.fullmatch(program):
        return False
    return None


def _emission_subprogram(raw, lighting=None, point_gate=False, fog=b"", surface=False):
    reader = EndianBinaryReader(raw, endian="<")
    variant = ShaderSubProgram(reader)
    code = variant.m_ProgramCode
    if _EMISSION_KEYWORD not in variant.m_Keywords or not code:
        return raw
    vertex, found, fragment = code.partition(_FRAGMENT)
    if (variant.m_ProgramType != ShaderGpuProgramType.kShaderGpuProgramGLES3
            or not found or fragment.count(_MAIN_EXIT) != 1
            or any(token not in fragment for token in (
                b"uniform \tmediump vec4 _EmissiveColor;",
                b"uniform \tfloat _EmissiveIntensity;",
                b"out mediump vec4 SV_Target0;"))):
        raise ValueError("The Stage shader has an incompatible programmable emission variant.")
    effect = _ADD_EMISSION
    if _REFLECTION_KEYWORDS.issubset(variant.m_Keywords) and not {
        "_FRESNEL_ON", "_PARALLAX_CORRECTED_CUBEMAP_ON"
    }.intersection(variant.m_Keywords):
        if any(token not in fragment for token in (b"samplerCube _Cube;", b"vec3 _WorldSpaceCameraPos;",
                                                   b"vec3 vs_TEXCOORD2;", b"vec3 vs_TEXCOORD3;")):
            raise ValueError("The Stage shader has an incompatible cube reflection variant.")
        if surface:
            if not lighting or fragment.count(_INTENSITY_DECLARATION) != 1:
                raise ValueError("Source surface terms require stage lighting.")
            fragment = fragment.replace(_INTENSITY_DECLARATION, _INTENSITY_DECLARATION + response.DECLARATIONS)
            effect = response.SURFACE_EMISSION
        effect = _REFLECTION_COLOR + (lighting or b"") + effect + fog
        if point_gate:
            if fragment.count(_INTENSITY_DECLARATION) != 1 or POINT_LIGHTS_PROPERTY.encode("ascii") in fragment:
                raise ValueError("The Stage shader cannot declare the source point-light material float.")
            fragment = fragment.replace(_INTENSITY_DECLARATION, _INTENSITY_DECLARATION + _POINT_LIGHTS_DECLARATION)
    rewritten = vertex + found + fragment.replace(_MAIN_EXIT, effect + _MAIN_EXIT)
    return _replace_program_code(raw, reader, variant, rewritten)


def _replace_program_code(raw, reader, variant, rewritten):
    # ShaderSubProgram ends at the next aligned boundary after its byte array.
    # The encoder preserves the variant header and the remaining platform data.
    code = variant.m_ProgramCode
    original_end = reader.Position
    code_start = original_end - ((len(code) + 3) & ~3)
    if code_start < 4 or raw[code_start:code_start + len(code)] != code:
        raise ValueError("The shader program has an invalid source byte array.")
    updated = (raw[:code_start - 4] + _DWORD.pack(len(rewritten)) + rewritten
               + bytes((-len(rewritten)) % 4) + raw[original_end:])
    checked = ShaderSubProgram(EndianBinaryReader(updated, endian="<"))
    if (checked.m_ProgramCode != rewritten or checked.m_Keywords != variant.m_Keywords
            or checked.m_ProgramType != variant.m_ProgramType):
        raise ValueError("The shader variant failed to round-trip.")
    return updated


def _rewrite_blob(raw, lighting=None, point_gate=False, fog=b"", surface=False):
    if len(raw) < _DWORD.size:
        raise ValueError("The Stage shader program directory is truncated.")
    count, = _DWORD.unpack_from(raw)
    data_start = _DWORD.size + count * _ENTRY.size
    if not 0 < count <= 4096 or data_start > len(raw):
        raise ValueError("The Stage shader has an invalid program directory.")
    entries = list(_ENTRY.iter_unpack(raw[_DWORD.size:data_start]))
    output = bytearray(raw[:data_start])
    changed, cursor = 0, data_start
    for index, (offset, length) in sorted(enumerate(entries), key=lambda item: item[1][0]):
        if offset < cursor or length <= 0 or offset + length > len(raw) or offset % 4 or length % 4:
            raise ValueError("The Stage shader has invalid program bounds.")
        output.extend(raw[cursor:offset])
        original = raw[offset:offset + length]
        program = _emission_subprogram(original, lighting, point_gate, fog, surface)
        _ENTRY.pack_into(output, _DWORD.size + index * _ENTRY.size, len(output), len(program))
        output.extend(program)
        changed += program != original
        cursor = offset + length
    output.extend(raw[cursor:])
    if not changed or len(output) > _MAX_BLOB_BYTES:
        raise ValueError("The Stage shader has no compatible independent emission variants.")
    return bytes(output), changed


def _float_property(template, name, default):
    prop = {**template, "m_Name": name, "m_Description": name.strip("_"), "m_Attributes": [], "m_Type": 2,
            "m_Flags": 0}
    prop.update({f"m_DefValue[{axis}]": float(value) for axis, value in enumerate((default, 0., 0., 0.))})
    return prop


def independent_stage_emission(shader, *, lights=None, point_gate=False, fog=None, surface=False):
    """Return a new local Shader tree that adds linear RGB emission.

    Bind materials using the emissive keyword and an explicit black
    _EmissiveTex so the stock texture-weighted term contributes zero. The
    additive term is driven by _EmissiveColor RGB and _EmissiveIntensity.
    The scene writer must resolve any external fallback shader pointers.

    ``point_gate`` (default off = the previous program): when the lights have a point light that a prepass draw
    receives (``prepass_point_lights``), the lit variants declare the material float ``POINT_LIGHTS_PROPERTY`` (default 1) and take the point terms only
    when it is 1 (``stage_light_source``).

    ``fog`` (default None = no fog): an LGT ``fogData`` section with intensity > 0; the lit variants add the source
    fog after the emission (``stage_fog_source``, ``FOG_RULE``). It needs ``lights``: the fog reads the camera
    distance of the lit variants.
    """
    if fog is not None and lights is None:
        raise ValueError("The source fog needs the source lights (the lit stage emission variants).")
    tree = shader.read_typetree(check_read=True)
    parsed = tree["m_ParsedForm"]
    if int(shader.assets_file.target_platform) != 13 or tuple(shader.version[:2]) != (2018, 4):
        raise ValueError("Choose a Unity 2018.4 Android Stage shader template.")
    if (parsed["m_Name"] != "AS/Stage" or tree["platforms"] != [9] or tree["offsets"] != [0]
            or tree["compressedLengths"] != [len(tree["compressedBlob"])]
            or len(tree["decompressedLengths"]) != 1
            or not 0 < tree["decompressedLengths"][0] <= _MAX_BLOB_BYTES):
        raise ValueError("The Stage shader template has an incompatible GLES program layout.")
    blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
    point_gate = point_gate and lights is not None and bool(prepass_point_lights(lights))
    lighting = stage_light_source(lights, point_gate=point_gate, surface=surface) if lights is not None else None
    updated, count = _rewrite_blob(blob, lighting,
                                   point_gate, stage_fog_source(fog) if fog is not None else b"", surface)
    if surface:
        props = parsed["m_PropInfo"]["m_Props"]
        template, = [prop for prop in props if prop["m_Name"] == "_EmissiveIntensity"]
        if any(prop["m_Name"] in response.DEFAULTS for prop in props):
            raise ValueError("Duplicate source surface property.")
        props.extend(_float_property(template, key, val) for key, val in response.DEFAULTS.items())
    if point_gate:
        props = parsed["m_PropInfo"]["m_Props"]
        template, = [prop for prop in props if prop["m_Name"] == "_EmissiveIntensity"]
        if any(prop["m_Name"] == POINT_LIGHTS_PROPERTY for prop in props):
            raise ValueError("The Stage shader template already declares the source point-light float.")
        props.append(_float_property(template, POINT_LIGHTS_PROPERTY, 1.))
    packed = CompressionHelper.compress_lz4(updated)
    tree.update(m_Name="Elichika/StageEmission", compressedBlob=packed,
                compressedLengths=[len(packed)], decompressedLengths=[len(updated)])
    parsed["m_Name"] = "Elichika/StageEmission"
    return tree, count


def _append(file, source, path, tree, type_id):
    defined_type = file.types[type_id]
    obj = ObjectReader(assets_file=file, reader=source.reader, path_id=path, type_id=type_id,
                       serialized_type=defined_type, class_id=source.class_id, type=source.type,
                       byte_start=source.byte_start, byte_size=source.byte_size,
                       is_destroyed=source.is_destroyed, is_stripped=source.is_stripped)
    obj.save_typetree(tree)
    file.objects[path] = obj


def _current_tree(obj):
    if obj.data is None:
        return obj.read_typetree(check_read=True)
    return TypeTreeHelper.read_typetree(obj._get_typetree_node(), EndianBinaryReader(obj.data, endian=obj.reader.endian),
                                       assetsfile=obj.assets_file, byte_size=len(obj.data))


def bind_stage_emission(shared_file, material_ids, template, emission_by_name, *, reflections=None,
                        lights=None, specular=None, specular_textures=None, no_point_lights=frozenset(), fog=None, surface=None):
    """Bind a local shader and mask to the supplied imported material objects.

    ``no_point_lights`` (default empty = every bound material takes the point terms): the bound materials that
    receive no source point light (``POINT_LIGHT_RULE``: a forward or unlit draw). When the lights have a point light
    that a prepass draw receives, the program gates its point terms and every bound material saves
    ``POINT_LIGHTS_PROPERTY`` (0 for these, else 1).

    ``fog`` (default None = no fog): an LGT ``fogData`` section with intensity > 0. Every bound material takes the
    source fog (``FOG_RULE``: an ll3model draw is fogged whatever its MAD fog flag); it needs ``lights``.
    """
    if not emission_by_name:
        return 0
    no_point_lights = frozenset(no_point_lights)
    if no_point_lights - emission_by_name.keys():
        raise ValueError("Only a material bound to the stage emission shader can withhold source point lights.")
    point_gate = bool(no_point_lights) and lights is not None and bool(prepass_point_lights(lights))
    materials = {}
    for path in material_ids:
        material = shared_file.objects[path]
        if material.type.name != "Material":
            raise ValueError("A native stage shader binding is missing its Material.")
        tree = _current_tree(material)
        if tree["m_Name"] in materials:
            raise ValueError("Independent emission needs unique imported material names.")
        materials[tree["m_Name"]] = material, tree
    if emission_by_name.keys() - materials.keys():
        raise ValueError("An independent emission channel references an unknown stage material.")
    reflections = {} if reflections is None else reflections
    if reflections.keys() - emission_by_name.keys():
        raise ValueError("A reflection needs a material using the compatible stage shader.")

    external = [index for index, item in enumerate(shared_file.externals, 1)
                if item.name.casefold() == template.assets_file.name.casefold()]
    if len(external) != 1:
        raise ValueError("The native stage does not reference this fallback shader CAB.")
    file_id, = external
    _, sample = materials[next(iter(emission_by_name))]
    ref = dict(sample["m_SavedProperties"]["m_TexEnvs"])["_MainTex"]["m_Texture"]
    if ref["m_FileID"] != 0 or shared_file.objects[ref["m_PathID"]].type.name != "Texture2D":
        raise ValueError("Independent emission needs a local stage texture template.")
    tex = shared_file.objects[ref["m_PathID"]]
    next_id = max(shared_file.objects) + 1
    specular = {} if specular is None else specular
    specular_textures = {} if specular_textures is None else specular_textures
    texture_ids = {None: next_id}
    pixel = 255 if lights is not None else 0
    textures = [(next_id, "StageSurfaceNeutral", 1, 1, bytes((pixel, pixel, pixel, 255)))]
    for key in sorted({texture for _, texture in specular.values() if texture is not None}):
        if key not in specular_textures:
            raise ValueError("A native stage specular texture is missing.")
        with Image.open(BytesIO(specular_textures[key]), formats=["PNG"]) as image:
            if not 0 < image.width <= MAX_TEXTURE_EDGE or not 0 < image.height <= MAX_TEXTURE_EDGE:
                raise ValueError("A native stage specular texture exceeds the supported size.")
            contents, _ = image_to_texture2d(image, TextureFormat.RGBA32)
            texture_id = next_id + len(textures)
            texture_ids[key] = texture_id
            textures.append((texture_id, key, image.width, image.height, contents))
    shader_id = next_id + len(textures)

    updates = []
    for name, rgba in emission_by_name.items():
        material, tree = materials[name]
        if (not isinstance(rgba, (list, tuple)) or len(rgba) != 4
                or any(type(component) not in (int, float) or not math.isfinite(component) or
                       not 0 <= component <= 100 for component in rgba)):
            raise ValueError("An independent stage emission color is invalid.")
        if tree["m_Shader"] != {"m_FileID": file_id, "m_PathID": template.path_id}:
            raise ValueError("A stage material uses an incompatible shader ABI.")
        tree["m_Shader"] = {"m_FileID": 0, "m_PathID": shader_id}
        keywords = tree["m_ShaderKeywords"].split()
        keywords = [word for word in keywords if not word.startswith("_THIRD_TEX_MODE_")]
        tree["m_ShaderKeywords"] = " ".join([*keywords, _EMISSION_KEYWORD])
        saved = tree["m_SavedProperties"]
        envs = dict(saved["m_TexEnvs"])
        colors = dict(saved["m_Colors"])
        colors["_EmissiveColor"] = dict(zip("rgba", rgba))
        specular_color, specular_texture = specular.get(name, ((0., 0., 0., 1.), None))
        envs["_EmissiveTex"]["m_Texture"] = {"m_FileID": 0, "m_PathID": texture_ids[specular_texture]}
        if lights is not None:
            if (len(specular_color) != 4 or not all(math.isfinite(value) and 0 <= value <= 1000 for value in specular_color)):
                raise ValueError("A stage specular constant is outside the supported range.")
            colors["_AmbientColor"] = dict(zip("rgba", specular_color))
        floats = dict(saved["m_Floats"])
        floats.update(_THIRD_TEX_MODE=2., _EmissiveIntensity=10.)
        if point_gate:
            floats[POINT_LIGHTS_PROPERTY] = 0. if name in no_point_lights else 1.
        if surface:
            floats[response.DIRECTIONAL] = 0. if name in surface["ambientOnly"] else 1.
            floats[response.RIM] = surface["rim"].get(name, 0.)
            floats[response.MASK] = float(name in surface["masks"])
        cube, coefficient = None, (0., 0., 0.)
        if name in reflections:
            cube, coefficient = reflections[name]
            if (cube not in shared_file.objects or shared_file.objects[cube].type.name != "Cubemap"
                    or len(coefficient) != 3 or not all(math.isfinite(value) and 0 <= value <= 100 for value in coefficient)):
                raise ValueError("A stage reflection needs a local cubemap and valid RGB coefficients.")
            envs["_Cube"]["m_Texture"] = {"m_FileID": 0, "m_PathID": cube}
        if cube is not None or lights is not None:
            keywords = [word for word in keywords if not word.startswith("_CUBEMAP_")
                        and word not in {"_FRESNEL_ON", "_PARALLAX_CORRECTED_CUBEMAP_ON"}]
            tree["m_ShaderKeywords"] = " ".join([*keywords, _EMISSION_KEYWORD, *sorted(_REFLECTION_KEYWORDS)])
            colors["_BlendColor"] = dict(zip("rgba", (*coefficient, 0.)))
            floats.update(_CUBEMAP_MODE=2., _CUBEMAP_BLEND_OP=0., _CUBEMAP_REFLECTIVITY=0.,
                          _FRESNEL=0., _PARALLAX_CORRECTED_CUBEMAP=0.)
        saved.update(m_TexEnvs=list(envs.items()), m_Colors=list(colors.items()), m_Floats=list(floats.items()))
        updates.append((material, tree))

    shader, programs = independent_stage_emission(template, lights=lights, point_gate=point_gate, fog=fog, surface=bool(surface))
    if shader["m_NonModifiableTextures"] or any(ref["m_FileID"] != 0 for ref in shader["m_Dependencies"]):
        raise ValueError("The local emission shader contains unsupported external dependencies.")
    shader["m_Dependencies"] = [{**ref, "m_FileID": file_id} for ref in shader["m_Dependencies"]]
    for texture_id, label, width, height, pixels in textures:
        tree = _current_tree(tex)
        tree.update(m_Name=label, m_Width=width, m_Height=height, m_MipCount=1, m_CompleteImageSize=len(pixels),
                    m_TextureFormat=4, m_StreamingMipmaps=False, m_ColorSpace=1)
        if surface and label in surface["masks"].values():
            tree["m_ColorSpace"] = 0  # linear mask data
        tree["image data"] = pixels
        tree["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
        _append(shared_file, tex, texture_id, tree, tex.type_id)
    shared_file.types.append(template.serialized_type)
    _append(shared_file, template, shader_id, shader, len(shared_file.types) - 1)
    for material, tree in updates:
        material.save_typetree(tree)
    return programs
