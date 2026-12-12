"""Build the neutral stage-effect prefab shell the original client requires (first made for 0540).

The shell is song-independent: from the stock '`fg' prefab (the 12035 / so2035 stage effect, pinned per platform by
SOURCE_SHA256) it keeps only the native LiveCoreStageEffect and LiveCoreStageAmbient on an empty root (no effect,
display, light, prop or material), 3069 bytes per platform. Every hand-made pack (0540 R29, Daring R18c, 0550 R6,
Susume R19, the last on the 10015 group template) ships these exact bytes, and every bulk port binds them under its
own key (sifac_port_effects.SHELL_RULE); only the stage_effect key differs per song, never the bundle.
"""

from hashlib import sha256

import UnityPy


SOURCE_SHA256 = {
    "android": "ebdb7fbdf46bdad2ba9bf2a5c333f2b1f474d1aff61f63bc1a1198ba9cfe2acd",
    "ios": "563f217cec25139673f9e8bdaf86b79214cff33a0b477fefe2b48934c01b13d7",
}
_PLATFORM = {"android": 13, "ios": 9}
_SOURCE_CAB = "CAB-0a68a4f2182a7fcfbbc188d2ec73bc62"
_BUNDLE_NAME = "elichika_live_9300001_stage_effect.prefab.unity3d"
_CAB = "CAB-" + sha256(_BUNDLE_NAME.encode("ascii")).hexdigest()[:32]
_CONTAINER_PATH = "assets/llas/resources/live/stages/bg0006/bg0006_01_fx_so2035_ex.prefab"
_ROOT_NAME = "bg0006_01_fx_so2035_ex"
_NULL = {"m_FileID": 0, "m_PathID": 0}
_ARRAYS = ("colorings", "flashlights", "displays", "axisBillboards", "spotLightShaftPrefabs",
           "penlights", "memberShadowPrefabs", "Props")
_SCRIPTS = {"LiveCoreStageEffect", "LiveCoreStageAmbient"}


def _read_objects(file):
    bundle, = [obj for obj in file.objects.values() if obj.type.name == "AssetBundle"]
    bundle_tree = bundle.read_typetree(check_read=True)
    (path, entry), = bundle_tree["m_Container"]
    if path != _CONTAINER_PATH or entry["asset"]["m_FileID"] or bundle_tree["m_IsStreamedSceneAssetBundle"]:
        raise ValueError("The 0540 stage-effect bundle must expose its local prefab.")
    root = file.objects[entry["asset"]["m_PathID"]]
    root_tree = root.read_typetree(check_read=True)
    if root.type.name != "GameObject" or root_tree["m_Name"] != _ROOT_NAME or not root_tree["m_IsActive"]:
        raise ValueError("The 0540 stage-effect prefab must have its active root.")
    components = [row["component"] for row in root_tree["m_Component"]]
    if len(components) != 3 or any(pointer["m_FileID"] for pointer in components):
        raise ValueError("The 0540 stage-effect prefab must have three local root components.")
    transform, *behaviours = [file.objects[pointer["m_PathID"]] for pointer in components]
    scripts = [obj.read().m_Script.read() for obj in behaviours]
    if (transform.type.name != "Transform" or transform.read_typetree(check_read=True)["m_Father"] != _NULL
            or {script.m_ClassName for script in scripts} != _SCRIPTS
            or any(script.m_Namespace != "LLAS.Scene.Live.Components" or script.m_AssemblyName != "Assembly-CSharp.dll"
                   for script in scripts)):
        raise ValueError("The 0540 stage-effect prefab has unexpected native component types.")
    by_class = dict(zip((script.m_ClassName for script in scripts), behaviours))
    effect, ambient = by_class["LiveCoreStageEffect"], by_class["LiveCoreStageAmbient"]
    effect_tree = effect.read_typetree(check_read=True)
    ambient_tree = ambient.read_typetree(check_read=True)
    if (effect_tree["ambient"] != {"m_FileID": 0, "m_PathID": ambient.path_id}
            or any(tree["m_GameObject"] != entry["asset"] or not tree["m_Enabled"] or tree["m_Script"]["m_FileID"]
                   for tree in (effect_tree, ambient_tree))):
        raise ValueError("The native stage-effect and ambient connections do not match 0540.")
    return bundle, root, transform, effect, ambient


