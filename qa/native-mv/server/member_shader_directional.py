"""Build a dedicated Android AS/Member variant with SIFAC directional diffuse."""

import math
import re
from copy import copy

from UnityPy.enums import ShaderGpuProgramType
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from sifac_member_light_source import SCHEMA
from stage_shader_emission import _DWORD, _ENTRY, _MAX_BLOB_BYTES, _append, _replace_program_code, _vector3


_MAIN = "Hidden/AS/Member/Main"
_MEMBER = "AS/Member"
_MEMBER_PREFIX = "Elichika/Member/"
_MAIN_PATH_ID = 44896306225227252
_OTHER_PASSES = ("Hidden/AS/Member/Outline/OUTLINE", "Hidden/AS/Member/Depth/DEPTH")
_OTHER_BUNDLES = {"_asmemberdepth.shader.unity3d", "_asmemberoutline.shader.unity3d"}
_STAGE_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\Z")
_FEATURES = ("_CHEEK_ON", "_EMISSIVE_ON", "_MATCAP_ON")
_FEATURE_SETS = {frozenset(k for i, k in enumerate(_FEATURES) if mask & (1 << i)) for mask in range(8)}
_FRAGMENT = b"#ifdef FRAGMENT"
_MAIN_HEADER = b"void main()\n{\n"
_WORLD_TO_OBJECT = b"hlslcc_mtx4x4unity_WorldToObject"
_WORLD_NORMAL = b"elichikaPerformerWorldNormal"
_BALANCED_SUFFIX = "_balanced"
_BALANCED_MEAN = 0.25
_BALANCED_SCALE_CAP = 0.25
_BALANCED_HEADROOM = 0.5
_STOCK_COLOR_DARKENING = 0.2
_STOCK_COLOR_HIGHLIGHT_PROTECTION = 0.65
_STOCK_COLOR_HIGHLIGHT_KNEE = (0.35, 0.9)
_TINT = re.compile(
    rb"    (?P<delta>u_xlat16_\d+\.xyz) = (?P<base>u_xlat16_\d+\.xyz) \* _TintColor\.xyz \+ \(-(?P=base)\);\n"
    rb"    (?P=base) = _TintColor\.www \* (?P=delta) \+ (?P=base);\n"
)


def directional_lights(profile):
    """Read SIFAC primary diffuse lights as direction-to-light and RGB energy."""
    if (profile.get("schema") != SCHEMA or profile.get("directionBasis") != "sifac-native-y-up"):
        raise ValueError("Choose a SIFAC performer light profile in its source coordinate basis.")
    result = []
    for light in profile["records"]:
        if light["kind"] != "directional" or not light["groupMask"] & 2:
            continue
        color, direction = light["color"], light["direction"]
        if (len(color) != 4 or any(type(value) is not int or not 0 <= value <= 255 for value in color)
                or len(direction) != 3 or not all(math.isfinite(value) for value in direction)
                or not math.isclose(math.hypot(*direction), 1., abs_tol=1e-5)):
            raise ValueError("A SIFAC performer directional light is invalid.")
        rgb = tuple(value * color[3] / (255 * 255) for value in color[:3])
        if any(rgb):
            x, y, z = direction
            result.append(((-x, -y, z), rgb))
    if len(result) > 4:
        raise ValueError("The native performer shader supports up to four active SIFAC directional lights.")
    return tuple(result)


