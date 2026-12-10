"""Adapt the sampled Z basis of a verified imported SIFAC stage cubemap."""

from hashlib import sha256
from struct import Struct

import UnityPy
from UnityPy.enums import ShaderGpuProgramType
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.files.SerializedFile import SerializedFile
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_scene_fixture import parsed_scene_identity
from stage_shader_emission import _replace_program_code


_SHADER = "Elichika/StageEmission"
_COUNT = Struct("<I")
_ENTRY = Struct("<II")
_MAX_PROGRAM_BYTES = 16 << 20
_MAX_STAGE_BYTES = 128 << 20
_SOURCE_SAMPLE = b"stageEnvironment = texture(_Cube, stageReflection).rgb * _BlendColor.rgb;"
_CORRECTED_SAMPLE = (
    b"stageEnvironment = texture(_Cube, vec3(stageReflection.xy, -stageReflection.z)).rgb * _BlendColor.rgb;"
)
_REFLECTION = b"vec3 stageReflection = normalize(2.0 * dot(stageNormal, stageEye) * stageNormal - stageEye);"
_KEYWORDS = {
    "_CUBEMAP_MODE_FRAGMENT", "_CUBEMAP_BLEND_OP_ADD", "_CUBEMAP_REFLECTIVITY_VERTEX_ALPHA",
    "_THIRD_TEX_MODE_EMISSIVE",
}


def _rewrite_program(raw, *, reverse=False):
    reader = EndianBinaryReader(raw, endian="<")
    variant = ShaderSubProgram(reader)
    code = variant.m_ProgramCode
    old, new = (_CORRECTED_SAMPLE, _SOURCE_SAMPLE) if reverse else (_SOURCE_SAMPLE, _CORRECTED_SAMPLE)
    if new in code:
        raise ValueError("The source cube shader already contains the destination sampling statement.")
    if old not in code:
        return raw
    if (variant.m_ProgramType != ShaderGpuProgramType.kShaderGpuProgramGLES3
            or not _KEYWORDS.issubset(variant.m_Keywords)
            or code.count(old) != 1 or code.count(_REFLECTION) != 1
            or b"#ifdef FRAGMENT" not in code or code.index(b"#ifdef FRAGMENT") >= code.index(old)):
        raise ValueError("The source cube sampling statement does not have the expected GLES stage ABI.")
    return _replace_program_code(raw, reader, variant, code.replace(old, new))


def _rewrite_blob(raw, *, reverse=False):
    if not _COUNT.size <= len(raw) <= _MAX_PROGRAM_BYTES:
        raise ValueError("Invalid source stage GLES program blob size.")
    count, = _COUNT.unpack_from(raw)
    directory_end = _COUNT.size + count * _ENTRY.size
    if not 0 < count <= 4096 or directory_end > len(raw):
        raise ValueError("Invalid source stage GLES program directory.")
    entries = _ENTRY.iter_unpack(raw[_COUNT.size:directory_end])
    output = bytearray(raw[:directory_end])
    changed, cursor = [], directory_end
    for index, (offset, length) in sorted(enumerate(entries), key=lambda entry: entry[1][0]):
        end = offset + length
        if offset < cursor or end > len(raw) or length <= 0 or offset % 4 or length % 4:
            raise ValueError("Invalid bounds for a stage GLES program.")
        output.extend(raw[cursor:offset])
        original = raw[offset:end]
        updated = _rewrite_program(original, reverse=reverse)
        _ENTRY.pack_into(output, _COUNT.size + index * _ENTRY.size, len(output), len(updated))
        output.extend(updated)
        if updated != original:
            changed.append(index)
        cursor = end
    output.extend(raw[cursor:])
    if not changed or len(output) > _MAX_PROGRAM_BYTES:
        raise ValueError("No compatible imported SIFAC cube shader programs were found.")
    return bytes(output), changed


def _shader(env):
    matches = [obj for obj in env.objects if obj.type.name == "Shader" and obj.peek_name() == _SHADER]
    if len(matches) != 1:
        raise ValueError("Expected one scene-local imported SIFAC stage shader.")
    obj, = matches
    tree = obj.read_typetree(check_read=True)
    if (int(obj.assets_file.target_platform) != 13 or tuple(obj.version[:2]) != (2018, 4)
            or tree["m_ParsedForm"]["m_Name"] != _SHADER or tree["platforms"] != [9] or tree["offsets"] != [0]
            or tree["compressedLengths"] != [len(tree["compressedBlob"])]
            or len(tree["decompressedLengths"]) != 1
            or not 0 < tree["decompressedLengths"][0] <= _MAX_PROGRAM_BYTES):
        raise ValueError("The imported stage shader does not use the verified Android GLES layout.")
    return obj, tree


