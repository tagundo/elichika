#!/usr/bin/env python3
"""Workflow-side reader of the batch device check (song=batch of verify-signed10-stage-picker.yml).

The batch moves every pack pin out of the QA commit: the dispatch carries one compact JSON input
(``batch_manifest``, written by the owner's batch_preflight.py), and each device job asks this script for its
own lanes and pins. The input is untrusted text, so it is read only from the environment (BATCH_MANIFEST,
never interpolated into a shell line) and checked strictly:

  plan --github-output FILE      first job: whole-manifest check, job subset (env BATCH_JOBS), fail-closed
                                 hooks, pending profile pins and route-O stage cues of ready checks; writes
                                 head/original/gl/stored/client outputs
  check --head SHA               the manifest head must equal the H this job checked out (or was given)
  lanes --job KEY --head SHA     one line per lane: "<lane> <role> <bytes> <sha256>"
  pins --job KEY --head SHA      O route: the verifier's --batch-pins JSON (pack/suits/predecessor/signedApk)
  gl-pins --job KEY --head SHA --clients FILE
                                 G route: a scenarios file in the same-member / member-lighting schema
  job --job KEY --field NAME     one committed field of a job (route, kind, profile, scenario, client)
  self-test

Rules: schema elichika.batch-device-qa/1; head is 40 hex; JSON with a repeated key is refused; job names and
the lane/role of every job come from the committed table JOBS (a manifest cannot invent a job, move a role to
another lane, drop a lane or add one); sha256 is 64 lowercase hex; 1 <= bytes <= 96 MiB; at most 8192
characters. batch.json (next to this file) holds the pins that change per batch (signed APK of H, clients,
check hooks); a required check whose hook is not "ready" stops the plan (fail closed), and so does a ready check
whose route-O stage cue has no time or that no stage cue serves.
"""
import json
import os
from pathlib import Path
import re
import sys

SCHEMA = "elichika.batch-device-qa/1"
RELAY_MAX = 96 * 1024 * 1024
LIMIT = 8192
HERE = Path(__file__).resolve().parent
PINS = HERE / "batch.json"
PROFILES = HERE.parent / "0510-review" / "nodescale-profiles.json"
LIGHTING = HERE.parent / "member-lighting" / "scenarios.json"
HEX40 = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")
LIVE = {"0540": 93000, "0550": 93001, "0340": 93002, "0510": 93004}
ASSET = {song: live * 100 + 1 for song, live in LIVE.items()}
# Stock suits of the solo songs (m_live_member_mapping of R18c / R29 / R6 catalogs, read 2026-12-11).
SOLO = {"0510": (6, 400063008), "0540": (9, 400092002), "0550": (1, 400012002)}

