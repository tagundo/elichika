"""sifac_port_face: the eye / gaze / blink / expression step of every port_song pack (P7; on by default, profile "base").

Decisions D10 (ga) and D23 (na), and the 1212 face rule. The step binds the song's own chara BTLB eye, gaze, blink and
op 10 expression commands to the SIFAS Member<k> Eye and Gaze lanes of the P7 Timeline, one slot k per formation slot
(solo: slot 1), with the ModTools readers and binders (webtools.core sifac_native_face / sifac_native_eye_binding,
lineage 571e5e1 or later) and sifac_port_expression (the committed SIFAC facial id -> SIFAS carrier map):

  blinks              authored op 10 ordinary blinks (facial 100) -> Eye index 1 (Close), blink_cues
  timerBlinks         the SIFAC automatic blink timer, timer_blink_cues (1304/1305 winks on the member's carriers where
                      the map has them), merged with the authored ones (merge_blink_cues). Needs {"dtPerFrame": units
                      per 60 Hz frame, "enableFrame": source frame}; the seed is song * 100 + chara (only the draw
                      distribution is the source's)
  expressions         every other op 10 eye layer with a carrier (sifac_port_expression.EXPRESSION_RULE)
  gaze                op 21 camera and fixed directions -> Gaze targets 21 / 31-36, gaze_cues
  gazeWeights         op 22 strength as weightForDirection, values over 100 clipped to 1.0 (D10)
  gazeMemberTargets   op 21 lookType 1 -> MemberN, through the cast with formation slot k = Member<k>
                      (cast_look_targets; the slot = MemberN premise is a device-check item)
  gazeLowerDiagonals  directions 3 and 5 as a blend of two direction clips (D10)
  gazeSpeed           the source exponential gaze smoothing as Timeline eases and crossfades
  gazeSourceTiming    the eboot's end slots and the 180 ms early ends

Profiles: "base" (the default when the config names no face setting: every option on), "qa" (fix1211-face's
device-QA candidate: every option but expressions), "off" (no cue). The blink mix is the source one (the lid closes in
proportion to the clip weight, D23 (na)); "blinkMix" is not an option, and "sifas_threshold" is refused by name.

F0 (every profile, "off" included): the client plays MemberEyeTrack and MemberLipSyncTrack clips even when the lane is
muted, so a template's own eye and lip clips would play the template song's face. Every Eye lane bound to a
/EntryPoint/Live/Members/Member<k> that the step does not bind, and every such mouth lane that is not the slot's P7 lip
lane (unmuted, on a formation slot), gets all its clips zero-length (m_Start 0, m_Duration 0; timing only).

Sources: the song's chara BTLB (P0 WORK/src), and from the research ZIP the common.pac (character_common.pac:
facial_preset_datas.bin, facial_datas.bin), the ordinary blink morph .../chr/cNN/motion/mot_NN_<name>_facial_100
_blink.bmarc of each slot's chara (<name> from the config's rest model) and the mapped expression motions (sha256 from
the map). They are copied to WORK/face/ and hashed. Clock: the score lead (P6 scoreLeadMs, checked against the score)
and the soundtrack duration (P6).

The cues go into the template lane's clips (ModTools patch_timeline: cue i into clip i). GROW_RULE: a lane with fewer
clips than cues first grows by copies of its own first clip (grow_lanes: one new playable, a byte copy of that clip's
MemberEyeClip / MemberGazeClip at weight 0, and one zero-length TimelineClip per copy, appended after the stock clips,
new path ids after the largest one, one preload entry each), exactly what Elichika's MV install check accepts
(mv_studio_native_assets._face_copies, at most _FACE_MAX_CLIPS clips per lane), so every cue is bound. Only a lane that
cannot grow (no clip to copy, over _FACE_MAX_CLIPS, or not a /Member<k>/Eye or /Member<k>/Gaze track) keeps its clip
count; its cues over that count are dropped by sifac_port_expression.TRIM_RULE and ledgered with the cause.
SLOT_FALLBACK: a slot whose sources, cues or binding fail gets no face cue (its Eye lane zeroed by F0, its Gaze lane
left muted) and a ledger row with the reason; the song is not refused. Only the face and lip lanes, their playables,
the copies and the bundle's preload table may change (checked).

Gate G-FACE (P11, on the Timeline the pack ships):
  (a) readback: each bound slot's Eye and Gaze lane is unmuted and holds its template clips plus the recorded copies
      (the copy playables at its tail, in order, of the lane's playable class and name); clip i of the lane carries
      cue i (m_Start and m_Duration equal to the cue's start and stop - start; timing, playable values and mix curves
      as written); every other clip is zero-length with weight 0; the clip count with a length equals the cue count
  (b) re-derivation: the cues, copies and trimmed cues recomputed from the WORK sources, the recorded options and the
      template lane sizes (fit) equal the recorded
  (c) anchoring, in 60 Hz source frames from the score lead (tolerance 1e-6 frame): an authored blink starts on its
      op 10 frame and lasts at most its morph length; a timer blink starts on a whole frame at or after enableFrame;
      an expression starts on its op 10 frame, plays its row's carrier index and ends by its row's early end plus
      fade-out; a gaze clip starts on an op 21 / op 22 start, end or early end (end - 10.8) and its stop without the
      ease-out and blend-out lies on one too or at the soundtrack end; its target is the one its op 21 command names
  (d) F0: no Eye lane and no mouth lane on a Member<k> plays a clip unless the step or P7's lips bound it
  (e) accounting per slot: ordinary blink rows = bound + unsupported + merged away + trimmed; expression rows = bound +
      unmapped + outside the soundtrack + trimmed; gaze cues = bound + trimmed (trimmed is 0 unless a lane could not
      grow)
  (f) install check (P11 passes the one mv_studio_native_assets._validate_timeline run of the shipped Timeline against
      WORK/cache/timeline.unity3d): accepted, and its face copies per lane are exactly the recorded copies
"""

from collections import Counter
from hashlib import sha256
import inspect
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import zipfile

import sifac_port_expression as expression
import sifac_gaze_lids

SCHEMA = "sifac-port-face/3"
GATE = "G-FACE"
OPTION_KEYS = ("blinks", "timerBlinks", "expressions", "gaze", "gazeWeights", "gazeMemberTargets",
               "gazeLowerDiagonals", "gazeSpeed", "gazeSourceTiming")
GAZE_SUBOPTIONS = ("gazeWeights", "gazeMemberTargets", "gazeLowerDiagonals", "gazeSpeed", "gazeSourceTiming")
DEFAULTS = {key: False for key in OPTION_KEYS}
# The timer runs one unit per 60 Hz frame from source frame 0, the only unit under which the eboot's layer playback,
# fades and the 60 Hz facial data agree (research 1211j; R13: one stage update per vsync); both are device-check
# items, not facts.
_QA = {"blinks": True, "timerBlinks": {"dtPerFrame": 1, "enableFrame": 0}, "gaze": True, "gazeWeights": True,
       "gazeMemberTargets": True, "gazeLowerDiagonals": True, "gazeSpeed": True, "gazeSourceTiming": True}
PROFILES = {"off": {}, "qa": _QA, "base": {**_QA, "expressions": True}}
DEFAULT_PROFILE = "base"
FACE_KEYS = ("profile", "options", "researchZip")
SEED_RULE = "song * 100 + chara"
F0_RULE = ("F0: every Member<k> Eye lane the face step does not bind and every Member<k> mouth lane that is not the "
           "slot's P7 lip lane gets zero-length clips (the client plays these classes even when muted)")
SLOT_FALLBACK = ("a slot whose face sources, cues or binding fail gets no face cue (Eye lane zeroed by F0, Gaze lane "
                 "left muted) and a ledger row; the song is not refused")
GROW_RULE = ("GROW: a Member<k> Eye or Gaze lane with fewer clips than cues gets copies of its own first clip (a "
             "byte copy of its playable at weight 0 and a zero-length TimelineClip each, after the stock clips, new "
             "path ids, one preload entry each; the MV install check's face copy rule, at most "
             "mv_studio_native_assets._FACE_MAX_CLIPS clips per lane) until every cue has a clip; the trim applies "
             "only to a lane that cannot grow (no clip to copy, over the bound, not a /Member<k>/Eye or /Gaze track)")
