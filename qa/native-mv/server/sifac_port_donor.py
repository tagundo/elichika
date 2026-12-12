"""Remove template playback data before P9, then recheck all tracks in the installed payload."""

import re
from collections import Counter

from sifac_port_group_timeline import _binding_rows, _graph

RIM_PLAYABLES = {"LiveRimlightClip", "LivePropRimlightClip"}
FACE = {"MemberEyeTrack", "MemberGazeTrack", "MemberLipSyncTrack"}


def owned(kind, path, enabled, slot):
    # P10 replaces the ambient playable. Keep its template until that happens.
    if kind == "LiveMemberAmbientTrack":
        return path.startswith("/MemberEffect/")
    if kind == "AnimationTrack" and (path == slot or path.startswith(slot + "/ElichikaTake/")):
        return True
    if not enabled:
        return False
    if kind == "AnimationTrack":
        return (
            path == "/CameraMotion/Camera1"
            or re.fullmatch(r"/MemberMotion/Member[1-9][0-9]*", path) is not None
        )
    return kind in FACE and re.match(r"^/Member[1-9][0-9]*/", path) is not None


def foreign_tracks(names, tracks, reachable, paths, slot):
    if not slot or not slot.startswith("/StageEffect/"):
        raise ValueError("Need the composed stage track for donor cleanup.")
    return {
        pid
        for pid in tracks
        if names[pid] != "GroupTrack"
        and not (pid in reachable and owned(names[pid], paths[pid], not reachable[pid], slot))
    }


def strip(raw, slot):
    env, objects, names, trees, tracks, reachable, paths = _graph(raw)
    dead = foreign_tracks(names, tracks, reachable, paths, slot)
    # Some templates mute StageEffect and Control even after the installed track
    # is enabled. Enable only ancestors of our slot, after classifying every leaf.
    for pid in reachable:
        if names[pid] == "GroupTrack" and slot.startswith(paths[pid] + "/") and tracks[pid]["m_Muted"]:
            objects[pid].save_typetree({**tracks[pid], "m_Muted": False})
    removed = Counter()
    for pid in dead:
        track = tracks[pid]
        if track["m_Clips"]:
            removed[names[pid]] += len(track["m_Clips"])
            objects[pid].save_typetree({**track, "m_Clips": [], "m_Muted": True})
    # Object IDs and types must match stock. Neutralize even orphan rim playables.
    rim = 0
    for pid, kind in names.items():
        if kind in RIM_PLAYABLES:
            tree = trees[pid]
            if not {"intensity", "color", "direction", "sharpness"} <= tree.keys():
                raise ValueError("Unexpected rim playable layout.")
            objects[pid].save_typetree(
                {
                    **tree,
                    "intensity": 0.0,
                    "sharpness": 0.0,
                    "colorSpecifiedType": 0,
                    "color": dict.fromkeys("rgba", 0.0),
                    "direction": dict.fromkeys("xyz", 0.0),
                }
            )
            rim += 1
    info, bindings = _binding_rows(names, trees)
    gone = {paths[p] for p in dead} - {paths[p] for p in tracks if p not in dead}
    keep = [b for b in bindings if b["playableAssetPath"] not in gone]
    if len(bindings) != len(keep):
        objects[info].save_typetree({**trees[info], "bindingInfos": keep})
    return env.file.save(packer="lz4"), {
        "removedClips": dict(removed), "removedBindings": len(bindings) - len(keep), "neutralRim": rim
    }


def findings(names, trees, tracks, reachable, paths, slot):
    dead = foreign_tracks(names, tracks, reachable, paths, slot)
    for pid, muted in reachable.items():
        if muted and (paths[pid] == slot or paths[pid].startswith(slot + "/ElichikaTake/")):
            yield f"Composed stage animation is muted at {paths[pid]}"
    unexpected = sorted(paths[p] for p in dead if tracks[p]["m_Clips"])
    if unexpected:
        yield f"Template clips remain on {unexpected}"
    gone = {paths[p] for p in dead} - {paths[p] for p in tracks if p not in dead}
    for b in _binding_rows(names, trees)[1]:
        path = b["playableAssetPath"]
        if path in gone:
            yield f"Template binding remains on {path}"
    for pid, name in names.items():
        if name in RIM_PLAYABLES and trees[pid].get("intensity") != 0.0:
            yield f"Rim playable {pid} still has intensity"
