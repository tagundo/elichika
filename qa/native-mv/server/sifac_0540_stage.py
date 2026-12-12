"""Prepare a compatible SIFAC stage with its original lighting, materials and laser cues."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from struct import Struct

import UnityPy

from plan_sifac_stage_effects import describe_effects
from stage_laser_scene import add_laser_meshes
from stage_scene_fixture import require
from stage_scene_hierarchy import replace_sifac_stage, stage_fog_section
from stage_monitor_emission import monitor_logo_curves
from stage_shaft_scene import add_shaft_meshes, shaft_alpha_curves
from stage_shader_emission import forward_point_lights
from stage_static import UNIT_STAGE_REASON, scene_mode, stage_cue_tracks, stage_laser_schedule, unit_material_curves
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source
from webtools.core.sifac_stage_timeline import check_stage_brightness


DURATION = 5_313_601 / 48_000
_F32 = Struct("<f")

# prepare_stage(engine_rules=...): the engine rule sets. "e3" is the approved r18 / r20 engine rule set (E3), one rule
# for every song: nothing in it is per song, every song value is read from the song's own source data.
ENGINE_RULE_SETS = ("e3",)
REMOVAL_HOLD_SOURCE = (
    "rule-based (2026-12-12, engine rules for every song with no song table): REMOVAL_HOLD_RULE is the eboot's "
    "detach behaviour (ModTools sifac_stage_material_motion, traced addresses), so it holds for every song, and the "
    "refusals only the hold raises fall back to no hold (REMOVAL_HOLD_FALLBACK); before it, 2026-12-11 had it on for "
    "0550 only (decision sheet D01 answer, Claude's technical default; ENGINE_SONGS, retired)")
ENGINE_UNIT_OPCODES = range(201, 213)
_CHART_CH1 = re.compile(r"(score_\d+_\d\d_.+_ch)1(\.scd)", re.IGNORECASE)
ENDING_APPEAL_RULE = (
    "appeal note frame of the played chart (engine rules, 2026-12-12): F69 (sifac_stage_program.ENDING_RULE) is read "
    "from the chart the port plays. A chart channel 1 SCD score_<song>_<NN>_<name>_ch1.scd (port_song P1 passes the "
    "chart P0 chose by its chart rule, variant 00) is read with the channel 5 SCD of the same chart next to it, "
    "score_<song>_<NN>_<name>_ch5.scd (appeal_note_frame); a score PAC gives the value of chart 00 "
    "(score_appeal_frame difficulty '00'; 0200, 0500, 1180 and 1390 differ between difficulties). The switch frame "
    "is ending_switch_frame of the scene BTL; ending 'success' then plays (3, 1) before it and only (3, 2) from it on, "
    "and with no op299 / op 2xx event at or after F69 the whole song is (3, 1). When F69 cannot be read (no channel 5 "
    "SCD next to the chart, no type-69 note or more than one) the ending is 'fail' ((3, 1) for the whole song, the "
    "play in which the latch never sets) and the receipt records why (appealSource.appealError); the song still "
    "builds")
ENGINE_TAKE_FILTER_RULE = (
    "activations no consumer plays (engine rules, works first, every one counted in engineRules.takeFilter): "
    "(a) a kind-3 ANMT clip (values.kind3Clip 'fade', speed 0: its clip time is the cue fade value, values."
    "clipTimeKeys) has no consumer: stage_scene_takes.ENGINE_RULE runs 'run_then_fade' clips only and the material "
    "program compiles kind-1 records only; (b) a take activation at engine speed 0 (gimmickSpeed 0: the engine "
    "attaches the clip and never advances it, so it shows the clip at clipIn; 1460 and 1520 have 4 op 201 kind-1 "
    "activations each) has no form in the material curves (ModTools compile_native_material_curves takes speeds in "
    "(0, 16]) nor in the engine take lanes. Both keep their lane and cue row but lose values.animationTake "
    "(values.takeNotPlayed names the take and why), so the record's joints and materials keep what the lanes before "
    "them left (with removal_hold the last value of a loop-mode 1/2 take) instead of the clip. (c) A kind-3/4 "
    "activation at the engine rate whose take is a material take is not handed to sifac_stage_emission."
    "compile_program, which compiles kind-1 records only (it skips every other kind after refusing one that carries "
    "the engine rate), so the material program is the same; its material animation is not played")
LASER_ENDING_RULE = (
    "laser lanes (engine rules): sifac_native_laser.compile_schedule (this ModTools gitlink) compiles its lanes on the "
    "nominal clock with no ending and no blink; the lasers keep that, and the receipt records whether the ending of "
    "the stage lanes would change a laser lane (laserLanes.unchangedByEnding, the differing lanes) instead of "
    "refusing the song. A unit or static stage builds no laser (stage_static.UNIT_LASER_RULE / STATIC_STAGE_RULE). "
    "No registered stage builds a laser lane today (st011 has no laser gimmick; st101 is a unit stage)")
# The ModTools compile_native_material_curves refusals that only removal_hold raises (REMOVAL_HOLD_RULE's "not
# traced" and "refused" cases): a material program refused by one of them compiles without the hold (works first).
REMOVAL_HOLD_FALLBACK = (
    "The removal of a palette-replaced modifier on a loop-mode 1/2 SIFAC cue is not traced",
    "A SIFAC material property loses a holding and a restoring cue at one time",
    "A loop-mode 2 SIFAC material cue window ends exactly on a take cycle boundary")
ENGINE_RULES_RULE = (
    "engine rules 'e3' (the approved r18 / r20 engine rule set; user decisions 2026-12-11: r18 (ga) and D01 success "
    "ending; 2026-12-12: E3 for every song, no song table; every value comes from ModTools or the song's own source "
    "data, none is computed here): both lane sets come from ONE compile_cues timeline: sifac_stage_program."
    "ENGINE_SCENE_OPTIONS (rate 'engine_double' = ENGINE_RATE_RULE, clip_lookup 'engine' on the stage's motion archive "
    "entries, clock 'btl_fire' = BTL_FIRE_RULE, frame0 'btl_window' = FRAME0_RULE, take_advance 'engine' = "
    "sifac_stage_engine_rules.ENGINE_TAKE_ADVANCE_RULE and TAKE_FREEZE_RULE), kind3 'fade_driven' (KIND3_FADE_RULE / "
    "KIND3_LIGHT_RULE, with the ANMT takes, fps and end frames of the motion archive entries) and the ending of "
    "ENDING_APPEAL_RULE; the take lanes add loop0 'clip_end' and loop2 'finish_cycle_hold'. A unit stage (op 201-212) "
    "compiles its lanes with the same rules (stage_static.UNIT_ENGINE_RULE). Material curves: "
    "sifac_stage_material_motion.ENGINE_MATERIAL_OPTIONS (activation_speed, cue_fade_expiry 'dispatch_frame') with "
    "source_lane_ends and removal_hold on (REMOVAL_HOLD_RULE, an eboot rule; REMOVAL_HOLD_SOURCE); a material program "
    "that the hold refuses (REMOVAL_HOLD_FALLBACK: a palette-replaced modifier on a loop-mode 1/2 cue, a holding and "
    "a restoring cue ending at one time, a loop-mode 2 window ending on a cycle boundary) compiles without it and the "
    "receipt records it (removalHoldFallback). Transform takes: stage_scene_takes.ENGINE_RULE with its attach order "
    "(ATTACH_ORDER_RULE; unrolled, or stored once and replayed: stage_stored_takes.ENGINE_STORED_RULE); constant "
    "takes: sifac_native_stage.SAME_JOINT_RULE (bindings='engine'). Activations no consumer plays: "
    "ENGINE_TAKE_FILTER_RULE. Lasers: LASER_ENDING_RULE. What the build does not carry yet is listed in "
    "ENGINE_RULES_GAPS (receipt gaps)")
ENGINE_RULES_DOUBTS = (
    "r20 could not re-verify SAME_JOINT_RULE (T/S mean, R from the last attached binding) nor the order of cues "
    "dispatched in one frame; stage_scene_takes gives a rotation to the last attached binding (ATTACH_ORDER_RULE: "
    "later start, then later source cue order) and refuses a translation / scale mean of different values",
    "ENDING_RULE: with a multi-frame clock step, events just before F69 in the same update also see the note (not "
    "modelled); the appeal counter is baked (success)",
    "dispatch lateness is modelled as 0 (dispatch_phase_ms 0): the ~2-frame phase drift is ledgered, not corrected",
    "CUE_FADE_EXPIRY_RULE: when W x 60 is an integer the real 16666/16667 us dt can move the expiry by one frame",
    "the laser lanes stay on the nominal clock (compile_schedule passes no clock, frame0 or ending)",
    "F69 is the value of chart variant 00 (ENDING_APPEAL_RULE); a song whose difficulties differ switches at another "
    "frame on the other charts",
)
# Approved engine items this build does not carry yet (receipt engineRules.gaps).
ENGINE_RULES_GAPS = (
    "cracker / kamihubuki particles (user decision 2026-12-11: 0540 crackers eboot-exact with the efx simulator; "
    "D01: the success ending shows the 0540 and 0550 kamihubuki): refused under the engine rules (prepare_stage "
    "include_cracker_particles, which no registry profile sets). webtools.core.sifac_efx_sim (render=True) is not "
    "wired; sifac_0540_particles imports webtools.core.sifac_stage_particle_motion, which this ModTools gitlink does "
    "not have, and prepare_cracker_stage takes two (3, 1) group-5 'fireFlowerF' cues (the st001 cue names)",
    "laser blink (r18 (ga) item 2: interval from the preset row value and op210 p[0xc], op299 first fire on): "
    "sifac_native_laser.compile_schedule has no blink at this gitlink (ModTools 6228400 LASER_BLINK_RULE, not "
    "gitlinked: its per-span visibleInterval needs a consumer in stage_timeline_laser); the beams are steady inside "
    "their lanes",
    "laser clock: compile_schedule compiles its lanes on the nominal clock with no ending (LASER_ENDING_RULE)",
    "kind-3 light values (KIND3_LIGHT_RULE: lightPlayValue, fadeValueKeys, lightsOffAt): no consumer; the spotlight "
    "shafts (volume lights) are refused under the engine rules and their path needs compile_shaft_windows, which "
    "this ModTools gitlink does not have (receipt kind3LightActivations counts the activations whose values are "
    "dropped)",
    "kind-3 ANMT clips (fade-driven clip time) and engine speed 0 takes play no take (ENGINE_TAKE_FILTER_RULE; "
    "receipt takeFilter)",
)


MATERIAL_END_KEY_RULE = (
    "material curve end key (2026-12-12): ModTools compile_native_material_curves stamps its segment bounds in "
    "float32, so a curve that runs to the song end has its last key at float32(duration), which lies above the "
    "duration when the duration rounds up in float32 (1210: 108.16902083 -> 108.16902161). The motion encoders "
    "(stage_scene_motion._encode_curves: the editor packet and the standalone material install) refuse a key time "
    "above the duration, so such a key is moved to the duration itself, which packs to the same float32 time: the "
    "stored clip is unchanged (receipt materialEndKeys counts the keys moved)")


def _clamp_end_keys(curves, duration):
    """``MATERIAL_END_KEY_RULE``: move every material key at float32(duration) > duration to the duration (in
    place); return how many moved."""
    edge = _F32.unpack(_F32.pack(duration))[0]
    if edge <= duration:
        return 0
    moved = 0
    for curve in curves:
        for key in curve["keys"]:
            if key[0] == edge:
                key[0] = duration
                moved += 1
    return moved


def _template(path, type_, name=None):
    objects = [obj for obj in UnityPy.load(path.read_bytes()).objects if obj.type.name == type_
               and (name is None or obj.read().m_ParsedForm.m_Name == name)]
    if len(objects) != 1:
        raise ValueError("The original Android stage template has an unexpected asset layout.")
    return objects[0]


def _transform_curves(stage, tracks, duration, take_options):
    """``build_motion_curves`` (looked up at call time), or the time-varying take compiler when it is enabled.
    Returns (curves, receipt), or (curves, receipt, stored takes document or None) with ``take_storage="stored"``."""
    if take_options is None:
        return sifac_native_stage.build_motion_curves(stage, tracks, duration), None
    from stage_scene_takes import compile_takes

    if take_options.get("unit_lanes") and take_options.get("performance_fx"):
        from stage_performance_fx import fixture_motion

        take_options = dict(take_options)
        del take_options["performance_fx"]
        return fixture_motion(stage, tracks, duration, take_options, compile_takes)
    return compile_takes(stage, tracks, duration, **take_options)


def _take_lengths(stage):
    """{take: seconds} for the source lane rules: the BMA ANHD end frame / fps (eboot 0x46646f), which the skeletal
    and ANMT readers of one take must agree on."""
    rows = [(take.name, take.end_frame / take.fps) for take in stage["motionTakes"]]
    rows += [(take["name"], take["endFrame"] / take["fps"]) for take in stage["materialTakes"]]
    lengths = {}
    for name, length in rows:
        require(lengths.setdefault(name, length) == length, f"The SIFAC take '{name}' has two different lengths.")
    return lengths


def _plain_score(data):
    """A score SCD's bytes, decompressed when the PAC stored it compressed ('cmp')."""
    if data.startswith(b"cmp\0"):
        return sifac_stage_source._decompress(data, sifac_stage_source.decoder_modules()[0])
    return data