RULE = f"{SCHEMA}: {F0_RULE}; {SLOT_FALLBACK}; {GROW_RULE}; {expression.RULE}; {sifac_gaze_lids.RULE}"
FPS = 60
FRAME_TOLERANCE = 1e-6
TIME_TOLERANCE = 1e-9
COMMON_PAC = re.compile(r"(?:\A|/)sifac_input/common/common\.pac\Z")
BLINK = re.compile(r"(?:\A|/)chr/c(\d\d)/motion/mot_(\d\d)_([a-z]+)_facial_100_blink\.bmarc\Z")
MAX_COMMON_BYTES = 64 << 20
MAX_BLINK_BYTES = 1 << 20
MEMBER = "/EntryPoint/Live/Members/Member{}"
MEMBER_BINDING = re.compile(r"\A/EntryPoint/Live/Members/Member(\d+)\Z")
TRACK_CLASSES = {"eyes": "MemberEyeTrack", "gaze": "MemberGazeTrack"}
MUTE_IGNORED = ("eyes", "mouth")  # MemberEyeTrack, MemberLipSyncTrack


class FaceError(RuntimeError):
    pass


def check(condition, message):
    if not condition:
        raise FaceError(message)


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


# ------------------------------------------------------------------------------------------------------- options

def _timer(value):
    if value is False or value is None:
        return False
    check(isinstance(value, dict) and set(value) == {"dtPerFrame", "enableFrame"},
          "face option timerBlinks needs exactly {'dtPerFrame', 'enableFrame'} (the timer unit and start are "
          "unproven, so the port states them) or false")
    dt, enable = value["dtPerFrame"], value["enableFrame"]
    check(type(dt) in (int, float) and math.isfinite(dt) and 0 < dt <= 1000,
          "face option timerBlinks.dtPerFrame must be a number in (0, 1000]")
    check(type(enable) in (int, float) and math.isfinite(enable) and abs(enable) <= 3600 * FPS,
          "face option timerBlinks.enableFrame must be a source frame number")
    return {"dtPerFrame": dt, "enableFrame": enable}


def resolve(config):
    """The face spec of a port config (never None: with every option off the step still applies F0)."""
    face = config.get("face", {"profile": DEFAULT_PROFILE})
    check(isinstance(face, dict), "config 'face' must be an object")
    if "blinkMix" in face or isinstance(face.get("options"), dict) and "blinkMix" in face["options"]:
        raise FaceError("blinkMix is not a face option: the blink mix is the source one (D23); the 'sifas_threshold' "
                        "mix was proven wrong and removed")
    unknown = sorted(set(face) - set(FACE_KEYS))
    check(not unknown, f"unknown face config keys {unknown}; allowed: {list(FACE_KEYS)}")
    profile = face.get("profile", DEFAULT_PROFILE)
    check(profile in PROFILES, f"unknown face profile {profile!r}; choose one of {sorted(PROFILES)}")
    overrides = face.get("options", {})
    check(isinstance(overrides, dict), "face 'options' must be an object")
    unknown = sorted(set(overrides) - set(OPTION_KEYS))
    check(not unknown, f"unknown face options {unknown}; allowed: {list(OPTION_KEYS)}")
    options = {**DEFAULTS, **PROFILES[profile], **overrides}
    for key in OPTION_KEYS:
        if key == "timerBlinks":
            options[key] = _timer(options[key])
        else:
            check(type(options[key]) is bool, f"face option {key} must be true or false")
    on = [key for key in GAZE_SUBOPTIONS if options[key]]
    check(not on or options["gaze"], f"face options {on} need the gaze option")
    research = None
    if active({"options": options}):
        research = face.get("researchZip") or ((config.get("inputs") or {}).get("intake") or {}).get("researchZip")
        check(isinstance(research, str) and research, "the face step needs the research ZIP (face.researchZip, or "
                                                       "the derived config's inputs.intake.researchZip)")
    return {"schema": SCHEMA, "profile": profile, "options": options, "researchZip": research, "seed": SEED_RULE,
            "blinkMix": "source", "rule": RULE}


def active(spec):
    return any(value for value in spec["options"].values())


def profile_config(config, profile):
    """port_song --face-profile: the config with that profile (the default profile adds nothing)."""
    check(profile in PROFILES, f"unknown face profile {profile!r}")
    if profile == DEFAULT_PROFILE:
        return config
    check("face" not in config, "the config already names a face setting")
    return {**config, "face": {"profile": profile}}


# ------------------------------------------------------------------------------------------------------ ModTools

def require_modtools(modtools):
    """Refuse a ModTools without the D10 face options (lineage 571e5e1: 8efe353 source-only blink mix, 9968f04 op 20
    timer cut, a27948c look target by track ID, b3b404a gaze mix-in ending at 1.0). Returns its identity."""
    from webtools.core import sifac_native_eye_binding as eyes
    from webtools.core import sifac_native_face  # noqa: F401  (the readers)

    where = Path(inspect.getsourcefile(eyes)).resolve()
    check(Path(modtools).resolve() in where.parents, f"webtools resolves to {where}, not to the config's ModTools")
    missing = [name for name in ("blink_cues", "timer_blink_cues", "merge_blink_cues", "gaze_cues",
                                 "cast_look_targets", "patch_timeline") if not callable(getattr(eyes, name, None))]
    check(not missing, f"ModTools {modtools} has no {missing}: the face step needs lineage 571e5e1 or later")
    gaze = inspect.signature(eyes.gaze_cues).parameters
    lost = [name for name in ("weights", "member_targets", "lower_diagonals", "speed", "source_timing")
            if name not in gaze]
    check(not lost, f"ModTools gaze_cues has no {lost} option: the face step needs lineage 571e5e1 or later")
    timer = inspect.signature(eyes.timer_blink_cues).parameters
    check(all(name in timer and timer[name].default is inspect.Parameter.empty
              for name in ("dt_per_frame", "enable_frame", "seed")) and "layer_indices" in timer,
          "ModTools timer_blink_cues must take dt_per_frame, enable_frame and seed without defaults, and "
          "layer_indices")
    try:
        eyes.patch_timeline(b"", "probe", blinks=[{}], gaze=[], member_slot=1, blink_mix="sifas_threshold")
    except ValueError as error:
        check("Only the source blink mix" in str(error),
              f"ModTools patch_timeline refused the removed blink mix for another reason: {error}")
    else:
        raise FaceError("ModTools patch_timeline still accepts the removed 'sifas_threshold' blink mix (needs 8efe353)")
    curve = getattr(eyes, "_approach_curve", None)
    check(curve is not None and curve(.34, .1, falling=False)[-1] == (1., 1.),
          "ModTools gaze mix-in curves do not end at 1.0 (needs b3b404a)")
    head = subprocess.run(["git", "-C", str(modtools), "rev-parse", "HEAD"], capture_output=True, text=True)
    return {"path": str(modtools), "head": head.stdout.strip() if head.returncode == 0 else None,
            "eyeBindingSha256": sha256(where.read_bytes()).hexdigest()}


# ------------------------------------------------------------------------------------------------------- sources

def _blink_name(config, chara):
    models = (config.get("inputs") or {}).get("restModels")
    if isinstance(models, dict) and str(chara) in models:
        match = re.fullmatch(rf"mod_{chara:02d}_([a-z]+)\.bmarc", models[str(chara)])
        check(match is not None, f"rest model {models[str(chara)]!r} of chara {chara} gives no member name")
        return f"mot_{chara:02d}_{match.group(1)}_facial_100_blink.bmarc"
    return None


def _arc(raw):
    from webtools.core import sifac_stage_source

    native, *_ = sifac_stage_source.decoder_modules()
    return sifac_stage_source._arc(raw, native)


