"""Check bone geometry observed after the signed Stage main camera renders."""

from math import acos, degrees, isfinite, sqrt

from editor_transport_qa import ensure


def vector(value, length):
    return (isinstance(value, list) and len(value) == length
            and all(type(component) in (float, int) and isfinite(component) for component in value))


def subtract(left, right):
    return [a - b for a, b in zip(left, right, strict=True)]


def dot(first, second):
    return sum(a * b for a, b in zip(first, second, strict=True))


def cross(first, second):
    x, y, z = first
    a, b, c = second
    return [y * c - z * b, z * a - x * c, x * b - y * a]


def unit(value):
    length = sqrt(dot(value, value))
    ensure(length > 1e-7, "BODY_INVALID_DIRECTION")
    return [component / length for component in value]


def inverse_rotate(q, v):
    x, y, z, w = unit(q)
    imaginary = [-x, -y, -z]
    t = [2 * component for component in cross(imaginary, v)]
    return [a + w * b + c for a, b, c in zip(v, t, cross(imaginary, t), strict=True)]


def angle(first, second):
    return degrees(acos(max(-1., min(1., dot(unit(first), unit(second))))))


def character_metrics(sample):
    joints = sample["joints"]
    ensure(all(vector(joint["position"], 3) and vector(joint["localRotation"], 4)
               for joint in joints.values()), "BODY_JOINT_VALUE_UNAVAILABLE")
    ensure(vector(joints["hips"].get("rotation"), 4), "BODY_HIPS_BASIS_UNAVAILABLE")
    hips = joints["hips"]["rotation"]

    def axis(first, second):
        return unit(subtract(joints[second]["position"], joints[first]["position"]))

    result = {}
    for side in ("Left", "Right"):
        thigh, shin, foot, toe, toe_end = [side + part for part in ("Thigh", "Knee", "Foot", "Toe", "ToeEnd")]
        upper, lower, shoe = axis(thigh, shin), axis(shin, foot), axis(foot, toe)
        toes = axis(toe, toe_end) if toe_end in joints else None
        arm, elbow, hand, index = [side + part for part in ("Arm", "Elbow", "Hand", "Index")]
        upper_arm, forearm, hand_axis = axis(arm, elbow), axis(elbow, hand), axis(hand, index)
        knee_normal = cross(upper, lower)
        result[side.lower()] = {
            "kneeBendDegrees": angle(upper, lower),
            "kneeNormalHips": (inverse_rotate(hips, unit(knee_normal)) if dot(knee_normal, knee_normal) > 1e-6 else None),
            "footDirectionHips": inverse_rotate(hips, shoe),
            "toeDirectionHips": inverse_rotate(hips, toes) if toes else None,
            "elbowBendDegrees": angle(upper_arm, forearm),
            "forearmDirectionHips": inverse_rotate(hips, forearm),
            "handDirectionHips": inverse_rotate(hips, hand_axis),
            "wristLocalXyzw": joints[hand]["localRotation"],
            "thumbLocalXyzw": joints[side + "Thumb"]["localRotation"],
            "indexLocalXyzw": joints[index]["localRotation"],
            "pinkyLocalXyzw": joints[side + "Pinky"]["localRotation"],
        }
    result["headDirectionHips"] = inverse_rotate(hips, axis("neck", "head"))
    result["propLocalXyzw"] = joints["prop"]["localRotation"]
    return result


def pose_report(groups):
    readings = []
    for points, setup, outcome in groups:
        samples = outcome["samples"]
        ensure(all(s["mainCameraPostRender"] is True for s in samples), "BODY_CAMERA_PHASE_REQUIRED")
        ensure(len({s["unityFrame"] for s in samples}) == len(samples), "BODY_RENDER_FRAME_REUSED")
        for point in points:
            nearby = [s for s in samples if abs(s["seconds"] - point) <= .30]
            ensure(nearby, "BODY_RENDER_TARGET_MISSING")
            closest = min(nearby, key=lambda s: abs(s["seconds"] - point))
            ensure(abs(closest["seconds"] - point) <= .22, "BODY_RENDER_TARGET_TOO_FAR")
            readings.append({"requestedSeconds": point, "observedSeconds": closest["seconds"],
                             "observedDeltaSeconds": closest["seconds"] - point,
                             "nativeFrame": closest["unityFrame"], "nativeFramesInWindow": len(nearby),
                             "sparseCoverage": len(nearby) < 3,
                             "memberId": setup["memberId"], "jointCount": setup["jointCount"],
                             "discardedFrames": outcome["discarded"], "geometry": character_metrics(closest),
                             "localXyzw": {name: row["localRotation"] for name, row in closest["joints"].items()},
                             "localXyz": {name: row["localPosition"] for name, row in closest["joints"].items()}})
    return readings
