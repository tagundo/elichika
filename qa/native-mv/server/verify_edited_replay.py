"""Require native timeline and camera readback from the private edited replay."""
import argparse
import json
import math
from pathlib import Path
import re


NATIVE_OBSERVATION = re.compile(
    r"Original replay t=(\d+\.\d+) cam=(\d+) added=(\d+\.\d+)/(\d+\.\d+)"
    r" clipFov=(\d+\.\d+) cameraFov=(\d+\.\d+)"
    r" floor=(\d+) added=(\d+\.\d+)/(\d+\.\d+) sameFloorAsset=([01])"
)


def verify(receipt, log):
    required = (
        "Private edited MV timeline pack verified",
        "Original PlayableDirector and LiveMusicMachine advanced while playing",
        "FIRST_FRAME",
    )
    if any(marker not in log for marker in required):
        raise ValueError("Edited pack authentication, original clocks or frame receipt is missing")
    rows = set(NATIVE_OBSERVATION.findall(log))
    if len(rows) != 1:
        raise ValueError("Expected one unambiguous native edit observation")
    seconds, cameras, camera_start, camera_len, lens, rendered, floors, floor_start, floor_len, same_asset = (
        float(value) for value in rows.pop()
    )
    expected = receipt["expectedNativeTimeline"]
    checks = (
        0.35 <= seconds <= 1.10,
        cameras == expected["editedClipCount"],
        math.isclose(camera_start, expected["cameraAddedStart"], abs_tol=1e-4) and camera_len > 0,
        math.isclose(lens, expected["afterFirstFov"], abs_tol=1e-3),
        math.isclose(rendered, expected["afterFirstFov"], abs_tol=.15),
        floors == expected["editedFloorClipCount"],
        math.isclose(floor_start, expected["floorAddedStart"], abs_tol=1e-4),
        math.isclose(floor_start + floor_len, expected["floorAddedEnd"], abs_tol=1e-4),
        same_asset == 1,
    )
    if not all(checks):
        raise ValueError(f"The original engine edit observations did not match the fixture: {checks}")
    return {"verified": True, "liveId": receipt["liveMasterId"], "assetId": receipt["assetId"],
            "editedPackSha256": receipt["newPackSha256"], "nativeTime": seconds,
            "cameraClips": int(cameras), "cameraFov": rendered, "authoredFov": lens,
            "floorClips": int(floors), "floorAddedStart": floor_start, "floorAddedDuration": floor_len}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    result = verify(json.loads(args.receipt.read_text()), args.log.read_text())
    args.report.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
