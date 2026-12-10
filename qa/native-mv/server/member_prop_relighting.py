"""Bind native Android lighting shaders only to a song's imported hand prop."""

from hashlib import sha256
import re

import UnityPy

from member_prop_hierarchy import _ROOT, _children, _prefab, _tree
from member_shader_directional import _asset_bundle, _retain_external
from sifac_member_prop_lighting import _mounted_materials
from stage_scene_hierarchy import _pointer
from stage_scene_mesh import require
from stage_shader_emission import _append


PROP_WRAPPER = (-8442881240486637179, "9ebf0dbe6caf5718315109754563b2b8c087ccddf90d0896273f3fd59134e366")
PROP_MAIN = (-9158263241803858324, "872c807cc716de7abeab33cf0776fadf4b7ffc09652c828c5ed413d3cb383681")
_STOCK_PASSES = tuple(f"Hidden/AS/Member/{part}Prop/{part.upper()}" for part in ("Main", "Outline", "Depth"))
_STOCK_BUNDLES = {"_asmemberoutlineprop.shader.unity3d", "_asmemberdepthprop.shader.unity3d"}


def _wrapper_tree(source, name, main_name, main_id, externals, original_file_id):
    tree = _tree(source)
    parsed = tree["m_ParsedForm"]
    subshader, = parsed["m_SubShaders"]
    passes = subshader["m_Passes"]
    deps = tree["m_Dependencies"]
    require(parsed["m_Name"] == "AS/MemberProp" and tuple(p["m_UseName"] for p in passes) == _STOCK_PASSES
            and len(deps) == 4 and deps[0] == _pointer(PROP_MAIN[0], 1) and parsed["m_FallbackName"] == "Unlit/Texture"
            and not tree["m_NonModifiableTextures"], "The original member prop shader has a different pass closure.")
    tree["m_Name"] = parsed["m_Name"] = name
    passes[0]["m_UseName"] = main_name + "/MAIN"
    deps[0] = _pointer(main_id)
    original = source.assets_file.externals
    for pointer in deps[1:]:
        index = pointer["m_FileID"]
        require(0 <= index <= len(original), "The member prop pass uses an invalid shader dependency.")
        pointer["m_FileID"] = _retain_external(externals, original[index - 1]) if index else original_file_id
    return tree


def _fur_shader(main, wrapper, name):
    # The published shader owns the fur program and its properties together.
    # Opaque auxiliary passes would fill in the perforated shell geometry.
    parsed = main["m_ParsedForm"]
    main["m_Name"] = parsed["m_Name"] = name
    parsed["m_PropInfo"] = _tree(wrapper)["m_ParsedForm"]["m_PropInfo"]
    subshader, = parsed["m_SubShaders"]
    subshader["m_Tags"] = {"tags": [("QUEUE", "Transparent"), ("RenderType", "Transparent")]}
    render_pass, = subshader["m_Passes"]
    state = render_pass["m_State"]
    require(state["m_Name"] == "MAIN" and state["zTest"]["val"] == 4
            and state["zWrite"]["val"] == 1 and not state["rtSeparateBlend"],
            "Choose the original native opaque prop render state.")
    state["zWrite"]["val"] = 0.
    state["stencilWriteMask"]["val"] = 0.
    blend = state["rtBlend0"]
    blend["srcBlend"]["val"] = 5.   # SrcAlpha
    blend["srcBlendAlpha"]["val"] = 1.   # One
    for key in ("destBlend", "destBlendAlpha"):
        blend[key]["val"] = 10.  # OneMinusSrcAlpha


def _render_templates(file, wrapper, main):
    sources = (wrapper, main)
    require(tuple(obj.path_id for obj in sources) == (PROP_WRAPPER[0], PROP_MAIN[0])
            and all(obj.type.name == "Shader" and int(obj.assets_file.target_platform) == 13
                    and tuple(obj.version[:2]) == (2018, 4) and obj.assets_file.header.version == file.header.version
                    and obj.serialized_type.old_type_hash == main.serialized_type.old_type_hash for obj in sources),
            "Choose the stock Unity 2018.4 Android member prop shader pair.")
    source_bundles = set(_tree(_asset_bundle(wrapper.assets_file))["m_Dependencies"])
    require(source_bundles == _STOCK_BUNDLES | {"_asmembermainprop.shader.unity3d"},
            "The stock member prop shader bundle has unexpected dependencies.")


def _fingerprints(environment):
    objects = {(obj.assets_file.name, obj.path_id): sha256(obj.get_raw_data()).digest() for obj in environment.objects}
    streams = {name: sha256(file.bytes).digest() for name, file in environment.file.files.items() if not hasattr(file, "objects")}
    return objects, streams


