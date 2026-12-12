"""sifac_port_expression: SIFAC op 10 eye expressions on the SIFAS Member<k> Eye lane (port_song P7 face step).

The chara BTLB op 10 rows play facial presets; a preset is a list of facial layers (facial_preset_datas.bin, the
layer id is the component id + 1000). sifac_port_face binds the ordinary blink 1100 with ModTools blink_cues; this
module binds every other EYE layer that has a SIFAS carrier in the committed map data/sifac_face_map.json (built
once by build_sifac_face_map.py from the 1211i research facial map): the member's MemberEyeClip index and weight
(1101 wide open -> 4, 1102/1104 -> 12, 1103/1105 -> 13, 1110-1115 -> 1 at the member's projected lid weight,
1120-1125 -> 5 likewise, 1050 -> 101 for Rin only, 1304/1305 -> 12/13 where the member has the motion).

EXPRESSION_RULE (per op 10 row whose preset holds an eye layer other than 1100):
  layer     the eye component with a carrier and the largest weight (ties: the lower id); the other eye components
            of the row are counted (extraEyeComponents), its brow and mouth components are counted by sifac_port_face
  checks    controlId 100 (or opt-in 99/101 approximations), playbackRate > 0, 0 < weight <= 1 and a
            positive duration (or opt-in release-only tail); any other row is counted unmapped with its reason
  timing    start on the row's 60 Hz frame (score lead + frame / 60); the end fires 180 ms early (eboot R9, ModTools
            SOURCE_END_ADVANCE_FRAMES = 10.8 frames), then the layer fades out over transitionOut frames (none for a
            layer with flag 0x4); fade-in over transitionIn frames (none with flag 0x8); one 60 Hz frame per timer
            unit (dt 1, the base profile's). Layers of different ids stack (the eboot keeps both); a later row of
            the SAME id cuts the earlier cue at its start (sameIdCuts). The cue stops at the soundtrack end
  curve     the mix-in curve is pose x envelope (the 8556785 held-eyelid model, generalized to every motion shape):
            pose = the member's SIFAC facial motion (chr/cNN/motion, sha256 from the map) played at the row's rate,
            holding its last key; envelope = quadratic ease-out attack over the fade-in, release
            attack(release start) x (1 - t)^2 over the fade-out. A pulse motion (its pose back at 0) ends there
  weight    clip weight = component weight x the member's carrier weight (clipped to 1)
Saint Snow (21, 22) have no SIFAS member: the map's stand-in carriers (projection onto the chara's own blink) are
used and flagged standIn. Not device-checked: shape equivalence of 1101-1103, 1110-1114, 1120-1124, 1050, 1304/1305
(listed in the map's "unproven"), the envelope shape (the viewer's, not traced in the eboot) and SIFAS's mix of
overlapping eye clips.

TRIM_RULE (the fallback of sifac_port_face.GROW_RULE: a lane normally grows by copies of its own clip until every
cue has one; only a lane that cannot grow (no clip to copy, over the MV install check's clips per lane, not a
/Member<k>/Eye or /Gaze track) keeps its clip count, and its cues over that count are dropped, never the song): eye
cues are dropped in this order until they fit: expression cues with clip weight <= 0.1 (shortest first), then timer
blinks (the most crowded first: the smallest gap from its start to the nearest other cue start), then authored
blinks (shortest first), then the other expression cues (shortest first); gaze cues the shortest first. Every
dropped cue is counted and P12 ledgers it with the cause.
"""

from bisect import bisect_right
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import zipfile

SCHEMA = "sifac-port-expression/1"
MAP_SCHEMA = "sifac-face-map/1"
FACE_MAP = Path(__file__).resolve().parent / "data" / "sifac_face_map.json"
FPS = 60
END_ADVANCE_FRAMES = 180 * FPS / 1000  # eboot R9: a character command ends 180 ms early
EYE_COMPONENTS = frozenset({50, 304, 305, *range(100, 126)})  # preset ids acting on the eyes (layers 1050, 1100-1125, ...)
ORDINARY_BLINK = 100
EYE_CONTROL = 100
LIGHT_WEIGHT = .1
MAX_MOTION_BYTES = 1 << 20
EXPRESSION_RULE = ("op 10 eye layers other than 1100 -> the member's SIFAS MemberEyeClip carrier (data/sifac_face_map"
                   ".json): largest-weight eye component, controlId 100, start on the row frame, end 180 ms early "
                   "then fade-out over transitionOut (flag 0x4: none), fade-in over transitionIn (flag 0x8: none), "
                   "dt 1 per 60 Hz frame, same-id rows cut, pose x quadratic envelope, weight = component x carrier")
