"""Bounded SIFAC cue review metadata for an exact installed MV stage and timeline."""

import json
import math
from pathlib import Path
import re
import sqlite3

from mv_song_catalog_delta import installed_catalog_digest


MAX_BYTES = 256 << 10
_DIGEST = re.compile(r"[0-9a-f]{64}")
_PACK = re.compile(r"mvstudio_[0-9a-f]{16}_[0-9a-f]{12}")
_STAGE = re.compile(r"st[0-9]{3,4}")
_REVIEW_FIELDS = {"schema", "stage", "stagePack", "timelinePack", "effects"}
_CUE_FIELDS = {"id", "name", "kind", "start", "end", "state"}
_DETAIL_FIELDS = {"source", "target", "note"}
_STATES = {"parsed", "bound", "unresolved"}
_EVIDENCE = {"gles3", "native"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _text(value, limit=160):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable() and bool(value.strip())


def _time(value):
    return type(value) in (int, float) and 0 <= value <= 3600 and math.isfinite(value)


def validate(review):
    """Validate vocabulary and intervals without interpreting metadata as proof of a new draw."""
    _require(isinstance(review, dict) and review.keys() == _REVIEW_FIELDS
             and type(review["schema"]) is int and review["schema"] == 1,
             "Invalid SIFAC stage review schema.")
    _require(isinstance(review["stage"], str) and _STAGE.fullmatch(review["stage"])
             and all(isinstance(review[key], str) and _PACK.fullmatch(review[key])
                     for key in ("stagePack", "timelinePack"))
             and review["stagePack"] != review["timelinePack"], "Invalid SIFAC stage review identity.")
    effects = review["effects"]
    _require(isinstance(effects, list) and 0 < len(effects) <= 1000,
             "The SIFAC stage review has an invalid effect count.")
    identifiers = set()
    for effect in effects:
        _require(isinstance(effect, dict) and _CUE_FIELDS <= effect.keys()
                 and effect.keys() <= _CUE_FIELDS | _DETAIL_FIELDS | {"checkpoints"},
                 "Invalid SIFAC stage review cue.")
        _require(_text(effect["id"], 120) and effect["id"] not in identifiers
                 and _text(effect["name"]) and _text(effect["kind"], 40)
                 and isinstance(effect["state"], str) and effect["state"] in _STATES
                 and _time(effect["start"]) and _time(effect["end"]) and effect["start"] < effect["end"]
                 and all(_text(effect[key], 400) for key in _DETAIL_FIELDS if key in effect),
                 "Invalid SIFAC stage review cue values.")
        identifiers.add(effect["id"])
        checkpoints = effect.get("checkpoints", [])
        _require(isinstance(checkpoints, list) and len(checkpoints) <= 16,
                 "Invalid SIFAC stage review checkpoints.")
        for checkpoint in checkpoints:
            _require(isinstance(checkpoint, dict) and {"time", "label"} <= checkpoint.keys()
                     and checkpoint.keys() <= {"time", "label", "evidence"}
                     and _time(checkpoint["time"]) and effect["start"] <= checkpoint["time"] < effect["end"]
                     and _text(checkpoint["label"])
                     and ("evidence" not in checkpoint or (effect["state"] == "bound"
                          and isinstance(checkpoint["evidence"], str) and checkpoint["evidence"] in _EVIDENCE)),
                     "Invalid SIFAC stage review checkpoint values.")
    return review


def encode(review):
    raw = json.dumps(validate(review), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    _require(len(raw) <= MAX_BYTES, "The SIFAC stage review is too large.")
    return raw


def relative_path(asset_id, catalog_sha256):
    _require(type(asset_id) is int and 0 < asset_id < 1 << 31
             and isinstance(catalog_sha256, str) and _DIGEST.fullmatch(catalog_sha256),
             "Invalid installed SIFAC stage review identity.")
    return Path("native-stage-review", str(asset_id), catalog_sha256 + ".json")


def read_installed(root, live_id, asset_id, stage_pack, timeline_pack):
    """Return only a review of the currently selected managed stage and timeline."""
    if not all(isinstance(name, str) and _PACK.fullmatch(name) for name in (stage_pack, timeline_pack)):
        return None
    try:
        root = Path(root).resolve()
        digest = installed_catalog_digest(root, live_id)
        if digest is None:
            return None
        path = root / relative_path(asset_id, digest)
        if path.resolve() != path or not path.is_file():
            return None
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if not 0 < len(raw) <= MAX_BYTES:
            return None
        review = validate(json.loads(raw))
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        return None
    if (review["stagePack"], review["timelinePack"]) != (stage_pack, timeline_pack):
        return None
    return review