def _program_source(raw, lights, *, limit_to_source_tint, balanced=False, stock_ambient=None):
    reader = EndianBinaryReader(raw, endian="<")
    program = ShaderSubProgram(reader)
    features = frozenset(program.m_Keywords)
    if program.m_ProgramType != ShaderGpuProgramType.kShaderGpuProgramGLES3 or features not in _FEATURE_SETS:
        raise ValueError("The performer template has an unknown GLES feature variant.")
    source = program.m_ProgramCode
    if not source:
        return raw, features, False

    vertex, boundary, fragment = source.partition(_FRAGMENT)
    if (not boundary or vertex.count(_MAIN_HEADER) != 1 or fragment.count(_MAIN_HEADER) != 1
            or b"in highp vec3 in_NORMAL0;" not in vertex or _WORLD_TO_OBJECT + b"[4];" not in vertex
            or b"_AmbientColor.www" not in fragment or b"_RimglightIntensity" not in fragment
            or _WORLD_NORMAL in source):
        raise ValueError("The performer template does not use the expected native member program layout.")
    sites = list(_TINT.finditer(fragment))
    if len(sites) != 1:
        raise ValueError("The native member program does not have a unique pre-emission tint calculation.")
    tint = sites[0]

    # Unity's world-to-object matrix supplies the inverse transpose for normals.
    # The fragment receives an interpolated world normal, independent of the camera.
    vertex_entry = (b"out highp vec3 " + _WORLD_NORMAL + b";\n" + _MAIN_HEADER
                    + b"    " + _WORLD_NORMAL + b" = transpose(mat3(" + _WORLD_TO_OBJECT + b"[0].xyz, "
                    + _WORLD_TO_OBJECT + b"[1].xyz, " + _WORLD_TO_OBJECT + b"[2].xyz)) * in_NORMAL0;\n")
    vertex = vertex.replace(_MAIN_HEADER, vertex_entry)
    fragment = (fragment[:tint.start()] + _diffuse_source(tint, lights, limit_to_source_tint,
                                                          balanced=balanced, stock_ambient=stock_ambient)
                + fragment[tint.end():])
    fragment = fragment.replace(_MAIN_HEADER, b"in highp vec3 " + _WORLD_NORMAL + b";\n" + _MAIN_HEADER)
    return _replace_program_code(raw, reader, program, vertex + boundary + fragment), features, True


def _light_energy(lights):
    return tuple(math.fsum(rgb[channel] for _, rgb in lights) for channel in range(3))


def _balanced_limits(lights):
    # Uniform-sphere E[max(N dot L, 0)] is 1/4. The exact sum is an upper
    # bound even when the different source directions cannot all peak together.
    total = _light_energy(lights)
    return (tuple(energy * _BALANCED_MEAN for energy in total),
            tuple(energy * (1.0 - _BALANCED_MEAN) for energy in total))


def _balanced_source(lights):
    mean, positive = _balanced_limits(lights)
    # One tint-dependent scale protects the entire angular range. Zero-energy
    # channels do not constrain it, and a transparent tint has no positive room.
    return [
        f"    const highp vec3 elichikaMean = {_vector3(mean)};",
        f"    const highp vec3 elichikaPositive = {_vector3(positive)};",
        "    highp vec3 elichikaTintGain = vec3(1.0) + _TintColor.a * (_TintColor.rgb - vec3(1.0));",
        "    highp vec3 elichikaLowerScale = max(elichikaTintGain, vec3(0.0)) / max(elichikaMean, vec3(1.0e-8));",
        f"    highp vec3 elichikaRoom = {_BALANCED_HEADROOM} * max(vec3(1.0) - elichikaTintGain, vec3(0.0));",
        "    highp vec3 elichikaUpperScale = elichikaRoom / max(elichikaPositive, vec3(1.0e-8));",
        f"    highp vec3 elichikaLimits = mix(vec3({_BALANCED_SCALE_CAP}), min(elichikaLowerScale, elichikaUpperScale),",
        "                                    greaterThan(elichikaMean, vec3(0.0)));",
        f"    highp float elichikaScale = min({_BALANCED_SCALE_CAP}, min(elichikaLimits.r, min(elichikaLimits.g, elichikaLimits.b)));",
    ]


