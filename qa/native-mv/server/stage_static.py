"""Static stages: a song that gives the stage no stage command (maintainer decision D02 static (a), 2026-12-11).

In the source a gimmick moves only when a song cue starts it, so a stage the song gives no cue shows its BML rest pose
and nothing more (r21 A9: gimmick play 0x22de20 is reached only from the song-control handlers; static nodes keep
their load-time matrices). ModTools ``compile_cues`` then raises ``NoStageCues`` with a typed reason. Three reasons
mean the source data itself has no stage command for this stage in this song:

- ``no_op299``: the ordinary (3, 1) track has no op 299 command and no op 2xx command selects a record of the stage;
- ``no_op299_record``: op 299 commands exist, but no laned record of the stage has their groups, so the original plays
  nothing for them;
- ``past_duration``: every op 299 command that selects a record starts at or after the song's duration.

Only those install the stage without cue movement, with the outcome in the receipt (``staticStage``) and in the
standalone material-target descriptor, which lets ``stage_timeline_transforms.install`` accept the empty motion. The
other reasons stay refusals of ``stage_cue_tracks``: ``unit_stage_commands`` without the unit inputs (below),
``no_ordinary_track`` (no single (3, 1) track: which one the engine reads is not decoded) and the caller errors
``no_soundtrack`` / ``bad_duration``.

Unit stage commands (``stage_cue_tracks`` with ``unit``, see ``unit_inputs``; ``UNIT_STAGE_RULE``, 2026-12-12): an
Aqours / Saint Snow song drives an st101-st112 stage with op 201-212, which ``compile_cues`` does not compile.
``stage_cue_tracks`` then compiles them with ModTools ``sifac_stage_unit_program.compile_unit_cues``, drops its
ledger lane (``stage_lanes``) and returns the stage lanes, which have the ``compile_cues`` shape, for the same takes /
material / monitor path, with a receipt (``unitStageProgram``: rule, counts per kind, typed outcomes, ledger lane summary, the lane-rule and
laser differences and the gaps). Works first: the lasers of a unit stage are not built (``UNIT_LASER_RULE``) and the
op299 lane rules have no unit form (``UNIT_LANE_RULE``); both are counted in the receipt. A kind-1 activation's
stage source cue carries its commanded colour code as the material palette selector (``UNIT_PALETTE_RULE``), so the
material program colours its take from the op 2xx colour and only code 1 reads the controller palette. Without
``unit`` the 'unit_stage_commands' outcome is raised as before. ``scene_mode`` gives compile_program the stage group
of the PAC (``SCENE_MODE_RULE``).

The ledger also names two limits (``STATIC_EDITOR_GAP``, ``STATIC_DEVICE_CHECK``). The editor MVSTG packet
(``stage_scene_motion.encode_motion``) needs at least one curve, so a static stage whose motion document has none
installs through the standalone Timeline route only and has no MV studio editor form (one that keeps a monitor curve,
such as st101 with 0540, still has one). And no device has played a
static stage yet; the batched device check takes it, including the song's monitor-mode material curves that a static
stage still carries (st101 with 0540: 3 'monitor_' curves; that the engine applies the monitor mode on a stage with no
stage command is plausible but not traced).
"""

from collections import Counter
from pathlib import Path

STATIC_STAGE_REASONS = ("no_op299", "no_op299_record", "past_duration")
STATIC_STAGE_RULE = (
    "D02 static (a): a song whose stage timeline gives this stage no stage command (ModTools NoStageCues no_op299, "
    "no_op299_record or past_duration) installs it without cue movement, its BML rest pose as in the source (r21 A9: "
    "a gimmick moves only when a song cue starts it); op 2xx unit commands (unit_stage_commands) are not a static "
    "stage (they compile with the unit stage program, UNIT_STAGE_RULE, or are refused), and an unusable cue source "
    "(no_ordinary_track, no_soundtrack, bad_duration) stays refused")
STATIC_EDITOR_GAP = (
    "the editor MVSTG packet (stage_scene_motion.encode_motion) needs at least one curve, material curve, laser "
    "motion, member-lighting flag or stored take, so a static stage whose motion document has none installs through "
    "the standalone route only and has no MV studio editor form (ledgered; an empty editor packet would need a "
    "runtime change)")
STATIC_DEVICE_CHECK = (
    "D02 static (a): no device has played a static stage. In the batched device check, install the song with this "
    "static stage (standalone route) and check that the MV plays to its end, that the stage stays in its rest pose "
    "with no take and no laser, and that any 'monitor_' material curve the song's monitor-mode commands still drive "
    "plays (that the engine applies the monitor mode on a stage with no stage command is not traced)")

