"""Allowlist three bounded, credential-free diagnostics from the hosted run."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from camera_witness_role_presence import ROLE_ABSENCE_CODES, validate_role_absence

FIXTURE = "camera1-fixture.json"
CAPTURE = "camera1-order-1202203.json"
SOURCE_KEYS = {"platform", "chartId", "unitySha256", "timelineSHA256", "stageModelSHA256", "stageEffectSHA256"}
FIXTURE_KEYS = {
    "schema", "clientAssetId", "clientAPK", "clientSHA256", "unitySHA256", "fridaServerSHA256",
    "toolkitSHA", "serverSHA", "baseAgentSHA256",
}


def sanitized_json(path, limit, secrets):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("missing or oversized diagnostic")
    data = path.read_bytes()
    if any(secret in data for secret in secrets):
        raise ValueError("sensitive diagnostic")
    return data, json.loads(data)


def fixture_valid(fixture):
    return (set(fixture) == FIXTURE_KEYS and fixture["schema"] == "elichika-display01-fixture/1" and
            fixture["clientAssetId"] == 760565296 and
            fixture["clientSHA256"] == "69649940ed03730cb312644f407e802824d93f1f1f30a2c3bf3b16511605dc5b" and
            fixture["unitySHA256"] == "ed307e29ccb15b857749334da2b23e04021c6299849050d9f81d0cc7af6602e4")


def validate_capture(packet, fixture, source_plan):
    plan = source_plan["platforms"]["android"]
    source = packet["source"]
    expected_source = {
        "platform": "android", "chartId": source_plan["chartId"],
        "unitySha256": fixture["unitySHA256"], "timelineSHA256": plan["timelineSHA256"],
        "stageModelSHA256": plan["stageModel"]["sha256"], "stageEffectSHA256": plan["stageEffect"]["sha256"],
    }
    assert set(packet) == {"schema", "source", "captures", "errors"}
    assert packet["schema"] == "android-display01-camera1-run/1"
    assert set(source) == SOURCE_KEYS and source == expected_source
    assert isinstance(packet["captures"], list) and isinstance(packet["errors"], list)
    assert len(packet["captures"]) <= 3 and len(packet["errors"]) <= 32
    cues = {row["clipOrdinal"]: row for row in plan["cueAnchors"]}
    assert set(cues) == {1, 3, 4}
    seen = set()
    captured = []
    for row in packet["captures"]:
        assert set(row) == {"ordinal", "report"}
        ordinal = row["ordinal"]
        assert ordinal in cues and ordinal not in seen
        seen.add(ordinal)
        report = row["report"]
        assert set(report) == {"status", "captures", "discovery"}
        discovery = report["discovery"]
        assert discovery["eventId"] == cues[ordinal]["eventId"] and discovery["clipOrdinal"] == ordinal
        assert all(discovery["source"].get(k) == v for k, v in source.items())
        windows = report["status"]["windows"]
        assert report["status"]["closed"] is True and len(windows) == 1
        assert windows[0]["id"] == f"display01-{ordinal}"
        failure = windows[0]
        role_codes = [code for code in failure.get("failures", ())
                      if isinstance(code, str) and code.startswith("missing-target.roles-")]
        if "roleAbsence" in failure or role_codes:
            assert all(code in ROLE_ABSENCE_CODES for code in role_codes)
            cue = cues[ordinal]
            center = cue["primaryCapture"]["timeSeconds"]
            bounds = {"first": max(cue["startSeconds"], center - .095),
                      "last": min(cue["startSeconds"] + cue["durationSeconds"], center + .095)}
            assert type(failure["tries"]) is int and 0 <= failure["tries"] <= 3
            validate_role_absence(failure.get("roleAbsence", []), bounds, failure["tries"], failure["failures"])
        frames = report["captures"]
        assert isinstance(frames, list) and len(frames) == int(windows[0]["captured"] is True)
        if frames:
            receipt = frames[0]
            witness = receipt["witness"]
            assert receipt["schema"] == "unity-camera-order-comparator-projection/1"
            assert receipt["unitySha256"] == source["unitySha256"] and len(receipt["frames"]) == 1
            assert witness["id"] == windows[0]["id"] and witness["nominalTick"] == cues[ordinal]["primaryCapture"]["tick"]
            assert witness["first"] <= witness["actualDirectorTime"] < witness["last"]
            captured.append(ordinal)
    return sorted(captured)


def stage(evidence, out, credential):
    output = {"schema": "elichika-display01-capture-status/1", "status": "upstream-incomplete",
              "fixtureVerified": False, "capturedOrdinals": []}
    exit_code = os.environ.get("CLIENT_EXIT", "")
    if exit_code.isdecimal() and len(exit_code) <= 3:
        output["captureProcessExit"] = int(exit_code)
    source_plan = json.loads(Path(__file__).with_name("display01-role-plan.json").read_text())
    try:
        fixture_bytes, fixture = sanitized_json(evidence / FIXTURE, 4096, ())
        if not fixture_valid(fixture):
            raise ValueError("unrecognized fixture")
        (out / FIXTURE).write_bytes(fixture_bytes)
        output["fixtureVerified"] = True
    except (OSError, TypeError, ValueError, KeyError):
        fixture = None
    if fixture and (evidence / CAPTURE).exists():
        try:
            account = json.loads(credential.read_text())
            password = account["password"]
            if not isinstance(password, str) or not password:
                raise ValueError("missing synthetic credential for verification")
            secrets = {password.encode(), json.dumps(password)[1:-1].encode()}
            data, packet = sanitized_json(evidence / CAPTURE, 16 * 1024 * 1024, secrets)
            captured = validate_capture(packet, fixture, source_plan)
            (out / CAPTURE).write_bytes(data)
            output.update(status="captured" if captured == [1, 3, 4] else "partial-capture",
                          capturedOrdinals=captured, captureSHA256=hashlib.sha256(data).hexdigest())
        except (AssertionError, OSError, TypeError, ValueError, KeyError, AttributeError):
            output["status"] = "diagnostic-withheld"
    (out / "capture-status.json").write_text(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--credential", required=True, type=Path)
    args = parser.parse_args()
    stage(args.evidence, args.out, args.credential)
