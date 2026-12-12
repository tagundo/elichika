"""sifac_port_lips: the lip lane of every port_song slot, calibrated with the committed context profile (P7, G-LIPS, P12).

Per slot (solo: slot 1; group: every formation slot, on the slot's own SIFAC chara lane, sifac_performer_lanes):
  1. plain cues: sifac_native_lips.lyrics with the eboot's 180 ms phoneme lead (sifac_lip_context.PHONEME_LEAD_MS);
  2. calibrated cues: sifac_lip_context.calibrate with data/sifac_lip_context.json (context cells learned from the
     SIFAS MVs of the shared songs; Saint Snow uses the Aqours pool as a stand-in profile);
  3. the caller binds them on the slot's MemberLipSyncTrack (sifac_native_lips.export_native_track: start, duration,
     index, weight, ease-in / ease-out with the native ease curves; blends stay -1, the crossfades are eases).
FALLBACK_RULE: when the calibration or its binding raises, the slot gets the plain cues of the old route (lead 0,
weight 1.0, no ease) and P12 ledgers the reason; a song is never refused for its lip calibration.
WORK/p7-lips.json records each slot's cues as bound; G-LIPS (P11) reads the shipped Timeline back against them and
re-derives them from the WORK sources.
"""

from hashlib import sha256
import json
import struct
from pathlib import Path

import sifac_lip_context as context

SCHEMA = "sifac-port-lips/1"
GATE = "G-LIPS"
PROFILE = Path(__file__).resolve().parent / "data" / "sifac_lip_context.json"
FALLBACK_RULE = ("a slot whose calibration or binding raises gets the plain cues of the uncalibrated route (lead 0, "
                 "weight 1.0, no ease) and a ledger row with the reason; the song is not refused")
RULE = f"{SCHEMA}: {context.RULE}; {FALLBACK_RULE}"
FIELDS = ("start", "duration", "index", "weight", "easeIn", "easeOut", "sourceShape", "sourceFrame",
          "sourceDurationFrames")
MEMBER = "/EntryPoint/Live/Members/Member{}"


class LipsError(RuntimeError):
    pass


def check(condition, message):
    if not condition:
        raise LipsError(message)


def enabled(config):
    value = config.get("lipContext", True)
    check(type(value) is bool, "config lipContext must be true or false")
    return value


def profile_sha256(path=PROFILE):
    return sha256(Path(path).read_bytes()).hexdigest()


def plain_cues(lyrics_raw, *, chara, audio_lead, duration):
    """The uncalibrated cues of the route before this rule (lead 0)."""
    from webtools.core import sifac_native_lips

    return sifac_native_lips.lyrics(lyrics_raw, performer_id=chara, audio_lead=audio_lead, duration=duration)


def slot_cues(lyrics_raw, *, chara, audio_lead, duration, profile):
    """(calibrated cues, receipt) of one chara, or (plain cues, receipt with "fallback") when the calibration raises.
    profile None: the plain cues (lipContext off)."""
    from webtools.core import sifac_native_lips

    if profile is None:
        return plain_cues(lyrics_raw, chara=chara, audio_lead=audio_lead, duration=duration), {"off": True}
    try:
        leading = sifac_native_lips.lyrics(lyrics_raw, performer_id=chara, audio_lead=audio_lead, duration=duration,
                                           phoneme_lead_ms=context.PHONEME_LEAD_MS)
        cues, receipt = context.calibrate(leading, profile, chara=chara, duration=duration)
        return cues, {**receipt, "phonemeLeadMs": context.PHONEME_LEAD_MS}
    except ValueError as error:
        cues = plain_cues(lyrics_raw, chara=chara, audio_lead=audio_lead, duration=duration)
        return cues, {"fallback": f"calibration: {type(error).__name__}: {error}", "chara": chara}


def fallback(lyrics_raw, *, chara, audio_lead, duration, error):
    """(plain cues, receipt) after the calibrated cues failed to bind."""
    cues = plain_cues(lyrics_raw, chara=chara, audio_lead=audio_lead, duration=duration)
    return cues, {"fallback": f"binding: {type(error).__name__}: {error}", "chara": chara}


def record(slot, chara, cues, receipt):
    return {"slot": slot, "chara": chara, "receipt": receipt,
            "cues": [{key: cue.get(key, {"weight": 1., "easeIn": 0., "easeOut": 0.}.get(key)) for key in FIELDS}
                     for cue in cues]}


def document(slots, *, lyrics_sha256, audio_lead, duration, profile):
    return {"schema": SCHEMA, "rule": RULE, "profileSha256": None if profile is None else profile["sha256"],
            "lyricsSha256": lyrics_sha256, "clock": {"scoreLeadMs": audio_lead, "durationSeconds": duration},
            "slots": slots}


# ---------------------------------------------------------------------------------------------------------- gate