def _stock_color_source(base, lights, ambient):
    total = _vector3(_light_energy(lights))
    knee_start, knee_end = _STOCK_COLOR_HIGHLIGHT_KNEE
    # A common white reference bounds all authored directional contributions
    # while retaining differences in source RGB.
    return [
        f"    const highp vec3 elichikaLightEnergy = {total};",
        f"    const highp vec3 elichikaAmbient = {_vector3(ambient)};",
        "    highp vec3 elichikaPeakEnergy = elichikaAmbient + elichikaLightEnergy;",
        "    highp float elichikaWhiteReference = max(1.0, max(elichikaPeakEnergy.r, max(elichikaPeakEnergy.g, elichikaPeakEnergy.b)));",
        "    highp vec3 elichikaLocalEnergy = elichikaAmbient + elichikaDiffuse;",
        "    highp vec3 elichikaDeficit = clamp(vec3(1.0) - elichikaLocalEnergy / elichikaWhiteReference, 0.0, 1.0);",
        f"    highp vec3 elichikaStockRgb = {base};",
        "    highp float elichikaStockPeak = max(elichikaStockRgb.r, max(elichikaStockRgb.g, elichikaStockRgb.b));",
        f"    highp float elichikaHighlight = smoothstep({knee_start}, {knee_end}, elichikaStockPeak);",
        f"    highp float elichikaStrength = {_STOCK_COLOR_DARKENING} * (1.0 - {_STOCK_COLOR_HIGHLIGHT_PROTECTION} * elichikaHighlight);",
        "    highp vec3 elichikaShadedRgb = elichikaStockRgb * (vec3(1.0) - elichikaStrength * elichikaDeficit);",
    ]


def _diffuse_source(tint, lights, limit_to_source_tint, *, balanced=False, stock_ambient=None):
    base = tint["base"].decode("ascii")
    precision = "highp" if balanced else "mediump"
    lines = ["    highp vec3 elichikaN = elichikaPerformerWorldNormal;",
             "    elichikaN *= inversesqrt(max(dot(elichikaN, elichikaN), 1.0e-12));",
             f"    {precision} vec3 elichikaDiffuse = vec3(0.0);"]
    for direction, rgb in lights:
        lines.append(f"    elichikaDiffuse += {_vector3(rgb)} * max(dot(elichikaN, {_vector3(direction)}), 0.0);")
    if stock_ambient is not None:
        lines.extend(_stock_color_source(base, lights, stock_ambient))
        shade = f"    {base} = elichikaShadedRgb;\n".encode("ascii")
        # Native tint and the subsequent rim and emission use the stage-lit RGB.
        return "\n".join(lines).encode("ascii") + b"\n" + shade + tint.group()
    diffuse = "elichikaDiffuse"
    if balanced:
        lines.extend(_balanced_source(lights))
        diffuse = "((elichikaDiffuse - elichikaMean) * elichikaScale)"
    elif limit_to_source_tint:
        lines.append("    mediump vec3 elichikaHeadroom = max(_TintColor.a * (vec3(1.0) - _TintColor.rgb), vec3(0.0));")
        diffuse = "min(elichikaDiffuse, elichikaHeadroom)"
    lines.append(f"    {precision} vec3 elichikaAdded = {base} * {diffuse};")
    # Preserve the original tint and subsequent rim/emission operations verbatim.
    return ("\n".join(lines).encode("ascii") + b"\n" + tint.group()
            + f"    {base} += elichikaAdded;\n".encode("ascii"))