# Committed per-job table. Lanes are fixed per job and role; lane 03 (0510 predecessor R17) is reserved and
# unused: nodescale_upgrade needs a retired slot clone, and 0510 keeps Maki's stock suit (check C1u, deferred).
JOBS = {
    "O1-0510-edited": {"route": "O", "profile": "0510-edited", "lanes": {"01": "pack_0510", "02": "suits_0510"},
                       "checks": ["C1", "C3a", "C3c", "C7", "C9"]},
    "O2-0540-edited": {"route": "O", "profile": "0540-edited",
                       "lanes": {"04": "pack_0540", "05": "suits_0540", "06": "pred_0540"},
                       "checks": ["C2", "C3a", "C3c", "C7", "C9"]},
    "O3-0550-edited": {"route": "O", "profile": "0550-edited",
                       "lanes": {"07": "pack_0550", "08": "suits_0550", "09": "pred_0550"},
                       "checks": ["C2", "C3a", "C3b", "C3c", "C7", "C9"]},
    "O4-0340-edited": {"route": "O", "profile": "0340-edited", "lanes": {"10": "pack_0340", "11": "suits_0340"},
                       "checks": ["C2", "C3a", "C3c", "C3e", "C4", "C7", "C9"]},
    "G1-susume-original": {"route": "G", "kind": "same-member", "client": "batch", "scenario": "susume-original",
                           "lanes": {"12": "pack_0340"}, "checks": ["C3e", "C4", "C5", "C7"]},
    "G2-susume-dup": {"route": "G", "kind": "same-member", "client": "batch", "scenario": "susume-dup",
                      "lanes": {"13": "pack_0340"}, "checks": ["C4", "C5", "C7", "C11"]},
    # The mixed deck's unlightable costume is the 0550 song-scoped clone 1000930011, which only R5 (pred_0550)
    # carries: R6 and later retire it.
    "G3-lighting-fixed-mixed": {"route": "G", "kind": "lighting", "client": "batch", "deck": "mixed",
                                "lanes": {"14": "pack_0340", "15": "pred_0550"}, "checks": ["C5", "C6", "C7"]},
    "G3c-lighting-release-mixed": {"route": "G", "kind": "lighting", "client": "published", "deck": "mixed",
                                   "lanes": {"16": "pack_0340", "17": "pred_0550"}, "checks": ["C5", "C6"]},
    "G4-stock-control": {"route": "G", "kind": "same-member", "client": "batch", "scenario": "stock-dup",
                         "lanes": {}, "checks": ["C7", "C10"]},
    "G5a-0510-gl-original-deck": {"route": "G", "kind": "same-member", "client": "batch",
                                  "scenario": "0510-original", "lanes": {"18": "pack_0510"},
                                  "checks": ["C1", "C3a", "C5", "C7"]},
    "G5b-0550-gl-original-deck": {"route": "G", "kind": "same-member", "client": "batch",
                                  "scenario": "0550-original", "lanes": {"19": "pack_0550"},
                                  "checks": ["C3a", "C3b", "C5", "C7"]},
    "G6-stored-takes-st003": {"route": "R", "kind": "stored", "client": "batch", "lanes": {"20": "fixture_st003"},
                              "checks": ["C3f", "C8"]},
    # Standing maintainer rule (every SIFAC port): the same character in the same costume in two slots must load
    # and play. Modelled on susume-dup.
    "G7a-0510-same-member": {"route": "G", "kind": "same-member", "client": "batch", "scenario": "0510-dup",
                             "lanes": {"21": "pack_0510"}, "checks": ["C5", "C11"]},
    "G7b-0540-same-member": {"route": "G", "kind": "same-member", "client": "batch", "scenario": "0540-dup",
                             "lanes": {"22": "pack_0540"}, "checks": ["C5", "C11"]},
    "G7c-0550-same-member": {"route": "G", "kind": "same-member", "client": "batch", "scenario": "0550-dup",
                             "lanes": {"23": "pack_0550"}, "checks": ["C5", "C11"]},
}
ROLE = re.compile(r"(?:pack|pred|suits)_\d{4}|fixture_st003")
CLIENT_NEEDED = {"batch", "published"}
# Route O: checks the node-scaling verifier itself gates, and the check read at the held cues. Every other ready
# check of an O job is a stage check: it needs a stage cue with a time in the job's profile (frames read after the
# held reads).
O_VERIFIER_CHECKS = frozenset({"C1", "C2", "C7", "C9"})
O_HELD_CHECKS = frozenset({"C4"})
# Route G: what the GL watcher observes. It plays about 30 s after load and takes no frame at a stage cue, so a stage
# check listed on a G job is reported as not observable on route G (its frames are read on route O).
G_OBSERVED_CHECKS = frozenset({"C4", "C5", "C6", "C7", "C10", "C11"})


def _scenarios():
    """GL scenarios (same-member schema rows). slots = seeded Custom deck; expected 'catalog' = the installed
    song's own formation rows (Original deck, read after the install)."""
    rows = {
        "susume-original": {"song": "0340", "deckType": 1, "slots": None, "expected": "catalog",
                            "purpose": "Susume, Original deck (centre and formation from the installed catalog)"},
        "susume-dup": {"song": "0340", "deckType": 2,
                       "slots": [[1, 1, 100011001], [2, 1, 100011001], [3, 3, 100031001]],
                       "purpose": "Susume, Custom deck, Honoka 100011001 in positions 1 and 2"},
        "stock-dup": {"song": None, "liveId": 10015, "deckType": 2,
                      "slots": [[1, 1, 100011001], [2, 1, 100011001], [3, 3, 100031001]],
                      "purpose": "Control: the duplicate Custom deck on stock 3D MV 10015 (no pack)"},
        "0510-original": {"song": "0510", "deckType": 1, "slots": None, "expected": "catalog",
                          "purpose": "Daring 0510, Original deck on the batch client"},
        "0550-original": {"song": "0550", "deckType": 1, "slots": None, "expected": "catalog",
                          "purpose": "Someday 0550, Original deck on the batch client"},
    }
    for song, (member, suit) in SOLO.items():
        rows[f"{song}-dup"] = {"song": song, "deckType": 2, "slots": [[1, member, suit], [2, member, suit]],
                               "purpose": f"{song}: Custom deck, member {member} in suit {suit} in positions 1 and 2"}
    for row in rows.values():
        if row["song"]:
            row["liveId"], row["assetId"] = LIVE[row["song"]], ASSET[row["song"]]
    return rows