def collect_sources(config, spec, charas, dest):
    """Copy the face sources out of the research ZIP into dest (WORK/face). A chara without a blink morph is listed
    in "missingBlinks" (its slot falls back, SLOT_FALLBACK); the common tables are required."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    wanted = {chara: _blink_name(config, chara) for chara in charas}
    with zipfile.ZipFile(spec["researchZip"]) as archive:
        names = archive.namelist()
        common = [name for name in names if COMMON_PAC.search(name)]
        check(len(common) == 1, f"the research ZIP needs one sifac_input/common/common.pac, has {len(common)}")
        blinks = {}
        for name in names:
            match = BLINK.search(name)
            if not match or match.group(1) != match.group(2) or int(match.group(1)) not in wanted:
                continue
            chara, leaf = int(match.group(1)), name.rsplit("/", 1)[-1]
            if wanted[chara] is not None and leaf != wanted[chara]:
                continue
            check(chara not in blinks, f"two research ZIP blink morphs for chara {chara}: {blinks.get(chara)}, {name}")
            blinks[chara] = name
        info = archive.getinfo(common[0])
        check(0 < info.file_size <= MAX_COMMON_BYTES, f"{common[0]} has an unexpected size")
        common_raw = archive.read(info)
        blink_raw = {}
        for chara, name in blinks.items():
            info = archive.getinfo(name)
            check(0 < info.file_size <= MAX_BLINK_BYTES, f"{name} has an unexpected size")
            blink_raw[chara] = (name, archive.read(info))
    outer = _arc(common_raw)
    check("character_common.pac" in outer, "common.pac has no character_common.pac")
    inner = _arc(outer["character_common.pac"])
    files = {}

    def put(name, member, raw):
        target = dest / name
        target.unlink(missing_ok=True)
        target.write_bytes(raw)
        files[name] = {"member": member, "sha256": sha256(raw).hexdigest(), "bytes": len(raw)}

    for name in ("facial_preset_datas.bin", "facial_datas.bin"):
        check(name in inner, f"character_common.pac has no {name}")
        put(name, f"{common[0]}!character_common.pac!{name}", inner[name])
    for chara, (member, raw) in sorted(blink_raw.items()):
        check(raw[:8] == b"BMAR104\0", f"{member} is not a BMAR104 motion archive")
        put(member.rsplit("/", 1)[-1], member, raw)
    result = {"commonPac": {"member": common[0], "sha256": sha256(common_raw).hexdigest(), "bytes": len(common_raw)},
              "files": files, "blinks": {str(chara): blinks[chara].rsplit("/", 1)[-1] for chara in sorted(blinks)},
              "missingBlinks": sorted(set(wanted) - set(blinks))}
    face_map = expression.load_map()
    result["faceMap"] = {"path": str(expression.FACE_MAP), "sha256": face_map["sha256"]}
    if spec["options"]["expressions"]:
        motion_files, motions, missing = expression.collect_motions(spec["researchZip"], face_map, sorted(wanted), dest)
        files.update(motion_files)
        result.update(motions=motions, missingMotions=missing)
    return result


def chara_btlb(config, song, entries):
    """The song's own chara BTLB name (P0 src): exactly one scene_chara_<song>_00.btlb entry."""
    name = f"scene_chara_{song}_00.btlb"
    found = [entry for entry in entries if entry.rsplit("/", 1)[-1] == name]
    check(len(found) == 1, f"the song PACs hold {len(found)} {name} entries; the face step needs exactly one")
    check(config.get("charaBtlb", name) == name, f"config charaBtlb {config.get('charaBtlb')!r} is not {name}")
    return name


# ---------------------------------------------------------------------------------------------------------- cues

def _roles(timeline, presets, face_map):
    """op 10 rows per non-eye layer role (brow / mouth / other), for the ledger."""
    counts = Counter()
    ids = face_map["ids"] if face_map else {}
    for row in timeline["events"]:
        if row["opcode"] != 10:
            continue
        roles = set()
        for component in presets.get(row["values"]["presetId"], ()):
            if component["facialId"] in expression.EYE_COMPONENTS:
                continue
            role = (ids.get(str(1000 + component["facialId"])) or {}).get("role", "other")
            roles.add("brow" if role == "brow" else "mouth" if role == "mouth" else "other")
        counts.update(roles)
    return dict(sorted(counts.items()))


def slot_cues(options, *, song, slot, chara, cast, btlb, presets_raw, layers_raw, blink_raw, lead, duration,
              face_map=None, motions=None):
    """(eye cues, gaze cues, coverage, source) of one formation slot from the source bytes and the options; source
    holds the read performer timeline, presets and blink morph. motions: {component id: motion bytes}."""
    from webtools.core import sifac_native_eye_binding as eyes
    from webtools.core import sifac_native_face as face

    timeline = face.read_performer_timeline(btlb, performer_id=chara)
    presets = face.read_presets(presets_raw)
    layers = face.read_facial_layers(layers_raw)
    morph = None
    coverage, authored, timer, held = {}, [], [], []
    if options["blinks"] or options["timerBlinks"]:
        check(blink_raw is not None, f"the research ZIP has no ordinary blink morph for chara {chara}")
        animation, = _arc(blink_raw[8:]).values()
        morph = face.read_morph_animation(animation)
    if options["blinks"]:
        authored, coverage["blinks"] = eyes.blink_cues(timeline, presets, morph, audio_lead=lead, duration=duration)
    if options["timerBlinks"]:
        indices = expression.blink_layers(face_map, chara)  # 1304/1305 winks where the member has the motion
        timer, coverage["timerBlinks"] = eyes.timer_blink_cues(
            timeline, presets, layers, morph, audio_lead=lead, duration=duration,
            dt_per_frame=options["timerBlinks"]["dtPerFrame"], enable_frame=options["timerBlinks"]["enableFrame"],
            seed=seed(song, chara), layer_indices=indices)
        blinks = eyes.merge_blink_cues(authored, timer)
    else:
        blinks = authored
    if options["expressions"]:
        carriers = expression.carriers(face_map, chara)
        animations = {int(component): expression.read_motion(raw) for component, raw in (motions or {}).items()}
        held, coverage["expressions"] = expression.expression_cues(timeline, presets, layers, animations, carriers,
                                                                   audio_lead=lead, duration=duration,
                                                                   allow_variants=True)
        coverage["expressions"]["standIn"] = any(item.get("standIn") for item in carriers.values())
    gaze = []
    if options["gaze"]:
        targets = (eyes.cast_look_targets(cast, {position: position for position in range(1, len(cast) + 1)})
                   if options["gazeMemberTargets"] else None)
        gaze, coverage["gaze"] = eyes.gaze_cues(
            timeline, audio_lead=lead, duration=duration, weights=options["gazeWeights"], member_targets=targets,
            lower_diagonals=options["gazeLowerDiagonals"], speed=options["gazeSpeed"],
            source_timing=options["gazeSourceTiming"])
        if targets is not None:
            coverage["gaze"]["memberTargets"] = {str(track): member for track, member in sorted(targets.items())}
    eye = sorted([*blinks, *held], key=lambda cue: (cue["start"], cue["stop"]))
    coverage["gazeCues"] = len(gaze)
    coverage["mergedBlinks"] = len(blinks)
    coverage["authoredBlinks"], coverage["timerBlinkCues"] = len(authored), len(timer)
    coverage["authoredInMerge"] = sum(1 for cue in blinks if expression.kind_of(cue) == "blink")
    coverage["otherLayerRows"] = _roles(timeline, presets, face_map)
    return eye, gaze, coverage, {"timeline": timeline, "presets": presets, "morph": morph, "layers": layers}


def seed(song, chara):
    return int(song) * 100 + int(chara)


def _plain(value):
    """JSON form of a cue list (tuples become lists), for recording and comparing."""
    return json.loads(json.dumps(value))


LANE_LABEL = {"eyes": re.compile(r"Member[1-9][0-9]?/Eye\Z"), "gaze": re.compile(r"Member[1-9][0-9]?/Gaze\Z")}


def max_clips():
    """The install check's per-lane bound (one source of truth: mv_studio_native_assets)."""
    import mv_studio_native_assets as native

    return native._FACE_MAX_CLIPS


def fit(eye, gaze, lanes):
    """GROW_RULE, then TRIM_RULE where a lane cannot grow. lanes: {kind: {"clips": template clip count, "label":
    track label}}. Returns (eye, gaze, {kind: copies}, trimmed cues, {kind: why the lane could not grow})."""
    bound = max_clips()
    copies, causes = {}, {}
    for kind, cues in (("eyes", eye), ("gaze", gaze)):
        clips = lanes[kind]["clips"]
        need = max(0, len(cues) - clips)
        cause = None
        if need and clips < 1:
            cause = "no clip to copy"
        elif need and clips + need > bound:
            cause = f"over the install check's {bound} clips per lane"
        elif need and not LANE_LABEL[kind].match(lanes[kind]["label"] or ""):
            cause = f"the lane {lanes[kind]['label']!r} is not a /Member<k>/{'Eye' if kind == 'eyes' else 'Gaze'} track"
        copies[kind] = 0 if cause else need
        if cause:
            causes[kind] = cause
    eye, dropped_eye = expression.trim_eye(eye, lanes["eyes"]["clips"] + copies["eyes"])
    gaze, dropped_gaze = expression.trim_gaze(gaze, lanes["gaze"]["clips"] + copies["gaze"])
    return eye, gaze, copies, dropped_eye + dropped_gaze, causes


