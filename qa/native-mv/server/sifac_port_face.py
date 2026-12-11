"""sifac_port_face: the D10 eye / gaze / blink step of a SIFAC base port (port_song P7; opt-in, every option off).

Decisions D10 (ga) and D23 (na). The step binds the song's own chara BTLB eye, gaze and blink commands to the SIFAS
Member<k> Eye and Gaze lanes of the P7 Timeline, one slot k per formation slot (solo: slot 1), with the ModTools
readers and binders (webtools.core sifac_native_face / sifac_native_eye_binding, lineage 571e5e1 or later):

  blinks              authored op 10 ordinary blinks (facial 100) -> Eye index 1 (Close), blink_cues
  timerBlinks         the SIFAC automatic blink timer, timer_blink_cues, merged with the authored ones
                      (merge_blink_cues). Needs {"dtPerFrame": units per 60 Hz frame, "enableFrame": source frame};
                      the seed is song * 100 + chara (only the draw distribution is the source's)
  gaze                op 21 camera and fixed directions -> Gaze targets 21 / 31-36, gaze_cues
  gazeWeights         op 22 strength as weightForDirection, values over 100 clipped to 1.0 (D10)
  gazeMemberTargets   op 21 lookType 1 -> MemberN, through the cast with formation slot k = Member<k>
                      (cast_look_targets; the slot = MemberN premise is a device-check item)
  gazeLowerDiagonals  directions 3 and 5 as a blend of two direction clips (D10)
  gazeSpeed           the source exponential gaze smoothing as Timeline eases and crossfades
  gazeSourceTiming    the eboot's end slots and the 180 ms early ends

Every option defaults to off, and with every option off the step does nothing: port_song then reads, writes and
records exactly what it did before this step existed. The device-QA candidate turns them all on with the "qa" profile
(config {"face": {"profile": "qa"}}, or port_song --song ... --face-profile qa). The blink mix is the source one
(the lid closes in proportion to the clip weight, D23 (na)); "blinkMix" is not an option, and "sifas_threshold"
(proven wrong and removed from ModTools) is refused by name. No op 10 expression is mapped (D23 (na)).

Sources: the song's chara BTLB (P0 WORK/src), and from the research ZIP the common.pac (character_common.pac:
facial_preset_datas.bin, facial_datas.bin) and the ordinary blink morph .../chr/cNN/motion/mot_NN_<name>_facial_100
_blink.bmarc of each slot's chara (<name> from the config's rest model). They are copied to WORK/face/ and hashed.
Clock: the score lead (P6 scoreLeadMs, checked against the score) and the soundtrack duration (P6).

The cues go into the template lane's own clips (ModTools patch_timeline; unused clips become zero-length with weight
0). A lane with fewer clips than cues is refused: no clip is added, because Elichika's MV install check
(mv_studio_native_assets._validate_timeline / _camera_copies) accepts new Timeline objects only as camera copies, so a
pack with added eye or gaze clips cannot be installed (song 0580 with gazeWeights: 38-44 gaze cues, 34 clips). Only
the face lanes and their playables may change (checked). With blinks and timer blinks off and gaze on, the slot's Eye
lane is emptied (patch_timeline binds both lanes): no donor blink is left playing.

Gate G-FACE (P11, on the Timeline the pack ships). The step's outputs follow the source events frame-exactly:
  (a) readback: each bound slot's Eye and Gaze lane is unmuted; clip i of the lane carries cue i (m_Start and
      m_Duration equal to the cue's start and stop - start; timing, playable values and mix curves as written);
      every other clip is zero-length with weight 0; the clip count with a length equals the cue count
  (b) re-derivation: the cues recomputed from the WORK sources and the recorded options equal the recorded cues
  (c) anchoring, in 60 Hz source frames from the score lead (tolerance 1e-6 frame): an authored blink starts on its
      op 10 frame and lasts at most its morph length; a timer blink starts on a whole frame at or after enableFrame;
      a gaze clip starts on an op 21 / op 22 start, end or early end (end - 10.8) and its stop without the ease-out
      and blend-out lies on one too or at the soundtrack end; its target is the one its op 21 command names
"""