SCENARIOS = _scenarios()


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"repeated JSON key {key!r}")
        out[key] = value
    return out


def loads(text):
    return json.loads(text, object_pairs_hook=_no_duplicates)


def parse(text):
    if not isinstance(text, str) or not 2 <= len(text) <= LIMIT or not text.isascii():
        raise ValueError("batch_manifest is missing, too long or not ASCII")
    data = loads(text)
    if not isinstance(data, dict) or set(data) != {"schema", "head", "lanes", "jobs"}:
        raise ValueError("batch_manifest keys")
    if data["schema"] != SCHEMA:
        raise ValueError("batch_manifest schema")
    if not isinstance(data["head"], str) or not HEX40.fullmatch(data["head"]):
        raise ValueError("batch_manifest head")
    lanes, jobs = data["lanes"], data["jobs"]
    if not isinstance(lanes, dict) or not isinstance(jobs, dict) or not jobs:
        raise ValueError("batch_manifest lanes/jobs")
    for lane, row in lanes.items():
        if not re.fullmatch(r"(?:0[1-9]|[1-8][0-9])", lane):
            raise ValueError(f"lane {lane!r}")
        if not isinstance(row, dict) or set(row) != {"job", "role", "sha256", "bytes"}:
            raise ValueError(f"lane {lane} keys")
        if row["job"] not in JOBS or not isinstance(row["role"], str) or not ROLE.fullmatch(row["role"]):
            raise ValueError(f"lane {lane} job/role")
        if JOBS[row["job"]]["lanes"].get(lane) != row["role"]:
            raise ValueError(f"lane {lane} is not {row['job']}'s lane for {row['role']}")
        if not isinstance(row["sha256"], str) or not HEX64.fullmatch(row["sha256"]):
            raise ValueError(f"lane {lane} sha256")
        if type(row["bytes"]) is not int or not 1 <= row["bytes"] <= RELAY_MAX:
            raise ValueError(f"lane {lane} bytes")
    seen = set()
    for job, listed in jobs.items():
        if job not in JOBS or not isinstance(listed, list):
            raise ValueError(f"job {job!r}")
        if sorted(listed) != sorted(JOBS[job]["lanes"]) or len(set(listed)) != len(listed):
            raise ValueError(f"job {job} must list exactly its lanes {sorted(JOBS[job]['lanes'])}")
        for lane in listed:
            if lane not in lanes or lanes[lane]["job"] != job or lane in seen:
                raise ValueError(f"job {job} lane {lane!r}")
            seen.add(lane)
    if seen != set(lanes):
        raise ValueError("a lane belongs to no job")
    # One role is one file: two lanes with the same role carry the same bytes.
    by_role = {}
    for row in lanes.values():
        if by_role.setdefault(row["role"], (row["sha256"], row["bytes"])) != (row["sha256"], row["bytes"]):
            raise ValueError(f"role {row['role']} names two different files")
    return data


def same_head(data, head):
    if not isinstance(head, str) or not HEX40.fullmatch(head) or head != data["head"]:
        raise ValueError(f"the manifest head {data['head']} is not the checked-out head {head!r}")


def lanes_for(data, job):
    if job not in data["jobs"]:
        raise ValueError(f"job {job} is not in this batch")
    return [(lane, data["lanes"][lane]) for lane in sorted(data["jobs"][job])]


def role_file(data, job, role):
    rows = [row for _, row in lanes_for(data, job) if row["role"] == role]
    if len(rows) != 1:
        raise ValueError(f"job {job} has no single {role} lane")
    return {"sha256": rows[0]["sha256"], "bytes": rows[0]["bytes"]}


def load_pins(path=PINS):
    pins = loads(Path(path).read_text(encoding="utf-8"))
    if pins.get("schema") != "elichika.batch-device-qa-pins/1":
        raise ValueError("batch.json schema")
    return pins


