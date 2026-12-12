"""Ledger rows of the unit stage route and the stand-ins of one SIFAC base port (port_song P12).

apply() takes the rows sifac_port_rows assembled and returns them with:

- one row per op 201-212 event of the song's stage BTLB on a unit stage (the compose cue table's stageLedger kind
  'unit', stage_static.UNIT_STAGE_RULE), judged from THIS song's compiled unit program instead of being carried from
  the stage ledger by (op, track): the activations of the event (cue rows whose sourceCueOrder names its timeline
  event index) and the command ledger of the commands without an activation (stageLedger.ledger.commands). The rows
  replace sifac_port_rows.stage_event_rows' rows of the same identities, which carry an (op, track) classification
  of the stage ledger's source song;
- the unit stage gaps of the song (UNIT_GAP_ROWS: lasers not built, kind-3 spotlights not played, sub-animations,
  colour writes without a consumer, takes at 1x, material takes left out for the budget, the efx / particle
  records, the op 299 lane rules; with the engine rules, stage_static.UNIT_ENGINE_RULE: the nominal lane onsets, the
  kind-3 fade clips, the sub-animation takes and the speed-0 takes instead of the 1x / kind-3 / sub-animation rows),
  each only when the song has an activation it applies to;
- the controller palette stand-in (port_song CONTROLLER_RULE) when the song's cues read the controller palette;
- the member stand-ins of the P2 roster (sifac_port_stock.STAND_IN_RULE).

Nothing here is per song: a song differs only by its compiled program and its roster.
"""

from collections import Counter

from sifac_port_ledger import row

