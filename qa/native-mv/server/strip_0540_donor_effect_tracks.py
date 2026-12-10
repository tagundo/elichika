"""Disconnect the borrowed SIFAS stage effects in the revised 0540 Android timelines."""

from hashlib import sha256

from prepare_sifac_0540_body_audio import check


_TIMELINES = {
    "editor": "370236725aaca28c1630211626b032e3dc012013ce62d20d1191728f77b532f9",
    "standalone": "f96f78fca55b36992062834a3194fa0848dab2a45bbf2d931c1626810e4e028c",
}
_COMPATIBLE_TIMELINES = {
    "editor": "e000448c3a79d915c4c62b7c933c52b4f423dba0ee9e4dd1a694fd6e5bd17080",
    "standalone": "731ad4918a626d77471f099811573565719365f8cdeb5f33d87a8f015a11b421",
}
_EXPERT = 949758238192587181
_CONTROL = -7610355299994275708
_BINDING = 9076657292248758659
_TIMELINE = 6060704302461423621
_STAGE_TRANSFORMS = 8837974936061373945
_STAGE_TRANSFORMS_PLAYABLE = 5705538520666895704
_STAGE_TRANSFORMS_CLIP = 4872086982821329771
_DONOR_ROOT = "/StageEffect/Expert/"
_SOURCE_CONTROL = _DONOR_ROOT + "Control/fx_stg_so2035_02_root"
_SOURCE_RIG = "/EntryPoint/Live/Stages/MainStage/Model/ElichikaStageRig"
_SUPPRESSION = ("/main_01_act", "/sub_01_act", "/HideStandingMicrophone")
_GROUPS = ("Ambient", "Animation", "Coloring", "OverlayEffect", "Control", "Flash Light", "Display", "Post", "Audience")


def _source_transforms(objects, pointer):
    check(pointer == {"m_FileID": 0, "m_PathID": _STAGE_TRANSFORMS},
          "The 0540 standalone source stage animation is missing.")
    track = objects[_STAGE_TRANSFORMS].read_typetree(check_read=True)
    clip, = track["m_Clips"]
    playable = objects[_STAGE_TRANSFORMS_PLAYABLE].read_typetree(check_read=True)
    check(track["m_Name"] == "fx_stg_so2035_02_root" and not track["m_Muted"] and not track["m_Children"]
          and track["m_Parent"] == {"m_FileID": 0, "m_PathID": _CONTROL}
          and clip["m_Start"] == 0 and 110.7 <= clip["m_Duration"] < 110.701
          and clip["m_Asset"] == {"m_FileID": 0, "m_PathID": _STAGE_TRANSFORMS_PLAYABLE}
          and playable["m_Clip"] == {"m_FileID": 0, "m_PathID": _STAGE_TRANSFORMS_CLIP}
          and objects[_STAGE_TRANSFORMS_CLIP].peek_name() == "ElichikaStageTransforms",
          "The standalone source stage animation does not match the imported rig.")


