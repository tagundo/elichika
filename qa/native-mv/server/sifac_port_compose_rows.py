"""P12 ledger rows for the decisions the P1 stage compose took by a documented rule instead of refusing the song.

compose_rule_rows(song, report) reads the compose report (p1/compose/report.json) and returns one row per decision:

- take storage: the compose stored the time-varying takes once (looped at playback), with "auto" because their
  unrolled form is over the motion key budget (sifac_stage_compose.prepare_with_storage; user decision 2026-12-11 (a):
  MAX_KEYS / MAX_BYTES unchanged, keys never decimated). One row, record song:<id>/stage/takeStorage.
- near-fade pre-roll: the MV camera is inside a near-fade node's near distance before song frame 0, so the alpha
  entering song frame 0 was decided by stage_node_fade.PREROLL_RULE. One row per such node, record
  song:<id>/stage/nearFade/<node>/preroll, with both readings and the song frames where they differ.

- engine rules (prepare_stage engine_rules 'e3', sifac_0540_stage.ENGINE_RULES_RULE; the registry stages carry it for
  every song since 2026-12-12): what the engine rule set approximates, one row each, records song:<id>/stage/engine/*
  (ENGINE_ROWS): the rule set and its doubts, the ending (success from the switch frame, the whole song (3, 1), or
  'fail' when F69 could not be read), the removal hold fallback, the activations that play no take
  (ENGINE_TAKE_FILTER_RULE; op 299 programs; a unit program has its own unit rows), the kind-3 light values, the laser
  lanes on the nominal clock and the joint channels decided by attach order.

A compose that took none of these decisions gives no row, so its song's ledger is unchanged. A song that composed stored takes
before these rows existed (bulk 2026-12-12: 0200 and 0220, both by the node alpha key budget) gains its takeStorage row
when P12 runs again; port_song.P12_RULE in P12's inputs makes an older WORK run P12 again.
"""

import json

from sifac_port_ledger import row

STORED_REASON = (
    "{cause}; every time-varying take is stored once and looped at playback (stored takes, user decision "
    "2026-12-11 (a): MAX_KEYS 100000 / MAX_BYTES 5 MiB unchanged, keys never decimated). The source keys are all kept; the Unity loop playback of stored takes "
    "is still to be shown in the batched device check (G6).")
PREROLL_REASON = (
    "The MV camera is inside the near distance ({near} m) of '{node}' on {inside} of the {frames} camera frames before "
    "song frame 0, so the alpha entering song frame 0 is not traced in the source. Port rule (stage_node_fade."
    "PREROLL_RULE): the eboot step rule run from the load alpha 255 at camera frame 0 through the pre-roll gives "
    "{alpha}/255 at song frame 0; with no frame rendered before the song it would be {other}/255. The two readings "
    "differ on {count} song frame(s){span} and agree on every later frame.")


ENGINE_ROWS = {
    "rules": ("The stage lanes follow the engine rule set {ruleSet} (sifac_0540_stage.ENGINE_RULES_RULE: 2x gimmick "
              "rate, take advance, BTL fire clock, frame-0 window, kind-3 fade, removal hold {hold}). Not modelled: "
              "the dispatch lateness (dispatch_phase_ms 0: the ~2-frame phase drift is not corrected), the appeal "
              "counter (baked as reached), the order of cues dispatched in one frame and SAME_JOINT_RULE "
              "(r20 unverified); doubts: {doubts}"),
    "ending": {"success": ("Success ending baked (ENDING_RULE, user decision D01): (3, 1) before the switch frame "
                           "{switch}, only (3, 2) from it on; F69 {appeal} from {source}."),
               "whole": ("Success ending (ENDING_RULE): no op299 / op 2xx event lies at or after F69 {appeal} (from "
                         "{source}), so the latch is never recomputed and the whole song plays (3, 1)."),
               "fail": ("F69 could not be read ({error}), so the ending is 'fail' (ENDING_APPEAL_RULE): (3, 1) for the "
                        "whole song, the play without the appeal; the success branch is not shown.")},
    "removalHold": ("removal_hold refused this material program ({error}); its curves compile without the hold, so "
                    "loop-mode 1/2 material takes rest at their lane end instead of keeping their last value."),
    "takeFilter": ("{total} activation(s) play no take (ENGINE_TAKE_FILTER_RULE): {counts}; {kind34} kind-3/4 "
                   "material activation(s) at the engine rate are not given to the material program (kind 1 only)."),
    "kind3Light": ("{count} kind-3 activation(s) carry light values (KIND3_LIGHT_RULE: lightPlayValue, fadeValueKeys, "
                   "lightsOffAt) that no consumer plays."),
    "laserLanes": ("{lanes} laser lane(s) on the nominal clock with no ending and no blink (LASER_ENDING_RULE); the "
                   "ending changes {changed}."),
    "attachOrder": ("{count} overlapping joint channel pair(s) attach against their source cue order; the last "
                    "attached one wins (stage_scene_takes.ATTACH_ORDER_RULE, r20 unverified): {pairs}."),
}


