"""Embed a song's optional performer shader in its Android stage scene."""

import re

import UnityPy

from member_shader_directional import member_directional_shader, member_directional_wrapper
from sifasmv_member_costume import MAIN, WRAPPER
from stage_scene_fixture import parsed_scene_identity, require
from stage_scene_hierarchy import RIG_ROOT, _pointer, _transform
from stage_scene_mesh import _append_object
from stage_shader_emission import _append


CARRIER = "ElichikaPerformerLighting"
OUTLINE = (1593042379742816654, "b1164b85145de453943a5e7b4aa3c1de9fa9f9db4fda0809dc1ce14e0af37246")
DEPTH = (-3813991308837910498, "001c21b3e9d8e7b5c04a87b22573a0875f6851309e8b819b38b677219245cbf5")
_FALLBACK = -1512467570639130089


def _retained_pass(source, stock_name, name):
    tree = source.read_typetree(check_read=True)
    parsed = tree["m_ParsedForm"]
    require(parsed["m_Name"] == stock_name and not parsed["m_FallbackName"]
            and not tree["m_Dependencies"] and not tree["m_NonModifiableTextures"],
            "The stock performer pass has unrelated shader or texture dependencies.")
    tree["m_Name"] = parsed["m_Name"] = name
    return tree


def _shader_trees(shared, profile, identity, templates, ids):
    wrapper, main, outline, depth = templates
    fallback = wrapper.assets_file.objects.get(_FALLBACK)
    sources = (*templates, fallback)
    type_hash = main.serialized_type.old_type_hash
    require(tuple(obj.path_id for obj in templates) == (WRAPPER[0], MAIN[0], OUTLINE[0], DEPTH[0])
            and all(obj is not None and obj.type.name == "Shader" and int(obj.assets_file.target_platform) == 13
                    and obj.assets_file.header.version == shared.header.version and tuple(obj.version[:2]) == (2018, 4)
                    and obj.serialized_type.old_type_hash == type_hash for obj in sources),
            "Choose the five native Android performer Shader objects with a common layout.")
    wrapper_id, main_id, outline_id, depth_id, fallback_id = ids
    tree, receipt = member_directional_shader(main, profile, identity, balanced=True)
    require(not tree["m_Dependencies"] and not tree["m_NonModifiableTextures"],
            "The stock performer Main uses an unexpected external dependency.")
    wrapper_tree = member_directional_wrapper(wrapper, identity, main_file_id=0, main_path_id=main_id, balanced=True)
    parsed = wrapper_tree["m_ParsedForm"]
    pointers = wrapper_tree["m_Dependencies"]
    external = wrapper.assets_file.externals
    expected = [_pointer(main_id)]
    for source in (outline, depth):
        links = [index for index, item in enumerate(external, 1)
                 if item.name.casefold() == source.assets_file.name.casefold()]
        require(len(links) == 1, "The stock performer wrapper cannot resolve its render passes.")
        expected.append(_pointer(source.path_id, links[0]))
    expected.append(_pointer(_FALLBACK))
    require(pointers == expected and parsed["m_FallbackName"] == "Unlit/Texture"
            and not wrapper_tree["m_NonModifiableTextures"], "The stock performer wrapper's pass closure differs.")

    hidden = "Hidden/" + receipt["wrapper"]
    names = {"outline": hidden + "/Outline", "depth": hidden + "/Depth", "fallback": hidden + "/Fallback"}
    passes = [item for subshader in parsed["m_SubShaders"] for item in subshader["m_Passes"]]
    passes[1]["m_UseName"] = names["outline"] + "/OUTLINE"
    passes[2]["m_UseName"] = names["depth"] + "/DEPTH"
    parsed["m_FallbackName"] = names["fallback"]
    wrapper_tree["m_Dependencies"] = [_pointer(object_id) for object_id in (main_id, outline_id, depth_id, fallback_id)]
    trees = (wrapper_tree, tree, _retained_pass(outline, "Hidden/AS/Member/Outline", names["outline"]),
             _retained_pass(depth, "Hidden/AS/Member/Depth", names["depth"]),
             _retained_pass(fallback, "Unlit/Texture", names["fallback"]))
    return sources, trees, {**receipt, **names, "wrapperPathId": wrapper_id}


def _scene_objects(environment):
    objects = environment.objects
    roots = [obj for obj in objects if obj.type.name == "GameObject" and obj.read().m_Name == RIG_ROOT]
    names = [obj for obj in objects if obj.type.name == "GameObject" and obj.read().m_Name == CARRIER]
    preloads = [obj for obj in objects if obj.type.name == "PreloadData"]
    require(len(roots) == len(preloads) == 1 and not names, "The stage needs one rig and no existing performer carrier.")
    root, preload = roots[0], preloads[0]
    scene, shared = root.assets_file, preload.assets_file
    links = [index for index, item in enumerate(scene.externals, 1) if item.name.casefold() == shared.name.casefold()]
    require(len(links) == 1 and int(scene.target_platform) == int(shared.target_platform) == 13,
            "The stage does not share its native assets with the additive scene.")
    parents = [item.component.deref() for item in root.read().m_Component]
    renderers = [obj for obj in scene.objects.values() if obj.type.name == "MeshRenderer"]
    materials = [obj for obj in shared.objects.values() if obj.type.name == "Material"]
    transforms = [obj for obj in parents if obj.type.name == "Transform"]
    require(len(transforms) == 1 and renderers and materials, "The stage has no native carrier object templates.")
    return root, transforms[0], renderers[0], materials[0], preload, links[0]


