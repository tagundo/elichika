"""Completeness ledger of a SIFAC base port: every source record gets exactly one state and a reason.

The ledger is assembled from the records the source readers enumerate (song PAC entries, BTLB tracks and ops, linked
stage record kinds, music-table fields, acquisition rows) and from the COVERAGE declarations of the converters that
ran. Nothing is typed in by hand per song.

States:
  converted       realized from the source bytes by the named handler
  approximated    realized, with a stated reason; any constant must name its source
  deferred        not realized in the base tier; names the adapter that will add it
  dropped         intentionally not realized; reason required
  unread          not decoded yet; reason required
  input-missing   the source input is not available; names the missing input

Gate (porting plan section 5, PLAN.txt 1.1). FAIL on:
  UNMAPPED   an enumerated record without a row, or a row without a valid state
  NO_REASON  a non-converted row without a reason (or a deferred row without an adapter)
  CONFLICT   one source record mapped twice with different states or targets
  DONOR      a template (donor) track that is neither stripped nor kept with a reason
  STALE      a row whose handler version is older than the registry's current version
PASS with deferred / dropped / unread / input-missing rows; those are listed for the delivery note.
"""

from collections import Counter
from hashlib import sha256
import json

SCHEMA = "sifac-port-ledger/1"
STATES = ("converted", "approximated", "deferred", "dropped", "unread", "input-missing")
NEEDS_REASON = {"approximated", "deferred", "dropped", "unread", "input-missing"}
DONOR_DECISIONS = ("strip", "keep")


class LedgerError(ValueError):
    pass


def row(record, kind, state, *, handler=None, version=None, reason=None, adapter=None, target=None, source=None):
    """One ledger row. `record` is the stable source identity (e.g. 'song:0580/timeline.pac/scene_stage_0580_00.btlb')."""
    entry = {"record": record, "kind": kind, "state": state}
    for key, value in (("handler", handler), ("version", version), ("reason", reason), ("adapter", adapter),
                       ("target", target), ("source", source)):
        if value is not None:
            entry[key] = value
    return entry


def donor(track, decision, reason):
    return {"track": track, "decision": decision, "reason": reason}


def gate(enumerated, rows, *, donors=(), registry=None):
    """Return (findings, summary). `enumerated` = every source record identity the readers listed."""
    findings = []
    registry = registry or {}
    by_record = {}
    for entry in rows:
        record = entry.get("record")
        if not isinstance(record, str) or not record:
            findings.append({"code": "UNMAPPED", "record": record, "detail": "row without a record identity"})
            continue
        by_record.setdefault(record, []).append(entry)
    for record in enumerated:
        if record not in by_record:
            findings.append({"code": "UNMAPPED", "record": record, "detail": "source record has no ledger row"})
    for record, entries in sorted(by_record.items()):
        for entry in entries:
            state = entry.get("state")
            if state not in STATES:
                findings.append({"code": "UNMAPPED", "record": record, "detail": f"invalid state {state!r}"})
                continue
            if state in NEEDS_REASON and not entry.get("reason"):
                findings.append({"code": "NO_REASON", "record": record, "detail": f"{state} without a reason"})
            if state == "deferred" and not entry.get("adapter"):
                findings.append({"code": "NO_REASON", "record": record, "detail": "deferred without an adapter"})
            handler = entry.get("handler")
            if handler in registry and entry.get("version") is not None and entry["version"] < registry[handler]:
                findings.append({"code": "STALE", "record": record,
                                 "detail": f"{handler} v{entry['version']} < registry v{registry[handler]}"})
        identities = {(entry.get("state"), json.dumps(entry.get("target"), sort_keys=True)) for entry in entries}
        if len(identities) > 1:
            findings.append({"code": "CONFLICT", "record": record, "detail": sorted(state for state, _ in identities)})
    for item in donors:
        if item.get("decision") not in DONOR_DECISIONS or not item.get("reason"):
            findings.append({"code": "DONOR", "record": item.get("track"), "detail": "undecided donor track"})
    counts = Counter(entries[0].get("state") for entries in by_record.values())
    summary = {"records": len(by_record), "enumerated": len(set(enumerated)), "states": dict(sorted(counts.items())),
               "donorTracks": len(donors), "findings": len(findings)}
    return findings, summary


def document(song, rows, enumerated, donors=(), registry=None):
    findings, summary = gate(enumerated, rows, donors=donors, registry=registry)
    body = {"schema": SCHEMA, "song": song, "summary": summary, "findings": findings,
            "rows": sorted(rows, key=lambda entry: (entry.get("record") or "", entry.get("kind") or "")),
            "donors": list(donors), "registry": dict(sorted((registry or {}).items()))}
    body["sha256"] = sha256(json.dumps({k: v for k, v in body.items() if k != "sha256"}, sort_keys=True,
                                       ensure_ascii=False).encode()).hexdigest()
    return body


def delivery_note_rows(ledger, limit=12):
    """The rows a base delivery shows the user: everything not converted, most numerous kinds first."""
    open_rows = [entry for entry in ledger["rows"] if entry["state"] != "converted"]
    kinds = Counter((entry["state"], entry["kind"]) for entry in open_rows)
    return [{"state": state, "kind": kind, "count": count} for (state, kind), count in kinds.most_common(limit)]