def _appeal_frame(score):
    """(F69 or None, source record) of ``ENDING_APPEAL_RULE`` for the score path prepare_stage reads."""
    program = sifac_stage_program
    try:
        if score.suffix.casefold() == ".pac":
            return program.score_appeal_frame(score, difficulty="00"), {"score": score.name, "chart": "00"}
        match = _CHART_CH1.fullmatch(score.name)
        require(match is not None, f"{score.name} is not a chart channel 1 SCD (score_<song>_<NN>_<name>_ch1.scd).")
        channel5 = score.with_name(match.group(1) + "5" + match.group(2))
        require(channel5.is_file(), f"No channel 5 SCD {channel5.name} next to the chart {score.name}.")
        appeal = program.appeal_note_frame(_plain_score(score.read_bytes()), _plain_score(channel5.read_bytes()))
        return appeal, {"score": score.name, "channel5": channel5.name}
    except ValueError as error:
        return None, {"score": score.name, "appealError": str(error)}


def _engine_scene(entries, score, stage_timeline):
    """(compile_cues options, receipt) of ``ENGINE_RULES_RULE`` for one song. The kind-3 inputs are the motion archive
    entries' own ANMT blocks, ANHD fps and end frames; F69 and the switch frame are read from the song's own chart and
    scene BTL (``ENDING_APPEAL_RULE``)."""
    from webtools.core import sifac_native_stage
    from webtools.core import sifac_stage_engine_rules as engine_rules
    from stage_scene_takes import ATTACH_ORDER_RULE, ENGINE_RULE
    from stage_static import UNIT_ENGINE_RULE

    program, material = sifac_stage_program, sifac_stage_material_motion
    appeal, source = _appeal_frame(Path(score))
    switch = None if appeal is None else program.ending_switch_frame(stage_timeline, appeal)
    archives = [(program._take_name(row["name"]), row) for row in entries
                if row["name"].casefold().endswith(".bmarc")]
    names = [name for name, _ in archives]
    require(len(set(names)) == len(names), "The stage motion archive names one take twice.")
    scene = {**program.ENGINE_SCENE_OPTIONS, "kind3": "fade_driven",
             "anmt_takes": sorted(name for name, row in archives if "ANMT" in row["chunks"]),
             "take_fps": {name: row["fps"] for name, row in archives if row["fps"] is not None},
             "take_end_frames": {name: row["endFrame"] for name, row in archives if row["endFrame"] is not None},
             **({"ending": "success", "appeal_frame": appeal} if appeal is not None else {"ending": "fail"})}
    receipt = {"ruleSet": "e3", "rule": ENGINE_RULES_RULE,
               "sceneOptions": {key: scene[key] for key in (*program.ENGINE_SCENE_OPTIONS, "kind3", "ending")},
               "takeLaneOptions": {"loop0": "clip_end", "loop2": "finish_cycle_hold"},
               "appealFrame": appeal, "appealSource": source, "ending": scene["ending"], "switchFrame": switch,
               "takeAdvanceFrames": engine_rules.ENGINE_TAKE_ADVANCE_FRAMES,
               "materialOptions": {**material.ENGINE_MATERIAL_OPTIONS, "source_lane_ends": True, "removal_hold": True},
               "removalHold": True, "removalHoldSource": REMOVAL_HOLD_SOURCE,
               "bindings": "engine",
               "rules": {"ENDING_RULE": program.ENDING_RULE, "ENDING_APPEAL_RULE": ENDING_APPEAL_RULE,
                         "ENGINE_TAKE_ADVANCE_RULE": engine_rules.ENGINE_TAKE_ADVANCE_RULE,
                         "TAKE_FREEZE_RULE": program.TAKE_FREEZE_RULE, "KIND3_FADE_RULE": program.KIND3_FADE_RULE,
                         "FRAME0_RULE": program.FRAME0_RULE, "BTL_FIRE_RULE": program.BTL_FIRE_RULE,
                         "CUE_FADE_EXPIRY_RULE": material.CUE_FADE_EXPIRY_RULE,
                         "REMOVAL_HOLD_RULE": material.REMOVAL_HOLD_RULE,
                         "SAME_JOINT_RULE": sifac_native_stage.SAME_JOINT_RULE, "ENGINE_RULE": ENGINE_RULE,
                         "ATTACH_ORDER_RULE": ATTACH_ORDER_RULE, "KIND3_LIGHT_RULE": program.KIND3_LIGHT_RULE,
                         "ENGINE_TAKE_FILTER_RULE": ENGINE_TAKE_FILTER_RULE, "LASER_ENDING_RULE": LASER_ENDING_RULE,
                         "UNIT_ENGINE_RULE": UNIT_ENGINE_RULE},
               "doubts": list(ENGINE_RULES_DOUBTS), "gaps": list(ENGINE_RULES_GAPS)}
    return scene, receipt


def _filter_engine_takes(tracks):
    """(tracks, {reason: count}) of ``ENGINE_TAKE_FILTER_RULE`` (a) and (b): the activations whose take no consumer
    plays keep their lane and lose values.animationTake (values.takeNotPlayed: {"take", "reason"})."""
    counts, result = defaultdict(int), []
    for lane in tracks:
        events = []
        for event in lane["events"]:
            values = event["values"]
            take = values.get("animationTake")
            reason = None
            if take is not None and values.get("kind3Clip") == "fade":
                reason = "kind3_anmt_fade_clip"
            elif take is not None and values.get("speed") == 0:
                reason = "engine_speed_0"
            if reason is not None:
                counts[reason] += 1
                values = {key: value for key, value in values.items() if key != "animationTake"}
                event = {**event, "values": {**values, "takeNotPlayed": {"take": take, "reason": reason}}}
            events.append(event)
        result.append({**lane, "events": events})
    return result, dict(sorted(counts.items()))


