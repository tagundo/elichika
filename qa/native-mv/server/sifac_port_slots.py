"""Project three known GL timelines onto the exact SIFAC cast, without editing the stock bundle identity.

Unity preloads include every stock body. Keep those immutable dependencies for native validation, but
disconnect unused playables, all their bindings, and donor IK. Only active slots get new body assets.
"""
from hashlib import sha256
import re

RULE = "sifac-port-slots/1"
# Song -> source charas in motion order, live, stock count, asset, plaintext timeline hash.
NINE = (10012, 9, 1001203, "d218cd4c52601764a8bba2a2859811f30d413425f8284dc2d7e27bb3e4307d3f")
TWELVE = (12097, 12, 1209703, "cdf8309d42fad22ed76d638e8b9f33834ceb21fdcd59fb53d57353e9e7c1dd38")
CASTS = {"0280": ((9, 8, 5, 7, 2, 6), NINE),
         "0330": ((5, 9, 8, 1, 6, 4, 3), NINE),
         "1380": ((17, 16, 19, 12, 11, 15, 14, 18, 13, 21, 22), TWELVE)}
_MEMBER = re.compile(r"(?:^|/)Member(\d+)(?=/|$| )")
_SHADOW = "/MemberEffect/Expert/MemberShadow/Live Member Shadow Track"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unused(path, count):
    return (path == _SHADOW or path == "/MemberIK" or path.startswith("/MemberIK/") or
            (count == 11 and (path == "/MemberScale" or path.startswith("/MemberScale/"))) or
            any(not 1 <= int(k) <= count for k in _MEMBER.findall(path)))


def verify(raw, count):
    import sifac_port_group_timeline as group

    _, _, names, trees, tracks, reached, paths = group._graph(raw)
    _, rows = group._binding_rows(names, trees)
    require(not any(unused(paths[k], count) for k in reached), "An unused member or donor IK track is live.")
    require(not any(unused(row[key], count) for row in rows for key in ("playableAssetPath", "bindObjectPath")),
            "A binding still addresses an unused member or donor IK.")
    slots = []
    for k in reached:
        match = group.MEMBER_MOTION.fullmatch(paths[k])
        if match:
            slot = int(match[1])
            require(len(tracks[k]["m_Clips"]) == 1 and not tracks[k]["m_Muted"],
                    f"Missing or muted motion for member {slot}.")
            bindings = [r["bindObjectPath"] for r in rows if r["playableAssetPath"] == paths[k]]
            require(bindings == [f"/EntryPoint/Live/Members/Member{slot}/Model"], f"Wrong binding for member {slot}.")
            slots.append(slot)
    require(sorted(slots) == list(range(1, count + 1)), "The active motion slots differ from the cast.")
    return sorted(slots)


def prepare(raw, song, slots):
    import sifac_port_group_timeline as group
    import sifac_port_template_pick as pick

    expected, (live, original, asset, digest) = CASTS[song]
    require(tuple(slots) == expected, f"Unexpected cast or slot order for {song}.")
    require(sha256(raw).hexdigest() == digest, f"Unexpected stock timeline for {song}.")
    raw, move = pick.ready_template(raw, live)
    env, objects, names, trees, tracks, reached, paths = group._graph(raw)
    binding, rows = group._binding_rows(names, trees)
    count = len(slots)
    removed = {r["playableAssetPath"] for r in rows if unused(r["bindObjectPath"], count)
               or unused(r["playableAssetPath"], count)}
    exclude = {k for k in reached if unused(paths[k], count) or paths[k] in removed}
    root, = [k for k, name in names.items() if name == "TimelineAsset"]
    for k in [root, *sorted(reached.keys() - exclude)]:
        field = "m_Tracks" if k == root else "m_Children"
        before = trees[k][field]
        after = [ptr for ptr in before if ptr["m_FileID"] or ptr["m_PathID"] not in exclude]
        if before != after:
            objects[k].save_typetree({**trees[k], field: after})
    kept = [r for r in rows if r["playableAssetPath"] not in removed]
    objects[binding].save_typetree({**trees[binding], "bindingInfos": kept})
    result = env.file.save(packer="lz4")
    return result, {"rule": RULE, "stockSha256": digest, "templateLive": live, "assetId": asset,
                    "stockMembers": original, "active": verify(result, count), "bindingsRemoved": len(rows) - len(kept),
                    "detached": sorted(paths[k] for k in exclude), "stageMove": move}


