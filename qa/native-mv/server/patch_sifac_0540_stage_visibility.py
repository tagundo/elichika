"""Keep the 0540 donor microphone and two donor display boards inactive."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import UnityPy
from UnityPy.files.ObjectReader import ObjectReader

from live_install_core import encrypt_bytes
from stage_timeline_transforms import BINDINGS, TIMELINE_CAB, pptr


SOURCE_SHA256 = {
    "editor": "dea71c6d13a3cfed1a19548011dad5771c9e0bac24f9065ae7e4eae27165169e",
    "standalone": "7ab3791efee9ecc86ea702cfe396de4af4d29f10405e3f97e5e8f8be9538234c",
}
_TIMELINE = 6060704302461423621
_DISPLAY = 1372934164785700522
_BUNDLE = 1
_DISPLAY_GROUP = "/StageEffect/Expert/Display"
_EFFECT = "/EntryPoint/Live/Stages/MainStage/Effect"
_DISPLAYS = ((-8360489750823265365, "main_01"), (3047129474694764237, "sub_01"))
_MIC_TRACK = "HideStandingMicrophone"
_MIC_PATH = f"{_EFFECT}/fx_stg_so2035_01/root/microphone"


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _tree(objects, path_id, script, name=None):
    obj = objects[path_id]
    _require(obj.type.name == "MonoBehaviour" and obj.read().m_Script.read().m_ClassName == script,
             f"The original 0540 Timeline needs its {script} object.")
    tree = obj.read_typetree(check_read=True)
    _require(name is None or tree["m_Name"] == name, f"Unexpected original 0540 {script} name.")
    return tree


def _inactive_track(template, name):
    # Unity Timeline in GL compiles an unmuted ActivationTrack with no clips.
    # Its mixer sets the target inactive whenever there is no positive input
    # weight. Inactive (1) also keeps it hidden when the graph is destroyed.
    # Root tracks bypass the game's quality-specific Display category mutes.
    return {**template, "m_Name": name, "m_Parent": pptr(_TIMELINE), "m_Muted": False,
            "m_Clips": [], "m_PostPlaybackState": 1}


def _add_track(file, template, path_id, tree):
    obj = ObjectReader(assets_file=file, reader=template.reader, path_id=path_id, type_id=template.type_id,
                       serialized_type=template.serialized_type, class_id=template.class_id, type=template.type,
                       byte_start=template.byte_start, byte_size=template.byte_size,
                       is_destroyed=template.is_destroyed, is_stripped=template.is_stripped)
    obj.save_typetree(tree)
    file.objects[path_id] = obj


def patch_encrypted_timeline(encrypted, *, target):
    """Patch either exact R8 profile, returning an encrypted timeline and a read-back receipt."""
    _require(target in SOURCE_SHA256 and sha256(encrypted).hexdigest() == SOURCE_SHA256[target],
             "Choose the exact R8 timeline for this profile.")
    env = UnityPy.load(encrypt_bytes(encrypted))
    file, = env.assets
    _require(file.name.casefold() == TIMELINE_CAB.casefold() and int(file.target_platform) == 13,
             "The 0540 Timeline CAB or Android platform is unexpected.")
    objects = file.objects
    timeline = _tree(objects, _TIMELINE, "TimelineAsset", "so2035_expert")
    group = _tree(objects, _DISPLAY, "GroupTrack", "Display")
    bindings = _tree(objects, BINDINGS, "TimelineAssetBindingInfo")
    bundle = objects[_BUNDLE].read_typetree(check_read=True)
    stream_name = f"{TIMELINE_CAB}.resS"
    stream = env.file.files[stream_name].bytes
    _require(bindings["timelineAsset"] == pptr(_TIMELINE), "The original 0540 Timeline binding is invalid.")
    (_, entry), = bundle["m_Container"]
    preload = bundle["m_PreloadTable"]
    _require(objects[_BUNDLE].type.name == "AssetBundle" and entry["asset"] == pptr(BINDINGS)
             and entry["preloadIndex"] == 0 and entry["preloadSize"] == len(preload)
             and bundle["m_MainAsset"]["preloadSize"] == 0,
             "The original 0540 Timeline preload table has an unexpected layout.")
    original_objects = dict(objects)
    changed = {}
    rebound = []

    for path_id, name in _DISPLAYS:
        track_name = f"{name}_act"
        tree = _tree(objects, path_id, "ActivationTrack", track_name)
        row, = [row for row in bindings["bindingInfos"]
                if row["playableAssetPath"] == f"{_DISPLAY_GROUP}/{track_name}"]
        original_target = f"{_EFFECT}/dis_01/{name}"
        pointer = pptr(path_id)
        _require(row["bindObjectPath"] == original_target and row["bindReferenceType"] == 0
                 and row["playableAssetTypeName"].startswith("UnityEngine.Timeline.ActivationTrack, ")
                 and row["bindObjectTypeName"].startswith("UnityEngine.GameObject, ")
                 and tree["m_Parent"] == pptr(_DISPLAY) and not tree["m_Children"] and len(tree["m_Clips"]) == 1
                 and group["m_Children"].count(pointer) == 1 and pointer not in timeline["m_Tracks"],
                 "The original 0540 display activation track layout is unexpected.")
        group["m_Children"].remove(pointer)
        timeline["m_Tracks"].append(pointer)
        changed[path_id] = _inactive_track(tree, track_name)
        row["playableAssetPath"] = f"/{track_name}"
        rebound.append(row)

    mic_id = max(objects) + 1
    _require(mic_id < 1 << 63, "The 0540 Timeline has no available local object ID.")
    mic_binding = {**rebound[0], "playableAssetPath": f"/{_MIC_TRACK}", "bindObjectPath": _MIC_PATH}
    bindings["bindingInfos"].append(mic_binding)
    rebound.append(mic_binding)
    timeline["m_Tracks"].append(pptr(mic_id))
    preload.append(pptr(mic_id))
    entry["preloadSize"] = len(preload)
    template_id = _DISPLAYS[0][0]
    changed.update({_TIMELINE: timeline, _DISPLAY: group, BINDINGS: bindings, _BUNDLE: bundle,
                    mic_id: _inactive_track(changed[template_id], _MIC_TRACK)})
    _add_track(file, objects[template_id], mic_id, changed[mic_id])
    for path_id, tree in changed.items():
        if path_id != mic_id:
            objects[path_id].save_typetree(tree)

    raw = env.file.save(packer="lz4")
    reopened = UnityPy.load(raw)
    reread, = reopened.assets
    _require(set(reread.objects) == {*original_objects, mic_id}
             and reopened.file.files[stream_name].bytes == stream
             and all(reread.objects[path_id].read_typetree(check_read=True) == tree for path_id, tree in changed.items())
             and all(reread.objects[path_id].get_raw_data() == original.get_raw_data()
                     for path_id, original in original_objects.items() if path_id not in changed),
             "The native 0540 visibility bindings did not round-trip or another object changed.")
    result = encrypt_bytes(raw)
    return result, {"target": target, "sha256": sha256(result).hexdigest(),
                    "inactivePaths": [row["bindObjectPath"] for row in rebound],
                    "otherObjectsUnchanged": len(original_objects) - len(changed) + 1}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timeline", type=Path, help="Exact encrypted R8 Timeline")
    parser.add_argument("output", type=Path, help="New encrypted Timeline")
    parser.add_argument("--target", choices=tuple(SOURCE_SHA256), required=True)
    args = parser.parse_args()
    result, receipt = patch_encrypted_timeline(args.timeline.read_bytes(), target=args.target)
    with args.output.open("xb") as stream:
        stream.write(result)
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