UNIT_STAGE_REASON = "unit_stage_commands"
UNIT_STAGE_RULE = (
    "unit stage commands (2026-12-12, works first: Aqours / Saint Snow songs on st101-st112 build, every gap "
    "ledgered): when compile_cues ends with NoStageCues 'unit_stage_commands' (op 201-212 commands select typed "
    "records of the stage), the stage lanes come from ModTools sifac_stage_unit_program.compile_unit_cues with its "
    "defaults except: clip_lookup 'engine' on the stage's motion archive entries with the same take_names (as the "
    "ordinary compile_cues call), stage_group of the stage id (STAGE_GROUP_RULE: st101-st112 -> 1), laser_presets = "
    "the record count of the stage's laser_data.lsb, and chart_tempo_map = the chart channel 1 tempo map of the "
    "song's score (BLINK_TEMPO_RULE, the op 212 auto blink period: chart 00 of a score PAC, with tempo_maps_agree over "
    "its charts, or the chart SCD given; any other score gives none, and an auto-period op 212 is then refused). So the "
    "track is (3, 1) for the whole song (success_latch_off, like compile_cues without an ending), the take rate 1x "
    "(rate 'unit'), kind3 'none', sub_animation 'unresolved', take_advance 'none', dispatch delay 0. The ledger lane "
    "(LEDGER_RULE) is dropped with stage_lanes and summarized; the stage lanes feed the same take, material curve and "
    "monitor path as compile_cues lanes. With the engine rules (prepare_stage engine_rules) the options are those "
    "of UNIT_ENGINE_RULE instead")
UNIT_ENGINE_RULE = (
    "unit stage engine rules (2026-12-12, E3 for every song): with prepare_stage(engine_rules='e3') the compile_cues "
    "engine scene options map to compile_unit_cues: rate 'engine_double' (SPEED_RULE: values.speed = 2 x "
    "gimmickSpeed), take_advance 'engine' (TAKE_ADVANCE_RULE, the shared ENGINE_TAKE_ADVANCE_RULE), first_update "
    "'dispatch_frame', kind3 'fade_driven' with the same ANMT takes, fps and end frames (KIND3_RULE), sub_animation "
    "'engine' (SUB_ANIMATION_RULE), clip_lookup 'engine' as before, and the track of the ending: ending 'success' "
    "with a switch frame (sifac_stage_program.ending_switch_frame of F69, the same frame as the op299 lanes) gives "
    "track 'success_latch_on' with latch_frame = that frame (BRANCH_RULE: (3, 1) before it, (3, 2) from it on); "
    "no switch frame, or ending 'fail', gives 'success_latch_off' ((3, 1) for the whole song). compile_unit_cues has "
    "no BTL fire clock or frame-0 window option (DISPATCH_MODEL_RULE: lane onsets stay on the nominal frame time, "
    "dispatch delay 0), so the unit lanes keep the nominal onsets. The sub-animation takes (values.subAnimationTake "
    "/ Speed / Stop) and the kind-3 light values have no consumer (ledgered)")
UNIT_LANE_RULE = (
    "lane rules: compile_cues' source lane rules (loop0 'clip_end' with take_lengths, loop2 'finish_cycle_hold') are "
    "op299 rules with no unit form, so the take and material lanes are the unit lanes themselves: transform takes "
    "compile without l0_lane_ends (a loop-mode 0 take plays to its take end or its window end, with no end-frame hold "
    "and no rest restore at the clip end), a loop-mode 2 take gets no take (ModTools outcome "
    "loop_mode_2_take_lane_only), and material_lane_ends finds no clip_end event, so no Mod.a cue fade runs. The "
    "receipt counts the activations this changes (laneRules)")
UNIT_LASER_RULE = (
    "lasers: not built for a unit stage (works first). sifac_native_laser.compile_schedule compiles op299 lanes "
    "(compile_cues) with one preset and the authored LSB colours per lane; the unit laser activations change the "
    "preset inside a lane (op 210 laserPreset), the gimmick speed, the ray count, the per-ray colour codes and the "
    "laser interval (op 210 p[0xc]), none of which it takes. Its compile ends with the same NoStageCues "
    "'unit_stage_commands', so the schedule is the empty one (no preset, no emitter; with skip_empty_laser_rig no "
    "laser rig). The receipt counts the dropped laser activations, their lanes and presets (lasers)")