def pick_template(song, slots, candidates, cues, timeline):
    import sifac_port_template_pick as pick
    import sifac_port_group_timeline as group

    _, (live, count, asset, _) = CASTS[song]
    matches = [row for row in candidates if (row[0], row[1], row[3]) == (live, count, asset)]
    require(len(matches) == 1, f"Missing or ambiguous slot template for {song}.")
    row, = matches
    ready, proof = prepare(timeline(row), song, slots)
    proof["stageSlot"] = group.stage_clip_slot(ready)["trackPath"]
    capacity = pick.lip_capacity(ready, str(live))
    require(sorted(cues) == proof["active"] and all(capacity.get(k, 0) >= n for k, n in cues.items()),
            f"Missing slots or insufficient lip capacity for {song}.")
    proof["lipClips"] = {str(k): capacity[k] for k in cues}
    return {"liveId": live, "members": len(slots), "stockMembers": count, "group": row[2], "assetId": asset,
            "timeline": row[4], "rule": RULE, "projection": song}, {
                "schema": pick.SCHEMA, "rule": RULE, "cues": {str(k): v for k, v in cues.items()}, "tried": [proof]}


def verify_catalog(catalog, roster, registration, spare):
    """Compare the shipped rows to the source roster and the registered bodies in each Android catalog."""
    def rows(db, table):
        block = catalog["catalogs"][db][table]
        return [dict(zip(block["columns"], values, strict=True)) for _, values in block["rows"]]

    mapped = sorted(rows("masterdata.db", "m_live_member_mapping"), key=lambda r: r["position"])
    require([[r["position"], r["member_master_id"], r["suit_master_id"]] for r in mapped] == roster,
            "The packed members or suits differ from the source roster.")
    require(all(r["mapping_id"] == registration["liveId"] and r["card_position"] == i
                for i, r in enumerate(mapped, 1)), "Shared mapping or crossed card positions.")
    require(len({r["x_2d"] for r in mapped}) == len(roster) and
            sum(r["is_center"] for r in mapped) == (2 if len(roster) == 6 else 1),
            "Overlapping deck positions or incorrect centre count.")
    main = registration["timelineKey"]
    keys = set(registration["bodyKeys"])
    require(len(keys) == len(roster) and not keys.intersection(spare), "Duplicate or reused body key.")
    for locale in ("en", "ko", "zh"):
        db = f"asset_a_{locale}.db"
        bodies = rows(db, "live_timeline")
        deps = [r["dependency"] for r in rows(db, "live_timeline_dependency") if r["asset_path"] == main]
        require({r["asset_path"] for r in bodies} == keys | {main} and len(bodies) == len(keys) + 1,
                f"Unexpected active body in {db}.")
        require(all(deps.count(k) == 1 for k in [*keys, *spare]), f"Unresolved body preload in {db}.")


def gate(shipped, catalog, state, install):
    song = state["P2"]["template"]["projection"]
    roster = state["P2"]["roster"]
    spare = state["P2"]["template"]["preloadOnly"]
    result = {"gate": "G-SLOTS", "pass": False, "preloadOnly": spare}
    try:
        expected, (_, original, _, _) = CASTS[song]
        require(tuple(state["P0"]["music"]["slots"]) == expected and len(roster) == len(expected)
                and len(spare) == original - len(roster), "Projected member count or cast mismatch.")
        result["active"] = verify(shipped, len(roster))
        verify_catalog(catalog, roster, state["P9"], spare)
        if install is not None:
            fresh = [r.get("memberMapping") for r in install["scenarios"] if r["scenario"] == "fresh" and r["ok"]]
            require(fresh == [roster], "Installed member mapping differs from the cast.")
        result["pass"] = True
    except (ValueError, KeyError, TypeError) as error:
        result["error"] = str(error)
    return result