def accounting(entry):
    """(e) Per slot: every op 10 eye row and every gaze cue is bound, unsupported, merged away, unmapped, outside or
    trimmed. Returns (counts, findings)."""
    coverage, findings = entry["coverage"], []
    kinds = Counter(expression.kind_of(cue) for cue in entry["blinks"])
    trimmed = Counter(item["kind"] for item in entry.get("trimmed", ()))
    counts = {"eyeCues": dict(kinds), "trimmed": dict(trimmed)}
    blinks = coverage.get("blinks")
    if blinks is not None:
        merged_away = coverage["authoredBlinks"] - coverage["authoredInMerge"]
        counts["ordinaryBlinkRows"] = blinks["boundBlinkCommands"] + blinks["unsupportedBlinkCommands"]
        counts["mergedAway"] = merged_away
        if blinks["boundBlinkCommands"] != kinds["blink"] + merged_away + trimmed["blink"]:
            findings.append(f"slot {entry['slot']}: authored blinks {blinks['boundBlinkCommands']} != bound "
                            f"{kinds['blink']} + merged away {merged_away} + trimmed {trimmed['blink']}")
        held = coverage.get("expressions")
        if held is not None and held["ordinaryBlinkRows"] != counts["ordinaryBlinkRows"]:
            findings.append(f"slot {entry['slot']}: ordinary blink rows {held['ordinaryBlinkRows']} != bound + "
                            f"unsupported {counts['ordinaryBlinkRows']}")
    if coverage.get("timerBlinks") is not None and coverage["timerBlinkCues"] < kinds["timerBlink"] + trimmed[
            "timerBlink"]:
        findings.append(f"slot {entry['slot']}: more timer blinks bound and trimmed than synthesized")
    held = coverage.get("expressions")
    if held is not None:
        unmapped = sum(held["unmapped"].values())
        if held["expressionRows"] != held["boundExpressions"] + unmapped + held["outsidePlayback"]:
            findings.append(f"slot {entry['slot']}: expression rows {held['expressionRows']} != bound + unmapped + "
                            "outside")
        if held["boundExpressions"] != kinds["expression"] + trimmed["expression"]:
            findings.append(f"slot {entry['slot']}: expressions {held['boundExpressions']} != on the lane "
                            f"{kinds['expression']} + trimmed {trimmed['expression']}")
        counts["expressionRows"] = held["expressionRows"]
        counts["unmappedExpressions"] = unmapped
    counts["gazeCues"] = coverage.get("gazeCues", 0)
    if counts["gazeCues"] != len(entry["gaze"]) + trimmed["gaze"]:
        findings.append(f"slot {entry['slot']}: gaze cues {counts['gazeCues']} != bound {len(entry['gaze'])} + "
                        f"trimmed {trimmed['gaze']}")
    return counts, findings


# ------------------------------------------------------------------------------------------------------ Timeline

def _lanes(raw, name, slot):
    from webtools.core import mv_studio_timeline

    tracks = mv_studio_timeline.parse_timeline(raw, name)["tracks"]
    lanes = {}
    for kind in ("eyes", "gaze"):
        found = [track for track in tracks if track["kind"] == kind and track.get("binding") == MEMBER.format(slot)]
        check(len(found) == 1, f"the P7 Timeline needs one {kind} lane bound to Member{slot}, has {len(found)}")
        check(found[0].get("nativeClass") in (None, TRACK_CLASSES[kind]),
              f"the Member{slot} {kind} lane is a {found[0].get('nativeClass')}")
        lanes[kind] = found[0]
    return lanes


def _path_id(identity):
    return int(identity.rsplit(":", 1)[1])


def _objects(env):
    objects = {}
    for obj in env.objects:
        check(obj.path_id not in objects, "the Timeline bundle holds two objects with one path ID")
        objects[obj.path_id] = obj
    return objects


def unmute_lanes(raw, tracks):
    """Unmute the face lanes (track path IDs); patch_timeline binds only active lanes."""
    import UnityPy

    env = UnityPy.load(raw)
    objects = _objects(env)
    for track in sorted(tracks):
        tree = objects[track].read_typetree()
        check("m_Muted" in tree, "a face lane has no mute")
        tree["m_Muted"] = False if type(tree["m_Muted"]) is bool else 0
        objects[track].save_typetree(tree)
    return env.file.save(packer="lz4")


_WEIGHTS = ("weight", "weightForDirection")  # MemberEyeClip, MemberGazeClip


def grow_lanes(raw, copies):
    """GROW_RULE: append copies[lane] copies of each face lane's first clip (lane path id -> count; 0 adds nothing):
    per copy one new playable (a byte copy of that clip's playable with weight 0) and one TimelineClip (a deep copy of
    the clip, zero-length, holding it), new path ids after the largest one, one preload entry each. The written bundle
    is read back. Returns (bytes, {lane path id: [new playable path ids in clip order]})."""
    from copy import deepcopy

    import UnityPy
    from stage_timeline_takes import append_preloads, clone_object, whole_preload
    from stage_timeline_transforms import pptr

    wanted = {lane: count for lane, count in copies.items() if count}
    if not wanted:
        return raw, {}
    bound = max_clips()
    env = UnityPy.load(raw)
    file, = env.assets
    objects = file.objects
    bundles = [obj for obj in objects.values() if obj.type.name == "AssetBundle"]
    check(len(bundles) == 1, "the Timeline bundle needs one AssetBundle object")
    bundle = bundles[0]
    bundle_tree = bundle.read_typetree(check_read=True)
    whole_preload(bundle_tree)
    next_id = max(objects) + 1
    check(next_id + sum(wanted.values()) + 4096 < 1 << 63, "the Timeline bundle has no free path ids for face copies")
    added, expected = {}, {}
    for lane in sorted(wanted):
        count = wanted[lane]
        check(type(count) is int and count > 0, "a face lane copy count must be a positive int")
        track = objects[lane]
        tree = track.read_typetree(check_read=True)
        clips = tree["m_Clips"]
        check(clips, "a face lane without a clip has nothing to copy")
        check(len(clips) + count <= bound, f"a face lane may hold at most {bound} clips")
        template = clips[0]
        source = objects[template["m_Asset"]["m_PathID"]]
        playable = source.read_typetree(check_read=True)
        weight = [key for key in _WEIGHTS if key in playable]
        check(len(weight) == 1, "a face lane clip has no MemberEyeClip or MemberGazeClip playable")
        copy = {**deepcopy(playable), weight[0]: 0.}
        ids = []
        for _ in range(count):
            path_id, next_id = next_id, next_id + 1
            clone_object(file, source, path_id, deepcopy(copy))
            clips.append({**deepcopy(template), "m_Asset": pptr(path_id), "m_Start": 0., "m_Duration": 0.})
            ids.append(path_id)
        track.save_typetree(tree)
        added[lane], expected[lane] = ids, (len(clips), copy)
    created = [path_id for lane in sorted(added) for path_id in added[lane]]
    append_preloads(bundle_tree, created)
    bundle.save_typetree(bundle_tree)
    result = env.file.save(packer="lz4")
    written = _objects(UnityPy.load(result))
    for lane, ids in added.items():
        total, copy = expected[lane]
        clips = written[lane].read_typetree()["m_Clips"]
        check(len(clips) == total and [clip["m_Asset"]["m_PathID"] for clip in clips[-len(ids):]] == ids,
              "the face lane copies did not attach to their lane")
        check(all(written[path_id].read_typetree() == copy for path_id in ids), "a face clip copy did not round-trip")
    reread = written[bundle.path_id].read_typetree()
    whole_preload(reread)
    check([pointer["m_PathID"] for pointer in reread["m_PreloadTable"][-len(created):]] == created,
          "the face clip copies are not preloaded")
    return result, added


def member_lanes(raw, name):
    """[(kind, slot k, path id, muted, playing clips)] of every Eye and mouth lane bound to a Member<k>."""
    from webtools.core import mv_studio_timeline

    found = []
    for track in mv_studio_timeline.parse_timeline(raw, name)["tracks"]:
        match = MEMBER_BINDING.match(track.get("binding") or "")
        if track["kind"] in MUTE_IGNORED and match:
            found.append((track["kind"], int(match.group(1)), _path_id(track["id"]), bool(track["muted"]),
                          sum(1 for event in track["events"] if event["duration"] > 0)))
    return found


def f0_lanes(raw, name, formation, bound_eyes):
    """The path IDs F0 zeroes: Member Eye lanes not in bound_eyes, mouth lanes that are not a formation slot's
    unmuted lip lane."""
    zero = []
    for kind, slot, path_id, muted, _ in member_lanes(raw, name):
        if kind == "eyes" and path_id not in bound_eyes:
            zero.append(path_id)
        elif kind == "mouth" and (muted or slot not in formation):
            zero.append(path_id)
    return sorted(zero)


def zero_lanes(raw, tracks):
    """F0: every clip of these tracks zero-length (m_Start 0, m_Duration 0; timing only)."""
    import UnityPy

    if not tracks:
        return raw, 0
    env = UnityPy.load(raw)
    objects = _objects(env)
    clips = 0
    for track in tracks:
        tree = objects[track].read_typetree()
        for clip in tree["m_Clips"]:
            clips += clip["m_Duration"] > 0
            clip["m_Start"], clip["m_Duration"] = 0., 0.
        objects[track].save_typetree(tree)
    return env.file.save(packer="lz4"), clips