UNIT_GAPS = (
    "kind-3 spotlights: kind3 'none' (ModTools outcome kind3_clip_time_fade_driven): their fade-driven clip time and "
    "light values have no consumer, so a kind-3 activation plays no take and no light",
    "op 2xx colour writes reach the material program only for kind-1 records (UNIT_PALETTE_RULE); the op 210 ray "
    "colours (values rayColourCodes / rayPaletteIndices) have no consumer because no laser is built "
    "(UNIT_LASER_RULE), and the colour of a kind-3 record has none (kind3 'none')",
    "sub-animations (op 210/212 p[2], ModTools outcome sub_animation_unresolved) are not played",
    "takes run at 1x (rate 'unit'): the engine's 2x gimmick rate and take advance belong to the engine rule set, "
    "which no ordinary port applies yet",
    "track (3, 1) plays for the whole song; the success-branch (3, 2) commands are ledgered (branch_not_selected)",
    "kind-4 / kind-6 records (efx, particles) have no adapter (sourceEffectPlan effectsRequiringAnAdapter, as for "
    "op299 songs)",
    "no device has played a unit stage: the batched device check takes one Aqours song on st101 (the takes move, "
    "the MV plays to its end, no laser)",
)
UNIT_ENGINE_GAPS = (
    "kind-3 spotlights: kind3 'fade_driven': an ANSK-only clip plays its run-then-fade take "
    "(stage_scene_takes.ENGINE_RULE), an ANMT clip (its time is the fade value) plays no take "
    "(sifac_0540_stage.ENGINE_TAKE_FILTER_RULE), and the kind-3 light values have no consumer",
    "op 2xx colour writes reach the material program only for kind-1 records (UNIT_PALETTE_RULE); the op 210 ray "
    "colours (values rayColourCodes / rayPaletteIndices) have no consumer because no laser is built "
    "(UNIT_LASER_RULE), and the colour of a kind-3 record has none",
    "sub-animations (op 210/212 p[2], SUB_ANIMATION_RULE): resolved to their '<clip>0N' takes "
    "(values.subAnimationTake), which no consumer plays",
    "lane onsets on the nominal frame time (no BTL fire clock or frame-0 window in compile_unit_cues, "
    "UNIT_ENGINE_RULE)",
    "kind-4 / kind-6 records (efx, particles) have no adapter (sourceEffectPlan effectsRequiringAnAdapter, as for "
    "op299 songs)",
    "no device has played a unit stage: the batched device check takes one Aqours song on st101 (the takes move, "
    "the MV plays to its end, no laser)",
)
UNIT_MATERIAL_BUDGET_RULE = (
    "material budget (works first, unit stages only): the unit lanes play whole-song loop-mode 1 material takes whose "
    "unrolled curves can exceed the material program's limits (ModTools compile_native_material_curves: 100000 "
    "segments, 100000 keys; st101 101_colorLine_01 alone, 9 floor_line materials' _EmissiveColor: 87316 keys on 1210, "
    "82285 on 1900, 95036 on 1910, and the whole program 116000-136000). The limits are not raised and nothing is decimated: "
    "when the compile refuses for a limit, the material take with the most keys (compiled alone; a take over a limit "
    "on its own counts as the largest) is left out of the material program, its materials keep their rest values, "
    "and the compile is retried until it fits. The receipt lists every take left out with its materials and key count "
    "(unitStageProgram.materialBudget)")
SCENE_MODE_RULE = (
    "scene mode (research r13 colorflag C1-C5, ModTools STAGE_GROUP_RULE / PALETTE_RULE, 2026-12-12): the colour flag "
    "of the loaded stage is its s_stage_datas group (sifac_stage_unit_program.stage_group of the PAC's stage id: "
    "st001-st019 0, st101-st112 1, st301-st312 2), and sifac_stage_emission.compile_program's scene_mode is the same "
    "mapping of a record colour code to a palette index (group 0: 11..19 -> 1..9; group 1/2: 11..19 kept, 20 -> 21, "
    "21 -> 22). prepare_stage passed 0 for every stage, right for st001-st019 and wrong for st101-st112; it now "
    "passes the group. A PAC whose name is no SIFAC stage id (a stand-in file) keeps 0, the previous value. The "
    "receipt (sceneMode) is written only for a group other than 0, so every group 0 output is unchanged")
