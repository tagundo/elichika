"""Realize the source MATE texcoord transform and wrap of SIFAC stage materials (adapter A10b, gap C19; default off).

The SIFAC renderer uploads every material's MATE texcoord offset (+0x28) and scale (+0x30) as vTexCoordOfs /
vTexCoordScl and its wrap indices (+0x40/+0x41) to the slot-0 sampler on every draw; the vertex programs compute
``tc.x = scl.x * (u + ofs.x)``, ``tc.y = scl.y * (v + ofs.y - 1) + 1`` and the fragment programs sample the MATE
stage-0 texture (tColorMap0) at ``tc.xy`` (``webtools.core.sifac_stage_uv``; R18 D1c c19, shader archive
sh_custom.pac d96d2034...). The port draws that texture as ``_MainTex``, flips V on the mesh and stores textures
bottom-up, so the same texel is sampled with ``_MainTex`` m_Scale = (scl.x, scl.y) and m_Offset =
(ofs.x * scl.x, -ofs.y * scl.y). Before this adapter the port kept m_Scale (1, 1) / m_Offset (0, 0) and the
template wrap for every material.

``plan_source_uv_transforms`` derives, for every source material of the stage hierarchy, the Unity texture
transform and wrap from its MATE record (``sifac_stage_uv.read_mate_uv``), cross-checked with the emission reader's
uvOffset / uvScale. The MATE offset and scale count only where the material's MAD vertex program reads them (r21
M10-M12, ``sifac_stage_uv.UV_PROGRAM_RULE``, ``program_uv``): ll3model and ll3model_nofog-00 apply both; ll3monitor,
water and sea apply the offset only; fur_simple-0 applies neither (st008 s08_BGyuka_mt keeps its UVs, its MATE scale
8 is never read); a program-less material (the builtin) declares both and is planned with both (not decoded). The
vertex program comes from the record's ``programUv`` (``read_mate_uv(bml, mad)``) or else from the material's
``madPrograms`` (``sourceMaterialEmission``); a material with neither keeps the previous offset-and-scale plan. A
material whose ``_MainTex`` offset is animated (codes 4/5, compiled without the scale) must have scale (1, 1);
otherwise it is refused (the curves would need the scale too).

``bind_source_uv_transforms`` writes those values into the stage bundle:

- ``_MainTex`` m_Scale / m_Offset of every planned material (no other texture slot: the vertex program derives the
  one texcoord from ``_MainTex_ST``; ``_EmissiveTex`` and the cube are unchanged);
- the wrap of each planned material's ``_MainTex`` Texture2D, only where it differs from the stored wrap. Materials
  that share one Texture2D must need the same wrap, and a texture that another material or slot also uses is never
  changed;
- for every material whose transform is not the identity, its bound shader must consume ``_MainTex_ST``: every
  GLES program samples ``_MainTex`` only at a varying ``vs_TEXCOORDn.xy`` whose vertex part assigns it exactly
  ``vs_TEXCOORDn.xy = in_TEXCOORD0.xy * _MainTex_ST.xy + _MainTex_ST.zw;`` (and nothing else to its x / y), and at
  least one program samples ``_MainTex``. A material on an external shader is refused.

No texture is resampled, padded or given mips. When no stored value changes, the input bytes are returned as they
are. Otherwise every other object must stay byte-identical, the scene identity must be unchanged, and the written
materials and textures must round-trip.
"""

from collections import defaultdict
import re
import struct

import UnityPy
from UnityPy.export.ShaderConverter import ShaderSubProgram
from UnityPy.helpers import CompressionHelper
from UnityPy.streams import EndianBinaryReader

from stage_material_blend import _directory, _fingerprint
from stage_scene_fixture import require, scene_identity
from stage_shader_emission import _MAX_BLOB_BYTES, _current_tree


SCHEMA = "sifac-source-uv-transform/1"
SLOT = "_MainTex"
CONSUMER_RULE = ("every GLES program of the bound shader samples _MainTex only at a varying vs_TEXCOORDn.xy that its "
                 "vertex part assigns exactly 'vs_TEXCOORDn.xy = in_TEXCOORD0.xy * _MainTex_ST.xy + _MainTex_ST.zw;', "
                 "and at least one program samples _MainTex")
