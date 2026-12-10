"""Build isolated Android MainProp GLES variants with source stage lighting."""

import math
import re
from dataclasses import dataclass
from hashlib import sha256

from UnityPy.enums import ShaderGpuProgramType
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from member_shader_directional import (
    _BALANCED_HEADROOM,
    _BALANCED_MEAN,
    _BALANCED_SCALE_CAP,
    _FRAGMENT,
    _MAIN_HEADER,
    _TINT,
    _WORLD_NORMAL,
    _WORLD_TO_OBJECT,
    _balanced_limits,
    _diffuse_source,
    directional_lights,
)
from stage_shader_emission import _DWORD, _ENTRY, _MAX_BLOB_BYTES, _replace_program_code, _vector3


_STOCK_NAME = "Hidden/AS/Member/MainProp"
_STOCK_CAB = "cab-6f2ba7953ee831c778dc7d991c1bcdfa"
_STOCK_PATH_ID = -9158263241803858324
_STOCK_PROGRAMS_SHA = "6640baf085104c536b093374a264f5b80d5da9fa44f6551217b918f67ebbd5c8"
_NAME = re.compile(r"Hidden/Elichika/MemberProp/[A-Za-z0-9][A-Za-z0-9_-]{0,63}/Main")
_FEATURES = ("_UV2ANGLE_ON", "_EMISSIVE_ON", "_MATCAP_ON")
_FEATURE_SETS = {frozenset(k for i, k in enumerate(_FEATURES) if mask & (1 << i)) for mask in range(8)}
_WORLD_POSITION = re.compile(rb"    (u_xlat[01]) = \1 \+ hlslcc_mtx4x4unity_ObjectToWorld\[3\];\n")
_MAIN_SAMPLE = re.compile(rb"    (u_xlat16_\d+) = texture\(_MainTex, vs_TEXCOORD0\.xy, vs_TEXCOORD0\.w\);\n")
_FRAGMENT_END = b"    return;\n}"
_UV_INPUT = b"in highp vec2 in_TEXCOORD0;"
_UV_PASSTHROUGH = b"    vs_TEXCOORD0.xy = in_TEXCOORD0.xy;\n"


@dataclass(frozen=True)
class PropFurSource:
    """Source shell inputs in the Unity world basis and source sampler units."""

    length: float
    gravity: tuple[float, float, float]
    tiling: float
    threshold: tuple[float, float]
    shell_count: int = 41
    uv_stride: float = 8.0

    def __post_init__(self):
        values = (self.length, *self.gravity, self.tiling, *self.threshold, self.uv_stride)
        if (len(self.gravity) != 3 or len(self.threshold) != 2
                or not all(type(value) in (int, float) and math.isfinite(value) for value in values)
                or self.length <= 0.0 or self.tiling <= 0.0
                or not 0.0 <= self.threshold[0] <= self.threshold[1] <= 1.0
                or type(self.shell_count) is not int or self.shell_count < 2
                or self.uv_stride <= 0 or math.frexp(self.uv_stride)[0] != 0.5):
            raise ValueError("The source prop fur shell controls are invalid.")


def _surface_lighting(tint, lights, subsurface_rgb):
    base = tint["base"].decode("ascii")
    lines = [
        "    highp vec3 elichikaN = normalize(elichikaPerformerWorldNormal);",
        # The material tint carries the stage's authored ambient.
        "    highp vec3 elichikaPropLight = _TintColor.rgb;",
        "    highp vec2 elichikaTexel = 1.0 / vec2(textureSize(_RimlightTex, 0));",
    ]
    for index, (direction, rgb) in enumerate(lights):
        lines.extend((
            f"    highp float elichikaCelX{index} = clamp(dot(elichikaN, {_vector3(direction)}),"
            " 0.5 * elichikaTexel.x, 1.0 - 0.5 * elichikaTexel.x);",
            f"    elichikaPropLight += {_vector3(rgb)} * textureLod(_RimlightTex,"
            f" vec2(elichikaCelX{index}, 0.5 * elichikaTexel.y), 0.0).g;",
        ))
    subsurface = _vector3(tuple(2 * value - 1 for value in subsurface_rgb))
    lines.extend((
        "    elichikaPropLight = clamp(elichikaPropLight, 0.0, 1.0);",
        f"    {base} *= elichikaPropLight * (1.0 + {subsurface} * (1.0 - elichikaPropLight));",
    ))
    return ("\n".join(lines) + "\n").encode("ascii")