def _rewrite_blob(raw, lights, *, limit_to_source_tint, balanced=False, stock_ambient=None):
    if len(raw) < _DWORD.size:
        raise ValueError("The performer shader program directory is truncated.")
    count, = _DWORD.unpack_from(raw)
    directory_end = _DWORD.size + count * _ENTRY.size
    if count != 16 or directory_end > len(raw):
        raise ValueError("The performer shader does not contain the pinned eight native GLES pairs.")
    entries = tuple(_ENTRY.iter_unpack(raw[_DWORD.size:directory_end]))
    output = bytearray(raw[:directory_end])
    cursor = directory_end
    active, empty = set(), set()
    for index, (offset, length) in sorted(enumerate(entries), key=lambda entry: entry[1][0]):
        if offset < cursor or length <= 0 or offset + length > len(raw) or offset % 4 or length % 4:
            raise ValueError("The performer shader has invalid program bounds.")
        output.extend(raw[cursor:offset])
        program, features, changed = _program_source(raw[offset:offset + length], lights,
                                                     limit_to_source_tint=limit_to_source_tint, balanced=balanced,
                                                     stock_ambient=stock_ambient)
        target = active if changed else empty
        if features in target:
            raise ValueError("The performer shader repeats a native feature variant.")
        target.add(features)
        _ENTRY.pack_into(output, _DWORD.size + index * _ENTRY.size, len(output), len(program))
        output.extend(program)
        cursor = offset + length
    output.extend(raw[cursor:])
    if active != empty or active != _FEATURE_SETS or len(output) > _MAX_BLOB_BYTES:
        raise ValueError("The performer shader feature combinations are incomplete.")
    return bytes(output), len(active)


def directional_identity(identity, *, balanced=False, stock_color=False):
    if stock_color and not balanced:
        raise ValueError("Stock-color lighting needs the versioned balanced performer shader identity.")
    if balanced and isinstance(identity, str):
        identity += ("_tone" if stock_color else "") + _BALANCED_SUFFIX
    if not isinstance(identity, str) or not _STAGE_NAME.fullmatch(identity):
        raise ValueError("Choose a unique performer shader identity.")
    if stock_color and len(_MEMBER_PREFIX + identity) >= 64:
        raise ValueError("The stock-color shader name exceeds the native renderer's 63-character limit.")
    return identity


def _names(identity, *, balanced=False, stock_color=False):
    wrapper = _MEMBER_PREFIX + directional_identity(identity, balanced=balanced, stock_color=stock_color)
    return wrapper, "Hidden/" + wrapper + "/Main"


def member_directional_shader(shader, profile, identity, *, balanced=False, stock_color=False):
    """Return a new Hidden Main tree and receipt. The original object stays untouched.

    Bind the corresponding wrapper to the chosen member materials. A native
    Stock-color lighting embeds source ambient, leaving native MemberAmbient
    available for artistic tint.
    """
    wrapper_name, main_name = _names(identity, balanced=balanced, stock_color=stock_color)
    lights = directional_lights(profile)
    if not lights:
        raise ValueError("The source stage has no active performer directional light.")
    stock_ambient = None
    if stock_color:
        from sifac_member_lighting import performer_tint

        tint = performer_tint(profile)
        stock_ambient = tuple(tint[channel] for channel in "rgb") if tint is not None else (1., 1., 1.)
    tree = shader.read_typetree(check_read=True)
    parsed = tree["m_ParsedForm"]
    if (int(shader.assets_file.target_platform) != 13 or tuple(shader.version[:2]) != (2018, 4)
            or parsed["m_Name"] != _MAIN or tree["platforms"] != [9] or tree["offsets"] != [0]
            or tree["compressedLengths"] != [len(tree["compressedBlob"])]
            or len(tree["decompressedLengths"]) != 1 or not 0 < tree["decompressedLengths"][0] <= _MAX_BLOB_BYTES):
        raise ValueError("Choose the compatible Unity 2018.4 Android Hidden AS/Member Main shader.")
    original = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
    updated, variants = _rewrite_blob(original, lights, balanced=balanced, stock_ambient=stock_ambient,
                                      limit_to_source_tint=any(row["kind"] == "ambient" for row in profile["records"]))
    packed = CompressionHelper.compress_lz4(updated)
    tree.update(m_Name=main_name, compressedBlob=packed, compressedLengths=[len(packed)],
                decompressedLengths=[len(updated)])
    parsed["m_Name"] = main_name
    receipt = {"wrapper": wrapper_name, "main": main_name, "variants": variants,
               "worldLights": [{"direction": direction, "rgb": rgb} for direction, rgb in lights]}
    if stock_color:
        receipt["stockColorDirectional"] = {"version": 2, "maximumDarkening": _STOCK_COLOR_DARKENING,
                                            "highlightProtection": _STOCK_COLOR_HIGHLIGHT_PROTECTION,
                                            "highlightKnee": _STOCK_COLOR_HIGHLIGHT_KNEE,
                                            "totalDirectionalRgb": _light_energy(lights), "stageAmbientRgb": stock_ambient}
    elif balanced:
        mean, positive = _balanced_limits(lights)
        receipt["balancedDirectional"] = {"meanLambert": _BALANCED_MEAN, "meanRgb": mean, "positiveBoundRgb": positive,
                                          "scaleCap": _BALANCED_SCALE_CAP, "positiveHeadroomFraction": _BALANCED_HEADROOM}
    return tree, receipt


