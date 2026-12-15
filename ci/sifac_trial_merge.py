"""Trial channels keep a single current download for each installed catalog."""
def add_or_extend(active, entry):
    song = entry["song"]
    rows = active["songs"]
    same = [(i, row) for i, row in enumerate(rows) if row["song"]["live_id"] == song["live_id"]]
    if not entry["fresh"]:
        raise ValueError("Only installable base packs can use this route")
    if not same:
        rows.append(entry)
        return
    fresh = [(i, row) for i, row in same if row["fresh"]]
    if len(fresh) != 1:
        raise ValueError("Ambiguous base installation")
    i, old = fresh[0]
    if len(same) > 1:
        # Preserve direct upgrades and their reversible stage links. No downgrade or fork.
        if len(same) != 2 or len(song["catalogs"]) != 1:
            raise ValueError("Ambiguous update chain")
        upgrade, = (row for _, row in same if not row["fresh"])
        if (upgrade["replaces"] != song["catalogs"]
                or set(entry["replaces"]) & set(upgrade["song"]["catalogs"])
                or set(entry["replaces"]) & set(song["catalogs"])
                or upgrade["song"]["sha256"] == song["sha256"]
                or upgrade["song"]["file"] == song["file"]):
            raise ValueError("Would change an existing upgrade path")
    before = old["song"]
    if not old["fresh"] or before["stages"] or song["stages"]:
        raise ValueError("Cannot supersede a linked stage pack")
    if any(before[key] != song[key] for key in ("catalogs", "title", "live_id")):
        raise ValueError("Existing installations must resolve to exactly the same catalog")
    if before["sha256"] == song["sha256"] or before["file"] == song["file"]:
        raise ValueError("Duplicate archive file")
    if not set(old["replaces"]) < set(entry["replaces"]):
        raise ValueError("The replacement must strictly extend the previous upgrade set")
    rows[i] = entry