def hook_issues(pins, jobs):
    """Fail-closed hooks: every check of a selected job must be ready, or deferred (required false)."""
    issues, deferred = [], set()
    checks = pins["checks"]
    for job in jobs:
        for check in JOBS[job]["checks"]:
            spec = checks.get(check)
            if spec is None:
                issues.append(f"{job}: check {check} has no batch.json entry")
            elif spec["hook"] != "ready":
                if spec.get("required", True):
                    issues.append(f"{job}: required check {check} is not ready ({spec['hook']}: {spec.get('needs', '')})")
                else:
                    deferred.add(check)
    return issues, sorted(deferred)


def pending_issues(pins, jobs, profiles_path=PROFILES):
    issues = []
    profiles = loads(Path(profiles_path).read_text(encoding="utf-8"))["songs"]
    for job in jobs:
        spec = JOBS[job]
        if spec["route"] == "O":
            for item in profiles[spec["profile"]].get("pending") or ():
                issues.append(f"{job}: profile {spec['profile']} pending: {item}")
    apk = pins.get("signedApk")
    if any(JOBS[job]["route"] == "O" for job in jobs) and not apk:
        issues.append("batch.json signedApk is not pinned (android.yml on H, then a BUILDS entry)")
    return issues


def cue_issues(pins, jobs, profiles_path=PROFILES):
    """Route O stage cues, checked before any runner starts (the verifier refuses the same cases on the device):
    a cue of a ready check needs a time inside the soundtrack, and a ready stage check of a job needs a cue."""
    issues = []
    ready = set(ready_checks(pins))
    profiles = loads(Path(profiles_path).read_text(encoding="utf-8"))["songs"]
    for job in jobs:
        spec = JOBS[job]
        if spec["route"] != "O":
            continue
        profile = profiles[spec["profile"]]
        rows = profile.get("stageCues") or ()
        for row in rows:
            seconds = row.get("seconds")
            if row.get("check") in ready and not (type(seconds) in (int, float)
                                                  and 0 < seconds < profile["durationSeconds"]):
                issues.append(f"{job}: profile {spec['profile']} has no stage cue time for ready check "
                              f"{row.get('check')}: {str(row.get('source'))[:160]}")
        for check in spec["checks"]:
            if (check in ready and check not in O_VERIFIER_CHECKS | O_HELD_CHECKS
                    and not any(row.get("check") == check for row in rows)):
                issues.append(f"{job}: no stage cue serves ready check {check} in profile {spec['profile']}")
    return issues


def plan(data, wanted, pins, profiles_path=PROFILES):
    """Selected jobs, route lists and the reasons to refuse (an empty list means GO)."""
    if wanted.strip():
        names = [name.strip() for name in wanted.split(",")]
        unknown = [name for name in names if name not in JOBS]
        if unknown or len(set(names)) != len(names):
            raise ValueError(f"jobs input names unknown or repeated jobs: {unknown or names}")
        missing = [name for name in names if name not in data["jobs"]]
        if missing:
            raise ValueError(f"jobs input names jobs that are not in the manifest: {missing}")
        jobs = [name for name in JOBS if name in names]
    else:
        jobs = [name for name in JOBS if name in data["jobs"]]
    issues, deferred = hook_issues(pins, jobs)
    issues += pending_issues(pins, jobs, profiles_path)
    issues += cue_issues(pins, jobs, profiles_path)
    apk = pins.get("signedApk")
    if apk and apk.get("head") != data["head"]:
        issues.append(f"batch.json signedApk head {apk.get('head')} is not the manifest head {data['head']}")
    route = {key: [job for job in jobs if JOBS[job]["route"] == key] for key in "OGR"}
    return {"head": data["head"], "jobs": jobs, "original": route["O"], "gl": route["G"], "stored": route["R"],
            "client": any(JOBS[job].get("client") in CLIENT_NEEDED for job in jobs),
            "deferred": deferred, "issues": issues}


def ready_checks(pins):
    return sorted(check for check, spec in pins["checks"].items() if spec["hook"] == "ready")