def _untouched(before, after, allowed, added=()):
    """The objects of `before` plus exactly the recorded copies `added`, and every object of `before` outside `allowed`
    keeps its bytes (with copies, the AssetBundle's preload table grows)."""
    import UnityPy

    old, new = _objects(UnityPy.load(before)), _objects(UnityPy.load(after))
    check(set(new) == set(old) | set(added) and not set(old) & set(added),
          "the face step added or removed Timeline objects other than its recorded lane copies")
    if added:
        allowed = set(allowed) | {key for key, obj in old.items() if obj.type.name == "AssetBundle"}
    changed = sorted(key for key in old if key not in allowed and old[key].get_raw_data() != new[key].get_raw_data())
    check(not changed, f"the face step changed unrelated Timeline objects {changed[:5]}")


def _playables(raw, tracks):
    import UnityPy

    objects = _objects(UnityPy.load(raw))
    found = set()
    for track in tracks:
        for clip in objects[track].read_typetree()["m_Clips"]:
            found.add(clip["m_Asset"]["m_PathID"])
    return found


def clock(p6, score):
    """(score lead ms, soundtrack seconds): P6's, with the lead checked against the song score."""
    from webtools.core import sifac_stage_program

    lead = p6["scoreLeadMs"]
    scored, _ = sifac_stage_program.score_clock(Path(score))
    check(type(lead) is int and scored == lead, f"P6 score lead {lead!r} differs from the score's {scored!r}")
    return lead, p6["durationSeconds"]


def _slot_sources(dest, sources, chara):
    blink = sources["blinks"].get(str(chara))
    motions = {component: (Path(dest) / leaf).read_bytes()
               for component, leaf in (sources.get("motions") or {}).get(str(chara), {}).items()}
    return (None if blink is None else (Path(dest) / blink).read_bytes()), motions


def apply(run, raw, spec, score):
    """P7 hook: (patched Timeline bytes, P7 result summary); writes WORK/face/ and WORK/p7-face.json.

    score: the song score SCD P0 chose (WORK/src), for the lead check."""
    from webtools.core import sifac_native_eye_binding as eyes

    config = run.config
    song = config["song"]
    p0, p2 = run.state["P0"], run.state["P2"]
    cast = list(p0["music"]["slots"])
    slots = [(position, cast[position - 1]) for position, _, _ in p2["roster"]]
    name = f"p7-{song}"
    options = spec["options"]
    before = raw
    bound, patched_tracks, song_failure = [], set(), None
    receipt = {"schema": SCHEMA, "rule": RULE, "song": song, "profile": spec["profile"], "options": options,
               "blinkMix": spec["blinkMix"], "seedRule": SEED_RULE, "researchZip": spec["researchZip"], "cast": cast}
    if active(spec):
        receipt["modtools"] = require_modtools(config["tools"]["modtools"])
        lead, duration = clock(run.state["P6"], score)
        receipt["clock"] = {"scoreLeadMs": lead, "durationSeconds": duration}
        try:
            index = json.loads(run.path("src-index.json").read_text())
            btlb_name = chara_btlb(config, song, index["entries"])
        except FaceError as error:  # SLOT_FALLBACK for every slot: the song has no chara BTLB
            song_failure = str(error)
        sources = None
        if song_failure is None:
            btlb = run.path("src", btlb_name).read_bytes()
            receipt["charaBtlb"] = {"name": btlb_name, "sha256": sha256(btlb).hexdigest()}
            sources = collect_sources(config, spec, sorted({chara for _, chara in slots}), run.path("face"))
            receipt["sources"] = sources
        face_map = expression.load_map()
        for slot, chara in slots:
            entry = {"slot": slot, "chara": chara, "seed": seed(song, chara) if options["timerBlinks"] else None,
                     "blinks": [], "gaze": [], "coverage": {}, "trimmed": []}
            bound.append(entry)
            if song_failure is not None:
                entry["failed"] = song_failure
                continue
            try:
                blink_raw, motions = _slot_sources(run.path("face"), sources, chara)
                eye, gaze, coverage, _ = slot_cues(
                    options, song=song, slot=slot, chara=chara, cast=cast, btlb=btlb,
                    presets_raw=run.path("face", "facial_preset_datas.bin").read_bytes(),
                    layers_raw=run.path("face", "facial_datas.bin").read_bytes(), blink_raw=blink_raw,
                    lead=lead, duration=duration, face_map=face_map, motions=motions)
                if not eye and not gaze:
                    entry.update(coverage=coverage, skipped="no cue for this slot")
                    continue
                lanes = _lanes(raw, name, slot)
                sizes = {kind: {"clips": len(lane["events"]), "label": lane["label"]} for kind, lane in lanes.items()}
                eye, gaze, copies, trimmed, causes = fit(eye, gaze, sizes)
                gaze = sifac_gaze_lids.protect(eye, gaze)
                ids = {kind: _path_id(lane["id"]) for kind, lane in lanes.items()}
                grown, added = grow_lanes(raw, {ids[kind]: copies[kind] for kind in ids})
                entry.update(blinks=_plain(eye), gaze=_plain(gaze), coverage=_plain(coverage), trimmed=_plain(trimmed),
                             lanes={kind: {"label": lane["label"], "pathId": ids[kind], "clips": sizes[kind]["clips"],
                                           "copies": copies[kind], "copyIds": added.get(ids[kind], []),
                                           **({"trimCause": causes[kind]} if kind in causes else {})}
                                    for kind, lane in lanes.items()})
                tracks = set(ids.values())
                attempt = eyes.patch_timeline(unmute_lanes(grown, tracks), name, blinks=entry["blinks"],
                                              gaze=entry["gaze"], member_slot=slot)
            except (ValueError, KeyError, FaceError) as error:  # SLOT_FALLBACK
                entry.update(blinks=[], gaze=[], trimmed=[], failed=f"{type(error).__name__}: {error}")
                entry.pop("lanes", None)
                continue
            raw = attempt
            patched_tracks |= tracks
    formation = {slot for slot, _ in slots}
    bound_eyes = {entry["lanes"]["eyes"]["pathId"] for entry in bound if "lanes" in entry}
    zero = f0_lanes(raw, name, formation, bound_eyes)
    raw, zeroed_clips = zero_lanes(raw, zero)
    changed = patched_tracks | set(zero)
    added = [path_id for entry in bound for lane in entry.get("lanes", {}).values() for path_id in lane["copyIds"]]
    _untouched(before, raw, changed | _playables(before, patched_tracks) | _playables(raw, patched_tracks), added)
    findings = readback(raw, bound) + f0_findings(raw, bound, formation)
    check(not findings, f"{song}: the face lanes do not read back as written: {findings[:3]}")
    for entry in bound:
        entry["accounting"], wrong = accounting(entry) if "lanes" in entry else ({}, [])
        check(not wrong, f"{song}: {wrong[:3]}")
    receipt.update(slots=bound, f0={"tracks": zero, "zeroedClips": zeroed_clips}, songFailure=song_failure,
                   inputSha256=sha256(before).hexdigest(), sha256=sha256(raw).hexdigest())
    run.path("p7-face.json").write_text(json.dumps(receipt, indent=1, ensure_ascii=False) + "\n")
    summary = {"profile": spec["profile"], "options": options, "receipt": "p7-face.json",
               "inputSha256": receipt["inputSha256"], "sha256": receipt["sha256"], "f0": receipt["f0"],
               "slots": [_slot_summary(entry) for entry in bound]}
    return raw, summary


def _slot_summary(entry):
    kinds = Counter(expression.kind_of(cue) for cue in entry["blinks"])
    held = entry["coverage"].get("expressions") or {}
    summary = {"slot": entry["slot"], "chara": entry["chara"], "blinks": kinds["blink"],
               "timerBlinks": kinds["timerBlink"], "expressions": kinds["expression"], "gaze": len(entry["gaze"]),
               "trimmed": len(entry["trimmed"]), "unmappedExpressions": sum((held.get("unmapped") or {}).values()),
               **{key: entry[key] for key in ("skipped", "failed") if key in entry}}
    if "lanes" in entry:
        lanes = entry["lanes"]
        summary["clips"] = {kind: lane["clips"] for kind, lane in lanes.items()}
        summary["copies"] = {kind: lane["copies"] for kind, lane in lanes.items()}
        causes = {kind: lane["trimCause"] for kind, lane in lanes.items() if "trimCause" in lane}
        if causes:
            summary["trimCauses"] = causes
    return summary


