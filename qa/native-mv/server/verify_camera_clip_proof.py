"""Verify that the original camera rendered a temporary clip and restored its lens."""
import argparse
import json
import math
from pathlib import Path
import re


LENS = re.compile(
    r"Original temporary camera (loading|preview|restored) frame=(\d+)"
    r" authored=(\d+\.\d+) rendered=(\d+\.\d+) projectionY=(\d+\.\d+)"
)


def verify(receipt, log):
    if "FIRST_FRAME" not in log or "Original temporary camera graph rebuilt" not in log:
        raise ValueError("Original Unity frame or camera graph rebuild proof is missing")
    points = {}
    for phase, frame, authored, rendered, projection in set(LENS.findall(log)):
        if phase in points:
            raise ValueError(f"Multiple camera observations for {phase}")
        points[phase] = {"frame": int(frame), "authoredFov": float(authored),
                         "renderedFov": float(rendered), "projectionY": float(projection)}
    if set(points) != {"loading", "preview", "restored"}:
        raise ValueError("Camera baseline, live replacement and restoration are all required")
    stock, edit, restored = (points[phase] for phase in ("loading", "preview", "restored"))
    if not (
        stock["frame"] < edit["frame"] < restored["frame"]
        and math.isclose(stock["authoredFov"], receipt["expectedStockFov"], abs_tol=.02)
        and math.isclose(edit["authoredFov"], receipt["expectedEditedFov"], abs_tol=.02)
        and edit["renderedFov"] > stock["renderedFov"] + 1
        and 0 < edit["projectionY"] < stock["projectionY"] - .05
        and all(math.isclose(stock[key], restored[key], abs_tol=.02)
                for key in ("authoredFov", "renderedFov", "projectionY"))
    ):
        raise ValueError("The native camera observations did not prove the changed and restored projection")
    return {"verified": True, "assetId": receipt["assetId"], "clipSha256": receipt["cabSha256"], "lens": points}


FOV_SLOT = re.compile(
    r"Original temporary camera slot projection frame=(\d+)"
    r" stockAuthored=(\d+\.\d+) applied=(\d+\.\d+) corrected=(\d+\.\d+)"
    r" projectionY=(\d+\.\d+) authorCalls=(\d+) correctionCalls=(\d+)"
)


def verify_fov_slot(receipt, log):
    matches = set(FOV_SLOT.findall(log))
    if "FIRST_FRAME" not in log or "Original temporary camera leased exact setter" not in log or len(matches) != 1:
        raise ValueError("Original frame or exact FoV slot witness is missing")
    point = {}
    for phase, frame, authored, rendered, projection in set(LENS.findall(log)):
        if phase in point:
            raise ValueError(f"Multiple stock lens observations for {phase}")
        point[phase] = (int(frame), float(authored), float(rendered), float(projection))
    if set(point) != {"loading", "restored"}:
        raise ValueError("Original camera baseline and restoration are both required")
    frame, original, edited, corrected, projection, authored_calls, corrected_calls = matches.pop()
    original, edited, corrected, projection = map(float, (original, edited, corrected, projection))
    before, after = point["loading"], point["restored"]
    if not (
        before[0] < int(frame) < after[0]
        and int(authored_calls) > 0 and int(corrected_calls) > 0
        and math.isclose(before[1], receipt["expectedStockFov"], abs_tol=.02)
        and math.isclose(original, before[1], abs_tol=.02)
        and math.isclose(edited, receipt["expectedEditedFov"], abs_tol=.02)
        and corrected > before[2] + 1.0
        and 0 < projection < before[3] - .05
        and math.isclose(projection, 1.0 / math.tan(math.radians(corrected / 2.0)), abs_tol=.02)
        and all(math.isclose(a, b, abs_tol=.02) for a, b in zip(before[1:], after[1:]))
    ):
        raise ValueError("Original camera slot did not prove stock, edited and restored projection")
    return {
        "verified": True, "assetId": receipt["assetId"], "fixtureClipSha256": receipt["cabSha256"],
        "scope": "Original Camera1 setter/correction and next Unity frame projection",
        "pixel_comparison_performed": False, "stock": before, "restored": after,
        "edited": {"frame": int(frame), "originalAuthoredFov": original, "submittedFov": edited,
                   "correctedFov": corrected, "projectionY": projection,
                   "authoredSetterCalls": int(authored_calls), "aspectSetterCalls": int(corrected_calls)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--fov-slot", action="store_true")
    args = parser.parse_args()
    check = verify_fov_slot if args.fov_slot else verify
    result = check(json.loads(args.receipt.read_text()), args.log.read_text())
    args.report.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
