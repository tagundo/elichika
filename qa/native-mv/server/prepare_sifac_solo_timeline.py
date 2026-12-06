"""Compile a new SIFAC solo into the verified GL Android solo Timeline template."""

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("template", "body", "camera", "score", "lyrics", "modtools", "noesis-tools", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--stage-pac", type=Path, help="Selected original SIFAC stage for performer lighting.")
    parser.add_argument("--lip-plan", type=Path, help="Calibrated cue weights exported by the Noesis lip tool.")
    parser.add_argument("--source-start", type=int, required=True, help="Raw 60 Hz frame at the start of the source audio.")
    parser.add_argument("--duration", type=float, required=True, help="Playback length measured from the source audio.")
    parser.add_argument("--performer-id", type=int, required=True, help="Source performer ID in the SIFAC lyric data.")
    args = parser.parse_args()
    if (args.source_start < 0 or not math.isfinite(args.duration) or not 0 < args.duration <= 3600
            or args.performer_id <= 0):
        parser.error("Choose an aligned source range and a valid solo performer.")
    os.umask(0o077)
    sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(args.modtools.resolve(strict=True)),
                    str(args.noesis_tools.resolve(strict=True))]
    os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve())

    from sifac_0540_fixture import _ready_body, _ready_timeline, _source_camera, _source_lip_cues
    from webtools.core import sifac_stage_program
    from webtools.core.mv_studio_timeline import parse_timeline

    _ready_body(args.body.read_bytes(), args.duration)
    raw = args.template.read_bytes()
    lead, _ = sifac_stage_program.score_clock(args.score)
    lips, lip_calibration = _source_lip_cues(args.lyrics, performer_id=args.performer_id, audio_lead=lead,
                                            duration=args.duration, plan_path=args.lip_plan)
    with_camera = _source_camera(raw, args.camera.read_bytes(), source_start_frame=args.source_start,
                                 duration=args.duration, expected_shots=None)
    timeline = _ready_timeline(with_camera, args.duration, lips)
    lighting = {"applied": False, "reason": "No source stage was supplied"}
    if args.stage_pac is not None:
        from sifac_member_light_source import read_member_light_profile
        from sifac_member_lighting import apply_performer_lighting

        timeline, lighting = apply_performer_lighting(timeline, read_member_light_profile(args.stage_pac),
                                                       args.duration, member_slots=(1,))
    tracks = parse_timeline(timeline, "SIFAC solo")["tracks"]
    camera, = (track for track in tracks if track["label"] == "CameraMotion/Camera1")
    with args.output.open("xb") as stream:
        stream.write(timeline)
    receipt = {"sha256": sha256(timeline).hexdigest(), "sourceStartFrame": args.source_start,
               "durationSeconds": args.duration, "scoreLeadMs": lead, "cameraShots": len(camera["events"]),
               "phonemeCues": len(lips), "performerId": args.performer_id, "performerLighting": lighting}
    if lip_calibration is not None:
        receipt["lipCalibration"] = lip_calibration
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
