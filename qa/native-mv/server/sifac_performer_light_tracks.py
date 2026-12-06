"""Disconnect performer lighting inherited from a native Timeline donor."""

import UnityPy


_CATEGORIES = {
    "memberrimlight": "LiveRimlightTrack",
    "memberspotlightarea": "LiveMemberSpotLightAreaTrack",
    "memberspotlightshaft": "LiveMemberSpotLightShaftTrack",
}


def _native_class(obj):
    if obj.type.name != "MonoBehaviour":
        return obj.type.name
    script = obj.read().m_Script.read()
    return script.m_ClassName


def _name(tree):
    return "".join(tree["m_Name"].split()).casefold()


def _children(parent, tree, field="m_Children"):
    objects = parent.assets_file.objects
    parent_pointer = {"m_FileID": 0, "m_PathID": parent.path_id}
    children = []
    seen = set()
    for pointer in tree[field]:
        path_id = pointer["m_PathID"]
        if pointer["m_FileID"] != 0 or path_id in seen or path_id not in objects:
            raise ValueError("The native Timeline has an invalid child track reference.")
        seen.add(path_id)
        child = objects[path_id]
        node = child.read_typetree(check_read=True)
        if node.get("m_Parent") != parent_pointer:
            raise ValueError("The native Timeline child has a different parent track reference.")
        children.append((child, node))
    return children


def _group(children, name):
    matches = [(obj, tree) for obj, tree in children if _name(tree) == name]
    if not matches:
        return None
    if (len(matches) != 1 or _native_class(matches[0][0]) != "GroupTrack"
            or matches[0][1].get("m_Clips") != []):
        raise ValueError(f"The native Timeline has an unexpected {name} group.")
    return matches[0]


def detach_borrowed_performer_lighting(raw: bytes) -> tuple[bytes, dict]:
    """Remove donor rim and spot lanes from the native Expert member graph.

    Call on a borrowed Timeline before adding source performer lighting. At
    high graphics quality the client sets the mute on these category children
    itself, so disconnect the references instead. Only each category's child
    pointer list is written. The caller receives raw UnityFS bytes and counts.
    """
    if not raw.startswith(b"UnityFS\0"):
        raise ValueError("Choose an unencrypted native UnityFS Timeline bundle.")
    environment = UnityPy.load(raw)
    roots = [obj for obj in environment.objects if _native_class(obj) == "TimelineAsset"]
    if len(roots) != 1:
        raise ValueError("Choose a native bundle with one TimelineAsset.")
    root, = roots
    groups = _children(root, root.read_typetree(check_read=True), "m_Tracks")
    member_effect = _group(groups, "membereffect")
    expert = _group(_children(*member_effect), "expert") if member_effect else None
    categories = _children(*expert) if expert else []

    edits = []
    detached = []
    for name, expected_class in _CATEGORIES.items():
        category = _group(categories, name)
        if category is None:
            continue
        group, tree = category
        children = _children(group, tree)
        for track, node in children:
            if _native_class(track) != expected_class or node["m_Children"]:
                raise ValueError(f"The native {tree['m_Name']} group has an unexpected child track.")
            detached.append({"category": tree["m_Name"], "track": node["m_Name"], "class": expected_class,
                             "pathId": track.path_id, "clips": len(node["m_Clips"])})
        if children:
            edits.append((group, {**tree, "m_Children": []}))

    receipt = {"detachedTracks": len(detached), "detachedClips": sum(track["clips"] for track in detached),
               "tracks": detached}
    if not edits:
        return raw, receipt
    for group, tree in edits:
        group.save_typetree(tree)
    return environment.file.save(packer="lz4"), receipt