def _with_fur(vertex, fragment, fur):
    positions, samples = list(_WORLD_POSITION.finditer(vertex)), list(_MAIN_SAMPLE.finditer(fragment))
    if (len(positions) != 1 or len(samples) != 1 or fragment.count(_FRAGMENT_END) != 1
            or vertex.count(_UV_INPUT) != 1 or vertex.count(_UV_PASSTHROUGH) != 1
            or vertex.count(b"in_TEXCOORD0") != 2
            or b"sampler2D _RimlightTex;" not in fragment):
        raise ValueError("The source prop fur needs the native world position, UV and texture inputs.")
    position, sample = positions[0], samples[0]
    gravity = _vector3(fur.gravity)
    extrusion = (f"    highp vec3 elichikaFurNormal = normalize({_WORLD_NORMAL.decode()} + elichikaShell * {gravity});\n"
                 f"    {position[1].decode()}.xyz += elichikaFurNormal * ({fur.length:.9e} * elichikaShell);\n").encode()
    vertex = vertex[:position.end()] + extrusion + vertex[position.end():]
    # The native combiner can repurpose vertex alpha. Recover the original UV
    # from the centered UV band before either native or fur texture sampling.
    stride = fur.uv_stride
    unpack = (f"    highp float elichikaLayer = floor((in_TEXCOORD0.x + {0.5 * stride:.9e}) / {stride:.9e});\n"
              f"    highp vec2 elichikaUV = vec2(in_TEXCOORD0.x - elichikaLayer * {stride:.9e}, in_TEXCOORD0.y);\n"
              f"    elichikaShell = elichikaLayer / {fur.shell_count - 1:.9e};\n").encode()
    vertex = vertex.replace(_MAIN_HEADER, b"out highp float elichikaShell;\n" + _MAIN_HEADER + unpack)
    vertex = vertex.replace(_UV_PASSTHROUGH, b"    vs_TEXCOORD0.xy = elichikaUV;\n")

    low, high = fur.threshold
    alpha = (f"    mediump vec4 elichikaFurNoise = texture(_RimlightTex, vs_TEXCOORD0.xy * {fur.tiling:.9e});\n"
             f"    if (elichikaFurNoise.r < mix({low:.9e}, {high:.9e}, elichikaShell)) discard;\n"
             f"    highp float elichikaFurAlpha = clamp(elichikaFurNoise.a * {sample[1].decode()}.a - elichikaShell, 0.0, 1.0);\n"
             "    if (elichikaFurAlpha <= 0.0) discard;\n").encode()
    fragment = fragment[:sample.end()] + alpha + fragment[sample.end():]
    fragment = fragment.replace(_FRAGMENT_END, b"    SV_Target0.a = elichikaFurAlpha;\n" + _FRAGMENT_END)
    fragment = fragment.replace(_MAIN_HEADER, b"in highp float elichikaShell;\n" + _MAIN_HEADER)
    return vertex, fragment


def _rewrite_source(source, lights, fur, subsurface_rgb=None):
    vertex, separator, fragment = source.partition(_FRAGMENT)
    tints = list(_TINT.finditer(fragment))
    if (not separator or vertex.count(_MAIN_HEADER) != 1 or fragment.count(_MAIN_HEADER) != 1
            or b"in highp vec3 in_NORMAL0;" not in vertex or _WORLD_TO_OBJECT + b"[4];" not in vertex
            or b"_AmbientColor.www" not in fragment or b"_RimglightIntensity" not in fragment
            or _WORLD_NORMAL in source or len(tints) != 1):
        raise ValueError("The prop shader does not have the expected native pre-rim lighting calculation.")
    tint = tints[0]

    vertex_entry = (b"out highp vec3 " + _WORLD_NORMAL + b";\n" + _MAIN_HEADER
                    + b"    " + _WORLD_NORMAL + b" = transpose(mat3(" + _WORLD_TO_OBJECT + b"[0].xyz, "
                    + _WORLD_TO_OBJECT + b"[1].xyz, " + _WORLD_TO_OBJECT + b"[2].xyz)) * in_NORMAL0;\n")
    vertex = vertex.replace(_MAIN_HEADER, vertex_entry)
    if subsurface_rgb is not None:
        if b"sampler2D _RimlightTex;" not in fragment:
            raise ValueError("The authored prop cel ramp needs the native rim sampler.")
        shading = _surface_lighting(tint, lights, subsurface_rgb)
    else:
        shading = _diffuse_source(tint, lights, True, balanced=True)
    fragment = fragment[:tint.start()] + shading + fragment[tint.end():]
    fragment = fragment.replace(_MAIN_HEADER, b"in highp vec3 " + _WORLD_NORMAL + b";\n" + _MAIN_HEADER)
    if fur is not None:
        vertex, fragment = _with_fur(vertex, fragment, fur)
    return vertex + separator + fragment