def _keep_objects(file, objects):
    # Unity 2018 serialized files use local script and class type table indices.
    # Remap retained entries together so unused script IDs cannot point to deleted objects.
    keep = {obj.path_id for obj in objects}
    type_indices = sorted({obj.type_id for obj in objects})
    script_indices = sorted({file.types[i].script_type_index for i in type_indices} - {-1})
    types = {old: new for new, old in enumerate(type_indices)}
    scripts = {old: new for new, old in enumerate(script_indices)}
    file.types = [file.types[i] for i in type_indices]
    file.script_types = [file.script_types[i] for i in script_indices]
    if any(s.local_serialized_file_index or s.local_identifier_in_file not in keep for s in file.script_types):
        raise ValueError("The retained native scripts need local MonoScript objects.")
    for typ in file.types:
        if typ.script_type_index >= 0:
            typ.script_type_index = scripts[typ.script_type_index]
    for obj in objects:
        obj.type_id = types[obj.type_id]
    file.objects = {obj.path_id: obj for obj in objects}
    file.externals = []


def build_neutral_stage_effect(raw: bytes) -> tuple[bytes, dict]:
    """Return a draw-free stock-compatible prefab and a read-back receipt for either platform."""
    source_sha = sha256(raw).hexdigest()
    platform = next((name for name, digest in SOURCE_SHA256.items() if digest == source_sha), None)
    if platform is None:
        raise ValueError("Choose the exact decrypted GL Android or iOS 0540 stage-effect prefab.")
    environment = UnityPy.load(raw)
    file, = environment.assets
    if (file.name != _SOURCE_CAB or int(file.target_platform) != _PLATFORM[platform]
            or file.header.version != 17 or set(environment.file.files) != {_SOURCE_CAB, f"{_SOURCE_CAB}.resS"}):
        raise ValueError("The original 0540 stage-effect serialization is unexpected.")
    bundle, root, transform, effect, ambient = _read_objects(file)
    bundle_tree = bundle.read_typetree(check_read=True)
    transform_tree = transform.read_typetree(check_read=True)
    effect_tree = effect.read_typetree(check_read=True)
    ambient_tree = ambient.read_typetree(check_read=True)
    scripts = [file.objects[tree["m_Script"]["m_PathID"]] for tree in (effect_tree, ambient_tree)]
    initial_objects = len(file.objects)

    transform_tree["m_Children"] = []
    for field in _ARRAYS:
        effect_tree[field] = []
    effect_tree.update(displayCamera=_NULL, displayCameraRTSize=0, spotLightAreaPrefab=_NULL)
    ambient_tree["materials"] = []
    for obj, tree in ((transform, transform_tree), (effect, effect_tree), (ambient, ambient_tree)):
        obj.save_typetree(tree)

    contents = [root, transform, effect, ambient, *scripts]
    preload = [{"m_FileID": 0, "m_PathID": obj.path_id} for obj in contents]
    _, entry = bundle_tree["m_Container"][0]
    entry.update(preloadIndex=0, preloadSize=len(preload))
    bundle_tree.update(m_Name=_BUNDLE_NAME, m_AssetBundleName=_BUNDLE_NAME, m_PreloadTable=preload, m_Dependencies=[])
    bundle.save_typetree(bundle_tree)
    _keep_objects(file, [bundle, *contents])
    file.name = _CAB
    environment.file.files = {_CAB: file}
    result = environment.file.save(packer="lz4")

    verified = UnityPy.load(result)
    read_file, = verified.assets
    read_bundle, _, read_transform, read_effect, read_ambient = _read_objects(read_file)
    if (list(verified.file.files) != [_CAB] or read_file.name != _CAB or int(read_file.target_platform) != _PLATFORM[platform]
            or read_file.externals or set(read_file.objects) != set(file.objects)
            or read_bundle.read_typetree(check_read=True) != bundle_tree
            or read_transform.read_typetree(check_read=True) != transform_tree
            or read_effect.read_typetree(check_read=True) != effect_tree
            or read_ambient.read_typetree(check_read=True) != ambient_tree):
        raise ValueError("The neutral 0540 stage-effect prefab failed UnityFS read-back.")
    return result, {
        "platform": platform, "sourceSha256": source_sha, "sha256": sha256(result).hexdigest(),
        "bytes": len(result), "cab": _CAB, "prefab": _CONTAINER_PATH,
        "nativeComponents": sorted(_SCRIPTS), "objects": len(read_file.objects),
        "removedObjects": initial_objects - len(read_file.objects), "renderers": 0, "dependencies": 0,
    }