def _cube_users(shader, *, probe_material, source_cube):
    users = []
    file = shader.assets_file
    for obj in file.objects.values():
        if obj.type.name != "Material":
            continue
        tree = obj.read_typetree(check_read=True)
        if tree["m_Shader"] != {"m_FileID": 0, "m_PathID": shader.path_id}:
            continue
        colors = dict(tree["m_SavedProperties"]["m_Colors"])
        blend = colors.get("_BlendColor", {})
        if not any(blend.get(lane, 0.0) > 0.0 for lane in "rgb"):
            continue
        envs = dict(tree["m_SavedProperties"]["m_TexEnvs"])
        ref = envs.get("_Cube", {}).get("m_Texture", {})
        cube = file.objects.get(ref.get("m_PathID"))
        if (ref.get("m_FileID") != 0 or cube is None or cube.type.name != "Cubemap"
                or cube.peek_name() != source_cube or not _KEYWORDS.issubset(tree["m_ShaderKeywords"].split())):
            raise ValueError("A cube-enabled material uses an unverified SIFAC source binding.")
        users.append((tree["m_Name"], obj.path_id, cube.path_id))
    if sum(name == probe_material for name, _, _ in users) != 1:
        raise ValueError("The witnessed source material does not resolve to the imported stage cube.")
    return sorted(users)


def _snapshot(env, shader):
    objects = {}
    for obj in env.objects:
        if obj is not shader:
            key = (obj.assets_file.name, obj.path_id, obj.type.name)
            if key in objects:
                raise ValueError("The stage has duplicate serialized object identities.")
            objects[key] = sha256(obj.get_raw_data()).digest()
    files = {}
    for name, entry in env.file.files.items():
        flags = entry.flags
        if isinstance(entry, SerializedFile):
            files[name] = (flags, "serialized")
        elif isinstance(entry, EndianBinaryReader):
            contents = entry.view if hasattr(entry, "view") else entry.bytes
            files[name] = (flags, sha256(contents).digest())
        else:
            raise ValueError("The source stage contains an unverified bundle file type.")
    return objects, files


def apply_background_orientation(stage_raw, *, probe_material="building_mt", source_cube="cubemap"):
    """Rewrite only the sampled direction in the verified ST013 source cube shader.

    Supply an already imported native stage bundle and a witnessed source
    material. The correction is opt-in at the stage port caller.
    """
    if not isinstance(stage_raw, bytes) or not 0 < len(stage_raw) <= _MAX_STAGE_BYTES:
        raise ValueError("Supply the bounded native stage bundle.")
    env = UnityPy.load(stage_raw)
    identity = parsed_scene_identity(env)
    obj, tree = _shader(env)
    users = _cube_users(obj, probe_material=probe_material, source_cube=source_cube)
    original_objects, original_files = _snapshot(env, obj)
    shader_path = (obj.assets_file.name, obj.path_id)
    shader_bytes = _unpack(tree)
    updated, indices = _rewrite_blob(shader_bytes)
    if _rewrite_blob(updated, reverse=True) != (shader_bytes, indices):
        raise ValueError("The GLES program change does not reverse to the original byte for byte.")
    packed = CompressionHelper.compress_lz4(updated)
    tree.update(compressedBlob=packed, compressedLengths=[len(packed)], decompressedLengths=[len(updated)])
    obj.save_typetree(tree)
    result = env.file.save(packer="lz4")
    del obj, env

    verified = UnityPy.load(result)
    written, written_tree = _shader(verified)
    written_tree["compressedBlob"] = bytes(written_tree["compressedBlob"])
    if (parsed_scene_identity(verified) != identity or (written.assets_file.name, written.path_id) != shader_path
            or written_tree != tree or _unpack(written_tree) != updated
            or _snapshot(verified, written) != (original_objects, original_files)
            or _cube_users(written, probe_material=probe_material, source_cube=source_cube) != users):
        raise ValueError("The cube shader patch changed other native stage data.")
    receipt = {"shader": _SHADER, "shaderPathId": shader_path[1],
               "changedGlesPrograms": indices, "texture": source_cube,
               "reflectedDirectionSwizzle": [1, 1, -1],
               "cubeUsers": [{"material": name, "materialPathId": pid, "cubePathId": cid}
                             for name, pid, cid in users],
               "unchangedSerializedObjects": len(original_objects),
               "unchangedOpaqueFiles": sum(kind != "serialized" for _, kind in original_files.values()),
               "inputStageSha256": sha256(stage_raw).hexdigest(), "outputStageSha256": sha256(result).hexdigest(),
               "nativePlaybackVerified": False}
    return result, receipt


def _unpack(tree):
    return CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
