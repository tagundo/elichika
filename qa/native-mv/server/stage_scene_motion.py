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
LASER_MAGIC = b"MVSTG03\0"
CAMERA_DEPTH_MAGIC = b"MVSTG04\0"
MEMBER_LIGHTING_MAGIC = b"MVSTG05\0"
CAMERA_DEPTH_FLAG = 1
LASER_FLAG = 2
MEMBER_LIGHTING_FLAG = 4
MAX_BYTES = 5 << 20
MAX_CURVES = 5120
MAX_KEYS = 100_000
_HEADER = struct.Struct("<8sIfIHH")
_EXTRA_COUNTS = struct.Struct("<I")
_CHANNEL_HEADER = struct.Struct("<HBI")
_KEYFRAME = struct.Struct("<ffffB")
_BEAM_HEADER = struct.Struct("<HBHH7f")
_BEAM_SPAN = struct.Struct("<ddd")
PROPERTIES = tuple(f"local{kind}.{axis}" for kind, axes in (("Position", "xyz"), ("Rotation", "xyzw"),
                                                            ("Scale", "xyz")) for axis in axes)
MATERIAL_PROPERTIES = tuple(f"{field}.{axis}" for field, axes in (("_EmissiveColor", "rgba"), ("_TintColor", "rgba"),
                                                               ("_MainTex.offset", "xy")) for axis in axes)
SHAFT_ALPHA_PROPERTY = "_ShaftAlphaMultiplier"


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value, low, high):
    _require(type(value) in (float, int) and low <= value <= high and math.isfinite(value),
             "The stage motion has an invalid numeric field.")
    return value


def enable_member_lighting(packet, *, asset_id=None, scene=None, model_key=None):
    """Enable lighting in a prepared v1–v4 packet, preserving its channel data."""
    flags_index = _HEADER.size + _EXTRA_COUNTS.size
    _require(isinstance(packet, bytes) and _HEADER.size < len(packet) <= MAX_BYTES,
             "Choose a complete v1–v4 stage motion packet.")
    magic, asset, duration, curves, scene_size, key_size = _HEADER.unpack_from(packet)
    _require(magic in (MAGIC, MATERIAL_MAGIC, LASER_MAGIC, CAMERA_DEPTH_MAGIC),
             "Choose a v1–v4 stage motion packet.")
    has_materials = magic != MAGIC
    has_flags = magic == CAMERA_DEPTH_MAGIC
    identity = (_HEADER.size if not has_materials else flags_index) + has_flags
    _require(identity < len(packet), "Choose a complete v1–v4 stage motion packet.")
    materials = _EXTRA_COUNTS.unpack_from(packet, _HEADER.size)[0] if has_materials else 0
    flags = packet[flags_index] if has_flags else LASER_FLAG if magic == LASER_MAGIC else 0
    _require(len(packet) + flags_index + 1 - identity <= MAX_BYTES, "The stage motion exceeds the supported size.")
    _require(0 < asset <= 0x7fffffff and 0 < duration <= 900
             and (not has_flags or flags in (CAMERA_DEPTH_FLAG, CAMERA_DEPTH_FLAG | LASER_FLAG))
             and (magic != MATERIAL_MAGIC or materials)
             and curves + materials <= MAX_CURVES and (curves or materials or flags & LASER_FLAG),
             "Invalid source stage motion header.")
    offset = identity + scene_size + key_size
    source_scene = packet[identity:identity + scene_size]
    source_key = packet[identity + scene_size:offset]
    _require(offset <= len(packet) and re.fullmatch(rb"[A-Za-z0-9_-]{1,24}", source_scene)
             and re.fullmatch(rb"[A-Za-z0-9_-]{1,63}", source_key),
             "Invalid source stage motion identity.")
    _require((asset_id is None or asset_id == asset) and (scene is None or source_scene.decode("ascii") == scene)
             and (model_key is None or source_key.decode("ascii") == model_key),
             "The prepared stage motion does not match the registered asset, scene and model key.")

    # Check all record boundaries before copying. The runtime validates channel values and bindings.
    keys = 0
    for index in range(curves + materials):
        _require(offset + _CHANNEL_HEADER.size <= len(packet), "Truncated source stage channel.")
        length, prop, count = _CHANNEL_HEADER.unpack_from(packet, offset)
        properties = len(PROPERTIES) if index < curves else len(MATERIAL_PROPERTIES) + has_flags
        keys += count
        offset += _CHANNEL_HEADER.size + length + count * _KEYFRAME.size
        _require(0 < length <= 512 and prop < properties and 0 < count and keys <= MAX_KEYS and offset <= len(packet),
                 "Invalid source stage channel.")
    if flags & LASER_FLAG:
        _require(offset + 2 <= len(packet), "Truncated source stage lasers.")
        beams, = struct.unpack_from("<H", packet, offset)
        offset += 2
        _require(0 < beams <= 8, "Invalid source stage laser count.")
        for _ in range(beams):
            _require(offset + _BEAM_HEADER.size <= len(packet), "Truncated source stage laser emitter.")
            length, rays, _interval, spans, *_preset = _BEAM_HEADER.unpack_from(packet, offset)
            offset += _BEAM_HEADER.size + length + spans * _BEAM_SPAN.size
            _require(0 < length <= 512 and 0 < rays <= 14 and 0 < spans <= 256 and offset <= len(packet),
                     "Invalid source stage laser emitter.")
    _require(offset == len(packet), "Unexpected source stage motion trailing data.")
    return (MEMBER_LIGHTING_MAGIC + packet[8:_HEADER.size] + _EXTRA_COUNTS.pack(materials)
            + bytes([flags | MEMBER_LIGHTING_FLAG]) + packet[identity:])


