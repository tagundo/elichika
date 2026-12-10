"""Build a private one-clip CAB for the in-memory Android GL camera proof."""
from argparse import ArgumentParser
from copy import copy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from prepare_edited_timeline_fixture import CAMERA_TRACK, add_camera_edit, load_stock_bundle, track

CLIP_ID = -796699143878612118
CLIP_NAME = "so2035_0000f_0442f_camera"
SCRIPT_ID = 1361218169421842998
ASSET_PATH = f"assets/elichika/ephemeral/{CLIP_NAME}.anim"


def ptr(path_id):
    return {"m_FileID": 0, "m_PathID": path_id}


def make_camera_proof(stock_bytes, edited_bytes=None, *, stock_script_binding=False):
    import UnityPy
    from webtools.core.mv_studio_timeline import export_timeline, parse_timeline

    original = parse_timeline(stock_bytes, "camera-proof-stock")
    edited_bytes = edited_bytes or add_camera_edit(stock_bytes, original, export_timeline)
    updated = parse_timeline(edited_bytes, "camera-proof-edited")
    stock_source = track(original, CAMERA_TRACK)["events"][0]
    new_source = track(updated, CAMERA_TRACK)["events"][0]
    before, after = stock_source["values"]["keyframes"], new_source["values"]["keyframes"]
    assert stock_source["label"] == new_source["label"] == "0_442"
    assert stock_source["start"] == new_source["start"] == 0
    assert stock_source["duration"] == new_source["duration"]
    assert len(before) == len(after) == 443
    for stock_frame, edited_frame in zip(before, after):
        assert stock_frame["time"] == edited_frame["time"] and stock_frame["position"] == edited_frame["position"]
        assert all(abs(a - b) < 1e-7 for a, b in zip(stock_frame["rotation"], edited_frame["rotation"]))
        assert abs(edited_frame["fov"] - stock_frame["fov"] - 2.0) < 1e-6

    environment = UnityPy.load(edited_bytes)
    bundle, = environment.files.values()
    clip, = (obj for obj in environment.objects if obj.path_id == CLIP_ID)
    asset, script = (clip.assets_file.objects[path_id] for path_id in (1, SCRIPT_ID))
    serialized = clip.assets_file
    assert [obj.type.name for obj in (asset, clip, script)] == ["AssetBundle", "AnimationClip", "MonoScript"]
    assert serialized.header.version == 17 and all(obj.serialized_type.script_type_index == -1 for obj in (asset, clip, script))
    script_value = script.read_typetree()
    assert (script_value["m_ClassName"], script_value["m_Namespace"], script_value["m_AssemblyName"]) == (
        "LiveCoreCameraWork", "LLAS.Scene.Live.Components", "Assembly-CSharp.dll"
    )
    clip_value = clip.read_typetree()
    assert clip_value["m_Name"] == CLIP_NAME and not clip_value["m_Legacy"]
    assert not clip_value["m_Events"] and not clip_value["m_PPtrCurves"]
    bindings = clip_value["m_ClipBindingConstant"]
    assert not bindings["pptrCurveMapping"]
    assert [entry["script"] for entry in bindings["genericBindings"]] == [ptr(0), ptr(0), ptr(SCRIPT_ID)]
    assert bindings["genericBindings"][2]["attribute"] == 2282594708
    clip_raw = clip.get_raw_data()
    script_reference = ptr(SCRIPT_ID)
    dependencies, externals = [], []
    extra_objects = [script]
    if stock_script_binding:
        # Reuse the already-loaded original archive's MonoScript instance
        # for the clipFov binding, without changing that original archive.
        stock = UnityPy.load(stock_bytes)
        stock_root, = (obj for obj in stock.objects if obj.path_id == 1 and obj.type.name == "AssetBundle")
        stock_file = stock_root.assets_file
        stock_bundle_name = stock_root.read_typetree()["m_AssetBundleName"]
        assert stock_file.name == "CAB-2b0f3449d98ea2679bdee5e841dc2315"
        assert stock_bundle_name == "so2035_expert.bindings.unity3d"
        assert stock_file.objects[SCRIPT_ID].get_raw_data() == script.get_raw_data()
        reference = copy(stock_file.externals[0])
        archive = stock_file.name.lower()
        assert reference.type == 0 and reference.guid == bytes(16)
        reference.path = f"archive:/{archive}/{archive}"
        externals.append(reference)
        dependencies.append(stock_bundle_name)
        script_reference["m_FileID"] = 1
        bindings["genericBindings"][2]["script"] = script_reference
        clip.save_typetree(clip_value)
        identity = sha256(b"elichika-camera-proof-linked\0" + clip_raw + stock_file.name.encode()).hexdigest()
        extra_objects = []
    else:
        identity = sha256(b"elichika-camera-proof\0" + clip_raw + script.get_raw_data()).hexdigest()
    cab_name = "CAB-" + identity[:32]
    asset_name = "elichika_camera_" + identity[32:56]
    assert cab_name not in bundle.files

    asset_ref = {"preloadIndex": 0, "preloadSize": 2, "asset": ptr(3)}
    root = asset.read_typetree()
    root.update(m_Name=asset_name, m_AssetBundleName=asset_name, m_Dependencies=dependencies, m_SceneHashes=[],
                m_PreloadTable=[script_reference, ptr(3)], m_Container=[(ASSET_PATH, asset_ref)], m_MainAsset=asset_ref)
    asset.save_typetree(root)
    clip.path_id = 3
    serialized.objects = {obj.path_id: obj for obj in (asset, clip, *extra_objects)}
    serialized.types = [obj.serialized_type for obj in serialized.objects.values()]
    for index, obj in enumerate(serialized.objects.values()):
        obj.type_id = index
    serialized.script_types = []
    serialized.externals = externals
    serialized.name = cab_name
    bundle.files = {cab_name: serialized}
    output = bundle.save(packer="none")

    checked = UnityPy.load(output)
    rebuilt_bundle, = checked.files.values()
    rebuilt, = rebuilt_bundle.files.values()
    assert list(rebuilt_bundle.files) == [cab_name]
    assert len(rebuilt.types) == len(serialized.types) and not rebuilt.script_types
    assert [entry.path for entry in rebuilt.externals] == [entry.path for entry in externals]
    assert set(rebuilt.objects) == set(serialized.objects)
    rewritten = rebuilt.objects[3]
    if stock_script_binding:
        assert rewritten.read_typetree() == clip_value
    else:
        assert rewritten.get_raw_data() == clip_raw
    main = rebuilt.objects[1].read_typetree()
    assert main["m_Container"] == [(ASSET_PATH, asset_ref)] and main["m_MainAsset"] == asset_ref
    assert main["m_PreloadTable"] == [script_reference, ptr(3)] and main["m_Dependencies"] == dependencies

    return output, {
        "region": "gl", "platform": "android", "assetId": 1203503, "liveMasterId": 12035, "cab": cab_name,
        "cabSha256": sha256(output).hexdigest(), "cabBytes": len(output),
        "clipBytesSha256": sha256(rewritten.get_raw_data()).hexdigest(), "originalTimelineSha256": sha256(stock_bytes).hexdigest(),
        "editedTimelineSha256": sha256(edited_bytes).hexdigest(), "clip": CLIP_NAME, "assetPath": ASSET_PATH,
        "expectedStockFov": before[0]["fov"], "expectedEditedFov": after[0]["fov"], "keyframes": len(before),
        "stockScriptArchive": externals[0].path if externals else None,
    }


def main():
    parser = ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--stock-timeline", type=Path)
    source.add_argument("--stock-cache", type=Path)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--camera-timeline", type=Path)
    parser.add_argument("--stock-script-binding", action="store_true",
                        help="Reference the MonoScript in the active original timeline CAB.")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.stock_cache and not args.catalog:
        parser.error("--stock-cache requires --catalog")
    if args.output.exists() or args.output.is_symlink():
        parser.error("Use a fresh private output directory.")
    stock = load_stock_bundle(args)
    edited = args.camera_timeline.read_bytes() if args.camera_timeline else None
    cab, receipt = make_camera_proof(stock, edited, stock_script_binding=args.stock_script_binding)
    with TemporaryDirectory(prefix=".native-camera-proof-", dir=args.output.parent) as temporary:
        staging = Path(temporary) / "camera-proof"
        staging.mkdir(mode=0o700)
        (staging / "camera-proof.unity").write_bytes(cab)
        (staging / "camera-proof-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
        staging.rename(args.output)
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