def member_directional_wrapper(shader, identity, *, main_file_id, main_path_id, balanced=False, stock_color=False):
    """Return a private wrapper with its Main UsePass and dependency replaced."""
    wrapper_name, main_name = _names(identity, balanced=balanced, stock_color=stock_color)
    tree = shader.read_typetree(check_read=True)
    parsed = tree["m_ParsedForm"]
    passes = [render_pass for subshader in parsed["m_SubShaders"] for render_pass in subshader["m_Passes"]]
    main_dependencies = [pointer for pointer in tree["m_Dependencies"] if pointer["m_PathID"] == _MAIN_PATH_ID]
    if (int(shader.assets_file.target_platform) != 13 or tuple(shader.version[:2]) != (2018, 4)
            or parsed["m_Name"] != _MEMBER or tuple(p["m_UseName"] for p in passes) != (_MAIN + "/MAIN", *_OTHER_PASSES)
            or len(main_dependencies) != 1 or main_file_id < 0 or not main_path_id):
        raise ValueError("Choose the original Unity 2018.4 Android AS/Member wrapper and a valid Main dependency.")
    tree["m_Name"] = parsed["m_Name"] = wrapper_name
    passes[0]["m_UseName"] = main_name + "/MAIN"
    main_dependencies[0].update(m_FileID=main_file_id, m_PathID=main_path_id)
    return tree