def strip_0540_donor_effect_tracks(raw, target, *, keep_suppression=True):
    """Keep stock group structure and stage suppression while pruning donor clips and bindings."""
    import UnityPy

    from member_prop_relighting import _fingerprints

    digest = sha256(raw).hexdigest()
    compatible = digest == _COMPATIBLE_TIMELINES.get(target)
    check(digest == _TIMELINES.get(target) or compatible and not keep_suppression,
          "Choose the pinned revised 0540 native timeline.")
    environment = UnityPy.load(raw)
    fingerprints, streams = _fingerprints(environment)
    objects = {obj.path_id: obj for obj in environment.objects}
    expert = objects[_EXPERT].read_typetree(check_read=True)
    groups = [(objects[link["m_PathID"]], objects[link["m_PathID"]].read_typetree(check_read=True))
              for link in expert["m_Children"]]
    check(expert["m_Name"] == "Expert" and tuple(tree["m_Name"] for _, tree in groups) == _GROUPS,
          "The 0540 stock stage effect group layout differs from the pinned timeline.")

    modified = []
    removed_tracks = []
    retained_tracks = []
    for obj, tree in groups:
        check(tree["m_Parent"] == {"m_FileID": 0, "m_PathID": _EXPERT} and not tree["m_Clips"],
              "The stock stage effect group contains an unexpected animation.")
        keep = []
        for link in tree["m_Children"]:
            child = objects[link["m_PathID"]].read_typetree(check_read=True)
            check(link["m_FileID"] == 0 and child["m_Parent"] == {"m_FileID": 0, "m_PathID": obj.path_id}
                  and not child["m_Children"], "The stage effect track is not a direct leaf of its donor group.")
            path = _DONOR_ROOT + tree["m_Name"] + "/" + child["m_Name"]
            if obj.path_id == _CONTROL and link["m_PathID"] == _STAGE_TRANSFORMS and target == "standalone":
                _source_transforms(objects, link)
                keep.append(link)
                retained_tracks.append(path)
            else:
                removed_tracks.append(path)
        if keep != tree["m_Children"]:
            tree["m_Children"] = keep
            obj.save_typetree(tree)
            modified.append(obj)

    check(retained_tracks == ([_SOURCE_CONTROL] if target == "standalone" else []),
          "Unexpected stage effect tracks remain in the 0540 original engine graph.")
    binding_object = objects[_BINDING]
    binding = binding_object.read_typetree(check_read=True)
    check(binding["m_Name"] == "so2035_expert.bindings", "The 0540 stage effect binding table differs.")
    removed_bindings = []
    kept_bindings = []
    for row in binding["bindingInfos"]:
        path = row["playableAssetPath"]
        if path in retained_tracks:
            check(row["bindObjectPath"] == _SOURCE_RIG, "The current source stage driver targets a different rig.")
        if path.startswith(_DONOR_ROOT) and path not in retained_tracks:
            check(row["bindObjectPath"] == "/EntryPoint/Live/Stages/MainStage"
                  or row["bindObjectPath"].startswith(("/EntryPoint/Live/Stages/MainStage/Effect/",
                                                       "/EntryPoint/Live/Cameras/MainCamera")),
                  "A stock stage effect binding unexpectedly targets an imported object.")
            removed_bindings.append(path)
        else:
            kept_bindings.append(row)
    suppressors = set(_SUPPRESSION)
    if compatible:
        from hide_0540_donor_effect_branches import _DONOR_BRANCHES

        suppressors.update(f"/HideDonorStage_{name}" for name in _DONOR_BRANCHES)
    check((not removed_tracks and not removed_bindings if compatible else bool(removed_tracks and removed_bindings))
          and suppressors <= {row["playableAssetPath"] for row in kept_bindings},
          "The 0540 stock stage effect tracks or initial visibility controls differ.")
    if not keep_suppression:
        owner = objects[_TIMELINE]
        timeline = owner.read_typetree(check_read=True)
        root_tracks = []
        removed_suppression = set()
        for link in timeline["m_Tracks"]:
            track = objects[link["m_PathID"]].read_typetree(check_read=True)
            path = "/" + track["m_Name"]
            if path in suppressors:
                check(not track["m_Clips"] and not track["m_Children"], "A donor suppression contains playable clips.")
                removed_suppression.add(path)
            else:
                root_tracks.append(link)
        check(removed_suppression == suppressors, "The 0540 visibility suppressors differ from the pinned layout.")
        timeline["m_Tracks"] = root_tracks
        owner.save_typetree(timeline)
        modified.append(owner)
        kept_bindings = [row for row in kept_bindings if row["playableAssetPath"] not in removed_suppression]
    binding["bindingInfos"] = kept_bindings
    binding_object.save_typetree(binding)
    modified.append(binding_object)

    for obj in modified:
        fingerprints[(obj.assets_file.name, obj.path_id)] = sha256(obj.data).digest()
    output = environment.file.save(packer="lz4")
    check(_fingerprints(UnityPy.load(output)) == (fingerprints, streams),
          "The stock effect cleanup changed unrelated Timeline objects or resource streams.")
    return output, {"timelineSha256": sha256(output).hexdigest(), "removedTracks": removed_tracks,
                    "removedBindings": removed_bindings, "retainedStageTracks": retained_tracks,
                    "retainedSuppression": list(_SUPPRESSION) if keep_suppression else []}
