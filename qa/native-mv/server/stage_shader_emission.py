"""Author independent emission using a compatible Android Unity Stage shader ABI."""

import math
from io import BytesIO
from struct import Struct

from PIL import Image
from UnityPy.enums import ShaderGpuProgramType, TextureFormat
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.export.Texture2DConverter import image_to_texture2d
from UnityPy.files.ObjectReader import ObjectReader
from UnityPy.helpers import CompressionHelper, TypeTreeHelper
from UnityPy.streams import EndianBinaryReader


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


def _vector3(values):
    if len(values) != 3 or not all(math.isfinite(value) and abs(value) <= 100_000 for value in values):
        raise ValueError("A native stage light has invalid vector coordinates.")
    return "vec3(" + ", ".join(f"{float(value):.9e}" for value in values) + ")"


def stage_light_source(records, spotlight=b""):
    """Emit the stage group's primary directional and distance-faded point terms."""
    ambient, directionals, points = [], [], []
    for record in records:
        light = record.get("light")
        if not light or not light["groupMask"] & 1:
            continue
        tint = [channel * light["color"][3] / (255 * 255) for channel in light["color"][:3]]
        tag = light["kind"]
        if tag == "ambient":
            ambient.append(tint)
        elif tag == "directional":
            directionals.append((light["direction"], tint))
        elif tag == "point":
            points.append((light, tint))
        else:
            raise ValueError("A stage light uses an unsupported native lighting mode.")
    if len(ambient) != 1 or len(directionals) > 3 or len(points) > 2 or not (directionals or points):
        raise ValueError("The source needs one stage ambient and a compatible stage light group.")

    lines = ["    vec3 stageN = normalize(stageNormal);",
             "    vec3 stageV = normalize(stageEye);",
             f"    vec3 stageDiffuseLight = {_vector3(ambient[0])};",
             "    vec3 stageSpecularLight = vec3(0.0);"]
    for (x, y, z), color in directionals:
        lines.extend(["    {", f"        vec3 L = -normalize({_vector3((x, y, -z))});",
                      f"        vec3 C = {_vector3(color)};", "        float D = max(dot(stageN, L), 0.0);",
                      "        stageDiffuseLight += C * D;",
                      "        stageSpecularLight += C * D * pow(max(0.0001, dot(stageN, normalize(stageV + L))), _AmbientColor.a);",
                      "    }"])
    for light, color in points:
        x, y, z = light["position"]
        near, far, power = light["rangeMin"], light["rangeMax"], light["attenuation"]
        if not 0 <= near < far <= 100_000 or not 0 < power <= 64:
            raise ValueError("A source stage point light has unsupported distance attenuation.")
        denominator = 1 - (near / far) ** power
        if denominator < 1e-9:
            raise ValueError("A source stage point light has an unresolved falloff range.")
        lines.extend(["    {", f"        vec3 delta = {_vector3((x, y, -z))} - vs_TEXCOORD2;",
                      "        float dist = length(delta);",
                      "        vec3 L = delta / max(dist, 0.0001);",
                      f"        float distancePower = pow(clamp(dist / {float(far):.9e}, 0.0, 1.0), {float(power):.9e});",
                      f"        float fade = clamp((1.0 - distancePower) / {float(denominator):.9e}, 0.0, 1.0);",
                      f"        vec3 C = {_vector3(color)} * fade;",
                      "        float D = dot(stageN, L);",
                      "        stageDiffuseLight += C * max(D, 0.0);",
                      "        stageSpecularLight += C * D * pow(max(0.0001, dot(stageN, normalize(stageV + L))), _AmbientColor.a);",
                      "    }"])
    lines.extend(["    vec3 stageSpecular = max(stageSpecularLight * _AmbientColor.rgb * texture(_EmissiveTex, vs_TEXCOORD0.xy).rgb, vec3(0.0));",
                  "    SV_Target0.xyz = SV_Target0.xyz * clamp(stageDiffuseLight, 0.0, 1.0) + stageSpecular;"])
    if spotlight:
        lines.append(spotlight.decode("ascii"))
    return ("\n".join(lines) + "\n").encode("ascii")


def stage_fog_source(fog):
    """Compile the common SIFAC stage material's distance-fog calculation."""
    if fog is None:
        return b""
    near, far, density = (fog.get(field) for field in ("near", "far", "intensity"))
    if not all(type(value) in (int, float) and math.isfinite(value) for value in (near, far, density)):
        raise ValueError("A source stage fog record has invalid distances or density.")
    if density == 0:
        return b""
    if not 0 <= near < far or not 0 < density <= 1:
        raise ValueError("A source stage fog record has an unsupported range or density.")

    colors = []
    for field in ("nearColor", "farColor"):
        rgba = fog.get(field)
        if not isinstance(rgba, (list, tuple)) or len(rgba) != 4 or any(
            type(channel) is not int or not 0 <= channel <= 255 for channel in rgba
        ):
            raise ValueError("A source stage fog record has invalid color bytes.")
        colors.append(_vector3([channel / 255 for channel in rgba[:3]]))

    near_rgb, far_rgb = colors
    return (f"    highp float stageFogRamp = clamp((length(stageEye) - {near:.9e})"
            f" / {far - near:.9e}, 0.0, 1.0);\n"
            f"    highp float stageFogWeight = stageFogRamp * {density:.9e};\n"
            f"    highp vec3 stageFogColor = mix({near_rgb}, {far_rgb}, stageFogWeight);\n"
            "    SV_Target0.rgb = mix(SV_Target0.rgb, stageFogColor, stageFogWeight);\n").encode("ascii")