# ---------------------------------------------------------------------------------------------------------- gate

def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _curve_keys(curve):
    from webtools.core import sifac_native_eye_binding as eyes

    return [(_f32(key["time"]), _f32(key["value"])) for key in eyes._mix_curve([tuple(point) for point in curve])]


_TIMING = {"easeIn": "m_EaseInDuration", "easeOut": "m_EaseOutDuration", "blendIn": "m_BlendInDuration",
           "blendOut": "m_BlendOutDuration", "clipIn": "m_ClipIn", "timeScale": "m_TimeScale"}
_DEFAULT_TIMING = {"easeIn": 0., "easeOut": 0., "blendIn": -1., "blendOut": -1., "clipIn": 0., "timeScale": 1.}


def readback(raw, slots):
    """(a) Findings of the face lanes of a Timeline against the recorded cues (empty when they match)."""
    import UnityPy

    findings = []
    env = UnityPy.load(raw)
    objects = _objects(env)
    for entry in slots:
        if "lanes" not in entry:
            continue
        lanes = _lanes(raw, "readback", entry["slot"])
        for kind, cues in (("eyes", entry["blinks"]), ("gaze", entry["gaze"])):
            where = f"Member{entry['slot']} {kind}"
            tree = objects[_path_id(lanes[kind]["id"])].read_typetree()
            if tree.get("m_Muted"):
                findings.append(f"{where}: lane is muted")
            clips = tree["m_Clips"]
            lane = entry["lanes"][kind]
            copies = lane.get("copyIds", [])
            if len(clips) != lane["clips"] + len(copies) or len(copies) != lane.get("copies", 0):
                findings.append(f"{where}: {len(clips)} clips, not the {lane['clips']} template clips and "
                                f"{len(copies)} copies")
                continue
            if copies:
                first = objects[clips[0]["m_Asset"]["m_PathID"]].read_typetree()
                tail = [clip["m_Asset"]["m_PathID"] for clip in clips[lane["clips"]:]]
                kinds = [objects[path].read_typetree() if path in objects else {} for path in tail]
                if tail != copies or any(tree_.get("m_Script") != first["m_Script"]
                                         or tree_.get("m_Name") != first["m_Name"] for tree_ in kinds):
                    findings.append(f"{where}: the lane's tail clips are not its recorded copies of its own clip")
                    continue
            if sum(1 for clip in clips if clip["m_Duration"] > 0) != len(cues) or len(clips) < len(cues):
                findings.append(f"{where}: {len(clips)} clips, {len(cues)} cues")
                continue
            for position, clip in enumerate(clips):
                playable = objects[clip["m_Asset"]["m_PathID"]].read_typetree()
                weight_field = "weight" if kind == "eyes" else "weightForDirection"
                if position >= len(cues):
                    if clip["m_Duration"] != 0 or clip["m_Start"] != 0 or playable[weight_field] != 0:
                        findings.append(f"{where} clip {position}: spare clip is not zero-length with weight 0")
                    continue
                cue = cues[position]
                expected = {"m_Start": float(cue["start"]), "m_Duration": float(cue["stop"] - cue["start"])}
                timing = dict(_DEFAULT_TIMING)
                if kind == "eyes":
                    timing["blendIn"] = cue["stop"] - cue["start"]
                    values = {"index": cue.get("index", 1), "weight": _f32(cue["weight"])}
                    curves = {"m_MixInCurve": ("m_BlendInCurveMode", cue["curve"])}
                else:
                    timing.update(cue.get("timing", {}))
                    values = {"target": cue["target"], "weightForDirection": _f32(cue.get("weightForDirection", 1.))}
                    curves = {native: (mode, cue[field]) for field, native, mode in
                              (("mixInCurve", "m_MixInCurve", "m_BlendInCurveMode"),
                               ("mixOutCurve", "m_MixOutCurve", "m_BlendOutCurveMode")) if field in cue}
                expected.update({_TIMING[key]: float(value) for key, value in timing.items()})
                wrong = [key for key, value in expected.items() if clip[key] != value]
                wrong += [key for key, value in values.items() if playable[key] != value]
                for native, (mode, curve) in curves.items():
                    keys = [(key["time"], key["value"]) for key in clip[native]["m_Curve"]]
                    if clip[mode] != 1 or keys != _curve_keys(curve):
                        wrong.append(native)
                if wrong:
                    findings.append(f"{where} clip {position}: {wrong}")
    return findings


def f0_findings(raw, slots, formation):
    """(d) Every Member Eye lane outside the bound slots and every mouth lane that is not a formation slot's unmuted
    lip lane plays no clip."""
    bound = {entry["slot"] for entry in slots if "lanes" in entry}
    findings = []
    for kind, slot, path_id, muted, playing in member_lanes(raw, "f0"):
        if not playing:
            continue
        if kind == "eyes" and (slot not in bound or muted):
            findings.append(f"Member{slot} eye lane {path_id} plays {playing} donor clips")
        elif kind == "mouth" and (muted or slot not in formation):
            findings.append(f"Member{slot} mouth lane {path_id} ({'muted' if muted else 'unmuted'}) plays {playing} "
                            "donor clips")
    return findings


def _anchored(frame, points):
    return any(abs(frame - point) <= FRAME_TOLERANCE for point in points)


def anchoring(entry, timeline, presets, morph, *, lead, duration, options, layers=None, face_map=None):
    """(c) Findings of one slot's recorded cues against its source events (empty when every cue is anchored)."""
    from webtools.core import sifac_native_eye_binding as eyes

    findings = []
    lead_s = lead / 1000
    frame = lambda seconds: (seconds - lead_s) * FPS  # noqa: E731
    events = timeline["events"]
    blinks = {row["sourceFrame"]: row for row in events if row["opcode"] == 10
              and any(component["facialId"] == 100 for component in presets[row["values"]["presetId"]])}
    rows = {row["index"]: row for row in events if row["opcode"] == 10}
    carriers = expression.carriers(face_map, entry["chara"]) if face_map else {}
    morph_seconds = morph["endFrame"] / morph["fps"] if morph else 0.
    for position, cue in enumerate(entry["blinks"]):
        start = frame(cue["start"])
        if not cue["stop"] > cue["start"] or cue["stop"] > duration + TIME_TOLERANCE:
            findings.append(f"eye {position}: span {cue['start']}..{cue['stop']} outside the soundtrack")
        if "sourceFacialId" in cue:
            row = rows.get(cue["sourceEvent"])
            component = cue["sourceFacialId"] - 1000
            if row is None or abs(start - row["sourceFrame"]) > FRAME_TOLERANCE:
                findings.append(f"expression {position}: start frame {start} is not on its op 10 row")
                continue
            if not any(item["facialId"] == component for item in presets[row["values"]["presetId"]]):
                findings.append(f"expression {position}: op 10 row {row['index']} has no layer {cue['sourceFacialId']}")
            carrier = carriers.get(component)
            if carrier is None or cue["index"] != carrier["index"]:
                findings.append(f"expression {position}: index {cue['index']} is not the carrier of "
                                f"{cue['sourceFacialId']}")
            fade = 0. if layers and layers[cue["sourceFacialId"]]["flags"] & 4 else row["values"]["transitionOut"]
            limit = max(0., row["sourceDuration"] - expression.END_ADVANCE_FRAMES) + max(0., fade)
            if frame(cue["stop"]) - row["sourceFrame"] > max(limit, 0.) + FRAME_TOLERANCE and not (
                    abs(cue["stop"] - duration) <= TIME_TOLERANCE):
                findings.append(f"expression {position}: ends after its row's early end and fade-out")
            continue
        if "facialId" in cue:
            dt = options["timerBlinks"]["dtPerFrame"] if options["timerBlinks"] else None
            if (dt is None or abs(start - round(start)) > FRAME_TOLERANCE
                    or start < options["timerBlinks"]["enableFrame"] - FRAME_TOLERANCE):
                findings.append(f"timer blink {position}: start frame {start} is not a timer frame")
            elif cue["stop"] - cue["start"] > morph_seconds / eyes.BLINK_TIMER_RATE / dt + TIME_TOLERANCE:
                findings.append(f"timer blink {position}: longer than the timer blink morph")
            continue
        row = blinks.get(round(start))
        if row is None or abs(start - row["sourceFrame"]) > FRAME_TOLERANCE:
            findings.append(f"blink {position}: start frame {start} is on no op 10 ordinary blink")
        elif cue["stop"] - cue["start"] > morph_seconds / row["values"]["playbackRate"] + TIME_TOLERANCE:
            findings.append(f"blink {position}: longer than its op 10 morph")
    looks = {row["index"]: row for row in events if row["opcode"] == 21}
    points = set()
    for row in events:
        if row["opcode"] in (21, 22):
            first = row["sourceFrame"]
            points.update((first, first + row["sourceDuration"],
                           first + row["sourceDuration"] - eyes.SOURCE_END_ADVANCE_FRAMES))
    directions = {**{key: (value,) for key, value in eyes._DIRECTIONS.items()}, **eyes._LOWER_DIAGONALS}
    members = (entry["coverage"].get("gaze", {}).get("memberTargets") or {})
    for position, cue in enumerate(entry["gaze"]):
        timing = {**_DEFAULT_TIMING, **cue.get("timing", {})}
        core = cue["stop"] - timing["easeOut"] - max(timing["blendOut"], 0.)
        if not _anchored(frame(cue["start"]), points):
            findings.append(f"gaze {position}: start frame {frame(cue['start'])} is on no op 21/22 boundary")
        if not (_anchored(frame(core), points) or abs(core - duration) <= TIME_TOLERANCE):
            findings.append(f"gaze {position}: core stop frame {frame(core)} is on no op 21/22 boundary")
        row = looks.get(cue["sourceEvent"])
        if row is None:
            findings.append(f"gaze {position}: source event {cue['sourceEvent']} is no op 21 command")
            continue
        values = row["values"]
        if values["lookType"] == 0:
            allowed = (21,)
        elif values["lookType"] == 2:
            allowed = directions.get(values["lookParamX"], ())
        elif values["lookType"] == 1:
            allowed = (members.get(str(values["lookTarget"])),)
        else:
            allowed = ()
        if cue["target"] not in allowed:
            findings.append(f"gaze {position}: target {cue['target']} is not what op 21 #{row['index']} names")
        if not row["sourceFrame"] - FRAME_TOLERANCE <= frame(cue["start"]):
            findings.append(f"gaze {position}: starts before its op 21 command")
    return findings