TRIM_RULE = ("only on a lane that cannot grow (GROW_RULE fallback), over its clip count: drop eye cues with weight <= "
             "0.1 (shortest first), then timer blinks (most crowded first), then authored blinks (shortest first), "
             "then other expressions (shortest first); gaze cues shortest first")
RULE = f"{SCHEMA}: {EXPRESSION_RULE}; {TRIM_RULE}"


class ExpressionError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise ExpressionError(message)


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def load_map(path=FACE_MAP):
    document = json.loads(Path(path).read_text())
    check(document.get("schema") == MAP_SCHEMA, f"{path} is not a {MAP_SCHEMA} document")
    body = {key: value for key, value in document.items() if key != "sha256"}
    check(sha256(_canonical(body).encode()).hexdigest() == document.get("sha256"),
          f"{path} does not match its own sha256")
    return document


def carriers(face_map, chara):
    """{preset component id: carrier} of one SIFAC chara (every eye id with a carrier but the ordinary blink)."""
    member = face_map["members"].get(str(chara))
    check(member is not None, f"the face map has no SIFAC chara {chara}")
    return {int(key) - 1000: entry for key, entry in member["eye"].items() if int(key) != 1000 + ORDINARY_BLINK}


def blink_layers(face_map, chara):
    """The timer blink layers of a chara with a carrier: {1100: 1, 1304: index, 1305: index} where mapped."""
    member = face_map["members"][str(chara)]["eye"]
    return {1100: 1, **{int(key): member[key]["index"] for key in ("1304", "1305") if key in member}}


# ------------------------------------------------------------------------------------------------------- sources