def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def readback(timeline_raw, slots, name="G-LIPS"):
    """Findings of the shipped mouth lanes against the recorded cues: clip i of Member<k>'s mouth lane carries cue i
    (start, duration, index, weight, ease-in, ease-out at float32), every other clip has no length or weight 0."""
    from webtools.core.mv_studio_timeline import parse_timeline

    tracks = parse_timeline(timeline_raw, name)["tracks"]
    findings = []
    for entry in slots:
        lanes = [track for track in tracks if track["kind"] == "mouth" and track.get("binding") == MEMBER.format(
            entry["slot"])]
        if len(lanes) != 1:
            findings.append(f"slot {entry['slot']}: {len(lanes)} mouth lanes")
            continue
        lane, = lanes
        if lane["muted"]:
            findings.append(f"slot {entry['slot']}: the mouth lane is muted")
        events = lane["events"]
        cues = entry["cues"]
        if len(events) < len(cues):
            findings.append(f"slot {entry['slot']}: {len(events)} clips for {len(cues)} cues")
            continue
        for position, event in enumerate(events):
            values = event["values"]
            if position >= len(cues):
                if event["duration"] > 0 and values.get("weight", 0) > 0:
                    findings.append(f"slot {entry['slot']} clip {position}: a spare clip still plays")
                continue
            cue = cues[position]
            expected = {"start": cue["start"], "duration": cue["duration"]}
            got = {"start": event["start"], "duration": event["duration"]}
            wrong = [key for key in expected if abs(_f32(expected[key]) - got[key]) > 2e-6 * max(1., abs(got[key]))]
            for key in ("index", "weight", "easeIn", "easeOut"):
                if key == "index":
                    if values.get("index") != cue["index"]:
                        wrong.append(key)
                elif abs(_f32(cue[key]) - values.get(key, 0.)) > 2e-6:
                    wrong.append(key)
            if values.get("blendIn", -1) != -1 or values.get("blendOut", -1) != -1:
                wrong.append("blend")
            if wrong:
                findings.append(f"slot {entry['slot']} clip {position}: {wrong}")
    return findings


def rederive(work, recorded, profile):
    """Findings of the recorded cues against cues derived again from WORK sources and the recorded clock."""
    findings = []
    clock = recorded["clock"]
    lyrics = None
    for path in Path(work, "src").glob("score_*_lyrics_*.btlb"):
        if sha256(path.read_bytes()).hexdigest() == recorded["lyricsSha256"]:
            lyrics = path.read_bytes()
    if lyrics is None:
        return ["the recorded lyrics BTLB is not in WORK/src"]
    for entry in recorded["slots"]:
        receipt = entry["receipt"]
        if "fallback" in receipt:
            cues = plain_cues(lyrics, chara=entry["chara"], audio_lead=clock["scoreLeadMs"],
                              duration=clock["durationSeconds"])
        else:
            cues, _ = slot_cues(lyrics, chara=entry["chara"], audio_lead=clock["scoreLeadMs"],
                                duration=clock["durationSeconds"], profile=profile)
        again = record(entry["slot"], entry["chara"], cues, receipt)["cues"]
        if json.dumps(again, sort_keys=True) != json.dumps(entry["cues"], sort_keys=True):
            findings.append(f"slot {entry['slot']}: the cues derived again from the sources differ from the recorded")
    return findings


def gate(timeline_raw, work):
    """G-LIPS on the Timeline the pack ships."""
    recorded = json.loads(Path(work, "p7-lips.json").read_text())
    findings = []
    profile = None
    if recorded["profileSha256"] is not None:
        profile = context.load_profile(PROFILE)
        if profile["sha256"] != recorded["profileSha256"]:
            findings.append("the committed lip profile is not the one P7 used")
    if recorded.get("rule") != RULE:
        findings.append("p7-lips.json was written under another lip rule")
    findings += rederive(work, recorded, profile)
    read = readback(timeline_raw, recorded["slots"])
    findings += read
    slots = [{"slot": entry["slot"], "chara": entry["chara"], "cues": len(entry["cues"]),
              **{key: entry["receipt"].get(key) for key in ("pool", "standInPool", "changed", "crossfades", "fallback",
                                                            "off") if key in entry["receipt"]}}
             for entry in recorded["slots"]]
    return {"gate": GATE, "pass": not findings, "slots": slots, "readbackFindings": len(read),
            "findings": findings[:50],
            "statement": "Each slot's mouth lane carries exactly the recorded cues, and they re-derive from the source "
                         "lyrics with the committed context profile."}


# -------------------------------------------------------------------------------------------------------- ledger

def ledger_rows(song, recorded):
    """P12: one approximated row per slot (song:<id>/lips/slot<k>) and their identities."""
    from sifac_port_ledger import row

    rows, records = [], []
    for entry in recorded["slots"]:
        receipt = entry["receipt"]
        identity = f"song:{song}/lips/slot{entry['slot']}"
        records.append(identity)
        if "off" in receipt:
            reason = "Uncalibrated source cue weights (1.0): the config turns the lip context calibration off."
        elif "fallback" in receipt:
            reason = (f"Plain source cues (lead 0, weight 1.0, no ease): {receipt['fallback']} "
                      f"({FALLBACK_RULE}).")
        else:
            stand_in = (f"; chara {entry['chara']} has no shared SIFAS MV, so the {receipt['pool']} pool is a stand-in "
                        "profile" if receipt["standInPool"] else "")
            reason = (f"Context-calibrated lips (profile {receipt['profileSha256'][:12]}, pool {receipt['pool']}"
                      f"{stand_in}): {receipt['changed'].get('any', 0)} of {receipt['cues']} cues differ from the "
                      f"plain cues, {receipt['crossfades']} crossfades, phoneme lead {receipt['phonemeLeadMs']} ms "
                      "(eboot); cells learned from the SIFAS MVs of the shared songs, approximated per context; "
                      "overlapping lip clips are not device-checked.")
        rows.append(row(identity, "lips.calibration", "approximated", reason=reason,
                        target={key: receipt.get(key) for key in ("pool", "standInPool", "changed", "crossfades",
                                                                  "levels", "selected", "profileSha256", "fallback")
                                if key in receipt}))
    return rows, records