def recorded_copies(receipt):
    """{str(lane path id): [copy playable path ids]} of every grown face lane P7 recorded."""
    return {str(lane["pathId"]): lane["copyIds"] for entry in receipt["slots"]
            for lane in entry.get("lanes", {}).values() if lane.get("copyIds")}


def gate(timeline_raw, work, config, install=None):
    """G-FACE on the shipped Timeline: readback (a), re-derivation (b), anchoring (c), F0 (d), accounting (e) and,
    with ``install`` (P11's one install check run: {"ok": True, "faces": {lane: [ids]}, ...} or {"ok": False,
    "error": message}), the install check (f)."""
    work = Path(work)
    receipt = json.loads((work / "p7-face.json").read_text())
    spec = resolve(config)
    findings = []
    if spec["options"] != receipt["options"] or receipt.get("rule") != RULE:
        findings.append("the recorded face options or rule are not the config's")
    sources = receipt.get("sources") or {}
    for name, item in sources.get("files", {}).items():
        if sha256((work / "face" / name).read_bytes()).hexdigest() != item["sha256"]:
            findings.append(f"WORK/face/{name} differs from its recorded sha256")
    face_map = None
    if sources:
        face_map = expression.load_map()
        if face_map["sha256"] != sources.get("faceMap", {}).get("sha256"):
            findings.append("the committed face map is not the one P7 used")
    btlb = None
    if "charaBtlb" in receipt:
        btlb = (work / "src" / receipt["charaBtlb"]["name"]).read_bytes()
        if sha256(btlb).hexdigest() != receipt["charaBtlb"]["sha256"]:
            findings.append("the chara BTLB differs from its recorded sha256")
    options = receipt["options"]
    slots = []
    formation = {entry["slot"] for entry in receipt["slots"]}
    for entry in receipt["slots"]:
        summary = {"slot": entry["slot"], "chara": entry["chara"], **_slot_summary(entry)}
        if "lanes" not in entry:
            slots.append(summary)
            continue
        lead, duration = receipt["clock"]["scoreLeadMs"], receipt["clock"]["durationSeconds"]
        blink_raw, motions = _slot_sources(work / "face", sources, entry["chara"])
        eye, gaze, coverage, source = slot_cues(
            options, song=receipt["song"], slot=entry["slot"], chara=entry["chara"], cast=receipt["cast"],
            btlb=btlb, presets_raw=(work / "face" / "facial_preset_datas.bin").read_bytes(),
            layers_raw=(work / "face" / "facial_datas.bin").read_bytes(), blink_raw=blink_raw,
            lead=lead, duration=duration, face_map=face_map, motions=motions)
        eye, gaze, copies, trimmed, causes = fit(eye, gaze, entry["lanes"])
        gaze = sifac_gaze_lids.protect(eye, gaze)
        rederived = _canonical(_plain([eye, gaze, coverage, trimmed, copies, causes])) == _canonical(
            [entry["blinks"], entry["gaze"], entry["coverage"], entry["trimmed"],
             {kind: lane["copies"] for kind, lane in entry["lanes"].items()},
             {kind: lane["trimCause"] for kind, lane in entry["lanes"].items() if "trimCause" in lane}])
        if not rederived:
            findings.append(f"slot {entry['slot']}: the cues re-derived from the sources differ from the recorded ones")
        anchor = anchoring(entry, source["timeline"], source["presets"], source["morph"], lead=lead,
                           duration=duration, options=options, layers=source["layers"], face_map=face_map)
        findings += [f"slot {entry['slot']} {text}" for text in anchor]
        counts, wrong = accounting(entry)
        findings += wrong
        slots.append({**summary, "rederived": rederived, "anchoringFindings": len(anchor), "accounting": counts})
    read = readback(timeline_raw, receipt["slots"])
    f0 = f0_findings(timeline_raw, receipt["slots"], formation)
    findings += read + f0
    recorded = recorded_copies(receipt)
    result = {"gate": GATE, "profile": receipt["profile"], "options": options, "slots": slots,
              "readbackFindings": len(read), "f0Findings": len(f0), "frameTolerance": FRAME_TOLERANCE,
              "copies": {lane: len(ids) for lane, ids in recorded.items()}}
    if install is not None:
        if not install.get("ok"):
            findings.append(f"(f) the MV install check refuses the shipped Timeline: {install.get('error')}")
        elif install.get("faces") != recorded:
            findings.append(f"(f) the install check's face copies {install.get('faces')} are not the recorded "
                            f"copies {recorded}")
        result["installCheck"] = {key: install[key] for key in ("ok", "error", "faceCopies", "takes", "cameras")
                                  if key in install}
    result.update({"pass": not findings, "findings": findings[:50],
                   "statement": "The face lanes carry exactly the recorded cues, on the template clips and the "
                                "recorded copies of the lanes' own clips (accepted by the MV install check), the cues "
                                "re-derive from the source bytes, every cue edge lies on its source event's 60 Hz "
                                "frame (or the soundtrack end), no template eye or lip clip plays, and every source "
                                "eye row and gaze cue is accounted for."})
    return result


# -------------------------------------------------------------------------------------------------------- ledger