def verifier_pins(data, job, pins):
    """--batch-pins for verify-signed-nodescale.py (O route)."""
    spec = JOBS[job]
    if spec["route"] != "O":
        raise ValueError(f"{job} is not an Original-engine job")
    song = spec["profile"].split("-")[0]
    out = {"schema": "elichika.batch-nodescale-pins/1", "job": job, "head": data["head"],
           "baselinePackage": role_file(data, job, f"pack_{song}"),
           "suitsArchive": role_file(data, job, f"suits_{song}"),
           "signedApk": pins["signedApk"], "stageChecks": ready_checks(pins)}
    if f"pred_{song}" in spec["lanes"].values():
        out["predecessorPackage"] = role_file(data, job, f"pred_{song}")
    return out


def gl_pins(data, job, pins, clients):
    """A scenarios file in the schema the GL route scripts read, for one batch job."""
    spec = JOBS[job]
    if spec["route"] != "G":
        raise ValueError(f"{job} is not a GL job")
    published = pins["client"]
    if clients.get("commit") != data["head"] or clients.get("schema") != "elichika.member-lighting-clients/1":
        raise ValueError("the batch client receipt was not built from the manifest head")
    if spec["client"] == "batch":
        client = dict(published, name=clients["fixed"]["apk"], sha256=clients["fixed"]["apkSha256"],
                      signer=clients["fixed"]["signer"])
    else:
        client = dict(published)
    if spec["kind"] == "lighting":
        song_pack = role_file(data, job, "pack_0340")
        clone = role_file(data, job, "pred_0550")
        return {"schema": "elichika.member-lighting-scenarios/1", "batchJob": job, "client": client,
                "server": {"commit": data["head"], "note": "batch head H"},
                "pack": dict(song_pack, name="pack_0340", liveId=LIVE["0340"], assetId=ASSET["0340"]),
                "clonePack": dict(clone, name="pred_0550 (R5)", liveId=LIVE["0550"], assetId=ASSET["0550"],
                                  cloneSuit=1000930011, cloneMember=1),
                "decks": loads(LIGHTING.read_text(encoding="utf-8"))["decks"], "lanes": {}}
    scenario = dict(SCENARIOS[spec["scenario"]])
    song = scenario.pop("song")
    scenario["pack"] = song is not None
    out = {"schema": "elichika.same-member-scenarios/1", "batchJob": job, "client": client,
           "server": {"commit": data["head"], "note": "batch head H"}, "scenarios": {spec["scenario"]: scenario}}
    if song:
        out["pack"] = dict(role_file(data, job, f"pack_{song}"), name=f"pack_{song}", liveId=LIVE[song],
                           assetId=ASSET[song])
    return out


def write_outputs(path, result):
    with open(path, "a", encoding="ascii") as stream:
        stream.write(f"head={result['head']}\n")
        for key in ("original", "gl", "stored"):
            stream.write(f"{key}={json.dumps(result[key], separators=(',', ':'))}\n")
        stream.write(f"client={'true' if result['client'] else 'false'}\n")


def _good():
    lanes, jobs = {}, {}
    for job in ("O2-0540-edited", "G4-stock-control", "G7b-0540-same-member"):
        jobs[job] = sorted(JOBS[job]["lanes"])
        for lane, role in JOBS[job]["lanes"].items():
            lanes[lane] = {"job": job, "role": role, "sha256": {"pack_0540": "b", "suits_0540": "c",
                                                                "pred_0540": "d"}[role] * 64, "bytes": 5}
    return {"schema": SCHEMA, "head": "a" * 40, "lanes": lanes, "jobs": jobs}