UNIT_PALETTE_RULE = (
    "unit stage colour (2026-12-12, ModTools COLOUR_RULE / PALETTE_RULE): an op 2xx activation of a kind-1 record "
    "carries the colour code its op wrote (values.colourCode: the record byte +0x30, obj+0x108, which is also the GMK "
    "row field that materialPalette.selectorMode is read from; a colour-locked record, values.colourLocked, keeps its "
    "authored code). The stage lanes therefore carry, for every such activation, a copy of its stageSourceCue whose "
    "materialPalette.selectorMode is that code (the authored one stays in unitFields.colourCode), so "
    "sifac_stage_emission.compile_program colours the take from the commanded code: with scene_mode = the stage group "
    "(SCENE_MODE_RULE) its palette index is values.paletteIndex (PALETTE_RULE: _palette_index is the same mapping), "
    "and only an activation whose code is 1 (controller member) reads the caller's controller_palette. The receipt "
    "(unitStageProgram.palette) counts the kind-1 activations, those whose code differs from the authored one, the "
    "locked ones, the codes, and the activations and cue ids that read the controller (code 1); a consumer that "
    "judges the controller palette per cue must read the activation's code, not the record's authored selector. "
    "st101: 1210 commands another code than the authored one in 87 of 111 kind-1 activations (68 of 90 take "
    "activations) and code 1 in 22 (cues 1, 3, 6, 8, 10); 1900 and 1910 command codes 0 / 20 / 21 only, so none "
    "reads the controller")
_MATERIAL_LIMITS = ("exceeds the material segment limit", "exceeds the material key limit")
# The compile_cues options the unit program shares; the engine scene options map by UNIT_ENGINE_RULE
# (unit_engine_options); any other one has no unit form here.
_UNIT_CUE_OPTIONS = ("audio_lead", "tempos", "source_id", "duration", "take_names", "motion_entries")
_ENGINE_CUE_OPTIONS = ("rate", "clip_lookup", "clock", "frame0", "take_advance", "kind3", "anmt_takes", "take_fps",
                       "take_end_frames", "ending", "appeal_frame")


def unit_engine_options(options, stage_timeline):
    """(compile_unit_cues options, record) of ``UNIT_ENGINE_RULE`` for the compile_cues engine scene options (the
    ENGINE_SCENE_OPTIONS set, kind3 'fade_driven' with its ANMT inputs, ending 'success' with appeal_frame or
    'fail'). Anything else is refused."""
    from webtools.core import sifac_stage_program

    engine = sifac_stage_program.ENGINE_SCENE_OPTIONS
    if (any(options.get(key) != value for key, value in engine.items()) or options.get("kind3") != "fade_driven"
            or options.get("ending") not in ("success", "fail")
            or (options["ending"] == "success") != (options.get("appeal_frame") is not None)):
        raise ValueError("The unit stage program takes the engine scene options only as the whole engine rule set "
                         "(UNIT_ENGINE_RULE).")
    switch = (sifac_stage_program.ending_switch_frame(stage_timeline, options["appeal_frame"])
              if options["ending"] == "success" else None)
    unit = {"rate": "engine_double", "take_advance": "engine", "first_update": "dispatch_frame",
            "kind3": "fade_driven", **{key: options[key] for key in ("anmt_takes", "take_fps", "take_end_frames")},
            "sub_animation": "engine",
            **({"track": "success_latch_on", "latch_frame": switch} if switch is not None else {})}
    return unit, {"rule": UNIT_ENGINE_RULE, "ending": options["ending"], "appealFrame": options.get("appeal_frame"),
                  "latchFrame": switch, "track": unit.get("track", "success_latch_off")}


def chart_tempo(score):
    """(chart_tempo_map or None, chart name or None, tempo_maps_agree or None) of the song's score path for the op 212
    auto blink period (``UNIT_STAGE_RULE``): a chart channel 1 SCD ('score_<song>_<NN>_<name>_ch1.scd') is read as
    given; a score PAC ('.pac') gives its first chart 00 channel 1 SCD and whether every chart channel 1 SCD has the
    same map. Anything else (another SCD, a PAC without a chart 00 channel 1 SCD) gives no map."""
    import re
    from webtools.core import sifac_stage_source, sifac_stage_unit_program

    pattern = re.compile(r"score_\d{4}_(\d\d)_.+_ch1\.scd", re.IGNORECASE)
    native = None

    def plain(data):
        nonlocal native
        if data.startswith(b"cmp\0"):
            native = native or sifac_stage_source.decoder_modules()[0]
            return sifac_stage_source._decompress(data, native)
        return data

    if score.suffix.casefold() == ".scd":
        if pattern.fullmatch(score.name) is None:
            return None, None, None
        return sifac_stage_unit_program.read_chart_tempo_map(plain(score.read_bytes())), score.name, None
    if score.suffix.casefold() != ".pac":
        return None, None, None
    native = sifac_stage_source.decoder_modules()[0]
    charts = {name: plain(data) for name, data in sifac_stage_source._arc(score.read_bytes(), native).items()
              if pattern.fullmatch(name)}
    first = sorted(name for name in charts if pattern.fullmatch(name).group(1) == "00")
    if not first:
        return None, None, None
    maps = {name: sifac_stage_unit_program.read_chart_tempo_map(data) for name, data in charts.items()}
    return maps[first[0]], first[0], all(row == maps[first[0]] for row in maps.values())


