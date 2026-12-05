"""Match the signed Stage post-render joints to the exact installed body clip."""

import argparse
from array import array
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
from zipfile import ZipFile
from zlib import crc32

import UnityPy

from live_install_core import encrypt_bytes
from signed_stage_body_metrics import angle, dot, unit, vector
from editor_transport_qa import ensure


PATHS = {name: path for name, path in json.loads(Path(__file__).with_name("signed_stage_body_paths.json").read_bytes()).items()
         if not name.endswith("ToeEnd")}
LIVE_TRACK = -3468185707022252298
BODY_PLAYABLE = 8043450867467947168
BODY_CLIP = 6826311605069373343
_CORE = ("hips", "LeftThigh", "LeftKnee", "LeftFoot", "RightThigh", "RightKnee", "RightFoot",
         "LeftArm", "LeftElbow", "LeftHand", "RightArm", "RightElbow", "RightHand", "head")


def rows(db, name):
    entry = db[name]
    return [dict(zip(entry["columns"], new, strict=True)) for old, new in entry["rows"] if old is None]


def body_and_timeline(pack, digest):
    with pack.open("rb") as raw:
        ensure(sha256(raw.read()).hexdigest() == digest, "The compared pack is not the installed package")
    with ZipFile(pack) as source:
        editor = json.loads(source.read("manifest.json"))["targets"]["editor"]
        catalog_bytes = source.read("catalog/editor.json")
        catalog_digest = sha256(catalog_bytes).hexdigest()
        ensure(catalog_digest == editor["catalog"]["sha256"], "The compared editor catalog bytes changed")
        catalog = json.loads(catalog_bytes)["catalogs"]
        live, = rows(catalog["masterdata.db"], "m_live_3d_asset")

        def read(row):
            ensure((row["head"], row["key1"], row["key2"]) == (0, 0, 0), "A body dependency is not whole-file")
            info = editor["files"]["static/" + row["pack_name"]]
            encoded = source.read("payload/" + info["sha256"])
            ensure(len(encoded) == info["bytes"] == row["size"] and sha256(encoded).hexdigest() == info["sha256"],
                   "The compared asset body or timeline differs from the installed catalog")
            return UnityPy.load(encrypt_bytes(encoded))

        entries = rows(catalog["asset_a_en.db"], "live_timeline")
        motion, = [row for row in entries if row["asset_path"] != live["timeline"]]
        timeline, = [row for row in entries if row["asset_path"] == live["timeline"]]
        body_assets = read(motion)
        timeline_assets = read(timeline)
    track, = [item.read_typetree() for item in timeline_assets.objects if item.path_id == LIVE_TRACK]
    member, = track["m_Clips"]
    ensure(member["m_Asset"] == {"m_FileID": 0, "m_PathID": BODY_PLAYABLE},
           "The signed Stage member track changed its playables")
    playable, = [item for item in timeline_assets.objects if item.path_id == BODY_PLAYABLE]
    reference = playable.read_typetree()["m_Clip"]
    clip, = [item for item in body_assets.objects if item.type.name == "AnimationClip" and item.path_id == BODY_CLIP]
    ensure(reference["m_PathID"] == BODY_CLIP and 0 < reference["m_FileID"] <= len(playable.assets_file.externals)
           and playable.assets_file.externals[reference["m_FileID"] - 1].path.split("/")[-1].lower()
           == clip.assets_file.name.lower(), "The installed Stage timeline points to a different body CAB")
    return catalog_digest, member, clip.read_typetree()


def quat_distance(actual, expected):
    normalized_actual, normalized_expected = unit(actual), unit(expected)
    if dot(normalized_actual, normalized_expected) < 0:
        normalized_expected = [-value for value in normalized_expected]
    return min(180., 2. * angle(normalized_actual, normalized_expected))


