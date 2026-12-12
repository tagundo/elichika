"""Context-aware SIFAC lip calibration from the MVs SIFAS and SIFAC share (schema sifac-lip-context/1).

The user's rule (2026-12): a port's lips are not plain per-phoneme values; they are corrected from the official SIFAS
MVs of the songs that exist in both games, and the correction looks at the PREVIOUS and NEXT phoneme, not at one
phoneme alone. This module holds both halves:

  fit()        (run once by build_sifac_lip_context.py; the result is committed as data/sifac_lip_context.json)
               learns, from stock clip / source cue pairs (noesis sifac_lip_pairs.compare_stock on the shared songs),
               how an official SIFAS lip clip differs from the SIFAC cue it plays: start shift and end shift (frames,
               on the aligned clock), mix-in and mix-out (seconds; a blend where stock clips overlap, else the ease)
               and weight. Each target is looked up in context cells with a backoff chain:
                 L3  member  x context        context = (previous shape, shape, relation to the previous cue) for
                 L2  pool    x context                  start / mix-in; (shape, next shape, relation to the next
                 L1  pool    x (shape, relation)        cue) for end / mix-out; (previous, shape, next) for weight
                 L0  pool    x shape
                 plain (the uncalibrated cue: shift 0, no ease, weight 1.0)
               A cell is used only with at least MIN_PAIRS pairs from at least MIN_SONGS songs (CELL_RULE); a cue whose
               cells all fail backs off to the next level and finally to plain. Models M3 (L3..L0), M2 (L2..L0),
               M1 (L1..L0) and M0 (L0) are scored leave-one-song-out against plain; a model is eligible when its
               held-out mean error is lower, it wins on more songs than it loses, and a two-sided sign test gives
               p < ALPHA (SELECTION_RULE). Each target takes the eligible model with the lowest held-out mean error,
               or plain when none is eligible.
  calibrate()  (port_song P7, every solo and group slot) turns the lyric cues of one member into calibrated cues with
               the committed profile: shifted start and stop, weight, eases, and a crossfade where two cues of
               different mouth shapes overlap (JOIN_RULE).

Pools: the SIFAC group of the chara (mu's 1-9, Aqours 11-19). Saint Snow 21/22 have no shared MV; they use the Aqours
pool cells (STAND_IN_POOL, ledgered as a stand-in profile). Shapes are the SIFAC lyric shapes 1-7 (a i i_small u e o n);
the SIFAS clip index is sifac_native_lips' map (i and i_small both play I).
"""

from collections import Counter, defaultdict
from hashlib import sha256
import json
import math

SCHEMA = "sifac-lip-context/1"
FPS = 60
SHORT_GAP_FRAMES = 12  # a gap of 1..12 frames (0.2 s) to the neighbour cue is "gap-short", longer is "gap-long"
MIN_PAIRS, MIN_SONGS = 30, 5
ALPHA = .05
TARGETS = ("start", "end", "easeIn", "easeOut", "weight")
PLAIN = {"start": 0., "end": 0., "easeIn": 0., "easeOut": 0., "weight": 1.}
LEVELS = ("L3", "L2", "L1", "L0")
MODELS = {"M3": LEVELS, "M2": LEVELS[1:], "M1": LEVELS[2:], "M0": LEVELS[3:]}
INDEX = {1: 1, 2: 2, 3: 2, 4: 3, 5: 4, 6: 5, 7: 6}  # SIFAC lyric shape -> SIFAS MemberLipSyncClip index
POOLS = {**{chara: "mus" for chara in range(1, 10)}, **{chara: "aqours" for chara in range(11, 20)}}
STAND_IN_POOL = {21: "aqours", 22: "aqours"}
MIN_CUE_SECONDS = 1 / FPS
# The game seeks the lyrics player to t + 180 ms (eboot 0x9b164 / 0x9b35d, research r9): every phoneme plays 180 ms
# before its frame time. sifac_native_lips.SOURCE_PHONEME_LEAD_MS; a source rule of its own, not a calibration.
PHONEME_LEAD_MS = 180
CELL_RULE = (f"a context cell is used only with at least {MIN_PAIRS} pairs from at least {MIN_SONGS} songs; otherwise "
             "the cue backs off L3 member x context -> L2 pool x context -> L1 pool x (shape, relation) -> L0 pool x "
             "shape -> plain")
