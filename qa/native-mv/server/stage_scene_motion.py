"""Pack local 3D-workbench stage curves for the original Android player."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import struct


MAGIC = b"MVSTG01\0"
MATERIAL_MAGIC = b"MVSTG02\0"
MAX_BYTES = 5 << 20
MAX_CURVES = 5120
MAX_KEYS = 100_000
PROPERTIES = tuple(f"local{kind}.{axis}" for kind, axes in (("Position", "xyz"), ("Rotation", "xyzw"),
                                                            ("Scale", "xyz")) for axis in axes)
MATERIAL_PROPERTIES = tuple(f"{field}.{axis}" for field, axes in (("_EmissiveColor", "rgba"), ("_TintColor", "rgba"),
                                                               ("_MainTex.offset", "xy")) for axis in axes)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value, low, high):
    _require(type(value) in (float, int) and low <= value <= high and math.isfinite(value),
             "The stage motion has an invalid numeric field.")
    return value


def encode_motion(document, asset, scene, model_key):
    _require(type(asset) is int and 0 < asset <= 0x7fffffff
             and isinstance(scene, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,24}", scene)
             and isinstance(model_key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,63}", model_key),
             "The stage motion needs a valid installed asset, scene and model key.")
    _require(isinstance(document, dict) and {"duration", "curves"} <= document.keys()
             and not document.keys() - {"duration", "curves", "materialCurves"}, "Invalid stage motion document.")
    duration = _number(document["duration"], 0.000001, 900)
    curves = document["curves"]
    materials = document.get("materialCurves", [])
    _require(isinstance(curves, list) and isinstance(materials, list) and 0 < len(curves) + len(materials) <= MAX_CURVES,
             "Invalid stage animation curve count.")
    magic = MATERIAL_MAGIC if materials else MAGIC
    output = bytearray(struct.pack("<8sIfIHH", magic, asset, duration, len(curves), len(scene), len(model_key)))
    if materials:
        output.extend(struct.pack("<I", len(materials)))
    output.extend((scene + model_key).encode("ascii"))
    key_count = _encode_curves(output, curves, "path", PROPERTIES, duration, 0)
    _encode_curves(output, materials, "material", MATERIAL_PROPERTIES, duration, key_count)
    _require(len(output) <= MAX_BYTES, "The stage motion exceeds the supported size.")
    return bytes(output)


def _encode_curves(output, curves, target_field, properties, duration, key_count):
    seen = set()
    for curve in curves:
        _require(isinstance(curve, dict) and set(curve) == {target_field, "property", "keys"}, "Invalid stage curve fields.")
        target, prop, keys = curve[target_field], curve["property"], curve["keys"]
        _require(isinstance(target, str) and target and target.isprintable(), "Invalid stage joint or material name.")
        if target_field == "path":
            _require("\\" not in target and all(part and part not in {".", ".."} for part in target.split("/")),
                     "Invalid stage joint path.")
        else:
            _require(len(target) <= 128, "The stage material name is too long.")
        target_bytes = target.encode("utf-8")
        _require(len(target_bytes) <= 512 and prop in properties and (target, prop) not in seen
                 and isinstance(keys, list) and bool(keys), "Invalid stage channel or keys.")
        seen.add((target, prop))
        key_count += len(keys)
        _require(key_count <= MAX_KEYS, "The stage animation has too many keys.")
        output.extend(struct.pack("<HBI", len(target_bytes), properties.index(prop), len(keys)))
        output.extend(target_bytes)
        previous = -1
        for key in keys:
            _require(isinstance(key, list) and len(key) in (4, 5) and (len(key) == 4 or type(key[4]) is bool),
                     "Invalid stage keyframe format.")
            time, value, incoming, outgoing = key[:4]
            time = _number(time, 0, duration)
            rounded = struct.unpack("<f", struct.pack("<f", time))[0]
            _require(rounded > previous, "Stage keys must have distinct ordered Unity times.")
            previous = rounded
            output.extend(struct.pack("<ffffB", time, _number(value, -10000, 10000),
                                      _number(incoming, -1e8, 1e8), _number(outgoing, -1e8, 1e8),
                                      len(key) == 5 and key[4]))
    return key_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--motion", type=Path, required=True)
    parser.add_argument("--asset", type=int, required=True)
    parser.add_argument("--scene", required=True)
    parser.add_argument("--model-key", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with args.motion.open("rb") as source:
        raw = source.read(MAX_BYTES * 8 + 1)
    _require(len(raw) <= MAX_BYTES * 8, "The stage motion JSON exceeds the input limit.")
    packet = encode_motion(json.loads(raw), args.asset, args.scene, args.model_key)
    with args.output.open("xb") as output:
        output.write(packet)
    print(json.dumps({"bytes": len(packet), "sha256": hashlib.sha256(packet).hexdigest()}))


if __name__ == "__main__":
    main()