def apply_source_prop_shading(raw, profile, wrapper, main, materials, fur_controls, cell_ramp):
    """Restore the source cel ramp and each material's subsurface response."""
    from member_prop_directional_shader import prop_main_shader
    from member_prop_fur import pack_fur_cell_ramp

    environment = UnityPy.load(raw)
    source, streams = _fingerprints(environment)
    by_name = {_tree(obj)["m_Name"]: obj for obj in environment.objects if obj.type.name == "Material"}
    (solid_name, solid_rgb), (fur_name, fur_rgb) = materials
    solid, fur = by_name[solid_name], by_name[fur_name]
    solid_mat, fur_mat = _tree(solid), _tree(fur)
    require(solid.assets_file is fur.assets_file, "The two prop materials must use the same native prefab.")
    file = solid.assets_file
    _render_templates(file, wrapper, main)

    solid_textures = dict(solid_mat["m_SavedProperties"]["m_TexEnvs"])
    fur_textures = dict(fur_mat["m_SavedProperties"]["m_TexEnvs"])
    require(all(dict(tree["m_SavedProperties"]["m_Floats"])["_RimglightIntensity"] == 0 for tree in (solid_mat, fur_mat)),
            "The prop lookup needs the dedicated, inactive native rim slots.")
    lookup = fur_textures["_RimlightTex"]["m_Texture"]
    texture = file.objects[lookup["m_PathID"]]
    pixels = _tree(texture)
    require(lookup["m_FileID"] == 0 and texture.type.name == "Texture2D"
            and pixels["m_Name"] == "ElichikaFurNoise" and len(pixels["image data"]) >= pixels["m_Width"] * 4,
            "Choose the local prop noise texture for the cel ramp.")
    pixels["image data"] = pack_fur_cell_ramp(pixels["image data"], pixels["m_Width"], cell_ramp)
    texture.save_typetree(pixels)
    solid_textures["_RimlightTex"].update(fur_textures["_RimlightTex"])
    solid.save_typetree(solid_mat)

    require(solid_mat["m_Shader"]["m_FileID"] == fur_mat["m_Shader"]["m_FileID"] == 0,
            "The prop must use the previous local Android shaders.")
    solid_wrapper = file.objects[solid_mat["m_Shader"]["m_PathID"]]
    solid_bound = _tree(solid_wrapper)
    main_pointer = solid_bound["m_Dependencies"][0]
    solid_main = file.objects[main_pointer["m_PathID"]]
    fur_shader = file.objects[fur_mat["m_Shader"]["m_PathID"]]
    require(main_pointer["m_FileID"] == 0 and all(obj.type.name == "Shader" for obj in (solid_wrapper, solid_main, fur_shader)),
            "The two prop materials must have their own previous shader bindings.")

    solid_name = solid_bound["m_ParsedForm"]["m_Name"] + "_lit"
    fur_name = _tree(fur_shader)["m_ParsedForm"]["m_Name"] + "_lit"
    solid_tree, solid_receipt = prop_main_shader(main, profile, f"Hidden/{solid_name}/Main", subsurface_rgb=solid_rgb)
    fur_tree, fur_receipt = prop_main_shader(main, profile, f"Hidden/{fur_name}/Main", fur=fur_controls, subsurface_rgb=fur_rgb)
    _fur_shader(fur_tree, wrapper, fur_name)
    solid_bound["m_Name"] = solid_bound["m_ParsedForm"]["m_Name"] = solid_name
    solid_bound["m_ParsedForm"]["m_SubShaders"][0]["m_Passes"][0]["m_UseName"] = solid_receipt["main"] + "/MAIN"
    solid_wrapper.save_typetree(solid_bound)
    solid_main.save_typetree(solid_tree)
    fur_shader.save_typetree(fur_tree)

    for obj in (texture, solid, solid_wrapper, solid_main, fur_shader):
        source[(obj.assets_file.name, obj.path_id)] = sha256(obj.data).digest()
    revised = environment.file.save(packer="lz4")
    require(_fingerprints(UnityPy.load(revised)) == (source, streams),
            "The source prop shading changed unrelated Unity objects or resource streams.")
    return revised, {"cellRampSha256": sha256(cell_ramp).hexdigest(), "fur": fur_receipt, "solid": solid_receipt}


def set_fur_culling(material, mode):
    values = material["m_SavedProperties"]["m_Floats"]
    matches = [i for i, (key, _) in enumerate(values) if key == "_CullMode"]
    require(type(mode) is int and mode in (0, 1, 2) and len(matches) == 1,
            "Use the authored face culling mode with a single native material property.")
    index, = matches
    previous = values[index][1]
    values[index] = ("_CullMode", float(mode))
    return previous