def _emission_subprogram(raw, lighting=None, fog=b"", spotlight=None):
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
        if spotlight is not None:
            vertex_declarations, vertex_sample, fragment_declarations, _ = spotlight
            anchor = b"void main()"
            body = b"void main()\n{\n"
            if vertex.count(body) != 1 or fragment.count(anchor) != 1:
                raise ValueError("The Stage shader has an incompatible spotlight program layout.")
            vertex = vertex.replace(body, vertex_declarations + body + vertex_sample)
            fragment = fragment.replace(anchor, fragment_declarations + anchor)
        effect = _REFLECTION_COLOR + (lighting or b"") + effect + fog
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


def _rewrite_blob(raw, lighting=None, fog=b"", spotlight=None):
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
        program = _emission_subprogram(original, lighting, fog, spotlight)
        _ENTRY.pack_into(output, _DWORD.size + index * _ENTRY.size, len(output), len(program))
        output.extend(program)
        changed += program != original
        cursor = offset + length
    output.extend(raw[cursor:])
    if not changed or len(output) > _MAX_BLOB_BYTES:
        raise ValueError("The Stage shader has no compatible independent emission variants.")
    return bytes(output), changed


def independent_stage_emission(shader, *, lights=None, fog=None, spotlight_surface=None):
    """Return a new local Shader tree that adds linear RGB emission.

    Bind materials using the emissive keyword and an explicit black
    _EmissiveTex so the stock texture-weighted term contributes zero. The
    additive term is driven by _EmissiveColor RGB and _EmissiveIntensity.
    The scene writer must resolve any external fallback shader pointers.
    """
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
    spotlight = None
    if spotlight_surface is not None:
        from stage_spotlight_surface import CLOCK_PROPERTY, DATA_PROPERTY, spotlight_program

        if lights is None:
            raise ValueError("Moving stage spotlights need the source light group.")
        spotlight = spotlight_program(spotlight_surface)
        props = parsed["m_PropInfo"]["m_Props"]
        donors = {prop["m_Name"]: prop for prop in props}
        props.extend([
            {**donors["_EmissiveColor"], "m_Name": CLOCK_PROPERTY, "m_Description": CLOCK_PROPERTY,
             "m_Type": 1, "m_Attributes": [], "m_Flags": 0,
             **{f"m_DefValue[{i}]": 0. for i in range(4)}},
            {**donors["_MainTex"], "m_Name": DATA_PROPERTY, "m_Description": DATA_PROPERTY,
             "m_Attributes": [], "m_Flags": 0},
        ])
    lighting = stage_light_source(lights, spotlight[3] if spotlight else b"") if lights is not None else None
    updated, count = _rewrite_blob(blob, lighting, stage_fog_source(fog), spotlight)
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
                        lights=None, specular=None, specular_textures=None, fog=None, spotlight_surface=None):
    """Bind a local shader and mask to the supplied imported material objects."""
    if not emission_by_name:
        return 0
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
    spotlight_texture = None
    if spotlight_surface is not None:
        from stage_spotlight_surface import CLOCK_PROPERTY, DATA_PROPERTY
        from stage_trajectory_texture import append_trajectory_texture

        spotlight_texture = append_trajectory_texture(tex, spotlight_surface["samples"], name="SIFACSpotlightData")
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
            if not 0 < image.width <= 2048 or not 0 < image.height <= 2048:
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
        if spotlight_texture is not None:
            colors[CLOCK_PROPERTY] = dict.fromkeys("rgba", 0.)
            envs[DATA_PROPERTY] = {"m_Texture": {"m_FileID": 0, "m_PathID": spotlight_texture.path_id},
                                   "m_Scale": {"x": 1., "y": 1.}, "m_Offset": {"x": 0., "y": 0.}}
        specular_color, specular_texture = specular.get(name, ((0., 0., 0., 1.), None))
        envs["_EmissiveTex"]["m_Texture"] = {"m_FileID": 0, "m_PathID": texture_ids[specular_texture]}
        if lights is not None:
            if (len(specular_color) != 4 or not all(math.isfinite(value) and 0 <= value <= 1000 for value in specular_color)):
                raise ValueError("A stage specular constant is outside the supported range.")
            colors["_AmbientColor"] = dict(zip("rgba", specular_color))
        floats = dict(saved["m_Floats"])
        floats.update(_THIRD_TEX_MODE=2., _EmissiveIntensity=10.)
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

    shader, programs = independent_stage_emission(template, lights=lights, fog=fog,
                                                   spotlight_surface=spotlight_surface)
    if shader["m_NonModifiableTextures"] or any(ref["m_FileID"] != 0 for ref in shader["m_Dependencies"]):
        raise ValueError("The local emission shader contains unsupported external dependencies.")
    shader["m_Dependencies"] = [{**ref, "m_FileID": file_id} for ref in shader["m_Dependencies"]]
    for texture_id, label, width, height, pixels in textures:
        tree = _current_tree(tex)
        tree.update(m_Name=label, m_Width=width, m_Height=height, m_MipCount=1, m_CompleteImageSize=len(pixels),
                    m_TextureFormat=4, m_StreamingMipmaps=False, m_ColorSpace=1)
        tree["image data"] = pixels
        tree["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
        _append(shared_file, tex, texture_id, tree, tex.type_id)
    shared_file.types.append(template.serialized_type)
    _append(shared_file, template, shader_id, shader, len(shared_file.types) - 1)
    for material, tree in updates:
        material.save_typetree(tree)
    return programs
