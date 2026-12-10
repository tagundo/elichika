"""Disable the donor effect prefab's branches for 0540 on existing Android builds."""

from hashlib import sha256

from patch_sifac_0540_stage_visibility import _add_track, _inactive_track, _tree, _TIMELINE
from prepare_sifac_0540_body_audio import check
from stage_timeline_transforms import BINDINGS, TIMELINE_CAB, pptr


_STRIPPED_TIMELINES = {
    "editor": "2cf79dbd7ded4e784404e1e5d86d4b6086fa2c52979a9ee8a2330751437882b0",
    "standalone": "27300b621cb0024297778acdb7748539403b7c9079500560bf798116bd790d3b",
}
_BUNDLE = 1
_TEMPLATE = -8360489750823265365
_EFFECT = "/EntryPoint/Live/Stages/MainStage/Effect"
# Direct child names of bg0006_01_fx_so2035_ex in the pinned delkx5 effect section.
_DONOR_BRANCHES = ("dis_01", "fla_01", "led_l01", "led_p01", "lit_01", "aud_root",
                   "fx_ove_so2035_01", "fx_stg_so2035_01", "fx_stg_so2035_02")


def hide_0540_donor_effect_branches(raw, target):
    """Clone the verified empty ActivationTrack for each donor-only prefab branch."""
    import UnityPy

    from member_prop_relighting import _fingerprints

    check(sha256(raw).hexdigest() == _STRIPPED_TIMELINES.get(target),
          "Choose the exact 0540 timeline after removing the stock effect tracks.")
    environment = UnityPy.load(raw)
    file, = environment.assets
    check(file.name.casefold() == TIMELINE_CAB.casefold() and int(file.target_platform) == 13,
          "The 0540 timeline bundle is not the pinned Android asset.")
    objects = file.objects
    timeline = _tree(objects, _TIMELINE, "TimelineAsset", "so2035_expert")
    binding = _tree(objects, BINDINGS, "TimelineAssetBindingInfo", "so2035_expert.bindings")
    template = _tree(objects, _TEMPLATE, "ActivationTrack", "main_01_act")
    template_row, = (row for row in binding["bindingInfos"] if row["playableAssetPath"] == "/main_01_act")
    bundle = objects[_BUNDLE].read_typetree(check_read=True)
    preload = bundle["m_PreloadTable"]
    (_, entry), = bundle["m_Container"]
    check(timeline["m_Tracks"].count(pptr(_TEMPLATE)) == 1 and template == _inactive_track(template, "main_01_act")
          and not template["m_Children"] and binding["timelineAsset"] == pptr(_TIMELINE)
          and template_row["bindObjectPath"] == f"{_EFFECT}/dis_01/main_01" and template_row["bindReferenceType"] == 0
          and template_row["playableAssetTypeName"].startswith("UnityEngine.Timeline.ActivationTrack, ")
          and template_row["bindObjectTypeName"].startswith("UnityEngine.GameObject, ")
          and objects[_BUNDLE].type.name == "AssetBundle" and entry["asset"] == pptr(BINDINGS)
          and entry["preloadIndex"] == 0 and entry["preloadSize"] == len(preload)
          and bundle["m_MainAsset"]["preloadSize"] == 0,
          "The original 0540 activation template or bundle preload table differs.")

    fingerprints, streams = _fingerprints(environment)
    next_id = max(objects) + 1
    check(next_id + len(_DONOR_BRANCHES) <= 1 << 63, "The 0540 timeline has no available local track IDs.")
    existing_paths = {row["playableAssetPath"] for row in binding["bindingInfos"]}
    rebound = []
    for branch in _DONOR_BRANCHES:
        name = f"HideDonorStage_{branch}"
        path = f"/{name}"
        check(path not in existing_paths, "The 0540 timeline already contains a donor visibility track.")
        row = {**template_row, "playableAssetPath": path, "bindObjectPath": f"{_EFFECT}/{branch}"}
        _add_track(file, objects[_TEMPLATE], next_id, _inactive_track(template, name))
        fingerprints[(file.name, next_id)] = sha256(objects[next_id].data).digest()
        timeline["m_Tracks"].append(pptr(next_id))
        preload.append(pptr(next_id))
        binding["bindingInfos"].append(row)
        rebound.append(row["bindObjectPath"])
        next_id += 1
    entry["preloadSize"] = len(preload)
    for path_id, tree in ((_TIMELINE, timeline), (BINDINGS, binding), (_BUNDLE, bundle)):
        objects[path_id].save_typetree(tree)
        fingerprints[(file.name, path_id)] = sha256(objects[path_id].data).digest()

    output = environment.file.save(packer="lz4")
    check(_fingerprints(UnityPy.load(output)) == (fingerprints, streams),
          "The donor visibility fallback changed another Timeline object or resource stream.")
    return output, {"timelineSha256": sha256(output).hexdigest(), "inactiveDonorPaths": rebound}