def _counts(rows):
    return dict(sorted(Counter(rows).items()))


def unit_palette_lanes(tracks):
    """(lanes, receipt) of ``UNIT_PALETTE_RULE``: the unit stage lanes with every kind-1 activation's
    stageSourceCue.materialPalette.selectorMode set to its commanded colour code (a copy; locked records and
    activations whose code is the authored one are unchanged) and the palette receipt."""
    lanes, rows = [], []
    for lane in tracks:
        events = []
        for event in lane["events"]:
            cue, values = event["stageSourceCue"], event["values"]
            palette = cue.get("materialPalette")
            if cue.get("kind") != 1 or palette is None:
                events.append(event)
                continue
            authored, locked = palette["selectorMode"], bool(values.get("colourLocked"))
            code = authored if locked else values["colourCode"]
            if type(code) is not int:
                raise ValueError(f"The unit stage activation of gimmick {cue.get('id')} has no colour code "
                                 "(UNIT_PALETTE_RULE).")
            rows.append({"cue": cue.get("id"), "authored": authored, "code": code, "locked": locked,
                         "take": "animationTake" in values})
            events.append(event if code == authored else {
                **event, "stageSourceCue": {**cue, "materialPalette": {**palette, "selectorMode": code}}})
        lanes.append({**lane, "events": events})
    differs = [row for row in rows if row["code"] != row["authored"]]
    return lanes, {
        "rule": UNIT_PALETTE_RULE, "kind1Activations": len(rows), "commandedDiffers": len(differs),
        "takeActivations": sum(row["take"] for row in rows),
        "takeActivationsCommandedDiffers": sum(row["take"] for row in differs),
        "colourLocked": sum(row["locked"] for row in rows),
        "codes": _counts(str(row["code"]) for row in rows),
        "authoredController": sum(row["authored"] == 1 for row in rows),
        "controller": sum(row["code"] == 1 for row in rows),
        "controllerCues": sorted({row["cue"] for row in rows if row["code"] == 1})}


def ledger_commands(ledger):
    """[{"event", "track", "opcode", "frame", "unitType", "outcome"}] of the unit ledger lane events (``LEDGER_RULE``):
    the commands that produced no activation, one row each, with the timeline event index (``read_timeline``'s
    'index', the file order of the BTLB events) taken from the event id '<source id>:ledger:<index>:<kind>.<id>', for
    a consumer that gives every op 2xx event of the song its own ledger row (port_song P12)."""
    rows = []
    for event in ledger:
        values = event["values"]
        rows.append({"event": int(event["id"].rsplit(":", 2)[1]), "track": values["track"],
                     "opcode": values["opcode"], "frame": values["sourceFrame"], "unitType": values["unitType"],
                     "outcome": values["outcome"]["type"]})
    return rows


