"""Stage the independent optional Camera1 diagnostic after source and receipt checks."""
from argparse import ArgumentParser
from hashlib import sha256
from json import dumps, loads
from pathlib import Path
from runpy import run_path

from camera_witness_host import PLAN_SHA as SOURCE_SHA, UNITY_SHA
from camera_witness_role_presence import CAPTURE_FILE, OUTCOME_FILE, PLAN_FILE, check_companion, check_outcomes, load_plan, require

HERE = Path(__file__).resolve().parent
COMMON = run_path(str(HERE / 'stage-ci-evidence.py'))


def stage(evidence, out, credential):
    path = evidence / CAPTURE_FILE
    if not path.is_file():
        return
    _, fixture = COMMON['sanitized_json'](evidence / COMMON['FIXTURE'], 4096, ())
    require(COMMON['fixture_valid'](fixture), "Optional capture requires the exact original Android fixture")
    source_data = (HERE / 'display01-role-plan.json').read_bytes()
    require(sha256(source_data).hexdigest() == SOURCE_SHA, "Stock Display_01 role plan differs")
    plan = loads(source_data)
    android = plan["platforms"]["android"]
    source = {'platform': 'android', 'chartId': plan['chartId'], 'unitySha256': UNITY_SHA,
              'timelineSHA256': android['timelineSHA256'], 'stageModelSHA256': android['stageModel']['sha256'],
              'stageEffectSHA256': android['stageEffect']['sha256']}
    schedules = load_plan(HERE / PLAN_FILE, source, android['cueAnchors'])
    _, account = COMMON['sanitized_json'](credential, 32 * 1024, ())
    password = account["password"]
    require(isinstance(password, str) and bool(password), "Missing synthetic secret exclusion check")
    secrets = (password.encode(), dumps(password)[1:-1].encode())
    data, document = COMMON['sanitized_json'](path, 8 * 1024 * 1024, secrets)
    check_companion(document, source, schedules)
    with (out / CAPTURE_FILE).open('xb') as stream:
        stream.write(data)
    try:
        data, outcomes = COMMON['sanitized_json'](evidence / OUTCOME_FILE, 16 * 1024, secrets)
        check_outcomes(outcomes, source, schedules)
        with (out / OUTCOME_FILE).open('xb') as stream:
            stream.write(data)
    except (AttributeError, KeyError, OSError, TypeError, ValueError, RecursionError):
        pass


if __name__ == '__main__':
    cli = ArgumentParser(description=__doc__)
    for name in ('evidence', 'out', 'credential'):
        cli.add_argument('--' + name, required=True, type=Path)
    args = cli.parse_args()
    try:
        stage(args.evidence, args.out, args.credential)
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        raise SystemExit(f"Optional Camera1 diagnostic withheld ({type(error).__name__})") from None