def _verify(environment, before, scene_name, shared_name, parent_id, game_id, renderer_id, material_id, shaders, ids, preload_id):
    require(parsed_scene_identity(environment) == before, "The performer carrier changed the stage scene identity.")
    files = {file.name: file for file in environment.assets}
    scene, shared = files[scene_name], files[shared_name]
    game = scene.objects[game_id].read()
    transform, renderer = (item.component.deref() for item in game.m_Component)
    require(game.m_Name == CARRIER and (transform.type.name, renderer.type.name) == ("Transform", "MeshRenderer")
            and renderer.path_id == renderer_id and transform.read().m_Father.m_PathID == parent_id
            and transform.path_id in {child.m_PathID for child in scene.objects[parent_id].read().m_Children},
            "The performer carrier is not a direct rig child with only a Transform and MeshRenderer.")
    render = renderer.read()
    materials = [item.deref() for item in render.m_Materials]
    require(not render.m_Enabled and not render.m_CastShadows and len(materials) == 1
            and materials[0].assets_file is shared and materials[0].path_id == material_id
            and materials[0].read().m_Shader.deref().path_id == ids[0],
            "The disabled stage carrier does not point to the local performer Shader.")
    preload = shared.objects[preload_id].read_typetree(check_read=True)
    require(preload["m_Assets"][-6:] == [_pointer(object_id) for object_id in (*ids, material_id)],
            "The stage does not preload its local performer Shader closure.")
    for object_id, tree in zip(ids, shaders):
        actual = shared.objects[object_id].read_typetree(check_read=True)
        require(bytes(actual.pop("compressedBlob")) == bytes(tree["compressedBlob"])
                and actual == {name: value for name, value in tree.items() if name != "compressedBlob"},
                "A serialized performer Shader does not match its authored program and references.")


def embed_performer_lighting(stage_raw, profile, asset_id, wrapper, main, outline, depth):
    """Return the original streamed scene with one inert, self-contained shader carrier."""
    light_digest = profile.get("lightSha256", "")
    require(type(asset_id) is int and 0 < asset_id < 2**31 and isinstance(light_digest, str)
            and re.fullmatch(r"[0-9a-f]{64}", light_digest) and stage_raw.startswith(b"UnityFS\0"),
            "Choose a native Android additive stage and a verified source light profile.")
    environment = UnityPy.load(stage_raw)
    before = parsed_scene_identity(environment)
    root, parent, renderer, material, preload, material_file = _scene_objects(environment)
    scene, shared = root.assets_file, preload.assets_file
    scene_id, shared_id = max(scene.objects), max(shared.objects)
    require(scene_id < (1 << 63) - 3 and shared_id < (1 << 63) - 6,
            "The stage has no available performer carrier object IDs.")
    game_id, transform_id, renderer_id = range(scene_id + 1, scene_id + 4)
    shader_ids = tuple(range(shared_id + 1, shared_id + 6))
    material_id = shared_id + 6
    identity = f"stage_{asset_id}_{light_digest[:16]}"
    sources, shaders, receipt = _shader_trees(shared, profile, identity, (wrapper, main, outline, depth), shader_ids)
    shared.types.append(main.serialized_type)
    for object_id, source, tree in zip(shader_ids, sources, shaders):
        _append(shared, source, object_id, tree, len(shared.types) - 1)

    mat = material.read_typetree(check_read=True)
    mat.update(m_Name=CARRIER, m_Shader=_pointer(shader_ids[0]), m_ShaderKeywords="", m_LightmapFlags=0,
               m_EnableInstancingVariants=False, m_DoubleSidedGI=False, m_CustomRenderQueue=-1,
               stringTagMap=[], disabledShaderPasses=[], m_SavedProperties={name: [] for name in mat["m_SavedProperties"]})
    _append_object(material, material_id, mat)
    load = preload.read_typetree(check_read=True)
    load["m_Assets"].extend(_pointer(object_id) for object_id in (*shader_ids, material_id))
    preload.save_typetree(load)

    game = root.read_typetree(check_read=True)
    game.update(m_Name=CARRIER, m_Component=[{"component": _pointer(object_id)} for object_id in (transform_id, renderer_id)])
    _append_object(root, game_id, game)
    _append_object(parent, transform_id, _transform(parent, {}, game_id, parent.path_id, []))
    render = renderer.read_typetree(check_read=True)
    render.update(m_GameObject=_pointer(game_id), m_Materials=[_pointer(material_id, material_file)],
                  m_Enabled=False, m_CastShadows=0, m_ReceiveShadows=0, m_LightmapIndex=65535)
    require(not render["m_StaticBatchInfo"]["subMeshCount"] and not render["m_AdditionalVertexStreams"]["m_PathID"],
            "The stage renderer template has a geometry binding.")
    _append_object(renderer, renderer_id, render)
    ancestor = parent.read_typetree(check_read=True)
    ancestor["m_Children"].append(_pointer(transform_id))
    parent.save_typetree(ancestor)

    written = environment.file.save(packer="lz4")
    _verify(UnityPy.load(written), before, scene.name, shared.name, parent.path_id, game_id, renderer_id,
            material_id, shaders, shader_ids, preload.path_id)
    return written, {**receipt, "assetId": asset_id, "lightSha256": light_digest, "carrier": CARRIER,
                     "materialPathId": material_id}