def collect_motions(archive_path, face_map, charas, dest):
    """Copy every mapped facial motion of `charas` out of the research ZIP into dest, checked against the map's
    sha256. Returns (files {leaf: {member, sha256, bytes}}, motions {str(chara): {component id: leaf}}, missing
    ["chara:file"]): a motion the ZIP lacks leaves its id without a carrier (counted noCarrier); a motion whose bytes
    differ from the map's refuses (another research ZIP)."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    files, motions, missing = {}, {}, []
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        by_tail = {}
        for name in names:
            if "/chr/c" in f"/{name}" and name.endswith(".bmarc"):
                tail = name.split("chr/", 1)[1] if "chr/" in name else None
                if tail:
                    by_tail.setdefault(tail, []).append(name)
        for chara in charas:
            wanted = carriers(face_map, chara)
            motions[str(chara)] = {}
            for component, carrier in sorted(wanted.items()):
                found = by_tail.get(carrier["motion"], [])
                if not found:
                    missing.append(f"{chara}:{carrier['motion']}")
                    continue
                check(len(found) == 1, f"the research ZIP holds {len(found)} chr/{carrier['motion']}")
                info = archive.getinfo(found[0])
                check(0 < info.file_size <= MAX_MOTION_BYTES, f"{found[0]} has an unexpected size")
                raw = archive.read(info)
                digest = sha256(raw).hexdigest()
                check(digest == carrier["motionSha256"], f"{found[0]} is not the motion the face map names")
                check(raw[:8] == b"BMAR104\0", f"{found[0]} is not a BMAR104 motion archive")
                leaf = found[0].rsplit("/", 1)[-1]
                if leaf not in files:
                    target = dest / leaf
                    target.unlink(missing_ok=True)
                    target.write_bytes(raw)
                    files[leaf] = {"member": found[0], "sha256": digest, "bytes": len(raw)}
                motions[str(chara)][component] = leaf
    return files, motions, missing


def read_motion(raw):
    from sifac_port_face import _arc
    from webtools.core import sifac_native_face as face

    check(raw[:8] == b"BMAR104\0", "not a BMAR104 motion archive")
    animation, = _arc(raw[8:]).values()
    return face.read_morph_animation(animation)


# ---------------------------------------------------------------------------------------------------------- cues

def _keys(animation):
    tracks = animation["tracks"]
    check(len(tracks) == 1 and len(tracks[0]["curves"]) == 1, "the facial motion is not one scalar curve")
    keys, = tracks[0]["curves"]
    frames = [key["frame"] for key in keys]
    weights = [key["weight"] for key in keys]
    check(len(keys) >= 2 and frames[0] == 0 and all(a < b for a, b in zip(frames, frames[1:]))
          and all(0 <= weight <= 1 for weight in weights) and weights[0] == 0 and max(weights) > 0,
          "the facial motion must start closed at frame 0 and stay within [0, 1]")
    return frames, weights


def _curve(animation, rate, attack, release_start, release, length):
    """[(fraction of the cue, mix weight)] of one layer play: pose x envelope at the 60 Hz samples (8556785 model)."""
    keys, weights = _keys(animation)
    scale = FPS / animation["fps"] / rate
    frames = [frame * scale for frame in keys]
    check(frames[-1] <= FPS * 10, "the facial motion is longer than 10 s at this rate")

    def pose(frame):
        index = bisect_right(frames, frame) - 1
        if index + 1 >= len(frames):
            return weights[-1]
        amount = (frame - frames[index]) / (frames[index + 1] - frames[index])
        return weights[index] + amount * (weights[index + 1] - weights[index])

    def attack_at(frame):
        portion = min(1., frame / attack) if attack else 1.
        return 1. - (1. - portion) ** 2

    attack_end = min(length, max(frames[-1], attack))
    stamps = {0., length, min(length, release_start), attack_end}
    stamps.update(frame for frame in frames if frame < length)
    stamps.update(range(1, math.ceil(attack_end)))
    stamps.update(range(math.ceil(release_start), math.ceil(length)))
    result = []
    for frame in sorted(stamp for stamp in stamps if 0 <= stamp <= length):
        envelope = attack_at(frame)
        if release and frame >= release_start:
            remaining = 1. - min(1., (frame - release_start) / release)
            envelope = attack_at(release_start) * remaining * remaining
        result.append((frame / length, pose(frame) * envelope))
    return result, frames[-1] if weights[-1] == 0 else None


def _eye_rows(timeline, presets):
    for row in sorted(timeline["events"], key=lambda event: (event["sourceFrame"], event["index"])):
        if row["opcode"] != 10:
            continue
        check(row["values"]["presetId"] in presets, "the SIFAC facial timeline references an unknown preset")
        components = [component for component in presets[row["values"]["presetId"]]
                      if component["facialId"] in EYE_COMPONENTS]
        if components:
            yield row, components


def expression_cues(timeline, presets, layers, animations, member_carriers, *, audio_lead, duration, allow_variants=False):
    """(cues, coverage) of one performer: one Eye cue per bound op 10 expression row (EXPRESSION_RULE).

    animations: {component id: read_motion(...)} of the member's mapped motions."""
    check(type(audio_lead) is int and 0 <= audio_lead and 0 < duration <= 3600, "choose the score clock")
    lead = audio_lead / 1000
    rows = list(_eye_rows(timeline, presets))
    coverage = Counter(eyeRows=len(rows), ordinaryBlinkRows=0, expressionRows=0, boundExpressions=0,
                       extraEyeComponents=0, sameIdCuts=0, outsidePlayback=0)
    unmapped, bound_ids, unmapped_ids = Counter(), Counter(), Counter()
    cues = []
    for position, (row, components) in enumerate(rows):
        if any(component["facialId"] == ORDINARY_BLINK for component in components):
            coverage["ordinaryBlinkRows"] += 1  # blink_cues / sifac_port_face
            continue
        coverage["expressionRows"] += 1
        mapped = [component for component in components
                  if component["facialId"] in member_carriers and component["facialId"] in animations]
        if not mapped:
            unmapped["noCarrier"] += 1
            unmapped_ids.update(str(1000 + component["facialId"]) for component in components)
            continue
        chosen = max(mapped, key=lambda component: (component["weight"], -component["facialId"]))
        coverage["extraEyeComponents"] += len(components) - 1
        values = row["values"]
        rate, span = values["playbackRate"], row["sourceDuration"]
        variant = values["controlId"] != EYE_CONTROL
        if variant and not (allow_variants and values["controlId"] in (99, 101)):
            unmapped["controlId"] += 1
            unmapped_ids[str(1000 + chosen["facialId"])] += 1
            continue
        # No hold on a zero-length cue. Only keep an actual, non-suppressed release.
        tail = (allow_variants and span == 0 and values["transitionIn"] == 0 and values["transitionOut"] > 0
                and not layers[1000 + chosen["facialId"]]["flags"] & 4)
        if not (rate > 0 and 0 < chosen["weight"] <= 1 and (span > 0 or tail)):
            unmapped["values"] += 1
            unmapped_ids[str(1000 + chosen["facialId"])] += 1
            continue
        facial = chosen["facialId"]
        flags = layers[1000 + facial]["flags"]
        attack = 0. if flags & 8 else float(values["transitionIn"])
        release = 0. if flags & 4 else float(values["transitionOut"])
        frame = row["sourceFrame"]
        release_start = max(0., span - END_ADVANCE_FRAMES)
        length = release_start + release
        for later, later_components in rows[position + 1:]:
            if later["sourceFrame"] - frame >= length:
                break
            if later["sourceFrame"] > frame and any(item["facialId"] == facial for item in later_components):
                length = later["sourceFrame"] - frame
                coverage["sameIdCuts"] += 1
                break
        length = min(length, (duration - lead) * FPS - frame)
        if length <= 0 or lead + frame / FPS < 0:
            coverage["outsidePlayback"] += 1
            continue
        release_start = min(release_start, length)
        curve, pulse_end = _curve(animations[facial], rate, attack, release_start, release, length)
        if pulse_end is not None and pulse_end < length:  # a pulse motion is back at rest: the cue ends there
            length = pulse_end
            curve, _ = _curve(animations[facial], rate, attack, min(release_start, length), release, length)
        carrier = member_carriers[facial]
        start = lead + frame / FPS
        cues.append({"sourceEvent": row["index"], "sourceFacialId": 1000 + facial, "start": start,
                     "stop": start + length / FPS, "weight": min(1., chosen["weight"] * carrier["weight"]),
                     "index": carrier["index"], "curve": curve, **({"standIn": True} if carrier["standIn"] else {})})
        if variant:
            coverage[f"approximateControl{values['controlId']}"] += 1
        if tail:
            coverage["releaseOnly"] += 1
        coverage["boundExpressions"] += 1
        bound_ids[f"{1000 + facial}->{carrier['index']}"] += 1
    return cues, {**coverage, "unmapped": dict(unmapped), "boundIds": dict(sorted(bound_ids.items())),
                  "unmappedIds": dict(sorted(unmapped_ids.items()))}