UNIT_OPCODES = frozenset(range(201, 213))
LEDGER_STATES = {
    # stage_static.ledger_commands outcome -> (state, reason or handler, adapter)
    "no_stage_target": ("dropped", "No record of {stage} has unit type {type}: the command has no target on this "
                                   "stage (a record type the stage lacks), so the original plays nothing for it.", None),
    "branch_not_selected": ("deferred", "A success-branch (3, 2) command: the port replays track (3, 1) for the whole "
                                        "song (UNIT_STAGE_RULE success_latch_off), so the branch the gameplay latch "
                                        "selects is not played.",
                            "SIFAC op 2xx success latch (listener +0x1d, 0xbc310..0xbc371; compile_unit_cues "
                            "track 'success_latch_on')"),
    "skipped_after_latch": ("dropped", "A (3, 1) command at or after the success latch frame: track 1 runs only while "
                                       "the latch is off (compile_unit_cues track 'success_latch_on', "
                                       "stage_static.UNIT_ENGINE_RULE; ENDING_RULE), so the original plays nothing for "
                                       "it in the success ending.", None),
    "branch_before_latch": ("dropped", "A (3, 2) command before the success latch frame: track 2 runs only once the "
                                       "latch is set (compile_unit_cues track 'success_latch_on', "
                                       "stage_static.UNIT_ENGINE_RULE; ENDING_RULE), so it never runs.", None),
    "listener_no_op": ("dropped", "op 209 / 211: the stage listener does nothing for it (0x99dc1).", None),
    "type_out_of_range": ("dropped", "The handler exits on an out-of-range type field, so nothing is selected.", None),
    "after_soundtrack_end": ("dropped", "The onset is at or after the soundtrack end.", None),
    "not_a_stage_branch_track": ("dropped", "A command on a track other than (3, 1) / (3, 2) never runs (op 2xx "
                                            "latch 0xbc34d..0xbc371).", None),
    "no_member_selected": ("converted", "unit stage program: every record of the type fails the selector, so the "
                                        "running ones stop (their lanes end here) and none restarts", None),
}
KIND_GAPS = {
    2: ("lasers", "SIFAC unit laser schedule (op 210 preset, gimmick speed, ray count, ray colours, interval)"),
    3: ("kind3", "kind-3 fade-driven spotlight consumer (ModTools compile_unit_cues kind3 'fade_driven')"),
    4: ("efx", "EFX kind-4 3D adapter"),
    6: ("efx", "particle kind-6 adapter"),
}
UNIT_GAP_ROWS = {
    "lasers": ("deferred", "Lasers are not built on a unit stage (stage_static.UNIT_LASER_RULE): {count} kind-2 "
                           "activations (lanes {lanes}, presets {presets}) play no beam.",
               KIND_GAPS[2][1]),
    "kind3": ("deferred", "kind-3 spotlights are not played (kind3 'none', ModTools outcome "
                          "kind3_clip_time_fade_driven): {count} activations carry their window only, no take and "
                          "no light.", KIND_GAPS[3][1]),
    "subAnimations": ("deferred", "Sub-animations (op 210 / 212 p[2], ModTools outcome sub_animation_unresolved) are "
                                  "not played: {count} activations.",
                      "sub-animation '<clip>0N' takes (ModTools compile_unit_cues sub_animation 'engine')"),
    "colourWrites": ("deferred", "Colour writes without a consumer: the op 210 ray colours of {lasers} laser "
                                 "activations (no laser is built) and the colour codes of {kind3} kind-3 activations "
                                 "(no kind-3 colour consumer). Kind-1 colours reach the material program (UNIT_PALETTE_RULE).",
                     "the unit laser schedule and the kind-3 spotlight consumer"),
    "takeRate": ("approximated", "Takes run at 1x (rate 'unit'): the engine's 2x gimmick rate and take advance "
                                 "belong to the engine rule set, which no ordinary port applies yet; {count} take "
                                 "activations.", None),
    "engineClock": ("approximated", "The engine rule set (stage_static.UNIT_ENGINE_RULE): {count} take activations "
                                    "run at the engine 2x rate with the take advance, but their lane onsets stay on "
                                    "the nominal frame time (compile_unit_cues has no BTL fire clock or frame-0 "
                                    "window; dispatch delay 0, the ~2-frame phase drift is not corrected).", None),
    "kind3Fade": ("deferred", "kind-3 spotlights (kind3 'fade_driven'): {count} activations; {played} ANSK-only clips "
                              "play their run-then-fade take, {notPlayed} ANMT clips (their time is the fade value) "
                              "play no take (ENGINE_TAKE_FILTER_RULE), and no kind-3 light value is played.",
                  KIND_GAPS[3][1]),
    "subAnimationTakes": ("deferred", "Sub-animations (op 210 / 212 p[2], SUB_ANIMATION_RULE): {count} activations "
                                      "carry their resolved '<clip>0N' take (values.subAnimationTake), which no "
                                      "consumer plays.", "a sub-animation take consumer"),
    "speedZero": ("approximated", "{count} take activations at engine speed 0 (gimmickSpeed 0: the engine shows the "
                                  "clip at clipIn) play no take (ENGINE_TAKE_FILTER_RULE): their joints and materials "
                                  "keep what the lanes before them left.", None),
    "efx": ("deferred", "Kind-4 / kind-6 records (efx, particles) have no adapter: {count} activations.",
            "EFX kind-4 3D adapter / particle kind-6 adapter"),
    "laneRules": ("approximated", "The op 299 lane rules have no unit form (stage_static.UNIT_LANE_RULE): {count} "
                                  "loop-mode 2 activations play their lane only (no take); loop-mode 0 takes play to "
                                  "their take or window end without the end-frame hold.", None),
}
BUDGET_ROW = ("deferred", "The material take {take} ({keys} keys, {events} activations) is left out of the material "
                          "program for its limits (stage_static.UNIT_MATERIAL_BUDGET_RULE): its materials {materials} "
                          "keep their rest values.",
              "material program budget (stored material takes, as for transform takes)")


def _identity(song, event, track):
    from sifac_port_rows import stage_event_identity

    return stage_event_identity(song, event, track)


