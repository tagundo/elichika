"""Build a two-shot authored BSCAM replacement on the reviewed Android donor."""

from argparse import ArgumentParser
from hashlib import sha256
import json
import math
from pathlib import Path
from struct import pack

from original_before_mod_fixture import require, stage_fixture as managed_fixture
from prepare_edited_timeline_fixture import CAMERA_TRACK, track


SCHEMA = "elichika.synthetic-bscam-native-proof/1"
BINDING = "/EntryPoint/Live/Cameras/MainCamera"
FPS = 60
CUT = 2.0
END = 4.0


def raw_rotation(yaw, pitch):
    y, x = math.radians(yaw) / 2, math.radians(pitch) / 2
    return math.sin(x) * math.cos(y), math.cos(x) * math.sin(y), -math.sin(x) * math.sin(y), math.cos(x) * math.cos(y)


def synthetic_source():
    # Right-handed Y-up, local -Z viewing direction. Both shots look toward the stage.
    settings = [((-2., 3., -15.), raw_rotation(180, 0), 32.),
                ((5.5, 4.25, -17.), raw_rotation(162, -8), 56.)]
    samples = [(0, 2, settings[0]), (int(FPS * CUT), 0, settings[1]), (int(FPS * END), 0, settings[1])]
    body = bytearray()
    offsets = []
    for index, fmt in enumerate(("<II3f", "<II4f", "", "<IIf")):
        offsets.append(116 + len(body) if fmt else 0)
        if fmt:
            for frame, mode, (position, rotation, fov) in samples:
                values = (position, rotation, (), (fov,))[index]
                body.extend(pack(fmt, frame, mode, *values))
    header = pack("<4sII4sff4i10fI4Q", b"BSCM", 0, 0, b"101\0", FPS, FPS * END,
                  3, 3, 0, 3, 0, 0, 0, 0, 0, 0, 1, 1, 1, 40, 0, *offsets)
    return header + body, settings


def expected_pose(position, rotation, fov):
    x, y, z = position
    qx, qy, qz, qw = rotation
    # Blade Z reflection, then the two 180-degree turns about Y (native clip and Camera child).
    return [x, y, -z, -qx, -qy, qz, qw, fov]


def check_keyframe(sample, setting):
    position, rotation, fov = setting
    x, y, z = position
    qx, qy, qz, qw = rotation
    expected = [-qz, qw, -qx, qy]  # The clip targets the parent track, one turn before the render Camera.
    dot = sum(a * b for a, b in zip(expected, sample["rotation"]))
    return (math.dist((x, y, -z), sample["position"]) < 0.0002
            and abs(dot) > 0.99999 and abs(fov - sample["fov"]) < 0.0002)


def build_edit(stock, document):
    from sifac_bmarc import parse_bscam
    from webtools.core.mv_studio_sifac_camera import bind_native_track, build_track
    from webtools.core.mv_studio_timeline import export_timeline, parse_timeline

    donor = track(document, CAMERA_TRACK)
    require(donor["binding"] == BINDING and len(donor["events"]) == 36, "The original camera donor differs.")
    synthetic, settings = synthetic_source()
    imported = build_track(synthetic, parse_bscam=parse_bscam, track_id="qa-bscam", name="Authored BSCAM QA",
                           timeline_start=0, source_axes="right-handed-y-up-reflect-z", source_forward="negative-z",
                           meters_per_unit=1, source_fov="vertical-degrees")
    replacement = bind_native_track(synthetic, document["tracks"], imported)
    tracks = [replacement if item is donor else item for item in document["tracks"]]
    written = export_timeline(stock, "bscam-replacement", tracks)
    parsed = parse_timeline(written, "bscam-replacement")
    actual = track(parsed, CAMERA_TRACK)
    require(actual["binding"] == BINDING and len(actual["events"]) == 2
            and parsed["duration"] == document["duration"], "The written MV did not retain the native dock and two-shot lane.")
    require([item for item in parsed["tracks"] if item is not actual] ==
            [item for item in document["tracks"] if item is not donor], "A track outside MainCamera changed.")
    shots = []
    for index, (event, expected) in enumerate(zip(actual["events"], settings)):
        start = index * CUT
        points = event["values"]["keyframes"]
        require(event["start"] == start and event["duration"] == CUT and len(points) == int(CUT * FPS) + 1
                and all(check_keyframe(sample, expected) for sample in points),
                "The written native lane changed the authored camera cut or pose.")
        shots.append({"start": start, "duration": CUT, "sampleTime": CUT + (-0.1 if not index else 0.1),
                      "worldPose": expected_pose(*expected)})
    return written, {"schema": SCHEMA, "syntheticSourceSha256": sha256(synthetic).hexdigest(),
                     "cameraBinding": BINDING, "stockClipCount": 36, "editedClipCount": 2,
                     "cutSeconds": CUT, "shots": shots}


def stage_fixture(source, output, stock_pack):
    return managed_fixture(source, output, stock_pack, build_edit=build_edit)


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("source", "output", "stock-pack"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(stage_fixture(args.source, args.output, args.stock_pack), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