def _engine_material_tracks(tracks, material_takes):
    """(tracks, count) of ``ENGINE_TAKE_FILTER_RULE`` (c): the lanes for compile_program without the kind-3/4
    activations at the engine rate whose take is a material take."""
    dropped, result = 0, []
    for lane in tracks:
        events = []
        for event in lane["events"]:
            values = event["values"]
            if ((event.get("stageSourceCue") or {}).get("kind") != 1 and values.get("animationTake") in material_takes
                    and ("kind3Clip" in values or "speed" in values)):
                dropped += 1
                continue
            events.append(event)
        result.append({**lane, "events": events})
    return result, dropped


def _laser_lanes(stage_timeline, gimmicks, lead, tempos, duration, scene):
    """``LASER_ENDING_RULE``: what the laser lanes (compiled with no ending on the nominal clock) keep, and the lanes
    the ending of the stage lanes would change (lane, spans, clip phase, preset, source cue)."""
    from webtools.core import sifac_stage_cues

    source = sifac_stage_cues.parse_gimmick_data(gimmicks)

    def lanes(**ending):
        compiled = sifac_stage_program.compile_cues(stage_timeline, source, audio_lead=lead, tempos=tempos,
                                                   source_id="laser", duration=duration, **ending)
        return {lane["label"]: [(event["start"], event["duration"], event["values"]["clipIn"],
                                 event["values"]["laserIndex"], event["stageSourceCue"]) for event in lane["events"]
                                if "laserIndex" in event["values"] and event["duration"] > 0]
                for lane in compiled}

    ending = {"ending": scene["ending"], **({"appeal_frame": scene["appeal_frame"]} if "appeal_frame" in scene else {})}
    nominal, ended = lanes(), lanes(**ending)
    changed = sorted(label for label in set(nominal) | set(ended) if nominal.get(label, []) != ended.get(label, []))
    return {"rule": LASER_ENDING_RULE, "clock": "nominal", "ending": None, "unchangedByEnding": not changed,
            "lanes": sum(1 for spans in nominal.values() if spans), "changedLanes": changed}


def write_standalone_stage(output, stock, stage, materials, source_receipt, options, *, shafts=None, blend=None,
                           order=None, skin=None, uv=None, static_stage=None):
    from stage_timeline_materials import GEOMETRY_COUNTS, MATERIAL_TARGETS_SCHEMA, split_material_renderers

    hierarchy, targets = split_material_renderers(stage["hierarchy"], {row["material"] for row in materials})
    data, receipt = replace_sifac_stage(stock, {**stage, "hierarchy": hierarchy}, shafts=shafts, **options)
    if skin is not None:
        data, skin_receipt = skin(data, receipt)
        require(skin_receipt["skinnedDraws"] == source_receipt["skinnedDraws"],
                "The editor and standalone skinned draws diverged.")
    if blend is not None:
        data, blend_receipt = blend(data)
        plan = ("schema", "rule", "cull", "materials")
        require({key: blend_receipt.get(key) for key in plan}
                == {key: source_receipt["sourceRenderStates"].get(key) for key in plan},
                "The editor and standalone source render states diverged.")
    if order is not None:
        data, order_receipt = order(data)
        plan = ("rule", "materials", "otherLists", "absent", "depthState")
        require({key: order_receipt.get(key) for key in plan}
                == {key: source_receipt["sourceDrawOrder"].get(key) for key in plan},
                "The editor and standalone source draw orders diverged.")
    if uv is not None:
        data, uv_receipt = uv(data)
        plan = ("schema", "rule", "wrapRule", "consumerRule", "animatedRule", "slot", "materials", "changedMaterials",
                "changedTextures")
        require({key: uv_receipt.get(key) for key in plan}
                == {key: source_receipt["sourceUvTransforms"].get(key) for key in plan},
                "The editor and standalone source texcoord transforms diverged.")
    geometry = {key: receipt[key] for key in GEOMETRY_COUNTS}
    require(geometry == {key: source_receipt[key] for key in GEOMETRY_COUNTS},
            "Splitting the standalone material renderers changed the source geometry inventory.")
    descriptor = {"schema": MATERIAL_TARGETS_SCHEMA, "stageSha256": sha256(data).hexdigest(),
                  "geometry": geometry, "targets": targets}
    if shafts is not None:
        from stage_timeline_shafts import shaft_targets

        descriptor["shaftWindows"] = shaft_targets(shafts)
    if static_stage is not None:
        descriptor["staticStage"] = static_stage  # stage_static: install accepts the empty motion
    output.mkdir(mode=0o700)
    (output / "stage.unity3d").write_bytes(data)
    (output / "material-targets.json").write_text(json.dumps(descriptor, separators=(",", ":")), encoding="utf-8")
    return receipt.get("crackerClock")


def _registered_shafts(stage, tracks, duration):
    from webtools.core.sifac_stage_special_controls import compile_shaft_windows, compile_spotlight_cues

    names, paths = defaultdict(list), []
    for node in stage["hierarchy"]["nodes"]:
        name, parent = node["name"], node["parent"]
        path = name if parent is None else paths[parent] + "/" + name
        paths.append(path)
        names[name].append(path)
    cues = compile_spotlight_cues(tracks, names, stage["sourceMaterialEmission"], stage["sourceSpotlightRotations"])
    targets = {binding["anchor"] for cue in cues if cue["registeredShaft"] is not None for binding in cue["bindings"]}
    require(all(len(names[anchor]) == 1 for anchor in targets), "The source stage has ambiguous spotlight joint names.")
    windows = compile_shaft_windows(cues, {anchor: names[anchor][0] for anchor in targets}, duration)
    require(windows and all(window["shaft"]["core"] is None for window in windows),
            "The registered 0540 stage must use the rear billboard without a separate spotlight core.")
    return add_shaft_meshes(stage, windows)