def unit_event_rows(song, events, tracks, cues, stage):
    """{record identity: row} of every op 201-212 event of the song's stage BTLB (noesis btl_parse events, whose list
    order is the timeline event index of ModTools read_timeline), from the compose cue table of a unit stage."""
    from sifac_port_rows import event_tracks

    ledger = cues["stageLedger"]
    rate = ledger.get("options", {}).get("rate", "unit")
    budget = {item["take"] for item in (ledger.get("materialBudget") or {}).get("dropped", ())}
    realized = {tuple(key) for key in cues.get("performanceFx", {}).get("orders", ())}
    activations = {}
    for event in cues["events"]:
        if "sourceCueOrder" in event:
            activations.setdefault(event["sourceCueOrder"][0], []).append(event)
    commands = {}
    for command in ledger["ledger"]["commands"]:
        commands.setdefault(command["event"], []).append(command)
    track_of = event_tracks(tracks)
    rows = {}
    for index, event in enumerate(events):
        op = event["type"]
        if op not in UNIT_OPCODES:
            continue
        track = track_of.get(event["offset"])
        record = _identity(song, event, track)
        base = {"opcode": op, "track": list(track) if track else None, "frame": event["start_frame"],
                "offset": event["offset"], "eventIndex": index, "payloadHex": event["payload_hex"]}
        played = activations.get(index, [])
        if played:
            kinds = Counter(item["sourceCueKind"] for item in played)
            outcomes = Counter(name for item in played for name in item.get("outcomes", ()))
            takes = sorted({item["animationTake"] for item in played if "animationTake" in item})
            target = {**base, "activations": len(played), "kinds": {str(k): n for k, n in sorted(kinds.items())},
                      "cues": sorted({item["cue.id"] for item in played}), **({"takes": takes} if takes else {}),
                      "colourCodes": sorted({item["colourCode"] for item in played if "colourCode" in item})}
            empty = Counter(item["sourceCueKind"] for item in played
                            if item.get("duration") == 0 and item["sourceCueKind"] in KIND_GAPS
                            and tuple(item["sourceCueOrder"]) not in realized)
            if empty:
                target["emptyWindows"] = sum(empty.values())
                if empty == kinds:
                    rows[record] = row(record, f"stage.op{op}", "dropped", target=target,
                                       reason="All effect windows end on their start frame.")
                    continue
            rendered = Counter(item["sourceCueKind"] for item in played
                               if tuple(item["sourceCueOrder"]) in realized)
            gaps = [f"{n} kind-{kind} activation(s): {KIND_GAPS[kind][0]} not realized ({KIND_GAPS[kind][1]})"
                    for kind, n in sorted((kinds - rendered - empty).items()) if kind in KIND_GAPS]
            gaps += [f"{n} x {name}" for name, n in sorted(outcomes.items())]
            gaps += [f"material take {take} left out for the material budget" for take in takes if take in budget]
            if rendered:
                target["performanceFx"] = {str(k): n for k, n in sorted(rendered.items())}
                rows[record] = row(record, f"stage.op{op}", "approximated", target=target,
                                   reason="Native stage effects, see the song performanceFx row."
                                          + (" Also plays the kind-1 stage take." if kinds[1] else "")
                                          + (" Remaining gaps: " + "; ".join(gaps) if gaps else ""))
            elif kinds.get(1):
                rows[record] = row(record, f"stage.op{op}", "approximated", target=target,
                                   reason="Compiled by the unit stage program (stage_static.UNIT_STAGE_RULE): its "
                                          "kind-1 records play their take / material colour "
                                          + ("at 1x (rate 'unit')" if rate == "unit" else
                                             "at the engine 2x rate on the nominal onsets (UNIT_ENGINE_RULE)")
                                          + ("; not realized: " + "; ".join(gaps) if gaps else "") + ".")
            else:
                rows[record] = row(record, f"stage.op{op}", "deferred", target=target,
                                   adapter="; ".join(sorted({KIND_GAPS[kind][1] for kind in kinds if kind in KIND_GAPS}))
                                   or "unit stage record consumer",
                                   reason="Compiled by the unit stage program, but none of its activations is "
                                          "realized: " + "; ".join(gaps) + ".")
            continue
        found = commands.get(index, [])
        if not found:
            rows[record] = row(record, f"stage.op{op}", "unread", target=base,
                               reason="The unit stage program gave this op 2xx event neither an activation nor a "
                                      "ledger outcome.")
            continue
        command = found[0]
        state, text, adapter = LEDGER_STATES.get(command["outcome"], (
            "unread", f"Unit ledger outcome {command['outcome']!r} has no ledger rule.", None))
        target = {**base, "outcome": command["outcome"], "unitType": command["unitType"]}
        text = text.format(stage=stage, type=command["unitType"])
        if state == "converted":
            rows[record] = row(record, f"stage.op{op}", state, target=target, handler=text)
        else:
            rows[record] = row(record, f"stage.op{op}", state, target=target, reason=text,
                               **({"adapter": adapter} if adapter else {}))
    return rows


