"""Apply source monitor and particle point samples to an imported Android stage."""

from argparse import ArgumentParser
from collections.abc import Iterable
from hashlib import sha256
import json
from pathlib import Path

import UnityPy
from UnityPy.enums import ShaderGpuProgramType
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_shader_emission import _DWORD, _ENTRY, _replace_program_code


_FRAGMENT = b"#ifdef FRAGMENT\n"
_UV = b"vec2(fract(screenUv.x), clamp(screenUv.y, 0.0, 1.0))"
_PARTICLE = b"texture(_MainTex, mix(rect.xy, rect.zw, uv))"
_SAMPLER = b"""vec4 sampleMonitorCell(vec4 rect, vec2 uv) {
    vec2 atlasSize = vec2(textureSize(_MainTex, 0));
    ivec2 first = ivec2(rect.xy * atlasSize);
    ivec2 last = ivec2(rect.zw * atlasSize);
    ivec2 texel = first + ivec2(uv * vec2(last - first + ivec2(1)));
    return texelFetch(_MainTex, min(texel, last), 0);
}

"""


def point_sampling_source(code: bytes, width: int, height: int) -> bytes:
    if not (0 < width <= 4096 and 0 < height <= 4096):
        raise ValueError("Invalid source monitor target dimensions.")
    vertex, marker, fragment = code.partition(_FRAGMENT)
    if not marker or any(fragment.count(token) != 1 for token in (_UV, _PARTICLE, b"void main() {")):
        raise ValueError("The installed monitor is missing a recognized fragment program.")

    # The monitor material samples the discrete offscreen target before the
    # particle shader evaluates the corresponding authored canvas coordinate.
    size = f"vec2({width}.0, {height}.0)".encode("ascii")
    sample_uv = b"((min(floor(" + _UV + b" * " + size + b"), " + size + b" - 1.0) + 0.5) / " + size + b")"
    fragment = fragment.replace(_UV, sample_uv).replace(_PARTICLE, b"sampleMonitorCell(rect, uv)")
    return vertex + marker + fragment.replace(b"void main() {", _SAMPLER + b"void main() {")


def _point_sampling_blob(raw: bytes, width: int, height: int) -> bytes:
    if not 4 <= len(raw) <= 1 << 20:
        raise ValueError("Unexpected monitor shader directory size.")
    count, = _DWORD.unpack_from(raw)
    start = _DWORD.size + count * _ENTRY.size
    if not 0 < count <= 128 or start > len(raw):
        raise ValueError("Invalid monitor shader directory.")
    entries = list(_ENTRY.iter_unpack(raw[_DWORD.size:start]))
    output = bytearray(raw[:start])
    cursor, rewritten = start, 0
    for index, (offset, length) in sorted(enumerate(entries), key=lambda item: item[1][0]):
        if offset < cursor or length <= 0 or offset + length > len(raw) or offset % 4 or length % 4:
            raise ValueError("Invalid monitor shader program bounds.")
        output.extend(raw[cursor:offset])
        program = raw[offset:offset + length]
        reader = EndianBinaryReader(program, endian="<")
        variant = ShaderSubProgram(reader)
        if variant.m_ProgramCode and _PARTICLE in variant.m_ProgramCode:
            if variant.m_ProgramType != ShaderGpuProgramType.kShaderGpuProgramGLES3:
                raise ValueError("The monitor sampling program is not GLES3.")
            source = point_sampling_source(variant.m_ProgramCode, width, height)
            program = _replace_program_code(program, reader, variant, source)
            rewritten += 1
        _ENTRY.pack_into(output, _DWORD.size + index * _ENTRY.size, len(output), len(program))
        output.extend(program)
        cursor = offset + length
    output.extend(raw[cursor:])
    if rewritten != 1:
        raise ValueError("Expected one active monitor sampling program.")
    return bytes(output)


def _shader_tree(shader, width, height):
    tree = shader.read_typetree(check_read=True)
    blob = bytes(tree["compressedBlob"])
    lengths = tree["decompressedLengths"]
    if (tree["platforms"] != [9] or tree["offsets"] != [0] or tree["compressedLengths"] != [len(blob)]
            or len(lengths) != 1 or not 0 < lengths[0] <= 1 << 20):
        raise ValueError("The imported monitor needs a compatible local GLES3 shader.")
    raw = CompressionHelper.decompress_lz4(blob, lengths[0])
    edited = _point_sampling_blob(raw, width, height)
    packed = CompressionHelper.compress_lz4(edited)
    tree.update(compressedBlob=packed, compressedLengths=[len(packed)], decompressedLengths=[len(edited)])
    return tree


def _object_hashes(scene):
    return {(obj.assets_file.name, obj.type.name, obj.path_id): sha256(obj.get_raw_data()).hexdigest()
            for obj in scene.objects}


def apply_monitor_sampling(raw: bytes, materials: Iterable[str], *, width: int, height: int):
    names = set(materials)
    if not names:
        raise ValueError("Provide the imported monitor material names.")
    scene = UnityPy.load(raw)
    selected = [obj for obj in scene.objects if obj.type.name == "Material" and obj.peek_name() in names]
    if {obj.peek_name() for obj in selected} != names or len(selected) != len(names):
        raise ValueError("The imported monitor materials could not be resolved uniquely.")

    before = _object_hashes(scene)
    expected = dict(before)
    for material in selected:
        tree = material.read_typetree(check_read=True)
        pointer = tree["m_Shader"]
        textures = dict(tree["m_SavedProperties"]["m_TexEnvs"])
        if pointer["m_FileID"] or not {"_MainTex", "_CyberMonitorSamples", "_CyberMonitorBins"} <= textures.keys():
            raise ValueError("The material is missing its local imported monitor renderer.")
        shader = material.assets_file.objects[pointer["m_PathID"]]
        key = (shader.assets_file.name, shader.type.name, shader.path_id)
        if expected[key] == before[key]:
            edited = _shader_tree(shader, width, height)
            expected[key] = sha256(shader.save_typetree(edited)).hexdigest()

    output = scene.file.save(packer="lz4")
    if _object_hashes(UnityPy.load(output)) != expected:
        raise ValueError("The monitored stage changed unrelated Unity objects.")
    changed = [key[2] for key, value in expected.items() if value != before[key]]
    return output, {"materials": sorted(names), "sourceTarget": [width, height],
                    "changedShaders": sorted(changed), "unchangedObjects": len(before) - len(changed),
                    "stageSha256": sha256(output).hexdigest()}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--material", action="append", required=True)
    parser.add_argument("--target", nargs=2, metavar=("WIDTH", "HEIGHT"), type=int, required=True)
    args = parser.parse_args()
    stage, report = apply_monitor_sampling(args.stage.read_bytes(), args.material,
                                           width=args.target[0], height=args.target[1])
    with args.output.open("xb") as stream:
        stream.write(stage)
    print(json.dumps(report, indent=2))