def _rewrite_blob(raw, lights, fur, subsurface_rgb=None):
    if len(raw) < _DWORD.size:
        raise ValueError("The MainProp shader program directory is truncated.")
    count, = _DWORD.unpack_from(raw)
    directory_end = _DWORD.size + count * _ENTRY.size
    if count != 16 or directory_end > len(raw):
        raise ValueError("The MainProp shader needs eight native GLES program pairs.")
    entries = tuple(_ENTRY.iter_unpack(raw[_DWORD.size:directory_end]))
    output = bytearray(raw[:directory_end])
    cursor = directory_end
    active, empty = set(), set()
    for index, (offset, length) in sorted(enumerate(entries), key=lambda row: row[1][0]):
        if offset < cursor or length <= 0 or offset + length > len(raw) or offset % 4 or length % 4:
            raise ValueError("The MainProp shader has invalid program bounds.")
        output.extend(raw[cursor:offset])
        program = raw[offset:offset + length]
        reader = EndianBinaryReader(program, endian="<")
        variant = ShaderSubProgram(reader)
        features = frozenset(variant.m_Keywords)
        found = active if variant.m_ProgramCode else empty
        if (variant.m_ProgramType != ShaderGpuProgramType.kShaderGpuProgramGLES3
                or features in found or features not in _FEATURE_SETS):
            raise ValueError("The MainProp shader repeats or uses an unknown native GLES feature variant.")
        found.add(features)
        if variant.m_ProgramCode:
            code = _rewrite_source(variant.m_ProgramCode, lights, fur, subsurface_rgb)
            program = _replace_program_code(program, reader, variant, code)
        _ENTRY.pack_into(output, _DWORD.size + index * _ENTRY.size, len(output), len(program))
        output.extend(program)
        cursor = offset + length
    output.extend(raw[cursor:])
    if active != empty or active != _FEATURE_SETS or len(output) > _MAX_BLOB_BYTES:
        raise ValueError("The MainProp shader feature combinations are incomplete.")
    return bytes(output)


def prop_main_shader(shader, profile, name, *, fur=None, subsurface_rgb=None):
    """Return a private MainProp shader tree and receipt for the caller's wrapper.

    Fur materials pack the shell in TEXCOORD0.x and supply linear repeated noise
    in _RimlightTex. They use transparent Main blending and disable the native
    rim and unmodified auxiliary passes in the caller's binding.
    """
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("Choose a unique private MainProp shader name.")
    if fur is not None and not isinstance(fur, PropFurSource):
        raise ValueError("Choose verified source fur shell controls.")
    if subsurface_rgb is not None and (len(subsurface_rgb) != 3 or not all(
            type(value) in (int, float) and 0.0 <= value <= 1.0 for value in subsurface_rgb)):
        raise ValueError("Choose normalized RGB from the authored subsurface texture.")
    lights = directional_lights(profile)
    if not lights:
        raise ValueError("The source stage has no active performer directional light.")
    tree = shader.read_typetree(check_read=True)
    parsed = tree["m_ParsedForm"]
    if (int(shader.assets_file.target_platform) != 13 or tuple(shader.version[:2]) != (2018, 4)
            or shader.path_id != _STOCK_PATH_ID or shader.assets_file.name.lower() != _STOCK_CAB
            or parsed["m_Name"] != _STOCK_NAME or tree["platforms"] != [9] or tree["offsets"] != [0]
            or tree["compressedLengths"] != [len(tree["compressedBlob"])]
            or len(tree["decompressedLengths"]) != 1 or not 0 < tree["decompressedLengths"][0] <= _MAX_BLOB_BYTES):
        raise ValueError("Choose the pinned Unity 2018.4 Android MainProp shader.")
    original = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
    if sha256(original).hexdigest() != _STOCK_PROGRAMS_SHA:
        raise ValueError("The MainProp shader native programs differ from the pinned stock template.")
    updated = _rewrite_blob(original, lights, fur, subsurface_rgb)
    compressed = CompressionHelper.compress_lz4(updated)
    tree.update(m_Name=name, compressedBlob=compressed, compressedLengths=[len(compressed)],
                decompressedLengths=[len(updated)])
    parsed["m_Name"] = name
    receipt = {"main": name, "variants": len(_FEATURE_SETS), "stockProgramsSha256": _STOCK_PROGRAMS_SHA,
               "worldLights": [{"direction": direction, "rgb": rgb} for direction, rgb in lights]}
    if subsurface_rgb is None:
        mean, positive = _balanced_limits(lights)
        receipt["balancedDirectional"] = {"meanLambert": _BALANCED_MEAN, "meanRgb": mean, "positiveBoundRgb": positive,
                                          "scaleCap": _BALANCED_SCALE_CAP, "positiveHeadroomFraction": _BALANCED_HEADROOM}
    else:
        receipt["sourceSubsurfaceRgb"] = subsurface_rgb
        receipt["sourceCelSampler"] = "_RimlightTex.g"
    if fur is not None:
        receipt["fur"] = {"shellAttribute": "TEXCOORD0.x", "shellCount": fur.shell_count, "uvStride": fur.uv_stride,
                          "noiseSampler": "_RimlightTex", "length": fur.length, "gravity": fur.gravity,
                          "tiling": fur.tiling, "threshold": fur.threshold}
    return tree, receipt