def unit_gap_rows(song, cues):
    """The song-level unit stage gap rows (UNIT_GAP_ROWS, BUDGET_ROW) of a unit stage's compose cue table."""
    ledger = cues["stageLedger"]
    events = cues["events"]
    engine = ledger.get("options", {}).get("rate", "unit") != "unit"
    kinds = Counter(event["sourceCueKind"] for event in events)
    outcomes = Counter(name for event in events for name in event.get("outcomes", ()))
    not_played = Counter((event.get("takeNotPlayed") or {}).get("reason") for event in events)
    counts = {
        "lasers": {"count": ledger["lasers"]["droppedActivations"], "lanes": ledger["lasers"]["lanes"],
                   "presets": ledger["lasers"]["presets"]},
        "kind3": {"count": 0 if engine else kinds.get(3, 0)},
        "subAnimations": {"count": outcomes.get("sub_animation_unresolved", 0)},
        "colourWrites": {"count": kinds.get(2, 0) + kinds.get(3, 0), "lasers": kinds.get(2, 0),
                         "kind3": kinds.get(3, 0)},
        "takeRate": {"count": 0 if engine else sum(1 for event in events if "animationTake" in event)},
        "engineClock": {"count": sum(1 for event in events if "animationTake" in event) if engine else 0},
        "kind3Fade": {"count": kinds.get(3, 0) if engine else 0,
                      "played": sum(1 for event in events if event["sourceCueKind"] == 3 and "animationTake" in event),
                      "notPlayed": not_played.get("kind3_anmt_fade_clip", 0)},
        "subAnimationTakes": {"count": sum(1 for event in events if "subAnimationTake" in event)},
        "speedZero": {"count": not_played.get("engine_speed_0", 0)},
        "efx": {"count": kinds.get(4, 0) + kinds.get(6, 0)},
        "laneRules": {"count": ledger["laneRules"]["loopMode2LaneOnly"]},
    }
    rows = []
    fx = cues.get("performanceFx")
    if fx:
        orders = {tuple(key) for key in fx["orders"]}
        left = [e for e in events if tuple(e.get("sourceCueOrder", ())) not in orders]
        remaining = Counter(e["sourceCueKind"] for e in left if e.get("duration") != 0)
        counts["colourWrites"].update(count=remaining[2] + remaining[3], lasers=remaining[2], kind3=remaining[3])
        counts["kind3Fade"]["count"] = remaining[3] if engine else 0
        counts["efx"]["count"] = remaining[4] + remaining[6]
        counts["subAnimationTakes"]["count"] -= fx["subAnimations"]
        if counts["subAnimationTakes"]["count"] < 0 or len(events)-len(left) != len(orders):
            raise ValueError("Stage performance coverage does not match the compiled cues")
    for name, (state, text, adapter) in UNIT_GAP_ROWS.items():
        values = counts[name]
        if not values["count"]:
            continue
        record = f"song:{song}/stage/unit/{name}"
        reason = text.format(**values)
        rows.append(row(record, "stage.unit", state, target=values, reason=reason,
                        **({"adapter": adapter} if adapter else {})))
    budget = ledger.get("materialBudget") or {}
    if "tolerance" in budget:
        rows.append(row(f"song:{song}/stage/unit/materialFit", "stage.unit", "approximated",
                        reason=budget["rule"], target=budget))
    for item in budget.get("dropped", ()):
        state, text, adapter = BUDGET_ROW
        rows.append(row(f"song:{song}/stage/unit/materialBudget/{item['take']}", "stage.unit", state,
                        target={k: item[k] for k in ("take", "keys", "events", "materials")}, adapter=adapter,
                        reason=text.format(take=item["take"], keys=item["keys"], events=item["events"],
                                           materials=", ".join(item["materials"]))))
    return rows


