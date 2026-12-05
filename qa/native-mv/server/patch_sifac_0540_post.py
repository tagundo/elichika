"""Disconnect the stock song's camera post-effects from the 0540 Timeline."""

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


def patch_encrypted_timeline(encrypted):
    raw = encrypt_bytes(encrypted)
    if not raw.startswith(b"UnityFS\x00"):
        raise ValueError("Expected an encrypted 0540 Unity timeline bundle.")
    scene = UnityPy.load(raw)
    if not remove_donor_post_tracks({obj.path_id: obj for obj in scene.objects}):
        return encrypted
    return encrypt_bytes(scene.file.save(packer="lz4"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("timeline", type=Path, help="Encrypted 0540 timeline from the editor or standalone profile")
    parser.add_argument("output", type=Path, help="New encrypted timeline")
    args = parser.parse_args()
    revised = patch_encrypted_timeline(args.timeline.read_bytes())
    with args.output.open("xb") as stream:
        stream.write(revised)


if __name__ == "__main__":
    main()
