"""P12 ledger rows for the decisions the P1 stage compose took by a documented rule instead of refusing the song.

compose_rule_rows(song, report) reads the compose report (p1/compose/report.json) and returns one row per decision:

- take storage: the compose stored the time-varying takes once (looped at playback), with "auto" because their
  unrolled form is over the motion key budget (sifac_stage_compose.prepare_with_storage; user decision 2026-12-11 (a):
  MAX_KEYS / MAX_BYTES unchanged, keys never decimated). One row, record song:<id>/stage/takeStorage.
- near-fade pre-roll: the MV camera is inside a near-fade node's near distance before song frame 0, so the alpha
  entering song frame 0 was decided by stage_node_fade.PREROLL_RULE. One row per such node, record
  song:<id>/stage/nearFade/<node>/preroll, with both readings and the song frames where they differ.

A compose that took neither decision gives no row, so its song's ledger is unchanged. A song that composed stored takes
before these rows existed (bulk 2026-12-12: 0200 and 0220, both by the node alpha key budget) gains its takeStorage row
when P12 runs again; port_song.P12_RULE in P12's inputs makes an older WORK run P12 again.
"""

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
    return rows