from hashlib import sha256
import inspect
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import zipfile

SCHEMA = "sifac-port-face/1"
GATE = "G-FACE"
OPTION_KEYS = ("blinks", "timerBlinks", "gaze", "gazeWeights", "gazeMemberTargets", "gazeLowerDiagonals",
               "gazeSpeed", "gazeSourceTiming")
GAZE_SUBOPTIONS = ("gazeWeights", "gazeMemberTargets", "gazeLowerDiagonals", "gazeSpeed", "gazeSourceTiming")
DEFAULTS = {key: False for key in OPTION_KEYS}
# The device-QA candidate (D10 ga): every option on. The timer runs one unit per 60 Hz frame from source frame 0, the
# only unit under which the eboot's layer playback, fades and the 60 Hz facial data agree (research 1211j; R13: one
# stage update per vsync); both are device-check items, not facts.
PROFILES = {"off": {}, "qa": {"blinks": True, "timerBlinks": {"dtPerFrame": 1, "enableFrame": 0}, "gaze": True,
                              "gazeWeights": True, "gazeMemberTargets": True, "gazeLowerDiagonals": True,
                              "gazeSpeed": True, "gazeSourceTiming": True}}
FACE_KEYS = ("profile", "options", "researchZip")
SEED_RULE = "song * 100 + chara"
FPS = 60
FRAME_TOLERANCE = 1e-6
TIME_TOLERANCE = 1e-9
COMMON_PAC = re.compile(r"(?:\A|/)sifac_input/common/common\.pac\Z")
BLINK = re.compile(r"(?:\A|/)chr/c(\d\d)/motion/mot_(\d\d)_([a-z]+)_facial_100_blink\.bmarc\Z")
MAX_COMMON_BYTES = 64 << 20
MAX_BLINK_BYTES = 1 << 20
MEMBER = "/EntryPoint/Live/Members/Member{}"
TRACK_CLASSES = {"eyes": "MemberEyeTrack", "gaze": "MemberGazeTrack"}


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
    """The face spec of a port config, or None when every face option is off (the step then does nothing)."""
    face = config.get("face")
    if face is None:
        return None
    check(isinstance(face, dict), "config 'face' must be an object")
    if "blinkMix" in face or isinstance(face.get("options"), dict) and "blinkMix" in face["options"]:
        raise FaceError("blinkMix is not a face option: the blink mix is the source one (D23); the 'sifas_threshold' "
                        "mix was proven wrong and removed")
    unknown = sorted(set(face) - set(FACE_KEYS))
    check(not unknown, f"unknown face config keys {unknown}; allowed: {list(FACE_KEYS)}")
    profile = face.get("profile", "off")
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
    if not any(options.values()):
        return None
    research = face.get("researchZip") or ((config.get("inputs") or {}).get("intake") or {}).get("researchZip")
    check(isinstance(research, str) and research, "the face step needs the research ZIP (face.researchZip, or the "
                                                   "derived config's inputs.intake.researchZip)")
    return {"schema": SCHEMA, "profile": profile, "options": options, "researchZip": research, "seed": SEED_RULE,
            "blinkMix": "source"}


def profile_config(config, profile):
    """port_song --face-profile: the config with that profile ("off" adds nothing, so the config is unchanged)."""
    check(profile in PROFILES, f"unknown face profile {profile!r}")
    if profile == "off":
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
              for name in ("dt_per_frame", "enable_frame", "seed")),
          "ModTools timer_blink_cues must take dt_per_frame, enable_frame and seed without defaults")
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
    """Copy the face sources out of the research ZIP into dest (WORK/face): {name: {member, sha256, bytes}}."""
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
        lost = sorted(set(wanted) - set(blinks))
        check(not lost, f"the research ZIP has no ordinary blink morph for charas {lost}")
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
    return {"commonPac": {"member": common[0], "sha256": sha256(common_raw).hexdigest(), "bytes": len(common_raw)},
            "files": files, "blinks": {str(chara): blinks[chara].rsplit("/", 1)[-1] for chara in sorted(blinks)}}