def controller_row(song, controller):
    """The controller palette stand-in row (port_song CONTROLLER_RULE), or None when no cue reads the controller."""
    if not controller or not controller.get("commandedSelectorCues"):
        return None
    rule = controller.get("paletteRule") or {}
    return row(f"song:{song}/stage/controllerPalette", "stage.palette", "approximated",
               target={"palette": controller["argument"], "centre": rule.get("centre"), "slot": rule.get("slot"),
                       "standIn": bool(rule.get("standIn")), "cues": controller["commandedSelectorCues"],
                       **({"activations": controller["activations"]} if "activations" in controller else {})},
               reason="Stand-in (decision made for the user 2026-12-12, sifac_stage_registry.CONTROLLER_STAND_IN_RULE)"
                      f": colour code 1 reads the gameplay controller member, which a SIFAS MV does not have; cues "
                      f"{controller['commandedSelectorCues']} read the centre member's palette "
                      f"{controller['argument']} (slot {rule.get('slot')}"
                      + (", slot 1 for an even member count" if rule.get("standIn") else "") + "), not a source value.")


def member_rows(song, stand_ins):
    """One row per P2 roster stand-in (sifac_port_stock.STAND_IN_RULE)."""
    return [row(f"song:{song}/slot{item['slot']}/member", "member.standIn", "approximated",
                target={"slot": item["slot"], "chara": item["chara"], "member": item["member"]},
                reason=f"Stand-in: {item['source']} has no SIFAS member; {item['standIn']} plays the slot "
                       f"({item['rule']}). Not a source value.")
            for item in stand_ins]


def _performance_rows(rows, cues, overlay):
    """Supersede historical stage gaps only for records consumed by the current song."""
    fx = cues.get("performanceFx") or {}
    orders = {tuple(key) for key in fx.get("orders", ())}
    events = [e for e in cues.get("events", ()) if
              tuple(e.get("sourceCueOrder", ())) in orders or
              (e.get("cue.kind") == 4 and e.get("cue.name") in ("flower", "dustray")
               and fx.get("activations", {}).get("fall" if e["cue.name"] == "flower" else "dust"))]
    shots = {(e["cue.id"], e["sourceFrame"]) for e in events if "sourceFrame" in e}
    names = {e.get("cue.name") for e in events}
    used = {f"lsb/{e['laserIndex']}" for e in events if e.get("cue.kind") == 2 and "laserIndex" in e}
    used.update(f"bma/{e['subAnimationTake']}.bmarc" for e in events if "subAnimationTake" in e)
    if (overlay or {}).get("depth"):
        used.add("lgt/dofData")
    for entry in rows:
        record = entry["record"]
        key = record.split("/", 1)[-1]
        target = entry.get("target") or {}
        matched = (record.startswith("stage:") and
                   (key in used or (key.startswith("gmk/") and key.partition(":")[2] in names)))
        if entry["kind"] == "stage.gmk.kind4":
            matched = (target["gmk"]["id"], target["frame"]) in shots
        if matched and entry["state"] == "deferred":
            yield row(record, entry["kind"], "approximated", target=target,
                      reason="LGT defaults feed the camera depth passes and any animated focus controls."
                      if key == "lgt/dofData" else
                      "This song uses the native stage performance approximation. See stage/performanceFx.")
        else:
            yield entry


def apply(rows, *, song, btlb, cues, stage, controller=None, stand_ins=(), overlay=None):
    """rows with the unit stage event rows in place of stage_event_rows' rows of the same op 2xx events (unit stage
    only), plus the unit gap rows, the controller palette row and the member stand-in rows."""
    rows = list(_performance_rows(rows, cues, overlay)) if cues.get("performanceFx") or overlay else list(rows)
    if (cues.get("stageLedger") or {}).get("kind") == "unit":
        replaced = unit_event_rows(song, btlb["events"], btlb["tracks"], cues, stage)
        present = {entry["record"] for entry in rows}
        rows = [replaced.get(entry["record"], entry) for entry in rows]
        rows += [entry for record, entry in replaced.items() if record not in present]
        rows += unit_gap_rows(song, cues)
    if fx := cues.get("performanceFx"):
        rows.append(row(f"song:{song}/stage/performanceFx", "stage.performance", "approximated",
                        target={k: v for k, v in fx.items() if k != "orders"},
                        reason="Native transform curves drive beam fans (reference spread), shaft width, "
                               "batched particles and audience lights. Wide spot banks use white. "
                               "Monitor cuts fade stage artwork without EFX movie frames."))
    extra = controller_row(song, controller)
    if extra is not None:
        rows.append(extra)
    rows += member_rows(song, stand_ins)
    return rows