def encode_motion(document, asset, scene, model_key):
    _require(type(asset) is int and 0 < asset <= 0x7fffffff
             and isinstance(scene, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,24}", scene)
             and isinstance(model_key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,63}", model_key),
             "The stage motion needs a valid installed asset, scene and model key.")
    _require(isinstance(document, dict) and {"duration", "curves"} <= document.keys()
             and not document.keys() - {"duration", "curves", "materialCurves", "laserMotion", "requiresCameraDepth",
                                        "memberLighting"},
             "Invalid stage motion document.")
    duration = _number(document["duration"], 0.000001, 900)
    curves = document["curves"]
    materials = document.get("materialCurves", [])
    laser = document.get("laserMotion")
    camera_depth = document.get("requiresCameraDepth", False)
    member_lighting = document.get("memberLighting", False)
    _require(type(camera_depth) is bool, "Invalid stage camera depth requirement.")
    _require(type(member_lighting) is bool, "Invalid stage member lighting requirement.")
    _require(isinstance(curves, list) and isinstance(materials, list) and len(curves) + len(materials) <= MAX_CURVES
             and (curves or materials or laser is not None or member_lighting),
             "Invalid stage animation curve count.")
    if member_lighting:
        magic = MEMBER_LIGHTING_MAGIC
    elif camera_depth:
        magic = CAMERA_DEPTH_MAGIC
    else:
        magic = LASER_MAGIC if laser is not None else MATERIAL_MAGIC if materials else MAGIC
    output = bytearray(_HEADER.pack(magic, asset, duration, len(curves), len(scene), len(model_key)))
    if camera_depth or member_lighting or materials or laser is not None:
        output.extend(_EXTRA_COUNTS.pack(len(materials)))
    if camera_depth or member_lighting:
        output.append((CAMERA_DEPTH_FLAG if camera_depth else 0) | (LASER_FLAG if laser is not None else 0)
                      | (MEMBER_LIGHTING_FLAG if member_lighting else 0))
    output.extend((scene + model_key).encode("ascii"))
    key_count = _encode_curves(output, curves, "path", PROPERTIES, duration, 0)
    material_properties = MATERIAL_PROPERTIES + (SHAFT_ALPHA_PROPERTY,) if camera_depth else MATERIAL_PROPERTIES
    _encode_curves(output, materials, "material", material_properties, duration, key_count)
    if laser is not None:
        _encode_laser(output, laser, duration)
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
        output.extend(_CHANNEL_HEADER.pack(len(target_bytes), properties.index(prop), len(keys)))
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
            output.extend(_KEYFRAME.pack(time, _number(value, -10000, 10000), _number(incoming, -1e8, 1e8),
                                         _number(outgoing, -1e8, 1e8), len(key) == 5 and key[4]))
    return key_count


def _encode_laser(output, laser, duration):
    _require(isinstance(laser, dict) and laser.get("fps") == 60 and isinstance(laser.get("presets"), dict)
             and isinstance(laser.get("emitters"), list) and 0 < len(laser["emitters"]) <= 8,
             "Invalid stage laser emitters or tick rate.")
    output.extend(struct.pack("<H", len(laser["emitters"])))
    seen = set()
    presets = {str(key): value for key, value in laser["presets"].items()}
    for emitter in laser["emitters"]:
        _require(isinstance(emitter, dict), "Invalid stage laser emitter.")
        path, spans = emitter.get("path"), emitter.get("spans")
        _require(isinstance(path, str) and path.isprintable() and "\\" not in path and path not in seen
                 and all(part and part not in {".", ".."} for part in path.split("/"))
                 and path.rsplit("/", 1)[-1] == "BeamMesh" and len(path.encode("utf-8")) <= 512
                 and isinstance(spans, list) and 0 < len(spans) <= 256, "Invalid stage laser path or schedule.")
        seen.add(path)
        preset = presets.get(str(emitter.get("preset")))
        _require(isinstance(preset, dict), "Stage laser preset was not found.")
        rays, interval = preset.get("rayCount"), preset.get("visibleInterval")
        _require(type(rays) is int and 1 <= rays <= 14 and type(interval) is int and 0 <= interval <= 65535,
                 "Stage laser ray or blink count is out of range.")
        tilt = math.radians(_number(preset.get("tilt"), -89.99, 89.99))
        length = _number(preset.get("length"), 0.00001, 10000)
        midpoint = _number(preset.get("midpoint"), 0.00001, 0.99999)
        near = _number(preset.get("nearWidth"), 0, 10000)
        far = _number(preset.get("farWidth"), 0, 10000)
        rotation = _number(preset.get("rotation"), -720, 720)
        spread = _number(preset.get("spread"), -720, 720)
        target = path.encode("utf-8")
        output.extend(_BEAM_HEADER.pack(len(target), rays, interval, len(spans), math.sin(tilt) * length,
                                        math.cos(tilt) * length, midpoint, near, far, rotation, spread))
        output.extend(target)
        previous = 0
        for span in spans:
            _require(isinstance(span, dict), "Invalid stage laser span fields.")
            start = _number(span.get("start"), 0, duration)
            end = _number(span.get("end"), 0, duration)
            phase = _number(span.get("phase"), 0, 900)
            _require(previous <= start < end and end - start + phase <= 900, "Invalid or overlapping stage laser span.")
            previous = end
            output.extend(_BEAM_SPAN.pack(start, end, phase))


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