def unit_stage_tracks(stage_timeline, gimmicks, lasers, *, stage_id, score, audio_lead, tempos, source_id, duration,
                      take_names, motion_entries, engine=None):
    """(stage lanes, receipt) of ``UNIT_STAGE_RULE``: ModTools ``compile_unit_cues`` on the stage's gimmick table
    (``gimmicks``: the decoded gimmick_data.gmk; ``lasers``: its laser_data.lsb or None), without the ledger lane,
    with the commanded colour codes as the kind-1 palette selectors (``unit_palette_lanes``, ``UNIT_PALETTE_RULE``).
    ``engine``: the (options, record) of ``unit_engine_options`` (``UNIT_ENGINE_RULE``), or None."""
    from webtools.core import sifac_stage_cues, sifac_stage_lighting, sifac_stage_unit_program as unit

    group = unit.stage_group(stage_id)
    presets = None if lasers is None else len(sifac_stage_lighting.parse_stage_laser_data(lasers)["records"])
    chart, chart_name, agree = chart_tempo(Path(score))
    options = {"clip_lookup": "engine", "stage_group": group, "laser_presets": presets, "chart_tempo_map": chart,
               "tempo_maps_agree": agree, **(engine[0] if engine is not None else {})}
    lanes = unit.compile_unit_cues(stage_timeline, unit.unit_cues(gimmicks), audio_lead=audio_lead, tempos=tempos,
                                   source_id=source_id, duration=duration, take_names=take_names,
                                   motion_entries=motion_entries, **options)
    tracks, palette = unit_palette_lanes(unit.stage_lanes(lanes))  # UNIT_PALETTE_RULE
    ledger = [event for lane in lanes if lane["kind"] == "ledger" for event in lane["events"]]
    activations = [event for lane in tracks for event in lane["events"]]
    takes = [event for event in activations if "animationTake" in event["values"]]
    lasers_dropped = [(lane["label"], event) for lane in tracks for event in lane["events"]
                      if "laserIndex" in event["values"]]
    outcomes = [row["type"] for event in activations for row in event["values"]["outcomes"]]
    receipt = {
        "rule": UNIT_STAGE_RULE, "reason": UNIT_STAGE_REASON, "stage": stage_id,
        "options": {"track": options.get("track", "success_latch_off"), "rate": options.get("rate", "unit"),
                    "clip_lookup": "engine", "stage_group": group, "laser_presets": presets,
                    "kind3": options.get("kind3", "none"), "sub_animation": options.get("sub_animation", "unresolved"),
                    "take_advance": options.get("take_advance", "none"), "dispatch_delay_ms": 0,
                    "first_update": "dispatch_frame",
                    **({"latch_frame": options["latch_frame"]} if "latch_frame" in options else {})},
        **({"engine": {**engine[1],
                       "subAnimationActivations": sum(1 for event in activations
                                                      if "subAnimationTake" in event["values"]),
                       "kind3Clips": _counts(event["values"]["kind3Clip"] for event in activations
                                             if "kind3Clip" in event["values"])}} if engine is not None else {}),
        "chartTempo": {"chart": chart_name, "mapsAgree": agree, "tempoRows": None if chart is None else len(chart["rows"])},
        "lanes": len(tracks), "activations": len(activations),
        "activationsByKind": _counts(str(event["values"]["sourceCueKind"]) for event in activations),
        "takeActivations": len(takes), "takes": sorted({event["values"]["animationTake"] for event in takes}),
        "outcomes": _counts(outcomes),
        "ledger": {"rule": unit.LEDGER_RULE, "events": len(ledger),
                   "outcomes": _counts(event["values"]["outcome"]["type"] for event in ledger),
                   "opcodes": _counts(str(event["values"]["opcode"]) for event in ledger),
                   "commands": ledger_commands(ledger)},
        "laneRules": {"rule": UNIT_LANE_RULE,
                      "loopMode0TakeActivations": sum(
                          1 for event in takes
                          if sifac_stage_cues.engine_loop_mode(event["stageSourceCue"]["loopMode"]) == 0),
                      "loopMode2LaneOnly": outcomes.count("loop_mode_2_take_lane_only")},
        "lasers": {"rule": UNIT_LASER_RULE, "droppedActivations": len(lasers_dropped),
                   "lanes": sorted({label for label, _ in lasers_dropped}),
                   "presets": sorted({event["values"]["laserIndex"] for _, event in lasers_dropped})},
        "palette": palette,
        "gaps": list(UNIT_GAPS if engine is None else UNIT_ENGINE_GAPS)}
    return tracks, receipt


def _over_limit(error):
    return any(text in str(error) for text in _MATERIAL_LIMITS)