def bind_member_directional_shaders(member_asset, wrapper_shader, main_shader, profile, identity, *, balanced=False,
                                    stock_color=False):
    """Embed matched local shaders into a private copy of the native member asset.

    The caller supplies a song-scoped model CAB and keeps the original model's
    dependency closure in the asset catalog. The source shader objects are read
    only. Only materials using the original AS/Member wrapper are rebound.
    """
    if (int(member_asset.target_platform) != 13 or tuple(member_asset.version[:2]) != (2018, 4)
            or member_asset.header.version != main_shader.assets_file.header.version
            or main_shader.serialized_type.old_type_hash != wrapper_shader.serialized_type.old_type_hash):
        raise ValueError("Choose a Unity 2018.4 Android member model with the matching Shader object layout.")
    bundle = _asset_bundle(member_asset)
    bundle_tree = bundle.read_typetree(check_read=True)
    preload = bundle_tree["m_PreloadTable"]
    containers = [entry for _, entry in bundle_tree["m_Container"]]
    if not containers or any(entry["preloadIndex"] != 0 or entry["preloadSize"] != len(preload) for entry in containers):
        raise ValueError("The member bundle does not preload all objects with its character prefab.")
    if bundle_tree["m_MainAsset"]["asset"]["m_PathID"]:
        raise ValueError("The member bundle uses an unsupported main asset preload range.")

    externals = list(member_asset.externals)
    wrapper_cab = wrapper_shader.assets_file.name.casefold()
    original_wrappers = [index for index, ext in enumerate(externals, 1) if ext.name.casefold() == wrapper_cab]
    if len(original_wrappers) != 1:
        raise ValueError("The member bundle must reference the original member wrapper once.")
    stock_file_id = original_wrappers[0]
    materials = []
    stock_pointer = {"m_FileID": stock_file_id, "m_PathID": wrapper_shader.path_id}
    first_id = max(member_asset.objects) + 1
    if first_id >= (1 << 63) - 1:
        raise ValueError("The member model has no free path IDs for the private shaders.")
    main_id, wrapper_id = first_id, first_id + 1
    wrapper_pointer = {"m_FileID": 0, "m_PathID": wrapper_id}
    for material in member_asset.objects.values():
        if material.type.name == "Material":
            tree = material.read_typetree(check_read=True)
            if tree["m_Shader"] == stock_pointer:
                tree["m_Shader"] = wrapper_pointer
                materials.append((material, tree))
    if not materials:
        raise ValueError("The member prefab has no material using this stock AS/Member wrapper.")

    main_tree, receipt = member_directional_shader(main_shader, profile, identity, balanced=balanced,
                                                   stock_color=stock_color)
    wrapper_tree = member_directional_wrapper(wrapper_shader, identity, main_file_id=0, main_path_id=main_id,
                                              balanced=balanced, stock_color=stock_color)
    if main_tree["m_Dependencies"] or any(tree["m_NonModifiableTextures"] for tree in (main_tree, wrapper_tree)):
        raise ValueError("The native member shader contains an unexpected texture or Main dependency.")
    old_wrapper_external = wrapper_shader.assets_file.externals
    for pointer in wrapper_tree["m_Dependencies"]:
        if pointer["m_PathID"] == main_id and pointer["m_FileID"] == 0:
            continue
        source_id = pointer["m_FileID"]
        if not 0 <= source_id <= len(old_wrapper_external):
            raise ValueError("The native member wrapper has an invalid shader dependency.")
        pointer["m_FileID"] = (_retain_external(externals, old_wrapper_external[source_id - 1])
                               if source_id else stock_file_id)

    stock_shader_bundle = _asset_bundle(wrapper_shader.assets_file)
    stock_bundles = set(stock_shader_bundle.read_typetree(check_read=True)["m_Dependencies"])
    if stock_bundles != _OTHER_BUNDLES | {"_asmembermain.shader.unity3d"}:
        raise ValueError("The original member shader bundle has a different render pass closure.")
    for name in sorted(_OTHER_BUNDLES - set(bundle_tree["m_Dependencies"])):
        bundle_tree["m_Dependencies"].append(name)
    shader_preload = [*wrapper_tree["m_Dependencies"], wrapper_pointer]
    new_preload = [pointer for pointer in shader_preload if pointer not in preload]
    bundle_tree["m_PreloadTable"] = [*new_preload, *preload]
    for item in containers:
        item["preloadSize"] += len(new_preload)

    member_asset.externals[:] = externals
    shader_type = len(member_asset.types)
    member_asset.types.append(main_shader.serialized_type)
    _append(member_asset, main_shader, main_id, main_tree, shader_type)
    _append(member_asset, wrapper_shader, wrapper_id, wrapper_tree, shader_type)
    for material, tree in materials:
        material.save_typetree(tree)
    bundle.save_typetree(bundle_tree)
    return {**receipt, "mainPathId": main_id, "wrapperPathId": wrapper_id,
            "materials": [tree["m_Name"] for _, tree in materials]}


def _asset_bundle(asset):
    bundles = [obj for obj in asset.objects.values() if obj.type.name == "AssetBundle"]
    if len(bundles) != 1:
        raise ValueError("Choose one native Unity AssetBundle.")
    return bundles[0]


def _retain_external(externals, item):
    matches = [index for index, ext in enumerate(externals, 1) if ext.name.casefold() == item.name.casefold()]
    if len(matches) > 1:
        raise ValueError("The member bundle repeats a render pass dependency.")
    if matches:
        return matches[0]
    externals.append(copy(item))
    return len(externals)