ANIMATED_RULE = ("a material whose _MainTex offset is animated (codes 4/5) must have MATE scale (1, 1): its offset "
                 "curves are compiled without the scale")
_FRAGMENT = b"#ifdef FRAGMENT"
_USE = re.compile(rb"(?<![A-Za-z0-9_])_MainTex(?![A-Za-z0-9_])")
_DECLARATION = re.compile(rb"uniform\s+(?:\w+\s+)*sampler2D\s+_MainTex\s*;")
_SAMPLE = re.compile(rb"texture\(\s*_MainTex\s*,\s*(vs_TEXCOORD\d+)\.xy\s*[,)]")
_F32X2 = struct.Struct("<2f")


def _transform_line(varying):
    return varying + b".xy = in_TEXCOORD0.xy * _MainTex_ST.xy + _MainTex_ST.zw;"


def _assigns_xy(vertex, varying):
    """The stripped lines of a vertex part that write the x or y component of ``varying``."""
    pattern = re.compile(rb"(?<![A-Za-z0-9_])" + re.escape(varying) + rb"(\.[xyzw]+)?\s*=(?!=)")
    lines = []
    for line in vertex.split(b"\n"):
        for match in pattern.finditer(line):
            swizzle = match.group(1)
            if swizzle is None or b"x" in swizzle or b"y" in swizzle:
                lines.append(line.strip())
    return lines


def shader_consumer(shader):
    """Check that a local Android stage Shader computes the ``_MainTex`` texcoord from ``_MainTex_ST``.

    Returns {"shader", "programs" (with code), "sampling" (programs that sample _MainTex), "samples", "varyings"}.
    """
    tree = shader.read_typetree(check_read=True)
    require(tree["platforms"] == [9] and tree["offsets"] == [0] and len(tree["compressedLengths"]) == 1
            and tree["compressedLengths"] == [len(tree["compressedBlob"])]
            and len(tree["decompressedLengths"]) == 1 and 0 < tree["decompressedLengths"][0] <= _MAX_BLOB_BYTES,
            f"The shader '{shader.peek_name()}' is not a single-blob Android GLES shader.")
    blob = CompressionHelper.decompress_lz4(bytes(tree["compressedBlob"]), tree["decompressedLengths"][0])
    _, entries = _directory(blob)
    programs = sampling = samples = 0
    varyings = set()
    for offset, length in entries:
        require(0 < length and offset + length <= len(blob), "The shader has invalid program bounds.")
        code = ShaderSubProgram(EndianBinaryReader(blob[offset:offset + length], endian="<")).m_ProgramCode
        if not code:
            continue
        programs += 1
        vertex, found, fragment = code.partition(_FRAGMENT)
        uses = len(_USE.findall(fragment)) - len(_DECLARATION.findall(fragment))
        coords = _SAMPLE.findall(fragment)
        require(uses == len(coords), f"The shader '{shader.peek_name()}' uses _MainTex other than as a "
                                     "texture(_MainTex, vs_TEXCOORDn.xy) sample.")
        for varying in set(coords):
            require(found and _assigns_xy(vertex, varying) == [_transform_line(varying)],
                    f"The shader '{shader.peek_name()}' samples _MainTex at {varying.decode()}.xy without the "
                    "_MainTex_ST texcoord transform.")
            varyings.add(varying.decode())
        sampling += bool(coords)
        samples += len(coords)
    require(sampling, f"The shader '{shader.peek_name()}' never samples _MainTex.")
    return {"shader": shader.peek_name(), "programs": programs, "sampling": sampling, "samples": samples,
            "varyings": sorted(varyings)}