def self_test():
    good = _good()
    text = json.dumps(good)
    assert [lane for lane, _ in lanes_for(parse(text), "O2-0540-edited")] == ["04", "05", "06"]
    assert lanes_for(parse(text), "G4-stock-control") == []
    same_head(parse(text), "a" * 40)
    lanes = good["lanes"]
    bad = [
        dict(good, schema="x"),
        dict(good, head="A" * 40),
        dict(good, jobs=dict(good["jobs"], **{"O2-0540-edited": ["04", "05"]})),            # lane 06 orphaned
        dict(good, jobs=dict(good["jobs"], **{"O2-0540-edited": ["04", "05", "06", "06"]})),  # duplicate
        dict(good, jobs=dict(good["jobs"], **{"evil; rm -rf /": ["04"]})),                     # job not committed
        dict(good, lanes=dict(lanes, **{"90": lanes["04"]})),                                 # lane out of range
        dict(good, lanes=dict(lanes, **{"04": dict(lanes["04"], bytes=RELAY_MAX + 1)})),
        dict(good, lanes=dict(lanes, **{"04": dict(lanes["04"], role="pack_0540 x")})),
        dict(good, lanes=dict(lanes, **{"04": dict(lanes["04"], bytes=True)})),
        dict(good, extra=1),
        dict(good, lanes=dict(lanes, **{"04": dict(lanes["04"], role="pack_0550")})),          # foreign role
        dict(good, lanes=dict(lanes, **{"05": dict(lanes["05"], role="pack_0540")})),          # role on another lane
        # O2 listing only its pack lane (05/06 moved to nobody) and G7b's lane given to O2
        dict(good, jobs=dict(good["jobs"], **{"O2-0540-edited": ["04"]}),
             lanes={"04": lanes["04"], "22": lanes["22"]}),
        dict(good, lanes=dict(lanes, **{"22": dict(lanes["22"], sha256="e" * 64)})),           # one role, two files
    ]
    for case in bad:
        try:
            parse(json.dumps(case))
        except (ValueError, TypeError):
            continue
        raise AssertionError(f"accepted {case}")
    for text_case in ("", "x" * (LIMIT + 1), "{}", "[]", text[:-1] + ', "schema": "x"}',
                      text.replace('"head"', '"head": "' + "a" * 40 + '", "head"', 1)):
        try:
            parse(text_case)
        except (ValueError, TypeError):
            continue
        raise AssertionError(f"accepted a bad text {text_case[:80]!r}")
    try:
        lanes_for(parse(text), "O1-0510-edited")
    except ValueError:
        pass
    else:
        raise AssertionError("served a job outside the batch")
    for head in ("b" * 40, "a" * 39, None):
        try:
            same_head(parse(text), head)
        except ValueError:
            continue
        raise AssertionError(f"accepted head {head!r}")
    # Per-job role table: every committed job's lanes are unique across the batch and match ROLE.
    every = [lane for spec in JOBS.values() for lane in spec["lanes"]]
    assert len(every) == len(set(every)) and all(ROLE.fullmatch(r) for s in JOBS.values() for r in s["lanes"].values())
    assert "03" not in every
    print(f"batch_lanes self-test: ok (1 good, {len(bad) + 5} refused texts/manifests, 3 refused heads, "
          f"{len(JOBS)} jobs / {len(every)} lanes in the committed table)")


def _arg(argv, name):
    if name not in argv:
        raise ValueError(f"missing {name}")
    index = argv.index(name)
    if index + 1 >= len(argv):
        raise ValueError(f"missing value for {name}")
    return argv[index + 1]


def main(argv):
    if argv[:1] == ["self-test"]:
        self_test()
        return 0
    try:
        if argv[:1] == ["job"]:
            value = JOBS[_arg(argv, "--job")].get(_arg(argv, "--field"))
            if not isinstance(value, str):
                raise ValueError("no such field")
            print(value)
            return 0
        data = parse(os.environ.get("BATCH_MANIFEST", ""))
        if argv[:1] == ["plan"]:
            result = plan(data, os.environ.get("BATCH_JOBS", ""), load_pins())
            print(f"batch {result['head']}: jobs {', '.join(result['jobs'])}")
            for check in result["deferred"]:
                print(f"deferred (maintainer decision in batch.json): {check}")
            for issue in result["issues"]:
                print(f"NOT READY: {issue}", file=sys.stderr)
            if result["issues"]:
                return 1
            write_outputs(_arg(argv, "--github-output"), result)
            return 0
        same_head(data, _arg(argv, "--head"))
        if argv[:1] == ["check"]:
            print(f"batch {data['head']}: {len(data['lanes'])} lanes, {len(data['jobs'])} jobs")
            return 0
        job = _arg(argv, "--job")
        if argv[:1] == ["lanes"]:
            for lane, row in lanes_for(data, job):
                print(lane, row["role"], row["bytes"], row["sha256"])
            return 0
        if argv[:1] == ["pins"]:
            lanes_for(data, job)
            print(json.dumps(verifier_pins(data, job, load_pins()), sort_keys=True))
            return 0
        if argv[:1] == ["gl-pins"]:
            lanes_for(data, job)
            clients = loads(Path(_arg(argv, "--clients")).read_text(encoding="utf-8"))
            print(json.dumps(gl_pins(data, job, load_pins(), clients), sort_keys=True))
            return 0
    except (ValueError, TypeError, KeyError) as error:
        print(f"batch_manifest refused: {error}", file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