def unit_material_curves(surface, compile_curves, **options):
    """(material program, curves, budget ledger or None) of ``UNIT_MATERIAL_BUDGET_RULE``: ``compile_curves(surface,
    **options)`` (ModTools ``compile_native_material_curves``), and when it refuses for a limit the program without
    its largest material takes. Any other error is raised."""
    try:
        return surface, compile_curves(surface, **options), None
    except ValueError as error:
        if not _over_limit(error):
            raise

    def without(names):
        return {**surface, "takes": {name: take for name, take in surface["takes"].items() if name not in names},
                "events": [event for event in surface["events"] if event["take"] not in names]}

    sizes = {}
    for name in sorted(surface["takes"]):
        try:
            alone = compile_curves(without(set(surface["takes"]) - {name}), **options)
        except ValueError as error:
            if not _over_limit(error):
                raise
            sizes[name] = None  # over a limit on its own
        else:
            sizes[name] = sum(len(curve["keys"]) for curve in alone)
    dropped = []
    for name in sorted(sizes, key=lambda name: (sizes[name] is not None, -(sizes[name] or 0), name)):
        dropped.append(name)
        reduced = without(set(dropped))
        try:
            curves = compile_curves(reduced, **options)
        except ValueError as error:
            if not _over_limit(error):
                raise
            continue
        return reduced, curves, {
            "rule": UNIT_MATERIAL_BUDGET_RULE,
            "dropped": [{"take": name, "keys": sizes[name], "events": sum(1 for event in surface["events"]
                                                                          if event["take"] == name),
                         "materials": sorted(surface["takes"][name]["bindings"])} for name in dropped],
            "materialKeys": sum(len(curve["keys"]) for curve in curves)}
    raise ValueError("The unit stage's material program exceeds its limits with every take left out.")


def unit_inputs(pac, score, *, expected_sha256=None):
    """The ``unit`` inputs of ``stage_cue_tracks`` ({"gimmicks", "lasers", "stage_id", "score"}) of an original SIFAC
    stage PAC (its data.pac gimmick_data.gmk and laser_data.lsb, the stage id of its name) and the song's score path,
    for a caller that has not decoded the PAC's controls (prepare_stage passes the ones it has read)."""
    from webtools.core import sifac_stage_source

    pac = Path(pac)
    raw, _ = sifac_stage_source._read_pac(pac, expected_sha256)
    native = sifac_stage_source.decoder_modules()[0]
    try:
        controls = sifac_stage_source._arc(sifac_stage_source._arc(raw, native)["data.pac"], native)
        gimmicks = controls["gimmick_data.gmk"]
    except (KeyError, IndexError) as error:
        raise ValueError("The SIFAC stage PAC is missing its original cue table.") from error
    return {"gimmicks": gimmicks, "lasers": controls.get("laser_data.lsb"), "stage_id": pac.stem, "score": Path(score)}


UNIT_CHECK_RULE = (
    "cheap unit compile check (port_song P0, 2026-12-12): before the heavy steps, the song's stage timeline is "
    "compiled on the chosen stage PAC exactly as prepare_stage's cue step does (stage_cue_tracks with the unit inputs: "
    "compile_cues, then the unit stage program for 'unit_stage_commands'), from the PAC's gimmick table (the "
    "load_native sourceCues are parse_gimmick_data of the same gimmick_data.gmk), its motion archive entries, the "
    "chart score's clock and the source cue length. The take names are the motion archive entry names: a take name "
    "only turns a take activation into a typed outcome (take_not_available), never decides whether the program "
    "compiles, so the check refuses exactly the songs whose cue program cannot compile; the take, material, laser and "
    "budget steps still run at P1")


def unit_program_check(pac, stage_timeline, score, *, duration, expected_sha256=None):
    """(error text or None, summary) of ``UNIT_CHECK_RULE`` for one song on one stage: ``stage_cue_tracks`` of the
    song's stage timeline bytes on the stage PAC with the unit inputs, as prepare_stage runs it. None = it compiles
    (a unit stage, a static stage or an op 299 program); else the refusal text."""
    from webtools.core import sifac_stage_cues, sifac_stage_program, sifac_stage_source

    try:
        unit = unit_inputs(pac, score, expected_sha256=expected_sha256)
        entries = sifac_stage_source.read_motion_entries(Path(pac), expected_sha256=expected_sha256)
        lead, tempos = sifac_stage_program.score_clock(Path(score))
        names = {sifac_stage_program._take_name(row["name"]) for row in entries}
        tracks, ledger = stage_cue_tracks(
            stage_timeline, sifac_stage_cues.parse_gimmick_data(unit["gimmicks"]), unit=unit, audio_lead=lead,
            tempos=tempos, source_id="sifac-stage", duration=duration, take_names=names, motion_entries=entries)
    except ValueError as error:  # NoStageCues is a ValueError
        return f"{type(error).__name__}: {error}", {"rule": UNIT_CHECK_RULE, "compiles": False}
    return None, {"rule": UNIT_CHECK_RULE, "compiles": True, "reason": None if ledger is None else ledger["reason"],
                  "lanes": len(tracks), "activations": sum(len(lane["events"]) for lane in tracks)}


