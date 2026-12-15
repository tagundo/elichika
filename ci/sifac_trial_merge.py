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
    if len(same) != 1:
        raise ValueError("Do not touch a multi-stage installation")
    i, old = same[0]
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