def estimate_quat(samples, frame_width, offset, frame, point):
    following = min(len(samples) // frame_width - 1, frame + 1)
    start = samples[frame * frame_width + offset:frame * frame_width + offset + 4]
    end = samples[following * frame_width + offset:following * frame_width + offset + 4]
    sign = -1. if dot(start, end) < 0 else 1.
    return unit([(1. - point) * a + point * sign * b for a, b in zip(start, end, strict=True)])


def compare(trial, pack, digest):
    catalog, timing, tree = body_and_timeline(pack, digest)
    ensure(trial["catalogSha256"] == catalog, "The observed Stage did not install the compared catalog")
    muscle = tree["m_MuscleClip"]
    packed = muscle["m_Clip"]["data"]
    dense = packed["m_DenseClip"]
    rate, count, frames = dense["m_SampleRate"], dense["m_CurveCount"], dense["m_FrameCount"]
    ensure(rate == 60 and frames > 1000 and 3 < count < 1024
           and packed["m_StreamedClip"]["curveCount"] == 0 and not packed["m_ConstantClip"]["data"],
           "The installed 0540 body must have one dense 60 Hz stream")
    samples = array("f", dense.pop("m_SampleArray"))
    ensure(len(samples) == frames * count and all(isfinite(value) for value in samples), "The body stream is invalid")
    lanes, offset = {}, 0
    for binding in tree["m_ClipBindingConstant"]["genericBindings"]:
        attribute = binding["attribute"]
        ensure(binding["typeID"] == 4 and binding["customType"] == binding["isPPtrCurve"] == 0
               and attribute in (1, 2, 3), "The installed body has an unsupported curve type")
        key = binding["path"] & 0xffffffff, attribute
        ensure(key not in lanes, "The installed body contains duplicate destinations")
        lanes[key] = offset
        offset += 4 if attribute == 2 else 3
    ensure(offset == count, "The body stream lane widths differ from the bindings")
    positions = {name: lanes[(crc32(path.encode()), 2)] for name, path in PATHS.items()
                 if (crc32(path.encode()), 2) in lanes}
    ensure(set(_CORE) <= positions.keys(), "An observed core joint has no body rotation binding")
    deltas = muscle["m_ValueArrayDelta"]
    ensure(len(deltas) == count, "The body metadata and samples use different lane counts")
    endpoint_mismatches = sum(deltas[i]["m_Start"] != samples[i] or deltas[i]["m_Stop"] != samples[(frames - 1) * count + i]
                              for i in range(count))
    readings = []
    for sample in trial["nativeBody"]:
        local_time = timing["m_ClipIn"] + (sample["observedSeconds"] - timing["m_Start"]) * timing["m_TimeScale"]
        position = max(0., min(frames - 1., (local_time - dense["m_BeginTime"]) * rate))
        frame = int(position)
        actual = sample["localXyzw"]
        ensure(all(vector(actual.get(name), 4) for name in positions), "Missing native joint rotation")
        errors = {name: quat_distance(actual[name], estimate_quat(samples, count, off, frame, position - frame))
                  for name, off in positions.items()}
        readings.append({"observedSeconds": sample["observedSeconds"], "fractionalBodyFrame": position,
                         "coreMaxAngularResidualDegrees": max(errors[name] for name in _CORE),
                         "localAngularResidualDegrees": errors})
    return {"bodyCurves": count, "endpointsMismatched": endpoint_mismatches, "nativeResiduals": readings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("predecessor", type=Path)
    parser.add_argument("predecessor_sha256")
    parser.add_argument("candidate", type=Path)
    parser.add_argument("candidate_sha256")
    parser.add_argument("--max-degrees", type=float)
    args = parser.parse_args()
    trials = json.loads(args.report.read_bytes())["trials"]
    before = compare(trials["initial"], args.predecessor, args.predecessor_sha256)
    after = compare(trials["retry"], args.candidate, args.candidate_sha256)
    print(json.dumps({"nativeDenseClipReadback": {"initial": before, "retry": after}},
                     separators=(",", ":"), allow_nan=False))
    ensure(after["endpointsMismatched"] == 0, "The candidate's body endpoint metadata differs from its samples")
    if args.max_degrees is not None:
        ensure(all(row["coreMaxAngularResidualDegrees"] <= args.max_degrees for row in after["nativeResiduals"]),
               "The observed Stage skeleton differs from the exact candidate body samples")


if __name__ == "__main__":
    main()