def stage_cue_tracks(stage_timeline, cues, *, unit=None, **options):
    """(tracks, ledger or None): ModTools ``compile_cues(stage_timeline, cues, **options)``.

    A ``NoStageCues`` whose reason is in ``STATIC_STAGE_REASONS`` gives no track and the static ledger {"rule",
    "reason", "message", "details", "editor" (``STATIC_EDITOR_GAP``), "deviceChecks" ([{"check": "staticStage",
    "rule": ``STATIC_DEVICE_CHECK``}])}. With ``unit`` (``unit_inputs``: {"gimmicks", "lasers", "stage_id",
    "score"}) a ``NoStageCues`` 'unit_stage_commands' compiles the unit program (``UNIT_STAGE_RULE``) from the same
    audio lead, tempos, source id, duration, take names and motion entries and gives its stage lanes and its receipt
    (``unit_stage_tracks``; reason 'unit_stage_commands', plus the ``NoStageCues`` message and details); a
    compile_cues option outside those and the engine scene options (``UNIT_ENGINE_RULE``, ``unit_engine_options``) has
    no unit form and is refused. Any other outcome, and 'unit_stage_commands' without ``unit``, is raised. The
    ledger's "reason" tells a static stage from a unit stage."""
    from webtools.core import sifac_stage_program

    try:
        return sifac_stage_program.compile_cues(stage_timeline, cues, **options), None
    except sifac_stage_program.NoStageCues as outcome:
        if outcome.reason in STATIC_STAGE_REASONS:
            return [], {"rule": STATIC_STAGE_RULE, "reason": outcome.reason, "message": str(outcome),
                        "details": outcome.details, "editor": STATIC_EDITOR_GAP,
                        "deviceChecks": [{"check": "staticStage", "rule": STATIC_DEVICE_CHECK}]}
        if unit is None or outcome.reason != UNIT_STAGE_REASON:
            raise
        extra = sorted(set(options) - set(_UNIT_CUE_OPTIONS) - set(_ENGINE_CUE_OPTIONS))
        if extra:
            raise ValueError(f"The unit stage program compiles with ModTools' defaults; the compile_cues options "
                             f"{extra} have no unit form here (UNIT_STAGE_RULE).") from outcome
        scene = {key: options[key] for key in _ENGINE_CUE_OPTIONS if key in options}
        engine = unit_engine_options(scene, stage_timeline) if scene else None
        tracks, receipt = unit_stage_tracks(stage_timeline, **unit,
                                            **{key: options[key] for key in _UNIT_CUE_OPTIONS if key in options},
                                            **({"engine": engine} if engine is not None else {}))
        receipt["noStageCues"] = {"message": str(outcome), "details": outcome.details}
        return tracks, receipt


def scene_mode(pac):
    """(compile_program scene_mode, receipt or None) of ``SCENE_MODE_RULE`` for the stage PAC path: the stage group
    of its stage id, or 0 for a name that is no SIFAC stage id. The receipt is given only when the mode is not 0."""
    from webtools.core import sifac_stage_unit_program

    stage = Path(pac).stem
    try:
        group = sifac_stage_unit_program.stage_group(stage)
    except ValueError:
        return 0, None
    return group, ({"rule": SCENE_MODE_RULE, "stage": stage, "sceneMode": group} if group else None)


def stage_laser_schedule(static_stage, compile_schedule, *args, **kwargs):
    """ModTools ``sifac_native_laser.compile_schedule(*args, **kwargs)`` (passed as ``compile_schedule``).

    The laser schedule compiles the same gimmick cue source (``stage["sourceCues"]``) on the same stage timeline, so
    for a static stage (``static_stage``: the ledger of ``stage_cue_tracks``) its cue compile ends with the same
    ``NoStageCues``: no laser is started, and the schedule is the one compile_schedule returns for a stage without
    a laser lane (no preset, no emitter). The same holds for a unit stage (``static_stage``: the receipt of
    ``unit_stage_tracks``, reason 'unit_stage_commands'; ``UNIT_LASER_RULE``). Any other outcome, and every outcome
    of a stage that is neither, is unchanged."""
    from webtools.core import sifac_native_laser, sifac_stage_program

    try:
        return compile_schedule(*args, **kwargs)
    except sifac_stage_program.NoStageCues as outcome:
        if static_stage is None or outcome.reason != static_stage["reason"]:
            raise
        return {"fps": sifac_native_laser._FPS, "presets": {}, "emitters": []}