def chara_btlb(config, song, entries):
    """The song's own chara BTLB name (P0 src): exactly one scene_chara_<song>_00.btlb entry."""
    name = f"scene_chara_{song}_00.btlb"
    found = [entry for entry in entries if entry.rsplit("/", 1)[-1] == name]
    check(len(found) == 1, f"the song PACs hold {len(found)} {name} entries; the face step needs exactly one")
    check(config.get("charaBtlb", name) == name, f"config charaBtlb {config.get('charaBtlb')!r} is not {name}")
    return name


# ---------------------------------------------------------------------------------------------------------- cues

def slot_cues(options, *, song, slot, chara, cast, btlb, presets_raw, layers_raw, blink_raw, lead, duration):
    """(blinks, gaze, coverage, source) of one formation slot from the source bytes and the options; source holds
    the read performer timeline, presets and blink morph."""
    from webtools.core import sifac_native_eye_binding as eyes
    from webtools.core import sifac_native_face as face

    timeline = face.read_performer_timeline(btlb, performer_id=chara)
    presets = face.read_presets(presets_raw)
    animation, = _arc(blink_raw[8:]).values()
    morph = face.read_morph_animation(animation)
    coverage, authored, timer = {}, [], []
    if options["blinks"]:
        authored, coverage["blinks"] = eyes.blink_cues(timeline, presets, morph, audio_lead=lead, duration=duration)
    if options["timerBlinks"]:
        layers = face.read_facial_layers(layers_raw)
        timer, coverage["timerBlinks"] = eyes.timer_blink_cues(
            timeline, presets, layers, morph, audio_lead=lead, duration=duration,
            dt_per_frame=options["timerBlinks"]["dtPerFrame"], enable_frame=options["timerBlinks"]["enableFrame"],
            seed=seed(song, chara))
        blinks = eyes.merge_blink_cues(authored, timer)
    else:
        blinks = authored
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
    coverage["mergedBlinks"] = len(blinks)
    coverage["authoredBlinks"], coverage["timerBlinkCues"] = len(authored), len(timer)
    return blinks, gaze, coverage, {"timeline": timeline, "presets": presets, "morph": morph}


def seed(song, chara):
    return int(song) * 100 + int(chara)


def _plain(value):
    """JSON form of a cue list (tuples become lists), for recording and comparing."""
    return json.loads(json.dumps(value))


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


def _untouched(before, after, allowed):
    """The same objects, and every object outside `allowed` keeps its bytes."""
    import UnityPy

    old, new = _objects(UnityPy.load(before)), _objects(UnityPy.load(after))
    check(set(new) == set(old), "the face step added or removed Timeline objects")
    changed = sorted(key for key in old if key not in allowed and old[key].get_raw_data() != new[key].get_raw_data())
    check(not changed, f"the face step changed unrelated Timeline objects {changed[:5]}")