def plan_source_uv_transforms(mate_uv, stage, curves=()):
    """Return the texcoord transform and wrap plan of every source material of ``stage``.

    ``mate_uv`` is ``sifac_stage_uv.read_mate_uv(bml)``; ``curves`` the native material curves (codes 4/5 animate
    ``_MainTex.offset.x`` / ``.y``).
    """
    from webtools.core import sifac_stage_uv

    names = [row["name"] for row in stage["hierarchy"]["materials"]]
    require(len(set(names)) == len(names), "The stage hierarchy has duplicate material names.")
    sources = mate_uv["materials"]
    missing = [name for name in names if name not in sources]
    require(not missing, f"The stage materials {missing} have no source MATE texcoord transform.")
    emission = stage.get("sourceMaterialEmission", {})
    animated = defaultdict(set)
    for curve in curves:
        if curve["property"].startswith(SLOT + "."):
            animated[curve["material"]].add(curve["property"])
    rows = {}
    for name in names:
        source = sources[name]
        known = emission.get(name, {})
        if "uvScale" in known:
            require([known["uvOffset"], known["uvScale"]] == [source["uvOffset"], source["uvScale"]],
                    f"The MATE texcoord transform of '{name}' disagrees with the emission reader.")
        applied = _program_uv(name, source, known)
        if applied is None:
            texenv = sifac_stage_uv.main_tex_st(source["uvOffset"], source["uvScale"])
        else:
            texenv = sifac_stage_uv.main_tex_st(applied["uvOffset"], applied["uvScale"])
        wraps = [sifac_stage_uv.unity_wrap(index) for index in source["wrap"]]
        if name in animated:
            require(texenv["scale"] == [1.0, 1.0],
                    f"The animated texcoord offset of '{name}' would need its MATE scale {texenv['scale']} "
                    "applied to the offset curves, which is not implemented.")
        rows[name] = {"uvOffset": list(source["uvOffset"]), "uvScale": list(source["uvScale"]),
                      "wrapIndex": list(source["wrap"]), "mScale": texenv["scale"], "mOffset": texenv["offset"],
                      "wrap": [row["unity"] for row in wraps], "wrapMode": [row["unityWrapMode"] for row in wraps],
                      "identity": sifac_stage_uv.is_identity(texenv),
                      **({"programUv": {key: applied[key] for key in ("vertexProgram", "family", "offset", "scale",
                                                                      "decoded", "ignored")}}
                         if applied is not None else {}),
                      **({"animatedOffset": sorted(animated[name])} if name in animated else {})}
    return {"schema": SCHEMA, "rule": sifac_stage_uv.RULE, "wrapRule": sifac_stage_uv.WRAP_RULE,
            "programRule": sifac_stage_uv.UV_PROGRAM_RULE, "consumerRule": CONSUMER_RULE,
            "animatedRule": ANIMATED_RULE, "slot": SLOT, "materials": rows}


def _program_uv(name, source, known):
    """``sifac_stage_uv.program_uv`` of a MATE record (``UV_PROGRAM_RULE``): its own ``programUv``, else from the
    vertex program of the material's ``madPrograms``, else None (no program record: the previous plan)."""
    from webtools.core import sifac_stage_uv

    if "programUv" in source:
        return source["programUv"]
    programs = known.get("madPrograms")
    if programs is None:
        return None
    vertex = [row["shader"] for row in programs if row["kind"] == "vertex"]
    require(len(vertex) <= 1, f"The stage material '{name}' binds several MAD vertex programs.")
    return sifac_stage_uv.program_uv(source["uvOffset"], source["uvScale"], vertex[0] if vertex else None)


def _pair(value):
    return _F32X2.pack(value["x"], value["y"])