SELECTION_RULE = (f"per target, models M3/M2/M1/M0 are scored leave-one-song-out (mean absolute error per song) "
                  f"against plain; eligible = lower mean held-out error, more winning than losing songs, two-sided "
                  f"sign test p < {ALPHA}; the eligible model with the lowest held-out error is used, else plain")
JOIN_RULE = ("after the shifts: a cue keeps at least one frame and stays inside the soundtrack (else it keeps its plain "
             "timing); cues stay in source order (a start never precedes the previous cue's start + 1 frame); two "
             "cues of the same SIFAS shape never overlap (the earlier one ends where the later one starts); two cues "
             "of different shapes may overlap by at most half of the shorter one, and the overlap is a crossfade "
             "(ease-out of the earlier = ease-in of the later = the overlap, like the official MVs' blends); other "
             "eases are the calibrated mix-in / mix-out, scaled down so that ease-in + ease-out fit in the cue")
BY_SHAPE = ("weight",)
WEIGHT_RULE = ("the clip weight is selected per SIFAC shape (the songs that have the shape), with the sign test at "
               "alpha / number of shapes (Bonferroni); a shape with no eligible model keeps weight 1.0")
RULE = (f"{SCHEMA}: {CELL_RULE}; {SELECTION_RULE}; {WEIGHT_RULE}; {JOIN_RULE}; phoneme lead {PHONEME_LEAD_MS} ms "
        "(eboot)")


class LipContextError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise LipContextError(message)


def pool_of(chara):
    """(pool, stand-in flag) of a SIFAC chara id."""
    if chara in POOLS:
        return POOLS[chara], False
    check(chara in STAND_IN_POOL, f"SIFAC chara {chara} has no lip calibration pool")
    return STAND_IN_POOL[chara], True


def _relation(shape, other, gap):
    if other is None:
        return "none"
    if gap <= 0:
        return "touch-same" if INDEX[shape] == INDEX[other] else "touch-diff"
    return "gap-short" if gap <= SHORT_GAP_FRAMES else "gap-long"


def contexts(cues):
    """Context of each source cue: cues are (start frame, stop frame, shape) in play order (one member's lane).
    prev / next are the neighbour's shape when it touches or is a short gap away, else 0."""
    result = []
    for position, (start, stop, shape) in enumerate(cues):
        before = cues[position - 1] if position else None
        after = cues[position + 1] if position + 1 < len(cues) else None
        rel_prev = _relation(shape, before and before[2], start - before[1]) if before else "none"
        rel_next = _relation(shape, after and after[2], after[0] - stop) if after else "none"
        near = ("touch-same", "touch-diff", "gap-short")
        result.append({"prev": before[2] if before and rel_prev in near else 0, "shape": shape,
                       "next": after[2] if after and rel_next in near else 0, "relPrev": rel_prev, "relNext": rel_next})
    return result


def level_keys(target, member, pool, ctx):
    """[(level, cell key)] from the most specific level down; JSON-friendly keys (lists of str / int)."""
    shape = ctx["shape"]
    if target in ("start", "easeIn"):
        context, short = [ctx["prev"], shape, ctx["relPrev"]], [shape, ctx["relPrev"]]
    elif target in ("end", "easeOut"):
        context, short = [shape, ctx["next"], ctx["relNext"]], [shape, ctx["relNext"]]
    else:
        context, short = [ctx["prev"], shape, ctx["next"]], None
    keys = [("L3", (member, *context)), ("L2", (pool, *context))]
    if short is not None:
        keys.append(("L1", (pool, *short)))
    keys.append(("L0", (pool, shape)))
    return keys


# ------------------------------------------------------------------------------------------------------------ fit

