"""Resolve source spotlight assets and their authored activations for Unity."""

from collections import defaultdict


def _unsupported(cue, asset, anchors):
    settings = cue["parameters"]
    profile = cue["registeredShaft"]
    if settings["rendererMode"] != 1:
        return "legacy textured spotlight renderer"
    if settings["alternateTargetSelector"]:
        return "alternate spotlight target selector"
    if settings["projectionFlag"]:
        return "spotlight projection mode"
    if profile is None or profile["halfWidth"] <= 0:
        return "unresolved spotlight range or cone"
    if profile["core"] is not None:
        return "separate registered spotlight core pass"
    if not cue["bindings"]:
        return "missing source spotlight attachment"
    if any(len(anchors[row["anchor"]]) != 1 for row in cue["bindings"]):
        return "ambiguous source spotlight attachment"
    if asset.get("clip") and cue["motion"] is None:
        return "missing source spotlight motion take"
    return None


def plan_spotlight_assets(stage, cue_tracks, duration):
    """Join GMK assets and BMA takes to the supplied score, independent of song or stage names.

    The renderer receives only bound rig paths, half-open windows and source
    light profiles. Decoded GMK assets without a resolved score activation
    remain in the inventory and contribute no synthetic activation.
    """
    from webtools.core.sifac_stage_special_controls import compile_shaft_windows, compile_spotlight_cues

    anchors, paths = defaultdict(list), []
    for node in stage["hierarchy"]["nodes"]:
        name, parent = node["name"], node["parent"]
        path = name if parent is None else paths[parent] + "/" + name
        paths.append(path)
        anchors[name].append(path)
    materials = stage.get("sourceMaterialEmission", {})
    takes = stage.get("sourceSpotlightRotations", {})
    descriptors = {event["id"]: event["stageSourceCue"] for track in cue_tracks for event in track["events"]
                   if event.get("stageSourceCue", {}).get("kind") == 3}
    cues = compile_spotlight_cues(cue_tracks, anchors, materials, takes)
    supported, issues = [], []
    for cue in cues:
        if cue["start"] >= duration or cue["start"] + cue["duration"] <= 0:
            continue
        source = descriptors[cue["id"]]
        reason = _unsupported(cue, source, anchors)
        if reason is None:
            supported.append(cue)
        else:
            issues.append({"effect": cue["effect"], "cue": cue["id"], "reason": reason})
    bound = {name: rows[0] for name, rows in anchors.items() if len(rows) == 1}
    scheduled = {descriptors[cue["id"]]["id"] for cue in cues}
    return {"windows": compile_shaft_windows(supported, bound, duration), "issues": issues,
            "unscheduled": [row for row in stage.get("sourceCues", ())
                            if row["kind"] == 3 and row["id"] not in scheduled]}
