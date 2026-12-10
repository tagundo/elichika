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