def prepare_stage(source_dir, stock_stage, stage_shader, stock_cube, laser_shader, *, standalone_output=None,
                  include_spotlight_shafts=False, standalone_spotlight_shafts=False, include_cracker_particles=False,
                  stage_pac=None, stage_timeline_path=None, score_path=None, duration=DURATION,
                  controller_palette=(9, 9), skip_empty_laser_rig=False, source_render_states=False,
                  source_draw_order=False, byte_quantized_ramps=False, time_varying_takes=False,
                  restore_rest_on_removal=False, l0_lane_ends=False, loop2="lane", material_lane_ends=False,
                  skinned_draws=False, skin_template=None, node_near_fade=None, cull_rule="generic",
                  bc7_reserved="pillow", uv_transform="ignore", env_programs=None, take_storage="unrolled",
                  engine_rules=None):
    """Compose the editor stage and its motion document.

    Always: the song's stage timeline passes ``sifac_stage_timeline.check_stage_brightness`` (ANALYSIS2 A7): the
    port draws the stage at brightness 1, so any played op 60 whose value is not 100 refuses the song. The receipt
    counts the checked events (``stageBrightnessEvents``).

    ``skip_empty_laser_rig`` (default off = the previous behaviour): when the song resolves no source laser
    emitter on this stage, attach no laser rig at all, meaning no beam material, beam texture, transparent beam
    shader or ``laserMotion``. Off, an empty schedule still adds the unused beam material, texture and shader.

    ``source_render_states`` (default off = the previous behaviour): realize each source material's decoded MAD
    render state (``stage_material_blend``, A6 v2): program-less materials draw with the SIFAC builtin unlit
    program and their blend preset, depth flags and alpha test; alpha-tested programmed materials clip with the
    exact source rule on a StageEmission copy. The receipt lists every material, including the unchanged ones
    and their reasons. An alpha-tested program-less material also records ``alphaTestCoverage``; when its exact
    source clip can keep no fragment, the receipt notes that it is discarded as in source (it still draws with
    that clip).

    ``source_draw_order`` (default off = the previous behaviour): give every list-1 source material the render
    queue ``2000 + (MAD w7 byte 0 - 128)`` when w2 & 0x20, else 2000 (``stage_material_order``, A7 v2). No depth
    offset and no geometry change.

    ``byte_quantized_ramps`` (default off = the previous behaviour, which rejects such a ramp): a packed colour
    channel (code 6/9) that interpolates between two distinct stored bytes becomes one held key per changed
    60 fps lane frame, ``(trunc(lerp(source)) & 255) / 255`` (``compile_native_material_curves``). The receipt
    lists the quantized channels and their key counts.

    ``time_varying_takes`` (default off = the previous behaviour, which rejects a take whose transform keys vary
    over time): compile the source TRS keys of every such take on its cue lanes (``stage_scene_takes``, the
    generalized relay ``compile_motion``). Takes with constant transforms keep ``build_motion_curves``. The receipt
    lists the takes, activations, channel overrides and key counts. ``restore_rest_on_removal`` (only together
    with it) restores the rest pose when a loop-mode 0/3 take with an ANMT block is removed, instead of holding
    the last sampled pose. A motion the decoder reads no take from and that no cue clip of the stage can name is
    listed in the receipt's ``unreadMotions`` instead of refusing the stage (``stage_scene_takes.UNREAD_MOTION_RULE``;
    st001 04kaidan_01 / _05); a nameable one still refuses it.

    ``l0_lane_ends`` (default off = the previous behaviour; only together with ``time_varying_takes``): the
    transform lanes of loop-mode 0 takes follow ``compile_cues(loop0="clip_end")`` (DECISIONS 2.3: play to the
    take end, hold the last pose until max(window expiry, onset + take length), then restore rest;
    ``stage_scene_takes.L0_LANE_RULE``). Material curves, effects and shafts keep the window lanes.

    ``loop2`` (default ``"lane"`` = the previous behaviour, where loop-mode 2 cues play no take; only together with
    ``time_varying_takes``): ``"finish_cycle_hold"`` gives the transform lanes the loop-mode 2 takes of
    ``compile_cues(loop2="finish_cycle_hold")`` (DECISIONS 2.2, A8: loop in the window, finish the cycle, hold the
    end pose; the phase carries across activations).

    ``material_lane_ends`` (default off = the previous behaviour; only together with ``l0_lane_ends`` and
    ``byte_quantized_ramps``): the material program follows the same source lanes, compiled with
    ``compile_native_material_curves(source_lane_ends=True)`` (A3-lanes, ``SOURCE_LANE_RULE``: every channel plays
    to the take end and holds to the lane end; Mod.a takes the B1 cue fade from window expiry). The receipt gains
    ``sourceLaneEnds`` with every fade.

    ``skinned_draws`` (default off = the previous behaviour, where a source draw bound to several joints is
    rejected; requires ``skin_template``, an Android bundle with a stock SkinnedMeshRenderer): read the source draws
    bound to several joints, each vertex with one to four weighted joints (``load_native(skinned_draws=True)``), and
    install each as a SkinnedMeshRenderer on its identity carrier node after the rigid hierarchy
    (``stage_scene_skin``, A1): BML joints as bones, the authored MTXP inverse binds and the source weights.
    The rigid geometry counts are unchanged; the receipt gains ``skinnedDraws``.

    ``node_near_fade`` (default None = the previous behaviour; only together with ``source_render_states``):
    ``{"camera": <BSCM path>, "cameraStartFrame": <camera frame of song frame 0>}``. Every source node whose MAD row
    sets the near-camera fade (w2 & 4, node flag 0x800) gets the eboot rule simulated on that camera at 60 Hz
    (``webtools.core.sifac_stage_node_fade``, R18 D1c c14), centred on the draw's bounding sphere in stage space
    (ANALYSIS2 2026-12-11 A1: entry+0x80 = sphere centre x world matrix, with the stage PAC's BMA members as the
    motions; a node whose centre is unresolved refuses the stage; a camera inside a near distance before song frame 0
    is decided by ``stage_node_fade.PREROLL_RULE``, receipt ``nodeNearFades.preroll``) and baked into one linear
    ``_NodeAlpha`` material curve on its renderer (``stage_node_fade``; motion ``nodeAlphaCurves``, installed by
    ``install(node_alpha=True)``).
    The builtin unlit program multiplies ``_NodeAlpha`` into the alpha; the cue-fade curves are unchanged. The
    transform, material and node alpha keys together must stay below ``MAX_KEYS`` (no decimation). The receipt
    gains ``nodeNearFades``.

    ``cull_rule`` (default ``"generic"`` = the previous behaviour, Back culling for every material; only together with
    ``source_render_states``): ``"mesh_5e"`` reads the source per-draw cull from the stage BML
    (``webtools.core.sifac_stage_cull``, R18 D1c uv C16: BML MESH payload byte +0x5e == 0 -> Back, otherwise none)
    and realizes it per material (``stage_material_blend``, A12a): builtin unlit materials save ``_Cull`` 0 and
    StageEmission materials move to the two-sided StageEmission copy. ``sourceRenderStates`` then records the rule
    and every material's ``cull`` and ``cullSource``.

    ``bc7_reserved`` (default ``"pillow"`` = the previous behaviour): the decode rule of BC7 cube blocks in the
    reserved mode (block byte 0 == 0), ``load_native(bc7_reserved=...)`` / ``webtools.core.sifac_stage_cube``
    (A12b, R18 compose finding F1). ``"zero"`` stores RGBA (0, 0, 0, 0) for their texels (the hardware rule) instead
    of Pillow's (0, 0, 0, 255); every other texel and mip is unchanged. The receipt gains ``cubeDecode`` with every
    face mip that holds such a block.

    ``uv_transform`` (default ``"ignore"`` = the previous behaviour: every material keeps the template ``_MainTex``
    m_Scale / m_Offset and texture wrap): ``"mate"`` realizes the source MATE texcoord transform and wrap
    (``webtools.core.sifac_stage_uv``, R18 D1c c19 / gap C19, sh_custom.pac ll3model-000: tc.x = scl.x*(u + ofs.x),
    tc.y = scl.y*(v + ofs.y - 1) + 1) after the other bindings (``stage_material_uv``, A10b): ``_MainTex`` m_Scale =
    (scl.x, scl.y), m_Offset = (ofs.x*scl.x, -ofs.y*scl.y), and the decoded wrap on the material's Texture2D; a
    transformed material's shader must consume ``_MainTex_ST``. The receipt gains ``sourceUvTransforms``.

    ``take_storage`` (default ``"unrolled"`` = the previous behaviour; only together with ``time_varying_takes``):
    ``"stored"`` stores every time-varying take once and plays it through a lane table (``stage_stored_takes``,
    ``compile_takes(take_storage="stored")``): the motion document (and the standalone ``motion.json``) gains
    ``storedTakes``; the main curves keep only the constant and ``HOLD_RULE`` takes. Standalone packs install it as
    Timeline child tracks (``stage_timeline_takes``); the editor packet needs MVSTG06. Without a stored take the
    output is unchanged. The receipt's ``timeVaryingTakes`` gains the stored groups and ``storedBudget``. With
    ``engine_rules`` the lane rows replay each take at the engine take speed (``stage_stored_takes.ENGINE_STORED_RULE``:
    one row per window, a held instant per freeze / kind-3 fade frame).

    ``env_programs`` (default None = the previous behaviour: a material's MAD environment cube is bound whenever its
    MAD row names one): the path of the PS4 shader archive (shader/ps4/sh_custom.pac). A material keeps its
    environment cube only when the pixel program it binds declares the sampler tEnvMap in every variant; a program
    that declares it in no variant never samples the cube, so the binding is dropped (``stage_environment_programs``,
    R18c: st011 syanderia_mt binds ll3model-10000000, which has no tEnvMap). The receipt gains
    ``sourceEnvironmentPrograms``.

    ``engine_rules`` (default None = the previous behaviour): ``"e3"`` builds the stage with the approved r18 / r20
    engine rule set, one rule for every song (``ENGINE_RULES_RULE``): every lane of the build comes from one
    ``compile_cues`` timeline (a unit stage: ``compile_unit_cues``, ``stage_static.UNIT_ENGINE_RULE``) with the ending
    of the song's own chart (``ENDING_APPEAL_RULE``: success from the switch frame, or 'fail' when F69 cannot be read),
    the engine take rate, take advance, freeze, BTL clock, frame-0 window and kind-3 fade; the material curves take
    ``ENGINE_MATERIAL_OPTIONS`` with removal_hold on; the transform takes compile with ``compile_takes(engine=True)``.
    It needs ``time_varying_takes``, ``restore_rest_on_removal``, ``l0_lane_ends``, ``loop2="finish_cycle_hold"`` and
    ``material_lane_ends`` (takes unrolled, or stored once and replayed at the take speed with
    ``take_storage="stored"``: ``stage_stored_takes.ENGINE_STORED_RULE``). It refuses the cracker particles (their cue
    model is the (3, 1) one) and the spotlight shafts. Activations whose take no consumer plays keep their cue row
    without the take (``ENGINE_TAKE_FILTER_RULE``); the laser lanes keep the nominal clock (``LASER_ENDING_RULE``).
    The receipt gains ``engineRules`` (options, F69 and its source, ending, switch frame, removal hold and its source,
    rule texts, laser lanes, the take filter counts, the count of kind-3 activations whose light values nothing uses,
    doubts and the gaps of ``ENGINE_RULES_GAPS``).

    Always: ``compile_cues`` resolves gimmick clips with ModTools' default engine clip lookup
    (``CLIP_LOOKUP_DEFAULT_RULE``) on the stage's motion archive entries (``read_motion_entries``). A timeline
    without a lane refuses the song with ``sifac_stage_program.NoStageCues`` (a ValueError carrying the reason), except
    the static reasons below; an engine song is never static.

    Always (source rules, ANALYSIS2 2026-12-11 A3/A5, r21 E8-E10): when the stage has a point light that a
    light-prepass draw receives, the MAD render states are read and an emission material on a forward or unlit draw
    path receives no point light (``stage_shader_emission.POINT_LIGHT_RULE``; the receipt gains
    ``sourcePointLights``). A song whose timeline gives the stage no stage command installs it without cue movement
    (``stage_static``, D02: no take plays and no laser starts, so no take source is read and the laser schedule is
    empty; the receipt gains ``staticStage``). A song whose timeline drives the stage with op 201-212 unit commands
    (ModTools ``NoStageCues`` 'unit_stage_commands', an Aqours / Saint Snow song on st101-st112) compiles them with
    ModTools ``compile_unit_cues`` (``stage_static.UNIT_STAGE_RULE``; the stage group comes from the PAC name stNNN and
    the op 212 auto blink period from the chart channel 1 tempo map of the score) and feeds its stage lanes to the same
    take, material and monitor path; the op299 lane rules (``l0_lane_ends``, ``loop2``) have no unit form and the
    lasers are not built (``UNIT_LANE_RULE``, ``UNIT_LASER_RULE``: no laser starts); the receipt gains
    ``unitStageProgram`` (rule, counts per kind, typed outcomes, ledger lane summary, lane rule and laser counts,
    palette counts, gaps); a kind-1 activation's material palette is selected by its commanded colour code
    (``stage_static.UNIT_PALETTE_RULE``: only code 1 reads ``controller_palette``); a material take whose unrolled curves exceed the material program's limits is left out
    (``UNIT_MATERIAL_BUDGET_RULE``, receipt ``materialBudget``). An engine song keeps refusing op 201-212. A joint
    property a take binds twice with identical keys is read once (``stage_scene_takes.DUPLICATE_BINDING_RULE``,
    st101 ``101_kaidan_01``; receipt ``duplicateBindings``). The material program's scene mode is the stage group of
    the PAC's stage id (``stage_static.SCENE_MODE_RULE``: 0 for st001-st019 as before, 1 for st101-st112; receipt
    ``sceneMode`` when not 0). A 'monitor_' emission
    material whose logo-mode emission differs from its MAD emission follows the song's monitor mode through
    ``_EmissiveColor`` curves (``stage_monitor_emission``; the receipt gains ``sourceMonitorEmission``). A drawn
    material whose program samples tEnvMap without a MAD file refuses the stage when it is on the stage emission shader
    and is listed otherwise (``stage_environment_programs.FILELESS_RULE``; the receipt gains
    ``sourceEnvironmentWithoutFile``: st006 water03_mt and st109 kawazoko_mt, both water-00). When the
    stage fogs (LGT fogData intensity > 0, ANALYSIS2 5.1; all 30 stages do), the MAD render states are read, every
    emission material takes the source fog (an ll3model draw fogs whatever its MAD fog flag) and the other drawn
    materials are listed (``stage_shader_emission.FOG_RULE``, ``source_fog_plan``; the receipt gains ``sourceFog``).
    """
    require(not standalone_spotlight_shafts or standalone_output is not None,
            "Standalone shafts need a separate standalone stage output.")
    require(math.isfinite(duration) and 0 < duration <= 3600, "Choose the source soundtrack's measured duration.")
    require(time_varying_takes or not restore_rest_on_removal,
            "Restoring the rest pose on removal applies only to time-varying takes.")
    require(time_varying_takes or not l0_lane_ends, "Loop-mode 0 lane ends apply only to time-varying takes.")
    require(loop2 in sifac_stage_program.LOOP2_RULES, "Choose a supported SIFAC loop-mode 2 lane rule.")
    require(time_varying_takes or loop2 == "lane", "Loop-mode 2 take lanes apply only to time-varying takes.")
    require(not material_lane_ends or (l0_lane_ends and byte_quantized_ramps),
            "Material lane ends need the loop-mode 0 lane ends and byte-quantized ramps.")
    require(skinned_draws == (skin_template is not None), "Skinned draws need exactly one Android skin template.")
    require(node_near_fade is None or source_render_states and isinstance(node_near_fade, dict)
            and set(node_near_fade) == {"camera", "cameraStartFrame"},
            "The near-camera node fade needs the source render states and an MV camera with its start frame.")
    require(cull_rule in ("generic", "mesh_5e") and (cull_rule == "generic" or source_render_states),
            "The source cull rule needs the source render states.")
    require(bc7_reserved in ("pillow", "zero"), "Choose a supported BC7 reserved-mode decode rule.")
    require(uv_transform in ("ignore", "mate"), "Choose a supported source texcoord transform rule.")
    require(env_programs is None or Path(env_programs).is_file(), "Choose the PS4 shader archive sh_custom.pac.")
    require(take_storage in ("unrolled", "stored") and (take_storage == "unrolled" or time_varying_takes),
            "Stored take storage applies only to time-varying takes.")
    require(engine_rules in (None, *ENGINE_RULE_SETS), f"Choose an engine rule set of {ENGINE_RULE_SETS}.")
    if engine_rules is not None:
        require(time_varying_takes and restore_rest_on_removal and l0_lane_ends and loop2 == "finish_cycle_hold"
                and material_lane_ends,
                "The engine rules need the time-varying takes with the rest restore, the loop-mode 0 lane ends, "
                "loop2='finish_cycle_hold' and the material lane ends (ENGINE_RULES_RULE).")
        require(not include_cracker_particles,
                "The cracker particles follow the (3, 1) group-5 cues and the old particle model; the success ending "
                "removes the fail burst and the efx simulator is not wired (ENGINE_RULES_GAPS).")
        require(not (include_spotlight_shafts or standalone_spotlight_shafts),
                "The spotlight shafts (the kind-3 volume lights) need compile_shaft_windows, which this ModTools "
                "gitlink does not have, and would use none of the kind-3 light values (KIND3_LIGHT_RULE); the engine "
                "rules refuse them (ENGINE_RULES_GAPS).")
    pac = stage_pac or source_dir / "stage/st001.pac"
    stage = sifac_stage_source.load_native(pac, **({"skinned_draws": True} if skinned_draws else {}),
                                           **({"bc7_reserved": bc7_reserved} if bc7_reserved != "pillow" else {}))
    environment = None
    if env_programs is not None:
        from stage_environment_programs import plan_environment_programs

        sources, environment = plan_environment_programs(stage["sourceMaterialEmission"],
                                                         Path(env_programs).read_bytes())
        stage = {**stage, "sourceMaterialEmission": sources}
    cube_decode = None
    if bc7_reserved != "pillow":
        from webtools.core.sifac_stage_cube import BC7_RESERVED_RULE

        cube_decode = {"bc7Reserved": bc7_reserved, "rule": BC7_RESERVED_RULE,
                       "cubes": {name: {"size": cube.size, "mips": cube.mip_count,
                                        "reservedBlocks": cube.reserved_blocks()}
                                 for name, cube in sorted(stage["cubeTextures"].items())}}
    skin = None
    if skinned_draws:
        from stage_scene_skin import add_skinned_draws

        require(stage.get("skinnedDraws"), "The source stage has no skinned multi-joint draw.")
        skin_source, skin_bytes = stage, skin_template.read_bytes()

        def skin(data, geometry_receipt):
            return add_skinned_draws(data, skin_source, skin_bytes,
                                     neutral_lightmap=geometry_receipt.get("neutralLightmap"))
    from stage_environment_programs import environment_without_file
    from stage_shader_emission import source_emission_rgba

    drawn = [row["name"] for row in stage["hierarchy"]["materials"]]
    fileless_environment = environment_without_file(
        stage["sourceMaterialEmission"], drawn,
        [name for name in drawn if source_emission_rgba(name, stage["sourceMaterialEmission"].get(name))])
    stage_timeline = (stage_timeline_path or source_dir / "scene_stage_0540_00.btlb").read_bytes()
    # The port draws the stage at brightness B = 1 (gProgramParam (1, 1, 0, 0), the B = 1 light colours): every op 60
    # the timeline plays must hold value 100 (ANALYSIS2 2.1 / A7); any other value refuses the song.
    brightness_events = check_stage_brightness(stage_timeline)
    score = Path(score_path or source_dir / "score.pac")
    lead, tempos = sifac_stage_program.score_clock(score)
    codecs = sifac_stage_source.decoder_modules()
    native = codecs[0]
    packed, _ = sifac_stage_source._read_pac(pac, stage["sha256"])
    if source_render_states:
        from stage_surface_response import read_surface
        stage["sourceSurface"] = read_surface(stage, packed, codecs)
    controls = sifac_stage_source._arc(sifac_stage_source._arc(packed, native)["data.pac"], native)
    palette = sifac_stage_emission.parse_image_color_palette((source_dir / "common/character_params.bin").read_bytes())
    # CLIP_LOOKUP_DEFAULT_RULE: the engine resolves a clip against the motion archive entries in archive order.
    entries = sifac_stage_source.read_motion_entries(pac, expected_sha256=stage["sha256"])
    scene, engine_receipt = {}, None
    if engine_rules is not None:
        scene, engine_receipt = _engine_scene(entries, score, stage_timeline)
    from stage_scene_takes import DUPLICATE_BINDING_RULE, collapse_identical_bindings

    # DUPLICATE_BINDING_RULE: a joint property a take binds twice with identical keys is read once (st101 101_kaidan_01)
    motion_takes, duplicate_bindings = collapse_identical_bindings(stage["motionTakes"])
    if duplicate_bindings:
        stage = {**stage, "motionTakes": motion_takes}
    cue_options = {"audio_lead": lead, "tempos": tempos, "source_id": "sifac-stage", "duration": duration,
                   "take_names": {take.name for take in stage["motionTakes"]} |
                   {take["name"] for take in stage["materialTakes"]}, "motion_entries": entries, **scene}
    # UNIT_STAGE_RULE: op 201-212 unit commands compile with the unit stage program (with the engine rules:
    # stage_static.UNIT_ENGINE_RULE, the same rule set mapped to compile_unit_cues).
    unit = {"gimmicks": controls["gimmick_data.gmk"], "lasers": controls.get("laser_data.lsb"),
            "stage_id": Path(pac).stem, "score": score}
    tracks, cue_ledger = stage_cue_tracks(stage_timeline, stage["sourceCues"], unit=unit, **cue_options)
    unit_stage = cue_ledger if cue_ledger is not None and cue_ledger["reason"] == UNIT_STAGE_REASON else None
    static_stage = cue_ledger if unit_stage is None else None
    if engine_receipt is not None:
        engine_receipt["kind3LightActivations"] = sum(1 for lane in tracks for event in lane["events"]
                                                      if "lightPlayValue" in event["values"])
        if static_stage is not None:  # nothing to drive: the static stage plays no lane (STATIC_STAGE_RULE)
            engine_receipt["staticStage"] = static_stage["reason"]
    take_tracks = tracks  # a unit stage keeps its own lanes (stage_static.UNIT_LANE_RULE)
    if (l0_lane_ends or loop2 != "lane") and static_stage is None and unit_stage is None:
        lane_rules = {**({"loop0": "clip_end"} if l0_lane_ends else {}), **({"loop2": loop2} if loop2 != "lane" else {})}
        take_tracks = sifac_stage_program.compile_cues(stage_timeline, stage["sourceCues"], **cue_options,
                                                       take_lengths=_take_lengths(stage), **lane_rules)
    material_tracks = take_tracks if material_lane_ends else tracks
    if engine_receipt is not None:  # ENGINE_TAKE_FILTER_RULE
        unfiltered = take_tracks
        take_tracks, filtered = _filter_engine_takes(take_tracks)
        tracks = take_tracks if tracks is unfiltered else _filter_engine_takes(tracks)[0]
        material_tracks, kind34 = _engine_material_tracks(take_tracks if material_lane_ends else tracks,
                                                          {take["name"] for take in stage["materialTakes"]})
        engine_receipt["takeFilter"] = {"rule": ENGINE_TAKE_FILTER_RULE, "takesNotPlayed": filtered,
                                        "kind34MaterialActivations": kind34}
    stage_group, scene_receipt = scene_mode(pac)  # stage_static.SCENE_MODE_RULE: the stage group (0 for st001-st019)
    # A unit stage's kind-1 activations select their palette by the commanded colour code (UNIT_PALETTE_RULE: the
    # lanes of stage_cue_tracks carry it as materialPalette.selectorMode), so only code 1 reads controller_palette.
    surface =sifac_stage_emission.compile_program(stage["sourceMaterialEmission"], stage["materialTakes"],
                                                  material_tracks,
                                                  palette=palette, controller_palette=list(controller_palette),
                                                  scene_mode=stage_group)
    ordinary_stage = {**stage, "sourceSpotlightRotations": {}}
    native_fx = (engine_receipt is not None and static_stage is None and skip_empty_laser_rig
                 and Path(pac).stem in ("st011", "st101") and any(lane["events"] for lane in tracks))
    take_options = None
    unread = {}
    if time_varying_takes and static_stage is None:  # a static stage plays no take, so no take source is read
        from stage_scene_takes import read_take_sources

        # UNREAD_MOTION_RULE: a motion no cue clip of the stage can name is listed instead of refusing the stage.
        take_sources = read_take_sources(pac, expected_sha256=stage["sha256"],
                                         cue_clips=[cue.get("clip") for cue in stage["sourceCues"]], unread=unread)
        take_options = {"sources": take_sources,
                        "restore_rest_on_removal": restore_rest_on_removal,
                        **({"l0_lane_ends": True} if l0_lane_ends and unit_stage is None else {}),
                        **({"take_storage": take_storage} if take_storage != "unrolled" else {}),
                        **({"engine": True} if engine_receipt is not None else {}),
                        **({"unit_lanes": True, **({"performance_fx": True} if native_fx else {})} if engine_receipt is not None and unit_stage is not None else {})}
    transforms, takes_receipt, *stored = _transform_curves(stage if include_spotlight_shafts else ordinary_stage,
                                                           take_tracks, duration, take_options)
    stored = stored[0] if stored else None
    if unread:
        from stage_scene_takes import UNREAD_MOTION_RULE

        takes_receipt["unreadMotions"] = {"rule": UNREAD_MOTION_RULE, "motions": dict(sorted(unread.items()))}
    material_options = {"duration": duration, **({"byte_quantized_ramps": True} if byte_quantized_ramps else {}),
                        **({"source_lane_ends": True} if material_lane_ends else {}),
                        **({**sifac_stage_material_motion.ENGINE_MATERIAL_OPTIONS,
                            "removal_hold": True} if engine_receipt is not None else {})}

    def material_curves(options):
        if unit_stage is None:
            return surface, sifac_stage_material_motion.compile_native_material_curves(surface, **options), None
        # stage_static.UNIT_MATERIAL_BUDGET_RULE
        compile_curves = sifac_stage_material_motion.compile_native_material_curves
        if native_fx:
            from stage_material_fit import compile_lanes, compress
            from stage_static import _over_limit

            try:
                whole = compile_curves(surface, **options)
                if sum(len(c["keys"]) for c in whole) <= 70000:
                    return surface, whole, None
            except ValueError as error:
                if not _over_limit(error):
                    raise
                try:
                    whole = compile_lanes(surface, compile_curves, options)
                except ValueError as lane_error:
                    if not _over_limit(lane_error):
                        raise
                    whole = None
            if whole and (fitted := compress(whole)):
                return surface, *fitted
        return unit_material_curves(surface, compile_curves, **options)
    try:
        surface, materials, material_budget = material_curves(material_options)
    except ValueError as error:
        if engine_receipt is None or not str(error).startswith(REMOVAL_HOLD_FALLBACK):
            raise
        # ENGINE_RULES_RULE: the hold refuses this program, which compiles without it (receipt removalHoldFallback)
        material_options = {**material_options, "removal_hold": False}
        engine_receipt.update(removalHold=False, removalHoldFallback=str(error))
        engine_receipt["materialOptions"]["removal_hold"] = False
        surface, materials, material_budget = material_curves(material_options)
    if material_budget is not None:
        unit_stage["materialBudget"] = material_budget
    monitor_curves, monitor_emission = monitor_logo_curves(
        stage_timeline, stage["sourceMaterialEmission"], {row["name"] for row in stage["hierarchy"]["materials"]},
        materials, audio_lead=lead, duration=duration)
    if monitor_curves:
        materials = sorted(materials + monitor_curves, key=lambda curve: (curve["material"], curve["property"]))
    end_keys = _clamp_end_keys(materials, duration)  # MATERIAL_END_KEY_RULE
    uv = None
    if uv_transform != "ignore":
        from functools import partial
        from stage_material_uv import bind_source_uv_transforms, plan_source_uv_transforms
        from webtools.core import sifac_stage_uv

        uv_members = sifac_stage_source.read_model_members(pac, expected_sha256=stage["sha256"])
        uv = partial(bind_source_uv_transforms,
                     plan=plan_source_uv_transforms(sifac_stage_uv.read_mate_uv(uv_members["bml"]), stage, materials))
    lane_ends = None
    if material_lane_ends:
        lane_ends = {"rule": sifac_stage_material_motion.SOURCE_LANE_RULE,
                     "fades": sifac_stage_material_motion.source_lane_fades(surface, duration=duration)}
    byte_ramps = None
    if byte_quantized_ramps:
        channels = sifac_stage_material_motion.byte_ramp_channels(surface)
        counts = {(curve["material"], curve["property"]): len(curve["keys"]) for curve in materials}
        byte_ramps = {"rule": sifac_stage_material_motion.BYTE_RAMP_RULE,
                      "channels": [{**row, "keys": counts.get((row["material"], row["property"]), 0)}
                                   for row in channels]}
    lasers = stage_laser_schedule(static_stage or unit_stage, sifac_native_laser.compile_schedule, stage_timeline,
                                  controls["gimmick_data.gmk"], controls["laser_data.lsb"], stage["hierarchy"],
                                  audio_lead=lead, tempos=tempos, duration=duration)
    if engine_receipt is not None:
        engine_receipt["laserLanes"] = (
            _laser_lanes(stage_timeline, controls["gimmick_data.gmk"], lead, tempos, duration, scene)
            if static_stage is None and unit_stage is None
            else {"rule": LASER_ENDING_RULE, "built": False, "stage": (static_stage or unit_stage)["reason"]})
    fx_receipt = None
    if native_fx:
        from stage_performance_fx import build, auxiliary_lanes, monitor_tints

        stage, extra_curves, fx_receipt = build(
            stage, tracks, controls, (source_dir / "common/character_params.bin").read_bytes(), palette,
            controller_palette, duration, Path(pac).stem, len(stage["hierarchy"]["materials"]))
        if unit_stage:
            tints, orders = monitor_tints(stage, tracks, materials, duration)
            if tints:
                materials = sorted(materials + tints, key=lambda curve: (curve["material"], curve["property"]))
                fx_receipt["orders"].extend(orders)
                fx_receipt["activations"]["monitorFade"] = len(orders)
                fx_receipt["curves"] += len(tints)
                fx_receipt["keys"] += sum(len(c["keys"]) for c in tints)
            lasers_info = unit_stage["lasers"]
            played = fx_receipt["activations"].get("laser", 0)
            if played:
                lasers_info.update(rule=fx_receipt["rule"], realizedActivations=played,
                                   droppedActivations=lasers_info["droppedActivations"] - played)
            unit_stage["compilerGaps"] = unit_stage.pop("gaps")
            unit_stage["gaps"] = [g for g in unit_stage["compilerGaps"]
                                  if not g.startswith(("kind-3 spotlights:", "op 2xx colour writes", "sub-animations ("))]
            unit_stage["gaps"].append("Performance FX use approximate geometry, timing and colours. "
                                      "Monitor cuts fade the stage artwork without EFX movie frames.")
        transforms = [*transforms, *extra_curves]
        fx_receipt["subAnimations"] = sum(len(l["events"]) for l in auxiliary_lanes(tracks)) if unit_stage else 0
    extra_draws = fx_receipt and fx_receipt["draws"]
    empty_lasers = skip_empty_laser_rig and not lasers["emitters"]
    if empty_lasers and not extra_draws:
        require(not (include_spotlight_shafts or standalone_spotlight_shafts or include_cracker_particles),
                "Spotlight shafts and particles reuse the laser rig's transparent template, so it cannot be skipped.")
        texture = None
    else:
        texture = sifac_native_laser.decode_texture((source_dir / "common/laserbeam1.btx").read_bytes())
        stage, lasers = add_laser_meshes(stage, lasers, texture)
    stock = stock_stage.read_bytes()
    options = {"source_lighting": True, "emission_shader": _template(stage_shader, "Shader", "AS/Stage"),
               "cube_template": _template(stock_cube, "Cubemap"),
               "laser_shader": None if empty_lasers and not extra_draws else _template(laser_shader, "Shader", "AS/General/Transparent")}
    if include_cracker_particles:
        from sifac_0540_particles import prepare_cracker_stage

        effect = source_dir / "effect"
        stage, cracker = prepare_cracker_stage(
            stage, tracks, (effect / "ef_005_cracker.efx").read_bytes(),
            (effect / "ef_00_kamihubuki01_alp.btx").read_bytes(), duration)
        options["cracker"] = {**cracker, "existingCurves": transforms, "duration": duration}
    shaft_stage, shaft_inputs = (_registered_shafts(stage, tracks, duration)
                                 if include_spotlight_shafts or standalone_spotlight_shafts else (stage, None))
    editor_stage, shafts = (shaft_stage, shaft_inputs) if include_spotlight_shafts else (stage, None)
    blend = order = None
    near_fades = None
    if node_near_fade is not None:
        from stage_node_fade import compile_near_fades, node_alpha_curves
        from webtools.core import sifac_stage_node_fade

        members = sifac_stage_source.read_model_members(pac, expected_sha256=stage["sha256"])
        # Every BMA member of the stage: a constant track equal to a chain node's pose builds that node from its
        # quaternion, and a time-varying one leaves the centre unresolved (the stage is then refused).
        motions = sifac_stage_source.read_motion_members(pac, expected_sha256=stage["sha256"])
        camera = node_near_fade["camera"].read_bytes()
        compiled = compile_near_fades(  # stage_node_fade.PREROLL_RULE where ModTools refuses a pre-roll frame
            members["bml"], members["mad"] or b"", camera, motions=motions,
            camera_start_frame=node_near_fade["cameraStartFrame"], frames=sifac_stage_node_fade.song_frames(duration))
        node_curves, node_rows = node_alpha_curves(compiled, stage["hierarchy"], duration, transforms)
        near_fades = {"rule": compiled["rule"], "rate": compiled["rate"], "initialAlpha": compiled["initialAlpha"],
                      "model": members["model"], "bmlSha256": sha256(members["bml"]).hexdigest(),
                      "madSha256": sha256(members["mad"]).hexdigest(),
                      "motionSha256": {name: sha256(data).hexdigest() for name, data in sorted(motions.items())},
                      "cameraSha256": sha256(camera).hexdigest(),
                      "cameraKeys": compiled["cameraKeys"], "cameraStartFrame": compiled["cameraStartFrame"],
                      "frames": compiled["frames"], "nodes": node_rows, "inert": compiled["inert"],
                      **({"preroll": compiled["preroll"]} if "preroll" in compiled else {})}
    render_states = (sifac_stage_source.read_material_render_states(pac, expected_sha256=stage["sha256"])
                     if source_render_states or source_draw_order else None)
    if source_render_states:
        from functools import partial
        from stage_material_blend import bind_source_render_states, plan_source_render_states

        cull = {}
        if cull_rule != "generic":
            from webtools.core import sifac_stage_cull

            members = sifac_stage_source.read_model_members(pac, expected_sha256=stage["sha256"])
            cull = {"cull_rule": cull_rule, "draw_cull": sifac_stage_cull.read_draw_cull(members["bml"])}
        plan = plan_source_render_states(render_states, stage, materials, **cull)
        builtin = any(row["realization"].startswith("builtin") for row in plan["materials"].values())
        transparent = None
        if builtin:
            transparent = options["laser_shader"] or _template(laser_shader, "Shader", "AS/General/Transparent")
        blend = partial(bind_source_render_states, plan=plan, emission_sources=stage["sourceMaterialEmission"],
                        transparent_template=transparent,
                        **({"node_alpha": frozenset(row["material"] for row in near_fades["nodes"])}
                           if near_fades is not None and near_fades["nodes"] else {}))
    if (forward_point_lights(stage.get("sourceLighting", {}).get("light", {}).get("records", ()))
            or stage_fog_section(stage) is not None):
        if render_states is None:
            render_states = sifac_stage_source.read_material_render_states(pac, expected_sha256=stage["sha256"])
        options["render_states"] = render_states
    if source_draw_order:
        from functools import partial
        from stage_material_order import bind_source_draw_order, plan_source_draw_order

        order = partial(bind_source_draw_order, plan=plan_source_draw_order(
            render_states, [row["name"] for row in stage["hierarchy"]["materials"]]))
    data, receipt = replace_sifac_stage(stock, editor_stage, shafts=shafts, **options)
    if skin is not None:
        data, skin_receipt = skin(data, receipt)
        receipt["skinnedDraws"] = skin_receipt["skinnedDraws"]
    if blend is not None:
        data, receipt["sourceRenderStates"] = blend(data)
    if order is not None:
        data, receipt["sourceDrawOrder"] = order(data)
    if uv is not None:
        data, receipt["sourceUvTransforms"] = uv(data)
    cracker_clock = receipt.pop("crackerClock", None)
    if standalone_output is not None:
        standalone_stage, standalone_shafts = (shaft_stage, shaft_inputs) if standalone_spotlight_shafts else (stage, None)
        standalone_geometry = receipt
        if include_spotlight_shafts != standalone_spotlight_shafts:
            count = len(shaft_inputs["emitters"]) * (1 if standalone_spotlight_shafts else -1)
            standalone_geometry = {"draws": receipt["draws"] + count, "vertices": receipt["vertices"] + 4 * count,
                                   "triangles": receipt["triangles"] + 2 * count}
        standalone_clock = write_standalone_stage(standalone_output, stock, standalone_stage, materials,
                                                  {**standalone_geometry,
                                                   **({"sourceRenderStates": receipt["sourceRenderStates"]}
                                                      if blend is not None else {}),
                                                   **({"sourceDrawOrder": receipt["sourceDrawOrder"]}
                                                      if order is not None else {}),
                                                   **({"skinnedDraws": receipt["skinnedDraws"]}
                                                      if skin is not None else {}),
                                                   **({"sourceUvTransforms": receipt["sourceUvTransforms"]}
                                                      if uv is not None else {})},
                                                  options, shafts=standalone_shafts, blend=blend, order=order,
                                                  **({"skin": skin} if skin is not None else {}),
                                                  **({"uv": uv} if uv is not None else {}),
                                                  **({"static_stage": static_stage} if static_stage else {}))
        require(standalone_clock == cracker_clock, "The editor and standalone particle clocks diverged.")
        if shaft_inputs is not None or standalone_clock is not None:
            standalone_stored = stored
            if include_spotlight_shafts == standalone_spotlight_shafts:
                standalone_transforms = transforms
            else:
                standalone_transforms, _, *standalone_stored = _transform_curves(
                    stage if standalone_spotlight_shafts else ordinary_stage, take_tracks, duration, take_options)
                standalone_stored = standalone_stored[0] if standalone_stored else None
            if standalone_clock is not None:
                standalone_transforms = [*standalone_transforms, standalone_clock]
            standalone_motion = {"duration": duration, **({} if empty_lasers else {"laserMotion": lasers}),
                                 "materialCurves": materials, "curves": standalone_transforms,
                                 **({"nodeAlphaCurves": node_curves} if near_fades is not None else {}),
                                 **({"storedTakes": standalone_stored} if standalone_stored is not None else {})}
            (standalone_output / "motion.json").write_text(json.dumps(standalone_motion, separators=(",", ":")),
                                                          encoding="utf-8")
    if cracker_clock is not None:
        transforms = [*transforms, cracker_clock]
    motion = {"duration": duration, "curves": transforms, "materialCurves": materials}
    if not empty_lasers:
        motion["laserMotion"] = lasers
    if stored is not None:
        motion["storedTakes"] = stored
    if shafts is not None:
        motion["requiresCameraDepth"] = True
        alpha_curves = shaft_alpha_curves(shafts["materialGates"], duration)
        motion["materialCurves"] = materials + alpha_curves
        receipt["shaftStart"] = min(key[0] for curve in alpha_curves for key in curve["keys"] if key[1] == 1.)
    if near_fades is not None:
        from stage_node_fade import NOT_MODELLED, SCHEMA, total_keys

        motion["nodeAlphaCurves"] = node_curves
        budget = total_keys(motion)
        require(budget["total"] < budget["maxKeys"],
                f"The stage clip would hold {budget['total']} keys, not below {budget['maxKeys']}; the node alpha "
                "curves are not decimated.")
        receipt["nodeNearFades"] = {"schema": SCHEMA, **near_fades, "keyBudget": budget, "notModelled": list(NOT_MODELLED)}
    if stored is not None:
        from stage_stored_takes import stored_take_budget

        takes_receipt["storedBudget"]["K3"] = stored_take_budget(motion)
    effect_plan = describe_effects(stage_timeline, tracks)
    if fx_receipt:
        effect_plan["beforePerformanceFx"] = effect_plan.pop("effectsRequiringAnAdapter", [])
        effect_plan["performanceActivations"] = fx_receipt["activations"]
        receipt["performanceFx"] = fx_receipt
    return data, motion, {**receipt, "laserEmitters": len(lasers["emitters"]),
                          "laserTextureSha256": None if texture is None else texture["sourceSha256"],
                          "materialCurves": len(motion["materialCurves"]), "transformCurves": len(transforms),
                          "sourceEffectPlan": effect_plan,
                          "stageBrightnessEvents": brightness_events,
                          **({"laserRigSkipped": True} if empty_lasers else {}),
                          **({"byteQuantizedRamps": byte_ramps} if byte_ramps is not None else {}),
                          **({"cubeDecode": cube_decode} if cube_decode is not None else {}),
                          **({"sourceEnvironmentPrograms": environment} if environment is not None else {}),
                          **({"sourceEnvironmentWithoutFile": fileless_environment}
                             if fileless_environment is not None else {}),
                          **({"sourceMonitorEmission": monitor_emission} if monitor_emission is not None else {}),
                          **({"sourceLaneEnds": lane_ends} if lane_ends is not None else {}),
                          **({"timeVaryingTakes": takes_receipt} if takes_receipt is not None else {}),
                          **({"engineRules": engine_receipt} if engine_receipt is not None else {}),
                          **({"staticStage": static_stage} if static_stage is not None else {}),
                          **({"materialEndKeys": {"rule": MATERIAL_END_KEY_RULE, "moved": end_keys}}
                             if end_keys else {}),
                          **({"unitStageProgram": unit_stage} if unit_stage is not None else {}),
                          **({"duplicateBindings": {"rule": DUPLICATE_BINDING_RULE, "takes": duplicate_bindings}}
                             if duplicate_bindings else {}),
                          **({"sceneMode": scene_receipt} if scene_receipt is not None else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("source", "stock-stage", "stage-shader", "stock-cube", "laser-shader", "output"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--stage-pac", type=Path, help="Original SIFAC stage PAC for a compatible native scene.")
    parser.add_argument("--stage-timeline", type=Path, help="Original scene_stage BTLB for the song.")
    parser.add_argument("--score", type=Path, help="Original channel 1 SCD or score PAC for the song.")
    parser.add_argument("--duration", type=float, help="Playback duration measured from the source audio.")
    parser.add_argument("--controller-palette", type=int, nargs=2, help="SIFAC light controller color indices.")
    parser.add_argument("--standalone-output", type=Path,
                        help="Write a separately split stage and material renderer targets.")
    parser.add_argument("--include-spotlight-shafts", action="store_true",
                        help="Include the original rear spotlight shafts in the original-engine editor stage.")
    parser.add_argument("--standalone-spotlight-shafts", action="store_true",
                        help="Also include the original rear shaft geometry and activation in the standalone stage.")
    parser.add_argument("--include-cracker-particles", action="store_true",
                        help="Import the source 0540 cracker trajectories and atlas into both native targets.")
    parser.add_argument("--skip-empty-laser-rig", action="store_true",
                        help="Attach no laser material, texture or motion when the song resolves no source emitter.")
    parser.add_argument("--source-render-states", action="store_true",
                        help="Realize the decoded MAD render state of each source material (builtin unlit, cutout).")
    parser.add_argument("--source-draw-order", action="store_true",
                        help="Give every list-1 source material the render queue 2000 + (MAD priority - 128).")
    parser.add_argument("--byte-quantized-ramps", action="store_true",
                        help="Hold packed colour ramps (code 6/9) at their stored byte for every 60 fps lane frame.")
    parser.add_argument("--time-varying-takes", action="store_true",
                        help="Compile the source TRS keys of takes whose transforms vary over time on their cue lanes.")
    parser.add_argument("--restore-rest-on-removal", action="store_true",
                        help="With --time-varying-takes: restore the rest pose when a loop-mode 0/3 take with an "
                             "ANMT block is removed, instead of holding its last pose.")
    parser.add_argument("--l0-lane-ends", action="store_true",
                        help="With --time-varying-takes: loop-mode 0 take lanes play to the take end, hold until "
                             "the window expires, then restore rest (DECISIONS 2.3).")
    parser.add_argument("--loop2", choices=("lane", "finish_cycle_hold"), default="lane",
                        help="With --time-varying-takes: finish_cycle_hold plays loop-mode 2 takes (loop in the window, "
                             "finish the cycle, hold the end pose; DECISIONS 2.2).")
    parser.add_argument("--material-lane-ends", action="store_true",
                        help="With --l0-lane-ends and --byte-quantized-ramps: material curves follow the same lanes "
                             "(play to the take end, hold, cue fade of Mod.a).")
    parser.add_argument("--skinned-draws", action="store_true",
                        help="Install source draws bound to several joints (one to four weighted joints per vertex) as "
                             "SkinnedMeshRenderers with the authored BML inverse binds (needs --skin-template).")
    parser.add_argument("--skin-template", type=Path,
                        help="Android bundle with a stock SkinnedMeshRenderer for --skinned-draws.")
    parser.add_argument("--node-near-fade-camera", type=Path,
                        help="With --source-render-states: bake the source near-camera node fade on this MV BSCM camera "
                             "(needs --node-near-fade-camera-start).")
    parser.add_argument("--node-near-fade-camera-start", type=int,
                        help="The camera frame of song frame 0 for --node-near-fade-camera.")
    parser.add_argument("--bc7-reserved", choices=("pillow", "zero"), default="pillow",
                        help="Decode rule of reserved-mode BC7 cube blocks (byte 0 == 0): zero stores RGBA (0, 0, 0, 0) "
                             "as the hardware does; pillow keeps Pillow's (0, 0, 0, 255).")
    parser.add_argument("--uv-transform", choices=("ignore", "mate"), default="ignore",
                        help="mate applies each source material's MATE texcoord offset / scale and wrap to its main "
                             "texture (_MainTex m_Scale / m_Offset, Texture2D wrap); ignore keeps the template values.")
    parser.add_argument("--env-programs", type=Path,
                        help="PS4 shader archive sh_custom.pac: keep a material's environment cube only when its "
                             "pixel program samples tEnvMap.")
    parser.add_argument("--take-storage", choices=("unrolled", "stored"), default="unrolled",
                        help="With --time-varying-takes: stored keeps every time-varying take once and plays it "
                             "through a lane table (Timeline child tracks / MVSTG06) instead of unrolling its keys "
                             "into every lane window.")
    parser.add_argument("--cull-rule", choices=("generic", "mesh_5e"), default="generic",
                        help="With --source-render-states: mesh_5e culls each material as the source draws it (BML "
                             "MESH +0x5e == 0 -> Back, otherwise none); generic keeps Back everywhere.")
    parser.add_argument("--engine-rules", choices=ENGINE_RULE_SETS,
                        help="Build the stage with the approved r18/r20 engine rule set (one rule for every song: "
                             "success ending from the played chart's F69, engine take rate, advance, freeze, kind-3 "
                             "fade, BTL clock, removal hold; ENGINE_RULES_RULE). Needs --time-varying-takes, "
                             "--restore-rest-on-removal, --l0-lane-ends, --loop2=finish_cycle_hold and "
                             "--material-lane-ends.")
    args = parser.parse_args()
    require((args.node_near_fade_camera is None) == (args.node_near_fade_camera_start is None),
            "Supply the near-fade camera and its start frame together.")
    timing = (args.stage_timeline, args.score, args.duration)
    require(all(value is None for value in timing) or all(value is not None for value in timing),
            "Supply the new song's stage commands, score and playback duration together.")
    require(args.standalone_output is None or args.standalone_output.resolve() != args.output.resolve(),
            "The editor and standalone stage outputs need separate folders.")
    data, motion, coverage = prepare_stage(args.source, args.stock_stage, args.stage_shader, args.stock_cube,
                                          args.laser_shader, standalone_output=args.standalone_output,
                                          include_spotlight_shafts=args.include_spotlight_shafts,
                                          standalone_spotlight_shafts=args.standalone_spotlight_shafts,
                                          include_cracker_particles=args.include_cracker_particles,
                                          stage_pac=args.stage_pac, stage_timeline_path=args.stage_timeline,
                                          score_path=args.score, duration=DURATION if args.duration is None else args.duration,
                                          controller_palette=args.controller_palette or (9, 9),
                                          skip_empty_laser_rig=args.skip_empty_laser_rig,
                                          source_render_states=args.source_render_states,
                                          source_draw_order=args.source_draw_order,
                                          byte_quantized_ramps=args.byte_quantized_ramps,
                                          time_varying_takes=args.time_varying_takes,
                                          restore_rest_on_removal=args.restore_rest_on_removal,
                                          l0_lane_ends=args.l0_lane_ends, loop2=args.loop2,
                                          material_lane_ends=args.material_lane_ends,
                                          **({"skinned_draws": args.skinned_draws, "skin_template": args.skin_template}
                                             if args.skinned_draws or args.skin_template is not None else {}),
                                          **({"node_near_fade": {"camera": args.node_near_fade_camera,
                                                                 "cameraStartFrame": args.node_near_fade_camera_start}}
                                             if args.node_near_fade_camera is not None else {}),
                                          **({"cull_rule": args.cull_rule} if args.cull_rule != "generic" else {}),
                                          **({"bc7_reserved": args.bc7_reserved}
                                             if args.bc7_reserved != "pillow" else {}),
                                          **({"uv_transform": args.uv_transform}
                                             if args.uv_transform != "ignore" else {}),
                                          **({"env_programs": args.env_programs}
                                             if args.env_programs is not None else {}),
                                          **({"take_storage": args.take_storage}
                                             if args.take_storage != "unrolled" else {}),
                                          **({"engine_rules": args.engine_rules} if args.engine_rules is not None else {}))
    args.output.mkdir(mode=0o700)
    (args.output / "stage.unity3d").write_bytes(data)
    (args.output / "motion.json").write_text(json.dumps(motion, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({**coverage, "sha256": sha256(data).hexdigest()}))


if __name__ == "__main__":
    main()