# ---------------------------------------------------------------------------------------------------------- trim

def kind_of(cue):
    if "sourceFacialId" in cue:
        return "expression"
    return "timerBlink" if "facialId" in cue else "blink"


def trim_eye(cues, capacity):
    """(kept cues in start order, dropped [{kind, start, stop, ...}]) with at most `capacity` cues (TRIM_RULE)."""
    kept = sorted(cues, key=lambda cue: (cue["start"], cue["stop"]))
    dropped = []
    length = lambda cue: cue["stop"] - cue["start"]  # noqa: E731

    def drop(cue, reason):
        kept.remove(cue)
        dropped.append({"kind": kind_of(cue), "reason": reason, "start": cue["start"], "stop": cue["stop"],
                        **{key: cue[key] for key in ("sourceEvent", "sourceFacialId", "facialId", "weight")
                           if key in cue}})

    stages = (
        ("light expression", lambda cue: kind_of(cue) == "expression" and cue["weight"] <= LIGHT_WEIGHT, length),
        ("timer blink", lambda cue: kind_of(cue) == "timerBlink", None),
        ("authored blink", lambda cue: kind_of(cue) == "blink", length),
        ("expression", lambda cue: kind_of(cue) == "expression", length),
    )
    for reason, wanted, order in stages:
        while len(kept) > capacity:
            pool = [cue for cue in kept if wanted(cue)]
            if not pool:
                break
            if order is None:  # the most crowded: smallest gap to the nearest other cue start
                def crowd(cue):
                    others = [abs(other["start"] - cue["start"]) for other in kept if other is not cue]
                    return (min(others) if others else math.inf, cue["start"])
                victim = min(pool, key=crowd)
            else:
                victim = min(pool, key=lambda cue: (order(cue), cue["start"]))
            drop(victim, reason)
    check(len(kept) <= capacity, "the eye cues do not fit after the trim")
    return kept, dropped


def trim_gaze(cues, capacity):
    kept = list(cues)
    dropped = []
    while len(kept) > capacity:
        victim = min(kept, key=lambda cue: (cue["stop"] - cue["start"], cue["start"]))
        kept.remove(victim)
        dropped.append({"kind": "gaze", "reason": "gaze", "start": victim["start"], "stop": victim["stop"],
                        "target": victim["target"], "sourceEvent": victim.get("sourceEvent")})
    return kept, dropped
