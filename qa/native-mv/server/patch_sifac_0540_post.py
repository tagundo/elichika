"""Disconnect known stock song effects from the 0540 Timeline."""

import argparse
from pathlib import Path

import UnityPy

from live_install_core import encrypt_bytes


POST_GROUP = 4788629120840872963
_EXPERT_GROUP = 949758238192587181
_STAGE_EFFECT_GROUP = -6437739837483814553
_DONOR_TRACKS = (
    (4380900939543561488, "DOF", "LiveDepthOfFieldTrack", 43),
    (538672006756292289, "Bloom", "LiveBloomTrack", 44),
    (35837264732077957, "Flare1", "LiveFlareTrack", 39),
    (5223286242263805332, "Flare2", "LiveFlareTrack", 18),
    (373673290789368242, "Flare3", "LiveFlareTrack", 13),
)
_STAGE_DONORS = (
    (-7610355299994275708, "Control", 9004818896601932074, "Particle", "CustomControlTrack", 6,
     5523585763415600478),
    (1372934164785700522, "Display", -2949950957942678842, "dis_pattern_01", "CustomControlTrack", 3,
     -370567539457236771),
    (2545793468448213203, "Flash Light", 416652096012520246, "Live Flash Light Track", "LiveFlashLightTrack", 19,
     -4678759087284428348),
)


def _pointer(path_id):
    return {"m_FileID": 0, "m_PathID": path_id}


def _track(objects, path_id, name, native_class):
    obj = objects.get(path_id)
    if obj is None or obj.type.name != "MonoBehaviour" or obj.read().m_Script.read().m_ClassName != native_class:
        raise ValueError(f"The 0540 donor Timeline is missing {native_class} {name}.")
    tree = obj.read_typetree(check_read=True)
    if tree["m_Name"] != name:
        raise ValueError(f"The 0540 donor Timeline has an unexpected track name for {name}.")
    return obj, tree


def remove_donor_post_tracks(objects):
    """Remove only the five verified donor tracks from the native output graph."""
    group, post = _track(objects, POST_GROUP, "Post", "GroupTrack")
    _, expert = _track(objects, _EXPERT_GROUP, "Expert", "GroupTrack")
    _, stage = _track(objects, _STAGE_EFFECT_GROUP, "StageEffect", "GroupTrack")
    expected_children = [_pointer(path_id) for path_id, *_ in _DONOR_TRACKS]
    if (post["m_Parent"] != _pointer(_EXPERT_GROUP) or _pointer(POST_GROUP) not in expert["m_Children"]
            or expert["m_Parent"] != _pointer(_STAGE_EFFECT_GROUP)
            or _pointer(_EXPERT_GROUP) not in stage["m_Children"]
            or post["m_Clips"] or post["m_Children"] not in ([], expected_children)):
        raise ValueError("The 0540 donor Timeline has an unexpected StageEffect/Expert/Post layout.")
    for path_id, name, native_class, clips in _DONOR_TRACKS:
        _, track = _track(objects, path_id, name, native_class)
        if (track["m_Parent"] != _pointer(POST_GROUP) or track["m_Children"]
                or len(track["m_Clips"]) != clips):
            raise ValueError(f"The 0540 donor Timeline has unexpected post-effect content in {name}.")
    if not post["m_Children"]:
        return False

    # At High and Max, LiveQualityOperator unmutes every direct child of Post.
    # Disconnect the inherited tracks while leaving the 0540 camera and source stage effects intact.
    post["m_Children"] = []
    group.save_typetree(post)
    return True


def remove_donor_stage_tracks(objects):
    """Disconnect the stock sparks, display clouds, and flash light cues only."""
    _, expert = _track(objects, _EXPERT_GROUP, "Expert", "GroupTrack")
    groups = []
    for group_id, category, track_id, name, native_class, clips, effect_clip in _STAGE_DONORS:
        group, state = _track(objects, group_id, category, "GroupTrack")
        _, track = _track(objects, track_id, name, native_class)
        effect = _pointer(track_id)
        children = state["m_Children"]
        if (state["m_Parent"] != _pointer(_EXPERT_GROUP) or _pointer(group_id) not in expert["m_Children"]
                or track["m_Parent"] != _pointer(group_id) or track["m_Children"] or children.count(effect) > 1
                or len(track["m_Clips"]) != clips
                or not any(clip["m_Asset"] == _pointer(effect_clip) for clip in track["m_Clips"])):
            raise ValueError(f"The 0540 donor Timeline has an unexpected StageEffect/Expert/{category}/{name} layout.")
        if effect in children:
            groups.append((group, {**state, "m_Children": [child for child in children if child != effect]}))
    for group, revised in groups:
        group.save_typetree(revised)
    return bool(groups)


def patch_encrypted_timeline(encrypted, *, stage_effects=False):
    raw = encrypt_bytes(encrypted)
    if not raw.startswith(b"UnityFS\x00"):
        raise ValueError("Expected an encrypted 0540 Unity timeline bundle.")
    scene = UnityPy.load(raw)
    objects = {obj.path_id: obj for obj in scene.objects}
    post_changed = remove_donor_post_tracks(objects)
    stage_changed = stage_effects and remove_donor_stage_tracks(objects)
    return encrypt_bytes(scene.file.save(packer="lz4")) if post_changed or stage_changed else encrypted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timeline", type=Path, help="Encrypted 0540 timeline from the editor or standalone profile")
    parser.add_argument("output", type=Path, help="New encrypted timeline")
    parser.add_argument("--stage-effects", action="store_true", help="Also detach the stock song's stage effects.")
    args = parser.parse_args()
    revised = patch_encrypted_timeline(args.timeline.read_bytes(), stage_effects=args.stage_effects)
    with args.output.open("xb") as stream:
        stream.write(revised)


if __name__ == "__main__":
    main()