def _sign_p(wins, losses):
    n = wins + losses
    if n == 0:
        return 1.
    k = min(wins, losses)
    return min(1., 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    return ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2


def _evaluate(used, target, alpha):
    """(evaluation per model, selected model or "plain", cells {level: {key: [positions]}}) of one target's rows."""
    cells = {level: defaultdict(list) for level in LEVELS}
    keys = []
    for position, row in enumerate(used):
        row_keys = level_keys(target, row["member"], row["pool"], row)
        keys.append(row_keys)
        for level, key in row_keys:
            cells[level][key].append(position)
    songs = sorted({row["song"] for row in used})
    values = [row[target] for row in used]
    song_of = [row["song"] for row in used]
    cache = {}

    def held_out(level, key, song):
        found = cache.get((level, key, song), cache)
        if found is cache:
            members = [position for position in cells[level].get(key, ()) if song_of[position] != song]
            eligible = len(members) >= MIN_PAIRS and len({song_of[p] for p in members}) >= MIN_SONGS
            found = cache[(level, key, song)] = _median([values[p] for p in members]) if eligible else None
        return found

    by_song = defaultdict(list)
    for position, row in enumerate(used):
        by_song[row["song"]].append(position)
    plain_mae = {song: sum(abs(values[p] - PLAIN[target]) for p in by_song[song]) / len(by_song[song])
                 for song in songs}
    evaluation = {}
    for model, levels in MODELS.items():
        mae = {}
        for song in songs:
            total = 0.
            for position in by_song[song]:
                predicted = PLAIN[target]
                for level, key in keys[position]:
                    if level in levels:
                        value = held_out(level, key, song)
                        if value is not None:
                            predicted = value
                            break
                total += abs(values[position] - predicted)
            mae[song] = total / len(by_song[song])
        wins = sum(mae[song] < plain_mae[song] - 1e-12 for song in songs)
        losses = sum(mae[song] > plain_mae[song] + 1e-12 for song in songs)
        mean = sum(mae.values()) / len(songs) if songs else 0.
        plain = sum(plain_mae.values()) / len(songs) if songs else 0.
        p = _sign_p(wins, losses)
        evaluation[model] = {"heldOutMae": round(mean, 6), "plainMae": round(plain, 6), "wins": wins,
                             "losses": losses, "songs": len(songs), "p": float(f"{p:.6g}"), "alpha": round(alpha, 6),
                             "eligible": bool(songs) and mean < plain and wins > losses and p < alpha}
    eligible = [model for model in MODELS if evaluation[model]["eligible"]]
    selected = min(eligible, key=lambda model: (evaluation[model]["heldOutMae"], model)) if eligible else "plain"
    stored = {}
    for level in MODELS.get(selected, ()):
        stored[level] = []
        for key in sorted(cells[level], key=lambda item: json.dumps(item)):
            members = cells[level][key]
            count, song_count = len(members), len({song_of[p] for p in members})
            if count >= MIN_PAIRS and song_count >= MIN_SONGS:
                stored[level].append([*key, round(_median([values[p] for p in members]), 4), count, song_count])
    return evaluation, selected, stored


def fit(rows):
    """The profile's "targets" from pair rows: {song, member, pool, prev, shape, next, relPrev, relNext, start, end,
    easeIn, easeOut, weight, stable}. Deterministic (sorted iteration, medians). Weight is selected per SIFAC shape
    (WEIGHT_RULE), every other target once for all shapes."""
    targets = {}
    for target in TARGETS:
        used = [row for row in rows if target != "weight" or row["stable"]]
        if target not in BY_SHAPE:
            evaluation, selected, stored = _evaluate(used, target, ALPHA)
            targets[target] = {"selected": selected, "evaluation": evaluation, "pairs": len(used), "cells": stored}
            continue
        shapes = sorted({row["shape"] for row in used})
        entry = {"selectedByShape": {}, "evaluation": {}, "pairs": {}, "cells": {level: [] for level in LEVELS}}
        for shape in shapes:
            subset = [row for row in used if row["shape"] == shape]
            evaluation, selected, stored = _evaluate(subset, target, ALPHA / len(shapes))
            entry["selectedByShape"][str(shape)] = selected
            entry["evaluation"][str(shape)] = evaluation
            entry["pairs"][str(shape)] = len(subset)
            for level, cell_rows in stored.items():
                entry["cells"][level] += cell_rows
        entry["cells"] = {level: sorted(cell_rows, key=json.dumps) for level, cell_rows in entry["cells"].items()
                          if cell_rows}
        targets[target] = entry
    return targets


def profile_document(targets, inputs):
    document = {"schema": SCHEMA, "rule": RULE, "constants": {
        "shortGapFrames": SHORT_GAP_FRAMES, "minPairs": MIN_PAIRS, "minSongs": MIN_SONGS, "alpha": ALPHA,
        "plain": PLAIN, "index": {str(k): v for k, v in INDEX.items()},
        "pools": {str(k): v for k, v in POOLS.items()}, "standInPools": {str(k): v for k, v in STAND_IN_POOL.items()},
        "phonemeLeadMs": PHONEME_LEAD_MS, "units": {"start": "frames (60 Hz)", "end": "frames (60 Hz)",
                                                     "easeIn": "seconds", "easeOut": "seconds", "weight": "clip weight"}},
        "inputs": inputs, "targets": targets}
    document["sha256"] = sha256(json.dumps({k: v for k, v in document.items() if k != "sha256"}, sort_keys=True,
                                           ensure_ascii=False).encode()).hexdigest()
    return document


# ------------------------------------------------------------------------------------------------------- calibrate

def load_profile(path):
    with open(path, encoding="utf-8") as stream:
        document = json.loads(stream.read())
    check(document.get("schema") == SCHEMA, f"{path} is not a {SCHEMA} profile")
    body = {k: v for k, v in document.items() if k != "sha256"}
    digest = sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    check(document.get("sha256") == digest, f"{path}: the profile sha256 does not match its content")
    check(document.get("rule") == RULE, f"{path} was built under another rule; rebuild it (build_sifac_lip_context.py)")
    return document


def _selected(profile, target, shape):
    entry = profile["targets"][target]
    return entry["selectedByShape"].get(str(shape), "plain") if "selectedByShape" in entry else entry["selected"]


def _tables(profile):
    width = {"L3": 4, "L2": 4, "L1": 3, "L0": 2}
    return {target: {level: {tuple(row[:width[level]]): row[width[level]] for row in cell_rows}
                     for level, cell_rows in entry["cells"].items()}
            for target, entry in profile["targets"].items()}


def predict(tables, profile, target, member, pool, ctx):
    """(value, level) of one target for one cue."""
    levels = MODELS.get(_selected(profile, target, ctx["shape"]), ())
    for level, key in level_keys(target, member, pool, ctx):
        if level in levels:
            value = tables[target].get(level, {}).get(tuple(key))
            if value is not None:
                return value, level
    return PLAIN[target], "plain"


def calibrate(cues, profile, *, chara, duration):
    """Calibrated copies of sifac_native_lips.lyrics cues (start / duration seconds, index, sourceShape, sourceFrame,
    sourceDurationFrames) of one member, and the receipt. Cues keep their order and count."""
    check(math.isfinite(duration) and duration > 0, "Choose the soundtrack duration.")
    pool, stand_in = pool_of(chara)
    tables = _tables(profile)
    frames = [(cue["sourceFrame"], cue["sourceFrame"] + cue["sourceDurationFrames"], cue["sourceShape"]) for cue in cues]
    check(all(a[0] <= b[0] for a, b in zip(frames, frames[1:])), "the lyric cues are not in source order")
    levels = {target: Counter() for target in TARGETS}
    planned = []
    for cue, ctx in zip(cues, contexts(frames)):
        found = {}
        for target in TARGETS:
            found[target], level = predict(tables, profile, target, chara, pool, ctx)
            levels[target][level] += 1
        start = cue["start"] + found["start"] / FPS
        stop = cue["start"] + cue["duration"] + found["end"] / FPS
        start, stop = max(0., start), min(duration, stop)
        if stop - start < MIN_CUE_SECONDS:
            start, stop = cue["start"], cue["start"] + cue["duration"]
        planned.append({"start": start, "stop": stop, "weight": min(1., max(0., found["weight"])),
                        "easeIn": max(0., found["easeIn"]), "easeOut": max(0., found["easeOut"])})
    for previous, current in zip(planned, planned[1:]):  # source order
        if current["start"] < previous["start"] + MIN_CUE_SECONDS:
            current["start"] = min(previous["start"] + MIN_CUE_SECONDS, current["stop"] - MIN_CUE_SECONDS)
    overlaps = 0
    fades = [[None, None] for _ in planned]
    # Last join first: when a join is settled, the later cue's stop and its own ease-out crossfade are final. The cap
    # keeps the overlap within half of the earlier cue (b.start - a.start bounds it once a.stop moves), within half of
    # the later cue, and within what the later cue's next crossfade leaves free: so no third clip ever plays, and the
    # two crossfades of a cue fit in it.
    for position in reversed(range(len(planned) - 1)):
        a, b = planned[position], planned[position + 1]
        overlap = a["stop"] - b["start"]
        if overlap <= 1e-9:
            continue
        if INDEX[cues[position]["sourceShape"]] == INDEX[cues[position + 1]["sourceShape"]]:
            a["stop"] = b["start"]
            continue
        later = b["stop"] - b["start"]
        cap = min(b["start"] - a["start"], later / 2, later - (fades[position + 1][1] or 0.))
        if cap <= 1e-9:
            a["stop"] = b["start"]
            continue
        if overlap > cap:
            a["stop"] = b["start"] + cap
            overlap = cap
        fades[position][1] = fades[position + 1][0] = overlap
        overlaps += 1
    result = []
    changed = Counter()
    for cue, plan, (fade_in, fade_out) in zip(cues, planned, fades):
        length = plan["stop"] - plan["start"]
        ease_in = plan["easeIn"] if fade_in is None else fade_in
        ease_out = plan["easeOut"] if fade_out is None else fade_out
        free = [value for value, fixed in ((ease_in, fade_in), (ease_out, fade_out)) if fixed is None]
        budget = length - sum(value for value, fixed in ((ease_in, fade_in), (ease_out, fade_out)) if fixed is not None)
        if free and sum(free) > budget:
            scale = max(0., budget) / sum(free)
            ease_in = ease_in * scale if fade_in is None else ease_in
            ease_out = ease_out * scale if fade_out is None else ease_out
        ease_in, ease_out = min(ease_in, length), min(ease_out, max(0., length - min(ease_in, length)))
        out = {**cue, "start": plan["start"], "duration": length, "weight": plan["weight"],
               "easeIn": ease_in, "easeOut": ease_out}
        changed["start"] += abs(out["start"] - cue["start"]) > 1e-9
        changed["duration"] += abs(out["duration"] - cue["duration"]) > 1e-9
        changed["weight"] += abs(out["weight"] - 1.) > 1e-9
        changed["ease"] += out["easeIn"] > 0 or out["easeOut"] > 0
        changed["any"] += (abs(out["start"] - cue["start"]) > 1e-9 or abs(out["duration"] - cue["duration"]) > 1e-9
                           or abs(out["weight"] - 1.) > 1e-9 or out["easeIn"] > 0 or out["easeOut"] > 0)
        result.append(out)
    receipt = {"profileSha256": profile["sha256"], "chara": chara, "pool": pool, "standInPool": stand_in,
               "cues": len(cues), "changed": dict(changed), "crossfades": overlaps,
               "selected": {target: profile["targets"][target].get("selected") or
                            profile["targets"][target]["selectedByShape"] for target in TARGETS},
               "levels": {target: dict(sorted(counter.items())) for target, counter in levels.items()}}
    return result, receipt