def apply(run, raw, spec, score):
    """P7 hook: (patched Timeline bytes, P7 result summary); writes WORK/face/ and WORK/p7-face.json.

    score: the song score SCD P0 chose (WORK/src), for the lead check."""
    from webtools.core import sifac_native_eye_binding as eyes

    config = run.config
    song = config["song"]
    modtools = require_modtools(config["tools"]["modtools"])
    p0, p2, p6 = run.state["P0"], run.state["P2"], run.state["P6"]
    cast = list(p0["music"]["slots"])
    slots = [(position, cast[position - 1]) for position, _, _ in p2["roster"]]
    index = json.loads(run.path("src-index.json").read_text())
    btlb_name = chara_btlb(config, song, index["entries"])
    btlb = run.path("src", btlb_name).read_bytes()
    lead, duration = clock(run.state["P6"], score)
    sources = collect_sources(config, spec, sorted({chara for _, chara in slots}), run.path("face"))
    options = spec["options"]
    name = f"p7-{song}"
    bound, needs = [], {}
    for slot, chara in slots:
        blinks, gaze, coverage, _ = slot_cues(
            options, song=song, slot=slot, chara=chara, cast=cast, btlb=btlb,
            presets_raw=run.path("face", "facial_preset_datas.bin").read_bytes(),
            layers_raw=run.path("face", "facial_datas.bin").read_bytes(),
            blink_raw=run.path("face", sources["blinks"][str(chara)]).read_bytes(), lead=lead, duration=duration)
        entry = {"slot": slot, "chara": chara, "seed": seed(song, chara) if options["timerBlinks"] else None,
                 "blinks": _plain(blinks), "gaze": _plain(gaze), "coverage": coverage}
        if not blinks and not gaze:
            entry["skipped"] = "no cue for this slot"
            bound.append(entry)
            continue
        lanes = _lanes(raw, name, slot)
        entry["lanes"] = {kind: {"label": lane["label"], "pathId": _path_id(lane["id"]), "clips": len(lane["events"])}
                          for kind, lane in lanes.items()}
        for kind, cues in (("eyes", blinks), ("gaze", gaze)):
            check(len(cues) <= len(lanes[kind]["events"]),
                  f"{song}: Member{slot} {kind}: {len(cues)} cues, the template lane has {len(lanes[kind]['events'])} "
                  f"clips (options {[key for key in OPTION_KEYS if options[key]]}). Clips are not added: Elichika's MV "
                  "install check accepts new Timeline objects only as camera copies. Turn an option off for this song "
                  "or extend that check first.")
            needs[_path_id(lanes[kind]["id"])] = len(cues)
        bound.append(entry)
    check(needs, f"{song}: the face options give no cue on any slot")
    before = raw
    raw = unmute_lanes(raw, needs)
    for entry in bound:
        if "lanes" in entry:
            raw = eyes.patch_timeline(raw, name, blinks=entry["blinks"], gaze=entry["gaze"], member_slot=entry["slot"])
    _untouched(before, raw, set(needs) | _playables(before, needs) | _playables(raw, needs))
    findings = readback(raw, bound)
    check(not findings, f"{song}: the face lanes do not read back as written: {findings[:3]}")
    receipt = {"schema": SCHEMA, "song": song, "profile": spec["profile"], "options": options,
               "blinkMix": spec["blinkMix"], "seedRule": SEED_RULE, "modtools": modtools,
               "researchZip": spec["researchZip"], "sources": sources,
               "charaBtlb": {"name": btlb_name, "sha256": sha256(btlb).hexdigest()}, "cast": cast,
               "clock": {"scoreLeadMs": lead, "durationSeconds": duration}, "slots": bound,
               "inputSha256": sha256(before).hexdigest(), "sha256": sha256(raw).hexdigest()}
    run.path("p7-face.json").write_text(json.dumps(receipt, indent=1, ensure_ascii=False) + "\n")
    summary = {"profile": spec["profile"], "options": options, "receipt": "p7-face.json",
               "inputSha256": receipt["inputSha256"], "sha256": receipt["sha256"],
               "slots": [{"slot": entry["slot"], "chara": entry["chara"], "blinks": len(entry["blinks"]),
                          "gaze": len(entry["gaze"]), **({"skipped": entry["skipped"]} if "skipped" in entry else {}),
                          **({"clips": {kind: lane["clips"] for kind, lane in entry["lanes"].items()}}
                             if "lanes" in entry else {})} for entry in bound]}
    return raw, summary


def clock(p6, score):
    """(score lead ms, soundtrack seconds): P6's, with the lead checked against the song score."""
    from webtools.core import sifac_stage_program

    lead = p6["scoreLeadMs"]
    scored, _ = sifac_stage_program.score_clock(Path(score))
    check(type(lead) is int and scored == lead, f"P6 score lead {lead!r} differs from the score's {scored!r}")
    return lead, p6["durationSeconds"]


def _playables(raw, tracks):
    import UnityPy

    objects = _objects(UnityPy.load(raw))
    found = set()
    for track in tracks:
        for clip in objects[track].read_typetree()["m_Clips"]:
            found.add(clip["m_Asset"]["m_PathID"])
    return found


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


def _anchored(frame, points):
    return any(abs(frame - point) <= FRAME_TOLERANCE for point in points)