def relight_prop(raw, profile, wrapper, main, *, asset, member, socket, fur_name=None, prepare_fur=None, fur_cull=None):
    """Keep native prop textures and stage lighting local to one imported accessory."""
    from member_prop_directional_shader import prop_main_shader

    light = profile.get("lightSha256", "")
    require(type(asset) is int and 0 < asset < 2**31 and re.fullmatch(r"[0-9a-f]{64}", light)
            and (fur_name is None) == (prepare_fur is None) == (fur_cull is None),
            "Choose a verified source light and optional prop fur material.")
    environment = UnityPy.load(raw)
    bundle, prefab, _, container, owner = _prefab(environment, member)
    file = bundle.assets_file
    require(int(file.target_platform) == 13, "Choose a native Android member prop prefab.")
    _render_templates(file, wrapper, main)
    for name in socket.split("/"):
        owner = _children(owner).get(name)
        require(owner is not None, "The native prop socket does not exist.")
    mount = _children(owner).get(_ROOT)
    require(mount is not None, "The selected socket does not contain an imported accessory.")
    mounted = tuple(_mounted_materials(mount))
    materials = {_tree(obj)["m_Name"]: obj for obj in mounted}
    require(len(materials) == len(mounted), "The imported prop has duplicate material names.")
    require(materials and (fur_name is None or fur_name in materials), "The requested fur material is outside the prop.")
    require(any(name != fur_name for name in materials), "The accessory has no solid material to relight.")
    externals = list(file.externals)
    wraps = [i for i, ext in enumerate(externals, 1) if ext.name.casefold() == wrapper.assets_file.name.casefold()]
    require(len(wraps) == 1, "The imported prop must reference the stock member prop wrapper once.")
    stock_file_id, = wraps
    require(all(_tree(obj)["m_Shader"] == _pointer(wrapper.path_id, stock_file_id) for obj in materials.values()),
            "The mounted prop has an unexpected stock material shader.")
    original, streams = _fingerprints(environment)
    fur_controls, fur_proof = None, {}
    if prepare_fur is not None:
        fur_controls, fur_proof = prepare_fur(bundle, materials[fur_name])
        require(fur_controls is not None, "The imported prop fur is missing its authored controls.")
        prefab = _tree(bundle)
        (_, container), = prefab["m_Container"]
    next_id = max(file.objects) + 1
    require(next_id < 2**63 - 4, "The prop prefab has no free shader paths.")
    shader_type = len(file.types)
    file.types.append(main.serialized_type)
    preload = prefab["m_PreloadTable"]
    appended, variants = [], {}
    for kind, is_fur in (("solid", False), ("fur", True)):
        if is_fur and fur_name is None:
            continue
        main_id = next_id
        next_id += 1
        name = f"Elichika/MemberProp/{asset}_{light[:16]}_{kind}"
        main_name = "Hidden/" + name + "/Main"
        main_tree, receipt = prop_main_shader(main, profile, main_name, fur=fur_controls if is_fur else None)
        require(not main_tree["m_Dependencies"] and not main_tree["m_NonModifiableTextures"],
                "The new member prop Main must not add hidden dependencies.")
        if is_fur:
            _fur_shader(main_tree, wrapper, name)
            shader_id = main_id
            additions = [_pointer(shader_id)]
            receipt["main"] = name
        else:
            shader_id = next_id
            next_id += 1
            wrapper_tree = _wrapper_tree(wrapper, name, main_name, main_id, externals, stock_file_id)
            _append(file, wrapper, shader_id, wrapper_tree, shader_type)
            additions = [*wrapper_tree["m_Dependencies"], _pointer(shader_id)]
        _append(file, main, main_id, main_tree, shader_type)
        appended.extend(pointer for pointer in additions if pointer not in preload and pointer not in appended)
        names = []
        for material_name, obj in materials.items():
            if (material_name == fur_name) != is_fur:
                continue
            mat = _tree(obj)
            mat["m_Shader"] = _pointer(shader_id)
            if is_fur:
                mat["m_CustomRenderQueue"] = 3000
                set_fur_culling(mat, fur_cull)
            obj.save_typetree(mat)
            names.append(material_name)
        variants[kind] = {**receipt, "shader": name, "mainPathId": main_id, "boundPathId": shader_id,
                          "materials": sorted(names)}
    file.externals[:] = externals
    prefab["m_PreloadTable"] = [*appended, *preload]
    container["preloadSize"] = len(prefab["m_PreloadTable"])
    prefab["m_Dependencies"].extend(sorted(_STOCK_BUNDLES - set(prefab["m_Dependencies"])))
    bundle.save_typetree(prefab)

    # The fur helper may only touch the authored draw's bounds, UV lane and
    # dedicated material. All object changes and the newly appended shader and
    # texture bytes must survive save/readback exactly.
    staged = {(obj.assets_file.name, obj.path_id): sha256(obj.data).digest() for obj in environment.objects
              if obj.data is not None}
    written = environment.file.save(packer="lz4")
    final, final_streams = _fingerprints(UnityPy.load(written))
    require(final.keys() == original.keys() | staged.keys() and streams == final_streams
            and all(digest == (staged[key] if key in staged else original[key]) for key, digest in final.items()),
            "Prop relighting changed an unrelated Unity object or resource stream.")
    return written, {"assetId": asset, "member": member, "socket": socket, "sourceLightSha256": light,
                     "shaders": variants, "fur": fur_proof,
                     "untouchedObjects": len(original.keys() - staged.keys())}
