"""Stage only same-submission Display_02 near-reference diagnostics."""
import argparse
import json
import math
import os
from pathlib import Path
from runpy import run_path
import struct
import subprocess


HERE = Path(__file__).resolve().parent
exact = run_path(str(HERE / "stage-evidence.py"))
need, keys, read_json = (exact[name] for name in ("need", "keys", "read_json"))
NEAR_SCHEMA = "unity-camera-order-near-reference/1"
MODE = "near-reference"
ANCHOR = "display02-5182"
FPS = 60
REFERENCE = 5182
WINDOWS = {f"{ANCHOR}-near-{index + 1}": REFERENCE + index * 9 for index in range(2)}
CLOCK_RULE = "floor-actual-director-time-times-reference-fps"


def validate_sample(sample, options):
    need(sample["schema"] == NEAR_SCHEMA, "unexpected near-reference schema")
    frame, = sample["frames"]
    witness = sample["witness"]
    keys(witness, "id first last nominalTick actualDirectorTime referenceTickRule nearReference")
    first_tick = WINDOWS[witness["id"]]
    actual, = struct.unpack("<d", exact["hex_bytes"](frame["directorTimeLE"], 8))
    need(first_tick / FPS <= actual < (first_tick + 9) / FPS, "near-reference clock outside source window")
    tick = math.floor(actual * FPS)
    need(witness["first"] == first_tick / FPS and witness["last"] == (first_tick + 9) / FPS and
         witness["nominalTick"] == first_tick, "near-reference source window differs")
    marker = witness["nearReference"]
    expected = {
        "schema": NEAR_SCHEMA, "sampling": MODE, "referenceAnchor": ANCHOR, "referenceFPS": FPS,
        "referenceTick": REFERENCE, "nativeFrameCount": frame["nativeFrameCount"],
        "directorTimeLE": frame["directorTimeLE"], "actualDirectorTime": actual,
        "sampledReferenceTick": tick, "deltaReferenceTicks": tick - REFERENCE,
        "deltaDirectorSeconds": actual - REFERENCE / FPS, "clockRule": CLOCK_RULE,
        "exactReferenceTieClaim": False,
    }
    need(isinstance(marker, dict) and marker == expected and marker["exactReferenceTieClaim"] is False,
         "near-reference marker differs")
    # The matrix, identity and batch checks are identical for a native sample
    # at its actual tick. The temporary validation view is never published.
    checked_witness = {name: value for name, value in witness.items() if name != "nearReference"}
    checked_witness.update(first=tick / FPS, last=(tick + 1) / FPS, nominalTick=tick)
    exact["validate_projection"](dict(sample, schema="unity-camera-order-comparator-projection/1",
                                      witness=checked_witness),
                                 options, dict(checked_witness, fps=FPS))
    return witness["id"]


def by_window(rows, identify):
    need(isinstance(rows, list) and 1 <= len(rows) <= len(WINDOWS), "unexpected near-reference inventory")
    indexed = {identify(row): row for row in rows}
    need(len(indexed) == len(rows) and indexed.keys() <= WINDOWS.keys(), "unexpected near-reference window")
    return indexed


def checked_receipt(host, options, binder):
    keys(host, "schema case window status reason discovery observer pending receipt")
    need(host["schema"] == "android-early-camera1-run/1" and host["case"] == "display02" and
         host["window"] == ANCHOR and host["status"] == "near-reference-observed" and host["reason"] is None,
         "near-reference host capture incomplete")
    report = host["receipt"]
    keys(report, "schema case referenceTick referenceFPS exactReferenceTieClaim samples")
    need(report["schema"] == "android-camera1-near-reference-diagnostic/1" and report["case"] == "display02" and
         report["referenceTick"] == REFERENCE and report["referenceFPS"] == FPS and
         report["exactReferenceTieClaim"] is False, "unexpected near-reference receipt")
    pending = host["pending"]
    need(isinstance(pending, dict) and pending.get("sampling") == MODE, "missing near-reference capture packet")
    captures = by_window(pending["captures"], lambda row: row["witness"]["id"])
    observed = by_window(pending["nearResults"], lambda row: row["id"])
    need(captures.keys() == observed.keys(), "near-reference roles and submissions differ")
    samples = by_window(report["samples"], lambda row: validate_sample(row, options))
    need(samples.keys() <= captures.keys(), "near-reference samples are not observed")
    provenance = ("sessionId", "loadEpoch", "observationId", "cameraInstanceId")
    episodes = {tuple(sample[key] for key in provenance) for sample in samples.values()}
    need(len(episodes) == 1 and len({sample["frames"][0]["nativeFrameCount"] for sample in samples.values()}) ==
         len(samples), "near-reference native frame or epoch differs")
    for window, sample in samples.items():
        value = {
            "caseKey": "display02", "sampling": MODE,
            "episode": {key: sample[key] for key in provenance[:3]},
            "capture": captures[window], "observation": observed[window]["observation"],
        }
        rebound = subprocess.run(["node", str(binder)], input=json.dumps(value, allow_nan=False), capture_output=True,
                                 text=True, check=False, timeout=15)
        need(rebound.returncode == 0 and json.loads(rebound.stdout) == sample, "near-reference comparator binder differs")
    return report


def stage(args):
    if os.environ.get("CLIENT_EXIT") != "0":
        return
    target = args.out / "camera1-near-reference-1001603.json"
    need(not target.exists() and not target.is_symlink(), "previous near-reference output remains")
    try:
        _, fixture_status = read_json(args.out / "capture-status.json", 4096)
        need(fixture_status["fixtureVerified"] is True and fixture_status["case"] == "display02" and
             fixture_status["window"] == ANCHOR, "original hosted fixture is unverified")
        _, account = read_json(args.credential, 32768)
        password = account["password"]
        need(isinstance(password, str) and bool(password), "original account receipt unavailable")
        secrets = (password.encode(), json.dumps(password)[1:-1].encode())
        _, host = read_json(args.evidence / "camera1-early-display02-near-reference.json", 8 * 1024 * 1024, secrets)
        _, _, options = exact["load_case"]("display02", 10016, ANCHOR, (HERE / "camera1-floor-onset.json").read_bytes())
        report = checked_receipt(host, options, args.qa / "camera-early-binding" / "bind-early-cli.cjs")
        data = (json.dumps(report, indent=2, allow_nan=False) + "\n").encode()
        need(len(data) <= 4 * 1024 * 1024 and not any(secret in data for secret in secrets),
             "final near-reference projection outside publish allowlist")
        target.write_bytes(data)
    except (OSError, TypeError, ValueError, KeyError, IndexError, AttributeError, RecursionError,
            subprocess.TimeoutExpired, struct.error):
        return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evidence", "out", "credential", "qa"):
        parser.add_argument("--" + name, required=True, type=Path)
    stage(parser.parse_args())