def anchoring(entry, timeline, presets, morph, *, lead, duration, options):
    """(c) Findings of one slot's recorded cues against its source events (empty when every cue is anchored)."""
    from webtools.core import sifac_native_eye_binding as eyes

    findings = []
    lead_s = lead / 1000
    frame = lambda seconds: (seconds - lead_s) * FPS  # noqa: E731
    events = timeline["events"]
    blinks = {row["sourceFrame"]: row for row in events if row["opcode"] == 10
              and any(component["facialId"] == 100 for component in presets[row["values"]["presetId"]])}
    morph_seconds = morph["endFrame"] / morph["fps"]
    for position, cue in enumerate(entry["blinks"]):
        start = frame(cue["start"])
        if not cue["stop"] > cue["start"] or cue["stop"] > duration + TIME_TOLERANCE:
            findings.append(f"blink {position}: span {cue['start']}..{cue['stop']} outside the soundtrack")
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


def gate(timeline_raw, work, config):
    """G-FACE on the shipped Timeline: readback (a), re-derivation (b), anchoring (c)."""
    work = Path(work)
    receipt = json.loads((work / "p7-face.json").read_text())
    spec = resolve(config)
    findings = []
    if spec is None or spec["options"] != receipt["options"]:
        findings.append("the recorded face options are not the config's")
    for name, item in receipt["sources"]["files"].items():
        if sha256((work / "face" / name).read_bytes()).hexdigest() != item["sha256"]:
            findings.append(f"WORK/face/{name} differs from its recorded sha256")
    btlb = (work / "src" / receipt["charaBtlb"]["name"]).read_bytes()
    if sha256(btlb).hexdigest() != receipt["charaBtlb"]["sha256"]:
        findings.append("the chara BTLB differs from its recorded sha256")
    lead, duration = receipt["clock"]["scoreLeadMs"], receipt["clock"]["durationSeconds"]
    cast = receipt["cast"]
    options = receipt["options"]
    slots = []
    for entry in receipt["slots"]:
        blinks, gaze, coverage, source = slot_cues(
            options, song=receipt["song"], slot=entry["slot"], chara=entry["chara"], cast=cast,
            btlb=btlb, presets_raw=(work / "face" / "facial_preset_datas.bin").read_bytes(),
            layers_raw=(work / "face" / "facial_datas.bin").read_bytes(),
            blink_raw=(work / "face" / receipt["sources"]["blinks"][str(entry["chara"])]).read_bytes(),
            lead=lead, duration=duration)
        rederived = _canonical(_plain([blinks, gaze, coverage])) == _canonical([entry["blinks"], entry["gaze"],
                                                                                entry["coverage"]])
        if not rederived:
            findings.append(f"slot {entry['slot']}: the cues re-derived from the sources differ from the recorded ones")
        anchor = anchoring(entry, source["timeline"], source["presets"], source["morph"], lead=lead,
                           duration=duration, options=options)
        findings += [f"slot {entry['slot']} {text}" for text in anchor]
        slots.append({"slot": entry["slot"], "chara": entry["chara"], "blinks": len(entry["blinks"]),
                      "gaze": len(entry["gaze"]), "rederived": rederived, "anchoringFindings": len(anchor),
                      **({"skipped": entry["skipped"]} if "skipped" in entry else {})})
    read = readback(timeline_raw, receipt["slots"])
    findings += read
    return {"gate": GATE, "pass": not findings, "options": options, "slots": slots, "readbackFindings": len(read),
            "findings": findings[:50], "frameTolerance": FRAME_TOLERANCE,
            "statement": "The face lanes carry exactly the recorded cues, the cues re-derive from the source bytes, "
                         "and every cue edge lies on its source event's 60 Hz frame (or the soundtrack end)."}


# -------------------------------------------------------------------------------------------------------- ledger