def ledger(receipt, song, rows, enumerated, donors, btlb):
    """P12 hook: (rows, enumerated, donors) with the face rows."""
    from sifac_port_ledger import row
    from webtools.core import sifac_native_face as face

    options = receipt["options"]
    added = set()
    if "charaBtlb" in receipt:
        name = receipt["charaBtlb"]["name"]
        record = next(entry["record"] for entry in rows
                      if entry["kind"] == "timeline.chara" and entry["record"].rsplit("/", 1)[-1] == name)
        rows = [entry for entry in rows if entry["record"] != record]
        on = [key for key in OPTION_KEYS if options[key]]
        rows.append(row(record, "timeline.chara", "approximated", handler="sifac_port_face (P7 face step)",
                        reason=f"Face profile {receipt['profile']} (options {on}): ordinary and timer blinks, op 10 eye "
                               "expressions on their SIFAS carriers and gaze per slot (rows below); brow and mouth "
                               "layers and op 17 have no SIFAS carrier; not device-checked.",
                        target={str(entry["slot"]): _slot_summary(entry) for entry in receipt["slots"]}))
    for entry in receipt["slots"]:
        prefix = f"song:{song}/slot{entry['slot']}/face"
        if "failed" in entry:
            added.add(prefix)
            rows.append(row(prefix, "face.slot", "approximated", handler="sifac_port_face.SLOT_FALLBACK",
                            reason=f"No face cue on this slot ({SLOT_FALLBACK}): {entry['failed']}"))
            continue
        if btlb is None or "lanes" not in entry and "skipped" not in entry:
            continue
        timeline = face.read_performer_timeline(btlb, performer_id=entry["chara"])
        counts = Counter(event["opcode"] for event in timeline["events"])
        coverage = entry["coverage"]
        for opcode, count in sorted(counts.items()):
            identity = f"{prefix}/op{opcode}"
            added.add(identity)
            rows.append(_op_row(row, identity, opcode, count, options, coverage, entry))
        for role, count in (coverage.get("otherLayerRows") or {}).items():
            identity = f"{prefix}/op10/{role}"
            added.add(identity)
            reason = {"brow": "SIFAS has no brow lane or verified brow eye clip (Eye 14-17 brow motion is unchecked)",
                      "mouth": "the member's MemberLipSyncTrack carries the lyric phonemes (sifac_port_lips); op 10 "
                               "mouth layers (1000-1011, 1051, 1300-1303) have no second mouth carrier",
                      "other": "no SIFAS facial carrier for these layers"}[role]
            rows.append(row(identity, f"face.op10.{role}", "dropped",
                            reason=f"{count} op 10 rows carry {role} layers: {reason}."))
        for item in lane_rows(row, prefix, entry):
            added.add(item["record"])
            rows.append(item)
        held = coverage.get("expressions") or {}
        if held.get("standIn"):
            identity = f"{prefix}/standIn"
            added.add(identity)
            rows.append(row(identity, "face.standIn", "approximated", handler="data/sifac_face_map.json ifStandIn",
                            reason=f"SIFAC chara {entry['chara']} has no SIFAS member: its eye expressions use the "
                                   "map's stand-in carriers (projection onto the chara's own blink), not a SIFAS "
                                   "member's verified clips."))
    f0 = receipt.get("f0") or {}
    identity = f"song:{song}/face/f0"
    added.add(identity)
    rows.append(row(identity, "face.f0", "converted", handler="sifac_port_face.zero_lanes",
                    target={"tracks": len(f0.get("tracks", ())), "zeroedClips": f0.get("zeroedClips", 0)}))
    enumerated = sorted(set(enumerated) | added)
    bound = {f"/{lane['label']}" for entry in receipt["slots"] for lane in entry.get("lanes", {}).values()}
    lost = bound - {item["track"] for item in donors}
    if lost:
        raise FaceError(f"the shipped Timeline has no donor rows for the face lanes {sorted(lost)}")
    return rows, enumerated, donors


def lane_rows(row, prefix, entry):
    """P12 rows of a bound slot's lanes: face.grow (always, with the copies per lane) and face.trim (only when a lane
    could not grow, with the cause)."""
    found = []
    if "lanes" not in entry:
        return found
    lanes = entry["lanes"]
    grown = {kind: {"template": lane["clips"], "copies": lane["copies"]} for kind, lane in lanes.items()}
    found.append(row(f"{prefix}/grow", "face.grow", "converted",
                     handler="sifac_port_face.grow_lanes / mv_studio_native_assets._face_copies",
                     reason=f"Eye and Gaze lanes {', '.join(lane['label'] for lane in lanes.values())}: "
                            f"{sum(lane['copies'] for lane in lanes.values())} clips added as byte copies of the lane's "
                            "own first clip (its MemberEyeClip / MemberGazeClip playable; only index/weight or "
                            "target/weightForDirection and the clip timing are set per cue). "
                            f"Cues trimmed after fitting both lanes: {len(entry['trimmed'])}. "
                            "That SIFAS plays an Eye or Gaze lane grown past its template clip count "
                            "is a device-check item.",
                     target=grown))
    if entry["trimmed"]:
        causes = {kind: lane["trimCause"] for kind, lane in lanes.items() if "trimCause" in lane}
        found.append(row(f"{prefix}/trim", "face.trim", "approximated",
                         handler="sifac_port_expression.trim_eye/trim_gaze",
                         reason=f"{len(entry['trimmed'])} cues over the template lanes' clip counts "
                                f"{ {kind: lane['clips'] for kind, lane in lanes.items()} } were dropped "
                                f"({expression.TRIM_RULE}) because the lane could not grow: {causes}.",
                         target={"dropped": dict(Counter(item["kind"] for item in entry["trimmed"])),
                                 "causes": causes}))
    return found


def _op_row(row, identity, opcode, count, options, coverage, entry):
    kind = f"face.op{opcode}"
    if opcode == 10:
        blinks, held = coverage.get("blinks"), coverage.get("expressions")
        if blinks is None and held is None:
            return row(identity, kind, "deferred", adapter="face options 'blinks' / 'expressions'",
                       reason=f"{count} op 10 rows; the face profile binds none of them.")
        # The text states what the shipped Eye lane plays (after the merge and the trim), then the derivation.
        lane = Counter(expression.kind_of(cue) for cue in entry["blinks"])
        trimmed = Counter(item["kind"] for item in entry.get("trimmed", ()))
        merged = entry.get("accounting", {}).get("mergedAway", 0)
        ids = dict(sorted(Counter(f"{cue['sourceFacialId']}->{cue['index']}" for cue in entry["blinks"]
                                  if expression.kind_of(cue) == "expression").items()))
        text = []
        if blinks is not None:
            text.append(f"{lane['blink']} ordinary blinks on Eye index 1 with the source blink curve (of "
                        f"{blinks['boundBlinkCommands']} bound: {merged} merged into timer blinks, "
                        f"{trimmed['blink']} trimmed because the lane could not grow; "
                        f"{blinks['unsupportedBlinkCommands']} unsupported envelopes not bound)")
        if held is not None:
            text.append(f"{lane['expression']} eye expressions on their carriers {ids} (of "
                        f"{held['boundExpressions']} bound: {trimmed['expression']} trimmed because the lane could not "
                        f"grow; unmapped {held['unmapped']} ids {held['unmappedIds']}, {held['extraEyeComponents']} "
                        f"extra eye components, {held['sameIdCuts']} same-id cuts)")
        eye_lane = (entry.get("lanes") or {}).get("eyes") or {}
        if eye_lane:
            text.append(f"the Eye lane holds {eye_lane['clips']} template clips and {eye_lane['copies']} copies of its "
                        "own clip (GROW_RULE)")
        on_lane = {"blinks": lane["blink"], "expressions": lane["expression"], "expressionIds": ids,
                   "mergedAway": merged, "trimmed": {key: trimmed[key] for key in ("blink", "expression")},
                   **({"laneClips": eye_lane["clips"], "laneCopies": eye_lane["copies"]} if eye_lane else {})}
        return row(identity, kind, "approximated", handler="sifac_native_eye_binding.blink_cues + "
                   "sifac_port_expression.expression_cues",
                   reason=f"{count} op 10 rows: " + "; ".join(text) + ". Lid in proportion to weight, projected "
                          "partial-lid weights and the envelope are not device-checked.",
                   target={"blinks": blinks, "expressions": held, "onLane": on_lane})
    if opcode == 20:
        if options["timerBlinks"]:
            return row(identity, kind, "approximated", handler="sifac_native_eye_binding.timer_blink_cues",
                       reason=f"{count} op 20 windows turn the synthesized SIFAC blink timer off (dt and enable "
                              "frame are port choices, not device-checked).", target=coverage.get("timerBlinks"))
        return row(identity, kind, "dropped", reason=f"{count} op 20 windows only gate the SIFAC blink timer, which "
                                                     "the face options leave off.")
    if opcode in (21, 22):
        gaze = coverage.get("gaze")
        if gaze is None or opcode == 22 and not (options["gazeWeights"] or options["gazeSpeed"]):
            return row(identity, kind, "deferred",
                       adapter=f"face option '{'gaze' if opcode == 21 else 'gazeWeights'}'",
                       reason=f"{count} op {opcode} rows; the face option is off.")
        uses = [text for flag, text in (("gazeWeights", "strengths as weightForDirection, values over 100 clipped to "
                                         "1.0 (D10)"), ("gazeSpeed", "speed codes as Timeline eases"))
                if options[flag]]
        what = "op 21 gaze commands bound to Gaze targets" if opcode == 21 else f"op 22 {' and '.join(uses)}"
        return row(identity, kind, "approximated", handler="sifac_native_eye_binding.gaze_cues",
                   reason=f"{count} {what}; direction order, weight response and 60 Hz easing are not device-checked.",
                   target=gaze)
    if opcode == 17:
        return row(identity, kind, "deferred", adapter="face map: no SIFAS carrier for the teary layer 1400",
                   reason=f"{count} op 17 rows (looping teary-eye layer, playbackRate only); SIFAS has no teary eye "
                          "clip in the map, so it is not bound.")
    if opcode == 49:
        return row(identity, kind, "unread", reason=f"{count} op 49 rows (eye configuration, 14 floats); their "
                                                    "consumer is not traced and no face option uses them.")
    return row(identity, kind, "unread", reason=f"{count} op {opcode} rows; no face reader consumes this opcode.")