def bind_source_uv_transforms(raw, plan):
    """Return the stage bytes and a receipt; the bytes are ``raw`` itself when no stored value changes."""
    rows = plan["materials"]
    receipt = {key: plan[key] for key in ("schema", "rule", "wrapRule", "programRule", "consumerRule",
                                          "animatedRule", "slot", "materials") if key in plan}
    expected_scene = scene_identity(raw)
    env = UnityPy.load(raw)
    materials = {}
    for obj in env.objects:
        if obj.type.name == "Material" and obj.peek_name() in rows:
            require(obj.peek_name() not in materials, "A source texcoord-transform material name is ambiguous.")
            materials[obj.peek_name()] = obj
    require(materials.keys() == rows.keys(), "A source texcoord-transform material has no imported stage material.")
    files = {obj.assets_file.name for obj in materials.values()}
    require(len(files) == 1, "The source texcoord-transform materials are not in one shared stage file.")
    shared = next(iter(materials.values())).assets_file

    users = defaultdict(set)
    for obj in shared.objects.values():
        if obj.type.name == "Material":
            for slot, texenv in _current_tree(obj)["m_SavedProperties"]["m_TexEnvs"]:
                ref = texenv["m_Texture"]
                if ref["m_FileID"] == 0 and ref["m_PathID"]:
                    users[ref["m_PathID"]].add((obj.path_id, slot))

    trees, bindings, consumers, wraps = {}, {}, {}, defaultdict(dict)
    for name, obj in sorted(materials.items()):
        row, tree = rows[name], _current_tree(obj)
        texenvs = dict(tree["m_SavedProperties"]["m_TexEnvs"])
        require(SLOT in texenvs, f"The stage material '{name}' has no saved main texture.")
        main = texenvs[SLOT]
        ref = main["m_Texture"]
        texture = shared.objects.get(ref["m_PathID"]) if ref["m_FileID"] == 0 else None
        require(texture is not None and texture.type.name == "Texture2D",
                f"The main texture of '{name}' is not a local Texture2D.")
        want = {"m_Scale": dict(zip("xy", row["mScale"])), "m_Offset": dict(zip("xy", row["mOffset"]))}
        changed = any(_pair(main[key]) != _pair(want[key]) for key in want)
        shader = None
        if not row["identity"]:
            shader_ref = tree["m_Shader"]
            shader = shared.objects.get(shader_ref["m_PathID"]) if shader_ref["m_FileID"] == 0 else None
            require(shader is not None and shader.type.name == "Shader",
                    f"The material '{name}' with a texcoord transform is not on a local stage shader.")
            if shader.path_id not in consumers:
                consumers[shader.path_id] = shader_consumer(shader)
        if changed:
            main.update(want)
            tree["m_SavedProperties"]["m_TexEnvs"] = list(texenvs.items())
            trees[name] = tree
        wraps[texture.path_id][name] = tuple(row["wrapMode"])
        bindings[name] = {"texture": texture.peek_name(), "shader": None if shader is None else shader.peek_name(),
                          "changed": changed}

    texture_trees = {}
    for path_id, needs in sorted(wraps.items()):
        texture = shared.objects[path_id]
        modes = set(needs.values())
        require(len(modes) == 1, f"The materials {sorted(needs)} share the texture '{texture.peek_name()}' but need "
                                 "different wraps.")
        (wrap_u, wrap_v), = modes
        tree = texture.read_typetree()
        settings = tree["m_TextureSettings"]
        if (settings["m_WrapU"], settings["m_WrapV"]) == (wrap_u, wrap_v):
            continue
        planned = {(materials[name].path_id, SLOT) for name in needs}
        require(users[path_id] == planned, f"The texture '{texture.peek_name()}' needs a new wrap but is also used by "
                                           "another material or slot.")
        settings.update(m_WrapU=wrap_u, m_WrapV=wrap_v)
        texture_trees[path_id] = tree

    receipt.update(bindings=bindings,
                   consumers={row["shader"]: {k: v for k, v in row.items() if k != "shader"}
                              for row in consumers.values()},
                   changedMaterials=sorted(trees), changedTextures=sorted(shared.objects[path].peek_name()
                                                                          for path in texture_trees))
    if not trees and not texture_trees:
        return raw, {**receipt, "unchangedObjects": None}
    keys = {(shared.name, materials[name].path_id) for name in trees} | {(shared.name, path) for path in texture_trees}
    original = _fingerprint(env, keys)
    for name, tree in trees.items():
        materials[name].save_typetree(tree)
    for path_id, tree in texture_trees.items():
        shared.objects[path_id].save_typetree(tree)
    written = env.file.save(packer="lz4")
    del env, materials, shared

    reopened = UnityPy.load(written)
    require(scene_identity(written) == expected_scene, "The texcoord transforms changed the stage scene identity.")
    objects, streams = _fingerprint(reopened, keys)
    require(objects == original[0] and streams == original[1],
            "A stage object other than the transformed materials and textures changed.")
    file = next(asset for asset in reopened.assets if asset.name in files)
    written_materials = {obj.peek_name(): _current_tree(obj) for obj in file.objects.values()
                         if obj.type.name == "Material" and obj.peek_name() in trees}
    require(written_materials == trees, "The source texcoord transforms did not round-trip.")
    for path_id, tree in texture_trees.items():
        settings = file.objects[path_id].read_typetree()["m_TextureSettings"]
        require((settings["m_WrapU"], settings["m_WrapV"]) == (tree["m_TextureSettings"]["m_WrapU"],
                                                               tree["m_TextureSettings"]["m_WrapV"]),
                "The source texture wraps did not round-trip.")
    return written, {**receipt, "unchangedObjects": len(objects)}