def ledger(receipt, song, rows, enumerated, donors, btlb):
    """P12 hook: (rows, enumerated, donors) with the face rows. Only called when P7 bound face lanes."""
    from sifac_port_ledger import donor, row
    from webtools.core import sifac_native_face as face

    options = receipt["options"]
    name = receipt["charaBtlb"]["name"]
    record = next(entry["record"] for entry in rows
                  if entry["kind"] == "timeline.chara" and entry["record"].rsplit("/", 1)[-1] == name)
    rows = [entry for entry in rows if entry["record"] != record]
    on = [key for key in OPTION_KEYS if options[key]]
    rows.append(row(record, "timeline.chara", "approximated", handler="sifac_port_face (D10 face step)",
                    reason=f"D10 device-QA candidate (profile {receipt['profile']}, options {on}): ordinary blinks "
                           "and gaze per slot (rows below); op 10 expressions are not mapped (D23 na), and the "
                           "result is not device-checked.",
                    target={str(entry["slot"]): {"blinks": len(entry["blinks"]), "gaze": len(entry["gaze"])}
                            for entry in receipt["slots"]}))
    added = set()
    for entry in receipt["slots"]:
        timeline = face.read_performer_timeline(btlb, performer_id=entry["chara"])
        counts = {}
        for event in timeline["events"]:
            counts[event["opcode"]] = counts.get(event["opcode"], 0) + 1
        coverage = entry["coverage"]
        for opcode, count in sorted(counts.items()):
            identity = f"song:{song}/slot{entry['slot']}/face/op{opcode}"
            added.add(identity)
            rows.append(_op_row(row, identity, opcode, count, options, coverage))
    enumerated = sorted(set(enumerated) | added)
    bound = {f"/{lane['label']}" for entry in receipt["slots"] for lane in entry.get("lanes", {}).values()}
    kept = []
    for item in donors:
        if item["track"] in bound:
            kept.append(donor(item["track"], "keep", "SIFAC eye/gaze/blink cues of this slot (D10 face step, "
                                                     "device-QA candidate)."))
        else:
            kept.append(item)
    lost = bound - {item["track"] for item in donors}
    if lost:
        raise FaceError(f"the shipped Timeline has no donor rows for the face lanes {sorted(lost)}")
    return rows, enumerated, kept


def _op_row(row, identity, opcode, count, options, coverage):
    kind = f"face.op{opcode}"
    if opcode == 10:
        blinks = coverage.get("blinks")
        if blinks is None:
            return row(identity, kind, "deferred", adapter="D10 face option 'blinks'",
                       reason=f"{count} op 10 rows; the blink option is off and no op 10 expression is mapped (D23 na).")
        return row(identity, kind, "approximated", handler="sifac_native_eye_binding.blink_cues",
                   reason=f"{blinks['boundBlinkCommands']} of {count} op 10 rows are ordinary blinks bound to Eye "
                          "index 1 with the source blink curve (lid in proportion to weight, not device-checked); "
                          "the other op 10 expressions are not mapped (D23 na).", target=blinks)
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
                       adapter=f"D10 face option '{'gaze' if opcode == 21 else 'gazeWeights'}'",
                       reason=f"{count} op {opcode} rows; the face option is off.")
        uses = [text for flag, text in (("gazeWeights", "strengths as weightForDirection, values over 100 clipped to "
                                         "1.0 (D10)"), ("gazeSpeed", "speed codes as Timeline eases"))
                if options[flag]]
        what = "op 21 gaze commands bound to Gaze targets" if opcode == 21 else f"op 22 {' and '.join(uses)}"
        return row(identity, kind, "approximated", handler="sifac_native_eye_binding.gaze_cues",
                   reason=f"{count} {what}; direction order, weight response and 60 Hz easing are not device-checked.",
                   target=gaze)
    if opcode == 17:
        return row(identity, kind, "deferred", adapter="G9 face map: no verified SIFAS eye index for the teary layer 1400",
                   reason=f"{count} op 17 rows (looping teary-eye layer); not mapped by the D10 face step.")
    if opcode == 49:
        return row(identity, kind, "unread", reason=f"{count} op 49 rows (eye configuration, 14 floats); their "
                                                    "consumer is not traced and no face option uses them.")
    return row(identity, kind, "unread", reason=f"{count} op {opcode} rows; no face reader consumes this opcode.")