def engine_rule_rows(song, report):
    """The engine rule rows of a compose report (ENGINE_ROWS); [] without the engine rules."""
    prepare = report.get("prepareStage") or {}
    engine = prepare.get("engineRules")
    if not engine:
        return []
    base = f"song:{song}/stage/engine"
    rows = [row(f"{base}/rules", "stage.engine", "approximated", handler="sifac_0540_stage.prepare_stage engine_rules",
                reason=ENGINE_ROWS["rules"].format(ruleSet=engine.get("ruleSet"),
                                                   hold="on" if engine.get("removalHold") else "off",
                                                   doubts="; ".join(engine.get("doubts", ()))),
                target={"sceneOptions": engine.get("sceneOptions"), "materialOptions": engine.get("materialOptions"),
                        "takeAdvanceFrames": engine.get("takeAdvanceFrames")})]
    source = engine.get("appealSource") or {}
    ending = {"ending": engine.get("ending"), "appealFrame": engine.get("appealFrame"),
              "switchFrame": engine.get("switchFrame"), "appealSource": source}
    if engine.get("ending") != "success":
        text = ENGINE_ROWS["ending"]["fail"].format(error=source.get("appealError"))
    else:
        where = source.get("channel5") or f"{source.get('score')} chart {source.get('chart')}"
        key = "success" if engine.get("switchFrame") is not None else "whole"
        text = ENGINE_ROWS["ending"][key].format(switch=engine.get("switchFrame"), appeal=engine.get("appealFrame"),
                                                 source=where)
    rows.append(row(f"{base}/ending", "stage.engine", "approximated", reason=text, target=ending))
    if "removalHoldFallback" in engine:
        rows.append(row(f"{base}/removalHold", "stage.engine", "approximated",
                        reason=ENGINE_ROWS["removalHold"].format(error=engine["removalHoldFallback"]),
                        target={"removalHold": False}))
    unit = ((report.get("cues") or {}).get("stageLedger") or {}).get("kind") == "unit"
    taken = engine.get("takeFilter") or {}
    counts, kind34 = taken.get("takesNotPlayed") or {}, taken.get("kind34MaterialActivations", 0)
    if not unit and (counts or kind34):
        rows.append(row(f"{base}/takeFilter", "stage.engine", "approximated",
                        reason=ENGINE_ROWS["takeFilter"].format(total=sum(counts.values()), kind34=kind34,
                                                                counts=json.dumps(counts, sort_keys=True)),
                        target={"takesNotPlayed": counts, "kind34MaterialActivations": kind34}))
    if engine.get("kind3LightActivations"):
        rows.append(row(f"{base}/kind3Light", "stage.engine", "deferred",
                        adapter="kind-3 light value consumer (KIND3_LIGHT_RULE; compile_shaft_windows)",
                        reason=ENGINE_ROWS["kind3Light"].format(count=engine["kind3LightActivations"]),
                        target={"activations": engine["kind3LightActivations"]}))
    lasers = engine.get("laserLanes") or {}
    if lasers.get("lanes"):
        changed = ", ".join(lasers.get("changedLanes") or ()) or "none of them"
        rows.append(row(f"{base}/laserLanes", "stage.engine", "approximated",
                        reason=ENGINE_ROWS["laserLanes"].format(lanes=lasers["lanes"], changed=changed),
                        target={key: lasers.get(key) for key in ("lanes", "changedLanes", "clock")}))
    attach = ((prepare.get("timeVaryingTakes") or {}).get("attachOrder") or {}).get("pairs") or []
    if attach:
        rows.append(row(f"{base}/attachOrder", "stage.engine", "approximated",
                        reason=ENGINE_ROWS["attachOrder"].format(
                            count=len(attach), pairs="; ".join(f"{item['joint']} {item['property']}: {item['later']} "
                                                               f"over {item['earlier']}" for item in attach[:8])
                            + ("; ..." if len(attach) > 8 else "")),
                        target={"pairs": len(attach)}))
    return rows


def _stored_cause(storage):
    if storage.get("rule") != "auto":
        return f"The take storage {storage.get('rule')!r} was set for this compose (stage registry or --take-storage)"
    unrolled = storage.get("unrolled") or {}
    if "refused" in unrolled:
        detail = unrolled["refused"].rstrip(".")
    else:
        budget = unrolled.get("keyBudget") or {}
        detail = f"the stage clip would hold {budget.get('total')} keys, not below {budget.get('maxKeys')}"
    return f"The unrolled time-varying stage takes are over the motion key budget ({detail})"


def compose_rule_rows(song, report):
    """The ledger rows of the P1 compose's rule decisions (module docstring); [] when it took none."""
    rows = []
    storage = report.get("takeStorage") or {}
    if storage.get("used") == "stored":
        rows.append(row(f"song:{song}/stage/takeStorage", "stage.takes", "approximated",
                        handler=f"sifac_stage_compose.prepare_with_storage ({storage.get('rule')} -> stored, "
                                "stage_stored_takes)",
                        reason=STORED_REASON.format(cause=_stored_cause(storage)), target=storage))
    preroll = ((report.get("prepareStage") or {}).get("nodeNearFades") or {}).get("preroll")
    for node in (preroll or {}).get("nodes", ()):
        count = node["differingSongFrames"]
        span = (f" ({node['firstDifferingSongFrame']}..{node['lastDifferingSongFrame']}, 60 Hz)" if count else "")
        rows.append(row(f"song:{song}/stage/nearFade/{node['node']}/preroll", "stage.nodeNearFade", "approximated",
                        handler="stage_node_fade.compile_near_fades (PREROLL_RULE)",
                        reason=PREROLL_REASON.format(near=node["near"], node=node["node"],
                                                     inside=node["prerollFramesInside"], frames=node["prerollFrames"],
                                                     alpha=node["alphaAtSongFrame0"],
                                                     other=node["alphaAtSongFrame0WithoutPreroll"], count=count,
                                                     span=span),
                        target=node))
    rows += engine_rule_rows(song, report)
    return rows
